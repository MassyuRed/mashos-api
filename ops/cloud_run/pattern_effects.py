"""Worker-only structure analysis. Only the two lease-scoped RPCs may touch data."""
import asyncio
from copy import deepcopy
import json
import re


class _Snapshot:
    """The staged reducer's two storage hooks, confined to one private copy."""

    def __init__(self, owner, structures):
        self.owner = owner
        self.structures = deepcopy(structures)

    def get_user_patterns(self, uid):
        if uid != self.owner:
            raise ValueError("pattern_owner_mismatch")
        return {"structures": self.structures}

    def _write(self, uid, structures):
        if uid != self.owner or structures is not self.structures:
            raise ValueError("pattern_snapshot_mismatch")


def _compute(payload, structures):
    from astor_core import AstorEmotionPayload, AstorEngine
    from astor_patterns import StructurePatternsStore

    # The staged constructor loads only the packaged matcher dictionary.
    # Use its normalizer and matcher directly: handle() masks matcher failures.
    engine = AstorEngine()
    if not engine._matcher.struct_defs:
        raise ValueError("pattern_dictionary_missing")
    emotion = AstorEmotionPayload(
        user_id=payload["user_id"], created_at=payload["created_at"],
        emotions=payload["emotion_details"], memo=payload["memo"], is_secret=payload["is_secret"],
        emotion_strength_avg=payload["avg_strength"] if payload["avg_strength"] is not None else 0.0)
    record = engine._build_emotion_record(emotion)
    record["structures"] = [{"key": h.key, "score": h.score} for h in engine._matcher.match(record)]
    # Never attach a DB client or a fallback file to the reducer. No matches
    # leaves the snapshot intact, but its receipt must still be committed.
    state = _Snapshot(emotion.user_id, structures)
    StructurePatternsStore.update_with_emotion_record(state, record)
    json.dumps(state.structures, allow_nan=False)
    return state.structures


async def process_pattern(rpc, task, payload):
    """A lost response is not evidence that the transaction failed. Never resend."""
    try:
        import astor_patterns as patterns
        if (patterns.PATTERNS_TABLE != "mymodel_structure_patterns"
                or patterns.BACKEND_PREF not in ("", "supabase")
                or not hasattr(patterns.StructurePatternsStore, "_write")
                or task["p_kind"] != "ingest" or not task["p_input_id"] or not task["p_token"]
                or not payload["user_id"] or not payload["created_at"]):
            return "uncertain"
        claim = {"p_input_id": task["p_input_id"], "p_token": task["p_token"]}
        snapshot = await rpc("emlis_pattern_snapshot", dict(claim))
        if (type(snapshot) is not dict or type(snapshot.get("structures")) is not dict
                or not re.fullmatch(r"[0-9a-fA-F]{64}", snapshot.get("revision", ""))):
            return "uncertain"
        structures = await asyncio.to_thread(_compute, payload, snapshot["structures"])
        ok = await rpc("emlis_pattern_commit", {
            **claim, "p_revision": snapshot["revision"], "p_structures": structures})
        return "processed" if ok is True else "uncertain"
    except Exception:
        return "uncertain"
