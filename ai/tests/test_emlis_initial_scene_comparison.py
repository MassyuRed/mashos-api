"""Check speaker, role, setting and time against the exact history admitted for the initial reply."""
import json
from uuid import uuid4

import httpx
import pytest

import emlis_thread_store
from cocolon_meaning_experience_engine import natural_reply as reply
from test_emlis_natural_reply_application import _active_application_owner, insert_past, natural_case, qdb
from test_emlis_q2_application import run


TRIP = '妹は「一人で電車に乗るのが楽しみ」と言っていました。私は乗り換えが心配です。'
ROLE = '同僚に会議の記録係を頼まれて、引き受けました。'
PRACTICE = '朗読の練習をしました。'
SCENES = [
    ('人間関係', (TRIP, '路線図を渡しました。', '不安', 'strong'),
     (TRIP, '時刻表を渡しました。', '不安', 'weak'),
     '電車に乗るのをとても楽しみにしていて、妹さんは乗り換えを心配していたのですね。',
     ('妹さん', '一人で電車に乗る', '乗り換え', 'とても心配'), '少し心配'),
    ('仕事', ('自分の作業を先に終えたいと思っていました。', ROLE, '不安', 'strong'),
     ('会議の記録係をやってみたいと思っていました。', ROLE, '喜び', 'strong'),
     '会議の記録係をやってみたい気持ちから、自分の作業を後回しにしたのですね。',
     ('会議の記録係', '引き受け', '作業を先に終えたい', '不安'), 'やってみたい'),
    ('趣味', ('広い講堂では声が届くか心配です。', PRACTICE, '不安', 'strong'),
     ('小さな教室では声が届くか心配です。', PRACTICE, '不安', 'weak'),
     '広い講堂で声が届かなかったので、朗読の練習をすることにしたのですね。',
     ('広い講堂', '声が届くか', 'とても心配'), '小さな教室'),
    ('趣味', ('昨日の朝は展示の準備が間に合うか不安でした。今はほっとしています。', '今朝、作品を並べ終えました。', '平穏', 'strong'),
     ('展示の準備が間に合うか不安です。', '額縁を選びました。', '不安', 'strong'),
     '昨日の朝はほっとしていて、今朝は展示の準備が間に合わないか不安なのですね。',
     ('昨日の朝', '展示の準備が間に合うか', '今は', 'ほっと', '今朝', '作品を並べ終え'), '前の記録'),
]


@pytest.mark.parametrize('tier,history', [('free', True), ('plus', False), ('plus', True),
                                           ('premium', False), ('premium', True)])
@pytest.mark.parametrize('category,current,previous,draft,present,comparison', SCENES,
                         ids=['speaker', 'role', 'venue', 'time'])
