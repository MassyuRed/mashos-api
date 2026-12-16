"""Exercise the staged worker's actual notification code in an offline child."""
import asyncio
import json
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

PRIVATE = "sensitive_synthetic_92652"


def test_notification_worker(tmp_path):
    ops = Path(__file__).resolve().parents[1]
    stage = runpy.run_path(str(ops / "stage.py"))
    out = tmp_path / "worker"
    stage["stage"](ops.parents[1], "worker", out, candidate=True)
    assert "emotion_notification.patch" in json.loads((out / "manifest.json").read_text())["candidate_patches"]
    child = subprocess.run([sys.executable, "-B", "-I", str(Path(__file__).resolve())], cwd=out,
                           env={"PATH": os.environ.get("PATH", os.defpath), "PYTHON_DOTENV_DISABLED": "1",
                                "TMPDIR": str(tmp_path)}, capture_output=True, text=True, timeout=90)
    assert child.returncode == 0, child.stderr
    assert "offline checks complete" in child.stdout
    assert PRIVATE not in child.stdout + child.stderr


async def exercise():
    import api_emotion_submit as api
    import astor_emotion_log_feed_enqueue as feed
    import astor_job_queue as queue
    import astor_worker as worker
    import emotion_follower_visibility as visibility
    import emotion_notification as notice
    import fcm_push_queue as push
    import supabase_client
    import httpx

    owner, key, viewer, muted, denied = (str(uuid4()) for _ in range(5))
    items = [{"type": "平穏", "strength": "medium"}]
    args = dict(owner_user_id=owner, input_id=key, created_at="2026-12-16T00:00:00Z",
                emotion_details=[{**items[0], "memo": PRIVATE}])
    jobs, writes = {}, []
    mode = ""
    api._ensure_supabase_config = push.ensure_supabase_config = queue.ensure_supabase_config = lambda: None
    api.FCM_PUSH_ENABLED = api.FCM_PUSH_QUEUE_ENABLED = api.FCM_PUSH_QUEUE_FALLBACK_DIRECT = True
    feed.ASTOR_WORKER_QUEUE_ENABLED = feed.ASTOR_FRIEND_FEED_ENQUEUE_ENABLED = True
    api.invalidate_prefix = AsyncMock()
    api._send_fcm_push = AsyncMock(side_effect=AssertionError("Direct fallback forbidden"))

    async def get(path, *, params, **kw):
        name = path.rsplit("/", 1)[-1]
        if mode == name:
            return httpx.Response(503, text=PRIVATE)
        if name == "myprofile_links":
            ids = [] if mode == "empty" else [viewer, viewer, owner, muted, denied]
            return httpx.Response(200, json=[{"viewer_user_id": uid} for uid in ids])
        if name == "profiles":
            return httpx.Response(200, json=[{"display_name": "架空"}])
        assert name == "emotion_notification_settings"
        assert "owner_user_id.eq." + owner in params["or"]
        assert f"and(viewer_user_id.eq.{viewer},owner_user_id.eq.{viewer})" in params["or"]
        assert denied not in params["viewer_user_id"] and params["is_enabled"] == "eq.false"
        if mode == "bad_settings":
            return httpx.Response(200, json=[{"viewer_user_id": denied}])
        return httpx.Response(200, json=[{"viewer_user_id": uid}
                                         for uid in ([viewer] if mode == "mute" else [muted])
                                         if uid in params["viewer_user_id"]])

    async def rpc(name, payload, **kw):
        if name == "emlis_notification_current":
            assert payload["p_owner"] == owner and payload["p_viewer"] == viewer
            return httpx.Response(200, json=mode != "removed")
        if name == "emotion_notification_recipients_allowed":
            if mode == "grants":
                raise TimeoutError(PRIVATE)
            return httpx.Response(200, json=[uid for uid in payload["p_viewer_user_ids"]
                                             if uid != denied and mode != "revoke"])
        assert name == "emotion_notification_unique_tokens" and payload["p_recipient_ids"] == [viewer]
        return httpx.Response(200, json=[{"user_id": viewer, "token": PRIVATE + suffix}
                                          for suffix in (("a", "b") if mode == "partial" else ("a",))])

    async def insert(path, **kw):
        assert path.endswith("friend_emotion_feed")
        assert len(kw["json"]) == 1 and kw["json"][0]["viewer_user_id"] == viewer
        assert kw["json"][0]["items"] == items and PRIVATE not in str(kw["json"])
        writes.append(kw["json"])
        if mode == "feed_lost":
            raise TimeoutError(PRIVATE)
        return httpx.Response(503 if mode == "feed_reject" else 201, text=PRIVATE)

    async def enqueue(path, **kw):
        assert "ignore-duplicates" in kw["prefer"] and kw["params"] == {"on_conflict": "job_key"}
        row = kw["json"]
        assert PRIVATE not in str(row) and row["max_attempts"] == 1
        assert row["payload"]["body"] == "架空さんが『平穏（中）』を入力しました"
        job_key = row["job_key"]
        if job_key in jobs:
            return httpx.Response(201, json=[])
        jobs[job_key] = row
        if mode == "queue_lost":
            raise TimeoutError(PRIVATE)
        return httpx.Response(201, json=[row])

    api._sb_get_shared, api._sb_post_shared = get, insert
    supabase_client.sb_post_rpc = visibility.sb_post_rpc = api.sb_post_rpc = rpc
    queue.enqueue_job = AsyncMock()
    push.sb_post = enqueue
    for mode in ("myprofile_links", "profiles", "grants", "emotion_notification_settings", "bad_settings"):
        assert await notice.notify(**args) == "retry", mode
    for mode in ("empty", "revoke"):
        assert await notice.notify(**args) == "skipped"
    assert await notice.notify(**{**args, "emotion_details": [{"type": "自己理解"}]}) == "skipped"
    assert await notice.notify(**{**args, "emotion_details": [{"type": PRIVATE}]}) == "inspect"
    assert not writes and not jobs
    for mode in ("feed_lost", "feed_reject"):
        assert await notice.notify(**args) == "inspect"
    assert len(writes) == 2 and not jobs
    mode = "queue_lost"
    assert await notice.notify(**args) == "inspect"
    assert len(jobs) == 1
    # Outer input claim prevents a second feed write. Independently verify
    # that even a repeated queue insertion cannot revive the first generation.
    row = next(iter(jobs.values()))
    assert not await push._insert_push_job_once(job_key=row["job_key"], user_id=owner,
        payload=row["payload"], priority=5, max_attempts=1)
    mode = "normal"
    assert await notice.notify(**{**args, "input_id": str(uuid4())}) == "queued"
    assert len(jobs) == 2
    api.FCM_PUSH_QUEUE_ENABLED = False
    assert await notice.notify(**{**args, "input_id": str(uuid4())}) == "inspect"
    api._send_fcm_push.assert_not_called()
    assert len(jobs) == 2

    # Feed and device permissions are independent in time. Exercise the
    # actual FCM worker including its last-moment token ownership check.
    job = SimpleNamespace(**{**row, "attempts": 1})
    for mode in ("mute", "revoke", "emotion_notification_settings", "removed", "partial", "lost", "sent"):
        outcomes = [{"status": "sent"}, TimeoutError(PRIVATE)] if mode == "partial" else [
            TimeoutError(PRIVATE) if mode == "lost" else {"status": "sent"}]
        worker._send_fcm_push = AsyncMock(side_effect=outcomes)
        done, failed = AsyncMock(side_effect=TimeoutError(PRIVATE)), AsyncMock()
        await notice.settle_once(job, "worker", worker._handle_send_fcm_push_v1, done, failed)
        if mode in ("mute", "revoke", "emotion_notification_settings", "removed"):
            worker._send_fcm_push.assert_not_called()
        else:
            assert worker._send_fcm_push.await_count == len(outcomes)
        if mode in ("partial", "lost", "emotion_notification_settings", "removed"):
            expected = "emotion_delivery_partial" if mode == "partial" else "emotion_delivery_unconfirmed"
            assert failed.await_args.kwargs["error"] == expected
            done.assert_not_called()
        else:
            done.assert_awaited_once()
            failed.assert_not_called()

    # A stale scan cannot reset the budget, even if another worker kept an
    # old, attempts=0 snapshot. Unrelated FCM jobs retain normal retries.
    queue.sb_patch = AsyncMock(return_value=httpx.Response(200, json=[]))
    for attempts, job_key in ((0, job.job_key), (1, job.job_key), (2, "fcm_push:other:example")):
        candidate = SimpleNamespace(**{**row, "attempts": attempts, "job_key": job_key})
        await queue.claim_job(job_key=job_key, worker_id="worker", attempts=attempts, candidate=candidate)
        kw = queue.sb_patch.await_args.kwargs
        if attempts == 2:
            assert kw["json"]["status"] == "running" and kw["json"]["attempts"] == 3
        else:
            assert kw["params"]["attempts"] == f"eq.{attempts}"
            assert kw["params"]["updated_at"] == "eq." + row["updated_at"]
            assert kw["json"]["status"] == ("running" if attempts == 0 else "failed")
    print("offline checks complete")


if __name__ == "__main__":
    def blocked(*args, **kwargs):
        raise AssertionError("No network permitted")

    socket.socket.connect = socket.socket.connect_ex = socket.getaddrinfo = blocked
    sys.path[:0] = [str(Path.cwd() / "ai/services/ai_inference"), str(Path.cwd())]
    asyncio.run(exercise())
