"""Rehearsal only. Uses Q3Database's local WASM process, never a DB URL or a dump."""
import json
from pathlib import Path

from notification_fixture import existing_notifications_sql
from test_aggregate_jobs import existing_queue_sql
from test_recovery_model import rows

HERE = Path(__file__).resolve().parent
MIGRATIONS = HERE.parents[2] / "supabase/migrations"
LAYERS = ("recovery_model", "paid_model", "admitted_model", "dispatch", "initial_job_rpc",
          "coexist", "safety_model", "atomic_save", "submission_key", "submission_retention", "effects",
          "post_dispatch", "aggregate_jobs", "pattern_jobs", "notification_jobs")
# pg_proc.prosrc comparisons from the 2026-12-16 read-only catalog query.
# Detect drift in these bodies only. This is not a signature for a database.
BODIES = {
    "lock_pair": "2c94afd1010536b3eda97de37d4df6a5",
    "emotion_notification_recipients_allowed": "72a77fd90e3eda4a7f3fab00a641183e",
    "moderation_blocked_user_ids_v1": "03e3412e6fd91e415bc3bb9f2c0083a3",
    "web_push_enqueue_event": "6971416feb1c313a3a9c844aa9f5f36e",
    "web_push_from_emotion_log": "ba9a54ac51fbb4a84a6d0244d16a00c4",
    "web_push_from_native_job": "26683c2c6873a3f599433bf46b44a0ff",
    "analysis_observed_invalidate": "9cde78bbe6a39332fb4e46303207430e",
    "emlis_parent_source": "43ecc2ca0f00346fc6d5aa554087eaf1",
    "emlis_parent_visible": "a6c7fc45007d044e2cee09f79fe96b30",
    "emlis_thread_archive_legacy_context": "e449f4e8d3a1238307c22047b6095a5a",
    "emlis_thread_archive_natural_context": "20621ca1601fa9ae458732703418e92d",
    "emlis_thread_commit": "06719a169017588246612be60e01bf16",
    "emlis_thread_context": "b4763e329e9de45b8952b484c648c21d",
    "emlis_thread_history_read": "c143dbca1d589cf7e51a59d0cae80a44",
    "emlis_thread_read": "dc327701cec7931abd79576a30babf3f",
    "emlis_thread_related_context": "dea0da6ac9f2741277975ec5f3cecca2",
    "subscription_effective_tier": "3dbb44e8a6e47a3c7b42db53f243483e",
    "analysis_if_source_deleted": "5d385c93e7a85567ce0448c384551af2",
    "analysis_map_correction_source_deleted": "67789358ba5eb93f00f105ca99b2794f",
    "clear_map_stage_resume": "429e2c336b941a1719fd25001f7d6d51"
}
READ = ("emlis_saved_initial", "emlis_read_submission")
WRITE = ("emlis_initial_ready", "emlis_initial_take", "emlis_initial_job_commit",
         "emlis_interactive_job_commit", "emlis_save_with_initial", "emlis_submit_once",
         "emlis_effect_take", "emlis_effect_begin", "emlis_effect_finish", "emlis_queue_aggregate",
         "emlis_effect_begin_atomic", "emlis_pattern_snapshot", "emlis_pattern_commit",
         "emlis_queue_notification", "emlis_notification_current")
TRIGGERS = {
    "emlis_input_threads": ("fixture_fence", "fixture_fence_update", "fixture_finish_question"),
    "emlis_thread_events": ("fixture_event", "fixture_interactive", "fixture_track_stage"),
}


def script(db, sql):
    with db.lock:
        db.proc.stdin.write(json.dumps({"sql": sql, "script": True}) + "\n")
        db.proc.stdin.flush()
        return json.loads(db.proc.stdout.readline())


def part(file, start, end):
    source = (MIGRATIONS / file).read_text(encoding="utf-8")
    pos = source.index(start)
    return source[pos:source.index(end, pos)]


