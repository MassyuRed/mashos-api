# -*- coding: utf-8 -*-
from __future__ import annotations

"""Canonical EmlisAI reply orchestration after the I5 single cutover.

The public callable contract is unchanged.  Substantive current-input replies
now have one source of truth:

Evidence Ledger -> GroundedObservationPlan -> GroundedSentencePlan ->
functional Surface -> semantic Gate -> ReplyEnvelope.

The pre-I5 composer/recomposition/recovery body routes are intentionally not
imported here.  Safety support and emergency remain non-observation outcomes
owned by their separate safety perimeter.
"""

from typing import Any, Dict, List, Optional
from uuid import uuid4

from emlis_ai_capability import resolve_emlis_ai_capability_for_tier
from emlis_ai_current_input_bundle import normalize_emlis_current_input
from emlis_ai_evidence_ledger_service import (
    build_evidence_ledger,
    build_evidence_span_resolver,
)
from emlis_ai_grounded_observation_gate import (
    RECEPTION_GATE_REPORT_FIELDS,
    GroundedObservationGateReport,
    evaluate_grounded_observation_gate,
    grounded_gate_meta_is_body_free,
)
from emlis_ai_grounded_observation_plan import build_grounded_observation_plan
from emlis_ai_grounded_sentence_surface import (
    GROUND_RECOVERY_STAGES,
    GROUND_SURFACE_GENERATION_PATH,
    GROUND_SURFACE_RESULT_SCHEMA_VERSION,
    GroundedSentenceSurfaceError,
    GroundedSurfaceResult,
    build_grounded_sentence_plan,
    build_reception_recovery_sentence_plan,
    realize_grounded_sentence_plan,
)
from emlis_ai_observation_integrator_service import integrate_perspective_board
from emlis_ai_perspective_board import build_perspective_board
from emlis_ai_perspective_observers import run_perspective_observers
from emlis_ai_response_contract import (
    EMLIS_INTERNAL_RESPONSE_CONTRACT_META_KEY,
    EMLIS_INTERNAL_RESPONSE_CONTRACT_SCHEMA_VERSION,
    EMLIS_INTERNAL_RESPONSE_CONTRACT_VERSION_META_KEY,
    ResponseKind,
    build_emlis_internal_response_contract,
)
from emlis_ai_safety_triage import (
    TRIAGE_SAFETY_BLOCKED_EMERGENCY,
    TRIAGE_SAFETY_SUPPORT_REQUIRED,
    TRIAGE_SELF_DENIAL_SAFE_STATE_ANSWER,
    build_emlis_safety_triage_decision,
)
from emlis_ai_types import ReplyEnvelope


def _response_kind(*, safety_kind: str, material_quality: str) -> str:
    if safety_kind == TRIAGE_SELF_DENIAL_SAFE_STATE_ANSWER:
        return ResponseKind.SELF_DENIAL_SAFE_STATE_ANSWER.value
    if safety_kind == TRIAGE_SAFETY_SUPPORT_REQUIRED:
        return ResponseKind.SAFETY_SUPPORT_REQUIRED.value
    if safety_kind == TRIAGE_SAFETY_BLOCKED_EMERGENCY:
        return ResponseKind.SAFETY_BLOCKED_EMERGENCY.value
    if material_quality in {"limited_grounding", "labels_only_limited"}:
        return ResponseKind.LIMITED_GROUNDING_OBSERVATION.value
    if material_quality == "short_state_sufficient":
        return ResponseKind.LOW_INFORMATION_OBSERVATION.value
    return ResponseKind.NORMAL_OBSERVATION.value


def _reply_kind(response_kind: str) -> str:
    if response_kind == ResponseKind.NORMAL_OBSERVATION.value:
        return "eligible_observation"
    if response_kind == ResponseKind.LOW_INFORMATION_OBSERVATION.value:
        return "low_information_observation"
    return response_kind


def _safe_grounded_gate_meta_fallback(report: Any) -> Dict[str, Any]:
    """Rebuild the exact body-free report envelope without virtual overrides."""

    return GroundedObservationGateReport.as_body_free_meta(report)


_NLS_V3_STEP10_PUBLIC_ROUTING_STATE = "disabled"


def _step10_dormant_v3_public_hook(
    *,
    user_id: str,
    current_input: Dict[str, Any],
) -> ReplyEnvelope | None:
    """Default-off one-way connection point; Step 10 cannot activate owner v3.

    The disabled branch deliberately performs no v3 import.  This keeps the v1
    production owner importable even if a dormant v3 dependency is unavailable.
    Offline batch tooling uses the explicit private bridge below.
    """

    _ = (user_id, current_input)
    if _NLS_V3_STEP10_PUBLIC_ROUTING_STATE == "disabled":
        return None
    raise RuntimeError("nls_v3_step10_public_activation_forbidden")


