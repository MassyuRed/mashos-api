"""Reconcile committed period requests on a new local PG17 connection.

The receiver is the separate disposable analysis reservation database from
the previous trial. No AI call, push, production credentials or application
network is used. Only the test receiver can acknowledge a delivery.
"""
from pathlib import Path

import failover_snapshot as receiver
import resident_loop as trial


def _reconcile(source, target, queue, *, drop_reply=False):
    assert source.info.dbname == trial.DB and target.info.dbname == receiver.DB
    assert source.autocommit and target.autocommit
    rows = source.execute("""select job_key,intents from resident.period_outbox
        where confirmed_at is null order by job_key""").fetchall()
    results = []
    for key, pair in rows:
        assert len(pair) == 2 and all(t["job_key"] == key for t in pair)
        if drop_reply:
            # A commit at the receiver need not imply a local acknowledgement.
            result = receiver._submit(target, queue, pair[:1], lost=True)
            results.append(result)
            continue
        result = receiver._submit(target, queue, pair)
        if len(result) != 2 or any(v not in ("created", "merged", "duplicate") for v in result):
            raise RuntimeError("analysis reservation unconfirmed")
        source.execute("""update resident.period_outbox set confirmed_at=clock_timestamp()
            where job_key=%s and confirmed_at is null""", (key,))
        results.append(result)
    return results


def check(connect, case):
    import astor_job_queue as queue
    with connect("fixture", "postgres") as admin:
        assert admin.info.server_version // 10000 == 17
        assert admin.execute("select current_setting('listen_addresses')").fetchone() == ("127.0.0.1",)
        admin.execute("create database " + receiver.DB)
    with connect("fixture", receiver.DB) as target:
        with target.transaction():
            target.execute("create schema rehearsal")
            target.execute("create temp table emlis_snapshot_trial(id int) on commit drop")
            target.execute(Path(receiver.__file__).with_suffix(".sql").read_text())
        # Deliberately discard the live callbacks. Recover using only the
        # persistent records, then compare those callbacks against the result.
        with connect("fixture", trial.DB) as source:
            assert _reconcile(source, target, queue, drop_reply=True) == [["created"]] * 3
            assert source.execute("select count(*) from resident.period_outbox where confirmed_at is null").fetchone() == (3,)
    with connect("fixture", trial.DB) as source, connect("fixture", receiver.DB) as target:
        assert _reconcile(source, target, queue) == [["duplicate", "merged"]] * 3
        assert _reconcile(source, target, queue) == []
        assert source.execute("select count(*) from resident.period_outbox where confirmed_at is not null").fetchone() == (3,)
        rows = target.execute("select job_key,payload,xmin::text from public.astor_jobs order by job_key").fetchall()
        assert len(rows) == 3
        for key, payload, _ in rows:
            scope = payload["scope"]
            actual = [task for task, in source.execute(
                "select item from resident.requests where scope=%s order by source", (scope,))]
            assert len(actual) == 2 and all(task["job_key"] == key for task in actual)
            assert payload["snapshot_id"] == actual[0]["payload"]["snapshot_id"]
            assert payload["distribution_origin"] is True
            assert payload["distribution_key"] == actual[1]["payload"]["distribution_key"]
            assert receiver._submit(target, queue, actual) == ["duplicate", "duplicate"]
        assert target.execute("select job_key,payload,xmin::text from public.astor_jobs order by job_key").fetchall() == rows
        assert target.execute("select count(*) from rehearsal.analysis_review").fetchone() == (0,)
    print("PERIOD_RESERVATIONS_OK", case, "queued=3 confirmed=3 unchanged_on_replay=3", flush=True)
