# Arclyn V5 public interface review

**21 December 2026 · Local review candidate · No deployment**

The public service now opens the original V5 homepage and workspace. The same shell, icons, fonts, layouts, graph, motion and report components run in both modes. Public capabilities differ where the local workspace depends on private files, long-lived storage, model controls or diagnostic APIs. The screenshots measure those differences. The two configurations are not pixel-identical.

[Open the offline gallery](../artifacts/runs/Arclyn-V5-Review/index.html) · [Desktop recording](../artifacts/runs/Arclyn-V5-Review/motion-1440.webm) · [Mobile recording](../artifacts/runs/Arclyn-V5-Review/motion-390.webm)

The gallery and ZIP stay in ignored local artifacts. Open index.html after extracting the ZIP. The gallery contains 138 matched pairs, two earlier public captures, two Settings captures, two consent examples and one real GitHub comparison. The consent views show an offline test configuration before submission. No external AI request was made.

## What changed

The earlier public application served public.html and public.js through a small asset list. That document lacked the V5 navigation, theme loader, Assistant styles, workspace routing and original home animations. The hosted layout difference was reproducible from the preserved source snapshot.

Public mode now serves frontend/index.html with a mode marker and an explicit asset allowlist. The original app.js initializes the UI. There is no server hydration layer or external font or animation library. The original stylesheets, system font stack, SVG paths, logo, graph renderer, motion.js, visual.js and chart code were left intact. Public mode supports the source modules used in the existing Docker configuration and the esbuild bundle. Private FastAPI routers remain unavailable even if a browser changes its mode marker.

The first screenshot run showed a shorter public introduction shifting the centered homepage. Revised wording restored the line count. A follow-up consent capture showed that an existing phone rule hid small text inside the composer. The cloud notice now uses visible text associated with the checkbox. A dedicated check measures the notice and control positions at 320 and 390 pixels.

## Feature comparison

The last two columns give the percentage of all viewport pixels that differed in the Midnight captures. Every RGB difference counts, including changing durations, timestamps and status labels. The percentages measure screenshots, not functional coverage.

| View | Local V5 and public behavior | Desktop | Mobile |
| --- | --- | ---: | ---: |
| Home | Same hero, grid, line tracing, counters and scroll reveal. Public copy identifies local-only capabilities. | 0.629% | 2.577% |
| Product | Original features, reveal and interactive previews. Public operating limits replace the private API link. | 0.244% | 0.972% |
| Overview | Same dashboard, cards, graph, charts and file summaries. Public reports are created automatically. The reference used Save & index. | 0.220% | 0.444% |
| Repository | Same coverage and errors. Public analysis uses a bounded archive and supports safe branches, tags or commits. | 0.004% | 0.033% |
| Graph | Same nodes, inspector, relationship filtering, search, zoom, drag, replay, fullscreen and SVG/PNG export. | 0.004% | 0.033% |
| Graph Insights | Same degree calculations, components, cycles, paths and trace controls. | 0.004% | 0.033% |
| Code Explorer | Same file list, symbol navigation and line highlighting. Public source is redacted by the worker and kept in the tab. | 0.004% | 0.033% |
| Dependencies | Same connectivity, dependencies and unresolved references. | 0.004% | 0.033% |
| Quality | Same findings, severity, remediation and evidence navigation. Coverage depends on the parser and input. | 0.004% | 0.033% |
| Experimental Risk | Original page and deterministic findings. Signed experimental model scoring is local only. Public mode explains the restriction. | 0.242% | 0.953% |
| Impact | Same graph engine, bounded depth from 1 to 12, reverse impact, affected files and related tests. | 0.004% | 0.033% |
| Repository Compare | Local saved revisions or two temporary revisions of the same public project. Same file, symbol, relationship and quality deltas. | 0.424% | 1.696% |
| Reports | Same section selector, baseline, target, preview, print, JSON, PDF, CSV, Markdown and ZIP. The public expiry notice differs. | 0.849% | 1.840% |
| Generated preview | Same brief, detail sections, test links and print layout. The report carries public origin and temporary snapshot metadata. | 0.378% | 0.412% |
| Assistant | Same thread, suggestions, composer, conversations, evidence and citation navigation. Local model and indexing controls become static search, cloud tasks and temporary review controls. | 5.154% | 2.070% |
| AI Intelligence | Same dashboard. Public timing and evidence reflect the current tab. Historical scores refer to the local evaluation. | 2.190% | 6.459% |
| System Status | Same dialog and refresh pattern. Public readiness and revision checks replace private runtime, disk and model diagnostics. This has the largest visual difference. | 13.035% | 40.035% |
| Theme picker | Midnight, Daylight, Emerald and Sand share the original palette, transition and saved preference. | 0.004% | 0.033% |
| Search | Same keyboard palette, file, symbol, finding and action navigation. | 0.004% | 0.000% |
| More and Settings | Same menu with an extra Settings shortcut to the theme and Assistant controls. The reference has distributed settings. | 1.309% | 5.370% |
| New analysis | Same modal and tabs. Public accepts GitHub and Example. File, Folder and Source explain local use. Experimental ML is disabled. | 0.506% | 18.642% |

