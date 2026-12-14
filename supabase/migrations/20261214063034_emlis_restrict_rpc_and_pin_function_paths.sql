-- Emlis: retire unused RPCs, restrict server-only calls and fix name resolution.
-- Preserve all application records, index identities and retained function bodies.
-- Apply with the migration runner's transaction. A busy catalog should fail fast.
SET LOCAL lock_timeout = '2s';
SET LOCAL statement_timeout = '20s';

-- The current name check reads profiles via the API. The retired Q&A ranking
-- returns 410, and the worker calculates Piece counts through its own data path.
-- RESTRICT fails rather than dropping anything that still has a catalog dependency.
DROP FUNCTION IF EXISTS public.rank_mymodel_questions_v2(text, integer) RESTRICT;
DROP FUNCTION IF EXISTS public.rank_mymodel_questions(text, integer) RESTRICT;
DROP FUNCTION IF EXISTS public.is_display_name_available(text, uuid) RESTRICT;

-- These functions qualify all application objects. Only PostgreSQL built-ins
-- need implicit resolution. The auth trigger and service-role RPCs keep their OIDs.
ALTER FUNCTION public.account_status_summary_v1(uuid) SET search_path = pg_catalog;
ALTER FUNCTION public.account_status_summary_v2(uuid) SET search_path = pg_catalog;
ALTER FUNCTION public.cocolon_set_updated_at() SET search_path = pg_catalog;
ALTER FUNCTION public.emlis_ai_greeting_state_touch_updated_at() SET search_path = pg_catalog;
ALTER FUNCTION public.ensure_account_visibility_settings_row() SET search_path = pg_catalog;
ALTER FUNCTION public.ensure_myprofile_code() SET search_path = pg_catalog;
ALTER FUNCTION public.generate_friend_code(integer) SET search_path = pg_catalog;
ALTER FUNCTION public.generate_myprofile_code(integer) SET search_path = pg_catalog;
ALTER FUNCTION public.handle_new_user() SET search_path = pg_catalog;
ALTER FUNCTION public.myprofile_follow_list_v1(uuid, text, integer) SET search_path = pg_catalog;
ALTER FUNCTION public.rank_emotions(text) SET search_path = pg_catalog;
ALTER FUNCTION public.rank_input_count(text, integer) SET search_path = pg_catalog;
ALTER FUNCTION public.rank_input_count_v2(text, integer) SET search_path = pg_catalog;
ALTER FUNCTION public.rank_input_length(text, integer) SET search_path = pg_catalog;
ALTER FUNCTION public.rank_input_length_v2(text, integer) SET search_path = pg_catalog;
ALTER FUNCTION public.rank_login_streak(text, integer) SET search_path = pg_catalog;
ALTER FUNCTION public.rank_mymodel_discoveries(text, integer) SET search_path = pg_catalog;
ALTER FUNCTION public.rank_mymodel_resonances(text, integer) SET search_path = pg_catalog;
ALTER FUNCTION public.rank_mymodel_used(text, integer) SET search_path = pg_catalog;
ALTER FUNCTION public.rank_mymodel_used_v2(text, integer) SET search_path = pg_catalog;
ALTER FUNCTION public.rank_mymodel_views(text, integer) SET search_path = pg_catalog;
ALTER FUNCTION public.rank_user_emotions(uuid, text) SET search_path = pg_catalog;
ALTER FUNCTION public.ranking_range_start(text) SET search_path = pg_catalog;
ALTER FUNCTION public.set_friend_code_on_profiles() SET search_path = pg_catalog;
ALTER FUNCTION public.set_subscription_trial_state_updated_at() SET search_path = pg_catalog;
ALTER FUNCTION public.set_updated_at() SET search_path = pg_catalog;
ALTER FUNCTION public.set_updated_at_myweb_reports() SET search_path = pg_catalog;
ALTER FUNCTION public.tg_friend_request_reads_set_updated_at() SET search_path = pg_catalog;
ALTER FUNCTION public.tg_set_updated_at_global_activity_summaries() SET search_path = pg_catalog;
ALTER FUNCTION public.touch_mymodel_reflections_updated_at() SET search_path = pg_catalog;
ALTER FUNCTION public.user_input_totals(uuid, timestamp with time zone) SET search_path = pg_catalog;

-- New-user setup runs via the auth.users trigger. Account deletion
-- still invokes a worker aggregation. Preserve server access and remove direct calls.
REVOKE EXECUTE ON FUNCTION
    public.handle_new_user(),
    public.rank_mymodel_discoveries(text, integer)
FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION
    public.handle_new_user(),
    public.rank_mymodel_discoveries(text, integer)
TO service_role;

-- Keep the existing trgm operator classes and both memo GIN indexes in place.
DO $move$
BEGIN
    IF EXISTS (SELECT FROM pg_catalog.pg_extension
               WHERE extname = 'pg_trgm' AND extnamespace = 'public'::regnamespace) THEN
        ALTER EXTENSION pg_trgm SET SCHEMA extensions;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_extension
                   WHERE extname = 'pg_trgm' AND extnamespace = 'extensions'::regnamespace) THEN
        RAISE EXCEPTION 'Expected pg_trgm in extensions';
    END IF;
END
$move$;

DO $verify$
DECLARE
    fn regprocedure;
BEGIN
    FOREACH fn IN ARRAY ARRAY[
        'public.handle_new_user()'::regprocedure,
        'public.rank_mymodel_discoveries(text, integer)'::regprocedure
    ] LOOP
        IF has_function_privilege('anon', fn, 'EXECUTE')
           OR has_function_privilege('authenticated', fn, 'EXECUTE')
           OR NOT has_function_privilege('service_role', fn, 'EXECUTE') THEN
            RAISE EXCEPTION 'Unexpected RPC privileges for %', fn;
        END IF;
    END LOOP;
    IF NOT EXISTS (
        SELECT FROM pg_catalog.pg_trigger
        WHERE tgrelid = 'auth.users'::regclass
          AND tgfoid = 'public.handle_new_user()'::regprocedure
          AND tgenabled IN ('O', 'A')
    ) THEN
        RAISE EXCEPTION 'Expected profile creation trigger is not active';
    END IF;
END
$verify$;

NOTIFY pgrst, 'reload schema';
