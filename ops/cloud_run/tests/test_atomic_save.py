"""Single-transaction registration, real staged ASGI submit, offline SQL and mock inference."""
import asyncio
import json
import os
from pathlib import Path
import runpy
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

import test_initial_reply_stop as api
from test_dispatch import install, process_one, seed, take
from test_initial_job_runtime import candidate
from test_recovery_model import model, rows, state

OPS = Path(__file__).resolve().parents[1]
WEB_CHECKOUT = os.getenv("EMLIS_WEB_CHECKOUT")  # Capture before the DB fixture clears the environment.
SAVE = "emlis_save_with_initial"
READ = "emlis_saved_initial"
SUBMIT = "emlis_submit_once"
LOOKUP = "emlis_read_submission"


@pytest.fixture(scope="module")
def atomic(candidate, tmp_path_factory):
    db = candidate
    sql = "\n".join(Path(__file__).with_name(f).read_text()
                    for f in ("atomic_save.sql", "submission_key.sql", "effects.sql"))
    db.proc.stdin.write(json.dumps({"sql": sql, "script": True}) + "\n")
    db.proc.stdin.flush()
    result = json.loads(db.proc.stdout.readline())
    assert "code" not in result, result
    stage = runpy.run_path(str(OPS / "stage.py"))
    folder = tmp_path_factory.mktemp("pinned") / "api"
    stage["stage"](OPS.parents[1], "api", folder, candidate=True)
    return db, folder / stage["INFERENCE"]


def execute(db, name, payload, role="service_role"):
    if name in (SUBMIT, LOOKUP):
        args = [payload["p_user_id"], payload["p_submission_id"], payload["p_fingerprint"]]
        if name == SUBMIT:
            args[1:1] = [payload["p_input_id"], json.dumps(payload["p_record"])]
        placeholders = ",".join(f"${idx+1}" for idx in range(len(args)))
        return db.query(f"select public.{name}({placeholders}) as result", args, role, error_message=True)
    identity = [payload["p_user_id"], payload["p_input_id"]]
    if name == SAVE:
        return db.query("select public.emlis_save_with_initial($1,$2,$3) as result",
                        [*identity, json.dumps(payload["p_record"])], role, error_message=True)
    assert name == READ and "p_record" not in payload
    return db.query("select public.emlis_saved_initial($1,$2) as result", identity,
                    role, error_message=True)


def _atomic_child(pipe, user, key, mode):
    api._submit = _send
    api._submit_process(pipe, user, key, mode)


