"use client";

import Link from "next/link";
import { Lock } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";

export const LOCKED_MESSAGE = "Connecte-toi pour utiliser cette fonctionnalité";

/** Visible but disabled action for guests, with a padlock. */
export function LockedButton({ icon: Icon, label }: { icon: LucideIcon; label: string }) {
  return (
    <button
      type="button"
      disabled
      aria-disabled="true"
      title={LOCKED_MESSAGE}
      className={cn(
        "flex cursor-not-allowed items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium",
        "bg-muted text-muted-foreground opacity-60",
      )}
    >
      <Icon className="h-3 w-3" />
      {label}
      <Lock className="h-3 w-3" aria-label="Verrouillé" />
    </button>
  );
}

/** "Log in to use this feature" link back to the auth page. */
export function LoginHint({ next = "/sports", className }: { next?: string; className?: string }) {
  return (
    <Link
      href={`/auth?next=${encodeURIComponent(next)}`}
      className={cn("text-[10px] text-blue-600 hover:underline dark:text-blue-400", className)}
    >
      {LOCKED_MESSAGE}
    </Link>
  );
}
