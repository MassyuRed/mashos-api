"""A quoted question must never swallow or redefine the writer's limit."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine import natural_reply as nr
from test_emlis_diary_attention import _writer

_BOUND = "声だけなら大丈夫ですよ"
_OTHER = "「もう一度聞く？」"
_MEMO = f"収録の日に、{_BOUND}って二回も言ったよね。終了後に{_OTHER}って。まだ腹が立つ。"
_DRAFT = f"「{_BOUND}」と伝えたのに、{_OTHER}と誘われて驚いたんですね。"


def _case(memo=_MEMO, draft=_DRAFT):
    writer = _writer(memo, "私の姿が映った。")
    writer['records'][0]['metadata']['emotions'] = ['怒り']
    writer['records'][0]['metadata']['emotion_details'] = [{'type': '怒り', 'strength': 'strong'}]
    current = {"memo": memo, "memo_action": "私の姿が映った。", "emotions": ["怒り"]}
    request = nr.NaturalReplyInput("test", json.dumps({"current": current}),
                                   writer_material_json=json.dumps(writer), polite_observation=True)
    return nr.NaturalReply(draft, nr.QWEN_9B_NATURAL_ALIAS, "test"), request, writer


@pytest.mark.parametrize("limit", [_BOUND, "八時までならいいです"])
def test_keep_permission_limit_without_turning_others_words_into_a_new_question(limit):
    reply, request, writer = _case(_MEMO.replace(_BOUND, limit), _DRAFT.replace(_BOUND, limit))
    assert nr._has_unbound_question_marker(reply.text, writer)
    repaired = nr._receive_stated_limit(reply, request, writer)
    assert f"「{limit}」と二回も" in repaired
    assert all(word not in repaired for word in ("？", "誘われ", "驚い", _OTHER))
    assert nr.validate_reply(replace(reply, text=repaired), request, check_pre_question=True).text == repaired


@pytest.mark.parametrize("memo,draft", [
    (_MEMO.replace("言ったよね", "言ってない"), _DRAFT),
    (_MEMO.replace("収録の日に、", "姉が、"), _DRAFT),
    (_MEMO.replace("収録の日に、", "姉が"), _DRAFT),
    (_MEMO + "でも後で撤回した。", _DRAFT),
    (_MEMO, _DRAFT.replace("もう一度", "また")),
    (_MEMO, _DRAFT + "どうしますか？"),
    (_MEMO, _DRAFT.replace("だけ", "まで")),
    (_MEMO, _DRAFT.replace("？」", "？")),
])
def test_never_infer_a_boundary_or_allow_an_extra_question(memo, draft):
    assert nr._receive_stated_limit(*_case(memo, draft)) is None


@pytest.mark.parametrize("field", ["current_answers", "past_user_records", "interpretation_corrections",
                                   "user_frame_feedback", "watashi_map_reception"])
def test_recovery_cannot_override_other_sources(field):
    reply, request, writer = _case()
    material = json.loads(request.material_json)
    request = replace(request, material_json=json.dumps({**material, field: ["added context"]}))
    assert nr._receive_stated_limit(reply, request, writer) is None
