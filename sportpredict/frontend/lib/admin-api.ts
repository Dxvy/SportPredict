import { authHeaders } from "./api";

const BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

// ── Types (mirror backend/routers/admin.py) ──────────────────────────────────

export interface ManualJob {
  id: string;
  label: string;
  running: boolean;
  started_at?: string | null;
  finished_at?: string | null;
  result?: unknown;
  error?: string | null;
}

export interface QuotaEntry {
  used: number;
  remaining_upstream: number | null;
  budget: number;
}

export interface CacheEntry {
  updated_at: string | null;
  last_error: string | null;
  games?: number;
  matches?: number;
}

export interface AdminOverview {
  generated_at: string;
  model: { model_used: string; model_path: string; model_file_exists: boolean };
  jobs: {
    fixtures_refresh: { last_run_at: string | null; fixture_count: number | null; last_error: string | null };
    predictions_precompute: { last_run_at: string | null; predictions_written: number | null; last_error: string | null };
  };
  scheduler: { id: string; next_run_at: string | null }[];
  manual_jobs: ManualJob[];
  fixtures_cache: { count: number; updated_at: string | null };
  quotas: { api_sports: Record<string, QuotaEntry>; odds_api: QuotaEntry };
  multisport: { enabled: boolean; leagues: Record<string, CacheEntry> };
  odds_cache: Record<string, CacheEntry>;
  config: Record<string, boolean>;
}

export interface ConfidenceBucket {
  label: string;
  resolved: number;
  correct: number;
  accuracy: number | null;
}

export interface AdminUser {
  id: string;
  email: string | null;
  provider: string | null;
  created_at: string | null;
  last_sign_in_at: string | null;
  predictions: number;
  resolved: number;
  correct: number;
  grids: number;
  accuracy: number | null;
}

export interface AdminStats {
  generated_at: string;
  users: { total: number; new_last_7d: number; active_last_7d: number; by_provider: Record<string, number> };
  predictions: {
    total: number;
    pending: number;
    resolved: number;
    correct: number;
    accuracy: number | null;
    last_7d: number;
    by_confidence: ConfidenceBucket[];
  };
  lottery_grids: { total: number };
  push_subscriptions: { total: number; users: number };
  user_list: AdminUser[];
}

// ── Calls ────────────────────────────────────────────────────────────────────

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}/api/admin${path}`, {
    ...init,
    headers: { ...(await authHeaders()), ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new Error(body?.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

/** Whether the signed-in user is an admin (false on any error, e.g. no session). */
export async function fetchIsAdmin(): Promise<boolean> {
  try {
    const data = await request<{ is_admin: boolean }>("/me");
    return data.is_admin === true;
  } catch {
    return false;
  }
}

export const fetchAdminOverview = () => request<AdminOverview>("/overview");
export const fetchAdminStats = () => request<AdminStats>("/stats");
export const startAdminJob = (job: string) => request<ManualJob>(`/jobs/${job}`, { method: "POST" });
