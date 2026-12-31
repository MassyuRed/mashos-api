-- Retire in-app publication only. Private originals, previews, image usage,
-- deletion/export receipts and unrelated Q&A rows remain owned by the same
-- accounts. The immutable image-use ledger also covers images of former
-- posts. It contains no post body and is intentionally independent of deletes.
-- One statement so a failure (including an unexpected dependency) undoes
-- every change. Apply only after retiring the public API and its consumers.
DO $retire_publication$
DECLARE
    save_rpc constant regprocedure := 'public.piece_save_with_image_quota_v2(uuid,uuid,bigint,text,text,text,text,text,text,jsonb,boolean,boolean)'::regprocedure;
    report_rpc constant regprocedure := 'public.moderation_submit_content_report_v1(uuid,text,text,uuid,text,text,text)'::regprocedure;
    author_rpc constant regprocedure := 'public.follow_author_visibility_patch_v1(uuid,uuid,boolean,boolean)'::regprocedure;
    viewer_rpc constant regprocedure := 'public.follow_reception_patch_v1(uuid,uuid,boolean,boolean)'::regprocedure;
    definition text;
    anchor text;
    first_branch integer;
    next_branch integer;
    private_count bigint;
    public_count bigint;
    removed bigint;
BEGIN
    PERFORM pg_catalog.set_config('lock_timeout', '3s', true);
    PERFORM pg_catalog.set_config('search_path', 'pg_catalog', true);
    PERFORM pg_catalog.set_config('row_security', 'off', true);

    -- No writes between inventory, disabling publication and deletion.
    -- Fail rather than acting on a partial view under RLS.
    LOCK TABLE public.piece_records, public.piece_record_reads,
        public.piece_record_resonances, public.piece_record_metrics,
        public.mymodel_reflections, public.content_reports,
        public.follow_author_visibility_overrides, public.friend_notification_settings
        IN ACCESS EXCLUSIVE MODE;

    IF (SELECT md5(prosrc) FROM pg_proc WHERE oid=save_rpc) IS DISTINCT FROM '746a080b6116ebf70ce5d799f44c7f77'
       OR (SELECT md5(prosrc) FROM pg_proc WHERE oid=report_rpc) IS DISTINCT FROM 'f60dfdd6cb5568306bafd67c194f27a0'
       OR (SELECT md5(prosrc) FROM pg_proc WHERE oid=author_rpc) IS DISTINCT FROM '4ce37a9758c0543b22c6b3d4dffe3e92'
       OR (SELECT md5(prosrc) FROM pg_proc WHERE oid=viewer_rpc) IS DISTINCT FROM 'b6bf15c813f6f70f1ab61a027448a600'
       OR EXISTS (SELECT FROM public.mymodel_reflections WHERE source_type='emotion_generated')
       OR EXISTS (SELECT FROM public.content_reports WHERE target_type='piece_post')
       OR EXISTS (SELECT FROM pg_trigger WHERE tgrelid='public.piece_records'::regclass AND NOT tgisinternal)
       OR EXISTS (SELECT FROM pg_constraint WHERE confrelid='public.piece_records'::regclass
                     AND conrelid NOT IN ('public.piece_record_reads'::regclass,
                                          'public.piece_record_metrics'::regclass,
                                          'public.piece_record_resonances'::regclass))
    THEN
        RAISE EXCEPTION 'Publication retirement prerequisites changed; review before retrying';
    END IF;
    SELECT count(*) FILTER (WHERE visibility_scope='private'),
           count(*) FILTER (WHERE visibility_scope='public')
      INTO private_count, public_count FROM public.piece_records;

    -- Both save entry points use this validator. Check at entry, before
    -- idempotency replay, quota accounting or draft mutation. Preserve the
    -- reviewed source/consent checks and the existing owner and EXECUTE ACL.
    definition := pg_get_functiondef(save_rpc);
    anchor := $old$visibility NOT IN ('private','public')$old$;
    IF array_length(string_to_array(definition,anchor),1) IS DISTINCT FROM 2 THEN
        RAISE EXCEPTION 'Unexpected Piece save validator';
    END IF;
    EXECUTE replace(definition,anchor,$new$visibility IS DISTINCT FROM 'private'$new$);

    -- Keep all other reporting targets, including an owner's own private
    -- preview and image. Do not leave a runtime dependency on a retired RPC.
    definition := pg_get_functiondef(report_rpc);
    first_branch := strpos(definition,$old$WHEN 'piece_post' THEN$old$);
    next_branch := strpos(definition,$old$WHEN 'emlis_reply' THEN$old$);
    IF first_branch=0 OR next_branch<=first_branch THEN
        RAISE EXCEPTION 'Unexpected moderation dispatch';
    END IF;
    EXECUTE left(definition,first_branch-1) || substr(definition,next_branch);
    ALTER TABLE public.content_reports
        ADD CONSTRAINT content_reports_no_piece_post CHECK (target_type <> 'piece_post');

    -- Former Q&A and generated reflections share this legacy base. Only
    -- emotion_generated used the retired posting route. Never drop the
    -- shared base, the private reader, or Q&A/discovery/echo data.
    ALTER TABLE public.mymodel_reflections
        ADD CONSTRAINT mymodel_reflections_no_piece_post CHECK (source_type <> 'emotion_generated');

    -- Old callers still pass both switches. Leave the four-argument RPCs
    -- and their return shape intact. Emotion controls and defaults remain
    -- independent; the two discontinued flags return false even without a row.
    definition := pg_get_functiondef(author_rpc);
    definition := replace(definition,'coalesce(p_can_view_pieces, true)','false');
    definition := replace(definition,'coalesce(p_can_view_pieces, current_choice.can_view_pieces)','false');
    IF strpos(definition,'coalesce(p_can_view_pieces,')<>0 THEN
        RAISE EXCEPTION 'Unexpected author preference writer';
    END IF;
    EXECUTE definition;
    definition := pg_get_functiondef(viewer_rpc);
    definition := replace(definition,'coalesce(p_receive_piece_posts, true)','false');
    definition := replace(definition,'coalesce(p_receive_piece_posts, current_choice.receive_piece_posts)','false');
    IF strpos(definition,'coalesce(p_receive_piece_posts,')<>0 THEN
        RAISE EXCEPTION 'Unexpected viewer preference writer';
    END IF;
    EXECUTE definition;

    UPDATE public.follow_author_visibility_overrides SET can_view_pieces=false WHERE can_view_pieces;
    UPDATE public.friend_notification_settings SET receive_piece_posts=false WHERE receive_piece_posts;
    ALTER TABLE public.follow_author_visibility_overrides
        ALTER COLUMN can_view_pieces SET DEFAULT false,
        ADD CONSTRAINT follow_author_no_piece_publication CHECK (can_view_pieces IS FALSE);
    ALTER TABLE public.friend_notification_settings
        ALTER COLUMN receive_piece_posts SET DEFAULT false,
        ADD CONSTRAINT friend_no_piece_publication CHECK (receive_piece_posts IS FALSE);

    -- Retain the exact follow, block and emotion logic and invoker privileges.
    definition := pg_get_viewdef('public.follow_author_visibility_effective_v1'::regclass, true);
    IF strpos(definition, 'COALESCE(o.can_view_pieces, true) AS can_view_pieces')=0
       OR strpos(definition, 'COALESCE(n.receive_piece_posts, true) AS receive_piece_posts')=0 THEN
        RAISE EXCEPTION 'Unexpected effective follow view';
    END IF;
    definition := replace(definition,'COALESCE(o.can_view_pieces, true)','false');
    definition := replace(definition,'COALESCE(n.receive_piece_posts, true)','false');
    EXECUTE 'CREATE OR REPLACE VIEW public.follow_author_visibility_effective_v1 '
         || 'WITH (security_invoker=true) AS ' || definition;

    DROP FUNCTION public.emlis_piece_account_counts(uuid,uuid),
        public.piece_read_public_unread_v2(uuid,uuid[],integer),
        public.piece_read_public_feed_v2(uuid,uuid,boolean,text,integer),
        public.piece_mark_public_read_v2(uuid,uuid),
        public.piece_read_resonance_feed_v2(uuid,uuid,boolean,text,integer),
        public.piece_read_resonance_history_v2(uuid,text,integer,bigint,timestamptz,timestamptz),
        public.piece_set_resonance_v2(uuid,uuid,boolean),
        public.piece_set_visibility_v2(uuid,uuid,bigint,text),
        public.follow_piece_receivable_owner_ids_v1(uuid,uuid[]),
        public.follow_piece_visible_owner_ids_v1(uuid,uuid[]),
        public.piece_apply_legacy_reaction(uuid,uuid,uuid,text,text,text,jsonb),
        public.piece_increment_legacy_metric(text,text,text,integer)
        RESTRICT;
    DROP VIEW public.pieces_v2_staging, public.pieces, public.piece_reads,
        public.piece_metrics, public.piece_view_logs, public.piece_resonance_logs RESTRICT;
    DROP INDEX public.piece_records_public_feed_idx RESTRICT;
    DROP TABLE public.piece_record_reads, public.piece_record_resonances,
        public.piece_record_metrics RESTRICT;

    -- No conversion of posts into private images and no deletion by owner,
    -- source diary, public_id or timestamp. Private rows also have public_id.
    DELETE FROM public.piece_records WHERE visibility_scope='public';
    GET DIAGNOSTICS removed = ROW_COUNT;
    ALTER TABLE public.piece_records
        DROP CONSTRAINT piece_records_visibility_scope_check,
        ADD CONSTRAINT piece_records_visibility_scope_check CHECK (visibility_scope IS NOT DISTINCT FROM 'private');
    IF removed<>public_count OR (SELECT count(*) FROM public.piece_records)<>private_count
       OR EXISTS (SELECT FROM public.piece_records WHERE visibility_scope IS DISTINCT FROM 'private')
    THEN
        RAISE EXCEPTION 'Unexpected Piece retirement result';
    END IF;
    PERFORM pg_notify('pgrst','reload schema');
END
$retire_publication$;
