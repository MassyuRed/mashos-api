-- An original-only Piece draft can use its owner's still-readable saved
-- record after the Emlis observation's generation tier has changed. The
-- archived result authenticates the source boundary, never the Piece text.
BEGIN;

CREATE FUNCTION public.piece_saved_original_lineage_valid(p_lineage jsonb)
RETURNS boolean LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
    SELECT coalesce(
        jsonb_typeof(p_lineage)='object'
        AND p_lineage ?& ARRAY['handoff_contract_version','piece_source_lineage_version','source_kind',
            'source_input','semantic_source_roles','archived_observation_id','access_tier','body_free']
        AND p_lineage - ARRAY['handoff_contract_version','piece_source_lineage_version','source_kind',
            'source_input','semantic_source_roles','archived_observation_id','access_tier','body_free']='{}'::jsonb
        AND p_lineage->>'handoff_contract_version'='cocolon.cross_core.source_handoff.v1'
        AND p_lineage->>'piece_source_lineage_version'='piece.source_lineage.v1'
        AND p_lineage->>'source_kind'='saved_original'
        AND p_lineage->'semantic_source_roles'='["original_input"]'::jsonb
        AND p_lineage->>'archived_observation_id' ~ '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'
        AND p_lineage->>'access_tier' IN ('free','plus','premium')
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
            '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?(Z|\+00:00)$',false);
$$;

CREATE FUNCTION public.piece_lock_saved_original_draft(p_owner uuid,p_lineage jsonb)
RETURNS public.emlis_input_threads LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path=pg_catalog AS $$
DECLARE
    source_id uuid;
    parent public.emotions;
    tier text;
    thread public.emlis_input_threads;
    observation public.emlis_thread_events;
