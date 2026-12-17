"""A guarded prior API and a forward API, one synthetic diary and one pending reply.

Only a fixed sequence of actions is exposed. No caller-supplied identities,
records, SQL, keys or destinations. The isolated PG17 fixture survives restarts.
"""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import logging
import os
from pathlib import Path
import re
import sys
import traceback
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
STEPS = {"before": "a", "update": "b", "rollback": "a", "resume": "b"}


def offline(event, args):
    # After the dedicated trial credential exchange, only native libpq connects.
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg", "socket.getaddrinfo"):
        raise PermissionError("external calls disabled")


def records(key):
    from login_store_check import sample
    instant = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=UUID(key).int >> 80)
    current = dict(sample(), created_at=instant.isoformat(timespec="milliseconds").replace("+00:00", "Z"))
    prior = dict(current, memo="机の上を片付ける時間がとれた。", memo_action="ノートを棚に戻した。",
                 category=["生活"], created_at=(instant - timedelta(hours=1)).isoformat(timespec="milliseconds"))
    return prior, current


def prepare(db, stamp):
    import tokyo_login_rest
    from login_store_check import new_key
    from psycopg.types.json import Jsonb

    tokyo_login_rest.prepare(db, stamp)
    owner, other, legacy, key = str(uuid4()), str(uuid4()), str(uuid4()), new_key()
    prior, _ = records(key)
    with db.transaction():
        db.execute("insert into auth.users(id) values (%s),(%s)", (owner, other))
        db.execute("insert into public.profiles(id,subscription_tier) select id,'free' from auth.users")
        # Existing rows predate delivery receipts. They must not acquire work.
        db.execute("""
            insert into public.emotions(id,user_id,created_at,memo,memo_action,category,
                emotions,emotion_details,emotion_strength_avg,is_secret,receive_emlis_questions)
            values (%s,%s,%s,%s,%s,%s,%s,%s,2,false,false)
        """, (legacy, owner, prior["created_at"], prior["memo"], prior["memo_action"],
              prior["category"], ["平穏"], Jsonb(prior["emotions"])))
        db.execute("""
            create table recovery_model.rollback_trial (
                stamp text primary key, position int not null default 0,
                owner_id uuid not null, other_id uuid not null, legacy_id uuid not null,
                receipt uuid not null, saved uuid, digest text);
            revoke all on recovery_model.rollback_trial from public,anon,authenticated;
            grant select,update(position,saved,digest) on recovery_model.rollback_trial to service_role
        """)
        db.execute("""
            insert into recovery_model.rollback_trial(stamp,owner_id,other_id,legacy_id,receipt)
            values (%s,%s,%s,%s,%s)
        """, (stamp, owner, other, legacy, key))


@contextmanager
def routes(source, db, reader, users):
    import pytest
    from login_store import LoginStore
    from home_gateway import command_gateway
    import api_emotion_history_search as history
    import api_emotion_submit as submit
    import emlis_thread_factory as factory
    import emotion_submit_service as service
    import supabase_client
    from test_emlis_natural_reply_application import _active_application_owner

    for module in (submit, history, service, factory, supabase_client):
        assert Path(module.__file__).resolve().parent == source
    assert not (source / "api_emotion_secret.py").exists()

    async def identify(token):
        return {"one": users[0], "two": users[1]}[token]

    with pytest.MonkeyPatch.context() as patch:
        provider = AsyncMock(side_effect=AssertionError("inference disabled"))
        engine = _active_application_owner(patch, provider, "paid")
        patch.setattr(factory, "application_thread_service", lambda: engine)
        patch.setattr(factory, "schedule_initial_reply", Mock())
        patch.setattr(submit, "_sb_post_shared", AsyncMock(side_effect=AssertionError("legacy write")))
        patch.setattr(service, "_start_post_submit_background_tasks", Mock())
        patch.setattr(service, "invalidate_prefix", AsyncMock())
        patch.setattr(command_gateway, "execute_cache_invalidation", AsyncMock())
        store = LoginStore(db, reader, users, None)
        for route in (submit, history):
            patch.setattr(route, "_resolve_user_id_from_token", identify)
        for route in (service, history):
            patch.setattr(route, "get_subscription_tier_for_user", store._tier)
        patch.setattr(supabase_client, "sb_post_rpc", store._rpc)
        patch.setattr(history, "_sb_get_emotions", store._history)
        yield store
        for mock in (provider, factory.schedule_initial_reply, submit._sb_post_shared,
                     service._start_post_submit_background_tasks):
            mock.assert_not_called()


