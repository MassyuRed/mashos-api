"""Run all optional SQL together; no service credentials or live queries."""
from pathlib import Path
from uuid import uuid4

import pytest

from cutover_fixture import existing, install_sql, script, switch_sql
from test_claim_prepared import expect_error
from test_coexist import model
from test_recovery_model import rows

HERE = Path(__file__).resolve().parent


@pytest.fixture(scope="module")
def combined(model):
    existing(model)
    rows(model, """create table public.report_distribution_user_settings(
        user_id uuid primary key, notification_enabled boolean not null,
        delivery_time_local text not null, timezone_name text not null)""")
    for source in (install_sql(), (HERE/"privacy_model.sql").read_text(),
                   (HERE.parent/"notification_reconcile.sql").read_text()):
        result = script(model, source)
        assert "code" not in result, result
    return model


@pytest.fixture
def db(combined):
    rows(combined, "begin")
    try:
        yield combined
    finally:
        assert "code" not in script(combined, "rollback;")


def test_restore_only_previous_server_functions(db):
    def rights():
        return rows(db, """select oid::regprocedure::text signature,
            has_function_privilege('service_role',oid,'execute') allowed
            from pg_proc where pronamespace='recovery_model'::regnamespace order by 1""")
    before = rights()
    assert sum(not r["allowed"] for r in before) >= 8
    for _ in range(2):
        assert "code" not in script(db, switch_sql(candidate=False))
        assert not any(r["allowed"] for r in rights())
        assert "code" not in script(db, switch_sql(candidate=True))
        assert rights() == before


def test_unresolved_patterns_prevent_rollback(db):
    user = str(uuid4())
    rows(db, "insert into auth.users(id) values($1)", user)
    rows(db, "insert into recovery_model.pattern_rebuild values($1)", user)
    result = script(db, expect_error(switch_sql(candidate=False), "P9920"))
    assert "code" not in result, result


def test_effective_access_matches_catalog(db):
    # Table ACL and policy shapes as inspected on Dec 16, local identities only.
    # auth.uid() is a stand-in for PostgREST's authenticated subject here.
    owner, other, key = (str(uuid4()) for _ in range(3))
    result = script(db, """
        grant usage on schema auth to authenticated;
        create or replace function auth.uid() returns uuid language sql stable as
          $$select nullif(current_setting('offline.uid', true),'')::uuid$$;
        revoke all on public.emotions,public.profiles,public.emlis_input_threads,
          public.web_push_subscriptions from public,anon,authenticated;
        grant select,delete on public.emotions to authenticated;
        create policy fixture_read on public.emotions for select to authenticated
          using ((select auth.uid())=user_id);
        create policy fixture_delete on public.emotions for delete to authenticated
          using ((select auth.uid())=user_id);
        grant select,insert,update,delete on public.mymodel_structure_patterns to anon,authenticated;
        alter table public.mymodel_structure_patterns enable row level security;
    """)
    assert "code" not in result, result
    rows(db,"insert into auth.users(id) values($1),($2)", owner, other)
    rows(db,"insert into public.profiles(id,subscription_tier) values($1,'free')", owner)
    rows(db,"insert into public.emotions(id,user_id,memo) values($1,$2,'架空')",key,owner)
    rows(db,"set local recovery_model.pattern_writer='source'")
    rows(db,"insert into public.mymodel_structure_patterns(user_id,structures) values($1,'{}')", owner)
    rows(db,"set local recovery_model.pattern_writer=''")
    assert rows(db,"select count(*)::int as n from public.mymodel_structure_patterns")==[{"n":1}]
    for active in (False, True):
        outcome = script(db, switch_sql(candidate=active))
        assert "code" not in outcome, outcome
        for actor in (other, owner):
            rows(db,"select set_config('offline.uid',$1,true)",actor)
            assert db.query("select id from public.emotions", [], "authenticated")["rows"] == (
                [{"id":key}] if actor == owner else [])
            for role in ("anon","authenticated"):
                assert db.query("select user_id from public.mymodel_structure_patterns", [],role)["rows"] == []
                assert db.query("delete from public.mymodel_structure_patterns returning true", [],role)["rows"] == []
        rows(db,"select set_config('offline.uid',$1,true)",other)
        assert db.query("delete from public.emotions returning id",[],"authenticated")["rows"] == []
        assert rows(db, """select has_table_privilege('anon','public.emotions','select')
          or has_table_privilege('authenticated','public.emotions','update,insert')
          or has_table_privilege('authenticated','public.profiles','select')
          or has_table_privilege('authenticated','public.web_push_subscriptions','select')
          or has_table_privilege('authenticated','public.emlis_input_threads','select') as exposed""")==[{"exposed":False}]
    rows(db,"select set_config('offline.uid',$1,true)",owner)
    deleted = db.query("delete from public.emotions returning id",[], "authenticated", error_message=True)
    assert deleted.get("rows") == [{"id":key}], deleted
