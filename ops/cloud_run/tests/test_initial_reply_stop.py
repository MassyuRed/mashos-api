"""Characterize the *existing loss window* at mashos-api 840c2559.

From the checkout root, with the usual ai test dependencies and Node.js:
Q2_PGLITE_MODULE=/absolute/path/to/@electric-sql/pglite \
    python -B -m pytest -p no:cacheprovider -q ops/cloud_run/tests/test_initial_reply_stop.py

Use PGlite 0.5.8 (the existing Q3 test bridge). No account or network needed.
A passing stop case reproduces a defect. Replace its NOT_CREATED expectation
with a durable recovery assertion once there is a production recovery path.
"""
import asyncio
import json
import multiprocessing
import os
from pathlib import Path
import socket
import sys
import threading
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

STOPPED = 47
MEMO = "会議の資料を読み直した。終わって少し安心した。"
BODY = "会議を終えて、少し安心できたのですね。\n\n資料を読み直したことも、今日の記録に残っています。"


def _offline(patch):
    def denied(*args, **kwargs):
        raise AssertionError("unexpected network connection")

    patch.setattr(socket.socket, "connect", denied)
    patch.setattr(socket.socket, "connect_ex", denied)
    patch.setenv("PYTHON_DOTENV_DISABLED", "1")
    for key in tuple(os.environ):
        if key.startswith(("SUPABASE_", "EMLIS_", "COCOLON_", "RUNPOD_", "STRIPE_")):
            patch.delenv(key)


def _submit_process(pipe, user, input_id, stop):
    # RPCs still use Q3Database's real SQL. The parent owns the disposable
    # database so killing this process cannot roll back an accepted input.
    patch = pytest.MonkeyPatch()
    _offline(patch)
    from test_emlis_q3_application import Q3Database

    class Connection(Q3Database):
        def __init__(self):
            self.lock = threading.Lock()

        def query(self, *args, **kwargs):
            with self.lock:
                pipe.send((args, kwargs))
                return pipe.recv()

    asyncio.run(_submit(patch, Connection(), user, input_id, stop))


async def _submit(patch, db, user, input_id, stop):
    import api_emotion_submit as route
    import emotion_submit_service as submit
    import emlis_thread_factory as factory
    import emlis_thread_store
    from home_gateway import command_gateway
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply
    from test_emlis_natural_reply_application import _active_application_owner

    async def insert(**row):
        assert row["user_id"] == user and row["memo"] == MEMO
        result = db.query(
            "insert into public.emotions (id,user_id,created_at,memo,memo_action,category,"
            "emotions,emotion_details) values ($1,$2,$3::timestamptz at time zone 'UTC',"
            "$4,$5,$6,$7,$8) returning id",
            [input_id, user, row["created_at"], row["memo"], row["memo_action"] or "",
             row["category"], row["emotions"], json.dumps(row["emotion_details"])],
            "service_role" if stop in ("queued", "lost-ack", "reject") else None)
        assert result["rows"] == [{"id": input_id}]
        return {"id": input_id, "created_at": row["created_at"]}

    async def reply(material):
        return NaturalReply(BODY, "synthetic-4b", material.source_prefix_ref)

    patch.setattr(route, "_resolve_user_id_from_token", AsyncMock(return_value=user))
    patch.setattr(submit, "_insert_emotion_row", insert)
    patch.setattr(submit, "invalidate_prefix", AsyncMock())
    patch.setattr(command_gateway, "execute_cache_invalidation", AsyncMock())
    patch.setattr(submit, "_start_post_submit_background_tasks", lambda **kw: None)
    patch.setattr(submit, "get_subscription_tier_for_user", AsyncMock(return_value=submit.SubscriptionTier.FREE))
    patch.setattr(emlis_thread_store, "sb_post_rpc", db.rpc)
    provider = AsyncMock(side_effect=reply)
    owner = _active_application_owner(patch, provider, None)
    patch.setattr(factory, "application_thread_service", lambda: owner)

    # Deterministically hold the first instruction of the genuine start()
    # until the ASGI client has the HTTP response. No sleeps or timing races.
    release = asyncio.Event()
    start = AsyncMock(wraps=owner.start)

    async def gated_start(*args):
        await release.wait()
        return await start(*args)

    patch.setattr(owner, "start", gated_start)
    app = FastAPI()
    route.register_emotion_submit_routes(app)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/emotion/submit", headers={"Authorization": "Bearer synthetic"},
            json={"memo": MEMO, "category": ["仕事"], "notify_friends": False,
                  "emotions": [{"type": "平穏", "strength": "medium"}]})
    assert response.status_code == 200 and response.json()["id"] == input_id
    if stop in ("reject", "lost-ack"):
        assert not response.json().get("input_feedback")
        assert (user, input_id) not in factory._initial_tasks
        start.assert_not_awaited()
        provider.assert_not_awaited()
        os._exit(STOPPED)
    assert response.json()["input_feedback"]["emlis_ai"]["rejection_reasons"] == ["thread_reply_pending"]
    if stop == "queued":
        assert (user, input_id) not in factory._initial_tasks
        start.assert_not_awaited()
        provider.assert_not_awaited()
        os._exit(STOPPED)
    task = factory._initial_tasks[(user, input_id)]
    assert not task.done()
    start.assert_not_awaited()
    provider.assert_not_awaited()
    if stop:
        os._exit(STOPPED)  # child only; no finally, cancellation or task drain

    factory.schedule_initial_reply(owner, user, input_id)
    assert factory._initial_tasks[(user, input_id)] is task
    release.set()
    await task
    start.assert_awaited_once_with(user, input_id)
    provider.assert_awaited_once()


