# Operating Arclyn V5

Use the [start and demonstration guide](../README.md) first. Standalone Uvicorn reads process environment variables. Compose uses the project environment for the selected variables in its manifest. [Example settings](../.env.example) contain no secrets.

## Anonymous GitHub analysis

Use the root Render blueprint in a Free workspace without a payment method. One Docker instance serves the UI and API on port 8000 with managed TLS at the edge. Set `ARCLYN_MODE=public`. On Render the server refuses other modes. Leave auto-deploy off and do not add Git credentials, disks, model mounts or databases. Validate the selected commit before deploying. Roll back to a verified public build or suspend the service if private routes become reachable.

The default branch or a bounded branch, tag or commit comes from codeload.github.com over HTTPS, without credentials or redirects. The worker reads regular source files in memory without extracting the archive or executing project code. It filters standard ignored paths and uses the bundled language parsers. Project-specific ignore rules, configuration files and documentation are outside this projection. Python has the full quality checks. The worker exits after each request. The parent removes the temporary directory.

Public mode serves the original V5 shell, frontend modules and styles through an explicit asset list. The server sets a public-mode marker in the root HTML. Private routers remain absent. The default Docker image uses source assets. A locally built bundle can also be checked with `ARCLYN_ASSETS=built` when dist/ui is present. Keep the analysis worker, review cache and AI session service in a single process as configured.

Only public GitHub archives and the example are accepted. Redacted public source is returned for Code Explorer. The tab holds up to six revisions and up to ten chats of forty turns each per revision, with no persistent history. Reloading drops these client references. Clearing the workspace drops them immediately on the client. Theme and welcome dismissal preferences can persist. Short-lived server reports require both an in-memory tab identifier and a separate revision key. The cache excludes the source map, vectors and chats. A restart, eviction or expiry requires reanalysis to generate further reports. Select two refs of the same GitHub repository under New analysis to compare them.

| Bound | Maximum |
| --- | --- |
| Repository request | 512 bytes, 5 seconds |
| Archive | 4 MB compressed, 16 MB expanded, 2,000 entries |
| Selected source | 100 files, 150 KB per file, 750 KB total |
| Graph | 1,500 nodes, 4,000 edges |
| Worker | One active, 30 seconds wall time, 15 seconds CPU soft limit and 340 MiB virtual memory on Linux |
| Analysis frequency | 4 per minute per client identifier, 12 per minute total. Forwarded identifiers are best effort. A restart resets counters. |
| Report | 1.2 MB JSON, 6 MB packaged with PDF, CSV, Markdown and ZIP |
| Temporary reviews | 16 reports for up to ten minutes, one active projection at a time, 120 graph or report requests per minute per process |

Check health and readiness, verify 404 responses for local-only routes, then run `node tests/public.mjs https://your-service.onrender.com` against the actual URL. The two browser sizes each fetch MarkupSafe. Render Free may sleep after 15 minutes without traffic and restrict crawlers during sleep. See [Render's free service limits](https://render.com/docs/free).

## Browser AI in the public Docker image

The image runs `python scripts/browser_runtime.py` to verify and stage the pinned Transformers.js and Wllama runtime archives and licenses. With `ARCLYN_BROWSER_AI=distilbert`, the default model is DistilBERT and the public dropdown also offers Qwen and Static analysis. Public mode disables the Cloudflare connection even if earlier environment settings remain present. Local Qwen and BGE settings are independent.

The opt-in Qwen worker loads [Qwen2.5-Coder-0.5B-Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-Coder-0.5B-Instruct-GGUF) and [BGE-small-en-v1.5 F16](https://huggingface.co/CompendiumLabs/bge-small-en-v1.5-gguf). Both GGUF weights are pinned to the hashes in scripts/local_models.py. Only public model files are cached. BGE ranks a bounded shortlist of at most 24 source definitions per question with normalized 384-dimensional embeddings. Search returns the highest cosine matches and Ask uses up to three of those records for generation. The index lives in the worker. Leaving the page or stopping inference releases it. Only this worker may instantiate the Wllama runtime's blob worker.

Run `python scripts/verify_public_parity.py qwen` with the staged runtimes for a local production check. For a deployed URL use `node tests/public-qwen.mjs <public-url>`. These checks use fresh Chrome and download both models.

Only the Assistant worker receives WebAssembly and model download permissions. The model is [DistilBERT fine-tuned for SQuAD](https://huggingface.co/distilbert/distilbert-base-cased-distilled-squad) using [quantized ONNX weights](https://huggingface.co/Xenova/distilbert-base-cased-distilled-squad/tree/bdbb0a5e9c617c3c7ea9f3cbaf2be3ad871bcd7d). The browser downloads model files from Hugging Face when a visitor asks a question. This reveals normal download metadata to the file host. Questions and graph facts stay in the tab. One worker runs one inference at a time. Switching views or stopping a request terminates it. Use a current browser with WebAssembly SIMD. A blocked download, unsupported device or weak answer leaves static search and reports available.

Run `node tests/browser-qa.mjs <public-url>` to check CPU inference, citations, isolation and mobile layout in fresh Chrome. The browser test downloads the model. No inference service or billing is involved.

## Public cloud AI

The switch is off unless `ARCLYN_PUBLIC_AI=cloudflare-free` and both `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` are configured in the server environment. Use only a card-free Workers Free account and a token restricted to Workers AI. Never add credentials to the repository or build context. The analysis child receives a separate environment excluding provider credentials.

Only the bundled example and anonymous GitHub analyses with a commit ID or selected-content digest can create a context. A secure, HTTP-only cookie and an independent tab capability bind requests to one analysis. The server keeps up to 16 compact contexts in memory for at most ten minutes. New analyses can evict older contexts. The server stores no chat. The endpoint accepts a bounded task, lookup text, revision and explicit consent with same-origin browser metadata. It cannot accept a repository, source, provider or model override.

The provider receives structural facts, fixed labels and vocabulary matches. Original file and symbol labels stay on Arclyn and appear in numbered references. References are checked for valid indices. This check cannot validate the truth of an interpretation. Model output is displayed as text. No tools or commands are executed. See [Cloudflare data handling](https://developers.cloudflare.com/workers-ai/platform/data-usage/) for operational metadata and legal exceptions.

| Bound | Active public process |
| --- | --- |
| Request | 1,024 bytes, 160 characters of lookup text, 4 seconds to receive |
| Concurrency and frequency | One active per client and two total, 3 requests per minute per client and 8 total |
| Generation | 6 attempts per client and 42 total per UTC day, 2,400 ASCII input bytes before chat formatting, 384 output tokens |
| Embeddings | 12 searches per client and 80 total per UTC day, one query and up to 10 short symbol descriptions |
| Provider | 15-second network timeout, 18-second overall deadline, 180 KB response limit. No paid fallback or automatic retry. |

Counters are in memory on the single Render worker. Restarts reset them and shared networks may share a quota. [Workers Free](https://developers.cloudflare.com/workers-ai/platform/pricing/) independently enforces 10,000 neurons per UTC day across the account. A plan upgrade changes billing behavior. Do not upgrade. To disable AI, unset the switch and redeploy. The previous static-only public release is `4a88651`.

Run `python -m pytest tests/test_public_cloud.py tests/test_public_review.py` for simulated provider and isolation checks. Use `python -B scripts/verify_public_parity.py fixture` to test cloud consent, citations and comparison entirely on loopback. See the [comparison report](ARCLYN_V5_PUBLIC_PARITY.md) for the complete test matrix. The separate tests/public-cloud.mjs smoke test makes real model requests when pointed at a configured service and requires approval to share derived facts.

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
