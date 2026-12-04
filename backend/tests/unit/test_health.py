from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from app.api import health
from app.core.config import read_secret
from app.main import app

client = TestClient(app)


def test_health_ok() -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_docs_not_exposed() -> None:
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404


def test_ready_ok_when_dependencies_respond(monkeypatch: MonkeyPatch) -> None:
    async def ok() -> None:
        return None

    monkeypatch.setattr(health, "check_postgres", ok)
    monkeypatch.setattr(health, "check_redis", ok)
    r = client.get("/api/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ready"}


def test_ready_503_without_leaking_details(monkeypatch: MonkeyPatch) -> None:
    async def boom() -> None:
        raise RuntimeError("password=supersecret host=10.0.0.5")

    async def ok() -> None:
        return None

    monkeypatch.setattr(health, "check_postgres", boom)
    monkeypatch.setattr(health, "check_redis", ok)
    r = client.get("/api/ready")
    assert r.status_code == 503
    assert r.json() == {"status": "not_ready"}
    assert "supersecret" not in r.text


def test_read_secret_strips_and_rejects_empty(tmp_path: object) -> None:
    from pathlib import Path

    base = Path(str(tmp_path))
    f = base / "s.txt"
    f.write_text("abc\n", encoding="utf-8")
    assert read_secret(str(f)) == "abc"
    empty = base / "e.txt"
    empty.write_text("  \n", encoding="utf-8")
    try:
        read_secret(str(empty))
    except ValueError:
        return
    raise AssertionError("debio rechazar un secreto vacio")
