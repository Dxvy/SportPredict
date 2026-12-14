-- prediction_history: resolve saved predictions by football-data.org match id
--
-- matchDate is a display string without a year ("29 Nov 21:00") and cannot be
-- compared to a timestamp, so the backend's resolution job now relies on
-- fixture_id + kickoff_at instead. Columns are nullable so an older frontend
-- keeps working. Idempotent; RLS policies are unchanged.

alter table public.prediction_history
  add column if not exists fixture_id bigint,
  add column if not exists kickoff_at timestamptz,
  add column if not exists league_id  text;

-- Backfill legacy rows from precomputed fixtures (first matching kickoff
-- within 60 days after the prediction was saved, to avoid a wrong match).
update public.prediction_history h
set (fixture_id, kickoff_at, league_id) = (
  select m.fixture_id, m.kickoff_at, m.league_id
  from public.match_predictions m
  where m.home_team = h."homeTeam"
    and m.away_team = h."awayTeam"
    and m.kickoff_at > h.created_at
    and m.kickoff_at < h.created_at + interval '60 days'
  order by m.kickoff_at
  limit 1
)
where h.fixture_id is null;

create index if not exists prediction_history_pending_idx
  on public.prediction_history (kickoff_at)
  where result is null;
