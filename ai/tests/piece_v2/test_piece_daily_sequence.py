"""Keep the submitted sequence, including changes of mind and uncertainty."""

import asyncio
import hashlib
from dataclasses import replace

import pytest
import test_b05_diary_meeting as meeting
from piece_v2_contract import canonical_json_bytes, canonical_sha256_hex
from piece_v2_preview_service import PiecePreviewService
from piece_v2_safety_review import review_prepared_original
from piece_v2_submitted_note import saved_submitted_note
from test_b05_diary_meeting import _finish_saved_request, _request, _saved
from test_b05b_piece_visual_change import Adapter, request

consent = meeting.consent
saved_piece_db = meeting.saved_piece_db
saved_piece_visual_db = meeting.saved_piece_visual_db

_SAVED_CASES = (
    '朝ごはんを作る元気がなくて、今日はバナナだけ。\nでも食べられたからよし。',
    'やらなきゃって思うほど、手が止まる。\nなんでだろ。',
    'いい天気だなー。\nこういう日に限って仕事。',
    'ご飯作るのめんどくさい。\nもう納豆ごはんでいっか。',
    'なんかもう、どうでもいいや。',
    'あんなに悩んだのに、言ってみたらあっさり。',
    'あかん、全然やる気出えへん。',
    '今日の目標は、無理しないこと。',
    '寝ようと思ったのに、もうこんな時間。',
    '今日は何もしたくない日。\nこんな日もある。',
    '今日も早く寝るつもりだったのに。\nもうこんな時間。',
    '明日が来るのがちょっと怖い。\nだから寝るのを先延ばししてる。',
    'やればできるじゃん、私！',
    '今日は、なんにもしてない日。\nこういう日もいい。',
    '今日はもう店じまい。\n続きは明日の自分に任せる。',
    '仕事、終わったー！\nやっと休める！',
    '今日はもう無理。\n寝る！',
    '今日はちゃんと食べて、ちゃんと寝る。',
    '休憩終わり。\n戻りたくないなぁ。',
    '今日は早く寝る！\nたぶん！',
    '洗濯して、お風呂に入って、もう寝る。',
    '仕事終わり。\n疲れたー！\nもう寝よ。',
    '明日こそ早起きする。\nたぶん。',
    '疲れたけど、なんとかやりきったー。',
    'なんか頭が重い。\n今日はもう寝る。',
    '早く寝よう。\nいや、あとちょっとだけ。',
    'つかれたよー。\nもうむり。',
    'お腹いっぱい。\nなんか幸せ。',
)
_MORE_CASES = (
    '早く起きるつもりだったけど。\n気がついたら昼。',
    '昼ごはん作るの面倒くさい。\nうどんでいいや。',
    '雨。\nこんな日に限って会議。',
    '今週の目標は、早めに休むこと。',
    '朝が来るのが怖い。\nだから寝るのを後回しにしてる。',
    '勉強しなきゃと思うほど手が止まる。\nなんでだろう。',
    '今夜はもうむり。\nでも、早起きしたい。',
    '朝から家事。\nそろそろ休もう。',
    '昼ご飯を食べて、洗濯して、帰る。',
    '朝からずっと眠い。\nコーヒー飲んでも眠い。\n今日は早く寝よ。',
    '食べすぎた〜。\nでも幸せ！',
    '気づいたら夕方。\n何してたんだろう。',
    '今日はダメダメ。\n明日は明日。',
    'まあいっか。\n今日はここまで。',
    '洗濯して、ご飯作って、寝る！',
    'お風呂入らなきゃ。\nめんどい。',
    '気づいたらこんな時間。\n早く寝なきゃ。',
    'まだ眠い。\nもうちょい寝る。',
    'ねむい。\n寝よ。',
    'ご飯食べて、寝る。',
    'お仕事終了！\nおつかれ自分！',
    'ひとまず終わり。\n続きは明日。',
    '片付け終了。\nスッキリ。',
    'やることいっぱい。\nどれから手をつけよう。',
    '今日はもう限界。\nあとは明日！',
    'もう一回寝よ。\nおやすみ。',
    '今日も仕事。\n明日も仕事。\nそろそろ休みたい。',
    'いい天気。\n洗濯しよ。',
    '午後から仕事。\nもう帰りたい。',
    '明日は休み！\nなにしようかな。',
    '今日はここまでにしよ。\nまた明日。',
    '結局なにもできず。\nまあいっか。',
    '寝たのに眠い。\nなんで？',
    '明日はちゃんと起きる！\n…たぶん。',
    'もういいや。今日はおしまい。',
    '全然進まん。\nもうやめよ。',
    '疲れた〜。\nでも、達成感！',
    '風呂上がり。\nめっちゃ眠い。',
    '今日は寝るだけ。\nもう寝るだけ。',
    '考えるのやめよ。\n明日考える。',
    '明日から頑張る。\n今日はもう休む。',
    '明日は朝から会議。\nそろそろ寝なきゃ。',
    'とりあえず横になる。\n後のことは明日考える。',
    '仕事、終わり！\n自分、お疲れ！',
)