def _run_api(db, user, input_id, stop):
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    api = ctx.Process(target=_submit_process, args=(child, user, input_id, stop))
    api.start()
    child.close()
    try:
        with parent:
            while parent.poll(45):
                try:
                    args, kwargs = parent.recv()
                except EOFError:
                    break
                parent.send(db.query(*args, **kwargs))
            else:
                pytest.fail("API child stalled")
        api.join(10)
        assert api.exitcode == (STOPPED if stop else 0)
    finally:
        if api.is_alive():
            api.kill()
            api.join()


async def _reopen(patch, db, user, input_id, stop):
    import api_emlis_thread as routes
    import emlis_thread_factory as factory
    import emlis_thread_store
    from test_emlis_natural_reply_application import _active_application_owner

    patch.setattr(emlis_thread_store, "sb_post_rpc", db.rpc)
    patch.setattr(routes, "_require_user_id", AsyncMock(return_value=user))
    provider = AsyncMock(side_effect=AssertionError("GET must never generate"))
    owner = _active_application_owner(patch, provider, None)
    app = FastAPI()
    routes.register_emlis_thread_routes(app, service=owner)
    before = await owner.store.read(user, input_id=input_id)
    assert before["original"]["memo"] == MEMO
    events = before["events"]
    assert sum(e["kind"] == "OBSERVATION" for e in events) == (0 if stop else 1)
    assert sum(e["payload"].get("stage") == "NATURAL_REPLY_CALL_STARTED" for e in events) == (0 if stop else 1)
    if stop:
        assert before["thread"] is None and not events
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for mode in ("active", "read_only"):
            patch.setenv("COCOLON_EMLIS_THREAD_MODE", mode)
            response = await client.get(f"/emlis/threads/by-input/{input_id}",
                                        headers={"Authorization": "Bearer synthetic"})
            assert response.status_code == 200
            dto = response.json()
            assert dto["state"] == ("NOT_CREATED" if stop else "COMPLETED")
            if stop:
                assert dto.get("current_observation") is None and not dto["can_retry"]
            else:
                assert dto["current_observation"]["text"] == BODY
            assert (user, input_id) not in factory._initial_tasks
    after = await owner.store.read(user, input_id=input_id)
    assert after["events"] == events and after["thread"] == before["thread"]
    provider.assert_not_awaited()


@pytest.mark.parametrize("stop", [True, False], ids=["lost-before-start", "completed-once"])
def test_pending_after_restart(monkeypatch, stop):
    if not os.environ.get("Q2_PGLITE_MODULE"):
        pytest.skip("Set Q2_PGLITE_MODULE to the absolute PGlite 0.5.8 package directory")
    _offline(monkeypatch)
    root = Path(__file__).resolve().parents[3]
    if not (root / "ai/tests").is_dir():
        root = Path.cwd()  # allow a separate test file against a clean checkout
    for directory in ("ai/tests", "ai/services/ai_inference"):
        monkeypatch.syspath_prepend(str(root / directory))
    from test_emlis_q3_application import Q3Database

    db = Q3Database()
    try:
        db.migrate()
        user, input_id = str(uuid4()), str(uuid4())
        assert "code" not in db.query("insert into auth.users values ($1)", [user])
        assert "code" not in db.query("insert into public.profiles values ($1,'free')", [user])
        _run_api(db, user, input_id, stop)
        asyncio.run(_reopen(monkeypatch, db, user, input_id, stop))
    finally:
        db.proc.stdin.close()
        db.proc.wait(timeout=10)
