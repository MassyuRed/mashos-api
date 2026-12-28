-- EIUS is separate from both authored entries and the Piece correction stream.
begin;
create table public.emlis_interpretation_updates (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  thread_id uuid not null, target_event_id uuid not null,
  foreign key (thread_id,target_event_id) references public.emlis_thread_events(thread_id,id) on delete cascade,
  source_revision bigint not null,
  request_key text not null check (length(request_key) between 1 and 128),
  unique (thread_id,request_key),
  created_at timestamptz not null default clock_timestamp(),
  revision integer not null default 1,
  target_text text check (length(target_text) between 1 and 2000),
  explanation text check (length(explanation) between 1 and 2000),
  reuse boolean not null default true,
  state text not null check (state in ('pending','ready','needs_detail','unavailable','edited','deleted')),
  reply_text text check (length(reply_text) between 1 and 16000),
  check ((state='ready') = (reply_text is not null)),
  check (case when state='deleted' then target_text is null and explanation is null and not reuse
              else target_text is not null and explanation is not null end)
);
create index eius_by_owner on public.emlis_interpretation_updates(user_id,created_at desc,id desc);
create unique index eius_active_target on public.emlis_interpretation_updates(thread_id,target_event_id)
  where state not in ('deleted','unavailable','needs_detail');
alter table public.emlis_interpretation_updates enable row level security;
revoke all on public.emlis_interpretation_updates from public,anon,authenticated,service_role;

