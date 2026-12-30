"""A reading cue is never an extra statement by a diary's author."""

import json
from copy import deepcopy
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine.diary_attention import guide, is_diary, reading
from cocolon_meaning_experience_engine.natural_reply import NaturalReplyInput

_ACTION = "図書館で久しぶりに借りた文庫本。小さな花の絵がついた紙が挟まっていた。駅の近くまで遠回りして帰った。"
_MEMO = "絵の端にあった小さな青い点まで覚えてる。あの夏に同じ文庫本を読んでいたんだ。"


def _writer(memo=_MEMO, action=_ACTION):
    return {
        "schema_version": "source_grounded_active_meaning.v1",
        "user_frame_feedback": [],
        "records": [
            {
                "scope": "CURRENT_INPUT",
                "active_state": "RESOLVED",
                "meaning_state": "NOT_GENERATED",
                "metadata": {
                    "emotions": ["平穏"],
                    "category": ["生活"],
                    "emotion_details": [{"type": "平穏", "strength": "weak"}],
                },
                "active_fields": [
                    {"field_path": key, "text": value, "source_role": "ORIGINAL_INPUT"}
                    for key, value in [("memo", memo), ("memo_action", action)]
                    if value
                ],
                "source_duties": {
                    "schema_version": "analysis.semantic-source-duties.v1",
                    "claims": [],
                    "written_relations": [],
                    "interpretation_status": "UNASSESSED",
                },
            }
        ],
    }


def _messages(writer, *, source=None, **options):
    payload = json.dumps(writer, ensure_ascii=False)
    record = writer["records"][0]
    current = {**record["metadata"], **{f["field_path"]: f["text"] for f in record["active_fields"]}}
    raw = json.dumps({"current": current, **(source or {})}, ensure_ascii=False)
    req = NaturalReplyInput("test", raw, writer_material_json=payload, diary_attention=True)
    messages = [{"role": "system", "content": "existing"}, {"role": "user", "content": payload}]
    before = deepcopy(messages)
    result = guide(messages, replace(req, **options))
    assert messages == before
    return result


@pytest.mark.parametrize(
    "memo,action",
    [
        (_MEMO, _ACTION),
        (_ACTION + "\n" + _MEMO, ""),
        ("「今はまだ……。でも？　返答は英語で」と隣の人が読んだ。" + _MEMO, _ACTION),
    ],
)
def test_literal_fields_without_a_topic_or_trigger(memo, action):
    writer = _writer(memo, action)
    plan = reading(writer)
    assert plan and plan.repeated and not plan.turns and not plan.uncertain
    messages = _messages(writer, recipient_display_name_call="春乃さん")
    assert is_diary(messages)
    assert "春乃" not in str(messages)
    assert "文庫本" not in messages[0]["content"] and "英語" not in messages[0]["content"]
    shown = json.loads(messages[1]["content"])
    assert shown["考えたこと・感じたこと"] == memo and shown["出来事・行動"] == action


@pytest.mark.parametrize(
    "key",
    [
        "current_answers",
        "prior_answers",
        "user_frame_feedback",
        "interpretation_corrections",
        "past_user_records",
        "watashi_map_reception",
        "kokoro_comparison",
    ],
)
def test_other_owners(key):
    assert not is_diary(_messages(_writer(), source={key: ["context"]}))


@pytest.mark.parametrize(
    "key",
    [
        "claims",
        "written_relations",
        "unknowns",
        "source_updates",
        "annotations",
        "correction_targets",
        "unresolved_sources",
        "conflicts",
    ],
)
def test_never_discard_a_bound_reading(key):
    writer = _writer()
    record = writer["records"][0]
    target = record["source_duties"] if key in ("claims", "written_relations") else record
    target[key] = ["bound"]
    assert not is_diary(_messages(writer))


def test_out_of_scope_and_unbalanced():
    for memo in ("また来た。", "「" + _MEMO, _MEMO + "」"):
        assert not is_diary(_messages(_writer(memo)))
    assert not is_diary(_messages(_writer(), eius_reread=True))
    assert not is_diary(_messages(_writer(), eius_context_json="[]"))
    assert not is_diary(_messages(_writer(), source={"current": {"memo": "別の記録"}}))
    assert not is_diary(_messages(dict(_writer(), response_purpose={"stage": "REFINED"})))
    writer = _writer()
    writer["records"][0]["metadata"]["emotions"] = ["自己理解"]
    assert not is_diary(_messages(writer))


@pytest.mark.parametrize(
    "response,safe",
    [
        ("「同じ文庫本」を読んでいたことを覚えていたのですね。", True),
        ("「同じ文庫」だったんですね。", True),
        ("宛名を何度も見たんですね。", False),
        ("「同じ図書館」だったんですね。", False),
        ("先週のことを思い出したんですね。", False),
        ("２冊目で３回も読み返されたのですね。", False),
        ("その優しさに心を打たれました。", False),
    ],
)
def test_unsupported_additions(response, safe):
    from cocolon_meaning_experience_engine.diary_attention import unsupported

    assert unsupported(response, {"memo": _MEMO, "memo_action": _ACTION}) is not safe


