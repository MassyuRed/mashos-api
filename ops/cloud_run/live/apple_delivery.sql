-- Only counts leave PostgreSQL. This is evidence of past notifications, not
-- the selected App Store Connect version, current destination or entitlement.
with environments(env) as (values ('Production'), ('Sandbox'), ('Unclassified')),
received as (
    select processed,
           coalesce(payload#>>'{outer,data,environment}', payload#>>'{outer,summary,environment}',
                    payload#>>'{outer,appData,environment}') as source_env,
           payload#>>'{outer,version}' as version,
           payload#>>'{outer,notificationType}' as kind,
           case when payload#>>'{outer,signedDate}' ~ '^[0-9]{1,16}$'
                then (payload#>>'{outer,signedDate}')::bigint end as signed_ms,
           nullif(payload#>>'{transaction_info,originalTransactionId}', '') as series
      from public.store_notification_log where store = 'ios'
), events as (
    select *, case when source_env in ('Production','Sandbox') then source_env
                   else 'Unclassified' end as env
      from received
), totals as (
    select e.env, count(*) as received, count(*) filter (where e.version = '2.0') as version_2,
           count(*) filter (where e.processed is not true) as unconfirmed,
           count(*) filter (where e.processed is not true and e.env = 'Sandbox'
               and e.kind = 'DID_CHANGE_RENEWAL_STATUS' and e.version = '2.0' and exists (
                   select 1 from events x
                    where x.env = e.env and x.series = e.series and x.version = '2.0'
                      and x.processed and x.kind = 'EXPIRED' and x.signed_ms > e.signed_ms
               )) as unresolved_test_changes_with_later_expiry
      from events e group by e.env
)
select env, coalesce(received,0) as received, coalesce(version_2,0) as version_2,
       coalesce(unconfirmed,0) as unconfirmed,
       coalesce(unresolved_test_changes_with_later_expiry,0) as unresolved_test_changes_with_later_expiry
  from environments left join totals using (env) order by env;
