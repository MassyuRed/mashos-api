"""Offline regression test against a pinned push or worker copy. No credentials or network."""
import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4


def reject(event, args):
    if event in ("socket.connect", "socket.sendto", "socket.getaddrinfo"):
        raise AssertionError("Network disabled")


async def run(role, root):
    sys.addaudithook(reject)
    os.environ.clear()
    os.environ.update(PYTHON_DOTENV_DISABLED="1", HOME="/nonexistent", CLOUD_RUN_JOB="emlis-push",
                      CLOUD_RUN_TASK_COUNT="1", CLOUD_RUN_TASK_INDEX="0", CLOUD_RUN_TASK_ATTEMPT="0")
    sys.path.insert(0, str(root / "ai/services/ai_inference"))
    import httpx
    import app
    import api_emotion_submit as api
    import supabase_client as sb

    uid, actor = str(uuid4()), str(uuid4())
    api._ensure_supabase_config = lambda: None
    sent = AsyncMock(return_value={"status": "sent", "success": 1, "failure": 0})
    marked = AsyncMock()
    history = []
    if role == "push":
        import api_cron_distribution as cron
        row = {"user_id":uid, "distribution_key":"2026-12-17", "report_family":"reflection",
               "created_at":"2026-12-17T01:00:00Z"}
        store = SimpleNamespace(list_pending_candidates=AsyncMock(return_value=[row]), mark_bundle_delivered=marked)
        cron.ReportDistributionPushStore = lambda: store
        prefs = {uid: {"notification_enabled": True}}
        cron.ReportDistributionSettingsStore = lambda: SimpleNamespace(fetch_settings_map_for_users=AsyncMock(return_value=prefs))
        cron.is_bundle_due_for_settings = lambda **kw: True
        cron._send_fcm_push = sent

        async def invoke():
            result = await app.run_report_distribution_push_once(body=app.ReportDistributionPushBatchRequest(limit=300, dry_run=False))
            return "error" if result.errors else "sent" if result.sent else "skipped"
    else:
        import astor_worker as worker
        worker._send_fcm_push = sent

        async def invoke():
            try:
                result = await worker._handle_send_fcm_push_v1(user_id=actor, payload={
                    "body":"fixture", "title":"Emlis", "recipient_mode":"user_ids",
                    "event_type":"generic", "recipient_user_ids":[uid], "data":{}})
            except RuntimeError:
                return "error"
            return "sent" if result["status"] == "sent" else "skipped"

    async def profiles(path, params, **kwargs):
        assert path == "/rest/v1/profiles"
        secure = "push_enabled" in params["select"]
        history.append("profile" if secure else "unsafe")
        if case == "error" or (case == "fallback" and secure):
            return httpx.Response(503, json={})
        if case == "timeout":
            raise TimeoutError("synthetic")
        row = {"id": uid, "push_token":"fake-device"}
        if secure and case != "malformed":
            row["push_enabled"] = case == "enabled"
        return httpx.Response(200, json=[row], headers={"Content-Range":"0-0/1"})

    async def rpc(name, data, **kwargs):
        if name == "emotion_notification_unique_tokens":
            assert data["p_recipient_ids"] == [uid]
            history.append("check")
            if case in ("fallback", "error"):
                return httpx.Response(503, json={})
            if case == "timeout":
                raise TimeoutError("synthetic")
            if case == "malformed":
                return httpx.Response(200, json=[{"user_id":uid}])
            return httpx.Response(200, json=[{"user_id": uid, "token":"fake-device"}] if case == "enabled" else [])
        assert name in {"emlis_cloud_schedule", "emlis_cloud_bundle"}
        history.append(("slot" if name == "emlis_cloud_schedule" else "permit") + ("-finish" if data["p_finish"] else ""))
        return httpx.Response(200, json=True)

    api._sb_get_shared = profiles
    api.sb_post_rpc = sb.sb_post_rpc = rpc
    failures = []
    for case in ("fallback", "error", "timeout", "malformed", "disabled", "enabled"):
        sent.reset_mock()
        marked.reset_mock()
        history.clear()
        result = await invoke()
        print(role, case, result, "sends", sent.await_count, "marked", marked.await_count, history)
        failed_read = case not in ("disabled", "enabled")
        if (sent.await_count != int(case == "enabled") or "unsafe" in history
                or (failed_read and (result != "error" or marked.await_count or "permit" in history))
                or (not failed_read and (result == "error" or (role == "push" and marked.await_count != 1)))):
            failures.append(case)
    assert not failures, failures


if __name__ == "__main__":
    assert sys.argv[1] in ("push", "worker")
    asyncio.run(run(sys.argv[1], Path(sys.argv[2]).resolve()))
