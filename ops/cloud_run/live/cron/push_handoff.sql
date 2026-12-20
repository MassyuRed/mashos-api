-- Read only. Take after the last Render task has finished and before enabling the
-- Tokyo schedule. Do not return user identifiers, message contents or destinations.
-- A restricted role can see an empty queue even when a delivery already
-- exists. Suppress all counts if any of the four sources is filtered.
with visibility as (
    select row_security_active('public.report_distribution_push_candidates'::regclass)
        or row_security_active('public.report_distribution_push_deliveries'::regclass)
        or row_security_active('emlis_delivery.schedule'::regclass)
        or row_security_active('emlis_delivery.push_bundle'::regclass) as rls_filtered
), waiting as (
    select c.user_id, c.distribution_key
    from public.report_distribution_push_candidates c
    where c.delivered_at is null
    group by c.user_id, c.distribution_key
), review as (
    select count(*) as pending_bundles,
           count(*) filter (where exists (
             select 1 from public.report_distribution_push_deliveries d
             where d.user_id=w.user_id and d.distribution_key=w.distribution_key
           ) or exists (
             select 1 from public.report_distribution_push_candidates c
             where c.user_id=w.user_id and c.distribution_key=w.distribution_key
               and c.delivered_at is not null
           )) as prior_delivery,
           count(*) filter (where user_id is null or distribution_key is null
                or distribution_key !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
                or not pg_input_is_valid(distribution_key,'date')) as invalid_bundles,
           (select count(*) from emlis_delivery.schedule where job='push') as tokyo_slots,
           (select count(*) from emlis_delivery.push_bundle) as tokyo_permits
    from waiting w
)
select to_char(statement_timestamp() at time zone 'Asia/Tokyo',
               'YYYY-MM-DD"T"HH24:MI:SS"+09:00"') as checked_at,
       r.pending_bundles, r.prior_delivery, r.invalid_bundles,
       r.tokyo_slots, r.tokyo_permits, v.rls_filtered
from visibility v left join review r on not v.rls_filtered;
