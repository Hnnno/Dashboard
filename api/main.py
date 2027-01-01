import math
import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import psycopg.errors
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field, HttpUrl, field_validator

from urls import UrlNotAllowed, assert_url_allowed, database_url, normalize_url, same_monitor_url

pool = ConnectionPool(database_url(), kwargs={"row_factory": dict_row}, open=False)

STALE_FACTOR = 3  # sin chequeo en 3× interval_seconds → datos viejos


@asynccontextmanager
async def lifespan(_: FastAPI):
    pool.open(wait=True, timeout=30)
    yield
    pool.close()


app = FastAPI(title="Uptime Monitor API", lifespan=lifespan)


class SourceIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    url: HttpUrl
    expected_status: int = Field(200, ge=100, le=599)
    interval_seconds: int = Field(60, ge=15, le=3600)
    timeout_seconds: int = Field(10, ge=1, le=60)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("El nombre no puede estar vacío")
        return stripped


def require_api_key(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
    """Protege mutaciones si API_KEY está definida; si no, el acceso queda abierto (dev local)."""
    expected = os.getenv("API_KEY") or ""
    if not expected:
        return
    provided = x_api_key or ""
    if not secrets.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(401, "API key inválida o ausente")


STATUS_SQL = """
SELECT s.id, s.name, s.url, s.expected_status, s.interval_seconds,
       last.ts AS last_ts, last.status_code, last.ttfb_ms, last.is_up, last.error,
       ssl.ssl_expires_at, agg.uptime_pct, agg.avg_ttfb_ms
FROM sources s
LEFT JOIN LATERAL (
    SELECT * FROM checks c WHERE c.source_id = s.id ORDER BY c.ts DESC LIMIT 1
) last ON TRUE
LEFT JOIN LATERAL (
    SELECT c.ssl_expires_at
    FROM checks c
    WHERE c.source_id = s.id AND c.ssl_expires_at IS NOT NULL
    ORDER BY c.ts DESC
    LIMIT 1
) ssl ON TRUE
LEFT JOIN LATERAL (
    SELECT (100.0 * avg(is_up::int))::float8 AS uptime_pct, avg(ttfb_ms)::float8 AS avg_ttfb_ms
    FROM checks c WHERE c.source_id = s.id AND c.ts > now() - interval '24 hours'
) agg ON TRUE
WHERE s.active
ORDER BY s.name
"""

RECENT_SQL = """
SELECT s.id AS source_id, recent.ts, recent.is_up, recent.ttfb_ms
FROM sources s
JOIN LATERAL (
    SELECT ts, is_up, ttfb_ms
    FROM checks c
    WHERE c.source_id = s.id
    ORDER BY ts DESC
    LIMIT 48
) recent ON TRUE
WHERE s.active
ORDER BY s.id, recent.ts
"""

SERIES_SQL = """
SELECT to_timestamp(floor(extract(epoch FROM ts) / %(b)s::int) * %(b)s::int) AS ts,
       avg(ttfb_ms)::float8 AS ttfb_ms,
       bool_and(is_up)      AS is_up,
       count(*)             AS checks
FROM checks
WHERE source_id = %(id)s AND ts > now() - make_interval(hours => %(h)s::int)
GROUP BY 1 ORDER BY 1
"""


def _mark_stale(row: dict) -> None:
    last_ts = row.get("last_ts")
    if last_ts is None:
        row["is_stale"] = False
        return
    if last_ts.tzinfo is None:
        last_ts = last_ts.replace(tzinfo=timezone.utc)
    age = (datetime.now(timezone.utc) - last_ts).total_seconds()
    row["is_stale"] = age > STALE_FACTOR * row["interval_seconds"]


@app.get("/api/health")
def health():
    with pool.connection() as conn:
        conn.execute("SELECT 1")
    return {"ok": True}


@app.get("/api/sources")
def list_sources():
    with pool.connection() as conn:
        return conn.execute("SELECT * FROM sources ORDER BY name").fetchall()


@app.post("/api/sources", status_code=201, dependencies=[Depends(require_api_key)])
def create_source(body: SourceIn):
    url = normalize_url(str(body.url))
    try:
        assert_url_allowed(url)
    except UrlNotAllowed as exc:
        raise HTTPException(400, str(exc)) from exc
    try:
        with pool.connection() as conn:
            existing = conn.execute("SELECT url FROM sources").fetchall()
            if any(same_monitor_url(row["url"], url) for row in existing):
                raise HTTPException(409, "Esa URL ya está monitoreada")
            return conn.execute(
                """INSERT INTO sources (name, url, expected_status, interval_seconds, timeout_seconds)
                   VALUES (%s, %s, %s, %s, %s) RETURNING *""",
                (body.name, url, body.expected_status, body.interval_seconds, body.timeout_seconds),
            ).fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "Esa URL ya está monitoreada")


@app.delete("/api/sources/{source_id}", status_code=204, dependencies=[Depends(require_api_key)])
def delete_source(source_id: int):
    with pool.connection() as conn:
        if conn.execute("DELETE FROM sources WHERE id = %s", (source_id,)).rowcount == 0:
            raise HTTPException(404, "Fuente no encontrada")


@app.get("/api/status")
def status():
    """Estado actual de cada servicio, con disponibilidad y latencia de las últimas 24 h."""
    with pool.connection() as conn:
        rows = conn.execute(STATUS_SQL).fetchall()
        beats = conn.execute(RECENT_SQL).fetchall()
    recent: dict[int, list] = {}
    for b in beats:
        recent.setdefault(b["source_id"], []).append(
            {"ts": b["ts"], "is_up": b["is_up"], "ttfb_ms": b["ttfb_ms"]}
        )
    for r in rows:
        r["recent"] = recent.get(r["id"], [])
        _mark_stale(r)
    return rows


@app.get("/api/sources/{source_id}/checks")
def source_checks(source_id: int, hours: int = Query(24, ge=1, le=720)):
    """Serie temporal agregada en ~300 puntos como máximo."""
    bucket = max(15, math.ceil(hours * 3600 / 300))
    with pool.connection() as conn:
        if conn.execute("SELECT 1 FROM sources WHERE id = %s", (source_id,)).fetchone() is None:
            raise HTTPException(404, "Fuente no encontrada")
        return conn.execute(SERIES_SQL, {"b": bucket, "id": source_id, "h": hours}).fetchall()
