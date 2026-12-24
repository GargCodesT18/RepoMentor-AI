# Multilingual analysis verification

## Findings and repairs

| Severity | Reproduced behavior | Repair |
| --- | --- | --- |
| High | The tank-simulator snapshot inventoried 85 files and produced zero modules or dependency edges. Inventory retained parser input only for Python, and the engine called only the Python adapter. | A language registry retains supported source and resolver configuration. Python AST and Tree-sitter adapters feed the same graph and evidence models. |
| High | A saved Python-only result could be reused without a capability check. Archive retrieval also regenerated inventory using current rules, which can differ from a saved inventory. | Cache keys include the analyzer and optional compiler version. Archive excerpts and retrieval use the published inventory and verify the stored file hashes. Existing jobs and exports remain accessible. |
| Medium | The graph treated a bounded view and repository-wide absence alike. Non-Python module labels could collapse to the file extension. | Coverage and resolved edge counts are explicit. The React Flow view paginates, filters by language and relationship, and shows source evidence and edge direction. |
| Medium | The revision API accepted only full SHAs, and the remote CLI cloned the default branch before looking for other refs locally. | The resolver reads named refs and peels annotated tags before fetching the commit. The web form supports names, SHAs, and GitHub revision links. |
| Medium | Cold BGE inference could exceed the request deadline and lose all initialization work when the worker was stopped. | The isolated semantic worker warms separately. Queries during initialization return lexical evidence. The existing request deadline applies to inference once ready. |
| Medium | The Windows vector-cache path repeated a hash directory and could exceed the system path limit. | The cache now uses one signature that already includes the repository and snapshot. A reproduction at the affected directory went from a 295-character failing path to a 230-character writable path. |

The same `AnalysisReport` feeds Architecture, Change Impact, Investigation, retrieval, and exports. Dependency edges point from referrer to dependency. Impact follows their reverse direction. Unresolved and ambiguous references remain inspectable in JSON without being used as graph edges. Python traceback parsing remains in place. Investigation also maps source-backed JavaScript, TypeScript, Java, and C/C++ file-and-line locations. [Architecture and trust boundary](architecture.md)

## Pinned repository results

Module counts include partial parses. Edge counts are distinct directed pairs. Each example was checked against the pinned source line and against reverse impact traversal. These are bounded snapshot counts.

