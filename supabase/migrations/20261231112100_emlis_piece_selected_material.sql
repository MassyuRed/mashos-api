-- Bind the selected authored text to the saved input. No question, generated
-- response, quoted target, or EIUS reply is part of the additional material.
BEGIN;

-- The bundled reader is an invoker. Keep EIUS rows private and expose only
-- the existence of a new selection for the authenticated owner's current reply.
CREATE FUNCTION public.piece_eius_selection_required(p_owner uuid,p_input uuid,p_as_of timestamptz)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path='' AS $$
    SELECT EXISTS (
        SELECT FROM public.emlis_input_threads t
        JOIN public.emlis_interpretation_updates u ON u.thread_id=t.id AND u.user_id=t.user_id
            AND u.source_revision=t.revision AND u.target_event_id=t.last_observation_event_id
        WHERE t.user_id=p_owner AND t.original_emotion_id=p_input
          AND u.include_in_piece IS NOT NULL AND (p_as_of IS NULL OR p_as_of>=u.created_at)
    );
$$;
REVOKE ALL ON FUNCTION public.piece_eius_selection_required(uuid,uuid,timestamptz) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.piece_eius_selection_required(uuid,uuid,timestamptz) TO service_role;

DO $bundled_reader$
DECLARE
    definition text := pg_get_functiondef('public.piece_emlis_source_read_v2(uuid,uuid)'::regprocedure);
    anchor text := $old$  if controls->>'runtime_profile' is distinct from 'q3.plan.sequential.v1'$old$;
BEGIN
    IF (length(definition)-length(replace(definition,anchor,'')))<>length(anchor) THEN
        RAISE EXCEPTION 'PIECE_SELECTED_TEXTS_READER_PRECONDITION';
    END IF;
    EXECUTE replace(definition,anchor,$new$  if public.piece_eius_selection_required(p_user_id,p_input_id,null) then
    source := source || '{"selected_texts_required":true}'::jsonb;
  end if;
$new$||anchor);
END;
$bundled_reader$;

CREATE FUNCTION public.piece_selected_texts_binding(
    p_owner uuid, p_saved_input uuid, p_expected_commitment text DEFAULT NULL
) RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path='' SET TimeZone='UTC' AS $$
DECLARE
    parent public.emotions%ROWTYPE;
    t public.emlis_input_threads%ROWTYPE;
    body public.emlis_thread_events%ROWTYPE;
    answer public.emlis_thread_events%ROWTYPE;
    note public.emlis_interpretation_updates%ROWTYPE;
    original jsonb;
    tier text;
    choices jsonb := '[]';
    texts jsonb := '[]';
    answer_count integer := 0;
    last_answer uuid;
    commitment text;
