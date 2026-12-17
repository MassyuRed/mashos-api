-- Install after the delivery ledger and aggregate/install.sql.
-- Aggregate receipts and the corresponding ASTOR reservation commit together.
begin;
set local lock_timeout = '3s';
set local statement_timeout = '15s';

create function public.emlis_cloud_queue_aggregate(
    p_input_id uuid, p_kind text, p_token uuid, p_options jsonb
) returns boolean
language plpgsql security invoker set search_path = '' set timezone = 'UTC'
as $$
declare
    source public.emotions;
    requested timestamptz;
    queue_owner uuid;
    queue_key text;
    queue_type text;
    details jsonb;
    weight integer := 18;
    wait_seconds integer;
    zone text;
    activity_day text;
    cumulative boolean;
begin
    if p_kind is null or p_kind not in ('snapshot','map','global','account','ranking')
       or jsonb_typeof(p_options) is distinct from 'object'
       or jsonb_typeof(p_options->'delay') is distinct from 'number'
       or (p_options->>'delay') !~ '^[0-9]+$'
       or (p_kind in ('snapshot','map') and
           jsonb_typeof(p_options->'observed') is distinct from 'boolean') then
        return false;
    end if;
    wait_seconds := (p_options->>'delay')::integer;
    cumulative := p_options->'observed' = 'true'::jsonb;

    -- Locks the unmodified source and the unexpired assignment. Never take
    -- the identity or the reporting day from a caller's free-form payload.
    source := emlis_delivery.lock_effect(p_input_id, p_kind, p_token);
    if source.id is distinct from p_input_id or source.user_id is null
       or source.user_id::text is distinct from p_options->>'owner' then
        return false;
    end if;
    select requested_at into strict requested from emlis_delivery.effects
        where input_id=p_input_id and kind=p_kind and token=p_token;
    if requested is null or not isfinite(requested) then
        raise exception 'Invalid aggregate date';
    end if;
    queue_owner := source.user_id;
    details := jsonb_build_object('trigger','emotion_submit',
        'requested_at',to_char(requested,'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'));
    if p_kind <> 'map' then
        details := details || jsonb_build_object('debounce_seconds',wait_seconds);
    end if;
    if p_kind in ('global','ranking','account') then
        details := details || '{"phase":"rpc_kernel_v1"}'::jsonb;
    end if;

    case p_kind
        when 'global' then
            queue_owner := (p_options->>'system_user')::uuid;
            zone := nullif(p_options->>'timezone','');
            if zone is null or queue_owner is null then return false; end if;
            activity_day := to_char(timezone(zone,requested),'YYYY-MM-DD');
            queue_key := format('global_summary_refresh_v1:%s:%s',activity_day,translate(zone,'/ :','__'));
            queue_type := 'refresh_global_summary_v1';
            details := details || jsonb_build_object('actor_user_id',source.user_id,
                'activity_date',activity_day,'timezone',zone);
        when 'account' then
            queue_key := format('account_status_refresh_v1:%s',queue_owner);
            queue_type := 'refresh_account_status_v1';
            details := details || jsonb_build_object('target_user_id',queue_owner);
        when 'ranking' then
            queue_key := 'ranking_board_refresh_v1:emotions';
            queue_type := 'refresh_ranking_board_v1';
            details := details || '{"metric_key":"emotions"}'::jsonb;
        when 'map' then
            weight := 50;
            queue_key := format('myprofile_latest_refresh:%s',queue_owner);
            queue_type := 'myprofile_latest_refresh_v1';
            if cumulative then
                if coalesce(public.subscription_effective_tier(queue_owner),'free')
                   not in ('plus','premium') then return false; end if;
                details := details || '{"force":false}'::jsonb;
            end if;
        when 'snapshot' then
            weight := 20;
            queue_key := format('snapshot:%s:global:internal',queue_owner);
            queue_type := 'snapshot_generate_v1';
            details := details || '{"scope":"global"}'::jsonb;
            if cumulative and exists (
                select 1 from emlis_delivery.effects
                where input_id=p_input_id and kind='map' and state in ('done','skipped')
            ) then
                details := details || '{"cumulative_refresh_checked":true}'::jsonb;
            end if;
    end case;

    -- A concurrent inserter can win the same key. Let PostgreSQL serialize
    -- merges and evaluate all decisions against the version it locked.
    insert into public.astor_jobs as j
        (job_key,job_type,user_id,payload,priority,run_after,updated_at)
    values (queue_key,queue_type,queue_owner,details,weight,
            clock_timestamp()+make_interval(secs=>wait_seconds),clock_timestamp())
    on conflict (job_key) do update set
        user_id = excluded.user_id,
        status = case when j.status='running' then 'running' else 'queued' end,
        payload = case when j.status='running' and p_kind='map' then j.payload else excluded.payload end,
        priority = case when j.status='running' and p_kind='map' then j.priority
                        when j.status in ('done','failed') then excluded.priority
                        else greatest(j.priority,excluded.priority) end,
        -- install.sql holds the initial deadline for ordinary queued aggregates.
        run_after = case j.status when 'running' then j.run_after
                         when 'queued' then greatest(j.run_after,excluded.run_after)
                         else excluded.run_after end,
        attempts = case when j.status in ('done','failed') then 0 else j.attempts end,
        max_attempts = case when j.status in ('done','failed') then excluded.max_attempts else j.max_attempts end,
        worker_id = case when j.status='running' then j.worker_id end,
        started_at = case when j.status='running' then j.started_at end,
        finished_at = case when j.status='running' then j.finished_at end,
        last_error = case when j.status='running' and p_kind='map' then 'map_updated_while_running'
                          when j.status='running' then j.last_error end,
        updated_at = greatest(clock_timestamp(),j.updated_at+interval '1 microsecond')
    where j.job_type=excluded.job_type and (p_kind='ranking' or j.user_id=excluded.user_id)
      and not (p_kind='map' and j.status='queued' and (
          coalesce(j.last_error,'') in ('analysis_model_rate_limited','analysis_model_provider_busy')
          or j.payload @> '{"force":true}'::jsonb));

    -- ON CONFLICT locks the row even when its WHERE condition is false.
    -- Only a protected reservation owned by the correct user satisfies this input.
    if not found and not (p_kind='map' and exists (
        select 1 from public.astor_jobs
        where job_key=queue_key and job_type=queue_type and user_id=queue_owner and status='queued'
          and (last_error in ('analysis_model_rate_limited','analysis_model_provider_busy')
               or payload @> '{"force":true}'::jsonb)
    )) then
        raise exception 'Incompatible aggregate reservation';
    end if;
    update emlis_delivery.effects
        set state='done', token=null, expires_at=null
        where input_id=p_input_id and kind=p_kind and token=p_token
          and expires_at > clock_timestamp();
    if not found then
        raise exception 'Aggregate assignment expired';
    end if;
    return true;
end
$$;

revoke all on function public.emlis_cloud_queue_aggregate(uuid,text,uuid,jsonb)
    from public, anon, authenticated;
grant execute on function public.emlis_cloud_queue_aggregate(uuid,text,uuid,jsonb) to service_role;
commit;
