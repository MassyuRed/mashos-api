# -*- coding: utf-8 -*-
from __future__ import annotations

"""Canonical Grounded SentencePlan / Surface / Recovery implementation (I3-I5).

I5 connects this module once from ``emlis_ai_reply_service``. It consumes one
canonical :class:`GroundedObservationPlan`, binds every
sentence to real request-local ``sN`` Evidence ids, realizes only generic
functional grammar around source anchors, and keeps Safety ownership intact.

The same plan contract covers normal/long input, short-state sufficient input,
truly-limited input, and the self-denial Safety overlay. Recovery never selects
an older fixed body: it rebuilds the same required Moves without silently
collapsing layered or bounded reception to a minimal surface.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
import hashlib
import re
from typing import Any, Final, Literal

from emlis_ai_evidence_ledger_service import EvidenceSpanResolver
from emlis_ai_grounded_observation_plan import (
    FINAL_STAGE1_GROUNDED_PROJECTION_VERSION,
    GROUND_OBSERVATION_PLAN_SCHEMA_VERSION,
    GroundedHumanReceptionPlan,
    GroundedObservationPlan,
    GroundedSemanticNucleus,
    GroundedSemanticRelation,
    classify_grounded_human_follow_delivery,
    classify_grounded_human_follow_role,
    validate_grounded_human_reception_plan,
    source_owned_result_appraisal,
    source_owned_result_appraisal_context,
    source_owned_result_appraisal_reason,
    source_owned_duplicate_reason_appraisals,
    source_owned_answer_feeling,
    source_owned_separate_time_contrast_ids,
    _result_appraisal_time_label,
)
from emlis_ai_grounded_human_reception import (
    SelectedSubjectiveReceptionInputV1,
    GroundedHumanReceptionSurface,
    GroundedReceptionClausePlan,
    GroundedHumanReceptionSurfaceError,
    ReceptionVisibleSegmentBindingV1,
    build_grounded_reception_clause_plans,
    replay_source_grounded_human_reception_from_plan,
    realize_grounded_human_reception,
    reception_action_is_future_intention,
    reception_action_is_performed,
    reception_active_acts,
    reception_active_moves,
    reception_effective_reference_mode,
    reception_effective_sentence_budget,
    reception_effective_speaker_presence,
    reception_move_predicate_family,
    reception_terminal_predicate_kind,
    validate_grounded_human_reception_surface,
)
from emlis_ai_safety_triage import (
    TRIAGE_SAFETY_BLOCKED_EMERGENCY,
    TRIAGE_SAFETY_SUPPORT_REQUIRED,
    TRIAGE_SELF_DENIAL_SAFE_STATE_ANSWER,
)

GROUND_SENTENCE_PLAN_SCHEMA_VERSION: Final = "cocolon.emlis.grounded_sentence_plan.rr4.v2"
GROUND_SURFACE_RESULT_SCHEMA_VERSION: Final = "cocolon.emlis.grounded_surface.i4.v1"
GROUND_SURFACE_GENERATION_PATH: Final = "grounded_sentence_surface_canonical_v1"
GROUND_BODY_ONLY_WITNESS_SCHEMA_VERSION: Final = (
    "cocolon.emlis.grounded_surface.body_only_witness.v1"
)
DIRECTIONAL_GROUNDED_RELATION_TYPES: Final = frozenset(
    {
        "temporal_before_after",
        "shift_from_to",
        "user_stated_cause",
        "user_stated_result",
        "attempt_and_block",
        "action_supports_change",
        "evaluation_about_event",
        "self_evaluation_about_state",
        "preserves_despite",
        "continuation_or_refusal",
    }
)

RecoveryStage = Literal[
    "full",
    "optional_removed",
    "integrated",
    "hedged",
    "minimal_grounded",
]
SurfaceStatus = Literal["generated", "separate_safety_owner", "unavailable"]
LineRole = Literal[
    "primary_observation",
    "supporting_observation",
    "relation_observation",
    "limited_scope",
    "fact_boundary",
    "limited_opposition",
    "human_follow",
]
SurfaceFunction = Literal[
    "observe_nuclei",
    "observe_nuclei_with_relations",
    "observe_relation",
    "render_limited_scope",
    "render_fact_boundary",
    "render_limited_opposition",
    "render_human_follow",
]
SurfaceClauseForm = Literal[
    "nominal_anchor",
    "complete_clause",
    "quotative_clause",
    "dependent_clause_group",
]
SurfaceDependencyRole = Literal[
    "standalone",
    "interrogative_quotative",
    "connector_attached",
    "predicate_continuation",
]
RelationSurfaceRole = Literal[
    "dimension_shift",
    "coexisting_contrast",
    "burden_or_constraint_with_progress",
    "provisional_evaluation_to_counterevidence",
    "comparison_to_counterevidence",
    "coexisting_comparison_and_evidence",
    "intention_evidenced_by_action",
    "change_evidenced_by_action",
    "bounded_relation",
]

GROUND_RECOVERY_STAGES: Final[tuple[RecoveryStage, ...]] = (
    "full",
    "optional_removed",
    "integrated",
    "hedged",
    "minimal_grounded",
)
OBSERVATION_SECTION_LABEL: Final = "見えたこと："
RECEPTION_SECTION_LABEL: Final = "Emlisから："
_JA_SENTENCE_END: Final = "。"
_EVIDENCE_ID_RE: Final = re.compile(r"^s[1-9][0-9]*$")
_SPACE_RE: Final = re.compile(r"\s+")
_LEADING_CONNECTOR_RE: Final = re.compile(
    r"^(?:でも|だけど|けれど|けど|ただ|一方で?|で|そして|"
    r"と[、,]\s*それから|それでも|とはいえ|"
    r"と考えて(?:いたけど|しまって)|とか|という)[、,\s]*"
)
_QUESTION_RE: Final = re.compile(r"[?？]")
_BODY_QUOTE_RE: Final = re.compile(r"「([^「」]*)」")
_RECEPTION_SENTENCE_END_RE: Final = re.compile(r"[。！？!?]+")
_RECEPTION_QUOTE_RE: Final = re.compile(r"「([^」]*)」")
_CHANGE_FEELING_RE: Final = re.compile(
    r"(?P<experience>[^、,。]+(?:く|に)なっ)て"
    r"(?P<degree>少し(?:だけ)?|とても|本当に)?(?P<feeling>[^、,。]+かった)"
)
_REMAINING_FEELING_RE: Final = re.compile(
    r"(?P<event>[^、,。]+)なり、(?P<absence>[^、,。]+ない)"
    r"(?P<feeling>[^、,。]+さ)も残っている"
)
_BODY_RELATION_MARKERS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    ("from_to", re.compile(r"から.{0,160}(?:へ|に)")),
    ("coexistence", re.compile(r"一方で|同時に|重なり|異なる向き|並んで|両方|ともに|中にも|中でも|」(?:のに|けれども|けれど|けど)「")),
    ("link", re.compile(r"つなが|表れ|生まれ|結びつ|に対する|その出来事について、|」ことについて、|」ことには「|」、(?:その時は|回答した時点では|先の回答時点では)「")),
    ("counterdirection", re.compile(r"同意していない|終わらない|それでも|けれど")),
    ("change", re.compile(r"変化|動いて|進み|向き")),
)
_BODY_UNCERTAINTY_MARKERS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    ("felt_uncertainty", re.compile(r"気がする|感じる")),
    ("provisional", re.compile(r"と思う|に見え|かもしれ|可能性")),
    ("fact_boundary", re.compile(r"確定した事実ではありません|事実とは限りません")),
    ("bounded_scope", re.compile(r"言える範囲|決めつけ|分かりません")),
)
_BODY_RECEPTION_MARKERS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    ("emlis_voice", re.compile(r"Emlis")),
    ("receive", re.compile(r"受け止め|大切に思|大切にした|大切にしたい|尊重|のでしたね|のですね|のです|のだと受け取りました|どちらの言葉からも受け取りました|ことについて受け取ったのは、|経験として受け取りました(?=。|$)|充足として受け取りました(?=。|$)|満足の拠り所が見えます(?=。|$)|ことの両方を受け取りました(?=。|$)|一緒に見ていきたいです|として読めます|として受け取れます")),
    ("felt_response", re.compile(r"感じます|感じて|思います|見過ごしたく|流したく")),
    ("protect", re.compile(r"見失わ|終わらない|決まるとは思え|消さず|残しておきたい|残したい|なかったことにしたくない")),
    ("attention", re.compile(r"特に印象|印象に残|見過ご|目(?:が|に)留ま|(?:理由|つながり|対比)に目を向けています(?=。|$)|耳を傾け(?:てい)?たいです(?=。|$)")),
    ("target_burden", re.compile(r"しんどさ|苦しさ|つらさ|負荷|自己評価")),
    ("target_effort", re.compile(r"実際(?:に|の).{0,20}行動|手間")),
    ("target_intention", re.compile(r"願い|思い|意図|これからの行動|その向き")),
    ("target_change", re.compile(r"変化|進み|一歩")),
    ("target_feeling", re.compile(r"気持ち")),
    ("target_help", re.compile(r"助け|相談|面談|一歩")),
    ("target_self_evaluation", re.compile(r"自己評価|言葉だけであなた自身が決ま")),
    ("target_words", re.compile(r"その言葉|置かれた言葉|という言葉")),
)
_BODY_SEMANTIC_MARKERS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    ("change", re.compile(r"変化|変わ|進み|進歩|増え|減っ|戻っ|できるよう|になった")),
    ("constraint", re.compile(r"無理|難し|制約|限界|止まっ|できない|出来ない|取れな|遠い|負荷")),
    ("unknown", re.compile(r"わからな|分からな|不明|確定した事実ではありません|まだ分からない|どうしたら|どうすれば|どうしていい|何をすれば")),
    ("intention", re.compile(r"(?<![み重])たい|つもり|願い|意図|保ちたい|これからの行動")),
    ("effort", re.compile(r"(?<!これからの)行動|手間|記録|作業|実際に動")),
)
_BODY_RECEPTION_GRAMMAR_MARKERS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    # A suffix witness makes no claim about actor or performance. Only the
    # final inverse matcher may bind its exact bytes to a proven source target.
    ("finite_clause_nominal", re.compile(
        r"(?:ている|でいる|ない|た|だ|[いくぐすつぬぶむる])こと"
        r"|(?:たい|ほしい|欲しい)(?:気持ち|願い)(?:は|が)あるということ"
        r"|しましたという実際の行動"
    )),
    # Structural only: this suffix does not prove feeling or burden.
    ("negative_carrier_nominal", re.compile(r"なさ")),
    # No feeling semantics: inverse binds this suffix to a complete,
    # source-proven supplemental-answer noun and reverses its grammar.
    ("thread_answer_nominal", re.compile(r"という、(?:その時の|回答した時点の|先の回答時点の)思い|さ|(?:その時の|回答した時点の|先の回答時点の)[^。．.!！?？、,「」『』\r\n]+?(?=を|に)")),
    # A finite adnominal plus its object head; source identity is proved only
    # by the inverse matcher, never by the lexical content of this witness.
    ("adnominal_subject", re.compile(r"(?:ている|でいる|気になる)[^、,。\s]+?(?=を)")),
    # A quote boundary for context grammar, not an additional source anchor.
    ("secondary_quote_boundary", re.compile(r"『[^『』]*』")),
)
_FINAL_STAGE1_CHANGE_MARKER_RE: Final = re.compile(
    r"変化|変わ|進み|進歩|増え|減っ|戻っ|できるよう|になった"
)
_FINAL_STAGE1_INTENTION_MARKER_RE: Final = re.compile(
    r"(?<![み重])たい|つもり|願い|意図|保ちたい|これからの行動"
)
_FINAL_STAGE1_EFFORT_MARKER_RE: Final = re.compile(
    r"(?<!これからの)行動|手間|記録|作業|実際に動"
)
_RETENTION_RANK: Final = {"optional": 0, "should": 1, "required": 2}
_FRAGMENT_DELETE_TRANSLATION: Final = str.maketrans("", "", "「」?？")
_SEPARATE_SAFETY_KINDS: Final = frozenset(
    {TRIAGE_SAFETY_SUPPORT_REQUIRED, TRIAGE_SAFETY_BLOCKED_EMERGENCY}
)
_SELF_DENIAL_OPPOSITION_RELATION_PREFERENCE: Final = (
    "continuation_or_refusal",
    "preserves_despite",
    "contrast",
    "shift_from_to",
)
_RELATION_LABELS: Final[dict[str, str]] = {
    "temporal_before_after": "時間の前後",
    "shift_from_to": "前から後への変化",
    "contrast": "異なる向き",
    "coexistence": "同時にある状態",
    "user_stated_cause": "入力内で示された理由のつながり",
    "user_stated_result": "入力内で示された結果のつながり",
    "attempt_and_block": "試みと止まり方",
    "wish_and_constraint": "願いと制約の両方",
    "action_supports_change": "考えと行動のつながり",
    "evaluation_about_event": "出来事への評価",
    "self_evaluation_about_state": "自己評価と状態のつながり",
    "preserves_despite": "苦しさの中にも残る向き",
    "uncertain_connection": "入力に置かれた順序上のつながり",
    "continuation_or_refusal": "続けることへの否定",
}
_RELATION_REALIZING_FUNCTIONS: Final = frozenset(
    {
        "observe_nuclei_with_relations",
        "observe_relation",
        "render_limited_scope",
        "render_limited_opposition",
    }
)


class GroundedSentenceSurfaceError(ValueError):
    """Raised when the isolated I3/I4 contract cannot be satisfied."""


@dataclass(frozen=True)
class SurfaceClauseUnit:
    """Ephemeral source-bound clause shape used only during realization."""

    source_span_ids: tuple[str, ...]
    dependency_role: SurfaceDependencyRole
    surface_text: str
    surface_form: SurfaceClauseForm
    terminal_predicate_kind: str


@dataclass(frozen=True)
class GroundedSentenceBinding:
    sentence_id: str
    line_role: LineRole
    nucleus_ids: tuple[str, ...]
    relation_ids: tuple[str, ...]
    evidence_span_ids: tuple[str, ...]
    claim_scope: str
    functional_atom_ids: tuple[str, ...]
    contains_question: bool
    required: bool


@dataclass(frozen=True)
class GroundedSentencePlanLine:
    binding: GroundedSentenceBinding
    surface_function: SurfaceFunction
    reception_clause_plans: tuple[GroundedReceptionClausePlan, ...] = ()


@dataclass(frozen=True)
class GroundedSentencePlan:
    schema_version: str
    generation_path: str
    source_plan_schema_version: str
    source_plan_generation_path: str
    recovery_stage: RecoveryStage
    status: SurfaceStatus
    lines: tuple[GroundedSentencePlanLine, ...]
    required_nucleus_ids: tuple[str, ...]
    covered_required_nucleus_ids: tuple[str, ...]
    required_relation_ids: tuple[str, ...]
    covered_required_relation_ids: tuple[str, ...]
    unresolved_evidence_span_ids: tuple[str, ...]
    fact_boundary_covered: bool
    human_follow_covered: bool
    limited_opposition_covered: bool
    coverage_delegated_to_separate_safety_owner: bool

    def as_body_free_meta(self) -> dict[str, Any]:
        payload = asdict(self)
        payload.update(
            {
                "raw_input_included": False,
                "raw_text_included": False,
                "surface_text_included": False,
                "comment_text_included": False,
                "public_reply_path_connected": True,
                "completed_semantic_template_used": False,
                "label_assembly_used": False,
                "fixture_semantic_pattern_used": False,
                "synthetic_evidence_id_used": False,
            }
        )
        return payload


@dataclass(frozen=True)
class GroundedSurfaceLine:
    sentence_id: str
    text: str
    binding: GroundedSentenceBinding


@dataclass(frozen=True)
class GroundedSurfaceResult:
    schema_version: str
    generation_path: str
    status: SurfaceStatus
    recovery_stage: RecoveryStage
    text: str
    lines: tuple[GroundedSurfaceLine, ...]
    required_nucleus_ids: tuple[str, ...]
    covered_required_nucleus_ids: tuple[str, ...]
    required_relation_ids: tuple[str, ...]
    covered_required_relation_ids: tuple[str, ...]
    unresolved_evidence_span_ids: tuple[str, ...]
    required_coverage_preserved: bool
    fact_boundary_covered: bool
    human_follow_covered: bool
    limited_opposition_covered: bool
    public_reply_path_connected: bool = True
    completed_semantic_template_used: bool = False
    label_assembly_used: bool = False
    fixture_semantic_pattern_used: bool = False
    synthetic_evidence_id_used: bool = False

    def as_body_free_meta(self) -> dict[str, Any]:
        _observation, _reception, two_stage_issues = split_two_stage_surface(self.text)
        return {
            "schema_version": self.schema_version,
            "generation_path": self.generation_path,
            "status": self.status,
            "recovery_stage": self.recovery_stage,
            "sentence_count": len(self.lines),
            "required_nucleus_ids": list(self.required_nucleus_ids),
            "covered_required_nucleus_ids": list(self.covered_required_nucleus_ids),
            "required_relation_ids": list(self.required_relation_ids),
            "covered_required_relation_ids": list(self.covered_required_relation_ids),
            "unresolved_evidence_span_ids": list(self.unresolved_evidence_span_ids),
            "required_coverage_preserved": self.required_coverage_preserved,
            "fact_boundary_covered": self.fact_boundary_covered,
            "human_follow_covered": self.human_follow_covered,
            "limited_opposition_covered": self.limited_opposition_covered,
            "raw_input_included": False,
            "raw_text_included": False,
            "surface_text_included": False,
            "comment_text_included": False,
            "public_reply_path_connected": self.public_reply_path_connected,
            "completed_semantic_template_used": self.completed_semantic_template_used,
            "label_assembly_used": self.label_assembly_used,
            "fixture_semantic_pattern_used": self.fixture_semantic_pattern_used,
            "synthetic_evidence_id_used": self.synthetic_evidence_id_used,
            "two_stage_required": self.status == "generated",
            "two_stage_contract_passed": bool(
                self.status == "generated" and not two_stage_issues
            ),
            "two_stage_rejection_reasons": list(two_stage_issues),
            "two_stage_observation_section_present": bool(_observation),
            "two_stage_reception_section_present": bool(_reception),
        }


@dataclass(frozen=True, repr=False)
class SentenceSurfacePlacement:
    """Request-local remap of one Human Reception-authored segment."""

    binding_ref: str
    sentence_id: str
    line_scalar_start: int
    line_scalar_end: int
    body_scalar_start: int
    body_scalar_end: int


BodyWitnessSection = Literal["observation", "reception"]
BodyMarkerKind = Literal["relation", "uncertainty", "reception", "semantic"]


@dataclass(frozen=True)
class GroundedBodySentenceWitness:
    """One visible sentence recovered from final UTF-8 reply bytes.

    Only byte locations, counts, stable codes, and digests are retained.  The
    witness deliberately does not retain the candidate text itself.
    """

    section: BodyWitnessSection
    section_line_ordinal: int
    section_ordinal: int
    visible_ordinal: int
    utf8_byte_start: int
    utf8_byte_end: int
    text_sha256: str
    quote_count: int
    relation_marker_codes: tuple[str, ...]
    uncertainty_marker_codes: tuple[str, ...]
    reception_marker_codes: tuple[str, ...]
    semantic_marker_codes: tuple[str, ...]


@dataclass(frozen=True)
class GroundedBodyLineWitness:
    """One non-empty visible section line, preserving forward line order."""

    section: BodyWitnessSection
    section_ordinal: int
    utf8_byte_start: int
    utf8_byte_end: int
    text_sha256: str
    sentence_count: int
    quote_count: int
    relation_marker_codes: tuple[str, ...]
    uncertainty_marker_codes: tuple[str, ...]
    reception_marker_codes: tuple[str, ...]
    semantic_marker_codes: tuple[str, ...]


@dataclass(frozen=True)
class GroundedBodyQuoteWitness:
    """One exact Japanese quote interior recovered from final bytes."""

    section: BodyWitnessSection
    sentence_ordinal: int
    quote_ordinal: int
    utf8_byte_start: int
    utf8_byte_end: int
    text_sha256: str


@dataclass(frozen=True)
class GroundedBodyMarkerWitness:
    """A structural marker found without consulting forward artifacts."""

    section: BodyWitnessSection
    sentence_ordinal: int
    marker_kind: BodyMarkerKind
    marker_code: str
    utf8_byte_start: int
    utf8_byte_end: int
    text_sha256: str


@dataclass(frozen=True)
class GroundedBodyOnlyWitness:
    """Deterministic inverse witness made exclusively from final body bytes."""

    schema_version: str
    utf8_valid: bool
    body_sha256: str
    body_byte_length: int
    section_order: tuple[str, ...]
    observation_label_count: int
    reception_label_count: int
    observation_sentence_count: int
    reception_sentence_count: int
    lines: tuple[GroundedBodyLineWitness, ...]
    sentences: tuple[GroundedBodySentenceWitness, ...]
    quotes: tuple[GroundedBodyQuoteWitness, ...]
    markers: tuple[GroundedBodyMarkerWitness, ...]
    structural_issues: tuple[str, ...]

    def as_body_free_meta(self) -> dict[str, Any]:
        """Expose only stable counts/codes/digests, never recovered text."""

        return {
            "schema_version": self.schema_version,
            "utf8_valid": self.utf8_valid,
            "body_sha256": self.body_sha256,
            "body_byte_length": self.body_byte_length,
            "section_order": list(self.section_order),
            "observation_label_count": self.observation_label_count,
            "reception_label_count": self.reception_label_count,
            "observation_sentence_count": self.observation_sentence_count,
            "reception_sentence_count": self.reception_sentence_count,
            "visible_line_count": len(self.lines),
            "quote_count": len(self.quotes),
            "marker_count": len(self.markers),
            "structural_issues": list(self.structural_issues),
            "raw_input_included": False,
            "raw_text_included": False,
            "source_text_included": False,
            "surface_text_included": False,
            "candidate_body_included": False,
        }


def _body_witness_dedupe(values: Iterable[str]) -> tuple[str, ...]:
    output: list[str] = []
    for value in values:
        item = str(value or "").strip()
        if item and item not in output:
            output.append(item)
    return tuple(output)


def _body_char_byte_boundaries(text: str) -> tuple[int, ...]:
    boundaries = [0]
    for character in text:
        boundaries.append(boundaries[-1] + len(character.encode("utf-8")))
    return tuple(boundaries)


def _body_line_spans(text: str) -> tuple[tuple[int, int, int], ...]:
    """Return content start/end and next-line start as character offsets."""

    rows: list[tuple[int, int, int]] = []
    cursor = 0
    for raw_line in text.splitlines(keepends=True):
        content = raw_line.rstrip("\r\n")
        rows.append((cursor, cursor + len(content), cursor + len(raw_line)))
        cursor += len(raw_line)
    if cursor < len(text):
        rows.append((cursor, len(text), len(text)))
    elif not rows and text == "":
        rows = []
    return tuple(rows)


def _body_sentence_spans(line_text: str) -> tuple[tuple[int, int], ...]:
    """Split visible sentences while ignoring punctuation inside quotes."""

    spans: list[tuple[int, int]] = []
    start = 0
    quote_depth = 0
    for index, character in enumerate(line_text):
        if character in {"「", "『"}:
            quote_depth += 1
        elif character in {"」", "』"} and quote_depth:
            quote_depth -= 1
        if quote_depth or character not in "。！？!?":
            continue
        end = index + 1
        while end < len(line_text) and line_text[end] in "。！？!?":
            end += 1
        raw = line_text[start:end]
        left_trim = len(raw) - len(raw.lstrip())
        right_trimmed = raw.rstrip()
        if right_trimmed:
            spans.append((start + left_trim, start + len(right_trimmed)))
        start = end
    raw = line_text[start:]
    left_trim = len(raw) - len(raw.lstrip())
    right_trimmed = raw.rstrip()
    if right_trimmed:
        spans.append((start + left_trim, start + len(right_trimmed)))
    return tuple(spans)


def _body_primary_quote_spans(text, *, include_double_corner=False, include_western_double=False):
    """Return primary quote ranges with strict nested delimiter matching."""
    stack, ranges = [], []
    pairs = {"」": "「", "』": "『"}
    if include_western_double:
        pairs["”"] = "“"
        if r'\"' in text:
            return (), False
    openers = set(pairs.values())
    for i, character in enumerate(text):
        if include_western_double and character == '"':
            if stack and stack[-1][0] == character:
                _, start = stack.pop()
                ranges.append((start + 1, i))
            elif any(opener == character for opener, _ in stack):
                return (), False
            else:
                stack.append((character, i))
        elif character in openers:
            stack.append((character, i))
        elif character in pairs:
            if not stack or stack[-1][0] != pairs[character]:
                return (), False
            opener, start = stack.pop()
            if opener != "『" or include_double_corner:
                ranges.append((start + 1, i))
    # Keep the historical witness order for nonnested quotes. Nested ranges
    # are source quotations, not additional authored sentences or claims.
    return tuple(sorted(ranges)), not stack


def _body_marker_rows(
    *,
    section: BodyWitnessSection,
    sentence_ordinal: int,
    sentence_text: str,
    sentence_char_start: int,
    boundaries: tuple[int, ...],
) -> tuple[GroundedBodyMarkerWitness, ...]:
    rows: list[GroundedBodyMarkerWitness] = []
    groups: tuple[
        tuple[BodyMarkerKind, tuple[tuple[str, re.Pattern[str]], ...]], ...
    ] = (
        ("relation", _BODY_RELATION_MARKERS),
        ("uncertainty", _BODY_UNCERTAINTY_MARKERS),
        ("reception", _BODY_RECEPTION_MARKERS),
        ("semantic", _BODY_SEMANTIC_MARKERS),
    )
    if section == "reception":
        groups += (("semantic", _BODY_RECEPTION_GRAMMAR_MARKERS),)
    for marker_kind, patterns in groups:
        for marker_code, pattern in patterns:
            for match in pattern.finditer(sentence_text):
                start = sentence_char_start + match.start()
                end = sentence_char_start + match.end()
                marker_bytes = sentence_text[match.start() : match.end()].encode("utf-8")
                rows.append(
                    GroundedBodyMarkerWitness(
                        section=section,
                        sentence_ordinal=sentence_ordinal,
                        marker_kind=marker_kind,
                        marker_code=marker_code,
                        utf8_byte_start=boundaries[start],
                        utf8_byte_end=boundaries[end],
                        text_sha256=hashlib.sha256(marker_bytes).hexdigest(),
                    )
                )
    return tuple(
        sorted(
            rows,
            key=lambda row: (
                row.utf8_byte_start,
                row.utf8_byte_end,
                row.marker_kind,
                row.marker_code,
            ),
        )
    )


def parse_grounded_surface_body_bytes(body: bytes) -> GroundedBodyOnlyWitness:
    """Parse the final two-section reply using *only* exact UTF-8 bytes.

    The signature intentionally accepts no plan, source, resolver, candidate,
    or forward-generation metadata.  Invalid UTF-8 and malformed layout are
    represented as stable issue codes so downstream matching can fail closed.
    """

    if type(body) is not bytes:
        raise TypeError("grounded_surface_body_bytes_required")

    body_sha256 = hashlib.sha256(body).hexdigest()
    try:
        text = body.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return GroundedBodyOnlyWitness(
            schema_version=GROUND_BODY_ONLY_WITNESS_SCHEMA_VERSION,
            utf8_valid=False,
            body_sha256=body_sha256,
            body_byte_length=len(body),
            section_order=(),
            observation_label_count=0,
            reception_label_count=0,
            observation_sentence_count=0,
            reception_sentence_count=0,
            lines=(),
            sentences=(),
            quotes=(),
            markers=(),
            structural_issues=("body_utf8_invalid",),
        )

    boundaries = _body_char_byte_boundaries(text)
    line_spans = _body_line_spans(text)
    observation_rows = tuple(
        index
        for index, (start, end, _next_start) in enumerate(line_spans)
        if text[start:end].strip() == OBSERVATION_SECTION_LABEL
    )
    reception_rows = tuple(
        index
        for index, (start, end, _next_start) in enumerate(line_spans)
        if text[start:end].strip() == RECEPTION_SECTION_LABEL
    )
    section_events = sorted(
        (*((index, "observation") for index in observation_rows),
         *((index, "reception") for index in reception_rows)),
        key=lambda row: row[0],
    )
    issues: list[str] = []
    if len(observation_rows) != 1 or len(reception_rows) != 1:
        issues.append("body_section_labels_missing_or_duplicated")
    if (
        len(observation_rows) == 1
        and len(reception_rows) == 1
        and (observation_rows[0] != 0 or reception_rows[0] <= observation_rows[0])
    ):
        issues.append("body_section_order_invalid")

    visible_lines: list[GroundedBodyLineWitness] = []
    sentences: list[GroundedBodySentenceWitness] = []
    quotes: list[GroundedBodyQuoteWitness] = []
    markers: list[GroundedBodyMarkerWitness] = []
    if not issues:
        observation_row = observation_rows[0]
        reception_row = reception_rows[0]
        section_ranges: tuple[tuple[BodyWitnessSection, int, int], ...] = (
            (
                "observation",
                line_spans[observation_row][2],
                line_spans[reception_row][0],
            ),
            ("reception", line_spans[reception_row][2], len(text)),
        )
        visible_ordinal = 0
        for section, section_start, section_end in section_ranges:
            section_text = text[section_start:section_end]
            section_sentence_ordinal = 0
            section_line_ordinal = 0
            for local_line_start, local_line_end, _local_next in _body_line_spans(
                section_text
            ):
                raw_line = section_text[local_line_start:local_line_end]
                left_trim = len(raw_line) - len(raw_line.lstrip())
                right_trimmed = raw_line.rstrip()
                if not right_trimmed:
                    continue
                line_start = section_start + local_line_start + left_trim
                line_end = section_start + local_line_start + len(right_trimmed)
                line_text = text[line_start:line_end]
                section_line_ordinal += 1
                line_sentences: list[GroundedBodySentenceWitness] = []
                line_quotes: list[GroundedBodyQuoteWitness] = []
                line_markers: list[GroundedBodyMarkerWitness] = []
                for sentence_local_start, sentence_local_end in _body_sentence_spans(
                    line_text
                ):
                    sentence_start = line_start + sentence_local_start
                    sentence_end = line_start + sentence_local_end
                    sentence_text = text[sentence_start:sentence_end]
                    section_sentence_ordinal += 1
                    visible_ordinal += 1
                    sentence_quotes: list[GroundedBodyQuoteWitness] = []
                    quote_ranges, quotes_balanced = _body_primary_quote_spans(sentence_text)
                    for quote_ordinal, (quote_local_start, quote_local_end) in enumerate(
                        quote_ranges,
                        start=1,
                    ):
                        quote_start = sentence_start + quote_local_start
                        quote_end = sentence_start + quote_local_end
                        quote_bytes = text[quote_start:quote_end].encode("utf-8")
                        sentence_quotes.append(
                            GroundedBodyQuoteWitness(
                                section=section,
                                sentence_ordinal=section_sentence_ordinal,
                                quote_ordinal=quote_ordinal,
                                utf8_byte_start=boundaries[quote_start],
                                utf8_byte_end=boundaries[quote_end],
                                text_sha256=hashlib.sha256(quote_bytes).hexdigest(),
                            )
                        )
                    if not quotes_balanced:
                        issues.append("body_quote_balance_invalid")
                    sentence_markers = _body_marker_rows(
                        section=section,
                        sentence_ordinal=section_sentence_ordinal,
                        sentence_text=sentence_text,
                        sentence_char_start=sentence_start,
                        boundaries=boundaries,
                    )
                    relation_codes = _body_witness_dedupe(
                        row.marker_code
                        for row in sentence_markers
                        if row.marker_kind == "relation"
                    )
                    uncertainty_codes = _body_witness_dedupe(
                        row.marker_code
                        for row in sentence_markers
                        if row.marker_kind == "uncertainty"
                    )
                    reception_codes = _body_witness_dedupe(
                        row.marker_code
                        for row in sentence_markers
                        if row.marker_kind == "reception"
                    )
                    semantic_codes = _body_witness_dedupe(
                        row.marker_code
                        for row in sentence_markers
                        if row.marker_kind == "semantic"
                    )
                    sentence_bytes = text[sentence_start:sentence_end].encode("utf-8")
                    sentence_witness = GroundedBodySentenceWitness(
                        section=section,
                        section_line_ordinal=section_line_ordinal,
                        section_ordinal=section_sentence_ordinal,
                        visible_ordinal=visible_ordinal,
                        utf8_byte_start=boundaries[sentence_start],
                        utf8_byte_end=boundaries[sentence_end],
                        text_sha256=hashlib.sha256(sentence_bytes).hexdigest(),
                        quote_count=len(sentence_quotes),
                        relation_marker_codes=relation_codes,
                        uncertainty_marker_codes=uncertainty_codes,
                        reception_marker_codes=reception_codes,
                        semantic_marker_codes=semantic_codes,
                    )
                    line_sentences.append(sentence_witness)
                    line_quotes.extend(sentence_quotes)
                    line_markers.extend(sentence_markers)
                line_bytes = text[line_start:line_end].encode("utf-8")
                visible_lines.append(
                    GroundedBodyLineWitness(
                        section=section,
                        section_ordinal=section_line_ordinal,
                        utf8_byte_start=boundaries[line_start],
                        utf8_byte_end=boundaries[line_end],
                        text_sha256=hashlib.sha256(line_bytes).hexdigest(),
                        sentence_count=len(line_sentences),
                        quote_count=len(line_quotes),
                        relation_marker_codes=_body_witness_dedupe(
                            row.marker_code
                            for row in line_markers
                            if row.marker_kind == "relation"
                        ),
                        uncertainty_marker_codes=_body_witness_dedupe(
                            row.marker_code
                            for row in line_markers
                            if row.marker_kind == "uncertainty"
                        ),
                        reception_marker_codes=_body_witness_dedupe(
                            row.marker_code
                            for row in line_markers
                            if row.marker_kind == "reception"
                        ),
                        semantic_marker_codes=_body_witness_dedupe(
                            row.marker_code
                            for row in line_markers
                            if row.marker_kind == "semantic"
                        ),
                    )
                )
                sentences.extend(line_sentences)
                quotes.extend(line_quotes)
                markers.extend(line_markers)

        if not any(row.section == "observation" for row in visible_lines):
            issues.append("body_observation_section_empty")
        if not any(row.section == "reception" for row in visible_lines):
            issues.append("body_reception_section_empty")

    observation_sentence_count = sum(
        row.section == "observation" for row in sentences
    )
    reception_sentence_count = sum(row.section == "reception" for row in sentences)
    return GroundedBodyOnlyWitness(
        schema_version=GROUND_BODY_ONLY_WITNESS_SCHEMA_VERSION,
        utf8_valid=True,
        body_sha256=body_sha256,
        body_byte_length=len(body),
        section_order=tuple(row[1] for row in section_events),
        observation_label_count=len(observation_rows),
        reception_label_count=len(reception_rows),
        observation_sentence_count=observation_sentence_count,
        reception_sentence_count=reception_sentence_count,
        lines=tuple(visible_lines),
        sentences=tuple(sentences),
        quotes=tuple(quotes),
        markers=tuple(markers),
        structural_issues=_body_witness_dedupe(issues),
    )


def _clean(value: Any) -> str:
    return _SPACE_RE.sub(" ", str(value or "").replace("\u3000", " ")).strip()


def _dedupe(values: Iterable[Any]) -> tuple[str, ...]:
    out: list[str] = []
    for value in values or ():
        item = _clean(value)
        if item and item not in out:
            out.append(item)
    return tuple(out)


def _span_number(span_id: str) -> tuple[int, str]:
    value = _clean(span_id)
    if _EVIDENCE_ID_RE.fullmatch(value):
        return (int(value[1:]), value)
    return (10**9, value)


def _nucleus_order(item: GroundedSemanticNucleus) -> tuple[int, int, float, tuple[int, str]]:
    return (
        -_RETENTION_RANK.get(item.retention, 0),
        0 if any(field in {"memo", "memo_action"} for field in item.source_fields) else 1,
        -float(item.priority),
        _span_number(item.source_span_ids[0] if item.source_span_ids else ""),
    )


def _nucleus_source_order(item: GroundedSemanticNucleus) -> tuple[int, tuple[int, str]]:
    fields = set(item.source_fields)
    if "memo" in fields:
        field_order = 0
    elif "memo_action" in fields:
        field_order = 1
    else:
        field_order = 2
    return (field_order, _span_number(item.source_span_ids[0] if item.source_span_ids else ""))


def _binding_evidence_ids(
    *,
    nucleus_ids: Sequence[str],
    relation_ids: Sequence[str],
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
) -> tuple[str, ...]:
    return tuple(
        sorted(
            _dedupe(
                [
                    *[
                        span_id
                        for nucleus_id in nucleus_ids
                        if nucleus_id in nucleus_index
                        for span_id in nucleus_index[nucleus_id].source_span_ids
                    ],
                    *[
                        span_id
                        for relation_id in relation_ids
                        if relation_id in relation_index
                        for span_id in relation_index[relation_id].source_span_ids
                    ],
                ]
            ),
            key=_span_number,
        )
    )


def _claim_scope(plan: GroundedObservationPlan) -> str:
    if plan.safety_policy.safety_kind == TRIAGE_SELF_DENIAL_SAFE_STATE_ANSWER:
        return "self_denial_fact_boundary_overlay"
    if plan.input_profile.material_quality == "limited_grounding":
        return "limited_grounding_no_event_completion"
    if plan.input_profile.material_quality == "labels_only_limited":
        return "selected_labels_only"
    return "single_input_bounded_observation"


def _is_final_stage1_grounded_projection(plan: GroundedObservationPlan) -> bool:
    """Keep final-language refinements behind the typed projection seam."""

    return FINAL_STAGE1_GROUNDED_PROJECTION_VERSION in tuple(
        getattr(plan, "source_contracts", ())
    )


def expected_human_follow_role(
    plan: GroundedObservationPlan,
    nucleus_ids: Sequence[str],
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
) -> str:
    """Reconfirm the Plan-owned role and reject incompatible target pairs."""

    nuclei = tuple(nucleus_index[item] for item in nucleus_ids if item in nucleus_index)
    if not nuclei:
        raise GroundedSentenceSurfaceError("human_follow_role_target_mismatch")
    attributes = {
        code
        for nucleus in nuclei
        for code in nucleus.semantic_frame.attribute_codes
    }
    role = classify_grounded_human_follow_role(
        safety_kind=plan.safety_policy.safety_kind,
        material_quality=plan.input_profile.material_quality,
        required_nucleus_count=len(plan.coverage_requirements.required_nucleus_ids),
        nuclei=nuclei,
        final_source_fidelity=_is_final_stage1_grounded_projection(plan),
    )
    intention_target = any(
        nucleus.kind == "wish"
        or nucleus.semantic_frame.modality in {"wish", "intention"}
        or "semantic_role:retained_intention" in nucleus.semantic_frame.attribute_codes
        for nucleus in nuclei
    )
    if intention_target and role == "valued_change":
        raise GroundedSentenceSurfaceError("intention_misclassified_as_change")
    if "operator:help_seeking" in attributes and role != "help_seeking_preserved":
        raise GroundedSentenceSurfaceError("help_seeking_role_missing")
    protective_target = bool(
        plan.safety_policy.safety_kind == TRIAGE_SELF_DENIAL_SAFE_STATE_ANSWER
        and (
            "semantic_role:protective_or_limiting_refusal" in attributes
            or any(nucleus.semantic_frame.modality == "refusal" for nucleus in nuclei)
        )
    )
    if protective_target and role not in {
        "protective_counterdirection",
        "help_seeking_preserved",
    }:
        raise GroundedSentenceSurfaceError("protective_counterdirection_misclassified")
    if (
        any(nucleus.kind == "action" for nucleus in nuclei)
        and role == "retained_intention"
        and not intention_target
    ):
        raise GroundedSentenceSurfaceError("human_follow_role_target_mismatch")
    return role


def relation_surface_role(
    relation: GroundedSemanticRelation,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
) -> RelationSurfaceRole:
    """Classify compositional relation grammar from endpoint semantics."""

    left = nucleus_index.get(relation.from_nucleus_id)
    right = nucleus_index.get(relation.to_nucleus_id)
    if left is None or right is None:
        return "bounded_relation"
    left_attributes = set(left.semantic_frame.attribute_codes)
    right_attributes = set(right.semantic_frame.attribute_codes)
    if relation.type == "action_supports_change":
        if (
            left.kind == "wish"
            or left.semantic_frame.modality in {"wish", "intention"}
            or "semantic_role:retained_intention" in left_attributes
        ):
            return "intention_evidenced_by_action"
        return "change_evidenced_by_action"
    if relation.type == "shift_from_to":
        return "dimension_shift"
    if (
        "semantic_role:provisional_evaluation" in left_attributes
        and "semantic_role:counterevidence" in right_attributes
    ):
        return "provisional_evaluation_to_counterevidence"
    if (
        left.kind == "self_evaluation"
        and "semantic_role:current_change" in right_attributes
    ):
        return "comparison_to_counterevidence"
    if relation.type == "preserves_despite" and (
        left.kind in {"reaction", "state", "constraint"}
        or left.semantic_frame.modality in {"feeling", "refusal"}
        or "semantic_role:limiting_unknown" in left_attributes
    ) and (
        right.kind in {"action", "change", "wish"}
        or "semantic_role:current_change" in right_attributes
        or "semantic_role:contrast_after" in right_attributes
    ):
        return "burden_or_constraint_with_progress"
    if relation.type == "contrast" and (
        "semantic_role:contrast_before" in left_attributes
        and "semantic_role:current_change" in right_attributes
        and "semantic_role:limiting_unknown" not in left_attributes
    ):
        return "coexisting_comparison_and_evidence"
    if relation.type in {"contrast", "coexistence", "preserves_despite"}:
        return "coexisting_contrast"
    return "bounded_relation"


def _relation_surface_atoms(
    relation_ids: Sequence[str],
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
) -> tuple[str, ...]:
    atoms: list[str] = []
    for relation_id in relation_ids:
        relation = relation_index.get(relation_id)
        if relation is None:
            continue
        role = relation_surface_role(relation, nucleus_index)
        atoms.extend((f"relation_surface:{role}", f"relation_surface_role:{role}"))
        left = nucleus_index.get(relation.from_nucleus_id)
        right = nucleus_index.get(relation.to_nucleus_id)
        if left is not None:
            atoms.append(f"relation_endpoint:left:{_semantic_endpoint_surface_form(left)}")
        if right is not None:
            atoms.append(f"relation_endpoint:right:{_semantic_endpoint_surface_form(right)}")
        if role == "coexisting_comparison_and_evidence":
            atoms.append("relation_surface:coexisting_contrast")
    return _dedupe(atoms)


def _observation_surface_role(
    nucleus_ids: Sequence[str],
    relation_ids: Sequence[str],
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
) -> str:
    relation_roles = tuple(
        relation_surface_role(relation_index[item], nucleus_index)
        for item in relation_ids
        if item in relation_index
    )
    if relation_roles:
        return relation_roles[0]
    nuclei = tuple(
        nucleus_index[item] for item in nucleus_ids if item in nucleus_index
    )
    attributes = {
        code
        for nucleus in nuclei
        for code in nucleus.semantic_frame.attribute_codes
    }
    if (
        "semantic_role:explicit_evaluation" in attributes
        and "semantic_role:current_change" in attributes
    ):
        return "evaluated_change_arc"
    if (
        "semantic_role:initial_condition" in attributes
        and "semantic_role:current_change" in attributes
    ):
        return "change_direction_arc"
    if (
        "semantic_role:current_change" in attributes
        and any(
            nucleus.kind == "action" or "operator:action" in nucleus.semantic_frame.attribute_codes
            for nucleus in nuclei
        )
    ):
        return "action_change_arc"
    if (
        "semantic_role:retained_intention" in attributes
        and "semantic_role:limiting_unknown" in attributes
    ):
        return "retained_intention_with_unknown_arc"
    if (
        "semantic_role:retained_intention" in attributes
        and any(
            nucleus.kind == "action"
            or "semantic_role:concrete_action" in nucleus.semantic_frame.attribute_codes
            for nucleus in nuclei
        )
    ):
        return "retained_intention_with_preparation_arc"
    if "semantic_role:retained_intention" in attributes:
        return "retained_intention_arc"
    if "semantic_role:current_change" in attributes:
        return "current_change_arc"
    if len(nuclei) > 1 and all(nucleus.kind == "event" for nucleus in nuclei):
        return "coexisting_event_arc"
    if all(nucleus.kind in {"state", "reaction", "constraint"} for nucleus in nuclei):
        return "state_arc"
    return "coexisting_observation"


def _retained_relief_observation_pair(plan, resolver):
    """Keep the selected pair separate from an independent source experience.

    This chooses line layout only. The existing selected-content validator and
    actual-body reader still own whether either Reception reference is valid.
    """
    if (plan is None or getattr(resolver, "source_contract", None)
        != "cocolon.cmee.emlis_thread.v1"
        or any(row.dimension == "answer_interpretation_unresolved" for row in plan.unknown_boundaries)):
        return frozenset()
    answers = {q.source_envelope_id for q in resolver.qualified_refs
               if q.evidence.field_path == "answer_text_private"}
    reception = plan.response_plan.human_reception_plan
    if reception is None or len(answers) not in (0, 1):
        return frozenset()
    from emlis_ai_grounded_observation_plan import (source_owned_relief_cognition_from_resolver,
        _source_mixed_relief_unknown_from_resolver, _source_retained_mixed_unknown_from_resolver,
        _source_retained_relief_received_from_resolver, _source_initial_personal_meaning_from_resolver)
    received = _source_retained_relief_received_from_resolver(plan.nuclei, plan.relations, resolver)
    initial = _source_initial_personal_meaning_from_resolver(plan.nuclei, plan.relations, resolver)
    if initial and initial[1] is not None:
        received = initial
    mixed = (_source_retained_mixed_unknown_from_resolver(plan.nuclei, plan.relations, resolver)
             if answers else _source_mixed_relief_unknown_from_resolver(plan.nuclei, plan.relations, resolver))
    if received:
        mixed = received if received[0] is not None else ()
    unknown_moves = tuple(m for m in reception.moves if mixed and m.required
        and m.reception_act == 'stay_with_current_burden' and m.move_role == 'felt_response'
        and m.target_nucleus_ids == (mixed[0].nucleus_id,) and not m.support_nucleus_ids)
    if (mixed and len(unknown_moves) != 1
        or len(reception.moves) != (2 if received or answers else 1) + bool(mixed)):
        return frozenset()
    pairs = source_owned_relief_cognition_from_resolver(plan.nuclei, plan.relations, resolver)
    if len(pairs) != 1:
        return frozenset()
    left, right, _ = pairs[0]
    owned = frozenset((left.nucleus_id, right.nucleus_id))
    if not answers and not any(n.retention == "required" and n.nucleus_id not in owned
                               for n in plan.nuclei):
        return frozenset()
    if any("source_relief_cognition_anaphora:v1" not in n.semantic_frame.attribute_codes
           for n in (left, right)):
        return frozenset()
    moves = tuple(m for m in reception.moves if m.required
        and m.reference_mode == "anaphoric_first"
        and set((*m.target_nucleus_ids, *m.support_nucleus_ids)) == owned)
    if len(moves) != 1:
        return frozenset()
    if answers and not received:
        other, = (m for m in reception.moves if m != moves[0] and m not in unknown_moves)
        index = {n.nucleus_id: n for n in plan.nuclei}
        if (not other.required or len(other.target_nucleus_ids) != 1 or other.support_nucleus_ids):
            return frozenset()
        target = index[other.target_nucleus_ids[0]]
        if not (target.source_fields == ("answer_text_private",)
                and target.allowed_claim_scope == "explicit_supplemental_answer"
                or "thread_subject:unchanged_relief_pair_withdrawal:v1" in target.semantic_frame.attribute_codes):
            return frozenset()
    # A relation crossing the boundary is one experience, not two lines.
    if any(bool(r.from_nucleus_id in owned) != bool(r.to_nucleus_id in owned)
           for r in plan.relations if r.retention == "required"):
        return frozenset()
    return owned


def _observation_surface_atoms(
    nucleus_ids: Sequence[str],
    relation_ids: Sequence[str],
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
    *, plan: GroundedObservationPlan | None = None,
    resolver: EvidenceSpanResolver | None = None,
) -> tuple[str, ...]:
    role = _observation_surface_role(
        nucleus_ids,
        relation_ids,
        nucleus_index,
        relation_index,
    )
    arcs = (f"semantic_arc:{role}",)
    unique_reason = False
    independent_plain_appraisal = False
    if (plan is not None
        and not any(row.dimension == "answer_interpretation_unresolved" for row in plan.unknown_boundaries)
        and getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"):
        reasons = tuple(reason for relation in relation_index.values()
            if (reason := source_owned_result_appraisal_reason(relation,
                tuple(nucleus_index.values()), tuple(relation_index.values()))) is not None)
        if len(reasons) == 1:
            span = resolver.resolve(reasons[0].source_span_ids[0])
            # An old withdrawal can leave one of two equal source occurrences.
            # A single surviving graph is not proof of a unique original event.
            unique_reason = sum(s.source_field == span.source_field and s.raw_text == span.raw_text
                for s in resolver.resolve_many(resolver.span_ids)) == 1
        moves = plan.response_plan.human_reception_plan.moves
        appraisals = tuple(r for r in relation_index.values()
            if source_owned_result_appraisal(r, tuple(nucleus_index.values())))
        if len(moves) == 2 and len(appraisals) == 1 and len(relation_index) == 2:
            appraisal = appraisals[0]
            event, evaluation = (nucleus_index[nid] for nid in
                                 (appraisal.from_nucleus_id, appraisal.to_nucleus_id))
            answer = source_owned_answer_feeling(moves[1], plan)
            # The original appraisal and the independently answered event
            # remain separate complete relations despite sharing a grammar.
            independent_plain_appraisal = bool(answer and answer[2] == 'original_occasion'
                and evaluation.source_fields == event.source_fields
                and moves[0].target_nucleus_ids == (evaluation.nucleus_id,)
                and moves[0].support_nucleus_ids == (event.nucleus_id,)
                and all(m.required and m.reception_act == 'recognize_lived_change' for m in moves)
                and len({event.nucleus_id, evaluation.nucleus_id, answer[0].nucleus_id, answer[1].nucleus_id}) == 4
                and event.source_span_ids != answer[0].source_span_ids
                and {n.nucleus_id for n in nucleus_index.values() if n.retention == 'required'}
                    == {event.nucleus_id, evaluation.nucleus_id, answer[0].nucleus_id, answer[1].nucleus_id})
            if independent_plain_appraisal:
                spans = tuple(resolver.resolve(n.source_span_ids[0]) for n in (event, answer[0]))
                independent_plain_appraisal = all(sum(
                    s.source_field == span.source_field and s.raw_text == span.raw_text
                    for s in resolver.resolve_many(resolver.span_ids)) == 1 for span in spans)
                if spans[0].source_field == spans[1].source_field:
                    first, last = sorted(spans, key=lambda s: s.start_index)
                    independent_plain_appraisal = bool(independent_plain_appraisal
                        and 0 <= first.start_index < first.end_index <= last.start_index < last.end_index)
    if (any(n.source_fields == ("answer_text_private",)
            and n.allowed_claim_scope == "explicit_supplemental_answer"
            for n in nucleus_index.values())
        and any(source_owned_result_appraisal(r, tuple(nucleus_index.values()))
                for r in relation_index.values())
        and (source_owned_duplicate_reason_appraisals(tuple(nucleus_index.values()),
                tuple(relation_index.values()))
             or unique_reason
             or independent_plain_appraisal
             or any("thread_subject:revised_result_appraisal" in n.semantic_frame.attribute_codes
                    for n in nucleus_index.values()))
        and all(r.type in {"evaluation_about_event", "user_stated_cause", "contrast"}
                for r in relation_index.values() if r.retention == "required")):
        # A grammar role is not an experience identity. After a correction,
        # an appraisal and an independent answered event may both use the
        # bounded-relation grammar. Keep each complete source component's arc;
        # splitting that same component still repeats its arc and is rejected.
        required_relations = tuple(rid for rid, r in relation_index.items()
                                   if r.retention == "required")
        related_ids = tuple(nid for nid in nucleus_index if any(
            nid in (relation_index[rid].from_nucleus_id, relation_index[rid].to_nucleus_id)
            for rid in required_relations))
        components = _relation_aware_groups(related_ids, required_relations,
            nucleus_index, relation_index, max_groups=len(related_ids))
        component_arcs = tuple("semantic_arc:source_component:" + ":".join(sorted(group))
            for group in components if set(nucleus_ids).intersection(group))
        if component_arcs:
            arcs = component_arcs
    if _retained_relief_observation_pair(plan, resolver):
        # Different experiences can share the contrast grammar. Preserve each
        # whole source component's arc, so splitting one component still fails.
        required_relations = tuple(rid for rid, r in relation_index.items()
                                   if r.retention == "required")
        components = _relation_aware_groups(tuple(nucleus_index), required_relations,
            nucleus_index, relation_index, max_groups=len(nucleus_index))
        arcs = tuple("semantic_arc:source_component:" + ":".join(sorted(group))
                     for group in components if set(nucleus_ids).intersection(group))
    return (
        f"observation_surface_role:{role}",
        *arcs,
    )


def _reception_contract_atoms(
    reception_plan: GroundedHumanReceptionPlan,
    recovery_stage: RecoveryStage,
    *, plan: GroundedObservationPlan | None = None, resolver: EvidenceSpanResolver | None = None,
) -> tuple[str, ...]:
    moves = reception_active_moves(reception_plan, recovery_stage)
    acts = tuple(move.reception_act for move in moves)
    clauses = build_grounded_reception_clause_plans(
        reception_plan,
        recovery_stage, plan=plan, resolver=resolver,
    )
    clause_by_move_id = {
        move_id: clause
        for clause in clauses
        for move_id in clause.move_ids
    }
    secondary_follow_elements = (
        reception_plan.secondary_follow_elements
        if recovery_stage == "full"
        else ()
    )
    afterglow_follow_element = (
        reception_plan.afterglow_follow_element
        if recovery_stage == "full"
        else None
    )
    min_sentences, max_sentences = reception_effective_sentence_budget(
        reception_plan,
        recovery_stage,
    )
    return _dedupe(
        (
            *[f"reception_act:{act}" for act in acts],
            f"reception_depth:{reception_plan.depth_policy.level}",
            f"reception_safety_mode:{reception_plan.depth_policy.safety_mode}",
            f"reception_move_count:{len(moves)}",
            f"reception_clause_count:{len(clauses)}",
            "reception_raw_character_count_used:false",
            *[
                f"reception_move:{move.move_id}"
                for move in moves
            ],
            *[
                f"reception_move_role:{move.move_id}:{move.move_role}"
                for move in moves
            ],
            *[
                f"reception_move_act:{move.move_id}:{move.reception_act}"
                for move in moves
            ],
            *[
                (
                    "reception_surface_strategy:"
                    f"{move.move_id}:{move.surface_strategy}"
                )
                for move in moves
            ],
            *[
                (
                    "reception_sentence_slot:"
                    f"{move.move_id}:"
                    f"{clause_by_move_id[move.move_id].sentence_slot}"
                )
                for move in moves
            ],
            *[
                (
                    "reception_move_required:"
                    f"{move.move_id}:{str(move.required).lower()}"
                )
                for move in moves
            ],
            *[
                (
                    "reception_move_predicate:"
                    f"{move.move_id}:{reception_move_predicate_family(move)}"
                )
                for move in moves
            ],
            *(
                (
                    f"reception_follow_primary:"
                    f"{reception_plan.primary_follow_element}",
                )
                if reception_plan.primary_follow_element is not None
                else ()
            ),
            *[
                f"reception_follow_secondary:{element}"
                for element in secondary_follow_elements
            ],
            *(
                (
                    f"reception_follow_afterglow:"
                    f"{afterglow_follow_element}",
                )
                if afterglow_follow_element is not None
                else ()
            ),
            *(
                (f"reception_stance:{reception_plan.stance}",)
                if reception_plan.stance is not None
                else ()
            ),
            *(
                (
                    "reception_speaker:"
                    f"{reception_effective_speaker_presence(reception_plan, recovery_stage)}",
                )
            ),
            (
                "reception_reference:"
                f"{reception_effective_reference_mode(reception_plan, recovery_stage)}"
            ),
            f"reception_quote_policy:{reception_plan.quote_policy.mode}",
            f"reception_quote_anchor_max:{reception_plan.quote_policy.max_anchor_count}",
            (
                "reception_quote_visible_chars_max:"
                f"{reception_plan.quote_policy.max_anchor_visible_chars}"
            ),
            "reception_sentence_budget:one_to_three",
            f"reception_sentence_min:{min_sentences}",
            f"reception_sentence_max:{max_sentences}",
            "reception_distinctness:required",
            "reception_non_enumeration:required",
            *[
                "reception_terminal_predicate:"
                f"{reception_terminal_predicate_kind(act)}"
                for act in acts
            ],
        )
    )


def _human_follow_atoms(
    role: str,
    reception_plan: GroundedHumanReceptionPlan,
    recovery_stage: RecoveryStage,
    *,
    target_already_delivered: bool = False,
    plan: GroundedObservationPlan | None = None,
    resolver: EvidenceSpanResolver | None = None,
) -> tuple[str, ...]:
    modality = {
        "retained_intention": "intention",
        "protective_counterdirection": "protective_counterdirection",
        "help_seeking_preserved": "help_seeking",
        "concrete_effort": "action",
        "valued_change": "change",
        "integrated_current_state": "current_state",
        "burden_expression": "burden",
    }.get(role, "bounded_observation")
    return _dedupe(
        (
            "evidence_bound_human_follow",
            f"human_follow:{role}",
            f"human_follow_contribution:{role}",
            "human_follow_delivery:separate",
            "closure_role:human_follow",
            f"closure_modality:{modality}",
            "closure_scope:selected_target",
            *_reception_contract_atoms(reception_plan, recovery_stage, plan=plan, resolver=resolver,),
            *(
                ("human_follow_target_already_delivered",)
                if target_already_delivered
                else ()
            ),
        )
    )


def _required_reception_plan(
    plan: GroundedObservationPlan,
    follow_ids: Sequence[str],
) -> GroundedHumanReceptionPlan:
    reception_plan = plan.response_plan.human_reception_plan
    if reception_plan is None or not reception_plan.required:
        raise GroundedSentenceSurfaceError("human_reception_plan_missing")
    if tuple(reception_plan.target_nucleus_ids) != tuple(follow_ids):
        raise GroundedSentenceSurfaceError("human_reception_target_mismatch")
    return reception_plan


def _semantic_endpoint_surface_form(
    nucleus: GroundedSemanticNucleus,
) -> SurfaceClauseForm:
    attributes = set(nucleus.semantic_frame.attribute_codes)
    if "semantic_role:embedded_turn" in attributes:
        return "dependent_clause_group"
    if nucleus.semantic_frame.modality in {"wish", "intention", "uncertain"}:
        return "quotative_clause"
    if nucleus.semantic_frame.predicate_kind:
        return "complete_clause"
    return "nominal_anchor"


def _make_line(
    *,
    sentence_number: int,
    line_role: LineRole,
    surface_function: SurfaceFunction,
    nucleus_ids: Sequence[str],
    relation_ids: Sequence[str],
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
    claim_scope: str,
    recovery_stage: RecoveryStage,
    required: bool = True,
    extra_atoms: Sequence[str] = (),
    reception_clause_plans: Sequence[GroundedReceptionClausePlan] = (),
    plan: GroundedObservationPlan | None = None,
    resolver: EvidenceSpanResolver | None = None,
) -> GroundedSentencePlanLine:
    atom_ids = _dedupe(
        [
            *(
                ("source_anchor_quote",)
                if surface_function != "render_human_follow"
                else ()
            ),
            f"surface_function:{surface_function}",
            f"line_role:{line_role}",
            f"recovery:{recovery_stage}",
            *[f"relation:{relation_index[item].type}" for item in relation_ids if item in relation_index],
            *_relation_surface_atoms(
                relation_ids,
                nucleus_index,
                relation_index,
            ),
            *(
                _observation_surface_atoms(
                    nucleus_ids,
                    relation_ids,
                    nucleus_index,
                    relation_index,
                    plan=plan,
                    resolver=resolver,
                )
                if surface_function
                in {
                    "observe_nuclei",
                    "observe_nuclei_with_relations",
                    "observe_relation",
                }
                else ()
            ),
            *extra_atoms,
        ]
    )
    binding = GroundedSentenceBinding(
        sentence_id=f"sentence:{sentence_number}",
        line_role=line_role,
        nucleus_ids=_dedupe(nucleus_ids),
        relation_ids=_dedupe(relation_ids),
        evidence_span_ids=_binding_evidence_ids(
            nucleus_ids=nucleus_ids,
            relation_ids=relation_ids,
            nucleus_index=nucleus_index,
            relation_index=relation_index,
        ),
        claim_scope=claim_scope,
        functional_atom_ids=atom_ids,
        contains_question=False,
        required=required,
    )
    return GroundedSentencePlanLine(
        binding=binding,
        surface_function=surface_function,
        reception_clause_plans=tuple(reception_clause_plans),
    )


def _internal_relation_ids(
    nucleus_ids: Sequence[str],
    relation_ids: Sequence[str],
    relation_index: Mapping[str, GroundedSemanticRelation],
) -> tuple[str, ...]:
    included = set(nucleus_ids)
    return tuple(
        relation_id
        for relation_id in relation_ids
        if relation_id in relation_index
        and relation_index[relation_id].from_nucleus_id in included
        and relation_index[relation_id].to_nucleus_id in included
    )


def _directionally_order_group(
    nucleus_ids: Sequence[str],
    relation_ids: Sequence[str],
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
) -> tuple[str, ...]:
    """Keep a relation chain's ``from`` nucleus before its ``to`` nucleus.

    Source position remains the stable tie-breaker for unrelated nuclei.  If a
    malformed relation cycle is ever supplied, retain source order so this
    planner does not invent an arbitrary direction; validation remains owned by
    the canonical gate.
    """

    selected = tuple(
        sorted(
            (item for item in nucleus_ids if item in nucleus_index),
            key=lambda item: _nucleus_source_order(nucleus_index[item]),
        )
    )
    selected_set = set(selected)
    outgoing = {item: set() for item in selected}
    indegree = {item: 0 for item in selected}
    for relation_id in relation_ids:
        relation = relation_index.get(relation_id)
        if (
            relation is None
            or relation.type not in DIRECTIONAL_GROUNDED_RELATION_TYPES
            or relation.from_nucleus_id not in selected_set
            or relation.to_nucleus_id not in selected_set
            or relation.from_nucleus_id == relation.to_nucleus_id
            or relation.to_nucleus_id in outgoing[relation.from_nucleus_id]
        ):
            continue
        outgoing[relation.from_nucleus_id].add(relation.to_nucleus_id)
        indegree[relation.to_nucleus_id] += 1

    ready = [item for item in selected if indegree[item] == 0]
    ordered: list[str] = []
    while ready:
        ready.sort(key=lambda item: _nucleus_source_order(nucleus_index[item]))
        current = ready.pop(0)
        ordered.append(current)
        for target in sorted(
            outgoing[current],
            key=lambda item: _nucleus_source_order(nucleus_index[item]),
        ):
            indegree[target] -= 1
            if indegree[target] == 0:
                ready.append(target)
    return tuple(ordered) if len(ordered) == len(selected) else selected


def _relation_aware_groups(
    nucleus_ids: Sequence[str],
    relation_ids: Sequence[str],
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
    *,
    max_groups: int,
) -> tuple[tuple[str, ...], ...]:
    """Integrate required relation chains without dropping their endpoints."""

    selected = tuple(item for item in nucleus_ids if item in nucleus_index)
    if not selected:
        return ()
    parent = {item: item for item in selected}

    def find(item: str) -> str:
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    def union(left: str, right: str) -> None:
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    selected_set = set(selected)
    for relation_id in relation_ids:
        relation = relation_index.get(relation_id)
        if relation is None:
            continue
        if (
            relation.from_nucleus_id in selected_set
            and relation.to_nucleus_id in selected_set
        ):
            union(relation.from_nucleus_id, relation.to_nucleus_id)

    components: dict[str, list[str]] = {}
    for nucleus_id in selected:
        components.setdefault(find(nucleus_id), []).append(nucleus_id)
    groups = [
        sorted(values, key=lambda item: _nucleus_source_order(nucleus_index[item]))
        for values in components.values()
    ]
    groups.sort(key=lambda group: _nucleus_source_order(nucleus_index[group[0]]))

    target = max(1, int(max_groups))
    while len(groups) > target:
        merge_at = min(
            range(len(groups) - 1),
            key=lambda index: (len(groups[index]) + len(groups[index + 1]), index),
        )
        merged = sorted(
            [*groups[merge_at], *groups[merge_at + 1]],
            key=lambda item: _nucleus_source_order(nucleus_index[item]),
        )
        groups[merge_at : merge_at + 2] = [merged]
    return tuple(
        _directionally_order_group(
            group,
            relation_ids,
            nucleus_index,
            relation_index,
        )
        for group in groups
    )


def _independent_original_event(nucleus, relation_index):
    frame = nucleus.semantic_frame
    return (nucleus.kind == frame.predicate_kind == "event"
            and frame.actor == "current_user" and frame.modality == "fact"
            and frame.time_scope == "past" and nucleus.retention == "required"
            and nucleus.grounding_kind == "explicit" and len(nucleus.source_span_ids) == 1
            and nucleus.source_fields in {("memo",), ("memo_action",)}
            and not any(nucleus.nucleus_id in (r.from_nucleus_id, r.to_nucleus_id)
                        for r in relation_index.values()))


def _merge_parallel_contrast_groups(groups, relation_ids, nucleus_index, relation_index,
                                    *, bridge_detached_feelings=False):
    """Coordinate explicit contrast pairs, preserving each source, pair and order.

    Supplemental evaluations stay with their original component. They do not
    create a causal or temporal edge between otherwise independent events.
    """
    def field(group):
        relations = [relation_index[r] for r in _internal_relation_ids(group, relation_ids, relation_index)]
        contrasts = [r for r in relations if relation_surface_role(r, nucleus_index) == "coexisting_contrast"]
        if not contrasts:
            if not bridge_detached_feelings or not evaluation_component(group):
                return None
            return frozenset(f for r in relations for f in nucleus_index[r.from_nucleus_id].source_fields)
        if any(r not in contrasts and r.type != "evaluation_about_event" for r in relations):
            return None
        fields = {f for r in contrasts for n in (r.from_nucleus_id, r.to_nucleus_id)
                  for f in nucleus_index[n].source_fields}
        return frozenset(fields) if fields and fields <= {"memo", "memo_action"} else None
    linked = {nid for r in relation_index.values()
              for nid in (r.from_nucleus_id, r.to_nucleus_id)}
    def evaluation_component(group):
        relations = [relation_index[r] for r in _internal_relation_ids(group, relation_ids, relation_index)]
        return bool(relations and set(group) == {
            nid for r in relations for nid in (r.from_nucleus_id, r.to_nucleus_id)}
            and all(r.type == "evaluation_about_event" and r.retention == "required"
                    and nucleus_index[r.from_nucleus_id].kind == "event"
                    and nucleus_index[r.from_nucleus_id].source_fields in {("memo",), ("memo_action",)}
                    and nucleus_index[r.to_nucleus_id].source_fields == ("answer_text_private",)
                    for r in relations))

    merged = []
    contrast_at = None
    for index, group in enumerate(groups):
        # In a thread, an original correction can leave a complete ABOUT
        # component beside a surviving contrast. Coordinate both before the
        # line budget can join an unrelated bare event to a revision.
        if field(group) is not None:
            if contrast_at is None:
                contrast_at = len(merged)
                merged.append(tuple(group))
            else:
                merged[contrast_at] = (*merged[contrast_at], *group)
        elif (bridge_detached_feelings and contrast_at is not None
              and len(group) == 1
              and _independent_original_event(nucleus_index[group[0]], relation_index)
              and index > 0 and index + 1 < len(groups)
              and all(field(neighbor) is not None
                      and any(relation_surface_role(relation_index[r], nucleus_index) == "coexisting_contrast"
                          for r in _internal_relation_ids(neighbor, relation_ids, relation_index))
                      for neighbor in (groups[index - 1], groups[index + 1]))):
            # After a middle answer is withdrawn, its original event still
            # owns an independent fact sentence between two surviving contrasts.
            # Both neighbors must remain supported; never absorb only the event
            # when an unsupported right component cannot join the same line.
            merged[contrast_at] = (*merged[contrast_at], *group)
        else:
            merged.append(tuple(group))
            # Only a source-proven, relation-free feeling after withdrawal
            # may separate parallel pairs. Keep that feeling in its own
            # group; it must never become part of either surviving event.
            if not (bridge_detached_feelings and group
                    and all(nid not in linked and _detached_observation_time(nucleus_index[nid])
                            for nid in group)):
                contrast_at = None
    return tuple(merged)


def _repeated_reason_appraisal_relations(nucleus_ids, relation_ids, nucleus_index, relation_index, resolver):
    """One visible relation pair may witness two equal, separately owned claims.

    Prove both complete three-owner groups and their exact adjacent source
    occurrences before sharing grammar. This is not prose deduplication, and
    neither the original binding nor its independent reader loses an owner.
    """
    if len(nucleus_ids) != 6 or len(relation_ids) != 4:
        return ()
    nuclei = tuple(nucleus_index.values())
    relations = tuple(relation_index.values())
    appraisals = tuple(relation_index[r] for r in relation_ids
        if source_owned_result_appraisal(relation_index[r], nuclei))
    if len(appraisals) != 2:
        return ()
    groups = []
    for relation in appraisals:
        reason = source_owned_result_appraisal_reason(relation, nuclei, relations)
        if reason is None:
            return ()
        group = (reason, nucleus_index[relation.from_nucleus_id], nucleus_index[relation.to_nucleus_id])
        span = resolver.resolve(reason.source_span_ids[0])
        if any(n.source_fields != reason.source_fields or n.source_span_ids != reason.source_span_ids
               or n.semantic_frame.target_anchor_ids != n.source_span_ids for n in group):
            return ()
        groups.append((span, group))
    groups.sort(key=lambda row: row[0].start_index)
    (first, left), (second, right) = groups
    if (first.source_field != second.source_field or first.start_index != 0
        or second.start_index != first.end_index + 1 or first.raw_text != second.raw_text
        or set(nucleus_ids) != {n.nucleus_id for n in (*left, *right)}
        or len({n.nucleus_id for n in (*left, *right)}) != 6
        or any((a.kind, a.retention, a.grounding_kind, a.allowed_claim_scope, replace(a.semantic_frame, target_anchor_ids=()))
               != (b.kind, b.retention, b.grounding_kind, b.allowed_claim_scope, replace(b.semantic_frame, target_anchor_ids=()))
               for a, b in zip(left, right))):
        return ()
    owned = {n.nucleus_id for n in left}
    return tuple(r for r in relation_ids if {relation_index[r].from_nucleus_id,
        relation_index[r].to_nucleus_id} <= owned)


def _merge_result_appraisal_groups(groups, relation_ids, nucleus_index, relation_index, resolver):
    """Coordinate adjacent complete evaluations without sharing their objects."""
    def eligible(group):
        rows = tuple(relation_index[r] for r in _internal_relation_ids(group, relation_ids, relation_index))
        return bool(rows and set(group) == {nid for r in rows for nid in (
            r.from_nucleus_id, r.to_nucleus_id)} and all(
                source_owned_result_appraisal(r, tuple(nucleus_index.values())) for r in rows))
    merged = []
    for group in groups:
        pair = (*merged[-1], *group) if merged else ()
        repeated = _repeated_reason_appraisal_relations(pair,
            _internal_relation_ids(pair, relation_ids, relation_index), nucleus_index, relation_index, resolver)
        if merged and (repeated or eligible(merged[-1]) and eligible(group)):
            merged[-1] = pair
        else:
            merged.append(tuple(group))
    return tuple(merged)


def _detached_observation_time(nucleus):
    """Keep each admitted independent feeling's own observation time."""
    from emlis_ai_grounded_observation_plan import _thread_revised_original_reaction, _thread_withdrawn_result_appraisal
    if _thread_withdrawn_result_appraisal(nucleus, ()):
        return _result_appraisal_time_label(nucleus)
    frame = nucleus.semantic_frame
    codes = set(frame.attribute_codes)
    if (("thread_subject:withdrawn_source_event" not in codes
         and not _thread_revised_original_reaction(nucleus, (), polarity=frame.polarity))
        or nucleus.kind != "reaction" or frame.predicate_kind != "feeling"
        or frame.actor != "current_user" or frame.modality != "feeling"
        or nucleus.retention != "required" or nucleus.grounding_kind != "explicit"
        or len(nucleus.source_span_ids) != 1):
        return None
    times = {c for c in codes if c.startswith("thread_time:")}
    if nucleus.source_fields in {("memo",), ("memo_action",)}:
        return "その時" if frame.time_scope == "past" and not times else None
    if (nucleus.source_fields == ("answer_text_private",)
        and nucleus.allowed_claim_scope == "explicit_supplemental_answer"
        and len(times) == 1):
        return {"thread_time:original_occasion": "その時", "thread_time:answer_time": "回答した時点",
                "thread_time:prior_answer_time": "先の回答時点"}.get(next(iter(times)))
    return None


