-- Only the backend reader may use the consent-filtered projection.
-- Do not expose the underlying visibility view to API roles.
DO $check$
DECLARE
    fn constant regprocedure := 'public.emlis_consent_emotion_feed(uuid,integer)'::regprocedure;
    old_acl aclitem[];
    old_body text;
BEGIN
    PERFORM set_config('lock_timeout','3s',true);
    SELECT p.proacl, p.prosrc INTO STRICT old_acl, old_body
    FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_language l ON p.prolang=l.oid
    WHERE p.oid=fn AND p.proowner='postgres'::regrole AND NOT p.prosecdef
      AND l.lanname='plpgsql' AND p.provolatile='s' AND p.prokind='f'
      AND p.prorettype='jsonb'::regtype AND NOT p.proretset
      AND p.proconfig=ARRAY['search_path=pg_catalog'] AND p.pronargdefaults=0;
    IF old_body IS DISTINCT FROM $reviewed$
DECLARE result jsonb;
BEGIN
  IF p_viewer_user_id IS NULL OR p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 200 THEN
    RAISE EXCEPTION 'FOLLOW_VISIBILITY_INVALID';
  END IF;
  IF (emlis_health_consent.server_status(p_viewer_user_id)->>'granted')::boolean IS NOT TRUE THEN
    RAISE EXCEPTION 'health_consent_required' USING ERRCODE='42501';
  END IF;
  SELECT coalesce(jsonb_agg(jsonb_build_object(
    'id', f.id, 'viewer_user_id', f.viewer_user_id, 'owner_user_id', f.owner_user_id,
    'owner_name', f.owner_name, 'items', f.items, 'created_at', f.created_at
  ) ORDER BY f.created_at DESC,f.id DESC),'[]'::jsonb) INTO result
  FROM (
    SELECT f.id,f.viewer_user_id,f.owner_user_id,f.owner_name,f.items,f.created_at
    FROM public.friend_emotion_feed f
    JOIN public.follow_author_visibility_effective_v1 v
      ON v.follower_user_id=f.viewer_user_id AND v.author_user_id=f.owner_user_id
    WHERE f.viewer_user_id=p_viewer_user_id AND v.can_receive_emotion_notifications
      AND (emlis_health_consent.server_status(f.owner_user_id)->>'granted')::boolean IS TRUE
    ORDER BY f.created_at DESC,f.id DESC LIMIT p_limit
  ) f;
  RETURN result;
END $reviewed$ THEN
        RAISE EXCEPTION 'Unexpected feed definition';
    END IF;
    IF old_acl IS NULL OR EXISTS (
        SELECT 1 FROM aclexplode(old_acl) WHERE grantee NOT IN ('postgres'::regrole, 'service_role'::regrole)
            OR (grantee='service_role'::regrole AND is_grantable)
    ) OR NOT has_function_privilege('service_role',fn,'execute')
      OR has_function_privilege('anon',fn,'execute') OR has_function_privilege('authenticated',fn,'execute')
      OR has_table_privilege('service_role','public.follow_author_visibility_effective_v1','select')
      OR NOT has_function_privilege('postgres','emlis_health_consent.server_status(uuid)','execute')
      OR NOT has_schema_privilege('postgres','emlis_health_consent','usage')
      OR EXISTS (
        SELECT 1 FROM unnest(ARRAY['public.friend_emotion_feed','public.follow_author_visibility_effective_v1',
             'public.myprofile_links','public.follow_author_visibility_overrides','public.friend_notification_settings',
             'public.user_blocks']) AS t(name)
        WHERE NOT has_table_privilege('postgres',t.name,'select')
      ) OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='postgres' AND (rolbypassrls OR rolsuper))
    THEN RAISE EXCEPTION 'Unexpected feed privileges'; END IF;

    ALTER FUNCTION public.emlis_consent_emotion_feed(uuid,integer) SECURITY DEFINER;

    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_proc p WHERE p.oid=fn AND p.prosecdef
         AND p.proowner='postgres'::regrole AND p.proacl=old_acl AND p.prosrc=old_body
         AND p.proconfig=ARRAY['search_path=pg_catalog'])
    THEN RAISE EXCEPTION 'Unexpected feed change'; END IF;
END $check$;
