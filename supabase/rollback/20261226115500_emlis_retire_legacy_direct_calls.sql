-- Restore exact earlier execute grants only for the listed legacy functions.
GRANT EXECUTE ON FUNCTION public.account_status_summary(p_target_user_id uuid) TO PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.account_status_summary_v1(p_target_user_id uuid) TO PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.account_status_summary_v2(p_target_user_id uuid) TO PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.emlis_cloud_pattern_commit(p_input_id uuid, p_token uuid, p_revision text, p_structures jsonb) TO service_role;
GRANT EXECUTE ON FUNCTION public.emlis_cloud_pattern_snapshot(p_input_id uuid, p_token uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.emlis_consent_daily_activity(p_activity_date date, p_tz text) TO service_role;
GRANT EXECUTE ON FUNCTION public.mymodel_qna_list_v1(p_viewer_user_id uuid, p_target_user_id uuid, p_effective_tier text, p_limit integer) TO service_role;
GRANT EXECUTE ON FUNCTION public.mymodel_qna_unread_v1(p_viewer_user_id uuid, p_target_user_id uuid, p_effective_tier text) TO service_role;
GRANT EXECUTE ON FUNCTION public.piece_apply_legacy_reaction(p_source_id uuid, p_expected_owner uuid, p_viewer_id uuid, p_canonical_id text, p_q_key text, p_operation text, p_echo jsonb) TO service_role;
GRANT EXECUTE ON FUNCTION public.piece_increment_legacy_metric(p_q_key text, p_q_instance_id text, p_field text, p_delta integer) TO service_role;
GRANT EXECUTE ON FUNCTION public.refresh_daily_global_activity(p_activity_date date, p_tz text) TO PUBLIC, anon, authenticated, service_role;
NOTIFY pgrst, 'reload schema';
