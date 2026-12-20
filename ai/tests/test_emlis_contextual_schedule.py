"""A decision, the material supporting it and a completed preparation are separate facts."""

import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, decision_step
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _awaiting_next, _decision_owner
from test_emlis_q2_application import run, answer
from test_emlis_question_wording import choose, bind
from test_emlis_routine_questions import start


HISTORY = '土曜の朝は、近くの市立図書館で世界史の参考書を読むことにした。'
SAX = '毎朝、サックスを吹くときの息継ぎを練習することにした。'
SCORE = '楽譜を用意した。'
HOURS = '近くの図書館の開館時間を確認した。'
READ = '土曜の朝は近くの図書館で世界史の参考書を読むことにした。'
PACK = '参考書をかばんに入れた。'
LONG = HOURS + READ + PACK
WHY = '息継ぎがスムーズにできるようになりたかったからです。'
EXAM = '試験に備えたかったからです。'
WHEN = '朝に時間がないときです。'


@pytest.mark.parametrize('memo,action,decision', [
    (HISTORY, '', HISTORY), (SCORE + SAX, '', SAX), (SAX + SCORE, '', SAX),
    (LONG, '', READ), (HOURS + READ, PACK, READ), (HOURS, READ, READ),
    ('世界史の参考書を購入した。' + READ, '', READ), (READ, '世界史の参考書を買いました。', READ),
    ('毎日、サックスを吹くときの息継ぎを練習することにした。', '', '毎日、サックスを吹くときの息継ぎを練習することにした。'),
    ('帰宅後に授業の資料を読み直すことにした。授業の資料を印刷した。', '', '帰宅後に授業の資料を読み直すことにした。'),
    ('土曜にロビーで日本史の資料を読むことにした。資料をファイルに入れた。', '',
     '土曜にロビーで日本史の資料を読むことにした。'),
    ('資料をコピーした。帰宅後に研修の資料を読むことにした。', '', '帰宅後に研修の資料を読むことにした。'),
    ('朝、歌を歌うときの声の大きさを練習することにした。', '', '朝、歌を歌うときの声の大きさを練習することにした。'),
    ('月曜と水曜の夜には地理の教科書を読み返すことにした。', '', '月曜と水曜の夜には地理の教科書を読み返すことにした。'),
    ('毎週火・木曜の朝に勤務先の休憩室で心理学の資料を読むことにした。', '資料を準備した。',
     '毎週火・木曜の朝に勤務先の休憩室で心理学の資料を読むことにした。'),
    ('楽譜を準備した。' + SAX, '', SAX),
    ('毎週水曜日と日曜日の午前中には、国語の教科書をもう一度読むことにした。', '',
     '毎週水曜日と日曜日の午前中には、国語の教科書をもう一度読むことにした。'),
    ('休日の夕方には公園でバットを振るときのフォームを練習することにした。', '',
     '休日の夕方には公園でバットを振るときのフォームを練習することにした。'),
    ('平日の夜は古文の資料を読むことにした。資料をプリントアウトした。', '', '平日の夜は古文の資料を読むことにした。'),
    ('午前中に楽譜を印刷した。毎朝、ギターを弾くときの姿勢を練習することにした。', '',
     '毎朝、ギターを弾くときの姿勢を練習することにした。'),
    ('放課後に楽譜をプリントアウトした。' + SAX, '', SAX),
    ('今夜は教科書をもう１回読むことにした。', '', '今夜は教科書をもう１回読むことにした。'),
    ('楽譜をコピーした。夜は歌を歌うときの息継ぎを練習することにした。練習の予定を手帳に書いた。', '',
     '夜は歌を歌うときの息継ぎを練習することにした。'),
])
def test_full_evidence_but_question_targets_the_actual_decision(memo, action, decision):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, question = choose(memo, action, tier=tier, categories=('生活',), emotion='平穏')
        assert question.prompt_private.count('？') == 1
        assert decision.removesuffix('ことにした。') in question.prompt_private
        assert not any(word in question.prompt_private for word in ('楽譜', '開館時間', 'かばん', '印刷した'))
        assert len(question.decision.supporting_evidence_refs) == (memo + action).count('。')
        refs = question.decision.affected_meaning_refs
        [row] = [row for row in plan.nuclei if row.nucleus_id in refs]
        [span] = row.source_span_ids
        assert thread.resolver().resolve(span).raw_text == decision.rstrip('。')
        bind(thread, plan, question)
        assert not choose(memo, action, tier=tier, categories=('生活',), emotion='自己理解')[2]


