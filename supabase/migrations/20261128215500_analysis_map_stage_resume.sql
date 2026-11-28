begin;

create schema analysis_history_internal;
revoke all on schema analysis_history_internal from public, anon, authenticated, service_role;

-- Only already-admitted receipts are written here. The job payload and the
-- ordinary map artifacts retain their original contracts.
create table analysis_history_internal.map_stage_resume (
  job_key text primary key references public.astor_jobs(job_key) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  job_type text not null,
  source_guard text not null,
  tier text not null,
  period_start timestamptz not null,
  period_end timestamptz not null,
  model_binding text not null,
  parent_ref text not null,
  leaves jsonb not null,
  expires_at timestamptz not null,
  check (jsonb_typeof(leaves) = 'object' and octet_length(leaves::text) <= 1200000)
);
alter table analysis_history_internal.map_stage_resume enable row level security;
revoke all on table analysis_history_internal.map_stage_resume from public, anon, authenticated, service_role;

create function analysis_history_internal.clear_map_stage_resume()
returns trigger language plpgsql security definer set search_path = '' as $$
begin
  if new.status in ('done','failed') or new.attempts = 0
    or new.last_error = 'map_updated_while_running'
    or (old.status = 'queued' and new.status = 'queued' and new.last_error is null)
    or old.user_id is distinct from new.user_id
    or old.job_type is distinct from new.job_type
    or old.payload is distinct from new.payload then
    delete from analysis_history_internal.map_stage_resume where job_key = new.job_key;
  end if;
  return new;
end;
$$;
revoke all on function analysis_history_internal.clear_map_stage_resume() from public, anon, authenticated, service_role;

create trigger clear_analysis_map_stage_resume after update on public.astor_jobs
for each row when (
  old.job_type in ('myprofile_latest_refresh_v1','analyze_self_structure_standard_v1','analyze_self_structure_deep_v1')
) execute function analysis_history_internal.clear_map_stage_resume();

create function public.analysis_map_stage_resume_v1(
  p_job_key text, p_user_id uuid, p_job_type text, p_worker_id text,
  p_attempt integer, p_started_at timestamptz, p_updated_at timestamptz, p_run_after timestamptz,
  p_source_guard text, p_tier text, p_period_start timestamptz, p_model_binding text,
  p_period_end timestamptz default null, p_parent_ref text default null,
  p_leaf_ref text default null, p_receipt jsonb default null, p_refresh boolean default false
) returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  saved analysis_history_internal.map_stage_resume%rowtype;
  all_leaves jsonb;
  packed_leaf jsonb;
  at_time timestamptz := clock_timestamp();
