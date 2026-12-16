"""Native PostgreSQL 17 adapter for the disposable restart rehearsal only.

The caller owns a connection to the dedicated empty instance. No URL, network
listener, user-provided SQL or connection credentials are configured here.
"""
from datetime import date, datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import re
import runpy
import threading
from uuid import UUID

import psycopg
from psycopg.rows import dict_row


HERE = Path(__file__).resolve().parent
TESTS = HERE / "tests"
MIGRATIONS = HERE.parents[1] / "supabase/migrations"
SOURCES = (
    "20260911020509_emlis_input_threads_q2.sql",
    "20260911041749_emlis_q3_plan_rounds.sql",
    "20261101010000_emlis_natural_related_context.sql",
    "20261112080628_emlis_natural_bound_questions.sql",
    "20261112092202_emlis_question_receiving_preference.sql",
    "20261113041739_emlis_interpretation_correction_history.sql",
    "20261113120241_emlis_frame_feedback_target_context.sql",
    "20261128074959_emlis_thread_conflict_postgrest.sql",
    "20261201050638_emlis_unlimited_saved_history.sql",
)

# Same stripped-down Q2 schema as helpers/emlis_q2_postgres.cjs. A managed
# PostgreSQL admin can create ordinary roles but cannot grant BYPASSRLS.
BOOT = """
    create schema auth;
    create role anon nologin;
    create role authenticated nologin;
    create role service_role nologin;
    grant anon, authenticated, service_role to current_user with set true, inherit false;
    create table auth.users(id uuid primary key);
    create table public.profiles(id uuid primary key references auth.users on delete cascade, subscription_tier text);
    create table public.emotions(id uuid primary key, user_id uuid references auth.users on delete cascade,
        created_at timestamp, memo text, memo_action text, category text[], emotions text[], emotion_details jsonb);
    grant usage on schema public,auth to service_role;
    grant select on auth.users,public.profiles,public.emotions to service_role;
    grant update on public.profiles,public.emotions to service_role;
"""

# Limit service identity visibility to these trial tables. SQL grants still
# determine which operations are possible. Keep all RLS switches enabled.
RLS = (
    "public.emlis_input_threads", "public.emlis_thread_events", "public.emlis_frame_feedback",
    "public.astor_jobs", "public.mymodel_structure_patterns", "public.friend_emotion_feed",
    "public.follow_author_visibility_overrides", "public.user_blocks",
    "public.web_push_subscriptions", "public.web_push_events", "public.web_push_deliveries",
    "recovery_model.attempt_stages", "recovery_model.notification_links",
)


def _value(v):
    if isinstance(v, (UUID, Decimal)):
        return str(v)
    if isinstance(v, date):
        if not isinstance(v, datetime):
            v = datetime.combine(v, datetime.min.time())
        # The timestamp-without-zone diary column stores UTC, irrespective
        # of the local clock on the host where the adapter is running.
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return v.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    if isinstance(v, bytes):
        return {str(i): b for i, b in enumerate(v)}
    raise TypeError("unsupported result")


def _bind(sql, params):
    # The fixed Q3 queries use $1..$n, possibly repeated. Convert only the
    # markers into psycopg placeholders. No parameter text is spliced into SQL.
    positions = []

    def marker(m):
        positions.append(int(m[1]) - 1)
        return "%s"

    statement = re.sub(r"\$([0-9]+)", marker, sql.replace("%", "%%"))
    if set(positions) != set(range(len(params))):
        raise ValueError("unexpected trial argument count")
    values = [json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else v for v in params]
    return statement, [values[i] for i in positions]


