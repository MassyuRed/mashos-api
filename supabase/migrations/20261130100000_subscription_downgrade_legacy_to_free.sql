CREATE FUNCTION public.subscription_downgrade_legacy_to_free(p_user_id uuid)
RETURNS text
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
DECLARE
    current_tier text;
    revoked_count integer;
BEGIN
    SELECT p.subscription_tier INTO current_tier
    FROM public.profiles AS p
    WHERE p.id = p_user_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RETURN 'profile_missing';
    END IF;

    -- Store-backed plans are maintained by receipt verification and webhooks.
    IF EXISTS (
        SELECT 1 FROM public.subscription_entitlements AS e
        WHERE e.user_id = p_user_id
          AND NOT (e.store = 'unknown' AND e.source = 'manual_internal_test')
          AND e.status NOT IN ('expired', 'revoked')
          AND NOT (
              e.status IN ('active', 'grace_period', 'cancelled')
              AND e.expires_at IS NOT NULL AND e.expires_at <= now()
          )
    ) THEN
        RETURN 'store_managed';
    END IF;

    UPDATE public.subscription_entitlements
    SET status = 'revoked', auto_renew = false, updated_at = now()
    WHERE user_id = p_user_id
      AND store = 'unknown' AND source = 'manual_internal_test'
      AND status NOT IN ('expired', 'revoked');
    GET DIAGNOSTICS revoked_count = ROW_COUNT;

    IF current_tier = 'free' AND revoked_count = 0 THEN
        RETURN 'already_free';
    END IF;

    UPDATE public.profiles SET subscription_tier = 'free'
    WHERE id = p_user_id;
    RETURN 'changed';
END;
$$;

REVOKE ALL ON FUNCTION public.subscription_downgrade_legacy_to_free(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.subscription_downgrade_legacy_to_free(uuid) TO service_role;
NOTIFY pgrst, 'reload schema';
