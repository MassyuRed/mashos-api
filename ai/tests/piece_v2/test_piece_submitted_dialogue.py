"""Re-prove the full submitted thought, including brief reactions and speaker turns."""

import pytest
import test_b05_diary_meeting as meeting
from piece_v2_submitted_note import saved_submitted_note
from test_b05_diary_meeting import (
    _finish_saved_request,
    _request,
    _saved,
)

consent = meeting.consent
saved_piece_db = meeting.saved_piece_db
saved_piece_visual_db = meeting.saved_piece_visual_db

_DINNER = 'お母さん：「何時に帰る？」\n私：「九時かな」\nお父さん：「夕飯は？」\n私：「やっぱり遅くなりそう。先に食べてて」'
_REPLAY_CASES = (
    '友人が『少し話せる？』と聞いた。\n私は『うん』と答えた。',
    '『今日は行く』と答えた。いや、『明日なら行ける』と言い直した。',
    '“そうだね”と言った。やっぱり違う。“まだ迷っている”と言い直した。',
    'やったー！',
    'うれしい！😊',
    'よかった！😊',
    'うれしかった！😊',
    'やった！😄\nうれしい！😊',
    'うれしい😊',
    'よかった😊',
    'おつかれさま！🥱',
    'おつかれさま！😊\nおやすみ！🥱',
    'おつかれさま！😊\nおやすみ！',
    'おつかれさま😊！',
    'おつかれさま！😊おやすみ！🥱',
    'おつかれさま！ 😊',
    'おつかれさま！☺️',
    'おつかれさま🥹',
    'おつかれさま😊\nおやすみ🥱',
    '今日はおつかれさま🥹\nおやすみなさい',
    'おつかれさまでした\nおやすみなさい',
    '今日もおつかれさま😌\nよく頑張ったね、私',
    'うれしい🥰',
    'うれしい。😊',
    'よかった。😊',
    'うれしかった。😊',
    '嬉しい！\nよかった',
    'よかった！\n嬉しい',
    'うれしい！\nよかった',
    '疲れた！\nおやすみ',
    'うれしい\nよかった！',
    'うれしい！\nうれしい',
    '最高！',
    '今日も一日お疲れ様！',
    '今日はねむすぎる！',
    'よかったー！！',
    '明日もうまくいくかな？',
    'つらっ！',
    'おやすみなさい！',
    '今日も一日おつかれさま！',
    'おつかれさま',
    '今日もおつかれさま。\nおやすみ！',
    'できた！！',
    'やった！\nうれしすぎる！！',
    'うそ！？',
    'よく頑張ったね、私！',
    'これでよかったのかな？',
    '本当にこれで良かったのかな。',
    '帰りたくない！！',
    'また行きたい！？',
    '今日も一日おつかれさま！！😊',
    '疲れたけど楽しかった！？',
    'えっ！？',
    'だるい！',
    'ありがとう！',
    '明日からまた頑張る！',
    'しんどい？',
    '今は、無理。',
    'お母さんとお父さんが笑っていた。',
    _DINNER,
    'お母さんが「お父さんに伝えた？」と聞いた。',
    '行ける。いや、今は無理。',
)
_EXCHANGES = _REPLAY_CASES + (
    '「急いでない？」と聞かれて、私は『大丈夫』と答えた。',
    '『またね』『また明日』『また来週』。',
    '今日も一日お疲れ様でした！\nおやすみなさい！',
    'やった～！ 最高！！',
    '本当によかった！\n今日はしあわせだなぁ！',
    'やっとできた！よかったぁ！',
    '自分、お疲れさま！',
    '嬉しくなかった！？',
    'めっちゃおいしかった！！',
    'めっちゃ楽しかった！\nまたね！',
    'おはよう！\n今日も頑張ろう！',
    'なんで！？\nどうして？',
    'やった〜。',
    'わーい！',
    'うれしー！',
    'いえーい！',
    'イェーイ！',
    'よっしゃー！',
    'がんばろう！！',
    'おつかれ自分！',
    '明日はきっとうまくいくかな？',
    'ムリ！',
    'よく頑張ったよ、自分！',
    '今夜はもう寝たい！',
    'いいね！',
    'ありがとう〜！',
    'やだった！',
    'あー！',
    'うわぁ！',
    'ああ、もう！',
    'あー、もう無理。',
    '今日は、無理。',
    'もう、限界。',
    '今日はもう、無理。',
    'いまは、むり。',
    'よし！',
    'えーっ！',
    'お疲れさま！',
    '今日はお姉さんとお兄さんに会った。',
    'お母さんもお父さんも「よかったね」と言ってくれた。',
    'お父さん「お茶にする？」\nお母さん「いいね」\n私「今日はコーヒーがいいな」',
    'お父さん「また明日」\n私「うん、明日」',
    '「お母さん、ありがとう」って言えた。',
    '『ありがとう』と友人が言った。',
    '友人に『いいよ！』って言った。',
    '無理。いや、今日は無理。',
    '「やる」じゃない。『やりたい』なんだ。',
    '「今日はだめ」と言った。いや、『今はまだ』ってこと。',
    '「借りたのは」じゃなくて『貸したのは』だよ。',
    '今日は『休む』と答えた。',
    '『ちょっと待って』と友達が言った。',
)


