"""Keep the feeling, the pending decision and what the writer actually did apart."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import open_experience
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose
from test_emlis_unsaid_questions import start


@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
@pytest.mark.parametrize('memo,act,phrase', [
    ('来週の面接がこわい。', '', '「来週の面接」について、どんなことに怖さを感じますか？'),
    ('来月の実習のことを考えると緊張します。', '', '「来月の実習」について、どんなことに緊張しますか？'),
    ('明日から研修が始まる。ちょっと心配。', '', '明日から研修が始まるとのことですが、どんなことが心配ですか？'),
    ('仕事で急に発表することになった。', '緊張している。', '仕事で急に発表することになったとのことですが、どんなことに緊張していますか？'),
    ('仕事で突然登壇することになりました。', '緊張しています。', '仕事で突然登壇することになったとのことですが、どんなことに緊張していますか？'),
    ('会議で発表した。', '緊張した。', '会議で発表したとのことですが、緊張したのはどんなときでしたか？'),
    ('初めて人前で歌った。', '緊張した。', '初めて人前で歌ったとのことですが、緊張したのはどんなときでしたか？'),
    ('家族から「ありがとう」と言われた。', 'なんだか悲しかった。', '「なんだか悲しかった」とのことですが、何か心当たりはありますか？'),
    ('友人に誘われた。', '行くかどうか迷っています。', '友人に誘われて、行くかどうか迷っているのですね。どんなことが気になっていますか？'),
])
def test_whole_scene_with_unexplained_reaction(memo, act, phrase, tier):
    thread, plan, question = choose(memo, act, tier=tier)
    assert question.prompt_private == phrase
    bind(thread, plan, question)


@pytest.mark.parametrize('memo,act', [
    ('面接でうまく話せるか心配。', ''), ('会議で私が何を話せばいいか不安。', ''),
    ('来週の面接が怖くない。', ''), ('妹は来週の面接がこわい。', ''),
    ('会議で友人が発表した。', '緊張した。'), ('会議で発表できなかった。', '緊張した。'),
    ('仕事が始まったら不安になるかもしれない。', ''), ('明日の発表が怖い。', '失敗したくないから。'),
    ('来週の面接が怖い？', ''), ('会議で発表した。', 'うまく話せなかったので緊張した。'),
    ('明日は発表だ。', '聞かないでほしい。'), ('上司に出張を頼まれた。', '妹が引き受けようか迷っている。'),
    ('新しい仕事が始まる。', '同僚が不安そうだった。'), ('来週の面接が怖い。練習が足りないから。', ''),
    ('家族から「ありがとう」と言われた。', '家族が悲しそうだった。'),
])
def test_no_new_question_when_explained_or_not_bound(memo, act):
    assert not open_experience(memo, act)
    assert choose(memo, act, tier='Q3_PREMIUM')[2] is None


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium', 'skip'])
@pytest.mark.parametrize('memo,action,answer_text,detail', [
    ('来週の面接がこわい。', '', 'うまく話せるか心配です。', 'うまく話せるか'),
    ('仕事で急に発表することになった。', '緊張している。', 'うまく話せるか心配です。', 'うまく話せるか'),
    ('会議で発表した。', '緊張した。', '部長が聞いていたからです。', '部長が聞いていた'),
    ('上司にほめられた。', '素直に喜べなかった。', '失敗した部分が気になっていたからです。', '失敗した部分'),
    ('明日から研修が始まる。', '少し心配です。', '友達ができるか心配です。', '友達ができるか'),
])
def test_an_answer_is_the_only_source_of_the_detail(natural_questions, qdb, monkeypatch, tier, memo, action, answer_text, detail):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch,
                                     'premium' if tier == 'skip' else tier, memo, action)
    if tier != 'free':
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        if tier == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                                   expected_revision=dto['revision'], idempotency_key='skip'))
        else:
            dto = run(answer(owner, user, dto, answer_text, 'first'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == int(tier != 'free')
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert (detail in text) == (tier in ('plus', 'premium'))
    assert all(term not in text for term in ('責任感', '？', '失敗する', '評価された'))


ROUNDS = (
    ('上司に出張を頼まれて、引き受けようか迷っているのですね。どんなことが気になっていますか？', '先約があるからです。'),
    ('先約があるなかで、返事をする前に何か確かめたいことはありますか？', '予定を変更できるか確認したいです。'),
    ('返事を決めるときに、何を大切にしたいですか？', '先にした約束を守ることです。'),
)


@pytest.mark.parametrize('tier,limit,finish', [
    ('free', 0, 'none'), ('plus', 1, 'answer'), ('premium', 1, 'skip'), ('premium', 1, 'stop'),
    ('premium', 2, 'skip'), ('premium', 2, 'stop'), ('premium', 3, 'skip'), ('premium', 3, 'answer'),
])
def test_no_inferred_decision_after_continuation_or_stop(natural_questions, qdb, monkeypatch, tier, limit, finish):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, '上司に出張を頼まれた。', '引き受けようか迷っている。')
    for n, (question, words) in enumerate(ROUNDS[:limit], 1):
        _question_only(dto)
        assert dto['pending_question']['text'] == question
        assert dto == run(owner.get(user, parent))
        if n == limit and finish == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                                   question_id=dto['pending_question']['question_id'], idempotency_key=f'skip-{n}'))
            break
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        if tier == 'premium' and n < 3:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='stop' if n == limit else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'next-{n}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert '迷っている' in text and not any(w in text for w in ('引き受けた', '断った', '変更した', '？'))
    answered = limit - int(finish == 'skip')
    for n, term in enumerate(('先約', '予定を変更できるか', '先にした約束を守る'), 1):
        assert (term in text) == (n <= answered)
