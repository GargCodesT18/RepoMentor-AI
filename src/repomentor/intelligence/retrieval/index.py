"""Snapshot-scoped hybrid retrieval and bounded graph expansion."""

import math
from pathlib import Path

from repomentor.core.config import Settings
from repomentor.core.errors import AnalysisError
from repomentor.core.models import AnalysisReport
from repomentor.intelligence.evidence import (
    EvidenceReference,
    RepositoryGraph,
    Snapshot,
    fingerprint,
)
from repomentor.intelligence.retrieval.embedding import Embedder
from repomentor.intelligence.retrieval.lexical import BM25
from repomentor.intelligence.retrieval.models import (
    Chunk,
    RetrievalHit,
    RetrievalResult,
    RetrievalSettings,
)
from repomentor.intelligence.retrieval.source import chunks_for

from .cache import CACHE_VERSION, read_cache, write_cache


def _unit_vectors(raw: object, count: int) -> tuple[tuple[float, ...], ...]:
    if not isinstance(raw, list) or len(raw) != count:
        raise ValueError("Incorrect embedding count.")
    vectors = []
    dimension = len(raw[0]) if raw and isinstance(raw[0], list) else 0
    if not 1 <= dimension <= 1024:
        raise ValueError("Unsupported embedding dimension.")
    for row in raw:
        if not isinstance(row, list) or len(row) != dimension:
            raise ValueError("Inconsistent embedding dimension.")
        if any(not isinstance(value, (int, float)) or not math.isfinite(value) for value in row):
            raise ValueError("Non-finite embedding.")
        norm = math.hypot(*row)
        if not norm or not math.isfinite(norm):
            raise ValueError("Invalid embedding norm.")
        vectors.append(tuple(float(value / norm) for value in row))
    return tuple(vectors)


class RepositoryIndex:
    def __init__(
        self,
        graph: RepositoryGraph,
        chunks: tuple[Chunk, ...],
        settings: RetrievalSettings,
        embedder: Embedder | None,
        vectors: tuple[tuple[float, ...], ...] | None,
        *,
        cache_hit: bool,
        limitations: tuple[str, ...],
    ) -> None:
        self.graph = graph
        self.chunks = chunks
        self.settings = settings
        self.embedder = embedder
        self.vectors = vectors
        self.cache_hit = cache_hit
        self.limitations = limitations
        self.by_id = {chunk.id: chunk for chunk in chunks}
        self.edge_ids = {
            ref.id for steps in graph.forward.values() for step in steps for ref in step.evidence
        }
        self.lexical = BM25([self._text(chunk) for chunk in chunks])
        self.by_file: dict[str, list[int]] = {}
        self.by_symbol: dict[str, list[int]] = {}
        for position, chunk in enumerate(chunks):
            self.by_file.setdefault(chunk.source.path, []).append(position)
            if chunk.symbol_id:
                self.by_symbol.setdefault(chunk.symbol_id, []).append(position)

    def accepts(self, result: RetrievalResult) -> bool:
        """Check worker results against the local snapshot before exposing evidence."""
        catalog = self.graph.catalog
        if (
            result.snapshot != catalog.snapshot
            or result.indexed_chunks != len(self.chunks)
            or len(result.hits) > 50
            or not 0 <= result.context_bytes <= 100_000
        ):
            return False
        used = 0
        seen = set()
        for hit in result.hits:
            if hit.chunk.id in seen or self.by_id.get(hit.chunk.id) != hit.chunk:
                return False
            if any(
                ref.id not in self.edge_ids or not catalog.accepts(ref)
                for ref in hit.graph_evidence
            ):
                return False
            if any(
                not math.isfinite(value) or value < 0
                for value in (hit.score, hit.lexical, hit.semantic, hit.graph)
            ):
                return False
            used += len(hit.chunk.text.encode("utf-8"))
            seen.add(hit.chunk.id)
        return used == result.context_bytes

    @staticmethod
    def _text(chunk: Chunk) -> str:
        return f"{chunk.source.path}\n{chunk.source.detail}\n{chunk.text}"

    def _semantic(self, question: str) -> dict[int, float]:
        if self.embedder is None or self.vectors is None:
            return {}
        (query,) = _unit_vectors(self.embedder.encode([question], query=True), 1)
        return {
            index: max(0.0, min(1.0, math.fsum(a * b for a, b in zip(query, vector, strict=True))))
            for index, vector in enumerate(self.vectors)
        }

    def _expand(
        self,
        base: dict[int, float],
        top_k: int,
    ) -> dict[int, tuple[float, tuple[EvidenceReference, ...]]]:
        expansions: dict[int, tuple[float, tuple[EvidenceReference, ...]]] = {}
        for index in sorted(base, key=lambda i: (-base[i], self.chunks[i].id))[: min(8, top_k)]:
            chunk = self.chunks[index]
            root = self.graph.module_id(chunk.source.path)
            nodes = {root, chunk.symbol_id} - {None}
            for node in sorted(value for value in nodes if value is not None):
                for step in (
                    *self.graph.forward.get(node, ())[:12],
                    *self.graph.reverse.get(node, ())[:12],
                ):
                    target = self.graph.entities[step.target]
                    positions = self.by_symbol.get(step.target) or (
                        self.by_file.get(target.path, []) if target.kind == "module" else []
                    )
                    for position in positions[:2]:
                        if position == index:
                            continue
                        score = self.settings.graph_bonus * base[index]
                        if score > expansions.get(position, (0.0, ()))[0]:
                            expansions[position] = (score, step.evidence)
        return expansions

    def search(
        self,
        question: str,
        *,
        top_k: int = 8,
        max_context_bytes: int = 12_000,
        expand_graph: bool = True,
    ) -> RetrievalResult:
        if not question.strip() or len(question) > 2000 or not 1 <= top_k <= 50:
            raise AnalysisError(
                "Use a nonempty query of up to 2000 characters and a top_k of 1–50."
            )
        if not 1 <= max_context_bytes <= 100_000:
            raise AnalysisError("Context budget must be between 1 and 100000 UTF-8 bytes.")
        lexical = self.lexical.score(question)
        notes = list(self.limitations)
        try:
            semantic = self._semantic(question)
        except Exception:
            # Optional backend failures must not prevent lexical retrieval.
            semantic = {}
            notes.append("Query embeddings failed. Lexical retrieval was used.")
        weight = self.settings.lexical_weight if semantic else 1.0
        base = {
            index: weight * lexical.get(index, 0.0) + (1 - weight) * semantic.get(index, 0.0)
            for index in lexical.keys() | semantic.keys()
        }
        base = {index: score for index, score in base.items() if score > 0}
        expanded = self._expand(base, top_k) if expand_graph else {}
        ranked = sorted(
            base.keys() | expanded.keys(),
            key=lambda index: (
                -base.get(index, 0.0) - expanded.get(index, (0.0, ()))[0],
                self.chunks[index].id,
            ),
        )
        results = []
        used = 0
        seen: set[tuple[str, str]] = set()
        for index in ranked:
            chunk = self.chunks[index]
            size = len(chunk.text.encode("utf-8"))
            # Keep distinct cell/file citations available in the index. Deduplicate repeated file text in context.
            dedupe = chunk.source.path, chunk.text
            if used + size > max_context_bytes or dedupe in seen:
                continue
            graph, evidence = expanded.get(index, (0.0, ()))
            results.append(
                RetrievalHit(
                    chunk=chunk,
                    score=round(base.get(index, 0.0) + graph, 6),
                    lexical=round(lexical.get(index, 0.0), 6),
                    semantic=round(semantic.get(index, 0.0), 6),
                    graph=round(graph, 6),
                    graph_evidence=evidence,
                )
            )
            used += size
            seen.add(dedupe)
            if len(results) == top_k:
                break
        return RetrievalResult(
            snapshot=self.graph.catalog.snapshot,
            mode="hybrid" if semantic else "lexical",
            indexed_chunks=len(self.chunks),
            context_bytes=used,
            cache_hit=self.cache_hit,
            hits=tuple(results),
            limitations=tuple(notes),
        )


