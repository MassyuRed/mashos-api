"""The same real action leaves room for different answers and concerns."""
import pytest

from cocolon_meaning_experience_engine import emlis_question as q
from cocolon_meaning_experience_engine.natural_reply import _weighing_response
from test_emlis_preparation_voice import (
    consent as consent, natural_questions as natural_questions, qdb as qdb,
    test_limited_check_and_each_answer_survive_reopen as _exercise,
)


CASES = [
    ('来週の美術館に行くかまだ迷っています。','念のため、開館時間を確認しました。','趣味','喜び','medium',
     '念のため、開館時間を確認した','うれしい',('混雑が気になります。','ゆっくり作品を見たいです。','自分のペースです。'),('混雑が気に','ゆっくり作品を見たい','ご自身のペース')),
    ('来週の美術館に行くかまだ迷っています。','念のため、開館時間を確認しました。','趣味','喜び','medium',
     '念のため、開館時間を確認した','うれしい',('入場料が気になります。','じっくり絵を見たいです。','予算です。'),('入場料が気に','じっくり絵を見たい','予算')),
    ('今返事をするか明日にするか悩んでいます。','念のためにメールを読み返しました。','人間関係','不安','medium',
     '念のためにメールを読み返した','不安',('相手の都合が気になります。','丁寧に返事をしたいです。','丁寧さです。'),('相手の都合','丁寧に返事をしたい','丁寧さ')),
    ('今返事をするか明日にするか悩んでいます。','念のためにメールを読み返しました。','人間関係','不安','medium',
     '念のためにメールを読み返した','不安',('文面が気になります。','落ち着いて返信したいです。','正確さです。'),('文面が気に','落ち着いて返信したい','正確さ')),
    ('帰りは歩くかバスにするか迷っています。','ひとまず、バスの時刻表をざっと確認しました。','生活','不安','strong',
     'ひとまず、バスの時刻表をざっと確認した','とても不安',('疲れが気になります。','早く帰りたいです。','体力です。'),('疲れが気に','早く帰りたい','体力')),
    ('帰りは歩くかバスにするか迷っています。','ひとまず、バスの時刻表をざっと確認しました。','生活','不安','weak',
     'ひとまず、バスの時刻表をざっと確認した','少し不安',('雨が心配です。','濡れずに帰りたいです。','安全に着くことです。'),('雨が心配','濡れずに帰りたい','安全に着くこと')),
]


@pytest.mark.parametrize('case', CASES)
@pytest.mark.parametrize('tier,count', [('free', 0), ('plus', 1), ('premium', 3)])
def test_actual_check_does_not_answer_the_question(
        natural_questions, qdb, monkeypatch, consent, case, tier, count):
    _exercise(natural_questions, qdb, monkeypatch, consent, case, tier, count)


def _spoken(case, count):
    memo, action, _, mood, strength, _, _, answers, _ = case
    scene = q.pending_experience(memo, action)
    return _weighing_response(scene, answers[:count],
                              dict(memo=memo, memo_action=action, emotions=[mood],
                                   emotion_details=[dict(type=mood, strength=strength)]))


@pytest.mark.parametrize('index,left,right', [
    (0,'人の少ない時間','予算'),
    (2,'丁寧さ','正確さ'),
    (4,'体力','足元'),
])
def test_follow_depends_on_what_matters_even_when_the_action_is_the_same(index, left, right):
    a, b = CASES[index:index+2]
    assert a[:2] == b[:2]
    for case, wanted, absent in ((a, left, right), (b, right, left)):
        answer = _spoken(case, 3)
        assert wanted in answer.split('。')[-2] and absent not in answer
        free = _spoken(case, 0)
        assert len(free) <= 110 and free.count('。') <= 2 and wanted not in free
        assert '前向き' not in free and '決めました' not in free
        assert case[6] in free
    if a[4] == b[4]:
        assert _spoken(a, 0) == _spoken(b, 0)
    assert _spoken(a, 1).split('。')[-2] != _spoken(b, 1).split('。')[-2]


@pytest.mark.parametrize("action", [
    "念のため、姉が開館時間を確認しました。", "念のため、開館時間を確認しませんでした。",
    "念のため開館時間を確認するつもりです。", "開館時間をざっと確認したと聞いた。",
    "念のため開館時間を確認した。行くことに決めた。",
])
def test_never_change_who_did_what(action):
    assert not q.pending_experience(CASES[0][0], action)


