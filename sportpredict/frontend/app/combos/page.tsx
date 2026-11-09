"use client";

import { useState } from "react";
import Link from "next/link";
import { Lock, RefreshCw, Sparkles } from "lucide-react";
import NavUser from "@/components/NavUser";
import { ThemeToggle } from "@/components/ThemeToggle";
import GuestBanner from "@/components/guest/GuestBanner";
import { LOCKED_MESSAGE, LoginHint } from "@/components/guest/Locked";
import { Card, CardContent } from "@/components/ui/card";
import { sportsList } from "@/lib/constants";
import { formatKickoff, formatOdds } from "@/lib/format";
import {
  fetchCombos,
  type Combo,
  type ComboSport,
  type CombosResponse,
  type RiskLevel,
} from "@/lib/multisport-api";
import { useSessionStatus } from "@/lib/useSessionStatus";
import { useSportsAvailability } from "@/lib/useSportsAvailability";
import { cn } from "@/lib/utils";

// Sports offered in combos (tennis and baseball are out of scope).
const COMBO_SPORTS: ComboSport[] = [
  "football", "basketball", "hockey", "rugby", "american-football", "volleyball", "handball",
];

const SPORT_META = Object.fromEntries(sportsList.map((s) => [s.id, s]));

// Same accent palette as the dashboard's stat cards (green / amber / red).
const RISK_STYLES: Record<RiskLevel, { label: string; active: string; badge: string }> = {
  low: {
    label: "Faible",
    active: "bg-green-600 text-white",
    badge: "bg-green-500/10 text-green-600 dark:text-green-400",
  },
  medium: {
    label: "Moyen",
    active: "bg-amber-500 text-white",
    badge: "bg-amber-500/10 text-amber-600 dark:text-amber-400",
  },
  high: {
    label: "Élevé",
    active: "bg-red-600 text-white",
    badge: "bg-red-500/10 text-red-600 dark:text-red-400",
  },
};

function ComboCard({ combo, index }: { combo: Combo; index: number }) {
  const risk = RISK_STYLES[combo.risk_label];
  return (
    <Card>
      <CardContent className="space-y-3 p-4">
        <div className="flex items-center justify-between gap-2">
          <span className="text-sm font-semibold text-foreground">Combiné #{index + 1}</span>
          <span className={cn("rounded-full px-2 py-0.5 text-xs font-semibold tabular-nums", risk.badge)}>
            {(combo.combined_probability * 100).toFixed(1)}% · risque {risk.label.toLowerCase()}
          </span>
        </div>

        <ul className="divide-y divide-border rounded-lg bg-muted/40">
          {combo.legs.map((leg) => (
            <li key={`${leg.match_label}-${leg.pick}`} className="flex items-center gap-2 px-3 py-2">
              <span className="text-base leading-none">{SPORT_META[leg.sport]?.icon ?? "🏅"}</span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-xs font-medium text-foreground">{leg.match_label}</p>
                <p className="truncate text-[10px] text-muted-foreground">
                  {leg.league} · {formatKickoff(leg.kickoff)}
                </p>
              </div>
              <div className="shrink-0 text-right">
                <p className="text-xs font-semibold text-foreground">{leg.pick_label}</p>
                <p className="text-[10px] tabular-nums text-muted-foreground">
                  {Math.round(leg.model_prob * 100)}% · cote {formatOdds(leg.odds)}
                </p>
              </div>
            </li>
          ))}
        </ul>

        <div className="grid grid-cols-2 gap-2 text-center">
          <div className="rounded-lg bg-muted px-2 py-2">
            <div className="text-sm font-bold tabular-nums text-foreground">{formatOdds(combo.combined_odds)}</div>
            <div className="text-[10px] text-muted-foreground">Cote totale</div>
          </div>
          <div className="rounded-lg bg-muted px-2 py-2">
            <div className="text-sm font-bold tabular-nums text-foreground">
              {combo.potential_payout != null ? `${combo.potential_payout.toFixed(2)} €` : "—"}
            </div>
            <div className="text-[10px] text-muted-foreground">Gain potentiel</div>
          </div>
        </div>
        {combo.combined_odds == null && (
          <p className="text-[10px] text-muted-foreground">
            Cote totale indisponible : au moins une sélection n&apos;a pas de cote bookmaker (ex. rugby).
          </p>
        )}
      </CardContent>
    </Card>
  );
}

