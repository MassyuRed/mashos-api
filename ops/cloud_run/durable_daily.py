"""PostgreSQL 17 rehearsal with one process per phase, using synthetic inputs only.

The daily stage schedules three period scopes. The worker stage computes both
versions of each snapshot. Only storage and external calls are adapted. The
transaction that links the two snapshots, successor and completion marker is
experimental. A second schema models separate commits between those calls.
"""
import asyncio
from datetime import datetime
from hashlib import sha256
from importlib import import_module
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[2]
OWNER = "00000000-0000-4000-8000-000000000701"
OTHER = "00000000-0000-4000-8000-000000000702"
DAY, WEEK, MONTH = "emotion_daily:2026-10-31", "emotion_weekly:2026-11-01", "emotion_monthly:2026-10"
STAMP = "2026-10-31T15:00:00Z"  # Sunday and the first day of a month in Tokyo
# Public weights, public input count. The only private input adds anger 3.
EXPECTED = {
    DAY: ((3, 0, 1, 0, 2), 2),
    WEEK: ((3, 2, 1, 1, 2), 4),
    MONTH: ((3, 2, 1, 1, 5), 5),
}
PINS = {
    "daily": {"app": "3e27b253cc09dde2af1366afb20b1e0a46623c9544a3f87883ec5b1e8f532ee7",
              "api_analysis_reports": "e2546318e4613ae5decba5ace2235ea2fb41795953ea8975e19c7c39ffa75beb"},
    "worker": {"astor_material_snapshots": "db9caaf43925192858daa320cd7e4786c5368ce7e3dee18cf6fd4b69590cfb29"},
}


def _stage(role):
    stages = Path(os.environ.get("EMLIS_CRON_CONTEXTS") or ROOT / "stages")
    source = (stages / role / "ai/services/ai_inference").resolve()
    for name, expected in PINS[role].items():
        assert sha256((source / (name + ".py")).read_bytes()).hexdigest() == expected
    sys.path.insert(0, str(source))
    module = import_module(next(iter(PINS[role])))
    assert all(Path(sys.modules[n].__file__).resolve().parent == source for n in PINS[role])
    return module


def _inputs():
    # UTC. Include first and last instants, another owner, the next day,
    # a private record, a self-insight without strength and one before day 1.
    data = [
        ("10-03T14:59:59.999", "昔の担当を思い出した。", "記録を読んだ。", [("悲しみ", "strong")]),
        ("10-03T15:00:00.000", "準備は整ったと思う。", "日程表を作った。", [("平穏", "strong")]),
        ("10-24T15:00:00.000", "担当が変わって残念だった。", "変更を記録した。", [("悲しみ", "medium")]),
        ("10-30T14:59:59.999", "期限変更に少し腹が立った。", "予定を直した。", [("怒り", "weak")]),
        ("10-30T15:00:00.000", "確認できてほっとした。", "予定を確認した。", [("平穏", "medium")]),
        ("10-31T01:00:00.000", "自分の意見が通らず腹が立った。", "席を外した。", [("怒り", "strong")]),
        ("10-31T02:00:00.000", "私は朝に考えをまとめやすい。", "朝の時間を確保した。", [("自己理解", None)]),
        ("10-31T03:00:00.000", "次の会議が気がかりだ。", "議題を読んだ。", [("不安", "strong")]),
        ("10-31T14:59:59.999", "発表は不安だが準備できて嬉しい。", "練習した。", [("喜び", "strong"), ("不安", "weak")]),
        ("10-31T15:00:00.000", "発表が終わり嬉しい。", "報告した。", [("喜び", "strong")]),
    ]
    for index, (stamp, thought, act, values) in enumerate(data, 1):
        details = [dict(type=name, strength=level) if level else dict(type=name) for name, level in values]
        weights = [{"strong": 3, "medium": 2, "weak": 1}[v] for _, v in values if v]
        yield dict(id=f"00000000-0000-4000-8000-{index:012}", user_id=OTHER if index == 8 else OWNER,
                   created_at="2026-" + stamp + "Z", is_secret=index == 6, memo=thought, memo_action=act,
                   category=["仕事"], emotion_details=details, emotions=[d["type"] for d in details],
                   emotion_strength_avg=sum(weights) / len(weights) if weights else None)


