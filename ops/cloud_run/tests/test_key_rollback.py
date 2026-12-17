"""Old API guard for rollback only. The unguarded control reproduces a duplicate.

Run with Q2_PGLITE_MODULE and EMLIS_WEB_CHECKOUT as for the atomic tests.
The deployment patch is never applied to the forward migration candidate.
"""
import asyncio
from hashlib import sha1
import importlib.util
from json import dumps
import os
import runpy
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from test_aggregate_jobs import queue
from test_atomic_save import data, execute, SUBMIT, WEB_CHECKOUT
from test_recovery_model import model, rows

OPS = Path(__file__).resolve().parents[1]
ROUTE = "ai/services/ai_inference/api_emotion_submit.py"


def stage_file(root, source, name, oid):
    raw = (source / name).read_bytes()
    assert sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest() == oid
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    return target


def apply(root, diff):
    subprocess.run(["patch", "--batch", "--forward", "--fuzz=0", "-p1", "-i", str(OPS / diff)],
                   cwd=root, env={"PATH": os.environ["PATH"]}, check=True, timeout=10)


@pytest.mark.parametrize("guarded", [False, True], ids=["old-duplicates", "fallback-refuses-key"])
def test_old_api_after_keyed_submit(queue, monkeypatch, tmp_path, guarded):
    import emotion_submit_service as submit
    from home_gateway import command_gateway

    # Compare the unmodified deployment with the guarded rollback built
    # from the same pinned Render commit, never with the editing worktree.
    profile = tmp_path / ("rollback-api" if guarded else "deployed-api")
    runpy.run_path(str(OPS / "stage.py"))["stage"](OPS.parents[1], "api", profile, rollback=guarded)
    target = profile / ROUTE
    if not guarded:
        raw = target.read_bytes()
        assert sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest() == "65ac4dde7c085d1ac4c6ee9378d1b6ab24a66e89"
    spec = importlib.util.spec_from_file_location("rollback_submit_route", target)
    route = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, route)
    spec.loader.exec_module(route)
    # The service imports these functions by name from the route at startup.
    monkeypatch.setattr(submit, "_insert_emotion_row", route._insert_emotion_row)
    monkeypatch.setattr(submit, "_normalize_emotions", route._normalize_emotions)
    db = queue
    rows(db, "begin")
    try:
        req = data(db, "plus")
        user, key = req["p_user_id"], str(uuid4())
        stamp = "2026-12-15T15:00:00.123Z"
        req["p_record"].update(created_at=stamp, notify_followers=False, emotion_strength_avg=2.0)
        req.update(p_submission_id=key, p_fingerprint="a" * 64)
        first = execute(db, SUBMIT, req)["rows"][0]["result"]
        repeated = execute(db, SUBMIT, {**req, "p_input_id": str(uuid4())})["rows"][0]["result"]
        assert repeated["inserted"]["id"] == first["inserted"]["id"]
        app = FastAPI()
        route.register_emotion_submit_routes(app)

        async def plain_insert(path, *, json, **kwargs):
            assert path == "/rest/v1/emotions" and json["created_at"] == stamp
            assert json["user_id"] == user and "submission_key" not in json
            body = dumps({**json, "id": str(uuid4())})
            row, = rows(db, """insert into public.emotions as entry
              select * from jsonb_populate_record(null::public.emotions,$1::jsonb)
              returning to_jsonb(entry) as item""", body)
            return httpx.Response(201, json=[row["item"]])

        monkeypatch.setattr(route, "_resolve_user_id_from_token", AsyncMock(return_value=user))
        monkeypatch.setattr(route, "_ensure_supabase_config", lambda: None)
        monkeypatch.setattr(route, "_sb_post_shared", plain_insert)
        monkeypatch.setattr(submit, "invalidate_prefix", AsyncMock())
        monkeypatch.setattr(command_gateway, "execute_cache_invalidation", AsyncMock())
        monkeypatch.setattr(submit, "_start_post_submit_background_tasks", Mock())
        monkeypatch.setattr(submit, "get_subscription_tier_for_user",
                            AsyncMock(return_value=submit.SubscriptionTier.PLUS))
        monkeypatch.setattr(submit, "render_emlis_ai_reply",
                            AsyncMock(return_value=SimpleNamespace(comment_text="", meta={})))

        async def send(extra, auth=True):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                         base_url="http://test", trust_env=False) as client:
                headers = [("X-Platform", "web"), *extra]
                if auth:
                    headers.append(("Authorization", "Bearer synthetic"))
                return await client.post("/emotion/submit", headers=headers,
                    json={"emotions": req["p_record"]["emotion_details"], "memo": req["p_record"]["memo"],
                          "category": ["仕事"], "created_at": stamp, "send_friend_notification": False})

        keyed = [("Idempotency-Key", key)]
        assert asyncio.run(send(keyed, auth=False)).status_code == 401
        response = asyncio.run(send(keyed))
        assert response.status_code == (503 if guarded else 200)
        if guarded:
            assert response.headers["cache-control"] == "no-store" and key not in response.text
            for extra in ([("idempotency-key", "")], keyed * 2, [("IDEMPOTENCY-KEY", "bad")]):
                assert asyncio.run(send(extra)).status_code == 503
        assert submit._start_post_submit_background_tasks.call_count == int(not guarded)
        assert submit.render_emlis_ai_reply.await_count == int(not guarded)
        stored = rows(db, "select id from public.emotions where user_id=$1", user)
        assert len(stored) == (1 if guarded else 2)
        assert rows(db, "select input_id from recovery_model.receipts where owner_id=$1", user) == [
            {"input_id": req["p_input_id"]}]
        if guarded:
            # Independent legacy client, not a fallback from the keyed request.
            assert asyncio.run(send([])).status_code == 200
            assert len(rows(db, "select id from public.emotions where user_id=$1", user)) == 2
            submit._start_post_submit_background_tasks.assert_called_once()
    finally:
        rows(db, "rollback")


def test_web_rollback_503_keeps_key(tmp_path):
    if not WEB_CHECKOUT:
        pytest.skip("Set EMLIS_WEB_CHECKOUT to the pinned Web checkout")
    files = {"client.ts": "da99d66cb3335cba91557bc4431f381275e6eb6c",
             "records-api.ts": "9d6f4397285b1792524309c6a143db6585de38c8",
             "record-session.ts": "f1b1ba2f06671f3e5c8726067f15edcfd5bb2c3e",
             "records.tsx": "8451161de5e2b8a6fde43bcd627d9a2dd38626b4"}
    for name, oid in files.items():
        stage_file(tmp_path, Path(WEB_CHECKOUT), "app/app/" + name, oid)
    apply(tmp_path, "web_submission.patch")
    subprocess.run(["node", "--disable-warning=ExperimentalWarning", OPS / "tests/web_rollback.mjs"],
                   env={"PATH": os.environ["PATH"], "TZ": "Asia/Tokyo"},
                   cwd=tmp_path, check=True, timeout=15)
