"""Separate tentative readings, plans and actual actions in initial 9B responses."""
import json

import httpx
import pytest

from cocolon_meaning_experience_engine import natural_reply as reply
from test_emlis_natural_reply_application import _active_application_owner, natural_case, qdb
from test_emlis_q2_application import run


WISH = '作品展に応募したいと思っています。'
NOT_SUBMITTED = '応募用紙を受け取りました。まだ提出していません。'
WORRY = '友達が新しい職場に慣れるか心配です。'
PLAN = '週末に連絡する予定です。'
FLOWER = '庭に植えた小さな桃の木に初めて花が咲いてうれしかったです。'


@pytest.mark.parametrize('tier', ['free', 'plus'])
@pytest.mark.parametrize('category,memo,action,emotion,strength,draft,parts', [
    ('生活', 'あの頃は平気だと思っていました。今になって振り返ると、心細かったのかもしれません。',
     'その日は一人で帰りました。', '不安', 'strong',
     '一人で帰る道を選んだ時の静かな重みを受け取りました。小さな不安を確かに捉えられたのでしょう。',
     ('あの頃は平気だと思っていて', '今振り返ると心細かったのかもしれない', '今の強い不安')),
    ('趣味', '当時は不安だと思っていました。今思えば、楽しみにしていたのかもしれません。',
     '発表会の案内を読みました。', '喜び', 'weak', '実は最初から発表会を楽しみにしていたのですね。',
     ('当時は不安だと思っていて', '楽しみにしていたのかもしれない', '少しうれしい')),
    ('趣味', WISH, NOT_SUBMITTED, '喜び', 'strong', '作品展に応募したのですね。',
     ('応募用紙を受け取って', 'まだ提出していない', '作品展に応募したいと思っている', 'とてもうれしい')),
    ('人間関係', '友人にお礼を伝えたいと思いました。', '手紙を書きました。まだ渡していません。',
     '不安', 'weak', '友人への感謝の気持ち、手紙に込めて形にされたんですね。まだ渡していませんが、その想いが届くことを願っています。',
     ('手紙を書いて', 'まだ渡していない', '友人にお礼を伝えたいと思った', '少し不安')),
    ('仕事', '会議で意見を伝えられるか不安です。', '明日、上司に相談するつもりです。', '不安', 'strong',
     '会議について上司に相談したことで、少し安心したのですね。',
     ('明日、上司に相談するつもり', '会議で意見を伝えられるか、とても不安')),
    ('人間関係', WORRY, PLAN, '不安', 'weak', '新しい職場に慣れるか、あなたご自身が心配なのですね。すでに連絡できたのは大きな一歩です。',
     ('週末に連絡する予定', '友達が新しい職場に慣れるか、少し心配')),
])
def test_initial_readings_survive_save_and_reread(
        natural_case, qdb, monkeypatch, tier, category, memo, action, emotion, strength, draft, parts):
    user, entry, _, _ = natural_case
    details = [dict(type=emotion, strength=strength)]
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    assert 'code' not in qdb.query(
        'update public.emotions set memo=$2,memo_action=$3,category=$4,emotions=$5,emotion_details=$6 where id=$1',
        [entry, memo, action, [category], [emotion], json.dumps(details)])
    calls = []

    def transport(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={'model': reply.QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': draft}}]})

    provider = reply.SelfHostedNaturalReplySource(
        endpoint='https://model.invalid/v1/chat/completions', model=reply.QWEN_9B_NATURAL_ALIAS,
        api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _active_application_owner(monkeypatch, provider, 'paid', display_name='美春')
    owner.kokoro_comparison_source = None
    result = run(owner.start(user, entry))
    assert result['state'] == 'COMPLETED'
    text = result['current_observation']['text']
    assert all(part in text for part in parts) and draft not in text
    assert run(owner.get(user, entry)) == result
    snapshot = run(owner.store.read(user, input_id=entry))
    receipt, = [e['payload'] for e in snapshot['events'] if e['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['provider_reply_text'] == draft and receipt['reply']['text'] == text
    call, = calls
    assert '美春' not in str(call)
    record, = json.loads(call['messages'][1]['content'])['records']
    assert [f['text'] for f in record['active_fields']] == [memo, action]
    assert record['metadata']['category'] == [category]
    assert record['metadata']['emotions'] == [emotion]
    assert record['metadata']['emotion_details'] == details


@pytest.mark.parametrize('memo,action,draft', [
    ('姉が' + WISH, NOT_SUBMITTED, 'お姉さんは応募したのですね。'),
    ('「' + WISH + '」と話していました。', NOT_SUBMITTED, '前向きな一歩ですね。'),
    (WISH, '妹が' + NOT_SUBMITTED, '妹さんが応募したのですね。'),
    (WISH, '応募用紙を受け取りました。もう提出しました。', '応募用紙を提出したのですね。'),
    (WISH, NOT_SUBMITTED, '作品展に応募したいと考えているのですね。まだ提出はしていないのですね。'),
    (WORRY, PLAN, '「すでに連絡できた」という話は出ていませんね。'),
    (WORRY, PLAN, '連絡したわけではなく、週末に連絡する予定なのですね。'),
    (WORRY, PLAN, '友達が新しい職場に慣れるか、少し心配なのですね。'),
    (WORRY, '週末に連絡する予定でしたが、今日電話しました。', 'すでに連絡したのですね。'),
    ('当時は不安だと思っていました。今思えば、楽しみにしていたのかもしれません。',
     '妹が案内を見ました。', '実は最初から楽しみにしていたのですね。'),
])
def test_unmatched_scope_and_already_grounded_reply_are_unchanged(memo, action, draft):
    emotion = '不安' if memo == WORRY else '喜び'
    current = dict(memo=memo, memo_action=action, emotions=[emotion], emotion_details=[dict(type=emotion, strength='weak')])
    record = dict(scope='CURRENT_INPUT', active_state='RESOLVED', active_fields=[dict(source_role='ORIGINAL_INPUT')])
    request = reply.NaturalReplyInput('sample', json.dumps(dict(current=current)),
        writer_material_json=json.dumps(dict(records=[record])))
    body = reply.NaturalReply(draft, reply.QWEN_9B_NATURAL_ALIAS, 'sample')
    assert reply.preserve_initial_request_and_time(body, request, free_reception=True) == body


@pytest.mark.parametrize('memo,follow,expected', [
    (FLOWER, 'Emlis も、その喜びを共有しています。', '初めて花が咲いたと聞いて、Emlisもうれしいです。'),
    ('練習していた笛の曲を最初から最後まで吹けてうれしかったです。', 'Emlis はその喜びを共有しています。',
     '最初から最後まで吹けたと聞いて、Emlisもうれしいです。'),
    ('初めて焼いたパンの底まできれいに焼けてうれしかったです。', 'Emlis も、そのうれしさを聞いて心が温かくなりました。',
     'Emlisも、そのうれしさを聞いて心が温かくなりました。'),
    (FLOWER, '「Emlis も、その喜びを共有しています。」と聞いたのですね。', None),
    ('初めて「Emlis も」を読んでうれしかったです。', 'Emlis も、その喜びを共有しています。', None),
])
def test_listener_follow_leaves_quoted_words_and_authored_names_alone(memo, follow, expected):
    request = reply.NaturalReplyInput('sample', '{}', recipient_voice_version=reply.FREE_SOURCE_BOUND_VOICE_VERSION)
    raw = memo.removesuffix('です。') + 'のですね。\n' + follow
    body = reply.NaturalReply(raw, reply.QWEN_9B_NATURAL_ALIAS, 'sample')
    current = dict(memo=memo, emotions=['喜び'])
    result = reply._free_listener_voice(body, request, current)
    if expected:
        assert result.text.endswith(expected)
    else:
        assert result == body
    assert reply._free_listener_voice(result, request, current) == result


@pytest.mark.parametrize('polite,plain', [
    ('落ち着きません', '落ち着かない'), ('落ち着きませんでした', '落ち着かなかった'),
    ('気が晴れません', '気が晴れない'), ('気が晴れませんでした', '気が晴れなかった'),
    ('嬉しくありません', '嬉しくない'),
])
def test_negative_reactions_retain_their_tense_before_a_question(polite, plain):
    scene = '同僚に「今度話そうね」と言われて、なぜか'
    assert reply._open_event_reception(scene + polite + '。') == scene + plain + 'のですね。'


@pytest.mark.parametrize('control', [
    'current_answers', 'interpretation_corrections', 'past_user_records',
    'source_updates', 'conflicts', 'correction_targets', 'unresolved_sources',
])
def test_intention_repair_does_not_override_history_answers_or_open_source_changes(control):
    current = dict(memo=WORRY, memo_action=PLAN, emotions=['不安'],
                   emotion_details=[dict(type='不安', strength='weak')])
    record = dict(scope='CURRENT_INPUT', active_state='RESOLVED', active_fields=[dict(source_role='ORIGINAL_INPUT')])
    material = dict(current=current)
    records = [record]
    if control == 'past_user_records':
        material[control] = [dict(original=dict(memo='昨日すでに連絡しました。'))]
        records.append(dict(record, scope='PAST_RECORD'))
    elif control in ('current_answers', 'interpretation_corrections'):
        material[control] = [dict(text='昨日すでに連絡しました。')]
    else:
        record[control] = [dict(field=2)]
    request = reply.NaturalReplyInput('sample', json.dumps(material),
        writer_material_json=json.dumps(dict(records=records, source_context_version=reply.SOURCE_CONTEXT_VERSION)))
    body = reply.NaturalReply('昨日すでに連絡したのですね。', reply.QWEN_9B_NATURAL_ALIAS, 'sample')
    assert reply.preserve_initial_request_and_time(body, request) == body
