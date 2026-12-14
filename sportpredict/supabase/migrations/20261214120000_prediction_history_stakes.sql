-- prediction_history: let users record the stake and odds they actually bet
-- on a saved prediction, so the dashboard can show a real gain recap once the
-- match is resolved (issue #12).
--
-- Both columns are nullable: a prediction without a bet keeps NULLs and is
-- simply left out of the recap. Idempotent.

alter table public.prediction_history
  add column if not exists stake numeric(10, 2),
  add column if not exists odds  numeric(6, 2);

alter table public.prediction_history
  drop constraint if exists prediction_history_stake_check,
  add constraint prediction_history_stake_check
    check (stake is null or stake > 0);

alter table public.prediction_history
  drop constraint if exists prediction_history_odds_check,
  add constraint prediction_history_odds_check
    check (odds is null or odds >= 1);

-- Users may edit only their own rows, and only the bet columns: result and
-- correct stay writable by the backend's service role alone.
revoke update on public.prediction_history from authenticated, anon;
grant update (stake, odds) on public.prediction_history to authenticated;

drop policy if exists "update own bets" on public.prediction_history;
create policy "update own bets" on public.prediction_history
  as permissive for update to authenticated
  using ((auth.uid() = user_id))
  with check ((auth.uid() = user_id));
