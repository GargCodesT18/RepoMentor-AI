"""Aggregate static analysis metrics."""

from collections import Counter

from repomentor.analysis.languages import grammar
from repomentor.core.models import (
    DEPENDENCY_KINDS,
    CodeMetrics,
    Coverage,
    LanguageCoverage,
    Manifest,
    ParseIssue,
    Relationship,
    Symbol,
)


def summarize(
    symbols: tuple[Symbol, ...],
    relationships: tuple[Relationship, ...],
    issues: tuple[ParseIssue, ...],
) -> CodeMetrics:
    counts = Counter(symbol.kind for symbol in symbols)
    statuses = Counter(relationship.status for relationship in relationships)
    return CodeMetrics(
        parsed_modules=counts["module"],
        parse_issues=len(issues),
        symbols_by_kind=dict(sorted(counts.items())),
        relationships_by_status=dict(sorted(statuses.items())),
        decision_points=sum(symbol.decision_points for symbol in symbols),
    )


def coverage(
    manifest: Manifest,
    symbols: tuple[Symbol, ...],
    relationships: tuple[Relationship, ...],
    issues: tuple[ParseIssue, ...],
) -> Coverage:
    modules = {item.location.path for item in symbols if item.kind == "module"}
    incomplete = {item.path for item in issues}
    languages: dict[str, Counter[str]] = {}
    excluded = 0
    for file in manifest.files:
        supported = grammar(file.path) is not None
        if not supported or file.status != "included":
            excluded += 1
        if not supported:
            continue
        counts = languages.setdefault(file.language, Counter())
        counts["supported"] += 1
        if file.status != "included":
            counts["excluded"] += 1
        elif file.path not in modules:
            counts["failed"] += 1
        elif file.path in incomplete:
            counts["partial"] += 1
        else:
            counts["parsed"] += 1
    statuses = Counter(
        item.status for item in relationships if item.reference.kind in DEPENDENCY_KINDS
    )
    return Coverage(
        by_language={
            lang: LanguageCoverage(**counts) for lang, counts in sorted(languages.items())
        },
        excluded_files=excluded,
        unresolved_dependencies=statuses["unresolved"],
        ambiguous_dependencies=statuses["ambiguous"],
    )