async def history(client, store, expected):
    assert store.counts() == {store.owner_id: len(expected), store.other_id: 0}
    for token, uid, rows in (("one", store.owner_id, expected), ("two", store.other_id, [])):
        r = await client.post("/emotion/history/search",
            headers={"Authorization": "Bearer " + token, "X-Platform": "web"},
            json=dict(user_id=store.owner_id, query=None, order="desc", limit=50, offset=0))
        assert r.status_code == 200
        data = r.json()
        assert data["user_id"] == uid and data["meta"]["next_offset"] is None
        for item, (input_id, body) in zip(data["items"], rows, strict=True):
            assert item["id"] == input_id and item["emotion_details"] == body["emotions"]
            assert item["emotions"] == ["平穏"]
            assert all(item[k] == body[k] for k in ("memo", "memo_action", "category", "is_secret"))
            assert datetime.fromisoformat(item["created_at"]).replace(tzinfo=timezone.utc) == \
                datetime.fromisoformat(body["created_at"])


async def submit(client, key, body, guarded=False):
    r = await client.post("/emotion/submit", json=body,
        headers={"Authorization": "Bearer one", "X-Platform": "web", "Idempotency-Key": key})
    if guarded:
        assert r.status_code == 503 and r.headers["cache-control"] == "no-store"
        assert r.json()["detail"] == "Submission receipt unavailable" and key not in r.text
        return
    assert r.status_code == 200
    return r.json()["id"]


async def exercise(source, db, reader, stamp, step):
    import httpx
    from login_store_check import new_key

    index = tuple(STEPS).index(step)
    # Claim the step before side effects, even across cold starts. Never replay
    # a step after a failed assertion. No long-running open transaction.
    row, = db.execute("""
        update recovery_model.rollback_trial set position=-1 where stamp=%s and position=%s
        returning owner_id::text,other_id::text,legacy_id::text,receipt::text,saved::text,digest
    """, (stamp, index)).fetchall()
    owner, other, legacy, key, saved, digest = row
    prior, body = records(key)
    expected = [(legacy, prior)]
    assert bool(saved) == bool(digest) == (index >= 2)
    if saved:
        expected.insert(0, (saved, body))
    with routes(source, db, reader, [owner, other]) as store:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=store.app),
                                     base_url="http://fixture", trust_env=False) as client:
            await history(client, store, expected)
            if step != "before":
                import rollback_pending as pending
                if step == "update":
                    saved = await submit(client, key, body)
                    assert saved != legacy
                    store.verify_saved(owner, key, body, saved)
                    expected.insert(0, (saved, body))
                    digest = pending.claim(db, owner, saved)
                    assert isinstance(digest, str) and digest
                    db.execute("update recovery_model.rollback_trial set saved=%s,digest=%s where stamp=%s",
                               (saved, digest, stamp))
                assert pending.check(db, owner, saved) == digest
                if step == "rollback":
                    await submit(client, key, body, guarded=True)
                    fresh = new_key()
                    assert fresh != key
                    await submit(client, fresh, records(fresh)[1], guarded=True)
                    assert pending.check(db, owner, saved) == digest
                if step == "resume":
                    assert await submit(client, key, body) == saved
                    assert pending.check(db, owner, saved) == digest
                    await pending.finish(db, owner, saved)
                await history(client, store, expected)
    assert reader.execute("""
        select (select count(*) from recovery_model.receipts),
               (select count(*) from recovery_model.jobs),
               (select count(*) from recovery_model.effects)
    """).fetchone() == ((1, 1, 6) if saved else (0, 0, 0))
    assert db.execute("""
        update recovery_model.rollback_trial set position=%s where stamp=%s and position=-1
    """, (index + 1, stamp)).rowcount == 1