def existing_sql(*, native=False):
    # Complete the stripped-down Q3 test schema *before* any cutover.
    # Name-based input columns. The order of columns in this fixture is different.
    # Only the columns accessed by each analysis trigger are simulated on its targets.
    base = """
        create temp table offline_recovery_fixture(dummy int);
        create temp table offline_existing_schema(dummy int);
        alter table public.emotions
            alter column id set default gen_random_uuid(),
            alter column created_at set default now(),
            add column is_secret boolean not null default false,
            add column emotion_strength_avg real, add column flower jsonb;
        alter table public.emotions enable row level security;
        alter table public.profiles enable row level security;
        alter table public.subscription_entitlements enable row level security;
        grant select,insert,update,delete on public.emotions,public.profiles,
            public.subscription_entitlements to service_role;
        grant select,delete on public.emotions to authenticated;
        create table public.analysis_observed_artifacts(user_id uuid, source_profile text,
            period_start timestamptz,period_end timestamptz,report_type text,private_evidence jsonb);
        create table public.analysis_if_scenario_sets(id uuid primary key,user_id uuid,
            source_record_refs jsonb, storage jsonb, operation_material jsonb, provider_receipt jsonb,
            base_projection jsonb, base_private_evidence jsonb, call_token uuid, deleted_at timestamptz);
        create table public.analysis_saved_route_intents(scenario_set_id uuid,storage jsonb,
            deleted_at timestamptz);
        create table public.analysis_map_interpretation_corrections(user_id uuid, target_context jsonb);
    """ + part("20261101080144_cumulative_watashi_map.sql",
               "create or replace function public.analysis_observed_invalidate()", "revoke all on function") + part(
        "20261003134440_analysis_observed_artifacts.sql",
        "create trigger analysis_emotions_changed", "revoke all on function") + part(
        "20261114120000_analysis_if_route_artifacts.sql",
        "create function public.analysis_if_source_deleted()", "revoke all on function") + part(
        "20261114132000_analysis_map_interpretation_corrections.sql",
        "create function public.analysis_map_correction_source_deleted()", "-- p_members") + """
        revoke all on function public.analysis_observed_invalidate(),
            public.analysis_map_correction_source_deleted() from public,anon,authenticated,service_role;
        revoke all on function public.analysis_if_source_deleted() from public,anon,authenticated;
        grant execute on function public.analysis_if_source_deleted() to service_role;
    """ + existing_queue_sql() + (HERE / "pattern_fixture.sql").read_text() + existing_notifications_sql() + """
        grant delete on public.astor_jobs to service_role;
        -- Public functions are granted to these roles by default in the inspected project.
        alter default privileges in schema public grant execute on functions to anon,authenticated,service_role;
    """
    if native:
        # Native bootstrap already declares the twelve columns in catalog order.
        base = base[:base.index("alter table public.emotions")] + base[base.index(
            "alter table public.emotions enable row level security;"):]
    return base


def existing(db):
    result = script(db, existing_sql())
    assert "code" not in result, result
    found = rows(db, """select proname, md5(prosrc) as checksum from pg_proc
            where pronamespace in ('public'::regnamespace,'analysis_history_internal'::regnamespace,
                                   'moderation_internal'::regnamespace)
            and proname=any($1::text[])""", list(BODIES))
    assert len(found) == len(BODIES) and {x["proname"]: x["checksum"] for x in found} == BODIES, found


def install_sql(*, interrupt=False):
    # Merge all experiment layers into one statement. Neither early unit-test
    # enrollment nor extra input columns nor grants are applied to the existing DB.
    blocks = []
    for name in LAYERS:
        layer = (HERE / (name + ".sql")).read_text(encoding="utf-8")
        assert layer.count("\nbegin;") == 1 and layer.count("\ncommit;") == 1
        blocks.append(layer.split("\nbegin;", 1)[1].rsplit("\ncommit;", 1)[0])
    return """
    do $batch$
    begin
      if to_regclass('pg_temp.offline_existing_schema') is null then
        raise exception 'Isolated pre-existing fixture required';
      end if;
      set local lock_timeout='1s';
      lock table public.emotions,public.emlis_input_threads,public.emlis_thread_events,
        public.astor_jobs in share row exclusive mode;
      if exists (select from public.emlis_input_threads where active_attempt_id is not null)
        or exists (select from public.astor_jobs where status='running') then
        raise exception 'Drain before installation' using errcode='P9920';
      end if;
      if exists (select from pg_proc where pronamespace='public'::regnamespace
          and proname=any(array""" + repr(list(READ + WRITE)) + """)) then
        raise exception 'Name already used' using errcode='P9921';
      end if;
    """ + "\n".join(blocks) + """
      revoke all on schema recovery_model from public,anon,authenticated;
      revoke all on all functions in schema recovery_model from public,anon,authenticated;
      grant execute on all functions in schema recovery_model to service_role;
      alter table recovery_model.jobs enable row level security;
      alter table recovery_model.missed enable row level security;
      alter table recovery_model.effects enable row level security;
      alter table recovery_model.unplanned enable row level security;
      alter table recovery_model.receipts enable row level security;
    """ + ("raise exception 'Injected install failure' using errcode='P9922';" if interrupt else "") + """
    end $batch$;
    """


