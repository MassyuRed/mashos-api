"""Offline stop/restart exercise for the scheduled *report* dispatcher.

Run only via the four disposable PG17 processes. The pinned scheduler,
candidate store, settings checks, time rules and message builder are real.
HTTP storage and provider I/O are replaced. Only the synthetic family is
eligible. The four actual report families remain suppressed by policy.
"""
import asyncio
from collections import Counter
from contextlib import ExitStack
import json
import os
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx
from fastapi import HTTPException

import durable_dispatch as guard
from link_schedule import _load


DAY = "2026-11-01"
LEGACY = ("old_lost", "old_written")
POLICY = ("emotion_daily", "emotion_weekly", "emotion_monthly", "self_structure_monthly")
UNKNOWN = ("missing", "hidden", "different", "ambiguous")
CASES = (*LEGACY, *POLICY, "off", "no_token", "later", "normal", "before", "partial",
         *UNKNOWN, "after", "untouched")
USERS = {name: UUID(f"de000000-0000-4000-8000-{i:012d}") for i, name in enumerate(CASES)}
NAMES = {uid: name for name, uid in USERS.items()}
CLOCK = {"prepare": "03:00", "before": "03:05", "after": "03:10", "verify": "03:15"}


def _seed(conn):
    conn.execute(Path(__file__).with_suffix(".sql").read_text())
    for name, uid in USERS.items():
        conn.execute("insert into trial_push.settings values (%s,%s,%s,'Asia/Tokyo')",
                     (uid, name != "off", "12:15" if name == "later" else "00:00"))
        conn.execute("""insert into trial_push.candidates(user_id,distribution_key,report_family,created_at)
                        values (%s,%s,%s,'2026-10-31T15:00:00Z')""",
                     (uid, DAY, name if name in POLICY else "fixture_eligible"))


def _accept(conn, attempt, request):
    # This transaction does not touch sender state. It can succeed even
    # if the sender never records an acknowledgement or writes its result.
    assert conn.autocommit and conn.info.transaction_status.name == "IDLE"
    return conn.execute("""insert into trial_provider.receipts
        (attempt,user_id,distribution_key,target_hash,message_hash)
        values (%s,%s,%s,%s,%s) returning provider_id""", (attempt, *request.fields())).fetchone()[0]


def _lookup(conn, attempt):
    # Only the simulator sees the underlying receipts. Present different
    # quality evidence to the reconciliation logic, never to the sender.
    rows = conn.execute("""select provider_id,attempt,user_id,distribution_key,target_hash,message_hash,'accepted'
        from trial_provider.receipts where attempt=%s""", (attempt,)).fetchall()
    if not rows:
        return []
    record, = rows
    kind = NAMES[record[2]]
    if kind == "hidden":
        raise TimeoutError
    if kind == "different":
        return [(*record[:4], "0" * 64, *record[5:])]
    if kind == "ambiguous":
        return [record, (uuid4(), *record[1:])]
    return rows


