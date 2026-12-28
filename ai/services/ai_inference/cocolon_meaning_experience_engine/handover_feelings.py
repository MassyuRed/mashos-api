"""A handover can bring relief without settling a different concern."""

from __future__ import annotations

import json
import re
from typing import NamedTuple

from .observation_setting import _single_setting
from .spoken_words import _PERSON, _person, _bound

_ITEM = r"(?:会議の|発表の|卒業|研修の|授業の|応募|提出|申請|明日の|来週の)?(?:企画書|報告書|見積書|資料|書類|原稿|申請書|作品|写真|動画|手紙|メール|メッセージ|連絡|返事|返信|感想|論文|レポート|作文|宿題|課題|答案|願書|履歴書|エントリーシート)"
_EVENT = re.compile(
    rf"(?:私[はが]、?)?(?:({_PERSON})に)?({_ITEM})を(?:({_PERSON})に)?"
    r"(送った|送りました|提出した|提出しました|送信した|送信しました|郵送した|郵送しました|渡した|渡しました|出した|出しました)"
)
_CALM = re.compile(
    r"(?P<degree>少し|ちょっと|すごく|とても)?(?P<verb>ほっと|ホッと|安心)(?:した|しました|しています|している|してる)"
)
_DOUBT = (
    r"(?:(?:ちゃんと|きちんと|無事に|うまく)?(?:伝わった|伝わる|届いた|届く|送れた|提出できた|読んでもらえる)か|"
    r"(?:日付|金額|数字|合計|宛先|書き方|引用の書き方|提出先|送付先|内容|計算|時間|敬語|言葉遣い|説明)が(?:合っている|合ってる|伝わった|足りた|正しい)か|"
    r"(?:誤字|間違い|ミス|書き忘れ|記入漏れ|抜け|漏れ|不備)が(?:残っていない|なかった|ない)か|"
    r"(?:言い方|口調|言葉遣い)が(?:きつくなかった|冷たくなかった|失礼じゃなかった)か|"
    r"(?:失礼じゃなかった|傷つけていない|責めているように聞こえなかった|間に合う|どう思われる|どう受け取られる)か)"
)
_WORRY = re.compile(
    rf"(?P<still>まだ)?(?:(?P<focus>{_DOUBT})(?:どうか)?が?、?)?(?P<degree>少し|ちょっと|すごく|とても)?(?P<word>心配|不安)(?:です|もある|もあります|だ)?"
)
_SPLIT = re.compile(
    r"(?:けど|けれども?|[。．.]\s*(?:でも|けど|ただ|けれども?)?)[、，,]?\s*"
)
_LEVEL = {"weak": "少し", "medium": "", "strong": "とても"}
_UNKNOWN = (
    r"(?P<unknown>(?:まだ|今は)?(?:よく)?(?:分か|わか)(?:らない|りません))(?:です)?"
)
_FOCUS = re.compile(
    rf"(?P<focus>{_DOUBT})(?:どうか)?が?(?:心配|不安|気にな(?:る|ります))?(?:です)?|{_UNKNOWN}"
)
_MEANING = re.compile(
    rf"(?P<what>断った理由|お礼|感謝の気持ち|ありがとうの気持ち|謝りたい気持ち|こちらの気持ち|都合がつかないこと|参加できないこと|お願いしたいこと|変更した日付|集合場所|締め切り|修正した箇所|伝えたかったこと)(?:です)?|{_UNKNOWN}"
)
_REASON = re.compile(
    r"(?P<reason>(?:(?:締め切り|締切|提出期限|期限|約束の時間)に)?間に合った|"
    r"(?:やっと|ようやく|無事に|なんとか|何とか|今日中に|期限内に|最後まで|一人で|自分で)?(?:出せた|提出できた|送れた|渡せた|言えた|書けた|終わった|終えられた|仕上げられた|伝えられた)|"
    r"(?:何度も|何回も)(?:書き直した|やり直した|見直した|確認した)|(?:ずっと|長い間)気になっていた|"
    rf"(?:気持ち|お礼|理由|言いたいこと)を(?:書けた|言えた|伝えられた))(?:(?:から|ので|ん)?です|から|ので)?|{_UNKNOWN}"
)
_STEP = re.compile(
    rf"(?P<step>(?:(?:この後|今は|今度は|次は|今日中に|明日|明日の朝に?|週明けに?|あした|あとで|今夜|まずは?|後で)、?)?"
    rf"(?:(?:{_PERSON})に)?(?:(?:提出先|送付先|引用の仕方|日付|宛先|金額|数字|配達状況|追跡番号|内容|書き方|元の資料|原稿|控え|誤字|返事|返信|連絡|結果)を)?"
    r"(?:直接話し|聞き|確認し|見直し|読み返し|待ち|少し休み|休み|確かめ|もう一度確認し|元の資料と照らし合わせ|原本と見比べ|電話し|連絡し)たい)(?:です)?"
    rf"|{_UNKNOWN}"
)
_DONE = {
    "送った": "送った",
    "送りました": "送った",
    "提出した": "提出した",
    "提出しました": "提出した",
    "郵送した": "郵送した",
    "郵送しました": "郵送した",
    "送信した": "送信した",
    "送信しました": "送信した",
    "渡した": "渡した",
    "渡しました": "渡した",
    "出した": "出した",
    "出しました": "出した",
}


