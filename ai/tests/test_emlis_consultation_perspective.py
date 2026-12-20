"""An answer about listening can name a wish without naming its owner or its source."""
import pytest

from cocolon_meaning_experience_engine import emlis_question as questions
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_unsaid_questions import start


MEMO = '友人から進学先について相談された。'
ACTION = '私は最後まで話を聴いた。'
EVENT = questions.completed_reply(MEMO, ACTION)
WHY = 'ご友人から進学先について相談を受けたとき、最後まで話を聴いたのはどうしてですか？'
SOURCE = '「話を聞いてほしい」とご友人が話したのですか、それともご自身がそう受け取ったのですか？'
WHO = '「話を聞いてほしかった」というのは、どなたの気持ちですか？'
CLUE = 'ご友人のどんな言葉や様子から、「話を聞いてほしい」と受け取ったのですか？'
THOUGHT = '友人は話を聞いてほしいと思ったからです。'
BOTH = '私は助言したかったけど、話を聞いてほしかったからです。'
IMPRESSION = '私がそう受け取りました。'
WORDS = '友人がそう言いました。'
BEHAVIOR = '友人が何度も同じ話をしていたからです。'
PERCEPTION = ((WHY, THOUGHT), (SOURCE, IMPRESSION), (CLUE, BEHAVIOR))
REQUEST = ((WHY, BOTH), (WHO, '友人です。'), (SOURCE.replace('ほしい', 'ほしかった'), WORDS))


def conversation(natural_questions, qdb, monkeypatch, tier, rounds, finish='answer'):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, MEMO, ACTION)
    saved = []
    for index, (prompt, words) in enumerate(rounds, 1):
        assert dto == run(owner.get(user, parent))
        _question_only(dto)
        pending = dto['pending_question']
        assert pending['text'] == prompt and prompt.count('？') == 1
        last = index == len(rounds)
        if last and finish == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=pending['question_id'],
                                   expected_revision=dto['revision'], idempotency_key='skip'))
            break
        dto = run(answer(owner, user, dto, words, f'answer-{index}'))
        saved.append((pending['question_id'], words))
        if not last or finish == 'stop':
            _awaiting_next(dto)
            assert dto == run(owner.get(user, parent))
            dto = run(owner.action(user, dto['thread_id'], action='stop' if last else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'next-{index}'))
    assert dto['state'] == 'COMPLETED' and not dto['pending_question'] and not dto['can_continue']
    assert dto['issued_count'] == len(rounds)
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    assert [(r['question_id'], r['text']) for r in dto['timeline'] if r['kind'] == 'ANSWER'] == saved
    text = dto['current_observation']['text']
    assert [r['text'] for r in dto['timeline'] if r['kind'] == 'OBSERVATION'] == [text]
    assert not any(t in text for t in ('？', '責任感', '相手が話を聞いてほしいと思ったから'))
    return text


@pytest.mark.parametrize('tier,answer_count,finish', [
    ('free', 0, 'none'), ('plus', 0, 'skip'), ('plus', 1, 'answer'),
    ('premium', 1, 'stop'), ('premium', 1, 'skip'), ('premium', 2, 'stop'),
    ('premium', 2, 'skip'), ('premium', 3, 'answer'),
])
def test_clarify_only_the_missing_source(natural_questions, qdb, monkeypatch, tier, answer_count, finish):
    rounds = PERCEPTION[:answer_count + (finish == 'skip')]
    text = conversation(natural_questions, qdb, monkeypatch, tier, rounds, finish)
    assert '最後まで話を聴いた' in text and '不安' in text
    assert '言葉があった' not in text and 'ご自身のお気持ち' not in text
    for n, phrase in enumerate(('話を聞いてほしい', '受け取った', '何度も同じ話'), 1):
        assert (phrase in text) == (answer_count >= n)


@pytest.mark.parametrize('rounds,required,forbidden', [
    (REQUEST, ('助言したかった', 'ご友人', '話を聞いてほしかった', '言葉があった'), '受け取った'),
    ((REQUEST[0], (WHO, '私です。')), ('助言したかった', 'ご自身のお気持ち'), '言葉があった'),
    ((PERCEPTION[0], (SOURCE, WORDS)), ('ご友人', '言葉があった'), '受け取った'),
    ((PERCEPTION[0], (SOURCE, '友人が「話を聞いてほしい」と言いました。')), ('ご友人', '言葉があった'), '受け取った'),
    ((PERCEPTION[0], (SOURCE, '今は分かりません。')), ('分からない',), '手がかり'),
    ((PERCEPTION[0], (SOURCE, '答えたくありません。')), ('ここで伺うのを終わり',), '受け取った'),
    ((PERCEPTION[0], (SOURCE, BEHAVIOR)), ('何度も同じ話',), '受け取った'),
    ((PERCEPTION[0], (SOURCE, '姉がそう言いました。')), ('姉',), '言葉があった'),
    (((WHY, '友人に「話を聞いてほしい」と頼まれたからです。'),), ('ご友人', '言葉があった'), '受け取った'),
    (((WHY, '自分が話を聞いてほしかったからです。'),), ('ご自身のお気持ち',), '言葉があった'),
])
def test_answer_disambiguates_only_what_it_says(natural_questions, qdb, monkeypatch, rounds, required, forbidden):
    text = conversation(natural_questions, qdb, monkeypatch, 'premium', rounds)
    assert all(part in text for part in required) and forbidden not in text


