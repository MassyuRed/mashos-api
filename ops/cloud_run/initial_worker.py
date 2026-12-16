"""Single worker iteration for the isolated candidate. No CLI or background loop."""
from uuid import UUID


async def process_one(owner):
    """Run one claimed job. Never fall back to an unscoped write or blind retry."""
    from emlis_thread_config import application_mode
    from cocolon_meaning_experience_engine.natural_reply import PROFILE

    if (application_mode() != "active" or not owner.enforce_application_policy
            or not owner.paid_question_policy or owner.response_profile != PROFILE
            or not callable(owner.natural_reply_source)):
        return "paused"
    assignment = await owner.store._rpc("emlis_initial_take", {})
    if assignment is None:
        return "idle"
    fields = {"user_id", "input_id", "lease_token", "expected_attempt_id"}
    if type(assignment) is not dict or set(assignment) != fields:
        return "invalid"
    for key, value in assignment.items():
        if key == "expected_attempt_id" and value is None:
            continue
        try:
            if not isinstance(value, str) or not UUID(value).int:
                return "invalid"
        except ValueError:
            return "invalid"
    result = await owner.run_initial_job(**assignment)
    # No IDs, text, tokens or provider errors in worker output.
    if result.get("state") == "AWAITING_ANSWER":
        return "question"
    if result.get("state") == "COMPLETED" and result.get("current_observation"):
        return "complete"
    return "inspect"
