"use client";

import { useEffect, useState } from "react";
import { sportsList } from "@/lib/constants";
import { fetchSportsAvailability } from "@/lib/public-api";

// One request per page load, shared by every component that asks.
let availabilityRequest: Promise<Record<string, boolean>> | null = null;

function loadAvailability(): Promise<Record<string, boolean>> {
  availabilityRequest ??= fetchSportsAvailability().catch(() => {
    availabilityRequest = null; // retry on the next mount
    return { football: true };
  });
  return availabilityRequest;
}

/**
 * Which sports are selectable. Tennis (comingSoon in sportsList) never is;
 * other sports follow the backend's data sources (ESPN_ENABLED / MULTISPORT_ENABLED)
 * (GET /api/public/sports), so enabling them needs no frontend redeploy.
 * Until the answer arrives, only football is available.
 */
export function useSportsAvailability(): (sportId: string) => boolean {
  const [availability, setAvailability] = useState<Record<string, boolean> | null>(null);

  useEffect(() => {
    let cancelled = false;
    loadAvailability().then((a) => { if (!cancelled) setAvailability(a); });
    return () => { cancelled = true; };
  }, []);

  return (sportId: string) => {
    const meta = sportsList.find((s) => s.id === sportId);
    if (!meta || "comingSoon" in meta) return false;
    if (availability === null) return sportId === "football";
    return availability[sportId] === true;
  };
}
