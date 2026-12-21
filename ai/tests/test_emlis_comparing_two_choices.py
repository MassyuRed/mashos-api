"""Compare the writer's two occasions without borrowing reasons between them."""
import pytest

from cocolon_meaning_experience_engine import emlis_question as questions
from cocolon_meaning_experience_engine.natural_reply import _answered_weighing_response
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_q2_application import answer, run


CASES = [
    ('前回も今回も同僚から会議の進行を頼まれた。', '前回は引き受けた。今回は断った。', '仕事', '不安', 'medium',
     ('会議の進行', '前回は引き受けた', '断った'), ('締め切りが近かったからです。', '自分の仕事を優先したかったです。', '無理をしないことです。'),
     ('締め切りが近かった', 'ご自身の仕事を優先したかった', '無理をしないこと')),
    ('前回も今回も先輩からシフトの交代を頼まれた。', '前回は断った。今回は引き受けた。', '仕事', '喜び', 'weak',
     ('シフトの交代', '前回は断った', '引き受けた'), ('時間に余裕があったからです。', '先輩の力になりたかったです。', '自分の予定です。'),
     ('時間に余裕があった', '先輩の力になりたかった', 'ご自身の予定')),
    ('前回も今回も友人から食事に誘われた。', '前回は参加した。今回は断った。', '人間関係', '不安', 'strong',
     ('食事', '前回は参加した', '断った'), ('疲れていたからです。', 'ゆっくり休みたかったです。', '体調です。'),
     ('疲れていた', 'ゆっくり休みたかった', '体調')),
    ('前回は気分転換のために散歩した。', '今回は体力づくりのために散歩した。', '生活', '平穏', 'medium',
     ('散歩した', '前回は気分転換', '今回は体力づくり'), ('歩く時間を長くしました。', '少し疲れました。', '自分のペースです。'),
     ('歩く時間を長くした', '少し疲れた', 'ご自身のペース')),
    ('前回は勉強のために本を読んだ。', '今回は気分転換のために本を読んだ。', '趣味', '喜び', 'strong',
     ('本を読んだ', '前回は勉強', '今回は気分転換'), ('好きな小説を選びました。', '楽しかったです。', '一人の時間です。'),
     ('好きな小説を選んだ', '楽しかった', '一人の時間')),
    ('前回は体力づくりのために走った。', '今回はストレス解消のために走った。', '生活', '平穏', 'weak',
     ('走った', '前回は体力づくり', '今回はストレス解消'), ('いつもよりゆっくり走りました。', '気持ちが軽くなりました。', '無理をしないことです。'),
     ('いつもよりゆっくり走った', '気持ちが軽くなった', '無理をしないこと')),
]


def _continue(owner, user, dto, action='continue'):
    assert dto['can_continue'] and not dto['current_observation']
    return run(owner.action(user, dto['thread_id'], action=action, expected_revision=dto['revision'],
                            idempotency_key=f"step-{dto['revision']}"))


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('draft', ['前回と同じ理由で、今回も断ると決めたのですね。', 'なぜ同じことをしましたか？'])
@pytest.mark.parametrize('memo,action,category,emotion,strength,events,answers,facts', CASES)
def test_two_occasions_and_only_the_writers_shared_priority(tier, limit, draft, memo, action, category, emotion,
        strength, events, answers, facts, natural_questions, qdb, monkeypatch):
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], emotion, strength)
    calls = []
    owner = _replay(monkeypatch, draft, calls)
    dto = run(owner.start(user, key))
    for i, words in enumerate(answers[:limit]):
        _question_only(dto)
        assert dto == run(owner.get(user, key)) and not calls
        prompt = dto['pending_question']['text']
        assert prompt.count('？') == 1
        if i == 0:
            assert '今回' in prompt and events[0] in prompt
            assert ('理由' in prompt) == memo.startswith('前回も今回も')
        elif i == 1:
            assert ('どうしたい' if memo.startswith('前回も今回も') else 'どんな気持ち') in prompt
        else:
            assert 'どちらのときにも' in prompt
        dto = run(answer(owner, user, dto, words, f'answer-{i}'))
        assert dto['answer_assessment'] == 'RESOLVED' and dto['meaning_updated']
        if i + 1 < limit:
            dto = _continue(owner, user, dto)
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    assert [e['text'] for e in dto['timeline'] if e['kind'] == 'ANSWER'] == list(answers[:limit])
    text = dto['current_observation']['text']
    assert all(word in text for word in events)
    mood = {'不安': '不安', '喜び': 'うれしい', '平穏': '穏やか'}[emotion]
    assert {'strong': 'とても', 'weak': '少し', 'medium': ''}[strength] + mood in text
    assert all(word in text for word in facts[:limit]) and all(word not in text for word in facts[limit:])
    assert ('どちらのときにも' in text) == (limit == 3)
    assert not any(word in text for word in ('同じ理由', '今回も断る', '？'))
    if limit and memo.startswith('前回も今回も'):
        assert f'今回は{facts[0]}ので{events[2]}' in text


