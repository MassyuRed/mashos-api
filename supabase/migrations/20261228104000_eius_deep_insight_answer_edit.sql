-- EIUS: a correction replaces one owner-authored answer in place. Keep
-- answered_at as the time of the event, so neither month nor order changes.
begin;

alter table public.deep_insight_questions
  add column answer_revision integer not null default 0 check (answer_revision >= 0);

create or replace function public.deep_insight_question_payload(q public.deep_insight_questions)
returns jsonb language sql immutable security invoker set search_path='' as $$
  select jsonb_build_object('id',q.id,'lane',q.lane,'theme',q.theme,'question_text',q.question_text,
    'issued_on',q.issued_on,'answer_text',q.answer_text,'answered_at',q.answered_at)
    || case when q.answered_at is not null then jsonb_build_object('answer_revision',q.answer_revision)
            else '{}'::jsonb end
  where q.id is not null;
$$;

-- Only this RPC can revise an answered question. The existing first-answer
-- RPC still rejects replacement, even if an older client retries a write.
create function public.deep_insight_edit_answer_and_refresh(
  p_user_id uuid, p_question_id uuid, p_answer_text text, p_expected_revision integer,
  p_consent_version text, p_consent_revision integer
) returns jsonb language plpgsql volatile security definer set search_path='' as $$
declare
  q public.deep_insight_questions;
  queued_at timestamptz;
begin
  if p_expected_revision is null or p_expected_revision < 0 or p_answer_text is null
     or char_length(p_answer_text)>2000 or p_answer_text !~ '[^[:space:]]' then
    raise sqlstate '22023' using message='deep_insight_request_invalid';
  end if;
  if p_consent_version is null or p_consent_revision is null then
    raise sqlstate '42501' using message='health_consent_required';
  end if;
  perform emlis_health_consent.lock_grant(p_user_id,p_consent_version,p_consent_revision);
  perform pg_advisory_xact_lock(hashtextextended('deep-insight:' || p_user_id::text,0));
  if not public.deep_insight_lock_paid_plan(p_user_id) then
    raise sqlstate '42501' using message='deep_insight_paid_plan_required';
  end if;
  select * into q from public.deep_insight_questions
    where user_id=p_user_id and id=p_question_id and answered_at is not null for update;
  if not found then
    raise sqlstate 'P0002' using message='deep_insight_question_unavailable';
  end if;
  if q.lane='records' and public.subscription_effective_tier(p_user_id) is distinct from 'premium' then
    raise sqlstate '42501' using message='deep_insight_records_locked';
  end if;
  -- A duplicate request after a lost acknowledgement is safe only for
  -- the same text on this revision or the immediately following revision.
  if q.answer_text=p_answer_text and p_expected_revision in (q.answer_revision,q.answer_revision-1) then
    return jsonb_build_object('question',public.deep_insight_question_payload(q));
  end if;
  if p_expected_revision<>q.answer_revision then
    raise sqlstate '23505' using message='deep_insight_answer_conflict';
  end if;

  update public.deep_insight_questions set answer_text=p_answer_text,answer_revision=answer_revision+1
    where id=q.id and user_id=p_user_id returning * into strict q;

  -- The cumulative snapshot, IF and Piece commitments include answer_text.
  -- Rebuild only the current map, without putting private text in the job.
  queued_at := clock_timestamp();
  insert into public.astor_jobs as j(job_key,job_type,user_id,payload,status,priority,run_after,
      attempts,max_attempts,updated_at,health_consent_version,health_consent_revision)
    values ('myprofile_latest_refresh:'||p_user_id::text,'myprofile_latest_refresh_v1',p_user_id,
      jsonb_build_object('trigger','deep_insight_answer','force',true,'requested_at',queued_at),
      'queued',50,queued_at,0,8,queued_at,p_consent_version,p_consent_revision)
  on conflict(job_key) do update set
    health_consent_version=excluded.health_consent_version,
    health_consent_revision=excluded.health_consent_revision,
    payload=excluded.payload,
    status=case when j.status='running' then j.status else excluded.status end,
    run_after=case when j.status='running' or (j.status='queued' and
      j.last_error in ('analysis_model_rate_limited','analysis_model_provider_busy'))
      then j.run_after else excluded.run_after end,
    attempts=case when j.status in ('queued','running') then j.attempts else excluded.attempts end,
    max_attempts=case when j.status in ('queued','running') then j.max_attempts else excluded.max_attempts end,
    priority=greatest(j.priority,excluded.priority),
    last_error=case when j.status='running' then 'map_updated_while_running'
                    when j.status='queued' then j.last_error end,
    worker_id=case when j.status='running' then j.worker_id end,
    started_at=case when j.status='running' then j.started_at end,
    finished_at=null, updated_at=greatest(excluded.updated_at,j.updated_at+interval '1 microsecond')
  where j.user_id=excluded.user_id and j.job_type=excluded.job_type
    and j.status in ('queued','running','done','failed')
    and (j.status not in ('queued','running') or
      (j.health_consent_version=p_consent_version and j.health_consent_revision=p_consent_revision));
  if not found then
    raise exception 'deep_insight_map_queue_unavailable';
  end if;
  return jsonb_build_object('question',public.deep_insight_question_payload(q));
end;
$$;

revoke all on function public.deep_insight_edit_answer_and_refresh(uuid,uuid,text,integer,text,integer)
  from public,anon,authenticated;
grant execute on function public.deep_insight_edit_answer_and_refresh(uuid,uuid,text,integer,text,integer)
  to service_role;

commit;
