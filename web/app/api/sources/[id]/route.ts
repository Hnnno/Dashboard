import { proxyToApi } from '@/lib/proxy';

export const dynamic = 'force-dynamic';

export async function DELETE(req: Request, { params }: { params: { id: string } }) {
  return proxyToApi(req, `/api/sources/${params.id}`);
}
