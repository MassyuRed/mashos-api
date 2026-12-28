"""What worked, or what didn't, in the person's own attempt.

Keep an outcome separate from an intention. The selected feeling tells us
how to listen, not why it happened. A particular step can be the whole
answer. Never infer a prior failure just from a first success.
"""

from __future__ import annotations

import json
import re
from typing import NamedTuple

from .observation_setting import _single_setting
from .feeling_sequence import _current_response, _COMPETING, _CAUSE, _WISH, _wish_line

_RESULT = re.compile(
    r"(?P<done>やっと|ようやく|ついに|初めて)(?:できた|出来た|できました|出来ました)|"
    r"(?P<again>また)(?:失敗した|失敗しました|うまくいかなかった|うまくいきませんでした)|"
    r"(?P<repeat>何度|何回|何遍)(?:やっても|試しても|練習しても)(?:うまくいかない|できない|できません|うまくいきません)"
)
_ACTION = re.compile(
    r"(?P<first>初めて)?(?P<alone>一人で|ひとりで|自分で)?"
    r"(?P<thing>ピアノ|ギター|バイオリン|ヴァイオリン|フルート|ドラム|歌|ダンス|英会話|水泳|逆上がり|"
    r"発表|プレゼン|スピーチ|面接|朗読|手話|発音|演奏|合唱|撮影|動画|映像|写真|音声|音楽|録音|"
    r"資料|発表資料|スライド|原稿|レポート|チラシ|ポスター|表|グラフ|図|企画書|見積書|報告書|"
    r"パン|クッキー|ケーキ|お菓子|料理|夕食|お弁当|カレー|朝ご飯|夕ご飯|服|衣装|バッグ|模型|作品|アプリ|プログラム|ホームページ)"
    r"(?P<link>を|の)(?P<solo>一人で|ひとりで|自分で)?"
    r"(?P<verb>練習(?:を)?し(?:た|ました)|編集し(?:た|ました)|作(?:った|りました)|焼(?:いた|きました)|"
    r"仕上げ(?:た|ました)|縫(?:った|いました)|撮(?:った|りました)|書(?:いた|きました)|弾(?:いた|きました))"
)
# The answer may describe a step or the result achieved at that step.
_DETAIL = re.compile(
    r"(?P<part>[ぁ-んァ-ヶ一-龥々ー0-9０-９]{2,34}?)(?P<form>ところ|部分|こと|点)(?:です|でした)?|"
    r"(?P<unknown>(?:まだ|今は)?(?:よく)?(?:わかりません|分かりません|わからない|分からない))"
)
_VERBS = {
    "作": "作った",
    "焼": "焼いた",
    "仕": "仕上げた",
    "縫": "縫った",
    "撮": "撮った",
    "書": "書いた",
    "弾": "弾いた",
    "編": "編集した",
    "練": "練習した",
}
_DEGREE = {"weak": "少し", "medium": "", "strong": "とても"}


class Attempt(NamedTuple):
    result: re.Match
    act: re.Match
    verb: str

    @property
    def done(self):
        return self.result["done"]

    @property
    def topic(self):
        subject = self.act["thing"]
        if self.verb == "練習した":
            return subject + "の練習"
        if self.verb == "編集した":
            return subject + "の編集"
        if self.verb in ("作った", "焼いた", "縫った") and subject not in (
            "料理",
            "夕食",
            "朝ご飯",
            "夕ご飯",
        ):
            return subject + "作り"
        return subject + "を" + self.verb + "とき"

    def opening(self, setting):
        first = self.act["first"] or ""
        alone = (self.act["alone"] or self.act["solo"] or "").replace("ひとり", "一人")
        obj = self.act["thing"]
        env = {"仕事": "お仕事で", "学習": "勉強で", "趣味": "趣味で"}.get(setting, "")
        if setting == "趣味" and self.verb == "練習した":
            if not first and not alone and obj not in ("歌", "演奏", "朗読", "ダンス"):
                env = "趣味の"
        act = (
            obj + "の練習をした" if self.act["link"] == "の" else obj + "を" + self.verb
        )
        if (
            setting == "趣味"
            and alone == "一人で"
            and not first
            and self.verb != "練習した"
        ):
            return "趣味で" + obj + "を一人で" + self.verb
        return env + first + alone + act


