"""One disposable DB per module. Real staged API/worker, synthetic identities and provider.

A killed process cannot reach the database except through the parent's Q3 bridge.
The network guard is also applied inside every spawned process. No delivery runs.
"""
import asyncio
import os
from pathlib import Path
import runpy
import sys
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import FastAPI

import test_initial_reply_stop as bridge
from test_atomic_save import SUBMIT, atomic, execute
from test_dispatch import install, seed, take
from test_initial_job_runtime import candidate
from test_notification_jobs import follow, with_feed
from test_post_save import OPS, POST_RPC, TAKE, combined, sql, statuses, worker
from test_recovery_model import model, rows, state

THOUGHT = "会議で自分の担当が決まって、ほっとした。"
ACTION = "分担表に自分の名前を書き込んだ。"
REPLY = "担当が決まって、ほっとしたのですね。\n\n分担表にはご自分で名前を書き込んだのですね。"
FEELING = [{"type": "平穏", "strength": "medium"}]


@pytest.fixture(scope="module")
def queue(combined):
    # Feed fixture uses the same queue as the API and post-save dispatcher.
    return combined[0]


@pytest.fixture(scope="module")
def runtime(with_feed, combined, tmp_path_factory):
    stage = runpy.run_path(str(OPS / "stage.py"))
    target = tmp_path_factory.mktemp("runtime") / "worker"
    stage["stage"](OPS.parents[1], "worker", target, candidate=True)
    return with_feed, combined[1], target / stage["INFERENCE"]


def _child(pipe, user, case, stop):
    action = {"submit": _submit, "commit": _commit, "resume": _resume}[case["phase"]]
    bridge._submit = action
    bridge._submit_process(pipe, user, case, stop)


async def _submit(patch, db, user, case, stop):
    import api_emotion_submit as endpoint
    import emlis_thread_factory as factory
    import emotion_submit_service as service
    import initial_submission
    import supabase_client
    from home_gateway import command_gateway
    from test_emlis_natural_reply_application import _active_application_owner

    assert Path(initial_submission.__file__).parent == case["source"]
    async def rpc(name, payload, **kwargs):
        assert name == SUBMIT and payload["p_user_id"] == user
        assert payload["p_submission_id"] == case["receipt"]
        result = execute(db, name, payload)
        assert "code" not in result
        return httpx.Response(200, json=result["rows"][0]["result"])

    provider = AsyncMock(side_effect=AssertionError("provider belongs to the worker"))
    owner = _active_application_owner(patch, provider, "paid")
    patch.setattr(factory, "application_thread_service", lambda: owner)
    patch.setattr(factory, "schedule_initial_reply", Mock())
    patch.setattr(endpoint, "_resolve_user_id_from_token", AsyncMock(return_value=user))
    patch.setattr(endpoint, "_ensure_supabase_config", lambda: None)
    patch.setattr(endpoint, "_sb_post_shared", AsyncMock(side_effect=AssertionError("legacy save")))
    patch.setattr(supabase_client, "sb_post_rpc", rpc)
    patch.setattr(service, "invalidate_prefix", AsyncMock())
    patch.setattr(command_gateway, "execute_cache_invalidation", AsyncMock())
    patch.setattr(service, "_start_post_submit_background_tasks", Mock())
    patch.setattr(service, "get_subscription_tier_for_user",
                  AsyncMock(return_value=service.SubscriptionTier(case["tier"])))
    app = FastAPI()
    endpoint.register_emotion_submit_routes(app)
    body = dict(memo=THOUGHT, memoAction=ACTION, category=["仕事"], emotions=FEELING,
                is_secret=False, send_friend_notification=case["notify"],
                receive_emlis_questions=False)
    headers = {"Authorization": "Bearer synthetic", "Idempotency-Key": case["receipt"]}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/emotion/submit", json=body, headers=headers)
        assert response.status_code == 200
        if "key" in case:
            assert response.json()["id"] == case["key"]
        else:
            assert response.json()["input_feedback"]["emlis_ai"]["rejection_reasons"] == ["thread_reply_pending"]
    provider.assert_not_awaited()
    factory.schedule_initial_reply.assert_not_called()
    service._start_post_submit_background_tasks.assert_not_called()
    os._exit(bridge.STOPPED)


