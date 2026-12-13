const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { PGlite } = require(process.env.Q2_PGLITE_MODULE);

const owner = "00000000-0000-0000-0000-000000000011";
const anotherOwner = "00000000-0000-0000-0000-000000000012";
const deletedOwner = "00000000-0000-0000-0000-000000000013";
const financeFixture = `
    CREATE ROLE anon;
    CREATE ROLE authenticated;
    CREATE ROLE service_role BYPASSRLS;
    CREATE SCHEMA auth;
    CREATE TABLE auth.users(id uuid PRIMARY KEY);
    CREATE TABLE public.profiles(
        id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE, subscription_tier text NOT NULL
    );
    CREATE TABLE public.subscription_entitlements(
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
        plan_code text NOT NULL CHECK (plan_code IN ('plus', 'premium')),
        store text NOT NULL CONSTRAINT subscription_entitlements_store_check CHECK (store IN ('ios', 'android', 'unknown')),
        product_id text NOT NULL,
        status text NOT NULL CHECK (status IN ('pending', 'active', 'grace_period', 'account_hold',
            'paused', 'expired', 'revoked', 'cancelled')),
        starts_at timestamptz, expires_at timestamptz, auto_renew boolean NOT NULL DEFAULT false,
        store_ref text, source text NOT NULL, raw_last_payload jsonb NOT NULL DEFAULT '{}',
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE UNIQUE INDEX subscription_entitlement_store_ref
        ON public.subscription_entitlements(store, store_ref) WHERE store_ref IS NOT NULL;
    CREATE TABLE public.subscription_purchase_claims(
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
        store text NOT NULL, plan_code text, product_id text NOT NULL,
        purchase_token text, transaction_id text, original_transaction_id text,
        verification_status text NOT NULL, verified_at timestamptz,
        last_seen_at timestamptz NOT NULL DEFAULT now(),
        raw_payload jsonb NOT NULL DEFAULT '{}',
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE UNIQUE INDEX subscription_claim_token
        ON public.subscription_purchase_claims(store, purchase_token) WHERE purchase_token IS NOT NULL;
    CREATE UNIQUE INDEX subscription_claim_original
        ON public.subscription_purchase_claims(store, original_transaction_id) WHERE original_transaction_id IS NOT NULL;
    CREATE UNIQUE INDEX subscription_claim_transaction
        ON public.subscription_purchase_claims(store, transaction_id) WHERE transaction_id IS NOT NULL;
    CREATE FUNCTION public.stamp_subscription_edit() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        NEW.updated_at = now();
        RETURN NEW;
    END;
    $$;
    CREATE TRIGGER stamp_subscription_entitlements BEFORE UPDATE ON public.subscription_entitlements
        FOR EACH ROW EXECUTE FUNCTION public.stamp_subscription_edit();
    CREATE TRIGGER stamp_subscription_claims BEFORE UPDATE ON public.subscription_purchase_claims
        FOR EACH ROW EXECUTE FUNCTION public.stamp_subscription_edit();
    ALTER TABLE public.subscription_entitlements ENABLE ROW LEVEL SECURITY;
    ALTER TABLE public.subscription_purchase_claims ENABLE ROW LEVEL SECURITY;
    GRANT SELECT, INSERT, UPDATE, DELETE ON public.profiles, public.subscription_entitlements,
        public.subscription_purchase_claims TO service_role;
`;

function purchase(store, ref, status, overrides = {}) {
    return {
        store,
        store_ref: ref,
        purchase_token: store === "android" ? ref : null,
        transaction_id: `transaction-${ref}`,
        original_transaction_id: store === "ios" ? ref : null,
        product_id: "synthetic.plus",
        plan_code: "plus",
        verification_status: ["revoked", "expired"].includes(status) ? status : "verified",
        status,
        expires_at: "2099-01-01T00:00:00Z",
        auto_renew: status === "active",
        source: "verified_fixture",
        raw_payload: { synthetic_status: status },
        ...overrides,
    };
}

