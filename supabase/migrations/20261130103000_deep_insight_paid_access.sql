-- Preserve owner history and notification preferences across plan changes.
begin;

create function public.deep_insight_has_paid_plan(p_user_id uuid)
returns boolean language sql stable security invoker set search_path='' as $$
  select exists(select 1 from public.profiles p
    where p.id=p_user_id and p.subscription_tier in ('plus','premium'));
$$;

-- Hold the entitlement row through any synchronous write or notification claim.
create function public.deep_insight_lock_paid_plan(p_user_id uuid)
returns boolean language plpgsql volatile security invoker set search_path='' as $$
begin
  perform 1 from public.profiles p where p.id=p_user_id
    and p.subscription_tier in ('plus','premium') for share;
  return found;
end;
$$;

revoke all on function public.deep_insight_has_paid_plan(uuid), public.deep_insight_lock_paid_plan(uuid)
  from public,anon,authenticated;
grant execute on function public.deep_insight_has_paid_plan(uuid), public.deep_insight_lock_paid_plan(uuid)
  to service_role;

create or replace function public.deep_insight_state(p_user_id uuid)
returns jsonb language sql stable security invoker set search_path='' as $$
  select case when public.deep_insight_has_paid_plan(p_user_id) then
    public.deep_insight_state_at(p_user_id,statement_timestamp()) || jsonb_build_object(
      'theme_notification_enabled',public.deep_insight_theme_notification_read(p_user_id)->'enabled')
  else jsonb_build_object(
    'day',(statement_timestamp() at time zone 'Asia/Tokyo')::date,
    'can_use_theme',false,'can_use_records',false,'theme',null,'records',null,
    'theme_available_today',false,'record_available_today',false,
    'theme_next_available_at',null,'theme_notification_enabled',false,'history','[]'::jsonb)
  end;
$$;

create or replace function public.deep_insight_question_by_id(p_user_id uuid,p_question_id uuid)
returns jsonb language plpgsql stable security invoker set search_path='' as $$
declare
  question jsonb;
begin
  if not public.deep_insight_has_paid_plan(p_user_id) then
    raise sqlstate '42501' using message='deep_insight_paid_plan_required';
  end if;
  select public.deep_insight_question_payload(q) into question
  from public.deep_insight_questions q
  where q.user_id=p_user_id and q.id=p_question_id;
  if not found then
    raise sqlstate 'P0002' using message='deep_insight_question_unavailable';
  end if;
  return question;
end;
$$;

create or replace function public.deep_insight_issue(p_user_id uuid,p_day date,p_lane text,p_theme text,
  p_question_text text,p_question_key text,p_text_key text,p_material_guard text)
returns jsonb language plpgsql volatile security invoker set search_path='' as $$
declare
  state jsonb;
  current_question jsonb;
  saved public.deep_insight_questions;
  material_guard text;
  issue_time timestamptz;
begin
  if p_lane is null or p_lane not in ('records','theme') or p_day is null then
    raise sqlstate '22023' using message='deep_insight_request_invalid';
  end if;
  -- Recheck eligibility against the latest owner rows after any competing issue.
  perform pg_advisory_xact_lock(hashtextextended('deep-insight:' || p_user_id::text,0));
  if not public.deep_insight_lock_paid_plan(p_user_id) then
    raise sqlstate '42501' using message='deep_insight_paid_plan_required';
  end if;
  state := public.deep_insight_state_at(p_user_id,clock_timestamp());
  current_question := state->p_lane;
  if current_question <> 'null'::jsonb then
    return jsonb_build_object('status','existing','question',current_question)
      || case when p_lane='theme'
        then jsonb_build_object('theme_next_available_at',state->'theme_next_available_at') else '{}'::jsonb end;
  end if;
  if p_lane='records' and not (state->>'can_use_records')::boolean then
    raise sqlstate '42501' using message='deep_insight_records_locked';
  end if;
  if not (state->>(case when p_lane='records' then 'record_available_today' else 'theme_available_today' end))::boolean then
    return jsonb_build_object('status','daily_limit','question',null);
  end if;
  if p_day is distinct from (state->>'day')::date then
    return jsonb_build_object('status','no_question','question',null);
  end if;
  -- The deployed pre-transition API supplies its original unprefixed guard.
  -- A guard from the theme-only reader is checked without loading personal material.
  if p_lane='theme' and p_material_guard like 'deep-insight-theme-v1:%' then
    material_guard := public.deep_insight_theme_candidate_context(p_user_id,p_theme)->>'guard';
  else
    material_guard := encode(sha256(convert_to(public.deep_insight_material(p_user_id)::text,'UTF8')),'hex');
  end if;
  if p_material_guard is distinct from material_guard then
    return jsonb_build_object('status','no_question','question',null);
  end if;
  issue_time := clock_timestamp();
  if p_day is distinct from (issue_time at time zone 'Asia/Tokyo')::date then
    return jsonb_build_object('status','no_question','question',null);
  end if;
  insert into public.deep_insight_questions(user_id,lane,theme,question_text,issued_on,issued_at,question_key,text_key)
  values(p_user_id,p_lane,p_theme,p_question_text,p_day,issue_time,p_question_key,p_text_key)
  on conflict do nothing returning * into saved;
  if not found then
    return jsonb_build_object('status','no_question','question',null);
  end if;
  if p_lane='theme' then
    state := public.deep_insight_state_at(p_user_id,saved.issued_at);
    return jsonb_build_object('status','issued','question',public.deep_insight_question_payload(saved),
      'theme_next_available_at',state->'theme_next_available_at');
  end if;
  return jsonb_build_object('status','issued','question',public.deep_insight_question_payload(saved));