## Browser and motion evidence

Chrome 159.0.8154.60 ran on Windows with disposable storage. Separate loopback ports served the original local source, original simplified public page, restored public source and a newly built public bundle. The reference was the preserved cloud-7479e12d review copy from the cached 5275ebd tree. The earlier public images are a local reconstruction of that version. No live website was inspected or changed.

- Compared 15 routes and System Status in all four themes at 1440 × 900 and 390 × 844. Captured the generated preview and four additional menu or dialog pairs at both sizes in Midnight. Reduced motion stabilized screenshot captures. No screenshot masks were used.
- Checked 4,320 viewport states across both applications, 15 routes, four themes and 36 widths from 320 to 1920 px, including both sides of the CSS breakpoints. Selected font metrics, foreground and background styles and header icon counts matched. Neither page had horizontal document overflow. Internal scroll areas remain intentional.
- With normal motion enabled, recorded entry, numeric rolls, hover, scroll reveal, graph formation, replay, switching to Daylight and quality navigation. The two desktop runs each registered 127 Web Animations calls. The mobile runs each registered 103. Recorded timing signatures matched for each pair. The actual CSS and JavaScript use 220 ms page entry, 440 ms hero entry, 850 ms underline trace, 840 ms counters with stagger, a 3 s home graph and 1.3 s workspace graph. The desktop scroll cue is intentionally hidden on phones.
- Recordings use sampled Chrome frames from separate runs with independent times. The gallery pairs the recordings at their measured elapsed times. CPU load, browser scheduling and network response times can shift individual frames. No claim of frame-by-frame identity or exhaustive coverage of every device or input combination is made.

## Functional evidence and limits

| Check | Result |
| --- | --- |
| Python | 255 passed. One Windows symlink test skipped because symlinks were unavailable. |
| Frontend | 26 Node tests passed. ESLint, TypeScript, evidence contract freshness and clean temporary esbuild build passed. |
| Public application | Source and built Chrome smoke checks passed at both sizes. Graph navigation, SVG and PNG, source citations, temporary chat, all five report downloads, themes and local-only input boundaries exercised. |
| Public GitHub worker | Real MarkupSafe default archive at 4e11127 produced 12 successful files, one failed parse, 280 nodes, 609 relationships and nine findings. Both browser sizes completed graph, impact and export checks. The failed parse is a coverage limitation. |
| Revision comparison | Public tags 3.0.1 and 3.0.2 parsed 12 files each. The exported comparison identified two modified files and no added, removed or unknown files. |
| Local acceptance | Original V5 browser checks passed including keyboard selection, drag, source navigation, recovery from failed requests, malformed PDF rejection and large graphs. Local BGE, both Qwen sizes, ML off/on, print and seven-page PDF checks passed. A generated answer misstated a shipping condition even with a valid citation. Review generated claims against the source. |
| Cloud integration | Provider transport tests and offline browser fixtures verified consent reset, routing, semantic results, transcript isolation and citations. Live Cloudflare credentials, availability, latency, quota and response quality were not checked. |
| Security and operation | Private routes returned 404. Tests covered isolated tab keys, expiry, eviction, malformed inputs, URL restrictions, output redaction, separate cloud consent and safe failure responses. These checks do not establish comprehensive security or load capacity. |

### Public resource boundaries

The public worker accepts up to 100 source files, 150 KB per file, 750 KB selected source, 4 MB compressed, 16 MB expanded and 2,000 entries. The graph is limited to 1,500 nodes and 4,000 edges. Filtering, source redaction and language limitations affect coverage. Public refs use a restricted character set and a maximum of 100 characters. There is one active analysis and a 30-second worker deadline. See the operating guide in docs/OPERATIONS.md for quotas.

The browser keeps at most six recent revisions in memory, with up to ten chats and forty turns per chat per revision. The server retains up to sixteen redacted reports and a separate bounded AI context pool for up to ten minutes. Restarts, expiry and eviction can end access sooner. Reloading loses the tab history. Desktop persistence, private inputs, unrestricted chat, Ollama, local embeddings and model loading stay on the local machine. These are intentional security and resource boundaries. No paid fallback was added.

For public cloud review, select Cloudflare Workers AI in Assistant, select a task and confirm the individual request. Search uses the BGE shortlist. Explanations use numbered evidence. The service sends counts, links, rule labels and vocabulary matches to the provider. The server processes lookup text. Names, paths, source and raw questions stay out of the model prompt. Never enter private data. When cloud review is off, static lookup, analysis, reports and comparison remain available.

## Reproduce locally

Run the project virtual environment's Python with `-B scripts/verify_public_parity.py` and one suite name. The suites `compare`, `responsive`, `motion`, `smoke` and `fixture` run on loopback. The suites `github` and `revisions` additionally read public GitHub archives. The runner uses temporary builds and fresh local data. Historical captures require the preserved baseline directory. The standalone release check uses `-B scripts/v42_check.py rc bge small coder` with installed local models and a fresh output directory.

**Review status** · No commit, staging, push, publication or deployment. No billing changes. Hosted TLS, proxy behavior, cold starts, production memory usage and live provider inference remain unverified. The gallery is ready for personal review.
