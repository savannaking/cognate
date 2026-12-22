import type { NextConfig } from "next";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants";

export default function config(phase: string): NextConfig {
  return {
    // proxy.ts says which requests are let in; no other site may show these pages inside its own.
    headers: async () => [{ source: "/:path*", headers: [
      { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
      { key: "X-Frame-Options", value: "DENY" },
    ] }],
    // With a proxy.ts, Next cuts what is uploaded off at 10 MB unless told otherwise.
    experimental: { proxyClientMaxBodySize: "4gb" },
    serverExternalPackages: ["postgres"],
    // The desktop app (../desktop) ships a server with only the packages it uses.
    ...(process.env.COGNATE_STANDALONE ? { output: "standalone" as const } : {}),
    // The hot-reloading dev server (start.ps1 -Dev / npm run dev) builds into its own folder,
    // so running it never breaks the production build that start.ps1 -NoBuild starts.
    distDir: phase === PHASE_DEVELOPMENT_SERVER ? ".next-dev" : ".next",
  };
}