# The two thoughts have to stay together, including a question about
# whether an earlier decision was right and any uncertainty in the answer.
_REFLECTIONS = (
    '誘いを断った。\nそれでよかったのかな。',
    '昨日は友人からの誘いを断った。これでよかったんだろうか。',
    '私は頼まれた仕事を引き受けた。\nこれでよかったのかな？',
    '今朝は授業を休んだ。\nこれでよかったのか、まだわからない。',
    '今回は参加を見送った。\nこれでよかったのかもしれない。',
    '練習を休んだ。\nそれでよかったと思う。',
    '思い切って断った。\nそれで良かったんだ。',
    '引き受けた。\nこれでよかったのかな。',
    '会議の予定を変更した。これでよかったのか、まだ分からない。',
    '結局、練習に行かなかった。\nこれでよかったのかな。',
    '今日は早めに切り上げた。これでよかったと思いたい。',
    'あの時は迷った。結局、誘いを断った。\nそれでよかったのかな。',
    'ずっと悩んだ。\n予約をキャンセルした。\nこれでよかったのかな。',
    '少し迷った。私は今日は誘いを断った。それでよかったと思う。',
    '仕事が終わった。\nこれでやっと休める。',
    'やっと課題を出せた！\nこれで眠れる！',
    '宿題を終えた。これでようやく遊べる。',
    '家事が終わった。\nこれでゆっくり寝られる。',
    '洗濯物を片付けた。\nこれで少し休めそう。',
    '書類を送った。これでひと安心。',
    '資料を提出した。\nこれで一安心。',
    'ようやく仕事が片付いた。これでゆっくり休める。',
    '今日は早く帰った。\nこれでゆっくりできる。',
    '会議が終わった。\nこれでやっと帰れる！',
    '掃除して、洗濯した。\nこれで少しは落ち着けそう。',
    '仕事を終えた。これで今日はおしまい。',
    'レポートを出した。\nこれで一段落だ。',
    '試験が終わった！\nこれでやっと自由だ！',
    '何もできなかった。\nそれでもいいと思いたい。',
    'しんどい。\n今日はこれでおしまい。',
    'もう眠い。今日はこの辺にしよう。',
    '散歩に行った。\n今日はこれで十分。',
    '今日は疲れた。\nこの辺でやめよう。',
    '少し頑張った。\n今日はこれで充分。',
    'やっと終わった。これでよかったのかな。',
    '宿題を終えた。\n今日はこれでおしまい。\n続きは明日。',
    '掃除をした。\n今日はこれでおしまい。\nおやすみ。',
    '家事は終わり！これで休めるかな？',
    '今週の仕事が終わった。これで安心して眠れそう。',
    '仕事終わった！\nこれでようやく一息つける！',
    '報告書を提出した。これで間に合ったかな。',
    '今日はちゃんと断れた。\nこれでよかったんだ。',
    '誘いを断った。\nそれでよかったのかな？',
    '昨日は会議を休んだ。\nこれでよかったのか、今も迷ってる。',
    '今朝は家に帰った。\nこれでよかったのかな。',
    '何もできなかった。\nそれでもよかったと思う。',
    '仕事が終わった。\nこれでホッとした。',
    '仕事終わり。これでやっと休める！',
    '散歩には行けた。今日はこれでよし。',
)


