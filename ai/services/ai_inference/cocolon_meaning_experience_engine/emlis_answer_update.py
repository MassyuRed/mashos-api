from __future__ import annotations

"""Pure Q1 meaning updates; successful meaning never depends on prose.

The supported correction grammar identifies a whole source clause (quoted
withdrawal), or an unambiguous occasion-bound self state. Other corrections
are explicitly unresolved. A missing parser rule is not a user-information
deficit and can never deactivate a prior claim.
"""

from dataclasses import asdict, dataclass, replace
import re

import emlis_ai_grounded_observation_plan as gp
from emlis_ai_evidence_ledger_service import EvidenceLedgerValidationReport, _detect_type
from emlis_ai_grounded_human_reception import final_reception_source_anchor_text
from emlis_ai_safety_triage import classify_emlis_safety_triage_text, TRIAGE_SAFE_OBSERVATION

from .contracts import GenerationRequest
from .emlis_self_understanding import self_understanding_wish_answer
from .emlis_question import (
    PERSONAL_SELF_UNDERSTANDING_FOCUS, _OPEN_SELF_UNDERSTANDING,
    PERSONAL_FEELING_CIRCUMSTANCE, PERSONAL_EXPERIENCE_REASON, PERSONAL_UNSPECIFIED_CONCERN, original_meaning_plan,
    unspecified_concern_focus, validate_question_binding, witnessed_concern_answer_clauses, _APPRAISAL_STANDARD,
)
from .emlis_question_wording import legacy_question_prompt, received_question_event, same_question_prompt
from .emlis_thread_contracts import (
    ANSWER_FIELD, THREAD_SCHEMA, AnswerMeaningUpdateV1,
    AnswerTemporalBindingV1, EmlisAnswerUpdateItemV1, EmlisMeaningCheckpointV1,
    EmlisUnresolvedPartV1,
)
from .setting_concern import setting_concern_detail, _setting_question
from .emlis_thread_source import AdmittedEmlisThread, admit_emlis_thread, identity

_UNKNOWN = re.compile(r"^(?:まだ|よく)?(?:分からない|わからない|分かりません|わかりません)(?:です)?$")
_CORRECTION_META = re.compile(r"^(?:書き方|記録|書いた内容|表現)(?:を|が)(?:間違えた|間違っていた|誤っていた)(?:んです|です)?$")
_WITHDRAWAL = re.compile(r"^「(?P<old>[^「」]+)」(?:という(?:記録|読み|部分))?は(?:違います|違う|誤りです|間違いです|取り消します)$")
_REPLACEMENT = re.compile(r"^「(?P<old>[^「」]+)」(?:ではなく|は誤りで)[、,]?「(?P<new>[^「」]+)」(?:です|でした)?$")
_THEN = re.compile(r"^(?:あの時|その時|当時)(?:は|も)?(?:本当は|実際は)?[、,\s]*")
_NOW = re.compile(r"^(?:今|現在)(?:は|も)[、,\s]*")
_FEELING = re.compile(r"^(?:私は|私も|自分は|私には|僕には)?(?:少し|とても|本当は|まだ|全然|あまり)?(?:嬉し|うれし|寂し|さびし|悲し|苦し|つら|辛|怖|こわ|重|楽し|軽)(?:い|かった|くない|くなかった)(?:です)?$")
_PAST = re.compile(r"(?:た|だった|でした|ました)(?:んです|のです|です)?$")
_EXPERIENCE_REASON_ANSWER = re.compile(
    r'[^。！？!?「」『』\r\n]{2,100}(?:た|だ|ない)(?:から|ため)(?:です|でした)')


def colloquial_answer_time_feeling(text):
    """Recognize the written degree without substituting words in the answer."""
    degree = 'ちょっと'
    return (text.startswith(degree) and not _PAST.search(text)
            and _FEELING.fullmatch('少し' + text[len(degree):]) is not None)


_BELIEF = re.compile(r"^.+(?:と思った|と感じた|と思いました|と感じました)$")
_FOREIGN_HOST = re.compile(r"(?:と|って).{1,16}(?:は|が|も)(?:思|感じ|言)|^(?:彼|彼女|母|父|妹|弟|兄|姉|友人|上司)(?:は|が|も)")
_PERCEIVED_REACTION = re.compile(r"^.+(?:ようで|ように感じて|気がして|と思って)[、,](?:少し|とても|まだ)?(?:重|苦し|つら|辛|怖|悲し|寂し|嬉し|うれし|軽)(?:かった|くなかった)(?:です)?$")
_SELF_CORRECTIVE_STATE = re.compile(r"^.+(?:のではなく|ではなく)[、,]?(?:私|自分)(?:では|は|も).+(?:していた|していなかった|できなかった)(?:です)?$")
_OTHER_TIME = re.compile(r"^(?:昨日|一昨日|先週|去年|昨年|別の日|翌日|今日)(?:は|も|の)?")
_UNCONFIRMED_CIRCUMSTANCE = re.compile(r"[「」『』?？]|かもしれ|だろう|たら|なら|らしい|そうだ|と聞|と言")
_ABSENCE_REASON = re.compile(
    r'(?:彼|彼女|母|父|妹|弟|兄|姉|友人|上司)(?:は|が|も)[、，,]?'
    r'(?:(?:今度|今回|次回|今週|来週|今月|来月)(?:は|も)?)?'
    r'(?:来られ|参加でき|出席でき|顔を出せ|一緒に行け)(?:ない|なかった)(?:から|ため)(?:です|でした)')


def _received_reason_target(thread, question, index, spans):
    """The new prompt asks about a reaction. An explicit reason explains that
    reaction only, never why the event happened. Keep old checkpoints stable.
    """
    if (thread.control.capability_snapshot not in {"Q3_PLUS", "Q3_PREMIUM"}
            or question.decision.target_kind != "PERSONAL_RECEIVED_MEANING"
            or not received_question_event(question.prompt_private)
            or legacy_question_prompt(question.prompt_private) == question.prompt_private
            or thread.control.interpretation_corrections or len(spans) != 1):
        return None
    reactions = [ref for ref in question.decision.affected_meaning_refs
                 if ref in index and index[ref].kind == "reaction"
                 and index[ref].semantic_frame.actor == "current_user"]
    if len(reactions) != 1:
        return None
    text = _THEN.sub("", spans[0].raw_text)
    if (not _EXPERIENCE_REASON_ANSWER.fullmatch(text)
            or _UNCONFIRMED_CIRCUMSTANCE.search(text) or _NOW.match(text)
            or _OTHER_TIME.match(text)):
        return None
    return reactions[0]


# A yes/no answer assesses the proposal; it does not create evidence for the
# unspecified activity. Complete personal content is still separately parsed.
_PROPOSAL_FEEDBACK = re.compile(r"^(?:はい|そうです|そうでした|その通りです|いいえ|違います|違いました|そうではありません|そういう意味ではありません)$")
_PAST_DESIRE = re.compile(
    r"(?:(?:私|わたし|僕|ぼく|俺|おれ|自分)(?:は|も))?"
    r"(?P<content>[^はがも、,。．.!！?？\s「」『』]+?)たかった(?:です)?$")


def _past_desire_source(text):
    """Finite past desiderative, without assigning its complement as fact.

    The kanji-plus-continuative inflection proof excludes bare -tai
    adjectives (cold/heavy/sleepy), quotes, foreign subjects and conditions.
    Kana-only ambiguous predicates remain unresolved rather than guessed.
    """
    match = _PAST_DESIRE.fullmatch(text)
    if match is None:
        return False
    head = match["content"]
    return bool((head in {"し", "やり", "なり"}
                 or (re.search(r"[一-鿿々〆〇]", head)
                     and re.search(r"[いきぎしじちぢにびぴみりえけげせぜてでねへべぺめれ]$", head)))
                and not re.search(r"と(?:思|言|聞|感じ)|って|なら|たら|もし|かもしれ|らしい|そう", head))


@dataclass(frozen=True, slots=True, repr=False)
class PreparedEmlisMeaning:
    thread: AdmittedEmlisThread
    original_plan: gp.GroundedObservationPlan
    accepted_nuclei: tuple[gp.GroundedSemanticNucleus, ...]
    checkpoint: EmlisMeaningCheckpointV1
    legacy_appraisal_retention: bool = False
    legacy_repeated_appraisal_context: bool = False
    legacy_received_appraisal_context: bool = False
    legacy_appraisal_reason: bool = False
    legacy_result_appraisal: bool = False
    legacy_appraisal_correction: bool = False
    legacy_duplicate_appraisal_source: bool = False
    legacy_shared_target_contrast: bool = False
    legacy_received_unfinished_context: bool = False
    legacy_received_reason_context: bool = False
    legacy_received_report_context: bool = False
    legacy_cognitive_feeling_scope: bool = False
    legacy_cognitive_temporal_topic: bool = False
    legacy_feeling_reason_self_scope: bool = False
    legacy_unknown_object_action_scope: bool = False
    legacy_relief_cognition_reception: bool = False
    legacy_cognitive_self_continuation: bool = False
    legacy_relief_unknown_retention: bool = False
    legacy_relief_unknown_source: bool = False
    legacy_relief_cognition_anaphora: bool = False
    legacy_relief_self_recipient: bool = False
    legacy_past_self_unknown: bool = False
    legacy_reverse_time_contrast: bool = False
    legacy_time_contrast_source: bool = False
    legacy_cognitive_feeling_orthography: bool = False
    legacy_relief_cognition_update_retention: bool = False


def _text(row, index, resolver) -> str:
    return final_reception_source_anchor_text(row.nucleus_id, index, resolver)


def _repetition_key(text: str) -> str:
    text = re.sub(r"です$", "", text)
    # Orthographic variants of the same bounded adjective are not new meaning.
    for old, new in (("うれし", "嬉し"), ("さびし", "寂し"), ("こわ", "怖"), ("つら", "辛")):
        text = text.replace(old, new)
    return text


def _base_ref(thread, plan) -> str:
    return identity("emlis-base-meaning", thread.original.envelope.envelope_id,
                    tuple(asdict(row) for row in plan.nuclei),
                    tuple(asdict(row) for row in plan.relations))


def _dependent_refs(plan, targets: tuple[str, ...]) -> tuple[str, ...]:
    # Relations/derived readings are not allowed to revive a withdrawn endpoint.
    # The other independently sourced endpoint remains active.
    return tuple(row.relation_id for row in plan.relations
                 if row.from_nucleus_id in targets or row.to_nucleus_id in targets)


def _answer_nucleus(span, *, raw: str, about_time: str, source_start: int = 0, source_end: int | None = None, outcome_standard: bool = False, prior_answer_source: str | None = None, result_appraisal_replacement: bool = False, legacy_appraisal_answer_time: bool = False, relief_cognition_slot: str | None = None, feeling_circumstance: bool = False, answered_difficulty: bool = False, changed_plan_event: bool = False, named_occasion: bool = False, allow_colloquial_feeling: bool = False, witnessed_concern_role: str | None = None, self_wish_role: str | None = None, experience_reason: bool = False, received_absence: bool = False, decision_detail: str | None = None):
    """Use the shared source grammar with a real answer field and no labels."""
    text = span.raw_text
    offset = source_start
    end = len(text) if source_end is None else source_end
    bounded = text[offset:end].strip()
    # A complete ordinary answer, or a uniquely located quoted replacement,
    # can keep the existing finite adjective grammar inside an explanation.
    # Only the new complete source range owns its operators; the old quote
    # locates the target without donating its polarity or predicate.
    explanation = re.fullmatch(r"(?P<predicate>.+)の(?:です|だ|だった)", bounded)
    explained_feeling = bool(explanation
        and not explanation["predicate"].endswith("です")
        # The complete existing finite answer grammar proves the inner
        # predicate. The shared memo lexicon is not a second admission rule:
        # its stem inventory omits otherwise supported answers such as 楽し.
        and _FEELING.fullmatch(explanation["predicate"]))
    # Parse only the admitted claim range. The old text in a correction is a
    # locator, not a source of polarity/operators for the replacement claim.
    local = {ANSWER_FIELD: bounded}
    local_span = replace(span, raw_text=bounded, detected_type=_detect_type(bounded, ()))
    safety = classify_emlis_safety_triage_text(bounded)
    kind = gp._kind_for_span(local_span, roles=(), safety_decision=safety,
                            safety_span_order={}, normalized_input=local)
    frame = gp._semantic_frame_for_span(local_span, kind=kind, roles=(), claim_ids=(),
                                        normalized_input=local)
    # The issued circumstance question, rather than the surface order of
    # fields, lets an ordinary event reply explain the original feeling.
    if answered_difficulty and feeling_circumstance and kind == "change":
        # 重なって / 続いて describes the schedule. The finite predicate
        # is the person's past inability to rest, not a change of mind.
        from .observation_setting import is_rest_constraint
        if (frame.actor == "current_user" and frame.modality == "fact" and frame.polarity == "negative"
                and about_time == "ORIGINAL_OCCASION" and is_rest_constraint(bounded)):
            kind = "constraint"
            frame = replace(frame, predicate_kind="constraint")
    if (changed_plan_event and feeling_circumstance and kind == "value"
            and frame.actor == "current_user" and frame.modality == "fact"
            and about_time == "ORIGINAL_OCCASION"):
        # 楽しみにしていた modifies the event. The assertion is that it was
        # cancelled or postponed, not a new value attributed to the writer.
        kind = "event"
        frame = replace(frame, predicate_kind="event", polarity="neutral")
    circumstance_event = (feeling_circumstance and about_time == "ORIGINAL_OCCASION"
        and kind in {"event", "action", "constraint"} and frame.modality == "fact"
        and _PAST.search(bounded) and not _UNCONFIRMED_CIRCUMSTANCE.search(bounded))
    if named_occasion and feeling_circumstance and about_time == 'ORIGINAL_OCCASION':
        # The answer supplies a target, never whether the person made it
        # on time. Likewise a message was spoken, not necessarily understood.
        kind = 'event'
        frame = replace(frame, actor='current_user', predicate_kind='event', modality='fact',
                        polarity='neutral', attribute_codes=())
        circumstance_event = True
    revised_experience = gp.source_relief_cognition_replacement(bounded, relief_cognition_slot)
    if revised_experience is not None:
        polarity, time = revised_experience
        frame = replace(frame, actor='current_user', predicate_kind='feeling', modality='feeling',
            polarity=polarity, time_scope=time, attribute_codes=(
                'operator:feeling', f'time_scope:{time}', f'thread_time:{about_time.lower()}',
                'thread_subject:independent_source_replacement',
                'thread_subject:relief_cognition_replacement:' + relief_cognition_slot,
                'lexical:preserve_source_predicate', 'lexical:no_new_sensation_family',
                'semantic_role:generic_relation_fragment',
                f'source_fragment_scalar_range:{offset}:{end}',
                'source_fragment_scalar_source:normalized_raw_text'))
        return gp.GroundedSemanticNucleus(
            f'answer:{span.span_id}', 'reaction', (span.span_id,), (ANSWER_FIELD,), (span.span_id,),
            frame, 'explicit', 1.0, 1.0, 'required', 'explicit_supplemental_answer',
            ('no_unstated_cause', 'no_third_party_intention', 'no_stable_personality'))
    if result_appraisal_replacement:
        predicate = gp._result_appraisal_predicate(bounded)
        if predicate and bounded.startswith('今は') and legacy_appraisal_answer_time:
            # Reproduce only the known pre-u257 rejection for saved meaning.
            return None
        attributes = gp._result_appraisal_predicate_attributes(predicate) if predicate else None
        if attributes is not None:
            polarity, time, codes = attributes
            if about_time in {'ANSWER_TIME', 'PRIOR_ANSWER_TIME'} and time != 'present':
                return None
            # Re-derive every evaluation operator from the replacement range.
            # The old quoted predicate is a locator, never a donor of meaning.
            frame = replace(frame, actor="current_user", predicate_kind="feeling", modality="feeling",
                polarity=polarity, time_scope=time, attribute_codes=(*codes,
                    f"time_scope:{time}", f"thread_time:{'original_occasion' if legacy_appraisal_answer_time else about_time.lower()}",
                    "thread_subject:revised_result_appraisal",
                    "lexical:preserve_source_predicate", "lexical:no_new_sensation_family",
                    "semantic_role:generic_relation_fragment", "semantic_role:final_stage1_compound_meaning",
                    f"source_fragment_scalar_range:{offset}:{end}",
                    "source_fragment_scalar_source:normalized_raw_text"))
            return gp.GroundedSemanticNucleus(
                f"answer:{span.span_id}", "reaction", (span.span_id,), (ANSWER_FIELD,), (span.span_id,),
                frame, "explicit", 1.0, 1.0, "required", "explicit_supplemental_answer",
                ("no_unstated_cause", "no_third_party_intention", "no_stable_personality"))
    nominal_explanation = gp._THREAD_NOMINAL_FEELING_EXPLANATION_RE.fullmatch(bounded)
    negative_nominal = (gp._THREAD_NEGATIVE_FEELING_COPULA_RE.fullmatch(bounded)
        or nominal_explanation and nominal_explanation['inner'].startswith('では'))
    nominal_feeling = bool((gp._THREAD_POSITIVE_FEELING_COPULA_RE.fullmatch(bounded)
        or negative_nominal or nominal_explanation)
        and kind not in {"event", "other_explicit"}
        and gp._source_operator_owner_scope_is_bound(bounded))
    # The user's complete causal clause holds the reason. The question only
    # supplies which original experience the otherwise elliptical answer explains.
    if decision_detail == 'role_image':
        # The user's interpretation is asserted, not an outcome for other participants.
        kind = 'reaction'
        frame = replace(frame, actor='current_user', predicate_kind='feeling', modality='feeling',
                        polarity='neutral', attribute_codes=('thread_subject:role_image',))
    elif decision_detail in ('consultation_reference', 'remembered_response'):
        # The answer is the writer's account. Its embedded wish is not
        # evidence that either participant actually felt or said this.
        kind = 'conclusion'
        frame = replace(frame, actor='current_user', predicate_kind='conclusion',
                        modality='uncertain', polarity='neutral',
                        attribute_codes=('thread_subject:decision_detail',))
    elif decision_detail:
        kind = 'conclusion'
        frame = replace(frame, actor='current_user', predicate_kind='conclusion',
                        attribute_codes=('thread_subject:decision_detail',))
    elif experience_reason:
        kind = 'conclusion'
        frame = replace(frame, actor='current_user', predicate_kind='conclusion',
                        attribute_codes=('thread_subject:authored_experience_reason',))
    # A finite self belief is retained as a belief, not its complement's
    # truth. The question only supplies the omitted response target.
    elif self_wish_role:
        kind = 'wish'
        # The condition stays inside the source span. It is not asserted to
        # have happened. A separate disclaimer qualifies only its own wish.
        negated = self_wish_role == 'disclaimed_wish'
        operators = ('operator:wish', 'operator:negation') if negated else ('operator:wish',)
        frame = replace(frame, actor='current_user', predicate_kind='wish', modality='wish',
            polarity='negative' if negated else 'positive',
            attribute_codes=(*operators, 'thread_subject:' + self_wish_role))
    elif witnessed_concern_role == 'observation':
        kind = 'event'
        frame = replace(frame, predicate_kind='event', modality='fact', polarity='neutral')
    elif witnessed_concern_role == 'concern':
        # The main predicate is a present feeling. Its embedded future event
        # stays within the author's unknown and never becomes a fact claim.
        kind = 'reaction'
        frame = replace(frame, predicate_kind='feeling', modality='feeling', polarity='negative')
    elif outcome_standard and _past_desire_source(bounded):
        kind = "wish"
        frame = replace(frame, predicate_kind="wish", modality="wish", polarity="positive")
    elif (any(pattern.fullmatch(bounded) for pattern in (_BELIEF, _PERCEIVED_REACTION, _SELF_CORRECTIVE_STATE))
            and not _FOREIGN_HOST.search(bounded)):
        if (not _SELF_CORRECTIVE_STATE.fullmatch(bounded)
                and re.match(r"^(?!(?:私は|私が|私も|自分は|自分が|自分も|次も))[^、,「」]{1,28}?(?:は|が|も)", bounded)):
            return None
        kind = "reaction"
        frame = replace(frame, predicate_kind="feeling", modality="feeling",
                        polarity="negative" if re.search(r"ない|なかった|重|苦|つら|辛", bounded) else "neutral")
    elif (_FEELING.fullmatch(bounded) or explained_feeling or nominal_feeling
          or allow_colloquial_feeling and colloquial_answer_time_feeling(bounded)):
        kind = "reaction"
        negative = bool(negative_nominal or re.search(r"くない|くなかった|寂|さび|悲|苦|つら|辛|怖|こわ|重", bounded))
        frame = replace(frame, predicate_kind="feeling", modality="feeling",
                        polarity="negative" if negative else "positive",
                        # The complete answer grammar is the feeling witness,
                        # including replacements whose source has no shared
                        # lexical operator. Preserve it for every admitted
                        # positive or nominal form, independently of the self pronoun.
                        attribute_codes=(frame.attribute_codes if negative and not nominal_feeling else
                            tuple(dict.fromkeys((*frame.attribute_codes, "operator:feeling")))))
    elif not circumstance_event and not gp._source_operator_owner_scope_is_bound(bounded):
        # A uniquely located, admitted answer can keep its own finite
        # copular grammar through a degree-only correction. Do not broaden
        # initial answers or the shared memo grammar with this witness.
        copular_source = (r"(?P<owner>(?:(?:私|わたし|自分|僕|ぼく|俺|おれ)"
                          r"(?:には|にも|は|も|が))?)(?:少し|とても)"
                          r"不安(?P<copula>です|でした|だ|だった)")
        previous = re.fullmatch(copular_source, prior_answer_source or "")
        revised = re.fullmatch(copular_source, bounded)
        if not (kind == "reaction" and frame.predicate_kind == "feeling"
                and frame.modality == "feeling" and previous and revised
                and previous.groupdict() == revised.groupdict()):
            return None
    if (not bounded or (not circumstance_event and not witnessed_concern_role and kind in {"event", "other_explicit"})
            or (_FOREIGN_HOST.search(bounded) and decision_detail not in ('consultation_reference', 'remembered_response')
                and not (received_absence and _ABSENCE_REASON.fullmatch(bounded)))):
        return None
    time_scope = "present" if about_time in {"ANSWER_TIME","PRIOR_ANSWER_TIME"} else "past"
    codes = tuple(c for c in frame.attribute_codes if not c.startswith(("time_scope:", "operator:change", "operator:positive_change")))
    if witnessed_concern_role:
        codes = tuple(c for c in codes if not c.startswith('operator:')) + (
            ('operator:feeling',) if witnessed_concern_role == 'concern' else ())
    frame = replace(frame, time_scope=time_scope, attribute_codes=(
        *codes, f"time_scope:{time_scope}", f"thread_time:{about_time.lower()}",
        *(("thread_subject:feeling_circumstance",) if circumstance_event else ()),
        "lexical:preserve_source_predicate", "lexical:no_new_sensation_family",
        "semantic_role:generic_relation_fragment",
        f"source_fragment_scalar_range:{offset}:{end}",
        "source_fragment_scalar_source:normalized_raw_text",
    ))
    return gp.GroundedSemanticNucleus(
        f"answer:{span.span_id}", kind, (span.span_id,), (ANSWER_FIELD,), (span.span_id,),
        frame, "explicit", 1.0, 1.0, "required", "explicit_supplemental_answer",
        ("no_unstated_cause", "no_third_party_intention", "no_stable_personality"),
    )


