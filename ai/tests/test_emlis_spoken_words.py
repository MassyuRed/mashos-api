"""Words that were said do not prove how they landed."""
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


_SAID = '上司に今週は残業できないと伝えた。'
_FINALLY = 'やっと言えた。'
_BEFORE = 'ちゃんと伝わったかな。'
_ANSWERS = ('引き受けるのが当たり前だと思っていたからです。', '自分の時間を大切にしたいです。',
            '先に予定を確認してから返事をしたいです。')
_DRAFT = 'その壁を乗り越えたことを、Emlisは確かに受け止めました。'


@pytest.mark.parametrize('previous_category', ['仕事', '趣味'], ids=['same','other'])
@pytest.mark.parametrize('tier,count', [('plus',1),('premium',3)])
def test_request(natural_questions, qdb, monkeypatch, consent, tier, count, previous_category):
    memo, action, strength, answers = _FINALLY, _SAID, 'strong', _ANSWERS
    user, key = _input(natural_questions, qdb, tier, memo, action, ['仕事'], '平穏', strength)
    consent(user)
    previous = insert_past(qdb, user, _BEFORE, days=3)
    assert 'code' not in qdb.query('update public.emotions set category=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1',
                                   [previous, [previous_category], _SAID, ['不安'], '[{"type":"不安","strength":"medium"}]'])
    when = (datetime.now(weather.JST) - timedelta(days=1)).replace(hour=13, minute=0, second=0, microsecond=0)
    current = {**record(user, when, {'平穏': strength}), 'id': key}
    earlier = record(user, when - timedelta(hours=2), {'平穏': 'medium'})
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

    assert '今のほうが気持ちが穏やか' in body and '今のほうが' not in restored
    for text in (body, restored):
        assert ('ちゃんと伝わったかどうか' in text) == (previous_category == '仕事')
        assert '当たり前だと思っていた' in text and '今週は残業できない' in text
        assert ('ご自身の時間' in text) == (tier == 'premium')
        assert '乗り越え' not in text


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('memo,action,mood,category,answers,first,last', [
    (_FINALLY, _SAID, '平穏', '仕事', _ANSWERS, '当たり前だと思っていた', '予定'),
    (_FINALLY, _SAID, '平穏', '仕事',
     ('迷惑をかけたくなかったからです。', '家族との約束です。', '早めに相談したいです。'), '迷惑', '約束'),
    (_FINALLY, '母にありがとうと伝えた。', '喜び', '人間関係', ('照れくさかったからです。',), '照れくさかった', ''),
    (_BEFORE, _SAID, '不安', '仕事',
     ('予定があることです。', '家族と食事をしたいからです。', '早めに伝えたいです。'), '予定がある', '食事'),
    ('あの言い方でよかったのかな。', '友人の誘いを断った。', '不安', '人間関係',
     ('言い方がきつかったかもしれないからです。', '感謝していることです。', '直接会って話したいです。'),
     'きつかったかもしれない', '直接会って'),
    ('もう少し話したかった。', '姉と久しぶりに会った。', '悲しみ', '人間関係',
     ('転職についてです。', '相談したかったからです。', '二人で話したいです。'), '転職', '相談'),
], ids=['assumption', 'promise', 'thanks', 'receipt', 'wording', 'time'])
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
    assert '乗り越え' not in body and '伝わりました' not in body
    assert (first in body) == (limit > 0)
    if last:
        assert (last in body) == (limit == 3)
    if tier == 'free':
        assert body.count('。') <= 2


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,category,mood,answer_text,detail,feeling', [
    (_FINALLY, '仕事', '平穏', '今月は残業できないと上司に伝えました。', '今月は残業できない', 'ほっと'),
    (_FINALLY, '人間関係', '喜び', '友人にありがとうと伝えました。', 'ありがとう', 'うれし'),
    ('ぎりぎり間に合った。', '仕事', '平穏', '企画書の提出です。', '企画書', 'ほっと'),
    ('間に合った！', '学習', '喜び', 'レポートの提出です。', 'レポート', 'うれし'),
    ('間に合わなかった。', '生活', '悲しみ', '最終バスです。', '最終バス', '悲しい'),
    ('間に合わなかった。', '仕事', '怒り', '資料の提出です。', '資料の提出', '腹立たしい'),
], ids=['report', 'thanks', 'deadline', 'paper', 'bus', 'delivery'])
def test_name_the_missing_event_once(natural_questions, qdb, monkeypatch, tier, memo, category, mood,
                                     answer_text, detail, feeling):
    user, key = _input(natural_questions, qdb, tier, memo, '', [category], mood, 'medium')
    owner = _replay(monkeypatch, '次はどうしたいですか？', [])
    dto = run(owner.start(user, key))
    if tier != 'free':
        assert dto['pending_question']['text'].endswith('？')
        dto = run(answer(owner, user, dto, answer_text, 'missing-target'))
        assert dto['answer_assessment'] == 'RESOLVED'
    assert dto == run(owner.get(user, key)) and dto['state'] == 'COMPLETED'
    assert dto['issued_count'] == int(tier != 'free') and not dto['can_continue']
    text = dto['current_observation']['text']
    assert (detail in text) == (tier != 'free')
    assert feeling in text and '？' not in text
    if '間に合わなかった' in memo:
        assert '間に合わなかった' in text and '乗れた' not in text


