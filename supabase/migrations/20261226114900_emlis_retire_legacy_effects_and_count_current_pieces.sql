-- Keep the pre-change owner, grants and function signatures. Abort if the
-- source has changed since review, or an old effect is still in flight.
SET LOCAL lock_timeout = '3s';
DO $guard$
BEGIN
  IF to_regprocedure('public.emlis_piece_account_counts(uuid,uuid)') IS NOT NULL
     OR EXISTS (SELECT FROM emlis_delivery.effects WHERE kind IN ('ingest','global','snapshot') AND state IN ('waiting','leased'))
     OR (SELECT md5(pg_get_functiondef(p.oid)) FROM pg_proc p
         WHERE pronamespace='public'::regnamespace AND proname='emlis_cloud_save') IS DISTINCT FROM '11a554a3e36cbf255e7d0076465f3bb6'
     OR (SELECT md5(pg_get_functiondef(p.oid)) FROM pg_proc p
         WHERE pronamespace='public'::regnamespace AND proname='emlis_cloud_skip_aggregate') IS DISTINCT FROM 'd7d82cacb2a61742a123af1efb5d87f9'
     OR (SELECT md5(pg_get_functiondef(p.oid)) FROM pg_proc p
         WHERE pronamespace='public'::regnamespace AND proname='emlis_cloud_take_effect') IS DISTINCT FROM '43e2cd1e2d7114e3419fc2c00cc77d0b'
     OR (SELECT md5(pg_get_functiondef(p.oid)) FROM pg_proc p
         WHERE pronamespace='public'::regnamespace AND proname='emlis_cloud_queue_aggregate') IS DISTINCT FROM 'aca64e7e5a772a1e94347b6f696bb3ff'
     OR (SELECT md5(pg_get_functiondef(p.oid)) FROM pg_proc p
         WHERE pronamespace='public'::regnamespace AND proname='emlis_consent_account_summary') IS DISTINCT FROM '44dd7c6290f88ff0bce2d4e3120b643a'

  THEN RAISE EXCEPTION 'Preconditions changed since retirement review';
  END IF;
