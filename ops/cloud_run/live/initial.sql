-- Candidate for the existing Supabase database. No backfill, no replacement of
-- thread RPCs, no changes to the regular answer/skip path or to old entries.
begin;
set local lock_timeout = '3s';
set local statement_timeout = '30s';

create schema emlis_delivery;
revoke all on schema emlis_delivery from public, anon, authenticated;
grant usage on schema emlis_delivery to service_role;

-- No diary text, provider responses or additional copy of a user's history.
create table emlis_delivery.initial (
    input_id uuid primary key references public.emotions(id) on delete cascade,
    owner_id uuid not null references auth.users(id) on delete cascade,
    source_hash bytea not null,
    fingerprint text check (fingerprint ~ '^[a-f0-9]{64}$'),
    tier text not null check (tier in ('free','plus','premium')),
    queued_at timestamptz not null default clock_timestamp(),
    state text not null default 'waiting'
        check (state in ('waiting','leased','admitted','started','done','inspect')),
    request_id uuid unique,
    worker_id uuid,
    token uuid,
    expires_at timestamptz,
    claims smallint not null default 0 check (claims between 0 and 3),
    check ((state in ('leased','admitted','started')) = (token is not null)),
    check ((token is null) = (expires_at is null))
);
create index initial_owner on emlis_delivery.initial(owner_id);
create index initial_wait on emlis_delivery.initial(queued_at,input_id) where state='waiting';
create index initial_reclaim on emlis_delivery.initial(expires_at,input_id)
    where state in ('leased','admitted','started');
alter table emlis_delivery.initial enable row level security;

-- The identifier survives deletion to reject late browser retries. The
-- fingerprint is kept only on the job, which cascades with its parent.
create table emlis_delivery.submissions (
    owner_id uuid not null references auth.users(id) on delete cascade,
    submission_id uuid not null,
    input_id uuid unique references public.emotions(id) on delete set null deferrable initially deferred,
    primary key (owner_id, submission_id)
);
alter table emlis_delivery.submissions enable row level security;
revoke all on emlis_delivery.initial, emlis_delivery.submissions from public, anon, authenticated, service_role;
grant select, insert on emlis_delivery.initial, emlis_delivery.submissions to service_role;
grant update(state,request_id,worker_id,token,expires_at,claims) on emlis_delivery.initial to service_role;

-- The outbox has one immutable identity for each diary and follow-up. It
-- stores neither the selected recipients nor a copy of any diary field.
create table emlis_delivery.effects (
    input_id uuid references emlis_delivery.initial(input_id) on delete cascade,
    kind text check (kind in ('notify','map','snapshot','account','ranking','global','ingest')),
    state text not null default 'waiting' check(state in ('waiting','leased','done','inspect')),
    token uuid,
    request_id uuid unique,
    worker_id uuid,
    expires_at timestamptz,
    claims smallint not null default 0 check(claims between 0 and 3),
    requested_at timestamptz not null,
    original_time text not null,
    queued_at timestamptz not null default statement_timestamp(),
    primary key(input_id,kind),
    check((state='leased') = (token is not null)),
    check((token is null) = (expires_at is null))
);
create index effects_pending on emlis_delivery.effects(queued_at,input_id) where state='waiting';
create index effects_expired on emlis_delivery.effects(expires_at) where state='leased';
alter table emlis_delivery.effects enable row level security;
revoke all on emlis_delivery.effects from public, anon, authenticated, service_role;
grant select,insert on emlis_delivery.effects to service_role;
grant update(state,token,worker_id,request_id,expires_at,claims) on emlis_delivery.effects to service_role;

create function public.emlis_cloud_save(
    p_user_id uuid, p_input_id uuid, p_record jsonb, p_submission_id uuid,
    p_fingerprint text, p_read_only boolean
) returns jsonb language plpgsql security invoker set search_path='' set timezone='UTC' as $$
declare
    row_data public.emotions;
    job emlis_delivery.initial;
    target uuid := p_input_id;
    fresh boolean := false;
    issued timestamptz;
    received timestamptz;
    plan text;
    conflict constant jsonb := '{"conflict":true}'::jsonb;