_REFLECTION_VARIANTS = (
    '誘いを断った。やっぱり引き受けた。これでよかったのかな。',
    '掃除して洗濯した。それでよかったのかな。',
    '今朝は疲れていた。これでよかったのかも。',
    '誘いは断った。これでよかったのかな。',
    '先輩に頼まれた仕事を断った。これでよかったのかな。',
    '予約を取り消した。これでいいのかな？',
    '参加を見送った。それで良いと思う。',
    '先生へのメールを送った。これでひと安心。',
    '朝は犬の散歩をした。今日はこれでよし。',
    '今日も何もできなかった。それでも良いと思いたい。',
    'やっと一日が終わった。これで寝られる。',
)

_MIXED_FEELINGS = (
    '頑張りたい気持ちと、もう休みたい気持ちがある。',
    'うれしいけど、ちょっと悲しい😢。',
    '疲れたけど、またやりたい！\nでも、今は休みたい。',
    '大丈夫。いや、大丈夫じゃないかも。',
    '嬉しい気持ちもあれば、寂しい気持ちもある。',
    '行きたい気持ちもある。でも、行きたくない気持ちもある。',
    '楽しみな気持ちもあるけど、不安な気持ちもある。',
    '楽しい気持ちと、寂しい気持ちが半分ずつ。',
    '嬉しいような、悲しいような、複雑な気持ち。',
    '楽しみ半分、不安半分。',
    '嬉しくもあり、悲しくもある。',
    '不安。でも、楽しみでもある。',
    '正直まだ怖い。でも、やってみたい。',
    '最初は緊張してたけど、今は楽しい😊！',
    '昨日は楽しかったのに、今日はつらい😢。',
    '悲しいな。\nそれでも、ちゃんと頑張りたい。',
    '行きたい気持ちと行きたくない気持ちが両方ある。',
    'うれしさとさびしさが半々。',
    '嬉しい気持ちと悲しい気持ち、どっちもある。',
    '楽しかった😊でもちょっと疲れた💦。',
    '楽しいけど、少し寂しい🥲。',
    '嬉しいはずなのに、寂しくもある。',
    '行きたいような行きたくないような。',
    '予定が変わってイライラしたけど、その分ゆっくりできた。',
    '予定がなくなった。その分早く帰れた。',
    '予定がなくなって、ほっとした。\nその分、のんびりできた。',
    '会議が中止になって、ちょっとほっとした。その分、仕事が進んだ。',
)


_PLANS_AND_REACTIONS = (
    '明日は試験。ちょっと不安。',
    '明日は友達と遊ぶ予定。楽しみ！',
    '明日は休む。いや、行く。やっぱり休む。',
    '明日は仕事に行く予定。いや、休む。まだ迷ってる。',
    '疲れた😓。もう寝よう😴。',
    '明日はいい日になりますように。',
    '嬉しい☺️！',
    '明日は仕事。明後日は休み。あと少し。',
    '今日は早く寝る。明日も仕事だし。',
    '明日は友達と映画。\n今からわくわく。',
    '明日から仕事かぁ。憂鬱。',
    '明日は休むつもり。いや、やっぱり行こうかな。',
    '明日は試合。緊張するけど、楽しみ。',
    '明日は妹と出かける。すごく楽しみ！',
    '週末は友達と買い物。今から楽しみ！',
    '来週は家族と旅行。楽しみ半分、不安半分。',
    '今度は友人と旅行に行く予定。楽しみ！',
    '明日も仕事かぁ。また頑張ろう。',
    '明日こそいい日になりますように。',
    '明日の試験が不安😢。',
    'やったー🥳！',
    'やっと休みだ🥹！',
    'つかれた😮\u200d💨。',
    '早く帰りたーい！',
    '早く休みた〜い！',
    '疲れすぎた。。。',
    '明日は試験。。ちょっと不安。。',
    '明日は休み！！嬉しい！！',
    '早く帰りたい。。。',
    '楽しみ半分、不安半分。。',
)