@pytest.mark.parametrize('words', [
    '姉が話を聞いてほしいと思ったからです。', '友人は話を聞いてほしいと思ったけど、違いました。',
    '友人が話を聞いてほしいと言いました。', '友人に話を聞いてほしいと頼まれたからです。',
    '自分が話を聞いてほしかったからです。', '友人の話を聞きたかったからです。',
    '何度も同じ話をしていたから、話を聞いてほしいのかなと思いました。', '今は答えたくありません。',
    '私は助言したかったけど、弟は話を聞いてほしいと思ったからです。', '友人は話を聞いてほしいと思ったのですか？',
])
def test_known_reasons_reports_and_other_people_do_not_open_a_round(words):
    assert not questions.decision_step(EVENT, [words], False)
    assert not questions.decision_step(EVENT, [THOUGHT, words], False)


@pytest.mark.parametrize('words,purpose', [
    ('友人は話を聞いてほしいのかなと思ったからです。', 'reading'),
    ('私は友人が話を聞いてほしいと思ったからです。', 'wish_cue'),
    ('私は助言をしたかったけど、友人はただ話を聞いてほしいと思いました。', 'wish_source'),
    ('意見を伝えたかったけれど、話を聞いてほしかったからです。', 'wish_owner'),
    ('話を聞いてほしいと思ったからです。', 'wish_owner'),
    ('私は提案したかったけれど、友人はただ聞いてほしいのかなと思ったからです。', 'wish_cue'),
    ('友人は話を聞いてほしいと私が感じたからです。', 'wish_cue'),
    ('私は意見を言いたかったけど、話を聞いてもらいたかったからです。', 'wish_owner'),
    ('友人は具体的なアドバイスがほしいと感じたからです。', 'wish_source'),
])
def test_each_follow_up_has_one_missing_subject(words, purpose):
    step, question = questions.decision_step(EVENT, [words], False)
    assert step == purpose and question.count('？') == 1 and 'どうして' not in question


def test_saved_clue_question_keeps_its_original_target(natural_questions, qdb, monkeypatch):
    with monkeypatch.context() as old:
        old.setattr(questions, 'listening_perspective', lambda *a: None)
        user, parent, owner, dto = start(natural_questions, qdb, old, 'premium', MEMO, ACTION)
        dto = run(answer(owner, user, dto, '話を聞いてほしいと思ったからです。', 'before'))
        _awaiting_next(dto)
        dto = run(owner.action(user, dto['thread_id'], action='continue',
                               expected_revision=dto['revision'], idempotency_key='before-continue'))
        assert 'どんな言葉や様子から' in dto['pending_question']['text']
    owner = _decision_owner(monkeypatch)
    assert dto == run(owner.get(user, parent))
    dto = run(answer(owner, user, dto, '何度も同じ話をしていたからです。', 'after'))
    _awaiting_next(dto)
    dto = run(owner.action(user, dto['thread_id'], action='continue',
                           expected_revision=dto['revision'], idempotency_key='after-continue'))
    assert '何を求めているかを考えたのは' in dto['pending_question']['text']
    dto = run(answer(owner, user, dto, '力になりたかったからです。', 'after-3'))
    assert dto['state'] == 'COMPLETED' and '力になりたかった' in dto['current_observation']['text']
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))


def test_named_speaker_in_a_guess_is_not_a_report(natural_questions, qdb, monkeypatch):
    text = conversation(natural_questions, qdb, monkeypatch, 'premium', (
        (WHY, '友人は話を聞いてほしいのかなと思ったからです。'),
        ('「話を聞いてほしいのかな」と思ったのは、ご友人のどんな言葉や様子からですか？', BEHAVIOR),
        ('進学先について相談を受けたとき、ご友人が何を求めているかを考えたのは、どうしてですか？',
         '自分の意見を押しつけたくなかったからです。')))
    assert all(s in text for s in ('何度も同じ話', '聞いてほしいのかな', '押しつけたくなかった'))


def test_contiguous_only_is_one_wish_with_both_evidence_references(natural_questions, qdb, monkeypatch):
    answer_text = 'ただ話を聴いてほしかったからです。'
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, 'premium', MEMO, ACTION)
    dto = run(answer(owner, user, dto, answer_text, 'only'))
    _awaiting_next(dto)
    dto = run(owner.action(user, dto['thread_id'], action='continue',
                           expected_revision=dto['revision'], idempotency_key='next'))
    assert dto['pending_question']['text'] == '「ただ話を聴いてほしかった」というのは、どなたの気持ちですか？'
    events = run(owner.store.read(user, input_id=parent))['events']
    first, second = [e['payload']['decision']['supporting_evidence_refs'] for e in events if e['kind'] == 'QUESTION']
    update, = [e['payload']['answer_update']['updates'] for e in events if e['kind'] == 'MEANING_UPDATE']
    assert len(update) == 1 and len(set(update[0]['evidence_refs'])) == 2
    assert second == first + update[0]['evidence_refs']
    dto = run(answer(owner, user, dto, '私です。', 'self'))
    assert dto['state'] == 'COMPLETED' and dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert 'ただ話を聴いてほしかった' in text and 'ご自身のお気持ち' in text


@pytest.mark.parametrize('words', ['ただ、話を聞いてほしかったからです。', 'ただ。話を聞いてほしかったからです。',
                                  'ただ姉は話を聞いてほしいと思いました。'])
def test_never_join_separate_phrases(natural_questions, qdb, monkeypatch, words):
    conversation(natural_questions, qdb, monkeypatch, 'premium', ((WHY, words),))
