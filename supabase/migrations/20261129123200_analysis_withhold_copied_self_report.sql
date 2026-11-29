-- Reuse eligibility for current, history, detail, reuse, IF and notifications.
-- The prior writer always saved this recovery as one self_report and marked its roots.
create or replace function public.analysis_cumulative_has_accepted_reading(p_projection jsonb,p_evidence jsonb)
returns boolean language sql immutable security invoker set search_path='' as $$
  select case
    when p_projection->>'wire_kind'='watashi.map.v3' then
      not coalesce(p_projection#>'{overview,primary_structures}'='[]'::jsonb,false)
      and not (p_projection#>'{overview,primary_structures}' is null
        and coalesce(p_evidence#>'{graph,meaning_review,node_local_plan,plan,overview,primary_structures}'='[]'::jsonb,false))
      and not coalesce((p_projection#>>'{overview,primary_structures,0,scope}'='self_report'
        and p_projection#>'{overview,primary_structures,1}' is null
        and p_projection#>>'{overview,primary_structures,0,description}'
          ~ '^「.+」と記しています。[0-9]{1,2}月[0-9]{1,2}日に残した自己理解です。$'
        and jsonb_typeof(p_evidence#>'{graph,meaning_review,original_explicit_self_report_roots}')='array'),false)
    else true end;
$$;
