begin;

create table public.web_push_subscriptions (
    id uuid primary key default gen_random_uuid(),
    owner_id uuid not null references public.profiles(id) on delete cascade,
    endpoint text not null unique check (octet_length(endpoint) between 20 and 1024),
    p256dh text not null check (octet_length(p256dh) = 87),
    auth_secret text not null check (octet_length(auth_secret) = 22),
    vapid_key_id text not null check (octet_length(vapid_key_id) = 64),
    expires_at timestamptz,
    registered_at timestamptz not null default clock_timestamp()
);
create index web_push_subscriptions_owner on public.web_push_subscriptions(owner_id);

create table public.web_push_events (
    id uuid primary key default gen_random_uuid(),
    owner_id uuid not null references public.profiles(id) on delete cascade,
    actor_id uuid not null references public.profiles(id) on delete cascade,
    kind text not null check (kind in ('emotion_log','follow_request','deep_insight_theme_ready','watashi_map_updated')),
    source_id uuid not null,
    created_at timestamptz not null default clock_timestamp(),
    expires_at timestamptz not null default (clock_timestamp() + interval '24 hours'),
    unique (owner_id, kind, source_id)
);
create index web_push_events_expiry on public.web_push_events(expires_at);

create table public.web_push_deliveries (
    event_id uuid not null references public.web_push_events(id) on delete cascade,
    subscription_id uuid not null references public.web_push_subscriptions(id) on delete cascade,
    state text not null check (state in ('claimed','accepted','retry','failed','unknown')),
    claim_id uuid not null,
    attempts integer not null check (attempts between 1 and 5),
    updated_at timestamptz not null default clock_timestamp(),
    primary key (event_id, subscription_id)
);

alter table public.web_push_subscriptions enable row level security;
alter table public.web_push_events enable row level security;
alter table public.web_push_deliveries enable row level security;
revoke all on public.web_push_subscriptions, public.web_push_events, public.web_push_deliveries
    from public, anon, authenticated, service_role;
grant select,insert,update,delete on public.web_push_subscriptions, public.web_push_events, public.web_push_deliveries
    to service_role;

create function public.web_push_register_subscription(
    p_owner uuid, p_endpoint text, p_p256dh text, p_auth text, p_key_id text, p_expires_at timestamptz
) returns jsonb language plpgsql volatile security invoker set search_path = '' as $$
declare
    existing public.web_push_subscriptions%rowtype;
begin
    -- Serialize the per-owner device cap and reserve an endpoint for one owner.
    perform pg_advisory_xact_lock(hashtextextended('web-push-owner:' || p_owner::text, 0));
    perform pg_advisory_xact_lock(hashtextextended('web-push-endpoint:' || p_endpoint, 0));
    select * into existing from public.web_push_subscriptions where endpoint=p_endpoint for update;

    if found and (existing.owner_id <> p_owner or existing.p256dh <> p_p256dh
            or existing.auth_secret <> p_auth or existing.vapid_key_id <> p_key_id) then
        return jsonb_build_object('registered',false,'reason','endpoint_conflict');
    end if;

    if existing.owner_id is distinct from p_owner and (
        select count(*) from public.web_push_subscriptions s
        where s.owner_id=p_owner and s.vapid_key_id=p_key_id
          and (s.expires_at is null or s.expires_at>clock_timestamp())
    ) >= 10 then
        return jsonb_build_object('registered',false,'reason','device_limit');
    end if;

    if existing.owner_id=p_owner then
        update public.web_push_subscriptions set expires_at=p_expires_at where id=existing.id;
    else
        insert into public.web_push_subscriptions(owner_id,endpoint,p256dh,auth_secret,vapid_key_id,expires_at)
            values(p_owner,p_endpoint,p_p256dh,p_auth,p_key_id,p_expires_at);
    end if;
    return jsonb_build_object('registered',true);
end;
$$;

