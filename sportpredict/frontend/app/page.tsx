// app/page.tsx
// Public landing page: presents the three tools and routes to them.
import Link from "next/link";
import { ArrowRight, BarChart3, Brain, Layers, ShieldCheck, Ticket, Trophy } from "lucide-react";
import SiteHeader from "@/components/SiteHeader";
import SportChips from "@/components/landing/SportChips";

const FEATURES = [
  {
    href: "/sports",
    icon: Trophy,
    title: "Prédictions sportives",
    text: "Probabilités 1X2 calculées par notre modèle pour les grands championnats, comparées aux cotes du marché.",
    cta: "Voir les matchs",
  },
  {
    href: "/combos",
    icon: Layers,
    title: "Combinés IA",
    text: "Des combinés construits à partir de nos prédictions, selon le niveau de risque que vous choisissez.",
    cta: "Composer un combiné",
  },
  {
    href: "/lottery",
    icon: Ticket,
    title: "Outil Loto",
    text: "Statistiques des tirages passés, numéros chauds et froids, et grilles suggérées.",
    cta: "Générer une grille",
  },
] as const;

const HIGHLIGHTS = [
  { icon: Brain, title: "Modèle entraîné", text: "Sur plusieurs saisons de matchs, réentraîné régulièrement." },
  { icon: BarChart3, title: "Suivi des résultats", text: "Le dashboard mesure la réussite de vos prédictions sauvegardées." },
  { icon: ShieldCheck, title: "Jeu responsable", text: "Aucune prédiction n'est une garantie. Réservé aux 18 ans et plus." },
] as const;

export default function Home() {
  return (
    <div className="flex min-h-screen flex-col bg-background">
      <SiteHeader />

      <main className="flex-1">
        {/* ── Hero ── */}
        <section className="relative overflow-hidden border-b border-border">
          {/* Soft brand glow behind the hero */}
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-x-0 -top-40 mx-auto h-80 max-w-3xl rounded-full bg-primary/20 blur-3xl"
          />
          <div className="relative mx-auto flex max-w-5xl flex-col items-center px-4 py-16 text-center md:py-24">
            <span className="mb-5 inline-flex items-center gap-2 rounded-full border border-border bg-card px-3 py-1 text-xs font-medium text-muted-foreground">
              <span className="h-1.5 w-1.5 rounded-full bg-success" />
              Prédictions mises à jour chaque jour
            </span>
            <h1 className="max-w-3xl text-4xl font-bold tracking-tight text-foreground md:text-6xl">
              Pariez avec des <span className="text-primary">données</span>, pas au hasard.
            </h1>
            <p className="mt-5 max-w-2xl text-base text-muted-foreground md:text-lg">
              SportPredict réunit prédictions de matchs, combinés générés par IA et statistiques de loterie dans une seule application.
            </p>
            <div className="mt-8 flex flex-col gap-3 sm:flex-row">
              <Link
                href="/sports"
                className="inline-flex items-center justify-center gap-2 rounded-xl bg-primary px-6 py-3 font-semibold text-primary-foreground shadow-sm transition hover:opacity-90"
              >
                Voir les prédictions <ArrowRight className="h-4 w-4" />
              </Link>
              <Link
                href="/auth"
                className="inline-flex items-center justify-center rounded-xl border border-border bg-card px-6 py-3 font-semibold text-foreground transition hover:bg-muted"
              >
                Se connecter
              </Link>
            </div>

            {/* Covered sports */}
            <div className="mt-10">
              <SportChips />
            </div>
          </div>
        </section>

        {/* ── Tools ── */}
        <section className="mx-auto max-w-5xl px-4 py-14">
          <h2 className="text-center text-2xl font-bold tracking-tight text-foreground">Trois outils, un seul compte</h2>
          <div className="mt-8 grid gap-4 md:grid-cols-3">
            {FEATURES.map(({ href, icon: Icon, title, text, cta }) => (
              <Link
                key={href}
                href={href}
                className="group flex flex-col rounded-2xl border border-border bg-card p-6 transition hover:-translate-y-0.5 hover:border-primary/40 hover:shadow-lg"
              >
                <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-primary/10 text-primary">
                  <Icon className="h-5 w-5" />
                </span>
                <h3 className="mt-4 font-semibold text-card-foreground">{title}</h3>
                <p className="mt-2 flex-1 text-sm text-muted-foreground">{text}</p>
                <span className="mt-4 inline-flex items-center gap-1 text-sm font-medium text-primary">
                  {cta}
                  <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
                </span>
              </Link>
            ))}
          </div>
        </section>

        {/* ── Highlights ── */}
        <section className="border-t border-border bg-muted/40">
          <div className="mx-auto grid max-w-5xl gap-6 px-4 py-12 md:grid-cols-3">
            {HIGHLIGHTS.map(({ icon: Icon, title, text }) => (
              <div key={title} className="flex gap-3">
                <Icon className="mt-0.5 h-5 w-5 shrink-0 text-primary" />
                <div>
                  <p className="font-semibold text-foreground">{title}</p>
                  <p className="mt-1 text-sm text-muted-foreground">{text}</p>
                </div>
              </div>
            ))}
          </div>
        </section>
      </main>
    </div>
  );
}
