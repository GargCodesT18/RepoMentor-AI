# RC2 repository validation

The Windows release run submitted ten public GitHub revisions through FastAPI’s test client and the production worker. One job ran at a time in fresh state on a host shared with other release checks. The server used its default limits, including 5,000 inventory entries, 384,000 bytes per file, 12,000,000 readable bytes, a 128 MB transfer budget, a 180-second job deadline and 2,000 retrieval chunks. The run used lexical retrieval without a hosted provider.

| Pinned repository | Fresh job | Inventory / module edges | Stack signals or acquisition result |
| --- | ---: | ---: | --- |
| [Shopverse](https://github.com/JibMalik175/shopverse-multi-vendor-ecommerce/tree/3147e1868d5665bf843faeb9aab2fb589b12bef1) | 22.42 s | 142 / 242 | React, Express, TypeScript |
| [Stock and Shop](https://github.com/Saanvi-Rao/stock-and-shop-mern-ecommerce/tree/b6b0e895b274f5739b19903c3337f275c7e9b24f) | 34.36 s | 137 / 277 | React, Express |
| [MoneyManager](https://github.com/manohar6317/moneyManager/tree/db85581822b4056e6b8625cd97104b3904ba7b04) | 41.97 s | 167 / 166 | React, Spring, Maven |
| [Personal Finance Manager](https://github.com/urugondavishnu/personal-finance-manager/tree/0c79ef0dc1c307295b5a7639f5b2f0f1fd7b08aa) | 14.43 s | 48 / 37 | Spring, Maven |
| [Reactive Resume](https://github.com/AmruthPillai/Reactive-Resume/tree/e4918189f72fdbfab9b3b4a0f4b17e60f8d2e6eb) | 137.46 s | 3,644 / 2,377 | React, TypeScript, Docker |
| [Open WebUI](https://github.com/open-webui/open-webui/tree/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4) | 180 s deadline, then 107.33 s on retry | 5,000 / 25 on retry | FastAPI, TypeScript, Cargo. The retry omitted content for 591 paths |
| [Excalidraw](https://github.com/excalidraw/excalidraw/tree/c2afe49b0c37eef1983e65fc6a4a15d873a1fd0c) | 66.71 s | 1,479 / 835 | React, Next.js example, TypeScript |
| [Dify](https://github.com/langgenius/dify/tree/a480a373c33add2bb6315aef3fd0f1805cbb44dd) | 165.19 s | 5,000 / 0 | Tree-only fallback omitted all source content |
| [2D Tank Simulator](https://github.com/damirdenis-tudor/2d-tank-simulator/tree/a37212b16bb8adce3738db9485a6e40668f1b31c) | 18.65 s | 85 / 34 | C++ headers and source |
| [Housing ML pipeline](https://github.com/lohitsasanapuri/regression_ml_end_to_end/tree/3b0ef64f45fd8b823262726fd7bea94609b1c38c) | 13.21 s | 48 / 10 | Python, FastAPI, Streamlit, scikit-learn |

Times include GitHub transfer, worker startup, analysis, persistence and polling. Inventory counts include paths whose content was omitted. Framework labels describe static signals in the inspected source.

## Evidence checks

For each of the nine API snapshots with readable source, the check matched a module edge to an import or include in the pinned source. A reverse impact query returned the caller when given the dependency. Sample impact, retrieval and guide citations resolved against the snapshot source and matched the Git blob after applying the app’s redaction. “Where should I start?” took the guide route and returned local evidence with the provider disabled.

Four of the nine retrieval questions returned the labeled path and line within three chunks. All four path hits included the labeled line. Each question samples one dependency, so the results describe this set of prompts.

| Repository | Caller and checked line | Reverse impact target | Retrieval question | Rank of labeled line |
| --- | --- | --- | --- | ---: |
| Shopverse | [app.ts:7](https://github.com/JibMalik175/shopverse-multi-vendor-ecommerce/blob/3147e1868d5665bf843faeb9aab2fb589b12bef1/server/src/app.ts#L7) | `server/src/config/database.ts` | Where does the Express app import its database connection? | 3 |
| Stock and Shop | [index.js:8](https://github.com/Saanvi-Rao/stock-and-shop-mern-ecommerce/blob/b6b0e895b274f5739b19903c3337f275c7e9b24f/server/index.js#L8) | `server/config/connectDB.js` | Where does the Express server import connectDB? | Miss |
| MoneyManager | [App.jsx:3](https://github.com/manohar6317/moneyManager/blob/db85581822b4056e6b8625cd97104b3904ba7b04/moneymanagerwebapp/src/App.jsx#L3) | `moneymanagerwebapp/src/pages/Income.jsx` | Where does the React application wire in the Income page? | 1 |
| Personal Finance Manager | [AuthController.java:6](https://github.com/urugondavishnu/personal-finance-manager/blob/0c79ef0dc1c307295b5a7639f5b2f0f1fd7b08aa/src/main/java/com/vishnu/financemanager/controller/AuthController.java#L6) | `src/main/java/com/vishnu/financemanager/service/AuthService.java` | Where does the Java AuthController import AuthService? | 1 |
| Reactive Resume | [main.tsx:5](https://github.com/AmruthPillai/Reactive-Resume/blob/e4918189f72fdbfab9b3b4a0f4b17e60f8d2e6eb/apps/web/src/main.tsx#L5) | `apps/web/src/router.tsx` | Where does the web main entry point import the resume router? | Miss |
| Open WebUI | [vite.config.ts:3](https://github.com/open-webui/open-webui/blob/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/vite.config.ts#L3) | `scripts/build-info.js` | Where does Open WebUI’s Vite config import the build information script? | Miss |
| Excalidraw | [page.tsx:9](https://github.com/excalidraw/excalidraw/blob/c2afe49b0c37eef1983e65fc6a4a15d873a1fd0c/examples/with-nextjs/src/app/page.tsx#L9) | `examples/with-nextjs/src/excalidrawWrapper.tsx` | Where does the Next.js app load the client-only Excalidraw wrapper? | 2 |
| 2D Tank Simulator | [Builder.cpp:1](https://github.com/damirdenis-tudor/2d-tank-simulator/blob/a37212b16bb8adce3738db9485a6e40668f1b31c/GitSource/BuilderPattern/Builder/Builder.cpp#L1) | `GitSource/BuilderPattern/Builder/Builder.h` | Where is the Builder class header included by the C++ Builder implementation? | Miss |
| Housing ML pipeline | [inference.py:9](https://github.com/lohitsasanapuri/regression_ml_end_to_end/blob/3b0ef64f45fd8b823262726fd7bea94609b1c38c/src/Inference_pipeline/inference.py#L9) | `src/feature_pipeline/process.py` | Where does housing prediction import preprocessing functions? | Miss |

Reactive Resume, Open WebUI and Excalidraw reached the 2,000-chunk cap. Three misses occurred below that cap. A graph can retain an edge whose source search omits, and lexical ranking can surface the imported module ahead of the importing line.

The separate six-question [housing fixture](../tests/fixtures/retrieval_sample.json) scored 0.833 file recall@3 with 246 lexical chunks. Mean reciprocal rank was 0.667 without graph expansion and 0.639 with expansion. The fixture labels paths and therefore provides no line-level score.

A separate Dify run invoked the existing pinned-archive acquisition directly with the same transfer and inventory caps. It downloaded 65.7 MB in 49.86 s and analyzed 5,000 of 19,544 eligible paths, with 4,087 module edges. The readable-byte budget excluded content for 3,146 inventoried files and the retrieval index reached 2,000 chunks. The check matched the Flask migration startup import at `api/app.py:54` to `api/app_factory.py` and verified reverse impact, three citation spans and the labeled line at rank two. This archive run had no Git history. [Dify startup source](https://github.com/langgenius/dify/blob/a480a373c33add2bb6315aef3fd0f1805cbb44dd/api/app.py#L54)

The direct Open WebUI archive transfer also reached its 60-second deadline. A local spot check retrieved two pinned files, used `backend` as the Python source root and found the FastAPI import edge from `main.py` to `config.py`. Reverse impact returned `main.py`. All three lexical citations opened against the pinned source, but their line ranges missed the target import. This two-file run measures a single dependency. [Open WebUI entry point](https://github.com/open-webui/open-webui/blob/8f8ff29b4c6e869049ccc915b2d73ab5ff3f03d4/backend/open_webui/main.py#L47)

RepoMentor self-analysis used a temporary copy of Git-listed working files, including untracked release source and excluding ignored artifacts. The copy contained 154 inventory entries, 357 module edges and 1,911 retrieval chunks. The graph matched the import from `apps/api/main.py` to `apps/api/workspaces.py`. The exact import span ranked second for “Where does the FastAPI entry point import Workspace?” The routed impact question found 15 potentially affected targets and emitted 15 snapshot-valid references. [RepoMentor source](../apps/api/main.py)

The source checks found two defects. The guide now detects quoted ECMAScript imports such as `'react'`, `"express"` and `"next/headers"`. The assistant now keeps specific code questions about an entry point on the retrieval route. [Orchestration regression tests](../tests/test_orchestration.py)

## Reproduce a check

Start the local web service as described in the [README](../README.md). Submit a repository from the table using its full revision and wait for the job result. For readable snapshots, select the caller in the dependency graph and inspect the edge evidence. Run **Impact** on the dependency and check the caller in the results. For an exact three-chunk retrieval trial, send `{"question":"…","top_k":3}` to `POST /api/snapshots/{id}/explain` with the session used for submission. Open a returned citation and compare its line range with the pinned source above.

The [release benchmark script](../scripts/benchmark_release.py) runs fresh and cache-hit jobs for selected repositories in isolated state. The [retrieval evaluator](../scripts/evaluate_phase2.py) takes a labeled fixture and reports path recall, span recall, mean reciprocal rank and the absent-topic no-hit rate.

From the repository root, run the housing fixture against its pinned revision.

```sh
python -m scripts.evaluate_phase2 https://github.com/lohitsasanapuri/regression_ml_end_to_end tests/fixtures/retrieval_sample.json --revision 3b0ef64f45fd8b823262726fd7bea94609b1c38c --cutoff 3
```
