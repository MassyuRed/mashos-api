BEGIN;

ALTER TABLE public.piece_quota_consumptions
    DROP CONSTRAINT piece_quota_consumptions_reason_check,
    ADD CONSTRAINT piece_quota_consumptions_reason_check
        CHECK (reason IN ('first_saved_record','first_image_use'));

-- Both paths lock the same owner/month and use the post-wait JST clock.
CREATE FUNCTION public.piece_lock_quota_month_v2(p_owner_user_id uuid)
RETURNS timestamptz LANGUAGE plpgsql SET search_path = pg_catalog AS $lock_month$
DECLARE
    at_time timestamptz;
    month_value text;
BEGIN
    LOOP
        at_time := clock_timestamp();
        month_value := to_char(at_time AT TIME ZONE 'Asia/Tokyo','YYYY-MM');
        INSERT INTO public.piece_quota_month_locks(owner_user_id,month_key)
            VALUES (p_owner_user_id,month_value) ON CONFLICT DO NOTHING;
        PERFORM 1 FROM public.piece_quota_month_locks
            WHERE owner_user_id=p_owner_user_id AND month_key=month_value FOR UPDATE;
        at_time := clock_timestamp();
        EXIT WHEN month_value=to_char(at_time AT TIME ZONE 'Asia/Tokyo','YYYY-MM');
    END LOOP;
    RETURN at_time;
END;
$lock_month$;

-- Internal to the two terminals, after acquiring the owner/month lock.
CREATE FUNCTION public.piece_append_quota_consumption_v2(
    p_owner_user_id uuid, p_piece_id uuid, p_tier text, p_at_time timestamptz,
    p_idempotency_key_hash text, p_reason text
) RETURNS uuid LANGUAGE plpgsql SET search_path = pg_catalog AS $append_quota$
DECLARE
    month_value text := to_char(p_at_time AT TIME ZONE 'Asia/Tokyo','YYYY-MM');
    quota_limit integer := CASE p_tier WHEN 'free' THEN 5 ELSE NULL END;
    used_count bigint;
    receipt_id uuid;
BEGIN
    SELECT count(*) INTO used_count FROM public.piece_quota_consumptions
        WHERE owner_user_id=p_owner_user_id AND month_key=month_value;
    IF quota_limit IS NOT NULL AND used_count >= quota_limit THEN
        RAISE EXCEPTION 'PIECE_QUOTA_EXHAUSTED';
    END IF;
    INSERT INTO public.piece_quota_consumptions(owner_user_id,piece_id,month_key,
        subscription_tier_at_consumption,consumed_at,save_idempotency_key_hash,reason)
        VALUES (p_owner_user_id,p_piece_id,month_value,p_tier,p_at_time,p_idempotency_key_hash,p_reason)
        RETURNING consumption_id INTO receipt_id;
    RETURN receipt_id;
END;
$append_quota$;

