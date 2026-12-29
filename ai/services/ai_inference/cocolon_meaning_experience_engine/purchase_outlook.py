"""The reason to buy, the worry about use and what the person wants to try are separate."""

from __future__ import annotations

import json
import re
from typing import NamedTuple

from .observation_setting import _single_setting

# Match the same pickup wording as the saved map, keeping the part
# and both outcomes intact. Never turn eligibility into a collection.
_PICKUP = (
    r"(?:替え針|交換針|替え糸|替え芯|交換部品|部品|交換レンズ|替え刃|消耗品)が店頭受け?取り?の対象"
)
_BUY = re.compile(
    r"(?:(?P<why>予算内だった|予算に収まった|置く場所があった|必要だった|"
    rf"{_PICKUP}だった)(?:ので|から)、?)?"
    r"(?:私[はが]|僕[はが]|自分で)?(?P<tool>ミシン|刺しゅうミシン|カメラ|デジカメ|一眼レフ|一眼レフカメラ|"
    r"織り機|ピアノ|電子ピアノ|キーボード|ギター|バイオリン|フルート|パソコン|ノートパソコン|"
    r"タブレット|ペンタブレット|マイク|録音機|レコーダー|三脚|プリンター|プロジェクター|望遠鏡|顕微鏡|"
    r"オーブン|自転車|編み機|裁縫道具|スケッチブック|色鉛筆|鉛筆|シャープペン(?:シル)?|画材|絵の具|万年筆)を(?:買った|買いました|購入した|購入しました)"
)
_LEVEL = {"weak": "少し", "medium": "", "strong": "とても"}
_STRINGS_AND_KEYS = {"ピアノ", "電子ピアノ", "キーボード", "ギター", "バイオリン"}
_SEWING = {"ミシン", "刺しゅうミシン", "裁縫道具"}
_DRAWING = {"鉛筆", "色鉛筆", "シャープペン", "シャープペンシル", "スケッチブック", "画材", "絵の具", "ペンタブレット"}
_CRAFT_FOCUS = r"(?:まっすぐ|真っ直ぐ|曲線をきれいに|厚い布を|細かいところまで)(?:縫える|描ける)か"
_AUDIO = {"録音機", "レコーダー", "マイク"}
_CAMERA = {"カメラ", "デジカメ", "一眼レフ", "一眼レフカメラ"}
_CHOICE_TOOLS = _CAMERA | _AUDIO | _STRINGS_AND_KEYS | _SEWING | _DRAWING | {"織り機"}
_SHOOTING = (
    r"(?:暗い(?:場所|ところ|所)|夜|夕方|室内|屋外|逆光|雨の日|曇りの日)(?:で|でも|に|にも)"
    r"(?:うまく|きれいに|ちゃんと|ぶれずに|思ったように)?撮れるか"
)
_FOCUS = (
    rf"(?:{_SHOOTING}|{_CRAFT_FOCUS}|"
    r"(?:(?:きれいに|ちゃんと|うまく|一人で|思ったように)?録音できるか|"
    r"(?:自分で|ちゃんと|一人で|うまく|最後まで|毎日|長く|きちんと|思ったように)?"
    r"(?:使える|使いこなせる|続けられる|撮れる|作れる|弾ける|織れる|描ける|縫える|練習できる|"
    r"設定ができる|使い方が分かる|(?:練習する|使う|作る|撮影する|練習の)?時間が取れる)か))"
)
_STATE = re.compile(
    rf"(?:(?P<focus>{_FOCUS})(?:どうか)?が?)?(?P<amount>少し|ちょっと|とても|すごく)?"
    r"(?P<word>うれしい|嬉しい|楽しみ|心配|不安)(?P<end>もある|もあります|です|だ)?"
)
_SPLIT = re.compile(r"(?:けど|けれども?|[。．.]\s*(?:でも|ただ|けれども?)?)[、，,]?\s*")
_UNKNOWN = (
    r"(?P<unknown>(?:まだ|今は)?(?:よく)?(?:分か|わか)(?:らない|りません))(?:です)?"
)
_CONCERN = re.compile(
    rf"(?P<focus>{_FOCUS})(?:どうか)?(?:が)?(?:心配|不安)?(?:です)?|{_UNKNOWN}"
)
_CAUSE = re.compile(
    rf"(?P<reason>前に失敗した|前にうまくいかなかった|初めて(?:使う)?|練習する時間がない|以前は続かなかった|操作が難しそう)(?:(?:だ)?(?:から|ので|ん)(?:です)?)?|{_UNKNOWN}"
)
_PART = r"[ぁ-んァ-ヶー一-龥々〇0-9０-９]{0,38}"
_HOPE = re.compile(
    r"(?P<project>[ぁ-んァ-ヶー一-龥々〇0-9０-９]{1,32}を)(?P<make>縫(?:いたい|ってみたい)|描(?:きたい|いてみたい))(?:です)?|"
    r"(?P<song>[ぁ-んァ-ヶー一-龥々〇0-9０-９]{1,32}を)弾(?:きたい|いてみたい)(?:です)?|"
    rf"(?P<aim>{_PART}(?:作る|縫う|撮る|弾く|織る|使う|描く|印刷する|録音する|練習する|できる|使える|作れる|弾ける|試す|乗る))(?:こと(?:です)?)?|"
    rf"(?P<reason>{_PART}(?:み|し|作り|織り|撮り|描き|縫い|使い|弾き|続け|乗り)たかった)(?:から|ので)?(?:です)?|{_UNKNOWN}"
)
_STEP = re.compile(
    rf"(?P<step>{_PART}(?:し|作り|読み|聴き|使い|弾き|撮り|描き|織り|縫い|試し|始め|続け|み|乗り)たい|"
    rf"{_PART}(?:試す|練習する|録音してみる|録音する|使ってみる|撮ってみる|弾いてみる|作ってみる|説明書を読む))(?:です)?|{_UNKNOWN}"
)
# Only strip a leading time expression while checking who wants to act.
# Keep it intact in the answer and in the wish returned to the person.
_PACE = re.compile(
    r"^(?:(?:週|一週間|[１1]週間|一?[年月日]|[１1]日)に(?:[一二三四五六七八九十]|[1-9１-９][0-9０-９]?)(?:度|回|日)|"
    r"休日|週末|平日|休みの日|土日|土曜日|日曜日|毎朝|毎晩|朝|夜)は[、,]?"
)
_OTHER = re.compile(
    r"訂正|違う|やっぱり|買い直|返品|返却|購入|取り消|キャンセル|だけど|けれど|なくて|じゃな|と言|らしい|かも|その人|代わりに|(?:私|自分|僕|俺)の代わり|Emlis|あなた|"
    r"が|(?<!家で)(?<!自分で)(?<!今度)(?<!明日)(?<!今回)も(?!の)|(?:さん|ちゃん|くん|先生|友人|上司|友達|家族|子ども|父|母|妹|弟|兄|姉|同僚|彼女?|妻|夫)(?:は|も)|"
    r"(?<!まず)(?<!最初)(?<!今回)(?<!次)(?<!今度)(?<!今)は|たくない|つもり|しない|だったら|ならば"
)


