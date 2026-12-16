-- Owner-only, one bounded batch against the disposable fixture. Counts only.
-- Time comes from this database. No operator-provided cutoff or user identifiers.
with fence as (
  update recovery_model.receipt_retention_clock
    set retired_through=greatest(retired_through,statement_timestamp())
    where singleton and to_regclass('pg_temp.offline_recovery_fixture') is not null
    returning retired_through
), expired as (
  select owner_id,submission_id from recovery_model.receipts r cross join fence
    where r.expires_at is not null and r.expires_at<=least(fence.retired_through,statement_timestamp())
      and substring(r.submission_id::text,15,1)='7'
      and substring(r.submission_id::text,20,1) in ('8','9','a','b')
      and r.expires_at=timestamptz 'epoch' +
        (('x'||left(replace(r.submission_id::text,'-',''),12))::bit(48)::bigint * interval '1 millisecond')
        + interval '48 hours'
    order by expires_at,owner_id,submission_id limit 500 for update of r skip locked
), removed as (
  delete from recovery_model.receipts r using expired x
    where r.owner_id=x.owner_id and r.submission_id=x.submission_id returning 1
)
select count(*)::int as retired from removed;
