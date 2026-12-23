-- CANDIDATE ONLY: exact live function definitions with consent checks.
-- Depends on server-consent.sql. Preserves existing invoker, owner and grants.
BEGIN;
CREATE OR REPLACE FUNCTION public.emlis_cloud_take(p_worker_id uuid, p_request_id uuid, p_recover boolean)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
 SET "TimeZone" TO 'UTC'
AS $function$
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
    -- A denial is terminal for this delivery; do not read the user's record.
    if (emlis_health_consent.server_status(job.owner_id)->>'granted')::boolean is not true then
        update emlis_delivery.initial set state='inspect',token=null,expires_at=null where input_id=job.input_id;
        return null;
    end if;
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
end $function$;

CREATE OR REPLACE FUNCTION public.emlis_cloud_take_effect(p_worker_id uuid, p_request_id uuid, p_recover boolean)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO ''
 SET "TimeZone" TO 'UTC'
AS $function$
declare
    item emlis_delivery.effects;
    e public.emotions;
    secret uuid := gen_random_uuid();
    output jsonb;
begin
    if p_worker_id is null or p_request_id is null or p_recover is null then
        raise exception 'Missing follow-up identity' using errcode='22023';
    end if;
    if p_recover then
        select * into item from emlis_delivery.effects where worker_id=p_worker_id
          and request_id=p_request_id and state='leased' for update;
        if not found or item.expires_at<=clock_timestamp() then return null; end if;
    else
        select * into item from emlis_delivery.effects f
          where f.state='waiting' or (f.state='leased' and f.expires_at<=statement_timestamp())
          order by f.queued_at,f.input_id,
            array_position(array['map','notify','ingest','snapshot','ranking','account','global'],f.kind)
          limit 1 for update skip locked;
        if not found then return null; end if;
    end if;
    -- Identify the owner without reading the record; never return its material without consent.
    if not exists (select 1 from emlis_delivery.initial j where j.input_id=item.input_id
        and (emlis_health_consent.server_status(j.owner_id)->>'granted')::boolean is true) then
        update emlis_delivery.effects set state='inspect',token=null,expires_at=null
            where input_id=item.input_id and kind=item.kind;
        return null;
    end if;
    select parent.* into e from public.emotions parent join emlis_delivery.initial j
        on parent.id=j.input_id and parent.user_id=j.owner_id
        where parent.id=item.input_id and j.source_hash=sha256(convert_to(to_jsonb(parent)::text,'UTF8'));
    if not found or (item.claims>=3 and not p_recover) or
        (item.kind='notify' and item.queued_at<=clock_timestamp()-interval '5 minutes') then
        update emlis_delivery.effects set state='inspect',token=null,expires_at=null
            where input_id=item.input_id and kind=item.kind;
        return null;
    end if;
    update emlis_delivery.effects set state='leased',token=secret,worker_id=p_worker_id,request_id=p_request_id,
        claims=claims+case when p_recover then 0 else 1 end,
        expires_at=case when p_recover then item.expires_at else clock_timestamp()+interval '60 seconds' end
        where input_id=item.input_id and kind=item.kind;
    output := jsonb_build_object('user_id',e.user_id,'created_at',item.original_time);
    if item.kind='ingest' then
        output := output || jsonb_build_object('memo',e.memo,'emotion_details',e.emotion_details,
                    'avg_strength',e.emotion_strength_avg,'is_secret',e.is_secret);
    end if;
    return jsonb_build_object('p_input_id',item.input_id,'p_kind',item.kind,
                              'p_token',secret,'material',output);
end $function$;

COMMIT;

