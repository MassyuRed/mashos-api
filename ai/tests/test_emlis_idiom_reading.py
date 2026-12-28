"""An idiom guides the writer only for a self-contained, uncomplicated entry."""
import json
from types import SimpleNamespace

import pytest

from cocolon_meaning_experience_engine.observation_focus import focus_messages


def request(memo, action, mood='喜び', **context):
    material = dict(current=dict(memo=memo, memo_action=action, category=['生活'], emotions=[mood],
        emotion_details=[dict(type=mood, strength='medium')]), **context)
    return SimpleNamespace(material_json=json.dumps(material, ensure_ascii=False))


@pytest.mark.parametrize('memo, action, mood, cue', [
    ('終電に乗り遅れるところで危なかった。', '駅まで走った。', '不安', '間一髪'),
    ('新幹線を乗り過ごすところであぶなかった。', '', '平穏', '元の動詞'),
    ('もう笑い死ぬ！', '友達の物まねを見た。', '喜び', '比喩'),
    ('楽しくて配信を見るのをやめられない。', '', '喜び', '現在形'),
])
def test_read_the_context_without_changing_the_record(memo, action, mood, cue):
    messages = focus_messages([dict(role='system', content='base')], request(memo, action, mood))
    assert cue in messages[0]['content']
    body = json.loads(messages[1]['content'])
    assert body['本人の言葉'] == memo and body['出来事・行動'] == action
    assert body['場面'] == ['生活'] and body['本人が選んだ感情'] == mood
    assert '発車直前' not in messages[0]['content']


@pytest.mark.parametrize('context', [
    dict(current_answers=[{'text': '選択済み', 'ai_question_context': 'どんな場面ですか？'}]), dict(kokoro_comparison='既存の比較'), dict(prior_answers=['先の回答']),
    dict(watashi_map_reception='既存の傾向'), dict(past_user_records=['過去']), dict(interpretation_corrections=['訂正']),
])
def test_no_shortcut_for_richer_material(context):
    base = [dict(role='system', content='base')]
    assert focus_messages(base, request('笑い死ぬ。', '動画を見た。', **context)) is base
