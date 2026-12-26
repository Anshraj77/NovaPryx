import type { NextConfig } from "next";

function getApiOrigin(): string {
  const configuredOrigin = process.env.NOVAPRYX_API_ORIGIN;
  if (process.env.VERCEL !== "1") {
    return configuredOrigin ?? "http://127.0.0.1:8000";
  }

  const origin = URL.parse(configuredOrigin ?? "");
  if (origin?.protocol !== "https:" || (configuredOrigin !== origin.origin && configuredOrigin !== `${origin.origin}/`)) {
    throw new Error("Set NOVAPRYX_API_ORIGIN to the HTTPS origin of the hosted FastAPI service.");
  }
  return origin.origin;
}

const apiOrigin = getApiOrigin();

const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  turbopack: { root: process.cwd() },
  async rewrites() {
    return [
      { source: "/api/v1/:path*", destination: `${apiOrigin}/api/v1/:path*` },
    ];
  },
  async headers() {
    return [{
      source: "/:path*",
      headers: [
        { key: "Referrer-Policy", value: "no-referrer" },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "X-Frame-Options", value: "DENY" },
      ],
    }];
  },
};

export default config;
