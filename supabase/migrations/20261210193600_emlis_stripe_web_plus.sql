BEGIN;

ALTER TABLE public.subscription_entitlements
  DROP CONSTRAINT subscription_entitlements_store_check,
  ADD CONSTRAINT subscription_entitlements_store_check
    CHECK (store IN ('ios', 'android', 'unknown', 'stripe'));

CREATE TABLE public.emlis_stripe_customers (
  user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  livemode boolean NOT NULL,
  customer_id text UNIQUE,
  checkout_key uuid,
  checkout_expires_at timestamptz,
  checkout_price_id text,
  checkout_origin text,
  deletion_key uuid,
  deletion_started_at timestamptz,
  PRIMARY KEY (user_id, livemode),
  UNIQUE (user_id, livemode, customer_id)
);

CREATE TABLE public.emlis_stripe_subscriptions (
  subscription_id text PRIMARY KEY,
  user_id uuid NOT NULL,
  livemode boolean NOT NULL,
  customer_id text NOT NULL,
  price_id text NOT NULL,
  stripe_status text NOT NULL,
  paid_through timestamptz,
  reconciled_at timestamptz NOT NULL,
  FOREIGN KEY (user_id, livemode, customer_id)
    REFERENCES public.emlis_stripe_customers (user_id, livemode, customer_id) ON DELETE CASCADE
);
CREATE INDEX emlis_stripe_subscriptions_owner_idx
  ON public.emlis_stripe_subscriptions (user_id, livemode, reconciled_at DESC);

