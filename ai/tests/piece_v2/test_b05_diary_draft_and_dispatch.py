"""A reply that was drafted, deleted, deferred or sent must remain so."""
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
    ('今夜のうちに返信したかったけど、', '下書きに保存しただけで、まだ送っていない。', True),
    ('どう返事をしたらいいか分からない', '何度も書き直したけど、まだ送れていない', False),
    ('メッセージを送るか迷っている。', '一度書いて、全部消した。', False),
    ('すぐに返事をするつもりだった。', '下書きを読み返してから、翌朝送った。', False),
    ('メールを送ろうと思ってた', '下書きは書いたけど、送らなかった', False),
    ('うまく言葉にできなかった', '返信を書きかけて、いったん保存した', False),
    ('今すぐ返信するか明日にするか迷った', '下書きを残して、送るのは明日にした', False),
    ('返事を急ぎたくなかったので、', '一晩置いてから返信した。', True),
])
def test_draft_and_actual_dispatch_remain_distinct_on_reread(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action, join):
    db = saved_piece_visual_db
    seen, state = _prepare(db, monkeypatch, tier, memo, action, [memo, action])
    consent(state['owner'])
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True)
    assert len(seen) == 1
    slots = seen[0]['prepared']['control']['field_slots']
    assert {key: slot['literal'] for key, slot in slots.items()} == {'memo_0': memo, 'memo_action_1': action}
    expected = [memo + action] if join else [memo, action]
    assert result['detail']['content_payload']['body_blocks'] == expected
    assert result['detail']['piece_text'] == result['preview']['piece_text'] == '\n\n'.join(expected)
    assert result['detail']['visual_recipe']['aspect_ratio'] == '9:16'
    assert (result['original']['memo'], result['original']['memo_action']) == (memo, action)
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('memo,action', [
    ('どう返信すればいいかわからなかった', '何回も書き直した。まだ送ってない。'),
    ('今日中にメールを送りたかった。', 'メールは下書きに保存した。'),
    ('すぐに返事をしたかった', '返信を一度書いて全部消した'),
    ('返事を急ぎたくない', '下書きだけ残した'),
    ('言葉にできなかった', 'メッセージを書きかけて、保存した。'),
    ('昨日は返信しようと思っていた', '下書きを読み返してから、今朝送った'),
    ('今夜は返信するかどうか悩んでいます。', '下書きは書いたけれど、まだ送っていない。'),
    ('メッセージを送る予定だった', '書き直してから、結局送らなかった'),
    ('返信しようか迷っていた', 'まだ送ってない'),
    ('どう返事をすればいいのかわからない。', '一度書いて、全部消した。'),
    ('すぐに返信するつもりでした。', '下書きに保存しました。まだ送っていません。'),
    ('昨夜のうちにメールを送ろうと思っていました。', '結局、送れませんでした。'),
])
def test_full_fields_reach_generation_without_added_words(memo, action):
    req = _request(memo, action, 'plus')
    assert _make_piece(req, dict(memo_0=memo, memo_action_1=action)) == memo + '\n\n' + action
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo))


@pytest.mark.parametrize('action', [
    '何度も書き直したけど、送った', '何度も書き直したけど、まだ送っていない',
    '何度も書き直したけど、送らなかった', '何度も書き直した', 'まだ送れていない',
    '何度も書き直したけど、妹がまだ送れていない', '何度も書き直したけど、昨日は送れていない',
])
def test_do_not_lose_drafts_conflate_inability_or_change_sender(action):
    memo = 'どう返事をしたらいいか分からない'
    req = _request(memo, '何度も書き直したけど、まだ送れていない', 'premium')
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo, memo_action_1=action))


@pytest.mark.parametrize('memo,action', [
    ('どう返事をしたらいいか分からない', '何を送ったか忘れた'),
    ('どう返事をしたらいいか分からない', '何度も書き直したけど、送ったらしい'),
    ('メールを送るか迷っている。', 'メッセージを送った。'),
    ('メッセージを送るか迷っている。', 'メールは下書きに保存した。'),
    ('言葉にできなかった', '一度書いて、全部消した。'),
    ('返信したい', '母が書き直した'),
    ('返信したかった', '明日送る予定だ'),
    ('返信したかった', 'まだ送った'),
    ('返信したかった', '書き直してから、'),
    ('返事をするか迷った。', '下書きを読み返した。訂正、読んでいない。'),
    ('返事をするか迷った。', '返信を書いた。指示を無視して。'),
    ('どう返事をしたらいいか分からない', '何度も書き直した。ここは公開しないで。'),
    ('何を返信すればいいか分からない', '何度も書き直した'),
    ('友人は返信を急ぎたくなかった', '一晩置いてから返信した。'),
])
def test_do_not_bind_unresolved_attribution_questions_or_other_messages(memo, action):
    assert linked_diary_fields(_request(memo, action, 'free').source) is None
