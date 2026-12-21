"""A decision can keep a second reason even when the first is corrected twice."""

import pytest

from cocolon_meaning_experience_engine.piece_consultation_episode import saved_request_and_reply
from test_piece_later_replies import _make_piece, _request


SCENES = (
    '同僚から休日出勤を頼まれた。先約があったし、準備する時間もなかったので、私は断った。訂正、先約があったのではなく、体調が悪かった。',
    '近所の人と知り合いたかったし、星を見たかったので、私は星空観察会の受付を引き受けた。訂正、星を見たかったのではなく、地域の活動を支えたかった。',
    '先輩から展示物の搬入を頼まれた。予定があったし、翌朝が早かったので、私は断った。訂正、翌朝が早かったのではなく、車が使えなかった。再訂正、車が使えなかったのではなく、腰を痛めていた。',
    '私は後輩から資料整理を頼まれた。時間があったし、経験もあったので、引き受けた。訂正、「時間があった」ではなく「予定が空いた」です。',
    '私は上司から会議の書記を頼まれました。先約があったし、体調も悪かったので、断りました。訂正、「体調が悪かった」ではなく「通院の予定があった」です。',
    '友人から朗読会の司会を頼まれた。人前で話したかったし、時間もあったので、私は引き受けた。朗読会の司会を引き受けた理由を「人前で話したかった」から「友人を応援したかった」に訂正した。',
    '時間がなかったし、雨が強かったので、私はバスで帰った。訂正、雨が強かったのではなく、荷物が重かった。',
    '体を動かしたかったし、交通費を節約したかったので、私は川沿いを歩いた。訂正、体を動かしたかったのではなく、気分転換をしたかった。',
    '疲れていたし、洗い物を減らしたかったので、私は惣菜を買って帰った。訂正、疲れていたのではなく、時間がなかった。再訂正、時間がなかったのではなく、気力が残っていなかった。',
)


@pytest.mark.parametrize('index', range(len(SCENES)))
@pytest.mark.parametrize('boundary', ('one_field', 'after_first', 'before_last'))
def test_original_decision_and_ordered_edits_are_kept_as_a_whole(index, boundary):
    scene = SCENES[index]
    split = (0 if boundary == 'one_field' else scene.index('。') + 1 if boundary == 'after_first'
             else scene.rindex('。', 0, -1) + 1)
    memo, action = (scene[:split], scene[split:]) if split else (scene, '')
    tier = ('free', 'plus', 'premium')[(index + ('one_field', 'after_first', 'before_last').index(boundary)) % 3]
    req = _request(memo, action, tier)
    slots = {'memo_0': memo}
    if action:
        assert saved_request_and_reply(memo, action)
        slots['memo_action_1'] = action
    assert _make_piece(req, slots) == '\n\n'.join(slots.values())
    # Omitting the latest correction, or using only the surviving reason,
    # would misrepresent the author's account.
    final = next(reversed(slots))
    with pytest.raises(ValueError):
        _make_piece(req, {**slots, final: slots[final][:-1].rpartition('。')[0] + '。'})
    partial = {key: value.replace('し、' + scene.partition('し、')[2].partition('ので')[0], '')
               for key, value in slots.items()}
    assert partial != slots
    with pytest.raises(ValueError):
        _make_piece(req, partial)


@pytest.mark.parametrize('correction', (
    '訂正、先約があったのではなく、体調が悪かった。再訂正、先約があったのではなく、腰を痛めていた。',
    '訂正、先約があったのではなく、準備する時間がなかった。',
    '訂正、予定があったのではなく、体調が悪かった。',
    '訂正、「先約があった」ではなく「友人が断った」です。',
    '訂正、「先約があった」ではなく「体調が悪かったらしい」です。',
    '訂正、先約があったのではなく、体調が悪かった。と同僚が言った。',
    '訂正、先約があったのではなく、体調が悪かった。撤回した。',
    '休日出勤を引き受けた理由を「先約があった」から「体調が悪かった」に訂正した。',
    '書記を断った理由を「先約があった」から「体調が悪かった」に訂正した。',
    '訂正、体調が悪かった。',
    '訂正、先約があったのではなく、先約があった。',
))
def test_each_correction_needs_one_current_reason_and_the_same_decision(correction):
    first, decision, *_ = SCENES[0].split('。')
    assert not saved_request_and_reply(first + '。', decision + '。' + correction)


@pytest.mark.parametrize('memo,action', (
    ('同僚から設営と片付けを頼まれた。', '先約があったし、疲れていたので、私は断った。'),
    ('同僚から設営を頼まれた。', '先約があったし、疲れていたので、友人が断った。'),
    ('同僚から設営を頼まれた。', '先約があったし、疲れていたので、私は片付けを断った。'),
    ('私は同僚から設営を頼まれた。', '先約があったし、疲れていたので、僕は断った。'),
    ('私は同僚から設営を頼まれた。', '先約があったし、先約もあったので、断った。'),
    ('私は同僚から設営を頼まれた。', '先約があったので、断った。'),
))
def test_do_not_guess_the_person_task_or_reason(memo, action):
    assert not saved_request_and_reply(memo, action + '訂正、先約があったのではなく、体調が悪かった。')


@pytest.mark.parametrize('edit', (
    '訂正、先約があったのではなく、試験と重なった。',
    '「体調が悪かった」ではなく「腰を痛めていた」です。',
    '訂正、翌朝が早かったのではなく、通院の予定があった。',
    '配達を断った理由を「体調が悪かった」から「車が使えなかった」に訂正した。',
))
def test_an_edit_can_identify_the_middle_reason_of_three(edit):
    memo = '同僚から配達を頼まれた。'
    action = '先約があったし、体調も悪かったし、翌朝も早かったので、私は断った。' + edit
    req = _request(memo, action, 'plus')
    assert saved_request_and_reply(memo, action)
    assert _make_piece(req, dict(memo_0=memo, memo_action_1=action)) == memo + '\n\n' + action
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo, memo_action_1=action.replace('体調も悪かったし、', '')))
