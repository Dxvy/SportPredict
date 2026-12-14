"use client";

import { useState } from "react";
import Link from "next/link";
import { Lock, Menu } from "lucide-react";
import { sportsList } from "@/lib/constants";
import LeagueSidebar from "@/components/sports/LeagueSidebar";
import MatchList from "@/components/sports/MatchList";
import MultisportMatchList from "@/components/sports/MultisportMatchList";
import GuestBanner from "@/components/guest/GuestBanner";
import GuestMatchList from "@/components/guest/GuestMatchList";
import { useSessionStatus } from "@/lib/useSessionStatus";
import { useSportsAvailability } from "@/lib/useSportsAvailability";
import { ThemeToggle } from "@/components/ThemeToggle";
import NavUser from "@/components/NavUser";
import { cn } from "@/lib/utils";

export default function SportsPage() {
  const [activeSport, setActiveSport] = useState("football");
  const [activeLeague, setActiveLeague] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  // Minimum prediction confidence (%), kept across sport/league switches.
  const [minConfidence, setMinConfidence] = useState(0);
  // Guests (no session) get fixtures + odds only, from /api/public.
  const session = useSessionStatus();
  const isGuest = session === "guest";
  const isAvailable = useSportsAvailability();

  return (
    <div className="flex h-[calc(100dvh-var(--legal-bar-h,3rem))] flex-col overflow-hidden bg-background">
      {/* ── Fixed top shell ── */}
      <header className="z-30 shrink-0 border-b border-border bg-background">
        {/* Navbar */}
        <div className="flex h-14 items-center justify-between px-4">
          <div className="flex items-center gap-3">
            {/* Hamburger — mobile only */}
            <button
              className={cn(
                "flex h-9 w-9 items-center justify-center rounded-lg hover:bg-muted lg:hidden",
                activeSport !== "football" && "invisible",
              )}
              onClick={() => setSidebarOpen(true)}
              aria-label="Open menu"
            >
              <Menu className="h-5 w-5" />
            </button>
            <Link href="/" className="text-lg font-bold text-foreground tracking-tight">
              SportPredict
            </Link>
          </div>

          {/* Desktop nav links */}
          <nav className="hidden items-center gap-6 text-sm md:flex">
            <Link
              href="/sports"
              className="font-medium text-foreground"
            >
              Sports
            </Link>
            <Link
              href="/combos"
              className="flex items-center gap-1 text-muted-foreground transition-colors hover:text-foreground"
            >
              Combinés IA
              {isGuest && <Lock className="h-3 w-3" aria-label="Verrouillé" />}
            </Link>
            <Link
              href="/lottery"
              className="text-muted-foreground transition-colors hover:text-foreground"
            >
              Lottery
            </Link>
            <Link
              href="/dashboard"
              className="text-muted-foreground transition-colors hover:text-foreground"
            >
              Dashboard
            </Link>
          </nav>

          <div className="flex items-center gap-2">
            <NavUser />
            <ThemeToggle />
          </div>
        </div>

        {/* Sport icon bar — horizontally scrollable on mobile */}
        <div
          className="flex gap-1 overflow-x-auto px-3 pb-3 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        >
          {sportsList.map((sport) => (
            <button
              key={sport.id}
              onClick={() => setActiveSport(sport.id)}
              disabled={!isAvailable(sport.id)}
              title={!isAvailable(sport.id) ? "Bientôt disponible" : undefined}
              className={cn(
                "flex shrink-0 flex-col items-center rounded-xl px-4 py-2 transition-colors",
                activeSport === sport.id
                  ? "bg-blue-600 text-white"
                  : "text-muted-foreground hover:bg-muted hover:text-foreground",
                "disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent",
              )}
            >
              <span className="text-xl leading-none">{sport.icon}</span>
              <span className="mt-1 text-xs font-medium">
                {sport.label}
                {!isAvailable(sport.id) && <span className="ml-1 text-[9px] uppercase">bientôt</span>}
              </span>
            </button>
          ))}
        </div>
      </header>

      {isGuest && <GuestBanner />}

      {/* ── Main content area ── */}
      <div className="flex min-h-0 flex-1">
        {activeSport === "football" && (
          <LeagueSidebar
            activeLeague={activeLeague}
            onSelect={setActiveLeague}
            isOpen={sidebarOpen}
            onClose={() => setSidebarOpen(false)}
          />
        )}

        <main className="min-w-0 flex-1 overflow-y-auto">
          {/* Section heading */}
          <div className="border-b border-border px-4 py-3">
            <h1 className="text-sm font-semibold text-foreground">
              {activeSport.charAt(0).toUpperCase() + activeSport.slice(1)} {isGuest ? "— Cotes" : "Predictions"}
            </h1>
            {activeSport === "football" && activeLeague !== null && (
              <button
                onClick={() => setActiveLeague(null)}
                className="mt-0.5 text-xs text-blue-600 hover:underline dark:text-blue-400"
              >
                ← All leagues
              </button>
            )}
          </div>

          {session === "loading" ? null : isGuest ? (
            <GuestMatchList key={activeSport} sport={activeSport} leagueId={activeLeague} />
          ) : activeSport === "football" ? (
            <MatchList
              sport={activeSport}
              leagueId={activeLeague}
              minConfidence={minConfidence}
              onMinConfidenceChange={setMinConfidence}
            />
          ) : (
            <MultisportMatchList
              key={activeSport}
              sport={activeSport}
              minConfidence={minConfidence}
              onMinConfidenceChange={setMinConfidence}
            />
          )}
        </main>
      </div>
    </div>
  );
}
