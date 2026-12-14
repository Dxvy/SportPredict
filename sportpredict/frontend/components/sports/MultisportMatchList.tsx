"use client";

import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import ConfidenceFilter, { ConfidenceEmptyState, meetsConfidence } from "@/components/sports/ConfidenceFilter";
import LeagueChips from "@/components/sports/LeagueChips";
import { DRAW_SPORTS } from "@/lib/constants";
import { formatKickoff, formatOdds } from "@/lib/format";
import { fetchMultisportPredictions, type MultisportPrediction, type Outcome } from "@/lib/multisport-api";
import { cn } from "@/lib/utils";

const OUTCOME_LABELS: Record<Outcome, string> = { HOME: "Home", DRAW: "Draw", AWAY: "Away" };

function PredictionCard({ p }: { p: MultisportPrediction }) {
  // Only rugby and handball have a draw; the others are 2-way (OT included).
  const outcomes: Outcome[] = DRAW_SPORTS.has(p.sport) ? ["HOME", "DRAW", "AWAY"] : ["HOME", "AWAY"];
  const probs: Record<Outcome, number> = { HOME: p.home_prob, DRAW: p.draw_prob, AWAY: p.away_prob };

  return (
    <Card className={cn("transition-all duration-200 hover:shadow-md", p.is_value_bet && "ring-2 ring-purple-400/40")}>
      <CardContent className="space-y-3 p-4">
        <div className="flex items-start justify-between gap-2">
          <span className="text-xs font-medium text-muted-foreground">{p.league}</span>
          <div className="flex shrink-0 items-center gap-1.5">
            {p.is_value_bet && (
              <Badge className="h-4 border-0 bg-purple-600 px-1.5 text-[10px] font-semibold text-white">VALUE BET</Badge>
            )}
            <span className="text-xs text-muted-foreground">{formatKickoff(p.date)}</span>
          </div>
        </div>

        <div className="grid grid-cols-[1fr_32px_1fr] items-center gap-1">
          <p className="truncate text-center text-sm font-semibold text-foreground">{p.home_team}</p>
          <div className="text-center text-xs font-light text-muted-foreground">VS</div>
          <p className="truncate text-center text-sm font-semibold text-foreground">{p.away_team}</p>
        </div>

        <div className={outcomes.length === 3 ? "grid grid-cols-3 gap-1.5" : "grid grid-cols-2 gap-1.5"}>
          {outcomes.map((o) => (
            <div
              key={o}
              className={cn(
                "rounded-lg px-2 py-2 text-center",
                p.prediction === o ? "bg-blue-600 text-white" : "bg-muted text-muted-foreground",
              )}
            >
              <div className="text-sm font-bold tabular-nums">{Math.round(probs[o])}%</div>
              <div className="mt-0.5 text-[10px] font-medium">{OUTCOME_LABELS[o]}</div>
            </div>
          ))}
        </div>

        <div className="flex items-center justify-between text-[10px] text-muted-foreground">
          <span>
            Cote du pronostic : <span className="font-semibold tabular-nums">{formatOdds(p.bookmaker_odds)}</span>
          </span>
          <span title="Pas de modèle ML entraîné pour ce sport : classement Elo de la saison">
            Modèle à règles (Elo){p.is_low_quality ? " · peu de données" : ""}
          </span>
        </div>
      </CardContent>
    </Card>
  );
}

/**
 * Logged-in view for basketball, hockey, rugby and baseball. Mount with
 * key={sport} so the league filter resets when the sport changes.
 */
export default function MultisportMatchList({
  sport,
  minConfidence,
  onMinConfidenceChange,
}: {
  sport: string;
  /** Minimum confidence (%) a prediction needs to be shown; 0 = all. */
  minConfidence: number;
  onMinConfidenceChange: (min: number) => void;
}) {
  const [league, setLeague] = useState<string | null>(null);
  // Result tagged with the request it answers; "loading" = no result for the current request yet.
  const [result, setResult] = useState<{ key: string; items: MultisportPrediction[]; error: boolean } | null>(null);
  const requestKey = `${sport}|${league ?? ""}`;

  useEffect(() => {
    let cancelled = false;
    fetchMultisportPredictions(sport, league)
      .then((items) => { if (!cancelled) setResult({ key: requestKey, items, error: false }); })
      .catch(() => { if (!cancelled) setResult({ key: requestKey, items: [], error: true }); });
    return () => { cancelled = true; };
  }, [sport, league, requestKey]);

  const loading = result?.key !== requestKey;
  const items = result?.items ?? [];
  const error = result?.error ?? false;
  const visible = items.filter((p) => meetsConfidence(p.confidence, minConfidence));

  return (
    <>
      <LeagueChips sport={sport} active={league} onSelect={setLeague} />
      <ConfidenceFilter
        value={minConfidence}
        onChange={onMinConfidenceChange}
        shown={loading || error ? undefined : visible.length}
        total={loading || error ? undefined : items.length}
      />
      {loading ? (
        <div className="grid grid-cols-1 gap-4 p-4 sm:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-40 rounded-xl" />)}
        </div>
      ) : error ? (
        <div className="flex h-64 flex-col items-center justify-center gap-2 text-muted-foreground">
          <span className="text-3xl">⚠️</span>
          <p className="text-sm">Couldn&apos;t load matches. Please try again later.</p>
        </div>
      ) : items.length === 0 ? (
        <div className="flex h-64 flex-col items-center justify-center gap-2 text-muted-foreground">
          <span className="text-3xl">📭</span>
          <p className="text-sm">No upcoming matches in the next 7 days.</p>
        </div>
      ) : visible.length === 0 ? (
        <ConfidenceEmptyState min={minConfidence} onReset={() => onMinConfidenceChange(0)} />
      ) : (
        <div className="grid grid-cols-1 gap-4 p-4 sm:grid-cols-2 xl:grid-cols-3">
          {visible.map((p) => <PredictionCard key={`${p.sport}-${p.fixture_id}`} p={p} />)}
        </div>
      )}
    </>
  );
}
