"""Private clarifications stay with the work and actor they described."""
import pytest

import emlis_interpretation_updates as updates


@pytest.mark.parametrize("before, now", [
    ("同僚に司会の交代を頼みました。", "同僚に受付の交代を頼みました。"),
    ("友達に旅行の日程を相談した。", "友達に通院の日程を相談した。"),
    ("後輩から展示の資料の確認を頼まれた。", "後輩から会議の資料の確認を頼まれた。"),
    ("先輩に劇場の座席について相談しました。", "先輩に列車の座席について相談しました。"),
    ("母と朝の散歩に行った。", "母と夕方の散歩に行った。"),
    ("同僚が資料を確認した。", "同僚に資料を確認した。"),
    ("同僚に受付の交代を頼んだ。", "同僚に受付の交代を頼まなかった。"),
    ("同僚に受付の交代を依頼した。", "同僚に受付の交代を依頼しなかった。"),
    ("友人と集会に参加しました。", "友人と集会に参加しませんでした。"),
    ("友人と散歩に行った。", "友人と散歩に行かなかった。"),
    ("当番を断った。", "当番を引き受けた。"),
    ("時間があったので、私は当番を断りませんでした。", "時間があったので、私は当番を断りました。"),
    ("時間があったので、私は当番を断りました。", "別の仕事が入ったので、私は当番を断りました。"),
    ("急用が入ったので当番を断った。", "先約があるので当番を断った。"),
    ("急用が入ったので、同僚に会場の予約を頼んだ。", "手が離せなかったので、同僚に会場の予約を頼んだ。"),
    ("会場の予約を頼んだのは、別の仕事が忙しかったから。", "会場の予約を頼んだのは、違う意見が聞きたかったから。"),
])
def test_shared_actor_and_nouns_do_not_merge_episodes(before, now):
    row = dict(input_id="one", explanation="他に予定が入ったのは、その日だけです。")
    for old, new in ((before, now), (now, before)):
        history = [dict(input_id="one", original=dict(memo=old, category=["仕事"]))]
        current = dict(memo_action=new, category=["仕事"])
        assert not updates.select_explanations(current, history, [row])
        objection = dict(row, disputed=True, explanation=None)
        assert updates.select_explanations(current, history, [objection, row]) == [objection]


@pytest.mark.parametrize("before, now", [
    ("同僚に受付の交代を依頼した。", "同僚に受付の交代を頼んだ。"),
    ("後輩の資料を見直した。", "後輩に資料について確認した。"),
    ("友人に旅行の日程を相談した。", "友達に旅行の日程を相談しました。まだ返事は来ていない。"),
    ("同僚に会場の予約を頼んだ。", "今回も同僚に会場の予約を頼んだ。無理はしなかった。"),
    ("後輩に発表の進行を頼んだ。", "今日も後輩に発表の進行を頼んだ。今回は進め方を一緒に確認できた。"),
    ("別の仕事が入ったので、私は当番を断った。", "別の仕事が入ったので、私は当番を断りました。"),
])
def test_same_task_preserves_the_original_words_and_revision(before, now):
    prior = dict(input_id="one", original=dict(memo=before, category=["仕事"]))
    note = "時間があったのは、その日だけです。"
    row = dict(input_id="one", explanation=note, id="note", revision=3)
    current = dict(memo=now, category=["仕事"])
    selected = updates.select_explanations(current, [prior], [row])
    assert selected == [row] and row["explanation"] == note
    assert updates.guards(selected) == [["note", 3]]
    assert not updates.select_explanations(dict(current, category=["趣味"]), [prior], [row])
