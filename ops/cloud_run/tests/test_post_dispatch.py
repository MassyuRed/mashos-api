"""Worker loss after initial inference, 840c2559 + disposable candidate only.

Q2_PGLITE_MODULE=/absolute/path/to/@electric-sql/pglite \
    python -B -m pytest -p no:cacheprovider -q ops/cloud_run/tests/test_post_dispatch.py

PGlite provides a single session. Use the existing worker, public GET,
synthetic provider and actual SQL. Do not invoke external services.
"""
import asyncio
from copy import deepcopy
import json
import os
import sys
import subprocess
from hashlib import sha1
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

import test_initial_reply_stop as api
from test_dispatch import install, process_one, ready, seed, take
from test_initial_job_runtime import candidate, initial_rpc, RPC
from test_paid_reclaim import LostWorker
from test_recovery_model import expire, model, rows, state, use
from test_tier_dispatch import entitlement


WEB = os.getenv("EMLIS_WEB_CHECKOUT")


@pytest.fixture(scope="module")
def recovery(candidate):
    sql = Path(__file__).with_name("post_dispatch.sql").read_text(encoding="utf-8")
    candidate.proc.stdin.write(json.dumps({"sql": sql, "script": True}) + "\n")
    candidate.proc.stdin.flush()
    result = json.loads(candidate.proc.stdout.readline())
    assert "code" not in result, result
    # This fixture stages a fresh store. Import the route against that same
    # store so its exception handler catches the staged ThreadStoreError.
    previous = sys.modules.pop("api_emlis_thread", None)
    try:
        import api_emlis_thread
        import emlis_thread_store
        assert api_emlis_thread.ThreadStoreError is emlis_thread_store.ThreadStoreError
        yield candidate
    finally:
        sys.modules.pop("api_emlis_thread", None)
        if previous is not None:
            sys.modules["api_emlis_thread"] = previous


def _age_attempt(db, key):
    # Advance only the fixture's original processing deadline, not its lease.
    token, = rows(db, "select token from recovery_model.jobs where input_id=$1", key)
    use(db, token["token"])
    changed = rows(db, "update public.emlis_input_threads set processing_deadline_at="
                   "clock_timestamp()-interval '1 second' where original_emotion_id=$1 returning id", key)
    assert len(changed) == 1


def _review(db, key):
    job, = rows(db, "select state,review_reason,token is null as fenced "
                "from recovery_model.jobs where input_id=$1", key)
    return job


async def _read(patch, owner, user, key):
    import api_emlis_thread as routes

    patch.setattr(routes, "_require_user_id", AsyncMock(return_value=user))
    app = FastAPI()
    routes.register_emlis_thread_routes(app, service=owner)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(f"/emlis/threads/by-input/{key}", headers={"Authorization": "Bearer synthetic"})


def _interrupt(db, patch, tier, cut):
    """Capture the actual unacknowledged RPC to test late/duplicate delivery."""
    import emlis_thread_store

    user, key = seed(db, tier)
    entitlement(db, user, tier, "active", 1)
    assert ready(db, user, key)
    owner, provider, _ = install(db, patch)
    transport = emlis_thread_store.sb_post_rpc
    pending = []

    async def lose_worker(name, payload, **kwargs):
        stop = name == RPC and any(
            event["payload"].get("stage") == "NATURAL_REPLY_RECEIVED" if cut == "dispatch_unknown"
            else event["kind"] == "OBSERVATION" for event in payload.get("p_events", []))
        if stop:
            pending.append(deepcopy(payload))
            if cut == "committed":
                await transport(name, payload, **kwargs)
            raise LostWorker
        return await transport(name, payload, **kwargs)

    with patch.context() as worker:
        worker.setattr(emlis_thread_store, "sb_post_rpc", lose_worker)
        with pytest.raises(LostWorker):
            asyncio.run(process_one(owner))
    provider.assert_awaited_once()
    payload, = pending
    return user, key, payload


