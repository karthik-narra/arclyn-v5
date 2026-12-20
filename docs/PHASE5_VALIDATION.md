# Phase 5 validation and model decision

16 December 2026 · [Dataset](DATASET_DOCUMENTATION.md) · [Model card](MODEL_CARD.md) · [Original benchmark](ML_EVALUATION.md)

**Keep the signed XGBoost v1 experimental.** On 625 fresh SZZ files, the selected logistic model achieved average precision (AP) of 0.1122 against prevalence of 0.1168. It found 11 of 73 positives and produced 128 false alarms. Its higher accuracy than v1 mainly reflects fewer positive predictions. A classifier that always predicts negative gets 88.32% accuracy here.

**The operating point is a costly tradeoff.** At the original cutoff v1 flagged 526 files, including 60 positives. At the validation-derived cutoff it flagged 129, including 17 positives. This removes 354 false positives at the cost of 43 additional misses. Precision rose only from 11.41% to 13.18%, and F1 fell from 0.2003 to 0.1683. There is no established operating point with both useful recall and acceptable review effort. The API keeps its original default. The optional `lower_false_positives` setting is for research.

**Future corrective edits are a different target.** A separate model ranked them above prevalence on eight entirely new repositories. Its validation false-positive budget failed to transfer. This result cannot justify a defect probability or promotion of a new model.

## Reference audit

The [frozen report](ml-results.json) covers 1,387 training, 604 validation and 839 historical test files. Its SHA-256 is `53c8f4b7fc63382fb35c50cbc3eabd9edc956a64cac35263ee6de71a294bbdfe`. We retained the original manifest and signed model. The [independent recalculation](szz-audit.json) matched every historical XGBoost validation and test metric within 1e-10. No threshold or fitting decision used the historical test scores. Compare models within each cohort below, since prevalence and repository mix differ across cohorts.

| Model | Cutoff | Accuracy | Precision | Recall | F1 | Balanced accuracy | FPR | FNR | TN / FP / FN / TP |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Always negative | 0.5000 | 0.8617 | 0.0000 | 0.0000 | 0.0000 | 0.5000 | 0.0000 | 1.0000 | 723 / 0 / 116 / 0 |
| Training prior | 0.5000 | 0.8617 | 0.0000 | 0.0000 | 0.0000 | 0.5000 | 0.0000 | 1.0000 | 723 / 0 / 116 / 0 |
| XGBoost v1 | 0.2674 | 0.2849 | 0.1462 | 0.8621 | 0.2500 | 0.5272 | 0.8077 | 0.1379 | 139 / 584 / 16 / 100 |

| Model | ROC-AUC | AP | PR-AUC | Mean score | Brier | ECE10 | Log loss |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Always negative | 0.5000 | 0.1383 | 0.5691 | 0.0000 | 0.1383 | 0.1383 | 3.8203 |
| Training prior | 0.5000 | 0.1383 | 0.5691 | 0.1319 | 0.1192 | 0.0063 | 0.4020 |
| XGBoost v1 | 0.5693 | 0.1781 | 0.1724 | 0.3991 | 0.1955 | 0.2609 | 0.5786 |

The old procedure balanced class weights on a 13.19% positive training set. Its scores were uncalibrated. On validation, 26.66% of files were positive while mean and median scores were 0.4114 and 0.4112. ROC-AUC was 0.5162. With this weak separation, maximizing F1 favored a cutoff of 0.26744, well below the median. F1 ignores true negatives. Predicting everything positive would already give validation F1 of 0.4209.

| Original validation policy | TN | FP | FN | TP | FPR | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Maximize F1 | 69 | 374 | 10 | 151 | 84.42% | 93.79% | 0.4402 |
| Fixed 0.5 diagnostic | 340 | 103 | 123 | 38 | 23.25% | 23.60% | 0.2517 |

Class weighting, low discrimination and the objective together help explain the high alert rate. The lower prevalence on the historical test set further depressed precision. Changing the cutoff preserves rank and calibration. The original dummy optimized F1 on a constant score and predicted everyone positive. The comparisons here explicitly include the always-negative rule and a probability equal to training prevalence, each at 0.5. All-positive uses that same prior at its own value.

