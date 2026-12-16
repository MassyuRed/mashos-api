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


@pytest.mark.parametrize("finish", ["commit", "rollback"])
def test_notification_in_doubt_blocks_switch(isolated_backend, finish):
    """Hold a complete native + Web reservation open, without calling a provider."""
    run = isolated_backend
    user, viewer, key = uuid4(), uuid4(), uuid4()
    scripts = [(MIGRATIONS / name).read_text() for name in SOURCES]
    run(BOOT, *map(one_statement, scripts), one_statement(tier_sql()), one_statement(existing_sql(native=True)),
        one_statement(install_sql()),
        f"""insert into auth.users values ('{user}'),('{viewer}');
            insert into public.profiles(id,subscription_tier) values ('{user}','plus'),('{viewer}','free');
            insert into public.myprofile_links values ('{viewer}','{user}');
            insert into public.web_push_subscriptions(owner_id,endpoint,p256dh,auth_secret,vapid_key_id)
              values ('{viewer}','https://push.invalid/fixture',repeat('a',87),repeat('b',22),repeat('c',64));
            set role service_role;
            select public.emlis_save_with_initial('{user}','{key}',
                '{{"created_at":"2026-12-16T05:00:00.123Z","emotions":["平穏"],"memo":"架空の入力",
                   "emotion_details":[{{"type":"平穏","strength":"medium"}}],"notify_followers":true,
                   "is_secret":false,"receive_emlis_questions":false}}');
            update recovery_model.effects set available_at=now()+interval '1 hour' where kind<>'notify';
            do $$ declare task jsonb := public.emlis_effect_take();
              begin
                assert task->>'p_kind'='notify' and task->>'p_input_id'='{key}';
                assert public.emlis_effect_begin_atomic('{key}','notify',(task->>'p_token')::uuid) is not null;
              end $$;""")
    reserve = f"""do $$ declare ok boolean;
        begin
          select public.emlis_queue_notification('{key}',token,
             '[{{"viewer_user_id":"{viewer}","push_enabled":true}}]')
            into ok from recovery_model.effects where input_id='{key}' and kind='notify';
          assert ok is true;
        end $$;"""
    run("begin;", "set local role service_role;", reserve, "prepare transaction 'reserving';")
    run(MARK, one_statement(expect_error(switch_sql(candidate=False), "55P03")),
        """do $$ begin
           assert not exists(select from public.astor_jobs);
           assert not exists(select from public.friend_emotion_feed);
           assert not exists(select from public.web_push_events);
           assert not exists(select from recovery_model.notification_links);
        end $$;""", f"{finish} prepared 'reserving';")
    if finish == "rollback":
        # The reservation never committed. The same live claim may complete it once.
        run("set role service_role;", reserve)
    run("set role service_role;", f"""do $$ declare j public.astor_jobs;
        begin
          assert (select count(*) from public.astor_jobs)=3;
          assert (select count(*) from public.friend_emotion_feed)=1;
          assert (select count(*) from public.web_push_events)=1;
          assert (select count(*) from recovery_model.notification_links)=1;
          assert (select state from recovery_model.effects where kind='notify')='queued';
          update public.astor_jobs set status='running',worker_id='fixture',attempts=1
              where job_type='send_fcm_push_v1' returning * into j;
          assert public.emlis_notification_current(j.job_key,'fixture',j.updated_at,'{user}','{viewer}');
          delete from public.emotions where id='{key}';
          assert not exists(select from recovery_model.notification_links);
          assert not public.emlis_notification_current(j.job_key,'fixture',j.updated_at,'{user}','{viewer}');
        end $$;""")
