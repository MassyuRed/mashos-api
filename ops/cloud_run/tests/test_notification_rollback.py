"""The 840c2559 worker can claim a stale FCM job twice. No actual push or DB."""
import __future__
import ast
import asyncio
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace

import httpx

OPS = Path(__file__).resolve().parents[1]


def test_reverting_worker_must_exclude_pending_push(monkeypatch, tmp_path):
    staging = runpy.run_path(str(OPS / "stage.py"))
    legacy, candidate = tmp_path / "old", tmp_path / "new"
    for folder in (legacy, candidate):
        staging["stage"](OPS.parents[1], "worker", folder, candidate=folder == candidate)
    old, new = [f / staging["INFERENCE"] for f in (legacy, candidate)]
    scope = runpy.run_path(str(old / "astor_job_types.py"))
    settings = {"ASTOR_WORKER_JOB_TYPES": "snapshot_generate_v1"}
    scope["os"] = SimpleNamespace(getenv=settings.get)
    tree = ast.parse((old / "astor_worker.py").read_bytes())
    tree.body = [fn for fn in tree.body if isinstance(fn, ast.FunctionDef) and fn.name in
                 {"_env_bool", "_parse_job_types", "_merge_required_job_types", "_resolve_worker_job_types"}]
    exec(compile(tree, "<old-worker>", "exec", flags=__future__.annotations.compiler_flag), scope)
    unsafe = scope["_resolve_worker_job_types"]()
    assert set(scope["PUSH_JOB_TYPES"]) <= set(unsafe)
    settings["ASTOR_WORKER_INCLUDE_REQUIRED_JOB_TYPES"] = "false"
    isolated = scope["_resolve_worker_job_types"]()
    assert isolated == ["snapshot_generate_v1"]

    row = dict(job_type="send_fcm_push_v1", job_key="fcm_push:emotion_log_once:" + "a" * 64,
               user_id="synthetic", status="running", attempts=1, max_attempts=1,
               started_at="2000-01-01T00:00:00Z", updated_at="2000-01-01T00:00:00Z")

    async def read(path, *, params, **kwargs):
        match = (params["status"] == "eq." + row["status"]
                 and '"' + row["job_type"] + '"' in params["job_type"])
        return httpx.Response(200, json=[row] if match else [])

    async def write(path, *, params, json, **kwargs):
        if not all(value == "eq." + str(row[key]) for key, value in params.items()):
            return httpx.Response(200, json=[])
        row.update(json)
        return httpx.Response(200, json=[row])

    monkeypatch.setitem(sys.modules, "astor_job_types", SimpleNamespace(**scope))
    monkeypatch.setitem(sys.modules, "analysis_job_progress",
                        SimpleNamespace(MapJobClaimChanged=Exception, MapJobClaimUnavailable=Exception))
    monkeypatch.setitem(sys.modules, "supabase_client", SimpleNamespace(
        ensure_supabase_config=lambda: None, sb_get=read, sb_patch=write, sb_post=None, sb_post_rpc=None))
    original, patched = [runpy.run_path(str(f / "astor_job_queue.py")) for f in (old, new)]

    async def scenario():
        stale = original["requeue_stale_running_jobs"]
        take = original["fetch_next_queued_job"]
        assert await stale(job_types=isolated) == 0
        assert await stale(job_types=unsafe) == 1
        assert row["status"] == "queued" and row["last_error"] == "stale_running_requeued"
        assert await take(job_types=isolated) is None
        task = await take(job_types=unsafe)
        assert task.attempts == task.max_attempts == 1
        before = dict(row)
        claim = dict(job_key=task.job_key, worker_id="synthetic", attempts=task.attempts, candidate=task)
        assert (await original["claim_job"](**claim)).attempts == 2
        row.update(before)
        assert await patched["claim_job"](**claim) is None
        assert row["status"] == "failed" and row["last_error"] == "emotion_delivery_unconfirmed"
        assert await take(job_types=unsafe) is None
        assert await original["claim_job"](**claim) is None

    asyncio.run(scenario())
