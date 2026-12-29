"""A hope or a hesitation belongs to the saved thought, in its original tense."""

import pytest
import test_b05_diary_meeting as meeting
from piece_v2_submitted_note import saved_submitted_note
from test_b05_diary_meeting import _finish_saved_request, _request, _saved
from test_piece_daily_sequence import _reject_resealed_edit

consent = meeting.consent
saved_piece_db = meeting.saved_piece_db
saved_piece_visual_db = meeting.saved_piece_visual_db

_STAGE = '明日は本番。\n最後まで頑張れますように。'
_HESITATION = '楽しみ。\nというか、緊張してる。'
_WORDS = '言えなかった\n今度こそちゃんと言いたい'
_TASKS = 'やることいっぱい。\n何からやろう？'
_ACTION = '帰りに見本さんへ連絡。宛先は sample@example.invalid。'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo', [
    _STAGE, _HESITATION, _WORDS, _TASKS,
    '楽しみ！\nというか、緊張してる…！',
    '緊張してる。\nでも楽しみ。\n明日はうまくいきますように。',
    'なんとかなる。たぶん。',
    'きっと大丈夫。\nたぶん。',
    'もうすぐ休み！！やったー！！',
    '今日ぐらいはゆっくりしよう。',
    'やっと寝られる。おやすみなさい。',
    '今日はここまで。明日またやろう。',
    'ありがとう。今度はちゃんと伝えたい。',
    '今度こそ。\nうまくいきますように。',
    '次はもう少しうまくできるといいな。',
    '今度こそうまくいきますように。',
    '今日も休めなかったけど、明日は休めるといいな。',
    '寝て起きたら忘れてるといいな。',
    '明日も穏やかに過ごせますように。',
    'いつか友達に会えるといいな。',
    'またいつか会えますように。',
    'またいつか会いたい！会えるといいな！',
    '朝から雨！明日は晴れるといいな！',
])
def test_wish_or_correction_preserves_the_entire_saved_thought(memo, tier):
    note = saved_submitted_note(_request(memo, None, tier).source)
    assert note is not None
    assert note.body_blocks == tuple(memo.splitlines())
    assert note.piece_text == '\n\n'.join(memo.splitlines())


@pytest.mark.parametrize('memo', [
    'また会えるといいな！',
    'また会えるといいな!',
    '今夜はちゃんと寝られるといいな！',
    '楽しみ。というか。',
    'やることいっぱい。何から。',
    '明日は面接。うまくいきますよう。',
    '今度こそ。\nうまく。',
    '今度こそ。\nあの人に会えるといいな。',
    '明日は面接。三角晴代に会えますように。',
    'もうすぐ旅行。三角さんと会えるといいな。',
    '明日は妹の病名がわかりますように。',
    '言えなかった\nももちゃんと言いたい',
    '言えなかった\n今度こそちゃんと遊びたい',
    '言えなかった\n今度こそちゃんと三角さんに言いたい',
    '言えなかった\n今度こそちゃんと言いたい\n投稿しないで',
    '言えなかった\n今度こそちゃんと言いたい\nメールは sample@example.invalid',
    'もうすぐ休み。住所は東京都新宿区。',
    '明日は面接。投稿しないで。',
    _STAGE + '誰にも言わないで。',
    _TASKS + '公開しないで。',
    _HESITATION + '共有しないで。',
])
def test_do_not_take_over_an_existing_short_plan_or_admit_unknown_details(memo):
    assert saved_submitted_note(_request(memo, None, 'free').source) is None


@pytest.mark.parametrize(('memo', 'changed'), [
    (_STAGE, ['明日は本番。', '最後まで頑張れた。']),
    (_STAGE, [_STAGE.splitlines()[0], _ACTION]),
    (_HESITATION, _HESITATION.splitlines()[::-1]),
    (_TASKS, ['やることいっぱい。', '何からやろう。']),
    (_WORDS, ['言えなかった', '今度こそちゃんと言いたい。']),
    ('なんとかなる。たぶん。', ['なんとかなる。']),
])
def test_resealed_edits_cannot_remove_or_resolve_uncertainty(memo, changed):
    _reject_resealed_edit(memo, _ACTION, changed)


@pytest.mark.parametrize(('tier', 'memo'), [('free', _WORDS), ('plus', _HESITATION), ('premium', _STAGE)])
def test_save_and_reread_keep_only_the_writers_words(saved_piece_visual_db, monkeypatch, consent, tier, memo):
    db = saved_piece_visual_db
    state = _saved(db, monkeypatch, tier, memo, _ACTION)
    consent(state['owner'])

    def no_model(*args, **kwargs):
        pytest.fail('A complete saved wish must not go to a writer')

    monkeypatch.setattr('piece_model_source.application_piece_model_source', no_model)
    monkeypatch.setattr('piece_model_source.call_piece_model_source', no_model)
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True, expected_piece_author_calls=0)
    assert result['original']['memo'] == memo and result['original']['memo_action'] == _ACTION
    assert result['detail']['visibility_scope'] == 'private'
    assert result['preview']['safety_state'] == result['detail']['content_status'] == 'ready'
    assert result['detail']['content_payload']['body_blocks'] == memo.splitlines()
    assert result['preview']['piece_text'] == result['detail']['piece_text'] == '\n\n'.join(memo.splitlines())
