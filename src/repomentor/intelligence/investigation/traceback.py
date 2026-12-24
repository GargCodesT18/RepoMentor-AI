"""Rank candidate fault locations from traceback and static graph evidence."""

import re
from pathlib import PurePosixPath

from repomentor.core.errors import AnalysisError
from repomentor.core.models import AnalysisReport, Record
from repomentor.intelligence.evidence import (
    Entity,
    EvidenceReference,
    GraphPath,
    IntelligenceResult,
    RepositoryGraph,
)

FRAME = re.compile(r'^\s*File "([^"\r\n]+)", line ([0-9]{1,9})(?:, in .*)?$', re.MULTILINE)
LOG_LOCATION = re.compile(
    r"(?mi)(?:^|[\s(])([^\s<>()]+\.(?:pyi?|[cm]?[jt]sx?|java|c|cpp|cc|cxx|h|hpp|hh|hxx))"
    r":([0-9]{1,9})(?=[:\s)]|$)"
)


class InvestigationFinding(Record):
    entity: Entity
    score: float
    reason: str
    evidence: tuple[EvidenceReference, ...]
    path: GraphPath


class InvestigationResult(IntelligenceResult):
    observations: tuple[EvidenceReference, ...]
    findings: tuple[InvestigationFinding, ...]
    unmatched_frames: int
    truncated: bool


def investigate(
    report: AnalysisReport | RepositoryGraph,
    symptom: str,
    *,
    suspected: tuple[str, ...] = (),
    hops: int = 2,
    max_nodes: int = 300,
) -> InvestigationResult:
    if len(symptom) > 128_000 or len(suspected) > 100:
        raise AnalysisError("Investigation input exceeds the supported size.")
    graph = report if isinstance(report, RepositoryGraph) else RepositoryGraph(report)
    matches = [*FRAME.finditer(symptom), *LOG_LOCATION.finditer(symptom)]
    matches.sort(key=lambda match: match.start())
    frames: dict[str, list[EvidenceReference]] = {}
    observations = []
    unmatched = 0
    for match in matches[-100:]:
        path = graph.match_path(match[1])
        if path is None and PurePosixPath(match[1]).name == match[1] and match[1].endswith(".java"):
            candidates = [
                name for name in graph.catalog.files if PurePosixPath(name).name == match[1]
            ]
            if len(candidates) == 1:
                path = candidates[0]
        line = int(match[2])
        node = graph.at_line(path, line) if path else None
        if path is None or node is None:
            unmatched += 1
            continue
        evidence = graph.catalog.reference(
            path, "traceback", "User-reported stack or log location", line, line
        )
        observations.append(evidence)
        frames.setdefault(node, []).append(evidence)
        # Move a repeated frame to its most recent position.
        frames[node] = frames.pop(node)
    suspects = {node for target in suspected for node in graph.select(target)[:1]}
    # Restrict text matching to meaningful identifier tokens. Avoid echoing raw logs.
    tokens = set(re.findall(r"[A-Za-z_][A-Za-z_0-9]{3,}", symptom.lower()))
    identifiers = {
        node
        for node, entity in graph.entities.items()
        if re.split(r"\.|::", entity.name)[-1].lower() in tokens
        or PurePosixPath(entity.path).stem.lower() in tokens
    }
    limit = min(max_nodes, 100)
    anchors = [
        *reversed(frames),
        *sorted(suspects - frames.keys()),
        *sorted(identifiers - suspects - frames.keys()),
    ]
    selected = anchors[:limit]
    walk = graph.walk(selected, reverse=False, hops=hops, max_nodes=max_nodes)
    frame_rank = {node: ordinal for ordinal, node in enumerate(reversed(frames))}
    findings = []
    for node, trace in walk.paths.items():
        distance = len(trace.steps)
        if node in frames:
            score = 10 / (1 + 0.2 * frame_rank[node])
            reason = "Mapped user-reported stack or log location"
        elif node in suspects:
            score, reason = 4.0, "User-selected suspect"
        elif node in identifiers and not distance:
            score, reason = 1.5, "Identifier appears in the symptom text"
        else:
            certainty = (
                0.65
                if any(step.relation == "file_scope" or step.conditional for step in trace.steps)
                else 1.0
            )
            score = 3 * certainty / (1 + distance + 0.15 * min(graph.uncertain.get(node, 0), 10))
            reason = "Static callee or dependency reachable from an observed or suspected location"
        findings.append(
            InvestigationFinding(
                entity=graph.entities[node],
                score=round(score, 6),
                reason=reason,
                path=trace,
                evidence=(*frames.get(node, ()), graph.source(node)),
            )
        )
    return InvestigationResult(
        snapshot=graph.catalog.snapshot,
        observations=tuple(observations),
        findings=tuple(sorted(findings, key=lambda item: (-item.score, item.entity.id))),
        unmatched_frames=unmatched,
        truncated=walk.truncated or len(anchors) > limit or len(matches) > 100,
        limitations=(
            "Stack and log locations are user-reported observations. Candidate rankings are heuristic.",
            "Only matching repository paths and supported static relationships contribute to traversal.",
        ),
    )
