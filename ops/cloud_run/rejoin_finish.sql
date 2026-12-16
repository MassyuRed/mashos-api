-- Disposable single-owner fixture only. Preserve both reservation inputs in
-- the same transaction as completion, even if the reply to the worker is lost.
begin;
do $$ begin
    if current_database() not in ('emlis_disposable_loop','emlis_disposable_held')
       or to_regclass('resident.jobs') is null or to_regclass('resident.snapshots') is null
       or current_setting('application_name') <> 'emlis-resident-prepare'
       or to_regclass('pg_temp.emlis_rejoin_init') is null then
        raise exception 'isolated rejoin fixture required';
    end if;
end $$;

create table resident.period_outbox(
    job_key text primary key, snapshot_id uuid not null references resident.snapshots(id),
    intents jsonb not null, confirmed_at timestamptz);
revoke all on resident.period_outbox from public;

create function resident.keep_period_analysis() returns trigger
language plpgsql security invoker set search_path='' as $$
declare
    sc text := new.payload->>'scope';
    published resident.snapshots%rowtype;
    common jsonb;
    basis jsonb;
    a jsonb;
    b jsonb;
    k text;
begin
    -- This rehearsal exercises only nonempty daily, weekly and monthly snapshots.
    if sc is null or sc !~ '^emotion_(daily|weekly|monthly):' then
        raise exception 'unsupported fixture scope';
    end if;
    select * into strict published from resident.snapshots s where s.scope=sc
        and s.variant='public' and s.item->>'user_id'=new.user_id::text;
    if not exists(select from resident.snapshots s where s.scope=sc
          and s.variant='internal' and s.item->>'user_id'=new.user_id::text) then
        raise exception 'incomplete pair';
    end if;
    k := 'analysis_emotion_structure_standard:' || new.user_id::text || ':' || sc || ':' ||
         (published.item->>'source_hash');
    common := jsonb_build_object('job_key',k,'job_type','analyze_emotion_structure_standard_v1',
        'user_id',new.user_id,'priority',18);
    basis := jsonb_build_object('source_hash',published.item->>'source_hash','scope',sc);
    a := basis || jsonb_build_object('trigger','material_snapshot_emotion_period',
        'snapshot_id',published.id,'requested_at',new.finished_at);
    b := basis || jsonb_build_object('trigger',new.job_type,'requested_at',new.payload->>'requested_at',
        'distribution_origin',coalesce((new.payload->>'distribution_origin')::boolean,false),
        'distribution_key',new.payload->'distribution_key');
    if jsonb_typeof(new.payload->'recover_deep_alignment') = 'object' then
        b := b || jsonb_build_object('recover_deep_alignment',new.payload->'recover_deep_alignment');
    end if;
    -- Identical replays leave the original acknowledgement intact.
    insert into resident.period_outbox(job_key,snapshot_id,intents) values(
        k, published.id, jsonb_build_array(common || jsonb_build_object('payload',a),
                                           common || jsonb_build_object('payload',b)))
        on conflict (job_key) do nothing;
    if not found and not exists(select from resident.period_outbox o where o.job_key=k
        and o.snapshot_id=published.id and o.intents#>'{1,payload}'=b) then
        raise exception 'incompatible analysis request';
    end if;
    return new;
end $$;
revoke all on function resident.keep_period_analysis() from public;
create trigger keep_period_analysis after update of status on resident.jobs
    for each row when (old.status='running' and new.status='done' and new.job_type='snapshot_generate_v1')
    execute function resident.keep_period_analysis();
commit;
