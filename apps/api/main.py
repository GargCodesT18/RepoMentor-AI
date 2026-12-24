"""FastAPI composition root for RepoMentor."""

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from shutil import disk_usage
from threading import BoundedSemaphore
from time import monotonic
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from apps.api.config import ServerSettings
from apps.api.contracts import (
    ImpactRequest,
    InvestigationRequest,
    Job,
    Metadata,
    Question,
    SourceExcerpt,
    Submission,
    Target,
)
from apps.api.graph import GraphView
from apps.api.jobs import Supervisor
from apps.api.security import RequestLimits, session
from apps.api.store import CapacityError, Store
from apps.api.telemetry import event
from apps.api.worker import discard_unpublished
from apps.api.workspaces import Answer, SnapshotBundle, Workspace
from repomentor.core.errors import AnalysisError
from repomentor.core.models import ReferenceKind
from repomentor.intelligence.impact import ImpactResult, simulate
from repomentor.intelligence.investigation import InvestigationResult, investigate
from repomentor.orchestration import Guide, guide

JobID = Annotated[str, Path(pattern=r"^[a-f0-9]{32}$")]


def create_app(settings: ServerSettings | None = None, *, start_workers: bool = True) -> FastAPI:
    config = settings or ServerSettings.from_environment()
    store = Store(config.data_dir)
    workspaces = Workspace(config, store)
    intelligence_slots = BoundedSemaphore(2)
    report_slots = BoundedSemaphore(2)

    @contextmanager
    def report_capacity() -> Iterator[None]:
        if not report_slots.acquire(blocking=False):
            raise CapacityError("Snapshot processing is busy. Try again shortly.")
        try:
            yield
        finally:
            report_slots.release()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        with store.service_lease():
            if config.storage_cap_bytes and disk_usage(store.root).total > config.storage_cap_bytes:
                raise RuntimeError(
                    "The repository data mount exceeds its configured filesystem cap."
                )
            store.setup()
            for path in (store.root / "sources").iterdir():
                discard_unpublished(store, path.name)
            supervisor = Supervisor(config, store)
            app.state.supervisor = supervisor
            if start_workers:
                supervisor.start()
            try:
                if start_workers and config.allow_semantic:
                    workspaces.semantic_worker.prepare()
                yield
            finally:
                if start_workers:
                    supervisor.close()
                workspaces.semantic_worker.close()

    app = FastAPI(
        title="RepoMentor AI",
        version="1.0.0-rc.2",
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    origins = {origin.strip() for origin in config.allowed_origins.split(",") if origin.strip()}
    app.add_middleware(RequestLimits, origins=origins, config=config)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(origins),
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
    hosts = [host.strip() for host in config.allowed_hosts.split(",") if host.strip()]
    if hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts, www_redirect=False)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, error: RequestValidationError) -> JSONResponse:
        # Validation errors can include an entire pasted diff, token, or traceback.
        details = [
            {"loc": item["loc"], "msg": item["msg"], "type": item["type"]}
            for item in error.errors()
        ]
        return JSONResponse({"detail": details}, status_code=422)

    @app.exception_handler(AnalysisError)
    async def invalid_analysis(_: Request, error: AnalysisError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=422)

    @app.exception_handler(CapacityError)
    async def capacity(_: Request, error: CapacityError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=429, headers={"Retry-After": "30"})

    @app.get("/api/health", tags=["Service"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/ready", tags=["Service"])
    def ready(request: Request) -> dict[str, str]:
        if start_workers and not request.app.state.supervisor.thread.is_alive():
            raise HTTPException(503, "Analysis supervisor is unavailable.")
        with store.connect() as conn:
            conn.execute("SELECT id FROM jobs LIMIT 1").fetchone()
        return {"status": "ready"}

    @app.post("/api/jobs", status_code=202, tags=["Jobs"])
    def submit(body: Submission, request: Request, response: Response) -> Job:
        job = store.submit(
            session(request, response, secure=config.secure_cookie), body, config.queue_limit
        )
        request.state.job_id = job.id
        if config.log_events:
            event(True, "job_submitted", job_id=job.id, queue_depth=store.queue_depth())
        return job

    @app.get("/api/jobs", tags=["Jobs"])
    def list_jobs(request: Request) -> tuple[Job, ...]:
        return store.recent(session(request))

    @app.get("/api/jobs/{job_id}", tags=["Jobs"])
    def read_job(job_id: JobID, request: Request) -> Job:
        job = store.get(session(request), job_id)
        if job is None:
            raise HTTPException(404, "Analysis job was not found in this browser session.")
        return store.view(job)

    @app.post("/api/jobs/{job_id}/cancel", tags=["Jobs"])
    def cancel(job_id: JobID, request: Request) -> Job:
        store.cancel(job_id, session(request))
        job = read_job(job_id, request)
        event(config.log_events, "cancel_requested", job_id=job.id, status=job.status)
        return job

    def access(job_id: JobID, request: Request) -> Iterator[tuple[str, str]]:
        with store.pin(session(request), job_id) as job:
            if job is None:
                raise HTTPException(404, "Analysis job was not found.")
            if job["stage"] == "expired":
                raise HTTPException(410, "Snapshot expired. Submit the repository again.")
            if not job["snapshot_key"]:
                raise HTTPException(409, "Wait for repository analysis to finish.")
            yield job["snapshot_key"], job["url"]

    Access = Annotated[tuple[str, str], Depends(access)]

    @app.get("/api/snapshots/{job_id}/guide", tags=["Snapshots"])
    def onboarding(snapshot: Access) -> Guide:
        with report_capacity():
            return guide(workspaces.load(snapshot[0])[1])

    @app.get("/api/snapshots/{job_id}", tags=["Snapshots"])
    def metadata(snapshot: Access, summary: bool = False) -> Metadata:
        key, url = snapshot
        return workspaces.metadata(key, url, summary=summary)

    @app.get("/api/snapshots/{job_id}/targets", tags=["Snapshots"])
    def targets(
        snapshot: Access,
        q: Annotated[str, Query(max_length=240)] = "",
    ) -> tuple[Target, ...]:
        key, _ = snapshot
        return workspaces.targets(key, q)

    @app.get("/api/snapshots/{job_id}/graph", tags=["Architecture"])
    def graph(
        snapshot: Access,
        kind: Literal["module", "call"] = "module",
        q: Annotated[str, Query(max_length=240)] = "",
        focus: Annotated[str, Query(max_length=8192)] = "",
        limit: Annotated[int, Query(ge=1, le=100)] = 48,
        risk: bool = False,
        language: Annotated[str, Query(max_length=40)] = "",
        relationship: ReferenceKind | None = None,
        offset: Annotated[int, Query(ge=0, le=250_000)] = 0,
        related_languages: bool = False,
        edge_offset: Annotated[int, Query(ge=0)] = 0,
        incident_offset: Annotated[int, Query(ge=0)] = 0,
    ) -> GraphView:
        key, _ = snapshot
        return workspaces.graph(
            key,
            kind,
            q,
            focus,
            limit,
            risk,
            language=language,
            relationship=relationship,
            offset=offset,
            related_languages=related_languages,
            edge_offset=edge_offset,
            incident_offset=incident_offset,
        )

    @app.get("/api/snapshots/{job_id}/source", tags=["Snapshots"])
    def source(
        snapshot: Access,
        path: Annotated[str, Query(min_length=1, max_length=4096)],
        start: Annotated[int, Query(ge=1)] = 1,
        end: Annotated[int, Query(ge=1)] = 80,
        cell: Annotated[int | None, Query(ge=1)] = None,
    ) -> SourceExcerpt:
        key, _ = snapshot
        return workspaces.source(key, path, start, end, cell)

    @app.post("/api/snapshots/{job_id}/impact", tags=["Intelligence"])
    def impact(snapshot: Access, body: ImpactRequest) -> ImpactResult:
        key, _ = snapshot
        with report_capacity():
            return simulate(
                workspaces.intelligence_graph(key),
                body.target,
                line=body.line,
                patch=body.patch,
                hops=body.hops,
            )

    @app.post("/api/snapshots/{job_id}/investigate", tags=["Intelligence"])
    def investigation(
        snapshot: Access,
        body: InvestigationRequest,
    ) -> InvestigationResult:
        key, _ = snapshot
        with report_capacity():
            return investigate(
                workspaces.intelligence_graph(key),
                body.symptom,
                suspected=body.suspected,
                hops=body.hops,
            )

    def answer(
        snapshot: tuple[str, str], job_id: str, request: Request, body: Question, interpret: bool
    ) -> Answer:
        key, _ = snapshot
        if not intelligence_slots.acquire(blocking=False):
            raise CapacityError("Evidence retrieval is busy. Try again shortly.")
        try:
            started = monotonic()
            result = workspaces.ask(key, body, interpret)
            event(
                config.log_events,
                "retrieval",
                request_id=request.state.request_id,
                job_id=job_id,
                mode=result.retrieval.mode,
                cache_hit=result.retrieval.cache_hit,
                semantic_requested=body.semantic,
                duration_ms=round((monotonic() - started) * 1000, 2),
            )
            return result
        finally:
            intelligence_slots.release()

    @app.post("/api/snapshots/{job_id}/retrieve", tags=["Intelligence"])
    def retrieve(snapshot: Access, job_id: JobID, request: Request, body: Question) -> Answer:
        return answer(snapshot, job_id, request, body, False)

    @app.post("/api/snapshots/{job_id}/explain", tags=["Intelligence"])
    def interpretation(snapshot: Access, job_id: JobID, request: Request, body: Question) -> Answer:
        return answer(snapshot, job_id, request, body, True)

    @app.get("/api/snapshots/{job_id}/export", tags=["Reports"])
    def export(
        snapshot: Access,
        format: Literal["json", "html"] = "json",
    ) -> Response:
        key, url = snapshot
        name = url.rsplit("/", 1)[-1]
        headers = {
            "Content-Disposition": f'attachment; filename="{name}-repomentor.{format}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        }
        with report_capacity():
            if format == "html":
                return HTMLResponse(workspaces.html(key, name), headers=headers)
            _, report, architecture, evolution = workspaces.load(key)
            return Response(
                SnapshotBundle(
                    analysis=report, architecture=architecture, evolution=evolution
                ).model_dump_json(),
                media_type="application/json",
                headers=headers,
            )

    dist = config.dist_dir.resolve()
    if (dist / "index.html").is_file() and (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="web-assets")

        @app.get("/{page:path}", include_in_schema=False)
        def shell(page: str) -> FileResponse:
            if page == "api" or page.startswith("api/"):
                raise HTTPException(404, "API route was not found.")
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
