-- Only a disposable PG17 projection of the existing monthly read contract.
-- No outbox, synthetic report family, push receipt or read cache is a report.
do $$
begin
  if current_database()<>'emlis_disposable_report'
      or current_setting('server_version_num')::int / 10000<>17
      or to_regnamespace('trial_reader') is not null then
    raise exception 'isolated map fixture required';
  end if;
end $$;
create schema trial_reader;
revoke all on schema trial_reader from public;
create table trial_reader.profiles(
    id uuid primary key, effective_tier text not null check(effective_tier in ('free','plus','premium')));
create table trial_reader.analysis_observed_artifacts(
    id uuid primary key, user_id uuid references trial_reader.profiles not null,
    source_profile text not null check(source_profile='cumulative.v1'),
    report_type text not null check(report_type='latest'),
    period_start timestamptz not null, period_end timestamptz not null,
    generated_at timestamptz not null, safe_projection jsonb not null,
    content_text text not null, private_evidence jsonb not null, unique(user_id,id));
create table trial_reader.analysis_cumulative_months(
    user_id uuid not null, snapshot_month date not null, artifact_id uuid not null,
    captured_at timestamptz not null, primary key(user_id,snapshot_month),
    foreign key(user_id,artifact_id) references trial_reader.analysis_observed_artifacts(user_id,id));

-- 20261129123200_analysis_withhold_copied_self_report.sql
create function trial_reader.accepted(p_projection jsonb,p_evidence jsonb) returns boolean
language sql immutable as $$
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

-- 20261201061302_analysis_capture_saved_map_month.sql. Fixed test clock.
create function trial_reader.capture(owner_id uuid, tick timestamptz) returns int language plpgsql as $$
declare
    month_key date := date_trunc('month',tick at time zone 'Asia/Tokyo')::date;
    cutoff timestamptz := month_key::timestamp at time zone 'Asia/Tokyo';
    n int;
begin
    insert into trial_reader.analysis_cumulative_months
    select p.id,month_key,saved.id,tick from trial_reader.profiles p cross join lateral (
        select a.id from trial_reader.analysis_observed_artifacts a where a.user_id=p.id
        and a.source_profile='cumulative.v1' and a.report_type='latest'
        and a.generated_at<cutoff and a.period_end<=cutoff
        and trial_reader.accepted(a.safe_projection,a.private_evidence)
        order by a.generated_at desc,a.id desc limit 1 for key share of a
    ) saved where p.id=owner_id and p.effective_tier in ('plus','premium')
    on conflict(user_id,snapshot_month) do nothing;
    get diagnostics n=row_count;
    return n;
end $$;

-- Monthly-only storage adapter for analysis_cumulative_read, based on
-- 20261127080000, 20261201050947 and 20261205113000. The real API checks the
-- effective plan, projection, owner credentials and renderer independently.
create function trial_reader.read_month(p_user_id uuid,p_id uuid,p_history boolean,p_limit integer,
    p_offset integer,p_month date,p_metadata_only boolean) returns jsonb language plpgsql stable as $$
declare tier text; items jsonb;
begin
    select effective_tier into strict tier from trial_reader.profiles where id=p_user_id;
    if (not p_history and p_month is null) or p_limit not between 1 and 200 or p_offset<0 then
        raise exception 'unsupported read'; end if;
    with page as (
        select a.*,m.snapshot_month,m.captured_at from trial_reader.analysis_cumulative_months m
        join trial_reader.analysis_observed_artifacts a on a.id=m.artifact_id and a.user_id=m.user_id
        where m.user_id=p_user_id and (p_id is null or a.id=p_id)
          and (p_month is null or m.snapshot_month=p_month)
          and trial_reader.accepted(a.safe_projection,a.private_evidence)
        order by m.snapshot_month desc,a.generated_at desc,a.id desc limit p_limit offset p_offset
    )
    select coalesce(jsonb_agg(jsonb_build_object('id',id,'report_type','monthly','report_mode','standard',
        'title','わたしマップ','period_start',period_start,'period_end',period_end,
        'generated_at',generated_at,'updated_at',generated_at,'snapshot_month',snapshot_month,
        'captured_at',captured_at,'source_profile',source_profile) ||
        case when p_metadata_only then '{}'::jsonb else jsonb_build_object('content_text',content_text,
        'content_json',jsonb_build_object('report_mode','standard','watashiMap',safe_projection,
        'map_context',private_evidence->'coverage')) end
        order by snapshot_month desc,generated_at desc,id desc),'[]'::jsonb) into items from page;
    return jsonb_build_object('items',items,'subscription_tier',tier,'matched',
        exists(select from trial_reader.analysis_observed_artifacts where user_id=p_user_id
               and source_profile='cumulative.v1' and id=p_id),'history_limit',null);
end $$;
revoke all on all functions in schema trial_reader from public;
