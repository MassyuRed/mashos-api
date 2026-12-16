"""Offline schedule checks. A reproduced hazard is NOT a safe-to-release result.

Use the same synthetic owner and JST distribution day across two independent
processes. Rollover enqueues snapshots. It does not send the four retired
report families. We seed stale candidates separately to exercise that policy.
"""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

USER = "00000000-0000-4000-8000-000000000901"
DAY = "2026-11-01"
SCOPES = ("emotion_daily:2026-10-31", "emotion_weekly:2026-11-01", "emotion_monthly:2026-10")
FAMILIES = tuple(s.split(":")[0] for s in SCOPES) + ("self_structure_monthly",)


def reply(rows):
    return SimpleNamespace(status_code=200, json=lambda: rows, headers={"content-range": "0-0/1"})


async def _daily(app):
    import api_analysis_reports as reports
    import astor_job_queue as queue

    # Exercise actual queue coalescing, including its terminal-row PATCH.
    jobs = {}
    omitted = True

    async def active(path, **kw):
        assert path == "/rest/v1/" + app.ACTIVE_USERS_TABLE
        return reply([{"user_id": USER}] * 2)

    async def patch(path, *, params, json, **kw):
        assert path == "/rest/v1/astor_jobs"
        key = params["job_key"].removeprefix("eq.")
        target = jobs.get(key)
        match = params["status"]
        if not target:
            return reply([])
        terminal = target["status"] in ("done", "failed")
        if match == "eq." + target["status"] or (terminal and match == 'in.("done","failed")'):
            target.update(json)
            return reply([target.copy()])
        return reply([])

    async def insert(path, *, params, json, **kw):
        nonlocal omitted
        assert path == "/rest/v1/astor_jobs" and params == {"on_conflict": "job_key"}
        assert json["user_id"] == USER and json["payload"]["distribution_key"] == DAY
        scope = json["payload"]["scope"]
        assert json["job_key"] == "snapshot_generate_v1:" + USER + ":" + scope
        if omitted and scope == SCOPES[1]:
            omitted = False
            raise TimeoutError("synthetic failure before insert")
        jobs.setdefault(json["job_key"], {"status": "queued"}).update(json)
        return reply([])

    app._sb_get = active
    queue.ensure_supabase_config = lambda: None
    queue.sb_patch, queue.sb_post = patch, insert
    app.enqueue_job = queue.enqueue_job
    first = await app._run_rollover_once()
    assert first["active_users"] == 1 and first["rollover"]["distribution_key"] == DAY
    assert [e["scope"] for e in first["errors"]] == [SCOPES[1]] and len(jobs) == 2
    assert first["self_structure_monthly"]["captured"] == 1
    # Starting from the same two rows, check selective repair, then contrast
    # with a full rerun. The failed INSERT is known not to have taken effect.
    daily_key = "snapshot_generate_v1:" + USER + ":" + SCOPES[0]
    jobs[daily_key]["status"] = "done"
    saved = deepcopy(jobs)
    missing, = first["errors"]
    await app._enqueue_rollover_snapshot_job(
        user_id=missing["user_id"], scope=missing["scope"],
        requested_at=first["requested_at"], distribution_key=first["rollover"]["distribution_key"])
    assert {j["payload"]["scope"] for j in jobs.values()} == set(SCOPES)
    assert len(jobs) == 3 and all(jobs[key] == value for key, value in saved.items())
    jobs = saved
    second = await app._run_rollover_once()
    assert not second["errors"] and len(jobs) == 3
    assert {j["payload"]["scope"] for j in jobs.values()} == set(SCOPES)
    assert jobs[daily_key]["status"] == "queued"

    # Check the same date independently against the real daily metric functions.
    target = reports._build_analysis_target_period("daily", datetime(2026, 10, 31, 15, tzinfo=timezone.utc))
    assert target.period_start_iso == "2026-10-30T15:00:00.000Z"
    assert target.period_end_iso == "2026-10-31T14:59:59.999Z"
    diary = dict(id="entry-1", user_id=USER, created_at=target.period_end_iso, is_secret=False,
                 memo="明日の発表が心配だが、練習できてうれしかった。", memo_action="原稿を読み直した。",
                 emotions=["不安", "喜び"], category=["仕事"], emotion_strength_avg=2,
                 emotion_details=[dict(type="不安", strength="weak"), dict(type="喜び", strength="strong")])

    async def diary_get(path, *, params):
        assert path == "/rest/v1/emotions"
        assert ("user_id", "eq." + USER) in params and ("is_secret", "eq.false") in params
        assert ("created_at", "gte." + target.period_start_iso) in params
        assert ("created_at", "lte." + target.period_end_iso) in params
        return reply([diary] if dict(params)["offset"] == "0" else [])

    reports._sb_get = diary_get
    rows = await reports._fetch_emotion_rows(USER, target.period_start_iso, target.period_end_iso)
    assert rows == [diary]
    metrics = reports._build_daily_metrics(rows)
    assert metrics["totalAll"] == 4 and metrics["sharePct"]["joy"] == 75
    assert metrics["sharePct"]["anxiety"] == 25
    return False, {"missing_first": 1, "queued_after_retry": len(jobs),
                   "completed_requeued": 1, "weighted_total": metrics["totalAll"]}


