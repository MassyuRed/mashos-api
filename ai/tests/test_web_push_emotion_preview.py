"""Exercise the Web Push worker with synthetic claims and a local encryption boundary."""
import asyncio
import base64
import json
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest

import api_emotion_submit
import web_push as web


OWNER, ACTOR, SOURCE, EVENT, FIRST, SECOND = [str(UUID(int=i)) for i in range(1, 7)]
SECRET = "private-diary-text"
ROW = {
    "id": 15, "owner_name": "  ひなた🌙 ", "created_at": "2026-12-27T12:00:00Z", "is_read": False,
    "memo": SECRET, "response": SECRET, "category": SECRET,
    "items": [{"type": "喜び", "strength": "strong", "memo": SECRET},
              {"type": "不安", "strength": "weak", "comment": SECRET}],
}
MESSAGE = {"type": "emotion_log", "event_id": EVENT}
PREVIEW = {"name": "ひなた🌙", "items": [
    {"type": "喜び", "strength": "strong"}, {"type": "不安", "strength": "weak"},
]}


@pytest.fixture
def delivery(monkeypatch):
    pending, states, encrypted, sent, calls = [], [], [], [], []
    config = SimpleNamespace(key_id="key", private_key=object(), subject="mailto:a@example.invalid")
    monkeypatch.setattr(web, "web_push_config", lambda: config)
    allowed = AsyncMock(return_value=[OWNER])
    monkeypatch.setattr(api_emotion_submit, "_filter_current_emotion_recipients", allowed)
    consent = AsyncMock(return_value=True)
    monkeypatch.setattr(web, "_delivery_consent", consent)
    data = {"event_id": EVENT}
    meta = {**MESSAGE, "id": EVENT, "owner_id": OWNER, "actor_id": ACTOR, "source_id": SOURCE}
    claim = {"endpoint": "https://web.push.apple.com/synthetic-device",
             "auth": base64.urlsafe_b64encode(bytes(16)).decode().rstrip("="),
             "p256dh": base64.urlsafe_b64encode(bytes(65)).decode().rstrip("=")}

    async def rpc(name, args):
        calls.append(name)
        assert args["p_event"] == EVENT
        if name == "web_push_finish_delivery":
            states.append(args["p_state"])
            assert set(args) == {"p_event", "p_claim", "p_subscription", "p_state"}
            return True
        assert args["p_owner"] == OWNER
        if name == "web_push_pending_subscriptions":
            return [FIRST, SECOND][:len(pending)]
        if name == "web_push_event_metadata":
            return meta
        if name == "web_push_claim_delivery":
            return {**claim, "claim_id": args["p_subscription"]}
        assert name == "web_push_emotion_feed_item"
        assert args == {"p_event": EVENT, "p_owner": OWNER, "p_mark_read": False}
        item = pending.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    class Encoder:
        def __init__(self, subscription):
            assert subscription["endpoint"] == claim["endpoint"]

        def encode(self, body, content_encoding):
            assert content_encoding == "aes128gcm"
            encrypted.append(json.loads(body))
            return {"body": b"synthetic-ciphertext"}

    class Transport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            assert request.content == b"synthetic-ciphertext"
            assert request.headers["Content-Encoding"] == "aes128gcm"
            sent.append(request)
            return httpx.Response(201)

    monkeypatch.setattr(web, "web_push_rpc", rpc)
    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda **_: Transport())
    monkeypatch.setitem(sys.modules, "py_vapid", SimpleNamespace(
        Vapid=lambda **_: SimpleNamespace(sign=lambda _: {})))
    monkeypatch.setitem(sys.modules, "pywebpush", SimpleNamespace(WebPusher=Encoder, WebPushException=RuntimeError))

    def run(*items):
        pending.extend(items)
        return asyncio.run(web.deliver_web_push_job(OWNER, data))
    return SimpleNamespace(run=run, allowed=allowed, consent=consent, data=data, calls=calls,
                           states=states, encrypted=encrypted, sent=sent, config=config,
                           claim=claim, Transport=Transport)


