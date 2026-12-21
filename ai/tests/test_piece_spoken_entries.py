"""An informal ending is not a cut-off sentence. Keep only the original words."""
import json

import pytest

from piece_v2_generation import saved_original_short_memo_piece
from piece_v2_linked_diary import linked_diary_fields
from test_piece_later_replies import (
    PROFILE, _request, _make_piece, build_piece_model_messages, prepare_piece_model_request,
)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo, action, linked', (
    ('やっと終わった〜！', '机の上を片付けた', False),
    ('誰かに聞いてほしかっただけなのかも', '姉に電話した', False),
    ('またやっちゃった…', '財布を家に忘れた', False),
    ('一人の時間も大事だなって思った', '久しぶりに一人でカフェに行った', True),
    ('予定を入れすぎたかも。少し休みたい。', '来週の予定を見直した。', True),
    ('まだよく分からない', '少し考えたけど、返事はしなかった', True),
    ('不安だけど楽しみでもある', '明日の発表の準備をした', False),
    ('なんであんなことを言っちゃったんだろう', '友達にきつく言ってしまった', False),
    ('明日もがんばる！', '今日は英語の勉強を30分した。', False),
    ('ようやく間に合った～', '', False),
    ('自分の時間は必要だと思った。', 'ひとりで散歩した。', True),
    ('まだ決められない。', '返信を保留した。', True),
))
def test_keep_closing_and_relevant_action(tier, memo, action, linked):
    request = _request(memo, action, tier)
    prepared = prepare_piece_model_request(request, realization_profile=PROFILE)
    messages = build_piece_model_messages(prepared, include_authoring_constraints=True, source_request=request)
    slots = json.loads(messages[1]['content'])['control']['field_slots']
    fields = {'memo_0': memo}
    if linked:
        fields['memo_action_1'] = action
    assert {k: v['literal'] for k, v in slots.items()} == fields
    assert _make_piece(request, fields) == '\n\n'.join(fields.values())
    with pytest.raises(ValueError):
        _make_piece(request, {'memo_0': '安心しました。'})
    if linked:
        with pytest.raises(ValueError):
            _make_piece(request, {'memo_0': memo})
        with pytest.raises(ValueError):
            _make_piece(request, dict(fields, memo_action_1='引き受けました。'))


@pytest.mark.parametrize('memo, action', (
    ('まだ決められない。', '姉が返信を保留した。'),
    ('まだ決められない。', '返信を保留したらしい。'),
    ('まだよく分からない', '返事はしなかった。訂正、返事はした。'),
    ('一人の時間も大事だなって思った', '一人で秘密に行った'),
    ('予定を入れすぎたかも。少し休みたい。', '来週の予定を見直したのは友人だ。'),
    ('予定を入れすぎたかも。', '来週の予定を見直した。'),
))
def test_no_pair_inferred_from_another_person_or_incomplete_event(memo, action):
    assert linked_diary_fields(_request(memo, action, 'plus').source) is None


@pytest.mark.parametrize('memo, action', (
    ('またやっちゃった…', 'と同僚が言った'),
    ('やっと終わった〜！', '訂正、まだ終わっていない。'),
    ('明日もがんばる！', 'これは私の話ではありません。'),
    ('不安だけど楽しみでもある', 'と思ったのは妹だ。'),
    ('誰かに聞いてほしかっただけなのかも', 'と彼が話した。'),
))
def test_do_not_discard_a_qualification(memo, action):
    source = _request(memo, action, 'free').source
    assert saved_original_short_memo_piece(source, verbatim_blocks=(memo,)) is None
