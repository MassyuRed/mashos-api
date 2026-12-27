import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest
import fcm_registration_review as check


@pytest.mark.parametrize("case", ["expired", "ok", "missing", "rotated", "many", "failure"])
def test_validation_is_bounded_and_never_replays(monkeypatch, case):
    uid = "00000000-0000-4000-8000-000000000001"
    calls = []
    error = {"error": {"code": 404, "details": [{
        "@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError", "errorCode": "UNREGISTERED"}]}}

    def inspect(request):
        calls.append(json.loads(request.content))
        if case == "failure":
            raise httpx.ReadTimeout("private")
        if case == "ok":
            return httpx.Response(200, json={"name": "accepted"})
        return httpx.Response(404, json=error if case == "expired" else {})

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(inspect), **kw))
    monkeypatch.setattr(check.api, "_get_fcm_oauth_access_token", lambda: ("private", None, "fixture", None))
    monkeypatch.setattr(check.api, "FCM_PUSH_ENABLED", True)
    monkeypatch.setattr(check.api, "_has_fcm_v1_credentials", lambda: True)
    monkeypatch.setattr(check.api, "_resolve_push_targets", AsyncMock(return_value={"old": uid}))

    async def read(path, *, params, **kw):
        if path.endswith("/profiles"):
            assert params["push_enabled"] == "eq.true" and params["push_token_updated_at"].startswith("lt.")
            return httpx.Response(200, json=[{"push_token": "new" if case == "rotated" else "old"}])
        assert params["status"] == "eq.failed" and params["select"].endswith("owners:payload->recipient_user_ids")
        return httpx.Response(200, json=[{
            "job_key": f"fcm_push:follow_request:{n}", "owners": [uid],
            "last_error": "native_notification_not_sent", "created_at": "2026-12-26T00:00:00Z",
        } for n in range(10 if case == "many" else 2)])

    monkeypatch.setattr(check, "sb_get", read)
    monkeypatch.setattr(check, "sb_patch", AsyncMock(return_value=httpx.Response(204)))
    monkeypatch.setattr(check.native_fcm, "retire", AsyncMock())
    asyncio.run(check._review())
    if case == "expired":
        check.native_fcm.retire.assert_awaited_once_with(uid, "old")
    else:
        check.native_fcm.retire.assert_not_awaited()
    if case in {"many", "rotated"}:
        assert calls == []
        check.sb_patch.assert_not_awaited()
        return
    assert calls == [{"validate_only": True, "message": {"token": "old", "data": {"check": "1"}}}]
    outcome = {"ok": "accepted", "expired": "unregistered", "missing": "not_found", "failure": "timeout"}[case]
    assert check.sb_patch.await_count == 2
    for call in check.sb_patch.await_args_list:
        assert call.kwargs["json"] == {"last_error": "native_notification_not_sent:validation_" + outcome}
        assert call.kwargs["params"]["status"] == "eq.failed"
