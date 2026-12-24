"""Build a reading guide from a report without reopening repository files."""

from pathlib import PurePosixPath

from repomentor.core.models import AnalysisReport, Record
from repomentor.repositories.inventory import safe_path

FRAMEWORKS = {
    "fastapi": "FastAPI",
    "flask": "Flask",
    "django": "Django",
    "streamlit": "Streamlit",
    "react": "React",
    "vue": "Vue",
    "next": "Next.js",
    "express": "Express",
    "torch": "PyTorch",
    "tensorflow": "TensorFlow",
    "sklearn": "scikit-learn",
    "pytest": "pytest",
    "org.springframework": "Spring",
}
TOOLS = {
    "package.json": "Node.js",
    "pyproject.toml": "Python packaging",
    "dockerfile": "Docker",
    "pom.xml": "Maven",
    "cargo.toml": "Cargo",
    "tsconfig.json": "TypeScript",
    "cmakelists.txt": "CMake",
}


class Point(Record):
    path: str
    line: int = 1
    reason: str


class Guide(Record):
    snapshot_id: str
    summary: str
    technologies: tuple[str, ...]
    entries: tuple[Point, ...]
    reading_order: tuple[Point, ...]
    files: tuple[str, ...]


def guide(report: AnalysisReport) -> Guide:
    files = sorted(
        f.path for f in report.manifest.files if f.status == "included" and safe_path(f.path)
    )
    readable = set(files)
    nonempty = {f.path for f in report.manifest.files if f.lines}
    technologies: set[str] = set()
    entries: dict[str, Point] = {}
    reading: dict[str, Point] = {}
    for path in sorted(files, key=lambda p: (p.count("/"), p)):
        name = PurePosixPath(path).name.lower()
        if name in TOOLS:
            technologies.add(TOOLS[name])
        if name in {"readme.md", "readme.rst", "readme"} and not reading:
            reading[path] = Point(path=path, reason="Project overview")
        if name in {
            "__main__.py",
            "main.py",
            "app.py",
            "manage.py",
            "server.py",
            "main.tsx",
            "main.ts",
            "index.tsx",
            "index.jsx",
            "server.js",
            "server.ts",
            "main.js",
            "main.c",
            "main.cpp",
            "main.java",
            "main.go",
            "main.rs",
        }:
            entries[path] = Point(path=path, reason="Conventional entry filename")
    for relation in report.relationships:
        ref = relation.reference
        if (
            ref.kind in {"import", "from_import"}
            and not ref.level
            and relation.status == "unresolved"
        ):
            module = ref.name if ref.kind == "import" and ref.name else ref.expression
            package = module.partition("/")[0]
            if package.startswith("org.springframework."):
                package = "org.springframework"
            framework = FRAMEWORKS.get(package) or FRAMEWORKS.get(package.partition(".")[0])
            if framework:
                technologies.add(framework)
    for symbol in report.symbols:
        path = symbol.location.path
        if (
            path in readable
            and symbol.kind in {"function", "method"}
            and symbol.qualified_name.rsplit("::", 1)[-1].rsplit(".", 1)[-1] == "main"
            and (path not in entries or entries[path].reason != "Defines main")
        ):
            entries[path] = Point(path=path, line=symbol.location.line, reason="Defines main")
    for point in list(entries.values())[:3]:
        reading[point.path] = point
    for node in sorted(report.module_graph.centrality, key=lambda n: (-n.in_degree, n.node)):
        path = node.node.removesuffix("::<module>")
        if path in readable and path in nonempty and path not in reading:
            reason = "Source module"
            if node.in_degree:
                noun = "module" if node.in_degree == 1 else "modules"
                reason = f"Imported by {node.in_degree} {noun}"
            reading[path] = Point(path=path, reason=reason)
        if len(reading) >= 10:
            break
    languages = sorted(
        report.structure.languages, key=lambda k: (-report.structure.languages[k], k)
    )
    summary = (
        f"{len(files)} readable files out of {report.structure.files}. "
        f"{report.code_metrics.parsed_modules} parsed modules and {len(report.module_graph.edges)} dependency edges. "
        f"{len(entries)} possible entry points."
    )
    if languages:
        summary += " Leading file types include " + ", ".join(languages[:3]) + "."
    return Guide(
        snapshot_id=report.manifest.snapshot_id,
        summary=summary,
        technologies=tuple(sorted(technologies)),
        entries=tuple(entries.values())[:30],
        reading_order=tuple(reading.values()),
        files=tuple(files),
    )
