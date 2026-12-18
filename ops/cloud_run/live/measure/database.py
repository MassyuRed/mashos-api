"""Only create a fresh local PostgreSQL 17 cluster. No DB URL or remote mode."""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import subprocess
from tempfile import TemporaryDirectory
import time

import httpx
import psycopg


@contextmanager
def _cluster(binaries: Path, loopback: bool):
    with TemporaryDirectory(prefix="emlis-measure-", dir="/tmp") as root:
        data = Path(root) / "db"
        env = {"HOME": root, "PATH": os.defpath, "LC_ALL": "C"}
        init = [binaries / "initdb", "-D", data, "-U", "fixture", "--no-locale", "-E", "UTF8", "--no-sync"]
        listen, sockets, port = "", root, 5432
        if loopback:
            # Some development sandboxes forbid Unix sockets. No external listeners.
            listen, sockets = "127.0.0.1", ""
            password = secrets.token_hex(32)
            password_file = Path(root) / "password"
            password_file.write_text(password + "\n", encoding="ascii")
            init.extend(["--auth-local=reject", "--auth-host=scram-sha-256", "--pwfile=" + str(password_file)])
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.bind((listen, 0))
                port = probe.getsockname()[1]
            endpoint = dict(hostaddr=listen, port=port, password=password, require_auth="scram-sha-256",
                            sslmode="disable", gssencmode="disable")
        else:
            init.extend(["--auth-local=trust", "--auth-host=reject"])
            endpoint = dict(host=root, port=port)
        subprocess.run(init, cwd=root, env=env, check=True, timeout=30, stdout=subprocess.DEVNULL)
        if loopback:
            password_file.unlink()
        server = subprocess.Popen(
            [binaries / "postgres", "-D", data, "-k", sockets, "-p", str(port),
             "-c", "listen_addresses=" + listen, "-c", "unix_socket_permissions=0700",
             "-c", "jit=off", "-c", "max_connections=24", "-c", "shared_buffers=32MB",
             "-c", "log_min_messages=panic", "-c", "log_min_error_statement=panic"],
            cwd=root, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            endpoint.update(user="fixture", dbname="postgres", autocommit=True,
                            options="-c statement_timeout=15000", connect_timeout=2)
            deadline = time.monotonic() + 15
            while True:
                try:
                    admin = psycopg.connect(**endpoint)
                    break
                except psycopg.OperationalError:
                    if server.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError("local-postgres-start") from None
                    time.sleep(.05)
            with admin:
                values = admin.execute("""
                    select current_setting('data_directory'), current_setting('listen_addresses'),
                           current_setting('unix_socket_directories')
                """).fetchone()
                if admin.info.server_version // 10000 != 17 or values != (str(data), listen, sockets):
                    raise RuntimeError("local-postgres-identity")
                yield admin, endpoint
        finally:
            if server.poll() is None:
                server.send_signal(signal.SIGINT)
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


_ALLOWED = frozenset({
    "emlis_cloud_save", "emlis_cloud_take", "emlis_cloud_commit", "emlis_thread_read",
    "emlis_thread_context", "emlis_thread_related_context", "subscription_effective_tier", "emlis_thread_commit", "emlis_thread_history_read",
})


@asynccontextmanager
async def database(binaries: Path, loopback: bool, schema: Path):
    scripts = json.loads(schema.read_text(encoding="utf-8"))
    with _cluster(binaries, loopback) as (admin, endpoint):
        with psycopg.ClientCursor(admin) as cursor:
            for script in scripts:
                cursor.execute(script)
        async with AsyncExitStack() as stack:
            pool = asyncio.Queue()
            for _ in range(8):
                conn = await stack.enter_async_context(await psycopg.AsyncConnection.connect(**endpoint))
                await conn.execute("set role service_role")
                pool.put_nowait(conn)

            async def rpc(name, payload, **kwargs):
                if name == "history_list":
                    # Only the normal first page. Never interpret user-controlled SQL.
                    filters = {k: v for k, v in payload if k != "created_at"}
                    identity = filters.pop("user_id")
                    fields = "id,created_at,emotions,emotion_details,emotion_strength_avg,memo,memo_action,category,is_secret"
                    if (filters.get("select") != fields or filters.get("offset") != "0"
                            or filters.get("order") != "created_at.desc,id.desc"
                            or filters.get("is_secret", "eq.false") != "eq.false"
                            or set(filters) - {"select", "order", "offset", "limit", "is_secret"}
                            or not re.fullmatch(r"eq[.][a-f0-9-]{36}", identity)
                            or not 1 <= int(filters["limit"]) <= 201):
                        raise ValueError("history-scope")
                    bounds = {v[:3]: v[4:] for k,v in payload if k=="created_at" and v.startswith("gte.")}
                    until = next((v[3:] for k,v in payload if k=="created_at" and v.startswith("lt.")), None)
                    conn = await pool.get()
                    try:
                        async with psycopg.AsyncClientCursor(conn) as cursor:
                            await cursor.execute("""select row_to_json(t) from (
                                select id, created_at, emotions, emotion_details, emotion_strength_avg,
                                       memo, memo_action, category, is_secret from public.emotions
                                where user_id=%s and not is_secret
                                  and created_at>=coalesce(%s::timestamptz,'-infinity')
                                  and created_at<coalesce(%s::timestamptz,'infinity')
                                order by created_at desc,id desc limit %s) t""",
                                [identity[3:], bounds.get("gte"), until, int(filters["limit"])])
                            return httpx.Response(200, json=[row[0] for row in await cursor.fetchall()])
                    finally:
                        pool.put_nowait(conn)

                if name not in _ALLOWED or not all(re.fullmatch(r"p_[a-z0-9_]+", k) for k in payload):
                    raise RuntimeError("unexpected-rpc")
                args = ",".join(f"{key} => %s" for key in payload)
                params = [json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
                          for v in payload.values()]
                conn = await pool.get()
                try:
                    async with psycopg.AsyncClientCursor(conn) as cursor:
                        await cursor.execute(f"select public.{name}({args})", params)
                        data, = await cursor.fetchone()
                    return httpx.Response(200, content=json.dumps(data, ensure_ascii=False),
                                          headers={"content-type": "application/json"})
                finally:
                    pool.put_nowait(conn)

            yield admin, rpc
