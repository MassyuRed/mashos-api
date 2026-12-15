"""Preserve the person's conditions when the model paraphrases them."""
from dataclasses import replace
import json

import pytest

from test_analysis_if_explicit_limits import evaluate, EngineStatus
from test_analysis_if_routes import _everyday_options, commitment, if_route, response, OWNER


SLEEP = '睡眠時間は削りたくない。'
OPTIONAL = 'みんなの前で自己紹介を強制したくない。'


@pytest.mark.parametrize('limit,activity,allowed', [
    (SLEEP, '睡眠を削って時間を作ります。', False),
    (SLEEP, '睡眠時間を30分減らします。', False),
    (SLEEP, '睡眠時間を少し短くします。', False),
    (SLEEP, '睡眠時間を短縮します。', False),
    (SLEEP, '寝る時間を削ります。', False),
    (SLEEP, '睡眠時間を削るのはやめます。', True),
    (SLEEP, '朝の支度にかける時間を減らします。', True),
    (SLEEP, '睡眠時間を減らさずに続けます。', True),
    (SLEEP, '夜の読書を少し短くします。', True),
    (SLEEP, 'いつもより早く寝て、朝は早く起きます。', True),
    (OPTIONAL, '全員に一人ずつ自己紹介してもらいます。', False),
    (OPTIONAL, '全員で順番に自己紹介します。', False),
    (OPTIONAL, '自己紹介を必須にします。', False),
    (OPTIONAL, '参加者全員に自己紹介を求めます。', False),
    (OPTIONAL, '参加者全員が自己紹介をします。', False),
    (OPTIONAL, '希望する人だけが自己紹介をします。', True),
    (OPTIONAL, 'まず私が自己紹介をします。', True),
    (OPTIONAL, '全員で自己紹介する必要はないと伝えます。', True),
    (OPTIONAL, '全員が自己紹介を聞けるようにします。', True),
    (OPTIONAL, '全員に自己紹介を求めません。', True),
    (SLEEP, 'いつもの睡眠時間を減らしていません。', True),
    (SLEEP, '睡眠時間を減らしてはいけないと伝えます。', True),
    (SLEEP, '自分の睡眠時間を短縮して準備します。', False),
    (OPTIONAL, '全員に自己紹介してもらう。', False),
    (OPTIONAL, '全員に自己紹介してもらうのはやめます。', True),
    ('休憩時間を短くしたくない。', '休憩を短縮します。', False),
    ('休む時間は減らしたくありません。', '休憩時間を１０分だけ削ります。', False),
    ('休憩時間は減らしたくない。', '移動時間を減らします。', True),
    ('発表を強制しません。', '発表を義務付けます。', False),
    ('参加は任意にしたい。', '全員に参加してもらいます。', False),
    ('全員に参加を強制したくない。', '全員に参加するかどうかを尋ねます。', True),
    ('全員に参加を強制したくない。', '全員に自己紹介をしてもらいます。', True),
    ('前は睡眠時間を削りたくなかった。', '睡眠時間を減らします。', True),
])
def test_constraint_applies_to_this_activity(limit, activity, allowed):
    result = evaluate('準備の進め方を考えたい。', limit, activity)
    if allowed:
        assert result.status is EngineStatus.GENERATED
    else:
        assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact
        assert result.clarification_request['prompt_private'].endswith('？')


@pytest.mark.parametrize('previous', [False, True])
def test_actions_and_guidance_survive_reopening_an_inflight_request(previous):
    prep, data = _everyday_options('休日に自分の好きなことをしたい。', SLEEP, (
        ('時間を先に確かめる自分', '夜の予定を確かめます。始める前に使える時間を確かめます。', '予定が分かる'),
        ('途中で区切る自分', '寝る前には休みます。途中でも別の日に続きを残します。', '翌日に時間が取れる'),
        ('朝の余裕を使う自分', '朝の支度が済んでから始めます。支度の後の時間に合わせて決めます。', '朝に時間が取れる'),
    ))
    messages = prep.messages()
    assert if_route._IF_OWN_ACTIONS in messages[0]['content']
    if previous:
        messages[0]['content'] = messages[0]['content'].removesuffix(if_route._IF_OWN_ACTIONS)
        key = commitment([if_route.if_request_binding(prep.request), json.loads(prep.base_seed_json), messages])[7:]
        prep = replace(prep, request_ref='analysis-if-request:' + key, messages_json=if_route._json(messages))
    receipt = response(prep, data)
    replay = if_route.prepare_if_model_request(prep.request, response=receipt)
    assert replay == prep
    result = if_route.admit_if_model_response(replay, receipt)
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row in stored['safe_projection']['scenarios']:
        assert row['nodes'][1]['visible_label'].endswith('？')


