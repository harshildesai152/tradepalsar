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
        destination: "http://127.0.0.1:8000/api/:path*",
      },
      {
        source: "/ws",
        destination: "http://127.0.0.1:8000/ws",
      },
    ];
  },
};

export default nextConfig;
