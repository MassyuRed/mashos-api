-- Isolated Q3 fixture only, after atomic_save.sql. No raw diary copy or destination list.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires the disposable recovery test fixture';
  end if;
end $$;

create table recovery_model.effects (
  input_id uuid references public.emotions(id) on delete cascade,
  kind text check(kind in ('map','notify','ingest','snapshot','ranking','account','global')),
  state text not null default 'pending'
    check(state in ('pending','leased','started','queued','processed','skipped','inspect')),
  token uuid,
  enqueue_time timestamptz not null default statement_timestamp(),
  available_at timestamptz not null default statement_timestamp(),
  expires_at timestamptz,
  attempts int not null default 0,
  source_tag bytea not null,
  requested_at timestamptz not null,
  original_time text,
  atomic_started boolean not null default false,
  primary key(input_id,kind)
);
create index fixture_effect_order on recovery_model.effects(available_at,input_id)
  where state in ('pending','leased','started');
create table recovery_model.unplanned (
  input_id uuid primary key references public.emotions(id) on delete cascade,
  source_tag bytea not null,
  requested_at timestamptz not null,
  original_time text,
  notify boolean not null,
  deadline timestamptz not null default clock_timestamp()+interval '5 minutes'
);
revoke all on recovery_model.effects,recovery_model.unplanned from public,anon,authenticated;
grant select,insert,update on recovery_model.effects to service_role;
grant select,insert,delete on recovery_model.unplanned to service_role;

create function recovery_model.effect_tag(e public.emotions)
returns bytea language sql stable security invoker set search_path='' as $$
  select sha256(convert_to((to_jsonb(e)-'flower')::text,'UTF8'))
$$;

create function recovery_model.plan_effects(e public.emotions,notify boolean,
  requested timestamptz default null,original_time text default null)
returns void language plpgsql security invoker set search_path='' as $$
declare
  tag bytea := recovery_model.effect_tag(e);
begin
  insert into recovery_model.effects(input_id,kind,source_tag,requested_at,original_time)
    select e.id,k,tag,coalesce(requested,e.created_at at time zone 'UTC'),
      case when k='ingest' then original_time end
      from unnest(array['map','notify','ingest','snapshot','ranking','account','global']) k
    where k<>'notify' or (notify is true and exists(
      select 1 from jsonb_array_elements(e.emotion_details::jsonb) item
      where jsonb_typeof(item)='object' and btrim(item->>'type') in ('喜び','悲しみ','怒り','不安','平穏')));
end $$;

-- A failed plan has no externally started work. Restore the entire set only
-- if the input still matches, and only from a failed registration record.
create function recovery_model.repair_effects(p_user_id uuid,p_input_id uuid)
returns boolean language plpgsql security invoker set search_path='' as $$
declare
  e public.emotions;
  fault recovery_model.unplanned;
begin
  select * into e from public.emotions where id=p_input_id and user_id=p_user_id for update;
  if not found then return false; end if;
  delete from recovery_model.unplanned where input_id=p_input_id returning * into fault;
  if not found or fault.deadline<=clock_timestamp()
    or fault.source_tag is distinct from recovery_model.effect_tag(e)
    or exists(select from recovery_model.effects where input_id=p_input_id) then return false; end if;
  perform recovery_model.plan_effects(e,fault.notify,fault.requested_at,fault.original_time);
  return true;
end $$;

-- Legacy non-transactional effects stay fenced on timeout. New effects can
-- only be reclaimed when their writes and acknowledgement share one transaction.
create function public.emlis_effect_take()
returns jsonb language plpgsql security invoker set search_path='' as $$
declare
  item recovery_model.effects;
begin
  select * into item from recovery_model.effects j
    where (j.state='pending' and j.available_at<=clock_timestamp())
      or (j.state in ('leased','started') and j.expires_at<=clock_timestamp())
    order by j.available_at,j.input_id,
      array_position(array['map','notify','ingest','snapshot','ranking','account','global'],j.kind)
    limit 1 for update skip locked;
  if not found then return null; end if;
  if item.attempts>=3 or (item.state='started' and item.kind in ('notify','ingest')
        and not item.atomic_started)
    or (item.kind='notify' and item.enqueue_time+interval '5 minutes'<=clock_timestamp()) then
    update recovery_model.effects set state='inspect',token=null,expires_at=null
      where input_id=item.input_id and kind=item.kind;
    return null;
  end if;
  update recovery_model.effects set state='leased',atomic_started=false,token=gen_random_uuid(),attempts=attempts+1,
    expires_at=clock_timestamp()+interval '30 seconds'
    where input_id=item.input_id and kind=item.kind returning * into item;
  return jsonb_build_object('p_input_id',item.input_id,'p_kind',item.kind,'p_token',item.token);
end $$;

-- The parent is always locked first. Leases disclose no text. Only the
-- existing structure matcher consumes memo, and only in the ingest branch.
create function public.emlis_effect_begin(p_input_id uuid,p_kind text,p_token uuid)
returns jsonb language plpgsql security invoker set search_path='' as $$
declare
  e public.emotions;
  item recovery_model.effects;
  payload jsonb;
