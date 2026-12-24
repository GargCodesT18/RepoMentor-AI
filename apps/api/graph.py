"""Filter and rank once, then page through a snapshot's graph."""

from collections import Counter, defaultdict
from itertools import islice

from pydantic import BaseModel

from apps.api.contracts import GraphNode
from repomentor.core.models import AnalysisReport, Edge, ReferenceKind, Symbol
from repomentor.intelligence.architecture import ArchitectureResult
from repomentor.intelligence.evidence import Entity


def entity(symbol: Symbol) -> Entity:
    return Entity(
        id=symbol.id, name=symbol.qualified_name, kind=symbol.kind, path=symbol.location.path
    )


class GraphView(BaseModel):
    nodes: tuple[GraphNode, ...]
    edges: tuple[Edge, ...]
    incident: tuple[Edge, ...]
    total: int
    total_edges: int
    incident_total: int
    matching_edges: int


class GraphPages:
    def __init__(
        self,
        report: AnalysisReport,
        architecture: ArchitectureResult,
        kind: str,
        query: str,
        focus: str,
        risk_only: bool,
        language: str,
        relationship: ReferenceKind | None,
        related_languages: bool,
    ) -> None:
        graph = report.module_graph if kind == "module" else report.call_graph
        languages = {file.path: file.language for file in report.manifest.files}
        symbols = {symbol.id: symbol for symbol in report.symbols}
        language_nodes = {
            node
            for node in graph.nodes
            if not language or languages[symbols[node].location.path] == language
        }
        scores = {finding.path: finding for finding in architecture.findings}
        edges = []
        incoming: Counter[str] = Counter()
        outgoing: Counter[str] = Counter()
        for edge in graph.edges:
            source_matches = edge.source in language_nodes
            target_matches = edge.target in language_nodes
            if not (
                source_matches
                and target_matches
                or related_languages
                and (source_matches or target_matches)
            ):
                continue
            if relationship and not any(ref.kind == relationship for ref in edge.evidence):
                continue
            edges.append(edge)
            outgoing[edge.source] += 1
            incoming[edge.target] += 1
        incident = [edge for edge in edges if focus and focus in (edge.source, edge.target)]
        if focus:
            match = {edge.source for edge in incident} | {edge.target for edge in incident}
            if focus in language_nodes:
                match.add(focus)
        else:
            match = language_nodes | incoming.keys() | outgoing.keys()
        query = query.casefold()
        ids = []
        for node in graph.nodes:
            if node not in match:
                continue
            symbol = symbols[node]
            if (
                not focus
                and query not in f"{symbol.qualified_name} {symbol.location.path}".casefold()
            ):
                continue
            if relationship and node != focus and not (incoming[node] or outgoing[node]):
                continue
            score = scores.get(symbol.location.path)
            if not focus and risk_only and not (score and (score.cycle or score.score >= 0.35)):
                continue
            ids.append(node)
        ids.sort(key=lambda node: (node != focus, -(incoming[node] + outgoing[node]), node))
        matched = set(ids)
        self.matching_edges = (
            len(incident)
            if focus
            else sum(edge.source in matched or edge.target in matched for edge in edges)
        )
        self.by_source: dict[str, list[Edge]] = defaultdict(list)
        for edge in edges:
            if edge.source in matched and edge.target in matched:
                self.by_source[edge.source].append(edge)
        self.ids = ids
        self.focus = focus
        self.relationship = relationship
        self.incident = incident
        self.symbols = symbols
        self.languages = languages
        self.scores = scores
        self.incoming = incoming
        self.outgoing = outgoing

    def page(self, offset: int, limit: int, edge_offset: int, incident_offset: int) -> GraphView:
        ids = self.ids
        if self.focus and limit > 1 and ids and ids[0] == self.focus:
            shown = [self.focus, *ids[offset + 1 : offset + limit]]
        else:
            shown = ids[offset : offset + limit]
        relationship = self.relationship
        nodes = []
        for node in shown:
            symbol = self.symbols[node]
            score = self.scores.get(symbol.location.path)
            nodes.append(
                GraphNode(
                    entity=entity(symbol),
                    location=symbol.location,
                    language=self.languages[symbol.location.path],
                    incoming=self.incoming[node],
                    outgoing=self.outgoing[node],
                    risk=score.score if score else 0,
                    cycle=bool(score and score.cycle),
                    bottleneck=score.betweenness if score else 0,
                )
            )
        displayed = set(shown)
        visible = [
            edge
            for node in shown
            for edge in self.by_source.get(node, ())
            if edge.target in displayed
        ]

        def with_evidence(edge: Edge) -> Edge:
            refs = tuple(
                islice(
                    (ref for ref in edge.evidence if not relationship or ref.kind == relationship),
                    12,
                )
            )
            return edge.model_copy(update={"evidence": refs})

        return GraphView(
            nodes=tuple(nodes),
            edges=tuple(with_evidence(edge) for edge in visible[edge_offset : edge_offset + 300]),
            incident=tuple(
                with_evidence(edge)
                for edge in self.incident[incident_offset : incident_offset + 80]
            ),
            total=len(ids),
            total_edges=len(visible),
            incident_total=len(self.incident),
            matching_edges=self.matching_edges,
        )
