"""Render publication-friendly SVG charts offline from stored numeric results."""
import json
from html import escape

from .acquire import ROOT

DOCS = ROOT / "docs"
INK, MUTED, TEAL, BLUE = "#122c43", "#466176", "#00796d", "#3155b5"


def label(x, y, value, size=16, color=INK, weight=400):
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
            f'font-weight="{weight}">{escape(str(value))}</text>')


def draw(file, heading, note, rows, left, right, maximum):
    height = 194 + len(rows) * 72
    body = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 {height}" '
        'font-family="Segoe UI,Arial,sans-serif" role="img">',
        f'<title>{escape(heading)}</title>',
        '<rect width="100%" height="100%" fill="#f6f9fc"/>',
        label(32, 46, heading, 26, INK, 700),
        label(32, 77, note, 16, MUTED),
        label(32, 116, "CODEGRAPH   /   DEFECTORS", 12, MUTED, 700),
        label(252, 116, left, 16, BLUE, 700), label(604, 116, right, 16, TEAL, 700),
    ]
    for i, (name, a, b) in enumerate(rows):
        y = 133 + 72 * i
        body.extend([f'<rect x="22" y="{y}" width="916" height="64" rx="6" fill="white"/>',
                     label(33, y + 38, name, 17, INK, 600)])
        for x, color, v in ((252, BLUE, a), (604, TEAL, b)):
            body.extend([
                f'<rect x="{x}" y="{y+22}" width="227" height="20" rx="3" fill="#e5ecf3"/>',
                f'<rect x="{x}" y="{y+22}" width="{227*v/maximum:.2f}" height="20" rx="3" fill="{color}"/>',
                label(x + 242, y + 38, f"{v:.3f}", 17, INK, 600),
            ])
    body.extend([label(32, height-20, f"Shared scale from 0 to {maximum:.2f}     /     AP = average precision",
                       14, MUTED), "</svg>"])
    (DOCS / file).write_text("\n".join(body) + "\n", encoding="utf-8")


def main():
    report = json.loads((DOCS / "ml-results.json").read_text(encoding="utf-8"))
    names = dict(dummy="Prior baseline", logistic="Logistic regression", forest="Random forest",
                 gradient="Gradient boosting", xgboost="XGBoost")
    comparison = report["comparison"]
    chosen = report["winner"]
    draw("ml-comparison.svg", "Ranking performance across unseen repositories",
         f"{names[chosen]} was selected on validation AP. The test set was reserved for final reporting.",
         [(names[k], r["validation"]["average_precision"], r["test"]["average_precision"])
          for k, r in comparison.items()], "Validation AP", "Test AP", 1.0)
    projects = comparison[chosen]["projects"]
    draw("ml-projects.svg", f"{names[chosen]} across the five test projects",
         "Compare each project with its own positive fraction. The pooled result can hide large differences.",
         [(k, v["positives"]/v["rows"], v["metrics"]["average_precision"])
          for k, v in projects.items() if v["metrics"]], "Prior AP", "Model AP", 1.0)


if __name__ == "__main__":
    main()
