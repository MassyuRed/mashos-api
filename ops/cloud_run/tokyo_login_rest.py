"""One dedicated record database and loopback-only PostgREST for the Tokyo login trial."""
from contextlib import contextmanager
import hashlib
from ipaddress import IPv4Address
import os
from pathlib import Path
import re
import secrets
import subprocess
import time
from urllib.parse import quote
from uuid import UUID

import httpx
from psycopg import sql

from recover_db import Db
from recover_entry import MARK, REGION, TARGET
from rejoin_entry import CONTROL


def _endpoint(db, stamp):
    """Resolve only the verified connection chosen by rejoin_entry.factory."""
    if not __debug__ or os.geteuid() == 0:
        raise RuntimeError("unprivileged trial with assertions required")
    assert db.info.dbname == CONTROL and db.autocommit and db.info.server_version // 10000 == 17
    assert re.fullmatch(r"t[1-9][0-9]{3,19}-2", stamp)
    host = db.info.host
    if host == "pg" and db.info.user == "fixture":
        # The offline runner puts both containers on one internal Docker network.
        ip = IPv4Address(db.info.hostaddr)
        assert ip.is_private and not ip.is_loopback and not ip.is_link_local
        host = str(ip)
    else:
        prefix, project = host.split(":", 1)[0].rsplit("/", 1)
        assert prefix == "/cloudsql" and db.info.user == "postgres"
        assert hashlib.sha256(project.encode()).hexdigest() == TARGET
        assert host == f"/cloudsql/{project}:{REGION}:{MARK}{stamp}"
    assert db.info.port == 5432
    return host, db.info.port


def prepare(db, stamp):
    _endpoint(db, stamp)
    fixture = Db(db)
    fixture.prepare(first=True)
    # The earlier recovery fixture lacks the expiry layer used by the Web build.
    retention = Path(__file__).resolve().parent / "tests/submission_retention.sql"
    fixture.script(retention.read_text(encoding="utf-8"))
    with db.transaction():
        # No superuser, BYPASSRLS or anonymous PostgREST role. Limit grants
        # to the trial database and keep its receipt tables behind the RPC.
        db.execute("""
            create role authenticator nologin noinherit;
            grant service_role to authenticator with set true, inherit false;
            revoke connect on database emlis_disposable_control from public;
            grant connect on database emlis_disposable_control to current_user, authenticator;
            alter table public.emotions enable row level security;
            create policy trial_service on public.emotions to service_role using(true) with check(true);
            create policy trial_receipts on recovery_model.receipts to service_role using(true) with check(true);
            create policy trial_marker on recovery_model.receipt_retention_clock
                for select to service_role using(true);
            create table recovery_model.login_trial (
                stamp text primary key, started timestamptz not null, seeded boolean default false not null);
            revoke all on recovery_model.login_trial from public, anon, authenticated, authenticator, service_role
        """)
        db.execute("insert into recovery_model.login_trial(stamp,started) values (%s,pg_postmaster_start_time())",
                   (stamp,))
        assert db.execute("""
            select pg_has_role('authenticator','service_role','SET'),
                   pg_has_role('authenticator','service_role','USAGE'),
                   has_table_privilege('authenticator','public.emotions','select'),
                   has_function_privilege('authenticator',
                       'public.emlis_submit_once(uuid,uuid,jsonb,uuid,text)','execute'),
                   rolcanlogin, rolbypassrls, rolsuper
            from pg_roles where rolname='authenticator'
        """).fetchone() == (True, False, False, False, False, False, False)


def _seed(db, stamp, users):
    host, port = _endpoint(db, stamp)
    assert set(users) == {"normal", "recover", "resend"}
    assert all(len(pair) == 2 for pair in users.values())
    ids = [uid for pair in users.values() for uid in pair]
    assert len(set(ids)) == 6 and all(str(UUID(uid)) == uid for uid in ids)
    password = secrets.token_hex(32)
    # Send only the SCRAM verifier in the role statement, not the password.
    verifier = db.pgconn.encrypt_password(password.encode(), b"authenticator", b"scram-sha-256").decode("ascii")
    assert verifier.startswith("SCRAM-SHA-256$")
    db.execute("set time zone 'UTC'")
    with db.transaction():
        assert db.execute("""
            update recovery_model.login_trial set seeded=true
            where stamp=%s and not seeded and started=pg_postmaster_start_time()
                and not exists (select from auth.users)
                and not exists (select from public.emotions)
            returning true
        """, (stamp,)).fetchall() == [(True,)]
        db.execute("insert into auth.users(id) select unnest(%s::uuid[])", (ids,))
        db.execute("insert into public.profiles(id,subscription_tier) select id,'free' from auth.users")
        db.execute(sql.SQL("alter role authenticator login connection limit 6 password {}")
                   .format(sql.Literal(verifier)))
    return (f"postgresql://authenticator:{password}@/{CONTROL}?host={quote(host, safe='')}"
            f"&port={port}&sslmode=disable&connect_timeout=8")


@contextmanager
def serve(db, stamp, key_secret, users):
    """Expose the internal PostgREST client; caller supplies the per-run signed service token."""
    assert re.fullmatch("[0-9a-f]{64}", key_secret)
    uri = _seed(db, stamp, users)
    env = {
        "PGRST_SERVER_HOST": "127.0.0.1", "PGRST_SERVER_PORT": "3000",
        "PGRST_ADMIN_SERVER_HOST": "127.0.0.1", "PGRST_ADMIN_SERVER_PORT": "3001",
        "PGRST_DB_URI": uri, "PGRST_DB_SCHEMAS": "public", "PGRST_DB_POOL": "3",
        "PGRST_DB_CONFIG": "false", "PGRST_DB_CHANNEL_ENABLED": "false",
        "PGRST_JWT_SECRET": key_secret,
    }
    try:
        with subprocess.Popen(["/usr/local/bin/postgrest"], env=env, cwd="/tmp", stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
            try:
                deadline = time.monotonic() + 30
                with httpx.Client(base_url="http://127.0.0.1:3001", trust_env=False, timeout=2) as admin:
                    while True:
                        assert process.poll() is None and time.monotonic() < deadline
                        try:
                            if admin.get("/ready").status_code == 200:
                                break
                        except httpx.TransportError:
                            pass
                        time.sleep(.15)
                with httpx.Client(base_url="http://127.0.0.1:3000", trust_env=False, timeout=5) as client:
                    denied = client.get("/emotions?select=id&limit=0")
                    assert denied.status_code == 401 and denied.json()["code"] == "PGRST302"
                    yield client
                    assert process.poll() is None
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)
    finally:
        db.execute("alter role authenticator nologin password null")
