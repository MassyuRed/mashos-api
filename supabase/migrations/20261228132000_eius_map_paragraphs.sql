-- EIUS: extend the existing owner-only map correction RPC. A paragraph is
-- bound to its own saved structure and underlying records, never to the entire
-- computed overview. Neither current nor historical artifacts are edited.
begin;

-- Leave the previous signature inaccessible for rollback. There must be
-- only one PostgREST candidate for this operation, including old clients.
alter function public.analysis_map_correction_submit(uuid,text,text,text,text,text,text,text,text)
  rename to analysis_map_correction_submit_before_eius;
revoke all on function public.analysis_map_correction_submit_before_eius(uuid,text,text,text,text,text,text,text,text)
  from public,anon,authenticated,service_role;

create function public.analysis_map_correction_submit(
  p_user_id uuid,p_artifact_ref text,p_kind text,p_ref text,p_field text,
  p_target_text text,p_explanation text,p_idempotency_key text,p_visible_tier text default null,
  p_consent_version text default null,p_consent_revision integer default null,p_saved_field text default null)
returns jsonb language plpgsql volatile security definer set search_path='' as $$
declare
  old public.analysis_map_interpretation_corrections;
  artifact public.analysis_observed_artifacts;
  tier text; body jsonb; snap jsonb; selected jsonb; cohort jsonb; target jsonb;
  record_refs text[]; node_refs text[];