## Measurement and experimental design

- Score >= cutoff predicts positive. The confusion matrix is ordered TN, FP, FN, TP. Precision defaults to zero with no positive predictions. Balanced accuracy averages sensitivity and specificity. Rates use their own class denominators.
- AP sums recall increments times precision at each grouped score, including ties. PR-AUC here joins adjacent points with straight lines, including the conventional point at recall zero and precision one. For a constant score AP equals test prevalence p, whereas trapezoidal area is (1 + p) / 2. This explains the apparently high PR-AUC of the dummy. AP is the primary ranking metric.
- The evaluator independently reconstructs the confusion table, rates, cumulative ROC and PR areas, Brier loss and log loss. Log loss clips scores at 1e-12 and 1 minus 1e-12. ECE10 is the frequency-weighted absolute gap between mean score and event rate in ten equal-width bins. These are diagnostics on raw scores. Small ECE can coexist with poor ranking.
- Use seed 173 and three training-only GroupKFold splits by repository. The outer windows are strictly chronological and repository-disjoint. Inner folds assess repository transfer within training and are not forward chaining. Historical SZZ discovery dates are unknown. The [dataset record](DATASET_DOCUMENTATION.md) details overlap controls, filtering and label limitations.
- Each family compares unweighted fitting, inverse-frequency sample weights, random minority duplication to parity, and unweighted selection of the eight highest univariate F statistics. The selector ignores constant columns and uses zero for missing values when ranking. Resampling, selection, median imputation, log1p and standardization use only each fit's training rows.
- Logistic regression compares L2 regularization with C of 0.1 and 1. Random Forest uses depth 4 or 8, Extra Trees 5 or 10, Gradient Boosting 1 or 2, and XGBoost 2 or 4. Ensembles use 80 trees. Boosting uses learning rate 0.05. This is a bounded 40-configuration search per endpoint.
- Select by mean fold AP within family and refit on training. Fit a sigmoid to out-of-fold positive scores, accepting a positive slope only if validation Brier improves. No sigmoid passed. Pick the family by pooled validation AP. Cross-check numeric exports against native probabilities to 2e-6 on validation. Validation serves multiple decisions, so it is optimistic.
- Maximize recall subject to a 25% validation FPR ceiling, breaking recall ties toward lower FPR. This is a research budget chosen for comparison, without business cost estimates. Show 10% and 40% sensitivity on validation only. Apply the 25% rule separately to v1 for each endpoint. Freeze all models and policies before each final evaluation.
- Fixed logistic ablations use C of 0.1, no weighting and the same threshold procedure. They are excluded from family selection. No model changes or cutoff adjustments follow from either test ranking. Each test is now observed and closed to tuning.

## Experiment 1. Additional SZZ-labelled files

The 22 static features include the original 13 plus calls per line, parameters per definition, decisions per line, methods per class, cognitive complexity per definition, test path, package initializer, directory depth and absence of definitions or classes. No project ID, commit, label list or future history enters the feature vector. SZZ members supply isolated file contents, so comparable repository graphs and pre-change history were unavailable.

Ansible and Sentry account for 1,792 of 3,007 training rows. Core and Ray account for 979 of 1,053 validation rows. Validation prevalence more than doubles the training rate. The new test shares project identities with the historical test but excludes its paths, commits and ASTs. It measures additional sample transfer to held-out projects. It cannot demonstrate independence from the original project's development practices.

### Development and selection

| Partition | Repositories | Files | Positive | Prevalence | First date | Last date |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Training | 13 | 3007 | 391 | 0.1300 | 1990-10-31 | 2019-12-28 |
| Validation | 5 | 1053 | 312 | 0.2963 | 2020-01-02 | 2021-12-31 |
| Test | 5 | 625 | 73 | 0.1168 | 2022-01-03 | 2022-10-27 |

Best mean training-fold AP for each strategy across the two hyperparameters, followed by the chosen fit and its validation results. The last two columns are validation Brier losses.

