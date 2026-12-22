import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


api_urls = _load("api_urls", ROOT / "api" / "urls.py")
etl_urls = _load("etl_urls", ROOT / "etl" / "urls.py")


@pytest.mark.parametrize("urls", [api_urls, etl_urls], ids=["api", "etl"])
def test_normalize_strips_origin_trailing_slash(urls):
    assert urls.normalize_url("https://example.com/") == "https://example.com"
    assert urls.normalize_url("https://example.com") == "https://example.com"
    assert urls.normalize_url("https://API.GitHub.com/") == "https://api.github.com"
    assert urls.normalize_url("https://www.python.org/") == "https://www.python.org"


@pytest.mark.parametrize("urls", [api_urls, etl_urls], ids=["api", "etl"])
def test_normalize_keeps_path_and_query(urls):
    assert urls.normalize_url("https://httpbin.org/status/503") == "https://httpbin.org/status/503"
    assert urls.normalize_url("https://example.com/health/") == "https://example.com/health/"
    assert urls.normalize_url("https://example.com:8443/x?ok=1") == "https://example.com:8443/x?ok=1"
    assert urls.normalize_url("https://example.com:443/x") == "https://example.com/x"


@pytest.mark.parametrize("urls", [api_urls, etl_urls], ids=["api", "etl"])
def test_normalize_keeps_ipv6_brackets(urls):
    assert urls.normalize_url("https://[2001:db8::1]/") == "https://[2001:db8::1]"
    assert urls.normalize_url("https://[2001:db8::1]:8443/health") == "https://[2001:db8::1]:8443/health"
    parsed_host = urls.normalize_url("http://[::1]/status")
    assert parsed_host == "http://[::1]/status"


@pytest.mark.parametrize("urls", [api_urls, etl_urls], ids=["api", "etl"])
def test_normalize_idna_encodes_unicode_hostname(urls):
    assert urls.normalize_url("https://exämple.com/") == "https://xn--exmple-cua.com"
    assert urls.ascii_hostname("münchen.de") == "xn--mnchen-3ya.de"


@pytest.mark.parametrize("urls", [api_urls, etl_urls], ids=["api", "etl"])
def test_same_monitor_url_treats_legacy_trailing_slash_as_duplicate(urls):
    assert urls.same_monitor_url("https://example.com", "https://example.com/")
    assert urls.same_monitor_url("https://API.GitHub.com/", "https://api.github.com")


@pytest.mark.parametrize("urls", [api_urls, etl_urls], ids=["api", "etl"])
def test_ssrf_blocks_private_and_loopback_literals(urls, monkeypatch):
    monkeypatch.delenv("ALLOW_PRIVATE_URLS", raising=False)
    for raw in (
        "http://127.0.0.1/health",
        "http://localhost/health",
        "http://10.0.0.8/",
        "http://192.168.1.10/status",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/",
        "http://0.0.0.0/",
    ):
        with pytest.raises(urls.UrlNotAllowed):
            urls.assert_url_allowed(urls.normalize_url(raw) if "://" in raw else raw)


@pytest.mark.parametrize("urls", [api_urls, etl_urls], ids=["api", "etl"])
def test_ssrf_allows_public_literal(urls, monkeypatch):
    monkeypatch.delenv("ALLOW_PRIVATE_URLS", raising=False)
    urls.assert_url_allowed("https://1.1.1.1/")


@pytest.mark.parametrize("urls", [api_urls, etl_urls], ids=["api", "etl"])
def test_ssrf_opt_in_allows_private(urls, monkeypatch):
    monkeypatch.setenv("ALLOW_PRIVATE_URLS", "true")
    urls.assert_url_allowed("http://127.0.0.1:8000/health")
    urls.assert_url_allowed("http://localhost:3000/")