-- A comment can quote an observation that itself used an earlier comment.
-- Walk only saved dependencies, not other threads by the same person.
create function public.emlis_eius_current(p_owner uuid, p_id uuid, p_tier text)
returns boolean language sql stable security invoker set search_path='' as $$
  with recursive chain(id,version) as (
    select p_id, null::integer
    union
    select (g->>0)::uuid,(g->>1)::integer
    from chain c
    join public.emlis_interpretation_updates u on u.id=c.id and u.user_id=p_owner
    join public.emlis_thread_events v on v.thread_id=u.thread_id and v.id=u.target_event_id
    cross join lateral jsonb_array_elements(coalesce(v.payload->'eius_guards','[]')) g
  )
  select not exists (
    select from chain c
    left join public.emlis_interpretation_updates u on u.id=c.id and u.user_id=p_owner
    left join public.emlis_input_threads t on t.id=u.thread_id and t.user_id=p_owner
    left join public.emotions e on e.id=t.original_emotion_id and e.user_id=p_owner
    left join public.emlis_thread_events v on v.thread_id=t.id and v.id=u.target_event_id
    where u.id is null or t.id is null or e.id is null or v.id is null
      or e.is_secret is not false or u.state='deleted'
      or t.revision<>u.source_revision or t.last_observation_event_id is distinct from u.target_event_id
      or t.source_snapshot is distinct from public.emlis_parent_source(e)
      or not public.emlis_parent_visible(e.created_at,p_tier,statement_timestamp())
      or (c.version is not null and (not u.reuse or u.revision<>c.version))
      or (p_tier='plus' and (t.data->>'evaluated_tier'='premium' or v.payload ? 'watashi_map_reception'))
      or exists (
        select from jsonb_array_elements(coalesce(v.payload->'context_guards','[]')) h
        left join public.emotions b on b.id=(h->>0)::uuid and b.user_id=p_owner
        left join public.emlis_input_threads bt on bt.original_emotion_id=b.id and bt.user_id=p_owner
        where b.id is null or b.is_secret is not false
          or not public.emlis_parent_visible(b.created_at,p_tier,statement_timestamp())
          or md5(public.emlis_parent_source(b)::text) is distinct from (h->>1)
          or coalesce(bt.revision,0) is distinct from (h->>2)::bigint
      )
      or exists (
        select from (
          select v.payload#>>'{kokoro_comparison,source_id}' as ref
          union all select v.payload#>>'{kokoro_comparison,previous_day_id}'
          union all select jsonb_array_elements_text(coalesce(
            v.payload#>'{watashi_map_reception,binding,witness_ids}','[]'))
        ) dependencies
        where ref is not null and not exists (
          select from public.emotions witness where witness.id=ref::uuid
            and witness.user_id=p_owner and witness.is_secret is false
            and public.emlis_parent_visible(witness.created_at,p_tier,statement_timestamp())
        )
      )
  );
$$;
revoke all on function public.emlis_eius_current(uuid,uuid,text) from public,anon,authenticated,service_role;

-- The service supplies the verified owner. No mobile or browser RPC access.
create function public.emlis_interpretation_update(
  p_user_id uuid,p_action text,p_body jsonb,p_version text,p_revision integer
) returns jsonb language plpgsql security definer set search_path='' as $$
declare
  tier text;
  entry public.emlis_interpretation_updates%rowtype;
  source_thread public.emlis_input_threads%rowtype;
  tid uuid := (p_body->>'thread_id')::uuid;
  cursor_id uuid := (p_body->>'cursor')::uuid;
  cursor_at timestamptz;
  result jsonb;
  acquired boolean := false;
  conflict constant jsonb := '{"error":"changed"}';
begin
  if p_user_id is null or p_version is null or p_revision is null then
    raise insufficient_privilege;
  end if;
  perform emlis_health_consent.lock_grant(p_user_id,p_version,p_revision);
  perform 1 from public.profiles p where p.id=p_user_id for share;
  tier := public.subscription_effective_tier(p_user_id);
  if tier is null or tier not in ('plus','premium') then return '{"error":"paid"}'; end if;

  if p_action='context' then
    -- Never scan a person's entire archive. These IDs have already been
    -- admitted as relevant history for this specific observation.
    if jsonb_typeof(p_body->'inputs') is distinct from 'array'
       or jsonb_array_length(p_body->'inputs') > (case when tier='plus' then 3 else 6 end) then
      return conflict;
    end if;
    select coalesce(jsonb_agg(jsonb_build_object(
      'id',u.id,'input_id',e.id,'revision',u.revision,'created_at',u.created_at,
      'disputed',u.state='needs_detail',
      'explanation',case when u.state='needs_detail' then null else u.explanation end) order by u.created_at desc,u.id desc),'[]')
    into result from jsonb_array_elements_text(p_body->'inputs') h(id)
    join public.emotions e on e.id=h.id::uuid and e.user_id=p_user_id and e.is_secret is false
    join public.emlis_input_threads t on t.original_emotion_id=e.id and t.user_id=p_user_id
    join public.emlis_interpretation_updates u on u.thread_id=t.id and u.user_id=p_user_id
    where u.reuse and (u.state in ('ready','edited') or (u.state='needs_detail' and u.id=(
      select d.id from public.emlis_interpretation_updates d
      where d.thread_id=u.thread_id and d.target_event_id=u.target_event_id and d.user_id=p_user_id
        and d.state in ('needs_detail','ready','edited') order by d.created_at desc,d.id desc limit 1)))
      and public.emlis_eius_current(p_user_id,u.id,tier)
      and t.revision=u.source_revision
      and t.last_observation_event_id=u.target_event_id and t.source_snapshot=public.emlis_parent_source(e)
      and public.emlis_parent_visible(e.created_at,tier,statement_timestamp());
    return jsonb_build_object('items',result);
  end if;

  if p_action='list' then
    if cursor_id is not null then
      select created_at into cursor_at from public.emlis_interpretation_updates
      where user_id=p_user_id and id=cursor_id;
      if not found then return conflict; end if;
    end if;
    select coalesce(jsonb_agg(x.item order by x.created_at desc,x.id desc),'[]')
    into result from (
      select u.id,u.created_at,to_jsonb(u)-'request_key'-'source_revision'-'user_id' as item
      from public.emlis_interpretation_updates u
      join public.emlis_input_threads t on t.id=u.thread_id and t.user_id=p_user_id
      join public.emotions e on e.id=t.original_emotion_id and e.user_id=p_user_id
      where u.user_id=p_user_id and u.state<>'deleted' and (tid is null or tid=u.thread_id)
        and public.emlis_eius_current(p_user_id,u.id,tier)
        and e.is_secret is false and public.emlis_parent_visible(e.created_at,tier,statement_timestamp())
        and t.source_snapshot=public.emlis_parent_source(e)
        and (cursor_id is null or (u.created_at,u.id)<(cursor_at,cursor_id))
      order by u.created_at desc,u.id desc limit 21
    ) x;
    return jsonb_build_object('items',result);
  end if;

  if p_action in ('submit','finish') then
    select t.* into source_thread from public.emlis_input_threads t
    join public.emotions e on e.id=t.original_emotion_id and e.user_id=p_user_id
    where t.user_id=p_user_id and t.id=tid and t.state='COMPLETED'
      and t.revision=(p_body->>'expected_revision')::bigint
      and t.last_observation_event_id=(p_body->>'target_event_id')::uuid
      and t.source_snapshot=public.emlis_parent_source(e) and e.is_secret is false
      and public.emlis_parent_visible(e.created_at,tier,statement_timestamp()) for share of t,e;
    if not found then return conflict; end if;
    if p_action='submit' then
      select * into entry from public.emlis_interpretation_updates
      where user_id=p_user_id and thread_id=tid and request_key=p_body->>'key';
      if found then
        if entry.state='deleted' or entry.explanation is distinct from p_body->>'explanation'
          or entry.target_text is distinct from p_body->>'target_text' then return conflict; end if;
      else
        -- A lost writer may be retried after its deadline, never in parallel.
        update public.emlis_interpretation_updates set state='unavailable',revision=revision+1
        where user_id=p_user_id and thread_id=tid and state='pending'
          and created_at<clock_timestamp()-interval '4 minutes';
        insert into public.emlis_interpretation_updates
          (user_id,thread_id,target_event_id,source_revision,request_key,target_text,explanation,state)
        values (p_user_id,tid,source_thread.last_observation_event_id,source_thread.revision,
          p_body->>'key',p_body->>'target_text',p_body->>'explanation',
          case when p_body->>'needs_detail'='true' then 'needs_detail' else 'pending' end)
        on conflict do nothing returning * into entry;
        if not found then return conflict; end if;
        acquired := entry.state='pending';
      end if;
    else
      update public.emlis_interpretation_updates set
        state=case when p_body->>'reply_text' is null then 'unavailable' else 'ready' end,
        reply_text=p_body->>'reply_text',revision=revision+1
      where id=(p_body->>'id')::uuid and user_id=p_user_id and thread_id=tid
        and state='pending' and revision=1 and source_revision=source_thread.revision
        and target_event_id=source_thread.last_observation_event_id returning * into entry;
      if not found then return conflict; end if;
    end if;
    if not public.emlis_eius_current(p_user_id,entry.id,tier) then
      raise sqlstate '40001' using message='eius_dependency_changed';
    end if;
    return jsonb_build_object('item',to_jsonb(entry)-'request_key'-'source_revision'-'user_id',
                              'acquired',acquired);
  end if;

  if p_action not in ('edit','delete','pause','resume') then return conflict; end if;
  select * into entry from public.emlis_interpretation_updates
  where id=(p_body->>'id')::uuid and user_id=p_user_id
    and revision=(p_body->>'expected_revision')::integer and state<>'deleted' for update;
  if not found or (entry.state='pending' and p_action<>'delete') then return conflict; end if;
  if p_action<>'delete' and not public.emlis_eius_current(p_user_id,entry.id,tier) then return conflict; end if;
  if p_action='edit' and entry.state not in ('ready','edited') then return conflict; end if;
  update public.emlis_interpretation_updates set revision=revision+1,
    state=case p_action when 'delete' then 'deleted' when 'edit' then 'edited' else state end,
    target_text=case when p_action='delete' then null else target_text end,
    explanation=case p_action when 'delete' then null when 'edit' then p_body->>'explanation' else explanation end,
    reply_text=case when p_action in ('edit','delete') then null else reply_text end,
    reuse=case when p_action in ('delete','pause') then false when p_action='resume' then true else reuse end
  where id=entry.id and user_id=p_user_id;
  return '{"ok":true}';
end $$;
revoke all on function public.emlis_interpretation_update(uuid,text,jsonb,text,integer)
from public,anon,authenticated;
grant execute on function public.emlis_interpretation_update(uuid,text,jsonb,text,integer) to service_role;
notify pgrst, 'reload schema';
commit;
