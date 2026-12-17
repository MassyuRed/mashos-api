"""Run once per pinned, detached release copy. No real users, network or cloud access."""
from pathlib import Path
import asyncio
import os
import sys
from unittest.mock import AsyncMock
from types import SimpleNamespace
from uuid import uuid4


async def check(role, root):
    def reject(event, args):
        if event in ("socket.connect", "socket.sendto", "socket.getaddrinfo"):
            raise AssertionError("Network disabled")
    sys.addaudithook(reject)
    os.environ.clear()
    os.environ.update(PYTHON_DOTENV_DISABLED="1", HOME="/nonexistent", CLOUD_RUN_JOB="emlis-" + role,
                      CLOUD_RUN_TASK_COUNT="1", CLOUD_RUN_TASK_INDEX="0", CLOUD_RUN_TASK_ATTEMPT="0")
    sys.path.insert(0, str(root / "ai/services/ai_inference"))
    import app
    import emlis_schedule
    import supabase_client

    class Response:
        status_code = 200
        def __init__(self, val):
            self.val = val
        def json(self):
            return self.val
    calls = []
    async def rpc(name, data, **kwargs):
        key = ("bundle" if name == "emlis_cloud_bundle" else "slot", data["p_finish"])
        calls.append(key)
        return Response(key != refuse)
    supabase_client.sb_post_rpc = rpc
    if role == "daily":
        ok = {"status":"ok","errors":[], "self_structure_monthly":{"status":"not_due"}}
        app._rollover_reserved = work = AsyncMock(return_value=ok)
        invoke = app._run_rollover_once
    else:
        import api_cron_distribution as cron
        row = {"user_id":str(uuid4()), "distribution_key":"2026-12-17",
               "report_family":"reflection","created_at":"2026-12-17T01:00:00Z"}
        store = SimpleNamespace(list_pending_candidates=AsyncMock(return_value=[row]),
                                mark_bundle_delivered=AsyncMock())
        prefs = AsyncMock(return_value={row["user_id"]: {"notification_enabled": True}})
        cron.ReportDistributionPushStore = lambda: store
        cron.ReportDistributionSettingsStore = lambda: SimpleNamespace(fetch_settings_map_for_users=prefs)
        cron.is_bundle_due_for_settings = lambda **kw: True
        cron._fetch_push_tokens_for_users = AsyncMock(return_value={row["user_id"]: "synthetic"})
        cron._send_fcm_push = work = AsyncMock(return_value={"status": "sent"})
        async def invoke():
            return await app.run_report_distribution_push_once(
                body=app.ReportDistributionPushBatchRequest(limit=300, dry_run=False))
    refuse = ("slot", False)
    for attempt in ("1","0"):
        os.environ["CLOUD_RUN_TASK_ATTEMPT"] = attempt
        try:
            await invoke()
        except RuntimeError:
            pass
        else:
            raise AssertionError("Should refuse retry or duplicate")
        assert work.await_count == 0
    assert calls == [refuse]
    calls.clear()
    refuse = None
    await invoke()
    assert calls == [("slot", False)] + ([("bundle",False),("bundle",True)] if role == "push" else []) + [("slot",True)]
    assert work.await_count == 1
    calls.clear()
    if role == "push":
        refuse = ("bundle",False)
        assert (await invoke()).errors == 1
        assert work.await_count == 1 and calls == [("slot",False), refuse]
        refuse = None
        prefs.side_effect = TimeoutError("mock")
        try:
            await invoke()
        except TimeoutError:
            pass
        else:
            raise AssertionError("Cannot silently replace a failed preference read")
        prefs.side_effect = None
        assert work.await_count == 1
        calls.clear()
        store.mark_bundle_delivered.side_effect = TimeoutError("mock")
        assert (await invoke()).errors == 1
        assert calls == [("slot",False),("bundle",False)] and work.await_count == 2
    else:
        work.return_value = dict(ok, errors=["partial"])
        await invoke()
        assert calls == [("slot", False)] and work.await_count == 2
    print(role, "offline reservation checks passed")


if __name__ == "__main__":
    assert sys.argv[1] in ("push","daily")
    asyncio.run(check(sys.argv[1], Path(sys.argv[2]).resolve()))
