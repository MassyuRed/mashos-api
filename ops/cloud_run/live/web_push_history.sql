-- Drill down on missing Web Push events at cutover, without replaying anything.
-- This is not a delivery receipt and never overrides tests/web_push_state.sql.
-- Events normally expire after 24h and become eligible for pruning 24h later.
-- We cannot infer *why* an individual event disappeared.
with missing as (
    select j.status, j.attempts,
           (j.job_type='send_web_push_v1'
            and j.job_key ~ '^web_push:[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$'
            and j.payload=jsonb_build_object('event_id',substr(j.job_key,10))
            and j.user_id is not null and j.status='done' and j.last_error is null
            and j.attempts between 1 and j.max_attempts and j.max_attempts=5
            and isfinite(j.created_at) and j.created_at<=j.started_at
            and j.started_at<=j.finished_at and j.run_after=j.finished_at
            and j.finished_at<=j.updated_at
            and j.updated_at<statement_timestamp()-interval '48 hours'
            and not exists (
                select from public.web_push_deliveries d
                 where 'web_push:'||d.event_id::text=j.job_key
            )) is true as old_done
      from public.astor_jobs j
     where (j.job_type='send_web_push_v1' or starts_with(j.job_key,'web_push:'))
       and not exists (
           select from public.web_push_events e where 'web_push:'||e.id::text=j.job_key
       )
), visibility as (
    select row_security_active('public.astor_jobs'::regclass)
        or row_security_active('public.web_push_events'::regclass)
        or row_security_active('public.web_push_deliveries'::regclass) as filtered
)
select count(*) as missing_events,
       count(*) filter (where old_done and not filtered) as old_done_without_receipt,
       count(*) filter (where old_done and not filtered and attempts>1) as old_multiple_attempts,
       count(*) filter (where not old_done or filtered) as other_missing,
       count(*) filter (where status in ('queued','running')) as open_missing,
       (select filtered from visibility) as history_filtered
  from missing cross join visibility
