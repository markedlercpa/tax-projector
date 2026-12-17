/**
 * One public origin: the browser calls /api/*, which Next rewrites to the API service over
 * Render's private network. API_INTERNAL_URL is host:port from render.yaml.
 */
const apiHost = process.env.API_INTERNAL_URL || "localhost:8000";
const apiBase = apiHost.startsWith("http") ? apiHost : `http://${apiHost}`;

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiBase}/:path*` }];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        ],
      },
    ];
  },
};

export default nextConfig;
