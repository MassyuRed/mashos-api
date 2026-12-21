-- Question-first Emlis: one real observed answer followed by one or
-- more interpretation corrections. Bind the same answer checkpoints,
-- continuation decisions and writer receipts as the uncorrected path.
-- Preserve the complete correction/event comparisons on all three writes.
BEGIN;
DO $migration$
DECLARE
    signature text;
    definition text;
    marker text := $marker$                IF source_thread.latest_answer_event_id IS NOT NULL THEN
                -- A real two-input correction is neither an ANSWER nor an$marker$;
    boundary text := $boundary$                ELSE
                IF (r.source_lineage->'semantic_source_roles'='["original_input","interpretation_correction"]'::jsonb$boundary$;
    old_arm text;
    arm text;
BEGIN
    FOREACH signature IN ARRAY ARRAY[
        'public.piece_issue_preview_v2(uuid,text,text,jsonb,integer,text,jsonb)',
        'public.piece_mutate_preview_visual_v2(uuid,uuid,bigint,jsonb,jsonb,text,text,jsonb)',
        'public.piece_save_with_image_quota_v2(uuid,uuid,bigint,text,text,text,text,text,text,jsonb,boolean,boolean)'
    ] LOOP
        definition := pg_get_functiondef(signature::regprocedure);
        old_arm := split_part(split_part(definition,marker,2),boundary,1);
        IF cardinality(string_to_array(definition,marker)) <> 2
            OR cardinality(string_to_array(definition,boundary)) <> 2
            OR md5(old_arm) <> '9e3fb95e0803c0a8c685fd133959a773' THEN
            RAISE EXCEPTION 'PIECE_QUESTION_FIRST_CORRECTION_DEFINITION_CHANGED';
        END IF;
        arm := old_arm;
        arm := replace(arm,$old$source_thread.issued_count+correction_count+1$old$,$new$qf_expected_bodies$new$);
        arm := replace(arm,$old$                    AND refined_answer.operation_id=refined_observation.operation_id
                    AND refined_answer.attempt_id=refined_observation.attempt_id
                    AND refined_checkpoint.operation_id=refined_observation.operation_id
                    AND refined_checkpoint.attempt_id=refined_observation.attempt_id$old$,$new$                    AND refined_answer.operation_id=refined_checkpoint.operation_id
                    AND refined_answer.attempt_id=refined_checkpoint.attempt_id
                    AND (CASE WHEN qf_stop THEN
                        refined_checkpoint.seq<qf_stop_wait.seq
                        AND qf_stop_wait.operation_id=refined_checkpoint.operation_id
                        AND qf_stop_wait.attempt_id=refined_checkpoint.attempt_id
                        AND qf_stop_wait.recorded_at>=refined_checkpoint.recorded_at
                        AND qf_stop_request.operation_id<>refined_checkpoint.operation_id
                        AND qf_stop_request.operation_id=refined_observation.operation_id
                        AND qf_stop_request.attempt_id=refined_observation.attempt_id
                    ELSE refined_checkpoint.operation_id=refined_observation.operation_id
                        AND refined_checkpoint.attempt_id=refined_observation.attempt_id
                    END)$new$);
        arm := replace(arm,$old$                        AND natural_started.seq<natural_received.seq
                        AND natural_received.seq<natural_body.seq$old$,$new$                        AND (NOT qf_stop OR (qf_stop_request.seq<natural_started.seq
                             AND qf_stop_request.recorded_at<=natural_started.recorded_at))
                        AND natural_started.seq<natural_received.seq
                        AND natural_received.seq<natural_body.seq$new$);
        arm := replace(arm,$old$                IF EXISTS (SELECT 1 FROM public.emlis_thread_events e WHERE e.thread_id=source_thread.id AND e.kind='TERMINAL') THEN$old$,$new$                IF qf THEN
                    IF EXISTS (SELECT 1 FROM public.emlis_thread_events e
                        WHERE e.thread_id=source_thread.id AND e.kind='TERMINAL')
                       OR natural_finish.payload->>'status' IS DISTINCT FROM 'COMPLETED'
                       OR natural_finish.seq IS DISTINCT FROM (SELECT max(e.seq) FROM public.emlis_thread_events e
                           WHERE e.thread_id=source_thread.id AND e.seq<mixed_first_correction.seq) THEN
                        RAISE EXCEPTION 'PIECE_CONFLICT';
                    END IF;
                ELSIF EXISTS (SELECT 1 FROM public.emlis_thread_events e WHERE e.thread_id=source_thread.id AND e.kind='TERMINAL') THEN$new$);
        arm := replace(arm,$old$                SELECT e.* INTO natural_initial FROM public.emlis_thread_events e$old$,$new$                IF qf THEN
                    SELECT e.* INTO STRICT natural_initial FROM public.emlis_thread_events e
                    WHERE e.thread_id=source_thread.id AND e.kind='OPERATION'
                        AND e.round_index=0 AND e.payload->>'stage'='INITIAL'
                        AND e.payload->>'status'='RUNNING' FOR SHARE OF e;
                    IF (natural_initial.operation_id=natural_first_question.operation_id
                        AND natural_initial.attempt_id=natural_first_question.attempt_id
                        AND natural_initial.seq<natural_first_question.seq
                        AND natural_initial.recorded_at<=natural_first_question.recorded_at
                    ) IS NOT TRUE THEN RAISE EXCEPTION 'PIECE_CONFLICT'; END IF;
                ELSE
                SELECT e.* INTO natural_initial FROM public.emlis_thread_events e$new$);
        arm := replace(arm,$old$                    AND natural_initial.recorded_at<=natural_first_question.recorded_at
                ) IS NOT TRUE THEN RAISE EXCEPTION 'PIECE_CONFLICT'; END IF;$old$,$new$                    AND natural_initial.recorded_at<=natural_first_question.recorded_at
                ) IS NOT TRUE THEN RAISE EXCEPTION 'PIECE_CONFLICT'; END IF;
                END IF;$new$);
        arm := replace(arm,$old$                      AND e.id IN (natural_initial.id,refined_observation.id) ORDER BY e.seq$old$,$new$                    AND e.kind='OBSERVATION'
                      AND e.id IN (natural_initial.id,refined_observation.id) ORDER BY e.seq$new$);
        arm := replace(arm,$old$                    FOREACH chain_kind IN ARRAY ARRAY['QUESTION','ANSWER','MEANING_UPDATE','OBSERVATION'] LOOP$old$,$new$                    qf_prior := qf AND chain_round<source_thread.issued_count;
                    FOREACH chain_kind IN ARRAY ARRAY['QUESTION','ANSWER','MEANING_UPDATE','OBSERVATION'] LOOP
                        CONTINUE WHEN qf_prior AND chain_kind='OBSERVATION';$new$);
        arm := replace(arm,$old$                    AND chain_checkpoint.seq<chain_observation.seq$old$,$new$                    AND (qf_prior OR chain_checkpoint.seq<chain_observation.seq)$new$);
        arm := replace(arm,$old$AND chain_checkpoint.payload->>'source_prefix_ref'=chain_observation.payload->>'source_prefix_ref'$old$,$new$AND (qf_prior OR chain_checkpoint.payload->>'source_prefix_ref'=chain_observation.payload->>'source_prefix_ref')$new$);
        arm := replace(arm,$old$                    AND chain_observation.kind='OBSERVATION' AND chain_observation.round_index=chain_round
                    AND chain_observation.payload->>'stage'='REFINED'
                    AND chain_observation.payload->>'source_prefix_ref'=chain_observation.payload->>'source_prefix_ref'
                    AND NOT (chain_observation.payload ? 'meaning_checkpoint_ref')
                    AND chain_answer.operation_id=chain_observation.operation_id
                    AND chain_answer.attempt_id=chain_observation.attempt_id
                    AND chain_checkpoint.operation_id=chain_observation.operation_id
                    AND chain_checkpoint.attempt_id=chain_observation.attempt_id$old$,$new$                    AND chain_answer.operation_id=chain_checkpoint.operation_id
                    AND chain_answer.attempt_id=chain_checkpoint.attempt_id
                    AND (CASE WHEN qf_prior THEN
                        chain_observation.id IS NULL
                        AND chain_checkpoint.payload->>'source_prefix_ref' ~ '^[-a-zA-Z0-9_:]+$'
                        AND chain_checkpoint.payload->>'source_prefix_ref'<>mixed_answer_prefix
                    WHEN qf_stop THEN chain_observation.id=refined_observation.id
                    ELSE
                    chain_observation.kind='OBSERVATION' AND chain_observation.round_index=chain_round
                    AND chain_observation.payload->>'stage'='REFINED'
                    AND chain_observation.payload->>'source_prefix_ref'=chain_observation.payload->>'source_prefix_ref'
                    AND NOT (chain_observation.payload ? 'meaning_checkpoint_ref')
                    AND chain_answer.operation_id=chain_observation.operation_id
                    AND chain_answer.attempt_id=chain_observation.attempt_id
                    AND chain_checkpoint.operation_id=chain_observation.operation_id
                    AND chain_checkpoint.attempt_id=chain_observation.attempt_id
                    END)$new$);
        arm := replace(arm,$old$                        AND chain_checkpoint.recorded_at<=chain_observation.recorded_at$old$,$new$                        AND (qf_prior OR (
                        chain_checkpoint.recorded_at<=chain_observation.recorded_at$new$);
        arm := replace(arm,$old$                        AND chain_observation.operation_id IS NOT NULL AND chain_observation.attempt_id IS NOT NULL$old$,$new$                        AND chain_observation.operation_id IS NOT NULL AND chain_observation.attempt_id IS NOT NULL
                        ))$new$);
        arm := replace(arm,$old$                    FOREACH chain_stage IN ARRAY ARRAY['NATURAL_REPLY_CALL_STARTED','NATURAL_REPLY_RECEIVED'] LOOP$old$,$new$                    IF NOT qf_prior THEN
                    FOREACH chain_stage IN ARRAY ARRAY['NATURAL_REPLY_CALL_STARTED','NATURAL_REPLY_RECEIVED'] LOOP$new$);
        arm := replace(arm,$old$                    IF chain_round>1 THEN$old$,$new$                    END IF;
                    IF chain_round>1 THEN$new$);
        arm := replace(arm,$old$                    IF (SELECT count(*) FROM public.emlis_thread_events e WHERE e.thread_id=source_thread.id
                        AND e.kind='OPERATION' AND e.operation_id=chain_observation.operation_id$old$,$new$                    IF qf_prior THEN
                        SELECT e.* INTO STRICT chain_finish FROM public.emlis_thread_events e
                        WHERE e.thread_id=source_thread.id AND e.kind='OPERATION'
                          AND e.round_index=chain_round AND e.payload->>'status'='AWAITING_CONTINUE'
                          FOR SHARE OF e;
                        IF (chain_finish.seq>chain_checkpoint.seq
                            AND chain_finish.operation_id=chain_checkpoint.operation_id
                            AND chain_finish.attempt_id=chain_checkpoint.attempt_id
                            AND chain_finish.payload->>'failure_code' IS NULL
                            AND chain_finish.recorded_at>=chain_checkpoint.recorded_at
                        ) IS NOT TRUE THEN RAISE EXCEPTION 'PIECE_CONFLICT'; END IF;
                    ELSE
                    IF (SELECT count(*) FROM public.emlis_thread_events e WHERE e.thread_id=source_thread.id
                        AND e.kind='OPERATION' AND e.operation_id=chain_observation.operation_id$new$);
        arm := replace(arm,$old$                    chain_previous_finish := chain_finish;$old$,$new$                    END IF;
                    chain_previous_finish := chain_finish;$new$);
        arm := $head$
                DECLARE
                    qf boolean := coalesce(source_thread.data->'question_first'='true'::jsonb,false);
                    qf_stop boolean := false;
                    qf_stop_request public.emlis_thread_events%ROWTYPE;
                    qf_stop_wait public.emlis_thread_events%ROWTYPE;
                    qf_expected_bodies integer := correction_count + CASE WHEN qf THEN 1 ELSE source_thread.issued_count+1 END;
                    qf_prior boolean;
                BEGIN
                    IF qf THEN
                        IF source_thread.data->>'started_tier' IS DISTINCT FROM tier
                           OR tier NOT IN ('plus','premium') OR (tier='plus' AND source_thread.issued_count<>1) THEN
                            RAISE EXCEPTION 'PIECE_CONFLICT';
                        END IF;
                        -- A subsequent correction supersedes thread-level stop metadata.
                        -- Only the saved operation chain identifies a Premium stop.
                        IF EXISTS (SELECT FROM public.emlis_thread_events e WHERE e.thread_id=source_thread.id
                            AND e.kind='OPERATION' AND e.payload->>'stage'='NATURAL_FINAL_REQUESTED') THEN
                            qf_stop := true;
                            SELECT e.* INTO STRICT qf_stop_request FROM public.emlis_thread_events e
                            WHERE e.thread_id=source_thread.id AND e.kind='OPERATION'
                              AND e.payload->>'stage'='NATURAL_FINAL_REQUESTED' FOR SHARE OF e;
                            SELECT e.* INTO STRICT qf_stop_wait FROM public.emlis_thread_events e
                            WHERE e.thread_id=source_thread.id AND e.kind='OPERATION'
                              AND e.round_index=source_thread.issued_count
                              AND e.payload->>'status'='AWAITING_CONTINUE' FOR SHARE OF e;
                            IF (tier='premium' AND qf_stop_request.round_index=source_thread.issued_count
                                AND qf_stop_request.payload->>'status'='RUNNING'
                                AND qf_stop_request.payload->>'question_ending'='stop'
                                AND qf_stop_wait.seq=qf_stop_request.seq-1
                                AND qf_stop_wait.recorded_at<=qf_stop_request.recorded_at
                                AND qf_stop_wait.payload->>'failure_code' IS NULL
                            ) IS NOT TRUE THEN RAISE EXCEPTION 'PIECE_CONFLICT'; END IF;
                        END IF;
                    END IF;
$head$||arm||$tail$                EXCEPTION WHEN no_data_found OR too_many_rows THEN
                    RAISE EXCEPTION 'PIECE_CONFLICT';
                END;
$tail$;
        IF md5(arm) <> 'c2c7813397e1bb8aa351587ea0e48d12' THEN
            RAISE EXCEPTION 'PIECE_QUESTION_FIRST_CORRECTION_REWRITE_FAILED';
        END IF;
        EXECUTE replace(definition,marker||old_arm||boundary,marker||arm||boundary);
    END LOOP;
END;
$migration$;
COMMIT;
