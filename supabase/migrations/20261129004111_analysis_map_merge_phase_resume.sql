begin;

alter table analysis_history_internal.map_stage_resume
  add column merge_checkpoint jsonb,
  add constraint map_stage_merge_checkpoint_size check (
    jsonb_typeof(merge_checkpoint) = 'object' and octet_length(merge_checkpoint::text) <= 222000
  );

create function public.analysis_map_merge_phase_resume_v1(
  p_job_key text, p_user_id uuid, p_job_type text, p_worker_id text,
  p_attempt integer, p_started_at timestamptz, p_updated_at timestamptz, p_run_after timestamptz,
  p_source_guard text, p_tier text, p_period_start timestamptz, p_model_binding text,
  p_period_end timestamptz, p_parent_ref text, p_merge_ref text,
  p_phase text default null, p_receipt jsonb default null
) returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  history jsonb;
  former jsonb;
  phases jsonb;
  native_receipt jsonb;
  packed_phase jsonb;
begin
  if p_merge_ref is null or p_merge_ref !~ '^analysis-semantic-stage:[0-9a-f]{64}$'
    or p_period_end is null or p_parent_ref is null then return null; end if;

  -- The existing checkpoint RPC locks the current job and admits the owner,
  -- model, input revision, plan, time window and retained-history expiry.
  history := public.analysis_map_stage_resume_v1(
    p_job_key, p_user_id, p_job_type, p_worker_id, p_attempt, p_started_at, p_updated_at, p_run_after,
    p_source_guard, p_tier, p_period_start, p_model_binding);
  if history is null or history->>'parent_ref' is distinct from p_parent_ref
    or (history->>'period_end')::timestamptz is distinct from p_period_end then return null; end if;

  select merge_checkpoint into former from analysis_history_internal.map_stage_resume where job_key = p_job_key;
  phases := case when former->>'request_ref' = p_merge_ref then former->'phases' else '{}'::jsonb end;
  if p_receipt is null and p_phase is null then return phases; end if;

  native_receipt := p_receipt->'receipt';
  if p_phase is null or p_phase not in ('PLAN','NODES','RELATIONS')
    or jsonb_typeof(p_receipt) is distinct from 'object' or octet_length(p_receipt::text) > 74000
    or jsonb_typeof(p_receipt->'tokens') is distinct from 'number'
    or coalesce(p_receipt->>'tokens','') !~ '^[1-9][0-9]{0,5}$'
    or jsonb_typeof(native_receipt) is distinct from 'object'
    or native_receipt->>'phase' is distinct from p_phase
    or native_receipt->>'finish_reason' is distinct from 'stop'
    or jsonb_typeof(native_receipt->'completion_tokens') is distinct from 'number'
    or coalesce(native_receipt->>'completion_tokens','') !~ '^[1-9][0-9]{0,5}$'
    or jsonb_typeof(native_receipt->'raw') is distinct from 'string'
    or octet_length(native_receipt->>'raw') > 65536
    or coalesce(native_receipt->>'messages_sha256','') !~ '^[0-9a-f]{64}$'
    or coalesce(native_receipt->>'logical_messages_sha256','') !~ '^[0-9a-f]{64}$'
    or coalesce(native_receipt->>'raw_sha256','') is distinct from
      encode(sha256(convert_to(native_receipt->>'raw','UTF8')),'hex') then return null; end if;
  if (native_receipt->>'completion_tokens')::int > (p_receipt->>'tokens')::int then return null; end if;

  packed_phase := jsonb_build_object('tokens',p_receipt->'tokens', 'receipt', jsonb_build_object(
    'phase',p_phase,'finish_reason','stop','completion_tokens',native_receipt->'completion_tokens',
    'raw',native_receipt->'raw','raw_sha256',native_receipt->'raw_sha256',
    'messages_sha256',native_receipt->'messages_sha256',
    'logical_messages_sha256',native_receipt->'logical_messages_sha256'));
  if phases->p_phase = packed_phase then return '{}'::jsonb; end if;
  update analysis_history_internal.map_stage_resume
    set merge_checkpoint = jsonb_build_object('request_ref',p_merge_ref,
      'phases',phases || jsonb_build_object(p_phase,packed_phase)),
      expires_at = clock_timestamp() + interval '40 minutes'
    where job_key = p_job_key;
  return '{}'::jsonb;
end;
$$;

revoke all on function public.analysis_map_merge_phase_resume_v1(
  text,uuid,text,text,integer,timestamptz,timestamptz,timestamptz,text,text,timestamptz,text,
  timestamptz,text,text,text,jsonb) from public, anon, authenticated, service_role;
grant execute on function public.analysis_map_merge_phase_resume_v1(
  text,uuid,text,text,integer,timestamptz,timestamptz,timestamptz,text,text,timestamptz,text,
  timestamptz,text,text,text,jsonb) to service_role;

commit;
