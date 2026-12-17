"""Allowlisted, deterministic build for the Tokyo login trial only."""
from pathlib import Path
import hashlib
import runpy
import sys
import tempfile

HERE = Path(__file__).resolve().parent
OLD = runpy.run_path(str(HERE / "delivery_bundle.py"))
STAGE = runpy.run_path(str(HERE / "stage_login.py"))
PKG = OLD["PKG"]
PREFIX = "ops/cloud_run/"
DOCKER = b"""FROM supabase/gotrue:v2.199.0 AS gotrue
FROM postgrest/postgrest:v14.18 AS rest
FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 HOME=/tmp
WORKDIR /trial
COPY --from=gotrue /usr/local/bin/auth /usr/local/bin/auth
COPY --from=gotrue /usr/local/etc/auth/migrations /usr/local/etc/auth/migrations
COPY --from=rest /bin/postgrest /usr/local/bin/postgrest
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt && python -m pip check
COPY ai/ ai/
COPY ops/ ops/
COPY stages/ stages/
COPY supabase/ supabase/
RUN groupadd -g 65532 trial && useradd -r -u 65532 -g trial -d /tmp -s /usr/sbin/nologin trial
USER 65532:65532
RUN --network=none test -z "$(find /trial -writable -print -quit)" && python -IB -c 'import pytest, fastapi, psycopg, uvicorn'
CMD ["python","-IB","ops/cloud_run/login_entry.py"]
"""


def bundle():
    old = OLD["bundle"]()
    with tempfile.TemporaryFile() as archive:
        PKG["write_tar"](old, archive)
        archive.seek(0)
        if hashlib.file_digest(archive, "sha256").hexdigest() != (
                "e65490817252b6a90cf00cac96d9f52db1472527a0cc1777460bc707d895bba0"):
            raise ValueError("unexpected previous bundle")
    files = {name: data for name, data in old.items() if (
        name.startswith(("stages/api/ai/", "ai/tests/", "supabase/migrations/"))
        or (name.startswith(PREFIX+"tests/") and name.endswith(".sql")))}
    with tempfile.TemporaryDirectory() as tmp:
        source = STAGE["stage"](Path(tmp) / "api")
        for f in source.parents[1].rglob("*"):
            if not f.is_file():
                continue
            name = "stages/api/" + f.relative_to(source.parents[2]).as_posix()
            data = f.read_bytes()
            if not name.endswith("/supabase_auth_token_cache.py") and data != files.get(name):
                raise ValueError("unexpected runtime delta")
            files[name] = data
    for name in ("recover_db.py", "recover_entry.py", "rejoin_entry.py", "failover_entry.py",
                 "initial_worker.py", "aggregate_effects.py", "tests/notification_fixture.py",
                 "tests/tier_fixture.py"):
        files[PREFIX+name] = old[PREFIX+name]
    for name in ("login_entry.py", "tokyo_login_auth.py", "tokyo_login_rest.py",
                 "tests/login_store.py", "tests/login_store_check.py", "tests/login_postgrest.py",
                 "tests/login_gotrue.py", "tests/web_graph_data.py", "tests/submission_retention.sql"):
        path = HERE / name
        if not path.is_file() or path.resolve() != path:
            raise ValueError("unexpected test input")
        files[PREFIX+name] = path.read_bytes()
    # Service credential is private to the local PostgREST subprocess. Allow
    # the complete startup plus the 5-minute browser window. No hosted key.
    name = PREFIX+"tests/login_gotrue.py"
    assert files[name].count(b"int(time.time()) + 180}") == 1
    files[name] = files[name].replace(b"int(time.time()) + 180}", b"int(time.time()) + 600}")
    files["Dockerfile"] = DOCKER
    files["requirements.txt"] = b"""fastapi==0.141.1
pydantic==2.13.4
starlette==1.6.0
httpx==0.28.1
pytest==8.4.1
psycopg[binary]==3.3.6
uvicorn==0.52.1
"""
    if any(PKG["SECRET"].search(value) or b"\0" in value for value in files.values()):
        raise ValueError("unexpected trial data")
    return files


if __name__ == "__main__":
    dest = Path(sys.argv[1]).resolve()
    if not __debug__ or dest.suffix != ".tar" or dest.is_relative_to(HERE.parents[1]):
        raise SystemExit("outside repository only")
    files = bundle()
    with dest.open("xb") as stream:
        PKG["write_tar"](files, stream)
    print(PKG["digest"](dest.read_bytes()), len(files))