async function checkStripePlans(db, migrations, begin, reconcile, access) {
    await db.exec("RESET ROLE");
    await db.exec(fs.readFileSync(path.join(migrations, "20261210193600_emlis_stripe_web_plus.sql"), "utf8"));
    const plusOwner = "00000000-0000-0000-0000-000000000021";
    const premiumOwner = "00000000-0000-0000-0000-000000000022";
    const testOwner = "00000000-0000-0000-0000-000000000023";
    await db.query("INSERT INTO auth.users VALUES ($1), ($2), ($3)", [plusOwner, premiumOwner, testOwner]);
    await db.query("INSERT INTO public.profiles VALUES ($1, 'free'), ($2, 'free'), ($3, 'free')", [plusOwner, premiumOwner, testOwner]);

    const call = async (name, args) => (await db.query(
        `SELECT public.${name}(${args.map((_, index) => `$${index + 1}`).join(", ")}) AS result`, args
    )).rows[0].result;
    const reserve = (user, live, price, plan) => call("emlis_stripe_checkout_reserve",
        [user, live, price, "https://emlis.app", ...(plan ? [plan] : [])]);
    const bind = (user, live, customer) => call("emlis_stripe_bind_customer", [user, live, customer]);
    const settlement = async (event, {
        user = premiumOwner, live = true, customer = "cus_premium", subscription = "sub_premium",
        price = "price_premium", plan = "premium", status = "active", observed, legacyPrice = false,
        paid = "2099-01-01T00:00:00Z", cancelAt = null, checkoutKey = null,
    } = {}) => {
        const args = [event, user, live, customer, subscription, price, status, paid, cancelAt,
            status === "active" && !cancelAt, observed ?? await begin(), false];
        if (plan !== "old_api") args.push(plan, legacyPrice, checkoutKey);
        return call("emlis_stripe_apply_subscription", args);
    };
    const plus = {user: plusOwner, customer: "cus_plus", subscription: "sub_plus", price: "price_plus", plan: "old_api"};

    await db.exec("SET ROLE service_role");
    assert.equal((await reserve(plusOwner, true, plus.price)).status, "ok");
    assert.deepEqual(await reserve(plusOwner, true, "price_premium"), {status: "checkout_in_progress"});
    assert.deepEqual(await bind(plusOwner, true, plus.customer), {status: "ok"});
    assert.deepEqual(await settlement("evt_plus_original", plus), {status: "ok", subscription_tier: "plus"});
    const legacyCheckout = await reserve(testOwner, false, "price_plus");
    assert.equal(legacyCheckout.status, "ok");

    await db.exec("RESET ROLE");
    await db.exec(fs.readFileSync(path.join(migrations, "20261212133000_emlis_stripe_web_plan_entitlements.sql"), "utf8"));
    const contract = async () => (await db.query(`SELECT oid, proowner, proacl::text, prosecdef, proconfig::text,
        pg_get_function_arguments(oid) AS args FROM pg_proc
        WHERE pronamespace = 'public'::regnamespace AND proname = 'emlis_stripe_apply_subscription'`)).rows;
    const original = await contract();
    assert.equal(original.length, 1);
    await db.exec(fs.readFileSync(path.join(migrations, "20261213062000_emlis_stripe_require_paid_period.sql"), "utf8"));
    assert.deepEqual(await contract(), original);
    await db.exec("SET ROLE service_role");
    assert.deepEqual((await db.query("SELECT plan_code FROM public.emlis_stripe_subscriptions WHERE subscription_id = $1", [plus.subscription])).rows,
        [{plan_code: "plus"}]);
    assert.deepEqual(await settlement("evt_plus_old_api_after_migration", plus), {status: "ok", subscription_tier: "plus"});
    assert.deepEqual(await settlement("evt_wrong_plan", {...plus, plan: "premium"}), {status: "ownership_conflict"});
    assert.deepEqual(await reserve(testOwner, false, "price_plus"), {...legacyCheckout, include_checkout_key: false});

    // A cancellation date can shorten a verified paid period, never create one.
    // Use the same owner for independent live and sandbox fixture customers.
    const unpaid = {user: testOwner, customer: "cus_unpaid", subscription: "sub_unpaid",
        plan: "plus", price: "price_plus", paid: null, cancelAt: "2099-01-01T00:00:00Z"};
    const checkout = await reserve(testOwner, true, unpaid.price, unpaid.plan);
    assert.equal(checkout.status, "ok");
    unpaid.checkoutKey = checkout.key;
    assert.deepEqual(await bind(testOwner, true, unpaid.customer), {status: "ok"});
    for (const status of ["active", "past_due"]) {
        assert.deepEqual(await settlement("evt_unpaid_" + status, {...unpaid, status}),
            {status: "ok", subscription_tier: "free"});
        assert.deepEqual(await access(testOwner), {tier: "free", read_allowed: false, write_allowed: false});
        assert.deepEqual((await db.query(`SELECT status, expires_at, auto_renew
            FROM public.subscription_entitlements WHERE store = 'stripe' AND store_ref = $1`,
            [unpaid.subscription])).rows, [{status: "pending", expires_at: null, auto_renew: false}]);
    }

    const premiumCheckout = await reserve(premiumOwner, true, "price_premium", "premium");
    assert.equal(premiumCheckout.status, "ok");
    assert.equal(premiumCheckout.include_checkout_key, true);
    assert.deepEqual(await reserve(premiumOwner, true, "price_plus"), {status: "checkout_in_progress"});
    assert.deepEqual(await bind(premiumOwner, true, "cus_premium"), {status: "ok"});
    assert.deepEqual(await settlement("evt_wrong_price", {price: "price_unknown", checkoutKey: premiumCheckout.key, legacyPrice: true}),
        {status: "ownership_conflict"});
    assert.deepEqual(await settlement("evt_wrong_reserved_plan", {plan: "plus", checkoutKey: premiumCheckout.key, legacyPrice: true}),
        {status: "ownership_conflict"});
    assert.deepEqual(await settlement("evt_wrong_owner", {customer: "cus_plus"}), {status: "ownership_conflict"});
    assert.deepEqual(await settlement("evt_premium_missing_reservation_key"), {status: "ownership_conflict"});

    // A delayed Premium event remains valid after the current reservation has changed to Plus.
    await db.exec("RESET ROLE");
    await db.query("UPDATE public.emlis_stripe_customers SET checkout_expires_at = '2001-01-01Z' WHERE user_id IN ($1, $2)",
        [premiumOwner, testOwner]);
    await db.exec("SET ROLE service_role");
    const replacedCheckout = await reserve(premiumOwner, true, "price_plus");
    assert.equal(replacedCheckout.status, "ok");
    assert.notEqual(replacedCheckout.key, premiumCheckout.key);
    assert.deepEqual(await settlement("evt_wrong_reservation", {checkoutKey: replacedCheckout.key}), {status: "ownership_conflict"});
    assert.deepEqual(await settlement("evt_premium_pending", {status: "incomplete", paid: null, checkoutKey: premiumCheckout.key}),
        {status: "ok", subscription_tier: "free"});
    assert.deepEqual(await settlement("evt_premium_unconfirmed", {paid: null, cancelAt: "2099-01-01T00:00:00Z"}),
        {status: "ok", subscription_tier: "free"});
    assert.deepEqual(await settlement("evt_premium_paid"), {status: "ok", subscription_tier: "premium"});
    assert.deepEqual(await settlement("evt_premium_paid"), {status: "duplicate"});
    assert.deepEqual(await settlement("evt_reservation_reused", {subscription: "sub_other", checkoutKey: premiumCheckout.key}),
        {status: "ownership_conflict"});
    assert.equal((await access(premiumOwner)).tier, "premium");
    assert.deepEqual(await reserve(premiumOwner, true, "price_plus"), {status: "already_subscribed"});
    assert.deepEqual(await call("emlis_stripe_begin_account_delete", [premiumOwner]), {status: "billing_active"});

    const beforeCancel = await begin();
    // A later event with no new invoice must retain the previously paid period.
    assert.deepEqual(await settlement("evt_premium_no_new_invoice", {paid: null, cancelAt: "2100-01-01T00:00:00Z"}),
        {status: "ok", subscription_tier: "premium"});
    assert.deepEqual((await db.query(`SELECT expires_at = '2099-01-01T00:00:00Z' AS preserved
        FROM public.subscription_entitlements WHERE store_ref = 'sub_premium'`)).rows, [{preserved: true}]);
    assert.deepEqual(await settlement("evt_premium_period_end", {cancelAt: "2098-01-01T00:00:00Z"}),
        {status: "ok", subscription_tier: "premium"});
    const cancelled = await db.query(`SELECT status, auto_renew, expires_at = '2098-01-01T00:00:00Z' AS capped
        FROM public.subscription_entitlements WHERE store_ref = 'sub_premium'`);
    assert.deepEqual(cancelled.rows, [{status: "cancelled", auto_renew: false, capped: true}]);
    // After the reserved checkout is gone, renewals are still bound to the original tier and price.
    await db.exec("RESET ROLE");
    await db.query("UPDATE public.emlis_stripe_customers SET checkout_price_id = NULL WHERE user_id = $1", [premiumOwner]);
    await db.exec("SET ROLE service_role");
    assert.deepEqual(await reconcile(premiumOwner, purchase("ios", "independent-native-plus", "active"), await begin()),
        {status: "ok", subscription_tier: "premium"});
    assert.deepEqual(await settlement("evt_premium_ended", {status: "canceled", legacyPrice: true}),
        {status: "ok", subscription_tier: "plus"});
    assert.deepEqual(await settlement("evt_premium_stale", {observed: beforeCancel}), {status: "retry"});
    assert.equal((await access(premiumOwner)).tier, "plus");

    const sandboxCheckout = await reserve(testOwner, false, "price_premium", "premium");
    assert.equal(sandboxCheckout.status, "ok");
    assert.deepEqual(await bind(testOwner, false, "cus_test_premium"), {status: "ok"});
    assert.deepEqual(await settlement("evt_test_premium", {user: testOwner, live: false, customer: "cus_test_premium",
        subscription: "sub_test_premium", checkoutKey: sandboxCheckout.key}), {status: "ok"});
    assert.equal((await access(testOwner)).tier, "free");
    const untrustedObservation = await begin();
    await db.exec("RESET ROLE");
    await db.exec("SET ROLE authenticated");
    await assert.rejects(() => settlement("evt_untrusted", {observed: untrustedObservation}), {code: "42501"});
    await assert.rejects(() => reserve(testOwner, false, "price_premium", "premium"), {code: "42501"});
    await db.exec("RESET ROLE");
}

