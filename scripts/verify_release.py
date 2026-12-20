"""Optional live GitHub and independent PDF checks for V5 candidate builds."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def reports(folder):
    from pypdf import PdfReader

    for flag in ("true", "false"):
        document = json.loads((folder / f"report-{flag}.json").read_bytes())
        metrics = dict(document["brief"]["metrics"])
        sections = document["sections"]
        assert int(metrics["Nodes"]) == len(sections["graph"]["nodes"])
        assert int(metrics["Relationships"]) == len(sections["graph"]["edges"])
        assert int(metrics["Findings"]) == sections["quality"]["metrics"]["total_findings"]
        for name in ("print", "report"):
            path = folder / f"{name}-{flag}.pdf"
            pages = PdfReader(path, strict=True).pages
            raw = [page.extract_text() for page in pages]
            text = "\n".join(raw)
            assert all(t.strip() for t in raw), path
            assert all(s in text for s in ("Executive summary", "Complete report", "Method and limitations",
                                           "Experimental ML", document["analysis"]["ml_status"], "Findings")), path
            assert document["snapshot"] in "".join(text.split()), path
            assert not any(s in text for s in ("Generate preview", "Technical detail", "Print selected",
                                               "Save & index", "Download JSON", "C:\\Users\\")), path
            if name == "report":
                assert all(f"{i} / {len(pages)}" in t for i, t in enumerate(raw, 1))
            print(path.name, len(pages), "pages, extracted characters", [len(t) for t in raw])


def github():
    from fastapi.testclient import TestClient
    from backend.app.main import app

    client = TestClient(app, base_url="http://localhost")
    base = {"repository_url": "https://github.com/pallets/markupsafe.git", "polyglot": True}
    for ref in ("main", "3.0.2", "arclyn-no-such-revision-2026"):
        start = perf_counter()
        r = client.post("/workspace", json=dict(base, ref=ref))
        print(ref, r.status_code, round(perf_counter() - start, 2), "seconds", flush=True)
        if ref.startswith("arclyn-"):
            assert r.status_code == 502
            continue
        assert r.status_code == 200, r.json()["detail"]
        project = r.json()
        revision = project["repository"]
        assert revision["branch" if ref == "main" else "tag"] == ref
        sha = revision["commit_sha"]
        print(sha[:12], "parsed", project["metrics"]["successful_files"], flush=True)
        if ref == "main":
            response = client.post("/ai/index", json=dict(base, ref=sha, expected_snapshot=sha))
            assert response.is_success, response.json()["detail"]
            with TestClient(app, base_url="http://localhost") as restored:
                headers = {"X-Index-Key": response.json()["key"]}
                for ext in ("json", "pdf"):
                    report = restored.get("/ai/reports/complete", headers=headers, params={"format": ext})
                    assert report.status_code == 200, (report.status_code, report.json().get("detail"))
                    if ext == "json":
                        data = report.json()
                        assert data["snapshot"] == sha and data["analysis"]["warnings"]
                        metrics = data["sections"]["architecture"]["metrics"]
                        assert metrics == project["metrics"], (metrics, project["metrics"])
                        print("Verified metrics", metrics)
                    else:
                        assert report.content.startswith(b"%PDF") and sha.encode() in report.content
                print("Pinned commit, saved revision and reports matched", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path, help="tests/release.mjs output directory. Requires pypdf.")
    parser.add_argument("--github", action="store_true", help="Access the public MarkupSafe repository.")
    args = parser.parse_args()
    if args.pdf:
        reports(args.pdf)
    if args.github:
        with tempfile.TemporaryDirectory() as folder:
            os.environ["CODEGRAPH_STORAGE"] = folder
            github()