async def _send(patch, db, user, key, mode):
    import api_emotion_submit as route
    import emlis_thread_factory as factory
    import emotion_submit_service as service
    import initial_submission
    import supabase_client
    from home_gateway import command_gateway
    from test_emlis_natural_reply_application import _active_application_owner

    web = mode if type(mode) is list else None
    if web:
        mode = "key-replay"
    keyed = mode.startswith("key-")
    calls = []
    async def rpc(name, payload, **kwargs):
        calls.append(name)
        assert payload["p_user_id"] == user
        if name in {SUBMIT, SAVE}:
            assert payload["p_record"]["notify_followers"] is (mode == "notify" or
                (mode == "key-notify" and len(calls)>1))
        if not keyed:
            assert payload["p_input_id"] == key
        else:
            assert payload["p_submission_id"] == key
        result = execute(db, name, payload)
        assert "code" not in result, result
        if name == SUBMIT and mode in {"key-lost", "key-both"} and len(calls) == 1:
            raise httpx.ReadTimeout("synthetic")
        if name == LOOKUP and mode == "key-both":
            raise httpx.ReadTimeout("synthetic")
        if name == SAVE:
            if mode == "before-ack":
                os._exit(api.STOPPED)
            if mode in {"lost-ack", "lost-both"}:
                raise httpx.ReadTimeout("synthetic")
        if mode == "lost-both":
            raise httpx.ReadTimeout("synthetic")
        return httpx.Response(200, json=result["rows"][0]["result"])

    provider = AsyncMock(side_effect=AssertionError("no local inference"))
    owner = _active_application_owner(patch, provider, "paid")
    patch.setattr(factory, "application_thread_service", lambda: owner)
    patch.setattr(factory, "schedule_initial_reply", Mock(side_effect=AssertionError("duplicate owner")))
    patch.setattr(route, "_resolve_user_id_from_token", AsyncMock(return_value=user))
    patch.setattr(route, "_ensure_supabase_config", lambda: None)
    patch.setattr(route, "_sb_post_shared", AsyncMock(side_effect=AssertionError("unexpected legacy POST")))
    patch.setattr(supabase_client, "sb_post_rpc", rpc)
    if not keyed:
        patch.setattr(initial_submission, "uuid4", lambda: key)
    patch.setattr(service, "invalidate_prefix", AsyncMock())
    patch.setattr(command_gateway, "execute_cache_invalidation", AsyncMock())
    patch.setattr(service, "_start_post_submit_background_tasks", Mock())
    tier = mode if mode in {"plus", "premium"} else "free"
    patch.setattr(service, "get_subscription_tier_for_user",
                  AsyncMock(return_value=service.SubscriptionTier(tier)))
    app = FastAPI()
    route.register_emotion_submit_routes(app)
    data = dict(memo=api.MEMO, memoAction="資料を読み返した。", is_secret=True,
                category=["仕事"], receive_emlis_questions=False, send_friend_notification=False,
                emotions=[{"type": "平穏", "strength": "medium"}])
    if mode == "notify":
        data.update(is_secret=False, send_friend_notification=True)
    if mode == "insight":
        data["emotions"] = [{"type": "自己理解", "strength": "medium"}]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        if keyed:
            headers = {"Authorization": "Bearer synthetic", "Idempotency-Key": key}
            if web:
                assert web[0] == web[1] and web[0]["key"] == key
                data = web[0]["body"]
            if mode == "key-invalid":
                headers["Idempotency-Key"] = "bad-key"
            first = await client.post("/emotion/submit", headers=headers, json=data)
            if mode == "key-invalid":
                assert first.status_code == 400 and not calls
                os._exit(api.STOPPED)
            assert first.status_code == (502 if mode == "key-both" else 200), first.text
            changed = web[1]["body"] if web else dict(data)
            if mode == "key-modified":
                changed["memo"] = "別の内容"
            elif mode == "key-notify":
                changed["send_friend_notification"] = True
            elif mode == "key-private":
                changed["is_secret"] = False
            second = await client.post("/emotion/submit", headers=headers, json=changed)
            if mode in {"key-modified", "key-notify", "key-private"}:
                assert second.status_code == 409 and api.MEMO not in second.text
            else:
                assert second.status_code == 200 and api.MEMO not in second.text
                if first.status_code == 200:
                    assert first.json() == second.json()
                assert second.json()["input_feedback"]["emlis_ai"]["rejection_reasons"] == ["thread_reply_pending"]
            assert calls == ([SUBMIT, LOOKUP, SUBMIT] if mode in {"key-lost", "key-both"}
                             else [SUBMIT, SUBMIT])
            service._start_post_submit_background_tasks.assert_not_called()
            route._sb_post_shared.assert_not_awaited()
            factory.schedule_initial_reply.assert_not_called()
            provider.assert_not_awaited()
            os._exit(api.STOPPED)
        response = await client.post("/emotion/submit", headers={"Authorization": "Bearer synthetic"}, json=data)
    assert calls == ([SAVE, READ] if mode in {"lost-ack", "lost-both"} else [SAVE]), (calls, response.status_code)
    route._sb_post_shared.assert_not_awaited()
    factory.schedule_initial_reply.assert_not_called()
    provider.assert_not_awaited()
    if mode == "lost-both":
        assert response.status_code == 502 and api.MEMO not in response.text
    else:
        assert response.status_code == 200, response.text
        assert response.json()["id"] == key
        assert response.json()["input_feedback"]["emlis_ai"]["rejection_reasons"] == ["thread_reply_pending"]
        assert "initial_queued" not in response.text and api.MEMO not in response.text
        service._start_post_submit_background_tasks.assert_not_called()
    os._exit(api.STOPPED)


