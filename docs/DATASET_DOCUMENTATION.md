# Dataset record

## Follow-up cohorts

The [Phase 5 validation report](PHASE5_VALIDATION.md) separates two endpoints.
The original dataset record follows below. Its limits and caps apply to v1.

### Expanded Defectors sample

Two previously unused [Defectors v2](https://zenodo.org/records/7708984)
members each supplied 10,000 raw rows. The offline reader verifies the same
ZIP header, size, CRC, Parquet markers and [pinned hashes](../backend/app/ml/additional.py)
as in the reference workflow. `random/test` was 47,553,963 bytes and
`time/val` was 47,071,829 bytes after ZIP decompression. These are publisher
filenames. The custom evaluation uses the original project and calendar rules.

Retain the original 1,991 development files. Add 2,069 eligible development
files from random/test without a new per-project cap. Build a separate
holdout from both new members. Exclude prior paths within projects, prior
commits and matching ASTs, keeping the earliest eligible new path snapshot.
The original 839 observed test files stay outside both new cohorts.
The 625 new test files represent the same five 2022 projects as the original
test. Independence is limited to different file identities, revisions and
ASTs. Training and validation share no project with either test.
See [exclusions and checksums](szz-evaluation.json) and [profiles](szz-selection.json).

The [line audit](szz-audit.json) matched all 5,524 unique selected identities
across the four members using project, path and commit. It counted 209
additional matching occurrences and no conflicting binary labels. Of 26,129
flagged line entries in 892 positives, 4,451 were blank or began with a
comment after stripping whitespace. All 892 had another flagged line.
This simple lexical check cannot establish blame accuracy or distinguish
docstrings. A whole-file feature can mostly describe code untouched by the
inducing change. A file with many changed lines also has more chances to be
flagged. No manual defect adjudication was available.

### Separate corrective-edit study

We sampled 30 public Python repositories by convenience with disjoint
2022, 2023 and 2024 cohorts. [Revision pins](../datasets/snapshot-pins.json)
identify each first-parent snapshot immediately before July 1 UTC and the
surrounding January boundaries. The study uses eligible Python paths present
in that tree. January through June provides Git numstat history. A positive
requires a July through December first-parent change removing at least one
line at that path with a subject matching fix, fixes, fixed, fixing, bug,
bugfix, regression or hotfix as a whole word, ignoring case. No renames
are followed. A prior corrective edit uses the same rule in the past window.
The prior count approximates maintenance history. Confirmed past defects
were unavailable. No history is encoded as zero counts and 184 days since edit.

The label can include test changes, refactors, reversions and documentation.
It misses pure additions, unrecognized subjects and fixes beyond the window.
Merge messages, non-ASCII Git path quoting, version-control conventions,
shallow history and incorrect timestamps can distort the signal. Graph edges
cover resolvable dependencies among extracted files. Cross-project duplicate
ASTs are removed in partition order. Graph and history features in this study
require dated snapshots and remain offline. No data from this study was
pooled with SZZ labels. Only aggregate results and revision identifiers are
included here. Upstream source stays subject to individual project licenses.

### Larger alternatives

The [git-jit-defects dataset card](https://huggingface.co/datasets/amazeng-co/git-jit-defects/blob/main/README.md)
reports 360,463 commit examples across 48 mixed-language projects. Assigning
a commit label to every touched file would change the unit and add noise.
[DjangoDefects](https://zenodo.org/records/23418234) covers a single project
already represented in training. [PyTraceBugs](https://github.com/acheshkov/pytracebugs)
uses snippet pairs and serialized data. These sources were investigated
without incorporating their records into the file-level benchmark.

## Original source and attribution

Parvez Mahbub, Ohiduzzaman Shuvo and Mohammad Masudur Rahman,
[Defectors v2](https://doi.org/10.5281/zenodo.7708984), Zenodo, 2023.
The [record and inventory](https://zenodo.org/records/7708984) identify
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The
[MSR paper](https://arxiv.org/pdf/2303.04738) describes collection,
filtering and sampling. This project derives binary targets and structural
metrics and changes the splits. Original project licenses may also apply to
individual code snapshots. Source and derived row data stay out of Git.

The record description mentions 25 projects. The paper lists 24. The random
validation member inspected here contains 24 distinct project names. The
final experiment includes 23. Counts below are measured from the two members
only. This is a custom subset experiment, not a reproduction of the authors'
published benchmark protocol.

## Why this dataset

The authors linked Python bug-fix work to repository history using issue and
pull-request evidence, then applied filtered SZZ to infer earlier inducing
changes. They also sampled presumed non-inducing commits. A line-prediction
record contains the file **after** a change. A nonempty list of affected lines
becomes class 1, an empty list class 0. No CodeGraph finding supplies labels.
A negative means no label was recorded. It cannot establish correctness.
Blame attribution, mixed commits, inconsistent issue practices, sampling,
missed fixes and observation-window censoring all introduce error. The data
does not supply the time each label became knowable. The chronology therefore
tests snapshot transfer, without proving a prospective backtest with fully
mature labels.

Other accessible benchmarks considered on 2026-12-16 include the following.

- [DjangoDefects](https://zenodo.org/records/23418234) offers SZZ labels at
  multiple levels across Django releases. The record specifies CC BY 4.0 for
  labels and BSD-3-Clause for Django code. It is useful for temporal studies,
  but a single Python project cannot test independent repository transfer.
- [PyTraceBugs](https://github.com/acheshkov/pytracebugs) documents Python
  function and method snippets, issue-linked fixes, tracebacks and sampled
  stable code. The repository lists MIT and mentions source-specific licenses.
  Snippets lack complete file context. Its pickle tables were never loaded.
- Defectors' own JIT variant supplies diffs. A diff cannot support the same
  whole-file feature contract. Neither that variant nor other benchmark
  archives were needed for training.

## Acquisition and integrity

Run `python -m backend.app.ml.acquire`, then `python -m backend.app.ml.dataset`.
The [manifest](../datasets/manifest.json) records both SHA-256 digests, the
derived hash, counts, projects, dates, nulls and feature names. The reader
targets [defectors.zip](https://zenodo.org/records/7708984/files/defectors.zip)
at a fixed size of 2,223,303,371 bytes. It requests the final 4,096 bytes and
two exact ranges. Redirects, unexpected range responses, unrecognized
compression, encryption, oversized output, mismatched local names and bad
CRC or SHA-256 fail closed. Archive names are never used as extraction paths.
SHA-256 pins were computed on the first verified HTTPS retrieval, independently
of the publisher's archive MD5. The full ZIP was not downloaded or hashed.

| Member under line_bug_prediction_splits | Bytes after ZIP decompression | Rows |
| --- | ---: | ---: |
| random/val.parquet.gzip | 49,031,919 | 10,000 |
| time/test.parquet.gzip | 48,587,540 | 10,000 |

PyArrow reads fixed columns in batches of 64. The binary content is decoded
as UTF-8 with optional BOM and universal newlines. The UTC datetime, repository,
commit and path support filtering, grouping and provenance only. The line
list is checked for positive, in-range integers. Methods changed, source,
timestamps, hashes, paths, line labels and project identifiers never enter X.

## Cohort and leakage controls

1. Use random/val for development only. Assign core, ray, localstack, black
   and jax to validation for 2020–2021. Reserve lightning, airflow,
   transformers, openpilot and poetry exclusively for 2022 time/test.
   Other projects contribute training snapshots through 2019.
2. Keep the earliest eligible snapshot per repository and path. Process
   training before validation before test. Within each partition order files
   by SHA-256 of seed 173, project and path. Cap at 300 accepted files per
   project to bound local computation and limit dominance.
3. Remove repeated file ASTs with SHA-256 over an attribute-free AST dump.
   Assert disjoint projects and commits across partitions, unique path pairs
   and tree hashes, both classes and strict chronology. This detects identical
   trees across formatting changes. Renamed or partially copied fragments,
   fork relationships and other near-duplicates may remain.
4. Persist feature-only rows plus metadata locally. Recheck the derived
   digest, feature allowlist and split profiles before training. Raw input
   nulls consisted of 262 missing content values. All 13 retained predictor
   columns had zero missing values.

| Exclusion in processing order | Rows |
| --- | ---: |
| Missing required value | 262 |
| Outside member, repository or date design | 11,070 |
| Empty, over 100,000 bytes or binary | 292 |
| Encoding | 3 |
| Repeated repository path | 3,653 |
| Project cap | 1,524 |
| Parse failure | 360 |
| Duplicate AST | 4 |
| No code | 2 |
| **Retained** | **2,830** |

Rows beyond a project's cap were not parsed. The accounting buckets are
exclusive. This sample underrepresents large files, legacy syntax and
unparsable revisions. No private data or user repository was used.
