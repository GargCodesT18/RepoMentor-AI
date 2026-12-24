"""Snapshot-scoped source evidence and graph navigation."""

from collections import defaultdict, deque
from collections.abc import Iterable
from pathlib import PurePosixPath

from repomentor.core.errors import AnalysisError
from repomentor.core.models import AnalysisReport, GraphReport, Symbol

from .catalog import Entity, EvidenceCatalog, EvidenceReference, GraphPath, Step, StepKind, Walk


class RepositoryGraph:
    """Index Phase 1 edges once and traverse them with deterministic bounds."""

    def __init__(self, report: AnalysisReport) -> None:
        self.catalog = EvidenceCatalog(report)
        self.symbols = {symbol.id: symbol for symbol in report.symbols}
        self.by_file: dict[str, list[Symbol]] = defaultdict(list)
        self.entities: dict[str, Entity] = {}
        self.uncertain: dict[str, int] = defaultdict(int)
        self.forward: dict[str, list[Step]] = defaultdict(list)
        self.reverse: dict[str, list[Step]] = defaultdict(list)
        for symbol in report.symbols:
            self.by_file[symbol.location.path].append(symbol)
            self.entities[symbol.id] = Entity(
                id=symbol.id,
                name=symbol.qualified_name,
                path=symbol.location.path,
                kind=symbol.kind,
            )
        for path in self.catalog.files:
            root = self.module_id(path)
            self.entities.setdefault(root, Entity(id=root, name=path, path=path, kind="file"))
        for relationship in report.relationships:
            if relationship.status != "resolved":
                self.uncertain[relationship.reference.owner_id] += 1
                for candidate in relationship.targets:
                    self.uncertain[candidate] += 1

        graphs: tuple[tuple[GraphReport, StepKind], ...] = (
            (report.call_graph, "call"),
            (report.module_graph, "dependency"),
        )
        for graph, relation in graphs:
            for edge in graph.edges:
                evidence = tuple(
                    self.catalog.reference(
                        item.location.path,
                        item.kind,
                        f"{edge.source} -> {edge.target}",
                        item.location.line,
                        item.location.end_line,
                    )
                    for item in edge.evidence
                )
                step = Step(
                    source=edge.source,
                    target=edge.target,
                    relation=relation,
                    evidence=evidence,
                    conditional=bool(edge.evidence)
                    and all(item.conditional for item in edge.evidence),
                )
                self.forward[step.source].append(step)
                self.reverse[step.target].append(
                    step.model_copy(update={"source": step.target, "target": step.source})
                )
        for adjacency in (self.forward, self.reverse):
            for steps in adjacency.values():
                steps.sort(key=lambda step: (step.relation, step.target))

    @staticmethod
    def module_id(path: str) -> str:
        return f"{path}::<module>"

    def source(self, node: str) -> EvidenceReference:
        entity = self.entities[node]
        symbol = self.symbols.get(node)
        file = self.catalog.files[entity.path]
        if symbol and file.lines and symbol.location.line <= file.lines:
            loc = symbol.location
            return self.catalog.reference(
                file.path,
                "source",
                entity.name,
                loc.line,
                min(loc.end_line, file.lines),
            )
        return self.catalog.reference(file.path, "source", entity.name)

    def at_line(self, path: str, line: int) -> str | None:
        file = self.catalog.files.get(path)
        if not file or file.lines is None or not 1 <= line <= file.lines:
            return None
        containing = [
            symbol
            for symbol in self.by_file.get(path, [])
            if symbol.location.line <= line <= symbol.location.end_line
        ]
        if not containing:
            return self.module_id(path)
        return min(
            containing,
            key=lambda s: (
                s.kind == "module",
                s.location.end_line - s.location.line,
                -s.location.column,
                s.id,
            ),
        ).id

    def select(self, target: str, line: int | None = None) -> tuple[str, ...]:
        if target in self.catalog.files:
            if line is not None:
                match = self.at_line(target, line)
                if match is None:
                    raise AnalysisError("Changed line is outside the selected snapshot file.")
                return (match,)
            return (
                self.module_id(target),
                *(symbol.id for symbol in self.by_file.get(target, []) if symbol.kind != "module"),
            )
        if line is not None:
            raise AnalysisError("Line selection requires a repository-relative file path.")
        if target in self.entities:
            return (target,)
        matches = [symbol.id for symbol in self.symbols.values() if symbol.qualified_name == target]
        if len(matches) != 1:
            raise AnalysisError("Select a known path, exact symbol ID, or unique qualified name.")
        return (matches[0],)

    def match_path(self, value: str) -> str | None:
        normalized = value.replace("\\", "/")
        parts = PurePosixPath(normalized).parts
        if ".." in parts:
            return None
        if normalized in self.catalog.files:
            return normalized
        candidates = [path for path in self.catalog.files if normalized.endswith("/" + path)]
        if not candidates:
            return None
        best = max(map(len, candidates))
        matches = [path for path in candidates if len(path) == best]
        return matches[0] if len(matches) == 1 else None

    def walk(
        self,
        roots: Iterable[str],
        *,
        reverse: bool,
        hops: int,
        max_nodes: int,
        include_scope: bool = True,
    ) -> Walk:
        if not 0 <= hops <= 12 or not 1 <= max_nodes <= 5000:
            raise AnalysisError("Use 0–12 graph hops and 1–5000 nodes.")
        seeds = sorted(set(roots))
        paths = {root: GraphPath(root=root) for root in seeds[:max_nodes]}
        pending = deque(paths)
        adjacency = self.reverse if reverse else self.forward
        truncated = len(seeds) > max_nodes
        while pending:
            current = pending.popleft()
            path = paths[current]
            if len(path.steps) >= hops:
                continue
            steps: tuple[Step, ...] = tuple(adjacency.get(current, ()))
            symbol = self.symbols.get(current)
            if include_scope and symbol and symbol.kind != "module":
                root = self.module_id(symbol.location.path)
                if root not in paths:
                    steps = (
                        *steps,
                        Step(
                            source=current,
                            target=root,
                            relation="file_scope",
                            evidence=(self.source(current),),
                        ),
                    )
            for step in steps:
                if step.target in paths:
                    continue
                if len(paths) == max_nodes:
                    truncated = True
                    break
                paths[step.target] = GraphPath(root=path.root, steps=(*path.steps, step))
                pending.append(step.target)
        return Walk(paths=paths, truncated=truncated)
