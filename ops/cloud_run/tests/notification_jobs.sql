-- Isolated fixture only. No network calls. A failed reservation rolls back
-- the feed, its existing Web trigger, the FCM jobs and all refresh jobs.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires the disposable recovery test fixture';
  end if;
end $$;

-- One private pointer to the source per native job. Keep no diary text,
-- recipient list or device identifier here. Either deletion revokes the link.
create table recovery_model.notification_links(
  job_key text primary key references public.astor_jobs(job_key) on delete cascade,
  input_id uuid not null references public.emotions(id) on delete cascade,
  payload_tag bytea not null
);
create index fixture_links_input on recovery_model.notification_links(input_id);
alter table recovery_model.notification_links enable row level security;
revoke all on recovery_model.notification_links from public,anon,authenticated;
grant select,insert on recovery_model.notification_links to service_role;

create function recovery_model.notification_viewers(sender_id uuid)
returns uuid[] language sql volatile security invoker set search_path='' as $$
  select coalesce(array_agg(v.id order by v.id),'{}'::uuid[])
    from (select value::uuid as id from jsonb_array_elements_text(
        public.emotion_notification_recipients_allowed(sender_id,array(
          select viewer_user_id from public.myprofile_links where owner_user_id=sender_id
            and viewer_user_id<>sender_id)))) v
    where not exists(select from public.emotion_notification_settings n
        where n.viewer_user_id=v.id and n.owner_user_id in (sender_id,v.id) and n.is_enabled is false);
$$;
revoke all on function recovery_model.notification_viewers(uuid) from public,anon,authenticated;
grant execute on function recovery_model.notification_viewers(uuid) to service_role;

create function public.emlis_queue_notification(p_input_id uuid,p_token uuid,p_recipients jsonb)
returns boolean language plpgsql security invoker set search_path='' set timezone='UTC' as $$
declare
  e public.emotions;
  item recovery_model.effects;
  viewers uuid[];
  confirmed uuid[];
  viewer uuid;
  push boolean;
  enabled boolean;
  eligible_web boolean;
  sender text;
  labels jsonb;
  notice text;
  refresh jsonb;
  due timestamptz;
  stamp text;
  delivery_key text;
  delivery_tag bytea;
