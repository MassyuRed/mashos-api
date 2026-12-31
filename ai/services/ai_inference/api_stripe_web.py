from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from fastapi import FastAPI, Header, HTTPException, Request, Response
from pydantic import BaseModel

from api_account_visibility import _require_user_id
from emlis_private_access import WEB_ORIGIN, production_api, public_access_enabled
from subscription_projection import _allow_legacy_profile_tier, build_subscription_state, fetch_rows
from supabase_client import get_async_client, sb_post_rpc


STRIPE_VERSION = "2026-11-18.endive"
NO_STORE = {"Cache-Control": "private, no-store"}
TERMINAL = {"canceled", "incomplete_expired"}
STATUSES = TERMINAL | {"active", "past_due", "unpaid", "paused", "incomplete", "trialing"}
SUBSCRIPTION_EVENTS = {
    "customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted",
    "customer.subscription.paused", "customer.subscription.resumed",
}
INVOICE_EVENTS = {"invoice.paid", "invoice.payment_failed", "invoice.payment_action_required", "invoice.voided"}
CHECKOUT_EVENTS = {"checkout.session.completed", "checkout.session.async_payment_succeeded"}
PlanCode = Literal["plus", "premium"]
MONTHLY_AMOUNTS = {"plus": 680, "premium": 1480}


def fail(status: int, code: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code}, headers=NO_STORE)


def stripe_id(value: Any, prefix: str) -> str | None:
    if isinstance(value, dict):
        value = value.get("id")
    if isinstance(value, str) and re.fullmatch(prefix + r"[A-Za-z0-9_]{1,150}", value):
        return value
    return None


def checkout_uuid(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        canonical = str(UUID(value))
    except ValueError:
        return None
    return canonical if canonical == value else None


@dataclass(frozen=True, repr=False)
class StripeSettings:
    key: str
    secret: str
    plus_price: str
    premium_price: str | None
    portal_configuration: str
    origin: str
    livemode: bool
    checkout_open: bool
    premium_checkout_open: bool

    def price_for(self, plan_code: PlanCode) -> str | None:
        return self.plus_price if plan_code == "plus" else self.premium_price


class CheckoutRequest(BaseModel):
    plan_code: PlanCode = "plus"


@dataclass(frozen=True)
class WebBillingAccount:
    customer_id: str | None = None
    subscription_status: str | None = None
    payment_confirmed: bool = False
    checkout_pending: bool = False
    reserved_price_id: str | None = None


def owner_can_use_billing(owner: str, config: StripeSettings) -> bool:
    if config.livemode:
        return True
    return owner in {
        candidate.strip().lower()
        for candidate in os.getenv("EMLIS_STRIPE_TEST_ACCOUNT_IDS", "").split(",")
        if candidate.strip()
    }


def in_future(value: Any, now: datetime) -> bool:
    if not isinstance(value, str):
        return False
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return date.tzinfo is not None and date > now
    except (ValueError, OverflowError):
        return False


def settings(*, for_account_delete: bool = False) -> StripeSettings | None:
    if not for_account_delete and os.getenv("EMLIS_STRIPE_ENABLED") != "true":
        return None
    mode = os.getenv("EMLIS_STRIPE_MODE", "test")
    key = os.getenv("EMLIS_STRIPE_SECRET_KEY", "")
    secret = os.getenv("EMLIS_STRIPE_WEBHOOK_SECRET", "")
    plus_price = stripe_id(os.getenv("EMLIS_STRIPE_PLUS_PRICE_ID"), "price_")
    premium_price = stripe_id(os.getenv("EMLIS_STRIPE_PREMIUM_PRICE_ID"), "price_")
    portal = stripe_id(os.getenv("EMLIS_STRIPE_PORTAL_CONFIGURATION_ID"), "bpc_")
    origin = os.getenv("EMLIS_STRIPE_WEB_ORIGIN", "")
    try:
        target = urlsplit(origin)
        clean_origin = target.hostname and origin == f"https://{target.hostname}"
    except ValueError:
        return None
    if (mode not in {"test", "live"} or not key.startswith((f"sk_{mode}_", f"rk_{mode}_"))
            or not secret.startswith("whsec_") or not plus_price or not portal or not clean_origin):
        return None
    if mode == "live" and os.getenv("EMLIS_STRIPE_ACCOUNT_DELETE_GUARD") != "true":
        return None
    return StripeSettings(
        key, secret, plus_price, premium_price if premium_price != plus_price else None, portal, origin, mode == "live",
        os.getenv("EMLIS_STRIPE_CHECKOUT_ENABLED") == "true",
        os.getenv("EMLIS_STRIPE_PREMIUM_CHECKOUT_ENABLED") == "true",
    )


async def stripe_request(config: StripeSettings, method: str, path: str, *,
                         data: dict | None = None, params: dict | None = None,
                         idempotency_key: str | None = None) -> dict:
    headers = {"Authorization": f"Bearer {config.key}", "Stripe-Version": STRIPE_VERSION}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    try:
        client = await get_async_client()
        response = await client.request(method, f"https://api.stripe.com/v1/{path}", headers=headers,
                                        data=data, params=params, timeout=8.0, follow_redirects=False)
        response.raise_for_status()
        result = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise fail(503, "stripe_unavailable") from exc
    if not isinstance(result, dict):
        raise fail(503, "stripe_unavailable")
    return result


async def rpc(function: str, payload: dict) -> Any:
    try:
        response = await sb_post_rpc(function, payload, timeout=6.0)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError, RuntimeError) as exc:
        raise fail(503, "billing_storage_unavailable") from exc