BEGIN
    SELECT e.* INTO parent FROM public.emotions e
        WHERE e.user_id=p_owner AND e.id=p_saved_input FOR SHARE;
    IF NOT FOUND OR parent.is_secret IS NOT FALSE THEN RETURN NULL; END IF;
    original := public.emlis_parent_source(parent);
    PERFORM 1 FROM public.profiles WHERE id=p_owner FOR SHARE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    tier := public.subscription_effective_tier(p_owner);
    IF tier IS NULL OR tier NOT IN ('plus','premium') THEN RETURN NULL; END IF;
    -- Serialize with a new note's FOR SHARE on the same thread, including
    -- the case where there is no existing note row to lock yet.
    SELECT v.* INTO t FROM public.emlis_input_threads v
        WHERE v.original_emotion_id=p_saved_input AND v.user_id=p_owner FOR NO KEY UPDATE;
    IF NOT FOUND OR t.source_snapshot IS DISTINCT FROM original OR t.state<>'COMPLETED'
       OR t.active_operation_id IS NOT NULL OR t.active_attempt_id IS NOT NULL
       OR t.data->>'evaluated_tier' IS DISTINCT FROM tier
       OR t.data->>'runtime_profile' IS DISTINCT FROM 'q3.plan.sequential.v1'
       OR t.data->>'response_profile' IS DISTINCT FROM 'natural_reply.v1'
       OR (t.data->>'body_state' IN ('FINAL','REFINED')) IS NOT TRUE
       OR t.data->>'failure_code' IS NOT NULL
       OR t.issued_count NOT BETWEEN 0 AND (CASE WHEN tier='plus' THEN 1 ELSE 3 END)
    THEN RETURN NULL; END IF;
    SELECT v.* INTO body FROM public.emlis_thread_events v
        WHERE v.thread_id=t.id AND v.id=t.last_observation_event_id AND v.kind='OBSERVATION' FOR SHARE;
    IF NOT FOUND OR jsonb_typeof(body.payload->'text') IS DISTINCT FROM 'string'
       OR btrim(body.payload->>'text')='' OR t.source_prefix_ref IS NULL
       OR body.payload->>'source_prefix_ref' IS DISTINCT FROM t.source_prefix_ref
    THEN RETURN NULL; END IF;

    FOR answer IN SELECT v.* FROM public.emlis_thread_events v
        WHERE v.thread_id=t.id AND v.kind='ANSWER' ORDER BY v.seq FOR SHARE LOOP
        answer_count := answer_count+1;
        IF answer.round_index<>answer_count OR answer.round_index>t.issued_count OR answer.seq>=body.seq
           OR answer.payload->'source'->>'answer_id' IS DISTINCT FROM answer.id::text
           OR answer.payload->'source'->>'thread_id' IS DISTINCT FROM t.id::text
           OR answer.payload->'source'->'round_index' IS DISTINCT FROM to_jsonb(answer_count)
           OR answer.payload->'source'->>'question_id' IS DISTINCT FROM answer.question_id
           OR answer.payload->'source'->>'source_role' IS DISTINCT FROM 'SUPPLEMENTAL_ANSWER'
           OR answer.payload->'source'->>'source_version' IS DISTINCT FROM 'cocolon.cmee.supplemental_answer.v1'
           OR answer.payload->'source'->>'original_source_ref' IS DISTINCT FROM t.data->>'original_source_ref'
           OR jsonb_typeof(answer.payload->'source'->'answer_text_private') IS DISTINCT FROM 'string'
           OR btrim(answer.payload->'source'->>'answer_text_private')=''
           OR (answer.payload ? 'include_in_piece'
               AND jsonb_typeof(answer.payload->'include_in_piece') IS DISTINCT FROM 'boolean')
        THEN RETURN NULL; END IF;
        PERFORM 1 FROM public.emlis_thread_events q
            WHERE q.thread_id=t.id AND q.kind='QUESTION' AND q.round_index=answer.round_index
              AND q.seq<answer.seq AND q.question_id=answer.question_id
              AND q.payload->>'question_id'=answer.question_id AND q.payload->>'thread_id'=t.id::text
              AND q.payload->>'original_source_ref'=answer.payload->'source'->>'original_source_ref'
              AND q.payload#>>'{decision,disposition}'='ASK' FOR SHARE;
        IF NOT FOUND THEN RETURN NULL; END IF;
        last_answer := answer.id;
        choices := choices || jsonb_build_array(jsonb_build_array(answer.id,answer.payload->'include_in_piece'));
        IF answer.payload->'include_in_piece'='true'::jsonb THEN
            texts := texts || jsonb_build_array(answer.payload->'source'->'answer_text_private');
        END IF;
    END LOOP;
    -- Skipping the last issued question does not create an answer.
    IF last_answer IS DISTINCT FROM t.latest_answer_event_id
       OR (answer_count<>t.issued_count AND NOT (
           answer_count+1=t.issued_count
           AND coalesce(t.data->>'natural_question_stop','') IN ('skip','stop')
           AND EXISTS (SELECT FROM public.emlis_thread_events q
               WHERE q.thread_id=t.id AND q.kind='QUESTION' AND q.round_index=t.issued_count)
       )) THEN RETURN NULL; END IF;

    -- Limit before checking deletion or selection. An older note must never
    -- resurface when the most recent one is removed or excluded.
    SELECT u.* INTO note FROM public.emlis_interpretation_updates u
        WHERE u.user_id=p_owner AND u.thread_id=t.id AND u.target_event_id=body.id
          AND u.source_revision=t.revision
        ORDER BY u.created_at DESC,u.id DESC LIMIT 1 FOR SHARE;
    IF note.include_in_piece IS TRUE THEN
        IF note.state='deleted' OR nullif(btrim(note.explanation),'') IS NULL
           OR public.emlis_eius_current(p_owner,note.id,tier) IS NOT TRUE THEN RETURN NULL; END IF;
        choices := choices || jsonb_build_array(jsonb_build_array(note.id,note.revision));
        texts := texts || jsonb_build_array(note.explanation);
    END IF;
    -- Old answers and corrections have no grant. Let new clients use just
    -- the original thought, without importing those words or changing history.
    IF answer_count=0 AND note.id IS NULL AND NOT EXISTS (
        SELECT FROM public.emlis_thread_events c WHERE c.thread_id=t.id AND c.kind='OPERATION'
           AND c.payload->>'stage'='INTERPRETATION_CORRECTION'
    ) THEN RETURN NULL; END IF;
    IF public.emlis_parent_visible(parent.created_at,tier,clock_timestamp()) IS NOT TRUE
    THEN RETURN NULL; END IF;
    commitment := 'sha256:'||encode(sha256(convert_to(jsonb_build_array(
        'piece.selected_texts.v1',p_owner,p_saved_input,tier,original,t.id,t.revision,body.id,choices,texts
    )::text,'UTF8')),'hex');
    IF p_expected_commitment IS NOT NULL AND p_expected_commitment<>commitment THEN RETURN NULL; END IF;
    RETURN jsonb_build_object('original',original,'subscription_tier',tier,'commitment',commitment,'texts',texts);
