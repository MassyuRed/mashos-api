-- Premium can ask about the reason for noticing something at the
-- original event. A personal answer to that question still targets
-- the preceding answer. Its time anchor remains the original source.
-- Require the entire 20261213020000 branch unchanged in all three writers.
BEGIN;
DO $migration$
DECLARE
    signature text;
    definition text;
    previous text := $previous$                        IF effective_item->>'operation'='ADD'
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
                            IF (effective_item->>'binding_kind' IN ('QUESTION_FOCUS','SAME_OCCASION_CURRENT_STATE')$previous$;
    updated text;
BEGIN
    -- Leave the ANSWER_TIME and correction paths unchanged. Only the
    -- selected, final personal reason may use this original-time path.
    updated := replace(previous,
        $was$AND effective_temporal->>'about_time'='ANSWER_TIME'$was$,
        $now$AND (effective_temporal->>'about_time'='ANSWER_TIME'
                                OR (effective_temporal->>'about_time'='ORIGINAL_OCCASION'
                                    AND chain_round=source_thread.issued_count
                                    AND chain_question.payload#>>'{decision,target_kind}'='PERSONAL_EXPERIENCE_REASON'
                                    AND NOT effective_has_prior_update))$now$);
    updated := replace(updated,
        $was$AND effective_temporal->>'anchor_source_ref'=chain_envelope_ref$was$,
        $now$AND effective_temporal->>'anchor_source_ref'=CASE
                                    WHEN effective_temporal->>'about_time'='ORIGINAL_OCCASION'
                                    THEN source_thread.data->>'original_source_ref'
                                    ELSE chain_envelope_ref END$now$);
    updated := replace(updated,
        $was$effective_anchor := chain_envelope_ref;$was$,
        $now$effective_anchor := effective_temporal->>'anchor_source_ref';$now$);
    FOREACH signature IN ARRAY ARRAY[
        'public.piece_issue_preview_v2(uuid,text,text,jsonb,integer,text,jsonb)',
        'public.piece_mutate_preview_visual_v2(uuid,uuid,bigint,jsonb,jsonb,text,text,jsonb)',
        'public.piece_save_with_image_quota_v2(uuid,uuid,bigint,text,text,text,text,text,text,jsonb,boolean,boolean)'
    ] LOOP
        definition := pg_get_functiondef(signature::regprocedure);
        IF cardinality(string_to_array(definition,previous)) IS DISTINCT FROM 2 THEN
            RAISE EXCEPTION 'PIECE_SELECTED_ORIGINAL_DEFINITION_CHANGED';
        END IF;
        EXECUTE replace(definition, previous, updated);
    END LOOP;
END;
$migration$;
COMMIT;
