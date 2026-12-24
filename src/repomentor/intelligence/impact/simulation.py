"""Trace potential effects of a change through reverse static relationships."""

import re
from collections import defaultdict
from typing import Literal

from repomentor.core.errors import AnalysisError
from repomentor.core.models import AnalysisReport, Record
from repomentor.intelligence.evidence import (
    Entity,
    EvidenceReference,
    GraphPath,
    IntelligenceResult,
    RepositoryGraph,
)
from repomentor.repositories.inventory import safe_path

HUNK = re.compile(r"^@@ -\d{1,9}(?:,(\d{1,9}))? \+(\d{1,9})(?:,(\d{1,9}))? @@")


class ImpactFinding(Record):
    entity: Entity
    distance: int
    path: GraphPath
    priority: float
    confidence: Literal["higher", "limited"]
    uncertain_relationships: int
    reason: str
    evidence: tuple[EvidenceReference, ...]


class ImpactResult(IntelligenceResult):
    changed: tuple[Entity, ...]
    uncertain_by_changed_id: dict[str, int]
    affected: tuple[ImpactFinding, ...]
    tests: tuple[ImpactFinding, ...]
    unmapped: tuple[str, ...] = ()
    truncated: bool


def _diff_seeds(graph: RepositoryGraph, patch: str) -> tuple[set[str], set[str]]:
    if len(patch) > 1_000_000:
        raise AnalysisError("Patch exceeds the supported size.")
    path = ""
    old_path = ""
    line = old_remaining = new_remaining = 0
    roots: set[str] = set()
    unknown: set[str] = set()
    for row in patch.splitlines():
        if row.startswith("diff --git "):
            path = old_path = ""
            old_remaining = new_remaining = 0
            continue
        match = HUNK.match(row)
        if match:
            old_remaining, line, new_remaining = (
                int(match[1] or "1"),
                int(match[2]),
                int(match[3] or "1"),
            )
            continue
        if old_remaining or new_remaining:
            marker = row[:1]
            if marker == "+" and new_remaining and path:
                node = graph.at_line(path, line)
                if node is None:
                    unknown.add(path)
                else:
                    roots.add(node)
            if marker == "-" and old_remaining and path:
                # Deleted lines have no postimage location. Keep the file as a coarse seed.
                roots.add(graph.module_id(path))
            if marker in {"+", " "} and new_remaining:
                new_remaining -= 1
                line += 1
            if marker in {"-", " "} and old_remaining:
                old_remaining -= 1
            continue
        if row.startswith("--- "):
            old_path = row[4:].split("\t", 1)[0].removeprefix("a/")
        if row.startswith("+++ "):
            path = row[4:].split("\t", 1)[0].removeprefix("b/")
            if path not in graph.catalog.files:
                missing = old_path if path == "/dev/null" else path
                unknown.add(missing if safe_path(missing) else "<unsupported diff path>")
                path = ""
    return roots, unknown


def simulate(
    report: AnalysisReport | RepositoryGraph,
    target: str | None = None,
    *,
    line: int | None = None,
    patch: str | None = None,
    hops: int = 3,
    max_nodes: int = 500,
) -> ImpactResult:
    graph = report if isinstance(report, RepositoryGraph) else RepositoryGraph(report)
    if line is not None and target is None:
        raise AnalysisError("Changed line requires a file target.")
    roots = set(graph.select(target, line)) if target is not None else set()
    unmapped: set[str] = set()
    if patch:
        new_roots, unmapped = _diff_seeds(graph, patch)
        roots.update(new_roots)
    descendants = [node for node in roots if graph.entities[node].kind == "class"]
    if descendants:
        children: dict[str, list[str]] = defaultdict(list)
        for symbol in graph.symbols.values():
            if symbol.parent_id is not None:
                children[symbol.parent_id].append(symbol.id)
        while descendants:
            node = descendants.pop()
            roots.add(node)
            descendants.extend(children[node])
    if not roots and not unmapped:
        raise AnalysisError("Supply a target or a unified Git diff with mapped new-side hunks.")
    walk = graph.walk(roots, reverse=True, hops=hops, max_nodes=max_nodes)
    changed_files = {graph.entities[node].path for node in roots}
    ranked = []
    for node, path in walk.paths.items():
        if node in roots:
            continue
        if path.steps[-1].relation == "file_scope" and graph.entities[node].path in changed_files:
            continue
        uncertain = sum(
            graph.uncertain.get(item, 0) for item in (path.root, *(s.target for s in path.steps))
        ) + sum(step.conditional for step in path.steps)
        scope = any(step.relation == "file_scope" for step in path.steps)
        distance = len(path.steps)
        score = (0.65 if scope else 1.0) / (distance * (1 + 0.15 * min(uncertain, 10)))
        ranked.append(
            ImpactFinding(
                entity=graph.entities[node],
                distance=distance,
                path=path,
                priority=round(score, 6),
                confidence="limited" if scope or uncertain else "higher",
                uncertain_relationships=uncertain,
                reason="Includes file-level propagation"
                if scope
                else "Reverse static calls or dependencies",
                evidence=(graph.source(node),),
            )
        )
    ranked.sort(key=lambda item: (-item.priority, item.distance, item.entity.id))
    return ImpactResult(
        snapshot=graph.catalog.snapshot,
        changed=tuple(graph.entities[node] for node in sorted(roots)),
        uncertain_by_changed_id={node: graph.uncertain.get(node, 0) for node in sorted(roots)},
        affected=tuple(ranked),
        tests=tuple(
            item for item in ranked if graph.catalog.files[item.entity.path].role == "test"
        ),
        unmapped=tuple(sorted(unmapped)),
        truncated=walk.truncated,
        limitations=(
            "Static reachability indicates potential impact. Unresolved targets are excluded from paths.",
            "Diff mapping uses added lines on the new side and file-level seeds for deletions.",
        ),
    )
