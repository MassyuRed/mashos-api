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
        where s.owner_id=p_owner and p.push_enabled is distinct from false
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
      and p.push_enabled is distinct from false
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

-- Revert clients, API and worker first. Keep the protected preferences for a forward fix.
DROP FUNCTION IF EXISTS public.emlis_push_preferences_update(uuid,text,boolean,boolean);
DROP FUNCTION IF EXISTS public.emlis_push_preferences(uuid);
DROP FUNCTION IF EXISTS public.emlis_emotion_notification_unique_tokens(uuid[]);
DROP FUNCTION IF EXISTS public.emlis_push_allowed(uuid,text);
NOTIFY pgrst, 'reload schema';
