"""A named occasion is not proof of who will present, attend or speak."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import open_experience
from cocolon_meaning_experience_engine.natural_reply import _open_experience_response
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose
from test_emlis_unsaid_questions import start


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium', 'skip'])
@pytest.mark.parametrize('memo,act,focus,question', [
    ('明日、初めての発表会があります。', 'とても緊張してます。', '明日の初めての発表会', 'どんなことに緊張していますか？'),
    ('来週は面接です。', '少しこわいです。', '来週の面接', 'どんなことに怖さを感じますか？'),
    ('明後日、面接を受ける。', 'とても不安です。', '明後日、面接を受ける', 'どんなことが不安ですか？'),
])
def test_answer_belongs_to_the_open_feeling(natural_questions, qdb, monkeypatch, tier, memo, act, focus, question):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch,
                                     'premium' if tier == 'skip' else tier, memo, act)
    if tier != 'free':
        _question_only(dto)
        prompt = dto['pending_question']['text']
        assert focus in prompt and prompt.endswith(question)
        assert dto == run(owner.get(user, parent))
        if tier == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                                   expected_revision=dto['revision'], idempotency_key='skip'))
        else:
            dto = run(answer(owner, user, dto, 'うまく話せるか不安です。', 'first'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == int(tier != 'free')
    assert dto == run(owner.get(user, parent))
    text = dto['current_observation']['text']
    assert ('うまく話せるか' in text) == (tier in ('plus', 'premium'))
    assert focus in text and ('少しこわい' if 'こわい' in act else 'とても') in text
    assert not any(s in text for s in ('？', '責任感', '発表する', '失敗', '喜んで'))


@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
@pytest.mark.parametrize('memo,action,focus', [
    ('明日は発表。', '緊張する。', '明日の発表について、どんなことに緊張しますか？'),
    ('明日の発表。', '緊張してる。', '明日の発表について、どんなことに緊張していますか？'),
    ('明日の発表。少し怖い。', '', '明日の発表について、どんなことに怖さを感じますか？'),
    ('今度の講習会。', 'ちょっと心配です。', '今度の講習会について、どんなことが心配ですか？'),
    ('明日、試験を受けます。', 'かなり緊張してます。', '試験を受けるとのことですが、どんなことに緊張していますか？'),
    ('来週、歯医者に行く。', '少し怖い。', 'どんなことに怖さを感じますか？'),
])
def test_first_question_does_not_assume_a_role(memo, action, focus, tier):
    thread, plan, q = choose(memo, action, tier=tier)
    assert q.prompt_private.endswith(focus)
    bind(thread, plan, q)


@pytest.mark.parametrize('memo,action', [
    ('明日の面接。', '本人が緊張しています。'),
    ('妹は来週の面接。', '怖いです。'),
    ('明日、面接があるかもしれない。', '心配だ。'),
    ('明日、試験がある。', '試験勉強をしていないので不安だ。'),
    ('明日、試験がある。', '少しも不安じゃない。'),
    ('明日の発表は中止です。', '心配だ。'),
    ('明日、面接がある。', '心配だと言っていた。'),
    ('明日は会議。', '緊張してますか？'),
    ('明日の面接。', '緊張すると聞いた。'),
    ('明日は会議。', '緊張する。体調が悪いから。'),
])
def test_other_person_uncertain_outcome_or_stated_reason(memo, action):
    assert open_experience(memo, action) is None
    assert choose(memo, action, tier='Q3_PREMIUM')[2] is None


@pytest.mark.parametrize('text,degree,expected', [
    ('不安だ。', '少し', '少し不安'), ('不安です。', 'とても', 'とても不安'),
    ('少し不安です。', 'とても', '少し不安'), ('緊張します。', 'とても', '、緊張する'),
    ('自信がない。', 'とても', '、自信が持てずにいる'),
])
def test_degree_only_fills_an_unqualified_anxiety(text, degree, expected):
    scene = open_experience('明日は面接です。', text, anxiety_degree=degree)
    assert expected in scene.observation
    result = _open_experience_response(scene, 'うまく話せるか不安です。')
    assert expected in result and 'うまく話せるか' in result


def test_a_scheduled_activity_is_not_itself_a_final_decision(natural_questions, qdb, monkeypatch):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, 'premium',
                                     '上司から休日出勤を頼まれた。', '返事はまだしていません。')
    for n, (prompt, words) in enumerate([
        ('まだ返事をしていない', '家族との予定が入ってます。'),
        ('何か確かめたいことはありますか？', '時間がかぶらないか確認したいです。'),
        ('何を大切にしたいですか？', '家族との約束を守ることです。')
    ], 1):
        _question_only(dto)
        assert prompt in dto['pending_question']['text']
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        assert dto == run(owner.get(user, parent))
        if n < 3:
            assert dto['can_continue']
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                                   expected_revision=dto['revision'], idempotency_key=f'continue-{n}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 3 and not dto['can_continue']
    text = dto['current_observation']['text']
    assert all(x in text for x in ('まだ返事をしていない', '時間がかぶらないか', '家族との約束を守ること'))
    assert '引き受けた' not in text and '断った' not in text