export default function CombosPage() {
  const session = useSessionStatus();
  const locked = session !== "user";

  const [sports, setSports] = useState<ComboSport[]>(["football"]);
  // Unavailable sports ("bientôt") stay visible but can't be selected.
  const isAvailable = useSportsAvailability();
  const isComingSoon = (sport: ComboSport) => !isAvailable(sport);
  const [risk, setRisk] = useState<RiskLevel>("low");
  const [numLegs, setNumLegs] = useState(3);
  const [stake, setStake] = useState(10);
  const [result, setResult] = useState<CombosResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);

  function toggleSport(sport: ComboSport) {
    setSports((prev) =>
      prev.includes(sport) ? (prev.length > 1 ? prev.filter((s) => s !== sport) : prev) : [...prev, sport],
    );
  }

  async function generate(regenerate: boolean) {
    if (locked) return;
    setLoading(true);
    setError(false);
    try {
      setResult(
        await fetchCombos({
          sports,
          risk,
          numLegs,
          stake,
          seed: regenerate ? Math.floor(Math.random() * 1_000_000) : undefined,
        }),
      );
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-background">
      <header className="flex h-14 items-center justify-between border-b border-border px-4">
        <div className="flex items-center gap-5">
          <Link href="/" className="text-lg font-bold tracking-tight text-foreground">
            SportPredict
          </Link>
          <nav className="hidden items-center gap-5 text-sm md:flex">
            <Link href="/sports" className="text-muted-foreground transition-colors hover:text-foreground">
              Sports
            </Link>
            <span className="font-medium text-foreground">Combinés IA</span>
          </nav>
        </div>
        <div className="flex items-center gap-2">
          <NavUser />
          <ThemeToggle />
        </div>
      </header>

      {session === "guest" && <GuestBanner next="/combos" />}

      <main className="mx-auto max-w-5xl space-y-5 px-4 py-6">
        <div>
          <h1 className="flex items-center gap-2 text-xl font-bold text-foreground">
            <Sparkles className="h-5 w-5 text-blue-600" /> Combinés IA
            {locked && session !== "loading" && <Lock className="h-4 w-4 text-muted-foreground" aria-label="Verrouillé" />}
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Des combinés construits à partir de nos prédictions, selon le niveau de risque choisi.
          </p>
        </div>

        {/* Controls: visible to everyone, disabled for guests */}
        <Card className={cn(locked && "opacity-60")}>
          <CardContent className="space-y-5 p-4">
            <fieldset disabled={locked} className="space-y-5">
              <div>
                <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-muted-foreground">Sports</p>
                <div className="flex flex-wrap gap-2">
                  {COMBO_SPORTS.map((s) => (
                    <button
                      key={s}
                      type="button"
                      onClick={() => toggleSport(s)}
                      disabled={isComingSoon(s)}
                      title={isComingSoon(s) ? "Bientôt disponible" : undefined}
                      aria-pressed={sports.includes(s)}
                      className={cn(
                        "flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium transition-colors",
                        sports.includes(s) ? "bg-blue-600 text-white" : "bg-muted text-muted-foreground hover:text-foreground",
                        "disabled:cursor-not-allowed disabled:opacity-40",
                      )}
                    >
                      <span>{SPORT_META[s]?.icon}</span> {SPORT_META[s]?.label ?? s}
                      {isComingSoon(s) && <span className="text-[9px] uppercase">bientôt</span>}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-muted-foreground">Risque</p>
                <div className="grid grid-cols-3 gap-2">
                  {(Object.keys(RISK_STYLES) as RiskLevel[]).map((r) => (
                    <button
                      key={r}
                      type="button"
                      onClick={() => setRisk(r)}
                      aria-pressed={risk === r}
                      className={cn(
                        "rounded-lg py-2 text-sm font-semibold transition-colors disabled:cursor-not-allowed",
                        risk === r ? RISK_STYLES[r].active : RISK_STYLES[r].badge,
                      )}
                    >
                      {RISK_STYLES[r].label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="grid gap-5 sm:grid-cols-2">
                <label className="block">
                  <span className="mb-2 flex justify-between text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                    Sélections <span className="tabular-nums text-foreground">{numLegs}</span>
                  </span>
                  <input
                    type="range"
                    min={2}
                    max={8}
                    value={numLegs}
                    onChange={(e) => setNumLegs(Number(e.target.value))}
                    className="w-full accent-blue-600 disabled:cursor-not-allowed"
                  />
                </label>
                <label className="block">
                  <span className="mb-2 block text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                    Mise (€)
                  </span>
                  <input
                    type="number"
                    min={1}
                    max={10000}
                    value={stake}
                    onChange={(e) => setStake(Math.max(1, Number(e.target.value) || 1))}
                    className="w-full rounded-lg border border-border bg-background px-3 py-1.5 text-sm text-foreground disabled:cursor-not-allowed"
                  />
                </label>
              </div>
            </fieldset>

            {locked ? (
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled
                  title={LOCKED_MESSAGE}
                  className="flex cursor-not-allowed items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white opacity-60"
                >
                  <Lock className="h-3.5 w-3.5" /> Générer
                </button>
                <LoginHint next="/combos" className="text-xs" />
              </div>
            ) : (
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => generate(false)}
                  disabled={loading}
                  className="flex items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-blue-700 disabled:opacity-60"
                >
                  <Sparkles className="h-3.5 w-3.5" /> {loading ? "Génération…" : "Générer"}
                </button>
                {result && (
                  <button
                    type="button"
                    onClick={() => generate(true)}
                    disabled={loading}
                    className="flex items-center gap-1.5 rounded-xl bg-muted px-4 py-2 text-sm font-medium text-muted-foreground transition-colors hover:text-foreground disabled:opacity-60"
                  >
                    <RefreshCw className={cn("h-3.5 w-3.5", loading && "animate-spin")} /> Régénérer
                  </button>
                )}
              </div>
            )}
          </CardContent>
        </Card>

        {!locked && error && (
          <p className="text-sm text-red-600 dark:text-red-400">Impossible de générer les combinés. Réessaie plus tard.</p>
        )}

        {!locked && result && (
          result.combos.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              Pas assez de matchs à venir ({result.candidate_legs} sélections possibles) pour composer un combiné de{" "}
              {result.num_legs} sélections. Essaie moins de sélections ou plus de sports.
            </p>
          ) : (
            <>
              {!result.combos[0].matches_target_risk && (
                <p className="text-xs text-muted-foreground">
                  Aucun combiné ne correspond exactement au risque « {RISK_STYLES[result.risk].label} » : voici les plus proches.
                </p>
              )}
              <div className="grid gap-4 md:grid-cols-2">
                {result.combos.map((c, i) => <ComboCard key={i} combo={c} index={i} />)}
              </div>
              <p className="text-[10px] text-muted-foreground">
                Probabilité combinée = produit des probabilités de chaque sélection (hypothèse d&apos;indépendance) :
                estimation indicative, pas une garantie.
              </p>
            </>
          )
        )}
      </main>
    </div>
  );
}
