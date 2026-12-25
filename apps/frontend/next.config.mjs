// The login calls go through this site (see lib/api.js), on to the real server.
const API = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");

/** @type {import('next').NextConfig} */
const nextConfig = {
  allowedDevOrigins: [
    "unsynchronously-uncustomary-agnes.ngrok-free.dev",
    "*.ngrok-free.dev",
    "*.ngrok-free.app",
    "localhost:3000",
  ],
  devIndicators: {
    buildActivity: false,
    appIsrStatus: false,
  },
  async redirects() {
    return [
      {
        source: "/buildup",
        destination: "/oianalytics/buildup",
        permanent: true,
      },
      {
        source: "/stock-oi",
        destination: "/oianalytics/stock-oi",
        permanent: true,
      },
    ];
  },
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${API}/api/:path*`,
      },
      {
        source: "/ws",
        destination: "http://127.0.0.1:8000/ws",
      },
    ];
  },
};

export default nextConfig;
