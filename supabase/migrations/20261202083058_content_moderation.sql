BEGIN;

CREATE TABLE public.user_blocks (
    blocker_user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    blocked_user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    PRIMARY KEY (blocker_user_id, blocked_user_id),
    CHECK (blocker_user_id <> blocked_user_id)
);
CREATE INDEX user_blocks_reverse_pair ON public.user_blocks(blocked_user_id, blocker_user_id);

CREATE TABLE public.content_reports (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    reporter_user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    target_user_id uuid REFERENCES auth.users(id) ON DELETE SET NULL,
    target_type text NOT NULL CHECK (target_type IN (
        'piece_post', 'user', 'emlis_reply', 'piece_preview', 'piece_saved',
        'deep_insight_question', 'watashi_map'
    )),
    target_id text NOT NULL CHECK (char_length(target_id) BETWEEN 1 AND 160),
    reason text NOT NULL CHECK (reason IN ('harassment', 'inappropriate', 'spam', 'privacy', 'other')),
    details text CHECK (char_length(details) <= 1000),
    reported_text text CHECK (char_length(reported_text) <= 12000),
    created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    reviewed_at timestamptz,
    UNIQUE (reporter_user_id, target_type, target_id, reason)
);
CREATE INDEX content_reports_pending ON public.content_reports(created_at, id) WHERE reviewed_at IS NULL;
CREATE INDEX content_reports_target_user ON public.content_reports(target_user_id);

ALTER TABLE public.user_blocks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.content_reports ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.user_blocks, public.content_reports FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, DELETE ON public.user_blocks TO service_role;
GRANT SELECT, INSERT ON public.content_reports TO service_role;

CREATE SCHEMA moderation_internal;
REVOKE ALL ON SCHEMA moderation_internal FROM PUBLIC, anon, authenticated, service_role;
GRANT USAGE ON SCHEMA moderation_internal TO service_role;

CREATE FUNCTION moderation_internal.lock_pair(p_first uuid, p_second uuid)
RETURNS void LANGUAGE sql VOLATILE SECURITY INVOKER SET search_path=pg_catalog AS $$
    SELECT pg_advisory_xact_lock(hashtextextended(
        'emlis-moderation:' || least(p_first,p_second)::text || ':' || greatest(p_first,p_second)::text, 0));
