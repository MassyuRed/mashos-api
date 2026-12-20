"""Disposable PG17 only. Set EMLIS_TEST_DEPLOYED_WORKER to a staged worker tree."""
import asyncio
from datetime import timezone
import json
import os
from pathlib import Path
import sys
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

from ops.cloud_run.live.test_initial import app, claim, draft, person, sessions  # noqa: F401

HERE = Path(__file__).resolve().parent


@pytest.fixture
def runtime(app, monkeypatch, request):
    path = os.environ.get("EMLIS_TEST_DEPLOYED_WORKER")
    if not path:
        pytest.skip("Pass a detached worker tree with the clock recovery guard")
    target = Path(path).resolve(strict=True) / "ai/services/ai_inference"
    monkeypatch.syspath_prepend(str(target))
    if os.environ.get("EMLIS_TEST_CLOCK_GUARD"):
        monkeypatch.syspath_prepend(os.environ["EMLIS_TEST_CLOCK_GUARD"])
    for name in ("emlis_thread_factory", "emlis_thread_service", "emlis_thread_store",
                 "emlis_cloud_transport", "initial_worker"):
        monkeypatch.delitem(sys.modules, name, raising=False)

    def deny_network(*args, **kwargs):
        raise AssertionError("unexpected external HTTP request")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", deny_network)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", deny_network)
    import emlis_thread_store
    import initial_worker
    from test_initial_reply_stop import BODY
    from test_emlis_natural_reply_application import _active_application_owner
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply

    db, first, other = app

    async def rpc(name, payload, **_):
        if name in {"emlis_thread_commit", "emlis_thread_history_read", "emlis_thread_read",
                    "emlis_thread_context", "emlis_thread_related_context"}:
            return await db.rpc(name, payload)
        assert name in {"emlis_cloud_take", "emlis_cloud_commit"}
        args = ",".join(f"{k} => ${i}" for i, k in enumerate(payload, 1))
        values = [json.dumps(v) if isinstance(v, (list, dict)) else v for v in payload.values()]
        raw = db.query(f"select public.{name}({args}) as val", values, "service_role", error_message=True)
        if "code" in raw:
            return httpx.Response(409, json={"code": raw["code"]})
        return httpx.Response(200, content=json.dumps(raw["rows"][0]["val"]),
                              headers={"content-type": "application/json"})

    async def respond(material):
        return NaturalReply(BODY, "synthetic", material.source_prefix_ref)

    provider = AsyncMock(side_effect=respond)
    owner = _active_application_owner(monkeypatch, provider, "paid")
    monkeypatch.setattr(emlis_thread_store, "sb_post_rpc", rpc)
    uid, input_id = str(person(db)), str(uuid4())
    # Install just the previous save RPC to reproduce the old clock exactly.
    from ops.cloud_run.live.release_db import sql, upgrade_receipt_time
    deployment = sql("install")
    current = deployment.split("create function public.emlis_cloud_save(", 1)[1].split("end $$;", 1)[0]
    prev = current.replace("    received timestamptz;\n", "")
    prev = prev[:prev.index("        row_data.created_at :=")] + prev[prev.index("        insert into public.emotions"):]
    db.conn.execute("create or replace function public.emlis_cloud_save(" + prev + "end $$;")
    if getattr(request, "param", "released") == "released":
        take = deployment.split("create function public.emlis_cloud_take(", 1)[1].split("end $$;", 1)[0]
        db.conn.execute("create or replace function public.emlis_cloud_take(" + take + "end $$;")
    record = draft()
    authored = first.execute("select clock_timestamp() + interval '2.55 seconds'").fetchone()[0]
    record["created_at"] = authored.astimezone(timezone.utc).isoformat()
    out = first.execute("select public.emlis_cloud_save(%s,%s,%s,%s,%s,false)",
                        (uid, input_id, json.dumps(record), uuid4(), "a" * 64)).fetchone()[0]
    assert out["queued"]
    db.conn.execute("update emlis_delivery.effects set state='done', claims=1")
    errors = []
    process = type(owner)._process_natural

    async def observed(*args):
        try:
            return await process(*args)
        except Exception as exc:
            errors.append(str(exc))
            raise

    monkeypatch.setattr(type(owner), "_process_natural", observed)
    state = asyncio.run(initial_worker.process_one(owner))
    assert state == "inspect"
    assert errors == ["emlis_analysis_as_of_not_after_source"]
    provider.assert_not_awaited()
    assert first.execute("select state,claims from emlis_delivery.initial").fetchone() == ("inspect", 1)
    view = asyncio.run(owner.get(uid, input_id))
    assert view["state"] == "RESPONSE_FAILED" and view["revision"] == 2
    assert view["failure_code"] == "meaning_or_body_unavailable" and not view["can_retry"]
    assert not claim(other, uuid4(), uuid4())
    # This upgrade checks the exact hash of the previous deployed save RPC.
    db.conn.execute(upgrade_receipt_time())
    return owner, provider, uid, input_id


