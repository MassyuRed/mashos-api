"""An old explanation belongs to a specific action by a specific person."""
import json

import pytest

import emlis_interpretation_updates as updates
from cocolon_meaning_experience_engine.natural_reply import _receive_explained_pair


@pytest.mark.parametrize("before, now, same", [
    ("佐藤さんに会議の資料を頼んだ。田中さんに展示の資料を頼んだ。",
     "田中さんに会議の資料を頼んだ。佐藤さんに展示の資料を頼んだ。", False),
    ("先輩に資料の確認を頼んだ。後輩に会場の予約を頼んだ。",
     "後輩に資料の確認を頼んだ。先輩に会場の予約を頼んだ。", False),
    ("先輩に資料の確認を頼んだ。後輩に会場の予約を頼んだ。",
     "後輩に会場の予約を頼んだ。先輩に資料の確認を頼んだ。返事はまだ来ていない。", True),
    ("佐藤さんに会議の資料を頼んだ。田中さんに展示の資料を頼んだ。",
     "田中さんに展示の資料を頼み、佐藤さんに会議の資料を頼みました。", True),
    ("先輩に資料の確認を頼んだ。後輩に会場の予約を頼んだ。",
     "先輩に、資料の確認を頼んだ。後輩に、会場の予約を頼んだ。", True),
    ("同僚に会場の予約を頼んだ。", "同僚に会場の予約を頼むか迷っている。", False),
    ("同僚に会場の予約を頼んだ。", "同僚に会場の予約を頼む予定です。", False),
    ("同僚に会場の予約を頼んだ。", "同僚に会場の予約を頼もうと思っている。", False),
    ("先輩に仕事の相談をした。", "先輩に進路の相談をした。", False),
    ("母に進路の相談をした。", "母に引っ越しの相談をした。", False),
    ("後輩に会議の資料を見せた。", "後輩に展示の資料を見せた。", False),
    ("後輩に会議の資料を見せた。", "後輩に会議の資料を見せなかった。", False),
    ("同僚に『資料の確認を頼んだ』と言われた。", "同僚に資料の確認を頼んだ。", False),
    ("同僚に資料の確認を頼んだ。", "同僚に「資料の確認を頼んだ」と言われた。", False),
    ("同僚に資料の確認を頼んだ。", "同僚に資料の確認を頼んだ。「いいよ」と返事が来た。", True),
])
def test_actor_assignment_and_intent(before, now, same):
    note = dict(input_id="old", id="a", revision=3, explanation="前回は仕事の都合で時間が足りなかったからです。")
    for past, today in ((before, now), (now, before)):
        history = [dict(input_id="old", original=dict(memo=past, category=["仕事"]))]
        current = dict(memo_action=today, category=["仕事"])
        selected = updates.select_explanations(current, history, [note])
        assert updates.guards(selected) == ([["a", 3]] if same else [])
        dispute = dict(note, disputed=True, explanation=None)
        assert updates.select_explanations(current, history, [dispute, note]) == [dispute]


def receive(before, memo, note, text):
    now = {"本人の言葉": [memo], "本人が選んだ気持ち": [dict(type="平穏", strength="medium")]}
    past = {"本人の言葉": [before], "本人が後から教えてくれたこと": [note]}
    scenes = {"今回お返事する記録": now, "以前の記録とその補足": [past]}
    return _receive_explained_pair(text, [{"content": "「穏やかな気持ちだったんですね」"},
                                          {"content": json.dumps(scenes, ensure_ascii=False, separators=(",", ":"))}])


