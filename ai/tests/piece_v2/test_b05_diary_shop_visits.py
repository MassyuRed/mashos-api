"""A standalone type of shop is not an arbitrary name ending in 屋さん."""
import pytest
import test_emlis_two_preparations as questions

from cocolon_meaning_experience_engine.piece_source import _role_bindings
from piece_v2_contract import PieceContractError
import test_b05_piece_model_saved_pipeline as saved
from test_b05_piece_model_saved_pipeline import _check_saved_short_thought

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db

_BAKERY = "帰り道、ふとパン屋さんからいい匂いがした。お腹すいた。"


@pytest.mark.parametrize("tier,memo", [
    ("premium", _BAKERY),
    ("free", "仕事帰りにパン屋さんの前を通った。"),
    ("plus", "近所のケーキ屋さんでケーキを買った。"),
    ("premium", "駅前のドーナツ屋さんに立ち寄った。"),
    ("plus", "散歩中、ピザ屋さんからいい匂いがした。お腹が空いた。"),
    ("free", "昨日はラーメン屋さんでラーメンを食べた。"),
])
def test_anonymous_shop_account_is_retained(saved_piece_db, monkeypatch, consent, tier, memo):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, "", None, True,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("memo,draft", [
    (_BAKERY.replace("パン屋", "山田パン屋"), None),
    (_BAKERY.replace("パン屋", "田中"), None),
    (_BAKERY.replace("お腹すいた。", "鈴木さんと話した。"), None),
    ("友人のパン屋さんからいい匂いがした。", None),
    ("パン屋さんに名前を聞いた。", None),
    (_BAKERY, [_BAKERY.replace("パン屋", "田中")]),
    (_BAKERY, [_BAKERY.removesuffix("お腹すいた。")]),
])
def test_shop_account_cannot_expose_a_name_or_change_the_text(saved_piece_db, monkeypatch, consent, memo, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, "plus", memo, "", draft, False,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("text", [
    "太田屋さんに寄った。", "青空パン屋さんに寄った。", "さくらパン屋さんに寄った。",
    "青空・パン屋さんに寄った。", "あかりのパン屋さんに寄った。", "近所のケーキ屋さんに電話した。",
    "「パン屋さんでパンを買った。」", "パン屋さんの前を通った。佐藤さんと話した。",
])
def test_suffix_alone_cannot_bypass_the_person_check(text):
    with pytest.raises(PieceContractError) as failure:
        _role_bindings(text)
    assert failure.value.detail in ("public_role_binding_missing", "public_identity_is_material")
