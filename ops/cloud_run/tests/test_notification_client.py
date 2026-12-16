"""Staged worker, real sender filter, synthetic paged HTTP reads, no network."""
import asyncio
import importlib
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
from unittest.mock import AsyncMock
from uuid import uuid4

PRIVATE = "synthetic_not_for_notification_4861"


def test_staged_notification_reservation(tmp_path):
    ops = Path(__file__).resolve().parents[1]
    out = tmp_path / "worker"
    runpy.run_path(str(ops / "stage.py"))["stage"](ops.parents[1], "worker", out, candidate=True)
    child = subprocess.run([sys.executable, "-B", "-I", str(Path(__file__).resolve())], cwd=out,
                           env={"PATH": os.environ.get("PATH", os.defpath), "PYTHON_DOTENV_DISABLED": "1",
                                "TMPDIR": str(tmp_path)}, capture_output=True, text=True, timeout=90)
    assert child.returncode == 0, child.stderr
    assert "reservation checks complete" in child.stdout
    assert PRIVATE not in child.stdout + child.stderr


async def exercise():
    os.environ["ASTOR_WORKER_QUEUE_ENABLED"] = "true"
    import api_emotion_submit as api
    import astor_emotion_log_feed_enqueue as feed
    import emotion_follower_visibility as visibility
    import emotion_notification as notice
    import fcm_push_queue as push
    import httpx

    owner, key, token = (str(uuid4()) for _ in range(3))
    task = {"p_input_id": key, "p_token": token, "p_kind": "notify"}
    payload = {"user_id": owner, "created_at": "2026-12-16T00:00:00.123000Z",
               "emotion_details": [{"type": "平穏", "strength": "medium", "memo": PRIVATE}]}
    followers = sorted(str(uuid4()) for _ in range(205))
    denied, blocked, muted, global_mute, allowed = followers[:5]
    expected = followers[4:]
    all_links = sorted([owner, *followers, allowed])
    mode = ""
    pages, grants, settings = [], [], []
    api.FCM_PUSH_ENABLED = api.FCM_PUSH_QUEUE_ENABLED = api.FCM_PUSH_QUEUE_FALLBACK_DIRECT = True
    api._sb_post_shared = api._send_fcm_push = api._insert_emotion_log_feed_rows = forbidden = AsyncMock()
    api._fetch_profile_display_name = api.enqueue_emotion_log_feed_refresh_many = forbidden
    push._insert_push_job_once = forbidden
    api._invalidate_emotion_log_receiver_caches = cache = AsyncMock()

    def page(rows, total, offset=0):
        span = f"{offset}-{offset + len(rows) - 1}/{total}" if rows else "*/0"
        return httpx.Response(206 if total > len(rows) else 200, json=rows, headers={"Content-Range": span})

    async def get(path, *, params, prefer, **kw):
        assert prefer == "count=exact"
        if path == "/rest/v1/myprofile_links":
            assert params["owner_user_id"] == "eq." + owner and params["order"] == "viewer_user_id.asc"
            start, limit = int(params["offset"]), int(params["limit"])
            pages.append(start)
            if mode == "empty":
                return page([], 0)
            if mode == "unknown_count":
                return httpx.Response(200, json=[])
            if mode == "bad_follower":
                return page([{"viewer_user_id": "invalid"}], 1)
            if start and mode == "page_lost":
                raise TimeoutError(PRIVATE)
            links = all_links[:-1] if start and mode == "count_changed" else all_links
            return page([{"viewer_user_id": u} for u in links[start:start + limit]], len(links), start)

        assert path == "/rest/v1/emotion_notification_settings"
        assert params["is_enabled"] == "eq.false"
        group = [u for u in followers if u in params["viewer_user_id"]]
        assert 0 < len(group) <= 32 and not {denied, blocked}.intersection(group)
        pairs = [f"and(viewer_user_id.eq.{u},owner_user_id.eq.{u})" for u in group]
        assert params["or"] == "(" + ",".join(["owner_user_id.eq." + owner, *pairs]) + ")"
        settings.extend(group)
        if group[-1] == followers[-1] and mode == "last_failed":
            return httpx.Response(503, text=PRIVATE)
        pairs = [(muted, owner), (global_mute, global_mute)]
        if mode == "unrelated":
            pairs.append((allowed, muted))
        if mode == "mute_all":
            pairs = [(u, u) for u in group]
        rows = [{"viewer_user_id": u, "owner_user_id": target, "is_enabled": False}
                for u, target in pairs if u in group]
        if mode == "truncated":
            return page(rows[:1], len(rows))
        if mode == "bad_boolean" and rows:
            rows[0]["is_enabled"] = "false"
        return page(rows, len(rows))

    async def read(name, data, **kw):
        assert name == "emotion_notification_recipients_allowed"
        assert data["p_owner_user_id"] == owner
        batch = data["p_viewer_user_ids"]
        assert len(batch) <= 200 and owner not in batch
        grants.extend(batch)
        if mode == "revoked":
            return httpx.Response(200, json=[])
        if mode == "bad_grant":
            return httpx.Response(200, json=[owner])
        if mode == "second_grant" and batch[-1] == followers[-1]:
            raise TimeoutError(PRIVATE)
        return httpx.Response(200, json=[u for u in batch if u not in (blocked, denied)])

    api._sb_get_shared, visibility.sb_post_rpc = get, read

    async def check(outcome, recipients=None, *, result=True, args=task, body=payload, enabled=True):
        pages.clear()
        grants.clear()
        settings.clear()
        cache.reset_mock()
        rpc = AsyncMock(side_effect=result if isinstance(result, Exception) else None, return_value=result)
        assert await notice.queue_notification(rpc, args, body) == outcome, mode
        if recipients is None:
            rpc.assert_not_called()
        else:
            rpc.assert_awaited_once_with("emlis_queue_notification", {
                "p_input_id": key, "p_token": token,
                "p_recipients": [{"viewer_user_id": u, "push_enabled": enabled} for u in recipients],
            })
        if outcome == "queued":
            cache.assert_awaited_once_with(recipients)
        else:
            cache.assert_not_called()
        forbidden.assert_not_called()

    await check("retry", args={**task, "p_kind": "ingest"})
    await check("retry", args={**task, "p_token": "bad"})
    await check("retry", body={**payload, "emotion_details": [{"type": PRIVATE}]})
    await check("skipped", [], body={**payload, "emotion_details": [{"type": "自己理解"}]})
    assert not pages
    for mode in ("bad_follower", "page_lost", "count_changed", "bad_grant", "second_grant",
                 "unrelated", "truncated", "bad_boolean", "unknown_count", "last_failed"):
        await check("retry")
    assert settings == followers[2:]  # failure in final batch: zero writes
    for mode in ("empty", "revoked", "mute_all"):
        await check("skipped", [])
        await check("uncertain", [], result=False)

    mode = "allowed"
    await check("queued", expected)
    assert pages == [0, 200] and grants == followers and settings == followers[2:]
    for result in (False, 1, {}, None, TimeoutError(PRIVATE)):
        await check("uncertain", expected, result=result)
    cache.side_effect = TimeoutError(PRIVATE)
    await check("queued", expected)
    # Reload only in this isolated child to exercise actual environment precedence.
    for switch in ("ASTOR_WORKER_QUEUE_ENABLED", "ASTOR_EMOTION_LOG_FEED_ENQUEUE_ENABLED",
                   "ASTOR_FRIEND_FEED_ENQUEUE_ENABLED"):
        os.environ[switch] = "false"
        importlib.reload(feed)
        await check("retry")
        if switch == "ASTOR_FRIEND_FEED_ENQUEUE_ENABLED":
            os.environ["ASTOR_EMOTION_LOG_FEED_ENQUEUE_ENABLED"] = "true"
            importlib.reload(feed)
            await check("queued", expected)
            del os.environ["ASTOR_EMOTION_LOG_FEED_ENQUEUE_ENABLED"]
        del os.environ[switch]
        os.environ["ASTOR_WORKER_QUEUE_ENABLED"] = "true"
        importlib.reload(feed)
    api.FCM_PUSH_QUEUE_ENABLED = False
    await check("retry")
    mode = "empty"
    feed.ASTOR_WORKER_QUEUE_ENABLED = False
    await check("skipped", [])
    feed.ASTOR_WORKER_QUEUE_ENABLED = True
    mode = "allowed"
    api.FCM_PUSH_ENABLED = False
    for api.FCM_PUSH_QUEUE_ENABLED in (False, True):
        await check("queued", expected, enabled=False)
    print("reservation checks complete")


if __name__ == "__main__":
    def blocked(*args, **kwargs):
        raise AssertionError("No network permitted")

    socket.socket.connect = socket.socket.connect_ex = socket.getaddrinfo = blocked
    sys.path[:0] = [str(Path.cwd() / "ai/services/ai_inference"), str(Path.cwd())]
    asyncio.run(exercise())
