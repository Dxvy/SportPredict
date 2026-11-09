"use client";

import { useEffect, useState } from "react";
import { supabase } from "@/lib/supabase";

export type SessionStatus = "loading" | "guest" | "user";

/**
 * Client-side session state. Guests have no session at all (no anonymous
 * sign-in), so any session here is a real user. Also needed in the static
 * Capacitor build, where proxy.ts doesn't run.
 */
export function useSessionStatus(): SessionStatus {
  const [status, setStatus] = useState<SessionStatus>("loading");

  useEffect(() => {
    supabase.auth.getSession().then(({ data }) => {
      setStatus(data.session ? "user" : "guest");
    });
    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((_event, session) => {
      setStatus(session ? "user" : "guest");
    });
    return () => subscription.unsubscribe();
  }, []);

  return status;
}
