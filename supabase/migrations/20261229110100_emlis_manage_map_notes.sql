-- A saved target and the input it was bound to remain immutable. Only the
-- latest wording and the author's reuse choice enter future source material.
begin;
set local lock_timeout = '2s';

create table public.emlis_map_update_controls (
  correction_id uuid primary key references public.analysis_map_interpretation_corrections(id) on delete cascade,
  revision integer not null check(revision >= 2),
  reuse boolean not null,
  explanation text check (char_length(explanation) between 1 and 2000 and btrim(explanation)<>'')
);
alter table public.emlis_map_update_controls enable row level security;
revoke all on public.emlis_map_update_controls from public,anon,authenticated,service_role;
grant select on public.emlis_map_update_controls to service_role;

-- No target, explanation or record id survives here. A delayed retry of
-- the original submission must not resurrect a note removed by its author.
create table public.emlis_removed_map_keys (
  user_id uuid not null references auth.users(id) on delete cascade,
  key_digest bytea not null, primary key(user_id,key_digest)
);
alter table public.emlis_removed_map_keys enable row level security;
revoke all on public.emlis_removed_map_keys from public,anon,authenticated,service_role;

create function public.emlis_check_removed_map_key()
returns trigger language plpgsql security definer set search_path='' as $$
begin
  if exists(select 1 from public.emlis_removed_map_keys
      where user_id=new.user_id and key_digest=sha256(convert_to(new.idempotency_key,'UTF8'))) then
    raise sqlstate '23505' using message='analysis_map_correction_idempotency_conflict';
  end if;
  return new;
end;
$$;
revoke all on function public.emlis_check_removed_map_key() from public,anon,authenticated,service_role;
create trigger emlis_skip_removed_map_keys before insert on public.analysis_map_interpretation_corrections
  for each row execute function public.emlis_check_removed_map_key();

create function public.emlis_map_sources(p_user_id uuid,p_members jsonb,p_include_paused boolean)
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
    'explanation',jsonb_build_object('source_role','USER_ANALYSIS_MAP_CORRECTION','text',coalesce(m.explanation,c.explanation)),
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
    left join public.emlis_map_update_controls m on m.correction_id=c.id
    where c.user_id=p_user_id and (p_include_paused or coalesce(m.reuse,true))
      -- A records question has an id of its own. If it names a parent,
      -- also honor that parent's visibility; unrelated themes have no parent.
      and not exists (
        select 1 from jsonb_array_elements(coalesce(c.cumulative_cohort,c.target_context->'cohort')) d
        join public.deep_insight_questions q on q.id=(d->>'record_ref')::uuid
          and q.user_id=c.user_id and q.lane='records'
        where q.grounding_receipt->>'source_id' is not null
          and not exists (select 1 from public.emotions origin
            where origin.id=case when q.grounding_receipt->>'source_id'
                    ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                  then (q.grounding_receipt->>'source_id')::uuid end
              and origin.user_id=c.user_id and origin.is_secret is false
              and (q.grounding_receipt->>'source_version' is null or
                encode(sha256(convert_to(public.emlis_parent_source(origin)::text,'UTF8')),'hex')
                  =q.grounding_receipt->>'source_version'))
      )
      and not exists (
        select 1 from jsonb_array_elements(coalesce(c.cumulative_cohort,c.target_context->'cohort')) d
          join public.emotions e on e.id=(d->>'record_ref')::uuid and e.user_id=c.user_id
          where e.is_secret is not false
      );
  return result;
end;
$$;
revoke all on function public.emlis_map_sources(uuid,jsonb,boolean) from public,anon,authenticated;
grant execute on function public.emlis_map_sources(uuid,jsonb,boolean) to service_role;

create or replace function public.analysis_map_correction_sources(p_user_id uuid,p_members jsonb)
returns jsonb language sql stable security invoker set search_path='' as $$
  select public.emlis_map_sources(p_user_id,p_members,false);
$$;

-- Only the private settings page includes notes the author has paused.
-- Resolve the same cohort and visibility as the current map before returning
-- any text. Feed neither management rows nor paused notes to the author.
create function public.emlis_map_update(
  p_user_id uuid,p_action text,p_body jsonb,p_version text,p_revision integer
) returns jsonb language plpgsql security definer set search_path='' as $$
declare
  tier text; members jsonb; history jsonb; result jsonb; item jsonb;
  entry_id uuid := (p_body->>'id')::uuid;
  cursor_id uuid := (p_body->>'cursor')::uuid;
  cursor_at timestamptz; expected integer := (p_body->>'expected_revision')::integer;
  replacement text := p_body->>'explanation';
  saved public.analysis_map_interpretation_corrections%rowtype;
  ctl public.emlis_map_update_controls%rowtype;
  changed constant jsonb := '{"error":"changed"}';
