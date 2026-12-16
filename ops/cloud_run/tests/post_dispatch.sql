-- Additional disposable Q3 fixture only. Apply after safety_model.sql.
-- The normal GET already projects expired attempts as RESPONSE_FAILED.
-- Never synthesize a thread event, extend a deadline, or replay an AI call.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires the disposable recovery test fixture';
  end if;
end $$;

alter table recovery_model.jobs add column review_reason text check
  (review_reason is null or (state='quarantined' and
   review_reason in ('dispatch_unknown','receipt_only','evidence_changed')));
create index fixture_dispatched on recovery_model.jobs (input_id)
  where state='call_started' and not handed_off;

-- Keep the original claim routine and its permissions. On each worker
-- poll, separately fence a bounded set of abandoned initial attempts.
-- Neither a lease timeout nor a missing acknowledgement proves expiry.
alter function public.emlis_initial_take() set schema recovery_model;
create function public.emlis_initial_take() returns jsonb
language plpgsql security invoker set search_path='' as $$
declare
  assignment jsonb;
begin
  assignment := recovery_model.emlis_initial_take();
  with expired as materialized (
    select j.input_id, t.id, t.active_attempt_id, t.active_operation_id, t.source_prefix_ref,
       (e.user_id=t.user_id and t.source_snapshot=public.emlis_parent_source(e)
         and j.approved_tier=t.data->>'started_tier'
         and j.approved_tier=public.subscription_effective_tier(t.user_id)) as unchanged
    from recovery_model.jobs j
      join public.emlis_input_threads t on t.original_emotion_id=j.input_id
      join public.emotions e on e.id=j.input_id
    where j.state='call_started' and not j.handed_off
      and t.state='INITIALIZING' and t.issued_count=0 and t.active_attempt_id is not null
      and t.processing_deadline_at<=clock_timestamp()
      and t.last_observation_event_id is null and t.latest_answer_event_id is null
    order by t.processing_deadline_at,j.input_id limit 16
    for update of t,j skip locked
  ), classified as (
    select x.input_id, case
      when x.unchanged is not true or started.id is null then 'evidence_changed'
      when received.id is null then 'dispatch_unknown'
      when received.seq>started.seq
        and received.payload->>'context_ref'=started.payload->>'context_ref'
        and received.payload->>'response_stage'=started.payload->>'response_stage'
        and received.payload->>'source_prefix_ref'=x.source_prefix_ref
        and jsonb_typeof(received.payload->'reply')='object' then 'receipt_only'
      else 'evidence_changed' end as reason
    from expired x
    left join public.emlis_thread_events started on started.thread_id=x.id
      and started.attempt_id=x.active_attempt_id and started.operation_id=x.active_operation_id
      and started.kind='OPERATION' and started.payload->>'stage'='NATURAL_REPLY_CALL_STARTED'
      and started.payload->>'source_prefix_ref'=x.source_prefix_ref
    left join public.emlis_thread_events received on received.thread_id=x.id
      and received.attempt_id=x.active_attempt_id and received.operation_id=x.active_operation_id
      and received.kind='OPERATION' and received.payload->>'stage'='NATURAL_REPLY_RECEIVED'
  )
  update recovery_model.jobs j set state='quarantined', review_reason=c.reason,
    token=null, expires_at=null
    from classified c where j.input_id=c.input_id and j.state='call_started' and not j.handed_off;
  return assignment;
end $$;
revoke all on function public.emlis_initial_take() from public, anon, authenticated;
grant execute on function public.emlis_initial_take() to service_role;
commit;
