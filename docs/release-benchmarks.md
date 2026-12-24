# Release benchmarks

## RC2 verification rerun

Measured on Windows with an Intel Core i7-13620H and Python 3.10.20 in the `langchain` environment. The retrieval evaluator takes the top three chunks under a 12,000-byte context budget. File and span recall are averaged over answerable questions.

| Workload | Observed result |
| --- | --- |
| [Multilingual fixture](../tests/fixtures/retrieval_repository.json), lexical | File recall 0.917, mean reciprocal rank 1.000, and span recall 0.917. Both absent topics returned no hits. Adding graph expansion left the scores unchanged. |
| Multilingual fixture, BM25 and CPU BGE | Same scores on answerable questions. Both absent topics returned hits. Cold index setup, including local model loading, took 292.1 seconds in this concurrent run. |
| [Housing ML sample](../tests/fixtures/retrieval_sample.json), lexical, `3b0ef64f45` | File recall 0.833 and mean reciprocal rank 0.667 across six labeled questions and 246 indexed chunks. Graph expansion left recall at 0.833 and reduced mean reciprocal rank to 0.639. |
| Housing ML sample, BM25 and CPU BGE | File recall 0.833 and mean reciprocal rank 0.639 with or without graph expansion. Cold index setup with cached model weights took 217.1 seconds on the shared host. |
| Filtered graph pages, 5,000 nodes and 25,000 edges | Median 332.27 ms when rebuilding the view and 22.98 ms when reusing it, across 20 pages per mode. |

