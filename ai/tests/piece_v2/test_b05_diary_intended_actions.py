"""A wish or plan must not be published in place of its written outcome."""
import pytest
import test_emlis_two_preparations as questions
import test_piece_model_long_memo as saved
from piece_v2_linked_diary import linked_diary_fields
from test_b05_diary_linked_fields import _prepare
from test_piece_later_replies import _make_piece, _request

# Pytest discovers these fixtures by their shared names.
consent = questions.consent
saved_piece_db = saved.saved_piece_db
saved_piece_visual_db = saved.saved_piece_visual_db


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action,join', [
    ('今日は早く帰りたかったけど、', '結局、帰れなかった', True),
    ('今日は早く帰るつもりだった。', '結局、帰れなかった。', False),
    ('今日は散歩しようと思っていた。', '雨が降っていたので散歩しなかった。', False),
    ('日記を書くつもりだったのに', '書けなかった', True),
    ('日記を書きたかった。', '書けなかった。', False),
    ('今朝は早く起きたかった', '起きられなかった', False),
    ('久しぶりにピアノを弾きたかった', '少しだけ弾いた', False),
    ('今日は本を読もうと思ってた', '結局、読まなかった', False),
])
def test_intended_and_actual_action_survive_saved_reread(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action, join):
    db = saved_piece_visual_db
    seen, state = _prepare(db, monkeypatch, tier, memo, action, [memo, action])
    consent(state['owner'])
    result = saved._finish_saved_request(db, monkeypatch, state, fixed_image_format=True)
    assert len(seen) == 1
    slots = seen[0]['prepared']['control']['field_slots']
    assert {key: slot['literal'] for key, slot in slots.items()} == {'memo_0': memo, 'memo_action_1': action}
    expected = [memo + action] if join else [memo, action]
    assert result['detail']['content_payload']['body_blocks'] == expected
    assert result['detail']['piece_text'] == result['preview']['piece_text'] == '\n\n'.join(expected)
    assert result['detail']['visual_recipe']['aspect_ratio'] == '9:16'
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('memo,action', [
    ('写真を撮りたかったけど', '撮れなかった'),
    ('寝る前に少しだけ本を読もうと思ってた', '結局、読めなかった'),
    ('日記を書こうと思っていました。', '書けませんでした。'),
    ('今朝は走りたかったけど、', '雨が降っていたので走れなかった。'),
    ('朝は散歩をする予定だった', '雨が降っていたのでやめた'),
    ('今日はゆっくり休みたかった', '結局、休めなかった'),
    ('新しい靴を買おうと思ってた。', '結局、買わなかった。'),
    ('早めに寝ようと思ってた', 'なかなか寝られなかった'),
    ('帰宅後に部屋を片付けようと思った。', '結局、片付けられなかった。'),
    ('今日は泳ごうと思ってた', '泳げた'),
    ('今日は日記をつけたかった', '日記をつけられなかった'),
    ('今日は絵を描く予定だった', '少しだけ描いた'),
    ('明日こそは本を読みたい', '今日は読めなかった'),
    ('小説を読みたかったけど', '少ししか読めなかった'),
])
def test_omitted_object_and_given_amount_preserved(memo, action):
    request = _request(memo, action, 'plus')
    text = _make_piece(request, dict(memo_0=memo, memo_action_1=action))
    assert text == memo + ('' if memo.endswith(('けど', 'けど、')) else '\n\n') + action
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo))


@pytest.mark.parametrize('memo,action', [
    ('日記を書きたかった。', '手紙を書いた。'),
    ('日記を書きたかった。', '絵を描いた。'),
    ('日記を書きたかった。', '妹が書いた。'),
    ('日記を書きたかった。', '書くつもり。'),
    ('私は日記を書きたかった。', '母は書けた。'),
    ('姉が日記を書きたかった。', '書けた。'),
    ('日記を書きたかった。', '書いたと聞いた。'),
    ('日記を書きたかった。', '書いた。訂正、書かなかった。'),
    ('本を読む予定だった', '時間がなかったので、'),
    ('今日は散歩しようと思っていた。', '雨が降っていたので父は散歩しなかった。'),
    ('明日こそは本を読みたい', '昨日は読めなかった'),
    ('本を読むつもりだったけど、', '山本さんが読んだ。'),
    ('本を読みたかった', '結局、読んだ。公開しないで。'),
])
def test_another_target_or_speaker_cannot_complete_the_plan(memo, action):
    assert linked_diary_fields(_request(memo, action, 'premium').source) is None


@pytest.mark.parametrize('changed', [
    '読めた', '読んだ', '読まなかった', '明日は読める', '昨日は読めなかった',
    '小説を読めなかった', '疲れていたので読めなかった', '妹が読めなかった',
])
def test_no_invented_cause_timing_subject_or_changed_outcome(changed):
    memo = '寝る前に本を読みたかった'
    request = _request(memo, '読めなかった', 'free')
    assert _make_piece(request, dict(memo_0=memo, memo_action_1='読めなかった')) == memo + '\n\n読めなかった'
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo, memo_action_1=changed))
