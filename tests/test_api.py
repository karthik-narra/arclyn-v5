from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app import repository
from backend.app.repository import RepositoryTimeoutError
import backend.app.api.routes as routes

client = TestClient(app)


def test_health_endpoint() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_analyze_endpoint_returns_structured_analysis() -> None:
    response = client.post(
        "/analyze",
        json={
            "filename": "sample.py",
            "source_code": "def greet(name):\n    return print(name)\n",
        },
    )

    assert response.status_code == 200
    result = response.json()
    assert result["filename"] == "sample.py"
    assert result["functions"][0]["qualified_name"] == "greet"
    assert result["calls"][0]["name"] == "print"
    assert result["statistics"]["functions"] == 1


def test_analyze_endpoint_reports_syntax_error_location() -> None:
    response = client.post("/analyze", json={"source_code": "def broken(:\n    pass"})

    assert response.status_code == 422
    assert response.json()["detail"]["message"] == "Invalid Python syntax."
    assert response.json()["detail"]["line"] == 1


def test_analyze_endpoint_validates_required_and_nonblank_source() -> None:
    missing = client.post("/analyze", json={})
    blank = client.post("/analyze", json={"source_code": " \n "})

    assert missing.status_code == 422
    assert blank.status_code == 422


def test_analyze_endpoint_rejects_source_larger_than_limit() -> None:
    response = client.post("/analyze", json={"source_code": "x" * 1_000_001})

    assert response.status_code == 422


def test_repository_endpoint_rejects_invalid_urls_and_references() -> None:
    invalid_url = client.post("/analyze/repository", json={"repository_url": "http://github.com/octocat/hello"})
    invalid_ref = client.post(
        "/analyze/repository",
        json={"repository_url": "https://github.com/octocat/hello", "branch": "../bad"},
    )
    conflicting = client.post(
        "/analyze/repository",
        json={
            "repository_url": "https://github.com/octocat/hello",
            "branch": "main",
            "tag": "v1",
        },
    )

    assert invalid_url.status_code == 422
    assert invalid_ref.status_code == 422
    assert conflicting.status_code == 422


def test_repository_endpoint_enforces_request_limits() -> None:
    response = client.post(
        "/analyze/repository",
        json={
            "repository_url": "https://github.com/octocat/hello",
            "max_files": 50001,
            "max_workers": 17,
        },
    )
    assert response.status_code == 422


def test_repository_endpoint_maps_timeout(monkeypatch) -> None:
    def timed_out(*args, **kwargs):
        raise RepositoryTimeoutError("timed out")

    monkeypatch.setattr(routes, "analyze_repository", timed_out)
    response = client.post(
        "/analyze/repository",
        json={"repository_url": "https://github.com/octocat/hello"},
    )

    assert response.status_code == 504
    assert response.json()["detail"]["code"] == "repository_timeout"
                