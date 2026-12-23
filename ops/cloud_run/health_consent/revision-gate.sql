BEGIN;
-- Each generation keeps the grant it was created under. NULL historical rows cannot
-- be newly processed. No historical consent or historical job is backfilled.
ALTER TABLE emlis_delivery.initial ADD COLUMN health_consent_version text,
    ADD COLUMN health_consent_revision integer;
ALTER TABLE emlis_delivery.effects ADD COLUMN health_consent_version text,
    ADD COLUMN health_consent_revision integer;
ALTER TABLE public.astor_jobs ADD COLUMN health_consent_version text,
    ADD COLUMN health_consent_revision integer;
CREATE FUNCTION emlis_health_consent.receipt_matches(p_owner uuid, p_version text, p_revision integer)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog
AS $fn$
  SELECT COALESCE(p_version IS NOT NULL AND p_revision > 0 AND
    (r->>'granted')::boolean IS TRUE AND r->>'version'=p_version AND
    (r->>'revision')::integer=p_revision,false)
  FROM (SELECT emlis_health_consent.server_status(p_owner) r) s
$fn$;
REVOKE ALL ON FUNCTION emlis_health_consent.receipt_matches(uuid,text,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION emlis_health_consent.receipt_matches(uuid,text,integer) TO service_role;

-- Match operations that persist input/effects with the user's choice transaction.
-- Same lock order in record_choice and guarded writes: document, then owner.
CREATE FUNCTION emlis_health_consent.lock_grant(p_owner uuid,p_version text,p_revision integer)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog
AS $fn$
DECLARE grant_state jsonb;
BEGIN
  PERFORM 1 FROM emlis_health_consent.active_document WHERE singleton FOR SHARE;
  IF p_owner IS NULL THEN RAISE EXCEPTION 'health_consent_required' USING ERRCODE='42501'; END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended(p_owner::text,671923));
  grant_state := emlis_health_consent.server_status(p_owner);
  IF (grant_state->>'granted')::boolean IS NOT TRUE
      OR (p_version IS NULL) <> (p_revision IS NULL)
      OR (p_version IS NOT NULL AND
          (grant_state->>'version' IS DISTINCT FROM p_version OR
           (grant_state->>'revision')::integer IS DISTINCT FROM p_revision)) THEN
    RAISE EXCEPTION 'health_consent_required' USING ERRCODE='42501';
  END IF;
  RETURN grant_state;
