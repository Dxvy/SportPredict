"use client";

import { useEffect, useState, type ReactNode } from "react";
import MatchCard from "@/components/sports/MatchCard";
import ConfidenceFilter, { ConfidenceEmptyState, meetsConfidence } from "@/components/sports/ConfidenceFilter";
import { Skeleton } from "@/components/ui/skeleton";
import { fetchAllFixtures, fetchUpcomingFixtures } from "@/lib/api";
import { fetchPredictionsByFixtureIds } from "@/lib/supabase";
import type { Match } from "@/lib/types";

/**
 * Join precomputed predictions (from Supabase, keyed by fixture id) onto the
 * fixture list fetched from the backend. Fixtures without a fresh prediction
 * keep their zeroed-out defaults, which MatchCard renders as
 * "Prediction not yet available".
 */
async function withPredictions(fixtures: Match[]): Promise<Match[]> {
  const ids = fixtures
    .map((m) => Number(m.id))
    .filter((id) => Number.isFinite(id));

  const predictions = await fetchPredictionsByFixtureIds(ids);
  if (predictions.size === 0) return fixtures;

  return fixtures.map((match) => {
    const pred = predictions.get(match.id);
    if (!pred) return match;
    return {
      ...match,
      homeProb: Math.round(pred.home_prob),
      drawProb: Math.round(pred.draw_prob),
      awayProb: Math.round(pred.away_prob),
      prediction: pred.prediction,
      confidence: pred.confidence,
      isValueBet: pred.is_value_bet,
      homeForm: pred.home_form,
      awayForm: pred.away_form,
      isLowQuality: pred.is_low_quality,
    };
  });
}

interface MatchListProps {
  sport: string;
  leagueId: string | null;
  /** Minimum confidence (%) a prediction needs to be shown; 0 = all. */
  minConfidence: number;
  onMinConfidenceChange: (min: number) => void;
}

function MatchCardSkeleton() {
  return (
    <div className="rounded-xl ring-1 ring-foreground/10 bg-card p-4 space-y-3">
      <div className="flex justify-between">
        <Skeleton className="h-3 w-16" />
        <Skeleton className="h-3 w-20" />
      </div>
      <div className="grid grid-cols-3 gap-2 items-center">
        <div className="space-y-1.5 flex flex-col items-center">
          <Skeleton className="h-4 w-24" />
          <Skeleton className="h-2 w-16" />
        </div>
        <Skeleton className="h-3 w-6 mx-auto" />
        <div className="space-y-1.5 flex flex-col items-center">
          <Skeleton className="h-4 w-24" />
          <Skeleton className="h-2 w-16" />
        </div>
      </div>
      <div className="grid grid-cols-3 gap-1.5">
        <Skeleton className="h-12 rounded-lg" />
        <Skeleton className="h-12 rounded-lg" />
        <Skeleton className="h-12 rounded-lg" />
      </div>
      <Skeleton className="h-3 w-full" />
    </div>
  );
}

export default function MatchList({ sport, leagueId, minConfidence, onMinConfidenceChange }: MatchListProps) {
  const [matches, setMatches] = useState<Match[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);

  useEffect(() => {
    if (sport !== "football") {
      setMatches([]);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setError(false);

    const request = leagueId ? fetchUpcomingFixtures(leagueId) : fetchAllFixtures();

    request
      .then(async (fixtures) => {
        if (cancelled) return fixtures;
        // Predictions are a best-effort enrichment — if Supabase is briefly
        // unavailable, still show fixtures with "not yet available" cards
        // rather than turning the whole list into an error state.
        try {
          return await withPredictions(fixtures);
        } catch {
          return fixtures;
        }
      })
      .then((data) => { if (!cancelled) setMatches(data); })
      .catch(() => { if (!cancelled) { setMatches([]); setError(true); } })
      .finally(() => { if (!cancelled) setLoading(false); });

    return () => { cancelled = true; };
  }, [sport, leagueId]);

  if (sport !== "football") {
    return (
      <div className="flex h-64 flex-col items-center justify-center gap-2 text-muted-foreground">
        <span className="text-3xl">🚧</span>
        <p className="text-sm">
          {sport.charAt(0).toUpperCase() + sport.slice(1)} predictions coming soon.
        </p>
      </div>
    );
  }

  const visible = matches.filter((m) => meetsConfidence(m.confidence, minConfidence));
  const filter = (
    <ConfidenceFilter
      value={minConfidence}
      onChange={onMinConfidenceChange}
      shown={loading || error ? undefined : visible.length}
      total={loading || error ? undefined : matches.length}
    />
  );

  let content: ReactNode;
  if (loading) {
    content = (
      <div className="grid grid-cols-1 gap-4 p-4 sm:grid-cols-2 xl:grid-cols-3">
        {Array.from({ length: 6 }).map((_, i) => (
          <MatchCardSkeleton key={i} />
        ))}
      </div>
    );
  } else if (error) {
    content = (
      <div className="flex h-64 flex-col items-center justify-center gap-2 text-muted-foreground">
        <span className="text-3xl">⚠️</span>
        <p className="text-sm">Couldn&apos;t load matches. Please try again later.</p>
      </div>
    );
  } else if (matches.length === 0) {
    content = (
      <div className="flex h-64 flex-col items-center justify-center gap-2 text-muted-foreground">
        <span className="text-3xl">📭</span>
        <p className="text-sm">
          {leagueId ? "No upcoming matches for this league." : "No upcoming matches right now."}
        </p>
      </div>
    );
  } else if (visible.length === 0) {
    content = <ConfidenceEmptyState min={minConfidence} onReset={() => onMinConfidenceChange(0)} />;
  } else {
    content = (
      <div className="grid grid-cols-1 gap-4 p-4 sm:grid-cols-2 xl:grid-cols-3">
        {visible.map((match) => (
          <MatchCard key={match.id} {...match} />
        ))}
      </div>
    );
  }

  return (
    <>
      {filter}
      {content}
    </>
  );
}
