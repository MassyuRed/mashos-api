-- Premium question-first only. Bind a quoted correction of one of two reasons
-- to the locked answers. Preserve owner, source, receipt, time, checkpoint,
-- inactive claim and quota checks in all three writers.
BEGIN;
DO $migration$
DECLARE
    signature text;
    definition text;
    arm text;
    updated text;
    marker text := $mark$                effective_round_sources := coalesce(p_expected_source_state ? 'meaning_checkpoints',false);
$mark$;
    boundary text := $end$                EXCEPTION WHEN no_data_found OR too_many_rows THEN$end$;
    item_start text := $item$                        IF (jsonb_array_length(effective_item->'target_meaning_refs')=1$item$;
    item_end text := $item$                        effective_accepted := effective_accepted||jsonb_build_array(effective_item->>'update_ref');$item$;
    declarations text := $vars$                -- Each checkpoint is compared with its locked event before use.
                DECLARE
                    p_first jsonb := p_expected_source_state#>'{meaning_checkpoints,0,answer_update,updates,0}';
                    p_second jsonb := p_expected_source_state#>'{meaning_checkpoints,1,answer_update,updates,0}';
                    pair_reason constant text := '(?:締め切りが近かった|時間に余裕[がも](?:あった|なかった)|予定[がも](?:あった|なかった)|'
                        '先約[がも]あった|疲れていた|体調[がも]悪かった|仕事[がも]忙しかった|予定[がも]空いていた|'
                        '準備する時間[がも]なかった|準備[がも]間に合わなかった)';
                    pair_self constant text := '(?:(?:私|わたし|僕|ぼく|自分)(?:は|が)[、，,]?)?';
                    pair_facts text[];
                    pair_edit text[];
                    pair_source text;
                    pair_target text;
                    pair_dependency jsonb;
                    pair_blocks jsonb;
                    pair_answer text;
                    pair_focus text;
                BEGIN -- selected reason scope
$vars$;
    extra text := $check$                        -- Preserve both claims of a single answer. This route
                        -- requires exactly one quoted correction, including
                        -- when a third answer supplies a separate intention.
                        IF p_first#>>'{changed_claim_refs,1}' ~ ':second_reason$' THEN
                            pair_answer := chain_payload->>'answer_text_private';
                            effective_target := effective_item#>>'{target_meaning_refs,0}';
                            effective_anchor := source_thread.data->>'original_source_ref';
                            pair_focus := CASE chain_round
                                WHEN 1 THEN effective_target
                                WHEN 2 THEN p_first#>>'{changed_claim_refs,0}'
                                WHEN 3 THEN p_second#>>'{changed_claim_refs,0}' END;
                            IF (qf AND tier='premium' AND source_thread.data->>'evaluated_tier'='premium'
                                AND source_thread.issued_count IN (2,3)
                                AND chain_question.payload#>>'{decision,target_kind}'='PERSONAL_EXPERIENCE_REASON'
                                AND chain_question.payload#>'{decision,affected_meaning_refs}'=jsonb_build_array(pair_focus)
                                AND jsonb_array_length(chain_update->'updates')=1
                                AND jsonb_array_length(effective_item->'target_meaning_refs')=1
                                AND jsonb_array_length(effective_item->'evidence_refs')=1
                                AND effective_item#>>'{evidence_refs,0}' ~ '^ev-[0-9a-f]{24}$'
                                AND effective_item#>>'{changed_claim_refs,0}' ~ '^answer:s[0-9]+$'
                                AND NOT EXISTS (SELECT FROM jsonb_array_elements_text(effective_item->'changed_claim_refs') ref
                                    WHERE effective_claim_sources ? ref OR effective_inactive ? ref)
                                AND effective_item->'temporal_binding'=jsonb_build_object(
                                    'about_time','ORIGINAL_OCCASION','anchor_source_ref',effective_anchor,
                                    'time_expression_evidence_refs','[]'::jsonb,'relative_relation',null,
                                    'resolved_interval',null,'timezone_basis',null)
                                -- Compact reference-only JSON in emlis-update order.
                                AND effective_item->>'update_ref'='emlis-update-'||encode(sha256(convert_to(replace(
                                    jsonb_build_array(chain_envelope_ref,effective_item->'evidence_refs',
                                        effective_item->'operation',effective_item->'target_meaning_refs',
                                        effective_item->'changed_claim_refs','ORIGINAL_OCCASION')::text,', ',','),'UTF8')),'hex')
                            ) IS NOT TRUE THEN RAISE EXCEPTION 'PIECE_CONFLICT'; END IF;
                            IF chain_round=1 THEN
                                pair_source := chain_envelope_ref;
                                pair_facts := regexp_match(rtrim(btrim(pair_answer),'。．.'),
                                    '^'||pair_self||'('||pair_reason||')し[、，,]?('||pair_reason||')(?:から(?:です)?|ので)?$');
                                IF (effective_target ~ '^nucleus:s[0-9]+$'
                                    AND effective_item->>'operation'='ADD'
                                    AND effective_item->>'binding_kind'='QUESTION_FOCUS'
                                    AND effective_item->'changed_claim_refs'=jsonb_build_array(
                                        p_first#>>'{changed_claim_refs,0}',(p_first#>>'{changed_claim_refs,0}')||':second_reason')
                                    AND effective_item->'superseded_claim_refs'='[]'::jsonb
                                    AND effective_item->'affected_dependency_refs'='[]'::jsonb
                                    AND split_part(replace(pair_facts[1],'も','が'),'が',1)
                                        <>split_part(replace(pair_facts[2],'も','が'),'が',1)
                                ) IS NOT TRUE THEN RAISE EXCEPTION 'PIECE_CONFLICT'; END IF;
                            ELSIF effective_item->>'operation'='REVISE' THEN
                                pair_edit := regexp_match(rtrim(btrim(pair_answer),'。．.'),
                                    '^「('||pair_reason||')」(?:の)?(?:では|じゃ)なくて?[、，,]? *「('||pair_reason||')」(?:です)?$');
                                pair_target := CASE pair_edit[1]
                                    WHEN pair_facts[1] THEN p_first#>>'{changed_claim_refs,0}'
                                    WHEN pair_facts[2] THEN p_first#>>'{changed_claim_refs,1}' END;
                                -- Recompute just the superseded answer-target edges.
                                -- An intervening intention depends on the first reason only.
                                pair_dependency := jsonb_build_array('answer-target-'||encode(sha256(convert_to(replace(
                                    jsonb_build_array(p_first->>'update_ref',p_first#>>'{target_meaning_refs,0}',
                                        pair_target)::text,', ',','),'UTF8')),'hex'));
                                IF chain_round=3 AND pair_target=p_second#>>'{target_meaning_refs,0}' THEN
                                    pair_dependency := pair_dependency||jsonb_build_array('answer-target-'||encode(sha256(
                                        convert_to(replace(jsonb_build_array(p_second->>'update_ref',pair_target,
                                            pair_focus)::text,', ',','),'UTF8')),'hex'));
                                END IF;
                                IF (NOT effective_has_prior_update
                                    AND effective_item->>'binding_kind'='EXPLICIT_CORRECTION'
                                    AND effective_target=pair_target AND effective_claim_sources->>pair_target=pair_source
                                    AND effective_item->'superseded_claim_refs'=jsonb_build_array(pair_target)
                                    AND effective_item->'affected_dependency_refs'=pair_dependency
                                    AND jsonb_array_length(effective_item->'changed_claim_refs')=1
                                    AND replace(pair_edit[1],'も','が')<>replace(pair_edit[2],'も','が')
                                    AND split_part(replace(pair_edit[2],'も','が'),'が',1)<>split_part(replace(
                                        CASE WHEN pair_edit[1]=pair_facts[1] THEN pair_facts[2] ELSE pair_facts[1] END,
                                        'も','が'),'が',1)
                                ) IS NOT TRUE THEN RAISE EXCEPTION 'PIECE_CONFLICT'; END IF;
                                effective_has_prior_update := true;
                            ELSE
                                IF (source_thread.issued_count=3
                                    AND effective_item->>'operation'='ADD'
                                    AND effective_item->>'binding_kind'='QUESTION_FOCUS'
                                    AND effective_target=pair_focus
                                    AND effective_claim_sources->>pair_focus=p_expected_source_state->'meaning_checkpoints'
                                        ->(chain_round-2)#>>'{answer_update,answer_source_ref}'
                                    AND NOT (effective_inactive ? pair_focus)
                                    AND effective_item->'superseded_claim_refs'='[]'::jsonb
                                    AND effective_item->'affected_dependency_refs'='[]'::jsonb
                                    AND jsonb_array_length(effective_item->'changed_claim_refs')=1
                                    AND rtrim(btrim(pair_answer),'。．.') ~ ('^'||pair_self||
                                        '(?:(?:自分の仕事|自分の予定|先約|体調)を優先したかった|'
                                        '(?:同僚|先輩|後輩|友人|友達)の力になりたかった|(?:ゆっくり)?休みたかった|'
                                        '(?:体調|自分の時間|友人との時間)を大切にしたかった)(?:です)?$')
                                ) IS NOT TRUE THEN RAISE EXCEPTION 'PIECE_CONFLICT'; END IF;
                            END IF;
                            IF chain_round=source_thread.issued_count THEN
                                pair_blocks := CASE WHEN effective_item->>'operation'='REVISE'
                                    THEN jsonb_build_array(source_snapshot->>'memo',source_snapshot->>'memo_action',pair_edit[2])
                                    ELSE jsonb_build_array((source_snapshot->>'memo')||(source_snapshot->>'memo_action'),
                                        pair_edit[2],pair_answer) END;
                                IF NOT effective_has_prior_update
                                    OR __BODY__ IS DISTINCT FROM pair_blocks
                                    OR __TEXT__ IS DISTINCT FROM array_to_string(ARRAY(
                                        SELECT jsonb_array_elements_text(pair_blocks)),E'\n\n') THEN
                                    RAISE EXCEPTION 'PIECE_CONFLICT';
                                END IF;
                            END IF;
                        ELSE
$check$;
    special text;
BEGIN
    FOREACH signature IN ARRAY ARRAY[
        'public.piece_issue_preview_v2(uuid,text,text,jsonb,integer,text,jsonb)',
        'public.piece_mutate_preview_visual_v2(uuid,uuid,bigint,jsonb,jsonb,text,text,jsonb)',
        'public.piece_save_with_image_quota_v2(uuid,uuid,bigint,text,text,text,text,text,text,jsonb,boolean,boolean)'
    ] LOOP
        definition := pg_get_functiondef(signature::regprocedure);
        arm := split_part(split_part(definition,marker,2),boundary,1);
        IF cardinality(string_to_array(definition,marker))<>2
            OR md5(arm)<>('6bcd408c70a302a78f3076addf11abe2') THEN
            RAISE EXCEPTION 'PIECE_SELECTED_REASON_DEFINITION_CHANGED';
        END IF;
        special := CASE WHEN signature LIKE 'public.piece_issue_preview_v2(%'
            THEN replace(replace(extra,'__BODY__',$b$p_record#>'{content_payload,body_blocks}'$b$),'__TEXT__',$t$p_record->>'piece_text'$t$)
            ELSE replace(replace(extra,'__BODY__',$b$r.content_payload->'body_blocks'$b$),'__TEXT__',$t$r.piece_text$t$) END;
        updated := declarations||replace(replace(arm,item_start,special||item_start),
            item_end,$stop$                        END IF; -- selected reason
$stop$||item_end)||$finish$                END; -- selected reason scope
$finish$;
        IF md5(updated)<>(CASE WHEN signature LIKE 'public.piece_issue_preview_v2(%' THEN '2b8b933476aafc9381636f0bb25ce9dc' ELSE '6fa904f5e2bbd6d3087a868e36d10a63' END) THEN
            RAISE EXCEPTION 'PIECE_SELECTED_REASON_REWRITE_FAILED';
        END IF;
        EXECUTE replace(definition,marker||arm,marker||updated);
    END LOOP;
END;
$migration$;
COMMIT;
