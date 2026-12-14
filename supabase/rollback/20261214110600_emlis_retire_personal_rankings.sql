-- Manual rollback only. Run in one transaction as postgres before bringing back an old worker.
-- CREATE FUNCTION (without replacement) prevents overwriting a new definition.
-- No application rows are changed. Preserve the original search paths and grants.
BEGIN;
SET LOCAL lock_timeout = '2s';
SET LOCAL statement_timeout = '15s';

CREATE FUNCTION public.rank_input_count(p_range text, p_limit integer DEFAULT 30)
 RETURNS TABLE(rank integer, user_id uuid, input_count integer)
 LANGUAGE sql
 STABLE
 SET search_path TO 'pg_catalog'
AS $function$
with params as (
  select
    case
      when p_range in ('year','年') then null::timestamptz
      when p_range in ('day','日') then (date_trunc('day', now() at time zone 'Asia/Tokyo') at time zone 'Asia/Tokyo')
      when p_range in ('week','週') then ((date_trunc('day', now() at time zone 'Asia/Tokyo') - interval '6 days') at time zone 'Asia/Tokyo')
      when p_range in ('month','月') then ((date_trunc('day', now() at time zone 'Asia/Tokyo') - interval '29 days') at time zone 'Asia/Tokyo')
      else ((date_trunc('day', now() at time zone 'Asia/Tokyo') - interval '6 days') at time zone 'Asia/Tokyo')
    end as since_ts
),
totals as (
  select
    t.user_id,
    t.input_count::int as input_count
  from public.user_input_totals(
    null,
    (select since_ts from params)
  ) t
),
visible as (
  select t.*
  from totals t
  left join public.account_visibility_settings s
    on s.user_id = t.user_id
  where coalesce(s.is_ranking_visible, true) = true
)
select
  rank() over (order by v.input_count desc) as rank,
  v.user_id,
  v.input_count
from visible v
order by v.input_count desc, v.user_id asc
limit greatest(coalesce(p_limit, 30), 1);
$function$;
REVOKE EXECUTE ON FUNCTION public.rank_input_count(text, integer) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.rank_input_count(text, integer) TO PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION public.rank_input_count_v2(p_range text, p_limit integer)
 RETURNS TABLE(rank integer, user_id uuid, input_count integer, value integer, display_name text, is_private_account boolean)
 LANGUAGE sql
 STABLE
 SET search_path TO 'pg_catalog'
AS $function$
  with params as (
    select
      least(greatest(coalesce(p_limit, 30), 1), 100) as lim,
      greatest(least(greatest(coalesce(p_limit, 30), 1), 100), 300) as prefetch
  ),
  base as (
    select * from public.rank_input_count(p_range, (select prefetch from params))
  ),
  joined as (
    select
      b.rank,
      b.user_id,
      b.input_count,
      b.input_count as value,
      p.display_name,
      coalesce(v.is_private_account, false) as is_private_account,
      coalesce(v.is_ranking_visible, true) as is_ranking_visible
    from base b
    left join public.profiles p
      on p.id = b.user_id
    left join public.account_visibility_settings v
      on v.user_id = b.user_id
  )
  select
    j.rank,
    j.user_id,
    j.input_count,
    j.value,
    j.display_name,
    j.is_private_account
  from joined j
  where j.is_ranking_visible is true
  order by j.rank asc, j.user_id asc
  limit (select lim from params);
$function$;
REVOKE EXECUTE ON FUNCTION public.rank_input_count_v2(text, integer) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.rank_input_count_v2(text, integer) TO PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION public.rank_input_length(p_range text, p_limit integer DEFAULT 30)
 RETURNS TABLE(rank integer, user_id uuid, total_chars integer)
 LANGUAGE sql
 STABLE
 SET search_path TO 'pg_catalog'
AS $function$
with params as (
  select
    case
      when p_range in ('year','年') then null::timestamptz
      when p_range in ('day','日') then (date_trunc('day', now() at time zone 'Asia/Tokyo') at time zone 'Asia/Tokyo')
      when p_range in ('week','週') then ((date_trunc('day', now() at time zone 'Asia/Tokyo') - interval '6 days') at time zone 'Asia/Tokyo')
      when p_range in ('month','月') then ((date_trunc('day', now() at time zone 'Asia/Tokyo') - interval '29 days') at time zone 'Asia/Tokyo')
      else ((date_trunc('day', now() at time zone 'Asia/Tokyo') - interval '6 days') at time zone 'Asia/Tokyo')
    end as since_ts
),
totals as (
  select
    t.user_id,
    t.input_chars::int as total_chars
  from public.user_input_totals(
    null,
    (select since_ts from params)
  ) t
),
visible as (
  select t.*
  from totals t
  left join public.account_visibility_settings s
    on s.user_id = t.user_id
  where coalesce(s.is_ranking_visible, true) = true
)
select
  rank() over (order by v.total_chars desc) as rank,
  v.user_id,
  v.total_chars