class Purchase(NamedTuple):
    tool: str
    why: str
    joy: str
    worry: str
    focus: str
    first: str


def _craft(tool, focus):
    if tool in _SEWING and focus.endswith("縫えるか"):
        return "縫う"
    if tool in _DRAWING and focus.endswith("描けるか"):
        return "描く"


def _incompatible(tool, focus):
    if re.fullmatch(_SHOOTING, focus):
        return tool not in _CAMERA
    if re.fullmatch(_CRAFT_FOCUS, focus):
        if "厚い布" in focus and tool not in _SEWING:
            return True
        return not _craft(tool, focus)
    return False


def parse(memo, action, current=None):
    bought = _BUY.fullmatch(action)
    if not bought or len(memo) > 90:
        return
    states = {}
    for part in _SPLIT.split(memo):
        m = _STATE.fullmatch(part)
        if not m:
            return
        mood = "喜び" if m["word"] in ("うれしい", "嬉しい", "楽しみ") else "不安"
        if m["focus"] and _incompatible(bought["tool"], m["focus"]):
            return
        if mood in states or (
            mood == "喜び" and (m["focus"] or (m["end"] or "").startswith("も"))
        ):
            return
        states[mood] = m
    if len(states) != 2:
        return
    levels = {}
    if current is not None:
        rows = current.get("emotion_details") or []
        if len(rows) != 2 or [r.get("type") for r in rows] != current.get("emotions"):
            return
        levels = {r.get("type"): _LEVEL.get(r.get("strength")) for r in rows}
        if set(levels) != set(states) or None in levels.values():
            return
    words = {}
    for mood, state in states.items():
        explicit = {"ちょっと": "少し", "すごく": "とても"}.get(
            state["amount"], state["amount"] or ""
        )
        if explicit and explicit != levels.get(mood, explicit):
            return
        words[mood] = levels.get(mood, explicit) + state["word"].replace("嬉", "うれ")
    return Purchase(
        bought["tool"],
        bought["why"] or "",
        words["喜び"],
        words["不安"],
        states["不安"]["focus"] or "",
        next(iter(states)),
    )


def read(current):
    return parse(
        (current.get("memo") or "").strip().rstrip("。．.！!"),
        (current.get("memo_action") or "").strip().rstrip("。．."),
        current,
    )