def _sql(mode):
    return (HERE / "initial_clock_recovery.sql").read_text().replace(
        "mode constant text := 'rehearse';", f"mode constant text := '{mode}';")


def _state(conn):
    return conn.execute("""select
        (select jsonb_agg(to_jsonb(e)) from public.emotions e),
        (select jsonb_agg(to_jsonb(e)) from emlis_delivery.submissions e),
        (select jsonb_agg(to_jsonb(e) order by kind) from emlis_delivery.effects e),
        (select jsonb_agg(to_jsonb(e) order by seq) from public.emlis_thread_events e),
        (select jsonb_agg(to_jsonb(e)) from public.emlis_input_threads e),
        (select jsonb_agg(to_jsonb(e)) from emlis_delivery.initial e),
        (select pg_get_functiondef(oid) from pg_proc where proname='emlis_cloud_take'),
        (select proacl::text from pg_proc where proname='emlis_cloud_take')
    """).fetchone()


@pytest.mark.parametrize("runtime", ("released", "source"), indirect=True)
def test_clock_recovery(app, runtime):
    import psycopg
    import initial_worker
    db, first, other = app
    owner, provider, uid, input_id = runtime
    conn = db.conn
    before = _state(conn)
    _wait_for_source(conn)
    conn.execute(_sql("rehearse"))
    assert _state(conn) == before
    conn.execute(_sql("open"))
    opened = _state(conn)
    assert opened[:3] == before[:3]
    assert opened[3][:2] == before[3]
    assert opened[3][2]["payload"]["previous_as_of"] == before[4][0]["data"]["natural_meaning_as_of"]
    assert opened[4][0]["revision"] == 3 and opened[5][0]["state"] == "waiting"
    assert opened[6] != before[6] and opened[7] == before[7]
    for mode in ("open", "restore"):
        with pytest.raises(psycopg.Error):
            conn.execute(_sql(mode))
        assert _state(conn) == opened

    assert asyncio.run(initial_worker.process_one(owner)) == "complete"
    provider.assert_awaited_once()
    assert not claim(other, uuid4(), uuid4())
    assert first.execute("select state,claims from emlis_delivery.initial").fetchone() == ("done", 2)
    assert asyncio.run(owner.get(uid, input_id))["current_observation"]["text"]
    conn.execute(_sql("restore"))
    final = _state(conn)
    assert final[:3] == before[:3] and final[3][:3] == opened[3] and final[6:] == before[6:]
    assert [e["payload"].get("stage") for e in final[3]] == [
        "INITIAL", None, "INITIAL_CLOCK_RECOVERY", "NATURAL_REPLY_CALL_STARTED",
        "NATURAL_REPLY_RECEIVED", "INITIAL", None]
    with pytest.raises(psycopg.Error):
        conn.execute(_sql("open"))
    assert _state(conn) == final


def _wait_for_source(conn):
    conn.execute("""select pg_sleep(greatest(0,extract(epoch from
            (created_at at time zone 'UTC'-clock_timestamp())))) from public.emotions""")


