"""Build one SQL statement. No connection, DML or inline secrets.

The default checks the pinned DDL inside a forced-rollback subtransaction even
when the caller runs the resulting statement under autocommit. See RELEASE_DB.md.
"""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
PINS = {
    "initial.sql": "34f305d3299bc6ab156289180d8842fce3ff5d2308702921497e0053f4c00051",
    "effects.sql": "e10995dffa56f59d7326bedaa34c169ee988f5e08d2ecc710ff948329d3cb0ed",
    "aggregate/install.sql": "ebf183e5390cce7849cdcdd3e0290004a167fa23a46b4e40488118d5f123d65b",
    "aggregate/queue.sql": "7a571a3507d00068fd834610696ef2e445c23ad228f3c6fce9a76beac07568ca",
    "ingest/queue.sql": "2b6201dd093d4bc1464c79f3fa522c2c982799ff7bbcc81b43c18760594af57d",
    "notification.sql": "10020235516a4215a8cfaec8cfada2274b6fcb4863a9ade9d9f6f57489be73f4",
    "cron/schedule.sql": "6a327bf3515f1f75b8d4f0b824661743fa9f427e040ee87468ba738c14c32d1b",
    "cron/bundle.sql": "dec50d0f5141f83bb83afa4631c609bc94c9cd44a80e9e1b87b184b9f81b7926",
}
RPC = ("bundle", "commit", "dispatch", "notify", "pattern_commit", "pattern_snapshot",
       "queue_aggregate", "save", "schedule", "skip_aggregate", "take", "take_effect")
MODES = ("rehearse", "stage", "install", "pause", "resume")


def source(name):
    data = (HERE / name).read_bytes()
    if sha256(data).hexdigest() != PINS[name]:
        raise ValueError("Review changed DDL: " + name)
    _, body = data.decode("utf-8").split("\nbegin;\n")
    body, tail = body.split("\ncommit;")
    if tail.strip():
        raise ValueError("Unexpected statement")
    # Use this statement's lock budget. Send at most one reload, after all checks.
    return re.sub(r"(?m)^(set local (?:lock|statement)_timeout = '[0-9]+s';|notify pgrst,'reload schema';)$",
                  "", body).strip()


HEADER = """
do $emlis_db$
declare
    rpc constant text[] := array[__RPC__];
    f record;
    completed boolean := false;
    expected boolean;
    svc constant oid := 'service_role'::regrole;
    target oid;
begin
    set local search_path = pg_catalog;
    set local lock_timeout = '100ms';
    set local check_function_bodies = on;
    if not pg_try_advisory_xact_lock(1162693715, 9) then
        raise exception 'Another database rollout is in progress';
    end if;
    if current_setting('server_version_num')::int / 10000 <> 17 or
       not exists(select from pg_roles where oid = svc and rolbypassrls and not rolsuper)
    then raise exception 'Unexpected database or server role'; end if;
""".replace("__RPC__", ",".join("'emlis_cloud_" + name + "'" for name in RPC))

ABSENT = """
    if to_regnamespace('emlis_delivery') is not null or
       exists(select from pg_proc where pronamespace='public'::regnamespace
         and (proname=any(rpc) or proname='emlis_keep_aggregate_deadline')) or
       exists(select from pg_trigger where tgrelid='public.astor_jobs'::regclass
         and tgname='emlis_keep_aggregate_deadline')
    then raise exception 'Conflicting objects or incomplete rollback'; end if;
"""

