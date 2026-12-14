"use client";

import { sportsList } from "@/lib/constants";
import { useSportsAvailability } from "@/lib/useSportsAvailability";
import { cn } from "@/lib/utils";

// Sports covered by the app; those not enabled yet on the backend are dimmed
// and tagged "bientôt", matching the sport bar on /sports.
export default function SportChips() {
  const isAvailable = useSportsAvailability();

  return (
    <div className="flex flex-wrap justify-center gap-2">
      {sportsList.map((sport) => {
        const available = isAvailable(sport.id);
        return (
          <span
            key={sport.id}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium",
              available ? "bg-primary/10 text-primary" : "bg-muted text-muted-foreground opacity-60",
            )}
          >
            <span aria-hidden="true">{sport.icon}</span>
            {sport.label}
            {!available && <span className="text-[9px] uppercase">bientôt</span>}
          </span>
        );
      })}
    </div>
  );
}