@pytest.mark.parametrize("gap", ["", "\n", " \r\n"])
def test_newline_does_not_restore_a_rejected_reason(gap):
    before = "後輩に発表の進行を頼んだ。"
    today = "今日も後輩に発表の進行を頼んだ。打ち合わせも一緒にできた。"
    note = "発表の進行を頼んだのは、忙しかったからではなく、後輩にも経験してほしかったからです。"
    draft = ("前回は、忙しかったからではなく、後輩にも経験してほしかったからです。" + gap
             + "今回は、後輩に発表の進行を頼み、打ち合わせも一緒にできたんですね。穏やかな気持ちだったんですね。")
    actual = receive(before, today, note, draft)
    assert "忙しかった" not in actual and "後輩にも経験してほしかった" in actual
    assert actual.endswith("今回は、後輩に発表の進行を頼み、打ち合わせも一緒にできて、穏やかな気持ちだったんですね。")
    mismatch = today.replace("一緒にできた", "一緒にできなかった")
    assert "一緒にできて、" not in receive(before, mismatch, note, draft)


def test_two_requests_can_be_joined_only_when_both_are_authored_in_the_same_direction():
    before = "先輩に資料の確認を頼んだ。後輩に会場の予約を頼んだ。"
    today = "後輩に会場の予約を頼んだ。先輩に資料の確認を頼んだ。返事はまだ来ていない。"
    note = "ほっとしたのは、会場の予約がすぐに取れたからです。"
    prior = "前回は、会場の予約がすぐに取れたことでほっとされたんですね。"
    draft = prior + "今回は、後輩に会場の予約を頼み、先輩に資料の確認を頼まれたんですね。返事はまだ来ていないんですね。"
    correct = prior + "今回は、後輩に会場の予約を、先輩に資料の確認を頼んだんですね。返事はまだ来ていないんですね。"
    assert receive(before, today, note, draft) == correct
    for changed in (today.replace("確認を頼んだ", "確認を頼まれた"), today.replace("予約を頼んだ", "予約を頼まなかった"),
                    today.replace("後輩", "同僚"), before):
        assert receive(before, changed, note, draft) == draft


@pytest.mark.parametrize("bridge", ["ではなく、", "じゃないです。", "ではありません。\n"])
@pytest.mark.parametrize("draft", [
    "前回は、忙しかったからだったんですね。",
    "前回は、発表の進行を頼んだのは、忙しかったからではなく、後輩にも経験してほしかったからです。",
    "前回は、忙しかったからじゃないです。後輩にも経験してほしかったからなんですね。",
])
def test_denied_previous_motive_is_not_the_reason_today(bridge, draft):
    previous = "後輩に発表の進行を頼んだ。"
    now = "今日は忙しかったから、後輩に発表の進行を頼んだ。"
    note = "それは違います。発表の進行を頼んだのは、忙しかったから" + bridge + "後輩にも経験してほしかったからです。"
    today = "今回は忙しかったから、後輩に発表の進行を頼んだんですね。"
    actual = receive(previous, now, note, draft + today)
    assert actual == "前回、発表の進行を頼んだのは、後輩にも経験してほしかったからだったんですね。" + today
    for other in (note + "でも、別の話です。", note.replace("進行", "準備"), "同僚が言ったのは、" + note):
        assert receive(previous, now, other, draft + today) == draft + today


@pytest.mark.parametrize("change", ["じゃなくて、", "ではありません。", "です。訂正、"])
@pytest.mark.parametrize("ending", ["んです", "のです", "ためです"])
def test_the_reason_given_for_an_earlier_assignment_does_not_replace_todays_reason(change, ending):
    old = "後輩に受付を頼んだ。"
    now = "今日は時間がなかったから、後輩に受付を頼んだ。"
    comment = "受付を頼んだのは、時間がなかったから" + change + "準備に集中したかった" + ending + "。"
    today = "今回は時間がなかったから、後輩に受付を頼んだんですね。"
    draft = "前回は時間がなかったからだったんですね。" + today
    assert receive(old, now, comment, draft) == "前回、受付を頼んだのは、準備に集中したかったからだったんですね。" + today
    for other in ("同僚が準備に", "今は準備に", "次は準備に"):
        assert receive(old, now, comment.replace("準備に", other), draft) == draft
