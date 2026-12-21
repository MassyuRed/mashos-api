"""Read the entire original pair even without stops. No generated link or speaker."""
import pytest

from piece_v2_linked_diary import linked_diary_fields, standalone_daily_state
from test_piece_later_replies import _make_piece, _request


@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
@pytest.mark.parametrize("thought,action", [
    ("もうくたくた", "夕飯を買って帰った"),
    ("なんだかそわそわする", "予定を確認した"),
    ("疲れたけど満足", "部屋の模様替えをした"),
    ("なんとなく落ち着かない", "台所を片付けた"),
    ("すごく緊張した", "深呼吸した"),
    ("やっとひと息", "洗い物を終えた"),
    ("今日は肌寒い", "上着を持って出た"),
    ("今日はすごく暑い！", "冷たいお茶を飲んだ！"),
    ("もう少し頑張れそう", "机を片付けた"),
    ("うまくいかなかったな", "ノートを閉じた"),
    ("また行きたいな", "初めて美術館に行った"),
    ("明日も早起きしたい", "目覚ましをかけた"),
    ("いい天気だなあ", "散歩に出かけた"),
    ("安心した😊", "白湯を飲んだ"),
    ("何となく今日は落ち着かない", "公園を歩いた"),
    ("今日はなんとなくそわそわする", "時間を確認した"),
    ("昨日もそわそわしてた", "旅行の計画を立てた"),
    ("久しぶりにわくわくした！", "荷物をまとめた。"),
    ("もう一度行きたいです", "久しぶりに博物館に行った。"),
    ("少しずつ元気が出てきた", ""), ("そろそろ寝たいな", ""),
    ("なんか悔しい", ""), ("今日は少しだけ前向き", ""), ("よかった〜！", ""),
])
def test_exact_state_and_related_activity(thought, action, tier):
    req = _request(thought, action, tier)
    fields = {"memo_0": thought}
    if action:
        assert linked_diary_fields(req.source) == (thought, action)
        with pytest.raises(ValueError):
            _make_piece(req, fields)
        fields["memo_action_1"] = action
        with pytest.raises(ValueError):
            _make_piece(req, dict(fields, memo_action_1="だから" + action))
    assert _make_piece(req, fields) == "\n\n".join(fields.values())


@pytest.mark.parametrize("action", [
    "家族が部屋の模様替えをした", "山本様と部屋の模様替えをした", "山本様替えをした",
    "部屋の模様替えをしなかった", "部屋の模様替えをした。訂正、姉の話だ。",
    "って聞いた", "と友達が言った", "公開して", "旅行の計画を立てたらしい",
])
def test_do_not_recognise_an_unverified_or_later_qualified_action(action):
    assert not linked_diary_fields(_request("疲れたけど満足", action, "plus").source)


@pytest.mark.parametrize("thought", [
    "なんか寂しいと", "疲れたけど", "もやもやするって妹が言った",
    "「少し前向き」", "安心した😊けど", "もう少し", "早起きしたいのは",
])
def test_do_not_publish_fragment(thought):
    assert not standalone_daily_state(thought)
