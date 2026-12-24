"""Read-only snapshot access and intelligence orchestration."""

import hashlib
import os
import re
from functools import lru_cache
from html import escape
from itertools import chain, islice
from threading import BoundedSemaphore, Lock

from fastapi import HTTPException
from pydantic import BaseModel

from apps.api.config import ServerSettings
from apps.api.contracts import Metadata, Question, SourceExcerpt, Target
from apps.api.graph import GraphPages, GraphView, entity
from apps.api.semantic import SemanticWorker
from apps.api.store import Store
from repomentor.core.models import ANALYZER_VERSION, AnalysisReport, ReferenceKind
from repomentor.intelligence.architecture import ArchitectureResult
from repomentor.intelligence.evidence import Entity, RepositoryGraph, Snapshot
from repomentor.intelligence.evidence.redaction import redact
from repomentor.intelligence.explanations import OpenRouter
from repomentor.intelligence.git_evolution import EvolutionResult
from repomentor.intelligence.retrieval import RepositoryIndex, build_index
from repomentor.intelligence.retrieval.models import RetrievalResult
from repomentor.intelligence.retrieval.source import _notebook
from repomentor.orchestration import Answer as Answer
from repomentor.orchestration import Context, answer
from repomentor.repositories.archive import read_source
from repomentor.repositories.git import Git
from repomentor.repositories.inventory import decode_text, safe_path, source_lines


class SnapshotBundle(BaseModel):
    analysis: AnalysisReport
    architecture: ArchitectureResult
    evolution: EvolutionResult


