"""No local clock or automatic retry of an uncertain claim or completion."""
import os
from uuid import uuid4


async def _rpc(name, payload):
    from supabase_client import sb_post_rpc
    response = await sb_post_rpc(name, payload, timeout=5.0)
    if response.status_code != 200 or response.json() is not True:
        raise RuntimeError("Schedule needs reconciliation")


async def begin(role):
    if (role not in ("daily", "push") or os.getenv("CLOUD_RUN_JOB") != "emlis-" + role
            or os.getenv("CLOUD_RUN_TASK_INDEX") != "0" or os.getenv("CLOUD_RUN_TASK_COUNT") != "1"
            or os.getenv("CLOUD_RUN_TASK_ATTEMPT") != "0"):
        raise RuntimeError("Only the first task of a single scheduled execution may run")
    attempt = str(uuid4())
    await _rpc("emlis_cloud_schedule", {"p_role": role, "p_attempt": attempt, "p_finish": False})
    return attempt


async def complete(role, attempt):
    await _rpc("emlis_cloud_schedule", {"p_role": role, "p_attempt": attempt, "p_finish": True})


async def bundle(attempt, user, distribution, *, finish):
    await _rpc("emlis_cloud_bundle", {"p_attempt": attempt, "p_user_id": user,
                                      "p_distribution_key": distribution, "p_finish": finish})
