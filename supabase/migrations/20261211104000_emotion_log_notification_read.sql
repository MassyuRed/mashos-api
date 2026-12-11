begin;

alter table public.friend_emotion_feed add column web_push_read_at timestamptz;

-- Keep the existing read-through cursor and compose it with single-row reads.
-- The original feed RPC and its response remain available to existing workers.
create function public.emotion_log_feed_with_read_state(p_viewer_user_id uuid, p_limit integer)
returns jsonb language plpgsql stable security definer set search_path = '' as $$
declare
    last_read timestamptz;
    feed_items jsonb;
    has_unread boolean;
begin
    if p_viewer_user_id is null or p_limit is null or p_limit not between 1 and 50 then
        raise exception 'FOLLOW_VISIBILITY_INVALID';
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
        order by f.created_at desc, f.id desc
        limit p_limit
    ) f;

    select exists (
        select 1 from public.friend_emotion_feed f
        join public.follow_author_visibility_effective_v1 v
            on v.follower_user_id = f.viewer_user_id and v.author_user_id = f.owner_user_id
        where f.viewer_user_id = p_viewer_user_id and v.can_receive_emotion_notifications
            and f.created_at > coalesce(last_read, '-infinity'::timestamptz)
            and f.web_push_read_at is null
    ) into has_unread;

    return jsonb_build_object('items', feed_items, 'last_read_at', last_read, 'has_unread', has_unread);
end;
$$;

-- Resolve the actual recipient's materialized feed row, including a row older
-- than the newest page. Source privacy and both users' settings are current.
create function public.web_push_emotion_feed_item(p_event uuid, p_owner uuid, p_mark_read boolean)
returns jsonb language sql volatile security invoker set search_path = '' as $$
    with eligible as materialized (
        select public.web_push_event_metadata(p_event, p_owner) as event
    ), matching as materialized (
        select f.id, f.owner_name, f.items, f.created_at, f.web_push_read_at
        from eligible e
        join public.emotions i on i.id = (e.event->>'source_id')::uuid
        join public.friend_emotion_feed f on f.owner_user_id = i.user_id
            and f.viewer_user_id = p_owner and f.created_at = (i.created_at at time zone 'UTC')
        where e.event->>'type' = 'emotion_log'
            and public.emotion_notification_recipients_allowed(i.user_id, array[p_owner]) ? p_owner::text
            and not exists (
                select 1 from public.emotion_notification_settings pref
                where pref.viewer_user_id = p_owner and pref.owner_user_id in (i.user_id, p_owner)
                    and pref.is_enabled is false
            )
    ), target as (
        select * from matching where (select count(*) from matching) = 1
    ), marked as (
        update public.friend_emotion_feed f
        set web_push_read_at = coalesce(f.web_push_read_at, clock_timestamp())
        from target t
        where p_mark_read is true and f.id = t.id and f.viewer_user_id = p_owner
        returning f.id
    )
    select jsonb_build_object(
        'id', t.id, 'owner_name', t.owner_name, 'items', t.items, 'created_at', t.created_at,
        'is_read', m.id is not null or t.web_push_read_at is not null
            or coalesce(t.created_at <= r.last_read_at, false)
    )
    from target t
    left join marked m on m.id = t.id
    left join public.friend_feed_reads r on r.user_id = p_owner
    where p_mark_read is false or m.id is not null;
$$;

revoke all on function public.emotion_log_feed_with_read_state(uuid,integer),
    public.web_push_emotion_feed_item(uuid,uuid,boolean) from public, anon, authenticated;
grant execute on function public.emotion_log_feed_with_read_state(uuid,integer),
    public.web_push_emotion_feed_item(uuid,uuid,boolean) to service_role;

commit;