from visible v
order by v.total_chars desc, v.user_id asc
limit greatest(coalesce(p_limit, 30), 1);
$function$;
REVOKE EXECUTE ON FUNCTION public.rank_input_length(text, integer) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.rank_input_length(text, integer) TO PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION public.rank_input_length_v2(p_range text, p_limit integer)
 RETURNS TABLE(rank integer, user_id uuid, total_chars integer, value integer, display_name text, is_private_account boolean)
 LANGUAGE sql
 STABLE
 SET search_path TO 'pg_catalog'
AS $function$
  with params as (
    select
      least(greatest(coalesce(p_limit, 30), 1), 100) as lim,
      greatest(least(greatest(coalesce(p_limit, 30), 1), 100), 300) as prefetch
  ),
  base as (
    select * from public.rank_input_length(p_range, (select prefetch from params))
  ),
  joined as (
    select
      b.rank,
      b.user_id,
      b.total_chars,
      b.total_chars as value,
      p.display_name,
      coalesce(v.is_private_account, false) as is_private_account,
      coalesce(v.is_ranking_visible, true) as is_ranking_visible
    from base b
    left join public.profiles p
      on p.id = b.user_id
    left join public.account_visibility_settings v
      on v.user_id = b.user_id
  )
  select
    j.rank,
    j.user_id,
    j.total_chars,
    j.value,
    j.display_name,
    j.is_private_account
  from joined j
  where j.is_ranking_visible is true
  order by j.rank asc, j.user_id asc
  limit (select lim from params);
$function$;
REVOKE EXECUTE ON FUNCTION public.rank_input_length_v2(text, integer) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.rank_input_length_v2(text, integer) TO PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION public.rank_login_streak(p_range text, p_limit integer DEFAULT 30)
 RETURNS TABLE(rank integer, user_id uuid, streak_days integer, last_login_date date)
 LANGUAGE sql
 STABLE
 SET search_path TO 'pg_catalog'
AS $function$
  with params as (
    select
      case
        when p_range in ('day','日') then (now() at time zone 'Asia/Tokyo')::date
        when p_range in ('week','週') then ((now() at time zone 'Asia/Tokyo')::date - 6)
        when p_range in ('month','月') then ((now() at time zone 'Asia/Tokyo')::date - 29)
        else null::date
      end as since_date,
      greatest(1, least(coalesce(p_limit, 30), 100))::int as lim
  ),
  last as (
    select user_id, max(login_date) as last_date
    from public.user_login_days
    group by user_id
  ),
  eligible as (
    select l.user_id, l.last_date
    from last l
    cross join params p
    where p.since_date is null or l.last_date >= p.since_date
  ),
  ordered as (
    select
      d.user_id,
      d.login_date,
      e.last_date,
      row_number() over (
        partition by d.user_id
        order by d.login_date desc
      ) as rn
    from public.user_login_days d
    join eligible e on e.user_id = d.user_id
  ),
  flags as (
    select
      user_id,
      last_date,
      rn,
      case
        when login_date = (last_date - ((rn - 1)::int)) then 1 else 0
      end as ok
    from ordered
  ),
  agg as (
    select
      user_id,
      last_date,
      min(case when ok = 0 then rn end) as first_break_rn,
      max(rn) as max_rn
    from flags
    group by user_id, last_date
  ),
  streak as (
    select
      user_id,
      last_date as last_login_date,
      case
        when first_break_rn is null then max_rn
        else (first_break_rn - 1)
      end::int as streak_days
    from agg
  ),
  ranked as (
    select
      rank() over (
        order by streak_days desc
      )::int as rank,
      user_id,
      streak_days,
      last_login_date
    from streak
  )
  select
    r.rank,
    r.user_id,
    r.streak_days,
    r.last_login_date
  from ranked r
  cross join params p
  order by
    r.rank asc,
    r.last_login_date desc,
    r.user_id asc
  limit (select lim from params);
