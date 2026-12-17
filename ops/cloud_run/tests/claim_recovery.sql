-- Disposable PG17 trial only. One random request per logical take, before any work starts.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires the disposable recovery test fixture';
  end if;
end $$;

create table recovery_model.claim_receipts (
  request_id uuid primary key,
  process uuid not null,
  channel text not null check(channel in ('initial','effect')),
  first_pid integer not null default pg_backend_pid(),
  last_pid integer not null default pg_backend_pid(),
  input_id uuid, owner_id uuid, item text, token_hash bytea, deadline timestamptz,
  taken_at timestamptz not null default clock_timestamp(),
  resumed_at timestamptz, resumed integer not null default 0,
  check(resumed between 0 and 3),
  check((input_id is null and item is null and token_hash is null and owner_id is null and deadline is null)
     or (input_id is not null and owner_id is not null and item is not null and token_hash is not null
         and deadline is not null and (channel='initial')=(item='reply')))
);
revoke all on recovery_model.claim_receipts from public,anon,authenticated,service_role;
grant select,insert,update on recovery_model.claim_receipts to service_role;

create function recovery_model.take_once(p_request uuid,p_process uuid,p_channel text)
returns jsonb language plpgsql volatile security invoker set search_path='' as $$
declare
  r recovery_model.claim_receipts;
  e public.emotions;
  j recovery_model.jobs;
  f recovery_model.effects;
  assignment jsonb;
  target uuid;
  holder uuid;
  ticket uuid;
  expiry timestamptz;
  task_kind text;
begin
  if p_request is null or p_process is null or p_channel is null
     or p_channel not in ('initial','effect') or current_user<>'service_role' then
    raise exception 'Invalid trial scope' using errcode='P9901';
  end if;
  perform 1 from recovery_model.soak_worker where process=p_process and not replaced for share;
  if not found then raise exception 'Unknown worker' using errcode='P9901'; end if;

  -- This insert also waits for any unresolved transaction on this request.
  -- The subsequent statement takes a fresh snapshot after the wait.
  insert into recovery_model.claim_receipts(request_id,process,channel)
    values(p_request,p_process,p_channel) on conflict(request_id) do nothing;
  if found then
    if p_channel='initial' then
      assignment := public.emlis_initial_take();
      if assignment is null then return null; end if;
      target := (assignment->>'input_id')::uuid;
      task_kind := 'reply';
      ticket := (assignment->>'lease_token')::uuid;
      select expires_at into expiry from recovery_model.jobs
        where input_id=target and token=ticket and state='leased' and not handed_off and attempts=1;
    else
      assignment := public.emlis_effect_take();
      if assignment is null then return null; end if;
      target := (assignment->>'p_input_id')::uuid;
      task_kind := assignment->>'p_kind';
      ticket := (assignment->>'p_token')::uuid;
      select expires_at into expiry from recovery_model.effects where input_id=target and kind=task_kind
        and token=ticket and state='leased' and not atomic_started and attempts=1;
    end if;
    if expiry is null or expiry<=clock_timestamp() or task_kind not in
         ('reply','map','ingest','snapshot','account','ranking','global') then
      raise exception 'Unexpected trial lease' using errcode='P9901';
    end if;
    select user_id into holder from public.emotions where id=target;
    update recovery_model.claim_receipts set input_id=target,owner_id=holder,item=task_kind,
        token_hash=sha256(uuid_send(ticket)),deadline=expiry,taken_at=clock_timestamp()
      where request_id=p_request;
    return assignment;
  end if;

  select * into r from recovery_model.claim_receipts where request_id=p_request
      and process=p_process and channel=p_channel for update;
  if not found or r.resumed>=3 then
    raise exception 'Unknown or exhausted request' using errcode='P9901';
  end if;
  if r.input_id is null then return null; end if;
  select * into e from public.emotions where id=r.input_id and user_id=r.owner_id for share;
  if not found then raise exception 'Missing parent' using errcode='P9901'; end if;
  perform 1 from public.profiles where id=r.owner_id for update;
  if not found or public.subscription_effective_tier(r.owner_id) is distinct from 'free' then
    raise exception 'Changed trial plan' using errcode='P9901';
  end if;
  -- A stale response may still arrive. Rotate its token, preserving the
  -- assignment, original attempt count and original deadline.
  ticket := gen_random_uuid();
  if p_channel='initial' then
    perform 1 from public.emlis_input_threads where original_emotion_id=r.input_id for update;
    if found then raise exception 'Already admitted' using errcode='P9901'; end if;
    select * into j from recovery_model.jobs where input_id=r.input_id for update;
    if not found or j.state<>'leased' or j.attempts<>1 or j.handed_off or j.ready_at is null
       or j.approved_tier is distinct from 'free'
       or j.source_etag is distinct from encode(sha256(convert_to(public.emlis_parent_source(e)::text,'UTF8')),'hex')
       or sha256(uuid_send(j.token)) is distinct from r.token_hash
       or j.expires_at is distinct from r.deadline or r.deadline<=clock_timestamp() then
      raise exception 'Initial lease unavailable' using errcode='P9901';
    end if;
    update recovery_model.jobs set token=ticket where input_id=r.input_id;
    assignment := jsonb_build_object('input_id',r.input_id,'user_id',r.owner_id,
                                      'lease_token',ticket,'expected_attempt_id',null);
  else
    select * into f from recovery_model.effects where input_id=r.input_id and kind=r.item for update;
    if not found or f.state<>'leased' or f.attempts<>1 or f.atomic_started
       or f.source_tag is distinct from recovery_model.effect_tag(e)
       or sha256(uuid_send(f.token)) is distinct from r.token_hash
       or f.expires_at is distinct from r.deadline or r.deadline<=clock_timestamp() then
      raise exception 'Effect lease unavailable' using errcode='P9901';
    end if;
    update recovery_model.effects set token=ticket where input_id=r.input_id and kind=r.item;
    assignment := jsonb_build_object('p_input_id',r.input_id,'p_kind',r.item,'p_token',ticket);
  end if;
  update recovery_model.claim_receipts set token_hash=sha256(uuid_send(ticket)),
      resumed=resumed+1,resumed_at=clock_timestamp(),last_pid=pg_backend_pid()
    where request_id=p_request;
  return assignment;
end $$;
revoke all on function recovery_model.take_once(uuid,uuid,text) from public,anon,authenticated;
grant execute on function recovery_model.take_once(uuid,uuid,text) to service_role;
commit;
