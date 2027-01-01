import pytest
from fastapi import HTTPException
from pydantic import ValidationError

# main crea el pool al importar; conftest ya definió DATABASE_URL.
import main
from main import SourceIn, _mark_stale, create_source, require_api_key, source_checks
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


class _FakeResult:
    def __init__(self, row=None, rows=None):
        self._row = row
        self._rows = [] if rows is None else rows

    def fetchone(self):
        return self._row

    def fetchall(self):
        return self._rows


class _FakeConn:
    def __init__(self, exists, series):
        self.exists = exists
        self.series = series
        self.queries = []

    def execute(self, sql, params=None):
        self.queries.append((sql, params))
        if "FROM sources" in sql:
            return _FakeResult(row=(1,) if self.exists else None)
        return _FakeResult(rows=self.series)


class _FakePool:
    def __init__(self, conn):
        self.conn = conn
        self.connections = 0

    def connection(self):
        self.connections += 1
        conn = self.conn

        class _CM:
            def __enter__(self_inner):
                return conn

            def __exit__(self_inner, *args):
                return False

        return _CM()


def test_source_checks_404_when_source_missing(monkeypatch):
    conn = _FakeConn(exists=False, series=[{"ts": "should-not-run"}])
    pool = _FakePool(conn)
    monkeypatch.setattr(main, "pool", pool)

    with pytest.raises(HTTPException) as exc:
        source_checks(999, hours=24)

    assert exc.value.status_code == 404
    assert exc.value.detail == "Fuente no encontrada"
    assert pool.connections == 1
    assert len(conn.queries) == 1
    assert "FROM sources" in conn.queries[0][0]
    assert conn.queries[0][1] == (999,)


def test_source_checks_returns_series_for_existing_source(monkeypatch):
    series = [{"ts": "2026-01-01T00:00:00+00:00", "ttfb_ms": 42.0, "is_up": True, "checks": 3}]
    conn = _FakeConn(exists=True, series=series)
    pool = _FakePool(conn)
    monkeypatch.setattr(main, "pool", pool)

    assert source_checks(7, hours=24) == series
    assert pool.connections == 1
    assert len(conn.queries) == 2
    assert "FROM sources" in conn.queries[0][0]
    assert conn.queries[1][1]["id"] == 7


def test_source_checks_returns_empty_list_when_existing_source_has_no_checks(monkeypatch):
    conn = _FakeConn(exists=True, series=[])
    pool = _FakePool(conn)
    monkeypatch.setattr(main, "pool", pool)

    assert source_checks(7, hours=24) == []
    assert pool.connections == 1
    assert len(conn.queries) == 2