Graph timings exclude HTTP, SQLite, serialization, and browser rendering. The runs shared the machine with other release checks. The labels in the housing fixture cover files. Its span recall and absent-topic rate are unmeasured. Reproduce these workloads with the [testing commands](testing.md#performance-and-retrieval-quality).

The Vite build reported 349.67 kB of entry JavaScript (109.75 kB gzip), down from 350.05 kB uncompressed before the interface changes. The roughly 882 kB WebGL bundle (238 kB gzip) loads separately when the preview is visible and motion is enabled. These are build sizes. Page-load latency was outside this measurement.

## 1.0.0 RC2

The [retrieval fixture](../tests/fixtures/retrieval_repository.json) has six answerable questions and two absent topics. All runs used three returned chunks per question and a 12,000-byte retrieval budget.

| Mode | File recall@3 | MRR@3 | Span recall@3 | No-hit rate for absent topics |
| --- | ---: | ---: | ---: | ---: |
| BM25 | 0.917 | 1.000 | 0.917 | 2 of 2 |
| BM25 and CPU BGE | 0.917 | 1.000 | 0.917 | 0 of 2 |

Graph expansion left these scores unchanged. CPU BGE returned matches for both absent topics, with no gain on the answerable cases. The fixture is intentionally small and cannot calibrate a semantic confidence threshold. The RC1 figures below use an older evaluator that ranked unique paths from a wider chunk window.

The RC2 graph microbenchmark used 5,000 nodes and 25,000 edges. Across 20 pages per mode, median time was 309.85 ms rebuilding the filtered view and 14.57 ms reusing it. The measurement excludes HTTP and serialization.

## 1.0.0 RC1

Measured on Windows with Python 3.10.20. See [testing](testing.md) for commands and fixture requirements.

| Workload | Observed result |
| --- | --- |
| Filtered graph pages, 5,000 nodes and 25,000 edges | Median 206.56 ms rebuilding and 6.15 ms reusing the view across 20 pages per mode |
| Building the evidence graph for Excalidraw at 2c3dcc06ec | 1.204 and 1.035 seconds before path validation reuse. 0.510, 0.467 and 0.518 seconds after reuse and removing duplicate ID computation |
| Six labeled sample questions at 3b0ef64f45, 246 chunks | Recall@3 of 0.833 and MRR@3 of 0.667 with BM25 and with CPU BGE hybrid search. Graph expansion left both metrics unchanged |

The graph timings exclude acquisition, report deserialization, HTTP and browser rendering. The evidence measurement times RepositoryGraph construction on an already loaded public snapshot. Runs occurred under variable concurrent load. Treat these as local observations. The small retrieval set cannot establish quality across other repositories.

## Historical comparison

The benchmark compared a frozen copy of the pre-change API with an earlier API build on Windows build 26300, Intel Core i7-13620H, NVIDIA RTX 4060 Laptop GPU (8 GiB), Python 3.10.20, SQLite 3.51.2, and Git 2.51.1. Each repository used the same commit, 5,000-file limit, 12 MB readable-byte limit, and one worker. API timings use FastAPI's in-process test client. One fresh job and one cache-hit job ran for each variant. Each warm sequence measured seven overview requests, seven graph requests, five impact requests, and two full JSON exports.

From the workspace root on Windows, point each run at a new state directory.

```powershell
conda activate langchain
$python = (Get-Command python).Source
foreach ($repo in 'tank','housing','excalidraw','cal') {
  & $python -m scripts.benchmark_release $repo --state ".pytest_cache/benchmark-$repo"
}
$env:OMP_NUM_THREADS = '4'
$env:MKL_NUM_THREADS = '4'
& $python -m scripts.benchmark_release cpu
& $python -m scripts.benchmark_release cuda
```

| Pinned repository | Inventory / module edges | Fresh job, s | Cache-hit job, s | Peak API working set, MiB |
| --- | ---: | ---: | ---: | ---: |
| Tank Simulator `a37212b16b` | 85 / 34 | 9.53 → 7.84 | 4.15 → 4.76 | 98 → 91 |
| Housing `3b0ef64f45` | 48 / 10 | 7.44 → 9.45 | 3.76 → 4.31 | 75 → 72 |
| Excalidraw `2c3dcc06ec` | 1,338 / 3,807 | 29.80 → 71.73 | 8.28 → 14.20 | 906 → 848 |
| Cal.com `ae027bb70e` | 5,000 / 5,517 | 64.78 → 54.31 | 16.99 → 18.44 | 1,153 → 1,108 |

| Pinned repository | Overview median, ms | Graph page median, ms | Impact median, ms | Impact maximum, ms | Export median, ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Tank Simulator | 7.78 → 15.22 | 6.98 → 9.24 | 86.92 → 9.66 | 116.92 → 22.86 | 123.95 → 33.58 |
| Housing | 12.36 → 16.20 | 10.31 → 22.24 | 17.98 → 36.10 | 22.42 → 63.83 | 13.80 → 56.51 |
| Excalidraw | 27.79 → 64.85 | 20.51 → 36.44 | 2,928.12 → 18.37 | 2,979.36 → 5,418.90 | 1,868.63 → 1,294.06 |
| Cal.com | 35.15 → 72.63 | 33.49 → 102.33 | 4,181.80 → 80.23 | 5,211.77 → 4,225.00 | 2,245.84 → 1,994.99 |

The graph request uses a limit of 80 and offset of 80. That is an empty second page for the small repositories and a populated second page for Excalidraw and Cal.com. Cal.com hit the entry limit and excluded 1,837 files for the readable-byte limit. All module edge counts matched between variants.

The largest gain was repeated impact against the same decoded snapshot. The first impact call still constructs the shared evidence graph and was the slowest sample on the larger repositories. Excalidraw and Cal.com exports were roughly 59 and 90 MiB respectively. JSON exports still buffer one output and therefore use a separate concurrency bound. Acquisition includes network variability, and final measurements overlapped browser and regression checks. Overview, graph, and acquisition timings do not establish a speedup. API peak working set excludes Git and worker processes.

| Local BGE device | Cold query, s | Warm median, ms | Host peak working set, MiB |
| --- | ---: | ---: | ---: |
| CPU | 108.18 | 23.62 | 885 |
| CUDA | 26.56 | 56.07 | 1,192 |

These are one fresh process and five warm runs of one short fixed query per device, with a local model cache. Host peak working set excludes GPU VRAM. Existing retrieval tests exercise cache corruption recovery, lexical fallback, and verified citations. Queue tests cover duplicate submissions, cancellation, acquisition fallback, worker timeouts, and restart behavior. The native deployment uses one analysis worker by default.
