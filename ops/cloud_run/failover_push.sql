-- Isolated, single-version worker rehearsal only. An unmarked older claim
-- has no evidence that the previous sender stopped before network I/O.
begin;
do $$ begin
  if current_database() <> 'emlis_disposable_notice' or
      to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires disposable notice trial';
  end if;
end $$;

alter table public.astor_jobs add column notice_phase text
  check (notice_phase in ('prepared','started','web'));

create function recovery_model.notice_phase() returns trigger
language plpgsql security invoker set search_path='' as $$
begin
  if old.status='queued' and old.attempts=0 and new.status='running' and new.attempts=1
      and old.notice_phase is null and new.worker_id is not null then
    if new.job_type='send_fcm_push_v1' and new.max_attempts=1
       and starts_with(new.job_key,'fcm_push:emotion_log_once:') then
      new.notice_phase := 'prepared';
    elsif new.job_type='send_web_push_v1' and exists(
        select from public.web_push_events e where new.job_key='web_push:'||e.id::text
          and e.owner_id=new.user_id and e.kind='emotion_log'
          and new.payload=jsonb_build_object('event_id',e.id)) then
      new.notice_phase := 'web';
    end if;
  end if;
  -- A parent finishing its list is not proof of acceptance at each endpoint.
  if old.notice_phase='web' and new.status='done' then
    if exists(select from public.web_push_deliveries d
        where old.job_key='web_push:'||d.event_id::text and d.state in ('claimed','unknown')) then
      new.status := 'failed';
      new.last_error := 'emotion_delivery_unconfirmed';
    elsif not exists(select from public.web_push_deliveries d
        where old.job_key='web_push:'||d.event_id::text and d.state='accepted') then
      new.status := 'failed';
      new.last_error := 'emotion_delivery_not_accepted';
    end if;
  end if;
  return new;
end $$;
revoke all on function recovery_model.notice_phase() from public,anon,authenticated;
create trigger emlis_notice_claim before update of status on public.astor_jobs
  for each row when (new.job_type in ('send_web_push_v1','send_fcm_push_v1'))
  execute function recovery_model.notice_phase();

-- Existing feed, never a second inbox. Recheck that this exact source still
-- belongs to the original opted-in fanout. An opted-in private diary may share
-- emotion and strength on the feed and native app only. Never its memo.
create function recovery_model.notice_visible(p_owner uuid,p_viewer uuid,p_time timestamptz,p_items jsonb)
returns boolean language sql stable security invoker set search_path='' as $$
  select exists(select from public.emotions i join recovery_model.effects r
       on r.input_id=i.id and r.kind='notify' and r.atomic_started and r.state='queued'
       and r.source_tag=recovery_model.effect_tag(i) and r.requested_at=p_time
    where i.user_id=p_owner and (i.created_at at time zone 'UTC')=p_time
      and not exists(select from public.emotions x
          where x.user_id=i.user_id and x.created_at=i.created_at and x.id<>i.id)
      and p_items=(select jsonb_agg(jsonb_build_object('type',v->>'type','strength',v->>'strength')
                        order by ord) from jsonb_array_elements(i.emotion_details) with ordinality x(v,ord))
      and p_viewer=any(recovery_model.notification_viewers(p_owner)))
$$;
revoke all on function recovery_model.notice_visible(uuid,uuid,timestamptz,jsonb) from public,anon,authenticated;
grant execute on function recovery_model.notice_visible(uuid,uuid,timestamptz,jsonb) to service_role;

-- Lock the same row as takeover. Re-read the worker, revision, payload, source,
-- recipient permissions and unique token ownership at dispatch time.
create function public.emlis_begin_native(p_job_key text,p_worker_id text,p_updated_at timestamptz,
    p_owner uuid,p_viewer uuid,p_token_hash text)
returns boolean language plpgsql security invoker set search_path='' as $$
begin
  perform 1 from public.astor_jobs where job_key=p_job_key and notice_phase='prepared'
     and worker_id=p_worker_id and updated_at=p_updated_at and status='running' for update;
  if not found then return false; end if;
  perform moderation_internal.lock_pair(p_owner,p_viewer);
  if public.emlis_notification_current(p_job_key,p_worker_id,p_updated_at,p_owner,p_viewer) is not true
     or not exists(select from jsonb_array_elements(public.emotion_notification_unique_tokens(array[p_viewer])) t
        where t->>'user_id'=p_viewer::text
          and encode(sha256(convert_to(t->>'token','UTF8')),'hex')=p_token_hash) then
    return false;
  end if;
  update public.astor_jobs set notice_phase='started'
    where job_key=p_job_key and notice_phase='prepared';
  return found;
end $$;

