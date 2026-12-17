"""One short-lived login trial. Only deterministic synthetic records are accepted."""
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import sys
from unittest.mock import AsyncMock, Mock
from uuid import UUID

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCE = ROOT / "stages/api/ai/services/ai_inference"
ORIGIN = "https://127.0.0.1:3180"
AUTH = "/auth/v1/token?grant_type=password"
LOGOUT = "/auth/v1/logout?scope=local"
SAVE = "/emotion/submit"
READ = "/emotion/history/search"
CASES = ("normal", "recover", "resend")
WHO = ("owner", "other")
AUTH_DB = "emlis_disposable_loop"
FINAL = {"verified": True, "records": 3, "jobs": 3, "effects": 18}


def loopback(event, args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        target = args[1] if event == "socket.connect" else args[:2]
        if isinstance(target, tuple) and target[0] == "127.0.0.1" and target[1] in (3000, 3001, 3181, 9999):
            return
        raise PermissionError("local test clients only")
    if event in ("socket.sendto", "socket.sendmsg"):
        raise PermissionError("no datagrams")


@contextmanager
def routes(reader, users, key):
    import pytest
    from login_store import LoginStore
    import api_emotion_submit as submit
    import api_emotion_history_search as history
    import emlis_thread_factory as factory
    import emotion_submit_service as service
    import initial_submission
    import supabase_client
    from home_gateway import command_gateway
    from test_emlis_natural_reply_application import _active_application_owner

    assert supabase_client.SUPABASE_URL == "http://127.0.0.1:3181"
    assert supabase_client.SUPABASE_SERVICE_ROLE_KEY == key
    for module in (submit, history, factory, service, initial_submission, supabase_client):
        assert Path(module.__file__).resolve().parent == SOURCE
    assert not (SOURCE / "api_emotion_secret.py").exists()
    with pytest.MonkeyPatch.context() as patch:
        provider = AsyncMock(side_effect=AssertionError("inference disabled"))
        owner = _active_application_owner(patch, provider, "paid")
        patch.setattr(factory, "application_thread_service", lambda: owner)
        patch.setattr(factory, "schedule_initial_reply", Mock())
        patch.setattr(submit, "_sb_post_shared", AsyncMock(side_effect=AssertionError("legacy write")))
        patch.setattr(service, "_start_post_submit_background_tasks", Mock())
        patch.setattr(service, "invalidate_prefix", AsyncMock())
        patch.setattr(command_gateway, "execute_cache_invalidation", AsyncMock())
        store = LoginStore(None, reader, users["normal"], None)
        store.disabled = [provider, factory.schedule_initial_reply, submit._sb_post_shared,
                          service._start_post_submit_background_tasks]
        yield store


def final_counts(store, users, saved, totals, verified, calls):
    assert totals == Counter({AUTH: 11, LOGOUT: 1, SAVE: 4, READ: 10})
    assert set(saved) == set(CASES) == set(users)
    people = [uid for case in CASES for uid in users[case]]
    assert len(set(people)) == 6 and set(people) == verified
    assert store.counts() == {uid: 1 - i % 2 for i, uid in enumerate(people)}
    assert not calls["failed"] and not calls["denied"]
    assert calls["/rpc/emlis_submit_once"] == 4 and calls["/rpc/emlis_read_submission"] == 1
    assert calls["/emotions"] == 10 and calls["/rpc/subscription_effective_tier"] >= 10
    for case in CASES:
        store.verify_saved(users[case][0], *saved[case])
    for mock in store.disabled:
        mock.assert_not_called()
    assert store._reader.execute("""
        select (select count(*) from recovery_model.jobs),
               (select count(*) from recovery_model.receipts),
               (select count(*) from recovery_model.effects)
    """).fetchone() == (3, 3, 18)


def application(auth, store, verified, calls):
    import httpx
    from fastapi import FastAPI, Request
    from starlette.middleware.cors import CORSMiddleware
    from starlette.responses import JSONResponse, Response
    from login_store_check import sample

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(CORSMiddleware, allow_origins=[ORIGIN], allow_methods=["POST", "GET"],
                       allow_credentials=True, allow_headers=[
                           "authorization", "content-type", "x-platform", "idempotency-key", "x-emlis-scenario"])
    sessions, saved, totals = {}, {}, Counter()
    transport = httpx.ASGITransport(app=store.app)
    cache = {"Cache-Control": "private, no-store"}
    invalid = Response(status_code=401, headers=cache)
    denied = Response(status_code=400, headers=cache)

    @app.api_route("/{route:path}", methods=["GET", "POST"])
    async def handle(request: Request, route: str):
        h = request.headers
        if h.get("origin") != ORIGIN or h.get("cookie"):
            return denied
        path = "/" + route + ("?" + request.url.query if request.url.query else "")
        if request.method == "GET":
            if path == "/login/ready":
                return JSONResponse({"ready": True, "users": auth.users}, headers=cache)
            if path == "/login/verify":
                if totals[READ] < 10:
                    return Response(status_code=409, headers=cache)
                try:
                    final_counts(store, auth.users, saved, totals, verified, calls)
                except Exception:
                    return Response(status_code=412, headers=cache)
                return JSONResponse(FINAL, headers=cache)
            return denied
        case = h.get("x-emlis-scenario")
        if case not in CASES or path not in (AUTH, LOGOUT, SAVE, READ):
            return denied
        raw = await request.body()
        if len(raw) > 4096 or len(h.getlist("authorization")) > 1:
            return denied
        header = h.get("authorization", "")
        digest = hashlib.sha256(header.encode()).digest()
        if path == AUTH:
            if h.get("apikey") != "fictional-key" or header != "Bearer fictional-key" or totals[AUTH] >= 11:
                return invalid
            login = json.loads(raw)
            if login.get("password") != "FictionalLogin-42!" or login.get("email") not in (
                    "owner@emlis.invalid", "other@emlis.invalid"):
                return invalid
            who = login["email"].partition("@")[0]
            result = auth.login(case, who)
            assert result.status_code == 200
            data = result.json()
            uid = auth.users[case][WHO.index(who)]
            assert data["user"]["id"] == uid
            identity = hashlib.sha256(("Bearer " + data["access_token"]).encode()).digest()
            assert identity not in sessions
            sessions[identity] = case, uid
            totals[AUTH] += 1
            return JSONResponse(data, headers=cache)
        if digest not in sessions or sessions[digest][0] != case:
            return invalid
        uid = sessions[digest][1]
        if path == LOGOUT:
            if h.get("apikey") != "fictional-key" or case != "normal" or uid != auth.users[case][0]:
                return invalid
            result = auth.client.post("/logout?scope=local", headers={"Authorization": header})
            assert result.status_code in (200, 204)
            sessions.pop(digest)
            totals[LOGOUT] += 1
            return Response(status_code=204, headers=cache)
        if h.get("x-platform") != "web" or h.get("apikey"):
            return denied
        body = json.loads(raw)
        outgoing = {"Authorization": header, "X-Platform": "web", "Origin": ORIGIN}
        if path == SAVE:
            if uid != auth.users[case][0] or totals[SAVE] >= 4:
                return denied
            key = h.get("idempotency-key", "")
            expected = sample()
            expected["created_at"] = body.get("created_at")
            if (body != expected or body.get("is_secret") is not False
                    or body.get("send_friend_notification") is not False):
                return denied
            created = datetime.fromisoformat(body["created_at"])
            if (created.utcoffset() != timedelta(0) or UUID(key).version != 7
                    or round(created.timestamp() * 1000) != UUID(key).int >> 80):
                return denied
            if case in saved and (case != "resend" or saved[case][:2] != (key, body)):
                return denied
            outgoing["Idempotency-Key"] = key
        elif body != dict(query=None, order="desc", limit=50, offset=0) or totals[READ] >= 10:
            return denied
        async with httpx.AsyncClient(transport=transport, trust_env=False,
                                     base_url="http://fixture") as client:
            answer = await client.post(path, headers=outgoing, json=body)
        if answer.status_code != 200:
            return Response(status_code=answer.status_code, headers=cache)
        result = answer.json()
        if path == SAVE:
            prior = saved.setdefault(case, (key, body, result["id"]))
            assert prior == (key, body, result["id"])
            store.verify_saved(uid, *prior)
        else:
            assert result["user_id"] == uid
            wanted = [saved[case][2]] if uid == auth.users[case][0] else []
            assert [item["id"] for item in result["items"]] == wanted
        totals[path] += 1
        return JSONResponse(result, headers=cache)

    return app


def main():
    if not __debug__ or os.geteuid() == 0 or len(sys.argv) != 1:
        raise RuntimeError("isolated unprivileged trial required")
    sys.path[:0] = list(map(str, (SOURCE, HERE, HERE / "tests", ROOT / "ai/tests", ROOT)))
    import rejoin_entry as base
    import tokyo_login_auth as authentication
    import tokyo_login_rest as records

    logging.disable(logging.CRITICAL)
    env = dict(os.environ)
    os.environ.clear()
    os.environ.update(PATH="/usr/local/bin:/usr/bin:/bin", HOME="/tmp", TMPDIR="/tmp",
                      PYTHONDONTWRITEBYTECODE="1", PYTHON_DOTENV_DISABLED="1",
                      ACTIVE_USERS_MIDDLEWARE_ENABLED="false")
    phase, stamp = env["REC_PHASE"], env["REC_STAMP"]
    assert phase in ("prepare", "primary") and re.fullmatch("t[1-9][0-9]{3,19}-2", stamp)
    connect = base.factory(env, phase, stamp)
    sys.addaudithook(loopback)
    if phase == "prepare":
        with connect("postgres") as admin:
            assert not admin.execute("select 1 from pg_database where datname=any(%s)",
                                     ([base.CONTROL, AUTH_DB],)).fetchall()
            admin.execute("create database " + base.CONTROL)
            admin.execute("create database " + AUTH_DB)
        with connect(AUTH_DB) as db:
            authentication.prepare(db, stamp)
        with connect(base.CONTROL) as db:
            records.prepare(db, stamp)
        print("LOGIN_PREPARED", flush=True)
        return

    import uvicorn
    from login_gotrue import local_key, gateway
    secret = secrets.token_hex(32)
    key = local_key(secret)
    os.environ.update(SUPABASE_URL="http://127.0.0.1:3181", SUPABASE_SERVICE_ROLE_KEY=key,
                      SUPABASE_ANON_KEY="fictional-key")
    assert env["PORT"] == "8080"
    with (
        connect(AUTH_DB) as accounts,
        connect(base.CONTROL) as db,
        connect(base.CONTROL) as reader,
        authentication.serve(accounts, stamp) as auth,
        records.serve(db, stamp, secret, auth.users) as rest,
        gateway(auth.client, rest, key) as (verified, calls),
    ):
        reader.execute("set time zone 'UTC'")
        reader.execute("set role service_role")
        reader.execute("set default_transaction_read_only=on")
        with routes(reader, auth.users, key) as store:
            assert store.counts() == {uid: 0 for pair in auth.users.values() for uid in pair}
            app = application(auth, store, verified, calls)
            uvicorn.run(app, host="0.0.0.0", port=8080, log_level="critical", access_log=False,
                        proxy_headers=False, ws="none", lifespan="off", timeout_graceful_shutdown=4)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        for line in traceback.extract_tb(exc.__traceback__):
            name = Path(line.filename).name
            if re.fullmatch(r"(?:tokyo_login|login|recover|rejoin)_[a-z_]+[.]py", name):
                print("LOGIN_TRACE", name, line.lineno, flush=True)
        print("LOGIN_STOP", type(exc).__name__, flush=True)
        sys.exit(1)