def test_old_wish_reopens_with_the_right_concern():
    for case in (CASES[1], CASES[3]):
        scene = q.pending_experience(*case[:2])
        answers = case[-2][:1]
        rows = q.weighing_steps(scene, answers)
        previous = q._everyday_followup(scene, rows)
        old = q._preparation_followup(scene, rows, previous)
        assert q.schedule_prompt(scene, answers, issued_prompt=old[1]) == old
        assert q.schedule_prompt(scene, answers) != old


@pytest.mark.parametrize('tier,count', [('plus', 1), ('premium', 3)])
def test_chart_can_change_the_follow_without_becoming_the_cause(
        natural_questions, qdb, monkeypatch, consent, tier, count):
    from datetime import datetime, timedelta, timezone

    import kokoro_weather_service as weather
    from test_emlis_combined_answer_reception import _replay, answer, run
    from test_emlis_kokoro_first_response import record
    from test_emlis_preparation_voice import _continue, _input

    memo, action, category, mood, strength, _, _, answers, _ = CASES[2]
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], mood, strength)
    consent(user)
    before = (datetime.now(weather.JST) - timedelta(days=1)).replace(hour=13, minute=0, second=0, microsecond=0)
    current = {**record(user, before, {mood: strength}), 'id': key}
    earlier = record(user, before - timedelta(hours=2), {mood: 'strong'})
    qdb.query("update public.emotions set created_at=$2 where id=$1",
              [key, before.astimezone(timezone.utc).replace(tzinfo=None).isoformat()])

    async def fetch(user_id, start, end, now, *, record_id=None, recent_limit=None, current_id=None, **kwargs):
        assert user_id == user and current_id == key
        return [row for row in (current, earlier) if not row['is_secret']]

    monkeypatch.setattr(weather, '_fetch_live_weather_rows', fetch)
    calls = []
    service = _replay(monkeypatch, 'メールを読んで安心しましたね。', calls)
    service.kokoro_comparison_source = weather.build_emlis_kokoro_comparison
    dto = run(service.start(user, key))
    for index in range(count):
        if index:
            dto = _continue(service, user, dto)
        dto = run(answer(service, user, dto, answers[index], f'chart-answer-{index}'))
    assert dto == run(service.get(user, key)) and dto['state'] == 'COMPLETED'
    body = dto['current_observation']['text']
    assert 'そのときより' in body and '弱' in body and '相手の都合' in body
    assert '記録していました' not in body and 'おかげ' not in body and '安心しました' not in body
    assert ('丁寧さ' in body) is (count == 3)
    earlier['is_secret'] = True
    base = run(service.get(user, key))['current_observation']['text']
    assert len(calls) == 1 and 'そのときより' not in base and '相手の都合' in base
    assert ('丁寧さ' in base) is (count == 3)


def test_same_check_cannot_diagnose_why_someone_is_anxious():
    joy = CASES[0]
    worry = (*joy[:3], '不安', 'strong', *joy[5:])
    assert 'うれし' in _spoken(joy, 0)
    text = _spoken(worry, 0)
    assert 'とても不安' in text and '急いで' in text
    assert all(word not in text for word in ('うれし', '混雑', '入場料', '決めました'))


@pytest.mark.parametrize('tier,count', [('plus', 1), ('premium', 3)])
def test_past_check_does_not_repeat_the_relative_date(
        natural_questions, qdb, monkeypatch, consent, tier, count):
    from test_emlis_combined_answer_reception import _replay, answer, run
    from test_emlis_natural_reply_application import insert_past
    from test_emlis_preparation_voice import _continue, _input

    memo, action, category, mood, strength, _, _, answers, _ = CASES[0]
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], mood, strength)
    consent(user)
    previous = insert_past(qdb, user, memo)
    qdb.query("update public.emotions set category=$2, memo_action=$3 where id=$1",
              [previous, [category], 'ひとまず、入場料を調べました。'])
    service = _replay(monkeypatch, 'もう行くことにしたのですね。', [])
    result = run(service.start(user, key))
    for index in range(count):
        if index:
            result = _continue(service, user, result)
        result = run(answer(service, user, result, answers[index], f'past-check-{index}'))
    assert result == run(service.get(user, key))
    body = result['current_observation']['text']
    assert '前に調べたのは入場料でしたね。' in body
    assert body.count('来週') == 1 and '前に来週' not in body
    assert '今回は念のため、開館時間を確認した' in body
    assert '混雑' in body and ('ご自身のペース' in body) is (count == 3)
