"use client";

import { useEffect, useState } from "react";
import { fetchPublicLeagues, type PublicLeague } from "@/lib/public-api";
import { cn } from "@/lib/utils";

/** League filter for the api-sports sports (football keeps its sidebar). */
export default function LeagueChips({
  sport,
  active,
  onSelect,
}: {
  sport: string;
  active: string | null;
  onSelect: (id: string | null) => void;
}) {
  const [leagues, setLeagues] = useState<PublicLeague[]>([]);

  useEffect(() => {
    let cancelled = false;
    fetchPublicLeagues()
      .then((all) => { if (!cancelled) setLeagues(all[sport] ?? []); })
      .catch(() => { if (!cancelled) setLeagues([]); });
    return () => { cancelled = true; };
  }, [sport]);

  if (leagues.length < 2) return null;

  const chip = (id: string | null, label: string) => (
    <button
      key={id ?? "all"}
      onClick={() => onSelect(id)}
      className={cn(
        "shrink-0 rounded-full px-3 py-1 text-xs font-medium transition-colors",
        active === id ? "bg-blue-600 text-white" : "bg-muted text-muted-foreground hover:text-foreground",
      )}
    >
      {label}
    </button>
  );

  return (
    <div className="flex gap-1.5 overflow-x-auto px-4 pt-3 [scrollbar-width:none]">
      {chip(null, "Toutes")}
      {leagues.map((l) => chip(l.id, l.name))}
    </div>
  );
}
