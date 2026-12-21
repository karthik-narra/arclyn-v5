<p align="center">
  <a href="https://arclyn-v5.onrender.com/"><img src="frontend/logo.svg" width="74" height="74" alt="Arclyn"></a>
</p>

<h1 align="center">Arclyn V5</h1>

> [Open the Arclyn V5 demo](https://arclyn-v5.onrender.com/). The free server can take about a minute to wake up. Try the bundled order-service project or a small public GitHub repository. In Assistant, ask **Which file defines place_order?** and follow the citation. See the [V5 comparison report](docs/ARCLYN_V5_PUBLIC_PARITY.md) for the original interface review.

<p align="center"><strong>Trace a code change from one function to the files and tests that depend on it.</strong></p>

<p align="center">
  <a href="https://arclyn-v5.onrender.com/"><strong>Live demo ↗</strong></a>
  &nbsp;·&nbsp; <a href="#quick-start">Quick start</a>
  &nbsp;·&nbsp; <a href="#architecture">Architecture</a>
  &nbsp;·&nbsp; <a href="#verification">Tests</a>
</p>

<p align="center">
  <img src="docs/readme/stack.svg" width="504" alt="Python 3.13, FastAPI, NetworkX, Tree-sitter and SQLite">
</p>

Arclyn turns source code into an interactive knowledge graph. Follow calls and imports, inspect quality findings, and export a review of the repository. The local workspace adds revision comparison and an assistant that cites the code behind its answers.

[![Live Arclyn graph with place_order at the center, connected to pricing, shipping, storage, the API and tests](docs/readme/order-graph.png)](https://arclyn-v5.onrender.com/)

<p align="center"><em>Live demo · The checkout path through the bundled <a href="frontend/example.json">order service</a>.</em></p>

## Explore a change

**What could break if the shipping fee changes?** [Open the demo](https://arclyn-v5.onrender.com/) and start with the preloaded example. No account is required. The free instance may take about a minute to wake up.

![Review workflow from selecting shipping_fee and tracing place_order to inspecting complexity and exporting a report](docs/readme/workflow.svg)

1. Select `shipping_fee` in the graph. Follow the incoming call from `orders.place_order`.
2. Select `place_order`. The impact view points to `api.py` and `tests/test_orders.py`. The checkout test asserts a total of **1,150**, including shipping.
3. Review the complexity finding for `shipping.py`. Export the PDF for a review meeting or the JSON for further analysis.

<details>
<summary><strong>View the local quality panel</strong> · Complexity, source location and suggested review</summary>

![Local quality panel with the shipping function's cyclomatic complexity of 11 and four additional findings](docs/readme/quality-review.png)

</details>

## Features

| Capability | Public mode in this workspace | Local workspace |
| --- | --- | --- |
| Repository input | Bundled example or small public GitHub repository | GitHub, files, folders or pasted code |
| Knowledge graph | Search, filter, open redacted public source and export SVG or PNG | Jump from a node to its source and inspect dependencies |
| Change impact | Trace paths and related tests up to twelve steps | Adjust depth, inspect paths and find related tests |
| Code quality | Review findings, severity and complexity | Inspect evidence and open the affected lines |
| Reports | Section previews, PDF, JSON, CSV, Markdown, ZIP and temporary revision comparison | Save revisions and compare changes across snapshots |
| AI and ML | On-device Qwen with BGE retrieval, DistilBERT and static symbol search | Source excerpts, local models, saved conversations and experimental scoring |

**Language coverage** spans Python, JavaScript, TypeScript, Java, C and C++. Python has the most extensive quality checks. The public service accepts up to 100 source files and 750 KB of selected source. See [coverage and operating limits](docs/OPERATIONS.md#anonymous-github-analysis).

## Ask Arclyn in the public demo

Open **Assistant** and select **Qwen2.5-Coder-0.5B-Instruct Q4_K_M** under Language model. Ask **Which file defines place_order?** Check the highest-ranked match in Source index, then open a numbered citation in Code Explorer. **Search** ranks sources with **BGE-small-en-v1.5 F16** alone. **Ask** passes the highest-ranked source records to Qwen. Verify generated answers against the source.

Allow up to 569 MB and several minutes on first use of Qwen with BGE. A modern desktop browser with spare memory is recommended. The browser caches verified weights if storage permits. The models run in a worker on the visitor's CPU. Neither a local model server nor a provider key is needed. For a smaller download choose DistilBERT, or use Static analysis for no model download. Switching modes after an error labels the fallback explicitly.

The default [DistilBERT](https://huggingface.co/Xenova/distilbert-base-cased-distilled-squad) option extracts short answers from graph facts. Ask a specific question in English about a function, file count or language. First use downloads up to 89 MB of runtime and model files. Questions stay in the tab. Graphs, reports and repository analysis work independently.

### Optional Cloudflare configuration

The browser release disables the cloud endpoint. Separate deployments configured for Workers Free can instead use the following models with explicit consent per question.

- **Qwen2.5-Coder 32B** explains selected graph relationships, architecture, complexity and existing static warnings. It can suggest a correction and a test. Treat generated explanations as hypotheses and check the source.
- **BGE Small** reranks up to ten candidate symbols by semantic similarity. Try `delivery cost` on the order service. Search uses a fixed vocabulary and a shortlist, so it can miss relevant code.
- **Privacy** · Arclyn matches your question on the server. Only numbered relationships, counts, known rule labels and approved topic terms go to [Cloudflare Workers AI](https://developers.cloudflare.com/workers-ai/platform/data-usage/). No raw source, paths, original identifiers or verbatim questions are sent to the models. Keep private data out of the public app.

AI has shared [free usage limits](docs/OPERATIONS.md#public-cloud-ai). The graph, findings and exports remain available when AI is off or unavailable.

## Architecture

Arclyn parses repository code without executing it. Both modes share the original V5 frontend and analysis engine. The public worker exits after analysis. A bounded collection of redacted reports and optional cloud contexts stays in server memory for up to ten minutes. The browser holds recent public revisions and temporary chats in tab memory. In the local workspace, **Save & index** preserves a revision for search, comparison and follow-up questions.

![Two inputs feed FastAPI validation, Python AST or Tree-sitter parsing, and NetworkX graph analysis. Both modes return findings and reports. Only local users can save SQLite snapshots.](docs/readme/architecture.svg)

| Layer | Technology and responsibility |
| --- | --- |
| Interface | JavaScript modules, TypeScript contracts, CSS and interactive SVG |
| API and parsing | Python 3.13, FastAPI, Pydantic, Python AST and Tree-sitter |
| Analysis | NetworkX directed graphs, static quality rules and source locations |
| Local data and inference | SQLite, llama.cpp, BGE, Qwen2.5-Coder and experimental XGBoost |
| Delivery and testing | Docker, Render, pytest, Node.js test runner and Playwright |

## Local AI and machine learning

Ask **“Who calls place_order?”** after saving the example. Arclyn can answer this question directly from the graph. The numbered citations open the relevant source excerpts in the saved revision.

![Local assistant identifying api.submit and test_checkout as callers of place_order, with line references for each file](docs/readme/caller-evidence.png)

- **Retrieval** combines keyword matches, symbol relationships and semantic similarity. Use lightweight local concepts or BGE-small-en-v1.5 for 384-dimensional embeddings.
- **Generation** runs optional Qwen2.5-Coder Instruct models (0.5B or 1.5B) locally through llama.cpp. Check generated explanations against the cited source.
- **Experimental ML** ranks Python files using 13 structural features and a separately installed, signed XGBoost model. Scores are uncalibrated and intended for research. See the [model card](docs/MODEL_CARD.md) and [evaluation](docs/ML_EVALUATION.md).

## Quick start

### Run locally

Use Git and Python 3.13 with access to this private repository. The core workspace runs without a frontend build, model weights or a paid API key.

```sh
git clone https://github.com/karthik-narra/arclyn-v5.git
cd arclyn-v5
```

**Windows · PowerShell**

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-languages.txt
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8002 --no-access-log --no-proxy-headers
```

<details>
<summary><strong>macOS or Linux</strong></summary>

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r requirements-languages.txt
.venv/bin/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8002 --no-access-log --no-proxy-headers
```

</details>

Open the [local workspace](http://127.0.0.1:8002/), select **Workspace** and choose **Save & index** to enable the assistant and reports. Keep local mode on loopback. The [interactive API reference](http://127.0.0.1:8002/docs) is available while the server runs.

<details>
<summary><strong>Optional Windows x64 model setup</strong></summary>

Stop the standalone server before starting the managed launcher. The [setup script](scripts/setup-local.ps1) downloads and verifies the pinned CPU runtime, BGE and Qwen weights. Allow at least 2.3 GB of free disk space.

```powershell
.\scripts\setup-local.ps1
.\Start-Arclyn.bat
```

Use the browser tab opened by the launcher. It selects an available loopback port starting at 8002. Keep the same browser profile and port to access saved snapshots. See [models and storage](docs/OPERATIONS.md#models-and-storage).

</details>

## Verification

| Check | Recorded result |
| --- | --- |
| [Bundled example](frontend/example.json) | 8 Python files, 37 nodes, 94 relationships and 5 findings |
| [MarkupSafe at `4e11127`](https://github.com/pallets/markupsafe/tree/4e111271b1494995708a9e878a10829b5e10c7ba) | 280 nodes, 609 relationships and 9 findings across 12 parsed files. One C file had a parse error. |
| [Public API](tests/test_public.py) and [release checks](tests/test_candidate.py) | 23 targeted pytest cases passed, including input limits, isolation and report integrity |
| [Frontend tests](tests/arclyn-unit.mjs) | 26 Node.js tests passed |
| [Public browser checks](tests/public.mjs) | Chrome at 390 and 1440 px verified graph navigation, impact and all five report downloads on loopback |
| [Retrieval evaluation](artifacts/evaluations/retrieval-results.json) | BGE hybrid search achieved **0.9792 mean Recall@5** on 12 [fixture questions](tests/rag_cases.json). This measures retrieval of relevant evidence on that set. |

<a name="phase-5-defect-prediction"></a>
<a name="verify-and-prepare-a-build"></a>

<details>
<summary><strong>Install the ML dependencies and reproduce the test runs</strong></summary>

Use PowerShell, the virtual environment above, Node.js 24 and npm. The Python suite imports the offline ML dependencies. The smoke check uses installed Chrome and temporary loopback servers.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-ml.txt -r requirements-languages.txt
.\.venv\Scripts\python.exe -m pytest tests/test_public.py tests/test_candidate.py -q
npm.cmd ci
npm.cmd test
npm.cmd run lint
npm.cmd run typecheck
npm.cmd run build
.\.venv\Scripts\python.exe -B scripts/verify_public_parity.py smoke
```

For the full test matrix, see [operations and verification](docs/OPERATIONS.md#troubleshooting-and-verification).

</details>

## Repository guide

| Path | Contents |
| --- | --- |
| [`backend/app/`](backend/app/) | FastAPI entry points, ingestion, language adapters, graph, quality, assistant and ML |
| [`frontend/`](frontend/) | Public and local interfaces, graph rendering and the example project |
| [`tests/`](tests/) · [`scripts/`](scripts/) | Fixtures, regression tests, model setup, launchers and evaluation tools |
| [`datasets/`](datasets/) · [`artifacts/evaluations/`](artifacts/evaluations/) | Dataset manifests, revision pins and recorded measurements |
| [`docs/`](docs/) | [Operations](docs/OPERATIONS.md), [ML architecture](docs/ML_ARCHITECTURE.md) and [dataset provenance](docs/DATASET_DOCUMENTATION.md) |
| [`Dockerfile`](Dockerfile) · [`compose.yaml`](compose.yaml) · [`render.yaml`](render.yaml) | Container image, local services and public deployment configuration |

## Author

**[Karthik Narra](https://github.com/karthik-narra)** · Creator and maintainer of Arclyn V5

[Explore Arclyn](https://arclyn-v5.onrender.com/) · [View the source](https://github.com/karthik-narra/arclyn-v5) · [Back to top](#arclyn-v5)
