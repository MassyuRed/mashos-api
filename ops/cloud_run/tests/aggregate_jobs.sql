-- Isolated fixture only. One ASTOR reservation and its per-input marker are
-- committed together. Never store a diary, lease, or service key in astor_jobs.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires the disposable recovery test fixture';
  end if;
end $$;

create function public.emlis_queue_aggregate(
  p_input_id uuid,p_kind text,p_token uuid,p_options jsonb
) returns boolean language plpgsql security invoker set search_path='' set timezone='UTC' as $$
declare
  e public.emotions;
  item recovery_model.effects;
  old_job public.astor_jobs;
  task_key text;
  task_type text;
  actor uuid;
  weight int := 18;
  delay int := (p_options->>'delay')::int;
  observed boolean := (p_options->>'observed')::boolean;
  zone_name text := p_options->>'timezone';
  bucket text;
  body jsonb;
  due timestamptz;
begin
  if p_kind is null or p_kind not in ('map','snapshot','ranking','account','global')
    or jsonb_typeof(p_options) is distinct from 'object'
    or delay is null or delay<0 or (p_kind in ('map','snapshot') and observed is null)
    then return false; end if;
  select * into e from public.emotions where id=p_input_id and user_id=(p_options->>'owner')::uuid for share;
  if not found or e.created_at is null then return false; end if;
  select * into item from recovery_model.effects
    where input_id=p_input_id and kind=p_kind and state='started'
      and token=p_token and expires_at>clock_timestamp() for update;
  if not found or item.source_tag is distinct from recovery_model.effect_tag(e) then return false; end if;

  actor := e.user_id;
  body := jsonb_build_object('trigger','emotion_submit',
    'requested_at',to_char(item.requested_at at time zone 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'));
  if p_kind<>'map' then body := body || jsonb_build_object('debounce_seconds',delay); end if;
  if p_kind in ('ranking','account','global') then
    body := body || jsonb_build_object('phase','rpc_kernel_v1');
  end if;

  case p_kind
    when 'map' then
      task_key := 'myprofile_latest_refresh:' || actor;
      task_type := 'myprofile_latest_refresh_v1';
      weight := 50;
      if observed then
        if public.subscription_effective_tier(actor) not in ('plus','premium') then return false; end if;
        body := body || jsonb_build_object('force',false);
      end if;
    when 'snapshot' then
      task_key := 'snapshot:' || actor || ':global:internal';
      task_type := 'snapshot_generate_v1';
      weight := 20;
      body := body || jsonb_build_object('scope','global');
      if observed and exists(select from recovery_model.effects where input_id=p_input_id
         and kind='map' and state in ('queued','skipped')) then
        body := body || jsonb_build_object('cumulative_refresh_checked',true);
      end if;
    when 'ranking' then
      task_key := 'ranking_board_refresh_v1:emotions';
      task_type := 'refresh_ranking_board_v1';
      body := body || jsonb_build_object('metric_key','emotions');
    when 'account' then
      task_key := 'account_status_refresh_v1:' || actor;
      task_type := 'refresh_account_status_v1';
      body := body || jsonb_build_object('target_user_id',actor);
    when 'global' then
      actor := (p_options->>'system_user')::uuid;
      if actor is null or nullif(zone_name,'') is null then return false; end if;
      bucket := to_char(item.requested_at at time zone zone_name,'YYYY-MM-DD');
      task_key := 'global_summary_refresh_v1:' || bucket || ':' || translate(zone_name,'/ :','__');
      task_type := 'refresh_global_summary_v1';
      body := body || jsonb_build_object('actor_user_id',e.user_id,'timezone',zone_name,'activity_date',bucket);
  end case;

  due := clock_timestamp()+make_interval(secs=>delay);
  insert into public.astor_jobs(job_key,job_type,user_id,payload,priority,run_after,max_attempts,updated_at)
    values(task_key,task_type,actor,body,weight,due,8,clock_timestamp())
    on conflict(job_key) do nothing;
  if not found then
    select * into old_job from public.astor_jobs where job_key=task_key for update;
    if not found or old_job.job_type is distinct from task_type
      or (p_kind<>'ranking' and old_job.user_id is distinct from actor)
      or old_job.status is null or old_job.status not in ('running','queued','done','failed')
      then raise exception 'Incompatible queue entry'; end if;
    -- Match astor_job_queue._enqueue_map_refresh: preserve explicit manual
    -- work and provider backoff, and never replace an active model request.
    if p_kind='map' and old_job.status='queued' and (
        old_job.last_error in ('analysis_model_rate_limited','analysis_model_provider_busy')
        or old_job.payload->'force'='true'::jsonb) then
      null;
    elsif old_job.status='running' then
      update public.astor_jobs set
        updated_at=greatest(clock_timestamp(),updated_at+interval '1 microsecond'),
        last_error=case when p_kind='map' then 'map_updated_while_running' else last_error end,
        payload=case when p_kind='map' then payload else body end,
        user_id=actor,priority=case when p_kind='map' then priority else greatest(priority,weight) end
        where job_key=task_key;
    else
      -- A coalesced request cannot spend a different retry budget, advance
      -- a deferred job or demote higher-priority work. Only terminal jobs reset.
      update public.astor_jobs set user_id=actor,payload=body,status='queued',
        priority=case when status='queued' then greatest(priority,weight) else weight end,
        run_after=case when status='queued' then greatest(run_after,due) else due end,
        max_attempts=case when status='queued' then max_attempts else 8 end,
        attempts=case when status='queued' then attempts else 0 end,
        last_error=null,started_at=null,worker_id=null,finished_at=null,
        updated_at=greatest(clock_timestamp(),updated_at+interval '1 microsecond')
        where job_key=task_key;
    end if;
  end if;
  if public.emlis_effect_finish(p_input_id,p_kind,p_token,'queued') is not true then
    raise exception 'Aggregate claim expired';
  end if;
  return true;
end $$;
revoke all on function public.emlis_queue_aggregate(uuid,text,uuid,jsonb) from public,anon,authenticated;
grant execute on function public.emlis_queue_aggregate(uuid,text,uuid,jsonb) to service_role;
commit;
