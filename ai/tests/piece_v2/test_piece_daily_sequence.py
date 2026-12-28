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


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo', _SAVED_CASES + _MORE_CASES)
def test_daily_sequence_keeps_all_the_written_words_in_order(tier, memo):
    note = saved_submitted_note(_request(memo, None, tier).source)
    assert note is not None and note.body_blocks == tuple(memo.splitlines())
    assert note.piece_text == '\n\n'.join(memo.splitlines())


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo', _SAVED_CASES)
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
])
def test_daily_words_cannot_license_a_name_extra_claim_or_fragment(memo):
    assert saved_submitted_note(_request(memo, None, 'free').source) is None


@pytest.mark.parametrize('memo', ['帰って掃除して寝る。', 'お風呂に入るのが面倒くさい。\nでも、もう寝たい。'])
def test_existing_routine_author_keeps_its_own_input(memo):
    assert saved_submitted_note(_request(memo, None, 'free').source) is None


@pytest.mark.parametrize('change', ('plan', 'hedge', 'order', 'action', 'ending'))
def test_a_resealed_edit_is_not_the_same_written_intention(change):
    memo, action = '今日は早く寝る！\nたぶん！', '夕方に出かけた。'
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
    artifact['piece_text'] = '\n\n'.join(blocks)
    artifact['piece_text_hash'] = hashlib.sha256(artifact['piece_text'].encode()).hexdigest()
    artifact['content_payload_hash'] = canonical_sha256_hex(artifact['content_payload'])
    changed = replace(prepared, _artifact_json=canonical_json_bytes(artifact))
    assert asyncio.run(review_prepared_original(changed)) in ('blocked', 'ineligible')
