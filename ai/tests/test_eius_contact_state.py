"""An unspoken reply cannot inherit a reason for actually replying."""
import pytest
import emlis_interpretation_updates as updates


def selected(first, later, *, disputed=False):
    history = [dict(input_id="past", original=dict(memo_action=first, category=["仕事"]))]
    row = dict(input_id="past", explanation="一人で決めたくなかったからです。")
    objection = dict(input_id="past", explanation=None, disputed=True)
    rows = [row, objection] if disputed else [row]
    return updates.select_explanations(dict(memo=later, category=["仕事"]), history, rows)


@pytest.mark.parametrize("act, wish, failed", [
    ("言い返した", "言い返せばよかった", "言い返せなかった"),
    ("相談しました", "相談すればよかった", "相談できませんでした"),
    ("伝えた", "伝えれば良かった", "伝えられなかった"),
    ("聞いた", "聞けばよかった", "聞けなかった"),
    ("話した", "話せばよかった", "話せませんでした"),
    ("連絡した", "連絡しておけばよかった", "連絡しなかった"),
    ("断った", "断ればよかった", "断れなかった"),
])
def test_keep_the_same_topic_and_person_but_distinguish_what_happened(act, wish, failed):
    scene = "上司に来週の当番について"
    episodes = [scene + verb + "。" for verb in (act, wish, failed)]
    for first in episodes:
        for later in episodes:
            assert bool(selected(first, later)) == (first == later), (first, later)
            assert selected(first, later, disputed=True) == [
                dict(input_id="past", explanation=None, disputed=True)]


def test_completed_and_polite_forms_agree_and_the_other_activity_is_not_the_answer():
    source = "上司に会議の時間について相談した。"
    assert selected(source, "上司に会議の時間について相談しました。")
    assert selected(source, "上司に会議の時間について相談した。早く寝ればよかった。")
    assert not selected(source, "上司に会議の時間について相談すればよかった。")


@pytest.mark.parametrize("ending", [
    ("言い返した", "言い返したかった", "言い返したくなかった", "言い返せなかった"),
    ("伝えた", "伝えたかった", "伝えたくなかった", "伝えられなかった"),
])
def test_opposite_intentions_do_not_turn_into_an_action_or_inability(ending):
    for earlier in ending:
        for later in ending:
            if earlier != later:
                scene = "上司に来週の当番について"
                assert not selected(scene + earlier + "。", scene + later + "。")


@pytest.mark.parametrize("later", [
    "上司に来週の当番について「言い返した」と言われた。",
    "上司に来週の当番について『言い返した。』と聞いた。",
    "上司に来週の当番について言い返したと聞いた。",
    "上司に来週の当番について言い返された。",
    "上司に来週の当番について同僚が言い返した。",
    "上司に来週の当番について言い返した。いや、言い返せなかった。",
    "上司に来週の当番について言い返した。訂正、何も言えなかった。",
])
def test_the_same_words_in_a_report_or_correction_are_not_a_completed_reply(later):
    old = "上司に来週の当番について言い返した。"
    for first, second in ((old, later), (later, old)):
        assert not selected(first, second)
        assert selected(first, second, disputed=True) == [
            dict(input_id="past", explanation=None, disputed=True)]
