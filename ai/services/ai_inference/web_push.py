"""Authenticated Web Push delivery, independent of the mobile FCM transport."""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import logging
import os
import re
import unicodedata
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from supabase_client import sb_post_rpc

EVENT_TYPES = {
    "emotion_log",
    "follow_request",
    "deep_insight_theme_ready",
    "watashi_map_updated",
}
_BASE64URL = re.compile(r"[A-Za-z0-9_-]+\Z", re.ASCII)
_OPAQUE_PATH = r"[A-Za-z0-9_.:~-]{12,960}"
_PROVIDER_PATHS = {
    "fcm.googleapis.com": re.compile(rf"/fcm/send/{_OPAQUE_PATH}\Z"),
    "web.push.apple.com": re.compile(rf"/{_OPAQUE_PATH}\Z"),
    "updates.push.services.mozilla.com": re.compile(rf"/(?:wpush|push)/v[12]/{_OPAQUE_PATH}\Z"),
}
_LOGGER = logging.getLogger(__name__)
_EMOTIONS = frozenset({"喜び", "悲しみ", "怒り", "不安", "平穏"})
_STRENGTHS = frozenset({"weak", "medium", "strong"})


@dataclass(frozen=True)
class WebPushConfig:
    public_key: str
    key_id: str
    subject: str
    private_key: ec.EllipticCurvePrivateKey = field(repr=False)


def valid_uuid(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Invalid identifier")
    result = UUID(value)
    if not result.int or str(result) != value:
        raise ValueError("Invalid identifier")
    return value


def decode_base64url(value: object, length: int) -> bytes:
    if not isinstance(value, str) or len(value) != (length * 8 + 5) // 6 or not _BASE64URL.fullmatch(value):
        raise ValueError("Invalid key")
    data = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    if len(data) != length or base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii") != value:
        raise ValueError("Invalid key")
    return data


@lru_cache(maxsize=1)
def web_push_config() -> WebPushConfig | None:
    if os.getenv("EMLIS_WEB_PUSH_ENABLED") != "true":
        return None

    try:
        raw = decode_base64url(os.environ.get("EMLIS_WEB_PUSH_VAPID_PRIVATE_KEY"), 32)
        private_key = ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())
        subject = os.environ.get("EMLIS_WEB_PUSH_VAPID_SUBJECT", "")
        if not re.fullmatch(r"(?:mailto:[A-Za-z0-9._+%-]+@|https://)(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,63}", subject):
            raise ValueError("Invalid contact")
        public_key = private_key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint,
        )
    except ValueError:
        _LOGGER.warning("Web Push configuration is incomplete")
        return None
    return WebPushConfig(
        public_key=base64.urlsafe_b64encode(public_key).rstrip(b"=").decode("ascii"),
        key_id=hashlib.sha256(public_key).hexdigest(),
        subject=subject,
        private_key=private_key,
    )


def endpoint_origin(endpoint: object) -> str:
    """Require a canonical HTTPS provider endpoint. Do not accept redirects."""
    if not isinstance(endpoint, str) or not endpoint.isascii() or len(endpoint) > 1024:
        raise ValueError("Invalid push endpoint")
    if any(char.isspace() or ord(char) < 33 for char in endpoint):
        raise ValueError("Invalid push endpoint")
    uri = urlsplit(endpoint)
    shape = _PROVIDER_PATHS.get(uri.netloc)
    if (uri.scheme != "https" or not shape or uri.query or uri.fragment
            or not shape.fullmatch(uri.path) or endpoint != f"https://{uri.netloc}{uri.path}"):
        raise ValueError("Unsupported push endpoint")
    return f"https://{uri.netloc}"


def subscription_args(data: object) -> dict:
    if type(data) is not dict or type(data.get("keys")) is not dict:
        raise ValueError("Invalid subscription")
    endpoint = data.get("endpoint")
    endpoint_origin(endpoint)
    p256dh = data["keys"].get("p256dh")
    auth = data["keys"].get("auth")
    point = decode_base64url(p256dh, 65)
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
    decode_base64url(auth, 16)
    expiry = data.get("expirationTime")
    if expiry is not None:
        if type(expiry) is not int or not 0 < expiry <= 253402300799000:
            raise ValueError("Invalid expiration")
        expires_at = datetime.fromtimestamp(expiry / 1000, timezone.utc)
        if expires_at <= datetime.now(timezone.utc):
            raise ValueError("Expired subscription")
        expiry = expires_at.isoformat()
    return {"p_endpoint": endpoint, "p_p256dh": p256dh, "p_auth": auth, "p_expires_at": expiry}


