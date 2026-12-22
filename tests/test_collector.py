import httpx
import pytest

import collector


SRC = {
    "id": 7,
    "url": "https://example.com",
    "expected_status": 200,
    "timeout_seconds": 5,
}


def test_check_http_records_invalid_url(monkeypatch):
    monkeypatch.setattr(collector, "resolve_connect_targets", lambda _url: ("example.com", ["1.1.1.1"], 80))
    monkeypatch.setattr(collector, "pinned_request", lambda url, ip=None, hostname=None, port=None: (url, {}, {}))
    status, ttfb, error = collector.check_http("http://example.com:abc", 1)
    assert status is None
    assert ttfb is None
    assert error is not None
    assert "InvalidURL" in error


def test_check_http_catches_unexpected_errors(monkeypatch):
    monkeypatch.setattr(collector, "resolve_connect_targets", lambda _url: ("example.com", ["1.1.1.1"], 443))
    monkeypatch.setattr(collector, "pinned_request", lambda url, ip=None, hostname=None, port=None: (url, {}, {}))

    class BoomClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def stream(self, *args, **kwargs):
            raise RuntimeError("socket exploded")

    monkeypatch.setattr(collector.httpx, "Client", BoomClient)
    status, ttfb, error = collector.check_http("https://example.com", 1)
    assert status is None
    assert "RuntimeError" in error


def test_run_check_isolates_unexpected_exception(monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("bad source")

    monkeypatch.setattr(collector, "check_http", boom)
    result = collector.run_check(SRC)
    assert result["source_id"] == 7
    assert result["is_up"] is False
    assert result["status_code"] is None
    assert "RuntimeError" in result["error"]
    assert result["ssl_expires_at"] is None


def test_run_check_skips_tls_when_http_did_not_reach_host(monkeypatch):
    monkeypatch.setattr(collector, "check_http", lambda *_a, **_k: (None, None, "ConnectError: timed out"))
    called = {"n": 0}

    def fake_ssl(*_a, **_k):
        called["n"] += 1
        return None

    monkeypatch.setattr(collector, "ssl_expiry", fake_ssl)
    result = collector.run_check(SRC)
    assert result["is_up"] is False
    assert called["n"] == 0


def test_run_check_reads_tls_when_http_got_a_response(monkeypatch):
    monkeypatch.setattr(collector, "check_http", lambda *_a, **_k: (503, 12.0, None))
    monkeypatch.setattr(collector, "ssl_expiry", lambda *_a, **_k: None)
    result = collector.run_check(SRC)
    assert result["status_code"] == 503
    assert result["is_up"] is False


def test_tick_logs_and_swallows_errors(monkeypatch, caplog):
    def boom(*_a, **_k):
        raise RuntimeError("db down")

    monkeypatch.setattr(collector.psycopg, "connect", boom)
    with caplog.at_level("ERROR"):
        collector.tick()
    assert "Error en el tick del colector" in caplog.text


def test_httpx_invalid_url_is_not_an_http_error():
    assert not issubclass(httpx.InvalidURL, httpx.HTTPError)


def test_attempt_timeout_leaves_budget_for_later_addresses(monkeypatch):
    monkeypatch.setattr(collector.time, "perf_counter", lambda: 100.0)
    assert collector._attempt_timeout(110.0, 2) == 5.0
    assert collector._attempt_timeout(110.0, 1) == 10.0
    assert collector._attempt_timeout(100.0, 2) == 0.0


def test_check_http_keeps_full_read_timeout_when_multiple_ips(monkeypatch):
    monkeypatch.setattr(collector.time, "perf_counter", lambda: 100.0)
    monkeypatch.setattr(collector, "resolve_connect_targets", lambda _url: ("example.com", ["1.1.1.1", "8.8.8.8"], 443))
    monkeypatch.setattr(
        collector,
        "pinned_request",
        lambda url, ip=None, hostname=None, port=None: (url, {}, {}),
    )
    seen: list[httpx.Timeout] = []

    class CaptureClient:
        def __init__(self, *args, timeout=None, **kwargs):
            seen.append(timeout)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def stream(self, *args, **kwargs):
            raise httpx.ConnectTimeout("blackhole")

    monkeypatch.setattr(collector.httpx, "Client", CaptureClient)
    status, _ttfb, error = collector.check_http("https://example.com", 10)
    assert status is None
    assert error is not None
    assert len(seen) == 2
    assert seen[0].connect == 5.0
    assert seen[0].read == 10.0
    assert seen[1].connect == 10.0
    assert seen[1].read == 10.0