END $fn$;
REVOKE ALL ON FUNCTION emlis_health_consent.lock_grant(uuid,text,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION emlis_health_consent.lock_grant(uuid,text,integer) TO service_role;


CREATE OR REPLACE FUNCTION emlis_health_consent.record_choice(p_user_id uuid, p_version text, p_change jsonb)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog'
AS $function$
declare
    doc text;
    latest emlis_health_consent.events%rowtype;
    prev integer;
    chosen text;
    affirmative boolean;
begin
    -- Reject stale servers and clients. A concurrent cutover waits until this call ends.
    select version into doc from emlis_health_consent.active_document
        where singleton for share;
    if doc is null or p_user_id is null or p_version is distinct from doc then
        return '{"conflict":true}'::jsonb;
    end if;
    perform pg_advisory_xact_lock(hashtextextended(p_user_id::text,671923));
    select * into latest from emlis_health_consent.events
      where user_id = p_user_id order by revision desc limit 1;
    prev := coalesce(latest.revision, 0);
    if p_change is null then
        if latest.version is distinct from doc or latest.decision = 'declined' then
            return jsonb_build_object('user_id', p_user_id, 'version', doc,
                'decision','pending','health',false,'overseas',false,
                'revision',prev,'recorded_at',null);
        end if;
        return to_jsonb(latest);
    end if;

    chosen := p_change->>'decision';
    affirmative := chosen = 'granted';
    -- Exact key set, exact types. Compare against the current revision.
    if chosen is null or chosen not in ('granted','withdrawn')
       or p_change is distinct from jsonb_build_object('version',doc,'decision',chosen,
           'health',affirmative,'overseas',affirmative,'expected_revision',prev) then
        return '{"conflict":true}'::jsonb;
    end if;
    if chosen = 'withdrawn' and (latest.version is distinct from doc or latest.decision is distinct from 'granted') then
        return '{"conflict":true}'::jsonb;
    end if;
    if chosen = 'granted' and latest.version = doc and latest.decision = 'granted' then
        return '{"conflict":true}'::jsonb;
    end if;

    -- Concurrent requests with the same revision compete for one primary key.
    -- A lost write must force reread, never silently overwrite the user's choice.
    insert into emlis_health_consent.events (user_id,revision,version,decision,health,overseas)
      values (p_user_id,prev+1,doc,chosen,affirmative,affirmative)
      on conflict (user_id,revision) do nothing returning * into latest;
    if not found then
        return '{"conflict":true}'::jsonb;
    end if;
    -- The successful consent event is a generation boundary. No old lease or
    -- queued generation is allowed to survive it, including a quick regrant.
    update emlis_delivery.initial set state='inspect',token=null,expires_at=null
      where owner_id=p_user_id and state in ('waiting','leased','admitted','started');
    update emlis_delivery.effects f set state='inspect',token=null,expires_at=null
      from emlis_delivery.initial i where i.input_id=f.input_id and i.owner_id=p_user_id
        and f.state in ('waiting','leased');
    update public.astor_jobs set status='failed',worker_id=null,finished_at=clock_timestamp(),
      last_error='health_consent_changed',updated_at=greatest(clock_timestamp(),updated_at+interval '1 microsecond')
      where user_id=p_user_id and status in ('queued','running')
        and job_type in ('myprofile_latest_refresh_v1','analyze_self_structure_standard_v1',
          'analyze_self_structure_deep_v1','deep_insight_records_assessment_v1',
          'snapshot_generate_v1','analyze_emotion_structure_standard_v1','analyze_emotion_structure_deep_v1',
          'generate_premium_reflections_v1','inspect_reflection_v1',
          'refresh_account_status_v1','inspect_account_status_v1','refresh_friend_feed_v1','inspect_friend_feed_v1');
    -- Invalidate prior-generation health notification deliveries without
    -- deleting the original record, notification feed or unrelated notices.
    update public.web_push_events set expires_at=least(expires_at,clock_timestamp())
      where kind in ('emotion_log','watashi_map_updated','deep_insight_theme_ready','deep_insight_record_ready')
        and (owner_id=p_user_id or actor_id=p_user_id) and expires_at>clock_timestamp();
    update public.astor_jobs j set status='failed',worker_id=null,finished_at=clock_timestamp(),
        last_error='health_consent_changed',updated_at=greatest(clock_timestamp(),j.updated_at+interval '1 microsecond')
      where j.status in ('queued','running')
        and ((j.job_type='send_fcm_push_v1'
          and coalesce(j.payload->>'event_type',j.payload#>>'{data,type}') in
            ('emotion_log','watashi_map_updated','deep_insight_theme_ready','deep_insight_record_ready')
          and (j.user_id=p_user_id or j.payload->>'actor_user_id'=p_user_id::text
            or (j.payload->'recipient_user_ids') ? p_user_id::text))
        or (j.job_type='send_web_push_v1' and exists(
          select 1 from public.web_push_events e where e.id::text=j.payload->>'event_id'
            and e.kind in ('emotion_log','watashi_map_updated','deep_insight_theme_ready','deep_insight_record_ready')
            and (e.owner_id=p_user_id or e.actor_id=p_user_id))));
    return to_jsonb(latest);
end;
$function$;;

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
end $function$;;

CREATE FUNCTION public.emlis_cloud_save_consented(p_user_id uuid,p_input_id uuid,p_record jsonb,
  p_submission_id uuid,p_fingerprint text,p_read_only boolean,p_consent_version text,p_consent_revision integer)
RETURNS jsonb LANGUAGE plpgsql SET search_path=pg_catalog
AS $fn$
BEGIN
  IF p_consent_version IS NULL OR p_consent_revision IS NULL THEN
    RAISE EXCEPTION 'health_consent_required' USING ERRCODE='42501';
  END IF;
  PERFORM emlis_health_consent.lock_grant(p_user_id,p_consent_version,p_consent_revision);
  RETURN public.emlis_cloud_save(p_user_id,p_input_id,p_record,p_submission_id,p_fingerprint,p_read_only);
END $fn$;
REVOKE ALL ON FUNCTION public.emlis_cloud_save_consented(uuid,uuid,jsonb,uuid,text,boolean,text,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.emlis_cloud_save_consented(uuid,uuid,jsonb,uuid,text,boolean,text,integer) TO service_role;


CREATE OR REPLACE FUNCTION public.emlis_cloud_take(p_worker_id uuid, p_request_id uuid, p_recover boolean)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
 SET "TimeZone" TO 'UTC'
AS $function$
declare
    job emlis_delivery.initial;
    parent public.emotions;
    prior public.emlis_input_threads;
    attempt uuid;
    deadline timestamptz;
    ticket uuid := gen_random_uuid();
begin
    if p_worker_id is null or p_request_id is null or p_recover is null then
        raise exception 'Missing claim identity' using errcode='22023';
    end if;
    if p_recover then
        select * into job from emlis_delivery.initial where request_id=p_request_id
            and worker_id=p_worker_id and state='leased' for update;
        if not found or job.expires_at <= clock_timestamp() then return null; end if;
    else
        select * into job from emlis_delivery.initial
          where state='waiting' or (state in ('leased','admitted','started') and expires_at<=statement_timestamp())
          order by queued_at,input_id for update skip locked limit 1;
        if not found then return null; end if;
    end if;
    -- A denial is terminal for this delivery; do not read the user's record.
    if emlis_health_consent.receipt_matches(job.owner_id,job.health_consent_version,job.health_consent_revision) is not true then
        update emlis_delivery.initial set state='inspect',token=null,expires_at=null where input_id=job.input_id;
        return null;
    end if;
    select * into parent from public.emotions where id=job.input_id and user_id=job.owner_id;
    select * into prior from public.emlis_input_threads where original_emotion_id=job.input_id;
    if prior.id is not null and prior.state='INITIALIZING' and prior.revision=1
        and prior.user_id=job.owner_id and prior.issued_count=0
        and prior.processing_deadline_at>clock_timestamp()+interval '3 seconds'
        and exists(select from public.emlis_thread_events where thread_id=prior.id and
            kind='OPERATION' and idempotency_key='initial' and attempt_id=prior.active_attempt_id and
            payload='{"status":"RUNNING","stage":"INITIAL"}'::jsonb)
        and not exists(select from public.emlis_thread_events where thread_id=prior.id and seq>1) then
        attempt := prior.active_attempt_id;
    end if;
    if parent.id is null or job.state='started' or (not p_recover and job.claims>=3)
       or (prior.id is not null and attempt is null)
       or (job.state='admitted' and attempt is null)
       or job.source_hash<>sha256(convert_to(to_jsonb(parent)::text,'UTF8'))
       or public.subscription_effective_tier(job.owner_id) is distinct from job.tier
       or public.emlis_parent_visible(parent.created_at,job.tier,clock_timestamp()) is not true then
        update emlis_delivery.initial set state='inspect',token=null,expires_at=null where input_id=job.input_id;
        return null;
    end if;
    deadline := case when p_recover then job.expires_at else
        least(clock_timestamp()+interval '30 seconds',prior.processing_deadline_at) end;
    if deadline<=clock_timestamp() then return null; end if;
    update emlis_delivery.initial set state='leased',worker_id=p_worker_id,request_id=p_request_id,
        token=ticket,expires_at=deadline,claims=claims+case when p_recover then 0 else 1 end
        where input_id=job.input_id;
    return jsonb_build_object('user_id',job.owner_id,'input_id',job.input_id,
                              'lease_token',ticket,'expected_attempt_id',attempt,
        'consent_version',job.health_consent_version,'consent_revision',job.health_consent_revision);
end $function$;;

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
    if item.kind='ingest' then
        output := output || jsonb_build_object('memo',e.memo,'emotion_details',e.emotion_details,
                    'avg_strength',e.emotion_strength_avg,'is_secret',e.is_secret);
    end if;
    return jsonb_build_object('p_input_id',item.input_id,'p_kind',item.kind,
                              'p_token',secret,'material',output,'owner_id',e.user_id,
        'consent_version',item.health_consent_version,'consent_revision',item.health_consent_revision);
end $function$;;

CREATE OR REPLACE FUNCTION public.emlis_cloud_commit(p_user_id uuid, p_input_id uuid, p_thread_id uuid, p_expected_revision bigint, p_source_snapshot jsonb, p_access_tier text, p_next jsonb, p_events jsonb, p_finishing_attempt uuid, p_lease_token uuid)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
 SET "TimeZone" TO 'UTC'
AS $function$
declare
    parent public.emotions;
    job emlis_delivery.initial;
    result jsonb;
    next_status text;
    deadline timestamptz;
begin
    select * into job from emlis_delivery.initial where input_id=p_input_id and owner_id=p_user_id;
    if not found or job.health_consent_version is null or job.health_consent_revision is null then
        raise exception 'health_consent_required' using errcode='42501';
    end if;
    perform emlis_health_consent.lock_grant(p_user_id,job.health_consent_version,job.health_consent_revision);
    select * into parent from public.emotions where id=p_input_id and user_id=p_user_id for share;
    perform 1 from public.profiles where id=p_user_id for share;
    perform 1 from public.emlis_input_threads where original_emotion_id=p_input_id for update;
    select * into job from emlis_delivery.initial where input_id=p_input_id and owner_id=p_user_id for update;
    if not found or parent.id is null or p_lease_token is null or job.token is distinct from p_lease_token
       or job.expires_at<=clock_timestamp() or job.tier is distinct from p_access_tier
       or job.source_hash<>sha256(convert_to(to_jsonb(parent)::text,'UTF8'))
       or (p_expected_revision=0 and job.state<>'leased')
       or (p_expected_revision>0 and p_finishing_attempt is null) then
        raise exception 'Initial worker no longer owns the job' using errcode='40001';
    end if;
    result := public.emlis_thread_commit(p_user_id,p_input_id,p_thread_id,p_expected_revision,
        p_source_snapshot,p_access_tier,p_next,p_events,p_finishing_attempt);
    next_status := case
        when result#>>'{thread,state}' in ('AWAITING_ANSWER','COMPLETED') then 'done'
        when result#>>'{thread,processing_deadline_at}' is null then 'inspect'
        when p_expected_revision=0 and result#>>'{thread,state}'='INITIALIZING' then 'admitted'
        else 'started' end;
    deadline := (result#>>'{thread,processing_deadline_at}')::timestamptz;
    update emlis_delivery.initial set state=next_status,
        token=case when next_status in ('admitted','started') then token end,
        expires_at=case when next_status='admitted' then least(deadline,clock_timestamp()+interval '30 seconds')
                        when next_status='started' then deadline end
        where input_id=p_input_id;
    return result;
end $function$;;

CREATE OR REPLACE FUNCTION emlis_delivery.lock_effect(p_input_id uuid, p_kind text, p_token uuid)
 RETURNS emotions
 LANGUAGE plpgsql
 SET search_path TO ''
 SET "TimeZone" TO 'UTC'
AS $function$
declare
    e public.emotions;
    owner uuid;
    version text;
    revision integer;
begin
    select i.owner_id,f.health_consent_version,f.health_consent_revision into owner,version,revision
      from emlis_delivery.effects f join emlis_delivery.initial i using(input_id)
      where f.input_id=p_input_id and f.kind=p_kind and f.token=p_token
      and i.health_consent_version=f.health_consent_version and i.health_consent_revision=f.health_consent_revision;
    if not found or version is null or revision is null then
        raise exception 'health_consent_required' using errcode='42501';
    end if;
    perform emlis_health_consent.lock_grant(owner,version,revision);
    select * into e from public.emotions where id=p_input_id for share;
    if not found then raise exception 'Missing input' using errcode='40001'; end if;
    perform 1 from emlis_delivery.effects f join emlis_delivery.initial i using(input_id)
        where f.input_id=e.id and i.owner_id=e.user_id and f.kind=p_kind
          and f.state='leased' and f.token=p_token and f.expires_at>clock_timestamp()
          and i.source_hash=sha256(convert_to(to_jsonb(e)::text,'UTF8'))
          and (p_kind<>'notify' or f.queued_at>clock_timestamp()-interval '5 minutes')
        for update of f;
    if not found then raise exception 'Stale follow-up' using errcode='40001'; end if;
    return e;
end $function$;;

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
    version text;
    revision integer;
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
        (job_key,job_type,user_id,payload,priority,run_after,updated_at,health_consent_version,health_consent_revision)
    values (queue_key,queue_type,queue_owner,details,weight,
            clock_timestamp()+make_interval(secs=>wait_seconds),clock_timestamp(),
            case when p_kind in ('map','snapshot','account') then version end,
            case when p_kind in ('map','snapshot','account') then revision end)
    on conflict (job_key) do update set
        user_id = excluded.user_id,
        health_consent_version=excluded.health_consent_version,
        health_consent_revision=excluded.health_consent_revision,
        status = case when (p_kind in ('map','snapshot','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then 'queued' when j.status='running' then 'running' else 'queued' end,
        payload = case when not (p_kind in ('map','snapshot','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) and j.status='running' and p_kind='map' then j.payload else excluded.payload end,
        priority = case when (p_kind in ('map','snapshot','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then excluded.priority else case when j.status='running' and p_kind='map' then j.priority
                        when j.status in ('done','failed') then excluded.priority
                        else greatest(j.priority,excluded.priority) end end,
        run_after = case when (p_kind in ('map','snapshot','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then excluded.run_after else case j.status when 'running' then j.run_after
                         when 'queued' then greatest(j.run_after,excluded.run_after)
                         else excluded.run_after end end,
        attempts = case when (p_kind in ('map','snapshot','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then 0 else case when j.status in ('done','failed') then 0 else j.attempts end end,
        max_attempts = case when (p_kind in ('map','snapshot','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then excluded.max_attempts else case when j.status in ('done','failed') then excluded.max_attempts else j.max_attempts end end,
        worker_id = case when (p_kind in ('map','snapshot','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then null else case when j.status='running' then j.worker_id end end,
        started_at = case when (p_kind in ('map','snapshot','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then null else case when j.status='running' then j.started_at end end,
        finished_at = case when (p_kind in ('map','snapshot','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then null else case when j.status='running' then j.finished_at end end,
        last_error = case when (p_kind in ('map','snapshot','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) then null else case when j.status='running' and p_kind='map' then 'map_updated_while_running'
                          when j.status='running' then j.last_error end end,
        updated_at = greatest(clock_timestamp(),j.updated_at+interval '1 microsecond')
    where j.job_type=excluded.job_type and j.user_id=excluded.user_id
      and not (not (p_kind in ('map','snapshot','account') and (j.health_consent_version is distinct from excluded.health_consent_version or j.health_consent_revision is distinct from excluded.health_consent_revision)) and p_kind='map' and j.status='queued' and (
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
$function$;;

CREATE OR REPLACE FUNCTION public.deep_insight_answer_and_refresh(p_user_id uuid, p_question_id uuid, p_answer_text text, p_enqueue_map boolean)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare
  saved jsonb;
  queued_at timestamptz;
  consent jsonb;
begin
  consent := emlis_health_consent.lock_grant(p_user_id,null,null);
  saved := public.deep_insight_answer(p_user_id, p_question_id, p_answer_text);
  if p_enqueue_map is not true or saved->'inserted' is distinct from 'true'::jsonb then
    return saved;
  end if;

  queued_at := clock_timestamp();
  insert into public.astor_jobs as job(job_key,job_type,user_id,payload,status,priority,run_after,
    attempts,max_attempts,updated_at,health_consent_version,health_consent_revision)
  values('myprofile_latest_refresh:'||p_user_id::text,'myprofile_latest_refresh_v1',p_user_id,
    jsonb_build_object('trigger','deep_insight_answer','force',false,'requested_at',queued_at),
    'queued',50,queued_at+interval '20 seconds',0,8,queued_at,consent->>'version',(consent->>'revision')::integer)
  on conflict(job_key) do update set
    health_consent_version=excluded.health_consent_version,health_consent_revision=excluded.health_consent_revision,
    payload=case when job.status in ('queued','running') and job.payload->'force'='true'::jsonb
      then excluded.payload||'{"force":true}'::jsonb else excluded.payload end,
    status=case when job.status='running' then job.status else excluded.status end,
    run_after=case
      when job.status='running' then job.run_after
      when job.status='queued' then greatest(job.run_after,excluded.run_after)
      else excluded.run_after end,
    attempts=case when job.status in ('queued','running') then job.attempts else excluded.attempts end,
    max_attempts=case when job.status in ('queued','running') then job.max_attempts else excluded.max_attempts end,
    priority=greatest(job.priority,excluded.priority),
    last_error=case
      when job.status='running' then 'map_updated_while_running'
      when job.status='queued' then job.last_error
      else null end,
    worker_id=case when job.status='running' then job.worker_id else null end,
    started_at=case when job.status='running' then job.started_at else null end,
    finished_at=null,
    updated_at=excluded.updated_at
  where job.user_id=excluded.user_id and job.job_type=excluded.job_type
    and job.status in ('queued','running','done','failed');
  if not found then
    raise exception 'deep_insight_map_queue_unavailable';
  end if;
  return saved;
end;
$function$;;

CREATE OR REPLACE FUNCTION public.deep_insight_record_assessment_enqueue()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare
  queued_at timestamptz:=clock_timestamp();
  service_day date:=(queued_at at time zone 'Asia/Tokyo')::date;
  consent jsonb;
begin
  consent := emlis_health_consent.server_status(new.user_id);
  if (consent->>'granted')::boolean is not true then return null; end if;
  insert into public.astor_jobs as job(job_key,job_type,user_id,payload,priority,run_after,max_attempts,updated_at,health_consent_version,health_consent_revision)
  select 'deep_insight_records_assessment:'||new.user_id::text,'deep_insight_records_assessment_v1',new.user_id,
    jsonb_build_object('source_guard',new.source_guard),30,queued_at,3,queued_at,consent->>'version',(consent->>'revision')::integer
  from public.profiles p
  where p.id=new.user_id and p.subscription_tier='premium'
    and not exists(select 1 from public.deep_insight_questions q where q.user_id=p.id
      and q.lane='records' and (q.answer_text is null or q.issued_on=service_day))
  on conflict(job_key) do update set
    health_consent_version=excluded.health_consent_version,health_consent_revision=excluded.health_consent_revision,
    payload=excluded.payload,
    status=case when job.status='running' then job.status else 'queued' end,
    run_after=case when job.status='running' then job.run_after else excluded.run_after end,
    attempts=case when job.status='running' then job.attempts else 0 end,
    last_error=null,
    updated_at=excluded.updated_at
  where job.payload->>'source_guard' is distinct from excluded.payload->>'source_guard';
  return null;
end;
$function$;;

CREATE FUNCTION emlis_health_consent.guard_astor_generation()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
DECLARE receipt jsonb;
BEGIN
  IF new.job_type NOT IN ('myprofile_latest_refresh_v1','analyze_self_structure_standard_v1',
        'analyze_self_structure_deep_v1','deep_insight_records_assessment_v1',
        'snapshot_generate_v1','analyze_emotion_structure_standard_v1','analyze_emotion_structure_deep_v1',
        'generate_premium_reflections_v1','inspect_reflection_v1',
        'refresh_account_status_v1','inspect_account_status_v1','refresh_friend_feed_v1','inspect_friend_feed_v1')
     OR new.status NOT IN ('queued','running') THEN RETURN new; END IF;
  IF TG_OP='INSERT' AND new.health_consent_version IS NULL AND new.health_consent_revision IS NULL THEN
    receipt := emlis_health_consent.server_status(new.user_id);
    IF (receipt->>'granted')::boolean IS TRUE THEN
        new.health_consent_version := receipt->>'version';
        new.health_consent_revision := (receipt->>'revision')::integer;
    END IF;
  END IF;
  IF NOT emlis_health_consent.receipt_matches(new.user_id,new.health_consent_version,new.health_consent_revision) THEN
    -- A pre-upgrade producer or expired claim cannot revive a stale generation.
    new.status := 'failed'; new.worker_id := null;
    new.finished_at:=clock_timestamp(); new.last_error:='health_consent_changed';
  END IF;
  RETURN new;
END $fn$;
REVOKE ALL ON FUNCTION emlis_health_consent.guard_astor_generation() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER emlis_health_consent_astor_generation BEFORE INSERT OR UPDATE ON public.astor_jobs
FOR EACH ROW EXECUTE FUNCTION emlis_health_consent.guard_astor_generation();


CREATE FUNCTION emlis_delivery.consented_viewers(p_owner uuid,p_when timestamptz)
RETURNS uuid[] LANGUAGE sql STABLE SET search_path=pg_catalog AS $fn$
  SELECT coalesce(array_agg(recipient ORDER BY pos),'{}'::uuid[])
  FROM unnest(emlis_delivery.viewers(p_owner,p_when)) WITH ORDINALITY AS x(recipient,pos)
  WHERE (emlis_health_consent.server_status(recipient)->>'granted')::boolean IS TRUE
$fn$;
REVOKE ALL ON FUNCTION emlis_delivery.consented_viewers(uuid,timestamptz) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION emlis_delivery.consented_viewers(uuid,timestamptz) TO service_role;


CREATE OR REPLACE FUNCTION public.emlis_cloud_notify(p_input_id uuid, p_token uuid, p_push boolean)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
 SET "TimeZone" TO 'UTC'
AS $function$
declare
    entry public.emotions;
    effect emlis_delivery.effects;
    followers uuid[];
    recipient uuid;
    sender_name text;
    labels jsonb;
    summary text;
    enabled boolean;
    web_expected boolean;
    key text;
    body jsonb;
    stamp timestamptz;
    recipient_grant jsonb;
begin
    entry := emlis_delivery.lock_effect(p_input_id,'notify',p_token);
    select * into strict effect from emlis_delivery.effects where input_id=p_input_id and kind='notify';
    stamp := effect.requested_at;
    if p_push is null or entry.is_secret or stamp is distinct from (entry.created_at at time zone 'UTC')
       or exists (select from public.emotions e where e.user_id=entry.user_id
            and e.created_at=entry.created_at and e.id<>entry.id) then
        raise exception 'Notification source is ambiguous' using errcode='40001';
    end if;
    select jsonb_agg(jsonb_build_object('type',d->>'type','strength',d->>'strength') order by pos),
        string_agg(format('『%s（%s）』', d->>'type',
            case d->>'strength' when 'strong' then '強' when 'medium' then '中' else '弱' end),'  ' order by pos)
      into labels,summary from jsonb_array_elements(entry.emotion_details) with ordinality t(d,pos)
      where d->>'type' in ('喜び','悲しみ','怒り','不安','平穏')
        and d->>'strength' in ('weak','medium','strong');
    if labels is null or jsonb_array_length(labels)<>jsonb_array_length(entry.emotion_details) then
        raise exception 'Invalid notification labels' using errcode='22023';
    end if;
    select coalesce(nullif(btrim(display_name),''),'ユーザー') into strict sender_name
        from public.profiles where id=entry.user_id for share;
    followers := emlis_delivery.consented_viewers(entry.user_id,effect.queued_at);
    foreach recipient in array followers loop
        perform moderation_internal.lock_pair(entry.user_id,recipient);
    end loop;
    foreach recipient in array followers loop
        recipient_grant := emlis_health_consent.server_status(recipient);
        if (recipient_grant->>'granted')::boolean is not true then
            raise exception 'Recipient consent changed' using errcode='40001';
        end if;
        select push_enabled is distinct from false into strict enabled from public.profiles
            where id=recipient for share;
        web_expected := enabled and exists(select from public.web_push_subscriptions s
            where s.owner_id=recipient and (s.expires_at is null or s.expires_at>clock_timestamp()));
        if exists(select from public.friend_emotion_feed f where f.viewer_user_id=recipient
                  and f.owner_user_id=entry.user_id and f.created_at=stamp)
           or exists(select from public.web_push_events w where w.source_id=entry.id
                  and w.owner_id=recipient and w.kind='emotion_log') then
            raise exception 'Existing reservation' using errcode='40001';
        end if;
        insert into public.friend_emotion_feed(owner_user_id,viewer_user_id,created_at,owner_name,items)
            values(entry.user_id,recipient,stamp,sender_name,labels);
        if not found or web_expected is distinct from exists(
            select from public.web_push_events w join public.astor_jobs a
                on a.job_key='web_push:'||w.id::text and a.user_id=w.owner_id
            where w.owner_id=recipient and w.source_id=entry.id and w.actor_id=entry.user_id
              and w.kind='emotion_log' and a.job_type='send_web_push_v1'
              and a.status='queued' and a.payload=jsonb_build_object('event_id',w.id)) then
            raise exception 'Web job incomplete' using errcode='40001';
        end if;
        if p_push and enabled then
            key := 'fcm_push:emotion_log_once:' ||
                   encode(sha256(uuid_send(entry.id)||uuid_send(recipient)),'hex');
            body := jsonb_build_object('schema_version','fcm.push.job.v1','recipient_mode','user_ids',
                'recipient_user_ids',array[recipient],'actor_user_id',entry.user_id,
                'exclude_user_ids',array[entry.user_id],'event_type','emotion_log','title','Emlis',
                'body',left(format('%sさんが%sを入力しました',
                    case when sender_name='Friend' then 'ユーザー' else sender_name end,left(summary,180)),512),
                'data','{"target":"emotion_log","type":"emotion_log"}'::jsonb,
                'queued_at',clock_timestamp(),'chunk_index',0,'chunk_count',1);
            insert into public.astor_jobs(job_key,user_id,job_type,payload,max_attempts,priority)
                values(key,entry.user_id,'send_fcm_push_v1',body,1,5);
            insert into emlis_delivery.native(job_key,input_id,body_hash)
                values(key,p_input_id,sha256(convert_to(body::text,'UTF8')));
        end if;
        insert into public.astor_jobs as a(job_key,user_id,job_type,payload,run_after,priority,health_consent_version,health_consent_revision)
            values('friend_feed_refresh_v1:'||recipient,recipient,'refresh_friend_feed_v1',
                jsonb_build_object('viewer_user_id',recipient,'owner_user_id',entry.user_id,
                    'trigger','emotion_submit','requested_at',stamp,'phase','emotion_log_feed_v1',
                    'surface','emotion_log','debounce_seconds',10),clock_timestamp()+interval '10 seconds',18,recipient_grant->>'version',(recipient_grant->>'revision')::integer)
            on conflict(job_key) do update set
                health_consent_version=excluded.health_consent_version,health_consent_revision=excluded.health_consent_revision,
                payload=excluded.payload,updated_at=greatest(clock_timestamp(),a.updated_at+interval '1 microsecond'),
                status=case when a.status='running' then 'running' else 'queued' end,
                priority=greatest(a.priority,excluded.priority),
                run_after=case when a.status in ('running','queued') then a.run_after else excluded.run_after end,
                attempts=case when a.status in ('running','queued') then a.attempts else 0 end,
                started_at=case when a.status='running' then a.started_at end,
                worker_id=case when a.status='running' then a.worker_id end,
                last_error=case when a.status in ('running','queued') then a.last_error end,finished_at=null
            where a.job_type=excluded.job_type and a.user_id=excluded.user_id;
        if not found then raise exception 'Wrong feed queue' using errcode='40001'; end if;
    end loop;
    if followers is distinct from emlis_delivery.consented_viewers(entry.user_id,effect.queued_at)
       or exists(select from public.emotions e where e.user_id=entry.user_id
            and e.created_at=entry.created_at and e.id<>entry.id) then
        raise exception 'Feed visibility changed' using errcode='40001';
    end if;
    perform emlis_delivery.lock_effect(p_input_id,'notify',p_token);
    update emlis_delivery.effects set state='done',token=null,expires_at=null
        where input_id=p_input_id and kind='notify' and token=p_token;
    return to_jsonb(followers);
end $function$;;

CREATE OR REPLACE FUNCTION public.emotion_log_feed_with_read_state(p_viewer_user_id uuid, p_limit integer)
 RETURNS jsonb
 LANGUAGE plpgsql
 STABLE SECURITY DEFINER
 SET search_path TO ''
AS $function$
declare
    last_read timestamptz;
    feed_items jsonb;
    has_unread boolean;
begin
    if p_viewer_user_id is null or p_limit is null or p_limit not between 1 and 50 then
        raise exception 'FOLLOW_VISIBILITY_INVALID';
    end if;

    if (emlis_health_consent.server_status(p_viewer_user_id)->>'granted')::boolean is not true then
        raise exception 'health_consent_required' using errcode='42501';
    end if;
    select r.last_read_at into last_read
    from public.friend_feed_reads r where r.user_id = p_viewer_user_id;

    select coalesce(jsonb_agg(jsonb_build_object(
        'id', f.id, 'viewer_user_id', f.viewer_user_id, 'owner_user_id', f.owner_user_id,
        'owner_name', f.owner_name, 'items', f.items, 'created_at', f.created_at,
        'is_read', f.web_push_read_at is not null or coalesce(f.created_at <= last_read, false)
    ) order by f.created_at desc, f.id desc), '[]'::jsonb)
    into feed_items
    from (
        select f.id, f.viewer_user_id, f.owner_user_id, f.owner_name, f.items,
            f.created_at, f.web_push_read_at
        from public.friend_emotion_feed f
        join public.follow_author_visibility_effective_v1 v
            on v.follower_user_id = f.viewer_user_id and v.author_user_id = f.owner_user_id
        where f.viewer_user_id = p_viewer_user_id and v.can_receive_emotion_notifications
            and (emlis_health_consent.server_status(f.owner_user_id)->>'granted')::boolean is true
        order by f.created_at desc, f.id desc
        limit p_limit
    ) f;

    select exists (
        select 1 from public.friend_emotion_feed f
        join public.follow_author_visibility_effective_v1 v
            on v.follower_user_id = f.viewer_user_id and v.author_user_id = f.owner_user_id
        where f.viewer_user_id = p_viewer_user_id and v.can_receive_emotion_notifications
            and (emlis_health_consent.server_status(f.owner_user_id)->>'granted')::boolean is true
            and f.created_at > coalesce(last_read, '-infinity'::timestamptz)
            and f.web_push_read_at is null
    ) into has_unread;

    return jsonb_build_object('items', feed_items, 'last_read_at', last_read, 'has_unread', has_unread);
end;
$function$;;

NOTIFY pgrst,'reload schema';
COMMIT;
