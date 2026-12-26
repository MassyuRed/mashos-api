"""One leased aggregate effect. Only the queue RPC writes to storage."""


async def queue_aggregate(input_id, kind, token, user_id):
    from astor_job_queue import JOBS_TABLE
    from astor_snapshot_enqueue import (
        ASTOR_SELF_STRUCTURE_SNAPSHOT_DEBOUNCE_SECONDS, _env_truthy)
    from supabase_client import sb_post_rpc

    if kind not in {"map", "account"}:
        raise ValueError("aggregate_kind_invalid")
    if JOBS_TABLE != "astor_jobs":
        raise RuntimeError("aggregate_queue_not_configured")
    if not _env_truthy("ASTOR_WORKER_QUEUE_ENABLED", "false"):
        raise RuntimeError("aggregate_queue_disabled")
    options = {"owner": user_id}
    if kind == "map":
        from analysis_observed_service import observed_enabled

        observed = observed_enabled() and _env_truthy("MYPROFILE_LATEST_AUTO_REFRESH_ENABLED", "true")
        delay = max(1, int(ASTOR_SELF_STRUCTURE_SNAPSHOT_DEBOUNCE_SECONDS or 20))
        options["observed"] = observed
        if observed:
            from analysis_cumulative_service import _map_refresh_queue_enabled, read_maps, watashi_map_plan_allowed

            if not _map_refresh_queue_enabled():
                return "skipped"
            current = await read_maps(user_id, limit=1, metadata_only=True)
            if not watashi_map_plan_allowed(current["subscription_tier"]) or current["items"]:
                return "skipped"
        else:
            delay = 0  # Pre-existing non-cumulative latest-report route.
    elif kind == "account":
        import astor_account_status_enqueue as account

        if not account.ASTOR_ACCOUNT_STATUS_ENQUEUE_ENABLED:
            return "skipped"
        delay = max(1, account.ASTOR_ACCOUNT_STATUS_DEBOUNCE_SECONDS)
    options["delay"] = delay
    try:
        response = await sb_post_rpc("emlis_cloud_queue_aggregate", {
            "p_input_id": input_id, "p_kind": kind, "p_token": token,
            "p_options": options}, timeout=6.0)
        if response.status_code == 200 and response.json() is True:
            return "queued"
    except Exception:
        pass
    # Neither repeat the write nor mark a potentially committed result as failed.
    raise RuntimeError("aggregate_reservation_unconfirmed")