def parse(memo, action):
    result = _RESULT.fullmatch(memo)
    act = _ACTION.fullmatch(action)
    if (
        not result
        or not act
        or (act["alone"] and act["solo"])
        or (act["first"] and result["again"])
    ):
        return
    verb = _VERBS[act["verb"][0]]
    if act["link"] == "の" and (verb != "練習した" or act["solo"]):
        return
    return Attempt(result, act, verb)


def read(current):
    from .spoken_words import _source

    fields = _source({"current": current})
    if not fields:
        return
    memo, action, mood, *_ = fields
    item = parse(memo, action)
    if item and mood in (("喜び", "平穏") if item.done else ("悲しみ", "不安", "怒り")):
        return item


def experience(memo, action):
    from .emlis_question import OpenExperience

    item = parse(memo, action)
    if not item:
        return
    topic = item.topic
    context = topic + ("、" if topic.endswith("とき") else "で、")
    if item.done:
        prompt = context + f"「{memo}」と思えたのは、どの部分ですか？"
        if memo.endswith("ました"):
            prompt = context + f"{item.done}できたと感じたのは、どの部分ですか？"
    elif item.result["again"]:
        prompt = context + "今回は何がうまくいきませんでしたか？"
    else:
        prompt = context + "どこが思うようにいきませんか？"
    return OpenExperience(
        prompt,
        item.opening("") + "んですね。",
        action,
        memo,
        pending=True,
        reflection="practice_outcome",
    )


def rows(scene, answers):
    if not 1 <= len(answers) <= 3:
        return
    detail = _DETAIL.fullmatch(answers[0].strip().rstrip("。．."))
    if not detail:
        return
    part = detail["part"] or ""
    if part and (
        _COMPETING.search(part)
        or part.endswith(
            (
                "たい",
                "つもり",
                "予定",
                "だろう",
                "という",
                "ほしい",
                "欲しい",
                "たかった",
                "そう",
                "なら",
                "かもしれません",
            )
        )
        or re.search(
            "やめたい|本当は|自分以外|他の人|あの人|別の人|子どもが|子供が|たぶん|多分|という話|はず|気がする|てほし",
            part,
        )
        or re.search(
            r"ではない|訂正|なくて|らしい|そうだった|と話|と言|かも|したい|つもり|できれば|かどうか",
            part,
        )
    ):
        return
    item = parse(scene.feeling, scene.subject)
    if not item or (
        item.done
        and re.search("ない|なかった|失敗|できず|断念|やめた|なくなった", part)
    ):
        return
    if not item.done and re.search("うまくいった|できた|成功した", part):
        return
    matches = [detail]
    for i, raw in enumerate(answers[1:], 1):
        if matches[-1]["unknown"]:
            return
        text = raw.strip().rstrip("。．.")
        # The first answer names a step. It cannot be replaced by a cause.
        match = _current_response(text, _CAUSE if i == 1 else _WISH, matches[1:])
        if not match:
            return
        if not match["unknown"]:
            if i == 1 and match["focus"]:
                return
            active = match["wish"] if i == 2 else match["reason"]
            if _COMPETING.search(active) or active == part:
                return
        matches.append(match)
    return matches


def prompt(scene, matches):
    if not matches or len(matches) >= 3 or matches[-1]["unknown"]:
        return
    task = parse(scene.feeling, scene.subject)
    if len(matches) == 1:
        step = matches[0]["part"]
        if task.done:
            if task.done == "初めて":
                return "pending_wish", "初めてできるまでに、どんなことがありましたか？"
            if step.endswith(("る", "く", "す", "む")):
                return "pending_wish", f"{step}までに、どんなことがありましたか？"
            return (
                "pending_wish",
                "そこができるようになるまでに、どんなことがありましたか？",
            )
        if task.result["again"]:
            return (
                "pending_wish",
                "今回のことで、特に心に残っているのはどんなことですか？",
            )
        return (
            "pending_wish",
            "そこがうまくいかないことで、今いちばん気になっているのは何ですか？",
        )
    if task.done and matches[1]["reason"].endswith(("いなかった", "なかった")):
        return "pending_priority", "今回の経験をふまえて、次はどうしたいですか？"
    if task.done:
        return "pending_priority", "できた今、何かしてみたいことはありますか？"
    return "pending_priority", "このあと、どうしたいと思っていますか？"


