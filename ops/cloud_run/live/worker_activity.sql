-- Separate, read-only samples during the controlled Tokyo worker handoff.
-- No worker function is invoked. Query text, arguments and IDs stay in PostgreSQL.
with scope as (
    select oid from pg_database where datname=current_database()
), rpc as (
    select label, ('"public"\."' || rpc_name || '"\s*\(') as pattern
      from (values ('initial','emlis_cloud_take'),('effects','emlis_cloud_take_effect')) as x(label,rpc_name)
), matches as (
    select label, p.queryid, p.stats_since, p.calls
      from extensions.pg_stat_statements p
      join scope on scope.oid=p.dbid
      join rpc on p.query ~ rpc.pattern
     where p.toplevel and p.userid='service_role'::regrole
       and p.query ~* '^\s*with\s+"?pgrst_source"?\s+as\s*\('
       and p.query ~ '"p_worker_id"\s*(:=|=>)'
       and p.query ~ '"p_request_id"\s*(:=|=>)'
       and p.query ~ '"p_recover"\s*(:=|=>)'
), sample as (
    select rpc.label, count(m.label) as shapes,
           sum(m.calls)::bigint as calls,
           case when count(m.label)=1 then
             encode(sha256(convert_to(min(m.queryid)::text || '/' ||
                       extract(epoch from min(m.stats_since))::text,'UTF8')),'hex') end as generation
      from rpc left join matches m using(label) group by rpc.label
)
select (extract(epoch from statement_timestamp())*1000)::bigint as sampled_ms,
       (extract(epoch from pg_postmaster_start_time())*1000000)::bigint as server_us,
       (extract(epoch from info.stats_reset)*1000000)::bigint as reset_us,
       pg_has_role(current_user,'pg_read_all_stats','USAGE')
       and current_setting('pg_stat_statements.track') in ('top','all')
       and not pg_is_in_recovery() as visible,
       has_function_privilege('service_role','public.emlis_cloud_take(uuid,uuid,boolean)','execute')
       and has_function_privilege('service_role','public.emlis_cloud_take_effect(uuid,uuid,boolean)','execute') as enabled,
       (select jsonb_object_agg(label,jsonb_build_object(
           'shapes',shapes,'calls',calls,'generation',generation)) from sample) as polls
  from extensions.pg_stat_statements_info info;
