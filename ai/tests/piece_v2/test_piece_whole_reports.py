"""Whole saved memos, ordinary words and owner-selected copies. Synthetic inputs only."""
from hashlib import sha256

import pytest

from piece_public_read_service import _disclosable_posts
from piece_v2_contract import PieceContractError
from piece_v2_redaction import REPLACEMENTS, replace_selected
from piece_v2_submitted_note import private_piece_disclosure, saved_submitted_note
from test_piece_later_replies import _request

REPORTS = (
    '少し不安だけど、自分から電話するほど踏み込まない方がいいかなと思うから何もできずにもどかしい。',
    '心配やけど、直接メッセージを送る程立ち入らないほうがええかなって思うから何も出来なくて歯がゆい。',
    'ちょっと心配だけれど、連絡しない方が良いのかもと思ってるので、何も言えないのが辛い。',
    '窓も網戸も外して全部水洗いできてすっきりした。達成感すごい。思ったより3時間くらいで終わった。',
    '換気扇を外して丸洗い出来てさっぱりした。達成感えぐい。全部で45分弱で済んだ。',
    'カーテンとシーツを外して丸洗いできてスッキリした！達成感半端ない。意外と１時間半で終わった。',
    '嬉しすぎ。やっぱり親友。時間を忘れて一緒にいられるしずっと話せる。嬉しすぎた。',
)
SCENE = '嬉しすぎる。やっぱり{}。時間を忘れてずっと一緒にいられるし何時間でも話せる。嬉しすぎ。'


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo', REPORTS)
def test_written_report_is_bound_to_one_complete_field(tier, memo):
    for text in (memo, memo.rstrip('。')):
        source = _request(text, None, tier).source
        piece = saved_submitted_note(source)
        assert piece and piece.piece_text == text and piece.body_blocks == (text,)
        assert not saved_submitted_note(_request(text, '別の記録。', tier).source)


@pytest.mark.parametrize('memo', [
    '心配だけど、葵に電話するほど踏み込まない方がいいと思うから何もできずにもどかしい。',
    '窓と見本商会の扉を掃除してすっきりした。達成感すごい。',
    '換気扇を外して丸洗い出来てさっぱりした。達成感すごい。友人はまだ入院中。',
    '網戸を水洗いしてすっきりした。電話番号は09012345678。',
    '片付けできてすっきりした。メモを公開しないで。',
    '心配やけど、踏み込まない方がいいかなと思うから。',
])
def test_recognising_a_feeling_does_not_admit_unknown_material(memo):
    assert not saved_submitted_note(_request(memo, None, 'free').source)


def _replace(text, part, value):
    start = text.index(part)
    def pos(i):
        return len(text[:i].encode('utf-16-le')) // 2
    return replace_selected(text, dict(
        kind='memo', text_hash=sha256(text.encode()).hexdigest(),
        ranges=[dict(start=pos(start), end=pos(start + len(part)), replacement=value)]))


@pytest.mark.parametrize('name', ['薫', '湊', '美羽', 'さくら', 'リサ', 'Ren', '莉\n奈'])
def test_standalone_companion_requires_the_owners_selection(name):
    text = SCENE.format(name)
    for unmodified in (text, text.rstrip('。'), text.replace('やっぱり', 'やっぱ')):
        assert private_piece_disclosure(unmodified)
        assert not saved_submitted_note(_request(unmodified, None, 'free').source)
    for replacement in REPLACEMENTS:
        result = _replace(text, name, replacement)
        assert result == SCENE.format(replacement)
        assert not private_piece_disclosure(result)
        assert _disclosable_posts([{'body': text}, {'body': result}]) == [{'body': result}]
    for part in ('一緒に', '話せる', 'やっぱり'):
        with pytest.raises(PieceContractError, match='PIECE_SAFETY_UNAVAILABLE'):
            _replace(text, part, '…')


@pytest.mark.parametrize('text', [
    SCENE.format('友達'), SCENE.format('姉'), SCENE.format('家族'), SCENE.format('カラオケ'),
    'やっぱり秋。二人で紅葉を見たい。', 'やっぱ海。波の音を聞いて過ごせる。',
    'やっぱり旅。電車が好き。二人で何時間でも話せる。', 'やっぱ月。昨日よりよく見える。',
])
def test_an_ordinary_topic_or_relationship_is_not_a_named_companion(text):
    assert not private_piece_disclosure(text)


def test_editing_a_clue_keeps_the_unmasked_companion_after_a_line_break():
    text = 'いい日だった\nやっぱり陸。一緒にいられるし話せる。'
    assert private_piece_disclosure(text)
    with pytest.raises(PieceContractError, match='PIECE_SAFETY_UNAVAILABLE'):
        _replace(text, '一緒に', '…')
    copy = _replace(text, '陸', '友人')
    assert not private_piece_disclosure(copy)
    assert _disclosable_posts([{'body': text}, {'body': copy}]) == [{'body': copy}]