async def customer_has_open_subscription(config: StripeSettings, customer: str) -> bool:
    result = await stripe_request(config, "GET", "subscriptions", params={
        "customer": customer, "status": "all", "limit": 100,
    })
    records = result.get("data")
    if not isinstance(records, list):
        raise fail(503, "billing_subscription_unavailable")
    return result.get("has_more") is not False or any(
        not isinstance(row, dict) or row.get("status") not in TERMINAL for row in records
    )


async def guard_stripe_account_delete(user_id: str) -> None:
    if os.getenv("EMLIS_STRIPE_ACCOUNT_DELETE_GUARD") != "true":
        return
    begun = await rpc("emlis_stripe_begin_account_delete", {"p_user_id": user_id})
    status = begun.get("status")
    if status in {"billing_active", "account_deletion_in_progress"}:
        raise fail(409, status)
    marker = begun.get("deletion_key")
    if status != "ok" or not marker:
        raise fail(503, "billing_delete_verification_unavailable")
    customer = stripe_id(begun.get("customer_id"), "cus_")
    if begun.get("customer_id") is None:
        return
    try:
        config = settings(for_account_delete=True)
        if not config or not config.livemode or not customer:
            raise fail(503, "billing_delete_verification_unavailable")
        if await customer_has_open_subscription(config, customer):
            raise fail(409, "billing_active")
        sessions = await stripe_request(config, "GET", "checkout/sessions", params={"customer": customer, "status": "open", "limit": 1})
        if not isinstance(sessions.get("data"), list):
            raise fail(503, "billing_delete_verification_unavailable")
        if sessions.get("has_more") is not False or sessions["data"]:
            raise fail(409, "billing_active")
    except HTTPException:
        await rpc("emlis_stripe_release_account_delete", {"p_user_id": user_id, "p_deletion_key": marker})
        raise


