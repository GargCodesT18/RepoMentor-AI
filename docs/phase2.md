# Phase 2 intelligence

Phase 2 consumes the Phase 1 `AnalysisReport` and returns Pydantic records with `schema_version="2.0"`. Each record carries the repository ID, snapshot ID, and revision. Phase 1 analysis, graph queries, report schemas, and commands keep their existing contracts.

| Python interface | Result |
| --- | --- |
| `repomentor.intelligence.impact.simulate(report, target, line=..., patch=...)` | Affected entities, reverse paths, uncertainty counts, and likely tests |
| `repomentor.intelligence.architecture.assess(report, weights=...)` | Ranked module risks with SCCs, coupling, centrality, and complexity |
| `repomentor.intelligence.git_evolution.analyze_evolution(report, source)` | Bounded history, monthly activity, hotspots, and co-changing path pairs |
| `repomentor.intelligence.investigation.investigate(report, symptom, suspected=...)` | Mapped stack or log observations and ranked candidate causes |
| `repomentor.intelligence.retrieval.build_index(report, source).search(question)` | Ranked excerpts, component scores, and graph expansion evidence |
| `repomentor.intelligence.explanations.explain(index, question, provider=...)` | Deterministic source references with optional structured interpretation |

Use the Phase 1 `Settings` used for analysis when rebuilding an index with customized inventory limits. Commit-mode source may be a local or public Git repository containing the exact report commit. Worktree mode verifies the complete inventory and digests before indexing. Keep caches outside the analyzed tree or under an ignored directory such as `.cache`. Use a cache directory controlled by the caller. Indexes contain source excerpts.

## CLI

Use the existing `langchain` environment. Install the optional `semantic` and `llm` package extras as needed. The tested CUDA build was already installed. The project constraints leave the choice of platform-specific PyTorch wheel to the environment.

```powershell
conda activate langchain
$python = (Get-Command python).Source
& $python -m pip install -c constraints-langchain.txt -e '.[dev,semantic,llm]'
& $python -m repomentor analyze data/raw/regression_ml_end_to_end --revision HEAD --output report.json
& $python -m repomentor impact report.json 'src/feature_pipeline/process.py'
& $python -m repomentor architecture report.json
& $python -m repomentor evolution report.json data/raw/regression_ml_end_to_end
& $python -m repomentor investigate report.json --log-file traceback.txt
& $python -m repomentor retrieve report.json data/raw/regression_ml_end_to_end 'remove_outliers' --cache-dir .cache/repomentor
& $python -m repomentor explain report.json data/raw/regression_ml_end_to_end 'How does remove_outliers work?'
```

