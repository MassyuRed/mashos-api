"""Linux replay of the F03 provider body through the normal owner and stored reply."""

import json

import pytest

from cocolon_meaning_experience_engine.natural_reply import (
    NaturalReply, NaturalReplyInput, QWEN_9B_NATURAL_ALIAS, preserve_initial_request_and_time,
)
from test_emlis_q2_application import run
from test_emlis_natural_reply_application import _active_application_owner, insert_past, natural_case, qdb


MEMO = '告知カードの案を褒められたけれど、あのときは嬉しくなかった。'
ACTION = '帰りにポストへ封筒を入れた。'
RECORDED_REPLY = ('告知カードの案を褒められたけれど、そのときは嬉しくなかったという記録、受け取りました。\n'
                  'また、帰りにポストへ封筒を入れたという出来事についても記録しました。')
EXPECTED = ('告知カードの案を褒められたけれど、あのときは嬉しくなかったんですね。'
            'そのときの気持ちも、Emlisは大事に受け止めています。')
WORKSHOP_MEMO = '工房で手順を工夫したところを褒められたのに、嬉しくなかった。'
RETURN_ACTION = '帰りに図書館へ本を一冊返しました。'
RETURN_RECEPTION = ('工房での手順の工夫を褒められたのに、嬉しくなかったという気持ち、Emlis は受け止めました。'
                    'その複雑な感覚を、Emlis も大切に思います。')
RETURN_RECEIPT = 'また、帰りに図書館へ本を一冊返したという行動も、Emlis は知りました。'