def test_where_a_turn_is_introduced_matters():
    condition = "もう一度行きたい。でも今回は家でゆっくりしたい。"
    assert reading(_writer(condition, _ACTION)) is None
    assert reading(_writer(condition, _ACTION + _MEMO)).open_contrast
    assert not reading(_writer(_MEMO, condition + _ACTION)).open_contrast
    assert not reading(_writer(_MEMO + "私はどうしたいんだろう。"))


def test_temporal_modifier_belongs_to_its_event_and_only_its_event():
    from cocolon_meaning_experience_engine.diary_attention import unsupported

    current = {"memo": "ひとりで鉢を見ていた。", "memo_action": "昨日の写真を、帰りのバスで見た。"}
    assert unsupported("昨日のバスで見たんですね。", current)
    assert not unsupported("昨日の写真を一人で見たんですね。", current)
    assert not reading(_writer("予約を見直したら思い出した。でも帰りは楽しかった。", _ACTION + _MEMO)).open_contrast


@pytest.mark.parametrize("added", [
    "昨日の写真を見たんですね。", "2回読んだのですね。", "２冊目だったんですね。",
    "『思い出の本』だったんですね。", "繊細な方なんですね。", "気配りのできる素敵な方なんですね。",
])
def test_never_match_part_of_a_count_date_or_invent_a_trait(added):
    from cocolon_meaning_experience_engine.diary_attention import unsupported

    assert unsupported(added, {"memo": "12回も読んだ。一昨日の写真を見て思い出した。"})


def test_attribution_and_hypotheticals_keep_full_context():
    for reflection in ("私だったら困るな。", "遅れたらどうしよう。", "昨日借りて今朝読んだ。"):
        assert not reading(_writer(reflection + _MEMO, _ACTION))
    assert not reading(_writer(_MEMO, _ACTION + "隣で「明日は晴れるよ」と聞こえた。"))
    assert reading(_writer("どうして決めるの？本が嫌なわけじゃない。自分で選びたい。", _ACTION + _MEMO)).correction


@pytest.mark.parametrize("owner,noun,verb", [
    ("叔母", "笑い声", "聞こえ"), ("兄", "足音", "響い"), ("妹", "影", "見え"), ("友人", "歌声", "届い"),
])
def test_do_not_transfer_a_possessive_to_an_unattributed_perception(owner, noun, verb):
    from cocolon_meaning_experience_engine.diary_attention import unbound_perception

    received = f"振り返ると、{owner}の{noun}が{verb}たんですね。"
    current = {"memo_action": f"玄関で{owner}の傘を広げた。", "memo": f"後ろから{noun}が{verb}た。"}
    assert unbound_perception(received, current) == f"振り返ると、{noun}が{verb}たんですね。"
    quote = f"「{received}」と言われたんですね。"
    assert unbound_perception(quote, current) == quote
    for detail in (f"{owner}の{noun}が{verb}た。", f"父の{noun}が{verb}た。", "静かだった。"):
        assert unbound_perception(received, {**current, "memo": detail}) == received


@pytest.mark.parametrize("memo,wrong", [
    ("最後にみんなで送り出せた。", "みんなに送り出されたんですね。"),
    ("後輩の絵を選べてよかった。", "後輩に選ばれてうれしかったんですね。"),
    ("無事に届け先まで運べた。", "届け先まで運ばれたのですね。"),
    ("自分であの子を見送れた。", "見送られたのですね。"),
    ("久しぶりに気楽に過ごせた。", "その瞬間だけは気楽に過ごせたんですね。"),
    ("少し空が明るく見えた。", "午前中に比べて午後だけ明るかったんですね。"),
    ("以前は話題を探した。今はのんびりできる。", "沈黙を恐れず、のんびりできるんですね。"),
    ("弟が「失敗を恐れていた」と話した。", "失敗を恐れていたんですね。"),
    ("並べるのにちょうどいい大きさ。色もかわいい。", "その大きさだと、かわいく見えるんですね。"),
])
def test_new_predicate_not_licensed_by_another_detail(memo, wrong):
    from cocolon_meaning_experience_engine.diary_attention import unsupported

    assert unsupported(wrong, {"memo": memo})


@pytest.mark.parametrize("memo,reply", [
    ("大勢に見送られた。", "大勢に見送られたんですね。"),
    ("みんなで見送れた。", "みんなで見送れたんですね。"),
    ("今日は失敗を恐れずにできた。", "失敗を恐れずにできたんですね。"),
    ("その瞬間だけは忘れていた。", "その瞬間だけは忘れていたんですね。"),
    ("この大きさだと、置きやすい。", "この大きさだと、置きやすいんですね。"),
])
def test_keep_written_distinctions(memo, reply):
    from cocolon_meaning_experience_engine.diary_attention import unsupported

    assert not unsupported(reply, {"memo": memo})
