-- Continue the same paid, owner-scoped history already displayed by state.
begin;

create function public.deep_insight_history_page(
  p_user_id uuid,p_limit integer,p_after_issued_on date default null,
  p_after_issued_at timestamptz default null,p_after_id uuid default null
)
returns jsonb language plpgsql stable security invoker set search_path='' as $$
declare result jsonb;
begin
  if not public.deep_insight_has_paid_plan(p_user_id) then
    raise sqlstate '42501' using message='deep_insight_paid_plan_required';
  end if;
  if p_limit is null or p_limit not between 1 and 40
     or num_nonnulls(p_after_issued_on,p_after_issued_at,p_after_id) not in (0,3) then
    raise sqlstate '22023' using message='deep_insight_request_invalid';
  end if;
  with latest_theme as (
    select q.id,q.issued_at+public.deep_insight_theme_cooldown(p.subscription_tier) as next_available_at
    from public.deep_insight_questions q join public.profiles p on p.id=q.user_id
    where q.user_id=p_user_id and q.lane='theme'
    order by q.issued_at desc,q.id limit 1
  ), candidates as (
    select q.*
    from public.deep_insight_questions q
    where q.user_id=p_user_id
      and (q.answer_text is not null or (q.lane='theme' and q.id is distinct from (
        select id from latest_theme where next_available_at>statement_timestamp()
      )))
      and q.issued_on<=coalesce(p_after_issued_on,'infinity'::date)
      and (p_after_issued_on is null or q.issued_on<p_after_issued_on
        or (q.issued_on=p_after_issued_on and (q.issued_at<p_after_issued_at
          or (q.issued_at=p_after_issued_at and q.id>p_after_id))))
    order by q.issued_on desc,q.issued_at desc,q.id
    limit p_limit+1
  ), page as (
    select q.*
    from candidates q order by q.issued_on desc,q.issued_at desc,q.id limit p_limit
  )
  select jsonb_build_object(
    'can_use_records',exists(select 1 from public.profiles p where p.id=p_user_id and p.subscription_tier='premium'),
    'items',coalesce((select jsonb_agg(public.deep_insight_question_payload(q)
      order by q.issued_on desc,q.issued_at desc,q.id) from page q),'[]'::jsonb),
    'next_position',case when (select count(*) from candidates)>p_limit then (
      select jsonb_build_object('issued_on',q.issued_on,'issued_at',q.issued_at,'id',q.id)
      from page q order by q.issued_on,q.issued_at,q.id desc limit 1
    ) else null end
  ) into result;
  return result;
end;
$$;
revoke all on function public.deep_insight_history_page(uuid,integer,date,timestamptz,uuid)
  from public,anon,authenticated;
grant execute on function public.deep_insight_history_page(uuid,integer,date,timestamptz,uuid)
  to service_role;

create or replace function public.deep_insight_state(p_user_id uuid)
returns jsonb language plpgsql stable security invoker set search_path='' as $$
declare result jsonb; last_question public.deep_insight_questions; remaining jsonb;
begin
  if not public.deep_insight_has_paid_plan(p_user_id) then
    return jsonb_build_object(
      'day',(statement_timestamp() at time zone 'Asia/Tokyo')::date,
      'can_use_theme',false,'can_use_records',false,'theme',null,'records',null,
      'theme_available_today',false,'record_available_today',false,
      'theme_next_available_at',null,'theme_notification_enabled',false,'history','[]'::jsonb);
  end if;
  result := public.deep_insight_state_at(p_user_id,statement_timestamp()) || jsonb_build_object(
    'theme_notification_enabled',public.deep_insight_theme_notification_read(p_user_id)->'enabled');
  if jsonb_array_length(result->'history')=40 then
    select q.* into last_question
    from public.deep_insight_questions q
    where q.user_id=p_user_id and q.id=(result->'history'->(-1)->>'id')::uuid;
    if found then
      remaining := public.deep_insight_history_page(
        p_user_id,1,last_question.issued_on,last_question.issued_at,last_question.id);
      if jsonb_array_length(remaining->'items')>0 then
        result := result || jsonb_build_object('history_next_position',jsonb_build_object(
          'issued_on',last_question.issued_on,'issued_at',last_question.issued_at,'id',last_question.id));
      end if;
    end if;
  end if;
  return result;
end;
$$;

commit;