class Workspace:
    def __init__(self, config: ServerSettings, store: Store) -> None:
        self.config = config
        self.store = store
        self.index_lock = Lock()
        self.semantic_slot = BoundedSemaphore(1)
        self.semantic_worker = SemanticWorker(config)
        self.load_lock = Lock()
        self.graph_lock = Lock()
        self._cached_load = lru_cache(maxsize=2)(self._load)
        self._cached_graph = lru_cache(maxsize=1)(self._intelligence_graph)
        self._cached_index = lru_cache(maxsize=2)(self._index)
        self._pages = lru_cache(maxsize=2)(self._graph_pages)

    def generation(self, key: str) -> str:
        # A content key may be re-published under a different source after eviction.
        source = self.store.source_id(key)
        if not source or not re.fullmatch(r"[a-f0-9]{32}", source):
            raise HTTPException(404, "Snapshot was not found.")
        return source

    def index(self, key: str) -> RepositoryIndex:
        return self._cached_index(key, self.generation(key))

    def load(
        self, key: str, generation: str | None = None
    ) -> tuple[str, AnalysisReport, ArchitectureResult, EvolutionResult]:
        with self.load_lock:
            return self._cached_load(key, generation or self.generation(key))

    def _intelligence_graph(self, key: str, generation: str) -> RepositoryGraph:
        return RepositoryGraph(self.load(key, generation)[1])

    def intelligence_graph(self, key: str, generation: str | None = None) -> RepositoryGraph:
        with self.graph_lock:
            return self._cached_graph(key, generation or self.generation(key))

    def _load(
        self, key: str, generation: str
    ) -> tuple[str, AnalysisReport, ArchitectureResult, EvolutionResult]:
        row = self.store.snapshot(key)
        if row is None or row["source_id"] != generation:
            raise HTTPException(404, "Snapshot was not found.")
        return (
            row["source_id"],
            AnalysisReport.model_validate_json(row["analysis"]),
            ArchitectureResult.model_validate_json(row["architecture"]),
            EvolutionResult.model_validate_json(row["evolution"]),
        )

    def metadata(self, key: str, url: str, *, summary: bool = False) -> Metadata:
        _, report, architecture, evolution = self.load(key)
        owner, name = url.split("/")[-2:]
        return Metadata(
            limitations=report.manifest.limitations,
            owner=owner,
            name=name,
            url=url,
            snapshot=Snapshot.from_report(report),
            structure=report.structure,
            schema_version=report.schema_version,
            metrics=report.code_metrics,
            analyzer_version=report.analyzer_version,
            analysis_current=report.analyzer_version == ANALYZER_VERSION
            and report.coverage is not None,
            coverage=report.coverage,
            imports=sum(
                item.reference.kind in {"import", "from_import"} for item in report.relationships
            ),
            module_edges=len(report.module_graph.edges),
            call_edges=len(report.call_graph.edges),
            cycles=len(report.module_graph.cyclic_components),
            architecture=architecture.model_copy(update={"findings": architecture.findings[:15]})
            if summary
            else architecture,
            evolution=evolution,
            semantic_enabled=self.config.allow_semantic,
            hosted_enabled=self.config.allow_hosted and bool(os.getenv("OPENROUTER_API_KEY")),
        )

    def targets(self, key: str, query: str) -> tuple[Target, ...]:
        _, report, _, _ = self.load(key)
        words = query.lower().split()
        files = (
            Target(entity=Entity(id=file.path, name=file.path, kind="file", path=file.path))
            for file in report.manifest.files
            if file.status == "included" and all(word in file.path.lower() for word in words)
        )
        symbols = (
            Target(entity=entity(symbol), line=symbol.location.line)
            for symbol in report.symbols
            if symbol.kind in {"class", "method", "function", "constructor", "namespace"}
            and all(
                word in f"{symbol.qualified_name} {symbol.location.path}".lower() for word in words
            )
        )
        return tuple(islice(chain(files, symbols), 60))

    def graph(
        self,
        key: str,
        kind: str,
        query: str,
        focus: str,
        limit: int,
        risk_only: bool,
        *,
        language: str = "",
        relationship: ReferenceKind | None = None,
        offset: int = 0,
        related_languages: bool = False,
        edge_offset: int = 0,
        incident_offset: int = 0,
    ) -> GraphView:
        pages = self._pages(
            key,
            self.generation(key),
            kind,
            query,
            focus,
            risk_only,
            language,
            relationship,
            related_languages,
        )
        return pages.page(offset, limit, edge_offset, incident_offset)

    def _graph_pages(
        self,
        key: str,
        generation: str,
        kind: str,
        query: str,
        focus: str,
        risk_only: bool,
        language: str,
        relationship: ReferenceKind | None,
        related_languages: bool,
    ) -> GraphPages:
        _, report, architecture, _ = self.load(key, generation)
        return GraphPages(
            report,
            architecture,
            kind,
            query,
            focus,
            risk_only,
            language,
            relationship,
            related_languages,
        )

    def source(
        self,
        key: str,
        path: str,
        start: int,
        end: int,
        cell: int | None,
    ) -> SourceExcerpt:
        source_id, report, _, _ = self.load(key)
        file = next((item for item in report.manifest.files if item.path == path), None)
        if not safe_path(path) or file is None or file.status != "included" or not file.sha256:
            raise HTTPException(404, "Source is outside the readable snapshot inventory.")
        if end < start or end - start >= 240:
            raise HTTPException(422, "Request up to 240 consecutive source lines.")
        root = self.store.root / "sources" / source_id / "repo"
        if report.manifest.mode == "archive":
            raw = read_source(root, report.manifest.revision, path, file.size_bytes)
        else:
            git = Git(root, self.config.analysis.git_timeout)
            raw = git.run("cat-file", "blob", f"{report.manifest.revision}:{path}")
        if hashlib.sha256(raw).hexdigest() != file.sha256:
            raise HTTPException(409, "Source content does not match the verified snapshot.")
        text = decode_text(raw, file.language)
        lines = source_lines(text)
        if cell is not None:
            if file.language != "Jupyter":
                raise HTTPException(404, "The source is not a notebook.")
            match = next((items for ordinal, items in _notebook(text) if ordinal == cell), None)
            if match is None:
                raise HTTPException(404, "Notebook cell was not found.")
            lines = match
        if start > max(1, len(lines)):
            raise HTTPException(416, "The selected line range is outside this source.")
        return SourceExcerpt(
            path=path,
            start=start,
            end=min(end, len(lines)),
            total=len(lines),
            cell=cell,
            lines=tuple(redact(line) for line in lines[start - 1 : end]),
        )

    def _index(self, key: str, generation: str) -> RepositoryIndex:
        source, report, _, _ = self.load(key, generation)
        root = self.store.root / "sources" / source
        return build_index(
            report,
            root / "repo",
            cache_dir=root / "index",
            settings=self.config.analysis,
            graph=self.intelligence_graph(key, generation),
        )

    def ask(self, key: str, request: Question, interpret: bool) -> Answer:
        with self.index_lock:
            index = self.index(key)

        def semantic() -> RetrievalResult | None:
            if not self.config.allow_semantic or not self.semantic_slot.acquire(blocking=False):
                return None
            try:
                return self.semantic_worker.search(key, request)
            finally:
                self.semantic_slot.release()

        hosted = interpret and request.hosted_consent and self.config.allow_hosted
        return answer(
            Context(self.load(key)[1], index),
            request.question,
            interpret=interpret,
            top_k=request.top_k,
            semantic=semantic if request.semantic else None,
            provider=OpenRouter.from_environment() if hosted else None,
        )

    def html(self, key: str, name: str) -> str:
        _, report, architecture, evolution = self.load(key)
        rows = "".join(
            f"<tr><td>{escape(row.path)}</td><td>{row.score:.3f}</td><td>{row.reverse_dependencies}</td></tr>"
            for row in architecture.findings[:30]
        )
        limitations = " ".join(map(escape, report.manifest.limitations))
        return f"""<!doctype html><html lang="en"><meta charset="utf-8">
        <title>RepoMentor — {escape(name)}</title>
        <style>body{{font:16px system-ui;max-width:820px;margin:4rem auto;padding:0 1rem;color:#181626}}
        table{{width:100%;border-collapse:collapse}}th,td{{text-align:left;padding:.7rem;border-bottom:1px solid #ddd}}
        small,code{{color:#645a79}}h1{{font-size:2.4rem}}</style>
        <small>REPOMENTOR AI · REPOSITORY BRIEF</small><h1>{escape(name)}</h1>
        <p>Revision <code>{escape(report.manifest.revision or "")}</code></p>
        <p>{report.structure.files} files · {report.code_metrics.parsed_modules} parsed modules ·
        {len(report.module_graph.edges)} static dependency edges · {evolution.commits_compared} commits compared</p>
        <p>{limitations}</p><h2>Architecture risk</h2><table><thead><tr><th>Module</th><th>Risk score</th><th>Dependents</th></tr></thead>
        <tbody>{rows}</tbody></table><p>Scores rank static heuristics within this snapshot.</p></html>"""