def experience(memo, action):
    from .emlis_question import OpenExperience

    item = parse(memo, action)
    if not item:
        return
    question = (
        f"{item.focus}どうかが気になったきっかけを、教えていただけますか？"
        if item.focus
        else f"{item.tool}を買って、今どんなことが気がかりですか？"
    )
    return OpenExperience(
        question,
        item.tool + "を買ったんですね。",
        action,
        memo,
        pending=True,
        reflection="mixed_relief",
        task_verb="purchase_outlook",
    )


# A direct answer to "where?" need not repeat "撮ってみる". Resolve
# the ellipsis only for the actual camera question. Keep saved answers
# unchanged and do not attach the hoped-for subject to the trial location.
_TRIAL_PLACE = re.compile(
    r"(?:まずは|最初は)?[、,]?(?P<place>(?:(?:近所|家の近く|近く)の|いつも行く)(?:公園|川沿い|広場)|"
    r"公園|家|自宅|(?:家|自宅)の(?:庭|ベランダ|リビング)|庭|海辺|河原|川沿い|近所|室内|屋外)(?:で|です)?"
)


def _camera_answer(item, rows, phrase):
    if not rows or item.tool not in _CAMERA or not item.joy.endswith("楽しみ"):
        return phrase
    focus = item.focus or rows[0]["focus"]
    if not focus or not focus.endswith("撮れるか"):
        return phrase
    if len(rows) == 1:
        # This is the answer to what the person looks forward to. Keep
        # a past wish, a completed photo and somebody else's reply apart.
        if wish := re.fullmatch(r"([ぁ-んァ-ヶー一-龥々〇0-9０-９]{1,32}を)撮(?:りたい|ってみたい)(?:です)?", phrase):
            return wish[1] + "撮る"
    elif rows[1]["aim"] and rows[1]["aim"].endswith("撮る"):
        if where := _TRIAL_PLACE.fullmatch(phrase):
            return where["place"] + "で撮ってみる"
    return phrase


# Short answers such as "週末に30分ずつ" describe a hoped-for pace,
# not an accomplished practice session, or the reason for buying.
_PRACTICE_SLOT = re.compile(
    r"(?P<time>(?:(?:毎朝|毎晩|毎日|平日|週末|休日|休みの日|朝|夜|土日|土曜日|日曜日|"
    r"仕事のあと|学校のあと|寝る前|一日|[1１]日|週に[1-7１-７一二三四五六七]回)(?:に|は|、)?"
    r"|(?:週末|休日|平日)の(?:朝|夜)に?)"
    r"(?:[1-9１-９][0-9０-９]?分|[1-9１-９一二三四五六七八九]時間(?:半)?|十分|十五分|三十分|少し)"
    r"(?:ずつ|くらい|ぐらい|程度)?)"
    r"(?:です|練習したい(?:です)?|弾きたい(?:です)?)?"
)


def _practice(item, rows):
    if not rows or item.tool not in _STRINGS_AND_KEYS or not item.joy.endswith("楽しみ"):
        return False
    concern = item.focus or rows[0]["focus"] or ""
    return concern in ("練習の時間が取れるか", "練習する時間が取れるか", "練習できるか", "続けられるか")


def _activity(row):
    if row["project"]:
        return row["project"] + ("縫う" if row["make"].startswith("縫") else "描く")
    return row["song"] + "弾く" if row["song"] else row["aim"]


def answers_for(item, answers):
    if not item or not 1 <= len(answers) <= 3:
        return
    result = []
    for pattern, answer in zip(
        (_CAUSE if item.focus else _CONCERN, _HOPE, _STEP), answers
    ):
        if result and result[-1]["unknown"]:
            return
        phrase = answer.strip().rstrip("。．.！!")
        phrase = _camera_answer(item, result, phrase)
        if pattern is _STEP and _practice(item, result) and (_activity(result[1]) or "").endswith("を弾く"):
            if slot := _PRACTICE_SLOT.fullmatch(phrase):
                phrase = slot["time"].replace("、", "") + "練習したい"
        # Only the answer to the second question expresses this hope.
        # A wish is neither a past purchase reason nor a completed recording.
        if (pattern is _HOPE and item.tool in _AUDIO and item.joy.endswith("楽しみ")
                and (item.focus or result[0]["focus"] or "").endswith("録音できるか")):
            if wish := re.fullmatch(r"([ぁ-んァ-ヶー一-龥々〇0-9０-９]{1,32}を)録音し(?:たい|てみたい)(?:です)?", phrase):
                phrase = wish[1] + "録音する"
        pace = _PACE.match(phrase) if pattern is _STEP else None
        if pace:
            phrase = pace[0].rstrip("、,") + phrase[pace.end() :]
        m = pattern.fullmatch(phrase)
        if not m:
            return
        if pattern is _CONCERN and m["focus"] and _incompatible(item.tool, m["focus"]):
            return
        if pattern is _HOPE and m["project"]:
            intent = _craft(item.tool, item.focus or result[0]["focus"] or "")
            if not intent or not item.joy.endswith("楽しみ") or not m["make"].startswith(intent[0]):
                return
        if pattern is _HOPE and m["song"] and not _practice(item, result):
            return
        if pattern in (_HOPE, _STEP) and not m["unknown"]:
            subject = _PACE.sub("", phrase, count=1) if pace else phrase
            if pattern is _STEP and _practice(item, result) and _PRACTICE_SLOT.fullmatch(phrase):
                # Time markers can contain は. Their owner is the writer.
                subject = "練習したい"
            if not subject or _OTHER.search(subject):
                return
        result.append(m)
    return result


