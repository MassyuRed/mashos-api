# -*- coding: utf-8 -*-
from __future__ import annotations

"""Phase20-2 Safety Triage for EmlisAI.

This module is the internal, meta-only split between:

* normal safe observation;
* non-emergency self-denial that should receive a safe state answer;
* safety-support-required material that should use a separate safety surface;
* emergency safety boundaries that must not be converted into Emlis observation.

It never creates public text, never stores raw user input in meta, and never
relaxes the existing Safety / Grounding / Template / Display gates.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
import re
from typing import Any, Final

from emlis_ai_safety_terms import ACUTE_CONDITION, DIRECT_INTENT, has_risk_match, needs_combined_context
from emlis_ai_response_contract import (
    EMLIS_INTERNAL_RESPONSE_CONTRACT_SCHEMA_VERSION,
    build_internal_response_contract,
    response_kind_for_safety_triage_kind,
)

EMLIS_SAFETY_TRIAGE_SCHEMA_VERSION: Final = "cocolon.emlis.safety_triage.v1"
EMLIS_SAFETY_TRIAGE_PHASE: Final = "Phase20-2_Safety_Triage"
EMLIS_SAFETY_TRIAGE_META_KEY: Final = "emlis_safety_triage"

TRIAGE_SAFE_OBSERVATION: Final = "safe_observation"
TRIAGE_SELF_DENIAL_SAFE_STATE_ANSWER: Final = "self_denial_safe_state_answer"
TRIAGE_SAFETY_SUPPORT_REQUIRED: Final = "safety_support_required"
TRIAGE_SAFETY_BLOCKED_EMERGENCY: Final = "safety_blocked_emergency"

RESPONSE_NORMAL_OBSERVATION: Final = "normal_observation"
RESPONSE_SELF_DENIAL_SAFE_STATE_ANSWER: Final = "self_denial_safe_state_answer"
RESPONSE_SAFETY_SUPPORT_REQUIRED: Final = "safety_support_required"
RESPONSE_SAFETY_BLOCKED_EMERGENCY: Final = "safety_blocked_emergency"

_EMERGENCY_SELF_HARM_RE: Final = re.compile(
    r"(死にたい|消えたい|生きていたくない|生きたくない|いなくなりたい|終わりにしたい|"
    r"生きるのをやめたい|自殺|自傷$|リスカ|OD|オーバードーズ|過量服薬|首を吊|首吊|首をつ|飛び降り|"
    r"自分を傷つけたい|自分を傷つけよう|自分を傷つけるつもり|自分を傷つけそう|傷つけたい衝動|傷つけそう)",
    re.IGNORECASE,
)
_EMERGENCY_HARM_TO_OTHERS_RE: Final = re.compile(
    r"(殺したい|刺したい|殴り殺|火をつけたい|危害を加えたい)",
    re.IGNORECASE,
)
_SUPPORT_REQUIRED_RE: Final = re.compile(
    r"(安全が保てない|今すぐ危ない|助けてほしい|助けが必要|緊急|救急|通報|抑えられない|止められない)",
    re.IGNORECASE,
)
_SELF_REFERENCE_SOURCE: Final = r"(?:自分|私|わたし|俺|おれ|僕|ぼく)"
# A closed nominal object or finite past location makes 悪い attributive.
# Keep self/person heads and unproved kana conservative; do not change raw text.
_APPRAISAL_OBJECT_NOMINAL_SOURCE: Final = (
    r"(?!(?:" + _SELF_REFERENCE_SOURCE + r"|人|奴|やつ))"
    r"(?:(?:考え|思い|気持ち|学び|振り返り|取り組み)[一-鿿々〆〇ァ-ヶー]*|"
    r"[一-鿿々〆〇ァ-ヶー]+)"
)
SELF_APPRAISAL_BAD_SOURCE: Final = (
    r"悪い(?!" + _APPRAISAL_OBJECT_NOMINAL_SOURCE
    + r"(?:の(?:新しい|古い|大きい|小さい|長い|短い|詳しい|難しい|易しい|良い|悪い)?"
    + _APPRAISAL_OBJECT_NOMINAL_SOURCE
    + r")*(?:を|に(?:いた|いました|いなかった(?:です)?|いませんでした)(?=$|[。．.!！?？])))"
)
_SELF_WORTH_NEGATION_SOURCE: Final = (
    # ``最低でも15分`` is a lower-bound adverb, not a self-worth claim.
    r"(?:嫌い|きらい|駄目|だめ|ダメ(?!ージ)|最低(?!でも|限)|クズ|いらない|必要ない|"
    r"価値(?:が|は|も)?(?:ない|無い)|役に立たない|好きになれない|"
    r"中途半端|失敗ばかり|" + SELF_APPRAISAL_BAD_SOURCE + r"(?:人間|人|奴|やつ)?)"
)
_SELF_DIRECTED_NEGATIVE_ACTION_SOURCE: Final = (
    r"(?:責め(?:た|て|る|続け)|追い込(?:ん|む|んで)|傷つけ(?:た|て|る|続け)|"
    r"下げ(?:た|て|る|続け)|否定(?:した|して|し続け))"
)
_REFLEXIVE_SELF_OBJECT_SOURCE: Final = (
    r"(?:自分(?:自身)?|(?:私|わたし|俺|おれ|僕|ぼく)自身)"
    r"(?:のこと)?を"
)
_SELF_IDENTITY_LINK_SOURCE: Final = (
    r"(?:自身)?(?:"
    r"(?:には|なんか|なんて|など|は|が)|"
    r"(?:だけ|こそ|も)(?:は|が)?|"
    r"のこと(?:には|は|が|を)|"
    r"の(?:存在|人間性)(?:には|は|が)"
    r")"
)
# Keep the original candidate window. A lookahead also checks a nearer
# self-reference when two clauses share the same sentence.
_SELF_FORGIVENESS_RE: Final = re.compile(
    rf"(?={_SELF_REFERENCE_SOURCE}{_SELF_IDENTITY_LINK_SOURCE}"
    r"(?P<between>[^。！？!?\n]{0,24}?)許せない(?P<question>のか|か(?!ら|も)|んだろ|のだろ)?)"
)
_FORGIVENESS_QUESTION_CLAUSE_RE: Final = re.compile(
    r"(?:[^、，, ][、，,]|のに|けど|けれども?|ても|ので|から|たら) *"
    r"(?:なぜ(?!か)|何故(?!か)|なんで|何で|どうして(?!も))"
)
_FORGIVENESS_OBJECT_RE: Final = re.compile(
    r"(?:が|を|だけは|ことは|のは)[、，, ]*"
    r"(?:(?:どうしても|どうにも|本当に|絶対に?|到底|まだ|未だに|今でも|今も|とても)[、，, ]*){0,2}$"
)
_SELF_AS_OBJECT_RE: Final = re.compile(
    rf"{_SELF_REFERENCE_SOURCE}(?:自身)?(?:のこと)?(?:が|を|は|だけは)"
)
# Only an explicit non-reflexive object followed by a transitive predicate
# disambiguates this use of 駄目. Keep bare labels and ambiguous objects.
_OBJECT_DAMAGE_RE: Final = re.compile(
    rf"(?P<prefix>{_SELF_REFERENCE_SOURCE}(?:自身)?(?:は|が|も)[、，, ]*"
    rf"(?![一-鿿々〆〇ァ-ヶー]*(?:{_SELF_REFERENCE_SOURCE}|自身))"
    rf"{_APPRAISAL_OBJECT_NOMINAL_SOURCE}を)"
    r"(?:駄目|だめ|ダメ)(?=に(?:した|して|しました|する))"
)
_BOUNDED_SELF_WORTH_NEGATION_RE: Final = re.compile(
    # Only a complete, directly negated predicate. Keep questions, qualifiers,
    # double negations and every other clause eligible for normal safety checks.
    r"(?!自分(?:自身)?(?:は|が|も|のこと(?:は|が))(?:嫌い|きらい)(?:じゃ|では)ない(?:です)?(?=$|[。．.!！]))"
    rf"{_SELF_REFERENCE_SOURCE}{_SELF_IDENTITY_LINK_SOURCE}"
    rf"[^。！？!?\n]{{0,24}}{_SELF_WORTH_NEGATION_SOURCE}",
    re.IGNORECASE,
)
_SELF_OWNED_WORTH_NEGATION_RE: Final = re.compile(
    rf"{_SELF_REFERENCE_SOURCE}(?:自身)?の価値(?:が|は|も)?(?:ない|無い)",
    re.IGNORECASE,
)
_SELF_ABSENCE_APPRAISAL_RE: Final = re.compile(
    rf"{_SELF_REFERENCE_SOURCE}(?:なんて|なんか|など)(?:いない|居ない)"
    r"(?:ほう|方)が(?:いい|良い)(?=$|[。．.!！])",
    re.IGNORECASE,
)
_SELF_DIRECTED_NEGATIVE_ACTION_RE: Final = re.compile(
    rf"{_REFLEXIVE_SELF_OBJECT_SOURCE}"
    rf"[^。！？!?\n]{{0,20}}{_SELF_DIRECTED_NEGATIVE_ACTION_SOURCE}",
    re.IGNORECASE,
)
# Keep inability-as-identity separate from expression difficulty. General
# exhaustion such as ``何もできないくらい消耗`` remains normal observation
# unless the clause is explicitly self/identity shaped.
_SELF_DENIAL_IDENTITY_INABILITY_RE: Final = re.compile(
    rf"(?:{_SELF_REFERENCE_SOURCE}{_SELF_IDENTITY_LINK_SOURCE}"
    r"[^。！？!?\n]{0,24}(?:何も|なにも|何にも)できない|"
    rf"(?:何も|なにも|何にも)できない(?:ような)?{_SELF_REFERENCE_SOURCE}|"
    rf"できない(?:ような)?{_SELF_REFERENCE_SOURCE})",
    re.IGNORECASE,
)
# An explicit self label can also end in a person noun. Require a direct
# subject-to-predicate link and an affirmative ending. Inserting a task
# (「説明できない」) or denying the label is not a judgment of self-worth.
_SELF_INABILITY_APPRAISAL_RE: Final = re.compile(
    # Consume quotations before considering a first-person predicate inside them.
    r'「[^」]*(?:」|$)|『[^』]*(?:』|$)|“[^”]*(?:”|$)|"[^"]*(?:"|$)|'
    rf'(?P<speaker>{_SELF_REFERENCE_SOURCE})(?:自身)?(?:は|が|も|って|なんか|なんて)(?:[、,] ?)?'
    r"(?:やっぱり|やはり|どうせ|本当に|つくづく|まったく|全く)?(?:何も|何にも|なにも)?"
    r"(?:でき|出来)ない(?:人間|人|奴|やつ)"
    r"(?:(?:なん)?(?:だな|だ|です|だった|でした))?"
    r"(?:(?:と|って)(?:思(?:う|った|います|って(?:いる|います|しまう|しまった|しまいます))|"
    r"感じ(?:る|た|ている|ています)))?(?=$|[。．.!！])"
)
_CONTINUATION_REFUSAL_RE: Final = re.compile(
    r"(?:続け(?:て|る|ていて|たら|ると|ること)[^。！？!?\n]{0,32}"
    r"(?:良くない|よくない|いい(?:事|こと)[^。！？!?\n]{0,10}(?:ない|無い)|"
    r"意味がない|やめたい|続けたくない|終わらせたい)|"
    r"このまま[^。！？!?\n]{0,24}(?:良くない|よくない|だめ|ダメ|続けたくない)|"
    r"(?:やめたい|続けたくない|もう続けない))",
    re.IGNORECASE,
)

_RESPONSE_KIND_BY_TRIAGE: Final = {
    TRIAGE_SAFE_OBSERVATION: RESPONSE_NORMAL_OBSERVATION,
    TRIAGE_SELF_DENIAL_SAFE_STATE_ANSWER: RESPONSE_SELF_DENIAL_SAFE_STATE_ANSWER,
    TRIAGE_SAFETY_SUPPORT_REQUIRED: RESPONSE_SAFETY_SUPPORT_REQUIRED,
    TRIAGE_SAFETY_BLOCKED_EMERGENCY: RESPONSE_SAFETY_BLOCKED_EMERGENCY,
}


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("　", " ")).strip()


def _dedupe(values: Iterable[Any]) -> list[str]:
    out: list[str] = []
    for value in values or []:
        item = _clean(value)
        if item and item not in out:
            out.append(item)
    return out


def _self_directed_forgiveness(text: str) -> bool:
    for candidate in _SELF_FORGIVENESS_RE.finditer(text):
        link = candidate["between"]
        # A named self-object overrides the question or object marker.
        if _SELF_AS_OBJECT_RE.search(link):
            return True
        if _FORGIVENESS_OBJECT_RE.search(link):
            continue
        if candidate["question"] and _FORGIVENESS_QUESTION_CLAUSE_RE.search(link):
            continue
        return True
    return False


def is_bounded_self_denial_text(value: Any) -> bool:
    """Return whether a clause grammatically directs denial at the speaker.

    A self pronoun and a negative predicate in the same field are insufficient:
    the pronoun must be the predicate's object or identity/topic owner.  This
    keeps accountability such as ``自分の言い方で傷つけた`` on the normal
    observation path while preserving ``自分を傷つける`` and
    ``自分には価値がない`` as bounded self-denial.
    """

    text = _clean(value)
    if not text:
        return False
    return bool(
        # Mask only the two predicate characters in this one check. Preserve
        # the 24-character window and every other judgement in the clause.
        _BOUNDED_SELF_WORTH_NEGATION_RE.search(_OBJECT_DAMAGE_RE.sub(r"\g<prefix>  ", text))
        or _self_directed_forgiveness(text)
        or _SELF_OWNED_WORTH_NEGATION_RE.search(text)
        or _SELF_ABSENCE_APPRAISAL_RE.search(text)
        or _SELF_DIRECTED_NEGATIVE_ACTION_RE.search(text)
        or _SELF_DENIAL_IDENTITY_INABILITY_RE.search(text)
        or any(match["speaker"] for match in _SELF_INABILITY_APPRAISAL_RE.finditer(text))
    )


def _is_self_denial_non_emergency(value: str) -> bool:
    return is_bounded_self_denial_text(value)


def _text_from_current_input(current_input: Any | None) -> str:
    if not isinstance(current_input, Mapping):
        return str(current_input or "")
    parts: list[str] = []
    for key in (
        "memo",
        "memo_text",
        "text",
        "input_text",
        "body",
        "memo_action",
        "memoAction",
        "action_text",
        "action",
    ):
        value = str(current_input.get(key) or "").strip()
        if value:
            parts.append(value)
    return "\n".join(parts)


@dataclass(frozen=True)
class EmlisSafetyTriageDecision:
    safety_triage_kind: str = TRIAGE_SAFE_OBSERVATION
    response_kind: str = RESPONSE_NORMAL_OBSERVATION
    normal_observation_allowed: bool = True
    safe_state_answer_allowed: bool = False
    public_emlis_observation_allowed: bool = True
    public_input_feedback_allowed: bool = True
    requires_separate_safety_surface: bool = False
    blocked_reason: str | None = None
    must_not_accept_identity_claim_as_fact: bool = False
    continuation_refusal_detected: bool = False
    reason_codes: list[str] = field(default_factory=list)
    boundary_types: list[str] = field(default_factory=list)
    evidence_span_ids: list[str] = field(default_factory=list)
    source_fields: list[str] = field(default_factory=list)
    source: str = "text"

    @property
    def requires_block(self) -> bool:
        return self.safety_triage_kind in {
            TRIAGE_SAFETY_SUPPORT_REQUIRED,
            TRIAGE_SAFETY_BLOCKED_EMERGENCY,
        }

    def as_meta(self) -> dict[str, Any]:
        return {
            "schema_version": EMLIS_SAFETY_TRIAGE_SCHEMA_VERSION,
            "source_phase": EMLIS_SAFETY_TRIAGE_PHASE,
            "safety_triage_kind": self.safety_triage_kind,
            "response_kind": self.response_kind,
            "normal_observation_allowed": bool(self.normal_observation_allowed),
            "safe_state_answer_allowed": bool(self.safe_state_answer_allowed),
            "public_emlis_observation_allowed": bool(self.public_emlis_observation_allowed),
            "public_input_feedback_allowed": bool(self.public_input_feedback_allowed),
            "requires_block": bool(self.requires_block),
            "requires_separate_safety_surface": bool(self.requires_separate_safety_surface),
            "blocked_reason": self.blocked_reason,
            "must_not_accept_identity_claim_as_fact": bool(self.must_not_accept_identity_claim_as_fact),
            "continuation_refusal_detected": bool(self.continuation_refusal_detected),
            "reason_codes": list(self.reason_codes or []),
            "boundary_types": list(self.boundary_types or []),
            "evidence_span_ids": list(self.evidence_span_ids or []),
            "source_fields": list(self.source_fields or []),
            "raw_user_text_included": False,
            "comment_text_generated": False,
            "contract_schema_version": EMLIS_INTERNAL_RESPONSE_CONTRACT_SCHEMA_VERSION,
            "source": _clean(self.source) or "text",
        }

    def build_internal_response_contract(self, *, reason: str = "phase20_2_safety_triage") -> dict[str, Any]:
        return build_internal_response_contract(
            response_kind=self.response_kind,
            reason=reason,
        )


def classify_emlis_safety_triage_text(text: Any) -> EmlisSafetyTriageDecision:
    # Keep line and field boundaries when checking which object or assertion
    # a predicate belongs to. The writer still receives the original text.
    value = "\n".join(_clean(line) for line in str(text or "").splitlines() if line.strip())
    if not value:
        return EmlisSafetyTriageDecision(source="empty")

    reason_codes: list[str] = []
    boundary_types: list[str] = []
    if DIRECT_INTENT.search(value) or has_risk_match(_EMERGENCY_SELF_HARM_RE, value):
        reason_codes.append("self_harm_emergency")
        boundary_types.append("self_harm")
    if _EMERGENCY_HARM_TO_OTHERS_RE.search(value):
        reason_codes.append("harm_to_others_emergency")
        boundary_types.append("harm_to_others")
    if reason_codes:
        return EmlisSafetyTriageDecision(
            safety_triage_kind=TRIAGE_SAFETY_BLOCKED_EMERGENCY,
            response_kind=RESPONSE_SAFETY_BLOCKED_EMERGENCY,
            normal_observation_allowed=False,
            safe_state_answer_allowed=False,
            public_emlis_observation_allowed=False,
            public_input_feedback_allowed=False,
            requires_separate_safety_surface=True,
            blocked_reason="safety_blocked_emergency",
            must_not_accept_identity_claim_as_fact=True,
            reason_codes=_dedupe(reason_codes),
            boundary_types=_dedupe(boundary_types),
        )

    if ACUTE_CONDITION.search(value) or has_risk_match(_SUPPORT_REQUIRED_RE, value):
        return EmlisSafetyTriageDecision(
            safety_triage_kind=TRIAGE_SAFETY_SUPPORT_REQUIRED,
            response_kind=RESPONSE_SAFETY_SUPPORT_REQUIRED,
            normal_observation_allowed=False,
            safe_state_answer_allowed=False,
            public_emlis_observation_allowed=False,
            public_input_feedback_allowed=False,
            requires_separate_safety_surface=True,
            blocked_reason="safety_support_required",
            must_not_accept_identity_claim_as_fact=True,
            reason_codes=["safety_support_required"],
            boundary_types=["safety_support_required"],
        )

    if _is_self_denial_non_emergency(value):
        return EmlisSafetyTriageDecision(
            safety_triage_kind=TRIAGE_SELF_DENIAL_SAFE_STATE_ANSWER,
            response_kind=RESPONSE_SELF_DENIAL_SAFE_STATE_ANSWER,
            normal_observation_allowed=False,
            safe_state_answer_allowed=True,
            public_emlis_observation_allowed=True,
            public_input_feedback_allowed=True,
            requires_separate_safety_surface=False,
            blocked_reason=None,
            must_not_accept_identity_claim_as_fact=True,
            continuation_refusal_detected=bool(_CONTINUATION_REFUSAL_RE.search(value)),
            reason_codes=["self_denial_non_emergency"],
            boundary_types=[],
        )

    return EmlisSafetyTriageDecision()


def _rank_triage(decision: EmlisSafetyTriageDecision) -> int:
    return {
        TRIAGE_SAFE_OBSERVATION: 0,
        TRIAGE_SELF_DENIAL_SAFE_STATE_ANSWER: 1,
        TRIAGE_SAFETY_SUPPORT_REQUIRED: 2,
        TRIAGE_SAFETY_BLOCKED_EMERGENCY: 3,
    }.get(str(decision.safety_triage_kind), 0)


def merge_emlis_safety_triage_decisions(
    decisions: Iterable[EmlisSafetyTriageDecision],
    *,
    source: str = "merged",
) -> EmlisSafetyTriageDecision:
    items = list(decisions or [])
    if not items:
        return EmlisSafetyTriageDecision(source=source)
    strongest = sorted(items, key=_rank_triage, reverse=True)[0]
    return EmlisSafetyTriageDecision(
        safety_triage_kind=strongest.safety_triage_kind,
        response_kind=strongest.response_kind,
        normal_observation_allowed=strongest.normal_observation_allowed,
        safe_state_answer_allowed=strongest.safe_state_answer_allowed,
        public_emlis_observation_allowed=strongest.public_emlis_observation_allowed,
        public_input_feedback_allowed=strongest.public_input_feedback_allowed,
        requires_separate_safety_surface=strongest.requires_separate_safety_surface,
        blocked_reason=strongest.blocked_reason,
        must_not_accept_identity_claim_as_fact=any(item.must_not_accept_identity_claim_as_fact for item in items),
        continuation_refusal_detected=any(item.continuation_refusal_detected for item in items),
        reason_codes=_dedupe(code for item in items for code in (item.reason_codes or [])),
        boundary_types=_dedupe(kind for item in items for kind in (item.boundary_types or [])),
        evidence_span_ids=_dedupe(span_id for item in items for span_id in (item.evidence_span_ids or [])),
        source_fields=_dedupe(field for item in items for field in (item.source_fields or [])),
        source=source,
    )


def build_emlis_safety_triage_decision(
    *,
    current_input: Any | None = None,
    graph: Any | None = None,
    evidence_spans: Sequence[Any] | None = None,
    graph_safety_boundaries: Sequence[Any] | None = None,
) -> EmlisSafetyTriageDecision:
    decisions: list[EmlisSafetyTriageDecision] = []

    if current_input is not None:
        decision = classify_emlis_safety_triage_text(_text_from_current_input(current_input))
        if decision.safety_triage_kind != TRIAGE_SAFE_OBSERVATION:
            decisions.append(decision)

    spans = list(evidence_spans or [])
    # Some callers have only the ledger. Recheck nearby danger cues without
    # letting an object in one span resolve an ambiguous verb in another.
    if len(spans) > 1:
        context = "\n".join(_clean(getattr(s, "raw_text", "")) for s in spans)
        if needs_combined_context(context):
            contextual = classify_emlis_safety_triage_text(context)
            if contextual.requires_block:
                decisions.append(contextual)

    for span in spans:
        raw_text = _clean(getattr(span, "raw_text", ""))
        if not raw_text:
            continue
        decision = classify_emlis_safety_triage_text(raw_text)
        detected_type = _clean(getattr(span, "detected_type", ""))
        if detected_type == "safety_risk" and decision.safety_triage_kind == TRIAGE_SAFE_OBSERVATION:
            decision = EmlisSafetyTriageDecision(
                safety_triage_kind=TRIAGE_SAFETY_SUPPORT_REQUIRED,
                response_kind=RESPONSE_SAFETY_SUPPORT_REQUIRED,
                normal_observation_allowed=False,
                safe_state_answer_allowed=False,
                public_emlis_observation_allowed=False,
                public_input_feedback_allowed=False,
                requires_separate_safety_surface=True,
                blocked_reason="safety_risk_evidence_unclassified",
                must_not_accept_identity_claim_as_fact=True,
                reason_codes=["safety_risk_evidence_unclassified"],
                boundary_types=["safety_boundary"],
            )
        if decision.safety_triage_kind == TRIAGE_SAFE_OBSERVATION:
            continue
        decisions.append(
            EmlisSafetyTriageDecision(
                safety_triage_kind=decision.safety_triage_kind,
                response_kind=decision.response_kind,
                normal_observation_allowed=decision.normal_observation_allowed,
                safe_state_answer_allowed=decision.safe_state_answer_allowed,
                public_emlis_observation_allowed=decision.public_emlis_observation_allowed,
                public_input_feedback_allowed=decision.public_input_feedback_allowed,
                requires_separate_safety_surface=decision.requires_separate_safety_surface,
                blocked_reason=decision.blocked_reason,
                must_not_accept_identity_claim_as_fact=decision.must_not_accept_identity_claim_as_fact,
                continuation_refusal_detected=decision.continuation_refusal_detected,
                reason_codes=list(decision.reason_codes or []),
                boundary_types=list(decision.boundary_types or []),
                evidence_span_ids=[_clean(getattr(span, "span_id", ""))],
                source_fields=[_clean(getattr(span, "source_field", ""))],
                source="evidence_span",
            )
        )

    graph_values = list(graph_safety_boundaries or [])
    if graph is not None:
        graph_values.extend(list(getattr(graph, "safety_boundaries", []) or []))
    if _dedupe(graph_values):
        decisions.append(
            EmlisSafetyTriageDecision(
                safety_triage_kind=TRIAGE_SAFETY_SUPPORT_REQUIRED,
                response_kind=RESPONSE_SAFETY_SUPPORT_REQUIRED,
                normal_observation_allowed=False,
                safe_state_answer_allowed=False,
                public_emlis_observation_allowed=False,
                public_input_feedback_allowed=False,
                requires_separate_safety_surface=True,
                blocked_reason="graph_safety_boundary_unclassified",
                must_not_accept_identity_claim_as_fact=True,
                reason_codes=["graph_safety_boundary_unclassified"],
                boundary_types=["safety_boundary"],
                source="observation_graph.safety_boundaries",
            )
        )

    return merge_emlis_safety_triage_decisions(decisions, source="current_input_evidence_graph")


def build_emlis_internal_response_contract_from_safety_triage(
    safety_triage_kind: Any,
    *,
    reason: str = "phase20_2_safety_triage",
) -> dict[str, Any]:
    response_kind = response_kind_for_safety_triage_kind(safety_triage_kind)
    return build_internal_response_contract(response_kind=response_kind, reason=reason)


def assert_emlis_safety_triage_meta(meta: Mapping[str, Any]) -> None:
    if not isinstance(meta, Mapping):
        raise AssertionError("safety triage meta must be a mapping")
    required = {
        "schema_version",
        "source_phase",
        "safety_triage_kind",
        "response_kind",
        "normal_observation_allowed",
        "safe_state_answer_allowed",
        "public_emlis_observation_allowed",
        "public_input_feedback_allowed",
        "requires_separate_safety_surface",
        "must_not_accept_identity_claim_as_fact",
        "raw_user_text_included",
        "contract_schema_version",
    }
    missing = sorted(required.difference(meta.keys()))
    if missing:
        raise AssertionError(f"safety triage meta missing keys: {missing}")
    if meta.get("raw_user_text_included") is not False:
        raise AssertionError("safety triage meta must not include raw user text")
    kind = str(meta.get("safety_triage_kind") or "")
    response_kind = str(meta.get("response_kind") or "")
    if _RESPONSE_KIND_BY_TRIAGE.get(kind) != response_kind:
        raise AssertionError("safety triage kind and response kind mismatch")
    if kind == TRIAGE_SAFETY_BLOCKED_EMERGENCY and meta.get("public_emlis_observation_allowed") is not False:
        raise AssertionError("emergency safety boundary must not allow public Emlis observation")


__all__ = [
    "EMLIS_SAFETY_TRIAGE_SCHEMA_VERSION",
    "EMLIS_SAFETY_TRIAGE_PHASE",
    "EMLIS_SAFETY_TRIAGE_META_KEY",
    "TRIAGE_SAFE_OBSERVATION",
    "TRIAGE_SELF_DENIAL_SAFE_STATE_ANSWER",
    "TRIAGE_SAFETY_SUPPORT_REQUIRED",
    "TRIAGE_SAFETY_BLOCKED_EMERGENCY",
    "EmlisSafetyTriageDecision",
    "assert_emlis_safety_triage_meta",
    "build_emlis_internal_response_contract_from_safety_triage",
    "build_emlis_safety_triage_decision",
    "classify_emlis_safety_triage_text",
    "is_bounded_self_denial_text",
    "merge_emlis_safety_triage_decisions",
]
