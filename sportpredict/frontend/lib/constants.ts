// comingSoon sports are always shown as "bientôt" (tennis is out of scope:
// no cache, endpoints, or combos). Every other non-football sport is
// available once the backend serves one of its leagues (ESPN for NBA, NHL,
// MLB, NFL; api-sports behind MULTISPORT_ENABLED for the rest) — see
// lib/useSportsAvailability.ts.
export const sportsList = [
  { id: "football", icon: "⚽", label: "Football", apiId: 1 },
  { id: "basketball", icon: "🏀", label: "Basketball", apiId: 2 },
  { id: "tennis", icon: "🎾", label: "Tennis", apiId: 3, comingSoon: true },
  { id: "hockey", icon: "🏒", label: "Hockey", apiId: 4 },
  { id: "rugby", icon: "🏉", label: "Rugby", apiId: 5 },
  { id: "baseball", icon: "⚾", label: "Baseball", apiId: 6 },
  { id: "american-football", icon: "🏈", label: "NFL", apiId: 7 },
  { id: "volleyball", icon: "🏐", label: "Volleyball", apiId: 8 },
  { id: "handball", icon: "🤾", label: "Handball", apiId: 9 },
];

// Sports whose 1X2 market includes a draw; the others are 2-way (OT included).
export const DRAW_SPORTS = new Set(["football", "rugby", "handball"]);

// Leagues by country mapping
export const leaguesByCountry = {
  "France":    [{ id: "FL1",  name: "Ligue 1" }],
  "England":   [{ id: "PL",   name: "Premier League" }, { id: "ELC", name: "Championship" }],
  "Spain":     [{ id: "PD",   name: "La Liga" }],
  "Germany":   [{ id: "BL1",  name: "Bundesliga" }],
  "Italy":     [{ id: "SA",   name: "Serie A" }],
  "Portugal":  [{ id: "PPL",  name: "Primeira Liga" }],
  "Netherlands": [{ id: "DED", name: "Eredivisie" }],
  "Brazil":    [{ id: "BSA",  name: "Série A" }],
  "Europe":    [{ id: "CL",   name: "Champions League" }, { id: "EC", name: "European Championship" }],
  "World":     [{ id: "WC",   name: "FIFA World Cup" }],
};