def prompt(scene, rows):
    if not rows or len(rows) >= 3 or rows[-1]["unknown"]:
        return
    item = parse(scene.feeling, scene.subject)
    if len(rows) == 1:
        if item.joy.endswith("楽しみ"):
            return "pending_wish", f"{item.tool}で、どんなことをするのが楽しみですか？"
        return (
            "pending_wish",
            f"{item.tool}を買えたことで、特にうれしいのはどんなことですか？",
        )
    focus = item.focus or rows[0]["focus"]
    if item.tool in _CAMERA and focus.endswith("撮れるか") and rows[1]["aim"]:
        if re.match(r"(?:まずは|最初は).+で.+を撮る$", rows[1]["aim"]):
            # The answer already names where the person wants to start.
            return None
        return "pending_priority", "まずはどんな場所で撮ってみたいですか？"
    if rows[1]["project"]:
        if re.search(r"まずは|最初に|最初は|試しに", rows[1]["project"]):
            return None
        goal = rows[1]["project"][:-1]
        if not goal or len(goal) > 24:
            return None
        if item.tool in _SEWING:
            return "pending_priority", f"{goal}を縫う前に、試しておきたいことはありますか？"
        return "pending_priority", f"{goal}を描くとき、まず何を試してみたいですか？"
    if focus.endswith("録音できるか"):
        if item.tool in _AUDIO and rows[1]["aim"] and rows[1]["aim"].endswith("録音する"):
            if re.match(r"(?:まずは|最初は).+で.+を録音する$", rows[1]["aim"]):
                return None
            return "pending_priority", "最初に録音するとき、どんなふうに試してみたいですか？"
        return "pending_priority", "録音するとき、まず試してみたいことはありますか？"
    if _practice(item, rows) and rows[1]["song"]:
        # Only the newly supported wish uses this wording. Old prompts
        # for "弾くことです" must remain answerable on replay.
        if re.search(r"毎朝|毎日|毎晩|毎週|週末|休日|[分時]間?ずつ|週に", rows[1]["song"]):
            return None
        return "pending_priority", f"{item.tool}の練習には、いつ、どのくらいの時間を取りたいですか？"
    if "時間" in focus or "続け" in focus:
        return "pending_priority", "どんなペースで続けていけたらいいと思いますか？"
    if "設定" in focus:
        return "pending_priority", "設定について、まず確かめたいことはありますか？"
    return (
        "pending_priority",
        f"その{item.tool}で、最初に試してみたいことはありますか？",
    )


def _material(source):
    if any(
        source.get(k)
        for k in ("interpretation_corrections", "prior_answers", "user_frame_feedback")
    ):
        return
    current = source.get("current") or {}
    item = read(current)
    if not item:
        return
    answers = source.get("current_answers") or []
    from .spoken_words import _bound

    rows = (
        _bound(
            (
                current["memo"].strip().rstrip("。．.！!"),
                current["memo_action"].strip().rstrip("。．."),
                "",
                "",
                answers,
            ),
            current,
        )
        if answers
        else []
    )
    if rows is None:
        return
    previous = []
    for row in source.get("past_user_records") or ():
        original = row.get("original") or {}
        if (
            any(
                row.get(k)
                for k in (
                    "answers",
                    "interpretation_corrections",
                    "user_frame_feedback",
                )
            )
            or not _single_setting(current)
            or _single_setting(original) != _single_setting(current)
        ):
            return
        old = (original.get("memo") or "").strip().rstrip("。．.")
        action = (original.get("memo_action") or "").strip().rstrip("。．.")
        if action and not re.fullmatch(
            rf"{_PICKUP}(?:だった|ではなかった)ので、私は"
            + re.escape(item.tool)
            + r"を買いま(?:した|せんでした)",
            action,
        ):
            return
        if old:
            seen = re.fullmatch(
                r"(?P<place>教室|体験教室|写真教室|手芸教室|学校|職場|家)で"
                + re.escape(item.tool)
                + r"を(?P<act>使ってみ|試し|借り|使う練習をし)(?:た|ました)",
                old,
            )
            if not seen:
                return
            previous.append(
                seen["place"] + "で" + item.tool + "を" + seen["act"] + "た"
            )
    if len(previous) > 1:
        return
    return item, rows, _single_setting(current), next(iter(previous), "")


