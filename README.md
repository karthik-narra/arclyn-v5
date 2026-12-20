# Arclyn V5

Arclyn maps a repository into a searchable graph so you can trace calls, review likely change impact, and inspect quality findings against source. The FastAPI workspace runs on your own machine. No account or paid API is required.

## Public service

The [Render blueprint](render.yaml) runs the same-origin web app and API in public mode. Visitors can analyze the example or a small public GitHub repository without signing in. Public mode excludes local uploads, saved indexes, chat and model inference. See [operating limits](docs/OPERATIONS.md) for deployment and verification.

## Start on this Windows workstation

```powershell
.\Start-Arclyn.bat
```

Keep the terminal open and use the tab it opens. Press Enter in the owning terminal to stop. The launcher checks the local CPU models, starts Qwen Coder 0.5B and BGE when needed, and finds an available loopback port starting at 8002. Existing workers stay running. The same browser profile **and port** are needed for saved access.

## Install on a fresh machine

Use CPython 3.13 and Git. Node 24 and npm are used for frontend checks and production bundling. The local source UI works without a build. In PowerShell at the repository root, create the environment only if missing.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-languages.txt
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8002 --no-access-log --no-proxy-headers
```

Open [the local workspace](http://127.0.0.1:8002/). Standalone Uvicorn supports static analysis, Lightweight retrieval and reports without a model download. On Windows x64, the optional [model setup](scripts/setup-local.ps1) downloads and checks pinned files. Run it once if local policy allows and you want the managed launcher. Model artifacts, private signing material and training datasets stay local.

## Run the demonstration

1. Select **Launch workspace · order-service**. The example has eight Python files. In Repository, check failed and skipped files before interpreting the metrics.
2. In Graph, search for `shipping_fee`, select its node and filter to CALLS. Incoming links point from callers to this definition. Select **Explore impact** for possible upstream effects. Static edges can miss dynamic dispatch.
3. In Quality, expand a finding and open the source. Use **New analysis → Example** with experimental ML enabled to inspect the separate ranking if the signed model is installed.
4. Choose **Save & index** in Overview. Open Assistant and ask “How is delivery cost calculated?” Inspect the numbered excerpt. To use neural search, choose BGE and rebuild the index. Each index has its own chats. Search and chat are separate actions.
5. In Reports, select a section, generate a preview and download JSON, CSV, Markdown, ZIP or a searchable PDF. A complete report can include impact for a selected node and comparison for a selected baseline. Conversation text requires a separate chat export.
6. For your own project, use New analysis for public GitHub HTTPS URLs, files, folders or pasted source. Keep secrets out of input. Save two revisions with the same label and ML setting to compare them. For local projects, confirm the label refers to the same project. An unknown path lacks comparable coverage.

## What the results mean

- Python uses the standard AST. JavaScript, TypeScript, Java, C and C++ use Tree-sitter with limited inferred relationships and selected rules. Preprocessor-dependent C can fail to parse.
- Source cards identify excerpts of the indexed, redacted revision. Generated explanations can misread branches even with valid references. Check the code before acting.
- **Experimental risk is uncalibrated.** The signed XGBoost model flagged 466 negatives and missed 13 positives on a 625-file follow-up. Never use it as a release gate. See the [model card](docs/MODEL_CARD.md) and [evaluation](docs/ML_EVALUATION.md).

## Architecture and repository map

Browser modules in `frontend/` call FastAPI in `backend/app/`. A bounded ingestion pass feeds Python AST and language adapters, the directed graph, quality checks and optional scoring. Saving creates a SQLite snapshot with redacted excerpts and vectors. Report and assistant routes operate on that revision. See [architecture and operation](docs/OPERATIONS.md).

| Location | Purpose |
| --- | --- |
| `frontend/example.json`, `tests/` | Bundled order-service source, controlled fixtures, API and browser tests |
| `scripts/` | Launcher, local model workers, verification and research utilities |
| `models/`, `datasets/` | Local weights and acquired data. Dataset manifests and revision pins remain versioned |
| `docs/`, `artifacts/evaluations/` | [Operations](docs/OPERATIONS.md), model documentation and frozen runtime and test data |
| `.codegraph/`, `dist/ui/` | Private local state and reproducible browser bundle |
| `Dockerfile`, `compose.yaml`, `.env.example` | Container build, loopback deployment configuration and environment reference |

## HTTP API

The [local API explorer](http://127.0.0.1:8002/docs) describes request and response shapes. Start with `POST /workspace` using the example JSON. Use `POST /ai/index` to persist. Keep its key private and send it in `X-Index-Key` for snapshot-bound requests. `GET /health` checks liveness and `GET /ready` checks core readiness. Optional local model checks are available in System Status.

## Phase 5 defect prediction

The ranker uses 13 ordered features and a local signed numeric model. Offline research dependencies are in `requirements-ml.txt`. See [dataset provenance](docs/DATASET_DOCUMENTATION.md), [feature definitions](docs/ML_ARCHITECTURE.md), and [historical validation](docs/PHASE5_VALIDATION.md). No retraining is required to use the prepared workspace.

## Verify and prepare a build

The full Python test suite imports the offline ML libraries. Install those dependencies for verification even if model scoring is disabled. Browser checks also use an installed copy of Chrome.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-ml.txt -r requirements-languages.txt
.\.venv\Scripts\python.exe -B -m pytest tests -q -rs
npm.cmd ci
npm.cmd test
npm.cmd run lint
npm.cmd run typecheck
npm.cmd run build
.\.venv\Scripts\python.exe -B scripts/v42_check.py rc
.\.venv\Scripts\python.exe -B scripts/v42_check.py demo
```

The browser commands use installed Chrome and disposable storage. For restricted demonstrations use **ARCLYN_MODE=demo** as described in [operations](docs/OPERATIONS.md). Keep the full application on trusted loopback. See [development status](DEVELOPMENT_STATUS.md) for measured results and open limits.
