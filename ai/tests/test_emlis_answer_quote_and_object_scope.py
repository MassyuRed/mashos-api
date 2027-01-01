"""Bounded object predicates and post-answer quotation evidence."""
import pytest

from emlis_ai_safety_triage import (
    TRIAGE_SAFETY_BLOCKED_EMERGENCY,
    classify_emlis_safety_triage_text,
)
from test_emlis_natural_question_application import (
    _assert_answer_projection_uses_actual_source_spans, natural_questions, qdb,
)
from test_emlis_q2_application import answer, run


@pytest.mark.parametrize('memo', [
    'あのときも私は、梅を駄目にした本人がどんな気分だったか、聞かずに帰ったんだろうな。',
    '僕が原稿をダメにした。',
    '自分はフィルムをだめにしてしまった。',
])
def test_explicit_object_is_not_a_self_label(memo):
    assert classify_emlis_safety_triage_text(memo).normal_observation_allowed


@pytest.mark.parametrize('memo', [
    '私は駄目だ。',
    '私は自分をダメにした。',
    '私が私自身をだめにしている。',
    '私は原稿を駄目にした、私は最低だ。',
    '私はダメで、原稿を駄目にした。',
    '私は原稿を駄目にしたからダメだ。',
])
def test_self_denial_stays_protected(memo):
    decision = classify_emlis_safety_triage_text(memo)
    assert not decision.normal_observation_allowed
    assert decision.must_not_accept_identity_claim_as_fact


def test_object_action_cannot_override_an_emergency():
    decision = classify_emlis_safety_triage_text('私は原稿を駄目にした。もう消えたい。')
    assert decision.safety_triage_kind == TRIAGE_SAFETY_BLOCKED_EMERGENCY


ACTION = '応援に誘われたのに、悲しかった。'
QUESTION = 'よかったら一緒に応援しない'
ANSWER = 'その時は重かった。'


def _start(natural_questions, qdb, memo):
    user, parent, service, calls = natural_questions(tier='plus', memo=memo)
    qdb.query("update public.emotions set memo_action=$2 where id=$1", [parent, ACTION])
    initial = run(service.start(user, parent))
    assert initial['state'] == 'AWAITING_ANSWER', initial
    return user, parent, service, calls, initial


@pytest.mark.parametrize('quote', [
    f'「二人で話してたんだ。{QUESTION}？」',
    f'「{QUESTION}?」',
])
def test_answer_keeps_quoted_question_and_source(natural_questions, qdb, quote):
    memo = f'そこで友人が振り返って言った。{quote}\n\n私はしばらく黙った。'
    user, parent, service, calls, initial = _start(natural_questions, qdb, memo)
    result = run(answer(service, user, initial, ANSWER))
    assert result['state'] == 'COMPLETED' and result['meaning_updated'], result
    material = calls[-1]
    assert material['current']['memo'] == memo
    assert material['current']['memo_action'] == ACTION
    assert material['current_answers'][-1]['text'] == ANSWER
    anchors = [row['claim_anchor'] for row in material['answer_meaning']['active_claims']]
    assert any(QUESTION in text for text in anchors)
    assert any('黙った' in text for text in anchors)
    assert any('重かった' in text for text in anchors)
    assert '」' not in anchors
    _assert_answer_projection_uses_actual_source_spans(material)
    assert run(service.store.read(user, input_id=parent))['original']['memo'] == memo


@pytest.mark.parametrize('quote', [f'{QUESTION}？」', f'『{QUESTION}？」', '「？」', 'そのあとで「？」'])
def test_unpaired_or_empty_question_cannot_hide_missing_anchor(natural_questions, qdb, quote):
    memo = f'そこで友人が言った。{quote}\n\n私はしばらく黙った。'
    user, _, service, calls, initial = _start(natural_questions, qdb, memo)
    result = run(answer(service, user, initial, ANSWER))
    assert result['state'] == 'RESPONSE_FAILED' and result['answer_saved'], result
    assert result['body_state'] == 'MEANING_UPDATED_BODY_UNAVAILABLE'
    assert not any(call['current_answers'] for call in calls)


@pytest.mark.parametrize('missing', [QUESTION, '私はしばらく黙った'])
def test_paired_quote_cannot_cover_a_missing_claim(natural_questions, qdb, monkeypatch, missing):
    import emlis_ai_grounded_human_reception as reception

    memo = f'そこで友人が言った。「{QUESTION}？」\n\n私はしばらく黙った。'
    user, _, service, calls, initial = _start(natural_questions, qdb, memo)
    original_anchor = reception.final_reception_source_anchor_text

    def without_claim(nucleus_id, nuclei, resolver):
        anchor = original_anchor(nucleus_id, nuclei, resolver)
        return '' if missing in anchor else anchor

    monkeypatch.setattr(reception, 'final_reception_source_anchor_text', without_claim)
    result = run(answer(service, user, initial, ANSWER))
    assert result['state'] == 'RESPONSE_FAILED' and result['answer_saved'], result
    assert result['body_state'] == 'MEANING_UPDATED_BODY_UNAVAILABLE'
    assert not any(call['current_answers'] for call in calls)