async function main() {
    const db = new PGlite();
    try {
        await db.exec(financeFixture);
        const migrations = path.join(__dirname, "../../supabase/migrations");
        await db.exec(fs.readFileSync(path.join(migrations, "20261130100000_subscription_downgrade_legacy_to_free.sql"), "utf8"));
        await db.exec(fs.readFileSync(path.join(migrations, "20261130150000_reconcile_store_subscription.sql"), "utf8"));
        const effectiveTierMigration = fs.readFileSync(
            path.join(migrations, "20261205113000_subscription_effective_tier.sql"), "utf8"
        );
        // The finance fixture supplies the tables for the access functions.
        const nativeFunctionUpdates = effectiveTierMigration.indexOf("do $tier_reads$");
        assert(nativeFunctionUpdates > 0);
        await db.exec(effectiveTierMigration.slice(0, nativeFunctionUpdates) + "commit;");
        await db.query("INSERT INTO auth.users VALUES ($1), ($2), ($3)", [owner, anotherOwner, deletedOwner]);
        await db.query("INSERT INTO public.profiles VALUES ($1, 'plus'), ($2, 'free'), ($3, 'free')", [owner, anotherOwner, deletedOwner]);
        for (const role of ["anon", "authenticated"]) {
            await db.exec(`SET ROLE ${role}`);
            await assert.rejects(() => db.query("SELECT public.subscription_verification_started_at()"), { code: "42501" });
            await assert.rejects(
                () => db.query("SELECT public.subscription_reconcile_tier($1, false)", [owner]), { code: "42501" }
            );
            await assert.rejects(
                () => db.query("SELECT public.subscription_effective_tier($1)", [owner]), { code: "42501" }
            );
            await assert.rejects(
                () => db.query("SELECT public.deep_insight_lock_paid_plan($1)", [owner]), { code: "42501" }
            );
        }
        await db.exec("SET ROLE service_role");
        const begin = async () => {
            // PGlite can stamp adjacent calls in the same millisecond. The production
            // fence conservatively retries ties, so give sequential fixtures distinct times.
            await db.query("SELECT pg_sleep(0.002)");
            return (await db.query("SELECT public.subscription_verification_started_at()::text AS started")).rows[0].started;
        };
        const reconcile = async (user, result, started, allowLegacy = false) =>
            (await db.query("SELECT public.subscription_reconcile_tier($1, $2, $3, $4) AS result",
                [user, allowLegacy, result, started])).rows[0].result;
        const storedTier = async (user) =>
            (await db.query("SELECT subscription_tier FROM public.profiles WHERE id = $1", [user])).rows[0].subscription_tier;
        const access = async (user) => (await db.query(`SELECT
            public.subscription_effective_tier($1) AS tier,
            public.deep_insight_has_paid_plan($1) AS read_allowed,
            public.deep_insight_lock_paid_plan($1) AS write_allowed`, [user])).rows[0];
        const meaning = async (store, ref) =>
            (await db.query(`SELECT e.status, e.auto_renew, c.verification_status
                FROM public.subscription_entitlements AS e
                JOIN public.subscription_purchase_claims AS c ON c.store = e.store
                  AND (c.purchase_token = e.store_ref OR c.original_transaction_id = e.store_ref)
                WHERE e.store = $1 AND e.store_ref = $2`, [store, ref])).rows[0];

        assert.deepEqual(await reconcile(owner, null, null, true), { status: "ok", subscription_tier: "plus" });
        assert.equal(await storedTier(owner), "plus");
        assert.deepEqual(await access(owner), { tier: "plus", read_allowed: true, write_allowed: true });
        assert.equal((await db.query("SELECT public.subscription_downgrade_legacy_to_free($1) AS result", [owner])).rows[0].result, "changed");
        assert.deepEqual(await reconcile(owner, null, null, true), { status: "ok", subscription_tier: "free" });

        await db.query("UPDATE public.profiles SET subscription_tier='plus' WHERE id=$1", [owner]);
        await db.query(`INSERT INTO public.subscription_entitlements
            (user_id, plan_code, store, product_id, status, expires_at, source)
            VALUES ($1,'plus','unknown','synthetic.manual','active','2099-01-01Z','manual_internal_test')`, [owner]);
        assert.deepEqual(await access(owner), { tier: "plus", read_allowed: true, write_allowed: true });
        await db.query("UPDATE public.subscription_entitlements SET expires_at='2001-01-01Z' WHERE user_id=$1", [owner]);
        assert.deepEqual(await access(owner), { tier: "free", read_allowed: false, write_allowed: false });
        await reconcile(owner, null, null, true);

        for (const [store, staleState, currentState, currentTier] of [
            ["ios", "active", "revoked", "free"],
            ["android", "expired", "active", "plus"],
        ]) {
            const ref = `${store}-order`;
            const olderObservation = await begin();
            assert.deepEqual(await reconcile(owner, purchase(store, ref, currentState), await begin()),
                { status: "ok", subscription_tier: currentTier });
            assert.deepEqual(await reconcile(owner, purchase(store, ref, staleState), olderObservation), { status: "retry" });
            assert.equal(await storedTier(owner), currentTier);
            assert.equal((await meaning(store, ref)).status, currentState);
            assert.equal((await meaning(store, ref)).verification_status, purchase(store, ref, currentState).verification_status);
            assert.deepEqual(await reconcile(anotherOwner, purchase(store, ref, "active"), await begin()), { status: "conflict" });
            assert.equal(await storedTier(anotherOwner), "free");
        }

        // An open write transaction's now() can precede a competing observation.
        // Stamp under the lock so that delayed completion still fences that observation.
        const acceptedObservation = await begin();
        await db.exec("BEGIN");
        await db.query("SELECT pg_sleep(0.01)");
        const overlappingObservation = await begin();
        await db.query("SELECT pg_sleep(0.01)");
        assert.deepEqual(await reconcile(owner, purchase("ios", "locked-tx", "revoked"), acceptedObservation),
            { status: "ok", subscription_tier: "plus" });
        const fence = await db.query(`SELECT updated_at < $1 AS trigger_before, store_reconciled_at > $1 AS fence_after
            FROM public.subscription_entitlements WHERE store_ref = 'locked-tx'`, [overlappingObservation]);
        assert.deepEqual(fence.rows, [{ trigger_before: true, fence_after: true }]);
        await db.exec("COMMIT");
        assert.deepEqual(await reconcile(owner, purchase("ios", "locked-tx", "active"), overlappingObservation),
            { status: "retry" });

        const androidRef = "android-order";
        assert.deepEqual(await reconcile(anotherOwner, purchase("android", "linked-ref", "active", {
            original_transaction_id: androidRef,
        }), await begin()), { status: "conflict" });
        assert.deepEqual(await reconcile(owner, purchase("android", "successor-first", "expired", {
            original_transaction_id: "unknown-predecessor",
        }), await begin()), { status: "ok", subscription_tier: "plus" });
        assert.deepEqual(await reconcile(anotherOwner, purchase("android", "unknown-predecessor", "active"), await begin()),
            { status: "conflict" });
        assert.equal(await storedTier(anotherOwner), "free");

        const cancelled = purchase("android", androidRef, "cancelled");
        assert.deepEqual(await reconcile(owner, cancelled, await begin()), { status: "ok", subscription_tier: "plus" });
        assert.deepEqual(await meaning("android", androidRef), { status: "cancelled", auto_renew: false, verification_status: "verified" });
        assert.deepEqual(await access(owner), { tier: "plus", read_allowed: true, write_allowed: true });
        await db.query("UPDATE public.subscription_entitlements SET expires_at = '2001-01-01Z' WHERE store_ref = $1", [androidRef]);
        assert.equal(await storedTier(owner), "plus");
        assert.deepEqual(await access(owner), { tier: "free", read_allowed: false, write_allowed: false });
        assert.deepEqual(await reconcile(owner, { ...cancelled, expires_at: "2001-01-01T00:00:00Z" }, await begin()),
            { status: "ok", subscription_tier: "free" });
        assert.equal(await storedTier(owner), "free");
        assert.deepEqual(await reconcile(owner, purchase("ios", "ios-order", "grace_period"), await begin()),
            { status: "ok", subscription_tier: "plus" });
        assert.deepEqual(await access(owner), { tier: "plus", read_allowed: true, write_allowed: true });
        assert.deepEqual(await access(anotherOwner), { tier: "free", read_allowed: false, write_allowed: false });

        // The claim is inserted before the entitlement CHECK fails; the whole call must roll back.
        const malformed = purchase("ios", "invalid-state", "invalid");
        const timeBeforeMalformed = await begin();
        await assert.rejects(() => reconcile(owner, malformed, timeBeforeMalformed), { code: "23514" });
        const rejectedClaims = await db.query("SELECT count(*)::int AS count FROM public.subscription_purchase_claims WHERE original_transaction_id = $1", ["invalid-state"]);
        assert.equal(rejectedClaims.rows[0].count, 0);
        assert.equal(await storedTier(owner), "plus");
        assert.deepEqual(await reconcile(owner, purchase("ios", "unstamped", "active"), null), { status: "retry" });
        // A cancelled pending replacement leaves the previous payment in force.
        const predecessor = purchase("android", "predecessor", "active");
        assert.deepEqual(await reconcile(anotherOwner, predecessor, await begin()),
            { status: "ok", subscription_tier: "plus" });
        const pending = purchase("android", "replacement", "pending", {
            original_transaction_id: "predecessor", expires_at: null, verification_status: "pending",
            raw_payload: { subscriptionState: "SUBSCRIPTION_STATE_PENDING" },
        });
        assert.deepEqual(await reconcile(anotherOwner, pending, await begin()),
            { status: "ok", subscription_tier: "plus" });
        assert.deepEqual(await reconcile(anotherOwner, { ...pending, status: "revoked", verification_status: "revoked",
            raw_payload: { subscriptionState: "SUBSCRIPTION_STATE_PENDING_PURCHASE_CANCELED" },
        }, await begin()), { status: "ok", subscription_tier: "plus" });
        assert.equal((await meaning("android", "predecessor")).status, "active");
        const startedAt = "2026-03-01T00:00:00Z";
        const replacement = purchase("android", "replacement", "active", {
            original_transaction_id: "predecessor", starts_at: startedAt,
            raw_payload: { subscriptionState: "SUBSCRIPTION_STATE_ACTIVE", startTime: startedAt },
        });
        const predecessorInFlight = await begin();
        assert.deepEqual(await reconcile(anotherOwner, replacement, await begin()),
            { status: "ok", subscription_tier: "plus" });
        assert.equal((await meaning("android", "predecessor")).status, "revoked");
        assert.deepEqual(await reconcile(anotherOwner, predecessor, predecessorInFlight), { status: "retry" });
        const newerInFlight = await begin();
        assert.deepEqual(await reconcile(anotherOwner, predecessor, await begin()),
            { status: "ok", subscription_tier: "plus" });
        const expired = { ...replacement, status: "expired", verification_status: "expired", auto_renew: false,
            expires_at: "2001-01-01T00:00:00Z",
            raw_payload: { subscriptionState: "SUBSCRIPTION_STATE_EXPIRED", startTime: startedAt },
        };
        assert.deepEqual(await reconcile(anotherOwner, expired, newerInFlight), { status: "retry" });
        assert.deepEqual(await reconcile(anotherOwner, expired, await begin()), { status: "ok", subscription_tier: "free" });
        assert.deepEqual(await reconcile(anotherOwner, predecessor, await begin()),
            { status: "ok", subscription_tier: "free" });
        assert.equal((await meaning("android", "predecessor")).status, "revoked");
        assert.equal(await storedTier(anotherOwner), "free");

        // Old writer rows omit the new fields. Their stored Play grant still retires the previous token on read.
        await db.query(`INSERT INTO public.subscription_entitlements
            (user_id, plan_code, store, product_id, status, expires_at, source, store_ref)
            VALUES ($1, 'plus', 'android', 'synthetic.plus', 'active', '2099-01-01Z', 'store_verification', 'legacy-old')`,
            [anotherOwner]);
        await db.query(`INSERT INTO public.subscription_purchase_claims
            (user_id, store, product_id, purchase_token, original_transaction_id, verification_status, raw_payload)
            VALUES ($1, 'android', 'synthetic.plus', 'legacy-replacement', 'legacy-old', 'expired',
                '{"subscriptionState":"SUBSCRIPTION_STATE_EXPIRED","startTime":"2026-03-01T00:00:00Z"}')`, [anotherOwner]);
        assert.deepEqual(await reconcile(anotherOwner, null, null),
            { status: "ok", subscription_tier: "free" });
        const legacy = await db.query("SELECT status FROM public.subscription_entitlements WHERE store_ref = 'legacy-old'");
        assert.deepEqual(legacy.rows, [{ status: "revoked" }]);

        const beforeDeletion = await begin();
        await db.query("DELETE FROM public.profiles WHERE id = $1", [deletedOwner]);
        assert.deepEqual(await reconcile(deletedOwner, purchase("ios", "deleted-owner", "active"), beforeDeletion),
            { status: "profile_missing" });
        const formerOwnerRows = await db.query(`SELECT
            (SELECT count(*)::int FROM public.subscription_purchase_claims WHERE user_id = $1) AS claims,
            (SELECT count(*)::int FROM public.subscription_entitlements WHERE user_id = $1) AS entitlements`, [deletedOwner]);
        assert.deepEqual(formerOwnerRows.rows, [{ claims: 0, entitlements: 0 }]);
        await checkStripePlans(db, migrations, begin, reconcile, access);
        console.log("Subscription SQL checks passed");
    } finally {
        await db.close();
    }
}

main().catch((error) => {
    console.error(error);
    process.exitCode = 1;
});