async def web_account(user_id: str, config: StripeSettings) -> WebBillingAccount:
    owner = {"user_id": f"eq.{user_id}", "livemode": f"eq.{str(config.livemode).lower()}"}
    try:
        customers = await fetch_rows("emlis_stripe_customers", params={
            **owner, "select": "customer_id,checkout_expires_at,checkout_price_id", "limit": "1",
        })
        if not customers:
            return WebBillingAccount()
        customer = stripe_id(customers[0].get("customer_id"), "cus_")
        subscriptions = await fetch_rows("emlis_stripe_subscriptions", params={
            **owner, "select": "stripe_status,paid_through", "order": "reconciled_at.desc", "limit": "50",
        })
    except (httpx.HTTPError, ValueError, RuntimeError) as exc:
        raise fail(503, "billing_storage_unavailable") from exc
    states = [row["stripe_status"] for row in subscriptions]
    current = next((state for state in states if state not in TERMINAL), states[0] if states else None)
    now = datetime.now(timezone.utc)
    paid = any(row["stripe_status"] == "active" and in_future(row.get("paid_through"), now)
               for row in subscriptions)
    reserved = (current is None or current in TERMINAL) and in_future(customers[0].get("checkout_expires_at"), now)
    reserved_price_id = stripe_id(customers[0].get("checkout_price_id"), "price_") if reserved else None
    return WebBillingAccount(customer, current, paid, current == "incomplete" or reserved, reserved_price_id)


async def available_price(config: StripeSettings, plan_code: PlanCode, price_id: str) -> dict:
    result = await stripe_request(config, "GET", f"prices/{price_id}")
    amount = result.get("unit_amount")
    recurrence = result.get("recurring") or {}
    count = recurrence.get("interval_count")
    if (result.get("id") != price_id or result.get("livemode") is not config.livemode
            or result.get("active") is not True or result.get("type") != "recurring"
            or result.get("currency") != "jpy" or type(amount) is not int or amount != MONTHLY_AMOUNTS[plan_code]
            or recurrence.get("usage_type") != "licensed" or recurrence.get("interval") != "month"
            or type(count) is not int or count != 1):
        raise fail(503, "billing_price_unavailable")
    return {"amount": amount, "currency": "jpy", "interval": "month", "interval_count": count}


def checkout_price_id(config: StripeSettings, plan_code: PlanCode) -> str | None:
    # Gate new offers and sessions only. Existing contracts, notifications,
    # management and cancellation continue to use the configured price IDs.
    if not config.checkout_open or (plan_code == "premium" and not config.premium_checkout_open):
        return None
    if production_api():
        if config.livemode and config.origin != WEB_ORIGIN:
            return None
        if not public_access_enabled():
            # Early Web registration and sales have separate controls. The
            # private access middleware still verifies the signed-in user.
            early_plus = (os.getenv("EMLIS_STRIPE_EARLY_PLUS_ENABLED") == "true"
                          and os.getenv("EMLIS_WEB_REGISTRATION_ENABLED", "true") == "true"
                          and os.getenv("EMLIS_PUBLIC_ACCESS_ENABLED", "false") == "false"
                          and config.livemode and plan_code == "plus" and not config.premium_checkout_open)
            if not early_plus:
                return None
    return config.price_for(plan_code)


async def checkout_offer(config: StripeSettings | None, account: WebBillingAccount, plan_code: PlanCode) -> dict:
    price = None
    if config:
        price_id = checkout_price_id(config, plan_code)
        if price_id and account.reserved_price_id in (None, price_id):
            try:
                price = await available_price(config, plan_code, price_id)
            except HTTPException:
                pass
    return {"checkout_available": price is not None, "price": price}


def hosted_link(result: dict, host: str) -> dict:
    url = result.get("url")
    try:
        target = urlsplit(url) if isinstance(url, str) else None
    except ValueError:
        target = None
    if target is None or target.scheme != "https" or target.netloc != host or not target.path.startswith("/"):
        raise fail(503, "billing_redirect_unavailable")
    return {"url": url}


async def owned_customer(config: StripeSettings, user_id: str, reserved: dict) -> str:
    customer = stripe_id(reserved.get("customer_id"), "cus_")
    if customer:
        return customer
    result = await stripe_request(config, "POST", "customers", data={"metadata[emlis_owner]": user_id},
                                  idempotency_key=f"emlis-customer-{config.livemode}-{user_id}")
    customer = stripe_id(result.get("id"), "cus_")
    if not customer or result.get("livemode") is not config.livemode:
        raise fail(503, "billing_customer_unavailable")
    bound = await rpc("emlis_stripe_bind_customer", {
        "p_user_id": user_id, "p_livemode": config.livemode, "p_customer_id": customer,
    })
    if bound.get("status") != "ok":
        raise fail(409, "billing_ownership_conflict")
    return customer


