// Guest-safe client: only calls the backend's unauthenticated /api/public
// router, which returns fixtures + bookmaker odds and never any prediction.

const BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export type PublicSport =
  | "football" | "basketball" | "baseball" | "hockey" | "rugby" | "american-football" | "volleyball" | "handball";

export interface PublicOdds {
  home: number | null;
  draw: number | null;
  away: number | null;
}

export interface PublicMatch {
  id: string;
  sport: PublicSport;
  league_id: string;
  league: string;
  home_team: string;
  away_team: string;
  date: string | null;
  status: string;
  odds: PublicOdds | null;
}

export interface PublicMatchesResponse {
  sport: PublicSport;
  league: string | null;
  matches: PublicMatch[];
  updated_at: string | null;
  odds_updated_at: string | null;
}

export interface PublicLeague {
  id: string;
  name: string;
  country: string;
}


export async function fetchPublicMatches(sport: PublicSport, league?: string | null): Promise<PublicMatchesResponse> {
  const params = new URLSearchParams({ sport });
  if (league) params.set("league", league);
  const res = await fetch(`${BASE}/api/public/matches?${params}`);
  if (!res.ok) throw new Error("Failed to fetch matches");
  return res.json();
}

/** Which sports currently serve data (backend ESPN_ENABLED / MULTISPORT_ENABLED). */
export async function fetchSportsAvailability(): Promise<Record<string, boolean>> {
  const res = await fetch(`${BASE}/api/public/sports`);
  if (!res.ok) throw new Error("Failed to fetch sports availability");
  return res.json();
}

export async function fetchPublicLeagues(): Promise<Record<string, PublicLeague[]>> {
  const res = await fetch(`${BASE}/api/public/leagues`);
  if (!res.ok) throw new Error("Failed to fetch leagues");
  return res.json();
}
