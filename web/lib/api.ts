export type Beat = { ts: string; is_up: boolean; ttfb_ms: number | null };

export type ServiceStatus = {
  id: number;
  name: string;
  url: string;
  expected_status: number;
  interval_seconds: number;
  last_ts: string | null;
  status_code: number | null;
  ttfb_ms: number | null;
  is_up: boolean | null;
  error: string | null;
  ssl_expires_at: string | null;
  uptime_pct: number | null;
  avg_ttfb_ms: number | null;
  is_stale: boolean;
  recent: Beat[];
};

export type Point = { ts: string; ttfb_ms: number | null; is_up: boolean; checks: number };

export type State = 'up' | 'slow' | 'down' | 'pending' | 'stale';

export const SLOW_MS = 800;
export const STALE_FACTOR = 3;

export const STATE_LABEL: Record<State, string> = {
  up: 'Operativo',
  slow: 'Lento',
  down: 'Caído',
  pending: 'Sin datos',
  stale: 'Sin datos recientes',
};

export function isStale(s: Pick<ServiceStatus, 'last_ts' | 'interval_seconds' | 'is_stale'>): boolean {
  if (s.is_stale) return true;
  if (!s.last_ts) return false;
  const ageMs = Date.now() - Date.parse(s.last_ts);
  return ageMs > STALE_FACTOR * s.interval_seconds * 1000;
}

export function stateOf(s: Pick<ServiceStatus, 'is_up' | 'ttfb_ms' | 'last_ts' | 'interval_seconds' | 'is_stale'>): State {
  if (isStale(s)) return 'stale';
  if (s.is_up === null) return 'pending';
  if (!s.is_up) return 'down';
  return (s.ttfb_ms ?? 0) > SLOW_MS ? 'slow' : 'up';
}

export async function fetcher<T>(url: string): Promise<T> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json() as Promise<T>;
}

export function daysUntil(iso: string | null): number | null {
  if (!iso) return null;
  return Math.floor((new Date(iso).getTime() - Date.now()) / 86_400_000);
}

export function certLabel(iso: string | null): { text: string; cls: string } {
  const d = daysUntil(iso);
  if (d === null) return { text: 'Sin datos', cls: 'muted' };
  if (d < 0) return { text: 'Vencido', cls: 'down' };
  if (d === 0) return { text: 'vence hoy', cls: 'slow' };
  return { text: `${d} ${d === 1 ? 'día' : 'días'}`, cls: d < 14 ? 'slow' : '' };
}