begin
  if p_user_id is null or p_version is null or p_revision is null then raise insufficient_privilege; end if;
  if p_action is null or p_action not in ('list','pause','resume','edit','delete') then return changed; end if;
  perform emlis_health_consent.lock_grant(p_user_id,p_version,p_revision);
  if p_action <> 'list' then
    perform 1 from auth.users where id=p_user_id for update nowait;
  else
    perform 1 from auth.users where id=p_user_id for share nowait;
  end if;
  if not found then return changed; end if;
  perform 1 from public.profiles where id=p_user_id for share nowait;
  tier:=public.subscription_effective_tier(p_user_id);
  if tier is null or tier not in ('plus','premium') then return '{"error":"paid"}'; end if;
  if p_action <> 'list' then
    -- Same serialization order as submission and cumulative commit. An
    -- in-flight build with the preceding source guard cannot become current.
    lock table public.emotions,public.profiles,public.emlis_input_threads,public.emlis_thread_events,
      public.deep_insight_questions in share mode nowait;
    lock table public.analysis_map_interpretation_corrections in row exclusive mode nowait;
    select * into saved from public.analysis_map_interpretation_corrections
      where id=entry_id and user_id=p_user_id for update nowait;
    if not found then return changed; end if;
    select * into ctl from public.emlis_map_update_controls where correction_id=entry_id;
    if expected is distinct from coalesce(ctl.revision,1) then return changed; end if;
  elsif not exists(select 1 from public.analysis_map_interpretation_corrections where user_id=p_user_id) then
    if cursor_id is not null then return changed; end if;
    return '{"items":[]}';
  end if;
  members:=public.analysis_cumulative_source_snapshot(p_user_id)->'members';
  history:=public.emlis_map_sources(p_user_id,members,true);
  if p_action='list' then
    if cursor_id is not null then
      select (row->>'recorded_at')::timestamptz into cursor_at from jsonb_array_elements(history) row
        where row->>'correction_id'=cursor_id::text and row->>'source_state'='ACTIVE';
      if not found then return changed; end if;
    end if;
    select coalesce(jsonb_agg(x.note order by x.created_at desc,x.id desc),'[]') into result from (
      select c.id,c.recorded_at as created_at,jsonb_build_object(
        'id',c.id,'created_at',c.recorded_at,'kind',c.target_context->>'kind',
        'target_text',c.target_context->>'target_text','explanation',coalesce(m.explanation,c.explanation),
        'reuse',coalesce(m.reuse,true),'revision',coalesce(m.revision,1)) as note
      from jsonb_array_elements(history) row
      join public.analysis_map_interpretation_corrections c on c.id=(row->>'correction_id')::uuid
      left join public.emlis_map_update_controls m on m.correction_id=c.id
      where c.user_id=p_user_id and row->>'source_state'='ACTIVE'
        and (cursor_id is null or (c.recorded_at,c.id)<(cursor_at,cursor_id))
      order by c.recorded_at desc,c.id desc limit 21
    ) x;
    return jsonb_build_object('items',result);
  end if;
  select row into item from jsonb_array_elements(history) row
    where row->>'correction_id'=entry_id::text and row->>'source_state'='ACTIVE';
  if item is null then return changed; end if;
  if p_action='edit' then
    if jsonb_typeof(p_body->'explanation') is distinct from 'string' or char_length(replacement) not between 1 and 2000
       or btrim(replacement)='' or replacement=item#>>'{explanation,text}' then return changed; end if;
  elsif replacement is not null then return changed;
  elsif p_action='delete' then
    insert into public.emlis_removed_map_keys(user_id,key_digest)
      values(p_user_id,sha256(convert_to(saved.idempotency_key,'UTF8')));
    delete from public.analysis_map_interpretation_corrections where id=saved.id and user_id=p_user_id;
    return '{"ok":true}';
  elsif (p_action='resume')=coalesce(ctl.reuse,true) then return changed;
  end if;
  insert into public.emlis_map_update_controls(correction_id,revision,reuse,explanation)
    values(entry_id,expected+1,case when p_action='edit' then coalesce(ctl.reuse,true)
          else p_action='resume' end,coalesce(replacement,ctl.explanation))
    on conflict(correction_id) do update set revision=excluded.revision,
      reuse=excluded.reuse,explanation=excluded.explanation;
  return '{"ok":true}';
exception when lock_not_available or deadlock_detected then return changed;
end;
$$;
revoke all on function public.emlis_map_update(uuid,text,jsonb,text,integer) from public,anon,authenticated;
grant execute on function public.emlis_map_update(uuid,text,jsonb,text,integer) to service_role;
notify pgrst, 'reload schema';
commit;
