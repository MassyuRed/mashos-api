"""Isolated aggregate Web Push gate, pinned to 840c2559.

Q2_PGLITE_MODULE=/absolute/path/to/@electric-sql/pglite \
    python -B -m pytest -p no:cacheprovider -q ops/cloud_run/tests/test_web_push_state.py

Only synthetic subscriptions. The provider and relationship lookup are fake.
The event, job, registration, claim and finish functions are the actual SQL.
"""
import asyncio
from hashlib import sha1
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from notification_fixture import existing_notifications_sql
from test_coexist import model
from test_recovery_model import rows

HERE = Path(__file__).resolve().parent
REPORT = (HERE / "web_push_state.sql").read_text(encoding="utf-8")
KEY = "a" * 64


@pytest.fixture(scope="module")
def web_db(model):
    raw = (HERE.parents[2] / "supabase/migrations/20261210133000_emlis_web_push.sql").read_bytes()
    assert sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest() == "2abb6cf6684d719b43cbf0148f57a51a779ff68b"
    sql = raw.decode()
    # Only a synthetic follow request exercises metadata. Other event kinds
    # resolve to no access in this stripped-down fixture.
    script = "\n".join([
        """create temp table offline_recovery_fixture(dummy int);
           alter table public.emotions add column is_secret boolean default false;""",
        (HERE / "aggregate_fixture.sql").read_text(encoding="utf-8"),
        existing_notifications_sql(),
        """create table public.follow_requests(id uuid, requester_user_id uuid, target_user_id uuid);
           grant select on public.follow_requests to service_role;
           create function public.web_push_theme_eligible(uuid,uuid) returns boolean
             language sql as 'select false';
           create function public.deep_insight_has_paid_plan(uuid) returns boolean
             language sql as 'select false';""",
        sql[sql.index("create function public.web_push_register_subscription"):
            sql.index("create function public.web_push_subscription_status")],
        sql[sql.index("create function public.web_push_event_metadata"):
            sql.index("create function public.web_push_enqueue_event")],
        sql[sql.index("create function public.web_push_pending_subscriptions"):
            sql.index("revoke all on function public.web_push_register_subscription")],
    ])
    model.proc.stdin.write(json.dumps({"script": True, "sql": script}) + "\n")
    model.proc.stdin.flush()
    result = json.loads(model.proc.stdout.readline())
    assert "code" not in result, result.get("code")
    yield model


@pytest.fixture
def db(web_db):
    rows(web_db, "begin")
    try:
        yield web_db
    finally:
        rows(web_db, "rollback")


def report(db, role="service_role"):
    result = db.query(REPORT, [], role)
    assert "code" not in result, result.get("code")
    row, = result["rows"]
    assert all(type(v) in (bool, int) for v in row.values())
    return row


def register(db, owner):
    status = rows(db, """select public.web_push_register_subscription(
         $1, 'https://invalid.example/'||gen_random_uuid(), repeat('A',87), repeat('B',22), $2,null)
         ->>'registered' as ok""", owner, KEY)
    assert status == [{"ok": "true"}]


def issue(db, devices=1):
    owner, actor, source = (str(uuid4()) for _ in range(3))
    rows(db, "insert into auth.users values ($1),($2)", owner, actor)
    rows(db, "insert into public.profiles(id) values ($1),($2)", owner, actor)
    rows(db, "insert into public.follow_requests values ($1,$2,$3)", source, actor, owner)
    for _ in range(devices):
        register(db, owner)
    assert rows(db, "select public.web_push_enqueue_event('follow_request',$1,$2,$3) as ok",
                source, actor, owner) == [{"ok": True}]
    return owner, rows(db, "select payload from public.astor_jobs")[0]["payload"]


def deliver(db, patch, owner, payload, outcomes):
    import web_push

    async def rpc(name, args):
        assert name in {"web_push_pending_subscriptions", "web_push_event_metadata",
                        "web_push_claim_delivery", "web_push_finish_delivery"}
        params = ",".join(f"{k} => ${i}" for i, k in enumerate(args, 1))
        result = db.query(f"select public.{name}({params}) as v", list(args.values()), "service_role")
        assert "code" not in result, result.get("code")
        return result["rows"][0]["v"]

    patch.setitem(sys.modules, "api_self_structure", SimpleNamespace(_is_already_registered=AsyncMock(return_value=False)))
    patch.setattr(web_push, "web_push_config", lambda: SimpleNamespace(key_id=KEY))
    patch.setattr(web_push, "web_push_rpc", rpc)
    patch.setattr(web_push, "send_web_push", AsyncMock(side_effect=outcomes))
    return asyncio.run(web_push.deliver_web_push_job(owner, payload))