begin
  if p_job_type not in ('myprofile_latest_refresh_v1','analyze_self_structure_standard_v1','analyze_self_structure_deep_v1')
    or p_attempt < 1 or p_source_guard !~ '^analysis-db-cumulative-v1:[0-9a-f]{64}$'
    or p_tier not in ('free','plus','premium') or p_model_binding !~ '^[0-9a-f]{64}$'
    then return null; end if;
  -- Queue revisions, owner changes and watchdog reclamation must win over
  -- writes by a worker that lost the original claim.
  perform 1 from public.astor_jobs
    where job_key = p_job_key and user_id = p_user_id and job_type = p_job_type
      and status = 'running' and attempts = p_attempt and worker_id = p_worker_id
      and started_at = p_started_at and updated_at = p_updated_at
      and run_after is not distinct from p_run_after
      and last_error is distinct from 'map_updated_while_running'
    for update nowait;
  if not found then return null; end if;

  select * into saved from analysis_history_internal.map_stage_resume where job_key = p_job_key;
  if found and (
      saved.expires_at <= at_time
      or saved.user_id <> p_user_id or saved.job_type <> p_job_type
      or saved.source_guard <> p_source_guard or saved.tier <> p_tier
      or saved.period_start <> p_period_start or saved.model_binding <> p_model_binding
    ) then
    delete from analysis_history_internal.map_stage_resume where job_key = p_job_key;
    saved := null;
  end if;
  if p_refresh then
    if saved.parent_ref is distinct from p_parent_ref or saved.job_key is null then return null; end if;
    update analysis_history_internal.map_stage_resume set expires_at = at_time + interval '40 minutes'
      where job_key = p_job_key;
    return '{}'::jsonb;
  end if;
  if p_receipt is null then
    if saved.job_key is null then return null; end if;
    return jsonb_build_object('period_end', saved.period_end,
      'parent_ref', saved.parent_ref, 'leaves', saved.leaves);
  end if;

  if p_period_end is null or p_period_start is null or p_period_end <= p_period_start
    or coalesce(p_parent_ref,'') !~ '^analysis-semantic-request:[0-9a-f]{64}$'
    or coalesce(p_leaf_ref,'') !~ '^analysis-semantic-stage:[0-9a-f]{64}$'
    or jsonb_typeof(p_receipt) <> 'object' or octet_length(p_receipt::text) > 74000
    or jsonb_typeof(p_receipt->'raw') is distinct from 'string'
    or octet_length(p_receipt->>'raw') > 65536
    or coalesce(p_receipt->>'messages_sha256','') !~ '^[0-9a-f]{64}$'
    or coalesce(p_receipt->>'raw_sha256','') !~ '^[0-9a-f]{64}$'
    or (p_receipt->>'raw_sha256') <> encode(sha256(convert_to(p_receipt->>'raw','UTF8')),'hex') then
    return null;
  end if;
  if not pg_try_advisory_xact_lock(465931, 24) then return null; end if;
  delete from analysis_history_internal.map_stage_resume
    where job_key in (
      select job_key from analysis_history_internal.map_stage_resume
      where expires_at <= at_time for update skip locked
    );
  if saved.job_key is null and (select count(*) from analysis_history_internal.map_stage_resume) >= 32 then
    return null;
  end if;
  all_leaves := case when saved.parent_ref = p_parent_ref and saved.period_end = p_period_end
    then saved.leaves else '{}'::jsonb end;
  packed_leaf := jsonb_build_object(
    'messages_sha256',p_receipt->>'messages_sha256',
    'raw_sha256',p_receipt->>'raw_sha256','raw',p_receipt->>'raw');
  if all_leaves->p_leaf_ref = packed_leaf then return '{}'::jsonb; end if;
  all_leaves := all_leaves || jsonb_build_object(p_leaf_ref, packed_leaf);
  if (select count(*) from jsonb_object_keys(all_leaves)) > 16 then return null; end if;
  insert into analysis_history_internal.map_stage_resume as previous
    (job_key,user_id,job_type,source_guard,tier,period_start,period_end,model_binding,parent_ref,leaves,expires_at)
    values (p_job_key,p_user_id,p_job_type,p_source_guard,p_tier,p_period_start,p_period_end,
      p_model_binding,p_parent_ref,all_leaves,at_time + interval '40 minutes')
  on conflict (job_key) do update
    set source_guard=excluded.source_guard,tier=excluded.tier,period_start=excluded.period_start,
      period_end=excluded.period_end,model_binding=excluded.model_binding,parent_ref=excluded.parent_ref,
      leaves=excluded.leaves,expires_at=excluded.expires_at;
  return '{}'::jsonb;
end;
$$;

create function public.purge_analysis_map_stage_resume_v1()
returns void language sql security definer set search_path = '' as $$
  delete from analysis_history_internal.map_stage_resume where expires_at <= clock_timestamp();
$$;

revoke all on function public.analysis_map_stage_resume_v1(
  text,uuid,text,text,integer,timestamptz,timestamptz,timestamptz,text,text,timestamptz,text,
  timestamptz,text,text,jsonb,boolean), public.purge_analysis_map_stage_resume_v1()
  from public, anon, authenticated, service_role;
grant execute on function public.analysis_map_stage_resume_v1(
  text,uuid,text,text,integer,timestamptz,timestamptz,timestamptz,text,text,timestamptz,text,
  timestamptz,text,text,jsonb,boolean), public.purge_analysis_map_stage_resume_v1() to service_role;
commit;