CREATE TABLE public.emlis_stripe_webhook_events (
  event_id text PRIMARY KEY,
  livemode boolean NOT NULL,
  processed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

ALTER TABLE public.emlis_stripe_customers ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.emlis_stripe_subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.emlis_stripe_webhook_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.emlis_stripe_customers, public.emlis_stripe_subscriptions,
  public.emlis_stripe_webhook_events FROM PUBLIC, anon, authenticated;
GRANT SELECT ON public.emlis_stripe_customers, public.emlis_stripe_subscriptions TO service_role;

CREATE FUNCTION public.emlis_stripe_checkout_reserve(
  p_user_id uuid, p_livemode boolean, p_price_id text, p_origin text
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
  customer public.emlis_stripe_customers%ROWTYPE;
  checked_at timestamptz := clock_timestamp();
  profile_tier text;
BEGIN
  SELECT subscription_tier INTO profile_tier FROM public.profiles
    WHERE id = p_user_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('status', 'profile_missing');
  END IF;
  -- Sandbox checkout is independent of live entitlements and gated by the API allowlist.
  IF EXISTS (SELECT 1 FROM public.emlis_stripe_subscriptions
      WHERE user_id = p_user_id AND livemode = p_livemode
        AND stripe_status NOT IN ('canceled', 'incomplete_expired'))
    OR (p_livemode AND (
      EXISTS (SELECT 1 FROM public.subscription_entitlements
        WHERE user_id = p_user_id AND store <> 'stripe'
          AND status IN ('active', 'grace_period', 'cancelled') AND expires_at > checked_at)
      OR (coalesce(profile_tier, 'free') <> 'free' AND NOT EXISTS (
        SELECT 1 FROM public.subscription_entitlements WHERE user_id = p_user_id))
    ))
  THEN
    RETURN jsonb_build_object('status', 'already_subscribed');
  END IF;

  INSERT INTO public.emlis_stripe_customers (user_id, livemode) VALUES (p_user_id, p_livemode)
    ON CONFLICT (user_id, livemode) DO NOTHING;
  SELECT * INTO STRICT customer FROM public.emlis_stripe_customers
    WHERE user_id = p_user_id AND livemode = p_livemode FOR UPDATE;
  IF customer.deletion_key IS NOT NULL THEN
    RETURN jsonb_build_object('status', 'account_deletion_in_progress');
  END IF;

  IF customer.checkout_expires_at > checked_at THEN
    IF customer.checkout_price_id <> p_price_id OR customer.checkout_origin <> p_origin THEN
      RETURN jsonb_build_object('status', 'checkout_in_progress');
    END IF;
  ELSE
    UPDATE public.emlis_stripe_customers SET checkout_key = gen_random_uuid(),
      checkout_expires_at = date_trunc('second', checked_at) + interval '60 minutes',
      checkout_price_id = p_price_id, checkout_origin = p_origin
      WHERE user_id = p_user_id AND livemode = p_livemode RETURNING * INTO customer;
  END IF;
  RETURN jsonb_build_object('status', 'ok', 'customer_id', customer.customer_id,
     'key', customer.checkout_key, 'expires_at', extract(epoch FROM customer.checkout_expires_at)::bigint);
END $$;

CREATE FUNCTION public.emlis_stripe_begin_account_delete(p_user_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
  customer public.emlis_stripe_customers%ROWTYPE;
  checked_at timestamptz := clock_timestamp();
BEGIN
  -- Match the lock order used by Checkout and native entitlement reconciliation.
  PERFORM 1 FROM public.profiles WHERE id = p_user_id FOR UPDATE;
  INSERT INTO public.emlis_stripe_customers (user_id, livemode) VALUES (p_user_id, true)
    ON CONFLICT (user_id, livemode) DO NOTHING;
  SELECT * INTO STRICT customer FROM public.emlis_stripe_customers
    WHERE user_id = p_user_id AND livemode FOR UPDATE;

  IF customer.checkout_expires_at > checked_at OR EXISTS (
      SELECT 1 FROM public.emlis_stripe_subscriptions WHERE user_id = p_user_id AND livemode
        AND stripe_status NOT IN ('canceled', 'incomplete_expired')
    ) OR EXISTS (
      SELECT 1 FROM public.subscription_entitlements WHERE user_id = p_user_id AND store = 'stripe'
        AND status IN ('active', 'grace_period', 'cancelled') AND expires_at > checked_at
    ) THEN
    RETURN jsonb_build_object('status', 'billing_active');
  END IF;
  IF customer.deletion_started_at > checked_at - interval '15 minutes' THEN
    RETURN jsonb_build_object('status', 'account_deletion_in_progress');
  END IF;

  UPDATE public.emlis_stripe_customers SET deletion_key = gen_random_uuid(), deletion_started_at = checked_at
    WHERE user_id = p_user_id AND livemode RETURNING * INTO customer;
  RETURN jsonb_build_object('status', 'ok', 'customer_id', customer.customer_id, 'deletion_key', customer.deletion_key);
END $$;

CREATE FUNCTION public.emlis_stripe_release_account_delete(p_user_id uuid, p_deletion_key uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
  UPDATE public.emlis_stripe_customers SET deletion_key = NULL, deletion_started_at = NULL
    WHERE user_id = p_user_id AND livemode AND deletion_key = p_deletion_key;
  RETURN jsonb_build_object('status', 'ok');
END $$;

CREATE FUNCTION public.emlis_stripe_bind_customer(p_user_id uuid, p_livemode boolean, p_customer_id text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
  UPDATE public.emlis_stripe_customers SET customer_id = p_customer_id
    WHERE user_id = p_user_id AND livemode = p_livemode
      AND (customer_id IS NULL OR customer_id = p_customer_id);
  RETURN jsonb_build_object('status', CASE WHEN FOUND THEN 'ok' ELSE 'ownership_conflict' END);
END $$;

CREATE FUNCTION public.emlis_stripe_apply_subscription(
  p_event_id text, p_user_id uuid, p_livemode boolean, p_customer_id text,
  p_subscription_id text, p_price_id text, p_status text, p_paid_through timestamptz,
  p_cancel_at timestamptz, p_auto_renew boolean, p_observed_at timestamptz,
  p_allow_legacy boolean
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
  previous public.emlis_stripe_subscriptions%ROWTYPE;
  entitlement_status text;
  earned_through timestamptz;
  access_through timestamptz;
  projection jsonb;
  reconciled_at_value timestamptz;
BEGIN
  PERFORM 1 FROM public.profiles WHERE id = p_user_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('status', 'profile_missing');
  END IF;
  IF EXISTS (SELECT 1 FROM public.emlis_stripe_webhook_events WHERE event_id = p_event_id) THEN
    RETURN jsonb_build_object('status', 'duplicate');
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.emlis_stripe_customers WHERE user_id = p_user_id
      AND livemode = p_livemode AND customer_id = p_customer_id) THEN
    RETURN jsonb_build_object('status', 'ownership_conflict');
  END IF;

  SELECT * INTO previous FROM public.emlis_stripe_subscriptions WHERE subscription_id = p_subscription_id;
  IF FOUND AND (previous.user_id <> p_user_id OR previous.customer_id <> p_customer_id
      OR previous.livemode <> p_livemode OR previous.price_id <> p_price_id) THEN
    RETURN jsonb_build_object('status', 'ownership_conflict');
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
  access_through := least(earned_through, p_cancel_at);
  entitlement_status := CASE
    WHEN p_status = 'active' AND access_through > reconciled_at_value THEN
      CASE WHEN p_auto_renew THEN 'active' ELSE 'cancelled' END
    WHEN p_status = 'past_due' AND access_through > reconciled_at_value THEN 'grace_period'
    WHEN p_status IN ('canceled', 'incomplete_expired', 'unknown') THEN 'revoked'
    WHEN p_status = 'unpaid' THEN 'account_hold'
    WHEN p_status = 'paused' THEN 'paused'
    ELSE 'pending' END;

  INSERT INTO public.emlis_stripe_subscriptions
    (subscription_id, user_id, livemode, customer_id, price_id, stripe_status, paid_through, reconciled_at)
  VALUES (p_subscription_id, p_user_id, p_livemode, p_customer_id, p_price_id, p_status,
    earned_through, reconciled_at_value)
  ON CONFLICT (subscription_id) DO UPDATE SET stripe_status = excluded.stripe_status,
    paid_through = excluded.paid_through, reconciled_at = excluded.reconciled_at
  WHERE emlis_stripe_subscriptions.user_id = p_user_id
    AND emlis_stripe_subscriptions.customer_id = p_customer_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'Stripe subscription ownership changed' USING ERRCODE = '23505';
  END IF;

  -- Stripe test activity remains observable without changing any real tier.
  IF p_livemode THEN
    INSERT INTO public.subscription_entitlements
      (user_id, plan_code, store, product_id, status, expires_at, auto_renew, store_ref, source, store_reconciled_at)
    VALUES (p_user_id, 'plus', 'stripe', p_price_id, entitlement_status, access_through,
      p_auto_renew AND entitlement_status = 'active', p_subscription_id, 'stripe_webhook', reconciled_at_value)
    ON CONFLICT (store, store_ref) WHERE store_ref IS NOT NULL DO UPDATE SET status = excluded.status,
      expires_at = excluded.expires_at, auto_renew = excluded.auto_renew,
      store_reconciled_at = excluded.store_reconciled_at
    WHERE subscription_entitlements.user_id = p_user_id;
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

REVOKE ALL ON FUNCTION public.emlis_stripe_checkout_reserve(uuid, boolean, text, text),
  public.emlis_stripe_begin_account_delete(uuid), public.emlis_stripe_release_account_delete(uuid, uuid),
  public.emlis_stripe_bind_customer(uuid, boolean, text),
  public.emlis_stripe_apply_subscription(text, uuid, boolean, text, text, text, text, timestamptz, timestamptz,
    boolean, timestamptz, boolean) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.emlis_stripe_checkout_reserve(uuid, boolean, text, text),
  public.emlis_stripe_begin_account_delete(uuid), public.emlis_stripe_release_account_delete(uuid, uuid),
  public.emlis_stripe_bind_customer(uuid, boolean, text),
  public.emlis_stripe_apply_subscription(text, uuid, boolean, text, text, text, text, timestamptz, timestamptz,
    boolean, timestamptz, boolean) TO service_role;

COMMIT;
