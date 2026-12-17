"""Consume due, coalesced ASTOR jobs only inside the isolated PG17 trial.

A local count stands in for heavyweight generation. The SQL transaction
owns one version from claim to publication. Each source reservation must
belong to exactly one output even when later updates reuse the job key.
"""


def prepare(db):
    assert __debug__ and db.info.dbname == "emlis_disposable_control"
    assert db.info.server_version // 10000 == 17
    db.execute("""
        create view recovery_model.soak_intake with (security_invoker=true) as
          select f.input_id,f.kind,m.finished as reserved,
            case f.kind
              when 'snapshot' then 'snapshot:'||e.user_id||':global:internal'
              when 'account' then 'account_status_refresh_v1:'||e.user_id
              when 'ranking' then 'ranking_board_refresh_v1:emotions'
              when 'global' then 'global_summary_refresh_v1:'||
                to_char(f.requested_at at time zone 'Asia/Tokyo','YYYY-MM-DD')||':Asia_Tokyo'
            end as job_key
          from recovery_model.effects f
            join public.emotions e on e.id=f.input_id
            join recovery_model.soak_marks m on m.input_id=f.input_id and m.item=f.kind
          where f.state='queued';
        create table recovery_model.soak_output (
            job_key text, version timestamptz, due timestamptz not null,
            finished timestamptz not null, records integer not null check(records>0),
            primary key(job_key,version), check(finished>=due));
        create table recovery_model.soak_coverage (
            input_id uuid, kind text, job_key text not null, version timestamptz not null,
            primary key(input_id,kind), foreign key(input_id,kind)
                references recovery_model.effects(input_id,kind),
            foreign key(job_key,version) references recovery_model.soak_output(job_key,version));
        revoke all on recovery_model.soak_intake,recovery_model.soak_output,recovery_model.soak_coverage
            from public,anon,authenticated,authenticator,service_role;
        grant select on recovery_model.soak_intake to service_role;
        grant select,insert on recovery_model.soak_output,recovery_model.soak_coverage to service_role
    """)


def drain(db):
    """Claim a due job, count its uncovered sources, and acknowledge the same version."""
    assert __debug__ and db.autocommit and db.info.dbname == "emlis_disposable_control"
    with db.transaction():
        job = db.execute("""
            with candidate as (
              select job_key,updated_at from public.astor_jobs
              where status='queued' and worker_id is null and attempts=0 and attempts<max_attempts
                and run_after<=statement_timestamp() and last_error is null
                and payload->>'trigger'='emotion_submit' and current_user='service_role'
              order by priority desc,run_after,job_key limit 1 for update skip locked
            )
            update public.astor_jobs j set status='running',worker_id='soak-local-count',
                started_at=clock_timestamp(),attempts=1
            from candidate c where j.job_key=c.job_key and j.updated_at=c.updated_at
            returning j.job_key,j.updated_at
        """).fetchone()
        if job is None:
            return 0
        key, version = job
        count, = db.execute("""
            with batch as materialized (
              select i.input_id,i.kind from recovery_model.soak_intake i
              left join recovery_model.soak_coverage c using(input_id,kind)
              where i.job_key=%s and c.input_id is null
            ), output as (
              insert into recovery_model.soak_output
                select job_key,updated_at,run_after,clock_timestamp(),(select count(*) from batch)
                from public.astor_jobs where job_key=%s and updated_at=%s
                returning job_key,version
            ), covered as (
              insert into recovery_model.soak_coverage
                select b.input_id,b.kind,o.job_key,o.version from batch b cross join output o
                returning input_id
            ) select count(*) from covered
        """, (key, key, version)).fetchone()
        assert count > 0
        result = db.execute("""
            update public.astor_jobs set status='done',finished_at=clock_timestamp(),
                worker_id=null,updated_at=clock_timestamp()
            where job_key=%s and updated_at=%s and status='running'
              and worker_id='soak-local-count' and attempts=1 and started_at>=run_after
        """, (key, version))
        assert result.rowcount == 1
        return count


def stats(db):
    """Count finished versions and inputs separately. Include unfinished ages in both maxima."""
    done, covered, pending, expected, lag, wait, sane = db.execute("""
        with matched as (
          select i.input_id,i.job_key,i.reserved,c.version,
                 coalesce(o.finished,statement_timestamp()) as until,
                 coalesce(o.due,j.run_after) as due, j.status
          from recovery_model.soak_intake i
          left join public.astor_jobs j on j.job_key=i.job_key
          left join recovery_model.soak_coverage c using(input_id,kind)
          left join recovery_model.soak_output o on o.job_key=i.job_key and o.version=c.version
          where c.version is null or o.version is not null
        )
        select (select count(*) from recovery_model.soak_output),
          (select count(*) from recovery_model.soak_coverage),
          (select count(*) from public.astor_jobs where status='queued'),
          count(distinct job_key) filter(where version is null),
          greatest(0,ceil(extract(epoch from max(until-due))*1000)::bigint),
          greatest(0,ceil(extract(epoch from max(until-reserved))*1000)::bigint),
          count(*)=(select count(*) from recovery_model.effects where state='queued')
            and count(*) filter(where status is null or until<reserved)=0
            and count(version)=(select count(*) from recovery_model.soak_coverage)
            and not exists (
              select from recovery_model.soak_output o left join recovery_model.soak_coverage c
              using(job_key,version) group by o.job_key,o.version having count(c.input_id)<>o.records)
        from matched
    """).fetchone()
    assert sane and pending == expected and lag <= 30_000 and wait <= 330_000
    return dict(aggregate_done=done, aggregate_pending=pending, aggregate_covered=covered,
                aggregate_lag_ms=lag, aggregate_wait_ms=wait)