def application(connect, source, stamp, profile, revision):
    from fastapi import FastAPI, Request
    from starlette.responses import JSONResponse, Response
    from rejoin_entry import CONTROL

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    cache = {"Cache-Control": "private, no-store"}

    def result(step):
        return JSONResponse(dict(profile=profile, step=step, revision=revision, ok=True), headers=cache)

    @app.get("/rollback/ready")
    async def ready():
        return result("ready")

    @app.post("/rollback/{step}")
    async def run(step: str, request: Request):
        if STEPS.get(step) != profile or request.url.query:
            return Response(status_code=400, headers=cache)
        raw = b""
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 2:
                return Response(status_code=400, headers=cache)
            raw += chunk
        if raw != b"{}":
            return Response(status_code=400, headers=cache)
        try:
            with connect(CONTROL) as db, connect(CONTROL) as reader:
                for conn in (db, reader):
                    conn.execute("set time zone 'UTC'")
                    conn.execute("set role service_role")
                reader.execute("set default_transaction_read_only=on")
                await exercise(source, db, reader, stamp, step)
            return result(step)
        except Exception as exc:
            trace(exc)
            return Response(status_code=412, headers=cache)

    return app


def main():
    assert __debug__ and os.geteuid() != 0 and len(sys.argv) == 1
    logging.disable(logging.CRITICAL)
    env = dict(os.environ)
    os.environ.clear()
    os.environ.update(PATH="/usr/local/bin:/usr/bin:/bin", HOME="/tmp", TMPDIR="/tmp",
                      PYTHONDONTWRITEBYTECODE="1", PYTHON_DOTENV_DISABLED="1",
                      ACTIVE_USERS_MIDDLEWARE_ENABLED="false", SUPABASE_URL="https://127.0.0.1:3180",
                      SUPABASE_SERVICE_ROLE_KEY="fictional-key", SUPABASE_ANON_KEY="fictional-key")
    phase, stamp = env.get("REC_PHASE", "primary"), env["REC_STAMP"]
    assert phase in ("prepare", "primary") and re.fullmatch("t[1-9][0-9]{3,19}-2", stamp)
    sys.path[:0] = list(map(str, (HERE, HERE / "tests", ROOT / "ai/tests", ROOT)))
    import rejoin_entry as base
    connect = base.factory(env, phase, stamp)
    sys.addaudithook(offline)
    if phase == "prepare":
        with connect("postgres") as admin:
            assert not admin.execute("select 1 from pg_database where datname=%s", (base.CONTROL,)).fetchall()
            admin.execute("create database " + base.CONTROL)
        with connect(base.CONTROL) as db:
            prepare(db, stamp)
        print("ROLLBACK_PREPARED", flush=True)
        return

    import uvicorn
    profile = env["REC_PROFILE"]
    assert env["PORT"] == "8080" and profile in ("a", "b")
    revision = "local-" + profile if env.get("REC_LOCAL") == "yes" else env["K_REVISION"]
    source = ROOT / "stages" / {"a": "rollback", "b": "api"}[profile] / "ai/services/ai_inference"
    assert (source / "initial_submission.py").is_file() == (profile == "b")
    sys.path.insert(0, str(source))
    app = application(connect, source, stamp, profile, revision)
    uvicorn.run(app, host="0.0.0.0", port=8080, log_level="critical", access_log=False,
                proxy_headers=False, ws="none", lifespan="off", timeout_graceful_shutdown=4)


def trace(exc):
    for line in traceback.extract_tb(exc.__traceback__):
        name = Path(line.filename).name
        if re.fullmatch(r"(?:rollback|tokyo_login|login|recover|rejoin|initial)_[a-z_]+[.]py", name):
            print("ROLLBACK_TRACE", name, line.lineno, flush=True)
    print("ROLLBACK_STOP", type(exc).__name__, flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        trace(exc)
        sys.exit(1)
