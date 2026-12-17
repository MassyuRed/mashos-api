"""One local GoTrue subprocess, scoped to six accounts in the trial's separate database."""
from contextlib import contextmanager
import hashlib
import hmac
import os
import re
import secrets
import subprocess
import time
from urllib.parse import urlencode
from uuid import UUID

import httpx
from psycopg import sql

AUTH = "http://127.0.0.1:9999"
DB = "emlis_disposable_loop"
CASES = ("normal", "recover", "resend")
NAMES = ("owner", "other")


def _host(db, stamp):
    from recover_entry import MARK, REGION, TARGET
    if not __debug__ or os.geteuid() == 0:
        raise RuntimeError("unprivileged trial only")
    assert db.info.dbname == DB and db.info.server_version // 10000 == 17 and db.autocommit
    assert re.fullmatch(r"t[1-9][0-9]{3,19}-2", stamp)
    assert db.info.port == 5432 and db.info.password
    if db.info.user == "fixture":
        assert db.info.host == "pg" and db.info.hostaddr
        return db.info.hostaddr
    assert db.info.user == "postgres"
    match = re.fullmatch(r"/cloudsql/([a-z0-9-]+):" + re.escape(REGION + ":" + MARK + stamp), db.info.host)
    assert match and hashlib.sha256(match[1].encode()).hexdigest() == TARGET
    return db.info.host


def _derive(db, stamp, purpose):
    # Use only this job's expiring random material. Neither the administrative
    # credential nor any pre-existing user credential is passed to GoTrue.
    label = ("emlis-trial-auth:" + stamp + ":" + purpose).encode()
    return hmac.digest(db.info.password.encode(), label, "sha256").hex()


def prepare(db, stamp):
    _host(db, stamp)
    with db.transaction():
        assert db.execute("select current_user = pg_get_userbyid(datdba) from pg_database "
                          "where datname=current_database()").fetchone() == (True,)
        assert db.execute("select 1 from pg_roles where rolname='postgres'").fetchone() == (1,)
        db.execute("create schema login_trial; revoke all on schema login_trial from public")
        db.execute("create table login_trial.launch(stamp text primary key, started boolean not null)")
        db.execute("insert into login_trial.launch values(%s, false)", (stamp,))
        verifier = db.pgconn.encrypt_password(_derive(db, stamp, "database").encode(),
                                              b"supabase_auth_admin", b"scram-sha-256").decode("ascii")
        until, = db.execute("select clock_timestamp()+interval '90 minutes'").fetchone()
        db.execute(sql.SQL("create role supabase_auth_admin login noinherit nocreatedb nocreaterole "
                           "connection limit 6 password {} valid until {}")
                   .format(sql.Literal(verifier), sql.Literal(until.isoformat())))
        db.execute("grant supabase_auth_admin to current_user with set true, inherit false")
        db.execute("alter role supabase_auth_admin set search_path = auth")
        db.execute("grant create on database emlis_disposable_loop to supabase_auth_admin")
        db.execute("create schema auth authorization supabase_auth_admin")
        assert db.execute("select rolsuper,rolbypassrls,rolcreatedb,rolcreaterole "
                          "from pg_roles where rolname='supabase_auth_admin'").fetchone() == (False,) * 4


class TrialAuth:
    def __init__(self, client, db, stamp):
        self.client = client
        self._accounts = {}
        self.users = {case: [] for case in CASES}
        for case in CASES:
            for who in NAMES:
                name = case + "-" + who
                account = {"email": name + "@emlis.invalid",
                           "password": _derive(db, stamp, "user:" + name) + "A2!"}
                enrolled = client.post("/signup", json=account)
                assert enrolled.status_code == 200
                user = enrolled.json()["user"]
                assert user["email_confirmed_at"] and user["email"] == account["email"]
                self.users[case].append(str(UUID(user["id"])))
                self._accounts[case, who] = account
        assert len({uid for pair in self.users.values() for uid in pair}) == 6

    def login(self, case, who):
        account = self._accounts[case, who]
        response = self.client.post("/token?grant_type=password", json=account)
        if response.status_code == 200:
            assert response.json()["user"]["id"] == self.users[case][NAMES.index(who)]
        return response


@contextmanager
def serve(db, stamp):
    host = _host(db, stamp)
    # No second server may enroll duplicate accounts. A failed launch invalidates the trial.
    assert db.execute("update login_trial.launch set started=true where stamp=%s and not started",
                      (stamp,)).rowcount == 1
    password = _derive(db, stamp, "database")
    # pgx's host parameter points to the exact mounted Cloud SQL socket directory
    # or the numeric address of the offline rehearsal database.
    query = urlencode({"host": host, "sslmode": "disable", "connect_timeout": 8})
    env = {
        "API_EXTERNAL_URL": AUTH, "GOTRUE_API_HOST": "127.0.0.1", "GOTRUE_API_PORT": "9999",
        "GOTRUE_DB_DRIVER": "postgres",
        "GOTRUE_DB_DATABASE_URL": f"postgres://supabase_auth_admin:{password}@127.0.0.1:5432/{DB}?{query}",
        "GOTRUE_DB_MIGRATIONS_PATH": "/usr/local/etc/auth/migrations",
        "GOTRUE_DB_MAX_POOL_SIZE": "4", "GOTRUE_DB_MAX_IDLE_POOL_SIZE": "2",
        "GOTRUE_SITE_URL": "http://127.0.0.1:3181",
        "GOTRUE_EXTERNAL_EMAIL_ENABLED": "true", "GOTRUE_MAILER_AUTOCONFIRM": "true",
        "GOTRUE_JWT_AUD": "authenticated", "GOTRUE_JWT_SECRET": secrets.token_hex(32),
        "GOTRUE_JWT_EXP": "1800",
    }
    with subprocess.Popen(["/usr/local/bin/auth"], cwd="/tmp", env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
        try:
            deadline = time.monotonic() + 55
            with httpx.Client(base_url=AUTH, trust_env=False, timeout=8) as client:
                while process.poll() is None and time.monotonic() < deadline:
                    try:
                        if client.get("/health", timeout=2).status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(.2)
                else:
                    raise RuntimeError("trial auth startup")
                yield TrialAuth(client, db, stamp)
                assert process.poll() is None
        finally:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
