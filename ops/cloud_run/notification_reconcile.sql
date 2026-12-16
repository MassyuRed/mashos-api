-- Disposable offline rehearsal only, after notification_jobs.sql.
-- None of these operator functions is a worker RPC. No delivery request or
-- provider state is ever reset, removed or labelled as delivered here.
begin;
do $$ begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Disposable fixture required';
  end if;
end $$;

-- A missing mute must not turn into an implicit opt-in. Check both directions,
-- including duplicates and global choices (viewer = owner).
create function recovery_model.notification_settings_match()
returns boolean language sql stable security invoker set search_path='' as $$
  with base as (select viewer_user_id,owner_user_id,is_enabled from public.friend_notification_settings),
       bridge as (select viewer_user_id,owner_user_id,is_enabled from public.emotion_notification_settings)
  select not row_security_active('public.friend_notification_settings'::regclass)
    and not row_security_active('public.profiles'::regclass)
    and not exists(select from base where viewer_user_id is null or owner_user_id is null or is_enabled is null)
    and not exists((table base except all table bridge) union all (table bridge except all table base))
$$;

-- A private, per-pair comparison for a same-DB switchover. Do not copy
-- endpoints, keys, user IDs, or subscription contents to a second system.
create function recovery_model.notification_setting_version(sender uuid,viewer uuid)
returns text language sql stable security invoker set search_path='' set timezone='UTC' as $$
  select encode(sha256(convert_to(jsonb_build_array(
      sender,viewer,p.push_enabled,
      exists(select from public.myprofile_links where viewer_user_id=viewer and owner_user_id=sender),
      (select can_receive_emotion_notifications from public.follow_author_visibility_overrides
         where author_user_id=sender and follower_user_id=viewer),
      public.moderation_blocked_user_ids_v1(sender,viewer),
      (select jsonb_agg(jsonb_build_array(owner_user_id,is_enabled) order by owner_user_id)
          from public.friend_notification_settings where viewer_user_id=viewer
           and owner_user_id in (viewer,sender)),
      (select jsonb_agg(jsonb_build_array(id,registered_at,expires_at,vapid_key_id,
                                         expires_at is null or expires_at>statement_timestamp()) order by id)
          from public.web_push_subscriptions where owner_id=viewer),
      (select jsonb_build_array(notification_enabled,delivery_time_local,timezone_name)
          from public.report_distribution_user_settings where user_id=viewer)
    )::text,'UTF8')),'hex')
    from public.profiles p where id=viewer and sender<>viewer
      and exists(select from public.profiles where id=sender)
      and to_regclass('pg_temp.offline_recovery_fixture') is not null
      and recovery_model.notification_settings_match()
      and not exists(select from unnest(array['public.myprofile_links','public.user_blocks',
           'public.web_push_subscriptions','public.report_distribution_user_settings',
           'public.follow_author_visibility_overrides']) a where row_security_active(a::regclass))
$$;

