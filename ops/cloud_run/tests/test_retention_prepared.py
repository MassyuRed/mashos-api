"""PostgreSQL 17 prepared locks, not simultaneous sessions or hosted writes."""
from pathlib import Path
from uuid import uuid4
import time

import pytest

from test_claim_prepared import isolated_backend, standalone, expect_error
from test_submission_retention import PRUNE, version7


def block(text):
    return "\n".join(line or " " for line in text.splitlines())


@pytest.mark.parametrize("settle", ["commit", "rollback"])
def test_held_submission_and_pruning(standalone, settle):
    run = standalone
    mark = "create temporary table offline_recovery_fixture(dummy int);"
    admin, entry, second = uuid4(), uuid4(), uuid4()
    run(mark, """
      create schema auth;
      create role anon;
      create role authenticated;
      create table auth.users(id uuid primary key);
      alter table public.emotions add column user_id uuid;
      create function public.emlis_saved_initial(actor uuid,entry uuid)
      returns jsonb language sql stable as $$
        select jsonb_build_object('inserted',jsonb_build_object('id',id))
          from public.emotions where user_id=actor and id=entry
      $$;
      create function public.emlis_save_with_initial(actor uuid,entry uuid,body jsonb)
      returns jsonb language plpgsql as $$
      begin
        insert into public.emotions(id,user_id) values (entry,actor);
        return public.emlis_saved_initial(actor,entry);
      end $$;
    """, *(block(Path(__file__).with_name(name).read_text()) for name in
             ("submission_key.sql", "submission_retention.sql")),
        f"insert into auth.users values ('{admin}');")
    issued = time.time_ns() // 1_000_000
    token = version7(issued)
    save = f"public.emlis_submit_once('{admin}','{entry}','{{}}','{token}',repeat('a',64))"
    replay = save.replace(str(entry), str(second))
    run("begin;", f"select {save};", "prepare transaction 'save';")
    run(expect_error(f"perform {replay};", "55P03"), f"{settle} prepared 'save';")
    actual = entry if settle == "commit" else second
    run(f"""do $$ begin
        assert {replay}#>>'{{inserted,id}}'='{actual}';
        assert (select count(*) from public.emotions)=1;
        delete from public.emotions where id='{actual}';
        assert {replay}->>'conflict'='true';
        assert (select input_id is null and fingerprint is null from recovery_model.receipts);
    end $$;""")

    # Age a synthetic tombstone, then hold its row lock during maintenance.
    past = issued - 3*86_400_000
    expired = version7(past)
    run(f"""update recovery_model.receipts set submission_id='{expired}',
        expires_at=to_timestamp({past}/1000.0)+interval '48 hours';""",
        "begin;", "select 1 from recovery_model.receipts for update;", "prepare transaction 'busy';")
    run(mark, block(PRUNE), "do $$ begin assert (select count(*) from recovery_model.receipts)=1; end $$;",
        "commit prepared 'busy';", block(PRUNE), f"""do $$ begin
        assert not exists(select from recovery_model.receipts);
        assert {replay.replace(token, expired)}->>'conflict'='true';
        assert not exists(select from public.emotions);
    end $$;""")