@pytest.mark.parametrize("mode", ["before-ack", "confirmed", "lost-ack", "lost-both", "insight", "plus", "premium"])
def test_save_and_handoff(atomic, monkeypatch, mode):
    db, source = atomic
    tier = mode if mode in {"plus", "premium"} else "free"
    user, key = seed(db, tier, only_user=True)
    with monkeypatch.context() as child:
        child.syspath_prepend(str(source))
        child.setattr(api, "_submit_process", _atomic_child)
        api._run_api(db, user, key, stop=mode)
    record, = rows(db, """select id,memo,memo_action,is_secret,receive_emlis_questions,emotions
        from public.emotions where user_id=$1""", user)
    assert record == dict(id=key, memo=api.MEMO, memo_action="資料を読み返した。", is_secret=True,
                          receive_emlis_questions=False, emotions=["自己理解" if mode=="insight" else "平穏"])
    assert state(db, key) == [{"state": "queued"}]
    assert rows(db, """select count(*)::int as n, count(*) filter (where kind='notify')::int as notices
        from recovery_model.effects where input_id=$1""", key) == [{"n": 6, "notices": 0}]
    owner, provider, checked = install(db, monkeypatch)
    assert asyncio.run(process_one(owner)) == "complete"
    assert asyncio.run(process_one(owner)) == "idle"
    provider.assert_awaited_once()
    assert 0 in checked
    assert rows(db, "select approved_tier from recovery_model.jobs where input_id=$1", key) == [
        {"approved_tier": tier}]
    asyncio.run(api._reopen(monkeypatch, db, user, key, stop=False))


def data(db, tier="free"):
    user, key = seed(db, tier, only_user=True)
    return dict(p_user_id=user, p_input_id=key, p_record={
        "memo": api.MEMO, "category": ["仕事"], "emotions": ["平穏"],
        "emotion_details": [{"type": "平穏", "strength": "medium"}],
        "created_at": rows(db, "select now() at time zone 'UTC' as t")[0]["t"],
        "receive_emlis_questions": True, "is_secret": False})


def test_rollback_and_plain_input(atomic):
    db, _ = atomic
    request = data(db)
    key = request["p_input_id"]
    rows(db, "begin")
    try:
        assert execute(db, SAVE, request)["rows"][0]["result"]["initial_queued"]
        assert take(db)["input_id"] == key
    finally:
        rows(db, "rollback")
    assert not state(db, key) and not rows(db, "select 1 from public.emotions where id=$1", key)
    # Non-enrolled imports do not become jobs, even on a later poll.
    _, other = seed(db, "plus")
    assert not state(db, other) and take(db) is None


def test_service_only_and_no_reenrollment(atomic):
    db, _ = atomic
    request = data(db)
    for role in ("anon", "authenticated"):
        assert execute(db, SAVE, request, role)["code"] == "42501"
    assert execute(db, SAVE, request)["rows"][0]["result"]["initial_queued"]
    identity = {k: v for k, v in request.items() if k != "p_record"}
    assert execute(db, READ, {**identity, "p_user_id": str(uuid4())})["rows"][0]["result"] is None
    for role in ("anon", "authenticated"):
        assert execute(db, READ, identity, role)["code"] == "42501"
    assert execute(db, SAVE, request)["code"] == "23505"
    assert take(db)["input_id"] == identity["p_input_id"] and take(db) is None
    # A later test must not reclaim this deliberately unfinished lease.
    rows(db, "delete from public.emotions where id=$1", identity["p_input_id"])
    assert not state(db, identity["p_input_id"])


def test_delivery_setup_failure_keeps_diary(atomic):
    db, _ = atomic
    request = data(db)
    key = request["p_input_id"]
    rows(db, "revoke insert(input_id) on recovery_model.jobs from service_role")
    try:
        result = execute(db, SAVE, request)
        assert result["rows"][0]["result"]["initial_queued"] is False
    finally:
        rows(db, "grant insert(input_id) on recovery_model.jobs to service_role")
    assert not state(db, key) and take(db) is None
    assert rows(db, "select memo from public.emotions where id=$1", key) == [{"memo": api.MEMO}]


@pytest.mark.parametrize("field", ["user_id", "id", "flower", "initial_queued"])
def test_invalid_or_extra_fields(atomic, field):
    db, _ = atomic
    request = data(db)
    request["p_record"][field] = str(uuid4())
    assert execute(db, SAVE, request)["code"] == "22023"
    assert not rows(db, "select id from public.emotions where id=$1", request["p_input_id"])