_REST_AND_REASONS = (
    '今日はもう寝たい。\n昨日はあまり眠れなかったから。',
    '私は寝不足。私は今日も眠い。',
    '朝から寝不足で、ずっと眠い。',
    '寝不足。早く寝たい。',
    '昨日は夜更かししたから、朝から眠い。',
    '昨日あまり眠れなかったから、今日はずっと眠い。',
    '明日も仕事だから、そろそろ寝よう。',
    '明日も学校だから、早く寝なきゃ。',
    '明日は休みだから、今日は夜更かししよう。',
    '明日は休み。だから、ゆっくり過ごしたい。',
    '明日も早い。早く寝ないと。',
    '疲れたから、今日はここまでにしよう。',
    'ちょっと疲れたから休もう。',
    '早く帰りたい。疲れたから。',
    '仕事が忙しくて、へとへと。',
    '仕事が終わったから、やっと休める。',
    'やっと終わったから、ゆっくりできる。',
    '疲れたのに、眠れなくてつらい。',
    '明日も朝が早いし、今日は早めに寝よう。',
    '仕事が済んだから、ゆっくりできそう。',
    '掃除が終わったから、やっと休めそう。',
    '僕は眠れなかったから、僕も眠い。',
    '明日は休み。\nだから、のんびりしたい。',
    '今日はもう休む。今週は忙しかったので。',
    '明日が早いから、もう寝よう。',
)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo', _SAVED_CASES + _MORE_CASES + _REFLECTIONS + _REFLECTION_VARIANTS
                         + _MIXED_FEELINGS + _PLANS_AND_REACTIONS + _REST_AND_REASONS)
def test_daily_sequence_keeps_all_the_written_words_in_order(tier, memo):
    note = saved_submitted_note(_request(memo, None, tier).source)
    assert note is not None and note.body_blocks == tuple(memo.splitlines())
    assert note.piece_text == '\n\n'.join(memo.splitlines())


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo', _SAVED_CASES + _REFLECTIONS[:4] + _REFLECTIONS[14:17] + _REFLECTION_VARIANTS
                         + _MIXED_FEELINGS[:4] + _PLANS_AND_REACTIONS[:7] + _REST_AND_REASONS[:2])