def _separate_reasonless_appraisal_received_source(original, thread, *, include_unfinished=False,
                                                  include_reason=False):
    """Re-prove the two unchanged source scopes before retaining their duties."""
    links = tuple(r for r in original.relations
                  if gp.source_owned_result_appraisal(r, original.nuclei))
    required = tuple(n for n in original.nuclei if n.retention == 'required')
    if len(links) != 1:
        return {}
    index = {n.nucleus_id: n for n in required}
    link = links[0]
    event, appraisal = (index.get(nid) for nid in (link.from_nucleus_id, link.to_nucleus_id))
    if event is None or appraisal is None:
        return {}
    context = (gp.source_owned_result_appraisal_context(link, original.nuclei, original.relations)
               if include_unfinished else None)
    reason = (gp.source_owned_result_appraisal_reason(link, original.nuclei, original.relations)
              if include_reason else None)
    context = context or reason
    if len(original.relations) != (3 if context else 2) or len(required) != (5 if context else 4):
        return {}
    appraisal_nodes = (context, event, appraisal) if context else (event, appraisal)
    owned = {n.nucleus_id for n in appraisal_nodes}
    rest = tuple(n for n in required if n not in appraisal_nodes)
    received_relations = tuple(r for r in original.relations
                              if not owned & {r.from_nucleus_id, r.to_nucleus_id})
    received = gp._received_contrast_group_targets(rest, received_relations)
    if not received or len(received[0]) != 1:
        return {}
    received_event, reaction = (index[ids[0]] for ids in received)
    received_relation = received_relations[0]
    if (received_relation.grounding_kind != 'user_stated_relation'
        or received_relation.source_span_ids != received_event.source_span_ids
        or (appraisal.semantic_frame.polarity, appraisal.semantic_frame.time_scope) != ('positive', 'past')
        or {c for c in appraisal.semantic_frame.attribute_codes if c.startswith('source_appraisal_')}
            != {'source_appraisal_kind:satisfaction', 'source_appraisal_degree:unmarked'}):
        return {}
    resolver = thread.resolver()
    for node in required:
        if (node.source_fields not in {('memo',), ('memo_action',)}
            or len(node.source_span_ids) != 1 or node.source_span_ids[0] not in resolver.span_ids
            or node.surface_anchor_ids != node.source_span_ids
            or node.semantic_frame.target_anchor_ids != node.source_span_ids
            or node.grounding_kind != 'explicit' or node.allowed_claim_scope != 'explicit_current_input'
            or node.semantic_frame.actor != 'current_user'):
            return {}
    first, last = (resolver.resolve(n.source_span_ids[0]) for n in (event, received_event))
    if first.source_field == last.source_field:
        # Field identity is not occasion identity. Two complete, disjoint
        # sentences can own separate duties in the same field. Re-prove the
        # full field and both actual windows; IDs or family tags alone do not
        # authorize retaining an unrelated/overlapping source contribution.
        a, b = sorted((first, last), key=lambda span: span.start_index)
        source = str(thread.original.normalized_current_input.get(a.source_field) or '')
        if (a.start_index != 0 or not a.end_index < b.start_index < b.end_index <= len(source)
            or source[a.start_index:a.end_index] != a.raw_text
            or source[b.start_index:b.end_index] != b.raw_text
            or re.fullmatch(r'[。．.]\s*', source[a.end_index:b.start_index]) is None
            or re.fullmatch(r'[。．.]?', source[b.end_index:]) is None
            or tuple(s.span_id for s in resolver.resolve_many(resolver.span_ids)
                     if s.source_field == a.source_field) != (a.span_id, b.span_id)):
            return {}
    else:
        for span in (first, last):
            source = str(thread.original.normalized_current_input.get(span.source_field) or '')
            if (span.start_index != 0 or span.end_index != len(span.raw_text)
                or re.fullmatch(re.escape(span.raw_text) + r'[。．.]?', source) is None
                or tuple(s.span_id for s in resolver.resolve_many(resolver.span_ids)
                         if s.source_field == span.source_field) != (span.span_id,)):
                return {}
    appraisal_rows = gp._explicit_result_appraisal_projections(
        first, thread.original.normalized_current_input)
    received_rows = gp._received_event_reaction_text_projections(last.raw_text)
    if (tuple(row.nucleus_suffix for row in appraisal_rows)
            != (((':reason' if reason else ':unfinished'), ':event', ':appraisal')
                if context else (':event', ':appraisal'))
        or tuple(row.nucleus_suffix for row in received_rows) != (':event', ':reaction')):
        return {}
    # The shared received grammar admits a broad giver token. Reusing it
    # must not turn SELF as giver into SELF as the receiver of the event.
    received_text = last.raw_text[received_rows[0].scalar_start:received_rows[0].scalar_end]
    giver = re.sub(r'^(?:私|自分|わたし)(?:は|が)', '', received_text).rpartition('に')[0]
    if (gp._SELF_REFERENCE_RE.search(giver) is not None
        or 'に' in received_text and not gp._source_operator_owner_scope_is_bound(received_text)):
        return {}
    for row, node, span in zip((*appraisal_rows, *received_rows),
            (*appraisal_nodes, received_event, reaction),
            (*((first,) * len(appraisal_nodes)), last, last), strict=True):
        frame = node.semantic_frame
        if (node.source_fields != (span.source_field,) or node.source_span_ids != (span.span_id,)
            or (row.kind, row.predicate_kind, row.polarity, row.modality, row.time_scope, row.attribute_codes)
                != (node.kind, frame.predicate_kind, frame.polarity, frame.modality,
                    frame.time_scope, frame.attribute_codes)):
            return {}
    return dict(appraisal_event=event, appraisal=appraisal, received_event=received_event,
                reaction=reaction, received_relation=received_relation,
                **({('reason' if reason else 'unfinished_context'): context} if context else {}))


def _retained_reasonless_shared_target_duties(original, thread, nuclei, relations, updates):
    """Keep surviving duties after one correction, without renewing the group.

    This is a response-selection proof only. It changes neither saved meaning
    nor the initial-only joint reading or the component NORMAL admission.
    """
    if len(thread.answers) != 1 or len(updates) != 1:
        return ()
    group = gp.source_owned_shared_target_appraisal_contrast(
        original.nuclei, original.relations, thread.resolver())
    if not group:
        group = _separate_reasonless_appraisal_received_source(original, thread, include_unfinished=True)
    if not group or 'reason' in group:
        return ()
    update = updates[0]
    old = group['appraisal']
    if (update.operation != 'REVISE' or update.binding_kind != 'EXPLICIT_CORRECTION'
        or update.target_meaning_refs != (old.nucleus_id,)
        or update.superseded_claim_refs != (old.nucleus_id,)
        or update.temporal_binding.about_time != 'ORIGINAL_OCCASION'):
        return ()
    answers = tuple(n for n in nuclei if n.source_fields == (ANSWER_FIELD,))
    if len(answers) != 1:
        return ()
    evaluation = answers[0]
    frame = evaluation.semantic_frame
    if (update.changed_claim_refs != (evaluation.nucleus_id,)
        or (evaluation.kind, frame.predicate_kind, frame.modality, frame.polarity,
            frame.time_scope, frame.actor) != ('reaction', 'feeling', 'feeling', 'negative', 'past', 'current_user')
        or evaluation.retention != 'required' or evaluation.grounding_kind != 'explicit'
        or evaluation.allowed_claim_scope != 'explicit_supplemental_answer'
        or {c for c in frame.attribute_codes if c.startswith('thread_time:')}
            != {'thread_time:original_occasion'}
        or {c for c in frame.attribute_codes if c.startswith('source_appraisal_')}
            != {'source_appraisal_kind:satisfaction', 'source_appraisal_degree:unmarked'}):
        return ()
    index = {n.nucleus_id: n for n in nuclei}
    event, received, reaction = (group[k] for k in ('appraisal_event', 'received_event', 'reaction'))
    context = group.get('unfinished_context')
    for node in (event, received, reaction, *((context,) if context else ())):
        retained = replace(node, semantic_frame=replace(node.semantic_frame,
            attribute_codes=tuple(c for c in node.semantic_frame.attribute_codes
                if c != 'semantic_dependency:shared_target_appraisal_contrast_v1'
                and not c.startswith('source_shared_target_'))))
        if index.get(node.nucleus_id) != retained:
            return ()
    expected = {event.nucleus_id, received.nucleus_id, reaction.nucleus_id, evaluation.nucleus_id}
    if context:
        expected.add(context.nucleus_id)
    if {n.nucleus_id for n in nuclei if n.retention == 'required'} != expected:
        return ()
    links = tuple(r for r in relations if gp.source_owned_result_appraisal(r, nuclei))
    if (len(links) != 1 or len(relations) != 2 or group['received_relation'] not in relations
        or (links[0].from_nucleus_id, links[0].to_nucleus_id) != (event.nucleus_id, evaluation.nucleus_id)
        or links[0].source_relation_ids != (update.update_ref,)):
        return ()
    return (('current_burden', (evaluation.nucleus_id,), (event.nucleus_id,)),
            # The old contrast ended with the superseded appraisal. Keep the
            # unchanged unfinished fact independently, without claiming it is
            # a cause or contrast of the new negative evaluation.
            *((('current_burden', (context.nucleus_id,), ()),) if context else ()),
            ('current_burden', (received.nucleus_id,), (reaction.nucleus_id,)))


def _retained_withdrawn_appraisal_duties(original, thread, nuclei, relations, updates):
    """Keep independent same-field survivors after withdrawing only the appraisal.

    The old cause/contrast ended at the removed evaluation. Neither edge is
    transferred to the surviving action, and no private content is promoted.
    """
    if len(thread.answers) != 1 or len(updates) != 1:
        return ()
    group = _separate_reasonless_appraisal_received_source(
        original, thread, include_unfinished=True, include_reason=True)
    if (not group or group['appraisal_event'].source_fields != group['received_event'].source_fields):
        return ()
    update, old = updates[0], group['appraisal']
    if (update.operation != 'WITHDRAW' or update.binding_kind != 'EXPLICIT_CORRECTION'
        or update.target_meaning_refs != (old.nucleus_id,)
        or update.superseded_claim_refs != (old.nucleus_id,) or update.changed_claim_refs
        or update.temporal_binding.about_time != 'ORIGINAL_OCCASION'):
        return ()
    remaining = tuple(n for n in original.nuclei if n.nucleus_id != old.nucleus_id)
    if (tuple(nuclei) != remaining or tuple(relations) != (group['received_relation'],)
        or {n.nucleus_id for n in nuclei if n.retention == 'required'}
            != {n.nucleus_id for n in original.nuclei if n.retention == 'required'} - {old.nucleus_id}):
        return ()
    context = group.get('reason') or group.get('unfinished_context')
    return (('current_burden', (group['appraisal_event'].nucleus_id,), ()),
            *((('current_burden', (context.nucleus_id,), ()),) if context else ()),
            ('current_burden', (group['received_event'].nucleus_id,), (group['reaction'].nucleus_id,)))


def _retained_relief_cognition_duties(prepared, nuclei, relations):
    """Keep each surviving explicit feeling after this pair is corrected."""
    original, thread = prepared.original_plan, prepared.thread
    pairs = gp.source_owned_relief_cognition_from_resolver(
        original.nuclei, original.relations, thread.resolver())
    if len(pairs) != 1 or prepared.checkpoint.answer_update is None:
        return ()
    left, right, contrast = pairs[0]
    inactive = set(prepared.checkpoint.inactive_claim_refs)
    if contrast.relation_id not in inactive or not inactive & {left.nucleus_id, right.nucleus_id}:
        return ()
    rest = tuple(n for n in original.nuclei if n.retention == 'required'
                 and n.nucleus_id not in {left.nucleus_id, right.nucleus_id})
    rest_ids = {n.nucleus_id for n in rest}
    edges = tuple(r for r in relations if r.retention == 'required'
                  and {r.from_nucleus_id, r.to_nucleus_id} <= rest_ids)
    if len(rest) != 2 or len(edges) != 1 or not gp._received_contrast_group_targets(rest, edges):
        return ()
    current = {n.nucleus_id: n for n in nuclei}
    if any(current.get(n.nucleus_id) != n for n in rest):
        return ()
    changed = tuple(n for n in nuclei if n.source_fields == (ANSWER_FIELD,)
        and any(c.startswith('thread_subject:relief_cognition_replacement:')
                for c in n.semantic_frame.attribute_codes))
    survivors = tuple(current[n.nucleus_id] for n in (left, right) if n.nucleus_id in current)
    required = {n.nucleus_id for n in nuclei if n.retention == 'required'}
    if (required != rest_ids | {n.nucleus_id for n in (*survivors, *changed)}
        or not 1 <= len(survivors) + len(changed) <= 2
        or any(r.retention == 'required' and r not in edges for r in relations)):
        return ()
    duties = tuple(('lived_change' if n.semantic_frame.polarity == 'positive' else 'current_burden',
                    (n.nucleus_id,), ()) for n in (*changed, *survivors))
    edge, = edges
    return (*duties, ('current_burden', (edge.from_nucleus_id,), (edge.to_nucleus_id,)))


def _independent_unknown_beside_received_pair(prepared, left, right, contrast, rest):
    """Prove the trailing unknown under its original source qualification.

    The u347 branch keeps it in Observation only. The new mixed witness also
    proves its separately selected initial duty; neither branch consumes it.
    """
    if len(rest) != 3:
        return None
    original = prepared.original_plan
    mixed = gp._source_mixed_relief_unknown_group(
        original.nuclei, original.relations, prepared.thread.original.evidence_spans,
        prepared.thread.original.normalized_current_input)
    if mixed:
        unknown, source_left, source_right, _, _, source_contrast, _ = mixed
        moves = original.response_plan.human_reception_plan.moves
        if ((source_left, source_right, source_contrast) != (left, right, contrast)
            or unknown not in rest or len(moves) != 2 or not all(m.required for m in moves)
            or tuple((m.reception_act, m.target_nucleus_ids, m.support_nucleus_ids) for m in moves)
                != (('recognize_lived_change', (left.nucleus_id,), (right.nucleus_id,)),
                    ('stay_with_current_burden', (unknown.nucleus_id,), ()))):
            return None
        return unknown
    candidates = tuple(n for n in rest if n.kind == 'uncertainty')
    if len(candidates) != 1:
        return None
    unknown, = candidates
    others = tuple(n for n in rest if n != unknown)
    original = prepared.original_plan
    moves = original.response_plan.human_reception_plan.moves
    if (len(moves) != 1 or not moves[0].required
        or moves[0].reception_act != 'recognize_lived_change'
        or moves[0].target_nucleus_ids != (left.nucleus_id,)
        or moves[0].support_nucleus_ids != (right.nucleus_id,)
        or any(unknown.nucleus_id in (e.from_nucleus_id, e.to_nucleus_id)
               for e in original.relations)):
        return None
    spans = {s.span_id: s for s in prepared.thread.original.evidence_spans}
    received_ids = {sid for n in others for sid in n.source_span_ids}
    if (len(received_ids) != 1 or len(unknown.source_span_ids) != 1
        or unknown.surface_anchor_ids != unknown.source_span_ids
        or unknown.semantic_frame.target_anchor_ids != unknown.source_span_ids
        or not received_ids | set(unknown.source_span_ids) | set(right.source_span_ids) <= set(spans)):
        return None
    received = spans[next(iter(received_ids))]
    span = spans[unknown.source_span_ids[0]]
    source = prepared.thread.resolver().source_text_for_span_field(span.span_id)
    end = spans[right.source_span_ids[0]].end_index
    owners = {left.nucleus_id, right.nucleus_id, *(n.nucleus_id for n in rest)}
    if (received.source_field != 'memo' or span.source_field != 'memo'
        or not end < received.start_index < received.end_index < span.start_index < span.end_index <= len(source)
        or source[received.start_index:received.end_index] != received.raw_text
        or source[span.start_index:span.end_index] != span.raw_text
        or not re.fullmatch(r'\s*[。．.]\s*', source[end:received.start_index])
        or not re.fullmatch(r'\s*[。．.]\s*', source[received.end_index:span.start_index])
        or not re.fullmatch(r'\s*[。．.]?\s*', source[span.end_index:])
        or {s.span_id for s in spans.values() if s.source_field in gp._TEXT_SOURCE_FIELDS}
            != set(contrast.source_span_ids) | received_ids | {span.span_id}
        or any(n.nucleus_id not in owners and set(n.source_fields) & gp._TEXT_SOURCE_FIELDS
            and not (n.retention == 'optional' and n.grounding_kind == 'user_stated_relation'
                and 'detected_type:relation_marker' in n.semantic_frame.attribute_codes
                and set(n.source_span_ids) <= set(contrast.source_span_ids)) for n in original.nuclei)
        or not gp._source_single_unknown_object((unknown,), (),
            (replace(span, start_index=0, end_index=len(span.raw_text)),), {'memo': span.raw_text})):
        return None
    return unknown