async def web_push_rpc(name: str, arguments: dict):
    try:
        response = await sb_post_rpc(name, arguments, timeout=6.0)
        if response.status_code == 200:
            return response.json()
        if response.status_code == 204:
            return None
    except (ValueError, httpx.HTTPError):
        pass
    # Exception and response bodies can include credentials or database row values.
    raise RuntimeError("Web Push storage unavailable") from None


async def eligible_notice(owner_id: str, event_id: str) -> dict | None:
    event = await web_push_rpc("web_push_event_metadata", {"p_event": event_id, "p_owner": owner_id})
    if event is None:
        return None
    if (type(event) is not dict or event.get("id") != event_id or event.get("owner_id") != owner_id
            or event.get("type") not in EVENT_TYPES):
        raise RuntimeError("Invalid Web Push event metadata")
    actor = valid_uuid(event.get("actor_id"))
    source = valid_uuid(event.get("source_id"))
    if event["type"] == "emotion_log":
        from api_emotion_submit import _filter_current_emotion_recipients

        permitted = await _filter_current_emotion_recipients(owner_user_id=actor, viewer_user_ids=[owner_id])
        if permitted != [owner_id]:
            return None
    elif event["type"] == "follow_request":
        from api_self_structure import _is_already_registered

        if await _is_already_registered(actor, owner_id):
            return None
    elif event["type"] == "watashi_map_updated":
        from analysis_cumulative_service import read_maps, watashi_map_plan_allowed

        current = await read_maps(owner_id, limit=1, metadata_only=True)
        if (not watashi_map_plan_allowed(current["subscription_tier"]) or not current["items"]
                or current["items"][0]["id"] != source):
            return None
    return event


def _emotion_preview(item: dict) -> dict | None:
    """Project only known labels and the displayed name. Never copy the feed row."""
    name, values = item.get("owner_name"), item.get("items")
    if (type(name) is not str or not 1 <= len(name.strip()) <= 60
            or any(unicodedata.category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for char in name)
            or type(values) is not list or not 1 <= len(values) <= len(_EMOTIONS)):
        return None
    seen = set()
    labels = []
    for value in values:
        if type(value) is not dict:
            return None
        emotion, strength = value.get("type"), value.get("strength")
        if (type(emotion) is not str or emotion not in _EMOTIONS or emotion in seen
                or type(strength) is not str or strength not in _STRENGTHS):
            return None
        seen.add(emotion)
        labels.append({"type": emotion, "strength": strength})
    return {"name": name.strip(), "items": labels}


async def send_web_push(
    transport: httpx.AsyncBaseTransport,
    config: WebPushConfig,
    subscription: dict,
    event_type: str,
    event_id: str,
    *,
    emotion_item: dict | None = None,
) -> str:
    """Only an authorized emotion notification can include a preview."""
    from py_vapid import Vapid
    from pywebpush import WebPusher, WebPushException

    if event_type not in EVENT_TYPES:
        raise ValueError("Invalid Web Push event")
    valid_uuid(event_id)
    try:
        endpoint = subscription["endpoint"]
        origin = endpoint_origin(endpoint)
        keys = {"p256dh": subscription["p256dh"], "auth": subscription["auth"]}
        # Keys are checked at registration and again before encryption.
        decode_base64url(keys["p256dh"], 65)
        decode_base64url(keys["auth"], 16)
        notice = {"type": event_type, "event_id": event_id}
        if event_type == "emotion_log" and emotion_item is not None:
            preview = _emotion_preview(emotion_item)
            if preview is not None:
                notice["preview"] = preview
        payload = json.dumps(notice, separators=(",", ":")).encode("utf-8")
        encoded = WebPusher({"endpoint": endpoint, "keys": keys}).encode(payload, content_encoding="aes128gcm")
        authorization = Vapid(private_key=config.private_key).sign({
            "aud": origin, "sub": config.subject, "exp": int(datetime.now(timezone.utc).timestamp()) + 3600,
        })
        headers = {
            **authorization,
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": "3600",
            "Topic": event_id.replace("-", ""),
        }
    except (ValueError, KeyError, WebPushException):
        return "failed"

    try:
        # Transport-level dispatch avoids redirect following and HTTP client URL logging.
        request = httpx.Request("POST", endpoint, content=encoded["body"], headers=headers,
                                extensions={"timeout": httpx.Timeout(5.0).as_dict()})
        response = await transport.handle_async_request(request)
        try:
            status = response.status_code
        finally:
            await response.aclose()
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
        return "retry"
    except httpx.RequestError:
        # The provider can have accepted the request before a response was lost.
        return "unknown"

    if 200 <= status < 300:
        return "accepted"
    if status in (404, 410):
        return "expired"
    if status in (429, 500, 502, 503, 504):
        return "retry"
    return "failed"