# Check runtime dependencies via system catalogs only. PL/pgSQL CREATE alone
# would defer many failures until the first call. No source rows are fetched.
COMPATIBLE = """
    for f in select * from (values
        ('emotions','id user_id emotions memo memo_action category emotion_details created_at emotion_strength_avg is_secret receive_emlis_questions',true,true),
        ('profiles','id display_name push_enabled',false,true),
        ('emlis_input_threads','id original_emotion_id user_id state revision issued_count processing_deadline_at active_attempt_id',false,true),
        ('emlis_thread_events','thread_id kind idempotency_key attempt_id payload seq',false,false),
        ('astor_jobs','job_key job_type user_id payload status priority run_after attempts max_attempts worker_id started_at finished_at last_error updated_at',true,true),
        ('mymodel_structure_patterns','user_id structures updated_at',true,true),
        ('friend_emotion_feed','viewer_user_id owner_user_id created_at owner_name items',true,false),
        ('web_push_subscriptions','owner_id expires_at',false,false),
        ('web_push_events','id owner_id actor_id source_id kind',false,false),
        ('myprofile_links','owner_user_id viewer_user_id created_at',false,false),
        ('emotion_notification_settings','viewer_user_id owner_user_id is_enabled',false,false)
    ) as deps(rel,cols,ins,upd) loop
        target := to_regclass('public.'||f.rel);
        if target is null or not has_table_privilege(svc,target,'select')
           or (f.ins and not has_table_privilege(svc,target,'insert'))
           or (f.upd and not has_table_privilege(svc,target,'update'))
           or exists(select from unnest(string_to_array(f.cols,' ')) n
              where not exists(select from pg_attribute where attrelid=target
                 and attname=n and attnum>0 and not attisdropped))
        then raise exception 'Missing column or server grant on %',f.rel; end if;
    end loop;
    if not has_schema_privilege(svc,'public','usage')
       or not has_schema_privilege(svc,'moderation_internal','usage')
       or not has_function_privilege(svc,'moderation_internal.lock_pair(uuid,uuid)','execute')
       or not has_function_privilege(svc,'public.emotion_notification_recipients_allowed(uuid,uuid[])','execute')
       or not has_function_privilege(svc,'public.subscription_effective_tier(uuid)','execute')
       or not has_function_privilege(svc,'public.emlis_parent_visible(timestamp,text,timestamptz)','execute')
       or not has_function_privilege(svc,'public.emlis_thread_commit(uuid,uuid,uuid,bigint,jsonb,text,jsonb,jsonb,uuid)','execute')
       or not exists(select from pg_trigger where tgrelid='public.friend_emotion_feed'::regclass
         and tgfoid='public.web_push_from_emotion_log()'::regprocedure and tgenabled in ('A','O'))
       or not exists(select from pg_index where indrelid='public.mymodel_structure_patterns'::regclass
          and indisunique and indimmediate and indisvalid and indpred is null and indnkeyatts=1
          and indkey[0]=(select attnum from pg_attribute where attrelid=indrelid and attname='user_id'))
    then raise exception 'Missing dependency for delivery'; end if;
"""

