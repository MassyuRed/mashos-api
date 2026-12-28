"""Follow the recognition of a specific contribution all the way to reread."""
from datetime import datetime, timedelta, timezone

import pytest

import kokoro_weather_service as kokoro
from cocolon_meaning_experience_engine import recognized_work as work
from cocolon_meaning_experience_engine import spoken_words as words
from test_emlis_kokoro_first_response import record
from test_emlis_receiving_news import _input, _continue, _replay, answer, run
from test_emlis_receiving_news import qdb as qdb, natural_questions as natural_questions

_WRONG = 'すべて一人で仕上げたので、自信がつきましたね。'
CASES = [
    ('うれしかった。', '上司に資料を褒められた。', '仕事', 'strong', '図が見やすいと言ってもらえました。', '色の組み合わせを何度も変えました。', '初めて読む人にも伝わるようにしたかったです。'),
    ('嬉しい。', '先生からレポートを褒められた。', '学習', 'medium', '具体例がわかりやすいと言われました。', '身近な例を探しました。', '難しい言葉を使わずに伝えたかったです。'),
    ('少しうれしい。', '友達に写真を褒めてもらった。', '趣味', 'weak', '光の入り方です。', '時間を変えて何度も撮りました。', '朝の空気を残したかったです。'),
    ('うれしい！', '発表を褒められた。', '仕事', 'strong', '話す速さです。', '何度も録音して聞き直しました。', '聞く人が置いていかれないようにしたかったです。'),
    ('うれしい。', '発表を褒められた。', '学習', 'strong', '声の大きさです。', '教室の後ろで聞いてもらいました。', '後ろの席まで声を届けたかったです。'),
    ('嬉しかった。', '先輩に「説明がわかりやすい」と言ってもらえた。', '仕事', 'strong', '何度も練習したからです。', '説明する順番を変えました。', '結論を先に伝えたかったです。'),
    ('何度も描き直したから、うれしかった。', '先生に図を褒められた。', '学習', 'strong', '矢印の向きです。', '初めて見る人が迷わないようにしたかったです。', '次は色も工夫したいです。'),
    ('嬉しいけど、一緒に作った同僚の名前は出なかった。', '上司に企画書を褒められた。', '仕事', 'medium', '同僚も一緒に考えたことです。', '最初の案を出してくれました。', '二人で作ったと伝えたいです。'),
]
_ANCHORS = [
    ('上司', '資料', '図が見やすい', '色の組み合わせ', '初めて読む人'),
    ('先生', 'レポート', '具体例がわかりやすい', '身近な例', '難しい言葉'),
    ('お友達', '写真', '光の入り方', '時間を変えて', '朝の空気'),
    ('仕事', '発表', '話す速さ', '録音', '置いていかれない'),
    ('勉強', '発表', '声の大きさ', '教室の後ろ', '後ろの席'),
    ('先輩', '説明がわかりやすい', '何度も練習', '説明する順番', '結論を先に'),
    ('先生', '描き直した図', '矢印の向き', '迷わない', '次は色'),
    ('同僚', '企画書', '一緒に考えた', '最初の案', '二人で作った'),
]


def _thread(natural_questions, qdb, monkeypatch, index=0, tier='premium'):
    memo, event, category, level, *_ = CASES[index]
    user, key = _input(natural_questions, qdb, tier, memo, event, [category], '喜び', level)
    owner = _replay(monkeypatch, _WRONG, [])
    return user, key, owner


@pytest.mark.parametrize('tier,count', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('index', range(len(CASES)))
def test_respond_to_the_feedback_and_actual_answers(natural_questions, qdb, monkeypatch, index, tier, count):
    user, key, owner = _thread(natural_questions, qdb, monkeypatch, index, tier)
    dto = run(owner.start(user, key))
    prompts = []
    for i, response in enumerate(CASES[index][4:4 + count]):
        if i:
            dto = _continue(owner, user, dto)
        prompt = dto['pending_question']['text']
        assert prompt.endswith('？') and prompt not in prompts
        prompts.append(prompt)
        dto = run(answer(owner, user, dto, response, f'contribution-{i}'))
    assert not dto['pending_question'] and not dto['can_continue'] and dto['state'] == 'COMPLETED'
    assert dto == run(owner.get(user, key))
    body = dto['current_observation']['text'].replace('嬉し', 'うれし')
    assert all(s in body for s in _ANCHORS[index][:2 + count])
    assert not any(s in body for s in ('自信', '一人で', '報われ', 'きっと', '悔し', '不満'))
    assert ('少しうれし' if index == 2 else 'うれし') in body
    if not count:
        assert body.count('。') <= 2 and body.count('何度も描き直した') <= 1
    if index == 7:
        assert '名前' in body and '出なかった' in body
        if prompts:
            assert '名前' in prompts[0]


@pytest.mark.parametrize('count', range(3))
def test_can_finish_without_filling_in_the_remaining_steps(natural_questions, qdb, monkeypatch, count):
    user, key, owner = _thread(natural_questions, qdb, monkeypatch)
    dto = run(owner.start(user, key))
    for i, response in enumerate(CASES[0][4:4 + count]):
        dto = run(answer(owner, user, dto, response, f'contribution-{i}'))
        dto = _continue(owner, user, dto)
    dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                           expected_revision=dto['revision'], idempotency_key=f'skip-{count}'))
    assert dto == run(owner.get(user, key)) and dto['state'] == 'COMPLETED'
    body = dto['current_observation']['text']
    for i, item in enumerate(_ANCHORS[0]):
        assert (item in body) == (i < 2 + count)


