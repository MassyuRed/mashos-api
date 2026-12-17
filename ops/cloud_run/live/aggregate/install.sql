-- Apply once to the database used by the API and worker. No data backfill.
begin;
set local lock_timeout = '3s';
set local statement_timeout = '15s';

-- The PostgREST PATCH and the concurrent-insert ON CONFLICT path can both
-- replace run_after. Compare against the row PostgreSQL has actually locked.
create function public.emlis_keep_aggregate_deadline()
returns trigger
language plpgsql security invoker set search_path = ''
as $$
begin
    if old.attempts = 0 and new.attempts = 0 and old.last_error is null then
        -- Ordinary inputs refresh the payload within the original window.
        new.run_after := old.run_after;
    else
        -- A new input must not advance a retry through its backoff window.
        new.run_after := greatest(old.run_after, new.run_after);
    end if;
    return new;
end
$$;

revoke all on function public.emlis_keep_aggregate_deadline()
    from public, anon, authenticated, service_role;

create trigger emlis_keep_aggregate_deadline
before update of payload on public.astor_jobs
for each row
when (
    old.status = 'queued' and new.status = 'queued'
    and old.job_key = new.job_key and old.job_type = new.job_type
    and old.payload->>'trigger' = 'emotion_submit'
    and new.payload->>'trigger' = 'emotion_submit'
    and new.payload ? 'debounce_seconds' and new.last_error is null
    and (
        (new.job_type = 'snapshot_generate_v1'
            and old.user_id = new.user_id
            and new.job_key = 'snapshot:' || new.user_id::text || ':global:internal')
        or (new.job_type = 'refresh_account_status_v1'
            and old.user_id = new.user_id
            and new.job_key = 'account_status_refresh_v1:' || new.user_id::text)
        or (new.job_type = 'refresh_global_summary_v1'
            and old.user_id = new.user_id
            and new.job_key = 'global_summary_refresh_v1:' || (new.payload->>'activity_date')
                           || ':' || translate(new.payload->>'timezone','/ :','__'))
        -- This queue is shared. The most recent submitter can change.
        or (new.job_type = 'refresh_ranking_board_v1'
            and new.job_key = 'ranking_board_refresh_v1:emotions')
    )
)
execute function public.emlis_keep_aggregate_deadline();

commit;
