"""Reservation through final native eligibility, with synthetic providers only."""
import asyncio
from pathlib import Path
import runpy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from test_aggregate_jobs import queue
from test_notification_jobs import claim, db, follow, reserve, with_feed
from test_recovery_model import model, rows

settle_once = runpy.run_path(str(Path(__file__).resolve().parents[1] / "emotion_notification.py"))["settle_once"]


@pytest.mark.parametrize("change", [
    "unchanged", "removed", "memo", "privacy", "unfollow", "mute", "blocked", "disabled",
    "too_old", "wrong_worker", "new_revision", "retry", "payload", "error", "timeout", "not_boolean",
])
def test_native_notification_rechecked_before_handler(db, monkeypatch, change):
    import supabase_client

    owner, key, token = claim(db)
    recipient = follow(db, owner)
    viewer = recipient["viewer_user_id"]
    assert reserve(db, key, token, [recipient])
    row, = rows(db, """update public.astor_jobs set status='running', worker_id='fixture',
        attempts=1,updated_at=clock_timestamp() where job_type='send_fcm_push_v1' returning *""")
    job = SimpleNamespace(**row)
    assert rows(db, "select input_id from recovery_model.notification_links") == [{"input_id":key}]
    if change == "removed":
        rows(db, "delete from public.emotions where id=$1", key)
        assert not rows(db, "select from recovery_model.notification_links")
    elif change == "memo":
        rows(db, "update public.emotions set memo='changed' where id=$1", key)
    elif change == "privacy":
        rows(db, "update public.emotions set is_secret=true where id=$1", key)
    elif change == "unfollow":
        rows(db, "delete from public.myprofile_links where viewer_user_id=$1", viewer)
    elif change == "mute":
        rows(db, """insert into public.friend_notification_settings(viewer_user_id,owner_user_id,is_enabled)
            values($1,$1,false)""", viewer)
    elif change == "blocked":
        rows(db, "insert into public.user_blocks(blocker_user_id,blocked_user_id) values($1,$2)", owner, viewer)
    elif change == "disabled":
        rows(db, "update public.profiles set push_enabled=false where id=$1", viewer)
    elif change == "too_old":
        rows(db, "update recovery_model.effects set enqueue_time=now()-interval '6 minutes' where kind='notify'")
    elif change == "wrong_worker":
        rows(db, "update public.astor_jobs set worker_id='other' where job_key=$1", job.job_key)
    elif change == "new_revision":
        rows(db, "update public.astor_jobs set updated_at=updated_at+interval '1 second' where job_key=$1", job.job_key)
    elif change == "retry":
        rows(db, "update public.astor_jobs set attempts=2 where job_key=$1", job.job_key)
    elif change == "payload":
        rows(db, "update public.astor_jobs set payload=payload-'body' where job_key=$1", job.job_key)

    results = []

    async def rpc(name, body, **options):
        assert name == "emlis_notification_current"
        assert set(body) == {"p_job_key", "p_worker_id", "p_updated_at", "p_owner", "p_viewer"}
        if change == "timeout":
            raise TimeoutError
        if change == "error":
            return httpx.Response(503, json=True)
        if change == "not_boolean":
            return httpx.Response(200, json="true")
        result = db.query("""select public.emlis_notification_current($1,$2,$3,$4,$5) as ok""",
                          [body[k] for k in ("p_job_key","p_worker_id","p_updated_at","p_owner","p_viewer")],
                          "service_role", error_message=True)
        results.append(result)
        return httpx.Response(200, json=result["rows"][0]["ok"])

    monkeypatch.setattr(supabase_client, "sb_post_rpc", AsyncMock(side_effect=rpc))
    deliver = AsyncMock(return_value={"status":"sent","token_count":1,"fcm_result":{"success":1,"failure":0}})
    done, failed = AsyncMock(), AsyncMock()
    asyncio.run(settle_once(job, "fixture", deliver, done, failed))
    supabase_client.sb_post_rpc.assert_awaited_once()
    if change not in {"timeout", "error", "not_boolean"}:
        assert results == [{"rows":[{"ok":change == "unchanged"}]}], results
    if change == "unchanged":
        deliver.assert_awaited_once()
        done.assert_awaited_once()
        failed.assert_not_called()
    else:
        deliver.assert_not_called()
        done.assert_not_called()
        failed.assert_awaited_once()
        assert failed.await_args.kwargs["error"] == "emotion_delivery_unconfirmed"
