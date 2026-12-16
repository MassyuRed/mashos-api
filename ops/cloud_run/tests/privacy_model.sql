-- Optional extension of the offline pattern_jobs fixture only. Never apply to a service.
begin;
do $$ begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires the disposable pattern test fixture';
  end if;
end $$;

-- A derived count can cover more than the 50 retained excerpts. Do not
-- reconstruct it from incomplete history. Keep no input ID or excerpts here.
create table recovery_model.pattern_rebuild (
  owner_id uuid primary key references auth.users on delete cascade
);
alter table recovery_model.pattern_rebuild enable row level security;
revoke all on recovery_model.pattern_rebuild from public,anon,authenticated;
grant select,insert on recovery_model.pattern_rebuild to service_role;

-- This setting scopes the trusted worker's write to the existing RPC.
-- It prevents an accidental direct legacy upsert, NOT a privilege boundary
-- against arbitrary SQL by service_role. That role already bypasses RLS.
alter function public.emlis_pattern_commit(uuid,uuid,text,jsonb)
  set recovery_model.pattern_writer='worker';
create function recovery_model.reject_legacy_patterns() returns trigger
language plpgsql security invoker set search_path='' as $$
begin
  if coalesce(current_setting('recovery_model.pattern_writer',true),'') not in ('worker','source') then
    raise exception 'Use the transactional pattern writer' using errcode='42501';
  end if;
  return new;
end $$;
create trigger fixture_no_direct_patterns before insert or update on public.mymodel_structure_patterns
  for each row execute function recovery_model.reject_legacy_patterns();

-- PostgreSQL timestamps in emotions lack a time zone. Prefer the original
-- instant saved by the queue and interpret bare timestamps as UTC.
create function recovery_model.pattern_source_changed() returns trigger
language plpgsql security definer set search_path='' set timezone='UTC'
set recovery_model.pattern_writer='source' as $$
declare
  cache jsonb;
  part record;
  item jsonb;
  kept jsonb;
  src recovery_model.effects;
  at_time timestamptz;
  stamp timestamptz;
  ambiguous boolean;
  unresolved boolean;
  wall_time timestamp;
  visibility_only boolean := false;
  review boolean := false;
  changed boolean;
  matches integer;
  n integer;
  avg_score float8;
  avg_intensity float8;
