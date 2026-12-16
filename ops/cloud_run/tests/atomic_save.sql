-- For this empty Q3 test fixture only. Switch off the historical experiment's
-- blanket enrollment. Ordinary inserts/imports and existing rows are untouched.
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
    drop trigger fixture_enqueue on public.emotions;
    -- Extra input columns omitted by the Q3 unit fixture. Not a production DDL.
    alter table public.emotions
      add column is_secret boolean not null default false,
      add column emotion_strength_avg real,
      add column flower jsonb;
  end if;
end $unit$;

-- Evidence only for newly approved submissions whose queue write failed.
-- A diary without evidence must never be picked up by a historical scan.
create table recovery_model.missed (
  input_id uuid primary key references public.emotions(id) on delete cascade,
  digest bytea not null,
  tier text not null check(tier in ('free','plus','premium')),
  deadline timestamptz not null default clock_timestamp()+interval '5 minutes'
);
revoke all on recovery_model.missed from public,anon,authenticated;
grant insert,select,delete on recovery_model.missed to service_role;

-- The ID is generated once by the trusted API. A lost response may prompt a
-- read of the same ID, never a second INSERT. Preserve the existing row shape.
create function public.emlis_saved_initial(p_user_id uuid,p_input_id uuid)
returns jsonb language sql stable security invoker set search_path='' as $$
  select jsonb_build_object('inserted',to_jsonb(e),
    'initial_queued',j.ready_at is not null and j.state<>'quarantined')
  from public.emotions e left join recovery_model.jobs j on j.input_id=e.id
  where e.user_id=p_user_id and e.id=p_input_id
$$;

create function public.emlis_save_with_initial(p_user_id uuid,p_input_id uuid,p_record jsonb)
returns jsonb language plpgsql security invoker set search_path='' set timezone='UTC' as $$
declare
  draft public.emotions;
  saved public.emotions;
  allowed boolean := false;
  effective text;
begin
  if p_user_id is null or p_input_id is null
    or jsonb_typeof(p_record) is distinct from 'object'
    or (p_record - array['emotions','memo','memo_action','category','emotion_details',
      'created_at','is_secret','emotion_strength_avg','receive_emlis_questions','notify_followers']) <> '{}'::jsonb
    or (p_record ? 'notify_followers' and jsonb_typeof(p_record->'notify_followers') is distinct from 'boolean')
    or jsonb_typeof(p_record->'is_secret') is distinct from 'boolean'
    or jsonb_typeof(p_record->'receive_emlis_questions') is distinct from 'boolean' then
    raise exception 'Invalid input envelope' using errcode='22023';
  end if;
  draft := jsonb_populate_record(null::public.emotions,p_record);
  if draft.created_at is null or coalesce(cardinality(draft.emotions),0)=0 then
    raise exception 'Invalid input record' using errcode='22023';
  end if;
  insert into public.emotions(id,user_id,created_at,emotions,memo,memo_action,category,
    emotion_details,emotion_strength_avg,is_secret,receive_emlis_questions)
    values(p_input_id,p_user_id,draft.created_at,draft.emotions,draft.memo,draft.memo_action,
      draft.category,draft.emotion_details,draft.emotion_strength_avg,draft.is_secret,
      draft.receive_emlis_questions) returning * into saved;

  -- No inference or external work in this transaction. Isolate failures of the
  -- derived job so an unavailable queue does not discard an otherwise valid diary.
  begin
    insert into recovery_model.jobs(input_id) values(saved.id);
    allowed := public.emlis_initial_ready(saved.user_id,saved.id);
    if not allowed then
      update recovery_model.jobs set state='quarantined' where input_id=saved.id;
    end if;
  exception when others then
    allowed := false;
    begin
      perform 1 from public.profiles where id=p_user_id for update;
      if found then
        effective := public.subscription_effective_tier(p_user_id);
        if effective in ('free','plus','premium') and
            public.emlis_parent_visible(saved.created_at,effective,clock_timestamp()) then
          insert into recovery_model.missed(input_id,digest,tier)
            values(saved.id,sha256(convert_to(to_jsonb(saved)::text,'UTF8')),effective);
        end if;
      end if;
    exception when others then
      -- The input still takes priority, even if evidence storage is unavailable.
      raise warning 'Initial registration and its recovery record unavailable';
    end;
  end;
  begin
    -- Keep the legacy diary column as-is. Downstream jobs previously received
    -- the original ISO instant, including its offset. No zone means UTC.
    perform recovery_model.plan_effects(saved,coalesce((p_record->>'notify_followers')::boolean,false),
      (p_record->>'created_at')::timestamptz,p_record->>'created_at');
  exception when others then
    begin
      insert into recovery_model.unplanned(input_id,source_tag,notify,requested_at,original_time)
        values(saved.id,recovery_model.effect_tag(saved),coalesce((p_record->>'notify_followers')::boolean,false),
               (p_record->>'created_at')::timestamptz,p_record->>'created_at');
    exception when others then
      raise warning 'Post-save work and its recovery record unavailable';
    end;
  end;
  return jsonb_build_object('inserted',to_jsonb(saved),'initial_queued',allowed);
end $$;

-- Explicit repair only. A mismatched or expired proof is retired, never
-- reused. Losing the RPC response is harmless: the first success consumes it.
create function recovery_model.repair(p_user_id uuid,p_input_id uuid)
returns boolean language plpgsql security invoker set search_path='' as $$
declare
  parent public.emotions;
  proof recovery_model.missed;
  allowed boolean;
begin
  select * into parent from public.emotions
    where id=p_input_id and user_id=p_user_id for update;
  if not found then return false; end if;
  perform 1 from public.profiles where id=p_user_id for update;
  if not found then return false; end if;
  delete from recovery_model.missed where input_id=p_input_id returning * into proof;
  if not found or proof.deadline<=clock_timestamp()
    or proof.digest is distinct from sha256(convert_to(to_jsonb(parent)::text,'UTF8'))
    or proof.tier is distinct from public.subscription_effective_tier(p_user_id)
    or exists(select from recovery_model.jobs where input_id=p_input_id)
    or exists(select from public.emlis_input_threads where original_emotion_id=p_input_id)
    then return false;
  end if;
  insert into recovery_model.jobs(input_id) values(p_input_id);
  allowed := public.emlis_initial_ready(p_user_id,p_input_id);
  if allowed is not true or
      not exists(select from recovery_model.jobs where input_id=p_input_id
        and approved_tier=proof.tier and ready_at is not null) then
    update recovery_model.jobs set state='quarantined' where input_id=p_input_id;
    return false;
  end if;
  return true;
end $$;
revoke all on function recovery_model.repair(uuid,uuid) from public,anon,authenticated;
grant execute on function recovery_model.repair(uuid,uuid) to service_role;

revoke all on function public.emlis_save_with_initial(uuid,uuid,jsonb),
  public.emlis_saved_initial(uuid,uuid) from public,anon,authenticated;
grant execute on function public.emlis_save_with_initial(uuid,uuid,jsonb),
  public.emlis_saved_initial(uuid,uuid) to service_role;
commit;
