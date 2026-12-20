# Phase 5 evaluation · 16 December 2026

## Follow-up with fresh holdouts

The [complete before-and-after report](PHASE5_VALIDATION.md) includes
the expanded SZZ experiment, a separate 30-repository history and graph
study, calibration, baselines, cross-project variation and reproduction steps.
The [metric audit](szz-audit.json) reproduces the historical XGBoost results.
On 625 new SZZ samples, changing only the threshold reduced false alarms
from 466 to 112 and recall from 82.19% to 23.29%. The validation-selected
replacement achieved 0.1122 AP against 0.1168 prevalence. No replacement
was promoted. All observed holdouts are now closed to tuning.

## Original benchmark

**The selected model has limited ranking value. The operating threshold is
unsuitable for automated defect classification.** On 839 unseen files it
predicted 684 positives. Only 100 matched the historical label.

## Study design

[Dataset and filters](DATASET_DOCUMENTATION.md) ·
[Full results and configuration](ml-results.json) ·
[Model card](MODEL_CARD.md)

| Partition | Years UTC | Projects | Files | Positive | Negative | Positive fraction |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Train | 1990–2019 | 13 | 1,387 | 183 | 1,204 | 13.19% |
| Validation | 2020–2021 | 5 | 604 | 161 | 443 | 26.66% |
| Test | 2022 | 5 | 839 | 116 | 723 | 13.83% |

Seed 173. Each candidate used three GroupKFold folds by repository inside
the training window. Folds separate repositories but do not order years
within the training window. The outer validation and test cohorts are both
later and project-disjoint. Each fit learned imputation and scaling on that
fit's rows only. Learned classifiers received inverse-frequency sample
weights computed within the fit. The dummy used the unweighted training
prior. There was no oversampling.

For each family, select hyperparameters by mean fold average precision (AP),
refit on training only, then maximize validation F1 for the threshold.
Select the family with highest validation AP. Evaluate all frozen candidates
on the test cohort once. No switching models or thresholds based on test
outcomes. The data rebuild repeated the hash check only.

| Model | Search | Selected | Mean CV AP | Validation AP | Threshold |
| --- | --- | --- | ---: | ---: | ---: |
| Dummy | prior | prior | .1319 | .2666 | .13194 |
| Logistic | C 0.1, 1 | 1 | .1703 | .2745 | .37168 |
| Random forest | depth 4, 8 | 4 | .1472 | .2628 | .31237 |
| Gradient boosting | depth 1, 2 | 1 | .1553 | .2665 | .36935 |
| XGBoost | depth 2, 4 | 4 | .1499 | **.2766** | .26744 |

![Average precision across validation and test projects](ml-comparison.svg)

## Held-out scores

| Model | Accuracy | Balanced accuracy | Precision | Recall | F1 | ROC-AUC | AP | PR-AUC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Dummy | .1383 | .5000 | .1383 | 1.0000 | .2429 | .5000 | .1383 | .5691 |
| Logistic | .2074 | .5039 | .1393 | .9138 | .2417 | .5104 | .1393 | .1370 |
| Random forest | .1490 | .4990 | .1380 | .9828 | .2420 | .5905 | .2411 | .2320 |
| Gradient boosting | .1395 | .5007 | .1384 | 1.0000 | .2432 | .5760 | .1845 | .1712 |
| XGBoost | .2849 | .5272 | .1462 | .8621 | .2500 | .5693 | .1781 | .1724 |

AP sums precision weighted by recall increments. PR-AUC here uses trapezoids.
The latter interpolates to a precision of 1 at zero recall and is especially
misleading for a constant predictor. Compare the AP column for rankings.
The prior classifier's validation F1 optimum predicts all positive. An
always-negative majority classifier would score 86.17% accuracy and zero
recall. This explains why accuracy alone can reward a useless classifier.

