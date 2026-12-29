from __future__ import annotations

"""Pure Emlis question selection from grounded input meaning, never prose."""

from dataclasses import replace
from typing import NamedTuple

import re

from . import message_deliberation as messages

from emlis_ai_grounded_human_reception import final_reception_source_anchor_text
from emlis_ai_grounded_observation_plan import (
    build_final_stage1_grounded_observation_plan,
    _source_independent_performed_action,
    _source_operator_owner_scope_is_bound,
    _source_prefix_opens_report,
    _source_self_appraisal, _source_self_appraisal_parts,
    _source_initial_personal_meaning_from_resolver,
    _top_level_text,
)
from emlis_ai_safety_triage import TRIAGE_SAFE_OBSERVATION

from .emlis_question_wording import (
    BACKGROUND, conversation_prompt, feeling_prompt, legacy_question_prompt, quoted_prompt, received_prompt,
    received_question_event as received_question_event, same_question_prompt,
)
from .emlis_thread_contracts import EmlisClarificationV1, EmlisQuestionDecisionV1
from .setting_concern import (
    _ASSIGNED_ROLE_NAME, _FIRST_TIME_ROLE, _ROLE_OCCASION, _PLUS_UNSPECIFIED_ENVIRONMENT, _setting_question,
)
from .emlis_thread_source import AdmittedEmlisThread, identity

# Selection reads the same original for both paid plans. Issuance and
# subsequent rounds remain bounded by the admitted question control.
_PAID_Q3 = frozenset({'Q3_PLUS', 'Q3_PREMIUM'})

_RECEIVED_EVENT = re.compile(
    r"(?:褒められ|ほめられ|言われ|伝えられ|評価され|断られ|誘われ|頼まれ|"
    r"連絡が来|返事が来|返信が来|声をかけられ|声を掛けられ)"
)
_PERSONAL_MEANING = re.compile(
    r"(?:自分|私|わたし|僕|ぼく).{0,24}(?:にとって|には).{1,36}(?:意味|感じ|思)|"
    r"(?:と|ように|ようで|みたいに)(?:受け取|感じ|思)|"
    r"(?:から|ので|ため).{0,30}(?:嬉|うれ|重|寂|さび|悲|辛|つら)|"
    r"(?:嬉|うれ|重|寂|さび|悲|辛|つら).{0,20}(?:のは|理由は)|"
    r"(?:ようで|と思って)[、,].{0,12}(?:重|寂|悲|怖|嬉|うれ|つら)|"
    r"と思った$"
)
_COMPLETE_PERSONAL_REASON = (
    r"[、，,\s]*[^「」『』。．.!！?？\r\n]+(?:から|ため)(?:(?:です|でした)[。．.]?|[。．.])"
)
_LINKED_PERSONAL_REASON = re.compile(rf"(?:その理由は|そう感じたのは){_COMPLETE_PERSONAL_REASON}")

_REASON_ATTRIBUTED_ELSEWHERE = re.compile(
    r"(?:(?:ただ|ただし|でも)[、，,]\s*)?"
    r"(?:これは(?:(?:私|わたし|自分)ではなく[、，,]?\s*)?"
    r"(?:妹|姉|兄|弟|父|母|祖父|祖母|友人|同僚|上司)"
    r"(?:の理由(?:です|でした|で[、，,]\s*(?:私|わたし|自分)の理由は(?:まだ)?(?:分かりません|わかりません))"
    r"|が自分(?:自身)?の[^。！？「」『』\r\n]{1,36}?"
    r"(?:話した|答えた|書いた)理由(?:です|でした))"
    r"|(?:その|この)理由は(?:私|わたし|自分)には当てはまり(?:ませんでした|ません))"
    r"(?=[。．.、，,]|$)"
)
_NAMED_FEELING = (
    r"(?P<stem>嬉し|うれし|寂し|さびし|さみし|悲し|苦し|つら|辛|怖|こわ|楽し|重|しんど)"
    r"(?P<ending>くなかった|くない|かった|い)"
)
_NAMED_REASON_LEAD = rf"{_NAMED_FEELING}(?:のは|理由は)"
_FEELING_ALIASES = {'うれし': '嬉し', 'さびし': '寂し', 'さみし': '寂し', '辛': 'つら', 'こわ': '怖'}
_RECEIVED_TIME_LINK = r"(?:とき|時)(?:に|は)?[、，,]"
_RECEIVED_SCENE_SEPARATOR = re.compile(r"(?:のに|けれど|けど|が[、,]|[、,])")
_RECEIVED_TIME_REACTION = re.compile(_RECEIVED_TIME_LINK)
_RECEIVED_REACTION_OPEN = (
    r"[ \t\u3000]*(?:(?:私|わたし|僕|ぼく|俺|おれ|自分)(?:には|にも|は|も)[、，,]?[ \t\u3000]*)?"
    r"(?:あまり|少し|ちょっと|まだ|全然|とても|かなり|本当に)?"
)
_RECEIVED_REACTION_FEELING = rf"{_RECEIVED_REACTION_OPEN}{_NAMED_FEELING}(?:です|んです)?"
_RECEIVED_REACTION = re.compile(
    rf"(?:(?:のに|けれども?|けど|が)[、，,]?|{_RECEIVED_TIME_LINK}|[、，,]){_RECEIVED_REACTION_FEELING}"
)
_PLUS_RECEIVED_TIME_LINK = (
    r"(?:(?:あと|後|場面)で[、，,]?|(?:とき|時|際|直後|あと|後|瞬間|途端)(?:には|に|は)?[、，,]?)"
)
# A physical response alone does not say what the new role meant to the writer.
_ROLE_REQUEST = r"(?:を(?:頼まれ|任され|依頼され)|に指名され)"
_ROLE_ARRANGEMENT = r"を(?:する|務める|担当する)ことにな(?:っ(?=た|て)|り(?=ました))"
_RECEIVED_ROLE_CONTEXT = (
    r"[^。！？、，,「」『』はがも\s]{1,26}?(?:の|(?:で|から|に)[、，,]?[ \t\u3000]*)"
    rf"(?={_FIRST_TIME_ROLE}{_ASSIGNED_ROLE_NAME}{_ROLE_REQUEST})")
_ASSIGNED_ROLE_EVENT = re.compile(
    r"(?:(?:今日|昨日|一昨日|今朝|今夜|先週|先月|先日|前回)[、，,][ \t\u3000]*)?"
    r"(?P<event>(?:(?:私|わたし|僕|ぼく|俺|おれ|自分)(?:は|が))?"
    rf"(?:{_ROLE_OCCASION}|{_RECEIVED_ROLE_CONTEXT})?{_FIRST_TIME_ROLE}"
    rf"(?P<role>{_ASSIGNED_ROLE_NAME})"
    rf"(?:{_ROLE_REQUEST}|(?P<arranged>{_ROLE_ARRANGEMENT})))")
_ASSIGNED_ROLE_ALONE = re.compile(_ASSIGNED_ROLE_EVENT.pattern + r"(?:た|ました)[。．.]?")
# The degree of a physical response is not the recorded strength of an emotion.
_BODILY_DEGREE = r"(?:ほんの少し|少し|ちょっと|かなり|とても|すごく|強く|大きく)"
_ASSIGNED_ROLE_RESPONSE = re.compile(
    _ASSIGNED_ROLE_EVENT.pattern +
    r"(?:た(?:とき|時|瞬間|直後|際|途端)(?:には|に|は)?|て|"
    r"(?P<separate>(?:た|ました)[。．.]\s*その(?:とき|時|瞬間|直後)(?:には|に|は)?))[、，,]?"
    rf"(?P<response>(?P<degree>{_BODILY_DEGREE})?(?:"
    rf"胸が(?(degree)|{_BODILY_DEGREE}?)高鳴(?:った|りました)|"
    rf"(?:胸|心臓)が(?(degree)|{_BODILY_DEGREE}?)(?:どきどき|ドキドキ|ばくばく|バクバク)(?:した|しました)|"
    rf"(?:緊張で)?手が(?(degree)|{_BODILY_DEGREE}?)震え(?:た|ました)))"
    r"[。．.]?"
)
_PLUS_RECEIVED_DATE_PREFIX = re.compile(r"^(?:今日|昨日|一昨日|今朝|今夜|先週|先月|先日|前回)[、，,][ \t\u3000]*")
_PLUS_NEXT_RECEIVED_TIME = re.compile(r"その(?:とき|時|直後)(?=[、，,には])")
_PLUS_RECEIVED_TIME_REACTION = re.compile(_PLUS_RECEIVED_TIME_LINK)
_PLUS_TIMED_RECEIVED_REACTION = re.compile(rf"{_PLUS_RECEIVED_TIME_LINK}{_RECEIVED_REACTION_FEELING}")
_PLUS_TIMED_NOMINAL_REACTION = re.compile(
    rf"{_PLUS_RECEIVED_TIME_LINK}{_RECEIVED_REACTION_OPEN}"
    r"(?P<stem>不安(?=だ|で|に)|緊張(?=し))(?P<ending>になりました|になった|だった|でした|です|だ|しました|した)"
)
_PLUS_NOMINAL_REASON_LEAD = (
    r"(?P<stem>不安(?=だ|な|に)|緊張(?=し))(?P<ending>になった|だった|な|した)(?:のは|理由は)"
)
_PLUS_NOMINAL_PERSONAL_REASON = re.compile(
    rf"(?:(?:私|わたし|僕|ぼく|俺|おれ|自分)が)?{_PLUS_NOMINAL_REASON_LEAD}{_COMPLETE_PERSONAL_REASON}"
)
_PLUS_NOMINAL_REASON_MENTION = re.compile(_PLUS_NOMINAL_REASON_LEAD)
_NAMED_PERSONAL_REASON = re.compile(
    rf"(?:(?:私|わたし|僕|ぼく|俺|おれ|自分)が)?{_NAMED_REASON_LEAD}{_COMPLETE_PERSONAL_REASON}"
)
_NAMED_REASON_MENTION = re.compile(_NAMED_REASON_LEAD)
_NONFACT = re.compile(r"(?:と言った|と言って|そうなら|たら|なら|かもしれ|と言う話|なかった|ていない|なかったら|だろう)")
_FACTUAL_RECEIVED = re.compile(r"(?:褒められ|ほめられ|言われ|伝えられ|評価され|断られ|誘われ|頼まれ|声をかけられ|声を掛けられ)(?:た|ました)$|(?:連絡|返事|返信)が来(?:た|ました)$")
_PLUS_ADDITIONAL_RECEIVED_EVENT = r"(?:知らされ|任され|依頼され|指名され)"
_PLUS_RECEIVED_EVENT = re.compile(
    rf"{_RECEIVED_EVENT.pattern}|{_PLUS_ADDITIONAL_RECEIVED_EVENT}|{_ASSIGNED_ROLE_NAME}{_ROLE_ARRANGEMENT}")
_PLUS_FACTUAL_RECEIVED = re.compile(rf"{_FACTUAL_RECEIVED.pattern}|{_PLUS_ADDITIONAL_RECEIVED_EVENT}(?:た|ました)$")
_CORRESPONDENCE = r'(?:手紙|メール|メッセージ|はがき|葉書|便り)'
_PLUS_OWNED_RECEIPT = re.compile(
    r"^(?:私|わたし|僕|ぼく|俺|おれ|自分)の[^はがも、，,。．.!！?？「」『』\r\n]{1,30}に(?:連絡|返事|返信)が来(?:た|ました)$")
PERSONAL_FEELING_CIRCUMSTANCE = "PERSONAL_FEELING_CIRCUMSTANCE"
PERSONAL_EXPERIENCE_REASON = "PERSONAL_EXPERIENCE_REASON"
PERSONAL_UNSPECIFIED_CONCERN = "PERSONAL_UNSPECIFIED_CONCERN"
PERSONAL_SELF_UNDERSTANDING_FOCUS = 'PERSONAL_SELF_UNDERSTANDING_FOCUS'
_OPEN_SELF_UNDERSTANDING = re.compile(
    r'(?:今は[、，,]?[ \t　]*)?(?:(?:私|わたし|僕|ぼく|俺|おれ|自分)は[、，,]?[ \t　]*)?'
    r'(?P<focus>(?:どんな|どういう|どのような)(?:(?:相手|人)(?:だと|なら)|(?:時|とき|場面|状況)(?:に|なら|だと))'
    r'(?P<activity>[^はが、，,。．.!！?？\s]{1,36}?)(?:たくなる|たいと思う)(?:の)?か)'
    r'(?:は|が)?[、，,]?[ \t　]*(?:自分でも)?まだ(?:よく|はっきり)?'
    r'(?P<uncertainty>分からない|わからない|分かりません|わかりません)(?:です)?'
)
_FUTURE_TOPIC = r"(?:先の未来|未来|将来|今後|これから|この先|(?:(?:来[年週月]|次の[週月年])の)?先行き)"
_UNSPECIFIED_FUTURE = re.compile(
    rf"(?P<topic>{_FUTURE_TOPIC})(?:のこと)?(?:が|は|については?)"
    r"(?:まだ|少し|とても|ずっと|漠然と){0,2}不安(?:だから(?:だ|です|だと思う)|だ|です|なんです|がある)?"
)
_THINKING_ABOUT_FUTURE = re.compile(
    rf"(?:(?P<topic>{_FUTURE_TOPIC})(?:のこと)?|先のこと)(?:を|について)(?:考えた|考えていた|考えました)"
)
_LINGERING_FEELING = re.compile(
    r"(?:気持ちの)?(?:モヤモヤ|もやもや|気がかり|不安)(?:が|は)(?:まだ)?(?:残っている|残っています|消えない)"
)
_RESOLVED_UNSPECIFIED_PROBLEM = re.compile(
    r"(?P<topic>仕事|生活|学校|家庭|人間関係|学業)の(?P<concern>問題|懸念|悩み)が"
    r"(?P<state>解決した|落ち着いた)(?:から(?:だろう|だと思う|だ|です)|(?P<tentative>と思う|ようだ))?"
)
_GENERAL_RELIEF = re.compile(
    r"(?:(?:今日|今朝|今)(?:は|、)?\s*)?(?:(?:なんだか|少し|ちょっと)\s*)?"
    r"(?:気分が[良よ]い|気分が[良よ]くなった|ほっとした|安心した|気が楽になった)"
)
_RESOLVED_PROBLEM_DETAIL = re.compile(
    r"(?:解決した(?:問題|の)|その(?:問題|懸念|悩み))は[、，,]\s*"
    r"(?P<detail>[^。．.!！?？\r\n]+?)(?:です|でした)"
)
_UNRESOLVED_PROBLEM_DETAIL = re.compile(
    r"^(?:この|その|あの|例の|前の|同じ)?(?:仕事の)?(?:問題|懸念|悩み|こと)(?:のこと)?$|"
    r"わから|分から|不明|言えな|書けな|伏せ"
)
_UNEXPLAINED_FEELING = re.compile(
    r"(?:(?:今日|今|きょう|いま)(?:は|も)?[、,\s]*)?"
    r"(?:(?P<first_person>私|わたし|僕|ぼく|俺|おれ|自分)(?:は|も)[、,\s]*)?"
    r"(?:(?P<intensity>本当に|ほんとうに|とても|すごく|かなり|少し|ちょっと)[、,\s]*)?"
    r"(?:(?P<adjective>(?:つら|辛|きつ|しんど|苦し|悲し|怖|こわ|寂し|さびし|さみし|嬉し|うれし)"
    r"(?:かった|い))(?:んです|のです|です)?|"
    r"(?P<nominal>不安|安心|幸せ)(?:(?P<past>だった|でした)(?:んです|のです)?|だ|です|なんです|なのです)?)"
    r"[。．.!！]*"
)


def original_meaning_plan(thread: AdmittedEmlisThread, **legacy):
    return _original_source_meaning_plan(thread.original, **legacy)


def _original_source_meaning_plan(source, *, _legacy_result_appraisal=False, _legacy_appraisal_reason=False,
                          _legacy_received_appraisal_context=False, _legacy_repeated_appraisal_context=False,
                          _legacy_appraisal_retention=False, _legacy_duplicate_appraisal_source=False,
                          _legacy_shared_target_contrast=False, _legacy_received_unfinished_context=False,
                          _legacy_received_reason_context=False, _legacy_received_report_context=False,
                          _legacy_cognitive_feeling_scope=False, _legacy_cognitive_temporal_topic=False,
                          _legacy_feeling_reason_self_scope=False, _legacy_unknown_object_action_scope=False,
                          _legacy_relief_cognition_reception=False, _legacy_cognitive_self_continuation=False,
                          _legacy_relief_unknown_retention=False, _legacy_relief_unknown_source=False,
                          _legacy_relief_cognition_anaphora=False, _legacy_relief_self_recipient=False,
                          _legacy_past_self_unknown=False, _legacy_reverse_time_contrast=False,
                          _legacy_time_contrast_source=False, _legacy_cognitive_feeling_orthography=False,
                          _legacy_mixed_relief_unknown=False, _legacy_relief_received_retention=False,
                          _legacy_initial_personal_meaning=False):
    # Every earlier source version predates the initial three-role experience.
    # A saved identity is re-derived from that complete version, never relabeled.
    initial_personal_legacy = any(value for name, value in locals().items()
                                 if name.startswith('_legacy_'))
    return build_final_stage1_grounded_observation_plan(
        source.normalized_current_input, evidence_spans=source.evidence_spans,
        _legacy_initial_personal_meaning=initial_personal_legacy,
        _legacy_relief_received_retention=(_legacy_relief_received_retention or any((
            _legacy_mixed_relief_unknown,
            _legacy_cognitive_feeling_orthography, _legacy_time_contrast_source,
            _legacy_reverse_time_contrast, _legacy_past_self_unknown,
            _legacy_relief_self_recipient, _legacy_relief_cognition_anaphora,
            _legacy_relief_unknown_source, _legacy_relief_unknown_retention,
            _legacy_cognitive_self_continuation, _legacy_relief_cognition_reception,
            _legacy_unknown_object_action_scope, _legacy_feeling_reason_self_scope,
            _legacy_cognitive_temporal_topic, _legacy_cognitive_feeling_scope,
            _legacy_result_appraisal, _legacy_appraisal_reason, _legacy_received_appraisal_context,
            _legacy_repeated_appraisal_context, _legacy_appraisal_retention, _legacy_duplicate_appraisal_source,
            _legacy_shared_target_contrast, _legacy_received_unfinished_context,
            _legacy_received_reason_context, _legacy_received_report_context))),
        _legacy_mixed_relief_unknown=(_legacy_mixed_relief_unknown or any((
            _legacy_cognitive_feeling_orthography, _legacy_time_contrast_source,
            _legacy_reverse_time_contrast, _legacy_past_self_unknown,
            _legacy_relief_self_recipient, _legacy_relief_cognition_anaphora,
            _legacy_relief_unknown_source, _legacy_relief_unknown_retention,
            _legacy_cognitive_self_continuation, _legacy_relief_cognition_reception,
            _legacy_unknown_object_action_scope, _legacy_feeling_reason_self_scope,
            _legacy_cognitive_temporal_topic, _legacy_cognitive_feeling_scope,
            _legacy_result_appraisal, _legacy_appraisal_reason, _legacy_received_appraisal_context,
            _legacy_repeated_appraisal_context, _legacy_appraisal_retention, _legacy_duplicate_appraisal_source,
            _legacy_shared_target_contrast, _legacy_received_unfinished_context,
            _legacy_received_reason_context, _legacy_received_report_context))),
        _legacy_cognitive_feeling_orthography=(_legacy_cognitive_feeling_orthography or any((
            _legacy_time_contrast_source, _legacy_reverse_time_contrast, _legacy_past_self_unknown,
            _legacy_relief_self_recipient, _legacy_relief_cognition_anaphora,
            _legacy_relief_unknown_source, _legacy_relief_unknown_retention,
            _legacy_cognitive_self_continuation, _legacy_relief_cognition_reception,
            _legacy_unknown_object_action_scope, _legacy_feeling_reason_self_scope,
            _legacy_cognitive_temporal_topic, _legacy_cognitive_feeling_scope,
            _legacy_result_appraisal, _legacy_appraisal_reason, _legacy_received_appraisal_context,
            _legacy_repeated_appraisal_context, _legacy_appraisal_retention, _legacy_duplicate_appraisal_source,
            _legacy_shared_target_contrast, _legacy_received_unfinished_context,
            _legacy_received_reason_context, _legacy_received_report_context))),
        _legacy_time_contrast_source=(_legacy_time_contrast_source or _legacy_reverse_time_contrast or any((
            _legacy_past_self_unknown, _legacy_relief_self_recipient, _legacy_relief_cognition_anaphora,
            _legacy_relief_unknown_source, _legacy_relief_unknown_retention,
            _legacy_cognitive_self_continuation, _legacy_relief_cognition_reception,
            _legacy_unknown_object_action_scope, _legacy_feeling_reason_self_scope,
            _legacy_cognitive_temporal_topic, _legacy_cognitive_feeling_scope,
            _legacy_result_appraisal, _legacy_appraisal_reason, _legacy_received_appraisal_context,
            _legacy_repeated_appraisal_context, _legacy_appraisal_retention, _legacy_duplicate_appraisal_source,
            _legacy_shared_target_contrast, _legacy_received_unfinished_context,
            _legacy_received_reason_context, _legacy_received_report_context))),
        _legacy_reverse_time_contrast=(_legacy_reverse_time_contrast or _legacy_past_self_unknown or any((
            _legacy_relief_self_recipient, _legacy_relief_cognition_anaphora,
            _legacy_relief_unknown_source, _legacy_relief_unknown_retention,
            _legacy_cognitive_self_continuation, _legacy_relief_cognition_reception,
            _legacy_unknown_object_action_scope, _legacy_feeling_reason_self_scope,
            _legacy_cognitive_temporal_topic, _legacy_cognitive_feeling_scope,
            _legacy_result_appraisal, _legacy_appraisal_reason, _legacy_received_appraisal_context,
            _legacy_repeated_appraisal_context, _legacy_appraisal_retention, _legacy_duplicate_appraisal_source,
            _legacy_shared_target_contrast, _legacy_received_unfinished_context,
            _legacy_received_reason_context, _legacy_received_report_context))),
        _legacy_past_self_unknown=(_legacy_past_self_unknown or any((
            _legacy_relief_self_recipient, _legacy_relief_cognition_anaphora,
            _legacy_relief_unknown_source, _legacy_relief_unknown_retention,
            _legacy_cognitive_self_continuation, _legacy_relief_cognition_reception,
            _legacy_unknown_object_action_scope, _legacy_feeling_reason_self_scope,
            _legacy_cognitive_temporal_topic, _legacy_cognitive_feeling_scope,
            _legacy_result_appraisal, _legacy_appraisal_reason, _legacy_received_appraisal_context,
            _legacy_repeated_appraisal_context, _legacy_appraisal_retention, _legacy_duplicate_appraisal_source,
            _legacy_shared_target_contrast, _legacy_received_unfinished_context,
            _legacy_received_reason_context, _legacy_received_report_context))),
        _legacy_relief_self_recipient=(_legacy_relief_self_recipient or _legacy_relief_cognition_anaphora or _legacy_relief_unknown_source or _legacy_relief_unknown_retention or _legacy_cognitive_self_continuation
            or _legacy_relief_cognition_reception or any((
                _legacy_unknown_object_action_scope, _legacy_feeling_reason_self_scope,
                _legacy_cognitive_temporal_topic, _legacy_cognitive_feeling_scope,
                _legacy_result_appraisal, _legacy_appraisal_reason, _legacy_received_appraisal_context,
                _legacy_repeated_appraisal_context, _legacy_appraisal_retention, _legacy_duplicate_appraisal_source,
                _legacy_shared_target_contrast, _legacy_received_unfinished_context,
                _legacy_received_reason_context, _legacy_received_report_context))),
        _legacy_relief_cognition_anaphora=(_legacy_relief_cognition_anaphora or _legacy_relief_unknown_source or _legacy_relief_unknown_retention or _legacy_cognitive_self_continuation
            or _legacy_relief_cognition_reception or any((
                _legacy_unknown_object_action_scope, _legacy_feeling_reason_self_scope,
                _legacy_cognitive_temporal_topic, _legacy_cognitive_feeling_scope,
                _legacy_result_appraisal, _legacy_appraisal_reason, _legacy_received_appraisal_context,
                _legacy_repeated_appraisal_context, _legacy_appraisal_retention, _legacy_duplicate_appraisal_source,
                _legacy_shared_target_contrast, _legacy_received_unfinished_context,
                _legacy_received_reason_context, _legacy_received_report_context))),
        _legacy_relief_unknown_source=(_legacy_relief_unknown_source or _legacy_relief_unknown_retention or _legacy_cognitive_self_continuation
            or _legacy_relief_cognition_reception or any((
                _legacy_unknown_object_action_scope, _legacy_feeling_reason_self_scope,
                _legacy_cognitive_temporal_topic, _legacy_cognitive_feeling_scope,
                _legacy_result_appraisal, _legacy_appraisal_reason, _legacy_received_appraisal_context,
                _legacy_repeated_appraisal_context, _legacy_appraisal_retention, _legacy_duplicate_appraisal_source,
                _legacy_shared_target_contrast, _legacy_received_unfinished_context,
                _legacy_received_reason_context, _legacy_received_report_context))),
        _legacy_relief_unknown_retention=(_legacy_relief_unknown_retention or _legacy_cognitive_self_continuation
            or _legacy_relief_cognition_reception or any((
                _legacy_unknown_object_action_scope, _legacy_feeling_reason_self_scope,
                _legacy_cognitive_temporal_topic, _legacy_cognitive_feeling_scope,
                _legacy_result_appraisal, _legacy_appraisal_reason, _legacy_received_appraisal_context,
                _legacy_repeated_appraisal_context, _legacy_appraisal_retention, _legacy_duplicate_appraisal_source,
                _legacy_shared_target_contrast, _legacy_received_unfinished_context,
                _legacy_received_reason_context, _legacy_received_report_context))),
        _legacy_cognitive_self_continuation=(_legacy_cognitive_self_continuation or _legacy_relief_cognition_reception or any((
            _legacy_unknown_object_action_scope, _legacy_feeling_reason_self_scope,
            _legacy_cognitive_temporal_topic, _legacy_cognitive_feeling_scope,
            _legacy_result_appraisal, _legacy_appraisal_reason, _legacy_received_appraisal_context,
            _legacy_repeated_appraisal_context, _legacy_appraisal_retention, _legacy_duplicate_appraisal_source,
            _legacy_shared_target_contrast, _legacy_received_unfinished_context,
            _legacy_received_reason_context, _legacy_received_report_context))),
        _legacy_relief_cognition_reception=(_legacy_relief_cognition_reception or any((
            _legacy_unknown_object_action_scope, _legacy_feeling_reason_self_scope,
            _legacy_cognitive_temporal_topic, _legacy_cognitive_feeling_scope,
            _legacy_result_appraisal, _legacy_appraisal_reason, _legacy_received_appraisal_context,
            _legacy_repeated_appraisal_context, _legacy_appraisal_retention, _legacy_duplicate_appraisal_source,
            _legacy_shared_target_contrast, _legacy_received_unfinished_context,
            _legacy_received_reason_context, _legacy_received_report_context))),
        _legacy_result_appraisal=_legacy_result_appraisal,
        _legacy_appraisal_reason=_legacy_appraisal_reason,
        _legacy_received_appraisal_context=_legacy_received_appraisal_context,
        _legacy_unknown_object_action_scope=(_legacy_unknown_object_action_scope or any((
            _legacy_feeling_reason_self_scope, _legacy_cognitive_temporal_topic, _legacy_cognitive_feeling_scope,
            _legacy_result_appraisal, _legacy_appraisal_reason, _legacy_received_appraisal_context,
            _legacy_repeated_appraisal_context, _legacy_appraisal_retention, _legacy_duplicate_appraisal_source,
            _legacy_shared_target_contrast, _legacy_received_unfinished_context,
            _legacy_received_reason_context, _legacy_received_report_context))),
        _legacy_feeling_reason_self_scope=(_legacy_feeling_reason_self_scope or any((
            _legacy_cognitive_temporal_topic, _legacy_cognitive_feeling_scope,
            _legacy_result_appraisal, _legacy_appraisal_reason,
            _legacy_received_appraisal_context, _legacy_repeated_appraisal_context,
            _legacy_appraisal_retention, _legacy_duplicate_appraisal_source,
            _legacy_shared_target_contrast, _legacy_received_unfinished_context,
            _legacy_received_reason_context, _legacy_received_report_context))),
        _legacy_cognitive_temporal_topic=(_legacy_cognitive_temporal_topic or any((
            _legacy_cognitive_feeling_scope, _legacy_result_appraisal, _legacy_appraisal_reason,
            _legacy_received_appraisal_context, _legacy_repeated_appraisal_context,
            _legacy_appraisal_retention, _legacy_duplicate_appraisal_source,
            _legacy_shared_target_contrast, _legacy_received_unfinished_context,
            _legacy_received_reason_context, _legacy_received_report_context))),
        _legacy_cognitive_feeling_scope=(_legacy_cognitive_feeling_scope or any((
            _legacy_result_appraisal, _legacy_appraisal_reason, _legacy_received_appraisal_context,
            _legacy_repeated_appraisal_context, _legacy_appraisal_retention,
            _legacy_duplicate_appraisal_source, _legacy_shared_target_contrast,
            _legacy_received_unfinished_context, _legacy_received_reason_context,
            _legacy_received_report_context))),
        _legacy_received_report_context=(_legacy_received_report_context or any((
            _legacy_result_appraisal, _legacy_appraisal_reason, _legacy_received_appraisal_context,
            _legacy_repeated_appraisal_context, _legacy_appraisal_retention,
            _legacy_duplicate_appraisal_source, _legacy_shared_target_contrast,
            _legacy_received_unfinished_context, _legacy_received_reason_context))),
        _legacy_received_reason_context=(_legacy_received_reason_context or any((
            _legacy_result_appraisal, _legacy_appraisal_reason, _legacy_received_appraisal_context,
            _legacy_repeated_appraisal_context, _legacy_appraisal_retention,
            _legacy_duplicate_appraisal_source, _legacy_shared_target_contrast,
            _legacy_received_unfinished_context))),
        _legacy_received_unfinished_context=(_legacy_received_unfinished_context or any((
            _legacy_result_appraisal, _legacy_appraisal_reason, _legacy_received_appraisal_context,
            _legacy_repeated_appraisal_context, _legacy_appraisal_retention,
            _legacy_duplicate_appraisal_source, _legacy_shared_target_contrast))),
        _legacy_repeated_appraisal_context=_legacy_repeated_appraisal_context,
        _legacy_appraisal_retention=_legacy_appraisal_retention,
        _legacy_duplicate_appraisal_source=_legacy_duplicate_appraisal_source,
        _legacy_shared_target_contrast=(_legacy_shared_target_contrast or any((
            _legacy_result_appraisal, _legacy_appraisal_reason,
            _legacy_received_appraisal_context, _legacy_repeated_appraisal_context,
            _legacy_appraisal_retention, _legacy_duplicate_appraisal_source))),
    )



# The proposal lives in question control, never in an original/answer claim.
# Its two premises are independently sourced; neither implies a hidden goal.
_APPRAISAL_STANDARD = "PERSONAL_OUTCOME_STANDARD"
_ZERO_OUTCOME = re.compile(r"(?:何も|何一つ|何ひとつ|一つも|ひとつも)(?:でき|出来)(?:なかった|ていない)")
_MATERIAL_PREFIX = re.compile(
    r"^(?:(?:今日|今|現在)(?:は|も)?[、,]?)?"
    r"(?:(?:私|わたし|僕|ぼく|俺|おれ|自分)(?:は|も)[、,]?)?")


def _appraisal_standard_candidate(thread, plan, *, parent_request_id, respect_control):
    """Ask whether an outcome appraisal uses a personally intended standard.

    A completed record beside a whole zero-outcome
    appraisal supplies a possible distinction between doing and satisfaction.
    No specific activity, motive, failure cause, or personality is inferred.
    Other sources/extra claims and already supplied standards are not ignored.
    """
    text = tuple(n for n in plan.nuclei if set(n.source_fields) & {"memo", "memo_action"})
    appraisals = tuple(n for n in text if _source_self_appraisal(n))
    material_rows = tuple(n for n in text if n not in appraisals)
    if len(appraisals) != 1 or len(material_rows) != 1:
        return None
    material_row = material_rows[0]
    if (material_row.source_fields not in {("memo",), ("memo_action",)}
        or material_row.retention != "required" or len(material_row.source_span_ids) != 1
        or material_row.grounding_kind not in {"explicit", "user_stated_relation"}
        or material_row.allowed_claim_scope not in {"explicit_current_input", "source_bounded_relation"}
        or material_row.semantic_frame.actor != "current_user"
        or set(material_row.source_span_ids) & set(appraisals[0].source_span_ids)
        or any(r.retention == "required" for r in plan.relations
               if {r.from_nucleus_id, r.to_nucleus_id} & {n.nucleus_id for n in text})):
        return None
    pair = (*appraisals, material_row)
    resolver = thread.resolver()
    index = {n.nucleus_id: n for n in plan.nuclei}
    appraisal, material = (final_reception_source_anchor_text(n.nucleus_id, index, resolver)
                           for n in pair)
    proof = _source_self_appraisal_parts(appraisal)
    if (proof is None or len(proof[1]) != 1 or proof[1][0][0] != "appraisal"
        or not _ZERO_OUTCOME.fullmatch(appraisal[slice(*proof[1][0][1:])])):
        return None
    finite = _MATERIAL_PREFIX.sub("", material, count=1)
    # A retained word alone cannot prove a completed record. Check its
    # whole finite form, rather than inferring an action from a field label.
    # Copular/adjectival pasts are records of a state, not completed activity;
    # an ambiguous bare -katta form stays outside this bounded candidate.
    if (not re.fullmatch(r"[^はがも、,。．.!！?？\s「」『』]+(?:た|ました)(?:だけ(?:です)?)?", finite)
        or re.search(r"ない|なかった|ません|たかった|たくな|かもしれ|らしい|なら|たら|もし|という|と言|と思|そうだ|予定|つもり", finite)
        or re.search(r"(?:かった|だった|でした)(?:だけ(?:です)?)?$", finite)
        or pair[1].semantic_frame.modality != "fact"
        or re.search(r"昨日|以前|先週|去年|昨年|明日", appraisal + material)):
        return None
    # Require complete coverage of the original free-text fields, not just
    # whichever claims an upstream finite grammar happened to retain.
    selected_spans = {s for n in pair for s in n.source_span_ids}
    text_spans = {s.span_id for s in thread.original.evidence_spans
                  if s.source_field in {"memo", "memo_action"}}
    if selected_spans != text_spans:
        return None
    control = thread.control.question_control_context
    target = identity("emlis-target", thread.original.envelope.envelope_id,
                      pair[0].nucleus_id, "personal_outcome_standard")
    if ((respect_control or thread.control.capability_snapshot.startswith("Q3_"))
        and target in control.asked_target_refs):
        return None
    evidence = tuple(resolver.qualified_ref(s).evidence.evidence_id
                     for n in pair for s in n.source_span_ids)
    affected = tuple(n.nucleus_id for n in pair)
    decision = EmlisQuestionDecisionV1("ASK", target, _APPRAISAL_STANDARD, evidence,
        "personal_outcome_standard", affected, affected,
        control.asked_target_refs if respect_control else (),
        "performed_material_and_zero_outcome_standard_unconfirmed")
    question = EmlisClarificationV1(
        identity("emlis-question", thread.control.thread_id, target), parent_request_id,
        thread.control.thread_id, thread.original.envelope.envelope_id, decision,
        (f"「{appraisal}」と感じたとき、何かできたらよかったと思うことはありましたか？"
         if thread.control.capability_snapshot in _PAID_Q3 or (
             not respect_control and thread.control.capability_snapshot == "Q3_FREE") else
         f"「{appraisal}」は、やりたかったことには手が届かなかった、ということでしょうか。"
         "違っていたら、その意味を教えてください。"))
    return decision, question


def standalone_feeling_match(memo, memo_action):
    return None if memo_action.strip() else _UNEXPLAINED_FEELING.fullmatch(memo.strip())


def standalone_feeling_witness(normalized, plan):
    match = standalone_feeling_match(str(normalized.get("memo", "")),
        str(normalized.get("memo_action", "")))
    # The generic planner also reads "きつい" as a fact (e.g. a tight
    # fit). Only the complete standalone self report has no stated object.
    if not match:
        from .observation_focus import unanchored_reaction
        return unanchored_reaction(normalized, plan)
    bare = (match['adjective'] in ('きつい', 'きつかった')
            and plan.input_profile.material_quality == "grounded")
    if not bare and plan.input_profile.material_quality != "short_state_sufficient":
        return None
    reactions = tuple(row for row in plan.nuclei if row.source_fields == ("memo",)
                      and row.retention == "required" and row.grounding_kind == "explicit"
                      and row.semantic_frame.actor == "current_user"
                      and (row.kind == "event" and row.semantic_frame.modality == "fact"
                           if bare else row.semantic_frame.modality == "feeling")
                      and len(row.source_span_ids) == 1)
    if len(reactions) != 1:
        return None
    return match, reactions[0]


def _feeling_circumstance_candidate(thread, plan, *, parent_request_id, respect_control):
    if respect_control and thread.answers:
        return None
    original = thread.original
    witness = standalone_feeling_witness(original.normalized_current_input, plan)
    if witness is None:
        return None
    from .observation_setting import feeling_in_context
    match, reaction = witness
    control = thread.control.question_control_context
    target = identity("emlis-target", original.envelope.envelope_id,
                      reaction.nucleus_id, "personal_feeling_circumstance")
    if target in control.asked_target_refs:
        return None
    evidence = thread.resolver().qualified_ref(reaction.source_span_ids[0]).evidence.evidence_id
    affected = (reaction.nucleus_id,)
    decision = EmlisQuestionDecisionV1("ASK", target, PERSONAL_FEELING_CIRCUMSTANCE, (evidence,),
        "personal_feeling_circumstance", affected, affected,
        control.asked_target_refs if respect_control else (), "source_bound_feeling_circumstance_missing")
    question = EmlisClarificationV1(identity("emlis-question", thread.control.thread_id, target),
        parent_request_id, thread.control.thread_id, original.envelope.envelope_id, decision,
        feeling_in_context(match, original.normalized_current_input, feeling_prompt(match)))
    return decision, question


_CONCERN_ANSWER_SELF = r'(?:(?:私|わたし|僕|ぼく|俺|おれ|自分)(?:は|が)[、，,]?)?'
_CONCERN_ANSWER_TERM = r'[^はがも、，,。．.!！?？\s「」『』]{1,48}?'
_CONCERN_ANSWER_WITNESS = re.compile(
    rf'{_CONCERN_ANSWER_SELF}(?:(?P<place>{_CONCERN_ANSWER_TERM})で)?(?P<object>{_CONCERN_ANSWER_TERM})を'
    r'(?P<verb>見かけ|目にし|見)(?:た|ました)')
_CONCERN_ANSWER_CURRENT = re.compile(
    rf'{_CONCERN_ANSWER_SELF}(?:今は[、，,]?)?'
    r'(?P<when>明日|明後日|週末|来週|来月|来年)(?:に|の)?[、，,]?[ \t\u3000]*'
    rf'(?P<subject>{_CONCERN_ANSWER_TERM})が'
    r'(?P<predicate>動く|動かない|運行する|運行しない|走る|走らない|来る|来ない|開く|開かない|'
    r'開ける|開けない|再開する|再開しない|終わる|終わらない|間に合う|間に合わない|'
    r'使える|使えない|通れる|通れない)(?:の)?か[、，,]?'
    r'まだ(?:分からない|わからない)ことが(?:少し)?気(?:がかり|掛かり)(?:です|だ)')
_CONCERN_ANSWER_FOREIGN_OR_NONFACT = re.compile(
    r'[「」『』"“”()（）]|かもしれ|そうだ|らしい|なら|たら|れば|場合|'
    r'によると|いわく|曰く|(?:と|って)(?:聞|読|言|思|感じ)')


def witnessed_concern_answer_clauses(text):
    """Read a firsthand observation and a separate current concern verbatim."""
    first, stop, second = text.partition('。')
    # The source ledger retains the exact separators. Ignore them only after
    # the first complete sentence when matching the second authored clause.
    second = second.lstrip(' \t\u3000\r\n\u2028\u2029')
    if (not stop or not second.endswith('。')
            or not _CONCERN_ANSWER_WITNESS.fullmatch(first)
            or not _CONCERN_ANSWER_CURRENT.fullmatch(second[:-1])):
        return None
    # Case noun ranges do not authorize a reported, imagined or conditional
    # event. In particular, a quoted speaker cannot donate authorship.
    if _CONCERN_ANSWER_FOREIGN_OR_NONFACT.search(text):
        return None
    return first, second[:-1]


def unspecified_concern_focus(original, *, legacy_problem_prompt=False):
    """Find one broad topic in authored text without treating labels as evidence."""
    memo = original.get('memo') or ''
    action = (original.get('memo_action') or '').strip().rstrip('。．.!！').strip()
    clauses = [part.strip() for part in re.split(r'[。．.!！\n]+', memo) if part.strip()]
    if not 1 <= len(clauses) <= 2:
        return None
    for index, clause in enumerate(clauses):
        other = clauses[1 - index] if len(clauses) == 2 else ''
        future = _UNSPECIFIED_FUTURE.fullmatch(clause)
        if (future and (not other or _LINGERING_FEELING.fullmatch(other))
                and (not action or _THINKING_ABOUT_FUTURE.fullmatch(action))):
            return clause, 'future', f'「{future["topic"]}」について、どんなことが不安ですか？'
        problem = _RESOLVED_UNSPECIFIED_PROBLEM.fullmatch(clause)
        if problem and _GENERAL_RELIEF.fullmatch(other):
            if legacy_problem_prompt:
                return clause, 'problem', f'「{problem["topic"]}」のことで、どんな問題が解決したんですか？'
            closing = {'と思う': 'と思いましたか？', 'ようだ': 'ように感じましたか？'}.get(
                problem['tentative'], 'んですか？')
            return clause, 'problem', (
                f'「{problem["topic"]}」のことで、どんな{problem["concern"]}が{problem["state"]}{closing}')
    return None


def _unspecified_concern_candidate(thread, plan, *, parent_request_id, respect_control):
    if respect_control and thread.answers:
        return None
    original = thread.original
    focus = unspecified_concern_focus(original.normalized_current_input)
    # A named setting is not yet the aspect the writer is worried about.
    # Do not ask when another clause or field could already supply that detail.
    fields = original.normalized_current_input
    if (focus is None and (thread.control.capability_snapshot in _PAID_Q3 or not respect_control)
            and not (fields.get('memo_action') or '').strip()):
        setting = _PLUS_UNSPECIFIED_ENVIRONMENT.fullmatch((fields.get('memo') or '').strip())
        if setting:
            focus = (setting[0].rstrip('。．.!！'), 'environment', _setting_question(setting))
    if focus is None:
        return None
    anchor, kind, prompt = focus
    if respect_control and kind == 'problem':
        detail = _RESOLVED_PROBLEM_DETAIL.fullmatch(
            (original.normalized_current_input.get('memo_action') or '').strip().rstrip('。．.'))
        # Keep the legacy target for answers to questions already issued.
        # For new questions the explicit cross-field reference supplies it.
        if (detail and not _UNRESOLVED_PROBLEM_DETAIL.search(detail['detail'])
                and not _CONCERN_ANSWER_FOREIGN_OR_NONFACT.search(detail['detail'])):
            return EmlisQuestionDecisionV1('END', decision_reason='source_bound_problem_detail_already_stated'), None
    resolver = thread.resolver()
    matches = [row for row in plan.nuclei
        if row.source_fields == ('memo',) and row.retention == 'required'
        and row.grounding_kind == 'explicit' and row.semantic_frame.actor == 'current_user'
        and len(row.source_span_ids) == 1
        and resolver.resolve(row.source_span_ids[0]).raw_text.strip().rstrip('。．.!！') == anchor]
    if len(matches) != 1:
        return None
    nucleus, = matches
    control = thread.control.question_control_context
    target = identity('emlis-target', original.envelope.envelope_id, nucleus.nucleus_id,
                      'personal_unspecified_concern', kind)
    if target in control.asked_target_refs:
        return None
    evidence = resolver.qualified_ref(nucleus.source_span_ids[0]).evidence.evidence_id
    affected = (nucleus.nucleus_id,)
    decision = EmlisQuestionDecisionV1('ASK', target, PERSONAL_UNSPECIFIED_CONCERN, (evidence,),
        'personal_unspecified_concern', affected, affected,
        control.asked_target_refs if respect_control else (), 'source_bound_concern_detail_missing')
    return decision, EmlisClarificationV1(identity('emlis-question', thread.control.thread_id, target),
        parent_request_id, thread.control.thread_id, original.envelope.envelope_id, decision, prompt)


def _same_named_feeling(first, second):
    first_stem = _FEELING_ALIASES.get(first['stem'], first['stem'])
    second_stem = _FEELING_ALIASES.get(second['stem'], second['stem'])
    if first_stem == second_stem == '不安':
        past = first['ending'] in {'だった', 'でした', 'になった', 'になりました'}
        return (second['ending'] != 'な') == past
    if first_stem == second_stem == '緊張':
        return first['ending'] in {'した', 'しました'} and second['ending'] == 'した'
    return first_stem == second_stem and first['ending'] == second['ending']


def _states_received_reaction_reason(region, event, reason_text, *, allow_linked=True,
                                     reaction_pattern=_RECEIVED_REACTION):
    """Read an opening reason whose wording binds it to the recorded reaction."""
    reaction = reaction_pattern.fullmatch(region.removeprefix(event))
    if not reaction:
        return False
    sentence_end = re.search(r'[。．.]', reason_text)
    if sentence_end:
        tail = reason_text[sentence_end.end():].lstrip()
        if (re.match(r'(?:と(?:[、，,い言話書答聞]|の)|って|[」』])', tail)
                or _REASON_ATTRIBUTED_ELSEWHERE.match(tail)):
            return False
        reason_text = reason_text[:sentence_end.end()]
    if allow_linked and _LINKED_PERSONAL_REASON.fullmatch(reason_text):
        return True
    reason_pattern = _PLUS_NOMINAL_PERSONAL_REASON if reaction['stem'] in {'不安', '緊張'} else _NAMED_PERSONAL_REASON
    reason = reason_pattern.fullmatch(reason_text)
    return bool(reason and _same_named_feeling(reaction, reason))


_LIMITED_CONSULTATION_WISH = re.compile(
    r'(?:(?:次(?:に[^。!?！？「」『』、，,はが]{1,24}(?:とき|時|際)|回)|今度|明日|来週)[、，,]\s*)?'
    r'(?:自分の|自分が[^。．!?！？「」『』、，,\r\n]{0,28}?[ぁ-ん])?'
    r'(?P<topic>[一-鿿々ァ-ヺー]{2,20})だけ(?:は|を)相談したい(?:です)?')


def _separate_self_understanding_action(thread, plan, focus, before):
    from .natural_reply import initial_plain_action

    fields = thread.original.normalized_current_input
    action = fields['memo_action'].strip().rstrip('。．.')
    action_nuclei = [n for n in plan.nuclei if 'memo_action' in n.source_fields]
    if len(action_nuclei) != 1:
        return False
    nucleus, = action_nuclei
    if nucleus.source_fields != ('memo_action',) or len(nucleus.source_span_ids) != 1:
        return False
    source_span = thread.resolver().resolve(nucleus.source_span_ids[0]).raw_text
    plain = initial_plain_action({'memo_action': fields['memo_action']})
    if plain:
        action_text, parsed = plain
        parts = parsed['target'].split('を', 1)[0].split('の')
        return (source_span == action_text and focus['activity'] not in action_text
                and not any(part in fields['memo'] for part in parts)
                and _source_independent_performed_action(nucleus, plan.relations))

    # A wish to consult only about a subject already named in the earlier
    # insight does not answer a different, explicitly open role or activity.
    wish = _LIMITED_CONSULTATION_WISH.fullmatch(action)
    subject, separator, _ = focus['activity'].partition('を')
    frame = nucleus.semantic_frame
    return bool(source_span == action and wish and separator and subject not in action and '相談' not in focus['activity']
                and wish['topic'] not in focus['activity'] and wish['topic'] + 'を' in before
                and nucleus.grounding_kind == 'explicit' and nucleus.retention == 'required'
                and frame.actor == 'current_user' and frame.modality == 'wish' and frame.time_scope == 'future')


def _self_understanding_candidate(thread, plan, *, parent_request_id, respect_control, allow_independent_action,
                                  allow_earlier_quote):
    original = thread.original
    fields = original.normalized_current_input
    written_fields = tuple(field for field in ('memo', 'memo_action') if fields.get(field, '').strip())
    if not written_fields or (len(written_fields) > 1 and not allow_independent_action):
        return None
    field = written_fields[0]
    source = fields[field]
    # Earlier quoted material can belong to a separate sentence. The open
    # focus itself must still be wholly outside quotes at its source offsets.
    visible = _top_level_text(source)
    if visible is None or (not allow_earlier_quote and visible != source):
        return None
    resolver = thread.resolver()
    candidates = []
    for nucleus in plan.nuclei:
        frame = nucleus.semantic_frame
        if (nucleus.source_fields != (field,) or len(nucleus.source_span_ids) != 1
                or nucleus.grounding_kind != 'explicit' or nucleus.retention != 'required'
                or frame.actor != 'current_user' or frame.polarity != 'negative'):
            continue
        span = resolver.resolve(nucleus.source_span_ids[0])
        match = _OPEN_SELF_UNDERSTANDING.fullmatch(span.raw_text)
        if match is None:
            continue
        # A polite negative can be classified as a factual state of not
        # knowing. The complete source clause still states an open focus.
        polite_open_focus = ((frame.modality == 'fact'
                              or (frame.modality == 'feeling' and thread.control.capability_snapshot in _PAID_Q3))
                             and frame.time_scope in {'current_input', 'present'}
                             and match['uncertainty'].endswith('ません'))
        if frame.modality == 'uncertain' or polite_open_focus:
            candidates.append((nucleus, span, match))
    if len(candidates) != 1:
        return None
    nucleus, span, match = candidates[0]
    before = source[:span.start_index]
    if (visible[span.start_index:span.end_index] != span.raw_text
            or source[span.end_index:].strip('。．.！! \t　\r\n')
            or _source_prefix_opens_report(before)
            or re.search(r'によると|いわく|曰く|(?:友人|家族|相手)の話(?:です|でした)', before)
            or match['activity'] + 'たい' in before):
        return None
    if len(written_fields) > 1 and not _separate_self_understanding_action(thread, plan, match, visible[:span.start_index]):
        return None

    control = thread.control.question_control_context
    target = identity('emlis-target', original.envelope.envelope_id, nucleus.nucleus_id,
                      'personal_self_understanding_focus')
    if target in control.asked_target_refs:
        return None
    evidence = resolver.qualified_ref(span.span_id).evidence.evidence_id
    affected = (nucleus.nucleus_id,)
    decision = EmlisQuestionDecisionV1('ASK', target, PERSONAL_SELF_UNDERSTANDING_FOCUS, (evidence,),
        'personal_self_understanding_focus', affected, affected,
        control.asked_target_refs if respect_control else (), 'explicit_self_understanding_focus_open')
    question = EmlisClarificationV1(identity('emlis-question', thread.control.thread_id, target),
        parent_request_id, thread.control.thread_id, original.envelope.envelope_id, decision,
        f'「{match["focus"]}」について、思い当たる場面があれば聞かせてもらえますか？')
    return decision, question


def _paid_received_by_current_user(nucleus, event):
    if nucleus.semantic_frame.actor != 'current_user':
        return False
    remaining = re.sub(r'^(?:私|わたし|僕|ぼく|俺|おれ|自分)(?:は|が)', '', event)
    return not re.search(r'[はがも]', remaining) or bool(_PLUS_OWNED_RECEIPT.fullmatch(remaining))


def _next_received_reaction(nucleus, event, source, source_spans, source_positions, reactions):
    # A separate sentence can pin the author's reaction to the immediately
    # preceding event by explicitly saying "そのとき" or "その直後".
    if (nucleus.grounding_kind != 'explicit' or nucleus.retention != 'required'
            or len(nucleus.source_span_ids) != 1 or not _PLUS_FACTUAL_RECEIVED.search(event)
            or not _paid_received_by_current_user(nucleus, event)):
        return None
    position = source_positions[nucleus.source_span_ids[0]]
    if position + 1 == len(source_spans):
        return None
    first, following = source_spans[position:position + 2]
    if (first.raw_text != event or following.source_field != first.source_field
            or not re.fullmatch(r'[。．.]\s*', source[first.end_index:following.start_index])
            or not _PLUS_NEXT_RECEIVED_TIME.match(following.raw_text)):
        return None
    bound = tuple(r for r in reactions if r.source_span_ids == (following.span_id,)
                  and r.grounding_kind == 'explicit' and r.retention == 'required'
                  and r.semantic_frame.actor == 'current_user')
    if len(bound) != 1:
        return None
    return first, following, bound


def _open_experience_reason_pattern(feeling):
    return re.compile(
        r"(?:その(?:理由|わけ|決め手)(?:は|が)|(?:なぜ|どうして)"
        rf"(?:なのか|(?P<action>そうした)のか|(?P<feeling>{feeling})のか)(?:は|が)?)[、，,]?[ \t　]*"
        r"(?:(?:私|わたし|自分|僕|ぼく|俺|おれ)(?:でも|にも|には))?(?:まだ|よく|はっきり){0,2}"
        r"(?:分かりません|わかりません|分からない|わからない)(?:です)?"
    )


# The reply repair uses the original, narrower contract. A present-tense
# question does not authorize the repair to rewrite an observation.
_EXPLICIT_OPEN_EXPERIENCE_REASON = _open_experience_reason_pattern('そう感じた')
_QUESTION_OPEN_EXPERIENCE_REASON = _open_experience_reason_pattern('そう感じ[たる]')
_WRITTEN_EXPERIENCE_CAUSE = re.compile(
    r"(?:理由|わけ|決め手)(?:は|が)|(?:から|ので|ため)[、，,]|(?:た|だ|ない)(?:から|ので)|"
    r"(?:おかげ|せい)で|だから|そのため"
)
_REPORTED_OR_HYPOTHETICAL_EXPERIENCE = re.compile(
    r"もし|かもしれ|そうだ|らしい|ならば|によると|いわく|曰く|と(?:言|聞|話)|って(?:言|聞|話)"
)


def _explicit_experience_reason_candidate(thread, plan, *, parent_request_id, respect_control):
    """Ask about a written experience or choice whose author left its reason open."""
    from .cores.analysis.ordinary_choice_evidence import _OTHER_ACTOR, _SELF, _past_forms

    if respect_control and thread.answers:
        return None
    original = thread.original
    fields = original.normalized_current_input
    memo = fields.get('memo', '').strip()
    if not memo or _top_level_text(memo) != memo or _source_prefix_opens_report(memo):
        return None
    resolver = thread.resolver()
    spans = [span for span in map(resolver.resolve, resolver.span_ids) if span.source_field == 'memo']
    if len(spans) < 2:
        return None
    scene, uncertainty = spans[-2:]
    open_reason = _QUESTION_OPEN_EXPERIENCE_REASON.fullmatch(uncertainty.raw_text)
    if (not open_reason
            or any(_QUESTION_OPEN_EXPERIENCE_REASON.fullmatch(span.raw_text) for span in spans[:-1])
            or memo[uncertainty.end_index:].strip('。．.！! \t　\r\n')
            or not re.fullmatch(r'[。．.]\s*', memo[scene.end_index:uncertainty.start_index])
            or not 2 <= len(scene.raw_text) <= 74
            or (respect_control and _OTHER_ACTOR.search(scene.raw_text))
            or _WRITTEN_EXPERIENCE_CAUSE.search(memo[:uncertainty.start_index])
            or _REPORTED_OR_HYPOTHETICAL_EXPERIENCE.search(scene.raw_text)):
        return None
    # The planner may omit a trailing "why I felt that way" from the
    # observation. It still explicitly identifies the missing explanation.
    # The preceding experience itself must always be retained.
    rows = {span.span_id: tuple(row for row in plan.nuclei
                                if row.source_fields == ('memo',) and row.source_span_ids == (span.span_id,)
                                and row.grounding_kind == 'explicit'
                                and (row.retention in {'required', 'should'}
                                     or (span is uncertainty and open_reason['feeling']
                                         and row.retention == 'optional'
                                         and row.allowed_claim_scope == 'explicit_current_input'))
                                and row.semantic_frame.actor == 'current_user')
            for span in (scene, uncertainty)}
    if any(len(matched) != 1 for matched in rows.values()):
        return None
    experienced, = rows[scene.span_id]
    feeling = (experienced.semantic_frame.modality == 'feeling'
               and experienced.kind in {'state', 'reaction', 'self_evaluation'})
    choice = experienced.semantic_frame.modality == 'fact' and _past_forms(scene.raw_text, '')
    if (not (feeling or choice) or (open_reason['action'] and not choice)
            or (open_reason['feeling'] and not feeling)):
        return None
    if open_reason['feeling'] == 'そう感じる':
        # The SELF in "私にも分からない" owns the uncertainty only.
        # Separately prove the feeling's owner, retaining modifiers like
        # 何となく (whose final なく is not a negated feeling).
        frame = experienced.semantic_frame
        predicate = _SELF.sub('', scene.raw_text, count=1)
        predicate = re.sub(r'^(?:何となく|なんとなく|何だか|なんだか)[、，, ]*', '', predicate)
        if (frame.time_scope not in {'current_input', 'present', 'continuing'}
                or (len(spans) > 2 and not _SELF.match(scene.raw_text))
                or 'operator:cause' in frame.attribute_codes or _NONFACT.search(scene.raw_text)
                or not (_UNEXPLAINED_FEELING.fullmatch(predicate)
                        or ('operator:negation' not in frame.attribute_codes
                            and _source_operator_owner_scope_is_bound(scene.raw_text)))):
            return None
    action = fields.get('memo_action', '').strip().rstrip('。．.')
    if action:
        other = tuple(row for row in plan.nuclei if 'memo_action' in row.source_fields)
        if (len(other) != 1 or not _source_independent_performed_action(other[0], plan.relations)
                or resolver.resolve(other[0].source_span_ids[0]).raw_text != action
                or _WRITTEN_EXPERIENCE_CAUSE.search(action)):
            return None
    control = thread.control.question_control_context
    target = identity('emlis-target', original.envelope.envelope_id, experienced.nucleus_id, 'personal_experience_reason')
    if target in control.asked_target_refs:
        return None
    evidence = tuple(resolver.qualified_ref(span.span_id).evidence.evidence_id for span in (scene, uncertainty))
    affected = (experienced.nucleus_id,)
    decision = EmlisQuestionDecisionV1('ASK', target, PERSONAL_EXPERIENCE_REASON, evidence,
        'personal_experience_reason', affected, affected,
        control.asked_target_refs if respect_control else (), 'source_bound_experience_reason_explicitly_open')
    # Keep the author's tense when explicit, including an ongoing feeling.
    trigger = open_reason['feeling'] or ('そう感じた' if feeling else 'そうした')
    return decision, EmlisClarificationV1(identity('emlis-question', thread.control.thread_id, target),
        parent_request_id, thread.control.thread_id, original.envelope.envelope_id, decision,
        f'「{scene.raw_text}」と書かれていますが、{trigger}きっかけに心当たりはありますか？')


# The speaker can report an event and its effect in one sentence, or write
# the reaction on the next line. A quotation alone is never the reaction.
_CONVERSATION_TIME = re.compile(r'その(?:とき|時|直後|瞬間)(?:には|は|に)?[、，,]?')
_QUOTED_WORD_REACTION = re.compile(
    r'その(?:言葉|一言)(?:が|は)[、，,]?(?:まだ|ずっと|今も|少し|なぜか)?'
    r'(?:引っかか|気にな)(?:った|りました|っている|っています)')
_CONVERSATION_REACTION = re.compile(
    rf'(?:{_CONVERSATION_TIME.pattern})?'
    r'(?:(?:私|わたし|僕|ぼく|自分)は[、，,]?)?'
    r'(?P<unexplained>なぜか|なぜだか|なんだか|なんとなく|何となく|どういうわけか)?[、，,]?'
    r'(?:少し|ちょっと|とても|すごく|かなり|まだ|今も)?'
    # A welcome reaction is a question only when the writer marks it as unexplained.
    r'(?:(?P<body>(?:胸|心臓)が(?:どきどき|ドキドキ|ざわざわ|ザワザワ)(?:した|しました))|'
    r'(?(unexplained)(?:(?:ほっと|ホッと|安心)(?:した|しました|している|しています)|'
    r'(?:嬉し|うれし|楽し|懐かし|心が軽)(?:(?:い|かった|くなった)(?:んです|です)?|くなりました))|(?!))|'
    r'(?:不安|心配|複雑)(?:です|だ|でした|だった|になった|になりました)?|'
    r'(?:緊張|もやもや|モヤモヤ|そわそわ|ソワソワ|ざわざわ|困惑|がっかり|動揺)'
    r'(?:する|している|しています|した|しました)|'
    r'(?:すっきりし|スッキリし|気が晴れ|気持ちが晴れ|安心でき|喜べ|割り切れ|納得でき)'
    r'(?:(?:ない|なかった)(?:んです|です)?|ません(?:でした)?)|'
    r'落ち着(?:か(?:ない|なかった)(?:んです|です)?|きません(?:でした)?)|'
    r'戸惑(?:った|いました|っている|っています)|(?:気が重|寂し|さびし|さみし|悲し|つら|辛|怖|こわ|苦し)'
    r'(?:(?:い|かった|くなった)(?:んです|です)?|くなりました)|'
    r'(?:嬉し|うれし|楽し)く(?:ない|なかった|ありません)(?:です)?|'
    r'(?:引っかか|気にな)(?:った|りました|っている|っています))')
_CONVERSATION_EVENT = re.compile(
    r'(?P<lead>[^。．.!！?？「」『』\r\n]{0,44}?)'
    r'(?:「(?P<quote>[^「」『』。！？?\r\n]{1,42})」(?:と|って)(?P<verb>言われ|伝えられ|声をかけられ)|'
    r'(?:誘われ|頼まれ|任され|断られ|褒められ|ほめられ|注意され|指摘され|相談され|'
    r'声をかけられ|声を掛けられ|依頼され|評価され|知らされ|伝えられ|指名され|'
    r'(?P<contact>話し(?:かけ|掛け)られ|呼ばれ|(?:手伝って|助けて|教えて|声をかけて)もらっ|'
    r'を(?:もらっ|受け取っ)|'
    r'(?:連絡|返事|返信|メール|メッセージ|知らせ|手紙|はがき|葉書|便り|通知)が(?:来|届い))))'
    r'(?P<ending>て|た|ました)(?P<link>ときに?|時に?|瞬間|直後|のに|けれども?|けど|が)?[、，,]?')
_REGRETTED_CHOICE = re.compile(
    r'(?P<act>[^。．.!！?？「」『』\r\n]{0,48}?(?:引き受け|断っ|選ん|決め|答え|返事を?し|返信し|即答し|'
    r'参加し|辞退し|欠席し|申し込ん|約束し|伝え|言っ|送っ|やめ|辞め|諦め)(?:てしまっ)?[ただ])'
    r'ことを(?P<degree>今も|少し|とても)?後悔(?:している|しています|してる|した|しました)')
_OPEN_REFLECTION = re.compile(
    r'(?P<act>[^。．.!！?？「」『』\r\n]{0,44}?(?:引き受け|受け|断ら|選ば|決め|答え|返事を?し|返信し|'
    r'参加し|辞退し|送ら|言わ|伝え|やめ|辞め)(?:なければ|なきゃ|なけりゃ)よかった)'
    r'(?:です|と(?:思う|思った|思っています|思いました|思っている))?')
_UNDO_CHOICE = re.compile(
    r'(?P<act>(?:(?:(?!は|が|も|から|ので|なら|たら|ため|仮に|例えば|たとえば)[一-鿿々ァ-ヺーぁ-ん]){1,40}(?:を|に))?'
    r'(?:引き受ける|断る|選ぶ|決める|言う|答える|返事を?する|返信する|参加する|申し込む|約束する|辞める|やめる|送る)'
    r'(?:んじゃ|べきじゃ|べきでは)なかった)(?:です)?')
_SCHEDULE_REFLECTION = re.compile(
    r'(?P<act>(?P<schedule>(?:(?:自分|その日|週末|土曜日?|日曜日?|来週|家族)の)?予定)を'
    r'(?:確認して|確かめて|見て)から[、，,]?(?:返事を?|返信を?)すればよかった)'
    r'(?:です|と(?:思う|思った|思っています|思いました|思っている))?')
_ACCEPTED_CHOICE = re.compile(
    r'(?P<object>(?:今回の|その)?(?:仕事|休日出勤|残業|当番|依頼|頼まれごと|手伝い|係))を引き受けたこと(?:自体)?は'
    r'(?:よかった|良かった)(?:です)?')
_UNCHECKED_SCHEDULE = re.compile(
    r'予定を(?:確認せず|確かめず|見ず|確認しない|確かめない)(?:に|で)?(?:返事|返信|即答)')
_DECISION_WITHOUT_PRIORITY = re.compile(
    r'(?:(?:[一-鿿々ァ-ヺー]{1,16}の){0,2}(?:仕事|休日出勤|残業|当番|依頼|誘い|手伝い|係)を)?'
    r'(?:引き受けた|引き受けました|断った|断りました)')
_CONTRASTED_EVENT = re.compile(
    r'(?P<event>[^。．.!！?？「」『』\r\n]{2,46}?(?:ました|た|だ))'
    r'(?P<link>のに|けれども?|けど|が)[、，,]?(?P<response>.+)')
_UNBOUND_CHOICE_SUBJECT = re.compile(
    r'(?:^|[、，,\sの])(?:[一-鿿々ァ-ヺーA-Za-z]{1,12}|いとこ|おじ|おば|めい|おい|きょうだい|あの子)(?:は|が|も)')
_REQUEST_BOUNDARY = re.compile(
    r'(?:(?:私|わたし|僕|ぼく|自分)は[、，,]?)?'
    r'(?:(?P<scope>仕事|職場|会社|学校|プライベート|私生活)で(?:は)?[、，,]?)?'
    r'(?:(?P<person>同僚|上司|部下|先輩|後輩|友人|友達|家族|先生|人)(?:に|から))?'
    r'(?:(?:急な|追加の|週末の)?(?P<object>仕事|当番|手伝い|残業|休日出勤|進行役|幹事)を)?'
    r'(?P<event>頼まれ|誘われ)(?:ると|たら)[、，,]?(?:なぜか|どうしても|つい|いつも|なかなか|どうも)?'
    r'(?:(?P<decline>断れ(?:ない|ません|ないです|なくなります|なくなってしまう|なくなってしまいます)|断ることができない|'
    r'断り(?:にくい|づらい)(?:です)?)|'
    r'(?P<accept>引き受け(?:てしまう|てしまいます|ちゃう|ちゃいます))|'
    r'(?P<rule>引き受け(?:るものだ|ないといけない|るべきだ))と'
    r'(?P<thought>思う|思っている|思っています|思っていた|思っていました|思った|思いました))')
_DECISION_STATE = (
    r'か(?:どうか)?で?[、，,]?(?:まだ)?(?P<degree>少し|ちょっと)?(?P<state>迷って(?:いる|います|る)|悩んで(?:いる|います|る)|決められ(?:ません|ない|ないです))')
_PENDING_CHOICE = re.compile(
    r'(?:(?:私|わたし|僕|ぼく|自分)(?:は|が)[、，,]?)?'
    r'(?P<choice>(?:[一-鿿々ァ-ヺー]{1,12}の){0,3}(?:[一-鿿々ァ-ヺー]{1,18}|誘い|手伝い)'
    r'(?:を(?:(?:引き受け|続け|やめ|辞め|受け)(?:る|よう)|断る|断ろう|選ぶ|選ぼう)|'
    r'に(?:(?:参加|応募)(?:する|しよう)|行く|行こう|申し込む|申し込もう|出る|出よう)))'
    + _DECISION_STATE)

# Keep a whole self-directed choice, including an addressee, place or time.
# Japanese alternatives can share an object and omit the comma between
# the two ～か clauses. Without punctuation, require a distinct start for
# the next option so e.g. 行くかばん is not parsed as two alternatives.
_DECISION_VERB = (
    r'(?:する|しよう|行く|行こう|来る|来よう|帰る|帰ろう|休む|休もう|歩く|歩こう|買う|買おう|'
    r'会う|会おう|話す|話そう|送る|送ろう|断る|断ろう|書く|書こう|働く|働こう|'
    r'(?:伝え|始め|続け|やめ|辞め|引き受け|受け|変え|出|見)(?:る|よう))')
_OPTION_END = re.compile(_DECISION_VERB + '$')
# A negative ending must negate the same verb. In 連絡するかしないか
# the second option shares the object, but it is not a separate action.
_NEGATED_DECISION = {
    'する': 'しない', '行く': '行かない', '来る': '来ない', '帰る': '帰らない',
    '休む': '休まない', '歩く': '歩かない', '買う': '買わない', '会う': '会わない',
    '話す': '話さない', '送る': '送らない', '断る': '断らない', '書く': '書かない',
    '働く': '働かない', **{stem + 'る': stem + 'ない' for stem in (
        '伝え', '始め', '続け', 'やめ', '辞め', '引き受け', '受け', '変え', '出', '見')},
}
_NEGATIVE_OPTION = '(?:' + '|'.join(_NEGATED_DECISION.values()) + ')'
_UNBOUND_OPTION = re.compile(
    r'は|が|も|ので|から|ため|たら|なら|仮に|例えば|たとえば|という|そうだ|けど|けれど|'
    r'か(?:[一-鿿]|$)|らしい|と言|って言|と聞|の話|どう|どこ|どちら|どっち|どれ|どの|どんな|何|いつ|誰|だれ')
_DECISION_OPTION = r'[一-鿿々ァ-ヺーぁ-んA-Za-z0-9０-９]{0,40}?' + _DECISION_VERB
_OPTION_BOUNDARY = rf'(?:[、，,]\s*|(?=[一-鿿々ァ-ヺーA-Za-z0-9０-９]|(?:{_DECISION_VERB}|{_NEGATIVE_OPTION})か))'
_DECISION_SELF = r'(?:(?:私|わたし|僕|ぼく|自分)(?:は|が)[、，,]?)?'
# First bind the requested object. The request verb allows a noun outside the
# finite task vocabulary, but a bare noun and acceptance alone do not.
_REPLY_TASK = (r'(?:[一-鿿々ァ-ヺー]{1,12}の){0,2}(?:仕事|休日出勤|残業|当番|依頼|誘い|手伝い|係|幹事|進行役|司会|'
               r'確認|作成|作業|担当|受付|準備|棚卸し|発表|説明|出張|打ち合わせ|申し送り|引き継ぎ|片付け|'
               r'[一-鿿々ァ-ヺー]{1,10}(?:作り|づくり|当番|係|担当|作業|対応|作成|確認|整理))')
# Limited noun endings also cover nominalised verbs inside an explicit
# object. No subject marker, conditional or reason can cross this boundary.
_ACTIVITY_NOUN = (r'(?:[一-鿿々ァ-ヺー]{1,16}(?:[らわ][しり]|[みしりいけ])?|'
                  r'[一-鿿々]{1,6}[っちきりみい][一-鿿々]{1,6}(?:わせ|[しりせいけぎ])?)')
_REQUEST_NOUN = (rf'(?:(?:新しい|いつもの|お昼の)?{_REPLY_TASK}|'
                 rf'(?:{_ACTIVITY_NOUN}の){{0,2}}(?=[一-鿿々ァ-ヺー]{{2}}){_ACTIVITY_NOUN})')
_WORK_PERSON = r'(?:上司|同僚|同期|部下|先輩|後輩|上長|部長|課長|店長|主任|チームリーダー)'
_FAMILY_PERSON = r'(?:家族|兄|姉|弟|妹|父|母|両親|祖父母|祖父|祖母|兄弟|姉妹|きょうだい)'
_FRIEND = (r'(?:(?:昔の|以前の|学生時代の|地元の|高校の|大学の|仲の(?:いい|良い))?'
           r'(?:友人|友達|友だち|親友|幼なじみ|幼馴染|仲間|同級生|知人))')
# Keep an explicit occasion distinct from the person making the request.
# 「講習会で受付を頼まれた」does not put the speaker in charge of the entire event.
_REQUEST_OCCASION = (r'(?:(?:今度|今回|次回|来週|来月|週末)の)?'
                     r'[一-鿿々ァ-ヺー]{0,12}(?:会|式|式典|研修|祭|教室|行事|イベント|セミナー|催し)で')
_REQUEST_PERSON = rf'(?:(?:職場の|会社の)?{_WORK_PERSON}|{_FRIEND}|{_FAMILY_PERSON}|先生)'
_REQUEST_FROM = rf'(?:(?P<person>{_REQUEST_PERSON})(?:に|から)[、，,]?[ 　]*)?'
_REQUEST_OBJECT = (rf'(?:(?P<occasion>{_REQUEST_OCCASION})[、，,]?[ 　]*)?'
                   rf'(?P<task>{_REQUEST_NOUN})を(?:頼まれ|依頼され|お願いされ)')
_REQUESTED_TASK = _REQUEST_FROM + _REQUEST_OBJECT
# A decision is not necessarily a reply. Keep an explicitly stated intention
# to take something on separate from having done so or having given an answer.
_REPLY_TIMING = r'(?:その場で|すぐに?|今回は|その日は)[、，,]?'
_CHOICE_PAST = (rf'(?:{_REPLY_TIMING})?(?:引き受ける|断る|引き受けない|手伝う)(?:ことに(?:し|決め)(?:た|ました)|と(?:決めた|決めました|'
                r'答えた|答えました|伝えた|伝えました|(?:返事|返信)(?:を)?(?:した|しました)))')
_REPLY_DECISION = (rf'(?:(?:結局|最終的に)[、，,]?)?(?:(?P<object>{_REPLY_TASK})を)?'
                   rf'(?P<act>(?:{_REPLY_TIMING})?(?:引き受けた|引き受けました|断った|断りました|承諾した|承諾しました)|{_CHOICE_PAST})')
# The date belongs to the request. A separate action need not have been
# chosen on that date. Without punctuation, require the named requester
# immediately after the date so e.g. 昨日の会議 stays part of the task.
_REQUEST_DATE = (r'(?:(?P<request_date>今日|昨日|一昨日|今朝|昨夜|先日|先週|先月|前回)'
                 rf'(?:は[、，,]?|[、，,]|(?=[ 　]*{_REQUEST_PERSON}(?:に|から)))[ 　]*)?')
# The adverb qualifies the incoming request, not how quickly the writer replied.
# Adjacent kanji (e.g. 突然仕事) may already be part of a saved task
# identifier. Require a visible boundary to keep those bindings intact.
_SUDDEN_REQUEST = rf'急に|急きょ|(?:突然|急遽)(?=[、，,]|{_REQUEST_PERSON}(?:に|から))'
_REQUEST_WITH_DATE = (
    _REQUEST_DATE + rf'(?:(?:職場|会社)で[、，,]?(?={_WORK_PERSON}(?:に|から)))?'
    rf'(?:(?P<before_person>{_SUDDEN_REQUEST})[、，,]?)?' + _REQUEST_FROM +
    rf'(?(before_person)|(?:(?P<before_task>{_SUDDEN_REQUEST})[、，,]?)?)' + _REQUEST_OBJECT)
# A contrast connects the incoming request to the writer's actual reply.
# It does not say why they replied that way. Both sides must match in full.
_CONTRAST_LINK = r'(?P<contrast>けれども?|けど|が)[、，,]?[ 　]*'
# A separate response can name the writer again. Keep it inside the
# request branch so an unbound or second person's action cannot match.
_REPLY_OPENING = (_DECISION_SELF + rf'(?:{_REQUEST_WITH_DATE}(?:て[、，,]?|[、，,]|(?:た|ました)(?:[、，,]|[。．.]\s*|{_CONTRAST_LINK}))'
                      rf'(?P<writer>{_DECISION_SELF}))?'
                      r'(?:(?P<weighed>迷った|悩んだ)(?:末に?|けれど|けど)[、，,]?)?')
_REPLIED = re.compile(_REPLY_OPENING + _REPLY_DECISION)
_HELD_ACTION = (r'(?:(?:いったん|一旦|一度)[、，,]?)?(?:返事|回答|返答)(?:を|は)(?:いったん|一旦|一度)?保留(?:した|しました)'
                r'|予定を確認してから返事をしたいと伝え(?:た|ました)')
# An omitted object in "保留した" can be recovered only from a stated
# request. Do not treat a standalone hold as a reply or a rejection.
_REQUEST_HOLD = rf'(?:{_REPLY_TIMING}|(?:いったん|一旦|一度)[、，,]?)?(?:(?:返事|回答|返答)を)?保留(?:した|しました)'
_HELD_REPLY = re.compile(_REPLY_OPENING + rf'(?P<act>{_HELD_ACTION}|(?P<short_hold>{_REQUEST_HOLD}))')
# Keep reported requests distinct from the writer's own wishes. Require the
# actual reply as a separate fact. 「代わって」does not mean the writer agreed.
_COVER_REQUEST = re.compile(
    _DECISION_SELF + _REQUEST_DATE +
    rf'(?P<person>{_WORK_PERSON}|{_FAMILY_PERSON}|{_FRIEND})(?:から|に)[、，,]?'
    rf'(?P<task>{_REQUEST_NOUN})を(?P<wish>代わって(?:(?:ほ|欲)しい|くれないか))と(?P<asked>言われ|頼まれ)'
    r'(?:て[、，,]?|[、，,]|(?:た|ました)[。．.]\s*)'
    rf'(?P<act>{_REQUEST_HOLD}|(?:返事|回答|返答)(?:を|は)(?:いったん|一旦|一度)?保留(?:した|しました)|'
    rf'(?P<decision>(?:{_REPLY_TIMING})?(?:引き受けた|引き受けました|断った|断りました)))')
_EXPECTED_EFFECT = re.compile(
    r'(?P<person>後輩|同僚|部下|先輩|相手)が(?P<effect>(?:断り|言い|話し|休み|相談し|頼み)(?:やすく|づらく|にくく)なる'
    r'(?:かもしれない|かも)?)と(?:思った|考えた)')
_REQUEST_RULE = re.compile(
    r'頼まれ(?:たら|ると)引き受け(?:るもの|るのが当たり前|るべき)(?:だ)?と(?:思っていた|思ってた|考えていた|思った)')
_SUPPORT_REASON = re.compile(
    rf'(?:{_WORK_PERSON}として)?(?P<beneficiary>{_WORK_PERSON}|相手)'
    r'(?:の力になり|の役に立ち|を手伝い|を助け|を支え)(?:たかった|たいと思った|たいと考えた|たい)')
_INTEREST_REASON = re.compile(rf'(?P<subject>{_REQUEST_NOUN})(?:そのもの|自体)?に(?:興味|関心)があった')
_WORK_REASONS = ('仕事だ', '仕事だった', '自分の仕事だ', '自分の仕事だった', '業務だ', '業務だった')
_SETTING_YES = ('はい', 'はい、そうです', 'そうです', '関係していました')
_SETTING_NO = ('いいえ', '関係ありません', '関係ありませんでした', '仕事だからではありません')
_INVITER = rf'(?P<person>{_REQUEST_PERSON})(?:に|から)[、，,]?[ 　]*'
_OUTING = (r'(?:(?:今日|明日|明後日|週末|今週|来週|今月|来月|[月火水木金土日]曜日?)の)?'
           r'(?:食事|ご飯|ごはん|飲み会|遊び|夕飯|ランチ|映画|旅行|お茶|散歩|'
           r'(?:[一-鿿々ァ-ヺー]{1,10})?(?:会|教室|イベント|ライブ|試合))')
_INVITATION_EVENT = _INVITER + rf'(?P<outing>{_OUTING})に誘われ'
_INVITATION = _DECISION_SELF + _INVITATION_EVENT
_INVITATION_LINK = r'(?:て[、，,]?|[、，,]|(?:た|ました)[。．.]\s*)'
_OUTING_OPTION = r'(?:行く|行かない|参加する|参加しない|出席する|出席しない)'
_ATTEND_DECISION = rf'(?:(?:一緒に|ひとりで|一人で)(?:行く|参加する|出席する)|{_OUTING_OPTION})'
_OUTING_REPLY = (rf'(?:断った|断りました|参加を見送った|参加を見送りました|{_HELD_ACTION}|(?:断る|{_ATTEND_DECISION})'
                 r'(?:ことに(?:し|決め)(?:た|ました)|と(?:決めた|決めました|答えた|答えました|伝えた|伝えました|'
                 r'(?:返事|返信)(?:を)?(?:した|しました))))')
# Only a stated choice/answer qualifies. Wanting to go and actually
# attending belong to different times and do not imply a reply.
# Require the whole incoming invitation and the user's actual reply.
# Declining or postponing a reply supplies just as much evidence for
# the outing's name as accepting it. Attendance alone is not a reply.
_NAMED_OUTING = (rf'(?P<named_outing>(?!何|誰|仮定|伝聞)(?:{_ACTIVITY_NOUN}の){{0,2}}[おご]?'
                 rf'(?!何|誰|仮定|伝聞)(?=[一-鿿々ァ-ヺー][一-鿿々ァ-ヺーぁ-ん]){_ACTIVITY_NOUN})')
_INVITATION_START = (_DECISION_SELF + _REQUEST_DATE + _INVITER
                     + rf'(?P<outing>{_OUTING}|{_NAMED_OUTING}|海|山|川)(?:に|へ)誘われ')
_INVITATION_SCENE = _INVITATION_START + _INVITATION_LINK
_OUTING_PAUSE = (
    r'(?:(?:少し)?(?:迷った|悩んだ)(?:末に?|けど|けれど)[、，,]?|(?:少し)?(?:迷って|悩んで)から[、，,]?|'
    r'予定を確認してから[、，,]?|'
    r'(?P<wanted>行きたかった|参加したかった|行きたい気持ちはあった)(?:けど|けれど)[、，,]?(?=断))')
_PASS_OUTING = r'(?:遠慮(?:した|しました)|見送った|見送りました|やめておいた|やめておきました)'
_INVITATION_DECISION = re.compile(
    _INVITATION_START + rf'(?:{_INVITATION_LINK}|(?:た|ました){_CONTRAST_LINK})'
    rf'(?P<reply>(?P<pause>{_OUTING_PAUSE})?(?P<timing>{_REPLY_TIMING})?'
    rf'(?P<act>{_OUTING_REPLY}|{_PASS_OUTING}))')
_INVITATION_PENDING = re.compile(
    _INVITATION_SCENE + r'(?P<reply>(?P<option>行く|参加する|出席する)' + _DECISION_STATE + ')')
# An answer such as 疲れていたから断った describes the choice. It
# is not an unexplained feeling about the incoming invitation.
_EXPLAINED_REPLY = re.compile(
    _CONTRAST_LINK + r'[^、，,。．.!！?？「」『』\r\n]{1,64}(?:から|ので|ために?)[、，,]? *'
    rf'(?:{_REPLY_DECISION}|(?:{_REPLY_TIMING})?(?:{_OUTING_REPLY}|{_PASS_OUTING}))')
# In 急に誘われた and 直前に誘われた the words before に may describe
# how or when the invitation came. They cannot name a place to go to.
_INVITATION_MODIFIER = re.compile(
    r'急|突然|唐突|強引|無理|本当|頻繁|偶然|特別|一緒|内緒|最初|直接|丁寧|連日|一方的|定期的|'
    r'前日|前夜|当日|前の日|昨夜|今夜|今朝|早朝|朝方|夕方|直前|直後|[今来先]週末|[先今来]月|[先今来]週|'
    r'今日|昨日|一昨日|明日|明後日|週末|[月火水木金土日]曜日?')
_NEXT_DAY_PLAN = (
    r'(?:翌朝|次の朝|翌日|次の日|明日)(?:が|は朝が)早(?:い|かった)|'
    r'(?:翌日|次の日|明日)(?:は|も|が)(?:仕事|学校|試験|部活)(?:だ|だった|がある|があった)')
_OUTING_MOTIVE = re.compile(
    r'(?:(?:久しぶりに|また|もっと|ゆっくり|直接|一緒に|少し)?'
    r'(?:(?:友人|友達|家族|同僚|先輩|後輩|みんな|皆|相手)(?:と|に))?'
    r'(?:会い|話し|話をし|話を聞き|行き|参加し|過ごし|仲良くなり|楽しみ|気分転換し)たかった|'
    r'(?:時間|余裕)があった|予定が(?:なかった|空いていた)|'
    r'(?:(?:仕事|学校|練習|部活|勉強|家事)で)?(?:少し|かなり|とても)?疲れ(?:た|てた|ていた)|'
    r'(?:(?:友人|友達|家族)との|別の|先に)?(?:約束|予定|用事)が(?:あった|入っていた)|'
    rf'(?:(?:先に|前から|以前から){_REQUEST_PERSON}と|{_REQUEST_PERSON}と(?:先に|前から|以前から)?)約束を?してい?た|'
    rf'先約が入っていた|{_NEXT_DAY_PLAN}|'
    r'(?:(?:時間|気持ち|体力)に)?余裕がなかった)')
_REST_REASONS = ('疲れてた', '疲れていた', '休みたかった', '一人で休みたかった', 'ゆっくりしたかった',
                 '一人でいたかった', '自分の時間がほしかった', '先約があった', '予定があった')
_CHECK_PLANS = re.compile(r'(?:まず|先に|一度)?(?:自分の)?(?:予定|スケジュール)を(?:確認し|見|確かめ)たかった')
_DECISION_VALUE = re.compile(
    r'((?!今思えば|今になって|振り返ると)[^、。!?？「」はがも\r\n]{1,48})'
    r'(を大切にして(?:る|います)|を優先して(?:る|います)|を守りたい(?:です)?)')
_DECISION_BOUNDARY = re.compile(
    r'(?P<condition>(?:(?:(?:先約|予定|別の予定|用事|時間|余裕|締め切り|締切)が(?:ある|ない)|'
    r'(?:自分|私)の担当(?:の)?|(?:家族|友人)との約束がある|疲れて(?:いる|いない)|'
    r'(?:(?:翌日|次の日)が|明日(?:も|が))(?:仕事|休み)の)(?:とき|時|場合))(?:は|なら)|'
    r'(?:先約|予定|別の予定|用事|時間|(?:(?:時間|気持ち|体力)に)?余裕)が(?:あれば|なければ|あったら|なかったら)|'
    r'(?P<available>予定が(?:空|あ)いて(?:いたら|いれば|いるときは))|'
    r'(?:翌日|次の日|明日)が(?:仕事|休み)(?:なら|だったら)|'
    r'(?P<overlap>(?:(?:家族|親|友人|友達|子ども)との)?(?:約束|用事|予定|先約|仕事)(?:と|が)'
    r'(?:重なったら|重なるときは|重なっていたら|かぶったら))|'
    r'(?P<busy>(?:仕事|学校|部活|勉強)が(?:忙しくなったら|忙しいときは))|'
    r'(?P<daily_condition>雨の日|晴れの日|仕事の日|休みの日|休日|平日)(?:は|なら)|'
    rf'(?P<request_condition>(?P<requester>{_WORK_PERSON}|別の人|ほかの人|他の人)(?:からの(?:依頼|頼み|お願い|頼まれごと)(?:なら|だったら)|'
    r'なら|だったら|(?:に|から)(?:頼まれ|依頼され)(?:たら|た(?:とき|時)は))))[、，,]?'
    rf'(?P<act>断ります|断る|引き受けます|引き受ける|返事を保留します|返事を保留する|{_OUTING_OPTION}|'
    r'行きます|行きません|参加します|参加しません|出席します|出席しません|'
    r'(?P<postpone>(?:延期|先送り)(?:する|します))|'
    r'(?P<daily_act>(?:家|自宅|外|公園)で(?:運動|体操|散歩|ストレッチ)を?(?:する|します)|'
    r'(?:早く|早めに|ゆっくり)?(?:寝る|寝ます|休む|休みます|走る|走ります|歩く|歩きます))|'
    r'(?P<schedule>(?:まず|先に|最初に|ひとまず|一度)?(?:自分の)?(?:予定|スケジュール)を'
    r'(?:確認(?:する|します)|確かめ(?:る|ます)|見(?:る|ます)|'
    r'(?:確認し|確かめ|見)てから(?:決め(?:る|ます)|返事を?(?:する|します)))))')


_REST_BEFORE_PLANS = re.compile(
    r'(?:(?:翌朝|次の朝|翌日|次の日|明日)(?:の朝)?(?:が早かった|は早起きする予定だった|は朝が早かった)|'
    r'(?:翌朝|翌日|次の日|明日)(?:は|の朝は)(?:仕事|学校|部活|予定|用事)が早かった)(?:ので|から)[、，,]?'
    r'(?:早めに|早く|少しでも早く)?(?:休み|寝|眠り)たかった')


def authored_decision_reason(text):
    """Only an explicit reason. Preserve an expectation as an expectation."""
    clause = text.strip().rstrip('。．.')
    if clause.endswith(('からです', 'から')):
        reason = re.sub(r'から(?:です)?$', '', clause)
        if _REST_BEFORE_PLANS.fullmatch(reason) or re.fullmatch(_NEXT_DAY_PLAN, reason):
            return reason
    # A stated present wish can explain the choice. Keep its tense and
    # require the causal link, rather than treating an isolated wish as one.
    if (wish := re.fullmatch(r'(.{1,48}たい)から(?:です)?', clause)) and _SUPPORT_REASON.fullmatch(wish[1]):
        return wish[1]
    match = re.fullmatch(r'([^。．.！？!?「」『』、，,\r\n]{1,82}(?:た|だ|ない))(から|ので|ため)(?:です|でした)?', clause)
    if match and (_EXPECTED_EFFECT.fullmatch(match[1]) or _REQUEST_RULE.fullmatch(match[1])):
        return match[1]
    if (not match or (match[1].endswith('だ') and match[2] != 'から')
            or re.search(r'今(?:思|考|にな|は|なら)|後(?:で|から|になって)|あとから|振り返|思い返|先ほど|違う|違います|'
                         r'勘違い|かもしれ|ような気|だろう|らしい|と聞|と言|そうです|ならば|たら|わから|分から', clause)):
        return None
    return match[1]


def next_day_outing_reason(event, text):
    """A next-day commitment explicitly explains the writer's original reply."""
    if not text.startswith('翌日') or not (
            _INVITATION_DECISION.fullmatch(event[0]) or event[0].endswith('の誘いを断った')):
        return False
    reason = authored_decision_reason(text)
    return bool(reason and (_OUTING_MOTIVE.fullmatch(reason) or _REST_BEFORE_PLANS.fullmatch(reason)))


def _plain_invitation_reply(reply):
    return (reply.replace('断りました', '断った').replace('見送りました', '見送った')
            .replace('やめておきました', 'やめておいた')
            .replace('しました', 'した').replace('ました', 'た')
            .replace('返事は', '返事を').replace('回答は', '回答を').replace('返答は', '返答を'))


def _keep_invitation_scene(outing):
    # "急に誘われて、行くことにした" already keeps the scene and can
    # be bound to a saved first question. Avoid "急の誘い" on a decline.
    return (outing['named_outing'] and _INVITATION_MODIFIER.fullmatch(outing['outing'])
            and not re.match(_ATTEND_DECISION, outing['act']))


def outing_choice(outing):
    """The action that the writer chose, distinct from being invited."""
    act = _plain_invitation_reply(outing['act'])
    timing = (outing['pause'] or '') + (outing['timing'] or '')
    if outing['request_date']:
        return f"{outing['request_date']}、{outing['person']}から{outing['outing']}に誘われて、{timing}{act}"
    if _keep_invitation_scene(outing) or outing['pause'] or re.fullmatch(_PASS_OUTING, outing['act']):
        return f"{outing['person']}から{outing['outing']}に誘われて、{timing}{act}"
    if act.startswith(('断る', '断った')):
        return f"{outing['outing']}の誘いを{timing}{act}"
    if act == '参加を見送った':
        return f"{outing['outing']}への参加を{timing}見送った"
    if re.fullmatch(_HELD_ACTION, act):
        if outing['named_outing']:
            return f"{outing['outing']}に誘われて、{timing}{act}"
        return timing + act
    if timing or outing['named_outing']:
        return f"{outing['outing']}に誘われて、{timing}{act}"
    return f"{outing['outing']}に{act}"


def pending_invitation(memo, action):
    """A concrete invitation supplies the object of an undecided 行くか迷っている."""
    memo = memo.strip().rstrip('。．.！!')
    action = action.strip().rstrip('。．.')
    found = _INVITATION_PENDING.fullmatch(memo + ('。' + action if action else ''))
    if not found or (action and action != found['reply']):
        return None
    scene = (f"{found['person']}から{found['outing']}に誘われて、"
             if _INVITATION_MODIFIER.fullmatch(found['outing']) else f"{found['outing']}に")
    option = f"{scene}{found['option']}かどうか"
    state = found['state']
    if state.startswith('迷'):
        state = '迷っている'
    elif state.startswith('悩'):
        state = '悩んでいる'
    else:
        state = '決められない'
    return (f"{option}、{'まだ' if 'まだ' in found['reply'] else ''}{found['degree'] or ''}{state}",
            f'{option}を考えるとき、何が気になっていますか？')


# Standalone decisions have their own tense. Retain the whole time phrase
# and either the chosen action or its negative. Free text before the verb
# could supply the reason, a different actor or a condition, so bind it as
# a topic, place, companion or date rather than stripping it.
_DAILY_DATE = (r'(?:(?:今日|明日|明後日|昨日|週末|[月火水木金土日]曜日)(?:の(?:朝|昼|夕方|夜|午前|午後|昼休み))?|'
               r'今夜|今朝|今度|今回|平日|休日|毎日|毎朝|毎晩|[春夏冬]休み|連休|年末年始|'
               r'(?:今|来|昨|再来)?(?:年度|学期)(?:末|初め)?|(?:年|月|週)(?:末|初め)|年始|'
               r'(?:今度|次|今月|来月|今年|来年)の(?:連休|休み|休日|祝日|週末|休暇|[春夏冬]休み)|'
               r'(?:(?:今|来|昨|再来)年の|今|来|昨)?[春夏秋冬]|'
               r'(?:今|来|先|再来)(?:週|月|年)|[月火水木金土日]曜日?|朝|昼|夕方|夜|午後|午前|昼休み|仕事の後|仕事帰り|学校帰り|帰り)')
_DAILY_ACTIVITY = (r'(?:[一-鿿々ァ-ヺー]{1,12}(?:と)?の){0,2}'
                   r'(?:旅行|外出|集まり|勉強会|食事会|飲み会|読書会|練習|買い物|予定|約束|'
                   r'誘い|仕事|習い事|散歩|運動|ジョギング|ランニング|部活|イベント|ライブ|試合|大会|'
                   r'勉強|残業|読書|趣味|料理|映画|習慣|連絡|休み|お出かけ|お誘い)')
# An unfamiliar activity is still identifiable when the writer marks
# it as the object of a decision. Do not consume a subject, reason or
# conditional in the slot for the activity.
_NAMED_ACTIVITY = (rf'(?:{_ACTIVITY_NOUN}の){{0,2}}{_ACTIVITY_NOUN}'
                   r'(?=を(?:始め|続け|再開|やめ|辞め|休|見送|やってみ|試してみ|習|学|勉強|練習|つけ|書|記録)|'
                   r'には?(?:出る|出ない|参加|出席|応募|申し?込|入る|入ろう|入らない)|は欠席)')
# A dated plan does not assert that it has already started or that
# the writer was the one who decided. Ask what led to it in their words.
_PLANNED_ACTIVITY = re.compile(
    _DECISION_SELF +
    rf'(?P<start>明日|明後日|今週末|来週末|来週|来月|来年|来年度|来学期|再来週|再来月|来[春夏秋冬])から[、，,]?'
    rf'(?P<subject>{_NAMED_ACTIVITY})を(?:(?P<stem>始め|再開し|習い)ます|(?P<verb>始める|再開する|習う)予定(?:です|だ)?)')
_PLAN_EVENT = re.compile(rf'(?:{_DAILY_DATE}|今週末|来週末)から{_NAMED_ACTIVITY}を(?:始める|再開する|習う)(?:予定でいる)?')
_DAILY_PLACE = (r'(?:家|自宅|実家|部屋|外|職場|'
                r'[一-鿿々ァ-ヺー]{0,8}(?:館|公園|駅|教室|病院|会社|学校|劇場|会場))')
_CHOSEN_DAILY = re.compile(
    _DECISION_SELF + r'(?P<choice>'
    rf'(?:{_DAILY_DATE}(?:から|まで|に|は|で(?=[^。！？]{{1,48}}を(?:やめ|辞め)))?[、，,]?){{0,2}}'
    r'(?:(?:久々に|久しぶりに|再び|また)[、，,]?)?'
    rf'(?:(?P<activity>{_DAILY_ACTIVITY}|{_NAMED_ACTIVITY})(?:は|を|には?|も)?[、，,]?)?'
    rf'(?:(?:一人|ひとり|家族|友達|友人|みんな|{_DAILY_PLACE})(?:で|と|には?|へは?|まで)|'
    r'(?:自転車|電車|バス|車|徒歩)で(?:通勤|通学)|'
    r'ゆっくり|のんびり|少し|早めに|早く|しばらく|運動|散歩|勉強|練習|料理|読書|参加|出席|欠席|記録|連絡|見に|観に){0,3}'
    r'(?P<verb>過ごす|見送る|走る|寝る|起きる|行く|帰る|休む|歩く|する|やめる|辞める|続ける|始める|寄る|寄らない|出る|出ない|'
    r'行かない|しない|休まない|出かける|出かけない|会う|会わない|話す|話さない|やってみる|試してみる|再開する|再開しない|'
    r'応募する|応募しない|申し?込む|申し?込まない|習う|学ぶ|入る|入らない|帰らない|つける|つけない|書く|書かない|'
    r'(?P<volition>過ごそう|見送ろう|走ろう|寝よう|起きよう|行こう|帰ろう|休もう|歩こう|寄ろう|'
    r'しよう|やめよう|続けよう|始めよう|出かけよう|会おう|話そう|やってみよう|試してみよう|再開しよう|応募しよう|申し?込もう|習おう|学ぼう|入ろう|つけよう|書こう)))'
    r'(?P<ending>(?(volition)と決め|(?:ことに(?:し|決め)|と決め)))(?:た|ました)')


def daily_decision(text):
    selected = _CHOSEN_DAILY.fullmatch(text)
    if (not selected or selected['choice'] == selected['verb']
            or (selected['verb'].startswith(('再開', '習', '学')) and not selected['activity'])
            or (selected['verb'].startswith(('書', 'つけ')) and (not selected['activity']
                or not selected['choice'].removesuffix(selected['verb']).endswith('を')))
            or (selected['verb'].startswith(('応募', '申', '入')) and (not selected['activity']
                or not selected['choice'].removesuffix(selected['verb']).endswith(('に', 'には'))))
            or re.search(r'何|誰|仮定|伝聞', selected['choice'])):
        return None
    return selected


# A stated choice of routine leaves its reason open. A report of a walk,
# an intention, or a relative's plan cannot supply this first-person choice.
_DURATION = r'(?:(?:[1-9１-９][0-9０-９]?|[一二三四五六七八九十]{1,3})(?:分(?:間)?|時間)|半時間)(?:ずつ|だけ|ほど|くらい)?'
_FOR_HOW_LONG = rf'(?:{_DURATION}[、，,]?)?'


def _timed_action(noun, verb):
    # A duration may precede the object or its verb. Keep clock minutes
    # in the time prefix separate from the length of the activity.
    return rf'(?:{_FOR_HOW_LONG}{noun}|{noun}{_DURATION}){verb}'


_PATH = (r'(?:(?:一|二|1|2|１|２)駅(?:分|手前で降りて)|(?:近所|家の周り|会社の周り|職場の周り|'
         r'公園|川沿い|遊歩道|いつもの道)を|(?:自宅|家|駅|会社|学校|職場)まで)')
_WALK = _timed_action(_PATH, r'(?:少し|ゆっくり)?(?:歩く|走る|散歩を?する|ジョギングを?する)')
_MOVEMENT = _timed_action(r'(?:少し|軽く|軽い)?(?:運動|(?:ラジオ)?体操|ストレッチ|ヨガ|散歩|ジョギング|ランニング)を?', 'する')
_EXERCISE = rf'(?:{_WALK}|(?:(?:家|自宅|部屋|公園|外|近所|ジム)で)?{_MOVEMENT})'
_EVENING = (r'(?:(?:(?:スマホ|スマートフォン|携帯|携帯電話)を(?:見|触ら|使わ)|'
            r'(?:テレビ|動画|メール|仕事のメール|SNS)を見|(?:パソコン|メール|仕事のメール|SNS)を開か)'
            r'(?:ない|ずに(?:早く|早めに)?寝る)|'
            r'(?:(?:スマホ|スマートフォン|携帯|携帯電話)を(?:見る|触る|使う)|'
            r'(?:テレビ|動画|メール|仕事のメール|SNS)を見る)のを(?:やめる|控える)|'
            r'(?:本|小説|漫画)を読む|日記を書く|読書をする|音楽を聴く)')
_TRANSPORT = r'(?:自転車|バス|電車|地下鉄|車|徒歩)'
_COMMUTE_METHOD = rf'(?:{_TRANSPORT}で|歩いて)'
_WORKPLACE = r'(?:会社|職場|勤務先)(?:に|へ|まで)は?'
_COMMUTE = (rf'(?:(?:{_COMMUTE_METHOD}{_WORKPLACE}|{_WORKPLACE}{_COMMUTE_METHOD})(?:通う|行く|いく)|'
            rf'{_COMMUTE_METHOD}通勤する|通勤[はを]{_TRANSPORT}にする|{_TRANSPORT}通勤にする)')
_MEAL = (r'(?:(?:平日の)?(?:お昼|昼食|昼ご飯|昼ごはん)(?:には?|は)[、，,]?)?'
         r'(?:(?:自分で)?お?弁当を作る|(?:会社に|職場に)?お?弁当を(?:持参する|持って(?:い|行)く)|'
         r'お?弁当にする|自炊する|(?:昼食|昼ごはん|昼ご飯)を(?:家で|自分で)?作る)')
# Distinguish an explicit choice of when to study from finishing a
# lesson. Keep the duration in the question wherever the writer put it.
_LANGUAGE = r'(?!何)[一-鿿々ァ-ヺー]{1,8}語'
_STUDY_SUBJECT = rf'(?:{_LANGUAGE}|英会話|数学|算数|物理|化学|歴史|漢字|簿記|プログラミング|資格|試験|受験|授業|講義|学校の授業|教科書|今日の授業|(?:英)?単語)'
_STUDY_MODIFIER = rf'(?:(?:毎朝|毎晩|毎日|朝に|夜に)?{_DURATION}[、，,]?|毎朝|毎晩|毎日)'
_STUDY = (rf'(?:{_DURATION}[、，,]?)?(?:'
          rf'{_STUDY_SUBJECT}を{_STUDY_MODIFIER}?(?:(?:勉強|学習|練習|予習|復習|暗記)する|覚える|学ぶ)|'
          rf'(?:(?:{_STUDY_SUBJECT}の)?(?:勉強|学習|予習|復習)|{_STUDY_SUBJECT}の練習|試験勉強)を?{_STUDY_MODIFIER}?する|'
          rf'(?:{_STUDY_SUBJECT}の問題|過去問)を{_STUDY_MODIFIER}?解く)')
# Time, duration and the object of practice are independent. Require an
# explicit decision, keeping the whole choice for the first question.
_CLOCK = (r'(?<![0-9０-９])(?:(?:朝|昼|夜|夕方|午前|午後)の?)?'
          r'(?:[01０１]?[0-9０-９]|[2２][0-3０-３]|十[一二]?|[一二三四五六七八九])時(?!間)'
          r'(?:半|[0-5０-５]?[0-9０-９]分)?(?:ごろ|頃)?')
_ROUTINE_WEEKDAYS = r'(?:毎週)?(?:[月火水木金土日](?:曜日?)?[と・]){0,2}[月火水木金土日]曜日?'
_ROUTINE_DAY = (rf'(?:{_DAILY_DATE}|午前中|(?:{_ROUTINE_WEEKDAYS}|平日|休みの日|休日|週末)'
                r'(?:の(?:朝|昼|夕方|夜|晩|午前中?|午後|昼休み))?)')
# An exact time and a point in a daily routine can describe the same
# choice. Allow at most one of each and retain the writer's order.
_CLOCK_PHRASE = rf'{_CLOCK}(?:から|には?|は)?[、，,]?'
_DAILY_ANCHOR = (r'(?:帰宅後|仕事のあと|会社帰り|お?風呂(?:上がり|あがり)|通勤(?:のとき|の時|中|前)|'
                 r'登校前|出勤前|寝る前|就寝前|始業前|放課後|(?:歌を)?歌う前|(?:合唱|歌唱|演奏)の前|'
                 r'(?:仕事|授業|部活)が終わった(?:後|あと)|'
                 r'(?:学校|仕事)から帰った(?:後|あと)|お?風呂に入る前|お?風呂に入った(?:後|あと)|'
                 r'(?:朝ごはん|晩ごはん|朝食|昼食|夕食|食事|お?風呂|入浴|授業|講義|試験)の?(?:前|後|あと))')
_RELATIVE_TIME = rf'(?:帰宅してから|{_DAILY_ANCHOR}(?:には?|は)?)[、，,]?'
_ROUTINE_TIME = (rf'(?:{_CLOCK_PHRASE}(?:{_RELATIVE_TIME})?|{_RELATIVE_TIME}(?:{_CLOCK_PHRASE})?|'
                 rf'(?:{_DAILY_ANCHOR}|{_ROUTINE_WEEKDAYS})の{_CLOCK_PHRASE})?')
_PRACTICE_MODIFIER = r'(?:新しい|難しい|短い|長い|好きな|得意な|苦手な|お気に入りの|いつもの|次の|前回の|今度の)'
# Keep the full object, including the skill being practised. Only noun
# phrases join with の here. Do not consume an actor, reason or quotation.
_PRACTICE_NOUN = (rf'(?!何|誰|仮定|伝聞)(?:{_ACTIVITY_NOUN}|[一-鿿々]{{1,10}}[きぎちじびえげれめせ]|'
                  r'[一-鿿々]{1,6}(?:[ぁ-ん]{1,2}方|[きしか]?さ)|'
                  r'[一-鿿々]{1,5}[けせりみしきちげれ][一-鿿々]{1,5}[えけめりいみし])')
_SKILL_CONTEXT = (rf'{_PRACTICE_NOUN}(?:を(?:吹く|弾く|演奏する|歌う|踊る|読む|話す|書く|描く|投げる|打つ|振る|蹴る)|'
                  r'で(?:泳ぐ|走る|歌う|踊る|話す))(?:とき|時)の')
_HAND_PART = r'(?:(?:電子ピアノ|ピアノ|キーボード|ギター|バイオリン|エレクトーン)[での])?([左右]手)(?:の(?:パート|動き|部分))?(?:だけ|のみ)'
_PRACTICE_OBJECT = (rf'(?:{_HAND_PART}|声を出す(?=練習)|(?:{_SKILL_CONTEXT})?{_PRACTICE_MODIFIER}?'
                    rf'(?:{_PRACTICE_NOUN}の){{0,2}}{_PRACTICE_NOUN})')
_PRACTICE = _timed_action(_PRACTICE_OBJECT + 'を', '練習する') + '|' + _timed_action(_PRACTICE_OBJECT + 'の?練習を?', 'する')
_MATERIAL_SUBJECT = (rf'(?:{_STUDY_SUBJECT}|日本史|世界史|地理|公民|政治経済|現代文|古文|漢文|国語|理科|'
                     r'社会|生物|地学|情報|経済学|心理学|統計学|法律|法学|資格試験|研修|セミナー|講座)')
_MATERIAL = (rf'(?:{_MATERIAL_SUBJECT}(?:の(?:授業|講義|講座))?の)?'
             r'(?:教材|教科書|参考書|テキスト|資料|プリント|単語帳|問題集)')
# A named place and its proximity are part of the decision, not a reason
# or a time of day. Keep both without accepting an arbitrary preceding clause.
_PLACE_MODIFIER = (r'(?:(?:(?:家|自宅|駅|学校|大学|職場|勤務先|会社)の)?(?:近く|近所|そば)(?:の|にある)|'
                   r'(?:地元|最寄り|駅前|学校|大学|職場|会社|勤務先|病院|いつも|お気に入り)の)')
_READING_PLACE = (rf'(?:(?:電車|バス|地下鉄|新幹線)(?:の中|の車内)|車内|家|自宅|'
                  rf'{_PLACE_MODIFIER}?(?:(?:市立|県立|区立)?図書館|図書室|自習室|教室|カフェ|喫茶店|'
                  r'ロビー|ラウンジ|待合室|食堂|休憩室))で[、，,]?')
_PRACTICE_PLACE = rf'{_PLACE_MODIFIER}?(?:公園|体育館|グラウンド|校庭|練習場|練習室|スタジオ|自宅|家)で[、，,]?'
_READ_AGAIN = r'(?:もう(?:一|1|１)(?:度|回)|再度)'
_READ_ALOUD = r'(?:声[にを]出して)'
_READING = (rf'(?:{_READING_PLACE})?(?P<reading_duration>{_DURATION}(?:に|は)?[、，,]?)?(?P<material>{_MATERIAL})を'
            rf'(?(reading_duration)|{_FOR_HOW_LONG})(?P<read_verb>{_READ_AGAIN}?{_READ_ALOUD}?読む|音読する|読み返す|読み直す)')
_WAKE_TIME = rf'{_CLOCK}には?'
_ROUTINE = re.compile(
    _DECISION_SELF + r'(?P<choice>'
    rf'(?:{_ROUTINE_DAY}(?:からは?|には?|は|の(?={_DAILY_ANCHOR}))?[、，,]?){{0,2}}'
    rf'(?:(?P<wake>{_WAKE_TIME}(?:起きる|起床する)|早起きする)|{_ROUTINE_TIME}'
    rf'(?:(?P<exercise>{_EXERCISE})|(?P<evening>{_FOR_HOW_LONG}{_EVENING})|'
    rf'(?P<journal>{_FOR_HOW_LONG}日記を(?:つける|付ける))|'
    rf'(?P<commute>{_COMMUTE})|(?P<meal>{_MEAL})|'
    rf'(?P<study>(?:(?:学校に行く前|仕事に行く前|授業の前|授業の後|始業前|寝る前|放課後)(?:に|は)?[、，,]?)?{_STUDY})|'
    rf'(?:{_PRACTICE_PLACE})?(?P<practice>{_PRACTICE})|(?:(?:(?<=[前後])|(?<=あと))の(?={_DURATION}))?(?P<reading>{_READING}))))'
    r'(?P<ending>ことに(?:し|決め)|(?:と|って)決め)(?:た(?:よ|んだ|んです)?|ました)')
_MOVEMENT_REASON = re.compile(
    r'(?:(?:少し|もっと|毎日|また)?(?:体|身体)を(?:動かし|ほぐし)|運動不足を解消し|気分転換し|'
    r'(?:歩く|運動する)習慣をつけ|運動を続け)た(?:い|かった)|運動不足(?:だ|だった|が気にな(?:る|った))')
_EVENING_REASON = re.compile(
    r'(?:(?:ゆっくり|ぐっすり|よく|早く|早めに)?(?:眠り|休み|寝)|気持ちを落ち着け|'
    r'自分の時間を(?:作り|持ち)|睡眠時間を確保し|睡眠の質を上げ)た(?:い|かった)')
_COMMUTE_REASON = re.compile(
    r'(?:(?:通勤中|通勤のとき|通勤時間)(?:に|にも)?(?:少し)?(?:体|身体)を動かし|'
    r'(?:交通費|電車代|バス代)を節約し|通勤時間を短くし|満員電車を避け|運動不足を解消し|(?:少し)?体を動かし)た(?:い|かった)')
_MEAL_REASON = re.compile(
    r'(?:(?:(?:昼食代|お昼代|食費|お金)を)?節約し|外食を減らし|料理に慣れ|'
    r'好きなものを食べ|野菜を(?:もっと|多く)?食べ|栄養のバランスを考え)た(?:い|かった)')


_STUDY_REASON = re.compile(
    rf'(?:(?:{_LANGUAGE}|英会話)を(?:話せるようになり|読めるようになり|身につけ)|'
    r'(?:単語|英単語|漢字|習ったこと|授業の内容)を(?:忘れないようにし|覚え)|'
    r'(?:試験|検定|テスト|入試)に(?:受かり|合格し|備え)|資格を取り|成績を上げ|'
    r'(?:勉強|復習)の習慣をつけ|毎日続け|(?:勉強|復習)(?:する|の)時間を(?:確保し|作り))た(?:い|かった)')


_PRACTICE_REASON = re.compile(
    r'(?:(?:もっと)?(?:上達し|上手になり|練習の時間を(?:確保し|作り)|練習を習慣にし|'
    r'(?:毎日)?(?:少しずつ)?続け|(?:発表会|試合|大会|本番)に備え)|'
    r'(?:上手に|もっと上手に|自然に|楽に|スムーズに)?(?:弾ける|吹ける|歌える|話せる|できる)ようになり)た(?:い|かった)')
_READING_REASON = re.compile(
    rf'(?:{_STUDY_REASON.pattern}|(?:予習し|復習し|授業についていき|勉強に集中し|'
    r'(?:集中して|落ち着いて|静かな場所で)(?:読み|勉強し)|'
    r'(?:授業|講義|研修|教材)の内容を(?:理解し|復習し|忘れないようにし))た(?:い|かった))')
_STUDY_TIME = (rf'(?:{_CLOCK}|朝|昼|夜|夕方|午前中?|午後|翌朝|次の日の朝|お?昼休み|放課後|帰宅後|出勤前|寝る前|'
               r'(?:朝食|昼食|夕食|夕飯|仕事)の?(?:後|あと)|週末|休日|通勤中)')


class _RoutineTopic(NamedTuple):
    reason: re.Pattern
    purpose: str
    condition: str
    action: str
    focus: str
    third: str


_WEATHER_WORD = r'(?:雨|雪|晴れ|大雨|台風)'
_WEATHER = rf'{_WEATHER_WORD}(?:の(?:日|とき)|(?=なら))|(?:雨|雪)が(?:降る日|降ったら|降っているとき|降るとき)'
_BUSY = r'(?:朝に?[、，,]?|朝の)?(?:時間がない|時間がなかった|疲れている|忙しい|寝坊した)(?:日|とき)'
_LATE_RETURN = r'(?:帰宅|帰り)が(?:遅い|遅かった|遅くなる|遅くなった)(?:日|とき)'
_DAY = r'休日|休みの日|平日|週末'
_SCHEDULE_CONDITION = (rf'{_BUSY}|{_DAY}|(?:残業|部活|予定|用事)がある(?:日|とき)|(?:仕事|学校|部活)が忙しい(?:日|とき)|'
                       r'(?:朝|夜|昼休み)に?時間が(?:ない|取れない)(?:日|とき)|'
                       r'(?:(?:帰宅|帰り)が(?:遅い|遅くなる|遅くなった)|(?:仕事|授業|部活)が長引いた|残業になった)(?:日|とき)')
_SCHEDULE_ANSWER = rf'{_STUDY_TIME}(?:です|にします)?|(?:その日は)?(?:休む|休みます)'
_SCHEDULE_TOPICS = ('study', 'practice', 'reading')
_ROUTINE_TOPICS = {
    'wake': _RoutineTopic(
        re.compile(r'(?:(?:朝|出勤前|登校前)に(?:時間の)?余裕を持ち|朝の時間を(?:確保し|作り)|'
                   r'早起きを習慣にし|生活リズムを整え|朝ごはんを(?:ゆっくり)?食べ)た(?:い|かった)'),
        '早起き|生活リズム改善', rf'{_DAY}|(?:前の晩|前日)に?{_LATE_RETURN}|(?:前の晩|前日)に?夜更かしした(?:日|とき)',
        rf'{_WAKE_TIME}(?:起きる|起きます|起床する|起床します)|{_CLOCK}(?:です|にします)?',
        '起きる時刻', '何時に起きようと考えていますか？'),
    'journal': _RoutineTopic(
        re.compile(r'(?:今日|その日|一日|1日|１日|その日の出来事)を振り返りた(?:い|かった)|'
                   r'(?:気持ちを整理し|日々の出来事を記録し|書く習慣をつけ)た(?:い|かった)'),
        '記録|気分転換', rf'{_BUSY}|{_DAY}|{_LATE_RETURN}|疲れた日|余裕がないとき',
        r'(?:(?:一言|ひとこと|一行|1行|１行)(?:だけ)?|短く)?(?:書く|書きます)|(?:休む|休みます|書かない|書きません)',
        '日記のつけ方', '日記はどうしたいですか？'),
    'reading': _RoutineTopic(
        _READING_REASON, '試験|試験対策|資格取得|受験|テスト|予習|復習', _SCHEDULE_CONDITION,
        rf'(?:{_STUDY_TIME}に?)?(?:{{material}}を)?(?:{_READ_AGAIN}?{_READ_ALOUD}?(?:読む|読みます)|'
        rf'音読(?:する|します)|読み(?:返|直)(?:す|します))|{_SCHEDULE_ANSWER}',
        '読む時間帯', 'いつ{read_plan}と考えていますか？'),
    'study': _RoutineTopic(
        _STUDY_REASON, '試験|資格取得|受験|テスト|試験対策', _SCHEDULE_CONDITION,
        rf'(?:{_STUDY_TIME}に?|朝早く)?(?:勉強|学習|復習|予習|練習)を?(?:する|します)|'
        rf'{_SCHEDULE_ANSWER}',
        '勉強する時間帯', 'いつ勉強しようと考えていますか？'),
    'practice': _RoutineTopic(
        _PRACTICE_REASON, '発表会|本番|試合|大会|上達', _SCHEDULE_CONDITION,
        rf'(?:{_STUDY_TIME}に?|朝早く)?練習を?(?:する|します)|{_SCHEDULE_ANSWER}',
        '練習する時間帯', 'いつ練習しようと考えていますか？'),
    'exercise': _RoutineTopic(
        _MOVEMENT_REASON, '健康|運動不足解消|気分転換',
        rf'{_WEATHER}|{_BUSY}|{_DAY}|{_LATE_RETURN}',
        r'(?:家|部屋|自宅|ジム|公園|外)で(?:軽く|少し)?(?:運動|体操|ストレッチ|散歩|ジョギング|ヨガ)を?(?:する|します)|'
        r'(?:少し|ゆっくり)?(?:休む|休みます|歩く|歩きます|走る|走ります)',
        '体の動かし方', '{activity}代わりに、どう過ごしたいですか？'),
    'evening': _RoutineTopic(
        _EVENING_REASON, '睡眠|気分転換|リラックス',
        rf'休みの前日|休日の前日|{_DAY}|眠れない夜|眠れないとき|疲れている日|(?:翌日|明日)が休み(?:のとき)?',
        r'本を(?:読む|読みます)|音楽を(?:聴く|聴きます)|(?:早めに|早く)?(?:寝る|寝ます|休む|休みます)|'
        r'(?:スマホ|テレビ|動画)を(?:少し)?(?:見る|見ます)',
        '過ごし方', 'どんなふうに過ごしたいですか？'),
    'commute': _RoutineTopic(
        _COMMUTE_REASON, '節約|健康|運動不足解消|気分転換',
        rf'{_WEATHER}|{_BUSY}|荷物が多い(?:日|とき)|天気が悪い(?:日|とき)|暑い日|寒い日',
        rf'{_COMMUTE_METHOD}(?:通勤(?:する|します)|(?:{_WORKPLACE})?(?:通う|通います|行く|行きます))|'
        rf'(?:バス|電車|地下鉄|自転車)に(?:乗る|乗ります)|歩く|歩きます|{_TRANSPORT}(?:です|にする|にします)?',
        '通勤の方法', 'どのように通勤しようと考えていますか？'),
    'meal': _RoutineTopic(
        _MEAL_REASON, '食費の節約|節約|健康',
        rf'{_BUSY}|{_DAY}|(?:朝)?早く家を出る日|寝坊した朝|食材がないとき',
        r'(?:(?:コンビニ|スーパー|売店|お店)で)?(?:お?弁当|おにぎり|パン|昼食|サンドイッチ)を(?:買う|買います)|'
        r'(?:外|食堂|社員食堂|家)で(?:食べる|食べます)|外食(?:する|します)',
        '食事の準備', '食事をどう用意したいですか？'),
}


def _routine_details(match):
    topic = next(key for key in _ROUTINE_TOPICS if match[key])
    detail = dict(routine=topic, activity=match['choice'] if topic in _SCHEDULE_TOPICS else match[topic])
    if topic == 'reading':
        detail.update(material=match['material'], read_verb=match['read_verb'])
    if topic == 'practice':
        obj = re.match(rf'{_FOR_HOW_LONG}({_PRACTICE_OBJECT})(?=を|の?練習)', match[topic])
        if obj:
            detail['practice_object'] = obj[1]
            if context := re.match(_SKILL_CONTEXT, obj[1]):
                detail['skill'] = obj[1][context.end():]
            elif hand := re.fullmatch(_HAND_PART, obj[1]):
                detail.update(skill=obj[1], hand=hand[1])
            elif obj[1] in ('声を出す', '発声', '発声練習', '発声の練習'):
                detail['vocal'] = '声を出す練習' if obj[1] == '声を出す' else '発声練習'
    return detail


def _routine_preparation(routine, action):
    # Keep a completed purchase separate from the plan. Neither an
    # explanation nor a report about somebody else matches this action.
    purchase = re.fullmatch(_DECISION_SELF + r'(?P<item>[^、，,。．.]{1,16})を(?P<act>買った|買いました|用意した|用意しました|購入した|購入しました)', action)
    if not purchase:
        return None
    item, act = purchase['item'], purchase['act']
    if routine['study']:
        book = re.fullmatch(rf'(?:(?P<subject>{_STUDY_SUBJECT})の)?(?P<kind>参考書|問題集|教科書|教材|単語帳)', item)
        if not book or (book['subject'] and book['subject'] not in routine['study']):
            return None
        if book['kind'] == '単語帳' and '単語' not in routine['study']:
            return None
    elif routine['meal'] and '弁当' in routine['meal'] and item in ('弁当箱', 'お弁当箱'):
        pass
    elif routine['commute'] and item == '自転車' and '自転車' in routine['commute']:
        pass
    else:
        return None
    return item + 'を' + act.replace('買いました', '買った').replace('しました', 'した')


def _routine_question(routine, preparation=None):
    event = routine['choice'] + routine['ending'].replace('って決め', 'と決め') + 'た'
    prompt = f"{event}のは、どんな理由からですか？"
    if (routine['wake'] or any(routine[key] for key in _SCHEDULE_TOPICS)) and 'は' in routine['choice']:
        prompt = f"「{routine['choice']}」と決めたのは、どんな理由からですか？"
    details = dict(task=None, weighed=None, daily=True, **_routine_details(routine))
    if preparation:
        details['preparation'] = preparation
    return event, prompt, details


def _schedule_fact(routine, sentence):
    """Retain a reported preparation only if its subject belongs to this choice."""
    part = re.fullmatch(_DECISION_SELF + r'((?:(?:(?:(?:今日|昨日)の)?(?:午前中?|午後|昼休み|放課後|夕方)に?|'
                        r'今日|昨日|今朝|さっき|先ほど|帰りに)は?[、，,]?)?)(.+)', sentence)
    if not part:
        return None
    lead, phrase = part.groups()
    phrase = phrase.replace('しました', 'した').replace('買いました', '買った').replace(
        '借りました', '借りた').replace('置きました', '置いた').replace('入れました', '入れた')
    if routine['reading'] or routine['study']:
        item = re.fullmatch(rf'(?:新しい)?({_MATERIAL})を(?:買った|用意した|準備した|購入した|借りた|印刷した|コピーした|プリントアウトした|'
                            r'(?:かばん|鞄|バッグ|ファイル|封筒)に入れた|机の上に置いた)', phrase)
        if item and routine['reading'] and (item[1] == routine['material']
                or item[1] == routine['material'].split('の')[-1]):
            return lead + phrase
        if item and routine['study'] and _routine_preparation(routine, phrase):
            return lead + phrase
        place = re.fullmatch(r'(.{0,16}図書[館室])(?:の(?:開館時間|開館日|休館日)を(?:確認した|調べた)|に行った)', phrase)
        if place and routine['reading'] and place[1] in routine['reading']:
            return lead + phrase
    if routine['practice']:
        if re.fullmatch(r'(?:練習室|スタジオ)を予約した|練習の予定を(?:カレンダー|手帳)に(?:書いた|書き込んだ|入れた)', phrase):
            return lead + phrase
        if (re.search(r'弾く|吹く|演奏|歌|合唱|曲|楽器|発声|声を出す|ピアノ|ギター|サックス|バイオリン|フルート', routine['practice'])
                and re.fullmatch(r'楽譜を(?:用意した|準備した|買った|購入した|コピーした|印刷した|プリントアウトした|かばんに入れた)', phrase)):
            return lead + phrase
    return None


def _names_routine(routine, phrase):
    """Only drop a schedule or place, never the object or method of a decision."""
    activity = routine[_routine_details(routine)['routine']]
    names = {routine['choice'], activity}
    if routine['exercise'] and 'で' in activity:
        movement = activity.split('で', 1)[1]
        if re.fullmatch(_MOVEMENT, movement):
            names.add(movement)
    if routine['ending'].endswith('決め') and re.fullmatch(r'[一-鿿]{2,8}する', activity):
        if phrase == activity[:-2] + 'を決めた':
            return True
    return any(phrase in (name, name + routine['ending'] + 'た') for name in names)


def _separate_routine(parts):
    """One explained decision and one open decision. Never assign a bare reason by proximity."""
    decisions = [(i, m) for i, part in enumerate(parts) if (m := _ROUTINE.fullmatch(part))]
    remaining = [(i, part) for i, part in enumerate(parts) if i not in {n for n, _ in decisions}]
    if len(decisions) == 2 and len(remaining) == 1:
        # A later sentence can point back across another choice. Require the
        # stated activity again, not merely それは, a date or a matching topic.
        at, explanation = remaining.pop()
        pointer = re.fullmatch(_DECISION_SELF + r'(.{1,80})(?:のは|理由は)[、，,]?(.{1,40}(?:から|ため))(?:だ|です)?',
                               explanation)
        if not pointer:
            return None
        matches = [n for n, (i, m) in enumerate(decisions) if i < at and _names_routine(m, pointer[1])]
        if len(matches) != 1:
            return None
        known_index, known = decisions.pop(matches[0])
        reason = pointer[2]
    elif len(decisions) == 1:
        explained = []
        for i, part in remaining:
            clause = re.fullmatch(_DECISION_SELF + r'([^、，,]{1,40}?)(ので|から|たくて|ために)[、，,]?(.+)', part)
            if clause and (known := _ROUTINE.fullmatch(clause[3])):
                ending = {'ために': 'ため', 'たくて': 'たいから'}.get(clause[2], 'から')
                explained.append((i, known, clause[1] + ending))
        if len(explained) != 1:
            return None
        known_index, known, reason = explained[0]
        remaining = [(i, text) for i, text in remaining if i != known_index]
    else:
        return None
    index, selected = decisions[0]
    event, prompt, detail = _routine_question(selected)
    context, _, closed = _routine_question(known)
    # Test the subject against the same finite vocabulary as an answer,
    # retaining the original するため wording in the observation.
    check = re.sub('するため$', 'したいから', reason)
    if (closed['routine'] == detail['routine']
            or {closed['routine'], detail['routine']} == {'reading', 'study'}
            or not routine_reason(closed, check) or routine_reason(detail, check)):
        return None
    # Every remaining sentence must be a reported, unambiguous preparation.
    # Do not silently discard a correction, a second purpose or another actor.
    facts = {known_index: context}
    for other, text in remaining:
        possible = [fact for m in (known, selected) if (fact := _schedule_fact(m, text))]
        if len(possible) != 1:
            return None
        facts[other] = possible[0]
    detail.update(choice_index=index, separate_choice=context, separate_reason=reason,
                  before_choice=[facts[i] for i in sorted(facts) if i < index],
                  after_choice=[facts[i] for i in sorted(facts) if i > index])
    return event, prompt, detail


def _schedule_with_context(memo, action):
    # A choice can occur before, after or between preparations. Account
    # for every sentence. A second choice requires its own explicit reason.
    parts = re.split(r'[。．.]\s*', memo)
    if action:
        parts.append(action)
    if not 2 <= len(parts) <= 3:
        return None
    if sum(bool(re.search(r'ことに(?:し|決め)|(?:と|って)決め', part)) for part in parts) >= 2:
        return _separate_routine(parts)
    for index, part in enumerate(parts):
        match = _ROUTINE.fullmatch(part)
        if not match or not any(match[key] for key in _SCHEDULE_TOPICS):
            continue
        facts = [_schedule_fact(match, other) for i, other in enumerate(parts) if i != index]
        if not all(facts):
            return None
        event, prompt, detail = _routine_question(match)
        detail.update(choice_index=index, before_choice=facts[:index], after_choice=facts[index:])
        return event, prompt, detail
    return None


def routine_reason(detail, answer):
    """Require a whole, explicit purpose of this choice, not a bare goal or a later outcome."""
    topic = _ROUTINE_TOPICS[detail['routine']]
    words = answer.strip().rstrip('。．.')
    if named := re.fullmatch(rf'((?:{topic.purpose})のため)(?:です|でした)?', words):
        return named[1]
    # 「一日を振り返りたくて」 supplies a reason by itself. Check the
    # complete goal for this topic and keep the original connective.
    if words.endswith('たくて') and detail['routine'] not in _SCHEDULE_TOPICS:
        if topic.reason.fullmatch(words[:-3] + 'たい'):
            return words
    if reason := re.fullmatch(r'(.{1,40})(?:から(?:です)?|ので)', words):
        purpose = reason[1]
        if detail.get('hand') and re.fullmatch(
                rf"{detail['hand']}を(?:もっと)?(?:スムーズに|自由に|上手に)?(?:動かせるようになり|動かし)た(?:い|かった)", purpose):
            return purpose
        if detail.get('vocal') and re.fullmatch(r'(?:声を出しやすくし|喉を慣らし|声を出す準備をし)た(?:い|かった)', purpose):
            return purpose
        if detail.get('read_verb', '').endswith(('出して読む', '音読する')):
            sound = re.fullmatch(rf'(?:({_LANGUAGE})の)?発音(?:に慣れ|を(?:良く|よく)し|を練習し)た(?:い|かった)', purpose)
            if sound and (not sound[1] or sound[1] in detail['material']):
                return purpose
        if obj := detail.get('practice_object'):
            # Keep a repeated subject in the reply. An answer naming a
            # different activity or person cannot open a follow-up.
            purpose = re.sub(rf'^{re.escape(obj)}[がを]', '', purpose)
            if skill := detail.get('skill'):
                purpose = re.sub(rf'^{re.escape(skill)}[がを]', '', purpose)
        if topic.reason.fullmatch(purpose):
            if detail['routine'] in ('study', 'reading'):
                language = re.match(_LANGUAGE + r'(?=を)', reason[1])
                if language and language[0] not in detail['activity'] and not (
                        language[0] == '英語' and re.search('英会話|英単語', detail['activity'])):
                    return None
            return reason[1]
    return None


def _routine_action_pattern(detail):
    pattern = _ROUTINE_TOPICS[detail['routine']].action
    if vocal := detail.get('vocal'):
        return rf'{pattern}|(?:{_STUDY_TIME}に?)?{vocal}を?(?:する|します)'
    if skill := detail.get('skill'):
        # The writer can repeat the named skill when giving the new time.
        return rf'{pattern}|(?:{_STUDY_TIME}に?)?{re.escape(skill)}(?:を|の)練習を?(?:する|します)'
    if detail['routine'] == 'reading':
        # Explicitly switching to a different book is not a change of time.
        return pattern.replace('{material}', re.escape(detail['material']))
    return pattern


def routine_boundary(detail, words):
    # A complete alternative already answers the question about the action.
    topic = _ROUTINE_TOPICS[detail['routine']]
    words = re.sub(r'(?<![0-9０-９一二三四五六七八九十])時(?=は|なら)', 'とき', words)
    return re.fullmatch(rf'(?P<condition>(?:{topic.condition})(?:(?<=たら)|は|なら))[、，,]?(?P<act>{_routine_action_pattern(detail)})', words)


def routine_condition(detail, words):
    """Bind a condition without silently supplying an action or assuming it happened."""
    topic = _ROUTINE_TOPICS[detail['routine']]
    if detail['routine'] in ('exercise', 'commute') and (
            weather := re.fullmatch(rf'({_WEATHER_WORD})(?:です|ですね|なら)?', words)):
        return weather[1] + 'の日'
    words = re.sub(r'時(?=です|は|なら|$)', 'とき', words)
    condition = re.fullmatch(rf'({topic.condition})(?:です|ですね|は|なら)?', words)
    if not condition:
        return None
    when = condition[1]
    if when.endswith('休み'):
        when += 'のとき'
    return when


def routine_action(detail, words):
    return re.fullmatch(_routine_action_pattern(detail), words)


def _routine_step(detail, answers, issued_prompt=None):
    if not 1 <= len(answers) <= 2 or not routine_reason(detail, answers[0]):
        return None
    topic = _ROUTINE_TOPICS[detail['routine']]
    # A duration or a weekday alone does not establish a time of day.
    if detail['routine'] in _SCHEDULE_TOPICS and not re.search(
            rf'{_CLOCK}|毎朝|毎晩|(?:朝|昼|夜|晩)(?![一-鿿々])|朝食|昼食|昼休み|夕食|夕方|午前|午後|'
            r'帰宅|出勤|登校|学校帰り|仕事帰り|仕事の|寝る前|就寝前|入浴|風呂|食後|食の|食前|通勤|放課後|行く前|'
            r'始業前|(?:授業|講義)の(?:前|後)|終わった(?:後|あと)|帰った(?:後|あと)',
            detail['activity']):
        return None
    if len(answers) == 1:
        if detail['routine'] == 'journal':
            return 'boundary', '日記のつけ方を変えるとしたら、どんなときですか？'
        if vocal := detail.get('vocal'):
            return 'boundary', f'予定と違う時間に{vocal}をするとしたら、どんなときですか？'
        if detail.get('skill'):
            return 'boundary', f"予定と違う時間に{detail['skill']}を練習するとしたら、どんなときですか？"
        if detail.get('material') and ('choice_index' in detail or detail['read_verb'].endswith(('出して読む', '音読する'))):
            return 'boundary', f"予定と違う時間に{detail['material']}を{detail['read_verb']}としたら、どんなときですか？"
        focus = detail['read_verb'] + '時間帯' if detail['routine'] == 'reading' else topic.focus
        return 'boundary', f"「{detail['activity']}」とのことですが、{focus}を変えるとしたら、どんなときですか？"
    words = answers[1].strip().rstrip('。．.')
    if choice := routine_boundary(detail, words):
        # This question only asked for the schedule. Once both the
        # condition and the new time are known, nothing is outstanding.
        if detail['routine'] in _SCHEDULE_TOPICS:
            return None
        focus = '体の動かし方を選ぶ' if detail['routine'] == 'exercise' else topic.focus + 'を決める'
        prompt = f'「{words}」とのことですが、{focus}ときに何を大切にしていますか？'
        # Keep a previously issued question valid when resuming an open thread.
        if issued_prompt and same_question_prompt(prompt, issued_prompt):
            return 'criterion', prompt
        if detail['routine'] == 'journal':
            prompt = f'「{words}」と伺いました。日記をつけるうえで、何を大切にしていますか？'
        elif detail['routine'] == 'meal' and '弁当' in detail['activity']:
            prompt = f'「{words}」と伺いました。食事の準備をするとき、何を大切にしていますか？'
        elif detail['routine'] == 'exercise' and choice['act'] in ('休む', '休みます'):
            prompt = f'「{words}」と伺いました。体を動かすか休むかを決めるとき、何を大切にしていますか？'
        return 'criterion', prompt
    if when := routine_condition(detail, words):
        prefix = when if when.endswith('たら') else when + 'は'
        if vocal := detail.get('vocal'):
            return 'alternative', f'{prefix}、いつ{vocal}をしようと考えていますか？'
        if skill := detail.get('skill'):
            return 'alternative', f'{prefix}、いつ{skill}を練習しようと考えていますか？'
        if detail['routine'] == 'reading':
            verb = detail['read_verb']
            plan = '音読しよう' if verb == '音読する' else verb[:-1] + ('もう' if verb.endswith('読む') else 'そう')
            return 'alternative', prefix + '、' + topic.third.format(read_plan=detail['material'] + 'を' + plan)
        return 'alternative', prefix + '、' + topic.third.format(activity=detail['activity'])
    return None


def _daily_next(choice, reason):
    """Ask how the choice could vary only after the writer explains it."""
    if reason in _REST_REASONS or re.fullmatch(
            r'(?:仕事|学校|練習|部活|勉強|家事)で疲れて(?:いた|た)|(?:友人|友達|家族)との約束があった', reason):
        if (choice['verb'] in ('見送る', '見送ろう') and choice['activity']
                and choice['activity'].endswith(('旅行', '食事会', '飲み会', '読書会', 'イベント', 'ライブ', '試合', '大会'))):
            return 'boundary', f"{choice['activity']}に行くとしたら、どんなときですか？"
        if choice['verb'].startswith(('過ご', '休', '寝')):
            return 'boundary', '過ごし方を変えるとしたら、どんなときですか？'
        return 'boundary', f'「{choice["choice"]}」という選択を変えるとしたら、どんなときですか？'
    if re.fullmatch(r'(?:(?:少し|もっと|また)?(?:体|身体)を動かし|運動し|気分転換し|歩き|走り)たかった', reason):
        if re.search(r'走る|走ろう|歩く|歩こう|散歩|運動|ジョギング|ランニング', choice['choice']):
            return 'boundary', '運動の仕方を変えるとしたら、どんなときですか？'
        return 'boundary', f'「{choice["choice"]}」という選択を変えるとしたら、どんなときですか？'
    return None


def decision_boundary(event, answer, work):
    """Use the same context for saving the answer, asking again and rendering it."""
    if (routine := _ROUTINE.fullmatch(event)) and not daily_decision(event):
        return routine_boundary(_routine_details(routine), answer)
    limit = _DECISION_BOUNDARY.fullmatch(answer)
    if not limit:
        return None
    if limit['available']:
        if (limit['act'].startswith(('行', '参加', '出席', '断'))
                and (_INVITATION_DECISION.fullmatch(event) or event.endswith('の誘いを断った'))):
            return limit
        return None
    if '代わって' in event and event.endswith('保留した'):
        return limit if not limit['request_condition'] and limit['act'].startswith(('断', '引き受け')) else None
    if limit['postpone']:
        return limit if (limit['busy'] or limit['overlap']) and _PLAN_EVENT.fullmatch(event) else None
    if _PLAN_EVENT.fullmatch(event):
        return None
    if daily_decision(event):
        if limit['request_condition'] or limit['act'].startswith(('断', '引き受け', '返事')) or limit['schedule']:
            return None
    elif limit['daily_condition'] and limit['act'].startswith(('行', '参加', '出席', '断')):
        if not (_INVITATION_DECISION.fullmatch(event) or event.endswith('誘いを断った')):
            return None
    elif limit['daily_condition'] or limit['daily_act']:
        return None
    elif limit['request_condition'] or limit['schedule']:
        if not work or _INVITATION_DECISION.fullmatch(event) or event.endswith('誘いを断った'):
            return None
    return limit


# A listener's choice, their reading of the other person's wishes and the
# evidence for that reading are three different things. The recorded choice
# alone does not tell us whether the speaker wanted advice.
_CONSULTEE = r'友人|友達|友だち|同僚|後輩|先輩|家族|同級生|部下|知人|妹|弟|姉|兄'
_CONSULT_TOPIC = r'仕事|進路|勉強|転職|人間関係|学校|将来|部活|就職|異動|退職|進学|育児|子育て|介護|家族|職場'
_CONSULTATION = (
    _DECISION_SELF + rf'(?P<person>{_CONSULTEE})(?:に|から|(?P<heard>の))[、，,]? *'
    rf'(?P<topic>(?:{_CONSULT_TOPIC})の)?'
    r'相談(?(heard)を(?:聞|聴)(?:いて|いた|きました)|(?:され(?:て|た|ました)|を受け(?:て|た|ました)?))(?:[。、，,] *)?')
_LISTENER = re.compile(
    _CONSULTATION + r'(?P<reply>(?P<advice>アドバイス|助言|提案)(?:を|は)?'
    r'(?:(?P<only>せず(?:に)?|しないで|控えて)[、，,]? *(?P<how>ただ|黙って|最後まで|じっくり|ゆっくり)?'
    r'(?P<listen>話(?:だけ)?を(?:聞|聴)(?:いた|きました))|(?P<held>控えた|控えました|しなかった|しませんでした)))')
# A deliberate way of listening can be the missing decision even if the
# writer never mentioned advice. A bare 話を聞いた does not establish that
# distinction. Keep decisions (ことにした) separate from performed actions.
_LISTEN_HOW = r'ただ|黙って|最後まで|じっくり|ゆっくり|静かに|遮らずに|さえぎらずに'
_LISTEN_OBJECT = r'(?:(?:相手|その人|本人)の)?話(?:だけ)?を'
# A topic may precede the speaker or follow them. Keep the person who
# sought help separate from an explicit 私は in the listener's own reply.
_CONSULT_PARTICIPANT = (rf'{_REQUEST_PERSON}|叔父|叔母|伯父|伯母|いとこ|従兄弟|従姉妹|'
                        r'夫|妻|恋人|彼氏|彼女|パートナー|娘|息子|子ども|子供')
_CONSULT_SUBJECT = (rf'(?:{_CONSULT_TOPIC}|(?:職場|学校|部活)の人間関係|'
                    r'(?:上司|同僚|友人|家族)との関係)')
# The longer form insists on an explicit について or のことで. Retain
# kinship inside a subject (父の介護) without mistaking it for a speaker.
_SUBJECT_NOUN = (rf'(?!何|誰|仮定|伝聞)(?:{_ACTIVITY_NOUN}|[一-鿿々]{{2,8}}え|'
                 r'[一-鿿々]{1,4}[ちきり][一-鿿々]{1,4}げ|[一-鿿々]{1,5}まり)')
_NAMED_SUBJECT = rf'(?:{_CONSULT_SUBJECT}|(?:{_SUBJECT_NOUN}の){{0,2}}{_SUBJECT_NOUN})'
_ADVICE = r'(?:具体的な)?(?:助言|アドバイス|提案)'
_LISTEN_DECISION = (
    rf'(?:{_ADVICE}(?:[をは]控える|[をは]?しない)ことに(?:した|しました)|'
    rf'{_ADVICE}[をは]?し(?:なかった|ませんでした)|'
    r'(?:話の途中で)?口を(?:挟|はさ)まないように(?:した|しました)|'
    r'聞き役に徹(?:した|しました)|'
    r'話を最後まで(?:聞|聴)いてから[、，,]?(?:自分の)?意見を(?:言う|伝える)ことに(?:した|しました))')
_LISTENER_RESPONSE = (
    r'(?P<reply>(?:(?:私|わたし|僕|ぼく)(?:は|が)[、，,]?)?(?P<response>(?:(?:その(?:とき|時)|今日|今回)は[、，,]?)?(?:'
    rf'(?P<held>(?:{_ADVICE}(?:を?するの)?|(?:自分の)?意見を言うの)[をは]控え(?:た|ました)|{_LISTEN_DECISION})|'
    rf'(?P<without>(?:(?:{_ADVICE}|質問)(?:を|は)?(?:せずに?|しないで|控えて)'
    r'|解決策を提案せずに?|(?:自分の)?意見(?:[をは]言わずに?|を言うの[をは]やめて)|口を(?:挟|はさ)まずに?|'
    r'(?:相づち|相槌|あいづち)を打ちながら)[、，,]? *)?'
    r'(?P<first>まずは?|ひとまず|とりあえず)?[、，,]? *'
    rf'(?P<before>{_LISTEN_HOW})?(?P<object>{_LISTEN_OBJECT})?(?P<after>{_LISTEN_HOW})?(?:聞|聴)'
    r'(?:(?P<choice>く(?:ことに(?:徹)?|だけに)(?:した|しました))|いた|きました))))')
_FOCUSED_LISTENER = re.compile(
    _DECISION_SELF + _REQUEST_DATE +
    rf'(?:(?P<subject>{_NAMED_SUBJECT})(?P<link>のことで|(?:のこと)?について)[、，,]?|'
    rf'(?P<reported>(?:{_CONSULT_TOPIC})(?:で|に)(?:迷っている|悩んでいる))と[、，,]?)?'
    rf'(?P<person>{_CONSULT_PARTICIPANT})(?:(?P<initiated>が)|から|に)[、，,]?'
    rf'(?:(?:(?P<topic>{_CONSULT_SUBJECT})の|(?P<about>{_NAMED_SUBJECT})(?:のことで|(?:のこと)?についての?))[、，,]?)?相談'
    r'(?(initiated)を?してき(?:た|て|ました)|(?:を?され(?:た|て|ました)|を受け(?:た|て|ました)))'
    rf'(?:[。、，,]? *|(?<!て){_CONTRAST_LINK})'
    + _LISTENER_RESPONSE)
_RETURN_TOPIC = re.compile(
    rf'(?P<subject>最初|初め|はじめ|{_NAMED_SUBJECT})の(?:話題?|件)に戻(?:った(?:。|$|(?:とき|時)[、，,]?)|(?:って|り|ると)[、，,]?)')
_PASSIVE_LISTENING = r'相談(?:された。|を受けた。|されて[、，,]?|を受けて[、，,]?)'
_ANOTHER_REQUEST = re.compile(r'(?:また|改めて|もう一度|再び)?' + _PASSIVE_LISTENING)
_REVISITED_SUBJECT = re.compile(rf'(?P<subject>{_NAMED_SUBJECT})について' + _PASSIVE_LISTENING)
_RETURN_RESPONSE = re.compile(_LISTENER_RESPONSE)


def _listening_response(heard):
    response = (heard['response'].replace('きました', 'いた').replace('しました', 'した')
                .replace('控えました', '控えた').replace('しませんでした', 'しなかった'))
    if heard['held']:
        response = response.replace('は控えた', 'を控えた').replace('をするのを控えた', 'を控えた')
        response = re.sub(rf'((?:今日|今回)は[、，,]?{_ADVICE})はしなかった$', r'\1をしなかった', response)
    return response


def _open_listener_response(heard, reported=False):
    return (not (heard['before'] and heard['after'])
            and (heard['held'] or heard['object'] or (reported and heard['choice']))
            and any(heard[key] for key in ('held', 'without', 'first', 'before', 'after', 'choice')))


def _focused_listener(source, action):
    heard = _FOCUSED_LISTENER.fullmatch(source)
    if (not heard or (action and action != heard['reply'])
            or (not action and '。' in source and not source.endswith('。' + heard['reply']))
            or (heard['request_date'] and heard['response'].startswith('今日は'))
            or ((heard['subject'] or heard['reported']) and (heard['topic'] or heard['about']))
            or not _open_listener_response(heard, heard['reported'])):
        return None
    who = _RECIPIENT.get(heard['person'], heard['person'])
    subject = heard['topic'] or heard['about'] or heard['subject']
    topic = subject + 'の' if subject else ''
    about = subject + 'について' if heard['about'] or (heard['link'] or '').endswith('について') else None
    when = heard['request_date'] + '、' if heard['request_date'] else ''
    report = '、' + heard['reported'] + 'という' if heard['reported'] else ''
    scene = f'{when}{who}から{report}{about or topic}相談を受け'
    response = _listening_response(heard)
    focus = re.sub(r'^その(?:とき|時)は[、，,]?', '', response)
    link = 'て' if focus.startswith(('今日は', '今回は')) else 'たとき'
    prompt = f'{scene}{link}、{focus}のはどうしてですか？'
    return f'{scene}て、{response}', prompt, dict(
        task=None, weighed=None, consultation=heard['person'], topic=heard['reported'] or topic or None,
        contrast=heard['contrast'], about=about, response=response)


_SPEAKER = rf'(?:(?P<who>相手|その人|{_CONSULT_PARTICIPANT})(?:は|が)[、，,]?)?'
_LISTENER_REASON_END = r'(?:から(?:です)?|ので|んです)?'
_LISTEN_WISH = r'(?:まずは?|ただ)?(?:話|気持ち)(?:だけ)?を(?:聞|聴)いて(?:ほ|欲)し(?:い|かった)(?:だけ(?:だ)?)?'
_LISTEN_OPINION = r'のかな|のだ|んだ|んじゃないかな?|のではないかな?|のかも(?:しれない)?|[のん]だろう'
_LISTENER_IMPRESSION = re.compile(
    _SPEAKER + r'(?P<reading>(?:(?:助言|アドバイス|答え|解決策|解決方法)(?:を|は)?(?:求めてい?ない|望んでい?ない)'
    rf'|{_LISTEN_WISH}))'
    rf'(?P<opinion>{_LISTEN_OPINION})?と'
    r'(?P<thought>思った|感じた|思いました|感じました)' + _LISTENER_REASON_END)
_LISTENER_CUE = re.compile(
    _SPEAKER + r'(?P<cue>(?:(?:解決策|解決方法|対処法|アドバイス|助言|意見)(?:を|は|も)?(?:一度も|特に)?'
    r'(?:聞か|尋ね|求め)(?:ず(?:に)?|ないで)[、，,]?)?'
    r'(?:ずっと|何度も)?(?:どんなに|どれだけ)?(?:つらかった|辛かった|困った|大変だった|苦しかった)'
    r'(?:こと|か|気持ち|話)(?:を|ばかり|だけを)(?:ずっと|何度も)?(?:話していた|話してた|話していました|繰り返していた)'
    r'|(?:何度も|何回も)?同じ話を(?:何度も|何回も|ずっと)?してい?た'
    r'|(?:何度も|何回も)?(?:同じ話|同じこと|そのときの気持ち|自分の気持ち)(?:を|ばかり|だけを)(?:何度も|何回も|ずっと)?'
    r'(?:話していた|話してた|話していました|繰り返していた)'
    r'|(?:一度も|特に)?(?:解決策|解決方法|対処法|意見|アドバイス|助言)(?:を|は|も)?(?:一度も|特に)?'
    r'(?:聞いてこなかった|尋ねなかった|求めなかった|尋ねてこなかった|求めてこなかった))'
    + _LISTENER_REASON_END)
_LISTENER_PRIORITY = re.compile(
    r'(?P<value>(?:相談してくれた(?:のだから|から|ので)[、，,]?)?'
    r'(?:(?:(?:相手|その人)の(?:求めること|望み|気持ち|期待)(?:に応え|に寄り添い|を大切にし)'
    r'|(?:相手|その人)が(?:求めていること|望んでいること)に応え|力になり)たかった'
    r'|(?:本人|相手|その人)が自分で(?:決める|考える|答えを出す)余地を残したかった'
    r'|(?:自分の)?(?:意見|考え)を押し(?:付け|つけ)たくなかった))' + _LISTENER_REASON_END)


def listening_detail(event, words, number):
    """Bind one whole answer to the named participant of the consultation."""
    if not event or not isinstance(event[2], dict) or not event[2].get('consultation') or not 1 <= number <= 3:
        return None
    pattern = (_LISTENER_IMPRESSION, _LISTENER_CUE, _LISTENER_PRIORITY)[number - 1]
    found = pattern.fullmatch(words.strip().rstrip('。．.'))
    if found and found.groupdict().get('who') in (None, '相手', 'その人', event[2]['consultation']):
        return found


# An unqualified 聞いてほしいと思った can describe the listener's own
# wish, the speaker's words or an inference. Keep the two wishes separate
# even when the listener first describes wanting to give advice.
_LISTENER_SELF = r'(?:私|わたし|僕|ぼく|自分)(?:自身)?'
_ADVICE_WISH = (
    rf'(?:(?:{_LISTENER_SELF}は[、，,]?)?(?P<advice>{_ADVICE}を?したかった|'
    r'(?:自分の)?意見を(?:言い|伝え)たかった)(?:けど|けれども?|のですが|が)[、，,]? *)?')
_WISH_WORDS = (
    rf'(?P<quote>「)?(?P<wish>{_LISTEN_WISH}|'
    rf'(?:(?:まずは?|ただ)(?:聞|聴)いて|{_ADVICE}が|{_ADVICE}を?して)(?:ほ|欲)し(?:い|かった)(?:だけ(?:だ)?)?'
    r'|(?:ただ)?話を(?:聞|聴)いてもらいた(?:い|かった))(?(quote)」)')
_WISH_STATEMENT = re.compile(
    _ADVICE_WISH + rf'(?P<self>{_LISTENER_SELF}[はが][、，,]?)?' + _SPEAKER + _WISH_WORDS
    + rf'(?:(?P<opinion>{_LISTEN_OPINION})?(?:と|って)(?P<after>{_LISTENER_SELF}[はが])?'
    r'(?P<thought>思った|感じた|思いました|感じました))?' + _LISTENER_REASON_END)
_SPEAKER_WORDS = re.compile(
    _ADVICE_WISH + rf'(?P<who>相手|その人|本人|{_CONSULT_PARTICIPANT})(?:(?P<passive>に|から)|は|が)[、，,]?'
    + _WISH_WORDS + r'(?:と|って)(?(passive)(?:言われ|頼まれ)(?:た|ました)|(?:言った|言いました|話した|話しました))'
    + _LISTENER_REASON_END)
_OWN_READING = re.compile(
    rf'(?:{_LISTENER_SELF}[がは][、，,]?)?そう(?:思った|感じた|受け取った|思いました|感じました|受け取りました)'
    rf'(?:だけ)?(?:です|んです)?|{_LISTENER_SELF}の(?:推測|受け取り方|解釈)(?:です|でした)?')
_STATED_BY_SPEAKER = re.compile(
    rf'(?P<who>相手|その人|本人|{_CONSULT_PARTICIPANT})(?:[がは](?:直接)?そう(?:言った|言いました|話した|話しました)'
    r'|(?:に|から)(?:直接)?そう(?:言われた|言われました|頼まれた|頼まれました)|の言葉(?:です|でした)?)')


class ListeningPerspective(NamedTuple):
    wish: str
    advice: str | None
    role: str
    cue: str | None = None


def listening_perspective(event, answers):
    if not event or not answers or not isinstance(event[2], dict) or not event[2].get('consultation'):
        return None
    speaker = event[2]['consultation']
    people = (speaker, '相手', 'その人', '本人')
    first, *rest = [a.strip().rstrip('。．.') for a in answers]
    reported = _SPEAKER_WORDS.fullmatch(first)
    if reported:
        if not rest and reported['who'] in people:
            return ListeningPerspective(reported['wish'], reported['advice'], 'reported')
        return None
    match = _WISH_STATEMENT.fullmatch(first)
    if not match or (match['who'] and match['who'] not in people):
        return None
    if match['self'] and match['after']:
        return None
    # A hedge already attributes the guess to the writer. Leave the
    # existing unambiguous reading -> clue -> priority sequence intact.
    if match['opinion'] and listening_detail(event, first, 1):
        return None
    if match['who'] and (match['self'] or match['after'] or match['opinion']):
        if not match['thought']:
            return None
        role = 'inferred'
    elif match['self'] and not match['thought']:
        role = 'own'
    else:
        role = 'speaker' if match['who'] else 'unspecified'
    cue = None
    for reply in rest:
        if role == 'inferred':
            clue = listening_detail(event, reply, 2)
            if not clue:
                return None
            cue = clue['cue'].replace('話していました', '話していた')
            role = 'observed'
            continue
        if role not in ('speaker', 'unspecified'):
            return None
        said = _STATED_BY_SPEAKER.fullmatch(reply)
        repeated = _SPEAKER_WORDS.fullmatch(reply)
        if ((said and said['who'] in people) or (repeated and not repeated['advice']
                and repeated['who'] in people and repeated['wish'] == match['wish'])):
            role = 'reported'
        elif role == 'speaker' and _OWN_READING.fullmatch(reply):
            role = 'inferred'
        elif role == 'unspecified' and (re.fullmatch(rf'{_LISTENER_SELF}(?:の(?:希望|気持ち))?(?:です|でした)?', reply)
                or re.fullmatch(rf'{_LISTENER_SELF}が{re.escape(match["wish"])}(?:ん)?(?:です|でした)?', reply)):
            role = 'own'
        elif role == 'unspecified' and re.sub(r'(?:の(?:気持ち|希望))?(?:です|でした)?$', '', reply) in people:
            role = 'speaker'
        else:
            return None
    return ListeningPerspective(match['wish'] + (match['opinion'] or ''), match['advice'], role, cue)


def split_listening_adverb(event, words, spans):
    # The ledger also uses ただ as a contrast marker. Keep both original
    # references only when the adverb and its predicate are contiguous and
    # the full answer belongs to this consultation. Never join ただ、… .
    return bool(len(spans) == 2 and spans[0].raw_text == 'ただ'
            and spans[0].end_index == spans[1].start_index
            and words.strip().rstrip('。．.') == 'ただ' + spans[1].raw_text
            and (listening_detail(event, words, 1) or listening_perspective(event, [words])))


def _perspective_step(event, perspective):
    who = event[2]['consultation']
    person = _RECIPIENT.get(who, who)
    wish = perspective.wish
    if perspective.role == 'unspecified':
        return 'wish_owner', f'「{wish}」というのは、どなたの気持ちですか？'
    if perspective.role == 'speaker':
        return 'wish_source', f'「{wish}」と{person}が話したのですか、それともご自身がそう受け取ったのですか？'
    if perspective.role == 'inferred':
        return 'wish_cue', f'{person}のどんな言葉や様子から、「{wish}」と受け取ったのですか？'


# An intention and what happened next are distinct. In particular, do
# not turn 言えなかった or ためらった into a decision to remain silent.
_ADDRESSEE = rf'(?:{_REQUEST_PERSON}|親|夫|妻|パートナー|恋人|彼氏|彼女|息子|娘|子ども|子供|部活の(?:先輩|後輩))'
_UNSAID = re.compile(
    _DECISION_SELF + _REQUEST_DATE +
    rf'(?P<person>{_ADDRESSEE})には?[、，,]? *'
    r'(?P<topic>(?:(?:(?:今の|本当の|自分の|素直な|正直な)?(?:気持ち|考え|意見|本音)|感謝|お礼|本当のこと|'
    r'(?:仕事|学校|家族|進路|転職|将来|受験|昨日)の(?:こと|話))を)?'
    r'(?:伝えたかった|話したかった|言いたかった|相談したかった|打ち明けたかった|聞きたかった)|'
    r'謝りたかった|声をかけたかった|(?:言い|伝え|聞き|話し|相談し)たいことがあった|'
    r'(?:相談しよう|話そう|伝えよう|謝ろう|声をかけよう)か迷った)'
    r'(?:です)?(?:[。．.]\s*|(?:けれども?|けど|が|のに)[、，,]? *)'
    r'(?P<reply>(?:(?:でも|けれど|結局|その場では|そのときは)[、，,]? *)?(?:何も)?'
    r'(?P<act>(?:言わずに?|話さずに?|伝えずに?|聞かずに?|黙って|声をかけずに?|相談せずに?|'
    r'(?:言え|言い出せ|伝えられ|話せ|相談でき|声をかけられ|聞け|謝れ)(?:ないまま|ずに?))(?:いた|いました|帰った|帰りました)|'
    r'(?:言え|言わ|言い出せ|言い出さ|話せ|話さ|伝えられ|伝え|相談でき|相談し|聞け|聞か|声をかけられ|'
    r'声をかけ|謝れ|謝ら|決められ|ごめんと言え)なかった|'
    r'(?:言え|言い|言い出せ|言い出し|話せ|話し|伝えられ|伝え|相談でき|相談し|聞け|聞き|声をかけられ|'
    r'声をかけ|謝れ|謝り|決められ|ごめんと言え)ませんでした|'
    r'迷って(?:言え|伝えられ|話せ)(?:なかった|ませんでした)|'
    r'(?:(?:言う|話す|伝える|相談する|声をかける)のを)?ためら(?:った|ってしまった|いました|ってしまいました)))')
_RECIPIENT = {'母': 'お母さん', '父': 'お父さん', '兄': 'お兄さん', '姉': 'お姉さん',
              '祖母': 'おばあさん', '祖父': 'おじいさん', '弟': '弟さん', '妹': '妹さん',
              '娘': '娘さん', '息子': '息子さん', '家族': 'ご家族', '両親': 'ご両親', '親': '親御さん',
              '友達': 'お友達', '友だち': 'お友だち', '友人': 'ご友人', '子ども': 'お子さん', '子供': 'お子さん'}


def _unsaid_reply(silent):
    topic = silent['topic']
    # A specific action in the second field must correspond to the
    # first. Not apologising is not the same as not expressing thanks.
    act = silent['act']
    if act.startswith(('謝', 'ごめん')) and not topic.startswith('謝'):
        return None
    for stem, intended in (('相談', '相談'), ('聞', '聞'),
                           ('声を', '声を'), ('決め', '迷った')):
        if act.startswith(stem) and intended not in topic:
            if stem == '声を' and '相談' in topic:
                continue
            return None
    name = _RECIPIENT.get(silent['person'], silent['person'])
    when = silent['request_date'] + '、' if silent['request_date'] else ''
    response = re.sub(r'^(?:でも|けれど)[、，,]? *', '', silent['reply'])
    if response.endswith('ませんでした'):
        stem = act.removesuffix('ませんでした')
        plain = {'言い': '言わ', '言い出し': '言い出さ', '話し': '話さ', '聞き': '聞か', '謝り': '謝ら'}
        response = response.removesuffix(act) + plain.get(stem, stem) + 'なかった'
    response = (response.replace('帰りました', '帰った').replace('ためらいました', 'ためらった')
                .replace('しまいました', 'しまった').replace('いました', 'いた'))
    link = topic.removesuffix('迷った') + '迷って' if topic.endswith('迷った') else topic + 'けれど'
    event = f'{when}{name}に{link}、{response}'
    if response.endswith('決められなかった'):
        prompt = f"{when}{name}に{topic.removesuffix('迷った')}どうか迷っていたとき、何が気になっていましたか？"
    elif response.endswith(('ためらった', 'ためらってしまった')):
        prompt = f'{event}とき、何が気になっていましたか？'
    elif response.endswith(('帰った', '黙っていた')):
        prompt = f'{event}とき、どんな思いがありましたか？'
    elif response.endswith(('言い出せなかった', '言えなかった', '話せなかった', '謝れなかった', '相談できなかった',
                            '聞けなかった', '声をかけられなかった', '伝えられなかった')):
        prompt = f'{event}とき、どんなことが頭に浮かびましたか？'
    else:
        prompt = f'{event}とき、どんなことを考えていましたか？'
    return event, prompt, dict(task=None, weighed=None, hesitation=silent['person'],
                               recipient=name, topic=topic, response=response)


_UNSAID_END = r'(?:から(?:です)?|ので|んです|です)?'
_CONCERN = re.compile(
    rf'(?:(?P<who>{_ADDRESSEE}|相手|その人)(?P<particle>に|を))?'
    r'(?P<care>心配を?かけ|負担をかけ|迷惑をかけ|気を遣わせ|心配させ|困らせ|傷つけ|邪魔し|無理をさせ)'
    r'たくなかった' + _UNSAID_END)
_APPEARANCE = re.compile(
    r'(?P<when>最近|そのとき|あの日|その日|前から|その頃)?[、，,]?'
    rf'(?:(?P<who>{_ADDRESSEE}|相手|その人)(?:が|は)[、，,]?)?'
    r'(?P<appearance>(?:(?:仕事|勉強|学校|家事|育児|部活|受験勉強)で)?(?:とても|少し|かなり|すごく)?'
    r'(?:忙し|大変|疲れてい|疲れて|つら|辛|しんど|余裕がな|元気がな|眠|悲し|寂し|困ってい))'
    r'そう(?:だった|でした)' + _LISTENER_REASON_END)
_WISH_FOR_OTHER = re.compile(
    rf'(?:(?P<who>{_ADDRESSEE}|相手|その人)に(?:は)?)?'
    r'(?P<wish>(?:少しでも|もっと|少し|しばらく|その日は)?(?:ゆっくり|安心して|一人で)?'
    r'(?:休んで|過ごして|眠って|寝て|安心して|自分の時間を大切にして|無理を?しないで|'
    r'仕事に集中して|気にしないで|元気でいて|元気になって)(?:ほし|欲し)かった)' + _UNSAID_END)


def hesitation_detail(event, words, number):
    """The writer's concern, perception and wish belong to the same recipient."""
    if not event or not isinstance(event[2], dict) or not event[2].get('hesitation') or not 1 <= number <= 3:
        return None
    text = words.strip().rstrip('。．.')
    match = (_CONCERN, _APPEARANCE, _WISH_FOR_OTHER)[number - 1].fullmatch(text)
    if not match or match['who'] not in (None, '相手', 'その人', event[2]['hesitation']):
        return None
    detail = match.groupdict()
    if number == 1:
        particle = 'に' if match['care'].endswith(('かけ', '遣わせ', '無理をさせ')) else 'を'
        if match['who'] and match['particle'] != particle:
            return None
        detail['particle'] = particle
    return detail


def _hesitation_next(event, answers):
    first = hesitation_detail(event, answers[0], 1)
    if not first:
        return None
    name = event[2]['recipient']
    if len(answers) == 1:
        return 'concern', f"{name}{first['particle']}{first['care']}たくないと思ったのは、どんなことからですか？"
    if len(answers) == 2 and (cue := hesitation_detail(event, answers[1], 2)):
        return 'wish', (f"{name}が{cue['appearance']}そうだと感じたとき、"
                        f"{name}にどんなふうに過ごしてほしいと思いましたか？")
    return None


# Proposing another time is not declining, rescheduling by agreement, or
# actually attending. The two possible motives are elicited separately.
_NEW_DATE = r'(?:別の(?:日|時間(?:帯)?|週末|日時)|他の日|ほかの日|別日|来週|来月|明日|翌週|週末)'
_ANOTHER_TIME = re.compile(
    _INVITATION_SCENE +
    rf'(?P<reply>(?:{_NEW_DATE}を|{_NEW_DATE}にしようと)提案(?:した|しました)|'
    rf'(?:(?:{_NEW_DATE}|今度)にし(?:たい|よう)|{_NEW_DATE}なら行ける|日を改めたい)と'
    r'(?:伝え(?:た|ました)|答え(?:た|ました)|(?:返事|返信)を?(?:した|しました))|'
    rf'{_NEW_DATE}(?:にでき(?:ない|る)か|でもいいか)(?:聞いた|聞きました|尋ねた|尋ねました)|'
    r'日程の変更をお願い(?:した|しました))')
_EXISTING_PLANS = re.compile(
    r'(?P<when>その日は|その日には|その時間は|その時間には|その夜は|当日は)?[、，,]?'
    rf'(?P<plan>(?:(?P<who>{_ADDRESSEE})と(?:の|過ごす|会う|出かける)|ほかの|他の|別の|前からの)?'
    r'(?:予定|約束|用事)|先約|(?:仕事|授業|部活|会議|打ち合わせ|通院|習い事|練習)(?:の予定)?)'
    r'が(?P<state>あった|ありました|入っていた|入っていました)'
    + _UNSAID_END)
_MEET_HOW = r'久しぶりに|ゆっくり|少しでも|また|直接|もっと|一緒に'
_MEET_WISH = re.compile(
    rf'(?P<how>{_MEET_HOW})?'
    rf'(?:(?P<who>{_ADDRESSEE}|相手|その人)(?P<case>と|に)(?P<later>{_MEET_HOW})?)?'
    r'(?P<wish>会いたかった|話したかった|話をしたかった|おしゃべりしたかった|食事をしたかった|'
    r'一緒に過ごしたかった|一緒に行きたかった)' + _UNSAID_END)
_SHARED_TIME = re.compile(
    r'(?:(?:時間|翌日|次の日|帰りの時間|終電)を気にせず(?:に)?|急がずに|二人で|一緒に|少しでも)?[、，,]?'
    r'(?:ゆっくり|のんびり|じっくり|たくさん|楽しく|落ち着いて|気兼ねなく)?'
    r'(?:話し|話をし|おしゃべりし|食事をし|過ごし|近況を話し|近況を聞き|話を聞き|楽しみ)たかった'
    + _UNSAID_END)


def reschedule_detail(event, words, number):
    """Keep the prior engagement distinct from the wish to see the inviter."""
    if not event or not isinstance(event[2], dict) or not event[2].get('reschedule') or not 1 <= number <= 3:
        return None
    raw = words.strip().rstrip('。．.')
    found = (_EXISTING_PLANS, _MEET_WISH, _SHARED_TIME)[number - 1].fullmatch(raw)
    if not found:
        return None
    detail = found.groupdict()
    if number == 2:
        if found['who'] not in (None, '相手', 'その人', event[2]['reschedule']):
            return None
        if found['case'] == 'に' and found['wish'] != '会いたかった':
            return None
        if found['how'] and found['later']:
            return None
        detail['how'] = found['how'] or found['later']
    text = re.sub(_UNSAID_END + '$', '', raw).replace('ありました', 'あった').replace('入っていました', '入っていた')
    return dict(text=text, **detail)


def _reschedule_next(event, answers):
    first = reschedule_detail(event, answers[0], 1)
    if not first:
        return None
    name = event[2]['recipient']
    if len(answers) == 1:
        plan = first['plan'].replace('と過ごす約束', 'との約束')
        response = event[2]['response'].replace('を提案した', 'を提案しようと思った')
        return 'meeting', f'{plan}があったなかで、{name}に{response}のは、どんな気持ちからですか？'
    if len(answers) == 2 and (meeting := reschedule_detail(event, answers[1], 2)):
        activity = {'会い': '会う', '話し': '話す', '話をし': '話をする', 'おしゃべりし': 'おしゃべりする',
                    '食事をし': '食事をする', '一緒に過ごし': '一緒に過ごす', '一緒に行き': '一緒に行く'}
        verb = activity[meeting['wish'].removesuffix('たかった')]
        return 'shared_time', f"{name}と{meeting['how'] or ''}{verb}なら、どんな時間にしたいと思っていましたか？"
    return None


# A delayed reply is a choice only when the writer explicitly postponed
# it. Silence or not answering a call does not establish that decision.
_DEFERRED_REPLY = re.compile(
    _DECISION_SELF + _REQUEST_DATE + rf'(?P<person>{_ADDRESSEE})から[、，,]?'
    r'(?P<interval>久しぶりに|久々に|また)?(?P<channel>連絡|メッセージ|メール|LINE|電話|着信)が'
    r'(?P<received>来|来まし|あっ|ありまし|届い|届きまし)(?:た|て)[。、，,]? *'
    r'(?P<reply>(?P<verb>返事|返信|折り返し|連絡)(?:を|は)(?:後回しに|後に|あとに)(?:した|しました))')


def _deferred_reply(source, action):
    found = _DEFERRED_REPLY.fullmatch(source)
    if not found or (action and found['reply'] != action):
        return None
    if ((found['channel'] in ('電話', '着信') and found['verb'] not in ('折り返し', '連絡'))
            or (found['channel'] in ('メッセージ', 'メール', 'LINE') and found['verb'] == '折り返し')):
        return None
    date = found['request_date'] + '、' if found['request_date'] else ''
    who = _RECIPIENT.get(found['person'], found['person'])
    contact = f"{date}{who}から{found['interval'] or ''}{found['channel']}が"
    received = {'来まし': '来', '届きまし': '届い', 'ありまし': 'あっ'}.get(found['received'], found['received'])
    choice = found['reply'].replace('しました', 'した').replace('は', 'を').replace('折り返しを', '折り返すのを')
    scene = f'{contact}{received}'
    return f'{scene}て、{choice}', f'{scene}たとき、{choice}のはどうしてですか？', dict(
        task=None, weighed=None, deferred=True)


# A writer may ask for help, receive it, or keep working alone. Bind a
# concrete difficulty and the writer's own action before asking why.
_HELP_TASK = (r'(?:(?:明日まで|来週|明日|今日|週末|会議|初めて|イベント|引っ越し|引越し|発表|部屋|家|'
              r'プレゼン|仕事|報告書|資料|企画書|旅行|夕飯|引越)の){0,2}'
              r'(?:準備|仕事|作業|資料|資料作り|荷造り|片付け|発表|勉強|宿題|課題|家事|育児|子育て|'
              r'企画書|報告書|書類|転職|引っ越し|引越し|書き方|進め方|イベント|レポート|練習|確認|作成|洗い物)')
_HELP_DIFFICULTY = re.compile(
    _DECISION_SELF + _REQUEST_DATE + r'(?:急に|帰ってから|家に帰ってから)?(?P<subject>' + _HELP_TASK +
    r')(?P<state>(?:が|は)(?:思うように|なかなか|全然|まだ|うまく)?(?:進まなかった|進まない|終わらなかった|'
    r'終わらない|できていない|できなかった|大変だった|分からなかった|わからなかった|増えた|山積みだった)|'
    r'(?:が|は|、)間に合うか不安(?:だった)?|(?:のこと)?で(?:困っていた|困っている|悩んでいた|悩んでいる|困ったことがあった)|'
    r'(?:、|の)(?:どう書けばいいか|書き方が)(?:分からなかった|わからなかった)|'
    r'を作っていて手が止まった|に(?:手こずった|迷った))')
_HELP_CONTACT = rf'(?:{_ADDRESSEE}|お母さん|お父さん|お姉さん|お兄さん)'
_HELP_ACT = re.compile(
    _DECISION_SELF + _REQUEST_DATE + rf'(?P<person>{_HELP_CONTACT}|誰か|だれか|周りの人|周囲の人)に'
    rf'(?P<act>(?:(?:{_HELP_TASK}の)?手伝いを|{_HELP_TASK}を)(?:頼んだ|頼みました|お願いした|お願いしました)|'
    r'(?:手伝って(?:ほしい)?|手を貸してほしい|助けてほしい)と(?:頼んだ|頼みました|お願いした|お願いしました|伝えた|伝えました)|'
    r'手伝って(?:くれない|もらえる)か(?:聞いた|聞きました)|助けを求め(?:た|ました)|'
    r'相談(?:した|しました|してみた|してみました)|聞いた|聞いてみた|手伝ってもらった|助けてもらった)')
_ALONE_ACT = (r'(?:(?:結局|やっぱり|まずは)[、，,]?)?(?:誰にも(?:頼まず|相談せず)に?)?'
              r'(?:ひとりで|一人で|自分で)(?:進めた|続けた|やった|作った|調べた|取り組んだ|やることにした|進めることにした)')
_HELP_OR_SELF = re.compile(
    _DECISION_SELF + rf'(?P<person>{_HELP_CONTACT})に'
    r'(?P<choice>相談しよう|相談する|頼ろう|頼る|手伝いを頼もう|手伝いを頼む)か(?:どうか)?迷った')
_HELP_UNSPOKEN = re.compile(
    _DECISION_SELF + rf'(?P<person>{_HELP_CONTACT})に'
    r'(?P<topic>手伝ってほしい|助けてほしい|手を貸してほしい|相談したい)と(?P<act>言えなかった|伝えられなかった)')
_HELP_PENDING = re.compile(
    _DECISION_SELF + r'(?P<first>(?:ひとり|一人|自分)で(?:やる|進める|考える|調べる))か[、，,]?'
    rf'(?P<choice>(?:誰か|だれか|{_HELP_CONTACT})に(?:頼む|相談する|聞く|手伝いを頼む|助けを求める))' + _DECISION_STATE)
_HELP_LATER = re.compile(rf'(?P<person>{_HELP_CONTACT})には?まだ(?:相談していない|話していない|話していません|相談していません)')
_HELP_WANTED = re.compile(rf'(?P<person>{_HELP_CONTACT})に(?P<want>話を聞いて|相談に乗って|手伝って)ほしかった')
_HELP_REASON = re.compile(
    r'(?:(?:自分|一人|ひとり)(?:だけ)?で(?:は|だと)?|このままだと|自分だけでは)?'
    r'(?:(?:期限|締め切り|締切|当日|今日|明日)(?:まで)?に)?'
    r'(?:間に合わない|間に合わなそう|終わらない|終わりそうにない|難しい|難しそうだ|無理だ|不安だ|'
    r'判断できない|決められない|手が足りない|どうしたらいいか分からない)(?:と思った|と感じた)' + _UNSAID_END)
_HELP_EXPECTATION = re.compile(
    rf'(?:(?P<who>{_ADDRESSEE}|相手|その人)(?:なら|は))?'
    r'(?:(?:無理なら|無理なときは|忙しければ|忙しかったら|難しければ|都合が悪ければ)[、，,]?)?'
    r'(?:ちゃんと|きちんと|正直に|はっきり|親身に|一緒に|最後まで)?'
    r'(?:断って|話を聞いて|考えて|相談に乗って|手伝って|助けて|分かって|教えて|意見を言って)くれると思った'
    + _UNSAID_END)
_HELP_VALUE = re.compile(
    r'(?:(?:相手|その人)に(?:無理を?させない|負担をかけない|迷惑をかけない)|'
    r'(?:相手|その人)の(?:都合|予定|気持ち|時間)を(?:大切にする|尊重する|確認する)|'
    r'相手が断りやすいようにする|断ってもいいと伝える|感謝を伝える|自分でできることは自分でする)'
    r'こと(?:です|を大切にしています)?')


def help_detail(event, words, number):
    """Only the writer's prediction can explain why they asked this person."""
    if not event or not isinstance(event[2], dict) or not event[2].get('help_request') or not 1 <= number <= 3:
        return None
    raw = words.strip().rstrip('。．.')
    match = (_HELP_REASON, _HELP_EXPECTATION, _HELP_VALUE)[number - 1].fullmatch(raw)
    if not match or match.groupdict().get('who') not in (None, '相手', 'その人', event[2]['help_request']):
        return None
    text = re.sub(r'(?:から(?:です)?|ので|んです|です|を大切にしています)$', '', raw)
    return dict(text=text, **match.groupdict())


def _help_next(event, answers):
    reason = help_detail(event, answers[0], 1)
    if not reason:
        return None
    if len(answers) == 1:
        act = event[2]['response']
        role = '相談相手' if act.startswith('相談') else '聞く相手' if act.startswith('聞') else '頼む相手'
        who = event[2]['help_request']
        if who in ('誰か', 'だれか', '周りの人', '周囲の人'):
            return 'helper', f"{reason['text']}とき、{role}を決めるうえで、どんなことを考えましたか？"
        recipient = event[2]['recipient']
        if re.fullmatch(_FRIEND + '|' + _WORK_PERSON, who):
            recipient = 'その' + recipient
        return 'helper', f"{reason['text']}とき、{role}に{recipient}を選んだのはどうしてですか？"
    if len(answers) == 2 and (expectation := help_detail(event, answers[1], 2)):
        act = '人に相談する' if event[2]['response'].startswith(('相談', '聞')) else '人に手伝いを頼む'
        return 'help_value', f"「{expectation['text']}」とのことですが、{act}とき、どんなことを大切にしていますか？"
    return None


# A decision to seek advice, receiving it and being unable to speak are
# different observations. Do not presume that advice was given or useful.
_CONSULT_PLAN = re.compile(
    _DECISION_SELF + rf'(?P<person>{_HELP_CONTACT})に相談することに(?:した|しました|決めた|決めました)')
_CONSULTED = re.compile(
    _DECISION_SELF + rf'(?P<person>{_HELP_CONTACT})に(?:相談に乗って|話を聞いて)もら(?:った|いました)')
_RELIEF = re.compile(r'(?:少し|ちょっと|だいぶ)?(?:気|気持ち)が(?:楽に|軽く)なった')
_HOUSEHOLD_REQUEST = re.compile(
    _DECISION_SELF + rf'(?P<person>{_HELP_CONTACT})に(?P<task>家事|料理|買い物|掃除|洗濯|洗い物|夕飯の準備)を'
    r'(?P<act>頼んだ|頼みました|お願いした|お願いしました)')


def _consultation_context(memo, action, difficulty):
    if plan := _CONSULT_PLAN.fullmatch(action or memo):
        if action and not (difficulty or re.fullmatch(
                r'(?:(?:いくら|一人で|自分で)?考えても)?(?:答え|結論)が出なかった', memo)):
            return None
        name = _RECIPIENT.get(plan['person'], plan['person'])
        context = memo + ('なとき、' if memo.endswith('不安') else 'とき、') if action else ''
        event = context + name + 'に相談することにした'
        return event, f'{name}に相談しようと決めたのは、何がきっかけでしたか？', dict(
            task=None, weighed=None, not_yet=True)
    if (heard := _CONSULTED.fullmatch(memo)) and _RELIEF.fullmatch(action):
        name = _RECIPIENT.get(heard['person'], heard['person'])
        act = '話を聞いて' if '話を聞いて' in memo else '相談に乗って'
        return (f'{name}に{act}もらい、{action}',
                f'{name}に{act}もらったとき、何か心に残っていることはありますか？',
                dict(task=None, weighed=None, received_help=True))
    if (re.fullmatch(r'(?:少し|ちょっと)?気が重い', memo)
            and re.fullmatch(r'(?:結局[、，,]?)?誰にも相談でき(?:なかった|ませんでした)', action)):
        return (f'{memo}なか、誰にも相談できなかった',
                '誰にも相談できなかったとき、何か気になっていたことはありますか？',
                dict(task=None, weighed=None, not_yet=True))
    if (re.fullmatch(r'(?:なんか|なんだか)?(?:最近|このところ)?(?:ずっと|あまり)?(?:時間に|気持ちに)?余裕がない', memo)
            and (house := _HOUSEHOLD_REQUEST.fullmatch(action))):
        who = house['person']
        recipient = _RECIPIENT.get(who, who)
        task = house['task']
        act = house['act'].replace('頼みました', '頼んだ').replace('お願いしました', 'お願いした')
        scene = re.sub(r'^(?:なんか|なんだか)', '', memo)
        return (f'{scene}なかで、{recipient}に{task}を{act}',
                f'{task}を{act}とき、どんなことを考えていましたか？',
                dict(task=None, weighed=None, help_request=who, recipient=recipient, topic=task, response=task + 'を' + act))
    return None


def _help_scene(memo, action):
    if not action and '。' in memo:
        memo, action = memo.split('。', 1)
    if not action and (unspoken := _HELP_UNSPOKEN.fullmatch(memo)):
        who = unspoken['person']
        name = _RECIPIENT.get(who, who)
        event = f"{name}に{unspoken['topic']}と{unspoken['act']}"
        return event, f'{event}とき、どんなことが頭に浮かびましたか？', dict(
            task=None, weighed=None, hesitation=who, recipient=name, topic=unspoken['topic'], response=unspoken['act'])
    if not action and (alone := re.fullmatch(
            _DECISION_SELF + rf'(?P<task>{_HELP_TASK})を(?P<act>{_ALONE_ACT})', memo)):
        event = alone['task'] + 'を' + alone['act']
        return event, f'{event}のはどうしてですか？', dict(task=None, weighed=None, alone=True)
    difficulty = _HELP_DIFFICULTY.fullmatch(memo) if action else None
    if context := _consultation_context(memo, action, difficulty):
        return context
    decision = _HELP_OR_SELF.fullmatch(memo) if action else None
    if difficulty and (later := _HELP_LATER.fullmatch(action)):
        name = _RECIPIENT.get(later['person'], later['person'])
        act = '相談する' if '相談' in action else '話す'
        status = action.removeprefix(later['person']).replace('いません', 'いない')
        scene = f"{difficulty['subject']}のことを、{name}{status}"
        return scene, f"{difficulty['subject']}のことを{name}に{act}かどうか、今はどう考えていますか？", dict(
            task=None, weighed=None, not_yet=True)
    if (wanted := _HELP_WANTED.fullmatch(memo)) and re.fullmatch(
            r'(?:まだ)?連絡(?:できずにいる|できずにいます|できていない|できていません)', action):
        name = _RECIPIENT.get(wanted['person'], wanted['person'])
        status = action.replace('います', 'いる').replace('いません', 'いない')
        event = f"{name}に{wanted['want']}ほしかったけれど、{status}"
        return event, f'{name}に連絡を取るうえで、今、何が気になっていますか？', dict(
            task=None, weighed=None, not_yet=True)
    if action and not (difficulty or decision):
        return None
    if decision:
        name = _RECIPIENT.get(decision['person'], decision['person'])
        option = f"{name}に{decision['choice']}か"
        if re.fullmatch(_ALONE_ACT, action):
            scene = f'{option}迷って、{action}'
            act = re.sub(r'^(?:結局|やっぱり)[、，,]?', '', action)
            prompt = f'{option}迷ったとき、{act}決め手は何でしたか？'
            return scene, prompt, dict(task=None, weighed=None, alone=True)
        # The recipient can be shared only across the same explicit act.
        if decision['choice'].startswith('相談') and re.fullmatch(r'(?:結局[、，,]?)?相談した', action):
            action = decision['person'] + 'に相談した'
        else:
            return None
    subject = difficulty['subject'] if difficulty else ''
    if difficulty and re.fullmatch(_ALONE_ACT, action):
        focus = subject + ('について' if action.endswith('調べた') else 'を')
        act = re.sub(r'^(?:結局|やっぱり)[、，,]?', '', action)
        event = focus + act
        return event, f'{event}のはどうしてですか？', dict(task=None, weighed=None, alone=True)
    request = _HELP_ACT.fullmatch(action or memo)
    if not request:
        return None
    who = request['person']
    recipient = _RECIPIENT.get(who, who)
    act = request['act'].replace('頼みました', '頼んだ').replace('聞きました', '聞いた').replace('ました', 'た')
    if subject and re.search(r'を(?:頼んだ|お願いした)$', act) and not act.startswith(('手伝い', subject)):
        return None
    if act.startswith('聞') and not difficulty:
        return None  # 聞いた on its own can simply mean hearing someone's words.
    when = request['request_date'] + '、' if request['request_date'] else ''
    if difficulty:
        when = memo + ('なとき、' if memo.endswith('不安') else 'とき、')
    if decision:
        when = '迷った末に、'
    focus = f'{recipient}に{act}'
    event = when + focus
    topic = (subject + 'で、') if subject else ''
    if act.endswith('もらった'):
        prompt = f'{topic}{focus}のは、どんなことですか？'
        return event, prompt, dict(task=None, weighed=None, received_help=True)
    if decision:
        prompt = f'{option}迷っていたとき、相談する決め手になったのは何ですか？'
    elif act.startswith(('聞', '相談')):
        about = subject + 'について、' if subject else ''
        prompt = f'{about}{focus}のはどうしてですか？'
    elif act.startswith('助けを'):
        prompt = f'{event}のはどうしてですか？'
    elif act.startswith(('手伝って', '手を貸して', '助けて')):
        prompt = f'{topic}{focus}のはどうしてですか？'
    else:
        prompt = f'{topic}{focus}決め手は何でしたか？'
    return event, prompt, dict(task=None, weighed=None, help_request=who, recipient=recipient, topic=subject, response=act)


# A short scene and a separate action can leave the author's perspective
# open. Bind both entire clauses. No inferred decision from silence, a
# failed attempt or another person's action, and no inferred outcome.
_SETBACK = re.compile(
    _DECISION_SELF + _REQUEST_DATE + rf'(?P<context>{_HELP_TASK}|会議|授業|部活|試合|アルバイト|バイト|実習)で'
    r'(?:失敗|ミスを?)(?:した|しました|してしまった|してしまいました)')
_DISAGREEMENT = re.compile(
    _DECISION_SELF + _REQUEST_DATE + rf'(?P<person>{_ADDRESSEE})と'
    r'(?P<conflict>(?:口論|言い合い|けんか|喧嘩|ケンカ)に(?:なった|なりました)|'
    r'(?:けんか|喧嘩|ケンカ|口論)を?(?:した|しました)|意見が(?:合わなかった|ぶつかった))')
_AFTER_DISAGREEMENT = re.compile(
    _DECISION_SELF + r'(?P<act>(?:先に|自分から|こちらから|私から|まずは?|私が先に|自分から先に)?'
    r'(?:謝った|謝りました|謝ることにした|謝ることにしました|謝罪した|謝罪しました|'
    r'連絡した|連絡しました|話し合いを提案した|話し合いを提案しました))')
_DISTRESS = re.compile(
    _REQUEST_DATE + rf'(?P<person>{_ADDRESSEE})が(?P<state>泣いて|困って|落ち込んで|悩んで|黙り込んで)'
    r'(?:いた|いました)')
_WATCHED = re.compile(
    _DECISION_SELF + r'(?P<act>(?:しばらく|少し|まずは?|ひとまず|そっと|静かに)'
    r'(?:様子を見た|様子を見ました|見守った|見守りました))')
_HELP_REQUESTED = re.compile(
    _DECISION_SELF + _REQUEST_DATE + rf'(?P<person>{_ADDRESSEE})(?:から|に)(?P<task>{_HELP_TASK})を'
    r'手伝って(?P<wish>ほしい|欲しい|くれないか)?と(?P<asked>言われ|頼まれ)(?:た|ました)')
_HELP_REPLY = re.compile(
    _DECISION_SELF + r'(?P<act>手伝うことに(?:した|しました|決めた|決めました)|手伝うと(?:答えた|伝えた)|'
    r'引き受けた|引き受けました|断った|断りました)')
_DECLINED_TODAY = re.compile(
    _INVITATION_SCENE + r'(?P<reply>(?P<today>今日は|今夜は|今日のところは)[、，,]?(?:断った|断りました|遠慮した|遠慮しました))')


def _paired_reply(memo, action):
    if not action and '。' not in memo and '誘われ' in memo:
        # The contrast still has to contain the exact same invitation and reply.
        memo = re.sub(r'(誘われ(?:た|ました))(?:が|けど|けれど)[、，,]?', r'\1。', memo)
    if not action and memo.count('。') == 1:
        memo, action = (part.strip() for part in memo.split('。'))
    if not action:
        return None
    if setback := _SETBACK.fullmatch(memo):
        request = _HELP_ACT.fullmatch(action)
        if not request or request['request_date'] or not request['act'].startswith(('相談', '助けを')):
            return None
        person = request['person']
        who = _RECIPIENT.get(person, person)
        act = request['act'].replace('しました', 'した').replace('ました', 'た')
        context = memo.replace('しました', 'した').replace('しまいました', 'しまった')
        event = f'{context}とき、{who}に{act}'
        return event, f'{event}のはどうしてですか？', dict(
            task=None, weighed=None, help_request=person, recipient=who, topic=setback['context'], response=act)

    if (scene := _DISAGREEMENT.fullmatch(memo)) and (reply := _AFTER_DISAGREEMENT.fullmatch(action)):
        conflict = scene['conflict'].replace('なりました', 'なった').replace('しました', 'した')
        situation = 'と' + conflict
        choice = reply['act'].replace('謝りました', '謝った').replace('しました', 'した')
    elif (scene := _DISTRESS.fullmatch(memo)) and (reply := _WATCHED.fullmatch(action)):
        situation = f"が{scene['state']}いた"
        choice = reply['act'].replace('見ました', '見た').replace('見守りました', '見守った')
    elif (scene := _HELP_REQUESTED.fullmatch(memo)) and (reply := _HELP_REPLY.fullmatch(action)):
        situation = f"から{scene['task']}を手伝って{scene['wish'] or ''}と{scene['asked']}た"
        choice = _plain_invitation_reply(reply['act'])
    elif (scene := _DECLINED_TODAY.fullmatch(memo + '。' + action)) and scene['reply'] == action:
        # The reply happened today. The invitation may have been earlier.
        name = _RECIPIENT.get(scene['person'], scene['person'])
        if scene['request_date'] or _INVITATION_MODIFIER.fullmatch(scene['outing']):
            date = scene['request_date'] + '、' if scene['request_date'] else ''
            invitation = f"{date}{name}から{scene['outing']}に誘われて、"
        else:
            invitation = f"{name}からの{scene['outing']}の誘いを"
        choice = _plain_invitation_reply(action)
        event = invitation + choice
        return event, f'{event}のは、どうしてですか？', dict(
            task=None, weighed=None, paired=True, today=scene['today'])
    else:
        return None
    date = scene['request_date'] + '、' if scene['request_date'] else ''
    name = _RECIPIENT.get(scene['person'], scene['person'])
    if scene['person'] in ('子ども', '子供'):
        name = scene['person']
    event = f'{date}{name}{situation}とき、{choice}'
    return event, f'{event}のはどうしてですか？', dict(task=None, weighed=None, paired=True)


def _request_context_question(reply, choice):
    sudden = reply['before_person'] or reply['before_task']
    if not sudden and not reply['contrast'] and not reply['writer']:
        return None
    when = reply['request_date'] + '、' if reply['request_date'] else ''
    who = reply['person'] + 'から' if reply['person'] else ''
    scene = f"{when}{who}{sudden or ''}{reply['occasion'] or ''}{reply['task']}を頼まれたとき"
    if (reply['contrast'] or reply['writer']) and reply['weighed']:
        choice = reply['weighed'] + '末に' + choice
    return f'{scene}、{choice}のはどうしてですか？'


# Keep the writer's request and the consultation they received distinct.
# Only the latter contains the writer's choice of how to listen.
_OWN_CONSULTATION = re.compile(
    rf'(?:(?:私|わたし|自分|僕|ぼく)(?:が|は|から)[、，,]?)?'
    rf'(?:(?P<before>{_NAMED_SUBJECT})(?:について|のことで)[、，,]?)?'
    rf'(?P<person>{_CONSULT_PARTICIPANT})に[、，,]?'
    rf'(?(before)|(?P<topic>{_NAMED_SUBJECT})(?:について|のことで|の))相談を?(?:した|しました)'
    rf'(?:。(?:同じ)?(?P=person)[はが][、，,]?(?P<reply>'
    rf'{_ADVICE}を?(?:した|しました|してくれた|してくれました)|'
    rf'(?:{_LISTEN_HOW})?話を(?:{_LISTEN_HOW})?(?:聞|聴)(?:いた|きました|いてくれた|いてくれました)))?')
_TURN_BREAK = re.compile(r'(?:。\s*|(?<=た)(?:後|あと)[、，,]?|(?<=相談し)[、，,](?=その後|今度は|次に|次は))'
                         r'(?P<link>(?:その後|そのあと|次に|続いて)[、，,]?)?'
                         r'(?P<switch>(?:今度は|次は|逆に|反対に)[、，,]?)?')


_INLINE_TURN = re.compile(
    r'(?:(?<=た)(?:後|あと)で?[、，,]?|(?<=相談し)[、，,](?=その後|今度は|次に|次は|続いて|最後))(?=[^。]*相談)')
_TURN_MARKER = re.compile(
    r'(?:(?:(?:最初|初め|はじめ)[はに]|先に|まずは?|その後|そのあと|(?:その)?次に|続いて|それから|最後に|最後は)[、，,]?)?'
    r'(?:(?:今度は|次は|逆に|反対に|(?P<again>再び|また|もう一度))[、，,]?)?')
_LISTENING_REASON = (
    r'(?:(?:自分の)?(?:考え|意見)を押し(?:付け|つけ)たくなかった|'
    r'(?:(?:本人|相手)に)?(?:自分で)?(?:考え|決め)て(?:ほ|欲)しかった|'
    r'(?:相手|本人)の(?:気持ち|考え|意見)を大切にしたかった|'
    r'(?:相手|本人)が自分で(?:考える|決める)余地を残したかった|'
    r'(?:ただ)?話を聞いて(?:ほ|欲)しいと(?:言われた|頼まれた))')
_REASON_BEFORE_LISTENING = re.compile(
    rf'(?P<scene>.+(?:。|[てりとき時][、，,]){_DECISION_SELF})(?P<reason>{_LISTENING_REASON})(?:ので|から)[、，,]?(?P<action>[^。]+)')
_REASON_AFTER_LISTENING = re.compile(
    rf'(?P<scene>.+た)(?:のは[、，,]?|。)(?P<reason>{_LISTENING_REASON})から(?:です|だ)?')


def _listening_turn(text, turns=(), *, again=False):
    # Only a reason inside this same turn can close its decision. Do not
    # move a reason across a change of speaker, even for identical actions.
    before = _REASON_BEFORE_LISTENING.fullmatch(text)
    after = _REASON_AFTER_LISTENING.fullmatch(text)
    if before:
        text = before['scene'] + before['action']
    elif after:
        text = after['scene']
    text = re.sub(rf'^({_CONSULT_PARTICIPANT})が(?:私|わたし|僕|ぼく)に[、，,]?', r'\1が', text)
    reason = (before or after)['reason'] if before or after else None
    returned = _RETURN_TOPIC.match(text)
    repeated = _REVISITED_SUBJECT.match(text) if again else None
    if returned or repeated:
        # A topic can recur without naming the person who is now speaking.
        # Use only the return and the written action, never supply a speaker.
        subject = (returned or repeated)['subject']
        if returned and turns and subject in ('最初', '初め', 'はじめ'):
            subject = turns[0].subject
        previous = [t for t in turns if t.subject == subject]
        if len(previous) != 1 or previous[0].writer_asked or turns[-1].subject == subject:
            return None
        if returned:
            passive = _ANOTHER_REQUEST.match(text, returned.end())
            offset = (passive or returned).end()
            occasion = f'{subject}の話に戻ったとき、'
            if passive:
                occasion = f'{subject}の話に戻って相談を受けたとき、'
        else:
            offset = repeated.end()
            occasion = f'{subject}について再び相談を受けたとき、'
        response = _RETURN_RESPONSE.fullmatch(text[offset:])
        if not response or not _open_listener_response(response):
            return None
        act = _listening_response(response)
        scene = occasion + act
        prompt = f'{occasion}ご自身が{act}のはどうしてですか？'.replace('ご自身が自分の意見', 'ご自身が意見')
        detail = dict(task=None, weighed=None, consultation='相手', topic=subject + 'の',
                      response=act, returning=occasion)
        return scene, detail['topic'], None, reason, None if reason else (scene, prompt, detail)
    if turns:
        # Do not guess what 「同じ件」 refers to across competing subjects.
        shared = re.match(rf'(?P<person>{_CONSULT_PARTICIPANT})からも?(?:同じ件で|同じ(?:こと|件)について)(?=相談)', text)
        if shared:
            if (turns[-1].writer_asked or not turns[-1].person
                    or any(t.subject != turns[-1].subject for t in turns)):
                return None
            text = shared['person'] + 'から' + turns[-1].subject + 'について' + text[shared.end():]
        else:
            text = re.sub(rf'^({_CONSULT_PARTICIPANT})からも', r'\1から', text)
    event = _focused_listener(text, '')
    if not event:
        return None
    scene, prompt, detail = event
    topic = detail.get('about') or detail.get('topic')
    if not topic or not topic.endswith(('について', 'の')):
        return None
    prompt = prompt.replace('とき、', 'とき、ご自身が', 1).replace('ご自身が自分の意見', 'ご自身が意見')
    return scene, topic, detail['consultation'], reason, None if reason else (scene, prompt, detail)


def _writer_consultation(asked, *, contrast=True):
    person = _RECIPIENT.get(asked['person'], asked['person'])
    heard = (asked['reply'] or '').replace('しました', 'した').replace('きました', 'いた').replace('くれました', 'くれた')
    topic = asked['before'] or asked['topic']
    own = f'{topic}について{person}に相談した'
    if heard:
        own += ('ときは、' if contrast else 'とき、') + f'{person}が{heard}'
    elif contrast:
        own = f'{topic}については、{person}に相談した'
    return own, topic


class _ConsultationTurn(NamedTuple):
    marker: str
    scene: str
    writer_asked: bool
    person: str | None
    topic: str
    position: int
    reason: str | None
    open_choice: tuple | None
    statements: tuple[tuple[str, str], ...] = ()
    reworded: tuple[int, ...] = ()

    @property
    def subject(self):
        if self.writer_asked:
            return self.topic
        # 「仕事の相談」and「仕事について相談」refer to the same subject.
        return self.topic.removesuffix('について') if self.topic.endswith('について') else self.topic[:-1]


_SHARED_CONSULTATION = re.compile(
    rf'{_DECISION_SELF}(?P<one>{_CONSULT_PARTICIPANT})と(?P<two>{_CONSULT_PARTICIPANT})から[、，,]?'
    rf'(?P<subject>{_NAMED_SUBJECT})(?:について|のことで)(?:それぞれ)?相談(?:された|を受けた|されました|を受けました)')
_SHARED_ACTION = re.compile(
    rf'{_DECISION_SELF}(?P<person>{_CONSULT_PARTICIPANT})(?:には|の(?:とき|時)は|の相談では)[、，,]?')


def _shared_consultation(lines):
    # One joint introduction must be followed by one explicitly labelled
    # action per person. Match by name, not by the order in the introduction.
    if len(lines) != 3 or not (pair := _SHARED_CONSULTATION.fullmatch(lines[0][1])):
        return None
    people = {pair['one'], pair['two']}
    turns = []
    for position, action in lines[1:]:
        label = _SHARED_ACTION.match(action)
        if not label or label['person'] not in people:
            return None
        person = label['person']
        people.remove(person)
        # Apply the existing listener grammar to the explicitly shared
        # subject. Retain the actual action span for answer binding.
        scene = f'{person}から{pair["subject"]}について相談された。'
        heard = _listening_turn(scene + action[label.end():])
        if not heard:
            return None
        text, topic, _, reason, choice = heard
        turns.append(_ConsultationTurn('', text, False, person, topic, position, reason, choice))
    return turns


_SPEAKER_LABEL = re.compile(rf'(?:{_CONSULT_PARTICIPANT}|私|わたし|僕|ぼく)[：:]')
_SPEAKER_LINE = re.compile(rf'(?P<who>{_CONSULT_PARTICIPANT})[：:] *(?P<words>[^「」『』：:。！？!?\r\n]{{1,42}})')
_DIRECT_REQUEST = re.compile(r'(?:ほ|欲)し(?:い|かった)|ください|頼む|お願い|(?:い|要)らな(?:い|かった)|求めて|聞いて$|して$')


_REPHRASED = ('言い換えた', '言い直した', '言い換えました', '言い直しました')
_SAID = r'(?:言った|話した|言いました|話しました|繰り返した|繰り返しました|' + '|'.join(_REPHRASED) + ')'
_SPOKEN = r'「(?P<words>[^「」『』：:。！？!?\r\n]{1,42})」'
_ATTRIBUTION = rf'(?P<who>{_CONSULT_PARTICIPANT})'
_SPEECH_SEQUENCE = r'(?:(?:最初に|次に|続いて|最後に|もう一度|再び|また)[、，,]?)'
_SPEAKER_FIRST = re.compile(rf'{_ATTRIBUTION}(?P<link>[はがも])[、，,]?{_SPEECH_SEQUENCE}?{_SPOKEN}と{_SAID}')
_SPEAKER_LAST = re.compile(rf'{_SPOKEN}と{_ATTRIBUTION}(?P<link>[がも]){_SAID}')
_EXPLAINED_SPEAKER = re.compile(
    rf'{_SPOKEN}(?:と|。そう)(?:言った|話した)のは{_ATTRIBUTION}(?:だった|でした)')


_SPEAKER_CHANGE = re.compile(
    rf'(?P<marker>(?:再)?訂正(?:して)?[：:。、，,]?)?'
    rf'(?:{_SPOKEN}(?:と(?:言った|話した)のは|の発言者は)|(?P<ordinal>最初|直前|[一二三四五六七八1-8](?:つ|番)目)の発言者?は|'
    rf'(?P<single>そう(?:言った|話した)のは|発言者は))'
    rf'(?:(?P<previous>{_CONSULT_PARTICIPANT})(?:ではなく|じゃなく)[、，,]?)?'
    rf'{_ATTRIBUTION}(?:だった|でした)')


def _correct_speaker(statements, change):
    # A speaker correction is not a new utterance. Match one previous
    # occurrence or an explicit position. Identical words are ambiguous
    # even if changing one speaker would conveniently complete the pair.
    if not statements:
        return False
    if change['single']:
        if len(statements) != 1:
            return False
        index = 0
    elif ordinal := change['ordinal']:
        if ordinal in ('最初', '直前'):
            index = 0 if ordinal == '最初' else len(statements) - 1
        else:
            index = int(ordinal[0]) - 1 if ordinal[0].isdigit() else '一二三四五六七八'.index(ordinal[0])
        if index >= len(statements):
            return False
    else:
        matches = [i for i, (_, words) in enumerate(statements) if words == change['words']]
        if len(matches) != 1:
            return False
        index, = matches
    old, words = statements[index]
    if change['who'] == old or change['previous'] not in (None, old):
        return False
    statements[index] = change['who'], words
    return True


def _spoken_consultation(source):
    # Bind only an identified speaker to each whole utterance. Never
    # infer the next speaker from an earlier attribution or turn order.
    lines = re.split(r'。\s*', source)
    shared = _SHARED_CONSULTATION.fullmatch(lines[0])
    # A correction may be appended after the writer's action. Leave the
    # action at its original position and retain the correction as evidence.
    changes = []
    while lines and (change := _SPEAKER_CHANGE.fullmatch(lines[-1])):
        detached = len(lines) > 1 and lines[-2] in ('訂正', '再訂正')
        if not (change['marker'] or change['previous'] or detached):
            break
        changes.append(change)
        del lines[-(1 + int(detached)):]
    end = len(lines) - (2 if shared else 1)
    if not 2 <= end <= 17:
        return None
    statements = []
    also = []
    reworded = []
    index = 1
    while index < end:
        # 「また」「もう一度」 inside a quote belong to the speaker.
        # Dropping them can even bind a correction to a different quote.
        line = re.sub('^' + _SPEECH_SEQUENCE, '', lines[index], count=1)
        index += 1
        if line in ('訂正', '再訂正') and index < end:
            line += '。' + lines[index]
            index += 1
        change = _SPEAKER_CHANGE.fullmatch(line)
        if change and (change['marker'] or change['previous']):
            if not _correct_speaker(statements, change):
                return None
            continue
        match = (_SPEAKER_FIRST.fullmatch(line) or _SPEAKER_LAST.fullmatch(line)
                 or _EXPLAINED_SPEAKER.fullmatch(line))
        if not match and index < end:
            match = _EXPLAINED_SPEAKER.fullmatch(line + '。' + lines[index])
            index += 1
        if not match:
            return None
        if line.endswith(_REPHRASED):
            reworded.append(len(statements))
        if match.groupdict().get('link') == 'も':
            also.append(len(statements))
        statements.append((match['who'], match['words']))
    for change in reversed(changes):
        if not _correct_speaker(statements, change):
            return None
    # Check も against the corrected speakers, not the superseded labels.
    for i in also:
        who, words = statements[i]
        if not any(other != who and previous == words for other, previous in statements[:i]):
            return None
    reworded = tuple(i for i in reworded if any(person == statements[i][0] for person, _ in statements[:i]))
    if shared:
        return _shared_statements(lines[0], lines[end:], len(lines) - 1, statements, reworded)
    heard = _listening_turn(lines[0] + '。' + lines[-1])
    if not heard or any(person != heard[2] for person, _ in statements):
        return None
    # Recognise a repeated wording and an explicit return to it. An
    # intervening request still closes the choice, even if later omitted.
    # A speaker may also end on an explicit rephrasing. Merely recording
    # two different statements does not make the latter a correction.
    if len(statements) > 1 and statements[0] != statements[-1] and not (
            len(statements) == 2 and reworded == (1,)):
        return None
    scene, topic, who, reason, choice = heard
    if any(_DIRECT_REQUEST.search(words) for _, words in statements):
        choice = None
    return [_ConsultationTurn('', scene, False, who, topic, end, reason, choice, tuple(statements), reworded)]


def _quoted_consultation(source):
    # Consecutive labelled quotations may also share one pair of brackets.
    # Keep every original position, and require a separate unquoted action.
    if len(source) > 320 or '「' not in source or '」' not in source:
        return None
    if spoken := _spoken_consultation(source):
        return spoken
    before, _, rest = source.partition('「')
    block, _, after = rest.rpartition('」')
    statements = []
    for line in re.split(r'」。?「|。', block.removesuffix('。')):
        match = _SPEAKER_LINE.fullmatch(line.strip())
        if not match:
            return None
        statements.append((match['who'], match['words']))
    if len(statements) < 2:
        return None
    fields = [part.strip() for part in after.removeprefix('。').split('。')]
    intro = before.removesuffix('。') if before else fields.pop(0)
    if len(fields) != 2:
        return None
    # The closing quote may share an evidence span with the first action.
    # Do not shift its index or turn any quoted line into the user's choice.
    return _shared_statements(intro, fields, source.count('。'), statements)


def _shared_statements(intro, fields, end, statements, reworded=()):
    turns = _shared_consultation([(0, intro), (end - 1, fields[0]), (end, fields[1])])
    if not turns or {who for who, _ in statements} != {t.person for t in turns}:
        return None
    # A direct request in one person's words cannot close the other
    # person's choice. Do not request clues for an explicitly stated wish.
    explicit = {who for who, words in statements if _DIRECT_REQUEST.search(words)}
    turns = [t._replace(open_choice=None) if t.person in explicit else t for t in turns]
    turns[0] = turns[0]._replace(statements=tuple(statements), reworded=reworded)
    return turns


def consultation_turns(source):
    # Keep the original sentence offsets for evidence binding. No unparsed
    # sentence, unexplained actor change or third party is silently skipped.
    if '相談' not in source or len(source) > 320:
        return None
    if '「' in source:
        return _quoted_consultation(source)
    # Adjacent turns may share one source span, e.g. 相談したあと、…相談された.
    # Keep that span's original index for both parts, never invent evidence.
    lines = []
    for position, sentence in enumerate(re.split(r'。\s*', source)):
        offset = 0
        for boundary in _INLINE_TURN.finditer(sentence):
            part = sentence[offset:boundary.start()]
            lines.append((position, part + 'た' if part.endswith('相談し') else part))
            offset = boundary.end()
        lines.append((position, sentence[offset:]))
    if shared := _shared_consultation(lines):
        return shared
    if source.count('相談') < 2:
        return None
    starts = [i for i, (_, line) in enumerate(lines)
              if '相談' in line or _RETURN_TOPIC.match(line, _TURN_MARKER.match(line).end())]
    if not starts or starts[0] or any(line.count('相談') > 1 for _, line in lines):
        return None
    turns = []
    for start, end in zip(starts, [*starts[1:], len(lines)]):
        text = '。'.join(line for _, line in lines[start:end])
        lead = _TURN_MARKER.match(text)
        marker = lead.group()
        text = text[lead.end():]
        repeated = lead['again'] and _REVISITED_SUBJECT.match(text)
        if repeated:
            marker = marker[:lead.start('again')]
        if not marker and start and lines[start][0] == lines[start - 1][0]:
            marker = 'その後、'
        asked = _OWN_CONSULTATION.fullmatch(text)
        if asked:
            scene, topic = _writer_consultation(asked, contrast=False)
            person, reason, choice = asked['person'], None, None
        elif listened := _listening_turn(text, turns, again=bool(repeated)):
            scene, topic, person, reason, choice = listened
        else:
            return None
        turns.append(_ConsultationTurn(marker, scene, bool(asked), person, topic, lines[end - 1][0], reason, choice))
    # Preserve earlier alternating conversations. Independent speakers need
    # a common subject or an unambiguous return to a previously heard topic.
    if (len(turns) >= 3 and len({t.person for t in turns}) == 1
            and all(left.writer_asked != right.writer_asked for left, right in zip(turns, turns[1:]))):
        return turns
    speakers = {}
    for turn in turns:
        if not turn.person:  # a validated return without a named speaker
            return turns
        if not turn.writer_asked:
            speakers.setdefault(turn.subject, set()).add(turn.person)
    if any(len(people) > 1 for people in speakers.values()):
        return turns


def _repeated_exchange(source):
    turns = consultation_turns(source)
    if not turns:
        return None
    # Focus on the most recent open listening choice. Name the occurrence
    # when even person, topic and direction repeat in the same conversation.
    for index in reversed(range(len(turns))):
        turn = turns[index]
        if not turn.open_choice:
            continue
        scene, prompt, detail = turn.open_choice
        similar = [i for i, row in enumerate(turns) if not row.writer_asked
                   and row.person == turn.person and row.subject == turn.subject]
        occurrence = ''
        if (len(similar) == 2 and index == similar[-1] and '再び' in turn.marker
                and any(t.person != turn.person and t.subject == turn.subject for t in turns)):
            # The second request by one participant can be the third overall.
            occurrence = '再び'
        elif len(similar) > 1:
            occurrence = '最初に' if index == similar[0] else f'{similar.index(index) + 1}回目に'
        context = dict(turns=turns, focus=index, topic=turn.topic, occurrence=occurrence,
                       span_count=source.count('。') + 1,
                       returning=detail.get('returning'))
        return scene, occurrence + prompt, dict(detail, exchange=context, choice_index=turn.position)


_CONSULTATION_ORDINAL = re.compile(r'(?:(?P<ordinal>[一二三四1234])(?:度|回)目[はにも]?|最初に|もう一度|再び|再度|次に|最後に)[、，,]?')
_SAME_REQUEST = re.compile(
    rf'{_DECISION_SELF}(?P<person>{_CONSULT_PARTICIPANT})に同じ(?:件で|件について|ことについて)相談(?:した|しました)')
_DECISION_DIRECTION = {
    '引き受ける': 1, '引き受けない': -1, '断る': -1,
    '参加する': 2, '出席する': 2, '参加しない': -2, '参加を見送る': -2, '欠席する': -2,
}
_REVISED_DECISION = re.compile(
    _DECISION_SELF + r'(?P<revision>(?:(?:もう一度|再び|改めて|さらに|再度)[、，,]?)?'
    r'(?:(?:(?:(?:先ほど|前|先|直前|当初)の)?判断を)?再?訂正し(?:て)?|考え直して))?[、，,]?'
    r'(?:(?P<reason>[^。「」『』、，,]{1,42}(?:た|ない))(?:ので|から)[、，,]?)?'
    r'(?:今回は)?(?P<choice>' + '|'.join(_DECISION_DIRECTION) + r')'
    r'(?:(?:ことに(?:し|決め)|と決め)|(?P<corrected>(?:ことに|と)訂正し))(?:た|ました)')
_KEPT_DECISION = re.compile(_DECISION_SELF + r'(?:その)?判断(?:は|を)変え(?:なかった|ませんでした)')


_NAMED_CHOICE = re.compile(
    r'(?:私|わたし|僕|ぼく)[はが][、，,]?(?:(?P<reason>[^。「」『』、，,]{1,42}(?:た|ない))(?:ので|から)[、，,]?)?'
    rf'(?P<subject>{_NAMED_SUBJECT})(?P<link>を|に|への)(?P<choice>.+)')
_NAMED_REVISION = re.compile(
    rf'{_DECISION_SELF}(?P<subject>{_NAMED_SUBJECT})の判断を(?P<again>もう一度|再度|再)?訂正し(?:て)?[、，,]?(?P<choice>.+)')


def _decision_particle(choice):
    if abs(_DECISION_DIRECTION[choice]) == 1 or choice == '欠席する':
        return 'を'
    return 'への' if choice == '参加を見送る' else 'に'


def _selective_revision(lines, trailing):
    # Each correction updates only its explicitly named decision.
    # Keep original positions: even identical final verbs can describe
    # different choices. A bare 「訂正」 cannot disambiguate the target.
    from .cores.analysis.ordinary_choice_evidence import _OTHER_ACTOR

    consultation = _OWN_CONSULTATION.fullmatch(lines[0])
    offset = int(bool(consultation))
    decisions = {}
    revisions = {}
    reasons = {}
    for index, line in enumerate(lines[offset:], offset):
        correction = _NAMED_REVISION.fullmatch(line)
        named = correction or _NAMED_CHOICE.fullmatch(line)
        if not named or not (choice := _REVISED_DECISION.fullmatch(named['choice'])):
            return None
        if choice['corrected'] or choice['revision'] or (not correction and choice['reason']):
            return None
        subject = named['subject']
        direction = _DECISION_DIRECTION[choice['choice']]
        if correction:
            if (subject not in decisions or (correction['again'] and subject not in revisions)
                    or direction != -decisions[subject][0]):
                return None
            revisions[subject] = revisions.get(subject, 0) + 1
            # Drop the old reason even if this choice later returns.
            reasons.pop(subject, None)
        else:
            link = _decision_particle(choice['choice'])
            # Keep accepting に欠席する from an existing record, but use
            # を欠席する in our own wording.
            links = (link, 'に') if choice['choice'] == '欠席する' else (link,)
            if subject in decisions or len(decisions) == 2 or named['link'] not in links:
                return None
        reason = choice['reason'] if correction else named['reason']
        if reason:
            if _OTHER_ACTOR.search(reason) or authored_decision_reason(reason + 'から') != reason:
                return None
            reasons[subject] = reason
        decisions[subject] = direction, choice, index
    # Two corrections may belong to one topic or to two named topics.
    # The latter need not be repeated yet again to identify both choices.
    if len(decisions) != 2 or sum(revisions.values()) < 2:
        return None
    # Stop if a trailing explanation cannot be bound to a revised choice.
    # Prefer the most recent open one. Keep the other decision and reason.
    newest = max(revisions, key=lambda subject: decisions[subject][2])
    if trailing:
        if (newest in reasons or decisions[newest][2] != len(lines) - 1
                or _OTHER_ACTOR.search(trailing)
                or any(subject != newest and subject in trailing for subject in decisions)):
            return None
        reasons[newest] = trailing
    focus = max(revisions, key=lambda subject: (subject not in reasons, decisions[subject][2]))
    _, latest, position = decisions.pop(focus)
    other, (_, unchanged, _) = decisions.popitem()
    link = _decision_particle(unchanged['choice'])
    preserved = f'{other}{link}{unchanged["choice"]}ことにした'
    action = latest['choice'] + 'ことにした'
    event = f'{focus}について、最終的に{action}'
    context = ''
    if consultation:
        context, _ = _writer_consultation(consultation, contrast=False)
        event = f'{context}あと、最終的に{focus}{_decision_particle(latest["choice"])}{action}'
    return event, f'{event}のはどうしてですか？', dict(
        revised_choice=True, subject=focus, response=action, preserved=preserved, revisions=revisions[focus],
        consultation_context=context, other_revisions=revisions.get(other), other_subject=other,
        named_response=focus + _decision_particle(latest['choice']) + action,
        preserved_reason=reasons.get(other), reason=reasons.get(focus), choice_index=position,
        exchange=dict(span_count=len(lines) + int(bool(trailing))))


def _revised_consultation(source):
    # Track each consultation and its decision independently. A later
    # confirmation keeps the correction at the original action's position.
    if len(source) > 320 or not re.search(r'訂正|考え直して', source):
        return None
    lines = re.split(r'。\s*', source)
    if not 4 <= len(lines) <= 12:
        return None
    trailing = authored_decision_reason(lines[-1])
    if trailing:
        lines.pop()
    if 'の判断を' in source and (revised := _selective_revision(lines, trailing)):
        return revised
    who = topic = previous = current = None
    count = revisions = index = 0
    while index < len(lines):
        # A second correction need not imply a second conversation.
        # Always bind the answer to the exact final decision span.
        decision = _REVISED_DECISION.fullmatch(lines[index])
        standalone = bool(decision)
        if not standalone:
            request = lines[index]
            count += 1
            if count > 4 or index + 1 >= len(lines):
                return None
            if marker := _CONSULTATION_ORDINAL.match(request):
                if not marker['ordinal'] and marker[0].startswith('最初に') != (index == 0):
                    return None
                if marker['ordinal'] and marker['ordinal'] not in (str(count), '一二三四'[count - 1]):
                    return None
                request = request[marker.end():]
            asked = _OWN_CONSULTATION.fullmatch(request)
            if asked:
                subject = asked['before'] or asked['topic']
            elif index and (asked := _SAME_REQUEST.fullmatch(request)):
                subject = topic
            else:
                return None
            if index and (who, topic) != (asked['person'], subject):
                return None
            who, topic = asked['person'], subject
            index += 1
            if current and _KEPT_DECISION.fullmatch(lines[index]):
                index += 1
                continue
            decision = _REVISED_DECISION.fullmatch(lines[index])
        if not decision:
            return None
        direction = _DECISION_DIRECTION[decision['choice']]
        if decision['revision'] or decision['corrected']:
            # An explicit reference to an older choice cannot supersede
            # the latest one. A re-correction requires a prior correction.
            if (previous != -direction or (revisions and '当初の' in decision[0])
                    or (not revisions and '再訂正' in decision[0])):
                return None
            current = index, count, decision
            revisions += 1
        elif standalone:
            return None
        else:
            current = None
        previous = direction
        index += 1
    if not current:
        return None
    position, number, decision = current
    if trailing and (decision['reason'] or number != count):
        return None
    person = _RECIPIENT.get(who, who)
    act = decision['choice'] + 'ことにした'
    when = f'{number}回目の相談をしたあと' if number > 1 else '相談したあと'
    # Keep the wording of already issued one-decision-per-call questions.
    final = '最終的に' if revisions > 1 and position + 1 > 2 * number else ''
    event = f'{person}に{topic}について{when}、{final}{act}'
    return event, f'{event}のはどうしてですか？', dict(
        revised_choice=True, recipient=person, subject=topic, response=act, count=count,
        revision_number=number, revisions=revisions, reason=decision['reason'] or trailing, choice_index=position,
        exchange=dict(span_count=len(lines)))


_DISCUSSION = re.compile(
    rf'{_DECISION_SELF}(?P<one>{_CONSULT_PARTICIPANT})と(?P<two>{_CONSULT_PARTICIPANT})と[、，,]?'
    rf'(?P<subject>{_NAMED_SUBJECT}|[一-鿿々]{{1,5}}(?:つき|づくり|え|い|め|み|き)[一-鿿々]{{1,5}})について(?P<verb>話し合った|話した|相談した)')
_DISCUSSION_WORDS = re.compile(
    rf'(?:(?P<who>{_CONSULT_PARTICIPANT})[：:] *)?(?P<words>[^「」『』：:。！？!?\r\n]{{1,42}})')


def _discussion_choice(source):
    """Do not infer the owner of '私' inside unlabelled dialogue."""
    if len(source) > 320 or '「' not in source:
        return None
    intro, _, rest = source.partition('。')
    meeting = _DISCUSSION.fullmatch(intro)
    if not meeting or meeting['one'] == meeting['two']:
        return None
    quotes, _, action = rest.rpartition('。')
    if not quotes.startswith('「') or not quotes.endswith('」') or not re.match(r'(?:私|わたし|僕|ぼく)[はが]', action):
        return None
    decision = _REVISED_DECISION.fullmatch(action)
    if not decision or any(decision[k] for k in ('revision', 'corrected', 'reason')):
        return None
    utterances = re.split(r'」。?「|。', quotes[1:-1].removesuffix('。'))
    if not 2 <= len(utterances) <= 8:
        return None
    for line in utterances:
        match = _DISCUSSION_WORDS.fullmatch(line.strip())
        if (not match or match['who'] not in (None, meeting['one'], meeting['two'])
                or _DIRECT_REQUEST.search(match['words'])):
            return None
    people = 'と'.join(_RECIPIENT.get(meeting[k], meeting[k]) for k in ('one', 'two'))
    subject = meeting['subject']
    act = decision['choice'] + 'ことにした'
    event = f'{subject}について、ご自身が{act}'
    return event, f'{event}のはどうしてですか？', dict(
        discussion=meeting['verb'], recipient=people, subject=subject, response=act,
        choice_index=source.count('。'), exchange=dict(span_count=source.count('。') + 1))


class DelayedWorkReply(NamedTuple):
    request: re.Match
    hold: str
    hold_reason: str | None
    when: str
    choice: str
    choice_reason: str | None
    hold_index: int
    choice_index: int


_BEFORE_HOLD = re.compile(_DECISION_SELF + _REQUEST_WITH_DATE + r'(?:て[、，,]?|[、，,]|(?:た|ました)。\s*)')
_STATED_REASON = r'(?:(?P<reason>[^、，,。「」『』！？!?\r\n]{1,56}(?:た|ない))(?:ので|から)[、，,]?)?'
_OTHER_REPLY = re.compile(
    rf'(?:{_REQUEST_PERSON})[はがも]|保留|引き受け|断った|断る|訂正|撤回|取り消|取消|見送|承諾|頼まれ|依頼され|お願いされ')
_HOLD_THEN = re.compile(
    _DECISION_SELF + _STATED_REASON +
    r'(?P<hold>(?:(?:その場|その日)では[、，,]?)?(?:(?:一度|いったん|一旦)[、，,]?)?'
    r'(?:返事|返答|回答)(?:を|は)(?:一度|いったん|一旦)?保留し)'
    r'(?:(?:た|ました)。\s*|て(?:から)?[、，,]?|[、，,])')
_LATER_REPLY = re.compile(
    r'(?P<when>翌日|次の日|翌朝|後日|翌週|その後|その日の夜|今日|今朝)(?:に|は)?[、，,]?'
    + _DECISION_SELF + _STATED_REASON + _REPLY_DECISION)


def delayed_work_reply(source):
    """One identified request, a pause and a later choice. Reasons stay on their own action."""
    from .cores.analysis.ordinary_choice_evidence import _OTHER_ACTOR

    if '保留' not in source or len(source) > 260:
        return None
    request = _BEFORE_HOLD.match(source)
    if (not request or not request['person'] or re.search(r'何|誰|仮定|伝聞', request['task'])
            or not (pause := _HOLD_THEN.match(source, request.end()))
            or not (later := _LATER_REPLY.fullmatch(source, pause.end()))):
        return None
    if later['object'] and later['object'] != request['task']:
        return None
    if later['when'] in ('今日', '今朝') and request['request_date'] not in ('昨日', '一昨日', '先日', '先週', '昨夜'):
        return None
    for reason in (pause['reason'], later['reason']):
        if reason and not _ANSWER_EASE.fullmatch(reason) and (
                _OTHER_ACTOR.search(reason) or _OTHER_REPLY.search(reason)
                or authored_decision_reason(reason + 'から') != reason):
            return None
    return DelayedWorkReply(request, _plain_invitation_reply(pause['hold'] + 'た'), pause['reason'],
                            later['when'], _plain_invitation_reply(later['act']), later['reason'],
                            source.count('。', 0, pause.start()), source.count('。', 0, later.start()))


def _paired_work_question(memo, action):
    from .observation_action_context import WorkPair, paired_work_replies

    pair = paired_work_replies(memo, action)
    if not pair:
        return None
    group = pair.group() if isinstance(pair, WorkPair) else pair
    selected = group.focus
    if not selected or selected.reason:
        return None
    task = selected.task
    if group.separate:
        prompt = f'{selected.origin}から頼まれた{task}を{selected.act}のはどうしてですか？'
    elif group.replaced:
        prompt = f'{selected.origin}からの依頼で、{task}を{selected.act}決め手は何でしたか？'
    else:
        count = '三つ' if len(group.choices) == 3 else '二つ'
        prompt = f'{selected.origin}からの{count}の依頼のうち、{task}を{selected.act}のはどうしてですか？'
    focus = selected.origin + 'から' + task if group.separate else task
    return selected.act, prompt, dict(task=task, paired_work=pair, selected=selected, next_request=focus, weighed=None,
                                      choice_index=selected.index,
                                      exchange=dict(span_count=memo.count('。') + action.count('。') + 1 + bool(action)))


def paired_work_answer(event, answer):
    """Require the same requester and decision before attaching the answer."""
    from .cores.analysis.ordinary_choice_evidence import _OTHER_ACTOR
    from .observation_action_context import WorkPair

    pair = event[2]['paired_work']
    group = pair.group() if isinstance(pair, WorkPair) else pair
    selected = event[2]['selected']
    words = answer.strip().rstrip('。．.')
    if _OTHER_ACTOR.search(words):
        return None, False
    for item in group.choices:
        task = re.escape(item.task)
        if group.separate:
            task = rf'(?:{item.origin}からの依頼|{item.origin}から頼まれた{task}|{task})'
        named = re.fullmatch(_DECISION_SELF + rf'(?P<subject>{task}[をは])?{item.act}(?:のは|理由は)[、，,]?(.+)', words)
        if named:
            if not named['subject'] and sum(r.act == item.act for r in group.choices) > 1:
                return None, False
            words = named[2]
            if item.key != selected.key:
                return None, bool(item.reason and item.reason == authored_decision_reason(words))
            break
    other = [r.origin if group.separate else r.task for r in group.choices if r.key != selected.key]
    if (any(t in words for t in other) or group.replaced and group.replaced in words
            or re.search(r'実際は|本当は|仮に|もしも|と聞いた|という話|作り話|架空', words)):
        return None, False
    reason = authored_decision_reason(words)
    if event[0] == '引き受けた' and (_WANTED_WORK.fullmatch(words) or _ROLE_BELIEF.fullmatch(words)):
        reason = words
    elif _OTHER_REPLY.search(words):
        return None, False
    return reason, False


def _paired_work_step(event, answers):
    if not answers or not paired_work_answer(event, answers[0])[0]:
        return None
    task = event[2]['next_request']
    if len(answers) == 1:
        return 'boundary', f'もう一度{task}を頼まれたら、どんなときに返事が変わりそうですか？'
    if len(answers) == 2:
        words = answers[1].strip().rstrip('。．.')
        limit = decision_boundary(event[0], words, True)
        if limit and limit['act'].startswith(('断', '引き受け', '返事を保留')):
            return 'criterion', f'「{words}」とのことですが、{task}を頼まれたとき、何を大切にして返事を決めますか？'
    return None


def _delayed_work_question(source):
    pair = delayed_work_reply(source)
    if not pair or (pair.hold_reason and pair.choice_reason):
        return None
    # Ask about the final decision first. Only go back to the pause when
    # the writer has already explained why they chose their later reply.
    ask_hold = bool(pair.choice_reason)
    request = pair.request
    subject = (request['occasion'] or '') + request['task']
    who = _RECIPIENT.get(request['person'], request['person'])
    focus = pair.hold if ask_hold else pair.choice
    when = pair.when + ('に' if pair.when in ('翌日', '次の日', '翌週', 'その日の夜') else '、')
    date = request['request_date'] + '、' if request['request_date'] else ''
    scene = f'{date}{who}から{subject}を頼まれ'
    prompt = (f'{scene}たとき、{focus}のはどうしてですか？' if ask_hold else
              f'{scene}て返事を保留したあと、{when}{focus}のはどうしてですか？')
    return focus, prompt, dict(task=request['task'], weighed=None, delayed_work=pair,
                               choice_index=pair.hold_index if ask_hold else pair.choice_index,
                               exchange=dict(span_count=source.count('。') + 1))


def other_work_reason(pair, answer):
    """Return the explicitly named other decision's reason and its known value, if any."""
    # Accept only qualifiers belonging to that same reply. A different
    # day, person or task cannot establish that a reason was repeated.
    prefix = (rf'(?:{re.escape(pair.when)}(?:に|は)?[、，,]?)?' if pair.choice_reason
              else r'(?:(?:いったん|一旦|一度)[、，,]?)?')
    named = re.fullmatch(
        _DECISION_SELF + prefix + _DECISION_SELF +
        r'(?P<action>[^。「」『』！？!?、，,\r\n]{2,45})(?:のは|理由は)[、，,]?(?P<because>.+)',
        answer.strip().rstrip('。．.'))
    if not named:
        return None
    other = pair.choice if pair.choice_reason else pair.hold
    if not other.endswith(named['action']) or not re.search(r'保留|引き受け|断っ|断る|承諾', named['action']):
        return None
    return authored_decision_reason(named['because']), pair.choice_reason or pair.hold_reason


def delayed_work_reason(event, answer):
    """Do not move an answer about the other day onto the issued question."""
    from .cores.analysis.ordinary_choice_evidence import _OTHER_ACTOR

    answer = answer.strip().rstrip('。．.')
    if reason := work_reply_reason(event, answer):
        return reason
    if _OTHER_ACTOR.search(answer) or _OTHER_REPLY.search(answer):
        return None
    return authored_decision_reason(answer)


def _consultation_exchange(source):
    if delayed := _delayed_work_question(source):
        return delayed
    if discussion := _discussion_choice(source):
        return discussion
    if revised := _revised_consultation(source):
        return None if revised[2]['reason'] else revised
    if source.count('相談') >= 2 or ('と' in source and 'から' in source) or '「' in source:
        if repeated := _repeated_exchange(source):
            return repeated
    if source.count('相談') != 2 or len(source) > 160:
        return None
    source = re.sub(r'。\s*', '。', source)
    source = re.sub(r'^(?:最初は|最初に|先に|まずは?|はじめに)[、，,]?', '', source)
    for split in _TURN_BREAK.finditer(source):
        left, right = source[:split.start()], source[split.end():]
        if left.count('相談') != 1:
            continue
        if left.endswith('相談し') and split[0][0] in '、，,':
            left += 'た'
        asked = _OWN_CONSULTATION.fullmatch(left)
        first = bool(asked)
        if not asked:
            asked = _OWN_CONSULTATION.fullmatch(right)
        if not asked:
            continue
        listened = _listening_turn(right if first else left)
        if not listened:
            continue
        scene, topic, person, _, choice = listened
        if not choice or asked['person'] != person:
            continue
        _, prompt, detail = choice
        own, own_topic = _writer_consultation(asked)
        # Preserve the position even if the listener then asked for help.
        # The switch can also occur inside a single evidence span.
        target = (source if first else left).count('。')
        link = 'その後、' if split['link'] or not split[0].startswith('。') else '今度は' if split['switch'] else ''
        context = dict(own=own, own_topic=own_topic, first=first, link=link, topic=topic)
        return scene, prompt, dict(detail, exchange=context, choice_index=target)


def completed_reply(memo, action):
    """A stated decision with an open reason. Never promote a request into acceptance."""
    memo = memo.strip().rstrip('。．.！!')
    action = action.strip().rstrip('。．.')
    source = memo + ('。' + action if action else '')
    proposal = _ANOTHER_TIME.fullmatch(source)
    if proposal and (not action or action == proposal['reply']):
        name = _RECIPIENT.get(proposal['person'], proposal['person'])
        date = proposal['request_date'] + '、' if proposal['request_date'] else ''
        response = proposal['reply'].replace('聞きました', '聞いた').replace('ました', 'た')
        scene = f"{date}{name}から{proposal['outing']}に誘われて、{response}"
        return scene, f'{scene}のはどうしてですか？', dict(task=None, weighed=None,
            reschedule=proposal['person'], recipient=name, outing=proposal['outing'], response=response)
    silent = _UNSAID.fullmatch(source)
    if silent and (not action or action == silent['reply']):
        return _unsaid_reply(silent)
    if help_event := _help_scene(memo, action):
        return help_event
    listener = _LISTENER.fullmatch(source)
    if listener and (not action or action == listener['reply']):
        advice = listener['advice']
        response = f'{advice}を控えた' if (listener['held'] or '').startswith('控') else f'{advice}をしなかった'
        if listener['only']:
            how = listener['how'] or ''
            verb = '聴いた' if '聴' in listener['listen'] else '聞いた'
            response = f"{advice}は{listener['only']}{how}話{'だけ' if 'だけ' in listener['listen'] else ''}を{verb}"
        name = _RECIPIENT.get(listener['person'], listener['person'])
        topic = listener['topic'] or ''
        event = f'の{topic}相談を聞い' if listener['heard'] else f'から{topic}相談を受け'
        scene = f"{listener['person']}{event}て、{response}"
        return scene, f'{name}{event}た際、{response}のはどうしてですか？', dict(
            task=None, weighed=None, consultation=listener['person'], topic=listener['topic'], response=response)
    if focused := _focused_listener(source, action):
        return focused
    if pair := _paired_work_question(memo, action):
        return pair
    if exchange := _consultation_exchange(source if memo else action):
        return exchange
    if delayed := _deferred_reply(source, action):
        return delayed
    invite = _INVITATION_DECISION.fullmatch(source)
    if invite and (not action or action == invite['reply']):
        act = _plain_invitation_reply(invite['reply'])
        if invite['request_date'] or _keep_invitation_scene(invite):
            event = focus = outing_choice(invite)
        elif act == '断った':
            event = focus = f"{invite['person']}からの{invite['outing']}の誘いを断った"
        else:
            event = f"{invite['person']}から{invite['outing']}に誘われて、{act}"
            focus = outing_choice(invite)
        if invite['wanted'] and not _INVITATION_MODIFIER.fullmatch(invite['outing']):
            phrase = f"{invite['outing']}に{invite['wanted']}"
            decision = _plain_invitation_reply(invite['act'])
            return event, f'{phrase}けれど、{decision}のはどうしてですか？', dict(task=None, weighed=None)
        if invite['contrast']:
            when = invite['request_date'] + '、' if invite['request_date'] else ''
            name = _RECIPIENT.get(invite['person'], invite['person'])
            context = f"{when}{name}から{invite['outing']}に誘われたとき"
            return event, f'{context}、{act}のはどうしてですか？', dict(task=None, weighed=None, contrast=True)
        if re.fullmatch(_PASS_OUTING, invite['act']):
            return event, f'{focus}のは、どうしてですか？', dict(task=None, weighed=None)
        if act.endswith('ことに決めた') or (invite['named_outing'] and re.fullmatch(_HELD_ACTION, invite['act'])):
            return event, f'{focus}のは、どうしてですか？', dict(task=None, weighed=None)
        return event, f'{focus}とき、何が決め手になりましたか？', dict(task=None, weighed=None)
    if not action and (plan := _PLANNED_ACTIVITY.fullmatch(memo)) and not re.search(r'何|誰|仮定|伝聞', plan['subject']):
        verb = plan['verb'] or {'始め': '始める', '再開し': '再開する', '習い': '習う'}[plan['stem']]
        event = f"{plan['start']}から{plan['subject']}を{verb}"
        prompt = f'{event}とのことですが、何かきっかけがありましたか？'
        return (event + ('予定でいる' if plan['verb'] else ''), prompt,
                dict(task=None, weighed=None, daily=True, planned=plan['subject'] + 'を' + verb))
    cover = _COVER_REQUEST.fullmatch(source)
    if (cover and (not action or action == cover['act'])
            and not re.search(r'何|誰|仮定|伝聞', cover['task'])):
        date = cover['request_date'] + '、' if cover['request_date'] else ''
        request = f"{date}{cover['person']}から{cover['task']}を{cover['wish']}と{cover['asked']}"
        act = _plain_invitation_reply(cover['act'])
        if cover['decision']:
            return (f'{request}て、{act}', f'{request}たとき、{act}決め手は何でしたか？',
                    dict(task=None, weighed=None))
        focus = act.replace('は', 'を')
        return (f'{request}て、{act}', f'{request}たとき、{focus}のはどうしてですか？',
                dict(task=None, weighed=None, cover=cover['task']))
    if paired := _paired_reply(memo, action):
        return paired
    if action and (routine := _ROUTINE.fullmatch(memo)) and (preparation := _routine_preparation(routine, action)):
        return _routine_question(routine, preparation)
    if (action or re.search(r'[。．.]', memo)) and (context := _schedule_with_context(memo, action)):
        return context
    if action and not re.fullmatch(_DECISION_SELF + _REQUEST_WITH_DATE + r'(?:た|ました)', memo):
        return None
    if not action and (daily := daily_decision(source)):
        event = daily['choice'] + daily['ending'] + 'た'
        detail = dict(task=None, weighed=None, daily=True)
        # Keep the original first question when narrowing an already
        # recognised choice to its commute or learning context.
        if (routine := _ROUTINE.fullmatch(source)) and (
                routine['commute'] or routine['journal'] or routine['wake'] or any(routine[key] for key in _SCHEDULE_TOPICS)):
            detail.update(**_routine_details(routine), daily_prompt=True)
        return event, f'「{daily["choice"]}」と決めたのは、どんな理由からですか？', detail
    if not action and (routine := _ROUTINE.fullmatch(source)):
        return _routine_question(routine)
    held = _HELD_REPLY.fullmatch(source)
    if held:
        event = _plain_invitation_reply(held['act'])
        if (held['before_person'] or held['before_task'] or held['short_hold'] or held['contrast'] or held['writer']) and held['task'] and re.search(
                r'何|誰|仮定|伝聞', (held['occasion'] or '') + held['task']):
            return None
        if prompt := _request_context_question(held, event):
            return event, prompt, held
        if held['short_hold']:
            if not held['task']:
                return None
            return event, f"{held['task']}を頼まれて、{event}のはどうしてですか？", held
        if held['task']:
            return event, f"{held['task']}を頼まれたとき、{event}のはどうしてですか？", held
        return event, f'{event}とき、何が決め手になりましたか？', held
    done = _REPLIED.fullmatch(source)
    if (not done or not (done['task'] or done['object'])
            or (done['task'] and done['object'] and done['task'] != done['object'])):
        return None
    task = done['task'] or done['object']
    if re.search(r'何|誰|仮定|伝聞', (done['occasion'] or '') + task):
        return None
    decision = _plain_invitation_reply(done['act'])
    if not done['task'] and ('手伝う' in decision or '承諾' in decision):
        return None
    event = f'{task}を{decision}'
    if prompt := _request_context_question(done, decision):
        return event, prompt, done
    if decision.endswith('ことに決めた'):
        when = f"{done['request_date']}頼まれた" if done['request_date'] else ''
        return event, f'{when}{event}のは、どうしてですか？', done
    if done['request_date']:
        return event, f"{done['request_date']}頼まれた{event}とき、何が決め手になりましたか？", done
    if re.fullmatch(_CHOICE_PAST, done['act']) and not re.match(_REPLY_TIMING, done['act']):
        return event, f'{event}ときの決め手は何でしたか？', done
    return event, f'{event}とき、何が決め手になりましたか？', done


_ROLE_BELIEF = re.compile(
    r'(?P<belief>(?:部下|新人|後輩)なら(?:すぐに?|その場で)?(?:応じる|引き受ける)(?:もの|べき)(?:だ)?)と(?:思った|考えた)')
_WANTED_WORK = re.compile(r'(?:(?:前|以前)から)?(?:一度)?(?:やって|経験して)みたかった(?:仕事|業務|作業)だった')
_ANSWER_EASE = re.compile(
    r'(?P<person>後輩|部下|同僚)が(?P<effect>答え(?:やすく|づらく|にくく)なる(?:かもしれない|かも)?)と(?:思った|考えた)')


def work_reply_reason(event, answer):
    """A direct answer to a particular work request, including a short answer without から."""
    detail = event[2]
    delayed = detail.get('delayed_work') if isinstance(detail, dict) else None
    if delayed:
        detail = delayed.request
    if (isinstance(detail, dict) or not detail['task']
            or (detail['person'] and not re.fullmatch(rf'(?:会社の|職場の)?{_WORK_PERSON}', detail['person']))):
        return None
    raw = answer.strip().rstrip('。．.')
    reason = authored_decision_reason(raw) or re.sub(r'(?:から|ので)(?:です)?$', '', raw)
    reason = reason.replace('思いました', '思った').replace('考えました', '考えた').replace('でした', 'だった')
    if (delayed or detail.re is _REPLIED) and re.search(r'引き受け(?:た|ました|る)', event[0] if delayed else detail['act']):
        if _ROLE_BELIEF.fullmatch(reason) or _WANTED_WORK.fullmatch(reason):
            return reason
    if _ANSWER_EASE.fullmatch(reason):
        return reason
    return None


def _work_reply_step(event, reason, answers):
    if effect := _ANSWER_EASE.fullmatch(reason):
        who = effect['person']
        if len(answers) == 1:
            return 'expectation', f'「{who}が{effect["effect"]}」と思ったのは、どんなことからですか？'
        if len(answers) == 2 and (cue := authored_decision_reason(answers[1])) and re.fullmatch(
                rf'{who}が(?:何度も|何回も|ずっと)?(?:こちらを見ていた|黙っていた|言いよどんでいた|返事に迷っていた)', cue):
            return 'cue', f'{event[2]["task"]}を頼まれたとき、{who}の答えやすさを気にかけたのはどうしてですか？'
        return None
    if len(answers) == 1:
        if belief := _ROLE_BELIEF.fullmatch(reason):
            return 'boundary', f'「{belief["belief"]}」と考えていても、どんなときなら返事が変わりそうですか？'
        return 'boundary', 'やってみたかった仕事でも、どんなときなら返事が変わりそうですか？'
    if len(answers) == 2:
        last = answers[1].strip().rstrip('。．.')
        limit = decision_boundary(event[0], last, True)
        if limit and limit['act'].startswith(('断', '返事を保留')):
            return 'criterion', f'「{last}」とのことですが、そう決めるときに何を大切にしていますか？'
    return None


def _work_boundary(task):
    if task:
        return 'boundary', f'仕事で{task}を頼まれたとき、どんな事情があれば返事が変わりそうですか？'
    return 'boundary', '仕事の依頼でも、どんなときに返事が変わりますか？'


def _outing_alternative(outing):
    return f"{outing['outing']}のお誘いに、今回とは違う返事をするとしたら、どんなときですか？"


def _decision_next(event, answers, work, *, task=None):
    """Ask about the writer's last explanation, not a guessed role or result."""
    last = answers[-1].strip().rstrip('。．.')
    reason = authored_decision_reason(last)
    outing = _INVITATION_DECISION.fullmatch(event)
    declined = event.endswith('の誘いを断った') and 'からの' in event
    if len(answers) == 1:
        if not reason:
            return None
        outing_reason = ((outing or declined) and (reason in _REST_REASONS or _OUTING_MOTIVE.fullmatch(reason)
                                                   or _REST_BEFORE_PLANS.fullmatch(reason)))
        if outing:
            if _INVITATION_MODIFIER.fullmatch(outing['outing']):
                if outing_reason:
                    return 'boundary', f"{outing['person']}からまた誘われたら、どんなときに返事が変わりそうですか？"
                return None
            if re.fullmatch(_HELD_ACTION, outing['act']) and _CHECK_PLANS.fullmatch(reason):
                return 'boundary', f"{outing['outing']}のお誘いに返事をするとき、予定のどんな点を確認しますか？"
            if outing_reason:
                return 'boundary', _outing_alternative(outing)
            return None
        if daily := daily_decision(event):
            return _daily_next(daily, reason)
        if work and _REQUEST_RULE.fullmatch(reason):
            return 'setting', f'「{reason}」とのことですが、仕事の依頼だったことも関係していましたか？'
        if work and _SUPPORT_REASON.fullmatch(reason) and '誘いを' not in event:
            if task:
                return 'boundary', f'職場で別の人から{task}を頼まれたら、何を基準に返事を決めますか？'
            return 'boundary', '職場で別の人から同じことを頼まれたら、どんなふうに返事を決めますか？'
        if (work and '誘いを' not in event and (interest := _INTEREST_REASON.fullmatch(reason))
                and (interest['subject'] in ('仕事', '業務', '作業') or event.startswith(interest['subject'] + 'を')
                     or ('の' + interest['subject'] + 'を') in event)):
            return 'boundary', '興味のある仕事でも、引き受けるかどうかを迷うとしたら、どんなときですか？'
        if work and re.fullmatch(rf'{_WORK_PERSON}(?:に|から)(?:頼まれた|依頼された)', reason):
            return 'setting', f'{reason}とき、仕事の依頼だったことも、返事に関係していましたか？'
        if _EXPECTED_EFFECT.fullmatch(reason):
            return 'expectation', f'「{reason}」とのことですが、何がそう思うきっかけになりましたか？'
        if declined and outing_reason:
            # An explicit refusal is rendered as 友人からの…の誘いを断った.
            # Keep the same outing visible when asking about a different reply.
            occasion = event.split('からの', 1)[1].removesuffix('の誘いを断った')
            return 'boundary', f'{occasion}のお誘いに、今回とは違う返事をするとしたら、どんなときですか？'
        if reason in _WORK_REASONS:
            return _work_boundary(task)
    if len(answers) == 2:
        prior = _decision_next(event, answers[:1], work)
        if not prior:
            return None
        if prior[0] == 'boundary' and (limit := decision_boundary(event, last, work)):
            if daily_decision(event):
                return 'criterion', f'「{last}」という選び方で、特に大切にしていることは何ですか？'
            if limit['act'].startswith(('行', '参加', '出席')) and not (outing or event.endswith('誘いを断った')):
                return None
            if limit['schedule']:
                return 'criterion', '予定を確かめるとき、何を大切にしていますか？'
            if (work and (_INTEREST_REASON.fullmatch(authored_decision_reason(answers[0]) or '')
                          or _SUPPORT_REASON.fullmatch(authored_decision_reason(answers[0]) or ''))):
                return 'criterion', f'「{last}」と判断するうえで、何を大切にしていますか？'
            if outing or declined:
                if limit['act'].startswith('引き受け'):
                    return None
                if limit['overlap'] or limit['busy']:
                    return 'criterion', f"「{last}」とのことですが、そのとき何を大切にして返事を決めますか？"
                return 'criterion', f'「{last}」とのことですが、誘いに応じるかどうかを決めるとき、何を大切にしていますか？'
            return 'criterion', f'「{last}」と判断するとき、何を大切にしていますか？'
        if prior[0] == 'setting':
            if last in _SETTING_YES or reason in _WORK_REASONS:
                return _work_boundary(task)
            if last in _SETTING_NO:
                return 'scope', f'{event}とき、依頼のどんなところが決め手になりましたか？'
        if prior[0] == 'expectation' and reason and re.fullmatch(
                r'(?:(?:自分|私)も)?(?:昔|以前|前に)?(?:先輩|上司|同僚)に(?:助けて|代わって|話を聞いて)もらった', reason):
            return 'experience', f'「{reason}」という経験の、どんなところが心に残っていますか？'
    return None


_ROLE_IMAGE = re.compile(
    r'(?P<image>(?:(?:みんな|みなさん|皆|全員|参加者|一人ひとり)が'
    r'(?:話し|発言し|参加し|相談し|意見を言い|質問し)やすい(?:ようにする|(?:場|雰囲気)を(?:作る|つくる))|'
    r'(?:(?:みんな|全員|一人ひとり|参加者)の)?(?:発言|意見|話)を(?:聞く|まとめる|整理する|引き出す))役)'
    r'だと思(?:った|いました)')
_ROLE_WISH = re.compile(
    r'(?P<wish>(?:一人ずつ|ひとりずつ|一人ひとりに|一人一人に|順番に|丁寧に|ゆっくり)?'
    r'(?:(?:みんな|参加者|全員|一人ひとり)の)?(?:話を聞き|意見を聞き|話を振り|声をかけ|'
    r'意見をまとめ|発言を整理し|話を引き出し|意見を引き出し|質問を聞き)たい)(?:です)?')


def has_bodily_degree(role):
    return re.search(_BODILY_DEGREE, role['response']) is not None


def role_exchange(fields, issued, answers):
    """An image of the role, a wish and a priority each require their own answer."""
    if ((fields.get('memo_action') or '').strip() or not 1 <= len(answers) <= 3 or len(issued) != len(answers)
            or any(q.decision.target_kind != 'PERSONAL_RECEIVED_MEANING' for q in issued)):
        return None
    role = _ASSIGNED_ROLE_RESPONSE.fullmatch((fields.get('memo') or '').strip())
    # This chain is for the newly admitted, explicitly qualified reactions.
    # Keep the checkpoint interpretation of earlier unqualified replies.
    if (not role or not has_bodily_degree(role)
            or issued[0].prompt_private != f"「{role['role']}」と聞いて、どんなことをイメージしましたか？"):
        return None
    written = [a.strip().rstrip('。．.') for a in answers]
    image = _ROLE_IMAGE.fullmatch(written[0])
    if not image:
        return None
    prompt = f"「{image['image']}」だとしたら、ご自身はどんなふうに関わりたいですか？"
    if len(answers) == 1:
        return 'role_image', prompt
    wish = _ROLE_WISH.fullmatch(written[1])
    if not wish or issued[1].prompt_private != prompt:
        return None
    prompt = f"「{wish['wish']}」というお気持ちの中で、大切にしていることは何ですか？"
    if len(answers) == 2:
        return 'role_wish', prompt
    if issued[2].prompt_private == prompt and _DECISION_VALUE.fullmatch(written[2]):
        return 'role_priority', None
    return None


_PRIOR_COMMITMENT = re.compile(
    r'(?P<condition>(?:先約|予定|別の予定|先に入っている予定|先にした約束)'
    r'(?:が(?:ある(?:時|とき|場合)(?:は|なら)|あれば|あったら)|'
    r'(?:と|が)(?:重なったら|重なっていたら|重なるときは|かぶったら))[、，,]?)?'
    r'(?P<choice>断る|断ります|引き受ける|引き受けます|返事を保留する|返事を保留します|'
    r'(?:先約|先にした約束|先に入っている予定)を優先(?:します|する))'
    r'(?P<tentative>(?<!ます)と思(?:う|います))?')


def decision_step(event, answers, work, *, issued_prompt=None, previous_step=None):
    if isinstance(event[2], dict) and event[2].get('paired_work'):
        return _paired_work_step(event, answers) if work else None
    if isinstance(event[2], dict) and event[2].get('delayed_work'):
        reason = work_reply_reason(event, answers[0]) if work and answers else None
        return _work_reply_step(event, reason, answers) if reason else None
    if isinstance(event[2], dict) and (event[2].get('revised_choice') or event[2].get('discussion')):
        return None
    if isinstance(event[2], dict) and event[2].get('routine'):
        if not answers or not event[2].get('daily_prompt'):
            return _routine_step(event[2], answers, issued_prompt)
        if routine_reason(event[2], answers[0]):
            # The general second or third question may already be on screen.
            # Accept exactly that wording on replay, never as a new proposal.
            if issued_prompt:
                previous = _decision_next(event[0], answers, work)
                if previous and same_question_prompt(previous[1], issued_prompt):
                    return previous
            return _routine_step(event[2], answers, issued_prompt)
    # Ask about timing only when the writer has made it relevant. A plan
    # or a request to cover a shift by itself implies no schedule conflict.
    if isinstance(event[2], dict) and (event[2].get('planned') or event[2].get('cover')):
        reason = authored_decision_reason(answers[0]) if answers else None
        plan = event[2].get('planned')
        if plan and reason and re.fullmatch(
                r'(?:自分の)?(?:時間(?:に余裕)?|余裕|空き時間)が(?:できた|あった)|仕事が落ち着いた', reason):
            if len(answers) == 1:
                return 'boundary', f'{plan}時期を変えるとしたら、どんなときですか？'
            focus = '時期を決める'
        elif not plan and reason and _CHECK_PLANS.fullmatch(reason):
            if len(answers) == 1:
                return 'boundary', f"{event[2]['cover']}を代わるかどうか決めるとき、予定のどんな点を確認しますか？"
            focus = '返事を決める'
        else:
            return None
        if len(answers) == 2:
            last = answers[1].strip().rstrip('。．.')
            limit = decision_boundary(event[0], last, work)
            if limit:
                return 'criterion', f'「{last}」とのことですが、{focus}ときに何を大切にしていますか？'
        return None
    if isinstance(event[2], dict) and any(event[2].get(key) for key in ('alone', 'received_help', 'not_yet', 'deferred', 'paired')):
        return None
    if isinstance(event[2], dict) and event[2].get('help_request'):
        return _help_next(event, answers) if answers else None
    if isinstance(event[2], dict) and event[2].get('reschedule'):
        return _reschedule_next(event, answers) if answers else None
    if isinstance(event[2], dict) and event[2].get('hesitation'):
        return _hesitation_next(event, answers) if answers else None
    if isinstance(event[2], dict) and event[2].get('consultation'):
        first = listening_detail(event, answers[0], 1) if answers else None
        who = event[2]['consultation']
        about = event[2].get('about')
        exchange = event[2].get('exchange')
        named = about or event[2].get('contrast') or exchange
        person = _RECIPIENT.get(who, who) if named else '相手'
        occurrence = exchange.get('occurrence', '') if exchange else ''
        occasion = (exchange.get('returning') or f'{occurrence}{exchange["topic"]}相談を受けたとき、') if exchange else ''
        perspective = listening_perspective(event, answers)
        if first and len(answers) == 1:
            verb = '感じた' if first['thought'].startswith('感じ') else '思った'
            guess = first['reading'] + (first['opinion'] or '')
            prompt = f'{occasion}「{guess}」と{verb}のは、{person}のどんな言葉や様子からですか？'
            # Previously issued clue questions must still accept their answer.
            if not perspective or issued_prompt == prompt:
                return 'reading', prompt
        if perspective:
            step = _perspective_step(event, perspective) if len(answers) < 3 and previous_step != 'reading' else None
            if exchange and step and step[0] == 'wish_owner':
                if exchange.get('turns'):
                    return step[0], f'{occasion}「{perspective.wish}」というのは、ご自身と{person}のどちらの気持ちですか？'
                return step[0], (f'「{perspective.wish}」というのは、{exchange["own_topic"]}について相談したご自身と、'
                                 f'{exchange["topic"]}相談をした{person}のどちらの気持ちですか？')
            return (step[0], occasion + step[1]) if step else None
        if first and len(answers) == 2 and listening_detail(event, answers[1], 2):
            # A description of the speaker is not an answer to "whose
            # wish?" or "did they say that?". Only an actual clue question
            # can introduce the earlier third-round priority question.
            if (listening_perspective(event, answers[:1]) and previous_step != 'reading'
                    and (previous_step or not issued_prompt)):
                return None
            subject = event[2].get('topic') or ''
            topic = subject if subject.endswith('の') else ''
            when = f'{about or topic}相談を受けたとき' if named else 'そのとき'
            occasion = occasion or f'{when}、'
            return 'cue', f'{occasion}{person}が何を求めているかを考えたのは、どうしてですか？'
        return None
    task = None if isinstance(event[2], dict) else event[2]['task'] or event[2].groupdict().get('object')
    if work and answers and (reason := work_reply_reason(event, answers[0])):
        return _work_reply_step(event, reason, answers)
    step = _decision_next(event[0], answers, work, task=task)
    if issued_prompt and len(answers) == 1 and step and step[0] == 'boundary':
        outing = _INVITATION_DECISION.fullmatch(event[0])
        if (outing and _INVITATION_MODIFIER.fullmatch(outing['outing']) and re.match(_ATTEND_DECISION, outing['act'])
                and issued_prompt == _outing_alternative(outing)):
            return 'boundary', issued_prompt
    if (issued_prompt and event[0].endswith('の誘いを断った')
            and authored_decision_reason(answers[0]) in _REST_REASONS):
        # Only rebuild the exact wording used before named invitation follow-ups.
        if len(answers) == 1 and issued_prompt == 'お誘いへの返事が変わるのは、どんなときですか？':
            return 'boundary', issued_prompt
        if len(answers) == 2:
            last = answers[1].strip().rstrip('。．.')
            if (issued_prompt == f'「{last}」と判断するとき、何を大切にしていますか？'
                    and decision_boundary(event[0], last, work)):
                return 'criterion', issued_prompt
    # Only an exact historical schedule question should bypass the named
    # task. The new wording must reconstruct itself on save and reread.
    if (not work or len(answers) != 2 or not step or step[0] != 'criterion'
            or step[1] == issued_prompt or isinstance(event[2], dict)):
        return step
    # Only consider a clash if the author actually cited BOTH the
    # requester and a schedule check for a different person.
    requester = event[2]['person']
    support = _SUPPORT_REASON.fullmatch(authored_decision_reason(answers[0]) or '')
    limit = decision_boundary(event[0], answers[1].strip().rstrip('。．.'), work)
    if (not requester or not support or support['beneficiary'] != requester or not limit
            or not limit['requester'] or limit['requester'] == requester or not limit['schedule']):
        if limit and limit['schedule'] and task:
            return 'criterion', f'{task}を頼まれて予定を確かめるとき、返事を決めるうえで何を大切にしていますか？'
        return step
    return 'prior_commitment', f'もし{requester}から{task}を頼まれて、先約と重なっていたら、どう返事をしますか？'


def _decision_followup(thread, plan, parent_request_id, *, replay, replay_prompt=None):
    """Rebuild each round from the original event and the admitted preceding answer only."""
    control = thread.control.question_control_context
    count = control.issued_count
    if (thread.control.capability_snapshot != 'Q3_PREMIUM' or count not in (1, 2)
            or thread.control.interpretation_corrections or thread.control.frame_feedback_sources
            or len(thread.answers) != count + int(replay)):
        return None
    fields = thread.original.normalized_current_input
    event = completed_reply(fields.get('memo') or '', fields.get('memo_action') or '')
    issued = control.issued_questions
    answers = [a.source.answer_text_private for a in thread.answers[:count]]
    if event:
        if not same_question_prompt(issued[0].prompt_private, event[1]) or issued[0].decision.target_kind != PERSONAL_EXPERIENCE_REASON:
            return None
        work = '仕事' in thread.original.categories
        if count == 2:
            previous = decision_step(event, answers[:1], work, issued_prompt=issued[1].prompt_private)
            if not previous or not same_question_prompt(previous[1], issued[1].prompt_private):
                return None
        next_step = decision_step(event, answers, work, issued_prompt=replay_prompt if replay else None,
                                  previous_step=previous[0] if count == 2 else None)
    else:
        scene = pending_experience(fields.get('memo') or '', fields.get('memo_action') or '',
                                   issued_prompt=issued[0].prompt_private if issued else None)
        if scene and scene.pending and issued and issued[0].prompt_private == scene.prompt:
            if count == 2:
                previous = schedule_prompt(scene, answers[:1], issued_prompt=issued[1].prompt_private)
                if not previous or previous[1] != issued[1].prompt_private:
                    return None
            next_step = schedule_prompt(scene, answers, issued_prompt=replay_prompt if replay else None)
            event = scene
        else:
            next_step = role_exchange(fields, issued, answers)
    if not next_step:
        return None
    answer = thread.answers[count - 1]
    resolver = thread.resolver()
    spans = [sid for sid in resolver.span_ids
             if resolver.qualified_ref(sid).source_envelope_id == answer.envelope.envelope_id]
    if len(spans) != 1:
        from .feeling_sequence import active_repair
        from .asking_for_help import qualified_cue
        from .declined_invitation import joined_reasons
        source = resolver.resolve_many(tuple(spans))
        if not ((count == 1 and isinstance(event, tuple) and split_listening_adverb(event, answers[0], source))
                or (isinstance(event, OpenExperience) and (active_repair(event, answers, source)
                                                          or qualified_cue(event, answers, source)
                                                          or joined_reasons(event, answers, source)))):
            return None
    focus = [n for n in plan.nuclei if n.source_span_ids == (spans[-1],)
             and n.source_fields == ('answer_text_private',) and n.semantic_frame.actor == 'current_user']
    if (count == 1 and isinstance(event, OpenExperience) and event.comparison == 'reply'
            and len(focus) == 2 and _paired_reply_answers(answers)
            and all('thread_subject:decision_detail' in n.semantic_frame.attribute_codes for n in focus)):
        # Both reasons share the same evidence. The first claim represents
        # that answer for the next question, which asks about intent.
        focus = focus[:1]
    if len(focus) != 1:
        return None
    row = focus[0]
    purpose, prompt = next_step
    subjects = (('thread_subject:authored_experience_reason', 'thread_subject:decision_detail')
                if event else ('thread_subject:' + purpose,))
    if not set(row.semantic_frame.attribute_codes).intersection(subjects):
        return None
    target = identity('emlis-target', answer.envelope.envelope_id, row.nucleus_id, purpose)
    if target in control.asked_target_refs:
        return None
    evidence = (*issued[-1].decision.supporting_evidence_refs,
                *(resolver.qualified_ref(sid).evidence.evidence_id for sid in spans))
    bound = (row.nucleus_id,)
    decision = EmlisQuestionDecisionV1('ASK', target, issued[0].decision.target_kind, evidence,
        'personal_experience_reason' if event else 'personal_received_meaning', bound, bound, control.asked_target_refs,
        'source_bound_experience_reason_missing' if event else 'source_bound_event_personal_meaning_missing')
    return decision, EmlisClarificationV1(identity('emlis-question', thread.control.thread_id, target),
        parent_request_id, thread.control.thread_id, thread.original.envelope.envelope_id, decision, prompt)


_DAILY_DECISION = re.compile(
    _DECISION_SELF +
    rf'(?:(?P<first>{_DECISION_OPTION})か{_OPTION_BOUNDARY})?'
    rf'(?P<choice>{_DECISION_OPTION}|(?P<negative>{_NEGATIVE_OPTION}))' + _DECISION_STATE)
_UNSPLIT_DECISION = re.compile(_DECISION_SELF + rf'(?P<choice>{_DECISION_OPTION})' + _DECISION_STATE)


def _pending_decision(text, *, replay=False, legacy_unsplit=False):
    if help_choice := _HELP_PENDING.fullmatch(text):
        return help_choice
    existing = _PENDING_CHOICE.fullmatch(text)
    if existing:
        # 何時に行く asks about time, not whether to go. Still bind any
        # question that was already issued with this wording.
        if not replay and re.search(r'誰|何', existing['choice']):
            return None
        return existing
    decision = (_UNSPLIT_DECISION if replay and legacy_unsplit else _DAILY_DECISION).fullmatch(text)
    if not decision:
        return None
    first = decision.groupdict().get('first')
    negative = decision.groupdict().get('negative')
    if negative:
        verb = first and _OPTION_END.search(first)
        if not verb or _NEGATED_DECISION.get(verb[0]) != negative:
            return None
    if decision['choice'] == first:
        return None
    for option in (first, decision['choice']):
        if not option:
            continue
        # Test the subject and qualifiers separately from the conjugated ending
        # (e.g. the も in 休もう is not a topic marker).
        lead = _OPTION_END.sub('', option)
        # Only the second alternative can share an implicit object.
        if not lead and (not first or first.endswith(option)):
            return None
        if _UNBOUND_OPTION.search(lead) or _WRITTEN_EXPERIENCE_CAUSE.search(lead):
            return None
    return decision


def _choice_question(request, choice, categories):
    if choice:
        if choice.re is _HELP_PENDING:
            return f"{choice['first']}か、{choice['choice']}かを考えるとき、何が気になっていますか？"
        if choice.re is _DAILY_DECISION and choice['first']:
            if choice['negative']:
                return f'{choice["first"]}かどうかを決めるとき、何を大事にしたいですか？'
            return f'「{choice["first"]}」か「{choice["choice"]}」かを決めるとき、何を大事にしたいですか？'
        if choice['choice'].endswith('う'):
            return f'{choice["choice"]}かどうか、決めるうえで何が気になっていますか？'
        return f'「{choice["choice"]}」かどうか、決めるうえで何が気になっていますか？'
    # Topic is only a possible explanation. A named private setting or
    # conflicting input must never become a work-related question by default.
    work = (request['scope'] in ('仕事', '職場', '会社') or (
        not request['scope'] and (request['object'] == '仕事' or
            (categories == ('仕事',) and request['person'] not in ('友人', '友達', '家族', '先生')))))
    if request['rule']:
        past = request['thought'].endswith('た')
        focus = f'「{request["rule"]}」と{"思った" if past else "思う"}のは'
    elif request['decline']:
        state = request['decline'].removesuffix('です') if request['decline'].startswith('断り') else '断れない'
        focus = f'{state}と感じるのは'
        if request['event'] == '誘われ':
            person = request['person']
            return focus + (f'、{person}からのお誘いだからですか？' if person and person != '人' else '、どんな理由からですか？')
        if not work and request['person'] not in (None, '人') and request['decline'].startswith('断り'):
            return focus + f'、{request["person"]}からの頼まれごとだからですか？'
    else:
        focus = '引き受けてしまうのは'
    return focus + ('、仕事の頼まれごとだからですか？' if work else '、どんな理由からですか？')


_ACTION_WHEN = r'(?:とき|時|あと|後|直後|瞬間)'
_TIMED_OCCASION = re.compile(
    r'(?P<when>(?:(?:今日|昨日|今朝|昨夜|先日)の)?(?:[一-鿿々ァ-ヺー]{1,10}の)?[一-鿿々ァ-ヺー]{0,12}'
    r'(?:会|会議|研修|面接|面談|試験|授業|参観|発表|試合|式典|打ち合わせ|ミーティング)'
    r'の(?:後|あと|直後|前|直前))(?:に|は)?[、，,]?\s*(?P<reaction>.+)')
_ACTION_LINK = re.compile(rf'その(?P<when>{_ACTION_WHEN})(?:には|は|に)?[、，,]?\s*')
_ACTION_AND_REACTION = re.compile(
    rf'(?P<act>[^「」『』。．.！!？?、，,\s]{{2,48}}[ただ])(?P<when>{_ACTION_WHEN})'
    r'(?:には|は|に)?[、，,]?\s*(?P<reaction>.+)')


def _open_action_reaction(memo, action):
    """An action is not an explanation. Only the author's timing can join the fields."""
    from emlis_ai_grounded_observation_plan import _bounded_structural_action_endpoint
    from .cores.analysis.ordinary_choice_evidence import (
        _NONACTUAL_ACTION, _NONACTUAL_TIME, _OTHER_ACTOR, _SELF, _past_forms,
    )
    from .natural_reply_cognition import source_context_allows_finite_hints

    # A named occasion only anchors the time. It need not be the cause.
    if not action and (timed := _TIMED_OCCASION.fullmatch(memo)):
        statement = timed['reaction']
        reaction = _CONVERSATION_REACTION.fullmatch(statement)
        if (reaction and (reaction['unexplained'] or reaction['body']) and not _CONVERSATION_TIME.match(statement)
                and not re.search(r'仮定|伝聞|何|誰', timed['when'])):
            from .natural_reply import _plain_reaction
            feeling = _plain_reaction(statement).removeprefix(reaction['unexplained'] or '').lstrip('、，,')
            if feeling.endswith(('た', 'だ')):
                return timed['when'], statement, f"{timed['when']}、{feeling}ことに、何か心当たりはありますか？"
    link = _ACTION_LINK.match(memo) if action else _ACTION_AND_REACTION.fullmatch(memo)
    if not link and not action:
        return None
    statement = memo
    if link:
        statement = memo[link.end():] if action else link['reaction']
    reaction = _CONVERSATION_REACTION.fullmatch(statement)
    if not reaction or not reaction['unexplained'] or _CONVERSATION_TIME.match(statement):
        return None
    act = action or link['act']
    # An invitation or assignment already has a more specific target.
    if (_CONVERSATION_EVENT.match(act) or not _bounded_structural_action_endpoint(act)
            or _OTHER_ACTOR.search(act) or _NONACTUAL_ACTION.search(act) or _NONFACT.search(act)
            or not source_context_allows_finite_hints(act) or _NONACTUAL_TIME.search(act)
            or _WRITTEN_EXPERIENCE_CAUSE.search(act) or _REPORTED_OR_HYPOTHETICAL_EXPERIENCE.search(act)
            or re.search(r'^(?:これから|明後日|明日|来週|来月|来年|いつか)|[はがも]|れば|うとした|'
                         r'くて|ために|ように|ので|を理由に|(?:る|い|ます|です)から|たかった|だった|でした',
                         _SELF.sub('', act))):
        return None
    occasion = ''
    if link:
        # A plain perfective can be copied as written, even for a new verb.
        # Convert a polite ending only when the inflection is known.
        plain = act
        if act.endswith('ました'):
            forms = _past_forms(act, '')
            if not forms or not act.endswith(forms[1]):
                return None
            plain = act.removesuffix(forms[1]) + forms[0]
        occasion = _SELF.sub('', plain) + link['when']
    prefix = occasion + 'の' if occasion else ''
    prompt = f'{prefix}「{statement}」{BACKGROUND}'
    return occasion, statement, prompt


# A feeling written on its own line may be the open part of the record.
# Match both whole fields. Adjacency gives context, not a cause or a decision.
_SCENE_NOUN = (r'(?:(?:初めての|新しい|今の|次の|[一-鿿々ァ-ヺー]{1,12}の)){0,2}'
               r'(?:[一-鿿々ァ-ヺー]{2,18}|打ち合わせ|引っ越し|人前)')
_SCENE_START = r'(?:(?:今日|明日|明後日|週末|来週|来月|来年|今度)(?:から|に)?[、，,]?)?'
_SCENE_DEGREE = r'(?P<degree>少し|ちょっと|すごく|とても|かなり)?'
_OCCASION_DAY = r'(?:今日|明日|明後日|週末|来週|来月|来年|今度)'
_OCCASION_NAME = (r'(?:初めての|学校の|会社の|職場の|大学の)?'
                  r'(?:面接|試験|発表会?|プレゼン|会議|授業|実習|試合|本番|打ち合わせ|説明会|講習会|研修|面談|大会)')
_DATED_OCCASION = re.compile(rf'{_OCCASION_DAY}の{_OCCASION_NAME}')
# A date and an event do not identify the speaker, performer or attendee.
# Keep this separate from an explicit first-person action.
_EVENT_ON_DATE = re.compile(
    rf'(?P<day>{_OCCASION_DAY})(?:[のはに])?[、，,]?(?P<event>{_OCCASION_NAME})'
    r'(?:が(?:ある|あります)|です|だ)?')

_TOPIC_FEELING = re.compile(
    _DECISION_SELF + rf'(?P<topic>(?:今日|明日|明後日|週末|来週|来月|来年|今度)の{_SCENE_NOUN})'
    r'(?:が|(?:のこと)?を考えると)[、，,]?' + _SCENE_DEGREE +
    r'(?P<feeling>(?:怖い|こわい)(?:です)?|緊張(?:する|します|しています|している))')
# A dated activity and a feeling can be given separately. Keep a complete
# verb with its object so that a wish or a conditional never becomes a plan.
_DAY_ACTIVITY = (rf'(?:{_SCENE_NOUN}|習い事|一人暮らし|ひとり暮らし|'
                 rf'(?:{_ADDRESSEE}(?:の家)?))')
_SCENE_FUTURE = re.compile(
    _DECISION_SELF + _SCENE_START + r'(?:初めて|一人で|ひとりで){0,2}'
    rf'(?:{_SCENE_NOUN}が始ま(?:る|ります)|{_SCENE_NOUN}で働(?:く|きます)|'
    rf'(?:{_SCENE_NOUN}で)?(?:急に|突然|急きょ|急遽)?[一-鿿々ァ-ヺー]{{2,12}}することにな(?:った|りました)|'
    rf'{_DAY_ACTIVITY}(?:に(?:行く|行きます|通う|通います|会う|会います)|を(?:受ける|受けます|始める|始めます))|'
    r'(?:出張|発表|参加|登壇|出演|転職|異動)(?:する|します)|発表を(?:する|します))')
_SCENE_EVENT = re.compile(
    _DECISION_SELF + _REQUEST_DATE + rf'(?:初めて)?(?:{_SCENE_NOUN}で)?'
    rf'(?:(?:{_SCENE_NOUN}を)?(?:発表|説明|報告|挨拶|演奏|自己紹介|発言|登壇|出演|参加)(?:した|しました)|'
    rf'話(?:した|しました)|歌(?:った|いました)|{_SCENE_NOUN}に異動(?:した|しました)|'
    rf'{_DAY_ACTIVITY}に(?:行った|行きました|会った|会いました)|'
    rf'{_SCENE_NOUN}を(?:受け|任され)(?:た|ました)|'
    rf'{_ADDRESSEE}(?:に|から)(?:(?:ほめ|褒め)られ|「[^「」『』。！？!?]{{1,24}}」と言われ)(?:た|ました))')
_SCENE_AFFECT = re.compile(
    r'(?P<vague>なんとなく|何となく|なぜか|なんだか)?[、，,]?' + _SCENE_DEGREE +
    r'(?P<feeling>(?:不安|心配)(?:だ|です)?|(?:怖い|こわい)(?:です)?|緊張(?:した|しました|してい?ます|してい?る|する|します)?|'
    r'(?:素直に)?喜べなかった|(?:寂し|悲し|さびし)かった(?:です)?)')
_WEIGHING_REPLY = re.compile(
    r'(?:(?P<change>(?:予定|日程|都合|シフト)が変わって|(?:予定|時間)が空いて|(?:先約|予定|用事)がなくなって)[、，,]?'
    r'(?P<possible>行ける|参加できる|出席できる|引き受けられる)ようにな(?:った(?:けど|けれども?|が)|りましたが)[、，,]?)?'
    r'(?P<early>まだ)?(?P<option>引き受ける|引き受けよう|断る|断ろう|行く|行こう|参加する|参加しよう|出席する|返事をする|返信する)'
    r'か(?:どうか|[、，,]?(?P<other>行かない|参加しない|出席しない|引き受けない|断らない)か)?'
    r'で?[、，,]?(?(early)|(?:まだ)?)(?:少し|ちょっと)?(?P<state>迷って|悩んで|決めかねて|決めて|決められ|考え中|迷う|悩む|迷います|悩みます)'
    r'(?P<ending>いる|います|る|ます|いない|いません|ない|ません|です)?')


# "Not yet" reports the state of the reply. It does not imply weighing
# options, deciding to wait, or telling the other person to wait.
_NO_REPLY_YET = re.compile(
    _DECISION_SELF + r'(?P<early>まだ)?(?P<noun>返事|返信|返答|回答)(?:'
    r'(?:を|は)?(?(early)|まだ)して|(?:が|は)?(?(early)|まだ)(?P<unable>できて))'
    r'(?:いない|いません|ない|ません)')
_INVITED = re.compile(_DECISION_SELF + _REQUEST_DATE + _INVITER +
                      rf'(?:(?P<outing>{_OUTING}|{_NAMED_OUTING})(?:に|へ))?誘われ(?:た|ました)')
_ASKED_TO_REPLY = re.compile(_DECISION_SELF + _REQUEST_WITH_DATE + r'(?:た|ました)')
_ASKED_TO_SPEAK = re.compile(
    _DECISION_SELF + _REQUEST_DATE +
    rf'(?:(?:(?:職場の|会社の|学校の)?(?:会議|授業|面談|打ち合わせ|ミーティング))で(?:{_ADDRESSEE}(?:に|から))?|{_ADDRESSEE}(?:に|から))'
    r'(?:(?:意見|考え|理由|感想|希望|気持ち|本音)を(?:求められ|聞かれ|尋ねられ)|'
    r'どう(?:思う|したい|感じた)か(?:聞かれ|尋ねられ)|質問され|相談され|注意され|叱られ|怒られ)(?:た|ました)')
_UNABLE_TO_SPEAK = re.compile(
    _DECISION_SELF + r'(?P<then>その場では|そのときは|その時は|結局|すぐには|すぐに)?[、，,]?'
    r'(?P<act>(?:何も|なんにも|うまく|上手く)?(?:言え|話せ|答えられ|伝えられ|返せ)(?:なかった|ませんでした)'
    r'|(?:答え|返事|発言)をためら(?:った|いました)|黙って(?:しまった|しまいました))')

# The writer may put their own hesitation in the thought field and the
# incoming request in the event field. Require both fields in full. A
# connector in a single sentence is not itself evidence of a request.
_JOINED_RESPONSE = re.compile(
    r'(?P<stem>[^。．.!！?？「」『』\r\n]{1,64}?れ)(?:て|(?:た|ました)(?:けど|けれども?|が))[、，,]? *(?P<response>.+)')
_LOW_CONFIDENCE = re.compile(r'自信が(?:ない(?:です)?|ありません)')


# Being unable to decline is not an explicit acceptance. Preserve the
# event (or its absence) and the writer's own indication of repetition.
_COULD_NOT_DECLINE = re.compile(
    _DECISION_SELF + r'(?P<again>また|今回も|今日も|その場では|そのときは)?[、，,]?'
    r'(?P<object>(?:(?:仕事|依頼|頼まれごと|頼まれ事|残業|休日出勤|誘い|当番|手伝い)を)?)'
    r'(?P<response>断れ(?:なかった|ませんでした)|断ることができ(?:なかった|ませんでした))')


def _reply_state(text):
    return (_NO_REPLY_YET.fullmatch(text) or _WEIGHING_REPLY.fullmatch(text)
            or _UNABLE_TO_SPEAK.fullmatch(text) or _COULD_NOT_DECLINE.fullmatch(text))


def _reaction_in_thought(thought, event):
    if _reply_state(thought):
        return True  # The event and its compatibility with the response are checked below.
    if _LOW_CONFIDENCE.fullmatch(thought):
        return bool(_EVENT_ON_DATE.fullmatch(event))
    mood = _SCENE_AFFECT.fullmatch(thought)
    return bool(mood and not mood['vague'] and not mood['feeling'].removesuffix('です').endswith('た')
                and (_EVENT_ON_DATE.fullmatch(event) or _SCENE_FUTURE.fullmatch(event)))


def _incoming_event(text, *, rephrase):
    event = text.removesuffix('ました') + 'た' if text.endswith('ました') else text
    if not rephrase:
        return event
    # Avoid duplicate に in 友達に食事に誘われた. Keep the date and task.
    match = _INVITED.fullmatch(event) or _ASKED_TO_REPLY.fullmatch(event)
    if match and match['person']:
        person = match['person']
        return (event[:match.start('person')] + _RECIPIENT.get(person, person)
                + re.sub(r'^(?:に|から)', 'から', event[match.end('person'):]))
    return event


# A preferred alternative in hindsight does not establish what actually
# happened. Keep it distinct from a stated omission or inability. Do not
# absorb a different actor, an embedded quote or a reason into the event.
_REFLECTION_WHEN = r'(?:(?:あのとき|あの時|その場で|会議で|昨日|当時)[、，,]?)?'
_REFLECTION_TIMING = r'(?:(?:もう少し|もっと)?早く|先に|すぐに?|その場で|ちゃんと|きちんと|最後まで|もう少し|もっと|無理せず|一度考えてから)'
_REFLECTION_CONTEXT = (
    rf'{_DECISION_SELF}{_REFLECTION_WHEN}(?:{_REFLECTION_TIMING}[、，,]?)?'
    rf'(?:{_ADDRESSEE}(?:に|と|の))?(?:{_REFLECTION_TIMING}[、，,]?)?'
    r'(?:(?:自分の|本当の|正直な)?(?:気持ち|考え|意見|本音|お礼|話|仕事|残業|依頼|誘い|当番|役割|手伝い|事情)を|'
    r'(?:話す|過ごす)時間を|仕事のことを|ありがとうと)?'
    rf'(?:{_REFLECTION_TIMING})?')
_PREFERRED_IN_HINDSIGHT = re.compile(
    rf'(?P<reflection>{_REFLECTION_CONTEXT}(?:(?:相談|確認|連絡|返信|発言|返事を?)(?:すれ|しておけ)|'
    r'(?:断|謝|帰)(?:れ|っておけ)|言(?:え|っておけ)|作れ|聞(?:け|いておけ)|話(?:せ|しておけ)|'
    r'休(?:め|んでおけ)|(?:伝え|任せ|引き受け)(?:れ|ておけ))ば(?:よ|良)かった)'
    r'(?:な[あぁ]?|です|と(?:思う|思った|思っています|思いました|思っている))?')
# Having no opportunity is not an intentional refusal. An action that did
# not happen also says nothing by itself about regret or the person's wish.
_CONTACT_PLACE = r'(?:(?:職場|学校|会議|授業|面談|打ち合わせ)で)?'
_CONTACT_SETTING = rf'{_CONTACT_PLACE}(?:{_ADDRESSEE}(?:に|と))?'
_CONTACT_TOPIC = r'(?:(?:自分の|本当の|正直な)?(?:気持ち|考え|意見|本音|お礼|感謝)を|ありがとうと|思ったことを)?'
_ATTENDANCE_EVENT = (
    rf'(?:{_ADDRESSEE}の)?(?:発表会|演奏会|試合|大会|運動会|入学式|卒業式|結婚式|勉強会|説明会|集まり|同窓会)')
_MISSED_EVENT = _ATTENDANCE_EVENT + r'(?:を見に行け|に(?:行け|参加でき|出席でき))'
_UNREALIZED = (
    rf'(?:(?:{_ADDRESSEE}の)?話を(?:最後まで|ちゃんと|十分に|もっと|ゆっくり)?聞け|'
    rf'{_CONTACT_SETTING}言いた(?:い|かった)ことが言え|'
    rf'{_CONTACT_SETTING}(?:ゆっくり|もっと|ちゃんと|うまく)?{_CONTACT_TOPIC}'
    r'(?:話せ|言え|伝えられ|会え|謝れ|質問でき|相談でき|発言でき|連絡でき|'
    r'(?:話す|謝る|会う|伝える|お礼を言う|相談する|質問する)ことができ)|'
    rf'{_MISSED_EVENT})')
# In 後輩に声をかけられなかった the writer could be either person.
# An explicit 自分から, an active infinitive or a matching intention
# identifies who tried. Never treat an inability as an intentional refusal.
_REACH_OUT = r'(?:声を|話し)(?:かけ|掛け)'
_INITIATED = rf'{_CONTACT_PLACE}(?:自分から(?:{_ADDRESSEE}に)?|{_ADDRESSEE}に自分から){_REACH_OUT}'
_OUTREACH = rf'(?:{_INITIATED}|{_CONTACT_PLACE}(?:{_ADDRESSEE}に)?{_REACH_OUT})る'
_MISSED_CHANCE = (
    rf'(?:{_CONTACT_SETTING}(?:ゆっくり|もっと|ちゃんと)?{_CONTACT_TOPIC}'
    rf'(?:話す|会う|謝る|言う|伝える|質問する|相談する|発言する|連絡する)|{_OUTREACH})'
    r'(?:(?:機会|時間|タイミング)が(?:なかった|ありませんでした|(?:取れ|作れ)(?:なかった|ませんでした))|'
    r'(?:機会|タイミング)を逃(?:した|しました))')
_MISSING_CIRCUMSTANCE = re.compile(
    rf'{_DECISION_SELF}{_REFLECTION_WHEN}(?:(?:{_UNREALIZED}|{_INITIATED}られ|{_OUTREACH}ことができ)'
    rf'(?:なかった|ませんでした)|{_MISSED_CHANCE})')
_ATTEMPT_LINK = r'(?:けれども?|けど|が|のに)[、，,]?'
_UNFINISHED_CONTACT = re.compile(
    rf'{_DECISION_SELF}{_REFLECTION_WHEN}{_CONTACT_SETTING}(?:'
    rf'(?P<contact>連絡|発言|相談|質問)し(?:たかった|ようとした){_ATTEMPT_LINK}(?P=contact)?でき|'
    rf'{_REACH_OUT}(?:たかった|ようとした){_ATTEMPT_LINK}(?:でき|(?:かけ|掛け)られ)|'
    rf'会(?:いたかった|おうとした){_ATTEMPT_LINK}(?:でき|会え)|'
    rf'話(?:したかった|そうとした){_ATTEMPT_LINK}(?:でき|話せ)|'
    rf'{_CONTACT_TOPIC}言(?:いたかった|おうとした){_ATTEMPT_LINK}(?:でき|言え))(?:なかった|ませんでした)')
_REPORTED_REGRET = re.compile(
    rf'(?P<reflection>{_REFLECTION_CONTEXT}(?:何も)?(?:言わ|言え|聞か|聞け|謝ら|謝れ|話さ|話せ|伝え|伝えられ|'
    r'任せ|任せられ|(?:相談|確認|連絡|返信|発言|返事を?)(?:し|でき))なかったこと|'
    rf'{_REFLECTION_CONTEXT}(?:言い|話し|引き受け|頼み)すぎたこと|'
    rf'{_DECISION_SELF}{_REFLECTION_WHEN}(?:{_UNREALIZED}なかった|{_MISSED_CHANCE}|'
    rf'{_ATTENDANCE_EVENT}(?:を見に行か|に(?:行か|参加し|出席し))なかった|(?:{_ADDRESSEE}の)?話を(?:途中で)?遮(?:った|ってしまった))(?:の|こと))'
    r'を(?P<degree>今も|少し|とても)?後悔(?P<tense>している|しています|してる|した|しました)')


class OpenExperience(NamedTuple):
    prompt: str
    observation: str
    subject: str
    feeling: str
    pending: bool = False
    hindsight: bool = False
    circumstances: bool = False
    daily_choice: str = ""
    comparison: str = ""
    daily_preparation: str = ""
    daily_task: str = ""
    task_verb: str = ""
    daily_decision: str = ""
    held_link: str = ""
    reflection: str = ""

    @property
    def daily_status(self):
        if self.held_link:
            return f'{self.subject}{self.held_link}、{self.feeling}'
        return _daily_status(self.subject, self.feeling)

    @property
    def initial_check(self):
        return bool(_FIRST_CHECK.match(self.daily_preparation) or _ONLY_ITEM.match(self.daily_preparation)
                    or self.reviewed_material)

    @property
    def reviewed_material(self):
        # This is a completed review, not a completed draft or a sent reply.
        # Only use the whole action that has already passed its own verb and
        # object check. The new forms did not previously issue a question.
        task = self.daily_choice
        action = _preparation_base(self.daily_preparation or '')
        if task in ('reach_out', 'find_words'):
            return True
        if task == 'timing':
            return 'の下書きを' in action
        if task == 'start_writing':
            return bool(re.fullmatch(r'(?:資料|ノート|メモ|参考資料|下書き)を(?:読み返し|見直し|読み直し)(?:た|ました)', action)
                        and not action.startswith('資料を読み返し'))
        return False

    @property
    def multiple_checks(self):
        return bool(self.daily_preparation and self.daily_choice in _EVERYDAY_ACTIONS
                    and not _EVERYDAY_ACTIONS[self.daily_choice].fullmatch(_preparation_base(self.daily_preparation)))

    @property
    def followup_decision(self):
        # After the full invitation has been named, use the decision only.
        # Older cases keep their exact question wording for answer replay.
        if self.daily_choice == 'enrollment' and ('誘われた' in self.subject or 'の体験レッスン' in self.subject):
            return '申し込むかどうか'
        if self.daily_choice in ('attendance', 'outing') and '誘われた' in self.subject and self.multiple_checks:
            return '参加するかどうか' if self.daily_choice == 'attendance' else '行くかどうか'
        return self.daily_decision

    @property
    def task_difficulty(self):
        return self.daily_choice in _TASK_PREPARATIONS

    @property
    def task_approach(self):
        if not self.task_difficulty:
            return ''
        # Ask about the stated task. Even a wish to finish does not
        # establish which stage the writer has reached.
        for ending, verb in (('書きたい', '書く'), ('やりたい', 'やる'), ('したい', 'する')):
            if self.subject.endswith(ending):
                return self.subject.removesuffix(ending) + verb
        return self.subject.removesuffix('たい') + 'る'

    @property
    def task_timing(self):
        if not self.daily_task:
            return ''
        if self.daily_choice == 'study' and self.task_verb in ('する', 'やる'):
            return f'{self.daily_task}にいつ取り組むか'
        verb = 'する' if self.task_verb == 'やる' else self.task_verb
        return f'{self.daily_task}をいつ{verb}か'


# The calendar constraint is explicit. Whether it can move and what
# should come first are separate answers, never a completed decision.
_SCHEDULE_PLAN = r'(?:先約|(?:別の|前からの|ほかの|他の|家族との|友達との|友人との|仕事の)?(?:予定|約束))'
_SCHEDULE_ANSWERS = (
    re.compile(rf'(?P<plan>{_SCHEDULE_PLAN})が(?:(?:ある|入ってい?る)(?:から(?:です)?|ので(?:す)?)?|(?:あります|入ってい?ます)(?:から)?)'),
    re.compile(r'(?P<check>(?:先約|予定|約束|日程|時間)(?:を変更できる|を変えられる|をずらせる|が重なる|が重ならない|がかぶる|がかぶらない)か)'
               r'(?:どうか)?(?:を)?(?:確認したい|確かめたい)(?:です)?'),
    re.compile(r'(?P<value>(?:先約|先にした約束|前からの約束|相手との約束|自分の予定|家族との約束|友人との約束|友達との約束)(?:を守る|を優先する|を大切にする)こと)'
               r'(?:です|を大切にしています)?'),
)


def schedule_steps(scene, answers):
    if not scene or scene.reflection or scene.daily_choice or scene.comparison or not scene.pending or not 1 <= len(answers) <= 3:
        return None
    rows = [pattern.fullmatch(words.strip().rstrip('。．.')) for pattern, words in zip(_SCHEDULE_ANSWERS, answers)]
    return rows if all(rows) else None


def pending_experience(memo, action, *, issued_prompt=None):
    # The original, shorter prompt for a named outing also owns its replies.
    scene = open_experience(memo, action, issued_prompt=issued_prompt)
    if scene and scene.pending:
        if invitation := pending_invitation(memo, action):
            return scene._replace(prompt=invitation[1])
        return scene
    return None


# The writer can have a concern or a wish without having made a choice.
# Require each whole answer, including who wants what. In particular a
# second wish is not the criterion for deciding between the two.
_WEIGHING_CONCERN = re.compile(
    r'(?:(?P<rest>(?:(?:その日|週末|休日|休みの日|今日|明日)は)?(?:家で|自宅で|一人で|ひとりで)?'
    r'(?:少し)?(?:(?:ゆっくり|のんびり)?(?:休みたい|過ごしたい|体を休めたい)|ゆっくりしたい|のんびりしたい))|'
    r'(?P<worry>(?:(?:自分の|今の)?(?:仕事|作業|課題|宿題)が(?:時間までに|今日中に)?終わるか|'
    r'(?:締め切り|締切|時間|終電)に間に合うか|(?:帰り|帰宅|帰る時間)が遅くなる(?:の|こと)(?:が)?|'
    r'(?:翌日|次の日)に響く(?:の|こと)(?:が)?)(?:不安|心配))|'
    r'(?P<topic>チケット代|参加費|交通費|費用|出費|お金|予算|時間|帰りの時間|体調|体力|'
    r'(?:翌日|次の日|明日)の(?:仕事|予定|学校|授業|体調)|(?:仕事の)?(?:締め切り|締切))'
    r'(?:が気にな(?:る|ります|ってい?る|ってい?ます)|が(?P<mood>不安|心配))?)(?:です)?')
_WEIGHING_WISH = re.compile(
    rf'(?P<wish>(?:久しぶりに|また|もっと|直接|ゆっくり|少し)?'
    rf'(?:(?:(?:{_REQUEST_PERSON}|みんな|皆|相手)(?:と|に))?(?:会い|話し|話をし|一緒に過ごし|行き|参加し|楽しみ)|'
    rf'(?:(?:{_REQUEST_PERSON}|みんな|皆|相手)を)?(?:手伝い|助け)|'
    rf'(?:(?:{_REQUEST_PERSON}|みんな|皆|相手)の)?(?:力になり|役に立ち)|'
    r'(?:生で)?(?:聴き|聞き|見|観)|引き受け)たい)(?:です|気持ちも(?:ある|あります))?')
_WEIGHING_VALUE = re.compile(
    r'(?P<value>(?:(?:自分の|今の)?(?:体調|体力|健康|予定|時間|仕事|気持ち|都合)|'
    r'(?:家族|友達|友人)との時間|休む時間|締め切り|締切|約束|予算)'
    r'(?:を(?:優先し|大切にし|大事にし|守り)(?:たい)|を(?:優先する|大切にする|大事にする|守る)こと)?|'
    r'(?:無理を?しない|(?:次の日|翌日)に(?:響かない|疲れを残さない)|自分のペースを守る)(?:こと)?)'
    r'(?:です)?')


# The action may be preparation. Reading a message is not replying,
# checking a price is not buying, and checking the weather is not going out.
def _daily_pair(first, second):
    # Accept each side once, in the writer's order. Two variations of
    # the same side are not evidence of a choice between the two.
    separator = r'か[、，,]?(?:それとも[、，,]?)?'
    return rf'(?:{first}{separator}{second}か|{second}{separator}{first}か)'


class _TimedTask(NamedTuple):
    objects: str
    verbs: str
    preparation: str
    concern: str
    wish: str
    value: str
    ask: str


_TIMED_TASKS = {
    'laundry': _TimedTask('洗濯', 'する|やる|済ませる', '天気予報|天気|洗濯物の量',
                          '天気|雨|干す場所|乾くかどうか|洗濯物の量|音',
                          '(?:外|部屋|室内)に干し|部屋干しし|早く乾かし',
                          '乾きやすさ|干す場所|天気|静かさ', 'どんなふうに洗濯したいですか？'),
    'writing': _TimedTask('レポート|報告書|原稿|企画書', '書く|仕上げる|まとめる', '締め?切り?|期限|資料|提出期限',
                          '締め?切り?|期限|提出期限|内容|集中力|進み具合',
                          '(?:落ち着いて|集中して|丁寧に|ゆっくり)?(?:書き|仕上げ|まとめ)',
                          '正確さ|丁寧さ|集中できる時間|締め?切り?|期限', 'どんなふうに書きたいですか？'),
    'study': _TimedTask('宿題|課題|予習|復習', 'する|やる|済ませる|終わらせる|進める', '残りのページ数|締め?切り?|提出期限|範囲',
                        '締め?切り?|提出期限|残りの量|残りのページ数|集中力',
                        '(?:落ち着いて|集中して|丁寧に|ゆっくり)?(?:取り組み|進め)',
                        '集中できる時間|丁寧さ|提出期限|理解すること', 'どう進めたいですか？'),
    'chore': _TimedTask('掃除|片付け|片づけ|洗い物', 'する|やる|済ませる|終わらせる', '掃除道具|洗剤の残り',
                        '音|物音|騒音|残りの量|近所への迷惑',
                        '(?:静かに|手早く|ゆっくり|少しずつ)(?:済ませ|片付け|進め)',
                        '静かさ|近所への配慮|手軽さ', 'どんなふうに進めたいですか？'),
}


def _task_options(kind, task):
    # A single task with two possible times. The second clause can omit
    # the object, but cannot replace the task or introduce a second actor.
    today = r'(?:今すぐ|今から|これから|今夜(?:のうちに)?|今日(?:のうちに|中に)?|今)'
    # 今日レポートを書く and レポートを今日書く have the same object.
    # Capture it once so an explicit second object must be identical.
    first = (rf'(?:(?P<{kind}_early>{today})は?)?(?P<{kind}_object>{task.objects})'
             rf'(?({kind}_early)を?|(?:は|を){today})')
    return (rf'(?P<{kind}>{first}(?P<{kind}_verb>{task.verbs})か[、，,]?'
            rf'明日(?:の朝|の午前中|の夜)?(?:に(?:する|回す)|に?(?:(?P={kind}_object)を?)?(?P={kind}_verb))か)')


_TASK_OPTIONS = '|'.join(_task_options(kind, task) for kind, task in _TIMED_TASKS.items())
_DAY_OPTIONS = _daily_pair(r'(?:外出する|出かける|出掛ける|散歩に行く|散歩する|外に出る)',
                           r'(?:家で|自宅で)?(?:ゆっくり)?休む')
_MEAL_OPTIONS = _daily_pair(r'(?:自炊する|家で作る|自分で作る|家で食べる|お?弁当にする)',
                            r'(?:外食する|外で食べる)')
_MEAL_NOUNS = _daily_pair(r'(?:自炊|お?弁当)', r'外食')
_TRAVEL_NOUNS = _daily_pair(r'徒歩', r'(?:バス|電車|タクシー)')
_TRAVEL_OPTIONS = _daily_pair(r'歩く', r'(?:バス|電車|タクシー)(?:に乗る|で行く|で帰る|にする)')
# The two complete noun choices must be distinct; repeat neither option.
_MEAL_SELECTION = _daily_pair(r'(?:自炊|お?弁当)にする', r'外食にする')
_TRANSPORT_NAMES = ('徒歩', 'バス', '電車', 'タクシー')
_TRAVEL_SELECTION = '|'.join(
    _daily_pair(first + 'にする', second + 'にする')
    for i, first in enumerate(_TRANSPORT_NAMES) for second in _TRANSPORT_NAMES[i+1:])
_INVITED_BY = rf'(?:(?:{_REQUEST_PERSON})(?:に|から)誘われた)?'
_CONSULT_SOMEONE = rf'(?:{_HELP_CONTACT}|誰か|だれか)に相談(?:する|しよう)'
_WORK_ALONE = r'(?:一人|ひとり|自分)で(?:考える|進める|やる|調べる|解決する|判断する|決める)'
_CONSULT_OPTIONS = _daily_pair(_CONSULT_SOMEONE, _WORK_ALONE)
_EVENT_WHEN = r'(?:(?:今度|次|今週|来週|週末|今月|来月|今日|明日|土曜(?:日)?|日曜(?:日)?)の)?'
_EXHIBITION = r'(?:写真展|展覧会|展示会|個展|作品展|美術館|博物館|科学館|図書館|映画館|演奏会|コンサート)'
_GATHERING = r'(?:同窓会|懇親会|交流会|食事会|飲み会|読書会|勉強会|説明会|イベント|歓迎会|送別会)'
_COURSE_SUBJECT = r'(?:陶芸|料理|英会話|書道|絵画|ヨガ|音楽|写真|水泳)'
_COURSE = rf'(?:{_COURSE_SUBJECT}(?:教室(?:の体験レッスン)?|の体験レッスン)|(?:市民|公開|体験|オンライン)?講座|講習会|研修|セミナー|ワークショップ|体験レッスン)'
_EVENT_CHECK = r'(?:日程|開催日|開催日時|予定表|予定|カレンダー|時間|会場|場所|行き方|料金|費用|参加費|交通費)'
_READ_INVITE = r'(?:案内|案内文|パンフレット|メール)を(?:読んだ|読みました|見た|見ました|読み返した|読み返しました)'
_VISIT_WISH = r'(?:久しぶりに|直接|ゆっくり)?(?:(?:友達|友人|みんな)と(?:話し|会い)|(?:友達|友人|みんな)に会い|交流し|楽しみ)たい'
_DAILY_EXPLANATION = r'(?:(?<=[るうむい])(?:んです|んだ|のです))?'
_EVERYDAY_OPTIONS = re.compile(
    _DECISION_SELF +
    r'(?:(?P<day>(?:(?:今日|明日|土日|週末|休日|休みの日|次の休み)(?:は|に)?[、，,]?)?'
    rf'{_DAY_OPTIONS})|'
    r'(?P<meal>(?:(?:今夜|今日|明日|お?昼(?:ご飯|ごはん)?|[朝昼夕]食|[朝夕晩夜](?:ご飯|ごはん|飯))(?:は|に)?[、，,]?)?'
    rf'(?:{_MEAL_OPTIONS}|{_MEAL_NOUNS}|{_MEAL_SELECTION}))|'
    r'(?P<travel>(?:(?:帰り|行き)は[、，,]?|(?:駅|家|会社|学校|職場|目的地)まで)?'
    rf'(?:{_TRAVEL_OPTIONS}|{_TRAVEL_NOUNS}|{_TRAVEL_SELECTION}))|'
    r'(?P<purchase>(?P<item>(?:新しい|欲しかった|気になっている|この|その)?(?:バッグ|かばん|鞄|リュック|バックパック|靴|スニーカー|ブーツ|服|コート|ジャケット|'
    r'財布|時計|本|電子書籍|自転車|スマホ|パソコン|ノートパソコン|タブレット|イヤホン|カメラ|ゲーム|家具|机|椅子|ソファ))を(?:買うか(?:どうか|[、，,]?買わないか)?|買おうか))|'
    r'(?P<timing>(?:今|今すぐ|今日(?:のうちに|中に)?)(?P<message>返事|返信)(?:を)?するか[、，,]?'
    r'明日(?:に|の朝に)?(?:(?P=message)を?)?するか)|'
    rf'(?P<consult>{_CONSULT_OPTIONS}|{_CONSULT_SOMEONE}か(?:どうか)?)|'
    rf'(?P<outing>{_INVITED_BY}{_EVENT_WHEN}(?:{_EXHIBITION}|{_GATHERING})に(?:行く|行こう)か(?:どうか|[、，,]?行かないか)?)|'
    rf'(?P<attendance>{_INVITED_BY}{_EVENT_WHEN}(?:{_GATHERING}|{_COURSE})に参加(?:する|しよう)か(?:どうか|[、，,]?参加しないか)?)|'
    rf'(?P<enrollment>{_INVITED_BY}{_EVENT_WHEN}{_COURSE}に申し込(?:む|もう)か(?:どうか|[、，,]?(?:今回は)?見送るか)?)|'
    rf'{_TASK_OPTIONS})'
    r'(?P<link>で|を|は)?[、，,]?(?P<degree>まだ(?:少し|ちょっと)?|少し|ちょっと)?'
    r'(?P<state>迷う|迷います|迷ってい?(?:る|ます)|悩む|悩みます|悩んでい?(?:る|ます)|'
    r'(?:考え|迷い|悩み)中(?:だ|です)?|考えてい?(?:る|ます)|決めかねてい?(?:る|ます)|'
    r'決め(?:られ|きれ|切れ)(?:ない(?:です)?|ません)|(?:決めて|決まって)(?:い?ない(?:です)?|いません))' + _DAILY_EXPLANATION)
_EVERYDAY_ACTIONS = {
    'consult': re.compile(r'(?:相談したいこと|聞きたいこと|質問|要点|状況)を(?:メモし|整理し|まとめ)(?:た|ました)|'
                          r'(?:資料|メモ|メール|メッセージ)を(?:読み返し|確認し|見直し)(?:た|ました)'),
    'outing': re.compile(rf'(?:{_EVENT_CHECK}|開館時間|営業時間|開演時間|入場料|休館日|天気予報)を(?:調べ|確認し|見)(?:た|ました)|{_READ_INVITE}'),
    'attendance': re.compile(rf'{_EVENT_CHECK}を(?:調べ|確認し|見)(?:た|ました)|{_READ_INVITE}'),
    'enrollment': re.compile(rf'(?:{_EVENT_CHECK}|受講料|締め?切り?|募集要項|申込期限|持ち物|開催時間|空き状況|内容)を(?:調べ|確認し|見)(?:た|ました)|{_READ_INVITE}'),
    **{kind: re.compile(rf'(?:予定表|予定|カレンダー|明日の予定|時計|{task.preparation})を(?:見|調べ|確認し)(?:た|ました)')
       for kind, task in _TIMED_TASKS.items()},
    'meal': re.compile(r'(?:冷蔵庫(?:の中)?|食材|献立|メニュー|近くの店|お店|予算)を(?:見|調べ|確認し)(?:た|ました)'),
    'travel': re.compile(r'(?:(?:バス|電車)の)?(?:時刻表|時間|運賃|ルート|地図|天気予報|天気)を(?:見|調べ|確認し|比べ)(?:た|ました)'),
    'day': re.compile(r'(?:天気予報|天気|予定|カレンダー|時刻表|地図)を(?:見|調べ|確認し)(?:た|ました)'),
    'purchase': re.compile(r'(?:値段|価格|予算|残高|口コミ|レビュー|サイズ|重さ|容量|寸法|素材|在庫|色)を(?:見|調べ|確認し|比べ)(?:た|ました)|'
                           r'(?:口コミ|レビュー)を(?:読んだ|読みました)'),
    'timing': re.compile(r'(?:返事|返信|メール|メッセージ|LINE)の下書きを(?:見直し|読み返し|確認し)(?:た|ました)|'
                         r'(?:メール|メッセージ|LINE|連絡|内容|文面)を(?:確認した|確認しました|読んだ|読みました|読み返した|読み返しました)'),
}


def _daily_status(subject, state):
    # Keep thinking about an option distinct from difficulty choosing it.
    # This phrase also identifies the uncompleted decision in the saved map.
    if state.endswith('考えている'):
        return f'{subject}を{state}'
    if state.endswith(('決めかねている', '決められない', '決めていない', '決めきれない', '決まっていない')):
        return f'{subject}、{state}'
    return f'{subject}で{state}'


_HELD_INTENT = re.compile(
    _DECISION_SELF +
    rf'(?P<intent>(?P<decline>(?:(?:{_HELP_CONTACT})(?:に|から)頼まれた)?'
    r'(?:(?:今日|明日|週末|来週|今度)の)?(?:シフトの交代|残業|休日出勤|手伝い|当番|飲み会|食事会|誘い|お誘い|お願い)を断りたい)|'
    rf'(?P<ask_help>{_HELP_CONTACT}に(?:手伝いを頼みたい|助けを求めたい|相談したい|手伝ってほしい))|'
    rf'(?P<offer_help>{_HELP_CONTACT}(?:を手伝いたい|を助けたい|の力になりたい|に声をかけたい)))'
    r'(?:と思ってい?る|と思ってい?ます(?=けど|けれど|が))?(?P<link>(?:んだ|んです|のです|です)?(?:けど|けれども?|が)|のに)[、，,]?(?P<degree>まだ|少し|なかなか|どうしても)?'
    r'(?P<state>(?:言い出せ|言え|切り出せ|伝えられ|声をかけられ)(?:ない(?:です)?|ません)|'
    r'(?:声をかけるのを|話すのを|伝えるのを)?(?:ためらって|躊躇って|躊躇して)い?(?:る|ます))' + _DAILY_EXPLANATION)
# A task can be hard to start or to get on with. Looking at a due
# date or opening a book establishes neither progress nor its absence.
_TASK_INTENT = re.compile(
    _DECISION_SELF +
    rf'(?P<intent>(?P<start_writing>(?:{_TIMED_TASKS["writing"].objects}|資料|文章|発表原稿|発表資料|説明文)を(?:書き|仕上げ|まとめ)たい)|'
    r'(?P<start_study>(?:(?:英語|試験|資格|テスト|受験)の)?勉強を(?:し|始め|進め)たい|'
    r'(?:宿題|課題|予習|復習)を(?:し|やり|進め)たい)|'
    r'(?P<start_cleaning>(?:(?:自分の)?(?:部屋|机の上|家|台所|キッチン|本棚)を)?'
    r'(?:片[付づ]け|掃除し)たい|(?:片[付づ]け|掃除)をしたい))'
    r'(?:と思ってい?る|と思ってい?ます(?=けど|けれど|が))?(?P<link>(?:んだ|んです|のです|です)?(?:けど|けれども?|が)|のに)[、，,]?(?P<degree>まだ|なかなか|どうしても|つい)?'
    r'(?P<state>(?:始められ|取り[掛か]かれ|手を[付つ]けられ)(?:ない(?:です)?|ません)|'
    r'手に[付つ](?:かない(?:です)?|きません)|'
    r'(?:始められて|取り[掛か]かれて|手を[付つ]けられて)い(?:ない(?:です)?|ません)|'
    r'後回しにしてい?(?:る|ます)|先延ばしにしてい?(?:る|ます))' + _DAILY_EXPLANATION)
_TASK_PREPARATIONS = {
    'start_writing': r'(?:資料|提出期限|期限|締め?切り?)を(?:確認し|見)(?:た|ました)|'
                     r'(?:資料|ノート|メモ|参考資料|下書き)を(?:読み返し|見直し|読み直し)(?:た|ました)',
    'start_study': r'(?:教科書|参考書|問題集|ノート)を(?:開いた|開きました|用意した|用意しました)|'
                   r'(?:試験日|範囲|予定表|時間割)を(?:確認し|見)(?:た|ました)',
    'start_cleaning': r'(?:掃除道具|ゴミ袋|ごみ袋)を用意し(?:た|ました)|'
                      r'(?:片[付づ]ける場所|掃除する場所)を確認し(?:た|ました)',
}
_HELD_PREPARATIONS = {
    'decline': r'(?:勤務表|予定|日程|カレンダー)を(?:確認し|見)(?:た|ました)',
    'ask_help': r'(?:作業の残り|残りの作業|進み具合|資料)を(?:確認し|見)(?:た|ました)',
    'offer_help': r'(?:作業の様子|様子|進み具合)を(?:確認し|見)(?:た|ました)',
}
_MESSAGE_PREPARATION = (r'(?:返信|返事|メール|メッセージ)の下書きを作(?:った|りました)|'
                        r'(?:話したいこと|伝えたいこと|相談したいこと|要点)をメモし(?:た|ました)|'
                        r'(?:メール|メッセージ)を読み返し(?:た|ました)')
_HELD_CONTACT_CONCERN = rf'(?:相手|{_HELP_CONTACT})の(?:反応|気持ち|都合|負担|時間)|タイミング|伝え方|言い方'
_HELD_MANNER = r'(?:(?:早めに|直接|丁寧に|正直に|落ち着いて|きちんと|自分の言葉で)(?:伝え|話し)|気持ちを伝え)たい'
_HELD_PRIORITY = r'正直さ|誠実さ|丁寧さ|自分の気持ち|相手の気持ち|相手の都合|相手の時間|相手のペース|本人の意思'


_FIRST_CHECK = re.compile(r'^(?:とりあえず|ひとまず|まず|一応|先に|ついさっき|さっき|先ほど|念のために?|念の為に?|ひと通り|一通り|ざっと)[、，,]?')
_ONLY_ITEM = re.compile(r'^([^。を]{1,24}?)だけ(?:は|先に|を|でも)?')


def _limited_check(action):
    # A new surface can ask about the actual step taken. Keep legacy
    # prompts stable: old answers are bound to their exact question.
    return bool(re.match(r'^[^。を]{1,24}?だけ(?:は|先に)', action))


def _preparation_base(action):
    """Match completed 〜てみた / 〜ておいた against the same allowed preparation.

    Only the eligibility check uses this form. Keep the actual attempt or
    advance preparation in the evidence, the response and the saved map.
    """
    # A first step or a check on just one item is still a preparation.
    # Only validate a complete action with an allowed object and verb.
    # Never strip a qualifier from its display or its evidence.
    action = _FIRST_CHECK.sub('', action)
    # Yesterday qualifies the draft, not the review. Keep it in the
    # actual response. Only the object check uses this reduced form.
    action = re.sub(r'^(?:昨日|一昨日|今日|今朝|さっき|前に|以前)(?:書いた|作った)(?=下書きを(?:読み返し|見直し|読み直し))', '', action)
    # Only the degree of an actual check may intervene. The object, the
    # checking verb and the completed tense still have to match below.
    action = re.sub(r'を(?:ざっと|ひと通り|一通り)(?=(?:確認し|チェックし|見|調べ|読み返し))', 'を', action)
    action = _ONLY_ITEM.sub(r'\1を', action)
    # A completed check can be phrased colloquially. Match only the
    # final verb, then require the usual actor, object and choice pairing.
    action = re.sub(r'をチェックし(?=た$|ました$|て(?:み(?:た|ました)|お(?:いた|きました))$)', 'を確認し', action)
    return re.sub(r'([てで])(?:み(?:た|ました)|お(?:いた|きました))$',
                  lambda m: 'た' if m[1] == 'て' else 'だ', action)


def _plain_preparation(action):
    for polite, plain in (('読みました', '読んだ'), ('作りました', '作った'), ('開きました', '開いた'),
                          ('おきました', 'おいた'), ('ました', 'た')):
        if action.endswith(polite):
            return action.removesuffix(polite) + plain
    return action


def _held_intent(match, action):
    if match.re is _TASK_INTENT:
        kind = next(k for k in _TASK_PREPARATIONS if match[k])
        expected = _TASK_PREPARATIONS[kind]
    else:
        kind = next(k for k in _HELD_PREPARATIONS if match[k])
        expected = _HELD_PREPARATIONS[kind] + '|' + _MESSAGE_PREPARATION
    if action and not re.fullmatch(expected, _preparation_base(action)):
        return None
    # Preserve the stated intention. The reason, any progress and the
    # outcome are unknown. Never substitute an earlier failure.
    link = 'のに' if match['link'] == 'のに' else 'けれど'
    state = re.sub(r'^手に([付つ])きません$', r'手に\1かない', match['state'])
    state = re.sub('ません$', 'ない', state.removesuffix('です'))
    state = re.sub(r'てい?(?:る|ます)$', 'ている', state)
    state = (match['degree'] or '') + state
    subject = match['intent']
    observed = f'{subject}{link}、{state}のですね。'
    prompt = observed + '今、気になっていることはありますか？'
    if kind == 'start_writing' and re.search(r'(?:見直し|読み直し|(?:ノート|メモ|下書き|参考資料)を読み返し)(?:た|ました)$', _preparation_base(action)):
        if re.search(r'(?:書いた|作った)下書きを', action):
            prompt = observed + '下書きの続きを書くうえで、今、気になっていることはありますか？'
        else:
            prompt = observed + '書き始める前に、何か気にかかっていることはありますか？'
    elif _limited_check(action):
        if kind == 'decline' and '下書き' in action:
            prompt = observed + '返事をする前に、何か気になることはありますか？'
        elif kind == 'start_writing':
            prompt = observed + '書き始めるうえで、引っかかっていることはありますか？'
    if action:
        observed += _plain_preparation(action) + 'と伺いました。'
    return OpenExperience(prompt, observed, subject, state, pending=True, daily_choice=kind,
                          daily_preparation=action, held_link=link)


def daily_clauses(text):
    """Separate complete diary sentences without changing the stored quotation."""
    return tuple(part.strip() for part in re.split(r'。\s*|[\r\n]\s*', text))


_DAILY_VOLITION = {
    'しよう': 'する', '出かけよう': '出かける', '出掛けよう': '出掛ける', '行こう': '行く',
    '出よう': '出る', '休もう': '休む', '食べよう': '食べる', '作ろう': '作る',
    '歩こう': '歩く', '乗ろう': '乗る', '帰ろう': '帰る',
}
_DAILY_VOLITION_END = re.compile('(?:' + '|'.join(_DAILY_VOLITION) + ')(?=か)')


def _daily_option(text):
    # First preserve the exact reading of already issued questions. Only
    # resolve volitional endings directly before the choice particle.
    if match := _EVERYDAY_OPTIONS.fullmatch(text):
        return match
    plain = _DAILY_VOLITION_END.sub(lambda m: _DAILY_VOLITION[m[0]], text)
    if plain != text and (match := _EVERYDAY_OPTIONS.fullmatch(plain)):
        if any(match[k] for k in ('day', 'meal', 'travel')):
            return match


_PREPARATION_LINK = re.compile(r'(?:(?<=[るす])け(?:ど|れども?)|(?<=す)が)[、，,]?$')


def _daily_preparations(kind, action):
    """Check each part against the same choice, with no inferred subject or outcome."""
    def accepted(part):
        return _EVERYDAY_ACTIONS[kind].fullmatch(_preparation_base(part))

    if accepted(action):
        return True
    # A leading ひとまず or とりあえず contains と but does not join objects.
    # Preserve the original phrase outside of the eligibility check.
    action = _FIRST_CHECK.sub('', action)
    if _FIRST_CHECK.match(action):
        return False
    # A single verb may govern two objects, e.g. 日程と受講料を確認した.
    if pair := re.fullmatch(r'([^とを。]{1,24})と([^とを。]{1,24})(を[^。]{1,12})', action):
        first, second, verb = pair.groups()
        return first != second and bool(accepted(first + verb) and accepted(second + verb))
    # Restore only the inflection and object marker for validation. Both
    # clauses must be preparations, even if the choice itself is explicit.
    if joined := re.fullmatch(r'([^。]{1,25}を[^。]{1,6})(て|で)(?:から)?[、，,]?'
                              r'([^。をも]{1,24})[をも]([^。]{1,12})', action):
        first, ending, obj, verb = joined.groups()
        past = first + ('た' if ending == 'て' else 'だ')
        return bool(accepted(past) and accepted(obj + 'を' + verb))
    parts = daily_clauses(action)
    if len(parts) != 2 or not accepted(parts[0]):
        return False
    return bool(accepted(parts[1].replace('も', 'を', 1)))


def _everyday_choice(memo, action):

    # Keep the two facts in a single memo in either order. A separate
    # action field can hold two checks about the same pending choice.
    if message := messages.pending_message(memo, action):
        return message
    if not action and len(parts := daily_clauses(memo)) == 2:
        first, second = parts
        if not first or not second:
            return None
        option_first = (_daily_option(first) or _HELD_INTENT.fullmatch(first)
                        or _TASK_INTENT.fullmatch(first))
        memo, action = (first, second) if option_first else (second, first)
    if held := _HELD_INTENT.fullmatch(memo) or _TASK_INTENT.fullmatch(memo):
        return _held_intent(held, action)
    # The connective is not itself a decision. Require a complete matched
    # preparation below and retain the two original fields for replay.
    if action:
        memo = _PREPARATION_LINK.sub('', memo)
    if not (match := _daily_option(memo)):
        return None
    kind = next(key for key in _EVERYDAY_ACTIONS if match[key])
    if action and not _daily_preparations(kind, action):
        return None
    # Keep both alternatives in source order. Avoid introducing another
    # question inside the observation when the writer used それとも.
    subject = re.sub('か[、，,]?それとも[、，,]?', 'か、', match[kind], count=1)
    decision = ''
    # The existing opposite-action question already asks for a priority.
    # Its answer must not be reinterpreted as a concern.
    if not action and subject.endswith(('行かないか', '参加しないか')) and _pending_decision(memo):
        return None
    if kind == 'travel' and ((subject.startswith('帰りは') and 'で行く' in subject)
                             or (subject.startswith('行きは') and 'で帰る' in subject)
                             or any(mode not in subject for mode in re.findall(r'(バス|電車)の', action))):
        return None
    if kind == 'purchase':
        subject = match['item'] + 'を買うかどうか'
    elif kind == 'consult':
        # A wish for advice is not proof that the writer contacted anyone.
        decision = re.search(_CONSULT_SOMEONE, subject)[0].replace('しよう', 'する') + 'かどうか'
        if 'かどうか' in subject or re.fullmatch(_CONSULT_SOMEONE + 'か', subject):
            subject = decision
        else:
            subject = re.sub(r'(?<=[るう])か[、，,]?(?=.+か$)', 'か、', subject, count=1)
    elif kind in ('outing', 'attendance', 'enrollment'):
        stem, verb = subject.rsplit('に', 1)
        decision = stem + 'に' + {'outing': '行く', 'attendance': '参加する', 'enrollment': '申し込む'}[kind] + 'かどうか'
        if '見送る' in verb:
            subject = re.sub(r'か[、，,]?(?=(?:今回は)?見送る)', 'か、', subject)
        else:
            subject = decision
    elif kind == 'timing':
        subject = re.sub(r'(返事|返信)する', r'\1をする', subject)
    # Keep punctuation in already issued questions. Only insert the
    # separator at an option boundary, never within 出かける.
    subject = re.sub(r'か(?=家で|自宅で|ゆっくり|休む|明日|外出|出かけ|出掛け|散歩|外に出る)', 'か、', subject)
    if kind in ('meal', 'travel'):
        subject = re.sub(r'か[，,]?(?=外|バス|電車|タクシー|徒歩|歩く|自炊|自分で|家で|お?弁当)', 'か、', subject)
    wording = match['state']
    if wording.startswith(('迷', '悩')):
        if match['link'] in ('を', 'は'):
            return None
        state = '迷っている' if wording.startswith('迷') else '悩んでいる'
    elif wording.startswith('考え'):
        state = '考えている'
    elif wording.startswith('決めかね'):
        state = '決めかねている'
    elif wording.startswith('決められ'):
        state = '決められない'
    elif wording.startswith(('決めきれ', '決め切れ')):
        state = '決めきれない'
    elif wording.startswith('決まって'):
        state = '決まっていない'
    else:
        state = '決めていない'
    state = (match['degree'] or '') + state
    observed = _daily_status(subject, state) + 'のですね。'
    if _limited_check(action) and kind in _TIMED_TASKS:
        prompt = f'{subject}、今の時点で気になることはありますか？'
    elif _limited_check(action) and kind == 'travel' and subject.startswith('帰りは'):
        prompt = f'{subject}、選ぶときに気になることはありますか？'
    elif kind == 'timing' and 'の下書きを' in action:
        prompt = observed + '返事をするうえで、今、気になっていることはありますか？'
    elif action and (_FIRST_CHECK.match(action) or _ONLY_ITEM.match(action)) and kind in ('timing', 'meal'):
        prompt = observed + ('返事をする時間について、何か気になることはありますか？' if kind == 'timing' else
                             'どちらにするか考えるとき、気になることはありますか？')
    elif kind == 'consult':
        prompt = f'{subject}、決めるうえで気になっていることはありますか？'
    elif decision or kind in _TIMED_TASKS:
        prompt = f'{subject}を考えるとき、何か気になることはありますか？'
    elif wording.startswith(('考え', '決')):
        prompt = observed + '今、気になっていることはありますか？'
    elif kind in ('meal', 'travel'):
        prompt = observed + 'どんなことが気になっていますか？'
    else:
        prompt = f'{subject}を考えるとき、何が気になっていますか？'
    if action:
        checks = daily_clauses(action)
        plain = _plain_preparation(checks[-1])
        if len(checks) == 2:
            first = _plain_preparation(checks[0])
            plain = first[:-1] + ('で' if first.endswith('だ') else 'て') + '、' + plain
        observed += plain + 'と伺いました。'
    timed = kind in _TIMED_TASKS
    return OpenExperience(prompt, observed, subject, state, pending=True, daily_choice=kind,
                          daily_preparation=action, daily_task=match[kind + '_object'] if timed else '',
                          task_verb=match[kind + '_verb'] if timed else '', daily_decision=decision)


_DAILY_TOPICS = {
    **dict.fromkeys(messages.KINDS, messages.TOPIC),
    'start_writing': _TIMED_TASKS['writing'].concern + '|書き出し|構成|提出期限|書き方|残り時間|時間',
    'start_study': _TIMED_TASKS['study'].concern + '|試験までの時間|試験日|時間|勉強の仕方|範囲|続けられるか',
    'start_cleaning': r'物の多さ|物の量|片[付づ]ける順番|掃除の順番|収納場所|時間|残りの量|かかる時間',
    'decline': _HELD_CONTACT_CONCERN + '|断り方|今後の関係|周りの反応',
    'ask_help': _HELD_CONTACT_CONCERN + '|頼み方|相談の仕方|迷惑にならないか',
    'offer_help': _HELD_CONTACT_CONCERN + '|声のかけ方|おせっかいにならないか|迷惑にならないか',
    'consult': rf'(?:{_HELP_CONTACT}|相手)の(?:負担|都合|反応|時間|予定|気持ち)|伝え方|相談の仕方|締め?切り?|時間|進め方',
    'outing': '混雑|混み具合|人混み|人の多さ|天気|雨|時間|帰りの時間|入場料|交通費|費用|体調|体力|予定|行き方',
    'attendance': '参加費|費用|交通費|日程|予定|帰りの時間|翌日の予定|体調|体力|参加者|雰囲気|時間',
    'enrollment': '日程|時間|開催時間|持ち物|空き状況|費用|受講料|参加費|締め?切り?|申込期限|内容|難しさ|仕事との両立|通えるかどうか',
    **{kind: f'明日の予定|疲れ|体調|時間|睡眠時間|眠気|体力|{task.concern}'
       for kind, task in _TIMED_TASKS.items()},
    'meal': '帰宅時間|帰りの時間|時間|疲れ|予算|食費|出費|栄養(?:バランス)?|食材|洗い物|後片付け|準備の時間',
    'travel': '雨|天気|暑さ|寒さ|疲れ|体力|時間|到着時間|混雑|運賃|交通費|遅刻|足元',
    'day': '天気|雨|暑さ|寒さ|疲れ|体調|体力|明日の予定|翌日の仕事|時間|交通費|混雑',
    'purchase': '値段|価格|予算|出費|お金|使い道|サイズ|使いやすさ|履き心地|必要かどうか|置き場所|重さ|持ち運びやすさ|容量|色|素材|着心地',
    'timing': '時間|時間帯|相手の都合|相手の反応|相手の気持ち|(?:返信|返事|メール)の内容|文面|言い方|伝え方',
}
_DAILY_WISHES = {
    **dict.fromkeys(messages.KINDS, messages.WISH),
    'start_writing': r'(?:まず)?(?:見出しを書き|資料を整理し|構成を考え|書き出しを決め|少しずつ書き|一行だけ書き)たい',
    'start_study': r'(?:まず)?(?:問題を解き|一問だけ解き|復習し|(?:毎日)?少しずつ(?:勉強し|進め)|教科書を読み)たい',
    'start_cleaning': r'(?:まず)?(?:(?:床|机の上|本棚|台所)から片[付づ]け|書類を整理し|少しずつ片[付づ]け|ゴミを捨て)たい',
    'decline': _HELD_MANNER + '|(?:誘ってくれたことにお礼を言い|お礼を言い|感謝を伝え|理由を説明し)たい',
    'ask_help': _HELD_MANNER + '|(?:必要なところだけ頼み|都合を聞き|都合を確認し|具体的に頼み)たい',
    'offer_help': _HELD_MANNER + '|(?:必要かどうか聞き|手伝いが必要か聞き|まず話を聞き|話を聞き|希望を聞き|さりげなく声をかけ)たい',
    'consult': r'話を聞いてほしい|(?:進め方を確認し|意見を聞き|相談し|アドバイスをもらい|自分で(?:考え|進め|決め)|考えを整理し)たい',
    'outing': rf'{_VISIT_WISH}|(?:ゆっくり|じっくり)?(?:作品を見|写真を見|絵を見|展示を見|見て回り|過ごし)たい',
    'attendance': rf'{_VISIT_WISH}|(?:早めに帰り|新しいことを学び|話を聞き|情報を集め)たい',
    'enrollment': r'(?:新しいことに挑戦し|新しいことを学び|仕事に(?:活かし|生かし)|基礎から学び|体験し|趣味を広げ|楽しく学び)たい',
    **{kind: rf'(?:早く終わらせ|早めに済ませ|ゆっくり休み|早く寝|少しずつ進め|{task.wish})たい'
       for kind, task in _TIMED_TASKS.items()},
    'meal': r'(?:(?:家で|外で|自宅で)?(?:ゆっくり|早く|すぐに)?(?:温かいものを|おいしいものを|好きなものを)?食べ|'
            r'(?:早く|ゆっくり)?休み|食費を抑え|洗い物を減らし|手間を省き)たい',
    'travel': r'(?:(?:時間に余裕を持って|余裕を持って|早く|無事に|濡れずに)(?:着き|帰り|行き)|'
              r'(?:少し|ゆっくり)?(?:歩き|体を動かし|運動し)|交通費を抑え|時間に間に合い)たい',
    'day': r'(?:少し|ゆっくり|家で|外で|家でゆっくり)?(?:気分転換(?:を)?し|散歩(?:を)?し|出かけ|休み|体を休め|のんびりし|外の空気を吸い|外に出)たい',
    'purchase': r'(?:(?:通勤|通学|仕事|旅行)(?:に|で)|毎日|長く|大切に|普段から)?(?:使い|履き|着|読み|持ち歩き|持っていき|持って行き)たい',
    'timing': r'(?:今|今日中に|明日|早く|すぐに|落ち着いて|ゆっくり|きちんと|丁寧に)?(?:(?:返事|返信|連絡)(?:を)?し|返し|考え|伝え|内容を確認し)たい',
}
_DAILY_CRITERIA = {
    **dict.fromkeys(messages.KINDS, messages.PRIORITY),
    'start_writing': _TIMED_TASKS['writing'].value + '|[分わ]かりやすさ|読みやすさ|自分のペース',
    'start_study': _TIMED_TASKS['study'].value + '|続けること|自分のペース|集中力|睡眠時間',
    'start_cleaning': '動きやすさ|使いやすさ|過ごしやすさ|取り出しやすさ|自分のペース|休む時間',
    **{kind: _HELD_PRIORITY for kind in _HELD_PREPARATIONS},
    'consult': '相手の時間|相手の都合|相手の気持ち|自分の気持ち|自分で考えること|自分のペース|正確さ|締め?切り?',
    'outing': '時間|体調|体力|自分のペース|予算|ゆっくり見られること|休む時間',
    'attendance': '時間|帰りの時間|体調|体力|予算|翌日の予定|次の日の予定|自分の気持ち|自分のペース',
    'enrollment': '学べる内容|内容|予算|日程|自分の時間|自分のペース|仕事との両立|通いやすさ|続けられること',
    **{kind: f'体調|睡眠時間|休む時間|体力|自分のペース|明日の予定|{task.value}'
       for kind, task in _TIMED_TASKS.items()},
    'meal': '休む時間|食費|予算|時間|手軽さ|おいしさ|栄養(?:バランス)?|体調|食事の時間|ゆっくり食べられること',
    'travel': '安全(?:性)?|体調|体力|時間|交通費|費用|自分のペース|時間に間に合うこと|安全に着くこと|疲れを残さないこと',
    'day': '天気|体調|体力|健康|休む時間|自分の気持ち|自分のペース|気分転換',
    'purchase': '使いやすさ|使う頻度|履き心地|着心地|値段|価格|予算|必要性|品質|長く使えること|軽さ|持ち運びやすさ',
    'timing': '相手の都合|相手の気持ち|自分の時間|時間帯|正確さ|丁寧さ|(?:正確に|丁寧に|早く)伝えること',
}
_THOUGHT_END = r'と思(?:う|います|ってい?(?:る|ます))(?:(?<=[うる])(?:んです|のです))?'
_CONCERN_END = (r'(?:気にな(?:(?:る|ってい?る)(?:んです|です)?|ります|ってい?ます)|'
                r'(?P<mood>心配|不安|気がかり)(?:なんです|です)?)')
# A degree can precede the whole concern, but cannot stand for one.
# Match in place so its full answer and the original wording stay bound.
_LEADING_DEGREE = {
    kind: re.compile(_DECISION_SELF + r'(?P<degree>少し|ちょっと|かなり|とても)[、，,]?'
                     rf'(?P<topic>{topics})(?:が|(?<=か))' + _CONCERN_END)
    for kind, topics in _DAILY_TOPICS.items()
}
_DAILY_ANSWERS = {
    kind: (
        re.compile(_DECISION_SELF + r'(?P<lead>気にな(?:る|ってい?る)のは[、，,]?)?'
                   rf'(?P<topic>{topics})'
                   r'(?(lead)(?:のことです|なんです|です)?|(?:(?:(?:(?<!か)(?<!こと)のこと)?が|(?<=か))(?P<degree>少し|ちょっと|かなり|とても|一番|いちばん)?'
                   + _CONCERN_END + r'|のことです|なんです|です)?)'),
        re.compile(_DECISION_SELF + rf'(?P<wish>(?:(?:できれば|できたら)[、，,]?)?(?:{_DAILY_WISHES[kind]}))(?:んです|のです|です|な?{_THOUGHT_END})?'),
        re.compile(_DECISION_SELF + r'(?P<focus>(?:大事にし|大切にし|優先し)たいのは[、，,]?)?'
                   rf'(?P<value>(?:{_DAILY_CRITERIA[kind]})(?(focus)|(?:を(?:一番|いちばん)?(?:大事にし|大切にし|優先し|重視し|守り)たい)?)'
                   rf'|無理をしない(?:こと)?)(?:です|(?<!たい)(?<!ない)が(?:大事|大切)です|(?<=たい){_THOUGHT_END})?'),
    ) for kind, topics in _DAILY_TOPICS.items()
}


def _purchase_use(subject):
    if re.search(r'(靴|スニーカー|ブーツ)を買う', subject):
        return '履き'
    if re.search(r'(服|コート|ジャケット)を買う', subject):
        return '着'
    return '読み' if re.search(r'(?:本|電子書籍)を買う', subject) else '使い'


def _everyday_followup(scene, rows):
    if scene.held_link:
        if len(rows) == 1:
            first = rows[0]
            particle = '' if first['topic'].endswith('か') else 'が'
            concern = first['mood'] + 'な' if first['mood'] else '気になる'
            heard = f"{first['topic']}{particle}{first['degree'] or ''}{concern}のですね。"
            if scene.task_difficulty:
                return 'pending_wish', heard + f'もし{scene.task_approach}としたら、どんなふうに取り組みたいですか？'
            ask = {'decline': 'もし断るとしたら、どんなふうに伝えたいですか？',
                   'ask_help': 'もし話を切り出すとしたら、どんなふうに伝えたいですか？',
                   'offer_help': 'もし声をかけるとしたら、どんなふうに関わりたいですか？'}
            return 'pending_wish', heard + ask[scene.daily_choice]
        if len(rows) == 2:
            moment = ('そのとき' if scene.task_difficulty else
                      '声をかけるとき' if scene.daily_choice == 'offer_help' else '相手に伝えるとき')
            return 'pending_priority', f"{rows[1]['wish']}のですね。{moment}、何を大切にしたいですか？"
        return None
    if scene.daily_decision:
        if len(rows) == 1:
            first = rows[0]
            degree = first.groupdict().get('degree') or ''
            concern = first['mood'] + 'な' if first['mood'] else '気になる'
            ask = {
                'consult': '今、ご自身はどうしたいと思っていますか？',
                'outing': 'もし行くとしたら、どんなふうに過ごしたいですか？',
                'attendance': 'もし参加するとしたら、どんなことをしたいですか？',
                'enrollment': 'もし申し込むとしたら、どんなことをしてみたいですか？',
            }
            if scene.daily_choice == 'enrollment' and 'の体験レッスン' in scene.subject:
                ask['enrollment'] = ('体験レッスンに参加するとしたら、どんなふうに学んでみたいですか？'
                                     if _limited_check(scene.daily_preparation) else
                                     'もし参加するとしたら、どんなことを試してみたいですか？')
            return 'pending_wish', f"{first['topic']}が{degree}{concern}のですね。{ask[scene.daily_choice]}"
        if len(rows) == 2:
            decision = scene.followup_decision
            return 'pending_priority', f"{rows[1]['wish']}のですね。{decision}を決めるとき、何を大切にしたいですか？"
        return None
    if len(rows) == 1:
        topic, mood = rows[0]['topic'], rows[0]['mood']
        degree = rows[0]['degree'] or ''
        if scene.daily_task or scene.daily_choice in ('meal', 'travel'):
            heard = f'{topic}が{degree}{mood}なのですね。' if mood else f'{topic}が{degree}気になるのですね。'
            if scene.daily_task:
                task = _TIMED_TASKS[scene.daily_choice]
                ask = task.ask if scene.daily_choice == 'laundry' else f'{scene.daily_task}は、{task.ask}'
                if scene.daily_choice == 'writing' and scene.task_verb != '書く':
                    ask = f'{scene.daily_task}は、どんなふうに{scene.task_verb[:-1]}たいですか？'
            elif scene.daily_choice == 'meal':
                ask = ('どんな食事にしたいですか？' if scene.initial_check else
                       '食事について、ご自身はどうしたいと思っていますか？')
            elif scene.subject.startswith('帰りは') or '帰るか' in scene.subject:
                ask = 'どんなふうに帰れたらいいと思いますか？'
            else:
                route, marker, _ = scene.subject.partition('まで')
                trip = route + 'までの移動' if marker else '移動'
                ask = f'{trip}について、何かご希望はありますか？'
            return 'pending_wish', heard + ask
        # Preserve the wording of previously issued prompts when the
        # concern carried no degree. Saved replies are bound to that text.
        concern = f'{topic}が{degree}' + (mood + 'な' if degree and mood else '気になる')
        if scene.daily_choice == 'purchase':
            use = _purchase_use(scene.subject)
            return 'pending_wish', f'{concern}のですね。買うとしたら、どんなときに{use}たいですか？'
        ask = 'どんなふうに過ごしたいですか？' if scene.daily_choice == 'day' else 'どんなふうに返事をしたいですか？'
        if scene.daily_choice == 'timing' and scene.initial_check:
            return 'pending_wish', f'{concern}のですね。{ask}'
        return 'pending_wish', f'{concern}中で、{ask}'
    if len(rows) == 2:
        if scene.daily_task:
            return 'pending_priority', f"{rows[1]['wish']}のですね。{scene.task_timing}を決めるとき、何を大切にしたいですか？"
        decide = {'day': '過ごし方', 'purchase': '買うかどうか', 'timing': '返事のタイミング',
                  'meal': 'どちらにするか', 'travel': '移動手段'}[scene.daily_choice]
        return 'pending_priority', f"{rows[1]['wish']}のですね。{decide}を決めるとき、何を大切にしたいですか？"


_WEIGHING_BARE = (_WEIGHING_CONCERN, _WEIGHING_WISH, _WEIGHING_VALUE)
_WEIGHING_WITH_SELF = tuple(re.compile(_DECISION_SELF + p.pattern) for p in _WEIGHING_BARE)
_WEIGHING_QUOTED_REVISION = re.compile(
    r'「(?P<old>[^「」]{1,64})」(?:の)?(?:ではなくて?|じゃなくて?)[、，,]? *'
    r'「(?P<new>[^「」]{1,64})」(?:です)?')
_WEIGHING_REVISION = re.compile(
    r'(?:いえ[、，,]|いや[、，,]|訂正(?:します)?[、，,。])?'
    r'(?P<old>[^「」『』。！？!?、，,\r\n]{1,64}?)(?:の)?(?:ではなくて?|じゃなくて?)[、，,]? *'
    r'(?P<new>[^「」『』。！？!?、，,\r\n]{1,64})')


class WeighingAnswer(NamedTuple):
    position: int
    words: re.Match
    replaces: int | None = None


# Two occasions reported in this record. The repeated request does not
# imply identical circumstances. A repeated action does not imply one aim.
_REPEAT_OCCASION = re.compile(
    _DECISION_SELF + r'前回も今回も[、，,]?(?P<who>同僚|先輩|上司|後輩|友人|友達|先生)(?:から|に)'
    r'(?:(?P<task>会議の進行|シフトの交代|残業|休日出勤|資料の作成|当番|手伝い|司会)を頼まれ|'
    r'(?P<outing>食事|飲み会|旅行|映画|ランチ|夕食|買い物)に誘われ)(?:た|ました)')
_TWO_REPLIES = re.compile(
    r'前回は(?P<then>引き受けた|断った|参加した|行った)[。．.]\s*今回は(?P<now>引き受けた|断った|参加した|行った)')
_AIM_AND_ACTIVITY = re.compile(
    r'(?P<aim>気分転換|体力づくり|体力作り|健康維持|健康|運動不足解消|勉強|仕事|ストレス解消|息抜き|試験対策)のために'
    r'(?P<act>散歩した|走った|本を読んだ|歩いた)')
_WALKED = (r'歩く時間を(?:長く|短く)(?:した|しました)|(?:公園|川沿い|近所)を歩(?:いた|きました)')
_ACTIVITY_DETAILS = {
    '散歩した': ('散歩の後', 'どんなふうに歩きましたか', _WALKED),
    '歩いた': ('歩いた後', 'どんなふうに歩きましたか', _WALKED),
    '走った': ('走った後', 'どんなペースで走りましたか',
            r'(?:(?:いつもより)?(?:ゆっくり|速く|早く)|自分のペースで)走(?:った|りました)'),
    '本を読んだ': ('読んだ後', 'どんな本を選びましたか',
            r'(?:好きな|新しい|短い)?(?:小説|本|参考書|エッセイ|専門書)を(?:選んだ|選びました|読んだ|読みました)'),
}


def _reply_prompt(occasion, now):
    item = occasion['task'] or occasion['outing'] + 'のお誘い'
    topic = (f"{occasion['who']}に頼まれた{item}" if occasion['task'] else f"{occasion['who']}からの{item}")
    if now in ('参加した', '行った'):
        choice = f"{occasion['who']}に誘われて、{occasion['outing']}に{now}"
    else:
        choice = f'{topic}を{now}'
    return f'今回、{choice}のは、どんな理由からですか？'


def selected_reply_prompt(memo, issued, *, last_prompt=None):
    """Bind a selected reply to the saved prompt, without reconstructing either action."""
    occasion = _REPEAT_OCCASION.fullmatch(memo.strip().rstrip('。．.！!'))
    if not occasion:
        return None
    choices = ('引き受けた', '断った') if occasion['task'] else ('参加した', '行った', '断った')
    for choice in choices:
        if issued != _reply_prompt(occasion, choice):
            continue
        # Only the shared-priority follow-up repeats the former choice.
        # Validate its literal pair against the actual issued question.
        former = ''
        if last_prompt and last_prompt.startswith('前回は'):
            matches = [c for c in choices if (c == '断った') != (choice == '断った')
                       and last_prompt.startswith(f'前回は{c}一方で、今回は{choice}のですね。')]
            if len(matches) != 1:
                return None
            former, = matches
        return OpenExperience(issued, '', former, choice, pending=True, comparison='reply')
    return None


def _compared_choices(memo, action):
    if not action:
        return None
    if (occasion := _REPEAT_OCCASION.fullmatch(memo)) and (pair := _TWO_REPLIES.fullmatch(action)):
        before, now = pair['then'], pair['now']
        allowed = {'引き受けた', '断った'} if occasion['task'] else {'参加した', '行った', '断った'}
        if before not in allowed or now not in allowed or (before == '断った') == (now == '断った'):
            return None
        prompt = _reply_prompt(occasion, now)
        event = re.sub('ました$', 'た', re.sub('^' + _DECISION_SELF, '', memo))
        observation = f'{event}のですね。前回は{before}一方で、今回は{now}と伺いました。'
        return OpenExperience(prompt, observation, before, now, pending=True, comparison='reply')
    if not memo.startswith('前回は') or not action.startswith('今回は'):
        return None
    first = _AIM_AND_ACTIVITY.fullmatch(memo[3:])
    last = _AIM_AND_ACTIVITY.fullmatch(action[3:])
    if (not first or not last or first['act'] != last['act']
            or first['aim'].replace('作り', 'づくり') == last['aim'].replace('作り', 'づくり')):
        return None
    act = last['act']
    _, ask, _ = _ACTIVITY_DETAILS[act]
    prompt = f"今回は{last['aim']}のために{act}のですね。{ask}？"
    observation = f"前回は{first['aim']}のために、今回は{last['aim']}のために{act}のですね。"
    return OpenExperience(prompt, observation, act, last['aim'], pending=True, comparison='activity')


_COMPARISON_REASON = re.compile(_DECISION_SELF +
    r'(?P<reason>締め切りが近かった|時間に余裕が(?:あった|なかった)|予定が(?:あった|なかった)|'
    r'先約があった|疲れていた|体調が悪かった|仕事が忙しかった|予定が空いていた)(?:から(?:です)?|ので)?')
_COMPARISON_INTENT = re.compile(_DECISION_SELF +
    r'(?P<intent>(?:自分の仕事|自分の予定|先約|体調)を優先したかった|'
    r'(?:同僚|先輩|後輩|友人|友達)の力になりたかった|(?:ゆっくり)?休みたかった|'
    r'(?:体調|自分の時間|友人との時間)を大切にしたかった)(?:です)?')
_COMPARISON_MOOD = re.compile(_DECISION_SELF +
    r'(?P<mood>(?:少し|とても)?(?:楽しかった|うれしかった|疲れた|疲れました|気持ちが軽くなった|気持ちが軽くなりました|'
    r'すっきりした|すっきりしました|落ち着いた|落ち着きました))(?:です)?')
_SHARED_PRIORITY = re.compile(_DECISION_SELF +
    r'(?P<shared>無理をしないこと|自分の(?:予定|仕事|体調|ペース|時間|気持ち)|一人の時間|体調|'
    r'健康|相手の都合|約束|時間に余裕を持つこと|楽しむこと)(?:です|でした)?')


# A quoted correction may replace one of these two complete clauses. Keep
# both source ranges on the original answer, including the particle も.
_REPLY_REASON = (r'締め切りが近かった|時間に余裕[がも](?:あった|なかった)|予定[がも](?:あった|なかった)|'
                 r'先約[がも]あった|疲れていた|体調[がも]悪かった|仕事[がも]忙しかった|予定[がも]空いていた|'
                 r'準備する時間[がも]なかった|準備[がも]間に合わなかった')
_REASON_PART = re.compile(rf'(?P<reason>{_REPLY_REASON})')
_REASON_PAIR = re.compile(_DECISION_SELF +
    rf'(?P<first>{_REPLY_REASON})し[、，,]?(?P<second>{_REPLY_REASON})(?:から(?:です)?|ので)?')


def _paired_reply_answers(answers):
    if not 1 <= len(answers) <= 3:
        return None
    text = answers[0].strip().rstrip('。．.')
    pair = _REASON_PAIR.fullmatch(text)
    if not pair or not _distinct_reasons(pair['first'], pair['second']):
        return None
    rows = [WeighingAnswer(0, _REASON_PART.fullmatch(text, *pair.span(key))) for key in ('first', 'second')]
    for position, raw in enumerate(answers[1:], 1):
        words = raw.strip().rstrip('。．.')
        if change := _WEIGHING_QUOTED_REVISION.fullmatch(words):
            targets = [i for i, row in enumerate(rows[:2]) if row.words['reason'] == change['old']]
            new = _REASON_PART.fullmatch(words, *change.span('new'))
            if (not new or len(targets) != 1 or any(row.replaces is not None for row in rows)
                    or change['old'].replace('も', 'が') == change['new'].replace('も', 'が')):
                return None
            rows[targets[0]] = WeighingAnswer(position, new, 0)
        elif match := (_COMPARISON_INTENT if len(rows) == 2 else _SHARED_PRIORITY).fullmatch(words):
            rows.append(WeighingAnswer(position, match))
        else:
            return None
    return rows if _distinct_reasons(rows[0].words['reason'], rows[1].words['reason']) else None


def _distinct_reasons(first, second):
    # Do not collapse repeated reasons or conflicting accounts of a plan.
    return re.split('[がも]', first, 1)[0] != re.split('[がも]', second, 1)[0]


def compared_reply_reasons(answers):
    """Current reasons only. The caller must check the original question and all follow-ups."""
    if not 1 <= len(answers) <= 3:
        return ()
    if pair := _paired_reply_answers(answers):
        return tuple(row.words['reason'] for row in pair[:2])
    patterns = (_COMPARISON_REASON, _COMPARISON_INTENT, _SHARED_PRIORITY)
    rows = [pattern.fullmatch(raw.strip().rstrip('。．.')) for pattern, raw in zip(patterns, answers)]
    return (rows[0]['reason'],) if all(rows) else ()


def _comparison_answers(scene, answers):
    if scene.comparison == 'reply':
        patterns = (_COMPARISON_REASON, _COMPARISON_INTENT, _SHARED_PRIORITY)
    else:
        detail = _ACTIVITY_DETAILS[scene.subject][2]
        patterns = (re.compile(_DECISION_SELF + rf'(?P<detail>{detail})'), _COMPARISON_MOOD, _SHARED_PRIORITY)
    rows = [pattern.fullmatch(raw.strip().rstrip('。．.')) for pattern, raw in zip(patterns, answers)]
    return [WeighingAnswer(i, row) for i, row in enumerate(rows)] if all(rows) else None


def _comparison_followup(scene, rows):
    if scene.comparison == 'reply' and len(rows) >= 2 and 'reason' in rows[1].groupdict():
        if len(rows) == 2:
            first, second = (row['reason'] for row in rows)
            if any(row.start() > 0 and '「' in row.string for row in rows):
                return 'choice_intent', f'今回は{first}し、{second}のですね。そのとき、どんな希望がありましたか？'
            return 'choice_intent', f'{first}し、{second}のですね。そのときは、どうしたいと思っていましたか？'
        rows = rows[1:]
    if len(rows) == 1:
        if scene.comparison == 'reply':
            return 'choice_intent', f"{rows[0]['reason']}のですね。そのとき、ご自身はどうしたいと思っていましたか？"
        after = _ACTIVITY_DETAILS[scene.subject][0]
        return 'choice_result', f'今回、{after}はどんな気持ちでしたか？'
    if len(rows) == 2:
        if scene.comparison == 'reply':
            lead = f'前回は{scene.subject}一方で、今回は{scene.feeling}のですね。'
        else:
            lead = '前回と今回で目的は違っていたのですね。'
        return 'shared_priority', lead + 'どちらのときにも大切にしていたことはありますか？'


def weighing_answers(scene, answers, *, allow_revisions=True):
    """Active concern, wish and criterion, each tied to its actual answer.

    Replacing a concern in the second answer is not an expression of a wish.
    The old words must name exactly one active answer or be a contrast within
    the answer being given now. Do not resolve ambiguous references.
    """
    if scene and scene.reflection:
        from .commitment_review import review_rows
        from . import accepted_request
        from . import spoken_words
        rows = (spoken_words.rows(scene, answers) if scene.reflection in spoken_words._SEQUENCE
                else accepted_request.rows(scene, answers) if scene.reflection in accepted_request._PATTERNS
                else review_rows(scene, answers))
        return [WeighingAnswer(i, row) for i, row in enumerate(rows)] if rows else None
    if scene and scene.comparison and 1 <= len(answers) <= 3:
        if allow_revisions and scene.comparison == 'reply' and (pair := _paired_reply_answers(answers)):
            return pair
        return _comparison_answers(scene, answers)
    if scene and scene.daily_choice and 1 <= len(answers) <= 3:
        rows = [pattern.fullmatch(raw.strip().rstrip('。．.'))
                for pattern, raw in zip(_DAILY_ANSWERS[scene.daily_choice], answers)]
        if not rows[0]:
            rows[0] = _LEADING_DEGREE[scene.daily_choice].fullmatch(answers[0].strip().rstrip('。．.'))
        if not all(rows):
            return None
        if scene.held_link and scene.daily_choice != 'find_words':
            contact = re.match(rf'({_HELP_CONTACT})の', rows[0]['topic'])
            if contact and not re.match(re.escape(contact[1]) + '(?:に|から|を|の)', scene.subject):
                return None
        if scene.daily_choice == 'consult':
            person = re.match(rf'({_HELP_CONTACT})の', rows[0]['topic'])
            if person and not scene.daily_decision.startswith(person[1] + 'に'):
                return None
        if scene.daily_choice == 'purchase':
            use = _purchase_use(scene.subject)
            # A wish to wear shoes cannot explain how the author would use
            # a bag. The same distinction applies to the selection criterion.
            if any(verb != use and any(verb + suffix in row[0] for row in rows for suffix in ('たい', '心地'))
                   for verb in ('履き', '着', '読み')):
                return None
        return [WeighingAnswer(i, row) for i, row in enumerate(rows)]
    if (not scene or not scene.pending or not 1 <= len(answers) <= 3
            or not _WEIGHING_REPLY.fullmatch(scene.feeling)):
        return None
    patterns = _WEIGHING_WITH_SELF if allow_revisions else _WEIGHING_BARE
    active = []
    for position, raw in enumerate(answers):
        text = raw.strip().rstrip('。．.')
        if match := patterns[len(active)].fullmatch(text):
            active.append(WeighingAnswer(position, match))
            continue
        quoted = allow_revisions and _WEIGHING_QUOTED_REVISION.fullmatch(text)
        revision = quoted or (allow_revisions and _WEIGHING_REVISION.fullmatch(text))
        if not revision:
            return None
        old, new_words = (re.sub('^' + _DECISION_SELF, '', word).removesuffix('です')
                          for word in revision.groups())
        if old == new_words:
            return None
        candidates = []
        # A quoted correction must locate a prior answer. An unquoted
        # contrast may also clarify the answer currently being given.
        for slot, pattern in enumerate(patterns[:len(active) + (0 if quoted else 1)]):
            if not pattern.fullmatch(revision['old']):
                continue
            new = pattern.fullmatch(text, *revision.span('new'))
            if new and (slot == len(active) or
                        re.sub('^' + _DECISION_SELF, '', active[slot].words[0]).removesuffix('です') == old):
                candidates.append((slot, new))
        if len(candidates) != 1:
            return None
        slot, new = candidates[0]
        prior = active[slot].position if slot < len(active) else None
        active[slot:slot + 1] = [WeighingAnswer(position, new, prior)]
    return active


def weighing_steps(scene, answers):
    active = weighing_answers(scene, answers)
    return [row.words for row in active] if active else None


def _preparation_followup(scene, rows, previous):
    """Connect a concern to a wish, then a wish to the decision still open."""
    kind = scene.daily_choice
    if len(rows) == 1:
        first = rows[0]
        topic = first['topic']
        particle = '' if topic.endswith('か') else 'が'
        modifier = first['mood'] + 'な' if first['mood'] else '気になる'
        concern = topic + particle + (first.groupdict().get('degree') or '') + modifier
        if scene.reviewed_material and kind == 'start_writing':
            ask = f'{concern}のですね。少し手をつけるとしたら、何から始めたいですか？'
        elif scene.task_difficulty:
            ask = f'{concern}中で、{scene.task_approach}としたら、どんなふうに取り組みたいですか？'
        elif kind == 'decline':
            ask = f'{concern.removesuffix("な")}とのことですが、相手にはどんなふうに伝えたいですか？'
        elif kind == 'ask_help':
            ask = f'{concern}中で、どんなふうにお願いできたらいいと思いますか？'
        elif kind == 'purchase':
            ask = f'{concern.removesuffix("な")}とのことですが、もし買ったら、どんなときに{_purchase_use(scene.subject)}たいですか？'
        elif kind == 'timing':
            ask = f'{concern}今、どんなふうに返事をしたいですか？'
        elif kind == 'meal':
            ask = f'{concern}中で、どんな食事にしたいですか？'
        elif scene.daily_task:
            task = previous[1].partition('。')[2]
            ask = f'{concern}中で、' + task.replace('は、どんな', 'はどんな', 1)
        else:
            return previous
        return 'pending_wish', ask
    wish = rows[1]['wish']
    if scene.reviewed_material and kind == 'start_writing':
        ask = f'「{wish}」と伺いました。実際に書くとき、どんなことを大切にしたいですか？'
    elif scene.task_difficulty:
        ask = f'{wish}のですね。{scene.task_approach}うえで、何を大切にしたいですか？'
    elif kind == 'decline':
        ask = f'{wish}のですね。断りの返事をするとき、何を大切にしたいですか？'
    elif kind == 'ask_help':
        ask = f'{wish}とき、相手に伝えるうえで何を大切にしたいですか？'
    elif kind == 'purchase':
        ask = f'{wish}とき、買うかどうかの決め手になりそうなのは何ですか？'
    elif kind == 'travel':
        decision = '帰り方' if scene.subject.startswith('帰りは') or '帰るか' in scene.subject else '移動手段'
        ask = f'{wish}とき、{decision}を選ぶうえで何を大切にしたいですか？'
    elif kind == 'meal':
        ask = f'{wish}のですね。{scene.subject}、何を大切にして決めたいですか？'
    elif kind == 'timing':
        ask = f'{wish}とき、返事をする時間は何を大切にして決めたいですか？'
    elif kind in ('outing', 'attendance', 'enrollment'):
        decision = {'outing': '行く', 'attendance': '参加する', 'enrollment': '申し込む'}[kind]
        ask = f'{wish}という思いがある中で、{decision}かどうかは何を大切にして決めたいですか？'
    elif scene.daily_task:
        ask = f'{wish}のですね。{scene.task_timing}、何を大切にして決めたいですか？'
    else:
        return previous
    return 'pending_priority', ask


def schedule_prompt(scene, answers, *, issued_prompt=None):
    if len(answers) >= 3:
        return None
    concerns = weighing_steps(scene, answers)
    if scene and scene.reflection:
        from .commitment_review import review_prompt
        from . import accepted_request
        from . import spoken_words
        if scene.reflection in spoken_words._SEQUENCE:
            return spoken_words.prompt(scene, concerns)
        if scene.reflection in accepted_request._PATTERNS:
            return accepted_request.prompt(scene, concerns)
        return review_prompt(scene, concerns)
    if scene and scene.comparison:
        return _comparison_followup(scene, concerns) if concerns else None
    if scene and scene.daily_choice:
        if scene.daily_choice in messages.KINDS:
            return messages.follow_up(scene, concerns)
        previous = _everyday_followup(scene, concerns) if concerns else None
        # Only a complete match to the old question for these exact answers
        # can select its previous wording. Never replay arbitrary saved text.
        if not previous or not scene.initial_check or issued_prompt == previous[1]:
            return previous
        prepared = _preparation_followup(scene, concerns, previous)
        if len(concerns) == 1 and issued_prompt != prepared[1]:
            # Ask about the decision under discussion, without turning the
            # writer's concern into the reason for feeling a particular way.
            topic = concerns[0]['topic']
            if scene.daily_choice == 'timing' and topic in ('文面', '言い方', '伝え方', '返事の内容', '返信の内容', 'メールの内容'):
                return 'pending_wish', f'{topic}が気になるのですね。どんな返事にしたいですか？'
            if scene.daily_choice == 'outing' and topic in ('入場料', '交通費', '費用'):
                return 'pending_wish', f'{topic}が気になるのですね。もし行くとしたら、どんな時間を過ごしたいですか？'
        if scene.daily_choice == 'purchase' and len(concerns) == 2 and issued_prompt != prepared[1]:
            wish = concerns[1]['wish']
            return 'pending_priority', f'「{wish}」というお話でしたね。買うかどうかを決めるとき、何を一番大切にしたいですか？'
        if len(concerns) == 2 and issued_prompt != prepared[1]:
            # A wish describes what matters to the author. It is not a
            # time of day. Keep the two previously issued versions above.
            wish = concerns[1]['wish']
            kind = scene.daily_choice
            if kind == 'travel':
                decision = '帰り方' if scene.subject.startswith('帰りは') or '帰るか' in scene.subject else '移動手段'
                return 'pending_priority', f'「{wish}」という希望を踏まえて、{decision}を選ぶときに一番大切なのは何ですか？'
            if kind == 'timing':
                return 'pending_priority', f'「{wish}」とおっしゃっていましたね。いつ返事をするか決めるとき、何を優先したいですか？'
            if kind == 'ask_help':
                return 'pending_priority', f'「{wish}」という思いを相手に伝えるとき、何を大切にしたいですか？'
            if kind in ('outing', 'attendance', 'enrollment'):
                verb = {'outing': '行く', 'attendance': '参加する', 'enrollment': '申し込む'}[kind]
                return 'pending_priority', f'「{wish}」とお聞きしました。{verb}かどうかを決めるうえで、一番大切なのは何ですか？'
        return prepared
    if concerns and len(concerns) == 1:
        if concerns[0].start():
            issue = concerns[0]['topic']
            if len(answers) == 2:
                # The second answer corrected the concern, leaving the
                # writer's wishes open. Never echo the rejected topic.
                if issue:
                    lead = f'{issue}が気になる中で、'
                elif concerns[0]['worry']:
                    lead = concerns[0]['worry'].replace('自分の', 'ご自身の') + 'な中で、'
                else:
                    lead = concerns[0]['rest'] + 'というお気持ちのほかに、'
                return 'pending_wish', f'{lead}今回のお返事について、どんな希望がありますか？'
            if issue and scene.subject.endswith('誘われた'):
                return 'pending_wish', f'{issue}が気になる中で、もし行くならどんなふうに過ごしたいですか？'
        if concerns[0]['rest']:
            return 'pending_wish', 'その日をどう過ごすか考えたとき、ほかにどんな気持ちがありますか？'
        if scene.subject.endswith('誘われた'):
            if concerns[0]['topic']:
                return 'pending_wish', f"{concerns[0]['topic']}のこととは別に、もし行くなら、何かしたいことはありますか？"
            return 'pending_wish', 'もし参加するとしたら、どんなふうに過ごしたいですか？'
        return 'pending_wish', '頼まれたことについて、ご自身はどうしたいと思っていますか？'
    if concerns and len(concerns) == 2:
        if scene.subject.endswith('誘われた'):
            return 'pending_priority', '行くかどうかを決めるとき、何を大切にしたいですか？'
        return 'pending_priority', '今回の頼みごとにどう答えるか、何を大事にして決めたいですか？'
    rows = schedule_steps(scene, answers)
    if rows and len(rows) == 1:
        return 'pending_plan', f"{rows[0]['plan']}があるなかで、返事をする前に何か確かめたいことはありますか？"
    if rows and len(rows) == 2:
        return 'pending_priority', '返事を決めるときに、何を大切にしたいですか？'
    return None


def open_experience(memo, action, *, anxiety_degree='', issued_prompt=None):
    """Return a bounded question and a noncausal observation of the same evidence."""
    memo = memo.strip().rstrip('。．.！!')
    action = action.strip().rstrip('。．.')
    from .spoken_words import experience as conversation
    if spoken := conversation(memo, action):
        return spoken if issued_prompt in (None, spoken.prompt) else None
    from .accepted_request import experience as accepted_request
    if accepted := accepted_request(memo, action):
        return accepted if issued_prompt in (None, accepted.prompt) else None
    from .commitment_review import review_experience
    if review := review_experience(memo, action):
        return review if issued_prompt in (None, review.prompt) else None
    if comparison := _compared_choices(memo, action):
        return comparison if issued_prompt in (None, comparison.prompt) else None
    if everyday := _everyday_choice(memo, action):
        return everyday if issued_prompt in (None, everyday.prompt) else None
    from .everyday_moment import experience as moment
    if short := moment(memo, action, issued=issued_prompt):
        if short.task_verb == 'selection' and issued_prompt:
            from .selection_result import replay
            return replay(short, issued_prompt)
        return short if issued_prompt in (None, short.prompt) else None
    rephrase = False
    response_first = action and _reaction_in_thought(memo, action)
    if response_first:
        memo, action = action, memo
        rephrase = True
    elif not action and memo.count('。') == 1:
        memo, action = (part.strip() for part in memo.split('。'))
    elif not action and (joined := _JOINED_RESPONSE.fullmatch(memo)) and _reply_state(joined['response']):
        memo, action = joined['stem'] + 'た', joined['response']
        rephrase = True
    if rephrase:
        # The writer's 私 should not become Emlis's own first person.
        memo = re.sub('^' + _DECISION_SELF, '', memo)
    if unable := _COULD_NOT_DECLINE.fullmatch(action or memo):
        event = ''
        if action:
            if (unable['object'] or not (_ASKED_TO_REPLY.fullmatch(memo) or _INVITED.fullmatch(memo))
                    or re.search('何|誰|仮定|伝聞|架空', memo)):
                return None
            event = _incoming_event(re.sub('^' + _DECISION_SELF, '', memo), rephrase=True)[:-1] + 'て、'
        response = (unable['again'] or '') + unable['object'] + unable['response'].replace('ませんでした', 'なかった')
        subject = event + response
        prompt = f'{subject}とのことですが、そのときはどんな状況でしたか？'
        return OpenExperience(prompt, f'{subject}のですね。', subject, '', circumstances=True)
    if not action:
        if preferred := _PREFERRED_IN_HINDSIGHT.fullmatch(memo):
            focus = preferred['reflection']
            tense = '思っている' if memo.endswith(('思う', '思っている', '思っています')) else '思った'
            return OpenExperience(f'「{focus}」と思うきっかけになったのは、どんなことですか？',
                                  f'「{focus}」と{tense}のですね。', focus, tense, hindsight=True)
        if regret := _REPORTED_REGRET.fullmatch(memo):
            focus = re.sub(r'の$', 'こと', regret['reflection'])
            tense = '後悔した' if regret['tense'] in ('した', 'しました') else '後悔している'
            feeling = (regret['degree'] or '') + tense
            return OpenExperience(f'「{focus}」を{feeling}のは、どんな理由からですか？',
                                  f'「{focus}」を{feeling}のですね。', focus, feeling, hindsight=True)
        if (_MISSING_CIRCUMSTANCE.fullmatch(memo) or
                (_UNFINISHED_CONTACT.fullmatch(memo) and not _UNSAID.fullmatch(memo))):
            focus = (memo.replace('ありませんでした', 'なかった').replace('ませんでした', 'なかった')
                     .replace('逃しました', '逃した'))
            return OpenExperience(f'「{focus}」とのことですが、そのときはどんな状況でしたか？',
                                  f'「{focus}」と伺いました。', focus, '', circumstances=True)
        named = _TOPIC_FEELING.fullmatch(memo)
        if not named or re.search(r'誰|何|失敗|不合格|遅刻|心配|不安|事故|理由|仮定|伝聞', named['topic']):
            return None
        degree = named['degree'] or ''
        afraid = named['feeling'].startswith(('怖', 'こわ'))
        question = 'どんなことに怖さを感じますか？' if afraid else 'どんなことに緊張しますか？'
        mood = named['feeling'].removesuffix('です') if afraid else (
            '緊張している' if named['feeling'].startswith('緊張して') else '緊張する')
        link = 'が' if afraid and '考えると' not in memo else 'のことを考えると、'
        feeling = degree + mood
        return OpenExperience(f"「{named['topic']}」について、{question}",
                              f"{named['topic']}{link}{feeling}のですね。", named['topic'], feeling)
    if unsaid := _UNABLE_TO_SPEAK.fullmatch(action):
        if not _ASKED_TO_SPEAK.fullmatch(memo):
            return None
        event = _incoming_event(memo, rephrase=rephrase)
        response = ((unsaid['then'] or '') + unsaid['act'].replace('ませんでした', 'なかった')
                    .replace('ためらいました', 'ためらった').replace('しまいました', 'しまった'))
        context = f'{event[:-1]}て、{response}'
        return OpenExperience(f'{context}とき、どんなことが頭に浮かびましたか？',
                              f'{context}のですね。', event, response)
    if missing := _NO_REPLY_YET.fullmatch(action):
        if (not (_INVITED.fullmatch(memo) or _ASKED_TO_REPLY.fullmatch(memo))
                or re.search(r'何|誰|仮定|伝聞', memo)):
            return None
        event = _incoming_event(memo, rephrase=rephrase)
        response = 'まだ' + missing['noun'] + ('ができていない' if missing['unable'] else 'をしていない')
        context = f'{event[:-1]}て、{response}のですね。'
        return OpenExperience(context + '何か気になっていることはありますか？', context, event, response, True)
    if weighing := _WEIGHING_REPLY.fullmatch(action):
        invitation = _INVITED.fullmatch(memo)
        request = _ASKED_TO_REPLY.fullmatch(memo)
        possible = weighing['possible']
        if possible and not (
                invitation and possible != '引き受けられる' and weighing['option'].startswith(('行', '参加', '出席'))
                or request and possible == '引き受けられる' and weighing['option'].startswith(('引き受け', '断'))):
            return None
        if weighing['other'] and {
            '行く': '行かない', '参加する': '参加しない', '出席する': '出席しない',
            '引き受ける': '引き受けない', '断る': '断らない',
        }.get(weighing['option']) != weighing['other']:
            return None
        about_reply = weighing['option'] in ('返事をする', '返信する')
        if not ((invitation and not weighing['option'].startswith(('引き受け', '断')))
                or (request and (about_reply or weighing['option'].startswith(('引き受け', '断'))))):
            return None
        if re.search(r'何|誰|仮定|伝聞', memo):
            return None
        state, ending = weighing['state'], weighing['ending']
        if state in ('迷う', '悩む', '迷います', '悩みます') and not ending:
            state = '迷って' if state.startswith('迷') else '悩んで'
            suffix = 'いる'
        elif state == '考え中' and ending in (None, 'です'):
            suffix = 'な'
        elif state == '決めて' and ending in ('いない', 'いません', 'ない', 'ません'):
            suffix = 'いない'
        elif state == '決められ' and ending in ('ない', 'ません'):
            suffix = 'ない'
        elif state in ('迷って', '悩んで', '決めかねて') and ending in ('いる', 'います', 'る', 'ます'):
            suffix = 'いる'
        else:
            return None
        considering = action[:weighing.start('state')] + state + suffix
        if weighing['other']:
            considering = (action[:weighing.end('option')] + 'かどうか'
                           + action[weighing.end('other') + 1:weighing.start('state')].lstrip('で、，,') + state + suffix)
        event = _incoming_event(memo, rephrase=rephrase)
        context = event[:-1] + 'て、' + considering
        # Hesitating over whether to reply is not considering attendance.
        # Do not ask a follow-up that presupposes a reply in this case.
        prompt = f'{context}のですね。どんなことが気になっていますか？'
        # A saved question can only replay its exact former wording. A
        # response in the thought field already leads with the user's words.
        if (not response_first and not about_reply and not weighing['early'] and state in ('迷って', '悩んで')
                and issued_prompt != prompt):
            received = _incoming_event(re.sub('^' + _DECISION_SELF, '', memo), rephrase=True)
            if invitation and invitation['outing']:
                if weighing['option'].startswith(('参加', '出席')):
                    prompt = f'{received}のですね。参加するかどうか、どんな点で{state}いますか？'
                else:
                    prompt = f'{received}のですね。行くかどうかを考えるとき、何が気にかかりますか？'
            elif request and weighing['option'].startswith('引き受け') and (rephrase or 'どうか' in considering):
                prompt = f'{received}のですね。引き受けるかどうか、どんな点で{state}いますか？'
        if possible:
            # Becoming available does not decide the reply.
            received = _incoming_event(re.sub('^' + _DECISION_SELF, '', memo), rephrase=True)
            prompt = f'{received}のですね。{possible}ようになった今、返事を決めるうえで何が気になっていますか？'
            start = weighing.start('early' if weighing['early'] else 'option')
            if state == '考え中':
                # Keep the parseable state separate from the polite sentence ending.
                considering = considering.removesuffix('な')
            pending = considering[start:].removeprefix('まだ')
            if state == '考え中':
                pending = pending.removesuffix('考え中') + '考えている'
            if pending.startswith(('行くか', '参加するか', '引き受けるか', '出席するか')):
                pending = re.sub(r'^(?:行く|参加する|引き受ける|出席する)か(?:どうか)?で?[、，,]?(?:まだ)?'
                                 r'(?=迷って|悩んで)', '返事に', pending)
            context = f"{received[:-1]}、{weighing['change']}{possible}ようになった今も、{pending}"
        return OpenExperience(prompt, f'{context}のですね。', event, considering, not about_reply)
    dated = _EVENT_ON_DATE.fullmatch(memo)
    if dated and _LOW_CONFIDENCE.fullmatch(action):
        topic = f"{dated['day']}の{dated['event']}"
        return OpenExperience(f'{topic}について、どんなところに自信が持てずにいますか？',
                              f'{topic}のことで、自信が持てずにいるのですね。', topic, '自信がない')
    mood = _SCENE_AFFECT.fullmatch(action)
    if not mood or re.search(r'誰|何|仮定|伝聞|想像|予定変更|例えば', memo):
        return None
    state = mood['feeling'].removesuffix('です').removesuffix('だ')
    state = {'緊張しています': '緊張している', '緊張してる': '緊張している', '緊張してます': '緊張している',
             '緊張します': '緊張する', '緊張': '緊張している'}.get(state, state)
    afraid = state in ('怖い', 'こわい')
    # A single selected anxiety level applies to an unqualified expression
    # of anxiety. It cannot grade confidence, nerves or someone else's state.
    degree = mood['degree'] or (anxiety_degree if state == '不安' and not mood['vague'] else '')
    if dated and not mood['vague']:
        topic = f"{dated['day']}の{dated['event']}"
        reaction = degree + state
        if state in ('不安', '心配'):
            ask = f'どんなことが{state}ですか？'
            thought = f'{topic}のことが{reaction}なのですね。'
        elif afraid:
            ask = 'どんなことに怖さを感じますか？'
            thought = f'{topic}が{reaction}のですね。'
        elif state in ('緊張している', '緊張する'):
            ask = 'どんなことに緊張していますか？' if state == '緊張している' else 'どんなことに緊張しますか？'
            thought = f'{topic}のことで、{reaction}のですね。'
        else:
            return None
        return OpenExperience(f'{topic}について、{ask}', thought, topic, reaction)
    future = _SCENE_FUTURE.fullmatch(memo)
    if not (future or _SCENE_EVENT.fullmatch(memo)) or (afraid and not future):
        return None
    event = memo
    for polite, plain in (('しました', 'した'), ('歌いました', '歌った'), ('働きます', '働く'),
                          ('行きました', '行った'), ('会いました', '会った'), ('行きます', '行く'),
                          ('通います', '通う'), ('会います', '会う'), ('受けます', '受ける'), ('始めます', '始める'),
                          ('始まります', '始まる'), ('なりました', 'なった'), ('します', 'する'), ('ました', 'た')):
        if memo.endswith(polite):
            event = memo.removesuffix(polite) + plain
            break
    feeling = state.replace('しました', 'した')
    qualifier = (mood['vague'] or '') + degree
    if feeling in ('不安', '心配'):
        ask = f'どんなことが{feeling}ですか？'
        feeling += 'な'
    else:
        ask = f'{feeling}のはどんなときでしたか？' if feeling.endswith('た') else f'{feeling}のはどんなときですか？'
    if mood['vague']:
        ask = f'「{action}」とのことですが、何か心当たりはありますか？'
    elif afraid:
        ask = f'{event}とのことですが、どんなことに怖さを感じますか？'
    elif feeling in ('緊張している', '緊張する') and future:
        ask = f'{event}とのことですが、どんなことに緊張していますか？'
    elif '喜べなかった' in feeling:
        ask = f'{event}とのことですが、{feeling}のはどうしてですか？'
    else:
        ask = f'{event}とのことですが、{ask}'
    reaction = qualifier + feeling
    if feeling in ('不安な', '心配な'):
        thought = reaction + 'お気持ち'
    elif feeling.startswith('緊張'):
        thought = reaction + 'こと'
    else:
        thought = reaction + 'というお気持ち'
    return OpenExperience(ask, f'{event}のですね。{thought}も、Emlisに伝わりました。', event, reaction)


def _open_conversation_or_choice(thread, plan, *, parent_request_id, respect_control,
                                 replay_received_target, replay_experience_reason):
    """Bind a single unresolved interpretation without inventing a cause or a speaker."""
    from .cores.analysis.ordinary_choice_evidence import _OTHER_ACTOR, _SELF

    if thread.answers and respect_control:
        return None
    fields = thread.original.normalized_current_input
    memo = (fields.get('memo') or '').strip()
    action = (fields.get('memo_action') or '').strip().rstrip('。．.')
    combined = '。'.join(t for t in (memo.rstrip('。．.！!'), action) if t)
    exchange = None
    if respect_control or replay_experience_reason:
        exchange = (_paired_work_question(memo.rstrip('。．.！!'), action) or _consultation_exchange(combined))
    if exchange:
        # Validate both fields in source order. Keep their original references
        # while selecting only the writer's current decision as the target.
        memo, action = combined, ''
    multi = exchange and exchange[2]['exchange'].get('turns')
    count = exchange and exchange[2]['exchange'].get('span_count')
    if not memo or len(memo) > (320 if count else 160):
        return None
    resolver = thread.resolver()
    sources = ('memo', 'memo_action') if exchange else ('memo',)
    spans = [span for span in map(resolver.resolve, resolver.span_ids) if span.source_field in sources]
    # An event can precede or follow both timed reactions in the memo.
    # Bind exactly that boundary span and check the remaining text in
    # its original order, even when the writer began with the ending.
    inline_event = None
    progress_steps = ()
    if not exchange and not action and len(spans) >= 2:
        from . import asking_for_help, feeling_sequence, personal_progress, upcoming_event
        asking = asking_for_help.read(fields)
        future = upcoming_event.read(fields)
        if personal_progress.read(fields):
            memo, action = personal_progress.parts(memo, action)
            if len(spans) >= 4 and action == '。'.join(span.raw_text for span in spans[:3]):
                inline_event, progress_steps, spans = spans[0], spans[1:3], spans[3:]
            elif len(spans) >= 3 and action == '。'.join(span.raw_text for span in spans[:2]):
                inline_event, progress_steps, spans = spans[0], spans[1:2], spans[2:]
            elif spans[0].raw_text == action:
                inline_event, *spans = spans
            else:
                return None
        elif asking or future or feeling_sequence.read(fields):
            memo, action = (asking_for_help.parts if asking else upcoming_event.parts if future else feeling_sequence._parts)(memo, action)
            if not action:
                return None
            if spans[0].raw_text == action:
                inline_event, *spans = spans
            elif spans[-1].raw_text == action:
                *spans, inline_event = spans
            else:
                return None
    # Only the terminal comma can be absent from the source span.
    # Keep both fields and both original span identifiers.
    if (not exchange and len(spans) == 1 and action and memo.endswith(('、', '，', ','))
            and memo[:-1] == spans[0].raw_text and _PREPARATION_LINK.search(memo)
            and _everyday_choice(memo, action)):
        memo = memo[:-1]
    # Explicitly approving the choice and regretting the timing are compatible.
    # Keep both original source spans; never ask why the writer accepted the job.
    approved = None
    if (len(spans) == 2 and action and spans[0].raw_text == 'ただ'
            and memo.rstrip('。．.！!') == 'ただ' + spans[1].raw_text
            and spans[1].raw_text in ('話を聞いてほしかった', '話を聞いてほしかったです')):
        from .everyday_moment import read
        if not read(fields):
            return None
        spans = spans[1:]
    elif len(spans) == 3 and spans[1].raw_text in ('でも', 'けれど', 'ただ', 'けど', 'けれども', 'だけど'):
        approved = _ACCEPTED_CHOICE.fullmatch(spans[0].raw_text)
        from .accepted_request import experience as accepted_request
        request_scene = accepted_request(memo.rstrip('。．.！!'), action)
        from . import receiving_news
        from . import mixed_relief
        from . import recognized_work
        news = receiving_news.read(fields) or mixed_relief.read(fields) or recognized_work.read(fields)
        if spans[1].raw_text == 'だけど' and not (
                mixed_relief.asking_for_help.read(fields) or mixed_relief.upcoming_event.read(fields)):
            return None
        if spans[1].raw_text in ('けど', 'けれども') and not (
                mixed_relief.handover_feelings.read(fields) or mixed_relief.feeling_sequence.read(fields)
                or mixed_relief.asking_for_help.read(fields) or mixed_relief.upcoming_event.read(fields)):
            return None
        if not (approved or news or (request_scene and request_scene.reflection == 'expectation')) or not re.fullmatch(
                re.escape(spans[0].raw_text) + r'[。．.]\s*' + spans[1].raw_text
                + r'[、，,]?\s*' + re.escape(spans[2].raw_text) + r'[。．.！!]?', memo):
            return None
        spans = [spans[0], spans[2]]
    elif ((len(spans) != count if count else not 1 <= len(spans) <= (4 if exchange else 3))
          or re.sub(r'[。．.]\s*', '。', memo.rstrip('。．.！!'))
          != '。'.join(span.raw_text for span in spans)):
        # A line break also separates a decision from its preparation.
        # Both resolved spans must still match the original field in order.
        plain = memo.rstrip('。．.！!')
        if exchange or len(spans) != 2:
            return None
        if action:
            from . import feeling_sequence
            if (not feeling_sequence.read(fields)
                    or re.split(r'[。．.！!]\s*|\n+', plain) != [span.raw_text for span in spans]):
                return None
        elif (daily_clauses(plain) != tuple(span.raw_text for span in spans)
                or not _everyday_choice(plain, '')):
            return None
    # A single event can be recorded in the action field and explicitly
    # referred to in the thought. Keep both original spans for answer replay.
    reply = exchange or (completed_reply(memo, action) if respect_control or replay_experience_reason else None)
    choice_index = reply[2].get('choice_index') if reply and isinstance(reply[2], dict) else None
    if len(spans) == 3 and choice_index is None:
        return None
    invitation = (pending_invitation(memo, action)
                  if not reply and (respect_control or replay_experience_reason) else None)
    experience = (open_experience(memo, action, issued_prompt=replay_experience_reason) if not reply and not invitation
                  and (respect_control or replay_experience_reason) else None)
    if (experience and experience.reflection == 'waiting_reply' and not replay_experience_reason
            and fields.get('emotions') != ['不安']):
        experience = None
    if experience and experience.reflection in ('receiving_news', 'named_concern') and not replay_experience_reason:
        from . import receiving_news
        if not receiving_news.read(fields):
            experience = None
    if experience and experience.reflection == 'everyday_moment':
        from .everyday_moment import read
        bound = read(fields, issued=replay_experience_reason)
        if not bound or (experience.task_verb == 'selection' and replay_experience_reason
                         and bound.prompt != replay_experience_reason):
            experience = None
        elif experience.task_verb == 'selection':
            experience = bound
    if experience and experience.reflection == 'practice_outcome' and not replay_experience_reason:
        from . import practice_outcome
        if not practice_outcome.read(fields):
            experience = None
    if experience and experience.reflection == 'recognized_work' and not replay_experience_reason:
        from . import recognized_work
        if not recognized_work.read(fields):
            experience = None
    if experience and experience.reflection == 'mixed_relief' and not replay_experience_reason:
        from . import mixed_relief
        if not mixed_relief.read(fields):
            experience = None
    if experience and experience.reflection == 'offered_words' and not replay_experience_reason:
        from . import offered_words, spoken_words
        material = spoken_words._source({'current': fields})
        if not material or not offered_words.supports(*material[:4]):
            experience = None
    if experience and not respect_control and replay_experience_reason != experience.prompt:
        experience = None
    linked = performed_span = None
    if not inline_event and len(spans) == 1 and action and (
            _CONVERSATION_TIME.match(memo) or _QUOTED_WORD_REACTION.fullmatch(spans[0].raw_text)):
        linked = _CONVERSATION_EVENT.fullmatch(action)
    if inline_event:
        if not experience or experience.task_verb not in ('sequence', 'asking_for_help', 'upcoming', 'progress'):
            return None
        performed_span = inline_event
    elif linked:
        events = [span for span in map(resolver.resolve, resolver.span_ids) if span.source_field == 'memo_action']
        if (len(events) != 1 or events[0].raw_text != action or not action.endswith('た')
                or re.search(r'もし|仮に|例えば|たとえば|なら|たら|によると|の話では', linked['lead'])
                or re.search(r'[はがも]', _SELF.sub('', linked['lead']))):
            return None
        if experience and experience.reflection == 'mixed_relief' and experience.task_verb == 'sequence':
            # A single contrast starting with その時は can also look like
            # a reaction to an assignment. Validate that event above, then
            # let the sequence bind it once, as for the two-sentence form.
            performed_span = events[0]
            linked = None
        else:
            spans.insert(0, events[0])
    elif action and (reply or invitation or experience):
        events = [span for span in map(resolver.resolve, resolver.span_ids) if span.source_field == 'memo_action']
        if (reply and isinstance(reply[2], dict) and reply[2].get('hesitation') and len(events) == 2
                and events[0].raw_text in ('でも', 'けれど')
                and action == events[0].raw_text + '、' + events[1].raw_text):
            # The connector supplies no additional action.
            events = events[1:]
        elif (experience and experience.task_verb == 'progress' and len(events) in (2, 3)
                and action == '。'.join(e.raw_text for e in events)):
            # Keep the target and what actually happened as separate evidence.
            progress_steps = events[1:]
        elif (experience and experience.comparison == 'reply' and len(events) == 2
                and action == '。'.join(e.raw_text for e in events)):
            spans.append(events[0])
            events = events[1:]
        elif (experience and experience.daily_choice and len(events) == 2
                and experience.daily_preparation == action
                and daily_clauses(action) == tuple(e.raw_text for e in events)):
            # Keep both matched preparations as evidence. The unresolved
            # choice stays last, as it alone is the target of the question.
            spans.insert(0, events[1])
        elif len(events) != 1 or events[0].raw_text != action:
            return None
        performed_span = events[0]
    elif action:
        other = tuple(row for row in plan.nuclei if 'memo_action' in row.source_fields)
        if len(other) != 1 or not _source_independent_performed_action(other[0], plan.relations):
            return None
        performed_span = resolver.resolve(other[0].source_span_ids[0])
        if (performed_span.raw_text != action
                or _WRITTEN_EXPERIENCE_CAUSE.search(action) or _PERSONAL_MEANING.search(action)
                or re.search(r'ために|ように|気持ち|不安|緊張|もやもや|モヤモヤ', action)):
            return None
    first = spans[0].raw_text
    regret = None
    if len(spans) == 1 or approved:
        focus = spans[-1].raw_text
        regret = (_REGRETTED_CHOICE.fullmatch(focus) or _OPEN_REFLECTION.fullmatch(focus)
                  or _UNDO_CHOICE.fullmatch(focus) or _SCHEDULE_REFLECTION.fullmatch(focus))
    schedule = regret and (regret.re is _SCHEDULE_REFLECTION or _UNCHECKED_SCHEDULE.search(regret['act']))
    if approved and not schedule:
        return None
    contrast = _CONTRASTED_EVENT.fullmatch(first) if len(spans) == 1 else None
    reflection = (_CONVERSATION_REACTION.fullmatch(contrast['response']) if contrast else
                  _CONVERSATION_REACTION.fullmatch(spans[-1].raw_text) if len(spans) == 2 else None)
    asks_background = (reflection and reflection['unexplained'] and not _CONVERSATION_EVENT.match(first))
    request = _REQUEST_BOUNDARY.fullmatch(first) if len(spans) == 1 else None
    choice = _pending_decision(first, replay=not respect_control) if len(spans) == 1 else None
    if not respect_control and replay_experience_reason and len(spans) == 1 and not request:
        # Before split alternatives were supported, e.g. 電話するかメールする
        # could be issued as a single option. Bind only the exact earlier
        # prompt and still reconstruct its evidence, target and ID below.
        previous = _pending_decision(first, replay=True, legacy_unsplit=True)
        if previous and replay_experience_reason == _choice_question(None, previous, thread.original.categories):
            choice = previous
    if request and request['event'] == '誘われ' and (not request['decline'] or request['object']):
        return None
    role = None
    if len(spans) == 2:
        role = _ASSIGNED_ROLE_RESPONSE.fullmatch(first + '。' + memo if linked else memo)
    quoted = linked_contrast = False
    action_reaction = (_open_action_reaction(first, action)
                       if len(spans) == 1 and (respect_control or replay_experience_reason) else None)
    if reply or invitation:
        if action:
            spans.append(performed_span)
        prompt = reply[1] if reply else invitation[1]
        kind, dimension = PERSONAL_EXPERIENCE_REASON, 'personal_experience_reason'
        purpose = 'completed_reply' if reply else 'pending_choice'
    elif experience:
        if action:
            # Bind the follow-up to the writer's response, not the request.
            if progress_steps:
                spans[:0] = progress_steps
            if experience.daily_choice or experience.reflection or _reaction_in_thought(first, action):
                spans.insert(0, performed_span)
            else:
                spans.append(performed_span)
        elif experience.daily_preparation:
            # Anchor the question to the choice even if it appears first.
            # Keep both pieces of evidence, just as for separate fields.
            if len(spans) != 2:
                return None
            if spans[1].raw_text == experience.daily_preparation:
                spans.reverse()
            if spans[0].raw_text != experience.daily_preparation:
                return None
        prompt = experience.prompt
        kind, dimension = PERSONAL_EXPERIENCE_REASON, 'personal_experience_reason'
        purpose = 'open_experience'
    elif role and role['separate']:
        # Retain both the assignment and the explicitly linked response.
        # The writer has named the emotion already. Only their view of the role is open.
        if ((not linked and (role['role'] in action or 'たい' in action)) or not (respect_control or replay_received_target)
                or _REPORTED_OR_HYPOTHETICAL_EXPERIENCE.search(first) or re.search(r'仮に|例えば|たとえば', first)):
            return None
        prompt = f"「{role['role']}」と聞いて、どんなことをイメージしましたか？"
        kind, dimension = 'PERSONAL_RECEIVED_MEANING', 'personal_received_meaning'
        purpose = 'personal_role_image'
    elif request or choice:
        if action or not (respect_control or replay_experience_reason):
            return None
        prompt = _choice_question(request, choice, thread.original.categories)
        kind, dimension = PERSONAL_EXPERIENCE_REASON, 'personal_experience_reason'
        purpose = 'request_boundary' if request else 'pending_choice'
    elif regret:
        act = regret['act']
        # Accepting or declining a task does not explain how the writer weighed
        # the schedule. Other actions may already describe that reasoning.
        if action and (not schedule or approved or not _DECISION_WITHOUT_PRIORITY.fullmatch(action)):
            return None
        if (not (respect_control or replay_experience_reason) or _OTHER_ACTOR.search(act)
                or (regret.re is not _SCHEDULE_REFLECTION and _WRITTEN_EXPERIENCE_CAUSE.search(act))
                or _UNBOUND_CHOICE_SUBJECT.search(_MATERIAL_PREFIX.sub('', _SELF.sub('', act)))
                or _REPORTED_OR_HYPOTHETICAL_EXPERIENCE.search(act)
                # New questions must also recognise a reason without a comma.
                # Retain the wording and binding for a previously issued item.
                or (respect_control and re.search(
                    r'仮に|例えば|たとえば|の話では|なら|たら|(?:る|い|ます|です)(?:から|ので)', act))):
            return None
        if approved:
            prompt = f'返事をしたとき、{approved["object"]}と予定のどちらを優先するか考えていましたか？'
        elif regret.re is _SCHEDULE_REFLECTION:
            prompt = f'返事をしたとき、{regret["schedule"]}のことは頭にありましたか？'
        elif regret.re in (_OPEN_REFLECTION, _UNDO_CHOICE):
            prompt = f'「{act}」と思ったのは、どんな理由からですか？'
        elif schedule:
            prompt = '返事をしたとき、予定のことは頭にありましたか？'
        else:
            prompt = f'「{act}こと」を後悔しているのは、どんな理由からですか？'
        kind, dimension = PERSONAL_EXPERIENCE_REASON, 'personal_experience_reason'
        purpose = 'regretted_choice'
    elif action_reaction:
        occasion, _, prompt = action_reaction
        if occasion and performed_span:
            # An independent action is evidence for the timing only if
            # the author linked it explicitly to the reaction.
            spans.insert(0, performed_span)
        kind, dimension = PERSONAL_EXPERIENCE_REASON, 'personal_experience_reason'
        purpose = 'unexplained_reaction'
    elif asks_background:
        # Ask about the unexplained reaction, without treating an adjacent
        # occurrence as its cause. A quoted or hypothetical scene is not enough.
        event = contrast['event'] if contrast else first
        if (action or not (respect_control or replay_experience_reason)
                or not event.endswith(('た', 'だ')) or _top_level_text(event) != event
                or _OTHER_ACTOR.search(event) or _WRITTEN_EXPERIENCE_CAUSE.search(event)
                or _REPORTED_OR_HYPOTHETICAL_EXPERIENCE.search(event) or _NONFACT.search(event)):
            return None
        prompt = f'「{reflection[0]}」{BACKGROUND}'
        kind, dimension = PERSONAL_EXPERIENCE_REASON, 'personal_experience_reason'
        purpose = 'unexplained_reaction'
    else:
        if not (respect_control or replay_received_target):
            return None
        received = linked or _CONVERSATION_EVENT.match(first)
        if not received:
            return None
        lead = received['lead']
        # Broader contact wording must not turn a reply to someone else's
        # letter into contact with the writer. Keep already issued prompts.
        if (respect_control and received['contact'] and received['contact'].startswith(('返事', '返信', '連絡'))
                and re.search(rf'(?:{_CORRESPONDENCE}|{_ADDRESSEE})(?:に|へ)$', lead)
                and not re.search(r'(?:私|わたし|僕|ぼく|俺|おれ|自分)(?:の|が(?:書いた|送った|出した))'
                                  rf'{_CORRESPONDENCE}(?:に|へ)$', lead)):
            return None
        if received['contact'] and (
                re.search(r'は|が|も|なら|たら|仮に|ために|ので|くて|だけど|という話', _SELF.sub('', lead))
                or (received['contact'] == '呼ばれ' and not re.fullmatch(
                    r'(?:.{1,40}(?:で|から|に)[、，,]?)?(?:(?:私|自分)の)?(?:名前|名)を', lead))):
            return None
        if (_OTHER_ACTOR.search(lead) or _WRITTEN_EXPERIENCE_CAUSE.search(lead)
                or _REPORTED_OR_HYPOTHETICAL_EXPERIENCE.search(lead)
                or _UNBOUND_CHOICE_SUBJECT.search(_MATERIAL_PREFIX.sub('', _SELF.sub('', lead)))
                or (not lead and not received['quote'])):
            return None
        if len(spans) == 2 and (received.end() != len(first) or received['link'] or received['ending'] == 'て'):
            return None
        rest = spans[-1].raw_text if len(spans) == 2 else first[received.end():]
        reaction = _CONVERSATION_REACTION.fullmatch(rest)
        if not reaction and not (received['quote'] and _QUOTED_WORD_REACTION.fullmatch(rest)):
            return None
        if received['quote']:
            if respect_control and len(_SPEAKER_LABEL.findall(received['quote'])) > 1:
                return None
            quoted = True
            linked_contrast = len(spans) == 1 and received['link'] in ('のに', 'けど', 'けれど', 'けれども', 'が')
            prompt = quoted_prompt(received['quote'], received['verb'], rest, received['link'])
        else:
            event = first[:received.start('ending')] + 'た'
            occasion = f'「{event}」という場面で' if _SELF.match(event) else f'{event}とき'
            prompt = conversation_prompt(occasion, reaction[0], specific=bool(received['contact']))
        kind, dimension = 'PERSONAL_RECEIVED_MEANING', 'personal_received_meaning'
        purpose = 'conversation_reaction'
    # A self-reported reaction can be optional for the initial response
    # while explicitly naming what the author has yet to understand.
    # Keep the preceding scene mandatory and both original span IDs.
    trailing = (len(spans) == 2 and not action and reflection and reflection['unexplained']
                and (purpose == 'unexplained_reaction' or quoted))

    # A recorded action such as 助言を控えてただ話を聞いた can be
    # represented as an explicit relation in the second sentence.
    related_act = (reply and isinstance(reply[2], dict) and (
        (len(spans) == 2 and reply[2].get('consultation')) or reply[2].get('hesitation')
        or reply[2].get('reschedule') or _INVITATION_DECISION.fullmatch(reply[0])))
    if reply and len(spans) == 1 and not action:
        detail = reply[2] if isinstance(reply[2], dict) else reply[2].groupdict()
        related_act = related_act or detail.get('contrast')

    # A joined wish and its unfulfilled action can form one relation.
    # Require the whole span to name a matched pair, not a guessed link.
    if (experience and experience.daily_choice and len(spans) in (2, 3) and action
            and experience.daily_preparation == action and _PREPARATION_LINK.search(spans[-1].raw_text)):
        # A trailing けど may form a required relation. Only the full
        # matched option plus its verified preparation has this reading.
        related_act = True
    elif experience and experience.held_link:
        # A stated wish joined to current hesitation can be represented by
        # one relation. Bind that exact sentence, never its preparation.
        pattern = _TASK_INTENT if experience.task_difficulty else _HELD_INTENT
        related_act = pattern.fullmatch(spans[-1].raw_text)
    elif experience and experience.circumstances and len(spans) == 1 and not action:
        related_act = _UNFINISHED_CONTACT.fullmatch(spans[0].raw_text)
        if joined := _JOINED_RESPONSE.fullmatch(spans[0].raw_text):
            related_act = _COULD_NOT_DECLINE.fullmatch(joined['response'])
    elif experience and len(spans) == 1 and not action and (joined := _JOINED_RESPONSE.fullmatch(first)):
        related_act = _reply_state(joined['response'])

    # A single けど relation can represent the two feelings. The explicitly
    # performed event remains separate, and only the whole memo can match.
    if (experience and experience.reflection == 'recognized_work' and spans[-1].source_field == 'memo'
            and spans[-1].raw_text == memo.rstrip('。．.！!')):
        related_act = True
    if (experience and experience.reflection == 'everyday_moment' and experience.task_verb == 'unhappy'
            and len(spans) == 2 and spans[-1].source_field == 'memo'
            and spans[-1].raw_text == experience.feeling == memo.rstrip('。．.！!')):
        # Keep both halves of "I was thanked but couldn't feel glad".
        # The action does not provide an explanation for that reaction.
        related_act = True
    if (experience and experience.reflection == 'mixed_relief' and len(spans) == 2
            and spans[-1].source_field == 'memo' and spans[-1].raw_text == experience.feeling):
        related_act = True

    if experience and experience.pending and len(spans) == 2:
        weighed = _WEIGHING_REPLY.fullmatch(spans[-1].raw_text)
        if weighed and weighed['possible']:
            related_act = True

    def supports_span(row, span):
        # A measured attempt can span several sentences; in a contrast it
        # can instead be labelled as one stated relation. Keep both
        # quantities and require the exact writer's action in either case.
        # Inline sentences are events. Only the task field calls them
        # actions. Bind the same whole sequence and keep its original kind.
        if (experience and experience.reflection == 'mixed_relief'
                and experience.task_verb == 'progress' and action == experience.subject
                and (row.kind == 'action' or row.kind == 'event' and inline_event and span.source_field == 'memo')):
            if (any(span is step for step in progress_steps) and row.grounding_kind == 'explicit'
                    and row.retention == 'should' and row.allowed_claim_scope == 'explicit_current_input'
                    and action == '。'.join(part.raw_text for part in (performed_span, *progress_steps))):
                return True
            if (span is performed_span and span.raw_text == action
                    and row.grounding_kind == 'user_stated_relation' and row.retention == 'required'
                    and row.allowed_claim_scope == 'source_bounded_relation'):
                return True
        if row.grounding_kind == 'explicit':
            return row.retention == 'required' or (
                exchange and row.retention == 'should' and row.allowed_claim_scope == 'explicit_current_input') or (
                (trailing or action_reaction) and span is spans[-1] and row.retention == 'optional'
                and row.allowed_claim_scope == 'explicit_current_input')
        if (experience and experience.reflection == 'everyday_moment' and span is performed_span
                and span.raw_text == action and experience.task_verb == 'voice'):
            from .everyday_moment import _SILENCE
            return bool(_SILENCE.match(action) and row.retention == 'required'
                        and row.grounding_kind == 'user_stated_relation'
                        and row.allowed_claim_scope == 'source_bounded_relation')
        # The invitation and refusal can form one contrast in the action
        # field. Keep that exact action, with the feelings in the memo.
        if (experience and experience.reflection == 'mixed_relief'
                and experience.task_verb == 'declined_invitation' and span is performed_span
                and span.source_field == 'memo_action' and span.raw_text == action == experience.subject
                and '誘われた' in action and row.kind == 'action'):
            return (row.retention == 'required' and row.grounding_kind == 'user_stated_relation'
                    and row.allowed_claim_scope == 'source_bounded_relation')
        # いつでも inside the other person's offer can be tagged as
        # a relation. Keep that exact span as context for the reaction.
        if (experience and experience.reflection == 'offered_words' and span is performed_span
                and span.source_field == 'memo_action' and span.raw_text == action
                and 'いつでも' in action):
            return (row.retention == 'required' and row.grounding_kind == 'user_stated_relation'
                    and row.allowed_claim_scope == 'source_bounded_relation')
        # A focus particle in サイズだけでも can tag the whole action
        # as a contrast. Require the exact completed, single preparation.
        # The decision in the thought remains the only question target.
        if (experience and experience.daily_choice and experience.initial_check
                and not experience.multiple_checks and span is performed_span
                and span.source_field == 'memo_action'
                and span.raw_text == action == experience.daily_preparation
                and re.fullmatch(r'[^。を]{1,24}だけでも[^。]+', action)):
            return (row.retention == 'required' and row.grounding_kind == 'user_stated_relation'
                    and row.allowed_claim_scope == 'source_bounded_relation')
        if exchange and multi and multi[0].statements:
            # E.g. 「兄：夏でもいい」 can be a relation. Only retain the
            # exact labelled words, never use this relation as a decision.
            label = _SPEAKER_LINE.fullmatch(span.raw_text.removeprefix('「').removesuffix('」'))
            if label and (label['who'], label['words']) in multi[0].statements:
                return (row.retention == 'required' and row.grounding_kind == 'user_stated_relation'
                        and row.allowed_claim_scope == 'source_bounded_relation')
        # The author can contrast a literal quotation with their reaction
        # in one span. The question only asks about that quoted wording.
        return ((linked_contrast or (related_act and span is spans[-1])) and row.retention == 'required'
                and row.grounding_kind == 'user_stated_relation' and row.allowed_claim_scope == 'source_bounded_relation')

    bound = []
    for span in spans:
        rows = [row for row in plan.nuclei if row.source_fields == (span.source_field,)
                and row.source_span_ids == (span.span_id,) and row.semantic_frame.actor == 'current_user'
                and supports_span(row, span)]
        # A single contrast such as 不安だったけど、やってみたらうれしかった
        # can yield three explicit facts on one span. Only the change
        # names the later feeling the question asks about. Retain both
        # source spans, without using the earlier anxiety as a cause.
        if (len(rows) == 3 and span is spans[-1] and experience
                and experience.reflection == 'mixed_relief' and experience.task_verb == 'sequence'
                and span.source_field == 'memo' and span.raw_text == experience.feeling
                and {r.kind for r in rows} == {'reaction', 'action', 'change'}
                and all(r.grounding_kind == 'explicit' and r.retention == 'required'
                        and r.allowed_claim_scope == 'explicit_current_input' for r in rows)):
            from . import feeling_sequence
            timing = feeling_sequence.read(fields)
            if timing and feeling_sequence._try_point(timing):
                rows = [r for r in rows if r.kind == 'change' and r.semantic_frame.polarity == 'positive'
                        and 'semantic_dependency:contrast_before_action_result' in r.semantic_frame.attribute_codes]
        if len(rows) != 1:
            return None
        bound.append(rows[0].nucleus_id)
    control = thread.control.question_control_context
    envelope = thread.original.envelope.envelope_id
    if choice_index is not None:
        bound = [bound[choice_index]]
    elif asks_background or action_reaction or reply or invitation or experience:
        bound = bound[-1:]
    target = identity('emlis-target', envelope, bound[0], purpose)
    if target in control.asked_target_refs or replay_received_target not in (None, target):
        return None
    evidence = tuple(resolver.qualified_ref(span.span_id).evidence.evidence_id for span in spans)
    decision = EmlisQuestionDecisionV1('ASK', target, kind, evidence, dimension, tuple(bound), tuple(bound),
        control.asked_target_refs if respect_control else (),
        'source_bound_event_personal_meaning_missing' if kind == 'PERSONAL_RECEIVED_MEANING'
        else 'source_bound_experience_reason_missing')
    return decision, EmlisClarificationV1(identity('emlis-question', thread.control.thread_id, target),
        parent_request_id, thread.control.thread_id, envelope, decision, prompt)


def question_candidate(thread: AdmittedEmlisThread, plan, *, parent_request_id: str,
                       respect_control: bool = True, allow_affect_question: bool = False,
                       allow_unspecified_concern: bool = False, allow_self_understanding: bool = False,
                       allow_independent_self_understanding_action: bool = False,
                       allow_earlier_self_understanding_quote: bool = False, replay_received_target: str | None = None,
                       replay_experience_reason: str | None = None, replay_received_prompt: str | None = None):
    control = thread.control.question_control_context
    q3 = thread.control.capability_snapshot.startswith("Q3_")
    if respect_control and (control.stop or control.issued_count >= control.question_limit
                            or (thread.answers and not q3)):
        return EmlisQuestionDecisionV1("END", decision_reason="free_round_complete"), None
    if plan.input_profile.safety_kind != TRIAGE_SAFE_OBSERVATION:
        return EmlisQuestionDecisionV1("BLOCKED", decision_reason="separate_safety_owner"), None
    if q3 and thread.answers and (respect_control or replay_experience_reason or replay_received_target):
        follow = _decision_followup(thread, plan, parent_request_id, replay=not respect_control,
                                    replay_prompt=replay_experience_reason)
        if follow and (respect_control or same_question_prompt(follow[1].prompt_private, replay_experience_reason)
                       or follow[0].target_ref == replay_received_target):
            return follow
    if allow_self_understanding and q3 and thread.original.emotion == '自己理解':
        candidate = _self_understanding_candidate(thread, plan, parent_request_id=parent_request_id,
            respect_control=respect_control, allow_independent_action=allow_independent_self_understanding_action,
            allow_earlier_quote=allow_earlier_self_understanding_quote)
        if candidate is not None:
            return candidate
        return EmlisQuestionDecisionV1('END', decision_reason='no_open_self_understanding_focus'), None
    if q3 and allow_unspecified_concern:
        concern = _unspecified_concern_candidate(thread, plan,
            parent_request_id=parent_request_id, respect_control=respect_control)
        if concern is not None:
            return concern
    original = thread.original
    # Read every admitted text field before treating a dimension as missing.
    texts = tuple(str(original.normalized_current_input.get(key, ""))
                  for key in ("memo", "memo_action"))
    resolver = thread.resolver()
    if (not thread.answers
        and _source_initial_personal_meaning_from_resolver(plan.nuclei, plan.relations, resolver)):
        return EmlisQuestionDecisionV1("END", decision_reason="source_bound_personal_meaning_already_stated"), None
    if thread.control.capability_snapshot in _PAID_Q3 and (respect_control or replay_experience_reason):
        open_reason = _explicit_experience_reason_candidate(thread, plan,
            parent_request_id=parent_request_id, respect_control=respect_control)
        if open_reason is not None:
            return open_reason
    if allow_affect_question and q3:
        feeling = _feeling_circumstance_candidate(thread, plan,
            parent_request_id=parent_request_id, respect_control=respect_control)
        if feeling is not None:
            return feeling
    # When the writer records a request and their actual answer, a generic
    # reception question about the request would ignore the second field.
    # Do not replace the target of a previously issued reception question.
    # An original request can itself have been replaced. Never fall
    # through to a reception question about the superseded job. A saved
    # question still validates against the exact original target.
    revised_request = (q3 and (respect_control or replay_experience_reason) and not thread.answers
                       and re.match(_DECISION_SELF + rf'{_WORK_PERSON}(?:から|に)[^。]{{1,48}}と[^。]{{1,48}}'
                                    r'を(?:頼まれ|依頼され|お願いされ)(?:た|ました)。', texts[0].strip() + '。')
                       and re.search(r'(?:は|が)[^。、]{1,36}に(?:変更にな|変わ)|訂正(?:します)?[、，,：:][^。]*ではなく',
                                     texts[0] + '。' + texts[1]))
    if (q3 and not thread.answers and (texts[1].strip() or revised_request)
            and ((respect_control and thread.control.capability_snapshot in _PAID_Q3) or replay_experience_reason)
            and completed_reply(*texts)):
        decision = _open_conversation_or_choice(thread, plan, parent_request_id=parent_request_id,
            respect_control=respect_control, replay_received_target=replay_received_target,
            replay_experience_reason=replay_experience_reason)
        if decision is not None:
            return decision
    if revised_request and respect_control:
        return EmlisQuestionDecisionV1("END", decision_reason="no_bound_personal_meaning_target"), None
    index = {row.nucleus_id: row for row in plan.nuclei}
    reactions = tuple(row for row in plan.nuclei
                      if row.kind in {"reaction", "state", "constraint", "value", "self_evaluation"}
                      and set(row.source_fields) & {"memo", "memo_action"})
    # History is projected under Q3_FREE even when the saved question was
    # issued on a paid tier. Rebuild that exact target for validation only.
    paid_received = ((respect_control and thread.control.capability_snapshot in _PAID_Q3)
                     or (not respect_control and q3 and replay_received_target is not None))
    if not reactions and not paid_received and not replay_experience_reason:
        return EmlisQuestionDecisionV1("END", decision_reason="no_bound_personal_meaning_target"), None
    received_event = _PLUS_RECEIVED_EVENT if paid_received else _RECEIVED_EVENT
    source_spans = tuple(resolver.resolve(s) for s in resolver.span_ids)
    source_positions = {span.span_id: index for index, span in enumerate(source_spans)}
    for nucleus in plan.nuclei:
        if not set(nucleus.source_fields) & {"memo", "memo_action"}:
            continue
        anchor = final_reception_source_anchor_text(nucleus.nucleus_id, index, resolver)
        if not received_event.search(anchor) or _NONFACT.search(anchor):
            continue
        source = original.normalized_current_input[nucleus.source_fields[0]]
        if q3 and respect_control and len(nucleus.source_span_ids) == 1:
            # The standalone Q3 reader can still enable Free questions.
            # Apply the same speaker boundary even under that older policy.
            # The reception anchor can omit quotation marks. A feeling inside
            # someone else's words is not the author's reaction to them.
            span = resolver.resolve(nucleus.source_span_ids[0])
            raw = span.raw_text
            # A sentence boundary can cut a quotation between speakers.
            # Never issue a new prompt from the trailing speaker's words
            # alone, or treat their 私 as the writer. Issued prompts replay
            # through the existing exact-target path (respect_control=False).
            before = source[:span.start_index]
            if (any(before.rfind(left) > before.rfind(right) or raw.count(left) != raw.count(right)
                    for left, right in (('「', '」'), ('『', '』')))
                    or len(_SPEAKER_LABEL.findall(raw)) > 1):
                continue
            utterance = _CONVERSATION_EVENT.match(raw) if paid_received else None
            if utterance and utterance['quote']:
                # For a reaction to quoted words, keep the exact utterance
                # instead of the reception anchor stripped of its quotes.
                if utterance.end() == len(raw) or _CONVERSATION_REACTION.fullmatch(raw[utterance.end():]):
                    continue
        if (paid_received and (not thread.answers or replay_received_target) and nucleus.source_fields == ("memo",)
                and nucleus.grounding_kind == "explicit"
                and nucleus.retention == "required" and len(nucleus.source_span_ids) == 1):
            from .natural_reply_cognition import source_context_allows_finite_hints
            role = _ASSIGNED_ROLE_RESPONSE.fullmatch(source.strip())
            if role and respect_control and not source_context_allows_finite_hints(role['event']):
                role = None
            if role and texts[1].strip():
                # A separate, completed action does not tell us what the role meant.
                action = texts[1].strip().rstrip('。．.')
                other = tuple(row for row in plan.nuclei if 'memo_action' in row.source_fields)
                if (len(other) != 1 or not _source_independent_performed_action(other[0], plan.relations)
                        or resolver.resolve(other[0].source_span_ids[0]).raw_text != action
                        or role['role'] in action or _WRITTEN_EXPERIENCE_CAUSE.search(action)
                        or _PERSONAL_MEANING.search(action) or re.search(r'ために|ように|たい|気持ち|緊張|不安', action)):
                    role = None
            # A written assignment and the author's selected anxiety already
            # identify a meaningful occasion. The missing part is what the role
            # means to them, not the name of the feeling or a bodily reaction.
            if (not role and not texts[1].strip()
                    and '不安' in (original.normalized_current_input.get('emotions') or ())):
                if source_context_allows_finite_hints(source):
                    role = _ASSIGNED_ROLE_ALONE.fullmatch(source.strip())
            if role and not role.groupdict().get("separate") and _paid_received_by_current_user(nucleus, role["event"]):
                target = identity("emlis-target", original.envelope.envelope_id,
                                  nucleus.nucleus_id, "personal_role_image")
                if target in control.asked_target_refs or replay_received_target not in (None, target):
                    continue
                evidence = (resolver.qualified_ref(nucleus.source_span_ids[0]).evidence.evidence_id,)
                affected = (nucleus.nucleus_id,)
                decision = EmlisQuestionDecisionV1(
                    "ASK", target, "PERSONAL_RECEIVED_MEANING", evidence,
                    "personal_received_meaning", affected, affected,
                    control.asked_target_refs if respect_control else (),
                    "source_bound_event_personal_meaning_missing",
                )
                return decision, EmlisClarificationV1(
                    identity("emlis-question", thread.control.thread_id, target), parent_request_id,
                    thread.control.thread_id, original.envelope.envelope_id, decision,
                    f"「{role['role']}」と聞いて、どんなことをイメージしましたか？",
                )
        received_pair = (_next_received_reaction(nucleus, anchor, source, source_spans, source_positions, reactions)
                         if paid_received and len(nucleus.source_fields) == 1 else None)
        evidence_spans = nucleus.source_span_ids
        if received_pair:
            first, following, _ = received_pair
            anchor += following.raw_text.removeprefix('その')
            evidence_spans = (first.span_id, following.span_id)
        # Keep the event clause only. No arbitrary character truncation and no
        # hidden cause/character/third-party intention in the question premise.
        date = _PLUS_RECEIVED_DATE_PREFIX.match(anchor) if paid_received else None
        start = date.end() if date else 0
        event = anchor[:start] + _RECEIVED_SCENE_SEPARATOR.split(anchor[start:], maxsplit=1)[0]
        factual_received = _FACTUAL_RECEIVED
        reaction_pattern = _RECEIVED_REACTION
        if paid_received:
            timing = next((match for match in _PLUS_RECEIVED_TIME_REACTION.finditer(anchor)
                           if match.start() < len(event) and _PLUS_FACTUAL_RECEIVED.search(anchor[:match.start()])), None)
            if timing is not None:
                reaction_pattern = _PLUS_TIMED_RECEIVED_REACTION
                reaction = reaction_pattern.fullmatch(anchor[timing.start():])
                if reaction is None:
                    reaction_pattern = _PLUS_TIMED_NOMINAL_REACTION
                    reaction = reaction_pattern.fullmatch(anchor[timing.start():])
                received = anchor[:timing.start()]
                # A time link can establish context without stating the reason.
                # Require the writer's own feeling and an unambiguous recipient.
                if (reaction is None or not _paid_received_by_current_user(nucleus, received)
                        or (reaction["stem"] in {"嬉し", "うれし", "楽し"}
                            and reaction["ending"] in {"かった", "い"})):
                    continue
                event = received
                factual_received = _PLUS_FACTUAL_RECEIVED
        if (not event or not factual_received.search(event) or len(event) > 48
                or any(c in event for c in "「」『』\n")
                or re.match(r"^(?:彼|彼女|母|父|妹|弟|兄|姉|友人|上司)(?:は|が|も)", event)):
            continue
        bound_reactions = (received_pair[2] if received_pair else tuple(
            r for r in reactions if set(r.source_span_ids) & set(nucleus.source_span_ids)))
        if not bound_reactions:
            # A required whole clause can use its field's event/action role
            # while still explicitly containing the person's reaction.
            explicit_reaction = reaction_pattern.fullmatch(anchor.removeprefix(event))
            if (not paid_received or not explicit_reaction or not _paid_received_by_current_user(nucleus, event)
                    or nucleus.grounding_kind != 'explicit' or nucleus.retention != 'required'
                    or len(nucleus.source_span_ids) != 1 or any(char in anchor for char in '「」『』')):
                continue
            bound_reactions = (nucleus,)
        region = anchor if received_pair else " ".join(resolver.resolve(s).raw_text for s in nucleus.source_span_ids)
        if _PERSONAL_MEANING.search(region):
            continue
        # The two fields can describe the same reaction. A reason before the
        # scene must name the feeling rather than refer back with "その理由".
        # Keep already issued questions canonical when validating an answer.
        check_new_reason = q3 and respect_control
        reaction_region = region.strip().rstrip("。．.")
        authored_region = reaction_end = reaction_region
        if received_pair:
            authored_region = source[first.start_index:following.end_index]
            reaction_end = following.raw_text
        if check_new_reason:
            if ((_INVITED.fullmatch(event) or _ASKED_TO_REPLY.fullmatch(event))
                    and _EXPLAINED_REPLY.fullmatch(reaction_region.removeprefix(event))):
                continue
            if (nucleus.source_fields == ("memo",)
                    and authored_region == texts[0].strip().rstrip("。．.")
                    and (_LINKED_PERSONAL_REASON.fullmatch(texts[1].strip())
                         or _states_received_reaction_reason(reaction_region, event, texts[1].strip(),
                                                            reaction_pattern=reaction_pattern))):
                continue
            if (nucleus.source_fields == ("memo_action",)
                    and authored_region == texts[1].strip().rstrip("。．.")
                    and _states_received_reaction_reason(reaction_region, event, texts[0].strip(),
                                                         allow_linked=False, reaction_pattern=reaction_pattern)):
                continue
        # An immediately following self explanation of this single received
        # event also answers the target. Foreign reports and marked other
        # occasions cannot suppress it merely by sharing an input field.
        last = max(source_positions[span] for span in evidence_spans)
        if last + 1 < len(source_spans):
            following = source_spans[last + 1]
            if following.source_field in nucleus.source_fields:
                source = original.normalized_current_input[following.source_field]
                preceding = source[:following.start_index].rstrip().rstrip("。．.")
                preceding_sentence = re.split(r"[。．.!！?？\r\n]", preceding)[-1].strip()
                reaction = reaction_pattern.fullmatch(reaction_region.removeprefix(event))
                named_reason = (_NAMED_REASON_MENTION.search(following.raw_text)
                                or (paid_received and _PLUS_NOMINAL_REASON_MENTION.search(following.raw_text)))
                # A reason for a different feeling cannot explain this scene.
                adjacent_reaction = preceding_sentence == reaction_end
                requires_reason_binding = q3 and adjacent_reaction and reaction and named_reason
                if (not requires_reason_binding and _PERSONAL_MEANING.search(following.raw_text)
                        and not re.search(r"別|ほか|他の|[「」『』]|(?:彼|彼女|母|父|上司)(?:は|が|も)", following.raw_text)):
                    continue
                if (check_new_reason and adjacent_reaction
                        and _states_received_reaction_reason(reaction_region, event, source[following.start_index:],
                                                             reaction_pattern=reaction_pattern)):
                    continue
        target = identity("emlis-target", original.envelope.envelope_id,
                          nucleus.nucleus_id, "personal_received_meaning")
        if replay_received_target is not None and target != replay_received_target:
            continue
        if (respect_control or q3) and target in control.asked_target_refs:
            continue
        evidence = tuple(resolver.qualified_ref(s).evidence.evidence_id for s in evidence_spans)
        affected = tuple(dict.fromkeys((nucleus.nucleus_id, *(r.nucleus_id for r in bound_reactions))))
        decision = EmlisQuestionDecisionV1(
            "ASK", target, "PERSONAL_RECEIVED_MEANING", evidence,
            "personal_received_meaning", affected,
            affected if q3 else tuple(plan.response_plan.human_reception_plan.target_nucleus_ids)
            if plan.response_plan.human_reception_plan else (),
            control.asked_target_refs if respect_control else (),
            "source_bound_event_personal_meaning_missing",
        )
        reaction_text = reaction_region.removeprefix(event)
        reaction = reaction_pattern.fullmatch(reaction_text)
        # Keep the same accepted event, proof and identifier. A qualifier
        # formerly hid the named feeling. Replay its exact older question.
        if (paid_received and not reaction and reaction_pattern is _RECEIVED_REACTION
                and not (replay_received_target and replay_received_prompt == received_prompt(event, None))):
            clarified = re.sub(r'^(のに|けれども?|けど|が|[、，,])([、，,]?)(?:なんだか|なぜか|なんとなく|なぜだか)[、，,]?',
                               r'\1\2', reaction_text)
            reaction = reaction_pattern.fullmatch(clarified)
        question = EmlisClarificationV1(
            identity("emlis-question", thread.control.thread_id, target), parent_request_id,
            thread.control.thread_id, original.envelope.envelope_id, decision,
            (received_prompt(event, reaction)
             if paid_received else f"「{event}」は、あなたにはどんな意味として届きましたか。"),
        )
        return decision, question
    # History can be read under Free after an earlier paid question. Only
    # reconstruct an already issued reason target, never issue a new one.
    if (thread.control.capability_snapshot in _PAID_Q3 or paid_received
            or (q3 and not respect_control and replay_experience_reason)):
        missing = _open_conversation_or_choice(thread, plan, parent_request_id=parent_request_id,
            respect_control=respect_control, replay_received_target=replay_received_target,
            replay_experience_reason=replay_experience_reason)
        if missing is not None:
            return missing
    appraisal = _appraisal_standard_candidate(thread, plan, parent_request_id=parent_request_id,
                                              respect_control=respect_control)
    if appraisal is not None:
        return appraisal
    return EmlisQuestionDecisionV1("END", decision_reason="no_bound_personal_meaning_target"), None


def validate_question_binding(thread: AdmittedEmlisThread, plan) -> None:
    question = thread.control.question_control_context.pending_question
    if question is None:
        raise ValueError("emlis_question_required")
    if thread.control.capability_snapshot.startswith("Q3_"):
        control = thread.control.question_control_context
        prior = replace(control, pending_question=None, issued_count=len(control.asked_target_refs) - 1,
                        asked_target_refs=control.asked_target_refs[:-1], issued_questions=control.issued_questions[:-1])
        thread = replace(thread, control=replace(thread.control, question_control_context=prior))
    self_understanding = question.decision.target_kind == PERSONAL_SELF_UNDERSTANDING_FOCUS
    # Reconstruct the event that was actually issued. An earlier scene can
    # already have an authored explanation, or predate the current policy.
    replay_target = (question.decision.target_ref if thread.control.capability_snapshot.startswith("Q3_")
                     and question.decision.target_kind == "PERSONAL_RECEIVED_MEANING" else None)
    _, canonical = question_candidate(thread, plan, parent_request_id=question.parent_request_id,
        respect_control=False, allow_affect_question=question.decision.target_kind == PERSONAL_FEELING_CIRCUMSTANCE,
        allow_unspecified_concern=question.decision.target_kind == PERSONAL_UNSPECIFIED_CONCERN,
        allow_self_understanding=self_understanding, allow_independent_self_understanding_action=self_understanding,
        allow_earlier_self_understanding_quote=self_understanding, replay_received_target=replay_target,
        replay_received_prompt=question.prompt_private if replay_target else None,
        replay_experience_reason=question.prompt_private
            if question.decision.target_kind == PERSONAL_EXPERIENCE_REASON else None)
    if canonical is not None:
        canonical = replace(canonical, decision=replace(
            canonical.decision, asked_target_refs=question.decision.asked_target_refs))
        if question == canonical:
            return
        # A historical item must still match every original proof and ID.
        # Only the previous wording for this exact target can be substituted.
        if question == replace(canonical, prompt_private=legacy_question_prompt(canonical.prompt_private)):
            return
        if canonical.decision.target_kind == PERSONAL_FEELING_CIRCUMSTANCE:
            witness = standalone_feeling_witness(thread.original.normalized_current_input, plan)
            if witness:
                previous = feeling_prompt(witness[0])
                if any(question == replace(canonical, prompt_private=prompt)
                       for prompt in (previous, legacy_question_prompt(previous))):
                    return
        if canonical.decision.target_kind == PERSONAL_UNSPECIFIED_CONCERN:
            # Only the historical display wording may differ. Its target,
            # source proof, request binding and question ID still must match.
            legacy = unspecified_concern_focus(thread.original.normalized_current_input, legacy_problem_prompt=True)
            if legacy and legacy[1] == 'problem' and question == replace(canonical, prompt_private=legacy[2]):
                return
    raise ValueError("emlis_question_noncanonical")


def _model_v3_question_candidate(prepared, native, meaning, *, parent_request_id, respect_control):
    """The actual one-question target, never a provider-created pending ID."""
    family = native["family"]
    choices = {
        "BOOK_CONCERN_V3": ("remaining_concern", "PERSONAL_CONCERN_TARGET", "何が気になりますか？"),
        "SHOP_DISTANCE_V3": ("felt_left_behind", "PERSONAL_FEELING_REASON", "「少し置いていかれた気がした」のはなぜですか？"),
    }
    if native["stage"] != "INITIAL" or family not in choices:
        return EmlisQuestionDecisionV1("END", decision_reason="model_question_target_unavailable"), None
    role, focus, prompt = choices[family]
    thread = prepared.thread
    control = thread.control.question_control_context
    ref = native["roles"][role]["claim_ref"]
    gaps = [g for g in meaning["unknowns"] if g["kind"] == "NOT_STATED" and g["target_claim_refs"] == [ref]]
    if len(gaps) != 1:
        return EmlisQuestionDecisionV1("END", decision_reason="model_question_target_unavailable"), None
    target = identity("emlis-target", thread.original.envelope.envelope_id,
        prepared.checkpoint.snapshot_ref, ref, gaps[0]["unknown_id"], focus)
    if (respect_control and control.pending_question is not None) or target in control.asked_target_refs:
        return EmlisQuestionDecisionV1("END", decision_reason="model_question_target_already_asked"), None
    evidence = (identity("model-question-evidence", prepared.checkpoint.snapshot_ref, native["roles"][role]),)
    decision = EmlisQuestionDecisionV1("ASK", target, focus, evidence, focus.lower(), (ref,), (ref,),
        control.asked_target_refs if respect_control else (), "source_bound_personal_explanation_missing")
    question = EmlisClarificationV1(identity("emlis-question", thread.control.thread_id, target, prepared.checkpoint.snapshot_ref),
        parent_request_id, thread.control.thread_id, thread.original.envelope.envelope_id, decision, prompt)
    return decision, question


def model_question_candidate(prepared, *, parent_request_id: str, respect_control: bool = True):
    """Issue one source-derived question for an admitted private model profile.

    The provider's wording and any provider-supplied ID are not authority. This
    owner derives the target, prompt and identity from the admitted appraisal
    object and its NOT_STATED personal-significance gap. The same pure function
    is used when a real answer is rebound to its previously issued question.
    """
    import json
    from .emlis_semantic_admission import ModelPreparedMeaning
    if type(prepared) is not ModelPreparedMeaning:
        raise ValueError("model_question_prepared_type_invalid")
    thread = prepared.thread
    control = thread.control.question_control_context
    if (control.stop or thread.answers or control.issued_count >= control.question_limit
            or thread.control.capability_snapshot not in {"FREE_Q1", "Q3_FREE"}):
        return EmlisQuestionDecisionV1("END", decision_reason="free_round_complete"), None
    proposal = json.loads(prepared.question_proposal_json)
    if proposal is None:
        return EmlisQuestionDecisionV1("END", decision_reason="model_question_not_proposed"), None
    native = json.loads(prepared.native_bindings_json)
    meaning = json.loads(prepared.meaning_json)["candidate"]
    if native.get("family") in {"BOOK_CONCERN_V3", "SHOP_DISTANCE_V3"}:
        return _model_v3_question_candidate(prepared, native, meaning, parent_request_id=parent_request_id, respect_control=respect_control)
    roles = native["roles"]
    if native["stage"] != "INITIAL" or not {"solo_appraisal_object", "joy"} <= set(roles):
        return EmlisQuestionDecisionV1("END", decision_reason="model_question_target_unavailable"), None
    object_ref, joy_ref = (roles[key]["claim_ref"] for key in ("solo_appraisal_object", "joy"))
    gaps = tuple(row for row in meaning["unknowns"]
        if row["kind"] == "NOT_STATED" and set(row["target_claim_refs"]) == {object_ref, joy_ref})
    if (len(gaps) != 1 or proposal["focus"] != "PERSONAL_JOY_SIGNIFICANCE"
            or proposal["target_unknown_ref"] != gaps[0]["unknown_id"]
            or set(proposal["claim_refs"]) != {object_ref, joy_ref}):
        return EmlisQuestionDecisionV1("END", decision_reason="model_question_target_unavailable"), None
    object_text = roles["solo_appraisal_object"]["text"]
    if not object_text or any(character in object_text for character in "「」『』\n\r。！？!?"):
        return EmlisQuestionDecisionV1("END", decision_reason="model_question_target_unavailable"), None
    target = identity("emlis-target", thread.original.envelope.envelope_id,
                      prepared.checkpoint.snapshot_ref, object_ref, joy_ref,
                      gaps[0]["unknown_id"], "personal_joy_significance")
    if (respect_control and control.pending_question is not None) or target in control.asked_target_refs:
        return EmlisQuestionDecisionV1("END", decision_reason="model_question_target_already_asked"), None
    evidence = tuple(identity("model-question-evidence", prepared.checkpoint.snapshot_ref, roles[key])
                     for key in ("solo_appraisal_object", "joy"))
    decision = EmlisQuestionDecisionV1("ASK", target, "PERSONAL_JOY_SIGNIFICANCE", evidence,
        "personal_joy_significance", (object_ref, joy_ref), (object_ref, joy_ref),
        control.asked_target_refs if respect_control else (),
        "source_bound_joy_personal_significance_missing")
    question = EmlisClarificationV1(
        identity("emlis-question", thread.control.thread_id, target, prepared.checkpoint.snapshot_ref),
        parent_request_id, thread.control.thread_id, thread.original.envelope.envelope_id, decision,
        f"「{object_text}」がなぜ嬉しかったのですか？")
    return decision, question
