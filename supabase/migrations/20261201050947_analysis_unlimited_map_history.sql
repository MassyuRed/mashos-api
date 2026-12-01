begin;

-- Pagination remains explicit. The number of saved monthly snapshots a
-- permitted viewer can reach is independent of the current plan.
do $history$
declare
  list_sql text := pg_get_functiondef(
    'public.analysis_cumulative_read(uuid,uuid,boolean,integer,integer,date,boolean)'::regprocedure);
  retained_sql text := pg_get_functiondef(
    'public.analysis_cumulative_retained_read(uuid,boolean,boolean)'::regprocedure);
  plan_limit constant text := 'case tier when ''free'' then 2 when ''plus'' then 12 else null end';
  page_bound constant text := 'p_offset not between 0 and 10000';
begin
  if strpos(list_sql,plan_limit)=0 or strpos(retained_sql,plan_limit)=0
      or strpos(list_sql,page_bound)=0 then
    raise exception 'analysis_unlimited_map_history_precondition';
  end if;
  execute replace(replace(list_sql,plan_limit,'null'),page_bound,'p_offset < 0');
  execute replace(retained_sql,plan_limit,'null');
end;
$history$;

commit;
