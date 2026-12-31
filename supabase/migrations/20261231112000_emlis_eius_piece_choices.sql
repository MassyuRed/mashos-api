-- NULL identifies older notes. Only an explicit true can supply an author's
-- explanation to a new Piece. Reply lifecycle never controls future reuse.
begin;
alter table public.emlis_interpretation_updates
  add column include_in_piece boolean,
  add column reply_stage text check (reply_stage in ('saved','pending','unavailable')),
  add column reply_started_at timestamptz,
  add column reply_key text;

CREATE OR REPLACE FUNCTION public.emlis_interpretation_update(p_user_id uuid, p_action text, p_body jsonb, p_version text, p_revision integer)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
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
      select u.id,u.created_at,(to_jsonb(u)-'request_key'-'source_revision'-'user_id'-'reply_stage'-'reply_key'
        ||jsonb_build_object('state',coalesce(u.reply_stage,u.state),
          -- The most recent note governs the draft even after deletion.
          -- Older comments remain readable, without reviving an opt-in.
          'include_in_piece',case when u.include_in_piece and exists (
            select from public.emlis_interpretation_updates n
            where n.user_id=p_user_id and n.thread_id=u.thread_id
              and n.target_event_id=u.target_event_id and n.source_revision=u.source_revision
              and (n.created_at,n.id)>(u.created_at,u.id)
          ) then false else u.include_in_piece end)) as item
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

  if p_action in ('submit','finish','reread','finish_reread') then
    select t.* into source_thread from public.emlis_input_threads t
    join public.emotions e on e.id=t.original_emotion_id and e.user_id=p_user_id
    where t.user_id=p_user_id and t.id=tid and t.state='COMPLETED'
      and t.revision=(p_body->>'expected_revision')::bigint
      and t.last_observation_event_id=(p_body->>'target_event_id')::uuid
      and t.source_snapshot=public.emlis_parent_source(e) and e.is_secret is false
      and public.emlis_parent_visible(e.created_at,tier,statement_timestamp()) for share of t,e;
    if not found then return conflict; end if;
    if p_action='submit' then
      if p_body ? 'include_in_piece' and jsonb_typeof(p_body->'include_in_piece')<>'boolean' then
        return conflict;
      end if;
      select * into entry from public.emlis_interpretation_updates
      where user_id=p_user_id and thread_id=tid and request_key=p_body->>'key';
      if found then
        if entry.state='deleted'
          or entry.include_in_piece is distinct from (p_body->>'include_in_piece')::boolean
          or entry.source_revision<>source_thread.revision
          or entry.target_event_id<>source_thread.last_observation_event_id
          or entry.explanation is distinct from p_body->>'explanation'
          or entry.target_text is distinct from p_body->>'target_text' then return conflict; end if;
      else
        -- A lost writer may be retried after its deadline, never in parallel.
        update public.emlis_interpretation_updates set state='unavailable',revision=revision+1
        where user_id=p_user_id and thread_id=tid and state='pending'
          and created_at<clock_timestamp()-interval '4 minutes';
        insert into public.emlis_interpretation_updates
          (user_id,thread_id,target_event_id,source_revision,request_key,target_text,explanation,state,
           include_in_piece,reply_stage)
        values (p_user_id,tid,source_thread.last_observation_event_id,source_thread.revision,
          p_body->>'key',p_body->>'target_text',p_body->>'explanation',
          case when p_body->>'needs_detail'='true' then 'needs_detail'
               when p_body ? 'include_in_piece' then 'edited' else 'pending' end,
          (p_body->>'include_in_piece')::boolean,
          case when p_body ? 'include_in_piece' and p_body->>'needs_detail' is distinct from 'true'
               then 'saved' end)
        on conflict do nothing returning * into entry;
        if not found then return conflict; end if;
        acquired := entry.state='pending';
      end if;
    elsif p_action='reread' then
      -- An authored note can already inform later observations. Only explicit
      -- requests acquire the writer. A completed reply is always replayed.
      select * into entry from public.emlis_interpretation_updates
      where user_id=p_user_id and thread_id=tid and id=(p_body->>'id')::uuid
        and source_revision=source_thread.revision and target_event_id=source_thread.last_observation_event_id
        and state in ('edited','ready') and include_in_piece is not null for update;
      if not found or entry.explanation is distinct from p_body->>'explanation'
        or entry.target_text is distinct from p_body->>'target_text'
        or nullif(p_body->>'key','') is null
        or (entry.state<>'ready' and entry.reply_stage is null) then return conflict; end if;
      if (entry.reply_stage in ('saved','unavailable') or
          (entry.reply_stage='pending' and entry.reply_started_at<clock_timestamp()-interval '4 minutes'))
        and entry.reply_key is distinct from p_body->>'key' then
        update public.emlis_interpretation_updates set reply_stage='pending',
          reply_key=p_body->>'key',reply_started_at=clock_timestamp()
        where id=entry.id returning * into entry;
        acquired := true;
      end if;
    elsif p_action='finish_reread' then
      -- This does not change the author's words or their revision.
      update public.emlis_interpretation_updates set
        state=case when p_body->>'reply_text' is null then 'edited' else 'ready' end,
        reply_stage=case when p_body->>'reply_text' is null then 'unavailable' end,
        reply_text=p_body->>'reply_text'
      where id=(p_body->>'id')::uuid and user_id=p_user_id and thread_id=tid
        and state='edited' and reply_stage='pending' and reply_key=p_body->>'key'
        and source_revision=source_thread.revision
        and target_event_id=source_thread.last_observation_event_id returning * into entry;
      if not found then return conflict; end if;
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
    return jsonb_build_object('item',(to_jsonb(entry)-'request_key'-'source_revision'-'user_id'-'reply_stage'-'reply_key'
        ||jsonb_build_object('state',coalesce(entry.reply_stage,entry.state))),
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
    include_in_piece=case when p_action in ('edit','delete') and include_in_piece is not null
                           then false else include_in_piece end,
    reply_key=case when p_action in ('edit','delete') then null else reply_key end,
    reply_started_at=case when p_action in ('edit','delete') then null else reply_started_at end,
    reply_stage=case when p_action in ('edit','delete') then null else reply_stage end,
    reuse=case when p_action in ('delete','pause') then false when p_action='resume' then true else reuse end
  where id=entry.id and user_id=p_user_id;
  return '{"ok":true}';
end $function$;
notify pgrst, 'reload schema';
commit;