class Handover(NamedTuple):
    who: str
    what: str
    verb: str
    calm: str
    worry: str
    focus: str
    calm_first: bool
    still: bool

    def event(self):
        return (self.who + "に" if self.who else "") + self.what + "を" + self.verb


def parse(memo, action, current=None):
    event = _EVENT.fullmatch(action)
    if not event or (event[1] and event[3]):
        return
    moods = _SPLIT.split(memo)
    if len(moods) != 2:
        return
    first = bool(_CALM.fullmatch(moods[0]))
    calm = _CALM.fullmatch(moods[0 if first else 1])
    worry = _WORRY.fullmatch(moods[1 if first else 0])
    if not calm or not worry:
        return
    levels = {}
    if current is not None:
        details = current.get("emotion_details") or []
        if len(details) != 2 or [d["type"] for d in details] != current.get("emotions"):
            return
        levels = {d["type"]: _LEVEL.get(d.get("strength")) for d in details}
        if set(levels) != {"平穏", "不安"} or None in levels.values():
            return
    for label, word in (("平穏", calm), ("不安", worry)):
        marker = {"ちょっと": "少し", "すごく": "とても"}.get(
            word["degree"], word["degree"] or ""
        )
        if marker and marker != levels.get(label, marker):
            return
        levels.setdefault(label, marker)
    person = event[1] or event[3]
    return Handover(
        _person(person) if person else "",
        event[2],
        _DONE[event[4]],
        levels["平穏"] + calm["verb"].replace("ホッと", "ほっと") + "した",
        levels["不安"] + worry["word"],
        worry["focus"] or "",
        first,
        bool(worry["still"]),
    )


def fields(current):
    return (
        (current.get("memo") or "").strip().rstrip("。．.！!"),
        (current.get("memo_action") or "").strip().rstrip("。．."),
    )


def read(current):
    return parse(*fields(current), current)


def _meaning(item):
    return "伝わ" in item.focus


def experience(memo, action):
    from .emlis_question import OpenExperience

    item = parse(memo, action)
    if not item:
        return
    if _meaning(item):
        ask = f"{item.who + 'に' if item.who else ''}{item.verb}{item.what}で、特に伝えたかったのはどんなことですか？"
    elif item.focus:
        ask = f"{item.event()}とき、何に{('安心' if '安心' in item.calm else 'ほっと')}しましたか？"
    else:
        ask = f"{item.event()}あと、どんなことが気になっていますか？"
    return OpenExperience(
        ask,
        item.event() + "んですね。",
        action,
        memo,
        pending=True,
        reflection="mixed_relief",
        task_verb="handover",
    )


def answers_for(item, answers):
    if not item:
        return
    patterns = (
        (_MEANING, _REASON, _STEP)
        if _meaning(item)
        else ((_REASON, _STEP) if item.focus else (_FOCUS, _REASON, _STEP))
    )
    if not 1 <= len(answers) <= len(patterns):
        return
    found = []
    for pattern, text in zip(patterns, answers):
        if found and found[-1]["unknown"]:
            return
        match = pattern.fullmatch(text.strip().rstrip("。．.！!"))
        if not match:
            return
        found.append(match)
    return found


def prompt(scene, rows):
    if not rows or rows[-1]["unknown"]:
        return
    item = parse(scene.feeling, scene.subject)
    if rows[-1].re in (_MEANING, _FOCUS):
        return (
            "pending_wish",
            f"{item.event()}とき、何に{('安心' if '安心' in item.calm else 'ほっと')}しましたか？",
        )
    if rows[-1].re is _REASON:
        focus = item.focus or rows[0]["focus"]
        if "届" in focus:
            return (
                "pending_priority",
                f"{item.what}が届くかどうか、何か確かめたいことはありますか？",
            )
        if "数字" in focus or "金額" in focus:
            return (
                "pending_priority",
                f"その{focus.split('が')[0]}について、このあと確かめたいことはありますか？",
            )
        if "伝わ" in focus or "言い方" in focus:
            return (
                "pending_priority",
                f"{item.who + 'との' if item.who else ''}やりとりで、このあとどうしたいと思っていますか？",
            )
        return (
            "pending_priority",
            f"{item.what}のことで、このあと何かしておきたいことはありますか？",
        )


