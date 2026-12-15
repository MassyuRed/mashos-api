"""An unanswered invitation, an inability to speak and a decision to wait are distinct."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, open_experience
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose
from test_emlis_unsaid_questions import start


INVITE = '昨日、友人から食事に誘われた。'
NOT_YET = 'まだ返事をしていない。'
FIRST = '昨日、友人から食事に誘われて、まだ返事をしていないのですね。何か気になっていることはありますか？'
ASKED = '上司に意見を求められた。'
UNSAID = '言えなかった。'


@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
@pytest.mark.parametrize('memo,action,prompt', [
    (INVITE, NOT_YET, FIRST),
    (INVITE + NOT_YET, '', FIRST),
    ('今朝、同僚から飲み会に誘われた。', 'まだ返信してない。', '今朝、同僚から飲み会に誘われて、まだ返信をしていないのですね。何か気になっていることはありますか？'),
    ('先輩からお茶に誘われました。', 'まだ返事ができていません。', '先輩からお茶に誘われて、まだ返事ができていないのですね。何か気になっていることはありますか？'),
    ('同僚に打ち合わせの準備を頼まれました。', 'まだ返事はしていません。', '同僚に打ち合わせの準備を頼まれて、まだ返事をしていないのですね。何か気になっていることはありますか？'),
    (ASKED, UNSAID, '上司に意見を求められて、言えなかったとき、どんなことが頭に浮かびましたか？'),
    ('先輩に怒られた。', '黙ってしまった。', '先輩に怒られて、黙ってしまったとき、どんなことが頭に浮かびましたか？'),
    ('会議で意見を聞かれました。', '何も言えませんでした。', '会議で意見を聞かれて、何も言えなかったとき、どんなことが頭に浮かびましたか？'),
])
def test_first_question_does_not_imply_an_unwritten_decision(memo, action, prompt, tier):
    assert not completed_reply(memo, action)
    thread, plan, issue = choose(memo, action, tier=tier)
    assert issue.prompt_private == prompt
    bind(thread, plan, issue)


@pytest.mark.parametrize('memo,action', [
    ('妹が友達に誘われた。', NOT_YET),
    ('もし友達に誘われたら。', NOT_YET),
    ('先輩に怒られた。', '黙っていた。'),
    ('先輩に怒られた。', '言えなかったと聞いた。'),
    (INVITE, 'まだ返事がない。'),
    (INVITE, '返事をしていないわけではない。'),
    (INVITE, 'まだ返事が来ていない。'),
    (INVITE, 'すでに別の予定があるので、まだ返事をしていない。'),
    (INVITE, '妹はまだ返事をしていない。'),
    (ASKED, '理由が分からず言えなかった。'),
    (ASKED, '言えなかったのは同僚です。'),
    (ASKED, '聞かないでほしい。'),
])
def test_leave_ambiguous_actors_and_complete_reasons_alone(memo, action):
    assert open_experience(memo, action) is None
    assert choose(memo, action, tier='Q3_PREMIUM')[2] is None


ROUNDS = (
    (FIRST, '先約があるからです。'),
    ('先約があるなかで、返事をする前に何か確かめたいことはありますか？', '予定を変更できるか確認したいです。'),
    ('返事を決めるときに、何を大切にしたいですか？', '先にした約束を守ることです。'),
)


@pytest.mark.parametrize('tier,limit,finish', [
    ('free', 0, 'none'), ('plus', 1, 'answer'), ('premium', 1, 'skip'), ('premium', 1, 'stop'),
    ('premium', 2, 'skip'), ('premium', 2, 'stop'), ('premium', 3, 'skip'), ('premium', 3, 'answer'),
])
def test_continuation_keeps_the_invitation_unanswered(natural_questions, qdb, monkeypatch, tier, limit, finish):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, INVITE, NOT_YET)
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
    assert 'まだ返事をしていない' in text and '昨日、友人から食事に誘われ' in text
    assert not any(w in text for w in ('引き受けた', '断った', '変更した', '保留', '迷って', '？'))
    answered = limit - int(finish == 'skip')
    for n, term in enumerate(('先約', '予定を変更できるか', '先にした約束を守る'), 1):
        assert (term in text) == (n <= answered)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_silence_alone_cannot_become_a_choice_to_remain_silent(natural_questions, qdb, monkeypatch, tier):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, '先輩に怒られた。', '黙っていた。')
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 0
    assert dto == run(owner.get(user, parent))
    observed = dto['current_observation']['text']
    assert '先輩に怒られた' in observed and '黙っていた' in observed and '不安' in observed
    assert all(w not in observed for w in ('黙ることに', '言えなかった', '言いたかった', '？'))


@pytest.mark.parametrize('memo,action,tier,words,expected,forbidden', [
    (ASKED, UNSAID, 'plus', '反対されたらどうしようと思ったからです。', '「反対されたらどうしよう」と思ったから', '反対されたのですね'),
    (ASKED, UNSAID, 'premium', '反対されたらどうしようと思いました。', '「反対されたらどうしよう」と思った', 'からなのですね'),
    ('先輩に怒られた。', '黙ってしまった。', 'plus', '何も考えられませんでした。', '何も考えられなかった', '黙ることに'),
    (INVITE, NOT_YET, 'premium', '分かりません。', '今はまだ、はっきりしない', '先約'),
    (INVITE, NOT_YET, 'plus', '忙しかったからです。', '忙しかったから', '予定を変更'),
    (INVITE, NOT_YET, 'premium', '答えたくありません。', 'ここで伺うのを終わり', '予定'),
])
def test_one_answer_can_finish_the_exchange(natural_questions, qdb, monkeypatch, memo, action, tier, words, expected, forbidden):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, memo, action)
    _question_only(dto)
    dto = run(answer(owner, user, dto, words, 'single'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 1 and not dto['can_continue']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert expected in text and forbidden not in text and '？' not in text
