-- Owner-only fixture. No grants or production migrations.
do $$
begin
    if current_database() not in ('emlis_disposable_snapshot','emlis_disposable_held_snapshot')
       or current_setting('application_name') <> 'emlis-resident-prepare'
       or to_regclass('pg_temp.emlis_rejoin_init') is null
       or to_regclass('pg_temp.emlis_snapshot_trial') is null then
        raise exception 'isolated snapshot fixture required';
    end if;
end $$;

create table public.astor_jobs (
    job_key text primary key,
    job_type text not null,
    user_id uuid not null,
    payload jsonb not null default '{}',
    status text not null default 'queued' check (status in ('queued','running','done','failed')),
    priority integer not null default 0,
    run_after timestamptz not null default now(),
    attempts integer not null default 0,
    max_attempts integer not null default 8,
    worker_id text,
    started_at timestamptz,
    finished_at timestamptz,
    last_error text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
alter table public.astor_jobs enable row level security;

-- Keep incompatible or late routing data separately. Nothing consumes or
-- delivers these records automatically. Repeated submissions coalesce.
create table rehearsal.analysis_review (
    job_key text references public.astor_jobs,
    intent jsonb not null,
    seen_status text not null,
    created_at timestamptz not null default now(),
    primary key (job_key, intent)
);
alter table rehearsal.analysis_review enable row level security;
revoke all on public.astor_jobs, rehearsal.analysis_review from public;

create function public.emlis_reserve_period_analysis(p_row jsonb)
returns text language plpgsql security invoker set search_path = pg_catalog, pg_temp as $$
declare
    k text := p_row->>'job_key';
    uid uuid := (p_row->>'user_id')::uuid;
    jt text := p_row->>'job_type';
    src jsonb := p_row->'payload';
    sc text := src->>'scope';
    digest text := src->>'source_hash';
    snap text := src->>'snapshot_id';
    deep jsonb := src->'recover_deep_alignment';
    prior public.astor_jobs%rowtype;
    addition jsonb;
    old_snap text;
begin
    -- The two producers use different triggers. Only the time and the
    -- producer's name are immaterial for otherwise equivalent submissions.
    if (jt = 'analyze_emotion_structure_standard_v1'
        and k = 'analysis_emotion_structure_standard:' || uid::text || ':' || sc || ':' || digest
        and sc ~ '^emotion_((daily|weekly):[0-9]{4}-[0-9]{2}-[0-9]{2}|monthly:[0-9]{4}-[0-9]{2})$'
        and digest ~ '^[a-f0-9]{64}$' and jsonb_typeof(src->'source_hash') = 'string'
        and ((src->>'trigger' = 'material_snapshot_emotion_period'
              and snap is not null
              and src - array['trigger','scope','source_hash','requested_at','snapshot_id'] = '{}')
          or (src->>'trigger' = 'snapshot_generate_v1'
              and jsonb_typeof(src->'distribution_origin') = 'boolean'
              and src - array['trigger','scope','source_hash','requested_at','distribution_origin',
                              'distribution_key','recover_deep_alignment'] = '{}'))
        and (snap is null or (snap::uuid)::text = snap)
        and (src->>'distribution_key' is null or
             src->>'distribution_key' ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$')
        and (deep is null or deep = jsonb_build_object(
            'snapshot_id',(deep->>'snapshot_id')::uuid, 'source_hash',digest)
            and deep->>'snapshot_id' is not null)
    ) is not true then
        raise exception 'invalid period analysis identity';
    end if;

    insert into public.astor_jobs(job_key, job_type, user_id, payload, priority, run_after, max_attempts)
        values(k,jt,uid,src,(p_row->>'priority')::int,(p_row->>'run_after')::timestamptz,
               (p_row->>'max_attempts')::int)
        on conflict (job_key) do nothing;
    if found then
        return 'created';
    end if;

    -- The unique index serializes inserts. FOR UPDATE also serializes this
    -- comparison with claims, settlement and the other producer.
    select * into strict prior from public.astor_jobs where job_key = k for update;
    if (prior.user_id = uid and prior.job_type = jt
        and prior.payload->>'scope' = sc and prior.payload->>'source_hash' = digest) is not true then
        raise exception 'period analysis key collision';
    end if;
    old_snap := coalesce(prior.payload->>'snapshot_id',
                         prior.payload#>>'{recover_deep_alignment,snapshot_id}');
    snap := coalesce(snap,deep->>'snapshot_id');
    addition := jsonb_strip_nulls(src - array['trigger','requested_at','scope','source_hash']);
    if addition->'distribution_origin' = 'false' then
        addition := addition - 'distribution_origin';
    end if;
    if prior.status <> 'failed'
       and (old_snap is null or snap is null or old_snap = snap)
       and (prior.payload->>'distribution_key' is null or src->>'distribution_key' is null
            or prior.payload->>'distribution_key' = src->>'distribution_key')
       and (deep is null or prior.payload->>'recover_deep_alignment' is null
            or prior.payload->'recover_deep_alignment' = deep) then
        if prior.payload || addition = prior.payload then
            return 'duplicate';
        end if;
        if prior.status = 'queued' then
            update public.astor_jobs set payload = prior.payload || addition, updated_at = clock_timestamp()
                where job_key = k;
            return 'merged';
        end if;
    end if;
    -- A running worker uses updated_at for conditional completion. Even a
    -- timestamp-only write could cause a retry. Preserve all queue columns.
    insert into rehearsal.analysis_review(job_key,intent,seen_status)
        values(k,src - 'requested_at',prior.status) on conflict do nothing;
    return 'review';
end $$;
revoke all on function public.emlis_reserve_period_analysis(jsonb) from public;
