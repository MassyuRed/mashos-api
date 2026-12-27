"""Two diary fields can describe a meal, an outing or a message not sent."""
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
    ('冷蔵庫に卵が残っていたので、', '卵焼きを作った。'),
    ('冷蔵庫にキャベツが余っていたので、', '野菜炒めを作りました。'),
    ('昨日のご飯が余っていたので、', 'チャーハンにした。'),
    ('節約したくて、', 'お弁当を作って職場に持っていった。'),
    ('今日は自炊するつもりだったけど、', '疲れていたので、お惣菜を買って帰った。'),
    ('雨が降りそうだったので、', '折りたたみ傘を持って出かけた。'),
    ('雨が降るかもしれないと思って、', '念のために折り畳み傘をかばんに入れた。'),
    ('雨が降っていたけど、', 'レインコートを着て出かけました。'),
    ('電車が遅れていたので、', '遅れることを職場に連絡した。'),
    ('待ち合わせに遅れそうだったので、', '先に遅れると連絡した。'),
    ('返事を急かしたくなかったので、', 'メッセージを送らずに待った。'),
    ('返信するか迷って、', '下書きに保存したまま送らなかった。'),
    ('明日の朝は時間がなさそうだったので、', '夜のうちにお弁当を作った。'),
    ('天気がよかったので、', '少し遠回りして帰った。'),
    ('少し気分を変えたくて、', 'いつもと違う道を歩いて帰った。'),
    ('少し疲れていたので、', '夕飯は昨日のカレーを温めて食べた。'),
])
def test_connected_actions_keep_both_fields(saved_piece_visual_db, monkeypatch, consent, tier, memo, action):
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
    ('家に卵が余っていた。', 'オムレツにした。'),
    ('今朝は雨が降りそうだった。', '折りたたみ傘をかばんに入れました。'),
    ('帰りが遅くなった。', '残りのスープを温め直して食べました。'),
    ('授業に遅れそうでした。', '学校に遅れることを連絡しました。'),
    ('メールを送るかどうか迷っていた。', '下書きに保存したまま、まだ送っていません。'),
    ('少し気分転換したかった。', 'いつもと別の道を通って家に帰りました。'),
])
def test_do_not_invent_a_connective(memo, action):
    request = _request(memo, action, 'plus')
    assert _make_piece(request, dict(memo_0=memo, memo_action_1=action)) == memo + '\n\n' + action


@pytest.mark.parametrize('memo,action', [
    ('冷蔵庫に卵が残っていたので、', 'チャーハンを作った。'),
    ('雨が降りそうだったので、', '母が折りたたみ傘を持って出かけた。'),
    ('雨が降りそうだったので、', '「傘を持って家を出た」と聞いた。'),
    ('電車が遅れていたので、', '遅れることを職場に連絡したらしい。'),
    ('電車が遅れていたので、', '遅れることを会社に連絡した。住所を送った。'),
    ('待ち合わせに遅れそうだったので、', '学校に遅れることを会社に連絡した。'),
    ('返信するか迷って、', '下書きに保存したまま送らなかったと友達に言われた。'),
    ('メッセージを送るか迷って、', '下書きの内容は秘密だ。'),
    ('「少し気分を変えたくて、」', 'いつもと違う道を歩いて帰った。'),
])
def test_reject_uncovered_speaker_or_qualifier(memo, action):
    assert not linked_diary_fields(_request(memo, action, 'free').source)


@pytest.mark.parametrize('memo,action,substitute', [
    ('返信するか迷って、', '下書きに保存したまま送らなかった。', '下書きに保存したまま送れなかった。'),
    ('返事を急かしたくなかったので、', 'メッセージを送らずに待った。', 'メッセージを送って待った。'),
    ('今日は自炊するつもりだったけど、', '疲れていたので、お惣菜を買って帰った。', 'お惣菜を買って帰った。'),
    ('雨が降りそうだったので、', '折りたたみ傘を持って出かけた。', '傘を持って出かけた。'),
    ('電車が遅れていたので、', '遅れることを職場に連絡した。', '遅れることを学校に連絡した。'),
    ('待ち合わせに遅れそうだったので、', '先に遅れると連絡した。', '先に遅れたと連絡した。'),
])
def test_model_cannot_change_the_record(memo, action, substitute):
    request = _request(memo, action, 'premium')
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo, memo_action_1=substitute))
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo))
