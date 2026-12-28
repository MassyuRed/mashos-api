"""Keep the reason for each action and the object of each request separate."""

from __future__ import annotations

import re

from .observation_setting import _single_setting

_DOCUMENT = re.compile(
    r"(?P<who>同僚|後輩|先輩|上司|部長|先生|友人|友達)から"
    r"(?P<item>会議|展示|発表|研修|講座|説明会|勉強会|発表会|イベント|打ち合わせ|プレゼン|採用|販売|広報|授業)"
    r"の(?P<material>資料|原稿|スライド|台本|配布物|チラシ)の(?P<task>確認|見直し|チェック)を頼まれ(?:た|ました)"
)
_NOTICED = re.compile(
    r"(?:今回は|今度は)?[、，]?(?P<point>(?:写真|図|見出し|項目|説明|ページ|文章|画像|資料|スライド)の"
    r"(?:並び順|順番|位置|大きさ|配置|見やすさ|読みやすさ|数|内容|長さ)|誤字|脱字|日付|集合時間|開始時刻)"
    r"が気にな(?:った|りました)"
)
_EVENT = re.compile(
    r"(?:私は|僕は)?(?P<when>今週は|今月は|今日は|今回は|この前は|前回は)?[、，]?"
    r"(?P<reason>(?:別の)?(?:仕事|予定|用事|会議|当番|練習|授業|出張|約束|試験|家族の予定)が入った|"
    r"(?:締め?切り?|予定|仕事|用事|日程|授業|練習|試験|会議|出張|旅行|約束|家族の予定)"
    r"(?:と(?:別の)?(?:仕事|予定|用事|当番|練習|会議|授業|試験|出張|約束|家族の予定))?が重なった|"
    r"時間が(?:取れた|なかった|取れなかった)|予定が空いた)"
    r"(?:ので|から)[、，]?(?:私は|僕は)?(?P<task>当番|係|幹事|司会|誘い|手伝い|シフトの交代|発表|進行役)を"
    r"(?P<action>断った|断りました|引き受けた|引き受けました)"
)


def _original_memos(source, writer):
    if any(
        source.get(k)
        for k in (
            "current_answers",
            "prior_answers",
            "interpretation_corrections",
            "watashi_map_reception",
            "user_frame_feedback",
        )
    ):
        return
    previous = source.get("past_user_records") or []
    records = writer.get("records") or []
    if (
        len(previous) != 1
        or any(
            previous[0].get(k)
            for k in ("answers", "interpretation_corrections", "user_frame_feedback")
        )
        or [r.get("scope") for r in records] != ["CURRENT_INPUT", "PAST_RECORD"]
    ):
        return
    current, earlier = source.get("current") or {}, previous[0].get("original") or {}
    if not _single_setting(current) or _single_setting(current) != _single_setting(
        earlier
    ):
        return
    # The earlier mood is not the explanation of either decision. A different
    # or more specific emotional selection remains with the full reading.
    for row, record in zip((current, earlier), records):
        if (
            row.get("emotions") != ["平穏"]
            or row.get("emotion_details") != [{"type": "平穏", "strength": "medium"}]
            or (row.get("memo_action") or "").strip()
        ):
            return
        active = record.get("active_fields") or []
        if (
            len(active) != 1
            or active[0].get("source_role") != "ORIGINAL_INPUT"
            or active[0].get("field_path") != "memo"
            or active[0].get("text") != row.get("memo")
        ):
            return
    return current["memo"].strip().rstrip("。．."), earlier["memo"].strip().rstrip(
        "。．."
    )


def receive(source, writer):
    pair = _original_memos(source, writer)
    if not pair:
        return
    current, earlier = pair
    request, _, note = current.partition("。")
    now, before = _DOCUMENT.fullmatch(request), _DOCUMENT.fullmatch(earlier)
    point = _NOTICED.fullmatch(note.strip())
    if (
        now
        and before
        and point
        and now["item"] != before["item"]
        and all(now[key] == before[key] for key in ("who", "task", "material"))
    ):
        who = {"友達": "お友達", "友人": "ご友人", "先生": "先生"}.get(
            now["who"], now["who"] + "の方"
        )
        return (
            f"{who}から{now['task']}を頼まれたのは、前は{before['item']}の{now['material']}で、"
            f"今回は{now['item']}の{now['material']}だったんですね。"
            f"穏やかな気持ちの中で、{point['point']}が気になったんですね。"
        )
    now, before = _EVENT.fullmatch(current), _EVENT.fullmatch(earlier)
    if (
        not now
        or not before
        or now["task"] != before["task"]
        or now["when"] in ("前回は", "この前は")
        or now["reason"] == before["reason"]
        or before["when"] not in (None, "前回は", "この前は")
    ):
        return

    def action(m):
        return "断った" if m["action"].startswith("断") else "引き受けた"

    if action(now) != action(before):
        return
    what = now["task"] + "を" + action(now)
    return (
        f"前に{what}のは、{before['reason']}からでしたね。"
        f"{now['when'] or '今回は'}{now['reason'][:-1]}て、{what}んですね。"
        "今回も、穏やかな気持ちだったんですね。"
    )
