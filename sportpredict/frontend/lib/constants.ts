// comingSoon sports are shown as "bientôt" and can't be selected.
// Tennis is out of scope (no cache, endpoints, or combos). Basketball,
// hockey, rugby and baseball are in stand-by (backend MULTISPORT_ENABLED)
// until a data source serving the current season replaces api-sports' free
// plan — remove their flag when it's switched back on.
export const sportsList = [
  { id: "football", icon: "⚽", label: "Football", apiId: 1 },
  { id: "basketball", icon: "🏀", label: "Basketball", apiId: 2, comingSoon: true },
  { id: "tennis", icon: "🎾", label: "Tennis", apiId: 3, comingSoon: true },
  { id: "hockey", icon: "🏒", label: "Hockey", apiId: 4, comingSoon: true },
  { id: "rugby", icon: "🏉", label: "Rugby", apiId: 5, comingSoon: true },
  { id: "baseball", icon: "⚾", label: "Baseball", apiId: 6, comingSoon: true },
];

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