def _render_emlis_ai_reply_v3_dormant(
    *,
    current_input: Dict[str, Any],
    candidate_version_id: str,
    runtime_state: Any = None,
    execution_scope: str = "offline_batch",
    tester_authority: Any = None,
    account_identity_commitment: str | None = None,
    map_to_reply_envelope: bool = False,
) -> Any:
    """Private local/test bridge to the exact future runtime adapter bytes."""

    from emlis_ai_dormant_runtime_adapter_v3 import (
        DEFAULT_RUNTIME_STATE,
        execute_dormant_v3,
        map_verified_v3_bytes_to_reply_envelope,
    )

    execution = execute_dormant_v3(
        current_input,
        candidate_version_id=candidate_version_id,
        runtime_state=(
            DEFAULT_RUNTIME_STATE if runtime_state is None else runtime_state
        ),
        execution_scope=execution_scope,
        tester_authority=tester_authority,
        account_identity_commitment=account_identity_commitment,
    )
    if map_to_reply_envelope:
        return map_verified_v3_bytes_to_reply_envelope(execution)
    return execution


async def render_emlis_ai_reply(
    *,
    user_id: str,
    subscription_tier: Any,
    current_input: Dict[str, Any],
    display_name: Optional[str] = None,
    timezone_name: Optional[str] = None,
    composer_client: Any = None,
) -> ReplyEnvelope:
    """Render one immediate observation through the I5 canonical path.

    The retained optional arguments keep callers stable.  They cannot select a
    second substantive body path after cutover.
    """

    # Exactly one generation owner. Legacy clients receive only the validated,
    # saved current body through their existing passed-only wire contract.
    from emlis_thread_config import application_mode, writes_enabled
    mode = application_mode()
    if mode != "legacy" and current_input.get("id"):
        from emlis_thread_factory import application_thread_service, schedule_initial_reply
        owner = application_thread_service()
        if owner.response_profile:
            # The natural thread admits text from either memo field.
            # Selection-only records are already saved and will not create a thread.
            has_text = any(str(current_input.get(field) or "").strip() for field in ("memo", "memo_action"))
            pending = has_text and writes_enabled() and callable(owner.natural_reply_source)
            if pending:
                schedule_initial_reply(owner, user_id, str(current_input["id"]))
            return ReplyEnvelope(comment_text="", meta={
                "observation_status": "unavailable", "used_sources": ["current_input"],
                "rejection_reasons": ["thread_reply_pending" if pending else "thread_body_unavailable"],
            }, used_evidence=[], evidence_by_line={}, used_memory_layers=[], fallback_used=False)
        dto = await (owner.start(user_id, str(current_input["id"])) if writes_enabled()
                     else owner.get(user_id, str(current_input["id"])))
        text = str((dto.get("current_observation") or {}).get("text") or "").strip() if mode != "development" else ""
        return ReplyEnvelope(comment_text=text, meta={
            "observation_status": "passed" if text else "unavailable", "used_sources": ["current_input"],
            "rejection_reasons": [] if text else ["thread_body_unavailable"],
        }, used_evidence=[], evidence_by_line={}, used_memory_layers=[], fallback_used=False)

    dormant_override = _step10_dormant_v3_public_hook(
        user_id=user_id,
        current_input=current_input,
    )
    if dormant_override is not None:
        return dormant_override

    _ = (user_id, display_name, timezone_name, composer_client)
    trace_id = f"emlisobs-{uuid4().hex[:16]}"
    capability = resolve_emlis_ai_capability_for_tier(subscription_tier)
    normalized_input = normalize_emlis_current_input(current_input)

    evidence_spans = tuple(build_evidence_ledger(normalized_input))
    resolver = build_evidence_span_resolver(
        evidence_spans,
        current_input=normalized_input,
    )
    reports = tuple(run_perspective_observers(evidence_spans))
    board = build_perspective_board(
        evidence_spans=evidence_spans,
        reports=reports,
    )
    graph = integrate_perspective_board(board=board)
    safety_decision = build_emlis_safety_triage_decision(
        current_input=normalized_input,
        graph=graph,
        evidence_spans=evidence_spans,
    )
    plan = build_grounded_observation_plan(
        normalized_input,
        evidence_spans=evidence_spans,
        reports=reports,
        board=board,
        graph=graph,
        safety_decision=safety_decision,
    )

    selected_sentence_plan = None
    selected_surface = None
    selected_gate = None
    attempted_stages: List[str] = []
    skipped_stages: List[str] = []
    recovery_failure_codes: List[str] = []
    base_sentence_plan = build_grounded_sentence_plan(
        plan,
        resolver,
        recovery_stage="full",
    )
    for recovery_stage in GROUND_RECOVERY_STAGES:
        reception_plan = plan.response_plan.human_reception_plan
        if (
            recovery_stage == "minimal_grounded"
            and reception_plan is not None
            and (
                reception_plan.depth_policy.level != "minimal"
                or reception_plan.depth_policy.safety_mode != "standard"
                or len(reception_plan.moves) != 1
            )
        ):
            skipped_stages.append(recovery_stage)
            continue
        attempted_stages.append(recovery_stage)
        try:
            sentence_plan = (
                base_sentence_plan
                if recovery_stage == "full"
                else build_reception_recovery_sentence_plan(
                    base_sentence_plan,
                    plan,
                    resolver,
                    recovery_stage=recovery_stage,
                )
            )
            surface_result = realize_grounded_sentence_plan(
                sentence_plan,
                plan,
                resolver,
            )
        except GroundedSentenceSurfaceError:
            recovery_failure_codes.append(
                f"recovery_stage_surface_failed:{recovery_stage}"
            )
            continue
        gate_report = evaluate_grounded_observation_gate(
            plan=plan,
            sentence_plan=sentence_plan,
            surface_result=surface_result,
            resolver=resolver,
            product_readfeel_status="not_evaluated",
        )
        selected_sentence_plan = sentence_plan
        selected_surface = surface_result
        selected_gate = gate_report
        if gate_report.passed or gate_report.public_observation_status in {
            "safety_blocked",
            "unavailable",
        }:
            break

    if (
        selected_sentence_plan is None
        or selected_surface is None
        or selected_gate is None
    ):
        selected_sentence_plan = base_sentence_plan
        selected_surface = GroundedSurfaceResult(
            schema_version=GROUND_SURFACE_RESULT_SCHEMA_VERSION,
            generation_path=GROUND_SURFACE_GENERATION_PATH,
            status="generated",
            recovery_stage=base_sentence_plan.recovery_stage,
            text="",
            lines=(),
            required_nucleus_ids=base_sentence_plan.required_nucleus_ids,
            covered_required_nucleus_ids=(),
            required_relation_ids=base_sentence_plan.required_relation_ids,
            covered_required_relation_ids=(),
            unresolved_evidence_span_ids=(),
            required_coverage_preserved=False,
            fact_boundary_covered=False,
            human_follow_covered=False,
            limited_opposition_covered=False,
        )
        selected_gate = evaluate_grounded_observation_gate(
            plan=plan,
            sentence_plan=selected_sentence_plan,
            surface_result=selected_surface,
            resolver=resolver,
            product_readfeel_status="not_evaluated",
        )

    visible_contract_guard_required = selected_surface.status == "generated"
    visible_contract_guard_passed = bool(
        not visible_contract_guard_required
        or (
            selected_gate.two_stage_contract_gate == "passed"
            and selected_gate.mechanical_restatement_gate == "passed"
            and selected_gate.two_stage_observation_section_present
            and selected_gate.two_stage_reception_section_present
        )
    )
    reception_contract_guard_required = selected_surface.status == "generated"
    reception_contract_guard_passed = bool(
        not reception_contract_guard_required
        or (
            selected_gate.reception_gate_required
            and selected_gate.all_reception_gates_passed
            and all(
                getattr(selected_gate, field_name) == "passed"
                for field_name in RECEPTION_GATE_REPORT_FIELDS
            )
        )
    )

    raw_gate_meta = selected_gate.as_body_free_meta()
    gate_meta_body_free_passed = grounded_gate_meta_is_body_free(raw_gate_meta)
    gate_meta = (
        raw_gate_meta
        if gate_meta_body_free_passed
        else _safe_grounded_gate_meta_fallback(selected_gate)
    )
    if not grounded_gate_meta_is_body_free(gate_meta):
        raise RuntimeError("grounded_gate_meta_safe_fallback_invalid")

    final_contract_guard_passed = bool(
        visible_contract_guard_passed
        and reception_contract_guard_passed
        and gate_meta_body_free_passed
    )
    final_return_eligible = bool(
        selected_surface.status == "generated"
        and selected_gate.passed
        and selected_gate.public_observation_status == "passed"
        and final_contract_guard_passed
    )
    public_status = selected_gate.public_observation_status
    rejection_reasons = list(selected_gate.rejection_reasons)
    if selected_surface.status == "generated":
        public_status = "passed" if final_return_eligible else "rejected"
        if selected_gate.passed != (
            selected_gate.public_observation_status == "passed"
        ):
            rejection_reasons.append(
                "runtime_gate_public_status_inconsistent"
            )
        if not visible_contract_guard_passed:
            rejection_reasons.append("runtime_visible_contract_guard_failed")
        if not reception_contract_guard_passed:
            rejection_reasons.append(
                "runtime_reception_contract_guard_failed"
            )
        if not gate_meta_body_free_passed:
            rejection_reasons.append(
                "grounded_gate_meta_body_free_guard_failed"
            )
    final_text = (
        selected_surface.text.strip()
        if final_return_eligible
        else ""
    )
    response_kind = _response_kind(
        safety_kind=plan.safety_policy.safety_kind,
        material_quality=plan.input_profile.material_quality,
    )
    reply_kind = _reply_kind(response_kind)

    gate_meta.update(
        {
            "recovery_steps": list(attempted_stages),
            "recovery_skipped_stages": list(skipped_stages),
            "recovery_failure_codes": list(recovery_failure_codes),
            "semantic_plan_schema_version": plan.schema_version,
            "sentence_plan_schema_version": selected_sentence_plan.schema_version,
            "surface_schema_version": selected_surface.schema_version,
            "public_reply_path_connected": True,
            "generation_method": "functional_atom_grounded_realizer",
            "composer_source": "grounded_plan_realizer",
            "runtime_visible_contract_guard": (
                "passed"
                if visible_contract_guard_required and visible_contract_guard_passed
                else "failed"
                if visible_contract_guard_required
                else "not_evaluated"
            ),
            "runtime_reception_contract_guard": (
                "passed"
                if reception_contract_guard_required
                and reception_contract_guard_passed
                else "failed"
                if reception_contract_guard_required
                else "not_evaluated"
            ),
            "runtime_gate_meta_body_free_guard": (
                "passed" if gate_meta_body_free_passed else "failed"
            ),
            "runtime_final_contract_guard": (
                "passed"
                if selected_surface.status == "generated"
                and final_return_eligible
                else "failed"
                if selected_surface.status == "generated"
                else "not_evaluated"
            ),
        }
    )

    meta: Dict[str, Any] = {
        "version": "emlis_ai_v3",
        "kernel_version": "grounded_adaptive_observation.i5.v1",
        "tier": str(getattr(capability, "tier", "") or "free"),
        "observation_status": public_status,
        "public_observation_status": public_status,
        "public_comment_present": bool(final_text),
        "observation_reply_kind": reply_kind,
        "observation_trace_id": trace_id,
        "trace_id": trace_id,
        "rejection_reasons": rejection_reasons,
        "generation_path": selected_gate.generation_path,
        "generation_method": "functional_atom_grounded_realizer",
        "composer_source": "grounded_plan_realizer",
        "delivery_status": public_status,
        "semantic_quality_gate": selected_gate.semantic_quality_gate,
        "product_readfeel_status": selected_gate.product_readfeel_status,
        "grounded_observation": gate_meta,
        "used_sources": ["current_input"],
        "used_memory_layers": ["canonical_history"],
        "fallback_used": False,
        "fixed_sentence_template_used": selected_gate.fixed_semantic_surface_used,
        "case_specific_route_used": False,
        "example_cue_route_used": selected_gate.example_cue_route_used,
        "label_only_assembly_used": selected_gate.label_only_assembly_used,
        "synthetic_evidence_id_used": selected_gate.synthetic_evidence_id_used,
        "raw_input_included": False,
        "raw_text_included": False,
        "comment_text_included": False,
        "comment_text_body_included": False,
        "candidate_body_included": False,
        "public_contract_changed": False,
        "api_route_changed": False,
        "db_physical_name_changed": False,
        "rn_visible_contract_changed": False,
        "p5_p6_overlay": {
            "base_current_input_gate_passed": bool(final_text),
            "overlay_applied": False,
            "p5_status": "human_qa_pending",
            "p6_status": "p5_dependency_hold",
            "product_readfeel_status": "not_evaluated",
            "comment_text_body_included": False,
            "raw_input_included": False,
        },
    }

    if public_status in {"passed", "safety_blocked"}:
        contract = build_emlis_internal_response_contract(
            response_kind,
            reason="grounded_observation_i5_canonical_reply",
            repair_attempts=[],
            public_observation_status=public_status,
        )
        meta[EMLIS_INTERNAL_RESPONSE_CONTRACT_VERSION_META_KEY] = (
            EMLIS_INTERNAL_RESPONSE_CONTRACT_SCHEMA_VERSION
        )
        meta[EMLIS_INTERNAL_RESPONSE_CONTRACT_META_KEY] = contract

    return ReplyEnvelope(
        comment_text=final_text,
        meta=meta,
        used_evidence=[],
        evidence_by_line={},
        used_memory_layers=["canonical_history"],
        fallback_used=False,
    )


__all__ = ["render_emlis_ai_reply"]
