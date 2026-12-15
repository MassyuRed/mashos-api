"""A contrast supplies an actual response, not its cause or another person's wishes."""
import re

import pytest

from cocolon_meaning_experience_engine import emlis_question as questions
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose
from test_emlis_unsaid_questions import start


HIKE = '親友に週末の登山に誘われたけど、今回は断りました。'
DATED = '昨日、先輩から懇親会へ誘われましたが、断りました。'
LISTEN = '同僚から仕事の相談をされたけど、アドバイスはせずに話を聞いた。'
EXPLAINED = '先輩から食事に誘われたけど、疲れていたから断った。'


@pytest.mark.parametrize('memo,prompt', [
    (HIKE, '親友から週末の登山に誘われたとき、今回は断ったのはどうしてですか？'),
    (DATED, '昨日、先輩から懇親会に誘われたとき、断ったのはどうしてですか？'),
    ('友達に映画に誘われたけど、行かないと伝えた。', 'お友達から映画に誘われたとき、行かないと伝えたのはどうしてですか？'),
    ('友人に来月の旅行に誘われたけれども、参加を見送りました。',
     'ご友人から来月の旅行に誘われたとき、参加を見送ったのはどうしてですか？'),
    ('昨日、同僚から研修会の司会を頼まれたけれど、返事を保留した。',
     '昨日、同僚から研修会の司会を頼まれたとき、返事を保留したのはどうしてですか？'),
    ('部長から発表を頼まれたけど、迷った末に引き受けた。', '部長から発表を頼まれたとき、迷った末に引き受けたのはどうしてですか？'),
    ('上司から書類の整理を依頼されましたが、断りました。', '上司から書類の整理を頼まれたとき、断ったのはどうしてですか？'),
    (LISTEN, '同僚から仕事の相談を受けたとき、アドバイスはせずに話を聞いたのはどうしてですか？'),
    ('昨日、妹から進路の相談を受けたけれど、まずは話を聞くことにした。',
     '昨日、妹さんから進路の相談を受けたとき、まずは話を聞くことにしたのはどうしてですか？'),
])
def test_choice_with_its_own_context(memo, prompt):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, tier=tier)
        assert question.prompt_private == prompt
        assert len(question.decision.supporting_evidence_refs) == 1
        bind(thread, plan, question)
        assert not choose(memo, tier=tier, emotion='自己理解')[2]


@pytest.mark.parametrize('memo', [
    EXPLAINED, '同僚から食事に誘われたけれど、姉が断った。', '弟が友人から映画に誘われたけど、断った。',
    '友人に食事に誘われたので、断りました。', '同僚に花見に誘われたけれど、行った。',
    '同僚が上司に出張を頼まれたけど、断った。', '上司から出張を頼まれたけど、先約があって断った。',
    '同僚に出張を頼まれたけど断らなかった。', '同僚に相談したけど、黙って話を聞いた。',
    '同僚に相談されたけど、話を聞いた。', '妹から相談を受けたけど、弟が話を聞くことにした。',
    '先輩から相談を受けたので、話を聞くことにした。', '友人から相談されたけど、黙って話を聞いたと同僚が話した。',
])
def test_no_borrowed_or_already_explained_choice(memo):
    assert questions.completed_reply(memo, '') is None
    assert not choose(memo, tier='Q3_PREMIUM')[2]


