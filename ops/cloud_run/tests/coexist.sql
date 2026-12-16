-- Disposable Q3 fixture only, after initial_job_rpc.sql. Enrollment is
-- immutable for the life of the input; even held and failed jobs stay fenced.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires the disposable recovery test fixture';
  end if;
end $$;

create function recovery_model.managed(input uuid) returns boolean
language sql stable security invoker set search_path='' as $$
  select exists(select from recovery_model.jobs where input_id=input)
$$;
create function recovery_model.managed_thread(tid uuid) returns boolean
language sql stable security invoker set search_path='' as $$
  select exists(select from public.emlis_input_threads t join recovery_model.jobs j
    on j.input_id=t.original_emotion_id where t.id=tid)
$$;

create or replace trigger fixture_fence before insert on public.emlis_input_threads
  for each row when (recovery_model.managed(new.original_emotion_id))
  execute function recovery_model.guard();
create or replace trigger fixture_fence_update before update on public.emlis_input_threads
  for each row when (recovery_model.managed(old.original_emotion_id)
      or recovery_model.managed(new.original_emotion_id))
  execute function recovery_model.fence_update();
create or replace trigger fixture_finish_question after update on public.emlis_input_threads
  for each row when (old.issued_count=0 and new.state='AWAITING_ANSWER'
      and recovery_model.managed(old.original_emotion_id))
  execute function recovery_model.finish_question();
create or replace trigger fixture_event before insert on public.emlis_thread_events
  for each row when (recovery_model.managed_thread(new.thread_id)
      and not recovery_model.interactive(new.thread_id))
  execute function recovery_model.guard();

-- The patched store also sends existing paid questions through this RPC.
-- Only an already issued, matching legacy question can use the original Q3 path.
create or replace function public.emlis_interactive_job_commit(
  p_user_id uuid, p_input_id uuid, p_thread_id uuid, p_expected_revision bigint,
  p_source_snapshot jsonb, p_access_tier text, p_next jsonb, p_events jsonb,
  p_finishing_attempt uuid
) returns jsonb language plpgsql security invoker set search_path = '' as $$
declare
  previous text := current_setting('recovery_model.caller', true);
  outcome jsonb;
begin
  if not exists (
    select 1 from public.emlis_input_threads t
      left join recovery_model.jobs j on j.input_id=t.original_emotion_id
    where t.original_emotion_id=p_input_id and t.user_id=p_user_id and t.id=p_thread_id
      and ((j.state='done' and j.handed_off and j.token is null)
        or (j.input_id is null and t.issued_count>0 and t.data->>'question_first'='true'))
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
commit;