$function$;
REVOKE EXECUTE ON FUNCTION public.rank_login_streak(text, integer) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.rank_login_streak(text, integer) TO PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION public.rank_mymodel_discoveries(p_range text, p_limit integer)
 RETURNS TABLE(rank integer, user_id uuid, discovery_count integer)
 LANGUAGE sql
 STABLE SECURITY DEFINER
 SET search_path TO 'pg_catalog'
AS $function$
with canon as (
  select
    case
      when coalesce(p_range, '') in ('日') then 'day'
      when coalesce(p_range, '') in ('週') then 'week'
      when coalesce(p_range, '') in ('月') then 'month'
      when coalesce(p_range, '') in ('年') then 'year'
      else lower(nullif(trim(coalesce(p_range, 'week')), ''))
    end as r,
    greatest(1, least(coalesce(p_limit, 30), 100)) as lim
),
since as (
  select
    r,
    lim,
    case r
      when 'year' then null::timestamptz
      when 'day' then (date_trunc('day', now() at time zone 'Asia/Tokyo') at time zone 'Asia/Tokyo')
      when 'week' then ((date_trunc('day', now() at time zone 'Asia/Tokyo') - interval '6 days') at time zone 'Asia/Tokyo')
      when 'month' then ((date_trunc('day', now() at time zone 'Asia/Tokyo') - interval '29 days') at time zone 'Asia/Tokyo')
      else ((date_trunc('day', now() at time zone 'Asia/Tokyo') - interval '6 days') at time zone 'Asia/Tokyo')
    end as since_ts
  from canon
),
agg as (
  select
    d.target_user_id as user_id,
    count(*)::int as discovery_count
  from public.mymodel_qna_discovery_logs d
  cross join since s
  where d.target_user_id is not null
    and d.viewer_user_id is not null
    and d.target_user_id <> d.viewer_user_id
    and (s.since_ts is null or d.created_at >= s.since_ts)
  group by d.target_user_id
),
ranked as (
  select
    rank() over (order by discovery_count desc)::int as rank,
    user_id,
    discovery_count
  from agg
)
select
  r.rank,
  r.user_id,
  r.discovery_count
from ranked r
cross join since s
order by
  r.rank asc,
  r.discovery_count desc,
  r.user_id asc
limit (select lim from canon);
$function$;
REVOKE EXECUTE ON FUNCTION public.rank_mymodel_discoveries(text, integer) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.rank_mymodel_discoveries(text, integer) TO service_role;

CREATE FUNCTION public.rank_mymodel_resonances(p_range text, p_limit integer DEFAULT 30)
 RETURNS TABLE(rank integer, user_id uuid, resonance_count bigint)
 LANGUAGE sql
 STABLE
 SET search_path TO 'pg_catalog'
AS $function$
  with params as (
    select
      case
        when p_range in ('day','日') then
          (date_trunc('day', now() at time zone 'Asia/Tokyo') at time zone 'Asia/Tokyo')
        when p_range in ('week','週') then
          ((date_trunc('day', now() at time zone 'Asia/Tokyo') - interval '6 days') at time zone 'Asia/Tokyo')
        when p_range in ('month','月') then
          ((date_trunc('day', now() at time zone 'Asia/Tokyo') - interval '29 days') at time zone 'Asia/Tokyo')
        else
          null::timestamptz
      end as since_ts,
      greatest(1, least(coalesce(p_limit, 30), 100))::integer as lim
  ),
  agg as (
    select
      l.target_user_id as user_id,
      count(*)::bigint as resonance_count
    from public.mymodel_qna_resonance_logs l
    cross join params p
    where (p.since_ts is null or l.created_at >= p.since_ts)
    group by l.target_user_id
  ),
  ranked as (
    select
      rank() over (order by a.resonance_count desc)::int as rank,
      a.user_id,
      a.resonance_count
    from agg a
  )
  select
    r.rank,
    r.user_id,
    r.resonance_count
  from ranked r
  cross join params p
  order by
    r.rank asc,
    r.resonance_count desc,
    r.user_id asc
  limit (select lim from params);
$function$;
REVOKE EXECUTE ON FUNCTION public.rank_mymodel_resonances(text, integer) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.rank_mymodel_resonances(text, integer) TO PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION public.rank_mymodel_used(p_range text DEFAULT 'week'::text, p_limit integer DEFAULT 30)
 RETURNS TABLE(user_id uuid, used_count bigint, rank integer)
 LANGUAGE sql
 STABLE
 SET search_path TO 'pg_catalog'