def test_retired_pilot_id_list_cannot_block_other_registered_owner(db, monkeypatch):
    owner, payload = issue(db)
    monkeypatch.setenv("EMLIS_WEB_PUSH_ALLOWED_USER_IDS", str(uuid4()))
    result = deliver(db, monkeypatch, owner, payload, ["accepted"])
    assert result == {"status": "settled", "counts": {"accepted": 1}}


@pytest.mark.parametrize("outcome,field", [
    ("accepted", "accepted"), ("unknown", "unknown_results"), ("failed", "failed"),
    ("expired", "no_target_evidence"),
])
def test_settled_is_not_proof_of_delivery(db, monkeypatch, outcome, field):
    owner, payload = issue(db)
    assert report(db)["open_jobs"] == report(db)["pending"] == 1
    result = deliver(db, monkeypatch, owner, payload, [outcome])
    assert result == {"status": "settled", "counts": {outcome: 1}}
    rows(db, "update public.astor_jobs set status='done'")
    audit = report(db)
    assert audit["settled_jobs"] == audit[field] == 1
    assert audit["blocked"] is (outcome != "accepted")
    register(db, owner)  # new subscription after the event
    assert report(db) == audit


def test_claim_lost_with_one_accepted_device(db, monkeypatch):
    owner, payload = issue(db, devices=2)
    with pytest.raises(RuntimeError, match="interrupted"):
        deliver(db, monkeypatch, owner, payload, ["accepted", RuntimeError("interrupted")])
    rows(db, "update public.astor_jobs set status='done'")
    audit = report(db)
    assert audit["blocked"] and audit["accepted"] == audit["claimed"] == 1
    assert deliver(db, monkeypatch, owner, payload, []) == {"status": "settled", "counts": {}}
    assert report(db) == audit


def test_retry_limit_is_not_acceptance(db, monkeypatch):
    owner, payload = issue(db)
    for _ in range(5):
        with pytest.raises(RuntimeError, match="temporarily unavailable"):
            deliver(db, monkeypatch, owner, payload, ["retry"])
        assert report(db)["blocked"]
    assert deliver(db, monkeypatch, owner, payload, [])["counts"] == {}
    rows(db, "update public.astor_jobs set status='done'")
    audit = report(db)
    assert audit["blocked"] and audit["retry_exhausted"] == 1 and audit["retry"] == 0


@pytest.mark.parametrize("field,mutation", [
    ("pending", "select 1"),
    ("expired_pending", "update public.web_push_events set expires_at=now()-interval '1 minute'"),
    ("mismatched_jobs", "update public.astor_jobs set payload='{}'"),
    ("mismatched_jobs", "update public.astor_jobs set job_type='other'"),
    ("mismatched_jobs", "update public.astor_jobs set user_id=gen_random_uuid()"),
    ("mismatched_jobs", "update public.astor_jobs set job_key='bad-key'"),
    ("mismatched_jobs", "delete from public.astor_jobs"),
    ("mismatched_jobs", "delete from public.web_push_events"),
    ("failed_jobs", "update public.astor_jobs set status='failed'"),
])
def test_inconsistent_queue_or_missing_delivery(db, field, mutation):
    issue(db)
    rows(db, "update public.astor_jobs set status='done'")
    rows(db, mutation)
    before = report(db)
    assert before["blocked"] and before[field] > 0
    assert report(db) == before


