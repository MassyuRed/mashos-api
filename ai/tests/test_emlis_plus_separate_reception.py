"""Repairs should use only the writer's own initial input."""
import json

import pytest

from cocolon_meaning_experience_engine.natural_reply import (
    NaturalReply, NaturalReplyInput, QWEN_9B_NATURAL_ALIAS, SOURCE_CONTEXT_VERSION, preserve_plus_initial_separate_action,
)


def _receive(memo, action, draft, *, answers=()):
    metadata = dict(emotions=['不安'], emotion_details=[dict(type='不安', strength='strong')])
    current = dict(memo=memo, memo_action=action, **metadata)
    writer = dict(source_context_version=SOURCE_CONTEXT_VERSION,
                  records=[dict(scope='CURRENT_INPUT', metadata=metadata,
                                active_fields=[dict(source_role='ORIGINAL_INPUT', text=memo)])])
    request = NaturalReplyInput('fixture', json.dumps(dict(current=current, current_answers=answers)),
                                writer_material_json=json.dumps(writer), plus_initial_pair=True)
    reply = NaturalReply(draft, QWEN_9B_NATURAL_ALIAS, request.source_prefix_ref)
    return preserve_plus_initial_separate_action(reply, request).text


@pytest.mark.parametrize(('memo', 'action', 'draft', 'expected'), [
    ('発表会で司会を任された瞬間、胸が高鳴りました。', '', '新しい役割への期待を感じます。',
     '発表会で司会を任された瞬間、胸が高鳴ったのですね。とても不安だったことも、Emlisに伝わりました。'),
    ('展示会で案内役を頼まれた時、胸がどきどきしました。', '', '前向きなエネルギーを感じます。',
     '展示会で案内役を頼まれた時、胸がどきどきしたのですね。とても不安だったことも、Emlisに伝わりました。'),
    ('合唱祭の準備を頼まれたとき、少し怖かったです。', '椅子を先に並べました。', '椅子を並べて不安を乗り越えましたね。',
     '合唱祭の準備を頼まれたときは、少し怖かったんですね。椅子を先に並べましたね。'),
    ('合唱祭の準備を頼まれたとき、少し怖かったです。怖かったのは、一人で準備したことがなかったからです。',
     '椅子を先に並べました。', '椅子を並べることで気持ちを整理しましたね。',
     '一人で準備したことがなかったから、合唱祭の準備を頼まれたときは、少し怖かったんですね。椅子を先に並べましたね。'),
    ('落とした定期券が見つかってほっとした。', '新聞を畳みました。', '新聞を畳む穏やかな行動につながりましたね。',
     '落とした定期券が見つかって、ほっとしたのですね。新聞を畳みましたね。'),
])
def test_body_and_action_give_no_unwritten_motive(memo, action, draft, expected):
    assert _receive(memo, action, draft) == expected
    assert _receive(memo, action, expected) == expected
    assert _receive(memo, action, draft, answers=['本人の回答']) == draft


@pytest.mark.parametrize(('memo', 'action'), [
    ('落とした定期券が見つかってほっとした。', '安心するために新聞を畳みました。'),
    ('母は落とした定期券が見つかってほっとした。', '新聞を畳みました。'),
    ('妹が司会を任されたとき、胸が高鳴った。', ''),
    ('会議で進行役を任されて胸が高鳴った。期待していました。', ''),
])
def test_written_motive_or_other_actor_not_repaired(memo, action):
    draft = '期待がありましたね。新聞を畳む行動が安心感につながりましたね。'
    assert _receive(memo, action, draft) == draft
