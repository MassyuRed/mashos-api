"""A past explanation belongs to the action described by that person."""
import pytest

import emlis_interpretation_updates as updates
from cocolon_meaning_experience_engine.interpretation_update import needs_explanation


@pytest.mark.parametrize("earlier, today, use", [
    ("会議の資料を送った。", "会議の資料を送っていない。", False),
    ("事務局に 会議の資料を送った。", "取引先に 会議の資料を送った。", False),
    ("会議の資料を送った。", "会議の資料を送った つもりだった。", False),
    ("会議の資料を送った。", "会議の資料を送った？", False),
    ("会議の資料を送った。", "会議の資料を送った ?", False),
    ("申請書を提出できた。", "申請書を提出できなかった。", False),
    ("会議の資料を送信できた。", "会議の資料を受信できた。", False),
    ("事務局に会議の資料を送った。", "取引先に会議の資料を送った。", False),
    ("会議の資料を事務局に送った。", "会議の資料を取引先に送った。", False),
    ("太郎が会議の資料を送った。", "花子が会議の資料を送った。", False),
    ("りささんに会議の資料を送った。", "ゆかさんに会議の資料を送った。", False),
    ("会議の資料を送った。", "会議の資料を送った。訂正、まだです。", False),
    ("会議の資料を送った。", "会議の資料を受け取った。", False),
    ("会議の資料を送った。", "会議の資料を送ったつもりだった。", False),
    ("会議の資料を送った。", "会議の資料を送ってもらった。", False),
    ("会議の資料を送った。", "会議の資料を送るつもり。", False),
    ("会議の資料を送った。", "会議の資料を送れなかった。", False),
    ("会議の資料を送った。", "会議の資料を送ったか確認した。", False),
    ("会議の資料を送った。", "会議の資料を書いた。", False),
    ("会議の資料を送った。", "会議の資料を送ってほしいと頼まれた。", False),
    ("会議の資料を送った。", "会議の資料は見ていない。", False),
    ("会議の資料を送った。", "会議の資料を送らないことにした。", False),
    ("同僚に会議の資料を送った。", "同僚に研修の資料を送った。", False),
    ("同僚に会議の資料を送った。", "同僚が会議の資料を送った。", False),
    ("同僚に会議の資料を送った。", "同僚に会議の資料を送りました。", True),
    ("同僚に会議の資料を送った。", "同僚に会議の資料を送信しました。", True),
    ("会議の資料を送った。", "今日も会議の資料を送った。", True),
    ("申請書を提出した。", "申請書を提出できなかった。", False),
    ("申請書を提出した。", "申請書を提出しました。", True),
    ("先輩に報告書を渡した。", "先輩から報告書を受け取った。", False),
    ("先輩に報告書を渡した。", "先輩に報告書を渡しました。", True),
    ("先輩から報告書を受け取った。", "先輩から報告書を受け取りました。", True),
])
def test_same_noun_is_not_a_reason_to_reuse_a_private_note(earlier, today, use):
    for a, b in ((earlier, today), (today, earlier)):
        history = [dict(original=dict(memo=a, category=["仕事"]), input_id="record")]
        current = dict(memo_action=b, category=["仕事"])
        row = dict(input_id="record", explanation="前回は締め切りが迫っていたからです。")
        assert updates.select_explanations(current, history, [row]) == ([row] if use else [])
        dispute = dict(row, disputed=True, explanation=None)
        assert updates.select_explanations(current, history, [row, dispute]) == [dispute]


@pytest.mark.parametrize("objection", [
    "そういうつもりじゃないです", "そんな意味ではありませんでした。", "そうは思ってない",
    "そんなふうに感じていません。", "そこはちょっと違うかも。", "違うかな…",
])
def test_objection_does_not_supply_a_new_fact(objection):
    assert needs_explanation(objection)
    assert not needs_explanation(objection + "。締め切りのことが気になったんです。")
    assert not needs_explanation("先輩に「" + objection + "」と言われた。")
