BEGIN;

CREATE OR REPLACE FUNCTION public.emlis_cloud_save(p_user_id uuid, p_input_id uuid, p_record jsonb, p_submission_id uuid, p_fingerprint text, p_read_only boolean)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
 SET "TimeZone" TO 'UTC'
AS $function$
declare
    row_data public.emotions;
    job emlis_delivery.initial;
    target uuid := p_input_id;
    fresh boolean := false;
    issued timestamptz;
    received timestamptz;
    plan text;
    conflict constant jsonb := '{"conflict":true}'::jsonb;
begin
    if p_user_id is null or p_input_id is null or p_read_only is null
       or (p_submission_id is null) <> (p_fingerprint is null) then
        raise exception 'Invalid submission' using errcode='22023';
    end if;
    if p_submission_id is not null then
        if p_fingerprint !~ '^[a-f0-9]{64}$' or substr(p_submission_id::text,15,1) not in ('4','7')
           or substr(p_submission_id::text,20,1) not in ('8','9','a','b') then
            return conflict;
        end if;
        if substr(p_submission_id::text,15,1)='7' then
            issued := timestamptz 'epoch' + ('x'||left(replace(p_submission_id::text,'-',''),12))::bit(48)::bigint
                      * interval '1 millisecond';
            if issued > clock_timestamp()+interval '5 minutes'
                or issued <= clock_timestamp()-interval '48 hours' then return conflict; end if;
        end if;
        if not p_read_only then
            insert into emlis_delivery.submissions(owner_id,submission_id,input_id)
                values(p_user_id,p_submission_id,p_input_id) on conflict (owner_id,submission_id) do nothing;
            fresh := found;
        end if;
        if not fresh then
            select input_id into target from emlis_delivery.submissions
                where owner_id=p_user_id and submission_id=p_submission_id;
            if not found then return null; end if;
            if target is null then return conflict; end if;
        end if;
    else
        fresh := not p_read_only;
    end if;
    if fresh then
        if jsonb_typeof(p_record) is distinct from 'object'
           or p_record - array['created_at','emotions','memo','memo_action','category','emotion_details',
                    'emotion_strength_avg','is_secret','receive_emlis_questions','notify_followers'] <> '{}'::jsonb
           or (p_record ? 'notify_followers' and jsonb_typeof(p_record->'notify_followers') is distinct from 'boolean')
           or jsonb_typeof(p_record->'is_secret') is distinct from 'boolean'
           or jsonb_typeof(p_record->'receive_emlis_questions') is distinct from 'boolean' then
            raise exception 'Invalid diary shape' using errcode='22023';
        end if;
        row_data := jsonb_populate_record(null::public.emotions,p_record);
        if row_data.created_at is null or coalesce(cardinality(row_data.emotions),0)=0 then
            raise exception 'Missing diary fields' using errcode='22023';
        end if;
        row_data.created_at := (p_record->>'created_at')::timestamptz at time zone 'UTC';
        received := clock_timestamp();
        if row_data.created_at > (received at time zone 'UTC') then
            row_data.created_at := received at time zone 'UTC';
            p_record := jsonb_set(p_record, '{created_at}', to_jsonb(received));
        end if;
        insert into public.emotions(id,user_id,emotions,memo,memo_action,category,emotion_details,
                                   created_at,emotion_strength_avg,is_secret,receive_emlis_questions)
            values(p_input_id,p_user_id,row_data.emotions,row_data.memo,row_data.memo_action,row_data.category,
                   row_data.emotion_details,row_data.created_at,row_data.emotion_strength_avg,row_data.is_secret,
                   row_data.receive_emlis_questions) returning * into row_data;
        perform 1 from public.profiles where id=p_user_id for share;
        plan := public.subscription_effective_tier(p_user_id);
        insert into emlis_delivery.initial(input_id,owner_id,source_hash,tier,state,fingerprint)
            values(p_input_id,p_user_id,sha256(convert_to(to_jsonb(row_data)::text,'UTF8')),plan,
                case when public.emlis_parent_visible(row_data.created_at,plan,clock_timestamp())
                     then 'waiting' else 'inspect' end,p_fingerprint)
            returning * into job;
        insert into emlis_delivery.effects(input_id,kind,requested_at,original_time)
            select row_data.id,k,(p_record->>'created_at')::timestamptz,p_record->>'created_at'
            from unnest(array['map','notify','ingest','snapshot','account','global']) k
            where k<>'notify' or (p_record->'notify_followers'='true'::jsonb and not row_data.is_secret and
                exists(select from jsonb_array_elements(row_data.emotion_details) f
                       where f->>'type' in ('喜び','怒り','悲しみ','平穏','不安')));
    else
        select * into row_data from public.emotions where user_id=p_user_id and id=target;
        if not found then
            if p_submission_id is null then return null; end if;
            return conflict;
        end if;
        select * into job from emlis_delivery.initial where input_id=target and owner_id=p_user_id;
        if not found or job.fingerprint is distinct from p_fingerprint
           or job.source_hash <> sha256(convert_to(to_jsonb(row_data)::text,'UTF8')) then return conflict; end if;
    end if;
    return jsonb_build_object('inserted',to_jsonb(row_data),'queued',job.state<>'inspect',
                              'first_request',target=p_input_id);
end $function$;

CREATE OR REPLACE FUNCTION public.emlis_cloud_take_effect(p_worker_id uuid, p_request_id uuid, p_recover boolean)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
 SET "TimeZone" TO 'UTC'