def verify_signature(body: bytes, header: str | None, secret: str, *, now: float | None = None) -> bool:
    if not header or len(header) > 4096:
        return False
    fields = [part.strip().split("=", 1) for part in header.split(",") if "=" in part]
    stamps = [value for key, value in fields if key == "t"]
    if len(stamps) != 1 or not re.fullmatch(r"[0-9]{1,12}", stamps[0]):
        return False
    stamp = stamps[0]
    if abs((time.time() if now is None else now) - int(stamp)) > 300:
        return False
    digest = hmac.new(secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(value, digest) for key, value in fields
               if key == "v1" and re.fullmatch(r"[a-f0-9]{64}", value))


def event_subscription(event: dict) -> str | None:
    kind = event.get("type")
    data = event.get("data") or {}
    value = data.get("object") if isinstance(data, dict) else None
    if not isinstance(value, dict):
        return None
    if kind in SUBSCRIPTION_EVENTS:
        return stripe_id(value, "sub_")
    if kind in CHECKOUT_EVENTS:
        return stripe_id(value.get("subscription"), "sub_") if value.get("mode") == "subscription" else None
    if kind in INVOICE_EVENTS:
        parent = value.get("parent") or {}
        return stripe_id((parent.get("subscription_details") or {}).get("subscription"), "sub_")
    return None


def timestamp(value: Any) -> str | None:
    if type(value) is not int or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


async def paid_period_end(config: StripeSettings, purchase: dict, item: dict, price_id: str) -> str | None:
    invoice = purchase.get("latest_invoice")
    if (not isinstance(invoice, dict) or invoice.get("status") != "paid" or invoice.get("currency") != "jpy"
            or type(invoice.get("amount_paid")) is not int or invoice["amount_paid"] <= 0
            or stripe_id(invoice.get("customer"), "cus_") != stripe_id(purchase.get("customer"), "cus_")):
        return None
    lines = invoice.get("lines") or {}
    if lines.get("has_more"):
        invoice_id = stripe_id(invoice, "in_")
        if not invoice_id:
            return None
        lines = await stripe_request(config, "GET", f"invoices/{invoice_id}/lines", params={"limit": 100})
        if lines.get("has_more"):
            return None
    period_end = item.get("current_period_end")
    if type(period_end) is not int:
        return None
    for line in lines.get("data", []):
        details = (line.get("parent") or {}).get("subscription_item_details") or {}
        price = (line.get("pricing") or {}).get("price_details") or {}
        line_end = (line.get("period") or {}).get("end")
        if (details.get("subscription_item") == item.get("id") and details.get("proration") is False
                and price.get("price") == price_id and type(line_end) is int):
            return timestamp(min(line_end, period_end))
    return None


