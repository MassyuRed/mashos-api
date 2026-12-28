"""Exercise the issued questions, answering, withdrawal of context and rereading."""
from datetime import datetime, timedelta, timezone

import pytest

import kokoro_weather_service as kokoro
from cocolon_meaning_experience_engine import mixed_relief as relief
from cocolon_meaning_experience_engine import spoken_words as words
from test_emlis_kokoro_first_response import record
from test_emlis_receiving_news import _start, _continue, answer, run
from test_emlis_receiving_news import qdb as qdb, natural_questions as natural_questions


def fields(memo='ほっとしたけど、寂しい。', event='友達との食事が中止になった。', category='人間関係', calm=True):
    return dict(memo=memo, memo_action=event, category=[category], emotions=['平穏', '悲しみ'],
                emotion_details=[dict(type='平穏', strength='strong' if calm else 'weak'),
                                 dict(type='悲しみ', strength='weak' if calm else 'strong')])


CASES = [
    (fields(), '今日はゆっくり休めるからです。', '久しぶりに話したかったです。', '来週、改めて誘いたいです。',
     'お友達', 'また会う'),
    (fields('寂しい。でも、ほっとした。', '発表が終わった。', '仕事', False),
     'みんなで準備する時間がなくなるからです。', '無事に終わったからです。', 'また一緒に何か作りたいです。',
     'お仕事', '時間'),
    (fields('安心したけど、少しさびしい。', '発表が終わった。', '学習'),
     '緊張から解放されたからです。', 'もうみんなに会えないからです。', 'また集まりたいです。', '勉強', '皆さん'),
    (fields('少しほっとした。でも寂しい。', '友人との旅行がなくなった。', '人間関係', False),
     '出費を抑えられるからです。', '一緒に過ごしたかったからです。', 'まだわかりません。', 'ご友人', 'また会う'),
    (fields('寂しいけど、ほっとした。', '最後の授業が終わった。', '学習', False),
     '先生に会えなくなるからです。', '最後までやり切れたからです。', '先生にお礼を伝えたいです。', '授業', '先生'),
    (fields('寂しいけど、ほっとした。', '同僚とのランチが延期になりました。', '仕事', False),
     'ゆっくり話したかったからです。', '時間が取れるからです。', '別の日に誘いたいです。', '同僚', 'また会う'),
    (fields('ほっとしたけど、さみしい。', 'プロジェクトが終わった。', '仕事'),
     '締め切りに間に合ったからです。', 'チームが解散するからです。', 'また一緒に働きたいです。', 'お仕事', '皆さん'),
]


@pytest.mark.parametrize('tier,count', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('case', CASES)
def test_both_reactions_keep_their_own_answers(natural_questions, qdb, monkeypatch, tier, count, case):
    current, first, second, future, where, topic = case
    user, key, owner, dto = _start(qdb, natural_questions, monkeypatch, tier, current)
    prompts = []
    for i, reply in enumerate((first, second, future)[:count]):
        if i:
            dto = _continue(owner, user, dto)
        assert dto['state'] == 'AWAITING_ANSWER' and not dto['current_observation']
        prompt = dto['pending_question']['text']
        assert prompt.endswith('？') and prompt not in prompts
        if i == 2:
            assert topic in prompt
        elif i == 0:
            assert ('寂し' in prompt) == current['memo'].startswith('寂しい')
        prompts.append(prompt)
        dto = run(answer(owner, user, dto, reply, f'answer-ending-{i}'))
    assert dto == run(owner.get(user, key))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == count and not dto['can_continue']
    body = dto['current_observation']['text']
    assert where in body and '嫌われた' not in body
    assert ('少し寂し' if current['emotion_details'][1]['strength'] == 'weak' else 'とても寂し') in body
    for i, reply in enumerate((first, second, future)):
        phrase = reply.removesuffix('。').removesuffix('です').removesuffix('から')
        if reply.startswith('まだ'):
            phrase = 'まだはっきりしない'
        assert (phrase in body) == (i < count)
    if tier == 'plus' and first.endswith('たかったからです。'):
        assert '話したかっただけに、同僚とのランチが延期になってとても寂しい' in body
    if not count:
        assert body.count('。') <= 2


@pytest.mark.parametrize('n', range(3))
def test_skip_does_not_supply_the_missing_answer(natural_questions, qdb, monkeypatch, n):
    current, first, second, *_ = CASES[0]
    user, key, owner, dto = _start(qdb, natural_questions, monkeypatch, 'premium', current)
    for i, reply in enumerate((first, second)[:n]):
        dto = run(answer(owner, user, dto, reply, f'mixed-{i}'))
        dto = _continue(owner, user, dto)
    dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                           expected_revision=dto['revision'], idempotency_key=f'skip-end-{n}'))
    assert dto == run(owner.get(user, key)) and not dto['can_continue']
    body = dto['current_observation']['text']
    assert ('休める' in body) == (n > 0)
    assert ('話したかった' in body) == (n > 1)
    assert '誘いたい' not in body


