-- Short-lived outcome for the exact consent and input used by a completed job.
-- No diary data or source identity crosses this read boundary.
create function public.analysis_map_shortfall_current(p_user_id uuid)
returns boolean language plpgsql stable security invoker set search_path='' as $$
declare
  saved text;
  snap jsonb;
begin
  select j.payload->>'analysis_shortfall_v1' into saved
    from public.astor_jobs j
    where j.job_key = 'myprofile_latest_refresh:' || p_user_id::text
      and j.job_type = 'myprofile_latest_refresh_v1' and j.user_id = p_user_id
      and j.status = 'done' and j.last_error is null and j.finished_at is not null
      and j.payload ? 'analysis_shortfall_v1'
      and emlis_health_consent.receipt_matches(p_user_id,j.health_consent_version,j.health_consent_revision);
  if saved is null or saved !~ '^analysis-db-cumulative-v1:[0-9a-f]{64}$' then
    return false;
  end if;
  snap := public.analysis_cumulative_source_snapshot(p_user_id);
  return coalesce(snap->>'tier' in ('plus','premium')
    and jsonb_array_length(snap->'members')=2 and snap->>'guard'=saved,false);
end;
$$;
revoke all on function public.analysis_map_shortfall_current(uuid) from public,anon,authenticated;
grant execute on function public.analysis_map_shortfall_current(uuid) to service_role;
