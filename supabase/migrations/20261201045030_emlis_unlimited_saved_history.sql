begin;

-- Use exactly the guarded evidence of the saved response for an owner read.
-- The existing generation RPCs and their selection windows stay in place.
do $history$
declare
  natural_sql text := pg_get_functiondef('public.emlis_thread_related_context(uuid,uuid,jsonb)'::regprocedure);
  legacy_sql text := pg_get_functiondef('public.emlis_thread_context(uuid,uuid)'::regprocedure);
  legacy_window constant text := $old$      and public.emlis_parent_visible(h.created_at,p.subscription_tier,statement_timestamp())
      and h.created_at >= statement_timestamp() at time zone 'UTC' -
          case when p.subscription_tier='premium' then interval '3650 days' else interval '365 days' end$old$;
  legacy_filter constant text := $new$      and h.id in (select (g->>0)::uuid from jsonb_array_elements(p_context_guards) g)$new$;
begin
  if strpos(natural_sql,'public.emlis_thread_related_context(')=0
      or strpos(natural_sql,'if not public.emlis_parent_visible(parent.created_at,tier,instant) then')=0
      or strpos(natural_sql,'and public.emlis_parent_visible(h.created_at,tier,instant)')=0
      or strpos(natural_sql,'and public.emlis_parent_visible(b.created_at,tier,instant)')=0
      or strpos(legacy_sql,legacy_window)=0
      or strpos(legacy_sql,'and public.emlis_parent_visible(e.created_at,p.subscription_tier,statement_timestamp())')=0 then
    raise exception 'emlis_unlimited_saved_history_precondition';
  end if;
  natural_sql := replace(natural_sql,'public.emlis_thread_related_context(', 'public.emlis_thread_archive_natural_context(');
  natural_sql := replace(natural_sql,'if not public.emlis_parent_visible(parent.created_at,tier,instant) then',
    'if jsonb_typeof(p_context_guards) is distinct from ''array'' then');
  natural_sql := replace(natural_sql,'and public.emlis_parent_visible(h.created_at,tier,instant)','');
  natural_sql := replace(natural_sql,'and public.emlis_parent_visible(b.created_at,tier,instant)','');
  execute natural_sql;

  legacy_sql := replace(legacy_sql,'public.emlis_thread_context(p_user_id uuid, p_input_id uuid)',
    'public.emlis_thread_archive_legacy_context(p_user_id uuid, p_input_id uuid, p_context_guards jsonb)');
  if strpos(legacy_sql,'public.emlis_thread_archive_legacy_context(')=0 then
    raise exception 'emlis_unlimited_legacy_history_signature';
  end if;
  legacy_sql := replace(legacy_sql,legacy_window,legacy_filter);
  legacy_sql := replace(legacy_sql,'and public.emlis_parent_visible(e.created_at,p.subscription_tier,statement_timestamp())','');
  execute legacy_sql;
end;
$history$;

create function public.emlis_thread_history_read(p_user_id uuid,p_input_id uuid)
returns jsonb language plpgsql volatile security invoker set search_path='' as $$
declare snapshot jsonb; data jsonb; context jsonb;
begin
  select jsonb_build_object('original',public.emlis_parent_source(e),
    'receive_emlis_questions',e.receive_emlis_questions,
    'tier',coalesce(p.subscription_tier,'free'),'now',statement_timestamp(),
    'thread',case when t.id is null then null else to_jsonb(t) end,
    'events',coalesce((select jsonb_agg(to_jsonb(v) order by v.seq)
      from public.emlis_thread_events v where v.thread_id=t.id),'[]'::jsonb))
  into snapshot
  from public.emotions e left join public.profiles p on p.id=e.user_id
  left join public.emlis_input_threads t on t.original_emotion_id=e.id
  where e.id=p_input_id and e.user_id=p_user_id and (t.id is null or t.user_id=p_user_id);

  data := snapshot#>'{thread,data}';
  if data->>'runtime_profile'='q3.plan.sequential.v1' then
    if data->>'response_profile'='natural_reply.v1' then
      context := public.emlis_thread_archive_natural_context(p_user_id,p_input_id,
        coalesce(data->'context_guards','[]'::jsonb));
    else
      context := public.emlis_thread_archive_legacy_context(p_user_id,p_input_id,
        coalesce(data->'context_guards','[]'::jsonb));
    end if;
    if context is not null then
      snapshot := snapshot || jsonb_build_object('context',context);
    end if;
  end if;
  return snapshot;
end;
$$;

revoke all on function public.emlis_thread_archive_natural_context(uuid,uuid,jsonb),
  public.emlis_thread_archive_legacy_context(uuid,uuid,jsonb), public.emlis_thread_history_read(uuid,uuid)
  from public,anon,authenticated;
grant execute on function public.emlis_thread_archive_natural_context(uuid,uuid,jsonb),
  public.emlis_thread_archive_legacy_context(uuid,uuid,jsonb), public.emlis_thread_history_read(uuid,uuid)
  to service_role;

commit;
