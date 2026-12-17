-- Read-only counts and source fingerprint. Run as database administrator.
-- No input text, user ID, token, delivery payload, job key, or function body leaves PostgreSQL.
with routines as (
    select p.oid,p.proname,pg_get_functiondef(p.oid) as definition
      from pg_proc p where p.pronamespace='public'::regnamespace
      and (starts_with(p.proname,'emlis_cloud_') or p.proname='emlis_keep_aggregate_deadline')
), queue as (
    select count(*) filter (where status='running') as running,
           count(*) filter (where status='queued' and run_after<=statement_timestamp()) as due,
           count(*) filter (where status='queued' and run_after>statement_timestamp()) as deferred,
           count(*) filter (where status='failed' and updated_at>=statement_timestamp()-interval '24 hours') as failed_24h,
           count(*) filter (where last_error='native_dispatch_unconfirmed') as native_unconfirmed,
           count(*) filter (where status is null or status not in ('running','queued','done','failed','cancelled','canceled')
                           or (status='queued' and run_after is null)) as review_status
      from public.astor_jobs
), grants as (
    select count(*) as routines,
           count(*) filter (where has_function_privilege('anon',oid,'execute')
                          or has_function_privilege('authenticated',oid,'execute')) as client_access,
           count(*) filter (where has_function_privilege('service_role',oid,'execute')
                          and starts_with(proname,'emlis_cloud_')) as server_access,
           encode(sha256(convert_to(string_agg(definition,E'\n' order by proname collate "C"),'UTF8')),'hex') as source_sha256
      from routines
)
select grants.*,queue.*,
       (select tgenabled from pg_trigger where tgrelid='public.astor_jobs'::regclass
              and tgname='emlis_keep_aggregate_deadline') as aggregate_trigger,
       (select count(*) from public.emlis_input_threads where active_attempt_id is not null) as active_attempts,
       (select count(*) from public.emlis_input_threads where active_attempt_id is not null
              and processing_deadline_at<=statement_timestamp()) as expired_attempts,
       (select count(*) from emlis_delivery.initial where state<>'done') as replies_open,
       (select count(*) from emlis_delivery.effects where state<>'done') as effects_open,
       (select count(*) from emlis_delivery.native n left join public.astor_jobs a using(job_key)
              where a.status is distinct from 'done') as notices_open,
       (select count(*) from emlis_delivery.schedule where finished_at is null) as slots_unconfirmed,
       (select count(*) from emlis_delivery.push_bundle where finished_at is null) as bundles_unconfirmed
from grants cross join queue;