def test_routine_note_keeps_the_same_text_after_save_and_retries(
        saved_piece_visual_db, monkeypatch, consent, tier, memo):
    db = saved_piece_visual_db
    action = '帰りに見本さんへ連絡した。宛先は example@example.invalid。'
    state = _saved(db, monkeypatch, tier, memo, action)
    consent(state['owner'])

    def no_model(*args, **kwargs):
        pytest.fail('A complete daily sequence should not be sent to a writer')

    monkeypatch.setattr('piece_model_source.application_piece_model_source', no_model)
    monkeypatch.setattr('piece_model_source.call_piece_model_source', no_model)
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True, expected_piece_author_calls=0)
    assert result['original']['memo'] == memo and result['original']['memo_action'] == action
    assert result['detail']['visibility_scope'] == 'private'
    assert result['preview']['safety_state'] == result['detail']['content_status'] == 'ready'
    assert result['detail']['content_payload']['body_blocks'] == memo.splitlines()
    assert result['preview']['piece_text'] == result['detail']['piece_text'] == '\n\n'.join(memo.splitlines())
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('memo', [
    '明日は三角晴代と遊ぶ予定。楽しみ！', '明日は友達のミカと映画。嬉しい☺️！',
    '嬉しいけど。。', '明日は休み！！！！！！！', '早く帰りたい。。三角晴代に会いたい。',
    '明日は予定。いや、やっぱり。', '明日は友達と。楽しみ！', '明日も仕事だし。',
    '明日は仕事。連絡先はsample@example.invalid。', '明日は友人が入院する。ちょっと不安。',
    '明日は試験。誰にも言わないで。', '嬉しい☺️！見本さんと会う。', '明日からあれ。頑張ろう。',
    '明日は面接。いや、三角晴代が休む。', '明日は試験。嬉しいけど。', '休みだ🥹。三角晴代。',
    '嬉しい気持ちと、見本さんの気持ちがある。', '嬉しい気持ちと、三角晴代。',
    '嬉しい。でも、三角晴代は悲しい😢。', '楽しみ半分、心配半分。\n共有しないで。',
    '楽しかったけど、連絡先はsample@example.invalid。', '不安。でも、友人が入院した。',
    '行きたい気持ちもあるけど。', '嬉しいような、悲しい。', 'それでも、やってみたい。',
    '嬉しい気持ちもあれば、まだ。', '不安。でも、あの人も。', '嬉しい。いや、やっぱり。',
    '嬉しかった😊でも三角晴代と会った💦。', 'その分、早く帰れた。',
    '予定が変わった？その分、早く帰れた。', '明日は予定が変わる。その分、休めた。',
    '予定が変わった。会議が中止になった。その分、ゆっくりできた。',
    '予定が変わって見本さんに会ったけど、その分ゆっくりできた。',
    '予定が変わった。その分、友人は早く帰れた。', '予定がなくなって。その分、寝られた。',
    '三角晴代が仕事終わり。\n早く寝よ。', '仕事終了。\n山田、もう寝る。', '仕事終了。見本さん、お疲れ！',
    '仕事終わり。友人のミカが疲れた。', '仕事終了。\n連絡先は sample@example.invalid。',
    '今日はもう無理。\n本名は三角晴代。', '明日は休み！\n誰にも言わないで。',
    '仕事終わり。\nその人に会いたい。', '今日は早く寝る！\n補足：明日話そう。',
    '今日は早く寝る！\nたぶん！\n三角晴代に電話する。', '今週も仕事。\n投稿しないで。',
    '仕事終了。\n洗濯して。', '洗濯して、やっと。', '仕事、終わったー！\nそこで。',
    '仕事終了。\nこういう日もいい。', '早く寝るつもりだったのに。\nたぶん。',
    '今日は何もしたくない日。\nこんな日もある。\n本名は三角晴代。',
    '朝ごはんを作る気力がなくて、今日は見本さんだけ。\nでも食べられたからよし。',
    'あかん、ミカさんが心配。', '星見ひかるの目標は、無理しないこと。',
    '今日は早く寝るつもりだったのに。\n三角晴代に電話した。',
    '朝ごはんを作る元気がなくて、今日はバナナだけ。\n連絡先はexample@example.invalid。',
    'たぶん！\n早く寝よ。', '仕事終了。\nやっと\u200b休める！', '仕事終了。' * 7,
    'これでよかったのかな。内緒にして。',
    'それでやっと休める。',
    'それでよかったと思う。見本さんに聞いた。',
    'あの件を断った。それでよかったのかな。',
    'それを断った。それでよかったのかな。',
    '友人が誘いを断った。これでよかったのかな。',
    '母は書類を送った。これで一安心。',
    '洗濯物を片付けた？これで一安心。',
    '断るつもりだった。これでよかったのかな。',
    '誘いを断った。やっぱりあの人が引き受けた。これでよかったのかな。',
    '誘いを断った。やっぱり違う。これでよかったのかな。',
    '悩んだ。これでよかったのかな。',
    '誘いを断った。これであの人は満足だ。',
    '掃除して洗濯した？それでよかったのかな。',
    '今日はそれをした。今日はこれでおしまい。',
    '仕事が終わった。これでやっと。',
    '授業を休んだ。それでよかったのか、まだ。',
    '仕事が終わった。これでやっと休める。連絡はsample@example.invalid。',
    '三角晴代からの誘いを断った。それでよかったと思う。',
    '見本さんと仕事を終えた。これで帰れる。',
    '誘いを断った。これでよかったと姉は言った。',
    '家事が終わった。これで一安心。誰にも言わないで。',
    '今朝は疲れていた。これであの件もよかったのかも。',
    '見本先生へのメールを送った。これで一安心。',
    '先生へのメールを送った。これで一安心。本名は三角晴代。',
    '友人が先輩に頼まれた仕事を断った。これでよかったのかな。',
    '今日は寝不足だから。',
    '明日は休みだし。',
    '明日も仕事だから、あの件を。',
    '妹は寝不足だから、早く寝たい。',
    '仕事が終わったから、三角晴代に電話した。',
    '早く寝たい。誰にも言わないで。',
    '明日も仕事だから、もう寝る。連絡は sample@example.invalid。',
    '仕事が終わった？やっと休める。',
    '昨日は寝不足。友人が入院した。',
    'それが終わったから、やっと休める。',
])
def test_daily_words_cannot_license_a_name_extra_claim_or_fragment(memo):
    assert saved_submitted_note(_request(memo, None, 'free').source) is None