create function public.web_push_subscription_status(
    p_owner uuid, p_endpoint text, p_p256dh text, p_auth text, p_key_id text
) returns boolean language sql stable security invoker set search_path = '' as $$
    select exists (
        select 1 from public.web_push_subscriptions s
        where s.owner_id=p_owner and s.endpoint=p_endpoint and s.p256dh=p_p256dh
          and s.auth_secret=p_auth and s.vapid_key_id=p_key_id
          and (s.expires_at is null or s.expires_at>statement_timestamp())
    );
$$;

create function public.web_push_remove_subscription(p_owner uuid, p_endpoint text)
returns jsonb language plpgsql volatile security invoker set search_path = '' as $$
begin
    perform pg_advisory_xact_lock(hashtextextended('web-push-endpoint:' || p_endpoint, 0));
    delete from public.web_push_subscriptions where owner_id=p_owner and endpoint=p_endpoint;
    return jsonb_build_object('removed',true);
end;
$$;

create function public.web_push_theme_eligible(p_owner uuid, p_question uuid)
returns boolean language sql stable security invoker set search_path = '' as $$
    select public.deep_insight_has_paid_plan(p_owner) and exists (
        select 1
        from public.deep_insight_questions q
        join public.deep_insight_theme_notification_settings pref on pref.user_id=q.user_id and pref.enabled
        where q.user_id=p_owner and q.id=p_question and q.lane='theme'
          and q.issued_at + public.deep_insight_theme_cooldown(public.subscription_effective_tier(p_owner))
            <= statement_timestamp()
          and q.id=(
              select latest.id from public.deep_insight_questions latest
              where latest.user_id=p_owner and latest.lane='theme'
              order by latest.issued_at desc,latest.id limit 1
          )
    );
$$;

create function public.web_push_event_metadata(p_event uuid, p_owner uuid)
returns jsonb language sql stable security invoker set search_path = '' as $$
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
$$;

create function public.web_push_enqueue_event(p_kind text, p_source uuid, p_actor uuid, p_owner uuid)
returns boolean language plpgsql volatile security invoker set search_path = '' as $$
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
$$;

create function public.web_push_from_native_job()
returns trigger language plpgsql volatile security invoker set search_path = '' as $$
declare
    payload jsonb := new.payload;
    event_kind text := payload->>'event_type';
    actor uuid;
    recipient uuid;
    source_id uuid;
begin
    if payload->>'recipient_mode' <> 'user_ids' or jsonb_array_length(payload->'recipient_user_ids') <> 1 then
        return new;
    end if;
    actor := (payload->>'actor_user_id')::uuid;
    recipient := (payload->'recipient_user_ids'->>0)::uuid;
    if actor is distinct from new.user_id or payload->'data'->>'type' is distinct from event_kind
        or (payload->'data'->>'user_id')::uuid is distinct from recipient
        or (payload->'exclude_user_ids') ? recipient::text then return new; end if;

    if event_kind='follow_request' and actor<>recipient then
        source_id := (payload->'data'->>'request_id')::uuid;
    elsif event_kind='watashi_map_updated' and actor=recipient then
        source_id := (payload->'data'->>'report_id')::uuid;
        if payload->'data'->>'version_key' is distinct from ('artifact:'||replace(source_id::text,'-','')||'@1') then
            return new;
        end if;
    else
        return new;
    end if;
    if source_id is not null then
        perform public.web_push_enqueue_event(event_kind,source_id,actor,recipient);
    end if;
    return new;
exception when others then
    raise warning 'Web Push fanout unavailable (%).', sqlstate;
    return new;
end;
$$;

create trigger web_push_from_native_job after insert on public.astor_jobs for each row
    when (new.job_type='send_fcm_push_v1' and new.payload->>'event_type' in ('follow_request','watashi_map_updated'))
    execute function public.web_push_from_native_job();

create function public.web_push_from_emotion_log()
returns trigger language plpgsql volatile security invoker set search_path = '' as $$
declare
    source_id uuid;