async def _push(app):
    import api_cron_distribution as push
    import report_distribution_settings_store as settings
    import report_distribution_push_store as store

    deliveries, sends, pending = [], [], []
    gate = asyncio.Event()
    parallel = lose_ack = False
    readers = 0

    def seed(families):
        assert not pending
        sends.clear()
        deliveries.clear()
        pending.extend(dict(user_id=USER, distribution_key=DAY, report_family=family,
                            created_at="2026-10-31T15:01:00Z") for family in families)

    async def preferences(*args, **kw):
        return reply([dict(user_id=USER, notification_enabled=True,
                           timezone_name="Asia/Tokyo", delivery_time_local="08:00")])

    async def read(path, *, params, **kw):
        nonlocal readers
        assert path.endswith("/report_distribution_push_candidates") and params["delivered_at"] == "is.null"
        snapshot = list(pending)
        if parallel:
            readers += 1
            if readers == 2:
                gate.set()
            await asyncio.wait_for(gate.wait(), timeout=3)
        return reply(snapshot)

    async def receipt(path, *, json, **kw):
        assert "/report_distribution_push_deliveries?" in path
        assert json["user_id"] == USER and json["distribution_key"] == DAY
        deliveries.append(json["payload_json"]["send_status"])
        return reply([json])

    async def mark(path, *, params, **kw):
        nonlocal lose_ack
        assert path.endswith("/report_distribution_push_candidates")
        assert params == {"user_id": "eq." + USER, "distribution_key": "eq." + DAY,
                          "delivered_at": "is.null"}
        if lose_ack:
            lose_ack = False
            raise TimeoutError("synthetic failure before marking candidates")
        pending.clear()
        return reply([])

    async def tokens(users):
        assert users == [USER]
        return {USER: "test-device"}

    async def send(**kw):
        assert kw["tokens"] == ["test-device"]
        sends.append(True)
        return {"status": "sent"}

    settings.ensure_supabase_config = lambda: None
    settings.sb_get = preferences
    store.ensure_supabase_config = lambda: None
    store.sb_get, store.sb_post, store.sb_patch = read, receipt, mark
    push._fetch_push_tokens_for_users, push._send_fcm_push = tokens, send

    async def tick(hour=8, minute=0):
        now = f"{DAY}T{hour:02}:{minute:02}:00+09:00"
        body = app.ReportDistributionPushBatchRequest(limit=300, now_iso=now, dry_run=False)
        return await app.run_report_distribution_push_once(body=body)

    seed(FAMILIES)
    assert (await tick()).skipped == 1
    assert not sends and not pending and deliveries == ["suppressed_policy"]
    assert (await tick()).processed == 0

    # Hypothetical eligible family only. No actual report family is enabled here.
    seed(["fixture_eligible"])
    assert (await tick(7, 59)).skipped == 1 and pending and not sends
    assert (await tick()).sent == 1 and len(sends) == 1
    assert (await tick(8, 5)).processed == 0 and len(sends) == 1
    seed(["fixture_eligible"])
    lose_ack = True
    assert (await tick()).errors == 1 and len(sends) == 1 and pending and deliveries[-1] == "sent"
    assert (await tick(8, 5)).sent == 1 and len(sends) == 2
    seed(["fixture_eligible"])
    parallel = True
    both = await asyncio.gather(tick(), tick())
    assert [x.sent for x in both] == [1, 1] and len(sends) == 2
    return False, {"retired_sends": 0, "normal_sends": 1, "receipt_gap_sends": 2,
                   "overlapping_sends": len(sends)}


def _child(role, source):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import cron_candidate as candidate
    import cron_entry as runner

    def fixture():
        # Keep the pinned store methods. Only the transport is synthetic.
        candidate._push = lambda _: None
        return candidate._isolated(role, source, "ok")

    # Select the adapter before entry resolves it.
    runner._push, runner._daily = _push, _daily
    return runner.entry([role], load_fixture=fixture)


@pytest.mark.parametrize("role,expected", [
    ("daily", dict(missing_first=1, queued_after_retry=3, completed_requeued=1, weighted_total=4)),
    ("push", dict(retired_sends=0, normal_sends=1, receipt_gap_sends=2, overlapping_sends=2)),
])
def test_characterize_schedule_replay_risks(role, expected):
    folder = os.environ.get("EMLIS_CRON_CONTEXTS")
    if not folder:
        pytest.skip("Supply the release-pinned daily and push stages")
    result = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), role,
                             str(Path(folder).resolve() / role)],
                            capture_output=True, text=True, timeout=75, env={"PATH": os.defpath, "HOME": str(Path.home())})
    assert result.returncode == 0 and result.stderr == ""
    assert json.loads(result.stdout) == {"outcome": "complete", **expected}


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("daily", "push") or not __debug__:
        raise SystemExit(64)
    raise SystemExit(_child(*sys.argv[1:]))
