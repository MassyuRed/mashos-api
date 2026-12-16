"""Socket-free PostgreSQL 17. Hold a writer's locks across isolated backend restarts."""
from pathlib import Path
from uuid import uuid4

from cutover_fixture import MIGRATIONS, existing_sql, install_sql
from test_claim_prepared import isolated_backend, expect_error
from test_cutover_postgres import BOOT, SOURCES, one_statement
from tier_fixture import tier_sql


def test_privacy_writer_lock_orders(isolated_backend):
    run = isolated_backend
    scripts = [(MIGRATIONS / name).read_text() for name in SOURCES]
    run(BOOT, *map(one_statement,scripts), one_statement(tier_sql()), one_statement(existing_sql(native=True)),
        one_statement(install_sql()), one_statement(Path(__file__).with_name("privacy_model.sql").read_text()),
        "create table public.mock_calculation(input_id uuid, token uuid, revision text); grant select on public.mock_calculation to service_role;")
    for first in ("worker","editor"):
        for operation in ("set is_secret=true", "set memo='訂正'", "delete"):
            owner, key = uuid4(),uuid4()
            run(f"""insert into auth.users values('{owner}');
                insert into public.profiles values('{owner}','free');
                select public.emlis_save_with_initial('{owner}','{key}',
                '{{"created_at":"2026-12-15T23:59:59.123+09:00","emotions":["喜び"],"memo":"架空の例",
                  "is_secret":false,"receive_emlis_questions":false}}');
                update recovery_model.effects set available_at=now()+interval '1 hour';
                update recovery_model.effects set available_at=now() where input_id='{key}' and kind='ingest';
                insert into public.mock_calculation(input_id,token)
                  values('{key}',(public.emlis_effect_take()->>'p_token')::uuid);
                select public.emlis_effect_begin_atomic(input_id,'ingest',token)
                  from public.mock_calculation where input_id='{key}';
                update public.mock_calculation set revision=public.emlis_pattern_snapshot(input_id,token)->>'revision'
                  where input_id='{key}';""")
            commit = f"""(select public.emlis_pattern_commit(input_id,token,revision,
                '{{"example":{{"triggers":[{{"ts":"2026-12-15T23:59:59.123+09:00","is_secret":false,
                  "score":1,"intensity":2,"memo_excerpt":"架空の例"}}],"stats":{{"count":1}}}}}}')
                from public.mock_calculation where input_id='{key}')"""
            edit = ("delete from public.emotions" if operation=="delete" else
                    "update public.emotions "+operation)+f" where id='{key}' and user_id='{owner}';"
            check = f"do $$ begin assert {commit}; end $$;"
            winning = check if first=="worker" else edit
            waiting = edit if first=="worker" else f"perform {commit};"
            run("begin;","set local role service_role;",winning,"prepare transaction 'writing';")
            run("set role service_role;",expect_error(waiting,"55P03"),"reset role;","commit prepared 'writing';")
            if first=="worker":
                run("set role service_role;",edit)
            value = ("(select structures#>>'{example,triggers,0,is_secret}'='true' from "
                     f"public.mymodel_structure_patterns where user_id='{owner}')" if
                     first=="worker" and operation=="set is_secret=true" else
                     f"not exists(select from public.mymodel_structure_patterns where user_id='{owner}' and structures<>'{{}}')")
            run(f"do $$ begin assert not {commit}; assert {value}; end $$;")
