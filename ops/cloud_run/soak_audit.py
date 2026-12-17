"""Cross-check the synthetic API, worker and SQL results in the disposable PG17 trial."""
from collections import Counter
from datetime import timedelta
from math import ceil

HEARTBEAT_MS = 30_000
DRAIN_MS = 90_000
KINDS = {"map": "skipped", "ingest": "processed", "snapshot": "queued",
         "ranking": "queued", "global": "queued", "account": "queued"}
SIZES = (1, 3, 6) * 10 + (1,)
AGGREGATE_FIELDS = ("aggregate_done", "aggregate_pending", "aggregate_covered",
                    "aggregate_lag_ms", "aggregate_wait_ms")


def prepare(db, stamp):
    import soak_queue

    assert __debug__ and db.info.server_version // 10000 == 17
    assert db.info.dbname == "emlis_disposable_control"
    with db.transaction():
        assert db.execute("""
            select stamp from recovery_model.login_trial where started=pg_postmaster_start_time()
        """).fetchall() == [(stamp,)]
        db.execute("""
            create table recovery_model.soak_api (
                stamp text primary key, process uuid, wave int not null default -1,
                checked int not null default -1, started timestamptz);
            create table recovery_model.soak_worker (
                stamp text primary key, process uuid, beat timestamptz, gap_ms bigint not null default 0,
                replaced boolean not null default false, rotations integer not null default 0,
                reconnects integer not null default 0);
            create table recovery_model.soak_records (
                wave int not null, owner_id uuid not null, submission_id uuid unique not null,
                input_id uuid unique not null, primary key(wave, owner_id));
            create table recovery_model.soak_marks (
                input_id uuid not null, item text not null, finished timestamptz not null,
                primary key(input_id, item));
            revoke all on recovery_model.soak_api, recovery_model.soak_worker,
                recovery_model.soak_records, recovery_model.soak_marks
                from public, anon, authenticated, authenticator, service_role;
            grant select,update on recovery_model.soak_api, recovery_model.soak_worker to service_role;
            grant select,insert on recovery_model.soak_records, recovery_model.soak_marks to service_role;
            create function recovery_model.soak_complete()
            returns trigger language plpgsql security invoker set search_path='' as $$
            declare item text := 'reply';
            begin
                if tg_table_name='effects' then item := new.kind; end if;
                insert into recovery_model.soak_marks values(new.input_id,item,clock_timestamp());
                return new;
            end $$;
            revoke all on function recovery_model.soak_complete() from public,anon,authenticated,authenticator;
            grant execute on function recovery_model.soak_complete() to service_role;
            create trigger soak_reply after update of state on recovery_model.jobs
              for each row when (new.state='done' and old.state is distinct from new.state)
              execute function recovery_model.soak_complete();
            create trigger soak_effect after update of state on recovery_model.effects
              for each row when (new.state in ('processed','queued','skipped') and old.state is distinct from new.state)
              execute function recovery_model.soak_complete()
        """)
        db.execute("insert into recovery_model.soak_api(stamp) values(%s)", (stamp,))
        db.execute("insert into recovery_model.soak_worker(stamp) values(%s)", (stamp,))
        soak_queue.prepare(db)


def heartbeat(db, stamp, process_id, reason=None):
    # Keep the evidence of a second worker even if it stops immediately.
    assert db.autocommit
    assert reason in (None, 'rotate', 'disconnected')
    row = db.execute("""
        update recovery_model.soak_worker
        set gap_ms=greatest(gap_ms, ceil(extract(epoch from statement_timestamp()-beat)*1000)::bigint),
            rotations=rotations+%s, reconnects=reconnects+%s,
            replaced=replaced or (process is not null and process<>%s),
            process=coalesce(process,%s), beat=statement_timestamp()
        where stamp=%s returning replaced,gap_ms
    """, (int(reason == 'rotate'), int(reason == 'disconnected'), process_id, process_id, stamp)).fetchone()
    assert row is not None and not row[0] and row[1] <= HEARTBEAT_MS


