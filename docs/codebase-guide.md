# Reading the codebase

Follow one import from a repository file into the report, then use the same edge to explain a potential change. This gives you a concrete example of how the CLI, browser, and Python engine share data.

## How the parts fit

| Layer | Responsibility |
| --- | --- |
| `apps/web` | The React workbench submits jobs, displays snapshot results, and opens cited source ranges. |
| `apps/api` | FastAPI owns sessions and HTTP contracts. A supervisor starts bounded workers. SQLite stores job state and report records, and the data directory holds snapshot sources and indexes. |
| `src/repomentor` | The engine inventories and parses source, resolves references, and builds reports. Intelligence modules read those reports and their verified source to answer questions. |
| `src/repomentor/interfaces/cli` | The CLI runs the same engine for local or remote input. A saved report and its source can be reopened for offline queries. |

## Follow the execution

**A repository enters the workbench.** Read [Landing](../apps/web/src/landing/Landing.tsx) and the `submit` method in [api.ts](../apps/web/src/api.ts). The browser posts a public GitHub URL and optional revision. In [main.py](../apps/api/main.py), `create_app()` binds the routes, and `submit()` creates a session-scoped job through [`Store.submit()`](../apps/api/store.py). [`Supervisor`](../apps/api/jobs.py) claims jobs, runs child processes, and handles cancellation, deadlines, and acquisition fallbacks.

**The worker publishes a snapshot.** Follow [`run_job()`](../apps/api/worker.py) through acquisition, cache lookup, analysis, and indexing. [`analyze()`](../src/repomentor/engine.py) is the engine entry point. [Inventory](../src/repomentor/repositories/inventory.py) selects and hashes readable files, and `analyze_inventory()` creates the report. It calls the [Python AST parser](../src/repomentor/analysis/parsing/python_ast.py) and [resolver](../src/repomentor/analysis/resolution/python_bindings.py), or the [Tree-sitter parser](../src/repomentor/analysis/languages/syntax.py) and [language resolver](../src/repomentor/analysis/languages/resolution.py). [`build_graphs()`](../src/repomentor/analysis/graphs/network.py) turns resolved references into directed module and call edges with evidence. The worker adds architecture findings, reads available Git history, builds the search index, and publishes through `Store.complete()`.

**The workbench opens evidence.** [Workspace](../apps/web/src/workspace/Workspace.tsx) polls the job and opens the selected view. The API checks session ownership with `access()` and `Store.pin()`. In [workspaces.py](../apps/api/workspaces.py), `Workspace.source()` serves source from the stored snapshot. [SourceDialog](../apps/web/src/components/SourceDialog.tsx) renders the returned range. Dependency edges go from importer to dependency. [`simulate()`](../src/repomentor/intelligence/impact/simulation.py) uses the [evidence graph](../src/repomentor/intelligence/evidence/graph.py) to walk back toward callers and other potential dependents.

**A question produces citations.** [Assistant](../apps/web/src/workspace/Assistant.tsx) posts to the explain route. `Workspace.ask()` supplies snapshot context to [`answer()`](../src/repomentor/orchestration/assistant.py), whose `_route()` selects guide, impact, or investigation when the question matches one of those workflows. [`RepositoryIndex.search()`](../src/repomentor/intelligence/retrieval/index.py) ranks source chunks. Optional semantic results can fall back to lexical search. [`explain()`](../src/repomentor/intelligence/explanations/grounding.py) validates evidence, budgets and redacts excerpts, and calls the provider only when enabled and requested. It accepts hosted claims only with citations drawn from the evidence sent for that question.

## Recommended reading order

1. [Core models](../src/repomentor/core/models.py). Compare `Reference`, `Relationship`, `GraphReport`, and `AnalysisReport` so you recognize them in later calls.
2. [CLI entry point](../src/repomentor/interfaces/cli/main.py), then [engine](../src/repomentor/engine.py). Trace `analyze` until it produces a report.
3. [Inventory](../src/repomentor/repositories/inventory.py), [graph builder](../src/repomentor/analysis/graphs/network.py), and [impact simulation](../src/repomentor/intelligence/impact/simulation.py). Follow a single import in both directions.
4. [API routes](../apps/api/main.py), [job supervisor](../apps/api/jobs.py), [worker](../apps/api/worker.py), and [store](../apps/api/store.py). Follow the job ID from submission to publication and source access.
5. [Question orchestration](../src/repomentor/orchestration/assistant.py), [source chunking](../src/repomentor/intelligence/retrieval/source.py), and [grounding](../src/repomentor/intelligence/explanations/grounding.py). Follow one evidence ID into a citation.
6. [Web entry point](../apps/web/src/main.tsx), [Workspace](../apps/web/src/workspace/Workspace.tsx), and [Assistant](../apps/web/src/workspace/Assistant.tsx). Compare their requests and visible states with the [API tests](../tests/test_web_api.py) and the [offline browser journey](../apps/web/e2e/offline.spec.ts).

## Practice with a two-module example

From the repository root in CMD, run these after installing the project.

```cmd
if not exist build mkdir build
python -m repomentor analyze tests/fixtures/retrieval_repo --output build/lesson-report.json
python -m repomentor query build/lesson-report.json "checkout.py::<module>" --direction downstream
python -m repomentor impact build/lesson-report.json pricing.py
python -m repomentor explain build/lesson-report.json tests/fixtures/retrieval_repo "Where should I start?" --details
```

The downstream query returns `pricing.py::<module>`. Verify the import at line 1 of [checkout.py](../tests/fixtures/retrieval_repo/checkout.py). Impact on `pricing.py` returns the checkout module and function as potential dependents. The question trace shows the guide route followed by lexical retrieval. The report stays in the ignored `build` directory. [Architecture diagrams](architecture.md) · [Question routing details](agent-orchestration.md)