# Reject both grants to named clients and implicit privileges through membership.
# Also reject any direct grants to third parties from database default ACLs.
VERIFY = """
    if not has_schema_privilege(svc,'emlis_delivery','usage')
       or has_schema_privilege(svc,'emlis_delivery','create')
       or has_schema_privilege('anon','emlis_delivery','usage,create')
       or has_schema_privilege('authenticated','emlis_delivery','usage,create')
       or exists(select from pg_namespace n, lateral aclexplode(n.nspacl) a
          where n.nspname='emlis_delivery' and a.grantee not in (n.nspowner,svc))
    then raise exception 'Private namespace policy mismatch'; end if;
    if (select count(*) from pg_class where relnamespace='emlis_delivery'::regnamespace
        and relkind='r')<>6 then raise exception 'Unexpected delivery tables'; end if;
    for f in select * from (values
         ('initial','state request_id worker_id token expires_at claims'),
         ('effects','state request_id worker_id token expires_at claims'),
         ('submissions',''),('native','dispatched_at'),
         ('schedule','finished_at'),('push_bundle','finished_at')
    ) as perms(rel,cols) loop
        target := to_regclass('emlis_delivery.'||f.rel);
        if target is null or not exists(select from pg_class where oid=target and relrowsecurity)
           or not has_table_privilege(svc,target,'select') or not has_table_privilege(svc,target,'insert')
           or has_table_privilege(svc,target,'update,delete,truncate,references,trigger,maintain')
           or has_table_privilege('anon',target,'select,insert,update,delete,truncate,references,trigger,maintain')
           or has_table_privilege('authenticated',target,'select,insert,update,delete,truncate,references,trigger,maintain')
           or exists(select from pg_class c,lateral aclexplode(c.relacl) a
               where c.oid=target and a.grantee not in (c.relowner,svc))
           or exists(select from pg_attribute a where attrelid=target and attnum>0 and not attisdropped
             and (has_column_privilege(svc,target,attnum,'update') <> (attname=any(string_to_array(f.cols,' ')))
                  or exists(select from aclexplode(a.attacl) where grantee<>svc)))
        then raise exception 'Delivery table policy mismatch on %', f.rel; end if;
    end loop;
    if (select count(*) from pg_proc where pronamespace='emlis_delivery'::regnamespace)<>3
       or exists(select from unnest(rpc) n where (select count(*) from pg_proc
                  where pronamespace='public'::regnamespace and proname=n)<>1)
       or (select count(*) from pg_proc where pronamespace='public'::regnamespace
                  and proname='emlis_keep_aggregate_deadline')<>1
    then raise exception 'Unexpected delivery functions'; end if;
    for f in select * from pg_proc where pronamespace='emlis_delivery'::regnamespace
             or (pronamespace='public'::regnamespace and
                (proname=any(rpc) or proname='emlis_keep_aggregate_deadline')) loop
        if f.prosecdef or not coalesce(f.proconfig @> array['search_path=""'],false)
           or has_function_privilege('anon',f.oid,'execute')
           or has_function_privilege('authenticated',f.oid,'execute')
           or exists(select from aclexplode(coalesce(f.proacl,acldefault('f',f.proowner)))
                     where grantee not in (f.proowner,svc))
           or has_function_privilege(svc,f.oid,'execute') <> (f.pronamespace='emlis_delivery'::regnamespace
                         or (expected and f.proname=any(rpc)))
        then raise exception 'Delivery function policy mismatch on %',f.proname; end if;
    end loop;
    if not exists(select from pg_trigger where tgrelid='public.astor_jobs'::regclass
       and tgname='emlis_keep_aggregate_deadline' and tgfoid='public.emlis_keep_aggregate_deadline()'::regprocedure
       and tgenabled=case when expected then 'O' else 'D' end)
    then raise exception 'Aggregate trigger state mismatch'; end if;
"""

# Do not call these checks on the dry-run path. The check for active attempts
# and the six private ledgers always runs under writer-excluding locks.
DRAIN = """
    set local row_security = off;
    lock table public.emotions,public.emlis_input_threads,public.astor_jobs in share row exclusive mode nowait;
    if exists(select from public.emlis_input_threads where active_attempt_id is not null)
       or exists(select from public.astor_jobs where status='running')
    then raise exception 'Drain existing processing before release'; end if;
    -- A single-recipient push can already be marked failed while its delivery
    -- is still unknown. Recheck the exact snapshot marker under the writer lock.
    if exists(select from public.astor_jobs where last_error='native_dispatch_unconfirmed')
    then raise exception 'Unconfirmed native delivery'; end if;
"""
PAUSE_GUARD = """
    lock table emlis_delivery.initial,emlis_delivery.submissions,emlis_delivery.effects,
               emlis_delivery.native,emlis_delivery.schedule,emlis_delivery.push_bundle
    in share row exclusive mode nowait;
    if exists(select from emlis_delivery.initial where state<>'done')
       or exists(select from emlis_delivery.effects where state<>'done')
       or exists(select from emlis_delivery.native n left join public.astor_jobs a using(job_key)
                 where a.status is distinct from 'done')
       or exists(select from emlis_delivery.schedule where finished_at is null)
       or exists(select from emlis_delivery.push_bundle where finished_at is null)
    then raise exception 'Unfinished or uncertain delivery'; end if;
"""


