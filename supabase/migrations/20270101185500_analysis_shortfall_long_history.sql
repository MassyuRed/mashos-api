-- A later withdrawal of the last decision can close a long history.
-- The completed job, current consent and full snapshot guard remain mandatory.
do $long_history$
declare
  fn constant regprocedure := 'public.analysis_map_shortfall_current(uuid)'::regprocedure;
  original text := pg_get_functiondef(fn);
  old_clause constant text := $before$jsonb_array_length(snap->'members') between 2 and 8 and snap->>'guard'=saved$before$;
  new_clause constant text := $after$jsonb_array_length(snap->'members') >= 2 and snap->>'guard'=saved$after$;
begin
  if strpos(original, old_clause) = 0 then
    raise exception 'analysis_map_shortfall_previous_definition_changed';
  end if;
  execute replace(original, old_clause, new_clause);
end;
$long_history$;
