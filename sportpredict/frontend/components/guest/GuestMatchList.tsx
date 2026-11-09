"use client";

import { useEffect, useState } from "react";
import { RefreshCw, Save, Sparkles } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import LeagueChips from "@/components/sports/LeagueChips";
import { LockedButton, LoginHint } from "@/components/guest/Locked";
import { formatKickoff, formatOdds } from "@/lib/format";
import { fetchPublicMatches, type PublicMatch, type PublicSport } from "@/lib/public-api";

// Sports whose 1X2 market includes a draw.
const DRAW_SPORTS = new Set(["football", "rugby"]);

function OddsCell({ label, value }: { label: string; value: number | null | undefined }) {
  return (
    <div className="rounded-lg bg-muted px-2 py-2 text-center text-muted-foreground">
      <div className="text-sm font-bold tabular-nums text-foreground">{formatOdds(value)}</div>
      <div className="mt-0.5 text-[10px] font-medium">{label}</div>
    </div>
  );
}

/** Match card for guests: fixture + bookmaker odds only, actions locked. */
function GuestMatchCard({ match }: { match: PublicMatch }) {
  const withDraw = DRAW_SPORTS.has(match.sport);
  return (
    <Card className="transition-all duration-200 hover:shadow-md">
      <CardContent className="space-y-3 p-4">
        <div className="flex items-start justify-between gap-2">
          <span className="text-xs font-medium text-muted-foreground">{match.league}</span>
          <span className="shrink-0 text-xs text-muted-foreground">{formatKickoff(match.date)}</span>
        </div>

        <div className="grid grid-cols-[1fr_32px_1fr] items-center gap-1">
          <p className="truncate text-center text-sm font-semibold text-foreground">{match.home_team}</p>
          <div className="text-center text-xs font-light text-muted-foreground">VS</div>
          <p className="truncate text-center text-sm font-semibold text-foreground">{match.away_team}</p>
        </div>

        {match.odds ? (
          <div className={withDraw ? "grid grid-cols-3 gap-1.5" : "grid grid-cols-2 gap-1.5"}>
            <OddsCell label="1" value={match.odds.home} />
            {withDraw && <OddsCell label="N" value={match.odds.draw} />}
            <OddsCell label="2" value={match.odds.away} />
          </div>
        ) : (
          <div className="rounded-lg bg-muted px-3 py-2.5 text-center text-xs text-muted-foreground">
            Cotes indisponibles
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2 pt-0.5">
          <LockedButton icon={Save} label="Save" />
          <LockedButton icon={Sparkles} label="AI Insight" />
          <LoginHint />
        </div>
      </CardContent>
    </Card>
  );
}

function CardSkeleton() {
  return (
    <div className="space-y-3 rounded-xl bg-card p-4 ring-1 ring-foreground/10">
      <div className="flex justify-between">
        <Skeleton className="h-3 w-16" />
        <Skeleton className="h-3 w-20" />
      </div>
      <Skeleton className="h-4 w-full" />
      <div className="grid grid-cols-3 gap-1.5">
        <Skeleton className="h-12 rounded-lg" />
        <Skeleton className="h-12 rounded-lg" />
        <Skeleton className="h-12 rounded-lg" />
      </div>
    </div>
  );
}

/**
 * Guest match list: calls only /api/public/matches (no session, never a
 * protected endpoint). Football leagues come from the page's sidebar;
 * other sports filter with league chips. Mount with key={sport} so the
 * league filter resets when the sport changes.
 */
export default function GuestMatchList({ sport, leagueId }: { sport: string; leagueId: string | null }) {
  const [chipLeague, setChipLeague] = useState<string | null>(null);
  const [reloadCount, setReloadCount] = useState(0);
  // Result tagged with the request it answers; "loading" = no result for the current request yet.
  const [result, setResult] = useState<{
    key: string;
    matches: PublicMatch[];
    warming: boolean;
    error: boolean;
  } | null>(null);

  const league = sport === "football" ? leagueId : chipLeague;
  const requestKey = `${sport}|${league ?? ""}|${reloadCount}`;

  useEffect(() => {
    let cancelled = false;
    fetchPublicMatches(sport as PublicSport, league)
      .then((data) => {
        // No timestamp yet = the backend cache is still filling.
        if (!cancelled) setResult({ key: requestKey, matches: data.matches, warming: data.updated_at === null, error: false });
      })
      .catch(() => {
        if (!cancelled) setResult({ key: requestKey, matches: [], warming: false, error: true });
      });
    return () => { cancelled = true; };
  }, [sport, league, requestKey]);

  const loading = result?.key !== requestKey;
  const matches = result?.matches ?? [];
  const warming = result?.warming ?? false;
  const error = result?.error ?? false;

  return (
    <>
      {sport !== "football" && <LeagueChips sport={sport} active={chipLeague} onSelect={setChipLeague} />}

      {loading ? (
        <div className="grid grid-cols-1 gap-4 p-4 sm:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => <CardSkeleton key={i} />)}
        </div>
      ) : error ? (
        <div className="flex h-64 flex-col items-center justify-center gap-2 text-muted-foreground">
          <span className="text-3xl">⚠️</span>
          <p className="text-sm">Impossible de charger les matchs. Réessaie plus tard.</p>
        </div>
      ) : matches.length === 0 ? (
        <div className="flex h-64 flex-col items-center justify-center gap-3 text-muted-foreground">
          <span className="text-3xl">{warming ? "⏳" : "📭"}</span>
          <p className="text-sm">
            {warming ? "Les matchs sont en cours de chargement…" : "Aucun match à venir pour le moment."}
          </p>
          {warming && (
            <button
              onClick={() => setReloadCount((n) => n + 1)}
              className="flex items-center gap-1.5 rounded-lg bg-muted px-3 py-1.5 text-xs font-medium hover:text-foreground"
            >
              <RefreshCw className="h-3 w-3" /> Actualiser
            </button>
          )}
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 p-4 sm:grid-cols-2 xl:grid-cols-3">
          {matches.map((m) => <GuestMatchCard key={`${m.sport}-${m.id}`} match={m} />)}
        </div>
      )}
    </>
  );
}
