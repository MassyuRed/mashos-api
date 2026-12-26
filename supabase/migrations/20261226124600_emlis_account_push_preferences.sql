-- A device alert is independent of the per-author receipt and publication rules.
-- Profiles own the master switch. The theme screen owns its existing preference.
CREATE TABLE IF NOT EXISTS emlis_delivery.push_preferences (
    user_id uuid PRIMARY KEY REFERENCES public.profiles(id) ON DELETE CASCADE,
    emotion boolean NOT NULL DEFAULT true,
    follow_request boolean NOT NULL DEFAULT true,
    watashi_map boolean NOT NULL DEFAULT true
);
ALTER TABLE emlis_delivery.push_preferences ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON emlis_delivery.push_preferences FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON emlis_delivery.push_preferences TO service_role;

CREATE OR REPLACE FUNCTION public.emlis_push_preferences(p_user_id uuid)
RETURNS jsonb LANGUAGE sql STABLE SET search_path TO '' AS $prefs$
    SELECT jsonb_build_object(
        'user_id', p.id,
        'all', p.push_enabled IS DISTINCT FROM false,
        'emotion', coalesce(s.emotion, true) AND NOT EXISTS (
            SELECT FROM public.friend_notification_settings m
            WHERE m.viewer_user_id=p.id AND m.owner_user_id=p.id AND m.is_enabled IS FALSE
        ),
        'follow_request', coalesce(s.follow_request, true),
        'watashi_map', CASE WHEN plan.paid THEN coalesce(s.watashi_map, true) END,
        'theme', CASE WHEN plan.paid THEN coalesce(t.enabled, false) END
    )
    FROM public.profiles p
    CROSS JOIN LATERAL (SELECT public.deep_insight_has_paid_plan(p.id) AS paid OFFSET 0) plan
    LEFT JOIN emlis_delivery.push_preferences s ON s.user_id=p.id
    LEFT JOIN public.deep_insight_theme_notification_settings t ON t.user_id=p.id
    WHERE p.id=p_user_id;
$prefs$;

CREATE OR REPLACE FUNCTION public.emlis_push_preferences_update(
    p_user_id uuid, p_field text, p_enabled boolean, p_legacy boolean DEFAULT false
) RETURNS jsonb LANGUAGE plpgsql SET search_path TO '' AS $update$
DECLARE
    master boolean;
BEGIN
    IF p_user_id IS NULL OR p_enabled IS NULL OR p_field IS NULL OR
       p_field NOT IN ('all','emotion','follow_request','watashi_map','theme') OR
       p_legacy IS NULL OR (p_legacy AND p_field <> 'emotion') THEN
        RAISE EXCEPTION 'invalid_preference' USING ERRCODE='22023';
    END IF;
    -- Keep the lock order used by the theme issuer and delivery claim.
    IF p_field='theme' THEN
        PERFORM pg_advisory_xact_lock(hashtextextended('deep-insight:' || p_user_id::text,0));
    END IF;
    SELECT push_enabled IS DISTINCT FROM false INTO STRICT master
        FROM public.profiles WHERE id=p_user_id FOR NO KEY UPDATE;
    IF p_field='all' THEN
        UPDATE public.profiles SET push_enabled=p_enabled WHERE id=p_user_id;
    ELSIF p_field='theme' THEN
        PERFORM public.deep_insight_theme_notification_write(p_user_id,p_enabled);
    ELSIF p_field='watashi_map' THEN
        IF NOT public.deep_insight_has_paid_plan(p_user_id) THEN
            RAISE EXCEPTION 'paid_plan_required' USING ERRCODE='42501';
        END IF;
        INSERT INTO emlis_delivery.push_preferences(user_id,watashi_map) VALUES(p_user_id,p_enabled)
            ON CONFLICT(user_id) DO UPDATE SET watashi_map=excluded.watashi_map;
    ELSIF p_field='follow_request' THEN
        INSERT INTO emlis_delivery.push_preferences(user_id,follow_request) VALUES(p_user_id,p_enabled)
            ON CONFLICT(user_id) DO UPDATE SET follow_request=excluded.follow_request;
    ELSIF NOT p_legacy OR master THEN
        -- Old clients post emotion=false as a side effect of pausing all pushes.
        -- Only an explicit opt-in can clear a pre-existing self mute.
        IF p_enabled THEN
            UPDATE public.friend_notification_settings SET is_enabled=true, updated_at=clock_timestamp()
            WHERE viewer_user_id=p_user_id AND owner_user_id=p_user_id AND is_enabled IS FALSE;
        END IF;
        INSERT INTO emlis_delivery.push_preferences(user_id,emotion) VALUES(p_user_id,p_enabled)
            ON CONFLICT(user_id) DO UPDATE SET emotion=excluded.emotion;
    END IF;
    RETURN public.emlis_push_preferences(p_user_id);
END
$update$;

CREATE OR REPLACE FUNCTION public.emlis_push_allowed(p_owner uuid, p_kind text)
RETURNS boolean LANGUAGE sql STABLE SET search_path TO '' AS $allowed$
    SELECT EXISTS (
        SELECT FROM public.profiles p
        LEFT JOIN emlis_delivery.push_preferences s ON s.user_id=p.id
        WHERE p.id=p_owner AND p.push_enabled IS DISTINCT FROM false
        AND CASE p_kind
            WHEN 'emotion_log' THEN coalesce(s.emotion, true) AND NOT EXISTS (
                SELECT FROM public.friend_notification_settings m
                WHERE m.viewer_user_id=p.id AND m.owner_user_id=p.id AND m.is_enabled IS FALSE
            )
            WHEN 'follow_request' THEN coalesce(s.follow_request, true)
            WHEN 'watashi_map_updated' THEN coalesce(s.watashi_map, true) AND public.deep_insight_has_paid_plan(p.id)
            WHEN 'deep_insight_theme_ready' THEN public.deep_insight_has_paid_plan(p.id) AND EXISTS (
                SELECT FROM public.deep_insight_theme_notification_settings t WHERE t.user_id=p.id AND t.enabled
            )
            ELSE false
        END
    );
