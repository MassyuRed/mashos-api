-- Restore the original 48-character read bound without changing any saved answer.
-- Resolve only answered questions named by the owner's cumulative snapshot.
-- The generation window (8 inputs / 30 prompts) and all saved maps are unchanged.
begin;

create or replace function public.analysis_deep_insight_answer_context(p_user_id uuid,p_question_ids uuid[])
returns jsonb language sql stable security invoker set search_path='' as $$
  with matched as materialized (
    select jsonb_build_object('id',q.id,'lane',q.lane,'theme',q.theme,
        'question_text',q.question_text,'question_key',q.question_key,'text_key',q.text_key,
        'answer_text',q.answer_text,'answered_at',q.answered_at,
        'grounding_receipt',q.grounding_receipt) as prior,
      jsonb_build_object('id',e.id,'created_at',e.created_at,'thought',e.memo,'action',e.memo_action,
        'source_version',proof.version) as record
    from public.deep_insight_questions q
    join public.profiles p on p.id=q.user_id and p.subscription_tier in ('plus','premium')
    join public.emotions e on e.user_id=q.user_id and e.id=case
      when q.grounding_receipt->>'source_id' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
      then (q.grounding_receipt->>'source_id')::uuid end
    cross join lateral (select encode(sha256(convert_to(
      public.emlis_parent_source(e)::text,'UTF8')),'hex') as version) proof
    left join public.emlis_input_threads t on t.original_emotion_id=e.id
    where q.user_id=p_user_id and cardinality(p_question_ids) between 1 and 40 and q.id=any(p_question_ids)
      and q.lane='records' and q.theme is null and char_length(q.answer_text) between 1 and 48
      and q.issued_at<=q.answered_at and q.answered_at<statement_timestamp()
      and e.is_secret is false and q.issued_at>=e.created_at at time zone 'UTC'
      and char_length(coalesce(e.memo,''))<=240 and char_length(coalesce(e.memo_action,''))<=240
      and public.emlis_parent_visible(e.created_at,p.subscription_tier,statement_timestamp())
      and q.grounding_receipt->>'policy_version'='deep-insight.v2'
      and q.grounding_receipt->>'lane'='records' and q.grounding_receipt->>'focus'='REASON'
      and q.grounding_receipt->'condition_key'='null'::jsonb
      and q.grounding_receipt->>'field' in ('thought','action')
      and q.grounding_receipt->>'source_version'=proof.version
      and (t.id is null or (t.user_id=q.user_id and t.source_snapshot=public.emlis_parent_source(e)
        and coalesce(t.data->>'body_state','')<>'SAFETY'
        and coalesce(t.data->>'failure_code','') not in ('safe_state_answer_owner_required','separate_safety_owner_required')
        and not exists (select 1 from public.emlis_thread_events v where v.thread_id=t.id and
          (v.kind='ANSWER' or (v.kind='OPERATION' and v.payload->>'stage'='INTERPRETATION_CORRECTION')))))
  )
  select jsonb_build_object('prior',coalesce(jsonb_agg(prior),'[]'::jsonb),
    'records',coalesce(jsonb_agg(record),'[]'::jsonb)) from matched;
$$;

revoke all on function public.analysis_deep_insight_answer_context(uuid,uuid[])
  from public,anon,authenticated,service_role;
grant execute on function public.analysis_deep_insight_answer_context(uuid,uuid[]) to service_role;

commit;