async def reconcile_event(config: StripeSettings, event_id: str, subscription_id: str) -> str:
    for _attempt in range(2):
        observed = await rpc("subscription_verification_started_at", {})
        if not isinstance(observed, str):
            raise fail(503, "billing_storage_unavailable")
        purchase = await stripe_request(config, "GET", f"subscriptions/{subscription_id}",
                                        params={"expand[]": "latest_invoice"})
        metadata = purchase.get("metadata") or {}
        plan_code = metadata.get("emlis_product")
        if plan_code not in ("plus", "premium"):
            return "ignored"
        try:
            owner = str(UUID(metadata.get("emlis_owner", "")))
        except (ValueError, AttributeError, TypeError) as exc:
            raise fail(409, "billing_ownership_conflict") from exc
        checkout_key = checkout_uuid(metadata.get("emlis_checkout_key"))
        if checkout_key is None and "emlis_checkout_key" in metadata:
            raise fail(409, "billing_ownership_conflict")
        customer = stripe_id(purchase.get("customer"), "cus_")
        price_id = stripe_id(metadata.get("emlis_price_id"), "price_")
        status = purchase.get("status")
        if (stripe_id(purchase, "sub_") != subscription_id or purchase.get("livemode") is not config.livemode
                or not customer or not price_id):
            raise fail(409, "billing_ownership_conflict")
        configured_price = config.price_for(plan_code)
        if price_id in (config.plus_price, config.premium_price) and price_id != configured_price:
            raise fail(409, "billing_ownership_conflict")
        subscription_items = purchase.get("items") or {}
        items = subscription_items.get("data") or []
        matches_plan = (len(items) == 1 and not subscription_items.get("has_more")
                        and stripe_id(items[0].get("price"), "price_") == price_id
                        and items[0].get("quantity") == 1 and purchase.get("collection_method") == "charge_automatically")
        paid_through = await paid_period_end(config, purchase, items[0], price_id) if matches_plan and status == "active" else None
        if not matches_plan or status not in STATUSES:
            status = "unknown"
        cancel_at = timestamp(purchase.get("cancel_at"))
        outcome = await rpc("emlis_stripe_apply_subscription", {
            "p_event_id": event_id, "p_user_id": owner, "p_livemode": config.livemode, "p_customer_id": customer,
            "p_subscription_id": subscription_id, "p_price_id": price_id, "p_status": status,
            "p_paid_through": paid_through, "p_cancel_at": cancel_at,
            "p_auto_renew": status == "active" and not cancel_at and purchase.get("cancel_at_period_end") is not True,
            "p_observed_at": observed, "p_allow_legacy": _allow_legacy_profile_tier(),
            "p_plan_code": plan_code, "p_require_checkout_match": price_id != configured_price,
            "p_checkout_key": checkout_key,
        })
        result = outcome.get("status")
        if result in {"ok", "duplicate"}:
            if config.livemode and result == "ok" and outcome.get("subscription_tier") in {"free", "plus", "premium"}:
                try:
                    from active_users_store import touch_active_user

                    await touch_active_user(owner, activity="subscription/stripe_webhook",
                                            subscription_tier=outcome["subscription_tier"], force=True)
                except Exception:
                    # The entitlement and profile are committed. The existing activity cache can refresh later.
                    pass
            return result
        if result == "ownership_conflict":
            raise fail(409, "billing_ownership_conflict")
        if result != "retry":
            break
    raise fail(503, "billing_reconciliation_pending")


# The app never supplies a Stripe identifier or selects a contract by price.
# Only the verified, paid Web entitlement can be scheduled for cancellation.
class CancellationRequest(BaseModel, extra="forbid"):
    confirmation_token: str


def _same_expiry(value: Any, expected: str) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")) == datetime.fromisoformat(expected)
    except (ValueError, OverflowError):
        return False