-- One recipient on native, one subscription on Web. A terminal job is not a
-- receipt. Never emit the supplied keys, IDs, token, excerpt, or error text.
create function recovery_model.notification_evidence(p_key text,p_subscription uuid default null)
returns text language plpgsql security invoker set search_path='' as $$
declare
  j public.astor_jobs;
  l recovery_model.notification_links;
  w public.web_push_events;
  s public.web_push_subscriptions;
  d public.web_push_deliveries;
  item recovery_model.effects;
  e public.emotions;
  viewer uuid;
  native boolean := starts_with(p_key,'fcm_push:emotion_log_once:');
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null
      or not recovery_model.notification_settings_match() then return 'hold_settings'; end if;
  select * into j from public.astor_jobs where job_key=p_key;
  if not found then return 'hold_missing'; end if;
  if native then
    select * into l from recovery_model.notification_links where job_key=p_key;
    if not found or p_subscription is not null or j.job_type<>'send_fcm_push_v1'
       or l.payload_tag<>sha256(convert_to(j.payload::text,'UTF8'))
       or j.max_attempts<>1 or j.attempts not in (0,1) then return 'hold_inconsistent'; end if;
    select * into e from public.emotions where id=l.input_id and user_id=j.user_id;
    if not found then return 'hold_missing'; end if;
    select id into viewer from public.profiles where j.payload->'recipient_user_ids'=jsonb_build_array(id);
    if not found or p_key<>'fcm_push:emotion_log_once:'||encode(sha256(convert_to(
        e.user_id::text||':'||e.id::text||':'||viewer::text,'UTF8')),'hex') then
      return 'hold_inconsistent'; end if;
  else
    select * into w from public.web_push_events where 'web_push:'||id::text=p_key;
    if not found or j.job_type<>'send_web_push_v1' or w.owner_id<>j.user_id
       or j.payload<>jsonb_build_object('event_id',w.id) then return 'hold_inconsistent'; end if;
    select * into s from public.web_push_subscriptions where id=p_subscription and owner_id=w.owner_id
      and registered_at<=w.created_at and (expires_at is null or expires_at>w.created_at);
    if not found then return 'hold_missing'; end if;
    select * into d from public.web_push_deliveries where event_id=w.id and subscription_id=s.id;
    if not found then return 'hold_pending'; end if;
    if w.kind<>'emotion_log' then return 'hold_other_source'; end if;
    select * into e from public.emotions where id=w.source_id and user_id=w.actor_id and is_secret is false;
    if not found then return 'hold_source'; end if;
    viewer := w.owner_id;
  end if;
  select * into item from recovery_model.effects where input_id=e.id and kind='notify';
  if not found or not item.atomic_started or item.state<>'queued'
      or item.source_tag<>recovery_model.effect_tag(e)
      or item.requested_at is distinct from e.created_at at time zone 'UTC'
      or exists(select from public.emotions where user_id=e.user_id and created_at=e.created_at and id<>e.id)
      or (select count(*) from public.friend_emotion_feed where owner_user_id=e.user_id
          and viewer_user_id=viewer and created_at=item.requested_at)<>1 then return 'hold_source'; end if;
  if not viewer=any(recovery_model.notification_viewers(e.user_id))
      or not exists(select from public.profiles where id=viewer and push_enabled is distinct from false)
      then return 'hold_access'; end if;
  if native then
    if j.status='queued' and j.attempts=0 then return 'hold_pending'; end if;
    if j.attempts<>1 then return 'hold_inconsistent'; end if;
    if j.status='failed' and j.last_error='emotion_delivery_partial' then return 'hold_partial'; end if;
    if j.status='done' and j.last_error is null then return 'settled_or_skipped'; end if;
    return 'hold_unknown';
  end if;
  if d.state='accepted' and j.status='done' then return 'provider_accepted'; end if;
  if d.state='retry' and d.attempts=5 then return 'hold_exhausted'; end if;
  return case d.state when 'accepted' then 'hold_parent' when 'retry' then 'hold_retry'
    when 'failed' then 'hold_failed' when 'claimed' then 'hold_claimed' else 'hold_unknown' end;
end $$;

-- Optional evidence from the FIRST active attempt. A later operator cannot
-- manufacture it after expiry. No recipient list, job payload or memo is kept.
create table recovery_model.notification_checkpoint(
  input_id uuid primary key references public.emotions(id) on delete cascade,
  audience bytea not null
);
alter table recovery_model.notification_checkpoint enable row level security;
revoke all on recovery_model.notification_checkpoint from public,anon,authenticated,service_role;

create function recovery_model.notification_capture(p_input uuid,p_token uuid,p_recipients jsonb)
returns boolean language plpgsql security invoker set search_path='' as $$
declare
  e public.emotions;
  viewers uuid[];
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null
     or jsonb_typeof(p_recipients) is distinct from 'array'
     or not recovery_model.notification_settings_match() then return false; end if;
  select * into e from public.emotions where id=p_input for share;
  if not found then return false; end if;
  perform 1 from recovery_model.effects where input_id=e.id and kind='notify' and state='started'
     and atomic_started and attempts=1 and token=p_token and expires_at>clock_timestamp()
     and source_tag=recovery_model.effect_tag(e) for update;
  if not found then return false; end if;
  viewers := recovery_model.notification_viewers(e.user_id);
  if cardinality(viewers)=0 or cardinality(viewers)<>jsonb_array_length(p_recipients)
     or exists(select from unnest(viewers) v where not exists(
         select from public.profiles where id=v and push_enabled is true)
       or not exists(select from jsonb_array_elements(p_recipients) x
          where x=jsonb_build_object('viewer_user_id',v,'push_enabled',true))) then return false; end if;
  insert into recovery_model.notification_checkpoint(input_id,audience)
    values(p_input,sha256(convert_to(jsonb_build_array(p_input,p_recipients)::text,'UTF8')))
    on conflict do nothing;
  return found;
