-- Only for the disposable recovery fixture. No public RPCs or live migrations.
begin;
do $$
begin
    if to_regclass('pg_temp.offline_recovery_fixture') is null then
        raise exception 'Missing disposable fixture';
    end if;
end $$;

create table recovery_model.schedule_receipts (
    owner_id uuid not null,
    unit text not null check (unit in ('bundle','emotion_daily','emotion_weekly','emotion_monthly')),
    period date not null check (isfinite(period) and (unit <> 'emotion_monthly' or extract(day from period)=1)),
    attempt uuid not null,
    state text not null check (state in ('prepared','started','done')),
    primary key(owner_id,unit,period)
);
revoke all on recovery_model.schedule_receipts from public, anon, authenticated, service_role;

-- Each transition must be its own committed statement. Once the effect might
-- have started, time passing never makes it safe to issue a second time.
create function recovery_model.schedule_step(
    who uuid, kind text, stamp date, token uuid, action text
) returns text language plpgsql security definer set search_path=pg_catalog as $$
declare result text;
begin
    if action = 'prepare' then
        insert into recovery_model.schedule_receipts as r values (who,kind,stamp,token,'prepared')
        on conflict (owner_id,unit,period) do update set attempt=excluded.attempt
        where r.state='prepared' returning state into result;
        if not found then
            select state into strict result from recovery_model.schedule_receipts
                where owner_id=who and unit=kind and period=stamp;
            return case when result='done' then 'duplicate' else 'review' end;
        end if;
    elsif action in ('start','finish') then
        update recovery_model.schedule_receipts
           set state=case when action='start' then 'started' else 'done' end
         where owner_id=who and unit=kind and period=stamp and attempt=token
           and state=case when action='start' then 'prepared' else 'started' end
         returning state into result;
    else
        raise exception 'Bad operation';
    end if;
    return coalesce(result,'review');
end $$;
revoke all on function recovery_model.schedule_step(uuid,text,date,uuid,text)
    from public, anon, authenticated;
grant usage on schema recovery_model to service_role;
grant execute on function recovery_model.schedule_step(uuid,text,date,uuid,text) to service_role;
commit;
