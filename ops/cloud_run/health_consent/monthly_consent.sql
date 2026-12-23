-- Local candidate only. Replaces the verified live body, preserving signature,
-- owner and execute privileges. Apply only after health-consent schema exists.
CREATE OR REPLACE FUNCTION public.analysis_cumulative_capture_saved_month(p_user_id uuid DEFAULT NULL::uuid)
 RETURNS integer
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
declare
  local_now timestamp := statement_timestamp() at time zone 'Asia/Tokyo';
  month_key date := date_trunc('month',local_now)::date;
  cutoff timestamptz := month_key::timestamp at time zone 'Asia/Tokyo';
  captured integer;
begin
  if p_user_id is null and extract(day from local_now) <> 1 then
    return 0;
  end if;

  -- Existing owner-before-artifact ordering retained. This is a statement-time
  -- filter: concurrent withdrawal can race this transaction. A downstream
  -- consent recheck remains required; this is not a serialization guarantee.
  with owners as materialized (
    select u.id from auth.users u join public.profiles p on p.id=u.id
    where p.subscription_tier in ('plus','premium')
      and (p_user_id is null or u.id=p_user_id)
      and (emlis_health_consent.server_status(u.id)->>'granted')::boolean is true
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
$function$;
