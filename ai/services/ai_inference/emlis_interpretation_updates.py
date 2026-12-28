"""Owner-scoped rereads and limited reuse of the person's explanations.

No EIUS entry is an Emlis thread event, answer, Piece source or emotion.
Only the live, paid observation writer receives the optional context.
"""
from __future__ import annotations

import asyncio
from dataclasses import replace
import json
import re

import httpx

from cocolon_meaning_experience_engine.emlis_thread_contracts import InterpretationCorrectionSource
from cocolon_meaning_experience_engine.interpretation_update import needs_explanation
from cocolon_meaning_experience_engine.natural_reply import prepare_natural_reply, validate_reply
from emlis_ai_safety_triage import build_emlis_safety_triage_decision
from emlis_thread_store import ThreadStoreError
from health_consent_guard import ConsentRequired, ConsentUnavailable, require_bound_consent
from supabase_client import sb_post_rpc
from user_text import has_user_text


async def _rpc(owner, action, **body):
    try:
        consent = await require_bound_consent(owner)
    except ConsentRequired:
        raise ThreadStoreError("health_consent_required", 403) from None
    except ConsentUnavailable:
        raise ThreadStoreError("health_consent_unavailable", 503) from None
    try:
        response = await sb_post_rpc("emlis_interpretation_update", {
            "p_user_id": owner, "p_action": action, "p_body": body,
            "p_version": consent["version"], "p_revision": consent["revision"]}, timeout=8)
        result = response.json()
    except (httpx.HTTPError, ValueError):
        raise ThreadStoreError("eius_unavailable", 503) from None
    if not isinstance(result, dict):
        raise ThreadStoreError("eius_unavailable", 503)
    if result.get("error") == "paid" or result.get("code") == "42501":
        raise ThreadStoreError("eius_access_required", 403)
    if result.get("error") == "changed" or result.get("code") in ("23505", "40001"):
        raise ThreadStoreError("eius_changed", 409)
    if response.status_code != 200 or result.get("error"):
        raise ThreadStoreError("eius_unavailable", 503)
    return result


def _validate(text):
    if not isinstance(text, str) or not has_user_text(text) or "\x00" in text or len(text) > 2000:
        raise ThreadStoreError("eius_text_required", 422)


async def list_updates(owner, thread_id, cursor):
    values = await _rpc(owner, "list", thread_id=thread_id, cursor=cursor)
    items = values["items"]
    return {"items": items[:20], "next_cursor": items[19]["id"] if len(items) > 20 else None}


async def change(owner, entry_id, *, action, expected_revision, explanation):
    if action == "edit":
        _validate(explanation)
        if needs_explanation(explanation):
            raise ThreadStoreError("eius_more_detail_required", 422)
    elif explanation is not None:
        raise ThreadStoreError("eius_unexpected_text", 422)
    return await _rpc(owner, action, id=entry_id, expected_revision=expected_revision,
                      explanation=explanation)


async def reread(service, owner, thread_id, *, target_event_id, target_text,
                 explanation, expected_revision, idempotency_key):
    from emlis_thread_service import _request

    service._require_write()
    if not service.eius_enabled:
        raise ThreadStoreError("eius_unavailable", 503)
    _validate(explanation)
    _validate(target_text)

    async def current_source():
        raw = await service.store.read(owner, thread_id=thread_id)
        if raw.get("tier") not in ("plus", "premium"):
            raise ThreadStoreError("eius_access_required", 403)
        snapshot = await service._hydrate(owner, raw)
        dto = service._dto(snapshot)
        current = dto.get("current_observation")
        if (not dto["can_correct"] or not current or dto["revision"] != expected_revision
                or current["event_id"] != target_event_id):
            raise ThreadStoreError("eius_changed", 409)
        text = current["text"]
        start = text.find(target_text)
        if start < 0 or text.find(target_text, start + 1) >= 0:
            raise ThreadStoreError("correction_target_must_be_unique_excerpt", 422)
        return snapshot

    snap = await current_source()
    binding = dict(thread_id=thread_id, target_event_id=target_event_id, expected_revision=expected_revision)
    saved = await _rpc(owner, "submit", **binding, key=idempotency_key, target_text=target_text,
                       explanation=explanation, needs_detail=needs_explanation(explanation))
    row = saved["item"]
    if not saved["acquired"]:
        return row

    # Ephemeral correction retains CMEE's source/answer and safety checks. It is
    # never appended to the event stream consumed by the Piece source adapter.
    reply_text = None
    try:
        request = _request(snap)
        control = request.emlis_thread
        correction = InterpretationCorrectionSource(
            row["id"], thread_id, snap["thread"]["data"]["original_source_ref"],
            target_event_id, target_text, explanation, row["created_at"])
        control = replace(control, interpretation_corrections=(*control.interpretation_corrections, correction))
        material, safety = prepare_natural_reply(replace(request, emlis_thread=control), current_only=True)
        if safety.normal_observation_allowed:
            material = replace(material, polite_observation=True, eius_reread=True)
            service._require_write()
            reply = await asyncio.wait_for(service.natural_reply_source(material), timeout=180)
            candidate = validate_reply(reply, material).text
            if candidate.strip() not in (target_text.strip(), explanation.strip()):
                reply_text = candidate
    except (ValueError, TimeoutError, httpx.HTTPError, RuntimeError):
        # The explanation was admitted. Distinguish generation failure from
        # a failed save, and never log the body or automatically call again.
        reply_text = None
    await current_source()
    service._require_write()
    result = await _rpc(owner, "finish", **binding, id=row["id"], reply_text=reply_text)
    return result["item"]