$allowed$;

CREATE OR REPLACE FUNCTION public.emlis_emotion_notification_unique_tokens(p_recipient_ids uuid[])
RETURNS jsonb LANGUAGE sql STABLE SET search_path TO '' AS $tokens$
    SELECT CASE WHEN cardinality(p_recipient_ids) BETWEEN 1 AND 200 THEN
        public.emotion_notification_unique_tokens(ARRAY(
            SELECT id FROM unnest(p_recipient_ids) AS target(id)
            WHERE public.emlis_push_allowed(id,'emotion_log')
        ))
        ELSE '[]'::jsonb END;
$tokens$;

REVOKE EXECUTE ON FUNCTION public.emlis_push_preferences(uuid),
    public.emlis_push_preferences_update(uuid,text,boolean,boolean),
    public.emlis_push_allowed(uuid,text), public.emlis_emotion_notification_unique_tokens(uuid[])
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.emlis_push_preferences(uuid),
    public.emlis_push_preferences_update(uuid,text,boolean,boolean),
    public.emlis_push_allowed(uuid,text), public.emlis_emotion_notification_unique_tokens(uuid[])
    TO service_role;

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
        -- Preserve the in-app feed independently of device push eligibility.
        enabled := enabled and public.emlis_push_allowed(recipient,'emotion_log');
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
end $function$;

CREATE OR REPLACE FUNCTION public.web_push_enqueue_event(p_kind text, p_source uuid, p_actor uuid, p_owner uuid)
 RETURNS boolean
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare
    event_id uuid;
begin
    if not exists (
        select 1 from public.web_push_subscriptions s join public.profiles p on p.id=s.owner_id
        where s.owner_id=p_owner and public.emlis_push_allowed(p_owner,p_kind)
          and (s.expires_at is null or s.expires_at>clock_timestamp())
    ) then return false; end if;

    insert into public.web_push_events(kind,source_id,actor_id,owner_id)
        values(p_kind,p_source,p_actor,p_owner)
        on conflict(owner_id,kind,source_id) do nothing returning id into event_id;
    if event_id is null then return false; end if;

    insert into public.astor_jobs(job_key,job_type,user_id,payload,priority,run_after,max_attempts)
        values('web_push:' || event_id::text,'send_web_push_v1',p_owner,
            jsonb_build_object('event_id',event_id),5,clock_timestamp(),5);
    return true;
end;
$function$;

CREATE OR REPLACE FUNCTION public.web_push_event_metadata(p_event uuid, p_owner uuid)
 RETURNS jsonb
 LANGUAGE sql
 STABLE
 SET search_path TO ''
AS $function$
    select jsonb_build_object('id', e.id, 'type', e.kind, 'source_id', e.source_id, 'actor_id', e.actor_id, 'owner_id', e.owner_id)
    from public.web_push_events e
    join public.profiles p on p.id=e.owner_id
    where e.id=p_event and e.owner_id=p_owner and e.expires_at>statement_timestamp()
      and public.emlis_push_allowed(p.id,e.kind)
      and case e.kind
        when 'emotion_log' then exists (
            select 1 from public.emotions i join public.friend_emotion_feed feed
                on feed.owner_user_id=i.user_id and feed.created_at=(i.created_at at time zone 'UTC')
                and feed.viewer_user_id=e.owner_id
            where i.id=e.source_id and i.user_id=e.actor_id and i.is_secret is false
        ) and public.moderation_blocked_user_ids_v1(e.owner_id,e.actor_id)='[]'::jsonb
        when 'follow_request' then exists (
            select 1 from public.follow_requests r
            where r.id=e.source_id and r.requester_user_id=e.actor_id and r.target_user_id=e.owner_id
        ) and public.moderation_blocked_user_ids_v1(e.owner_id,e.actor_id)='[]'::jsonb
        when 'deep_insight_theme_ready' then e.owner_id=e.actor_id
            and public.web_push_theme_eligible(e.owner_id,e.source_id)
        when 'watashi_map_updated' then e.owner_id=e.actor_id and public.deep_insight_has_paid_plan(e.owner_id)
        else false end;
$function$;

DO $audit$
DECLARE fn regprocedure;
BEGIN
    FOREACH fn IN ARRAY ARRAY[
        'public.emlis_push_preferences(uuid)'::regprocedure,
        'public.emlis_push_preferences_update(uuid,text,boolean,boolean)'::regprocedure,
        'public.emlis_push_allowed(uuid,text)'::regprocedure,
        'public.emlis_emotion_notification_unique_tokens(uuid[])'::regprocedure
    ] LOOP
        IF has_function_privilege('anon',fn,'execute') OR has_function_privilege('authenticated',fn,'execute')
            OR NOT has_function_privilege('service_role',fn,'execute') THEN
            RAISE EXCEPTION 'Unexpected push preference permissions';
        END IF;
    END LOOP;
    IF public.emlis_push_allowed(NULL,'emotion_log') OR public.emlis_push_preferences(NULL) IS NOT NULL THEN
        RAISE EXCEPTION 'Missing owner must not resolve';
    END IF;
END
$audit$;
NOTIFY pgrst, 'reload schema';
