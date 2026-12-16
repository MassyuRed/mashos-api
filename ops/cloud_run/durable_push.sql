-- Empty PostgreSQL 17 rehearsal database only. Both schemas are disposable.
do $$
begin
  if current_database() <> 'emlis_disposable_push'
     or current_setting('server_version_num')::int / 10000 <> 17
     or exists (select from pg_namespace where nspname not like 'pg_%'
                and nspname not in ('public','information_schema','durable_control'))
     or exists (select from pg_class where relnamespace = 'public'::regnamespace) then
    raise exception 'expected an empty push rehearsal database';
  end if;
end $$;

create schema trial_push;
comment on schema trial_push is 'offline scheduled push rehearsal 1';
create table trial_push.settings (
    user_id uuid primary key,
    notification_enabled boolean not null,
    delivery_time_local text not null,
    timezone_name text not null
);
create table trial_push.candidates (
    id int generated always as identity primary key,
    user_id uuid not null references trial_push.settings,
    distribution_key text not null,
    report_family text not null,
    created_at timestamptz not null,
    delivered_at timestamptz,
    unique (user_id, distribution_key, report_family)
);
create table trial_push.deliveries (
    user_id uuid not null,
    distribution_key text not null,
    send_status text not null,
    attempt uuid,
    primary key (user_id, distribution_key)
);

-- One durable dispatch decision per bundle. A successful dispatch means
-- provider acceptance only. All uncertainty stays out of deliveries.
create table trial_push.attempts (
    user_id uuid not null,
    distribution_key text not null,
    attempt uuid not null unique default gen_random_uuid(),
    target_hash text not null,
    message_hash text not null,
    candidates int[] not null,
    state text not null check (state in ('prepared','sending','hold','accepted')),
    provider_id uuid unique,
    check ((state = 'accepted') = (provider_id is not null)),
    primary key (user_id, distribution_key)
);

-- The simulator independently commits one receipt for EVERY call. No
-- uniqueness on attempt, bundle, recipient or content masks repeated sends.
create schema trial_provider;
create table trial_provider.receipts (
    provider_id uuid primary key default gen_random_uuid(),
    attempt uuid not null,
    user_id uuid not null,
    distribution_key text not null,
    target_hash text not null,
    message_hash text not null
);
revoke all on schema trial_push, trial_provider from public;
