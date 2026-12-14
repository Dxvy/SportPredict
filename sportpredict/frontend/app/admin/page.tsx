"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { AlertTriangle, CheckCircle2, Loader2, Play, RefreshCw, ShieldAlert, XCircle } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ThemeToggle } from "@/components/ThemeToggle";
import NavUser from "@/components/NavUser";
import RequireSession from "@/components/RequireSession";
import {
  fetchAdminOverview,
  fetchAdminStats,
  fetchIsAdmin,
  startAdminJob,
  type AdminOverview,
  type AdminStats,
  type QuotaEntry,
} from "@/lib/admin-api";
import { cn } from "@/lib/utils";

// ── Helpers ──────────────────────────────────────────────────────────────────

function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString("fr-FR", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

function formatPct(value: number | null | undefined): string {
  return value == null ? "—" : `${value.toFixed(1)} %`;
}

function StatusDot({ ok }: { ok: boolean }) {
  return ok ? (
    <CheckCircle2 className="h-4 w-4 shrink-0 text-green-600 dark:text-green-400" />
  ) : (
    <XCircle className="h-4 w-4 shrink-0 text-red-600 dark:text-red-400" />
  );
}

function StatTile({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="rounded-lg bg-muted px-3 py-3">
      <div className="text-xl font-bold tabular-nums text-foreground">{value}</div>
      <div className="text-xs text-muted-foreground">{label}</div>
      {hint && <div className="mt-0.5 text-[10px] text-muted-foreground">{hint}</div>}
    </div>
  );
}

function QuotaBar({ label, quota }: { label: string; quota: QuotaEntry }) {
  const pct = quota.budget > 0 ? Math.min(100, (quota.used / quota.budget) * 100) : 0;
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-xs">
        <span className="font-medium text-foreground">{label}</span>
        <span className="tabular-nums text-muted-foreground">
          {quota.used} / {quota.budget}
          {quota.remaining_upstream != null && ` · ${quota.remaining_upstream} restants (API)`}
        </span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-muted">
        <div
          className={cn("h-full rounded-full", pct >= 90 ? "bg-red-600" : pct >= 70 ? "bg-amber-500" : "bg-green-600")}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

// ── Sections ─────────────────────────────────────────────────────────────────

function HealthSection({ overview }: { overview: AdminOverview }) {
  const { model, jobs, fixtures_cache, scheduler } = overview;
  const nextRun = Object.fromEntries(scheduler.map((j) => [j.id, j.next_run_at]));
  const rows = [
    {
      label: "Modèle de prédiction",
      ok: model.model_used !== "rule_based",
      detail: model.model_used === "rule_based" ? "Repli sur les règles simples (modèle non chargé)" : model.model_used,
    },
    {
      label: "Rafraîchissement des matchs",
      ok: !jobs.fixtures_refresh.last_error && jobs.fixtures_refresh.last_run_at != null,
      detail: `${fixtures_cache.count} matchs · dernier ${formatDateTime(jobs.fixtures_refresh.last_run_at)} · prochain ${formatDateTime(nextRun.refresh_all_fixtures)}`,
      error: jobs.fixtures_refresh.last_error,
    },
    {
      label: "Calcul des prédictions",
      ok: !jobs.predictions_precompute.last_error && jobs.predictions_precompute.last_run_at != null,
      detail: `${jobs.predictions_precompute.predictions_written ?? 0} écrites · dernier ${formatDateTime(jobs.predictions_precompute.last_run_at)} · prochain ${formatDateTime(nextRun.precompute_predictions)}`,
      error: jobs.predictions_precompute.last_error,
    },
    {
      label: "Résolution des pronostics",
      ok: true,
      detail: `prochain passage ${formatDateTime(nextRun.resolve_predictions)}`,
    },
  ];
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Santé du système</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {rows.map((row) => (
          <div key={row.label} className="flex items-start gap-2">
            <StatusDot ok={row.ok} />
            <div className="min-w-0">
              <p className="text-sm font-medium text-foreground">{row.label}</p>
              <p className="text-xs text-muted-foreground">{row.detail}</p>
              {row.error && <p className="text-xs text-red-600 dark:text-red-400">{row.error}</p>}
            </div>
          </div>
        ))}
        <div className="flex flex-wrap gap-2 border-t border-border pt-3">
          {Object.entries(overview.config).map(([key, set]) => (
            <span
              key={key}
              className={cn(
                "rounded-full px-2 py-0.5 text-[10px] font-medium",
                set
                  ? "bg-green-500/10 text-green-600 dark:text-green-400"
                  : "bg-red-500/10 text-red-600 dark:text-red-400",
              )}
              title={set ? "Variable définie" : "Variable manquante"}
            >
              {key}
            </span>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}

function QuotasSection({ overview }: { overview: AdminOverview }) {
  const oddsErrors = Object.entries(overview.odds_cache).filter(([, e]) => e.last_error);
  const leagueErrors = Object.entries(overview.multisport.leagues).filter(([, e]) => e.last_error);
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Quotas API</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <QuotaBar label="The Odds API (mois)" quota={overview.quotas.odds_api} />
        {overview.multisport.enabled ? (
          Object.entries(overview.quotas.api_sports).map(([sport, quota]) => (
            <QuotaBar key={sport} label={`api-sports ${sport} (jour)`} quota={quota} />
          ))
        ) : (
          <p className="text-xs text-muted-foreground">Multisport en veille (MULTISPORT_ENABLED=false) : aucun appel api-sports.</p>
        )}
        {[...oddsErrors, ...leagueErrors].map(([key, entry]) => (
          <p key={key} className="flex items-start gap-1 text-xs text-amber-600 dark:text-amber-400">
            <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
            <span>
              {key} : {entry.last_error}
            </span>
          </p>
        ))}
      </CardContent>
    </Card>
  );
}

function JobsSection({ overview, onStart }: { overview: AdminOverview; onStart: (id: string) => void }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Actions</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2">
        {overview.manual_jobs.map((job) => (
          <div key={job.id} className="flex items-center justify-between gap-3 rounded-lg bg-muted/40 px-3 py-2">
            <div className="min-w-0">
              <p className="text-sm font-medium text-foreground">{job.label}</p>
              <p className="text-[11px] text-muted-foreground">
                {job.running
                  ? `En cours depuis ${formatDateTime(job.started_at)}`
                  : job.error
                    ? `Échec ${formatDateTime(job.finished_at)} : ${job.error}`
                    : job.finished_at
                      ? `Terminé ${formatDateTime(job.finished_at)}${job.result != null ? ` · résultat : ${String(job.result)}` : ""}`
                      : "Jamais lancé manuellement"}
              </p>
            </div>
            <button
              onClick={() => onStart(job.id)}
              disabled={job.running}
              className="flex h-8 shrink-0 items-center gap-1.5 rounded-lg bg-blue-600 px-3 text-xs font-medium text-white transition-colors hover:bg-blue-700 disabled:opacity-50"
            >
              {job.running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
              Lancer
            </button>
          </div>
        ))}
        <p className="text-[10px] text-muted-foreground">
          Les tâches tournent en arrière-plan et consomment les mêmes quotas que les passages automatiques.
        </p>
      </CardContent>
    </Card>
  );
}

function StatsSection({ stats }: { stats: AdminStats }) {
  const p = stats.predictions;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Statistiques</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
          <StatTile label="Utilisateurs" value={stats.users.total} hint={`+${stats.users.new_last_7d} cette semaine`} />
          <StatTile label="Actifs (7 j)" value={stats.users.active_last_7d} />
          <StatTile label="Pronostics" value={p.total} hint={`${p.last_7d} cette semaine · ${p.pending} en attente`} />
          <StatTile label="Réussite" value={formatPct(p.accuracy)} hint={`${p.correct} / ${p.resolved} résolus`} />
          <StatTile label="Grilles loto" value={stats.lottery_grids.total} />
          <StatTile label="Notifications push" value={stats.push_subscriptions.users} hint={`${stats.push_subscriptions.total} appareils`} />
          {Object.entries(stats.users.by_provider).map(([provider, count]) => (
            <StatTile key={provider} label={`Connexion ${provider}`} value={count} />
          ))}
        </div>
        <div>
          <p className="mb-2 text-xs font-medium text-muted-foreground">Réussite par niveau de confiance</p>
          <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
            {p.by_confidence.map((b) => (
              <StatTile key={b.label} label={`Confiance ${b.label}`} value={formatPct(b.accuracy)} hint={`${b.correct} / ${b.resolved}`} />
            ))}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

function UsersSection({ stats }: { stats: AdminStats }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Utilisateurs ({stats.user_list.length})</CardTitle>
      </CardHeader>
      <CardContent className="overflow-x-auto">
        <table className="w-full min-w-[640px] text-left text-xs">
          <thead className="text-muted-foreground">
            <tr className="border-b border-border">
              <th className="py-2 pr-3 font-medium">Email</th>
              <th className="py-2 pr-3 font-medium">Connexion</th>
              <th className="py-2 pr-3 font-medium">Inscrit</th>
              <th className="py-2 pr-3 font-medium">Dernière visite</th>
              <th className="py-2 pr-3 text-right font-medium">Pronostics</th>
              <th className="py-2 pr-3 text-right font-medium">Réussite</th>
              <th className="py-2 text-right font-medium">Grilles</th>
            </tr>
          </thead>
          <tbody>
            {stats.user_list.map((u) => (
              <tr key={u.id} className="border-b border-border/60 last:border-0">
                <td className="max-w-[220px] truncate py-2 pr-3 text-foreground">{u.email ?? "—"}</td>
                <td className="py-2 pr-3 text-muted-foreground">{u.provider ?? "—"}</td>
                <td className="py-2 pr-3 text-muted-foreground">{formatDateTime(u.created_at)}</td>
                <td className="py-2 pr-3 text-muted-foreground">{formatDateTime(u.last_sign_in_at)}</td>
                <td className="py-2 pr-3 text-right tabular-nums">{u.predictions}</td>
                <td className="py-2 pr-3 text-right tabular-nums">
                  {formatPct(u.accuracy)} <span className="text-muted-foreground">({u.correct}/{u.resolved})</span>
                </td>
                <td className="py-2 text-right tabular-nums">{u.grids}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </CardContent>
    </Card>
  );
}

// ── Page ─────────────────────────────────────────────────────────────────────

function AdminContent() {
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [stats, setStats] = useState<AdminStats | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const loadOverview = useCallback(async () => {
    try {
      setOverview(await fetchAdminOverview());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [o, s] = await Promise.all([fetchAdminOverview(), fetchAdminStats()]);
      setOverview(o);
      setStats(s);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchIsAdmin().then((ok) => {
      setAllowed(ok);
      if (ok) void loadAll();
    });
  }, [loadAll]);

  // Poll while a manual job runs so its outcome shows up without a reload.
  const anyRunning = overview?.manual_jobs.some((j) => j.running) ?? false;
  useEffect(() => {
    if (!anyRunning) return;
    const timer = setInterval(() => void loadOverview(), 5000);
    return () => clearInterval(timer);
  }, [anyRunning, loadOverview]);

  async function startJob(id: string) {
    try {
      await startAdminJob(id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
    await loadOverview();
  }

  if (allowed === false) {
    return (
      <div className="mx-auto flex max-w-md flex-col items-center gap-3 px-4 py-20 text-center">
        <ShieldAlert className="h-10 w-10 text-muted-foreground" />
        <h1 className="text-lg font-semibold text-foreground">Accès réservé</h1>
        <p className="text-sm text-muted-foreground">Ce compte n&apos;a pas les droits d&apos;administration.</p>
        <Link href="/sports" className="text-sm font-medium text-blue-600 hover:underline">
          Retour aux sports
        </Link>
      </div>
    );
  }

  return (
    <main className="mx-auto w-full max-w-6xl space-y-4 px-4 py-6 md:px-6">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-foreground">Administration</h1>
          {overview && (
            <p className="text-xs text-muted-foreground">Mis à jour {formatDateTime(overview.generated_at)}</p>
          )}
        </div>
        <button
          onClick={() => void loadAll()}
          disabled={loading || !allowed}
          className="flex h-8 items-center gap-1.5 rounded-lg border border-border px-3 text-xs font-medium text-foreground transition-colors hover:bg-muted disabled:opacity-50"
        >
          <RefreshCw className={cn("h-3.5 w-3.5", loading && "animate-spin")} />
          Actualiser
        </button>
      </div>

      {error && (
        <p className="rounded-lg bg-red-500/10 px-3 py-2 text-sm text-red-600 dark:text-red-400">{error}</p>
      )}

      {!overview ? (
        <div className="grid gap-4 md:grid-cols-2">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-48 rounded-xl" />
          ))}
        </div>
      ) : (
        <div className="grid items-start gap-4 md:grid-cols-2">
          <HealthSection overview={overview} />
          <JobsSection overview={overview} onStart={(id) => void startJob(id)} />
          <QuotasSection overview={overview} />
          {stats ? <StatsSection stats={stats} /> : <Skeleton className="h-48 rounded-xl" />}
        </div>
      )}

      {stats && <UsersSection stats={stats} />}
    </main>
  );
}

export default function AdminPage() {
  return (
    <RequireSession>
      <div className="min-h-screen bg-background">
        <header className="sticky top-0 z-30 border-b border-border bg-background">
          <div className="flex h-14 items-center justify-between px-4 md:px-6">
            <Link href="/" className="text-lg font-bold tracking-tight text-foreground">
              SportPredict
            </Link>
            <nav className="hidden items-center gap-6 text-sm md:flex">
              <Link href="/sports" className="text-muted-foreground transition-colors hover:text-foreground">
                Sports
              </Link>
              <Link href="/lottery" className="text-muted-foreground transition-colors hover:text-foreground">
                Lottery
              </Link>
              <Link href="/dashboard" className="text-muted-foreground transition-colors hover:text-foreground">
                Dashboard
              </Link>
              <span className="font-medium text-foreground">Admin</span>
            </nav>
            <div className="flex items-center gap-2">
              <NavUser />
              <ThemeToggle />
            </div>
          </div>
        </header>
        <AdminContent />
      </div>
    </RequireSession>
  );
}