def test_response_uses_only_the_matching_permitted_scene(
        natural_case, qdb, monkeypatch, tier, history, category, current, previous, draft, present, comparison):
    user, entry, _, _ = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])

    def save(key, memo, action, emotion, strength):
        assert 'code' not in qdb.query(
            'update public.emotions set memo=$2,memo_action=$3,category=$4,emotions=$5,emotion_details=$6 where id=$1',
            [key, memo, action, [category], [emotion], json.dumps([dict(type=emotion, strength=strength)])])

    save(entry, *current)
    if history:
        save(insert_past(qdb, user, previous[0], days=2), *previous)
    calls = []

    def transport(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={'model': reply.QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': draft}}]})

    provider = reply.SelfHostedNaturalReplySource(
        endpoint='https://model.invalid/v1/chat/completions', model=reply.QWEN_9B_NATURAL_ALIAS,
        api_key='synthetic-only', transport=httpx.MockTransport(transport))
    service = _active_application_owner(monkeypatch, provider, 'paid', display_name='美春')
    service.kokoro_comparison_source = None
    service.watashi_map_source = None
    saved = run(service.start(user, entry))
    assert saved['state'] == 'COMPLETED'
    text = saved['current_observation']['text']
    compare = tier in {'plus', 'premium'} and history
    assert all(part in text for part in present) and draft not in text and 'Emlis' in text
    assert (comparison in text) == compare
    assert run(service.get(user, entry)) == saved
    with pytest.raises(emlis_thread_store.ThreadStoreError) as denied:
        run(service.get(str(uuid4()), entry))
    assert denied.value.status == 404
    snapshot = run(service.store.read(user, input_id=entry))
    received, = [e['payload'] for e in snapshot['events'] if e['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert received['provider_reply_text'] == draft and received['reply']['text'] == text
    call, = calls
    assert '美春' not in str(call)
    records = json.loads(call['messages'][1]['content'])['records']
    assert len(records) == (2 if compare else 1)
    for record, original in zip(records, [current, previous]):
        assert [field['text'] for field in record['active_fields']] == list(original[:2])
        assert record['metadata']['category'] == [category]
        assert record['metadata']['emotion_details'] == [dict(type=original[2], strength=original[3])]


def _receive(case, draft, *, history=None, prior_change=None, record_change=None):
    def source(values, day):
        memo, action, emotion, strength = values
        return dict(memo=memo, memo_action=action, category=['生活'], emotions=[emotion],
                    emotion_details=[dict(type=emotion, strength=strength)], created_at=f'2026-12-{day}T01:00:00Z')

    def record(scope):
        return dict(scope=scope, active_state='RESOLVED', active_fields=[dict(source_role='ORIGINAL_INPUT')])

    material = dict(current=source(case, 12))
    records = [record('CURRENT_INPUT')]
    if history:
        prior = source(history, 10)
        prior.update(prior_change or {})
        material['past_user_records'] = [dict(original=prior)]
        records.append(record('PAST_RECORD'))
    records[-1].update(record_change or {})
    writer = dict(records=records, source_context_version=reply.SOURCE_CONTEXT_VERSION)
    request = reply.NaturalReplyInput('sample', json.dumps(material), writer_material_json=json.dumps(writer))
    body = reply.NaturalReply(draft, reply.QWEN_9B_NATURAL_ALIAS, 'sample')
    return reply.preserve_initial_request_and_time(body, request).text


@pytest.mark.parametrize('case,draft,expected', [
    (('弟は「バスに乗るのが楽しみ」と話していました。僕は乗り継ぎが心配です。', '乗車券を渡しました。', '不安', 'weak'),
     '弟さんは乗り継ぎが心配なのですね。', ('弟さんはバスに乗るのが楽しみ', 'ご自身は乗り継ぎのことが少し心配')),
    (('自分の課題を先に済ませたいと思っていました。', '先輩に音楽会の受付係を頼まれて引き受けました。', '不安', 'strong'),
     '責任感から課題を後回しにしたのですね。', ('音楽会の受付係を引き受け', '課題を先に済ませたい', 'とても不安')),
    (('古いホールでは音が届くか心配です。', '合奏の練習をしました。', '不安', 'weak'),
     '音が届かなかったのですね。', ('古いホールでは音が届くか、少し心配', '音が遠くまで届く')),
    (('昨夜は提出が間に合うか不安でした。今はほっとしています。', '今日、原稿を書き終えました。', '平穏', 'weak'),
     '長い間不安だったのですね。', ('昨夜は提出が間に合うか不安', '今は少しほっと', '今日、原稿を書き終え')),
])
def test_different_scenes_follow_the_persons_own_words(case, draft, expected):
    result = _receive(case, draft)
    assert all(part in result for part in expected)
    assert _receive(case, result) == result


@pytest.mark.parametrize('index,prior_change,record_change', [
    (0, dict(memo=TRIP.replace('妹は', '姉は')), {}),
    (0, dict(memo=TRIP.replace('乗り換え', '受付')), {}),
    (0, dict(category=['仕事']), {}),
    (1, dict(memo='会議の司会をやってみたいと思っていました。'), {}),
    (1, dict(memo_action=ROLE.replace('同僚', '先輩')), {}),
    (2, dict(memo_action='合唱の練習をしました。'), {}),
    (2, dict(memo='小さな教室では音が届くか心配です。'), {}),
    (2, dict(created_at='2026-12-12T01:00:00Z'), {}),
    (2, dict(created_at='2026-12-13T01:00:00Z'), {}),
    (3, dict(memo='展示の片付けが間に合うか不安です。'), {}),
    (3, {}, dict(active_state='UNRESOLVED')),
    (0, {}, dict(unknowns=[dict(field=2)])),
    (1, {}, dict(source_updates=[dict(field=1)])),
    (2, {}, dict(conflicts=[dict(field=1)])),
    (3, {}, dict(annotations=[dict(field=2)])),
])
def test_different_or_unresolved_prior_record_does_not_trigger_a_comparison(index, prior_change, record_change):
    _, current, prior, draft, *_ = SCENES[index]
    assert _receive(current, draft, history=prior, prior_change=prior_change, record_change=record_change) == draft


@pytest.mark.parametrize('index,draft', [
    (0, '妹さんは楽しみで、ご自身は乗り換えがとても心配なのですね。'),
    (1, '「自分の作業を後回しにした」とは書かれていませんね。'),
    (2, '声が届かなかったとは限らないですね。'),
    (3, '昨日の朝は不安で、今はほっとしているのですね。'),
])
def test_already_grounded_and_quoted_statements_are_preserved(index, draft):
    assert _receive(SCENES[index][1], draft) == draft


@pytest.mark.parametrize('draft', [
    '今朝作品を並べ終えたことで「ほっとしている」平穏な気持ちに変わりましたね。',
    '作品を並べ終えたおかげで、今はほっとしているのですね。',
    '昨日から今日にかけて、不安が解消され、ようやくホッとしたのですね。',
])
def test_completion_and_relief_do_not_establish_a_cause_or_complete_resolution(draft):
    _, current, prior, *_ = SCENES[3]
    result = _receive(current, draft, history=prior)
    assert result == ('前の記録では、展示の準備が間に合うか、とても不安だと聞いていました。'
                      '昨日の朝も不安で、今は心からほっとしているのですね。'
                      '今朝、作品を並べ終えたと聞けて、Emlisもうれしいです。')
    assert _receive(current, result, history=prior) == result
    assert '前の記録' not in _receive(current, draft)


@pytest.mark.parametrize('draft', [
    '作品を並べ終えたことでほっとしたとは限らないのですね。',
    '「作品を並べ終えたことで安心した」という言葉がありました。',
    '不安が解消されたわけではないのですね。',
    '今朝、作品を並べ終えたのですね。今はほっとしているのですね。',
])
def test_qualified_or_separate_completion_and_relief_are_unchanged(draft):
    _, current, prior, *_ = SCENES[3]
    assert _receive(current, draft, history=prior) == draft
