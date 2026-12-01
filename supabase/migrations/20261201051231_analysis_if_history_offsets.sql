-- Keep the existing owner, tier, source and page-size checks on saved history.
do $migration$
declare
  target regprocedure := 'public.analysis_if_artifacts_read(uuid,text,uuid,integer,integer,text,text,text)'::regprocedure;
  definition text := pg_catalog.pg_get_functiondef(target);
  original text := 'p_offset not between 0 and 10000';
begin
  if length(definition)-length(replace(definition, original, '')) <> length(original) then
    raise exception 'Unexpected pagination guard in %', target;
  end if;
  execute replace(definition, original, 'p_offset < 0');
end;
$migration$;