@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
@pytest.mark.parametrize("cut", ["dispatch_unknown", "receipt_only", "committed"])
def test_reconcile_without_reissuing(recovery, monkeypatch, tier, cut):
    from emlis_thread_store import ThreadStoreError

    db = recovery
    user, key, pending = _interrupt(db, monkeypatch, tier, cut)
    owner, provider, _ = install(db, monkeypatch)
    assert asyncio.run(_read(monkeypatch, owner, str(uuid4()), key)).status_code == 404
    expire(db, key)
    assert take(db) is None  # lease alone is insufficient
    pending_read = asyncio.run(_read(monkeypatch, owner, user, key)).json()
    if cut == "committed":
        assert pending_read["state"] == "COMPLETED"
        assert pending_read["current_observation"]["text"] == api.BODY
        assert state(db, key) == [{"state": "done"}]
    else:
        assert pending_read["state"] == "INITIALIZING"
        assert state(db, key) == [{"state": "call_started"}]
        _age_attempt(db, key)
        # Existing GET closes the wait even before a replacement worker polls.
        failed = asyncio.run(_read(monkeypatch, owner, user, key)).json()
        assert failed["state"] == "RESPONSE_FAILED" and failed["failure_code"] == "save_result_unknown"
        assert not failed["can_retry"] and failed.get("current_observation") is None
        assert api.BODY not in json.dumps(failed, ensure_ascii=False)
        with pytest.raises(ThreadStoreError, match="retry_not_available"):
            asyncio.run(owner.action(user, failed["thread_id"], action="retry_response",
                expected_revision=failed["revision"], operation_id=failed["operation_id"],
                idempotency_key="never-resend"))
        assert (asyncio.run(initial_rpc(db, RPC, pending))).status_code == 409  # even before sweep
    before = asyncio.run(owner.store.read(user, input_id=key))
    assert asyncio.run(process_one(owner)) == "idle"
    if cut != "committed":
        assert _review(db, key) == {"state": "quarantined", "review_reason": cut, "fenced": True}
    assert asyncio.run(initial_rpc(db, RPC, pending)).json()["code"] == "P9901"
    assert asyncio.run(process_one(owner)) == "idle"
    after = asyncio.run(owner.store.read(user, input_id=key))
    assert before["thread"] == after["thread"] and before["events"] == after["events"]
    assert sum(e["kind"] == "OBSERVATION" for e in after["events"]) == int(cut == "committed")
    monkeypatch.setenv("COCOLON_EMLIS_THREAD_MODE", "read_only")
    reread = asyncio.run(_read(monkeypatch, owner, user, key)).json()
    assert reread["state"] == ("COMPLETED" if cut == "committed" else "RESPONSE_FAILED")
    assert reread.get("current_observation") == pending_read.get("current_observation")
    assert not reread["can_retry"]
    provider.assert_not_awaited()


def _crash_process(pipe, user, key, stop):
    async def run_worker(patch, db, uid, input_id, _):
        import emlis_thread_store
        owner, provider, _ = install(db, patch)
        transport = emlis_thread_store.sb_post_rpc

        async def stop_before_receipt(name, payload, **kwargs):
            if any(e["payload"].get("stage") == "NATURAL_REPLY_RECEIVED" for e in payload.get("p_events", [])):
                provider.assert_awaited_once()
                os._exit(api.STOPPED)
            return await transport(name, payload, **kwargs)

        patch.setattr(emlis_thread_store, "sb_post_rpc", stop_before_receipt)
        await process_one(owner)

    api._submit = run_worker
    api._submit_process(pipe, user, key, stop)


def test_hard_exit_and_unrelated_work(recovery, monkeypatch):
    db = recovery
    user, key = seed(db, "free")
    assert ready(db, user, key)
    with monkeypatch.context() as child:
        child.setattr(api, "_submit_process", _crash_process)
        api._run_api(db, user, key, stop=True)
    assert state(db, key) == [{"state": "call_started"}]
    _age_attempt(db, key)
    other, fresh = seed(db, "free")
    assert ready(db, other, fresh)
    owner, provider, _ = install(db, monkeypatch)
    assert asyncio.run(process_one(owner)) == "complete"
    assert _review(db, key)["review_reason"] == "dispatch_unknown"
    assert asyncio.run(owner.get(user, key))["state"] == "RESPONSE_FAILED"
    assert asyncio.run(owner.get(other, fresh))["state"] == "COMPLETED"
    provider.assert_awaited_once()  # only the unrelated job


