'use client';

import { useState } from 'react';
import useSWR from 'swr';
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { fetcher, type Point, type ServiceStatus } from '@/lib/api';

const RANGES = [
  { label: '1 hora', hours: 1 },
  { label: '24 horas', hours: 24 },
  { label: '7 días', hours: 168 },
];

export default function Detail({ service, onDelete }: { service: ServiceStatus; onDelete: () => void }) {
  const [hours, setHours] = useState(24);
  const { data, error, isLoading } = useSWR<Point[]>(`/api/sources/${service.id}/checks?hours=${hours}`, fetcher, {
    refreshInterval: 15_000,
  });

  const points = (data ?? []).map((p) => ({ ...p, t: Date.parse(p.ts) }));
  const outages = points.filter((p) => !p.is_up).slice(-80);
  const fmt = (t: number) =>
    new Date(t).toLocaleString(
      'es-AR',
      hours <= 24
        ? { hour: '2-digit', minute: '2-digit' }
        : { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' },
    );

  return (
    <div className="detail">
      <div className="detail-top">
        <p className="detail-meta">
          <a href={service.url} target="_blank" rel="noreferrer">{service.url}</a>
          <br />
          Espera HTTP {service.expected_status}, chequeo cada {service.interval_seconds} s.
          {service.avg_ttfb_ms !== null && ` TTFB promedio en 24 h: ${Math.round(service.avg_ttfb_ms)} ms.`}
        </p>
        <div className="ranges" role="group" aria-label="Rango de tiempo">
          {RANGES.map((r) => (
            <button key={r.hours} type="button" className={`btn${hours === r.hours ? ' on' : ''}`} aria-pressed={hours === r.hours} onClick={() => setHours(r.hours)}>
              {r.label}
            </button>
          ))}
        </div>
      </div>

      {service.error && <p className="error-line">Último error: {service.error}</p>}

      <div className="chart">
        {isLoading && !data ? (
          <p className="empty">Cargando comprobaciones…</p>
        ) : error && !data ? (
          <p className="empty">No se pudieron cargar las comprobaciones de este rango.</p>
        ) : points.length === 0 ? (
          <p className="empty">Todavía no hay comprobaciones en este rango.</p>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={points} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
              <CartesianGrid stroke="#C4CFD9" strokeDasharray="2 4" vertical={false} />
              <XAxis dataKey="t" type="number" scale="time" domain={['dataMin', 'dataMax']} tickFormatter={fmt} tick={{ fontSize: 12, fill: '#56677B' }} stroke="#C4CFD9" />
              <YAxis unit=" ms" width={64} tick={{ fontSize: 12, fill: '#56677B' }} stroke="#C4CFD9" />
              <Tooltip
                labelFormatter={(t) => fmt(Number(t))}
                formatter={(v) => [`${Math.round(Number(v))} ms`, 'TTFB'] as [string, string]}
              />
              {outages.map((p) => (
                <ReferenceLine key={p.t} x={p.t} stroke="#C62F3B" strokeWidth={2} />
              ))}
              <Line type="monotone" dataKey="ttfb_ms" stroke="#101B2D" strokeWidth={2} dot={false} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        )}
      </div>
      {error && data && <p className="legend">No se pudo actualizar el gráfico. Los puntos pueden estar desactualizados.</p>}
      <p className="legend">Las líneas rojas marcan intervalos con caídas.</p>

      <button type="button" className="btn danger" onClick={onDelete}>
        Dejar de monitorear
      </button>
    </div>
  );
}