begin
  if jsonb_typeof(p_recipients) is distinct from 'array' then return false; end if;
  if exists(select from jsonb_array_elements(p_recipients) r
      where jsonb_typeof(r) is distinct from 'object'
        or jsonb_typeof(r->'viewer_user_id') is distinct from 'string'
        or jsonb_typeof(r->'push_enabled') is distinct from 'boolean'
        or r->>'viewer_user_id' !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
        or r->>'viewer_user_id' = '00000000-0000-0000-0000-000000000000'
        or r - array['viewer_user_id','push_enabled'] <> '{}'::jsonb)
    then return false; end if;
  select coalesce(array_agg(distinct (r->>'viewer_user_id')::uuid order by (r->>'viewer_user_id')::uuid),
                  '{}'::uuid[]), bool_and((r->>'push_enabled')::boolean)
    into viewers,push from jsonb_array_elements(p_recipients) r;
  if cardinality(viewers)<>jsonb_array_length(p_recipients)
      or exists(select from jsonb_array_elements(p_recipients) r where (r->>'push_enabled')::boolean<>push)
    then return false; end if;

  select * into e from public.emotions where id=p_input_id for share;
  if not found or e.created_at is null or e.user_id=any(viewers) then return false; end if;
  select * into item from recovery_model.effects where input_id=e.id and kind='notify'
    and state='started' and atomic_started is true and token=p_token
    and expires_at>clock_timestamp() and enqueue_time+interval '5 minutes'>clock_timestamp() for update;
  if not found or item.source_tag is distinct from recovery_model.effect_tag(e) then return false; end if;
  -- The pinned web trigger joins on the owner's UTC wall time, not input_id.
  -- Never let an offset or two equal timestamps point a viewer at another input.
  if item.requested_at is distinct from (e.created_at at time zone 'UTC') or
      exists(select from public.emotions where user_id=e.user_id and created_at=e.created_at and id<>e.id)
    then return false; end if;

  select jsonb_agg(jsonb_build_object('type',v->>'type','strength',v->>'strength') order by ord),
    left(string_agg('『'||(v->>'type')||'（'||case v->>'strength'
      when 'weak' then '弱' when 'medium' then '中' when 'strong' then '強' end||'）』','  ' order by ord),180)
    into labels,notice from jsonb_array_elements(e.emotion_details::jsonb) with ordinality x(v,ord)
    where v->>'type' in ('喜び','悲しみ','怒り','不安','平穏') and v->>'strength' in ('weak','medium','strong');
  if labels is null or jsonb_array_length(labels)<>jsonb_array_length(e.emotion_details::jsonb)
    then return false; end if;
  select coalesce(nullif(btrim(display_name),''),'ユーザー') into sender
    from public.profiles where id=e.user_id for share;
  if not found then return false; end if;
  notice := left((case when sender='Friend' then 'ユーザー' else sender end)||'さんが'||notice||'を入力しました',512);
  stamp := to_char(item.requested_at at time zone 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"');

  foreach viewer in array viewers loop
    perform moderation_internal.lock_pair(e.user_id,viewer);
  end loop;
  -- Re-read the complete grant set. A caller cannot widen, truncate or
  -- substitute recipients, or bypass a whole-account or sender-specific mute.
  confirmed := recovery_model.notification_viewers(e.user_id);
  if viewers is distinct from confirmed then return false; end if;

  foreach viewer in array viewers loop
    select push_enabled is distinct from false into enabled from public.profiles where id=viewer for share;
    if not found or exists(select from public.friend_emotion_feed
        where viewer_user_id=viewer and owner_user_id=e.user_id and created_at=item.requested_at)
      or exists(select from public.web_push_events
        where owner_id=viewer and kind='emotion_log' and source_id=e.id)
      then raise exception 'Notification conflict' using errcode='P9940'; end if;
    eligible_web := enabled and e.is_secret is false and exists(
      select from public.web_push_subscriptions where owner_id=viewer
        and (expires_at is null or expires_at>clock_timestamp()));
    insert into public.friend_emotion_feed(viewer_user_id,owner_user_id,owner_name,items,created_at)
      values(viewer,e.user_id,sender,labels,item.requested_at);
    -- The existing trigger catches its own failures. Verify the expected event
    -- AND its job inside the same transaction, including the opt-out case.
    if not found or eligible_web is distinct from exists(
      select from public.web_push_events w join public.astor_jobs j on j.job_key='web_push:'||w.id::text
      where w.owner_id=viewer and w.actor_id=e.user_id and w.kind='emotion_log' and w.source_id=e.id
        and j.job_type='send_web_push_v1' and j.user_id=viewer and j.status='queued'
        and j.payload=jsonb_build_object('event_id',w.id))
      then raise exception 'Web reservation mismatch' using errcode='P9940'; end if;

    if push and enabled then
      delivery_key := 'fcm_push:emotion_log_once:'||
        encode(sha256(convert_to(e.user_id::text||':'||e.id::text||':'||viewer::text,'UTF8')),'hex');
      insert into public.astor_jobs(job_key,job_type,user_id,payload,priority,max_attempts)
        values(delivery_key,'send_fcm_push_v1',e.user_id,jsonb_build_object(
          'schema_version','fcm.push.job.v1','recipient_mode','user_ids',
          'recipient_user_ids',jsonb_build_array(viewer),'exclude_user_ids',jsonb_build_array(e.user_id),
          'title','Emlis','body',notice,'data',jsonb_build_object('type','emotion_log','target','emotion_log'),
          'event_type','emotion_log','actor_user_id',e.user_id,'chunk_index',0,'chunk_count',1,
          'queued_at',to_char(clock_timestamp() at time zone 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"')),5,1)
        on conflict(job_key) do nothing returning sha256(convert_to(payload::text,'UTF8')) into delivery_tag;
      if not found then raise exception 'Ambiguous FCM reservation' using errcode='P9940'; end if;
      insert into recovery_model.notification_links(job_key,input_id,payload_tag)
        values(delivery_key,e.id,delivery_tag);
      if not found then raise exception 'Missing notification source' using errcode='P9940'; end if;
    end if;

    refresh := jsonb_build_object('viewer_user_id',viewer,'trigger','emotion_submit','requested_at',stamp,
      'phase','emotion_log_feed_v1','surface','emotion_log','owner_user_id',e.user_id,'debounce_seconds',10);
    due := clock_timestamp()+interval '10 seconds';
    insert into public.astor_jobs as old(job_key,job_type,user_id,payload,priority,run_after,max_attempts)
      values('friend_feed_refresh_v1:'||viewer,'refresh_friend_feed_v1',viewer,refresh,18,due,8)
      on conflict(job_key) do update set
        payload=excluded.payload,updated_at=greatest(clock_timestamp(),old.updated_at+interval '1 microsecond'),
        status=case when old.status='running' then 'running' else 'queued' end,
        run_after=case when old.status='running' then old.run_after
          when old.status='queued' then greatest(old.run_after,excluded.run_after) else excluded.run_after end,
        priority=case when old.status in ('queued','running') then greatest(old.priority,18) else 18 end,
        max_attempts=case when old.status in ('queued','running') then old.max_attempts else 8 end,
        attempts=case when old.status in ('queued','running') then old.attempts else 0 end,
        worker_id=case when old.status='running' then old.worker_id end,
        started_at=case when old.status='running' then old.started_at end,
        last_error=case when old.status='running' then old.last_error end,finished_at=null
      where old.job_type=excluded.job_type and old.user_id=excluded.user_id;
    if not found then raise exception 'Feed reservation conflict' using errcode='P9940'; end if;
  end loop;
  -- A late change must undo *all* recipients in this call, not just the last.
  if viewers is distinct from recovery_model.notification_viewers(e.user_id)
      or exists(select from public.emotions where user_id=e.user_id and created_at=e.created_at and id<>e.id)
      or item.enqueue_time+interval '5 minutes'<=clock_timestamp()
      or public.emlis_effect_finish(e.id,'notify',p_token,
          case when cardinality(viewers)=0 then 'skipped' else 'queued' end) is not true
    then raise exception 'Notification claim expired' using errcode='P9940'; end if;
  return true;
exception when sqlstate 'P9940' then
  return false;
end $$;
revoke all on function public.emlis_queue_notification(uuid,uuid,jsonb) from public,anon,authenticated;
grant execute on function public.emlis_queue_notification(uuid,uuid,jsonb) to service_role;
-- Only an unchanged, current claim may enter the existing FCM handler.
-- It also rechecks recipient settings and token ownership. No SQL lock spans
-- an external call. A subsequent deletion cannot retract an accepted push.
create function public.emlis_notification_current(
  p_job_key text,p_worker_id text,p_updated_at timestamptz,p_owner uuid,p_viewer uuid
) returns boolean language sql volatile security invoker set search_path='' set timezone='UTC' as $$
  select exists(
    select from public.astor_jobs j
    join recovery_model.notification_links l on l.job_key=j.job_key
    join public.emotions e on e.id=l.input_id and e.user_id=j.user_id
    join recovery_model.effects r on r.input_id=e.id and r.kind='notify'
    join public.profiles p on p.id=p_viewer
    where j.job_key=p_job_key and j.worker_id=p_worker_id and j.updated_at=p_updated_at
      and j.job_type='send_fcm_push_v1' and j.status='running' and j.attempts=1 and j.max_attempts=1
      and j.user_id=p_owner and p_owner<>p_viewer and p.push_enabled is distinct from false
      and j.payload->'recipient_user_ids'=jsonb_build_array(p_viewer)
      and sha256(convert_to(j.payload::text,'UTF8'))=l.payload_tag
      and r.atomic_started and r.state='queued' and r.source_tag=recovery_model.effect_tag(e)
      and r.enqueue_time+interval '5 minutes'>clock_timestamp()
      and not exists (select from public.emotions other where other.user_id=e.user_id
          and other.created_at=e.created_at and other.id<>e.id)
      and exists (select from public.myprofile_links where viewer_user_id=p_viewer and owner_user_id=p_owner)
      and public.emotion_notification_recipients_allowed(p_owner,array[p_viewer])=jsonb_build_array(p_viewer)
      and not exists (select from public.emotion_notification_settings
          where viewer_user_id=p_viewer and owner_user_id in (p_owner,p_viewer) and is_enabled is false)
  )
$$;
revoke all on function public.emlis_notification_current(text,text,timestamptz,uuid,uuid)
    from public,anon,authenticated;
grant execute on function public.emlis_notification_current(text,text,timestamptz,uuid,uuid) to service_role;
commit;
