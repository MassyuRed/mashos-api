"""Do not separate a reply from a later explanation or correction."""
import pytest

from cocolon_meaning_experience_engine.piece_consultation_episode import _request_decision
from piece_v2_linked_diary import standalone_daily_state
from test_piece_later_replies import (
    BACKGROUND, _make_piece, _request, check_blocks, long_piece_memo_span,
)


SCENES = (
    '私は友人から撮影と司会を頼まれた。両方断った。その後、司会だけ引き受けた。',
    '私は先輩から受付を頼まれた。一度断った。翌日、午後が空いたので、引き受けた。',
    '私は同僚から会議の記録を頼まれた。先約があったので断った。その後、予定が変わったので引き受けた。',
    '友人から演奏会の受付を頼まれた。私は一度断った。翌日、午後だけならできるので、引き受けた。',
    '私は先生から合唱の伴奏を頼まれた。練習の時間がないので断った。訂正、断ったのは本番が試験と重なったからだ。',
    '私は先輩から広報を頼まれた。私は引き受けた。引き受けたのは、経験があったからだ。訂正、引き受けたのは、挑戦したかったからだ。',
    '僕は同僚に資料作りを頼まれた。僕は一度断った。その後、締め切りが延びたので引き受けた。',
    '私は後輩から会場の案内を頼まれました。最初は断りました。後日、午前中だけならできるので引き受けました。',
    '私は友人から衣装作りを頼まれた。手伝いたかったので引き受けた。翌朝、仕事が入ったので断った。',
    '姉から買い出しを頼まれた。私は疲れていたので断った。訂正、断ったのは時間がなかったからだ。',
    '僕は母から庭の手入れを頼まれた。手が空いていたので引き受けた。訂正、引き受けたのは外に出たかったからだ。',
    '私は友達から映画の撮影を頼まれた。私は断った。断ったのは雨の予報だったからだ。訂正、断ったのは、先約があったからだ。',
)
STATES = (
    'すごく楽しみ',
    'なんとなく不安',
    '眠れなかった',
    'なんか落ち込む',
    '今日は疲れました',
    '明日が楽しみ',
    '明日が心配',
    '今日はあまり眠れなかった',
    'ちょっと焦った',
    'やっぱり無理だった',
    'なんにもしたくない',
)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('scene', SCENES)
def test_reply_grounds_stay_in_the_original_order(scene, tier):
    check_blocks(tier, scene)
    memo, action = scene.split('。', 1)
    req = _request(memo + '。', action, tier)
    assert _make_piece(req, {'memo_0': memo + '。', 'memo_action_1': action}) == memo + '。\n\n' + action
    with pytest.raises(ValueError):
        _make_piece(req, {'memo_0': memo + '。', 'memo_action_1': action.split('。')[0] + '。'})
    assert long_piece_memo_span(BACKGROUND + scene, action='訂正、姉のことです。') is None


@pytest.mark.parametrize('state', STATES)
def test_complete_diary_without_a_stop(state):
    assert _make_piece(_request(state, '', 'free'), {'memo_0': state}) == state


@pytest.mark.parametrize('incomplete', ['不安で', '明日が楽しみだけど', '妹が眠れなかった', '落ち込むって聞いた', '「疲れました」'])
def test_unfinished_or_attributed_does_not_stand_alone(incomplete):
    assert not standalone_daily_state(incomplete)


@pytest.mark.parametrize('bad', [
    SCENES[0].replace('司会だけ', ''), SCENES[1].replace('引き受けた', '弟が引き受けた'),
    SCENES[1].replace('午後が空いたので、', ''), SCENES[1].replace('引き受けた', '引き受けるか迷った'),
    SCENES[4].replace('訂正、断ったのは', '訂正、引き受けたのは'),
    SCENES[4].replace('訂正、', '再訂正、'), SCENES[4].replace('本番が', '母が断ったのは本番が'),
    SCENES[4] + '実際は先輩の話だった。', SCENES[9].replace('時間がなかった', '時間がないと聞いた'),
])
def test_wrong_subject_or_unverified_change_cannot_be_linked(bad):
    assert not _request_decision([s + '。' for s in bad[:-1].split('。')])