@pytest.mark.parametrize('memo,action', [
    ('姉が' + SAX, ''), ('今日は友達がサックスを吹く時の息継ぎを練習することにした。', ''),
    (SCORE + '姉は' + SAX, ''), (SCORE + SAX + 'やっぱりやめた。', ''),
    ('数学の参考書を買った。' + READ, ''), (READ, '母が参考書を買った。'),
    (HOURS + '毎朝、自宅で世界史の参考書を読むことにした。', ''),
    ('毎朝、サックスを吹くときの息継ぎを練習することにしたそうだ。', ''),
    ('試験に合格したいので、' + HISTORY, ''), (HISTORY, EXAM), (SCORE + SAX, WHY),
    (SCORE + SAX + '発表会に備えたかったからです。', ''), (READ + SAX, ''),
    ('天気がよければ土曜の朝に図書館で世界史の参考書を読むことにした。', ''),
    (SCORE + '昨日はピアノを弾いた。', ''), (SCORE + READ, ''), (SCORE + SAX + '楽譜を忘れた。', ''),
    ('月曜と木曜の夜は妹が楽譜を準備した。' + SAX, ''), ('毎週水曜と金曜の夜は兄が英語の教材を読むことにした。', ''),
    ('午前中に姉が楽譜を印刷した。' + SAX, ''), ('楽譜をプリントアウトできなかった。' + SAX, ''),
    ('朝にもう一度教科書を読んだ。', ''), ('公園で母がラケットを振るときのフォームを練習することにした。', ''),
    ('世界史の資料をプリントアウトした。明日から地理の資料を読むことにした。', ''),
])
def test_never_discard_other_actors_or_a_stated_reason_to_ask(memo, action):
    assert not completed_reply(memo, action)
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        assert not choose(memo, action, tier=tier, categories=('生活',), emotion='平穏')[2]


def test_second_and_third_questions_keep_the_specific_skill():
    event = completed_reply(SCORE + SAX, '')
    assert decision_step(event, [WHY], False) == (
        'boundary', '予定と違う時間に息継ぎを練習するとしたら、どんなときですか？')
    assert decision_step(event, [WHY, WHEN], False) == (
        'alternative', '朝に時間がないときは、いつ息継ぎを練習しようと考えていますか？')
    assert not decision_step(event, [WHY, WHEN, '夕食後です。'], False)
    assert not decision_step(event, [WHY, '朝に時間がないときは、夕食後に練習します。'], False)
    assert not decision_step(event, ['姉が上手に吹けるようになりたかったからです。'], False)
    assert not decision_step(completed_reply(SAX.replace('毎朝', '毎日'), ''), [WHY], False)


def test_repetition_and_time_belong_to_the_decision_not_the_preparation():
    event = completed_reply('朝に教科書をもう一度読むことにした。', '')
    assert decision_step(event, [EXAM, WHEN], False) == (
        'alternative', '朝に時間がないときは、いつ教科書をもう一度読もうと考えていますか？')
    assert not decision_step(event, [EXAM, '朝に時間がないときは夜にもう一度読みます。'], False)
    untimed = completed_reply('午前中に楽譜を印刷した。毎日ピアノを練習することにした。', '')
    assert untimed and not decision_step(untimed, ['発表会に備えたかったからです。'], False)


@pytest.mark.parametrize('tier,memo,replies,finish,retained', [
    ('free', LONG, [], 'none', ()),
    ('plus', LONG, [], 'skip', ()),
    ('plus', HISTORY, [EXAM], 'answer', ('試験に備えたかった',)),
    ('plus', SCORE + SAX, [WHY], 'answer', ('息継ぎがスムーズにできるようになりたかった',)),
    ('premium', LONG, [EXAM], 'stop', ('試験に備えたかった',)),
    ('premium', LONG, [EXAM, '昼休みに読みます。予定がある日です。'], 'answer', ('予定がある日は、昼休みに読む',)),
    ('premium', LONG, [EXAM, WHEN, '午後です。'], 'answer', ('朝に時間がないときは、午後に世界史の参考書を読む',)),
    ('premium', SCORE + SAX, [WHY, '朝に時間がないときは夜に息継ぎの練習をします。'], 'answer',
     ('朝に時間がないときは夜に息継ぎの練習をする',)),
    ('premium', SCORE + SAX, [WHY, WHEN], 'skip', ('「朝に時間がないとき」',)),
    ('premium', SCORE + SAX, [WHY, WHEN, '夕食後です。'], 'answer', ('朝に時間がないときは、夕食後に息継ぎを練習する',)),
])
def test_persist_one_reply_with_each_context_and_only_the_received_answers(
        natural_questions, qdb, monkeypatch, tier, memo, replies, finish, retained):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, memo)
    sent = []
    for n, words in enumerate(replies, 1):
        _question_only(dto)
        assert dto == run(owner.get(user, parent))
        sent.append((dto['pending_question']['question_id'], words))
        dto = run(answer(owner, user, dto, words, f'answer-{n}'))
        if n < len(replies) or finish in ('skip', 'stop'):
            _awaiting_next(dto)
            dto = run(owner.action(user, dto['thread_id'], action='stop' if finish == 'stop' else 'continue',
                                   expected_revision=dto['revision'], idempotency_key=f'choice-{n}'))
    if finish == 'skip':
        _question_only(dto)
        dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                               expected_revision=dto['revision'], idempotency_key='skip'))
    assert dto['state'] == 'COMPLETED' and not dto['pending_question'] and not dto['can_continue']
    assert dto['issued_count'] == len(replies) + int(finish == 'skip')
    assert [(e['question_id'], e['text']) for e in dto['timeline'] if e['kind'] == 'ANSWER'] == sent
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert [e['text'] for e in dto['timeline'] if e['kind'] == 'OBSERVATION'] == [text]
    if tier != 'free':
        assert all(part in text for part in retained) and '穏やか' in text
        assert all(text.count(fact) == 1 for fact in memo.rstrip('。').split('。')), text
        assert not any(s in text for s in ('責任感', '読み終えた', '練習したの', '？'))
        if replies:
            assert replies[0].removesuffix('からです。') in text
