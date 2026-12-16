"""Offline only. Validate the v7 window, v4 continuity and deletion under the real RPCs."""
import asyncio
import json
from pathlib import Path
import runpy
from uuid import UUID, uuid4

from fastapi import HTTPException
import httpx
import pytest

from test_aggregate_jobs import queue
from test_atomic_save import data, execute, LOOKUP, SUBMIT
from test_recovery_model import model, rows

HERE = Path(__file__).resolve().parent
PRUNE = (HERE / "prune_submission_retention.sql").read_text()
API = runpy.run_path(str(HERE.parent / "initial_submission.py"))
CONFLICT = {"conflict": True}
DAY_MS = 86_400_000


def milliseconds(db):
    return int(rows(db, "select floor(extract(epoch from clock_timestamp())*1000)::text as ms")[0]["ms"])


def version7(ms):
    body = uuid4().hex
    return str(UUID(hex=f"{ms:012x}7" + body[13:]))


def call(db, request, name=SUBMIT):
    result = execute(db, name, request)
    assert "code" not in result, result
    return result["rows"][0]["result"]


def submission(db, key=None):
    return dict(data(db), p_submission_id=key or version7(milliseconds(db)), p_fingerprint="a"*64)


@pytest.fixture(scope="module")
def installed(queue):
    # Emulate admission by the preceding schema, before a deadline column existed.
    old = submission(queue, str(uuid4()))
    call(queue, old)
    sql = (HERE / "submission_retention.sql").read_text()
    queue.proc.stdin.write(json.dumps({"sql": sql, "script": True}) + "\n")
    queue.proc.stdin.flush()
    result = json.loads(queue.proc.stdout.readline())
    assert "code" not in result, result
    return queue, old


@pytest.fixture
def db(installed):
    conn, _ = installed
    rows(conn, "begin")
    try:
        yield conn
    finally:
        rows(conn, "rollback")


def test_undated_rows_are_never_swept(db, installed):
    for request in (installed[1], submission(db, str(uuid4()))):
        key = request["p_input_id"]
        assert call(db, request)["inserted"]["id"] == key
        rows(db, "delete from public.emotions where id=$1", key)
        assert rows(db, PRUNE) == [{"retired": 0}]
        assert rows(db, """select input_id,fingerprint,expires_at from recovery_model.receipts
            where owner_id=$1""", request["p_user_id"]) == [
                {"input_id": None, "fingerprint": None, "expires_at": None}]
        assert call(db, {**request, "p_input_id": str(uuid4())}) == CONFLICT


@pytest.mark.parametrize("offset", [-2*DAY_MS, -3*DAY_MS, 6*60*1000])
def test_bad_clock_stale_or_expired_cannot_create_even_without_a_receipt(db, offset):
    request = submission(db, version7(milliseconds(db) + offset))
    assert call(db, request) == call(db, request, LOOKUP) == CONFLICT
    assert not rows(db, "select from public.emotions where user_id=$1", request["p_user_id"])
    assert not rows(db, "select from recovery_model.receipts where owner_id=$1", request["p_user_id"])


@pytest.mark.parametrize("deleted", [True, False])
def test_purge_never_reopens_the_key_or_deletes_the_diary(db, deleted):
    issued = milliseconds(db) - DAY_MS
    request = submission(db, version7(issued))
    owner, key = request["p_user_id"], request["p_input_id"]
    assert call(db, request)["inserted"]["id"] == key
    assert call(db, {**request, "p_fingerprint": "b"*64}) == CONFLICT
    assert rows(db, """select expires_at=to_timestamp($1::bigint/1000.0)+interval '48 hours' as exact
                    from recovery_model.receipts where owner_id=$2""", str(issued), owner) == [{"exact": True}]
    if deleted:
        rows(db, "delete from public.emotions where id=$1", key)
        assert rows(db, "select input_id,fingerprint from recovery_model.receipts where owner_id=$1", owner) == [
            {"input_id": None, "fingerprint": None}]
        assert call(db, request, LOOKUP) == CONFLICT
        assert call(db, {**request, "p_input_id": str(uuid4())}) == CONFLICT
    assert rows(db, PRUNE) == [{"retired": 0}]

    # Age the synthetic example without replacing the database clock.
    past = issued-2*DAY_MS
    request["p_submission_id"] = version7(past)
    rows(db, """update recovery_model.receipts set submission_id=$1,
        expires_at=to_timestamp($2::bigint/1000.0)+interval '48 hours' where owner_id=$3""",
        request["p_submission_id"], str(past), owner)
    assert call(db, request, LOOKUP) == CONFLICT
    assert rows(db, PRUNE) == [{"retired": 1}]
    assert rows(db, PRUNE) == [{"retired": 0}]
    assert not rows(db, "select from recovery_model.receipts where owner_id=$1", owner)
    assert call(db, request, LOOKUP) == CONFLICT
    assert call(db, {**request, "p_input_id": str(uuid4())}) == CONFLICT
    assert rows(db, "select id from public.emotions where user_id=$1", owner) == ([] if deleted else [{"id": key}])


