"""Single independent worker for the disposable PG17 soak. No real generation or delivery."""
import asyncio
import json
import time
from uuid import uuid4

import httpx
import psycopg
import pytest

from recover_db import Db
from rejoin_entry import CONTROL

REPLY = "担当が決まって、ほっとされたのですね。\n\n分担表にご自身の名前を書き込んだことも記録されています。"
CLAIM = ("p_input_id", "p_kind", "p_token")
FUNCTIONS = {
    "emlis_initial_take": (),
    "emlis_initial_job_commit": (
        "p_user_id", "p_input_id", "p_thread_id", "p_expected_revision", "p_source_snapshot",
        "p_access_tier", "p_next", "p_events", "p_finishing_attempt", "p_lease_token"),
    "emlis_effect_take": (),
    "emlis_effect_begin": CLAIM,
    "emlis_effect_begin_atomic": CLAIM,
    "emlis_effect_finish": (*CLAIM, "p_outcome"),
    "emlis_queue_aggregate": (*CLAIM, "p_options"),
    "emlis_pattern_snapshot": ("p_input_id", "p_token"),
    "emlis_pattern_commit": ("p_input_id", "p_token", "p_revision", "p_structures"),
}
OUTCOME = {"map": "skipped", "ingest": "processed", "snapshot": "queued",
               "ranking": "queued", "account": "queued", "global": "queued"}


class TakeInterrupted(Exception):
    """The database may have granted the lease before the connection failed."""


def transport_failure(code):
    return code in ("57P01", "57P02") or (code or "").startswith("08")


def check_unclaimed(db):
    """The isolated trial has a single claimant. Never repeat an ambiguous take."""
    with db.transaction():
        # Wait out any old transaction that might still be committing the take.
        db.execute("set local lock_timeout='5s'")
        db.execute("lock table recovery_model.jobs,recovery_model.effects in share mode")
        assert db.execute("""
            select not exists (
                select from recovery_model.jobs where state<>'done' and (state<>'queued' or attempts<>0)
            ) and not exists (
                select from recovery_model.effects
                where state not in ('processed','skipped','queued') and (state<>'pending' or attempts<>0)
            )
        """).fetchone() == (True,)


class Transport:
    """Keep per-claim checks separate from the cross-process SQL audit."""
    def __init__(self, db, claims=None):
        self.claims = claims
        self.db = db
        self.adapter = Db(db)
        self.initial = self.effect = None
        self.called = False

    def invoke(self, name, payload):
        fields = FUNCTIONS[name]
        assert set(payload) == set(fields)
        args = [json.dumps(payload[k]) if isinstance(payload[k], (dict, list)) else payload[k] for k in fields]
        slots = ",".join("$" + str(i + 1) for i in range(len(fields)))
        taking = name in ("emlis_initial_take", "emlis_effect_take")
        if taking and self.claims is not None:
            return self.claims.take(self.db, name)
        try:
            result = self.adapter.query(f"select public.{name}({slots}) as value", args, "service_role")
        except psycopg.OperationalError as exc:
            if taking and (not exc.sqlstate or transport_failure(exc.sqlstate)):
                raise TakeInterrupted from None
            raise
        if taking and transport_failure(result.get("code")):
            raise TakeInterrupted
        assert "code" not in result
        return result["rows"][0]["value"]

    async def thread_rpc(self, name, payload, **kwargs):
        if name == "emlis_initial_take":
            assert self.initial is None
            self.initial = self.invoke(name, payload)
            if self.initial:
                assert self.initial["expected_attempt_id"] is None and self.initial["lease_token"]
            return httpx.Response(200, content=json.dumps(self.initial))
        if name == "emlis_initial_job_commit":
            assert self.initial and payload["p_access_tier"] == "free"
            for k in ("user_id", "input_id", "lease_token"):
                assert payload["p_" + k] == self.initial[k]
            return httpx.Response(200, json=self.invoke(name, payload))
        assert name in {"emlis_thread_read", "emlis_thread_context", "emlis_thread_related_context",
                        "emlis_thread_history_read"}
        return await self.adapter.rpc(name, payload, **kwargs)

    async def reply(self, material):
        from cocolon_meaning_experience_engine.natural_reply import NaturalReply
        assert self.initial and not self.called
        assert self.db.execute("""
            select state, attempts from recovery_model.jobs where input_id=%s
        """, (self.initial["input_id"],)).fetchall() == [("call_started", 1)]
        self.called = True
        return NaturalReply(REPLY, "synthetic", material.source_prefix_ref)

    async def process_initial(self, owner):
        import initial_worker
        result = await initial_worker.process_one(owner)
        if self.initial is None:
            assert result == "idle"
            return False
        assert result == "complete" and self.called
        uid, key = self.initial["user_id"], self.initial["input_id"]
        reopened = await owner.get(uid, key)
        assert reopened["state"] == "COMPLETED" and reopened["current_observation"]["text"] == REPLY
        assert self.db.execute("""
            select state, attempts from recovery_model.jobs where input_id=%s
        """, (key,)).fetchall() == [("done", 1)]
        self.initial, self.called = None, False
        return True

    async def effect_rpc(self, name, payload):
        if name == "emlis_effect_take":
            assert self.effect is None
            self.effect = self.invoke(name, payload)
            if self.effect:
                assert self.effect["p_kind"] in OUTCOME
            return self.effect
        assert self.effect and name in FUNCTIONS and not name.startswith("emlis_initial")
        assert all(payload[k] == v for k, v in self.effect.items() if k != "p_kind" or k in payload)
        return self.invoke(name, payload)

    async def aggregate_rpc(self, name, payload, **kwargs):
        assert name == "emlis_queue_aggregate"
        return httpx.Response(200, json=await self.effect_rpc(name, payload))

    async def process_effect(self, stop):
        import post_save
        result = await post_save.process_effect(self.effect_rpc, stop)
        if self.effect is None:
            assert result == "idle"
            return False
        kind = self.effect["p_kind"]
        assert result == OUTCOME[kind]
        assert self.db.execute("""
            select state, attempts from recovery_model.effects where input_id=%s and kind=%s
        """, (self.effect["p_input_id"], kind)).fetchall() == [(result, 1)]
        self.effect = None
        return True


