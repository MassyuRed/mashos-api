-- Additive, service-only pattern ingestion. Install after the effect lease
-- functions. No bulk processing, no changes to the existing storage grants.
begin;
set local lock_timeout = '3s';
set local statement_timeout = '15s';

-- Bind the snapshot to one input and lease. Include the update timestamp so
-- that even a concurrent change that restores the old values invalidates it.
create function emlis_delivery.pattern_version(
    p_entry public.emotions, p_token uuid, p_stored public.mymodel_structure_patterns
) returns text language sql stable security invoker set search_path='' set timezone='UTC' as $$
    select encode(sha256(convert_to(jsonb_build_object(
        'owner', p_entry.user_id, 'input', p_entry.id, 'lease', p_token,
        'previous', to_jsonb(p_stored)
    )::text, 'UTF8')), 'hex')
$$;

create function public.emlis_cloud_pattern_snapshot(p_input_id uuid, p_token uuid)
returns jsonb language plpgsql security invoker set search_path='' as $$
declare
    entry public.emotions;
    stored public.mymodel_structure_patterns;
begin
    entry := emlis_delivery.lock_effect(p_input_id, 'ingest', p_token);
    if entry.user_id is null then return null; end if;
    select * into stored from public.mymodel_structure_patterns where user_id=entry.user_id;
    if found and jsonb_typeof(stored.structures) is distinct from 'object' then return null; end if;
    return jsonb_build_object(
        'revision', emlis_delivery.pattern_version(entry,p_token,stored),
        'structures', coalesce(stored.structures,'{}'::jsonb));
end $$;

create function public.emlis_cloud_pattern_commit(
    p_input_id uuid, p_token uuid, p_revision text, p_structures jsonb
) returns boolean language plpgsql security invoker set search_path='' set timezone='UTC' as $$
declare
    entry public.emotions;
    stored public.mymodel_structure_patterns;
    current_map jsonb;
    item record;
    old_entry jsonb;
    prior_events jsonb;
    events jsonb;
    latest jsonb;
    source_time text;
    source_instant timestamptz;
begin
    if jsonb_typeof(p_structures) is distinct from 'object' or p_revision is null then
        return false;
    end if;
    entry := emlis_delivery.lock_effect(p_input_id, 'ingest', p_token);
    if entry.user_id is null then return false; end if;
    select original_time,requested_at into source_time,source_instant
        from emlis_delivery.effects where input_id=p_input_id and kind='ingest' and token=p_token;
    if not found then return false; end if;
    select * into stored from public.mymodel_structure_patterns
        where user_id=entry.user_id for update;
    if emlis_delivery.pattern_version(entry,p_token,stored) is distinct from p_revision then
        return false;
    end if;
    current_map := coalesce(stored.structures,'{}'::jsonb);
    if jsonb_typeof(current_map)<>'object' or not (p_structures ?& array(select jsonb_object_keys(current_map))) then
        return false;
    end if;

    -- The Python matcher adds exactly one event to each matching structure,
    -- retaining up to 49 prior events unchanged. Never permit a stale writer
    -- to replace old excerpts, remove their privacy flags or change timestamps.
    for item in select k,v from jsonb_each(p_structures) as proposed(k,v)
                where v is distinct from current_map->k loop
        old_entry := current_map->item.k;
        prior_events := coalesce(old_entry->'triggers','[]'::jsonb);
        events := item.v->'triggers';
        if jsonb_typeof(prior_events) is distinct from 'array'
           or jsonb_typeof(events) is distinct from 'array'
           or jsonb_typeof(item.v->'stats'->'count') is distinct from 'number' then
            return false;
        end if;
        latest := events->-1;
        if jsonb_typeof(latest) is distinct from 'object'
           or latest - array['ts','emotion','intensity','score','is_secret','memo_excerpt'] <> '{}'::jsonb
           or jsonb_typeof(latest->'score') is distinct from 'number'
           or jsonb_typeof(item.v#>'{stats,avg_score}') is distinct from 'number'
           or jsonb_typeof(item.v#>'{stats,avg_intensity}') is distinct from 'number'
           or ((item.v->'stats') - array['count','avg_score','avg_intensity']) is distinct from
              coalesce((old_entry->'stats') - array['count','avg_score','avg_intensity'],'{}'::jsonb)
           or jsonb_array_length(events) not between 1 and 50
           or (events - (-1)) is distinct from
              (select coalesce(jsonb_agg(v order by i),'[]'::jsonb)
                 from jsonb_array_elements(prior_events) with ordinality as t(v,i)
                 where i > jsonb_array_length(prior_events)-49)
           or latest->'is_secret' is distinct from to_jsonb(entry.is_secret)
           or latest->>'memo_excerpt' is distinct from left(coalesce(entry.memo,''),80)
           or latest->>'ts' is null
           or (source_time is not null and latest->>'ts' is distinct from source_time)
           or (latest->>'ts')::timestamptz is distinct from source_instant
           or item.v->>'last_updated' is distinct from latest->>'ts'
           or (item.v#>>'{stats,count}')::bigint <> coalesce((old_entry#>>'{stats,count}')::bigint,0)+1
           or (item.v - array['stats','triggers','last_updated']) is distinct from
              coalesce(old_entry - array['stats','triggers','last_updated'],jsonb_build_object('structure_key',item.k))
        then return false; end if;
    end loop;

    if p_structures <> current_map then
        if stored.user_id is null then
            -- A competing first writer is a version conflict, not an upsert.
            insert into public.mymodel_structure_patterns(user_id,structures,updated_at)
                values (entry.user_id,p_structures,clock_timestamp()) on conflict (user_id) do nothing;
        else
            update public.mymodel_structure_patterns
               set structures=p_structures,updated_at=clock_timestamp() where user_id=entry.user_id;
        end if;
        if not found then return false; end if;
    end if;
    -- The lease may have expired while waiting for another writer. Abort
    -- both changes if the final check fails. A no-match closes just its job.
    update emlis_delivery.effects set state='done',token=null,expires_at=null
        where input_id=p_input_id and kind='ingest' and state='leased' and token=p_token
          and expires_at>clock_timestamp();
    if not found then
        raise exception 'Pattern lease no longer active' using errcode='40001';
    end if;
    return true;
end $$;

revoke all on function emlis_delivery.pattern_version(public.emotions,uuid,public.mymodel_structure_patterns),
    public.emlis_cloud_pattern_snapshot(uuid,uuid),
    public.emlis_cloud_pattern_commit(uuid,uuid,text,jsonb) from public,anon,authenticated;
grant execute on function emlis_delivery.pattern_version(public.emotions,uuid,public.mymodel_structure_patterns),
    public.emlis_cloud_pattern_snapshot(uuid,uuid),
    public.emlis_cloud_pattern_commit(uuid,uuid,text,jsonb) to service_role;
notify pgrst,'reload schema';
commit;
