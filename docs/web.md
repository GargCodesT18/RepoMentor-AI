# RepoMentor web workbench

The browser submits a public GitHub HTTPS URL to FastAPI. The server creates a session-scoped analysis job and launches a bounded subprocess. The worker acquires a bare Git repository, runs the existing analysis and intelligence engines, prepares the retrieval index, and publishes a snapshot and its job in one SQLite transaction. The browser polls the job and opens the completed workspace.

| Path | Responsibility |
| --- | --- |
| `apps/api/main.py`, `contracts.py` | FastAPI routes, lifecycle, typed requests and responses |
| `apps/api/jobs.py`, `worker.py`, `store.py` | Process supervision, analysis, migrations, and snapshot publication |
| `apps/api/security.py`, `workspaces.py` | Session and request boundaries, source navigation, and intelligence services |
| `apps/web/src/landing`, `workspace`, `components` | React landing page, workbench tools, and shared controls |
| `src/repomentor` | Phase 1 and Phase 2 engines and report schemas |

## Windows startup

Run from the project root using Git for Windows, Node 22.12 or newer, and the existing Anaconda environment.

```powershell
conda activate langchain
$python = (Get-Command python).Source
& $python -m pip install -c constraints-langchain.txt -e '.[dev,web,clang]'
npm --prefix apps/web ci
npm --prefix apps/web run build
& $python -m uvicorn apps.api.main:app --host 127.0.0.1 --port 8090
```