async def _prepare(conn):
    app = _stage("daily")
    conn.execute("""
        create schema rehearsal;
        create schema separated;
        create table rehearsal.inputs (id uuid primary key, owner_id uuid not null,
            stamp timestamptz not null, data jsonb not null);
        create table periods (scope text primary key, task jsonb not null,
            done_hash text);
        create table snapshots (scope text references periods,
            variant text check(variant in ('internal','public')), data jsonb not null,
            id uuid default gen_random_uuid() unique not null, primary key(scope,variant));
        create table successors (scope text primary key references periods,
            task jsonb not null);
    """)
    with conn.cursor() as cur:
        cur.executemany("insert into rehearsal.inputs values (%s,%s,%s,%s)",
                        [(r["id"], r["user_id"], r["created_at"], Jsonb(r)) for r in _inputs()])

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(STAMP).astimezone(tz)

    async def active(path, **kwargs):
        assert path == "/rest/v1/" + app.ACTIVE_USERS_TABLE
        return SimpleNamespace(status_code=200, json=lambda: [{"user_id": OWNER}])

    async def reserve(**task):
        scope = task["payload"]["scope"]
        assert task["job_key"] == f"snapshot_generate_v1:{OWNER}:{scope}" and scope in EXPECTED
        assert task["payload"]["distribution_key"] == "2026-11-01"
        conn.execute("insert into periods(scope,task) values(%s,%s)", (scope, Jsonb(task)))

    async def no_map():
        # Monthly map capture is independent of the three snapshot jobs.
        return {"due": True, "status": "ok", "captured": 0}

    with patch.multiple(app, datetime=Clock, _sb_get=active, enqueue_job=reserve,
                        _trigger_self_structure_monthly_rollover=no_map):
        summary = await app._run_rollover_once()
    assert not summary["errors"] and summary["enqueued"] == {"daily": 1, "weekly": 1, "monthly": 1}

    # One identical day also runs with the existing per-call commit boundaries.
    conn.execute("""
        create table separated.periods (like periods including all);
        create table separated.snapshots (like snapshots including all);
        create table separated.successors (like successors including all);
    """)
    conn.execute("insert into separated.periods select * from periods where scope=%s", (DAY,))


def _check(scope, variant, payload):
    expected, count = EXPECTED[scope]
    totals = dict(zip(("joy", "sadness", "anxiety", "anger", "calm"), expected))
    if variant == "internal":
        totals["anger"] += 3
    assert payload["summary"] == dict(emotions_public=count, emotions_secret=1, emotions_total=count + 1)
    views = payload["views"]
    assert views["metrics"]["totals"] == totals and views["metrics"]["totalAll"] == sum(totals.values())
    if scope == DAY:
        assert views["movement"]["totalYesterday"] == 1
    elif scope == WEEK:
        assert len(views["days"]) == 7 and views["days"][0]["sadness"] == 2
    else:
        assert len(views["weeks"]) == 4 and views["weeks"][0]["calm"] == 3
    assert all(r["memo"] not in str(payload) and r["memo_action"] not in str(payload) for r in _inputs())


def _fingerprint(conn, scope):
    rows = conn.execute("select id::text,variant,data from snapshots where scope=%s order by variant",
                        (scope,)).fetchall()
    assert [row[1] for row in rows] == ["internal", "public"]
    for _, variant, data in rows:
        _check(scope, variant, data["payload"])
    successor, = conn.execute("select task from successors where scope=%s", (scope,)).fetchone()
    assert successor["payload"]["snapshot_id"] == rows[1][0]
    assert successor["payload"]["source_hash"] == rows[1][2]["source_hash"]
    return sha256(json.dumps([rows, successor], sort_keys=True).encode()).hexdigest()


async def _compute(conn, worker, scope, *, replay=False, separated=False, stop=False):
    """Keep the actual filtering, hashing, latest-version check and both inserts."""
    task, done = conn.execute("select task,done_hash from periods where scope=%s for update",
                              (scope,)).fetchone()
    assert (done is not None) == replay
    if separated:
        assert scope == DAY and conn.execute("select current_schema()").fetchone() == ("separated",)
    checked = []
    successor = []
    path = "/rest/v1/material_snapshots"

    async def get(url, *, params, **kwargs):
        p = dict(params)
        assert p["user_id"] == "eq." + OWNER
        if url == "/rest/v1/emotions":
            start, end = [v for k, v in params if k == "created_at"]
            assert start.startswith("gte.") and end.startswith("lte.") and kwargs["strict"]
            return [data for data, in conn.execute("""
                select data - 'user_id' from rehearsal.inputs
                where owner_id=%s and stamp between %s and %s order by stamp,id limit %s offset %s""",
                (OWNER, start[4:], end[4:], int(p["limit"]), int(p["offset"])))]
        assert url == path and p["scope"] == "eq." + scope
        return [dict(id=i, source_hash=d["source_hash"], created_at=d["created_at"]) for i, d in
                conn.execute("select id::text,data from snapshots where scope=%s and variant=%s",
                             (scope, p["snapshot_type"].removeprefix("eq.")))]

    async def post(url, *, json_body, **kwargs):
        assert not replay and url == path and json_body["scope"] == scope
        conn.execute("insert into snapshots(scope,variant,data) values(%s,%s,%s)",
                     (scope, json_body["snapshot_type"], Jsonb(json_body)))
        return SimpleNamespace(status_code=201)

    async def enqueue(**job):
        assert job["job_type"] == "analyze_emotion_structure_standard_v1"
        assert job["user_id"] == OWNER and job["payload"]["scope"] == scope
        if replay:
            assert (job,) == conn.execute("select task from successors where scope=%s", (scope,)).fetchone()
        else:
            conn.execute("insert into successors values(%s,%s)", (scope, Jsonb(job)))
        successor.append(scope)

    original = worker._insert_snapshot_row

    async def insert(**kw):
        # The replay recomputes every payload before the pinned hash check.
        if stop and kw["snapshot_type"] == "public":
            # The independent connection has already committed the internal
            # record. The main connection has not committed any daily result.
            assert separated and checked == ["internal"] and not successor
            _partial(conn)
            os._exit(81)
        if replay or (separated and not stop and kw["snapshot_type"] == "internal"):
            assert (kw["payload"],) == conn.execute("""
                select data->'payload' from snapshots where scope=%s and variant=%s""",
                (scope, kw["snapshot_type"])).fetchone()
        checked.append(kw["snapshot_type"])
        return await original(**kw)

    with patch.multiple(worker, _sb_get_json=get, _sb_post_json=post, enqueue_job=enqueue,
                        _insert_snapshot_row=insert, _now_iso_z=lambda: STAMP):
        result = await worker._generate_and_store_emotion_period_snapshots(
            user_id=task["user_id"], scope=task["payload"]["scope"], trigger=task["payload"]["trigger"])
    assert result["status"] == "ok" and checked == ["internal", "public"] and successor == [scope]
    assert not stop
    assert result["internal"]["inserted"] == (not replay and not separated)
    assert result["public"]["inserted"] == (not replay)
    signature = _fingerprint(conn, scope)
    if replay:
        assert done == signature
    else:
        assert conn.execute("update periods set done_hash=%s where scope=%s and done_hash is null",
                            (signature, scope)).rowcount == 1


