"""Mash-approved P4: bounded, private offline Piece semantic snapshots.

Not a provider, public B8 adapter, general Japanese parser or safety issuer.
The initial family keeps six claims in five written sentences. Source/selection
and candidate meaning stay distinct; this module never authors Piece text.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace
import hashlib
import json
import math
import re

from .contracts import EngineStatus, ExecutionMode
from .preparation import (PreparedRequest, CandidateReceipt, prepare_piece,
                          receive_candidate, _candidate, _unique_object)

PROFILE = 'piece_candidate_snapshot.v1'
SCHEMA = 'cocolon.cmee.piece_semantic_snapshot.v1'
PLAN_SCHEMA = 'cocolon.cmee.piece_semantic_plan.v1'
ARTIFACT_SCHEMA = 'cocolon.cmee.piece_semantic_artifact.v1'
MEANING_VERSION = 'cocolon.cmee.piece_candidate_meaning.v1'
STATE_SCHEMA = 'cocolon.cmee.piece_semantic_state.v1'


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


class PieceSemanticError(ValueError):
    pass


class PieceSemanticUnsupported(PieceSemanticError):
    pass


def require(condition, code='piece_semantic_binding_invalid'):
    if not condition:
        raise PieceSemanticError(code)


@dataclass(frozen=True, slots=True, repr=False)
class PieceSemanticInputV1:
    prepared: PreparedRequest
    receipt: CandidateReceipt
    semantic_profile: str = PROFILE


@dataclass(frozen=True, slots=True, repr=False)
class PieceModelInputV1:
    """One fixed model response; no model-written plan or safety decision."""
    prepared: PreparedRequest
    receipt: CandidateReceipt


# Bounded evidence for the same requested task and the portion the writer
# actually agreed to take on. Keep this separate from a causal link marker:
# neither the request nor the feeling is a reason for accepting the task.
_REQUESTED_WORK_VERBS = {'見直し': '見直す', '確認': '確認する', '修正': '修正する'}
_WRITTEN_SCOPE_CHOICE = re.compile(
    r'[一-鿿々ァ-ヺーA-Za-z0-9]{1,24}の(?P<work>見直し|確認|修正)を頼まれた。'
    r'自分で範囲を選べるよう(?:最初に|初めに|先に)?聞いてくれたのが嬉しかった。')
_WRITTEN_PARTIAL_ACCEPTANCE = re.compile(
    r'(?:(?:持ち帰れる|作業できる|使える)?時間は(?:少なかった|短かった)が[、，,])?'
    r'(?:(?:初めの|最初の)[一二三四五六七八九十0-9]{1,3}(?:面|枚|項目|段落|ページ)|前半|後半|一部)だけを'
    r'(?P<work>見直す|確認する|修正する)と伝えて引き受けた。'
    r'(?:残りは(?:別の当番|別の担当者|他の担当者)に任せた。)?')


def _saved_partial_acceptance_link(memo: str, action: str) -> bool:
    requested = _WRITTEN_SCOPE_CHOICE.fullmatch(memo.strip())
    accepted = _WRITTEN_PARTIAL_ACCEPTANCE.fullmatch(action.strip())
    return bool(requested and accepted and
                _REQUESTED_WORK_VERBS[requested['work']] == accepted['work'])


# A complete sentence in the first field can still be quoted, denied
# or reassigned in the next field. Check before any memo-only route,
# including the normal author path for a punctuated sentence.
_FOLLOWING_QUALIFICATION = re.compile(
    r'(?:[」』、，,]\s*)?(?:'
    r'(?:って|と(?!りあえず|ころで|きどき|ても|にかく))(?:[^。！？!?\n]{0,18}?(?:言[っいうわ]|話[しす]|書い|聞い|語っ|つぶや|呟い|送っ|答え|伝えた)'
    r'|いう(?:のは|話|夢|設定|意味)|思いきや)'
    r'|(?:のは|そう(?:話した|言った|書いた)のは|と思ったのは)'
    r'|(?:これ|それ|今の|さっきの|本当|実際)(?:は|も)[^。！？!?\n]{0,18}の(?:話|発言|台詞|言葉|気持ち)(?:です|だ|[。！？!?]|$)'
    r'|訂正[、，,:：。]|なんて(?:思わ|言わ|考え|書か)な|はずだった'
    r'|(?:でも|だけど|けれども?)、?(?:今は|本当は|実際は)(?:違う|そうではない|そうじゃない))')


def _piece_model_uses_memo_only(source, profile):
    """Use the thought alone unless written evidence also selects the action.

    Action-only and selected answer/correction sources use their own readers.
    The complete original remains bound even when only the thought is used.
    """
    from .piece_source import build_piece_source_meaning, saved_action_link_marker
    from .piece_v1c import MODEL_MEMO_SELECTION_PROFILE, compile_piece_artifact_plan
    from piece_v2_contract import PieceContractError
    from piece_v2_generation import PieceSourceSnapshot

    if (profile != MODEL_MEMO_SELECTION_PROFILE or type(source) is not PieceSourceSnapshot
            or source.saved_original_json is None):
        return False
    record = json.loads(source.saved_original_json)
    if not isinstance(record, dict) or not all(
            isinstance(record.get(field), str) and record[field].strip() for field in ('memo', 'memo_action')):
        return False
    memo, action = record['memo'], record['memo_action']
    from .piece_consultation_episode import revised_in_action, saved_request_and_reply, split_decision
    reply = saved_request_and_reply(memo, action)
    if not reply:
        decision = split_decision(memo, action)
        if decision is False:
            raise PieceSemanticUnsupported('piece_model_unresolved_revision')
        reply = bool(decision)
    if not reply and revised_in_action(memo, action):
        # A change of answer can only be used together with both exact
        # fields, including the initial reply and the intervening event.
        from piece_v2_linked_diary import _work_request_outcome, linked_diary_fields
        if _work_request_outcome(memo, action) and linked_diary_fields(source) == (memo, action):
            return False
        raise PieceSemanticUnsupported('piece_model_unresolved_revision')
    if (saved_action_link_marker(memo, action) is None
            and not _saved_partial_acceptance_link(memo, action)
            and not reply):
        from piece_v2_linked_diary import linked_diary_fields, needs_literal_continuation, unresolved_reply
        pair = linked_diary_fields(source)
        if pair is None:
            if _FOLLOWING_QUALIFICATION.match(action.lstrip()) or unresolved_reply(memo, action):
                raise PieceSemanticUnsupported('piece_model_unresolved_revision')
            return True
        if needs_literal_continuation(pair):
            # A connective at the field boundary only has a reading
            # when its exact continuation is retained.
            return False
    try:
        meaning = build_piece_source_meaning(source, expected_owner_id=source.owner_id,
            expected_saved_input_id=source.saved_input_id, expected_source_version=source.source_version)
        only = len(compile_piece_artifact_plan(meaning).block_node_ids) != 2
        if only and reply:
            raise PieceSemanticUnsupported('piece_model_incomplete_reply')
        return only
    except PieceContractError:
        if reply:
            raise PieceSemanticUnsupported('piece_model_incomplete_reply') from None
        # An action the existing reader cannot verify does not stop the
        # ordinary Piece from using the independently eligible thought.
        return True


def _piece_model_long_memo_span(source, profile):
    from .piece_source import long_piece_memo_span
    from .piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from piece_v2_generation import PieceSourceSnapshot

    if (profile == MODEL_MEMO_SELECTION_PROFILE and type(source) is PieceSourceSnapshot
            and source.saved_original_json is not None):
        record = json.loads(source.saved_original_json)
        if type(record) is dict and type(record.get('memo')) is str:
            return long_piece_memo_span(record['memo'], action=record.get('memo_action') or '')
    return None


def prepare_piece_model_request(request, *, realization_profile=None):
    from .piece_v1c import PieceGenerationRequest, MODEL_MEMO_SELECTION_PROFILE, MODEL_REALIZATION_PROFILES
    from .piece_refined import PieceRefinedSourceSnapshot, PieceCorrectedSourceSnapshot
    from .piece_deep_insight import PieceDeepInsightSourceSnapshot
    from piece_v2_generation import PieceSourceSnapshot
    from .preparation import _prepare
    from .preparation_sources import piece_model_material
    require(type(request) is PieceGenerationRequest
            and request.execution_mode == ExecutionMode.OFFLINE_CANDIDATE.value
            and request.core_id == 'piece' and request.product_job == 'EXPRESS_AND_SHARE'
            and type(request.request_id) is str and bool(request.request_id.strip()),
            'piece_model_request_binding')
    source = (request.source.original if type(request.source) in
        (PieceRefinedSourceSnapshot, PieceCorrectedSourceSnapshot, PieceDeepInsightSourceSnapshot) else request.source)
    require(type(source) is PieceSourceSnapshot
            and source.saved_input_id == request.expected_saved_input_id
            and source.source_version == request.expected_source_version,
            'piece_model_source_binding')
    if realization_profile is None:
        from piece_model_source import application_piece_realization_profile
        realization_profile = application_piece_realization_profile()
    require(realization_profile is None or realization_profile in MODEL_REALIZATION_PROFILES,
            'piece_model_realization_profile')
    if realization_profile is None and request.requested_format not in (None, 'short_essay'):
        raise PieceSemanticUnsupported('piece_model_format_not_supported')
    long_memo_span = _piece_model_long_memo_span(request.source, realization_profile)
    material = piece_model_material(request.source, expected_owner_id=request.expected_owner_id,
        tier=request.tier, original_memo_only=(long_memo_span is None and
            _piece_model_uses_memo_only(request.source, realization_profile)),
        allow_answered_thought_group=realization_profile == MODEL_MEMO_SELECTION_PROFILE,
        long_memo_span=long_memo_span)
    if long_memo_span is not None:
        piece_model_source_plan(request, realization_profile=realization_profile)
    if realization_profile is not None:
        material['control']['realization_profile'] = realization_profile
        material['control']['requested_format'] = request.requested_format
    if request.layout_fit_max_characters is not None:
        maximum = request.layout_fit_max_characters
        require(type(maximum) is int and 0 < maximum <= 1024, 'piece_model_layout_fit_budget')
        material['control']['layout_fit_max_characters'] = maximum
    return _prepare(material)


PIECE_FIELD_SLOTS_FORMAT = 'piece.field_slots.v1'


def _two_line_memo_fields(material, slots, fields):
    """Unpack a proven line boundary in the parsed candidate, never in the raw receipt."""
    from .piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    control = material['control']
    if (control.get('realization_profile') != MODEL_MEMO_SELECTION_PROFILE
            or control.get('requested_format') not in (None, 'short_essay')
            or 'layout_fit_max_characters' in control or control.get('original_memo_only')
            or len(material['sources']) != 1 or tuple(slots) != ('memo_0', 'memo_1')):
        return fields
    source = material['sources'][0]
    original = source.get('original')
    first, second = (slot.get('literal') for slot in slots.values())
    if (type(original) is not dict or original.get('memo_action', False) not in ('', None)
            or type(first) is not str or type(second) is not str or first == second
            or original.get('memo') not in (first + '\n' + second, first + '\r\n' + second)):
        return fields
    merged = fields['memo_0']
    if fields['memo_1'] == ',':
        # The model sometimes puts both complete paragraphs into slot 0
        # and emits just a separator in slot 1. Only split the actual
        # candidate bytes at the one boundary proven by the saved memo.
        # Do not supply a missing word, a missing stop, or another field.
        boundary = len(first)
        if (merged == first + second
                and control.get('source_stage') == 'normal_observation'
                and source.get('role') == 'ORIGINAL_INPUT' and source.get('source_id') == original.get('id')
                and source.get('text_fields') == {key: original[key] for key in ('memo', 'memo_action')}
                and slots['memo_0']['scalar_start'] == 0 and slots['memo_1']['scalar_end'] == len(original['memo'])
                and all(part == part.strip() and re.fullmatch(r'(?:[^。！？!?{}:\r\n]+。)+', part)
                        for part in (first, second))
                and merged.find(first, 1) == -1 and merged.find(second) == boundary):
            return {'memo_0': merged[:boundary], 'memo_1': merged[boundary:]}
        return fields
    if fields['memo_0'] == original['memo']:
        return dict(fields, memo_0=first) if fields['memo_1'] == second else fields
    # A collapsed newline is unambiguous only when the author already
    # closed both sentences. Keep the second slot for normal review.
    # No inferred stop inside a clause, no reordered or invented words.
    if not all(re.fullmatch(r'[^。！？!?{}:]+。', part) for part in (first, second)):
        return fields
    endings = (second, second[:-1])
    if fields['memo_1'] in endings and merged in (first + second, first + second[:-1]):
        return dict(fields, memo_0=first)
    return fields


_DIGIT_WIDTH = str.maketrans('０１２３４５６７８９', '0123456789')
_MEASURE_SPACE = re.compile(r'(?<=[一-龥々ぁ-んァ-ヴー]) (?=[0-9])|(?<=[0-9]) (?=[一-龥々ぁ-んァ-ヴー]|km)')


def _same_digit_spacing(original, block):
    # Allow one ASCII space at a digit / Japanese boundary. Never join
    # two runs of digits or change a quantity, sign, date or unit.
    if type(block) is not str or len(block) > len(original) + 2 * len(re.findall(r'[0-9０-９]+', original)):
        return False

    def comparable(value):
        # Only the width of a written decimal point within a kilometre
        # quantity may vary. Never parse floats or remove a separator.
        return re.sub(r'(?<=[0-9])．(?=[0-9]{1,2}(?:キロ|km))', '.', value.translate(_DIGIT_WIDTH))

    written = _MEASURE_SPACE.sub('', block.translate(_DIGIT_WIDTH))
    return comparable(written) == comparable(original)


def _same_written_measure(memo, action, fields):
    from piece_v2_linked_diary import (
        _intent_and_outcome,
        _state_and_activity,
    )

    # Check each amount against its own original slot. A distance the
    # writer hoped to run must never stand in for the distance run.
    if not (_same_digit_spacing(memo, fields['memo_0'])
            and _same_digit_spacing(action, fields['memo_action_1'])):
        return False
    # The action may omit an object already named in a wish. Verify the
    # full pair before restoring any digit width or spacing from storage.
    return bool(_intent_and_outcome(memo, action)
                or (len(action) <= 96 and _state_and_activity(memo, action, measured_only=True)))


def _aligned_outing_fields(source, slots, fields):
    """Recover a merged two-line thought followed by two exact copies of the action."""
    from piece_v2_safe_transform import anonymous_outing_blocks

    original = source['original']
    memo, action = original.get('memo'), original.get('memo_action')
    if (type(memo) is not str or type(action) is not str or len(memo) > 160 or len(action) > 97
            or source.get('text_fields') != {'memo': memo, 'memo_action': action}
            or fields['memo_1'] != action or fields['memo_action_2'] != action):
        return fields
    lines = anonymous_outing_blocks(memo, action)
    if not lines or len(lines) != 3:
        return fields
    first, second, _ = lines
    merged = fields['memo_0']
    if (merged != first + second or memo not in (first + '\n' + second, first + '\r\n' + second)
            or action in merged):
        return fields
    spans = (('memo', 0, first), ('memo', len(memo) - len(second), second), ('memo_action', 0, action))
    for slot, (name, start, text) in zip(slots.values(), spans, strict=True):
        if (slot.get('source_role') != source['role'] or slot.get('source_id') != source['source_id']
                or slot.get('field_path') != name or slot.get('literal') != text
                or (slot.get('scalar_start'), slot.get('scalar_end')) != (start, start + len(text))):
            return fields
    return dict(memo_0=merged[:len(first)], memo_1=merged[len(first):], memo_action_2=fields['memo_action_2'])


def _aligned_diary_fields(material, slots, fields):
    """The author sometimes repeats the exact action before a reflection.

    Unpack only complete, separately saved fields with a proven boundary.
    Leave the original response intact and run the normal content checks.
    """
    from .piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from piece_v2_content_policy import ENVELOPES
    from piece_v2_linked_diary import (
        _daily_choice, _parallel_choices, _reflection_and_event, _state_and_activity, _written_moment,
    )

    control = material['control']
    outing = tuple(slots) == ('memo_0', 'memo_1', 'memo_action_2')
    if (not (outing or tuple(slots) == ('memo_0', 'memo_action_1')) or len(material['sources']) != 1
            or control.get('realization_profile') != MODEL_MEMO_SELECTION_PROFILE
            or control.get('source_stage') != 'normal_observation'
            or control.get('requested_format') not in (None, 'short_essay')
            or 'layout_fit_max_characters' in control or control.get('original_memo_only')):
        return fields
    source = material['sources'][0]
    original = source.get('original')
    if (type(original) is not dict or source.get('role') != 'ORIGINAL_INPUT'
            or source.get('source_id') != original.get('id')):
        return fields
    if outing:
        return _aligned_outing_fields(source, slots, fields)
    for slot, name in zip(slots.values(), ('memo', 'memo_action'), strict=True):
        text = original.get(name)
        allowed = (r'(?:[一-龥々ぁ-んァ-ヴー、。0-9０-９]|(?<=[0-9０-９])km|'
                   r'(?<=[0-9０-９])[.．](?=[0-9０-９]{1,2}(?:キロ|km)))+')
        if (type(text) is not str or len(text) > ENVELOPES['short_essay'][1] or not re.fullmatch(allowed, text)
                or slot.get('source_role') != 'ORIGINAL_INPUT' or slot.get('source_id') != source['source_id']
                or slot.get('field_path') != name or slot.get('literal') != text
                or (slot.get('scalar_start'), slot.get('scalar_end')) != (0, len(text))):
            return fields
    memo, action = original['memo'], original['memo_action']
    digits = re.search(r'[0-9０-９]', memo + action)
    if len(memo) > 96 or (len(action) > 96 and not digits):
        return fields
    if digits:
        if (source.get('text_fields') == {'memo': memo, 'memo_action': action}
                and _same_written_measure(memo, action, fields)):
            return {'memo_0': memo, 'memo_action_1': action}
        return fields
    # A single model-added stop at a previously unpunctuated boundary
    # can be removed only after both complete authored clauses match.
    if (source.get('text_fields') == {'memo': memo, 'memo_action': action}
            and all(value == text or (not text.endswith('。') and value == text + '。')
                    for text, value in ((memo, fields['memo_0']), (action, fields['memo_action_1'])))
            and (_written_moment(memo, action) or _written_moment(action, memo))):
        return dict(memo_0=memo, memo_action_1=action)
    if '。' in memo or '。' in action:
        # The first account may lose a comma after its connective. Only
        # restore a single omitted comma from the fully witnessed pair.
        first, stop, rest = memo.partition('。')
        if (stop and fields['memo_action_1'] == action and _parallel_choices(memo, action)
                and re.search(r'(?:ので|から|のために)、', first)
                and fields['memo_0'] == re.sub(r'(ので|から|のために)、', r'\1', first, count=1) + stop + rest):
            return dict(memo_0=memo, memo_action_1=action)
        return fields
    # The model may add sentence stops to two intact, independent entries.
    # Strip only those extra stops, never a character the writer supplied.
    if (fields['memo_0'] in (memo, memo + '。')
            and fields['memo_action_1'] in (action, action + '。')
            and not memo.endswith('、')
            and (_daily_choice(memo, action) or _state_and_activity(memo, action) == (memo, action))):
        return dict(memo_0=memo, memo_action_1=action)
    if (fields['memo_action_1'] == action + '。' and fields['memo_0'] == action + '。' + memo + '。'
            and action not in memo and memo not in action and not memo.endswith(('のに', 'けど'))
            and _reflection_and_event(memo, action)):
        return dict(memo_0=fields['memo_0'][len(action) + 1:-1], memo_action_1=fields['memo_action_1'][:-1])
    return fields


def _piece_model_body(raw, *, prepared=None, candidate_format=None):
    def invalid(_):
        raise ValueError('piece_model_nonfinite_json')
    value = json.loads(raw, object_pairs_hook=_unique_object, parse_constant=invalid)
    max_fields = 3
    if candidate_format == PIECE_FIELD_SLOTS_FORMAT:
        from .preparation_sources import piece_model_field_slots
        material = prepared.payload()
        slots = piece_model_field_slots(material)
        # A corrected answer can require four independently checked input
        # fields. A raw body supplied without server slots stays capped at three.
        max_fields = len(slots)
        require(type(value) is dict and set(value) == {'field_blocks'}
                and type(value['field_blocks']) is dict, 'piece_model_field_slots_shape')
        if len(slots) == 4:
            from .preparation_sources import corrected_field_pair
            received = value['field_blocks']
            thought, action = corrected_field_pair(slots)
            last, public_last = (('answer_text_private_3', 'answer_text_private_2')
                                 if 'answer_text_private_3' in slots else ('memo_3', 'memo_2'))
            require(set(received) == {'memo_0', 'answer_text_private_1', public_last}
                    and received['memo_0'] == thought + action, 'piece_model_field_slots_shape')
            # Split only at the proven boundary of the unmodified candidate.
            value = dict(field_blocks=dict(memo_0=thought, memo_action_1=action,
                answer_text_private_2=received['answer_text_private_1'], **{last: received[public_last]}))
        require(set(value['field_blocks']) == set(slots), 'piece_model_field_slots_shape')
        from .piece_interactions import received_interaction_fields
        fields = _two_line_memo_fields(material, slots, value['field_blocks'])
        fields = _aligned_diary_fields(material, slots, fields)
        fields = received_interaction_fields(material, slots, fields)
        if material['control'].get('long_memo_selection') and len(material['sources']) == 1:
            from .piece_v1c import MODEL_MEMO_SELECTION_PROFILE
            if material['control'].get('realization_profile') == MODEL_MEMO_SELECTION_PROFILE:
                from piece_9b_json import decode_selected_memo
                from .piece_source import piece_paired_public_slots
                fields = decode_selected_memo(fields, piece_paired_public_slots(slots))
        blocks = []
        for key, slot in slots.items():
            block = fields[key]
            require(type(block) is str and block.strip(), 'piece_model_field_slots_shape')
            if '\n' in block or '\r' in block:
                require(key == 'memo_0' and slot['source_role'] == 'ORIGINAL_INPUT'
                        and material['control'].get('grouped_answered_thought') is True
                        and block == slot.get('literal'), 'piece_model_field_slots_shape')
                from .piece_refined import _saved_open_focus_paragraphs
                # Only the candidate's internal slot is packed. The receipt keeps the raw response.
                block = ''.join(_saved_open_focus_paragraphs(block))
            blocks.append(block)
        value = dict(body_blocks=blocks)
    else:
        require(candidate_format is None, 'piece_model_candidate_format')
    require(type(value) is dict and set(value) == {'body_blocks'}
            and type(value['body_blocks']) is list and 1 <= len(value['body_blocks']) <= max_fields
            and all(type(b) is str and b.strip() for b in value['body_blocks']),
            'piece_model_body_shape')
    canonical(value).encode('utf-8')
    return value


def receive_piece_model_candidate(prepared, *, raw_output, finish_reason, request_id=None,
        provider=None, model=None, revision=None, usage=None, elapsed_seconds=None, adapter_revision=None,
        candidate_format=None, realization_profile=None):
    """Retain an exact body-only response; never repair it or grant adoption."""
    request_id = prepared.request_id if request_id is None and type(prepared) is PreparedRequest else request_id
    require(type(prepared) is PreparedRequest and request_id == prepared.request_id
            and prepared.request_id == 'prep-' + hashlib.sha256(prepared.private_json.encode()).hexdigest()
            and prepared.payload().get('task') == 'PIECE_MODEL_BODY', 'piece_model_receipt_request')
    require(raw_output is None or type(raw_output) is str, 'piece_model_raw_output')
    require(all(v is None or type(v) is str for v in (provider, model, revision, finish_reason, adapter_revision)),
            'piece_model_metadata')
    require(elapsed_seconds is None or (type(elapsed_seconds) in (int, float)
            and math.isfinite(elapsed_seconds) and elapsed_seconds >= 0), 'piece_model_elapsed')
    require(usage is None or (type(usage) is dict and all(type(k) is str
            and (v is None or (type(v) is int and v >= 0)) for k, v in usage.items())), 'piece_model_usage')
    require(candidate_format in (None, PIECE_FIELD_SLOTS_FORMAT), 'piece_model_candidate_format')
    from .piece_v1c import MODEL_REALIZATION_PROFILES
    require((realization_profile is None or realization_profile in MODEL_REALIZATION_PROFILES)
            and prepared.payload()['control'].get('realization_profile') == realization_profile,
            'piece_model_realization_profile')
    packet = None
    status = 'EMPTY'
    if raw_output is not None and raw_output.strip():
        try:
            packet = _piece_model_body(raw_output, prepared=prepared, candidate_format=candidate_format)
            status = 'CANDIDATE_UNREVIEWED'
        except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
            status = 'INVALID_FORMAT'
    if finish_reason in {'timeout', 'length', 'error'}:
        status = {'timeout': 'TIMEOUT', 'length': 'TOKEN_LIMIT', 'error': 'PROVIDER_ERROR'}[finish_reason]
    elif finish_reason != 'stop':
        status = 'UNKNOWN_FINISH'
    metadata = dict(provider=provider, model=model, revision=revision, usage=usage,
        finish_reason=finish_reason, elapsed_seconds=elapsed_seconds,
        evidence_check='BODY_UNREVIEWED_NOT_SEMANTIC_ADMISSION')
    if adapter_revision is not None:
        metadata['adapter_revision'] = adapter_revision
    if candidate_format is not None:
        metadata['candidate_format'] = candidate_format
    if realization_profile is not None:
        metadata['realization_profile'] = realization_profile
    return CandidateReceipt(request_id, status, raw_output,
        canonical(packet) if packet is not None else None, canonical(metadata))


def validate_piece_model_input(request, value):
    """Rebind the immutable receipt and source; acquisition is never replayed."""
    require(type(value) is PieceModelInputV1 and type(value.receipt) is CandidateReceipt,
            'piece_model_input_binding')
    profile = json.loads(value.receipt.metadata_json).get('realization_profile')
    prepared = prepare_piece_model_request(request, realization_profile=profile)
    require(type(value) is PieceModelInputV1 and type(value.prepared) is PreparedRequest
            and value.prepared == prepared and type(value.receipt) is CandidateReceipt,
            'piece_model_input_binding')
    receipt = value.receipt
    metadata = json.loads(receipt.metadata_json, object_pairs_hook=_unique_object)
    base_keys = {'provider', 'model', 'revision', 'usage',
                 'finish_reason', 'elapsed_seconds', 'evidence_check'}
    require(type(metadata) is dict and base_keys <= set(metadata)
        <= base_keys | {'adapter_revision', 'candidate_format', 'realization_profile'}
        and metadata['evidence_check'] == 'BODY_UNREVIEWED_NOT_SEMANTIC_ADMISSION', 'piece_model_metadata_binding')
    options = {k: v for k, v in metadata.items() if k != 'evidence_check'}
    require(receive_piece_model_candidate(prepared, request_id=receipt.request_id,
        raw_output=receipt.raw_output, **options) == receipt, 'piece_model_receipt_binding')
    if receipt.status != 'CANDIDATE_UNREVIEWED':
        raise PieceSemanticUnsupported('piece_model_receipt_' + receipt.status.lower())
    blocks = tuple(_piece_model_body(receipt.raw_output, prepared=prepared,
        candidate_format=metadata.get('candidate_format'))['body_blocks'])
    require(len(blocks) == len(prepared.payload()['control']['block_partition']), 'piece_model_block_partition')
    return blocks


def piece_model_source_plan(request, *, realization_profile=None):
    from .piece_refined import PieceRefinedSourceSnapshot, PieceCorrectedSourceSnapshot, build_refined_meaning, _plans
    from .piece_deep_insight import PieceDeepInsightSourceSnapshot
    from .piece_source import build_piece_source_meaning
    from .piece_v1c import compile_piece_artifact_plan
    if type(request.source) in (PieceRefinedSourceSnapshot, PieceCorrectedSourceSnapshot, PieceDeepInsightSourceSnapshot):
        meaning = build_refined_meaning(request)
        return meaning, _plans(meaning)
    long_memo_span = _piece_model_long_memo_span(request.source, realization_profile)
    meaning = build_piece_source_meaning(request.source, expected_owner_id=request.expected_owner_id,
        expected_saved_input_id=request.expected_saved_input_id,
        expected_source_version=request.expected_source_version,
        original_memo_only=(long_memo_span is None and
            _piece_model_uses_memo_only(request.source, realization_profile)),
        select_long_memo=long_memo_span is not None)
    return meaning, compile_piece_artifact_plan(meaning)


def generate_piece_model(request, value):
    from piece_v2_contract import PieceContractError
    from .piece_v1c import PieceEngineOutcome, realize_piece_model_artifact
    try:
        blocks = validate_piece_model_input(request, value)
        profile = json.loads(value.receipt.metadata_json).get('realization_profile')
        meaning, plan = piece_model_source_plan(request, realization_profile=profile)
        artifact = realize_piece_model_artifact(meaning, plan, body_blocks=blocks,
            tier=request.tier, requested_format=request.requested_format,
            realization_profile=profile)
        return PieceEngineOutcome(EngineStatus.GENERATED, (), meaning, plan, artifact)
    except PieceSemanticUnsupported as exc:
        return PieceEngineOutcome(EngineStatus.UNAVAILABLE, (str(exc),))
    except PieceContractError as exc:
        return PieceEngineOutcome(EngineStatus.UNAVAILABLE, (exc.detail or 'piece_model_unassessed',))
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, UnicodeError, RecursionError, OverflowError):
        return PieceEngineOutcome(EngineStatus.REJECTED, ('piece_model_input_rejected',))


@dataclass(frozen=True, slots=True, repr=False)
class PieceSemanticClaimBindingV1:
    claim_ref: str
    node_ref: str
    source_binding_ref: str
    source_id: str
    field_path: str
    scalar_start: int
    scalar_end: int
    utf8_start: int
    utf8_end: int
    claim_json: str


@dataclass(frozen=True, slots=True, repr=False)
class PieceSemanticRelationBindingV1:
    relation_ref: str
    relation_type: str
    endpoint_claim_refs: tuple[str, str]
    evidence_json: str


@dataclass(frozen=True, slots=True, repr=False)
class PieceSourceSelectionV1:
    selection_field: str
    selection_index: int
    label: str
    strength: str
    source_commitment: str
    alias_refs: tuple[str, ...]
    text_binding_refs: tuple[str, ...] = ()
    coverage_state: str = 'SOURCE_SELECTION_RETAINED_NOT_TEXTUALIZED'


@dataclass(frozen=True, slots=True, repr=False)
class PieceSemanticSnapshotV1:
    request_ref: str
    source_snapshot: object
    source_commitment: str
    candidate_packet: str
    claim_bindings: tuple[PieceSemanticClaimBindingV1, ...]
    relation_bindings: tuple[PieceSemanticRelationBindingV1, ...]
    source_selections: tuple[PieceSourceSelectionV1, ...]
    snapshot_ref: str
    schema_version: str = SCHEMA
    semantic_profile: str = PROFILE
    admission_version: int = 1
    adapter_version: int = 1


@dataclass(frozen=True, slots=True, repr=False)
class PieceSemanticDutyBindingV1:
    duty_ref: str
    claim_refs: tuple[str, ...]
    node_refs: tuple[str, ...]
    source_binding_refs: tuple[str, ...]
    required_scope_refs: tuple[str, ...]
    operation: str = 'KEEP_COMPLETE_SOURCE_CONTEXT'


@dataclass(frozen=True, slots=True, repr=False)
class PieceSemanticPlanV1:
    snapshot_ref: str
    source_commitment: str
    graph_id: str
    duties: tuple[PieceSemanticDutyBindingV1, ...]
    block_node_ids: tuple[tuple[str, ...], ...]
    selection_duties: tuple[str, ...]
    eligible_formats: tuple[str, ...]
    intent: str = 'USER_OWNED_COCOLON_SHAPED'
    schema_version: str = PLAN_SCHEMA
    semantic_profile: str = PROFILE

    @property
    def plan_ref(self):
        return 'piece-plan:' + digest(asdict(self))


@dataclass(frozen=True, slots=True, repr=False)
class PieceSemanticRealizationV1:
    claim_ref: str
    duty_ref: str
    node_refs: tuple[str, ...]
    source_binding_refs: tuple[str, ...]
    block_index: int
    visible_scalar_start: int
    visible_scalar_end: int


@dataclass(frozen=True, slots=True, repr=False)
class PieceSemanticArtifactV1:
    snapshot_ref: str
    plan_ref: str
    source_commitment: str
    body_blocks: tuple[str, ...]
    piece_text: str
    piece_text_hash: str
    format_type: str
    eligible_formats: tuple[str, ...]
    claim_realizations: tuple[PieceSemanticRealizationV1, ...]
    retained_selection_refs: tuple[str, ...]
    schema_version: str = ARTIFACT_SCHEMA
    semantic_profile: str = PROFILE
    meaning_contract_version: str = MEANING_VERSION


@dataclass(frozen=True, slots=True, repr=False)
class PieceSemanticResultV1:
    decision: str
    reason_codes: tuple[str, ...]
    request_ref: str
    snapshot: PieceSemanticSnapshotV1 | None = None
    plan: PieceSemanticPlanV1 | None = None
    artifact: PieceSemanticArtifactV1 | None = None

    @property
    def status(self):
        return (EngineStatus.GENERATED if self.artifact is not None
                else EngineStatus.REJECTED if self.decision == 'REJECTED'
                else EngineStatus.UNAVAILABLE)


def _request(request):
    from .piece_v1c import PieceGenerationRequest
    from piece_v2_generation import PieceSourceSnapshot
    require(type(request) is PieceGenerationRequest
            and request.execution_mode == ExecutionMode.OFFLINE_CANDIDATE.value
            and request.core_id == 'piece' and request.product_job == 'EXPRESS_AND_SHARE'
            and type(request.request_id) is str and bool(request.request_id.strip()),
            'piece_semantic_offline_request_required')
    source = request.source
    require(type(source) is PieceSourceSnapshot
            and source.saved_input_id == request.expected_saved_input_id
            and source.source_version == request.expected_source_version,
            'piece_semantic_source_identity')
    return prepare_piece(source, expected_owner_id=request.expected_owner_id, tier=request.tier)


def _source_payload(source):
    row = asdict(source)
    row['saved_original_json'] = source.saved_original_json.decode('utf-8')
    return row


def _selections(original, commitment):
    from .source_kernel import CANONICAL_EMOTIONS
    tags, details = original['emotions'] or [], original['emotion_details'] or []
    labels = tuple(x for x in CANONICAL_EMOTIONS if x != '自己理解')
    require(all(type(x) is str and x in labels for x in tags), 'piece_selection_invalid')
    require(len(tags) == len(set(tags)), 'piece_selection_duplicate')
    detail_labels = []
    for d in details:
        require(type(d) is dict and set(d) == {'type', 'strength'}
                and type(d['type']) is str and d['type'] in labels
                and type(d['strength']) is str
                and d['strength'] in ('weak', 'medium', 'strong'), 'piece_selection_invalid')
        detail_labels.append(d['type'])
    require(len(detail_labels) == len(set(detail_labels)), 'piece_selection_duplicate')
    require(not tags or not details or tags == detail_labels, 'piece_selection_alias_mismatch')
    result = []
    for i, label in enumerate(tags or detail_labels):
        refs = tuple(([f'emotions:{i}'] if tags else []) +
                     ([f'emotion_details:{i}'] if details else []))
        field = 'emotion_details' if details else 'emotions'
        strength = details[i]['strength'] if details else ''
        result.append(PieceSourceSelectionV1(field, i, label, strength, commitment, refs))
    return tuple(result)


# Closed P01 constructions; these inspect source scopes, never produce prose.
# IDs, dates, categories, source role/stage and selected feelings are not lexemes.
_MEMO = re.compile(
    r'(?P<joy>(?P<report>助かったと言ってもらえて)(?:うれしかった|嬉しかった)。)'
    r'(?P<second>でも(?P<work>自分の仕事が残って)、(?P<late>帰るのが遅くなった。))'
    r'(?P<negative>手伝ったことを後悔している(?P<negation>わけではない)。)'
    r'(?P<next>次も引き受けるかは、(?P<margin>そのときの余裕)で決めたい。)')
_ACTION = re.compile(r'頼まれて(?:同僚|先輩|後輩)の発表資料を一緒に直した。')


def _family(original):
    memo, action = original['memo'], original['memo_action']
    m = _MEMO.fullmatch(memo or '')
    if m is None or _ACTION.fullmatch(action or '') is None:
        raise PieceSemanticUnsupported('piece_semantic_family_not_supported')
    # field, scalar span, semantic role; two claims share the second sentence.
    rows = [('memo', m.span('joy'), 'joy'), ('memo', m.span('work'), 'work'),
            ('memo', m.span('late'), 'late'), ('memo', m.span('negative'), 'negative'),
            ('memo', m.span('next'), 'next'), ('memo_action', (0, len(action)), 'help')]
    return m, rows


def _packet_bindings(original, packet, source_id, commitment):
    m, roles = _family(original)
    c = packet['candidate']; evidence = packet['evidence']
    require(type(c) is dict and set(c) == {'schema_version', 'core', 'claims',
        'relations', 'unknowns', 'conflicts', 'updates'}, 'piece_candidate_closed_shape')
    require(c['schema_version'] == 'cocolon.cmee.semantic_mapping_proposal.v1'
            and c['core'] == 'piece', 'piece_candidate_profile')
    if c['unknowns'] != [] or c['conflicts'] != [] or c['updates'] != []:
        raise PieceSemanticUnsupported('piece_semantic_extra_responsibilities')
    require(type(c['claims']) is list and len(c['claims']) == 6
            and type(c['relations']) is list and len(c['relations']) == 2,
            'piece_candidate_complete_coverage')
    require(all(type(x) is dict and type(x.get('claim_id')) is str
                and bool(x['claim_id'].strip()) for x in c['claims']), 'piece_claim_id')
    ids = [x['claim_id'] for x in c['claims']]
    require(len(set(ids)) == 6, 'piece_claim_duplicate')
    used = set()

    def ev(indexes, field, span):
        require(type(indexes) is list and len(indexes) == 1
                and type(indexes[0]) is int and 0 <= indexes[0] < len(evidence),
                'piece_evidence_reference')
        idx = indexes[0]; row = evidence[idx]; text = original[field]
        a, b = span
        require(type(row) is dict and set(row) == {'source_id','field_path','start','end','quote'}
                and type(row['start']) is int and type(row['end']) is int
                and row == dict(source_id=source_id,field_path=field,start=a,end=b,quote=text[a:b]),
                'piece_evidence_scope')
        used.add(idx)
        return indexes

    kinds = ('STATE','RESULT_STATE','RESULT_STATE','SCOPED_EVALUATION','CONDITIONAL_INTENTION','ACTION')
    predicates = (original['memo'][len(m['report']):m.end('joy')-1], '残って',
                  '遅くなった','後悔しているわけではない','決めたい','直した')
    times = ('WRITTEN_PAST_UNRESOLVED_OCCASION',)*3 + (
        'WRITTEN_CURRENT_EVALUATION','WRITTEN_FUTURE_RELATIVE','WRITTEN_PAST_UNRESOLVED_OCCASION')
    bindings = []
    for i, ((field, span, role), claim) in enumerate(zip(roles,c['claims'],strict=True)):
        ref = ids[i]; main = ev(claim.get('evidence_indexes'),field,span)
        subject = {'binding':'OMITTED','source_entity':None,'evidence_indexes':[]}
        args = []; qualifiers = []
        if role == 'work':
            subject = {'binding':'EXPLICIT','source_entity':'自分の仕事',
                       'evidence_indexes':ev(claim.get('subject',{}).get('evidence_indexes'),field,(span[0],span[0]+5))}
            supplied = claim.get('predicate',{}).get('arguments',[])
            require(type(supplied) is list and len(supplied) == 1)
            args = [dict(role='WRITTEN_が',text='自分の仕事',claim_ref=None,
                         evidence_indexes=ev(supplied[0].get('evidence_indexes'),field,(span[0],span[0]+6)))]
        if role in ('negative','next'):
            supplied = claim.get('predicate',{}).get('arguments',[])
            require(type(supplied) is list and len(supplied) == 1)
            asp = (span[0],span[0]+7) if role == 'negative' else (m.start('margin'),m.end('margin')+1)
            args = [dict(role='WRITTEN_を' if role=='negative' else 'WRITTEN_で',
                         text='手伝ったこと' if role=='negative' else m['margin'],claim_ref=None,
                         evidence_indexes=ev(supplied[0].get('evidence_indexes'),field,asp))]
        if role in ('joy','negative'):
            supplied = claim.get('qualifiers',[])
            require(type(supplied) is list and len(supplied) == 1)
            qspan = m.span('report') if role=='joy' else m.span('negation')
            qualifiers = [dict(kind='REPORTED_SPEECH_SCOPE' if role=='joy' else 'NEGATION_SCOPE',
                text=original[field][slice(*qspan)],scope_refs=[ref],
                evidence_indexes=ev(supplied[0].get('evidence_indexes'),field,qspan))]
        tspan = (m.start('next'),m.start('next')+1) if role=='next' else span
        expected = dict(claim_id=ref,kind=kinds[i],text=original[field][slice(*span)],subject=subject,
            predicate=dict(surface=predicates[i],arguments=args),
            polarity=dict(value='SCOPED_NEGATION' if role=='negative' else 'AFFIRMED',
                          scope_refs=[ref],evidence_indexes=ev(claim.get('polarity',{}).get('evidence_indexes'),field,span)),
            modality=dict(value='WISH_OR_INTENTION_NOT_ACTION' if role=='next' else 'ASSERTED_AS_WRITTEN',
                          evidence_indexes=ev(claim.get('modality',{}).get('evidence_indexes'),field,span)),
            about_time=dict(kind=times[i],expression='次' if role=='next' else None,
                anchor_source_id=source_id if role=='next' else None,
                evidence_indexes=ev(claim.get('about_time',{}).get('evidence_indexes'),field,tspan)),
            qualifiers=qualifiers,evidence_indexes=main)
        require(claim == expected,'piece_candidate_semantic_scope')
        nspan = m.span('second') if role in ('work','late') else span
        node = f'{field}:{nspan[0]}:{nspan[1]}'
        binding_ref='piece-binding:'+digest([commitment,field,*span])
        bindings.append(PieceSemanticClaimBindingV1(ref,node,binding_ref,source_id,field,
            *span,len(original[field][:span[0]].encode()),len(original[field][:span[1]].encode()),canonical(claim)))
    relations=[]
    for i, supplied in enumerate(c['relations']):
        require(type(supplied) is dict and type(supplied.get('relation_id')) is str
                and supplied['relation_id'].strip(), 'piece_relation_id')
        ref=supplied['relation_id']; rtype=('SOURCE_WRITTEN_CONCESSION',
                'WRITTEN_TE_LINK_CAUSALITY_UNRESOLVED')[i]
        start=m.start('second') if i==0 else m.start('work'); end=m.end('second')
        indexes=ev(supplied.get('evidence_indexes'),'memo',(start,end))
        left,right=(ids[0],ids[1]) if i==0 else (ids[1],ids[2])
        require(supplied==dict(relation_id=ref,type=rtype,from_claim_id=left,to_claim_id=right,
            polarity='AFFIRMED',scope_refs=[ref],qualifiers=[],evidence_indexes=indexes),
            'piece_candidate_relation_scope')
        relations.append(PieceSemanticRelationBindingV1(ref,rtype,(left,right),canonical(evidence[indexes[0]])))
    require(len({r.relation_ref for r in relations})==2
            and not set(ids)&{r.relation_ref for r in relations},'piece_relation_duplicate')
    require(used==set(range(len(evidence))),'piece_unused_evidence')
    return tuple(bindings),tuple(relations)


def _snapshot_payload(snapshot):
    row=asdict(snapshot); row['source_snapshot']=_source_payload(snapshot.source_snapshot)
    return row


def _derive_snapshot(request, packet):
    prepared=_request(request); material=prepared.payload(); original=material['sources'][0]['original']
    commitment=material['sources'][0]['source_commitment']
    require(type(packet) is dict and set(packet)=={'candidate','evidence'})
    claims,relations=_packet_bindings(original,packet,request.source.saved_input_id,commitment)
    selections=_selections(original,commitment)
    snapshot=PieceSemanticSnapshotV1(prepared.request_id,request.source,commitment,canonical(packet),claims,relations,selections,'')
    row=_snapshot_payload(snapshot); row.pop('snapshot_ref')
    return replace(snapshot,snapshot_ref='piece-snapshot:'+digest(row))


def validate_piece_semantic_snapshot(request, snapshot):
    require(type(snapshot) is PieceSemanticSnapshotV1,'piece_snapshot_type')
    # Verification of immutable saved meaning, not a new candidate acquisition/adoption.
    require(canonical(_snapshot_payload(snapshot)) == canonical(_snapshot_payload(
        _derive_snapshot(request,_candidate(snapshot.candidate_packet)))),
            'piece_snapshot_source_or_meaning_changed')
    return snapshot


def source_nodes(snapshot):
    """Source-owned full sentences; no prose transformations or plan decisions."""
    original=json.loads(snapshot.source_snapshot.saved_original_json)
    m,_=_family(original)
    spans=[('memo',m.span('joy')),('memo',m.span('second')),('memo',m.span('negative')),
           ('memo',m.span('next')),('memo_action',(0,len(original['memo_action'])))]
    return tuple((f'{f}:{a}:{b}',f,a,b,original[f][a:b]) for f,(a,b) in spans)


def validate_snapshot_self(snapshot):
    from .piece_v1c import PieceGenerationRequest
    source=snapshot.source_snapshot
    # Full request binding (including owner) is checked again at Engine/reload.
    for tier in ('free','plus','premium'):
        request=PieceGenerationRequest('verify-saved-piece',source,source.owner_id,
            source.saved_input_id,source.source_version,tier=tier)
        if _request(request).request_id==snapshot.request_ref:
            return validate_piece_semantic_snapshot(request,snapshot)
    raise PieceSemanticError('piece_snapshot_request_binding')


def admit_piece_semantic_snapshot(request, semantic_input):
    prepared=_request(request)
    require(type(semantic_input) is PieceSemanticInputV1
            and semantic_input.semantic_profile==PROFILE
            and type(semantic_input.prepared) is PreparedRequest
            and semantic_input.prepared==prepared,'piece_semantic_input_binding')
    receipt=semantic_input.receipt
    require(type(receipt) is CandidateReceipt,'piece_receipt_type')
    metadata=json.loads(receipt.metadata_json)
    require(set(metadata)=={'provider','model','revision','usage','finish_reason','elapsed_seconds','evidence_check'})
    checked=receive_candidate(prepared,request_id=receipt.request_id,raw_output=receipt.raw_output,
        **{k:v for k,v in metadata.items() if k!='evidence_check'})
    require(receipt==checked,'piece_receipt_forged')
    if receipt.status!='CANDIDATE_UNREVIEWED':
        decision='HOLD' if receipt.status in ('TIMEOUT','TOKEN_LIMIT','EMPTY','PROVIDER_ERROR','UNKNOWN_FINISH') else 'REJECTED'
        return PieceSemanticResultV1(decision,('piece_receipt_'+receipt.status.lower(),),prepared.request_id)
    snapshot=_derive_snapshot(request,_candidate(receipt.candidate_json))
    return PieceSemanticResultV1('ADOPTED_PROVISIONAL',(),prepared.request_id,snapshot)


def generate_piece_semantic(request, semantic_input):
    if type(semantic_input) is PieceModelInputV1:
        return generate_piece_model(request, semantic_input)
    request_ref = ''
    result = None
    try:
        request_ref = _request(request).request_id
        result=admit_piece_semantic_snapshot(request,semantic_input)
        if result.snapshot is None:
            return result
        return resume_piece_semantic(request,serialize_piece_semantic_state(request,result.snapshot))
    except PieceSemanticUnsupported as exc:
        return PieceSemanticResultV1('UNSUPPORTED',(str(exc),),request_ref)
    except (ValueError,TypeError,KeyError,AttributeError,IndexError,UnicodeError,RecursionError,OverflowError):
        if result is not None and result.snapshot is not None:
            # A body failure cannot turn an adopted immutable meaning into
            # a rejection or erase it. The caller can save this snapshot and
            # explicitly resume; no body is attached to the failed attempt.
            return replace(result,reason_codes=('piece_semantic_body_unavailable',))
        return PieceSemanticResultV1('REJECTED',('piece_semantic_input_rejected',),request_ref)


def serialize_piece_semantic_state(request,snapshot,plan=None,artifact=None):
    validate_piece_semantic_snapshot(request,snapshot)
    require(artifact is None or plan is not None,'piece_artifact_without_plan')
    if plan is not None:
        from piece_v2_content_policy import validate_piece_semantic_preservation
        validate_piece_semantic_preservation(snapshot,plan,artifact,tier=request.tier,
                                            requested_format=request.requested_format)
    return canonical(dict(schema_version=STATE_SCHEMA,request_binding=dict(
        request_id=request.request_id,owner_id=request.expected_owner_id,
        saved_input_id=request.expected_saved_input_id,source_version=request.expected_source_version,
        tier=request.tier,requested_format=request.requested_format),snapshot=_snapshot_payload(snapshot),
        plan=asdict(plan) if plan is not None else None,
        artifact=asdict(artifact) if artifact is not None else None))


def _row(cls,row,**converted):
    require(type(row) is dict and set(row)=={f.name for f in fields(cls)},'piece_saved_closed_shape')
    return cls(**(row|converted))


def load_piece_semantic_state(request,raw):
    require(type(raw) is str,'piece_saved_state_type')
    row=json.loads(raw,object_pairs_hook=_unique_object,parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    require(type(row) is dict and set(row)=={'schema_version','request_binding','snapshot','plan','artifact'}
            and row['schema_version']==STATE_SCHEMA,'piece_saved_schema')
    expected=dict(request_id=request.request_id,owner_id=request.expected_owner_id,
        saved_input_id=request.expected_saved_input_id,source_version=request.expected_source_version,
        tier=request.tier,requested_format=request.requested_format)
    require(row['request_binding']==expected,'piece_saved_request_binding')
    stored=row['snapshot']; require(type(stored) is dict and type(stored.get('candidate_packet')) is str)
    snapshot=_derive_snapshot(request,_candidate(stored['candidate_packet']))
    require(canonical(stored)==canonical(_snapshot_payload(snapshot)),'piece_saved_snapshot_binding')
    p=row['plan'];a=row['artifact']; plan=artifact=None
    if p is not None:
        plan=_row(PieceSemanticPlanV1,p,duties=tuple(_row(PieceSemanticDutyBindingV1,d,
            **{k:tuple(d[k]) for k in ('claim_refs','node_refs','source_binding_refs','required_scope_refs')}) for d in p['duties']),
            block_node_ids=tuple(tuple(b) for b in p['block_node_ids']),
            selection_duties=tuple(p['selection_duties']),eligible_formats=tuple(p['eligible_formats']))
    if a is not None:
        artifact=_row(PieceSemanticArtifactV1,a,body_blocks=tuple(a['body_blocks']),
            eligible_formats=tuple(a['eligible_formats']),retained_selection_refs=tuple(a['retained_selection_refs']),
            claim_realizations=tuple(_row(PieceSemanticRealizationV1,r,node_refs=tuple(r['node_refs']),
                source_binding_refs=tuple(r['source_binding_refs'])) for r in a['claim_realizations']))
    # Canonical roundtrip rejects bool-as-int and shape coercions as well as hashes.
    require(serialize_piece_semantic_state(request,snapshot,plan,artifact)==canonical(row),
            'piece_saved_state_binding')
    return snapshot,plan,artifact


def resume_piece_semantic(request,raw):
    from .piece_v1c import compile_piece_artifact_plan,realize_piece_artifact
    from piece_v2_content_policy import validate_piece_semantic_preservation
    snapshot,plan,artifact=load_piece_semantic_state(request,raw)
    if plan is None:
        plan=compile_piece_artifact_plan(snapshot)
    if artifact is None:
        artifact=realize_piece_artifact(snapshot,plan,tier=request.tier,requested_format=request.requested_format)
    validate_piece_semantic_preservation(snapshot,plan,artifact,tier=request.tier,
                                        requested_format=request.requested_format)
    return PieceSemanticResultV1('ADOPTED_PROVISIONAL',('piece_semantic_generated_private',),
                                snapshot.request_ref,snapshot,plan,artifact)
