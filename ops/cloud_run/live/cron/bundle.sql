-- Apply after schedule.sql. Exactly one opportunity per distribution, including
-- a provider timeout or crash. Never store push content, tokens or destinations.
begin;
set local lock_timeout = '3s';
set local statement_timeout = '30s';

create table emlis_delivery.push_bundle (
    user_id uuid references auth.users(id) on delete cascade,
    distribution_key text check (distribution_key ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
                                  and pg_input_is_valid(distribution_key,'date')),
    attempt uuid not null references emlis_delivery.schedule(attempt),
    acquired_at timestamptz not null,
    finished_at timestamptz check (finished_at >= acquired_at),
    primary key (user_id,distribution_key)
);
alter table emlis_delivery.push_bundle enable row level security;
revoke all on emlis_delivery.push_bundle from public,anon,authenticated,service_role;
grant select,insert on emlis_delivery.push_bundle to service_role;
grant update(finished_at) on emlis_delivery.push_bundle to service_role;

create function public.emlis_cloud_bundle(
    p_attempt uuid, p_user_id uuid, p_distribution_key text, p_finish boolean
) returns boolean language plpgsql security invoker set search_path='' set timezone='UTC' as $$
declare
    reservation emlis_delivery.schedule;
    stamp timestamptz;
begin
    if current_user <> 'service_role' or p_attempt is null or p_user_id is null or p_finish is null
       or p_distribution_key is null or p_distribution_key !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
       or not pg_input_is_valid(p_distribution_key,'date') then return false; end if;
    select * into reservation from emlis_delivery.schedule
      where attempt=p_attempt and job='push' and finished_at is null for share;
    if not found then return false; end if;
    stamp := clock_timestamp();
    if stamp < reservation.acquired_at or stamp >= reservation.hold_until then return false; end if;
    if p_finish then
        update emlis_delivery.push_bundle set finished_at=stamp
          where user_id=p_user_id and distribution_key=p_distribution_key and attempt=p_attempt
            and finished_at is null and acquired_at<=stamp;
    else
        insert into emlis_delivery.push_bundle(user_id,distribution_key,attempt,acquired_at)
            values(p_user_id,p_distribution_key,p_attempt,stamp) on conflict do nothing;
    end if;
    return found;
end $$;

revoke all on function public.emlis_cloud_bundle(uuid,uuid,text,boolean) from public,anon,authenticated;
grant execute on function public.emlis_cloud_bundle(uuid,uuid,text,boolean) to service_role;
notify pgrst,'reload schema';
commit;