| Family | Plain | Weighted | Oversampled | Top 8 | Chosen fit | Validation AP | Raw | Sigmoid |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Logistic (selected)** | 0.1297 | 0.1306 | 0.1306 | 0.1378 | select C=1 | 0.3313 | 0.2315 | 0.2363 |
| Random Forest | 0.1393 | 0.1338 | 0.1343 | 0.1396 | select max_depth=4 | 0.2910 | 0.2337 | 0.2362 |
| Extra Trees | 0.1320 | 0.1323 | 0.1289 | 0.1363 | select max_depth=5 | 0.3084 | 0.2335 | 0.2363 |
| Gradient Boosting | 0.1319 | 0.1254 | 0.1267 | 0.1384 | select max_depth=2 | 0.3020 | 0.2323 | 0.2363 |
| XGBoost refit | 0.1378 | 0.1249 | 0.1275 | 0.1364 | plain max_depth=4 | 0.3050 | 0.2338 | 0.2362 |

Validation tradeoff for v1 and the selected model

| Model | FPR budget | Cutoff | Precision | Recall | FPR | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| XGBoost v1 | Original | 0.2674 | 0.3116 | 0.9359 | 0.8704 | 0.4676 |
| XGBoost v1 | 25% | 0.4946 | 0.3247 | 0.2821 | 0.2470 | 0.3019 |
| Logistic | 10% | 0.1703 | 0.3932 | 0.1474 | 0.0958 | 0.2145 |
| Logistic | 25% | 0.1586 | 0.3272 | 0.2853 | 0.2470 | 0.3048 |
| Logistic | 40% | 0.1498 | 0.3333 | 0.4647 | 0.3914 | 0.3882 |

### Locked test comparison

| Model | Cutoff | Accuracy | Precision | Recall | F1 | Balanced accuracy | FPR | FNR | TN / FP / FN / TP |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Always negative | 0.5000 | 0.8832 | 0.0000 | 0.0000 | 0.0000 | 0.5000 | 0.0000 | 1.0000 | 552 / 0 / 73 / 0 |
| Training prior | 0.5000 | 0.8832 | 0.0000 | 0.0000 | 0.0000 | 0.5000 | 0.0000 | 1.0000 | 552 / 0 / 73 / 0 |
| Prior, all positive | 0.1300 | 0.1168 | 0.1168 | 1.0000 | 0.2092 | 0.5000 | 1.0000 | 0.0000 | 0 / 552 / 0 / 73 |
| XGBoost v1 | 0.2674 | 0.2336 | 0.1141 | 0.8219 | 0.2003 | 0.4889 | 0.8442 | 0.1781 | 86 / 466 / 13 / 60 |
| v1, new cutoff | 0.4946 | 0.7312 | 0.1318 | 0.2329 | 0.1683 | 0.5150 | 0.2029 | 0.7671 | 440 / 112 / 56 / 17 |
| **Logistic (selected)** | 0.1586 | 0.6960 | 0.0791 | 0.1507 | 0.1038 | 0.4594 | 0.2319 | 0.8493 | 424 / 128 / 62 / 11 |
| Random Forest | 0.1538 | 0.7200 | 0.1304 | 0.2466 | 0.1706 | 0.5146 | 0.2174 | 0.7534 | 432 / 120 / 55 / 18 |
| Extra Trees | 0.1495 | 0.6944 | 0.0845 | 0.1644 | 0.1116 | 0.4644 | 0.2355 | 0.8356 | 422 / 130 / 61 / 12 |
| Gradient Boosting | 0.1640 | 0.7488 | 0.1379 | 0.2192 | 0.1693 | 0.5190 | 0.1812 | 0.7808 | 452 / 100 / 57 / 16 |
| XGBoost refit | 0.1679 | 0.7200 | 0.1136 | 0.2055 | 0.1463 | 0.4968 | 0.2120 | 0.7945 | 435 / 117 / 58 / 15 |
| 13 static | 0.1525 | 0.6144 | 0.1283 | 0.3973 | 0.1940 | 0.5202 | 0.3569 | 0.6027 | 355 / 197 / 44 / 29 |
| 22 static | 0.1559 | 0.6256 | 0.1290 | 0.3836 | 0.1931 | 0.5206 | 0.3424 | 0.6164 | 363 / 189 / 45 / 28 |

