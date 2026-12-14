import { cn } from "@/lib/utils";

// Brand mark + wordmark. The mark is an upward trend line in a rounded tile,
// drawn in the brand colour so it follows the light/dark theme.
export default function BrandLogo({ className, compact = false }: { className?: string; compact?: boolean }) {
  return (
    <span className={cn("flex items-center gap-2", className)}>
      <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary text-primary-foreground shadow-sm">
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M3 17l5-5 4 3 8-8" />
          <path d="M15 7h5v5" />
        </svg>
      </span>
      {!compact && (
        <span className="text-lg font-bold tracking-tight text-foreground">
          Sport<span className="text-primary">Predict</span>
        </span>
      )}
    </span>
  );
}
