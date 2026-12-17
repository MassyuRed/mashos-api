-- Keep existing jobs, payloads and due times. Restore the prior update semantics.
begin;
set local lock_timeout = '3s';
set local statement_timeout = '15s';
drop trigger emlis_keep_aggregate_deadline on public.astor_jobs;
drop function public.emlis_keep_aggregate_deadline();
commit;
