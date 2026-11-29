"""Linux replay of the F03 provider body through the normal owner and stored reply."""

import json

import pytest

from cocolon_meaning_experience_engine.natural_reply import (
    NaturalReply, NaturalReplyInput, QWEN_9B_NATURAL_ALIAS, preserve_initial_request_and_time,
)
from test_emlis_q2_application import run
from test_emlis_natural_reply_application import natural_case, qdb


MEMO = '告知カードの案を褒められたけれど、あのときは嬉しくなかった。'
ACTION = '帰りにポストへ封筒を入れた。'
RECORDED_REPLY = ('告知カードの案を褒められたけれど、そのときは嬉しくなかったという記録、受け取りました。\n'
                  'また、帰りにポストへ封筒を入れたという出来事についても記録しました。')
EXPECTED = ('告知カードの案を褒められたけれど、あのときは嬉しくなかったんですね。'
            'そのときの気持ちも、Emlisは大事に受け止めています。')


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
        source_reply, material, receive_free_praise_contrast=enabled) == source_reply
