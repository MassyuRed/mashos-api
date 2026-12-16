-- Only the disposable, owner-only PG17 rehearsal. No production grants.
do $$ begin
    if current_database() not in ('emlis_disposable_snapshot','emlis_disposable_held_snapshot')
       or current_setting('application_name') <> 'emlis-resident-prepare'
       or to_regclass('pg_temp.emlis_rejoin_init') is null
       or to_regclass('rehearsal.analysis_review') is null then
        raise exception 'isolated result fixture required';
    end if;
end $$;

-- A complete but unpublished result is recoverable. The published read path
-- does not select from this table. Delete the pending copy at publication.
create table rehearsal.pending (
    job_key text primary key references public.astor_jobs,
    original_request jsonb not null, result jsonb not null, next_job jsonb not null,
    writer_pid int not null default pg_backend_pid()
);
create table rehearsal.analysis_results (
    id uuid unique not null default gen_random_uuid(),
    job_key text unique not null references public.astor_jobs,
    target_user_id uuid not null, snapshot_id uuid not null,
    analysis_type text not null, analysis_stage text not null,
    analysis_version text not null, scope text not null, source_hash text not null,
    payload jsonb not null, updated_at timestamptz not null,
    primary key(target_user_id,snapshot_id,analysis_type,analysis_stage)
);
create table rehearsal.next_jobs (
    job_key text primary key, for_result uuid not null unique references rehearsal.analysis_results(id),
    task jsonb not null
);
create table rehearsal.witness (
    job_key text primary key references public.astor_jobs, digest text not null,
    original_owner text not null, backend int not null, original_attempt int not null,
    observed text, recovered text
);
revoke all on rehearsal.pending, rehearsal.analysis_results, rehearsal.next_jobs, rehearsal.witness from public;
alter table rehearsal.pending enable row level security;
alter table rehearsal.analysis_results enable row level security;
alter table rehearsal.next_jobs enable row level security;
alter table rehearsal.witness enable row level security;

-- The session lock survives the checkpoint COMMIT but not a lost connection.
-- Only the same session can finish its claim. A successful replay reads a
-- terminal state without doing a second write or starting another analysis.
create function rehearsal.acquire(k text, actor text) returns text
language plpgsql security invoker set search_path='' as $$
declare
    j public.astor_jobs%rowtype;
    lock_key bigint := hashtextextended(k, 441);
begin
    if coalesce(actor,'')='' or not pg_try_advisory_lock(lock_key) then
        return 'busy';
    end if;
    select * into strict j from public.astor_jobs where job_key=k for update;
    if j.status='done' then
        perform pg_advisory_unlock(lock_key);
        return 'done';
    end if;
    if (j.job_type='analyze_emotion_structure_standard_v1'
        and j.payload->>'snapshot_id' is not null
        and j.payload->>'distribution_origin'='true'
        and j.payload->>'distribution_key' is not null
        and j.status in ('queued','running') and j.run_after<=clock_timestamp()
        and j.attempts<j.max_attempts and j.worker_id is distinct from actor) is not true then
        raise exception 'ineligible job';
    end if;
    update public.astor_jobs set status='running',worker_id=actor,
        started_at=clock_timestamp(),updated_at=clock_timestamp(),attempts=attempts+1 where job_key=k;
    return case when exists(select from rehearsal.pending where job_key=k)
        then 'resume' else 'generate' end;
end $$;

create function rehearsal.publish(k text, actor text, attempt int) returns text
language plpgsql security invoker set search_path='' as $$
declare
    j public.astor_jobs%rowtype;
    p rehearsal.pending%rowtype;
    r jsonb;
    n jsonb;
    result_id uuid;
    lock_key bigint := hashtextextended(k, 441);
begin
    select * into strict j from public.astor_jobs where job_key=k for update;
    if j.status='done' then
        return 'done';
    end if;
    if (j.status='running' and j.worker_id=actor and j.attempts=attempt
        and exists(select from pg_locks where pid=pg_backend_pid() and locktype='advisory' and granted
            and objsubid=1 and classid::bigint=((lock_key>>32) & 4294967295)
            and objid::bigint=(lock_key & 4294967295))) is not true then
        return 'rejected';
    end if;
    select * into strict p from rehearsal.pending where job_key=k for update;
    r := p.result;
    n := p.next_job;
    if (p.original_request=j.payload and j.job_type='analyze_emotion_structure_standard_v1'
        and r->>'target_user_id'=j.user_id::text and r->>'snapshot_id'=j.payload->>'snapshot_id'
        and r->>'analysis_type'='emotion_structure' and r->>'analysis_stage'='standard'
        and r->>'analysis_version'='emotion_structure.standard.v1'
        and r->>'source_hash'=j.payload->>'source_hash' and r#>>'{payload,source_hash}'=r->>'source_hash'
        and r#>>'{payload,snapshot_ref,snapshot_id}'=r->>'snapshot_id'
        and r#>>'{payload,snapshot_ref,snapshot_type}'='public'
        and r#>>'{payload,snapshot_ref,scope}'=j.payload->>'scope'
        and r->>'scope'=split_part(split_part(j.payload->>'scope',':',1),'_',2)
        and jsonb_typeof(r#>'{payload,narrative}')='object'
        and n->>'job_type'='analyze_emotion_structure_deep_v1'
        and n->>'user_id'=j.user_id::text
        and n->>'job_key'='analysis_emotion_structure_deep:'||j.user_id::text||':'||
            (j.payload->>'scope')||':'||(j.payload->>'source_hash')
        and n#>>'{payload,scope}'=j.payload->>'scope'
        and n#>>'{payload,source_hash}'=j.payload->>'source_hash'
        and n#>'{payload,distribution_origin}'=j.payload->'distribution_origin'
        and n#>'{payload,distribution_key}'=j.payload->'distribution_key') is not true then
        return 'rejected';
    end if;
    insert into rehearsal.analysis_results(job_key,target_user_id,snapshot_id,analysis_type,
        analysis_stage,analysis_version,scope,source_hash,payload,updated_at)
        values(k,j.user_id,(r->>'snapshot_id')::uuid,r->>'analysis_type',r->>'analysis_stage',
            r->>'analysis_version',r->>'scope',r->>'source_hash',r->'payload',(r->>'updated_at')::timestamptz)
        returning id into result_id;
    insert into rehearsal.next_jobs values(n->>'job_key',result_id,n);
    update public.astor_jobs set status='done',finished_at=clock_timestamp(),updated_at=clock_timestamp()
        where job_key=k;
    delete from rehearsal.pending where job_key=k;
    return 'saved';
end $$;
revoke all on function rehearsal.acquire(text,text), rehearsal.publish(text,text,integer) from public;
