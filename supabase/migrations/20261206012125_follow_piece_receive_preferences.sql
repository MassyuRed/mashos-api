-- The follower's own reception preference can narrow a feed. It cannot grant
-- author publication permission or affect directly opened posts.
BEGIN;

ALTER TABLE public.friend_notification_settings
    ADD COLUMN receive_piece_posts boolean NOT NULL DEFAULT true;

CREATE OR REPLACE VIEW public.follow_author_visibility_effective_v1
WITH (security_invoker=true) AS
SELECT l.owner_user_id AS author_user_id, l.viewer_user_id AS follower_user_id,
       coalesce(o.can_view_pieces, true) AS can_view_pieces,
       coalesce(o.can_receive_emotion_notifications, true) AS can_receive_emotion_notifications,
       coalesce(n.receive_piece_posts, true) AS receive_piece_posts
FROM public.myprofile_links l
LEFT JOIN public.follow_author_visibility_overrides o
       ON o.author_user_id=l.owner_user_id AND o.follower_user_id=l.viewer_user_id
LEFT JOIN public.friend_notification_settings n
       ON n.viewer_user_id=l.viewer_user_id AND n.owner_user_id=l.owner_user_id
WHERE NOT EXISTS (
    SELECT 1 FROM public.user_blocks b
    WHERE (b.blocker_user_id, b.blocked_user_id) IN (
        (l.viewer_user_id, l.owner_user_id), (l.owner_user_id, l.viewer_user_id)
    )
);

CREATE FUNCTION public.follow_reception_get_v1(p_viewer_user_id uuid, p_owner_user_id uuid)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $get$
DECLARE result jsonb;
BEGIN
    IF p_viewer_user_id IS NULL OR p_owner_user_id IS NULL OR p_viewer_user_id=p_owner_user_id THEN
        RAISE EXCEPTION 'FOLLOW_VISIBILITY_INVALID';
    END IF;

    SELECT jsonb_build_object(
        'owner_user_id', v.author_user_id,
        'receive_piece_posts', v.receive_piece_posts,
        'receive_emotion_notifications', coalesce(n.is_enabled, true)
    ) INTO result
    FROM public.follow_author_visibility_effective_v1 v
    LEFT JOIN public.friend_notification_settings n
      ON n.viewer_user_id=v.follower_user_id AND n.owner_user_id=v.author_user_id
    WHERE v.follower_user_id=p_viewer_user_id AND v.author_user_id=p_owner_user_id;

    IF NOT FOUND THEN RAISE EXCEPTION 'FOLLOW_RELATION_NOT_FOUND'; END IF;
    RETURN result;
END;
$get$;

CREATE FUNCTION public.follow_reception_patch_v1(
    p_viewer_user_id uuid, p_owner_user_id uuid,
    p_receive_piece_posts boolean, p_receive_emotion_notifications boolean
)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $patch$
DECLARE updated public.friend_notification_settings%ROWTYPE;
BEGIN
    IF p_viewer_user_id IS NULL OR p_owner_user_id IS NULL OR p_viewer_user_id=p_owner_user_id
       OR (p_receive_piece_posts IS NULL AND p_receive_emotion_notifications IS NULL) THEN
        RAISE EXCEPTION 'FOLLOW_VISIBILITY_INVALID';
    END IF;

    PERFORM 1 FROM public.myprofile_links l
    WHERE l.viewer_user_id=p_viewer_user_id AND l.owner_user_id=p_owner_user_id
      AND EXISTS (
          SELECT 1 FROM public.follow_author_visibility_effective_v1 v
          WHERE v.follower_user_id=l.viewer_user_id AND v.author_user_id=l.owner_user_id
      )
    FOR KEY SHARE OF l;
    IF NOT FOUND THEN RAISE EXCEPTION 'FOLLOW_RELATION_NOT_FOUND'; END IF;

    INSERT INTO public.friend_notification_settings AS current_choice
        (viewer_user_id, owner_user_id, receive_piece_posts, is_enabled)
    VALUES (p_viewer_user_id, p_owner_user_id, coalesce(p_receive_piece_posts, true),
            coalesce(p_receive_emotion_notifications, true))
    ON CONFLICT (viewer_user_id, owner_user_id) DO UPDATE SET
        receive_piece_posts=coalesce(p_receive_piece_posts, current_choice.receive_piece_posts),
        is_enabled=coalesce(p_receive_emotion_notifications, current_choice.is_enabled),
        updated_at=now()
    RETURNING * INTO updated;

    RETURN jsonb_build_object(
        'owner_user_id', updated.owner_user_id,
        'receive_piece_posts', updated.receive_piece_posts,
        'receive_emotion_notifications', updated.is_enabled
    );