async def enqueue_due_web_push() -> int:
    config = web_push_config()
    if not config:
        return 0
    count = await web_push_rpc("web_push_enqueue_theme_due", {"p_key_id": config.key_id})
    await web_push_rpc("web_push_prune", {})
    if type(count) is not int:
        raise RuntimeError("Invalid Web Push schedule response")
    return count


async def _delivery_consent(event: dict, owner_id: str) -> bool:
    # This gate is only for delivery; stored-notice read paths stay unchanged.
    event_type = event.get("type")
    if event_type not in {"emotion_log", "watashi_map_updated", "deep_insight_theme_ready", "deep_insight_record_ready"}:
        return True
    from health_consent_guard import read_current_consent
    actors = [owner_id]
    if event_type == "emotion_log":
        actors.append(valid_uuid(event.get("actor_id")))
    for uid in dict.fromkeys(actors):
        if not (await read_current_consent(uid))["granted"]:
            return False
    return True


async def _send_claimed_emotion(transport, config, subscription, event, owner_id, event_id) -> str:
    # Resolve again per device, after the claim. The RPC rechecks access and
    # requires one matching row for this event, author and recipient.
    try:
        item = await web_push_rpc("web_push_emotion_feed_item", {
            "p_event": event_id, "p_owner": owner_id, "p_mark_read": False,
        })
    except (RuntimeError, OSError, httpx.HTTPError):
        # No provider request has been made. Settle this claim as retryable.
        return "retry"
    if (type(item) is not dict or type(item.get("id")) is not int or not 0 < item["id"] < 2**63
            or type(item.get("is_read")) is not bool
            or item.get("viewer_user_id", owner_id) != owner_id
            or item.get("owner_user_id", event["actor_id"]) != event["actor_id"]):
        return "failed"
    return await send_web_push(transport, config, subscription, "emotion_log", event_id, emotion_item=item)


async def deliver_web_push_job(owner_id: str, payload: dict) -> dict:
    config = web_push_config()
    if not config:
        return {"status": "disabled"}
    owner_id = valid_uuid(owner_id)
    event_id = valid_uuid(payload.get("event_id"))
    arguments = {"p_event": event_id, "p_owner": owner_id, "p_key_id": config.key_id}
    subscriptions = await web_push_rpc("web_push_pending_subscriptions", arguments)
    if type(subscriptions) is not list or len(subscriptions) > 10:
        raise RuntimeError("Invalid Web Push recipient list")

    counts: dict[str, int] = {}
    retry = False
    async with httpx.AsyncHTTPTransport(trust_env=False, retries=0) as transport:
        for subscription_id in subscriptions:
            try:
                subscription_id = valid_uuid(subscription_id)
                event = await eligible_notice(owner_id, event_id)
                if event is None or not await _delivery_consent(event, owner_id):
                    break
                subscription = await web_push_rpc("web_push_claim_delivery", {
                    **arguments, "p_subscription": subscription_id,
                })
                if subscription is None:
                    continue
                if type(subscription) is not dict:
                    raise RuntimeError("Invalid Web Push claim")
                claim_id = valid_uuid(subscription["claim_id"])
                if not await _delivery_consent(event, owner_id):
                    # The claim was made but nothing was sent; finish it without retry.
                    status = "failed"
                elif event["type"] == "emotion_log":
                    status = await _send_claimed_emotion(transport, config, subscription, event, owner_id, event_id)
                else:
                    status = await send_web_push(transport, config, subscription, event["type"], event_id)
            except Exception:
                if "unconfirmed" not in counts:
                    raise
                # Preserve the earlier uncertainty when a later device needs
                # another pass. Only unclaimed and retryable devices can run.
                retry = True
                break
            try:
                recorded = await web_push_rpc("web_push_finish_delivery", {
                    "p_event": event_id, "p_subscription": subscription_id, "p_claim": claim_id, "p_state": status,
                })
            except (RuntimeError, OSError, httpx.HTTPError):
                recorded = None
            # A provider result and its durable recording are separate. Never
            # reopen the claim or count a rejected or missing acknowledgement.
            if recorded is not True:
                status = "unconfirmed"
            counts[status] = counts.get(status, 0) + 1
            retry |= status == "retry"
    if "unconfirmed" in counts:
        return {"status": "unconfirmed", "counts": counts, "retry": retry}
    if retry:
        raise RuntimeError("Web Push provider temporarily unavailable")
    return {"status": "settled", "counts": counts}
