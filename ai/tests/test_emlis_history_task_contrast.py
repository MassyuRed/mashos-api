"""Limit a comparison to what the writer has explicitly supplied."""

import pytest

from cocolon_meaning_experience_engine.history_task_contrast import receive

BEFORE = "後輩から会議の資料の確認を頼まれた。"
NOW = "後輩から展示の資料の確認を頼まれた。写真の並び順が気になった。"
OLD = "別の仕事が入ったので、私は当番を断りました。"
NEW = "今月は締切と予定が重なったので、私は当番を断りました。"


def pair(now=NOW, before=BEFORE):
    def row(memo):
        return dict(
            memo=memo,
            category=["仕事"],
            emotions=["平穏"],
            emotion_details=[dict(type="平穏", strength="medium")],
        )

    source = dict(current=row(now), past_user_records=[dict(original=row(before))])
    return source, dict(
        records=[
            dict(
                scope=scope,
                active_fields=[
                    dict(source_role="ORIGINAL_INPUT", field_path="memo", text=text)
                ],
            )
            for scope, text in (("CURRENT_INPUT", now), ("PAST_RECORD", before))
        ]
    )


def test_different_documents():
    out = receive(*pair())
    assert "前は会議の資料で、今回は展示の資料" in out
    assert "写真の並び順が気になった" in out and "気配り" not in out


def test_repeated_decision_has_two_different_reasons():
    out = receive(*pair(NEW, OLD))
    assert "別の仕事が入ったから" in out and "今月は締切と予定が重なって" in out
    assert "ペース" not in out and out.count("断った") == 2


@pytest.mark.parametrize(
    "now,before",
    [
        (NOW.replace("展示", "会議"), BEFORE),
        (NOW.replace("後輩", "部長"), BEFORE),
        (NOW.replace("気になった", "気にならなかった"), BEFORE),
        (NEW.replace("私は", "姉は"), OLD),
        (NEW.replace("断りました", "引き受けました"), OLD),
        (NEW.replace("今月は", "前回は"), OLD),
        (NEW, NEW),
        (NEW, OLD.replace("当番", "幹事")),
    ],
)
def test_skip_unsupported_pairs(now, before):
    assert receive(*pair(now, before)) is None


@pytest.mark.parametrize(
    "key",
    [
        "current_answers",
        "prior_answers",
        "interpretation_corrections",
        "watashi_map_reception",
        "user_frame_feedback",
    ],
)
def test_does_not_silence_other_information(key):
    source, writer = pair()
    source[key] = [{}]
    assert receive(source, writer) is None


def test_check_scope_and_active_text():
    source, writer = pair()
    source["current"]["category"] = ["趣味"]
    assert receive(source, writer) is None
    source, writer = pair()
    writer["records"][1]["active_fields"][0]["text"] = "別の仕事"
    assert receive(source, writer) is None
    source, writer = pair()
    source["current"]["emotion_details"][0]["strength"] = "weak"
    assert receive(source, writer) is None


@pytest.mark.parametrize("reverse", [True, False])
def test_distinguish_assignment_from_order(reverse):
    was = "森さんに講座の案内を頼んだ。村田さんに研修の受付を頼んだ。"
    current = ["村田さんに講座の案内を頼んだ", "森さんに研修の受付を頼んだ"]
    if reverse:
        current.reverse()
    body = receive(*pair("。".join(current), was))
    assert "今回は講座の案内を村田さんに、研修の受付を森さんに" in body
    assert not receive(
        *pair("村田さんに研修の受付を頼んだ。森さんに講座の案内を頼んだ。", was)
    )
    assert not receive(
        *pair("森さんに講座の案内を頼んだ。森さんに研修の受付を頼んだ。", was)
    )


def test_past_request_is_not_a_current_decision():
    text = "先生に座席の手配を頼むか迷っています。返事は急いでいません。"
    body = receive(*pair(text, "先生に座席の手配を頼んだ。"))
    assert "前回は先生に座席の手配を頼んだ" in body and "まだ迷っている" in body
    assert not receive(*pair(text, "先生に会場の予約を頼んだ。"))