def _earlier(source, item, setting):
    records = source.get("past_user_records") or []
    if not records:
        return ""
    if not setting or len(records) != 1:
        return
    row = records[0]
    if any(
        row.get(k)
        for k in ("answers", "interpretation_corrections", "user_frame_feedback")
    ):
        return
    original = row.get("original") or {}
    if _single_setting(original) != setting:
        return
    memo, action = fields(original)
    if not action:
        action, memo = memo, ""
    if memo:
        return
    if m := re.fullmatch(
        re.escape(item.what)
        + r"を(書き直し|見直し|読み返し|修正し|準備し|書き始め|まとめ)(?:た|ました)",
        action,
    ):
        return f"前に{item.what}を{m[1]}たと話してくれましたね。"
    if m := re.fullmatch(
        re.escape(item.what)
        + r"の(締め切り|提出期限|日付|金額|数字|提出先)を確認し(?:た|ました)",
        action,
    ):
        return f"以前、{item.what}の{m[1]}を確認したと書いてくれましたね。"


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
    rows = _bound((*fields(current), "", "", answers), current) if answers else []
    if rows is None:
        return
    setting = _single_setting(current)
    earlier = _earlier(source, item, setting)
    if earlier is None:
        return
    return (
        item,
        {k: v for row in rows for k, v in row.groupdict().items() if v},
        setting,
        earlier,
    )


def _subject(item, setting):
    subject = item.what
    if not item.who and item.what in (
        "原稿",
        "作品",
        "資料",
        "課題",
        "レポート",
        "企画書",
        "書類",
        "写真",
        "動画",
        "作文",
        "論文",
    ):
        subject = {"仕事": "お仕事の", "趣味": "趣味の", "学習": "勉強の"}.get(
            setting, ""
        ) + subject
    return subject


def _wish(step):
    if not step:
        return ""
    if step.endswith("待ちたい"):
        return step + "と思っているんですね。"
    if step.endswith("休みたい"):
        return step.removesuffix("休みたい") + "ひと息つけるといいですね。"
    for end, hope in (
        ("直接話したい", "直接お話しできる"),
        ("確認したい", "確認できる"),
        ("照らし合わせたい", "照らし合わせて確認できる"),
        ("見比べたい", "見比べられる"),
        ("聞きたい", "聞ける"),
        ("見直したい", "見直せる"),
    ):
        if step.endswith(end):
            return step.removesuffix(end) + hope + "といいですね。"
    return step + "と考えているんですね。"


