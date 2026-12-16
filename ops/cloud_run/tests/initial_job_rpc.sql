-- Disposable Q3 fixture only. Never apply to a hosted project.
-- Bind ownership to one write, including the original Q3 constraints.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires the disposable recovery test fixture';
  end if;
end $$;

create function public.emlis_initial_job_commit(
  p_user_id uuid, p_input_id uuid, p_thread_id uuid, p_expected_revision bigint,
  p_source_snapshot jsonb, p_access_tier text, p_next jsonb, p_events jsonb,
  p_finishing_attempt uuid, p_lease_token uuid
) returns jsonb language plpgsql security invoker set search_path = '' as $$
declare
  previous text := current_setting('recovery_model.token', true);
  outcome jsonb;
begin
  -- This preliminary read never locks the job ahead of the parent/thread.
  -- The triggers recheck ownership on the write, under the row lock.
  if p_user_id is null or p_input_id is null or p_thread_id is null
    or p_lease_token is null or p_expected_revision is null or p_expected_revision < 0
    or p_access_tier is null or p_source_snapshot is null or p_next is null
    or jsonb_typeof(p_events) is distinct from 'array'
    or not exists (
      select 1 from recovery_model.jobs j join public.emotions e on e.id=j.input_id
      where j.input_id=p_input_id and e.user_id=p_user_id and j.token=p_lease_token
        and j.ready_at is not null and j.approved_tier=p_access_tier and
          j.source_etag=encode(sha256(convert_to(p_source_snapshot::text,'UTF8')),'hex')
        and not j.handed_off and (
          (p_expected_revision=0 and j.state='leased' and j.expires_at>clock_timestamp())
          or (p_expected_revision>0 and p_finishing_attempt is not null and (
            (j.state='admitted' and j.expires_at>clock_timestamp()) or j.state='call_started'))
        )
    ) then
    raise exception 'Initial write not owned' using errcode='P9901';
  end if;

  perform set_config('recovery_model.token', p_lease_token::text, true);
  outcome := public.emlis_thread_commit(
    p_user_id, p_input_id, p_thread_id, p_expected_revision, p_source_snapshot,
    p_access_tier, p_next, p_events, p_finishing_attempt);
  perform set_config('recovery_model.token', coalesce(previous, ''), true);
  return outcome;
end $$;

revoke all on function public.emlis_initial_job_commit(
 uuid,uuid,uuid,bigint,jsonb,text,jsonb,jsonb,uuid,uuid) from public,anon,authenticated;
grant execute on function public.emlis_initial_job_commit(
 uuid,uuid,uuid,bigint,jsonb,text,jsonb,jsonb,uuid,uuid) to service_role;
-- Only the authenticated API supplies p_user_id. The worker's lease no
-- longer permits writes after the first question has been saved.
create function public.emlis_interactive_job_commit(
  p_user_id uuid, p_input_id uuid, p_thread_id uuid, p_expected_revision bigint,
  p_source_snapshot jsonb, p_access_tier text, p_next jsonb, p_events jsonb,
  p_finishing_attempt uuid
) returns jsonb language plpgsql security invoker set search_path = '' as $$
declare
  previous text := current_setting('recovery_model.caller', true);
  outcome jsonb;
begin
  if not exists (
    select 1 from recovery_model.jobs j
      join public.emlis_input_threads t on j.input_id=t.original_emotion_id
    where j.input_id=p_input_id and t.user_id=p_user_id and t.id=p_thread_id
      and j.state='done' and j.handed_off and j.token is null
  ) then
    raise exception 'Interactive caller rejected' using errcode='P9902';
  end if;
  perform set_config('recovery_model.caller', p_user_id::text, true);
  outcome := public.emlis_thread_commit(
    p_user_id, p_input_id, p_thread_id, p_expected_revision, p_source_snapshot,
    p_access_tier, p_next, p_events, p_finishing_attempt);
  perform set_config('recovery_model.caller', coalesce(previous, ''), true);
  return outcome;
end $$;
revoke all on function public.emlis_interactive_job_commit(
 uuid,uuid,uuid,bigint,jsonb,text,jsonb,jsonb,uuid) from public,anon,authenticated;
grant execute on function public.emlis_interactive_job_commit(
 uuid,uuid,uuid,bigint,jsonb,text,jsonb,jsonb,uuid) to service_role;
commit;
