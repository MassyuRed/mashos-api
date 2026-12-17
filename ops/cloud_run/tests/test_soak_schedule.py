"""A controlled scheduling clock in a disposable, single-session PGlite fixture.

Advance the clock used to calculate a requested deadline, leaving all claim
tokens, leases, queue writes and receipt handling on the ordinary SQL paths.
This does not substitute for elapsed time or independent worker polling.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import runpy
from uuid import uuid4

import pytest

from test_aggregate_jobs import begin, offer, queue
from test_dispatch import seed
from test_recovery_model import model, rows

HERE = Path(__file__).resolve().parent
SQL = (HERE / "aggregate_jobs.sql").read_bytes()
cap_wait = runpy.run_path(str(HERE.parent / "soak_bundle.py"))["cap_wait"]
START = datetime(2026, 12, 17, 2, tzinfo=timezone.utc)
KINDS = ("snapshot", "account", "ranking", "global")
SYSTEM = str(uuid4())


def install(db, *, candidate):
    data = cap_wait(SQL) if candidate else SQL
    body = data.decode().split("create function public.emlis_queue_aggregate(", 1)[1]
    body = body.split("end $$;", 1)[0] + "end $$;"
    # Each fake event is submitted exactly at its requested_at. Simulate only
    # this clock read, never the expiry test on a worker's actual lease.
    assert body.count("due := clock_timestamp()+") == 1
    body = body.replace("due := clock_timestamp()+", "due := item.requested_at+")
    rows(db, "create or replace function public.emlis_queue_aggregate(" + body)
    rows(db, "truncate public.astor_jobs, analysis_history_internal.map_stage_resume, recovery_model.effects")
    owner, _ = seed(db, "plus", only_user=True)
    return owner


def enqueue(db, owner, kind, seconds, delay=300):
    key = str(uuid4())
    now = START + timedelta(seconds=seconds)
    rows(db, """insert into public.emotions(id,user_id,created_at,memo,memo_action,category,
                    emotions,emotion_details) values($1,$2,$3,'synthetic','',array['仕事'],
                    array['平穏'],'[{"type":"平穏","strength":"medium"}]')""",
         key, owner, now.replace(tzinfo=None).isoformat())
    rows(db, "select recovery_model.plan_effects(e,false) from public.emotions e where id=$1", key)
    rows(db, """update recovery_model.effects set available_at=now()+interval '1 day'
                where input_id=$1 and kind<>$2""", key, kind)
    lease = begin(db, key, kind)
    options = dict(delay=delay, timezone="Asia/Tokyo", system_user=SYSTEM)
    assert offer(db, lease, owner, **options)["rows"] == [{"ok": True}]
    assert rows(db, "select state,attempts from recovery_model.effects where input_id=$1 and kind=$2",
                key, kind) == [{"state": "queued", "attempts": 1}]
    result, = rows(db, """select *,extract(epoch from run_after-$1::timestamptz)::int as due
                          from public.astor_jobs""", START.isoformat())
    return result


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("candidate", [False, True], ids=["baseline", "bounded"])
def test_two_minute_inputs_do_not_hide_a_five_minute_deadline(queue, kind, candidate):
    owner = install(queue, candidate=candidate)
    deadlines = []
    for elapsed in range(0, 3601, 120):
        job = enqueue(queue, owner, kind, elapsed)
        deadlines.append(job["due"])
        assert job["status"] == "queued" and job["attempts"] == 0
        assert datetime.fromisoformat(job["payload"]["requested_at"]) == START + timedelta(seconds=elapsed)
    # Leave the consumer paused so an overdue entry remains visible. A
    # continuously polling consumer can first pick up the fixed job at 300s.
    assert deadlines == ([300] * 31 if candidate else list(range(300, 3901, 120)))
    assert (deadlines[-1] <= 3600) is candidate
    assert rows(queue, """select count(*)::int as count from recovery_model.effects
                        where kind=$1 and state='queued' and attempts=1""", kind) == [{"count": 31}]


@pytest.mark.parametrize("attempts,error,trigger,due,expected", [
    (0, None, "emotion_submit", 300, 300),  # still pending
    (0, None, "emotion_submit", 60, 60),    # already due
    (1, None, "emotion_submit", 300, 420),  # retry
    (0, "busy", "emotion_submit", 300, 420),
    (2, "busy", "emotion_submit", 900, 900),
    (0, None, "other", 300, 420),
    (0, None, "other", 900, 900),
])
def test_only_first_attempt_ordinary_refresh_is_capped(queue, attempts, error, trigger, due, expected):
    owner = install(queue, candidate=True)
    enqueue(queue, owner, "account", 0)
    rows(queue, """update public.astor_jobs set attempts=$1,last_error=$2,max_attempts=11,priority=98,
        payload=jsonb_set(payload,'{trigger}',to_jsonb($3::text)),run_after=$4::timestamptz""",
        attempts, error, trigger, (START + timedelta(seconds=due)).isoformat())
    merged = enqueue(queue, owner, "account", 120)
    assert merged["due"] == expected
    assert merged["attempts"] == attempts and merged["max_attempts"] == 11 and merged["priority"] == 98


@pytest.mark.parametrize("state", ["running", "done", "failed"])
def test_running_claim_is_not_reset_and_terminal_jobs_restart(queue, state):
    owner = install(queue, candidate=True)
    enqueue(queue, owner, "snapshot", 0)
    rows(queue, """update public.astor_jobs set status=$1, worker_id='active', attempts=2,
        max_attempts=15,last_error='old',started_at=now(),priority=99""", state)
    merged = enqueue(queue, owner, "snapshot", 120)
    if state == "running":
        assert merged["status"] == "running" and merged["due"] == 300
        assert merged["worker_id"] == "active" and merged["started_at"]
        assert merged["attempts"] == 2 and merged["max_attempts"] == 15
        assert merged["last_error"] == "old" and merged["priority"] == 99
    else:
        assert merged["status"] == "queued" and merged["due"] == 420
        assert merged["worker_id"] is merged["last_error"] is merged["started_at"] is None
        assert merged["attempts"] == 0 and merged["max_attempts"] == 8 and merged["priority"] == 20
        assert enqueue(queue, owner, "snapshot", 240)["due"] == 420


@pytest.mark.parametrize("error,forced", [(None, False), ("analysis_model_provider_busy", False),
                                         ("analysis_model_rate_limited", False), (None, True)])
def test_map_debounce_and_provider_backoff_excluded(queue, error, forced):
    owner = install(queue, candidate=True)
    enqueue(queue, owner, "map", 0)
    rows(queue, """update public.astor_jobs set last_error=$1,
        payload=jsonb_set(payload,'{force}',to_jsonb($2::boolean))""", error, forced)
    previous, = rows(queue, "select * from public.astor_jobs")
    result = enqueue(queue, owner, "map", 120)
    if error or forced:
        assert rows(queue, "select * from public.astor_jobs") == [previous]
    else:
        assert result["due"] == 420


def test_reject_drift_or_reapplication():
    for unexpected in (b"", SQL + SQL, cap_wait(SQL)):
        with pytest.raises(ValueError):
            cap_wait(unexpected)
