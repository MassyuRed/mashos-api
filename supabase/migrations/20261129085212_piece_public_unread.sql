-- Use the existing per-viewer read records for published Piece posts.
-- PRODUCTION_APPLICATION_REQUIRES_SEPARATE_MASH_APPROVAL
BEGIN;

CREATE FUNCTION public.piece_read_public_unread_v2(
    p_viewer_user_id uuid, p_piece_ids uuid[], p_feed_limit integer
)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog
AS $read_state$
    WITH visible AS NOT MATERIALIZED (
        SELECT r.id, r.public_id, r.owner_user_id, r.updated_at AS published_at
        FROM public.piece_records r
        JOIN public.emotions e ON e.user_id=r.owner_user_id AND e.is_secret IS FALSE
         AND e.id=CASE WHEN r.source_input_id ~ '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'
                       THEN r.source_input_id::uuid END
        WHERE r.lifecycle_status='saved' AND r.visibility_scope='public'
          AND (p_piece_ids IS NULL OR r.id=ANY(p_piece_ids))
          AND ((p_piece_ids IS NULL AND r.owner_user_id=p_viewer_user_id)
               OR (r.owner_user_id<>p_viewer_user_id AND EXISTS (
               SELECT 1 FROM public.follow_author_visibility_effective_v1 v
               WHERE v.follower_user_id=p_viewer_user_id AND v.author_user_id=r.owner_user_id
                 AND v.can_view_pieces
          )))
    ), candidates AS (
        SELECT f.*
        FROM visible f
        -- Match the current public feed's latest native candidates.
        ORDER BY f.published_at DESC, f.public_id
        LIMIT CASE WHEN p_piece_ids IS NULL THEN least(p_feed_limit, 101)
                   ELSE cardinality(p_piece_ids) END
    ), states AS (
        SELECT f.*, f.owner_user_id<>p_viewer_user_id AND NOT EXISTS (
            SELECT 1 FROM public.piece_record_reads reads
            WHERE reads.piece_id=f.id AND reads.viewer_user_id=p_viewer_user_id
        ) AS is_new
        FROM candidates f
    )
    SELECT CASE WHEN p_piece_ids IS NULL THEN jsonb_build_object(
        'items', coalesce((SELECT jsonb_agg(jsonb_build_object(
            'public_id', s.public_id, 'owner_user_id', s.owner_user_id,
            'published_at', s.published_at, 'is_new', s.is_new
        ) ORDER BY s.published_at DESC, s.public_id) FROM states s), '[]'::jsonb)
    ) ELSE jsonb_build_object(
        'eligible_ids', coalesce((SELECT jsonb_agg(s.public_id ORDER BY s.public_id) FROM states s), '[]'::jsonb),
        'unread_ids', coalesce((SELECT jsonb_agg(s.public_id ORDER BY s.public_id) FROM states s WHERE s.is_new), '[]'::jsonb)
    ) END;
$read_state$;

CREATE FUNCTION public.piece_mark_public_read_v2(p_viewer_user_id uuid, p_piece_id uuid)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog
AS $mark_read$
DECLARE
    target_owner_id uuid;
    target_source_id uuid;
    target_public_id text;
BEGIN
    -- Use the publication and resonance lock order: Piece, source, follow.
    SELECT r.owner_user_id,
           CASE WHEN r.source_input_id ~ '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'
                THEN r.source_input_id::uuid END,
           r.public_id
    INTO target_owner_id, target_source_id, target_public_id
    FROM public.piece_records r
    WHERE r.id=p_piece_id AND r.lifecycle_status='saved' AND r.visibility_scope='public'
    FOR SHARE OF r;
    IF NOT FOUND THEN RAISE EXCEPTION 'PIECE_NOT_FOUND'; END IF;

    PERFORM 1 FROM public.emotions e
    WHERE e.id=target_source_id AND e.user_id=target_owner_id AND e.is_secret IS FALSE
    FOR SHARE OF e;
    IF NOT FOUND THEN RAISE EXCEPTION 'PIECE_NOT_FOUND'; END IF;

    IF target_owner_id=p_viewer_user_id THEN
        RETURN target_public_id;
    END IF;

    PERFORM 1 FROM public.myprofile_links l
    WHERE l.owner_user_id=target_owner_id AND l.viewer_user_id=p_viewer_user_id
    FOR UPDATE OF l;
    IF NOT FOUND OR NOT EXISTS (
        SELECT 1 FROM public.follow_author_visibility_effective_v1 v
        WHERE v.author_user_id=target_owner_id AND v.follower_user_id=p_viewer_user_id AND v.can_view_pieces
    ) THEN
        RAISE EXCEPTION 'PIECE_NOT_FOUND';
    END IF;

    INSERT INTO public.piece_record_reads(piece_id, viewer_user_id) VALUES (p_piece_id, p_viewer_user_id)
    ON CONFLICT (piece_id, viewer_user_id) DO NOTHING;
    RETURN target_public_id;
END;
$mark_read$;

REVOKE ALL ON FUNCTION public.piece_read_public_unread_v2(uuid,uuid[],integer),
    public.piece_mark_public_read_v2(uuid,uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.piece_read_public_unread_v2(uuid,uuid[],integer),
    public.piece_mark_public_read_v2(uuid,uuid) TO service_role;

COMMIT;