def _unchanged_relief_cognition_update_source(prepared, *, _allow_received_reaction_withdrawal=False):
    """Prove the u332 pair is untouched by one accepted, separate received update.

    This reads the existing answer owner's result; it admits no new answer
    grammar or reaction. The two original source roles remain the authority.
    """
    if prepared is None:
        return None
    original, thread, checkpoint = prepared.original_plan, prepared.thread, prepared.checkpoint
    control, update = thread.control, checkpoint.answer_update
    if (len(thread.answers) != 1 or len(control.answers) != 1 or control.current_round != 1
        or control.admitted_history or control.rejected_frame_keys or control.frame_feedback_sources
        or checkpoint.assessment_status != 'RESOLVED' or checkpoint.unresolved_parts
        or update is None or update.disposition != 'MATERIAL_UPDATE'
        or update.unresolved_parts or len(update.updates) != 1):
        return None
    pairs = gp.source_owned_relief_cognition_from_resolver(
        original.nuclei, original.relations, thread.resolver())
    if len(pairs) != 1:
        return None
    left, right, contrast = pairs[0]
    owned = {left.nucleus_id, right.nucleus_id}
    rest = tuple(n for n in original.nuclei if n.retention == 'required' and n.nucleus_id not in owned)
    edges = tuple(e for e in original.relations if e != contrast)
    complete_received = gp._source_relief_received_group(original.nuclei, original.relations,
        thread.original.evidence_spans, thread.original.normalized_current_input) if _allow_received_reaction_withdrawal else ()
    if _allow_received_reaction_withdrawal and not complete_received:
        return None
    unknown = (complete_received[0] if complete_received else
        _independent_unknown_beside_received_pair(prepared, left, right, contrast, rest))
    if unknown is not None:
        # Exclude only from the local received-role proof, never from meaning.
        rest = tuple(n for n in rest if n != unknown)
    if (len(rest) != 2 or len(edges) != 1 or not gp._received_contrast_group_targets(rest, edges)
        or any(n.semantic_frame.actor != 'current_user' or n.grounding_kind != 'explicit'
            or n.source_fields not in {('memo',), ('memo_action',)}
            or n.allowed_claim_scope != 'explicit_current_input' for n in rest)):
        return None
    edge, = edges
    index = {n.nucleus_id: n for n in rest}
    event, reaction = index.get(edge.from_nucleus_id), index.get(edge.to_nucleus_id)
    if event is None or reaction is None or event.kind != 'event' or reaction.kind != 'reaction':
        return None
    item, = update.updates
    answer = prepared.accepted_nuclei[0] if len(prepared.accepted_nuclei) == 1 else None
    evidence = tuple(q.evidence.evidence_id for q in thread.resolver().qualified_refs
        if q.source_envelope_id == thread.answers[0].envelope.envelope_id)
    if (len(evidence) != 1 or item.evidence_refs != evidence
        or checkpoint.accepted_update_refs != (item.update_ref,)
        or tuple(n.nucleus_id for n in prepared.accepted_nuclei) != item.changed_claim_refs
        or set(item.target_meaning_refs) & owned
        or set(checkpoint.inactive_claim_refs) & (owned | {contrast.relation_id})):
        return None
    if item.operation == 'ADD':
        if (item.target_meaning_refs != (event.nucleus_id,) or item.superseded_claim_refs
            or item.affected_dependency_refs or checkpoint.inactive_claim_refs):
            return None
    elif item.operation in {'REVISE', 'WITHDRAW'}:
        targets = item.target_meaning_refs
        if (targets not in {(reaction.nucleus_id,), (event.nucleus_id,)}
            or item.operation == 'REVISE' and targets != (reaction.nucleus_id,)
            or item.binding_kind != 'EXPLICIT_CORRECTION'
            or item.superseded_claim_refs != targets
            or item.affected_dependency_refs != (edge.relation_id,)
            or set(checkpoint.inactive_claim_refs) != {*targets, edge.relation_id}):
            return None
        if item.operation == 'WITHDRAW':
            # Reaction-only withdrawal already keeps the pair directly. Its
            # old checkpoint and selected content need no migration.
            if prepared.accepted_nuclei or (targets != (event.nucleus_id,)
                and not _allow_received_reaction_withdrawal):
                return None
            return left, right, contrast, event, reaction, item, None
    else:
        return None
    if (answer is None or answer.source_fields != (ANSWER_FIELD,)
        or answer.grounding_kind != 'explicit' or answer.retention != 'required'
        or answer.allowed_claim_scope != 'explicit_supplemental_answer'
        or answer.semantic_frame.actor != 'current_user' or len(answer.source_span_ids) != 1
        or answer.surface_anchor_ids != answer.source_span_ids
        or answer.semantic_frame.target_anchor_ids != answer.source_span_ids
        or (answer.kind, answer.semantic_frame.predicate_kind, answer.semantic_frame.modality)
            != ('reaction', 'feeling', 'feeling')
        or answer.semantic_frame.polarity not in {'positive', 'negative'}
        or gp.is_grounded_current_answer_uncertainty(answer)):
        return None
    times = {code for code in answer.semantic_frame.attribute_codes if code.startswith('thread_time:')}
    temporal = item.temporal_binding
    if (temporal.anchor_source_ref != thread.original.envelope.envelope_id
        or temporal.resolved_interval is not None or temporal.timezone_basis is not None):
        return None
    if item.operation == 'ADD':
        current = (answer.semantic_frame.time_scope == 'present' and times == {'thread_time:answer_time'}
            and (item.binding_kind, temporal.about_time, temporal.relative_relation)
                == ('SAME_OCCASION_CURRENT_STATE', 'ANSWER_TIME', 'answer_deictic_now'))
        past = (answer.semantic_frame.time_scope == 'past' and times == {'thread_time:original_occasion'}
            and (item.binding_kind, temporal.about_time, temporal.relative_relation)
                == ('QUESTION_FOCUS', 'ORIGINAL_OCCASION', None))
        resolver = thread.resolver()
        span = resolver.resolve(answer.source_span_ids[0])
        raw = span.raw_text
        qualified = tuple(q.evidence.evidence_id for q in resolver.qualified_refs
            if q.source_envelope_id == thread.answers[0].envelope.envelope_id
            and q.evidence.evidence_id in evidence)
        implicit_past = (past and temporal.time_expression_evidence_refs == ()
            and qualified == evidence and _PERCEIVED_REACTION.fullmatch(raw) is not None
            and not (_THEN.match(raw) or _NOW.match(raw) or _OTHER_TIME.match(raw))
            and tuple(code for code in answer.semantic_frame.attribute_codes
                if code.startswith('source_fragment_scalar_range:')) == (f'source_fragment_scalar_range:0:{len(raw)}',)
            and _answer_nucleus(span, raw=raw, about_time='ORIGINAL_OCCASION', source_start=0) == answer)
        if not ((current or past) and temporal.time_expression_evidence_refs == evidence or implicit_past):
            return None
    elif (answer.semantic_frame.time_scope != 'past' or times != {'thread_time:original_occasion'}
          or temporal.about_time != 'ORIGINAL_OCCASION' or temporal.relative_relation is not None):
        return None
    return left, right, contrast, event, reaction, item, answer


def _retained_relief_received_update_source(prepared):
    """The approved complete two-experience source and exactly one accepted update."""
    if prepared is None or any(getattr(prepared, name)
            for name in prepared.__dataclass_fields__ if name.startswith('legacy_')):
        return ()
    original = prepared.original_plan
    group = gp._source_relief_received_group(original.nuclei, original.relations,
        prepared.thread.original.evidence_spans, prepared.thread.original.normalized_current_input)
    if not group:
        return ()
    source = _unchanged_relief_cognition_update_source(
        prepared, _allow_received_reaction_withdrawal=True)
    if source is None:
        return ()
    unknown, left, right, event, reaction, contrast, edge = group
    if source[:5] != (left, right, contrast, event, reaction):
        return ()
    return (*group, source[5], source[6])


def _retained_relief_received_duties(prepared, nuclei, relations):
    source = _retained_relief_received_update_source(prepared)
    if not source:
        return ()
    unknown, left, right, event, reaction, contrast, edge, item, answer = source
    index = {n.nucleus_id: n for n in nuclei}
    inactive = set(prepared.checkpoint.inactive_claim_refs)
    if (len(index) != len(nuclei)
        or set(index) != ({n.nucleus_id for n in prepared.original_plan.nuclei} - inactive)
            | set(item.changed_claim_refs)
        or any(index.get(n.nucleus_id) != n for n in (left, right, *((unknown,) if unknown else ())))
        or tuple(r for r in relations if r.relation_id == contrast.relation_id) != (contrast,)
        or unknown and any(unknown.nucleus_id in (r.from_nucleus_id, r.to_nucleus_id) for r in relations)):
        return ()
    expected = [('lived_change', (left.nucleus_id,), (right.nucleus_id,))]
    if item.operation == 'WITHDRAW':
        if item.target_meaning_refs == (event.nucleus_id,):
            survivor = index.get(reaction.nucleus_id)
            if survivor is None or not gp._thread_withdrawn_original_reaction(survivor, relations):
                return ()
            expected_survivor = replace(reaction, semantic_frame=replace(reaction.semantic_frame,
                attribute_codes=tuple(dict.fromkeys((*reaction.semantic_frame.attribute_codes,
                    'thread_subject:withdrawn_source_event',
                    'thread_subject:unchanged_relief_pair_withdrawal:v1')))))
            if survivor != expected_survivor:
                return ()
        elif item.target_meaning_refs == (reaction.nucleus_id,):
            survivor = index.get(event.nucleus_id)
            if survivor != event:
                return ()
        else:
            return ()
        if relations != (contrast,):
            return ()
        expected.append(('current_burden', (survivor.nucleus_id,), ()))
    else:
        if answer is None or index.get(event.nucleus_id) != event or answer.nucleus_id not in index:
            return ()
        about = tuple(r for r in relations if r.type == 'evaluation_about_event')
        if (len(about) != 1
            or (about[0].from_nucleus_id, about[0].to_nucleus_id,
                about[0].grounding_kind, about[0].retention, about[0].source_relation_ids)
                != (event.nucleus_id, answer.nucleus_id, 'user_stated_relation', 'required', (item.update_ref,))
            or set(about[0].source_span_ids) != set((*event.source_span_ids, *answer.source_span_ids))):
            return ()
        if item.operation == 'ADD':
            if index.get(reaction.nucleus_id) != reaction or set(relations) != {contrast, edge, about[0]}:
                return ()
            supports = (reaction.nucleus_id, answer.nucleus_id)
        elif item.operation == 'REVISE':
            if reaction.nucleus_id in index or set(relations) != {contrast, about[0]}:
                return ()
            supports = (answer.nucleus_id,)
        else:
            return ()
        expected.append(('current_burden', (event.nucleus_id,), supports))
    if unknown:
        expected.append(('current_burden', (unknown.nucleus_id,), ()))
    groups = gp._thread_relief_received_groups(nuclei, relations)
    return groups if groups == tuple(expected) else ()


def _retained_unchanged_relief_cognition_duties(prepared, nuclei, relations):
    from dataclasses import fields
    if prepared is None or any(getattr(prepared, f.name) for f in fields(prepared)
                               if f.name.startswith('legacy_')):
        return ()
    source = _unchanged_relief_cognition_update_source(prepared)
    if source is None:
        return ()
    left, right, contrast, event, reaction, item, answer = source
    index = {n.nucleus_id: n for n in nuclei}
    separate = tuple(n for n in prepared.original_plan.nuclei if n.retention == 'required'
        and n.nucleus_id not in {left.nucleus_id, right.nucleus_id, event.nucleus_id, reaction.nucleus_id})
    pairs = gp.source_owned_relief_cognition_from_resolver(nuclei, relations, prepared.thread.resolver())
    if ((left, right, contrast) not in pairs or any(index.get(n.nucleus_id) != n for n in (left, right))
        or any(index.get(n.nucleus_id) != n or any(n.nucleus_id in (e.from_nucleus_id, e.to_nucleus_id)
            for e in relations) for n in separate)
        or set(index) != ({n.nucleus_id for n in prepared.original_plan.nuclei}
            - set(prepared.checkpoint.inactive_claim_refs)) | set(item.changed_claim_refs)):
        return ()
    pair = ('lived_change', (left.nucleus_id,), (right.nucleus_id,))
    mixed = gp._source_mixed_relief_unknown_group(
        prepared.original_plan.nuclei, prepared.original_plan.relations, prepared.thread.original.evidence_spans,
        prepared.thread.original.normalized_current_input)
    unknown_duty = (('current_burden', (mixed[0].nucleus_id,), ()),) if mixed else ()
    if mixed and (separate != (mixed[0],) or index.get(mixed[0].nucleus_id) != mixed[0]):
        return ()
    if item.operation == 'WITHDRAW':
        survivor = index.get(reaction.nucleus_id)
        if (survivor is None or 'thread_subject:withdrawn_source_event'
            not in survivor.semantic_frame.attribute_codes):
            return ()
        return (pair, ('current_burden', (reaction.nucleus_id,), ()), *unknown_duty)
    if answer is None or index.get(answer.nucleus_id) is None:
        return ()
    positive = gp.is_grounded_positive_feeling(answer)
    answer_duty = ('lived_change' if positive else 'current_burden', (answer.nucleus_id,), ())
    # The original received contrast stays complete in Observation. Keep
    # the existing answer duty and its own time, beside the unchanged pair.
    return pair, answer_duty, *unknown_duty


def _retained_unfinished_received_duties(prepared, nuclei, relations):
    """Retain two existing duties after only the received reaction is revised.

    The unchanged appraisal and the accepted positive answer share LIMITED
    attention. This does not admit a new component reading or revive the
    superseded received contrast.
    """
    from dataclasses import fields
    if prepared is None or any(getattr(prepared, f.name) for f in fields(prepared)
                               if f.name.startswith('legacy_')):
        return ()
    original, thread, checkpoint = prepared.original_plan, prepared.thread, prepared.checkpoint
    update = checkpoint.answer_update
    if (len(thread.answers) != 1 or len(thread.control.answers) != 1
        or thread.control.current_round != 1 or checkpoint.assessment_status != 'RESOLVED'
        or checkpoint.unresolved_parts or update is None or update.disposition != 'MATERIAL_UPDATE'
        or update.unresolved_parts or len(update.updates) != 1):
        return ()
    groups = tuple((r, gp.source_owned_result_appraisal_context(r, original.nuclei, original.relations)
                      or gp.source_owned_result_appraisal_reason(r, original.nuclei, original.relations))
        for r in original.relations if gp.source_owned_result_appraisal(r, original.nuclei))
    if len(groups) != 1:
        return ()
    appraisal, context = groups[0]
    index = {n.nucleus_id: n for n in original.nuclei}
    event, evaluation = (index[nid] for nid in (appraisal.from_nucleus_id, appraisal.to_nucleus_id))
    if context is None and (
        (event.semantic_frame.modality, event.semantic_frame.polarity, event.semantic_frame.time_scope)
            != ('fact', 'neutral', 'past')
        or (evaluation.semantic_frame.predicate_kind, evaluation.semantic_frame.modality,
            evaluation.semantic_frame.polarity) != ('feeling', 'feeling', 'positive')
        or evaluation.semantic_frame.time_scope not in {'past', 'present'}
        or {c for c in evaluation.semantic_frame.attribute_codes if c.startswith('source_appraisal_')}
            != {'source_appraisal_kind:satisfaction', 'source_appraisal_degree:unmarked'}
        or any(c.startswith('thread_time:') for n in (event, evaluation)
               for c in n.semantic_frame.attribute_codes)):
        return ()
    relation_count = 3 if context is not None else 2
    required = tuple(n for n in original.nuclei if n.retention == 'required')
    required_ids = {n.nucleus_id for n in required}
    if (len(required) != relation_count + 2 or len(original.relations) != relation_count
        or {n.nucleus_id for n in original.nuclei if set(n.source_fields)
            & {'memo', 'memo_action', ANSWER_FIELD}} != required_ids
        or set(original.coverage_requirements.required_nucleus_ids) != required_ids
        or set(original.coverage_requirements.required_relation_ids)
            != {r.relation_id for r in original.relations}):
        return ()
    supports = ((context.nucleus_id, event.nucleus_id) if context is not None else (event.nucleus_id,))
    owned = {evaluation.nucleus_id, *supports}
    edges = tuple(r for r in original.relations if owned & {r.from_nucleus_id, r.to_nucleus_id})
    rest = tuple(n for n in required if n.nucleus_id not in owned)
    received = tuple(r for r in original.relations if r not in edges)
    if (len(edges) != relation_count - 1 or len(rest) != 2 or len(received) != 1
        or not gp._received_contrast_group_targets(rest, received)):
        return ()
    old = received[0]
    resolver = thread.resolver()
    # Preserve the original, separately owned source window. The received
    # family marker alone does not prove giver, field or relation ownership.
    if (any(n.source_fields not in {('memo',), ('memo_action',)}
            or len(n.source_span_ids) != 1 or n.source_span_ids[0] not in resolver.span_ids
            or n.surface_anchor_ids != n.source_span_ids
            or n.semantic_frame.target_anchor_ids != n.source_span_ids
            or n.allowed_claim_scope != 'explicit_current_input' for n in required)
        or any(r.retention != 'required' or r.grounding_kind != 'user_stated_relation'
            or r.source_span_ids != index[r.from_nucleus_id].source_span_ids
            or r.source_span_ids != index[r.to_nucleus_id].source_span_ids for r in original.relations)):
        return ()
    spans = tuple(resolver.resolve(sid) for sid in
        dict.fromkeys(sid for n in required for sid in n.source_span_ids))
    if (len(spans) != 2
        or {s.span_id for s in resolver.resolve_many(resolver.span_ids)
            if s.source_field in {'memo', 'memo_action'}} != {s.span_id for s in spans}
        or any(sum(s.source_field == span.source_field and s.raw_text == span.raw_text
            for s in resolver.resolve_many(resolver.span_ids)) != 1 for span in spans)):
        return ()
    if spans[0].source_field == spans[1].source_field:
        first, last = sorted(spans, key=lambda s: s.start_index)
        if not 0 <= first.start_index < first.end_index <= last.start_index < last.end_index:
            return ()
    if context is None:
        rows = gp._explicit_result_appraisal_projections(
            resolver.resolve(event.source_span_ids[0]), thread.original.normalized_current_input)
        if tuple(row.nucleus_suffix for row in rows) != (':event', ':appraisal'):
            return ()
        for row, node in zip(rows, (event, evaluation), strict=True):
            frame = node.semantic_frame
            if (row.kind, row.predicate_kind, row.polarity, row.modality, row.time_scope, row.attribute_codes) != (
                node.kind, frame.predicate_kind, frame.polarity, frame.modality, frame.time_scope, frame.attribute_codes):
                return ()
    received_text = _text(index[old.from_nucleus_id], index, resolver)
    giver = re.sub(r'^(?:私|自分|わたし)(?:は|が)', '', received_text).rpartition('に')[0]
    if (gp._SELF_REFERENCE_RE.search(giver) is not None
        or 'に' in received_text and not gp._source_operator_owner_scope_is_bound(received_text)):
        return ()
    item = update.updates[0]
    if (item.operation != 'REVISE' or item.binding_kind != 'EXPLICIT_CORRECTION'
        or item.target_meaning_refs != (old.to_nucleus_id,)
        or item.superseded_claim_refs != (old.to_nucleus_id,)
        or item.affected_dependency_refs != (old.relation_id,)
        or item.temporal_binding.about_time != 'ORIGINAL_OCCASION'
        or item.temporal_binding.anchor_source_ref != thread.original.envelope.envelope_id
        or checkpoint.accepted_update_refs != (item.update_ref,)
        or checkpoint.inactive_claim_refs != (old.to_nucleus_id, old.relation_id)
        or len(item.changed_claim_refs) != 1):
        return ()
    current = {n.nucleus_id: n for n in nuclei}
    answer_id, = item.changed_claim_refs
    answer = current.get(answer_id)
    remaining = tuple(r for r in relations if r not in edges)
    if (len(current) != len(nuclei) or len(relations) != relation_count
        or len({r.relation_id for r in relations}) != relation_count
        or any(current.get(n.nucleus_id) != n for n in original.nuclei if n.nucleus_id != old.to_nucleus_id)
        or set(current) != ({n.nucleus_id for n in original.nuclei} - {old.to_nucleus_id}) | {answer_id}
        or not set(edges).issubset(relations) or len(remaining) != 1
        or answer is None or not gp.is_grounded_positive_feeling(answer)
        or answer.source_fields != (ANSWER_FIELD,) or answer.grounding_kind != 'explicit'
        or answer.retention != 'required' or answer.allowed_claim_scope != 'explicit_supplemental_answer'
        or answer.semantic_frame.actor != 'current_user' or answer.semantic_frame.time_scope != 'past'
        or len(answer.source_span_ids) != 1
        or 'thread_subject:unique_source_clause' not in answer.semantic_frame.attribute_codes
        or {c for c in answer.semantic_frame.attribute_codes if c.startswith('thread_time:')}
            != {'thread_time:original_occasion'}):
        return ()
    relation = remaining[0]
    event = current[old.from_nucleus_id]
    if (relation.type != 'evaluation_about_event' or relation.retention != 'required'
        or (relation.from_nucleus_id, relation.to_nucleus_id) != (event.nucleus_id, answer_id)
        or relation.grounding_kind != 'user_stated_relation'
        or relation.source_relation_ids != (item.update_ref,)
        or set(relation.source_span_ids) != set(event.source_span_ids + answer.source_span_ids)
        or {n.nucleus_id for n in nuclei if n.retention == 'required'} != owned | {event.nucleus_id, answer_id}):
        return ()
    return (('lived_change', (appraisal.to_nucleus_id,), supports),
            ('lived_change', (answer_id,), ()))


