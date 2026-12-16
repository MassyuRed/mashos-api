-- Isolated rehearsal only. No production tables, roles or connections.
do $$
begin
  if current_database() <> 'emlis_disposable_report'
     or current_setting('server_version_num')::int / 10000 <> 17
     or to_regnamespace('trial_push') is not null
     or to_regnamespace('trial_provider') is not null then
    raise exception 'expected an empty report fixture';
  end if;
end $$;
create schema trial_push;
create schema trial_provider;
revoke all on schema trial_push,trial_provider from public;
comment on schema trial_push is 'offline report takeover 1';

create table trial_push.settings (
    user_id uuid primary key,
    notification_enabled boolean not null,
    delivery_time_local text not null,
    timezone_name text not null
);
create table trial_push.targets (
    user_id uuid primary key references trial_push.settings,
    target_hash text not null unique
);
create table trial_push.candidates (
    id int generated always as identity primary key,
    user_id uuid not null references trial_push.settings,
    distribution_key text not null,
    report_family text not null,
    created_at timestamptz not null,
    delivered_at timestamptz,
    unique (user_id,distribution_key,report_family)
);
create table trial_push.deliveries (
    user_id uuid not null,
    distribution_key text not null,
    send_status text not null,
    attempt uuid,
    primary key (user_id,distribution_key)
);
create table trial_push.attempts (
    user_id uuid not null references trial_push.settings,
    distribution_key text not null,
    attempt uuid not null unique default gen_random_uuid(),
    request jsonb not null,
    expires_at timestamptz not null,
    state text not null check (state in ('prepared','sending','hold','accepted','cancelled')),
    provider_id uuid unique,
    check ((state = 'accepted') = (provider_id is not null)),
    primary key (user_id,distribution_key)
);
-- Deliberately count every simulated acceptance. No de-duplication at the provider.
create table trial_provider.receipts (
    provider_id uuid primary key default gen_random_uuid(),
    attempt uuid not null,
    user_id uuid not null,
    distribution_key text not null,
    target_hash text not null,
    message_hash text not null
);
-- The scheduler's fixed test date is independent of the real PG lease clock.
create table trial_push.fixture_clock (id boolean primary key check(id), tick timestamptz not null);

create function trial_push.bundle(u uuid,d text) returns jsonb language sql as $$
    select jsonb_agg(jsonb_build_array(id,report_family,created_at) order by id)
    from trial_push.candidates where user_id=u and distribution_key=d and delivered_at is null
$$;

create function trial_push.eligible(r jsonb) returns boolean language plpgsql as $$
declare
    u uuid := (r->>'user_id')::uuid;
    d text := r->>'distribution_key';
    s trial_push.settings;
    ready timestamp;
    local_tick timestamp;
begin
    -- Serialize permission changes and recipient changes with the final decision.
    select * into s from trial_push.settings where user_id=u for update;
    if not found or not s.notification_enabled
       or s.delivery_time_local is distinct from r->>'delivery_time_local'
       or s.timezone_name is distinct from r->>'timezone_name' then return false; end if;
    perform 1 from trial_push.targets where user_id=u and target_hash=r->>'target_hash' for update;
    if not found or exists(select from trial_push.deliveries where user_id=u and distribution_key=d)
       then return false; end if;
    perform 1 from trial_push.candidates where user_id=u and distribution_key=d order by id for update;
    if trial_push.bundle(u,d) is distinct from r->'candidates' then return false; end if;
    select max(created_at) at time zone s.timezone_name into ready
        from trial_push.candidates where user_id=u and distribution_key=d and delivered_at is null
        and report_family not in ('emotion_daily','emotion_weekly','emotion_monthly','self_structure_monthly');
    select tick at time zone s.timezone_name into local_tick from trial_push.fixture_clock;
    return ready is not null and local_tick >= ready::date + s.delivery_time_local::time;
end $$;

create function trial_push.emlis_report_prepare(p_request jsonb) returns uuid language plpgsql as $$
declare k uuid;
begin
    if trial_push.eligible(p_request) is not true then return null; end if;
    insert into trial_push.attempts as a(user_id,distribution_key,request,state,expires_at)
        values((p_request->>'user_id')::uuid,p_request->>'distribution_key',p_request,'prepared',
               clock_timestamp()+interval '2 seconds')
        on conflict(user_id,distribution_key) do update
        set attempt=excluded.attempt, expires_at=excluded.expires_at
        where a.state='prepared' and a.request=p_request and a.expires_at <= clock_timestamp()
        returning attempt into k;
    return k;
end $$;

create function trial_push.emlis_report_begin(p_request jsonb,p_attempt uuid) returns boolean language plpgsql as $$
begin
    if trial_push.eligible(p_request) is not true then return false; end if;
    update trial_push.attempts set state='sending'
        where attempt=p_attempt and request=p_request and state='prepared' and expires_at>clock_timestamp();
    return found;
end $$;

-- Proof lookup exists ONLY in the fake provider. A missing proof never clears
-- the send fence. Record the delivery, candidates and proof in one transaction.
create function trial_push.emlis_report_finish(p_request jsonb,p_attempt uuid,p_proof uuid)
returns boolean language plpgsql as $$
declare
    u uuid := (p_request->>'user_id')::uuid;
    d text := p_request->>'distribution_key';
begin
    perform 1 from trial_push.settings where user_id=u for update;
    perform 1 from trial_push.candidates where user_id=u and distribution_key=d order by id for update;
    perform 1 from trial_push.attempts where attempt=p_attempt and request=p_request
        and state in ('sending','hold') for update;
    if not found or trial_push.bundle(u,d) is distinct from p_request->'candidates'
       or (select count(*) from trial_provider.receipts where attempt=p_attempt) <> 1
       or not exists(select from trial_provider.receipts where provider_id=p_proof and attempt=p_attempt
           and user_id=u and distribution_key=d and target_hash=p_request->>'target_hash'
           and message_hash=p_request->>'message_hash') then return false; end if;
    insert into trial_push.deliveries values (u,d,'sent',p_attempt) on conflict do nothing;
    if not found and not exists(select from trial_push.deliveries where user_id=u and distribution_key=d
            and attempt=p_attempt and send_status='sent') then return false; end if;
    update trial_push.candidates set delivered_at=clock_timestamp()
       where user_id=u and distribution_key=d and delivered_at is null;
    update trial_push.attempts set state='accepted',provider_id=p_proof where attempt=p_attempt;
    return true;
end $$;
revoke all on all functions in schema trial_push from public;