def _expected(memo):
    if memo == _DINNER:
        return ['お母さん：「何時に帰る？」', '私：「九時かな」　お父さん：「夕飯は？」',
                '私：「やっぱり遅くなりそう。先に食べてて」']
    return memo.splitlines()


@pytest.mark.parametrize('memo', _EXCHANGES)
@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
def test_submitted_utterance_keeps_every_turn_and_the_actual_ending(memo, tier):
    piece = saved_submitted_note(_request(memo, None, tier).source)
    assert piece is not None
    assert list(piece.body_blocks) == _expected(memo)
    assert piece.piece_text == '\n\n'.join(_expected(memo))


@pytest.mark.parametrize('memo', [
    '見本さん、うれしい！😊',
    'うれしい！😊\n連絡は sample@example.invalid。',
    'よかった！😊\n公開しないで。',
    'よかった😊\n公開しないで',
    'おつかれさま、見本さん！🥱',
    'おつかれさま！🥱見本',
    'おつかれさま！😊\n見本さん、おやすみ！',
    'おつかれさま😊！母の入院',
    'おつかれさま！😊公開しないで。',
    'おつかれさま！😊\nsample@example.invalid',
    'おつかれさま！😊😊😊😊',
    'おつかれさま😊\n見本さん、おやすみ🥱',
    'おつかれさま😊\n見本\nさん',
    'おつかれさま😊\n母の入院',
    'おつかれさま😊\n公開しないで',
    'おつかれさま😊\nsample@example.invalid',
    'おつかれさま😊\n090-0000-0000',
    'うれしい！\n三角晴代さんありがとう',
    'うれしい😊\nsample@example.invalid',
    'よかった！\nお母さんが入院した',
    '三角晴代：「またね」\n私：「うん」',
    '「そろそろ帰ろう」って三角晴代が言った。\n「まだ早いよ」と返した。',
    '「三角晴代、ありがとう」と言われた。\n「どういたしまして」と返した。',
    '私は『三角晴代』と答えた。',
    '三角晴代が「何時に帰る？」と聞いた。\n私は「九時」と答えた。',
    '三角\n晴代：『返事は？』\n私：『少し待って』',
    '「『三角\n晴代』と名乗った」と聞いた。',
    '「三角\n晴代、またね」\n「うん」',
    '「ミカ、聞いて」\n「なに？」',
    'お母さんも三角晴代に会った。',
    'お母さんと見本さんが来た。',
    '見本さんとお母さんが来た。',
    '「お父さんの会社は見本商事です」と聞いた。',
    '「お母さんが入院した」\n「いつから？」',
    '「お姉さんの本名は三角晴代だよ」と言った。',
    '「ミカが来る？」\n「うん」',
    '星見ひかる：「またね」\n私：「明日」',
    '「星見ひかる、ありがとう」\n『どういたしまして』',
    '『ミカが「明日ね」と言った』\n『うん』',
    '『私は三角晴代です』と答えた。',
    '『ミカさんに言わないで』と頼まれた。',
    '『名前は「三角晴代」だよ。』',
    '『三角晴代が来た』と聞いた。',
    '母が「お父さんの学校は見本大学」と言った。',
    '母が「お姉さんは肝炎で入院した」と言った。',
    'Aki：“How are you?”\n私：“Fine.”',
    '山田：『どう思う？』\n私：『考えさせて』',
    'さくら：『またね』\n私：『うん』',
    '友達のミカ：「行く？」\n私：「うん」',
    '「ミカ、来て」\n「うん」',
    '「話したい」と三角晴代が答えた。\n私は「今なら大丈夫」と言った。',
    '山田『今日は何時？』\n私『九時』',
    'さくら『今日は何時？』\n私『九時』',
    'Aki『今日は何時？』\n私『九時』',
    '山田が『少し休もう』と言った。',
    '『三角晴代です』と名乗った。',
    '『三角晴代です』と返事が来た。',
    '『山田です』と名乗った。',
    '『三角晴代に会えたよ』と聞いた。',
    '『三角晴代、ありがとう』と聞いた。',
    '『山田、ありがとう』と聞いた。',
    '『三角晴代が言ったよ』と聞いた。',
    '「山田：こんにちは」\n『私：こんにちは』',
    '三角晴代：おはよう\n私：こんにちは\n『またね』',
    '友人が『私の名前はさくら』と言った。',
    '『山田だよ』と名乗った。',
    '『今日は無理」と伝えた。', '“少し待って。', '『『大丈夫』と答えた。',
    'お母さんとお父さんの連絡先はsample@example.invalid。', '『本名は「三角\n晴代」』',
    'お父さん：「この話は誰にも言わないで」\n私：「うん」',
    '三角晴代、ありがとう！', '見本さんもだるい？', '友人のミカ、ありがとう！',
    'だるい！\n本名は三角晴代。', '連絡はsample@example.invalidへ。ありがとう！',
    'だるい！' + '！' * 6,
    '見本さま、おつかれさま', '三角晴代、最高！', 'おつかれ、見本さん！', '今日も一日おつかれ、さくら！',
    'おはよう！\n友達のミカが入院した。', 'やった！\n誰にも言わないで。',
    'やったー！\n連絡は sample@example.invalid。', 'お疲れ様！\n本名は三角晴代。',
    '友達のミカ、やったね！', 'やった！\n今日はそれを！', 'やった！\nお疲れ様、ミカ！',
    'やった！\nでも、。', 'やった！！！！！\nうれしい！！', '「やった！', 'うれし\u200bすぎる！！',
    'おつかれさま、見本さん！😊', '見本さま、これでよかったのかな？',
    'これでよかったのかな？ 連絡はsample@example.invalid', 'また行きたい！？でも誰にも言わないで。',
    'おつかれさま！😊見本', 'どうして？\n本名は三角晴代。', 'これでよかったのかな？資料を。',
    '嬉！', '最高の！', 'そこまで！', 'やった！\n資料を。', '最高！\n公開しないで。',
])
def test_names_and_private_disclosures_do_not_become_literal_dialogue(memo):
    assert saved_submitted_note(_request(memo, None, 'premium').source) is None


