begin;

-- Freeze existing owner-bound artifacts at the JST month boundary. The
-- monthly job needs neither a list of active users nor anyone's source input.
create function public.analysis_cumulative_capture_saved_month(p_user_id uuid default null)
returns integer language plpgsql volatile security definer set search_path='' as $$
declare
  local_now timestamp := statement_timestamp() at time zone 'Asia/Tokyo';
  month_key date := date_trunc('month',local_now)::date;
  cutoff timestamptz := month_key::timestamp at time zone 'Asia/Tokyo';
  captured integer;
begin
  if p_user_id is null and extract(day from local_now) <> 1 then
    return 0;
  end if;

  -- Use the same owner-before-artifact lock order as ordinary map writes.
  with owners as materialized (
    select u.id from auth.users u join public.profiles p on p.id=u.id
    where p.subscription_tier in ('plus','premium')
      and (p_user_id is null or u.id=p_user_id)
      and not exists(select 1 from public.analysis_cumulative_months m
        where m.user_id=u.id and m.snapshot_month=month_key)
    order by u.id for key share of u
  )
  insert into public.analysis_cumulative_months(user_id,snapshot_month,artifact_id)
  select o.id,month_key,saved.id from owners o cross join lateral (
    select a.id from public.analysis_observed_artifacts a
    where a.user_id=o.id and a.source_profile='cumulative.v1' and a.report_type='latest'
      and a.generated_at<cutoff and a.period_end<=cutoff
      and public.analysis_cumulative_has_accepted_reading(a.safe_projection,a.private_evidence)
    order by a.generated_at desc,a.id desc limit 1 for key share of a
  ) saved
  on conflict(user_id,snapshot_month) do nothing;
  get diagnostics captured = row_count;
  return captured;
end;
$$;

revoke all on function public.analysis_cumulative_capture_saved_month(uuid)
  from public,anon,authenticated,service_role;
grant execute on function public.analysis_cumulative_capture_saved_month(uuid) to service_role;

-- Freeze any prior accepted version before normal pruning. If nothing was
-- saved at the boundary, a later first map belongs only to the current slot.
do $capture$
declare
  commit_sql text := pg_get_functiondef(
    'public.analysis_cumulative_commit(uuid,text,text,jsonb,jsonb,text,timestamptz,timestamptz,uuid,boolean)'::regprocedure);
  capture_start integer := strpos(commit_sql,
    '  month_key:=date_trunc(''month'',statement_timestamp() at time zone ''Asia/Tokyo'')::date;');
  pruning_start integer := strpos(commit_sql, '  -- Keep ordinary pruning');
begin
  if capture_start=0 or pruning_start<=capture_start
      or strpos(commit_sql,'declare snap jsonb; rid uuid; month_key date;')=0 then
    raise exception 'analysis_saved_month_capture_precondition';
  end if;
  commit_sql := overlay(commit_sql placing
    '  perform public.analysis_cumulative_capture_saved_month(p_user_id);' || E'\n'
    from capture_start for pruning_start-capture_start);
  execute replace(commit_sql, 'declare snap jsonb; rid uuid; month_key date;', 'declare snap jsonb; rid uuid;');
end;
$capture$;

commit;
