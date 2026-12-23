-- Additive server-only withdrawal-management lookup.
-- Deliberately preserve the 3-field processing grant RPC used by all live roles.
-- No consent event, user record, or active notice is modified by this migration.
BEGIN;
CREATE FUNCTION emlis_health_consent.withdrawn_access(p_user_id uuid)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog
AS $fn$
    SELECT jsonb_build_object(
        'version', d.version,
        'revision', COALESCE(e.revision, 0),
        'withdrawn', COALESCE(
            d.version IS NOT NULL
            AND e.decision = 'withdrawn'
            AND e.health IS FALSE AND e.overseas IS FALSE
            AND u.id IS NOT NULL AND u.is_anonymous IS FALSE
            AND u.deleted_at IS NULL AND u.email_confirmed_at IS NOT NULL
            AND (u.banned_until IS NULL OR u.banned_until <= statement_timestamp())
            AND EXISTS (
                SELECT 1 FROM emlis_health_consent.events g
                WHERE g.user_id = p_user_id AND g.revision < e.revision
                  AND g.decision = 'granted' AND g.health IS TRUE AND g.overseas IS TRUE
            ), false)
    )
    FROM (SELECT 1) AS seed
    LEFT JOIN emlis_health_consent.active_document AS d ON d.singleton
    LEFT JOIN LATERAL (
        SELECT revision, decision, health, overseas
        FROM emlis_health_consent.events
        WHERE user_id = p_user_id
        ORDER BY revision DESC LIMIT 1
    ) AS e ON true
    LEFT JOIN auth.users AS u ON u.id = p_user_id;
$fn$;
REVOKE ALL ON FUNCTION emlis_health_consent.withdrawn_access(uuid) FROM public, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION emlis_health_consent.withdrawn_access(uuid) TO service_role;

CREATE FUNCTION public.emlis_server_withdrawn_access(p_user_id uuid)
RETURNS jsonb LANGUAGE sql STABLE SECURITY INVOKER SET search_path = pg_catalog
AS $api$
    SELECT emlis_health_consent.withdrawn_access($1);
$api$;
REVOKE ALL ON FUNCTION public.emlis_server_withdrawn_access(uuid) FROM public, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.emlis_server_withdrawn_access(uuid) TO service_role;

CREATE OR REPLACE FUNCTION emlis_health_consent.record_choice(p_user_id uuid, p_version text, p_change jsonb)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog'
AS $function$
declare
    doc text;
    latest emlis_health_consent.events%rowtype;
    prev integer;
    chosen text;
    affirmative boolean;
