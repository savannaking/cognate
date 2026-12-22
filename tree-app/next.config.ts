import type { NextConfig } from "next";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants";

export default function config(phase: string): NextConfig {
  return {
    serverExternalPackages: ["postgres"],
    // The hot-reloading dev server (start.ps1 -Dev / npm run dev) builds into its own folder,
    // so running it never breaks the production build that start.ps1 -NoBuild starts.
    distDir: phase === PHASE_DEVELOPMENT_SERVER ? ".next-dev" : ".next",
  };
}
