import type { NextConfig } from "next";

// A static export: the Python app serves it, so a laptop needs no Node to run Dwarpal.
const nextConfig: NextConfig = {
  output: "export",
  images: { unoptimized: true },
  ...(process.env.NODE_ENV === "development" && {
    async rewrites() {
      return [{ source: "/api/:path*", destination: "http://localhost:8787/api/:path*" }];
    },
  }),
};

export default nextConfig;
