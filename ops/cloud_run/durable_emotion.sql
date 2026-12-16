-- Add only the dependencies of the pinned delivery RPCs on this disposable DB.
begin;
do $$ begin
    if current_database() <> 'emlis_disposable_emotion'
       or to_regclass('pg_temp.offline_recovery_fixture') is null then
        raise exception 'Requires disposable emotion trial';
    end if;
end $$;
alter table public.profiles add column push_token text;
create table public.report_distribution_user_settings(
    user_id uuid primary key, notification_enabled boolean not null,
    delivery_time_local text not null, timezone_name text not null);
-- Unrelated notification types are unavailable. Keep the emotion metadata
-- branch and the subscription claim/settlement functions unchanged.
create table public.follow_requests(id uuid, requester_user_id uuid, target_user_id uuid);
grant select on public.follow_requests to service_role;
create function public.deep_insight_has_paid_plan(uuid) returns boolean language sql as 'select false';
create function public.web_push_theme_eligible(uuid,uuid) returns boolean language sql as 'select false';
revoke all on function public.deep_insight_has_paid_plan(uuid), public.web_push_theme_eligible(uuid,uuid)
    from public, anon, authenticated;
grant execute on function public.deep_insight_has_paid_plan(uuid), public.web_push_theme_eligible(uuid,uuid)
    to service_role;

create table recovery_model.emo_cases(
    scenario text primary key, sender uuid not null unique, viewer uuid not null unique,
    input uuid not null unique);
create table recovery_model.emo_seed(seed uuid not null default gen_random_uuid());
insert into recovery_model.emo_seed default values;
-- Out-of-band observation at the simulated HTTP boundary. No uniqueness
-- constraint here: duplicate calls must be visible, never deduplicated by the test.
create table recovery_model.emo_boundary(
    scenario text not null references recovery_model.emo_cases,
    job_key text not null references public.astor_jobs, subscription uuid, claim uuid,
    started_at timestamptz not null, accepted boolean not null,
    check ((subscription is null) = (claim is null)));
alter table recovery_model.emo_cases enable row level security;
alter table recovery_model.emo_boundary enable row level security;
alter table recovery_model.emo_seed enable row level security;
revoke all on recovery_model.emo_cases,recovery_model.emo_boundary,recovery_model.emo_seed
    from public,anon,authenticated,service_role;
commit;
