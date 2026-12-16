-- Disposable PG17 receiver. No changes to the shared/public project.
do $$ begin
    if current_database() not in ('emlis_disposable_snapshot','emlis_disposable_held_snapshot')
       or current_setting('application_name') <> 'emlis-resident-prepare'
       or to_regclass('pg_temp.emlis_rejoin_init') is null
       or to_regclass('pg_temp.emlis_pair_init') is null
       or exists(select from public.astor_jobs) then
        raise exception 'empty isolated period queue required';
    end if;
end $$;

-- Guard generic writes as well as the RPC path. A complete pair has an
-- explicit route flag even when distribution is turned off.
alter table public.astor_jobs add constraint standard_requires_pair check (
    (job_type <> 'analyze_emotion_structure_standard_v1'
     and job_key not like 'analysis_emotion_structure_standard:%') or (
        job_type = 'analyze_emotion_structure_standard_v1'
        and job_key = 'analysis_emotion_structure_standard:' || user_id::text || ':' ||
            (payload->>'scope') || ':' || (payload->>'source_hash')
        and (payload->>'snapshot_id')::uuid is not null
        and jsonb_typeof(payload->'distribution_origin')='boolean'
        and (payload->'distribution_origin'='false' or
             payload->>'distribution_key' ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$')
    ) is true
);

-- A single legacy callback can acknowledge an equivalent completed
-- reservation but cannot create one. Only a whole, saved outbox pair may
-- insert. No first partial row is visible, even to a racing consumer.
create or replace function public.emlis_reserve_period_analysis(p_row jsonb)
returns text language plpgsql security invoker set search_path=pg_catalog, pg_temp as $$
declare
    paired boolean := jsonb_typeof(p_row)='array';
    parts jsonb := case when paired then p_row else jsonb_build_array(p_row) end;
    a jsonb := parts->0;
    k text := a->>'job_key';
    uid uuid := (a->>'user_id')::uuid;
    kind text := a->>'job_type';
    sc text := a#>>'{payload,scope}';
    digest text := a#>>'{payload,source_hash}';
    part jsonb;
    src jsonb;
    material jsonb;
    route jsonb;
    merged jsonb;
    saved public.astor_jobs%rowtype;
begin
    if (jsonb_array_length(parts) = case when paired then 2 else 1 end
        and kind='analyze_emotion_structure_standard_v1'
        and sc ~ '^emotion_((daily|weekly):[0-9]{4}-[0-9]{2}-[0-9]{2}|monthly:[0-9]{4}-[0-9]{2})$'
        and digest ~ '^[a-f0-9]{64}$'
        and k='analysis_emotion_structure_standard:' || uid::text || ':' || sc || ':' || digest
        ) is not true then
        raise exception 'invalid analysis identity';
    end if;
    for part in select value from jsonb_array_elements(parts) loop
        src := part->'payload';
        if (part->>'job_key'=k and part->>'job_type'=kind and part->>'user_id'=uid::text
            and part->'priority'='18'::jsonb and coalesce(part->'max_attempts','8'::jsonb)='8'::jsonb
            and src->'scope'=to_jsonb(sc) and src->'source_hash'=to_jsonb(digest)
            and jsonb_typeof(src->'trigger')='string'
            ) is not true then
            raise exception 'different analysis requests';
        end if;
        if src->>'trigger'='material_snapshot_emotion_period' and material is null
           and (src->>'snapshot_id')::uuid::text=src->>'snapshot_id'
           and src-array['trigger','scope','source_hash','requested_at','snapshot_id']='{}' then
            material := src;
        elsif src->>'trigger'='snapshot_generate_v1' and route is null
           and jsonb_typeof(src->'distribution_origin')='boolean'
           and ((src->'distribution_origin'='false' and src->>'distribution_key' is null)
                or (src->>'distribution_key')::date::text=src->>'distribution_key')
           and (not src ? 'recover_deep_alignment' or
                (src#>>'{recover_deep_alignment,snapshot_id}' is not null and
                 src->'recover_deep_alignment'=jsonb_build_object(
                   'snapshot_id',(src#>>'{recover_deep_alignment,snapshot_id}')::uuid,'source_hash',digest)))
           and src-array['trigger','scope','source_hash','requested_at','distribution_origin',
                         'distribution_key','recover_deep_alignment']='{}' then
            route := src;
        else
            raise exception 'invalid or repeated analysis input';
        end if;
    end loop;
    if paired then
        if material is null or route is null or
           (route ? 'recover_deep_alignment' and
            route#>>'{recover_deep_alignment,snapshot_id}' is distinct from material->>'snapshot_id') then
            raise exception 'incompatible snapshot and distribution inputs';
        end if;
        merged := (a->'payload') || ((parts->1->'payload') - array['trigger','requested_at']);
        insert into public.astor_jobs(job_key,job_type,user_id,payload,priority,max_attempts)
            values(k,kind,uid,merged,18,8) on conflict(job_key) do nothing;
        if found then
            return 'created';
        end if;
    end if;

    select * into saved from public.astor_jobs where job_key=k for update;
    if not found then
        -- No individual callback is a receipt for a complete reservation.
        return 'review';
    end if;
    if saved.status <> 'failed' and saved.job_type=kind and saved.user_id=uid
       and saved.priority=18 and saved.max_attempts=8 and
       (case when paired then
           (saved.payload - array['trigger','requested_at']) = (merged - array['trigger','requested_at'])
        when route is not null then
           (saved.payload - array['trigger','requested_at','snapshot_id']) = (route - array['trigger','requested_at'])
        else
           saved.payload->'snapshot_id'=material->'snapshot_id'
        end) then
        return 'duplicate';
    end if;
    -- Do not mutate a claimed or completed job, or its optimistic version.
    insert into rehearsal.analysis_review(job_key,intent,seen_status)
        values(k, coalesce(merged,src) - array['requested_at','trigger'],saved.status)
        on conflict do nothing;
    return 'review';
end $$;
revoke all on function public.emlis_reserve_period_analysis(jsonb) from public;
