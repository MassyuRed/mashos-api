"""Bind whole short scenes and the author's actual response, with no inferred outcome."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose
from test_emlis_unsaid_questions import start


CASES = (
    ('友達からご飯に誘われた。', '今日は断った。', 'お友達からのご飯の誘いを今日は断ったのは、どうしてですか？',
     '今日はゆっくり休みたかったからです。', 'ゆっくり休みたかった'),
    ('仕事で失敗した。', '先輩に相談した。', '仕事で失敗したとき、先輩に相談したのはどうしてですか？',
     '自分では判断できないと思ったからです。', '自分では判断できない'),
    ('友人と言い合いになった。', '先に謝った。', 'ご友人と言い合いになったとき、先に謝ったのはどうしてですか？',
     '仲直りしたかったからです。', '仲直りしたかった'),
    ('後輩から仕事を手伝ってと言われた。', '手伝うことにした。',
     '後輩から仕事を手伝ってと言われたとき、手伝うことにしたのはどうしてですか？',
     '後輩の力になりたかったからです。', '後輩の力になりたかった'),
    ('子どもが泣いていた。', 'しばらく様子を見た。', '子どもが泣いていたとき、しばらく様子を見たのはどうしてですか？',
     '自分で落ち着くのを待ちたかったからです。', '待ちたかった'),
)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium', 'skip'])
@pytest.mark.parametrize('memo,action,question,words,meaning', CASES)
def test_paired_response_reopens(natural_questions, qdb, monkeypatch, tier, memo, action, question, words, meaning):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch,
                                     'premium' if tier == 'skip' else tier, memo, action)
    if tier != 'free':
        _question_only(dto)
        assert dto['pending_question']['text'] == question
        assert dto == run(owner.get(user, parent))
        if tier == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                                   question_id=dto['pending_question']['question_id'], idempotency_key='skip'))
        else:
            dto = run(answer(owner, user, dto, words, 'reason'))
            if tier == 'premium' and action == '先輩に相談した。':
                _awaiting_next(dto)
                dto = run(owner.action(user, dto['thread_id'], action='stop',
                                       expected_revision=dto['revision'], idempotency_key='stop'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == int(tier != 'free')
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert action[:-1] in text and (meaning in text) == (tier in ('plus', 'premium'))
    assert text.count('今日は') <= 1
    assert not any(word in text for word in ('仲直りできた', '解決した', '手伝った', '休めた', '落ち着いた', '責任感', '？'))


@pytest.mark.parametrize('memo,action,scene', [
    ('昨日、友人から食事に誘われた。', '今日は断った。', '昨日、ご友人から食事に誘われて、今日は断った'),
    ('友達からご飯に誘われたが、今日は断った。', '', 'お友達からのご飯の誘いを今日は断った'),
    ('会議でミスをしました。', '同僚に相談しました。', '会議でミスをしたとき、同僚に相談した'),
    ('妹とけんかをした。自分から謝った。', '', '妹さんとけんかをしたとき、自分から謝った'),
])
def test_preserve_the_two_events(memo, action, scene):
    thread, plan, question = choose(memo, action, tier='Q3_PREMIUM')
    assert question.prompt_private.startswith(scene)
    bind(thread, plan, question)


@pytest.mark.parametrize('memo,action', [
    ('友人と言い合いになった。', '先に謝れなかった。'),
    ('友人と言い合いになった。', '相手が先に謝った。'),
    ('友人と言い合いになった。', '仲直りしたくて先に謝った。'),
    ('友人と言い合いになったら、先に謝りたい。', ''),
    ('仕事で失敗した。', '先輩に相談できなかった。'),
    ('後輩が仕事で失敗した。', '先輩に相談した。'),
    ('仕事で失敗した。', 'どうしたらいいか迷って、先輩に相談した。'),
    ('友達からご飯に誘われた。', '疲れていたから今日は断った。'),
    ('子どもが泣いていた。', 'しばらく様子を見るつもりだった。'),
    ('後輩から仕事を手伝ってと言われた。', '手伝えなかった。'),
    ('先輩に怒られた。', '黙っていた。'),
])
def test_no_inferred_decision_or_duplicate_reason(memo, action):
    assert completed_reply(memo, action) is None
    assert choose(memo, action, tier='Q3_PREMIUM')[2] is None


def test_consultation_after_a_setback_can_continue_without_claiming_received_advice(natural_questions, qdb, monkeypatch):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, 'premium', '仕事で失敗した。', '先輩に相談した。')
    for index, words in enumerate(('自分では判断できないと思ったからです。', '先輩なら一緒に考えてくれると思ったからです。',
                                   '相手の都合を確認することです。'), 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        dto = run(answer(owner, user, dto, words, f'answer-{index}'))
        if index < 3:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                                   expected_revision=dto['revision'], idempotency_key=f'continue-{index}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 3 and not dto['can_continue']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert '仕事で失敗した' in text and '先輩なら一緒に考えてくれると思った' in text
    assert '相手の都合を確認すること' in text and '考えてくれた' not in text
