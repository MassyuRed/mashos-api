-- Disposable PGlite extension to recovery_model.sql, never an app migration.
-- Load before admitted_model.sql. The caller setting models authenticated
-- RPC context in the test only. A custom GUC is NOT an authentication system.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires the disposable recovery test fixture';
  end if;
end $$;

alter table recovery_model.jobs add column handed_off boolean not null default false
  check (not handed_off or state = 'done');

-- Q3 appends events BEFORE updating the thread within one commit RPC. Close
-- the initial job only with the actual transition to a saved first question.
create function recovery_model.finish_question() returns trigger language plpgsql as $$
begin
  update recovery_model.jobs j set state='done', handed_off=true, token=null, expires_at=null
    where j.input_id=old.original_emotion_id and j.state='admitted'
      and j.token=nullif(current_setting('recovery_model.token',true),'')::uuid
      and j.expires_at>clock_timestamp() and old.processing_deadline_at>clock_timestamp()
      and old.state='INITIALIZING' and old.data->>'question_first'='true'
      and old.data->>'started_tier' in ('plus','premium')
      and new.active_attempt_id is null and new.issued_count=1
      and exists (select 1 from public.emlis_thread_events e
        where e.thread_id=old.id and e.kind='QUESTION' and e.round_index=1
          and e.attempt_id=old.active_attempt_id and e.operation_id=old.active_operation_id);
  if not found then raise exception 'Initial question rejected' using errcode='P9901'; end if;
  return new;
end $$;
create trigger fixture_finish_question after update on public.emlis_input_threads
  for each row when (old.issued_count=0 and new.state='AWAITING_ANSWER')
  execute function recovery_model.finish_question();

-- Immediate replies still use the original guard. Only a completed question
-- handoff can switch guards. Never treat all completed jobs as interactive.
create function recovery_model.interactive(tid uuid) returns boolean language sql stable as $$
  select exists (select 1 from public.emlis_input_threads t
    join recovery_model.jobs j on j.input_id=t.original_emotion_id
    where t.id=tid and j.handed_off and j.state='done')
$$;
drop trigger fixture_event on public.emlis_thread_events;
create trigger fixture_event before insert on public.emlis_thread_events
  for each row when (not recovery_model.interactive(new.thread_id))
  execute function recovery_model.guard();

-- After the first question, authorize the verified caller and the current
-- answer/skip/stop attempt. The first worker's lease no longer participates.
create function recovery_model.interactive_event() returns trigger language plpgsql as $$
declare
  t public.emlis_input_threads;
  stage text := new.payload->>'stage';
  required_stage text;
begin
  select * into strict t from public.emlis_input_threads where id=new.thread_id;
  if t.user_id is distinct from nullif(current_setting('recovery_model.caller',true),'')::uuid then
    raise exception 'Caller rejected' using errcode='P9902';
  end if;
  if new.kind='OBSERVATION' or stage in ('NATURAL_REPLY_CALL_STARTED','NATURAL_REPLY_RECEIVED') then
    if new.attempt_id is null or new.attempt_id is distinct from t.active_attempt_id
      or new.operation_id is distinct from t.active_operation_id
      or new.round_index<>t.issued_count or t.processing_deadline_at<=clock_timestamp()
      or not exists (select 1 from public.emlis_thread_events a
         where a.thread_id=t.id and a.attempt_id=new.attempt_id and a.operation_id=new.operation_id
           and a.kind='OPERATION' and a.payload->>'stage' in ('ANSWER','NATURAL_FINAL_REQUESTED')) then
      raise exception 'Wrong interactive attempt' using errcode='P9903';
    end if;
    required_stage := case when new.kind='OBSERVATION' then 'NATURAL_REPLY_RECEIVED'
      when stage='NATURAL_REPLY_RECEIVED' then 'NATURAL_REPLY_CALL_STARTED' end;
    if required_stage is not null and not exists (
      select 1 from public.emlis_thread_events e where e.thread_id=t.id
        and e.operation_id=new.operation_id and e.attempt_id=new.attempt_id
        and e.kind='OPERATION' and e.payload->>'stage'=required_stage) then
      raise exception 'Missing prior stage' using errcode='P9904';
    end if;
  end if;
  return new;
end $$;
create trigger fixture_interactive before insert on public.emlis_thread_events
  for each row when (recovery_model.interactive(new.thread_id))
  execute function recovery_model.interactive_event();

-- A unique index on the shared event log would reject valid, pre-existing
-- histories. Only record keys of new, enrolled events in this transaction.
create table recovery_model.attempt_stages (
  event_id uuid primary key references public.emlis_thread_events(id)
    on update cascade on delete cascade,
  thread_id uuid not null,
  attempt_id uuid not null,
  stage text not null check (stage in
    ('NATURAL_REPLY_CALL_STARTED','NATURAL_REPLY_RECEIVED','OBSERVATION')),
  unique(thread_id,attempt_id,stage)
);
alter table recovery_model.attempt_stages enable row level security;
revoke all on recovery_model.attempt_stages from public,anon,authenticated,service_role;
grant insert on recovery_model.attempt_stages to service_role;

create function recovery_model.track_stage() returns trigger
language plpgsql security invoker set search_path='' as $$
declare
  enrolled boolean;
  stage text := case when new.kind='OBSERVATION' then 'OBSERVATION'
    when new.payload->>'stage' in ('NATURAL_REPLY_CALL_STARTED','NATURAL_REPLY_RECEIVED')
      then new.payload->>'stage' end;
begin
  if tg_op='INSERT' and stage is null then return new; end if;
  select exists(select from public.emlis_input_threads t
    join recovery_model.jobs j on j.input_id=t.original_emotion_id
    where t.id=new.thread_id) into enrolled;
  if tg_op='UPDATE' and old.thread_id<>new.thread_id and (enrolled or exists(
    select from public.emlis_input_threads t join recovery_model.jobs j
      on j.input_id=t.original_emotion_id where t.id=old.thread_id)) then
    raise exception 'Cannot move a managed event' using errcode='23514';
  end if;
  if not enrolled then return new; end if;
  if tg_op='UPDATE' and (old.kind='OBSERVATION' or old.payload->>'stage' in
      ('NATURAL_REPLY_CALL_STARTED','NATURAL_REPLY_RECEIVED')) then
    -- Q3 appends events. Do not permit in-place edits to release a stage.
    if old.attempt_id is distinct from new.attempt_id or stage is distinct from
        (case when old.kind='OBSERVATION' then 'OBSERVATION' else old.payload->>'stage' end) then
      raise exception 'Cannot change a managed attempt stage' using errcode='23514';
    end if;
    return new;
  end if;
  if stage is not null then
    insert into recovery_model.attempt_stages(event_id,thread_id,attempt_id,stage)
      values(new.id,new.thread_id,new.attempt_id,stage);
  end if;
  return new;
end $$;
revoke all on function recovery_model.track_stage() from public,anon,authenticated;
grant execute on function recovery_model.track_stage() to service_role;
create trigger fixture_track_stage after insert or update of thread_id,attempt_id,kind,payload
  on public.emlis_thread_events for each row execute function recovery_model.track_stage();
commit;
