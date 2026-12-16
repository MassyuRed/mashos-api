-- Disposable PG17 only. The input write is the sole source of new work.
do $$ begin
  if current_database()<>'emlis_disposable_control'
     or current_setting('application_name')<>'emlis-resident-prepare'
     or to_regclass('pg_temp.refresh_init') is null then
    raise exception 'trial only';
  end if;
end $$;
create schema refresh;
revoke all on schema refresh from public;
create table refresh.trial(
  stamp text primary key, db_start timestamptz not null, released timestamptz, verified timestamptz
);
create table refresh.launch(
  phase text primary key, backend int not null, entered timestamptz not null default clock_timestamp(),
  started timestamptz, done timestamptz
);
create table refresh.queue(
  scenario text primary key check(scenario in ('edit','delete','secret')),
  owner_id uuid not null, version int not null default 1, dirty boolean not null default true,
  token uuid, worker text, backend int, ids jsonb,
  check ((token is null)=(worker is null) and (token is null)=(ids is null) and (token is null)=(backend is null))
);
create table refresh.inputs(
  scenario text references refresh.queue, id uuid, item jsonb not null, primary key(scenario,id),
  check (item->>'id' is not null and (item->>'id')::uuid=id and item->>'user_id' is not null)
);
create table refresh.results(
  scenario text references refresh.queue, period text check(period in ('daily','weekly','monthly')),
  version int not null, graph jsonb not null, snapshot jsonb, analysis jsonb,
  primary key(scenario,period), check ((snapshot is null)=(analysis is null))
);
create table refresh.downstream(
  scenario text, period text, version int not null, task jsonb not null,
  primary key(scenario,period), foreign key(scenario,period) references refresh.results on delete cascade
);
-- Keep proofs only, never former text or pending delivery instructions.
create table refresh.saves(
  scenario text references refresh.queue, version int, worker text not null,
  token uuid unique not null, digest text not null, versions jsonb not null,
  primary key(scenario,version)
);
create table refresh.rejected(
  scenario text primary key references refresh.queue, old_version int not null,
  latest int not null, existing_digest text not null
);
create function refresh.invalidate() returns trigger
language plpgsql security invoker set search_path='' as $$
declare k text; affected uuid;
begin
  if tg_op='UPDATE' then
    if new.scenario<>old.scenario or new.id<>old.id or
       new.item->>'user_id' is distinct from old.item->>'user_id' then
       raise exception 'immutable identity';
    end if;
    if new.item=old.item then return null; end if;
  end if;
  k:=case when tg_op='DELETE' then old.scenario else new.scenario end;
  affected:=case when tg_op='DELETE' then (old.item->>'user_id')::uuid else (new.item->>'user_id')::uuid end;
  if not exists(select 1 from refresh.queue where scenario=k and owner_id=affected) then
    return null;
  end if;
  update refresh.queue set version=version+1,dirty=true,worker=null,backend=null,token=null,ids=null
    where scenario=k;
  if not found then raise exception 'missing queue'; end if;
  delete from refresh.results where scenario=k;
  return null;
end $$;
create view refresh.visible as
  select r.scenario,r.period,r.version,r.graph,r.snapshot,r.analysis,d.task
  from refresh.results r join refresh.queue q using(scenario,version)
  left join refresh.downstream d using(scenario,period,version)
  where not q.dirty;
