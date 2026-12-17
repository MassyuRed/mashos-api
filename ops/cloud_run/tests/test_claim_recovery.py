"""PostgreSQL 17 only, using the private cluster and opt-in from test_claim_race."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
import time
from uuid import UUID, uuid4

import pytest

from test_claim_race import sessions


@pytest.fixture(params=("initial", "effect"))
def trial(request, sessions, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    import claim_session
    from recover_db import Db

    # The race fixture uses a placeholder role in postgres. Bootstrap the real
    # service role and all Q3 migrations in a separate empty database.
    sessions.admin.execute("alter role service_role rename to race_fixture_role")
    sessions.admin.execute("create database emlis_disposable_control")
    admin, first, other = (sessions.connect("emlis_disposable_control") for _ in range(3))
    db = Db(admin)
    db.prepare(first=True)
    db.script("""
        create role authenticator nologin noinherit;
        grant service_role to authenticator with set true, inherit false;
        create table recovery_model.soak_worker(process uuid, replaced boolean not null default false);
        grant select,update on recovery_model.soak_worker to service_role;
    """)
    process = uuid4()
    admin.execute("insert into recovery_model.soak_worker(process) values(%s)", (process,))
    claim_session.prepare(admin)
    for worker in (first, other):
        worker.execute("set role service_role")
        worker.execute("set time zone 'UTC'")
    return admin, first, other, (uuid4(), process, request.param)


def save(admin, worker):
    owner, key = uuid4(), uuid4()
    admin.execute("insert into auth.users(id) values(%s)", (owner,))
    admin.execute("insert into public.profiles(id,subscription_tier) values(%s,'free')", (owner,))
    saved, = worker.execute("""
        select public.emlis_save_with_initial(%s,%s,jsonb_build_object(
            'created_at',clock_timestamp()-interval '3 seconds','emotions',array['平穏'],
            'memo','架空の記録','is_secret',false,'receive_emlis_questions',false))
    """, (owner, key)).fetchone()
    assert saved["initial_queued"]
    assert admin.execute("select count(*) from recovery_model.effects where input_id=%s", (key,)).fetchone() == (6,)
    return key


def take(worker, params):
    return worker.execute("select recovery_model.take_once(%s,%s,%s)", params).fetchone()[0]


def lease(conn, channel):
    table = "jobs" if channel == "initial" else "effects"
    return conn.execute(f"select input_id,token::text,expires_at,attempts from recovery_model.{table} "
                        "where attempts>0").fetchall()


@contextmanager
def refused(code="P9901"):
    import psycopg
    with pytest.raises(psycopg.Error) as error:
        yield
    assert error.value.sqlstate == code


def await_lock(admin, blocked, blocker):
    # Ensure a real interleaving rather than two sequentially completed calls.
    deadline = time.monotonic() + 5
    while not admin.execute("select %s=any(pg_blocking_pids(%s))",
                            (blocker.info.backend_pid, blocked.info.backend_pid)).fetchone()[0]:
        assert time.monotonic() < deadline, "expected a blocked PostgreSQL backend"
        time.sleep(.01)


def test_unread_results_on_real_connections(trial, sessions):
    from claim_session import ClaimPoll

    admin, first, observer, (_, process, channel) = trial
    key = save(admin, first)
    poll = ClaimPoll(sessions.connect, process)
    name = f"emlis_{channel}_take"
    items = ["reply"] if channel == "initial" else ["map", "ingest", "snapshot", "ranking", "account", "global"]
    tokens = []
    for item in items:
        # ClaimPoll closes two distinct connections after commit, before
        # reading their results. The third must return the same assignment.
        job = poll.take(observer, name)
        if channel == "initial":
            assert job["input_id"] == str(key)
            tokens.append(job["lease_token"])
        else:
            assert (job["p_input_id"], job["p_kind"]) == (str(key), item)
            tokens.append(job["p_token"])
    assert poll.take(observer, name) is None
    assert sorted((key, token, 1) for token in tokens) == sorted(
        (target, token, attempts) for target, token, _, attempts in lease(admin, channel))
    assert admin.execute("""
        select item, resumed, first_pid<>last_pid, resumed_at<deadline
        from recovery_model.claim_receipts where input_id=%s and process=%s and channel=%s order by item
    """, (key, process, channel)).fetchall() == [(item, 2, True, True) for item in sorted(items)]


@pytest.mark.parametrize("commit", (True, False))
def test_unsettled_take(trial, commit):
    admin, first, other, params = trial
    request, process, channel = params
    key = save(admin, first)
    save(admin, first)  # A new take could silently switch to another job.
    token = "lease_token" if channel == "initial" else "p_token"
    with ThreadPoolExecutor(max_workers=1) as pool:
        with first.transaction(force_rollback=not commit):
            before = take(first, params)
            [(original, old, expires, attempts)] = lease(first, channel)
            assert (original, old, attempts) == (key, before[token], 1)
            pending = pool.submit(take, other, params)
            await_lock(admin, other, first)
        after = pending.result(timeout=6)
    assert after == {**before, token: after[token]} and after[token] != old
    [(target, new, deadline, attempts)] = lease(admin, channel)
    assert (target, new, attempts) == (key, after[token], 1)
    if commit:
        assert deadline == expires
    assert admin.execute("""
        select request_id, process, channel, input_id, first_pid, last_pid, resumed, deadline,
               token_hash=sha256(uuid_send(%s)) from recovery_model.claim_receipts
    """, (UUID(new),)).fetchall() == [
        (request, process, channel, key, (first if commit else other).info.backend_pid,
         other.info.backend_pid, int(commit), deadline, True)]


def test_three_rotations_and_stale_tokens(trial):
    admin, first, other, params = trial
    channel = params[2]
    key = save(admin, first)
    token = "lease_token" if channel == "initial" else "p_token"
    first_result = take(first, params)
    [(target, original, deadline, attempts)] = lease(admin, channel)
    assert (target, attempts, original) == (key, 1, first_result[token])
    tokens = [original]
    for worker in (other, first, other):
        result = take(worker, params)
        assert result == {**first_result, token: result[token]} and result[token] not in tokens
        tokens.append(result[token])
    with refused():
        take(first, params)
    assert lease(admin, channel) == [(key, tokens[-1], deadline, 1)]
    assert admin.execute("select resumed from recovery_model.claim_receipts").fetchall() == [(3,)]
    for old in tokens[:-1]:
        if channel == "initial":
            with refused():
                first.execute("""
                    select public.emlis_initial_job_commit(e.user_id,e.id,gen_random_uuid(),0,
                        public.emlis_parent_source(e),'free','{}','[]',null,%s)
                    from public.emotions e where id=%s
                """, (UUID(old), key))
        else:
            assert first.execute("select public.emlis_effect_begin(%s,'map',%s)",
                                 (key, UUID(old))).fetchone() == (None,)
    assert lease(admin, channel) == [(key, tokens[-1], deadline, 1)]
    if channel == "effect":
        assert other.execute("select public.emlis_effect_begin(%s,'map',%s)",
                             (key, UUID(tokens[-1]))).fetchone()[0]


def test_empty_result_scope_and_permissions(trial):
    admin, first, other, params = trial
    request, process, channel = params
    for role in ("anon", "authenticated", "authenticator"):
        first.execute(f"set role {role}")
        with refused("42501"):
            take(first, params)
    first.execute("set role service_role")
    assert take(first, params) is None
    key = save(admin, first)
    assert take(other, params) is None
    with refused():
        take(other, (request, process, "effect" if channel == "initial" else "initial"))
    with refused():
        take(other, (request, uuid4(), channel))
    assert lease(admin, channel) == []
    request = uuid4()
    assert take(other, (request, process, channel))
    replacement = uuid4()
    admin.execute("update recovery_model.soak_worker set process=%s", (replacement,))
    with refused():
        take(first, (request, replacement, channel))
    assert lease(admin, channel)[0][0] == key


@pytest.mark.parametrize("change", ("expired", "extended", "stolen", "started", "edited",
                                    "deleted", "tier", "replaced"))
def test_competing_change_before_resume(trial, change):
    admin, first, other, params = trial
    request, process, channel = params
    key = save(admin, first)
    assert take(first, params)
    save(admin, first)
    table = "jobs" if channel == "initial" else "effects"
    started = "admitted" if channel == "initial" else "started"
    # Mutate on a separate connection. The retry must wait, then recheck the
    # locked row before returning anything or consuming another pending item.
    with ThreadPoolExecutor(max_workers=1) as pool:
        with admin.transaction():
            if change in ("expired", "extended"):
                offset = -1 if change == "expired" else 300
                deadline, = admin.execute(f"""
                    update recovery_model.{table} set expires_at=clock_timestamp()+%s*interval '1 second'
                    where input_id=%s and state='leased' returning expires_at
                """, (offset, key)).fetchone()
                if change == "expired":
                    # Keep both timestamps equal to test actual expiry independently.
                    admin.execute("update recovery_model.claim_receipts set deadline=%s", (deadline,))
            elif change == "stolen":
                admin.execute(f"update recovery_model.{table} set token=gen_random_uuid() where state='leased'")
            elif change == "started":
                admin.execute(f"update recovery_model.{table} set state=%s where state='leased'", (started,))
            elif change == "edited":
                admin.execute("update public.emotions set memo='修正した架空の記録' where id=%s", (key,))
            elif change == "deleted":
                admin.execute("delete from public.emotions where id=%s", (key,))
            elif change == "tier":
                admin.execute("update public.profiles set subscription_tier='plus'")
            elif change == "replaced":
                admin.execute("update recovery_model.soak_worker set replaced=true")
            expected = lease(admin, channel)
            pending = pool.submit(take, other, (request, process, channel))
            await_lock(first, other, admin)
        with refused():
            pending.result(timeout=6)
    assert lease(admin, channel) == expected
    assert admin.execute("select request_id,resumed from recovery_model.claim_receipts").fetchall() == [(request, 0)]
