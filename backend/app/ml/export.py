"""Convert fitted CPU estimators to inspectable numeric parameters offline."""
import json
import numpy as np

from .features import VERSION, NAMES


def export(fitted, family, x, names=NAMES):
    model = fitted["model"]
    state = dict(family=family, features=list(names), schema=VERSION,
                 mean=fitted["scale"].mean_.tolist(), scale=fitted["scale"].scale_.tolist(),
                 median=fitted["median"].statistics_.tolist(), low=np.nanmin(x, axis=0).tolist(),
                 high=np.nanmax(x, axis=0).tolist(), bias=0.0)
    if family == "logistic":
        return dict(state, weights=model.coef_[0].tolist(), bias=float(model.intercept_[0]))
    trees = []
    if family == "xgboost":
        # The training configuration fixes base_score to 0.5 (zero log odds).
        for dump in model.get_booster().get_dump(dump_format="json"):
            records = {}
            pending = [json.loads(dump)]
            while pending:
                n = pending.pop()
                if "leaf" in n:
                    records[n["nodeid"]] = [n["leaf"]]
                else:
                    records[n["nodeid"]] = [
                        int(n["split"][1:]), float(np.float32(n["split_condition"])), n["yes"], n["no"]
                    ]
                    pending.extend(n["children"])
            trees.append([records[i] for i in range(len(records))])
    else:
        forest = family in {"forest", "extra"}
        if not forest:
            state["bias"] = float(model._raw_predict_init(np.zeros((1, len(names))))[0, 0])
        for estimator in (model.estimators_ if forest else model.estimators_.ravel()):
            tree = estimator.tree_
            nodes = []
            for i in range(tree.node_count):
                if tree.children_left[i] == -1:
                    values = tree.value[i][0]
                    value = values[1] / values.sum() if forest else values[0] * model.learning_rate
                    nodes.append([float(value)])
                else:
                    nodes.append([int(tree.feature[i]), float(tree.threshold[i]),
                                  int(tree.children_left[i]), int(tree.children_right[i])])
            trees.append(nodes)
    return dict(state, trees=trees)