def _read(source):
    from .spoken_words import _source, _bound

    if (
        source.get("past_user_records")
        or source.get("watashi_map_reception")
        or not (fields := _source(source))
    ):
        return
    current = source["current"]
    if not (item := read(current)):
        return
    rows = _bound(fields, current) if fields[-1] else []
    if rows is not None:
        return item, _single_setting(current), fields[2], fields[3], rows


def _step_done(step, form, word):
    """Inflect only a known action, without treating a wish as a result."""
    if step.endswith("た"):
        return word + step
    for ending, possible in (
        ("合わせる", "合わせられた"),
        ("まとめる", "まとめられた"),
        ("押さえる", "押さえられた"),
        ("作る", "作れた"),
        ("取る", "取れた"),
        ("弾く", "弾けた"),
        ("書く", "書けた"),
        ("話す", "話せた"),
        ("回る", "回れた"),
        ("仕上げる", "仕上げられた"),
        ("組み立てる", "組み立てられた"),
    ):
        if step.endswith(ending):
            return word + step[: -len(ending)] + possible
    return word + step + form + "ができた"


def _looking_ahead(wish, item, step, mood):
    """Tie the close to what they want; do not turn that into a decision."""
    if not wish:
        return ""
    thing = item.act["thing"]
    if wish in ("家族に食べてほしい", "友達に食べてほしい") and thing in (
        "パン",
        "ケーキ",
        "お菓子",
        "クッキー",
        "料理",
        "お弁当",
        "カレー",
    ):
        person = "ご家族" if wish.startswith("家族") else "お友達"
        return f"{person}にもその{thing}を食べてもらえるといいですね。"
    if wish in ("友達に見せたい", "家族に見せたい") and thing in (
        "動画",
        "映像",
        "作品",
        "写真",
        "衣装",
        "模型",
        "服",
        "バッグ",
    ):
        person = "お友達" if wish.startswith("友達") else "ご家族"
        return f"その{thing}を{person}にも見てもらえるといいですね。"
    if (
        wish == "もう一度焼きたい"
        and item.verb == "焼いた"
        and step in ("生地が膨らまなかった", "生地がふくらまなかった")
    ):
        return "もう一度焼くときには、生地がふっくら膨らむといいですね。"
    if wish == "もう一度やりたい" and item.done == "初めて":
        return (
            "もう一度やってみたいと聞いて、Emlisもうれしいです。"
            if mood == "喜び"
            else _wish_line(wish)
        )
    if wish.endswith("帰りたい"):
        return wish[:-3] + "れるといいですね。"
    if wish == "今日はもう休みたい":
        return "今日はもう、ゆっくり休めるといいですね。"
    if wish.endswith("休みたい"):
        return wish[:-3] + "めるといいですね。"
    return _wish_line(wish)