def _active_plan(original, thread, added, inactive, updates, unresolved=(), *, prepared=None):
    nuclei = tuple(row for row in original.nuclei if row.nucleus_id not in inactive) + tuple(added)
    # Withdrawing an event removes its relations, not the independently
    # stated reaction/answer. Certify that loss of subject from the admitted
    # prior relation; a missing edge alone is not a withdrawal witness.
    withdrawn_events = {n.nucleus_id for n in original.nuclei
                        if n.kind == "event" and n.nucleus_id in inactive}
    detached = {r.to_nucleus_id for r in original.relations
                if r.type in {"contrast", "evaluation_about_event"}
                and r.retention == "required" and r.from_nucleus_id in withdrawn_events}
    prior_detached = {n.nucleus_id for n in original.nuclei
                      if "thread_subject:withdrawn_source_event" in n.semantic_frame.attribute_codes
                      and not any(n.nucleus_id in (r.from_nucleus_id, r.to_nucleus_id)
                                  for r in original.relations)}
    detached.update(changed for item in updates
                    if item.operation == "REVISE" and item.target_meaning_refs
                    and set(item.target_meaning_refs) <= prior_detached
                    for changed in item.changed_claim_refs)
    # One answer can withdraw an appraisal's event and revise its evaluation.
    # Both operations refer to the same prior plan, regardless of source order.
    # The new evaluation inherits the witnessed loss of its original object.
    detached_appraisal_replacements = {n.nucleus_id for n in added
        if "thread_subject:revised_result_appraisal" in n.semantic_frame.attribute_codes}
    detached.update(changed for item in updates
                    if item.operation == "REVISE" and item.binding_kind == "EXPLICIT_CORRECTION"
                    and len(item.target_meaning_refs) == 1
                    and set(item.target_meaning_refs) <= detached
                    for changed in item.changed_claim_refs if changed in detached_appraisal_replacements)
    nuclei = tuple(replace(n, semantic_frame=replace(n.semantic_frame,
        attribute_codes=tuple(dict.fromkeys((*n.semantic_frame.attribute_codes,
            "thread_subject:withdrawn_source_event"))))) if n.nucleus_id in detached else n
        for n in nuclei)
    relations = tuple(row for row in original.relations if row.relation_id not in inactive
                      and row.from_nucleus_id not in inactive and row.to_nucleus_id not in inactive)
    # Ranking ownership lasts only while all three original operands survive.
    # A withdrawn/revised operand cannot keep its untouched siblings hidden.
    chain_spans = {n.source_span_ids for n in original.nuclei
        if "semantic_dependency:received_feeling_contrast_chain" in n.semantic_frame.attribute_codes}
    incomplete = {span for span in chain_spans if sum(n.source_span_ids == span
        and "semantic_dependency:received_feeling_contrast_chain" in n.semantic_frame.attribute_codes
        for n in nuclei) != 3}
    nuclei = tuple(replace(n, semantic_frame=replace(n.semantic_frame,
        attribute_codes=tuple(c for c in n.semantic_frame.attribute_codes
            if c != "semantic_role:compound_reception_coowned_nonprimary")))
        if n.source_span_ids in incomplete else n for n in nuclei)
    safety = classify_emlis_safety_triage_text(thread.answers[-1].source.answer_text_private)
    complexity = gp._semantic_complexity(nuclei=nuclei, relations=relations, meaning_artifacts=gp._MeaningArtifacts())
    unknowns = tuple(replace(row, affected_nucleus_ids=tuple(n for n in row.affected_nucleus_ids if n not in inactive))
                     for row in original.unknown_boundaries
                     if not row.affected_nucleus_ids or not set(row.affected_nucleus_ids).issubset(inactive))
    quality = original.input_profile.material_quality
    resolver = thread.resolver()
    # Preserve the limits of this interpretation, not a claim that the user
    # does not know. Only checkpoint-owned, unreflected answer evidence is
    # admitted here; assessed repetition / bare "I don't know" is not a gap.
    by_evidence = {ref.evidence.evidence_id: ref.thread_span_id
                   for ref in resolver.qualified_refs}
    groups = []
    for part in unresolved:
        spans = tuple(by_evidence[ref] for ref in part.evidence_refs)
        # Consecutive unresolved spans are one quoted range. The ledger can
        # split inside a source quote; its original separators must survive.
        if groups and int(spans[0][1:]) == int(groups[-1][-1][1:]) + 1:
            groups[-1] = (*groups[-1], *spans)
        else:
            groups.append(spans)
    unknowns = (*unknowns, *(gp.GroundedUnknownBoundary(
        identity("answer-limit", thread.answers[-1].envelope.envelope_id,
                 spans), "answer_interpretation_unresolved", (), spans, "do_not_claim")
        for spans in groups))
    index = {row.nucleus_id: row for row in nuclei}
    question = thread.control.question_control_context.pending_question
    focus = question.decision.affected_meaning_refs
    def subject_targets(item):
        if item.operation == "ADD":
            if item.temporal_binding.relative_relation == 'answer_present_concern':
                return ()
            return item.target_meaning_refs
        if (item.operation == "REVISE" and item.binding_kind == "EXPLICIT_CORRECTION"
            and any(n.nucleus_id in item.target_meaning_refs and n.kind == "reaction"
                and "semantic_dependency:received_feeling_contrast_chain" in n.semantic_frame.attribute_codes
                for n in original.nuclei)):
            return ()
        if (item.operation == "REVISE" and set(item.target_meaning_refs).issubset(focus)
                and focus and focus[0] in index):
            return (focus[0],)
        if item.operation == "REVISE":
            return tuple(dict.fromkeys(r.from_nucleus_id for r in original.relations
                if r.type == "evaluation_about_event" and r.to_nucleus_id in item.target_meaning_refs
                and r.from_nucleus_id in index))
        return ()
    source_cause = {
        PERSONAL_FEELING_CIRCUMSTANCE: 'thread_subject:feeling_circumstance',
        PERSONAL_EXPERIENCE_REASON: 'thread_subject:authored_experience_reason',
        'PERSONAL_RECEIVED_MEANING': 'thread_subject:authored_experience_reason',
    }.get(question.decision.target_kind)

    def answer_relation(item, target, changed):
        antecedent, consequence = target, changed
        relation_kind = "evaluation_about_event"
        if item.operation == 'ADD' and source_cause in index[changed].semantic_frame.attribute_codes:
            antecedent, consequence = changed, target
            relation_kind = "user_stated_cause"
        spans = tuple(dict.fromkeys((*index[antecedent].source_span_ids, *index[consequence].source_span_ids)))
        return gp.GroundedSemanticRelation(
            identity("answer-target", item.update_ref, target, changed), relation_kind,
            antecedent, consequence, spans, "user_stated_relation", 1.0, "required", (item.update_ref,))

    about_relations = tuple(answer_relation(item, target, changed)
        for item in updates
        for target in subject_targets(item) if target in index
        for changed in item.changed_claim_refs if changed in index)
    relations = (*relations, *about_relations)
    # An explicit correction of independent source material supplies its
    # own replacement duty. It does not borrow the pending question's event.
    # Certify the admitted revision before selection, and preserve that
    # provenance when the replacement itself is revised in a later round.
    replacement_proof = "thread_subject:independent_source_replacement"
    reaction_replacement_proof = "thread_subject:revised_original_reaction"
    original_index = {n.nucleus_id: n for n in original.nuclei}
    # A replaced reaction loses its old contrast. Prove that exact prior
    # pair without inheriting its edge or borrowing the current question.
    revised_reaction_targets = {r.to_nucleus_id for r in original.relations
        if r.type == "contrast" and r.retention == "required" and r.relation_id in inactive
        and r.to_nucleus_id in inactive and r.from_nucleus_id in index
        and r.from_nucleus_id in original_index and r.to_nucleus_id in original_index
        and gp._received_contrast_group_targets(
            (original_index[r.from_nucleus_id], original_index[r.to_nucleus_id]), (r,), minimum=1)}
    revised_reaction_targets.update(n.nucleus_id for n in original.nuclei
        if n.nucleus_id in inactive and n.kind == "reaction"
        and "semantic_dependency:received_feeling_contrast_chain" in n.semantic_frame.attribute_codes
        and any(r.type == "contrast" and r.retention == "required"
            and r.relation_id in inactive and n.nucleus_id in (r.from_nucleus_id, r.to_nucleus_id)
            for r in original.relations))
    revised_reaction_targets.update(n.nucleus_id for n in original.nuclei
        if reaction_replacement_proof in n.semantic_frame.attribute_codes
        and replacement_proof in n.semantic_frame.attribute_codes
        and not any(n.nucleus_id in (r.from_nucleus_id, r.to_nucleus_id) for r in original.relations))
    independent_targets = {n.nucleus_id for n in original.nuclei
        if n.retention == "required" and n.grounding_kind == "explicit"
        and n.semantic_frame.actor == "current_user"
        and ((n.source_fields in {("memo",), ("memo_action",)}
              and n.allowed_claim_scope == "explicit_current_input"
              and gp._is_independent_source_material(n, safety_kind=TRIAGE_SAFE_OBSERVATION))
             or (n.source_fields == (ANSWER_FIELD,)
                 and n.allowed_claim_scope == "explicit_supplemental_answer"
                 and replacement_proof in n.semantic_frame.attribute_codes))
        and not any(r.retention == "required"
                    and n.nucleus_id in (r.from_nucleus_id, r.to_nucleus_id)
                    for r in original.relations)}
    revised_reaction_targets.update(n.nucleus_id for n in original.nuclei
        if n.nucleus_id in inactive and any(code.startswith('source_relief_cognition_slot:')
            for code in n.semantic_frame.attribute_codes))
    independent_replacements = {changed for item in updates
        if item.operation == "REVISE" and item.binding_kind == "EXPLICIT_CORRECTION"
        and len(item.target_meaning_refs) == 1
        and set(item.target_meaning_refs) <= independent_targets | revised_reaction_targets
        and set(item.target_meaning_refs) <= set(item.superseded_claim_refs)
        for changed in item.changed_claim_refs
        if changed in index
        and (set(item.target_meaning_refs) <= independent_targets or (
            (index[changed].kind, index[changed].semantic_frame.predicate_kind,
             index[changed].semantic_frame.modality, index[changed].semantic_frame.polarity,
             index[changed].semantic_frame.actor, index[changed].semantic_frame.time_scope)
            in (("reaction", "feeling", "feeling", "negative", "current_user", "past"),
                ("reaction", "feeling", "feeling", "positive", "current_user", "past"))
            and item.temporal_binding.about_time == "ORIGINAL_OCCASION"))
        and not any(changed in (r.from_nucleus_id, r.to_nucleus_id)
                                       for r in relations)}
    revised_reactions = {changed for item in updates
        if item.operation == "REVISE" and item.binding_kind == "EXPLICIT_CORRECTION"
        and len(item.target_meaning_refs) == 1
        and set(item.target_meaning_refs) <= revised_reaction_targets
        and item.temporal_binding.about_time == "ORIGINAL_OCCASION"
        for changed in item.changed_claim_refs if changed in independent_replacements
        and (index[changed].kind, index[changed].semantic_frame.predicate_kind,
             index[changed].semantic_frame.modality, index[changed].semantic_frame.polarity,
             index[changed].semantic_frame.actor, index[changed].semantic_frame.time_scope)
            in (("reaction", "feeling", "feeling", "negative", "current_user", "past"),
                ("reaction", "feeling", "feeling", "positive", "current_user", "past"))}
    nuclei = tuple(replace(n, semantic_frame=replace(n.semantic_frame,
        attribute_codes=tuple(dict.fromkeys((*n.semantic_frame.attribute_codes,
            replacement_proof, *((reaction_replacement_proof,) if n.nucleus_id in revised_reactions else ()))))))
        if n.nucleus_id in independent_replacements else n
        for n in nuclei)
    # Bind distinguishable original source clauses before body-free reception
    # selection. Different evidence IDs alone cannot distinguish repeated text.
    # A chain needs the received-link operand only when an updated plan must
    # distinguish equal event words. Keep ordinary and initial projections
    # unchanged; their graph identities do not owe this occurrence proof.
    linked_events = {}
    for event in nuclei:
        if (event.kind != "event" or event.source_fields not in {("memo",), ("memo_action",)}
            or len(event.source_span_ids) != 1
            or any(c.startswith("source_received_event_link:") for c in event.semantic_frame.attribute_codes)
            or not {"semantic_dependency:received_feeling_contrast_chain", "source_received_chain_slot:event"}
                <= set(event.semantic_frame.attribute_codes)):
            continue
        text = _text(event, index, resolver)
        if not any(other.nucleus_id != event.nucleus_id and other.kind == "event"
            and len(other.source_span_ids) == 1 and other.source_span_ids != event.source_span_ids
            and other.source_fields == event.source_fields and _text(other, index, resolver) == text
            for other in nuclei):
            continue
        link = re.match(re.escape(text) + r"(のに|けれども?|けど)",
                        gp._clean(resolver.resolve(event.source_span_ids[0]).raw_text))
        if link is not None:
            code = "source_received_event_link:" + {"のに": "noni", "けど": "kedo",
                "けれど": "keredo", "けれども": "keredomo"}[link[1]]
            linked_events[event.nucleus_id] = replace(event, semantic_frame=replace(event.semantic_frame,
                attribute_codes=tuple(dict.fromkeys((*event.semantic_frame.attribute_codes, code)))))
    nuclei = tuple(linked_events.get(n.nucleus_id, n) for n in nuclei)
    index = {n.nucleus_id: n for n in nuclei}
    answer_subjects = {}
    subject_occurrences = {}
    for n in nuclei:
        if n.source_fields != (ANSWER_FIELD,):
            continue
        about = tuple(r for r in relations if r.type == "evaluation_about_event"
                      and r.retention == "required" and r.to_nucleus_id == n.nucleus_id)
        if len(about) == 1 and about[0].from_nucleus_id in index:
            event = index[about[0].from_nucleus_id]
            text = _text(event, index, resolver)
            if (event.kind == "event" and event.source_fields in {("memo",), ("memo_action",)}
                and event.semantic_frame.modality == "fact" and event.semantic_frame.time_scope == "past"
                and len(event.source_span_ids) == 1 and text.endswith(("た", "だ"))
                and not re.search(r"[「」『』…‥?？!！]", resolver.resolve(event.source_span_ids[0]).raw_text)):
                answer_subjects[n.nucleus_id] = text
                # Equal event words can still belong to separately written
                # original clauses. Prove the actual occurrence here, where
                # the admitted source envelope and its ranges are available;
                # different local evidence IDs alone do not prove separation.
                span = resolver.resolve(event.source_span_ids[0])
                ref = resolver.qualified_ref(event.source_span_ids[0]).evidence
                answer_ref = (resolver.qualified_ref(n.source_span_ids[0]).evidence
                              if len(n.source_span_ids) == 1 else None)
                ranges = tuple(c for c in event.semantic_frame.attribute_codes
                               if c.startswith("source_fragment_scalar_range:"))
                links = tuple(c for c in event.semantic_frame.attribute_codes
                              if c.startswith("source_received_event_link:"))
                times = tuple(c for c in n.semantic_frame.attribute_codes if c.startswith("thread_time:"))
                if (n.kind == "reaction" and n.semantic_frame.polarity in {"negative", "positive"}
                    and n.semantic_frame.predicate_kind == n.semantic_frame.modality == "feeling"
                    and len(n.source_span_ids) == 1
                    and answer_ref.field_path == ANSWER_FIELD
                    and answer_ref.source_envelope_id != ref.source_envelope_id
                    and about[0].grounding_kind == "user_stated_relation"
                    and len(about[0].source_span_ids) == 2
                    and set(about[0].source_span_ids) == set((*event.source_span_ids, *n.source_span_ids))
                    and event.allowed_claim_scope == "explicit_current_input"
                    and event.semantic_frame.predicate_kind == "event"
                    and {"semantic_role:final_stage1_compound_meaning",
                         "source_fragment_scalar_source:normalized_raw_text"}
                        <= set(event.semantic_frame.attribute_codes)
                    and ranges == (f"source_fragment_scalar_range:0:{len(text)}",)
                    and len(links) == len(times) == 1
                    and links[0] in {"source_received_event_link:noni", "source_received_event_link:kedo",
                                     "source_received_event_link:keredo", "source_received_event_link:keredomo"}
                    and times[0] in {"thread_time:original_occasion", "thread_time:answer_time",
                                     "thread_time:prior_answer_time"}
                    and ref.source_envelope_id == thread.original.envelope.envelope_id
                    and ref.field_path == span.source_field == event.source_fields[0]
                    and (ref.scalar_start, ref.scalar_end) == (span.start_index, span.end_index)
                    and 0 <= ref.scalar_start < ref.scalar_end
                    and thread.original.envelope.raw_utf8[ref.utf8_start:ref.utf8_end].decode() == span.raw_text
                    and re.sub(r"\s+", " ", span.raw_text).strip().startswith(text)):
                    subject_occurrences[n.nucleus_id] = (event.nucleus_id, event.source_span_ids[0], ref,
                        n.source_span_ids[0], answer_ref.evidence_id, times[0], ranges[0], links[0])
    subject_texts = tuple(answer_subjects.values())
    proof = "thread_subject:unique_source_clause"
    occurrence_proof = "thread_subject:distinct_source_occurrence:"
    distinct_occurrences = {}
    # Selected category metadata is not a written occasion. Count every
    # original text event before validating its field/scope, including a
    # malformed mixed-field event, rather than filtering unproved rows out.
    original_events = tuple(n for n in nuclei if n.kind == "event"
        and any(f in {"memo", "memo_action"} for f in n.source_fields))
    answer_ids = {n.nucleus_id for n in nuclei if n.source_fields == (ANSWER_FIELD,)}
    active_about = tuple(r for r in relations if r.type == "evaluation_about_event"
        and r.retention == "required" and r.to_nucleus_id in answer_ids)
    def separate_occurrences(ids):
        if any(nid not in subject_occurrences for nid in ids):
            return False
        rows = sorted((subject_occurrences[nid] for nid in ids), key=lambda row: row[2].scalar_start)
        return (all(len({row[column] for row in rows}) == len(rows) for column in (0, 1, 3, 4))
            and len({(row[2].source_envelope_id, row[2].field_path) for row in rows}) == 1
            and all(left[2].scalar_end <= right[2].scalar_start
                    and left[2].utf8_end <= right[2].utf8_start for left, right in zip(rows, rows[1:])))

    # A complete three-answer positive window also proves repeated words
    # inside a mixed event set. Incomplete or negative mixed windows keep
    # their existing boundary; no event may borrow another answer's source.
    full_positive_window = (len(original_events) == len(active_about) == len(answer_subjects) == 3
        and {r.from_nucleus_id for r in active_about} == {n.nucleus_id for n in original_events}
        and {r.to_nucleus_id for r in active_about} == set(answer_subjects)
        and all((index[nid].kind, index[nid].semantic_frame.predicate_kind,
                 index[nid].semantic_frame.modality, index[nid].semantic_frame.polarity)
                == ("reaction", "feeling", "feeling", "positive") for nid in answer_subjects)
        and separate_occurrences(answer_subjects))
    # A retained three-part contrast can share its event words with one
    # other answered occasion. Keep both answers and all original feelings;
    # the same existing occurrence proof still owns each range and ABOUT.
    chain_slots = tuple(tuple(n for n in nuclei
        if "semantic_dependency:received_feeling_contrast_chain" in n.semantic_frame.attribute_codes
        and "source_received_chain_slot:" + slot in n.semantic_frame.attribute_codes)
        for slot in ("event", "first", "second"))
    chain_nodes = tuple(rows[0] for rows in chain_slots) if all(len(rows) == 1 for rows in chain_slots) else ()
    chain_feeling_window = (len(chain_nodes) == 3 and 2 <= len(original_events) <= 3
        and len(active_about) == len(answer_subjects) == 2 and len(set(subject_texts)) == 1
        and chain_nodes[0].nucleus_id in {r.from_nucleus_id for r in active_about}
        and len(chain_nodes[0].source_span_ids) == 1
        and all(n.source_span_ids == chain_nodes[0].source_span_ids
                and n.source_fields == chain_nodes[0].source_fields
                and n.allowed_claim_scope == "explicit_current_input"
                and n.retention == "required" and n.grounding_kind == "explicit" for n in chain_nodes)
        and {(r.from_nucleus_id, r.to_nucleus_id) for r in relations
             if r.type == "contrast" and r.retention == "required" and r.grounding_kind == "user_stated_relation"
             and r.from_nucleus_id in {n.nucleus_id for n in chain_nodes}}
            == {(a.nucleus_id, b.nucleus_id) for a, b in zip(chain_nodes, chain_nodes[1:])}
        and all((index[nid].kind, index[nid].semantic_frame.predicate_kind,
                 index[nid].semantic_frame.modality) == ("reaction", "feeling", "feeling")
                and index[nid].semantic_frame.polarity in {"positive", "negative"} for nid in answer_subjects)
        and separate_occurrences(answer_subjects))
    for text in set(subject_texts):
        ids = tuple(nid for nid, value in answer_subjects.items() if value == text)
        if any(event.source_fields not in {("memo",), ("memo_action",)}
               or event.allowed_claim_scope != "explicit_current_input" for event in original_events):
            continue
        entirely_equal = len(set(subject_texts)) == 1 and all(
            _text(event, index, resolver) == text for event in original_events)
        if (not (entirely_equal or full_positive_window or chain_feeling_window) or len(subject_texts) != len(active_about)
            or not 2 <= len(original_events) <= 3
            or not 2 <= len(ids) <= 3 or not separate_occurrences(ids)):
            continue
        distinct_occurrences.update({nid: occurrence_proof + subject_occurrences[nid][1]
            + ":" + ":".join(subject_occurrences[nid][5:]) for nid in ids})
    nuclei = tuple(replace(n, semantic_frame=replace(n.semantic_frame, attribute_codes=(
        *(c for c in n.semantic_frame.attribute_codes if c != proof and not c.startswith(occurrence_proof)),
        *((proof,) if n.nucleus_id in answer_subjects and subject_texts.count(answer_subjects[n.nucleus_id]) == 1 else ()),
        *((distinct_occurrences[n.nucleus_id],) if n.nucleus_id in distinct_occurrences else ()),
    ))) if n.source_fields == (ANSWER_FIELD,) else n for n in nuclei)
    valid_response_ids = {n.nucleus_id for pair in gp.source_owned_relief_cognition_from_resolver(
        nuclei, relations, resolver) for n in pair[:2]}
    nuclei = tuple(replace(n, semantic_frame=replace(n.semantic_frame,
        attribute_codes=tuple(code for code in n.semantic_frame.attribute_codes
            if not code.startswith(('source_relief_cognition_slot:', 'source_relief_cognition_anaphora:')))))
        if n.nucleus_id not in valid_response_ids and any(code.startswith('source_relief_cognition_slot:')
            for code in n.semantic_frame.attribute_codes) else n for n in nuclei)
    # The original joint reading expires when any of its source roles or
    # relations is revised/withdrawn. Preserve surviving experiences, while
    # removing the grouped outer edge and its proof from every remaining role.
    shared_tag = "semantic_dependency:shared_target_appraisal_contrast_v1"
    if (any(shared_tag in n.semantic_frame.attribute_codes for n in nuclei)
        and not gp.source_owned_shared_target_appraisal_contrast(nuclei, relations, thread.resolver())):
        nuclei = tuple(replace(n, semantic_frame=replace(n.semantic_frame,
            attribute_codes=tuple(code for code in n.semantic_frame.attribute_codes
                if code != shared_tag and not code.startswith("source_shared_target_"))))
            for n in nuclei)
        relations = tuple(row for row in relations if row.source_relation_ids
                          != ("typed_projection:shared_target_appraisal_outer_contrast_v1",))
        complexity = gp._semantic_complexity(nuclei=nuclei, relations=relations,
                                             meaning_artifacts=gp._MeaningArtifacts())
    # A withdrawal supplies no replacement claim. Keep the latest remaining
    # accepted answer in focus instead of reverting to the original memo.
    focus_ids = tuple(row.nucleus_id for row in added) or tuple(
        row.nucleus_id for row in nuclei
        if row.source_fields == (ANSWER_FIELD,) and row.retention == "required"
        and row.allowed_claim_scope == "explicit_supplemental_answer"
    )[-1:]
    # The new whole-source qualification expires on any update outside its
    # one accepted separate-experience operation. The old source capabilities
    # remain available; a surviving tag cannot reselect a changed pair/unknown.
    received_source = _retained_relief_received_update_source(prepared)
    if not received_source:
        nuclei = tuple(replace(n, semantic_frame=replace(n.semantic_frame,
            attribute_codes=tuple(c for c in n.semantic_frame.attribute_codes
                if not c.startswith('source_relief_received_retention:'))))
            if any(c.startswith('source_relief_received_retention:')
                   for c in n.semantic_frame.attribute_codes) else n for n in nuclei)
    withdrawal_pair = (_unchanged_relief_cognition_update_source(prepared)
        if prepared is not None and not any(getattr(prepared, name)
            for name in prepared.__dataclass_fields__ if name.startswith('legacy_')) else None)
    if (received_source and received_source[7].operation == 'WITHDRAW'
        and received_source[7].target_meaning_refs == (received_source[3].nucleus_id,)):
        unknown, left, right, event, reaction, contrast, edge, item, answer = received_source
        withdrawal_pair = (left, right, contrast, event, reaction, item, answer)
    if withdrawal_pair is not None and withdrawal_pair[5].operation == 'WITHDRAW':
        survivor = withdrawal_pair[4].nucleus_id
        nuclei = tuple(replace(n, semantic_frame=replace(n.semantic_frame,
            attribute_codes=(*n.semantic_frame.attribute_codes,
                'thread_subject:unchanged_relief_pair_withdrawal:v1')))
            if n.nucleus_id == survivor else n for n in nuclei)
    response, coverage, surface, safety_policy = gp._build_response_and_policies(
        nuclei=nuclei, relations=relations, safety_decision=safety, complexity=complexity,
        material_quality=quality, include_reception_relation_support=True,
        final_source_fidelity=True,
        primary_focus_nucleus_ids=focus_ids,
        retained_reaction_groups=(_retained_relief_received_duties(prepared, nuclei, relations)
            or _retained_unchanged_relief_cognition_duties(prepared, nuclei, relations)
            or _retained_relief_cognition_duties(prepared, nuclei, relations)
            or _retained_reasonless_shared_target_duties(
            original, thread, nuclei, relations, updates)
            or _retained_withdrawn_appraisal_duties(original, thread, nuclei, relations, updates)
            or _retained_unfinished_received_duties(prepared, nuclei, relations) if not unresolved else ()),
    )
    response = gp._explicit_unknown_object_reception(response, nuclei, relations,
        resolver.resolve_many(resolver.span_ids), thread.original.normalized_current_input)
    duties = (_retained_relief_received_duties(prepared, nuclei, relations)
        or _retained_unchanged_relief_cognition_duties(prepared, nuclei, relations))
    if len(duties) == 3:
        unknown_id, = duties[-1][1]
        reception = response.human_reception_plan
        response = replace(response, human_reception_plan=replace(reception, moves=tuple(
            replace(move, reference_mode='short_anchor_if_ambiguous')
            if (move.required and move.move_role == 'felt_response'
                and move.reception_act == 'stay_with_current_burden'
                and move.target_nucleus_ids == (unknown_id,) and not move.support_nucleus_ids)
            else move for move in reception.moves)))
    return replace(original, nuclei=nuclei, relations=relations, unknown_boundaries=unknowns,
        input_profile=replace(original.input_profile, nucleus_count=len(nuclei),
            relation_count=len(relations), semantic_complexity=complexity, material_quality=quality),
        response_plan=response, coverage_requirements=coverage, surface_policy=surface,
        safety_policy=safety_policy, source_contracts=(*original.source_contracts, THREAD_SCHEMA),
        referenced_evidence_span_ids=gp._all_plan_evidence_ids(nuclei, relations, unknowns),
        evidence_ledger_validation=EvidenceLedgerValidationReport(True, canonical_span_ids=resolver.span_ids))


