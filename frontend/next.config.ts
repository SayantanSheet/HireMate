import type { NextConfig } from "next";

// Deployment (e.g. Render): set BACKEND_URL to the API's public URL at BUILD time.
// The frontend server then forwards /api/* to the backend, so the browser only ever
// talks to the frontend's own origin. That keeps the SameSite=Lax login cookie
// first-party: the frontend and API live on different sites (*.onrender.com is a
// public suffix), and a Lax cookie is not sent on cross-site fetches.
//
// Local dev: leave BACKEND_URL unset; the browser calls NEXT_PUBLIC_API_URL
// (http://localhost:8000) directly, as before.
const backendUrl = process.env.BACKEND_URL?.trim().replace(/\/+$/, "");

if (!backendUrl && process.env.RENDER) {
  throw new Error("BACKEND_URL is not set: add the API's URL (https://<api>.onrender.com) in Render, then redeploy.");
}

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // These two are read again by `next start`, so they must not depend on BACKEND_URL
  // (which only has to exist at build time):
  // gzip would buffer the proxied Server-Sent Events (live agent timeline).
  compress: false,
  experimental: {
    // The default 30 s is shorter than a quiet stretch of an agent run (LLM calls).
    proxyTimeout: 300_000,
  },
  ...(backendUrl && {
    // Same-origin API calls: "/api/..." instead of an absolute backend URL.
    env: { NEXT_PUBLIC_API_URL: "" },
    async rewrites() {
      return [{ source: "/api/:path*", destination: `${backendUrl}/api/:path*` }];
    },
  }),
};

export default nextConfig;