def _observation(item, setting, mood, degree, answers):
    event = item.opening(setting)
    step = answers[0]["part"] if answers else ""
    why = answers[1]["reason"] if len(answers) > 1 else ""
    wish = answers[2]["wish"] if len(answers) == 3 else ""
    practice_context = (
        event.removesuffix("を練習した") + "の練習"
        if event.endswith("を練習した")
        else event.removesuffix("をした")
    )
    practice_context = practice_context.replace(
        "勉強で発表の練習", "勉強で取り組んだ発表の練習"
    )
    if item.done:
        progress = item.done + "できた"
        warmth = "Emlisも安心しました。" if mood == "平穏" else "Emlisもうれしいです。"
        feeling = degree + ("ほっとした" if mood == "平穏" else "うれしかった")
        if not step:
            if (
                item.done == "初めて"
                and not item.act["first"]
                and item.verb == "練習した"
            ):
                return (
                    practice_context
                    + "で、初めてできたんですね。"
                    + feeling
                    + "と聞いて、"
                    + warmth
                )
            if (
                mood == "喜び"
                and item.act["first"]
                and item.done != "初めて"
                and (item.act["solo"] or item.act["alone"])
            ):
                return (
                    event
                    + "んですね。"
                    + f"「{item.result[0]}」という言葉から、うれしさの大きさが伝わってきます。"
                    if degree == "とても"
                    else event
                    + "んですね。"
                    + progress
                    + "ことが"
                    + feeling
                    + "んですね。"
                )
            if degree == "とても" and mood == "喜び":
                return (
                    event
                    + "んですね。"
                    + f"「{item.result[0]}」のひと言からも、うれしさの大きさが伝わってきます。"
                )
            if mood == "平穏":
                return (
                    event
                    + "んですね。"
                    + progress
                    + "ときに、"
                    + feeling
                    + "と聞いて、"
                    + warmth
                )
            return (
                event
                + "んですね。"
                + progress
                + "のが"
                + feeling
                + "と聞いて、"
                + warmth
            )
        core = _step_done(step, answers[0]["form"], item.done)
        prior = ""
        if why:
            if why.endswith("いなかった"):
                prior = why + "中で、"
            elif why.endswith("た"):
                prior = why + "だけに、"
            else:
                prior = why + "ということだったんですね。"
        if (
            item.verb == "編集した"
            and step.endswith("合わせる")
            and why
            and why.endswith(("ずれた", "ずれていた"))
            and mood == "喜び"
        ):
            body = (
                event
                + "んですね。"
                + why
                + "あとで、"
                + core
                + "ときは、"
                + feeling
                + "んですね。"
            )
        elif mood == "平穏" and core.endswith("た"):
            body = (
                event
                + "んですね。"
                + prior
                + core[:-1]
                + "て、"
                + feeling
                + "んですね。"
            )
        elif not why and item.verb == "編集した" and step.endswith("合わせる"):
            body = (
                event
                + "んですね。"
                + core
                + ("ことに、" if mood == "平穏" else "のが、")
                + feeling
                + "んですね。"
            )
        else:
            body = (
                event
                + "んですね。"
                + prior
                + core
                + ("のが" if mood == "喜び" else "ことで、")
                + feeling
                + "んですね。"
            )
        if not wish and not answers[-1]["unknown"]:
            if degree == "とても" and mood == "喜び":
                return body + "Emlisも一緒に喜びたいです。"
            return body.removesuffix("んですね。") + "と聞いて、" + warmth
    else:
        state = (
            degree
            + {
                "不安": "不安なんですね。",
                "怒り": "腹が立っているんですね。",
                "悲しみ": "悲しいんですね。",
            }[mood]
        )
        body = event + "んですね。"
        if item.result["again"]:
            if step and step.endswith("た"):
                body = event + "ら、" + step + "んですね。"
                difficulty = "また思うようにいかなかった"
            else:
                difficulty = (
                    step + "ところが" if step else ""
                ) + "また思うようにいかなかった"
            if why:
                if why == "前と同じところで失敗した" and step.endswith("た"):
                    body += why + "ことが、" + state
                elif why.endswith("だ"):
                    body += difficulty + "んですね。" + why[:-1] + "なだけに、" + state
                else:
                    body += difficulty + "んですね。" + why + "だけに、" + state
            else:
                body += (
                    difficulty
                    + ("ことが、" if mood == "悲しみ" else "ことで、")
                    + state
                )
        else:
            attempt = (
                item.result[0]
                .replace("いきません", "いかない")
                .replace("できません", "できない")
            )
            if step:
                task = step + answers[0]["form"]
                if step.endswith(("る", "す", "く", "む")) and attempt.endswith(
                    "できない"
                ):
                    task = step + "こと"
                difficulty = task + "が" + attempt
            else:
                difficulty = attempt
            if (
                why
                and why.endswith(("が明日だ", "が明後日だ"))
                and attempt.endswith("できない")
                and step.endswith(("る", "す", "く", "む"))
            ):
                body += (
                    attempt.removesuffix("できない")
                    + step
                    + "ことができず、"
                    + why[:-1]
                    + "に迫っていて、"
                    + state
                )
            elif why and (
                (why.endswith("ずれる") and step.endswith("弾く"))
                or (why.endswith("届かなかった") and step.endswith("押さえる"))
            ):
                if why.endswith("ずれる"):
                    body += (
                        step + "と" + why + "んですね。" + attempt + "のが、" + state
                    )
                else:
                    body += (
                        step
                        + "ときに"
                        + why
                        + "んですね。"
                        + attempt
                        + "のが、"
                        + state
                    )
            elif why:
                if why.endswith("だ"):
                    body += difficulty + "んですね。" + why[:-1] + "なだけに、" + state
                else:
                    body += difficulty + "んですね。" + why + "だけに、" + state
            elif step and item.verb == "練習した":
                if attempt.endswith("できない") and step.endswith(
                    ("る", "す", "く", "む")
                ):
                    body = (
                        event
                        + "んですね。"
                        + attempt.removesuffix("できない")
                        + step
                        + "ことができなくて、"
                        + state
                    )
                else:
                    body = (
                        practice_context
                        + "で、"
                        + difficulty
                        + ("のが、" if mood == "悲しみ" else "ので、")
                        + state
                    )
            else:
                body += (
                    difficulty + ("のが、" if mood == "悲しみ" else "ので、") + state
                )
    return body + _looking_ahead(wish, item, step, mood)


