export interface Match {
  /** React key; falls back to the array index when the backend has no id. */
  id: string;
  /** football-data.org match id, used to resolve saved predictions. */
  fixtureId: number | null;
  /** Raw ISO kickoff time (matchDate is a display-only string without a year). */
  kickoffAt: string | null;
  homeTeam: string;
  awayTeam: string;
  homeProb: number;
  drawProb: number;
  awayProb: number;
  prediction: "HOME" | "DRAW" | "AWAY";
  confidence: number;
  isValueBet: boolean;
  matchDate: string;
  league: string;
  leagueId: string;
  homeForm: string;
  awayForm: string;
  isLowQuality?: boolean;
}
