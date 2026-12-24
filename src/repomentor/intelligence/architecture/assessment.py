"""Rank explainable architecture risks using Phase 1 metrics and graph topology."""

from collections import Counter

import networkx as nx
from pydantic import Field, model_validator

from repomentor.core.models import AnalysisReport, Record
from repomentor.intelligence.evidence import EvidenceCatalog, EvidenceReference, IntelligenceResult


class RiskWeights(Record):
    cycle: float = Field(default=3.0, ge=0, allow_inf_nan=False)
    coupling: float = Field(default=2.0, ge=0, allow_inf_nan=False)
    dependents: float = Field(default=2.0, ge=0, allow_inf_nan=False)
    bottleneck: float = Field(default=1.0, ge=0, allow_inf_nan=False)
    complexity: float = Field(default=2.0, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def nonzero(self) -> "RiskWeights":
        if not any(self.model_dump().values()):
            raise ValueError("At least one risk weight must be positive.")
        return self


class ArchitectureFinding(Record):
    path: str
    score: float
    factors: dict[str, float]
    imports: int
    reverse_dependencies: int
    dependency_concentration: float
    degree_centrality: float
    betweenness: float
    decision_points: int
    cycle: tuple[str, ...]
    evidence: tuple[EvidenceReference, ...]


class ArchitectureResult(IntelligenceResult):
    weights: RiskWeights
    findings: tuple[ArchitectureFinding, ...]
    betweenness_sample: int | None


def assess(report: AnalysisReport, *, weights: RiskWeights | None = None) -> ArchitectureResult:
    weights = weights or RiskWeights()
    catalog = EvidenceCatalog(report)
    network = nx.DiGraph()
    network.add_nodes_from(sorted(report.module_graph.nodes))
    network.add_edges_from(sorted((edge.source, edge.target) for edge in report.module_graph.edges))
    paths = {
        symbol.id: symbol.location.path for symbol in report.symbols if symbol.kind == "module"
    }
    cycles = {node: group for group in report.module_graph.cyclic_components for node in group}
    degrees = {value.node: value.degree_centrality for value in report.module_graph.centrality}
    complexity: Counter[str] = Counter()
    evidence: dict[str, list[EvidenceReference]] = {}
    for symbol in report.symbols:
        complexity[symbol.location.path] += symbol.decision_points
    for edge in report.module_graph.edges:
        for item in edge.evidence:
            ref = catalog.reference(
                item.location.path,
                item.kind,
                f"{edge.source} -> {edge.target}",
                item.location.line,
                item.location.end_line,
            )
            for node in {edge.source, edge.target}:
                evidence.setdefault(node, []).append(ref)
    sample = 64 if len(network) > 64 else None
    bottleneck = nx.betweenness_centrality(network, k=sample, seed=0)
    max_imports = max((degree for _, degree in network.out_degree()), default=1) or 1
    max_dependents = max((degree for _, degree in network.in_degree()), default=1) or 1
    max_complexity = max(complexity.values(), default=1) or 1
    mass = max(network.number_of_edges(), 1)
    weight_map = weights.model_dump()
    # Rescale weights before summing so even very large finite weights stay finite.
    weight_map = {name: value / max(weight_map.values()) for name, value in weight_map.items()}
    total_weight = sum(weight_map.values())
    findings = []
    for node in network:
        path = paths[node]
        out_degree = int(network.out_degree(node))
        in_degree = int(network.in_degree(node))
        between = float(bottleneck[node])
        factors = {
            "cycle": float(node in cycles),
            "coupling": out_degree / max_imports,
            "dependents": in_degree / max_dependents,
            "bottleneck": between,
            "complexity": complexity[path] / max_complexity,
        }
        score = sum(factors[key] * weight_map[key] for key in factors) / total_weight
        findings.append(
            ArchitectureFinding(
                path=path,
                score=round(score, 6),
                factors=factors,
                imports=out_degree,
                reverse_dependencies=in_degree,
                dependency_concentration=in_degree / mass,
                degree_centrality=degrees[node],
                betweenness=between,
                decision_points=complexity[path],
                cycle=tuple(paths[member] for member in cycles.get(node, ())),
                evidence=(
                    catalog.reference(
                        path,
                        "metric",
                        f"{out_degree} outgoing, {in_degree} incoming dependencies, "
                        f"{complexity[path]} decision points",
                    ),
                    *evidence.get(node, ())[:12],
                ),
            )
        )
    return ArchitectureResult(
        snapshot=catalog.snapshot,
        weights=weights,
        betweenness_sample=sample,
        findings=tuple(sorted(findings, key=lambda item: (-item.score, item.path))),
        limitations=("Scores rank static architecture heuristics within this snapshot.",),
    )
