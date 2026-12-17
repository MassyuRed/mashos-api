-- A reservation never sends a push. Feed, Web trigger, native jobs and the
-- notification receipt commit together, or all remain absent.
begin;
set local lock_timeout = '3s';
set local statement_timeout = '30s';

create table emlis_delivery.native (
    job_key text primary key references public.astor_jobs(job_key) on delete cascade,
    input_id uuid not null references emlis_delivery.initial(input_id) on delete cascade,
    body_hash bytea not null,
    dispatched_at timestamptz
);
create index native_source on emlis_delivery.native(input_id);
alter table emlis_delivery.native enable row level security;
revoke all on emlis_delivery.native from public,anon,authenticated,service_role;
grant select,insert,update(dispatched_at) on emlis_delivery.native to service_role;

-- Work out recipients on the server. A follower added after submission
-- cannot see an older record by joining during the processing delay.
create function emlis_delivery.viewers(sender uuid,submitted timestamptz) returns uuid[]
language sql security invoker volatile set search_path='' as $$
    select array(
        select distinct l.viewer_user_id from public.myprofile_links l
        where l.owner_user_id=sender and l.viewer_user_id<>sender and l.created_at<=submitted
          and public.emotion_notification_recipients_allowed(sender,array[l.viewer_user_id])
              =jsonb_build_array(l.viewer_user_id)
          and not exists(select from public.emotion_notification_settings m
              where m.viewer_user_id=l.viewer_user_id and m.owner_user_id in (sender,l.viewer_user_id)
                and m.is_enabled is false)
        order by l.viewer_user_id
    )
$$;

create function public.emlis_cloud_notify(p_input_id uuid,p_token uuid,p_push boolean)
returns jsonb language plpgsql security invoker set search_path='' set timezone='UTC' as $$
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
begin
    entry := emlis_delivery.lock_effect(p_input_id,'notify',p_token);
    select * into strict effect from emlis_delivery.effects where input_id=p_input_id and kind='notify';
    stamp := effect.requested_at;
    if p_push is null or entry.is_secret or stamp is distinct from (entry.created_at at time zone 'UTC')
       or exists (select from public.emotions e where e.user_id=entry.user_id
            and e.created_at=entry.created_at and e.id<>entry.id) then
        raise exception 'Notification source is ambiguous' using errcode='40001';
    end if;
    -- Build the feed from the five allowed selections. Never forward extra
    -- client fields, notes, personal answers or "self-understanding".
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
    followers := emlis_delivery.viewers(entry.user_id,effect.queued_at);
    foreach recipient in array followers loop
        perform moderation_internal.lock_pair(entry.user_id,recipient);
    end loop;
    foreach recipient in array followers loop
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
        insert into public.astor_jobs as a(job_key,user_id,job_type,payload,run_after,priority)
            values('friend_feed_refresh_v1:'||recipient,recipient,'refresh_friend_feed_v1',
                jsonb_build_object('viewer_user_id',recipient,'owner_user_id',entry.user_id,
                    'trigger','emotion_submit','requested_at',stamp,'phase','emotion_log_feed_v1',
                    'surface','emotion_log','debounce_seconds',10),clock_timestamp()+interval '10 seconds',18)
            on conflict(job_key) do update set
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
    if followers is distinct from emlis_delivery.viewers(entry.user_id,effect.queued_at)
       or exists(select from public.emotions e where e.user_id=entry.user_id
            and e.created_at=entry.created_at and e.id<>entry.id) then
        raise exception 'Feed visibility changed' using errcode='40001';
    end if;
    perform emlis_delivery.lock_effect(p_input_id,'notify',p_token);
    update emlis_delivery.effects set state='done',token=null,expires_at=null
        where input_id=p_input_id and kind='notify' and token=p_token;
    return to_jsonb(followers);
end $$;

-- Consume one dispatch permit *before* the external call. An ambiguous
-- acceptance cannot be retried automatically, even by the same worker.
create function public.emlis_cloud_dispatch(
    p_job_key text,p_worker_id text,p_updated_at timestamptz,p_owner uuid,p_viewer uuid
) returns boolean language plpgsql security invoker set search_path='' set timezone='UTC' as $$
begin
    update emlis_delivery.native n set dispatched_at=clock_timestamp()
        from public.astor_jobs a,public.emotions e,emlis_delivery.initial i,public.profiles receiver
        where n.job_key=p_job_key and n.dispatched_at is null and n.input_id=e.id and i.input_id=e.id
          and a.job_key=p_job_key and a.worker_id=p_worker_id and a.updated_at=p_updated_at
          and a.job_type='send_fcm_push_v1' and a.status='running' and a.attempts=1 and a.max_attempts=1
          and a.user_id=p_owner and e.user_id=p_owner and i.owner_id=p_owner and not e.is_secret
          and i.queued_at>clock_timestamp()-interval '5 minutes'
          and i.source_hash=sha256(convert_to(to_jsonb(e)::text,'UTF8'))
          and receiver.id=p_viewer and receiver.push_enabled is distinct from false
          and a.payload->'recipient_user_ids'=jsonb_build_array(p_viewer)
          and sha256(convert_to(a.payload::text,'UTF8'))=n.body_hash
          and p_viewer=any(emlis_delivery.viewers(p_owner,i.queued_at));
    return found;
end $$;

revoke all on function emlis_delivery.viewers(uuid,timestamptz),public.emlis_cloud_notify(uuid,uuid,boolean),
    public.emlis_cloud_dispatch(text,text,timestamptz,uuid,uuid) from public,anon,authenticated;
grant execute on function emlis_delivery.viewers(uuid,timestamptz),public.emlis_cloud_notify(uuid,uuid,boolean),
    public.emlis_cloud_dispatch(text,text,timestamptz,uuid,uuid) to service_role;
notify pgrst,'reload schema';
commit;