def q3_answer_prefix_control(control, count):
    """Bind meaning to the issued questions for the first count authored answers."""
    question_control = control.question_control_context
    questions = question_control.issued_questions[:count]
    return replace(control, answers=control.answers[:count], current_round=count,
        question_control_context=replace(question_control, pending_question=questions[-1],
            issued_questions=questions, issued_count=count,
            asked_target_refs=question_control.asked_target_refs[:count]),
        prepared_meaning_checkpoint_ref=None)


def prepare_emlis_meaning(request: GenerationRequest, *, semantic_input=None) -> PreparedEmlisMeaning:
    if semantic_input is not None:
        from .emlis_semantic_admission import prepare_snapshot_meaning
        return prepare_snapshot_meaning(request, semantic_input)
    thread = admit_emlis_thread(request)
    original = original_meaning_plan(thread)
    try:
        return _prepare_emlis_meaning_from_plan(request, thread, original,
            legacy_relief_cognition_update_retention=False)
    except ValueError as exc:
        if (str(exc) == 'emlis_checkpoint_source_prefix_mismatch'
            and thread.control.prepared_meaning_checkpoint_ref is not None and thread.answers):
            for legacy_mode in ('legacy_withdrawal_precedence', 'legacy_reason_withdrawal', 'legacy_appraisal_original_time', 'legacy_appraisal_answer_time', 'legacy_appraisal_correction'):
                try:
                    prepared = _prepare_emlis_meaning_from_plan(request, thread, original,
                        **{'legacy_withdrawal_precedence': True, legacy_mode: True})
                except ValueError as legacy_exc:
                    if str(legacy_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                        raise
                else:
                    # Require the complete old checkpoint, including any
                    # other accepted correction in the same answer.
                    return replace(prepared, legacy_appraisal_correction=True) if legacy_mode == 'legacy_appraisal_correction' else prepared
        # A saved checkpoint is an identity of the complete source-derived
        # meaning, not permission to attach an old ID to the current plan.
        # Only known historical source projections may be re-derived. A saved
        # checkpoint must pass the unchanged identity checks. A new answer
        # to an already issued legacy question has no answer checkpoint yet:
        # its question must instead pass complete canonical re-validation
        # against that same legacy plan before a new checkpoint is formed.
        legacy_question = (str(exc) == "emlis_question_noncanonical"
            and bool(thread.answers)
            and thread.control.question_control_context.pending_question is not None)
        if (str(exc) not in {"emlis_checkpoint_source_prefix_mismatch", "emlis_question_noncanonical"}
            or thread.control.prepared_meaning_checkpoint_ref is None and not legacy_question):
            raise
        # u352 owns the original two-role/omitted-explanation interpretation.
        # Rebuild the whole old source without suppressing older pair duties.
        prior_personal = original_meaning_plan(thread, _legacy_initial_personal_meaning=True)
        if prior_personal != original:
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_personal,
                    legacy_relief_cognition_update_retention=False)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return restored
        # u348 keeps its old full source and selection, including mixed-unknown
        # retention. A source-only version switch avoids suppressing those
        # duties through the generic Prepared legacy-flag guards.
        prior_received = original_meaning_plan(thread, _legacy_relief_received_retention=True)
        if prior_received.nuclei != original.nuclei or prior_received.relations != original.relations:
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_received,
                    legacy_relief_cognition_update_retention=False)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return restored
        # u347 owns its complete former source, selection and delivery. The
        # source witness changes meaning identity; no Prepared legacy flag is
        # set, because u344/u346 pair retention and u347 layout remain active.
        prior_mixed = original_meaning_plan(thread, _legacy_mixed_relief_unknown=True)
        if prior_mixed.nuclei != original.nuclei or prior_mixed.relations != original.relations:
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_mixed,
                    legacy_relief_cognition_update_retention=False)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return restored
        # u343's accepted answer checkpoints own their complete old duties
        # and delivery, even when both unchanged source roles remain valid.
        try:
            restored = _prepare_emlis_meaning_from_plan(request, thread, original,
                legacy_relief_cognition_update_retention=True)
        except ValueError as prior_exc:
            if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                raise
        else:
            if restored.legacy_relief_cognition_update_retention:
                return restored
        # u343 spelling variants retain their complete former source meaning,
        # including unavailable delivery. Validate the whole old checkpoint.
        prior_orthography = original_meaning_plan(thread, _legacy_cognitive_feeling_orthography=True)
        if prior_orthography.nuclei != original.nuclei or prior_orthography.relations != original.relations:
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_orthography)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return replace(restored, legacy_cognitive_feeling_orthography=True)
        # u342 deictic-time and inline-connective records retain their whole
        # former meaning and delivery; a saved ID never owns the new plan.
        prior_contrast = original_meaning_plan(thread, _legacy_time_contrast_source=True)
        if prior_contrast.nuclei != original.nuclei or prior_contrast.relations != original.relations:
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_contrast)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return replace(restored, legacy_time_contrast_source=True)
        # u341 reverse contrasts own their complete old relation graph and
        # unavailable delivery. Re-derive and validate the whole checkpoint.
        prior_reverse = original_meaning_plan(thread, _legacy_reverse_time_contrast=True)
        if prior_reverse.nuclei != original.nuclei or prior_reverse.relations != original.relations:
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_reverse)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return replace(restored, legacy_reverse_time_contrast=True)
        # u337 past-unknown records own their full former interpretation and
        # delivery (including unavailable bodies), not just an old ID.
        prior_past = original_meaning_plan(thread, _legacy_past_self_unknown=True)
        if prior_past.nuclei != original.nuclei or prior_past.relations != original.relations:
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_past)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return replace(restored, legacy_past_self_unknown=True)
        # u336 survivors keep their complete previous recipient surface.
        # Restore the old source-derived checkpoint before rendering it.
        prior_recipient = original_meaning_plan(thread, _legacy_relief_self_recipient=True)
        if prior_recipient.nuclei != original.nuclei or prior_recipient.relations != original.relations:
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_recipient)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return replace(restored, legacy_relief_self_recipient=True)
        # u335 owns its complete full-clause reception and checkpoint.
        # Re-derive it; never relabel a new anaphoric selection with an old ID.
        prior_anaphora = original_meaning_plan(thread, _legacy_relief_cognition_anaphora=True)
        if prior_anaphora.nuclei != original.nuclei or prior_anaphora.relations != original.relations:
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_anaphora)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return replace(restored, legacy_relief_cognition_anaphora=True)
        # Restore u334's full source interpretation before correcting the
        # lexical conflict/reflexive defaults. Its checkpoint is not a label
        # that can be attached to the newly recognized three-object source.
        prior_source = original_meaning_plan(thread, _legacy_relief_unknown_source=True)
        if prior_source.nuclei != original.nuclei or prior_source.relations != original.relations:
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_source)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return replace(restored, legacy_relief_unknown_source=True)
        # The new three-object retention qualification has its own meaning
        # identity. Restore the complete u333 selection for its old checkpoint.
        prior_unknown = original_meaning_plan(thread, _legacy_relief_unknown_retention=True)
        if prior_unknown.nuclei != original.nuclei or prior_unknown.relations != original.relations:
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_unknown)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return replace(restored, legacy_relief_unknown_retention=True)
        # Restore u332's complete source interpretation before the local
        # SELF continuation repair. Never attach its ID to current nuclei.
        prior_self = original_meaning_plan(thread, _legacy_cognitive_self_continuation=True)
        if prior_self.nuclei != original.nuclei or prior_self.relations != original.relations:
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_self)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return replace(restored, legacy_cognitive_self_continuation=True)
        # A newly selected response cannot inherit an old meaning identity.
        prior_reception = original_meaning_plan(thread, _legacy_relief_cognition_reception=True)
        if prior_reception.nuclei != original.nuclei:
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_reception)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return replace(restored, legacy_relief_cognition_reception=True)
        # Restore the complete pre-u327 interpretation of independent wh
        # cognition/action. A saved checkpoint cannot be relabelled as the
        # newly source-proven two-duty interpretation.
        prior_unknown_action = original_meaning_plan(thread, _legacy_unknown_object_action_scope=True)
        if (prior_unknown_action.nuclei != original.nuclei
            or prior_unknown_action.relations != original.relations):
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_unknown_action)
            except ValueError as prior_exc:
                if str(prior_exc) not in {"emlis_checkpoint_source_prefix_mismatch", "emlis_question_noncanonical"}:
                    raise
            else:
                return replace(restored, legacy_unknown_object_action_scope=True)
        # Re-derive the complete pre-u324 source interpretation. An old
        # checkpoint cannot label the newly recognized feeling/reason pair.
        prior_reason_scope = original_meaning_plan(thread, _legacy_feeling_reason_self_scope=True)
        if (prior_reason_scope.nuclei != original.nuclei
            or prior_reason_scope.relations != original.relations):
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_reason_scope)
            except ValueError as prior_exc:
                if str(prior_exc) not in {"emlis_checkpoint_source_prefix_mismatch", "emlis_question_noncanonical"}:
                    raise
            else:
                return replace(restored, legacy_feeling_reason_self_scope=True)
        # Restore pre-u320 meaning without also disabling u319's independent
        # past-experience/cognitive-feeling scope repair. The old checkpoint
        # must match in full; a saved ID cannot relabel newly recognized scope.
        prior_temporal_topic = original_meaning_plan(thread, _legacy_cognitive_temporal_topic=True)
        if (prior_temporal_topic.nuclei != original.nuclei
            or prior_temporal_topic.relations != original.relations):
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_temporal_topic)
            except ValueError as prior_exc:
                if str(prior_exc) not in {"emlis_checkpoint_source_prefix_mismatch", "emlis_question_noncanonical"}:
                    raise
            else:
                return replace(restored, legacy_cognitive_temporal_topic=True)
        # Restore the complete pre-u319 source interpretation, including its
        # old scope limitations. The immutable checkpoint still has to match;
        # it cannot be relabelled with newly recognized present feelings.
        prior_scope = original_meaning_plan(thread, _legacy_cognitive_feeling_scope=True)
        if prior_scope.nuclei != original.nuclei or prior_scope.relations != original.relations:
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_scope)
            except ValueError as prior_exc:
                if str(prior_exc) not in {"emlis_checkpoint_source_prefix_mismatch", "emlis_question_noncanonical"}:
                    raise
            else:
                return replace(restored, legacy_cognitive_feeling_scope=True)
        # Restore the complete source interpretation before the received
        # polite contrast/report-prefix correction. Keep all unrelated source
        # capabilities; an old ID must never label newly recognized meaning.
        prior_received_report = original_meaning_plan(thread, _legacy_received_report_context=True)
        if (prior_received_report.nuclei != original.nuclei
            or prior_received_report.relations != original.relations):
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_received_report)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return replace(restored, legacy_received_report_context=True)
        # u304 omitted a reasoned appraisal after a received sentence. Keep
        # all other source capabilities when reproducing that complete saved
        # checkpoint or an already issued question; never replace its identity.
        prior_received_reason = original_meaning_plan(thread, _legacy_received_reason_context=True)
        if (prior_received_reason.nuclei != original.nuclei
            or prior_received_reason.relations != original.relations):
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_received_reason)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return replace(restored, legacy_received_reason_context=True)
        # u298 source interpretation omitted an unfinished appraisal after a
        # received sentence. Restore only that historical source seam; all
        # newer plain/reason/shared-target capabilities in other fields stay on.
        prior_unfinished = original_meaning_plan(thread, _legacy_received_unfinished_context=True)
        if (prior_unfinished.nuclei != original.nuclei
            or prior_unfinished.relations != original.relations):
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_unfinished)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return replace(restored, legacy_received_unfinished_context=True)
        prior_shared_target = original_meaning_plan(thread, _legacy_shared_target_contrast=True)
        if (prior_shared_target.nuclei != original.nuclei
            or prior_shared_target.relations != original.relations):
            # A previously saved interpretation predates the grouped reading.
            # Re-derive its complete source plan and canonical question, never
            # attach the old checkpoint identity to newly recognized meaning.
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_shared_target)
            except ValueError as prior_exc:
                if str(prior_exc) not in {"emlis_checkpoint_source_prefix_mismatch", "emlis_question_noncanonical"}:
                    raise
            else:
                return replace(restored, legacy_shared_target_contrast=True)
        prior_duplicate = original_meaning_plan(thread, _legacy_duplicate_appraisal_source=True)
        if prior_duplicate.nuclei != original.nuclei or prior_duplicate.relations != original.relations:
            # Re-derive the complete historical source and correction state;
            # never substitute the old ID into a newly interpreted checkpoint.
            modes = (None,)
            if thread.control.prepared_meaning_checkpoint_ref is not None and thread.answers:
                modes += ('legacy_withdrawal_precedence', 'legacy_reason_withdrawal',
                          'legacy_appraisal_original_time', 'legacy_appraisal_answer_time',
                          'legacy_appraisal_correction')
            for mode in modes:
                flags = {'legacy_withdrawal_precedence': True, mode: True} if mode else {}
                try:
                    restored = _prepare_emlis_meaning_from_plan(request, thread, prior_duplicate, **flags)
                except ValueError as prior_exc:
                    if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                        raise
                else:
                    return replace(restored, legacy_duplicate_appraisal_source=True,
                        legacy_appraisal_correction=mode == 'legacy_appraisal_correction')
        prior_retention = original_meaning_plan(thread, _legacy_appraisal_retention=True,
            _legacy_duplicate_appraisal_source=True)
        if prior_retention.nuclei != original.nuclei or prior_retention.relations != original.relations:
            modes = ({},)
            if thread.control.prepared_meaning_checkpoint_ref is not None and thread.answers:
                modes += tuple({'legacy_withdrawal_precedence': True, name: True} for name in (
                    'legacy_withdrawal_precedence', 'legacy_reason_withdrawal', 'legacy_appraisal_original_time',
                    'legacy_appraisal_answer_time', 'legacy_appraisal_correction'))
            for options in modes:
                try:
                    restored = _prepare_emlis_meaning_from_plan(request, thread, prior_retention, **options)
                except ValueError as prior_exc:
                    if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                        raise
                else:
                    return replace(restored, legacy_appraisal_retention=True,
                        legacy_appraisal_correction=bool(options.get('legacy_appraisal_correction')))
        prior_repeated = original_meaning_plan(thread, _legacy_repeated_appraisal_context=True,
            _legacy_appraisal_retention=True)
        if prior_repeated.nuclei != original.nuclei or prior_repeated.relations != original.relations:
            modes = ({},)
            if thread.control.prepared_meaning_checkpoint_ref is not None and thread.answers:
                modes += tuple({'legacy_withdrawal_precedence': True, name: True} for name in (
                    'legacy_withdrawal_precedence', 'legacy_reason_withdrawal', 'legacy_appraisal_original_time',
                    'legacy_appraisal_answer_time', 'legacy_appraisal_correction'))
            for options in modes:
                try:
                    restored = _prepare_emlis_meaning_from_plan(request, thread, prior_repeated, **options)
                except ValueError as prior_exc:
                    if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                        raise
                else:
                    return replace(restored, legacy_repeated_appraisal_context=True,
                        legacy_appraisal_correction=bool(options.get('legacy_appraisal_correction')))
        prior_context = original_meaning_plan(thread, _legacy_received_appraisal_context=True,
            _legacy_repeated_appraisal_context=True, _legacy_appraisal_retention=True)
        if prior_context.nuclei != original.nuclei or prior_context.relations != original.relations:
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_context)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return replace(restored, legacy_received_appraisal_context=True)
        prior_reason = original_meaning_plan(thread, _legacy_appraisal_reason=True,
            _legacy_received_appraisal_context=True, _legacy_repeated_appraisal_context=True,
            _legacy_appraisal_retention=True)
        if prior_reason.nuclei != original.nuclei or prior_reason.relations != original.relations:
            try:
                restored = _prepare_emlis_meaning_from_plan(request, thread, prior_reason)
            except ValueError as prior_exc:
                if str(prior_exc) not in {'emlis_checkpoint_source_prefix_mismatch', 'emlis_question_noncanonical'}:
                    raise
            else:
                return replace(restored, legacy_appraisal_reason=True)
        legacy = original_meaning_plan(thread, _legacy_result_appraisal=True, _legacy_appraisal_retention=True)
        if legacy.nuclei == original.nuclei and legacy.relations == original.relations:
            raise
        prepared = _prepare_emlis_meaning_from_plan(request, thread, legacy)
        return replace(prepared, legacy_result_appraisal=True)


