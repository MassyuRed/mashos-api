"""The chosen hand, reading mode and warm-up belong to the decision."""

import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose
from test_emlis_routine_questions import start


PIANO = '毎朝、ピアノで左手だけを練習することにした。'
READ = '明日から寝る前の十分間、英語の教科書を声に出して読むことにした。'
VOCAL = '楽譜を用意した。毎朝、歌う前に発声練習をすることにした。'
LEFT = '左手をスムーズに動かせるようになりたかったからです。'
SOUND = '英語の発音に慣れたかったからです。'
VOICE = '声を出しやすくしたかったからです。'
MORNING = '朝に時間がないときです。'
NIGHT = '夜に時間がないときです。'
BOTH = '朝に時間がないときは、昼休みに発声練習をします。'


@pytest.mark.parametrize('memo,choice', [
    (PIANO, '毎朝、ピアノで左手だけを練習する'),
    ('明日から朝食後の十分間、国語の教科書を声に出して読むことにした。', '朝食後の十分間、国語の教科書を声に出して読む'),
    ('帰宅後の15分間に地学の資料を読み直すことにした。', '帰宅後の15分間に地学の資料を読み直す'),
    ('夕食のあとの五分間、英語の教材を音読することにした。', '夕食のあとの五分間、英語の教材を音読する'),
    (READ, '明日から寝る前の十分間、英語の教科書を声に出して読む'),
    (VOCAL, '毎朝、歌う前に発声練習をする'),
    ('楽譜を印刷した。毎朝、電子ピアノの右手だけを練習することにした。', '毎朝、電子ピアノの右手だけを練習する'),
    ('帰宅後、ピアノの左手だけを10分練習することにした。', '帰宅後、ピアノの左手だけを10分練習する'),
    ('週末にキーボードで左手のパートだけを練習することにした。', 'キーボードで左手のパートだけを練習する'),
    ('毎晩、ギターで右手だけの練習をすることにした。', 'ギターで右手だけの練習をする'),
    ('朝食前の10分間に英語のテキストを声に出して読むことにした。', '朝食前の10分間に英語のテキストを声に出して読む'),
    ('平日は登校前の十五分間、国語の教科書を音読することにした。', '登校前の十五分間、国語の教科書を音読する'),
    ('夜は寝る前に英語の参考書をもう一度声に出して読むことにした。', '英語の参考書をもう一度声に出して読む'),
    ('毎朝、国語の教科書を10分だけ声に出して読むことにした。', '国語の教科書を10分だけ声に出して読む'),
    ('楽譜を購入した。毎朝、歌う前に発声の練習をすることにした。', '歌う前に発声の練習をする'),
    ('合唱の前に発声練習を10分することにした。楽譜を印刷した。', '合唱の前に発声練習を10分する'),
    ('毎週金曜の朝は歌う前に声を出す練習をすることにした。', '歌う前に声を出す練習をする'),
])
def test_keep_the_selected_part_or_method_in_the_first_question(memo, choice):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, q = choose(memo, tier=tier, categories=('生活',), emotion='平穏')
        assert choice in q.prompt_private and q.prompt_private.endswith('どんな理由からですか？')
        assert q.prompt_private.count('？') == 1 and '楽譜' not in q.prompt_private
        assert len(q.decision.supporting_evidence_refs) == memo.count('。')
        bind(thread, plan, q)
        assert not choose(memo, tier=tier, categories=('生活',), emotion='自己理解')[2]


@pytest.mark.parametrize('memo', [
    '姉は朝食後の十分間、国語の教科書を声に出して読むことにした。',
    '朝食後の十分間、国語の教科書を声に出して読んだ。', '夕食後の五分間、英語の教材を音読するか迷った。',
    '母は' + PIANO, '毎日、妹がピアノの右手だけを練習することにした。',
    '左手が苦手なので、' + PIANO, PIANO + LEFT, '先生が' + READ, READ + SOUND,
    '昨日は英語の教科書を音読した。', '発音に慣れたいから、寝る前に英語の教科書を音読することにした。',
    '楽譜を用意した。妹は毎朝、歌う前に発声練習をすることにした。', '歌う前に発声練習をすることにしたと聞いた。',
    VOCAL + 'やっぱりやめた。', VOCAL + VOICE, '歌う前に時間があれば発声練習をすることにした。',
    '楽譜を用意した。' + READ, '楽譜を用意した。毎朝、左手だけを練習することにした。',
])
def test_do_not_extract_a_decision_by_discarding_the_context(memo):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, tier=tier, categories=('生活',), emotion='平穏')[2]


