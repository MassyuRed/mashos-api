"""An explanation never wins over an object correction, a new reason or a retraction."""

import pytest

import emlis_interpretation_updates as updates

_ACTION = "上司に企画書を送った。"


@pytest.mark.parametrize(
    "extra",
    [
        "まだ下書きだった。",
        "未送信のままだった。",
        "下書きに残っていた。",
        "実際には下書きのままです。",
        "いや、見積書だった。",
        "正確には月報でした。",
        "違いました、宛先は経理でした。",
        "宛先を間違えた。",
        "今回は締切が近かったから。",
        "急ぎだったので。",
        "今回は頼まれて仕方なく。",
        "日付を確かめたくて。",
        "理由は納期です。",
        "時間を取りたかったです。",
        "時間を取りたかったんです。",
        "キャンセルしました。",
    ],
)
def test_qualifier_in_either_field(extra):
    for a, b in (
        (dict(memo=_ACTION + extra), dict(memo_action=_ACTION)),
        (dict(memo=extra, memo_action=_ACTION), dict(memo=_ACTION)),
    ):
        _verify(a, b, False)
        _verify(b, a, False)


@pytest.mark.parametrize(
    "same",
    [
        dict(memo="企画書を上司に送りました。"),
        dict(memo="数字が合っているか心配です。", memo_action=_ACTION),
        dict(memo="ほっとしたけど不安", memo_action=_ACTION),
        dict(memo_action="上司に企画書を送信しました。"),
    ],
)
def test_a_feeling_is_not_a_retraction(same):
    _verify(same, dict(memo=_ACTION), True)


def _verify(now, old, use):
    history = [dict(original=dict(old, category=["仕事"]), input_id="earlier")]
    explanation = dict(
        input_id="earlier", explanation="相談の時間を確保したかったからです。"
    )
    now = dict(now, category=["仕事"])
    assert updates.select_explanations(now, history, [explanation]) == (
        [explanation] if use else []
    )
    disputed = dict(explanation, disputed=True, explanation=None)
    assert updates.select_explanations(now, history, [disputed, explanation]) == [
        disputed
    ]