_ROLES = re.compile(r"後輩|先輩|上司|部下|同僚|新人|友達|友人|先生|生徒|母親|父親|兄弟|姉妹|家族|恋人|夫婦|子ども")
_TERMS = re.compile(r"[一-龯々]{2,}|[ァ-ヶー]{3,}|[a-zA-Z0-9]{3,}")
_GENERIC = {"今日", "昨日", "明日", "今回", "今度", "自分", "仕事", "気持", "最近", "以前", "普通"}


def select_explanations(current, history, rows):
    """Rank only the already-admitted prior episodes. Never truncate a qualifier."""
    def scene(record):
        return " ".join(str(record.get(key) or "") for key in ("memo", "memo_action"))

    def terms(text):
        return set(_TERMS.findall(text)) - _GENERIC

    text = scene(current)
    roles, anchors = set(_ROLES.findall(text)), terms(text)
    categories = set(current.get("category") or [])
    allowed = {r["input_id"]: r["original"] for r in history}
    ranked = []
    for row in rows:
        original = allowed.get(row["input_id"])
        if not original:
            continue
        previous = scene(original)
        past_roles = set(_ROLES.findall(previous))
        if roles and past_roles and not roles.intersection(past_roles):
            continue
        old_categories = set(original.get("category") or [])
        if categories and old_categories and categories.isdisjoint(old_categories):
            continue
        score = len(anchors & terms(previous)) + 2 * len(roles & past_roles)
        if not score:
            continue
        if row.get("disputed"):
            # A bare objection is a constraint. Its AI target never becomes
            # evidence, even if all three available explanations are in use.
            ranked.append((score, row))
            continue
        explanation = row["explanation"]
        if (needs_explanation(explanation) or not build_emlis_safety_triage_decision(
                current_input=explanation).normal_observation_allowed):
            continue
        ranked.append((score, row))

    chosen = [row for _, row in ranked if row.get("disputed")]
    seen, remaining, slots = set(), 2000, 3
    for _, row in sorted(ranked, key=lambda pair: -pair[0]):
        if row.get("disputed"):
            continue
        value = row["explanation"]
        key = re.sub(r"\s+", "", value)
        if key in seen or len(value) > remaining:
            continue
        seen.add(key)
        chosen.append(row)
        remaining -= len(value)
        slots -= 1
        if slots == 0:
            break
    return chosen


async def read_context(owner, inputs):
    if not inputs:
        return []
    return (await _rpc(owner, "context", inputs=inputs))["items"]


def guards(rows):
    return [[row["id"], row["revision"]] for row in rows]


def writer_inputs(material):
    history = json.loads(material.material_json).get("past_user_records", [])
    if material.meaning_profile is None:
        return history
    visible = {row["input_id"]: row for row in history}
    return [visible[key] for key in material.eius_record_ids if key in visible]


def attach(material, rows):
    numbers = {record["input_id"]: i for i, record in enumerate(writer_inputs(material), 2)}
    items = [{"record": numbers[row["input_id"]],
              **({"interpretation_disputed": True} if row.get("disputed") else
                 {"at": row["created_at"], "person_explanation": row["explanation"]})}
             for row in rows]
    return replace(material, eius_context_json=json.dumps(items, ensure_ascii=False, separators=(",", ":")))
