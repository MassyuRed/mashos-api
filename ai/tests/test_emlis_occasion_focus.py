"""Different occasions need different questions and different stopping points."""
import json
from types import SimpleNamespace

import pytest
from cocolon_meaning_experience_engine.observation_focus import (
    _COMMON, _OCCASION, focus_messages, receive_focus, receive_practice_and_choice,
)
from test_emlis_combined_answer_reception import _replay, answer, run
from test_emlis_preparation_voice import _continue, _input
from test_emlis_preparation_voice import natural_questions as natural_questions  # noqa: PLC0414
from test_emlis_preparation_voice import qdb as qdb  # noqa: PLC0414


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,category,mood,strength,phrase,response,detail', [
    ('今日はちょっとうれしかった。', '仕事', '喜び', 'weak', 'お仕事でどんなことがうれしかった',
     '自分の案を会議で使ってもらえました。', '会議'),
    ('今日はちょっとうれしかった。', '趣味', '喜び', 'weak', '趣味でどんなことがうれしかった',
     '初めて自分で縫った服を着ました。', '縫った服'),
    ('今日は悔しかった。', '学習', '怒り', 'medium', '勉強でどんなことが悔しかった',
     'あと一点で合格でした。', 'あと一点'),
    ('今日は悔しかった。', '趣味', '悲しみ', 'strong', '趣味でどんなことが悔しかった',
     'また同じところで間違えました。', '同じところ'),
    ('今日は楽しかった。', '趣味', '喜び', 'medium', '趣味でどんなことが楽しかった',
     '久しぶりに友人と陶芸をしました。', 'ご友人と陶芸'),
    ('今日はほっとした。', '仕事', '平穏', 'medium', 'お仕事でどんなことにほっと',
     '会議で自分の案が通りました。', '案が通'),
    ('やっとできた！', '趣味', '喜び', 'strong', '趣味でどんなことができた',
     '初めてマフラーを編みました。', 'マフラー'),
])
def test_one_answer_supplies_the_occasion(natural_questions, qdb, monkeypatch, tier,
                                          memo, category, mood, strength, phrase, response, detail):
    user, key = _input(natural_questions, qdb, tier, memo, '', [category], mood, strength)
    calls = []
    owner = _replay(monkeypatch, 'その強さを確かに受け止めました。', calls)
    dto = run(owner.start(user, key))
    if tier != 'free':
        assert not calls and not dto['current_observation']
        assert dto == run(owner.get(user, key)) and phrase in dto['pending_question']['text']
        dto = run(answer(owner, user, dto, response, 'first'))
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == int(tier != 'free')
    text = dto['current_observation']['text']
    assert (detail in text) == (tier != 'free') and 'その強さ' not in text
    if strength == 'weak':
        assert ('少し' in text or 'ちょっと' in text) and 'とても' not in text
    if tier == 'free':
        assert text.count('。') <= 2


@pytest.mark.parametrize('tier,count', [('free', 0), ('plus', 1), ('premium', 3)])
def test_previous_draft_is_not_completed_work(natural_questions, qdb, monkeypatch, tier, count):
    user, key = _input(natural_questions, qdb, tier, '企画書を仕上げたいのに、なかなか取りかかれない。',
                       '昨日書いた下書きを読み返した。', ['仕事'], '不安', 'strong')
    calls = []
    owner = _replay(monkeypatch, '企画書を仕上げられたんですね。', calls)
    dto = run(owner.start(user, key))
    responses = [('下書き', '締め切りが気になります。'), ('締め切り', '見出しを書きたいです。'),
                 ('見出し', '読みやすさです。')]
    for i, (token, response) in enumerate(responses[:count]):
        if i:
            dto = _continue(owner, user, dto)
        assert not calls and not dto['current_observation']
        assert token in dto['pending_question']['text']
        dto = run(answer(owner, user, dto, response, f'answer-{i}'))
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == count
    text = dto['current_observation']['text']
    assert '昨日書いた下書き' in text and '仕上げられた' not in text
    assert ('締め切り' in text) == bool(count) and ('読みやすさ' in text) == (count == 3)


@pytest.mark.parametrize('memo', ['「悔しい」と友人が言った。', '楽しくなかった。', '弟がやっとできた。',
                                  'できたら楽しい。', '悔しいとは言っていない。'])
def test_other_speakers_and_conditions_do_not_become_self_reports(memo):
    assert not _OCCASION.fullmatch(memo)


@pytest.mark.parametrize('field', ['past_user_records', 'interpretation_corrections', 'prior_answers', 'user_frame_feedback'])
def test_scoped_focus_cannot_replace_other_material(field):
    data = {'current': {'memo': '今日は悔しかった。', 'emotions': ['悲しみ'],
                        'emotion_details': [{'type': '悲しみ', 'strength': 'strong'}]}, field: ['present']}
    messages = [{'content': 'original'}]
    assert focus_messages(messages, SimpleNamespace(material_json=json.dumps(data))) is messages


def test_keep_good_model_language():
    data = {'本人の言葉': 'ようやく最後まで弾けた！', '出来事・行動': '何度も止まっていたところを弾き直した。',
            '感じ方': 'とてもうれしい'}
    messages = [{'content': _COMMON}, {'content': json.dumps(data)}]
    reply = 'いつも止まっていたところから最後まで弾けたんですね。Emlisもとてもうれしいです。'
    assert receive_focus(reply, messages) == reply


@pytest.mark.parametrize('actor,target,expected', [('私', '手回し時計', True), ('姉', '手回し時計', False),
                                                     ('私', '置き時計', False)])
def test_practice_and_purchase_have_no_known_order(actor, target, expected):
    current = dict(memo='修理教室で手回し時計を直す練習をしました。少しほっとしました。',
                   memo_action=f'交換部品が店頭受取の対象だったので、{actor}は{target}を買った。', emotions=['平穏'])
    result = receive_practice_and_choice(current, '部品を買い、その結果として修理をしたのですね。')
    assert bool(result) == expected
    if result:
        assert 'その結果' not in result and '手回し時計を買った' in result and '少しほっと' in result


@pytest.mark.parametrize('answer_text,expected', [
    ('家族と一緒に散歩をした。', 'ご家族と一緒に散歩'),
    ('初めてキャンプをしました。', '初めてキャンプ'),
    ('姉が友人と食事をしました。', None),
    ('料理をしませんでした。', None),
    ('友達と「料理をした」と話しました。', None),
])
def test_do_not_put_unwritten_relief_into_the_response(answer_text, expected):
    from cocolon_meaning_experience_engine.observation_focus import _answered_focus

    response = _answered_focus(answer_text, '今日は楽しかった。', '喜び', '')
    if expected:
        assert expected in response and '楽しかった' in response and '安堵' not in response
    else:
        assert response is None
