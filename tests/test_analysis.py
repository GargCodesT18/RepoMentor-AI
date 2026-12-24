from pathlib import Path

from repomentor.analysis.graphs import query_graph
from repomentor.engine import analyze


def put(root: Path, name: str, content: str) -> None:
    file = root / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(content, encoding="utf-8")


def test_lexical_scopes_and_evidence(tmp_path: Path) -> None:
    put(tmp_path, "src/pkg/__init__.py", "")
    put(tmp_path, "src/pkg/util.py", "def helper(): pass\nclass Base: pass\n")
    put(
        tmp_path,
        "src/pkg/runner.py",
        """\
from .util import Base, helper as go

class Worker(Base):
    @decorator("literal-never-reported")
    async def run(self, value, /, other=go(), *args, flag: bool, **kwargs):
        def nested():
            return go()
        return nested() if flag else self.run(value)

def shadow(go):
    return go()
""",
    )
    report = analyze(tmp_path)
    by_name = {record.qualified_name: record for record in report.symbols}
    worker = by_name["pkg.runner.Worker"]
    method = by_name["pkg.runner.Worker.run"]
    nested = by_name["pkg.runner.Worker.run.nested"]
    helper = by_name["pkg.util.helper"]
    assert worker.bases == ("Base",)
    assert worker.kind == "class"
    assert method.is_async
    assert method.kind == "method"
    assert method.decorators == ("decorator()",)
    assert method.parent_id == worker.id
    assert nested.kind == "function"
    assert nested.parent_id == method.id
    assert [param.kind for param in method.parameters] == [
        "positional_only",
        "positional_only",
        "positional",
        "vararg",
        "keyword_only",
        "kwarg",
    ]
    assert method.parameters[2].has_default
    assert method.parameters[4].has_annotation
    assert method.decision_points == 1
    assert "literal-never-reported" not in report.model_dump_json()
    assert query_graph(report.call_graph, method.id, "downstream") == (nested.id,)
    assert query_graph(report.call_graph, method.id, "downstream", transitive=True) == (
        nested.id,
        helper.id,
    )
    assert helper.id in query_graph(report.call_graph, worker.id, "downstream")
    assert any(
        item.reference.kind == "inheritance" and item.targets == (by_name["pkg.util.Base"].id,)
        for item in report.relationships
    )
    assert any(
        item.reference.expression == "self.run" and item.status == "unresolved"
        for item in report.relationships
    )
    assert any(
        item.reference.owner_id == by_name["pkg.runner.shadow"].id and item.status == "unresolved"
        for item in report.relationships
    )
    [edge] = report.module_graph.edges
    assert (edge.source, edge.target) == (
        "src/pkg/runner.py::<module>",
        "src/pkg/util.py::<module>",
    )
    assert [ref.location.line for ref in edge.evidence] == [1, 1]
    assert edge.evidence[1].alias == "go"


def test_cycles_and_deterministic_exports(tmp_path: Path) -> None:
    put(tmp_path, "a.py", "from b import second\ndef first():\n    second()\n    second()\n")
    put(tmp_path, "b.py", "import a as peer\ndef second():\n    peer.first()\n    second()\n")
    put(tmp_path, "broken.py", "def malformed( secret-literal")
    report = analyze(tmp_path)
    assert report.model_dump_json() == analyze(tmp_path).model_dump_json()
    assert report.module_graph.cyclic_components == (("a.py::<module>", "b.py::<module>"),)
    a = "a.py::<module>/first:2:0"
    b = "b.py::<module>/second:2:0"
    assert report.call_graph.cyclic_components == ((a, b),)
    assert query_graph(report.call_graph, a, "upstream", transitive=True) == (b,)
    assert query_graph(report.call_graph, b, "downstream") == (a, b)
    assert [(e.source, e.target, len(e.evidence)) for e in report.call_graph.edges] == [
        (a, b, 2),
        (b, a, 1),
        (b, b, 1),
    ]
    [issue] = report.parse_issues
    assert issue.path == "broken.py" and issue.line == 1
    assert "secret-literal" not in report.model_dump_json()


def test_conditional_bindings_and_duplicate_module_names(tmp_path: Path) -> None:
    put(tmp_path, "dup.py", "def work(): pass\n")
    put(tmp_path, "src/dup.py", "def work(): pass\n")
    put(
        tmp_path,
        "entry.py",
        """\
import dup
def run(ok):
    if ok:
        def selected(): pass
    selected()
    dup.work()
""",
    )
    report = analyze(tmp_path)
    assert [(r.reference.expression, r.status) for r in report.relationships] == [
        ("dup", "ambiguous"),
        ("selected", "unresolved"),
        ("dup.work", "ambiguous"),
    ]
    assert report.module_graph.edges == report.call_graph.edges == ()


def test_python_encoding_cookie(tmp_path: Path) -> None:
    (tmp_path / "latin.py").write_bytes(b"# coding: latin-1\ndef caf\xe9(): pass\n")
    report = analyze(tmp_path)
    assert report.parse_issues == ()
    assert report.symbols[1].qualified_name == "latin.café"


def test_module_dependency_with_missing_member(tmp_path: Path) -> None:
    put(tmp_path, "src/pkg/util.py", "def available(): pass\n")
    put(tmp_path, "entry.py", "from src.pkg.util import missing, available\navailable()\n")
    report = analyze(tmp_path)
    missing, available, call = report.relationships
    assert missing.status == "resolved"
    assert missing.imported_member is not None and missing.imported_member.status == "unresolved"
    assert available.imported_member is not None
    assert available.imported_member.targets == call.targets
    assert call.status == "resolved"
    assert len(report.module_graph.edges) == 1


def test_eager_class_body_cannot_see_later_global(tmp_path: Path) -> None:
    put(tmp_path, "eager.py", "class Example:\n    later()\n\ndef later(): pass\n")
    report = analyze(tmp_path)
    assert report.relationships[0].status == "unresolved"
    assert not report.call_graph.edges


def test_nested_python_project_import_roots(tmp_path: Path) -> None:
    put(tmp_path, "machine-learning/pyproject.toml", "[project]\nname = 'example'\n")
    put(tmp_path, "machine-learning/src/pkg/__init__.py", "")
    put(tmp_path, "machine-learning/src/pkg/job.py", "def run(): pass\n")
    put(tmp_path, "machine-learning/main.py", "from pkg.job import run\nrun()\n")
    report = analyze(tmp_path)
    assert [(edge.source, edge.target) for edge in report.module_graph.edges] == [
        ("machine-learning/main.py::<module>", "machine-learning/src/pkg/job.py::<module>")
    ]
    assert report.call_graph.edges[0].target.endswith("/run:1:0")


def test_conditional_edges_distinguish_guards_from_bodies(tmp_path: Path) -> None:
    put(
        tmp_path,
        "entry.py",
        "def guard(): pass\ndef work(): pass\nif guard():\n    work()\nguard() and work()\n",
    )
    report = analyze(tmp_path)
    assert [(r.reference.expression, r.reference.conditional) for r in report.relationships] == [
        ("guard", False),
        ("work", True),
        ("guard", False),
        ("work", True),
    ]


def test_missing_tree_sitter_preserves_python_analysis(tmp_path: Path, monkeypatch) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "tree_sitter", None)
    put(tmp_path, "ok.py", "def ok(): pass")
    put(tmp_path, "script.js", "function task() {}")
    report = analyze(tmp_path)
    assert report.symbols[-1].qualified_name == "ok.ok"
    assert report.parse_issues[0].path == "script.js"
    assert "parser unavailable" in report.parse_issues[0].reason