end $$;

-- Only a transactional reservation exhausted BEFORE any fanout is repairable.
-- Bind a review to the exact input, settings, recipient set and attempt.
create function recovery_model.notification_review(p_input uuid,p_recipients jsonb)
returns text language plpgsql security invoker set search_path='' set timezone='UTC' as $$
declare
  e public.emotions;
  r recovery_model.effects;
  viewers uuid[];
  settings text[];
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null
     or jsonb_typeof(p_recipients) is distinct from 'array'
     or not recovery_model.notification_settings_match() then return null; end if;
  select * into e from public.emotions where id=p_input;
  if not found then return null; end if;
  select * into r from recovery_model.effects where input_id=p_input and kind='notify'
    and state='inspect' and atomic_started and attempts=3 and token is null and expires_at is null
    and enqueue_time + interval '5 minutes'>clock_timestamp();
  if not found or r.source_tag<>recovery_model.effect_tag(e)
     or r.requested_at is distinct from e.created_at at time zone 'UTC'
     or exists(select from public.emotions where user_id=e.user_id and created_at=e.created_at and id<>e.id)
     or exists(select from public.friend_emotion_feed where owner_user_id=e.user_id and created_at=r.requested_at)
     or exists(select from public.web_push_events where source_id=e.id and kind='emotion_log')
     or exists(select from recovery_model.notification_links where input_id=e.id)
     or not exists(select from recovery_model.notification_checkpoint where input_id=e.id
        and audience=sha256(convert_to(jsonb_build_array(p_input,p_recipients)::text,'UTF8')))
     then return null; end if;
  viewers := recovery_model.notification_viewers(e.user_id);
  if cardinality(viewers)=0 or cardinality(viewers)<>jsonb_array_length(p_recipients)
     or exists(select from unnest(viewers) v where not exists(
        select from public.profiles where id=v and push_enabled is true)
        or not exists(select from jsonb_array_elements(p_recipients) x
           where x=jsonb_build_object('viewer_user_id',v,'push_enabled',true))
        or exists(select from public.astor_jobs where job_key='fcm_push:emotion_log_once:'||
            encode(sha256(convert_to(e.user_id::text||':'||e.id::text||':'||v::text,'UTF8')),'hex')))
     then return null; end if;
  settings := array(select recovery_model.notification_setting_version(e.user_id,v)
                    from unnest(viewers) v order by v);
  if array_position(settings,null) is not null then return null; end if;
  return encode(sha256(convert_to(jsonb_build_array(r,p_recipients,settings)::text,'UTF8')),'hex');
end $$;

-- An operator must recheck the same approved recipient list and configuration.
-- Reuse the full original reservation in ONE transaction. A failed attempt
-- leaves inspect intact. No retry budget is reset or external sender called.
create function recovery_model.notification_restore(p_input uuid,p_recipients jsonb,p_review text)
returns boolean language plpgsql security invoker set search_path='' as $$
declare
  lease uuid := gen_random_uuid();
begin
  if p_review is null or to_regclass('pg_temp.offline_recovery_fixture') is null then return false; end if;
  perform 1 from public.emotions where id=p_input for share;
  if not found then return false; end if;
  perform 1 from recovery_model.effects where input_id=p_input and kind='notify' for update;
  if not found or recovery_model.notification_review(p_input,p_recipients) is distinct from p_review
    then return false; end if;
  update recovery_model.effects set state='started',token=lease,
    expires_at=least(clock_timestamp()+interval '60 seconds',enqueue_time+interval '5 minutes')
    where input_id=p_input and kind='notify' and state='inspect';
  if not found or public.emlis_queue_notification(p_input,lease,p_recipients) is not true
      or not recovery_model.notification_settings_match() then
    raise exception 'Restore refused' using errcode='P9941';
  end if;
  return true;
exception when sqlstate 'P9941' then return false;
end $$;
revoke all on function recovery_model.notification_settings_match(),
    recovery_model.notification_setting_version(uuid,uuid),recovery_model.notification_capture(uuid,uuid,jsonb),
    recovery_model.notification_evidence(text,uuid),
    recovery_model.notification_review(uuid,jsonb),recovery_model.notification_restore(uuid,jsonb,text)
    from public,anon,authenticated,service_role;
commit;
