// Authenticated client for the multisport predictions and AI combos
// endpoints. Never call these without a session (they return 401).

import { authHeaders } from "./api";

const BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export type Outcome = "HOME" | "DRAW" | "AWAY";
export type RiskLevel = "low" | "medium" | "high";
export type ComboSport =
  | "football" | "basketball" | "hockey" | "rugby" | "american-football" | "volleyball" | "handball";

export interface MultisportPrediction {
  fixture_id: number | null;
  sport: string;
  league_id: number | null;
  league: string;
  date: string | null;
  home_team: string;
  away_team: string;
  home_prob: number;
  draw_prob: number;
  away_prob: number;
  prediction: Outcome;
  confidence: number;
  is_value_bet: boolean;
  bookmaker_odds: number | null;
  edge: number | null;
  model_used: string;
  is_low_quality: boolean;
  home_form: string;
  away_form: string;
}

export interface ComboLeg {
  sport: ComboSport;
  league: string;
  match_label: string;
  kickoff: string | null;
  pick: Outcome;
  pick_label: string;
  model_prob: number;
  odds: number | null;
  edge: number | null;
}

export interface Combo {
  legs: ComboLeg[];
  combined_probability: number;
  combined_odds: number | null;
  risk_label: RiskLevel;
  matches_target_risk: boolean;
  potential_payout: number | null;
}

export interface CombosResponse {
  risk: RiskLevel;
  num_legs: number;
  stake: number;
  sports: ComboSport[];
  candidate_legs: number;
  combos: Combo[];
}

export async function fetchMultisportPredictions(
  sport: string,
  leagueId?: string | null,
): Promise<MultisportPrediction[]> {
  const params = new URLSearchParams();
  if (leagueId) params.set("league_id", leagueId);
  const res = await fetch(`${BASE}/api/multisport/${sport}/predictions?${params}`, {
    headers: await authHeaders(),
  });
  if (!res.ok) throw new Error("Failed to fetch predictions");
  return res.json();
}

export async function fetchCombos(opts: {
  sports: ComboSport[];
  risk: RiskLevel;
  numLegs: number;
  stake: number;
  nextDays?: number;
  seed?: number;
}): Promise<CombosResponse> {
  const params = new URLSearchParams({
    sports: opts.sports.join(","),
    risk: opts.risk,
    num_legs: String(opts.numLegs),
    stake: String(opts.stake),
    next_days: String(opts.nextDays ?? 7),
  });
  if (opts.seed !== undefined) params.set("seed", String(opts.seed));
  const res = await fetch(`${BASE}/api/combos?${params}`, { headers: await authHeaders() });
  if (!res.ok) throw new Error("Failed to build combos");
  return res.json();
}
