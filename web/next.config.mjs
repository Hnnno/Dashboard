/** @type {import('next').NextConfig} */
const nextConfig = {
  // El navegador llama a /api/* en el mismo origen; Next lo reenvía a FastAPI (sin CORS).
  async rewrites() {
    const api = process.env.API_URL ?? 'http://localhost:8000';
    return [{ source: '/api/:path*', destination: `${api}/api/:path*` }];
  },
};
export default nextConfig;
