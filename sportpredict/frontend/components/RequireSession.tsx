"use client";

import { useEffect } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useSessionStatus } from "@/lib/useSessionStatus";

/**
 * Client-side route guard for pages that need a logged-in user.
 *
 * On the web, proxy.ts already redirects guests server-side; this covers the
 * static Capacitor (Android) build, where proxy.ts doesn't run. Children are
 * only mounted once a session is confirmed, so their effects never call
 * protected backend endpoints without a token.
 */
export default function RequireSession({ children }: { children: React.ReactNode }) {
  const status = useSessionStatus();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (status === "guest") {
      router.replace(`/auth?next=${encodeURIComponent(pathname)}`);
    }
  }, [status, router, pathname]);

  if (status !== "user") {
    return <div className="min-h-screen bg-background" aria-busy="true" />;
  }
  return <>{children}</>;
}
