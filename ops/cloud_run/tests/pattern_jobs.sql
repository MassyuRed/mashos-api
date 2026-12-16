-- Offline only. The application uses the original pinned structure matcher.
-- No unacknowledged increment is retried outside the transaction boundary.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires a disposable fixture';
  end if;
end $$;

-- Bind the version to this source, owner and lease. A missing record and
-- an existing empty record are different. Do not put excerpts in the queue.
create function recovery_model.pattern_revision(
  owner_id uuid,input_id uuid,lease uuid,stored public.mymodel_structure_patterns
) returns text language sql stable security invoker set search_path='' as $$
  select encode(sha256(convert_to(jsonb_build_array(owner_id,input_id,lease,stored.user_id,
    extract(epoch from stored.updated_at),stored.structures)::text,'UTF8')),'hex')
$$;

create function public.emlis_pattern_snapshot(p_input_id uuid,p_token uuid)
returns jsonb language sql stable security invoker set search_path='' as $$
  select jsonb_build_object(
    'structures',coalesce(p.structures,'{}'::jsonb),
    'revision',recovery_model.pattern_revision(e.user_id,e.id,j.token,p))
  from public.emotions e
  join recovery_model.effects j on j.input_id=e.id and j.kind='ingest'
  join public.profiles a on a.id=e.user_id
  left join public.mymodel_structure_patterns p on p.user_id=e.user_id
  where e.id=p_input_id and j.token=p_token and j.state='started' and j.atomic_started
    and j.expires_at>statement_timestamp() and j.source_tag=recovery_model.effect_tag(e)
    and (p.user_id is null or jsonb_typeof(p.structures)='object')
$$;

create function public.emlis_pattern_commit(
  p_input_id uuid,p_token uuid,p_revision text,p_structures jsonb
) returns boolean language plpgsql security invoker set search_path='' as $$
declare
  e public.emotions;
  item recovery_model.effects;
  prior public.mymodel_structure_patterns;
begin
  if p_token is null or p_revision is null or jsonb_typeof(p_structures) is distinct from 'object'
    then return false; end if;
  select * into e from public.emotions where id=p_input_id for share;
  if not found then return false; end if;
  perform 1 from public.profiles where id=e.user_id for update;
  if not found then return false; end if;
  select * into item from recovery_model.effects
    where input_id=p_input_id and kind='ingest' and state='started' and atomic_started
      and token=p_token and expires_at>clock_timestamp() for update;
  if not found or item.source_tag is distinct from recovery_model.effect_tag(e) then return false; end if;
  select * into prior from public.mymodel_structure_patterns where user_id=e.user_id for update;
  if p_revision is distinct from recovery_model.pattern_revision(e.user_id,e.id,p_token,prior)
    or jsonb_typeof(coalesce(prior.structures,'{}'::jsonb))<>'object'
    or exists(select from jsonb_object_keys(prior.structures) k where not (p_structures ? k))
    then return false; end if;
  -- No hits: acknowledge without creating an empty row or rewriting history.
  if coalesce(prior.structures,'{}'::jsonb) is distinct from p_structures then
    if prior.user_id is null then
      insert into public.mymodel_structure_patterns(user_id,structures,updated_at)
        values(e.user_id,p_structures,clock_timestamp()) on conflict(user_id) do nothing;
    else
      update public.mymodel_structure_patterns set structures=p_structures,updated_at=clock_timestamp()
        where user_id=e.user_id;
    end if;
    if not found then return false; end if;
  end if;
  if public.emlis_effect_finish(p_input_id,'ingest',p_token,'processed') is not true then
    raise exception 'Structure claim expired';
  end if;
  return true;
end $$;

revoke all on function recovery_model.pattern_revision(uuid,uuid,uuid,public.mymodel_structure_patterns),
  public.emlis_pattern_snapshot(uuid,uuid),public.emlis_pattern_commit(uuid,uuid,text,jsonb)
  from public,anon,authenticated;
grant execute on function recovery_model.pattern_revision(uuid,uuid,uuid,public.mymodel_structure_patterns),
  public.emlis_pattern_snapshot(uuid,uuid),public.emlis_pattern_commit(uuid,uuid,text,jsonb)
  to service_role;
commit;
