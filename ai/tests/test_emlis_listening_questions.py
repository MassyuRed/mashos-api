"""Listening, the writer's interpretation and the speaker's actual wishes are distinct."""
import re

import pytest

import emlis_ai_evidence_ledger_service as ledger
from cocolon_meaning_experience_engine.emlis_question import decision_step, completed_reply
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import choose, bind
from test_emlis_unsaid_questions import start


@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
@pytest.mark.parametrize('memo,action,wording', [
    ('後輩に進路の相談をされた。', '話を聞くことにした。', '話を聞くことにした'),
    ('友人が仕事の相談をしてきた。', '黙って話を聞いた。', '黙って話を聞いた'),
    ('友人に相談されて、ひとまず話を聞いた。', '', 'ひとまず話を聞いた'),
    ('同僚から仕事の相談を受けた。', '話を聞くだけにした。', '話を聞くだけにした'),
    ('先輩から相談を受けました。', '話を聞くことに徹しました。', '話を聞くことに徹した'),
    ('先日、同僚から仕事の相談を受けた。', '助言は控えた。', '先日、同僚から仕事の相談を受けたとき、助言を控えた'),
    ('友人から仕事の相談を受けて、意見を言うのは控えた。', '', '意見を言うのを控えた'),
    ('先輩から仕事の相談を受けた。', '自分の意見を言わずに話を聞いた。', '自分の意見を言わずに話を聞いた'),
    ('仕事のことで後輩に相談された。', 'まずは話を聴いた。', '後輩から仕事の相談を受けたとき、まずは話を聴いた'),
    ('昨日、妹から就職の相談を受けた。', '黙って話を聞いた。', '昨日、妹さんから就職の相談を受けたとき、黙って話を聞いた'),
    ('進路に迷っていると友人から相談された。', 'じっくり聞くことにした。', 'ご友人から、進路に迷っているという相談を受けたとき、じっくり聞くことにした'),
])
def test_identifies_the_chosen_way_of_listening(tier, memo, action, wording):
    thread, plan, question = choose(memo, action, tier=tier)
    bind(thread, plan, question)
    assert wording + 'のはどうしてですか？' in question.prompt_private
    assert '求めて' not in question.prompt_private


@pytest.mark.parametrize('memo,action', [
    ('同僚から相談された。', '話を聞いた。'),  # No specific choice to explain.
    ('姉が友人から相談された。', '黙って話を聞いた。'),
    ('先輩から相談を受けた。', '後輩が話を聞くことにした。'),
    ('友人から相談されたら最後まで話を聞きたい。', ''),
    ('同僚に相談した。', '話を聞いてもらった。'),
    ('友人から相談を受けた。', '相手が泣いていたから、ただ話を聞いた。'),
    ('先輩に相談された。', '話を聞くか迷った。'),
    ('友人から相談された。', '話を聞くことにしなかった。'),
    ('友人から相談を受けた。', '話を聞いてほしいと頼まれた。'),
    ('友人に相談されていない。', '黙って話を聞いた。'),
    ('友人から相談された。', '今はそれ以上聞かないでほしい。'),
    ('後輩から相談を受けたので、最後まで話を聞いた。', ''),
    ('同僚から相談を受けた。', 'ただ聞いてもらった。'),
])
def test_no_unwarranted_question_about_listening(memo, action):
    assert not completed_reply(memo, action)
    assert choose(memo, action, tier='Q3_PREMIUM')[2] is None


MEMO = '同僚から相談を受けた。'
ACTION = 'まずは最後まで話を聞いた。'
ROUNDS = (
    ('同僚から相談を受けたとき、まずは最後まで話を聞いたのはどうしてですか？',
     '話を聞いてほしいのではないかと思ったからです。'),
    ('「話を聞いてほしいのではないか」と思ったのは、相手のどんな言葉や様子からですか？',
     '何度も同じことを話していたからです。'),
    ('そのとき、相手が何を求めているかを考えたのは、どうしてですか？',
     '自分の意見を押しつけたくなかったからです。'),
)


