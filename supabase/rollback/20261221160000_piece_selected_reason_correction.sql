-- Restore the previous three Piece write checks. No saved rows or grants change.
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
BEGIN
    FOREACH signature IN ARRAY ARRAY[
        'public.piece_issue_preview_v2(uuid,text,text,jsonb,integer,text,jsonb)',
        'public.piece_mutate_preview_visual_v2(uuid,uuid,bigint,jsonb,jsonb,text,text,jsonb)',
        'public.piece_save_with_image_quota_v2(uuid,uuid,bigint,text,text,text,text,text,text,jsonb,boolean,boolean)'
    ] LOOP
        definition := pg_get_functiondef(signature::regprocedure);
        arm := split_part(split_part(definition,marker,2),boundary,1);
        IF cardinality(string_to_array(definition,marker))<>2
            OR md5(arm)<>(CASE WHEN signature LIKE 'public.piece_issue_preview_v2(%' THEN '2b8b933476aafc9381636f0bb25ce9dc' ELSE '6fa904f5e2bbd6d3087a868e36d10a63' END) THEN
            RAISE EXCEPTION 'PIECE_SELECTED_REASON_DEFINITION_CHANGED';
        END IF;
        updated := split_part(arm,$start$                BEGIN -- selected reason scope
$start$,2);
        updated := split_part(updated,'                        -- Preserve both claims',1)
            ||item_start||split_part(split_part(updated,item_start,2),$stop$                        END IF; -- selected reason
$stop$,1)
            ||item_end||split_part(split_part(updated,item_end,2),$finish$                END; -- selected reason scope
$finish$,1);
        IF md5(updated)<>('6bcd408c70a302a78f3076addf11abe2') THEN
            RAISE EXCEPTION 'PIECE_SELECTED_REASON_REWRITE_FAILED';
        END IF;
        EXECUTE replace(definition,marker||arm,marker||updated);
    END LOOP;
END;
$migration$;
COMMIT;