@pytest.mark.parametrize('stem', [
    'だるい', '今日はちょっとだるい', 'だるくなかった', 'しんどい', '眠い', 'ありがとう',
    '本当にありがとう', '昨日もありがとうございました', '明日からまた頑張る',
    'やったぁ', 'お疲れ様、自分', '今日もおつかれ', 'おはようございます', '今日はちょっとしんどい',
    'また行きたい', 'これでよかったのかな', '帰りたくない', 'やったやった',
    'ホッとした', '助かった', 'やっと終わった', 'お腹減った', 'やっと帰れた',
    'どうしよう', 'できるかな', 'やっぱり最高', 'ねむーい', '楽しすぎる', 'うまい',
])
@pytest.mark.parametrize('end', ['！', '!', '？', '?', '！？', '!!'])
def test_emphatic_reaction_keeps_question_negation_and_punctuation(stem, end):
    memo = stem + end
    note = saved_submitted_note(_request(memo, None, 'free').source)
    assert note is not None and note.body_blocks == (memo,) and note.piece_text == memo


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo', _REPLAY_CASES)
def test_reread_exchange_after_preview_replay_and_save(
        saved_piece_visual_db, monkeypatch, consent, tier, memo):
    db = saved_piece_visual_db
    action = '見本さんから sample@example.invalid に連絡が来た。'
    state = _saved(db, monkeypatch, tier, memo, action)
    consent(state['owner'])

    def no_model(*args, **kwargs):
        pytest.fail('A submitted exchange must not be rewritten during composition or replay')

    monkeypatch.setattr('piece_model_source.application_piece_model_source', no_model)
    monkeypatch.setattr('piece_model_source.call_piece_model_source', no_model)
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True, expected_piece_author_calls=0)
    assert result['source_unchanged'] and result['emlis_unchanged']
    assert result['original']['memo'] == memo and result['original']['memo_action'] == action
    assert result['detail']['visibility_scope'] == 'private'
    assert result['preview']['safety_state'] == result['detail']['content_status'] == 'ready'
    assert result['detail']['content_payload']['body_blocks'] == _expected(memo)
    assert result['preview']['piece_text'] == result['detail']['piece_text'] == '\n\n'.join(_expected(memo))
    assert result['quota_consumptions'] == 1