@dataclass(frozen=True)
class PaidWebContract:
    owner: str
    subscription: str
    customer: str
    price: str
    plan: PlanCode
    checkout_key: str | None
    paid_through: str
    reconciled_at: str

    def token(self, config: StripeSettings, issued: int) -> str:
        # A short-lived confirmation binds the exact contract shown to this user,
        # including its billing period. A new reconciliation invalidates old consent.
        message = json.dumps(["emlis:stop-renewal:v1", issued, config.livemode, self.owner,
                              self.subscription, self.customer, self.price, self.plan, self.checkout_key,
                              self.paid_through, self.reconciled_at], separators=(",", ":"))
        digest = hmac.new(config.secret.encode(), message.encode(), hashlib.sha256).hexdigest()
        return f"{issued}.{digest}"

    def check_confirmation(self, config: StripeSettings, token: str) -> None:
        if not re.fullmatch(r"[0-9]{1,12}\.[0-9a-f]{64}", token):
            raise fail(409, "billing_confirmation_invalid")
        issued = int(token.split(".", 1)[0])
        if not 0 <= int(time.time()) - issued < 900 or not hmac.compare_digest(self.token(config, issued), token):
            raise fail(409, "billing_confirmation_expired")

    def scheduled(self, purchase: dict) -> bool:
        metadata = purchase.get("metadata")
        items = purchase.get("items")
        if (not isinstance(metadata, dict) or not isinstance(items, dict) or items.get("has_more")
                or not isinstance(items.get("data"), list) or len(items["data"]) != 1
                or not isinstance(items["data"][0], dict)):
            raise fail(409, "billing_subscription_changed")
        item = items["data"][0]
        end = timestamp(item.get("current_period_end"))
        if (stripe_id(purchase, "sub_") != self.subscription or purchase.get("livemode") is not True
                or stripe_id(purchase.get("customer"), "cus_") != self.customer
                or metadata.get("emlis_owner") != self.owner or metadata.get("emlis_product") != self.plan
                or metadata.get("emlis_price_id") != self.price or metadata.get("emlis_checkout_key") != self.checkout_key
                or stripe_id(item.get("price"), "price_") != self.price or item.get("quantity") != 1
                or purchase.get("collection_method") != "charge_automatically" or purchase.get("status") != "active"
                or purchase.get("schedule") or purchase.get("pending_update") or purchase.get("pause_collection")
                or end != self.paid_through or not in_future(end, datetime.now(timezone.utc))
                or type(purchase.get("cancel_at_period_end")) is not bool):
            raise fail(409, "billing_subscription_changed")
        # Never replace a custom cancellation date with the end of this period.
        if purchase.get("cancel_at") is not None:
            if timestamp(purchase["cancel_at"]) != end:
                raise fail(409, "billing_subscription_changed")
            return True
        return purchase["cancel_at_period_end"]

    def display(self, config: StripeSettings, scheduled: bool) -> dict:
        return {"billing_mode": "live", "plan_code": self.plan, "paid_through": self.paid_through,
                "scheduled": scheduled, "confirmation_token": None if scheduled else self.token(config, int(time.time()))}