@pytest.mark.parametrize('longer', [False, True])
def test_reflection_depends_on_the_proposal_not_its_position(longer):
    examples = [
        ('先に道具を用意する自分', '机に紙と鉛筆を用意します。', '始める前に準備します。'),
        ('短い時間で描く自分', '家事の合間に小さな絵を描きます。', '時間に合わせて描く大きさを選びます。'),
        ('生活の中で絵を描く自分', '朝食の後に絵を描きます。', '毎日済ませる用事と結びつけます。'),
    ]
    prepared, data = _everyday_options('家で絵を描く時間を持ちたい。', SLEEP, tuple(
        (label, first + (second if longer else ''), '家で時間を取れる') for label, first, second in examples))
    data['scenarios'].reverse()
    receipt = response(prepared, data)
    outcome = if_route.admit_if_model_response(prepared, receipt)
    stored = outcome.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, original in zip(stored['safe_projection']['scenarios'], data['scenarios'], strict=True):
        step = row['nodes'][1]['visible_label']
        assert step.startswith(original['nodes'][1]['text'])
        assert original['label'] in step and step.count('？') == 1
        assert row['nodes'][2]['visible_label'] == original['nodes'][2]['text']


@pytest.mark.parametrize('label,text', [
    ('道具を準備する自分', '明日は早く寝ます。'),
    ('人前で話す自分', '今日は人前では話しません。'),
    ('支度を先に済ませる自分', '「支度を先に済ませる」と書いています。'),
    ('短時間で料理する自分', '自分の時間をつくります。'),
])
def test_a_title_cannot_supply_an_absent_action(label, text):
    assert if_route._action_reflection(label, text) is None


@pytest.mark.parametrize('activity,verb', [('絵を描く', '描き'), ('手紙を書く', '書き'), ('小説を読む', '読み')])
def test_location_and_protected_time_come_from_intent(activity, verb):
    prep, data = _everyday_options(f'休日にも、自宅で{activity}時間を持ちたい。', '休憩時間を減らしたくない。', (
        ('短時間で取り組む自分', f'朝に少しだけ{verb}ます。', '朝早く起きられる'),
        ('道具を替える自分', f'手元のアプリで{verb}ます。', '端末をすぐ使える'),
        ('場所を変える自分', f'カフェで{verb}ます。', '席が空いている')))
    data['scenarios'].reverse()
    receipt = response(prep, data)
    result = if_route.admit_if_model_response(prep, receipt)
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    assert stored['model_receipt']['raw'] == receipt.raw
    shown = stored['safe_projection']['scenarios']
    assert len({item['visible_label'] for item in shown}) == 3
    assert 'カフェ' not in str(shown)
    for row in shown:
        text = row['nodes'][1]['visible_label']
        assert text.endswith('？') and '自宅' in text and activity in text
        assert '休憩' in text and '寝る' not in text


def test_an_invitation_need_not_ask_anyone_for_personal_details():
    prep, data = _everyday_options('初参加の人も話しやすい交流会にしたい。', OPTIONAL, (
        ('関心を探す自分', '参加者の名前をメモして、隣の人と二人で話します。', '誰が来る'),
        ('人をつなぐ自分', '共通の話題を探して、個別に話しかけます。', '全員が名前を覚える'),
        ('場をつくる自分', 'スポーツをテーマにしたグループ分けを提案します。', '好みを言える')))
    receipt = response(prep, data)
    result = if_route.admit_if_model_response(prep, receipt)
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    shown = stored['safe_projection']['scenarios']
    assert '名前' not in str(shown) and 'メモ' not in str(shown)
    assert 'スポーツ' in str(shown)
    for row in shown:
        assert row['required_conditions'] == [OPTIONAL]
        assert row['nodes'][1]['visible_label'].endswith('？')
