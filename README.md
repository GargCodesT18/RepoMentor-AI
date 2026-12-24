# RepoMentor AI

RepoMentor helps you explore an unfamiliar codebase. Give it a public GitHub repository to inspect candidate entry points, browse dependency graphs, investigate errors, and trace the potential impact of a change. Results link back to source lines in the analyzed snapshot.

The project is a release candidate. It performs static analysis without executing the target repository. Local search and analysis do not require a model API key.

![RepoMentor landing page](docs/assets/screenshots/repomentor-landing.webp)

## Features

- **Repository overview:** discover candidate entry points, languages, coverage, and change history.
- **Architecture explorer:** navigate module dependencies and supported function-call relationships.
- **Change impact:** trace potential dependents and identify candidate tests using the static graph.
- **Investigation:** map traceback locations to source and inspect candidate causes.
- **Repository assistant:** search source evidence and generate local reading guides. Optional hosted interpretation can produce cited natural-language answers.
- **CLI:** analyze local working files or a committed Git revision from the terminal.

![Architecture explorer showing dependencies in a sample repository](docs/assets/screenshots/repomentor-architecture.webp)

The following screenshots show real results from a small synthetic repository. The assistant image shows a local reading guide, not a hosted model response.

![Change impact showing a dependent of the pricing module](docs/assets/screenshots/repomentor-impact.png)

![Repository assistant showing a local reading guide with source links](docs/assets/screenshots/repomentor-assistant.png)

## Requirements

- Git
- Python 3.10, 3.11, or 3.12; the release checks used Python 3.10
- Node.js 22.12 or newer and npm

## Getting started

Clone the repository, open a terminal in its root directory, and create a Python environment. On Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -c constraints-langchain.txt -e '.[dev,web,clang]'
npm --prefix apps/web ci
npm --prefix apps/web run build
python -m uvicorn apps.api.main:app --host 127.0.0.1 --port 8090
```

Ensure `python --version` reports a supported version before creating the environment. Alternatively, activate an existing compatible Conda environment and skip the first two commands. The `clang` extra enables additional C/C++ call resolution for eligible compilation databases.

On macOS or Linux, create and activate the environment with `python3.10 -m venv .venv` and `source .venv/bin/activate`, then run the install, build, and server commands above.

Open [http://127.0.0.1:8090](http://127.0.0.1:8090), enter a public GitHub HTTPS URL, and start the analysis. Leave the revision blank for the default branch, or specify a branch, tag, or full commit SHA. The workspace opens when the snapshot is ready. Stop the server with Ctrl+C.

For frontend development, keep the API running and execute `npm --prefix apps/web run dev` in another terminal. Open [http://127.0.0.1:5173](http://127.0.0.1:5173) for hot reload. The API documentation is at [http://127.0.0.1:8090/api/docs](http://127.0.0.1:8090/api/docs).

## Assistant and hosted interpretation

By default, the assistant uses local lexical search and graph evidence. It can build a reading guide for onboarding questions, but general questions may return matching source locations rather than a written explanation. Semantic search is optional and requires the `semantic` extra and locally cached model weights.

To request model-generated explanations, install the `llm` extra, configure a compatible hosted provider and key, and enable hosted interpretation. For example, in PowerShell:

```powershell
python -m pip install -c constraints-langchain.txt -e '.[web,llm]'
$env:REPOMENTOR_WEB_ALLOW_HOSTED = 'true'
$env:OPENROUTER_API_KEY = 'your-key-here'
python -m uvicorn apps.api.main:app --host 127.0.0.1 --port 8090
```

For each question, select the consent checkbox in the assistant. The question and bounded source excerpts are sent to the configured provider. The default model route is `openrouter/free`; availability, model compatibility, and account limits can affect results. If the provider fails or the response fails validation, the app retains local evidence. Citation validation verifies references, not the correctness of every model claim. Review the answer and source yourself. See [.env.example](.env.example) and the [hosted assistant testing notes](docs/testing.md#hosted-assistant-check).

## Command-line usage

After installing the Python package, analyze a local folder and query the generated report:

```sh
python -m repomentor analyze src --output example-report.json
python -m repomentor guide example-report.json
python -m repomentor impact example-report.json repomentor/engine.py
python -m repomentor retrieve example-report.json src "analyze_inventory"
python -m repomentor explain example-report.json src "Where should I start?" --details
```

Keep the report outside the directory being analyzed. Use `--revision HEAD` with a Git repository root to analyze committed blobs; omit it to analyze working files. See the [CLI guide](docs/phase2.md) for more commands.

## How it works

The React and TypeScript frontend calls a FastAPI service. An analysis worker acquires the selected snapshot, builds a static dependency graph, and indexes source. The CLI uses the same Python engine. Search, impact analysis, and investigation use that snapshot to return source-backed evidence. A graph edge points from a file to its dependency; impact analysis traverses those edges in reverse.

| Directory | Purpose |
| --- | --- |
| `apps/web` | React interface and browser tests |
| `apps/api` | API, workers, and snapshot storage |
| `src/repomentor` | Analysis engine, retrieval, orchestration, and CLI |
| `tests` | Python tests and fixtures |
| `docs` and `deployment` | Guides and deployment configuration |
| `benchmarks`, `scripts`, and `notebooks` | Evaluation tools and exploratory work |

See the [architecture guide](docs/architecture.md) and [developer reading guide](docs/codebase-guide.md) for more detail.

## Tests

With the development dependencies installed, run from the repository root:

```sh
python -m pytest -ra
npm --prefix apps/web run lint
npm --prefix apps/web test
npm --prefix apps/web run build
```

The [testing guide](docs/testing.md) also covers browser tests, type checking, optional dependencies, and test limitations. CI configuration is in [.github/workflows/checks.yml](.github/workflows/checks.yml).

## Limitations and privacy

- Analysis is heuristic. Dynamic dispatch, external packages, aliases, and overloads can leave relationships unresolved. Missing edges do not prove there is no dependency.
- Default web jobs have a 180-second deadline, a 5,000-entry inventory limit, and a 12 MB readable-source budget. Large repositories may return partial results or time out.
- Web analysis accepts public GitHub repositories. Local folders are supported through the CLI. Run one API instance per data directory.
- Hosted interpretation is disabled by default and requires operator configuration and per-question consent. Never commit API keys or private environment files.

The [repository validation](docs/rc2-repository-validation.md) and [benchmark methods](docs/release-benchmarks.md) describe the evaluated workloads, observed retrieval misses, and performance measurement limits. The [production runbook](docs/production.md) covers deployment.
