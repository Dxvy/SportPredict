import Link from "next/link";
import { Eye } from "lucide-react";

/** Discreet top banner shown on guest views. */
export default function GuestBanner({ next = "/sports" }: { next?: string }) {
  return (
    <div className="flex flex-wrap items-center justify-center gap-x-2 gap-y-0.5 border-b border-border bg-muted/60 px-4 py-1.5 text-center text-xs text-muted-foreground">
      <span className="flex items-center gap-1 font-semibold text-foreground">
        <Eye className="h-3 w-3" /> Mode invité
      </span>
      <span>— cotes uniquement.</span>
      <Link
        href={`/auth?next=${encodeURIComponent(next)}`}
        className="font-medium text-blue-600 hover:underline dark:text-blue-400"
      >
        Se connecter pour les prédictions
      </Link>
    </div>
  );
}