@pytest.mark.parametrize('memo', ['帰って掃除して寝る。', 'お風呂に入るのが面倒くさい。\nでも、もう寝たい。'])
def test_existing_routine_author_keeps_its_own_input(memo):
    assert saved_submitted_note(_request(memo, None, 'free').source) is None


def _reject_resealed_edit(memo, action, edited):
    adapter = Adapter('premium')
    original = adapter.handoff.original
    row = dict(original.original_payload(), memo=memo, memo_action=action)
    original = replace(original, record_commitment='sha256:' + canonical_sha256_hex(row),
                       _original_json=canonical_json_bytes(row))
    adapter.handoff = replace(adapter.handoff, original=original)
    service = PiecePreviewService(source_adapter=adapter)
    prepared = asyncio.run(service.prepare_original(None, request(adapter.handoff, 'short_essay')))
    assert asyncio.run(review_prepared_original(prepared)) == 'ready'
    artifact = prepared.artifact_payload()
    blocks = artifact['content_payload']['body_blocks']
    assert blocks == memo.splitlines()
    blocks[:] = edited
    artifact['piece_text'] = '\n\n'.join(blocks)
    artifact['piece_text_hash'] = hashlib.sha256(artifact['piece_text'].encode()).hexdigest()
    artifact['content_payload_hash'] = canonical_sha256_hex(artifact['content_payload'])
    changed = replace(prepared, _artifact_json=canonical_json_bytes(artifact))
    assert asyncio.run(review_prepared_original(changed)) in ('blocked', 'ineligible')


@pytest.mark.parametrize('change', ('plan', 'hedge', 'order', 'action', 'ending'))
def test_a_resealed_edit_is_not_the_same_written_intention(change):
    memo, action = '今日は早く寝る！\nたぶん！', '夕方に出かけた。'
    blocks = memo.splitlines()
    if change == 'plan':
        blocks[0] = '今日は早く寝た！'
    elif change == 'hedge':
        blocks.pop()
    elif change == 'order':
        blocks.reverse()
    elif change == 'action':
        blocks.insert(0, action)
    else:
        blocks[1] = 'たぶん。'
    _reject_resealed_edit(memo, action, blocks)


