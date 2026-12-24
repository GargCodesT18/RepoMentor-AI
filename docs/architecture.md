# RepoMentor architecture

```mermaid
flowchart LR
    Web[React + TypeScript] --> API[FastAPI]
    API --> DB[(SQLite)]
    API --> Supervisor --> Worker[Python subprocess]
    Worker --> Engine[Static analysis]
    CLI --> Engine
    Engine --> Graph[NetworkX and report]
    Graph --> Worker
    Worker --> DB
    Worker --> Store[Snapshot bytes and index]
    API --> Router[Question orchestrator]
    Router --> Tools[Guide, impact, investigation, retrieval]
    Tools --> Store
    Tools --> Model[Optional hosted explanation]
    CLI --> Router
```

The API owns sessions, capacity and worker supervision. The engine can run without a web server. The SQLite store publishes reports and job state together. The filesystem holds source and index data. The UI requests only the selected graph page and source range. See [question execution](agent-orchestration.md) and [HTTP routes](web.md).

## Engine

`repomentor.engine.analyze()` is the Python entry point. It returns an `AnalysisReport` independent of the CLI. The package uses Pydantic v2 for report contracts, Git for acquisition and history, and NetworkX for directed graph analysis.

| Component | Responsibility |
| --- | --- |
| `core` | Settings, errors, and versioned report records |
| `repositories` | Git acquisition, safe inventory, SHA-256 file digests and snapshot identity |
| `analysis.parsing`, `analysis.resolution` | Python AST extraction, lexical bindings, and module resolution |
| `analysis.languages` | Language registry, Tree-sitter adapters, conservative link resolution, and optional libclang calls |
| `analysis.graphs` | Dependency and call graphs, evidence, strongly connected components, degree centrality, and traversal |
| `analysis.structure`, `analysis.metrics` | Inventory, graph coverage, and static code metrics |
| `analysis.git_history` | First-parent change frequency for the selected commit |
| `interfaces.cli` | Analysis, report export, JSON Schema, and graph queries |

Acquisition supplies bounded snapshot bytes to the adapters. They emit shared symbols and references, which feed the same dependency graph, call graph, evidence, retrieval, and change-impact engines. Paths use repository-relative forward slashes. Source spans use one-based lines and zero-based UTF-8 byte columns. Symbol IDs include the file and declaration position and may change when declarations move. Snapshot IDs incorporate repository identity, mode, revision, and ordered inventory metadata and digests. Published reports keep their source identity across analyzer upgrades.

### Resolution and metrics

Module edges point from the referencing file to its dependency. Change impact traverses in reverse to find dependents. Python resolves lexical bindings and reports Python from-import members separately. JavaScript and TypeScript resolve common relative imports, literal dynamic imports and unshadowed CommonJS requires, named re-exports, and repository-local tsconfig path aliases. Java resolves explicit type and static imports against indexed packages and classes. C and C++ resolve quoted includes relative to the source and allowlisted include directories from eligible compilation databases. Shared headers are labeled C/C++ and use the C++ grammar.

Call edges require a supported static binding. Tree-sitter recovers usable syntax after errors and reports those files as partial. Ambiguous or unresolved references remain in the report without graph edges. C/C++ references under preprocessing conditions carry a conditional marker. Java call dispatch, dynamic dispatch, most C++ overloads without libclang, external packages, Java package wildcards, and bundler-specific workspace aliases can remain unresolved.

The optional `clang` extra assists with C/C++ call lookup when `compile_commands.json` supplies repository-relative `file` and `directory` values plus an `arguments` array using the recognized flag subset. RepoMentor handles at most 16 eligible translation units and bounds the staged native snapshot at 16 MB. It passes a generated, snapshot-only VFS overlay to libclang. It never executes the compiler command, uses response files, loads plugins, or exposes host include directories. Unavailable libclang, unsupported compile arguments, and compiler diagnostics fall back to Tree-sitter.

The web process serializes snapshot loads and retains up to two decoded reports and one reusable intelligence graph. Impact and investigation use that graph after session authorization. Exports serialize the report bundle directly. The database admits one active acquisition for the exact URL and requested ref, while each session retains its own job handle. A process-held lease guards startup recovery in the shared data directory. [Production runbook](production.md)

Strongly connected components with multiple members or self-links are marked cyclic. Traversal supports direct predecessors/successors and transitive reachability. Decision points count selected syntax constructs and short-circuit branches as a structural complexity proxy. Physical text lines include comments, blanks, and recognized data formats. Git change frequency counts the paths in the available first-parent window. Renames count as a deletion plus an addition, and shallow history cannot reconstruct omitted commits.

### Trust boundary and limitations

Repository code is parsed as data. Analysis performs no imports, builds, checkouts, or dependency installations from the target. It skips symlinks and junctions, non-regular files, nested Git worktrees, common generated directories, known credential filenames, binary files, and unrecognized text formats. Recognized but unreadable files remain visible in inventory metadata. Explicit Git snapshots read ordinary committed blobs, so symlinks, gitlinks and checkout filters are bypassed. Git commands are non-interactive. Remote cloning is limited to public GitHub HTTPS, with a timeout and a shallow commit window. The timeout and scan limits are operational safeguards. They are not a hard disk quota or an operating-system sandbox.

Reports can include file paths, symbol names, and dependency or call expressions. Use commit mode for reproducible input. Recognized text in languages without structural adapters remains available for inventory and retrieval. The installed Python version and pinned Tree-sitter grammars determine syntax coverage. The additive `analyzer_version` and `coverage` fields identify current analyses, and the original report shape remains readable.
