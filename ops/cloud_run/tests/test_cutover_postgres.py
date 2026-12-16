"""PostgreSQL 17.12. Temporary native cluster, no sockets, no hosted objects."""
from uuid import uuid4

import pytest

from cutover_fixture import MIGRATIONS, existing_sql, install_sql, switch_sql
from test_claim_prepared import isolated_backend, expect_error
from tier_fixture import tier_sql

# Q3Database.migrate and its Q2 base, using actual migrations, plus the
# inspected emotions table layout rather than the short unit-test layout.
SOURCES = (
    "20260911020509_emlis_input_threads_q2.sql", "20260911041749_emlis_q3_plan_rounds.sql",
    "20261101010000_emlis_natural_related_context.sql", "20261112080628_emlis_natural_bound_questions.sql",
    "20261112092202_emlis_question_receiving_preference.sql", "20261113041739_emlis_interpretation_correction_history.sql",
    "20261113120241_emlis_frame_feedback_target_context.sql", "20261128074959_emlis_thread_conflict_postgrest.sql",
    "20261201050638_emlis_unlimited_saved_history.sql",
)
# receive_emlis_questions is the twelfth column, added in the fifth migration.
BOOT = """
    create schema auth;
    create role anon;
    create role authenticated;
    create role service_role bypassrls;
    create table auth.users(id uuid primary key);
    create table public.profiles(id uuid primary key references auth.users on delete cascade, subscription_tier text);
    create table public.emotions(
       id uuid primary key default gen_random_uuid(), user_id uuid references auth.users on delete cascade,
       emotions text[], memo text, flower jsonb, created_at timestamp default now(), emotion_details jsonb,
       emotion_strength_avg real, is_secret boolean not null default false, memo_action text, category text[]);
    grant usage on schema public,auth to service_role;
    grant select on auth.users,public.profiles,public.emotions to service_role;
    grant update on public.profiles,public.emotions to service_role;
"""
MARK = "create temp table offline_existing_schema(dummy int);"


def one_statement(value):
    # PostgreSQL single-user -j splits at a blank line after any semicolon,
    # even in a function. Put one space on inner blank lines.
    return "\n".join(line or " " for line in value.splitlines())


@pytest.mark.parametrize("finish", ["commit", "rollback"])
def test_writer_blocks_switch_and_retains_key(isolated_backend, finish):
    run = isolated_backend
    user, old, key, receipt = [uuid4() for _ in range(4)]
    scripts = [(MIGRATIONS / name).read_text() for name in SOURCES]
    run(BOOT, *map(one_statement, scripts), one_statement(tier_sql()), one_statement(existing_sql(native=True)),
        f"""insert into auth.users values ('{user}');
            insert into public.profiles values ('{user}','free');
            insert into public.emotions(id,user_id,memo) values ('{old}','{user}','架空の旧記録');""",
        one_statement(install_sql()),
        "do $$ begin assert not exists(select from recovery_model.jobs); end $$;")
    save = f"""select public.emlis_submit_once('{user}','{key}',
        '{{"created_at":"2026-12-16T00:20:00Z","emotions":["平穏"],"memo":"架空の新記録",
        "is_secret":true,"receive_emlis_questions":false}}','{receipt}',repeat('a',64));"""
    # Keep *one real save* in doubt. It must be entirely present or absent
    # after recovery. This is not concurrent execution of two backends.
    run("begin;", "set local role service_role;", save, "prepare transaction 'pending_save';")
    revert = one_statement(switch_sql(candidate=False))
    run(MARK, one_statement(expect_error(revert, "55P03")),
        "do $$ begin assert has_function_privilege('service_role','public.emlis_initial_take()','execute'); end $$;",
        f"{finish} prepared 'pending_save';")
    if finish == "commit":
        # Committed but undrained: return to the candidate. Explicit user deletion
        # here is a separate case, never an instruction for clearing a real queue.
        run(MARK, one_statement(expect_error(revert, "P9920")),
            f"""do $$ begin
              assert (select count(*) from recovery_model.jobs where input_id='{key}')=1;
              assert (select count(*) from recovery_model.effects where input_id='{key}')=6;
              assert (select is_secret and not receive_emlis_questions from public.emotions where id='{key}');
              assert (select count(*) from recovery_model.receipts where input_id='{key}')=1;
            end $$;""")
        run(f"delete from public.emotions where id='{key}';")
    run(MARK, revert, f"""do $$ begin
          assert not has_function_privilege('service_role','public.emlis_initial_take()','execute');
          assert not has_function_privilege('service_role','recovery_model.emlis_initial_take()','execute');
          assert (select count(*) from public.emotions)=1;
          assert (select memo from public.emotions where id='{old}')='架空の旧記録';
          assert not exists(select from recovery_model.jobs);
          assert not exists(select from recovery_model.effects);
          assert not exists(select from recovery_model.receipts where fingerprint is not null);
          assert (select count(*) from recovery_model.receipts)={int(finish == "commit")};
        end $$;""", one_statement(switch_sql(candidate=True)))
    if finish == "commit":
        run("set role service_role;", save, "reset role;",
            "do $$ begin assert (select count(*) from public.emotions)=1; end $$;")