def _compose(item, rows, setting, past):
    # A buying condition belongs to the event. A reason in the first
    # answer only explains the worry, and must not modify past history.
    focus = item.focus or (rows[0]["focus"] if rows else "")
    env = {"仕事": "お仕事用に", "学習": "勉強用に", "趣味": "趣味で"}.get(setting, "")
    why = re.sub(r"が店頭受け?取り?の対象だった$", "を店頭で受け取れる", item.why)
    condition = {
        "予算内だった": "予算内で",
        "予算に収まった": "予算に収まったので、",
        "置く場所があった": "置く場所があって、",
    }.get(why, (why + "ので、") if why else "")
    history = "以前、" + past + "と話してくれましたね。今回は、" if past else ""
    event = env + item.tool + "を買った"
    if why in ("予算内だった", "予算に収まった") and env:
        event = (
            {"学習": "勉強に使う", "趣味": "趣味の", "仕事": "お仕事で使う"}[setting]
            + item.tool
            + "を買った"
        )
    opening = history + condition + event
    # _material supplies exactly one earlier trial with the same tool.
    if past and not env and rows and why.endswith("を店頭で受け取れる"):
        opening = "以前は" + past.removesuffix("た") + "て、今回は" + why + "ので買った"
    worry, joy = item.worry, item.joy
    looking = joy.endswith("楽しみ")
    concern = (focus + "どうかは、" if focus else "") + worry
    if not rows or rows[0]["unknown"]:
        if focus:
            if looking:
                return (
                    opening
                    + "んですね。"
                    + concern
                    + "でも、"
                    + joy
                    + "な気持ちもあるのですね。"
                )
            return opening + "のは" + joy + "けれど、" + concern + "なんですね。"
        if item.first == "不安":
            if looking:
                return (
                    opening + "今、" + worry + "もあるけれど、" + joy + "なんですね。"
                )
            return (
                opening
                + "あと、"
                + worry
                + "なところもありながら、"
                + joy
                + "んですね。"
            )
        if looking:
            if why == "置く場所があった":
                return (
                    opening
                    + "今、"
                    + joy
                    + "な気持ちと一緒に、"
                    + worry
                    + "もあるんですね。"
                )
            return (
                opening
                + "んですね。"
                + worry
                + "もあるなかで、"
                + joy
                + "な気持ちを聞けて、Emlisもうれしいです。"
            )
        if why and why != "予算内だった":
            return (
                opening
                + "んですね。"
                + joy
                + "気持ちと"
                + worry
                + "な気持ち、どちらもEmlisに聞かせてくれてありがとうございます。"
            )
        return opening + "のは" + joy + "けれど、" + worry + "もあるんですね。"

    cause = rows[0]["reason"] if item.focus else ""
    reason = rows[1]["reason"] if len(rows) > 1 else ""
    aim = _activity(rows[1]) if len(rows) > 1 else ""
    step = rows[2]["step"] if len(rows) == 3 else ""
    if cause:
        concern = (
            cause
            + ("なので、" if cause.endswith(("初めて", "そう")) else "ので、")
            + concern
        )
    positive = (reason + "だけに、" if reason else aim + "のが" if aim else "") + joy
    # Trying something earlier does not answer whether it can be used
    # alone. Keep the future plan after the choice and the feeling.
    if (past and not env and item.tool in _CHOICE_TOOLS and why.endswith("を店頭で受け取れる")
            and looking and item.first == "喜び" and worry == "少し不安"
            and not cause and focus in ("一人で使えるか", "一人で使いこなせるか", "自分で使えるか")
            and (len(rows) == 1 or (aim and "一緒に" in step and step.endswith(("試す", "試したい"))))):
        if step:
            if step.endswith("試す"):
                follow = step.removesuffix("試す") + "試してみようと思っているんですね。"
            else:
                follow = step + "と思っているんですね。"
        elif item.tool == "織り機":
            follow = "今度はご自身の織り機で、織る時間を楽しめますように。"
        else:
            follow = f"これからご自身の{item.tool}を使う時間も、楽しめるといいですね。"
        trial = past + "ことがありましたね。今回は" + why + "ので、購入を決めたんですね。"
        return (trial + "\n\n" + positive + "な一方で、"
                + focus + "どうかは少し不安なんですね。\n\n" + follow)
    craft = _craft(item.tool, focus)
    if (craft and looking and not cause and item.first == "喜び" and worry == "少し不安"
            and (len(rows) == 1 or (rows[1]["project"] and (not step or step.endswith("たい"))))):
        if step:
            follow = f"「{step}」というお気持ちも伝わってきました。"
            for end, hope in (("試したい", "試せる"), ("描きたい", "描ける"),
                              ("縫いたい", "縫える"), ("練習したい", "練習できる")):
                if step.endswith(end):
                    follow = step.removesuffix(end) + hope + "といいですね。"
                    break
            if craft == "描く" and step.endswith("描いてみたい"):
                start = step.removesuffix("描いてみたい")
                follow = start + "描いてみるとき、思い描いた線が引けるといいですね。"
                if focus == "細かいところまで描けるか":
                    follow = start + "描いてみるとき、細かなところまで思いどおりに描けるといいですね。"
            elif craft == "縫う" and step.endswith("縫ってみたい"):
                follow = step.removesuffix("縫ってみたい") + "縫ってみるとき、思いどおりに仕上がるといいですね。"
                if focus == "厚い布を縫えるか" and item.tool == "ミシン":
                    follow = step.removesuffix("縫ってみたい") + "縫いながら、針の進み具合をつかめるといいですね。"
        elif focus == "厚い布を縫えるか" and craft == "縫う" and item.tool == "ミシン":
            follow = "厚みのあるところも、思いどおりに縫えるといいですね。"
        elif focus == "細かいところまで描けるか" and craft == "描く":
            follow = f"{item.tool}で、細かなところも思いどおりに描けるといいですね。"
        else:
            follow = f"{aim or craft}時間を楽しめますように。"
        return (opening + "んですね。\n\n" + positive + "な一方で、"
                + focus + "という少しの不安もあるのですね。\n\n" + follow)
    if (_practice(item, rows) and item.first == "喜び" and not cause and worry == "少し不安"
            and (len(rows) == 1 or (aim and aim.endswith("を弾く") and step and _PRACTICE_SLOT.fullmatch(step)))):
        if step:
            wish = step.removesuffix("練習したい")
            follow = f"{wish}、{item.tool}を弾く時間が取れるといいですね。"
        else:
            follow = f"{item.tool}を楽しめる時間が見つかりますように。"
        return (opening + "んですね。\n\n" + positive + "な一方で、"
                + focus + "という少しの不安もあるのですね。\n\n" + follow)
    if (
        item.tool in _CAMERA and looking and item.first == "喜び" and not cause
        and re.fullmatch(_SHOOTING, focus) and worry == "少し不安"
        and (len(rows) == 1 or (aim.endswith("撮る") and step.endswith("で撮ってみる")))
    ):
        # A worry about light, a hoped-for subject, and a place to test
        # the camera are distinct. Do not assume the trial happened,
        # or even that the person wants to shoot that subject there.
        body = (opening + "んですね。\n\n" + positive + "な一方で、"
                + focus + "という少しの不安もあるのですね。")
        if step:
            place = step.removeprefix("まずは").removesuffix("撮ってみる")
            return body + "\n\n" + place + "最初にどんな一枚が撮れるか、Emlisも楽しみです。"
        condition = re.match(r"(.+?(?:で|に)も?)", focus)
        light = condition[1] + "、" if condition else ""
        return body + "\n\n" + light + "思い描いた一枚が撮れますように。"
    if (
        looking
        and item.first == "喜び"
        and not cause
        and focus.endswith("録音できるか")
        and worry == "少し不安"
        and (
            len(rows) == 1
            or (
                step.endswith(("録音してみる", "録音する")) and aim.endswith("録音する")
            )
        )
    ):
        if item.tool in _AUDIO:
            body = (opening + "んですね。\n\n" + positive + "な一方で、"
                    + focus + "という少しの不安もあるのですね。")
            if step:
                return body + "\n\n" + step + "とき、どんなふうに聞こえるか、Emlisも楽しみです。"
            return body + "\n\n思い描いている音に近い形で残せますように。"
        trial = step + "とき、" if step else ""
        return (
            opening
            + "んですね。"
            + positive
            + "な気持ちも、"
            + focus
            + "という少しの不安も、Emlisに伝わってきました。"
            + trial
            + "思い描いた音を残せますように。"
        )
    if not looking and not aim and not why:
        body = (
            history
            + (reason + "だけに、" if reason else "")
            + event
            + "のは"
            + joy
            + "けれど、"
            + concern
            + "なんですね。"
        )
    elif item.first == "不安" and aim and not why:
        body = (
            history
            + env
            + "買った"
            + item.tool
            + "で"
            + concern
            + "でも、"
            + positive
            + ("なんですね。" if looking else "んですね。")
        )
    elif not looking and not (reason or aim) and why == "予算内だった":
        body = opening + "のは" + joy + "一方で、" + concern + "なんですね。"
    elif looking and not (reason or aim) and not why:
        body = opening + "今、" + joy + "な一方で、" + concern + "なんですね。"
    elif step and "一人で" in focus and "一緒に" in step and aim and looking:
        if step.endswith("試す"):
            return (
                opening
                + "んですね。"
                + positive
                + "な一方で、"
                + concern
                + "で、"
                + step.removesuffix("試す")
                + "試してみようと思っているんですね。"
            )
        body = (
            opening
            + "んですね。"
            + positive
            + "な一方で、"
            + concern
            + "な気持ちもあるのですね。"
        )
    elif reason and why == "予算内だった":
        body = (
            history
            + reason
            + "だけに、"
            + condition
            + event
            + "のは"
            + joy
            + "けれど、"
            + concern
            + "なんですね。"
        )
    else:
        body = (
            opening
            + "んですね。"
            + positive
            + ("な一方で、" if looking else "けれど、")
            + concern
            + "なんですね。"
        )
    if not step and not rows[-1]["unknown"]:
        if "練習する時間" in focus or "練習の時間" in focus:
            body += item.tool + "の練習に充てられる時間が見つかるといいですね。"
        elif "設定" in focus:
            body += "使い始めるまでの準備が、無事に進みますように。"
        elif "続け" in focus:
            body += "ご自身のペースで" + item.tool + "を楽しめるといいですね。"
        elif focus.endswith("録音できるか"):
            body += "思い描いた音を残せるといいですね。"
        elif focus.endswith("撮れるか"):
            body += "思い描いた一枚が撮れますように。"
        elif "使いこなせる" in focus:
            body += "少しずつでも、思ったように扱えるようになるといいですね。"
        elif "一人で使え" in focus:
            body += "使い方をひとつずつ確かめながら、楽しめるといいですね。"
        elif cause and "使え" in focus:
            body += "今回は思いどおりに使えるといいですね。"

    if step and "設定" in focus and step.endswith("読みたい"):
        return (
            body
            + step.removesuffix("読みたい")
            + "読んで、設定の手順がつかめるといいですね。"
        )
    if step:
        if (
            step.endswith(("録音してみる", "録音する"))
            and focus.endswith("録音できるか")
            and looking
            and aim
            and aim.endswith("録音する")
            and item.first == "喜び"
            and not cause
        ):
            # The first trial is still a plan, distinct from the activity
            # the person looks forward to. Never treat either as completed.
            return (
                opening
                + "んですね。"
                + positive
                + "な一方で、"
                + focus
                + worry
                + "もあるんですね。"
                + step
                + "とき、思い描いた音が残せますように。"
            )
        # Wishes are not achievements, obligations, or recommendations.
        if step.endswith("説明書を読む") and "設定" in focus:
            next_step = step.removesuffix("読む") + "読んでみようと思っているんですね。"
            if looking and aim and not cause and item.first == "喜び":
                return (
                    opening
                    + "んですね。"
                    + positive
                    + "な一方、"
                    + focus
                    + worry
                    + "で、"
                    + next_step
                )
            return body + next_step
        if not step.endswith("たい"):
            return body + step + "と考えているんですね。"
        if step.endswith("練習したい") and "時間" in focus:
            return (
                body
                + step.removesuffix("練習したい")
                + "練習する時間が取れるといいですね。"
            )
        if step.endswith("弾きたい") and "続け" in focus:
            return body + step + "という思い、Emlisも応援しています。"
        for end, hope in (
            ("作りたい", "作れる"),
            ("弾きたい", "弾ける"),
            ("撮りたい", "撮れる"),
            ("試したい", "試せる"),
            ("読みたい", "読める"),
            ("撮影したい", "撮影できる"),
            ("練習したい", "練習できる"),
        ):
            if step.endswith(end):
                return body + step.removesuffix(end) + hope + "といいですね。"
        body += step + "と考えているんですね。"
    return body


