"""The same words can lead to very different reactions and wishes."""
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



_SENT = '上司に「無理なら断ってもいいよ」と言われた。'
_PENDING = 'かえって断りづらくなった。'
_BEFORE = 'ほっとした。'
_ANSWERS = ('断ったら期待を裏切る気がしたからです。', '頼りにしてほしいです。', 'できる範囲だけ引き受けたいです。')
_EASE = ('自分で決めていいと思えたからです。', '家族との時間です。', '今回は断りたいです。')
_SUPPORT = ('一人で抱えなくていいと思えたからです。', '資料の確認です。', '明日相談したいです。')
_DRAFT = '中程度の不安があります。本来は安心できるはずです。上司があなたを無視している証拠です。'


@pytest.mark.parametrize('previous_category', ['仕事', '趣味'], ids=['same','other'])
@pytest.mark.parametrize('tier,count', [('plus',1),('premium',3)])
def test_request(natural_questions, qdb, monkeypatch, consent, tier, count, previous_category):
    memo, action, strength, answers = _PENDING, _SENT, 'strong', _ANSWERS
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
        assert '期待を裏切る気がした' in text and text.count('断ってもいいよ') == 1
        assert ('できる範囲' in text and '頼りにしてほしい' in text) == (tier == 'premium')
        assert '無視' not in text and '中程度' not in text


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('memo,action,mood,category,answers,first,last', [
    (_PENDING, _SENT, '不安', '仕事', _ANSWERS, '期待', 'できる範囲'),
    ('ほっとした。', _SENT, '平穏', '仕事', _EASE, '自分で決め', '家族との時間'),
    ('ほっとした。', '先輩から「いつでも相談してね」と言われた。', '平穏', '仕事', _SUPPORT, '一人で', '明日'),
    ('うれしかった。', '同僚に「手伝おうか」と言われた。', '喜び', '仕事', _SUPPORT, '一人で', '明日'),
    ('困った。', '同僚に「手伝おうか」と言われた。', '不安', '仕事',
     ('自分のペースで進めたいからです。','自分で考える時間です。','少し待ってほしいです。'), 'ペース', '待ってほしい'),
    ('寂しい。', '姉の引っ越しを手伝った。', '悲しみ', '人間関係', ('会える日が減るからです。',), '会える日', ''),
], ids=['decline', 'relief', 'reassurance', 'gratitude', 'pace', 'move'])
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
    assert '中程度' not in body and '無視' not in body and 'はず' not in body
    assert (first in body) == (limit > 0)
    if last:
        assert (last in body) == (limit == 3)
    if tier == 'free':
        assert body.count('。') <= 2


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
    assert ('期待' in text) == (count > 0)
    assert ('頼り' in text) == (count == 2)
    assert 'できる範囲' not in text and '無視' not in text


def test_free_keeps_generated_words_if_grounded():
    source = {'current': dict(memo=_BEFORE, memo_action=_SENT, category=['仕事'], emotions=['平穏'],
                              emotion_details=[dict(type='平穏', strength='medium')])}
    draft = '「無理なら断ってもいいよ」という上司の言葉に、ほっとしたのですね。'
    assert words.receive(source, draft) == draft
    for extra in ('本当は休みたかったんですね。', '断れたんですね。', '安心するはずです。'):
        assert words.receive(source, draft + extra) != draft + extra
    source['current_answers'] = [dict(text=_EASE[0], ai_question_context='無関係な質問です。')]
    assert words.receive(source, draft) is None
    source['current_answers'] = []
    source['interpretation_corrections'] = ['いいえ。']
    assert words.receive(source, draft) is None


@pytest.mark.parametrize('memo,action,mood,strength', [
    (_PENDING, _SENT, '喜び', 'medium'),
    ('少しほっとした。', _SENT, '平穏', 'strong'),
    ('ほっとした。', '妹が先輩から「いつでも相談してね」と言われた。', '平穏', 'medium'),
    ('ほっとした。', '先輩から「いつでも相談してね」と言われたらいいな。', '平穏', 'medium'),
])
def test_skip_unconfirmed_speaker_or_mismatched_feeling(memo, action, mood, strength):
    from test_emlis_question_wording import choose
    _, _, q = choose(memo, action, emotion=mood, strength=strength, categories=['仕事'], tier='Q3_PREMIUM')
    assert not q or 'という言葉を聞いて' not in q.prompt_private
    source = {'current': dict(memo=memo, memo_action=action, category=['仕事'], emotions=[mood],
                              emotion_details=[dict(type=mood, strength=strength)])}
    assert words.receive(source, _DRAFT) is None


def test_a_supported_wish_can_lead_without_keeping_an_invented_outcome():
    source = {'current': dict(memo=_PENDING, memo_action=_SENT, category=['仕事'], emotions=['不安'],
                              emotion_details=[dict(type='不安', strength='medium')]), 'current_answers': []}
    scene = words.experience(_PENDING[:-1], _SENT[:-1])
    for i, answer_text in enumerate(_ANSWERS):
        prompt = scene.prompt if not i else words.prompt(scene, words.rows(scene, _ANSWERS[:i]))[1]
        source['current_answers'].append(dict(text=answer_text, ai_question_context=prompt))
    reply = words.receive(source, '「頼りにしてほしい」という思いで全て引き受けたんですね。')
    assert reply.startswith('上司に頼りにしてほしい') and '引き受けたん' not in reply
    assert '無理なら断ってもいいよ' in reply and '期待を裏切る気がした' in reply and 'できる範囲だけ' in reply
    del source['current_answers'][1:]
    assert '頼り' not in words.receive(source, '「頼りにしてほしい」と思ったんですね。')