def _merge_detached_feeling_groups(groups, nucleus_index, relation_index):
    """Coordinate independent feelings without attaching them to another event.

    Keep their source order and all other relation components intact. Each
    operand will carry its own time, including across input/answer fields.
    """
    linked = {nid for r in relation_index.values() for nid in (r.from_nucleus_id, r.to_nucleus_id)}
    positions = [i for i, group in enumerate(groups) if group
                 and all(nid not in linked and _detached_observation_time(nucleus_index[nid])
                         for nid in group)]
    if len(positions) < 2:
        return groups
    combined = tuple(nid for i in positions for nid in groups[i])
    return tuple(combined if i == positions[0] else tuple(group)
                 for i, group in enumerate(groups) if i == positions[0] or i not in positions)


def _merge_homogeneous_state_groups(
    groups: Sequence[Sequence[str]],
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
) -> tuple[tuple[str, ...], ...]:
    """Merge adjacent source-local state nuclei without dropping identity."""

    state_kinds = {"state", "reaction", "constraint"}
    merged: list[list[str]] = []
    for group in groups:
        current = list(group)
        if not current:
            continue
        current_nuclei = [nucleus_index[item] for item in current]
        current_fields = {
            field for nucleus in current_nuclei for field in nucleus.source_fields
        }
        current_state_like = all(nucleus.kind in state_kinds for nucleus in current_nuclei)
        if merged:
            previous_nuclei = [nucleus_index[item] for item in merged[-1]]
            previous_fields = {
                field for nucleus in previous_nuclei for field in nucleus.source_fields
            }
            previous_state_like = all(
                nucleus.kind in state_kinds for nucleus in previous_nuclei
            )
            if (
                current_state_like
                and previous_state_like
                and len(current_fields) == 1
                and current_fields == previous_fields
            ):
                merged[-1].extend(current)
                continue
        merged.append(current)
    return tuple(tuple(group) for group in merged)


