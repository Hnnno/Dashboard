import { proxyToApi } from '@/lib/proxy';

export const dynamic = 'force-dynamic';

export async function GET(req: Request) {
  return proxyToApi(req, '/api/sources');
}

export async function POST(req: Request) {
  return proxyToApi(req, '/api/sources');
}