async def _commit(patch, db, user, case, stop):
    import initial_worker
    import emlis_thread_store

    assert Path(initial_worker.__file__).parent == case["source"]
    patch.setattr(bridge, "BODY", REPLY)
    owner, provider, _ = install(db, patch)
    transport = emlis_thread_store.sb_post_rpc

    async def rpc(name, payload, **kwargs):
        response = await transport(name, payload, **kwargs)
        if name == "emlis_initial_job_commit" and any(
                event["kind"] == "OBSERVATION" for event in payload["p_events"]):
            assert payload["p_user_id"] == user and payload["p_input_id"] == case["key"]
            assert response.status_code == 200
            provider.assert_awaited_once()
            os._exit(bridge.STOPPED)  # committed, no acknowledgement reaches the worker
        return response

    patch.setattr(emlis_thread_store, "sb_post_rpc", rpc)
    await initial_worker.process_one(owner)
    pytest.fail("worker missed the observation commit")


async def _resume(patch, db, user, case, stop):
    patch.setenv("ASTOR_WORKER_QUEUE_ENABLED", "true")
    patch.setenv("COCOLON_ANALYSIS_OBSERVED_MODE", "development")
    import analysis_cumulative_service as maps
    import api_emotion_submit as endpoint
    import astor_emotion_log_feed_enqueue as feed
    import emotion_follower_visibility as visibility
    import initial_worker
    import post_save
    import supabase_client

    assert Path(post_save.__file__).parent == case["source"]
    owner, provider, _ = install(db, patch)
    assert await initial_worker.process_one(owner) == "idle"
    provider.assert_not_awaited()
    patch.setattr(maps, "read_maps", AsyncMock(return_value={"subscription_tier": case["tier"], "items": []}))
    patch.setattr(endpoint, "_invalidate_emotion_log_receiver_caches", AsyncMock())
    for switch in ("ASTOR_WORKER_QUEUE_ENABLED", "ASTOR_EMOTION_LOG_FEED_ENQUEUE_ENABLED",
                   "ASTOR_FRIEND_FEED_ENQUEUE_ENABLED"):
        patch.setattr(feed, switch, True)
    patch.setattr(endpoint, "FCM_PUSH_ENABLED", True)
    patch.setattr(endpoint, "FCM_PUSH_QUEUE_ENABLED", True)

    async def get(path, *, params, prefer, **kw):
        assert case["notify"] and prefer == "count=exact"
        if path == "/rest/v1/myprofile_links":
            assert params["owner_user_id"] == "eq." + user
            data = rows(db, "select viewer_user_id from public.myprofile_links where owner_user_id=$1", user)
        else:
            assert path == "/rest/v1/emotion_notification_settings"
            data = rows(db, """select viewer_user_id,owner_user_id,is_enabled
                from public.emotion_notification_settings where owner_user_id=$1 and not is_enabled""", user)
        span = f"0-{len(data)-1}/{len(data)}" if data else "*/0"
        return httpx.Response(200, json=data, headers={"Content-Range": span})

    async def dispatch(name, args):
        assert name in POST_RPC
        if name != TAKE:
            assert args["p_input_id"] == case["key"]
        return sql(db, name, **args)

    async def rpc(name, args, **kwargs):
        if name == "emotion_notification_recipients_allowed":
            assert args["p_owner_user_id"] == user
            allowed = rows(db, "select public.emotion_notification_recipients_allowed($1,$2) as ok",
                           user, args["p_viewer_user_ids"])[0]["ok"]
            return httpx.Response(200, json=allowed)
        return httpx.Response(200, json=await dispatch(name, args))

    patch.setattr(endpoint, "_sb_get_shared", get)
    patch.setattr(visibility, "sb_post_rpc", rpc)
    patch.setattr(supabase_client, "sb_post_rpc", rpc)
    for _ in range(6 + int(case["notify"])):
        assert await post_save.process_effect(dispatch, asyncio.Event()) in ("processed", "skipped", "queued")
    assert await post_save.process_effect(dispatch, asyncio.Event()) == "idle"


async def _read(patch, db, user, key, other):
    import api_emlis_thread as routes
    import emlis_thread_store
    from test_emlis_natural_reply_application import _active_application_owner

    patch.setattr(emlis_thread_store, "sb_post_rpc", db.rpc)
    provider = AsyncMock(side_effect=AssertionError("no generation on GET"))
    owner = _active_application_owner(patch, provider, None)
    app = FastAPI()
    routes.register_emlis_thread_routes(app, service=owner)
    before = await owner.store.read(user, input_id=key)
    assert sum(e["kind"] == "OBSERVATION" for e in before["events"]) == 1
    assert sum(e["payload"].get("stage") == "NATURAL_REPLY_CALL_STARTED" for e in before["events"]) == 1
    observations = []
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for mode in ("active", "read_only"):
            patch.setenv("COCOLON_EMLIS_THREAD_MODE", mode)
            for identity in (user, other):
                patch.setattr(routes, "_require_user_id", AsyncMock(return_value=identity))
                answer = await client.get(f"/emlis/threads/by-input/{key}",
                                          headers={"Authorization": "Bearer synthetic"})
                assert answer.headers["cache-control"] == "private, no-store"
                if identity != user:
                    assert answer.status_code == 404 and all(t not in answer.text for t in (THOUGHT, ACTION, REPLY))
                    continue
                assert answer.status_code == 200
                dto = answer.json()
                assert dto["state"] == "COMPLETED" and dto["issued_count"] == 0
                assert dto["original"]["memo"] == THOUGHT and dto["original"]["memo_action"] == ACTION
                assert dto["current_observation"]["text"] == REPLY
                observations.append((dto["thread_id"], dto["revision"], dto["current_observation"]))
    assert observations[0] == observations[1]
    assert (await owner.store.read(user, input_id=key))["events"] == before["events"]
    provider.assert_not_awaited()


