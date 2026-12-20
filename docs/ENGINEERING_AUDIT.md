# CodeGraph AI engineering audit

**2026-12-16 · Phases 1–4 · Windows · API 0.4.0**

The local audit is complete. All six application routes worked against a live
server. The results support starting Phase 5 development after review of the
working tree. Public multi-tenant deployment still needs resource isolation and
platform testing. No Phase 5 work, commit, reset, push or dependency installation
was performed.

## Scope and method

The baseline was HEAD `7d30b4c` plus the existing uncommitted audit, including
`redaction.py` and `test_audit_regressions.py`. Earlier phase commits were
`af78d1b`, `133cdbc` and `3c94ce7`. The audit reviewed the source, pending
diff, dependency declarations, tests and README. It retained the existing
improvements, reproduced defects with local fixtures, made targeted changes,
ran regressions and exercised static ingestion through Uvicorn on
`127.0.0.1:8001`. Downloaded repositories were data only. No downloaded code
or repository tests ran. Temporary servers stopped and checkouts were removed.

| Check | Result |
| --- | --- |
| Initial suite | 57 passed, 1 skipped in 11.87 s |
| Final suite | 73 passed, 0 failed, 1 skipped in 5.08 s |
| Dependency consistency | `python -m pip check` found no broken requirements |
| Live requests | All six routes returned 200 for valid inputs. Invalid syntax and credential-bearing URLs returned 422 |
| Platform | Windows, existing .venv, CPython 3.13.14, Git 2.55.0.windows.5 |
| Installed versions | FastAPI 0.168.1, Pydantic 2.14.4, Uvicorn 0.57.0, NetworkX 3.7, pathspec 0.12.1, HTTPX 0.29.0, pytest 9.2.0 |

The skip was `tests/test_repository.py::test_discovery_rejects_symlinks`.
Windows disallowed creating the real link. Simulated link checks ran for
directory pruning and the root ignore file. No Windows settings changed.
Linux and other Python versions were reviewed for portability only.

## Confirmed defects and corrective changes

| Area | Cause and observed failure | Correction and verification |
| --- | --- | --- |
| Source and API | An escaped lone surrogate in a parsed docstring caused HTTP 500. The BOM could hide the first comment. Call labels included arguments to chained calls. | Sanitize non-encodable text, normalize line endings and BOM for counting, and omit dynamic argument contents from call and base labels. Tests cover these cases and signature scope. |
| Validation | Repository models duplicated validators and accepted different extra fields. Invalid commit strings and malformed ignore ranges could reach ingestion. A shortest path could lack a target. | Share the repository model, reject unknown fields, validate commit syntax and compile patterns before cloning. Require a shortest-path target. Both source routes use the same syntax error code. |
| Response confidentiality | A synthetic token appeared in quality file paths and dictionary keys. Extra-field names appeared in validation locations. Prefixed or quoted assignments and nested bearer strings were missed. | Redact nested values and keys, mask unknown field names, process private keys and bearer tokens before assignments, and omit input paths and exception text from analyzer error logs. Regression tests include a deliberately failing analyzer. |
| Discovery | Test Python skipped byte checks. Root tests.py was classified as source. The ignore file was read before link checks and negation could admit Git metadata. | Apply common binary and UTF-8 checks, classify by directory and basename, keep Git directories pruned, bound ignore input, check links and junctions, and hash the bytes already read. |
| Ingestion and deadlines | Git had a fresh timeout per command. Discovery checked time only after returning. Quality exceptions could turn timeout into a partial 200. | Use one decreasing Git budget, check traversal deadlines and propagate quality timeouts. Tests check the decreasing timeout, total deadline, worker batches and 504 mappings. |
| Repository metadata | From-import classification compared exported names to modules. Repeated definitions shared a symbol ID. | Use absolute or package-relative module bases. Disambiguate subsequent same-name definitions by line. Retain stable IDs for unique definitions. |
| Graph integrity | A neighborhood used a directed method on an undirected view. Exactly filling the edge budget falsely signaled truncation. Same-named modules used the first module as owner. | Traverse neighbors, signal limits when work is omitted, and select module and definition owners by path and line. Preserve unresolved diagnostics if a caller is omitted. Existing graph limit tests caught a dropped diagnostic during development and passed after correction. |
| Resolution | A local import affected sibling functions. Bare method-body names could resolve to class attributes. Package initializers importing children introduced self-dependencies. | Track bindings per file and lexical scope, skip class namespaces for bare method names, and omit the redundant package self-edge. Verify package cycles, same-name modules and scope fixtures. |
| Bug rules | Equality with booleans suppressed identity warnings for 0 and 1. Ellipsis triggered a warning. An unrelated close could suppress a handle finding. Annotation-only uses were missed. | Distinguish boolean and numeric types, recognize singleton Ellipsis, track close operations per scope and line, visit argument annotations and cover mutable comprehensions. |
| Security rules | Safe positional or aliased YAML loaders and unrelated verify flags raised warnings. Credential defaults and attributes were missed. Import aliases leaked across functions. | Resolve recognized loaders, narrow TLS call matching, detect credential-shaped defaults and attributes and isolate function aliases. Check positive and negative samples. |
| Complexity | Match with one explicit case and a default scored 1. Boolean runs counted operand types. Maintainability omitted comprehension filters and match decisions and penalized zero decisions. | Count non-default or guarded cases, one cognitive increment per BoolOp, and corresponding file decisions. The match fixture scores 4 cyclomatic and 3 cognitive. A single pass scores 100 on the simplified index. |
| Duplicates | First-use normalization equated reversed subtraction. File and repository grouping repeated code and repeatedly rebuilt location sets. | Seed normalization by argument position and share grouping and finding creation. Tests distinguish reversed arguments and retain cross-file renamed duplicates. |
| Timing and reporting | Duplicate summary calculation and early timing excluded report assembly. Some error codes differed across repository routes. | Compute complexity summary once, time through report redaction, keep UTC wall timestamps and monotonic durations, and align repository errors across routes. |

