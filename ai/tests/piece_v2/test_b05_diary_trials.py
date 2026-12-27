"""A first attempt or retry is not proof of success."""
import pytest
import test_emlis_two_preparations as questions

from piece_v2_linked_diary import linked_diary_fields
from test_b05_diary_linked_fields import _prepare
from test_piece_later_replies import _make_piece, _request
import test_piece_model_long_memo as saved
from test_piece_model_long_memo import _finish_saved_request

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db
saved_piece_visual_db = saved.saved_piece_visual_db


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action,join', [
    ('難しそうだったけど、', '初めてパンを焼いてみた。意外とうまくできた。', True),
    ('自分には無理だと思ってた', '久しぶりにギターを弾いてみたら、少しだけ弾けた', False),
    ('簡単にできると思っていた。', '初めてスープを作ってみたけど、思ったより難しかった。', False),
    ('一人だと緊張しそうだった', '初めて一人で映画館に行ってみた。思ったより気楽だった。', False),
    ('前はうまくできなかったので、', 'もう一度ピアノを弾いてみた。今回は最後まで弾けた。', True),
    ('うまくできるか不安だった。', '初めて自分でお弁当を作ってみた。', False),
    ('前回は楽しかったから', '久しぶりに絵を描いてみたけど、今回はあまり楽しめなかった', True),
    ('思ったより時間がかかりそうだった', '試しに日記を書いてみたら、案外すぐに書けた', False),
    ('前よりできる気がした', 'もう一度クッキーを焼いてみたけど、また失敗した', False),
    ('いつもと違うことをしてみたかったので、', '初めて美術館に行ってみたら、予想以上に楽しかった。', True),
])
def test_original_outlook_and_entire_trial_survive_reread(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action, join):
    db = saved_piece_visual_db
    seen, state = _prepare(db, monkeypatch, tier, memo, action, [memo, action])
    consent(state['owner'])
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True)
    assert len(seen) == 1
    slots = seen[0]['prepared']['control']['field_slots']
    assert [(s['field_path'], s['literal']) for s in slots.values()] == [('memo', memo), ('memo_action', action)]
    expected = [memo + action] if join else [memo, action]
    detail = result['detail']
    assert detail['content_payload']['body_blocks'] == expected
    assert detail['piece_text'] == result['preview']['piece_text'] == '\n\n'.join(expected)
    assert detail['visual_recipe']['aspect_ratio'] == '9:16'
    assert (result['original']['memo'], result['original']['memo_action']) == (memo, action)
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('memo,action,join', [
    ('前回は失敗したけど、', 'もう一度ケーキを焼いてみた。今回はうまく焼けた。', True),
    ('前は難しかった', 'もう一回本を読んでみたけれど、最後まで読めなかった', False),
    ('普段はあまりやらないけど、', '今日は自分でおにぎりを作ってみた', True),
    ('ひとりだと緊張しそうだった。', '思い切ってひとりで喫茶店に行ってみた。案外気楽だった。', False),
    ('簡単にできると思っていました。', 'はじめてカレーを作ってみましたが、思っていたより難しかったです。', False),
    ('時間がかかりそうだった', '試しに小説を読んでみたら、案外すぐに読めた', False),
    ('今度はできる気がした', 'もう一度ギターを弾いてみたけど、全然弾けなかった', False),
    ('難しいと思っていた', '初めて絵を描いてみたら、うまく描けた', False),
    ('うまくできるかどうか心配だった。', '初めてピアノを弾いてみた。', False),
    ('緊張しそうだったけど、', '初めて自分で病院に電話してみた。', True),
    ('普段はしないけれど、', '久しぶりに映画を観てみた。最後まで観られた。', True),
    ('不安だった', '今朝は一人で図書館に行ってみた。思ったより楽しかった。', False),
    ('失敗しそうだった', '自分でお菓子を作ってみたら、うまくできた', False),
    ('楽しそうだった', 'はじめてベースを弾いてみた', False),
])
def test_keep_the_trial_without_inventing_a_conclusion(memo, action, join):
    req = _request(memo, action, 'plus')
    assert _make_piece(req, dict(memo_0=memo, memo_action_1=action)) == memo + ('' if join else '\n\n') + action
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo))


@pytest.mark.parametrize('changed', [
    '久しぶりにギターを弾いてみた', '少しだけ弾けた',
    '久しぶりにギターを弾いてみたら、弾けた', '久しぶりにギターを弾いてみたら、最後まで弾けた',
    '初めてギターを弾いてみたら、少しだけ弾けた', '久しぶりにギターを弾いてみたら、少ししか弾けなかった',
    '久しぶりにピアノを弾いてみたら、少しだけ弾けた', '久しぶりにギターを弾いてみたら、妹が少しだけ弾けた',
])
def test_cannot_change_timing_action_or_degree_of_success(changed):
    req = _request('自分には無理だと思ってた', '久しぶりにギターを弾いてみたら、少しだけ弾けた', 'premium')
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0='自分には無理だと思ってた', memo_action_1=changed))


@pytest.mark.parametrize('memo,action', [
    ('前回は失敗した', '初めてクッキーを焼いてみた。成功した。'),
    ('前は楽しかった', 'はじめてピアノを弾いてみた'),
    ('一人だと緊張しそうだった', '初めて映画館に行ってみた'),
    ('難しそうだったけど、', 'ギターを弾いてみた。少しだけ書けた。'),
    ('うまくできるか不安だった', '小説を読んでみたら、書けた。'),
    ('うまくできるか不安だった', '会議に出てみたら、出せた。'),
    ('初めてで難しかった', 'それをやってみた'),
    ('前回は失敗した', '今度は自分でやってみようと思う'),
    ('難しそうだったけど、', 'もう一度クッキーを焼いてみたら、'),
    ('難しそうだったけど、', 'もう一度クッキーを焼いてみたらしい。'),
    ('難しそうだったけど、', '夫がもう一度クッキーを焼いてみた。'),
    ('難しそうだったけど、', 'もう一度妻がパンを焼いてみた。成功した。'),
    ('難しそうだったけど、', 'もう一度パンを焼いてみた。妹が成功した。'),
    ('難しそうだったけど、', '初めてパンを焼いてみた。これは公開しないで。'),
    ('難しそうだったけど、', '初めてパンを焼いてみた。訂正、焼いていない。'),
    ('母は難しいと思っていた', '初めてパンを焼いてみた。成功した。'),
])
def test_never_guess_a_speaker_an_attempt_or_an_unrelated_ability(memo, action):
    assert linked_diary_fields(_request(memo, action, 'free').source) is None
