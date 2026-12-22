import pytest
from fastapi import HTTPException
from pydantic import ValidationError

# main crea el pool al importar; conftest ya definió DATABASE_URL.
import main
from main import SourceIn, _mark_stale, create_source, require_api_key
from urls import normalize_url


def test_source_in_strips_name_and_httpurl_adds_slash():
    body = SourceIn(name="  Sitio  ", url="https://example.com")
    assert body.name == "Sitio"
    assert str(body.url) == "https://example.com/"
    assert normalize_url(str(body.url)) == "https://example.com"


def test_source_in_rejects_blank_name():
    with pytest.raises(ValidationError):
        SourceIn(name="   ", url="https://example.com")


def test_mark_stale_when_last_check_is_older_than_three_intervals():
    from datetime import datetime, timedelta, timezone

    fresh = {
        "last_ts": datetime.now(timezone.utc) - timedelta(seconds=30),
        "interval_seconds": 60,
    }
    _mark_stale(fresh)
    assert fresh["is_stale"] is False

    stale = {
        "last_ts": datetime.now(timezone.utc) - timedelta(seconds=181),
        "interval_seconds": 60,
    }
    _mark_stale(stale)
    assert stale["is_stale"] is True

    pending = {"last_ts": None, "interval_seconds": 60}
    _mark_stale(pending)
    assert pending["is_stale"] is False


def test_api_key_disabled_when_unset(monkeypatch):
    monkeypatch.delenv("API_KEY", raising=False)
    require_api_key(None)


def test_api_key_required_when_set(monkeypatch):
    monkeypatch.setenv("API_KEY", "secret-test-key")
    require_api_key("secret-test-key")
    with pytest.raises(HTTPException) as missing:
        require_api_key(None)
    assert missing.value.status_code == 401
    with pytest.raises(HTTPException) as wrong:
        require_api_key("nope")
    assert wrong.value.status_code == 401


def test_api_key_accepts_non_ascii(monkeypatch):
    monkeypatch.setenv("API_KEY", "clave-ñ")
    require_api_key("clave-ñ")
    with pytest.raises(HTTPException) as wrong:
        require_api_key("otra")
    assert wrong.value.status_code == 401


def test_create_source_rejects_private_url_without_db(monkeypatch):
    monkeypatch.delenv("ALLOW_PRIVATE_URLS", raising=False)
    monkeypatch.delenv("API_KEY", raising=False)

    class DummyPool:
        def connection(self):
            raise AssertionError("no debería tocar la base")

    monkeypatch.setattr(main, "pool", DummyPool())
    body = SourceIn(name="local", url="http://127.0.0.1/health")
    with pytest.raises(HTTPException) as exc:
        create_source(body)
    assert exc.value.status_code == 400
    assert "privada" in exc.value.detail or "reservada" in exc.value.detail
