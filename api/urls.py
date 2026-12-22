"""Normalización de URLs y protección SSRF para alta y chequeo de fuentes."""
from __future__ import annotations

import ipaddress
import os
import socket
from urllib.parse import quote, urlparse, urlunparse

ALLOWED_SCHEMES = {"http", "https"}


class UrlNotAllowed(ValueError):
    """La URL apunta a un destino no permitido."""


def allow_private_urls() -> bool:
    return os.getenv("ALLOW_PRIVATE_URLS", "").strip().lower() in {"1", "true", "yes", "on"}


def database_url() -> str:
    """DSN explícito, o uno armado con credenciales escapadas para URI."""
    explicit = os.getenv("DATABASE_URL")
    if explicit:
        return explicit
    user = quote(os.getenv("POSTGRES_USER", "uptime"), safe="")
    password = quote(os.getenv("POSTGRES_PASSWORD", "uptime"), safe="")
    host = os.getenv("PGHOST") or os.getenv("POSTGRES_HOST") or "localhost"
    port = os.getenv("PGPORT", "5432")
    dbname = quote(os.getenv("POSTGRES_DB", "uptime"), safe="")
    return f"postgresql://{user}:{password}@{host}:{port}/{dbname}"


def ascii_hostname(hostname: str) -> str:
    """Host en ASCII: IPs sin cambio, nombres Unicode a IDNA/punycode."""
    try:
        ipaddress.ip_address(hostname)
        return hostname
    except ValueError:
        return hostname.encode("idna").decode("ascii")


def _host_for_netloc(hostname: str) -> str:
    try:
        if ipaddress.ip_address(hostname).version == 6:
            return f"[{hostname}]"
    except ValueError:
        pass
    return hostname


def normalize_url(url: str) -> str:
    """Forma canónica para guardar y comparar: esquema/host en minúsculas,
    sin puerto por defecto y sin barra final en el origen (https://example.com)."""
    raw = url.strip()
    parts = urlparse(raw)
    scheme = (parts.scheme or "").lower()
    hostname = (parts.hostname or "").lower()
    if not scheme or not hostname:
        return raw
    hostname = ascii_hostname(hostname)

    default_port = 443 if scheme == "https" else 80 if scheme == "http" else None
    port = parts.port
    host = _host_for_netloc(hostname)
    if port and port != default_port:
        netloc = f"{host}:{port}"
    else:
        netloc = host

    if parts.username:
        userinfo = parts.username
        if parts.password is not None:
            userinfo += f":{parts.password}"
        netloc = f"{userinfo}@{netloc}"

    path = parts.path or ""
    if path == "/":
        path = ""

    return urlunparse((scheme, netloc, path, "", parts.query, ""))


def same_monitor_url(left: str, right: str) -> bool:
    return normalize_url(left) == normalize_url(right)


def _as_ip(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    ip = ipaddress.ip_address(value)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def is_blocked_ip(value: str) -> bool:
    """True para loopback, privadas, link-local, reservadas, multicast y no globales."""
    return not _as_ip(value).is_global


def resolve_host_ips(hostname: str) -> list[str]:
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise UrlNotAllowed(f"No se pudo resolver el host: {hostname}") from exc
    ips: list[str] = []
    for info in infos:
        ip = info[4][0]
        if ip not in ips:
            ips.append(ip)
    if not ips:
        raise UrlNotAllowed(f"No se pudo resolver el host: {hostname}")
    return ips


def assert_url_allowed(url: str) -> None:
    """Rechaza esquemas raros y, salvo ALLOW_PRIVATE_URLS, destinos no públicos."""
    parts = urlparse(url)
    scheme = (parts.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise UrlNotAllowed("Solo se permiten URLs http:// o https://")
    hostname = parts.hostname
    if not hostname:
        raise UrlNotAllowed("URL sin host")
    if allow_private_urls():
        return

    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        literal = None
    if literal is not None:
        if is_blocked_ip(str(literal)):
            raise UrlNotAllowed("La URL apunta a una dirección privada o reservada")
        return

    if hostname.lower() in {"localhost", "localhost.localdomain"}:
        raise UrlNotAllowed("La URL apunta a una dirección privada o reservada")

    for ip in resolve_host_ips(hostname):
        if is_blocked_ip(ip):
            raise UrlNotAllowed("La URL apunta a una dirección privada o reservada")


def resolve_connect_targets(url: str) -> tuple[str, list[str], int]:
    """Resuelve y valida el destino; devuelve (hostname ASCII, IPs, puerto)."""
    parts = urlparse(url)
    scheme = (parts.scheme or "").lower()
    hostname = parts.hostname
    if scheme not in ALLOWED_SCHEMES or not hostname:
        raise UrlNotAllowed("Solo se permiten URLs http:// o https://")
    hostname = ascii_hostname(hostname)
    port = parts.port or (443 if scheme == "https" else 80)

    if allow_private_urls():
        try:
            ipaddress.ip_address(hostname)
            return hostname, [hostname], port
        except ValueError:
            return hostname, resolve_host_ips(hostname), port

    assert_url_allowed(url)
    try:
        ipaddress.ip_address(hostname)
        return hostname, [hostname], port
    except ValueError:
        ips = resolve_host_ips(hostname)
        for ip in ips:
            if is_blocked_ip(ip):
                raise UrlNotAllowed("La URL apunta a una dirección privada o reservada")
        return hostname, ips, port


def resolve_connect_target(url: str) -> tuple[str, str, int]:
    """Compatibilidad: primera IP resuelta."""
    hostname, ips, port = resolve_connect_targets(url)
    return hostname, ips[0], port


def pinned_request(
    url: str,
    ip: str | None = None,
    hostname: str | None = None,
    port: int | None = None,
) -> tuple[str, dict[str, str], dict[str, str]]:
    """URL con la IP ya resuelta, más Host/SNI del nombre original en ASCII.

    Si el caller ya resolvió el destino, reutiliza esa IP y no vuelve a
    consultar DNS: un cambio normal de respuesta no debe marcar el host caído.
    """
    if ip is None or hostname is None or port is None:
        hostname, ips, port = resolve_connect_targets(url)
        ip = ip or ips[0]
        if ip not in ips:
            raise UrlNotAllowed("La IP no pertenece al destino resuelto")
    elif not allow_private_urls() and is_blocked_ip(ip):
        raise UrlNotAllowed("La URL apunta a una dirección privada o reservada")

    parts = urlparse(url)
    scheme = (parts.scheme or "").lower()
    ip_host = _host_for_netloc(ip)
    default_port = 443 if scheme == "https" else 80
    netloc = ip_host if port == default_port else f"{ip_host}:{port}"
    if parts.username:
        userinfo = parts.username
        if parts.password is not None:
            userinfo += f":{parts.password}"
        netloc = f"{userinfo}@{netloc}"
    path = parts.path or "/"
    pinned = urlunparse((scheme, netloc, path, "", parts.query, ""))

    header_host = _host_for_netloc(hostname)
    if parts.port and parts.port != default_port:
        header_host = f"{header_host}:{parts.port}"
    headers = {"Host": header_host}
    extensions = {"sni_hostname": hostname} if scheme == "https" else {}
    return pinned, headers, extensions
