-- A plan transition can change what can be generated. It does not change
-- which reply was already saved. Verify only its original dependencies.
begin;

-- EIUS tables and their recursive validity check are private even to the API
-- role. This helper accepts only an exact saved final event, never caller-
-- supplied dependencies, and emits one boolean. It cannot fetch new material.
create function public.emlis_saved_reply_valid(
  p_user_id uuid, p_input_id uuid, p_event_id uuid, p_revision bigint
) returns boolean language plpgsql stable strict security definer set search_path='' as $verify$
declare
  saved jsonb;
  body jsonb;
  prior text;
  original_at timestamp;
  guards jsonb;
  feedback jsonb;
  targets jsonb;
  corrections jsonb;
  inputs uuid[];
begin
  select t.data, v.payload, e.created_at into saved, body, original_at
  from public.emotions e
  join public.emlis_input_threads t on t.original_emotion_id=e.id and t.user_id=p_user_id
  join public.emlis_thread_events v on v.thread_id=t.id and v.id=t.last_observation_event_id
  where e.id=p_input_id and e.user_id=p_user_id and t.revision=p_revision
    and v.id=p_event_id and v.kind='OBSERVATION' and t.state='COMPLETED'
    and t.active_attempt_id is null and t.active_operation_id is null
    and t.data->>'runtime_profile'='q3.plan.sequential.v1'
    and t.data->>'response_profile'='natural_reply.v1'
    and t.data->>'body_state' in ('FINAL','REFINED','PARTIALLY_REFINED','UNCHANGED','SAFETY')
    and t.data->>'failure_code' is null and t.source_snapshot=public.emlis_parent_source(e)
    and v.payload->>'source_prefix_ref'=t.source_prefix_ref
    and v.payload->'context_guards'=t.data->'context_guards';
  if not found then return false; end if;
  prior := coalesce(saved->>'evaluated_tier',saved->>'started_tier');
  if prior is null or prior not in ('plus','premium','free') then return false; end if;
  guards := saved->'context_guards';
  corrections := coalesce(body->'eius_guards','[]'::jsonb);
  if jsonb_typeof(guards) is distinct from 'array' or jsonb_typeof(corrections) is distinct from 'array' then
    return false;
  end if;
  if jsonb_array_length(guards) > (case prior when 'premium' then 6 when 'plus' then 3 else 0 end) then
    return false;
  end if;

  -- Recheck exactly the stored cohort. The owner's original is readable
  -- even if private. A separate historical source must still be visible.
  select coalesce(array_agg(distinct h.id),'{}'::uuid[]) into inputs
  from jsonb_array_elements(guards) g
  join public.emotions h on h.id=(g->>0)::uuid and h.user_id=p_user_id
  left join public.emlis_input_threads ht on ht.original_emotion_id=h.id
  where (h.created_at,h.id)<(original_at,p_input_id) and h.is_secret is false
    and (ht.id is null or (ht.user_id=p_user_id and ht.source_snapshot=public.emlis_parent_source(h)))
    and g=jsonb_build_array(h.id,md5(public.emlis_parent_source(h)::text),coalesce(ht.revision,0));
  if cardinality(inputs)<>jsonb_array_length(guards) then return false; end if;

  -- Match the archived frame query's exact scope, order, version, and
  -- cross-thread target tuple. Never expose the feedback or its target.
  feedback := '[]'::jsonb;
  targets := '[]'::jsonb;
  if prior='premium' then
    select coalesce(jsonb_agg(jsonb_build_array(f.frame_key,f.version) order by f.frame_key),'[]'::jsonb),
      coalesce(jsonb_agg(x.matches->0 order by f.frame_key)
        filter (where jsonb_array_length(x.matches)=1 and x.matches#>>'{0,2}'<>p_input_id::text),'[]'::jsonb)
    into feedback, targets
    from public.emlis_frame_feedback f
    left join lateral (
      select jsonb_agg(candidate.target) as matches from (
        select jsonb_build_array(f.frame_key,f.version,b.id,md5(public.emlis_parent_source(b)::text),
                                 v.id,md5(v.payload::text)) as target
        from public.emlis_thread_events v
        join public.emlis_input_threads bt on bt.id=v.thread_id and bt.user_id=p_user_id
        join public.emotions b on b.id=bt.original_emotion_id and b.user_id=p_user_id
        where f.version>1 and v.kind='OPERATION' and v.payload->>'status'='FRAME_'||f.status
          and bt.data->>'runtime_profile'='q3.plan.sequential.v1'
          and bt.data->>'response_profile'='natural_reply.v1'
          and bt.source_snapshot=public.emlis_parent_source(b)
          and (b.id=p_input_id or b.is_secret is false)
          and v.payload#>>'{frame_feedback_target,frame_key}'=f.frame_key
          and v.payload#>>'{frame_feedback_target,frame_ref}'=f.frame_ref
          and v.payload#>>'{frame_feedback_target,input_id}'=f.source_emotion_id::text
          and v.payload#>'{frame_feedback_target,feedback_version}'=to_jsonb(f.version)
        limit 2
      ) candidate
    ) x on true
    where f.user_id=p_user_id and (f.source_emotion_id=p_input_id or f.source_emotion_id=any(inputs));
  end if;
  if coalesce(saved->'context_feedback','[]'::jsonb) is distinct from feedback
    or coalesce(saved->'frame_target_dependencies','[]'::jsonb) is distinct from targets then
    return false;
  end if;
  if corrections='[]'::jsonb then return true; end if;
  if prior='free' then return false; end if;

  -- Only acknowledged, live, reusable EIUS versions on the same saved
  -- history may support the reply. A later dispute supersedes a prior note.
  if exists (
    select from jsonb_array_elements(corrections) g
    where not exists (
      select from public.emlis_interpretation_updates u
      join public.emlis_input_threads ut on ut.id=u.thread_id and ut.user_id=p_user_id
      where u.id=(g->>0)::uuid and u.user_id=p_user_id and ut.original_emotion_id=any(inputs)
        and g=jsonb_build_array(u.id,u.revision) and u.reuse
        and u.state in ('ready','edited','needs_detail')
        and u.id=(select d.id from public.emlis_interpretation_updates d
          where d.thread_id=u.thread_id and d.target_event_id=u.target_event_id
            and d.user_id=p_user_id and d.state in ('needs_detail','ready','edited')
          order by d.created_at desc,d.id desc limit 1)
    )
  ) then return false; end if;

  -- The dependency checks mirror emlis_eius_current (20261228125000), but
  -- the generation time window does not expire an already delivered answer.
  -- Keep the actual saved tier, including Plus restrictions on nested notes.
  return not exists (
    with recursive chain(id,version) as (
      select (g->>0)::uuid,(g->>1)::integer from jsonb_array_elements(corrections) g
      union
      select (g->>0)::uuid,(g->>1)::integer
      from chain c
      join public.emlis_interpretation_updates u on u.id=c.id and u.user_id=p_user_id
      join public.emlis_thread_events v on v.thread_id=u.thread_id and v.id=u.target_event_id
      cross join lateral jsonb_array_elements(coalesce(v.payload->'eius_guards','[]')) g
    )
    select from chain c
    left join public.emlis_interpretation_updates u on u.id=c.id and u.user_id=p_user_id
    left join public.emlis_input_threads t on t.id=u.thread_id and t.user_id=p_user_id
    left join public.emotions e on e.id=t.original_emotion_id and e.user_id=p_user_id
    left join public.emlis_thread_events v on v.thread_id=t.id and v.id=u.target_event_id
    where u.id is null or t.id is null or e.id is null or v.id is null
      or e.created_at is null or e.is_secret is not false or u.state='deleted'
      or t.revision<>u.source_revision or t.last_observation_event_id is distinct from u.target_event_id
      or t.source_snapshot is distinct from public.emlis_parent_source(e)
      or not u.reuse or u.revision is distinct from c.version
      or (prior='plus' and (t.data->>'evaluated_tier'='premium' or v.payload ? 'watashi_map_reception'))
      or exists (
        select from jsonb_array_elements(coalesce(v.payload->'context_guards','[]')) h
        left join public.emotions b on b.id=(h->>0)::uuid and b.user_id=p_user_id
        left join public.emlis_input_threads bt on bt.original_emotion_id=b.id and bt.user_id=p_user_id
        where b.id is null or b.created_at is null or b.is_secret is not false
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
            and witness.user_id=p_user_id and witness.is_secret is false and witness.created_at is not null
        )
      )
  );
exception when data_exception then
  -- An invalid saved dependency cannot establish permission.
  return false;
end;
$verify$;
revoke all on function public.emlis_saved_reply_valid(uuid,uuid,uuid,bigint) from public, anon, authenticated;
grant execute on function public.emlis_saved_reply_valid(uuid,uuid,uuid,bigint) to service_role;

-- Preserve the existing owner read, effective tier lookup, context and ACL.
-- Never install this marker in generation, analysis, Piece or write RPCs.
do $migration$
declare
  base text := pg_get_functiondef('public.emlis_thread_history_read(uuid,uuid)'::regprocedure);
  tail constant text := E'  return snapshot;\nend;\n';
  extra constant text := $extra$
  if snapshot#>>'{thread,state}'='COMPLETED'
      and snapshot#>>'{thread,last_observation_event_id}' is not null
      and data->>'runtime_profile'='q3.plan.sequential.v1'
      and data->>'response_profile'='natural_reply.v1'
      and coalesce(data->>'evaluated_tier',data->>'started_tier') in ('free','plus','premium')
      and (coalesce(data->>'evaluated_tier',data->>'started_tier')<>snapshot->>'tier'
        or exists (
          select from jsonb_array_elements(snapshot->'events') v
          where v->>'kind'='OBSERVATION' and v->>'id'=snapshot#>>'{thread,last_observation_event_id}'
            and jsonb_typeof(v#>'{payload,eius_guards}')='array'
            and v#>'{payload,eius_guards}'<>'[]'::jsonb
        )) then
    snapshot := snapshot || jsonb_build_object('saved_reply_access', jsonb_build_object(
      'tier', coalesce(data->>'evaluated_tier',data->>'started_tier'),
      'valid', public.emlis_saved_reply_valid(p_user_id,p_input_id,
        (snapshot#>>'{thread,last_observation_event_id}')::uuid,
        (snapshot#>>'{thread,revision}')::bigint)));
  end if;
$extra$;
begin
  if strpos(base,'saved_reply_access')<>0 or strpos(base,'SECURITY DEFINER')<>0
    or strpos(base,'emlis_thread_archive_natural_context')=0
    or array_length(string_to_array(base,tail),1) is distinct from 2 then
    raise exception 'emlis_saved_reply_history_precondition';
  end if;
  execute replace(base,tail,extra||tail);
end;
$migration$;
notify pgrst, 'reload schema';
commit;
