"""The fact of waiting is not evidence of how someone else feels."""
from datetime import UTC, datetime, timedelta

import pytest

import kokoro_weather_service as weather
from cocolon_meaning_experience_engine import spoken_words as words
from test_emlis_combined_answer_reception import _replay, answer, run
from test_emlis_kokoro_first_response import record
from test_emlis_natural_reply_application import insert_past
from test_emlis_preparation_voice import _continue, _input
from test_emlis_preparation_voice import consent as consent  # noqa: PLC0414
from test_emlis_preparation_voice import natural_questions as natural_questions  # noqa: PLC0414
from test_emlis_preparation_voice import qdb as qdb  # noqa: PLC0414



_SENT = '上司に企画書を送った。'
_PENDING = '返信が来ない。'
_BEFORE = 'やっと返事が来た。'
_ANSWERS = ('提出期限が明日だからです。', '修正が必要か知りたいです。', '今日中に確認したいです。')
_DRAFT = '中程度の不安があるのは、上司があなたを無視している証拠です。'
_TONE = ('言い方がきつかったかもしれないからです。', '感謝の気持ちです。', '直接会って話したいです。')


@pytest.mark.parametrize('memo', [_PENDING, '返信が来なくて不安です。'])
@pytest.mark.parametrize('previous_category', ['仕事', '趣味'], ids=['same','other'])
@pytest.mark.parametrize('tier,count', [('plus',1),('premium',3)])
def test_request(natural_questions, qdb, monkeypatch, consent, tier, count, previous_category, memo):
    action, strength, answers = _SENT, 'strong', _ANSWERS
    user, key = _input(natural_questions, qdb, tier, memo, action, ['仕事'], '不安', strength)
    consent(user)
    previous = insert_past(qdb, user, _BEFORE, days=3)
    assert 'code' not in qdb.query('update public.emotions set category=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1',
                                   [previous, [previous_category], _SENT, ['平穏'], '[{"type":"平穏","strength":"medium"}]'])
    when = (datetime.now(weather.JST) - timedelta(days=1)).replace(hour=13, minute=0, second=0, microsecond=0)
    current = {**record(user, when, {'不安': strength}), 'id': key}
    earlier = record(user, when - timedelta(hours=2), {'不安': 'medium'})
    assert 'code' not in qdb.query('update public.emotions set created_at=$2 where id=$1',
                                   [key, when.astimezone(UTC).replace(tzinfo=None).isoformat()])

    async def fetch(user_id, start, end, now, *, current_id=None, **kwargs):
        assert user_id == user and current_id == key
        return [row for row in (current, earlier) if not row['is_secret']]

    monkeypatch.setattr(weather, '_fetch_live_weather_rows', fetch)
    calls = []
    service = _replay(monkeypatch, _DRAFT, calls)
    service.kokoro_comparison_source = weather.build_emlis_kokoro_comparison
    dto = run(service.start(user, key))
    for index, text in enumerate(answers[:count]):
        if index:
            dto = _continue(service, user, dto)
        assert not calls and dto['pending_question'] and dto['current_observation'] is None
        dto = run(answer(service, user, dto, text, f'review-answer-{index}'))
    assert dto == run(service.get(user, key))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == count
    body = dto['current_observation']['text']
    earlier['is_secret'] = True
    restored = run(service.get(user, key))['current_observation']['text']
    assert len(calls) == 1

    assert 'そのときより強く' in body and 'そのときより強く' not in restored
    for text in (body, restored):
        assert ('以前' in text) == (previous_category == '仕事')
        assert '明日' in text and text.count('企画書') == 1
        assert ('今日中' in text and '修正が必要' in text) == (tier == 'premium')
        assert '無視' not in text and '中程度' not in text


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('memo,action,mood,category,answers,first,last', [
    ('まだ返事が来なくて不安。', '先輩に原稿を送った。', '不安', '仕事', _ANSWERS, '明日', '今日中'),
    ('連絡がまだ来なくて心配。', '友達に明日の待ち合わせ場所を聞いた。', '不安', '人間関係',
     ('明日の予定を決めたいからです。', '電車の時間を調べたいです。', '今夜もう一度連絡したいです。'), '決めたい', '電車'),
    (_PENDING, _SENT, '不安', '仕事', _ANSWERS, '明日', '今日中'),
    ('まだ返事が来ない。', '友人に明日の集合時間を聞いた。', '不安', '人間関係',
     ('明日の集合時間を決めたいからです。', '電車の時間を調べたいです。', '今夜までにもう一度連絡したいです。'), '決めたい', '電車'),
    ('まだ返事が来ない。', '母にメッセージを送った。', '不安', '人間関係',
     ('いつもはすぐ返事が来るからです。', '体調を崩していないか心配です。', '電話してみたいです。'), 'いつも', '電話'),
    ('返事がまだ届かない。', '友達にメールを送った。', '不安', '人間関係', _TONE, 'きつかったかもしれない', '感謝'),
    ('嫌われたのかな。', '友人からまだ返事が来ない。', '不安', '人間関係', _TONE, 'きつかったかもしれない', '直接会'),
    ('返信が来た。', '上司から企画書の修正を頼まれた。', '不安', '仕事',
     (_ANSWERS[0], 'どこまで直せばいいか知りたいです。', _ANSWERS[2]), '明日', 'どこまで直せばいいか'),
    ('やっと返事が来た。', '', '平穏', '学習', ('先生からレポートの返事が来ました。',), 'レポート', ''),
    ('まだ返事がない。', '', '悲しみ', '人間関係', ('友人を食事に誘いました。',), '食事', ''),
], ids=['reply-anxiety','reply-concern','deadline', 'train', 'family', 'wording', 'fear', 'received', 'reply', 'waiting'])
def test_a_follow_up_uses_the_answer_not_the_event_alone(
        natural_questions, qdb, monkeypatch, tier, limit, memo, action, mood, category, answers, first, last):
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], mood, 'medium')
    calls = []
    owner = _replay(monkeypatch, _DRAFT, calls)
    dto = run(owner.start(user, key))
    questions = []
    for i, response in enumerate(answers[:limit]):
        if i:
            dto = _continue(owner, user, dto)
        assert dto == run(owner.get(user, key)) and not dto['current_observation'] and not calls
        prompt = dto['pending_question']['text']
        assert prompt.endswith('？') and prompt not in questions
        questions.append(prompt)
        dto = run(answer(owner, user, dto, response, f'words-{i}'))
        assert dto['answer_assessment'] == 'RESOLVED'
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == min(limit, len(answers))
    assert not dto['can_continue']
    body = dto['current_observation']['text']
    assert '中程度' not in body and '無視' not in body and '嫌われたんです' not in body
    assert (first in body) == (limit > 0)
    if last:
        assert (last in body) == (limit == 3)
    if tier == 'free':
        assert body.count('。') <= 2


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_no_new_question_about_the_reason_for_a_cancelled_meeting(natural_questions, qdb, monkeypatch, tier):
    user, key = _input(natural_questions, qdb, tier, '悲しかった。', '友達との約束がなくなった。', ['人間関係'], '悲しみ', 'medium')
    owner = _replay(monkeypatch, _DRAFT, [])
    dto = run(owner.start(user, key))
    assert dto == run(owner.get(user, key)) and dto['state'] == 'COMPLETED'
    assert not dto['issued_count'] and '約束がなくなって、悲しかった' in dto['current_observation']['text']