@pytest.mark.parametrize("urls", [api_urls, etl_urls], ids=["api", "etl"])
def test_ssrf_blocks_hostname_resolving_to_private_ip(urls, monkeypatch):
    monkeypatch.delenv("ALLOW_PRIVATE_URLS", raising=False)

    def fake_getaddrinfo(host, _port):
        assert host == "internal.example"
        return [(0, 0, 0, "", ("10.1.2.3", 0))]

    monkeypatch.setattr(urls.socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(urls.UrlNotAllowed):
        urls.assert_url_allowed("https://internal.example/status")


@pytest.mark.parametrize("urls", [api_urls, etl_urls], ids=["api", "etl"])
def test_ssrf_allows_hostname_resolving_to_public_ip(urls, monkeypatch):
    monkeypatch.delenv("ALLOW_PRIVATE_URLS", raising=False)

    def fake_getaddrinfo(host, _port):
        return [(0, 0, 0, "", ("8.8.8.8", 0))]

    monkeypatch.setattr(urls.socket, "getaddrinfo", fake_getaddrinfo)
    urls.assert_url_allowed("https://public.example/status")


@pytest.mark.parametrize("urls", [api_urls, etl_urls], ids=["api", "etl"])
def test_ssrf_rejects_non_http_schemes(urls):
    with pytest.raises(urls.UrlNotAllowed):
        urls.assert_url_allowed("file:///etc/passwd")


@pytest.mark.parametrize("urls", [api_urls, etl_urls], ids=["api", "etl"])
def test_pinned_request_uses_resolved_ip(urls, monkeypatch):
    monkeypatch.delenv("ALLOW_PRIVATE_URLS", raising=False)

    def fake_getaddrinfo(host, _port):
        assert host == "public.example"
        return [(0, 0, 0, "", ("8.8.8.8", 0))]

    monkeypatch.setattr(urls.socket, "getaddrinfo", fake_getaddrinfo)
    pinned, headers, extensions = urls.pinned_request("https://public.example/status")
    assert pinned == "https://8.8.8.8/status"
    assert headers["Host"] == "public.example"
    assert extensions["sni_hostname"] == "public.example"


@pytest.mark.parametrize("urls", [api_urls, etl_urls], ids=["api", "etl"])
def test_resolve_connect_targets_returns_every_address(urls, monkeypatch):
    monkeypatch.delenv("ALLOW_PRIVATE_URLS", raising=False)

    def fake_getaddrinfo(host, _port):
        return [
            (0, 0, 0, "", ("8.8.8.8", 0)),
            (0, 0, 0, "", ("1.1.1.1", 0)),
        ]

    monkeypatch.setattr(urls.socket, "getaddrinfo", fake_getaddrinfo)
    hostname, ips, port = urls.resolve_connect_targets("https://public.example/status")
    assert hostname == "public.example"
    assert ips == ["8.8.8.8", "1.1.1.1"]
    assert port == 443
    pinned, headers, extensions = urls.pinned_request("https://exämple.com/status", ip="1.1.1.1")
    # chosen IP must belong to the resolved set; monkeypatch returns 8.8.8.8 and 1.1.1.1 for any host
    assert pinned == "https://1.1.1.1/status"
    assert headers["Host"] == "xn--exmple-cua.com"
    assert extensions["sni_hostname"] == "xn--exmple-cua.com"


@pytest.mark.parametrize("urls", [api_urls, etl_urls], ids=["api", "etl"])
def test_pinned_request_reuses_already_resolved_ip_without_dns(urls, monkeypatch):
    monkeypatch.delenv("ALLOW_PRIVATE_URLS", raising=False)

    def boom(*_a, **_k):
        raise AssertionError("no debería volver a resolver DNS")

    monkeypatch.setattr(urls.socket, "getaddrinfo", boom)
    pinned, headers, extensions = urls.pinned_request(
        "https://public.example/status",
        ip="8.8.8.8",
        hostname="public.example",
        port=443,
    )
    assert pinned == "https://8.8.8.8/status"
    assert headers["Host"] == "public.example"
    assert extensions["sni_hostname"] == "public.example"


@pytest.mark.parametrize("urls", [api_urls, etl_urls], ids=["api", "etl"])
def test_database_url_escapes_reserved_credentials(urls, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("POSTGRES_USER", "up@time")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p@ss/word")
    monkeypatch.setenv("POSTGRES_DB", "up/time")
    monkeypatch.setenv("PGHOST", "db")
    dsn = urls.database_url()
    assert dsn == "postgresql://up%40time:p%40ss%2Fword@db:5432/up%2Ftime"
