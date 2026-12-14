"use client";

import { cn } from "@/lib/utils";

/** Minimum-confidence thresholds offered as chips (0 = no filter). */
export const CONFIDENCE_THRESHOLDS = [0, 50, 60, 70, 80] as const;

/** True when a prediction passes the minimum-confidence filter. */
export function meetsConfidence(confidence: number, min: number): boolean {
  return min <= 0 || confidence >= min;
}

/**
 * Chip row to keep only predictions whose confidence (probability of the
 * predicted outcome, in %) is at least the selected threshold.
 */
export default function ConfidenceFilter({
  value,
  onChange,
  shown,
  total,
}: {
  value: number;
  onChange: (min: number) => void;
  /** Number of matches left after filtering (omit while loading). */
  shown?: number;
  total?: number;
}) {
  return (
    <div className="flex items-center gap-2 px-4 pt-3">
      <span className="shrink-0 text-xs font-medium text-muted-foreground">Confiance min.</span>
      <div
        role="radiogroup"
        aria-label="Filtrer par pourcentage de confiance"
        className="flex gap-1.5 overflow-x-auto [scrollbar-width:none]"
      >
        {CONFIDENCE_THRESHOLDS.map((t) => (
          <button
            key={t}
            role="radio"
            aria-checked={value === t}
            onClick={() => onChange(t)}
            className={cn(
              "shrink-0 rounded-full px-3 py-1 text-xs font-medium tabular-nums transition-colors",
              value === t ? "bg-blue-600 text-white" : "bg-muted text-muted-foreground hover:text-foreground",
            )}
          >
            {t === 0 ? "Toutes" : `≥ ${t}%`}
          </button>
        ))}
      </div>
      {value > 0 && shown !== undefined && total !== undefined && (
        <span className="ml-auto shrink-0 text-xs text-muted-foreground tabular-nums">
          {shown}/{total} matchs
        </span>
      )}
    </div>
  );
}

/** Empty state shown when the confidence filter hides every match. */
export function ConfidenceEmptyState({ min, onReset }: { min: number; onReset: () => void }) {
  return (
    <div className="flex h-64 flex-col items-center justify-center gap-2 text-muted-foreground">
      <span className="text-3xl">🔍</span>
      <p className="text-sm">Aucun pronostic avec une confiance ≥ {min}%.</p>
      <button onClick={onReset} className="text-xs text-blue-600 hover:underline dark:text-blue-400">
        Afficher tous les matchs
      </button>
    </div>
  );
}
