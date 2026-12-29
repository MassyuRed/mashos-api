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
      and q.lane='records' and q.theme is null
      -- Keep the short-answer window and the existing two-fact correction.
      -- One explicitly replaced review reason may also exceed 48 characters.
      and (char_length(q.answer_text) between 1 and 48
        or (char_length(q.answer_text) between 49 and 96 and exists (
          select 1
          from regexp_match(q.answer_text,
            '^([^。、，,「」]{1,42}た)し[、，,]?([^。、，,「」]{1,42}た)(?:から|ので|ため)(?:です|だ)?。'
            '[[:space:]]*(?:訂正(?:します)?[、。:：][[:space:]]*)?'
            '「([^「」。]{1,48})」(?:では|じゃ)なく(?:て)?、?「([^「」。]{1,48})」(?:です|でした)?。?$'
          ) as parsed(parts)
          -- Only the second fact can use the additive particle も.
          cross join lateral (
            select parts[1] as first_fact, replace(parts[2],'も','が') as second_fact
          ) facts
          cross join lateral (
            select case when parts[3]=first_fact then parts[4]
                        when replace(parts[3],'も','が')=second_fact then replace(parts[4],'も','が')
                   end as replacement,
                   case when parts[3]=first_fact then second_fact else first_fact end as retained
          ) edit
          where replacement is not null and replacement not in (first_fact,second_fact)
            and split_part(first_fact,'が',1)<>split_part(second_fact,'が',1)
            and split_part(replacement,'が',1)<>split_part(retained,'が',1)
            -- Conservative plain-form subset of short_answers._paired_fact.
            -- All three clauses must be grounded facts, not just a matching suffix.
            and not exists (
              select 1 from unnest(array[first_fact,second_fact,replacement]) as clause(fact)
              where fact !~ (
                '^(?:(?:先約|用事|仕事|別の予定|約束|授業|通院|家族の予定|勤務|予定)(?:があった|がなくなった|と重なった|と重なっていた|が入っていた)'
                '|(?:自分の|家族の)?(?:予定|用事|約束|先約)と(?:時間が)?重なっていた'
                '|(?:時間|都合)が(?:取れた|取れなかった|ついた|つかなかった)'
                '|(?:予定|時間)が(?:空いていた|空かなかった|空いた)|(?:予定|先約)がなかった|(?:家族|同僚)に相談できた'
                '|(?:準備|練習|移動|勉強|作業)(?:を?する|に使える)?時間が(?:あった|なかった|取れた|取れなかった)'
                '|(?:時間|経験|人手|体力)が(?:あった|なかった|足りなかった)'
                '|(?:時間|体力|予定)に余裕が(?:あった|なかった)|(?:時間|日程|予定|都合)が(?:合った|合わなかった)'
                '|(?:別の予定|急用|用事|仕事|予定)が(?:入った|できた)|予定が変わった|体調が悪かった|準備が終わっていなかった)$'
              )
            )
        ))
        or (char_length(q.answer_text) between 49 and 96
          and q.question_text ~ (
            '^[^。、？「」]{1,12}から(?:(?:研修|会議|発表)?資料|原稿)の(?:確認|チェック)を頼まれ、'
            '[^。？「」]{1,70}あと、(?:(?:引き受けた|断った)のはなぜですか|(?:引き受ける|断る)決め手になったのは何でしたか)？$'
          )
          and exists (
            select 1
            from regexp_match(q.answer_text,
              '^([^。、，,「」]{1,42}た)(?:から|ため)(?:です|だ)?。'
              '[[:space:]]*(?:訂正(?:します)?[、。:：][[:space:]]*)?'
              '「([^「」。]{1,48})」(?:では|じゃ)なく(?:て)?、?「([^「」。]{1,48})」(?:です|でした)?。?$'
            ) as parsed(parts)
            where parts[1] = parts[2] and parts[1] <> parts[3]
              -- The writer's own circumstances on both sides. The service
              -- additionally rebinds the exact question, record and span.
              and not exists (
                select 1 from unnest(array[parts[1],parts[3]]) as reason(clause)
                where clause !~ (
                  '^(?:自分の(?:(?:(?:研修|会議|発表)?資料|原稿|仕事|作業|課題)の)?(?:締め?切り|提出期限|入稿日)が(?:近かった|迫っていた|延びた)'
                  '|(?:提出期限|締め?切り|期限|入稿日)まで(?:に)?(?:時間(?:の|に))?余裕が(?:あった|なかった)'
                  '|(?:提出期限|締め?切り|期限|入稿日)までに(?:確認|チェック)(?:できそうだった|できそうになかった)'
                  '|自分の(?:仕事|作業|課題)が(?:早く終わった|終わっていた|終わっていなかった))$'
                )
              )
          )))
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