Paste a public GitHub repository URL in RepoMentor. Leave the revision blank to use the default branch or expand **Analyze a specific revision** and enter a branch, tag, or full commit SHA. You can also paste a GitHub commit or branch/tag root link. If a branch and tag share a name, use the full ref with `refs/heads/` or `refs/tags/`. The overview shows the resolved commit and analysis coverage. [Open RepoMentor](http://127.0.0.1:8090)

For frontend development, keep the API running and run `npm --prefix apps/web run dev` in another terminal. Vite serves [the development UI](http://127.0.0.1:5173) and proxies `/api` to the local API. API docs are available at [OpenAPI UI](http://127.0.0.1:8090/api/docs).

## HTTP interfaces

Requests and results use JSON except the export attachments. A successful job submission sets an HTTP-only anonymous session cookie. Reuse that session to access jobs and snapshots.

| Method and route | Purpose |
| --- | --- |
| POST `/api/jobs` | Submit the URL and optional branch, tag, or full commit SHA |
| GET `/api/jobs`, GET `/api/jobs/{id}` | List recent jobs and poll a job's progress |
| POST `/api/jobs/{id}/cancel` | Cancel queued work or request termination of a running worker |
| GET `/api/snapshots/{id}` | Identity, analysis metrics, architecture risks, and Git evolution |
| GET `/api/snapshots/{id}/guide` | Readable files, technology hints, entry candidates and reading order |
| GET `/api/snapshots/{id}/graph` | Filtered module or call graph with focused adjacency and evidence |
| GET `/api/snapshots/{id}/targets`, GET `/api/snapshots/{id}/source` | Searchable source inventory and verified excerpts |
| POST `/api/snapshots/{id}/impact`, POST `/api/snapshots/{id}/investigate` | Change simulations and candidate causes |
| POST `/api/snapshots/{id}/retrieve`, POST `/api/snapshots/{id}/explain` | Source retrieval and optional hosted interpretation |
| GET `/api/snapshots/{id}/export` | JSON snapshot bundle or an HTML repository brief |
| GET `/api/health`, GET `/api/ready` | Service liveness and database readiness |

The snapshot routes use the completed job ID as the access handle. Queued/running snapshots return 409. Unknown or cross-session handles return 404. Graph requests have node and edge limits and accept `language`, `relationship`, `offset`, `edge_offset`, `incident_offset`, and `limit` filters. With `related_languages=true`, a language filter retains edges with either endpoint in that language. The workbench uses this mode to keep C/C++ header dependencies visible. `matching_edges` counts connections touching matching nodes before pagination. Source ranges use one-based inclusive line numbers with optional notebook-cell coordinates.

## Hosting and operations

Run one Uvicorn instance with one API process, a persistent data directory, and a TLS reverse proxy on the same origin. Uvicorn can serve the built frontend directly. Configure the public origin, secure cookies, trusted proxy addresses, log retention, and request limits through the host. Use `deployment/api.env.example` as the environment setting reference. Install `semantic` and cache the pinned BGE model locally if you enable semantic search. Hosted interpretation additionally needs the `llm` extra, an operator-provided key, and explicit consent for each request.

SQLite WAL handles concurrent API/worker writes. Workers bound the queue, subprocess count, Git depth, time, inventory size, and observed Git pack size. Public web jobs fetch one ref with a size filter and a 35-commit depth. An oversized or stalled transfer can retry with five commits and an 8 KiB blob filter, a bounded GitHub codeload archive, or a metadata-only Git tree. Archive snapshots have no Git history. The workspace and exports report entry, blob, and readable-byte omissions. The 5,000-entry and 12 MB readable-byte defaults prioritize analysis configuration, supported source, and READMEs.

Cancellation changes a running job to cancelling until the supervisor stops the process. A restart retains queued jobs and marks interrupted running jobs terminal. Cache reuse requires the same repository, resolved commit, acquisition strategy, analyzer, and settings. Saved reports from an older analyzer remain accessible. Use **Reanalyze this revision** to open a new job pinned to the same commit.

The local Windows workflow uses application timeouts and the OS process-tree termination utility with a direct-process kill fallback. For Linux, the [production runbook](production.md) documents the native systemd service, bounded filesystem, trusted ingress, and host egress policy.

At the configured snapshot cap (default 40), publication automatically expires the least recently accessed eligible snapshots. Active requests and jobs protect their sources. Expired job handles return HTTP 410. Stop the service and back up SQLite and sources together before an upgrade or a cap reduction. Server-side requests are rate-limited in memory and reset on restart. Anonymous workspaces follow their browser cookie and do not migrate automatically between browsers.

When semantic search is enabled, a separate subprocess prewarms BGE at startup with a three-minute initialization budget. Requests during warmup return lexical evidence. Once ready, the subprocess reuses its loaded model and up to two indexes, with one active inference request and a configurable 75-second deadline. The API uses lexical search when inference fails, exceeds its deadline, or is busy. The explanation layer consumes the same returned retrieval evidence.

On the tested Windows host, two native API requests both returned hybrid results for the public sample. The first took 72.7 seconds with a cold model and a cached document index. The second took 0.22 seconds with the model warm. These timings describe that host and sample.

## Verification

```powershell
& $python -m pytest
& $python -m ruff check .
& $python -m ruff format --check .
& $python -m mypy
npm --prefix apps/web run lint
npm --prefix apps/web run test
npm --prefix apps/web run build
$env:PLAYWRIGHT_BROWSER_CHANNEL='msedge'
npm --prefix apps/web run e2e
```

Playwright starts its own API and frontend on alternate ports with an isolated database. The end-to-end suite acquires a real public GitHub repository and exercises graph exploration, source navigation, impact, investigation, retrieval fallback, exports, and cache reuse. Omitting the browser-channel setting uses the Playwright Chromium installation. Its production UI uses a bounded lazy Three.js scene on the landing page and a 2D React Flow workbench. The hero suspends when offscreen or hidden and uses a static Canvas fallback for reduced motion and unavailable WebGL.

Set `REPOMENTOR_E2E_PRODUCTION=1` after the frontend build to verify the single-process native serving path. The browser suite also checks axe accessibility on the landing and overview pages, mobile overflow, and active WebGL-to-reduced-motion fallback.

To run the production suite on port 8090, set `REPOMENTOR_E2E_API_PORT=8090` while that port is free. Playwright starts and stops its own Uvicorn process and uses an isolated test database. Start the regular application with the command above after the suite finishes if you want the server to remain open.

The production build reports approximately 107 kB gzip for the initial JavaScript, 62 kB for the lazy graph explorer, and 238 kB for the lazy Three.js scene. The larger hero chunk loads only when the visible scene can animate. The scene uses 64 points, a bounded edge set, and a 34 ms frame scheduler.