begin
  -- No arguments, no dynamic SQL, no caller-supplied owner. This private
  -- trigger also handles an owner DELETE admitted by source-table RLS.
  if tg_relid<>'public.emotions'::regclass then raise exception 'Wrong source'; end if;
  if tg_op='UPDATE' then
    if (new.user_id,new.id) is distinct from (old.user_id,old.id) then
      raise exception 'Source identity changed' using errcode='42501';
    end if;
    visibility_only := (to_jsonb(new)-array['flower','is_secret'])
                      = (to_jsonb(old)-array['flower','is_secret']);
    if visibility_only and new.is_secret=old.is_secret then return new; end if;
  end if;
  -- Same lock order as emlis_pattern_commit: source, profile, claim, cache.
  perform 1 from public.profiles where id=old.user_id for update;
  select * into src from recovery_model.effects where input_id=old.id and kind='ingest' for update;
  at_time := coalesce(src.requested_at,old.created_at at time zone 'UTC');
  if tg_op='UPDATE' and (src.state in ('pending','leased')
                        or (src.state='started' and src.atomic_started)) then
    -- Only uncommitted transactional analysis can safely be rescheduled.
    -- A correction is not authority to regenerate a reply or send a notification.
    update recovery_model.effects set
      state=case when visibility_only and source_tag=recovery_model.effect_tag(old)
                 and attempts<3 then 'pending' else 'inspect' end,
      source_tag=case when visibility_only and source_tag=recovery_model.effect_tag(old)
                      then recovery_model.effect_tag(new) else source_tag end,
      token=null,expires_at=null,atomic_started=false,available_at=clock_timestamp()
    where input_id=old.id and kind='ingest';
  end if;
  select structures into cache from public.mymodel_structure_patterns
    where user_id=old.user_id for update;
  if not found then return coalesce(new,old); end if;
  ambiguous := at_time is null or src.input_id is null or exists (
    select from public.emotions e left join recovery_model.effects j
      on j.input_id=e.id and j.kind='ingest'
    where e.user_id=old.user_id and e.id<>old.id
      and coalesce(j.requested_at,e.created_at at time zone 'UTC')=at_time
  );
  review := not visibility_only and tg_op='UPDATE';
  for part in select key,value from jsonb_each(cache) loop
    kept := '[]'::jsonb;
    changed := false;
    matches := 0;
    if jsonb_typeof(part.value->'triggers') is distinct from 'array' then
      review := true;
      cache := cache-part.key;
      continue;
    end if;
    for item in select value from jsonb_array_elements(part.value->'triggers') loop
      begin
        stamp := (item->>'ts')::timestamptz;
        wall_time := (item->>'ts')::timestamp;
      exception when invalid_datetime_format or datetime_field_overflow or invalid_time_zone_displacement_value then
        stamp := null; wall_time := null;
      end;
      if at_time is null or stamp is null or stamp=at_time or
         (src.input_id is null and wall_time=old.created_at) then
        matches := matches+1;
        changed := true;
        -- Old rows can retain only the local wall time, while their excerpts
        -- still have the original offset. Never use an instant alone to
        -- authorize a less private setting for an unidentifiable excerpt.
        unresolved := ambiguous or stamp is null or exists (
          select from public.emotions e where e.user_id=old.user_id and e.id<>old.id
            and e.created_at=wall_time and not exists (
              select from recovery_model.effects j where j.input_id=e.id
                and j.kind='ingest' and j.requested_at is not null)
        );
        if unresolved or matches>1 then review := true; end if;
        if not visibility_only then continue; end if;
        item := item || jsonb_build_object('is_secret',
          new.is_secret or unresolved);
      end if;
      kept := kept || jsonb_build_array(item);
    end loop;
    if not visibility_only and (part.value#>>'{stats,count}') is distinct from
           jsonb_array_length(part.value->'triggers')::text then
      -- The affected source could have rolled out of the retained tail.
      review := true;
      cache := cache-part.key;
    elsif changed and visibility_only then
      if matches>1 and not new.is_secret then
        -- Multiple legacy entries cannot safely be made public by timestamp.
        kept := part.value->'triggers';
      end if;
      cache := jsonb_set(cache,array[part.key,'triggers'],kept);
    elsif changed and kept='[]'::jsonb then
      cache := cache-part.key;
    elsif changed then
      -- Reproduce the reducer's running average, including absent intensity.
      n := 0; avg_score := 0; avg_intensity := 0;
      for item in select value from jsonb_array_elements(kept) loop
        avg_score := (avg_score*n+(item->>'score')::float8)/(n+1);
        if item->>'intensity' is not null then
          avg_intensity := (avg_intensity*n+(item->>'intensity')::float8)/(n+1);
        end if;
        n := n+1;
      end loop;
      cache := jsonb_set(cache,array[part.key],part.value || jsonb_build_object(
        'triggers',kept,'last_updated',kept->-1->>'ts','stats',jsonb_build_object(
          'count',n,'avg_score',avg_score,'avg_intensity',avg_intensity)));
    end if;
  end loop;
  update public.mymodel_structure_patterns set structures=cache, updated_at=clock_timestamp()
    where user_id=old.user_id and structures is distinct from cache;
  if review and exists(select from auth.users where id=old.user_id) then
    insert into recovery_model.pattern_rebuild values(old.user_id) on conflict do nothing;
  end if;
  return coalesce(new,old);
end $$;
-- BEFORE DELETE keeps original_time available even with cascading deletes.
create trigger fixture_refresh_patterns before update or delete on public.emotions
  for each row execute function recovery_model.pattern_source_changed();
revoke all on function recovery_model.pattern_source_changed(),recovery_model.reject_legacy_patterns()
  from public,anon,authenticated,service_role;
commit;
