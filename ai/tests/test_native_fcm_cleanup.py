from hashlib import sha256
from unittest.mock import AsyncMock

import httpx
import pytest
import native_fcm as fcm
import supabase_client as sb
from test_native_uncertain_delivery import Fixture, MARK, OWNER


@pytest.mark.parametrize("status,code,expected", [
    (404, "UNREGISTERED", "unregistered"), (400, "UNREGISTERED", "bad_request"),
    (403, "SENDER_ID_MISMATCH", "sender_id_mismatch"), (400, "INVALID_ARGUMENT", "invalid_argument"),
    (401, "THIRD_PARTY_AUTH_ERROR", "third_party_auth"), (429, "QUOTA_EXCEEDED", "quota"),
    (404, "private", "not_found"), (503, "UNAVAILABLE", "unavailable"),
])
def test_limited_provider_codes(status, code, expected):
    detail = {"@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError", "errorCode": code}
    response = lambda **kw: httpx.Response(status, json={"error": kw})
    assert fcm.rejection(response(details=[detail])) == expected
    assert fcm.rejection(response(details=[dict(detail, **{"@type": "wrong"})])) != "unregistered"
    assert fcm.rejection(response(code=500, details=[detail])) != "unregistered"
    assert fcm.rejection(response(details=[detail, detail])) != "unregistered"
    assert fcm.rejection(httpx.Response(404, text=code)) == "not_found"
    assert str(fcm.FcmFailure("private")) == "native_fcm_unknown"


@pytest.mark.parametrize("event", ["follow_request", "watashi_map_updated"])
@pytest.mark.parametrize("status,reason,terminal", [
    (404, "unregistered", True), (404, "not_found", False), (429, "quota", False),
    (403, "sender_id_mismatch", True), (400, "invalid_argument", True),
])
def test_actual_claim_settles_without_replaying(monkeypatch, event, status, reason, terminal):
    f = Fixture(monkeypatch, event)
    f.outcomes = [status]
    monkeypatch.setattr(fcm, "rejection", lambda response: reason)
    cleanup = AsyncMock(side_effect=httpx.ReadTimeout("private"))
    monkeypatch.setattr(sb, "sb_post_rpc", cleanup)
    f.once()
    assert f.calls == [MARK]
    assert f.row["status"] == ("failed" if terminal else "queued")
    assert f.row["last_error"] == "native_fcm_" + reason
    if reason == "unregistered":
        cleanup.assert_awaited_once_with("emlis_retire_unregistered_fcm", {
            "p_owner": OWNER, "p_digest": sha256(b"device").hexdigest(),
        }, timeout=5.0)
    else:
        cleanup.assert_not_awaited()
