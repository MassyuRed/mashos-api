-- Re-enable only the server role, retaining the original submission IDs.
begin;
set local lock_timeout = '3s';
grant execute on function public.emlis_cloud_save(uuid,uuid,jsonb,uuid,text,boolean),
    public.emlis_cloud_take(uuid,uuid,boolean),
    public.emlis_cloud_take_effect(uuid,uuid,boolean),public.emlis_cloud_skip_aggregate(uuid,text,uuid),
    public.emlis_cloud_queue_aggregate(uuid,text,uuid,jsonb),public.emlis_cloud_notify(uuid,uuid,boolean),
    public.emlis_cloud_dispatch(text,text,timestamptz,uuid,uuid),
    public.emlis_cloud_pattern_snapshot(uuid,uuid),public.emlis_cloud_pattern_commit(uuid,uuid,text,jsonb),
    public.emlis_cloud_commit(uuid,uuid,uuid,bigint,jsonb,text,jsonb,jsonb,uuid,uuid) to service_role;
notify pgrst,'reload schema';
commit;
