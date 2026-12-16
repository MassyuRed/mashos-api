"""Guarded rollback and re-entry for the disposable three-diary rehearsal only."""
from hashlib import sha256
from pathlib import Path
import runpy
import tempfile
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from cutover_fixture import READ, TRIGGERS, WRITE, switch_sql
import link_diary as diary
import recover_diary as recovery
from test_recovery_model import rows

# Hash the modules actually imported by the offline ASGI child. The first
# profile is the staged 840c2559 fallback with rollback_key_guard.patch.
_PROFILES = {
    False: (
        "aeb312268d9bc9fc010710c189296f25e6df5a79e3dc1715f17e42c1ab6f2d2c",
        "4f24ca758a03b34a3b1e8855d0905477062d4ac6dac20015ef3c0f1884ac7cd4",
        "02bc7370d100a10ac5b180921c7dbeb77c769314bd3532b42022bc1b8ce03095",
        "893e1562a70d5654340e0112acf7cbcffa323b035926b62e72db592bba31cc1e",
    ),
    True: (
        "c4cbfdd33ad29154ae72f38f16363e70fed4244646b37d10d99ab22b96426ab2",
        "a9b29eecb885edaed93e4b49e266bf55e734ee21e26224fd1b95da1a3b5c9a26",
        "54cb29a0972df7bf59b12c57810d90be212c6d42f06329a1557fb40b0b56f8ca",
        "e7c4b2b4494168b4adbcfb77bacb095ed9203fad8620b4612da69a4959f25539",
    ),
}


def _controls(db, active):
    diary._isolated(db)
    assert rows(db, """select to_regclass('pg_temp.offline_existing_schema') is not null as fixture,
        to_regclass('recovery_model.paused_helpers') is null as active""") == [
            {"fixture": True, "active": active}]
    endpoints = rows(db, """select proname,
        has_function_privilege('service_role',oid,'execute') as enabled,
        has_function_privilege('anon',oid,'execute') or
        has_function_privilege('authenticated',oid,'execute') or prosecdef as unsafe
        from pg_proc where pronamespace='public'::regnamespace and proname=any($1::text[])""",
        list(READ + WRITE))
    assert len(endpoints) == len(READ + WRITE)
    assert {e["proname"] for e in endpoints} == set(READ + WRITE)
    assert all(not e["unsafe"] and e["enabled"] is (active or e["proname"] in READ) for e in endpoints)
    helpers = rows(db, """select has_function_privilege('service_role',oid,'execute') as enabled,
        has_function_privilege('anon',oid,'execute') or
        has_function_privilege('authenticated',oid,'execute') as unsafe
        from pg_proc where pronamespace='recovery_model'::regnamespace""")
    assert helpers and all(not e["unsafe"] and e["enabled"] is active for e in helpers)
    for table, names in TRIGGERS.items():
        triggers = rows(db, """select tgname,tgenabled from pg_trigger
            where tgrelid=$1::regclass and tgname=any($2::text[])""", "public." + table, list(names))
        assert {t["tgname"]: t["tgenabled"] for t in triggers} == dict.fromkeys(names, "O" if active else "D")
    if not active:
        assert db.query("select public.emlis_initial_take()", role="service_role").get("code") == "42501"


def _receipts(db, metas):
    result = db.query("""select owner_id, submission_id,
        public.emlis_read_submission(owner_id,submission_id,fingerprint)#>>'{inserted,id}' as saved
        from recovery_model.receipts""", role="service_role")
    assert len(result["rows"]) == len(metas)
    assert {(r["owner_id"], r["submission_id"], r["saved"]) for r in result["rows"]} == {
        (m["user"], m["receipt"], m["key"]) for m in metas}


async def _guard(patch, route, service, meta):
    app = FastAPI()
    route.register_emotion_submit_routes(app)
    patch.setattr(route, "_resolve_user_id_from_token", AsyncMock(return_value=meta["user"]))
    patch.setattr(route, "_ensure_supabase_config", lambda: None)
    patch.setattr(route, "_sb_post_shared", AsyncMock(side_effect=AssertionError("legacy insert")))
    patch.setattr(service, "_start_post_submit_background_tasks", Mock())
    patch.setattr(service, "render_emlis_ai_reply", AsyncMock(side_effect=AssertionError("generation")))
    body = dict(memo=diary.THOUGHT, memoAction=diary.ACTION, category=["仕事"], emotions=diary.FEELING,
                is_secret=False, send_friend_notification=False, receive_emlis_questions=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test",
                                 trust_env=False) as client:
        for receipt in (meta["receipt"], str(uuid4())):
            response = await client.post("/emotion/submit", json=body,
                headers={"Authorization": "Bearer synthetic", "Idempotency-Key": receipt})
            assert response.status_code == 503 and response.headers["cache-control"] == "no-store"
            assert receipt not in response.text
    route._sb_post_shared.assert_not_awaited()
    service._start_post_submit_background_tasks.assert_not_called()
    service.render_emlis_ai_reply.assert_not_awaited()


def _child(pipe, user, case, stop):
    async def proof(patch, db, uid, spec, unused):
        import api_emlis_thread
        import api_emotion_submit as route
        import emotion_submit_service as service
        import emlis_thread_store as store
        import emlis_thread_service as threads

        active = spec["active"]
        assert Path(api_emlis_thread.__file__).parent == spec["source"]
        for module, digest in zip((route, service, store, threads), _PROFILES[active], strict=True):
            path = Path(module.__file__)
            assert path.parent == spec["source"] and sha256(path.read_bytes()).hexdigest() == digest
        assert hasattr(threads.EmlisThreadService, "run_initial_job") is active
        for meta in spec["metas"]:
            with patch.context() as local:
                if not active:
                    await _guard(local, route, service, meta)
                await diary._read(local, db, meta["user"], meta["key"], meta["viewer"])

    diary.bridge._submit = proof
    diary.bridge._submit_process(pipe, user, case, stop)


def _switch(db, metas, *, active):
    # No child survives each prior phase. Recheck the exact private fixture
    # before the locked switch. Existing aggregate jobs must remain queued.
    _controls(db, not active)
    _receipts(db, metas)
    history = recovery._completed(db, metas)
    snapshot = recovery.checkpoint(db, metas)
    stage = runpy.run_path(str(diary.OPS / "stage.py"))
    with tempfile.TemporaryDirectory() as tmp, pytest.MonkeyPatch.context() as patch:
        dest = Path(tmp) / "api"
        stage["stage"](diary.OPS.parents[1], "api", dest, candidate=active, rollback=not active)
        source = dest / stage["INFERENCE"]
        # The fixture switch rejects pending attempts, effects or deliveries
        # inside its transaction. No job, receipt or delivery is settled here.
        db.script(switch_sql(candidate=active))
        _controls(db, active)
        _receipts(db, metas)
        patch.syspath_prepend(str(source))
        patch.setattr(diary.bridge, "_submit_process", _child)
        case = dict(source=source, active=active, metas=metas)
        diary.bridge._run_api(db, metas[0]["user"], case, stop=False)
    if active:
        recovery.verify(db, metas)
    assert recovery._completed(db, metas) == history
    assert recovery.checkpoint(db, metas) == snapshot


def rollback(db, metas):
    """Switch once to the guarded fallback and reject both old and fresh keys."""
    _switch(db, metas, active=False)


def restore(db, metas):
    """Resume the candidate and replay all three receipts without new inputs."""
    _switch(db, metas, active=True)
