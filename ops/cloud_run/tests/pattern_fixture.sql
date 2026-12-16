-- Existing structure storage, recreated only on the empty local fixture.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires a disposable fixture';
  end if;
end $$;
create table public.mymodel_structure_patterns(
  user_id uuid primary key references auth.users(id) on delete cascade,
  structures jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now()
);
alter table public.mymodel_structure_patterns enable row level security;
grant select,insert,update,delete on public.mymodel_structure_patterns to service_role;
commit;
