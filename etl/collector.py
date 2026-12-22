"""Colector: cada TICK_SECONDS busca las fuentes a las que ya les toca chequeo,
las comprueba en paralelo y guarda estado HTTP, TTFB y vencimiento del certificado."""
import logging
import os
import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import httpx
import psycopg
from apscheduler.schedulers.blocking import BlockingScheduler
from psycopg.rows import dict_row

from urls import UrlNotAllowed, database_url, pinned_request, resolve_connect_targets

DATABASE_URL = database_url()
TICK_SECONDS = int(os.getenv("TICK_SECONDS", "10"))
MAX_WORKERS = int(os.getenv("MAX_WORKERS", "16"))
SSL_TTL = 6 * 3600  # el certificado casi no cambia: se relee cada 6 h
SSL_FAIL_TTL = 15 * 60  # un fallo de lectura se reintenta antes
MAX_REDIRECTS = 5
USER_AGENT = "uptime-monitor/1.0"

log = logging.getLogger("collector")

DUE_SQL = """
SELECT s.id, s.url, s.expected_status, s.timeout_seconds
FROM sources s
WHERE s.active
  AND COALESCE((SELECT max(ts) FROM checks c WHERE c.source_id = s.id), 'epoch'::timestamptz)
      < now() - make_interval(secs => s.interval_seconds)
"""

INSERT_SQL = """
INSERT INTO checks (source_id, ts, status_code, ttfb_ms, is_up, error, ssl_expires_at)
VALUES (%(source_id)s, %(ts)s, %(status_code)s, %(ttfb_ms)s, %(is_up)s, %(error)s, %(ssl_expires_at)s)
ON CONFLICT DO NOTHING
"""

_ssl_cache: dict[str, tuple[float, datetime | None]] = {}


def clear_ssl_cache() -> None:
    _ssl_cache.clear()


def _ssl_cache_ttl(expires: datetime | None) -> float:
    return SSL_TTL if expires is not None else SSL_FAIL_TTL


def _attempt_timeout(deadline: float, attempts_left: int) -> float:
    """Reparte el tiempo restante para que un IP caído no agote el fallback."""
    remaining = deadline - time.perf_counter()
    if remaining <= 0:
        return 0.0
    if attempts_left <= 1:
        return remaining
    return remaining / attempts_left


def check_http(url: str, timeout: float) -> tuple[int | None, float | None, str | None]:
    """Devuelve (status, ttfb_ms, error). El TTFB se mide hasta recibir los headers
    e incluye DNS, conexión TCP y handshake TLS (y redirecciones, si las hay)."""
    start = time.perf_counter()
    deadline = start + timeout
    current = url
    last_error: Exception | None = None
    try:
        for _ in range(MAX_REDIRECTS + 1):
            hostname, ips, port = resolve_connect_targets(current)
            hop_done = False
            for index, ip in enumerate(ips):
                remaining = deadline - time.perf_counter()
                connect_timeout = _attempt_timeout(deadline, len(ips) - index)
                if remaining <= 0 or connect_timeout <= 0:
                    return None, None, "TimeoutException: timed out"
                pinned, extra_headers, extensions = pinned_request(
                    current, ip=ip, hostname=hostname, port=port
                )
                # Connect corto para poder probar otra IP; read usa el timeout configurado.
                try:
                    with httpx.Client(
                        timeout=httpx.Timeout(remaining, connect=connect_timeout),
                        follow_redirects=False,
                        headers={"User-Agent": USER_AGENT},
                        limits=httpx.Limits(max_keepalive_connections=0),
                    ) as client:
                        with client.stream("GET", pinned, headers=extra_headers, extensions=extensions) as resp:
                            if resp.is_redirect:
                                location = resp.headers.get("location")
                                if not location:
                                    return resp.status_code, (time.perf_counter() - start) * 1000, "Redirect without Location"
                                current = urljoin(current, location)
                                hop_done = True
                                break
                            ttfb = (time.perf_counter() - start) * 1000
                            return resp.status_code, ttfb, None
                except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                    last_error = exc
                    continue
            if hop_done:
                continue
            if last_error is not None:
                raise last_error
            return None, None, "sin respuesta"
        return None, None, "TooManyRedirects"
    except UrlNotAllowed as exc:
        return None, None, str(exc)[:300]
    except Exception as exc:
        # Incluye HTTPError, InvalidURL, timeout, DNS, TLS, etc.
        return None, None, f"{type(exc).__name__}: {exc}"[:300]


def ssl_expiry(url: str, timeout: float) -> datetime | None:
    parts = urlparse(url)
    if parts.scheme != "https" or not parts.hostname:
        return None
    host, port = parts.hostname, parts.port or 443
    key = f"{host}:{port}"
    cached = _ssl_cache.get(key)
    if cached and time.time() - cached[0] < _ssl_cache_ttl(cached[1]):
        return cached[1]

    expires = None
    try:
        hostname, ips, port = resolve_connect_targets(url)
        ctx = ssl.create_default_context()
        last_exc: Exception | None = None
        deadline = time.perf_counter() + timeout
        for index, ip in enumerate(ips):
            remaining = _attempt_timeout(deadline, len(ips) - index)
            if remaining <= 0:
                last_exc = TimeoutError("tls lookup timed out")
                break
            try:
                with socket.create_connection((ip, port), timeout=remaining) as sock:
                    with ctx.wrap_socket(sock, server_hostname=hostname) as tls:
                        cert = tls.getpeercert()
                expires = datetime.fromtimestamp(ssl.cert_time_to_seconds(cert["notAfter"]), tz=timezone.utc)
                last_exc = None
                break
            except (OSError, ssl.SSLError) as exc:
                last_exc = exc
        if expires is None and last_exc is not None:
            raise last_exc
    except (OSError, ssl.SSLError, KeyError, ValueError, UrlNotAllowed) as exc:
        log.warning("No se pudo leer el certificado de %s: %s", host, exc)
    _ssl_cache[key] = (time.time(), expires)
    return expires


def run_check(src: dict) -> dict:
    ts = datetime.now(timezone.utc)
    try:
        status, ttfb, error = check_http(src["url"], src["timeout_seconds"])
        log.info("%s -> %s %s", src["url"], status or "sin respuesta",
                 f"{ttfb:.0f} ms" if ttfb is not None else "")
        # Si no hubo respuesta HTTP, el host no fue alcanzable: no insistir con TLS.
        ssl_expires = ssl_expiry(src["url"], src["timeout_seconds"]) if status is not None else None
        return {
            "source_id": src["id"],
            "ts": ts,
            "status_code": status,
            "ttfb_ms": ttfb,
            "is_up": status == src["expected_status"],
            "error": error,
            "ssl_expires_at": ssl_expires,
        }
    except Exception as exc:
        log.exception("Fallo inesperado al chequear %s", src.get("url"))
        return {
            "source_id": src["id"],
            "ts": ts,
            "status_code": None,
            "ttfb_ms": None,
            "is_up": False,
            "error": f"{type(exc).__name__}: {exc}"[:300],
            "ssl_expires_at": None,
        }


def tick() -> None:
    try:
        with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
            due = conn.execute(DUE_SQL).fetchall()
            if not due:
                return
            with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
                results = list(pool.map(run_check, due))
            with conn.cursor() as cur:
                cur.executemany(INSERT_SQL, results)
    except Exception:
        log.exception("Error en el tick del colector")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_job(tick, "interval", seconds=TICK_SECONDS, max_instances=1, coalesce=True,
                      next_run_time=datetime.now(timezone.utc))
    log.info("Colector iniciado (tick cada %s s)", TICK_SECONDS)
    scheduler.start()
