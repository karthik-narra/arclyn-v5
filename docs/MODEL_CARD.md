# Model card · Defectors XGBoost v1

The [final study](../artifacts/evaluations/final-ml.json) retained this model for compatibility.
See [model operation](OPERATIONS.md#models-and-storage) and [evaluation methods](ML_EVALUATION.md).

**Research only.** This model produces weak rankings and too many false
positives for operational triage. Avoid blocking changes, filing bugs,
assessing developers or treating a score as evidence of a vulnerability.

| Field | Value |
| --- | --- |
| ID | `defectors-xgboost-v1-fdb388bae9` |
| Trained UTC | 2026-12-16 11:10:33 |
| Data | [Defectors v2](https://doi.org/10.5281/zenodo.7708984), custom Python subset, 23 projects |
| Derived data SHA-256 | `fdb388bae91a32d17b2cc1061a1e00e7371340589097504fae0842e5e08fd6ad` |
| Schema | [python-file-v1](ML_ARCHITECTURE.md), 13 structural features |
| Estimator | XGBoost 3.1.2, CPU histogram trees, depth 4, 80 estimators, learning rate 0.05, initial score 0.5 |
| Class rule | Class 1 when score ≥ 0.26744471959226485, selected by validation F1 |
| Calibration | None. The API returns null for calibrated_probability |
| Distribution | Signed numeric artifact and private signing key kept local, no model downloads |

## What this model estimates

The target is whether the authors associated a changed Python file snapshot
with at least one inducing line in a retrospective history analysis. It has
no validated forecast horizon. Inference on a repository checkout applies
that learned association to eligible Python files, including tests. A checkout
is a broader population than historical changed files. The score can be used
to explore a ranking in a research setting. Both positive and negative
classifications require independent verification.

## Follow-up decision

Keep the signed v1 model experimental. On 625 additional SZZ examples,
its ROC-AUC fell to 0.4935 and its average precision was 0.1457 against
0.1168 prevalence. The validation-selected logistic replacement achieved
0.1122 AP, so it stays offline. See the [paired results](PHASE5_VALIDATION.md).

| Request operating point | Threshold | False positives | Missed positives | Precision | Recall |
| --- | ---: | ---: | ---: | ---: | ---: |
| `original` (default) | 0.26744471959226485 | 466 | 13 | 11.41% | 82.19% |
| `lower_false_positives` | 0.4946379455144737 | 112 | 56 | 13.18% | 23.29% |

The second threshold maximizes recall within a 25% validation false-positive
budget on the expanded cohort. The budget carries no guarantee on other
repositories. Both options return identical uncalibrated scores. The separate
history and graph study predicts a different event and has no serving path.

## Original evidence and limitations

Validation average precision was 0.2766 against 0.2666 for a constant prior.
Test average precision was 0.1781 against 0.1383, ROC-AUC 0.5693, balanced
accuracy 0.5272 and precision 0.1462. The test false-positive rate was 80.8%.
Brier loss exceeded that of the prior baseline. A five-project bootstrap
interval for AP spans 0.0663–0.4120. The experiment passed a minimal ranking
screen. There is no demonstrated reliable cross-project classifier or
calibrated probability. See [evaluation](ML_EVALUATION.md) for full results.

The most important limitations are noisy inferred labels, unknown fix timing,
population shift, uneven project sizes, the file-size cap and possible
near-duplicates. Some projects show below-chance ranking. A new cohort with
independent labels and explicit label availability times would be required
for prospective claims. The 2022 test set must not guide further tuning.

## Explanations

Global importance is the decrease in validation average precision from
shuffling one feature across rows, averaged over eight repetitions. Methods
(+0.00887), classes (+0.00734) and maintainability (+0.00457) had the largest
mean decreases. Several effects were negative or smaller than their
variation. Correlation between size and complexity can make isolated
importance hard to interpret.

Local explanations approximate Shapley values using eight seeded permutations
and their reversals relative to a single vector of training medians. Each
contribution averages the score change when that feature replaces its baseline
value. The reference score plus all signed contributions recovers the model
score. These are baseline-dependent associations in score units. They are
neither causal effects nor calibrated changes in probability. This is a
model-agnostic permutation estimator, without a runtime SHAP dependency.

For the observed Click revision, `src/click/types.py` scored 0.7230 from a
0.5740 reference. Parameter count contributed +0.1414, cognitive complexity
sum +0.1398 and calls −0.0953. Other features account for the remaining
difference. This example establishes inference and additivity only.

## Reproduction and review

See the [setup commands](../README.md#phase-5-defect-prediction),
[dataset provenance](DATASET_DOCUMENTATION.md), [machine-readable results](ml-results.json)
and [live observations](ml-live.json). The report includes dependency versions,
thresholds, splits and configuration. Protect the local signing key and
retrain from pinned inputs if the key or artifact is lost.