@pytest.fixture(scope="module")
def ordinary_runtime(runtime):
    db, api, background = runtime
    retire = runpy.run_path(str(OPS / "retire_input_secret.py"))["retire"]
    for folder in (api, background):
        retire(folder.parents[2])
    # A prior trial can have loaded the same route against another copy of
    # the store. Keep the real handler and its exception type in one module set.
    previous = sys.modules.pop("api_emlis_thread", None)
    try:
        import api_emlis_thread
        import emlis_thread_store
        assert api_emlis_thread.ThreadStoreError is emlis_thread_store.ThreadStoreError
        yield db, api, background
    finally:
        sys.modules.pop("api_emlis_thread", None)
        if previous is not None:
            sys.modules["api_emlis_thread"] = previous


@pytest.mark.parametrize("notify", [False, True])
@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
def test_diary_survives_restart(ordinary_runtime, monkeypatch, tier, notify):
    db, api, background = ordinary_runtime
    # The global/ranking entries are coalesced across owners. Start each case
    # without existing aggregate jobs to measure exactly which work it creates.
    rows(db, "delete from public.astor_jobs")
    user, receipt = seed(db, tier, only_user=True)
    viewer, muted = (follow(db, user)["viewer_user_id"] for _ in range(2))
    rows(db, """insert into public.friend_notification_settings(viewer_user_id,owner_user_id,is_enabled)
                values ($1,$2,false)""", muted, user)

    def step(phase, source, **extra):
        with monkeypatch.context() as child:
            child.syspath_prepend(str(source))
            child.setattr(bridge, "_submit_process", _child)
            case = dict(phase=phase, tier=tier, source=source, receipt=receipt, notify=notify, **extra)
            bridge._run_api(db, user, case, stop=phase != "resume")

    step("submit", api)
    record, = rows(db, """select id,memo,memo_action,category,emotion_details,is_secret,receive_emlis_questions
        from public.emotions where user_id=$1""", user)
    key = record["id"]
    assert record == dict(id=key, memo=THOUGHT, memo_action=ACTION, category=["仕事"],
                          emotion_details=FEELING, is_secret=False, receive_emlis_questions=False)
    assert state(db, key) == [{"state": "queued"}]
    kinds = worker.AGGREGATES | {"ingest"} | ({"notify"} if notify else set())
    assert statuses(db, key) == dict.fromkeys(kinds, "pending")
    step("commit", background, key=key)
    assert state(db, key) == [{"state": "done"}]
    step("resume", background, key=key)
    expected = {**dict.fromkeys(kinds, "queued"), "ingest": "processed"}
    if tier == "free":
        expected["map"] = "skipped"
    assert statuses(db, key) == expected
    assert rows(db, "select approved_tier from recovery_model.jobs where input_id=$1", key) == [{"approved_tier": tier}]
    feed = rows(db, "select viewer_user_id,items from public.friend_emotion_feed where owner_user_id=$1", user)
    assert feed == ([{"viewer_user_id": viewer, "items": FEELING}] if notify else [])
    events = rows(db, "select owner_id from public.web_push_events where source_id=$1", key)
    assert events == ([{"owner_id": viewer}] if notify else [])
    jobs = rows(db, "select * from public.astor_jobs order by job_key")
    assert len(jobs) == 5 - int(tier == "free") + 3 * int(notify)
    assert all(t not in str(jobs) for t in (THOUGHT, ACTION, REPLY))
    pushes = [j["payload"]["recipient_user_ids"] for j in jobs if j["job_type"] == "send_fcm_push_v1"]
    assert pushes == ([[viewer]] if notify else [])
    step("submit", api, key=key)
    assert rows(db, "select id from public.emotions where user_id=$1", user) == [{"id": key}]
    assert state(db, key) == [{"state": "done"}] and take(db) is None and sql(db, TAKE) is None
    assert rows(db, "select * from public.astor_jobs order by job_key") == jobs
    asyncio.run(_read(monkeypatch, db, user, key, viewer))