def test_unrelated_work_and_filtered_role(db):
    assert not report(db)["blocked"]
    rows(db, """insert into public.astor_jobs(job_type,job_key,user_id)
                values ('other','other',gen_random_uuid())""")
    assert not report(db)["blocked"]
    # Column-only grants in this rolled-back fixture. The query does not
    # require access to endpoints, cryptographic material or claim identifiers.
    for table, columns in (
        ("web_push_events", "id,owner_id,created_at,expires_at"),
        ("web_push_subscriptions", "id,owner_id,registered_at,expires_at"),
        ("web_push_deliveries", "event_id,subscription_id,state,attempts"),
        ("astor_jobs", "job_key,job_type,user_id,payload,status"),
    ):
        rows(db, f"grant select({columns}) on public.{table} to authenticated")
    assert rows(db, """select has_table_privilege('authenticated','public.web_push_subscriptions','select')
                    or has_column_privilege('authenticated','public.web_push_subscriptions','endpoint','select')
                    as broad""") == [{"broad": False}]
    filtered = report(db, "authenticated")
    assert filtered["filtered"] and filtered["blocked"]


def test_report_is_read_only_and_embeddable(web_db):
    rows(web_db, "begin read only")
    try:
        assert rows(web_db, "select blocked from (" + REPORT + ") as web_status") == [{"blocked": False}]
        assert not report(web_db)["filtered"]
    finally:
        rows(web_db, "rollback")


def test_fixture_data_access(db):
    for table in ("astor_jobs", "web_push_events", "web_push_subscriptions", "web_push_deliveries"):
        assert rows(db, """select relrowsecurity as rls, has_table_privilege('service_role',oid,'select') as server,
             has_any_column_privilege('authenticated',oid,'select') as signed,
             has_any_column_privilege('anon',oid,'select') as anon from pg_class where oid=$1::regclass""",
             "public." + table) == [{"rls": True, "server": True, "signed": False, "anon": False}]


def test_disabled_worker_has_no_delivery_evidence(db, monkeypatch):
    import web_push

    owner, payload = issue(db)
    monkeypatch.setattr(web_push, "web_push_config", lambda: None)
    assert asyncio.run(web_push.deliver_web_push_job(owner, payload)) == {"status": "disabled"}
    rows(db, "update public.astor_jobs set status='done'")
    audit = report(db)
    assert audit["blocked"] and audit["pending"] == audit["settled_jobs"] == 1


def test_wrong_subscription_owner_cannot_justify_handoff(db, monkeypatch):
    owner, payload = issue(db)
    deliver(db, monkeypatch, owner, payload, ["accepted"])
    rows(db, "update public.astor_jobs set status='done'")
    rows(db, "update public.web_push_subscriptions set owner_id=(select actor_id from public.web_push_events)")
    audit = report(db)
    assert audit["blocked"] and audit["mismatched_targets"] == 1 and audit["accepted"] == 0


def test_pruning_is_not_evidence_of_acceptance(db, monkeypatch):
    owner, payload = issue(db)
    deliver(db, monkeypatch, owner, payload, ["accepted"])
    rows(db, "update public.astor_jobs set status='done'")
    rows(db, "update public.web_push_events set expires_at=now()-interval '25 hours'")
    audit = report(db)
    assert audit["expired_events"] == audit["accepted"] == 1 and not audit["blocked"]
    rows(db, "select public.web_push_prune()")
    missing = report(db)
    assert missing["blocked"] and missing["mismatched_jobs"] == 1 and not missing["accepted"]


@pytest.mark.parametrize("first", ["accepted", "retry", "unknown", "expired", "failed"])
def test_lost_finish_cannot_count_as_ack_or_replay_device(db, monkeypatch, first):
    owner, payload = issue(db, devices=3)
    calls = []

    async def send(transport, config, subscription, *_):
        calls.append(subscription["endpoint"])
        if len(calls) == 1:
            # SQL returns false when a different claim owns the row at finish.
            rows(db, "update public.web_push_deliveries set claim_id=gen_random_uuid()")
            return first
        return "retry" if len(calls) == 2 else "accepted"

    assert deliver(db, monkeypatch, owner, payload, send) == {
        "status": "unconfirmed", "retry": True,
        "counts": {"unconfirmed": 1, "retry": 1, "accepted": 1},
    }
    audit = report(db)
    assert audit["blocked"] and audit["claimed"] == audit["retry"] == audit["accepted"] == 1
    assert deliver(db, monkeypatch, owner, payload, send)["counts"] == {"accepted": 1}
    assert len(calls) == 4 and len(set(calls[:3])) == 3 and calls[3] == calls[1]
    assert deliver(db, monkeypatch, owner, payload, [])["counts"] == {}
    audit = report(db)
    assert audit["blocked"] and audit["claimed"] == 1 and audit["accepted"] == 2
