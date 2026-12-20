"""Local status and management boundaries. Never start real processes here."""
from types import SimpleNamespace
from fastapi.testclient import TestClient
import pytest
from backend.app.main import app
from backend.app.assistant.provider import in_use, processing

url="http://127.0.0.1:8002"
headers={"Origin":url,"X-Arclyn-Intent":"select"}


@pytest.fixture
def client():
    return TestClient(app,base_url=url,client=("127.0.0.1",50001))


def test_standalone_never_launches(client,monkeypatch):
    assert client.post("/ai/runtime/coder",headers=headers).status_code==409
    for name in ("SMALL","EMBED","CODER","OLLAMA"):
        monkeypatch.setenv("CODEGRAPH_"+name+"_PORT","invalid")
    result=client.get("/ai/runtime").json()
    assert result["managed"] is False and result["bge"]=="not configured"


def test_profile_control_is_same_origin_and_fixed_alias_only(client,monkeypatch):
    requested=[]
    pool=SimpleNamespace(select=requested.append,snapshot=lambda:{"managed":True})
    monkeypatch.setattr(app.state,"runtime",pool,raising=False)
    monkeypatch.setattr(app.state,"desktop_session","test",raising=False)
    assert client.get("/ai/runtime").json()["managed"]
    for h in ({},{"Origin":url},{"Origin":"http://localhost","X-Arclyn-Intent":"select"}):
        assert client.post("/ai/runtime/coder",headers=h).status_code==403
    assert client.post("/ai/runtime/other",headers=headers).status_code==422
    assert not requested
    assert client.post("/ai/runtime/coder",headers=headers).status_code==200
    assert requested==["coder"]


def test_busy_clears_after_interrupted_stream():
    with pytest.raises(RuntimeError):
        with processing("small"):
            assert in_use("small") and not in_use("coder")
            raise RuntimeError("cancelled")
    assert not in_use("small")


def test_desktop_backoff_exhaustion_and_explicit_retry(monkeypatch):
    """Simulate persistent process exit without sleeping or launching models."""
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from arclyn_runtime import Service

    delays = []
    stop = SimpleNamespace(wait=delays.append, is_set=lambda: service.state == "failed")
    service = Service(SimpleNamespace(stop=stop), "small", None)

    def interrupted():
        raise OSError("worker exited")

    monkeypatch.setattr(service, "supervise", interrupted)
    service.watch()
    assert delays == [1, 3, 8]
    assert not service.status()["available"]
    assert "worker exited" in service.status()["detail"]
    service.request()
    assert service.status()["state"] == "starting"
    assert service.status()["retries"] == 0
    assert service.ticket.is_set()


def test_desktop_observation_expires(monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from arclyn_runtime import Service

    service = Service(None, "small", None)
    service.change("available")
    current = service.status()
    assert current["available"]
    with processing("small"):
        assert service.status()["state"] == "busy"
    service.last_observation -= 11
    expired = service.status()
    assert not expired["available"] and expired["state"] == "recovering"
    assert expired["checked_at"] == current["checked_at"]
