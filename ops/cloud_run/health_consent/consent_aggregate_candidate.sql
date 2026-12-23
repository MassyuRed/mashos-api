-- Verified migration; apply only with coordinated release or expose to clients.
-- New service-only functions leave legacy function names, owners, ACLs and
-- definitions untouched. Switching callers and cached results is separate.
BEGIN;

CREATE FUNCTION public.emlis_consent_emotion_feed(p_viewer_user_id uuid, p_limit integer)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $fn$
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
END $fn$;

CREATE FUNCTION public.emlis_consent_daily_activity(p_activity_date date DEFAULT NULL, p_tz text DEFAULT 'Asia/Tokyo')
RETURNS public.daily_global_activity LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog AS $fn$
DECLARE d date; start_at timestamptz; end_at timestamptz; result public.daily_global_activity;
BEGIN
  d := COALESCE(p_activity_date,(now() AT TIME ZONE p_tz)::date);
  start_at := d::timestamp AT TIME ZONE p_tz;
  end_at := (d+1)::timestamp AT TIME ZONE p_tz;
  INSERT INTO public.daily_global_activity(activity_date,tz,emotion_users,reflection_view_count,echo_count,discovery_count,created_at,updated_at)
  VALUES (d,p_tz,
    (SELECT count(DISTINCT e.user_id) FROM public.emotions e WHERE e.created_at>=start_at AND e.created_at<end_at
      AND (emlis_health_consent.server_status(e.user_id)->>'granted')::boolean IS TRUE),
    (SELECT count(*) FROM public.mymodel_qna_view_logs x WHERE x.created_at>=start_at AND x.created_at<end_at
      AND (emlis_health_consent.server_status(x.viewer_user_id)->>'granted')::boolean IS TRUE
      AND (emlis_health_consent.server_status(x.target_user_id)->>'granted')::boolean IS TRUE),
    (SELECT count(*) FROM public.mymodel_qna_echoes x WHERE x.created_at>=start_at AND x.created_at<end_at
      AND (emlis_health_consent.server_status(x.viewer_user_id)->>'granted')::boolean IS TRUE
      AND (emlis_health_consent.server_status(x.target_user_id)->>'granted')::boolean IS TRUE),
    (SELECT count(*) FROM public.mymodel_qna_discovery_logs x WHERE x.created_at>=start_at AND x.created_at<end_at
      AND (emlis_health_consent.server_status(x.viewer_user_id)->>'granted')::boolean IS TRUE
      AND (emlis_health_consent.server_status(x.target_user_id)->>'granted')::boolean IS TRUE),now(),now())
  ON CONFLICT (activity_date,tz) DO UPDATE SET emotion_users=excluded.emotion_users,
    reflection_view_count=excluded.reflection_view_count, echo_count=excluded.echo_count,
    discovery_count=excluded.discovery_count, updated_at=now()
  RETURNING * INTO result;
  RETURN result;
END $fn$;

CREATE FUNCTION public.emlis_consent_account_summary(p_target_user_id uuid)
RETURNS TABLE(user_id uuid,login_days_total integer,login_streak_max integer,input_count_total integer,
  input_chars_total integer,mymodel_questions_total integer,mymodel_views_total integer,
  mymodel_resonances_total integer,mymodel_discoveries_total integer)
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $fn$
BEGIN
  IF p_target_user_id IS NULL OR (emlis_health_consent.server_status(p_target_user_id)->>'granted')::boolean IS NOT TRUE THEN
    RAISE EXCEPTION 'health_consent_required' USING ERRCODE='42501';
  END IF;
  RETURN QUERY WITH days AS (
    SELECT l.login_date, l.login_date-(row_number() OVER (ORDER BY l.login_date))::integer AS grp
    FROM public.user_login_days l WHERE l.user_id=p_target_user_id
  ), streaks AS (SELECT count(*)::integer AS n FROM days GROUP BY grp),
  inputs AS (SELECT * FROM public.user_input_totals(p_target_user_id,NULL))
  SELECT p_target_user_id,(SELECT count(*)::integer FROM days),
    (SELECT coalesce(max(n),0)::integer FROM streaks),
    coalesce((SELECT i.input_count FROM inputs i),0),coalesce((SELECT i.input_chars FROM inputs i),0),
    (SELECT count(*)::integer FROM public.mymodel_create_answers q WHERE q.user_id=p_target_user_id),
    (SELECT count(*)::integer FROM public.mymodel_qna_view_logs v WHERE v.target_user_id=p_target_user_id
      AND (emlis_health_consent.server_status(v.viewer_user_id)->>'granted')::boolean IS TRUE),
    (SELECT count(*)::integer FROM public.mymodel_qna_resonance_logs r WHERE r.target_user_id=p_target_user_id
      AND (emlis_health_consent.server_status(r.viewer_user_id)->>'granted')::boolean IS TRUE),
    (SELECT count(*)::integer FROM public.mymodel_qna_discovery_logs x WHERE x.target_user_id=p_target_user_id
      AND (emlis_health_consent.server_status(x.viewer_user_id)->>'granted')::boolean IS TRUE);
END $fn$;

REVOKE ALL ON FUNCTION public.emlis_consent_emotion_feed(uuid,integer),public.emlis_consent_daily_activity(date,text),
  public.emlis_consent_account_summary(uuid) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.emlis_consent_emotion_feed(uuid,integer),public.emlis_consent_daily_activity(date,text),
  public.emlis_consent_account_summary(uuid) TO service_role;
COMMIT;