@pytest.mark.parametrize('memo,why,condition,activity,plan', [
    (PIANO, LEFT, MORNING, 'ピアノで左手だけを練習する', 'ピアノで左手だけを練習しよう'),
    (READ, SOUND, NIGHT, '英語の教科書を声に出して読む', '英語の教科書を声に出して読もう'),
    (READ.replace('声に出して読む', '音読する'), SOUND, NIGHT, '英語の教科書を音読する', '英語の教科書を音読しよう'),
    (VOCAL, VOICE, MORNING, '発声練習をする', '発声練習をしよう'),
    ('毎朝、歌う前に10分間、声を出す練習をすることにした。', VOICE, MORNING, '声を出す練習をする', '声を出す練習をしよう'),
])
def test_ask_only_for_the_missing_condition_then_for_the_missing_time(memo, why, condition, activity, plan):
    event = completed_reply(memo, '')
    assert decision_step(event, [why], False) == (
        'boundary', f'予定と違う時間に{activity}としたら、どんなときですか？')
    assert decision_step(event, [why, condition], False) == (
        'alternative', f'{condition.removesuffix("です。")}は、いつ{plan}と考えていますか？')
    assert not decision_step(event, [why, condition, '昼休みです。'], False)
    assert not decision_step(event, [why, '答えたくありません。'], False)
    assert not decision_step(event, ['わかりません。'], False)


def test_a_missing_time_or_an_unrelated_answer_cannot_open_a_follow_up():
    assert not decision_step(completed_reply(PIANO, ''), [LEFT.replace('左手', '右手')], False)
    assert not decision_step(completed_reply(READ, ''), [SOUND.replace('英語', 'ドイツ語')], False)
    assert not decision_step(completed_reply(VOCAL.replace('毎朝、', ''), ''), [VOICE], False)
    assert not decision_step(completed_reply(VOCAL, ''), [VOICE, BOTH], False)
    assert not decision_step(completed_reply(READ, ''), [SOUND, '夜に時間がないときは朝食後に声に出して読みます。'], False)


@pytest.mark.parametrize('tier,memo,replies,finish,expect', [
    ('free', READ, [], 'none', ''),
    ('plus', VOCAL, [], 'skip', ''),
    ('plus', PIANO, [LEFT], 'answer', '左手をスムーズに動かせるようになりたかった'),
    ('premium', PIANO, [LEFT, MORNING, '夕食後です。'], 'answer', '朝に時間がないときは、夕食後にピアノで左手だけを練習する'),
    ('premium', READ, [SOUND], 'stop', '英語の発音に慣れたかった'),
    ('premium', READ, [SOUND, NIGHT], 'skip', '「夜に時間がないとき」'),
    ('premium', READ, [SOUND, NIGHT, '朝食後です。'], 'answer', '夜に時間がないときは、朝食後に英語の教科書を声に出して読む'),
    ('premium', VOCAL, [VOICE, BOTH], 'answer', '朝に時間がないときは昼休みに発声練習をする'),
    ('premium', VOCAL, [VOICE, MORNING, '昼休みです。'], 'answer', '朝に時間がないときは、昼休みに発声練習をする'),
])
def test_save_one_observation_after_the_last_voluntary_answer(
        natural_questions, qdb, monkeypatch, tier, memo, replies, finish, expect):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, memo)
    for n, words in enumerate(replies, 1):
        _question_only(dto)
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        if n < len(replies) or finish in ('stop', 'skip'):
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='stop' if finish == 'stop' else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'choice-{n}'))
    if finish == 'skip':
        _question_only(dto)
        dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                               expected_revision=dto['revision'], idempotency_key='skip'))
    assert dto['state'] == 'COMPLETED' and not dto['pending_question'] and not dto['can_continue']
    assert dto['issued_count'] == len(replies) + int(finish == 'skip')
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert [e['text'] for e in dto['timeline'] if e['kind'] == 'ANSWER'] == replies
    assert [e['text'] for e in dto['timeline'] if e['kind'] == 'OBSERVATION'] == [text]
    if tier != 'free':
        assert expect in text and '穏やか' in text
        assert all(text.count(fact) == 1 for fact in memo.rstrip('。').split('。'))
        assert not any(s in text for s in ('責任感', '読み終えた', '練習したの', '？', '右手'))
        if replies:
            assert replies[0].removesuffix('からです。') in text
