-- Resolve a device only while it has one current profile owner.
CREATE FUNCTION public.emotion_notification_unique_tokens(p_recipient_ids uuid[])
RETURNS jsonb
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = ''
AS $$
    SELECT coalesce(jsonb_agg(jsonb_build_object('user_id', p.id, 'token', btrim(p.push_token))), '[]'::jsonb)
    FROM public.profiles AS p
    WHERE cardinality(p_recipient_ids) BETWEEN 1 AND 200
      AND p.id = ANY(p_recipient_ids)
      AND p.push_enabled IS DISTINCT FROM false
      AND nullif(btrim(p.push_token), '') IS NOT NULL
      AND NOT EXISTS (
          SELECT 1 FROM public.profiles AS other
          WHERE other.id <> p.id AND btrim(other.push_token) = btrim(p.push_token)
      );
$$;

REVOKE ALL ON FUNCTION public.emotion_notification_unique_tokens(uuid[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.emotion_notification_unique_tokens(uuid[]) TO service_role;
NOTIFY pgrst, 'reload schema';
