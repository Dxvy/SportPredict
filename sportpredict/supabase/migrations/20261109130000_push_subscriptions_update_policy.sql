-- push_subscriptions: allow users to update their own rows.
-- savePushSubscription() upserts on `endpoint`; re-subscribing an existing
-- endpoint takes the ON CONFLICT DO UPDATE path, which RLS rejected without
-- an update policy. Mirrors the policy added in production on 2026-11-09.
drop policy if exists "update own subscriptions" on public.push_subscriptions;
create policy "update own subscriptions" on public.push_subscriptions
  as permissive for update to authenticated
  using ((auth.uid() = user_id))
  with check ((auth.uid() = user_id));