$$;
REVOKE ALL ON FUNCTION moderation_internal.lock_pair(uuid,uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION moderation_internal.lock_pair(uuid,uuid) TO service_role;

CREATE FUNCTION moderation_internal.reject_blocked_relationship()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
    first_id uuid := (to_jsonb(NEW)->>TG_ARGV[0])::uuid;
    second_id uuid := (to_jsonb(NEW)->>TG_ARGV[1])::uuid;
BEGIN
    -- Use the same transaction lock as block/unblock. An earlier in-flight
    -- follow is removed by block, and a later follow observes the block.
    PERFORM moderation_internal.lock_pair(first_id, second_id);
    IF EXISTS (
        SELECT 1 FROM public.user_blocks b
        WHERE (b.blocker_user_id, b.blocked_user_id) IN ((first_id, second_id), (second_id, first_id))
    ) THEN
        RAISE SQLSTATE '42501' USING MESSAGE='relationship_unavailable';
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION moderation_internal.reject_blocked_relationship()
    FROM PUBLIC, anon, authenticated, service_role;

CREATE TRIGGER moderation_keep_blocks_on_myprofile_links
    BEFORE INSERT OR UPDATE OF viewer_user_id, owner_user_id ON public.myprofile_links
    FOR EACH ROW EXECUTE FUNCTION moderation_internal.reject_blocked_relationship('viewer_user_id','owner_user_id');
CREATE TRIGGER moderation_keep_blocks_on_follow_requests
    BEFORE INSERT OR UPDATE OF requester_user_id, target_user_id ON public.follow_requests
    FOR EACH ROW EXECUTE FUNCTION moderation_internal.reject_blocked_relationship('requester_user_id','target_user_id');
CREATE TRIGGER moderation_keep_blocks_on_myprofile_requests
    BEFORE INSERT OR UPDATE OF requester_user_id, requested_user_id ON public.myprofile_requests
    FOR EACH ROW EXECUTE FUNCTION moderation_internal.reject_blocked_relationship('requester_user_id','requested_user_id');
CREATE TRIGGER moderation_keep_blocks_on_friend_requests
    BEFORE INSERT OR UPDATE OF requester_user_id, requested_user_id ON public.friend_requests
    FOR EACH ROW EXECUTE FUNCTION moderation_internal.reject_blocked_relationship('requester_user_id','requested_user_id');
CREATE TRIGGER moderation_keep_blocks_on_friendships
    BEFORE INSERT OR UPDATE OF user_id, friend_user_id ON public.friendships
    FOR EACH ROW EXECUTE FUNCTION moderation_internal.reject_blocked_relationship('user_id','friend_user_id');
CREATE TRIGGER moderation_keep_blocks_on_friend_links
    BEFORE INSERT OR UPDATE OF user_id, friend_user_id ON public.friend_links
    FOR EACH ROW EXECUTE FUNCTION moderation_internal.reject_blocked_relationship('user_id','friend_user_id');

-- Feed, direct emotion-feed RLS, Piece reads, and native resonance already
-- share this effective follower view. Preserve all existing author controls.
CREATE OR REPLACE VIEW public.follow_author_visibility_effective_v1
WITH (security_invoker=true) AS
SELECT l.owner_user_id AS author_user_id, l.viewer_user_id AS follower_user_id,
       coalesce(o.can_view_pieces, true) AS can_view_pieces,
       coalesce(o.can_receive_emotion_notifications, true) AS can_receive_emotion_notifications
FROM public.myprofile_links l
LEFT JOIN public.follow_author_visibility_overrides o
       ON o.author_user_id=l.owner_user_id AND o.follower_user_id=l.viewer_user_id
WHERE NOT EXISTS (
    SELECT 1 FROM public.user_blocks b
    WHERE (b.blocker_user_id, b.blocked_user_id) IN (
        (l.viewer_user_id, l.owner_user_id), (l.owner_user_id, l.viewer_user_id)
    )
);

CREATE FUNCTION public.moderation_set_user_block_v1(p_user_id uuid, p_target_user_id uuid, p_blocked boolean)
RETURNS boolean LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
    IF p_user_id IS NULL OR p_target_user_id IS NULL OR p_user_id=p_target_user_id OR p_blocked IS NULL THEN
        RAISE SQLSTATE '22023' USING MESSAGE='invalid_block_target';
    END IF;
    PERFORM moderation_internal.lock_pair(p_user_id,p_target_user_id);
    IF NOT p_blocked THEN
        DELETE FROM public.user_blocks WHERE blocker_user_id=p_user_id AND blocked_user_id=p_target_user_id;
        RETURN true;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.profiles p WHERE p.id=p_target_user_id) THEN
        RAISE SQLSTATE 'P0002' USING MESSAGE='moderation_target_not_found';
    END IF;
    INSERT INTO public.user_blocks(blocker_user_id,blocked_user_id)
    VALUES (p_user_id,p_target_user_id) ON CONFLICT DO NOTHING;

    DELETE FROM public.myprofile_links WHERE (viewer_user_id, owner_user_id) IN (
        (p_user_id,p_target_user_id),(p_target_user_id,p_user_id));
    DELETE FROM public.follow_requests WHERE (requester_user_id, target_user_id) IN (
        (p_user_id,p_target_user_id),(p_target_user_id,p_user_id));
    DELETE FROM public.myprofile_requests WHERE status='pending' AND (requester_user_id, requested_user_id) IN (
        (p_user_id,p_target_user_id),(p_target_user_id,p_user_id));
    DELETE FROM public.friend_requests WHERE status='pending' AND (requester_user_id, requested_user_id) IN (
        (p_user_id,p_target_user_id),(p_target_user_id,p_user_id));
    DELETE FROM public.friend_links WHERE (user_id, friend_user_id) IN (
        (p_user_id,p_target_user_id),(p_target_user_id,p_user_id));
    DELETE FROM public.friendships WHERE (user_id, friend_user_id) IN (
        (p_user_id,p_target_user_id),(p_target_user_id,p_user_id));
    RETURN true;
END;
$$;

CREATE FUNCTION public.moderation_read_user_blocks_v1(p_user_id uuid)
RETURNS jsonb LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
    SELECT coalesce(jsonb_agg(jsonb_build_object(
        'user_id', b.blocked_user_id, 'display_name', p.display_name, 'created_at', b.created_at
    ) ORDER BY b.created_at DESC, b.blocked_user_id), '[]'::jsonb)
    FROM public.user_blocks b
    LEFT JOIN public.profiles p ON p.id=b.blocked_user_id
    WHERE b.blocker_user_id=p_user_id;
$$;

CREATE FUNCTION public.moderation_blocked_user_ids_v1(p_user_id uuid, p_target_user_id uuid DEFAULT NULL)
RETURNS jsonb LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
    SELECT coalesce(jsonb_agg(other.id ORDER BY other.id), '[]'::jsonb)
    FROM (
        SELECT CASE WHEN b.blocker_user_id=p_user_id THEN b.blocked_user_id ELSE b.blocker_user_id END AS id
        FROM public.user_blocks b
        WHERE (b.blocker_user_id=p_user_id AND (p_target_user_id IS NULL OR b.blocked_user_id=p_target_user_id))
           OR (b.blocked_user_id=p_user_id AND (p_target_user_id IS NULL OR b.blocker_user_id=p_target_user_id))
        GROUP BY 1
    ) other;
$$;

