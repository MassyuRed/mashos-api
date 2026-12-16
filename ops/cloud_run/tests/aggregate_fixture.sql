-- Disposable substitute matching ai/tests/deep_insight_sql.cjs. No live queue.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires the disposable recovery test fixture';
  end if;
end $$;
create table public.astor_jobs(
  job_key text primary key, job_type text not null, user_id uuid not null, payload jsonb not null,
  priority integer, run_after timestamptz, updated_at timestamptz default now(),
  status text default 'queued', attempts integer default 0, max_attempts integer default 8,
  worker_id text, started_at timestamptz, finished_at timestamptz, last_error text);
grant select,insert,update on public.astor_jobs to service_role;
commit;