BEGIN
    IF NOT public.piece_saved_original_lineage_valid(p_lineage)
       OR p_lineage#>>'{source_input,source_owner_user_id}' IS DISTINCT FROM p_owner::text THEN
        RAISE EXCEPTION 'PIECE_CONFLICT';
    END IF;
    source_id := (p_lineage#>>'{source_input,source_input_id}')::uuid;
    SELECT e.* INTO parent FROM public.emotions e WHERE e.id=source_id AND e.user_id=p_owner FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'PIECE_NOT_FOUND'; END IF;
    SELECT subscription_tier INTO tier FROM public.profiles WHERE id=p_owner FOR SHARE;
    tier := CASE WHEN tier IN ('plus','premium') THEN tier ELSE 'free' END;
    IF p_lineage->>'access_tier' IS DISTINCT FROM tier THEN RAISE EXCEPTION 'PIECE_CONFLICT'; END IF;
    SELECT t.* INTO thread FROM public.emlis_input_threads t
        WHERE t.original_emotion_id=source_id AND t.user_id=p_owner FOR SHARE;
    IF NOT FOUND
       OR thread.source_snapshot IS DISTINCT FROM public.emlis_parent_source(parent)
       OR parent.created_at AT TIME ZONE 'UTC' IS DISTINCT FROM
            (p_lineage#>>'{source_input,source_recorded_at}')::timestamptz
       OR thread.state <> 'COMPLETED' OR thread.issued_count <> 0
       OR thread.active_operation_id IS NOT NULL OR thread.active_attempt_id IS NOT NULL
       OR thread.latest_answer_event_id IS NOT NULL OR thread.current_meaning_event_id IS NOT NULL
       OR thread.data->>'runtime_profile' IS DISTINCT FROM 'q3.plan.sequential.v1'
       OR thread.data->>'response_profile' IS DISTINCT FROM 'natural_reply.v1'
       OR thread.data->>'body_state' IS DISTINCT FROM 'FINAL'
       OR thread.data->>'failure_code' IS NOT NULL
       OR (thread.data->>'evaluated_tier' IN ('free','plus','premium') AND
            thread.data->>'evaluated_tier' <> tier) IS NOT TRUE
       OR thread.last_observation_event_id::text IS DISTINCT FROM p_lineage->>'archived_observation_id' THEN
        RAISE EXCEPTION 'PIECE_CONFLICT';
    END IF;

    SELECT e.* INTO observation FROM public.emlis_thread_events e
        WHERE e.thread_id=thread.id AND e.id=thread.last_observation_event_id FOR SHARE;
    IF NOT FOUND OR observation.kind <> 'OBSERVATION' OR observation.round_index <> 0
       OR observation.payload->>'stage' IS DISTINCT FROM 'INITIAL'
       OR observation.payload->>'source_prefix_ref' IS DISTINCT FROM thread.source_prefix_ref
       OR observation.payload#>>'{artifact,schema_version}' IS DISTINCT FROM 'cocolon.emlis.recipient_reply.v1'
       OR observation.operation_id IS NULL OR observation.attempt_id IS NULL
       OR observation.operation_id::text IS DISTINCT FROM thread.data->>'operation_id'
       OR observation.attempt_id::text IS DISTINCT FROM thread.data->>'attempt_id'
       OR EXISTS(SELECT 1 FROM public.emlis_thread_events e WHERE e.thread_id=thread.id AND
            (e.kind IN ('ANSWER','MEANING_UPDATE','QUESTION','TERMINAL')
             OR e.payload->>'stage'='INTERPRETATION_CORRECTION'
             OR (e.kind='OBSERVATION' AND e.id<>observation.id))) THEN
        RAISE EXCEPTION 'PIECE_CONFLICT';
    END IF;
    PERFORM 1 FROM public.emlis_thread_events e WHERE e.thread_id=thread.id AND e.kind='OPERATION'
        AND e.operation_id=observation.operation_id AND e.attempt_id=observation.attempt_id
        AND e.seq>observation.seq AND e.payload->>'status'='COMPLETED'
        AND e.payload->>'failure_code' IS NULL FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'PIECE_CONFLICT'; END IF;
    IF public.emlis_parent_visible(parent.created_at,tier,clock_timestamp()) IS NOT TRUE THEN
        RAISE EXCEPTION 'PIECE_NOT_FOUND';
    END IF;
    RETURN thread;
EXCEPTION WHEN invalid_datetime_format OR datetime_field_overflow THEN
    RAISE EXCEPTION 'PIECE_CONFLICT';
END;
$$;

REVOKE ALL ON FUNCTION public.piece_saved_original_lineage_valid(jsonb),
    public.piece_lock_saved_original_draft(uuid,jsonb) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.piece_saved_original_lineage_valid(jsonb) TO service_role;

DO $piece_constraints$
DECLARE
    constraint_name text;
    existing_check text;
    saved_original_check text;
BEGIN
    FOREACH constraint_name IN ARRAY ARRAY['piece_records_lineage_binding','piece_records_source_stage',
        'piece_records_supplemental_boundary'] LOOP
        SELECT pg_get_expr(c.conbin,c.conrelid) INTO STRICT existing_check FROM pg_constraint c
        WHERE c.conrelid='public.piece_records'::regclass AND c.contype='c' AND c.conname=constraint_name;
        saved_original_check := $check$source_lineage->>'source_kind' IS NOT DISTINCT FROM 'saved_original'$check$;
        IF constraint_name='piece_records_lineage_binding' THEN
            saved_original_check := $check$public.piece_saved_original_lineage_valid(source_lineage)
                AND source_lineage->>'piece_source_lineage_version'=source_lineage_version
                AND source_lineage#>>'{source_input,source_input_id}'=source_input_id
                AND source_lineage#>>'{source_input,source_input_version}'=source_input_version
                AND source_lineage#>>'{source_input,source_input_bundle_commitment}'=source_input_bundle_commitment
                AND source_lineage#>>'{source_input,source_owner_user_id}'=owner_user_id::text$check$;
        END IF;
        EXECUTE format('ALTER TABLE public.piece_records DROP CONSTRAINT %1$I,
            ADD CONSTRAINT %1$I CHECK (((%2$s) OR (%3$s)) IS TRUE)',
            constraint_name,existing_check,saved_original_check);
    END LOOP;
END;
$piece_constraints$;

DO $piece_writers$
DECLARE
    signature text;
    definition text;
    existing_thread text := $old$        ELSIF p_expected_source_state IS NOT NULL THEN
            SELECT t.* INTO source_thread FROM public.emlis_input_threads t$old$;
    typed_thread text := $new$        ELSIF r.source_lineage->>'source_kind'='saved_original' THEN
            IF p_expected_source_state IS NULL OR p_expected_subscription_tier IS DISTINCT FROM tier
               OR r.source_lineage IS DISTINCT FROM p_expected_source_state->'lineage' THEN
                RAISE EXCEPTION 'PIECE_CONFLICT';
            END IF;
            source_thread := public.piece_lock_saved_original_draft(p_owner_user_id,r.source_lineage);
            IF source_thread.id::text IS DISTINCT FROM p_expected_source_state->>'thread_id'
               OR source_thread.revision::text IS DISTINCT FROM p_expected_source_state->>'thread_revision' THEN
                RAISE EXCEPTION 'PIECE_CONFLICT';
            END IF;
$new$;
    existing_issue_replay text := $old$            replayed := true;
        ELSE$old$;
    typed_issue_replay text := $new$            IF r.source_lineage->>'source_kind'='saved_original'
               OR p_record#>>'{source_lineage,source_kind}'='saved_original' THEN
                IF r.source_lineage IS DISTINCT FROM p_record->'source_lineage' THEN
                    RAISE EXCEPTION 'PIECE_CONFLICT';
                END IF;
                PERFORM public.piece_lock_saved_original_draft(p_owner_user_id,r.source_lineage);
                IF r.expires_at<=clock_timestamp() THEN RAISE EXCEPTION 'PIECE_PREVIEW_EXPIRED'; END IF;
            END IF;
$new$;
    existing_issue text := $old$            at_time := clock_timestamp();
            INSERT INTO public.piece_records$old$;
    typed_issue text := $new$            IF p_record#>>'{source_lineage,source_kind}'='saved_original' THEN
                PERFORM public.piece_lock_saved_original_draft(p_owner_user_id,p_record->'source_lineage');
            END IF;
$new$;
BEGIN
    FOREACH signature IN ARRAY ARRAY[
        'public.piece_issue_preview_v2(uuid,text,text,jsonb,integer,text,jsonb)',
        'public.piece_save_v2(uuid,uuid,bigint,text,text,text,text,text,text,jsonb,boolean)',
        'public.piece_mutate_preview_visual_v2(uuid,uuid,bigint,jsonb,jsonb,text,text,jsonb)'
    ] LOOP
        definition := pg_get_functiondef(signature::regprocedure);
        IF (length(definition)-length(replace(definition,existing_thread,'')))<>length(existing_thread) THEN
            RAISE EXCEPTION 'PIECE_SAVED_ORIGINAL_WRITER_PRECONDITION';
        END IF;
        EXECUTE replace(definition,existing_thread,typed_thread||existing_thread);
    END LOOP;

    definition := pg_get_functiondef('public.piece_issue_preview_v2(uuid,text,text,jsonb,integer)'::regprocedure);
    IF (length(definition)-length(replace(definition,existing_issue_replay,'')))<>length(existing_issue_replay)
       OR (length(definition)-length(replace(definition,existing_issue,'')))<>length(existing_issue) THEN
        RAISE EXCEPTION 'PIECE_SAVED_ORIGINAL_ISSUE_PRECONDITION';
    END IF;
    EXECUTE replace(replace(definition,existing_issue_replay,typed_issue_replay||existing_issue_replay),
        existing_issue,typed_issue||existing_issue);
END;
$piece_writers$;

COMMIT;