def test_cleanup_skips_tampered_earlier_deadline_and_blocks_clock_reversal(db):
    req = submission(db)
    call(db, req)
    rows(db, "update recovery_model.receipts set expires_at=now()-interval '2 days' where owner_id=$1",
         req["p_user_id"])
    assert rows(db, PRUNE) == [{"retired": 0}]
    assert call(db, req) == CONFLICT
    rows(db, "update recovery_model.receipt_retention_clock set retired_through=now()+interval '3 days'")
    assert call(db, submission(db)) == CONFLICT


def test_roles_cannot_sweep_and_accounts_do_not_collide(installed):
    conn, _ = installed
    for role in ("anon", "authenticated", "service_role"):
        assert conn.query(PRUNE, [], role)["code"] == "42501"
        for table in ("receipts", "receipt_retention_clock"):
            assert conn.query(f"delete from recovery_model.{table} where false", [], role)["code"] == "42501"
        if role != "service_role":
            assert conn.query("select * from recovery_model.receipts limit 0", [], role)["code"] == "42501"
            for name in (LOOKUP, SUBMIT):
                assert execute(conn, name, installed[1], role)["code"] == "42501"
    key = version7(milliseconds(conn))
    one, two = [submission(conn, key) for _ in range(2)]
    assert call(conn, one)["inserted"]["id"] == one["p_input_id"]
    assert call(conn, two, LOOKUP) is None
    assert call(conn, two)["inserted"]["id"] == two["p_input_id"]
    rows(conn, "delete from auth.users where id=$1", one["p_user_id"])
    assert not rows(conn, "select from recovery_model.receipts where owner_id=$1", one["p_user_id"])
    assert call(conn, two, LOOKUP)["inserted"]["id"] == two["p_input_id"]


@pytest.mark.parametrize("response_lost", [1, 2])
def test_real_api_uses_read_only_recovery_and_replay_after_unknown_ack(db, monkeypatch, response_lost):
    import supabase_client
    request = submission(db)
    record = request["p_record"]
    owner = request["p_user_id"]
    payload = dict(record, user_id=owner)
    receipt = {"key": request["p_submission_id"], "notify": False, "requested_at": record["created_at"]}
    calls = []

    async def rpc(name, args, **kwargs):
        calls.append(name)
        result = call(db, args, name)
        if len(calls) <= response_lost:
            raise httpx.ReadTimeout("synthetic unavailable")
        return httpx.Response(200, json=result)

    def send():
        return asyncio.run(API["save_with_initial"](payload, receipt))

    monkeypatch.setattr(supabase_client, "sb_post_rpc", rpc)
    if response_lost == 2:
        with pytest.raises(HTTPException) as exc:
            send()
        assert exc.value.status_code == 502
    else:
        assert send()[0]["user_id"] == owner
    assert calls == [SUBMIT, LOOKUP]
    saved = send()[0]
    assert rows(db, "select id from public.emotions where user_id=$1", owner) == [{"id": saved["id"]}]
    rows(db, "delete from public.emotions where id=$1", saved["id"])
    with pytest.raises(HTTPException) as exc:
        send()
    assert exc.value.status_code == 409
    assert not rows(db, "select from public.emotions where user_id=$1", owner)