@pytest.mark.parametrize('tier,count,finish', [
    ('free', 0, 'complete'), ('plus', 1, 'answer'), ('premium', 1, 'skip'),
    ('premium', 1, 'stop'), ('premium', 2, 'skip'), ('premium', 2, 'stop'),
    ('premium', 3, 'skip'), ('premium', 3, 'answer'),
])
def test_reopen_listening_interpretation_evidence_and_value(natural_questions, qdb, monkeypatch, tier, count, finish):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, MEMO, ACTION)
    for n, (prompt, words) in enumerate(ROUNDS[:count], 1):
        _question_only(dto)
        assert dto['pending_question']['text'] == prompt
        assert dto == run(owner.get(user, parent))
        if n == count and finish == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                                   question_id=dto['pending_question']['question_id'], idempotency_key=f'skip-{n}'))
            break
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        if tier == 'premium' and n < 3:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='stop' if n == count else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'progress-{n}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == count and not dto['can_continue']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert 'まずは最後まで話を聞いた' in text
    assert not any(w in text for w in ('助言', 'アドバイス', '責任感', '？', '聞いてほしかったのですね'))
    answered = count - int(finish == 'skip')
    for n, word in enumerate(('話を聞いてほしいのではないか', '何度も同じこと', '押しつけたくなかった'), 1):
        assert (word in text) == (answered >= n)


@pytest.mark.parametrize('words', [
    '分かりません。', '答えたくありません。', '母が話を聞いてほしいのかなと思ったからです。',
    '友人が話を聞いてほしいんだと思ったからです。',
])
def test_no_follow_up_on_unrelated_or_withheld_answers(natural_questions, qdb, monkeypatch, words):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, 'premium', MEMO, ACTION)
    dto = run(answer(owner, user, dto, words, 'unknown'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 1 and not dto['can_continue']
    assert dto == run(owner.get(user, parent))
    text = dto['current_observation']['text']
    assert 'そう決めた理由' not in text and '聞いたのは、' not in text and '責任感' not in text
    assert not decision_step(completed_reply(MEMO, ACTION), [ROUNDS[0][1], words], False)


@pytest.mark.parametrize('wording', ['ただ話を聞いた', 'ただ相手の話だけを聞きました', 'ただその人の話を聴いた'])
def test_only_standalone_adverbial_listening_is_one_action(wording):
    action = wording + '。'
    span, = ledger.build_evidence_ledger({'memo_action': action})
    assert span.detected_type == 'event' and span.raw_text == wording
    assert action[span.start_index:span.end_index] == wording


@pytest.mark.parametrize('data', [
    {'memo_action': 'ただ、話を聞いた。'},
    {'memo_action': 'ただし、話を聞いた。'},
    {'memo_action': 'ただ話を聞いた。でも結論は出なかった。'},
    {'memo_action': 'でも、話を聞いた。'},
    {'memo_action': 'ただ話を聞いた？'},
    {'memo': 'ただ話を聞いた。'},
])
def test_other_relation_markers_retain_original_offsets_and_types(data, monkeypatch):
    actual = ledger.build_evidence_ledger(data)
    monkeypatch.setattr(ledger, '_JUST_LISTENED_ACTION_RE', re.compile('(?!)'))
    assert actual == ledger.build_evidence_ledger(data)
    assert actual[0].detected_type == 'relation_marker'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_existing_split_action_reopens_and_new_action_accepts_answers(natural_questions, qdb, monkeypatch, tier):
    memo, action = '昨日、妹から就職の相談を受けた。', 'ただ話を聞いた。'
    with monkeypatch.context() as previous:
        previous.setattr(ledger, '_JUST_LISTENED_ACTION_RE', re.compile('(?!)'))
        user, parent, _, dto = start(natural_questions, qdb, monkeypatch, tier, memo, action)
        assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 0
        assert 'ただ話を聞いた' in dto['current_observation']['text']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))

    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, memo, action)
    count = {'free': 0, 'plus': 1, 'premium': 3}[tier]
    for n, (prompt, words) in enumerate(ROUNDS[:count], 1):
        if n == 1:
            prompt = '昨日、妹さんから就職の相談を受けたとき、ただ話を聞いたのはどうしてですか？'
        else:
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                                   expected_revision=dto['revision'], idempotency_key=f'continue-{n}'))
        _question_only(dto)
        assert dto['pending_question']['text'] == prompt
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == count
    assert 'ただ話を聞いた' in dto['current_observation']['text']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
