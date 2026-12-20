-- Single first Web submission ONLY. Use after the corrected save and worker.
-- Run one DO statement as the deployment owner. Rehearsal always rolls back.
-- To authorize the operation change only the mode to 'open'. After the worker
-- settles, run with 'restore' to restore the pinned original take function.
-- A lost acknowledgment requires a read-only inspection, never a blind retry.
do $repair$
declare
    mode constant text := 'rehearse';
    take_id constant oid := 'public.emlis_cloud_take(uuid,uuid,boolean)'::regprocedure;
    write_id constant oid := 'public.emlis_cloud_commit(uuid,uuid,uuid,bigint,jsonb,text,jsonb,jsonb,uuid,uuid)'::regprocedure;
    thread_write_id constant oid := 'public.emlis_thread_commit(uuid,uuid,uuid,bigint,jsonb,text,jsonb,jsonb,uuid)'::regprocedure;
    -- release_db.sql() strips full-line comments. Both byte-for-byte
    -- signatures are pinned and restore retains the original formatting.
    original_hashes constant text[] := array[
        'bf68fcfe03bed29fa997615e4135c4ecaefd4b8e6a5b40ec73af767e2ace1290',
        '47cc2b5c68713fa12422117734a09c809a6dd12dd10518d6cdfc82a8a4ab915d'];
    marker constant text := '        attempt := prior.active_attempt_id;';
    -- The regular poller may take this specific fresh operation once. Only an
    -- uncertain response on that same take may recover its unexpired lease.
    extra constant text := $branch$
    elsif job.tier='free' and ((not p_recover and job.state='waiting' and job.claims=1)
           or (p_recover and job.state='leased' and job.claims=2))
        and prior.state='INITIALIZING' and prior.user_id=job.owner_id and prior.revision=3
        and prior.issued_count=0 and prior.processing_deadline_at>clock_timestamp()+interval '3 seconds'
        and exists(select from public.emlis_thread_events where thread_id=prior.id and seq=3
            and kind='OPERATION' and idempotency_key='initial-clock-recovery-v1'
            and operation_id=prior.active_operation_id and attempt_id=prior.active_attempt_id
            and payload->>'stage'='INITIAL_CLOCK_RECOVERY' and payload->>'status'='RUNNING')
        and not exists(select from public.emlis_thread_events where thread_id=prior.id and seq>3) then
        attempt := prior.active_attempt_id;$branch$;
    before_body text;
    after_body text;
    original_acl aclitem[];
    job emlis_delivery.initial;
    e public.emotions;
    t public.emlis_input_threads;
    first_event public.emlis_thread_events;
    failed public.emlis_thread_events;
    old_time timestamptz;
    instant timestamptz;
    new_operation uuid := gen_random_uuid();
    new_attempt uuid := gen_random_uuid();
    result jsonb;
    next_row jsonb;
    finished boolean := false;