class Db:
    def __init__(self, conn):
        if not conn.autocommit or conn.info.server_version // 10000 != 17:
            raise ValueError("requires an autocommit PostgreSQL 17 connection")
        self.conn = conn
        self.lock = threading.RLock()

    def script(self, sql):
        """Run trusted local fixture DDL only. Keep the connection usable after an injected failure."""
        with self.lock:
            try:
                with psycopg.ClientCursor(self.conn) as cur:
                    cur.execute(sql)
            except psycopg.Error:
                self.conn.rollback()
                raise

    def query(self, sql, params=(), role=None, *, error_message=False):
        if role not in (None, "anon", "authenticated", "service_role"):
            raise ValueError("unexpected fixture role")
        statement, args = _bind(sql, params)
        try:
            with self.lock, self.conn.transaction(), psycopg.ClientCursor(self.conn, row_factory=dict_row) as cur:
                if role is not None:
                    cur.execute(psycopg.sql.SQL("set local role {}").format(psycopg.sql.Identifier(role)))
                cur.execute(statement, args)
                rows = cur.fetchall() if cur.description else []
                return {"rows": json.loads(json.dumps(rows, default=_value, allow_nan=False))}
        except psycopg.Error as exc:
            if not exc.sqlstate:
                raise
            result = {"code": exc.sqlstate}
            if error_message:
                result["message"] = exc.diag.message_primary
                if exc.sqlstate == "PGRST":
                    result["detail"] = exc.diag.message_detail
            return result

    async def rpc(self, *args, **kwargs):
        from test_emlis_q3_application import Q3Database
        return await Q3Database.rpc(self, *args, **kwargs)

    def _install(self):
        def source(name):
            return (TESTS / (name + ".sql")).read_text(encoding="utf-8")

        self.script(BOOT)
        for name in SOURCES:
            self.script((MIGRATIONS / name).read_text(encoding="utf-8"))
        self.script(runpy.run_path(str(TESTS / "tier_fixture.py"))["tier_sql"]())
        for name in ("recovery_model", "paid_model", "admitted_model", "dispatch",
                     "initial_job_rpc", "coexist", "safety_model", "atomic_save", "submission_key",
                     "effects", "post_dispatch", "aggregate_fixture", "aggregate_jobs",
                     "pattern_fixture", "pattern_jobs"):
            self.script(source(name))
        self.script(runpy.run_path(str(TESTS / "notification_fixture.py"))["existing_notifications_sql"]())
        self.script(source("notification_jobs"))
        for table in RLS:
            self.script(f"create policy trial_service on {table} to service_role using (true) with check (true)")
        self.script("""
            revoke all on all functions in schema recovery_model from public,anon,authenticated;
            grant execute on all functions in schema recovery_model to service_role;
            comment on schema recovery_model is 'emlis disposable restart trial v1';
        """)

    def prepare(self, first: bool):
        """Bootstrap once. On reconnect never create, replace or regrant persisted objects."""
        if type(first) is not bool:
            raise TypeError("explicit first flag required")
        with self.lock:
            self.script("set time zone 'UTC'")
            if first:
                empty = self.conn.execute("""
                    select not exists(select from pg_namespace where nspname in
                        ('auth','recovery_model','moderation_internal'))
                       and not exists(select from pg_roles where rolname in ('anon','authenticated','service_role'))
                       and not exists(select from pg_class where relnamespace='public'::regnamespace
                           and relkind in ('r','p','f'))
                """).fetchone()
                if empty != (True,):
                    raise ValueError("requires an empty dedicated trial")
            self.script("create temp table offline_recovery_fixture(dummy int)")
            if first:
                self._install()
            ready = self.conn.execute("""
                select obj_description(to_regnamespace('recovery_model'), 'pg_namespace')
                           = 'emlis disposable restart trial v1'
                    and to_regclass('public.emotions') is not null
                    and to_regclass('recovery_model.receipts') is not null
                    and to_regclass('recovery_model.notification_links') is not null
                    and not exists(select from pg_roles where rolname in ('anon','authenticated','service_role')
                        and (rolsuper or rolbypassrls or rolcanlogin))
            """).fetchone()
            if ready != (True,):
                raise ValueError("wrong or incomplete restart fixture")
            # Set this only after bootstrap, so recovery_model.sql and
            # atomic_save.sql install their original Q3 fixture columns.
            self.script("create temp table offline_existing_schema(dummy int)")
