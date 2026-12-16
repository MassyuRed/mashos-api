-- Load after paid_model.sql on an empty Q3 test fixture only.
-- Scope: the first natural reply before any question or call. No renewal of an expired attempt.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires the disposable recovery test fixture';
  end if;
end $$;

alter table recovery_model.jobs drop constraint jobs_state_check;
alter table recovery_model.jobs add check
  (state in ('queued','leased','admitted','call_started','done','quarantined'));

-- Also fence non-dispatch writes such as the previous worker reporting a
-- failure. The event and thread update are in the same Q3 transaction.
create function recovery_model.fence_update() returns trigger language plpgsql as $$
begin
  -- After a first question is committed, only the verified interactive
  -- caller can update the thread. Event guards still bind the attempt.
  if recovery_model.interactive(old.id) then
    if old.user_id is distinct from nullif(current_setting('recovery_model.caller',true),'')::uuid
      or new.user_id is distinct from old.user_id
      or new.original_emotion_id is distinct from old.original_emotion_id then
      raise exception 'Not the answering user' using errcode='P9902';
    end if;
    return new;
  end if;
  perform 1 from recovery_model.jobs
    where input_id=old.original_emotion_id
      and token=nullif(current_setting('recovery_model.token',true),'')::uuid
      and (state in ('call_started','done')
        or (state='admitted' and expires_at>clock_timestamp()))
    for update;
  if not found then raise exception 'Unowned thread write' using errcode='P9901'; end if;
  return new;
end $$;
create trigger fixture_fence_update before update on public.emlis_input_threads
  for each row execute function recovery_model.fence_update();

-- Lock in Q3 commit order. Only replace the expired *job lease*. Leave
-- thread ID, operation ID, attempt ID, revision and deadline untouched.
create function recovery_model.take_admitted(
  uid uuid, input uuid, previous_token uuid, expected_attempt uuid
) returns uuid language plpgsql as $$
declare
  parent public.emotions;
  tier text;
  t public.emlis_input_threads;
  fresh uuid;
  instant timestamptz;
  context_now jsonb;
  same_context boolean := false;
begin
  select * into parent from public.emotions where id=input and user_id=uid for share;
  if not found then return null; end if;
  perform 1 from public.profiles where id=uid for update;
  if not found then return null; end if;
  tier := public.subscription_effective_tier(uid);
  select * into t from public.emlis_input_threads
    where original_emotion_id=input and user_id=uid for update;
  if not found or t.active_attempt_id is distinct from expected_attempt then return null; end if;
  perform 1 from recovery_model.jobs where input_id=input and token=previous_token
    and state='admitted' and expires_at<=clock_timestamp() for update;
  if not found then return null; end if;

  instant := clock_timestamp();
  if tier='free' then
    same_context := true;
  elsif tier in ('plus','premium') and t.data->>'started_tier'=tier
    and t.data->'question_first'='true'::jsonb
    and t.data->>'natural_question_policy'='native_bound_question.v1'
    and t.data->'natural_questions_enabled'='true'::jsonb
    and public.emlis_parent_visible(parent.created_at,tier,instant)
    and t.source_snapshot=public.emlis_parent_source(parent) then
    -- Re-select only to compare. Never replace the original admission's evidence.
    -- An ambiguous timestamp tie or a different selection fails closed.
    context_now := public.emlis_thread_related_context(uid,input,null);
    same_context := t.data->'context_guards'=(
      select coalesce(jsonb_agg(h->'guard' order by n),'[]'::jsonb)
      from jsonb_array_elements(context_now->'history') with ordinality as history(h,n))
      and t.data->'context_feedback'=(
        select coalesce(jsonb_agg(jsonb_build_array(f->'frame_key',f->'version') order by n),'[]'::jsonb)
        from jsonb_array_elements(context_now->'feedback') with ordinality as feedback(f,n))
      and t.data->'frame_target_dependencies'=context_now->'frame_target_dependencies';
    instant := clock_timestamp();
  end if;
  if same_context and t.data->>'started_tier'=tier
    and t.data->>'runtime_profile'='q3.plan.sequential.v1'
    and t.data->>'response_profile'='natural_reply.v1'
    and public.emlis_parent_visible(parent.created_at,tier,instant)
    and t.source_snapshot=public.emlis_parent_source(parent)
    and t.revision=1 and t.state='INITIALIZING' and t.issued_count=0
    and t.active_attempt_id is not null and t.active_operation_id is not null
    and t.processing_deadline_at>instant+interval '3 seconds'
    and t.last_observation_event_id is null and t.latest_answer_event_id is null
    and t.current_meaning_event_id is null
    and (select count(*) from public.emlis_thread_events where thread_id=t.id)=1
    and exists (select from public.emlis_thread_events e
        where e.thread_id=t.id and e.seq=1 and e.kind='OPERATION' and e.idempotency_key='initial'
          and e.payload->>'stage'='INITIAL' and e.payload->>'status'='RUNNING'
          and e.operation_id=t.active_operation_id and e.attempt_id=t.active_attempt_id) then
    update recovery_model.jobs set token=gen_random_uuid(),
      expires_at=least(instant+interval '1 minute',t.processing_deadline_at)
      where input_id=input returning token into fresh;
    return fresh;
  end if;
  -- Preserve evidence. An expired attempt remains unknown under the real API.
  update recovery_model.jobs set state='quarantined' where input_id=input;
  return null;
end $$;
commit;