### Security checks and boundaries

- Git uses argument arrays, no shell, validated GitHub HTTPS paths and refs,
  disabled redirects, protocol restrictions, disabled prompt, hooks, credential
  helper and submodule recursion, and a filtered Git environment. Tests inspect
  the invocation without making unsafe outbound requests. Invalid hosts,
  credentials, traversal refs and option-like refs are rejected. These are
  defensive checks, not evidence of a successful attack on the prior revision.
- A controlled mutable default, synthetic token and eval call produced exactly
  BUG001, SEC101 and SEC102. The token was absent from both source responses
  and the invalid URL response. Additional fixtures cover all ten security
  rules, quoted assignments, private keys, directory keys, graph parameter
  metadata, validation errors and application error logs. Raw third-party
  access logs and reverse proxies were outside scope. Live access logging was off.
- Resource, ingestion and repository timeout exceptions were injected on all
  three repository routes. They mapped to 413, 502 and 504 without returning
  internal exception text. Analyzer failures report partial coverage. Quality
  AST size preflight can return incomplete coverage with HTTP 200.
- Pydantic 2 is now a direct dependency because the code uses its validators.
  Ranges remain unpinned. Dependency consistency does not establish that
  installed versions are free of vulnerabilities.

## Live verification and performance

Final run started at 10:48:54 UTC. Each repository route made its own shallow
clone of the default branch. All responses for a given repository identified
the same revision.

| Repository | Commit | Python parsed | Source / test | Config / skipped | Total files | Code lines | Functions / methods / classes | Imports / calls |
| --- | --- | ---: | --- | --- | ---: | ---: | --- | --- |
| pallets/markupsafe | `4e111271b1494995708a9e878a10829b5e10c7ba` | 12/12 | 5 / 7 | 4 / 22 | 38 | 697 | 34 / 66 / 16 | 53 / 352 |
| pallets/click | `656c391b60c93f2cb052967f7e9c66a8d678900d` | 91/91 | 32 / 59 | 15 / 63 | 169 | 23,642 | 1,465 / 468 / 174 | 683 / 7,316 |

Both repositories had zero failed Python files and zero quality analyzer
errors. All discovered Python files completed quality analysis. Counts exclude
contents of pruned directories. These are analysis coverage figures, not test
line or branch coverage.

| HTTP route and input | Status | Client elapsed ms | Server analysis ms | Response bytes |
| --- | ---: | ---: | ---: | ---: |
| GET /health | 200 | 110.0 | — | 15 |
| POST /analyze | 200 | 3.1 | — | 578 |
| POST /analyze/quality/source | 200 | 4.1 | — | 2,313 |
| POST /analyze/repository · MarkupSafe | 200 | 3,000.5 | 2,959.394 | 75,726 |
| POST /analyze/graph · MarkupSafe | 200 | 3,136.5 | 3,039.883 | 370,603 |
| POST /analyze/quality · MarkupSafe | 200 | 3,619.5 | 3,612.592 | 53,609 |
| POST /analyze/repository · Click | 200 | 5,406.9 | 4,886.382 | 1,581,532 |
| POST /analyze/graph · Click capped | 200 | 6,160.2 | 5,822.526 | 1,223,759 |
| POST /analyze/quality · Click capped | 200 | 10,249.8 | 10,229.463 | 732,814 |
| POST /analyze/graph · Click expanded | 200 | 8,523.9 | 6,992.760 | 4,781,663 |
| POST /analyze/quality · Click expanded | 200 | 13,226.1 | 13,186.951 | 747,261 |

