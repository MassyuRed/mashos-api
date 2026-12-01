BEGIN;

-- Preserve the appearance identity presented with the first successful save.
-- Existing artifacts need no backfill: the first edit records their old hash.
ALTER TABLE public.piece_records ADD COLUMN save_visual_recipe_hash text
    CHECK (save_visual_recipe_hash IS NULL OR
           (save_visual_recipe_hash ~ '^[0-9a-f]{64}$' AND lifecycle_status IN ('saved','deleted')));

DO $save_replay$
DECLARE
    target regprocedure := 'public.piece_save_v2(uuid,uuid,bigint,text,text,text,text,text,text,jsonb,boolean)'::regprocedure;
    definition text := pg_get_functiondef(target);
    original text := 'OR r.visual_recipe_hash <> p_visual_recipe_hash THEN';
BEGIN
    IF length(definition)-length(replace(definition, original, '')) <> length(original) THEN
        RAISE EXCEPTION 'PIECE_SAVE_VISUAL_HASH_PRECONDITION';
    END IF;
    EXECUTE replace(definition, original,
        'OR coalesce(r.save_visual_recipe_hash,r.visual_recipe_hash) <> p_visual_recipe_hash THEN');
END;
$save_replay$;

CREATE FUNCTION public.piece_set_saved_appearance_v2(
    p_owner_user_id uuid, p_piece_id uuid, p_expected_row_version bigint,
    p_expected_visual_recipe_hash text, p_expected_subscription_tier text,
    p_visual_recipe jsonb, p_visual_recipe_hash text
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog SET row_security = off AS $appearance$
DECLARE
    piece public.piece_records%ROWTYPE;
    tier text;
BEGIN
    IF p_owner_user_id IS NULL OR p_owner_user_id='00000000-0000-0000-0000-000000000000'::uuid THEN
        RAISE EXCEPTION 'PIECE_AUTH_REQUIRED';
    END IF;
    IF p_piece_id IS NULL OR coalesce(p_expected_row_version,0)<1
       OR coalesce(p_expected_visual_recipe_hash,'') !~ '^[0-9a-f]{64}$'
       OR coalesce(p_visual_recipe_hash,'') !~ '^[0-9a-f]{64}$'
       OR coalesce(p_expected_subscription_tier,'') NOT IN ('free','plus','premium')
       OR jsonb_typeof(p_visual_recipe) IS DISTINCT FROM 'object' THEN
        RAISE EXCEPTION 'PIECE_REQUEST_INVALID';
    END IF;
    SELECT * INTO piece FROM public.piece_records
        WHERE id=p_piece_id AND owner_user_id=p_owner_user_id AND lifecycle_status='saved' FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'PIECE_NOT_FOUND'; END IF;
    IF piece.row_version IS DISTINCT FROM p_expected_row_version
       OR piece.visual_recipe_hash IS DISTINCT FROM p_expected_visual_recipe_hash THEN
        RAISE EXCEPTION 'PIECE_CONFLICT';
    END IF;
    SELECT subscription_tier INTO tier FROM public.profiles WHERE id=p_owner_user_id FOR SHARE;
    tier := CASE WHEN tier IN ('free','plus','premium') THEN tier ELSE 'free' END;
    IF tier IS DISTINCT FROM p_expected_subscription_tier THEN RAISE EXCEPTION 'PIECE_CONFLICT'; END IF;

    IF piece.visual_recipe IS DISTINCT FROM p_visual_recipe
       OR piece.visual_recipe_hash IS DISTINCT FROM p_visual_recipe_hash THEN
        -- updated_at is the public feed's publication clock. A private image
        -- decision must neither move a published post nor make it look new.
        UPDATE public.piece_records
           SET save_visual_recipe_hash=coalesce(piece.save_visual_recipe_hash,piece.visual_recipe_hash),
               visual_recipe=p_visual_recipe, visual_recipe_hash=p_visual_recipe_hash,
               row_version=piece.row_version+1
         WHERE id=piece.id AND owner_user_id=p_owner_user_id
         RETURNING * INTO piece;
    END IF;
    RETURN jsonb_build_object('piece_id',piece.id,'row_version',piece.row_version,
                              'visual_recipe_hash',piece.visual_recipe_hash);
END;
$appearance$;

DO $appearance_acl$
DECLARE
    target regprocedure := 'public.piece_set_saved_appearance_v2(uuid,uuid,bigint,text,text,jsonb,text)'::regprocedure;
    granted_role name;
BEGIN
    REVOKE ALL ON FUNCTION public.piece_set_saved_appearance_v2(uuid,uuid,bigint,text,text,jsonb,text)
        FROM PUBLIC, anon, authenticated, service_role;
    FOR granted_role IN
        SELECT DISTINCT role.rolname
        FROM pg_catalog.pg_proc proc
        CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(proc.proacl,
            pg_catalog.acldefault('f',proc.proowner))) acl
        JOIN pg_catalog.pg_roles role ON role.oid=acl.grantee
        WHERE proc.oid=target AND acl.grantee<>proc.proowner
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM %I',target,granted_role);
    END LOOP;
    GRANT EXECUTE ON FUNCTION public.piece_set_saved_appearance_v2(uuid,uuid,bigint,text,text,jsonb,text)
        TO service_role;
END;
$appearance_acl$;

COMMIT;
