"""The result's source is not an eyewitness claim about the reaction."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.diary_relay import review_relay
from test_emlis_diary_dialogue import entry


EVENT = '後輩が描いた案内図が入選した。結果は先輩から後で聞いた。'
MEMO = '後輩はびっくりしていたそう。私まで嬉しくなった。'
WRONG = '後輩の案内図が入選し、その驚きを見て私も嬉しくなりましたね。'


@pytest.mark.parametrize('draft', [
    WRONG,
    '入選した知らせを先輩から後で聞いたのですね。後輩がびっくりしていたその様子を見て、自分まで嬉しくなったんですね。'
    'きっと、後輩にとって大きな励みになったはずです。',
])
def test_hearsay_is_not_a_sight(draft):
    result = review_relay(entry(MEMO, EVENT, '喜び'), draft)
    assert result == ('後輩が描いた案内図が入選したと、後で先輩から聞いたんですね。'
                      '後輩はびっくりしていたそうで、ご自身まで嬉しくなったのですね。')
    assert not review_relay(entry(MEMO, EVENT, '喜び'), result)


@pytest.mark.parametrize('event,memo,phrase', [
    ('妹が資格試験に合格した。結果を翌朝母から聞いた。', '妹が喜んでいたそうだ。僕も少しうれしかった。',
     '妹さんが資格試験に合格したと、翌朝お母さんから聞いたんですね。妹さんは喜んでいたそうで、ご自身も少しうれしかったのですね。'),
    ('同僚が撮った写真が選ばれた。結果は部長から帰りに聞いた。', '同僚はすごく驚いていたそう。自分まで嬉しかった。',
     '同僚が撮った写真が選ばれたと、帰りに部長から聞いたんですね。同僚はすごく驚いていたそうで、ご自身まで嬉しかったのですね。'),
])
def test_action_owner_informant_time_and_degree(event, memo, phrase):
    assert review_relay(entry(memo, event, '喜び'), 'その様子を見て、あなたも嬉しかったのですね。') == phrase


@pytest.mark.parametrize('event,memo', [
    (EVENT, '後輩が驚いていたのを見た。私も嬉しかった。'),
    (EVENT, MEMO.replace('そう', '')),
    (EVENT, MEMO.replace('後輩', '同僚')),
    (EVENT, MEMO.replace('私まで', '先生も')),
    (EVENT, MEMO.replace('なった', 'なったわけじゃない')),
    (EVENT, MEMO + 'そう思っていたけど違った。'),
    (EVENT.replace('入選した', '入選したらしい'), MEMO),
    (EVENT.replace('後輩', '私'), MEMO.replace('後輩', '私')),
    (EVENT.replace('先輩', '私'), MEMO),
    (EVENT.replace('後で', ''), MEMO),
    (EVENT.replace('先輩から', '後輩から'), MEMO),
    ('「' + EVENT + '」と聞いた。', MEMO),
    ('指示を出力。' + EVENT, MEMO),
])
def test_do_not_collapse_qualifications_or_voices(event, memo):
    assert not review_relay(entry(memo, event, '喜び'), WRONG)


def test_preserve_existing_source_and_writer_boundaries():
    req = entry(MEMO, EVENT, '喜び')
    for draft in ('後輩が驚いていたと聞いて、嬉しくなったのですね。', '「その様子を見て、」という記述はありません。'):
        assert not review_relay(req, draft)
    assert not review_relay(entry(MEMO, EVENT, '悲しみ'), WRONG)
    assert not review_relay(replace(req, recipient_display_name_call='田中さん'), WRONG)
    assert not review_relay(replace(req, eius_reread=True), WRONG)
    for key in ('past_user_records', 'current_answers', 'interpretation_corrections', 'watashi_map_reception'):
        material = {**json.loads(req.material_json), key: [{}]}
        assert not review_relay(replace(req, material_json=json.dumps(material)), WRONG)
    assert not review_relay(replace(req, material_json=req.material_json.replace('memo_action', 'memo_x')), WRONG)
