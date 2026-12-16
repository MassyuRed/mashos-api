"""Two independent PostgreSQL sessions, existing isolated Unix-only fixture."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time
from uuid import UUID, uuid4

from test_claim_race import sessions


def version7(ms):
    return str(UUID(hex=f"{ms:012x}7" + uuid4().hex[13:]))


def test_two_connections_cannot_duplicate_or_revive_a_deleted_input(sessions):
    admin, (first, other) = sessions
    admin.execute("""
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
    """)
    for name in ("submission_key.sql", "submission_retention.sql"):
        admin.execute(Path(__file__).with_name(name).read_text())
    owner, entry = uuid4(), uuid4()
    admin.execute("insert into auth.users values (%s)", (owner,))
    now = admin.execute("select floor(extract(epoch from clock_timestamp())*1000)::bigint").fetchone()[0]
    token = version7(now)

    def submit(connection, identity):
        return connection.execute("select public.emlis_submit_once(%s,%s,'{}',%s,repeat('a',64))",
                                  (owner, identity, token)).fetchone()[0]

    def wait_for_lock():
        deadline = time.monotonic() + 5
        while not admin.execute("select exists (select from pg_locks where pid=%s and not granted)",
                                (other.info.backend_pid,)).fetchone()[0]:
            assert time.monotonic() < deadline
            time.sleep(0.01)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with first.transaction():
            saved = submit(first, entry)
            waiting = pool.submit(submit, other, uuid4())
            wait_for_lock()
        assert waiting.result(timeout=5) == saved
        assert saved["inserted"]["id"] == str(entry)
        first.execute("delete from public.emotions where id=%s", (entry,))
        assert submit(other, uuid4()) == {"conflict": True}

        # A reservation that waited for maintenance must check the watermark
        # again before saving, even when the local DB clock has moved back.
        token = version7(now + 1)
        with first.transaction():
            first.execute("lock table recovery_model.receipts in share mode")
            waiting = pool.submit(submit, other, uuid4())
            wait_for_lock()
            first.execute("update recovery_model.receipt_retention_clock set retired_through=now()+interval '3 days'")
        assert waiting.result(timeout=5) == {"conflict": True}
    assert admin.execute("select count(*) from public.emotions").fetchone() == (0,)
    assert admin.execute("select count(*) from recovery_model.receipts").fetchone() == (1,)
    # A future watermark cannot authorize deleting a receipt ahead of its deadline.
    prune = Path(__file__).with_name("prune_submission_retention.sql").read_text()
    assert admin.execute(prune).fetchone() == (0,)
