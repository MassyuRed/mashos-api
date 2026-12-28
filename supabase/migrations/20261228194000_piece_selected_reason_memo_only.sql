-- Compare only the authorized thought and the selected answer ranges.
-- Preserve the full original for freshness, owner and checkpoint validation.
-- No DML and no replacement of function identities, ownership or grants.
DO $migration$
DECLARE
    signature text;
    fn oid;
    definition text;
    original text;
    changed text;
    before_clause constant text := $old$pair_blocks := CASE WHEN effective_item->>'operation'='REVISE'
                                    THEN jsonb_build_array(source_snapshot->>'memo',source_snapshot->>'memo_action',pair_edit[2])
                                    ELSE jsonb_build_array((source_snapshot->>'memo')||(source_snapshot->>'memo_action'),
                                        pair_edit[2],pair_answer) END;$old$;
    after_clause constant text := $new$IF nullif(btrim(source_snapshot->>'memo'),'') IS NULL THEN
                                    RAISE EXCEPTION 'PIECE_CONFLICT';
                                END IF;
                                pair_blocks := CASE WHEN effective_item->>'operation'='REVISE'
                                    THEN jsonb_build_array(source_snapshot->>'memo',pair_edit[2])
                                    ELSE jsonb_build_array(source_snapshot->>'memo',pair_edit[2],pair_answer) END;$new$;
BEGIN
    FOREACH signature IN ARRAY ARRAY[
        'public.piece_issue_preview_v2(uuid,text,text,jsonb,integer,text,jsonb)',
        'public.piece_mutate_preview_visual_v2(uuid,uuid,bigint,jsonb,jsonb,text,text,jsonb)',
        'public.piece_save_with_image_quota_v2(uuid,uuid,bigint,text,text,text,text,text,text,jsonb,boolean,boolean)'
    ] LOOP
        fn := signature::regprocedure;
        SELECT pg_get_functiondef(oid), prosrc INTO STRICT definition, original FROM pg_proc WHERE oid=fn;
        IF cardinality(string_to_array(original,before_clause)) <> 2 OR position(after_clause in original) > 0 THEN
            RAISE EXCEPTION 'PIECE_SELECTED_REASON_DEFINITION_CHANGED';
        END IF;
        EXECUTE replace(definition,before_clause,after_clause);
        SELECT prosrc INTO STRICT changed FROM pg_proc WHERE oid=fn;
        IF changed IS DISTINCT FROM replace(original,before_clause,after_clause) THEN
            RAISE EXCEPTION 'PIECE_SELECTED_REASON_PROJECTION_FAILED';
        END IF;
    END LOOP;
END
$migration$;
