"""Colector: cada TICK_SECONDS busca las fuentes a las que ya les toca chequeo,
las comprueba en paralelo y guarda estado HTTP, TTFB y vencimiento del certificado."""
import logging
import os
import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx
import psycopg
from apscheduler.schedulers.blocking import BlockingScheduler
from psycopg.rows import dict_row

DATABASE_URL = os.environ["DATABASE_URL"]
TICK_SECONDS = int(os.getenv("TICK_SECONDS", "10"))
MAX_WORKERS = int(os.getenv("MAX_WORKERS", "16"))
SSL_TTL = 6 * 3600  # el certificado casi no cambia: se relee cada 6 h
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


def check_http(url: str, timeout: float) -> tuple[int | None, float | None, str | None]:
    """Devuelve (status, ttfb_ms, error). El TTFB se mide hasta recibir los headers
    e incluye DNS, conexión TCP y handshake TLS (y redirecciones, si las hay)."""
    start = time.perf_counter()
    try:
        # Cliente nuevo en cada chequeo: sin conexiones reutilizadas, la latencia es la real.
        with httpx.Client(timeout=timeout, follow_redirects=True,
                          headers={"User-Agent": USER_AGENT}) as client:
            with client.stream("GET", url) as resp:
                ttfb = (time.perf_counter() - start) * 1000
                return resp.status_code, ttfb, None
    except httpx.HTTPError as exc:
        return None, None, f"{type(exc).__name__}: {exc}"[:300]


def ssl_expiry(url: str, timeout: float) -> datetime | None:
    parts = urlparse(url)
    if parts.scheme != "https" or not parts.hostname:
        return None
    host, port = parts.hostname, parts.port or 443
    key = f"{host}:{port}"
    cached = _ssl_cache.get(key)
    if cached and time.time() - cached[0] < SSL_TTL:
        return cached[1]

    expires = None
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((host, port), timeout=timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls:
                cert = tls.getpeercert()
        expires = datetime.fromtimestamp(ssl.cert_time_to_seconds(cert["notAfter"]), tz=timezone.utc)
    except (OSError, ssl.SSLError, KeyError, ValueError) as exc:
        log.warning("No se pudo leer el certificado de %s: %s", host, exc)
    _ssl_cache[key] = (time.time(), expires)
    return expires


def run_check(src: dict) -> dict:
    ts = datetime.now(timezone.utc)
    status, ttfb, error = check_http(src["url"], src["timeout_seconds"])
    log.info("%s -> %s %s", src["url"], status or "sin respuesta",
             f"{ttfb:.0f} ms" if ttfb is not None else "")
    return {
        "source_id": src["id"],
        "ts": ts,
        "status_code": status,
        "ttfb_ms": ttfb,
        "is_up": status == src["expected_status"],
        "error": error,
        "ssl_expires_at": ssl_expiry(src["url"], src["timeout_seconds"]),
    }


def tick() -> None:
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        due = conn.execute(DUE_SQL).fetchall()
        if not due:
            return
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            results = list(pool.map(run_check, due))
        with conn.cursor() as cur:
            cur.executemany(INSERT_SQL, results)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_job(tick, "interval", seconds=TICK_SECONDS, max_instances=1, coalesce=True,
                      next_run_time=datetime.now(timezone.utc))
    log.info("Colector iniciado (tick cada %s s)", TICK_SECONDS)
    scheduler.start()
