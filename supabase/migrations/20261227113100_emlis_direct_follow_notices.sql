-- Private, in-app only. No historical backfill, app_notices rows or delivery jobs.
set local lock_timeout = '3s';

create schema emlis_follow_inbox;
revoke all on schema emlis_follow_inbox from public, anon, authenticated;
grant usage on schema emlis_follow_inbox to service_role;

create table emlis_follow_inbox.notices (
  id uuid primary key default gen_random_uuid(),
  owner_user_id uuid not null,
  viewer_user_id uuid not null,
  created_at timestamptz not null default now(),
  read_at timestamptz,
  unique (owner_user_id, viewer_user_id),
  foreign key (viewer_user_id, owner_user_id)
    references public.myprofile_links(viewer_user_id, owner_user_id) on delete cascade
);
alter table emlis_follow_inbox.notices enable row level security;
revoke all on emlis_follow_inbox.notices from public, anon, authenticated, service_role;
grant select, insert, update (read_at) on emlis_follow_inbox.notices to service_role;
create index notices_by_owner on emlis_follow_inbox.notices(owner_user_id, created_at desc, id desc);
create index notices_unread on emlis_follow_inbox.notices(owner_user_id) where read_at is null;

-- Called exclusively by the direct branch. Approval continues to insert the link alone.
create function public.emlis_direct_follow(p_viewer uuid, p_owner uuid)
returns boolean language plpgsql security invoker set search_path = '' as $$
begin
  if p_viewer is null or p_owner is null or p_viewer = p_owner then
    raise exception 'invalid follow' using errcode = '22023';
  end if;
  -- Recheck at insertion, including the legacy setting. Existing links never
  -- gain a notice on retry, even after the owner changes the approval setting.
  if (select coalesce(requires_follow_approval, is_private_account, false)
      from public.account_visibility_settings where user_id = p_owner for share) then
    return false;
  end if;

  with added as (
    insert into public.myprofile_links(viewer_user_id, owner_user_id)
    values (p_viewer, p_owner)
    on conflict (viewer_user_id, owner_user_id) do nothing
    returning viewer_user_id, owner_user_id, created_at
  )
  insert into emlis_follow_inbox.notices(viewer_user_id, owner_user_id, created_at)
  select viewer_user_id, owner_user_id, coalesce(created_at, now()) from added;
  return true;
end
$$;

-- A zero-sized page is the badge check. Resolve names only for the requested rows.
create function public.emlis_follow_notice_page(p_owner uuid, p_offset int, p_limit int)
returns jsonb language sql stable security invoker set search_path = '' as $$
  select jsonb_build_object(
    'unread_count', (select count(*) from emlis_follow_inbox.notices
                     where owner_user_id = p_owner and read_at is null),
    'items', coalesce((
      select jsonb_agg(jsonb_build_object(
        'id', n.id, 'published_at', n.created_at, 'read_at', n.read_at,
        'display_name', p.display_name
      ) order by n.created_at desc, n.id desc)
      from (select id, viewer_user_id, created_at, read_at from emlis_follow_inbox.notices
            where owner_user_id = p_owner order by created_at desc, id desc
            limit least(500, greatest(0, p_limit)) offset greatest(0, p_offset)) n
      join public.profiles p on p.id = n.viewer_user_id
    ), '[]'::jsonb)
  )
$$;

create function public.emlis_read_follow_notices(p_owner uuid, p_ids uuid[])
returns integer language sql volatile security invoker set search_path = '' as $$
  with marked as (
    update emlis_follow_inbox.notices set read_at = now()
    where owner_user_id = p_owner and id = any(p_ids) and read_at is null
    returning 1
  ) select count(*)::integer from marked
$$;

revoke all on function public.emlis_direct_follow(uuid,uuid),
  public.emlis_follow_notice_page(uuid,int,int), public.emlis_read_follow_notices(uuid,uuid[])
  from public, anon, authenticated;
grant execute on function public.emlis_direct_follow(uuid,uuid),
  public.emlis_follow_notice_page(uuid,int,int), public.emlis_read_follow_notices(uuid,uuid[])
  to service_role;
notify pgrst, 'reload schema';