async def _serve(patch, db, user, key, mode):
    """Use the complete worker import, without real aggregate or provider I/O."""
    import signal
    import astor_worker as worker
    import initial_worker
    import emlis_thread_store

    assert Path(initial_worker.__file__).parent == Path(worker.__file__).parent
    owner, provider, checked = install(db, patch)
    handlers = {}
    started = asyncio.Event()
    active = asyncio.Event()
    send = emlis_thread_store.sb_post_rpc

    async def monitored(name, payload, **kwargs):
        if name == "emlis_initial_take":
            started.set()
            await active.wait()
        response = await send(name, payload, **kwargs)
        if name == "emlis_initial_job_commit" and any(
                event["kind"] == "OBSERVATION" for event in payload["p_events"]):
            assert response.status_code == 200
            handlers[signal.SIGTERM]()
        return response

    async def aggregate(**kwargs):
        await started.wait()
        active.set()
        return None

    patch.setattr(emlis_thread_store, "sb_post_rpc", monitored)
    patch.setattr(asyncio.get_running_loop(), "add_signal_handler", handlers.__setitem__)
    patch.setattr(worker, "_run_worker_maintenance", AsyncMock())
    patch.setattr(worker, "fetch_next_queued_job", AsyncMock(side_effect=aggregate))
    patch.setattr(worker, "claim_job", AsyncMock(side_effect=AssertionError("no aggregate job")))
    await asyncio.wait_for(worker._worker_loop(initial_owner=owner), timeout=15)
    assert active.is_set() and 0 in checked
    worker.claim_job.assert_not_awaited()
    provider.assert_awaited_once()
    assert state(db, key) == [{"state": "done"}] and take(db) is None


def _worker_child(pipe, user, key, mode):
    api._submit = _serve
    api._submit_process(pipe, user, key, mode)


def test_two_process_handoff_and_shutdown(atomic, monkeypatch, tmp_path):
    db, source = atomic
    user, key = seed(db, "free", only_user=True)
    stage = runpy.run_path(str(OPS / "stage.py"))
    worker = tmp_path / "worker"
    stage["stage"](OPS.parents[1], "worker", worker, candidate=True)
    with monkeypatch.context() as child:
        child.syspath_prepend(str(source))
        child.setattr(api, "_submit_process", _atomic_child)
        api._run_api(db, user, key, stop="before-ack")
    with monkeypatch.context() as child:
        child.syspath_prepend(str(worker / stage["INFERENCE"]))
        child.setattr(api, "_submit_process", _worker_child)
        api._run_api(db, user, key, stop=False)
    assert state(db, key) == [{"state": "done"}] and take(db) is None
    asyncio.run(api._reopen(monkeypatch, db, user, key, stop=False))


@pytest.mark.parametrize("mode,approved,active,expected", [
    ("active", "true", True, True),
    ("active", "false", True, False),
    ("read_only", "true", True, False),
    ("legacy", "true", True, False),
    ("active", "true", False, False),
])
def test_admission_needs_active_application_and_provider(atomic, monkeypatch, mode, approved, active, expected):
    import emlis_thread_factory as factory
    from types import SimpleNamespace

    _, source = atomic
    monkeypatch.setenv("COCOLON_EMLIS_THREAD_MODE", mode)
    monkeypatch.setenv("COCOLON_EMLIS_THREAD_RELEASE_APPROVED", approved)
    provider = AsyncMock() if active else None
    monkeypatch.setattr(factory, "application_thread_service", lambda: SimpleNamespace(
        natural_reply_source=provider, response_profile="natural_reply.v1"))
    admission = runpy.run_path(str(source / "initial_submission.py"))["reserve_initial"]
    assert admission() is expected
    if provider is not None:
        provider.assert_not_awaited()


def _repair(db, user, key, role="service_role"):
    return db.query("select recovery_model.repair($1,$2) as ok", [user, key], role, error_message=True)


