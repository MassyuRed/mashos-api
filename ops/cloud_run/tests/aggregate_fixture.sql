-- Disposable queue only. Matches the inspected column, key, status and RLS contract.
-- The test harness installs the two pinned map-stage migrations afterwards.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires the disposable recovery test fixture';
  end if;
end $$;
create table public.astor_jobs(
  job_key text primary key,
  job_type text not null,
  user_id uuid not null,
  payload jsonb not null default '{}'::jsonb,
  status text not null default 'queued' check (status in ('queued','running','done','failed')),
  priority integer not null default 0,
  run_after timestamptz not null default now(),
  attempts integer not null default 0,
  max_attempts integer not null default 8,
  worker_id text,
  started_at timestamptz,
  finished_at timestamptz,
  last_error text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
alter table public.astor_jobs enable row level security;
grant select,insert,update on public.astor_jobs to service_role;
commit;
