"""Saved diary statements may end without a stop. An attribution can follow it."""
import json

import pytest

from piece_v2_linked_diary import linked_diary_fields
from test_piece_later_replies import (
    PROFILE, _request, _make_piece, build_piece_model_messages, prepare_piece_model_request,
)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo, action, include_action', (
    ('朝からバタバタだった', '駅まで走った', False),
    ('帰り道の茜色の空がまぶしかった', '帰り道に写真を撮った', True),
    ('今日はちょっと寝不足', '昼休みに少し寝た', True),
    ('布団から出たくない…', '目覚ましを止めた', False),
    ('間に合ってよかったー', 'ギリギリの電車に乗った', False),
    ('なんか気が重いな', '明日の持ち物をそろえた', False),
    ('今日はこれで十分。', 'パソコンを閉じた。', True),
    ('一駅歩くと意外と気持ちいい', '遠回りして帰った', True),
    ('気にしすぎたかな…', '送ったメッセージを読み返した', False),
    ('ちょっとだけやるつもりだったのに。', '本を一冊読み切った。', True),
    ('やっぱり朝は苦手だなあ', 'いつもより早く起きた', True),
    ('おいしかったなあ', '残ったカレーを温めた', False),
    ('そんな日もあるよね。', '', False),
    ('もう少しだけここにいたい。', 'ベンチに座ったまま空を見た。', True),
    ('ただぼーっとしたかった', '何もせず窓の外を眺めた', False),
    ('最近ちょっと頑張りすぎたかも', '週末の予定を一つ減らした', False),
    ('うまく言えなかったな。', '次に伝えたいことをメモした。', False),
    ('うれしかったけど、ちょっと照れた', 'ありがとうと返した', True),
    ('気づけばもうこんな時間！', '夢中で絵を描いてた', False),
    ('なんだか体が軽いなあ', '窓を開けた', False),
    ('昨日からそわそわしてた…', '手帳を開いた', False),
    ('頑張りすぎたかもしれない。', '通知を切った。', False),
    ('早起きが得意だった。', '今朝は早く目が覚めた。', True),
    ('今朝は少し睡眠不足。', '昼休みに仮眠を取った。', True),
    ('ひとまずこれでおしまい。', '練習を切り上げた。', True),
    ('ここに居たかったな。', '縁側に座って海を眺めた。', True),
    ('少しだけ読むつもりだったのに。', '漫画を一冊読んだ。', True),
    ('ありがたかったけれど、少し恥ずかしかった。', 'ありがとうございますと伝えた。', True),
    ('帰りの夕日が美しかった', '立ち止まって写真を撮った', True),
    ('やっと休めてよかった〜', '携帯を置いた', False),
    ('ひさびさにゆっくりできたな', '湯船につかった', False),
    ('今週はずっとクタクタだった', '早く寝た', False),
    ('今日も言えなかったなぁ', '手紙を書いた', False),
    ('伝えられてよかった！', '手帳に書いた', False),
    ('布団から出たくなかった…', '二度寝した', False),
    ('気が付けばこんな時間。', '読書をした。', False),
))
def test_keep_every_selected_word_and_boundary(tier, memo, action, include_action):
    req = _request(memo, action, tier)
    prepared = prepare_piece_model_request(req, realization_profile=PROFILE)
    messages = build_piece_model_messages(prepared, include_authoring_constraints=True, source_request=req)
    fields = json.loads(messages[1]['content'])['control']['field_slots']
    expected = {'memo_0': memo}
    if include_action:
        expected['memo_action_1'] = action
    assert {k: v['literal'] for k, v in fields.items()} == expected
    assert _make_piece(req, expected) == '\n\n'.join(expected.values())
    with pytest.raises(ValueError):
        _make_piece(req, dict(expected, memo_0='よかった。'))
    if include_action:
        with pytest.raises(ValueError):
            _make_piece(req, {'memo_0': memo})


@pytest.mark.parametrize('memo', (
    '言えなかったな。', 'うまく伝えられなかった。', '間に合ってよかったー', '気にしすぎたかな…',
))
@pytest.mark.parametrize('action', (
    'って弟が言った', ' と友達が言った。', '訂正、そう思っていない。', 'と聞いてメモした。',
    '本当は姉の話だ。', 'なんて思わなかった。', 'これは友達の発言です。', 'のは弟だった。',
    'そう言ったのは友達。', 'と日記に書いたのは姉。', 'という夢を見た', 'なんて言わなかった',
    'はずだった。', 'と思いきや、違った。', 'だけど今は違う。',
))
def test_no_isolated_phrase_after_a_later_attribution_or_correction(memo, action):
    with pytest.raises(ValueError):
        _make_piece(_request(memo, action, 'plus'), {'memo_0': memo})


@pytest.mark.parametrize('memo, action', (
    ('少しだけ読むつもりだったのに。', '映画を最後まで見た。'),
    ('少しだけ見るつもりだったのに。', '漫画を一冊読んだ。'),
    ('ひとまずこれで十分。', 'と同僚が言ってパソコンを閉じた。'),
    ('眠い。', '姉が昼寝した。'),
    ('早起きは苦手だな。', '遅く起きたらしい。'),
    ('もう少しここにいたい。', 'ベンチに座った。訂正、ここにはいなかった。'),
))
def test_do_not_join_other_events(memo, action):
    assert linked_diary_fields(_request(memo, action, 'premium').source) is None
