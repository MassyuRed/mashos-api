"""Isolated scheduled report exercise. A reservation is not a send permit.

Only the staged candidate and the fake provider are used. Real FCM has no
trusted lookup matching this simulator. Unknown outcomes stay quarantined.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch
from uuid import UUID

import httpx
from fastapi import HTTPException
from psycopg.types.json import Jsonb

import cron_candidate
import durable_dispatch as guard
import durable_push as base
from durable_push import DAY, NAMES, POLICY, UNKNOWN, USERS


STAGE = "8279ea4c2f67447af84ddf9dbb31c7586c9ad5efc1cb4249b0b35002f6453e7f"
INITIAL = (*POLICY, "off", "no_token", "normal", "after", *UNKNOWN)
# Reuse the previous fixture identities. "partial" now opts out between
# reservation and authorization. "before" is the abandoned reservation.
PENDING = ("before", "partial", "later")


def _seed(conn, cases):
    for name in cases:
        uid = USERS[name]
        conn.execute("insert into trial_push.settings values (%s,%s,%s,'Asia/Tokyo')",
                     (uid, name != "off", "12:15" if name == "later" else "00:00"))
        if name != "no_token":
            conn.execute("insert into trial_push.targets values(%s,%s)",
                         (uid, guard._digest("offline-" + str(uid))))
        conn.execute("""insert into trial_push.candidates(user_id,distribution_key,report_family,created_at)
                     values (%s,%s,%s,'2026-10-31T15:00:00Z')""",
                     (uid, DAY, name if name in POLICY else "fixture_eligible"))


def _begin(conn, request, attempt):
    return conn.execute("select trial_push.emlis_report_begin(%s,%s)",
                        (Jsonb(request), attempt)).fetchone()[0]


def _finish(conn, request, attempt, proof):
    return conn.execute("select trial_push.emlis_report_finish(%s,%s,%s)",
                        (Jsonb(request), attempt, proof)).fetchone()[0]


def _reconcile(conn):
    for attempt, request in conn.execute("""select attempt,request from trial_push.attempts
            where state in ('sending','hold')""").fetchall():
        try:
            records = base._lookup(conn, attempt)
        except TimeoutError:
            records = []
        expected = (attempt, UUID(request["user_id"]), request["distribution_key"],
                    request["target_hash"], request["message_hash"], "accepted")
        if (len(records) == 1 and records[0][1:] == expected
                and _finish(conn, request, attempt, records[0][0])):
            continue
        conn.execute("""update trial_push.attempts set state='hold'
                     where attempt=%s and state='sending'""", (attempt,))


def _race(conn, open_same, request, old, current):
    # Two independent PostgreSQL sessions compete for the same fresh permit.
    # A delayed owner cannot begin even before the new permit is consumed.
    assert old and old != current and not _begin(conn, request, old)
    assert not _begin(conn, dict(request, message_hash="0" * 64), current)
    assert not _begin(conn, dict(request, target_hash="0" * 64), current)
    for change in (
        "update trial_push.targets set target_hash='replacement' where user_id=%s",
        "update trial_push.settings set delivery_time_local='23:59' where user_id=%s",
        "update trial_push.settings set timezone_name='UTC' where user_id=%s",
        "update trial_push.candidates set report_family='emotion_daily' where user_id=%s",
        "update trial_push.candidates set delivered_at=clock_timestamp() where user_id=%s",
    ):
        with conn.transaction(force_rollback=True):
            assert conn.execute(change, (UUID(request["user_id"]),)).rowcount == 1
            assert not _begin(conn, request, current)
    barrier = Barrier(2, timeout=8)

    def start(db):
        barrier.wait()
        return _begin(db, request, current)

    with open_same() as other, ThreadPoolExecutor(max_workers=2) as pool:
        assert other.info.backend_pid != conn.info.backend_pid
        winners = list(pool.map(start, (conn, other)))
        assert sorted(winners) == [False, True]
        assert not _begin(other, request, old) and not _begin(conn, request, current)
    return True


class PreparedStop(BaseException):
    """Return to the outer process supervisor with no provider permission."""


class Transport(base.Transport):
    def __init__(self, conn, step, open_same):
        # The original 'prepare' scans only the two legacy examples.
        super().__init__(conn, {"prepare": "before", "primary": "before",
                               "standby": "after", "verify": "verify"}[step])
        self.step, self.open_same = step, open_same
        self.old = None
        self.raced = self.denied = False
        self.permits = {}

    async def rpc(self, fn, payload, *, timeout):
        r = payload["p_request"]
        uid = UUID(r["user_id"])
        name = NAMES[uid]
        if fn == "emlis_report_prepare":
            k = self.conn.execute("select trial_push.emlis_report_prepare(%s)", (Jsonb(r),)).fetchone()[0]
            if self.step == "primary" and name == "before" and k:
                raise PreparedStop
            if self.step == "standby" and name == "partial" and k:
                # An opt-out commits after settings were read but before I/O.
                with self.open_same() as db:
                    assert db.execute("""update trial_push.settings set notification_enabled=false
                                      where user_id=%s""", (uid,)).rowcount == 1
            return httpx.Response(200, json=str(k) if k else False)
        k = UUID(payload["p_attempt"])
        if fn == "emlis_report_begin":
            if self.step == "standby" and name == "before":
                ok = _race(self.conn, self.open_same, r, self.old, k)
                self.raced = True
            else:
                ok = _begin(self.conn, r, k)
            if ok:
                self.permits[uid] = (k, r)
            elif name == "partial":
                self.denied = True
            return httpx.Response(200, json=ok)
        assert fn == "emlis_report_finish"
        return httpx.Response(200, json=_finish(self.conn, r, k, UUID(payload["p_proof"])))

    async def send(self, *, tokens, title, body, data):
        token, = tokens
        uid = UUID(token.removeprefix("offline-"))
        k, reserved = self.permits.pop(uid)
        request = guard.Request.build(uid, token, title, body, data)
        assert data["bundle_families"] == "fixture_eligible" and request.day == DAY
        assert (request.target_hash, request.message_hash) == (reserved["target_hash"], reserved["message_hash"])
        if NAMES[uid] == "missing":
            raise TimeoutError
        proof = base._accept(self.conn, k, request)
        if NAMES[uid] in (*UNKNOWN, "after"):
            raise TimeoutError
        return {"status": "sent", "success": 1, "failure": 0, "provider_id": str(proof)}

    async def save(self, path, *, json, **kw):
        assert json["payload_json"]["send_status"] in (
            "suppressed_policy", "suppressed_disabled", "skipped_no_recipient")
        return await super().save(path, json=json, **kw)

    async def mark(self, path, *, params, json, **kw):
        with self.conn.transaction():
            response = await super().mark(path, params=params, json=json, **kw)
            self.conn.execute("""update trial_push.attempts set state='cancelled'
                where user_id=%s and distribution_key=%s and state='prepared'""",
                (UUID(params["user_id"][3:]), params["distribution_key"][3:]))
            return response

    def tick(self, reports):
        import supabase_client
        tick = f"{DAY}T{base.CLOCK[self.phase]}:00Z"
        self.conn.execute("""insert into trial_push.fixture_clock values(true,%s)
            on conflict(id) do update set tick=excluded.tick""", (tick,))
        with patch.object(supabase_client, "sb_post_rpc", self.rpc):
            return super().tick(reports)


def _state(conn, step):
    started, resumed, done = step != "prepare", step in ("standby", "verify"), step == "verify"
    receipts = ["normal", "after", *[x for x in UNKNOWN if x != "missing"]]
    attempts = {"normal": "accepted", "after": "accepted" if resumed else "sending",
                **dict.fromkeys(UNKNOWN, "hold" if resumed else "sending")}
    deliveries = {**dict.fromkeys(POLICY, "suppressed_policy"), "off": "suppressed_disabled",
                  "no_token": "skipped_no_recipient", "normal": "sent"}
    if started:
        attempts["before"] = "prepared"
    if resumed:
        receipts.append("before")
        attempts.update(before="accepted", partial="prepared")
        deliveries.update(before="sent", after="sent")
    if done:
        receipts.append("later")
        deliveries.update(later="sent", partial="suppressed_disabled")
        attempts.update(later="accepted", partial="cancelled")
    assert Counter(NAMES[u] for u, in conn.execute("select user_id from trial_provider.receipts")) == Counter(receipts)
    assert {NAMES[u]: s for u, s in conn.execute("select user_id,state from trial_push.attempts")} == attempts
    assert {NAMES[u]: s for u, s in conn.execute("select user_id,send_status from trial_push.deliveries")} == deliveries
    assert {NAMES[u]: d for u, d in conn.execute(
        "select user_id,delivered_at is not null from trial_push.candidates")} == {
            k: k in deliveries for k in (*INITIAL, *PENDING)}
    assert not conn.execute("""select 1 from trial_push.attempts a
        left join trial_provider.receipts r using(attempt,user_id,distribution_key)
        left join trial_push.deliveries d using(attempt,user_id,distribution_key)
        where a.state='accepted' and (r.provider_id is distinct from a.provider_id
           or d.send_status is distinct from 'sent' or r.target_hash is distinct from a.request->>'target_hash'
           or r.message_hash is distinct from a.request->>'message_hash')""").fetchone()


def run(conn, phase, *, open_same):
    if (not __debug__ or phase not in ("prepare","primary","standby","verify")
            or conn.info.dbname != "emlis_disposable_report" or not conn.autocommit
            or conn.info.server_version // 10000 != 17):
        raise RuntimeError("isolated report fixture required")
    conn.execute("set time zone 'UTC'")
    if phase == "prepare":
        conn.execute(Path(__file__).with_suffix(".sql").read_text())
        _seed(conn, INITIAL)
    assert conn.execute("""select current_database(),
        obj_description(to_regnamespace('trial_push'),'pg_namespace')""").fetchone() == (
            "emlis_disposable_report", "offline report takeover 1")
    with patch.dict(cron_candidate.DIGESTS, push=STAGE):
        reports = base._load("push", "api_cron_distribution")
    transport = Transport(conn, phase, open_same)
    if phase == "prepare":
        transport.incomplete = True
        try:
            transport.tick(reports)
        except HTTPException as exc:
            assert exc.status_code == 503
        else:
            raise AssertionError("incomplete settings accepted")
        assert not conn.execute("""select 1 from trial_provider.receipts union all
            select 1 from trial_push.deliveries union all select 1 from trial_push.attempts""").fetchone()
        transport.incomplete = False
        assert transport.tick(reports) == (12, 1, 6, 5)
        _seed(conn, PENDING)
    elif phase == "primary":
        _state(conn, "prepare")
        try:
            transport.tick(reports)
        except PreparedStop:
            pass
        else:
            raise AssertionError("reservation not reached")
    elif phase == "standby":
        _state(conn, "primary")
        transport.old, = conn.execute("""select attempt from trial_push.attempts
            where state='prepared'""").fetchone()
        conn.execute("""select pg_sleep(greatest(0, extract(epoch from expires_at - clock_timestamp())))
                      from trial_push.attempts where attempt=%s""", (transport.old,))
        _reconcile(conn)
        assert transport.tick(reports) == (3, 1, 1, 1)
        assert transport.raced and transport.denied
    else:
        _state(conn, "standby")
        assert transport.tick(reports) == (2, 1, 1, 0)
        _state(conn, phase)
        _reconcile(conn)
        assert transport.tick(reports) == (0, 0, 0, 0)
    assert not transport.permits
    _state(conn, phase)
