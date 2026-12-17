"""Build-time only. Compile test_release_db's local fixtures using the standard library."""
import ast
from hashlib import sha1
import json
from pathlib import Path
import runpy

from ops.cloud_run.live.release_db import HERE, sql

TESTS = HERE.parent / "tests"
MIGRATIONS = HERE.parents[2] / "supabase/migrations"


def _fixture(path, names, **dependencies):
    # As in release/build.py, take just the requested definitions from local
    # modules. Do not import pytest, package test credentials or run test code.
    nodes = ast.parse(path.read_bytes()).body
    selected = [node for node in nodes if isinstance(node, ast.FunctionDef) and node.name in names]
    if [node.name for node in selected] != names or any(node.decorator_list for node in selected):
        raise RuntimeError("fixture definitions changed")
    namespace = dict(__file__=str(path), Path=Path, sha1=sha1, HERE=TESTS, MIGRATIONS=MIGRATIONS, **dependencies)
    exec(compile(ast.Module(body=selected, type_ignores=[]), str(path), "exec"), namespace)
    return namespace[names[-1]]


def write_schema(target: Path):
    definitions = ast.parse((TESTS / "test_cutover_postgres.py").read_bytes()).body
    base = {node.targets[0].id: ast.literal_eval(node.value) for node in definitions
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id in {"BOOT", "SOURCES"}}
    existing = _fixture(
        TESTS / "cutover_fixture.py", ["part", "existing_sql"],
        existing_queue_sql=_fixture(TESTS / "test_aggregate_jobs.py", ["existing_queue_sql"]),
        existing_notifications_sql=runpy.run_path(str(TESTS / "notification_fixture.py"))["existing_notifications_sql"])
    tier = runpy.run_path(str(TESTS / "tier_fixture.py"))["tier_sql"]
    scripts = [
        base["BOOT"], *((MIGRATIONS / name).read_text(encoding="utf-8") for name in base["SOURCES"]),
        tier(), existing(native=True),
        "alter table public.myprofile_links add column created_at timestamptz default now()",
        sql("install"),
    ]
    target.write_text(json.dumps(scripts, ensure_ascii=False), encoding="utf-8")