@pytest.mark.parametrize('invalid', [
    fields('母がほっとしたけど、寂しい。'), fields('ほっとしたけど、寂しくはない。'),
    fields('少しほっとしたけど、寂しい。'), fields(event='もし発表が終わったら。'),
    fields(event='先生が「発表が終わった」と言った。'), dict(fields(), emotions=['平穏']),
    dict(fields(), emotion_details=[]),
])
def test_ambiguous_or_conflicting_reactions_keep_full_writer(invalid):
    assert not relief.messages({'current': invalid})
    assert not relief.receive({'current': invalid}, '締め切りに間に合いましたね。')


def test_draft_can_keep_two_sentences_but_not_reverse_strengths_or_add_a_reason():
    source = dict(current=fields())
    draft = 'お友達との食事が中止になったんですね。とてもほっとした気持ちと、少し寂しい気持ちが混ざっているんですね。'
    assert relief.receive(source, draft + '雨のせいですね。') == draft
    reverse = draft.replace('少し', 'とても').replace('とてもほっと', '少しほっと')
    assert '少し寂しい' in relief.receive(source, reverse)
    assert not relief.receive(dict(source, interpretation_corrections=['change']), draft)
    assert not relief.receive(dict(source, current_answers=[dict(text='休めるからです。', ai_question_context='いつですか？')]), draft)
    assert not relief.receive(dict(source, user_frame_feedback=['other']), draft)


def test_matching_prior_event_and_setting_only_and_no_more_questions_if_uncertain():
    current = fields()
    prior = fields()
    source = dict(current=current, past_user_records=[dict(original=prior)])
    assert '前にお友達' in relief.receive(source, None)
    prior['category'] = ['仕事']
    assert '前に' not in relief.receive(source, None)
    scene = relief.experience(current['memo'][:-1], current['memo_action'][:-1])
    assert not words.prompt(scene, words.rows(scene, ['まだわかりません。']))
    for answer_text in ('母が話したかったからです。', '母が言ったからです。', '訂正、休めるからです。', '友人が話したかったそうです。'):
        assert not words.rows(scene, [answer_text])


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_hide_previous_record_removes_only_the_comparison(natural_questions, qdb, monkeypatch, tier):
    current, first, second, future, *_ = CASES[0]
    import json
    from test_emlis_receiving_news import _input, _replay
    user, key = _input(natural_questions, qdb, tier, current['memo'], current['memo_action'],
                       current['category'], '平穏', 'strong')
    qdb.query('update public.emotions set emotions=$2, emotion_details=$3 where id=$1',
              [key, current['emotions'], json.dumps(current['emotion_details'])])
    owner = _replay(monkeypatch, 'ほっとしたのですね。', [])
    now = (datetime.now(kokoro.JST) - timedelta(days=1)).replace(hour=12, minute=0, second=0, microsecond=0)
    qdb.query('update public.emotions set created_at=$2 where id=$1',
              [key, now.astimezone(timezone.utc).replace(tzinfo=None).isoformat()])
    today = {**record(user, now, {'平穏': 'strong', '悲しみ': 'weak'}), 'id': key}
    previous = record(user, now - timedelta(hours=2), {'悲しみ': 'strong', '平穏': 'weak'})

    async def fetch(uid, start, end, clock, **kwargs):
        return [row for row in (today, previous) if not row['is_secret']]

    monkeypatch.setattr(kokoro, '_fetch_live_weather_rows', fetch)
    owner.kokoro_comparison_source = kokoro.build_emlis_kokoro_comparison
    dto = run(owner.start(user, key))
    for i, response in enumerate((first,) if tier == 'plus' else (first, second, future)):
        if i:
            dto = _continue(owner, user, dto)
        dto = run(answer(owner, user, dto, response, f'compare-ending-{i}'))
    body = dto['current_observation']['text']
    assert '悲しみは弱く' in body and '穏やかな気持ちは強く' in body
    assert dto == run(owner.get(user, key))
    previous['is_secret'] = True
    assert run(owner.get(user, key))['current_observation']['text'] == body.split('\n\n')[0]