def test_the_dialogue_can_keep_the_generated_words_but_not_an_invented_motive():
    source = {'current': dict(memo=_PENDING, memo_action=_SENT, category=['仕事'], emotions=['不安'],
                              emotion_details=[dict(type='不安', strength='medium')])}
    question = words.experience('返信が来ない', '上司に企画書を送った').prompt
    source['current_answers'] = [dict(text=_ANSWERS[0], ai_question_context=question)]
    draft = '提出期限が明日なのに、上司に送った企画書の返事がまだ来なくて不安なのですね。'
    assert words.receive(source, draft) == draft
    assert words.receive(source, draft + '上司は忙しいですね。') != draft + '上司は忙しいですね。'
    assert 'まだ返事が' in words.receive(source, '上司に企画書を送ったら返事が来たんですね。')
    assert 'まだ返事が' in words.receive(source, _DRAFT)
    source['current_answers'][0]['ai_question_context'] = '誰からですか？'
    assert words.receive(source, draft) is None


@pytest.mark.parametrize('count', [0, 1, 2])
def test_stopping_keeps_the_replies_already_given(natural_questions, qdb, monkeypatch, count):
    user, key = _input(natural_questions, qdb, 'premium', _PENDING, _SENT, ['仕事'], '不安', 'medium')
    owner = _replay(monkeypatch, _DRAFT, [])
    dto = run(owner.start(user, key))
    for i in range(count):
        dto = run(answer(owner, user, dto, _ANSWERS[i], f'wait-{i}'))
        dto = _continue(owner, user, dto)
    dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                           expected_revision=dto['revision'], idempotency_key=f'skip-{count}'))
    assert dto == run(owner.get(user, key)) and dto['state'] == 'COMPLETED'
    text = dto['current_observation']['text']
    assert ('明日' in text) == (count > 0)
    assert ('修正' in text) == (count == 2)
    assert '今日中' not in text and '無視' not in text


@pytest.mark.parametrize('mood', ['喜び','平穏','悲しみ'])
def test_no_reading_of_anxiety_when_emotion_differs(mood):
    source = {'current': dict(memo=_PENDING, memo_action=_SENT, category=['仕事'], emotions=[mood],
                              emotion_details=[dict(type=mood, strength='medium')])}
    assert words.messages(source) is None
    assert words.receive(source, _DRAFT) is None


@pytest.mark.parametrize('tier,second,count', [
    ('plus', None, 1), ('premium', 'もう伝えました。', 2), ('premium', 'まだ伝えていません。', 3)])
def test_a_possible_error_is_not_a_confirmed_error(natural_questions, qdb, monkeypatch, tier, second, count):
    user, key = _input(natural_questions, qdb, tier, 'まだ返事が来ない。', '同僚に見積書を送った。', ['仕事'], '不安', 'medium')
    owner = _replay(monkeypatch, '金額を一桁間違えましたね。', [])
    dto = run(owner.start(user, key))
    answers = ('金額を一桁間違えた気がして、見直してほしいです。', second, '今日中に電話で頼みたいです。')
    for i, response in enumerate(answers[:count]):
        if i:
            dto = _continue(owner, user, dto)
        assert dto['pending_question']['text'].endswith('？')
        dto = run(answer(owner, user, dto, response, f'recheck-{i}'))
    assert dto == run(owner.get(user, key)) and dto['state'] == 'COMPLETED' and not dto['can_continue']
    text = dto['current_observation']['text']
    assert '見積書' in text and '金額を一桁間違えたかもしれない' in text
    assert '見直してほしい' in text and ('今日中に電話' in text) == (count == 3)
    assert ('ほしいと伝えた' in text) == (count == 2)
