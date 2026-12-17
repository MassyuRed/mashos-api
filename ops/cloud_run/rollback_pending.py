"""Hold a claimed initial reply across a revision switch in the disposable fixture."""
import json
from unittest.mock import AsyncMock, patch

import httpx

from recover_db import Db


def _snapshot(db, owner_id, input_id):
    """The old input, new input, receipt and all six reservations must survive intact."""
    assert db.autocommit and db.info.server_version // 10000 == 17
    assert db.execute("select current_user,current_database()").fetchone() == (
        "service_role", "emlis_disposable_control")
    assert db.execute("""
        select count(*), count(*) filter(where user_id=%s), count(*) filter(where id=%s)
        from public.emotions
    """, (owner_id, input_id)).fetchone() == (2, 2, 1)
    assert db.execute("select owner_id::text,input_id::text from recovery_model.receipts").fetchall() == [
        (owner_id, input_id)]
    assert db.execute("""
        select input_id::text, kind, state, attempts from recovery_model.effects order by kind
    """).fetchall() == [(input_id, k, "pending", 0) for k in
                         ("account", "global", "ingest", "map", "ranking", "snapshot")]
    # Include all columns and both diary records. Keep the digest inside the fixture.
    return db.execute("""
        select encode(sha256(convert_to(jsonb_build_array(
            (select jsonb_agg(e order by id) from public.emotions e),
            (select to_jsonb(r) from recovery_model.receipts r),
            (select jsonb_agg(f order by kind) from recovery_model.effects f)
        )::text,'UTF8')),'hex')
    """).fetchone()[0]


def check(db, owner_id, input_id):
    snapshot = _snapshot(db, owner_id, input_id)
    assert db.execute("""
        select input_id::text,state,attempts,token is not null,expires_at is not null
        from recovery_model.jobs
    """).fetchall() == [(input_id, "leased", 1, True, True)]
    assert not db.execute("select 1 from public.emlis_input_threads").fetchall()
    assert not db.execute("select 1 from public.emlis_thread_events").fetchall()
    return db.execute("""
        select encode(sha256(convert_to(to_jsonb(j)::text || %s,'UTF8')),'hex')
        from recovery_model.jobs j
    """, (snapshot,)).fetchone()[0]


def claim(db, owner_id, input_id):
    """Stop after the worker's claim commits, before contacting any provider."""
    before = _snapshot(db, owner_id, input_id)
    assert db.execute("select state,attempts from recovery_model.jobs").fetchall() == [("queued", 0)]
    job = db.execute("select public.emlis_initial_take()").fetchone()[0]
    assert job["user_id"] == owner_id and job["input_id"] == input_id
    assert job["expected_attempt_id"] is None and job["lease_token"]
    assert db.execute("select public.emlis_initial_take()").fetchone() == (None,)
    assert _snapshot(db, owner_id, input_id) == before
    return check(db, owner_id, input_id)


def _expired(db, input_id):
    return db.execute("""
        select expires_at <= clock_timestamp() from recovery_model.jobs where input_id=%s
    """, (input_id,)).fetchone() == (True,)


async def finish(db, owner_id, input_id):
    """Run the candidate's real claim and reply path with a fixed synthetic provider."""
    import emlis_thread_factory
    import emlis_thread_store
    import initial_worker
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply

    check(db, owner_id, input_id)
    before = _snapshot(db, owner_id, input_id)
    assert _expired(db, input_id)
    previous = db.execute("select token::text from recovery_model.jobs").fetchone()[0]
    adapter = Db(db)
    claims = []

    async def rpc(name, payload, **kwargs):
        if name == "emlis_initial_take":
            assert payload == {}
            job = db.execute("select public.emlis_initial_take()").fetchone()[0]
            if job:
                assert job["user_id"] == owner_id and job["input_id"] == input_id
                assert job["lease_token"] != previous and job["expected_attempt_id"] is None
                claims.append(job["lease_token"])
            return httpx.Response(200, content=json.dumps(job))
        if name == "emlis_initial_job_commit":
            assert claims == [payload["p_lease_token"]]
            keys = ("p_user_id", "p_input_id", "p_thread_id", "p_expected_revision", "p_source_snapshot",
                    "p_access_tier", "p_next", "p_events", "p_finishing_attempt", "p_lease_token")
            assert set(payload) == set(keys)
            args = [json.dumps(payload[k]) if isinstance(payload[k], (dict, list)) else payload[k]
                    for k in keys]
            result = adapter.query("""
                select public.emlis_initial_job_commit($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) as value
            """, args, "service_role")
            assert "code" not in result
            return httpx.Response(200, json=result["rows"][0]["value"])
        assert name != "emlis_thread_commit"
        return await adapter.rpc(name, payload, **kwargs)

    async def reply(material):
        assert db.execute("select state from recovery_model.jobs").fetchall() == [("call_started",)]
        return NaturalReply("担当が決まって、ほっとされたのですね。\n\n分担表にご自身の名前を書き込んだことも記録されています。",
                            "synthetic", material.source_prefix_ref)

    owner = emlis_thread_factory.application_thread_service()
    provider = AsyncMock(side_effect=reply)
    with patch.object(emlis_thread_store, "sb_post_rpc", rpc), patch.object(owner, "natural_reply_source", provider):
        assert await initial_worker.process_one(owner) == "complete"
        assert await initial_worker.process_one(owner) == "idle"
        reopened = await owner.get(owner_id, input_id)
        assert reopened["state"] == "COMPLETED" and reopened["current_observation"]
    provider.assert_awaited_once()
    assert len(claims) == 1
    assert db.execute("select input_id::text,state,attempts from recovery_model.jobs").fetchall() == [
        (input_id, "done", 2)]
    assert db.execute("""
        select t.user_id::text,t.original_emotion_id::text,t.state,
               count(*) filter(where e.kind='OBSERVATION'),
               count(*) filter(where e.payload->>'stage'='NATURAL_REPLY_CALL_STARTED'),
               bool_or(e.kind='OBSERVATION' and t.last_observation_event_id=e.id)
        from public.emlis_input_threads t left join public.emlis_thread_events e on t.id=e.thread_id
        group by t.id
    """).fetchall() == [(owner_id, input_id, "COMPLETED", 1, 1, True)]
    assert _snapshot(db, owner_id, input_id) == before
