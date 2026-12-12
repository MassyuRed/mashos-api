begin;

-- The same comparison proof is used after an upgrade. Keep the owner,
-- source guard, accepted prior, locks and service-only execution checks.
do $paid_continuity$
declare
  fn constant regprocedure := 'public.analysis_cumulative_mark_prior_disproven(uuid,text,uuid,jsonb)'::regprocedure;
  original text := pg_get_functiondef(fn);
  previous_gate constant text := $gate$snap->>'tier' is distinct from 'plus'$gate$;
  paid_gate constant text := $gate$coalesce(snap->>'tier','') not in ('plus','premium')$gate$;
begin
  if strpos(original, previous_gate) = 0 then
    raise exception 'analysis_paid_comparison_continuity_precondition';
  end if;
  execute replace(original, previous_gate, paid_gate);
end;
$paid_continuity$;

commit;