def chart(current, reply, comparison, score):
    # Only one varying strength. The previous selection is not a reason
    # for the current feeling. Let the service revalidate both on each read.
    if not read(current) or not comparison or comparison.get("previous_day_id"):
        return
    now = {d["type"]: d["strength"] for d in current["emotion_details"]}
    old = comparison["previous"]
    if (
        comparison["current"] != now
        or not old.keys() <= now.keys()
        or any(v not in score for v in old.values())
    ):
        return
    changed = [m for m in old if now[m] != old[m]]
    if len(changed) != 1:
        return
    label = changed[0]
    when = "ひとつ前の記録" if comparison["same_day"] else "前日の記録"
    feeling = "不安" if label == "不安" else "喜び"
    if score[now[label]] < score[old[label]]:
        line = f"{when}に比べて、今回の{feeling}は小さくなっています。"
    else:
        line = f"{when}に比べて、今回は{feeling}が強くなっています。"
    # Keep the comparison next to the feeling. Leave the closing wish
    # last and keep the original response intact for a withdrawn chart.
    body, separator, follow = reply.rpartition("\n\n")
    if separator and body.endswith(("どちらも伝わってきました。", "少しの不安もあるのですね。", "少しの不安もあるんですね。",
                                      "かどうかは少し不安なんですね。", "かどうかは少し不安なのですね。")):
        return body + line + separator + follow
    return reply + "\n\n" + line


