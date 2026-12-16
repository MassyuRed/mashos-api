-- Disposable, single-session PGlite experiment ONLY. Not a migration.
-- All inputs in this empty fixture are eligible synthetic Free submissions.
-- A session token simulates the lease token a real RPC would need to carry.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires the disposable recovery test fixture';
  end if;
end $$;

create schema recovery_model;
create table recovery_model.jobs (
  input_id uuid primary key references public.emotions(id) on delete cascade,
  state text not null default 'queued' check (state in ('queued','leased','admitted','call_started','done')),
  token uuid,
  expires_at timestamptz
);

-- Only older empty unit fixtures require this scaffolding.
do $unit$
begin
  if to_regclass('pg_temp.offline_existing_schema') is null then
    create function recovery_model.enqueue() returns trigger language plpgsql as $enqueue$
    begin
      insert into recovery_model.jobs(input_id) values (new.id);
      return new;
    end $enqueue$;
    create trigger fixture_enqueue after insert on public.emotions
      for each row execute function recovery_model.enqueue();
  end if;
end $unit$;

-- An expired lease is safe to reclaim only BEFORE thread admission.
-- A thread with an incomplete attempt needs separate reconciliation.
create function recovery_model.claim(input uuid) returns uuid language sql as $$
  update recovery_model.jobs as j
     set state='leased', token=gen_random_uuid(), expires_at=clock_timestamp()+interval '1 minute'
   where j.input_id=input
     and (j.state='queued' or (j.state='leased' and j.expires_at<=clock_timestamp()))
  returning token
$$;

grant usage on schema recovery_model to service_role;
grant select, update on recovery_model.jobs to service_role;

-- Fence the real Q3 insert. Moving to 'call_started' and 'done' shares the
-- transaction of the corresponding real event. Never reassign after dispatch.
create function recovery_model.guard() returns trigger language plpgsql as $$
declare
  owner_token uuid := current_setting('recovery_model.token',true)::uuid;
  source_id uuid;
begin
  if tg_table_name='emlis_input_threads' then
    update recovery_model.jobs set state='admitted'
      where input_id=new.original_emotion_id and token=owner_token
        and state='leased' and expires_at>clock_timestamp();
  else
    select original_emotion_id into source_id from public.emlis_input_threads where id=new.thread_id;
    if new.payload->>'stage'='NATURAL_REPLY_CALL_STARTED' then
      update recovery_model.jobs set state='call_started'
        where input_id=source_id and token=owner_token
          and state='admitted' and expires_at>clock_timestamp();
    elsif new.kind='OBSERVATION' then
      update recovery_model.jobs set state='done'
        where input_id=source_id and token=owner_token and state='call_started';
    else
      return new;
    end if;
  end if;
  if not found then raise exception 'Unowned or duplicate transition' using errcode='P9901'; end if;
  return new;
end $$;
create trigger fixture_fence before insert on public.emlis_input_threads
  for each row execute function recovery_model.guard();
create trigger fixture_event before insert on public.emlis_thread_events
  for each row execute function recovery_model.guard();
commit;
