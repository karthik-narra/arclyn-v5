"""V2 features computed with the same units in training and inference."""
from ..repository import _is_test_file
from .features import NAMES, validate

EXTRA = ("calls_per_line", "parameters_per_def", "decisions_per_line", "methods_per_class",
         "cognitive_per_def", "test_path", "package_init", "depth", "small_interface")
STATIC = NAMES + EXTRA
GRAPH = ("in_degree", "out_degree", "coupling", "degree_centrality")
HISTORY = ("added", "removed", "edits", "prior_corrective_edits", "days_since_edit")


def enrich(values, path):
    validate(values)
    lines = max(1, values["code_lines"])
    count = values["functions"] + values["methods"]
    return dict(values, calls_per_line=values["calls"] / lines,
                parameters_per_def=values["parameters"] / max(1, count),
                decisions_per_line=max(0, values["cyclomatic_sum"] - count) / lines,
                methods_per_class=values["methods"] / max(1, values["classes"]),
                cognitive_per_def=values["cognitive_sum"] / max(1, count),
                test_path=int(_is_test_file(path)), package_init=int(path.split("/")[-1] == "__init__.py"),
                depth=path.count("/"), small_interface=int(count == 0 and values["classes"] == 0))
