-- Retire unused client access to the empty legacy avatar bucket.
-- No bucket, storage object, profile data, or policy for any other bucket is removed.
SET LOCAL lock_timeout = '2s';
SET LOCAL statement_timeout = '15s';

DO $guard$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_class
        WHERE oid = 'storage.objects'::regclass AND relrowsecurity
    ) THEN
        RAISE EXCEPTION 'Storage RLS must be enabled';
    END IF;
    IF EXISTS (SELECT 1 FROM storage.objects WHERE bucket_id = 'avatars')
       OR EXISTS (SELECT 1 FROM public.profiles WHERE avatar_url LIKE '%/avatars/%') THEN
        RAISE EXCEPTION 'Legacy avatar storage is in use. Review before retirement.';
    END IF;
END
$guard$;

DROP POLICY IF EXISTS avatars_public_read ON storage.objects;
DROP POLICY IF EXISTS avatars_insert_own_folder ON storage.objects;
DROP POLICY IF EXISTS avatars_update_own_folder ON storage.objects;
DROP POLICY IF EXISTS avatars_delete_own_folder ON storage.objects;