@pytest.mark.parametrize('ending', ['stop', 'skip', 'unknown', 'none'])
def test_commonality_is_not_required(ending, natural_questions, qdb, monkeypatch):
    memo, action, category, _, _, events, answers, facts = CASES[3]
    user, key = _input(natural_questions, qdb, 'premium', memo, action, [category])
    owner = _replay(monkeypatch, 'どちらも気分転換のためだったのですね。', [])
    dto = run(answer(owner, user, run(owner.start(user, key)), answers[0], 'one'))
    dto = run(answer(owner, user, _continue(owner, user, dto), answers[1], 'two'))
    dto = _continue(owner, user, dto, 'stop' if ending == 'stop' else 'continue')
    if ending == 'skip':
        dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
            expected_revision=dto['revision'], idempotency_key='skip'))
    elif ending != 'stop':
        dto = run(answer(owner, user, dto, '分かりません。' if ending == 'unknown' else '特にありません。', 'three'))
    assert dto['state'] == 'COMPLETED' and dto == run(owner.get(user, key))
    text = dto['current_observation']['text']
    assert all(word in text for word in events + facts[:2])
    assert all(word not in text for word in ('どちらのときにも', 'どちらも気分転換', '返事', facts[2]))
    if ending == 'none':
        assert '特にない' in text


@pytest.mark.parametrize('memo,action', [
    ('前回は気分転換のために走った。', '今回は健康のために歩いた。'),
    ('前回は体力づくりのために歩いた。', '今回は体力作りのために歩いた。'),
    ('前回は勉強のために本を読んだ。', '今回は小説を読もうか迷っている。'),
    ('前回も今回も母が友人から食事に誘われた。', '前回は参加した。今回は断った。'),
    ('前回も今回も友人から食事に誘われた。', '前回は参加した。今回は断れなかった。'),
    ('前回も今回も友人から食事に誘われた。', '前回は参加した。今回は疲れていたので断った。'),
    ('前回も今回も友人から食事に誘われた。', '前回は参加した。今回は断ったと聞いた。'),
    ('前回も今回も同僚から残業を頼まれた。', '前回は参加した。今回は断った。'),
])
def test_no_comparison_of_unrelated_actions_or_others(memo, action):
    assert not questions._compared_choices(memo.rstrip('。'), action.rstrip('。'))


def test_a_shared_value_requires_the_correct_prompt_and_an_affirmative_answer():
    memo, action, *_, answers, facts = CASES[3]
    scene = questions.pending_experience(memo, action)
    rows = [{'text': answer, 'ai_question_context': scene.prompt if i == 0 else questions.schedule_prompt(scene, answers[:i])[1]}
            for i, answer in enumerate(answers)]
    material = {'current': dict(memo=memo, memo_action=action), 'current_answers': rows}
    assert facts[2] in _answered_weighing_response(material)
    rows[2]['text'] = '自分のペースではありません。'
    assert not _answered_weighing_response(material)
    rows[2].update(text=answers[2], ai_question_context='今回だけ大切にしたことはありますか？')
    assert not _answered_weighing_response(material)
