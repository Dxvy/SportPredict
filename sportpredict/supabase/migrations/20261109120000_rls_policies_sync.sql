-- rls_policies_sync
-- Brings the repo in line with the RLS state applied directly in production
-- (exported from pg_policies on 2026-11-09). Idempotent: every policy is
-- dropped then recreated, so it can be replayed safely.
--
-- Resulting rule: no table in public is readable with the anon key.
--   * match_predictions: readable by signed-in users only (was public read).
--     Guests get fixtures + odds from the backend's /api/public instead.
--   * prediction_history, lottery_grids, push_subscriptions: each user
--     sees/inserts/deletes only their own rows (auth.uid() = user_id).
--   * No update policies: updates (e.g. prediction results) are done by the
--     backend with the service-role key, which bypasses RLS.

-- ── RLS enabled on every table ─────────────────────────────────────────────
alter table public.lottery_grids enable row level security;
alter table public.match_predictions enable row level security;
alter table public.prediction_history enable row level security;
alter table public.push_subscriptions enable row level security;

-- ── match_predictions ──────────────────────────────────────────────────────
-- Replaces the anon-readable policy from 20260925120000_match_predictions.sql.
drop policy if exists "public read access" on public.match_predictions;

drop policy if exists "authenticated read access" on public.match_predictions;
create policy "authenticated read access" on public.match_predictions
  as permissive for select to authenticated
  using (true);

-- ── lottery_grids ──────────────────────────────────────────────────────────
drop policy if exists "delete own grids" on public.lottery_grids;
create policy "delete own grids" on public.lottery_grids
  as permissive for delete to authenticated
  using ((auth.uid() = user_id));

drop policy if exists "insert own grids" on public.lottery_grids;
create policy "insert own grids" on public.lottery_grids
  as permissive for insert to authenticated
  with check ((auth.uid() = user_id));

drop policy if exists "select own grids" on public.lottery_grids;
create policy "select own grids" on public.lottery_grids
  as permissive for select to authenticated
  using ((auth.uid() = user_id));

-- ── prediction_history ─────────────────────────────────────────────────────
drop policy if exists "delete own predictions" on public.prediction_history;
create policy "delete own predictions" on public.prediction_history
  as permissive for delete to authenticated
  using ((auth.uid() = user_id));

drop policy if exists "insert own predictions" on public.prediction_history;
create policy "insert own predictions" on public.prediction_history
  as permissive for insert to authenticated
  with check ((auth.uid() = user_id));

drop policy if exists "select own predictions" on public.prediction_history;
create policy "select own predictions" on public.prediction_history
  as permissive for select to authenticated
  using ((auth.uid() = user_id));

-- ── push_subscriptions ─────────────────────────────────────────────────────
drop policy if exists "delete own subscriptions" on public.push_subscriptions;
create policy "delete own subscriptions" on public.push_subscriptions
  as permissive for delete to authenticated
  using ((auth.uid() = user_id));

drop policy if exists "insert own subscriptions" on public.push_subscriptions;
create policy "insert own subscriptions" on public.push_subscriptions
  as permissive for insert to authenticated
  with check ((auth.uid() = user_id));

drop policy if exists "select own subscriptions" on public.push_subscriptions;
create policy "select own subscriptions" on public.push_subscriptions
  as permissive for select to authenticated
  using ((auth.uid() = user_id));