-- Preparing the encrypted request is side-effect free. No claim is spent until
-- the last check, just before handing the request to the HTTP transport.
create function public.emlis_prepare_web(p_event uuid,p_owner uuid,p_subscription uuid,p_key_id text,
    p_worker_id text,p_updated_at timestamptz)
returns jsonb language sql volatile security invoker set search_path='' as $$
  select jsonb_build_object('endpoint',s.endpoint,'p256dh',s.p256dh,'auth',s.auth_secret)
    from public.astor_jobs j join public.web_push_events e on j.job_key='web_push:'||e.id::text
    join public.web_push_subscriptions s on s.owner_id=e.owner_id
    join public.emotions i on i.id=e.source_id and i.user_id=e.actor_id and i.is_secret is false
    join public.friend_emotion_feed f on f.owner_user_id=e.actor_id and f.viewer_user_id=e.owner_id
      and f.created_at=(i.created_at at time zone 'UTC')
    where j.status='running' and j.worker_id=p_worker_id and j.updated_at=p_updated_at
      and j.user_id=p_owner and j.notice_phase='web' and j.job_type='send_web_push_v1'
      and j.payload=jsonb_build_object('event_id',e.id)
      and e.id=p_event and e.owner_id=p_owner and e.kind='emotion_log' and s.id=p_subscription
      and recovery_model.notice_visible(e.actor_id,e.owner_id,f.created_at,f.items)
      and public.web_push_event_metadata(p_event,p_owner) is not null
      and public.web_push_pending_subscriptions(p_event,p_owner,p_key_id) ? p_subscription::text
$$;

create function public.emlis_begin_web(p_event uuid,p_owner uuid,p_subscription uuid,p_key_id text,
    p_worker_id text,p_updated_at timestamptz,p_target_hash text)
returns uuid language plpgsql security invoker set search_path='' as $$
declare
  registration jsonb;
  actor uuid;
begin
  perform 1 from public.astor_jobs where job_key='web_push:'||p_event::text and notice_phase='web'
     and worker_id=p_worker_id and updated_at=p_updated_at and status='running' for update;
  if not found then return null; end if;
  select actor_id into actor from public.web_push_events where id=p_event and owner_id=p_owner;
  if not found then return null; end if;
  perform moderation_internal.lock_pair(actor,p_owner);
  perform 1 from public.web_push_subscriptions where id=p_subscription and owner_id=p_owner for update;
  if not found then return null; end if;
  registration := public.emlis_prepare_web(p_event,p_owner,p_subscription,p_key_id,p_worker_id,p_updated_at);
  if registration is null or p_target_hash is distinct from encode(sha256(convert_to(
        (registration->>'endpoint')||chr(31)||(registration->>'p256dh')||chr(31)||
        (registration->>'auth'),'UTF8')),'hex') then return null; end if;
  return (public.web_push_claim_delivery(p_event,p_owner,p_subscription,p_key_id)->>'claim_id')::uuid;
end $$;

-- Called once by the elected successor. No retry counters are reset, no
-- pre-upgrade active claims are adopted. A started Web subscription is sealed
-- even if another subscription on the very same event is still unsent.
create function recovery_model.take_notices(p_old text,p_new text)
returns integer language plpgsql security invoker set search_path='' as $$
declare
  j public.astor_jobs;
  handled integer := 0;
begin
  if nullif(p_old,'') is null or nullif(p_new,'') is null or p_old=p_new then return 0; end if;
  for j in select * from public.astor_jobs where worker_id=p_old and status='running'
      and notice_phase is not null order by job_key for update loop
    if j.notice_phase='started' then
      update public.astor_jobs set status='failed', last_error='emotion_delivery_unconfirmed',
         finished_at=clock_timestamp(), updated_at=clock_timestamp() where job_key=j.job_key;
    else
      if j.notice_phase='web' then
        update public.web_push_deliveries set state='unknown',updated_at=clock_timestamp()
          where 'web_push:'||event_id::text=j.job_key and state='claimed';
      end if;
      update public.astor_jobs set worker_id=p_new, started_at=clock_timestamp(),updated_at=clock_timestamp()
        where job_key=j.job_key;
    end if;
    handled := handled+1;
  end loop;
  return handled;
end $$;
revoke all on function public.emlis_begin_native(text,text,timestamptz,uuid,uuid,text),
    public.emlis_prepare_web(uuid,uuid,uuid,text,text,timestamptz),
    public.emlis_begin_web(uuid,uuid,uuid,text,text,timestamptz,text)
    from public,anon,authenticated;
grant execute on function public.emlis_begin_native(text,text,timestamptz,uuid,uuid,text),
    public.emlis_prepare_web(uuid,uuid,uuid,text,text,timestamptz),
    public.emlis_begin_web(uuid,uuid,uuid,text,text,timestamptz,text) to service_role;
revoke all on function recovery_model.take_notices(text,text) from public,anon,authenticated,service_role;
commit;