def test_f03_free_reply_retains_the_written_contrast_and_is_saved(natural_case, qdb):
    user, parent, service, calls = natural_case
    qdb.query('update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1', [
        parent, MEMO, ACTION, ['悲しみ'], json.dumps([dict(type='悲しみ', strength='weak')])])

    async def provider(material):
        calls.append(material)
        return NaturalReply(RECORDED_REPLY, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    service.natural_reply_source = provider
    service.initial_observation_follow_enabled = True
    saved = run(service.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    assert saved['current_observation']['text'] == EXPECTED
    assert run(service.get(user, parent))['current_observation'] == saved['current_observation']
    receipt = next(e['payload'] for e in run(service.store.read(user, input_id=parent))['events']
                   if e['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt['provider_reply_text'] == RECORDED_REPLY
    assert receipt['reply']['text'] == EXPECTED and len(calls) == 1


def test_free_keeps_the_real_9b_reception_without_the_return_receipt(natural_case, qdb):
    user, parent, service, calls = natural_case
    qdb.query('update public.emotions set memo=$2,memo_action=$3 where id=$1', [
        parent, WORKSHOP_MEMO, RETURN_ACTION])
    raw = RETURN_RECEPTION + RETURN_RECEIPT

    async def provider(material):
        calls.append(material)
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    service.natural_reply_source = provider
    service.initial_observation_follow_enabled = True
    first = run(service.start(user, parent))
    assert first['state'] == 'COMPLETED' and first['issued_count'] == 0
    assert first['current_observation']['text'] == RETURN_RECEPTION
    assert run(service.get(user, parent)) == first
    stored = run(service.store.read(user, input_id=parent))
    assert stored['original']['memo_action'] == RETURN_ACTION
    receipt = next(e['payload'] for e in stored['events']
                   if e['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert receipt['provider_reply_text'] == raw
    assert receipt['reply']['text'] == RETURN_RECEPTION and len(calls) == 1


@pytest.mark.parametrize('memo,action,tail,free', [
    (WORKSHOP_MEMO.replace('工房', '図書館'), RETURN_ACTION, RETURN_RECEIPT, True),
    (WORKSHOP_MEMO, RETURN_ACTION + '返せて安心しました。', RETURN_RECEIPT, True),
    (WORKSHOP_MEMO, RETURN_ACTION.replace('返しました', '返すつもりです'), RETURN_RECEIPT, True),
    (WORKSHOP_MEMO, RETURN_ACTION, RETURN_RECEIPT + '本を返せてよかったですね。', True),
    (WORKSHOP_MEMO, RETURN_ACTION, RETURN_RECEIPT, False),
])
def test_return_receipt_omission_preserves_related_or_meaningful_text(memo, action, tail, free):
    current = dict(memo=memo, memo_action=action, emotions=['悲しみ'])
    material = NaturalReplyInput('return-receipt-source', json.dumps(dict(current=current), ensure_ascii=False))
    reply = NaturalReply(RETURN_RECEPTION + tail, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)
    assert preserve_initial_request_and_time(reply, material, free_reception=free) == reply


@pytest.mark.parametrize(('feeling', 'claim', 'prior_feeling', 'changed'), [
    ('嬉しくはなかった', '今回は、褒められたことで、うれしい気持ちになったのですね。', None, True),
    ('喜べなかった', '今日は褒められたこと自体が、少し嬉しかったんですね。', '寂しかった', True),
    ('嬉しいとは思わなかった', '今回褒められたこと自体は喜べたんですね。', None, True),
    ('嬉しくはなかった', '今回は褒められたこと自体は嬉しかったんですね。', '嬉しかった', True),
    ('嬉しくはなかった', '前回は褒められたこと自体は嬉しかったのですね。', '嬉しかった', False),
    ('嬉しくはなかった', '今回は褒められたことで、Emlisもうれしくなりました。', None, False),
    ('嬉しくはなかった', '「今回は、褒められたことで、うれしい気持ちになったのですね。」と言われたのですね。', None, False),
    ('嬉しかった', '今回は、褒められたことで、うれしい気持ちになったのですね。', None, False),
])
def test_plus_current_praise_keeps_the_persons_written_polarity(
        natural_case, qdb, monkeypatch, feeling, claim, prior_feeling, changed):
    user, parent, _, _ = natural_case
    event = '蒸し時間を見直したことを褒められた'
    link = 'ので' if feeling == '嬉しかった' else 'けれど'
    appraisal = f'{event}{link}、{feeling}'
    verification = '初めて作る人でも固くならずに作れるか確かめたかった'
    memo = f'{appraisal}。{verification}。'
    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    qdb.query("update public.emotions set memo=$2,memo_action='' where id=$1", [parent, memo])
    if prior_feeling:
        insert_past(qdb, user, f'{event}けれど、{prior_feeling}。')
    raw = claim + f'{verification}のですね。'
    calls = []

    async def provider(material):
        calls.append(json.loads(material.writer_material_json))
        return NaturalReply(raw, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    owner = _active_application_owner(monkeypatch, provider, 'paid')
    owner.kokoro_comparison_source = None
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    expected = raw
    if changed:
        history = f'前の記録には「{prior_feeling}」と書かれていましたね。' if prior_feeling else ''
        expected = (f'{appraisal}んですね。{history}\n\n{verification}と聞いて、'
                    '実際にどうだったか分かる機会があるといいなと、Emlisは思いました。')
    assert saved['current_observation']['text'] == expected
    assert run(owner.get(user, parent)) == saved
    assert len(calls) == 1 and len(calls[0]['records']) == (2 if prior_feeling else 1)


@pytest.mark.parametrize('memo,action,text,other_context,enabled', [
    (MEMO, ACTION, RECORDED_REPLY, None, False),
    (MEMO.replace('嬉しくなかった', '嬉しかった'), ACTION, RECORDED_REPLY, None, True),
    (MEMO, ACTION.replace('へ', 'の後ろに'), RECORDED_REPLY, None, True),
    (MEMO.replace('告知カードの案', '封筒の案'), ACTION,
     RECORDED_REPLY.replace('告知カードの案', '封筒の案'), None, True),
    (MEMO, ACTION, RECORDED_REPLY + 'その話を聞いたEmlisにも気持ちが伝わりました。', None, True),
    (MEMO, ACTION, RECORDED_REPLY, 'past_user_records', True),
    (MEMO, ACTION, RECORDED_REPLY, 'current_answers', True),
])
def test_only_the_exact_two_field_filing_notice_is_changed(memo, action, text, other_context, enabled):
    source = dict(current=dict(memo=memo, memo_action=action, emotions=['悲しみ']))
    if other_context:
        source[other_context] = [dict(original=dict(memo=MEMO, memo_action=ACTION))]
    material = NaturalReplyInput('same-source', json.dumps(source, ensure_ascii=False))
    source_reply = NaturalReply(text, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)
    assert preserve_initial_request_and_time(
        source_reply, material, free_reception=enabled) == source_reply