def _prepare_emlis_meaning_from_plan(request, thread, original, **legacy_options):
    # A saved identity owns its whole interpretation, including the pre-u351
    # time binding. Try that known version only after exact checkpoint mismatch;
    # a new pending answer has no checkpoint and always uses current semantics.
    try:
        return _prepare_emlis_meaning_from_plan_version(request, thread, original, **legacy_options)
    except ValueError as exc:
        if (str(exc) != "emlis_checkpoint_source_prefix_mismatch"
            or thread.control.prepared_meaning_checkpoint_ref is None or not thread.answers):
            raise
        pending = thread.control.question_control_context.pending_question
        if pending and pending.decision.target_kind == PERSONAL_EXPERIENCE_REASON:
            # Preserve the earlier whole-answer interpretation of paired
            # reasons and the exact mixed prefix before a revision.
            from .emlis_question import _REASON_PAIR
            if any(_REASON_PAIR.fullmatch(a.source.answer_text_private.strip().rstrip('。．.'))
                   or 'ではなく' in a.source.answer_text_private or 'じゃなく' in a.source.answer_text_private
                   or re.match(r'\s*(?:私|わたし|僕|ぼく|自分)[はが]', a.source.answer_text_private)
                   for a in thread.answers):
                try:
                    return _prepare_emlis_meaning_from_plan_version(request, thread, original,
                        allow_weighing_revisions=False, **legacy_options)
                except ValueError as prior_exc:
                    if str(prior_exc) != 'emlis_checkpoint_source_prefix_mismatch':
                        raise
            # Existing checkpoints predate the optional wish/priority follow-up.
            try:
                return _prepare_emlis_meaning_from_plan_version(request, thread, original,
                    allow_weighing=False, **legacy_options)
            except ValueError as prior_exc:
                if str(prior_exc) != 'emlis_checkpoint_source_prefix_mismatch':
                    raise
            try:
                return _prepare_emlis_meaning_from_plan_version(request, thread, original,
                    allow_consultation_perspective=False, **legacy_options)
            except ValueError as prior_exc:
                if str(prior_exc) != 'emlis_checkpoint_source_prefix_mismatch':
                    raise
        if pending and pending.decision.target_kind == PERSONAL_SELF_UNDERSTANDING_FOCUS:
            try:
                return _prepare_emlis_meaning_from_plan_version(request, thread, original,
                    allow_conditional_wish=False, **legacy_options)
            except ValueError as prior_exc:
                if str(prior_exc) != 'emlis_checkpoint_source_prefix_mismatch':
                    raise
        if (len(thread.answers) == 1 and pending and pending.decision.target_kind == PERSONAL_UNSPECIFIED_CONCERN
                and (witnessed_concern_answer_clauses(thread.answers[0].source.answer_text_private)
                     or setting_concern_detail(thread.original.normalized_current_input,
                                               thread.answers[0].source.answer_text_private))):
            try:
                return _prepare_emlis_meaning_from_plan_version(request, thread, original,
                    allow_witnessed_concern=False, **legacy_options)
            except ValueError as prior_exc:
                if str(prior_exc) != 'emlis_checkpoint_source_prefix_mismatch':
                    raise
        if thread.control.capability_snapshot in {'Q3_PLUS', 'Q3_PREMIUM'} and any(
                'ちょっと' in answer.source.answer_text_private for answer in thread.answers):
            try:
                return _prepare_emlis_meaning_from_plan_version(request, thread, original,
                    allow_colloquial_feeling=False, **legacy_options)
            except ValueError as prior_exc:
                if str(prior_exc) != 'emlis_checkpoint_source_prefix_mismatch':
                    raise
        return _prepare_emlis_meaning_from_plan_version(request, thread, original,
            legacy_unknown_replacement_time=True, **legacy_options)


def _prepare_emlis_meaning_from_plan_version(request, thread, original, *, legacy_unknown_replacement_time=False, legacy_appraisal_correction=False, legacy_appraisal_answer_time=False, legacy_appraisal_original_time=False, legacy_reason_withdrawal=False, legacy_withdrawal_precedence=False, legacy_relief_cognition_update_retention=True, allow_colloquial_feeling=True, allow_witnessed_concern=True, allow_conditional_wish=True, allow_consultation_perspective=True, allow_weighing=True, allow_weighing_revisions=True):
    if thread.control.capability_snapshot == "Q3_PREMIUM" and thread.control.admitted_history and not thread.answers:
        from .emlis_thread_history import frame_supported_focus
        focus = frame_supported_focus(thread, original)
        if focus:
            focus = tuple(dict.fromkeys((*focus, *(r.to_nucleus_id for r in original.relations if r.from_nucleus_id in focus))))
            safety = classify_emlis_safety_triage_text(" ".join(str(thread.original.normalized_current_input.get(k, "")) for k in ("memo", "memo_action")))
            independent = gp._source_relief_cognition_unknown_from_resolver(
                original.nuclei, original.relations, thread.resolver())
            response, coverage, surface, policy = gp._build_response_and_policies(
                nuclei=original.nuclei, relations=original.relations, safety_decision=safety,
                complexity=original.input_profile.semantic_complexity,
                material_quality=original.input_profile.material_quality,
                include_reception_relation_support=True, final_source_fidelity=True,
                primary_focus_nucleus_ids=focus,
                retained_reaction_groups=((
                    ('lived_change', (independent[1].nucleus_id,), (independent[2].nucleus_id,)),
                    ('current_burden', (independent[0].nucleus_id,), ()),
                ) if independent else ()))
            response = gp._explicit_unknown_object_reception(response, original.nuclei, original.relations,
                thread.resolver().resolve_many(thread.resolver().span_ids), thread.original.normalized_current_input)
            original = replace(original, response_plan=response, coverage_requirements=coverage,
                               surface_policy=surface, safety_policy=policy)
    if thread.control.capability_snapshot.startswith("Q3_") and thread.answers:
        plan = original
        accepted, inactive = (), ()
        for count in range(1, len(thread.answers) + 1):
            prefix_request = replace(request, emlis_thread=q3_answer_prefix_control(thread.control, count))
            prefix = admit_emlis_thread(prefix_request)
            prepared = _prepare_answer(prefix, plan, legacy_appraisal_correction=legacy_appraisal_correction,
                legacy_appraisal_answer_time=legacy_appraisal_answer_time,
                legacy_appraisal_original_time=legacy_appraisal_original_time,
                legacy_reason_withdrawal=legacy_reason_withdrawal,
                legacy_withdrawal_precedence=legacy_withdrawal_precedence,
                legacy_relief_cognition_update_retention=legacy_relief_cognition_update_retention,
                legacy_unknown_replacement_time=legacy_unknown_replacement_time,
                allow_colloquial_feeling=allow_colloquial_feeling,
                allow_witnessed_concern=allow_witnessed_concern, allow_conditional_wish=allow_conditional_wish,
                allow_consultation_perspective=allow_consultation_perspective,
                # Only the last answer can be unresolved on an older checkpoint.
                allow_weighing=allow_weighing or count < len(thread.answers),
                allow_weighing_revisions=allow_weighing_revisions)
            cp = prepared.checkpoint
            accepted = tuple(dict.fromkeys((*accepted, *cp.accepted_update_refs)))
            inactive = tuple(dict.fromkeys((*inactive, *cp.inactive_claim_refs)))
            cp = replace(cp, accepted_update_refs=accepted, inactive_claim_refs=inactive)
            prepared = replace(prepared, checkpoint=cp)
            if count < len(thread.answers):
                if cp.answer_update.disposition != "MATERIAL_UPDATE" or cp.assessment_status != "RESOLVED":
                    raise ValueError("emlis_q3_unresolved_predecessor")
                plan = build_updated_grounded_plan(prepared)
        if thread.control.prepared_meaning_checkpoint_ref not in {None, cp.checkpoint_id}:
            raise ValueError("emlis_checkpoint_source_prefix_mismatch")
        return prepared
    return _prepare_answer(thread, original, legacy_appraisal_correction=legacy_appraisal_correction,
        legacy_appraisal_answer_time=legacy_appraisal_answer_time,
        legacy_appraisal_original_time=legacy_appraisal_original_time,
        legacy_reason_withdrawal=legacy_reason_withdrawal,
        legacy_withdrawal_precedence=legacy_withdrawal_precedence,
        legacy_relief_cognition_update_retention=legacy_relief_cognition_update_retention,
        legacy_unknown_replacement_time=legacy_unknown_replacement_time)


