const apiBase = () => process.env.API_URL ?? 'http://localhost:8000';

export async function proxyToApi(req: Request, path: string): Promise<Response> {
  const headers = new Headers();
  const contentType = req.headers.get('content-type');
  if (contentType) headers.set('content-type', contentType);
  const apiKey = process.env.API_KEY;
  if (apiKey) headers.set('x-api-key', apiKey);

  const init: RequestInit = { method: req.method, headers };
  if (req.method !== 'GET' && req.method !== 'HEAD' && req.method !== 'DELETE') {
    init.body = await req.text();
  }

  const res = await fetch(`${apiBase()}${path}`, init);
  const body = res.status === 204 ? null : await res.arrayBuffer();
  const out = new Headers();
  const resType = res.headers.get('content-type');
  if (resType) out.set('content-type', resType);
  return new Response(body, { status: res.status, headers: out });
}
