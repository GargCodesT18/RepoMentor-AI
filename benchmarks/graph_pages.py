"""Measure page construction and reuse offline with python -m benchmarks.graph_pages."""

from statistics import median
from time import perf_counter
from types import SimpleNamespace

from apps.api.graph import GraphPages
from repomentor.core.models import Edge, Location, Symbol


def main() -> None:
    nodes = [f"m{i:04}.py" for i in range(5000)]
    symbols = [
        Symbol(
            id=name,
            qualified_name=name,
            kind="module",
            parent_id=None,
            location=Location(path=name, line=1, column=1, end_line=3, end_column=1),
        )
        for name in nodes
    ]
    edges = [
        Edge(source=name, target=nodes[(i + step) % len(nodes)], evidence=())
        for i, name in enumerate(nodes)
        for step in range(1, 6)
    ]
    report = SimpleNamespace(
        module_graph=SimpleNamespace(nodes=nodes, edges=edges),
        symbols=symbols,
        manifest=SimpleNamespace(
            files=[SimpleNamespace(path=name, language="Python") for name in nodes]
        ),
    )

    def prepare() -> GraphPages:
        return GraphPages(
            report, SimpleNamespace(findings=[]), "module", "", "", False, "", None, False
        )

    pages = prepare()
    for mode in ("cold", "reuse"):
        samples = []
        for i in range(20):
            start = perf_counter()
            page = (prepare() if mode == "cold" else pages).page(i * 80, 80, 0, 0)
            samples.append((perf_counter() - start) * 1000)
            assert len(page.nodes) == 80 and len(page.edges) == 300
        print(f"{mode}: n={len(samples)} median={median(samples):.2f} ms")


if __name__ == "__main__":
    main()
