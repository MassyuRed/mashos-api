-- Read-only cutover check, one aggregate row. "accepted" means only that
-- the push service accepted the request, not that a device displayed it.
-- No VAPID key assumptions. Include every surviving subscription that was
-- registered and unexpired when the event was issued. Later joins do not count.
with web_jobs as (
  select job_key, job_type, user_id, payload->>'event_id' as event_ref, status
    from public.astor_jobs
   where job_type='send_web_push_v1' or starts_with(job_key,'web_push:')
), envelopes as (
  select e.id, e.expires_at, j.status,
         (j.job_type is distinct from 'send_web_push_v1' or e.id is null
          or j.user_id is distinct from e.owner_id
          or j.event_ref is distinct from e.id::text) as mismatch
    from public.web_push_events e
    full join web_jobs j on j.job_key='web_push:'||e.id::text
), expected as (
  select e.id as event_id, s.id as subscription_id,
         (e.expires_at<=statement_timestamp() or s.expires_at<=statement_timestamp()) is true as expired
    from public.web_push_events e
    join public.web_push_subscriptions s on s.owner_id=e.owner_id
      and s.registered_at<=e.created_at and (s.expires_at is null or s.expires_at>e.created_at)
), queue_counts as (
  select count(*) filter (where mismatch) as mismatched_jobs,
         count(*) filter (where status in ('queued','running')) as open_jobs,
         count(*) filter (where status='failed') as failed_jobs,
         count(*) filter (where status='done' and not mismatch) as settled_jobs,
         count(*) filter (where expires_at<=statement_timestamp()) as expired_events,
         count(*) filter (where id is not null and not exists
             (select from expected x where x.event_id=envelopes.id)) as no_target_evidence
    from envelopes
), device_counts as (
  select count(*) filter (where x.event_id is null) as mismatched_targets,
         count(*) filter (where d.state is null and not x.expired) as pending,
         count(*) filter (where d.state is null and x.expired) as expired_pending,
         count(*) filter (where d.state='claimed') as claimed,
         count(*) filter (where d.state='unknown') as unknown_results,
         count(*) filter (where d.state='retry' and d.attempts<5) as retry,
         count(*) filter (where d.state='retry' and d.attempts=5) as retry_exhausted,
         count(*) filter (where d.state='failed') as failed,
         count(*) filter (where d.state='accepted' and x.event_id is not null) as accepted
    from expected x full join public.web_push_deliveries d
      on d.event_id=x.event_id and d.subscription_id=x.subscription_id
), visibility as (
  select row_security_active('public.astor_jobs'::regclass)
      or row_security_active('public.web_push_events'::regclass)
      or row_security_active('public.web_push_subscriptions'::regclass)
      or row_security_active('public.web_push_deliveries'::regclass) as filtered
)
select (filtered or mismatched_jobs+open_jobs+failed_jobs+no_target_evidence+
        mismatched_targets+pending+expired_pending+claimed+unknown_results+retry+retry_exhausted+failed>0)
       as blocked, visibility.*, queue_counts.*, device_counts.*
  from queue_counts cross join device_counts cross join visibility
