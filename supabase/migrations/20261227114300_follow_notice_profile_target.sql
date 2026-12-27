-- Use the existing relationship for profile navigation, including older notices.
-- The person's share code is not part of the notice.
set local lock_timeout = '3s';

create or replace function public.emlis_follow_notice_page(p_owner uuid, p_offset int, p_limit int)
returns jsonb language sql stable security invoker set search_path = '' as $$
  select jsonb_build_object(
    'unread_count', (select count(*) from emlis_follow_inbox.notices
                     where owner_user_id = p_owner and read_at is null),
    'items', coalesce((
      select jsonb_agg(jsonb_build_object(
        'id', n.id, 'published_at', n.created_at, 'read_at', n.read_at,
        'display_name', p.display_name, 'follower_user_id', n.viewer_user_id
      ) order by n.created_at desc, n.id desc)
      from (select id, viewer_user_id, created_at, read_at from emlis_follow_inbox.notices
            where owner_user_id = p_owner order by created_at desc, id desc
            limit least(500, greatest(0, p_limit)) offset greatest(0, p_offset)) n
      join public.profiles p on p.id = n.viewer_user_id
    ), '[]'::jsonb)
  )
$$;

revoke all on function public.emlis_follow_notice_page(uuid,int,int) from public, anon, authenticated;
grant execute on function public.emlis_follow_notice_page(uuid,int,int) to service_role;
notify pgrst, 'reload schema';