def _merge_source_local_relation_free_event_groups(
    groups: Sequence[Sequence[str]],
    relation_ids: Sequence[str],
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
) -> tuple[tuple[str, ...], ...]:
    """Keep adjacent source-local events in one neutral observation unit.

    Separate event-only groups otherwise realize through the same fallback
    predicate even though no required relation licenses a stronger semantic
    arc.  Co-locating the source-ordered anchors avoids repeated template
    lines while leaving their relation set empty and making no causal claim.
    """

    merged: list[list[str]] = []
    for group in groups:
        current = list(group)
        if not current:
            continue
        current_nuclei = [nucleus_index[item] for item in current]
        current_fields = {
            field for nucleus in current_nuclei for field in nucleus.source_fields
        }
        current_event_only = all(
            nucleus.kind == "event" for nucleus in current_nuclei
        )
        if merged:
            previous_nuclei = [nucleus_index[item] for item in merged[-1]]
            previous_fields = {
                field for nucleus in previous_nuclei for field in nucleus.source_fields
            }
            previous_event_only = all(
                nucleus.kind == "event" for nucleus in previous_nuclei
            )
            combined_ids = (*merged[-1], *current)
            if (
                current_event_only
                and previous_event_only
                and len(current_fields) == 1
                and current_fields == previous_fields
                and not _internal_relation_ids(
                    combined_ids,
                    relation_ids,
                    relation_index,
                )
            ):
                merged[-1].extend(current)
                continue
        merged.append(current)
    return tuple(tuple(group) for group in merged)


def _clause_structure_atoms(
    nucleus_ids: Sequence[str],
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
) -> tuple[str, ...]:
    attributes = {
        code
        for nucleus_id in nucleus_ids
        if nucleus_id in nucleus_index
        for code in nucleus_index[nucleus_id].semantic_frame.attribute_codes
    }
    atoms: list[str] = []
    if {
        "semantic_role:initial_condition",
        "semantic_role:embedded_turn",
    } <= attributes:
        atoms.extend(("surface_unit:complete_clause", "dependency:quotative_continuation"))
    return _dedupe(atoms)


def _self_denial_opposition_relation(
    plan: GroundedObservationPlan,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
) -> GroundedSemanticRelation | None:
    """Return a required, input-grounded relation that limits self-denial.

    A relation counts only when it joins a fact-boundary self-evaluation to a
    distinct required nucleus whose wording supplies refusal, positive/change
    direction, or a contrast.  This keeps the overlay source-bound and avoids
    turning mere adjacency into generic reassurance.
    """

    fact_ids = set(plan.response_plan.fact_boundary_nucleus_ids)
    required_relation_ids = set(plan.coverage_requirements.required_relation_ids)
    preference = {
        relation_type: index
        for index, relation_type in enumerate(_SELF_DENIAL_OPPOSITION_RELATION_PREFERENCE)
    }
    candidates: list[tuple[int, tuple[int, str], GroundedSemanticRelation]] = []
    for relation in relation_index.values():
        if relation.relation_id not in required_relation_ids:
            continue
        endpoints = (relation.from_nucleus_id, relation.to_nucleus_id)
        boundary_endpoints = [item for item in endpoints if item in fact_ids]
        other_endpoints = [item for item in endpoints if item not in fact_ids]
        if len(boundary_endpoints) != 1 or len(other_endpoints) != 1:
            continue
        other = nucleus_index.get(other_endpoints[0])
        if other is None:
            continue
        if relation.type == "continuation_or_refusal":
            qualifies = True
        elif relation.type in {"preserves_despite", "contrast"}:
            # The explicit contrast itself is the bounded evidence that the
            # record contains another direction; no positive personality or
            # outcome needs to be inferred from the second clause.
            qualifies = other.kind != "self_evaluation"
        elif relation.type == "shift_from_to":
            qualifies = bool(
                other.semantic_frame.modality == "refusal"
                or other.semantic_frame.polarity in {"positive", "mixed"}
                or other.kind in {"action", "change", "wish", "value"}
            )
        else:
            qualifies = False
        if not qualifies:
            continue
        candidates.append(
            (
                preference.get(relation.type, len(preference)),
                _span_number(relation.source_span_ids[0] if relation.source_span_ids else ""),
                relation,
            )
        )
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]))
    return candidates[0][2]


def _build_self_denial_lines(
    *,
    plan: GroundedObservationPlan,
    resolver: EvidenceSpanResolver,
    recovery_stage: RecoveryStage,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
) -> tuple[GroundedSentencePlanLine, ...]:
    lines: list[GroundedSentencePlanLine] = []
    sentence_number = 1
    claim_scope = _claim_scope(plan)

    follow_ids = tuple(
        item
        for item in plan.response_plan.human_follow_target_ids
        if item in nucleus_index
    )
    follow_role = (
        expected_human_follow_role(plan, follow_ids, nucleus_index)
        if follow_ids
        else ""
    )
    follow_delivery = classify_grounded_human_follow_delivery(
        safety_kind=plan.safety_policy.safety_kind,
        material_quality=plan.input_profile.material_quality,
        required_nucleus_count=len(plan.coverage_requirements.required_nucleus_ids),
        target_nuclei=tuple(nucleus_index[item] for item in follow_ids),
        relations=tuple(relation_index.values()),
        required_relation_ids=plan.coverage_requirements.required_relation_ids,
        fact_boundary_nucleus_ids=plan.response_plan.fact_boundary_nucleus_ids,
    )

    fact_ids = tuple(item for item in plan.response_plan.fact_boundary_nucleus_ids if item in nucleus_index)
    if fact_ids:
        lines.append(
            _make_line(
                sentence_number=sentence_number,
                line_role="fact_boundary",
                surface_function="render_fact_boundary",
                nucleus_ids=fact_ids,
                relation_ids=(),
                nucleus_index=nucleus_index,
                relation_index=relation_index,
                claim_scope=claim_scope,
                recovery_stage=recovery_stage,
                extra_atoms=("identity_claim_not_fact", "single_input_scope"),
            )
        )
        sentence_number += 1

    opposition = _self_denial_opposition_relation(
        plan,
        nucleus_index,
        relation_index,
    )
    covered_relation_ids: set[str] = set()
    if opposition is not None:
        lines.append(
            _make_line(
                sentence_number=sentence_number,
                line_role="limited_opposition",
                surface_function="render_limited_opposition",
                nucleus_ids=(opposition.from_nucleus_id, opposition.to_nucleus_id),
                relation_ids=(opposition.relation_id,),
                nucleus_index=nucleus_index,
                relation_index=relation_index,
                claim_scope=claim_scope,
                recovery_stage=recovery_stage,
                extra_atoms=(
                    "input_grounded_opposition",
                    "no_identity_acceptance",
                ),
            )
        )
        covered_relation_ids.add(opposition.relation_id)
        sentence_number += 1

    covered = {
        nucleus_id
        for line in lines
        for nucleus_id in line.binding.nucleus_ids
    }
    remaining = tuple(
        nucleus_id
        for nucleus_id in plan.coverage_requirements.required_nucleus_ids
        if nucleus_id in nucleus_index and nucleus_id not in covered
    )
    if remaining:
        lines.append(
            _make_line(
                sentence_number=sentence_number,
                line_role="supporting_observation",
                surface_function="observe_nuclei",
                nucleus_ids=remaining,
                relation_ids=(),
                nucleus_index=nucleus_index,
                relation_index=relation_index,
                claim_scope=claim_scope,
                recovery_stage=recovery_stage,
                extra_atoms=("soft_observation_ending",),
            )
        )
        sentence_number += 1

    for relation_id in plan.coverage_requirements.required_relation_ids:
        if relation_id in covered_relation_ids or relation_id not in relation_index:
            continue
        relation = relation_index[relation_id]
        lines.append(
            _make_line(
                sentence_number=sentence_number,
                line_role="relation_observation",
                surface_function="observe_relation",
                nucleus_ids=(relation.from_nucleus_id, relation.to_nucleus_id),
                relation_ids=(relation_id,),
                nucleus_index=nucleus_index,
                relation_index=relation_index,
                claim_scope=claim_scope,
                recovery_stage=recovery_stage,
                required=True,
                extra_atoms=("soft_relation_ending",),
            )
        )
        covered_relation_ids.add(relation_id)
        sentence_number += 1

    if (
        plan.coverage_requirements.human_follow_required
        and follow_ids
    ):
        reception_plan = _required_reception_plan(plan, follow_ids)
        reception_clause_plans = build_grounded_reception_clause_plans(
            reception_plan,
            recovery_stage, plan=plan, resolver=resolver,
        )
        reception_nucleus_ids = _dedupe(
            (
                *reception_plan.target_nucleus_ids,
                *reception_plan.support_nucleus_ids,
            )
        )
        if follow_delivery != "separate_distinct_contribution":
            raise GroundedSentenceSurfaceError(
                "mandatory_two_stage_follow_delivery_not_separate"
            )
        target_already_delivered = any(
            set(follow_ids).intersection(line.binding.nucleus_ids)
            for line in lines
        )
        lines.append(
            _make_line(
                sentence_number=sentence_number,
                line_role="human_follow",
                surface_function="render_human_follow",
                nucleus_ids=reception_nucleus_ids,
                relation_ids=(),
                nucleus_index=nucleus_index,
                relation_index=relation_index,
                claim_scope=claim_scope,
                recovery_stage=recovery_stage,
                reception_clause_plans=reception_clause_plans,
                extra_atoms=(
                    *_human_follow_atoms(
                        follow_role,
                        reception_plan,
                        recovery_stage,
                        target_already_delivered=target_already_delivered, plan=plan, resolver=resolver,
                    ),
                    "no_personality_guarantee",
                    "no_action_instruction",
                ),
            )
        )
    return tuple(lines)


def _build_regular_lines(
    *,
    plan: GroundedObservationPlan,
    resolver: EvidenceSpanResolver,
    recovery_stage: RecoveryStage,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
) -> tuple[GroundedSentencePlanLine, ...]:
    required_ids = tuple(
        item.nucleus_id
        for item in sorted(
            (nucleus_index[item] for item in plan.coverage_requirements.required_nucleus_ids if item in nucleus_index),
            key=_nucleus_order,
        )
    )
    should_ids = tuple(
        item.nucleus_id
        for item in sorted(
            (
                nucleus
                for nucleus in nucleus_index.values()
                if nucleus.retention == "should" and nucleus.nucleus_id not in required_ids
            ),
            key=_nucleus_order,
        )
    )
    optional_ids = tuple(
        item.nucleus_id
        for item in sorted(
            (
                nucleus
                for nucleus in nucleus_index.values()
                if nucleus.retention == "optional"
                and nucleus.nucleus_id not in required_ids
                and nucleus.nucleus_id not in should_ids
            ),
            key=_nucleus_order,
        )
    )
    if recovery_stage == "full":
        # The unreduced plan may carry one bounded supporting item, but not at
        # the expense of the public two-stage body's readability.  Once the
        # required semantic set is already large, adding a non-required item
        # recreates the ledger-style enumeration that this repair removes.
        selected_ids = _dedupe(
            [
                *required_ids,
                *(should_ids[:1] if len(required_ids) <= 5 else ()),
            ]
        )
        max_observation_groups = 3
    elif recovery_stage == "optional_removed":
        selected_ids = required_ids
        max_observation_groups = 3
    elif recovery_stage in {"integrated", "hedged"}:
        selected_ids = required_ids
        max_observation_groups = 2
    else:
        selected_ids = required_ids
        max_observation_groups = 1

    claim_scope = _claim_scope(plan)
    required_relation_ids = tuple(
        item for item in plan.coverage_requirements.required_relation_ids if item in relation_index
    )
    relation_candidates = required_relation_ids
    selected_ids = tuple(
        item.nucleus_id
        for item in sorted(
            (nucleus_index[item] for item in selected_ids if item in nucleus_index),
            key=_nucleus_source_order,
        )
    )

    lines: list[GroundedSentencePlanLine] = []
    covered_relations: set[str] = set()
    sentence_number = 1
    hedge_atoms = ("scope_hedge",) if recovery_stage == "hedged" else ()

    material_quality = plan.input_profile.material_quality
    follow_ids = tuple(item for item in plan.response_plan.human_follow_target_ids if item in nucleus_index)
    follow_role = expected_human_follow_role(plan, follow_ids, nucleus_index) if follow_ids else ""
    follow_delivery = classify_grounded_human_follow_delivery(
        safety_kind=plan.safety_policy.safety_kind,
        material_quality=plan.input_profile.material_quality,
        required_nucleus_count=len(plan.coverage_requirements.required_nucleus_ids),
        target_nuclei=tuple(nucleus_index[item] for item in follow_ids),
        relations=tuple(relation_index.values()),
        required_relation_ids=plan.coverage_requirements.required_relation_ids,
        fact_boundary_nucleus_ids=plan.response_plan.fact_boundary_nucleus_ids,
    )
    if (
        plan.coverage_requirements.human_follow_required
        and follow_ids
        and follow_delivery != "separate_distinct_contribution"
    ):
        raise GroundedSentenceSurfaceError(
            "mandatory_two_stage_follow_delivery_not_separate"
        )
    if material_quality in {"limited_grounding", "labels_only_limited"}:
        if _is_final_stage1_grounded_projection(plan):
            selected_ids = _directionally_order_group(
                selected_ids,
                required_relation_ids,
                nucleus_index,
                relation_index,
            )
        limited_groups = (selected_ids,)
        finite_cognition_ids: set[str] = set()
        if (
            material_quality == "limited_grounding"
            and _is_final_stage1_grounded_projection(plan)
            and len(selected_ids) > 1
        ):
            # A finite unknown owns its own sentence boundary. Leaving it in
            # the noun list makes its uncertainty appear to qualify adjacent
            # feelings or actions. Reuse the admitted single-clause surface
            # and its independent inverse, keeping all other source groups.
            groups: list[tuple[str, ...]] = []
            pending: list[str] = []
            for nucleus_id in selected_ids:
                single = _make_line(
                    sentence_number=sentence_number,
                    line_role="limited_scope",
                    surface_function="render_limited_scope",
                    nucleus_ids=(nucleus_id,),
                    relation_ids=(),
                    nucleus_index=nucleus_index,
                    relation_index=relation_index,
                    claim_scope=claim_scope,
                    recovery_stage=recovery_stage,
                )
                independent_denial = (
                    "lexical:source_denied_resolution" in nucleus_index[nucleus_id].semantic_frame.attribute_codes
                    and not any(nucleus_id in (relation_index[rid].from_nucleus_id, relation_index[rid].to_nucleus_id)
                                for rid in required_relation_ids))
                if ((not required_relation_ids or independent_denial)
                    and _source_bound_current_cognition(single.binding, nucleus_index, resolver)):
                    finite_cognition_ids.add(nucleus_id)
                    if pending:
                        groups.append(tuple(pending))
                        pending = []
                    groups.append((nucleus_id,))
                else:
                    pending.append(nucleus_id)
            if pending:
                groups.append(tuple(pending))
            # Keep an existing relation in one group. A split may isolate
            # only the independent finite clause, never its neighbours' link.
            if all(any({relation_index[rid].from_nucleus_id, relation_index[rid].to_nucleus_id} <= set(group)
                       for group in groups) for rid in required_relation_ids):
                limited_groups = tuple(groups)
            else:
                finite_cognition_ids.clear()
        material_scope_introduced = False
        for group in limited_groups:
            is_cognition = len(group) == 1 and group[0] in finite_cognition_ids
            additional_material = material_scope_introduced and not is_cognition
            lines.append(_make_line(
                sentence_number=sentence_number,
                line_role="limited_scope",
                surface_function="render_limited_scope",
                nucleus_ids=group,
                relation_ids=_internal_relation_ids(group, required_relation_ids, relation_index),
                nucleus_index=nucleus_index,
                relation_index=relation_index,
                claim_scope=claim_scope,
                recovery_stage=recovery_stage,
                extra_atoms=(
                    "no_event_completion",
                    "no_reason_completion",
                    "single_input_scope",
                    *(("limited_scope:additional_material",) if additional_material else ()),
                ),
            ))
            if not is_cognition:
                material_scope_introduced = True
            sentence_number += 1
        covered_relations.update(required_relation_ids)
    else:
        groups = _relation_aware_groups(
            selected_ids,
            relation_candidates,
            nucleus_index,
            relation_index,
            max_groups=max_observation_groups,
        )
        groups = _merge_parallel_contrast_groups(groups, relation_candidates, nucleus_index, relation_index)
        from emlis_ai_grounded_observation_plan import _thread_retained_reaction_groups, _source_explicit_original_feeling, _source_current_cognition, _source_self_appraisal, source_proven_performed_action_status
        if (FINAL_STAGE1_GROUNDED_PROJECTION_VERSION in plan.source_contracts
            and any(_source_explicit_original_feeling(n) or _source_current_cognition(n) or _source_self_appraisal(n)
                    or "lexical:source_nominal_past_feeling" in n.semantic_frame.attribute_codes
                    or (n.source_fields == ("memo_action",) and source_proven_performed_action_status(n))
                    for n in plan.nuclei)
            and _thread_retained_reaction_groups(plan.nuclei, plan.relations)):
            # Merge the already-proven parallel original contrasts before
            # applying the line budget, so an unrelated feeling and action
            # are not compressed into an invented common flow.
            source_groups = _relation_aware_groups(selected_ids, relation_candidates,
                nucleus_index, relation_index, max_groups=len(selected_ids))
            source_groups = _merge_parallel_contrast_groups(source_groups, relation_candidates,
                nucleus_index, relation_index)
            if len(source_groups) <= max_observation_groups:
                groups = source_groups
        if getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1":
            # Compose source components before the line budget can absorb an
            # independent feeling into an unrelated surviving event.
            source_groups = _relation_aware_groups(selected_ids, relation_candidates,
                nucleus_index, relation_index, max_groups=len(selected_ids))
            source_groups = _merge_parallel_contrast_groups(source_groups, relation_candidates,
                nucleus_index, relation_index)
            appraisal_groups = _merge_result_appraisal_groups(source_groups, relation_candidates,
                nucleus_index, relation_index, resolver)
            parallel_groups = _merge_parallel_contrast_groups(appraisal_groups, relation_candidates,
                nucleus_index, relation_index, bridge_detached_feelings=True)
            detached_groups = _merge_detached_feeling_groups(parallel_groups, nucleus_index, relation_index)
            separate_event_and_feeling = (
                any(len(group) == 1 and _independent_original_event(nucleus_index[group[0]], relation_index)
                    for group in detached_groups)
                and any(group and all(_detached_observation_time(nucleus_index[nid]) for nid in group)
                        for group in detached_groups))
            # The initial budget may have joined a bare event to an unrelated
            # replacement. Prefer the uncompressed source components when
            # contrast composition already makes them fit the same budget.
            if ((detached_groups != source_groups or separate_event_and_feeling)
                and len(detached_groups) <= max_observation_groups):
                groups = detached_groups
        groups = _merge_homogeneous_state_groups(groups, nucleus_index)
        groups = _merge_source_local_relation_free_event_groups(
            groups,
            relation_candidates,
            nucleus_index,
            relation_index,
        )
        # A proven nested denial must keep its own finite sentence. A noun
        # list would present the denied resolution as an ordinary change.
        # Split only that relation-free owner; retain every adjacent group
        # and all required relations under their existing observation lines.
        scoped_groups = []
        for group in groups:
            pending = []
            for nid in group:
                if ("lexical:source_denied_resolution" in nucleus_index[nid].semantic_frame.attribute_codes
                    and not any(nid in (r.from_nucleus_id, r.to_nucleus_id)
                                for rid, r in relation_index.items() if rid in required_relation_ids)):
                    if pending:
                        scoped_groups.append(tuple(pending))
                        pending = []
                    scoped_groups.append((nid,))
                else:
                    pending.append(nid)
            if pending:
                scoped_groups.append(tuple(pending))
        groups = tuple(scoped_groups)
        pair_ids = _retained_relief_observation_pair(plan, resolver)
        if pair_ids and recovery_stage == "full":
            separate = []
            for group in groups:
                if pair_ids < set(group):
                    parts = (tuple(nid for nid in group if nid in pair_ids),
                             tuple(nid for nid in group if nid not in pair_ids))
                    separate.extend(sorted(parts,
                        key=lambda part: _nucleus_source_order(nucleus_index[part[0]])))
                else:
                    separate.append(group)
            if len(separate) <= max_observation_groups:
                groups = tuple(separate)
        for group_index, group in enumerate(groups):
            internal_relations = _internal_relation_ids(group, relation_candidates, relation_index)
            covered_relations.update(internal_relations)
            lines.append(
                _make_line(
                    sentence_number=sentence_number,
                    line_role="primary_observation" if group_index == 0 else "supporting_observation",
                    surface_function=(
                        "observe_nuclei_with_relations"
                        if internal_relations
                        else "observe_nuclei"
                    ),
                    nucleus_ids=group,
                    relation_ids=internal_relations,
                    nucleus_index=nucleus_index,
                    relation_index=relation_index,
                    claim_scope=claim_scope,
                    recovery_stage=recovery_stage,
                    required=any(item in required_ids for item in group),
                    plan=plan,
                    resolver=resolver,
                    extra_atoms=(
                        "soft_observation_ending",
                        *_clause_structure_atoms(group, nucleus_index),
                        *hedge_atoms,
                    ),
                )
            )
            sentence_number += 1

        # Recovery may simplify relation wording, but a required relation must
        # still own a rendered line.  Merely attaching its ID to an unrelated
        # nucleus line would satisfy bookkeeping while losing the relation's
        # visible meaning.
        for relation_id in relation_candidates:
            if relation_id in covered_relations:
                continue
            relation = relation_index[relation_id]
            lines.append(
                _make_line(
                    sentence_number=sentence_number,
                    line_role="relation_observation",
                    surface_function="observe_relation",
                    nucleus_ids=(relation.from_nucleus_id, relation.to_nucleus_id),
                    relation_ids=(relation_id,),
                    nucleus_index=nucleus_index,
                    relation_index=relation_index,
                    claim_scope=claim_scope,
                    recovery_stage=recovery_stage,
                    required=relation_id in required_relation_ids,
                    plan=plan,
                    resolver=resolver,
                    extra_atoms=("soft_relation_ending", *hedge_atoms),
                )
            )
            covered_relations.add(relation_id)
            sentence_number += 1

    if plan.coverage_requirements.human_follow_required and follow_ids:
        reception_plan = _required_reception_plan(plan, follow_ids)
        reception_clause_plans = build_grounded_reception_clause_plans(
            reception_plan,
            recovery_stage, plan=plan, resolver=resolver,
        )
        reception_nucleus_ids = _dedupe(
            (
                *reception_plan.target_nucleus_ids,
                *reception_plan.support_nucleus_ids,
            )
        )
        target_already_delivered = any(
            set(follow_ids).intersection(line.binding.nucleus_ids)
            for line in lines
        )
        lines.append(
            _make_line(
                sentence_number=sentence_number,
                line_role="human_follow",
                surface_function="render_human_follow",
                nucleus_ids=reception_nucleus_ids,
                relation_ids=(),
                nucleus_index=nucleus_index,
                relation_index=relation_index,
                claim_scope=claim_scope,
                recovery_stage=recovery_stage,
                reception_clause_plans=reception_clause_plans,
                extra_atoms=(
                    *_human_follow_atoms(
                        follow_role,
                        reception_plan,
                        recovery_stage,
                        target_already_delivered=target_already_delivered, plan=plan, resolver=resolver,
                    ),
                    "no_personality_guarantee",
                    "no_action_instruction",
                ),
            )
        )
    return tuple(lines)


