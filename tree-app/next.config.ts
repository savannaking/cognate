import type { NextConfig } from "next";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants";

export default function config(phase: string): NextConfig {
  return {
    serverExternalPackages: ["postgres"],
    // The desktop app (../desktop) ships a server with only the packages it uses.
    ...(process.env.COGNATE_STANDALONE ? { output: "standalone" as const } : {}),
    // The hot-reloading dev server (start.ps1 -Dev / npm run dev) builds into its own folder,
    // so running it never breaks the production build that start.ps1 -NoBuild starts.
    distDir: phase === PHASE_DEVELOPMENT_SERVER ? ".next-dev" : ".next",
  };
}