END;
$$;
REVOKE ALL ON FUNCTION public.piece_selected_texts_binding(uuid,uuid,text) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.piece_selected_texts_binding(uuid,uuid,text) TO service_role;

CREATE FUNCTION public.piece_selected_texts_lineage_valid(p_lineage jsonb)
RETURNS boolean LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
    SELECT coalesce(
        jsonb_typeof(p_lineage)='object'
        AND p_lineage ?& ARRAY['handoff_contract_version','piece_source_lineage_version','source_kind',
            'source_input','selected_texts','semantic_source_roles','body_free']
        AND p_lineage - ARRAY['handoff_contract_version','piece_source_lineage_version','source_kind',
            'source_input','selected_texts','semantic_source_roles','body_free']='{}'::jsonb
        AND p_lineage->>'handoff_contract_version'='cocolon.cross_core.source_handoff.v1'
        AND p_lineage->>'piece_source_lineage_version'='piece.source_lineage.v1'
        AND p_lineage->>'source_kind'='selected_texts'
        AND p_lineage->'semantic_source_roles'='["original_input","selected_texts"]'::jsonb
        AND p_lineage->'body_free'='true'::jsonb
        AND jsonb_typeof(p_lineage->'source_input')='object'
        AND (p_lineage->'source_input') ?& ARRAY['source_input_id','source_input_version',
            'source_input_bundle_commitment','source_owner_user_id','source_recorded_at']
        AND (p_lineage->'source_input') - ARRAY['source_input_id','source_input_version',
            'source_input_bundle_commitment','source_owner_user_id','source_recorded_at']='{}'::jsonb
        AND p_lineage#>>'{source_input,source_input_id}' ~ '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'
        AND p_lineage#>>'{source_input,source_owner_user_id}' ~ '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'
        AND p_lineage#>>'{source_input,source_input_version}'='emlis.current_input_bundle.v1'
        AND p_lineage#>>'{source_input,source_input_bundle_commitment}' ~ '^sha256:[0-9a-f]{64}$'
        AND p_lineage#>>'{source_input,source_recorded_at}' ~
            '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?(Z|\+00:00)$'
        AND jsonb_typeof(p_lineage->'selected_texts')='object'
        AND (p_lineage->'selected_texts') ?& ARRAY['source_version','source_commitment']
        AND (p_lineage->'selected_texts') - ARRAY['source_version','source_commitment']='{}'::jsonb
        AND p_lineage#>>'{selected_texts,source_version}'='piece.selected_texts.v1'
        AND p_lineage#>>'{selected_texts,source_commitment}' ~ '^sha256:[0-9a-f]{64}$',false);
$$;

CREATE FUNCTION public.piece_selected_texts_draft_state_valid(p_state jsonb)
RETURNS boolean LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
    SELECT coalesce(jsonb_typeof(p_state)='object' AND p_state ?& ARRAY['original','lineage']
        AND p_state - ARRAY['original','lineage']='{}'::jsonb
        AND jsonb_typeof(p_state->'original')='object'
        AND public.piece_selected_texts_lineage_valid(p_state->'lineage'),false);
$$;

CREATE FUNCTION public.piece_lock_selected_texts_draft(p_owner uuid,p_lineage jsonb)
RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path=pg_catalog AS $$
DECLARE
    resolved jsonb;
BEGIN
    IF NOT public.piece_selected_texts_lineage_valid(p_lineage)
       OR p_lineage#>>'{source_input,source_owner_user_id}' IS DISTINCT FROM p_owner::text THEN
        RAISE EXCEPTION 'PIECE_CONFLICT';
    END IF;
    resolved := public.piece_selected_texts_binding(p_owner,
        (p_lineage#>>'{source_input,source_input_id}')::uuid,
        p_lineage#>>'{selected_texts,source_commitment}');
    IF resolved IS NULL
       OR (p_lineage#>>'{source_input,source_recorded_at}')::timestamptz IS DISTINCT FROM
          (resolved#>>'{original,created_at}')::timestamp AT TIME ZONE 'UTC' THEN
        RAISE EXCEPTION 'PIECE_CONFLICT';
    END IF;
    RETURN resolved->'original';
EXCEPTION WHEN invalid_datetime_format OR datetime_field_overflow THEN
    RAISE EXCEPTION 'PIECE_CONFLICT';
END;
$$;

REVOKE ALL ON FUNCTION public.piece_selected_texts_lineage_valid(jsonb),
    public.piece_selected_texts_draft_state_valid(jsonb), public.piece_lock_selected_texts_draft(uuid,jsonb)
    FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.piece_selected_texts_lineage_valid(jsonb) TO service_role;

DO $checks$
DECLARE
    constraint_name text;
    existing_check text;
    selected_texts_check text;
BEGIN
    FOREACH constraint_name IN ARRAY ARRAY['piece_records_lineage_binding','piece_records_source_stage',
        'piece_records_supplemental_boundary'] LOOP
        SELECT pg_get_expr(c.conbin,c.conrelid) INTO STRICT existing_check FROM pg_constraint c
        WHERE c.conrelid='public.piece_records'::regclass AND c.contype='c' AND c.conname=constraint_name;
        selected_texts_check := $new$source_lineage->>'source_kind' IS NOT DISTINCT FROM 'selected_texts'$new$;
        IF constraint_name='piece_records_lineage_binding' THEN
            selected_texts_check := $new$public.piece_selected_texts_lineage_valid(source_lineage)
                AND source_lineage->>'piece_source_lineage_version'=source_lineage_version
                AND source_lineage#>>'{source_input,source_input_id}'=source_input_id
                AND source_lineage#>>'{source_input,source_input_version}'=source_input_version
                AND source_lineage#>>'{source_input,source_input_bundle_commitment}'=source_input_bundle_commitment
                AND source_lineage#>>'{source_input,source_owner_user_id}'=owner_user_id::text$new$;
        END IF;
        EXECUTE format('ALTER TABLE public.piece_records DROP CONSTRAINT %1$I,
            ADD CONSTRAINT %1$I CHECK ((CASE WHEN source_lineage->>''source_kind''=''selected_texts''
                THEN (%3$s) ELSE (%2$s) END) IS TRUE)',
            constraint_name,existing_check,selected_texts_check);
    END LOOP;
END;
$checks$;


-- Keep the existing quota, idempotency and visibility owners. Check the selected
-- material again at each write, while the source, plan and draft are locked.
DO $piece_writers$
DECLARE
    signature text;
    definition text;
    anchor text;
    old_boundary text;
    new_boundary text;
    old_guard text := $old$public.piece_deep_insight_draft_state_valid(p_expected_source_state) OR (jsonb_typeof(p_expected_source_state)$old$;
    old_thread text := $old$        IF r.source_lineage->>'source_kind'='deep_insight_record_answer' THEN$old$;
    old_source text := $old$               OR source_thread.source_snapshot IS DISTINCT FROM source_snapshot$old$;
    selected_thread text := $new$        IF r.source_lineage->>'source_kind'='selected_texts' THEN
            IF tier NOT IN ('plus','premium') OR p_expected_subscription_tier IS DISTINCT FROM tier
               OR NOT public.piece_selected_texts_draft_state_valid(p_expected_source_state)
               OR r.source_lineage IS DISTINCT FROM p_expected_source_state->'lineage' THEN
                RAISE EXCEPTION 'PIECE_CONFLICT';
            END IF;
            IF public.piece_lock_selected_texts_draft(p_owner_user_id,r.source_lineage)
                IS DISTINCT FROM source_snapshot THEN RAISE EXCEPTION 'PIECE_CONFLICT'; END IF;
        ELSIF r.source_lineage->>'source_kind'='deep_insight_record_answer' THEN$new$;
BEGIN
    FOREACH signature IN ARRAY ARRAY[
        'public.piece_issue_preview_v2(uuid,text,text,jsonb,integer,text,jsonb)',
        'public.piece_mutate_preview_visual_v2(uuid,uuid,bigint,jsonb,jsonb,text,text,jsonb)',
        'public.piece_save_with_image_quota_v2(uuid,uuid,bigint,text,text,text,text,text,text,jsonb,boolean,boolean)'
    ] LOOP
        definition := pg_get_functiondef(signature::regprocedure);
        FOREACH anchor IN ARRAY ARRAY[old_guard,old_thread,old_source] LOOP
            IF (length(definition)-length(replace(definition,anchor,'')))<>length(anchor) THEN
                RAISE EXCEPTION 'PIECE_SELECTED_TEXTS_WRITER_PRECONDITION %', signature;
            END IF;
        END LOOP;
        definition := replace(definition,old_guard,
            'public.piece_selected_texts_draft_state_valid(p_expected_source_state) OR '||old_guard);
        definition := replace(definition,old_thread,selected_thread);
        -- The old refined route could otherwise consume an excluded answer.
        EXECUTE replace(definition,old_source,old_source||$new$
               OR EXISTS (SELECT FROM public.emlis_thread_events a
                   WHERE a.thread_id=source_thread.id AND a.kind='ANSWER' AND a.payload ? 'include_in_piece')
               OR public.piece_eius_selection_required(p_owner_user_id,source_thread.original_emotion_id,r.created_at)$new$);
    END LOOP;
    -- The low-level compatibility writer remains callable and must independently
    -- reject an invalid typed issue or replay, including a mismatched old shape.
    definition := pg_get_functiondef('public.piece_issue_preview_v2(uuid,text,text,jsonb,integer)'::regprocedure);
    old_boundary := $old$            replayed := true;
        ELSE$old$;
    new_boundary := $new$            IF coalesce(r.source_lineage->>'source_kind','')='selected_texts'
               OR coalesce(p_record#>>'{source_lineage,source_kind}','')='selected_texts' THEN
                IF r.source_lineage IS DISTINCT FROM p_record->'source_lineage' THEN
                    RAISE EXCEPTION 'PIECE_CONFLICT';
                END IF;
                PERFORM public.piece_lock_selected_texts_draft(p_owner_user_id,r.source_lineage);
                IF r.expires_at<=clock_timestamp() THEN RAISE EXCEPTION 'PIECE_PREVIEW_EXPIRED'; END IF;
            END IF;
            replayed := true;
        ELSE$new$;
    IF (length(definition)-length(replace(definition,old_boundary,'')))<>length(old_boundary) THEN
        RAISE EXCEPTION 'PIECE_SELECTED_TEXTS_ISSUE_REPLAY_PRECONDITION';
    END IF;
    definition := replace(definition,old_boundary,new_boundary);
    old_boundary := $old$            at_time := clock_timestamp();
            INSERT INTO public.piece_records$old$;
    new_boundary := $new$            IF p_record#>>'{source_lineage,source_kind}'='selected_texts' THEN
                PERFORM public.piece_lock_selected_texts_draft(p_owner_user_id,p_record->'source_lineage');
            END IF;
            at_time := clock_timestamp();
            INSERT INTO public.piece_records$new$;
    IF (length(definition)-length(replace(definition,old_boundary,'')))<>length(old_boundary) THEN
        RAISE EXCEPTION 'PIECE_SELECTED_TEXTS_ISSUE_PRECONDITION';
    END IF;
    EXECUTE replace(definition,old_boundary,new_boundary);
END;
$piece_writers$;

NOTIFY pgrst, 'reload schema';
COMMIT;
