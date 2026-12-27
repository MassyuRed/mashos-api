-- The API authenticates the viewer. Match the live feed's sharing and consent
-- rules again at write time. An individual read never advances friend_feed_reads.
create function public.emlis_notice_read(p_viewer uuid, p_ids bigint[])
returns boolean
language plpgsql volatile security definer set search_path = ''
as $$
declare
    matched integer;
begin
    if p_viewer is null or p_ids is null or array_ndims(p_ids) is distinct from 1
       or cardinality(p_ids) not between 1 and 20
       or (select count(distinct id) from unnest(p_ids) as t(id) where id > 0) <> cardinality(p_ids)
       or (emlis_health_consent.server_status(p_viewer)->>'granted')::boolean is not true then
        return false;
    end if;

    with authorized as materialized (
        select f.id
        from public.friend_emotion_feed f
        where f.viewer_user_id = p_viewer and f.id = any(p_ids)
          and exists (
              select 1 from public.follow_author_visibility_effective_v1 v
              where v.follower_user_id = p_viewer and v.author_user_id = f.owner_user_id
                and v.can_receive_emotion_notifications
          )
          and (emlis_health_consent.server_status(f.owner_user_id)->>'granted')::boolean is true
        order by f.id for update of f
    ), applied as (
        update public.friend_emotion_feed f
            set web_push_read_at = statement_timestamp()
        where f.viewer_user_id = p_viewer and f.id in (select id from authorized)
          and (select count(*) from authorized) = cardinality(p_ids)
          and f.web_push_read_at is null
        returning f.id
    )
    select count(*) into matched from authorized;
    return matched = cardinality(p_ids);
end;
$$;

-- Older unread rows must remain reachable after the first 20 are acknowledged.
-- Keyset pagination also distinguishes two rows with the same creation time.
create function public.emlis_notice_page(p_viewer uuid, p_before bigint)
returns jsonb
language sql stable security definer set search_path = ''
as $$
    with visible as not materialized (
        select f.id, f.viewer_user_id, f.owner_user_id, f.owner_name, f.items,
               f.created_at, f.web_push_read_at
        from public.friend_emotion_feed f
        join public.follow_author_visibility_effective_v1 v
          on v.follower_user_id = f.viewer_user_id and v.author_user_id = f.owner_user_id
        where f.viewer_user_id = p_viewer and v.can_receive_emotion_notifications
          and (emlis_health_consent.server_status(p_viewer)->>'granted')::boolean is true
          and (emlis_health_consent.server_status(f.owner_user_id)->>'granted')::boolean is true
    )
    select (
        select coalesce(jsonb_agg(to_jsonb(item) order by item.created_at desc, item.id desc), '[]'::jsonb)
        from (
            select f.id, f.viewer_user_id, f.owner_user_id, f.owner_name, f.items, f.created_at,
                   f.web_push_read_at is not null or coalesce(f.created_at <= r.last_read_at, false) as is_read
            from visible f
            left join public.friend_feed_reads r on r.user_id = p_viewer
            where (f.created_at, f.id) < (anchor.created_at, anchor.id)
            order by f.created_at desc, f.id desc
            limit 20
        ) item
    )
    from visible anchor where anchor.id = p_before;
$$;

revoke all on function public.emlis_notice_read(uuid, bigint[]) from public, anon, authenticated;
revoke all on function public.emlis_notice_page(uuid, bigint) from public, anon, authenticated;
grant execute on function public.emlis_notice_read(uuid, bigint[]) to service_role;
grant execute on function public.emlis_notice_page(uuid, bigint) to service_role;
notify pgrst, 'reload schema';