| Model | ROC-AUC | AP | PR-AUC | Mean score | Brier | ECE10 | Log loss |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Always negative | 0.5000 | 0.1168 | 0.5584 | 0.0000 | 0.1168 | 0.1168 | 3.2273 |
| Training prior | 0.5000 | 0.1168 | 0.5584 | 0.1300 | 0.1033 | 0.0132 | 0.3613 |
| Prior, all positive | 0.5000 | 0.1168 | 0.5584 | 0.1300 | 0.1033 | 0.0132 | 0.3613 |
| XGBoost v1 | 0.4935 | 0.1457 | 0.1414 | 0.3939 | 0.1950 | 0.2777 | 0.5776 |
| v1, new cutoff | 0.4935 | 0.1457 | 0.1414 | 0.3939 | 0.1950 | 0.2777 | 0.5776 |
| **Logistic (selected)** | 0.4663 | 0.1122 | 0.1084 | 0.1393 | 0.1049 | 0.0307 | 0.3678 |
| Random Forest | 0.5189 | 0.1293 | 0.1248 | 0.1355 | 0.1042 | 0.0220 | 0.3645 |
| Extra Trees | 0.4905 | 0.1188 | 0.1145 | 0.1325 | 0.1039 | 0.0157 | 0.3634 |
| Gradient Boosting | 0.5320 | 0.1514 | 0.1442 | 0.1407 | 0.1037 | 0.0242 | 0.3628 |
| XGBoost refit | 0.4685 | 0.1310 | 0.1256 | 0.1432 | 0.1065 | 0.0512 | 0.3729 |
| 13 static | 0.4873 | 0.1195 | 0.1152 | 0.1446 | 0.1054 | 0.0333 | 0.3690 |
| 22 static | 0.4884 | 0.1189 | 0.1151 | 0.1462 | 0.1058 | 0.0418 | 0.3702 |

### Performance by repository

| Repository | Files | Positive | Prevalence | v1 AP | Selected AP | Selected recall | Selected FPR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| airflow | 249 | 19 | 0.0763 | 0.1522 | 0.1004 | 0.1579 | 0.1565 |
| lightning | 194 | 39 | 0.2010 | 0.2062 | 0.1687 | 0.2051 | 0.3806 |
| openpilot | 70 | 4 | 0.0571 | 0.1737 | 0.0540 | 0.0000 | 0.1212 |
| poetry | 44 | 1 | 0.0227 | 0.0625 | 0.0357 | 0.0000 | 0.0930 |
| transformers | 68 | 10 | 0.1471 | 0.1369 | 0.1153 | 0.0000 | 0.3621 |

Selected AP has a descriptive 95% repository-bootstrap interval of 0.0638 to 0.1537. We resampled whole test repositories with replacement 400 times, holding the fitted model fixed. Few clusters, variable prevalence and correlated files limit inference. The interval omits model-selection uncertainty.

Selection took 43.5 seconds. The [selection record](szz-selection.json) includes all folds, validation importance, thresholds and the hash of the fitted states. The [evaluation record](szz-evaluation.json) includes its selection hash, test profile and unrounded metrics.

The selected eight inputs were imports, parameters, methods, methods per class, summed cyclomatic complexity, the no-definition indicator, maximum nesting and decisions per line. On validation the largest permutation AP decreases were 0.0182 for methods per class and 0.0135 for summed complexity. The selected model scored below prevalence on three of five test projects and had worse pooled Brier than the prior. Other families occasionally did better on test, which supplies no independent evidence for switching to them.

## Experiment 2. Six-month corrective-edit proxy

All 30 repositories have pinned first-parent revisions. The 2024 holdout uses eight repositories absent from development and the SZZ cohorts. The 31 inputs combine 22 static measures, distinct incoming and outgoing dependencies, union coupling, directed degree centrality, added and removed lines, change frequency, prior corrective edits and days since last edit. Counts use January through June. The target uses July through December only. The July tree and dependency graph precede the outcome. The 90 pinned boundary revisions were checked against their UTC cutoffs.