def _inspect(conn, finished):
    periods = dict(conn.execute("select scope,done_hash from periods"))
    assert periods.keys() == EXPECTED.keys()
    for scope, digest in periods.items():
        if scope in finished:
            assert digest == _fingerprint(conn, scope)
        else:
            assert digest is None
            assert conn.execute("select count(*) from snapshots where scope=%s", (scope,)).fetchone() == (0,)
            assert conn.execute("select count(*) from successors where scope=%s", (scope,)).fetchone() == (0,)


def _partial(conn):
    assert conn.info.transaction_status.name == "IDLE"
    assert conn.execute("select scope,done_hash from periods").fetchall() == [(DAY, None)]
    assert conn.execute("select count(*) from successors").fetchone() == (0,)
    rows = conn.execute("select scope,variant,id,data from snapshots").fetchall()
    assert len(rows) == 1 and rows[0][:2] == (DAY, "internal")
    _check(DAY, "internal", rows[0][3]["payload"])
    return rows[0][2:]


def _compare(conn):
    for schema in ("rehearsal", "separated"):
        conn.execute("set search_path to " + schema)
        assert conn.execute("select done_hash from periods where scope=%s", (DAY,)).fetchone() == (
            _fingerprint(conn, DAY),)
    # Compare every field except database-generated identities.
    assert conn.execute("""
        select count(*) from rehearsal.snapshots a join separated.snapshots b using(scope,variant)
        where a.data=b.data and a.scope=%s""", (DAY,)).fetchone() == (2,)
    conn.execute("set search_path to rehearsal")


def run(conn, phase, *, open_same):
    if (not __debug__ or not conn.autocommit or phase not in ("prepare", "before", "after", "verify")
            or conn.execute("select current_database()").fetchone() != ("emlis_disposable_daily",)):
        raise RuntimeError("isolated daily database required")
    conn.execute("set search_path to rehearsal")
    if phase == "prepare":
        with conn.transaction():
            asyncio.run(_prepare(conn))
            _inspect(conn, set())
        return

    worker = _stage("worker")
    if phase == "before":
        _inspect(conn, set())
        for scope in (WEEK, MONTH):
            with conn.transaction():
                asyncio.run(_compute(conn, worker, scope))
    if phase in ("before", "after"):
        _inspect(conn, {WEEK, MONTH})
        if phase == "after":
            conn.execute("set search_path to separated")
            retained = _partial(conn)
            asyncio.run(_compute(conn, worker, DAY, separated=True))
            assert retained == conn.execute("select id,data from snapshots where variant='internal'").fetchone()
            conn.execute("set search_path to rehearsal")
        with conn.transaction():
            asyncio.run(_compute(conn, worker, DAY))
            _inspect(conn, set(EXPECTED))
            if phase == "before":
                # The two cases lose the same process, but have different
                # transaction boundaries within the same disposable database.
                with open_same() as split:
                    assert split.info.dbname == "emlis_disposable_daily"
                    split.execute("set synchronous_commit = 'on'")
                    split.execute("set search_path to separated")
                    asyncio.run(_compute(split, worker, DAY, separated=True, stop=True))
                    raise AssertionError("missed split stop")
            _compare(conn)
        os._exit(82)

    _inspect(conn, set(EXPECTED))
    _compare(conn)
    for scope in EXPECTED:
        with conn.transaction():
            asyncio.run(_compute(conn, worker, scope, replay=True))
    _inspect(conn, set(EXPECTED))
    conn.execute("set search_path to separated")
    asyncio.run(_compute(conn, worker, DAY, separated=True, replay=True))
    _compare(conn)
