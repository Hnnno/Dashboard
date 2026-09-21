import { SLOW_MS, type Beat } from '@/lib/api';

// Una barra por comprobación: la altura indica la latencia y el color, el estado.
export default function HeartbeatStrip({ beats, slots = 48 }: { beats: Beat[]; slots?: number }) {
  const shown = beats.slice(-slots);
  const max = Math.max(500, ...shown.map((b) => b.ttfb_ms ?? 0));
  const padded: (Beat | null)[] = [...Array<null>(slots - shown.length).fill(null), ...shown];

  return (
    <span className="strip" role="img" aria-label={`Últimas ${shown.length} comprobaciones`}>
      {padded.map((b, i) => {
        if (!b) return <i key={i} className="tick empty" />;
        const ms = b.ttfb_ms ?? 0;
        const cls = !b.is_up ? 'down' : ms > SLOW_MS ? 'slow' : 'up';
        const height = b.is_up ? 25 + 75 * Math.min(ms / max, 1) : 100;
        const when = new Date(b.ts).toLocaleTimeString('es-AR');
        return (
          <i
            key={i}
            className={`tick ${cls}`}
            style={{ height: `${height}%` }}
            title={`${when}: ${b.is_up ? `${Math.round(ms)} ms` : 'caído'}`}
          />
        );
      })}
    </span>
  );
}
