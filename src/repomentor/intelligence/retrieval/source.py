"""Chunk verified snapshot text without importing analyzed code."""

import json
from collections.abc import Iterator
from pathlib import Path

from repomentor.core.config import Settings
from repomentor.core.errors import AnalysisError
from repomentor.core.models import AnalysisReport
from repomentor.intelligence.evidence import RepositoryGraph, fingerprint
from repomentor.intelligence.evidence.redaction import redact
from repomentor.intelligence.retrieval.models import Chunk, RetrievalSettings
from repomentor.repositories.archive import stored_archive_text
from repomentor.repositories.git import acquire, detect_git
from repomentor.repositories.inventory import (
    decode_text,
    inventory,
    repository_id,
    source_lines,
    stored_commit_text,
)


def _notebook(text: str) -> Iterator[tuple[int, list[str]]]:
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError):
        return
    if not isinstance(doc, dict) or not isinstance(doc.get("cells"), list):
        return
    for ordinal, cell in enumerate(doc["cells"], 1):
        if not isinstance(cell, dict):
            continue
        value = cell.get("source")
        if isinstance(value, list) and all(isinstance(item, str) for item in value):
            value = "".join(value)
        if isinstance(value, str):
            yield ordinal, source_lines(value)


def _windows(
    lines: list[str],
    start: int,
    stop: int,
    chars: int,
) -> Iterator[tuple[int, int, str]]:
    segment: list[str] = []
    length = 0
    first = start
    for idx in range(start, stop):
        line = lines[idx][:chars]
        if segment and length + len(line) > chars:
            yield first + 1, idx, "\n".join(segment)
            segment = []
            first, length = idx, 0
        segment.append(line)
        length += len(line) + 1
    if segment:
        yield first + 1, stop, "\n".join(segment)


def _sections(lines: list[str], starts: set[int]) -> Iterator[tuple[int, int]]:
    points = sorted({0, len(lines), *(start for start in starts if 0 <= start < len(lines))})
    yield from zip(points, points[1:], strict=False)


def chunks_for(
    report: AnalysisReport,
    graph: RepositoryGraph,
    source: str | Path,
    retrieval: RetrievalSettings,
    settings: Settings,
) -> tuple[tuple[Chunk, ...], tuple[str, ...]]:
    committed = report.manifest.mode == "commit"
    if report.manifest.mode == "archive":
        manifest = report.manifest
        data = stored_archive_text(Path(source), manifest, settings)
    else:
        with acquire(source, settings, revision=report.manifest.revision) as (root, identity):
            if identity is not None:
                settings = settings.model_copy(update={"partial": True})
            git = detect_git(root, settings)
            expected = report.manifest.revision
            revision: str | None
            if committed:
                if not git or not expected or git.revision(expected) != expected:
                    raise AnalysisError("Source does not contain the report revision.")
                revision = expected
            else:
                revision = (
                    git.run("rev-parse", "--verify", "HEAD", optional=True).decode("ascii").strip()
                    or None
                    if git
                    else None
                )
            if settings.partial and committed and git is not None:
                if repository_id(root, git, identity) != report.manifest.repository_id:
                    raise AnalysisError("Source repository differs from the stored snapshot.")
                manifest = report.manifest
                data = stored_commit_text(git, manifest, settings)
            else:
                manifest, data = inventory(
                    root, git, revision, committed, identity, settings, include_text=True
                )
    if manifest != report.manifest:
        raise AnalysisError(
            "Source inventory differs from the report snapshot. Reanalyze or use its revision."
        )
    chunks: list[Chunk] = []
    issues: set[str] = set(manifest.limitations)

    def retrieval_priority(path: str) -> tuple[int, str]:
        record = graph.catalog.files[path]
        return (
            0
            if Path(path).name.lower().startswith("readme")
            else 1
            if record.language in {"Python", "Jupyter"} or record.role == "documentation"
            else 2,
            path,
        )

    for path in sorted(data, key=retrieval_priority):
        raw = data[path]
        record = graph.catalog.files[path]
        if record.language not in {"Python", "Jupyter"} and record.role not in {
            "source",
            "test",
            "documentation",
        }:
            continue
        text = decode_text(raw, record.language)
        sections: Iterator[tuple[int | None, list[str], set[int]]]
        if record.language == "Jupyter":
            sections = ((cell, lines, set()) for cell, lines in _notebook(text))
        else:
            lines = source_lines(text)
            starts = (
                {
                    boundary
                    for symbol in graph.by_file[path]
                    for boundary in (symbol.location.line - 1, symbol.location.end_line)
                }
                if graph.by_file.get(path)
                else {idx for idx, line in enumerate(lines) if line.lstrip().startswith("#")}
            )
            sections = iter(((None, lines, starts),))
        for cell, lines, starts in sections:
            if cell is not None:
                graph.catalog.cells[(path, cell)] = len(lines)
            if any(len(line) > retrieval.chunk_chars for line in lines):
                issues.add("Long source lines were truncated to the configured chunk size.")
            lines = [redact(line) for line in lines]
            for start, stop in _sections(lines, starts):
                for first, last, excerpt in _windows(lines, start, stop, retrieval.chunk_chars):
                    if not excerpt.strip() or any(
                        0xD800 <= ord(char) <= 0xDFFF for char in excerpt
                    ):
                        continue
                    if len(chunks) == retrieval.max_chunks:
                        issues.add(
                            "The index reached its chunk limit. Later paths and spans were omitted."
                        )
                        return tuple(chunks), tuple(sorted(issues))
                    symbol_id = graph.at_line(path, first) if cell is None else None
                    label = graph.entities[symbol_id].name if symbol_id else "Notebook cell source"
                    evidence = graph.catalog.reference(
                        path, "source", label, first, last, cell=cell
                    )
                    digest = fingerprint(excerpt)
                    chunks.append(
                        Chunk(
                            id=fingerprint(evidence.id, digest),
                            source=evidence,
                            text=excerpt,
                            symbol_id=symbol_id,
                        )
                    )
    return tuple(chunks), tuple(sorted(issues))
