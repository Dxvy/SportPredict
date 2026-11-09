import { leaguesByCountry, sportsList } from "@/lib/constants";

interface Props {
  params: Promise<{ sport: string; country: string }>;
}

// Every sport/country pair is known at build time, which the static
// Capacitor export (output: "export") requires for dynamic routes.
export function generateStaticParams() {
  return sportsList.flatMap((sport) =>
    Object.keys(leaguesByCountry).map((country) => ({ sport: sport.id, country })),
  );
}

export const dynamicParams = false;

export default async function SportCountryPage({ params }: Props) {
  const { sport, country } = await params;
  return (
    <main className="p-6">
      <h1 className="text-xl font-bold capitalize">
        {sport} — {decodeURIComponent(country)}
      </h1>
    </main>
  );
}