class Transport:
    """Narrow REST adapter. Legacy rows see no protection, including on restart."""

    def __init__(self, conn, phase):
        self.conn, self.phase = conn, phase
        self.ids, self.confirmed = {}, {}
        self.incomplete = False

    async def pending(self, path, *, params, **kw):
        assert path == "/rest/v1/report_distribution_push_candidates"
        assert params["delivered_at"] == "is.null" and params["order"] == "distribution_key.asc,created_at.asc,id.asc"
        rows = self.conn.execute("""select to_jsonb(c) from trial_push.candidates c
            left join trial_push.attempts a using(user_id,distribution_key)
            where c.delivered_at is null and (a.state is null or a.state='prepared')
              and (%s or c.user_id=any(%s))
            order by c.distribution_key,c.created_at,c.id limit %s""",
            (self.phase != "prepare", [USERS[k] for k in LEGACY], int(params["limit"]))).fetchall()
        items = [r for r, in rows]
        self.ids.clear()
        for item in items:
            self.ids.setdefault(UUID(item["user_id"]), []).append(item["id"])
        return httpx.Response(200, json=items)

    async def settings(self, path, *, params, prefer, **kw):
        assert path == "/rest/v1/report_distribution_user_settings" and prefer == "count=exact"
        ids = [UUID(x) for x in json.loads("[" + params["user_id"][4:-1] + "]")]
        assert sorted(self.ids) == ids
        rows = self.conn.execute("""select to_jsonb(s) from trial_push.settings s
            where user_id=any(%s) limit %s""", (ids, int(params["limit"]))).fetchall()
        return httpx.Response(200, json=[row for row, in rows],
            headers={"content-range": f"0-{len(rows)-1}/{len(rows)+int(self.incomplete)}"})

    async def tokens(self, users):
        one, = users
        name = NAMES[UUID(one)]
        assert name not in (*POLICY, "off")
        return {} if name == "no_token" else {one: "offline-" + one}

    async def send(self, *, tokens, title, body, data):
        token, = tokens
        uid = UUID(token.removeprefix("offline-"))
        name = NAMES[uid]
        assert data["bundle_families"] == "fixture_eligible" and data["distribution_key"] == DAY
        request = guard.Request.build(uid, token, title, body, data)
        if name in LEGACY:
            _accept(self.conn, uuid4(), request)
            if self.phase == "prepare" and name == "old_lost":
                raise TimeoutError
        else:
            attempt = guard.prepare(self.conn, request, self.ids[uid])
            assert attempt is not None
            if self.phase == "before" and name == "before":
                os._exit(81)  # Durable preparation only. No send permission yet.
            assert guard.begin_send(self.conn, request, attempt)
            assert not guard.begin_send(self.conn, request, attempt)  # stale second scan
            if name == "missing":
                raise TimeoutError  # The same uncertainty even with no receipt at all.
            proof = _accept(self.conn, attempt, request)
            if self.phase == "after" and name == "after":
                os._exit(82)  # Provider commit, no response to scheduler.
            if name in UNKNOWN:
                raise TimeoutError
            self.confirmed[uid] = (attempt, proof)
        return {"status": "sent", "success": 1, "failure": 0}

    async def save(self, path, *, json, **kw):
        assert path == "/rest/v1/report_distribution_push_deliveries?on_conflict=user_id,distribution_key"
        uid, day = UUID(json["user_id"]), json["distribution_key"]
        status = json["payload_json"]["send_status"]
        attempt = self.confirmed[uid][0] if status == "sent" and NAMES[uid] not in LEGACY else None
        if NAMES[uid] in LEGACY:
            # Legacy delivery rows merge. A single row can mask two acceptances.
            self.conn.execute("""insert into trial_push.deliveries values (%s,%s,%s,null)
                on conflict (user_id,distribution_key) do update set send_status=excluded.send_status""",
                (uid, day, status))
        else:
            self.conn.execute("insert into trial_push.deliveries values (%s,%s,%s,%s)", (uid, day, status, attempt))
        return httpx.Response(201, json=[json])

    async def mark(self, path, *, params, json, **kw):
        assert path == "/rest/v1/report_distribution_push_candidates" and params["delivered_at"] == "is.null"
        uid, day = UUID(params["user_id"][3:]), params["distribution_key"][3:]
        if ((self.phase == "prepare" and NAMES[uid] == "old_written")
                or (self.phase == "after" and NAMES[uid] == "partial")):
            raise TimeoutError  # Persisted delivery, missing candidate PATCH.
        with self.conn.transaction():
            assert self.conn.execute("""update trial_push.candidates set delivered_at=%s
                where user_id=%s and distribution_key=%s and delivered_at is null""",
                (json["delivered_at"], uid, day)).rowcount == len(self.ids[uid])
            if uid in self.confirmed:
                attempt, proof = self.confirmed[uid]
                assert self.conn.execute("""update trial_push.attempts set state='accepted',provider_id=%s
                    where attempt=%s and state='sending'""", (proof, attempt)).rowcount == 1
        return httpx.Response(204)

    def tick(self, reports):
        import report_distribution_push_store as store
        import report_distribution_settings_store as preferences
        assert reports.ReportDistributionPushStore is store.ReportDistributionPushStore
        assert reports.ReportDistributionSettingsStore is preferences.ReportDistributionSettingsStore
        assert reports.REPORT_DISTRIBUTION_PUSH_DISABLED_FAMILIES == set(POLICY)
        body = reports.ReportDistributionPushBatchRequest(
            limit=300, dry_run=False, now_iso=f"{DAY}T{CLOCK[self.phase]}:00Z")
        with ExitStack() as stack:
            for module, adapters in (
                (store, dict(sb_get=self.pending, sb_post=self.save, sb_patch=self.mark, ensure_supabase_config=lambda: None)),
                (preferences, dict(sb_get=self.settings, ensure_supabase_config=lambda: None)),
                (reports, dict(_fetch_push_tokens_for_users=self.tokens, _send_fcm_push=self.send)),
                (reports.logger, dict(disabled=True)),
            ):
                stack.enter_context(patch.multiple(module, **adapters))
            result = asyncio.run(reports.run_report_distribution_push_once(body=body))
            return result.processed, result.sent, result.skipped, result.errors