def test_only_selected_emotion_labels_reach_encryption(delivery, caplog):
    d = delivery
    result = d.run(ROW)
    assert result == {"status": "settled", "counts": {"accepted": 1}}
    assert d.encrypted == [{**MESSAGE, "preview": PREVIEW}]
    assert d.data == {"event_id": EVENT}
    assert d.states == ["accepted"] and len(d.sent) == 1
    assert d.calls == ["web_push_pending_subscriptions", "web_push_event_metadata", "web_push_claim_delivery",
                       "web_push_emotion_feed_item", "web_push_finish_delivery"]
    d.allowed.assert_awaited_once_with(owner_user_id=ACTOR, viewer_user_ids=[OWNER])
    assert d.consent.await_count == 2
    for value in (SECRET, PREVIEW["name"], "喜び", "不安"):
        assert value not in caplog.text + repr(result) + repr(d.sent[0].headers) + repr(d.data)


def test_all_five_emotions_and_three_strengths_are_supported():
    items = [{"type": label, "strength": ["weak", "medium", "strong"][i % 3]}
             for i, label in enumerate(("喜び", "怒り", "悲しみ", "平穏", "不安"))]
    assert web._emotion_preview(dict(ROW, items=items)) == {"name": PREVIEW["name"], "items": items}


@pytest.mark.parametrize("changes", [
    {"owner_name": name} for name in (None, "", "   ", "あ" * 61, "a\n", "\x00b", "\u202e名前",
                                     "名前\u2066", "名前\u200f", "名前\u2028", "名前\u2029")
] + [{"items": items} for items in (
    [], None, [{}], ["private"], [{"type": "自己理解", "strength": "strong"}],
    [{"type": "平穏", "strength": SECRET}], [{"type": [], "strength": "weak"}],
    [{"type": "喜び", "strength": "medium"}, {"type": "喜び", "strength": "weak"}],
)])
def test_invalid_content_uses_generic_notification(delivery, changes):
    delivery.run(dict(ROW, **changes))
    assert delivery.encrypted == [MESSAGE]


@pytest.mark.parametrize("item", [None, {}, dict(ROW, id=True), dict(ROW, id=0),
                                  dict(ROW, viewer_user_id=ACTOR), dict(ROW, owner_user_id=OWNER)])
def test_missing_or_foreign_row_never_sends(delivery, item):
    delivery.run(item)
    assert delivery.states == ["failed"] and not delivery.sent and not delivery.encrypted


@pytest.mark.parametrize("step", ["blocked", "before", "after"])
def test_recipient_and_consent_checks_precede_preview(delivery, step):
    if step == "blocked":
        delivery.allowed.return_value = []
    else:
        delivery.consent.side_effect = [False] if step == "before" else [True, False]
    delivery.run(ROW)
    assert "web_push_emotion_feed_item" not in delivery.calls and not delivery.sent
    assert delivery.states == (["failed"] if step == "after" else [])


def test_each_device_rechecks_current_visibility(delivery):
    delivery.run(ROW, None)
    assert delivery.encrypted == [{**MESSAGE, "preview": PREVIEW}]
    assert delivery.states == ["accepted", "failed"]


def test_pre_send_storage_error_closes_claim_as_retryable(delivery):
    with pytest.raises(RuntimeError, match="temporarily unavailable"):
        delivery.run(RuntimeError(SECRET))
    assert delivery.states == ["retry"] and not delivery.sent


def test_other_notification_types_never_include_a_preview(delivery):
    for kind in sorted(web.EVENT_TYPES - {"emotion_log"}):
        result = asyncio.run(web.send_web_push(
            delivery.Transport(), delivery.config, delivery.claim, kind, EVENT, emotion_item=ROW))
        assert result == "accepted"
        assert delivery.encrypted[-1] == {"type": kind, "event_id": EVENT}
