"""Preserve the person's own reasons, venue changes and cancelled activities."""
import pytest
import test_emlis_two_preparations as questions
import test_piece_model_long_memo as saved
from piece_v2_linked_diary import linked_diary_fields
from test_b05_diary_linked_fields import _prepare
from test_piece_later_replies import _make_piece, _request

consent = questions.consent
saved_piece_db = saved.saved_piece_db
saved_piece_visual_db = saved.saved_piece_visual_db


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action', [
    ('図書館で勉強するつもりだったけど、', '満席だったので、自宅で勉強した。'),
    ('カフェで原稿を書く予定だったけど、', '混んでいたので、自宅で原稿を書いた。'),
    ('外でお弁当を食べたかったけど、', '雨が降ってきたので、休憩室でお弁当を食べた。'),
    ('自習室で英語を勉強するつもりだったけれど、', '閉まっていたので、図書館で英語を勉強しました。'),
    ('静かなところで集中したくて、', '図書室で数学を勉強しました。'),
    ('一人で練習したくて、', '音楽室でピアノを弾いた。'),
    ('ゆっくり本を読みたいと思って、', '近所のカフェで本を読みました。'),
    ('外で食べたくて、', '公園のベンチでおにぎりを食べた。'),
    ('一人で集中したくて、', '自宅で原稿を書きました。'),
    ('人混みを避けたくて、', '近所の喫茶店で小説を読みました。'),
    ('少しでも涼しいところで休みたくて、', '図書館で休んだ。'),
    ('近所の図書館で本を読む予定だったけど、', '閉まっていたので、カフェで本を読んだ。'),
    ('スタジオでギターを弾くつもりだったけど、', '予約が取れなかったので、練習室でギターを弾きました。'),
    ('いつものカフェで日記を書くつもりだったけど、', '席が空いていなかったので、家で日記を書いた。'),
    ('庭で昼食を食べる予定でしたが、', '風が強かったので、リビングで昼食を食べました。'),
    ('図書館で勉強する予定だったけど、', '満席だったので、今日は勉強しなかった。'),
    ('今日は自習室で英語を勉強する予定だったのに、', '休館日だったので、英語を勉強できなかった。'),
    ('近くの図書館で読書をする予定だったけど、', '休館日だったので、いつもの喫茶店で読書をした。'),
    ('ベランダで休みたかったけど、', '風が強かったから、部屋で休みました。'),
    ('図書館で本を読むつもりでしたが、', '閉まっていたので、本を読めませんでした。'),
])
def test_chosen_place_keeps_both_fields(saved_piece_visual_db, monkeypatch, consent, tier, memo, action):
    db = saved_piece_visual_db
    seen, state = _prepare(db, monkeypatch, tier, memo, action, [memo, action])
    consent(state['owner'])
    result = saved._finish_saved_request(db, monkeypatch, state, fixed_image_format=True)
    assert len(seen) == 1
    slots = seen[0]['prepared']['control']['field_slots']
    assert [(s['field_path'], s['literal']) for s in slots.values()] == [('memo', memo), ('memo_action', action)]
    detail = result['detail']
    assert detail['content_payload']['body_blocks'] == [memo + action]
    assert detail['piece_text'] == result['preview']['piece_text'] == memo + action
    assert detail['visual_recipe']['aspect_ratio'] == '9:16'
    assert (result['original']['memo'], result['original']['memo_action']) == (memo, action)
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('memo,action', [
    ('静かなところで集中したくて、', '弟が図書館で勉強した。'),
    ('一人で練習したくて、', '友人が音楽室でピアノを弾いた。'),
    ('人混みを避けたくて、', '「カフェで本を読んだ」と聞いた。'),
    ('ゆっくり本を読みたくて、', '公園でおにぎりを食べた。'),
    ('ゆっくり本を読みたくて、', 'カフェで新聞を読んだ。'),
    ('外で食べたくて、', '公園のベンチで本を読んだ。'),
    ('図書館で勉強するつもりだったけど、', '満席だったので、自宅で勉強するかもしれない。'),
    ('図書館で勉強するつもりだったけど、', '満席だったので、自宅で勉強したらしい。'),
    ('図書館で勉強するつもりだったけど、', '満席だったので、自宅で勉強した。住所を送った。'),
    ('図書館で勉強するつもりだったけど、', '満席だったので、弟が自宅で勉強した。'),
    ('図書館で英語を勉強する予定だったけど、', '満席だったので、自宅で数学を勉強した。'),
    ('図書館で英語を勉強する予定だったけど、', '満席だったので、数学を勉強しなかった。'),
    ('図書館で英語を勉強する予定だったけど、', '満席だったので、'),
    ('いつものカフェで勉強する予定だったけど、', '満席だったので、カフェで勉強した。'),
    ('自宅で勉強する予定だったけど、', '集中できなかったので、家で勉強した。'),
    ('屋外でお弁当を食べたかったけど、', '雨が降ってきたので、外でお弁当を食べた。'),
])
def test_reject_uncovered_speaker_or_qualifier(memo, action):
    assert not linked_diary_fields(_request(memo, action, 'free').source)


@pytest.mark.parametrize('memo,action,substitute', [
    ('図書館で勉強するつもりだったけど、', '満席だったので、自宅で勉強した。', '満席だったので、教室で勉強した。'),
    ('図書館で勉強する予定だったけど、', '満席だったので、今日は勉強しなかった。', '満席だったので、今日は勉強できなかった。'),
    ('図書館で本を読む予定だったけど、', '閉まっていたので、本を読めなかった。', '閉まっていたので、本を読まなかった。'),
    ('一人で練習したくて、', '音楽室でピアノを弾いた。', '音楽室でギターを弾いた。'),
    ('外で食べたくて、', '公園のベンチでおにぎりを食べた。', '公園でおにぎりを食べた。'),
])
def test_model_cannot_change_the_record(memo, action, substitute):
    request = _request(memo, action, 'premium')
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo, memo_action_1=substitute))
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo))
