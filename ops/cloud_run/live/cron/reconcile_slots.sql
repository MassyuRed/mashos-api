-- Read-only. Compare the edges against the agreed first and latest due JST slots.
-- A zero internal gap does not prove that any job started, or that a device received a push.
with cadence(job, period) as (
    values ('push', interval '5 minutes'), ('daily', interval '24 hours')
), totals as (
    select c.job, c.period,
           min(s.slot_at) as first_slot, max(s.slot_at) as last_slot,
           count(s.slot_at) as started,
           count(s.finished_at) as finished,
           count(*) filter (where s.finished_at is null and s.hold_until > statement_timestamp()) as in_flight,
           count(*) filter (where s.finished_at is null and s.hold_until <= statement_timestamp()) as expired,
           count(*) filter (where s.slot_at <> date_bin(c.period, s.slot_at,
               timestamptz '2000-01-01 00:00:00+09')) as misaligned
      from cadence c left join emlis_delivery.schedule s using (job)
     group by c.job, c.period
)
select job,
       to_char(first_slot at time zone 'Asia/Tokyo', 'YYYY-MM-DD"T"HH24:MI:SS"+09:00"') as first_jst,
       to_char(last_slot at time zone 'Asia/Tokyo', 'YYYY-MM-DD"T"HH24:MI:SS"+09:00"') as last_jst,
       started, finished, in_flight, expired, misaligned,
       case when misaligned = 0 and started > 0 then
           (extract(epoch from last_slot - first_slot) / extract(epoch from period))::bigint + 1 - started
       end as missing_between
  from totals order by job;