def _coverage_from_lines(
    lines: Sequence[GroundedSentencePlanLine],
    required_nucleus_ids: Sequence[str],
    required_relation_ids: Sequence[str],
    resolver: EvidenceSpanResolver,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    covered_nuclei = _dedupe(
        nucleus_id for line in lines for nucleus_id in line.binding.nucleus_ids
    )
    covered_relations = _dedupe(
        relation_id for line in lines for relation_id in line.binding.relation_ids
    )
    unresolved = _dedupe(
        span_id
        for line in lines
        for span_id in resolver.unresolved_ids(line.binding.evidence_span_ids)
    )
    return (
        tuple(item for item in required_nucleus_ids if item in covered_nuclei),
        tuple(item for item in required_relation_ids if item in covered_relations),
        unresolved,
    )


def _answer_limit_lines(plan, resolver, recovery_stage):
    """Bind processing limits without inventing user meaning or a new author."""
    boundaries = tuple(row for row in plan.unknown_boundaries
                       if row.dimension == "answer_interpretation_unresolved")
    if not boundaries:
        return ()
    if getattr(resolver, "source_contract", None) != "cocolon.cmee.emlis_thread.v1":
        raise GroundedSentenceSurfaceError("answer_limit_source_contract_invalid")
    lines = []
    for boundary in boundaries:
        if (boundary.affected_nucleus_ids or boundary.surface_policy != "do_not_claim"
            or not boundary.evidence_span_ids
            or len(set(boundary.evidence_span_ids)) != len(boundary.evidence_span_ids)
            or resolver.source_fields_for(boundary.evidence_span_ids) != ("answer_text_private",)):
            raise GroundedSentenceSurfaceError("answer_limit_evidence_invalid")
        lines.append(GroundedSentencePlanLine(GroundedSentenceBinding(
            "", "limited_scope", (), (), boundary.evidence_span_ids,
            "unresolved_answer_interpretation",
            ("source_anchor_quote", "surface_function:render_limited_scope",
             "line_role:limited_scope", f"recovery:{recovery_stage}",
             f"unknown_boundary:{boundary.unknown_id}"), False, True),
            "render_limited_scope"))
    return tuple(lines)


def build_grounded_sentence_plan(
    plan: GroundedObservationPlan,
    resolver: EvidenceSpanResolver,
    *,
    recovery_stage: RecoveryStage = "full",
) -> GroundedSentencePlan:
    """Build an isolated SentencePlan from the canonical plan only."""

    if recovery_stage not in GROUND_RECOVERY_STAGES:
        raise GroundedSentenceSurfaceError(f"unsupported_recovery_stage:{recovery_stage}")
    nucleus_index = {item.nucleus_id: item for item in plan.nuclei}
    relation_index = {item.relation_id: item for item in plan.relations}
    required_nucleus_ids = tuple(plan.coverage_requirements.required_nucleus_ids)
    required_relation_ids = tuple(plan.coverage_requirements.required_relation_ids)
    safety_kind = plan.safety_policy.safety_kind

    if safety_kind in _SEPARATE_SAFETY_KINDS:
        sentence_plan = GroundedSentencePlan(
            schema_version=GROUND_SENTENCE_PLAN_SCHEMA_VERSION,
            generation_path=GROUND_SURFACE_GENERATION_PATH,
            source_plan_schema_version=plan.schema_version,
            source_plan_generation_path=plan.generation_path,
            recovery_stage=recovery_stage,
            status="separate_safety_owner",
            lines=(),
            required_nucleus_ids=required_nucleus_ids,
            covered_required_nucleus_ids=(),
            required_relation_ids=required_relation_ids,
            covered_required_relation_ids=(),
            unresolved_evidence_span_ids=(),
            fact_boundary_covered=False,
            human_follow_covered=False,
            limited_opposition_covered=False,
            coverage_delegated_to_separate_safety_owner=True,
        )
    elif plan.input_profile.material_quality == "empty":
        sentence_plan = GroundedSentencePlan(
            schema_version=GROUND_SENTENCE_PLAN_SCHEMA_VERSION,
            generation_path=GROUND_SURFACE_GENERATION_PATH,
            source_plan_schema_version=plan.schema_version,
            source_plan_generation_path=plan.generation_path,
            recovery_stage=recovery_stage,
            status="unavailable",
            lines=(),
            required_nucleus_ids=required_nucleus_ids,
            covered_required_nucleus_ids=(),
            required_relation_ids=required_relation_ids,
            covered_required_relation_ids=(),
            unresolved_evidence_span_ids=(),
            fact_boundary_covered=not plan.coverage_requirements.fact_boundary_required,
            human_follow_covered=not plan.coverage_requirements.human_follow_required,
            limited_opposition_covered=False,
            coverage_delegated_to_separate_safety_owner=False,
        )
    else:
        lines = (
            _build_self_denial_lines(
                plan=plan,
                resolver=resolver,
                recovery_stage=recovery_stage,
                nucleus_index=nucleus_index,
                relation_index=relation_index,
            )
            if safety_kind == TRIAGE_SELF_DENIAL_SAFE_STATE_ANSWER
            else _build_regular_lines(
                plan=plan,
                resolver=resolver,
                recovery_stage=recovery_stage,
                nucleus_index=nucleus_index,
                relation_index=relation_index,
            )
        )
        limit_lines = _answer_limit_lines(plan, resolver, recovery_stage)
        if limit_lines:
            # Observation discloses only what was not admitted. Reception
            # continues to receive the unchanged, accepted meaning duties.
            lines = tuple(line for line in lines if line.binding.line_role != "human_follow") + limit_lines + tuple(
                line for line in lines if line.binding.line_role == "human_follow")
            lines = tuple(replace(line, binding=replace(line.binding,
                sentence_id=f"sentence:{i}")) for i, line in enumerate(lines, 1))
        covered_nuclei, covered_relations, unresolved = _coverage_from_lines(
            lines,
            required_nucleus_ids,
            required_relation_ids,
            resolver,
        )
        roles = {line.binding.line_role for line in lines}
        atoms = {
            atom
            for line in lines
            for atom in line.binding.functional_atom_ids
        }
        sentence_plan = GroundedSentencePlan(
            schema_version=GROUND_SENTENCE_PLAN_SCHEMA_VERSION,
            generation_path=GROUND_SURFACE_GENERATION_PATH,
            source_plan_schema_version=plan.schema_version,
            source_plan_generation_path=plan.generation_path,
            recovery_stage=recovery_stage,
            status="generated",
            lines=lines,
            required_nucleus_ids=required_nucleus_ids,
            covered_required_nucleus_ids=covered_nuclei,
            required_relation_ids=required_relation_ids,
            covered_required_relation_ids=covered_relations,
            unresolved_evidence_span_ids=unresolved,
            fact_boundary_covered=(
                not plan.coverage_requirements.fact_boundary_required
                or "fact_boundary" in roles
            ),
            human_follow_covered=(
                not plan.coverage_requirements.human_follow_required
                or "human_follow" in roles
            ),
            limited_opposition_covered=("limited_opposition" in roles),
            coverage_delegated_to_separate_safety_owner=False,
        )

    issues = validate_grounded_sentence_plan(sentence_plan, plan, resolver)
    if issues:
        raise GroundedSentenceSurfaceError("invalid_grounded_sentence_plan:" + ",".join(issues))
    return sentence_plan


def _clean_fragment(value: Any) -> str:
    text = _clean(value).translate(_FRAGMENT_DELETE_TRANSLATION)
    text = text.strip(" 、,。．.!！\t\n\r")
    text = _LEADING_CONNECTOR_RE.sub("", text)
    return text.strip()


def _quote(value: Any, *, preserve_source_punctuation: bool = False) -> str:
    text = _clean(value) if preserve_source_punctuation else _clean_fragment(value)
    return f"「{text}」" if text else ""


def _typed_source_fragment_for_nucleus(
    nucleus: GroundedSemanticNucleus,
    raw_text: Any,
) -> str | None:
    """Resolve one exact typed source slice without consulting CMEE owners."""

    attributes = tuple(nucleus.semantic_frame.attribute_codes)
    scalar_rows = tuple(
        code
        for code in attributes
        if code.startswith("source_fragment_scalar_range:")
    )
    source_rows = tuple(
        code
        for code in attributes
        if code.startswith("source_fragment_scalar_source:")
    )
    legacy_rows = tuple(
        code
        for code in attributes
        if code.startswith(("surface_scalar_range:", "surface_scalar_source:"))
    )
    marker_rows = tuple(
        code
        for code in attributes
        if code == "semantic_role:generic_relation_fragment"
    )
    if not marker_rows:
        if scalar_rows or source_rows or legacy_rows:
            raise GroundedSentenceSurfaceError(
                "typed_source_fragment_contract_invalid"
            )
        return None
    if (
        len(marker_rows) != 1
        or len(scalar_rows) != 1
        or source_rows
        != ("source_fragment_scalar_source:normalized_raw_text",)
        or legacy_rows
    ):
        raise GroundedSentenceSurfaceError(
            "typed_source_fragment_contract_invalid"
        )
    parts = scalar_rows[0].split(":")
    if len(parts) != 3:
        raise GroundedSentenceSurfaceError(
            "typed_source_fragment_contract_invalid"
        )
    try:
        start, end = int(parts[1]), int(parts[2])
    except ValueError:
        raise GroundedSentenceSurfaceError(
            "typed_source_fragment_contract_invalid"
        ) from None
    normalized = _clean(raw_text)
    if not (0 <= start < end <= len(normalized)):
        raise GroundedSentenceSurfaceError(
            "typed_source_fragment_contract_invalid"
        )
    fragment = normalized[start:end]
    if not fragment or fragment != fragment.strip():
        raise GroundedSentenceSurfaceError(
            "typed_source_fragment_contract_invalid"
        )
    return fragment


def _surface_fragment_for_nucleus(
    nucleus: GroundedSemanticNucleus,
    raw_text: Any,
) -> str:
    text = _clean(raw_text)
    attributes = set(nucleus.semantic_frame.attribute_codes)
    typed_fragment = _typed_source_fragment_for_nucleus(nucleus, text)
    if typed_fragment is not None:
        return typed_fragment
    if "lexical:preserve_source_predicate" in attributes:
        return text
    if len(text) > 40 and any(code.startswith("semantic_role:") for code in attributes):
        parts = re.split(r"(?:けれども?|だけど|けど|一方で|ただ)[、,\s]*", text)
        candidate = _clean(parts[-1]) if len(parts) > 1 else ""
        if len(candidate) >= 8:
            if "semantic_role:initial_condition" in attributes:
                initial = _clean(parts[0])
                if initial:
                    return f"{initial}一方、{candidate}"
            return candidate
    return text


def _quotes_for_nuclei(
    nucleus_ids: Sequence[str],
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    resolver: EvidenceSpanResolver,
) -> tuple[str, ...]:
    fragments: list[tuple[str, GroundedSemanticNucleus, str, str, int, int]] = []
    for nucleus_id in nucleus_ids:
        nucleus = nucleus_index.get(nucleus_id)
        if nucleus is None:
            continue
        for span_id in nucleus.source_span_ids:
            if not _EVIDENCE_ID_RE.fullmatch(span_id):
                continue
            span = resolver.resolve(span_id)
            fragments.append(
                (
                    span_id,
                    nucleus,
                    _clean(getattr(span, "raw_text", "")),
                    _clean(getattr(span, "source_field", "")),
                    int(getattr(span, "start_index", -1)),
                    int(getattr(span, "end_index", -1)),
                )
            )
    fragments.sort(key=lambda item: (item[3], item[4] if item[4] >= 0 else 10**9))
    # A proven standalone denied report must reach the observation quote
    # whole. Ledger retains this fullwidth ending and the strict source
    # anchor checks it; preserve the original character instead of changing
    # shared source spans or accepting a shortened anchor in the Gate.
    punctuation_preserved_sources = {
        (span_id, text) for span_id, nucleus, text, field, start, end in fragments
        if nucleus.source_span_ids == (span_id,)
        and nucleus.kind == "state"
        and nucleus.semantic_frame.predicate_kind == "state"
        and nucleus.semantic_frame.actor == "current_user"
        and nucleus.semantic_frame.polarity == "negative"
        and nucleus.semantic_frame.modality == "fact"
        and nucleus.semantic_frame.time_scope == "past"
        and "lexical:source_denied_past_thought_report" in nucleus.semantic_frame.attribute_codes
        and field in {"memo", "memo_action"} and 0 <= start < end
        and text.endswith("．") and text.count("．") == 1
        and text[:-1] == _clean_fragment(text)
    }
    units: list[tuple[SurfaceClauseUnit, str, int, int]] = []
    for span_id, nucleus, text, field, start, end in fragments:
        if not text:
            continue
        dependency_role: SurfaceDependencyRole = "standalone"
        if units and units[-1][1] == field:
            previous_unit, _previous_field, previous_start, previous_end = units[-1]
            interrogative = re.search(
                r"(?:何故|なぜ|どうして)$",
                _clean_fragment(previous_unit.surface_text),
            )
            continuation = re.match(
                r"^(?:と考えて(?:いた|しまって)|と思って|とか|という)",
                text,
            )
            source_adjacent = bool(
                previous_end < 0 or start < 0 or max(0, start - previous_end) <= 2
            )
            if source_adjacent and interrogative and continuation:
                dependency_role = "interrogative_quotative"
            elif source_adjacent and continuation:
                dependency_role = "predicate_continuation"
            elif source_adjacent and re.match(
                r"^(?:でも|だけど|けれど|けど|ただ|一方で?)",
                text,
            ):
                dependency_role = "connector_attached"
            if dependency_role != "standalone":
                previous_text = previous_unit.surface_text
                if dependency_role == "interrogative_quotative" and interrogative:
                    tail = interrogative.group(0)
                    previous_text = (
                        previous_text[: interrogative.start()]
                        + f"『{tail}』"
                    )
                combined = _clean_fragment(previous_text + text)
                units[-1] = (
                    SurfaceClauseUnit(
                        source_span_ids=(*previous_unit.source_span_ids, span_id),
                        dependency_role=dependency_role,
                        surface_text=combined,
                        surface_form="dependent_clause_group",
                        terminal_predicate_kind=nucleus.semantic_frame.predicate_kind,
                    ),
                    field,
                    previous_start,
                    end,
                )
                continue

        surface_text = _surface_fragment_for_nucleus(nucleus, text)
        attributes = set(nucleus.semantic_frame.attribute_codes)
        if "semantic_role:embedded_turn" in attributes:
            surface_form: SurfaceClauseForm = "quotative_clause"
        elif nucleus.semantic_frame.predicate_kind or nucleus.semantic_frame.modality != "fact":
            surface_form = "complete_clause"
        else:
            surface_form = "nominal_anchor"
        units.append(
            (
                SurfaceClauseUnit(
                    source_span_ids=(span_id,),
                    dependency_role="standalone",
                    surface_text=surface_text,
                    surface_form=surface_form,
                    terminal_predicate_kind=nucleus.semantic_frame.predicate_kind,
                ),
                field,
                start,
                end,
            )
        )
    return tuple(
        _dedupe(
            _quote(unit.surface_text, preserve_source_punctuation=(
                len(unit.source_span_ids) == 1
                and (unit.source_span_ids[0], unit.surface_text) in punctuation_preserved_sources
                and unit.dependency_role == "standalone"
            ))
            for unit, _field, _start, _end in units
        )
    )


def _join_quotes(
    quotes: Sequence[str],
    *,
    relation: Literal["past_feeling_contrast", "repeated_explicit_wording"] | None = None,
    prior_date: str | None = None,
) -> str:
    """Render either a plain list or the admitted relationship between two quotes."""
    values = [value for value in quotes if value]
    if relation is not None:
        if len(values) != 2:
            raise GroundedSentenceSurfaceError("quote_pair_missing")
        first, second = values
        if relation == "past_feeling_contrast" and prior_date is None:
            return f"{first}という経緯があった一方で、{second}という気持ちもあったのですね。"
        if relation == "repeated_explicit_wording" and prior_date and first == second:
            return (f"今回の{first}という言葉は、{prior_date}の記録の{second}にも重なります。"
                    "同じ言葉でも、今回の受け止めまで同じとは決めずに見ています。")
        raise GroundedSentenceSurfaceError("quote_relation_not_bound")
    if not values:
        return ""
    if len(values) == 1:
        return values[0]
    if len(values) == 2:
        return f"{values[0]}と{values[1]}"
    return "、".join(values[:-1]) + f"と{values[-1]}"


def _hedge_prefix(binding: GroundedSentenceBinding) -> str:
    return "今の入力だけを見ると、" if "scope_hedge" in binding.functional_atom_ids else ""


def _source_bound_current_cognition(
    binding: GroundedSentenceBinding,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    resolver: EvidenceSpanResolver,
) -> str:
    """Read the admitted single finite clause without adding a feeling or time."""

    if len(binding.nucleus_ids) != 1 or binding.relation_ids:
        return ""
    nucleus = nucleus_index[binding.nucleus_ids[0]]
    frame = nucleus.semantic_frame
    attributes = set(frame.attribute_codes)
    if (nucleus.kind == frame.predicate_kind == "uncertainty"
        and frame.actor == "current_user" and frame.modality == "uncertain"
        and frame.time_scope == "present" and nucleus.source_fields == ("memo",)
        and nucleus.grounding_kind == "explicit" and nucleus.retention == "required"
        and len(nucleus.source_span_ids) == 1 and binding.evidence_span_ids == nucleus.source_span_ids
        and {"lexical:preserve_source_predicate", "semantic_role:limiting_unknown"} <= attributes):
        from emlis_ai_grounded_observation_plan import _source_independent_decision_clause_parts
        span = resolver.resolve(nucleus.source_span_ids[0])
        clause = str(span.raw_text)
        proof = _source_independent_decision_clause_parts(clause)
        if (span.source_field == "memo" and proof is not None
            and "lexical:source_independent_decision_" + proof[0] in attributes
            and frame.polarity == ("neutral" if proof[0] == "choice" else "negative")):
            clause = re.sub(r"迷っています$", "迷っている", clause)
            return re.sub(r"決められません$", "決められない", clause)
    if (nucleus.kind == frame.predicate_kind == "change"
        and (frame.actor, frame.modality, frame.polarity, frame.time_scope)
            == ("current_user", "fact", "mixed", "current_input")
        and {"lexical:source_provisional_degree", "lexical:preserve_source_predicate"} <= attributes
        and nucleus.source_fields == ("memo",) and nucleus.grounding_kind == "explicit"
        and nucleus.retention == "required" and len(nucleus.source_span_ids) == 1
        and binding.evidence_span_ids == nucleus.source_span_ids):
        from emlis_ai_grounded_observation_plan import _source_provisional_degree_parts
        span = resolver.resolve(nucleus.source_span_ids[0])
        clause = str(span.raw_text)
        if span.source_field == "memo" and _source_provisional_degree_parts(clause) is not None:
            # Plain connective/attributive inflection keeps both present hosts.
            clause = re.sub(r"(気[がはも])します(?=けど|けれど)", r"\1する", clause)
            if "lexical:source_denied_resolution" in attributes:
                clause = re.sub(r"思えました$", "思えた", clause)
                clause = re.sub(r"思いました$", "思った", clause)
            return re.sub(r"ありません$|ないです$", "ない", clause)
    if (
        nucleus.kind == frame.predicate_kind == "uncertainty"
        and frame.actor == "current_user"
        and frame.modality == "uncertain" and frame.polarity == "negative"
        and frame.time_scope in {"present", "current_input"}
        and nucleus.grounding_kind == "explicit" and nucleus.retention == "required"
        and nucleus.source_fields in {("memo",), ("memo_action",)}
        and len(nucleus.source_span_ids) == 1
        and binding.evidence_span_ids == nucleus.source_span_ids
        and {"lexical:preserve_source_predicate", "semantic_role:limiting_unknown",
             "operator:uncertainty", "operator:negation"} <= attributes
        and not any(code.startswith(("source_fragment_", "surface_scalar_", "thread_time:"))
                    or code == "semantic_role:embedded_turn" for code in attributes)
    ):
        span = resolver.resolve(nucleus.source_span_ids[0])
        clause = str(span.raw_text).strip(" \u3000。．.")
        from emlis_ai_grounded_observation_plan import _source_feeling_reason_unknown_parts
        reason = (_source_feeling_reason_unknown_parts(clause)
                  if "lexical:source_feeling_reason_unknown" in attributes else None)
        if (span.source_field == nucleus.source_fields[0]
            and 0 <= span.start_index < span.end_index
            and (re.fullmatch(r"(?:(?:今|現在)(?:は|も))?(?:まだ)?(?:よく|はっきり)?(?:分からない|わからない)", clause)
                 or reason is not None
                 or "lexical:source_temporal_causal_unknown" in attributes
                 and re.fullmatch(r".*(?:今日|今|現在)の(?:理由|原因|きっかけ)が同じか(?:は|も)?"
                                  r"(?:まだ)?(?:よく|はっきり)?(?:分からない|わからない)", clause))):
            if reason is not None and reason['owner'] is not None:
                start, end = reason.span('owner')
                clause = clause[:start] + ("ご自身" if reason['owner'] == "自分" else "あなた") + clause[end:]
            return clause
    return ""


def _render_observation(
    binding: GroundedSentenceBinding,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    resolver: EvidenceSpanResolver,
    *,
    typed_semantic_duties: bool = False,
) -> str:
    quotes = _quotes_for_nuclei(binding.nucleus_ids, nucleus_index, resolver)
    joined = _join_quotes(quotes)
    if not joined:
        return ""
    prefix = _hedge_prefix(binding)
    if len(binding.nucleus_ids) > 1:
        from emlis_ai_grounded_observation_plan import _thread_withdrawn_result_appraisal
        appraisals = tuple(_thread_withdrawn_result_appraisal(nucleus_index[nid], ())
                           for nid in binding.nucleus_ids)
        if typed_semantic_duties and not binding.relation_ids and any(appraisals):
            if all(appraisals):
                operands = []
                for nid in binding.nucleus_ids:
                    source = _quotes_for_nuclei((nid,), nucleus_index, resolver)
                    if len(source) != 1:
                        raise GroundedSentenceSurfaceError("detached_appraisal_source_ambiguous")
                    operands.append(f"{_detached_observation_time(nucleus_index[nid])}の評価{source[0]}")
                return prefix + "と、".join(operands) + "が書かれています。"
            # Different source roles retain their own complete clauses. An
            # evaluation must not be recast as the other survivor's feeling.
            return "".join(_render_observation(replace(binding, nucleus_ids=(nid,),
                evidence_span_ids=nucleus_index[nid].source_span_ids), nucleus_index, resolver,
                typed_semantic_duties=True) for nid in binding.nucleus_ids)
        if (typed_semantic_duties and not binding.relation_ids
            and all("semantic_dependency:received_feeling_contrast_chain"
                    in nucleus_index[nid].semantic_frame.attribute_codes for nid in binding.nucleus_ids)):
            # Withdrawing the middle operand removes both source edges.
            # The two survivors are separate facts, never a new flow.
            return "".join(_render_observation(replace(binding, nucleus_ids=(nid,),
                evidence_span_ids=nucleus_index[nid].source_span_ids), nucleus_index, resolver,
                typed_semantic_duties=True) for nid in binding.nucleus_ids)
        detached_times = tuple(_detached_observation_time(nucleus_index[nid]) for nid in binding.nucleus_ids)
        if (getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"
            and not binding.relation_ids and all(detached_times)):
            # Resolve separately: a quote list may reorder fields or dedupe
            # equal words, which must not exchange these feelings' times.
            from emlis_ai_grounded_observation_plan import _thread_revised_original_reaction
            revised = tuple(_thread_revised_original_reaction(
                nucleus_index[nid], (), polarity=nucleus_index[nid].semantic_frame.polarity)
                for nid in binding.nucleus_ids)
            operands, clauses, quoted_sources = [], [], []
            for nid, when, revision in zip(binding.nucleus_ids, detached_times, revised, strict=True):
                source = _quotes_for_nuclei((nid,), nucleus_index, resolver)
                if len(source) != 1:
                    raise GroundedSentenceSurfaceError("detached_feeling_source_ambiguous")
                quoted_sources.append(source[0])
                operands.append(f"{when}の{source[0]}")
                separation = "それとは別に" if revision and clauses else ""
                clauses.append(f"{separation}{source[0]}と、当時の気持ちを言い直されています" if revision
                               else f"{when}の{source[0]}という気持ちが書かれています")
            if len(revised) == 2 and all(revised) and detached_times == ("その時", "その時"):
                # Share the correction frame, never the two source duties or
                # their distinct original occasions. Only exact equal quotes
                # can share one visible source, with explicit multiplicity.
                quoted = ("二つとも" + quoted_sources[0] if quoted_sources[0] == quoted_sources[1]
                          else "それぞれ" + "、".join(quoted_sources))
                return f"{prefix}当時の気持ちを、{quoted}と言い直されています。"
            if any(revised):
                return prefix + "、".join(clause.removesuffix("います") + "おり"
                    for clause in clauses[:-1]) + "、" + clauses[-1] + "。"
            return f"{prefix}{'と、'.join(operands)}という気持ちが書かれています。"
        atoms = set(binding.functional_atom_ids)
        if typed_semantic_duties and "observation_surface_role:state_arc" in atoms:
            from emlis_ai_grounded_observation_plan import is_grounded_positive_feeling
            feelings = tuple(nucleus_index[nid] for nid in binding.nucleus_ids)
            if (len(feelings) == len(quotes) == 2
                and all(is_grounded_positive_feeling(n)
                        and {"lexical:source_bounded_expression", "lexical:preserve_source_predicate"}
                            <= set(n.semantic_frame.attribute_codes) for n in feelings)
                and any({"lexical:source_received_past_feeling", "lexical:source_nominal_past_feeling"} & set(n.semantic_frame.attribute_codes)
                        for n in feelings)):
                # Their complete sources carry their own times. Co-presence
                # in one input cannot make a past feeling a single current state.
                return f"{prefix}{joined}という、それぞれの気持ちが書かれています。"
        if "observation_surface_role:evaluated_change_arc" in atoms:
            if len(quotes) >= 3:
                return (
                    f"{prefix}{quotes[0]}から{quotes[1]}へ見方が動き、"
                    f"その変化を{quotes[-1]}と捉えています。"
                )
            return f"{prefix}{joined}が、変化とその受け止め方としてつながっています。"
        if "observation_surface_role:change_direction_arc" in atoms:
            if len(quotes) >= 2:
                return f"{prefix}{quotes[0]}から{quotes[-1]}へ、これから保ちたい向きが動いています。"
            return f"{prefix}{joined}に、これから保ちたい向きが表れています。"
        if "observation_surface_role:action_change_arc" in atoms:
            if len(quotes) >= 2:
                return f"{prefix}{quotes[0]}という変化が、{quotes[-1]}という行動までつながっています。"
            return f"{prefix}{joined}が、考えだけでなく行動にも表れています。"
        if "observation_surface_role:retained_intention_with_unknown_arc" in atoms:
            return f"{prefix}{joined}が並び、保ちたい意図と、まだ分からない範囲の両方があります。"
        if "observation_surface_role:retained_intention_with_preparation_arc" in atoms:
            return f"{prefix}{joined}がつながり、先にした準備が、保ちたい意図を支えています。"
        if "observation_surface_role:retained_intention_arc" in atoms:
            return f"{prefix}{joined}が、これからも保ちたい一つの向きとしてつながっています。"
        if "observation_surface_role:current_change_arc" in atoms:
            return f"{prefix}{joined}が、今感じている変化としてつながっています。"
        if "observation_surface_role:state_arc" in atoms:
            return f"{prefix}{joined}が重なり、今は一つの状態として前に出ています。"
        if "observation_surface_role:coexisting_event_arc" in atoms:
            return f"{prefix}{joined}が、同じ入力に置かれた出来事として並んでいます。"
        return f"{prefix}{joined}が、同じ入力の中で一つの流れになっています。"
    nucleus = nucleus_index[binding.nucleus_ids[0]]
    from emlis_ai_grounded_observation_plan import (
        _thread_revised_original_reaction, _thread_withdrawn_result_appraisal,
    )
    if (getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"
        and not binding.relation_ids and len(quotes) == 1
        and _thread_withdrawn_result_appraisal(nucleus, ())):
        when = _result_appraisal_time_label(nucleus)
        return f"{prefix}{when}の評価として、{joined}と書かれています。"
    if (getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"
        and not binding.relation_ids and len(quotes) == 1
        and _thread_revised_original_reaction(nucleus, (), polarity=nucleus.semantic_frame.polarity)):
        return f"{prefix}{joined}と、当時の気持ちを言い直されています。"
    frame = nucleus.semantic_frame
    if (typed_semantic_duties
        and getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"
        and not binding.relation_ids and len(quotes) == 1
        and nucleus.source_fields in {("memo",), ("memo_action",)}
        and nucleus.kind == frame.predicate_kind == "state"
        and frame.actor == "current_user" and frame.modality == "fact"
        and frame.polarity == "positive" and frame.time_scope in {"past", "present"}
        and nucleus.retention == "required" and nucleus.grounding_kind == "explicit"
        and nucleus.allowed_claim_scope == "explicit_current_input"
        and {"semantic_role:appraisal_explicit_reason", "semantic_dependency:reasoned_result_appraisal"}
            <= set(frame.attribute_codes)):
        # Removing or revising the appraisal can detach its reason. The
        # remaining state is still the original fact, not a current feeling
        # or a newly inferred reason for the replacement appraisal.
        when = "当時" if frame.time_scope == "past" else "入力した時点"
        return f"{prefix}{when}の状態として、{joined}と書かれています。"
    if (getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"
        and not binding.relation_ids and _independent_original_event(nucleus, {})
        and {"semantic_role:contrast_before", "semantic_dependency:explicit_result_appraisal"}
            & set(nucleus.semantic_frame.attribute_codes)):
        return f"{prefix}{joined}という出来事がありました。"
    if ("thread_subject:withdrawn_source_event" in nucleus.semantic_frame.attribute_codes
        and nucleus.source_fields in {("memo",), ("memo_action",)}
        and nucleus.kind == "reaction" and nucleus.semantic_frame.time_scope == "past"):
        return f"{prefix}最初の記録からは、当時の{joined}という気持ちが読み取れます。"
    thread_times = {code for code in nucleus.semantic_frame.attribute_codes if code.startswith("thread_time:")}
    if thread_times:
        if len(thread_times) != 1:
            raise GroundedSentenceSurfaceError("thread_temporal_binding_ambiguous")
        when = ("回答した時点" if "thread_time:answer_time" in thread_times else
                "先の回答時点" if "thread_time:prior_answer_time" in thread_times else "その時")
        from emlis_ai_grounded_observation_plan import is_grounded_current_answer_uncertainty
        if (getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"
            and not binding.relation_ids and len(quotes) == 1
            and "thread_subject:withdrawn_source_event" in nucleus.semantic_frame.attribute_codes
            and is_grounded_current_answer_uncertainty(nucleus)):
            # This is the retained answer's epistemic state, independent of
            # the remaining feelings. Do not give both the same state close.
            return f"{prefix}{when}では、{joined}と書かれています。"
        noun = "気持ち" if nucleus.semantic_frame.modality == "feeling" else "こと"
        if (getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"
            and not binding.relation_ids and len(quotes) == 1
            and nucleus.source_fields == ("answer_text_private",)
            and "thread_subject:withdrawn_source_event" in nucleus.semantic_frame.attribute_codes
            and _detached_observation_time(nucleus) is not None):
            return f"{prefix}先の回答には、{when}の気持ちが{joined}と書かれています。"
        return f"{prefix}{when}の{noun}として、{joined}が見えます。"
    if typed_semantic_duties:
        cognition = _source_bound_current_cognition(binding, nucleus_index, resolver)
        if cognition:
            return f"{prefix}{cognition}のですね。"
        typed_endpoint = _final_stage1_typed_relation_endpoint(
            binding.nucleus_ids[0],
            nucleus_index,
            resolver,
        )
        if typed_endpoint and typed_endpoint != joined:
            return f"{prefix}今の入力には、{typed_endpoint}があります。"
    if (typed_semantic_duties
        and {"lexical:source_received_past_feeling", "lexical:source_nominal_past_feeling",
             "lexical:source_finite_feeling", "lexical:source_finite_contrast_feeling"}
            & set(nucleus.semantic_frame.attribute_codes)):
        return f"{prefix}{joined}という気持ちが書かれています。"
    if (typed_semantic_duties
        and "lexical:source_self_appraisal" in nucleus.semantic_frame.attribute_codes):
        return f"{prefix}{joined}という自分への見方が書かれています。"
    if "lexical:preserve_source_predicate" in nucleus.semantic_frame.attribute_codes:
        return f"{prefix}今は、{joined}という感覚が前に出ています。"
    if all(field in {"emotion_details", "emotions", "category"} for field in nucleus.source_fields):
        return f"{prefix}選択した項目からは、{joined}が今の状態に関わっています。"
    if nucleus.kind == "action":
        return f"{prefix}{joined}という行動に移しています。"
    if nucleus.kind == "wish":
        return f"{prefix}{joined}という方向を望んでいます。"
    if nucleus.kind == "self_evaluation":
        return f"{prefix}今は、{joined}と自分を見ている状態です。"
    if nucleus.kind == "change":
        return f"{prefix}{joined}という変化を、自分でも感じています。"
    if nucleus.kind in {"reaction", "state", "constraint"}:
        return f"{prefix}今は、{joined}という感覚や状態が前に出ています。"
    if any("semantic_dependency:explicit_result_appraisal" in row.semantic_frame.attribute_codes
           for row in nucleus_index.values()):
        return f"{prefix}{joined}という出来事もありました。"
    return f"{prefix}今回の中心には、{joined}があります。"


def _relation_fragment(
    relation: GroundedSemanticRelation,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    resolver: EvidenceSpanResolver,
) -> str:
    left = _join_quotes(_quotes_for_nuclei((relation.from_nucleus_id,), nucleus_index, resolver))
    right = _join_quotes(_quotes_for_nuclei((relation.to_nucleus_id,), nucleus_index, resolver))
    if not left or not right:
        return ""
    label = _RELATION_LABELS.get(relation.type, "入力内のつながり")
    if relation.type == "shift_from_to":
        return f"{left}から{right}への{label}"
    if relation.type == "temporal_before_after":
        return f"{left}と{right}の{label}"
    if relation.type in {"contrast", "preserves_despite", "coexistence", "wish_and_constraint"}:
        return f"{left}と{right}の間にある{label}"
    if relation.type == "action_supports_change":
        return f"{left}と{right}の間にある{label}"
    if relation.type == "continuation_or_refusal":
        return f"{left}に対して置かれた{right}という{label}"
    if relation.type == "uncertain_connection":
        return f"{left}と{right}の順序上のつながり"
    return f"{left}と{right}の{label}"


def _join_relation_fragments(fragments: Sequence[str]) -> str:
    values = [item for item in fragments if item]
    if not values:
        return ""
    if len(values) == 1:
        return values[0]
    if len(values) == 2:
        return f"{values[0]}と{values[1]}"
    return "、".join(values[:-1]) + f"、そして{values[-1]}"


def _render_extra_context(
    extra_ids: Sequence[str],
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    resolver: EvidenceSpanResolver,
    relations: Sequence[GroundedSemanticRelation] = (),
) -> str:
    from emlis_ai_grounded_observation_plan import is_grounded_current_answer_uncertainty
    states = tuple(nid for nid in extra_ids if nid in nucleus_index
        and getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"
        and "thread_subject:withdrawn_source_event" in nucleus_index[nid].semantic_frame.attribute_codes
        and is_grounded_current_answer_uncertainty(nucleus_index[nid]))
    if states:
        # These answers no longer belong to an event. Keep each full state
        # and its own answer time, without making it another event's background.
        remaining = tuple(nid for nid in extra_ids if nid not in states)
        parts = [_render_extra_context(remaining, nucleus_index, resolver, relations)]
        for nid in states:
            nucleus = nucleus_index[nid]
            when = ("先の回答時点" if "thread_time:prior_answer_time" in nucleus.semantic_frame.attribute_codes
                    else "回答した時点")
            quotes = _quotes_for_nuclei((nid,), nucleus_index, resolver)
            if len(quotes) != 1:
                raise GroundedSentenceSurfaceError("detached_answer_state_source_ambiguous")
            parts.append(f"また、{when}では、{quotes[0]}と書かれています。")
        return "".join(parts)
    detached = tuple(nid for nid in extra_ids if nid in nucleus_index
        and _detached_observation_time(nucleus_index[nid]) is not None
        and nucleus_index[nid].source_fields in {("memo",), ("memo_action",), ("answer_text_private",)}
        and nucleus_index[nid].kind == "reaction"
        and (nucleus_index[nid].semantic_frame.time_scope == "past"
             or nucleus_index[nid].source_fields == ("answer_text_private",)))
    if detached:
        # An independent reaction does not become background for another
        # event when the user has withdrawn its former subject relation.
        from emlis_ai_grounded_observation_plan import _thread_revised_original_reaction
        parts = []
        for nid in detached:
            nucleus = nucleus_index[nid]
            times = {c for c in nucleus.semantic_frame.attribute_codes if c.startswith("thread_time:")}
            when = ("回答した時点" if times == {"thread_time:answer_time"} else
                    "先の回答時点" if times == {"thread_time:prior_answer_time"} else "その時")
            if nucleus.source_fields == ("answer_text_private",) and times not in (
                {"thread_time:original_occasion"}, {"thread_time:answer_time"}, {"thread_time:prior_answer_time"}):
                raise GroundedSentenceSurfaceError("thread_temporal_binding_ambiguous")
            quoted = _join_quotes(_quotes_for_nuclei((nid,), nucleus_index, resolver))
            if (getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"
                    and _thread_revised_original_reaction(
                        nucleus, (), polarity=nucleus.semantic_frame.polarity)):
                # extra_ids exclude every relation endpoint in this binding.
                parts.append(f"訂正の回答では、当時の気持ちを{quoted}と言い直されています。")
            elif nucleus.source_fields == ("answer_text_private",):
                parts.append(f"先の回答には、{when}の気持ちが{quoted}と書かれています。")
            else:
                parts.append(f"最初の記録からは、当時の{quoted}という気持ちが読み取れます。")
        remaining = tuple(nid for nid in extra_ids if nid not in detached)
        return "".join(parts) + _render_extra_context(remaining, nucleus_index, resolver, relations)
    from emlis_ai_grounded_human_reception import source_grounded_original_record_feeling
    original_feelings = tuple(nid for nid in extra_ids if nid in nucleus_index
        and source_grounded_original_record_feeling(nucleus_index[nid], relations, resolver))
    if original_feelings:
        parts = [f"最初の記録には、{_join_quotes(_quotes_for_nuclei((nid,), nucleus_index, resolver))}"
                 "という当時の気持ちも書かれています。" for nid in original_feelings]
        remaining = tuple(nid for nid in extra_ids if nid not in original_feelings)
        return "".join(parts) + _render_extra_context(remaining, nucleus_index, resolver, relations)
    # Field-independent feelings are separate source duties, not an
    # inferred background or an action supporting the adjacent event.
    from emlis_ai_grounded_observation_plan import _source_finite_original_feeling
    finite_feelings = tuple(nid for nid in extra_ids if nid in nucleus_index
                            and _source_finite_original_feeling(nucleus_index[nid]))
    if finite_feelings:
        quoted = _join_quotes(_quotes_for_nuclei(finite_feelings, nucleus_index, resolver))
        remaining = tuple(nid for nid in extra_ids if nid not in finite_feelings)
        return f"また、{quoted}という気持ちも書かれています。" + _render_extra_context(
            remaining, nucleus_index, resolver, relations,
        )
    extras = _join_quotes(_quotes_for_nuclei(extra_ids, nucleus_index, resolver))
    if not extras:
        return ""
    nuclei = tuple(nucleus_index[item] for item in extra_ids if item in nucleus_index)
    kinds = {item.kind for item in nuclei}
    attributes = {
        code
        for item in nuclei
        for code in item.semantic_frame.attribute_codes
    }
    if "action" in kinds or "operator:action" in attributes:
        return f"その流れを支える動きとして、{extras}もあります。"
    if "wish" in kinds or "semantic_role:retained_intention" in attributes:
        return f"その先には、{extras}という保ちたい方向もあります。"
    if "self_evaluation" in kinds:
        return f"一方で、{extras}という自分への見方も重なっています。"
    if kinds.intersection({"state", "reaction", "constraint"}):
        return f"その背景には、{extras}という状態も重なっています。"
    if "change" in kinds or "semantic_role:current_change" in attributes:
        return f"その途中には、{extras}という変化もあります。"
    if "event" in kinds:
        if any(item.semantic_frame.polarity == "negative" for item in nuclei):
            return f"その出発点には、{extras}という止まりや負荷もあります。"
        return f"その出発点には、{extras}という出来事があります。"
    return f"その前提には、{extras}という内容もあります。"


def _thread_intervening_event_ids(binding, nucleus_index, relation_index, resolver):
    if getattr(resolver, "source_contract", None) != "cocolon.cmee.emlis_thread.v1":
        return ()
    relations = tuple(relation_index[r] for r in binding.relation_ids)
    if not relations or any(r.type not in {"contrast", "evaluation_about_event"} for r in relations):
        return ()
    contrasts = tuple(_nucleus_source_order(nucleus_index[r.from_nucleus_id])
        for r in relations if relation_surface_role(r, nucleus_index) == "coexisting_contrast")
    if len(contrasts) < 2:
        return ()
    return tuple(nid for nid in binding.nucleus_ids
        if _independent_original_event(nucleus_index[nid], relation_index)
        and min(contrasts) < _nucleus_source_order(nucleus_index[nid]) < max(contrasts))


def _render_observation_with_relations(
    binding: GroundedSentenceBinding,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
    resolver: EvidenceSpanResolver,
    *,
    typed_semantic_duties: bool = False,
    record_prefixes: Mapping[str, str] | None = None,
    neutral_received_contrast_ids: frozenset[str] = frozenset(),
    joined_unfinished_appraisal_ids: frozenset[str] = frozenset(),
) -> str:
    quotes = _quotes_for_nuclei(binding.nucleus_ids, nucleus_index, resolver)
    joined = _join_quotes(quotes)
    if not joined:
        return ""
    if not binding.relation_ids:
        return _render_observation(
            binding,
            nucleus_index,
            resolver,
            typed_semantic_duties=typed_semantic_duties,
        )
    relation_text = _render_relation(
        binding,
        nucleus_index,
        relation_index,
        resolver,
        neutral_received_contrast_ids=neutral_received_contrast_ids,
        joined_unfinished_appraisal_ids=joined_unfinished_appraisal_ids,
        typed_semantic_duties=typed_semantic_duties,
        record_prefixes=record_prefixes,
    )
    endpoint_ids = {
        nucleus_id
        for relation_id in binding.relation_ids
        if relation_id in relation_index
        for nucleus_id in (
            relation_index[relation_id].from_nucleus_id,
            relation_index[relation_id].to_nucleus_id,
        )
    }
    inline_events = _thread_intervening_event_ids(binding, nucleus_index, relation_index, resolver)
    extra_ids = tuple(item for item in binding.nucleus_ids
                      if item not in endpoint_ids and item not in inline_events)
    relations = tuple(relation_index[rid] for rid in binding.relation_ids)
    event_ids = {r.from_nucleus_id for r in relations}
    if (extra_ids and getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"
        and len(event_ids) == 1
        and all(r.type in {"contrast", "evaluation_about_event"} for r in relations)
        and all(_independent_original_event(nucleus_index[nid], relation_index)
                and _nucleus_source_order(nucleus_index[nid]) >
                    _nucleus_source_order(nucleus_index[next(iter(event_ids))]) for nid in extra_ids)):
        # Budget compression does not make a later independent fact the
        # starting point, cause or target of this component's answer.
        facts = []
        for nid in sorted(extra_ids, key=lambda item: _nucleus_source_order(nucleus_index[item])):
            anchors = _quotes_for_nuclei((nid,), nucleus_index, resolver)
            if len(anchors) != 1:
                raise GroundedSentenceSurfaceError("independent_event_source_ambiguous")
            facts.append(f"{anchors[0]}という出来事がありました。")
        return " ".join((relation_text, *facts))
    extra_context = _render_extra_context(extra_ids, nucleus_index, resolver, tuple(relation_index.values()))
    if extra_context:
        return f"{relation_text}{extra_context}"
    return relation_text


def _thread_contrast_answer_groups(binding, nucleus_index, relation_index, resolver):
    """Compose only one unambiguous original event/reaction/answer per sentence."""
    if (getattr(resolver, "source_contract", None) != "cocolon.cmee.emlis_thread.v1"
            or _hedge_prefix(binding)):
        return (), frozenset()
    relations = tuple(relation_index[r] for r in binding.relation_ids if r in relation_index)
    endpoints = {key: _final_stage1_typed_relation_endpoint(key, nucleus_index, resolver)
                 for key in nucleus_index}
    # Check ambiguity before semantic-kind suffixes are attached as well.
    # Punctuation and leading connectors cannot distinguish an antecedent.
    def anchor(value):
        value = re.sub(r"[\s\u3000、。,.!！?？「」『』（）()・:：;；'’\"]", "", value).lower()
        while True:
            stripped = re.sub(r"^(?:とそれから|そして|それでも|けれど|だけど|でも|で)", "", value)
            if stripped == value:
                return value
            value = stripped
    source_anchors = {key: tuple(anchor(q) for q in _quotes_for_nuclei((key,), nucleus_index, resolver))
                      for key in nucleus_index}
    sentences, consumed = [], set()
    for contrast in relations:
        if relation_surface_role(contrast, nucleus_index) != "coexisting_contrast":
            continue
        event = nucleus_index[contrast.from_nucleus_id]
        reaction = nucleus_index[contrast.to_nucleus_id]
        if (event.kind != "event" or reaction.kind != "reaction"
                or event.source_fields not in {("memo",), ("memo_action",)}
                or reaction.source_fields not in {("memo",), ("memo_action",)}):
            continue
        if all("semantic_dependency:received_feeling_contrast_chain" in n.semantic_frame.attribute_codes
               for n in (event, reaction)):
            inner = tuple(r for r in relations if r.type == "contrast"
                and r.from_nucleus_id == reaction.nucleus_id
                and r.grounding_kind == "user_stated_relation"
                and "source_received_chain_slot:second" in nucleus_index[r.to_nucleus_id].semantic_frame.attribute_codes)
            if len(inner) == 1 and contrast.grounding_kind == "user_stated_relation":
                second = nucleus_index[inner[0].to_nucleus_id]
                from emlis_ai_grounded_human_reception import final_reception_source_anchor_text
                event_text, first_text, second_text = (final_reception_source_anchor_text(n.nucleus_id, nucleus_index, resolver)
                                                      for n in (event, reaction, second))
                source = str(resolver.resolve(event.source_span_ids[0]).raw_text or '').strip(' \u3000、,。．.')
                joined = re.fullmatch(re.escape(event_text) + r'(?P<outer>のに|けれども|けれど|けど)[、, ]*'
                    + re.escape(first_text) + r'(?P<inner>けれども|けれど|けど)[、, ]*' + re.escape(second_text), source)
                if (joined is not None and event.source_span_ids == reaction.source_span_ids == second.source_span_ids
                    and len({event_text, first_text, second_text}) == 3):
                    sentences.append((contrast.relation_id,
                        f'「{event_text}」{joined["outer"]}「{first_text}」{joined["inner"]}「{second_text}」とあります。'))
                    consumed.update((contrast.relation_id, inner[0].relation_id))
                    continue
        about = tuple(r for r in relation_index.values() if r.type == "evaluation_about_event"
                      and r.from_nucleus_id == event.nucleus_id)
        contrasts = tuple(r for r in relation_index.values() if r.type == "contrast"
                          and r.from_nucleus_id == event.nucleus_id)
        if (len(about) != 1 or len(contrasts) != 1
                or about[0].relation_id not in binding.relation_ids):
            continue
        answer = nucleus_index[about[0].to_nucleus_id]
        times = {c.split(":", 1)[1] for c in answer.semantic_frame.attribute_codes
                 if c.startswith("thread_time:")}
        when = {frozenset({"original_occasion"}): "その時",
                frozenset({"answer_time"}): "回答した時点",
                frozenset({"prior_answer_time"}): "先の回答時点"}.get(frozenset(times))
        if when is None or answer.source_fields != ("answer_text_private",):
            continue
        parts = tuple(endpoints[n.nucleus_id] for n in (event, reaction, answer))
        if any(not re.fullmatch(r"「[^「」『』\n]+」", part)
               or tuple(endpoints.values()).count(part) != 1 for part in parts):
            continue
        if any(sum(anchor(part) in values for values in source_anchors.values()) != 1 for part in parts):
            continue
        left, right, received = parts
        answer_time = when + ("は" if when == "その時" else "では")
        sentences.append((contrast.relation_id,
                          f"{left}のに{right}、{answer_time}{received}とあります。"))
        consumed.update((contrast.relation_id, about[0].relation_id))
    return tuple(sentences), frozenset(consumed)


def _shared_observation_change_relation(
    binding: GroundedSentenceBinding,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
    resolver: EvidenceSpanResolver,
) -> str | None:
    """Reuse one explicitly named change, not its whole source clause.

    The selected contrast first names the change and the remaining feeling.
    Its immediately following action -> change relation can then refer to that
    same change. This does not drop either endpoint, change the relation order,
    or borrow an antecedent from another line, answer, or possible change.
    """
    if _hedge_prefix(binding) or len(binding.relation_ids) != 2:
        return None
    rows = tuple(relation_index.get(rid) for rid in binding.relation_ids)
    contrast, support = rows
    if (contrast is None or support is None
        or (contrast.type, support.type) != ("contrast", "action_supports_change")
        or contrast.from_nucleus_id != support.to_nucleus_id
        or len({support.from_nucleus_id, support.to_nucleus_id, contrast.to_nucleus_id}) != 3
        or any(r.grounding_kind != "user_stated_relation" for r in rows)):
        return None
    nuclei = tuple(nucleus_index.get(nid) for nid in
        (support.from_nucleus_id, support.to_nucleus_id, contrast.to_nucleus_id))
    if any(n is None for n in nuclei):
        return None
    action, change, feeling = nuclei
    if (not _final_action_is_performed(action)
        or action.semantic_frame.time_scope != "past"
        or change.kind != "change" or change.semantic_frame.time_scope != "past"
        or change.semantic_frame.modality not in {"fact", "feeling"}
        or feeling.kind not in {"reaction", "state"}
        or _final_action_is_performed(feeling) or _final_action_is_future_intention(feeling)
        or action.source_span_ids != change.source_span_ids
        or any(n.grounding_kind != "explicit" or n.source_fields != ("memo",)
            or len(n.source_span_ids) != 1 or n.semantic_frame.actor != "current_user"
            or any(c.startswith("thread_time:") for c in n.semantic_frame.attribute_codes)
            for n in nuclei)):
        return None
    quotes = tuple(_join_quotes(_quotes_for_nuclei((n.nucleus_id,), nucleus_index, resolver))
                   for n in nuclei)
    if (tuple(_final_stage1_typed_relation_endpoint(n.nucleus_id, nucleus_index, resolver)
              for n in nuclei) != (quotes[0] + "という行動", quotes[1] + "という変化", quotes[2])
        or any(not re.fullmatch(r"「[^「」]+」", value) for value in quotes)
        or any(re.search(r"[「」『』“”‘’\"?？!！;；…‥\n]",
                         str(resolver.resolve(n.source_span_ids[0]).raw_text or "")) for n in nuclei)
        or any(a[1:-1] in b[1:-1] for i, a in enumerate(quotes)
               for j, b in enumerate(quotes) if i != j)):
        return None
    return support.relation_id


def _render_relation(
    binding: GroundedSentenceBinding,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
    resolver: EvidenceSpanResolver,
    *,
    typed_semantic_duties: bool = False,
    record_prefixes: Mapping[str, str] | None = None,
    neutral_received_contrast_ids: frozenset[str] = frozenset(),
    joined_unfinished_appraisal_ids: frozenset[str] = frozenset(),
) -> str:
    if not binding.relation_ids:
        return _render_observation(
            binding,
            nucleus_index,
            resolver,
            typed_semantic_duties=typed_semantic_duties,
        )
    if (typed_semantic_duties and not _hedge_prefix(binding)
        and getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"):
        # A person's reason and appraisal target meet at one evaluation.
        # Realize that complete configuration once, rather than rendering
        # each edge as a separate claim that repeats the evaluation.
        groups = []
        for rid in binding.relation_ids:
            relation = relation_index[rid]
            reason = source_owned_result_appraisal_reason(relation,
                tuple(nucleus_index.values()), tuple(relation_index.values()))
            if reason is not None:
                groups.append((reason, nucleus_index[relation.from_nucleus_id],
                               nucleus_index[relation.to_nucleus_id]))
        duplicate = source_owned_duplicate_reason_appraisals(
            tuple(nucleus_index.values()), tuple(relation_index.values()), resolver)
        if (len(groups) in {1, 2}
            and set(binding.nucleus_ids) == {n.nucleus_id for g in groups for n in g}
            and len(binding.relation_ids) == 2 * len(groups)
            and (len(groups) == 1 or tuple(groups) == duplicate or tuple(reversed(groups)) == duplicate)):
            span = resolver.resolve(groups[0][0].source_span_ids[0])
            occurrences = tuple(s for s in resolver.resolve_many(resolver.span_ids)
                if s.source_field == span.source_field and s.raw_text == span.raw_text)
            # Old checkpoint plans may retain only one of two equal source
            # occurrences, or predate the proof of duplicate ownership.
            # Keep their established surface; do not infer new equivalence.
            if len(occurrences) == 1 or len(groups) == 2 and duplicate:
                values = tuple(_quotes_for_nuclei((n.nucleus_id,), nucleus_index, resolver)
                               for n in groups[0])
                if all(len(v) == 1 and re.fullmatch(r"「[^「」『』\n]+」", v[0]) for v in values):
                    reason, event, evaluation = (v[0] for v in values)
                    return f"{reason}を理由に、{event}という出来事への評価は{evaluation}とあります。"
    repeated = (_repeated_reason_appraisal_relations(binding.nucleus_ids, binding.relation_ids,
        nucleus_index, relation_index, resolver) if typed_semantic_duties and not _hedge_prefix(binding) else ())
    if repeated:
        # Keep all six nuclei/four relations on the outward sentence binding.
        # Only the authoring call shares the established two-relation grammar;
        # the body reader still independently checks every original relation.
        owned = {nid for rid in repeated for nid in (
            relation_index[rid].from_nucleus_id, relation_index[rid].to_nucleus_id)}
        return _render_relation(replace(binding, relation_ids=repeated,
            nucleus_ids=tuple(nid for nid in binding.nucleus_ids if nid in owned)),
            nucleus_index, relation_index, resolver, typed_semantic_duties=typed_semantic_duties,
            record_prefixes=record_prefixes)
    appraisal_rows = tuple(relation_index[r] for r in binding.relation_ids)
    if (typed_semantic_duties and len(appraisal_rows) > 1 and not _hedge_prefix(binding)
        and all(source_owned_result_appraisal(r, tuple(nucleus_index.values())) for r in appraisal_rows)
        and set(binding.nucleus_ids) == {nid for r in appraisal_rows for nid in (
            r.from_nucleus_id, r.to_nucleus_id)}):
        operands = []
        for relation in sorted(appraisal_rows, key=lambda r: _nucleus_source_order(nucleus_index[r.from_nucleus_id])):
            left, right = (_quotes_for_nuclei((nid,), nucleus_index, resolver)
                           for nid in (relation.from_nucleus_id, relation.to_nucleus_id))
            if len(left) != 1 or len(right) != 1:
                raise GroundedSentenceSurfaceError("appraisal_pair_source_ambiguous")
            evaluation = nucleus_index[relation.to_nucleus_id]
            when = _result_appraisal_time_label(evaluation)
            operands.append(f"{left[0]}という出来事に対する{when}の評価は{right[0]}")
        return "、また".join(operands) + "と書かれています。"
    groups, consumed = _thread_contrast_answer_groups(
        binding, nucleus_index, relation_index, resolver)
    grouped_by_relation = dict(groups)
    if (typed_semantic_duties and not _hedge_prefix(binding)
        and getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"
        and len(binding.nucleus_ids) == 5 and len(binding.relation_ids) == 3
        and (len(neutral_received_contrast_ids) == 1 or len(joined_unfinished_appraisal_ids) == 1)
        and not groups and not consumed):
        unfinished = tuple((relation_index[rid], context) for rid in binding.relation_ids
            if (context := source_owned_result_appraisal_context(relation_index[rid],
                tuple(nucleus_index.values()), tuple(relation_index.values()))) is not None)
        if len(unfinished) == 1:
            appraisal, context = unfinished[0]
            owned = {context.nucleus_id, appraisal.from_nucleus_id, appraisal.to_nucleus_id}
            edges = frozenset(rid for rid in binding.relation_ids
                if owned & {relation_index[rid].from_nucleus_id, relation_index[rid].to_nucleus_id})
            if len(edges) == 2 and (
                set(binding.relation_ids) - edges == neutral_received_contrast_ids
                or joined_unfinished_appraisal_ids == {appraisal.relation_id}):
                values = tuple(_quotes_for_nuclei((nid,), nucleus_index, resolver)
                    for nid in (context.nucleus_id, appraisal.from_nucleus_id, appraisal.to_nucleus_id))
                if all(len(v) == 1 and re.fullmatch(r"「[^「」『』\n]+」", v[0]) for v in values):
                    context_quote, event_quote, evaluation_quote = (v[0] for v in values)
                    # Both edges meet at the same evaluation. Keep the two
                    # relations, but say that evaluation only once.
                    first = min(edges, key=binding.relation_ids.index)
                    grouped_by_relation[first] = (f"{context_quote}の一方で、{event_quote}という出来事への評価は"
                                                  f"{evaluation_quote}とあります。")
                    consumed = consumed | edges
    shared_change_relation = (
        _shared_observation_change_relation(binding, nucleus_index, relation_index, resolver)
        if typed_semantic_duties and not groups and not consumed else None
    )
    sentences: list[str] = []
    contrast_pairs = []
    evaluations = {}
    relation_ids = tuple(r for r in binding.relation_ids if r in relation_index)
    ordered_thread_relations = (
        getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"
        and any(relation_index[r].type == "contrast" for r in relation_ids)
        and any(relation_index[r].type == "evaluation_about_event" and r not in consumed for r in relation_ids)
        and all(relation_index[r].type in {"contrast", "evaluation_about_event"} for r in relation_ids))
    contrast_order = [_nucleus_source_order(nucleus_index[relation_index[r].from_nucleus_id])
                      for r in relation_ids
                      if relation_surface_role(relation_index[r], nucleus_index) == "coexisting_contrast"]
    intervening_evaluations = {
        r for r in relation_ids if r not in consumed
        and relation_index[r].type == "evaluation_about_event"
        and len(contrast_order) > 1
        and min(contrast_order) < _nucleus_source_order(nucleus_index[relation_index[r].from_nucleus_id]) < max(contrast_order)
    } if (groups and getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"
          and all(relation_index[r].type in {"contrast", "evaluation_about_event"} for r in relation_ids)) else set()
    inline_events = sorted(_thread_intervening_event_ids(
        binding, nucleus_index, relation_index, resolver),
        key=lambda nid: _nucleus_source_order(nucleus_index[nid]))
    if intervening_evaluations or inline_events or ordered_thread_relations:
        # The corrected event's surviving ABOUT stays at its source position
        # between the two intact contrasts, rather than moving to the tail.
        relation_ids = sorted(relation_ids, key=lambda r:
            _nucleus_source_order(nucleus_index[relation_index[r].from_nucleus_id]))
    pending_events = list(inline_events)
    # Only adjacent, fully sourced ABOUT pairs may share their explicit time
    # frame. Independent facts and correction tails keep their own sentences.
    relation_endpoints = {nid for r in relation_ids for nid in (
        relation_index[r].from_nucleus_id, relation_index[r].to_nucleus_id)}
    # Repeated event wording cannot identify an individual source position
    # inside the shared frame. Keep the existing explicit clauses in that case.
    about_event_keys = [tuple(re.sub(r"^(?:(?:とそれから|そして|それでも|けれど|だけど|でも|で))*", "",
        re.sub(r"[\s\u3000、。,.!！?？「」『』（）()・:：;；'’\"]", "", quote).lower())
        for quote in _quotes_for_nuclei((relation_index[r].from_nucleus_id,), nucleus_index, resolver))
        for r in relation_ids if relation_index[r].type == "evaluation_about_event"
        and r not in consumed]
    can_share_about_time = (ordered_thread_relations and not inline_events
        and not _hedge_prefix(binding)
        and len(set(about_event_keys)) == len(about_event_keys)
        and not any((record_prefixes or {}).get(relation_index[r].from_nucleus_id)
                    for r in relation_ids if relation_index[r].type == "evaluation_about_event")
        and set(binding.nucleus_ids) <= relation_endpoints)
    about_run_index, about_run_time, about_run_pairs = -1, None, []
    contrast_run_index, contrast_run_pairs, contrast_run_slot = -1, [], -1
    event_order = sorted({_nucleus_source_order(n) for n in nucleus_index.values()
                          if n.kind == "event"})
    event_quotes = [tuple(_quotes_for_nuclei((n.nucleus_id,), nucleus_index, resolver))
                    for n in nucleus_index.values() if n.kind == "event"]
    for relation_id in relation_ids:
        while pending_events and _nucleus_source_order(nucleus_index[pending_events[0]]) < _nucleus_source_order(
                nucleus_index[relation_index[relation_id].from_nucleus_id]):
            nid = pending_events.pop(0)
            quotes = _quotes_for_nuclei((nid,), nucleus_index, resolver)
            if len(quotes) != 1:
                raise GroundedSentenceSurfaceError("independent_event_source_ambiguous")
            sentences.append(f"{quotes[0]}という出来事がありました。")
        if relation_id in grouped_by_relation:
            sentences.append(grouped_by_relation[relation_id])
            continue
        if relation_id in consumed:
            continue
        if relation_id not in relation_index:
            continue
        relation = relation_index[relation_id]
        from emlis_ai_grounded_observation_plan import source_snapshot_v2_group
        snapshot_group = source_snapshot_v2_group(tuple(nucleus_index.values()), tuple(relation_index.values()), resolver,
            nucleus_ids=(relation.from_nucleus_id, relation.to_nucleus_id)) if typed_semantic_duties else None
        if snapshot_group:
            kind, ids, lexical = snapshot_group
            sentences.append(lexical[0] + ("、" if kind == "written_te" else "一方で、") + lexical[1]
                + ("のですね。" if kind == "written_te" else "なのですね。"))
            continue
        if typed_semantic_duties:
            left = _final_stage1_typed_relation_endpoint(
                relation.from_nucleus_id,
                nucleus_index,
                resolver,
            )
            right = _final_stage1_typed_relation_endpoint(
                relation.to_nucleus_id,
                nucleus_index,
                resolver,
            )
        else:
            left = _join_quotes(
                _quotes_for_nuclei(
                    (relation.from_nucleus_id,), nucleus_index, resolver
                )
            )
            right = _join_quotes(
                _quotes_for_nuclei(
                    (relation.to_nucleus_id,), nucleus_index, resolver
                )
            )
        if not left or not right:
            continue
        role = relation_surface_role(relation, nucleus_index)
        left_form = _semantic_endpoint_surface_form(nucleus_index[relation.from_nucleus_id])
        right_form = _semantic_endpoint_surface_form(nucleus_index[relation.to_nucleus_id])
        negative_sequence = (_final_stage1_negative_feeling_sequence_sentence(
            relation, nucleus_index, resolver) if typed_semantic_duties else None)
        if negative_sequence:
            sentences.append(negative_sequence)
        elif (
            typed_semantic_duties
            and relation.type == "action_supports_change"
            and nucleus_index[relation.from_nucleus_id].kind == "action"
            and nucleus_index[relation.to_nucleus_id].kind == "change"
        ):
            # The immediately preceding contrast already named this exact
            # change. Keep the action -> change direction without replaying it.
            if relation_id == shared_change_relation:
                right = "その変化"
            sentences.append(f"{left}から{right}へつながっています。")
        elif role == "provisional_evaluation_to_counterevidence":
            sentences.append(
                f"{left}と見ている一方で、{right}という別の事実もあります。"
            )
        elif role == "burden_or_constraint_with_progress":
            sentences.append(
                f"{left}という負荷がある一方で、{right}という進みも生まれています。"
            )
        elif role == "comparison_to_counterevidence":
            sentences.append(
                f"{left}という比較を含む見方の一方で、{right}という自分の前回を基準にした変化もあります。"
            )
        elif role == "coexisting_comparison_and_evidence":
            sentences.append(
                f"{left}という見方だけでなく、{right}という具体的な変化も同時にあります。"
            )
        elif role == "intention_evidenced_by_action":
            sentences.append(
                f"{left}という意図が、{right}という行動につながっています。"
            )
        elif role == "change_evidenced_by_action":
            sentences.append(
                f"{left}という変化が、{right}という行動にも表れています。"
            )
        elif role == "dimension_shift":
            sentences.append(
                f"{left}から{right}へ、{_RELATION_LABELS[relation.type]}として、"
                "捉え方や動きが移っています。"
            )
        elif role == "coexisting_contrast":
            event = nucleus_index[relation.from_nucleus_id]
            reaction = nucleus_index[relation.to_nucleus_id]
            unfinished_appraisal = any(
                r.to_nucleus_id == reaction.nucleus_id
                and source_owned_result_appraisal_context(
                    r, tuple(nucleus_index.values()), tuple(relation_index.values())
                ) == event
                for r in relation_index.values() if r.type == "evaluation_about_event"
            )
            if (typed_semantic_duties
                and relation.grounding_kind == "user_stated_relation"
                and (unfinished_appraisal or (
                    "lexical:source_nominal_past_feeling" in event.semantic_frame.attribute_codes
                    and "lexical:source_cognitive_feeling" in reaction.semantic_frame.attribute_codes
                    and event.semantic_frame.time_scope == "past"
                    and reaction.semantic_frame.time_scope in {"present", "current_input"}
                    and all(n.kind == "reaction" and n.semantic_frame.predicate_kind == "feeling"
                            for n in (event, reaction)))
                    or all({"lexical:source_finite_contrast_feeling", "semantic_dependency:received_feeling_contrast_chain"}
                        & set(n.semantic_frame.attribute_codes)
                        for n in (event, reaction)))):
                # The source states a contrast, not simultaneous current
                # feelings. Each quoted endpoint keeps its own tense.
                sentences.append(f"{left}の一方で{right}とあります。")
                continue
            from emlis_ai_grounded_observation_plan import _source_initial_personal_meaning_from_resolver
            initial_personal = _source_initial_personal_meaning_from_resolver(
                tuple(nucleus_index.values()), tuple(relation_index.values()), resolver)
            if typed_semantic_duties and initial_personal and relation_id == initial_personal[-1].relation_id:
                links = tuple(c.split(':')[1] for c in event.semantic_frame.attribute_codes
                              if c.startswith('source_received_event_link:'))
                link = {'noni': 'のに', 'kedo': 'けど', 'keredo': 'けれど', 'keredomo': 'けれども'}[links[0]]
                sentences.append(left + link + right + 'という経験が書かれています。')
                continue
            if (typed_semantic_duties and relation_id in neutral_received_contrast_ids
                and relation.grounding_kind == "user_stated_relation"
                and not _hedge_prefix(binding)):
                # In the mixed source, preserve the received connector itself.
                # Repeating the separate feeling pair's terminal would erase
                # their different reporting duties and fail the existing gate.
                from emlis_ai_grounded_observation_plan import source_owned_relief_cognition_from_resolver
                from emlis_ai_grounded_human_reception import _source_grounded_received_contrast_rows
                pairs = source_owned_relief_cognition_from_resolver(
                    tuple(nucleus_index.values()), tuple(relation_index.values()), resolver)
                rows = (_source_grounded_received_contrast_rows(
                    (event.nucleus_id,), (reaction.nucleus_id,), nucleus_index, resolver)
                    if len(pairs) == 1 else ())
                if rows:
                    link = {'noni': 'のに', 'kedo': 'けど', 'keredo': 'けれど', 'keredomo': 'けれども'}[rows[0][-1]]
                    sentences.append(left + link + right + 'という経験が書かれています。')
                else:
                    sentences.append(f"{left}の一方で{right}とあります。")
                continue
            compact_contrast = (
                typed_semantic_duties
                and getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"
                and not _hedge_prefix(binding)
                and len(set(event_quotes)) == len(event_quotes)
                and relation.type == "contrast" and event.kind == "event" and reaction.kind == "reaction"
                and reaction.semantic_frame.predicate_kind == "feeling"
                and all(n.grounding_kind == "explicit"
                        and n.source_fields in {("memo",), ("memo_action",)}
                        for n in (event, reaction))
                and all(re.fullmatch(r"「[^「」『』\n]+」", value) for value in (left, right))
                and sum((_final_stage1_typed_relation_endpoint(r.from_nucleus_id, nucleus_index, resolver),
                         _final_stage1_typed_relation_endpoint(r.to_nucleus_id, nucleus_index, resolver)) == (left, right)
                        for r in relation_index.values() if r.type == "contrast") == 1
                and not any(r.type == "evaluation_about_event" and r.from_nucleus_id == event.nucleus_id
                            for r in relation_index.values()))
            if compact_contrast:
                slot = event_order.index(_nucleus_source_order(event))
                if contrast_run_index >= 0 and contrast_run_index == len(sentences) - 1 and slot == contrast_run_slot + 1:
                    contrast_run_pairs.append((left, right))
                else:
                    contrast_run_index = len(sentences)
                    contrast_run_pairs = [(left, right)]
                    sentences.append("")
                contrast_run_slot = slot
                if len(contrast_run_pairs) > 1:
                    sentences[contrast_run_index] = "、また".join(
                        f"{event_quote}の一方で{reaction_quote}" for event_quote, reaction_quote in contrast_run_pairs
                    ) + "とあります。"
                else:
                    sentences[contrast_run_index] = f"{left}と{right}が、異なる向きのまま同時にあります。"
            elif groups or inline_events or ordered_thread_relations:
                # Keep unanswered and answered events in the same original
                # relation order across rounds, rather than moving them apart.
                sentences.append(f"{left}と{right}が、異なる向きのまま同時にあります。")
            else:
                contrast_pairs.append((left, right))
        elif relation.type == "temporal_before_after":
            sentences.append(f"{left}のあとに、{right}へ動いています。")
        elif relation.type == "wish_and_constraint":
            sentences.append(f"{left}という願いと、{right}という制約が並んでいます。")
        elif relation.type == "user_stated_cause":
            sentences.append(f"{left}を理由として、{right}へつながっています。")
        elif relation.type == "user_stated_result":
            sentences.append(f"{left}から、結果として{right}へつながっています。")
        elif relation.type == "continuation_or_refusal":
            sentences.append(f"{left}に対して、{right}という、続ける方向には同意していない言葉もあります。")
        elif (relation.type == "evaluation_about_event"
              and source_owned_result_appraisal(relation, tuple(nucleus_index.values()))):
            # Original appraisal and supplemental answer have different source
            # owners. Never give original text a fabricated answer timestamp.
            evaluation = nucleus_index[relation.to_nucleus_id]
            at = (_result_appraisal_time_label(evaluation) + "の") if (
                evaluation.source_fields == ("answer_text_private",)) else ""
            sentences.append(f"{left}という出来事に対する{at}評価は、{right}とあります。")
        elif (relation.type == "evaluation_about_event"
              and getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"):
            target = nucleus_index[relation.to_nucleus_id]
            times = {code.split(":", 1)[1] for code in target.semantic_frame.attribute_codes
                     if code.startswith("thread_time:")}
            when = "先の回答時点" if times == {"prior_answer_time"} else "回答した時点" if times == {"answer_time"} else "その時" if times == {"original_occasion"} else None
            if when is None or target.source_fields != ("answer_text_private",):
                raise GroundedSentenceSurfaceError("thread_answer_target_time_unbound")
            # Equal answers and times do not identify equal-named events.
            # Qualify the event noun itself using its original written place.
            position = (record_prefixes or {}).get(relation.from_nucleus_id, "").removesuffix("方では、")
            clause = f"{position}{left}ことについて、{when}の受け止めは{right}"
            if relation_id in intervening_evaluations or ordered_thread_relations:
                if (can_share_about_time
                    and all(re.fullmatch(r"「[^「」『』\n]+」", value) for value in (left, right))):
                    if about_run_index == len(sentences) - 1 and about_run_time == when:
                        about_run_pairs.append((left, right))
                        pairs = "、".join(f"{event}ことには{answer}"
                                         for event, answer in about_run_pairs)
                        sentences[about_run_index] = (
                            f"それぞれの出来事について、{when}の受け止めとして、{pairs}と書かれています。")
                    else:
                        about_run_index, about_run_time = len(sentences), when
                        about_run_pairs = [(left, right)]
                        sentences.append(clause + "と書かれています。")
                else:
                    about_run_index, about_run_time, about_run_pairs = -1, None, []
                    sentences.append(clause + "と書かれています。")
            else:
                evaluations.setdefault(when, []).append(clause)
        elif relation.type == "uncertain_connection":
            sentences.append(f"{left}のあとに{right}が続いていますが、それ以上の因果は確定しません。")
        elif left_form == "nominal_anchor" and right_form == "nominal_anchor":
            sentences.append(f"{left}と{right}が、今の状態の中で並んでいます。")
        else:
            sentences.append(f"{left}と{right}が、この順でつながっています。")
    if len(contrast_pairs) == 1:
        left, right = contrast_pairs[0]
        sentences.insert(0, f"{left}と{right}が、異なる向きのまま同時にあります。")
    elif contrast_pairs:
        pairs = "、また".join(f"{left}の一方で{right}" for left, right in contrast_pairs)
        sentences.insert(0, f"{pairs}という、それぞれ異なる向きが並んでいます。")
    for clauses in evaluations.values():
        sentences.append("とあり、また".join(clauses) + "と書かれています。")
    joined = " ".join(item for item in sentences if item)
    if not joined:
        return _render_observation(binding, nucleus_index, resolver)
    return f"{_hedge_prefix(binding)}{joined}"


def _final_stage1_negative_feeling_sequence_sentence(relation, nucleus_index, resolver):
    """Quote the stated order without turning an absent feeling into change."""
    action = nucleus_index[relation.from_nucleus_id]
    feeling = nucleus_index[relation.to_nucleus_id]
    codes = set(feeling.semantic_frame.attribute_codes)
    if (relation.type != "action_supports_change"
        or relation.source_relation_ids != ("typed_projection:perfective_action_before_bounded_change",)
        or relation.grounding_kind != "user_stated_relation" or relation.retention != "required"
        or not {"semantic_role:source_proven_negative_feeling_sequence", "operator:negation"} <= codes
        or "operator:positive_change" in codes or feeling.semantic_frame.polarity != "negative"
        or not _final_action_is_performed(action)
        or action.source_span_ids != feeling.source_span_ids
        or len(action.source_span_ids) != 1):
        return None
    left, right = (_quotes_for_nuclei((n.nucleus_id,), nucleus_index, resolver)
                   for n in (action, feeling))
    if len(left) != 1 or len(right) != 1:
        return None
    action_text, feeling_text = left[0][1:-1], right[0][1:-1]
    raw = str(resolver.resolve(action.source_span_ids[0]).raw_text or "").strip(" \u3000、,。．.")
    if not action_text or not feeling_text or not raw.startswith(action_text) or not raw.endswith(feeling_text):
        return None
    connector = raw[len(action_text):-len(feeling_text)]
    if not ((action_text.endswith(("た", "だ")) and re.fullmatch(r"(?:後|あと)(?:に)?[、,]\s*", connector))
            or (action_text.endswith(("て", "で")) and re.fullmatch(r"から[、,]\s*", connector))):
        return None
    return f"{left[0]}{connector}{right[0]}とあります。"


def _final_stage1_typed_relation_endpoint(
    nucleus_id: str,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    resolver: EvidenceSpanResolver,
) -> str:
    """Keep a relation endpoint's required semantic kind body-visible."""

    text = _join_quotes(
        _quotes_for_nuclei(
            (nucleus_id,),
            nucleus_index,
            resolver,
        )
    )
    nucleus = nucleus_index.get(nucleus_id)
    if not text or nucleus is None:
        return text
    if (
        _final_action_is_future_intention(nucleus)
        and not _FINAL_STAGE1_INTENTION_MARKER_RE.search(text)
    ):
        text = f"{text}という、これからの行動"
    elif (
        _final_action_is_performed(nucleus)
        and not _FINAL_STAGE1_EFFORT_MARKER_RE.search(text)
    ):
        text = f"{text}という行動"
    elif (
        nucleus.kind == "change"
        and not _FINAL_STAGE1_CHANGE_MARKER_RE.search(text)
    ):
        text = f"{text}という変化"

    semantic_marker_codes = {
        marker_code
        for marker_code, pattern in _BODY_SEMANTIC_MARKERS
        if pattern.search(text)
    }
    uncertainty_marker_present = any(
        pattern.search(text)
        for _marker_code, pattern in _BODY_UNCERTAINTY_MARKERS
    )
    attributes = set(nucleus.semantic_frame.attribute_codes)
    if (
        nucleus.kind == "wish"
        and nucleus.semantic_frame.modality in {"wish", "intention"}
        and "intention" not in semantic_marker_codes
    ):
        text = f"{text}という願い"
        semantic_marker_codes.add("intention")
    if (
        nucleus.kind == "constraint"
        and "constraint" not in semantic_marker_codes
    ):
        text = f"{text}という制約"
        semantic_marker_codes.add("constraint")
    if (
        (
            nucleus.kind == "uncertainty"
            or "semantic_role:limiting_unknown" in attributes
        )
        and "unknown" not in semantic_marker_codes
        and not uncertainty_marker_present
    ):
        text = f"{text}として、まだ分からない範囲"
    return text


def _final_stage1_relation_fragment(
    relation: GroundedSemanticRelation,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    resolver: EvidenceSpanResolver,
    *, shared_change_reference: bool = False,
) -> str:
    """Render typed relation endpoints once, in their owned direction."""

    left = _final_stage1_typed_relation_endpoint(
        relation.from_nucleus_id,
        nucleus_index,
        resolver,
    )
    right = _final_stage1_typed_relation_endpoint(
        relation.to_nucleus_id,
        nucleus_index,
        resolver,
    )
    if not left or not right:
        return ""
    if relation.type == "action_supports_change":
        action = _join_quotes(
            _quotes_for_nuclei(
                (relation.from_nucleus_id,),
                nucleus_index,
                resolver,
            )
        )
        change = _join_quotes(
            _quotes_for_nuclei(
                (relation.to_nucleus_id,),
                nucleus_index,
                resolver,
            )
        )
        if not action or not change:
            return ""
        if shared_change_reference:
            return f"{action}という行動からその変化へのつながり"
        return f"{action}という行動から{change}という変化へのつながり"
    if relation.type == "preserves_despite":
        return f"{left}が{right}の中にも残る向き"
    if relation.type == "wish_and_constraint":
        return f"{left}と{right}が並んでいる状態"
    if relation.type == "attempt_and_block":
        return f"{left}がある一方で、{right}には止まりもある状態"
    if relation.type == "coexistence":
        return f"{left}と{right}が同時に残る状態"
    if relation.type == "contrast":
        return f"{left}と{right}の異なる向き"
    if relation.type == "temporal_before_after":
        return f"{left}から{right}へ続く時間の前後"
    if relation.type == "uncertain_connection":
        return (
            f"{left}のあとに{right}が続く順序上のつながりで、"
            "因果までは確定しない形"
        )
    if relation.type == "continuation_or_refusal":
        return f"{left}に表れた、{right}だけで終わらない続ける向き"
    fragment = _relation_fragment(relation, nucleus_index, resolver)
    raw_left = _join_quotes(
        _quotes_for_nuclei(
            (relation.from_nucleus_id,),
            nucleus_index,
            resolver,
        )
    )
    raw_right = _join_quotes(
        _quotes_for_nuclei(
            (relation.to_nucleus_id,),
            nucleus_index,
            resolver,
        )
    )
    if raw_left and left != raw_left:
        fragment = fragment.replace(raw_left, left, 1)
    if raw_right and right != raw_right:
        fragment = fragment.replace(raw_right, right, 1)
    return fragment


def _final_action_is_performed(nucleus: GroundedSemanticNucleus) -> bool:
    return reception_action_is_performed(nucleus, final_source_fidelity=True)


def _final_action_is_future_intention(
    nucleus: GroundedSemanticNucleus,
) -> bool:
    return reception_action_is_future_intention(nucleus, final_source_fidelity=True)


def _final_stage1_nucleus_summary(
    nucleus_ids: Sequence[str],
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    resolver: EvidenceSpanResolver,
) -> str:
    units: list[str] = []
    for nucleus_id in nucleus_ids:
        nucleus = nucleus_index.get(nucleus_id)
        if nucleus is None:
            continue
        quote = _join_quotes(
            _quotes_for_nuclei((nucleus_id,), nucleus_index, resolver)
        )
        if not quote:
            continue
        attributes = set(nucleus.semantic_frame.attribute_codes)
        if _final_action_is_future_intention(nucleus):
            unit = (
                f"{quote}という、まだ定めていないこれからの行動"
                if nucleus.semantic_frame.modality == "uncertain"
                else f"{quote}という、これからの行動"
            )
        elif _final_action_is_performed(nucleus):
            unit = f"{quote}という行動"
        elif nucleus.kind == "action":
            # A source denial is known negative content, not missing proof
            # about whether it happened. Preserve that source clause itself.
            unit = (
                quote
                if nucleus.semantic_frame.polarity == "negative"
                or "operator:negation" in attributes
                or nucleus.semantic_frame.modality == "fact"
                else f"{quote}という、まだ確かめきれない行動"
            )
        elif nucleus.kind == "change":
            unit = f"{quote}という変化"
        elif nucleus.kind == "constraint":
            unit = f"{quote}という制約"
        elif nucleus.kind == "wish":
            unit = (
                f"{quote}という、まだ定まっていない思い"
                if nucleus.semantic_frame.modality == "uncertain"
                else f"{quote}という願い"
            )
        elif (
            nucleus.kind == "uncertainty"
            or "semantic_role:limiting_unknown" in attributes
        ):
            unit = f"{quote}という、まだ分からない範囲"
        else:
            unit = quote
        if unit not in units:
            units.append(unit)
    return _join_relation_fragments(tuple(units))


def _final_stage1_past_feeling_contrast_sentence(
    relation: GroundedSemanticRelation,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    resolver: EvidenceSpanResolver,
) -> str | None:
    """Distinguish a factual background from its contrasting past feeling.

    Both complete source clauses stay visible. This realizes their already
    selected roles, rather than labelling two unlike things "different directions".
    """
    left = nucleus_index.get(relation.from_nucleus_id)
    right = nucleus_index.get(relation.to_nucleus_id)
    if (relation.type != "contrast" or left is None or right is None
        or left.kind != "event" or left.semantic_frame.modality != "fact"
        or right.kind != "reaction" or right.semantic_frame.predicate_kind != "feeling"
        or right.semantic_frame.modality != "feeling"
        or right.semantic_frame.polarity != "positive"
        or right.semantic_frame.time_scope != "past"
        or "lexical:source_nominal_past_feeling" not in right.semantic_frame.attribute_codes):
        return None
    raw = []
    for nucleus in (left, right):
        if (nucleus.semantic_frame.actor != "current_user"
            or nucleus.grounding_kind != "explicit"
            or nucleus.source_fields != ("memo",) or len(nucleus.source_span_ids) != 1
            or _final_action_is_performed(nucleus) or _final_action_is_future_intention(nucleus)
            or any(code.startswith(("source_fragment_scalar_", "surface_scalar_", "thread_time:"))
                   or code == "semantic_role:generic_relation_fragment"
                   for code in nucleus.semantic_frame.attribute_codes)):
            return None
        text = str(resolver.resolve(nucleus.source_span_ids[0]).raw_text or "").strip(" \u3000、,。．.")
        if not text or re.search(r"[「」『』“”‘’\"?？!！。;；…‥\n]", text):
            return None
        raw.append(text)
    if not re.search(r"(?:かった|[てで]いた|た|だ)$", raw[0]):
        return None
    # Do not let a shortened surface anchor stand in for the complete background.
    quotes = tuple(_join_quotes(_quotes_for_nuclei((n.nucleus_id,), nucleus_index, resolver))
                   for n in (left, right))
    if quotes != tuple(_quote(text) for text in raw):
        return None
    return _join_quotes(quotes, relation="past_feeling_contrast")


def _limited_action_change_feeling_sentences(binding, nucleus_index, relation_index, resolver):
    """Focus the feeling in one already selected past action/change episode.

    The original tara relation stays past and conditional. Only the reversible
    ``...なって<feeling>かった`` seam is reorganized; no lexical paraphrase,
    inferred cause or new source interpretation is introduced here.
    """
    if binding.line_role != "limited_scope":
        return ()
    shared = _shared_observation_change_relation(binding, nucleus_index, relation_index, resolver)
    if shared is None:
        return ()
    contrast, support = (relation_index[rid] for rid in binding.relation_ids)
    action, change, burden = (nucleus_index[nid] for nid in
        (support.from_nucleus_id, support.to_nucleus_id, contrast.to_nucleus_id))
    if any(n.retention != "required" or n.allowed_claim_scope != "explicit_current_input"
           for n in (action, change, burden)) or change.semantic_frame.polarity != "positive":
        return ()
    extras = tuple(nid for nid in binding.nucleus_ids
                   if nid not in {action.nucleus_id, change.nucleus_id, burden.nucleus_id})
    from emlis_ai_grounded_observation_plan import _source_action_change_contrast_unfinished
    unfinished = _source_action_change_contrast_unfinished(tuple(nucleus_index.values()), tuple(relation_index.values()))
    if len(extras) > 2 or len(extras) == 2 and (not unfinished or unfinished[0] not in extras):
        return ()
    if any(not (_final_action_is_performed(nucleus_index[nid])
                or _final_action_is_future_intention(nucleus_index[nid])
                or (nucleus_index[nid].kind == "event"
                    and "semantic_role:present_unfinished" in nucleus_index[nid].semantic_frame.attribute_codes))
           for nid in extras):
        return ()
    action_text, change_text, burden_text = (
        _join_quotes(_quotes_for_nuclei((n.nucleus_id,), nucleus_index, resolver))[1:-1]
        for n in (action, change, burden))
    raw = str(resolver.resolve(action.source_span_ids[0]).raw_text or "").strip(" \u3000、,。．.")
    if not raw.startswith(action_text) or not raw.endswith(change_text):
        return ()
    connector = raw[len(action_text):-len(change_text)]
    if re.fullmatch(r"ら[、,]?", connector) is None:
        return ()
    from emlis_ai_grounded_observation_plan import (
        _CHANGE_RE, _FEELING_RE, _POSITIVE_CHANGE_RE, _direct_finite_carrier_shape,
    )
    parts = _CHANGE_FEELING_RE.fullmatch(change_text)
    if parts is None:
        return ()
    experience, degree, feeling = parts['experience'], parts['degree'] or '', parts['feeling']
    operator = _FEELING_RE.match(feeling)
    if (operator is None or _POSITIVE_CHANGE_RE.match(feeling) is None
        or not _direct_finite_carrier_shape(feeling[operator.end():],
            operator_surface=operator.group(), operator_pattern=_FEELING_RE)
        or _CHANGE_RE.search(experience + "た") is None
        or re.search(r"[「」『』“”‘’\"?？!！;；…‥\s]|(?:私|わたし|自分|僕|ぼく|俺|おれ)(?:は|が)",
                     action_text + change_text + burden_text)
        or not burden_text.endswith(("る", "た", "だ", "ない"))):
        return ()
    residue = _REMAINING_FEELING_RE.fullmatch(burden_text)
    if residue is None or _FEELING_RE.match(residue['feeling']) is None:
        return ()
    # Preserve the conjunctive event and the complete negative modifier of
    # the feeling noun. Neither seam becomes a causal or quoted-speech link.
    burden_sentence = (f"{residue['event']}なって、{residue['absence']}という"
                       f"{residue['feeling']}も残っている")
    return (f"{action_text}{connector}{degree}{feeling}のは、{experience}たことなのですね。",
            f"一方で、{burden_sentence}のですね。")


def _render_final_stage1_limited_scope(
    binding: GroundedSentenceBinding,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
    resolver: EvidenceSpanResolver,
) -> str:
    """Keep typed final meaning visible without replaying the whole memo."""

    from emlis_ai_grounded_observation_plan import source_snapshot_v2_group
    group = source_snapshot_v2_group(tuple(nucleus_index.values()), tuple(relation_index.values()), resolver,
        nucleus_ids=binding.nucleus_ids)
    if group:
        kind, ids, lexical = group
        if kind == "written_te":
            return lexical[0] + "、" + lexical[1] + "のですね。"
        return lexical[0] + "一方で、" + lexical[1] + "なのですね。"

    if binding.claim_scope == "limited_grounding_no_event_completion":
        cognition = _source_bound_current_cognition(binding, nucleus_index, resolver)
        if cognition:
            return f"{_hedge_prefix(binding)}{cognition}のですね。"

    relation_rows = tuple(
        relation_index[relation_id]
        for relation_id in binding.relation_ids
        if relation_id in relation_index
    )
    shared_change_relation = _shared_observation_change_relation(
        binding, nucleus_index, relation_index, resolver,
    )
    relation_fragments = tuple(
        fragment
        for fragment in (
            _final_stage1_relation_fragment(
                relation,
                nucleus_index,
                resolver,
                shared_change_reference=relation.relation_id == shared_change_relation,
            )
            for relation in relation_rows
        )
        if fragment
    )
    endpoint_ids = {
        nucleus_id
        for relation in relation_rows
        for nucleus_id in (
            relation.from_nucleus_id,
            relation.to_nucleus_id,
        )
    }
    extra_ids = tuple(
        nucleus_id
        for nucleus_id in binding.nucleus_ids
        if nucleus_id not in endpoint_ids
    )
    from emlis_ai_grounded_observation_plan import _source_action_change_contrast_unfinished
    unfinished = _source_action_change_contrast_unfinished(
        tuple(nucleus_index.values()), tuple(relation_index.values()))
    extra_groups = (extra_ids,)
    if unfinished and unfinished[0] in extra_ids and len(extra_ids) > 1:
        # Keep an independently stated unfinished fact outside the noun
        # coordination of a separate future action. This is the existing
        # limited-scope author, retaining every source item and its order.
        position = extra_ids.index(unfinished[0])
        extra_groups = tuple(group for group in (
            extra_ids[:position], unfinished, extra_ids[position + 1:]) if group)
    extra_summaries = tuple(_final_stage1_nucleus_summary(group, nucleus_index, resolver)
                            for group in extra_groups)
    extras = extra_summaries[0] if extra_summaries else ""
    focused = _limited_action_change_feeling_sentences(
        binding, nucleus_index, relation_index, resolver)
    clauses: list[str] = list(focused)
    for relation_index_value, relation_fragment in enumerate(
        () if focused else relation_fragments
    ):
        negative_sequence = _final_stage1_negative_feeling_sequence_sentence(
            relation_rows[relation_index_value], nucleus_index, resolver)
        past_feeling = (
            _final_stage1_past_feeling_contrast_sentence(relation_rows[0], nucleus_index, resolver)
            if len(relation_rows) == 1 and len(relation_fragments) == 1 else None
        )
        if negative_sequence:
            clauses.append(negative_sequence)
        elif past_feeling:
            clauses.append(past_feeling)
        elif relation_index_value == 0:
            clauses.append(
                f"今の入力では、{relation_fragment}が確認できます"
                f"{_JA_SENTENCE_END}"
            )
        else:
            clauses.append(
                f"また、{relation_fragment}も確認できます"
                f"{_JA_SENTENCE_END}"
            )
    if not relation_fragments and extras:
        if "limited_scope:additional_material" in binding.functional_atom_ids:
            # The earlier material sentence already introduced the input
            # boundary. Keep this later source group inside that boundary
            # without repeating the same introductory sentence structure.
            clauses.append(f"{extras}も見えます{_JA_SENTENCE_END}")
        else:
            clauses.append(
                f"今の入力では、{extras}までが確かに見えます"
                f"{_JA_SENTENCE_END}"
            )
        extras = ""
    for index, summary in enumerate((extras, *extra_summaries[1:])):
        if summary:
            connective = "あわせて" if index == 0 else "また"
            clauses.append(
                f"{connective}、{summary}も今の状態として見えます"
                f"{_JA_SENTENCE_END}"
            )
    return " ".join(clauses)


def _render_limited_scope(
    binding: GroundedSentenceBinding,
    plan: GroundedObservationPlan,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
    resolver: EvidenceSpanResolver,
) -> str:
    if binding.claim_scope == "unresolved_answer_interpretation":
        quote = _quote(resolver.source_text_for_contiguous_spans(binding.evidence_span_ids),
                       preserve_source_punctuation=True)
        return f"回答の{quote}には、今回の観測に反映できていない部分があります。"
    if _is_final_stage1_grounded_projection(plan):
        return _render_final_stage1_limited_scope(
            binding,
            nucleus_index,
            relation_index,
            resolver,
        )
    joined = _join_quotes(_quotes_for_nuclei(binding.nucleus_ids, nucleus_index, resolver))
    relation_text = _join_relation_fragments(
        tuple(
            _relation_fragment(relation_index[relation_id], nucleus_index, resolver)
            for relation_id in binding.relation_ids
            if relation_id in relation_index
        )
    )
    if plan.input_profile.material_quality == "labels_only_limited":
        base = f"選択した項目からは、{joined}までが見えています。"
    else:
        base = f"今の入力から確かに言えるのは、{joined}までです。"
    if relation_text:
        base += f" 入力内の関係として確認できるのは、{relation_text}までです。"
    return base + " 出来事や理由は、それ以上には広げません。"


def _render_fact_boundary(
    binding: GroundedSentenceBinding,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    resolver: EvidenceSpanResolver,
) -> str:
    joined = _join_quotes(_quotes_for_nuclei(binding.nucleus_ids, nucleus_index, resolver))
    return (
        f"{joined}は、今ここに出ている自己評価です。"
        "あなた自身について確定した事実ではありません。"
    )


def _render_limited_opposition(
    binding: GroundedSentenceBinding,
    plan: GroundedObservationPlan,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
    resolver: EvidenceSpanResolver,
) -> str:
    if not binding.relation_ids:
        return _render_observation(binding, nucleus_index, resolver)
    relation = relation_index[binding.relation_ids[0]]
    fact_ids = set(plan.response_plan.fact_boundary_nucleus_ids)
    other_ids = tuple(
        nucleus_id
        for nucleus_id in (relation.from_nucleus_id, relation.to_nucleus_id)
        if nucleus_id not in fact_ids
    )
    other = _join_quotes(_quotes_for_nuclei(other_ids, nucleus_index, resolver))
    if not other:
        return _render_relation(binding, nucleus_index, relation_index, resolver)
    if relation.type == "continuation_or_refusal":
        return f"同時に、{other}という、先の自己評価を続ける方向には同意していない言葉もあります。"
    if relation.type in {"preserves_despite", "contrast"}:
        return f"同時に、{other}という、先の自己評価だけで終わらない言葉もあります。"
    return f"同時に、{other}という、先の自己評価とは別の向きを持つ言葉もあります。"


def _render_human_follow(
    binding: GroundedSentenceBinding,
    clause_plans: Sequence[GroundedReceptionClausePlan],
    plan: GroundedObservationPlan,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    resolver: EvidenceSpanResolver,
    *,
    selected_subjective_input: SelectedSubjectiveReceptionInputV1 | None = None,
    preceding_observation: str | None = None,
) -> str:
    reception_plan = plan.response_plan.human_reception_plan
    if reception_plan is None or not reception_plan.required:
        raise GroundedSentenceSurfaceError("human_reception_plan_missing")
    recovery_stage = _plan_recovery_stage(binding)
    expected_nucleus_ids = _dedupe(
        (
            *reception_plan.target_nucleus_ids,
            *reception_plan.support_nucleus_ids,
        )
    )
    if binding.nucleus_ids != expected_nucleus_ids:
        raise GroundedSentenceSurfaceError("human_reception_target_mismatch")
    if binding.evidence_span_ids != tuple(
        reception_plan.source_evidence_span_ids
    ):
        raise GroundedSentenceSurfaceError(
            "human_reception_source_evidence_mismatch"
        )
    if _is_final_stage1_grounded_projection(plan):
        try:
            reception = replay_source_grounded_human_reception_from_plan(
                reception_plan,
                nucleus_index,
                resolver,
                plan=plan,
                recovery_stage=recovery_stage,
                clause_plans=clause_plans,
                selected_subjective_input=selected_subjective_input,
                preceding_observation=preceding_observation,
            )
        except GroundedHumanReceptionSurfaceError as exc:
            raise GroundedSentenceSurfaceError(str(exc)) from exc
        return reception.text
    try:
        reception = realize_grounded_human_reception(
            reception_plan,
            nucleus_index,
            resolver,
            recovery_stage=recovery_stage,
            clause_plans=clause_plans,
        )
    except GroundedHumanReceptionSurfaceError as exc:
        raise GroundedSentenceSurfaceError(str(exc)) from exc
    return reception.text


def realize_grounded_human_follow_text(
    line: GroundedSentencePlanLine,
    plan: GroundedObservationPlan,
    resolver: EvidenceSpanResolver,
    *,
    selected_subjective_input: SelectedSubjectiveReceptionInputV1 | None = None,
    preceding_observation: str | None = None,
) -> str:
    """Realize the one canonical reception line owned by this surface."""

    if (
        line.surface_function != "render_human_follow"
        or line.binding.line_role != "human_follow"
    ):
        raise GroundedSentenceSurfaceError("human_reception_surface_owner_invalid")
    nucleus_index = {item.nucleus_id: item for item in plan.nuclei}
    return _render_human_follow(
        line.binding,
        line.reception_clause_plans,
        plan,
        nucleus_index,
        resolver,
        selected_subjective_input=selected_subjective_input,
        preceding_observation=preceding_observation,
    )


def _plan_recovery_stage(binding: GroundedSentenceBinding) -> RecoveryStage:
    """Read the body-free recovery atom without coupling the R4 realizer."""

    stage = next(
        (
            atom.split(":", 1)[1]
            for atom in binding.functional_atom_ids
            if atom.startswith("recovery:")
        ),
        "",
    )
    if stage not in GROUND_RECOVERY_STAGES:
        raise GroundedSentenceSurfaceError("human_reception_recovery_stage_missing")
    return stage  # type: ignore[return-value]

def _apply_integrated_human_follow(
    text: str,
    binding: GroundedSentenceBinding,
) -> str:
    # Integrated follow is no longer a valid public layout.  Keep this helper
    # side-effect free so stale atoms cannot silently append a pseudo-second
    # layer to an observation sentence; validation and Gate logic reject them.
    _ = binding
    return text


def _line_has_authored_question(text, binding):
    if binding.claim_scope != "unresolved_answer_interpretation":
        return bool(_QUESTION_RE.search(text))
    # Source quotations may contain a question. This exception is limited to
    # the independently checked disclosure grammar, never a new Emlis ask.
    depth = 0
    for character in text:
        if character in "「『":
            depth += 1
        elif character in "」』":
            if not depth:
                return True
            depth -= 1
        elif character in "?？" and not depth:
            return True
    return bool(depth)


def _render_shared_target_appraisal_observation(line, plan, nucleus_index, resolver):
    """Surface the closed outer contrast around its intact received pair."""
    from emlis_ai_grounded_observation_plan import source_owned_shared_target_appraisal_contrast
    group = source_owned_shared_target_appraisal_contrast(plan.nuclei, plan.relations, resolver)
    if not group:
        return None
    keys = ('appraisal_event', 'appraisal', 'received_event', 'reaction') + (('reason',) if 'reason' in group else ())
    edge_keys = ('appraisal_relation', 'received_relation', 'outer_relation') + (('reason_relation',) if 'reason_relation' in group else ())
    if (line.surface_function != 'observe_nuclei_with_relations'
        or line.binding.line_role != 'primary_observation'
        or not line.binding.required
        or line.binding.claim_scope != 'single_input_bounded_observation'
        or set(line.binding.nucleus_ids) != {group[k].nucleus_id for k in keys}
        or set(line.binding.relation_ids) != {group[k].relation_id for k in edge_keys}):
        return None
    quotes = {key: _quotes_for_nuclei((group[key].nucleus_id,), nucleus_index, resolver) for key in keys}
    if any(len(values) != 1 for values in quotes.values()):
        raise GroundedSentenceSurfaceError('shared_target_appraisal_observation_source_unbound')
    quotes = {key: values[0] for key, values in quotes.items()}
    links = tuple(c.split(':', 1)[1] for c in group['received_event'].semantic_frame.attribute_codes
                  if c.startswith('source_received_event_link:'))
    source_connectives = {'noni': 'のに', 'kedo': 'けど', 'keredo': 'けれど', 'keredomo': 'けれども'}
    if len(links) != 1 or links[0] not in source_connectives:
        raise GroundedSentenceSurfaceError('shared_target_appraisal_observation_source_unbound')
    reason = quotes['reason'] + 'を理由に、' if 'reason' in quotes else ''
    return (reason + quotes['appraisal_event'] + 'という行為への評価は' + quotes['appraisal']
            + 'とあり、その評価と対比して、同じ行為について' + quotes['received_event']
            + source_connectives[links[0]] + quotes['reaction'] + 'と書かれています。')


def _realize_line(
    line: GroundedSentencePlanLine,
    *,
    plan: GroundedObservationPlan,
    nucleus_index: Mapping[str, GroundedSemanticNucleus],
    relation_index: Mapping[str, GroundedSemanticRelation],
    resolver: EvidenceSpanResolver,
    selected_subjective_input: SelectedSubjectiveReceptionInputV1 | None = None,
    neutral_received_contrast_ids: frozenset[str] = frozenset(),
    joined_unfinished_appraisal_ids: frozenset[str] = frozenset(),
) -> str:
    if _is_final_stage1_grounded_projection(plan):
        if (line.surface_function == 'observe_nuclei' and not line.binding.relation_ids
            and any('source_received_personal_meaning:v1' in nucleus_index[nid].semantic_frame.attribute_codes
                    for nid in line.binding.nucleus_ids)):
            from emlis_ai_grounded_observation_plan import _source_initial_personal_meaning_from_resolver
            group = _source_initial_personal_meaning_from_resolver(plan.nuclei, plan.relations, resolver)
            if group:
                # Co-presence does not connect the past explanation to an
                # unresolved present question. Re-prove the complete source.
                quotes = _quotes_for_nuclei(line.binding.nucleus_ids, nucleus_index, resolver)
                return (_hedge_prefix(line.binding) + _join_quotes(quotes)
                    + ('と、それぞれ' if len(quotes) > 1 else 'と') + '書かれています。')
        past = tuple(n for n in plan.nuclei if n.nucleus_id in line.binding.nucleus_ids
            and any(c.startswith('source_past_self_unknown:') for c in n.semantic_frame.attribute_codes))
        if past:
            from emlis_ai_grounded_observation_plan import _source_past_self_unknown_from_resolver
            group = _source_past_self_unknown_from_resolver(plan.nuclei, plan.relations, resolver)
            if (not group or past != group[:1] or line.surface_function != 'observe_nuclei'
                or line.binding.nucleus_ids != (past[0].nucleus_id,) or line.binding.relation_ids
                or line.binding.evidence_span_ids != past[0].source_span_ids):
                raise GroundedSentenceSurfaceError('past_unknown_observation_source_unbound')
            quotes = _quotes_for_nuclei(line.binding.nucleus_ids, nucleus_index, resolver)
            if len(quotes) != 1:
                raise GroundedSentenceSurfaceError('past_unknown_observation_source_unbound')
            return 'その時の認識として、' + quotes[0] + 'とあります。'
        shared = _render_shared_target_appraisal_observation(line, plan, nucleus_index, resolver)
        if shared is not None:
            return shared
        separate_times = source_owned_separate_time_contrast_ids(plan, resolver)
        if (len(line.binding.relation_ids) == 1
            and line.binding.relation_ids[0] in separate_times
            and line.surface_function in {"observe_relation", "observe_nuclei_with_relations"}
            and "scope_hedge" not in line.binding.functional_atom_ids):
            edge = relation_index[line.binding.relation_ids[0]]
            ids = (edge.from_nucleus_id, edge.to_nucleus_id)
            if set(line.binding.nucleus_ids) == set(ids):
                quotes = tuple(_quotes_for_nuclei((nid,), nucleus_index, resolver) for nid in ids)
                if any(len(values) != 1 for values in quotes):
                    raise GroundedSentenceSurfaceError('separate_time_contrast_source_unbound')
                return quotes[0][0] + 'の一方で' + quotes[1][0] + 'とあります。'
    record_prefixes = None
    if (line.surface_function in {"observe_nuclei_with_relations", "observe_relation"}
        and getattr(resolver, "source_contract", None) == "cocolon.cmee.emlis_thread.v1"):
        from emlis_ai_grounded_human_reception import _received_event_record_prefixes
        record_prefixes = _received_event_record_prefixes(plan, resolver)
    if line.surface_function == "observe_nuclei":
        return _render_observation(
            line.binding,
            nucleus_index,
            resolver,
            typed_semantic_duties=(
                _is_final_stage1_grounded_projection(plan)
            ),
        )
    if line.surface_function == "observe_nuclei_with_relations":
        return _render_observation_with_relations(
            line.binding,
            nucleus_index,
            relation_index,
            resolver,
            neutral_received_contrast_ids=neutral_received_contrast_ids,
            joined_unfinished_appraisal_ids=joined_unfinished_appraisal_ids,
            record_prefixes=record_prefixes,
            typed_semantic_duties=(
                _is_final_stage1_grounded_projection(plan)
            ),
        )
    if line.surface_function == "observe_relation":
        return _render_relation(
            line.binding,
            nucleus_index,
            relation_index,
            resolver,
            neutral_received_contrast_ids=neutral_received_contrast_ids,
            joined_unfinished_appraisal_ids=joined_unfinished_appraisal_ids,
            record_prefixes=record_prefixes,
            typed_semantic_duties=(
                _is_final_stage1_grounded_projection(plan)
            ),
        )
    if line.surface_function == "render_limited_scope":
        return _render_limited_scope(
            line.binding,
            plan,
            nucleus_index,
            relation_index,
            resolver,
        )
    if line.surface_function == "render_fact_boundary":
        return _render_fact_boundary(line.binding, nucleus_index, resolver)
    if line.surface_function == "render_limited_opposition":
        return _render_limited_opposition(
            line.binding,
            plan,
            nucleus_index,
            relation_index,
            resolver,
        )
    if line.surface_function == "render_human_follow":
        return realize_grounded_human_follow_text(
            line,
            plan,
            resolver,
            selected_subjective_input=selected_subjective_input,
        )
    raise GroundedSentenceSurfaceError(f"unsupported_surface_function:{line.surface_function}")


def realize_grounded_observation_text(sentence_plan, plan, resolver, *,
        selected_subjective_input=None, neutral_received_contrast_ids=frozenset(),
        joined_unfinished_appraisal_ids=frozenset()):
    """Run the existing Layer-1 line owner before authoring Layer 2.

    This is actual preceding text, not an inferred context or a proof token.
    The final assembly independently renders and verifies the same bytes.
    """
    nuclei = {n.nucleus_id: n for n in plan.nuclei}
    relations = {r.relation_id: r for r in plan.relations}
    return '\n'.join(text for line in sentence_plan.lines
        if line.binding.line_role != 'human_follow'
        if (text := _clean(_apply_integrated_human_follow(_realize_line(line,
            plan=plan, nucleus_index=nuclei, relation_index=relations, resolver=resolver,
            selected_subjective_input=selected_subjective_input,
            neutral_received_contrast_ids=neutral_received_contrast_ids,
            joined_unfinished_appraisal_ids=joined_unfinished_appraisal_ids), line.binding)))).strip()


def split_two_stage_surface(text: Any) -> tuple[str, str, tuple[str, ...]]:
    """Return observation/reception sections and structural issue codes."""

    surface = str(text or "")
    issues: list[str] = []
    lines = surface.splitlines()
    observation_positions = tuple(
        index
        for index, line in enumerate(lines)
        if line.strip() == OBSERVATION_SECTION_LABEL
    )
    reception_positions = tuple(
        index
        for index, line in enumerate(lines)
        if line.strip() == RECEPTION_SECTION_LABEL
    )
    if len(observation_positions) != 1 or len(reception_positions) != 1:
        issues.append("two_stage_labels_missing_or_duplicated")
        return "", "", tuple(issues)
    observation_index = observation_positions[0]
    reception_index = reception_positions[0]
    if observation_index != 0 or reception_index <= observation_index:
        issues.append("two_stage_label_order_invalid")
        return "", "", tuple(issues)
    observation = "\n".join(lines[observation_index + 1 : reception_index]).strip()
    reception = "\n".join(lines[reception_index + 1 :]).strip()
    if not observation:
        issues.append("two_stage_observation_section_empty")
    if not reception:
        issues.append("two_stage_reception_section_empty")
    return observation, reception, tuple(issues)


def _realize_grounded_sentence_plan(
    sentence_plan: GroundedSentencePlan,
    plan: GroundedObservationPlan,
    resolver: EvidenceSpanResolver,
    *,
    human_reception_surface: GroundedHumanReceptionSurface | None = None,
    selected_subjective_input: SelectedSubjectiveReceptionInputV1 | None = None,
    neutral_received_contrast_ids: frozenset[str] = frozenset(),
    joined_unfinished_appraisal_ids: frozenset[str] = frozenset(),
) -> GroundedSurfaceResult:
    """Realize a SentencePlan with generic functional atoms and source text."""

    if sentence_plan.status != "generated":
        result = GroundedSurfaceResult(
            schema_version=GROUND_SURFACE_RESULT_SCHEMA_VERSION,
            generation_path=GROUND_SURFACE_GENERATION_PATH,
            status=sentence_plan.status,
            recovery_stage=sentence_plan.recovery_stage,
            text="",
            lines=(),
            required_nucleus_ids=sentence_plan.required_nucleus_ids,
            covered_required_nucleus_ids=sentence_plan.covered_required_nucleus_ids,
            required_relation_ids=sentence_plan.required_relation_ids,
            covered_required_relation_ids=sentence_plan.covered_required_relation_ids,
            unresolved_evidence_span_ids=sentence_plan.unresolved_evidence_span_ids,
            required_coverage_preserved=sentence_plan.coverage_delegated_to_separate_safety_owner,
            fact_boundary_covered=sentence_plan.fact_boundary_covered,
            human_follow_covered=sentence_plan.human_follow_covered,
            limited_opposition_covered=sentence_plan.limited_opposition_covered,
        )
    else:
        nucleus_index = {item.nucleus_id: item for item in plan.nuclei}
        relation_index = {item.relation_id: item for item in plan.relations}
        surface_lines: list[GroundedSurfaceLine] = []
        for line in sentence_plan.lines:
            realized_line = (
                human_reception_surface.text
                if (
                    human_reception_surface is not None
                    and line.binding.line_role == "human_follow"
                )
                else _realize_line(
                    line,
                    plan=plan,
                    nucleus_index=nucleus_index,
                    relation_index=relation_index,
                    resolver=resolver,
                    neutral_received_contrast_ids=neutral_received_contrast_ids,
                    joined_unfinished_appraisal_ids=joined_unfinished_appraisal_ids,
                    selected_subjective_input=selected_subjective_input,
                )
            )
            text = _clean(
                _apply_integrated_human_follow(realized_line, line.binding)
            )
            if (
                human_reception_surface is not None
                and line.binding.line_role == "human_follow"
                and text != human_reception_surface.text
            ):
                raise GroundedSentenceSurfaceError(
                    "REALIZABLE_RECEPTION_EXPRESSION_VISIBLE_BINDING_GAP"
                )
            if not text:
                continue
            binding = GroundedSentenceBinding(
                sentence_id=line.binding.sentence_id,
                line_role=line.binding.line_role,
                nucleus_ids=line.binding.nucleus_ids,
                relation_ids=line.binding.relation_ids,
                evidence_span_ids=line.binding.evidence_span_ids,
                claim_scope=line.binding.claim_scope,
                functional_atom_ids=line.binding.functional_atom_ids,
                contains_question=_line_has_authored_question(text, line.binding),
                required=line.binding.required,
            )
            surface_lines.append(
                GroundedSurfaceLine(
                    sentence_id=binding.sentence_id,
                    text=text,
                    binding=binding,
                )
            )
        observation_lines = tuple(
            line.text
            for line in surface_lines
            if line.binding.line_role != "human_follow"
        )
        reception_lines = tuple(
            line.text
            for line in surface_lines
            if line.binding.line_role == "human_follow"
        )
        observation_text = "\n".join(observation_lines).strip()
        reception_text = "\n".join(reception_lines).strip()
        text = (
            f"{OBSERVATION_SECTION_LABEL}\n{observation_text}\n\n"
            f"{RECEPTION_SECTION_LABEL}\n{reception_text}"
        ).strip()
        result = GroundedSurfaceResult(
            schema_version=GROUND_SURFACE_RESULT_SCHEMA_VERSION,
            generation_path=GROUND_SURFACE_GENERATION_PATH,
            status="generated",
            recovery_stage=sentence_plan.recovery_stage,
            text=text,
            lines=tuple(surface_lines),
            required_nucleus_ids=sentence_plan.required_nucleus_ids,
            covered_required_nucleus_ids=sentence_plan.covered_required_nucleus_ids,
            required_relation_ids=sentence_plan.required_relation_ids,
            covered_required_relation_ids=sentence_plan.covered_required_relation_ids,
            unresolved_evidence_span_ids=sentence_plan.unresolved_evidence_span_ids,
            required_coverage_preserved=(
                set(sentence_plan.required_nucleus_ids)
                <= set(sentence_plan.covered_required_nucleus_ids)
                and set(sentence_plan.required_relation_ids)
                <= set(sentence_plan.covered_required_relation_ids)
                and not sentence_plan.unresolved_evidence_span_ids
            ),
            fact_boundary_covered=sentence_plan.fact_boundary_covered,
            human_follow_covered=sentence_plan.human_follow_covered,
            limited_opposition_covered=sentence_plan.limited_opposition_covered,
        )

    issues = validate_grounded_surface_result(result, sentence_plan, plan, resolver, selected_subjective_input=selected_subjective_input)
    if issues:
        raise GroundedSentenceSurfaceError("invalid_grounded_surface_result:" + ",".join(issues))
    return result


def realize_grounded_sentence_plan(
    sentence_plan: GroundedSentencePlan,
    plan: GroundedObservationPlan,
    resolver: EvidenceSpanResolver,
) -> GroundedSurfaceResult:
    """Preserve the existing public/base realizer signature and bytes."""

    return _realize_grounded_sentence_plan(sentence_plan, plan, resolver)


def realize_grounded_sentence_plan_with_human_reception(
    sentence_plan: GroundedSentencePlan,
    plan: GroundedObservationPlan,
    resolver: EvidenceSpanResolver,
    *,
    human_reception_surface: GroundedHumanReceptionSurface | None = None,
    selected_subjective_input: SelectedSubjectiveReceptionInputV1 | None = None,
    preceding_observation: str | None = None,
    neutral_received_contrast_ids: frozenset[str] = frozenset(),
    joined_unfinished_appraisal_ids: frozenset[str] = frozenset(),
) -> tuple[GroundedSurfaceResult, tuple[SentenceSurfacePlacement, ...]]:
    """Place one preauthored final Human Reception surface without rewriting."""

    if (
        not _is_final_stage1_grounded_projection(plan)
        or type(human_reception_surface) is not GroundedHumanReceptionSurface
        or not human_reception_surface.text
        or not human_reception_surface.expression_refs
        or not human_reception_surface.visible_segment_bindings
        or human_reception_surface.recovery_stage
        != sentence_plan.recovery_stage
        or len(
            tuple(
                line
                for line in sentence_plan.lines
                if line.binding.line_role == "human_follow"
            )
        )
        != 1
        or type(plan.response_plan.human_reception_plan)
        is not GroundedHumanReceptionPlan
        or validate_grounded_human_reception_surface(
            human_reception_surface,
            plan.response_plan.human_reception_plan,
            resolver,
            plan=plan,
            selected_subjective_input=selected_subjective_input,
            preceding_observation=preceding_observation,
        )
    ):
        raise GroundedSentenceSurfaceError(
            "REALIZABLE_RECEPTION_EXPRESSION_VISIBLE_BINDING_GAP"
        )
    result = _realize_grounded_sentence_plan(
        sentence_plan,
        plan,
        resolver,
        neutral_received_contrast_ids=neutral_received_contrast_ids,
        joined_unfinished_appraisal_ids=joined_unfinished_appraisal_ids,
        human_reception_surface=human_reception_surface,
        selected_subjective_input=selected_subjective_input,
    )
    reception_lines = tuple(
        line
        for line in result.lines
        if line.binding.line_role == "human_follow"
    )
    if (
        len(reception_lines) != 1
        or reception_lines[0].text != human_reception_surface.text
    ):
        raise GroundedSentenceSurfaceError(
            "REALIZABLE_RECEPTION_EXPRESSION_VISIBLE_BINDING_GAP"
        )
    reception_line = reception_lines[0]
    reception_prefix = f"{RECEPTION_SECTION_LABEL}\n"
    prefix_index = result.text.find(reception_prefix)
    if prefix_index < 0 or result.text.find(
        reception_prefix,
        prefix_index + 1,
    ) >= 0:
        raise GroundedSentenceSurfaceError(
            "REALIZABLE_RECEPTION_EXPRESSION_VISIBLE_BINDING_GAP"
        )
    line_body_start = prefix_index + len(reception_prefix)
    if (
        result.text[
            line_body_start : line_body_start + len(reception_line.text)
        ]
        != reception_line.text
    ):
        raise GroundedSentenceSurfaceError(
            "REALIZABLE_RECEPTION_EXPRESSION_VISIBLE_BINDING_GAP"
        )

    if preceding_observation is not None and split_two_stage_surface(result.text)[0] != preceding_observation:
        raise GroundedSentenceSurfaceError('human_reception_preceding_observation_mismatch')
    placements: list[SentenceSurfacePlacement] = []
    seen_binding_refs: set[str] = set()
    prior_end = 0
    for binding in human_reception_surface.visible_segment_bindings:
        if (
            type(binding) is not ReceptionVisibleSegmentBindingV1
            or not binding.binding_ref
            or binding.binding_ref in seen_binding_refs
            or binding.human_reception_local_scalar_start != prior_end
            or not (
                0
                <= binding.human_reception_local_scalar_start
                < binding.human_reception_local_scalar_end
                <= len(human_reception_surface.text)
            )
        ):
            raise GroundedSentenceSurfaceError(
                "REALIZABLE_RECEPTION_EXPRESSION_VISIBLE_BINDING_GAP"
            )
        seen_binding_refs.add(binding.binding_ref)
        prior_end = binding.human_reception_local_scalar_end
        line_start = binding.human_reception_local_scalar_start
        line_end = binding.human_reception_local_scalar_end
        body_start = line_body_start + line_start
        body_end = line_body_start + line_end
        source_segment = human_reception_surface.text[line_start:line_end]
        line_segment = reception_line.text[line_start:line_end]
        body_segment = result.text[body_start:body_end]
        digests = {
            hashlib.sha256(value.encode("utf-8")).hexdigest()
            for value in (source_segment, line_segment, body_segment)
        }
        if digests != {binding.surface_span_sha256}:
            raise GroundedSentenceSurfaceError(
                "REALIZABLE_RECEPTION_EXPRESSION_VISIBLE_BINDING_GAP"
            )
        placements.append(
            SentenceSurfacePlacement(
                binding_ref=binding.binding_ref,
                sentence_id=reception_line.sentence_id,
                line_scalar_start=line_start,
                line_scalar_end=line_end,
                body_scalar_start=body_start,
                body_scalar_end=body_end,
            )
        )
    if (
        prior_end != len(human_reception_surface.text)
        or tuple(
            expression_ref
            for binding in human_reception_surface.visible_segment_bindings
            for expression_ref in binding.expression_refs
        )
        != human_reception_surface.expression_refs
        or tuple(
            move_id
            for binding in human_reception_surface.visible_segment_bindings
            for move_id in binding.move_ids
        )
        != human_reception_surface.realized_move_ids
    ):
        raise GroundedSentenceSurfaceError(
            "REALIZABLE_RECEPTION_EXPRESSION_VISIBLE_BINDING_GAP"
        )
    return result, tuple(placements)


def build_grounded_surface_result(
    plan: GroundedObservationPlan,
    resolver: EvidenceSpanResolver,
    *,
    recovery_stage: RecoveryStage = "full",
) -> GroundedSurfaceResult:
    sentence_plan = build_grounded_sentence_plan(
        plan,
        resolver,
        recovery_stage=recovery_stage,
    )
    return realize_grounded_sentence_plan(sentence_plan, plan, resolver)


def build_reception_recovery_sentence_plan(
    base_sentence_plan: GroundedSentencePlan,
    plan: GroundedObservationPlan,
    resolver: EvidenceSpanResolver,
    *,
    recovery_stage: RecoveryStage,
) -> GroundedSentencePlan:
    """Change only reception recovery while preserving observation lines."""

    if recovery_stage not in GROUND_RECOVERY_STAGES:
        raise GroundedSentenceSurfaceError(
            f"unsupported_recovery_stage:{recovery_stage}"
        )
    if base_sentence_plan.status != "generated":
        candidate = replace(
            base_sentence_plan,
            recovery_stage=recovery_stage,
        )
    else:
        reception_plan = plan.response_plan.human_reception_plan
        if reception_plan is None or not reception_plan.required:
            raise GroundedSentenceSurfaceError("human_reception_plan_missing")
        try:
            contract_atoms = _reception_contract_atoms(
                reception_plan,
                recovery_stage, plan=plan, resolver=resolver,
            )
            recovery_clause_plans = build_grounded_reception_clause_plans(
                reception_plan,
                recovery_stage, plan=plan, resolver=resolver,
            )
        except GroundedHumanReceptionSurfaceError as exc:
            raise GroundedSentenceSurfaceError(str(exc)) from exc
        lines: list[GroundedSentencePlanLine] = []
        for line in base_sentence_plan.lines:
            if line.binding.line_role != "human_follow":
                lines.append(line)
                continue
            atom_ids: list[str] = []
            contract_inserted = False
            for atom in line.binding.functional_atom_ids:
                if atom.startswith("recovery:"):
                    atom_ids.append(f"recovery:{recovery_stage}")
                elif atom.startswith("reception_"):
                    if not contract_inserted:
                        atom_ids.extend(contract_atoms)
                        contract_inserted = True
                else:
                    atom_ids.append(atom)
            if not contract_inserted:
                atom_ids.extend(contract_atoms)
            lines.append(
                replace(
                    line,
                    reception_clause_plans=recovery_clause_plans,
                    binding=replace(
                        line.binding,
                        functional_atom_ids=_dedupe(atom_ids),
                    ),
                )
            )
        candidate = replace(
            base_sentence_plan,
            recovery_stage=recovery_stage,
            lines=tuple(lines),
        )
    issues = validate_grounded_sentence_plan(candidate, plan, resolver)
    if issues:
        raise GroundedSentenceSurfaceError(
            "invalid_grounded_reception_recovery_plan:" + ",".join(issues)
        )
    return candidate


def build_plan_preserving_recovery_sequence(
    plan: GroundedObservationPlan,
    resolver: EvidenceSpanResolver,
) -> tuple[GroundedSurfaceResult, ...]:
    """Render eligible RR7 stages without weakening the original depth."""

    base_sentence_plan = build_grounded_sentence_plan(
        plan,
        resolver,
        recovery_stage="full",
    )
    surfaces: list[GroundedSurfaceResult] = []
    reception_plan = plan.response_plan.human_reception_plan
    for stage in GROUND_RECOVERY_STAGES:
        try:
            sentence_plan = (
                base_sentence_plan
                if stage == "full"
                else build_reception_recovery_sentence_plan(
                    base_sentence_plan,
                    plan,
                    resolver,
                    recovery_stage=stage,
                )
            )
        except GroundedSentenceSurfaceError:
            if (
                stage == "minimal_grounded"
                and reception_plan is not None
                and (
                    reception_plan.depth_policy.level != "minimal"
                    or reception_plan.depth_policy.safety_mode != "standard"
                    or len(reception_plan.moves) != 1
                )
            ):
                continue
            raise
        surfaces.append(
            realize_grounded_sentence_plan(
                sentence_plan,
                plan,
                resolver,
            )
        )
    return tuple(surfaces)


def validate_grounded_sentence_plan(
    sentence_plan: GroundedSentencePlan,
    plan: GroundedObservationPlan,
    resolver: EvidenceSpanResolver,
) -> tuple[str, ...]:
    issues: list[str] = []
    if sentence_plan.schema_version != GROUND_SENTENCE_PLAN_SCHEMA_VERSION:
        issues.append("sentence_plan_schema_version_mismatch")
    if sentence_plan.generation_path != GROUND_SURFACE_GENERATION_PATH:
        issues.append("sentence_plan_generation_path_mismatch")
    if sentence_plan.source_plan_schema_version != GROUND_OBSERVATION_PLAN_SCHEMA_VERSION:
        issues.append("source_plan_schema_version_mismatch")
    if sentence_plan.recovery_stage not in GROUND_RECOVERY_STAGES:
        issues.append("unsupported_recovery_stage")

    nucleus_index = {item.nucleus_id: item for item in plan.nuclei}
    relation_index = {item.relation_id: item for item in plan.relations}
    nucleus_ids = set(nucleus_index)
    relation_ids = set(relation_index)
    seen_sentence_ids: set[str] = set()
    expected_limits = _answer_limit_lines(plan, resolver, sentence_plan.recovery_stage)
    actual_limits = tuple(line for line in sentence_plan.lines
                          if line.binding.claim_scope == "unresolved_answer_interpretation")
    if tuple(replace(line, binding=replace(line.binding, sentence_id="")) for line in actual_limits) != expected_limits:
        issues.append("answer_limit_disclosure_mismatch")
    for line in sentence_plan.lines:
        binding = line.binding
        if (
            binding.line_role != "human_follow"
            and line.reception_clause_plans
        ):
            issues.append(
                f"reception_clause_plan_leaked:{binding.sentence_id}"
            )
        if binding.sentence_id in seen_sentence_ids:
            issues.append(f"duplicate_sentence_id:{binding.sentence_id}")
        seen_sentence_ids.add(binding.sentence_id)
        if binding.contains_question:
            issues.append(f"question_binding_forbidden:{binding.sentence_id}")
        if not binding.evidence_span_ids:
            issues.append(f"sentence_without_evidence:{binding.sentence_id}")
        for nucleus_id in binding.nucleus_ids:
            if nucleus_id not in nucleus_ids:
                issues.append(f"unknown_nucleus:{binding.sentence_id}:{nucleus_id}")
        for relation_id in binding.relation_ids:
            if relation_id not in relation_ids:
                issues.append(f"unknown_relation:{binding.sentence_id}:{relation_id}")
        if binding.relation_ids and line.surface_function not in _RELATION_REALIZING_FUNCTIONS:
            issues.append(f"relation_binding_not_realized:{binding.sentence_id}")
        for span_id in binding.evidence_span_ids:
            if not _EVIDENCE_ID_RE.fullmatch(span_id):
                issues.append(f"synthetic_or_invalid_evidence_id:{binding.sentence_id}:{span_id}")
        for span_id in resolver.unresolved_ids(binding.evidence_span_ids):
            issues.append(f"unresolved_evidence_id:{binding.sentence_id}:{span_id}")

    deliveries: dict[str, list[GroundedSentencePlanLine]] = {}
    for line in sentence_plan.lines:
        for nucleus_id in line.binding.nucleus_ids:
            deliveries.setdefault(nucleus_id, []).append(line)
        if line.binding.relation_ids and not any(
            atom.startswith("relation_surface_role:")
            for atom in line.binding.functional_atom_ids
        ):
            issues.append(f"relation_surface_role_missing:{line.binding.sentence_id}")
        if line.binding.line_role == "human_follow" and (
            "human_follow_delivery:separate"
            not in line.binding.functional_atom_ids
        ):
            issues.append(f"human_follow_delivery_missing:{line.binding.sentence_id}")
        if "human_follow_delivery:integrated" in line.binding.functional_atom_ids:
            issues.append(f"human_follow_integrated_delivery_forbidden:{line.binding.sentence_id}")
    for nucleus_id, lines in deliveries.items():
        if len(lines) < 2:
            continue
        later_has_distinct_responsibility = any(
            line.binding.relation_ids
            or line.binding.line_role in {
                "fact_boundary",
                "limited_opposition",
            }
            or "human_follow_delivery:separate" in line.binding.functional_atom_ids
            for line in lines[1:]
        )
        if not later_has_distinct_responsibility:
            issues.append(f"duplicate_anchor_delivery_without_new_role:{nucleus_id}")

    separate_expected = plan.safety_policy.safety_kind in _SEPARATE_SAFETY_KINDS
    if separate_expected:
        if sentence_plan.status != "separate_safety_owner":
            issues.append("separate_safety_owner_status_missing")
        if sentence_plan.lines:
            issues.append("generic_lines_created_for_separate_safety")
        if not sentence_plan.coverage_delegated_to_separate_safety_owner:
            issues.append("separate_safety_coverage_delegation_missing")
        return _dedupe(issues)

    if plan.input_profile.material_quality == "empty":
        if sentence_plan.status != "unavailable" or sentence_plan.lines:
            issues.append("empty_input_must_be_unavailable")
        return _dedupe(issues)

    if sentence_plan.status != "generated":
        issues.append("generated_sentence_plan_status_missing")
    if plan.response_plan.surface_shape != "two_stage":
        issues.append("mandatory_two_stage_surface_shape_missing")
    missing_nuclei = set(sentence_plan.required_nucleus_ids) - set(sentence_plan.covered_required_nucleus_ids)
    missing_relations = set(sentence_plan.required_relation_ids) - set(sentence_plan.covered_required_relation_ids)
    if missing_nuclei:
        issues.append("missing_required_nucleus_coverage")
    if missing_relations:
        issues.append("missing_required_relation_coverage")
    if sentence_plan.unresolved_evidence_span_ids:
        issues.append("unresolved_sentence_evidence")
    if plan.coverage_requirements.fact_boundary_required and not sentence_plan.fact_boundary_covered:
        issues.append("fact_boundary_not_covered")
    if plan.coverage_requirements.human_follow_required and not sentence_plan.human_follow_covered:
        issues.append("human_follow_not_covered")
    if plan.coverage_requirements.human_follow_required:
        reception_plan = plan.response_plan.human_reception_plan
        reception_lines = tuple(
            line
            for line in sentence_plan.lines
            if line.binding.line_role == "human_follow"
        )
        if reception_plan is None or not reception_plan.required:
            issues.append("human_reception_plan_missing")
        if len(reception_lines) != 1:
            issues.append("two_stage_reception_line_count_invalid")
        else:
            reception_line = reception_lines[0]
            binding = reception_line.binding
            atoms = tuple(binding.functional_atom_ids)
            reception_atoms = tuple(
                atom for atom in atoms if atom.startswith("reception_")
            )
            if "human_follow_delivery:separate" not in atoms:
                issues.append("two_stage_reception_line_missing")
            if reception_line.surface_function != "render_human_follow":
                issues.append("human_reception_surface_owner_invalid")
            expected_clause_plans = (
                build_grounded_reception_clause_plans(
                    reception_plan,
                    sentence_plan.recovery_stage, plan=plan, resolver=resolver,
                )
                if reception_plan is not None
                else ()
            )
            if not reception_line.reception_clause_plans:
                issues.append("human_reception_clause_plan_missing")
            elif (
                reception_line.reception_clause_plans
                != expected_clause_plans
            ):
                issues.append("human_reception_clause_plan_mismatch")
            flattened_move_ids = tuple(
                move_id
                for clause in reception_line.reception_clause_plans
                for move_id in clause.move_ids
            )
            if len(flattened_move_ids) != len(set(flattened_move_ids)):
                issues.append("human_reception_clause_move_duplicate")
            if binding.relation_ids or any(
                atom.startswith("relation:")
                or atom.startswith("relation_surface_role:")
                for atom in atoms
            ):
                issues.append("human_reception_relation_owner_forbidden")
            if any(
                atom.startswith("observation_surface_role:")
                or atom.startswith("semantic_arc:")
                for atom in atoms
            ):
                issues.append("human_reception_observation_atom_forbidden")
            if any(
                atom in {"identity_claim_not_fact", "input_grounded_opposition"}
                for atom in atoms
            ):
                issues.append("human_reception_fact_boundary_owner_forbidden")

            if reception_plan is not None:
                issues.extend(
                    validate_grounded_human_reception_plan(
                        reception_plan,
                        expected_target_ids=plan.response_plan.human_follow_target_ids,
                        nucleus_index=nucleus_index,
                        resolver=resolver,
                        safety_kind=plan.safety_policy.safety_kind,
                        material_quality=plan.input_profile.material_quality,
                        final_source_fidelity=_is_final_stage1_grounded_projection(plan),
                    )
                )
                expected_nucleus_ids = _dedupe(
                    (
                        *reception_plan.target_nucleus_ids,
                        *reception_plan.support_nucleus_ids,
                    )
                )
                if binding.nucleus_ids != expected_nucleus_ids:
                    issues.append("human_reception_target_mismatch")
                if (
                    binding.evidence_span_ids
                    != tuple(reception_plan.source_evidence_span_ids)
                ):
                    issues.append("human_reception_source_evidence_mismatch")
                if resolver.unresolved_ids(
                    reception_plan.source_evidence_span_ids
                ):
                    issues.append("human_reception_source_evidence_unresolved")

                expected_contract_atoms = _reception_contract_atoms(
                    reception_plan,
                    sentence_plan.recovery_stage, plan=plan, resolver=resolver,
                )
                # Contract atoms list act kinds once; per-Move atoms below
                # independently preserve every target and repeated act duty.
                expected_acts = _dedupe(
                    f"reception_act:{act}"
                    for act in reception_active_acts(
                        reception_plan,
                        sentence_plan.recovery_stage,
                    )
                )
                actual_acts = tuple(
                    atom
                    for atom in reception_atoms
                    if atom.startswith("reception_act:")
                )
                if not actual_acts:
                    issues.append("human_reception_act_missing")
                elif actual_acts != expected_acts:
                    issues.append("human_reception_act_mismatch")
                if reception_atoms != expected_contract_atoms:
                    issues.append("human_reception_contract_atom_mismatch")
                if not set(
                    atom
                    for atom in expected_contract_atoms
                    if atom.startswith("reception_follow_")
                ).issubset(reception_atoms):
                    issues.append("human_reception_follow_contract_missing")
                expected_speaker = reception_effective_speaker_presence(
                    reception_plan,
                    sentence_plan.recovery_stage,
                )
                if not {
                    f"reception_stance:{reception_plan.stance}",
                    f"reception_speaker:{expected_speaker}",
                }.issubset(reception_atoms):
                    issues.append("human_reception_stance_contract_missing")
                expected_reference_mode = reception_effective_reference_mode(
                    reception_plan,
                    sentence_plan.recovery_stage,
                )
                if not {
                    f"reception_reference:{expected_reference_mode}",
                    (
                        "reception_quote_policy:"
                        f"{reception_plan.quote_policy.mode}"
                    ),
                }.issubset(reception_atoms):
                    issues.append("human_reception_reference_policy_missing")
                try:
                    (
                        expected_min_sentences,
                        expected_max_sentences,
                    ) = reception_effective_sentence_budget(
                        reception_plan,
                        sentence_plan.recovery_stage,
                    )
                except GroundedHumanReceptionSurfaceError as exc:
                    issues.append(str(exc))
                    expected_min_sentences, expected_max_sentences = (0, 0)
                if not {
                    "reception_sentence_budget:one_to_three",
                    f"reception_sentence_min:{expected_min_sentences}",
                    f"reception_sentence_max:{expected_max_sentences}",
                }.issubset(reception_atoms):
                    issues.append("human_reception_sentence_budget_invalid")
                if "reception_distinctness:required" not in reception_atoms:
                    issues.append(
                        "human_reception_distinctness_contract_missing"
                    )
                if "reception_non_enumeration:required" not in reception_atoms:
                    issues.append(
                        "human_reception_non_enumeration_contract_missing"
                    )
                bounded_counterposition = (
                    "bounded_counter_self_denial"
                    in reception_active_acts(
                        reception_plan,
                        sentence_plan.recovery_stage,
                    )
                )
                if bounded_counterposition and not {
                    "reception_speaker:explicit_emlis",
                    "reception_reference:explicit_emlis_counterposition",
                }.issubset(reception_atoms):
                    issues.append("self_denial_explicit_stance_missing")
        if reception_lines and sentence_plan.lines[-1] is not reception_lines[-1]:
            issues.append("two_stage_reception_line_must_be_last")
        if any(
            line.binding.line_role != "human_follow"
            and any(
                atom.startswith("human_follow:")
                or atom.startswith("human_follow_delivery:")
                or atom.startswith("human_follow_contribution:")
                or atom.startswith("reception_")
                for atom in line.binding.functional_atom_ids
            )
            for line in sentence_plan.lines
        ):
            issues.append("human_follow_atom_leaked_into_observation_section")
            issues.append("human_reception_atom_leaked_into_observation_section")
    if plan.safety_policy.safety_kind == TRIAGE_SELF_DENIAL_SAFE_STATE_ANSWER:
        opposition_required = (
            _self_denial_opposition_relation(plan, nucleus_index, relation_index)
            is not None
        )
        if opposition_required and not sentence_plan.limited_opposition_covered:
            issues.append("self_denial_limited_opposition_not_covered")
        required_roles = {"fact_boundary"}
        if opposition_required:
            required_roles.add("limited_opposition")
        roles = {line.binding.line_role for line in sentence_plan.lines}
        if not required_roles <= roles:
            issues.append("self_denial_overlay_roles_missing")
    if plan.input_profile.material_quality == "short_state_sufficient":
        if any(line.binding.contains_question for line in sentence_plan.lines):
            issues.append("short_state_question_escape")
    return _dedupe(issues)


def validate_grounded_surface_result(
    result: GroundedSurfaceResult,
    sentence_plan: GroundedSentencePlan,
    plan: GroundedObservationPlan,
    resolver: EvidenceSpanResolver,
    *,
    selected_subjective_input: SelectedSubjectiveReceptionInputV1 | None = None,
) -> tuple[str, ...]:
    issues: list[str] = []
    if result.schema_version != GROUND_SURFACE_RESULT_SCHEMA_VERSION:
        issues.append("surface_schema_version_mismatch")
    if result.generation_path != GROUND_SURFACE_GENERATION_PATH:
        issues.append("surface_generation_path_mismatch")
    if result.recovery_stage != sentence_plan.recovery_stage:
        issues.append("surface_recovery_stage_mismatch")
    if not result.public_reply_path_connected:
        issues.append("public_reply_path_must_be_connected_at_i5")
    if result.completed_semantic_template_used:
        issues.append("completed_semantic_template_used")
    if result.label_assembly_used:
        issues.append("label_assembly_used")
    if result.fixture_semantic_pattern_used:
        issues.append("fixture_semantic_pattern_used")
    if result.synthetic_evidence_id_used:
        issues.append("synthetic_evidence_id_used")

    if result.status == "generated":
        if not result.text or not result.lines:
            issues.append("generated_surface_empty")
        _observation, _reception, two_stage_issues = split_two_stage_surface(result.text)
        issues.extend(two_stage_issues)
        if not result.required_coverage_preserved:
            issues.append("required_coverage_not_preserved")
        question_scan = result.text
        for line in result.lines:
            if (line.binding.claim_scope == "unresolved_answer_interpretation"
                    and not _line_has_authored_question(line.text, line.binding)):
                question_scan = question_scan.replace(line.text, "", 1)
        if _QUESTION_RE.search(question_scan):
            issues.append("surface_question_forbidden")
        for line in result.lines:
            if line.binding.contains_question:
                issues.append(f"surface_line_contains_question:{line.sentence_id}")
            if not line.text:
                issues.append(f"surface_line_empty:{line.sentence_id}")
            for span_id in resolver.unresolved_ids(line.binding.evidence_span_ids):
                issues.append(f"surface_unresolved_evidence:{line.sentence_id}:{span_id}")

        if plan.coverage_requirements.human_follow_required:
            reception_plan = plan.response_plan.human_reception_plan
            reception_lines = tuple(
                line
                for line in result.lines
                if line.binding.line_role == "human_follow"
            )
            if reception_plan is None or not reception_plan.required:
                issues.append("human_reception_plan_missing")
            elif len(reception_lines) != 1:
                issues.append("human_reception_surface_line_count_invalid")
            else:
                reception_line = reception_lines[0]
                reception_plan_line = next(
                    line
                    for line in sentence_plan.lines
                    if line.binding.line_role == "human_follow"
                )
                if _is_final_stage1_grounded_projection(plan):
                    try:
                        expected_reception = (
                            replay_source_grounded_human_reception_from_plan(
                                reception_plan,
                                {
                                    item.nucleus_id: item
                                    for item in plan.nuclei
                                },
                                resolver,
                                plan=plan,
                                recovery_stage=sentence_plan.recovery_stage,
                                clause_plans=(
                                    reception_plan_line.reception_clause_plans
                                ),
                                selected_subjective_input=selected_subjective_input,
                                preceding_observation=_observation,
                            )
                        )
                        if expected_reception.text != reception_line.text:
                            raise GroundedHumanReceptionSurfaceError(
                                "human_reception_surface_replay_mismatch"
                            )
                    except GroundedHumanReceptionSurfaceError as exc:
                        issues.append(
                            "human_reception_surface_contract_invalid:"
                            f"{exc}"
                        )
                else:
                    quote_values = tuple(
                        _RECEPTION_QUOTE_RE.findall(reception_line.text)
                    )
                    terminal_kinds = tuple(
                        atom.split(":", 1)[1]
                        for atom in reception_line.binding.functional_atom_ids
                        if atom.startswith("reception_terminal_predicate:")
                    )
                    try:
                        expected_reception_surface = (
                            realize_grounded_human_reception(
                                reception_plan,
                                {
                                    item.nucleus_id: item
                                    for item in plan.nuclei
                                },
                                resolver,
                                recovery_stage=sentence_plan.recovery_stage,
                                clause_plans=(
                                    reception_plan_line.reception_clause_plans
                                ),
                            )
                        )
                    except GroundedHumanReceptionSurfaceError as exc:
                        issues.append(
                            "human_reception_surface_contract_invalid:"
                            f"{exc}"
                        )
                    else:
                        reception_surface = replace(
                            expected_reception_surface,
                            text=reception_line.text,
                            terminal_predicate_kinds=terminal_kinds,
                            sentence_count=len(
                                tuple(
                                    part.strip()
                                    for part in _RECEPTION_SENTENCE_END_RE.split(
                                        reception_line.text
                                    )
                                    if part.strip()
                                )
                            ),
                            source_anchor_count=len(quote_values),
                            source_anchor_max_visible_chars=max(
                                (len(value) for value in quote_values),
                                default=0,
                            ),
                        )
                        issues.extend(
                            validate_grounded_human_reception_surface(
                                reception_surface,
                                reception_plan,
                                resolver,
                                plan=plan,
                                selected_subjective_input=selected_subjective_input,
                                preceding_observation=_observation,
                            )
                        )
    elif result.status == "separate_safety_owner":
        if plan.safety_policy.safety_kind not in _SEPARATE_SAFETY_KINDS:
            issues.append("unexpected_separate_safety_owner")
        if result.text or result.lines:
            issues.append("generic_surface_created_for_separate_safety")
    elif result.status == "unavailable":
        if plan.input_profile.material_quality != "empty":
            issues.append("unexpected_unavailable_surface")
        if result.text or result.lines:
            issues.append("unavailable_surface_must_be_empty")
    else:
        issues.append("unsupported_surface_status")

    if result.fact_boundary_covered != sentence_plan.fact_boundary_covered:
        issues.append("fact_boundary_coverage_mismatch")
    if result.human_follow_covered != sentence_plan.human_follow_covered:
        issues.append("human_follow_coverage_mismatch")
    if result.limited_opposition_covered != sentence_plan.limited_opposition_covered:
        issues.append("limited_opposition_coverage_mismatch")
    return _dedupe(issues)


__all__ = [
    "GROUND_SENTENCE_PLAN_SCHEMA_VERSION",
    "GROUND_SURFACE_RESULT_SCHEMA_VERSION",
    "GROUND_SURFACE_GENERATION_PATH",
    "GROUND_BODY_ONLY_WITNESS_SCHEMA_VERSION",
    "OBSERVATION_SECTION_LABEL",
    "RECEPTION_SECTION_LABEL",
    "split_two_stage_surface",
    "DIRECTIONAL_GROUNDED_RELATION_TYPES",
    "GROUND_RECOVERY_STAGES",
    "GroundedSentenceSurfaceError",
    "GroundedReceptionClausePlan",
    "SurfaceClauseUnit",
    "GroundedSentenceBinding",
    "GroundedSentencePlanLine",
    "GroundedSentencePlan",
    "GroundedSurfaceLine",
    "GroundedSurfaceResult",
    "SentenceSurfacePlacement",
    "GroundedBodyLineWitness",
    "GroundedBodySentenceWitness",
    "GroundedBodyQuoteWitness",
    "GroundedBodyMarkerWitness",
    "GroundedBodyOnlyWitness",
    "parse_grounded_surface_body_bytes",
    "expected_human_follow_role",
    "relation_surface_role",
    "realize_grounded_human_follow_text",
    "build_grounded_sentence_plan",
    "realize_grounded_sentence_plan",
    "realize_grounded_sentence_plan_with_human_reception",
    "build_grounded_surface_result",
    "build_reception_recovery_sentence_plan",
    "build_plan_preserving_recovery_sequence",
    "validate_grounded_sentence_plan",
    "validate_grounded_surface_result",
]


def realize_emlis_history_line(line_plan):
    """Realize a typed, separately admitted connection after Layer 1 and 2."""
    from cocolon_meaning_experience_engine.emlis_thread_history import HistoryLinePlanV1
    from datetime import datetime
    if type(line_plan) is not HistoryLinePlanV1 or line_plan.relation != 'REPEATED_EXPLICIT_WORDING':
        raise GroundedSentenceSurfaceError('history_relation_not_admitted')
    if not line_plan.current_evidence_refs or not line_plan.past_evidence_refs or line_plan.current_text != line_plan.past_text:
        raise GroundedSentenceSurfaceError('history_evidence_not_bound')
    if any(x in line_plan.current_text for x in ('「','」','\n')):
        raise GroundedSentenceSurfaceError('history_anchor_quote_not_supported')
    date = datetime.fromisoformat(line_plan.recorded_at.replace('Z','+00:00')).date().isoformat()
    return _join_quotes(
        (f"「{line_plan.current_text}」", f"「{line_plan.past_text}」"),
        relation="repeated_explicit_wording", prior_date=date,
    )
