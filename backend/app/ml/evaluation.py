"""Offline validation operating point and fixed-threshold metrics."""
import numpy as np
from sklearn import metrics as m


def threshold(y, scores):
    precision, recall, cut = m.precision_recall_curve(y, scores)
    f1 = 2 * precision * recall / np.maximum(precision + recall, 1e-12)
    return float(cut[np.argmax(f1[:-1])])


def evaluate(y, scores, cut):
    prediction = scores >= cut
    tn, fp, fn, tp = (int(v) for v in m.confusion_matrix(y, prediction, labels=[0, 1]).ravel())
    precision, recall, _ = m.precision_recall_curve(y, scores)
    return dict(accuracy=m.accuracy_score(y, prediction),
                balanced_accuracy=m.balanced_accuracy_score(y, prediction),
                precision=m.precision_score(y, prediction, zero_division=0),
                recall=m.recall_score(y, prediction, zero_division=0),
                f1=m.f1_score(y, prediction, zero_division=0),
                roc_auc=m.roc_auc_score(y, scores), pr_auc=m.auc(recall, precision),
                average_precision=m.average_precision_score(y, scores),
                brier=m.brier_score_loss(y, scores),
                log_loss=m.log_loss(y, np.clip(scores.astype(float), 1e-12, 1-1e-12)),
                confusion=[[tn, fp], [fn, tp]], fpr=fp / (tn+fp), fnr=fn / (fn+tp))


def uncertainty(y, scores, groups, seed):
    """Percentile interval by resampling whole repositories with replacement."""
    rng = np.random.default_rng(seed)
    unique = np.unique(groups)
    values = []
    for _ in range(400):
        sampled = rng.choice(unique, size=len(unique))
        ix = np.concatenate([np.flatnonzero(groups == group) for group in sampled])
        if len(np.unique(y[ix])) == 2:
            values.append(m.average_precision_score(y[ix], scores[ix]))
    return dict(replicates=len(values), ap_interval=np.percentile(values, [2.5, 97.5]).tolist())
