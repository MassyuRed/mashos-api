"""Reasons for relief and loss must stay with their own question and actor."""
from datetime import datetime, timedelta, timezone

import pytest
import kokoro_weather_service as kokoro
from test_emlis_kokoro_first_response import record

from cocolon_meaning_experience_engine import declined_invitation as invitations
from test_emlis_mixed_relief import fields
from test_emlis_receiving_news import _start, _continue, answer, run
from test_emlis_receiving_news import qdb as qdb, natural_questions as natural_questions


CASES = [
    (fields(event='友達からの食事の誘いを断った。'),
     ('今夜はゆっくり休めるからです', '久しぶりに会いたかったからです', '来週はこちらから誘いたいです'),
     ('休める', '会いたかった', '誘える'), ('ほっと', '寂し', '会えたら')),
    (fields('少し寂しかったけど、ほっとした。', '先輩に誘われたけど、今回は断った。', '仕事'),
     ('話したいことがあったからです', '無理せずに済むからです', 'まだ決めていません'),
     ('話したいこと', '無理せずに済む', 'まだ決めていない'), ('寂し', 'ほっと', 'これから')),
    (fields('安心したけれど、寂しい。', '友達の誘いを断った。'),
     ('一人で休めるから。でも、友達に会いたかったから寂しいです', '別の日に会いたいです'),
     ('一人で休める', '別の日に会える'), ('安心', '会えたら')),
    (fields('ゆっくり休めるのでほっとしたけど、少し寂しい。', '友人とのランチを断った。'),
     ('相談したいことがあったから', '明日電話したいです'),
     ('相談したいこと', '明日電話で'), ('寂し', '相談')),
    (fields('寂しいけど、少しほっとした。', '誘いを断った。', '趣味', False),
     ('まだ分かりません',), ('まだはっきりしない',), ('寂し',)),
]


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('case', CASES)
def test_answer_only_once_and_read_again(natural_questions, qdb, monkeypatch, tier, limit, case):
    current, answers, content, topics = case
    user, key, svc, dto = _start(qdb, natural_questions, monkeypatch, tier, current)
    for i, response in enumerate(answers[:limit]):
        if i:
            dto = _continue(svc, user, dto)
        assert not dto['current_observation'] and dto == run(svc.get(user, key))
        assert topics[i] in dto['pending_question']['text']
        dto = run(answer(svc, user, dto, response, f'invitation-{i}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == min(limit, len(answers))
    assert not dto['can_continue'] and dto == run(svc.get(user, key))
    body = dto['current_observation']['text']
    assert '寂し' in body and ('安心' in body or 'ほっと' in body)
    assert '嫌われた' not in body and '電話せる' not in body and '？' not in body
    if not limit:
        assert body.count('。') <= 2
    if '友達に会いたかった' in answers[0]:
        assert ('お友達に会いたかった' in body) == bool(limit)
    for i, fragment in enumerate(content):
        assert (fragment in body) == (i < limit)


@pytest.mark.parametrize('index', range(3))
def test_skip_after_any_number_of_answers(natural_questions, qdb, monkeypatch, index):
    current, answers, content, _ = CASES[0]
    user, key, svc, dto = _start(qdb, natural_questions, monkeypatch, 'premium', current)
    for i, response in enumerate(answers[:index]):
        dto = run(answer(svc, user, dto, response, f'answer-{i}'))
        dto = _continue(svc, user, dto)
    dto = run(svc.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                         expected_revision=dto['revision'], idempotency_key=f'skip-{index}'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and dto == run(svc.get(user, key))
    for i, fragment in enumerate(content):
        assert (fragment in dto['current_observation']['text']) == (i < index)


@pytest.mark.parametrize('bad_action', [
    '母が誘いを断った', '兄は練習を休んだ', '誘いを断られた', '勉強会を欠席したら', '誘いを断ったわけではない',
    '誘いを断ったと父が言った', '友人の誘いを断ったあと考え直した', '誘いを断りたい',
])
def test_no_refusal_is_inferred(bad_action):
    assert not invitations.read(fields(event=bad_action))


@pytest.mark.parametrize('reply', [
    '母が休めるから', '彼が安心したから', '一人で休めないから', '訂正、母の話です', 'たぶん休めるから',
    '一人で休めるから。でも、母が友達に会いたかったから寂しいです', '会いたかったから', '今夜は休めると聞いた',
])
def test_dont_guess_which_feeling_or_whose_reason(reply):
    scene = invitations.experience('安心したけれど、寂しい', '友達の誘いを断った')
    assert not invitations.rows(scene, [reply])
    assert not invitations.rows(scene, ['まだ分かりません', reply])
    assert not invitations.rows(scene, ['休めるから', '会いたかったから', '母に休みたい'])


def test_asked_only_for_unexplained_feelings_and_same_category_history():
    action = '母に夕食に誘われたけど断った'
    memo = '休めてほっとしたけど、寂しい'
    current = fields(memo, action, '仕事')
    question = invitations.experience(memo, action).prompt
    assert 'お母さんからの夕食の誘い' in question and '寂し' in question and 'ほっと' not in question
    assert not invitations.experience('休めてほっとしたけど、会えなくて寂しい', action)
    source = dict(current=current, current_answers=[dict(ai_question_context=question, text='久しぶりに母に会いたかった')])
    assert '休めたこと' in invitations.receive(source, '') and 'お母さんに会いたかった' in invitations.receive(source, '')
    assert invitations._hope('今度は父に会いたい', '') == '今度はお父さんに会えるといいですね。'
    old = fields('ほっとしたけど、寂しい', action, '仕事')
    source['past_user_records'] = [dict(original=old)]
    assert '前に' in invitations.receive(source, '')
    old['category'] = ['趣味']
    assert '前に' not in invitations.receive(source, '')
    source['current_answers'][0]['ai_question_context'] = 'ほっとしたのはなぜですか？'
    assert not invitations.receive(source, '') and not invitations.messages(source)


@pytest.mark.parametrize('category,expected', [
    (['仕事', '人間関係'], 'お仕事'), (['趣味'], '趣味'), (['学習'], '勉強'), (['趣味', '仕事'], None),
])
def test_environment_is_not_a_reason_or_a_named_person(category, expected):
    current = dict(fields(event='誘いを断った'), category=category)
    body = invitations.receive(dict(current=current), '上司が残念がっています。')
    assert '上司' not in body and 'ので' not in body
    assert expected in body if expected else all(k not in body for k in category)
    current['emotion_details'][0]['strength'] = 'unknown'
    assert not invitations.read(current)


def test_both_feelings_already_explained_do_not_force_questions():
    action = '練習を休むことにした'
    memo = '一人の時間が取れるからほっとしたけど、みんなと一緒に練習したかったから寂しい'
    current = fields(memo, action, '趣味')
    assert not invitations.experience(memo, action)
    text = invitations.receive(dict(current=current), 'あなたには休養が必要です。')
    assert '一人の時間が取れる' in text and 'みんなと一緒に練習したかった' in text
    assert '必要' not in text and '？' not in text and text.count('。') <= 2
    for key in ('interpretation_corrections', 'prior_answers', 'user_frame_feedback', 'watashi_map_reception'):
        assert invitations.receive({'current': current, key: ['superseded']}, '') is None


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_hide_previous_record_after_a_declined_invitation(natural_questions, qdb, monkeypatch, tier):
    current, (first, second, future), *_ = CASES[0]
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