@pytest.mark.parametrize('memo,edit', [
    ('明日も仕事だから、そろそろ寝よう。', '明日も仕事だから、そろそろ寝た。'),
    ('早く帰りたい。疲れたから。', '早く帰りたい。'),
    ('今日はもう寝たい。\n昨日はあまり眠れなかったから。', '今日はもう寝たい。\n昨日はあまり眠れなかったから'),
    ('疲れたのに、眠れなくてつらい。', '疲れたのに、眠れた。'),
    ('明日は友達と遊ぶ予定。楽しみ！', '友達と遊んだ。楽しみ！'),
    ('明日は休む。いや、行く。やっぱり休む。', '明日は休む。いや、行く。'),
    ('明日は仕事に行く予定。いや、休む。まだ迷ってる。', '明日は仕事に行く予定。いや、休む。'),
    ('明日はいい日になりますように。', '明日はいい日になる。'),
    ('嬉しい☺️！', '嬉しい！'),
    ('早く帰りたーい！', '早く帰りたい。'),
    ('疲れすぎた。。。', '疲れすぎた。'),
    ('頑張りたい気持ちと、もう休みたい気持ちがある。', '頑張りたい気持ちがある。'),
    ('うれしいけど、ちょっと悲しい😢。', 'うれしいけど、ちょっと悲しい。'),
    ('大丈夫。いや、大丈夫じゃないかも。', '大丈夫。いや、大丈夫じゃない。'),
    ('行きたい気持ちもある。でも、行きたくない気持ちもある。', '行きたい気持ちもある。'),
    ('予定が変わってイライラしたけど、その分ゆっくりできた。', '予定が変わった。その分ゆっくりできた。'),
    ('今朝は疲れていた。これでよかったのかも。', '今朝は疲れていた。授業を休んだ。これでよかったのかも。'),
    ('今朝は疲れていた。これでよかったのかも', '今朝は疲れていた。これでよかったのかも。'),
    ('今朝は疲れていた。これでよかったのかも…', '今朝は疲れていた。これでよかったのかも'),
    ('昨日は断った。今日は引き受けた。これでよかったのかな。', '昨日は断った。これでよかったのかな。'),
    ('昨日は断った。今日は引き受けた。これでよかったのかな。', '昨日は断った。今日は引き受けた。引き受けてよかった。'),
    ('今日は授業を休んだ。練習も休んだ。これでよかったのかな。', '今日は授業を休んだ。練習も休んだ。両方ともこれでよかったのかな。'),
    ('仕事を断った。いや、断ろうと思っただけだ。これでよかったのかも。', '仕事を断った。これでよかったのかも。'),
    ('誘いを断った。いや、断っていない。これでよかったのかな。', '誘いを断った。いや、断った。これでよかったのかな。'),
    ('昨日は会議を休んだ。訂正、休んだのは今日。再訂正、休んだのは一昨日。これでよかったのかな。',
     '昨日は会議を休んだ。訂正、休んだのは一昨日。再訂正、休んだのは今日。これでよかったのかな。'),
])
def test_whole_diary_cannot_be_reinterpreted_after_preview(memo, edit):
    _reject_resealed_edit(memo, '授業を休んだ。', edit.splitlines())


@pytest.mark.parametrize('memo', [
    'これでよかったのかな。', 'それでよかったと思う。', 'これでよかったのかな？',
    '本当にこれでいいのかな？', 'それで良かったとは思えない。',
])
def test_standalone_reflection_is_intact_without_guessing_what_it_refers_to(memo):
    # The complete reflection is meaningful on its own. It doesn't license
    # an editor to select a referent, assert certainty or change its ending.
    action = '昨日は断った。今日は引き受けた。'
    for tier in ('free', 'plus', 'premium'):
        note = saved_submitted_note(_request(memo, None, tier).source)
        assert note is not None and note.piece_text == memo and note.body_blocks == (memo,)
    for edit in (action + memo, '引き受けてよかった。', memo[:-1]):
        _reject_resealed_edit(memo, action, [edit])