| Repository | Commit | Inventory | Modules | Partial / failed | Dependency edges | Call edges |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [2d-tank-simulator](https://github.com/damirdenis-tudor/2d-tank-simulator/blob/a37212b16bb8adce3738db9485a6e40668f1b31c/GitSource/BuilderPattern/Builder/Builder.cpp#L1) | `a37212b16b` | 85 | 70 | 4 / 0 | 34 | 0 |
| [Excalidraw](https://github.com/excalidraw/excalidraw/blob/2c3dcc06ec807e81ab9437eceb1a8f7a3c590743/examples/with-nextjs/src/app/page.tsx#L9) | `2c3dcc06ec` | 1,338 | 733 | 3 / 0 | 3,807 | 4,360 |
| [Dub](https://github.com/dubinc/dub/blob/6b463b4bdd9ed2fd9aa416f67b5b77d317b1471e/apps/web/app/(ee)/api/appsflyer/webhook/route.ts#L18) | `6b463b4bdd` | 2,374 | 2,212 | 1 / 0 | 5,584 | 2,595 |
| [Cal.com](https://github.com/calcom/cal.com/blob/ae027bb70e694e2d2c44569f398d6cbcee0389b1/apps/api/v2/src/app.e2e-spec.ts#L14) | `ae027bb70e` | 5,000 | 3,072 | 5 / 0 | 5,517 | 2,363 |
| [Plane](https://github.com/makeplane/plane/blob/da21a8ff8b4b0a1d7bfcca72eb184a13233bb143/apps/admin/app/(all)/(dashboard)/ai/form.tsx#L12) | `da21a8ff8b` | 5,000 | 3,041 | 0 / 0 | 7,352 | 4,829 |
| [Immich](https://github.com/immich-app/immich/blob/9b3d3d861ccf5f52f05a2a53c3a8bfb5b9bb2aee/e2e/src/specs/maintenance/server/database-backups.e2e-spec.ts#L2) | `9b3d3d861c` | 3,718 | 1,279 | 9 / 5 | 4,503 | 2,986 |
| [Housing sample](https://github.com/lohitsasanapuri/regression_ml_end_to_end/blob/3b0ef64f45fd8b823262726fd7bea94609b1c38c/src/Inference_pipeline/inference.py#L10) | `3b0ef64f45` | 48 | 16 | 0 / 0 | 10 | 47 |

Cal.com and Plane reached the 5,000-entry ceiling. The readable-byte limit excluded 1,837 Cal.com files, 1,425 Plane files, and 623 Immich files. Git omitted selected blobs in all seven acquisitions. Excalidraw’s literal import in `page.tsx` resolves to `excalidrawWrapper.tsx`. Cal.com’s `@/app.module` resolves to the sibling `app.module.ts` via configuration. In the tank simulator, changing `Builder.h` reaches `Builder.cpp` through its line-1 include. Its snapshot contains no eligible compile database. Native call handling and Java import handling were verified with synthetic fixtures. The housing sample retained 16 modules and its existing retrieval regression tests.

Submitting Excalidraw at `refs/tags/v0.18.0` resolved to `817d8c553c3389650f8b4503984a6d4a5d2f0c11` and produced 542 modules and 3,045 dependency edges in a separate snapshot. [Excalidraw v0.18.0](https://github.com/excalidraw/excalidraw/tree/v0.18.0)

## Performance and verification

The first pinned worker runs completed in roughly 8–73 seconds including acquisition and indexing. A subsequent scan of the retained commit stores took about 1.3 seconds for the housing sample, 2.1 seconds for the tank simulator, and 39.6 seconds for Cal.com, including inventory and analysis on this Windows host. No equivalent pre-upgrade timings were recorded on those pinned inputs. The saved tank-simulator report provides the structural baseline of zero dependency edges.

The isolated BGE encoder measured 124 seconds cold and 0.048 seconds warm on this host with its locally cached model and CUDA. These timings exclude repository indexing. In the live API check, the first lexical response during startup took 0.75 seconds. Follow-up lexical responses took 0.03 seconds or less. Hybrid retrieval completed about 57 seconds after app startup, and the next hybrid request took 0.08 seconds. In a separate run after the Windows cache fix, building and saving 221 embeddings took 47 seconds. Reloading the vectors through a new index took 0.75 seconds.

The Python suite passed all 38 tests. Ruff lint, Ruff format checks, strict mypy, and `pip check` passed. The frontend passed ESLint, both Vitest tests, and the production Vite build. Edge passed all five production Playwright workflows, including the pinned C++ study and a second submission from a pasted branch link. The browser tests also cover mobile widths, accessibility, WebGL fallback, impact, investigation, assistant, reports, exports, cache reuse, and cancellation.

## Remaining limits

- **Medium** · Dynamic calls and custom build or bundler behavior can remain unresolved. Java package and class graphs are supported, while Java call dispatch and JVM bytecode analysis are outside the parser. Clang assistance requires a compatible compilation database. The tank simulator’s verified graph is at file level.
- **Medium** · Large repositories can exceed the web acquisition and analysis budgets. Recognized languages without an adapter still have source and search coverage where text fits the snapshot budget. The hosted web workflow accepts public GitHub repositories. Local and private checkouts can be analyzed through the CLI.
- **Low** · Native parsers and model inference run in bounded subprocesses for web jobs. An internet-facing deployment still needs OS memory and disk quotas and an access-limited service account. [Deployment limits](web.md#hosting-and-operations)

## Start the application

Run from the repository root with Git and Node on PATH.

```powershell
conda activate langchain
$python = (Get-Command python).Source
& $python -m pip install -c constraints-langchain.txt -e '.[dev,web,clang]'
npm --prefix apps/web ci
npm --prefix apps/web run build
& $python -m uvicorn apps.api.main:app --host 127.0.0.1 --port 8090
```

Open the app and paste a repository URL. Start a new analysis for current language coverage if you open a saved Python-only report. [Local application](http://127.0.0.1:8090)

Implementation references for the installed AST and parser interfaces, module resolution, compile database, Git refs, and React Flow rendering. [Python AST](https://docs.python.org/3.10/library/ast.html) · [Tree-sitter Python](https://github.com/tree-sitter/py-tree-sitter/tree/v0.20.4) · [TypeScript module resolution](https://www.typescriptlang.org/docs/handbook/modules/reference.html) · [Clang compilation database](https://clang.llvm.org/docs/JSONCompilationDatabase.html) · [Git remote refs](https://git-scm.com/docs/git-ls-remote) · [React Flow performance](https://reactflow.dev/learn/advanced-use/performance)
