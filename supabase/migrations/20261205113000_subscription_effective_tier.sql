begin;

-- Authorization observes the latest committed tier and the store's access period.
-- A profile-only legacy assignment retains its existing access.
create function public.subscription_effective_tier(p_user_id uuid)
returns text language sql stable security invoker set search_path='' as $$
  select coalesce((
    select case
      when p.subscription_tier not in ('plus','premium') then 'free'
      when entitlement.has_access then case
        when p.subscription_tier='premium' and entitlement.has_premium then 'premium'
        else 'plus'
      end
      when entitlement.has_records then 'free'
      else p.subscription_tier
    end
    from public.profiles p
    cross join lateral (
      select count(*) > 0 as has_records,
        coalesce(bool_or(active.accessible),false) as has_access,
        coalesce(bool_or(active.accessible and active.plan_code='premium'),false) as has_premium
      from (
        select e.plan_code,
          e.plan_code in ('plus','premium') and e.status in ('active','grace_period','cancelled')
            and e.expires_at > statement_timestamp() as accessible
        from public.subscription_entitlements e where e.user_id=p.id
        and p.subscription_tier in ('plus','premium')
      ) active
    ) entitlement
    where p.id=p_user_id
  ), 'free');
$$;

revoke all on function public.subscription_effective_tier(uuid) from public,anon,authenticated;
grant execute on function public.subscription_effective_tier(uuid) to service_role;

create or replace function public.deep_insight_has_paid_plan(p_user_id uuid)
returns boolean language sql stable security invoker set search_path='' as $$
  select public.subscription_effective_tier(p_user_id) in ('plus','premium');
$$;

create or replace function public.deep_insight_lock_paid_plan(p_user_id uuid)
returns boolean language plpgsql volatile security invoker set search_path='' as $$
begin
  perform 1 from public.profiles p where p.id=p_user_id for share;
  return found and public.deep_insight_has_paid_plan(p_user_id);
end;
$$;

revoke all on function public.deep_insight_has_paid_plan(uuid), public.deep_insight_lock_paid_plan(uuid)
  from public,anon,authenticated;
grant execute on function public.deep_insight_has_paid_plan(uuid), public.deep_insight_lock_paid_plan(uuid)
  to service_role;

-- Keep the existing function contracts and locks while updating their tier reads.
do $tier_reads$
declare
  target text;
  original text;
  updated text;
  unlocked_tier constant text := 'select coalesce(subscription_tier,''free'') into tier from public.profiles where id=p_user_id;';
  effective_tier constant text := 'select public.subscription_effective_tier(id) into tier from public.profiles where id=p_user_id;';
  aliased_tier constant text := 'coalesce((select subscription_tier from public.profiles where id=p_user_id),''free'')';
  latched_match constant text := '(?i)select (?:p\.)?subscription_tier into tier from public\.profiles(?: p)?[[:space:]]+where (?:p\.)?id=(p_owner_user_id|p_owner|p_user_id) for (share|update);';
  effective_latched constant text := 'perform 1 from public.profiles where id=\1 for \2;'
    || E'\n    select public.subscription_effective_tier(id) into tier from public.profiles where id=\\1;';
begin
  foreach target in array array[
    'public.analysis_cumulative_read(uuid,uuid,boolean,integer,integer,date,boolean)',
    'public.analysis_cumulative_snapshot_with_handoff(uuid)',
    'public.deep_insight_material(uuid)',
    'public.deep_insight_state_at(uuid,timestamp with time zone)',
    'public.deep_insight_history_page(uuid,integer,date,timestamp with time zone,uuid)',
    'public.deep_insight_theme_notification_can_send(uuid,uuid)',
    'public.deep_insight_theme_notification_enqueue_due(integer)',
    'public.emlis_thread_archive_legacy_context(uuid,uuid,jsonb)',
    'public.emlis_thread_archive_natural_context(uuid,uuid,jsonb)',
    'public.emlis_thread_commit(uuid,uuid,uuid,bigint,jsonb,text,jsonb,jsonb,uuid)',
    'public.emlis_thread_context(uuid,uuid)',
    'public.emlis_thread_history_read(uuid,uuid)',
    'public.emlis_thread_read(uuid,uuid,uuid)',
    'public.emlis_thread_related_context(uuid,uuid,jsonb)',
    'public.piece_deep_insight_source_binding(uuid,uuid,uuid,text)',
    'public.piece_issue_preview_v2(uuid,text,text,jsonb,integer,text,jsonb)',
    'public.piece_lock_saved_original_draft(uuid,jsonb)',
    'public.piece_mutate_preview_visual_v2(uuid,uuid,bigint,jsonb,jsonb,text,text,jsonb)',
    'public.piece_read_quota_v2(uuid)',
    'public.piece_record_image_use_v2(uuid,uuid,bigint,text,text)',
    'public.piece_save_with_image_quota_v2(uuid,uuid,bigint,text,text,text,text,text,text,jsonb,boolean,boolean)',
    'public.piece_set_saved_appearance_v2(uuid,uuid,bigint,text,text,jsonb,text)'
  ] loop
    original := pg_get_functiondef(target::regprocedure);
    updated := regexp_replace(original,latched_match,effective_latched);
    updated := replace(updated,unlocked_tier,effective_tier);
    updated := replace(updated,aliased_tier,'public.subscription_effective_tier(p_user_id)');
    updated := replace(updated,'p.subscription_tier','public.subscription_effective_tier(p.id)');
    updated := replace(updated,
      'SELECT subscription_tier INTO tier FROM public.profiles WHERE id=p_owner_user_id;',
      'SELECT public.subscription_effective_tier(id) INTO tier FROM public.profiles WHERE id=p_owner_user_id;');
    if updated=original then
      raise exception 'Subscription tier read absent from %', target;
    end if;
    execute updated;
  end loop;
end;
$tier_reads$;

notify pgrst, 'reload schema';
commit;