| Model | TN | FP | FN | TP | FP rate | FN rate | Brier | Log loss |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Dummy | 0 | 723 | 0 | 116 | 1.0000 | .0000 | .1192 | .4020 |
| Logistic | 68 | 655 | 10 | 106 | .9059 | .0862 | .2507 | .6965 |
| Random forest | 11 | 712 | 2 | 114 | .9848 | .0172 | .2058 | .6031 |
| Gradient boosting | 1 | 722 | 0 | 116 | .9986 | .0000 | .2385 | .6703 |
| XGBoost | 139 | 584 | 16 | 100 | .8077 | .1379 | .1955 | .5786 |

All learned candidates had worse squared probability error and log loss
than the prior. Class balancing and prevalence drift make probabilistic
interpretation particularly risky. No calibration model was fitted.
Random forest had higher test AP but below-prior validation AP. Choosing
it after inspecting the test set would spend the independent holdout.

## Project transfer

![XGBoost per-project average precision compared with the project prior](ml-projects.svg)

| Test repository | Files | Positives | XGBoost AP | ROC-AUC |
| --- | ---: | ---: | ---: | ---: |
| airflow | 300 | 14 | .0422 | .4247 |
| lightning | 300 | 55 | .1871 | .5022 |
| openpilot | 66 | 2 | .0460 | .5156 |
| poetry | 64 | 14 | .1945 | .4307 |
| transformers | 109 | 31 | .5778 | .6981 |

The project bootstrap resampled five whole repositories with replacement
400 times. The 2.5th and 97.5th AP percentiles were .0663 and .4120. Five
groups provide little precision, and the interval excludes fitting and label
uncertainty. Stronger results on transformers did not recur across the other
four projects. No statistical superiority or production readiness is claimed.

## Timing and verification

The existing Windows virtual environment used Python 3.13.14, NumPy 2.2.6,
SciPy 1.15.3, scikit-learn 1.7.2, XGBoost 3.1.2, PyArrow 22.0.0 and NetworkX
3.7. No GPU was required. Feature extraction took 101.2 seconds, then 112.3
seconds on a separate reproducibility run. The manifest and row digest
matched exactly. Model comparison, export parity checks, importance and
bootstrap took **4.016 seconds** excluding imports, input loading and writing
the final report. Training caps the candidate grid, one worker and an elapsed
budget checked between families. File preparation checks a 900-second
cooperative deadline. These are local measurements.

Initial tests passed 73 with one Windows symlink skip. The final complete
run passed **85 tests, 0 failures, 1 skip in 8.67 seconds**. The same OS
restriction applied. Dependency consistency passed. Fixtures in test_ml.py
exercise contracts and edge cases only. They never feed benchmark results.

Live Uvicorn checks ran on loopback port 8001 with access logging off.
The [record](ml-live.json) contains response sizes, revisions and example
explanations. Client measurements include the HTTP round trip. The temporary
server stopped after verification.

| Request | HTTP | Elapsed ms |
| --- | ---: | ---: |
| GET /health | 200 | 41.4 |
| POST /analyze | 200 | 2.6 |
| POST /analyze/quality/source | 200 | 4.9 |
| POST /analyze/repository · MarkupSafe | 200 | 2,869.6 |
| POST /analyze/graph · MarkupSafe | 200 | 2,951.2 |
| POST /analyze/quality · MarkupSafe | 200 | 2,708.6 |
| GET /ml/model/info | 200 | 34.7 |
| GET /ml/model/metrics | 200 | 5.3 |
| POST /predict/defects · invalid URL | 422 | 2.2 |
| POST /predict/defects · MarkupSafe | 200 | 3,926.2 |
| POST /predict/defects · Click | 200 | 9,476.8 |
| POST /predict/defects · MarkupSafe, three-node graph | 200 | 3,114.5 |

MarkupSafe at `4e111271b1494995708a9e878a10829b5e10c7ba` scored 11/12
Python files. One lacked code and ten scored above threshold. Click at
`656c391b60c93f2cb052967f7e9c66a8d678900d` scored 84/91. Five lacked code
and two exceeded the feature size cap. Sixty-two exceeded the threshold.
These are predictions only. Every returned explanation summed to the score
with its reference within 1e-7. Truncation removed graph context and left the
top MarkupSafe score unchanged. Controlled API tests separately verified 503
for missing and tampered models, 422 for unsupported repositories and
preservation of scores on graph timeout.
