-- Empty synthetic database only. The fixture creates a HELD job in the
-- same transaction as each emotion. No job may be picked up until the
-- existing application explicitly requests its initial natural reply.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires the disposable recovery test fixture';
  end if;
end $$;

-- Only older empty unit fixtures require this scaffolding.
do $unit$
begin
  if to_regclass('pg_temp.offline_existing_schema') is null then
    -- The reference Q3 fixture grants only read/update on its emotions
    -- table. Exercise the INSERT under the role the server actually uses.
    grant insert on public.emotions to service_role;
  end if;
end $unit$;

grant insert(input_id) on recovery_model.jobs to service_role;

alter table recovery_model.jobs
  add column ready_at timestamptz,
  add column source_etag text,
  add column approved_tier text,
  add column attempts integer not null default 0;
create index fixture_dispatch_order on recovery_model.jobs (ready_at, input_id)
  where ready_at is not null and state in ('queued','leased','admitted');

create function public.emlis_initial_ready(p_user_id uuid, p_input_id uuid)
returns boolean language plpgsql security invoker set search_path='' as $$
declare
  parent public.emotions;
  tier text;
  tag text;
begin
  select * into parent from public.emotions where id=p_input_id and user_id=p_user_id for share;
  if not found then return false; end if;
  perform 1 from public.profiles where id=p_user_id for update;
  if not found then return false; end if;
  tier := public.subscription_effective_tier(p_user_id);
  if tier is null or tier not in ('free','plus','premium')
    or not public.emlis_parent_visible(parent.created_at,tier,clock_timestamp()) then
    return false;
  end if;
  tag := encode(sha256(convert_to(public.emlis_parent_source(parent)::text,'UTF8')),'hex');
  update recovery_model.jobs set ready_at=coalesce(ready_at,clock_timestamp()),
    source_etag=tag, approved_tier=tier
    where input_id=p_input_id and state='queued'
      and (ready_at is null or (source_etag=tag and approved_tier=tier));
  return found;
end $$;

-- The worker gets exactly one assignment. Do not read a diary into the
-- response or re-lease jobs with evidence of a provider call.
create function public.emlis_initial_take()
returns jsonb language plpgsql security invoker set search_path='' as $$
declare
  item record;
  acquired uuid;
begin
  select j.*,e.user_id, t.active_attempt_id, public.subscription_effective_tier(p.id) as tier,
      encode(sha256(convert_to(public.emlis_parent_source(e)::text,'UTF8')),'hex') as etag
    into item from recovery_model.jobs j
    join public.emotions e on e.id=j.input_id
    left join public.profiles p on p.id=e.user_id
    left join public.emlis_input_threads t on t.original_emotion_id=e.id
    where j.ready_at is not null and (j.state='queued' or
      (j.state in ('leased','admitted') and j.expires_at<=clock_timestamp()))
    order by j.ready_at,j.input_id limit 1;
  if not found then return null; end if;
  if item.attempts>=3 or item.source_etag is distinct from item.etag
    or item.approved_tier is distinct from item.tier
    or (item.state='admitted') is distinct from (item.active_attempt_id is not null) then
    update recovery_model.jobs set state='quarantined' where input_id=item.input_id
      and state=item.state and token is not distinct from item.token;
    return null;
  end if;
  if item.state='admitted' then
    -- Preserve lock order: parent, profile, thread, job. Never hold the
    -- queue lock first when entering the Q3 admission recovery routine.
    acquired := recovery_model.take_admitted(item.user_id,item.input_id,item.token,item.active_attempt_id);
  else
    acquired := recovery_model.claim(item.input_id);
  end if;
  if acquired is null then return null; end if;
  update recovery_model.jobs set attempts=attempts+1 where input_id=item.input_id and token=acquired;
  return jsonb_build_object('user_id',item.user_id,'input_id',item.input_id,
    'lease_token',acquired,'expected_attempt_id',item.active_attempt_id);
end $$;

revoke all on function public.emlis_initial_ready(uuid,uuid), public.emlis_initial_take()
  from public,anon,authenticated;
grant execute on function public.emlis_initial_ready(uuid,uuid), public.emlis_initial_take()
  to service_role;
commit;