Client timing used perf_counter through HTTP body receipt. Server values are
the reported repository duration or endpoint metrics duration. The nested
quality analysis timestamps cover ingestion and per-file work. The outer
duration also includes graph and report work. Serialization and transfer add
time. These are single observations with network variability, not throughput
or percentile estimates. The Windows Python process working set began at
76.00 MiB and peaked at 131.89 MiB via GetProcessMemoryInfo. The same process
hosted Uvicorn, the client and checks. Git subprocess memory is excluded.

| Graph | Nodes | Edges | Resolved | Ambiguous | Unresolved | External | Coverage |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| MarkupSafe | 280 | 609 | 43 | 0 | 122 | 248 | Complete, including diagnostics |
| Click capped | 1,000 | 2,034 | 850 | 28 | 7,377 | 0 | Node and diagnostic limits reached |
| Click expanded | 4,686 | 11,323 | 1,033 | 29 | 2,277 | 4,985 | Graph fits, diagnostics capped |

All returned node and edge IDs were unique within their respective collections.
Every edge endpoint, diagnostic source and diagnostic candidate ID belonged to
the returned node set. Reference counts describe processed static evidence.
A full node budget can prevent external node creation, so zero external
references on the capped graph says nothing about actual dependencies.
PageRank and sampled betweenness ran on the two smaller graphs and were
explicitly skipped above 1,000 nodes on expanded Click.

| Quality report | Bug | Duplicates | Graph | Quality | Security | Total returned |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| MarkupSafe | 5 | 0 | 2 | 2 | 0 | 9 |
| Click capped | 96 | 78 | 18 | 227 | 6 | 425 |
| Click expanded | 96 | 78 | 43 | 227 | 6 | 450 |

All findings fit the 500-finding cap. The expanded graph added 25 graph
observations. Truncated graphs suppress potentially unused-symbol analysis.
Findings are candidates requiring review. No real-repository vulnerability
or reachability was established. Earlier Click results are historical and
should not be used as exact acceptance thresholds.

### Reproduction

Run from the project root with the existing environment.

```powershell
.\.venv\Scripts\python.exe -B -m pytest tests -q -rs -p no:cacheprovider
.\.venv\Scripts\python.exe -B -m pip check
.\.venv\Scripts\python.exe -B -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8001 --no-access-log
```

Use the README payloads with the canonical GitHub URLs above. For the measured
runs use 500 files, 20,000,000 bytes total, 2,000,000 per file, four workers,
40 s Git and 100 s repository timeout. For graph and quality use a 45 s graph
budget, 1,000 algorithm nodes, 1,000 diagnostics and either 1,000 nodes /
5,000 edges or 10,000 nodes / 25,000 edges. Use default quality thresholds,
all categories and Info minimum severity. Check commit IDs before comparing
runs. Stop a manually started server with Ctrl+C.

## Remaining risks and readiness

1. Checkout precedes discovery. Limits do not cap Git network bytes, checkout
   disk use, HTTP body buffering, concurrent requests or total process memory.
   Workers finish in-flight work during cleanup. AST construction precedes the
   quality node check. Individual parsers, ignore matchers and NetworkX calls
   can exceed cooperative deadlines. Enforce process, request and disk quotas
   before admitting arbitrary clients. No saturation or maximum-size run was made.
2. Native Windows link creation and Linux behavior still need CI. Git may
   materialize a tracked symlink as a plain file on Windows. Nested ignore files,
   non-UTF-8 Python and platform-specific path edge cases limit coverage.
3. Static resolution cannot fully model source roots, re-exports, rebinding,
   dynamic dispatch or runtime imports. Alias handling and file-close matching
   remain heuristic. Duplicate normalization is structural and has no proof of
   semantic equivalence. Maintainability is a comparative approximation.
4. Redaction is pattern-based. Unrecognized formats and arbitrary text can
   remain in source metadata. Keep logs and responses private. Never submit
   real secrets for testing. This audit did not include a dependency advisory
   scan, adversarial penetration test or production deployment.
5. Ready for the next development phase after review. Retain these tests as
   gates and add native link and Linux coverage before a public release.

## Working tree inventory

- Added or retained untracked audit files: `backend/app/redaction.py`,
  `tests/test_audit_regressions.py`, `docs/ENGINEERING_AUDIT.md`.
- Modified under `backend/app`: `main.py`, `analyzer/parser.py`,
  `api/routes.py`, `api/schemas.py`, `repository.py`, `repository_analysis.py`,
  `graph/{builder,queries,resolver,schemas}.py` and
  `quality/{bug_detection,complexity,duplicates,engine,models,report,security_rules}.py`.
- Other changes: `README.md`, `requirements.txt` and the existing timestamp
  regression adjustment in `tests/test_repository.py`.

Suggested commit message: `fix: harden repository ingestion and correct graph and quality analysis across phases 1-4`.