@pytest.mark.parametrize('tier,memo,count,end', [
    ('free', HIKE, 0, 'none'), ('plus', HIKE, 1, 'answer'), ('plus', LISTEN, 1, 'answer'),
    ('premium', HIKE, 2, 'skip'), ('premium', HIKE, 2, 'stop'), ('premium', HIKE, 3, 'answer'),
    ('premium', DATED, 3, 'answer'), ('premium', LISTEN, 3, 'answer'),
])
def test_each_reply_changes_only_the_next_question(natural_questions, qdb, monkeypatch, tier, memo, count, end):
    chain = (
        ('アドバイスはせずに話を聞いた', '話を聞いてほしいのかもしれないと思いました。', '話を聞いてほしいのかもしれない'),
        ('同僚のどんな言葉や様子から', '同じ話を何回もしていたからです。', '同じ話を何回もしていた'),
        ('仕事の相談を受けたとき、同僚が何を求めているか', '自分の意見を押しつけたくなかったからです。', '押しつけたくなかった'),
    ) if memo == LISTEN else (
        ('断ったのはどうして', '翌日も仕事だったからです。', '翌日も仕事だったから'),
        ('今回とは違う返事', '翌日が休みなら行きます。', '翌日が休みなら行く'),
        ('誘いに応じるかどうかを決めるとき', '体を休める時間を大切にしています。', '体を休める時間を大切にしている'),
    )
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, memo, '')
    saved = []
    for n, (prompt, words, _) in enumerate(chain[:count], 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        issued = dto['pending_question']
        assert prompt in issued['text'] and issued['text'].count('？') == 1
        if n == count and end == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                                   question_id=issued['question_id'], idempotency_key='skip'))
            break
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        saved.append((issued['question_id'], words))
        if tier == 'premium' and n < 3:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='stop' if n == count else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'continue-{n}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == count and not dto['can_continue']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    assert [(e['question_id'], e['text']) for e in dto['timeline'] if e['kind'] == 'ANSWER'] == saved
    text = dto['current_observation']['text']
    assert ('話を聞いた' if memo == LISTEN else '断った') in text
    assert not any(w in text for w in ('責任感', '行った', '聞いてほしかったのですね', '？'))
    if memo == HIKE:
        assert '今回は断った' in text and not text.startswith('今回、')
    if memo == DATED:
        assert text.startswith('昨日、先輩から懇親会')
    for n, (_, _, detail) in enumerate(chain, 1):
        assert (detail in text) == (n <= len(saved))


@pytest.mark.parametrize('reason', ['翌日も仕事だ', '翌日は試験がある', '翌日は朝が早い'])
def test_ongoing_plan_can_explain_the_choice_only_if_explicit(reason):
    event = questions.completed_reply(HIKE, '')
    assert not questions.next_day_outing_reason(event, reason + '。')
    words = reason + 'からです。'
    assert questions.next_day_outing_reason(event, words)
    assert questions.decision_step(event, [words], False)[0] == 'boundary'
    assert not questions.next_day_outing_reason(questions.completed_reply(LISTEN, ''), words)


@pytest.mark.parametrize('words', [
    '翌日も仕事だった。', '翌日は別の人に会ったからです。', '翌日は妹が仕事だったからです。',
    '翌日も仕事だったかもしれないからです。', '今はわかりません。',
])
def test_next_day_is_not_automatically_the_reason(natural_questions, qdb, monkeypatch, words):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, 'premium', HIKE, '')
    dto = run(answer(owner, user, dto, words, 'answer'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 1 and not dto['can_continue']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))


@pytest.mark.parametrize('tier,memo,scene', [
    ('plus', '昨日、同僚から研修会の司会を頼まれたけれど、返事を保留した。', '同僚から研修会の司会を頼まれて、返事を保留した'),
    ('premium', HIKE, '親友から週末の登山に誘われて、今回は断った'),
])
def test_unknown_reason_keeps_the_choice_and_feeling(natural_questions, qdb, monkeypatch, tier, memo, scene):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, memo, '')
    dto = run(answer(owner, user, dto, '今はわかりません。', 'unknown'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 1 and not dto['can_continue']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert scene + 'のですね。そうした理由は、今はまだはっきりしないと伺いました。' in text
    assert '不安な気持ちも' in text and '不安だから' not in text and '責任感' not in text


def test_earlier_question_remains_readable(natural_questions, qdb, monkeypatch):
    with monkeypatch.context() as old:
        old.setattr(questions, '_EXPLAINED_REPLY', re.compile('(?!)'))
        user, parent, _, dto = start(natural_questions, qdb, old, 'premium', EXPLAINED, '')
        _question_only(dto)
    owner = _decision_owner(monkeypatch)
    assert dto == run(owner.get(user, parent))
    dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                           question_id=dto['pending_question']['question_id'], idempotency_key='skip'))
    assert dto['state'] == 'COMPLETED' and dto == run(owner.get(user, parent))