def _compose(item, answers, setting, earlier):
    subject = _subject(item, setting)
    to = item.who + "に" if item.who else ""
    event = to + subject + "を" + item.verb
    topic = to + item.verb + subject
    focus = answers.get("focus") or item.focus
    reason = answers.get("reason")
    step = answers.get("step")
    what = answers.get("what")
    if what:
        focus = what + "が" + (focus if not focus.startswith("説明が") else focus[3:])
    worry = ("まだ" if item.still else "") + item.worry
    concern = (focus + "どうかは、" if focus else "") + worry
    lead = earlier
    calm = item.calm
    # In the absence of a reason, acknowledge the two concurrent
    # feelings without telling the person which brought about the other.
    if not reason:
        if what:
            return (
                lead
                + event
                + "あと、"
                + calm
                + "けれど、"
                + concern
                + "なんですね。"
                + item.who
                + ("に" if item.who else "")
                + "伝えたかったことが届くといいですね。"
            )
        if focus:
            if focus.endswith("届くか"):
                return (
                    lead
                    + event
                    + "あと、"
                    + calm
                    + "一方で、"
                    + concern
                    + "なんですね。無事に届きますように。"
                )
            if "書き方" in focus or "提出先" in focus:
                return (
                    lead
                    + event
                    + "ときは"
                    + calm
                    + "けれど、"
                    + concern
                    + "なんですね。"
                    + (
                        "どこに提出したか、確かめられるといいですね。"
                        if "提出先" in focus
                        else "気になっている書き方を確認できるといいですね。"
                    )
                )
            if "誤字" in focus or "数字" in focus or "金額" in focus:
                tail = (
                    "気になる箇所を読み返せるといいですね。"
                    if "誤字" in focus
                    else "気になっている"
                    + focus.split("が")[0]
                    + "を確かめられるといいですね。"
                )
                return (
                    lead
                    + event
                    + "あと、"
                    + calm
                    + "一方で、"
                    + concern
                    + "なんですね。"
                    + tail
                )
            if "言い方" in focus:
                return (
                    lead
                    + event
                    + "ときは"
                    + calm
                    + "けれど、"
                    + concern
                    + "なんですね。"
                )
            return (
                lead + event + "あと、" + calm + "ものの、" + concern + "なんですね。"
            )
        if item.still:
            return lead + event + "あと、" + calm + "けれど、" + worry + "なんですね。"
        if item.worry.startswith("とても"):
            return (
                lead
                + event
                + "ことで"
                + calm
                + "けれど、同時に"
                + worry
                + "なんですね。"
            )
        if item.calm_first:
            return (
                lead + event + "あと、" + calm + "一方で、" + worry + "もあるんですね。"
            )
        return lead + event + "今、" + worry + "もありながら、" + calm + "んですね。"

    if reason.endswith("間に合った"):
        body = (
            topic
            + "は"
            + reason[:-1]
            + "て、"
            + calm
            + "一方で、"
            + concern
            + "なんですね。"
        )
        if "提出先" in focus and step == "提出先を確認したい":
            return lead + body + "どこに提出したか、確認できるといいですね。"
    elif reason.startswith(("何度も", "何回も")):
        body = (
            reason
            + "だけに、"
            + event
            + "ときは"
            + calm
            + "けれど、"
            + concern
            + "なんですね。"
        )
    elif what:
        if step and step.endswith("待ちたい"):
            body = event + "ときは、" + reason + "ことで" + calm + "んですね。"
            return (
                lead
                + body
                + focus
                + "どうか"
                + worry
                + "で、"
                + step
                + "と思っているんですね。"
            )
        body = (
            event
            + "あと、"
            + reason
            + "ことで"
            + calm
            + "一方で、"
            + concern
            + "なんですね。"
        )
    elif not item.calm_first:
        body = (
            topic
            + "に"
            + concern
            + "だけれど、"
            + reason
            + "ことには"
            + calm
            + "んですね。"
            if focus.startswith(("誤字", "間違い", "ミス", "記入漏れ", "抜け", "不備"))
            else event
            + "あと、"
            + concern
            + "な一方で、"
            + reason
            + "ことには"
            + calm
            + "んですね。"
        )
    elif reason.endswith(("出せた", "送れた", "提出できた", "渡せた")):
        body = (
            to
            + subject
            + "を"
            + reason[:-1]
            + "て"
            + calm
            + "一方で、"
            + concern
            + "なんですね。"
        )
        matching = {
            "渡した": "渡せた",
            "送った": "送れた",
            "出した": "出せた",
            "提出した": "提出できた",
        }.get(item.verb)
        if not matching or not reason.endswith(matching):
            body = (
                event
                + "んですね。"
                + reason[:-1]
                + "て"
                + calm
                + "一方で、"
                + concern
                + "なんですね。"
            )
    else:
        body = (
            event
            + "ときは、"
            + reason
            + "ことに"
            + calm
            + "けれど、"
            + concern
            + "なんですね。"
        )
    return lead + body + _wish(step)


def messages(source):
    if material := _material(source):
        return [
            {
                "role": "system",
                "content": "Emlisから本人への短い返事です。下書きの事実と気持ちの強さをすべて保ち、読点だけを自然に整えて本文を返してください。届いたか、何を思ったかなど、本人にもまだ分からないことを決めつけません。励ましや助言、評価、質問は足しません。",
            },
            {
                "role": "user",
                "content": json.dumps(
                    {"下書き": _compose(*material)}, ensure_ascii=False
                ),
            },
        ]


def receive(source, draft):
    if material := _material(source):
        body = _compose(*material)

        def plain(text):
            return re.sub(r"[ 、，]", "", text.strip()).replace(
                "のですね。", "んですね。"
            )

        if (
            draft
            and plain(draft) == plain(body)
            and not re.search(r"、、|、。|^、", draft)
        ):
            return draft.strip()
        return body


def chart(current, reply, comparison, score):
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
    delta = [k for k in old if now[k] != old[k]]
    if not delta:
        return
    when = "この日のひとつ前の記録" if comparison["same_day"] else "前日の記録"
    changes = []
    for k in delta:
        name = "不安" if k == "不安" else "穏やかな気持ち"
        changes.append(
            name + "は" + ("強く" if score[now[k]] > score[old[k]] else "弱く")
        )
    line = when + "と比べると、今回の" + "、".join(changes) + "なっていたんですね。"
    return reply + "\n\n" + line