-- Keep a single admission implementation with every installed source guard.
-- The old RPC is replaced below with its same signature and legacy defaults.
DO $save_mode$
DECLARE
    target regprocedure := 'public.piece_save_v2(uuid,uuid,bigint,text,text,text,text,text,text,jsonb,boolean)'::regprocedure;
    definition text := pg_get_functiondef(target);
    anchors text[] := ARRAY[
        'FUNCTION public.piece_save_v2(',
        'p_replay_only boolean DEFAULT false)',
        'IF p_replay_only IS NULL THEN',
        $old$        IF FOUND THEN
            IF q.piece_id <> r.id OR r.lifecycle_status <> 'saved'$old$,
        $old$        save_limit := CASE tier WHEN 'free' THEN 5 WHEN 'plus' THEN 30 ELSE NULL END;
        LOOP
            at_time := clock_timestamp();
            month_value := to_char(at_time AT TIME ZONE 'Asia/Tokyo','YYYY-MM');
            INSERT INTO public.piece_quota_month_locks(owner_user_id,month_key)
                VALUES (p_owner_user_id,month_value) ON CONFLICT DO NOTHING;
            PERFORM 1 FROM public.piece_quota_month_locks
                WHERE owner_user_id=p_owner_user_id AND month_key=month_value FOR UPDATE;
            at_time := clock_timestamp();
            EXIT WHEN month_value=to_char(at_time AT TIME ZONE 'Asia/Tokyo','YYYY-MM');
        END LOOP;$old$,
        $old$        SELECT count(*) INTO used_count FROM public.piece_quota_consumptions
            WHERE owner_user_id=p_owner_user_id AND month_key=month_value;
        IF save_limit IS NOT NULL AND used_count >= save_limit THEN
            RAISE EXCEPTION 'PIECE_QUOTA_EXHAUSTED';
        END IF;$old$,
        $old$        INSERT INTO public.piece_quota_consumptions(owner_user_id,piece_id,month_key,
            subscription_tier_at_consumption,consumed_at,save_idempotency_key_hash)
            VALUES (p_owner_user_id,r.id,month_value,tier,at_time,p_idempotency_key_hash)
            RETURNING * INTO q;$old$,
        '        save_limit integer;', '        used_count bigint;', '        month_value text;'
    ];
    replacements text[] := ARRAY[
        'FUNCTION public.piece_save_with_image_quota_v2(',
        'p_replay_only boolean DEFAULT false, p_defer_image_quota boolean DEFAULT false)',
        'IF p_replay_only IS NULL OR p_defer_image_quota IS NULL THEN',
        $new$        IF p_defer_image_quota AND r.lifecycle_status='saved'
           AND r.save_idempotency_key_hash=p_idempotency_key_hash
           AND (NOT FOUND OR (q.piece_id=r.id AND q.reason='first_image_use')) THEN
            RETURN jsonb_build_object('piece_id',r.id,'consumption_id',NULL,
                'lifecycle_status',r.lifecycle_status,'visibility_scope',r.visibility_scope,
                'row_version',r.row_version,'saved_at',r.saved_at,'idempotency_replayed',true);
        END IF;
        IF FOUND THEN
            IF p_defer_image_quota OR q.reason<>'first_saved_record'
               OR q.piece_id <> r.id OR r.lifecycle_status <> 'saved'$new$,
        $new$        IF p_defer_image_quota THEN
            at_time := clock_timestamp();
        ELSE
            at_time := public.piece_lock_quota_month_v2(p_owner_user_id);
        END IF;$new$,
        '',
        $new$        IF NOT p_defer_image_quota THEN
            q.consumption_id := public.piece_append_quota_consumption_v2(
                p_owner_user_id,r.id,tier,at_time,p_idempotency_key_hash,'first_saved_record');
        END IF;$new$,
        '', '', ''
    ];
    i integer;
BEGIN
    -- Deferred saves rely on this existing constraint even before any use.
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
        WHERE conrelid='public.piece_records'::regclass AND conname='piece_records_save_identity'
          AND convalidated AND pg_get_constraintdef(oid)='UNIQUE (owner_user_id, save_idempotency_key_hash)') THEN
        RAISE EXCEPTION 'PIECE_SAVE_IDENTITY_PRECONDITION';
    END IF;
    FOR i IN 1..cardinality(anchors) LOOP
        IF length(definition)-length(replace(definition,anchors[i],'')) <> length(anchors[i]) THEN
            RAISE EXCEPTION 'PIECE_SAVE_IMAGE_QUOTA_PRECONDITION_%',i;
        END IF;
        definition := replace(definition,anchors[i],replacements[i]);
    END LOOP;
    EXECUTE definition;
END;
$save_mode$;

CREATE OR REPLACE FUNCTION public.piece_save_v2(
    p_owner_user_id uuid, p_preview_id uuid, p_expected_preview_revision bigint,
    p_piece_text_hash text, p_content_payload_hash text, p_visual_recipe_hash text,
    p_idempotency_key_hash text, p_visibility_scope text DEFAULT 'private',
    p_expected_subscription_tier text DEFAULT NULL,
    p_expected_source_state jsonb DEFAULT NULL, p_replay_only boolean DEFAULT false
) RETURNS jsonb LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $legacy_save$
    SELECT public.piece_save_with_image_quota_v2(
        p_owner_user_id,p_preview_id,p_expected_preview_revision,
        p_piece_text_hash,p_content_payload_hash,p_visual_recipe_hash,
        p_idempotency_key_hash,p_visibility_scope,p_expected_subscription_tier,
        p_expected_source_state,p_replay_only,false);