def _entry(memo='うれしかった。', event='上司に資料を褒められた。', category='仕事'):
    return dict(memo=memo, memo_action=event, category=[category], emotions=['喜び'],
                emotion_details=[dict(type='喜び', strength='strong')])


@pytest.mark.parametrize('entry', [
    _entry('母がうれしかった。'), _entry('うれしくない。'), _entry('少しうれしい。'),
    _entry(event='私が上司の資料を褒めた。'), _entry(event='先生が資料を褒められた。'),
    _entry(event='上司に資料を褒められたら。'), _entry(event='同僚に資料を褒められたと聞いた。'),
    _entry(event='友人が「資料を褒められた」と言った。'), _entry(event='図を褒められた。訂正、写真。'),
    dict(_entry(), emotions=['不安']), dict(_entry(), emotion_details=[]),
])
def test_no_out_of_context_praise(entry):
    assert work.receive(dict(current=entry), _WRONG) is None


def test_qualifications_must_match_the_question_and_speaker():
    scene = work.experience('うれしかった', '上司に資料を褒められた')
    assert not words.prompt(scene, words.rows(scene, ['まだわかりません。']))
    for text in ('先生が直した。', '山本さんが考えました。', '訂正、配色を変えました。', 'もし時間があったら直した。'):
        assert not words.rows(scene, ['配色です。', text])
    current = _entry()
    assert not work.receive(dict(current=current, current_answers=[dict(text='図です。', ai_question_context='誰ですか？')]), '')
    assert not work.receive(dict(current=current, interpretation_corrections=['訂正']), '')
    assert not work.receive(dict(current=current, user_frame_feedback=['other']), '')
    assert work.read(_entry('上司に資料を褒められてうれしかった。', ''))


def test_carry_the_prior_revision_only_when_the_setting_and_subject_match():
    source = dict(current=_entry(), past_user_records=[dict(original=_entry('何度も見直したから、うれしかった。'))])
    assert '何度も見直した' in work.receive(source, '')
    source['past_user_records'][0]['original']['category'] = ['学習']
    assert '見直した' not in work.receive(source, '')


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_chart_removed_after_hiding_previous_record(natural_questions, qdb, monkeypatch, tier):
    user, key, owner = _thread(natural_questions, qdb, monkeypatch, tier=tier)
    now = (datetime.now(kokoro.JST) - timedelta(days=1)).replace(hour=12, minute=0, second=0, microsecond=0)
    qdb.query('update public.emotions set created_at=$2 where id=$1',
              [key, now.astimezone(timezone.utc).replace(tzinfo=None).isoformat()])
    today = {**record(user, now, {'喜び': 'strong'}), 'id': key}
    previous = record(user, now - timedelta(hours=2), {'喜び': 'weak'})

    async def fetch(uid, start, end, clock, **kwargs):
        return [row for row in (today, previous) if not row['is_secret']]

    monkeypatch.setattr(kokoro, '_fetch_live_weather_rows', fetch)
    owner.kokoro_comparison_source = kokoro.build_emlis_kokoro_comparison
    dto = run(owner.start(user, key))
    for i, response in enumerate(CASES[0][4:5 if tier == 'plus' else 7]):
        if i:
            dto = _continue(owner, user, dto)
        dto = run(answer(owner, user, dto, response, f'comparison-{i}'))
    body = dto['current_observation']['text']
    assert '図が見やすい' in body and '強く' in body
    assert dto == run(owner.get(user, key))
    previous['is_secret'] = True
    assert run(owner.get(user, key))['current_observation']['text'] == body.split('\n\n')[0]


def test_joint_work_never_requires_an_invented_feeling():
    memo, event, *_ = CASES[7]
    response = work.receive(dict(current=_entry(memo, event)), '悔しさや寂しさもきっとありますよね。')
    assert '寂し' not in response and '悔し' not in response and '同僚' in response and 'Emlis' in response


def test_keep_only_the_verified_clause_of_the_draft():
    draft = '上司から資料を褒めてもらえて、とてもうれしかったですね。全員に伝わりましたね。'
    assert work.receive(dict(current=_entry()), draft) == draft.split('。')[0] + '。'
    assert 'とてもうれし' in work.receive(dict(current=_entry()), draft.replace('とても', '少し'))
    assert '上司に' in work.receive(dict(current=_entry()), draft.replace('上司', '後輩'))
    assert work._intention('初めて読む人にも伝わるようにしたかった', '色の組み合わせを何度も変えた',
                           '色の組み合わせを何度も変えて、初めて読む人にも伝わるように工夫されたんですね。その願いが叶いましたね。'
                           ) == '色の組み合わせを何度も変えて、初めて読む人にも伝わるように工夫されたんですね。'
