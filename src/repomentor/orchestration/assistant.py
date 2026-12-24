"""One bounded plan per question. Only the caller can enable a hosted provider."""

import re
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import ValidationError

from repomentor.agents.repository import guide
from repomentor.core.errors import AnalysisError
from repomentor.core.models import AnalysisReport, Record
from repomentor.intelligence.evidence import EvidenceReference, Snapshot
from repomentor.intelligence.evidence.redaction import redact
from repomentor.intelligence.explanations import (
    ExplanationResult,
    ExplanationSettings,
    Provider,
    explain,
)
from repomentor.intelligence.impact import simulate
from repomentor.intelligence.investigation import FRAME, LOG_LOCATION, investigate
from repomentor.intelligence.retrieval import RepositoryIndex, RetrievalResult


@dataclass(frozen=True)
class Context:
    report: AnalysisReport
    index: RepositoryIndex

    def __post_init__(self) -> None:
        if Snapshot.from_report(self.report) != self.index.graph.catalog.snapshot:
            raise AnalysisError("Report and search index must share a snapshot.")


class Answer(Record):
    retrieval: RetrievalResult
    explanation: ExplanationResult | None
    summary: str
    trace: tuple[str, ...]


def _route(
    context: Context, question: str, trace: list[str]
) -> tuple[str, tuple[EvidenceReference, ...]]:
    graph = context.index.graph
    target = re.fullmatch(r"impact\s+(.+?)(?::([0-9]{1,9}))?", question, re.I)
    if target:
        trace.append("impact")
        line = int(target[2]) if target[2] else None
        impact = simulate(graph, target[1], line=line)
        refs = tuple(
            ref
            for row in impact.affected[:4]
            for ref in (
                *row.evidence,
                *(ref for step in row.path.steps for ref in step.evidence[:1]),
            )
        )
        paths = ", ".join(dict.fromkeys(row.entity.path for row in impact.affected[:4]))
        message = f"Static traversal found {len(impact.affected)} potentially affected targets."
        if impact.truncated:
            message += " Results are partial because traversal reached its limit."
        changed = tuple(graph.source(node.id) for node in impact.changed[:4])
        return message + (f" Inspect {paths}." if paths else ""), (*refs, *changed)
    if FRAME.search(question) or LOG_LOCATION.search(question):
        trace.append("investigate")
        investigation = investigate(graph, question)
        if not investigation.findings:
            return "No matching location was found in this snapshot.", ()
        first = investigation.findings[0]
        return (
            f"Inspect {first.entity.name} in {first.entity.path}. {first.reason}.",
            (*first.evidence, *(ref for step in first.path.steps for ref in step.evidence[:1])),
        )
    if re.search(r"\bwhere (?:should |do |can )?i start\b", question, re.I) or re.fullmatch(
        r"(?:(?:what|where) (?:is|are) |show (?:me )?|give me )?"
        r"(?:(?:the|a) )?(?:entry points?|reading order|repository overview)"
        r"(?: (?:in|for|of) (?:this|the) (?:repo|repository|codebase))?[.?!]*",
        question,
        re.I,
    ):
        trace.append("guide")
        overview = guide(context.report)
        points = overview.reading_order[:4]
        sources = tuple(
            graph.catalog.reference(p.path, "source", p.reason, p.line, p.line)
            for p in points
            if (graph.catalog.files[p.path].lines or 0) >= p.line
        )
        order = " → ".join(p.path for p in points)
        return overview.summary + (f" Start with {order}." if order else ""), sources
    return "", ()


def answer(
    context: Context,
    question: str,
    *,
    interpret: bool = True,
    top_k: int = 8,
    semantic: Callable[[], RetrievalResult | None] | None = None,
    provider: Provider | None = None,
) -> Answer:
    question = question.strip()
    if not question or len(question) > 2000:
        raise AnalysisError("Enter a question of 1 to 2000 characters.")
    trace: list[str] = []
    index = context.index
    summary = ""
    findings: tuple[EvidenceReference, ...] = ()
    if interpret:
        try:
            summary, findings = _route(context, question, trace)
        except AnalysisError:
            trace.append("unmapped")
            summary = "Could not map that target. Check the exact snapshot path or symbol."
    retrieved = None
    if semantic:
        trace.append("semantic")
        try:
            candidate = semantic()
            if candidate is not None and len(candidate.hits) <= top_k and index.accepts(candidate):
                retrieved = candidate
        except (OSError, RuntimeError, ValueError, AnalysisError):
            trace.append("semantic_failed")
    if retrieved is None:
        retrieved = index.search(question, top_k=top_k)
        if semantic:
            note = "Semantic inference was unavailable within the service budget. Lexical evidence is shown."
            retrieved = retrieved.model_copy(update={"limitations": (*retrieved.limitations, note)})
    trace.append(retrieved.mode)
    if not summary:
        if retrieved.hits:
            source = retrieved.hits[0].chunk.source
            summary = (
                f"Strongest match in {source.path}, lines {source.start_line}–{source.end_line}."
            )
        else:
            summary = "No matching evidence. Try a file path or identifier."
    explanation = None
    if interpret:
        settings = None
        if provider:
            try:
                settings = ExplanationSettings.from_environment()
            except ValidationError:
                trace.append("invalid_provider_settings")
                provider = None
        explanation = explain(
            index,
            question,
            provider=provider,
            settings=settings,
            findings=findings,
            retrieved=retrieved,
        )
        trace.append(explanation.status)
    return Answer(
        retrieval=retrieved, explanation=explanation, summary=redact(summary), trace=tuple(trace)
    )
