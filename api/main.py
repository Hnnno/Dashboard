import math
import os
from contextlib import asynccontextmanager

import psycopg.errors
from fastapi import FastAPI, HTTPException, Query
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field, HttpUrl

pool = ConnectionPool(os.environ["DATABASE_URL"], kwargs={"row_factory": dict_row}, open=False)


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


STATUS_SQL = """
SELECT s.id, s.name, s.url, s.expected_status, s.interval_seconds,
       last.ts AS last_ts, last.status_code, last.ttfb_ms, last.is_up, last.error,
       last.ssl_expires_at, agg.uptime_pct, agg.avg_ttfb_ms
FROM sources s
LEFT JOIN LATERAL (
    SELECT * FROM checks c WHERE c.source_id = s.id ORDER BY c.ts DESC LIMIT 1
) last ON TRUE
LEFT JOIN LATERAL (
    SELECT (100.0 * avg(is_up::int))::float8 AS uptime_pct, avg(ttfb_ms)::float8 AS avg_ttfb_ms
    FROM checks c WHERE c.source_id = s.id AND c.ts > now() - interval '24 hours'
) agg ON TRUE
WHERE s.active
ORDER BY s.name
"""

RECENT_SQL = """
SELECT source_id, ts, is_up, ttfb_ms FROM (
    SELECT source_id, ts, is_up, ttfb_ms,
           row_number() OVER (PARTITION BY source_id ORDER BY ts DESC) AS rn
    FROM checks WHERE ts > now() - interval '24 hours'
) t WHERE rn <= 48 ORDER BY source_id, ts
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


@app.get("/api/health")
def health():
    with pool.connection() as conn:
        conn.execute("SELECT 1")
    return {"ok": True}


@app.get("/api/sources")
def list_sources():
    with pool.connection() as conn:
        return conn.execute("SELECT * FROM sources ORDER BY name").fetchall()


@app.post("/api/sources", status_code=201)
def create_source(body: SourceIn):
    try:
        with pool.connection() as conn:
            return conn.execute(
                """INSERT INTO sources (name, url, expected_status, interval_seconds, timeout_seconds)
                   VALUES (%s, %s, %s, %s, %s) RETURNING *""",
                (body.name, str(body.url), body.expected_status, body.interval_seconds, body.timeout_seconds),
            ).fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "Esa URL ya está monitoreada")


@app.delete("/api/sources/{source_id}", status_code=204)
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
    return rows


@app.get("/api/sources/{source_id}/checks")
def source_checks(source_id: int, hours: int = Query(24, ge=1, le=720)):
    """Serie temporal agregada en ~300 puntos como máximo."""
    bucket = max(15, math.ceil(hours * 3600 / 300))
    with pool.connection() as conn:
        return conn.execute(SERIES_SQL, {"b": bucket, "id": source_id, "h": hours}).fetchall()