END;
$patch$;

CREATE FUNCTION public.follow_piece_receivable_owner_ids_v1(
    p_viewer_user_id uuid, p_owner_user_ids uuid[]
)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $piece_viewers$
    SELECT coalesce(jsonb_agg(allowed.author_user_id ORDER BY allowed.author_user_id), '[]'::jsonb)
    FROM (
        SELECT DISTINCT candidate.author_user_id
        FROM unnest(p_owner_user_ids) AS candidate(author_user_id)
        WHERE candidate.author_user_id=p_viewer_user_id
           OR EXISTS (
                SELECT 1 FROM public.follow_author_visibility_effective_v1 v
                WHERE v.follower_user_id=p_viewer_user_id
                  AND v.author_user_id=candidate.author_user_id
                  AND v.can_view_pieces AND v.receive_piece_posts
           )
    ) allowed;
$piece_viewers$;

CREATE OR REPLACE FUNCTION public.piece_read_public_feed_v2(
    p_viewer_user_id uuid, p_target_owner_user_id uuid, p_following_only boolean,
    p_sort text, p_limit integer
) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog
AS $public_feed$
DECLARE result jsonb;
BEGIN
    IF p_viewer_user_id IS NULL THEN RAISE EXCEPTION 'PIECE_AUTH_REQUIRED'; END IF;
    IF p_following_only IS NULL OR p_sort IS NULL OR p_sort NOT IN ('latest', 'oldest')
       OR p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 101 THEN
        RAISE EXCEPTION 'PIECE_REQUEST_INVALID';
    END IF;

    SELECT coalesce(jsonb_agg(jsonb_build_object(
        'public_id', feed.public_id, 'owner_user_id', feed.owner_user_id,
        'body', feed.piece_text, 'published_at', feed.published_at
    ) ORDER BY
        CASE WHEN p_sort='latest' THEN feed.published_at END DESC,
        CASE WHEN p_sort='oldest' THEN feed.published_at END ASC,
        feed.public_id), '[]'::jsonb)
    INTO result
    FROM (
        -- On saved Piece records updated_at is the visibility change time.
        SELECT r.public_id, r.owner_user_id, r.piece_text, r.updated_at AS published_at
        FROM public.piece_records r
        JOIN public.emotions e ON e.user_id=r.owner_user_id AND e.is_secret IS FALSE
         AND e.id=CASE WHEN r.source_input_id ~ '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'
                       THEN r.source_input_id::uuid END
        WHERE r.lifecycle_status='saved' AND r.visibility_scope='public'
          AND (p_target_owner_user_id IS NULL OR r.owner_user_id=p_target_owner_user_id)
          AND (
              (r.owner_user_id=p_viewer_user_id AND
               (p_target_owner_user_id IS NOT NULL OR NOT p_following_only))
              OR EXISTS (
                  SELECT 1 FROM public.follow_author_visibility_effective_v1 v
                  WHERE v.follower_user_id=p_viewer_user_id AND v.author_user_id=r.owner_user_id
                    AND v.can_view_pieces
                    AND (p_target_owner_user_id IS NOT NULL OR v.receive_piece_posts)
              )
          )
        ORDER BY
            CASE WHEN p_sort='latest' THEN r.updated_at END DESC,
            CASE WHEN p_sort='oldest' THEN r.updated_at END ASC,
            r.public_id
        LIMIT p_limit
    ) feed;
    RETURN result;
END;
$public_feed$;

CREATE OR REPLACE FUNCTION public.piece_read_public_unread_v2(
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
                 AND (p_piece_ids IS NOT NULL OR v.receive_piece_posts)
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

REVOKE ALL ON FUNCTION public.follow_reception_get_v1(uuid,uuid),
    public.follow_reception_patch_v1(uuid,uuid,boolean,boolean),
    public.follow_piece_receivable_owner_ids_v1(uuid,uuid[])
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.follow_reception_get_v1(uuid,uuid),
    public.follow_reception_patch_v1(uuid,uuid,boolean,boolean),
    public.follow_piece_receivable_owner_ids_v1(uuid,uuid[])
    TO service_role;

COMMIT;