def _gap(db, stamp):
    row = db.execute("""
        select replaced, beat is not null,
               greatest(gap_ms,ceil(extract(epoch from statement_timestamp()-beat)*1000)::bigint)
        from recovery_model.soak_worker where stamp=%s
    """, (stamp,)).fetchone()
    assert row is not None
    assert not row[0], "worker_replaced"
    assert row[2] <= HEARTBEAT_MS, "worker_gap"
    return row[2] if row[1] else None


def worker_ready(db, stamp):
    return _gap(db, stamp) is not None


def begin(db, stamp, process_id, wave):
    """Never repeat a POST, skip a wave, advance with unfinished work or replace the API process."""
    assert db.autocommit and 0 <= wave < len(SIZES) and worker_ready(db, stamp)
    row = db.execute("""
        update recovery_model.soak_api set wave=%s, process=coalesce(process,%s),
               started=coalesce(started,clock_timestamp())
        where stamp=%s and wave=%s and checked=wave and (process is null or process=%s)
        returning wave
    """, (wave, process_id, stamp, wave - 1, process_id)).fetchone()
    if row != (wave,):
        raise ValueError("unexpected wave")


def saved(db, stamp, wave, owner_id, key, input_id):
    assert db.autocommit
    row = db.execute("""
        insert into recovery_model.soak_records(wave,owner_id,submission_id,input_id)
        select a.wave,r.owner_id,r.submission_id,r.input_id
        from recovery_model.soak_api a cross join recovery_model.receipts r
        where a.stamp=%s and a.wave=%s and a.checked<a.wave
          and r.owner_id=%s and r.submission_id=%s and r.input_id=%s
        returning wave
    """, (stamp, wave, owner_id, key, input_id)).fetchone()
    assert row == (wave,)


def _aggregates(db, owners):
    """The four queued effects per record coalesce by account, rank metric and local date."""
    import soak_queue

    days = {row[0] for row in db.execute("""
        select distinct (requested_at at time zone 'Asia/Tokyo')::date::text
        from recovery_model.effects where kind='global'
    """)}
    jobs = db.execute("""
        select job_type,user_id,status,attempts,payload->>'activity_date' from public.astor_jobs
    """).fetchall()
    assert days and all((state, attempts) in {("queued", 0), ("done", 1)}
                        for _, _, state, attempts, _ in jobs)
    assert Counter(r[0] for r in jobs) == {
        "snapshot_generate_v1": len(owners), "refresh_account_status_v1": len(owners),
        "refresh_ranking_board_v1": 1, "refresh_global_summary_v1": len(days)}
    for item in ("snapshot_generate_v1", "refresh_account_status_v1"):
        assert {r[1] for r in jobs if r[0] == item} == owners
    assert {r[4] for r in jobs if r[0] == "refresh_global_summary_v1"} == days
    metrics = soak_queue.stats(db)
    assert set(metrics) == set(AGGREGATE_FIELDS)
    assert all(type(v) is int and v >= 0 for v in metrics.values())
    assert metrics["aggregate_pending"] == sum(item[2] == "queued" for item in jobs)
    return metrics


def _ms(delta):
    assert delta >= timedelta()
    return ceil(delta / timedelta(milliseconds=1))


