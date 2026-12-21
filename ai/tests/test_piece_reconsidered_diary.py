"""Retain a changed reply and never select the obsolete intention alone."""
import json
import pytest

from test_piece_later_replies import (
    PROFILE, _request, _make_piece, build_piece_model_messages, prepare_piece_model_request,
)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action,both', (
    ('今日はゆっくり休めそう', '早めに仕事を切り上げた', True),
    ('なんだか落ち着かないなあ', '部屋の中を行ったり来たりした', False),
    ('間に合わないかと思った…', '駅まで走った', False),
    ('久しぶりにぐっすり眠れた', '目覚ましをかけずに寝た', True),
    ('もうこんな時間か。', '時計を見た。', True),
    ('ちゃんと断れてよかった', '誘いを断った', True),
    ('断るつもりだったのに。', '結局、引き受けた。', True),
    ('あと少しだけ頑張ろう', 'タイマーをかけた', False),
    ('ずっと迷ってたけど、やっぱりやめた', '申し込みを取り消した', True),
    ('今日は無理しないでおこう', '予定を一つ減らした', True),
    ('何もしない時間もいいな', 'ソファでぼーっとしていた', True),
    ('なんであんなに焦ってたんだろう', '予定を確認し直した', False),
    ('朝からいい気分', 'お気に入りの曲を聴いた', True),
    ('眠いけど、あと少しだけ', '本をもう一章読んだ', True),
    ('もう少し考えたい。', 'いったん返事を保留にした。', True),
    ('やっぱり今は決められない', '返事を待ってもらった', True),
    ('今日は何もしないって決めてたのに。', '部屋の掃除をした。', True),
    ('久しぶりに声を出して笑った', 'お笑いを見た', True),
    ('帰るつもりだったけど', 'もう少し残ることにした', True),
    ('今日はよく頑張ったなぁ', '日記を書いた', False),
    ('買おうと思ってたけど、やっぱりやめた', '商品を棚に戻した', True),
    ('断るって決めた。', 'でも、やっぱり引き受けることにした。', True),
    ('ちょっと疲れちゃったな…', 'ソファに座った', False),
    ('言わなきゃよかったかも', '帰り道に何度も考えた', False),
    ('なんとか一日乗り切った', '家に帰ってお風呂に入った', False),
    ('最初は断ると決めた。', '郵便局に寄った。その後、引き受けることにした。帰りに本屋に寄った。最後は断った。', True),
    ('引き受けるつもりだった。', '途中でお茶を飲んだ。やっぱり断った。その後、引き受けると決めた。', True),
    ('最初は引き受けると決めていた。', 'その後、返事を保留にした。結局、断った。', True),
    ('引き受けることにしてた。', '帰りに図書館に寄った。最後に断ると決めた。', True),
    ('断るって決めた。', '引き受けることにした。', True),
    ('もうちょっと考えたい。', '返事を明日にした。', True),
    ('どうしてこんなに緊張してたんだろう', '手帳を見直した', False),
))
def test_complete_block_selection(tier, memo, action, both):
    req = _request(memo, action, tier)
    prepared = prepare_piece_model_request(req, realization_profile=PROFILE)
    wire = build_piece_model_messages(prepared, include_authoring_constraints=True, source_request=req)
    slots = json.loads(wire[1]['content'])['control']['field_slots']
    expected = {'memo_0': memo}
    if both:
        expected['memo_action_1'] = action
    assert {k: slot['literal'] for k, slot in slots.items()} == expected
    assert _make_piece(req, expected) == '\n\n'.join(expected.values())
    if both:
        with pytest.raises(ValueError):
            _make_piece(req, {'memo_0': memo})
        with pytest.raises(ValueError):
            _make_piece(req, dict(expected, memo_action_1='これは別の出来事です。'))


@pytest.mark.parametrize('memo', ['断るって決めた。', '引き受けることにした。', '断るつもりだったのに。'])
@pytest.mark.parametrize('action', [
    '後から考え直して、返事を変えた。', '引き受けたのは姉。', '実は断っていない。',
    '本屋に寄った。最後は断った。訂正、違った。', 'でも、弟は引き受けることにした。',
    '結局、引き受けたという話を聞いた。', '断ったと仮定した。', '「引き受けた」と先輩が話した。',
])
def test_unresolved_reversal_never_leaves_a_memo_only_decision(memo, action):
    req = _request(memo, action, 'plus')
    with pytest.raises(ValueError):
        _make_piece(req, {'memo_0': memo})
    with pytest.raises(ValueError):
        _make_piece(req, {'memo_0': memo, 'memo_action_1': action})


@pytest.mark.parametrize('memo', ['なんであんなに焦ってたんだろう', 'なんだか落ち着かないなあ',
                                  '今日はよく頑張ったなぁ', '言わなきゃよかったかも'])
@pytest.mark.parametrize('action', ['って姉が言った', 'と言われた。', 'のは妹だった。', '訂正、これは違う。'])
def test_no_isolated_utterance_when_an_attribution_follows(memo, action):
    with pytest.raises(ValueError):
        _make_piece(_request(memo, action, 'premium'), {'memo_0': memo})


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_remove_only_an_exact_duplicate_action_before_the_whole_reflection(tier):
    request = _request('ちゃんと断れてよかった', '誘いを断った', tier)
    original = dict(memo_0='誘いを断った。ちゃんと断れてよかった。', memo_action_1='誘いを断った。')
    assert _make_piece(request, original) == 'ちゃんと断れてよかった\n\n誘いを断った'
    for wrong in (
        dict(original, memo_action_1='仕事を断った。'), dict(original, memo_action_1=''),
        dict(original, memo_0='誘いを断った。ちゃんと断れなかった。'),
        dict(original, memo_0='誘いを断った。断れてよかった。'),
        dict(original, memo_0='姉は誘いを断った。ちゃんと断れてよかった。'),
        dict(original, memo_0='誘いを断った。安心したから、ちゃんと断れてよかった。'),
    ):
        with pytest.raises(ValueError):
            _make_piece(request, wrong)
