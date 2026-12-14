// Gain recap helpers for bets recorded on saved predictions (issue #12).

export interface BetFields {
  stake: number | string | null;
  odds: number | string | null;
  correct: boolean | null;
}

/** Postgres numeric can come back as a string: normalize to a number or null. */
export function toAmount(value: number | string | null | undefined): number | null {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

export function hasBet(row: Pick<BetFields, "stake" | "odds">): boolean {
  return toAmount(row.stake) !== null && toAmount(row.odds) !== null;
}

/**
 * Net profit of a resolved bet: stake × (odds − 1) when the pick was right,
 * minus the stake otherwise. Null when there is no bet or the match is pending.
 */
export function betProfit(row: BetFields): number | null {
  const stake = toAmount(row.stake);
  const odds = toAmount(row.odds);
  if (stake === null || odds === null || row.correct === null) return null;
  return row.correct ? stake * (odds - 1) : -stake;
}

export interface GainRecap {
  /** Bets with a stake and odds, resolved or not. */
  betCount: number;
  resolvedCount: number;
  wonCount: number;
  /** Stakes of resolved bets. */
  staked: number;
  /** Gross returns of resolved bets (stake × odds for winners). */
  returned: number;
  profit: number;
  /** profit / staked, as a percentage; null when nothing is resolved. */
  roi: number | null;
  /** Stakes still waiting for a result. */
  pendingStake: number;
  /** Potential gross return of pending bets if they all win. */
  pendingReturn: number;
}

export function gainRecap(rows: BetFields[]): GainRecap {
  const recap: GainRecap = {
    betCount: 0,
    resolvedCount: 0,
    wonCount: 0,
    staked: 0,
    returned: 0,
    profit: 0,
    roi: null,
    pendingStake: 0,
    pendingReturn: 0,
  };
  for (const row of rows) {
    const stake = toAmount(row.stake);
    const odds = toAmount(row.odds);
    if (stake === null || odds === null) continue;
    recap.betCount++;
    if (row.correct === null) {
      recap.pendingStake += stake;
      recap.pendingReturn += stake * odds;
      continue;
    }
    recap.resolvedCount++;
    recap.staked += stake;
    if (row.correct) {
      recap.wonCount++;
      recap.returned += stake * odds;
    }
  }
  recap.profit = recap.returned - recap.staked;
  recap.roi = recap.staked > 0 ? (recap.profit / recap.staked) * 100 : null;
  return recap;
}

export function formatMoney(value: number, signed = false): string {
  const abs = `€${Math.abs(value).toFixed(2)}`;
  if (value < 0) return `-${abs}`;
  return signed && value > 0 ? `+${abs}` : abs;
}