# Use the same read-only reports before stopping the old worker and under the
# cutover locks. No per-event or per-person identifiers leave PostgreSQL.
def web_review(reviewed=None):
    if reviewed is not None and not re.fullmatch("[0-9a-f]{64}", reviewed):
        raise ValueError("Expected a reviewed Web Push set digest")
    expected = "null::text" if reviewed is None else f"'{reviewed}'"

    def report(path, pin):
        data = path.read_bytes()
        if sha256(data).hexdigest() != pin:
            raise ValueError("Review changed Web Push report: " + path.name)
        return data.decode("utf-8")

    state = report(HERE.parent / "tests/web_push_state.sql",
                   "49bd703b1334ae8e8c831c8b4b16880c63b40d15ae4f667a9fbe166cbc3fb956")
    history = report(HERE / "web_push_history.sql",
                     "1e0037a4ab8cfd8d79f4d3a4dd7848745d31a81db112942b812bd7051f42db38")
    # Bind the five historical jobs as a set, including owner, random event
    # key, attempts and times. Compare across sessions in different time zones.
    return f"""
    with audit as (
        select * from ({state}) as strict_report cross join ({history}) as missing_report
    ), prior as (
        select encode(sha256(convert_to(string_agg(jsonb_build_array(
            j.job_key, j.user_id, j.attempts, extract(epoch from j.created_at),
            extract(epoch from j.started_at), extract(epoch from j.finished_at),
            extract(epoch from j.updated_at))::text, ',' order by j.job_key collate "C"),
            'UTF8')), 'hex') as fingerprint,
            bool_and(j.created_at >= timestamptz '2026-12-10 00:00:00+09'
                 and j.updated_at < timestamptz '2026-12-14 00:00:00+09') as in_window
        from public.astor_jobs j
        where (j.job_type='send_web_push_v1' or starts_with(j.job_key,'web_push:'))
          and not exists (select from public.web_push_events e where 'web_push:'||e.id::text=j.job_key)
    ), checked as (
        select audit.*,
            (not filtered and not history_filtered and other_missing=0 and open_missing=0
             and mismatched_jobs=missing_events and missing_events=old_done_without_receipt
             and not exists (select from public.astor_jobs where last_error='web_push_finish_unconfirmed')
             and settled_jobs=(select count(*) from public.web_push_events)
             and open_jobs+failed_jobs+no_target_evidence+mismatched_targets+pending+expired_pending
                 +claimed+unknown_results+retry+retry_exhausted+failed=0
             and accepted=(select count(*) from public.web_push_deliveries)) is true as consistent
        from audit
    ), summary as (
        select checked.*, case when consistent and missing_events=5 and old_multiple_attempts=1
            and in_window then fingerprint end as review_digest
        from checked cross join prior
    )
    select summary.*,
        (consistent and case when {expected} is null then not blocked
            else review_digest={expected} end) is true as web_handoff_ok
    from summary
    """


def web_drain(reviewed):
    return f"""
    if current_setting('transaction_isolation') <> 'read committed'
    then raise exception 'Require fresh cutover snapshot'; end if;
    lock table public.web_push_events,public.web_push_subscriptions,public.web_push_deliveries
        in share row exclusive mode nowait;
    if (select web_handoff_ok from ({web_review(reviewed)}) as web_guard) is not true
    then raise exception 'Web Push handoff requires review'; end if;
    """


# Evaluate the clock after taking locks, not at the operator's earlier snapshot.
QUEUE_DRAIN = """
    if exists(select from public.astor_jobs where status is null
              or status not in ('queued','done','failed','cancelled','canceled')
              or (status='queued' and (run_after is null or not isfinite(run_after)
                                      or run_after <= clock_timestamp())))
    then raise exception 'Drain due or unrecognized jobs before release'; end if;
"""


# Same lock mode as the FK/trigger DDL on these two tables. Fail immediately on
# a concurrent writer. REFERENCES on auth.users need not include explicit LOCK.
STAGE = """
    lock table public.emotions,public.astor_jobs in share row exclusive mode nowait;
"""
EMPTY = """
    if exists(select from emlis_delivery.initial) or exists(select from emlis_delivery.submissions)
      or exists(select from emlis_delivery.effects) or exists(select from emlis_delivery.native)
      or exists(select from emlis_delivery.schedule) or exists(select from emlis_delivery.push_bundle)
    then raise exception 'Nonempty delivery schema'; end if;
"""


def switch(active):
    command = "grant execute on function %s to service_role" if active else (
        "revoke execute on function %s from service_role")
    return f"""for f in select oid from pg_proc where pronamespace='public'::regnamespace
                and proname=any(rpc) loop
                  execute format('{command}', f.oid::regprocedure);
                end loop;
                alter table public.astor_jobs {'enable' if active else 'disable'}
                    trigger emlis_keep_aggregate_deadline;
                expected := {str(active).lower()};"""


