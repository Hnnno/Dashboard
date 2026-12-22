import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

// Next carga .env desde web/; el setup documentado deja las claves en la raíz.
function loadRootEnv() {
  try {
    const text = readFileSync(resolve(process.cwd(), '..', '.env'), 'utf8');
    for (const raw of text.split('\n')) {
      const line = raw.trim();
      if (!line || line.startsWith('#')) continue;
      const eq = line.indexOf('=');
      if (eq <= 0) continue;
      const key = line.slice(0, eq).trim();
      let value = line.slice(eq + 1).trim();
      if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
        value = value.slice(1, -1);
      }
      if (process.env[key] === undefined) process.env[key] = value;
    }
  } catch {
    // Sin .env en la raíz: se usan las variables ya presentes en el proceso.
  }
}

loadRootEnv();

/** @type {import('next').NextConfig} */
const nextConfig = {
  // El navegador llama a /api/* en el mismo origen; Next lo reenvía a FastAPI (sin CORS).
  async rewrites() {
    const api = process.env.API_URL ?? 'http://localhost:8000';
    return [{ source: '/api/:path*', destination: `${api}/api/:path*` }];
  },
};
export default nextConfig;
