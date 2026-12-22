-- Servicios a monitorear y su configuración
CREATE TABLE sources (
    id               SERIAL PRIMARY KEY,
    name             TEXT        NOT NULL,
    url              TEXT        NOT NULL UNIQUE,
    expected_status  INT         NOT NULL DEFAULT 200,
    interval_seconds INT         NOT NULL DEFAULT 60 CHECK (interval_seconds >= 15),
    timeout_seconds  INT         NOT NULL DEFAULT 10 CHECK (timeout_seconds BETWEEN 1 AND 60),
    active           BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Serie temporal: una fila por comprobación
CREATE TABLE checks (
    source_id      INT         NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    ts             TIMESTAMPTZ NOT NULL DEFAULT now(),
    status_code    INT,                 -- NULL si no hubo respuesta
    ttfb_ms        DOUBLE PRECISION,    -- NULL si no hubo respuesta
    is_up          BOOLEAN     NOT NULL,
    error          TEXT,
    ssl_expires_at TIMESTAMPTZ,         -- NULL en http:// o si no se pudo leer
    PRIMARY KEY (source_id, ts)
);
CREATE INDEX checks_ts_idx ON checks (ts DESC);

-- Reservadas para la etapa de auth y alertas (todavía sin uso)
CREATE TABLE users (
    id            SERIAL PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'viewer' CHECK (role IN ('admin', 'viewer')),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE alert_rules (
    id        SERIAL PRIMARY KEY,
    user_id   INT  NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    source_id INT  NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    kind      TEXT NOT NULL CHECK (kind IN ('down', 'latency', 'ssl_expiry')),
    threshold DOUBLE PRECISION,         -- ms para latency, días para ssl_expiry
    active    BOOLEAN NOT NULL DEFAULT TRUE
);
