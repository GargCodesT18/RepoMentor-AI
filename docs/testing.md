# Verifying a release

Use the environment and installation steps in the [README](../README.md). Run commands from the project root. Tests use temporary data. Never point tests at the service data directory. On Windows keep the checkout and temporary paths short.

## Local checks

```powershell
python -m pip check
python -m ruff check .
python -m ruff format --check .
python -m mypy
python -m pytest -ra
npm --prefix apps/web run lint
npm --prefix apps/web run typecheck
npm --prefix apps/web run test
npm --prefix apps/web run build
```

If long paths break Git or wheel builds, use a fresh short path. Pytest clears its base directory, so always create a unique test location.

```powershell
$testDir = "build/test-" + [guid]::NewGuid().ToString("N")
python -m pytest -ra --basetemp $testDir
```

On a shared Unix host, use a private base directory for the pinned pytest version.

```sh
pytest_tmp=$(mktemp -d)
python -m pytest -ra --basetemp "$pytest_tmp"
```

The Python suite exercises generated Git histories, static analysis, source consistency, graph traversal, semantic fallback, mocked hosted responses, routing, session ownership, expiry, cancellation, and restart recovery. The sample checks need the optional submodule. The SDK transport test needs the `llm` extra. On Windows, run the suite where Git for Windows can launch its shell helper for shallow and partial clones. Check the reported skip reasons before interpreting counts.

## Browser tests

Install Playwright Chromium from `apps/web` with `npx playwright install chromium`, or select installed Chrome with `$env:PLAYWRIGHT_BROWSER_CHANNEL="chrome"`. Run after building.

```powershell
$env:REPOMENTOR_PYTHON = (Get-Command python).Source
$env:REPOMENTOR_E2E_OFFLINE = "1"
$env:REPOMENTOR_E2E_PRODUCTION = "1"
npm --prefix apps/web run e2e
```

The offline fixture replaces acquisition with a synthetic local Git repository and calls the worker synchronously. It exercises the browser, API, SQLite and analysis engine. Its accessibility checks cover the tested views only. For live GitHub acquisition and real subprocess supervision, clear `REPOMENTOR_E2E_OFFLINE` and run the same command. Live tests depend on GitHub availability, transfer limits and rendering support. Neither suite sends questions to a hosted model.

## Hosted Assistant check

Use an ignored environment file or process environment variables for the key. Pass the file explicitly with Uvicorn's `--env-file` option. Enable hosted interpretation with `REPOMENTOR_WEB_ALLOW_HOSTED=true` and consent to send a question against a public snapshot. If your OpenRouter model allows reasoning to be disabled, `REPOMENTOR_LLM_REASONING_ENABLED=false` reserves the output budget for the answer. Omit the setting to use the provider's default. [OpenRouter reasoning controls](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens)

Choose a model that supports Chat Completions and JSON output. The live check with `langchain/raven-1:free` returned HTTP 400 because Raven uses the Decisions API. The Assistant kept four local source hits available. [Raven model documentation](https://openrouter.ai/langchain/raven-1:free)

The RC2 check used the [pinned housing snapshot](https://github.com/lohitsasanapuri/regression_ml_end_to_end/tree/3b0ef64f45fd8b823262726fd7bea94609b1c38c) and asked what `remove_outliers` does in `src/feature_pipeline/process.py`. OpenRouter's key and credits endpoints both returned HTTP 200. The free-tier account had no positive credit balance or configured per-key credit cap. The completion cost was zero.

| Nemotron 3.5 Super VL free | HTTP and finish reason | Output tokens | Assistant result |
| --- | --- | --- | --- |
| Provider default reasoning | 200, `length`, 11.33 s | 600 total, 453 reasoning | Truncated completion rejected. Four local hits remained available. |
| Reasoning disabled | 200, `stop`, 6.00 s | 352 total, zero reasoning | Three hosted claims and three citations that opened against the snapshot. Two citations covered `remove_outliers`. |

Both requests used seven evidence rows, a 3,979-byte prompt, a 600-token output limit, and a 20-second timeout. For troubleshooting, capture the HTTP status, finish reason, token counts, and redacted error message. Keep the credential and request contents out of logs. The mocked transport regression checks that incomplete responses retain local evidence and that OpenRouter's reasoning option stays out of requests to other compatible endpoints.

One Nemotron reply with reasoning disabled returned HTTP 200 and failed answer validation. Later checks with the same question returned valid JSON. The latest check took 4.86 seconds, ended with `stop`, and produced two claims and two citations that opened against the target function. The app retains local evidence when an answer fails validation or when the provider returns an error.

## Performance and retrieval quality

```sh
python -m benchmarks.graph_pages
python scripts/evaluate_phase2.py tests/fixtures/retrieval_repo tests/fixtures/retrieval_repository.json --worktree
python scripts/evaluate_phase2.py data/raw/regression_ml_end_to_end tests/fixtures/retrieval_sample.json
```

The graph microbenchmark compares constructing the filtered view for every page with reusing it across 20 pages. It uses 5,000 nodes, 25,000 edges, 80 nodes per page and up to 300 visible edges. HTTP, SQLite, serialization and browser rendering are excluded.

The synthetic fixture covers Python, TypeScript, Java, documentation and notebook citations. It includes two queries with no relevant source. Metrics use the returned chunks and the requested context byte budget. The evaluator reports file recall, mean reciprocal rank, labeled-span recall and the no-hit rate for absent topics. The housing command requires the optional pinned sample. Add `--embedding cpu` with locally cached weights and check the reported mode and limitations. See [measured workloads](release-benchmarks.md).

## Reproducibility

The wheel packages the engine and CLI. The web app runs from the checkout. To verify a release, copy only source, tests, manifests and README into an empty directory. Install with `python -m pip install ".[dev,web,clang]"`, run the checks above and smoke-test the CLI and API from that copy. The offline wheel check with `--no-deps --no-build-isolation` reuses installed dependencies and cannot validate a fresh dependency resolution.

CI runs checks on Ubuntu with Python 3.10 and Node 22. Pull requests run the synthetic browser journey. Manual workflow dispatch also exercises public GitHub. The Linux service job uses a disposable filesystem and privileged systemd checks. Local Windows results cannot verify that job.

## Dependency audit

The RC2 review updated the Starlette pin and the affected frontend lockfile entries. A fresh npm install reported zero advisories. An audit of the 38 packages installed for the Python web, CLI, and test checks reported one unique advisory in pytest's Unix temporary-directory handling. Use the private temporary directory shown above on a shared host. [pytest advisory](https://osv.dev/vulnerability/PYSEC-2026-1845)

The wider constraints audit also flagged the build-time setuptools pin and optional semantic dependencies. The portable install used wheels and the semantic validation used the pinned local model. The semantic stack was kept at its existing Python 3.10-compatible versions. [setuptools advisories](https://osv.dev/vulnerability/PYSEC-2026-3447) · [Accelerate advisory](https://osv.dev/vulnerability/PYSEC-2026-3804) · [Sentence Transformers advisory](https://osv.dev/vulnerability/PYSEC-2026-4164) · [PyTorch advisory](https://osv.dev/vulnerability/PYSEC-2025-194) · [Transformers advisory](https://osv.dev/vulnerability/CVE-2026-145808)

The hosted debugging pass rechecked 33 pinned Python versions and found seven distinct advisories across six packages after duplicate records were removed. The fresh npm lockfile audit reported zero advisories. The existing `langchain` environment used Starlette 1.3.0 for local testing. Fresh release installs use the audited 1.3.1 constraint.