@pytest.mark.parametrize('count', [0, 1, 2])
def test_can_skip_and_keep_only_the_previous_replies(natural_questions, qdb, monkeypatch, count):
    user, key = _input(natural_questions, qdb, 'premium', _FINALLY, _SAID, ['仕事'], '平穏', 'medium')
    owner = _replay(monkeypatch, _DRAFT, [])
    dto = run(owner.start(user, key))
    for i in range(count):
        dto = run(answer(owner, user, dto, _ANSWERS[i], f'word-{i}'))
        dto = _continue(owner, user, dto)
    dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                           expected_revision=dto['revision'], idempotency_key=f'skip-{count}'))
    assert dto == run(owner.get(user, key)) and dto['state'] == 'COMPLETED'
    body = dto['current_observation']['text']
    assert ('当たり前' in body) == (count > 0) and ('ご自身の時間' in body) == (count == 2)
    assert '予定を確認' not in body


@pytest.mark.parametrize('action', ['上司が今週は残業できないと伝えた', '上司にありがとうと伝えたかった',
                                    '同僚にありがとうと友人に伝えた', '母にありがとうと伝えなかった',
                                    '母にありがとうと伝えたと聞いた', '「ありがとう」と父が言った'])
def test_never_assume_an_unspoken_or_quoted_message(action):
    assert not words.said(action)
    assert not words.experience('やっと言えた', action)


def test_preserve_a_clear_natural_draft_and_ignore_a_misbound_answer():
    source = {'current': dict(memo='やっと言えた。', memo_action=_SAID, category=['仕事'], emotions=['平穏'],
                              emotion_details=[dict(type='平穏', strength='medium')])}
    draft = '今週は残業できないと、上司にやっと言えたのですね。ほっとしましたね。'
    assert words.receive(source, draft) == draft
    assert words.receive(dict(source, current_answers=[dict(text=_ANSWERS[0], ai_question_context='別の質問')]), draft) is None
    assert words.receive(dict(source, interpretation_corrections=['訂正']), draft) is None


@pytest.mark.parametrize('memo,action,mood', [('間に合った', '', '悲しみ'), ('最後までできた', '初めて一人でパンを焼いた', '不安'),
                                               ('間に合わなかった', '', '平穏'), ('ほっとした', '締切の5分前に資料を送信した', '怒り')])
def test_do_not_lead_the_model_towards_a_different_feeling(memo, action, mood):
    source = {'current': dict(memo=memo, memo_action=action, category=['仕事'], emotions=[mood],
                              emotion_details=[dict(type=mood, strength='medium')])}
    assert words.messages(source) is None
    assert words.receive(source, None) is None