def _prepare_answer(thread, original, *, legacy_unknown_replacement_time=False, legacy_appraisal_correction=False, legacy_appraisal_answer_time=False, legacy_appraisal_original_time=False, legacy_reason_withdrawal=False, legacy_withdrawal_precedence=False, legacy_relief_cognition_update_retention=False, allow_colloquial_feeling=False, allow_witnessed_concern=False, allow_conditional_wish=False, allow_consultation_perspective=False, allow_weighing=False, allow_weighing_revisions=False):
    base = _base_ref(thread, original)
    if not thread.answers:
        checkpoint = EmlisMeaningCheckpointV1(
            identity("emlis-checkpoint", thread.source_prefix_ref, base),
            thread.source_prefix_ref, base, None, "RESOLVED", (), (), (),
        )
        if thread.control.prepared_meaning_checkpoint_ref not in {None, checkpoint.checkpoint_id}:
            raise ValueError("emlis_checkpoint_source_prefix_mismatch")
        return PreparedEmlisMeaning(thread, original, (), checkpoint)
    validate_question_binding(thread, original)
    answer = thread.answers[-1]
    if classify_emlis_safety_triage_text(answer.source.answer_text_private).safety_triage_kind != TRIAGE_SAFE_OBSERVATION:
        raise ValueError("separate_safety_owner_required")
    resolver = thread.resolver()
    index = {row.nucleus_id: row for row in original.nuclei}
    question = thread.control.question_control_context.pending_question
    focus = question.decision.affected_meaning_refs
    outcome_standard = question.decision.target_kind == _APPRAISAL_STANDARD
    colloquial_feeling = (allow_colloquial_feeling and thread.control.capability_snapshot in {'Q3_PLUS', 'Q3_PREMIUM'}
        and len(thread.answers) == 1 and question.decision.target_kind == 'PERSONAL_RECEIVED_MEANING'
        and not thread.control.interpretation_corrections)
    spans = tuple(resolver.resolve(sid) for sid in resolver.span_ids
                  if resolver.qualified_ref(sid).source_envelope_id == answer.envelope.envelope_id)
    feeling_circumstance = question.decision.target_kind == PERSONAL_FEELING_CIRCUMSTANCE and len(spans) == 1
    answered_difficulty = False
    changed_plan_event = named_occasion = False
    if feeling_circumstance and len(thread.answers) == 1 and not thread.control.interpretation_corrections:
        from .emlis_question import standalone_feeling_match
        current = thread.original.normalized_current_input
        state = standalone_feeling_match(current.get('memo') or '', current.get('memo_action') or '')
        # Only new short difficulty questions. Existing feeling answers
        # retain their previous checkpoint and evidence on reread.
        answered_difficulty = bool(state and state['adjective'] == 'きつかった')
        from .observation_focus import _CHANGE, _OCCASION
        memo = current.get('memo') or ''
        from .spoken_words import named_target
        if (thread.control.capability_snapshot in {'Q3_PLUS', 'Q3_PREMIUM'} and not thread.control.frame_feedback_sources
                and len(focus) == 1 and spans[0].raw_text == answer.source.answer_text_private.strip().rstrip('。．.')):
            named_occasion = named_target(current, question.prompt_private, spans[0].raw_text)
        changed_plan_event = bool(not current.get('memo_action') and _OCCASION.fullmatch(memo)
                                  and re.search('がっかり|ガッカリ', memo)
                                  and _CHANGE.fullmatch(spans[0].raw_text.strip()))
    received_reason = _received_reason_target(thread, question, index, spans)
    experience_focus = (question.decision.target_kind == PERSONAL_EXPERIENCE_REASON
        and len(focus) == 1 and not thread.control.interpretation_corrections)
    from .emlis_question import (authored_decision_reason, completed_reply, decision_step, decision_boundary,
                                 next_day_outing_reason, routine_reason, routine_condition, work_reply_reason,
                                 delayed_work_reason, other_work_reason, paired_work_answer,
                                 routine_action, routine_boundary,
                                 listening_detail, listening_perspective, split_listening_adverb,
                                 hesitation_detail, reschedule_detail, help_detail, _PRIOR_COMMITMENT,
                                 _EXPECTED_EFFECT, _REQUEST_RULE, _SETTING_YES, _SETTING_NO, _DECISION_VALUE)
    completed = decision_detail = weighing_revision = paired_reasons = None
    hesitation = reschedule = help_request = False
    adverb = None
    if experience_focus and allow_consultation_perspective and len(thread.answers) == 1 and len(spans) == 2:
        fields = thread.original.normalized_current_input
        event = completed_reply(fields.get('memo') or '', fields.get('memo_action') or '')
        if (event and same_question_prompt(event[1], question.prompt_private)
                and split_listening_adverb(event, answer.source.answer_text_private, spans)):
            # The adverb has no independent claim. It is still evidence for
            # the predicate's update and for any subsequent clarification.
            adverb, spans = spans[0], spans[1:]
    active_repair = None
    cue_prefix = ()
    if experience_focus and allow_weighing_revisions and len(spans) in (2, 3) and not adverb:
        from .asking_for_help import qualified_cue
        from .declined_invitation import joined_reasons
        from .emlis_question import open_experience
        from .feeling_sequence import active_repair as local_repair
        fields = thread.original.normalized_current_input
        issued = thread.control.question_control_context.issued_questions
        words = [a.source.answer_text_private for a in thread.answers]
        if issued and len(issued) == len(words):
            pending = open_experience(fields.get('memo') or '', fields.get('memo_action') or '',
                                      issued_prompt=issued[0].prompt_private)
            active_repair = local_repair(pending, words, spans)
            if (pending and pending.prompt == issued[0].prompt_private
                    and (qualified_cue(pending, words, spans) or joined_reasons(pending, words, spans))):
                # "まだ分からない。でも、…" leaves the cause open. Keep
                # every span as evidence for the detail the writer did give.
                cue_prefix, spans = spans[:-1], spans[-1:]
            elif active_repair:
                # Only the affirmative clause is an active reason. Keep both
                # original source spans in the answer evidence.
                adverb, spans = spans[0], spans[1:]
    explicit_experience_reason = experience_focus and len(spans) == 1
    if explicit_experience_reason:
        fields = thread.original.normalized_current_input
        event = completed_reply(fields.get('memo') or '', fields.get('memo_action') or '')
        completed = event and same_question_prompt(event[1], question.prompt_private)
        if not event:
            from .emlis_question import open_experience, schedule_steps, schedule_prompt
            words = [row.source.answer_text_private for row in thread.answers]
            issued = thread.control.question_control_context.issued_questions
            prompt = issued[0].prompt_private if issued else None
            scene = open_experience(fields.get('memo') or '', fields.get('memo_action') or '', issued_prompt=prompt)
            if (schedule_steps(scene, words) and len(issued) == len(words)
                    and issued[0].prompt_private == scene.prompt
                    and all(issued[n].prompt_private == schedule_prompt(scene, words[:n])[1]
                            for n in range(1, len(words)))):
                decision_detail = 'pending_reply'
            elif allow_weighing and len(issued) == len(words):
                from .emlis_question import pending_experience, weighing_answers
                pending = pending_experience(fields.get('memo') or '', fields.get('memo_action') or '',
                                             issued_prompt=prompt)
                active = weighing_answers(pending, words, allow_revisions=allow_weighing_revisions)
                if (active and issued[0].prompt_private == pending.prompt
                        and all((step := schedule_prompt(pending, words[:n], issued_prompt=issued[n].prompt_private))
                                and issued[n].prompt_private == step[1]
                                for n in range(1, len(words)))):
                    decision_detail = 'recalled_choice' if pending.comparison else 'pending_reply'
                    if len(words) == 1 and pending.reflection == 'everyday_moment':
                        from .everyday_moment import remembered_response
                        if remembered_response(pending, words[0]):
                            decision_detail = 'remembered_response'
                    latest = next(row for row in active if row.position == len(words) - 1)
                    if (pending.reflection == 'mixed_relief' and pending.task_verb == 'asking_for_help'
                            and not latest.words['unknown']):
                        # The cue is what the writer noticed, never a claim
                        # about what the person helping actually felt. The
                        # second answer describes the writer at that time.
                        if len(words) == 1:
                            decision_detail = 'remembered_response'
                        elif len(words) == 2:
                            decision_detail = 'help_reason'
                    if pending.comparison == 'reply' and len(words) == 1 and len(active) == 2:
                        paired_reasons = tuple(row.words for row in active)
                    elif latest.words.start() and allow_weighing_revisions:
                        weighing_revision = latest._replace(words=active_repair) if active_repair else latest

        hesitation = event and isinstance(event[2], dict) and event[2].get('hesitation')
        reschedule = event and isinstance(event[2], dict) and event[2].get('reschedule')
        help_request = event and isinstance(event[2], dict) and event[2].get('help_request')
        if (event and thread.control.capability_snapshot == 'Q3_PREMIUM' and len(thread.answers) > 1
                and same_question_prompt(thread.control.question_control_context.issued_questions[0].prompt_private, event[1])):
            prior = [a.source.answer_text_private for a in thread.answers[:-1]]
            next_step = decision_step(event, prior, '仕事' in thread.original.categories,
                                      issued_prompt=question.prompt_private)
            if next_step and same_question_prompt(next_step[1], question.prompt_private):
                plain = answer.source.answer_text_private.strip().rstrip('。．.')
                routine = (isinstance(event[2], dict) and event[2].get('routine')
                           and routine_reason(event[2], prior[0]))
                completed = True
                if ((next_step[0] == 'boundary' and decision_boundary(event[0], plain, '仕事' in thread.original.categories))
                        or (routine and next_step[0] == 'boundary'
                            and (routine_condition(event[2], plain) or routine_boundary(event[2], plain)))
                        or (routine and next_step[0] == 'alternative' and routine_action(event[2], plain))
                        or (next_step[0] == 'setting' and plain in _SETTING_YES + _SETTING_NO)
                        or (next_step[0] == 'prior_commitment' and _PRIOR_COMMITMENT.fullmatch(plain))
                        or (next_step[0] in ('criterion', 'prior_commitment') and _DECISION_VALUE.fullmatch(plain))):
                    decision_detail = next_step[0]
        count = len(thread.answers)
        listening = completed and listening_detail(event, answer.source.answer_text_private, count)
        if (completed and allow_consultation_perspective
                and (listening_perspective(event, [a.source.answer_text_private for a in thread.answers])
                     or listening and _FOREIGN_HOST.search(answer.source.answer_text_private.strip()))):
            decision_detail = 'consultation_reference'
        elif listening:
            decision_detail = ('reading', 'cue', 'listening_priority')[count - 1]
        elif completed and hesitation and hesitation_detail(event, answer.source.answer_text_private, count):
            decision_detail = ('hesitation_concern', 'hesitation_cue', 'hesitation_wish')[count - 1]
        elif completed and reschedule and reschedule_detail(event, answer.source.answer_text_private, count):
            decision_detail = ('prior_plan', 'meeting_wish', 'shared_time')[count - 1]
        elif completed and help_request and help_detail(event, answer.source.answer_text_private, count):
            decision_detail = ('help_reason', 'helper', 'help_value')[count - 1]
    wish_roles = {}
    if (question.decision.target_kind == 'PERSONAL_RECEIVED_MEANING'
            and thread.control.capability_snapshot in {'Q3_PLUS', 'Q3_PREMIUM'}
            and not thread.control.interpretation_corrections and not thread.control.frame_feedback_sources
            and len(spans) == 1):
        from .emlis_question import role_exchange
        exchange = role_exchange(thread.original.normalized_current_input,
            thread.control.question_control_context.issued_questions,
            [a.source.answer_text_private for a in thread.answers])
        if exchange:
            if exchange[0] == 'role_wish':
                wish_roles[spans[0].span_id] = 'role_wish'
            else:
                decision_detail = exchange[0]
    if (allow_conditional_wish and question.decision.target_kind == PERSONAL_SELF_UNDERSTANDING_FOCUS
            and len(focus) == 1 and not thread.control.interpretation_corrections):
        focus_match = _OPEN_SELF_UNDERSTANDING.fullmatch(_text(index[focus[0]], index, resolver))
        written = self_understanding_wish_answer(answer.source.answer_text_private, focus_match['activity']) if focus_match else None
        if written and tuple(s.raw_text for s in spans) == tuple(filter(None, (written.clause, written.denial))):
            wish_roles[spans[0].span_id] = 'conditional_wish'
            if written.denial:
                wish_roles[spans[1].span_id] = 'disclaimed_wish'
    concern_claims = {}
    if (allow_witnessed_concern and feeling_circumstance and len(thread.answers) == len(focus) == 1
            and thread.control.capability_snapshot in {'Q3_PLUS', 'Q3_PREMIUM'}
            and not thread.control.interpretation_corrections):
        from .observation_focus import _WAIT, occasion_prompt
        from .observation_setting import feeling_in_context
        occasion = _OCCASION.fullmatch(memo.strip())
        if (occasion and re.search('不安|心配', occasion['occasion']) and current.get('emotions') == ['不安']
                and not current.get('memo_action') and _WAIT.fullmatch(answer.source.answer_text_private.strip())
                and question.prompt_private == feeling_in_context(occasion, current, occasion_prompt(occasion))):
            concern_claims[spans[0].span_id] = "concern"
    if (allow_witnessed_concern and thread.control.capability_snapshot in {'Q3_PLUS', 'Q3_PREMIUM'}
            and len(thread.answers) == len(spans) == len(focus) == 1
            and question.decision.target_kind == PERSONAL_UNSPECIFIED_CONCERN
            and not thread.control.interpretation_corrections):
        detail = setting_concern_detail(thread.original.normalized_current_input, answer.source.answer_text_private)
        if detail and question.prompt_private == _setting_question(detail):
            concern_claims[spans[0].span_id] = "concern"
    if (allow_witnessed_concern and thread.control.capability_snapshot in {'Q3_PLUS', 'Q3_PREMIUM'}
            and len(thread.answers) == 1 and len(focus) == 1
            and question.decision.target_kind == PERSONAL_UNSPECIFIED_CONCERN
            and not thread.control.interpretation_corrections):
        concern_focus = unspecified_concern_focus(thread.original.normalized_current_input)
        if concern_focus and concern_focus[1] == 'future':
            clauses = witnessed_concern_answer_clauses(answer.source.answer_text_private)
            if tuple(s.raw_text for s in spans) == clauses:
                observation, concern = spans
                concern_claims = {observation.span_id: 'observation', concern.span_id: 'concern'}
    # Resolve quote ownership before either clause interpretation or the
    # answer-wide correction flag. A quoted report cannot authorize revision
    # of the user's original reaction, even when a later self answer is valid.
    quoted_span_ids = set()
    for span in spans:
        prefix = answer.source.answer_text_private[:resolver.qualified_ref(span.span_id).evidence.scalar_start]
        quoted_depth = 0
        for character in prefix:
            if character in "「『":
                quoted_depth += 1
            elif character in "」』":
                quoted_depth = max(0, quoted_depth - 1)
        if quoted_depth:
            quoted_span_ids.add(span.span_id)
    correcting_then = any(span.span_id not in quoted_span_ids
                          and _CORRECTION_META.fullmatch(span.raw_text) for span in spans)
    updates, unresolved, added, inactive = [], [], [], []
    known_unchanged = False
    for span in spans:
        extra_reason = None
        text = span.raw_text
        ev = (resolver.qualified_ref(span.span_id).evidence.evidence_id,)
        if cue_prefix:
            ev = tuple(resolver.qualified_ref(s.span_id).evidence.evidence_id for s in cue_prefix) + ev
        if adverb:
            ev = (resolver.qualified_ref(adverb.span_id).evidence.evidence_id, *ev)
        # The legacy ledger can split a reported quotation at punctuation.
        # Its interior remains unresolved, not a self answer or correction.
        if span.span_id in quoted_span_ids:
            unresolved.append(EmlisUnresolvedPartV1(ev, "answer_syntax_unsupported"))
            continue
        if _CORRECTION_META.fullmatch(text):
            continue
        if outcome_standard and _PROPOSAL_FEEDBACK.fullmatch(text):
            # The proposal never entered the claim graph, so rejection cannot
            # withdraw an original source and assent cannot invent its object.
            known_unchanged = True
            continue
        if _UNKNOWN.fullmatch(text):
            known_unchanged = True
            continue
        withdrawal = _WITHDRAWAL.fullmatch(text)
        replacement = _REPLACEMENT.fullmatch(text)
        then, now = _THEN.match(text), _NOW.match(text)
        targets: tuple[str, ...] = ()
        operation, binding = "ADD", "QUESTION_FOCUS"
        temporal_anchor = thread.original.envelope.envelope_id
        prior_answer_time = False
        if withdrawal or (replacement and not weighing_revision):
            correction = withdrawal or replacement
            quoted = correction.group("old").rstrip("。．.")
            targets = tuple(row.nucleus_id for row in original.nuclei
                            if set(row.source_fields) & {"memo", "memo_action", ANSWER_FIELD}
                            and _text(row, index, resolver).rstrip("。．.") == quoted)
            if replacement and any(row.nucleus_id.endswith(':second_reason') and
                                   any(index[target].source_span_ids == row.source_span_ids for target in targets)
                                   for row in original.nuclei):
                # The two-clause grammar did not prove this replacement.
                # The generic quotation path must not withdraw either half.
                unresolved.append(EmlisUnresolvedPartV1(ev, 'correction_replacement_unsupported'))
                continue
            # Only a uniquely located, complete appraisal source can withdraw
            # its owned pair (or proven reason + pair). Keep the full span
            # closure: unrelated/extra nuclei must not join the withdrawal.
            whole_appraisal = False
            if withdrawal and (not targets or not legacy_withdrawal_precedence):
                groups = []
                for relation in original.relations:
                    if not gp.source_owned_result_appraisal(relation, original.nuclei):
                        continue
                    event = index[relation.from_nucleus_id]
                    if resolver.resolve(event.source_span_ids[0]).raw_text.rstrip("。．.") != quoted:
                        continue
                    group = (relation.from_nucleus_id, relation.to_nucleus_id)
                    reason = None if legacy_reason_withdrawal else gp.source_owned_result_appraisal_reason(
                        relation, original.nuclei, original.relations)
                    if reason is not None:
                        group = (*group, reason.nucleus_id)
                    if {n.nucleus_id for n in original.nuclei
                        if n.source_fields == event.source_fields
                        and n.source_span_ids == event.source_span_ids} == set(group):
                        groups.append(group)
                # Count both representations of source occurrences. A direct
                # generic match must not hide another proven whole sentence.
                # Historical checkpoint replay alone keeps the old precedence.
                if len(targets) + len(groups) > 1:
                    targets = ()
                elif len(groups) == 1:
                    targets, whole_appraisal = groups[0], True
            if len(targets) != 1 and not whole_appraisal:
                unresolved.append(EmlisUnresolvedPartV1(ev, "correction_target_unresolved"))
                continue
            operation, binding, about = "WITHDRAW" if withdrawal else "REVISE", "EXPLICIT_CORRECTION", "ORIGINAL_OCCASION"
            target_nucleus = index[targets[0]]
            target_times = set(target_nucleus.semantic_frame.attribute_codes)
            if target_nucleus.source_fields == (ANSWER_FIELD,) and target_times & {"thread_time:answer_time","thread_time:prior_answer_time"}:
                about = "ANSWER_TIME"
                prior_answer_time = True
                temporal_anchor = next((x.split(":",1)[1] for x in target_times if x.startswith("thread_time_anchor:")),
                    resolver.qualified_ref(target_nucleus.source_span_ids[0]).source_envelope_id)
            appraisal_replacement = not legacy_appraisal_correction and (
                gp._thread_withdrawn_result_appraisal(target_nucleus, original.relations)
                or any(r.to_nucleus_id == target_nucleus.nucleus_id
                    and gp.source_owned_result_appraisal(r, original.nuclei) for r in original.relations))
            # The quoted old text locates the claim. Only the new range can
            # supply a deictic time, bound to this answer's source envelope.
            if (replacement and appraisal_replacement and not legacy_appraisal_answer_time
                and replacement['new'].startswith('今は')
                and gp._result_appraisal_predicate(replacement['new'])):
                now = _NOW.match(replacement['new'])
                about, temporal_anchor, prior_answer_time = 'ANSWER_TIME', answer.envelope.envelope_id, False
            elif (replacement and appraisal_replacement and not legacy_appraisal_answer_time
                and not legacy_appraisal_original_time and prior_answer_time and replacement['new'].startswith('その時は')
                and gp._result_appraisal_predicate(replacement['new'])):
                then = _THEN.match(replacement['new'])
                about, temporal_anchor, prior_answer_time = 'ORIGINAL_OCCASION', thread.original.envelope.envelope_id, False
            # Only the versioned original pair (or its admitted replacement)
            # grants this correction grammar. Old checkpoint plans lack it.
            response_slots = tuple(sorted({c.split(':')[-1] for c in target_times
                if c.startswith(('source_relief_cognition_origin:', 'thread_subject:relief_cognition_replacement:'))}))
            response_slot = response_slots[0] if len(response_slots) == 1 else None
            nucleus = None if withdrawal else _answer_nucleus(span, raw=answer.source.answer_text_private,
                about_time="PRIOR_ANSWER_TIME" if prior_answer_time else about, source_start=replacement.start("new"), source_end=replacement.end("new"), outcome_standard=outcome_standard,
                prior_answer_source=quoted if target_nucleus.source_fields == (ANSWER_FIELD,) else None,
                result_appraisal_replacement=appraisal_replacement,
                legacy_appraisal_answer_time=legacy_appraisal_answer_time,
                relief_cognition_slot=response_slot)
            # The old quote locates an already accepted SELF uncertainty; it
            # cannot turn the replacement's explicit present into a past feeling.
            # Stay within the existing finite present-feeling grammar and require
            # old admission first. Other targets, past/unsupported replacements,
            # and u350's invalidated retained groups keep their existing outcome.
            replacement_now = _NOW.match(replacement['new']) if replacement else None
            replacement_feeling = replacement['new'][replacement_now.end():] if replacement_now else ''
            if (not legacy_unknown_replacement_time and nucleus is not None
                and target_nucleus.kind == 'uncertainty'
                and target_nucleus.semantic_frame.actor == 'current_user'
                and target_nucleus.semantic_frame.predicate_kind == 'uncertainty'
                and target_nucleus.semantic_frame.modality == 'uncertain'
                and target_nucleus.semantic_frame.time_scope == 'current_input'
                and nucleus.kind == 'reaction' and nucleus.semantic_frame.actor == 'current_user'
                and nucleus.semantic_frame.modality == 'feeling'
                and replacement_now and replacement_now.group().startswith(('今は', '現在は'))
                and _FEELING.fullmatch(replacement_feeling)
                and not _PAST.search(replacement_feeling)):
                current = _answer_nucleus(span, raw=answer.source.answer_text_private,
                    about_time='ANSWER_TIME',
                    source_start=replacement.start('new') + replacement_now.end(),
                    source_end=replacement.end('new'), outcome_standard=outcome_standard)
                if current is not None:
                    nucleus = current
                    now, then = replacement_now, None
                    about, temporal_anchor, prior_answer_time = 'ANSWER_TIME', answer.envelope.envelope_id, False
            if nucleus and prior_answer_time:
                nucleus = replace(nucleus,semantic_frame=replace(nucleus.semantic_frame,
                    attribute_codes=(*nucleus.semantic_frame.attribute_codes,"thread_time_anchor:"+temporal_anchor)))
            if replacement and nucleus is None:
                unresolved.append(EmlisUnresolvedPartV1(ev, "correction_replacement_unsupported"))
                operation = "WITHDRAW"
        elif decision_detail:
            about = 'ORIGINAL_OCCASION' if decision_detail in (
                'setting', 'role_image', 'reading', 'cue', 'listening_priority', 'consultation_reference', 'recalled_choice',
                'remembered_response',
                'hesitation_concern', 'hesitation_cue', 'hesitation_wish',
                'prior_plan', 'meeting_wish', 'shared_time', 'help_reason', 'helper') else 'ANSWER_TIME'
            if about == 'ANSWER_TIME':
                temporal_anchor = answer.envelope.envelope_id
            targets = focus
            start, end = 0, None
            if paired_reasons:
                if text != paired_reasons[0].string:
                    unresolved.append(EmlisUnresolvedPartV1(ev, 'answer_syntax_unsupported'))
                    continue
                start, end = paired_reasons[0].span()
                extra_reason = _answer_nucleus(span, raw=answer.source.answer_text_private,
                    source_start=paired_reasons[1].start(), source_end=paired_reasons[1].end(),
                    about_time=about, decision_detail=decision_detail)
                if extra_reason is None:
                    unresolved.append(EmlisUnresolvedPartV1(ev, 'answer_syntax_unsupported'))
                    continue
                extra_reason = replace(extra_reason, nucleus_id=extra_reason.nucleus_id + ':second_reason')
            if weighing_revision:
                start, end = weighing_revision.words.span()
                if text != weighing_revision.words.string:
                    unresolved.append(EmlisUnresolvedPartV1(ev, 'answer_syntax_unsupported'))
                    continue
                if weighing_revision.replaces is not None:
                    temporal_anchor = thread.answers[weighing_revision.replaces].envelope.envelope_id
                    targets = tuple(row.nucleus_id for row in original.nuclei
                        if row.source_fields == (ANSWER_FIELD,) and len(row.source_span_ids) == 1
                        and resolver.qualified_ref(row.source_span_ids[0]).source_envelope_id == temporal_anchor
                        and 'thread_subject:decision_detail' in row.semantic_frame.attribute_codes)
                    if decision_detail == 'recalled_choice':
                        from .emlis_question import _WEIGHING_QUOTED_REVISION
                        changed = _WEIGHING_QUOTED_REVISION.fullmatch(text)
                        targets = tuple(t for t in targets if changed and
                                        _text(index[t], index, resolver) == changed['old'])
                    if len(targets) != 1:
                        unresolved.append(EmlisUnresolvedPartV1(ev, 'correction_target_unresolved'))
                        continue
                    # A correction of a correction replaces the latest wording,
                    # but still describes the occasion of the original answer.
                    temporal_anchor = next((code.split(':', 1)[1]
                        for code in index[targets[0]].semantic_frame.attribute_codes
                        if code.startswith('thread_time_anchor:')), temporal_anchor)
                    operation, binding, prior_answer_time = 'REVISE', 'EXPLICIT_CORRECTION', True
                    if decision_detail == 'recalled_choice':
                        temporal_anchor, prior_answer_time = thread.original.envelope.envelope_id, False
            nucleus = _answer_nucleus(span, raw=answer.source.answer_text_private, source_start=start, source_end=end,
                about_time='PRIOR_ANSWER_TIME' if prior_answer_time else about, decision_detail=decision_detail)
            if not nucleus:
                unresolved.append(EmlisUnresolvedPartV1(ev, 'answer_syntax_unsupported'))
                continue
            if prior_answer_time:
                nucleus = replace(nucleus, semantic_frame=replace(nucleus.semantic_frame, attribute_codes=(
                    *nucleus.semantic_frame.attribute_codes, 'thread_time_anchor:' + temporal_anchor)))
        elif span.span_id in wish_roles:
            role = wish_roles[span.span_id]
            about, temporal_anchor = 'ANSWER_TIME', answer.envelope.envelope_id
            nucleus = _answer_nucleus(span, raw=answer.source.answer_text_private, about_time=about,
                                      self_wish_role=role)
            if nucleus is None:
                unresolved.append(EmlisUnresolvedPartV1(ev, 'answer_syntax_unsupported'))
                continue
            targets = focus if role in ('conditional_wish', 'role_wish') else ()
        elif span.span_id in concern_claims:
            role = concern_claims[span.span_id]
            about = 'BEFORE_ANSWER_TIME' if role == 'observation' else 'ANSWER_TIME'
            nucleus = _answer_nucleus(span, raw=answer.source.answer_text_private,
                                      about_time=about, witnessed_concern_role=role)
            if nucleus is None:
                unresolved.append(EmlisUnresolvedPartV1(ev, 'answer_syntax_unsupported'))
                continue
            targets = () if role == 'observation' else focus
            temporal_anchor = answer.envelope.envelope_id
        else:
            if _OTHER_TIME.match(text) and not (
                    completed and len(thread.answers) == 1 and next_day_outing_reason(event, text)):
                unresolved.append(EmlisUnresolvedPartV1(ev, "explicit_other_time_target_unresolved"))
                continue
            offset = (then.end() if then else now.end() if now else 0)
            routine = (completed and len(thread.answers) == 1 and isinstance(event[2], dict)
                       and event[2].get('routine') and routine_reason(event[2], text))
            work_reason = (completed and len(thread.answers) == 1 and '仕事' in thread.original.categories
                           and work_reply_reason(event, text))
            reason = received_reason is not None or bool(routine or work_reason) or bool(explicit_experience_reason and not now and not hesitation and not reschedule and not help_request
                          and (authored_decision_reason(text[offset:]) if completed
                               else _EXPERIENCE_REASON_ANSWER.fullmatch(text[offset:]))
                          and (not _UNCONFIRMED_CIRCUMSTANCE.search(text) or
                               (completed and any(pattern.fullmatch(authored_decision_reason(text[offset:]) or '')
                                                  for pattern in (_EXPECTED_EFFECT, _REQUEST_RULE)))))
            if (completed and len(thread.answers) == 1 and isinstance(event[2], dict)
                    and event[2].get('delayed_work')):
                if other := other_work_reason(event[2]['delayed_work'], text):
                    if other[0] and other[0] == other[1]:
                        known_unchanged = True
                    else:
                        unresolved.append(EmlisUnresolvedPartV1(ev, 'answer_target_time_unresolved'))
                    continue
                reason = bool(delayed_work_reason(event, text))
            if completed and isinstance(event[2], dict) and event[2].get('paired_work'):
                # The later questions concern a hypothetical reply and a priority.
                # Only a recognized decision_detail above can describe those.
                if len(thread.answers) > 1:
                    unresolved.append(EmlisUnresolvedPartV1(ev, 'answer_syntax_unsupported'))
                    continue
                stated, repeated = paired_work_answer(event, text)
                if not stated:
                    if repeated:
                        known_unchanged = True
                    else:
                        unresolved.append(EmlisUnresolvedPartV1(ev, 'answer_target_time_unresolved'))
                    continue
                reason = True
            about = "ANSWER_TIME" if now else "ORIGINAL_OCCASION" if then or reason or named_occasion or _PAST.search(text) else "UNRESOLVED"
            if about == "UNRESOLVED":
                unresolved.append(EmlisUnresolvedPartV1(ev, "answer_target_time_unresolved"))
                continue
            nucleus = _answer_nucleus(span, raw=answer.source.answer_text_private,
                                      about_time=about, source_start=offset, outcome_standard=outcome_standard,
                                      feeling_circumstance=feeling_circumstance, experience_reason=reason,
                                      answered_difficulty=answered_difficulty, changed_plan_event=changed_plan_event, named_occasion=named_occasion,
                                      received_absence=received_reason is not None,
                                      allow_colloquial_feeling=colloquial_feeling and bool(now) and not correcting_then)
            if nucleus is None:
                unresolved.append(EmlisUnresolvedPartV1(ev, "answer_syntax_unsupported"))
                continue
            targets = (received_reason,) if received_reason is not None else tuple(focus[:1])
            if now:
                binding = "SAME_OCCASION_CURRENT_STATE"
            elif then and correcting_then:
                candidates = tuple(row.nucleus_id for row in original.nuclei
                    if row.nucleus_id in focus and row.kind in {"reaction", "state", "value"}
                    and set(row.source_fields) & {"memo", "memo_action", ANSWER_FIELD})
                if len(candidates) != 1:
                    unresolved.append(EmlisUnresolvedPartV1(ev, "correction_target_unresolved"))
                    continue
                targets, operation, binding = candidates, "REVISE", "EXPLICIT_CORRECTION"
            # Exact source-semantic repetition is assessed, not relabelled as
            # a fresh interpretation. Politeness alone cannot change meaning.
            normalized = _repetition_key(text[offset:])
            if (operation == "ADD" and about == "ORIGINAL_OCCASION"
                    and any(_repetition_key(_text(row, index, resolver)) == normalized
                            and row.semantic_frame.actor == nucleus.semantic_frame.actor
                            and row.semantic_frame.time_scope == nucleus.semantic_frame.time_scope
                            and row.semantic_frame.polarity == nucleus.semantic_frame.polarity
                            for row in original.nuclei if row.nucleus_id in focus)):
                known_unchanged = True
                continue
        if span.span_id in concern_claims:
            temporal = AnswerTemporalBindingV1(about, temporal_anchor, ev,
                'past_before_answer' if about == 'BEFORE_ANSWER_TIME' else 'answer_present_concern')
        else:
            temporal = AnswerTemporalBindingV1(about, temporal_anchor,
                ev if then or now else (), "revision_of_answer_time" if prior_answer_time else "answer_deictic_now" if now else None)
        superseded = targets if operation in {"REVISE", "WITHDRAW"} else ()
        dependencies = _dependent_refs(original, superseded)
        changed = (nucleus.nucleus_id,) if nucleus else ()
        if extra_reason:
            changed += (extra_reason.nucleus_id,)
        item = EmlisAnswerUpdateItemV1(
            identity("emlis-update", answer.envelope.envelope_id, ev, operation, targets, changed, about),
            binding, targets, ev, temporal, operation, changed, superseded, dependencies)
        updates.append(item)
        inactive.extend((*superseded, *dependencies))
        if nucleus:
            added.append(nucleus)
        if extra_reason:
            added.append(extra_reason)
    if not updates and not unresolved and not known_unchanged:
        unresolved.append(EmlisUnresolvedPartV1(tuple(row.evidence_id for row in answer.evidence_refs),
                                               "answer_syntax_unsupported"))
    disposition = "MATERIAL_UPDATE" if updates else "UNRESOLVED" if unresolved else "NO_MATERIAL_UPDATE"
    new_meaning = identity("emlis-meaning", base, tuple(asdict(x) for x in updates)) if updates else base
    update = AnswerMeaningUpdateV1(answer.envelope.envelope_id, question.question_id, base,
                                   tuple(updates), tuple(unresolved), disposition, new_meaning)
    checkpoint = EmlisMeaningCheckpointV1(
        identity("emlis-checkpoint", thread.source_prefix_ref, base, asdict(update)),
        thread.source_prefix_ref, base, update,
        "PARTIAL" if updates and unresolved else "UNRESOLVED" if unresolved else "RESOLVED",
        tuple(row.update_ref for row in updates), tuple(dict.fromkeys(inactive)), tuple(unresolved))
    prepared = PreparedEmlisMeaning(thread, original, tuple(added), checkpoint)
    retained_pair = _unchanged_relief_cognition_update_source(prepared)
    # The u350 three-duty initial source has a different U selection from
    # the older pair helper. Version only this newly retained implicit ADD;
    # existing explicit-time and withdrawal checkpoints keep their identities.
    if (retained_pair is None and len(updates) == 1 and updates[0].operation == 'ADD'
        and not updates[0].temporal_binding.time_expression_evidence_refs):
        retained_pair = _unchanged_relief_cognition_update_source(
            prepared, _allow_received_reaction_withdrawal=True)
    if retained_pair is not None:
        if legacy_relief_cognition_update_retention:
            prepared = replace(prepared, legacy_relief_cognition_update_retention=True)
        else:
            mixed = gp._source_mixed_relief_unknown_group(
                original.nuclei, original.relations, thread.original.evidence_spans,
                thread.original.normalized_current_input)
            version = ('source_mixed_relief_unknown_update_retention:v1' if mixed
                       else 'source_relief_cognition_update_retention:v1')
            update = replace(update, new_meaning_ref=identity(
                'emlis-meaning', base, tuple(asdict(x) for x in updates), version))
            checkpoint = replace(checkpoint, answer_update=update, checkpoint_id=identity(
                'emlis-checkpoint', thread.source_prefix_ref, base, asdict(update), version))
            prepared = replace(prepared, checkpoint=checkpoint)
    # The server-bound reference is checked by re-derivation from all sources.
    supplied = thread.control.prepared_meaning_checkpoint_ref
    if supplied is not None and supplied != checkpoint.checkpoint_id:
        raise ValueError("emlis_checkpoint_source_prefix_mismatch")
    return prepared