end;
$$;

create or replace function public.deep_insight_answer(p_user_id uuid,p_question_id uuid,p_answer_text text)
returns jsonb language plpgsql volatile security definer set search_path='' as $$
declare q public.deep_insight_questions;
begin
  if p_answer_text is null or char_length(p_answer_text)>2000 or p_answer_text !~ '[^[:space:]]' then
    raise sqlstate '22023' using message='deep_insight_answer_required';
  end if;
  perform 1 from auth.users where id=p_user_id for update;
  if not found then raise sqlstate 'P0002' using message='deep_insight_question_unavailable'; end if;
  if not public.deep_insight_lock_paid_plan(p_user_id) then
    raise sqlstate '42501' using message='deep_insight_paid_plan_required';
  end if;
  select * into q from public.deep_insight_questions where user_id=p_user_id and id=p_question_id for update;
  if not found then raise sqlstate 'P0002' using message='deep_insight_question_unavailable'; end if;
  if q.answer_text is not null then
    if q.answer_text <> p_answer_text then
      raise sqlstate '23505' using message='deep_insight_answer_conflict';
    end if;
    return jsonb_build_object('question',public.deep_insight_question_payload(q),'inserted',false);
  end if;
  update public.deep_insight_questions set answer_text=p_answer_text,answered_at=clock_timestamp()
  where id=q.id returning * into q;
  return jsonb_build_object('question',public.deep_insight_question_payload(q),'inserted',true);
end;
$$;

create or replace function public.deep_insight_theme_notification_write(p_user_id uuid,p_enabled boolean)
returns jsonb language plpgsql volatile security invoker set search_path='' as $$
begin
  if p_user_id is null or p_enabled is null then
    raise sqlstate '22023' using message='deep_insight_theme_notification_invalid';
  end if;
  perform pg_advisory_xact_lock(hashtextextended('deep-insight:' || p_user_id::text,0));
  if not public.deep_insight_lock_paid_plan(p_user_id) then
    raise sqlstate '42501' using message='deep_insight_paid_plan_required';
  end if;
  insert into public.deep_insight_theme_notification_settings(user_id,enabled)
  values(p_user_id,p_enabled)
  on conflict(user_id) do update set enabled=excluded.enabled;
  return jsonb_build_object('enabled',p_enabled);
end;
$$;

create or replace function public.deep_insight_theme_notification_can_send(p_user_id uuid,p_question_id uuid)
returns jsonb language plpgsql volatile security invoker set search_path='' as $$
declare
  checked_at timestamptz;
  available_at timestamptz;
  delivery_token text;
