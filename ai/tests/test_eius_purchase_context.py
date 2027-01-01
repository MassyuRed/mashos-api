"""Sharing a product name is insufficient to reuse a private explanation."""

import pytest
import emlis_interpretation_updates as updates


@pytest.mark.parametrize(
    "later",
    [
        "ミシンを買った。でもキャンセルした。",
        "ミシンを買った。違いました。",
        "ミシンを買った。買っていなかった。",
        "ミシンを買いたい。",
        "ミシンを買ってもらった。",
        "ミシンを返品した。",
        "自分で服を作りたくてミシンを買った。",
        "母がミシンを買った。",
        "母にミシンを買った。",
        "ミシンを買わなかった。",
        "ミシンを買った？",
        "ミシンを買った つもりでした。",
        "ミシンを売った。",
        "ミシンを買った。訂正、まだです。",
        "ミシンを買った。返品しました。",
        "ミシンを買った。妹のためです。",
        "『ミシンを買った』と言われた。",
        "ミシンを買った。部品を購入した。",
        "別のミシンを買った。",
        "ミシンを買う予定です。",
        "ミシンを購入したい。",
        "ミシンを買った。やっぱり違います。",
    ],
)
def test_distinct_choice(later):
    verify("ミシンを買った。", later, False)


@pytest.mark.parametrize(
    "earlier, later",
    [
        ("ミシンを買った。", "ミシンを買いました。"),
        (
            "替え糸が店頭受取の対象ではなかったので、私は織り機を買いませんでした。",
            "替え糸が店頭受取の対象ではなかったので、私は織り機を買いませんでした。",
        ),
        ("ミシンを買った。", "今日もミシンを購入しました。"),
        ("ミシンを買わなかった。", "ミシンを買いませんでした。"),
        (
            "予算内だったので、私はミシンを買いました。",
            "予算内だったので、私はミシンを買った。",
        ),
    ],
)
def test_same_choice(earlier, later):
    verify(earlier, later, True)


def verify(earlier, later, use):
    for a, b in ((earlier, later), (later, earlier)):
        history = [dict(original=dict(memo=a, category=["趣味"]), input_id="earlier")]
        row = dict(input_id="earlier", explanation="家でも練習したかったからです。")
        current = dict(memo_action=b, category=["趣味"])
        assert updates.select_explanations(current, history, [row]) == (
            [row] if use else []
        )
        dispute = dict(row, disputed=True, explanation=None)
        assert updates.select_explanations(current, history, [row, dispute]) == [
            dispute
        ]


@pytest.mark.parametrize("later", [
    "私は買っていません。", "まだ買ってません。", "購入していませんでした。",
    "買ったのは私ではありませんでした。", "私が買ったわけではありません。",
    "購入したのは私ではありません。", "私は買わなかったんです。",
])
def test_do_not_restore_explanations_after_the_purchase_is_denied(later):
    verify("ミシンを買った。", "ミシンを買った。" + later, False)
