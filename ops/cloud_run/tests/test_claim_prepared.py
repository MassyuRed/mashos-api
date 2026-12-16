"""Offline PostgreSQL 17 lock checks. Each backend exits before the next starts.

A prepared transaction retains locks between invocations. This tests contention,
commit and rollback, not simultaneous sessions or a production migration.
"""
import os
from pathlib import Path
import subprocess
import tempfile
from uuid import uuid4

import pytest


@pytest.fixture
def isolated_backend():
    location = os.getenv("EMLIS_STANDALONE_PG_BIN")
    if not location:
        pytest.skip("Set EMLIS_STANDALONE_PG_BIN to opt in to an isolated PostgreSQL test")
    binaries = Path(location).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="emlis-standalone-") as root:
        env = {"HOME": root, "PATH": os.defpath, "LC_ALL": "C"}
        data = Path(root) / "data"
        subprocess.run([binaries / "initdb", "-D", data, "-U", "fixture", "-A", "trust",
                        "--no-locale", "-E", "UTF8", "--no-sync"], cwd=root, env=env,
                       timeout=30, check=True, stdout=subprocess.DEVNULL)

        def run(*statements):
            # In -j mode a semicolon followed by an empty line ends an input.
            # A backend can exit successfully even when individual SQL failed.
            sql = "\n\n".join(s.strip() for s in statements) + "\n\nselect 1 as finished;\n\n"
            result = subprocess.run([
                binaries / "postgres", "--single", "-j", "-D", data,
                "-c", "listen_addresses=", "-c", "unix_socket_directories=",
                "-c", "jit=off", "-c", "max_prepared_transactions=2",
                "-c", "lock_timeout=200ms", "-c", "plpgsql.check_asserts=on", "postgres",
            ], input=sql, cwd=root, env=env, check=True, text=True, timeout=15, capture_output=True)
            assert not any(level in result.stderr for level in ("ERROR:", "FATAL:", "PANIC:")), result.stderr
            assert 'finished = "1"' in result.stdout, result.stdout

        yield run


@pytest.fixture
def standalone(isolated_backend):
    run = isolated_backend
    run("""
        create role service_role;
        create temporary table offline_recovery_fixture(dummy int);
        create table public.emotions(id uuid primary key);
        create table public.emlis_input_threads(id uuid primary key,
            original_emotion_id uuid unique references public.emotions);
        create table public.emlis_thread_events(thread_id uuid references public.emlis_input_threads,
            kind text, payload jsonb);
    """, Path(__file__).with_name("recovery_model.sql").read_text(encoding="utf-8"))
    return run


def expect_error(statement, code):
    return f"""
        do $$ begin
            {statement}
            raise exception 'Expected SQLSTATE {code}';
        exception when sqlstate '{code}' then null;
        end $$;
    """


@pytest.mark.parametrize("finish", ["commit", "rollback"])
def test_prepared_claim_and_dispatch(standalone, finish):
    run = standalone
    key, other, thread = uuid4(), uuid4(), uuid4()
    job = f"from recovery_model.jobs where input_id='{key}'"
    claim = f"recovery_model.claim('{key}')"

    def expire(input_id):
        return f"update recovery_model.jobs set expires_at=now()-interval '1 hour' where input_id='{input_id}';"

    run(f"insert into public.emotions values ('{key}'), ('{other}');")
    for stage in ("initial", "expired"):
        run("begin;", f"do $$ begin assert {claim} is not null; end $$;",
            "prepare transaction 'claim';")
        # A second process sees the pending lock. An unrelated input is free.
        run("do $$ begin assert exists(select from pg_prepared_xacts where gid='claim'); end $$;",
            expect_error(f"perform {claim};", "55P03"),
            f"do $$ begin assert recovery_model.claim('{other}') is not null; end $$;",
            f"{finish} prepared 'claim';")
        if finish == "rollback":
            run(f"do $$ begin assert {claim} is not null; end $$;")
        run(f"do $$ begin assert {claim} is null; end $$;")
        if stage == "initial":
            run(f"create table old_lease as select token {job};", expire(key), expire(other))

    own = f"select set_config('recovery_model.token',(select token::text {job}),false);"
    admit = f"insert into public.emlis_input_threads values ('{thread}', '{key}');"
    start = f"""insert into public.emlis_thread_events values
        ('{thread}', 'OPERATION', '{{"stage":"NATURAL_REPLY_CALL_STARTED"}}');"""
    run("select set_config('recovery_model.token',(select token::text from old_lease),false);",
        expect_error(admit, "P9901"))
    run(own, admit)
    run(own, "begin;", start, "prepare transaction 'dispatch';")
    run(own, expect_error(start, "55P03"),
        "do $$ begin assert not exists(select from public.emlis_thread_events); end $$;",
        f"{finish} prepared 'dispatch';")
    if finish == "rollback":
        run(own, start)
    run(own, expect_error(start, "P9901"), expire(key),
        f"""do $$ begin
            assert {claim} is null;
            assert (select state {job})='call_started';
            assert (select count(*) from public.emlis_thread_events)=1;
            assert not exists(select from pg_prepared_xacts);
        end $$;""")
