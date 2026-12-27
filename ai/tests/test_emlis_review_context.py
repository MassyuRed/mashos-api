"""Compare a prior review in context. A chart may be withdrawn independently."""
from datetime import UTC, datetime, timedelta

import kokoro_weather_service as weather
import pytest
from test_emlis_combined_answer_reception import _replay, answer, run
from test_emlis_kokoro_first_response import record
from test_emlis_natural_reply_application import insert_past
from test_emlis_preparation_voice import _continue, _input
from test_emlis_preparation_voice import consent as consent  # noqa: PLC0414
from test_emlis_preparation_voice import natural_questions as natural_questions  # noqa: PLC0414
from test_emlis_preparation_voice import qdb as qdb  # noqa: PLC0414


@pytest.mark.parametrize('memo,action,prior,focus,answers,last,strength,direction', [
    ('原稿を仕上げたいのに、なかなか取りかかれない。', 'さっき、資料を見直しました。',
     'ひとまず、提出期限を確認しました。', '書き出し',
     ('書き出しが気になります。', '一行だけ書きたいです。', 'わかりやすさです。'), 'わかりやすさ', 'strong', '強く'),
    ('今返事をするか明日にするか悩んでいます。', '返事の下書きを見直しました。',
     '念のためにメールを読み返しました。', '文面',
     ('文面が気になります。', '丁寧に返事をしたいです。', '正確さです。'), '正確さ', 'weak', '弱く'),
], ids=['writing', 'reply'])
@pytest.mark.parametrize('previous_category', ['仕事', '趣味'], ids=['same', 'other'])
@pytest.mark.parametrize('tier,count', [('plus', 1), ('premium', 3)])
def test_chart_can_be_revoked_without_losing_the_answer_or_matching_prior_review(
        natural_questions, qdb, monkeypatch, consent, tier, count, previous_category,
        memo, action, prior, focus, answers, last, strength, direction):
    user, key = _input(natural_questions, qdb, tier, memo, action, ['仕事'], '不安', strength)
    consent(user)
    previous = insert_past(qdb, user, memo, days=3)
    assert 'code' not in qdb.query('update public.emotions set category=$2,memo_action=$3 where id=$1',
                                   [previous, [previous_category], prior])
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
    service = _replay(monkeypatch, 'すっかり安心しましたね。', calls)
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
    assert 'そのときより' + direction in body and 'そのときより' not in restored
    marker = '提出期限' if '提出期限' in prior else 'メール'
    for visible in (body, restored):
        assert focus in visible and (last in visible) == (count == 3)
        assert (marker in visible) == (previous_category == '仕事')
        assert '今回はさっき' not in visible and '安心しました' not in visible
        if action.startswith('さっき'):
            assert 'さっき' in visible and '資料を見直した' in visible
