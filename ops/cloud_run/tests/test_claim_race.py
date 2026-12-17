"""Opt-in test on a new private PostgreSQL cluster.

EMLIS_TEST_PG_BIN=/absolute/path/to/postgresql/17/bin \
    python -B -m pytest -p no:cacheprovider -q ops/cloud_run/tests/test_claim_race.py

The default transport is a private Unix socket. Where Unix sockets are blocked,
set EMLIS_RACE_LOOPBACK=1 to require SCRAM over IPv4 loopback with libpq 16+.
Requires a non-root user, PostgreSQL server tools and psycopg 3.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import tempfile
import time
from uuid import uuid4

import pytest


class _Sessions:
    """Keep two workers available and allow extra clients only on the same fixture."""

    def __init__(self, admin, connect):
        self.admin = admin
        self.connect = connect
        self.workers = (connect(), connect())

    def __iter__(self):
        return iter((self.admin, self.workers))


@pytest.fixture
def sessions(monkeypatch):
    location = os.getenv("EMLIS_TEST_PG_BIN")
    if not location:
        pytest.skip("Set EMLIS_TEST_PG_BIN to opt in to an isolated PostgreSQL test")
    binaries = Path(location).resolve(strict=True)
    for key in tuple(os.environ):
        if key.startswith("PG"):
            monkeypatch.delenv(key)
    psycopg = pytest.importorskip("psycopg")
    with tempfile.TemporaryDirectory(prefix="emlis-pg-", dir="/tmp") as root:
        monkeypatch.setenv("HOME", root)
        data = Path(root) / "data"
        env = {"HOME": root, "PATH": os.defpath, "LC_ALL": "C"}
        init = [binaries / "initdb", "-D", data, "-U", "fixture", "--no-locale", "-E", "UTF8", "--no-sync"]
        loopback = os.getenv("EMLIS_RACE_LOOPBACK") == "1"
        if loopback:
            listen, sockets = "127.0.0.1", ""
            password = secrets.token_hex(32)
            with tempfile.NamedTemporaryFile(dir=root) as key:
                key.write((password + "\n").encode("ascii"))
                key.flush()
                subprocess.run([*init, "--auth-local=reject", "--auth-host=scram-sha-256",
                                "--pwfile=" + key.name], cwd=root, env=env, check=True,
                               timeout=30, stdout=subprocess.DEVNULL)
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.bind((listen, 0))
                port = probe.getsockname()[1]
            endpoint = dict(hostaddr=listen, port=port, password=password, require_auth="scram-sha-256",
                            sslmode="disable", gssencmode="disable")
        else:
            listen, sockets, port = "", root, 5432
            subprocess.run([*init, "-A", "trust"], cwd=root, env=env, check=True,
                           timeout=30, stdout=subprocess.DEVNULL)
            endpoint = dict(host=root, port=port)
        server = subprocess.Popen([binaries / "postgres", "-D", data, "-k", sockets, "-p", str(port),
                                   "-c", "listen_addresses=" + listen, "-c", "unix_socket_permissions=0700",
                                   "-c", "jit=off"], cwd=root, env=env)
        try:
            with ExitStack() as clients:
                def connect(dbname="postgres"):
                    conn = clients.enter_context(psycopg.connect(
                        **endpoint, user="fixture", dbname=dbname, autocommit=True,
                        options="-c statement_timeout=15000", connect_timeout=2))
                    assert conn.execute("show data_directory").fetchone() == (str(data),)
                    assert conn.execute("show listen_addresses").fetchone() == (listen,)
                    assert conn.execute("show unix_socket_directories").fetchone() == (sockets,)
                    if loopback:
                        assert conn.info.hostaddr == "127.0.0.1"
                    else:
                        assert conn.info.host == root and root.startswith("/tmp/emlis-pg-")
                    return conn

                deadline = time.monotonic() + 15
                while True:
                    try:
                        admin = connect()
                        break
                    except psycopg.OperationalError:
                        if server.poll() is not None or time.monotonic() >= deadline:
                            raise
                        time.sleep(0.05)
                if loopback:
                    assert admin.execute("""
                        select bool_and(error is null and case when type='local'
                            then auth_method='reject' else auth_method='scram-sha-256' end)
                        from pg_hba_file_rules
                    """).fetchone() == (True,)
                admin.execute("""
                    create role service_role;
                    create temporary table offline_recovery_fixture(dummy int);
                    create table public.emotions(id uuid primary key);
                    create table public.emlis_input_threads(id uuid primary key,
                        original_emotion_id uuid unique references public.emotions);
                    create table public.emlis_thread_events(thread_id uuid references public.emlis_input_threads,
                        kind text, payload jsonb);
                """)
                admin.execute(Path(__file__).with_name("recovery_model.sql").read_text(encoding="utf-8"))
                yield _Sessions(admin, connect)
        finally:
            if server.poll() is None:
                server.send_signal(signal.SIGINT)  # fast shutdown after all clients close
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
                    raise


def _race(admin, workers, key):
    def claim(connection):
        return connection.execute("select recovery_model.claim(%s)", (key,)).fetchone()[0]

    # Lock the job until *both* distinct backends are actually waiting on it.
    # An executor barrier alone could let PostgreSQL serialize two quick queries.
    pids = [worker.info.backend_pid for worker in workers]
    assert len(set(pids)) == 2
    with ThreadPoolExecutor(max_workers=2) as pool:
        with admin.transaction():
            admin.execute("select 1 from recovery_model.jobs where input_id=%s for update", (key,))
            results = [pool.submit(claim, worker) for worker in workers]
            deadline = time.monotonic() + 5
            while admin.execute("select count(distinct pid) from pg_locks "
                                "where not granted and pid=any(%s)", (pids,)).fetchone()[0] != 2:
                assert time.monotonic() < deadline, "both claim sessions must block concurrently"
                time.sleep(0.01)
        tokens = [result.result(timeout=10) for result in results]
    assert tokens.count(None) == 1
    return next(token for token in tokens if token is not None)


def test_concurrent_claim_and_reclaim(sessions):
    import psycopg

    admin, workers = sessions
    key, thread = uuid4(), uuid4()
    admin.execute("insert into public.emotions values (%s)", (key,))
    old = _race(admin, workers, key)
    expire = "update recovery_model.jobs set expires_at=now()-interval '1 hour' where input_id=%s"
    admin.execute(expire, (key,))
    new = _race(admin, workers, key)
    assert old != new

    stale, current = workers
    for connection, token in ((stale, old), (current, new)):
        connection.execute("select set_config('recovery_model.token',%s,false)", (str(token),))
    admit = "insert into public.emlis_input_threads values (%s,%s)"
    with pytest.raises(psycopg.Error) as rejected:
        stale.execute(admit, (thread, key))
    assert rejected.value.sqlstate == "P9901"
    current.execute(admit, (thread, key))
    current.execute("""insert into public.emlis_thread_events values
        (%s, 'OPERATION', '{"stage":"NATURAL_REPLY_CALL_STARTED"}')""", (thread,))
    admin.execute(expire, (key,))
    for worker in workers:
        assert worker.execute("select recovery_model.claim(%s)", (key,)).fetchone() == (None,)
    assert admin.execute("select state,token from recovery_model.jobs where input_id=%s",
                         (key,)).fetchone() == ("call_started", new)