begin
    if new.owner_user_id=new.viewer_user_id then return new; end if;
    if not exists(select 1 from public.web_push_subscriptions s where s.owner_id=new.viewer_user_id) then
        return new;
    end if;
    -- A feed row exists only for opted-in records and excludes self-understanding.
    -- Do not guess which record to use if two inputs share an exact timestamp.
    select min(i.id::text)::uuid into source_id from public.emotions i
        where i.user_id=new.owner_user_id and i.created_at=(new.created_at at time zone 'UTC')
        having count(*)=1 and bool_and(i.is_secret is false);
    if source_id is not null then
        perform public.web_push_enqueue_event('emotion_log',source_id,new.owner_user_id,new.viewer_user_id);
    end if;
    return new;
exception when others then
    raise warning 'Web Push emotion fanout unavailable (%).', sqlstate;
    return new;
end;
$$;

create trigger web_push_from_emotion_log after insert on public.friend_emotion_feed for each row
    execute function public.web_push_from_emotion_log();

create function public.web_push_enqueue_theme_due(p_key_id text, p_limit integer default 50)
returns integer language plpgsql volatile security invoker set search_path = '' as $$
declare
    due record;
    queued integer := 0;
begin
    for due in
        select p.user_id, q.id
        from public.deep_insight_theme_notification_settings p
        join public.profiles profile on profile.id=p.user_id
        cross join lateral (
            select id, issued_at from public.deep_insight_questions
            where user_id=p.user_id and lane='theme'
            order by issued_at desc,id limit 1
        ) q
        where p.enabled and profile.push_enabled is distinct from false
          and exists (
              select 1 from public.web_push_subscriptions s
              where s.owner_id=p.user_id and s.vapid_key_id=p_key_id
                and (s.expires_at is null or s.expires_at>statement_timestamp())
          )
          and public.web_push_theme_eligible(p.user_id,q.id)
          and q.issued_at+public.deep_insight_theme_cooldown(public.subscription_effective_tier(p.user_id))
             > statement_timestamp()-interval '24 hours'
          and not exists (
              select 1 from public.web_push_events e
              where e.kind='deep_insight_theme_ready' and e.owner_id=p.user_id and e.source_id=q.id
          )
        order by q.issued_at,q.id limit least(greatest(coalesce(p_limit,50),1),100)
    loop
        if public.web_push_enqueue_event('deep_insight_theme_ready',due.id,due.user_id,due.user_id) then
            queued := queued+1;
        end if;
    end loop;
    return queued;
end;
$$;

create function public.web_push_pending_subscriptions(p_event uuid, p_owner uuid, p_key_id text)
returns jsonb language sql stable security invoker set search_path = '' as $$
    select coalesce(jsonb_agg(s.id order by s.id),'[]'::jsonb)
    from public.web_push_events e
    join public.web_push_subscriptions s on s.owner_id=e.owner_id and s.registered_at<=e.created_at
    left join public.web_push_deliveries d on d.event_id=e.id and d.subscription_id=s.id
    where e.id=p_event and e.owner_id=p_owner and e.expires_at>statement_timestamp() and s.vapid_key_id=p_key_id
      and (s.expires_at is null or s.expires_at>statement_timestamp())
      and (d.state is null or (d.state='retry' and d.attempts<5));
$$;

create function public.web_push_claim_delivery(p_event uuid, p_owner uuid, p_subscription uuid, p_key_id text)
returns jsonb language plpgsql volatile security invoker set search_path = '' as $$
declare
    sub public.web_push_subscriptions%rowtype;
    claim uuid;
