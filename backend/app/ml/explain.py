"""Permutation Shapley estimates relative to the training median vector."""
import random

from .features import NAMES


def explain(score, values, baseline, seed=173, names=NAMES):
    # Average marginal changes over eight random orders and their reversals.
    rng = random.Random(seed)
    changes = [0.0] * len(names)
    reference = score(baseline)
    for _ in range(8):
        order = rng.sample(range(len(values)), k=len(values))
        for indexes in (order, reversed(order)):
            current = list(baseline)
            previous = reference
            for i in indexes:
                if current[i] == values[i]:
                    continue
                current[i] = values[i]
                updated = score(current)
                changes[i] += (updated - previous) / 16
                previous = updated
    factors = [dict(feature=name, value=value, contribution=change)
               for name, value, change in zip(names, values, changes)]
    return reference, sorted(factors, key=lambda v: -abs(v["contribution"]))