begin
    -- Reject stale servers and clients. A concurrent cutover waits until this call ends.
    select version into doc from emlis_health_consent.active_document
        where singleton for share;
    if doc is null or p_user_id is null or p_version is distinct from doc then
        return '{"conflict":true}'::jsonb;
    end if;
    perform pg_advisory_xact_lock(hashtextextended(p_user_id::text,671923));
    select * into latest from emlis_health_consent.events
      where user_id = p_user_id order by revision desc limit 1;
    prev := coalesce(latest.revision, 0);
    if p_change is null then
        -- Withdrawal is a continuing denial, not consent to a new notice.
        -- Present the same historical refusal and revision on the current
        -- notice so the owner retains account/data-management access.
        if latest.decision = 'withdrawn' and latest.version is distinct from doc then
            return jsonb_build_object('user_id', p_user_id, 'version', doc,
                'decision','withdrawn','health',false,'overseas',false,
                'revision',prev,'recorded_at',latest.recorded_at);
        end if;
        if latest.version is distinct from doc or latest.decision = 'declined' then
            return jsonb_build_object('user_id', p_user_id, 'version', doc,
                'decision','pending','health',false,'overseas',false,
                'revision',prev,'recorded_at',null);
        end if;
        return to_jsonb(latest);
    end if;

    chosen := p_change->>'decision';
    affirmative := chosen = 'granted';
    -- Exact key set, exact types. Compare against the current revision.
    if chosen is null or chosen not in ('granted','withdrawn')
       or p_change is distinct from jsonb_build_object('version',doc,'decision',chosen,
           'health',affirmative,'overseas',affirmative,'expected_revision',prev) then
        return '{"conflict":true}'::jsonb;
    end if;
    if chosen = 'withdrawn' and (latest.version is distinct from doc or latest.decision is distinct from 'granted') then
        return '{"conflict":true}'::jsonb;
    end if;
    if chosen = 'granted' and latest.version = doc and latest.decision = 'granted' then
        return '{"conflict":true}'::jsonb;
    end if;

    -- Concurrent requests with the same revision compete for one primary key.
    -- A lost write must force reread, never silently overwrite the user's choice.
    insert into emlis_health_consent.events (user_id,revision,version,decision,health,overseas)
      values (p_user_id,prev+1,doc,chosen,affirmative,affirmative)
      on conflict (user_id,revision) do nothing returning * into latest;
    if not found then
        return '{"conflict":true}'::jsonb;
    end if;
    -- The successful consent event is a generation boundary. No old lease or
    -- queued generation is allowed to survive it, including a quick regrant.
    update emlis_delivery.initial set state='inspect',token=null,expires_at=null
      where owner_id=p_user_id and state in ('waiting','leased','admitted','started');
    update emlis_delivery.effects f set state='inspect',token=null,expires_at=null
      from emlis_delivery.initial i where i.input_id=f.input_id and i.owner_id=p_user_id
        and f.state in ('waiting','leased');
    update public.astor_jobs set status='failed',worker_id=null,finished_at=clock_timestamp(),
      last_error='health_consent_changed',updated_at=greatest(clock_timestamp(),updated_at+interval '1 microsecond')
      where user_id=p_user_id and status in ('queued','running')
        and job_type in ('myprofile_latest_refresh_v1','analyze_self_structure_standard_v1',
          'analyze_self_structure_deep_v1','deep_insight_records_assessment_v1',
          'snapshot_generate_v1','analyze_emotion_structure_standard_v1','analyze_emotion_structure_deep_v1',
          'generate_premium_reflections_v1','inspect_reflection_v1',
          'refresh_account_status_v1','inspect_account_status_v1','refresh_friend_feed_v1','inspect_friend_feed_v1');
    -- Invalidate prior-generation health notification deliveries without
    -- deleting the original record, notification feed or unrelated notices.
    update public.web_push_events set expires_at=least(expires_at,clock_timestamp())
      where kind in ('emotion_log','watashi_map_updated','deep_insight_theme_ready','deep_insight_record_ready')
        and (owner_id=p_user_id or actor_id=p_user_id) and expires_at>clock_timestamp();
    update public.astor_jobs j set status='failed',worker_id=null,finished_at=clock_timestamp(),
        last_error='health_consent_changed',updated_at=greatest(clock_timestamp(),j.updated_at+interval '1 microsecond')
      where j.status in ('queued','running')
        and ((j.job_type='send_fcm_push_v1'
          and coalesce(j.payload->>'event_type',j.payload#>>'{data,type}') in
            ('emotion_log','watashi_map_updated','deep_insight_theme_ready','deep_insight_record_ready')
          and (j.user_id=p_user_id or j.payload->>'actor_user_id'=p_user_id::text
            or (j.payload->'recipient_user_ids') ? p_user_id::text))
        or (j.job_type='send_web_push_v1' and exists(
          select 1 from public.web_push_events e where e.id::text=j.payload->>'event_id'
            and e.kind in ('emotion_log','watashi_map_updated','deep_insight_theme_ready','deep_insight_record_ready')
            and (e.owner_id=p_user_id or e.actor_id=p_user_id))));
    return to_jsonb(latest);
end;
$function$;
NOTIFY pgrst, 'reload schema';
COMMIT;