def build_index(
    report: AnalysisReport,
    source: str | Path,
    *,
    cache_dir: Path | None = None,
    embedder: Embedder | None = None,
    retrieval: RetrievalSettings | None = None,
    settings: Settings | None = None,
    graph: RepositoryGraph | None = None,
) -> RepositoryIndex:
    config = retrieval or RetrievalSettings()
    if graph is None:
        graph = RepositoryGraph(report)
    elif graph.catalog.snapshot != Snapshot.from_report(report):
        raise AnalysisError("Graph and index must use the same snapshot.")
    chunks, initial_notes = chunks_for(
        report, graph, source, config, settings or Settings.from_environment()
    )
    notes = list(initial_notes)
    key = None
    if embedder is not None:
        try:
            key = embedder.cache_key
        except Exception:
            notes.append("Embedding backend is unavailable. Lexical retrieval was used.")
            embedder = None
    signature = fingerprint(
        CACHE_VERSION,
        report.analyzer_version,
        graph.catalog.snapshot.model_dump(mode="json"),
        key,
        [chunk.id for chunk in chunks],
    )
    # The signature already includes repository identity. A second hash directory can exceed MAX_PATH.
    path = cache_dir / f"{signature}.json" if cache_dir else None
    vectors = None
    cache_hit = False
    if path is not None:
        try:
            raw = read_cache(path, signature, chunks)
            if raw is not None:
                if embedder is None:
                    raise ValueError("Unexpected cached embeddings.")
                vectors = _unit_vectors(raw, len(chunks))
            cache_hit = embedder is None or not chunks or vectors is not None
        except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
            pass
    if embedder is not None and chunks and vectors is None:
        try:
            vectors = _unit_vectors(
                embedder.encode([RepositoryIndex._text(chunk) for chunk in chunks]), len(chunks)
            )
        except Exception:
            notes.append("Document embeddings are unavailable. Lexical retrieval was used.")
    if path is not None and not cache_hit:
        try:
            write_cache(path, signature, chunks, vectors)
        except OSError:
            notes.append("The retrieval cache could not be written.")
    return RepositoryIndex(
        graph,
        chunks,
        config,
        embedder,
        vectors,
        cache_hit=cache_hit,
        limitations=tuple(notes),
    )