def status(db, stamp, process_id, wave, *, claims=False):
    """Use one consistent snapshot and check every ID, not just total row counts."""
    assert db.autocommit and 0 <= wave < len(SIZES)
    total = sum(SIZES[:wave + 1])
    with db.transaction():
        db.execute("set transaction isolation level repeatable read")
        row = db.execute("""
            select started, checked from recovery_model.soak_api
            where stamp=%s and wave=%s and process=%s
        """, (stamp, wave, process_id)).fetchone()
        assert row and row[0] and row[1] in (wave - 1, wave)
        started, checked = row
        gap = _gap(db, stamp)
        assert gap is not None
        rotations, reconnects = db.execute("""
            select rotations,reconnects from recovery_model.soak_worker where stamp=%s
        """, (stamp,)).fetchone()
        # These joins match the exact owner, key and diary returned to the API.
        records = db.execute("""
            select s.wave,s.input_id,s.owner_id,j.ready_at,j.state,j.attempts
            from recovery_model.soak_records s
            join public.emotions e on (e.id,e.user_id)=(s.input_id,s.owner_id)
            join recovery_model.receipts r using(input_id,owner_id,submission_id)
            join recovery_model.jobs j using(input_id)
            where j.approved_tier='free' and j.ready_at is not null and r.fingerprint is not null
        """).fetchall()
        assert db.execute("""
            select (select count(*) from public.emotions),
                   (select count(*) from recovery_model.receipts),
                   (select count(*) from recovery_model.jobs),
                   (select count(*) from recovery_model.soak_records),
                   (select count(*) from recovery_model.unplanned)
        """).fetchone() == (total, total, total, total, 0)
        assert Counter(r[0] for r in records) == dict(enumerate(SIZES[:wave + 1]))
        owners = {r[1]: r[2] for r in records}
        assert len(owners) == total
        threads = db.execute("""
            select t.original_emotion_id,t.user_id,t.state,
              count(*) filter(where e.kind='OBSERVATION'),
              count(*) filter(where e.payload->>'stage'='NATURAL_REPLY_CALL_STARTED'),
              bool_or(e.kind='OBSERVATION' and t.last_observation_event_id=e.id)
            from public.emlis_input_threads t left join public.emlis_thread_events e on t.id=e.thread_id
            group by t.id
        """).fetchall()
        assert len(threads) == len({r[0] for r in threads})
        replies = set()
        for ident, user, state, observed, calls, linked in threads:
            assert owners[ident] == user and observed <= 1 and calls <= 1
            if state == 'COMPLETED':
                assert observed == calls == 1 and linked
                replies.add(ident)
            else:
                assert not observed
        marks = {(ident, kind): at for ident, kind, at in db.execute("""
            select input_id,item,finished from recovery_model.soak_marks
        """)}
        outcomes = Counter()
        seen = set()
        for ident, kind, state, attempts in db.execute("""
            select input_id,kind,state,attempts from recovery_model.effects
        """):
            assert ident in owners and kind in KINDS and (ident, kind) not in seen
            seen.add((ident, kind))
            if state == KINDS[kind]:
                assert attempts == 1 and (ident, kind) in marks
                outcomes[state] += 1
            else:
                assert state in ('pending','leased','started') and attempts <= 1 and (ident, kind) not in marks
        assert len(seen) == total * 6
        assert len(marks) == len(replies) + sum(outcomes.values())
        now, = db.execute("select clock_timestamp()").fetchone()
        ages, completed = [], []
        for index, ident, user, ready, state, attempts in records:
            assert started <= ready <= now
            if state == 'done':
                assert attempts == 1 and ident in replies and (ident, 'reply') in marks
            else:
                assert state in ('queued','leased','admitted','call_started') and attempts <= 1
                assert ident not in replies and (ident, 'reply') not in marks
            times = [marks.get((ident, k)) for k in (*KINDS, 'reply')]
            if None in times:
                assert index == wave and checked < wave
                ages.append(_ms(now - ready))
            else:
                assert ready <= min(times) <= max(times) <= now
                completed.append(_ms(max(times) - ready))
        completed.sort()
        assert max(ages + completed) <= DRAIN_MS
        if ages:
            # The HTTP layer returns 409 without exposing partial metrics.
            aggregates = {}
        else:
            aggregates = _aggregates(db, set(owners.values()))
            assert aggregates["aggregate_covered"] <= total * 4
            if not aggregates["aggregate_pending"]:
                assert aggregates["aggregate_covered"] == total * 4
            if claims:
                import claim_session
                aggregates.update(claim_session.stats(db, total))
            if checked < wave:
                assert db.execute("""
                    update recovery_model.soak_api set checked=wave where stamp=%s and wave=%s
                """, (stamp, wave)).rowcount == 1
        return dict(wave=wave, total=total, jobs=len(records), replies=len(replies), effects=len(seen),
                    queued=outcomes['queued'], processed=outcomes['processed'], skipped=outcomes['skipped'],
                    backlog=len(ages), oldest_ms=max(ages, default=0), max_ms=max(completed, default=0),
                    p95_ms=completed[ceil(.95 * len(completed)) - 1] if completed else 0,
                    elapsed_ms=_ms(now - started), heartbeat_ms=gap, rotations=rotations,
                    reconnects=reconnects, **aggregates)
