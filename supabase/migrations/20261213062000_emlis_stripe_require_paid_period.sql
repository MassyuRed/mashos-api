BEGIN;

CREATE OR REPLACE FUNCTION public.emlis_stripe_apply_subscription(
  p_event_id text, p_user_id uuid, p_livemode boolean, p_customer_id text,
  p_subscription_id text, p_price_id text, p_status text, p_paid_through timestamptz,
  p_cancel_at timestamptz, p_auto_renew boolean, p_observed_at timestamptz,
  p_allow_legacy boolean, p_plan_code text DEFAULT 'plus',
  p_require_checkout_match boolean DEFAULT false, p_checkout_key uuid DEFAULT NULL
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
  customer public.emlis_stripe_customers%ROWTYPE;
  previous public.emlis_stripe_subscriptions%ROWTYPE;
  entitlement_status text;
  earned_through timestamptz;
  access_through timestamptz;
  projection jsonb;
  reconciled_at_value timestamptz;
BEGIN
  IF p_plan_code IS NULL OR p_plan_code NOT IN ('plus', 'premium') THEN
    RETURN jsonb_build_object('status', 'ownership_conflict');
  END IF;

  PERFORM 1 FROM public.profiles WHERE id = p_user_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('status', 'profile_missing');
  END IF;
  IF EXISTS (SELECT 1 FROM public.emlis_stripe_webhook_events WHERE event_id = p_event_id) THEN
    RETURN jsonb_build_object('status', 'duplicate');
  END IF;
  SELECT * INTO customer FROM public.emlis_stripe_customers WHERE user_id = p_user_id
    AND livemode = p_livemode AND customer_id = p_customer_id FOR UPDATE;
  IF NOT FOUND OR customer.deletion_key IS NOT NULL THEN
    RETURN jsonb_build_object('status', 'ownership_conflict');
  END IF;

  SELECT * INTO previous FROM public.emlis_stripe_subscriptions WHERE subscription_id = p_subscription_id;
  IF FOUND AND (previous.user_id <> p_user_id OR previous.customer_id <> p_customer_id
      OR previous.livemode <> p_livemode OR previous.price_id <> p_price_id
      OR previous.plan_code <> p_plan_code
      OR (previous.checkout_key IS NOT NULL AND p_checkout_key IS NOT NULL
        AND previous.checkout_key <> p_checkout_key)) THEN
    RETURN jsonb_build_object('status', 'ownership_conflict');
  END IF;
  IF previous.subscription_id IS NULL THEN
    IF p_checkout_key IS NOT NULL THEN
      IF NOT EXISTS (SELECT 1 FROM public.emlis_stripe_checkout_reservations
          WHERE checkout_key = p_checkout_key AND user_id = p_user_id
            AND livemode = p_livemode AND price_id = p_price_id AND plan_code = p_plan_code)
          OR EXISTS (SELECT 1 FROM public.emlis_stripe_subscriptions WHERE checkout_key = p_checkout_key) THEN
        RETURN jsonb_build_object('status', 'ownership_conflict');
      END IF;
    -- Only Plus checkouts created before this migration have no reservation key in Stripe.
    ELSIF p_plan_code = 'premium' OR (p_require_checkout_match IS TRUE
        AND customer.checkout_price_id IS DISTINCT FROM p_price_id) THEN
      RETURN jsonb_build_object('status', 'ownership_conflict');
    END IF;
  END IF;
  IF p_observed_at IS NULL OR previous.reconciled_at >= p_observed_at THEN
    RETURN jsonb_build_object('status', 'retry');
  END IF;

  INSERT INTO public.emlis_stripe_webhook_events (event_id, livemode) VALUES (p_event_id, p_livemode)
    ON CONFLICT DO NOTHING;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('status', 'duplicate');
  END IF;

  reconciled_at_value := clock_timestamp();
  earned_through := greatest(previous.paid_through, p_paid_through);
  -- PostgreSQL LEAST ignores NULL. A cancellation can only cap verified paid time.
  access_through := CASE WHEN earned_through IS NOT NULL THEN least(earned_through, p_cancel_at) END;
  entitlement_status := CASE
    WHEN p_status = 'active' AND access_through > reconciled_at_value THEN
      CASE WHEN p_auto_renew THEN 'active' ELSE 'cancelled' END
    WHEN p_status = 'past_due' AND access_through > reconciled_at_value THEN 'grace_period'
    WHEN p_status IN ('canceled', 'incomplete_expired', 'unknown') THEN 'revoked'
    WHEN p_status = 'unpaid' THEN 'account_hold'
    WHEN p_status = 'paused' THEN 'paused'
    ELSE 'pending' END;

  INSERT INTO public.emlis_stripe_subscriptions
    (subscription_id, user_id, livemode, customer_id, price_id, plan_code, checkout_key, stripe_status,
     paid_through, reconciled_at)
  VALUES (p_subscription_id, p_user_id, p_livemode, p_customer_id, p_price_id, p_plan_code, p_checkout_key, p_status,
    earned_through, reconciled_at_value)
  ON CONFLICT (subscription_id) DO UPDATE SET stripe_status = excluded.stripe_status,
    paid_through = excluded.paid_through, reconciled_at = excluded.reconciled_at
  WHERE emlis_stripe_subscriptions.user_id = p_user_id
    AND emlis_stripe_subscriptions.customer_id = p_customer_id
    AND emlis_stripe_subscriptions.livemode = p_livemode
    AND emlis_stripe_subscriptions.price_id = p_price_id
    AND emlis_stripe_subscriptions.plan_code = p_plan_code;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'Stripe subscription ownership changed' USING ERRCODE = '23505';
  END IF;

  -- Stripe test activity remains observable without changing any real tier.
  IF p_livemode THEN
    INSERT INTO public.subscription_entitlements
      (user_id, plan_code, store, product_id, status, expires_at, auto_renew, store_ref, source, store_reconciled_at)
    VALUES (p_user_id, p_plan_code, 'stripe', p_price_id, entitlement_status, access_through,
      p_auto_renew AND entitlement_status = 'active', p_subscription_id, 'stripe_webhook', reconciled_at_value)
    ON CONFLICT (store, store_ref) WHERE store_ref IS NOT NULL DO UPDATE SET status = excluded.status,
      expires_at = excluded.expires_at, auto_renew = excluded.auto_renew,
      store_reconciled_at = excluded.store_reconciled_at
    WHERE subscription_entitlements.user_id = p_user_id
      AND subscription_entitlements.plan_code = p_plan_code
      AND subscription_entitlements.product_id = p_price_id;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'Stripe entitlement ownership changed' USING ERRCODE = '23505';
    END IF;
    SELECT public.subscription_reconcile_tier(p_user_id, p_allow_legacy) INTO projection;
    IF projection->>'status' IS DISTINCT FROM 'ok' THEN
      RAISE EXCEPTION 'Stripe entitlement projection failed';
    END IF;
    RETURN projection;
  END IF;
  RETURN jsonb_build_object('status', 'ok');
END $$;

REVOKE ALL ON FUNCTION public.emlis_stripe_apply_subscription(text, uuid, boolean, text, text, text, text, timestamptz, timestamptz,
    boolean, timestamptz, boolean, text, boolean, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.emlis_stripe_apply_subscription(text, uuid, boolean, text, text, text, text, timestamptz, timestamptz,
    boolean, timestamptz, boolean, text, boolean, uuid) TO service_role;

NOTIFY pgrst, 'reload schema';
COMMIT;