begin
  if p_user_id is null or p_question_id is null then
    return jsonb_build_object('eligible',false);
  end if;
  perform pg_advisory_xact_lock(hashtextextended('deep-insight:' || p_user_id::text,0));
  if not public.deep_insight_lock_paid_plan(p_user_id) then
    return jsonb_build_object('eligible',false);
  end if;
  checked_at:=clock_timestamp();
  select q.issued_at+public.deep_insight_theme_cooldown(p.subscription_tier) into available_at
  from public.deep_insight_questions q
  join public.profiles p on p.id=q.user_id
  join public.deep_insight_theme_notification_settings pref on pref.user_id=p.id
  where q.id=p_question_id and q.user_id=p_user_id and q.lane='theme'
    and q.theme_ready_push_started_at is null and pref.enabled and p.push_enabled is true
    and nullif(btrim(p.push_token),'') is not null
    and p.push_deep_insight_token_sha256=encode(sha256(convert_to(btrim(p.push_token),'UTF8')),'hex')
    and q.id=(
      select latest.id from public.deep_insight_questions latest
      where latest.user_id=p_user_id and latest.lane='theme'
      order by latest.issued_at desc,latest.id limit 1
    );
  if available_at is null then
    return jsonb_build_object('eligible',false);
  end if;
  if available_at>checked_at then
    return jsonb_build_object('eligible',false,'defer_until',available_at);
  end if;
  update public.deep_insight_questions q set theme_ready_push_started_at=checked_at
    from public.profiles p
    where q.id=p_question_id and q.user_id=p_user_id and q.theme_ready_push_started_at is null
      and p.id=q.user_id and p.push_enabled is true and nullif(btrim(p.push_token),'') is not null
      and p.push_deep_insight_token_sha256=encode(sha256(convert_to(btrim(p.push_token),'UTF8')),'hex')
    returning btrim(p.push_token) into delivery_token;
  if not found then
    return jsonb_build_object('eligible',false);
  end if;
  return jsonb_build_object('eligible',true,'token',delivery_token);
end;
$$;

create or replace function public.deep_insight_theme_notification_enqueue_due(p_limit integer default 50)
returns jsonb language sql volatile security invoker set search_path='' as $$
  with due as (
    select latest.id,p.id as user_id,j.job_key as prior_job_key,j.status as prior_status,
      j.updated_at as prior_updated_at,j.finished_at as prior_finished_at
    from public.deep_insight_theme_notification_settings pref
    join public.profiles p on p.id=pref.user_id
    cross join lateral (
      select q.id,q.issued_at,q.theme_ready_push_started_at
      from public.deep_insight_questions q where q.user_id=p.id and q.lane='theme'
      order by q.issued_at desc,q.id limit 1
    ) latest
    left join public.astor_jobs j on j.job_key='deep_insight_theme_ready:'||latest.id::text
    where p.subscription_tier in ('plus','premium') and pref.enabled and p.push_enabled is true and nullif(btrim(p.push_token),'') is not null
      and p.push_deep_insight_token_sha256=encode(sha256(convert_to(btrim(p.push_token),'UTF8')),'hex')
      and latest.theme_ready_push_started_at is null
      and latest.issued_at+public.deep_insight_theme_cooldown(p.subscription_tier)<=statement_timestamp()
      and (j.job_key is null or (
        j.job_type='send_fcm_push_v1' and j.user_id=p.id
        and (j.status='done' or (j.status='queued' and j.run_after>statement_timestamp()))
      ))
    order by latest.issued_at,latest.id
    limit least(greatest(coalesce(p_limit,50),1),100)
  ), queued as (
    insert into public.astor_jobs as job(job_key,job_type,user_id,payload,priority,run_after)
    select 'deep_insight_theme_ready:'||id::text,'send_fcm_push_v1',user_id,
      jsonb_build_object('schema_version','fcm.push.job.v1','recipient_mode','user_ids',
        'recipient_user_ids',jsonb_build_array(user_id),'exclude_user_ids','[]'::jsonb,
        'actor_user_id',user_id,'event_type','deep_insight_theme_ready','title','Emlis',
        'body','「わたしを知る問い」で新しいテーマの問いを受け取れます',
        'data',jsonb_build_object('type','deep_insight_theme_ready','target','deep_insight',
          'user_id',user_id,'question_id',id)),5,statement_timestamp()
    from due on conflict(job_key) do update set
      run_after=excluded.run_after,updated_at=statement_timestamp(),status='queued',
      payload=case when job.status='done' then excluded.payload else job.payload end,
      worker_id=case when job.status='done' then null else job.worker_id end,
      started_at=case when job.status='done' then null else job.started_at end,
      finished_at=case when job.status='done' then null else job.finished_at end,
      attempts=case when job.status='done' then 0 else job.attempts end
    where job.job_type=excluded.job_type and job.user_id=excluded.user_id
      and ((job.status='queued' and job.run_after>excluded.run_after)
        or (job.status='done' and exists (
          select 1 from due old where old.prior_job_key=excluded.job_key and old.prior_status='done'
            and old.prior_updated_at is not distinct from job.updated_at
            and old.prior_finished_at is not distinct from job.finished_at
        )))
    returning 1
  )
  select jsonb_build_object('queued',count(*)) from queued;
$$;

commit;
