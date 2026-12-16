"""Disposable in-memory diary fixture. No SQL, paths or credentials from clients."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import threading


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TESTS = HERE / "tests"
AI_TESTS = ROOT / "ai/tests"


def _install(db, sql):
    db.proc.stdin.write(json.dumps({"sql": sql, "script": True}) + "\n")
    db.proc.stdin.flush()
    result = json.loads(db.proc.stdout.readline())
    if "code" in result or "rows" not in result:
        raise RuntimeError("diary fixture setup failed")


def _schema(db):
    from notification_fixture import existing_notifications_sql
    from tier_fixture import install_tier

    def source(name):
        return (TESTS / (name + ".sql")).read_text(encoding="utf-8")

    # Same order and transaction boundaries as model -> atomic -> combined
    # -> with_feed in test_tokyo_diary_flow. No program staging or test runner.
    db.migrate()
    install_tier(db)
    _install(db, "create temp table offline_recovery_fixture (dummy int)")
    for name in ("recovery_model", "paid_model", "admitted_model", "dispatch",
                 "initial_job_rpc", "coexist", "safety_model"):
        _install(db, source(name))
    _install(db, "\n".join(map(source, ("atomic_save", "submission_key", "effects"))))
    for name in ("post_dispatch", "aggregate_fixture", "aggregate_jobs",
                 "pattern_fixture", "pattern_jobs"):
        _install(db, source(name))
    _install(db, existing_notifications_sql() + "\n" + source("notification_jobs"))


@contextmanager
def database():
    """Yield a fresh Q3 database. Closing the bridge discards the entire fixture."""
    if not __debug__:
        raise RuntimeError("fixture assertions required")
    pkg = Path(os.environ.get("Q2_PGLITE_MODULE", "/db/pglite"))
    if not pkg.is_absolute():
        raise ValueError("absolute PGlite path required")
    metadata = json.loads((pkg / "package.json").read_text(encoding="utf-8"))
    if (metadata.get("name"), metadata.get("version")) != ("@electric-sql/pglite", "0.5.8"):
        raise ValueError("unexpected PGlite package")

    paths = sys.path[:]
    try:
        # Keep any already-selected candidate modules ahead of the clean source.
        sys.path.extend(map(str, (TESTS, AI_TESTS, ROOT / "ai/services/ai_inference")))
        from test_emlis_q3_application import Q3Database

        class IsolatedQ3(Q3Database):
            def __init__(self, process):
                self.lock = threading.Lock()
                self.proc = process

        # Use the Q2 bridge directly so its environment never inherits the
        # caller's transport settings. Never accept a checkpoint or a DB URL.
        env = {"PATH": os.environ.get("PATH", os.defpath), "Q2_PGLITE_MODULE": str(pkg)}
        with subprocess.Popen(["node", str(AI_TESTS / "helpers/emlis_q2_postgres.cjs")],
                              env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, encoding="utf-8") as proc:
            try:
                if json.loads(proc.stdout.readline()) != {"ready": True}:
                    raise RuntimeError("diary bridge unavailable")
                db = IsolatedQ3(proc)
                _schema(db)
                yield db
            finally:
                try:
                    proc.stdin.close()
                    proc.wait(timeout=10)
                finally:
                    if proc.poll() is None:
                        proc.kill()
    finally:
        sys.path[:] = paths
