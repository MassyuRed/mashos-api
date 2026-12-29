"""Two wishes or a quoted expression belong to their writer in their original order."""

import pytest
import test_b05_diary_meeting as meeting
from piece_v2_submitted_note import saved_submitted_note
from test_b05_diary_meeting import _finish_saved_request, _request, _saved
from test_piece_daily_sequence import _reject_resealed_edit

consent = meeting.consent
saved_piece_db = meeting.saved_piece_db
saved_piece_visual_db = meeting.saved_piece_visual_db

_WISH = '誰かと話したい。\nでも一人でいたい。'
_CONTRAST = '「大丈夫」って言ったけど、本当はしんどい。'
_WORDS = '「頑張れ」より「頑張ったね」って言ってほしかった。'
_ACTION = '帰りに見本さんへ連絡した。宛先は sample@example.invalid。'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo', [
    _WISH, _CONTRAST, _WORDS,
    '誰かと話したい。でも一人でいたい。',
    '誰かと話したい\nでも一人でいたい',
    '一人でいたいけど、誰かと話したい。',
    '一人でいたい気持ちもある。でも、誰かと一緒にいたい気持ちもある。',
    '人と関わるのは好きだけど、一人の時間も好き。どちらかに決めなくていい。',
    '少し休みたい。ちょっとだけでいいから。',
    '休みたい。でもやりたいこともある。',
    '興味はある。けど怖い。',
    '不安。楽しみ。どっちもある。',
    'なんかもやもやする。なんでだろう。',
    'もうほんまにしんどい。寝よ。',
    'よくやったよ、自分。',
    '好きなことをしていると時間があっという間に過ぎる。',
    '「またね」って、いい言葉だな。',
    '「ありがとう」って自分に言ってあげたい。',
    '自分に「もう休んでいいよ」と言いたい。',
    '「頑張れ」って言葉より「よく頑張ったね」のほうがうれしい。',
    '「頑張れ」より\n「頑張ったね」って言ってほしかった。',
    '「大丈夫？」より「お疲れさま」の方が嬉しかった。',
    '「嫌い」より「寂しい」の方が近い。',
])
def test_keep_the_complete_written_thought(memo, tier):
    note = saved_submitted_note(_request(memo, None, tier).source)
    assert note is not None
    assert note.body_blocks == tuple(memo.splitlines())
    assert note.piece_text == '\n\n'.join(memo.splitlines())


@pytest.mark.parametrize('memo', [
    '一人でいたい。どっちもある。',
    '一人でいたいけど。',
    '一人でいたい。でもあの人と話したい。',
    '一人でいたい。三角晴代と話したい。',
    '誰かと話したい。あれを見てほしい。',
    '誰かと話したい。それでも。',
    'よくやったよ、三角晴代。',
    '「大丈夫」って言ったけど、本当は。',
    '「大丈夫」って言ったけど、彼女は入院中。',
    '「大丈夫」って言ったけど、例子さんは泣いた。',
    '「頑張れ」ゆり「頑張ったね」って言ってほしかった。',
    '「頑張れ」\nより「頑張ったね」って言ってほしかった。',
    '「頑張れ」よ\nり「頑張ったね」って言ってほしかった。',
    '「頑張れ」より「見本さん」って言ってほしかった。',
    '「頑張れ」より「sample@example.invalid」って言ってほしかった。',
    'より「頑張ったね」って言ってほしかった。',
    _CONTRAST + '誰にも言わないで。',
    _WORDS + '公開しないで。',
    _WISH + '投稿しないで。',
])
def test_keep_identity_privacy_and_reference_checks(memo):
    assert saved_submitted_note(_request(memo, None, 'free').source) is None


@pytest.mark.parametrize(('memo', 'edited'), [
    (_WISH, _WISH.splitlines()[::-1]),
    (_WISH, [_WISH.splitlines()[0], _ACTION]),
    (_CONTRAST, ['「大丈夫」って言った。']),
    (_WORDS, [_WORDS.replace('頑張ったね', '大丈夫')]),
    (_WORDS, [_WORDS[:-1]]),
])
def test_recomputed_hashes_cannot_change_a_wish_or_a_quote(memo, edited):
    _reject_resealed_edit(memo, _ACTION, edited)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo', [_WISH, _WORDS])
def test_reread_only_the_original_wishes(saved_piece_visual_db, monkeypatch, consent, tier, memo):
    db = saved_piece_visual_db
    state = _saved(db, monkeypatch, tier, memo, _ACTION)
    consent(state['owner'])

    def no_model(*args, **kwargs):
        pytest.fail('A complete saved thought must not go to a writer')

    monkeypatch.setattr('piece_model_source.application_piece_model_source', no_model)
    monkeypatch.setattr('piece_model_source.call_piece_model_source', no_model)
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True, expected_piece_author_calls=0)
    assert result['original']['memo'] == memo and result['original']['memo_action'] == _ACTION
    assert result['detail']['visibility_scope'] == 'private'
    assert result['preview']['safety_state'] == result['detail']['content_status'] == 'ready'
    assert result['detail']['content_payload']['body_blocks'] == memo.splitlines()
    assert result['preview']['piece_text'] == result['detail']['piece_text'] == '\n\n'.join(memo.splitlines())