def with_choice_context(current, reply, context):
    """Keep the verified purchase comparison beside the decision it explains."""
    item = read(current or {})
    if not item or item.tool not in _CHOICE_TOOLS or not re.fullmatch(_PICKUP + "だった", item.why):
        return
    paragraphs = reply.split("\n\n")
    if (len(paragraphs) == 3 and "を買わなかったときは" in context
            and item.tool in context and item.tool in paragraphs[0]
            and ("という少しの不安" in paragraphs[1] or "かどうかは少し不安" in paragraphs[1])):
        # Only merge the complete, revalidated pair. In particular, never
        # build a contrast out of a trial record and today's purchase alone.
        part = item.why.split("が", 1)[0]
        contrast = (f"以前、{item.tool}を買わなかったときは、{part}が店頭受け取りの対象外でした。"
                    "前に買ったときも今回も、店頭で受け取れることが決め手の一つだったんですね。")
        trial = re.fullmatch(
            rf"以前は((?:教室|体験教室|写真教室|学校|職場|家)で{re.escape(item.tool)}を(?:試し|使ってみ|借り|使う練習をし))て、?"
            rf"今回は{re.escape(part)}を店頭で受け取れるので買った(?:ん|の)ですね。", paragraphs[0])
        solo = re.fullmatch(
            rf"((?:教室|体験教室|写真教室|手芸教室|学校|職場|家)で{re.escape(item.tool)}を(?:試し|使ってみ|借り|使う練習をし)たことがありましたね。)"
            rf"今回は{re.escape(part)}を店頭で受け取れるので、?購入を決めた(?:ん|の)ですね。", paragraphs[0])
        intro = ""
        if solo and "かどうかは少し不安" in paragraphs[1]:
            intro = solo[1]
        elif trial and "少しの不安もある" in paragraphs[1]:
            intro = f"{trial[1]}たことがありましたね。"
        if intro and context == contrast:
            paragraphs[0] = (
                intro + f"{part}が店頭受け取りの対象外だったときは、{item.tool}を買いませんでした。"
                f"前に買ったときも今回も、{part}を店頭で受け取れることが決め手の一つだったんですね。")
        else:
            paragraphs[0] += context
        return "\n\n".join(paragraphs)


