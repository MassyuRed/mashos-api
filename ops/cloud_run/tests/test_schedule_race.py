"""Race two actual PostgreSQL sessions. Neither session connects to a hosted DB."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time
from uuid import uuid4

import pytest
from test_claim_race import sessions


@pytest.mark.parametrize("unit", ["bundle", "emotion_daily"])
@pytest.mark.parametrize("commit", [True, False], ids=["commit", "rollback"])
def test_fence_concurrent_activation(sessions, unit, commit):
    admin, (first, second) = sessions
    admin.execute("create role anon; create role authenticated;")
    admin.execute(Path(__file__).with_name("schedule_once.sql").read_text())
    for connection in (first, second):
        connection.execute("set role service_role")
    owner, a, b = uuid4(), uuid4(), uuid4()
    def step(conn, token, action):
        return conn.execute("select recovery_model.schedule_step(%s,%s,'2026-11-01',%s,%s)",
                            (owner, unit, token, action)).fetchone()[0]

    assert step(first, a, "prepare") == "prepared"
    with ThreadPoolExecutor(max_workers=1) as tasks:
        with first.transaction(force_rollback=not commit):
            assert step(first, a, "start") == "started"
            future = tasks.submit(step, second, b, "prepare")
            deadline = time.monotonic() + 5
            while not admin.execute("select exists(select from pg_locks where pid=%s and not granted)",
                                    (second.info.backend_pid,)).fetchone()[0]:
                assert time.monotonic() < deadline
                time.sleep(0.01)
        assert future.result(timeout=5) == ("review" if commit else "prepared")
    if commit:
        assert step(second, b, "start") == "review"
        assert step(first, a, "finish") == "done"
    else:
        assert step(first, a, "start") == "review"
        assert step(second, b, "start") == "started"
        assert step(second, b, "finish") == "done"
    assert step(first, uuid4(), "prepare") == "duplicate"
    assert admin.execute("select attempt, state from recovery_model.schedule_receipts").fetchall() == [
        (a if commit else b, "done")]