END $guard$;
-- Read only current saved pieces. A viewer never receives a count cached for
-- another account or the owner. Match the target-author feed visibility rules.
CREATE OR REPLACE FUNCTION public.emlis_piece_account_counts(
    p_viewer_user_id uuid, p_owner_user_id uuid
) RETURNS TABLE (piece_generated_total bigint, piece_resonances_total bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path TO 'pg_catalog'
AS $piece_counts$
    WITH visible AS MATERIALIZED (
        SELECT p.id
        FROM public.piece_records p
        WHERE p.owner_user_id = p_owner_user_id
          AND p.lifecycle_status = 'saved'
          AND (emlis_health_consent.server_status(p_owner_user_id)->>'granted')::boolean IS TRUE
          AND (
              p_viewer_user_id = p_owner_user_id
              OR (
                  p.visibility_scope = 'public'
                  AND (emlis_health_consent.server_status(p_viewer_user_id)->>'granted')::boolean IS TRUE
                  AND EXISTS (
                      SELECT 1 FROM public.follow_author_visibility_effective_v1 v
                      WHERE v.follower_user_id = p_viewer_user_id
                        AND v.author_user_id = p_owner_user_id AND v.can_view_pieces
                  )
                  AND EXISTS (
                      SELECT 1 FROM public.emotions e
                      WHERE e.user_id = p_owner_user_id AND e.is_secret IS FALSE
                        AND e.id = CASE WHEN p.source_input_id ~ '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'
                                        THEN p.source_input_id::uuid END
                  )
              )
          )
    )
    SELECT (SELECT count(*) FROM visible),
           (SELECT count(*) FROM public.piece_record_resonances r
            JOIN visible ON visible.id = r.piece_id
            WHERE r.owner_user_id = p_owner_user_id
              AND (emlis_health_consent.server_status(r.viewer_user_id)->>'granted')::boolean IS TRUE)
$piece_counts$;

REVOKE ALL ON FUNCTION public.emlis_piece_account_counts(uuid, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.emlis_piece_account_counts(uuid, uuid) TO service_role;

-- End retired global, dictionary and snapshot work at the source. Keep initial, map, notifications and account.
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
    consent jsonb;
    conflict constant jsonb := '{"conflict":true}'::jsonb;
begin
    if p_user_id is null or p_input_id is null or p_read_only is null
       or (p_submission_id is null) <> (p_fingerprint is null) then
        raise exception 'Invalid submission' using errcode='22023';
    end if;
    consent := emlis_health_consent.lock_grant(p_user_id,null,null);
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
        insert into emlis_delivery.initial(input_id,owner_id,source_hash,tier,state,fingerprint,health_consent_version,health_consent_revision)
            values(p_input_id,p_user_id,sha256(convert_to(to_jsonb(row_data)::text,'UTF8')),plan,
                case when public.emlis_parent_visible(row_data.created_at,plan,clock_timestamp())
                     then 'waiting' else 'inspect' end,p_fingerprint,consent->>'version',(consent->>'revision')::integer)
            returning * into job;
        insert into emlis_delivery.effects(input_id,kind,requested_at,original_time,health_consent_version,health_consent_revision)
            select row_data.id,k,(p_record->>'created_at')::timestamptz,p_record->>'created_at',job.health_consent_version,job.health_consent_revision
            from unnest(array['map','notify','account']) k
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

CREATE OR REPLACE FUNCTION public.emlis_cloud_skip_aggregate(p_input_id uuid, p_kind text, p_token uuid)
 RETURNS boolean
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
begin
    if p_kind not in ('map','snapshot','ranking','account','global','ingest') then return false; end if;
    perform emlis_delivery.lock_effect(p_input_id,p_kind,p_token);
    update emlis_delivery.effects set state='done',expires_at=null,token=null
        where input_id=p_input_id and kind=p_kind and token=p_token;
    return found;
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
            array_position(array['map','notify','account'],f.kind)
          limit 1 for update skip locked;
        if not found then return null; end if;
    end if;
    -- Identify the owner without reading the record; never return its material without consent.
    if not exists (select 1 from emlis_delivery.initial j where j.input_id=item.input_id
        and j.health_consent_version=item.health_consent_version and j.health_consent_revision=item.health_consent_revision
        and emlis_health_consent.receipt_matches(j.owner_id,item.health_consent_version,item.health_consent_revision) is true) then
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
    return jsonb_build_object('p_input_id',item.input_id,'p_kind',item.kind,
                              'p_token',secret,'material',output,'owner_id',e.user_id,
        'consent_version',item.health_consent_version,'consent_revision',item.health_consent_revision);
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
    cumulative boolean;
    version text;
    revision integer;
begin
    if p_kind is null or p_kind not in ('map','account')
       or jsonb_typeof(p_options) is distinct from 'object'
       or jsonb_typeof(p_options->'delay') is distinct from 'number'
       or (p_options->>'delay') !~ '^[0-9]+$'
       or (p_kind = 'map' and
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
    select requested_at,health_consent_version,health_consent_revision into strict requested,version,revision from emlis_delivery.effects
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
    if p_kind = 'account' then
        details := details || '{"phase":"rpc_kernel_v1"}'::jsonb;
    end if;

    case p_kind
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
    end case;

    insert into public.astor_jobs as j
        (job_key,job_type,user_id,payload,priority,run_after,updated_at,health_consent_version,health_consent_revision)
    values (queue_key,queue_type,queue_owner,details,weight,
            clock_timestamp()+make_interval(secs=>wait_seconds),clock_timestamp(),
            case when p_kind in ('map','account') then version end,
            case when p_kind in ('map','account') then revision end)
    on conflict (job_key) do update set
        user_id = excluded.user_id,
        health_consent_version=excluded.health_consent_version,
        health_consent_revision=excluded.health_consent_revision,
        status = case when (p_kind in ('map','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then 'queued' when j.status='running' then 'running' else 'queued' end,
        payload = case when not (p_kind in ('map','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) and j.status='running' and p_kind='map' then j.payload else excluded.payload end,
        priority = case when (p_kind in ('map','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then excluded.priority else case when j.status='running' and p_kind='map' then j.priority
                        when j.status in ('done','failed') then excluded.priority
                        else greatest(j.priority,excluded.priority) end end,
        run_after = case when (p_kind in ('map','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then excluded.run_after else case j.status when 'running' then j.run_after
                         when 'queued' then greatest(j.run_after,excluded.run_after)
                         else excluded.run_after end end,
        attempts = case when (p_kind in ('map','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then 0 else case when j.status in ('done','failed') then 0 else j.attempts end end,
        max_attempts = case when (p_kind in ('map','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then excluded.max_attempts else case when j.status in ('done','failed') then excluded.max_attempts else j.max_attempts end end,
        worker_id = case when (p_kind in ('map','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then null else case when j.status='running' then j.worker_id end end,
        started_at = case when (p_kind in ('map','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then null else case when j.status='running' then j.started_at end end,
        finished_at = case when (p_kind in ('map','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then null else case when j.status='running' then j.finished_at end end,
        last_error = case when (p_kind in ('map','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then null else case when j.status='running' and p_kind='map' then 'map_updated_while_running'
                          when j.status='running' then j.last_error end end,
        updated_at = greatest(clock_timestamp(),j.updated_at+interval '1 microsecond')
    where j.job_type=excluded.job_type and j.user_id=excluded.user_id
      and not (not (p_kind in ('map','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) and p_kind='map' and j.status='queued' and (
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

CREATE OR REPLACE FUNCTION public.emlis_consent_account_summary(p_target_user_id uuid)
 RETURNS TABLE(user_id uuid, login_days_total integer, login_streak_max integer, input_count_total integer, input_chars_total integer, mymodel_questions_total integer, mymodel_views_total integer, mymodel_resonances_total integer, mymodel_discoveries_total integer)
 LANGUAGE plpgsql
 STABLE
 SET search_path TO 'pg_catalog'
AS $function$
BEGIN
  IF p_target_user_id IS NULL OR (emlis_health_consent.server_status(p_target_user_id)->>'granted')::boolean IS NOT TRUE THEN
    RAISE EXCEPTION 'health_consent_required' USING ERRCODE='42501';
  END IF;
  RETURN QUERY WITH days AS (
    SELECT l.login_date, l.login_date-(row_number() OVER (ORDER BY l.login_date))::integer AS grp
    FROM public.user_login_days l WHERE l.user_id=p_target_user_id
  ), streaks AS (SELECT count(*)::integer AS n FROM days GROUP BY grp),
  inputs AS (SELECT * FROM public.user_input_totals(p_target_user_id,NULL))
  SELECT p_target_user_id,(SELECT count(*)::integer FROM days),
    (SELECT coalesce(max(n),0)::integer FROM streaks),
    coalesce((SELECT i.input_count FROM inputs i),0),coalesce((SELECT i.input_chars FROM inputs i),0),
    -- Reserved result positions. Viewer-specific counts use emlis_piece_account_counts.
    0::integer,0::integer,0::integer,0::integer;
END $function$;

DO $check$
BEGIN
  IF has_function_privilege('anon','public.emlis_piece_account_counts(uuid,uuid)','EXECUTE')
     OR has_function_privilege('authenticated','public.emlis_piece_account_counts(uuid,uuid)','EXECUTE')
     OR NOT has_function_privilege('service_role','public.emlis_piece_account_counts(uuid,uuid)','EXECUTE')
     OR EXISTS (SELECT FROM public.emlis_piece_account_counts(NULL,NULL)
                WHERE piece_generated_total<>0 OR piece_resonances_total<>0)
  THEN RAISE EXCEPTION 'Unexpected account count access';
  END IF;
END $check$;
NOTIFY pgrst, 'reload schema';
