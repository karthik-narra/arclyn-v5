# Operating Arclyn V5

Use the [start and demonstration guide](../README.md) first. Standalone Uvicorn reads process environment variables. Compose uses the project environment for the selected variables in its manifest. [Example settings](../.env.example) contain no secrets.

## Anonymous GitHub analysis

Use the root Render blueprint in a Free workspace without a payment method. One Docker instance serves the UI and API on port 8000 with managed TLS at the edge. Set `ARCLYN_MODE=public`. On Render the server refuses other modes. Leave auto-deploy off and do not add credentials, disks, model mounts or databases. Validate the selected commit before deploying. Roll back to a verified public build or suspend the service if private routes become reachable.

The default branch archive comes from codeload.github.com over HTTPS, without credentials or redirects. The worker reads regular source files in memory without extracting the archive or executing project code. It filters standard ignored paths and uses the bundled language parsers. Project-specific ignore rules, configuration files and documentation are outside this projection. Python has the full quality checks. The worker exits after each request. The parent removes the temporary directory. Only the example is shared. The browser discards previous results when loading the next project.

| Bound | Maximum |
| --- | --- |
| JSON request | 512 bytes, 5 seconds |
| Archive | 4 MB compressed, 16 MB expanded, 2,000 entries |
| Selected source | 100 files, 150 KB per file, 750 KB total |
| Graph | 1,500 nodes, 4,000 edges |
| Worker | One active, 30 seconds wall time, 15 seconds CPU soft limit and 340 MiB virtual memory on Linux |
| Analysis frequency | 4 per minute per client identifier, 12 per minute total. Forwarded identifiers are best effort. A restart resets counters. |
| Report | 1.2 MB JSON, 6 MB packaged with PDF, CSV, Markdown and ZIP |

