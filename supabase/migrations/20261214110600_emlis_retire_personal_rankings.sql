-- Emlis: retire only personal boards after API 852acbf9 and worker 866a46c7.
-- Never remove saved rows, rank_emotions, rank_user_emotions or ranking_range_start.
-- If rolling the services back, restore these routines first with the companion rollback SQL.
SET LOCAL lock_timeout = '2s';
SET LOCAL statement_timeout = '15s';

DO $guard$
BEGIN
    IF EXISTS (
        SELECT FROM (VALUES
            ('rank_input_count', '7987c729e5cb64942fc7065e918611be'),
            ('rank_input_count_v2', 'e59bbddeea6752885d89e5915768d5b0'),
            ('rank_input_length', '1d6d499a680c12a962f9b88afae9ea51'),
            ('rank_input_length_v2', 'af4c53738b1ed6d4a5010485f191e65e'),
            ('rank_login_streak', 'bd53ed150295dbd4a42304da2b11a9cc'),
            ('rank_mymodel_discoveries', 'e52416834e3061918825523962004251'),
            ('rank_mymodel_resonances', 'f010b1cee9e6c31d5d0fe5375f28d4cd'),
            ('rank_mymodel_used', 'eb8de9c2b98cfcc90a279cd6f215e8f0'),
            ('rank_mymodel_used_v2', '9cd2988073af8e093c75879ab53b5a20'),
            ('rank_mymodel_views', '3c53fd729adefce13fbfae3d388a576d')
        ) AS retired(name, expected)
        JOIN pg_catalog.pg_proc p ON p.oid =
            pg_catalog.to_regprocedure('public.' || retired.name || '(text,integer)')
        WHERE pg_catalog.md5(replace(p.prosrc, chr(13) || chr(10), chr(10))) <> retired.expected
    ) THEN
        RAISE EXCEPTION 'A personal ranking function changed since review';
    END IF;

    IF EXISTS (
        SELECT FROM pg_catalog.pg_proc p
        WHERE p.prokind IN ('f', 'p')
          AND NOT (p.pronamespace = 'public'::regnamespace AND p.proname IN (
              'rank_input_count',
              'rank_input_count_v2',
              'rank_input_length',
              'rank_input_length_v2',
              'rank_login_streak',
              'rank_mymodel_discoveries',
              'rank_mymodel_resonances',
              'rank_mymodel_used',
              'rank_mymodel_used_v2',
              'rank_mymodel_views'
          ))
          AND p.prosrc ~ 'rank_(input_|mymodel_|login_)'
    ) THEN
        RAISE EXCEPTION 'References to personal rankings still exist';
    END IF;

    IF to_regprocedure('public.rank_emotions(text)') IS NULL
       OR to_regprocedure('public.rank_user_emotions(uuid,text)') IS NULL
       OR to_regprocedure('public.ranking_range_start(text)') IS NULL THEN
        RAISE EXCEPTION 'Required emotion routines not present';
    END IF;
END
$guard$;

DROP FUNCTION IF EXISTS public.rank_input_count_v2(text, integer) RESTRICT;
DROP FUNCTION IF EXISTS public.rank_input_length_v2(text, integer) RESTRICT;
DROP FUNCTION IF EXISTS public.rank_mymodel_used_v2(text, integer) RESTRICT;
DROP FUNCTION IF EXISTS public.rank_input_count(text, integer) RESTRICT;
DROP FUNCTION IF EXISTS public.rank_input_length(text, integer) RESTRICT;
DROP FUNCTION IF EXISTS public.rank_login_streak(text, integer) RESTRICT;
DROP FUNCTION IF EXISTS public.rank_mymodel_discoveries(text, integer) RESTRICT;
DROP FUNCTION IF EXISTS public.rank_mymodel_resonances(text, integer) RESTRICT;
DROP FUNCTION IF EXISTS public.rank_mymodel_used(text, integer) RESTRICT;
DROP FUNCTION IF EXISTS public.rank_mymodel_views(text, integer) RESTRICT;
