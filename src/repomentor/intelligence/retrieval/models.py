"""Typed retrieval configuration, source chunks, and results."""

from typing import Literal

from pydantic import Field

from repomentor.core.models import Record
from repomentor.intelligence.evidence import EvidenceReference, IntelligenceResult


class RetrievalSettings(Record):
    chunk_chars: int = Field(default=1600, ge=200, le=3000)
    max_chunks: int = Field(default=2000, ge=1, le=3000)
    lexical_weight: float = Field(default=0.55, ge=0, le=1)
    graph_bonus: float = Field(default=0.12, ge=0, le=0.25)


class Chunk(Record):
    id: str
    source: EvidenceReference
    text: str
    symbol_id: str | None = None


class RetrievalHit(Record):
    chunk: Chunk
    score: float
    lexical: float
    semantic: float
    graph: float
    graph_evidence: tuple[EvidenceReference, ...] = ()


class RetrievalResult(IntelligenceResult):
    mode: Literal["hybrid", "lexical"]
    indexed_chunks: int
    context_bytes: int
    cache_hit: bool
    hits: tuple[RetrievalHit, ...]