AS $function$
declare
    item emlis_delivery.effects;
    e public.emotions;
    secret uuid := gen_random_uuid();
    output jsonb;
begin
    if p_worker_id is null or p_request_id is null or p_recover is null then
        raise exception 'Missing follow-up identity' using errcode='22023';
    end if;
    if p_recover then
        select * into item from emlis_delivery.effects where worker_id=p_worker_id
          and request_id=p_request_id and state='leased' and kind<>'ranking' for update;
        if not found or item.expires_at<=clock_timestamp() then return null; end if;
    else
        select * into item from emlis_delivery.effects f
          where f.kind<>'ranking' and (f.state='waiting' or (f.state='leased' and f.expires_at<=statement_timestamp()))
          order by f.queued_at,f.input_id,
            array_position(array['map','notify','ingest','snapshot','account','global'],f.kind)
          limit 1 for update skip locked;
        if not found then return null; end if;
    end if;
    -- Identify the owner without reading the record; never return its material without consent.
    if not exists (select 1 from emlis_delivery.initial j where j.input_id=item.input_id
        and (emlis_health_consent.server_status(j.owner_id)->>'granted')::boolean is true) then
        update emlis_delivery.effects set state='inspect',token=null,expires_at=null
            where input_id=item.input_id and kind=item.kind;
        return null;
    end if;
    select parent.* into e from public.emotions parent join emlis_delivery.initial j
        on parent.id=j.input_id and parent.user_id=j.owner_id
        where parent.id=item.input_id and j.source_hash=sha256(convert_to(to_jsonb(parent)::text,'UTF8'));
    if not found or (item.claims>=3 and not p_recover) or
        (item.kind='notify' and item.queued_at<=clock_timestamp()-interval '5 minutes') then
        update emlis_delivery.effects set state='inspect',token=null,expires_at=null
            where input_id=item.input_id and kind=item.kind;
        return null;
    end if;
    update emlis_delivery.effects set state='leased',token=secret,worker_id=p_worker_id,request_id=p_request_id,
        claims=claims+case when p_recover then 0 else 1 end,
        expires_at=case when p_recover then item.expires_at else clock_timestamp()+interval '60 seconds' end
        where input_id=item.input_id and kind=item.kind;
    output := jsonb_build_object('user_id',e.user_id,'created_at',item.original_time);
    if item.kind='ingest' then
        output := output || jsonb_build_object('memo',e.memo,'emotion_details',e.emotion_details,
                    'avg_strength',e.emotion_strength_avg,'is_secret',e.is_secret);
    end if;
    return jsonb_build_object('p_input_id',item.input_id,'p_kind',item.kind,
                              'p_token',secret,'material',output);
end $function$;

CREATE OR REPLACE FUNCTION public.emlis_cloud_queue_aggregate(p_input_id uuid, p_kind text, p_token uuid, p_options jsonb)
 RETURNS boolean
 LANGUAGE plpgsql
 SET search_path TO ''
 SET "TimeZone" TO 'UTC'
AS $function$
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
    if p_kind is null or p_kind not in ('snapshot','map','global','account')
       or jsonb_typeof(p_options) is distinct from 'object'
       or jsonb_typeof(p_options->'delay') is distinct from 'number'
       or (p_options->>'delay') !~ '^[0-9]+$'
       or (p_kind in ('snapshot','map') and
           jsonb_typeof(p_options->'observed') is distinct from 'boolean') then
        return false;
    end if;
    wait_seconds := (p_options->>'delay')::integer;
    cumulative := p_options->'observed' = 'true'::jsonb;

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
    if p_kind in ('global','account') then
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
    where j.job_type=excluded.job_type and j.user_id=excluded.user_id
      and not (p_kind='map' and j.status='queued' and (
          coalesce(j.last_error,'') in ('analysis_model_rate_limited','analysis_model_provider_busy')
          or j.payload @> '{"force":true}'::jsonb));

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
$function$;

-- No new retired work may be created, including from an older deployed client.
UPDATE emlis_delivery.effects SET state='inspect',token=null,expires_at=null
  WHERE kind='ranking' AND state IN ('waiting','leased');
UPDATE public.astor_jobs SET status='failed',worker_id=null,finished_at=clock_timestamp(),
  last_error='retired_ranking',updated_at=clock_timestamp()
  WHERE job_type IN ('refresh_ranking_board_v1','inspect_ranking_board_v1') AND status IN ('queued','running');
CREATE FUNCTION emlis_delivery.reject_retired_ranking() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog AS $fn$
BEGIN RETURN NULL; END $fn$;
REVOKE ALL ON FUNCTION emlis_delivery.reject_retired_ranking() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER emlis_no_ranking_effect BEFORE INSERT OR UPDATE ON emlis_delivery.effects
FOR EACH ROW WHEN (NEW.kind='ranking') EXECUTE FUNCTION emlis_delivery.reject_retired_ranking();
CREATE TRIGGER emlis_no_ranking_job BEFORE INSERT OR UPDATE ON public.astor_jobs
FOR EACH ROW WHEN (NEW.job_type IN ('refresh_ranking_board_v1','inspect_ranking_board_v1'))
EXECUTE FUNCTION emlis_delivery.reject_retired_ranking();
-- The retired computation endpoints have no dependent DB objects. Historical
-- output tables and all user records are preserved, not made available by a new API.
DROP FUNCTION public.rank_emotions(text);
DROP FUNCTION public.rank_user_emotions(uuid,text);
DROP FUNCTION public.ranking_range_start(text);
NOTIFY pgrst,'reload schema';


COMMIT;
