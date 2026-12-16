-- Isolated PG17 rehearsal only. Keep exactly one existing feed item per
-- input and recipient. A failed push cannot create a second inbox entry.
begin;
do $$ begin
  if current_database() <> 'emlis_disposable_notice'
      or to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires disposable notice trial';
  end if;
end $$;

-- A source pointer survives lost HTTP responses and the Web event's TTL.
-- No device identifier, raw diary, push token, or new notification contents.
alter table public.friend_emotion_feed add column catch_up_input uuid
  references public.emotions(id) on delete cascade;
create unique index notice_once on public.friend_emotion_feed(viewer_user_id,catch_up_input)
  where catch_up_input is not null;
create index notice_waiting on public.friend_emotion_feed(viewer_user_id,id)
  where catch_up_input is not null and web_push_read_at is null;
create index notice_recent on public.friend_emotion_feed(viewer_user_id,created_at desc,id desc);

create function recovery_model.notice_catch_up() returns trigger
language plpgsql security invoker set search_path='' as $$
declare
  source uuid;
  recipient uuid;
  actor uuid;
begin
  if new.notice_phase in ('prepared','started') and new.job_type='send_fcm_push_v1' then
    select l.input_id,(new.payload->'recipient_user_ids'->>0)::uuid,new.user_id
      into source,recipient,actor from recovery_model.notification_links l
      where l.job_key=new.job_key and l.payload_tag=sha256(convert_to(new.payload::text,'UTF8'))
        and jsonb_array_length(new.payload->'recipient_user_ids')=1;
  elsif new.notice_phase='web' and new.job_type='send_web_push_v1' then
    select e.source_id,e.owner_id,e.actor_id into source,recipient,actor
      from public.web_push_events e where new.job_key='web_push:'||e.id::text
        and e.kind='emotion_log' and e.owner_id=new.user_id
        and new.payload=jsonb_build_object('event_id',e.id);
  end if;
  if source is null then return new; end if;
  -- This UPDATE and the failed delivery record commit or roll back together.
  -- A late second channel cannot undo a previous individual acknowledgement.
  update public.friend_emotion_feed f set catch_up_input=source
    from public.emotions i where i.id=source and i.user_id=actor
    and f.viewer_user_id=recipient and f.owner_user_id=i.user_id
    and f.created_at=(i.created_at at time zone 'UTC') and f.catch_up_input is null
    and recovery_model.notice_visible(actor,recipient,f.created_at,f.items)
    and not exists(select from public.friend_emotion_feed x
        where x.viewer_user_id=recipient and x.owner_user_id=actor
          and x.created_at=f.created_at and x.id<>f.id);
  return new;
end $$;
revoke all on function recovery_model.notice_catch_up() from public,anon,authenticated;
create trigger notice_on_uncertain after update of status on public.astor_jobs
  for each row when (new.status='failed' and new.notice_phase is not null)
  execute function recovery_model.notice_catch_up();

-- Same authorization as delivery, evaluated in a fresh snapshot on each
-- list, unread query, page and explicit read. Never use cached visibility.
create function recovery_model.visible_notices(p_viewer uuid)
returns setof public.friend_emotion_feed language sql stable security invoker set search_path='' as $$
  select f.* from public.friend_emotion_feed f
    where f.viewer_user_id=p_viewer
      and recovery_model.notice_visible(f.owner_user_id,p_viewer,f.created_at,f.items)
      and (f.catch_up_input is null or exists(select 1 from public.emotions e
          where e.id=f.catch_up_input and e.user_id=f.owner_user_id
            and (e.created_at at time zone 'UTC')=f.created_at))
$$;

create function recovery_model.notice_value(f public.friend_emotion_feed,is_read boolean)
returns jsonb language sql stable security invoker set search_path='' as $$
  select jsonb_build_object('id',f.id,'viewer_user_id',f.viewer_user_id,
      'owner_user_id',f.owner_user_id,'owner_name',f.owner_name,'items',f.items,
      'created_at',f.created_at,'is_read',is_read)
$$;