begin
    if p_user_id is null or p_input_id is null or p_read_only is null
       or (p_submission_id is null) <> (p_fingerprint is null) then
        raise exception 'Invalid submission' using errcode='22023';
    end if;
    if p_submission_id is not null then
        if p_fingerprint !~ '^[a-f0-9]{64}$' or substr(p_submission_id::text,15,1) not in ('4','7')
           or substr(p_submission_id::text,20,1) not in ('8','9','a','b') then
            return conflict;
        end if;
        if substr(p_submission_id::text,15,1)='7' then
            issued := timestamptz 'epoch' + ('x'||left(replace(p_submission_id::text,'-',''),12))::bit(48)::bigint
                      * interval '1 millisecond';
            if issued > clock_timestamp()+interval '5 minutes'
                or issued <= clock_timestamp()-interval '48 hours' then return conflict; end if;
        end if;
        if not p_read_only then
            insert into emlis_delivery.submissions(owner_id,submission_id,input_id)
                values(p_user_id,p_submission_id,p_input_id) on conflict (owner_id,submission_id) do nothing;
            fresh := found;
        end if;
        if not fresh then
            select input_id into target from emlis_delivery.submissions
                where owner_id=p_user_id and submission_id=p_submission_id;
            if not found then return null; end if;
            if target is null then return conflict; end if;
        end if;
    else
        fresh := not p_read_only;
    end if;
    if fresh then
        if jsonb_typeof(p_record) is distinct from 'object'
           or p_record - array['created_at','emotions','memo','memo_action','category','emotion_details',
                    'emotion_strength_avg','is_secret','receive_emlis_questions','notify_followers'] <> '{}'::jsonb
           or (p_record ? 'notify_followers' and jsonb_typeof(p_record->'notify_followers') is distinct from 'boolean')
           or jsonb_typeof(p_record->'is_secret') is distinct from 'boolean'
           or jsonb_typeof(p_record->'receive_emlis_questions') is distinct from 'boolean' then
            raise exception 'Invalid diary shape' using errcode='22023';
        end if;
        row_data := jsonb_populate_record(null::public.emotions,p_record);
        if row_data.created_at is null or coalesce(cardinality(row_data.emotions),0)=0 then
            raise exception 'Missing diary fields' using errcode='22023';
        end if;
        -- The browser's clock may be ahead. Only a fresh, future timestamp
        -- is bounded by DB receipt. Preserve earlier dates and the proof of
        -- the original request so recovery by submission ID remains exact.
        row_data.created_at := (p_record->>'created_at')::timestamptz at time zone 'UTC';
        received := clock_timestamp();
        if row_data.created_at > (received at time zone 'UTC') then
            row_data.created_at := received at time zone 'UTC';
            p_record := jsonb_set(p_record, '{created_at}', to_jsonb(received));
        end if;
        insert into public.emotions(id,user_id,emotions,memo,memo_action,category,emotion_details,
                                   created_at,emotion_strength_avg,is_secret,receive_emlis_questions)
            values(p_input_id,p_user_id,row_data.emotions,row_data.memo,row_data.memo_action,row_data.category,
                   row_data.emotion_details,row_data.created_at,row_data.emotion_strength_avg,row_data.is_secret,
                   row_data.receive_emlis_questions) returning * into row_data;
        perform 1 from public.profiles where id=p_user_id for share;
        plan := public.subscription_effective_tier(p_user_id);
        insert into emlis_delivery.initial(input_id,owner_id,source_hash,tier,state,fingerprint)
            values(p_input_id,p_user_id,sha256(convert_to(to_jsonb(row_data)::text,'UTF8')),plan,
                case when public.emlis_parent_visible(row_data.created_at,plan,clock_timestamp())
                     then 'waiting' else 'inspect' end,p_fingerprint)
            returning * into job;
        insert into emlis_delivery.effects(input_id,kind,requested_at,original_time)
            select row_data.id,k,(p_record->>'created_at')::timestamptz,p_record->>'created_at'
            from unnest(array['map','notify','ingest','snapshot','ranking','account','global']) k
            where k<>'notify' or (p_record->'notify_followers'='true'::jsonb and not row_data.is_secret and
                exists(select from jsonb_array_elements(row_data.emotion_details) f
                       where f->>'type' in ('喜び','怒り','悲しみ','平穏','不安')));
    else
        select * into row_data from public.emotions where user_id=p_user_id and id=target;
        if not found then
            if p_submission_id is null then return null; end if;
            return conflict;
        end if;
        select * into job from emlis_delivery.initial where input_id=target and owner_id=p_user_id;
        if not found or job.fingerprint is distinct from p_fingerprint
           or job.source_hash <> sha256(convert_to(to_jsonb(row_data)::text,'UTF8')) then return conflict; end if;
    end if;
    return jsonb_build_object('inserted',to_jsonb(row_data),'queued',job.state<>'inspect',
                              'first_request',target=p_input_id);
end $$;

-- An uncertain take can only renew the token on that exact take. It cannot
-- select another job, advance the deadline or re-open a dispatched operation.
create function public.emlis_cloud_take(p_worker_id uuid,p_request_id uuid,p_recover boolean)
returns jsonb language plpgsql security invoker set search_path='' set timezone='UTC' as $$
declare
    job emlis_delivery.initial;
    parent public.emotions;
    prior public.emlis_input_threads;
    attempt uuid;
    deadline timestamptz;
    ticket uuid := gen_random_uuid();
