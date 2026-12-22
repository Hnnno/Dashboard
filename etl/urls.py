"""Normalización de URLs y protección SSRF para alta y chequeo de fuentes."""
from __future__ import annotations

import ipaddress
import os
import socket
from urllib.parse import urlparse, urlunparse

ALLOWED_SCHEMES = {"http", "https"}


class UrlNotAllowed(ValueError):
    """La URL apunta a un destino no permitido."""


def allow_private_urls() -> bool:
    return os.getenv("ALLOW_PRIVATE_URLS", "").strip().lower() in {"1", "true", "yes", "on"}


def normalize_url(url: str) -> str:
    """Forma canónica para guardar y comparar: esquema/host en minúsculas,
    sin puerto por defecto y sin barra final en el origen (https://example.com)."""
    raw = url.strip()
    parts = urlparse(raw)
    scheme = (parts.scheme or "").lower()
    hostname = (parts.hostname or "").lower()
    if not scheme or not hostname:
        return raw

    default_port = 443 if scheme == "https" else 80 if scheme == "http" else None
    port = parts.port
    if port and port != default_port:
        netloc = f"{hostname}:{port}"
    else:
        netloc = hostname

    if parts.username:
        userinfo = parts.username
        if parts.password is not None:
            userinfo += f":{parts.password}"
        netloc = f"{userinfo}@{netloc}"

    path = parts.path or ""
    if path == "/":
        path = ""

    return urlunparse((scheme, netloc, path, "", parts.query, ""))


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
