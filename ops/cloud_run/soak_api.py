"""Private, fixed-input API exercise. Only the ordinal of the next wave is accepted."""
import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import traceback
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
import httpx
from starlette.responses import JSONResponse, Response

from login_store_check import new_key
from rejoin_entry import CONTROL
from rollback_entry import records, routes, submit
import soak_audit


SIZES = (1, 3, 6) * 10 + (1,)
WRITERS = 6


def diagnosis(exc):
    """Expose only a closed set of fault locations to the authenticated driver."""
    if type(exc) is AssertionError and exc.args in (("worker_replaced",), ("worker_gap",)):
        return exc.args[0]
    codes = {"soak_api.py": "api", "soak_audit.py": "audit", "soak_queue.py": "queue", "claim_session.py": "claim",
             "rollback_entry.py": "submit", "login_store.py": "store", "rejoin_entry.py": "connect"}
    label = "other"
    for frame in traceback.extract_tb(exc.__traceback__):
        code = codes.get(Path(frame.filename).name)
        if code and 0 < frame.lineno < 10000:
            label = f"{code}_{frame.lineno}"
    return label


def prepare(db, stamp):
    import tokyo_login_rest
    tokyo_login_rest.prepare(db, stamp)
    users = [str(uuid4()) for _ in range(WRITERS + 1)]
    with db.transaction():
        assert not db.execute("select 1 from auth.users").fetchall()
        db.execute("insert into auth.users(id) select unnest(%s::uuid[])", (users,))
        db.execute("insert into public.profiles(id,subscription_tier) select id,'free' from auth.users")
        db.execute("""
            create table recovery_model.soak_users (
                position int primary key, id uuid not null unique references auth.users(id));
            revoke all on recovery_model.soak_users from public, anon, authenticated, authenticator;
            grant select on recovery_model.soak_users to service_role
        """)
        db.execute("""
            insert into recovery_model.soak_users(position,id)
            select ord - 1, id from unnest(%s::uuid[]) with ordinality as fixture(id,ord)
        """, (users,))
    soak_audit.prepare(db, stamp)


@contextmanager
def connection(connect, *, reader=False):
    with connect(CONTROL) as db:
        assert db.autocommit and db.info.dbname == CONTROL
        db.execute("set time zone 'UTC'")
        db.execute("set role service_role")
        if reader:
            db.execute("set default_transaction_read_only=on")
        yield db


def users(db):
    ids = [uid for uid, in db.execute("select id::text from recovery_model.soak_users order by position")]
    assert len(set(ids)) == len(ids) == WRITERS + 1
    return ids


def sample(key, wave):
    # Reconstruct the original UTC millisecond and body from the independently
    # stored fixture receipt, not from the row returned by the history API.
    current = records(key)[1]
    current["memo"] = f"第{wave + 1}回の" + current["memo"]
    return current


def owners(ids, wave):
    start = sum(SIZES[:wave])
    return [ids[i % WRITERS] for i in range(start, start + SIZES[wave])]


def browser(store):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=store.app), base_url="http://fixture", trust_env=False)


async def send_wave(db, reader, stamp, wave, source):
    ids = users(reader)
    assert reader.execute("select count(*) from public.emotions").fetchone() == (sum(SIZES[:wave]),)
    for pos, uid in enumerate(owners(ids, wave)):
        key = new_key()
        body = sample(key, wave)
        with routes(source, db, reader, [uid, ids[-1]]) as store:
            async with browser(store) as client:
                saved = await submit(client, key, body)
                assert str(UUID(saved)) == saved
                if pos == 0:
                    assert await submit(client, key, body) == saved
        # Work may already be claimed by the other service. Never require a
        # just-written job to still be in the queued state.
        soak_audit.saved(db, stamp, wave, uid, key, saved)
    total = sum(SIZES[:wave + 1])
    assert reader.execute("select count(*) from public.emotions").fetchone() == (total,)
    return dict(wave=wave, total=total)


