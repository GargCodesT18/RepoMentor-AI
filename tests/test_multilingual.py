from pathlib import Path

import pytest

from repomentor.core.models import ANALYZER_VERSION, AnalysisReport
from repomentor.engine import analyze
from repomentor.intelligence.evidence import EvidenceCatalog
from repomentor.intelligence.impact import simulate
from repomentor.intelligence.investigation import investigate
from repomentor.intelligence.retrieval import build_index


def write(root: Path, files: dict[str, str]) -> None:
    for path, source in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source, encoding="utf-8")


def test_mixed_dependency_cycles_symbol_spans_and_reverse_impact(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "tsconfig.json": '{"compilerOptions":{"paths":{"@/*":["./src/*"],},}, // comment\n}',
            "src/app.tsx": (
                'import {run as execute} from "@/leaf.js";\n'
                "export function App() { return <div>{execute()}</div>; }\n"
                "function shadow(execute: ()=>void) { execute(); }\n"
            ),
            "src/clean.ts": 'import {run} from "./leaf";\nexport function clean() {return run();}\n',
            "src/leaf.ts": 'import "./app";\nexport function run() {return 7;}\n',
            "src/barrel.ts": 'export {run as work} from "./leaf";\n',
            "src/client.mjs": 'import {work} from "./barrel";\nwork();\n',
            "src/common.cjs": 'module.exports = require("./leaf");\n',
            "src/shadow.js": 'function f(require) { return require("./leaf"); }\n',
            "src/ambiguous.ts": 'import "./dual";\n',
            "src/dual.ts": "export const x = 1;\n",
            "src/dual.tsx": "export const x = <div/>;\n",
            "native/api.h": "namespace ui { class View { public: View(); }; int count(); }\n",
            "native/game.cpp": (
                '#include "api.h"\n#include "dynamic.h"\nint run() { return ::ui::count(); }\n'
            ),
            "native/driver.c": '#include "driver.h"\nint drive(void) { return ready(); }\n',
            "native/driver.h": "int ready(void);\n",
            "native/broken.cc": "int work( {\n",
            "src/broken.js": 'import "./leaf";\nconst = ;\n',
            "Main.java": "package app; import shared.Bean; class Main { Main() {} void use() {} }\n",
            "shared/Bean.java": "package shared; public class Bean {}\n",
            "readme.md": "# Mixed fixture\n",
            "one.py": "from two import good\ndef one(): return good()\n",
            "two.py": "def good(): return 7\n",
            "broken.py": "def nope(\n",
        },
    )
    report = analyze(tmp_path)
    assert report.analyzer_version == ANALYZER_VERSION
    assert report.coverage is not None
    assert report.coverage.by_language["Python"].failed == 1
    assert report.coverage.by_language["JavaScript"].partial == 1
    assert report.coverage.by_language["C++"].partial == 1
    assert report.coverage.ambiguous_dependencies == 1
    assert report.coverage.excluded_files == 2  # README and tsconfig are not structural inputs.
    edges = {
        (e.source.split("::<")[0], e.target.split("::<")[0]): e for e in report.module_graph.edges
    }
    assert ("src/shadow.js", "src/leaf.ts") not in edges
    assert edges["src/app.tsx", "src/leaf.ts"].evidence[0].location.line == 1
    assert edges["src/barrel.ts", "src/leaf.ts"].evidence[0].kind == "export"
    assert edges["src/common.cjs", "src/leaf.ts"].evidence[0].kind == "import"
    assert edges["native/game.cpp", "native/api.h"].evidence[0].kind == "include"
    assert ("Main.java", "shared/Bean.java") in edges
    assert ("one.py", "two.py") in edges
    assert (
        "src/app.tsx::<module>",
        "src/leaf.ts::<module>",
    ) in report.module_graph.cyclic_components
    assert any(
        s.kind == "constructor" and s.qualified_name == "app.Main.Main" for s in report.symbols
    )
    assert any(
        s.kind == "constructor" and s.qualified_name.endswith("::ui::View::View")
        for s in report.symbols
    )
    calls = {e.evidence[0].location.path for e in report.call_graph.edges}
    assert {
        "src/clean.ts",
        "src/client.mjs",
        "native/game.cpp",
        "native/driver.c",
        "one.py",
    } <= calls
    assert "src/app.tsx" not in calls  # The shadowed binding makes this approximation uncertain.
    impact = simulate(report, "native/api.h")
    assert any(item.entity.path == "native/game.cpp" for item in impact.affected)
    assert not any(
        item.entity.path == "native/api.h" for item in simulate(report, "native/game.cpp").affected
    )
    catalog = EvidenceCatalog(report)
    for item in impact.affected:
        assert all(catalog.accepts(evidence) for evidence in item.evidence)
    index = build_index(report, tmp_path)
    assert any(hit.chunk.source.path == "native/api.h" for hit in index.search("class View").hits)
    clues = investigate(
        report, "at clean (/workspace/src/clean.ts:2:4)\nat shared.Bean.use(Bean.java:1)"
    )
    assert [item.path for item in clues.observations] == ["src/clean.ts", "shared/Bean.java"]
    legacy = report.model_dump(exclude={"analyzer_version", "coverage"})
    assert AnalysisReport.model_validate(legacy).analyzer_version is None


def test_cpp_class_impact_reaches_method_callers(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "tank.h": "class Tank { public: static int speed() {return 1;} };\n",
            "tests/test_tank.cpp": '#include "../tank.h"\nint test() {return ::Tank::speed();}\n',
        },
    )
    report = analyze(tmp_path)
    target = next(symbol.id for symbol in report.symbols if symbol.kind == "class")
    result = simulate(report, target, hops=1)
    assert {item.kind for item in result.changed} == {"class", "method"}
    assert result.tests[0].entity.path == "tests/test_tank.cpp"
    assert result.tests[0].path.steps[0].evidence[0].start_line == 2
    assert not simulate(report, target, hops=0).affected


def test_clang_snapshot_only_overload_resolution(tmp_path: Path) -> None:
    pytest.importorskip("clang.cindex")
    external = tmp_path / "outside.h"
    external.write_text("inline int fileOutside() {return 2;}\n", encoding="utf-8")
    root = tmp_path / "snapshot"
    write(
        root,
        {
            "include/api.hpp": "namespace lib { int pick(int); int pick(double); }\n",
            "src/main.cpp": "#include <api.hpp>\nint run() { return lib::pick(2); }\n",
            "src/invalid.cpp": (
                f'#include "{external.as_posix()}"\n'
                "#include <api.hpp>\nint run() { return lib::pick(2); }\n"
            ),
            "compile_commands.json": """[
            {"directory":".","file":"src/main.cpp","arguments":["clang++","-Iinclude","-c","src/main.cpp"]},
            {"directory":".","file":"src/invalid.cpp","arguments":["clang++","-Iinclude","-c","src/invalid.cpp"]}
        ]""",
        },
    )
    report = analyze(root)
    assert len(report.module_graph.edges) == 2
    calls = {
        row.reference.location.path: row
        for row in report.relationships
        if row.reference.kind == "call"
    }
    assert calls["src/main.cpp"].status == "resolved"
    assert calls["src/main.cpp"].reason.startswith("libclang")
    target = next(s for s in report.symbols if s.id == calls["src/main.cpp"].targets[0])
    assert target.location.column < 20
    assert calls["src/invalid.cpp"].status == "unresolved"
