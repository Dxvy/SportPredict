"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { supabase } from "@/lib/supabase";
import { NATIVE_AUTH_CALLBACK, isNativeApp } from "@/lib/native";

/**
 * Native (Capacitor) replacement for app/auth/callback/route.ts, which needs
 * a server and isn't part of the static APK build.
 *
 * Google sign-in runs in the system browser (Google blocks OAuth inside
 * embedded WebViews); Supabase then redirects to the app's deep link
 * (NATIVE_AUTH_CALLBACK?code=...). This listener exchanges that PKCE code
 * for a session in the WebView — where the code verifier was stored when
 * the flow started — and continues to the requested page.
 */
export default function NativeAuthListener() {
  const router = useRouter();

  useEffect(() => {
    if (!isNativeApp()) return;

    let remove: (() => void) | undefined;
    let disposed = false;

    (async () => {
      const { App } = await import("@capacitor/app");
      const handle = await App.addListener("appUrlOpen", async ({ url }) => {
        if (!url.startsWith(NATIVE_AUTH_CALLBACK)) return;

        const params = new URL(url).searchParams;
        const code = params.get("code");
        // Only same-app paths: "/x" yes, "//host" or absolute URLs no.
        const requested = params.get("next") ?? "";
        const next = requested.startsWith("/") && !requested.startsWith("//") ? requested : "/sports";

        try {
          const { Browser } = await import("@capacitor/browser");
          await Browser.close(); // no-op where the platform can't close it
        } catch {
          // The custom tab may already be gone; nothing to do.
        }

        if (!code) {
          router.replace("/auth?error=no-code");
          return;
        }
        const { error } = await supabase.auth.exchangeCodeForSession(code);
        router.replace(error ? "/auth?error=auth-failed" : next);
      });
      if (disposed) handle.remove();
      else remove = () => handle.remove();
    })();

    return () => {
      disposed = true;
      remove?.();
    };
  }, [router]);

  return null;
}
