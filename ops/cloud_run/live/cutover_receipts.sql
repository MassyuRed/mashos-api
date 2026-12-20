-- Post-transfer receipts only. The previous API was already stopped by 10:46 JST.
-- These counts cannot establish delivery of an absent event or a URL setting.
-- Stripe stores successful processing only. No entitlement or payment is inferred.
with scope as (
    select timestamptz '2026-12-20 10:46:00+09' as since,
           row_security_active('public.store_notification_log'::regclass)
           or row_security_active('public.emlis_stripe_webhook_events'::regclass) as filtered
), incoming as (
    select case
             when store='android' then 'Google Play'
             when store='ios' then case coalesce(payload#>>'{outer,data,environment}',
                     payload#>>'{outer,summary,environment}',payload#>>'{outer,appData,environment}')
                when 'Production' then 'Apple Production'
                when 'Sandbox' then 'Apple Sandbox'
                else 'Apple Unclassified' end end as channel,
           case when store='android' then jsonb_typeof(payload->'testNotification')='object'
                when store='ios' then payload#>>'{outer,notificationType}'='TEST' end as test_notice,
           store='ios' and payload#>>'{outer,version}'='2.0' as apple_v2,
           processed
      from public.store_notification_log cross join scope
     where received_at>=since and not filtered and store in ('android','ios')
    union all
    select 'Stripe Live',null::boolean,null::boolean,true
      from public.emlis_stripe_webhook_events cross join scope
     where processed_at>=since and not filtered and livemode
), channels(channel) as (values ('Google Play'),('Apple Production'),('Apple Sandbox'),
                               ('Apple Unclassified'),('Stripe Live'))
select c.channel,count(i.channel) as logged,
       count(*) filter (where i.processed is true) as completed,
       count(*) filter (where i.channel is not null and i.processed is not true) as unresolved,
       count(*) filter (where i.test_notice and i.processed is true) as tests_completed,
       count(*) filter (where i.apple_v2) as apple_v2_logged
  from channels c cross join scope s left join incoming i on i.channel=c.channel
 where not s.filtered group by c.channel order by c.channel;