No graph truncation was recorded. Graphs reflect analyzable Python files only. The 2024 cohort lost 76 rows to AST overlap checks. PyCQA/pylint supplies 1,964 of 2,768 validation files. The shift from those validation projects to test is substantial. The v1 threshold control here is specific to this endpoint and is never exposed by the API.

### Development and selection

| Partition | Repositories | Files | Positive | Prevalence | First date | Last date |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Training | 16 | 1665 | 130 | 0.0781 | 2022-07-01 | 2022-07-01 |
| Validation | 6 | 2768 | 248 | 0.0896 | 2023-07-01 | 2023-07-01 |
| Test | 8 | 3121 | 154 | 0.0493 | 2024-07-01 | 2024-07-01 |

Best mean training-fold AP for each strategy across the two hyperparameters, followed by the chosen fit and its validation results. The last two columns are validation Brier losses.

| Family | Plain | Weighted | Oversampled | Top 8 | Chosen fit | Validation AP | Raw | Sigmoid |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Logistic (selected)** | 0.3321 | 0.3205 | 0.3221 | 0.3155 | plain C=0.1 | 0.6302 | 0.0591 | 0.0644 |
| Random Forest | 0.3182 | 0.2962 | 0.3021 | 0.3216 | select max_depth=4 | 0.5450 | 0.0697 | 0.0746 |
| Extra Trees | 0.3397 | 0.3189 | 0.3319 | 0.3227 | plain max_depth=5 | 0.6092 | 0.0676 | 0.0729 |
| Gradient Boosting | 0.2907 | 0.2734 | 0.3052 | 0.2975 | resample max_depth=2 | 0.5551 | 0.0642 | 0.0706 |
| XGBoost refit | 0.3118 | 0.2752 | 0.2861 | 0.3079 | plain max_depth=2 | 0.5355 | 0.0701 | 0.0753 |

Validation tradeoff for v1 and the selected model

| Model | FPR budget | Cutoff | Precision | Recall | FPR | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| XGBoost v1 | Original | 0.2674 | 0.0864 | 0.8427 | 0.8774 | 0.1567 |
| XGBoost v1 | 25% | 0.3984 | 0.1560 | 0.4597 | 0.2448 | 0.2329 |
| Logistic | 10% | 0.0534 | 0.4509 | 0.7782 | 0.0933 | 0.5710 |
| Logistic | 25% | 0.0149 | 0.2789 | 0.9435 | 0.2401 | 0.4305 |
| Logistic | 40% | 0.0085 | 0.2205 | 0.9637 | 0.3353 | 0.3589 |

### Locked test comparison

