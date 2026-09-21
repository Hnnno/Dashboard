'use client';

import { useState } from 'react';
import useSWR from 'swr';
import AddSourceForm from '@/components/AddSourceForm';
import Detail from '@/components/Detail';
import HeartbeatStrip from '@/components/HeartbeatStrip';
import { daysUntil, fetcher, stateOf, STATE_LABEL, type ServiceStatus } from '@/lib/api';

function certLabel(iso: string | null) {
  const d = daysUntil(iso);
  if (d === null) return { text: 'Sin datos', cls: 'muted' };
  if (d < 0) return { text: 'Vencido', cls: 'down' };
  return { text: `${d} ${d === 1 ? 'día' : 'días'}`, cls: d < 14 ? 'slow' : '' };
}

function headline(list: ServiceStatus[]) {
  if (list.length === 0) return { text: 'Todavía no hay servicios', cls: '' };
  const states = list.map(stateOf);
  const down = states.filter((s) => s === 'down').length;
  const slow = states.filter((s) => s === 'slow').length;
  if (down) return { text: down === 1 ? '1 servicio caído' : `${down} servicios caídos`, cls: 'down' };
  if (slow) return { text: slow === 1 ? '1 servicio lento' : `${slow} servicios lentos`, cls: 'slow' };
  if (states.every((s) => s === 'pending')) return { text: 'Esperando la primera comprobación', cls: '' };
  return { text: 'Todos los servicios operativos', cls: 'up' };
}

export default function Page() {
  const { data, error, mutate } = useSWR<ServiceStatus[]>('/api/status', fetcher, { refreshInterval: 10_000 });
  const [selected, setSelected] = useState<number | null>(null);

  async function remove(id: number) {
    if (!window.confirm('¿Dejar de monitorear este servicio? Se borra también su historial.')) return;
    await fetch(`/api/sources/${id}`, { method: 'DELETE' });
    setSelected(null);
    mutate();
  }

  const head = headline(data ?? []);

  return (
    <main className="wrap">
      <header className="head">
        <h1 className={`headline ${head.cls}`}>{error ? 'Sin conexión con la API' : head.text}</h1>
        <AddSourceForm onAdded={() => mutate()} />
      </header>

      {error && <p className="notice">No se pudo leer /api/status. Verificá que la API esté corriendo en el puerto 8000.</p>}
      {!data && !error && <p className="notice">Cargando…</p>}

      {data && (
        <>
          <div className="cols" aria-hidden="true">
            <span>Servicio</span>
            <span>Últimas 48 comprobaciones</span>
            <span>TTFB</span>
            <span>Disponible 24 h</span>
            <span>Certificado</span>
          </div>
          <ul className="list">
            {data.map((s) => {
              const st = stateOf(s);
              const open = selected === s.id;
              const cert = certLabel(s.ssl_expires_at);
              return (
                <li key={s.id} className="item">
                  <button type="button" className={`row ${st}`} aria-expanded={open} onClick={() => setSelected(open ? null : s.id)}>
                    <span className="c-name">
                      <span className="name">{s.name}</span>
                      <span className={`state ${st}`}>
                        {STATE_LABEL[st]}
                        {st !== 'pending' && (s.status_code ? `, HTTP ${s.status_code}` : ', sin respuesta')}
                      </span>
                    </span>
                    <span className="c-strip">
                      <HeartbeatStrip beats={s.recent} />
                    </span>
                    <span>
                      <span className="num">{s.ttfb_ms === null ? '—' : Math.round(s.ttfb_ms)}</span>
                      <span className="sub">ms</span>
                    </span>
                    <span>
                      <span className="num">
                        {s.uptime_pct === null ? '—' : `${s.uptime_pct === 100 ? 100 : s.uptime_pct.toFixed(1)}%`}
                      </span>
                    </span>
                    <span>
                      <span className={`num ${cert.cls}`}>{cert.text}</span>
                    </span>
                  </button>
                  {open && <Detail service={s} onDelete={() => remove(s.id)} />}
                </li>
              );
            })}
          </ul>
        </>
      )}
    </main>
  );
}
