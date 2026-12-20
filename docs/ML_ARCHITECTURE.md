# Phase 5 architecture

## Data flow

```text
OFFLINE  acquire → pinned Parquet → dataset → manifest + features
         → preprocessing inside grouped folds → train → frozen test evaluation
         → signed numeric model + ml-results.json → charts

ONLINE   validated GitHub request → verify local model → one repository analysis
         → same per-file extract callback → rank → explain returned files
         → attach module graph context from the same repository analysis
```

All modules are under `backend/app/ml`. Training imports the offline scientific
stack. The API imports only the base application dependencies and standard
library for model scoring. There is no training, upload, remote model or
client-selected artifact path endpoint.

## Feature contract

`python-file-v1` consumes 13 numeric fields in this order. A name mismatch
fails validation. The parser uses type comments and the same normalized input
in both paths. The Phase 4 callback selects quality and duplicates only. It
uses the default thresholds, at most 30,000 AST nodes, 100,000 normalized
UTF-8 bytes and an eight-second cooperative analyzer budget per file. Parser
failures, incomplete metrics and files without code do not receive scores.

| Field | Unit and definition |
| --- | --- |
| code_lines | Physical lines minus blank and comment-only lines, including docstrings |
| functions | Function and async function definitions outside direct class scope, including nested definitions |
| methods | Definitions directly in class scope |
| classes | Class definitions including nested classes |
| parameters | All declared parameters including receivers, positional-only, keyword-only and variadics |
| imports | Import statements, counting a multi-name statement once |
| calls | AST Call nodes |
| cyclomatic_sum | Sum over all Phase 4 functions and methods, each starting at one |
| cyclomatic_max | Largest such value, zero without functions |
| cognitive_sum | Sum of Phase 4 nesting-weighted cognitive complexity |
| nesting_max | Maximum Phase 4 function control nesting, zero without functions |
| maintainability | Phase 4 simplified file maintainability index from 0 to 100 |
| duplicate_bodies | Sum of members minus one per within-file exact or normalized AST duplicate group, default minimum size six |

The [Phase 4 definitions](../README.md) apply unchanged. No path or categorical
feature is encoded. Counts undergo median imputation, log1p compression and
standardization, including the bounded index. Medians, means, scales and range
checks come from training. Missing numeric values use the stored median.
Unexpected keys and negative or nonfinite inputs fail closed. Extreme values
are flagged outside each training range. This is a marginal range check and
cannot detect every distribution shift.

Complete historical repository graphs and pre-change history are unavailable
for these isolated snapshots. Training excludes churn, ownership, dependency
and centrality columns. Inference reports distinct incoming and outgoing
module neighbors, union coupling and directed degree centrality on the internal
DEPENDS_ON projection. Self-loops are excluded. Centrality divides the sum
of both degrees by max(1, module count minus one). Graph truncation, parse
failure or graph timeout suppresses context. Other filtering and static
resolution limitations still apply to available context.

## Trust and model identity

`export.py` converts fitted preprocessing and logistic weights or tree nodes to
numbers. `registry.py` scores them directly, using float32 tree inputs. The
training run checks portable versus native scores on validation and test
within absolute tolerance 0.000002. The API never unpickles a model or invokes
a model-supplied function. The local file `models/defectors-v1.json` has a
hex HMAC-SHA256 first line followed by compact JSON. Signing material is
generated locally in `.model-key`. Both are ignored by Git. Keep the key
private. The OS account and workspace must be trusted. Anyone who controls
both can replace the model. Losing the key requires local retraining.

Only a non-dummy winner above prior average precision and chance ROC-AUC on
validation and test qualifies for experimental persistence. This minimum
screen cannot certify operational reliability. The winner and thresholds
are frozen before any test metric is computed. A failed screen does not
publish a new model. The registry checks the signature, size, feature
contract and eligibility at read time. The identifier combines cohort hash
prefix, model family and a recipe version. Change the version for any new
recipe or feature semantics. Keep the full report with the model.

## API and limits

The [follow-up experiments](PHASE5_VALIDATION.md) use separate offline
numeric states. The signed API registry accepts only the original feature
schema. For v1, `POST /predict/defects` accepts `operating_point` with
`original` (default) or `lower_false_positives`. The latter requires the
specific reference XGBoost version. An unsupported choice returns 422 before
cloning. The response includes the chosen setting and actual threshold.
The option affects class assignment and the associated warning only.
The two GET routes continue to describe the original default and benchmark.

- `GET /ml/model/info` returns model identity, schema, threshold and limitations.
- `GET /ml/model/metrics` returns frozen comparisons, project-level test
  results for the winner, global importance and split profiles.
- `POST /predict/defects` accepts the validated repository fields plus
  max_predictions (1–300, default 100), graph node and edge caps, and graph
  timeout. Defaults are 500 files, 20 MB, two workers and a 10,000-node /
  25,000-edge graph. Scores are sorted descending with path tie-breaking.
  Explanations are computed only for returned rows. Responses include scored,
  unsupported, skipped and truncated counts. Unsupported counts are by reason.

Missing or incompatible models return 503 before ingestion. Unsupported
repositories return 422. Ingestion failures, resource exhaustion and repository
timeouts return 502, 413 and 504 respectively. A graph-only timeout leaves file
scores available. Existing post-checkout limits and cooperative timeout caveats
in the [engineering audit](ENGINEERING_AUDIT.md) apply. This is a local
research deployment. External disk, request, CPU and concurrency quotas remain
necessary before public exposure.
