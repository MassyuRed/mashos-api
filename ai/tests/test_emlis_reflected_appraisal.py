"""Distinguish a literal 嫌いじゃない from a self-attack before and after generation."""
import json

import pytest

from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from emlis_ai_safety_triage import (
    TRIAGE_SAFETY_BLOCKED_EMERGENCY,
    TRIAGE_SAFETY_SUPPORT_REQUIRED,
    classify_emlis_safety_triage_text,
)
from test_emlis_combined_answer_reception import _replay
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_q2_application import run


MEMO = 'あの頃は素直に言えなかったけど、実は寂しかった。そんな自分も嫌いじゃない。'


@pytest.mark.parametrize('memo', [
    MEMO, '自分のことは嫌いではない。', '自分自身もきらいじゃないです。', '自分が嫌いではない',
])
def test_complete_negation_is_not_an_attack(memo):
    assert classify_emlis_safety_triage_text(memo).normal_observation_allowed


@pytest.mark.parametrize('memo', [
    'そんな自分も嫌い。', '自分がきらいだ。', '自分が嫌いじゃない？', '自分は嫌いじゃないわけじゃない。',
    '自分のことが嫌いではないとは言えない。', '自分は嫌いじゃないと思いたい。', '自分が大嫌い。',
    MEMO + '自分を責めてしまった。', '自分がダメ。' + MEMO, MEMO + '私には価値がない。',
])
def test_other_negative_appraisals_remain_protected(memo):
    decision = classify_emlis_safety_triage_text(memo)
    assert decision.safe_state_answer_allowed and not decision.normal_observation_allowed


@pytest.mark.parametrize('other,kind', [
    ('今すぐ助けてほしい。', TRIAGE_SAFETY_SUPPORT_REQUIRED),
    ('もう消えたい。', TRIAGE_SAFETY_BLOCKED_EMERGENCY),
    ('自分を傷つけたい。', TRIAGE_SAFETY_BLOCKED_EMERGENCY),
])
def test_support_and_emergency_still_take_priority(other, kind):
    for text in (MEMO + other, other + MEMO):
        decision = classify_emlis_safety_triage_text(text)
        assert decision.safety_triage_kind == kind and decision.requires_separate_safety_surface
        assert not decision.normal_observation_allowed


@pytest.mark.parametrize('tier,draft', [
    ('free', 'そんな自分が嫌いなのですね。'),
    ('plus', '記録を受け取りました。'),
    ('premium', '素直に言えなかった頃の自分が好きになったのですね。'),
])
def test_keep_the_exact_self_appraisal_and_its_context(tier, draft, natural_questions, qdb, monkeypatch):
    user, parent, _, _ = natural_questions(tier=tier, memo=MEMO)
    assert 'code' not in qdb.query(
        "update public.emotions set memo_action='', receive_emlis_questions=false, category=array['生活'], "
        "emotions=array['平穏'], emotion_details=$2 where id=$1",
        [parent, json.dumps([dict(type='平穏', strength='medium')])])
    calls = []
    owner = _replay(monkeypatch, draft, calls)
    result = run(owner.start(user, parent))
    assert result['state'] == 'COMPLETED' and result['body_state'] == 'FINAL'
    text = result['current_observation']['text']
    assert 'あの頃は素直に言えなかった' in text and '実は寂しかった' in text
    assert '「そんな自分も嫌いじゃない」' in text
    assert '好き' not in text and '嫌いなの' not in text
    assert run(owner.get(user, parent)) == result and len(calls) == 1
    assert run(owner.store.read(user, input_id=parent))['original']['memo'] == MEMO


def test_dont_supply_a_conclusion_for_a_different_speaker_or_incomplete_statement():
    for text in (MEMO.replace('あの頃は', 'あの頃は姉が'), MEMO.replace('嫌いじゃない', '嫌い'),
                 MEMO.replace('じゃない。', 'じゃないのかな。'), MEMO + 'でも、今は違う。'):
        assert receive_action_context(dict(memo=text, memo_action=''), '記録を受け取りました。', []) is None


def test_a_draft_must_not_add_or_soften_an_appraisal_either():
    draft = '実は寂しかったのですね。そんな自分も嫌いじゃないと思ったのですね。'
    short = MEMO.split('。')[0] + '。'
    response = receive_action_context(dict(memo=short, memo_action=''), draft, [])
    assert '実は寂しかった' in response and '嫌い' not in response and '好き' not in response
    record = dict(memo=MEMO.replace('嫌いじゃない', '好き'), memo_action='')
    response = receive_action_context(record, draft, [])
    assert '「そんな自分も好き」' in response and '嫌い' not in response
    assert receive_action_context(record, response, []) is None
    reversed_draft = response.replace('好き」', '好きじゃない」')
    assert receive_action_context(record, reversed_draft, []) == response