| Model | Cutoff | Accuracy | Precision | Recall | F1 | Balanced accuracy | FPR | FNR | TN / FP / FN / TP |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Always negative | 0.5000 | 0.9507 | 0.0000 | 0.0000 | 0.0000 | 0.5000 | 0.0000 | 1.0000 | 2967 / 0 / 154 / 0 |
| Training prior | 0.5000 | 0.9507 | 0.0000 | 0.0000 | 0.0000 | 0.5000 | 0.0000 | 1.0000 | 2967 / 0 / 154 / 0 |
| Prior, all positive | 0.0781 | 0.0493 | 0.0493 | 1.0000 | 0.0940 | 0.5000 | 1.0000 | 0.0000 | 0 / 2967 / 0 / 154 |
| XGBoost v1 | 0.2674 | 0.2432 | 0.0512 | 0.8182 | 0.0964 | 0.5158 | 0.7867 | 0.1818 | 633 / 2334 / 28 / 126 |
| v1, new cutoff | 0.3984 | 0.6472 | 0.0715 | 0.5130 | 0.1255 | 0.5836 | 0.3458 | 0.4870 | 1941 / 1026 / 75 / 79 |
| **Logistic (selected)** | 0.0149 | 0.4396 | 0.0728 | 0.8831 | 0.1346 | 0.6498 | 0.5834 | 0.1169 | 1236 / 1731 / 18 / 136 |
| Random Forest | 0.0212 | 0.5053 | 0.0828 | 0.8961 | 0.1516 | 0.6906 | 0.5150 | 0.1039 | 1439 / 1528 / 16 / 138 |
| Extra Trees | 0.0300 | 0.6088 | 0.1010 | 0.8766 | 0.1811 | 0.7358 | 0.4051 | 0.1234 | 1765 / 1202 / 19 / 135 |
| Gradient Boosting | 0.1888 | 0.5367 | 0.0854 | 0.8636 | 0.1554 | 0.6917 | 0.4803 | 0.1364 | 1542 / 1425 / 21 / 133 |
| XGBoost refit | 0.0387 | 0.7228 | 0.1246 | 0.7662 | 0.2144 | 0.7434 | 0.2794 | 0.2338 | 2138 / 829 / 36 / 118 |
| 13 static | 0.0250 | 0.5883 | 0.0981 | 0.8961 | 0.1768 | 0.7342 | 0.4277 | 0.1039 | 1698 / 1269 / 16 / 138 |
| 22 static | 0.0146 | 0.5210 | 0.0853 | 0.8961 | 0.1558 | 0.6988 | 0.4985 | 0.1039 | 1488 / 1479 / 16 / 138 |
| 22 + graph | 0.0130 | 0.3784 | 0.0665 | 0.8896 | 0.1238 | 0.6207 | 0.6481 | 0.1104 | 1044 / 1923 / 17 / 137 |
| 22 + history | 0.0181 | 0.6065 | 0.0993 | 0.8636 | 0.1780 | 0.7284 | 0.4068 | 0.1364 | 1760 / 1207 / 21 / 133 |

| Model | ROC-AUC | AP | PR-AUC | Mean score | Brier | ECE10 | Log loss |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Always negative | 0.5000 | 0.0493 | 0.5247 | 0.0000 | 0.0493 | 0.0493 | 1.3634 |
| Training prior | 0.5000 | 0.0493 | 0.5247 | 0.0781 | 0.0477 | 0.0287 | 0.2031 |
| Prior, all positive | 0.5000 | 0.0493 | 0.5247 | 0.0781 | 0.0477 | 0.0287 | 0.2031 |
| XGBoost v1 | 0.6229 | 0.1270 | 0.1261 | 0.3636 | 0.1526 | 0.3144 | 0.4868 |
| v1, new cutoff | 0.6229 | 0.1270 | 0.1261 | 0.3636 | 0.1526 | 0.3144 | 0.4868 |
| **Logistic (selected)** | 0.7877 | 0.1891 | 0.1858 | 0.0381 | 0.0440 | 0.0164 | 0.1718 |
| Random Forest | 0.7961 | 0.2066 | 0.2022 | 0.0479 | 0.0432 | 0.0074 | 0.1672 |
| Extra Trees | 0.8264 | 0.2633 | 0.2603 | 0.0462 | 0.0418 | 0.0079 | 0.1608 |
| Gradient Boosting | 0.7929 | 0.1842 | 0.1802 | 0.2446 | 0.0910 | 0.1952 | 0.3286 |
| XGBoost refit | 0.8164 | 0.2257 | 0.2216 | 0.0468 | 0.0426 | 0.0063 | 0.1660 |
| 13 static | 0.8062 | 0.1936 | 0.1906 | 0.0502 | 0.0436 | 0.0090 | 0.1679 |
| 22 static | 0.7866 | 0.2119 | 0.2074 | 0.0338 | 0.0433 | 0.0159 | 0.1724 |
| 22 + graph | 0.7446 | 0.1536 | 0.1501 | 0.0412 | 0.0457 | 0.0194 | 0.1829 |
| 22 + history | 0.8178 | 0.2800 | 0.2776 | 0.0337 | 0.0418 | 0.0157 | 0.1631 |

### Performance by repository

