"""Pinned jobs in separate processes sharing one disposable PG17 clock and ledger.

No Cloud, provider, user data or database URL. The parent alone holds PG sessions.
The child processes exercise the deployed adapters with synthetic REST responses.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from multiprocessing import get_context
import os
from pathlib import Path
import socket
import sys
from threading import Barrier
from unittest.mock import AsyncMock

import httpx
import pytest
from ops.cloud_run.live.cron.test_schedule import bundle, clock, install, schedule
from ops.cloud_run.release.build import SOURCE, build
from ops.cloud_run.tests.test_claim_race import sessions  # noqa: F401

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
DAILY = "604ab0228891f793b1a1c2559fde7ce90684a000"
PUSH = "eaa940875052f26ed39409ef3c3b23414e7e1c95"
STAMP = "2026-10-31T15:00:01+00:00"
DAY = "2026-11-01"
USERS = [f"00000000-0000-4000-8000-{i:012d}" for i in (1, 2)]
MAP_OWNER = "00000000-0000-4000-8000-000000000003"
SCOPES = ("emotion_daily:2026-10-31", "emotion_weekly:2026-11-01", "emotion_monthly:2026-10")


class Midnight(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.fromisoformat(STAMP).astimezone(tz)


async def daily(app, execute, rpc, incomplete):
    import astor_job_queue as queue
    import analysis_observed_service as maps
    maps.sb_post_rpc = rpc
    app.datetime = queue.datetime = Midnight
    rows = [{"user_id": uid} for uid in USERS]

    def page(data, span, status=200):
        return httpx.Response(status, json=data, headers={"Content-Range": span})

    first = page(rows[:1], "0-0/2", 206)
    # The first page must not cause a partial successful enqueue. Unknown totals,
    # shrinking counts, repeated IDs, wrong offsets and excessive loads stop it.
    for pages in ([page([], "*/0")], [first, page([], "*/0")], [first, page(rows[:1], "0-0/1")],
                  [page(rows, "0-1/*")], [page(rows, "1-2/2")], [page(rows, "0-1/10001", 206)],
                  [page(rows[::-1], "0-1/2")], [page([{}], "0-0/1")]):
        app._shared_sb_get = AsyncMock(side_effect=pages)
        if pages[0].headers["content-range"] == "*/0":
            assert await app._fetch_active_user_ids() == []
        else:
            with pytest.raises(app.HTTPException) as error:
                await app._fetch_active_user_ids()
            assert error.value.status_code == 502

    for total in (1001, 10000):
        ids = [f"00000000-0000-4000-8000-{i:012d}" for i in range(1, total + 1)]
        pages = []
        for start in range(0, total, 1000):
            batch = [{"user_id": uid} for uid in ids[start:start+1000]]
            remaining = total - start
            pages.append(page(batch, f"0-{len(batch)-1}/{remaining}", 206 if remaining > 1000 else 200))
        app._shared_sb_get = AsyncMock(side_effect=pages)
        assert await app._fetch_active_user_ids() == ids
        calls = app._shared_sb_get.await_args_list
        assert len(calls) == len(pages)
        for index, call in enumerate(calls):
            params = call.kwargs["params"]
            assert params["limit"] == "1000" and params["order"] == "user_id.asc"
            assert params.get("user_id") == ("gt." + ids[index * 1000 - 1] if index else None)

    last = page([], "*/0") if incomplete else page(rows[1:], "0-0/1")
    app._shared_sb_get = AsyncMock(side_effect=[first, last])
    queue.sb_patch = AsyncMock(return_value=httpx.Response(200, json=[]))
    queue.sb_post = AsyncMock(return_value=httpx.Response(201))
    if incomplete:
        with pytest.raises(app.HTTPException) as error:
            await execute(app)
        assert error.value.status_code == 502
    else:
        assert await execute(app) == (False, dict(active_users=2, daily=2, weekly=2, monthly=2,
                                                 maps_captured=1, enqueue_errors=0, map_failure=0))
    with pytest.raises(RuntimeError, match="Schedule needs reconciliation"):
        await execute(app)
    reads = app._shared_sb_get.await_args_list
    assert len(reads) == 2
    for index, call in enumerate(reads):
        assert call.kwargs["headers"]["Prefer"] == "count=exact"
        params = call.kwargs["params"]
        assert params["order"] == "user_id.asc"
        assert params.get("user_id") == ("gt." + USERS[0] if index else None)
    if incomplete:
        queue.sb_post.assert_not_awaited()
        queue.sb_patch.assert_not_awaited()
        return
    jobs = [call.kwargs["json"] for call in queue.sb_post.await_args_list]
    assert len(jobs) == 6
    assert {j["job_key"] for j in jobs} == {f"snapshot_generate_v1:{uid}:{scope}"
                                            for uid in USERS for scope in SCOPES}
    for job in jobs:
        payload = job["payload"]
        assert job["job_key"] == f"snapshot_generate_v1:{job['user_id']}:{payload['scope']}"
        assert payload["distribution_key"] == DAY and payload["distribution_origin"] is True


async def push(app, execute):
    import api_cron_distribution as cron
    import report_distribution_settings_store as prefs
    import report_distribution_push_store as store
    cron.datetime = store.datetime = Midnight
    retired = [s.split(":")[0] for s in SCOPES] + ["self_structure_monthly"]
    # A stale group of four retired reports for each owner. Only the first
    # also has a synthetic eligible family. No real notification is generated.
    rows = [dict(user_id=uid, distribution_key=DAY, created_at=STAMP, report_family=family)
            for uid in USERS for family in retired + (["fixture"] if uid == USERS[0] else [])]
    settings = [dict(user_id=uid, notification_enabled=True, delivery_time_local="00:00",
                     timezone_name="Asia/Tokyo") for uid in USERS]
    prefs.sb_get = AsyncMock(return_value=httpx.Response(200, json=settings, headers={"Content-Range": "0-1/2"}))
    store.sb_get = AsyncMock(return_value=httpx.Response(200, json=rows))
    store.sb_patch = AsyncMock(return_value=httpx.Response(204))
    store.sb_post = AsyncMock(return_value=httpx.Response(201, json=[]))
    cron._send_fcm_push = send = AsyncMock(return_value={"status": "sent"})
    assert await execute(app) == (False, dict(processed=2, sent=1, skipped=1, errors=0))
    with pytest.raises(RuntimeError, match="Schedule needs reconciliation"):
        await execute(app)
    assert send.await_count == 1 and store.sb_patch.await_count == 2
    assert send.await_args.kwargs["tokens"] == ["fixture-device"]
    assert send.await_args.kwargs["data"]["bundle_families"] == "fixture"
    assert [c.kwargs["json"]["payload_json"]["send_status"]
            for c in store.sb_post.await_args_list] == ["sent", "suppressed_policy"]


def run(role, root, channel, incomplete):
    def deny(*args, **kwargs):
        raise AssertionError("External access forbidden")
    socket.getaddrinfo = socket.socket.connect = socket.socket.connect_ex = socket.socket.sendto = deny
    os.environ.clear()
    os.environ.update(PYTHON_DOTENV_DISABLED="1", HOME="/nonexistent", CLOUD_RUN_JOB="emlis-" + role,
                      CLOUD_RUN_TASK_COUNT="1", CLOUD_RUN_TASK_INDEX="0", CLOUD_RUN_TASK_ATTEMPT="0",
                      SUPABASE_URL="https://fixture.invalid", SUPABASE_SERVICE_ROLE_KEY="fixture")
    sys.path[:0] = [str(root), str(root / "ai/services/ai_inference")]
    import app
    import schedule as adapter
    import supabase_client
    for module in (app, adapter, supabase_client):
        assert Path(module.__file__).resolve().is_relative_to(root)

    async def rpc(name, data, **kwargs):
        channel.send((name, data))
        return httpx.Response(200, json=channel.recv())
    supabase_client.sb_post_rpc = rpc
    asyncio.run(daily(app, adapter.execute, rpc, incomplete) if role == "daily" else push(app, adapter.execute))
    channel.send(None)


def serve(channel, worker, role, barrier):
    claims = 0
    clock(worker, STAMP)
    while channel.poll(60):
        request = channel.recv()
        if request is None:
            assert claims == 2
            return
        name, data = request
        if name == "emlis_cloud_schedule":
            assert data["p_role"] == role
            if not data["p_finish"]:
                claims += 1
            initial = claims == 1 and not data["p_finish"]
            if initial:
                barrier.wait(35)
            answer = schedule(worker, role, data["p_attempt"], data["p_finish"])
            if initial:
                assert answer
                # Both roles must hold the same instant before either starts work.
                barrier.wait(10)
        elif name == "emlis_cloud_bundle":
            answer = bundle(worker, data["p_attempt"], data["p_user_id"],
                            data["p_distribution_key"], data["p_finish"])
        elif name == "emotion_notification_unique_tokens":
            answer = worker.execute("select public.emotion_notification_unique_tokens(%s::uuid[])",
                                    [data["p_recipient_ids"]]).fetchone()[0]
        else:
            assert name == "analysis_cumulative_capture_saved_month" and not data
            answer = worker.execute("select public.analysis_cumulative_capture_saved_month()").fetchone()[0]
        channel.send(answer)
    raise TimeoutError(role)


@pytest.mark.parametrize("incomplete", [False, True], ids=["complete", "second-page-lost"])
def test_sunday_first_at_midnight(sessions, tmp_path, incomplete):
    admin, one, two = install(sessions)
    for role, source in (("push", PUSH), ("daily", DAILY)):
        build(role, source, tmp_path / role, REPO)
    admin.execute("""
        create table public.profiles(id uuid primary key, subscription_tier text, push_enabled boolean, push_token text);
        grant select on public.profiles to service_role;
        create table public.analysis_cumulative_months(user_id uuid, snapshot_month date, artifact_id int,
                                                       primary key(user_id,snapshot_month));
        create table public.analysis_observed_artifacts(id int primary key,user_id uuid,source_profile text,
            report_type text, generated_at timestamptz, period_end timestamptz, safe_projection jsonb, private_evidence jsonb);
    """)

    def migration(name):
        return SOURCE["git"](REPO, "show", DAILY + ":supabase/migrations/" + name + ".sql").decode()

    admin.execute(migration("20261130190000_emotion_notification_unique_token_owners"))
    admin.execute(migration("20261129123200_analysis_withhold_copied_self_report"))
    capture = migration("20261201060300_analysis_capture_saved_map_month").split("-- Freeze any prior")[0]
    assert "grant execute on function public.analysis_cumulative_capture_saved_month(uuid) to service_role" in capture
    admin.execute(capture.replace("statement_timestamp()", "current_setting('fixture.stamp')::timestamptz") + "commit;")
    for uid, tier in zip([*USERS, MAP_OWNER], ["plus", "free", "premium"]):
        admin.execute("insert into auth.users values (%s)", [uid])
        admin.execute("insert into public.profiles values (%s,%s,true,%s)",
                      [uid, tier, "fixture-device" if tier == "plus" else "unused"])
    # A monthly map owner may be absent from active_users. Midnight itself is too late.
    for ident, owner, instant in [(1, MAP_OWNER, "14:59:59"), (2, USERS[0], "15:00:00"), (3, USERS[1], "14:59:59")]:
        at = "2026-10-31T" + instant + "Z"
        admin.execute("""insert into public.analysis_observed_artifacts values
            (%s,%s,'cumulative.v1','latest',%s,%s,'{}','{}')""", [ident, owner, at, at])
    ctx, barrier = get_context("spawn"), Barrier(2)
    jobs = []
    with ThreadPoolExecutor(2) as pool:
        try:
            for role, worker in (("daily", one), ("push", two)):
                server, child = ctx.Pipe()
                process = ctx.Process(target=run, args=(role, tmp_path / role, child, incomplete))
                process.start()
                child.close()
                jobs.append((process, pool.submit(serve, server, worker, role, barrier)))
            for process, task in jobs:
                task.result(timeout=90)
                process.join(10)
                assert process.exitcode == 0
        finally:
            barrier.abort()
            for process, _ in jobs:
                if process.is_alive():
                    process.kill()
                process.join(10)

    assert admin.execute("""select job,count(*),count(finished_at) from emlis_delivery.schedule
        where slot_at='2026-11-01 00:00:00+09' group by job order by job""").fetchall() == [
        ("daily", 1, int(not incomplete)), ("push", 1, 1)]
    assert admin.execute("""select user_id::text,distribution_key,finished_at is not null
        from emlis_delivery.push_bundle""").fetchall() == [(USERS[0], DAY, True)]
    assert admin.execute("""select user_id::text,snapshot_month::text,artifact_id
        from public.analysis_cumulative_months""").fetchall() == [(MAP_OWNER, DAY, 1)]
    assert one.execute("select public.analysis_cumulative_capture_saved_month()").fetchone() == (0,)