async def paid_web_contract(owner: str, config: StripeSettings) -> PaidWebContract:
    # Availability of new sales is independent from managing existing paid access.
    if not config.livemode:
        raise fail(409, "billing_live_subscription_required")
    now = datetime.now(timezone.utc)
    try:
        subs, access = await asyncio.gather(
            fetch_rows("emlis_stripe_subscriptions", params={
                "user_id": f"eq.{owner}", "livemode": "eq.true", "stripe_status": "not.in.(canceled,incomplete_expired)",
                "select": "user_id,livemode,customer_id,subscription_id,price_id,plan_code,checkout_key,stripe_status,paid_through,reconciled_at",
                "limit": "2",
            }),
            fetch_rows("subscription_entitlements", params={
                "user_id": f"eq.{owner}", "status": "in.(active,cancelled,grace_period)",
                "or": f"(expires_at.is.null,expires_at.gt.{now.isoformat()})",
                "select": "user_id,store,store_ref,product_id,plan_code,status,expires_at", "limit": "2",
            }),
        )
    except (httpx.HTTPError, ValueError, RuntimeError) as exc:
        raise fail(503, "billing_storage_unavailable") from exc
    if len(subs) != 1 or len(access) != 1:
        raise fail(409, "billing_single_subscription_required")
    sub, grant = subs[0], access[0]
    plan = sub.get("plan_code")
    sid = stripe_id(sub.get("subscription_id"), "sub_")
    customer = stripe_id(sub.get("customer_id"), "cus_")
    price = stripe_id(sub.get("price_id"), "price_")
    paid = sub.get("paid_through")
    key = sub.get("checkout_key")
    revision = sub.get("reconciled_at")
    if (not sid or not customer or not price or plan not in ("plus", "premium")
            or not isinstance(revision, str) or not revision
            or sub.get("user_id") != owner or sub.get("livemode") is not True or sub.get("stripe_status") != "active"
            or grant.get("user_id") != owner or grant.get("store") != "stripe" or grant.get("store_ref") != sid
            or grant.get("plan_code") != plan or grant.get("product_id") != price
            or grant.get("status") not in ("active", "cancelled") or not in_future(paid, now)
            or not _same_expiry(grant.get("expires_at"), paid)
            or (price in (config.plus_price, config.premium_price) and config.price_for(plan) != price)
            or ((plan == "premium" or key is not None) and not checkout_uuid(key))):
        raise fail(409, "billing_subscription_changed")
    end = datetime.fromisoformat(paid.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
    return PaidWebContract(owner, sid, customer, price, plan, key, end, revision)


async def web_cancellation(authorization: str | None, confirmation: CancellationRequest | None = None) -> dict:
    owner = await _require_user_id(authorization)
    config = settings()
    if not config or not owner_can_use_billing(owner, config):
        raise fail(503, "billing_cancellation_unavailable")
    contract = await paid_web_contract(owner, config)
    path = f"subscriptions/{contract.subscription}"
    if confirmation is not None:
        contract.check_confirmation(config, confirmation.confirmation_token)
    scheduled = contract.scheduled(await stripe_request(config, "GET", path))
    if confirmation is not None and not scheduled:
        request_id = hashlib.sha256(confirmation.confirmation_token.encode()).hexdigest()
        result = await stripe_request(
            config, "POST", path, data={"cancel_at_period_end": "true"},
            idempotency_key=f"emlis-stop-renewal-{request_id}",
        )
        # A replayed response is not proof that renewal is still off. Only
        # signed webhooks may update stored access; never downgrade on click.
        if not contract.scheduled(result) or not contract.scheduled(await stripe_request(config, "GET", path)):
            raise fail(409, "billing_cancellation_unconfirmed")
        scheduled = True
    return contract.display(config, scheduled)


def register_stripe_web_routes(app: FastAPI) -> None:
    @app.get("/subscription/web/status")
    async def billing_status(response: Response, authorization: str | None = Header(default=None)) -> dict:
        owner = await _require_user_id(authorization)
        response.headers.update(NO_STORE)
        config = settings()
        if not config or not owner_can_use_billing(owner, config):
            unavailable = {"checkout_available": False, "price": None}
            return {"checkout_available": False, "portal_available": False, "subscription_status": None, "price": None,
                    "billing_mode": None, "payment_confirmed": False, "checkout_pending": False,
                    "offers": {"plus": unavailable, "premium": unavailable}}
        account = await web_account(owner, config)
        can_checkout = (config.checkout_open and (account.subscription_status is None or account.subscription_status in TERMINAL)
                        and (not config.livemode or (await build_subscription_state(owner)).subscription_tier == "free"))
        checkout_config = config if can_checkout else None
        plus, premium = await asyncio.gather(
            checkout_offer(checkout_config, account, "plus"),
            checkout_offer(checkout_config, account, "premium"),
        )
        return {**plus, "portal_available": account.customer_id is not None,
                "subscription_status": account.subscription_status, "offers": {"plus": plus, "premium": premium},
                "billing_mode": "live" if config.livemode else "test",
                "payment_confirmed": account.payment_confirmed, "checkout_pending": account.checkout_pending}

    @app.post("/subscription/web/checkout")
    async def checkout(response: Response, purchase: CheckoutRequest | None = None,
                       authorization: str | None = Header(default=None)) -> dict:
        owner = await _require_user_id(authorization)
        config = settings()
        if not config or not owner_can_use_billing(owner, config):
            raise fail(503, "billing_checkout_unavailable")
        plan_code = purchase.plan_code if purchase else "plus"
        price_id = checkout_price_id(config, plan_code)
        if not price_id:
            raise fail(503, "billing_checkout_unavailable")
        await available_price(config, plan_code, price_id)
        reserved = await rpc("emlis_stripe_checkout_reserve", {
            "p_user_id": owner, "p_livemode": config.livemode, "p_price_id": price_id, "p_origin": config.origin,
            "p_plan_code": plan_code,
        })
        state = reserved.get("status")
        if state in {"already_subscribed", "checkout_in_progress", "account_deletion_in_progress"}:
            raise fail(409, state)
        checkout_key = checkout_uuid(reserved.get("key"))
        if state != "ok" or not checkout_key or type(reserved.get("expires_at")) is not int:
            raise fail(503, "billing_checkout_unavailable")
        customer = await owned_customer(config, owner, reserved)
        if await customer_has_open_subscription(config, customer):
            raise fail(409, "already_subscribed")
        checkout_data = {
            "mode": "subscription", "customer": customer, "client_reference_id": owner,
            "managed_payments[enabled]": "false", "allowed_payment_method_types[0]": "card",
            "line_items[0][price]": price_id, "line_items[0][quantity]": "1",
            "subscription_data[metadata][emlis_owner]": owner, "subscription_data[metadata][emlis_product]": plan_code,
            "subscription_data[metadata][emlis_price_id]": price_id,
            "success_url": f"{config.origin}/app/settings?billing=success",
            "cancel_url": f"{config.origin}/app/settings?billing=cancelled", "expires_at": str(reserved["expires_at"]),
        }
        if reserved.get("include_checkout_key", True) is True:
            checkout_data["subscription_data[metadata][emlis_checkout_key]"] = checkout_key
        result = await stripe_request(config, "POST", "checkout/sessions", idempotency_key=f"emlis-checkout-{checkout_key}",
                                      data=checkout_data)
        if (result.get("livemode") is not config.livemode or result.get("customer") != customer
                or result.get("mode") != "subscription" or result.get("status") != "open"):
            raise fail(409, "checkout_in_progress")
        response.headers.update(NO_STORE)
        return hosted_link(result, "checkout.stripe.com")

    @app.get("/subscription/web/cancellation")
    async def review_cancellation(response: Response, authorization: str | None = Header(default=None)) -> dict:
        response.headers.update(NO_STORE)
        return await web_cancellation(authorization)

    @app.post("/subscription/web/cancellation")
    async def stop_renewal(response: Response, confirmation: CancellationRequest,
                           authorization: str | None = Header(default=None)) -> dict:
        response.headers.update(NO_STORE)
        return await web_cancellation(authorization, confirmation)

    @app.post("/subscription/web/portal")
    async def portal(response: Response, authorization: str | None = Header(default=None)) -> dict:
        owner = await _require_user_id(authorization)
        config = settings()
        if not config or not owner_can_use_billing(owner, config):
            raise fail(503, "billing_portal_unavailable")
        customer = (await web_account(owner, config)).customer_id
        if not customer:
            raise fail(409, "billing_customer_missing")
        portal_config = await stripe_request(config, "GET", f"billing_portal/configurations/{config.portal_configuration}")
        features = portal_config.get("features") or {}
        cancel = features.get("subscription_cancel") or {}
        if (portal_config.get("active") is not True or portal_config.get("livemode") is not config.livemode
                or cancel.get("enabled") is not True or cancel.get("mode") != "at_period_end"
                or (features.get("subscription_update") or {}).get("enabled") is not False):
            raise fail(503, "billing_portal_unavailable")
        result = await stripe_request(config, "POST", "billing_portal/sessions", data={
            "customer": customer, "configuration": config.portal_configuration,
            "return_url": f"{config.origin}/app/settings?billing=portal",
        })
        if result.get("livemode") is not config.livemode or result.get("customer") != customer:
            raise fail(503, "billing_portal_unavailable")
        response.headers.update(NO_STORE)
        return hosted_link(result, "billing.stripe.com")

    @app.post("/subscription/web/webhook", include_in_schema=False)
    async def webhook(request: Request) -> dict:
        config = settings()
        if not config:
            raise fail(503, "billing_webhook_unavailable")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 262_144:
                raise fail(413, "billing_event_too_large")
            body.extend(chunk)
        if not verify_signature(body, request.headers.get("Stripe-Signature"), config.secret):
            raise fail(400, "billing_signature_invalid")
        try:
            event = json.loads(body)
        except (ValueError, UnicodeError) as exc:
            raise fail(400, "billing_event_invalid") from exc
        event_id = stripe_id(event, "evt_")
        if not event_id or not isinstance(event, dict) or event.get("livemode") is not config.livemode:
            raise fail(400, "billing_event_invalid")
        subscription = event_subscription(event)
        state = await reconcile_event(config, event_id, subscription) if subscription else "ignored"
        return {"status": state}
