"""Evaluate the same bounded hits that are available to an explanation."""

from typing import Literal

from pydantic import Field, model_validator

from repomentor.core.errors import AnalysisError
from repomentor.core.models import Record
from repomentor.intelligence.retrieval import RepositoryIndex
from repomentor.intelligence.retrieval.models import RetrievalHit


class RelevantSpan(Record):
    path: str
    line: int = Field(ge=1)
    cell: int | None = Field(default=None, ge=1)

    def matches(self, hit: RetrievalHit) -> bool:
        source = hit.chunk.source
        return (
            source.path == self.path
            and source.cell == self.cell
            and source.start_line is not None
            and source.end_line is not None
            and source.start_line <= self.line <= source.end_line
        )


class RetrievalCase(Record):
    question: str = Field(min_length=1, max_length=2000)
    relevant_paths: tuple[str, ...]
    relevant_spans: tuple[RelevantSpan, ...] = ()
    category: str = "general"

    @model_validator(mode="after")
    def spans_match_paths(self) -> "RetrievalCase":
        if any(span.path not in self.relevant_paths for span in self.relevant_spans):
            raise ValueError("Every labeled span must belong to a relevant path.")
        if len(set(self.relevant_spans)) != len(self.relevant_spans):
            raise ValueError("Each relevant span must be unique.")
        return self


class CaseScore(Record):
    question: str
    category: str
    mode: Literal["lexical", "hybrid"]
    recall: float | None
    reciprocal_rank: float | None
    span_recall: float | None
    no_hit: bool
    ranked_paths: tuple[str, ...]


class Evaluation(Record):
    k: int
    max_context_bytes: int
    recall_at_k: float | None
    mrr_at_k: float | None
    span_recall_at_k: float | None
    negative_no_hit_rate: float | None
    cases: tuple[CaseScore, ...]


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def evaluate(
    index: RepositoryIndex,
    cases: tuple[RetrievalCase, ...],
    *,
    k: int = 5,
    max_context_bytes: int = 12_000,
    expand_graph: bool = True,
) -> Evaluation:
    if not cases or not 1 <= k <= 20:
        raise AnalysisError("Evaluation needs labeled cases and a cutoff from 1 to 20.")
    rows = []
    for case in cases:
        targets = set(case.relevant_paths)
        if not targets <= index.graph.catalog.files.keys():
            raise AnalysisError("Evaluation includes a path outside the report snapshot.")
        for span in case.relevant_spans:
            catalog = index.graph.catalog
            file = catalog.files[span.path]
            line_count = catalog.cells.get((span.path, span.cell)) if span.cell else file.lines
            if line_count is None or span.line > line_count:
                raise AnalysisError("A labeled span is outside the indexed source.")
        result = index.search(
            case.question,
            top_k=k,
            max_context_bytes=max_context_bytes,
            expand_graph=expand_graph,
        )
        hits = result.hits
        paths = tuple(dict.fromkeys(hit.chunk.source.path for hit in hits))
        rank = next((n for n, hit in enumerate(hits, 1) if hit.chunk.source.path in targets), None)
        spans = set(
            (span.path, span.line, span.cell)
            for span in case.relevant_spans
            if any(span.matches(hit) for hit in hits)
        )
        rows.append(
            CaseScore(
                question=case.question,
                category=case.category,
                mode=result.mode,
                recall=len(targets.intersection(paths)) / len(targets) if targets else None,
                reciprocal_rank=(1 / rank if rank else 0.0) if targets else None,
                span_recall=len(spans) / len(case.relevant_spans) if case.relevant_spans else None,
                no_hit=not hits,
                ranked_paths=paths,
            )
        )
    return Evaluation(
        k=k,
        max_context_bytes=max_context_bytes,
        recall_at_k=_mean([row.recall for row in rows if row.recall is not None]),
        mrr_at_k=_mean([row.reciprocal_rank for row in rows if row.reciprocal_rank is not None]),
        span_recall_at_k=_mean([row.span_recall for row in rows if row.span_recall is not None]),
        negative_no_hit_rate=_mean([float(row.no_hit) for row in rows if row.recall is None]),
        cases=tuple(rows),
    )
