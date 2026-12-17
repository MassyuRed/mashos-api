-- Outbox operations are strictly server-side. A claim can be retried after
-- a lost ACK without renewing its expiry or acquiring some other diary.
begin;
set local lock_timeout = '3s';
set local statement_timeout = '30s';

create function emlis_delivery.lock_effect(p_input_id uuid,p_kind text,p_token uuid)
returns public.emotions language plpgsql security invoker set search_path='' set timezone='UTC' as $$
declare
    e public.emotions;
begin
    select * into e from public.emotions where id=p_input_id for share;
    if not found then raise exception 'Missing input' using errcode='40001'; end if;
    perform 1 from emlis_delivery.effects f join emlis_delivery.initial i using(input_id)
        where f.input_id=e.id and i.owner_id=e.user_id and f.kind=p_kind
          and f.state='leased' and f.token=p_token and f.expires_at>clock_timestamp()
          and i.source_hash=sha256(convert_to(to_jsonb(e)::text,'UTF8'))
          and (p_kind<>'notify' or f.queued_at>clock_timestamp()-interval '5 minutes')
        for update of f;
    if not found then raise exception 'Stale follow-up' using errcode='40001'; end if;
    return e;
end $$;

create function public.emlis_cloud_take_effect(p_worker_id uuid,p_request_id uuid,p_recover boolean)
returns jsonb language plpgsql security invoker set search_path='' set timezone='UTC' as $$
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
end $$;

-- A disabled feature may opt out before a write. A timeout never opts out.
create function public.emlis_cloud_skip_aggregate(p_input_id uuid,p_kind text,p_token uuid)
returns boolean language plpgsql security invoker set search_path='' as $$
begin
    if p_kind not in ('map','snapshot','ranking','account','global') then return false; end if;
    perform emlis_delivery.lock_effect(p_input_id,p_kind,p_token);
    update emlis_delivery.effects set state='done',expires_at=null,token=null
        where input_id=p_input_id and kind=p_kind and token=p_token;
    return found;
end $$;

revoke all on function emlis_delivery.lock_effect(uuid,text,uuid),
    public.emlis_cloud_take_effect(uuid,uuid,boolean),public.emlis_cloud_skip_aggregate(uuid,text,uuid)
    from public,anon,authenticated;
grant execute on function emlis_delivery.lock_effect(uuid,text,uuid),
    public.emlis_cloud_take_effect(uuid,uuid,boolean),public.emlis_cloud_skip_aggregate(uuid,text,uuid)
    to service_role;
notify pgrst,'reload schema';
commit;