| Repository | Files | Positive | Prevalence | v1 AP | Selected AP | Selected recall | Selected FPR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| HypothesisWorks/hypothesis | 404 | 18 | 0.0446 | 0.1171 | 0.4880 | 0.8333 | 0.3627 |
| Textualize/rich | 187 | 14 | 0.0749 | 0.4654 | 0.5743 | 1.0000 | 0.9017 |
| fastapi/fastapi | 1085 | 17 | 0.0157 | 0.0797 | 0.1406 | 0.8824 | 0.6152 |
| mitmproxy/mitmproxy | 522 | 35 | 0.0670 | 0.2045 | 0.1965 | 0.9714 | 0.7084 |
| pypa/pip | 543 | 6 | 0.0110 | 0.0396 | 0.0838 | 0.8333 | 0.5270 |
| pypa/virtualenv | 132 | 14 | 0.1061 | 0.1291 | 0.3214 | 0.7143 | 0.4322 |
| python-babel/babel | 64 | 10 | 0.1563 | 0.1409 | 0.4519 | 0.9000 | 0.8333 |
| tox-dev/tox | 184 | 40 | 0.2174 | 0.3696 | 0.5834 | 0.8500 | 0.3750 |

Selected AP has a descriptive 95% repository-bootstrap interval of 0.1191 to 0.3489. We resampled whole test repositories with replacement 400 times, holding the fitted model fixed. Few clusters, variable prevalence and correlated files limit inference. The interval omits model-selection uncertainty.

Selection took 42.092 seconds. The [selection record](snapshot-selection.json) includes all folds, validation importance, thresholds and the hash of the fitted states. The [evaluation record](snapshot-evaluation.json) includes its selection hash, test profile and unrounded metrics.

The selected model retained all 31 inputs. The largest validation permutation AP drops were for edit frequency (0.0304), outgoing dependencies (0.0294) and coupling (0.0292). At fixed C, adding history to static features produced test AP 0.2800, adding graph features alone 0.1536, and combining both 0.1891, compared with 0.2119 static alone. History merits independent replication. Graph features showed no consistent incremental benefit. Selecting the history ablation now would use test information.

The selected model's FPR rose from 24.01% on validation to 58.34% on test, with 1,731 false alarms. A high ranking score can reflect file activity, project conventions or test maintenance. A corrective change is weak evidence of a prior defect. The online shallow checkout lacks compatible history. No proxy labels or offline model states entered the signed registry.

## Verification and reproduction

The full regression run passed 93 tests. Windows skipped one symlink test because symlink creation was unavailable. Dependency checks passed. A temporary local Uvicorn instance exercised all nine routes over HTTP, including credential rejection, redaction, additive score explanations and a three-node graph limit. The [live record](ml-cycle-live.json) includes commit hashes and timings. MarkupSafe scored 11 files with 10 default positives and one at the alternate cutoff, with identical scores. Click scored 84 files with 62 positives. API checks establish execution and compatibility only.

Use the [v1 setup](../README.md#phase-5-defect-prediction) first. Keep the recorded dependency versions and Python environment. Run from the workspace root. The additional members require about 95 MB. Reacquiring Git histories requires network and local storage. The temporary checkouts used for this report were removed after verification. The cached, feature-only data can be used to skip acquisition and extraction.

```powershell
python -m backend.app.ml.additional acquire
python -m backend.app.ml.additional development
python -m backend.app.ml.study szz
python -m backend.app.ml.additional holdout
python -m backend.app.ml.holdout szz
python -m backend.app.ml.audit_cycle
python -m backend.app.ml.cohorts
python -m backend.app.ml.snapshots train validation
python -m backend.app.ml.study snapshot
python -m backend.app.ml.snapshots test
python -m backend.app.ml.holdout snapshot
python -m pytest tests -q -rs
python -m pip check
```

Replays write selection, parameters and exclusive evaluation files under `datasets/defectors-v2/reproduction/`. The original reports remain intact. Compare profile and parameter hashes, choices and numeric results. Timestamps and runtimes vary. The reference check requires the same numeric v1 model. A changed Git history, unavailable revision, repository growth past the size cap or dependency drift can prevent exact replay. The acquisition limits include a post-clone size check, so provision external disk and time limits when reproducing.

A stronger defect claim requires independently adjudicated outcomes with recorded discovery times, broader projects, and a new untouched evaluation window. Any future threshold policy needs review-capacity and missed-defect costs fixed before evaluation.