begin
  if current_setting('transaction_isolation') <> 'read committed' then
    raise sqlstate 'PGRST' using message='{"code":"40001","message":"analysis_isolation_unavailable","details":null,"hint":null}',
      detail='{"status":409,"headers":{}}';
  end if;
  if (p_kind='structure' or p_visible_tier is not null)
      and (p_consent_version is null or p_consent_revision is null) then
    raise sqlstate '42501' using message='health_consent_required';
  end if;
  perform emlis_health_consent.lock_grant(p_user_id,p_consent_version,p_consent_revision);
  perform 1 from auth.users where id=p_user_id for update nowait;
  if not found then raise sqlstate 'P0002' using message='analysis_owner_unavailable'; end if;
  perform 1 from public.profiles where id=p_user_id for share nowait;
  tier:=public.subscription_effective_tier(p_user_id);
  if tier is null or tier not in ('plus','premium') then
    raise sqlstate '42501' using message='analysis_map_correction_plan_required';
  end if;
  body:=jsonb_build_object('artifact_ref',p_artifact_ref,'kind',p_kind,'ref',p_ref,
    'field',p_field,'target_text',p_target_text,'explanation',p_explanation);
  -- A lost acknowledgement can be recovered even if the user has since
  -- opened another map. Never reinterpret a reused key as another comment.
  select * into old from public.analysis_map_interpretation_corrections
    where user_id=p_user_id and idempotency_key=p_idempotency_key;
  if found then
    if old.request_body is distinct from body then
      raise sqlstate '23505' using message='analysis_map_correction_idempotency_conflict';
    end if;
    return public.analysis_map_correction_read(p_user_id,p_idempotency_key);
  end if;

  lock table public.emotions,public.profiles,public.emlis_input_threads,public.emlis_thread_events,
    public.deep_insight_questions in share mode nowait;
  lock table public.analysis_map_interpretation_corrections in row exclusive mode nowait;
  lock table public.analysis_observed_artifacts in share mode nowait;
  snap:=public.analysis_cumulative_source_snapshot(p_user_id);
  select * into artifact from public.analysis_observed_artifacts
    where user_id=p_user_id and source_profile='cumulative.v1'
      and artifact_id || '@' || artifact_version::text=p_artifact_ref
      and id=public.analysis_cumulative_current_id(p_user_id,snap->>'guard');
  if not found then
    raise sqlstate 'P0002' using message='analysis_map_correction_target_unavailable';
  end if;
  if tier is distinct from p_visible_tier and (p_visible_tier is not null or p_kind='structure'
      or artifact.safe_projection#>'{overview,primary_structures}' is not null) then
    raise sqlstate 'PGRST' using message='{"code":"40001","message":"analysis_map_correction_plan_changed","details":null,"hint":null}',
      detail='{"status":409,"headers":{}}';
  end if;
  if p_kind is distinct from 'structure' and p_saved_field is null then
    return public.analysis_map_correction_submit_original_field(p_user_id,p_artifact_ref,p_kind,p_ref,p_field,
      p_target_text,p_explanation,p_idempotency_key);
  end if;

  if artifact.safe_projection->>'wire_kind' is distinct from 'watashi.map.v3'
    or artifact.safe_projection->>'projection_of' is distinct from p_artifact_ref
    or p_ref is null or p_field is null or p_visible_tier is null
    or p_target_text is null or char_length(p_target_text) not between 1 and 2000 or btrim(p_target_text)=''
    or p_explanation is null or char_length(p_explanation) not between 1 and 2000 or btrim(p_explanation)=''
    or p_idempotency_key is null or char_length(p_idempotency_key) not between 1 and 128 or btrim(p_idempotency_key)='' then
    raise sqlstate '22023' using message='analysis_map_correction_invalid';
  end if;
  -- p_saved_field is supplied only by the trusted server when it
  -- recomputed a plan-specific wording. Keep that wording for the person
  -- and verify its underlying field against the immutable projection.
  if p_kind='structure' and p_ref ~ '^s[1-9][0-9]{0,3}$' and p_field='description' then
    selected:=(artifact.safe_projection#>'{overview,primary_structures}')->(substr(p_ref,2)::integer-1);
    if jsonb_typeof(selected->'criterion') is distinct from 'string'
      or jsonb_typeof(selected->'node_refs') is distinct from 'array' then
      raise sqlstate '22023' using message='analysis_map_correction_target_invalid';
    end if;
    select array_agg(ref) into node_refs from jsonb_array_elements_text(selected->'node_refs') ref;
  elsif p_kind='node' and p_ref ~ '^n[1-9][0-9]*$' and p_field='title' then
    select node into selected from jsonb_array_elements(artifact.safe_projection->'nodes') node
      where node->>'node_ref'=p_ref;
    node_refs:=array[p_ref];
  elsif p_kind='edge' and p_ref ~ '^e[1-9][0-9]*$' and p_field='label' then
    select edge into selected from jsonb_array_elements(artifact.safe_projection->'edges') edge
      where edge->>'edge_ref'=p_ref;
    node_refs:=array[selected->>'from_ref',selected->>'to_ref'];
  else
    raise sqlstate '22023' using message='analysis_map_correction_target_invalid';
  end if;
  if selected->>p_field is distinct from coalesce(p_saved_field,p_target_text) then
    raise sqlstate '22023' using message='analysis_map_correction_target_invalid';
  end if;
  if coalesce(cardinality(node_refs),0)=0 or
    (select count(distinct node->>'node_ref') from jsonb_array_elements(artifact.private_evidence#>'{graph,nodes}') node
      where node->>'node_ref'=any(node_refs)) <> cardinality(node_refs) then
    raise sqlstate '22023' using message='analysis_map_correction_cohort_invalid';
  end if;
  select array_agg(distinct ref order by ref) into record_refs
    from jsonb_array_elements(artifact.private_evidence#>'{graph,nodes}') node,
      jsonb_array_elements_text(node->'record_refs') ref
    where node->>'node_ref'=any(node_refs);
  select jsonb_agg(jsonb_build_object('record_ref',member#>>'{original,id}',
      'source_guard',public.analysis_cumulative_member_guard(member))
      order by member#>>'{original,id}') into cohort
    from jsonb_array_elements(snap->'members') member
    where member#>>'{original,id}'=any(record_refs);
  if coalesce(cardinality(record_refs),0)=0 or jsonb_array_length(cohort) is distinct from cardinality(record_refs) then
    raise sqlstate '22023' using message='analysis_map_correction_cohort_invalid';
  end if;
  target:=jsonb_build_object('artifact_ref',p_artifact_ref,'kind',p_kind,'ref',p_ref,
    'field',p_field,'target_text',p_target_text,'field_text',p_target_text,
    'source_guard',snap->>'guard','cohort',cohort);
  insert into public.analysis_map_interpretation_corrections
    (user_id,idempotency_key,request_body,target_context,explanation)
    values(p_user_id,p_idempotency_key,body,target,p_explanation);
  return public.analysis_map_correction_read(p_user_id,p_idempotency_key);
exception when lock_not_available or deadlock_detected then
  raise sqlstate 'PGRST' using message='{"code":"40001","message":"analysis_map_correction_source_busy","details":null,"hint":null}',
    detail='{"status":409,"headers":{}}';
end;
$$;

revoke all on function public.analysis_map_correction_submit(uuid,text,text,text,text,text,text,text,text,text,integer,text)
  from public,anon,authenticated;
grant execute on function public.analysis_map_correction_submit(uuid,text,text,text,text,text,text,text,text,text,integer,text)
  to service_role;

notify pgrst, 'reload schema';
commit;
