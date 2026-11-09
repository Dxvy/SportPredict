import type { NextConfig } from "next";

// NEXT_STATIC_EXPORT=1  →  fully-static `out/` folder for Capacitor / Android.
// All other builds (Vercel, local dev) use the default Next.js server so that
// proxy.ts, API route handlers, and SSR continue to work.
const isStaticExport = process.env.NEXT_STATIC_EXPORT === "1";

const nextConfig: NextConfig = {
  ...(isStaticExport && {
    output: "export",
    images: { unoptimized: true },
    // Static export can't run proxy.ts or the server-side /auth/callback
    // route.ts. Only .tsx files are routes in this build, which leaves both
    // out: route guards run client-side (components/RequireSession.tsx) and
    // the native OAuth callback comes back through a deep link
    // (components/NativeAuthListener.tsx).
    pageExtensions: ["tsx"],
    // Emit /sports/index.html instead of /sports.html so Capacitor's local
    // server resolves every route (it serves a directory's index.html).
    trailingSlash: true,
  }),
};

export default nextConfig;
