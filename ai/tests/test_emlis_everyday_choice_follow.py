"""A preparatory action never answers the question of what the writer will choose."""
import pytest

from cocolon_meaning_experience_engine import emlis_question as questions
from cocolon_meaning_experience_engine.natural_reply import _answered_weighing_response
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_q2_application import answer, run


CASES = [
    ('休日に出かけるか家で休むか迷う。', '', '生活', 'weak', '休日に出かけるか、家で休むか',
     ('体力。', '気分転換したいです。', '無理をしないこと。'), ('体力', '気分転換したい', '無理をしないこと')),
    ('明日は外出するか休むか悩んでいる。', '天気予報を見た。', '生活', 'strong', '明日は外出するか、休むか',
     ('天気が心配です。', '散歩したいです。', '体調を優先したいです。'), ('天気', '散歩したい', '体調を優先したい')),
    ('新しいバッグを買うかどうか迷ってる。', '', '生活', 'medium', '新しいバッグを買うかどうか',
     ('予算。', '通勤に使いたいです。', '使いやすさです。'), ('予算', '通勤に使いたい', '使いやすさ')),
    ('靴を買うか迷っています。', '値段を調べた。', '生活', 'weak', '靴を買うかどうか',
     ('値段。', '毎日履きたいです。', '履き心地です。'), ('値段', '毎日履きたい', '履き心地')),
    ('今返事するか明日にするか迷う。', '', '人間関係', 'strong', '今返事をするか、明日にするか',
     ('時間が気になります。', '早く返事をしたいです。', '相手の都合です。'), ('時間', '早く返事をしたい', '相手の都合')),
    ('今返信するか明日にするか悩んでる。', 'メールを読み返した。', '仕事', 'medium', '今返信をするか、明日にするか',
     ('返事の内容です。', '落ち着いて考えたいです。', '正確に伝えることです。'),
     ('返事の内容', '落ち着いて考えたい', '正確に伝えること')),
]


def _continue(owner, user, dto, action='continue'):
    assert dto['can_continue'] and not dto['current_observation']
    return run(owner.action(user, dto['thread_id'], action=action, expected_revision=dto['revision'],
                            idempotency_key=f"step-{dto['revision']}"))


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('draft', ['参加すると決めて買ったのですね。もう返事も済んだのですね。', 'どちらに決めましたか？'])
@pytest.mark.parametrize('memo,action,category,strength,choice,answers,facts', CASES)
def test_preparation_and_wishes_are_not_completed_decisions(tier, limit, draft, memo, action, category, strength,
        choice, answers, facts, natural_questions, qdb, monkeypatch):
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], '不安', strength)
    calls = []
    owner = _replay(monkeypatch, draft, calls)
    dto = run(owner.start(user, key))
    for i, words in enumerate(answers[:limit]):
        _question_only(dto)
        assert dto == run(owner.get(user, key)) and not calls
        prompt = dto['pending_question']['text']
        assert (choice, facts[0], facts[1])[i] in prompt and prompt.count('？') == 1
        if i == 2:
            assert '何を大切に' in prompt
        dto = run(answer(owner, user, dto, words, f'answer-{i}'))
        if i + 1 < limit:
            dto = _continue(owner, user, dto)
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    assert [e['text'] for e in dto['timeline'] if e['kind'] == 'ANSWER'] == list(answers[:limit])
    text = dto['current_observation']['text']
    assert choice in text and action.rstrip('。') in text
    assert {'strong': 'とても', 'weak': '少し', 'medium': ''}[strength] + '不安' in text
    assert all(word in text for word in facts[:limit])
    assert all(word not in text for word in facts[1:] if limit < 3)
    assert not any(word in text for word in ('買った', '決めた', '済んだ', '出かけた', '返信した', '？'))


@pytest.mark.parametrize('ending', ['stop', 'skip', 'unknown'])
def test_stop_keeps_a_known_concern(ending, natural_questions, qdb, monkeypatch):
    memo, action, category, _, choice, answers, facts = CASES[2]
    user, key = _input(natural_questions, qdb, 'premium', memo, action, [category])
    owner = _replay(monkeypatch, 'もうバッグを買ったのですね。', [])
    dto = run(answer(owner, user, run(owner.start(user, key)), answers[0], 'first'))
    dto = _continue(owner, user, dto, 'stop' if ending == 'stop' else 'continue')
    if ending == 'skip':
        dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
            expected_revision=dto['revision'], idempotency_key='skip'))
    elif ending == 'unknown':
        dto = run(answer(owner, user, dto, '分かりません。', 'second'))
    assert dto['state'] == 'COMPLETED' and dto == run(owner.get(user, key))
    text = dto['current_observation']['text']
    assert choice in text and facts[0] in text and '買った' not in text and '返事' not in text


def test_a_previously_issued_purchase_prompt_can_still_be_answered(natural_questions, qdb, monkeypatch):
    memo, action, category, _, _, answers, _ = CASES[2]
    user, key = _input(natural_questions, qdb, 'plus', memo, action, [category])
    owner = _replay(monkeypatch, '予算のことが気にかかっているのですね。', [])
    with monkeypatch.context() as prior:
        prior.setattr(questions, '_everyday_choice', lambda *_: None)
        dto = run(owner.start(user, key))
        assert dto['pending_question']['text'] == '新しいバッグを買うかどうか、決めるうえで何が気になっていますか？'
    assert dto == run(owner.get(user, key))
    dto = run(answer(owner, user, dto, answers[0], 'first'))
    assert dto['state'] == 'COMPLETED' and dto == run(owner.get(user, key))


@pytest.mark.parametrize('memo,action', [
    ('友人は靴を買うか迷う。', ''), ('もし靴を買うか迷ったら相談する。', ''),
    ('今返事するか明日にするか迷う。', '返事をした。'), ('靴を買うか迷う。', '靴を買った。'),
    ('休日に出かけるか家で休むか迷う。', '妹が天気予報を見た。'), ('靴を買うか迷う。', 'メールを読んだ。'),
    ('休日に出かけるか家で休むか迷っていた。', ''), ('明日出かけるか休むか迷うのは体調が悪いから。', ''),
])
def test_no_assumption_about_others_or_decided_outcomes(memo, action):
    assert not questions.pending_experience(memo, action)


def test_missing_or_unrelated_answer_does_not_fill_another_slot():
    memo, action, *_ = CASES[2]
    scene = questions.pending_experience(memo, action)
    assert not questions.schedule_prompt(scene, ['友人は予算が心配です。'])
    assert not questions.schedule_prompt(scene, ['予算。', '早く返信したいです。'])
    assert not questions.schedule_prompt(scene, ['予算。', '毎日履きたいです。'])
    assert not questions.weighing_steps(scene, ['予算。', '通勤に使いたいです。', '履き心地です。'])
    assert not questions.schedule_prompt(scene, ['予算。', '通勤に使いたくないです。'])
    assert not questions.schedule_prompt(scene, ['予算。', '通勤に使いたいです。', '使いやすさ。'])
    material = {'current': {'memo': memo}, 'current_answers': [
        {'text': '予算。', 'ai_question_context': scene.prompt},
        {'text': '通勤に使いたいです。', 'ai_question_context': '返信はいつにしますか？'}]}
    assert not _answered_weighing_response(material)