def missed(db, *, double_fault=False):
    request = data(db, "premium")
    user, key = request["p_user_id"], request["p_input_id"]
    rows(db, "revoke insert(input_id) on recovery_model.jobs from service_role")
    if double_fault:
        rows(db, "revoke insert on recovery_model.missed from service_role")
    try:
        assert execute(db, SAVE, request)["rows"][0]["result"]["initial_queued"] is False
        if not double_fault:
            # If the queue is still down, the repair transaction must preserve its proof.
            assert _repair(db, user, key)["code"] == "42501"
    finally:
        rows(db, "grant insert(input_id) on recovery_model.jobs to service_role")
        rows(db, "grant insert on recovery_model.missed to service_role")
    assert take(db) is None
    return user, key


def test_offline_repair_once(atomic, monkeypatch):
    db, _ = atomic
    user, key = missed(db)
    for role in ("anon", "authenticated"):
        assert _repair(db, user, key, role)["code"] == "42501"
    assert _repair(db, str(uuid4()), key)["rows"] == [{"ok": False}]
    assert _repair(db, user, key)["rows"] == [{"ok": True}]
    assert _repair(db, user, key)["rows"] == [{"ok": False}]
    owner, provider, _ = install(db, monkeypatch)
    assert asyncio.run(process_one(owner)) == "complete"
    assert asyncio.run(process_one(owner)) == "idle"
    provider.assert_awaited_once()
    assert not rows(db, "select 1 from recovery_model.missed where input_id=$1", key)
    asyncio.run(api._reopen(monkeypatch, db, user, key, stop=False))


@pytest.mark.parametrize("change", ["memo", "private", "questions", "age", "deleted",
                                     "tier", "double-fault", "import", "existing-job"])
def test_offline_repair_denied(atomic, change):
    db, _ = atomic
    if change == "import":
        user, key = seed(db,"plus")
    else:
        user, key = missed(db, double_fault=change=="double-fault")
    if change == "tier":
        from test_tier_dispatch import entitlement
        entitlement(db, user, "premium", "active", -1)
    elif change == "double-fault":
        assert rows(db, "select memo from public.emotions where id=$1", key) == [{"memo": api.MEMO}]
    elif change != "import":
        rows(db, {
            "memo": "update public.emotions set memo='訂正' where id=$1",
            "private": "update public.emotions set is_secret=true where id=$1",
            "questions": "update public.emotions set receive_emlis_questions=false where id=$1",
            "age": "update recovery_model.missed set deadline=clock_timestamp() where input_id=$1",
            "deleted": "delete from public.emotions where id=$1",
            "existing-job": "insert into recovery_model.jobs(input_id) values($1)",
        }[change], key)
    assert _repair(db, user, key)["rows"] == [{"ok": False}]
    assert not rows(db, "select 1 from recovery_model.missed where input_id=$1", key)
    assert take(db) is None


@pytest.mark.parametrize("mode", ["key-replay", "key-lost", "key-both", "key-invalid",
                                   "key-modified", "key-notify", "key-private"])
def test_client_retry(atomic, monkeypatch, mode):
    db, source = atomic
    user, request_id = seed(db, "free", only_user=True)
    with monkeypatch.context() as child:
        child.syspath_prepend(str(source))
        child.setattr(api, "_submit_process", _atomic_child)
        api._run_api(db, user, request_id, stop=mode)
    records = rows(db, "select id from public.emotions where user_id=$1", user)
    if mode == "key-invalid":
        assert not records
        return
    record, = records
    key = record["id"]
    assert key != request_id
    assert state(db, key) == [{"state": "queued"}]
    assert rows(db, """select count(*)::int as n, count(*) filter (where kind='notify')::int as notices
        from recovery_model.effects where input_id=$1""", key) == [{"n": 6, "notices": 0}]
    owner, provider, _ = install(db, monkeypatch)
    assert asyncio.run(process_one(owner)) == "complete"
    assert asyncio.run(process_one(owner)) == "idle"
    provider.assert_awaited_once()
    asyncio.run(api._reopen(monkeypatch, db, user, key, stop=False))


