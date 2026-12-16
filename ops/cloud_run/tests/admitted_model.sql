-- Load after paid_model.sql on an empty Q3 test fixture only.
-- Scope: the first Free natural reply. No renewal of an expired attempt.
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
  if tier='free' and t.data->>'started_tier'='free'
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