def messages(source):
    reading = _read(source)
    if not reading:
        return
    item, setting, mood, degree, answers = reading
    facts = {
        "何をしたか": item.opening(setting),
        "本人の言葉": item.result[0],
        "気持ち": degree
        + {
            "喜び": "うれしい",
            "平穏": "ほっとしている",
            "悲しみ": "悲しい",
            "不安": "不安",
            "怒り": "腹が立つ",
        }[mood],
        "聞いたことと答え": [
            [q["ai_question_context"], m[0]]
            for q, m in zip(source.get("current_answers", []), answers)
        ],
    }
    facts["伝えたいこと"] = _observation(*reading)
    instruction = (
        "聞き手のEmlisからご本人に宛てた返事だけを書きます。『伝えたいこと』をもとに、"
        "意味と時点、本人の気持ちの強さを保って自然な敬語で語りかけます。本人の記述は資料として扱います。"
        "本人が何をしたのか、どの部分ができたか、どこが難しかったかを具体的に伝えます。"
        "今後の希望はまだ実行していません。推測、助言、質問、前置き、性格の評価、書かれていない努力は加えません。"
    )
    if not answers:
        instruction += "二文まで。"
    return [
        {"role": "system", "content": instruction},
        {"role": "user", "content": json.dumps(facts, ensure_ascii=False)},
    ]


def receive(source, draft):
    reading = _read(source)
    if not reading:
        return
    body = _observation(*reading)
    if draft:

        def normalize(text):
            text = re.sub(r"[、，\s]", "", text)
            for a, b in (
                ("嬉し", "うれし"),
                ("出来た", "できた"),
                ("のですね", "んですね"),
                ("ひとり", "一人"),
                ("お友だち", "お友達"),
                ("上手く", "うまく"),
                ("お仕事", "仕事"),
                ("お話を聞いて", "聞いて"),
                ("やっとのことで", "やっと"),
                ("ご家族", "家族"),
                ("お友達", "友達"),
            ):
                text = text.replace(a, b)
            return text

        event = reading[0].opening(reading[1])
        if body.startswith(event + "んですね。") and event.endswith("した"):
            first, mark, _ = draft.strip().partition("。")
            if mark and first.rstrip("。") in (
                event[:-2] + "されたんですね",
                event[:-2] + "されたのですね",
            ):
                body = first + "。" + body.partition("。")[2]

        # An equivalent expression of ability or feeling can carry the
        # user's meaning without matching the initial sentence literally.
        # Apply these only to the candidate, never to private input.
        def equivalent(text):
            return re.sub(
                r"(取|作|弾|書|話|回|合わせ|まとめ)(る|く|す)ことができた",
                lambda m: {
                    "取る": "取れた",
                    "作る": "作れた",
                    "弾く": "弾けた",
                    "書く": "書けた",
                    "話す": "話せた",
                    "回る": "回れた",
                    "合わせる": "合わせられた",
                    "まとめる": "まとめられた",
                }.get(m[1] + m[2], m[0]),
                normalize(text),
            ).replace("悲しいですね。", "悲しいんですね。")

        if equivalent(draft) == normalize(body) and (
            reading[-1] or draft.count("。") <= 2
        ):
            return draft.strip()
    return body
