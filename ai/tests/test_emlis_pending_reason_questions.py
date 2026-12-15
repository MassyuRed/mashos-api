"""Schedules are open questions; the writer can correct the premise on any round."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import open_experience, schedule_prompt
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose
from test_emlis_unsaid_questions import start


INVITATION = '友達から週末の映画に誘われた。'
PENDING = '返事はまだしていない。'
PROMPT = '友達から週末の映画に誘われて、まだ返事をしていないのですね。何か気になっていることはありますか？'
VISIT = '明日、初めて美容院に行く。'
CHECK = '予定を変更できるか確認したいです。'
CORRECTION = '先約ではなく、仕事が終わる時間が分からないからです。'
PLAN = '先約があるからです。'


@pytest.mark.parametrize('answers,expected,forbidden', [
    ((CORRECTION,), '仕事が終わる時間が分からない', '先約がある'),
    ((PLAN, CORRECTION), '仕事が終わる時間が分からない', '先約がある'),
    ((PLAN, CHECK, CORRECTION), '仕事が終わる時間が分からない', '予定を変更'),
    ((PLAN, '先約はありません。'), '先約はない', '先約がある'),
    ((PLAN, '先約があると思っていたけれど、勘違いでした。'), '勘違いだった', '先約があるので'),
    ((PLAN, '分かりません。'), '今はまだ、はっきりしない', '変更'),
    ((PLAN, '特にありません。'), '確かめたいことは特にない', '変更'),
    ((PLAN, CHECK, '今はまだ分かりません。'), '今はまだ、はっきりしない', '大切にしたい'),
    (('先約はないけど、行こうか迷っています。',), '行こうか迷っている', '先約がある'),
    (('別の予定があるからです。', '時間が重なるか確かめたいです。', '前からの約束を守ることです。'), '前からの約束を守ること', '変更した'),
    (('家族との約束があります。', '日程が重ならないか確かめたいです。', '先にした約束を守ることです。'), '家族との約束がある', '変更した'),
])
def test_follow_only_the_still_valid_reason(natural_questions, qdb, monkeypatch, answers, expected, forbidden):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, 'premium', INVITATION, PENDING)
    assert dto['pending_question']['text'] == PROMPT
    for index, words in enumerate(answers, 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        dto = run(answer(owner, user, dto, words, f'answer-{index}'))
        if index < len(answers):
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                                   expected_revision=dto['revision'], idempotency_key=f'continue-{index}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == len(answers) and not dto['can_continue']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert expected in text and forbidden not in text
    assert not any(term in text for term in ('責任感', '引き受けた', '断った', '？'))


@pytest.mark.parametrize('tier,finish', [('free', 'none'), ('plus', 'answer'), ('premium', 'skip')])
def test_daily_concern_keeps_what_was_said(natural_questions, qdb, monkeypatch, tier, finish):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, VISIT, 'ちょっと緊張している。')
    if finish != 'none':
        _question_only(dto)
        assert dto['pending_question']['text'] == '明日、初めて美容院に行くとのことですが、どんなことに緊張していますか？'
        if finish == 'answer':
            dto = run(answer(owner, user, dto, '希望をうまく伝えられるか心配です。', 'first'))
        else:
            dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                                   question_id=dto['pending_question']['question_id'], idempotency_key='skip'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == int(tier != 'free')
    assert dto == run(owner.get(user, parent))
    text = dto['current_observation']['text']
    assert '明日、初めて美容院に行く' in text and '責任感' not in text
    assert 'ちょっと緊張している' in text
    assert ('希望をうまく伝えられるか' in text) == (finish == 'answer')


@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
@pytest.mark.parametrize('memo,act,detail', [
    ('来月からヨガ教室に通う。', '不安だ。', 'どんなことが不安ですか？'),
    ('明日、面接を受ける。', 'すごく緊張している。', 'どんなことに緊張していますか？'),
    ('来週、初めて料理教室に行きます。', '緊張しています。', '料理教室に行く'),
    ('今日、新しい教室に行った。', '緊張した。', '緊張したのはどんなときでしたか？'),
    ('来年、一人暮らしを始める。', '心配です。', '一人暮らしを始める'),
    ('同僚から残業を頼まれた。', '返事をまだしていない。', 'まだ返事をしていない'),
    (INVITATION, 'まだ行くか迷っています。', 'まだ行くか迷っている'),
    (INVITATION, '参加するかどうか決めかねている。', '決めかねている'),
    (INVITATION, '行くかまだ決めていない。', '行くかまだ決めていない'),
    (INVITATION, '行くかどうか考え中。', '行くかどうか考え中'),
])
def test_distinguish_future_feeling_unanswered_and_undecided(memo, act, detail, tier):
    thread, plan, question = choose(memo, act, tier=tier)
    assert detail in question.prompt_private
    bind(thread, plan, question)


@pytest.mark.parametrize('memo,act', [
    ('妹が明日、美容院に行く。', '緊張しています。'),
    ('明日、映画に行きたくない。', '緊張している。'),
    ('来週、もし面接を受けたら。', '不安だ。'),
    ('明日、面接を受ける。', '失敗したくないから緊張している。'),
    (VISIT, '妹が緊張しています。'),
    (INVITATION, '返事はまだ来ていない。'),
    (INVITATION, '上司が返事をまだしていない。'),
    (INVITATION, '先約があるから、まだ行くか迷っている。'),
    (INVITATION, '行くか迷っていません。'),
    (INVITATION, '行くかどうか決めていないと聞いた。'),
])
def test_do_not_guess_actor_or_overwrite_explanation(memo, act):
    assert not open_experience(memo, act)
    assert not choose(memo, act, tier='Q3_PREMIUM')[2]


def test_reply_itself_is_not_a_commitment_to_reply():
    scene = open_experience(INVITATION, '返事をするか迷っている。')
    assert scene and '返事をするか' in scene.prompt
    assert not schedule_prompt(scene, [PLAN])


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_named_occasion_can_be_asked_about_without_guessing_the_speaker(natural_questions, qdb, monkeypatch, tier):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, '明日の発表。', 'とても不安です。')
    _question_only(dto)
    assert dto['pending_question']['text'] == '明日の発表について、どんなことが不安ですか？'
    dto = run(answer(owner, user, dto, 'うまく話せるか不安です。', 'first'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 1
    assert dto == run(owner.get(user, parent))
    assert dto['current_observation']['text'] == '明日の発表で、うまく話せるか、とても不安なのですね。'


@pytest.mark.parametrize('memo,feeling', [
    ('明日の発表の中止。', 'とても不安です。'),
    ('明日の発表。', '友人がとても不安です。'),
    ('明日の発表。', '順番が分からないから不安です。'),
    ('明日の発表。', '少しも不安じゃない。'),
])
def test_do_not_fill_in_a_missing_event_or_cause(memo, feeling):
    assert open_experience(memo, feeling) is None
