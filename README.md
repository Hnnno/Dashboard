# Uptime Monitor

Monitorea estado HTTP, latencia (TTFB) y vencimiento de certificados TLS.

    db/         PostgreSQL: esquema y datos de ejemplo
    etl/        Colector en Python (httpx + APScheduler)
    api/        API REST en FastAPI (docs en /docs)
    web/        Panel en Next.js + TypeScript + Recharts

## Uso

    docker compose up -d --build      # db + colector + api
    cd web && npm install && npm run dev

- Panel: http://localhost:3000
- API y documentación interactiva: http://localhost:8000/docs
- Logs del colector: `docker compose logs -f collector`

Los primeros datos aparecen a los pocos segundos. Se pueden agregar servicios desde
el panel o con `POST /api/sources`.

Copiá `.env.example` a `.env` si querés cambiar credenciales u opciones. Compose
usa valores de desarrollo (`uptime`/`uptime`) si no hay `.env`. Postgres queda
publicado solo en `127.0.0.1:5432`. Las credenciales con `@`, `/` u otros
caracteres reservados se escapan al armar el DSN.

## Seguridad

- Por defecto la API y el colector rechazan URLs cuyo host resuelve a loopback,
  redes privadas, link-local o rangos reservados (protección SSRF), también en
  redirecciones. Para probar servicios internos: `ALLOW_PRIVATE_URLS=true`.
- Si definís `API_KEY`, `POST /api/sources` y `DELETE /api/sources/{id}` piden el
  header `X-API-Key`. Sin esa variable las mutaciones siguen abiertas, como en
  desarrollo local. El panel de Next.js reenvía la misma `API_KEY`. Si arrancás
  Next desde `web/`, alcanza con el `.env` de la raíz: `next.config.mjs` lo lee.
- Las URLs se normalizan (origen sin barra final) para que
  `https://example.com` y `https://example.com/` no se dupliquen.

## Notas de diseño

- TTFB: tiempo hasta recibir los headers de la respuesta, incluyendo DNS, TCP y TLS.
  Cada chequeo abre una conexión nueva para que la medición sea comparable.
- Un chequeo cuenta como "caído" si el status no coincide con `expected_status`
  o si no hay respuesta (timeout, DNS, error TLS).
- Si el último chequeo tiene más de 3× `interval_seconds`, el panel marca el
  servicio como "sin datos recientes".
- El vencimiento del certificado se relee cada 6 h por host; un fallo de lectura
  se reintenta a los 15 min. No se consulta TLS si el HTTP no llegó al host.
- Las tablas `users` y `alert_rules` ya están en el esquema, pero todavía no las usa la API.
- `checks` crece sin límite: para producción conviene una política de retención
  o TimescaleDB.

## Tests

    pip install -r api/requirements.txt -r etl/requirements.txt -r requirements-dev.txt
    pytest
    cd web && npm install && npm run typecheck && npm run build