def test_scoped_receipts_and_deletion(atomic):
    db, _ = atomic
    request_id = str(uuid4())
    for _ in range(2):
        args = dict(data(db), p_submission_id=request_id, p_fingerprint="a"*64)
        lookup = {k: v for k, v in args.items() if k not in ("p_input_id", "p_record")}
        for role in ("anon", "authenticated"):
            assert execute(db, SUBMIT, args, role)["code"] == "42501"
            assert execute(db, LOOKUP, lookup, role)["code"] == "42501"
        assert execute(db, LOOKUP, lookup)["rows"] == [{"result": None}]
        saved = execute(db, SUBMIT, args)["rows"][0]["result"]
        assert saved["inserted"]["id"] == args["p_input_id"]
        rows(db, "delete from public.emotions where id=$1", args["p_input_id"])
        assert rows(db, """select input_id,fingerprint from recovery_model.receipts
            where owner_id=$1""", args["p_user_id"]) == [{"input_id": None, "fingerprint": None}]
        for name, body in ((SUBMIT, args), (LOOKUP, lookup)):
            assert execute(db, name, body)["rows"] == [{"result": {"conflict": True}}]
        assert not rows(db, "select id from public.emotions where user_id=$1", args["p_user_id"])
        assert take(db) is None


def test_key_rolls_back_with_diary(atomic):
    db, _ = atomic
    args = dict(data(db), p_submission_id=str(uuid4()), p_fingerprint="b"*64)
    bad = {**args, "p_record": {**args["p_record"], "emotions": []}}
    assert execute(db, SUBMIT, bad)["code"] == "22023"
    assert not rows(db, "select 1 from recovery_model.receipts where owner_id=$1", args["p_user_id"])
    assert execute(db, SUBMIT, args)["rows"][0]["result"]["initial_queued"]
    assert take(db)["input_id"] == args["p_input_id"]
    # A later test must not reclaim this deliberately unfinished lease.
    rows(db, "delete from public.emotions where id=$1", args["p_input_id"])
    assert not state(db, args["p_input_id"])


def test_web_resubmission(atomic, monkeypatch, tmp_path):
    """Run pinned Web submit logic, then pass both captured requests into the candidate API."""
    from hashlib import sha1
    import subprocess

    source_dir = WEB_CHECKOUT
    if not source_dir:
        pytest.skip("Set EMLIS_WEB_CHECKOUT to the pinned Web checkout for the client test")
    # Pinned massyured/emlis-web 3a10213d2a7879df3b51b836c687aac8537b7330.
    files = {"client.ts": "da99d66cb3335cba91557bc4431f381275e6eb6c",
             "records-api.ts": "9d6f4397285b1792524309c6a143db6585de38c8",
             "record-session.ts": "f1b1ba2f06671f3e5c8726067f15edcfd5bb2c3e",
             "records.tsx": "8451161de5e2b8a6fde43bcd627d9a2dd38626b4"}
    out = tmp_path / "app/app"
    out.mkdir(parents=True)
    for name, expected in files.items():
        raw = (Path(source_dir) / "app/app" / name).read_bytes()
        assert sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest() == expected
        (out / name).write_bytes(raw)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CEILING_DIRECTORIES": str(tmp_path.parent)}
    subprocess.run(["git", "apply", "--no-index", "--whitespace=error", OPS / "web_submission.patch"],
                   env=env, cwd=tmp_path, check=True, timeout=10)
    output = subprocess.check_output(["node", "--disable-warning=ExperimentalWarning",
                                      OPS / "tests/web_submission.mjs"],
                                     env=env, cwd=tmp_path, timeout=15)
    requests = json.loads(output)
    assert len(requests) == 2 and requests[0] == requests[1]
    db, source = atomic
    user, _ = seed(db, "free", only_user=True)
    with monkeypatch.context() as child:
        child.syspath_prepend(str(source))
        child.setattr(api, "_submit_process", _atomic_child)
        api._run_api(db, user, requests[0]["key"], stop=requests)
    record, = rows(db, "select id,memo from public.emotions where user_id=$1", user)
    assert record["memo"] == requests[0]["body"]["memo"]
    owner, provider, _ = install(db, monkeypatch)
    assert asyncio.run(process_one(owner)) == "complete"
    assert asyncio.run(process_one(owner)) == "idle"
    provider.assert_awaited_once()
    asyncio.run(api._reopen(monkeypatch, db, user, record["id"], stop=False))
