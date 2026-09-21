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
  recent: Beat[];
};

export type Point = { ts: string; ttfb_ms: number | null; is_up: boolean; checks: number };

export type State = 'up' | 'slow' | 'down' | 'pending';

export const SLOW_MS = 800;

export const STATE_LABEL: Record<State, string> = {
  up: 'Operativo',
  slow: 'Lento',
  down: 'Caído',
  pending: 'Sin datos',
};

export function stateOf(s: Pick<ServiceStatus, 'is_up' | 'ttfb_ms'>): State {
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
