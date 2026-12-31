"""A person's name can occur before a described item or an act of care."""
import pytest

from piece_public_read_service import _disclosable_posts
from piece_v2_redaction import REPLACEMENTS
from piece_v2_submitted_note import private_piece_disclosure, saved_submitted_note
from test_b05_diary_meeting import _request


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,person,role', [
    ('湊に荷物を運んでもらえて助かった', '湊', '親友'),
    ('渚に代わりに窓を開けてもらった', '渚', '同僚'),
    ('灯がそっと傘を差し出してくれた', '灯', '妹'),
    ('私は舞台で震えた\n涼がそっと背中をさすってくれた', '涼', '友人'),
    ('駅で\n凛が手を優しく握ってくれた', '凛', '姉'),
    ('鞄を開けた\n楓の小さな赤い長靴が入っていた\nあの笑い声が懐かしい', '楓', '妹'),
    ('陸の使い込んだ茶色いグラブがあった\nまた二人で投げ合いたくなった', '陸', '兄'),
    ('遥の大きな青い傘が写っていた\n肩を寄せて歩いた坂道を思い出した', '遥', '友達'),
    ('杏の縁が欠けた白いマグカップを見た\nあの日を思い出した\nまた話したくなった', '杏', '姉'),
    ('潤の色あせた緑のタオル\n二人で歩いた道を思い出した', '潤', '弟'),
    ('私も\n泉の小さな\n手袋を返した', '泉', '同僚'),
])
def test_only_the_identifying_version_is_withheld(memo, person, role, tier):
    for sep in ('\n', '　', ''):
        named = memo.replace('\n', sep)
        anonymous = named.replace(person, role)
        assert private_piece_disclosure(named)
        assert not private_piece_disclosure(anonymous)
        assert _disclosable_posts([{'body': named}, {'body': anonymous}]) == [{'body': anonymous}]
    assert saved_submitted_note(_request(memo, None, tier).source) is None
    for replacement in REPLACEMENTS:
        assert not private_piece_disclosure(memo.replace(person, replacement))


@pytest.mark.parametrize('memo', [
    '紙に名前を書いてもらった', '机に文庫本を置いてもらった', '先に荷物を運んでもらえて助かった',
    '汗を拭いた。肩にタオルを掛けてもらった', '来る前に代わりに店を開けてもらった',
    '写真の白い手編みのマフラーを見て母との日々を思い出した', '野球の古い革のグラブを返した',
    '京都の小さな赤い手袋を返した', '駅で係がそっと手袋を差し出してくれた',
    '空の古いコップを渡した', '布の小さな青い手袋を返した', '陶器の青いカップを渡した',
    '姉の使い込んだ赤いバッグを預かった', '春の古い手帳を返した', '店の大きな傘を借りた',
    '婿の古い傘を返した', '嫁の小さな手袋を借りた', '隣の大きな傘を借りた',
    '先生がそっと背中をさすってくれた', '風が手を撫でてくれた', '娘が肩を揉んでくれた',
    '羽の小さな傘がきれいだった', '小さな赤い長靴を見たら二人で遊んだ日を思い出した',
    '楓の小さな長靴があった。二人で歩いた道を思い出した',
    '楓の小さな長靴を見た。「二人で歩いたのが懐かしい」',
])
def test_description_or_a_different_sentence_is_insufficient(memo):
    assert not private_piece_disclosure(memo)
