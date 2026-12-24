"""Measure first-parent changes, temporal patterns, and file co-change."""

import os
from collections import Counter
from datetime import datetime, timedelta, timezone
from itertools import combinations
from pathlib import Path

from pydantic import Field

from repomentor.core.config import Settings
from repomentor.core.errors import AnalysisError
from repomentor.core.models import AnalysisReport, Record
from repomentor.intelligence.evidence import EvidenceCatalog, EvidenceReference, IntelligenceResult
from repomentor.repositories.git import Git, acquire, detect_git
from repomentor.repositories.inventory import repository_id

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
DIFF_OPTIONS = ("--name-only", "-z", "--no-ext-diff", "--no-textconv", "--no-renames")


class HotspotFinding(Record):
    path: str
    commits: int
    recent_commits: int
    decision_points: int
    score: float
    months: dict[str, int]
    evidence: tuple[EvidenceReference, ...]


class CoChange(Record):
    left: str
    right: str
    commits: int = Field(ge=2)
    evidence: tuple[EvidenceReference, ...]


class EvolutionResult(IntelligenceResult):
    commits_seen: int
    commits_compared: int
    shallow: bool
    skipped_cochange_commits: int
    monthly_commits: dict[str, int]
    hotspots: tuple[HotspotFinding, ...]
    co_changes: tuple[CoChange, ...]


def _paths(git: Git, commit: str, parent: str | None) -> set[str] | None:
    if parent:
        raw, truncated = git.prefix("diff", *DIFF_OPTIONS, parent, commit, "--", limit=2_000_000)
    else:
        raw, truncated = git.prefix(
            "diff-tree",
            "--root",
            "--no-commit-id",
            "-r",
            *DIFF_OPTIONS,
            commit,
            "--",
            limit=2_000_000,
        )
    if truncated:
        return None
    return {os.fsdecode(path) for path in raw.split(b"\0") if path}


def analyze_evolution(
    report: AnalysisReport,
    source: str | Path,
    *,
    limit: int = 40,
    settings: Settings | None = None,
) -> EvolutionResult:
    if not 1 <= limit <= 500:
        raise AnalysisError("Use a history limit from 1 to 500.")
    settings = settings or Settings.from_environment()
    catalog = EvidenceCatalog(report)
    revision = report.manifest.revision
    notes = [
        "First-parent commit comparisons use UTC commit months. Renames count as separate paths.",
        "Hotspots consider paths present in the selected snapshot. Complexity uses its static analysis.",
    ]
    if revision is None or report.manifest.mode == "archive":
        return EvolutionResult(
            snapshot=catalog.snapshot,
            commits_seen=0,
            commits_compared=0,
            shallow=False,
            skipped_cochange_commits=0,
            monthly_commits={},
            hotspots=(),
            co_changes=(),
            limitations=(*notes, "Commit history is unavailable for this snapshot."),
        )
    frequency: Counter[str] = Counter()
    recent: Counter[str] = Counter()
    monthly: Counter[str] = Counter()
    file_months = {path: Counter[str]() for path in catalog.files}
    pairs: Counter[tuple[str, str]] = Counter()
    compared = skipped = oversized = 0
    with acquire(source, settings, revision=revision) as (root, identity):
        git = detect_git(root, settings)
        if git is None or repository_id(root, git, identity) != catalog.snapshot.repository_id:
            raise AnalysisError("History source does not match the report repository.")
        if git.revision(revision) != revision:
            raise AnalysisError("History source does not contain the report revision.")
        shallow = git.run("rev-parse", "--is-shallow-repository").strip() == b"true"
        records = (
            git.run(
                "rev-list",
                "--first-parent",
                "--timestamp",
                "--parents",
                f"--max-count={limit}",
                revision,
            )
            .decode("ascii")
            .splitlines()
        )
        if len(records) == limit:
            notes.append("History was bounded by the requested commit window.")
        if shallow:
            notes.append(
                "Shallow history may omit parents. Parentless commits are excluded conservatively."
            )
        for index, row in enumerate(records):
            stamp, commit, *parents = row.split()
            if shallow and not parents:
                continue
            paths = _paths(git, commit, parents[0] if parents else None)
            if paths is None:
                oversized += 1
                continue
            changed = paths & catalog.files.keys()
            compared += 1
            try:
                month = (EPOCH + timedelta(seconds=int(stamp))).strftime("%Y-%m")
            except OverflowError:
                month = "unknown"
            monthly[month] += 1
            frequency.update(changed)
            if index < (len(records) + 1) // 2:
                recent.update(changed)
            for path in changed:
                file_months[path][month] += 1
            if len(changed) <= 64 and len(pairs) < 50_000:
                pairs.update(combinations(sorted(changed), 2))
            else:
                skipped += 1
    if oversized:
        notes.append(
            f"{oversized} commit comparisons exceeded the diff byte limit and were omitted."
        )
    if compared < 2:
        notes.append("Fewer than two comparable commits are available for co-change.")
    if skipped:
        notes.append("Large commits or the co-change pair budget limited co-change counting.")
    complexity: Counter[str] = Counter()
    for symbol in report.symbols:
        complexity[symbol.location.path] += symbol.decision_points
    maximum = max(complexity.values(), default=1) or 1
    hotspots = [
        HotspotFinding(
            path=path,
            commits=count,
            recent_commits=recent[path],
            decision_points=complexity[path],
            score=round((count / compared) * (0.5 + 0.5 * complexity[path] / maximum), 6),
            months=dict(sorted(file_months[path].items())),
            evidence=(
                catalog.reference(
                    path, "history", f"Changed in {count} of {compared} compared commits"
                ),
                catalog.reference(path, "metric", f"{complexity[path]} decision points"),
            ),
        )
        for path, count in frequency.items()
    ]
    co_changes = [
        CoChange(
            left=left,
            right=right,
            commits=count,
            evidence=tuple(
                catalog.reference(path, "history", f"Co-changed in {count} compared commits")
                for path in (left, right)
            ),
        )
        for (left, right), count in sorted(pairs.items(), key=lambda item: (-item[1], item[0]))[
            :100
        ]
        if count >= 2
    ]
    return EvolutionResult(
        snapshot=catalog.snapshot,
        commits_seen=len(records),
        commits_compared=compared,
        shallow=shallow,
        skipped_cochange_commits=skipped,
        monthly_commits=dict(sorted(monthly.items())),
        hotspots=tuple(sorted(hotspots, key=lambda item: (-item.score, -item.commits, item.path))),
        co_changes=tuple(co_changes),
        limitations=tuple(notes),
    )
