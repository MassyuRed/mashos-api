"""Exercise provider rejections through the worker without any live delivery."""

import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest

import api_emotion_submit as submit
import api_self_structure as storage
import astor_worker as worker
import emotion_notification
import native_fcm
import supabase_client
from astor_job_queue import AstorJob
from follow_request_notifications import FOLLOW_REQUEST_NOTIFICATION_BODY, follow_request_notification_data

SENDER = "00000000-0000-4000-8000-000000000001"
OWNER = "00000000-0000-4000-8000-000000000002"
REQUEST = "00000000-0000-4000-8000-000000000003"
DEVICE = "offline-device-private"
BODY = "offline-notification-private"
AUTH = "offline-authorization-private"
MESSAGE = "offline-provider-private"


def reject(monkeypatch, typed):
    error = {"code": 404, "status": "NOT_FOUND", "message": f"{MESSAGE} {DEVICE} UNREGISTERED"}
    if typed:
        error["details"] = [{
            "@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError",
            "errorCode": "UNREGISTERED",
        }]
    calls = []

    def provider(request):
        assert request.url.host == "fcm.googleapis.com"
        assert json.loads(request.content)["message"]["token"] == DEVICE
        calls.append(request.method)
        return httpx.Response(404, json={"error": error})

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(provider), **kw))
    monkeypatch.setattr(submit, "FCM_PUSH_ENABLED", True)
    monkeypatch.setattr(submit, "_has_fcm_v1_credentials", lambda: True)
    monkeypatch.setattr(submit, "_get_fcm_oauth_access_token", lambda: (AUTH, None, "offline", None))
    retire = AsyncMock(return_value=True)
    monkeypatch.setattr(native_fcm, "retire", retire)
    return calls, retire


def assert_private(result, caplog):
    for value in (BODY, AUTH, DEVICE, MESSAGE, OWNER, SENDER, REQUEST):
        assert value not in repr(result)
        assert value not in caplog.text


@pytest.mark.parametrize("kind", ["follow_request", "emotion_log"])
@pytest.mark.parametrize("typed", [True, False])
def test_provider_404_needs_structured_device_error(monkeypatch, caplog, typed, kind):
    calls, _ = reject(monkeypatch, typed)
    result = asyncio.run(submit._send_fcm_push_v1(
        tokens=[DEVICE], title="Emlis", body=BODY, data={"type": kind, "user_id": OWNER},
    ))
    assert calls == ["POST"]
    assert result["status"] == "failed"
    assert result["failure"] == 1 and result["success"] == 0
    assert result["reason"] == ("unregistered" if typed else "not_found")
    if kind == "emotion_log":
        assert result["errors"] == []
    else:
        assert result["errors"] in ([], [result["reason"]])
    assert_private(result, caplog)


@pytest.mark.parametrize("typed", [True, False])
def test_follow_rejection_identifies_recipient_and_keeps_provider_text_private(monkeypatch, caplog, typed):
    calls, retire = reject(monkeypatch, typed)
    monkeypatch.setattr(storage, "_get_follow_request_by_id", AsyncMock(return_value={
        "id": REQUEST, "requester_user_id": SENDER, "target_user_id": OWNER,
    }))
    monkeypatch.setattr(storage, "_is_already_registered", AsyncMock(return_value=False))
    monkeypatch.setattr(worker, "sb_get", AsyncMock(return_value=httpx.Response(200, json=[
        {"id": OWNER, "push_token": DEVICE, "push_enabled": True},
    ])))
    monkeypatch.setattr(worker, "sb_post_rpc", AsyncMock(return_value=httpx.Response(200, json=True)))
    payload = {
        "event_type": "follow_request", "actor_user_id": SENDER, "recipient_user_ids": [OWNER],
        "title": "Emlis", "body": FOLLOW_REQUEST_NOTIFICATION_BODY,
        "data": follow_request_notification_data(OWNER, REQUEST),
    }
    with pytest.raises(native_fcm.FcmFailure) as failed:
        asyncio.run(worker._handle_send_fcm_push_v1(user_id=SENDER, payload=payload))
    assert calls == ["POST"]
    assert failed.value.reason == ("unregistered" if typed else "not_found")
    if typed:
        retire.assert_awaited_once_with(OWNER, DEVICE)
    else:
        retire.assert_not_awaited()
    assert_private(failed.value, caplog)


@pytest.mark.parametrize("typed", [True, False])
def test_emotion_rejection_preserves_the_one_shot_claim(monkeypatch, caplog, typed):
    calls, retire = reject(monkeypatch, typed)
    monkeypatch.setattr(supabase_client, "sb_post_rpc", AsyncMock(return_value=httpx.Response(200, json=True)))
    monkeypatch.setattr(worker, "_notification_consent", AsyncMock(return_value=True))
    monkeypatch.setattr(worker, "_filter_current_emotion_recipients", AsyncMock(return_value=[OWNER]))
    monkeypatch.setattr(worker, "_resolve_emotion_log_push_targets", AsyncMock(return_value={DEVICE: OWNER}))
    job = AstorJob(
        job_key="fcm_push:emotion_log_once:offline", job_type="send_fcm_push_v1", user_id=SENDER,
        status="running", priority=5, attempts=1, max_attempts=1, worker_id="test-worker",
        run_after=None, started_at="2026-12-27T00:00:00Z", updated_at="2026-12-27T00:00:00Z",
        payload={
            "event_type": "emotion_log", "actor_user_id": SENDER, "recipient_mode": "user_ids",
            "recipient_user_ids": [OWNER], "exclude_user_ids": [SENDER],
            "title": "Emlis", "body": BODY, "data": {"type": "emotion_log", "target": "emotion_log"},
        },
    )
    done, failed = AsyncMock(), AsyncMock()
    asyncio.run(emotion_notification.settle_once(
        job, job.worker_id, worker._handle_send_fcm_push_v1, done, failed,
    ))
    assert calls == ["POST"]
    done.assert_not_awaited()
    failed.assert_awaited_once()
    assert failed.await_args.kwargs["claim"] is job
    reason = failed.await_args.kwargs["error"]
    if typed:
        assert reason == "native_fcm_unregistered"
        retire.assert_awaited_once_with(OWNER, DEVICE)
    else:
        assert reason == "native_fcm_not_found"
        retire.assert_not_awaited()
    assert_private(reason, caplog)
