"""An invitation date and one's own latest reply deadline are different facts."""
import analysis_if_route_service as service
import pytest
from test_analysis_if_invitation_fixed_plan import _FIXED, _OUTING
from test_analysis_if_invitation_reply_day import propose
from test_analysis_if_routes import OWNER, EngineStatus, if_route


@pytest.mark.parametrize("written,shown,by", [
    ("返事は明日じゃなくて、今日中にする。", "返事は今日中にする。", "今日中に"),
    ("返信は明日中にします。", "返信は明日中にします。", "明日中に"),
    ("明日じゃなくて、今日中に返事をする。", "今日中に返事をする。", "今日中に"),
    ("返事は今日中にしたい。", "返事は今日中にしたい。", "今日中に"),
    ("返事は明日までにする。訂正、今日中にする。", "返事は今日中にする。", "今日中に"),
    ("私は、返信は今日中にします。やっぱり明日までにします。", "私は、返信は明日までにします。", "明日までに"),
])
def test_spoken_reply_deadline_is_shared_by_the_prose_and_three_diagrams(written, shown, by):
    result = propose((_FIXED, written), wish=_OUTING)
    assert result.status is EngineStatus.GENERATED
    raw = result.artifact.to_storage()
    content = raw["content_text"]
    checked = if_route.from_storage(raw, authenticated_owner_scope=OWNER)
    view = checked.safe_projection(authenticated_owner_scope=OWNER)
    service._display_shared_conditions(view, content)
    assert shown in content
    if shown != written:
        assert written not in content
    for row in view["scenarios"]:
        step = row["nodes"][1]["visible_label"]
        assert step in content and by in step and "来週末のカラオケ" in step
        assert step.count("？") == 1
        assert row["required_conditions"] == row["edges"][0]["visible_condition_labels"] == [_FIXED, shown]
    assert checked.to_storage() == raw
    assert written in raw["safe_projection"]["scenarios"][0]["required_conditions"]


@pytest.mark.parametrize("text", [
    "仲間の返事は今日中にする。", "友人は、明日じゃなくて、今日中に返事をする。",
    "「明日じゃなくて、今日中に返事をする」と友人が言った。",
    "返信は今日中にしない。", "返事は今日中にするか迷っている。",
    "返事は明日までにする。訂正、今日中にする。訂正、来週にする。",
    "返事は今日中にする。明日は来週の予定を決める。", "返事は今日中にできそうだ。",
])
def test_someone_elses_words_and_uncertain_plans_are_not_rewritten(text):
    assert if_route.reply_condition(text) == text
    assert if_route.reply_condition(text, ["今日中に返事をします。"] * 3) == text


def test_respect_the_displayed_deadline_without_reinterpreting_a_saved_choice(monkeypatch):
    limits = (_FIXED, "返事は明日じゃなくて、今日中にする。")
    with monkeypatch.context() as patch:
        patch.setattr(if_route, "_INVITATION_READINGS", tuple(
            v for v in if_route._INVITATION_READINGS if v not in if_route._REPLY_TIMES))
        old = propose(limits, wish=_OUTING).artifact.to_storage()
    assert if_route.from_storage(old, authenticated_owner_scope=OWNER).to_storage() == old
    assert propose(limits, wish=_OUTING, action="明日、仲間に返事をします。").artifact is None
    assert if_route.reply_condition(limits[1], ["今日中に返事をします。", "別の日にします。"]) == limits[1]