$legacy_save$;

CREATE FUNCTION public.piece_record_image_use_v2(
    p_owner_user_id uuid, p_piece_id uuid, p_expected_row_version bigint,
    p_piece_text_hash text, p_visual_recipe_hash text
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog SET row_security = off AS $image_use$
DECLARE
    r public.piece_records%ROWTYPE;
    receipt_id uuid;
    tier text;
    at_time timestamptz;
BEGIN
    IF p_owner_user_id IS NULL OR p_owner_user_id='00000000-0000-0000-0000-000000000000'::uuid THEN
        RAISE EXCEPTION 'PIECE_AUTH_REQUIRED';
    END IF;
    IF p_piece_id IS NULL OR coalesce(p_expected_row_version,0)<1
       OR coalesce(p_piece_text_hash,'') !~ '^[0-9a-f]{64}$'
       OR coalesce(p_visual_recipe_hash,'') !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'PIECE_REQUEST_INVALID';
    END IF;
    SELECT * INTO r FROM public.piece_records
        WHERE id=p_piece_id AND owner_user_id=p_owner_user_id AND lifecycle_status='saved' FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'PIECE_NOT_FOUND'; END IF;
    IF r.row_version IS DISTINCT FROM p_expected_row_version THEN RAISE EXCEPTION 'PIECE_CONFLICT'; END IF;
    IF r.piece_text_hash IS DISTINCT FROM p_piece_text_hash
       OR r.visual_recipe_hash IS DISTINCT FROM p_visual_recipe_hash THEN
        RAISE EXCEPTION 'PIECE_HASH_MISMATCH';
    END IF;
    SELECT consumption_id INTO receipt_id FROM public.piece_quota_consumptions
        WHERE owner_user_id=p_owner_user_id AND piece_id=r.id;
    IF FOUND THEN
        RETURN jsonb_build_object('piece_id',r.id,'consumption_id',receipt_id,'idempotency_replayed',true);
    END IF;
    SELECT subscription_tier INTO tier FROM public.profiles WHERE id=p_owner_user_id FOR SHARE;
    tier := CASE WHEN tier IN ('free','plus','premium') THEN tier ELSE 'free' END;
    at_time := public.piece_lock_quota_month_v2(p_owner_user_id);
    receipt_id := public.piece_append_quota_consumption_v2(
        p_owner_user_id,r.id,tier,at_time,r.save_idempotency_key_hash,'first_image_use');
    RETURN jsonb_build_object('piece_id',r.id,'consumption_id',receipt_id,'idempotency_replayed',false);
EXCEPTION WHEN unique_violation THEN
    RAISE EXCEPTION 'PIECE_CONFLICT';
END;
$image_use$;

DO $rpc_acl$
DECLARE
    rpc_signatures text[] := ARRAY[
        'public.piece_save_with_image_quota_v2(uuid,uuid,bigint,text,text,text,text,text,text,jsonb,boolean,boolean)',
        'public.piece_record_image_use_v2(uuid,uuid,bigint,text,text)'];
    signature text;
    entry record;
BEGIN
    FOREACH signature IN ARRAY rpc_signatures || ARRAY[
        'public.piece_lock_quota_month_v2(uuid)',
        'public.piece_append_quota_consumption_v2(uuid,uuid,text,timestamptz,text,text)'] LOOP
        EXECUTE 'REVOKE ALL ON FUNCTION ' || signature || ' FROM PUBLIC, anon, authenticated, service_role';
        FOR entry IN SELECT r.rolname FROM pg_proc p
            CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
            JOIN pg_roles r ON r.oid=a.grantee
            WHERE p.oid=signature::regprocedure AND a.grantee<>p.proowner LOOP
            EXECUTE format('REVOKE ALL ON FUNCTION %s FROM %I',signature,entry.rolname);
        END LOOP;
        IF signature=ANY(rpc_signatures) THEN
            EXECUTE 'GRANT EXECUTE ON FUNCTION ' || signature || ' TO service_role';
        END IF;
    END LOOP;
END;
$rpc_acl$;

NOTIFY pgrst, 'reload schema';
COMMIT;
