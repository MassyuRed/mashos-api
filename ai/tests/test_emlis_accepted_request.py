"""Follow the writer’s expectation without turning it into an outcome."""
from datetime import UTC, datetime, timedelta

import pytest

import kokoro_weather_service as weather
from cocolon_meaning_experience_engine import accepted_request as requests
from test_emlis_combined_answer_reception import _replay, answer, run
from test_emlis_kokoro_first_response import record
from test_emlis_natural_reply_application import insert_past
from test_emlis_preparation_voice import _continue, _input
from test_emlis_preparation_voice import consent as consent  # noqa: PLC0414
from test_emlis_preparation_voice import natural_questions as natural_questions  # noqa: PLC0414
from test_emlis_preparation_voice import qdb as qdb  # noqa: PLC0414


_WORK = '同僚に追加の作業を頼まれ、引き受けた。'
_WORRY = '断れば頼りにされなくなると思った。でも、今日は自分の作業を先に終えたかった。'
_JOY = '自分の得意なことで役に立てるのがうれしい。'
_ANSWERS = ('前に断ったあと、しばらく頼まれなかったからです。',
            '今日中に自分の作業を終えたかったです。', '先に締め切りを確認してから返事をしたいです。')
_DRAFT = '不安を乗り越えて引き受けたんですね。'


@pytest.mark.parametrize('previous_category', ['仕事', '趣味'], ids=['same','other'])
@pytest.mark.parametrize('tier,count', [('plus',1),('premium',3)])
def test_request(natural_questions, qdb, monkeypatch, consent, tier, count, previous_category):
    memo, action, strength, answers = _WORRY, _WORK, 'strong', _ANSWERS
    user, key = _input(natural_questions, qdb, tier, memo, action, ['仕事'], '不安', strength)
    consent(user)
    previous = insert_past(qdb, user, _JOY, days=3)
    assert 'code' not in qdb.query('update public.emotions set category=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1',
                                   [previous, [previous_category], _WORK, ['喜び'], '[{"type":"喜び","strength":"medium"}]'])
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

    assert 'よりもその気持ちを強く' in body and 'よりもその気持ちを強く' not in restored
    for text in (body, restored):
        assert ('得意なこと' in text) == (previous_category == '仕事')
        assert 'しばらく頼まれなかった' in text and '頼りにされなくなると思った' in text
        assert 'とても不安' in text and '乗り越え' not in text
        assert ('締め切り' in text) == (tier == 'premium')


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('memo,feeling,degree,answers,opening,last', [
    (_WORRY, '不安', 'strong', _ANSWERS, 'きっかけ', '締め切り'),
    (_JOY, '喜び', 'medium', ('資料作りです。', '相手の負担を減らせたからです。'), '得意', '負担を減らせた'),
    ('ちょっと気がかり。', '不安', 'weak',
     ('自分の作業が間に合うか気になります。', '半分まで進めたいです。', '期限です。'), 'どんなこと', '期限'),
    ('本当は自分の作業を先に終えたかった。', '悲しみ', 'medium',
     ('相手を待たせたくなかったからです。', '1時間確保したかったです。', '次は事情を説明したいです。'),
     '決め手', '事情を説明'),
], ids=['fear', 'joy', 'time', 'wish'])
def test_same_choice_has_different_meanings(natural_questions, qdb, monkeypatch, tier, limit,
                                            memo, feeling, degree, answers, opening, last):
    user, key = _input(natural_questions, qdb, tier, memo, _WORK, ['仕事'], feeling, degree)
    calls = []
    owner = _replay(monkeypatch, _DRAFT, calls)
    dto = run(owner.start(user, key))
    prompts = []
    for i, response in enumerate(answers[:limit]):
        if i:
            dto = _continue(owner, user, dto)
        assert dto == run(owner.get(user, key)) and not dto['current_observation'] and not calls
        prompt = dto['pending_question']['text']
        assert prompt.endswith('？') and prompt not in prompts
        assert i or opening in prompt
        prompts.append(prompt)
        dto = run(answer(owner, user, dto, response, f'answer-{i}'))
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == min(limit, len(answers))
    assert not dto['can_continue']
    body = dto['current_observation']['text']
    assert '乗り越え' not in body and '引き受け' in body
    assert ('うれし' if feeling == '喜び' else '悲し' if feeling == '悲しみ' else '不安') in body
    assert (last in body) == (tier == 'premium')
    if tier == 'free':
        assert body.count('。') <= 2


@pytest.mark.parametrize('memo,action,category,mood,strength,answer_text,marker', [
    ('今日は楽しかった。', '友人と久しぶりに陶芸をした。', '趣味', '喜び', 'medium', '', '陶芸'),
    ('今日は疲れた。', '会議が続いて休めなかった。', '仕事', '悲しみ', 'medium', '', '休めなかった'),
    ('今日は少し心配。', '明日の発表で初めて司会を担当する。', '仕事', '不安', 'weak', '', '初めて司会'),
    ('やっと終わった。', '', '学習', '平穏', 'strong', '卒業論文を書き終えました。', 'ほっと'),
    ('やっと終わった。', '', '仕事', '喜び', 'medium', '資料の作成が終わりました。', 'うれし'),
    ('今はちょっと心配。', '', '仕事', '不安', 'weak', '明日の発表が気になっています。', '明日の発表'),
    ('今はちょっと心配。', '', '健康', '不安', 'weak', '明日の検査が気になっています。', '明日の検査'),
], ids=['hobby', 'meetings', 'future', 'relief', 'joy', 'presentation', 'exam'])
@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_short_state(natural_questions, qdb, monkeypatch, tier, memo, action, category, mood, strength, answer_text, marker):
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], mood, strength)
    owner = _replay(monkeypatch, '大きな壁を越えたのですね。', [])
    dto = run(owner.start(user, key))
    ask = bool(answer_text and tier != 'free')
    if ask:
        question = dto['pending_question']['text']
        assert ('勉強' if category == '学習' else category) in question
        dto = run(answer(owner, user, dto, answer_text, 'specific-event'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == int(ask)
    assert dto == run(owner.get(user, key))
    text = dto['current_observation']['text']
    assert '大きな壁' not in text and '中程度' not in text
    if action or ask:
        assert marker in text


@pytest.mark.parametrize('action', ['友人が同僚に仕事を頼まれ、引き受けた', '同僚に仕事を頼まれ、断った',
                                    '同僚に仕事を頼まれ、引き受けなかった', '同僚に仕事を頼まれ、引き受けるか考えた'])
def test_no_assumed_acceptance(action):
    assert not requests.experience(_WORRY.rstrip('。'), action)


def test_start_is_not_completion_and_the_past_does_not_change():
    scene = requests.experience(_WORRY.rstrip('。'), _WORK.rstrip('。'))
    answers = requests.rows(scene, [_ANSWERS[0], '今日中に自分の作業に取りかかりたいです。'])
    text = requests._reply(scene, answers, 'とても', '不安', '')
    assert '今日中にご自身の作業に取りかかりたい' in text
    assert '今日中にご自身の作業を先に終えたかった' not in text
    for phrase in ['同僚から追加の作業を頼まれたけれど、引き受けなかったのですね。とても不安ですね。',
                   '同僚から追加の作業を引き受けたのですね。とても不安を乗り越えたんですね。']:
        assert not requests._grounded_draft(scene, [], 'とても', '不安', phrase)