def _state(conn, stage):
    """Assert exact effects after each real process exit, before any repair."""
    before = stage in ("before", "after", "repaired", "done")
    after = stage in ("after", "repaired", "done")
    repaired = stage in ("repaired", "done")
    sent = Counter({k: 1 + int(before) for k in LEGACY})
    done = {k: "sent" for k in LEGACY} if before else {}
    attempts = {}
    if before:
        done.update(dict.fromkeys(POLICY, "suppressed_policy"))
        done.update(off="suppressed_disabled", no_token="skipped_no_recipient", normal="sent")
        sent.update(["normal"])
        attempts.update(normal="accepted", before="prepared")
    if after:
        done.update(before="sent")
        sent.update(["before", "partial", "hidden", "different", "ambiguous", "after"])
        attempts.update(before="accepted", partial="sending", after="sending")
        attempts.update(dict.fromkeys(UNKNOWN, "sending"))
    if repaired:
        done.update(partial="sent", after="sent")
        attempts.update(partial="accepted", after="accepted")
        attempts.update(dict.fromkeys(UNKNOWN, "hold"))
    if stage == "done":
        done.update(untouched="sent", later="sent")
        sent.update(["untouched", "later"])
        attempts.update(untouched="accepted", later="accepted")
    deliveries = done.copy()
    if not before:
        deliveries.update(old_written="sent")
    if stage == "after":
        deliveries.update(partial="sent")
    assert Counter(NAMES[u] for u, in conn.execute("select user_id from trial_provider.receipts")) == sent
    assert {NAMES[u]: s for u, s in conn.execute(
        "select user_id,state from trial_push.attempts")} == attempts
    assert {NAMES[u]: s for u, s in conn.execute(
        "select user_id,send_status from trial_push.deliveries")} == deliveries
    assert {NAMES[u]: flag for u, flag in conn.execute(
        "select user_id,delivered_at is not null from trial_push.candidates")} == {k: k in done for k in CASES}
    assert not conn.execute("""select 1 from trial_push.attempts a
        left join trial_provider.receipts r using (attempt,user_id,distribution_key,target_hash,message_hash)
        left join trial_push.deliveries d using (attempt,user_id,distribution_key)
        where a.state='accepted' and (r.provider_id is distinct from a.provider_id or d.send_status is distinct from 'sent')
           or a.state='hold' and d.user_id is not null""").fetchone()


def run(conn, phase):
    if (not __debug__ or phase not in CLOCK or not conn.autocommit or conn.info.server_version // 10000 != 17
            or conn.info.dbname != "emlis_disposable_push"):
        raise RuntimeError("expected an isolated PG17 push phase")
    if phase == "prepare":
        _seed(conn)
    guard.guard(conn)
    transport = Transport(conn, phase)
    reports = _load("push", "api_cron_distribution")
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
        assert transport.tick(reports) == (2, 0, 0, 2)
        _state(conn, "prepare")
    elif phase in ("before", "after"):
        _state(conn, "prepare" if phase == "before" else "before")
        transport.tick(reports)
        raise AssertionError("expected stop point was not reached")
    else:
        _state(conn, "after")
        # Repeated scans must already exclude uncertain requests *before*
        # looking for proof. Only newly due and untouched bundles may run.
        visible = conn.execute("""select c.user_id from trial_push.candidates c
            left join trial_push.attempts a using (user_id,distribution_key)
            where c.delivered_at is null and (a.state is null or a.state='prepared')""")
        assert {NAMES[u] for u, in visible} == {"later", "untouched"}
        guard.reconcile(conn, lambda attempt: _lookup(conn, attempt))
        _state(conn, "repaired")
        assert transport.tick(reports) == (2, 2, 0, 0)
        _state(conn, "done")
        guard.reconcile(conn, lambda attempt: _lookup(conn, attempt))
        assert transport.tick(reports) == (0, 0, 0, 0)
        _state(conn, "done")
