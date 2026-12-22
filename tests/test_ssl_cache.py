from datetime import datetime, timezone
from unittest.mock import MagicMock

import collector


def _https_cert(monkeypatch, not_after: str = "Jan  1 00:00:00 2030 GMT"):
    tls = MagicMock()
    tls.getpeercert.return_value = {"notAfter": not_after}
    tls.__enter__.return_value = tls
    tls.__exit__.return_value = False

    sock = MagicMock()
    sock.__enter__.return_value = sock
    sock.__exit__.return_value = False

    ctx = MagicMock()
    ctx.wrap_socket.return_value = tls

    monkeypatch.setattr(collector, "resolve_connect_targets", lambda _url: ("example.com", ["1.1.1.1"], 443))
    monkeypatch.setattr(collector.ssl, "create_default_context", lambda: ctx)
    create = MagicMock(return_value=sock)
    monkeypatch.setattr(collector.socket, "create_connection", create)
    return create


def test_ssl_success_is_cached_for_full_ttl(monkeypatch):
    collector.clear_ssl_cache()
    create = _https_cert(monkeypatch)
    now = {"t": 1_000.0}
    monkeypatch.setattr(collector.time, "time", lambda: now["t"])

    first = collector.ssl_expiry("https://example.com", 5)
    second = collector.ssl_expiry("https://example.com", 5)
    assert first == datetime(2030, 1, 1, tzinfo=timezone.utc)
    assert second == first
    assert create.call_count == 1

    now["t"] += collector.SSL_FAIL_TTL + 1
    collector.ssl_expiry("https://example.com", 5)
    assert create.call_count == 1

    now["t"] += collector.SSL_TTL
    collector.ssl_expiry("https://example.com", 5)
    assert create.call_count == 2


def test_ssl_failure_uses_short_negative_ttl(monkeypatch):
    collector.clear_ssl_cache()
    monkeypatch.setattr(collector, "resolve_connect_targets", lambda _url: ("example.com", ["1.1.1.1"], 443))
    create = MagicMock(side_effect=OSError("tls down"))
    monkeypatch.setattr(collector.socket, "create_connection", create)
    now = {"t": 5_000.0}
    monkeypatch.setattr(collector.time, "time", lambda: now["t"])

    assert collector.ssl_expiry("https://example.com", 5) is None
    assert collector.ssl_expiry("https://example.com", 5) is None
    assert create.call_count == 1

    now["t"] += collector.SSL_FAIL_TTL - 1
    assert collector.ssl_expiry("https://example.com", 5) is None
    assert create.call_count == 1

    now["t"] += 2
    assert collector.ssl_expiry("https://example.com", 5) is None
    assert create.call_count == 2


def test_http_url_skips_tls_lookup(monkeypatch):
    collector.clear_ssl_cache()
    create = MagicMock()
    monkeypatch.setattr(collector.socket, "create_connection", create)
    assert collector.ssl_expiry("http://example.com", 5) is None
    create.assert_not_called()