async def read_back(db, reader, wave, source):
    ids = users(reader)
    expected = {uid: [] for uid in ids}
    manifest = reader.execute("""
        select wave, owner_id::text, submission_id::text, input_id::text
        from recovery_model.soak_records order by wave desc
    """).fetchall()
    assert len(manifest) == sum(SIZES[:wave + 1])
    assert len(set(row[2] for row in manifest)) == len(set(row[3] for row in manifest)) == len(manifest)
    for n in range(wave + 1):
        assert {uid for idx, uid, _, _ in manifest if idx == n} == set(owners(ids, n))
    for idx, uid, key, saved in manifest:
        expected[uid].append((saved, sample(key, idx)))
    assert not expected[ids[-1]]
    for uid in ids[:-1]:
        with routes(source, db, reader, [uid, ids[-1]]) as store:
            async with browser(store) as client:
                assert store.counts() == {owner: len(records) for owner, records in expected.items()}
                for token, actual in (("one", uid), ("two", ids[-1])):
                    # The bystander's request deliberately names a different owner.
                    result = await client.post("/emotion/history/search",
                        headers={"Authorization": "Bearer " + token, "X-Platform": "web"},
                        json=dict(user_id=uid, query=None, order="desc", limit=50, offset=0))
                    assert result.status_code == 200
                    data = result.json()
                    assert data["user_id"] == actual and data["meta"]["next_offset"] is None
                    for item, (record_id, body) in zip(data["items"], expected[actual], strict=True):
                        assert item["id"] == record_id and item["emotion_details"] == body["emotions"]
                        assert item["emotions"] == ["平穏"]
                        assert all(item[k] == body[k] for k in ("memo", "memo_action", "category", "is_secret"))
                        assert datetime.fromisoformat(item["created_at"]).replace(tzinfo=timezone.utc) == \
                            datetime.fromisoformat(body["created_at"])


def application(connect, source, stamp, local, *, claims=False):
    assert __debug__ and (source / "initial_submission.py").is_file()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    cache = {"Cache-Control": "private, no-store"}
    process_id = str(uuid4())
    known = {str(i): i for i in range(4 if local or claims else len(SIZES))}
    lock = asyncio.Lock()

    def stop(exc):
        for line in traceback.extract_tb(exc.__traceback__):
            name = Path(line.filename).name
            if name in ("soak_api.py", "soak_audit.py", "rollback_entry.py", "login_store.py"):
                print("SOAK_TRACE", name, line.lineno, flush=True)
        print("SOAK_STOP", type(exc).__name__, flush=True)
        return Response(diagnosis(exc), status_code=412, headers=cache)

    @app.get("/soak/ready")
    async def ready(request: Request):
        if request.url.query:
            return Response(status_code=400, headers=cache)
        try:
            with connection(connect) as db:
                if not soak_audit.worker_ready(db, stamp):
                    return Response(status_code=409, headers=cache)
            return JSONResponse({"ready": True}, headers=cache)
        except Exception as exc:
            return stop(exc)

    @app.post("/soak/wave/{n}")
    async def wave(n: str, request: Request):
        if n not in known or request.url.query:
            return Response(status_code=400, headers=cache)
        raw = b""
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 2:
                return Response(status_code=400, headers=cache)
            raw += chunk
        if raw != b"{}":
            return Response(status_code=400, headers=cache)
        async with lock:
            try:
                with connection(connect) as db, connection(connect, reader=True) as reader:
                    try:
                        soak_audit.begin(db, stamp, process_id, known[n])
                    except ValueError:
                        return Response(status_code=409, headers=cache)
                    result = await send_wave(db, reader, stamp, known[n], source)
                return JSONResponse(result, headers=cache)
            except Exception as exc:
                return stop(exc)

    @app.get("/soak/check/{n}")
    async def check(n: str, request: Request):
        if n not in known or request.url.query:
            return Response(status_code=400, headers=cache)
        async with lock:
            try:
                with connection(connect) as db:
                    status = soak_audit.status(db, stamp, process_id, known[n], claims=claims)
                    if status["backlog"]:
                        return Response(status_code=409, headers=cache)
                    assert status["wave"] == known[n] and status["total"] == sum(SIZES[:known[n] + 1])
                    with connection(connect, reader=True) as reader:
                        await read_back(db, reader, known[n], source)
                return JSONResponse(status, headers=cache)
            except Exception as exc:
                return stop(exc)

    return app