AS $function$
with bounds as (
  select public.ranking_range_start(p_range) as start_at
),
base as (
  select
    m.created_at,
    coalesce(
      to_jsonb(m)->>'viewed_user_id',
      to_jsonb(m)->>'target_user_id',
      to_jsonb(m)->>'model_owner_user_id',
      to_jsonb(m)->>'owner_user_id',
      to_jsonb(m)->>'mymodel_user_id',
      to_jsonb(m)->>'user_id'
    ) as raw_user_id
  from public.model_view_logs m
  join bounds b on true
  where m.created_at >= b.start_at
),
normalized as (
  select
    case
      when raw_user_id ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
      then raw_user_id::uuid
      else null
    end as user_id,
    created_at
  from base
),
agg as (
  select
    user_id,
    count(*)::bigint as used_count,
    max(created_at) as last_used_at
  from normalized
  where user_id is not null
  group by user_id
),
ranked as (
  select
    a.user_id,
    a.used_count,
    rank() over (order by a.used_count desc)::int as rank,
    a.last_used_at
  from agg a
)
select
  r.user_id,
  r.used_count,
  r.rank
from ranked r
order by
  r.rank asc,
  r.used_count desc,
  r.last_used_at desc,
  r.user_id asc
limit p_limit;
$function$;
REVOKE EXECUTE ON FUNCTION public.rank_mymodel_used(text, integer) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.rank_mymodel_used(text, integer) TO PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION public.rank_mymodel_used_v2(p_range text, p_limit integer)
 RETURNS TABLE(rank integer, user_id uuid, used_count integer, value integer, display_name text, is_private_account boolean)
 LANGUAGE sql
 STABLE
 SET search_path TO 'pg_catalog'
AS $function$
  with params as (
    select least(greatest(coalesce(p_limit, 30), 1), 100) as lim
  ),
  base as (
    select * from public.rank_mymodel_used(p_range, (select lim from params))
  ),
  joined as (
    select
      b.rank,
      b.user_id,
      b.used_count,
      b.used_count as value,
      p.display_name,
      coalesce(v.is_private_account, false) as is_private_account,
      coalesce(v.is_ranking_visible, true) as is_ranking_visible
    from base b
    left join public.profiles p
      on p.id = b.user_id
    left join public.account_visibility_settings v
      on v.user_id = b.user_id
  )
  select
    j.rank,
    j.user_id,
    j.used_count,
    j.value,
    j.display_name,
    j.is_private_account
  from joined j
  where j.is_ranking_visible is true
  order by j.rank asc, j.user_id asc
  limit (select lim from params);
$function$;
REVOKE EXECUTE ON FUNCTION public.rank_mymodel_used_v2(text, integer) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.rank_mymodel_used_v2(text, integer) TO PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION public.rank_mymodel_views(p_range text, p_limit integer DEFAULT 30)
 RETURNS TABLE(rank integer, user_id uuid, view_count bigint)
 LANGUAGE sql
 STABLE
 SET search_path TO 'pg_catalog'
AS $function$
  with params as (
    select
      case
        when p_range in ('day','日') then
          (date_trunc('day', now() at time zone 'Asia/Tokyo') at time zone 'Asia/Tokyo')
        when p_range in ('week','週') then
          ((date_trunc('day', now() at time zone 'Asia/Tokyo') - interval '6 days') at time zone 'Asia/Tokyo')
        when p_range in ('month','月') then
          ((date_trunc('day', now() at time zone 'Asia/Tokyo') - interval '29 days') at time zone 'Asia/Tokyo')
        else
          null::timestamptz
      end as since_ts,
      greatest(1, least(coalesce(p_limit, 30), 100))::integer as lim
  ),
  agg as (
    select
      l.target_user_id as user_id,
      count(*)::bigint as view_count
    from public.mymodel_qna_view_logs l
    cross join params p
    where (p.since_ts is null or l.created_at >= p.since_ts)
    group by l.target_user_id
  ),
  ranked as (
    select
      row_number() over (order by a.view_count desc, a.user_id::text asc) as rank,
      a.user_id,
      a.view_count
    from agg a
  )
  select r.rank, r.user_id, r.view_count
  from ranked r
  cross join params p
  order by r.rank asc
  limit (select lim from params);
$function$;
REVOKE EXECUTE ON FUNCTION public.rank_mymodel_views(text, integer) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.rank_mymodel_views(text, integer) TO PUBLIC, anon, authenticated, service_role;

COMMIT;