def keeps_choice(original, answers):
    item = read(original)
    if item and item.why and answers:
        rows = answers_for(item, answers)
        return bool(rows and all(not row["unknown"] for row in rows))
    return False


def _reading(text):
    # Allow rhythm and contractions, never a different actor, degree,
    # reason or a model-added judgement of the person.
    return (
        re.sub(r"[、， ]", "", text.strip())
        .replace("嬉し", "うれし")
        .replace("けど", "けれど")
        .replace("のですね。", "んですね。")
        .replace("一方で", "一方")
    )


def receive(source, draft):
    if material := _material(source):
        body = _compose(*material)
        if (
            draft
            and _reading(draft) == _reading(body)
            and (material[1] or draft.count("。") <= 2)
        ):
            return draft.strip()
        return body


def messages(source):
    if material := _material(source):
        _, rows, _, _ = material
        return [
            {
                "role": "system",
                "content": "Emlisがご本人に話しかける日本語の下書きです。静かな敬語のまま、読点の位置や「んですね」「のですね」だけを読みやすく整えてください。"
                "そのままで自然なところは変えません。気持ちの強さ、誰が何をしたか、これからの希望をそのまま保ちます。"
                "お祝い、推測、助言、評価、見出しや説明は足しません。返事の本文だけを出力します。"
                + ("" if rows else "二文以内です。"),
            },
            {
                "role": "user",
                "content": json.dumps(
                    {"下書き": _compose(*material)}, ensure_ascii=False
                ),
            },
        ]
