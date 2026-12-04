begin;

-- The existing marker is bound to the owner's material, independent of plan.
-- Premium must honor it when the same earlier version is returned as retained.
do $retained_map$
declare
  retained_sql text := pg_get_functiondef(
    'public.analysis_cumulative_retained_read(uuid,boolean,boolean)'::regprocedure);
  previous_gate constant text := $gate$when prior.id is not null and tier='plus'
      and public.analysis_cumulative_retained_map_disproven(p_user_id,prior.id,snap)$gate$;
  paid_gate constant text := $gate$when prior.id is not null and tier in ('plus','premium')
      and public.analysis_cumulative_retained_map_disproven(p_user_id,prior.id,snap)$gate$;
begin
  if strpos(retained_sql, previous_gate) = 0 then
    raise exception 'analysis_disproven_retained_map_paid_precondition';
  end if;
  execute replace(retained_sql, previous_gate, paid_gate);
end;
$retained_map$;

commit;
