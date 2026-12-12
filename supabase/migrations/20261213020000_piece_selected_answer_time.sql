-- A Premium follow-up can target the preceding answer and describe the
-- writer's present wish, condition or priority without a literal 今. Its
-- clock is the selected answer's own envelope, never the original memo.
BEGIN;
DO $migration$
DECLARE
    signature text;
    parts text[];
    marker text := $marker$AND chain_checkpoint.payload=p_expected_source_state->'meaning_checkpoints'->(chain_round-1)$marker$;
    existing text := $old$                        IF effective_item->>'operation'='ADD' THEN
                            IF (effective_item->>'binding_kind' IN ('QUESTION_FOCUS','SAME_OCCASION_CURRENT_STATE')$old$;
    added text := $new$                        IF effective_item->>'operation'='ADD'
                            AND effective_target ~ '^answer:s[0-9]+$'
                            AND effective_temporal->>'about_time'='ANSWER_TIME'
                            AND effective_temporal->'relative_relation'='null'::jsonb THEN
                            -- Both checkpoints have already been compared with their
                            -- locked events. Require the immediately preceding claim,
                            -- not just any still-active claim in this thread.
                            IF (tier='premium' AND source_thread.data->>'evaluated_tier'='premium'
                                AND chain_round IN (2,3)
                                AND chain_question.payload#>>'{decision,target_kind}' IN
                                    ('PERSONAL_RECEIVED_MEANING','PERSONAL_EXPERIENCE_REASON')
                                AND jsonb_array_length(chain_update->'updates')=1
                                AND effective_item->>'binding_kind'='QUESTION_FOCUS'
                                AND effective_item->'superseded_claim_refs'='[]'::jsonb
                                AND effective_item->'affected_dependency_refs'='[]'::jsonb
                                AND jsonb_array_length(effective_item->'changed_claim_refs')=1
                                AND effective_temporal->>'anchor_source_ref'=chain_envelope_ref
                                AND effective_temporal->'time_expression_evidence_refs'='[]'::jsonb
                                AND jsonb_array_length(p_expected_source_state->'meaning_checkpoints'
                                    ->(chain_round-2)#>'{answer_update,updates}')=1
                                AND p_expected_source_state->'meaning_checkpoints'->(chain_round-2)
                                    #>>'{answer_update,updates,0,operation}'='ADD'
                                AND p_expected_source_state->'meaning_checkpoints'->(chain_round-2)
                                    #>'{answer_update,updates,0,changed_claim_refs}'=effective_item->'target_meaning_refs'
                                AND p_expected_source_state->'meaning_checkpoints'->(chain_round-2)
                                    #>>'{answer_update,answer_source_ref}'=effective_claim_sources->>effective_target
                            ) IS NOT TRUE THEN RAISE EXCEPTION 'PIECE_CONFLICT'; END IF;
                            effective_anchor := chain_envelope_ref;
                            IF chain_round=source_thread.issued_count THEN
                                effective_has_prior_update := true;
                            END IF;
                        ELSIF effective_item->>'operation'='ADD' THEN
                            IF (effective_item->>'binding_kind' IN ('QUESTION_FOCUS','SAME_OCCASION_CURRENT_STATE')$new$;
BEGIN
    FOREACH signature IN ARRAY ARRAY[
        'public.piece_issue_preview_v2(uuid,text,text,jsonb,integer,text,jsonb)',
        'public.piece_mutate_preview_visual_v2(uuid,uuid,bigint,jsonb,jsonb,text,text,jsonb)',
        'public.piece_save_with_image_quota_v2(uuid,uuid,bigint,text,text,text,text,text,text,jsonb,boolean,boolean)'
    ] LOOP
        -- Only the natural-answer arm. The earlier correction arm has a
        -- similar ADD check but a different source and must stay unchanged.
        parts := string_to_array(pg_get_functiondef(signature::regprocedure), marker);
        IF cardinality(parts) IS DISTINCT FROM 2 OR
           cardinality(string_to_array(parts[2],existing)) IS DISTINCT FROM 2 THEN
            RAISE EXCEPTION 'PIECE_SELECTED_ANSWER_DEFINITION_CHANGED';
        END IF;
        EXECUTE parts[1] || marker || replace(parts[2],existing,added);
    END LOOP;
END;
$migration$;
COMMIT;