Add `--semantic` to retrieve or explain for local BGE. The adapter uses locally cached safetensors at revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`. It tries CUDA in automatic mode and uses CPU when CUDA is unavailable or raises a runtime error. Configure `HF_HUB_CACHE` if you keep model files outside the default Hugging Face cache. Python callers can request a public model download with `BGE(allow_download=True)`. Without the model, the index and queries continue in lexical mode. [BGE model and usage](https://huggingface.co/BAAI/bge-small-en-v1.5)

Hosted interpretation requires the explicit `--llm` flag and `OPENROUTER_API_KEY`. Configure `REPOMENTOR_LLM_MODEL`, `REPOMENTOR_LLM_BASE_URL`, `REPOMENTOR_LLM_TIMEOUT`, `REPOMENTOR_LLM_MAX_OUTPUT_TOKENS`, and `REPOMENTOR_LLM_INPUT_BUDGET` as needed. The default model uses OpenRouter's free route. Hosted requests send the question and bounded source excerpts, so use a provider and model authorized to receive the selected source. The adapter masks common credential literals and never includes its credential in the payload. An alternate provider can implement the `Provider` protocol. [OpenRouter API](https://openrouter.ai/docs/api/reference/overview)

## Ranking and provenance

- **Impact** follows callers and importers in reverse. Each step identifies the original static edge and its source citations. Symbol-to-file steps are explicitly inferred and allow conservative file-level propagation. Priority is the reciprocal of hop distance, multiplied by 0.65 for paths with file scope and divided by `1 + 0.15 × min(uncertain relationships, 10)`. The selected scopes and path uncertainty are reported, and ambiguous and unresolved edges are excluded from traversal. Test candidates come from reachable files classified as tests. Unified diffs use added new-side lines and coarse file seeds for deleted lines in surviving files. Entirely deleted files, Git-quoted exotic filenames, and unavailable lines can be unmapped.
- **Architecture** uses a weighted mean of SCC cycle membership, outgoing degree, incoming degree, directed betweenness, and decision points. Outgoing degree, incoming degree, and decision points are divided by their snapshot maxima. Default weights are 3, 2, 2, 1, and 2. Large graphs use a deterministic 64-source betweenness sample with seed 0. Incoming degree as a share of edges measures dependency concentration. Ties use repository-relative path order.
- **Evolution** compares available first-parent commits in a fixed revision window. Monthly counts use UTC commit time. The recent count uses the newest half of the window. Hotspot score is the path's share of compared commits scaled by `0.5 + 0.5 × relative complexity`. Co-change requires at least two comparable commits with both paths and uses explicit pair limits. Renames count as separate paths. Shallow boundary commits without available parent comparisons are excluded conservatively.
- **Investigation** prioritizes mapped stack or log frames from deepest or latest to earliest, then explicit suspects. Identifier matches and bounded forward graph traversal supply weaker candidates. A suffix match can map an absolute traceback path to a unique repository file. User-reported observations and static paths remain separate from the actual fault.
- **Retrieval** indexes Python declaration spans, documentation headings, notebook cell sources, and text spans in other recognized source and test files from the verified inventory. Notebook IDs include the cell number and cell-local line range. BM25 keeps complete identifiers and their snake or camel case components. Scores are divided by the query's maximum lexical score. Nonnegative cosine scores and lexical scores are fused at 45% and 55% by default. One hop of graph expansion contributes up to 0.12 times the seed score. Ranking ties use chunk ID. Repeated text in a file is deduplicated for context. Cache reuse verifies the source snapshot, chunk records, embedding model key, and vector dimensions. It avoids re-encoding documents and rebuilds lexical postings in memory.
- **Explanations** construct a byte-bounded JSON payload and set a separate provider output token limit. Source excerpts are untrusted data and the provider receives no tools. Interpretations cite only IDs actually delivered in the bounded payload. Unsupported IDs, malformed output, unavailable providers, and timeouts return structured deterministic evidence. Citation validation checks provenance and coordinates. Interpretation semantics still require human review.

Graph paths report one deterministic shortest path per reached entity. Scores rank heuristic observations and should be compared within the selected snapshot. Source references use one-based inclusive lines. Notebook references use a one-based cell number and cell-local lines, with outputs excluded. Static paths inherit Python resolution limits from Phase 1. Large lines and indexes may be truncated, and unavailable provider or embedding features may reduce the resulting evidence.

## Evaluation and Phase 3 integration

```powershell
& $python scripts/evaluate_phase2.py data/raw/regression_ml_end_to_end tests/fixtures/retrieval_sample.json
& $python scripts/evaluate_phase2.py data/raw/regression_ml_end_to_end tests/fixtures/retrieval_sample.json --embedding cpu
& $python scripts/evaluate_phase2.py https://github.com/pallets/itsdangerous tests/fixtures/retrieval_itsdangerous.json
& $python -m pytest
& $python -m ruff check .
& $python -m ruff format --check .
& $python -m mypy
```

The evaluator deduplicates ranked paths before calculating file-level Recall@K and MRR@K. It compares graph expansion with the same index and model settings. The hand-labeled fixtures measure retrieval on small targeted questions. They do not measure incident-diagnosis accuracy or generalization. Synthetic graph tests check exact paths and known caller direction.

| Repository revision | Questions | Retrieval | Recall@3 | MRR@3 | MRR@3 without graph |
| --- | ---: | --- | ---: | ---: | ---: |
| Housing sample `3b0ef64` | 6 | BM25 | 0.833 | 0.667 | 0.667 |
| Housing sample `3b0ef64` | 6 | BGE hybrid on CPU | 0.833 | 0.667 | 0.667 |
| Housing sample `3b0ef64` | 6 | BGE hybrid on CUDA | 0.833 | 0.667 | 0.667 |
| ItsDangerous `672971d` | 4 | BM25 | 1.000 | 0.875 | 0.750 |

The housing run indexed 246 chunks and the ItsDangerous run indexed 235. Graph expansion improved MRR on the independent lexical fixture and tied the baseline on the housing fixture. The hosted adapter was verified with the actual SDK and a local mock transport, including credential handling, redirects, and citation validation.

Phase 3 can render these records with `model_dump(mode="json")` and derive schemas with `model_json_schema()`. Retain the originating Phase 1 report, display the snapshot on every result, and resolve evidence links by repository-relative file path and source span. Serve reports generated by a trusted analysis worker and keep index storage isolated by repository. For async interfaces, run synchronous Git, indexing, and provider work in bounded workers.
