"""The event belongs in either field. Bind the question to the writer's open response."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step, open_experience
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose
from test_emlis_unsaid_questions import start


@pytest.mark.parametrize('memo, action, question', [
    ('行こうか迷ってる。', '友達に食事に誘われた。',
     'お友達から食事に誘われて、行こうか迷っているのですね。どんなことが気になっていますか？'),
    ('行くかどうか決められない。', '母にお茶に誘われた。',
     'お母さんからお茶に誘われて、行くかどうか決められないのですね。どんなことが気になっていますか？'),
    ('まだ返事をしてない。', '職場で上司に受付を頼まれた。',
     '職場で上司から受付を頼まれて、まだ返事をしていないのですね。何か気になっていることはありますか？'),
    ('まだ返事をしていない。', '友達に陶芸体験へ誘われた。',
     'お友達から陶芸体験へ誘われて、まだ返事をしていないのですね。何か気になっていることはありますか？'),
    ('その場では何も言えませんでした。', '上司に意見を聞かれました。',
     '上司に意見を聞かれて、その場では何も言えなかったとき、どんなことが頭に浮かびましたか？'),
    ('少し緊張しています。', '来週、初めて料理教室に行きます。',
     '来週、初めて料理教室に行くとのことですが、どんなことに緊張していますか？'),
    ('緊張しています。', '私は明日、登壇します。',
     '明日、登壇するとのことですが、どんなことに緊張していますか？'),
    ('自信がありません。', '明日の面接。',
     '明日の面接について、どんなところに自信が持てずにいますか？'),
    ('昨日、同僚に残業を頼まれたけれど、まだ返事をしていない。', '',
     '昨日、同僚から残業を頼まれて、まだ返事をしていないのですね。何か気になっていることはありますか？'),
    ('同僚に相談されたけど何も言えなかった。', '',
     '同僚に相談されて、何も言えなかったとき、どんなことが頭に浮かびましたか？'),
])
def test_response_not_the_other_person_is_open(memo, action, question):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, issued = choose(memo, action, tier=tier)
        assert issued and issued.prompt_private == question
        assert len(issued.decision.supporting_evidence_refs) == (2 if action else 1)
        focus, = issued.decision.affected_meaning_refs
        assert next(n for n in plan.nuclei if n.nucleus_id == focus).source_fields == ('memo',)
        bind(thread, plan, issued)


@pytest.mark.parametrize('memo, action', [
    ('まだ返事が来ていない。', '友達に食事に誘われた。'),
    ('兄はまだ返事をしていない。', '友達に食事に誘われた。'),
    ('まだ返事をしていない。', '妹が友達に食事に誘われた。'),
    ('引き受けるか迷っている。', '同僚から食事に誘われた。'),
    ('参加するか迷っている。', '同僚から出張を頼まれた。'),
    ('先約があるからまだ返信していない。', '友達に食事に誘われた。'),
    ('緊張した。', '明日は試験だ。'),
    ('言えなかった。', 'もし意見を求められたら。'),
    ('同僚から残業を頼まれたけど、先約があるからまだ返事をしていない。', ''),
    ('上司に意見を聞かれたけど何も言えなかったと同僚が話した。', ''),
])
def test_no_borrowing_actors_or_reasons(memo, action):
    assert not open_experience(memo, action)
    assert not choose(memo, action, tier='Q3_PREMIUM')[2]


PENDING = ('引き受けるか悩んでいる。', '同僚に出張を頼まれた。')
DECIDED = ('友達に夕食に誘われて、断った。', '')


def test_no_decision_question_on_self_understanding():
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert choose(*PENDING, tier=tier, emotion='自己理解')[2] is None


@pytest.mark.parametrize('tier, scene, finish, count', [
    ('free', PENDING, 'none', 0), ('plus', PENDING, 'answer', 1),
    ('premium', PENDING, 'skip', 2), ('premium', PENDING, 'answer', 3),
    ('premium', DECIDED, 'stop', 2), ('premium', DECIDED, 'answer', 3),
])
def test_each_new_question_requires_continuation(natural_questions, qdb, monkeypatch, tier, scene, finish, count):
    rounds = (
        ('引き受けるか悩んでいる', '先約があるからです。', '先約'),
        ('返事をする前に何か確かめたい', '日程が重なるか確認したいです。', '日程が重なるか'),
        ('何を大切にしたい', '先にした約束を守ることです。', '先にした約束を守る'),
    ) if scene == PENDING else (
        ('夕食の誘いを断ったとき、何が決め手', '母と先に約束していたからです。', '母と先に約束していた'),
        ('夕食のお誘いに、今回とは違う返事', '予定が空いていたら行きます。', '予定が空いていたら行く'),
        ('誘いに応じるかどうかを決めるとき', '先にした約束を大切にしています。', '先にした約束を大切にしている'),
    )
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, *scene)
    for i, (focus, words, _) in enumerate(rounds[:count], 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        assert focus in dto['pending_question']['text']
        if finish == 'skip' and i == count:
            dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                                   question_id=dto['pending_question']['question_id'], idempotency_key='skip'))
            break
        dto = run(answer(owner, user, dto, words, f'answer-{i}'))
        if tier == 'premium' and i < 3:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='stop' if i == count else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'next-{i}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == count and not dto['can_continue']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert ('引き受けるか悩んでいる' if scene == PENDING else '夕食の誘いを断った') in text
    if scene == PENDING:
        assert ('引き受けるか悩んでいるのは、先約があるから' in text) == bool(count)
        assert '不安な気持ちも、Emlisに伝わりました' in text
    assert not any(word in text for word in ('責任感', '引き受けた', '行った', '？'))
    for i, (_, _, detail) in enumerate(rounds, 1):
        assert (detail in text) == (i <= count - int(finish == 'skip'))


@pytest.mark.parametrize('words, received', [
    ('先約があります。', '先約があることも伺いました'),
    ('先約があるのです。', '先約があることも伺いました'),
    ('今はまだわかりません。', '今はまだ、はっきりしない'),
    ('特にありません。', '気になっていることは特にない'),
])
def test_answer_is_not_an_unwritten_cause(natural_questions, qdb, monkeypatch, words, received):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, 'plus', *PENDING)
    dto = run(answer(owner, user, dto, words, 'only'))
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    assert dto['issued_count'] == 1 and dto['state'] == 'COMPLETED'
    text = dto['current_observation']['text']
    assert received in text and '不安な気持ち' in text and '引き受けるか悩んでいる' in text
    assert all(word not in text for word in ('あるから', 'あるので', '不安なのは', '引き受けた', '責任感'))


def test_named_occasion_keeps_tension_and_the_later_concern(natural_questions, qdb, monkeypatch):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, 'premium',
                                    '少し緊張しています。', '明日、発表会がある。')
    _question_only(dto)
    dto = run(answer(owner, user, dto, 'うまくできるか心配です。', 'detail'))
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 1
    assert dto['current_observation']['text'] == (
        '明日の発表会のことで、少し緊張しているのですね。うまくできるか心配だというお気持ちも、Emlisに伝わりました。')


def test_follow_only_an_authored_commitment_and_a_hypothetical_reply():
    event = completed_reply(*DECIDED)
    first = '先に父と約束をしていたからです。'
    assert decision_step(event, [first, '予定が空いていれば行きます。'], False)
    for reason in ('母が先に約束していたからです。', '家族と約束していたかもしれないからです。', '先に父と約束していた。'):
        assert not decision_step(event, [reason], False)
    for second in ('予定が空いていたので行きました。', '妹の予定が空いていたら行きます。', '予定が空いていたら引き受けます。'):
        assert not decision_step(event, [first, second], False)
