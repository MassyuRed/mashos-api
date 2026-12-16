"""Native concurrent privacy/analysis writes. New temporary Unix-socket-only cluster."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import time
from uuid import uuid4

import pytest

from test_claim_race import sessions


def compile_privacy():
    from cutover_fixture import MIGRATIONS, existing_sql, install_sql
    from test_cutover_postgres import BOOT, SOURCES
    from tier_fixture import tier_sql

    return "\n".join([
        BOOT.replace("create role service_role", "alter role service_role"),
        *((MIGRATIONS / name).read_text(encoding="utf-8") for name in SOURCES),
        tier_sql(), existing_sql(native=True), install_sql(),
        Path(__file__).with_name("privacy_model.sql").read_text(encoding="utf-8"),
    ])


def test_native_source_and_pattern_order(sessions):
    import psycopg
    from psycopg.types.json import Jsonb

    # sessions creates and destroys a private, socket-only, isolated cluster.
    admin, _ = sessions
    assert admin.info.host.startswith("/tmp/emlis-pg-")
    assert admin.execute("show listen_addresses").fetchone() == ("",)
    admin.execute("create database isolated_patterns")
    with ExitStack() as clients, ThreadPoolExecutor(max_workers=1) as pool:
        def local():
            return clients.enter_context(psycopg.connect(
                host=admin.info.host, port=admin.info.port, user="fixture", dbname="isolated_patterns",
                autocommit=True, options="-c statement_timeout=15000", connect_timeout=2))
        db, editor, worker = local(), local(), local()
        assert editor.info.backend_pid != worker.info.backend_pid
        compiled = Path(__file__).with_name("compiled_privacy.sql")
        db.execute(compiled.read_text(encoding="utf-8") if compiled.is_file() else compile_privacy())
        for client in (editor, worker):
            client.execute("set role service_role")

        def wait_on(blocked, holder):
            start = time.monotonic()
            while not db.execute("select %s=any(pg_blocking_pids(%s))",
                                 (holder.info.backend_pid,blocked.info.backend_pid)).fetchone()[0]:
                assert time.monotonic()-start < 5, "competing writer did not wait"
                time.sleep(.01)

        for first in ("editor", "worker"):
            for operation in ("set is_secret=true", "set memo='訂正'", "delete"):
                owner, key = uuid4(), uuid4()
                db.execute("insert into auth.users values(%s)", (owner,))
                db.execute("insert into public.profiles values(%s,'free')", (owner,))
                stamp = "2026-12-15T23:59:59.123+09:00"
                editor.execute("select public.emlis_save_with_initial(%s,%s,%s)", (owner,key,Jsonb({
                    "memo":"架空の例","created_at":stamp,"emotions":["喜び"],"is_secret":False,
                    "receive_emlis_questions":False})))
                # Isolate the one ingest claim per iteration.
                db.execute("update recovery_model.effects set available_at=now()+interval '1 hour'")
                db.execute("update recovery_model.effects set available_at=now() where input_id=%s and kind='ingest'",
                           (key,))
                token = worker.execute("select public.emlis_effect_take()->>'p_token'").fetchone()[0]
                assert worker.execute("select public.emlis_effect_begin_atomic(%s,'ingest',%s)",
                                      (key,token)).fetchone()[0]
                revision = worker.execute("select public.emlis_pattern_snapshot(%s,%s)->>'revision'",
                                          (key,token)).fetchone()[0]
                computed = {"example": {"triggers":[{"ts":stamp,"is_secret":False,
                            "score":1,"intensity":2,"memo_excerpt":"架空の例"}],"stats":{"count":1}}}

                def commit():
                    return worker.execute("select public.emlis_pattern_commit(%s,%s,%s,%s)",
                                          (key,token,revision,Jsonb(computed))).fetchone()[0]

                def edit():
                    command = "delete from public.emotions" if operation=="delete" else "update public.emotions "+operation
                    return editor.execute(command+" where id=%s and user_id=%s", (key,owner)).rowcount == 1

                if first == "worker":
                    with worker.transaction():
                        assert commit()
                        result = pool.submit(edit)
                        wait_on(editor,worker)
                    assert result.result(timeout=8)
                else:
                    with editor.transaction():
                        assert edit()
                        result = pool.submit(commit)
                        wait_on(worker,editor)
                    assert not result.result(timeout=8)
                row = db.execute("select structures from public.mymodel_structure_patterns where user_id=%s",
                                 (owner,)).fetchone()
                if first=="worker" and operation=="set is_secret=true":
                    assert row[0]["example"]["triggers"][0]["is_secret"] is True
                else:
                    assert not row or not row[0]
                assert not commit()
