-- Only undo before use. Never restore earlier text or reactivate paused notes.
begin;
lock table public.emlis_map_update_controls,public.emlis_removed_map_keys in access exclusive mode nowait;
do $$ begin
  if exists(select from public.emlis_map_update_controls) or exists(select from public.emlis_removed_map_keys) then
    raise exception 'Map settings are in use. Retain the overlay and forward-fix.';
  end if;
end $$;
drop function public.emlis_map_update(uuid,text,jsonb,text,integer);
create or replace function public.analysis_map_correction_sources(p_user_id uuid,p_members jsonb)
returns jsonb language plpgsql stable security invoker set search_path='' as $$
declare result jsonb;
begin
  if jsonb_typeof(p_members) is distinct from 'array' then
    raise sqlstate '22023' using message='analysis_map_correction_members_invalid';
  end if;
  select coalesce(jsonb_agg(jsonb_build_object(
    'schema_version','cocolon.analysis.map_correction.v1',
    'correction_id',c.id,'owner_scope',c.user_id,'recorded_at',c.recorded_at,
    'target_context',c.target_context,
    'explanation',jsonb_build_object('source_role','USER_ANALYSIS_MAP_CORRECTION','text',c.explanation),
    'source_state',case when not exists (
      select 1 from jsonb_array_elements(coalesce(c.cumulative_cohort,c.target_context->'cohort')) dependency
      where (select count(*) from jsonb_array_elements(p_members) member
        where member#>>'{original,id}' = dependency->>'record_ref'
          and (public.analysis_cumulative_member_guard(member)=dependency->>'source_guard'
            or (c.cumulative_cohort is null and 'analysis-map-member-v1:' || encode(sha256(convert_to(
              (member #- '{thread,revision}' #- '{context,now}')::text,'UTF8')),'hex')
                = dependency->>'source_guard'))) <> 1
      ) then 'ACTIVE' else 'STALE' end) order by c.recorded_at,c.id),'[]'::jsonb)
    into result from public.analysis_map_interpretation_corrections c
    where c.user_id=p_user_id;
  return result;
end;
$$;
drop function public.emlis_map_sources(uuid,jsonb,boolean);
drop trigger emlis_skip_removed_map_keys on public.analysis_map_interpretation_corrections;
drop function public.emlis_check_removed_map_key();
drop table public.emlis_map_update_controls,public.emlis_removed_map_keys;
notify pgrst, 'reload schema';
commit;
