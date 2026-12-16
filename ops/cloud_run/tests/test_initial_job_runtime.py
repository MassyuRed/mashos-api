"""Exercise the pinned 840c2559 worker patch on temporary source copies only.

Q2_PGLITE_MODULE=/absolute/path/to/@electric-sql/pglite \
    python -B -m pytest -p no:cacheprovider -q ops/cloud_run/tests/test_initial_job_runtime.py
"""
import asyncio
from hashlib import sha1
import importlib
import json
from pathlib import Path
import runpy
import sys
from uuid import uuid4

import httpx
import pytest

import test_initial_reply_stop as api
from test_admitted_recovery import _owner, _stopped, take
from test_recovery_model import claim, expire, model, rows, state, use

SOURCES = {"emlis_thread_store.py": "c3e4f900b367e2e6959f4f1344c5680869f5a4e8",
           "emlis_thread_service.py": "663562c202c95a2d342f202600325e628b017ab1"}
RPC = "emlis_initial_job_commit"


@pytest.fixture(scope="module")
def candidate(model, tmp_path_factory):
    """Use patched modules for the worker and the child API. Keep the checkout intact."""
    ops = Path(__file__).resolve().parents[1]
    root = tmp_path_factory.mktemp("initial-worker")
    inference = Path("ai/services/ai_inference")
    target = root / inference
    target.mkdir(parents=True)
    for name, oid in SOURCES.items():
        data = (ops.parents[1] / inference / name).read_bytes()
        assert sha1(f"blob {len(data)}\0".encode() + data).hexdigest() == oid
        (target / name).write_bytes(data)
    stage = runpy.run_path(str(ops / "stage.py"))
    stage["apply_candidate"](root, list(SOURCES), "initial_job_runtime.patch")
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(target))
        for filename in SOURCES:
            name = Path(filename).stem
            patch.delitem(sys.modules, name, raising=False)
            module = importlib.import_module(name)
            assert Path(module.__file__) == target / filename
        yield model


async def initial_rpc(db, name, payload, *, role="service_role", **kwargs):
    """Add just the new RPC to the existing Q3 transport; execute the real SQL."""
    if name not in (RPC, "emlis_interactive_job_commit"):
        return await db.rpc(name, payload, **kwargs)
    names = ("p_user_id", "p_input_id", "p_thread_id", "p_expected_revision", "p_source_snapshot",
             "p_access_tier", "p_next", "p_events", "p_finishing_attempt", "p_lease_token")
    if name != RPC:
        names = names[:-1]
    assert set(payload) == set(names)
    values = [json.dumps(payload[k]) if isinstance(payload[k], (list, dict)) else payload[k] for k in names]
    args = ",".join(f"{k} => ${i}" for i, k in enumerate(names, 1))
    result = await asyncio.to_thread(db.query, f"select public.{name}({args}) as value",
                                     values, role, error_message=True)
    if result.get("code") == "PGRST":
        return httpx.Response(json.loads(result["detail"])["status"], json=json.loads(result["message"]))
    if "code" in result:
        return httpx.Response(400, json={"code": result["code"]})
    return httpx.Response(200, json=result["rows"][0]["value"])


@pytest.mark.parametrize("cut", ["before-admission", "after-admission", "call-started"])
def test_worker_after_http_acceptance(candidate, monkeypatch, cut):
    from emlis_thread_store import ThreadStoreError
    import emlis_thread_store

    db = candidate
    if cut == "before-admission":
        user, key = str(uuid4()), str(uuid4())
        rows(db, "insert into auth.users values ($1)", user)
        rows(db, "insert into public.profiles values ($1,'free')", user)
        api._run_api(db, user, key, stop=True)
        assert rows(db, "select public.emlis_initial_ready($1,$2) as ok", user, key)[0]["ok"]
        token, attempt = claim(db, key), None
        stale = str(uuid4())
    else:
        stage = "INITIAL" if cut == "after-admission" else "NATURAL_REPLY_CALL_STARTED"
        user, key, stale, attempt = _stopped(db, monkeypatch, stage)
        expire(db, key)
        token = take(db, user, key, stale, attempt)

    owner, provider = _owner(db, monkeypatch)
    before = asyncio.run(owner.get(user, key))
    writes = []
    use(db, str(uuid4()))  # a leftover session setting must not grant access

    async def checked(name, payload, **kwargs):
        assert name != "emlis_thread_commit", "worker used the unscoped write path"
        if name == RPC:
            writes.append(payload["p_lease_token"])
        return await initial_rpc(db, name, payload, **kwargs)

    monkeypatch.setattr(emlis_thread_store, "sb_post_rpc", checked)

    def run(lease, expected=attempt):
        return asyncio.run(owner.run_initial_job(user, key, lease_token=lease, expected_attempt_id=expected))

    if cut == "call-started":
        assert token is None and state(db, key) == [{"state": "call_started"}]
        with pytest.raises(ThreadStoreError, match="initial_resume_unavailable"):
            run(stale)
        assert not writes
        provider.assert_not_awaited()
        return

    assert token
    monkeypatch.setenv("COCOLON_EMLIS_THREAD_MODE", "read_only")
    with pytest.raises(ThreadStoreError, match="application_paused"):
        run(token)
    monkeypatch.setenv("COCOLON_EMLIS_THREAD_MODE", "active")
    with pytest.raises(ThreadStoreError, match="initial_resume_unavailable"):
        run(token, str(uuid4()))
    with pytest.raises(ThreadStoreError, match="invalid_initial_lease"):
        run("")
    assert not writes
    with pytest.raises(ThreadStoreError):
        run(stale)
    assert writes == [stale]
    provider.assert_not_awaited()

    saved = run(token)
    assert saved["state"] == "COMPLETED" and saved["current_observation"]["text"] == api.BODY
    if attempt:
        for field in ("attempt_id", "operation_id", "thread_id"):
            assert before[field] == saved[field]
    assert writes[1:] and set(writes[1:]) == {token}
    assert owner.store._initial_lease_token is None
    assert state(db, key) == [{"state": "done"}]
    with pytest.raises(ThreadStoreError, match="initial_resume_unavailable"):
        run(token)
    provider.assert_awaited_once()
    asyncio.run(api._reopen(monkeypatch, db, user, key, stop=False))
