-- Only for the private PostgreSQL 17 fixture created by resident_loop.
-- The fixture has a single synthetic owner and immutable input per period.
begin;
do $$ begin
    if current_database() not in ('emlis_disposable_loop','emlis_disposable_held')
       or to_regclass('resident.jobs') is null or to_regclass('resident.snapshots') is null
       or current_setting('application_name') <> 'emlis-resident-prepare'
       or to_regclass('pg_temp.emlis_rejoin_init') is null then
        raise exception 'isolated rejoin fixture required';
    end if;
end $$;

create function public.emlis_store_claimed_snapshot(p_claim jsonb, p_row jsonb)
returns text language plpgsql security invoker set search_path='' as $$
declare
    owner resident.jobs%rowtype;
    wanted_variant text := p_row->>'snapshot_type';
    period text := p_claim->>'scope';
    previous jsonb;
begin
    if wanted_variant is null or wanted_variant not in ('internal','public')
       or period is null or period is distinct from p_row->>'scope'
       or p_claim->>'job_type' is distinct from 'snapshot_generate_v1'
       or nullif(p_claim->>'worker_id','') is null
       or p_claim->>'user_id' is distinct from p_row->>'user_id'
       or nullif(p_row->>'source_hash','') is null
       or jsonb_typeof(p_row->'payload') is distinct from 'object' then
        return 'rejected';
    end if;
    -- Compare the claim and save under the same row lock. A competing
    -- claim, reschedule, or enqueue cannot interleave these two operations.
    select * into owner from resident.jobs j
        where j.job_key=p_claim->>'job_key' and j.job_type=p_claim->>'job_type'
          and j.status='running' and j.user_id=(p_claim->>'user_id')::uuid
          and j.worker_id=p_claim->>'worker_id'
          and j.started_at=(p_claim->>'started_at')::timestamptz
          and j.updated_at=(p_claim->>'updated_at')::timestamptz
          and j.attempts=(p_claim->>'attempts')::int and j.attempts>0
          and j.payload->>'scope'=period
        for update;
    if not found then return 'rejected'; end if;
    insert into resident.snapshots(scope,variant,actor,item)
        values(period,wanted_variant,owner.worker_id,p_row) on conflict(scope,variant) do nothing;
    if found then return 'stored'; end if;
    select item into previous from resident.snapshots s
        where s.scope=period and s.variant=wanted_variant;
    if previous->>'source_hash'=p_row->>'source_hash'
       and previous->>'user_id'=p_row->>'user_id'
       and previous->'payload'=p_row->'payload' then return 'unchanged'; end if;
    return 'rejected';
end $$;
revoke all on function public.emlis_store_claimed_snapshot(jsonb,jsonb) from public;
commit;