-- Keep the ordinary timestamp cursor for normal entries. It cannot acknowledge
-- an older missed event or another event with the same timestamp. Use the
-- existing single-item read column for app and Web. Fetching is not reading.
create or replace function public.emotion_log_feed_with_read_state(p_viewer_user_id uuid,p_limit integer)
returns jsonb language plpgsql stable security invoker set search_path='' as $$
declare
  last_read timestamptz;
  result jsonb;
begin
  if p_viewer_user_id is null or p_limit is null or p_limit not between 1 and 50 then
    raise exception 'FOLLOW_VISIBILITY_INVALID';
  end if;
  select last_read_at into last_read from public.friend_feed_reads where user_id=p_viewer_user_id;
  with visible as materialized (
    select f, f.id,f.created_at,
        f.web_push_read_at is null and f.catch_up_input is not null as pending,
        f.web_push_read_at is not null or
          (f.catch_up_input is null and coalesce(f.created_at<=last_read,false)) as is_read
      from recovery_model.visible_notices(p_viewer_user_id) f
  ), oldest as (
    select id from visible where pending order by id limit least(5,p_limit/2)
  ), page as (
    -- A single-row status query must still return the newest visible head.
    -- For a full page, advance past acknowledged items when unread ones remain.
    select * from visible v order by v.id in (select id from oldest) desc,
        case when p_limit>1 then v.is_read else false end,v.created_at desc,v.id desc
      limit p_limit
  )
  select jsonb_build_object('items',coalesce(jsonb_agg(recovery_model.notice_value(f,is_read)
      order by created_at desc,id desc),'[]'::jsonb),'last_read_at',last_read,
      'has_unread',exists(select from visible where not is_read))
    into result from page;
  return result;
end $$;

-- Optional keyset traversal of unresolved entries. IDs are recipient scoped.
-- Reopen from zero after loss; there is no persisted read-through offset.
create function public.emlis_notice_page(p_viewer uuid,p_after bigint)
returns jsonb language sql stable security invoker set search_path='' as $$
  select coalesce(jsonb_agg(recovery_model.notice_value(x.f,false) order by x.id),'[]'::jsonb)
    from (select f,f.id from recovery_model.visible_notices(p_viewer) f
       where p_after>=0 and f.id>p_after and f.catch_up_input is not null
         and f.web_push_read_at is null order by f.id limit 20) x
$$;

-- A mixed authorized/foreign list fails atomically. Repeated opens and
-- concurrent user acknowledgements preserve the original read time.
create function public.emlis_notice_read(p_viewer uuid,p_ids bigint[])
returns boolean language plpgsql security invoker set search_path='' as $$
declare
  ids bigint[];
  actor uuid;
begin
  if p_viewer is null or p_ids is null or cardinality(p_ids) not between 1 and 20
      or (select count(distinct id) from unnest(p_ids) id)<>cardinality(p_ids) then return false; end if;
  for actor in select distinct owner_user_id from public.friend_emotion_feed
      where viewer_user_id=p_viewer and id=any(p_ids) order by owner_user_id loop
    perform moderation_internal.lock_pair(actor,p_viewer);
  end loop;
  perform 1 from public.friend_emotion_feed where viewer_user_id=p_viewer and id=any(p_ids)
    order by id for update;
  select array_agg(id) into ids from recovery_model.visible_notices(p_viewer) where id=any(p_ids);
  if cardinality(ids) is distinct from cardinality(p_ids) then return false; end if;
  update public.friend_emotion_feed set web_push_read_at=clock_timestamp()
    where viewer_user_id=p_viewer and id=any(ids) and web_push_read_at is null;
  return true;
end $$;
revoke all on function public.emotion_log_feed_with_read_state(uuid,integer),
    public.emlis_notice_page(uuid,bigint),public.emlis_notice_read(uuid,bigint[]),
    recovery_model.visible_notices(uuid),recovery_model.notice_value(public.friend_emotion_feed,boolean)
    from public,anon,authenticated;
grant execute on function public.emotion_log_feed_with_read_state(uuid,integer),
    public.emlis_notice_page(uuid,bigint),public.emlis_notice_read(uuid,bigint[]),
    recovery_model.visible_notices(uuid),recovery_model.notice_value(public.friend_emotion_feed,boolean)
    to service_role;
commit;
