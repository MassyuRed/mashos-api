"""Keep the subject of regret distinct and follow the writer's answer."""
import pytest

from cocolon_meaning_experience_engine.commitment_review import review_experience, review_rows
from test_emlis_combined_answer_reception import _replay, answer, run
from test_emlis_preparation_voice import _continue, _input
from test_emlis_preparation_voice import natural_questions as natural_questions  # noqa: PLC0414
from test_emlis_preparation_voice import qdb as qdb  # noqa: PLC0414

_EVENT = '同僚から休日の出勤を頼まれ、週末の予定を取りやめた'
_REGRET = '引き受けたことを後悔している'
_TIMING = '引き受けたことはよかった。予定を確認せずに返事をしたことを後悔している'


@pytest.mark.parametrize('tier,count', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('memo,opening,answers,initial,ending', [
    (_REGRET, '引き受けたことを後悔',
     ['家族との約束を守れなかったからです。', '家族との時間を大切にしたかったです。', '先に予定を確認したいです。'],
     'ご家族との約束', '大事にできる'),
    (_REGRET, '引き受けたことを後悔',
     ['休む時間がなくなったからです。', '少し休みたかったです。', '一度考えてから返事をしたいです。'],
     '休む時間', '休む時間も取れる'),
    (_TIMING, '返事をしたとき、週末の予定',
     ['そのときは予定のことを考えていませんでした。', '仕事だから引き受けるものだと思いました。', '次は予定を確認してから返事をしたいです。'],
     '考えていなかった', '仕事だから引き受けるもの'),
], ids=['promise', 'rest', 'timing'])
def test_regret_scope(natural_questions, qdb, monkeypatch, tier, count, memo, opening, answers, initial, ending):
    user, key = _input(natural_questions, qdb, tier, memo + '。', _EVENT + '。', ['仕事'], '悲しみ', 'medium')
    calls = []
    owner = _replay(monkeypatch, '忘れてしまったのですね。自分自身への約束。', calls)
    dto = run(owner.start(user, key))
    prompts = []
    for i in range(count):
        if i:
            dto = _continue(owner, user, dto)
        assert dto == run(owner.get(user, key)) and not dto['current_observation'] and not calls
        prompt = dto['pending_question']['text']
        assert prompt.endswith('？') and prompt not in prompts
        assert i or opening in prompt
        prompts.append(prompt)
        dto = run(answer(owner, user, dto, answers[i], f'answer-{i}'))
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == count and not dto['can_continue']
    body = dto['current_observation']['text']
    assert '悲し' in body and '後悔' in body and '忘れ' not in body
    assert (initial in body) == (count > 0)
    assert (ending in body) == (count == 3)
    if memo == _TIMING:
        assert '引き受けてよかった' in body and '引き受けたことを後悔' not in body
    if not count:
        assert body.count('。') <= 2


@pytest.mark.parametrize('memo,action', [
    ('友人は' + _REGRET, _EVENT), ('引き受けたことを後悔していない', _EVENT),
    (_REGRET, '同僚に頼まれて、取りやめるつもりだ'), (_REGRET, _EVENT + 'と聞いた'),
    (_TIMING, '友人からの誘いを断った'), (_REGRET, ''), (_REGRET, '仮に' + _EVENT),
])
def test_no_unearned_reason(memo, action):
    assert not review_experience(memo, action)


def test_a_report_or_retraction_does_not_confirm_an_answer():
    scene = review_experience(_REGRET, _EVENT)
    assert not review_rows(scene, ['本当は一緒に行きたかったと友人が言った。'])
    assert not review_rows(scene, ['家族との約束を忘れていたからではありません。'])
    assert not review_rows(scene, ['休む時間がなくなったからです。', '休みたくはありませんでした。'])


@pytest.mark.parametrize('memo,action,category,mood,degree,response,expected', [
    ('今日は少し安心した。', '', '仕事', '平穏', 'weak', '会議で自分の案が通りました。', '案が通'),
    ('今日は少し安心した。', '', '健康', '平穏', 'weak', '検査の結果を聞きました。', '検査の結果'),
    ('今日はなんだか不安。', '', '学習', '不安', 'medium', '明日の試験の結果が気になっています。', '明日の試験の結果'),
    ('今日はちょっと疲れた。', '', '仕事', '悲しみ', 'weak', '会議が続いて、休めなかったです。', '休めなかった'),
    ('ほっとした。', 'ずっと探していた鍵が見つかった。', '生活', '平穏', 'medium', '', '鍵が見つか'),
    ('少しほっとした。', '延期になっていた面談の日程が決まった。', '仕事', '平穏', 'weak', '', '面談の日程'),
])
@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_ask_only_for_missing_circumstances(natural_questions, qdb, monkeypatch, tier, memo, action, category,
                                            mood, degree, response, expected):
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], mood, degree)
    calls = []
    owner = _replay(monkeypatch, 'そのお気持ちをお伝えください。', calls)
    dto = run(owner.start(user, key))
    ask = tier != 'free' and bool(response)
    if ask:
        assert dto == run(owner.get(user, key)) and not dto['current_observation']
        assert {'仕事': 'お仕事', '健康': '健康', '学習': '勉強'}[category] in dto['pending_question']['text']
        dto = run(answer(owner, user, dto, response, 'answer'))
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == int(ask)
    body = dto['current_observation']['text']
    assert (expected in body) == bool(action or ask)
    assert 'お伝えください' not in body and '問題なかった' not in body
    if tier == 'free':
        assert body.count('。') <= 2


@pytest.mark.parametrize('words,mood,topic,answer,expected', [
    ('ようやく一息つけた。', '穏やか', '生活', '', '日々の暮らしの中で、ようやく一息つけた'),
    ('今日はちょっと疲れた。', '少し悲しい', '仕事', '', 'お仕事で、ちょっと疲れた'),
    ('今日はなんだか不安。', '不安', '学習', '明日の試験の結果が気になっています。', '明日の試験の結果'),
    ('今日は少し安心した。', '少し穏やか', '健康', '検査の結果を聞きました。', '検査の結果を聞いて'),
])
def test_unsolicited_question_does_not_replace_a_scoped_short_reply(words, mood, topic, answer, expected):
    import json
    from cocolon_meaning_experience_engine.observation_focus import _COMMON, receive_focus

    draft = 'ひと休みした後は、どんなことをしたいですか？'
    material = {'本人の言葉': words, '感じ方': mood, '場面': topic, '本人の回答': answer}
    messages = [{'content': _COMMON}, {'content': json.dumps(material)}]
    body = receive_focus(draft, messages)
    assert expected in body and '？' not in body and body.count('。') <= 2
    material['本人の言葉'] = '友人は「' + words + '」と言いました。'
    messages[1]['content'] = json.dumps(material)
    assert receive_focus(draft, messages) == draft