def sql(mode="rehearse", *, reviewed=None):
    if reviewed is not None and mode not in ("pause", "resume"):
        raise ValueError("Only a staged handoff can use a reviewed Web Push set")
    if mode not in MODES:
        raise ValueError("Unsupported operation")
    if mode in ("pause", "resume"):
        active = mode == "resume"
        parts = [HEADER, DRAIN, PAUSE_GUARD, web_drain(reviewed),
                 "expected := %s;" % str(not active).lower(), VERIFY, QUEUE_DRAIN, switch(active), VERIFY]
        if active:
            parts.append(COMPATIBLE)
    else:
        ddl = "\n".join(source(name) for name in PINS)
        parts = [HEADER, ABSENT, COMPATIBLE, "expected := true;"]
        if mode == "install":
            parts.extend([DRAIN, web_drain(None), QUEUE_DRAIN, ddl, VERIFY, EMPTY])
        else:
            # The rehearsal exercises exactly the same sequence as the stage.
            if mode == "rehearse":
                parts.append("begin")
            parts.extend([STAGE, ddl, VERIFY, switch(False), VERIFY, EMPTY])
            if mode == "rehearse":
                # A matching SQLSTATE before the final check must still abort.
                parts.extend(["""completed := true;
                                 raise exception 'Discard successful rehearsal' using errcode='P9D01';
                              exception when sqlstate 'P9D01' then
                                 if not completed then raise; end if;
                              end;""", ABSENT])
    if mode != "rehearse":
        parts.append("notify pgrst,'reload schema';")
    statement = "\n".join([*parts, "end $emlis_db$;\n"])
    return re.sub(r"(?m)^[ \t]*--[^\n]*\n", "", statement)


def upgrade_receipt_time():
    """Replace only the old save routine. Never touch an existing diary or its outbox."""
    previous = "b65aa572acce8a06abc4e1b97a9e8300f05bfd91589f9d4499a1169cfaf0a84b"
    definition = sql("install").split("create function public.emlis_cloud_save(", 1)[1].split("end $$;", 1)[0]
    body = definition.split("as $$", 1)[1] + "end "
    current = sha256(body.encode()).hexdigest()
    return f"""do $clock$
declare
    routine constant oid := 'public.emlis_cloud_save(uuid,uuid,jsonb,uuid,text,boolean)'::regprocedure;
    old_acl aclitem[];
    old_owner oid;
    source_hash text;
begin
    set local search_path = pg_catalog;
    set local lock_timeout = '1s';
    if not pg_try_advisory_xact_lock(1162693715, 9) then
        raise exception 'Concurrent deployment';
    end if;
    select proacl, proowner, encode(sha256(convert_to(prosrc,'UTF8')),'hex')
      into strict old_acl, old_owner, source_hash from pg_proc where oid=routine
       and not prosecdef and not has_function_privilege('anon',oid,'execute')
       and not has_function_privilege('authenticated',oid,'execute')
       and has_function_privilege('service_role',oid,'execute')
       and proconfig=array['search_path=""','TimeZone=UTC'];
    if source_hash='{current}' then return; end if;
    if source_hash is distinct from '{previous}' then raise exception 'Unexpected save definition'; end if;
    create or replace function public.emlis_cloud_save({definition}end $$;
    if not exists (select from pg_proc where oid=routine and not prosecdef and proowner=old_owner
            and proacl is not distinct from old_acl and proconfig=array['search_path=""','TimeZone=UTC']
            and encode(sha256(convert_to(prosrc,'UTF8')),'hex')='{current}') then
        raise exception 'Unexpected result';
    end if;
end $clock$;"""


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("mode", nargs="?", default="rehearse", choices=(*MODES, "web-review"))
    args.add_argument("--reviewed-web-history", action="store_true",
                      help="Read the previously reviewed set digest from stdin (pause/resume only)")
    options = args.parse_args()
    reviewed = sys.stdin.readline(66).removesuffix("\n") if options.reviewed_web_history else None
    if options.mode == "web-review":
        print(web_review(reviewed) + ";")
    else:
        print(sql(options.mode, reviewed=reviewed), end="")