def session_alive(db):
    """Check a known-idle connection before any operation that could take work."""
    try:
        assert db.autocommit and db.execute("select 1").fetchone() == (1,)
    except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
        if db.broken or transport_failure(exc.sqlstate):
            return False
        raise
    return True


async def poll_session(connect, stamp, local, deadline, process_id, reason, claims=None):
    """Only rotate at the boundary between polls. Never retry an uncertain claim."""
    with connect(CONTROL) as db, pytest.MonkeyPatch.context() as hooks:
        assert db.info.dbname == CONTROL and db.autocommit and db.info.server_version // 10000 == 17
        db.execute("set time zone 'UTC'")
        db.execute("set role service_role")
        db.execute("set statement_timeout='15s'")
        assert db.execute("select current_user").fetchone() == ("service_role",)
        if reason == 'disconnected':
            check_unclaimed(db)
        hooks.setenv("ASTOR_WORKER_QUEUE_ENABLED", "true")
        hooks.setenv("COCOLON_ANALYSIS_OBSERVED_MODE", "development")
        if local:
            for kind in ("RANKING", "GLOBAL_SUMMARY", "ACCOUNT_STATUS", "SELF_STRUCTURE_SNAPSHOT"):
                hooks.setenv("ASTOR_" + kind + "_DEBOUNCE_SECONDS", "1")

        # These modules read timing settings on import. Do not silently speed
        # up the Tokyo workload or wait five minutes in a compressed rehearsal.
        import astor_account_status_enqueue as account
        import astor_global_summary_enqueue as summary
        import astor_ranking_enqueue as ranking
        import astor_snapshot_enqueue as snapshot
        delays = (account.ASTOR_ACCOUNT_STATUS_DEBOUNCE_SECONDS, summary.ASTOR_GLOBAL_SUMMARY_DEBOUNCE_SECONDS,
                  ranking.ASTOR_RANKING_DEBOUNCE_SECONDS, snapshot.ASTOR_SELF_STRUCTURE_SNAPSHOT_DEBOUNCE_SECONDS)
        assert delays == ((1, 1, 1, 1) if local else (300, 300, 300, 20))

        from soak_audit import heartbeat
        from soak_queue import drain
        import analysis_cumulative_service as maps
        import emlis_thread_store
        import supabase_client
        from test_emlis_natural_reply_application import _active_application_owner

        async def current(uid, **kwargs):
            assert db.execute("select subscription_tier from public.profiles where id=%s",
                              (uid,)).fetchall() == [("free",)]
            return {"subscription_tier": "free", "items": []}

        adapter = Transport(db, claims)
        hooks.setattr(maps, "read_maps", current)
        hooks.setattr(supabase_client, "sb_post_rpc", adapter.aggregate_rpc)
        hooks.setattr(emlis_thread_store, "sb_post_rpc", adapter.thread_rpc)
        owner = _active_application_owner(hooks, adapter.reply, "paid")
        stop = asyncio.Event()
        next_beat = 0
        renew = time.monotonic() + 15 * 60
        while time.monotonic() < deadline:
            assert adapter.initial is None and adapter.effect is None and not adapter.called
            if time.monotonic() >= renew:
                return 'rotate'
            if not session_alive(db):
                return 'disconnected'
            if time.monotonic() >= next_beat:
                heartbeat(db, stamp, process_id, reason)
                reason = None
                next_beat = time.monotonic() + 3
            try:
                initial = await adapter.process_initial(owner)
                effect = await adapter.process_effect(stop)
            except TakeInterrupted:
                assert adapter.initial is None and adapter.effect is None and not adapter.called
                return 'disconnected'
            processed = drain(db)
            assert type(processed) is int and processed >= 0
            await asyncio.sleep(0 if initial or effect or processed else (0.1 if local else 0.9))
        raise TimeoutError("worker trial expired")


async def run(connect, stamp, local, *, claims=False):
    """Keep one worker identity, deadline and heartbeat across connection changes."""
    assert __debug__ and type(local) is bool
    deadline = time.monotonic() + 75 * 60
    process_id = str(uuid4())
    if claims:
        from claim_session import ClaimPoll
        receipts = ClaimPoll(connect, process_id)
    drops = 0
    reason = None
    while time.monotonic() < deadline:
        args = (connect, stamp, local, deadline, process_id, reason)
        reason = await poll_session(*args, receipts) if claims else await poll_session(*args)
        assert reason in ('rotate', 'disconnected')
        if reason == 'disconnected':
            drops += 1
            assert drops <= 3
            await asyncio.sleep(0.2)
    raise TimeoutError("worker trial expired")
