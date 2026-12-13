"""A feeling's topic and its strength are independent of nearby activities."""
import json

import pytest

from cocolon_meaning_experience_engine.observation_voice import different_joy_events, _receive_joy_event
from cocolon_meaning_experience_engine.natural_reply import _decision_follow
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import answer, run


def _joy(memo):
    return dict(memo=memo, emotions=['喜び'], emotion_details=[dict(type='喜び', strength='strong')])


@pytest.mark.parametrize('tier,related', [('free', False), ('plus', False), ('plus', True), ('premium', False)])
def test_distinct_joy_sources_do_not_turn_into_a_sequence(natural_questions, qdb, monkeypatch, tier, related):
    current = '一人で駅まで歩けたのがうれしい。'
    earlier = current if related else '薬局で欲しかった日焼け止めを買えたのがうれしい。'
    user, parent = _input(natural_questions, qdb, tier, current, '帰りにパンを買った。', ['生活'], '喜び')
    prior = insert_past(qdb, user, earlier)
    assert 'code' not in qdb.query('update public.emotions set category=$2, emotions=$3, emotion_details=$4 where id=$1',
        [prior, ['生活'], ['喜び'], json.dumps([dict(type='喜び', strength='weak')])])
    calls = []
    draft = ('一人で駅まで歩けたのがとてもうれしいのですね。Emlisもうれしいです。' if related else
             '一人で駅まで歩けて自信がついたのですね。帰りにパンを買ったのは自分へのご褒美ですね。')
    owner = _replay(monkeypatch, draft, calls)
    visible = True

    async def chart(user_id, before, *, current_record, source_id=None, **kwargs):
        assert user_id == user and current_record['id'] == parent and source_id in (None, prior)
        if visible:
            return dict(version='emlis.kokoro.comparison.v1', revision='e'*64, source_id=prior,
                        same_day=False, previous={'喜び': 'weak'}, current={'喜び': 'strong'})

    owner.kokoro_comparison_source = chart
    saved = run(owner.start(user, parent))
    text = saved['current_observation']['text']
    assert '一人で駅まで歩けた' in text and 'とてもうれしい' in text
    assert not any(term in text for term in ('自信', 'ご褒美', '薬局'))
    assert ('前日' in text) == related
    assert run(owner.get(user, parent)) == saved
    visible = False
    current_only = run(owner.get(user, parent))['current_observation']['text']
    assert '前日' not in current_only and '歩けた' in current_only and len(calls) == 1


def test_distinct_joy_requires_the_actual_bound_source_and_explicit_ownership():
    current = _joy('発表会でピアノを弾けたのがうれしかった。')
    previous = _joy('図書館で新刊を読めたのがうれしい。')
    row = dict(input_id='a', original=previous)
    assert different_joy_events(current, [row], dict(source_id='a'))
    assert not different_joy_events(current, [row], dict(source_id='b'))
    assert not different_joy_events(current, [dict(row, answers=[dict(text='違います。')])], dict(source_id='a'))
    for memo in ['姉はピアノを弾けたのがうれしい。', '「私が弾けたのがうれしい」と聞いた。', '発表会で弾けたらうれしい。']:
        assert _receive_joy_event(_joy(memo), [], '努力の成果なのですね。') is None
    received = _receive_joy_event(current, [row], '先日からの努力が報われたのですね。')
    assert '発表会でピアノを弾けた' in received and 'とてもうれしかった' in received


@pytest.mark.parametrize('tier,ending', [('plus', 'answer'), ('premium', 'stop'), ('premium', 'skip'), ('premium', 'answer')])
def test_current_feeling_is_not_the_reason_or_the_hypothetical_outcome(natural_questions, qdb, monkeypatch, tier, ending):
    if tier == 'plus':
        user, parent = _input(natural_questions, qdb, tier, '先輩に会議の司会を頼まれた。', '断った。', ['仕事'], '悲しみ')
        replies = ['子どもの発表会を見に行く予定があったからです。']
        expected = ['司会を断った', '発表会を見に行く予定があった', '深い悲しみ', 'Emlis']
    else:
        user, parent = _input(natural_questions, qdb, tier, '店長から売り場の当番を頼まれた。',
            'その場で引き受けた。', ['仕事'], '平穏', 'weak')
        replies = ['店長の力になりたかったからです。', '同僚なら先に予定を見てから決めます。', '先約があれば断ると思います。']
        expected = ['当番をその場で引き受けた', '店長の力になりたかった', '同僚なら', '少し穏やか', 'Emlis']
    calls = []
    owner = _replay(monkeypatch, '頼まれたこと自体がうれしかったのですね。', calls)
    dto = run(owner.start(user, parent))
    for n, words in enumerate(replies):
        if n:
            if n == 2 and ending == 'stop':
                dto = run(owner.action(user, dto['thread_id'], action='stop',
                    expected_revision=dto['revision'], idempotency_key='stop-second'))
                break
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                expected_revision=dto['revision'], idempotency_key=f'next-{n}'))
        assert dto['pending_question'] and not dto['current_observation'] and not calls
        if n == 2 and ending == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip',
                expected_revision=dto['revision'], question_id=dto['pending_question']['question_id'],
                idempotency_key='skip-third'))
            break
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
    assert dto['state'] == 'COMPLETED' and run(owner.get(user, parent)) == dto
    text = dto['current_observation']['text']
    assert all(term in text for term in expected) and 'うれしかった' not in text and len(calls) == 1
    assert ('先約' in text) == (tier == 'premium' and ending == 'answer')


def test_no_new_emotion_is_assigned_to_a_quoted_reason():
    assert _decision_follow(dict(emotions=['怒り']), '母が怒りを感じていた') == ''
    assert _decision_follow(dict(emotions=['自己理解']), '約束していた') == ''
    assert '腹立たしい' in _decision_follow(dict(emotions=['怒り']), '約束していた')


@pytest.mark.parametrize('draft', [
    '泳げたことが自信につながり、次の一歩を踏み出したのですね。',
    '今日は一人で泳げたのですね。帰りにジュースを買ったことがとてもうれしいのですね。',
])
def test_a_separate_purchase_is_neither_the_cause_nor_a_reward(draft):
    current = dict(_joy('一人で泳げたのがうれしい。'), memo_action='帰りにジュースを買った。')
    text = _receive_joy_event(current, [], draft)
    assert '一人で泳げた' in text and 'とてもうれしい' in text and 'ジュース' not in text and '自信' not in text
    assert _receive_joy_event(current, [], text) is None
    assert _receive_joy_event(dict(current, memo_action='うれしかったのでジュースを買った。'), [], draft) is None
    assert _receive_joy_event(dict(current, memo='一人で泳げたのでうれしかった。次は海で泳ぎたい。'), [], draft) is None
    related = dict(input_id='source', original=_joy('今朝一人で泳げたのがうれしい。'))
    assert not different_joy_events(current, [related], dict(source_id='source'))
