-- Apply after initial.sql. No payload, user, or credentials in this ledger.
begin;
set local lock_timeout = '3s';
set local statement_timeout = '30s';

create table emlis_delivery.schedule (
    job text not null check (job in ('push','daily')),
    slot_at timestamptz not null,
    attempt uuid not null unique,
    acquired_at timestamptz not null,
    hold_until timestamptz not null,
    finished_at timestamptz,
    primary key (job,slot_at),
    check (slot_at <= acquired_at and acquired_at < hold_until),
    check (finished_at is null or (finished_at >= acquired_at and finished_at < hold_until)),
    -- Keep a lost acknowledgement or interrupted slot forever. Only its
    -- overlap guard lapses, independently for each type of Cloud Run Job.
    exclude using gist (tstzrange(acquired_at,hold_until,'[)') with &&)
        where (job='push' and finished_at is null),
    exclude using gist (tstzrange(acquired_at,hold_until,'[)') with &&)
        where (job='daily' and finished_at is null)
);
alter table emlis_delivery.schedule enable row level security;
revoke all on emlis_delivery.schedule from public,anon,authenticated,service_role;
grant select,insert on emlis_delivery.schedule to service_role;
grant update(finished_at) on emlis_delivery.schedule to service_role;

create function public.emlis_cloud_schedule(p_role text, p_attempt uuid, p_finish boolean)
returns boolean language plpgsql security invoker set search_path='' set timezone='UTC' as $$
declare
    stamp timestamptz;
    slot timestamptz;
    duration interval;
begin
    if current_user <> 'service_role' or p_role is null or p_role not in ('daily','push')
       or p_attempt is null or p_finish is null then return false; end if;
    if p_finish then
        -- A late completion must neither close a newer run nor revive this one.
        perform 1 from emlis_delivery.schedule
          where job=p_role and attempt=p_attempt and finished_at is null for update;
        if not found then return false; end if;
        stamp := clock_timestamp();
        update emlis_delivery.schedule set finished_at=stamp
          where job=p_role and attempt=p_attempt and finished_at is null
            and stamp >= acquired_at and stamp < hold_until;
        return found;
    end if;

    -- Reject a simultaneous contender immediately, even near a slot boundary.
    if not pg_try_advisory_xact_lock(1162693715,case when p_role='daily' then 1 else 2 end)
       then return false; end if;
    stamp := clock_timestamp();
    if p_role='push' then
        slot := date_bin(interval '5 minutes',stamp,timestamptz '2000-01-01 00:00:00+09');
        if stamp >= slot + interval '180 seconds' then return false; end if;
        duration := interval '270 seconds'; -- 240s task timeout plus 30s margin
    else
        slot := date_trunc('day',stamp,'Asia/Tokyo');
        if stamp >= slot + interval '1 hour' then return false; end if;
        duration := interval '630 seconds'; -- 600s task timeout plus 30s margin
    end if;
    insert into emlis_delivery.schedule(job,slot_at,attempt,acquired_at,hold_until)
        values(p_role,slot,p_attempt,stamp,stamp+duration)
        on conflict do nothing;
    return found;
end $$;

revoke all on function public.emlis_cloud_schedule(text,uuid,boolean) from public,anon,authenticated;
grant execute on function public.emlis_cloud_schedule(text,uuid,boolean) to service_role;
notify pgrst,'reload schema';
commit;
