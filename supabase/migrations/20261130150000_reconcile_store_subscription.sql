-- Keep observation ordering independent of the legacy transaction-start timestamp trigger.
ALTER TABLE public.subscription_entitlements ADD COLUMN store_reconciled_at timestamptz;
ALTER TABLE public.subscription_purchase_claims
    ADD COLUMN store_reconciled_at timestamptz,
    ADD COLUMN android_replacement_completed boolean NOT NULL DEFAULT false;

CREATE FUNCTION public.subscription_verification_started_at()
RETURNS timestamptz
LANGUAGE sql
SECURITY INVOKER
SET search_path = ''
AS $$
    SELECT clock_timestamp()
$$;

CREATE FUNCTION public.subscription_reconcile_tier(
    p_user_id uuid,
    p_allow_legacy boolean,
    p_purchase jsonb DEFAULT NULL,
    p_verification_started_at timestamptz DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
DECLARE
    store_name text := p_purchase->>'store';
    store_ref_value text := p_purchase->>'store_ref';
    token text := p_purchase->>'purchase_token';
    transaction_ref text := p_purchase->>'transaction_id';
    original_ref text := p_purchase->>'original_transaction_id';
    verification_state text := p_purchase->>'verification_status';
    verified_time timestamptz;
    ref_to_lock text;
    current_tier text;
    tier_to_project text;
    entitlement_count bigint;
    has_store_block boolean;
    manual_grant boolean;
    purchase_row public.subscription_entitlements%ROWTYPE;
    claim_row public.subscription_purchase_claims%ROWTYPE;
    checked_at timestamptz;
    reconciled_at timestamptz;
    completed_replacement boolean;
    granted_play_states CONSTANT text[] := ARRAY[
        'SUBSCRIPTION_STATE_ACTIVE', 'SUBSCRIPTION_STATE_IN_GRACE_PERIOD', 'SUBSCRIPTION_STATE_ON_HOLD',
        'SUBSCRIPTION_STATE_PAUSED', 'SUBSCRIPTION_STATE_CANCELED', 'SUBSCRIPTION_STATE_EXPIRED'
    ];
BEGIN
    IF p_purchase IS NOT NULL THEN
        IF store_name IS NULL OR store_name NOT IN ('ios', 'android')
           OR nullif(btrim(store_ref_value), '') IS NULL THEN
            RAISE EXCEPTION 'Invalid store subscription reference';
        END IF;

        -- A replacement Google purchase also uses the previous token as an ownership reference.
        FOR ref_to_lock IN
            SELECT DISTINCT ref FROM unnest(ARRAY[
                store_ref_value,
                CASE WHEN store_name = 'android' THEN original_ref END
            ]) AS refs(ref)
            WHERE ref IS NOT NULL
            ORDER BY ref
        LOOP
            PERFORM pg_advisory_xact_lock(
                hashtextextended('cocolon:store-subscription:' || store_name || ':' || ref_to_lock, 0)
            );
        END LOOP;
    END IF;

    -- Every subscription writer also uses the profile row as the owner-level lock.
    SELECT p.subscription_tier INTO current_tier
    FROM public.profiles AS p
    WHERE p.id = p_user_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('status', 'profile_missing');
    END IF;

    IF p_purchase IS NOT NULL THEN
        IF EXISTS (
            SELECT 1 FROM public.subscription_entitlements AS e
            WHERE e.store = store_name AND e.user_id <> p_user_id
              AND (e.store_ref = store_ref_value OR (store_name = 'android' AND e.store_ref = original_ref))
        ) OR EXISTS (
            SELECT 1 FROM public.subscription_purchase_claims AS c
            WHERE c.store = store_name AND c.user_id <> p_user_id
              AND (c.purchase_token = token OR c.transaction_id = transaction_ref OR c.original_transaction_id = original_ref
                   OR (store_name = 'android' AND (c.purchase_token = original_ref OR c.original_transaction_id = token)))
        ) THEN
            RETURN jsonb_build_object('status', 'conflict');
        END IF;

        SELECT e.* INTO purchase_row
        FROM public.subscription_entitlements AS e
        WHERE e.store = store_name AND e.store_ref = store_ref_value;

        SELECT c.* INTO claim_row
        FROM public.subscription_purchase_claims AS c
        WHERE c.store = store_name
          AND (c.purchase_token = token OR c.transaction_id = transaction_ref OR c.original_transaction_id = original_ref)
        ORDER BY CASE WHEN c.original_transaction_id = original_ref THEN 0
                      WHEN c.purchase_token = token THEN 1 ELSE 2 END, c.id
        LIMIT 1;

        -- A competing committed write after the observation started requires a fresh store read.
        IF (purchase_row.id IS NOT NULL AND greatest(purchase_row.store_reconciled_at, purchase_row.updated_at) >= p_verification_started_at)
           OR (claim_row.id IS NOT NULL AND greatest(claim_row.store_reconciled_at, claim_row.updated_at) >= p_verification_started_at)
           OR (store_name = 'android' AND p_verification_started_at IS NOT NULL AND (
               EXISTS (
                   SELECT 1 FROM public.subscription_entitlements AS e
                   WHERE e.store = 'android' AND e.store_ref = original_ref
                     AND greatest(e.store_reconciled_at, e.updated_at) >= p_verification_started_at
               ) OR EXISTS (
                   SELECT 1 FROM public.subscription_purchase_claims AS c
                   WHERE c.store = 'android'
                     AND (c.purchase_token = original_ref OR c.original_transaction_id = token)
                     AND greatest(c.store_reconciled_at, c.updated_at) >= p_verification_started_at
               )
           ))
           OR (p_verification_started_at IS NULL AND (
               purchase_row.id IS NOT NULL OR claim_row.id IS NOT NULL
               OR NOT starts_with(coalesce(p_purchase->>'source', ''), 'subscription_update_')
           )) THEN
            RETURN jsonb_build_object('status', 'retry');
        END IF;

        reconciled_at := clock_timestamp();
        -- Play startTime is the grant time, absent for unfinished or cancelled pending purchases.
        completed_replacement := store_name = 'android' AND original_ref IS NOT NULL
            AND p_verification_started_at IS NOT NULL AND (p_purchase->>'starts_at') IS NOT NULL
            AND coalesce(p_purchase->'raw_payload'->>'subscriptionState', '') = ANY(granted_play_states);
        IF verification_state IN ('verified', 'replayed', 'rejected', 'expired', 'revoked', 'pending', 'error') THEN
            verified_time := reconciled_at;
        END IF;
        IF claim_row.id IS NULL THEN
            INSERT INTO public.subscription_purchase_claims
                (user_id, store, plan_code, product_id, purchase_token, transaction_id, original_transaction_id,
                 verification_status, verified_at, last_seen_at, raw_payload, store_reconciled_at, android_replacement_completed)
            VALUES
                (p_user_id, store_name, p_purchase->>'plan_code', p_purchase->>'product_id',
                 token, transaction_ref, original_ref, verification_state,
                 verified_time, reconciled_at, p_purchase->'raw_payload', reconciled_at, completed_replacement);
        ELSE
            UPDATE public.subscription_purchase_claims AS c
            SET plan_code = p_purchase->>'plan_code', product_id = p_purchase->>'product_id',
                verification_status = verification_state, verified_at = coalesce(verified_time, c.verified_at),
                last_seen_at = reconciled_at, raw_payload = p_purchase->'raw_payload', store_reconciled_at = reconciled_at,
                android_replacement_completed = c.android_replacement_completed OR completed_replacement OR (
                    c.store = 'android' AND c.original_transaction_id IS NOT NULL
                    AND nullif(c.raw_payload->>'startTime', '') IS NOT NULL
                    AND coalesce(c.raw_payload->>'subscriptionState', '') = ANY(granted_play_states)
                )
            WHERE c.id = claim_row.id;
        END IF;

        INSERT INTO public.subscription_entitlements
            (user_id, plan_code, store, product_id, status, starts_at, expires_at, auto_renew, store_ref, source, raw_last_payload, store_reconciled_at)
        VALUES
            (p_user_id, p_purchase->>'plan_code', store_name, p_purchase->>'product_id', p_purchase->>'status',
             (p_purchase->>'starts_at')::timestamptz, (p_purchase->>'expires_at')::timestamptz,
             (p_purchase->>'auto_renew')::boolean, store_ref_value, p_purchase->>'source', p_purchase->'raw_payload', reconciled_at)
        ON CONFLICT (store, store_ref) WHERE store_ref IS NOT NULL DO UPDATE
        SET plan_code = excluded.plan_code, product_id = excluded.product_id, status = excluded.status,
            starts_at = excluded.starts_at, expires_at = excluded.expires_at, auto_renew = excluded.auto_renew,
            source = excluded.source, raw_last_payload = excluded.raw_last_payload,
            store_reconciled_at = excluded.store_reconciled_at
        WHERE subscription_entitlements.user_id = p_user_id;
        IF NOT FOUND THEN
            -- Abort the transaction if a legacy writer raced in with a different owner.
            RAISE EXCEPTION 'Store subscription ownership changed during reconciliation' USING ERRCODE = '23505';
        END IF;
    END IF;

    -- A completed Play replacement carries the entitlement on its successor token, including deferred plans.
    -- Historical rows without the marker use the verified grant time from Play's saved response.
    UPDATE public.subscription_entitlements AS e
    SET status = 'revoked', auto_renew = false, store_reconciled_at = clock_timestamp()
    WHERE e.user_id = p_user_id AND e.store = 'android'
      AND (e.status <> 'revoked' OR e.auto_renew)
      AND EXISTS (
          SELECT 1 FROM public.subscription_purchase_claims AS c
          WHERE c.user_id = p_user_id AND c.store = 'android' AND c.original_transaction_id = e.store_ref
            AND c.purchase_token IS DISTINCT FROM e.store_ref
            AND (c.android_replacement_completed OR (
                nullif(c.raw_payload->>'startTime', '') IS NOT NULL
                AND c.raw_payload->>'subscriptionState' = ANY(granted_play_states)
            ))
      );

    checked_at := clock_timestamp();
    WITH recent AS MATERIALIZED (
        SELECT e.* FROM public.subscription_entitlements AS e
        WHERE e.user_id = p_user_id
        ORDER BY e.updated_at DESC, e.id DESC
        LIMIT 20
    ), best_active AS (
        SELECT plan_code, store = 'unknown' AND source = 'manual_internal_test' AS manual
        FROM recent
        WHERE status IN ('active', 'grace_period', 'cancelled') AND expires_at > checked_at
        ORDER BY CASE plan_code WHEN 'premium' THEN 0 ELSE 1 END,
                 CASE status WHEN 'active' THEN 0 WHEN 'grace_period' THEN 1 ELSE 2 END,
                 expires_at DESC, updated_at DESC, id DESC
        LIMIT 1
    )
    SELECT
        (SELECT count(*) FROM recent),
        (SELECT EXISTS (
            SELECT 1 FROM recent
            WHERE NOT (store = 'unknown' AND source = 'manual_internal_test')
              AND status NOT IN ('expired', 'revoked')
              AND NOT (
                  status IN ('active', 'grace_period', 'cancelled')
                  AND expires_at IS NOT NULL AND expires_at <= checked_at
              )
        )),
        (SELECT plan_code FROM best_active), (SELECT manual FROM best_active)
    INTO entitlement_count, has_store_block, tier_to_project, manual_grant;

    IF NOT (entitlement_count = 0 AND p_allow_legacy)
       AND NOT (coalesce(manual_grant, false) AND NOT has_store_block) THEN
        current_tier := coalesce(tier_to_project, 'free');
        UPDATE public.profiles AS p
        SET subscription_tier = current_tier
        WHERE p.id = p_user_id AND p.subscription_tier IS DISTINCT FROM current_tier;
    END IF;

    RETURN jsonb_build_object('status', 'ok', 'subscription_tier', current_tier);
END;
$$;

REVOKE ALL ON FUNCTION public.subscription_verification_started_at() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.subscription_verification_started_at() TO service_role;
REVOKE ALL ON FUNCTION public.subscription_reconcile_tier(uuid, boolean, jsonb, timestamptz) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.subscription_reconcile_tier(uuid, boolean, jsonb, timestamptz) TO service_role;
NOTIFY pgrst, 'reload schema';