begin
    set local search_path = pg_catalog;
    set local timezone = 'UTC';
    set local row_security = off;
    set local lock_timeout = '100ms';
    if mode not in ('rehearse', 'open', 'restore')
       or not pg_try_advisory_xact_lock(1162693715, 9)
       or current_user in ('anon','authenticated','service_role')
       or current_setting('server_version_num')::int / 10000 <> 17
       or not exists(select from pg_roles where rolname='service_role' and rolbypassrls and not rolsuper)
       or exists(select from pg_proc p where p.oid in (take_id,write_id,thread_write_id) and (
            p.prosecdef or not coalesce(p.proconfig @> array['search_path=""'],false)
            or has_function_privilege('anon',p.oid,'execute')
            or has_function_privilege('authenticated',p.oid,'execute')
            or not has_function_privilege('service_role',p.oid,'execute')
            or exists(select from aclexplode(coalesce(p.proacl,acldefault('f',p.proowner)))
                where grantee not in (p.proowner,'service_role'::regrole))))
       or (select encode(sha256(convert_to(prosrc,'UTF8')),'hex') from pg_proc where oid=write_id)
            is distinct from '9c43520298a932be80651081c91963cb164485dbdc3797c82a4b9e941ff2ff1b'
       or (select encode(sha256(convert_to(prosrc,'UTF8')),'hex') from pg_proc where oid=thread_write_id)
            is distinct from 'e4c79c4cb2d5a55a20e02e0a0ed02d19103c54c086274e94e178c3f030f6a0d2'
    then raise exception 'Unexpected delivery deployment'; end if;

    select prosrc, proacl into strict before_body, original_acl from pg_proc where oid=take_id
        and proconfig = array['search_path=""','TimeZone=UTC'] and provolatile='v';
    after_body := case when mode='restore' then replace(before_body,marker||extra,marker)
                       else replace(before_body,marker,marker||extra) end;
    if after_body=before_body or encode(sha256(convert_to(
          case when mode='restore' then after_body else before_body end,'UTF8')),'hex')<>all(original_hashes)
       or (mode='restore' and replace(after_body,marker,marker||extra)<>before_body)
    then raise exception 'Unexpected take RPC or recovery phase'; end if;

    begin
        lock table emlis_delivery.initial,emlis_delivery.submissions in share row exclusive mode nowait;
        if mode='restore' then
            if exists(select from emlis_delivery.initial i join public.emlis_input_threads h
               on h.original_emotion_id=i.input_id join public.emlis_thread_events v on v.thread_id=h.id
               where v.idempotency_key='initial-clock-recovery-v1' and i.state not in ('done','inspect'))
            then raise exception 'Operation has not settled'; end if;
        else
            select * into strict job from emlis_delivery.initial for update nowait;
            if (select count(*) from emlis_delivery.submissions)<>1
               or not exists(select from emlis_delivery.submissions s
                  where s.owner_id=job.owner_id and s.input_id=job.input_id)
               or job.state<>'inspect' or job.claims<>1 or job.worker_id is null or job.request_id is null
               or job.tier<>'free' or job.fingerprint is null or job.token is not null or job.expires_at is not null
            then raise exception 'Expected one failed first submission'; end if;
            perform 1 from emlis_delivery.effects where input_id=job.input_id for share nowait;
            if (select count(*) from emlis_delivery.effects where input_id=job.input_id and kind<>'notify')<>6
               or exists(select from emlis_delivery.effects where input_id=job.input_id
                   and (state<>'done' or token is not null or expires_at is not null))
            then raise exception 'Unsettled effects'; end if;
            select * into strict e from public.emotions where id=job.input_id and user_id=job.owner_id for share nowait;
            perform 1 from public.profiles where id=job.owner_id for update nowait;
            if not found or public.subscription_effective_tier(job.owner_id) is distinct from 'free'
               or public.emlis_parent_visible(e.created_at,job.tier,clock_timestamp()) is not true
               or job.source_hash<>sha256(convert_to(to_jsonb(e)::text,'UTF8'))
            then raise exception 'Stale owner, source or plan'; end if;
            select * into strict t from public.emlis_input_threads where original_emotion_id=job.input_id
                and user_id=job.owner_id for update nowait;
            if t.revision<>2 or t.state<>'RESPONSE_FAILED' or t.issued_count<>0 or t.started_question_limit<>3
               or t.source_snapshot is distinct from public.emlis_parent_source(e) or coalesce(t.source_prefix_ref,'')=''
               or t.active_operation_id is not null or t.active_attempt_id is not null or t.processing_deadline_at is not null
               or t.evaluated_prefix_ref is not null or t.current_meaning_event_id is not null
               or t.last_observation_event_id is not null or t.latest_answer_event_id is not null
               or not (t.data @> '{"runtime_profile":"q3.plan.sequential.v1","response_profile":"natural_reply.v1",
                    "execution_mode":"EMLIS_APPLICATION","started_tier":"free","body_state":"UNAVAILABLE",
                    "analysis_state":"NOT_GENERATED","failure_code":"meaning_or_body_unavailable",
                    "natural_meaning_profile":"source_grounded_active_meaning.v1",
                    "natural_question_policy":"native_bound_question.v1","natural_questions_enabled":true,
                    "allow_current_feeling_question":true,"answer_assessment":"NOT_APPLICABLE",
                    "context_guards":[],"context_feedback":[],"frame_target_dependencies":[]}'::jsonb)
               or t.data->'context_guards'<>'[]'::jsonb or t.data->'context_feedback'<>'[]'::jsonb
               or t.data->'frame_target_dependencies'<>'[]'::jsonb or coalesce(t.data->>'original_source_ref','')=''
               or t.data ?| array['analysis_material','evaluated_tier','natural_response_stage','question_first',
                                'semantic_profile','natural_question_stop','frame_feedback_write']
            then raise exception 'Unexpected thread or source profile'; end if;
            select * into strict first_event from public.emlis_thread_events where thread_id=t.id and seq=1 for share nowait;
            select * into strict failed from public.emlis_thread_events where thread_id=t.id and seq=2 for share nowait;
            if exists(select from public.emlis_thread_events where thread_id=t.id and seq>2)
               or first_event.kind<>'OPERATION' or failed.kind<>'OPERATION'
               or first_event.round_index<>0 or failed.round_index<>0
               or first_event.question_id is not null or failed.question_id is not null
               or first_event.idempotency_key is distinct from 'initial' or failed.idempotency_key is not null
               or first_event.payload<>'{"status":"RUNNING","stage":"INITIAL"}'::jsonb
               or failed.payload<>'{"status":"RESPONSE_FAILED","failure_code":"meaning_or_body_unavailable"}'::jsonb
               or first_event.operation_id is null or first_event.attempt_id is null
               or first_event.operation_id is distinct from failed.operation_id
               or first_event.attempt_id is distinct from failed.attempt_id
               or t.data->>'operation_id' is distinct from first_event.operation_id::text
               or t.data->>'attempt_id' is distinct from first_event.attempt_id::text
            then raise exception 'No proof of pre-dispatch failure'; end if;
            old_time := (t.data->>'natural_meaning_as_of')::timestamptz;
            instant := clock_timestamp();
            if (job.queued_at<=old_time and old_time<=first_event.recorded_at
                and first_event.recorded_at<=failed.recorded_at and failed.recorded_at<instant
                and old_time<e.created_at at time zone 'UTC'
                and e.created_at at time zone 'UTC' <=job.queued_at+interval '3 seconds'
                and e.created_at at time zone 'UTC' <instant) is not true
            then raise exception 'Clock mismatch absent or still unresolved'; end if;

            -- Mirror _begin with a new operation and attempt. No new source,
            -- synthetic time or retry under a different writer identity.
            next_row := to_jsonb(t) || jsonb_build_object('state','INITIALIZING',
                'active_operation_id',new_operation,'active_attempt_id',new_attempt,
                'processing_deadline_at',instant+interval '270 seconds',
                'data',t.data || jsonb_build_object('operation_id',new_operation,
                     'attempt_id',new_attempt,'natural_meaning_as_of',instant,'failure_code',null));
            result := public.emlis_thread_commit(t.user_id,e.id,t.id,2,t.source_snapshot,job.tier,next_row,
                jsonb_build_array(jsonb_build_object('id',gen_random_uuid(),'kind','OPERATION','round_index',0,
                     'operation_id',new_operation,'attempt_id',new_attempt,'idempotency_key','initial-clock-recovery-v1',
                     'payload',jsonb_build_object('stage','INITIAL_CLOCK_RECOVERY','status','RUNNING',
                           'previous_as_of',t.data->>'natural_meaning_as_of','as_of',instant))),null);
            if result#>>'{thread,revision}' is distinct from '3' or result#>'{thread,data}' is distinct from next_row->'data'
               or jsonb_array_length(result->'events') is distinct from 3
            then raise exception 'Unexpected authorization result'; end if;
            update emlis_delivery.initial set state='waiting'
                where input_id=e.id and owner_id=t.user_id and state='inspect' and claims=1;
            if not found then raise exception 'Lost recovery lock'; end if;
        end if;

        -- Preserve signature, owner, RLS, grants and all unchanged take logic.
        execute format('create or replace function public.emlis_cloud_take(p_worker_id uuid,p_request_id uuid,p_recover boolean)
            returns jsonb language plpgsql security invoker set search_path='''' set timezone=''UTC'' as %L',after_body);
        if not exists(select from pg_proc where oid=take_id and prosrc=after_body and not prosecdef
                   and proacl is not distinct from original_acl)
        then raise exception 'Unexpected take RPC identity or permissions'; end if;
        finished := true;
        if mode='rehearse' then raise sqlstate 'P9521'; end if;
    exception when sqlstate 'P9521' then
        if mode<>'rehearse' or not finished then raise; end if;
    end;
end $repair$;