CREATE FUNCTION public.moderation_submit_content_report_v1(
    p_reporter_id uuid, p_target_type text, p_target_id text, p_target_uuid uuid,
    p_reason text, p_details text, p_legacy_readable_text text
)
RETURNS boolean LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
DECLARE
    target_user_id uuid;
    report_target_id text := p_target_id;
    report_text text;
BEGIN
    IF EXISTS (SELECT 1 FROM public.content_reports r
        WHERE r.reporter_user_id=p_reporter_id AND r.target_type=p_target_type
          AND r.target_id=p_target_id AND r.reason=p_reason)
    THEN
        RETURN true;
    END IF;

    CASE p_target_type
    WHEN 'user' THEN
        SELECT p.id, p.display_name INTO target_user_id, report_text
        FROM public.profiles p WHERE p.id=p_target_uuid AND p.id<>p_reporter_id
          AND public.moderation_blocked_user_ids_v1(p_reporter_id,p.id)='[]'::jsonb;
    WHEN 'piece_post' THEN
        IF p_legacy_readable_text IS NOT NULL THEN
            SELECT r.owner_user_id,p_legacy_readable_text INTO target_user_id,report_text
            FROM public.pieces r WHERE r.id=p_target_uuid AND r.is_active
              AND r.source_type='emotion_generated' AND r.status IN ('ready','published');
        ELSE
            SELECT r.owner_user_id,r.piece_text INTO target_user_id,report_text
            FROM public.piece_records r
            JOIN public.emotions e ON e.user_id=r.owner_user_id AND e.is_secret IS FALSE
              AND e.id=CASE WHEN r.source_input_id ~ '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'
                            THEN r.source_input_id::uuid END
            WHERE r.id=p_target_uuid AND r.public_id=p_target_id
              AND r.lifecycle_status='saved' AND r.visibility_scope='public';
        END IF;
        IF target_user_id=p_reporter_id OR public.follow_piece_visible_owner_ids_v1(
            p_reporter_id, ARRAY[target_user_id])='[]'::jsonb THEN
            target_user_id := NULL;
        END IF;
    WHEN 'emlis_reply' THEN
        SELECT t.user_id, CASE e.kind WHEN 'QUESTION' THEN e.payload->>'prompt_private'
            ELSE e.payload->>'text' END INTO target_user_id,report_text
        FROM public.emlis_thread_events e
        JOIN public.emlis_input_threads t ON t.id=e.thread_id
        WHERE e.id=p_target_uuid AND t.user_id=p_reporter_id AND e.kind IN ('OBSERVATION','QUESTION');
    WHEN 'piece_preview', 'piece_saved' THEN
        SELECT r.owner_user_id,r.piece_text INTO target_user_id,report_text
        FROM public.piece_records r
        WHERE r.id=p_target_uuid AND r.owner_user_id=p_reporter_id
          AND ((p_target_type='piece_preview' AND r.lifecycle_status='preview_draft' AND r.expires_at>statement_timestamp())
            OR r.lifecycle_status='saved');
    WHEN 'deep_insight_question' THEN
        SELECT q.user_id,q.question_text INTO target_user_id,report_text
        FROM public.deep_insight_questions q WHERE q.id=p_target_uuid AND q.user_id=p_reporter_id;
    WHEN 'watashi_map' THEN
        SELECT a.user_id,a.content_text INTO target_user_id,report_text
        FROM public.analysis_observed_artifacts a WHERE a.id=p_target_uuid AND a.user_id=p_reporter_id
          AND a.source_profile='cumulative.v1';
    ELSE
        RAISE SQLSTATE '22023' USING MESSAGE='invalid_report_target';
    END CASE;

    IF target_user_id IS NULL THEN
        RAISE SQLSTATE 'P0002' USING MESSAGE='moderation_target_not_found';
    END IF;
    INSERT INTO public.content_reports (
        reporter_user_id,target_user_id,target_type,target_id,reason,details,reported_text
    ) VALUES (
        p_reporter_id,target_user_id,p_target_type,report_target_id,p_reason,
        nullif(btrim(p_details),''),left(report_text,12000)
    ) ON CONFLICT (reporter_user_id,target_type,target_id,reason) DO NOTHING;
    RETURN true;
END;
$$;

REVOKE ALL ON FUNCTION public.moderation_set_user_block_v1(uuid,uuid,boolean),
    public.moderation_read_user_blocks_v1(uuid),
    public.moderation_blocked_user_ids_v1(uuid,uuid),
    public.moderation_submit_content_report_v1(uuid,text,text,uuid,text,text,text)
    FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.moderation_set_user_block_v1(uuid,uuid,boolean),
    public.moderation_read_user_blocks_v1(uuid),
    public.moderation_blocked_user_ids_v1(uuid,uuid),
    public.moderation_submit_content_report_v1(uuid,text,text,uuid,text,text,text)
    TO service_role;

NOTIFY pgrst, 'reload schema';
COMMIT;
