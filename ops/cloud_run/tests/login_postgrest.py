"""Serve only the login rehearsal's disposable PG17 cluster inside networkless CI."""
from contextlib import contextmanager
import os
import re
import socket
import subprocess
import time

import httpx


@contextmanager
def rest_server(uri, jwt_secret):
    """The caller must forward the API's actual service JWT on every request."""
    if not __debug__ or os.geteuid() == 0 or {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("requires unprivileged networkless runner")
    target = re.fullmatch(
        r"postgres://authenticator:[0-9a-f]{64}@127\.0\.0\.1:([1-9][0-9]{3,4})"
        r"/emlis_disposable_control\?sslmode=disable", uri)
    if not target or not 1024 <= int(target[1]) <= 65535:
        raise ValueError("unexpected test database")
    if not re.fullmatch(r"[0-9a-f]{64}", jwt_secret):
        raise ValueError("expected a fresh test signing secret")
    env = {
        "PGRST_SERVER_HOST": "127.0.0.1", "PGRST_SERVER_PORT": "3000",
        "PGRST_ADMIN_SERVER_HOST": "127.0.0.1", "PGRST_ADMIN_SERVER_PORT": "3001",
        "PGRST_DB_URI": uri, "PGRST_DB_SCHEMAS": "public", "PGRST_DB_POOL": "4",
        "PGRST_DB_CONFIG": "false", "PGRST_DB_CHANNEL_ENABLED": "false",
        "PGRST_JWT_SECRET": jwt_secret,
    }
    with subprocess.Popen(["/usr/local/bin/postgrest"], env=env, cwd="/tmp",
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL) as process:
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
                # No anonymous DB role. A missing JWT must fail before issuing any SQL.
                denied = client.get("/emotions?select=id&limit=0")
                assert denied.status_code == 401 and denied.json()["code"] == "PGRST302"
                yield client
                assert process.poll() is None
        finally:
            process.terminate()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