begin
    -- Match the existing theme issuance and settings lock.
    if exists(select 1 from public.web_push_events where id=p_event and owner_id=p_owner and kind='deep_insight_theme_ready') then
        perform pg_advisory_xact_lock(hashtextextended('deep-insight:' || p_owner::text,0));
    end if;
    perform 1 from public.profiles where id=p_owner and push_enabled is distinct from false for share;
    if not found or public.web_push_event_metadata(p_event,p_owner) is null then return null; end if;

    select s.* into sub from public.web_push_subscriptions s
    join public.web_push_events e on e.owner_id=s.owner_id and s.registered_at<=e.created_at
    where s.id=p_subscription and s.owner_id=p_owner and s.vapid_key_id=p_key_id and e.id=p_event
      and (s.expires_at is null or s.expires_at>clock_timestamp())
    for update of s;
    if not found then return null; end if;

    insert into public.web_push_deliveries as d(event_id,subscription_id,state,claim_id,attempts)
        values(p_event,p_subscription,'claimed',gen_random_uuid(),1)
        on conflict(event_id,subscription_id) do update
        set state='claimed', claim_id=excluded.claim_id, attempts=d.attempts+1, updated_at=clock_timestamp()
        where d.state='retry' and d.attempts<5
        returning claim_id into claim;
    if claim is null then return null; end if;
    return jsonb_build_object('claim_id',claim,'endpoint',sub.endpoint,'p256dh',sub.p256dh,'auth',sub.auth_secret);
end;
$$;

create function public.web_push_finish_delivery(p_event uuid, p_subscription uuid, p_claim uuid, p_state text)
returns boolean language plpgsql volatile security invoker set search_path = '' as $$
begin
    if p_state='expired' then
        delete from public.web_push_subscriptions s
        using public.web_push_deliveries d
        where s.id=p_subscription and d.subscription_id=s.id and d.event_id=p_event
          and d.claim_id=p_claim and d.state='claimed';
    elsif p_state in ('accepted','retry','failed','unknown') then
        update public.web_push_deliveries set state=p_state, updated_at=clock_timestamp()
        where event_id=p_event and subscription_id=p_subscription and claim_id=p_claim and state='claimed';
    else
        return false;
    end if;
    return found;
end;
$$;

create function public.web_push_prune()
returns void language sql volatile security invoker set search_path = '' as $$
    delete from public.web_push_events where id in (
        select id from public.web_push_events where expires_at<statement_timestamp()-interval '24 hours' limit 500
    );
    delete from public.web_push_subscriptions where id in (
        select id from public.web_push_subscriptions where expires_at<=statement_timestamp() limit 500
    );
$$;

revoke all on function public.web_push_register_subscription(uuid,text,text,text,text,timestamptz),
    public.web_push_subscription_status(uuid,text,text,text,text),
    public.web_push_remove_subscription(uuid,text), public.web_push_theme_eligible(uuid,uuid),
    public.web_push_event_metadata(uuid,uuid), public.web_push_enqueue_event(text,uuid,uuid,uuid),
    public.web_push_from_native_job(), public.web_push_from_emotion_log(),
    public.web_push_enqueue_theme_due(text,integer), public.web_push_pending_subscriptions(uuid,uuid,text),
    public.web_push_claim_delivery(uuid,uuid,uuid,text), public.web_push_finish_delivery(uuid,uuid,uuid,text),
    public.web_push_prune() from public, anon, authenticated;

grant execute on function public.web_push_register_subscription(uuid,text,text,text,text,timestamptz),
    public.web_push_subscription_status(uuid,text,text,text,text),
    public.web_push_remove_subscription(uuid,text), public.web_push_theme_eligible(uuid,uuid),
    public.web_push_event_metadata(uuid,uuid), public.web_push_enqueue_event(text,uuid,uuid,uuid),
    public.web_push_from_native_job(), public.web_push_from_emotion_log(),
    public.web_push_enqueue_theme_due(text,integer), public.web_push_pending_subscriptions(uuid,uuid,text),
    public.web_push_claim_delivery(uuid,uuid,uuid,text), public.web_push_finish_delivery(uuid,uuid,uuid,text),
    public.web_push_prune() to service_role;

notify pgrst, 'reload schema';
commit;