Check health and readiness, verify 404 responses for local-only routes, then run `node tests/public.mjs https://your-service.onrender.com` against the actual URL. The two browser sizes each fetch MarkupSafe. Render Free may sleep after 15 minutes without traffic and restrict crawlers during sleep. See [Render's free service limits](https://render.com/docs/free).

## Execution paths

```mermaid
flowchart TB
  UI[Browser workspace] --> API[Local FastAPI]
  API --> In[GitHub checkout or in-memory text]
  In --> AST[Python AST or Tree-sitter]
  AST --> G[Directed graph and quality rules]
  G --> Risk[Optional signed Python ranker]
  G --> Save[Save and index]
  Risk --> Save
  Save --> DB[(SQLite)]
  DB --> Report[Queries, comparison and reports]
  DB --> Search[Lexical, concept or BGE retrieval]
  Search --> Answer[Static source facts or optional local generation]
  Fixture[Bundled example] --> Demo[Separate read-only demo app]
  Demo --> Preview[Graph, impact, findings and downloads]
```

- `backend/app/main.py` selects the application. Local mode serves the native modules or the bundle. `/health` is process liveness. Local `/ready` opens the configured SQLite database, initializes tables and checks the UI. `/ai/capabilities?probe=true` runs a sample analysis and report probe plus optional component checks.
- `workspace.py` uses Git over HTTPS with a bounded checkout time or browser-supplied UTF-8 text. Repository code is parsed as data. The workspace caps analysis at 500 files, 500,000 bytes per file and 5,000,000 bytes of selected content. The JSON body cap is 12,000,000 bytes for workspace and index requests. Other assistant requests have a 32,000 byte cap. Discovery limits do not cap Git pack or checkout disk space. Use trusted repositories locally.
- `graph/`, `quality/` and `polyglot.py` emit source locations, parallel directed edges, diagnostics and findings. Workspace graph limits are 6,000 nodes and 15,000 edges. Inspect skipped and failed paths separately. The directed impact projection defaults to depth 3 with a maximum of 12. Fan counts use distinct neighbors. Simple paths and cycles describe static reachability.
- `assistant/` stores redacted excerpts, vectors and graph snapshots. Retrieval combines lexical and semantic ranking with symbol and relationship evidence. Automatic routing favors source facts. A citation locates a span and cannot establish that generated prose is correct. Model input includes untrusted text. Review the cited file yourself before relying on an interpretation.
- `services.py` builds sections and `brief.py` projects a bounded preview and direct PDF. JSON and ZIP retain structured data. ZIP includes JSON, Markdown and CSV. Direct PDFs have page numbers and escape unsupported glyphs. The quick workspace JSON excludes full source and browser state. Treat reports as sensitive. The report center requires a saved index.

## Models and storage

The prepared Windows host uses verified local GGUF weights and llama.cpp b13494. BGE-small-en-v1.5 F16 supplies 384-dimensional vectors. Qwen2.5-Coder-0.5B-Instruct and 1.5B-Instruct use Q4_K_M. The files total about 1.68 GB. The launcher reuses matching processes or owns its own loopback workers. Leave free RAM for the browser, context and caches. A cold launch can take longer than a warm run. Optional Ollama needs its own trusted local service. The managed launcher never installs weights.

The signed ranker `defectors-xgboost-v1-fdb388bae9` uses threshold 0.26744471959226485. Switching the inspection cutoff changes displayed flags. It does not recalibrate scores. The [model card](MODEL_CARD.md) describes the 23-project Defectors v2 subset and evaluation limitations. Training is separate from inference. Distributing the signing key in a container would defeat local ownership. The supplied image omits the ranker and models.

Keep `.model-key`, weights, the browser profile and `CODEGRAPH_STORAGE` private. The default storage directory is `.codegraph`. SQLite retains up to 20 indexes, 12 additional chats per index and 30 turns per conversation. Use Assistant to delete unneeded indexes. Clearing the workspace leaves saved data intact. Index keys are browser-origin scoped. Losing the browser profile can make an index inaccessible. Back up the stopped database and browser profile together using local access controls. Redaction is best effort. Uploaded text is processed in memory, checkout directories are temporary and downloaded reports persist where the browser saves them.

## Restricted demonstration

Use the following from a separate PowerShell terminal with dependencies installed. This starts a loopback preview.

```powershell
npm.cmd ci
npm.cmd run build
$env:ARCLYN_ASSETS = "built"
$env:ARCLYN_MODE = "demo"
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8010 --no-access-log --no-proxy-headers --limit-concurrency 32
```

Open [the demo](http://127.0.0.1:8010/). Startup computes the bundled example once. Only the example, an asset allowlist, JSON/PDF and health routes are served. Every visitor receives the same public data. No upload, private report, model service, saved index, interactive API docs or chat routes are registered. No session or storage volume is needed. Close this terminal after stopping Uvicorn to discard the overrides.

For a container, build with `docker build -t arclyn:v5-rc .`. The image serves source modules. Run a local read-only preview with no private mounts or models.

```powershell
docker run --rm -e ARCLYN_MODE=demo --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges --cpus 1 --memory 512m --pids-limit 128 -p 127.0.0.1:8010:8000 arclyn:v5-rc
```

The resource settings describe a single-instance smoke configuration. Size for the measured workload before serving additional users. For trusted local development only, `docker compose up --build app` uses loopback port 8002 by default and the persistent snapshots volume. The optional Compose models profile differs from the Windows supervisor.

For an example-only deployment, put the demo behind a same-origin TLS proxy with request rate, body, connection and timeout limits. Restrict outbound network access. Provide a writable temporary filesystem. Check that GET /ready, graph selection and both example downloads work, and that POST /workspace, GET /ai/runtime and GET /openapi.json return 404. Monitor startup, memory, response latency and 5xx counts without body or key logging. Keep a previous image digest. Roll back by switching traffic to the prior verified demo image. Take the service offline if private routes become reachable. No full shared-hosting mode is provided.

## Troubleshooting and verification

| Symptom | Action |
| --- | --- |
| Incomplete or mismatched preview | Open the launcher's current port, reload the client, reopen the saved revision and generate again. Check the ML selection and baseline. Rebuild an incompatible index from its original revision. |
| Model unavailable | Open System Status, check alias, weight installation and free memory. Try Lightweight and deterministic routing. Missing optional models leave static analysis available. |
| Partial results | Inspect Repository for parse failures, skipped reasons and limits. A conditional C initializer can be outside the grammar. Narrow the project or review that file directly. |
| Storage unavailable | Check free space, directory permissions, browser storage and port. Preserve the database before repair. |
| GitHub failure | Verify repository visibility, an HTTPS GitHub URL and exact branch, tag or full commit. Use a trusted local folder if offline. |

Install the [verification dependencies](../README.md#verify-and-prepare-a-build) first. Run each browser check in local mode with a fresh terminal.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -B scripts/v42_check.py suite
& $python -B scripts/v42_check.py accept
& $python -B scripts/v42_check.py recovery
& $python -B scripts/v42_check.py integration
& $python -B scripts/v42_check.py firefox
& $python -B scripts/v42_check.py retrieval bge
& $python -B scripts/v42_check.py rc bge small coder
& $python -B scripts/verify_release.py --pdf artifacts/runs/rc
& $python -B scripts/verify_release.py --github
& $python -B scripts/check_arclyn_batch.py --v5
```

The PDF check requires an optional test-only `pypdf` installation. The suite and GitHub checks access public MarkupSafe. Other browser runs use disposable storage and installed Chrome, Edge or Firefox. The V5 batch test checks model reuse and stops only owned processes. Fresh outputs go under ignored `artifacts/runs/`. Keep the 16 records in `artifacts/evaluations/` available for runtime and regression checks. The browser replay uses `tests/fixtures/cost-baseline.json`. Historical reports and retired packaging scripts are in `Arclyn_Historical_Archive` in the original workstation’s Downloads folder. Its `restore.csv` lists original paths and SHA-256 values. Restore historical tools only in a separate copy.
