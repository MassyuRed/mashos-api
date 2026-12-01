begin;

-- A rejected current reading is private provenance. Monthly artifacts and
-- their projections are immutable and keep their ordinary read contract.
create table analysis_history_internal.disproven_retained_map (
  user_id uuid not null references auth.users(id) on delete cascade,
  prior_id uuid not null references public.analysis_observed_artifacts(id) on delete cascade,
  source_guard text not null check (source_guard ~ '^analysis-db-cumulative-v1:[0-9a-f]{64}$'),
  source_refs uuid[] not null check (cardinality(source_refs) > 0),
  primary key(user_id,prior_id)
);
alter table analysis_history_internal.disproven_retained_map enable row level security;
revoke all on analysis_history_internal.disproven_retained_map from public,anon,authenticated,service_role;

create function public.analysis_cumulative_mark_prior_disproven(p_user_id uuid,p_guard text,p_prior_id uuid,p_source_refs jsonb)
returns boolean language plpgsql volatile security definer set search_path='' as $$
declare snap jsonb; refs uuid[]; members jsonb; proof_guard text;
begin
  if current_setting('transaction_isolation') <> 'read committed' then
    raise sqlstate '40001' using message='analysis_isolation_unavailable'; end if;
  perform 1 from auth.users where id=p_user_id for update nowait;
  if not found then return false; end if;
  lock table public.emotions,public.profiles,public.emlis_input_threads,public.emlis_thread_events,
    public.deep_insight_questions,public.analysis_map_interpretation_corrections
    in share mode nowait;
  snap:=public.analysis_cumulative_source_snapshot(p_user_id);
  if snap->>'guard' is distinct from p_guard or snap->>'tier' is distinct from 'plus'
      or public.analysis_cumulative_current_id(p_user_id,p_guard) is not null
      or not exists(select 1 from public.analysis_observed_artifacts a
        where a.id=p_prior_id and a.user_id=p_user_id and a.source_profile='cumulative.v1'
          and public.analysis_cumulative_has_accepted_reading(a.safe_projection,a.private_evidence)) then
    return false; end if;
  if jsonb_typeof(p_source_refs) is distinct from 'array' then return false; end if;
  select array_agg((value#>>'{original,id}')::uuid order by ord),jsonb_agg(value order by ord)
    into refs,members from jsonb_array_elements(snap->'members') with ordinality as m(value,ord)
    where p_source_refs ? (value#>>'{original,id}');
  if refs is null or cardinality(refs)<>jsonb_array_length(p_source_refs) then return false; end if;
  proof_guard:=public.analysis_cumulative_material_guard(p_user_id,jsonb_set(snap,'{members}',members));

  insert into analysis_history_internal.disproven_retained_map(user_id,prior_id,source_guard,source_refs)
    values(p_user_id,p_prior_id,proof_guard,refs)
    on conflict(user_id,prior_id) do update set
      source_guard=excluded.source_guard,source_refs=excluded.source_refs;
  return true;
exception when lock_not_available or deadlock_detected then
  raise sqlstate '40001' using message='analysis_source_busy';
end;
$$;
revoke all on function public.analysis_cumulative_mark_prior_disproven(uuid,text,uuid,jsonb)
  from public,anon,authenticated,service_role;
grant execute on function public.analysis_cumulative_mark_prior_disproven(uuid,text,uuid,jsonb) to service_role;

create function public.analysis_cumulative_retained_map_disproven(p_user_id uuid,p_prior_id uuid,p_snapshot jsonb)
returns boolean language plpgsql stable security definer set search_path='' as $$
declare prior analysis_history_internal.disproven_retained_map%rowtype; members jsonb;
begin
  select * into prior from analysis_history_internal.disproven_retained_map
    where user_id=p_user_id and prior_id=p_prior_id;
  if not found then return false; end if;
  if p_snapshot->>'guard'=prior.source_guard then return true; end if;
  -- An unrelated append preserves the decision. An edit, removal or
  -- replacement in its source cohort requires another source check.
  select jsonb_agg(value order by ord) into members
    from jsonb_array_elements(p_snapshot->'members') with ordinality as m(value,ord)
    where (value#>>'{original,id}')::uuid=any(prior.source_refs);
  return coalesce(jsonb_array_length(members)=cardinality(prior.source_refs)
    and public.analysis_cumulative_material_guard(p_user_id,jsonb_set(p_snapshot,'{members}',members))
      =prior.source_guard,false);
end;
$$;
revoke all on function public.analysis_cumulative_retained_map_disproven(uuid,uuid,jsonb)
  from public,anon,authenticated,service_role;
grant execute on function public.analysis_cumulative_retained_map_disproven(uuid,uuid,jsonb) to service_role;

-- The same retained read also supplies private continuity proof to the writer.
-- Mark the result; the current API checks the flag before displaying it.
do $retention$
declare
  retained_sql text := pg_get_functiondef(
    'public.analysis_cumulative_retained_read(uuid,boolean,boolean)'::regprocedure);
  suffix constant text := $suffix$'subscription_tier',tier,'matched',prior.id is not null,'history_limit',history_limit);$suffix$;
begin
  if strpos(retained_sql,suffix)=0 then
    raise exception 'analysis_disproven_retained_map_precondition'; end if;
  execute replace(retained_sql,suffix,rtrim(suffix,';') || $flag$
    || case when prior.id is not null and tier='plus'
      and public.analysis_cumulative_retained_map_disproven(p_user_id,prior.id,snap)
      then '{"prior_disproven":true}'::jsonb else '{}'::jsonb end;$flag$);
end;
$retention$;

commit;