def test_reject_change_or_ambiguous_input(app, runtime):
    import psycopg
    db, first, other = app
    _, provider, _, _ = runtime
    conn = db.conn
    before = _state(conn)
    _wait_for_source(conn)
    cases = (
        "set local role anon",
        "set local role authenticated",
        "set local role service_role",
        "grant execute on function public.emlis_cloud_take(uuid,uuid,boolean) to authenticated",
        "revoke execute on function public.emlis_cloud_take(uuid,uuid,boolean) from service_role",
        "update public.emotions set memo='別の記録'",
        "update public.profiles set subscription_tier='plus'",
        "update emlis_delivery.initial set claims=2",
        "update emlis_delivery.effects set state='waiting' where kind='map'",
        "delete from emlis_delivery.effects where kind='map'",
        "insert into emlis_delivery.submissions select owner_id,gen_random_uuid(),null from emlis_delivery.initial",
        "update public.emlis_input_threads set revision=3",
        "update public.emlis_input_threads set data=data||jsonb_build_object('natural_meaning_as_of',clock_timestamp())",
        "update public.emlis_input_threads set data=data||jsonb_build_object('analysis_material',null)",
        "update public.emlis_thread_events set attempt_id=gen_random_uuid() where seq=2",
        "update public.emlis_thread_events set operation_id=gen_random_uuid() where seq=2",
        """update public.emlis_thread_events set payload='{"stage":"NATURAL_REPLY_CALL_STARTED"}' where seq=2""",
        """insert into public.emlis_thread_events(id,thread_id,seq,kind,round_index,operation_id,attempt_id,payload)
            select gen_random_uuid(),thread_id,3,'OPERATION',0,operation_id,attempt_id,
                '{"stage":"NATURAL_REPLY_RECEIVED"}' from public.emlis_thread_events where seq=1""",
    )
    for mutation in cases:
        with conn.transaction(force_rollback=True):
            conn.execute(mutation)
            with pytest.raises(psycopg.Error), conn.transaction():
                conn.execute(_sql("open"))
        assert _state(conn) == before
    with other.transaction():
        other.execute("select 1 from emlis_delivery.initial for update")
        with pytest.raises(psycopg.errors.LockNotAvailable):
            conn.execute(_sql("open"))
    assert _state(conn) == before
    provider.assert_not_awaited()


def test_worker_rechecks_and_take_ack_is_bound(app, runtime):
    import copy
    import initial_worker
    from emlis_thread_service import _initial_clock_recovery
    from emlis_thread_store import ThreadStoreError
    db, first, other = app
    owner, provider, uid, input_id = runtime
    conn = db.conn
    _wait_for_source(conn)
    conn.execute(_sql("open"))
    worker, request = uuid4(), uuid4()
    stale = claim(first, worker, request)
    assert stale and not claim(other, uuid4(), uuid4())
    assert not claim(other, uuid4(), request, True)
    assert not claim(other, worker, uuid4(), True)
    current = claim(other, worker, request, True)
    assert current["lease_token"] != stale["lease_token"]
    assert current["expected_attempt_id"] == stale["expected_attempt_id"]
    assert first.execute("select claims from emlis_delivery.initial").fetchone() == (2,)
    snap = asyncio.run(owner.store.read(uid, input_id=input_id))
    assert _initial_clock_recovery(snap)
    for change in (
        lambda s: s.update(tier="premium"),
        lambda s: s["events"][0].update(kind="QUESTION"),
        lambda s: s["events"][1].update(operation_id=str(uuid4())),
        lambda s: s["events"][1]["payload"].update(stage="NATURAL_REPLY_CALL_STARTED"),
        lambda s: s["events"][2]["payload"].update(previous_as_of=s["now"]),
        lambda s: s["events"][2].update(attempt_id=str(uuid4())),
        lambda s: s["events"][2].update(idempotency_key="initial"),
        lambda s: s["events"].append(s["events"][2]),
        lambda s: s["thread"]["data"].update(context_guards=[{}]),
        lambda s: s["thread"].update(processing_deadline_at=s["now"]),
    ):
        bad = copy.deepcopy(snap)
        change(bad)
        assert not _initial_clock_recovery(bad)
    with pytest.raises(ThreadStoreError):
        asyncio.run(owner.run_initial_job(**stale))
    provider.assert_not_awaited()
    assert asyncio.run(initial_worker._run(owner, current)) == "complete"
    provider.assert_awaited_once()
    assert not claim(other, worker, request, True)
    conn.execute(_sql("restore"))


def test_interrupted_dispatch_never_reopens(app, runtime):
    import initial_worker
    import psycopg
    db, first, other = app
    owner, provider, uid, input_id = runtime
    conn = db.conn
    _wait_for_source(conn)
    conn.execute(_sql("open"))

    class InterruptedAfterDispatch(BaseException):
        pass

    provider.side_effect = InterruptedAfterDispatch
    with pytest.raises(InterruptedAfterDispatch):
        asyncio.run(initial_worker.process_one(owner))
    assert first.execute("select state,claims from emlis_delivery.initial").fetchone() == ("started", 2)
    conn.execute("update emlis_delivery.initial set expires_at=clock_timestamp()-interval '1 second'")
    assert not claim(other, uuid4(), uuid4())
    assert first.execute("select state,claims from emlis_delivery.initial").fetchone() == ("inspect", 2)
    assert not asyncio.run(owner.get(uid, input_id))["can_retry"]
    conn.execute(_sql("restore"))
    with pytest.raises(psycopg.Error):
        conn.execute(_sql("open"))
    assert asyncio.run(initial_worker.process_one(owner)) == "idle"
    provider.assert_awaited_once()