@pytest.mark.parametrize("change", ["expired-entitlement", "edited", "deleted", "account-deleted"])
def test_changed_access_or_source_never_restores_body(recovery, monkeypatch, change):
    db = recovery
    user, key, late = _interrupt(db, monkeypatch, "premium", "receipt_only")
    _age_attempt(db, key)
    if change == "expired-entitlement":
        rows(db, "update public.subscription_entitlements set expires_at=now()-interval '1 day' "
                 "where user_id=$1", user)
        assert rows(db, "select public.subscription_effective_tier($1) as tier", user) == [{"tier": "free"}]
    elif change == "edited":
        rows(db, "update public.emotions set memo='訂正した。' where id=$1", key)
    elif change == "deleted":
        rows(db, "delete from public.emotions where id=$1", key)
    else:
        rows(db, "delete from auth.users where id=$1", user)

    owner, provider, _ = install(db, monkeypatch)
    assert asyncio.run(process_one(owner)) == "idle"
    assert asyncio.run(initial_rpc(db, RPC, late)).json()["code"] == "P9901"
    response = asyncio.run(_read(monkeypatch, owner, user, key))
    if change in {"deleted", "account-deleted"}:
        assert not state(db, key) and response.status_code == 404
    else:
        assert _review(db, key) == {"state": "quarantined", "review_reason": "evidence_changed", "fenced": True}
        if change == "edited":
            assert response.status_code == 409
        else:
            assert response.status_code == 200 and response.json()["state"] == "RESPONSE_FAILED"
    assert api.BODY not in response.text
    assert not rows(db, "select id from public.emlis_thread_events where thread_id=$1 "
                    "and kind='OBSERVATION'", late["p_thread_id"])
    provider.assert_not_awaited()


@pytest.mark.parametrize("role", ["anon", "authenticated"])
def test_no_client_can_claim_or_sweep(recovery, role):
    for schema in ("public", "recovery_model"):
        assert recovery.query(f"select {schema}.emlis_initial_take()", [], role)["code"] == "42501"


def test_web_reader_after_interruption(recovery, monkeypatch, tmp_path):
    if not WEB:
        pytest.skip("Set EMLIS_WEB_CHECKOUT for the pinned Web reader")
    for name, fingerprint in {"records.tsx": "8451161de5e2b8a6fde43bcd627d9a2dd38626b4",
                              "records-api.ts": "9d6f4397285b1792524309c6a143db6585de38c8"}.items():
        raw = (Path(WEB) / "app/app" / name).read_bytes()
        assert sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest() == fingerprint
        (tmp_path / name).write_bytes(raw)
    fixtures = []
    for tier in ("free","plus","premium"):
        for cut in ("dispatch_unknown","receipt_only","committed"):
            user, key, _ = _interrupt(recovery,monkeypatch,tier,cut)
            owner, provider, _ = install(recovery,monkeypatch)
            if cut != "committed":
                waiting = asyncio.run(_read(monkeypatch,owner,user,key)).json()
                fixtures.append(dict(dto=waiting,expected="pending"))
                _age_attempt(recovery,key)
            reply = asyncio.run(_read(monkeypatch,owner,user,key))
            assert reply.status_code == 200
            fixtures.append(dict(dto=reply.json(),expected="saved" if cut=="committed" else "unknown"))
            assert take(recovery) is None
            provider.assert_not_awaited()
    subprocess.run(["node","--disable-warning=ExperimentalWarning",Path(__file__).with_name("web_thread_read.mjs")],
                   cwd=tmp_path, env={"PATH":os.environ["PATH"],"HOME":str(tmp_path)},
                   input=json.dumps(fixtures).encode(),check=True,timeout=15)
