-- Stop new API writes and workers first. Revoke new RPC execution in one
-- transaction. Any live or unreviewed job aborts the rollback, preserving all
-- grants. Never drop diaries, thread events, replay receipts or queue rows.
begin;
set local lock_timeout = '3s';
set local statement_timeout = '15s';
lock table emlis_delivery.initial, emlis_delivery.submissions, emlis_delivery.effects in share row exclusive mode;
do $$
begin
    if exists(select from emlis_delivery.initial where state <> 'done')
       or exists(select from emlis_delivery.effects where state <> 'done')
       or exists(select from emlis_delivery.native n join public.astor_jobs a using(job_key)
                 where a.status <> 'done') then
        raise exception 'Pending or uncertain initial work' using errcode='P9903';
    end if;
end $$;
revoke execute on function public.emlis_cloud_save(uuid,uuid,jsonb,uuid,text,boolean),
    public.emlis_cloud_take(uuid,uuid,boolean),
    public.emlis_cloud_take_effect(uuid,uuid,boolean),public.emlis_cloud_skip_aggregate(uuid,text,uuid),
    public.emlis_cloud_queue_aggregate(uuid,text,uuid,jsonb),public.emlis_cloud_notify(uuid,uuid,boolean),
    public.emlis_cloud_dispatch(text,text,timestamptz,uuid,uuid),
    public.emlis_cloud_pattern_snapshot(uuid,uuid),public.emlis_cloud_pattern_commit(uuid,uuid,text,jsonb),
    public.emlis_cloud_commit(uuid,uuid,uuid,bigint,jsonb,text,jsonb,jsonb,uuid,uuid) from service_role;
notify pgrst,'reload schema';
commit;
