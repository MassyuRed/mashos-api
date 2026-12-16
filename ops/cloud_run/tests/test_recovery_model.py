"""Offline Free-initial-reply experiment only, pinned to mashos-api 840c2559.

Q2_PGLITE_MODULE=/absolute/path/to/@electric-sql/pglite \
    python -B -m pytest -p no:cacheprovider -q ops/cloud_run/tests/test_recovery_model.py

PGlite 0.5.8 is single-session. This tests serialized interleavings, not
production locking or scheduling. No dumps, credentials or network requests.
"""
import asyncio
import json
import os
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from test_initial_reply_stop import BODY, _offline, _reopen, _run_api


def rows(db, sql, *args):
    result = db.query(sql, args)
    assert "code" not in result, result
    return result["rows"]


@pytest.fixture(scope="module")
def model():
    if not os.environ.get("Q2_PGLITE_MODULE"):
        pytest.skip("Set Q2_PGLITE_MODULE to the absolute PGlite 0.5.8 package directory")
    with pytest.MonkeyPatch.context() as patch:
        _offline(patch)
        root = Path(__file__).resolve().parents[3]
        if not (root / "ai/tests").is_dir():
            root = Path.cwd()
        for directory in ("ai/tests", "ai/services/ai_inference"):
            patch.syspath_prepend(str(root / directory))
        from test_emlis_q3_application import Q3Database

        db = Q3Database()
        try:
            db.migrate()
            from tier_fixture import install_tier
            install_tier(db)
            rows(db, "create temp table offline_recovery_fixture (dummy int)")
            # Exercise the same guards for all tiers, including the handoff to the user.
            for filename in ("recovery_model.sql", "paid_model.sql", "admitted_model.sql",
                             "dispatch.sql", "initial_job_rpc.sql", "coexist.sql", "safety_model.sql"):
                sql = Path(__file__).with_name(filename).read_text(encoding="utf-8")
                db.proc.stdin.write(json.dumps({"sql": sql, "script": True}) + "\n")
                db.proc.stdin.flush()
                result = json.loads(db.proc.stdout.readline())
                assert "code" not in result, result
            yield db
        finally:
            db.proc.stdin.close()
            db.proc.wait(timeout=10)


def claim(db, key):
    return rows(db, "select recovery_model.claim($1) as token", key)[0]["token"]


def use(db, token):
    rows(db, "select set_config('recovery_model.token',$1,false)", token)


def state(db, key):
    return rows(db, "select state from recovery_model.jobs where input_id=$1", key)


def expire(db, key):
    rows(db, "update recovery_model.jobs set expires_at=now()-interval '1 hour' where input_id=$1", key)


def test_atomic_rollback_unique_and_delete(model):
    db, key = model, str(uuid4())
    insert = "insert into public.emotions(id) values ($1)"
    rows(db, "begin")
    try:
        rows(db, insert, key)
        assert state(db, key) == [{"state": "queued"}]
    finally:
        rows(db, "rollback")
    assert not rows(db, "select id from public.emotions where id=$1", key)
    assert not state(db, key)

    rows(db, insert, key)
    rows(db, insert + " on conflict do nothing", key)
    assert state(db, key) == [{"state": "queued"}]
    assert claim(db, key)
    rows(db, "delete from public.emotions where id=$1", key)
    assert not state(db, key) and claim(db, key) is None


@pytest.mark.parametrize("unknown", [False, True], ids=["recover-once", "unknown-no-resend"])
def test_stopped_api_recovered_by_worker(model, monkeypatch, unknown):
    db, user, key = model, str(uuid4()), str(uuid4())
    rows(db, "insert into auth.users values ($1)", user)
    rows(db, "insert into public.profiles values ($1,'free')", user)
    _run_api(db, user, key, stop=True)
    assert state(db, key) == [{"state": "queued"}]
    old = claim(db, key)
    assert old and claim(db, key) is None
    expire(db, key)  # worker vanished before any thread was admitted
    new = claim(db, key)
    assert new and new != old and claim(db, key) is None
    use(db, old)
    blocked = db.query("insert into public.emlis_input_threads(id,user_id,original_emotion_id,"
                       "revision,state,issued_count,source_snapshot,data) "
                       "values(gen_random_uuid(),$1,$2,1,'COMPLETED',0,'{}','{}')", [user, key])
    assert blocked.get("code") == "P9901"
    use(db, new)
    asyncio.run(_worker(monkeypatch, db, user, key, unknown))
    expire(db, key)
    assert claim(db, key) is None
    assert state(db, key) == [{"state": "call_started" if unknown else "done"}]
    # The former worker cannot finish an ambiguous job. A second result
    # cannot be appended to a completed one, even by the same owner.
    use(db, old if unknown else new)
    duplicate = db.query("insert into public.emlis_thread_events(id,thread_id,seq,kind,round_index,payload) "
                         "select gen_random_uuid(),id,9999,'OBSERVATION',0,'{}' "
                         "from public.emlis_input_threads where original_emotion_id=$1", [key])
    assert duplicate.get("code") == "P9901"
    if not unknown:
        asyncio.run(_reopen(monkeypatch, db, user, key, stop=False))


async def _worker(patch, db, user, key, unknown):
    import emlis_thread_store
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply
    from test_emlis_natural_reply_application import _active_application_owner

    async def reply(material):
        assert state(db, key) == [{"state": "call_started"}]
        if unknown:
            raise asyncio.CancelledError  # no receipt after the durable dispatch marker
        return NaturalReply(BODY, "synthetic-4b", material.source_prefix_ref)

    patch.setattr(emlis_thread_store, "sb_post_rpc", db.rpc)
    provider = AsyncMock(side_effect=reply)
    owner = _active_application_owner(patch, provider, None)
    if unknown:
        with pytest.raises(asyncio.CancelledError):
            await owner.start(user, key)
    else:
        assert (await owner.start(user, key))["state"] == "COMPLETED"
        assert (await owner.start(user, key))["state"] == "COMPLETED"
    provider.assert_awaited_once()
