-- Isolated Q3 fixture only, after initial_job_rpc.sql. Do not deploy.
-- Only the application triages the saved source. No diary text is classified
-- in SQL. Keep existing triggers, locks, service permissions and handoff.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires the disposable recovery test fixture';
  end if;
end $$;

-- A protected response has one exact private artifact or no body. Neither
-- may convert an already dispatched attempt into a no-call completion.
create or replace function recovery_model.no_call_finish(
  t public.emlis_input_threads, e public.emlis_thread_events
) returns boolean language sql stable security invoker set search_path='' as $$
  select coalesce(
    e.thread_id=t.id and e.attempt_id=t.active_attempt_id and e.operation_id=t.active_operation_id
    and t.processing_deadline_at>clock_timestamp() and e.round_index=t.issued_count
    and t.data->>'response_profile'='natural_reply.v1'
    and exists (select 1 from public.emlis_thread_events a
      where a.thread_id=t.id and a.attempt_id=e.attempt_id and a.operation_id=e.operation_id
        and a.kind='OPERATION' and a.payload->>'status'='RUNNING'
        and ((t.issued_count=0 and t.state='INITIALIZING' and a.payload->>'stage'='INITIAL')
          or (t.issued_count>0 and a.payload->>'stage' in ('ANSWER','NATURAL_FINAL_REQUESTED'))))
    and not exists (select 1 from public.emlis_thread_events p
      where p.thread_id=t.id and p.attempt_id=e.attempt_id and
        (p.kind='OBSERVATION' or p.payload->>'stage' in
          ('NATURAL_REPLY_CALL_STARTED','NATURAL_REPLY_RECEIVED')))
    and ((e.kind='OBSERVATION' and
      e.payload->'artifact'='{"schema_version":"emlis.self_appraisal.v1"}'::jsonb
      and e.payload->>'source_prefix_ref'=t.source_prefix_ref
      and e.payload->>'stage'=case when t.latest_answer_event_id is null then 'INITIAL' else 'REFINED' end
      and jsonb_typeof(e.payload->'text')='string' and length(trim(e.payload->>'text'))>0)
    or (e.kind='OPERATION' and e.payload->>'status'='COMPLETED'
      and e.payload->>'failure_code' in ('safe_state_answer_owner_required','separate_safety_owner_required')
      and e.payload-'status'-'failure_code'='{}'::jsonb)), false)
$$;

create or replace function recovery_model.guard() returns trigger language plpgsql as $$
declare
  owner_token uuid := nullif(current_setting('recovery_model.token',true),'')::uuid;
  t public.emlis_input_threads;
begin
  if tg_table_name='emlis_input_threads' then
    update recovery_model.jobs set state='admitted'
      where input_id=new.original_emotion_id and token=owner_token
        and state='leased' and expires_at>clock_timestamp();
  else
    select * into strict t from public.emlis_input_threads where id=new.thread_id;
    if (new.kind='OBSERVATION' and new.payload#>>'{artifact,schema_version}'='emlis.self_appraisal.v1')
       or new.payload->>'failure_code' in ('safe_state_answer_owner_required','separate_safety_owner_required') then
      if not recovery_model.no_call_finish(t,new) then
        raise exception 'Invalid private completion' using errcode='P9905';
      end if;
      update recovery_model.jobs set state='done'
        where input_id=t.original_emotion_id and token=owner_token
          and state='admitted' and expires_at>clock_timestamp() and not handed_off;
    elsif new.payload->>'stage'='NATURAL_REPLY_CALL_STARTED' then
      update recovery_model.jobs set state='call_started'
        where input_id=t.original_emotion_id and token=owner_token
          and state='admitted' and expires_at>clock_timestamp();
    elsif new.kind='OBSERVATION' then
      update recovery_model.jobs set state='done'
        where input_id=t.original_emotion_id and token=owner_token and state='call_started';
    else
      return new;
    end if;
  end if;
  if not found then raise exception 'Unowned or duplicate transition' using errcode='P9901'; end if;
  return new;
end $$;

create or replace function recovery_model.interactive_event() returns trigger language plpgsql as $$
declare
  t public.emlis_input_threads;
  stage text := new.payload->>'stage';
  required_stage text;
begin
  select * into strict t from public.emlis_input_threads where id=new.thread_id;
  if t.user_id is distinct from nullif(current_setting('recovery_model.caller',true),'')::uuid then
    raise exception 'Caller rejected' using errcode='P9902';
  end if;
  if (new.kind='OBSERVATION' and new.payload#>>'{artifact,schema_version}'='emlis.self_appraisal.v1')
     or new.payload->>'failure_code' in ('safe_state_answer_owner_required','separate_safety_owner_required') then
    if not recovery_model.no_call_finish(t,new) then
      raise exception 'Invalid private completion' using errcode='P9905';
    end if;
    return new;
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
commit;