def switch_sql(*, candidate, interrupt=False):
    # A stopped fleet is a prerequisite. No attempt to stop cloud processes here.
    # Keep only the two read endpoints on rollback. The lease-scoped snapshot
    # is operational, not part of fallback receipt recovery.
    web = (HERE / "web_push_state.sql").read_text(encoding="utf-8")
    mode = "enable" if candidate else "disable"
    toggle = "\n".join(f"alter table public.{table} {mode} trigger {trigger};"
                       for table, names in TRIGGERS.items() for trigger in names)
    # Keep operator-only procedures inaccessible across rollback and resume.
    # A new routine cannot inherit a paused routine's rights.
    helpers = """
      if to_regclass('recovery_model.paused_helpers') is null then
        raise exception 'No paused helpers' using errcode='P9920';
      end if;
      for endpoint in select p.oid::regprocedure from pg_proc p
        join recovery_model.paused_helpers h on h.helper=p.oid
        where p.pronamespace='recovery_model'::regnamespace loop
          execute format('grant execute on function %s to service_role',endpoint);
      end loop;
      drop table recovery_model.paused_helpers;
    """ if candidate else """
      if to_regclass('recovery_model.pattern_rebuild') is not null then
        lock table recovery_model.pattern_rebuild in share row exclusive mode;
        if exists (select from recovery_model.pattern_rebuild) then
          raise exception 'Pending pattern review' using errcode='P9920';
        end if;
      end if;
      create table recovery_model.paused_helpers(helper oid primary key);
      alter table recovery_model.paused_helpers enable row level security;
      revoke all on recovery_model.paused_helpers from public,anon,authenticated,service_role;
      insert into recovery_model.paused_helpers select oid from pg_proc
        where pronamespace='recovery_model'::regnamespace
          and has_function_privilege('service_role',oid,'execute');
      revoke execute on all functions in schema recovery_model from service_role;
    """
    change = ("grant execute on function %s to service_role" if candidate else
              "revoke execute on function %s from service_role")
    return """
    do $switch$
    declare
      endpoint regprocedure;
      targets integer := 0;
    begin
      if to_regclass('pg_temp.offline_existing_schema') is null then
        raise exception 'Isolated pre-existing fixture required';
      end if;
      set local lock_timeout='1s';
      lock table public.emotions,public.emlis_input_threads,public.emlis_thread_events,
        public.mymodel_structure_patterns,public.friend_emotion_feed,public.web_push_subscriptions,
        public.web_push_events,public.web_push_deliveries,public.astor_jobs,recovery_model.notification_links,
        recovery_model.jobs,recovery_model.effects,recovery_model.missed,
        recovery_model.unplanned,recovery_model.receipts in share row exclusive mode;
      if exists (select from public.emlis_input_threads where active_attempt_id is not null)
        or exists (select from recovery_model.jobs where state<>'done')
        or exists (select from recovery_model.effects where state not in ('processed','skipped','queued'))
        or exists (select from recovery_model.missed)
        or exists (select from recovery_model.unplanned)
        or (select blocked from (""" + web + """) as deliveries)
        or exists (select from public.astor_jobs where status='running'
          or (job_type in ('send_fcm_push_v1','send_web_push_v1') and status='queued')
          or (starts_with(job_key,'fcm_push:emotion_log_once:') and status<>'done')) then
        raise exception 'Unresolved work, keep current mode' using errcode='P9920';
      end if;
    """ + toggle + helpers + """
      for endpoint in select oid::regprocedure from pg_proc where pronamespace='public'::regnamespace
               and proname=any(array""" + repr(list(WRITE)) + """) loop
        execute format('""" + change + """',endpoint);
        targets := targets + 1;
      end loop;
      if targets <> """ + str(len(WRITE)) + """ then raise exception 'Unexpected endpoint count'; end if;
    """ + ("raise exception 'Injected switch failure' using errcode='P9922';" if interrupt else "") + """
    end $switch$;
    """