def build_updated_grounded_plan(prepared: PreparedEmlisMeaning):
    """Post-checkpoint plan construction; failure cannot undo meaning."""
    if getattr(prepared, "semantic_snapshot", ""):
        from .emlis_semantic_admission import derive_snapshot_plan
        return derive_snapshot_plan(prepared)
    if not prepared.thread.answers or prepared.checkpoint.answer_update.disposition == "NO_MATERIAL_UPDATE":
        return prepared.original_plan
    return _active_plan(prepared.original_plan, prepared.thread,
                        prepared.accepted_nuclei, set(prepared.checkpoint.inactive_claim_refs),
                        prepared.checkpoint.answer_update.updates if prepared.checkpoint.answer_update else (),
                        prepared.checkpoint.unresolved_parts, prepared=prepared)


@dataclass(frozen=True, slots=True)
class BoundFeelingCircumstance:
    question_id: str
    answer_id: str
    feeling_range: tuple[int, int]
    circumstance_range: tuple[int, int]


def bound_feeling_circumstance(prepared: PreparedEmlisMeaning) -> BoundFeelingCircumstance | None:
    """Return authored evidence ranges for one resolved, bound circumstance answer."""
    thread = prepared.thread
    question = thread.control.question_control_context.pending_question
    update = prepared.checkpoint.answer_update
    if (question is None or question.decision.target_kind != PERSONAL_FEELING_CIRCUMSTANCE
            or len(thread.answers) != 1 or prepared.checkpoint.assessment_status != 'RESOLVED'
            or prepared.checkpoint.inactive_claim_refs or update is None or len(update.updates) != 1):
        return None
    answer, = thread.answers
    item, = update.updates
    if (answer.source.question_id != question.question_id or update.question_ref != question.question_id
            or update.answer_source_ref != answer.envelope.envelope_id
            or item.operation != 'ADD' or item.binding_kind != 'QUESTION_FOCUS'
            or item.temporal_binding.about_time != 'ORIGINAL_OCCASION'
            or item.temporal_binding.anchor_source_ref != thread.original.envelope.envelope_id
            or item.target_meaning_refs != question.decision.affected_meaning_refs
            or len(item.target_meaning_refs) != 1 or len(item.changed_claim_refs) != 1):
        return None
    feeling = next((row for row in prepared.original_plan.nuclei
        if row.nucleus_id == item.target_meaning_refs[0]), None)
    circumstance = next((row for row in prepared.accepted_nuclei
        if row.nucleus_id == item.changed_claim_refs[0]), None)
    if (feeling is None or circumstance is None or feeling.source_fields != ('memo',)
            or circumstance.source_fields != (ANSWER_FIELD,)
            or 'thread_subject:feeling_circumstance' not in circumstance.semantic_frame.attribute_codes
            or len(feeling.source_span_ids) != 1 or len(circumstance.source_span_ids) != 1):
        return None
    resolver = thread.resolver()
    feeling_ref = resolver.qualified_ref(feeling.source_span_ids[0])
    circumstance_ref = resolver.qualified_ref(circumstance.source_span_ids[0])
    if (feeling_ref.source_envelope_id != thread.original.envelope.envelope_id
            or circumstance_ref.source_envelope_id != answer.envelope.envelope_id
            or feeling_ref.evidence.evidence_id not in question.decision.supporting_evidence_refs
            or circumstance_ref.evidence.evidence_id not in item.evidence_refs):
        return None
    f, c = feeling_ref.evidence, circumstance_ref.evidence
    return BoundFeelingCircumstance(question.question_id, answer.source.answer_id,
        (f.scalar_start, f.scalar_end), (c.scalar_start, c.scalar_end))