begin
    if p_worker_id is null or p_request_id is null or p_recover is null then
        raise exception 'Missing claim identity' using errcode='22023';
    end if;
    if p_recover then
        select * into job from emlis_delivery.initial where request_id=p_request_id
            and worker_id=p_worker_id and state='leased' for update;
        if not found or job.expires_at <= clock_timestamp() then return null; end if;
    else
        select * into job from emlis_delivery.initial
          where state='waiting' or (state in ('leased','admitted','started') and expires_at<=statement_timestamp())
          order by queued_at,input_id for update skip locked limit 1;
        if not found then return null; end if;
    end if;
    -- No row lock on the parent while holding the job. A concurrent edit,
    -- deletion or plan switch is checked again under lock in the writer.
    select * into parent from public.emotions where id=job.input_id and user_id=job.owner_id;
    select * into prior from public.emlis_input_threads where original_emotion_id=job.input_id;
    if prior.id is not null and prior.state='INITIALIZING' and prior.revision=1
        and prior.user_id=job.owner_id and prior.issued_count=0
        and prior.processing_deadline_at>clock_timestamp()+interval '3 seconds'
        and exists(select from public.emlis_thread_events where thread_id=prior.id and
            kind='OPERATION' and idempotency_key='initial' and attempt_id=prior.active_attempt_id and
            payload='{"status":"RUNNING","stage":"INITIAL"}'::jsonb)
        and not exists(select from public.emlis_thread_events where thread_id=prior.id and seq>1) then
        attempt := prior.active_attempt_id;
    end if;
    if parent.id is null or job.state='started' or (not p_recover and job.claims>=3)
       or (prior.id is not null and attempt is null)
       or (job.state='admitted' and attempt is null)
       or job.source_hash<>sha256(convert_to(to_jsonb(parent)::text,'UTF8'))
       or public.subscription_effective_tier(job.owner_id) is distinct from job.tier
       or public.emlis_parent_visible(parent.created_at,job.tier,clock_timestamp()) is not true then
        update emlis_delivery.initial set state='inspect',token=null,expires_at=null where input_id=job.input_id;
        return null;
    end if;
    deadline := case when p_recover then job.expires_at else
        least(clock_timestamp()+interval '30 seconds',prior.processing_deadline_at) end;
    if deadline<=clock_timestamp() then return null; end if;
    update emlis_delivery.initial set state='leased',worker_id=p_worker_id,request_id=p_request_id,
        token=ticket,expires_at=deadline,claims=claims+case when p_recover then 0 else 1 end
        where input_id=job.input_id;
    return jsonb_build_object('user_id',job.owner_id,'input_id',job.input_id,
                              'lease_token',ticket,'expected_attempt_id',attempt);
end $$;

-- Delegate every content, history and plan check to the actual Q3 transaction.
-- The new lease guards only the first worker. Answers use the existing RPC.
create function public.emlis_cloud_commit(
    p_user_id uuid,p_input_id uuid,p_thread_id uuid,p_expected_revision bigint,
    p_source_snapshot jsonb,p_access_tier text,p_next jsonb,p_events jsonb,
    p_finishing_attempt uuid,p_lease_token uuid
) returns jsonb language plpgsql security invoker set search_path='' set timezone='UTC' as $$
declare
    parent public.emotions;
    job emlis_delivery.initial;
    result jsonb;
    next_status text;
    deadline timestamptz;
begin
    select * into parent from public.emotions where id=p_input_id and user_id=p_user_id for share;
    perform 1 from public.profiles where id=p_user_id for share;
    perform 1 from public.emlis_input_threads where original_emotion_id=p_input_id for update;
    select * into job from emlis_delivery.initial where input_id=p_input_id and owner_id=p_user_id for update;
    if not found or parent.id is null or p_lease_token is null or job.token is distinct from p_lease_token
       or job.expires_at<=clock_timestamp() or job.tier is distinct from p_access_tier
       or job.source_hash<>sha256(convert_to(to_jsonb(parent)::text,'UTF8'))
       or (p_expected_revision=0 and job.state<>'leased')
       or (p_expected_revision>0 and p_finishing_attempt is null) then
        raise exception 'Initial worker no longer owns the job' using errcode='40001';
    end if;
    result := public.emlis_thread_commit(p_user_id,p_input_id,p_thread_id,p_expected_revision,
        p_source_snapshot,p_access_tier,p_next,p_events,p_finishing_attempt);
    next_status := case
        when result#>>'{thread,state}' in ('AWAITING_ANSWER','COMPLETED') then 'done'
        when result#>>'{thread,processing_deadline_at}' is null then 'inspect'
        when p_expected_revision=0 and result#>>'{thread,state}'='INITIALIZING' then 'admitted'
        else 'started' end;
    deadline := (result#>>'{thread,processing_deadline_at}')::timestamptz;
    update emlis_delivery.initial set state=next_status,
        token=case when next_status in ('admitted','started') then token end,
        expires_at=case when next_status='admitted' then least(deadline,clock_timestamp()+interval '30 seconds')
                        when next_status='started' then deadline end
        where input_id=p_input_id;
    return result;
end $$;

revoke all on function public.emlis_cloud_save(uuid,uuid,jsonb,uuid,text,boolean),
    public.emlis_cloud_take(uuid,uuid,boolean),
    public.emlis_cloud_commit(uuid,uuid,uuid,bigint,jsonb,text,jsonb,jsonb,uuid,uuid)
    from public,anon,authenticated;
grant execute on function public.emlis_cloud_save(uuid,uuid,jsonb,uuid,text,boolean),
    public.emlis_cloud_take(uuid,uuid,boolean),
    public.emlis_cloud_commit(uuid,uuid,uuid,bigint,jsonb,text,jsonb,jsonb,uuid,uuid) to service_role;
notify pgrst,'reload schema';
commit;