begin
  select * into e from public.emotions where id=p_input_id for share;
  if not found then return null; end if;
  if p_kind='ingest' then
    perform 1 from public.profiles where id=e.user_id for update;
    if not found then return null; end if;
    if exists(select from recovery_model.effects j join public.emotions src on src.id=j.input_id
       where j.kind='ingest' and j.state='started' and src.user_id=e.user_id) then
      -- Overlapping work for the same account is not a failed attempt.
      update recovery_model.effects set state='pending', attempts=greatest(0,attempts-1),
        available_at=clock_timestamp()+interval '2 seconds', token=null, expires_at=null
        where input_id=p_input_id and kind=p_kind and token=p_token and state='leased'
          and expires_at>clock_timestamp();
      return null;
    end if;
  end if;
  select * into item from recovery_model.effects where input_id=p_input_id and kind=p_kind
    and token=p_token and state='leased' and expires_at>clock_timestamp() for update;
  if not found then return null; end if;
  if item.source_tag is distinct from recovery_model.effect_tag(e)
      or (item.kind='notify' and item.enqueue_time+interval '5 minutes'<=clock_timestamp()) then
    update recovery_model.effects set state='inspect',token=null,expires_at=null
      where input_id=p_input_id and kind=p_kind;
    return null;
  end if;
  update recovery_model.effects set state='started',expires_at=clock_timestamp()+interval '5 minutes'
    where input_id=p_input_id and kind=p_kind;
  payload := jsonb_build_object('user_id',e.user_id,'created_at',
    to_char(item.requested_at at time zone 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'));
  if item.kind='ingest' then
    payload := payload || jsonb_build_object('memo',e.memo,'is_secret',e.is_secret,
      'avg_strength',e.emotion_strength_avg,'emotion_details',e.emotion_details);
  elsif item.kind='notify' then
    payload := payload || jsonb_build_object('emotion_details',(
      select coalesce(jsonb_agg(jsonb_build_object('type',v->>'type','strength',v->>'strength')
        order by ord),'[]'::jsonb)
      from jsonb_array_elements(e.emotion_details::jsonb) with ordinality x(v,ord)
      where v->>'type' in ('喜び','悲しみ','怒り','不安','平穏')
        and v->>'strength' in ('weak','medium','strong')));
  end if;
  return payload;
end $$;

-- The older worker must never be handed an expired transactional claim
-- as if it were a confirmed write. Only this new entry point opts into
-- replay-safe DB writes. It does not deliver anything to a device.
create function public.emlis_effect_begin_atomic(p_input_id uuid,p_kind text,p_token uuid)
returns jsonb language plpgsql security invoker set search_path='' as $$
declare
  payload jsonb;
  original text;
begin
  if p_kind not in ('notify','ingest') or p_kind is null then return null; end if;
  payload := public.emlis_effect_begin(p_input_id,p_kind,p_token);
  if payload is null then return null; end if;
  update recovery_model.effects set atomic_started=true,
      expires_at=clock_timestamp()+interval '60 seconds'
    where input_id=p_input_id and kind=p_kind and token=p_token and state='started'
    returning original_time into original;
  if not found then raise exception 'Missing atomic claim'; end if;
  -- Structure triggers are matched by the precise input timestamp string
  -- when the legacy privacy setting changes. Preserve .123Z vs .123000Z.
  if p_kind='ingest' and original is not null then
    payload := payload || jsonb_build_object('created_at',original);
  end if;
  return payload;
end $$;
revoke all on function public.emlis_effect_begin_atomic(uuid,text,uuid) from public,anon,authenticated;
grant execute on function public.emlis_effect_begin_atomic(uuid,text,uuid) to service_role;

create function public.emlis_effect_finish(p_input_id uuid,p_kind text,p_token uuid,p_outcome text)
returns boolean language plpgsql security invoker set search_path='' as $$
begin
  if p_outcome is null or p_outcome not in ('queued','skipped','processed','retry','inspect')
    or (p_outcome='processed' and p_kind<>'ingest')
    or (p_outcome='queued' and p_kind='ingest')
    or (p_outcome='retry' and p_kind<>'notify') then return false; end if;
  update recovery_model.effects set
    state=case when p_outcome='retry' then case when attempts<3 then 'pending' else 'inspect' end
               else p_outcome end,
    available_at=clock_timestamp()+interval '10 seconds',expires_at=null,token=null
    where input_id=p_input_id and kind=p_kind and token=p_token and state='started'
      and expires_at>clock_timestamp();
  return found;
end $$;

revoke all on function recovery_model.plan_effects(public.emotions,boolean,timestamptz,text),
  recovery_model.effect_tag(public.emotions),recovery_model.repair_effects(uuid,uuid),
  public.emlis_effect_take(),public.emlis_effect_begin(uuid,text,uuid),
  public.emlis_effect_finish(uuid,text,uuid,text) from public,anon,authenticated;
grant execute on function recovery_model.plan_effects(public.emotions,boolean,timestamptz,text),
  recovery_model.effect_tag(public.emotions),recovery_model.repair_effects(uuid,uuid),
  public.emlis_effect_take(),public.emlis_effect_begin(uuid,text,uuid),
  public.emlis_effect_finish(uuid,text,uuid,text) to service_role;
commit;
