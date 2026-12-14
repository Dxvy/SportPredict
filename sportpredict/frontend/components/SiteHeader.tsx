"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Lock } from "lucide-react";
import { ThemeToggle } from "@/components/ThemeToggle";
import NavUser from "@/components/NavUser";
import BrandLogo from "@/components/BrandLogo";
import { useSessionStatus } from "@/lib/useSessionStatus";
import { cn } from "@/lib/utils";

// Single source of truth for the main navigation, shared by every page.
const NAV_LINKS = [
  { href: "/sports", label: "Sports" },
  { href: "/combos", label: "Combinés IA", guestLocked: true },
  { href: "/lottery", label: "Loto" },
  { href: "/dashboard", label: "Dashboard" },
] as const;

interface SiteHeaderProps {
  /** Element rendered before the logo (e.g. the mobile sidebar toggle on /sports). */
  leading?: React.ReactNode;
  /** Extra rows rendered under the navbar, inside the header (e.g. the sport bar). */
  children?: React.ReactNode;
  /** Stick to the top of the scrolling page. Off for pages that manage their own scroll area. */
  sticky?: boolean;
}

export default function SiteHeader({ leading, children, sticky = true }: SiteHeaderProps) {
  const pathname = usePathname();
  const isGuest = useSessionStatus() === "guest";

  const isActive = (href: string) => pathname === href || pathname.startsWith(`${href}/`);

  const links = NAV_LINKS.map((link) => {
    const active = isActive(link.href);
    return { ...link, active, locked: isGuest && "guestLocked" in link && link.guestLocked };
  });

  return (
    <header
      className={cn(
        "z-30 shrink-0 border-b border-border bg-background/85 backdrop-blur supports-[backdrop-filter]:bg-background/70",
        sticky && "sticky top-0",
      )}
    >
      <div className="mx-auto flex h-14 w-full items-center justify-between gap-4 px-4 md:px-6">
        <div className="flex items-center gap-3">
          {leading}
          <Link href="/" aria-label="SportPredict — accueil">
            <BrandLogo />
          </Link>
        </div>

        {/* Desktop navigation */}
        <nav className="hidden items-center gap-1 text-sm md:flex" aria-label="Navigation principale">
          {links.map((link) => (
            <Link
              key={link.href}
              href={link.href}
              aria-current={link.active ? "page" : undefined}
              className={cn(
                "flex items-center gap-1 rounded-lg px-3 py-1.5 font-medium transition-colors",
                link.active
                  ? "bg-primary/10 text-primary"
                  : "text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              {link.label}
              {link.locked && <Lock className="h-3 w-3" aria-label="Verrouillé" />}
            </Link>
          ))}
        </nav>

        <div className="flex items-center gap-2">
          <NavUser />
          <ThemeToggle />
        </div>
      </div>

      {/* Mobile navigation: the desktop links had no mobile equivalent before */}
      <nav
        className="flex gap-1 overflow-x-auto px-3 pb-2 text-sm [scrollbar-width:none] md:hidden [&::-webkit-scrollbar]:hidden"
        aria-label="Navigation principale"
      >
        {links.map((link) => (
          <Link
            key={link.href}
            href={link.href}
            aria-current={link.active ? "page" : undefined}
            className={cn(
              "flex shrink-0 items-center gap-1 rounded-full px-3 py-1 font-medium transition-colors",
              link.active
                ? "bg-primary text-primary-foreground"
                : "bg-muted text-muted-foreground hover:text-foreground",
            )}
          >
            {link.label}
            {link.locked && <Lock className="h-3 w-3" aria-label="Verrouillé" />}
          </Link>
        ))}
      </nav>

      {children}
    </header>
  );
}
