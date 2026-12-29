"""Telling someone what you need and wondering what it costs them are distinct."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from .observation_setting import _single_setting
from .spoken_words import _PERSON as _KNOWN_PEOPLE, _bound, _person

_PERSON = _KNOWN_PEOPLE + r"|妹|弟"

_JOB = (
    r"(?:(?:資料|書類|報告書|レポート|企画書|原稿|宿題|イベント|会議|発表|引っ越し|引越し|食事|夕飯|明日|今日|週末)の)?"
    r"(?:準備|手伝い|作業|確認|チェック|見直し|修正|作成|片付け|当番|受付|発表|宿題|課題|練習|勉強|"
    r"引っ越し|引越し|荷造り|買い物|洗い物|料理|掃除|家事|育児|子供の迎え|子どもの迎え|お迎え|送り迎え)"
)
_EVENT = re.compile(
    rf"(?:私[はが]、?)?(?P<who>{_PERSON})に"
    rf"(?:(?:(?P<job>{_JOB})を|(?P<ask>手伝ってほしい|助けてほしい|手を貸してほしい)と)"
    r"(?P<verb>頼んだ|頼みました|お願いした|お願いしました)|"
    r"(?P<talk>相談し(?:た|ました))|"
    rf"(?:(?P<done>{_JOB})を)?(?P<help>手伝って|助けて)もら(?:った|いました))"
)
# A bare worry doesn't say what went wrong. A self-directed question
# about the other person also isn't a report of how they felt.
_DOUBTS = {
    "迷惑だった": "迷惑ではなかったか",
    "迷惑じゃなかった": "迷惑じゃなかったか",
    "迷惑をかけた": "迷惑をかけなかったか",
    "迷惑をかけちゃった": "迷惑をかけなかったか",
    "迷惑をかけてない": "迷惑をかけていないか",
    "迷惑をかけていない": "迷惑をかけていないか",
    "負担になった": "負担にならなかったか",
    "負担になってない": "負担になっていないか",
    "負担になっていない": "負担になっていないか",
    "負担をかけてない": "負担をかけていないか",
    "負担をかけていない": "負担をかけていないか",
    "無理させた": "無理をさせなかったか",
    "無理させちゃった": "無理をさせなかったか",
    "無理をさせちゃった": "無理をさせなかったか",
    "無理をさせてない": "無理をさせていないか",
    "無理をさせていない": "無理をさせていないか",
}
_DOUBT = re.compile(
    rf"(?:(?P<who>{_PERSON})に)?(?P<question>{'|'.join(map(re.escape, _DOUBTS))})かな[ぁあ]?"
)
_CARE = re.compile(
    rf"(?:(?:(?P<who>{_PERSON})に)?(?P<focus>負担をかけてい?ないか|負担をかけなかったか|"
    r"負担になってい?ないか|負担にならなかったか|無理をさせてい?ないか|無理をさせなかったか|"
    r"迷惑をかけてい?ないか|迷惑をかけなかったか|迷惑じゃなかったか|迷惑ではなかったか)"
    r"(?:どうか)?が?[、，,]?)?(?P<degree>少し|ちょっと|とても|すごく)?(?P<word>心配|不安)(?:です|だ)?"
)
_CALM = re.compile(
    r"(?P<link>頼めて|お願いできて|相談できて|手伝ってもらえて|助けてもらえて)?[、，,]?"
    r"(?P<degree>少し|ちょっと|とても|すごく)?(?P<word>ほっと|ホッと|安心)(?:した|しました)(?:のも本当(?:です)?)?"
)
_SPLIT = re.compile(
    r"(?:けれども?|けど|(?:[。．.！!]|\n)\s*(?:でも|ただ|だけど|けれども?|けど)?)[、，,]?\s*"
)
_DEGREE = {"weak": "少し", "medium": "", "strong": "とても"}


@dataclass(frozen=True)
class Request:
    actor: str
    job: str
    action: str
    link: str
    calm: str
    focus: str
    worry: str
    worry_first: bool
    doubt: str

    @property
    def who(self):
        return {
            "同僚": "同僚の方",
            "妹": "妹さん",
            "弟": "弟さん",
            "夫": "ご主人",
            "妻": "奥さん",
            "相手": "相手の方",
        }.get(self.actor, _person(self.actor))

    def event(self, setting="", link=False):
        contextual = {
            "仕事": "お仕事で、",
            "趣味": "趣味のことで、",
            "学習": "勉強のことで、",
        }.get(setting, "")
        verb = self.link if link and self.link else self.action
        return contextual + self.who + "に" + self.job + verb


def parts(memo, action):
    memo = memo.strip().rstrip("。．.！!")
    if not action:
        chunks = re.split(r"[。．.！!]\s*|\n+", memo, maxsplit=1)
        if len(chunks) == 2:
            if _EVENT.fullmatch(chunks[0]):
                return chunks[1], chunks[0]
            last = re.split(r"[。．.！!]\s*|\n+", memo)
            if _EVENT.fullmatch(last[-1]):
                return memo[: -len(last[-1])].rstrip().rstrip("。．.！!"), last[-1]
    return memo, action


def _parse(memo, action, current=None):
    event = _EVENT.fullmatch(action)
    halves = _SPLIT.split(memo.removesuffix("けど"))
    if not event or len(halves) != 2:
        return
    calm = _CALM.fullmatch(halves[0])
    worry_first = calm is None
    if worry_first:
        calm = _CALM.fullmatch(halves[1])
    other = halves[0] if worry_first else halves[1]
    worry = _CARE.fullmatch(other) or _DOUBT.fullmatch(other)
    if not calm or not worry or worry["who"] not in (None, event["who"]):
        return
    if event["verb"]:
        action = "頼んだ" if event["verb"].startswith("頼") else "お願いした"
        expected = ("頼めて", "お願いできて")
        job = event["job"] + "を" if event["job"] else event["ask"] + "と"
    elif event["talk"]:
        job, action, expected = "", "相談した", ("相談できて",)
    else:
        action = event["help"] + "もらった"
        expected = (event["help"] + "もらえて",)
        job = event["done"] + "を" if event["done"] else ""
    if calm["link"] and calm["link"] not in expected:
        return
    levels = {}
    if current is not None:
        details = current.get("emotion_details") or []
        if len(details) != 2 or [d.get("type") for d in details] != current.get(
            "emotions"
        ):
            return
        levels = {d.get("type"): _DEGREE.get(d.get("strength")) for d in details}
        if levels.keys() != {"平穏", "不安"} or None in levels.values():
            return
    focus = worry.groupdict().get("focus")
    if question := worry.groupdict().get("question"):
        focus = _DOUBTS[question]
    if not focus and not calm["link"]:
        return
    for mood, clause in (("平穏", calm), ("不安", worry)):
        if "degree" not in clause.groupdict():
            levels.setdefault(mood, "")
            continue
        explicit = {"すごく": "とても", "ちょっと": "少し"}.get(
            clause["degree"], clause["degree"] or ""
        )
        if explicit and levels.get(mood, explicit) != explicit:
            return
        levels.setdefault(mood, explicit)
    return Request(
        event["who"],
        job,
        action,
        calm["link"] or "",
        levels["平穏"] + calm["word"].replace("ホッと", "ほっと") + "した",
        focus or "",
        levels["不安"] + worry.groupdict().get("word", "心配"),
        worry_first,
        other if question and not worry["who"] else "",
    )


def _parts_for(current):
    return parts(
        (current.get("memo") or "").strip(),
        (current.get("memo_action") or "").strip().rstrip("。．."),
    )


def read(current):
    return _parse(*_parts_for(current), current)


def experience(memo, action):
    from .emlis_question import OpenExperience

    memo, action = parts(memo, action)
    if item := _parse(memo, action):
        if not item.focus:
            ask = f"{item.event()}ことについて、何が気になっていますか？"
        elif "負担" in item.focus:
            ask = f"{item.who}の負担が気になったきっかけは、何かありましたか？"
        elif "迷惑" in item.focus:
            ask = f"{item.who}に迷惑をかけたかもしれないと感じたのは、どんなことからですか？"
        else:
            ask = f"{item.who}に無理をさせていないか、気になったきっかけはありますか？"
        return OpenExperience(
            ask,
            item.event() + "んですね。",
            action,
            memo,
            pending=True,
            reflection="mixed_relief",
            task_verb="asking_for_help",
        )


_UNKNOWN = (
    r"(?P<unknown>(?:まだ|今は)?(?:よく)?(?:わか|分か)(?:らない|りません))(?:です)?"
)
# A report about the other person may be an impression. Never change
# 忙しそうだった to 忙しかった, or identify a different person as the helper.
_CUE = re.compile(
    r"(?:(?P<unsure>(?:まだ|今は)?(?:よく)?(?:わか|分か)(?:らない|りません)(?:です)?)"
    r"(?:けれども?|けど|が|[。．.]\s*でも)[、，,]?\s*)?"
    rf"(?:(?P<who>{_PERSON}|その人)(?P<particle>にも|は|の|が|も|に)?)?"
    r"(?P<cue>(?:最近|とても|すごく|少し|いつも|かなり|その日も|その日は)?"
    r"(?:忙し(?:い|かった|そうだ|そうだった|そうにしていた)|疲れていた|疲れている|疲れた様子だった|"
    r"疲れてい?そうだった|急いでいた|困っていた|困ってい?そうだった|残業していた|"
    r"(?:締切|締め切り|試験|テスト|提出期限|発表)が近(?:い|かった)|"
    r"(?:予定|仕事|用事|会議|約束|授業|他の仕事|別の予定)が(?:あった|ある|残っていた|多かった)|"
    r"(?:帰り|帰る時間|帰宅)が遅くなった|時間がなかった|返事が短かった|返事が遅かった))"
    rf"(?:(?:から|ので|ん)?です|から|ので)?|{_UNKNOWN}"
)
_SITUATION = re.compile(
    r"(?P<why>(?:(?:自分|私|一人|ひとり)(?:だけ)?(?:では|だと|で|じゃ)|このままだと)?"
    r"(?:(?:今日中|明日まで|期限|締め切り|締切|時間)に)?"
    r"(?:間に合わなかった|間に合わないと思った|間に合いそうになかった|終わらないと思った|"
    r"終わりそうになかった|難しかった|運べなかった|決められなかった|分からなかった|わからなかった|"
    r"手が足りなかった|時間が足りなかった|残業になった|残業があった|体調が悪かった|疲れていた|"
    r"不安だった|困っていた|余裕がなかった|予定が重なった))"
    rf"(?:(?:から|ので|ん)?です|から|ので)?|{_UNKNOWN}"
)
_WISH = re.compile(
    rf"(?P<wish>(?:今度は|次は|まずは|今日は|これからは)?(?:私が|自分が)?"
    rf"(?:(?P<who>{_PERSON}|相手|その人)の)?"
    r"(?:(?:無理なら|忙しかったら|難しければ|都合が悪ければ|困ったら)[、，,]?)?"
    r"(?:無理をしないでほしい|断ってほしい|相談してほしい|教えてほしい|"
    r"(?:予定|都合|体調|気持ち)を(?:確認し|聞き|聞いてみ|確かめ)たい|"
    r"お礼を(?:言い|伝え|し)たい|感謝を伝えたい|ありがとうと伝えたい|手伝いたい|"
    r"(?:早めに|もう少し早く)?(?:相談し|頼み|お願いし)たい))"
    rf"(?:です)?|{_UNKNOWN}"
)


def rows(scene, answers):
    item = _parse(scene.feeling, scene.subject)
    if not item or not 1 <= len(answers) <= 3:
        return
    result = []
    for pattern, text in zip((_CUE, _SITUATION, _WISH), answers):
        if result and result[-1]["unknown"]:
            return
        match = pattern.fullmatch(text.strip().rstrip("。．.！!"))
        if not match or match.groupdict().get("who") not in (
            None,
            "相手",
            "その人",
            item.actor,
        ):
            return
        if match.groupdict().get("unsure") and not match["who"]:
            return
        result.append(match)
    return result


def qualified_cue(scene, answers, spans):
    """Keep the uncertainty with the named detail even across a full stop."""
    if (
        scene.task_verb != "asking_for_help"
        or len(answers) != 1
        or len(spans) not in (2, 3)
    ):
        return False
    evidence = rows(scene, answers)
    if not evidence or not evidence[0]["unsure"]:
        return False
    detail = evidence[0]
    first = detail["unsure"]
    last = detail.string[detail.start("who") :]
    contents = tuple(s.raw_text for s in spans)
    return contents in (
        (first, "でも", last),
        (first, "でも" + last),
        (first, "でも、" + last),
    )


def prompt(scene, answers):
    if not answers or answers[-1]["unknown"]:
        return
    item = _parse(scene.feeling, scene.subject)
    if len(answers) == 1:
        when = (
            "相談する"
            if item.action == "相談した"
            else (
                item.action.removesuffix("った") + "う"
                if item.action.endswith("もらった")
                else "お願いする"
            )
        )
        return "pending_wish", f"{item.who}に{when}前、ご自身はどんな状況でしたか？"
    if len(answers) == 2:
        return "pending_priority", _wish_prompt(item, answers[0])


def _wish_prompt(item, cue):
    # Refer back to a named circumstance only when its owner is
    # explicit. "I was pressed for time" can't set the helper's schedule.
    who = item.who
    if cue["who"]:
        detail = cue["cue"]
        if detail in (
            "締め切りが近い",
            "締切が近い",
            "試験が近い",
            "テストが近い",
            "提出期限が近い",
        ):
            return (
                f"{who}の{detail}中で、何か伝えたいことや、確かめたいことはありますか？"
            )
        if detail in ("予定があった", "用事があった", "別の予定があった"):
            return f"{detail}{who}に、今、伝えておきたいことはありますか？"
        if detail in ("忙しい", "忙しそうだった"):
            return f"{detail}{who}に、何か確かめたいことや、伝えたいことはありますか？"
        if item.action == "相談した" and detail in (
            "帰りが遅くなった",
            "帰宅が遅くなった",
            "帰る時間が遅くなった",
        ):
            return f"また{who}に相談する機会があれば、時間のことで何か変えたいことはありますか？"
    if item.action.endswith("もらった"):
        verb = item.action.removesuffix("もらった") + "くれた"
        return f"今、{verb}{who}に、伝えたいことや、したいことはありますか？"
    return f"今、{who}に伝えたいことや、確かめたいことはありますか？"


def _earlier(source, item, setting):
    history = source.get("past_user_records") or []
    if not history:
        return ""
    if not setting or len(history) != 1:
        return
    row = history[0]
    if any(
        row.get(k)
        for k in ("answers", "interpretation_corrections", "user_frame_feedback")
    ):
        return
    original = row.get("original") or {}
    if _single_setting(original) != setting:
        return
    memo, act = _parts_for(original)
    if act:
        return
    who = item.who
    if item.job.endswith("を") and item.action in ("頼んだ", "お願いした"):
        decision = item.actor + "に" + item.job
        if memo in (
            decision + "頼むか迷った",
            decision + "お願いするか迷った",
            decision + "頼むか迷っている",
        ):
            return f"前に、{who}に{item.job}頼むか迷っていると話してくれましたね。"
        if memo == item.job + "一人で進めた":
            return f"以前は{item.job}一人で進めたと書いていましたね。"
    if item.action == "相談した" and memo in (
        item.actor + "に相談するか迷った",
        item.actor + "に相談するか迷っている",
    ):
        return f"以前は{who}に相談するか迷っていましたね。"


def _material(source):
    if any(
        source.get(k)
        for k in (
            "prior_answers",
            "interpretation_corrections",
            "user_frame_feedback",
            "watashi_map_reception",
        )
    ):
        return
    current = source.get("current") or {}
    item = read(current)
    if not item:
        return
    answers = source.get("current_answers") or []
    evidence = (
        _bound((*_parts_for(current), "", "", answers), current) if answers else []
    )
    setting = _single_setting(current)
    earlier = _earlier(source, item, setting)
    if evidence is not None and earlier is not None:
        return item, setting, evidence, earlier


def _event(item, setting):
    job = item.job.replace("子どもの迎え", "お子さんのお迎え").replace(
        "子供の迎え", "お子さんのお迎え"
    )
    if job.startswith("イベントの") and setting == "趣味":
        return f"趣味の{job}{item.who}に{item.link or item.action}"
    if (
        job
        and setting == "仕事"
        and job.startswith(("資料", "書類", "報告書", "会議", "企画書"))
    ):
        return f"お仕事で、{item.who}に{job}{item.link or item.action}"
    if item.action == "相談した":
        subject = {
            "仕事": "お仕事",
            "趣味": "趣味",
            "学習": "勉強",
            "健康": "健康",
            "人間関係": "人間関係",
            "恋愛": "恋愛",
        }.get(setting, "")
        return (subject + "のことで" if subject else "") + item.event(link=True)
    if (
        job
        and setting in ("趣味", "学習")
        and job.startswith(("資料", "発表", "イベント", "会議", "受付", "練習", "課題"))
    ):
        return (
            item.event(setting, link=True)
            .replace("勉強のことで、", "勉強で、")
            .replace("趣味のことで、", "趣味で、")
        )
    if job:
        return f"{job}{item.who}に{item.link or item.action}"
    return item.event(setting, link=True)


def _follow(wish, who):
    if not wish:
        return ""
    if wish in ("ありがとうと伝えたい", "お礼を言いたい", "お礼を伝えたい"):
        return f"{who}に「ありがとう」の気持ちが届くといいですね。"
    if wish == "都合を聞きたい":
        return f"{who}の都合を聞けるといいですね。"
    if wish.endswith("ほしい"):
        return f"「{wish}」というお気持ちも、{who}に届きますように。"
    if wish.startswith(("今度は私が", "次は私が")):
        return wish.replace("私が", "ご自身が", 1) + "と思っているんですね。"
    for ending, hope in (
        ("相談したい", "相談できる"),
        ("伝えたい", "伝えられる"),
        ("言いたい", "言える"),
        ("聞きたい", "聞ける"),
        ("確認したい", "確認できる"),
        ("確かめたい", "確かめられる"),
    ):
        if wish.endswith(ending):
            return wish.removesuffix(ending) + hope + "といいですね。"
    return wish + "と思っているんですね。"


def _compose(item, setting, evidence, earlier):
    facts = {k: v for row in evidence for k, v in row.groupdict().items() if v}
    event = _event(item, setting)
    calm = item.calm
    focus = item.focus.replace("てないか", "ていないか")
    concern = (focus + "、" if focus else "") + item.worry
    lead = earlier + ("今回は、" if earlier else "")
    if item.link:
        start = event + "、" + calm
    elif item.action == "相談した":
        start = event + "あと、" + calm
    else:
        start = event + "ときは、" + calm
    if not facts.get("cue"):
        if evidence and evidence[0]["unknown"]:
            return (
                lead
                + start
                + "けれど、"
                + concern
                + "でもあるんですね。今は、きっかけがはっきりしなくても大丈夫です。"
            )
        if item.doubt:
            # Keep the inner question in the writer's own voice; never
            # attribute the words (or a judgement) to the person asked.
            if item.action.endswith("もらった"):
                return f"{lead}{start}んですね。「{item.doubt}」と、{item.who}のことが{item.worry}ですよね。"
            if item.worry_first:
                return (
                    f"{lead}{start}けれど、「{item.doubt}」と{item.worry}な気持ちもあるんですね。"
                )
            return (
                f"{lead}{start}ものの、「{item.doubt}」と{item.worry}でもあるんですね。"
            )
        if item.worry_first:
            if not focus:
                return f"{lead}{item.worry}もあるけれど、{start}んですね。"
            if item.action == "相談した":
                if focus.startswith("負担にな"):
                    return f"{lead}{start}けれど、{item.who}の{concern}なんですね。"
                return f"{lead}{start}けれど、{concern}なんですね。"
            if item.action.endswith("もらった"):
                return f"{lead}{start}んですね。{concern}な気持ちも伝わってきました。"
            return f"{lead}{start}一方で、{concern}なんですね。"
        if not focus:
            return f"{lead}{start}けれど、{item.worry}でもあるんですね。"
        if item.action == "相談した":
            person = item.who + (
                "の"
                if focus.startswith("負担にな")
                else "にとって"
                if focus.startswith(("迷惑じゃ", "迷惑では"))
                else "に"
            )
            if item.worry.startswith("とても"):
                return lead + start + "ものの、" + person + concern + "なんですね。"
            return lead + start + "一方で、" + person + concern + "でもあるんですね。"
        if item.link or item.action.endswith("もらった"):
            return lead + start + "けれど、" + concern + "なんですね。"
        if focus.startswith("迷惑"):
            return lead + start + "けれど、" + concern + "でもあるんですね。"
        if focus.startswith("無理"):
            return lead + start + "んですね。" + concern + "にもなりますよね。"
        return lead + start + "半面、" + concern + "な気持ちもあるんですね。"
    cue = evidence[0]
    particle = cue["particle"] or "が"
    subject = item.who + ("が" if particle == "は" else particle) if cue["who"] else ""
    detail = subject + cue["cue"]
    why = (
        facts.get("why", "")
        .replace("私だけ", "ご自身だけ")
        .replace("私では", "ご自身では")
    )
    if why.startswith(("私で", "私じゃ", "私だと")):
        why = "ご自身" + why[1:]
    if why:
        if item.link:
            for environment in (
                "お仕事で、",
                "勉強で、",
                "趣味で、",
                "お仕事のことで",
                "勉強のことで",
            ):
                if start.startswith(environment):
                    lead += environment.rstrip("、") + "、"
                    start = start.removeprefix(environment)
                    break
        if item.action == "相談した" and not item.link:
            topic, verb = event.split(item.who + "に", 1)
            start = f"{topic}{why}ときに{item.who}に{verb}んですね。{calm}けれど、"
        elif not item.link:
            start = f"{why}ときに、{event}んですね。{calm}けれど、"
        else:
            start = f"{why}ときに、{start}んですね。"
    else:
        start += "んですね。"
    wish = facts.get("wish", "")
    if wish and evidence[-1]["who"] == item.actor:
        wish = wish.replace(item.actor + "の", item.who + "の", 1)
    if cue["unsure"]:
        # A detail after "I don't know" is context, not a confirmed reason.
        if focus:
            other = cue["cue"]
            if other and other.endswith("近い") and cue["particle"] == "も":
                care = f"{item.who}も{other}中で、{concern}ですよね。"
            elif cue["cue"].endswith(("疲れていた", "忙しそうだった")):
                care = f"{detail}ときのことを思うと、{concern}ですよね。"
            else:
                care = f"{detail}んですね。{concern}という気持ちもあるのですね。"
            return lead + start + care + _follow(wish, item.who)
        return (
            lead
            + start
            + f"{detail}んですね。何が気になるのかは、まだ分からないけれど、{item.worry}な気持ちもあるのですね。"
            + _follow(wish, item.who)
        )
    if not focus:
        return (
            lead
            + start
            + f"{detail}ことが、{item.worry}なんですね。"
            + _follow(wish, item.who)
        )
    if item.doubt and cue["who"] and item.link and not why:
        if cue["cue"].endswith("忙しそうだった"):
            return f"{lead}{event}、{calm}けれど、{detail}ので、「{item.doubt}」と{item.worry}にもなりますよね。"
        if cue["cue"].endswith("近かった"):
            return f"{lead}{detail}んですね。{event}、{calm}ものの、「{item.doubt}」と{item.worry}でもあるんですね。"
    if (
        item.worry_first
        and cue["who"]
        and cue["cue"].endswith("忙しそうだった")
        and not why
    ):
        return (
            lead
            + f"{detail}んですね。{event}"
            + ("、" if item.link else "ときは、")
            + f"{calm}けれど、{concern}ですよね。"
        )
    # When the other person has their own deadline, the worry belongs
    # to the writer. Keep its strength without turning it into an outcome.
    if (
        not why
        and not item.link
        and item.action == "相談した"
        and cue["cue"].endswith("近い")
    ):
        return (
            lead
            + detail
            + "んですね。"
            + event
            + "あと、"
            + calm
            + "けれど、"
            + concern
            + "になりますよね。"
        )
    if not why and cue["cue"].endswith("忙しい") and item.link:
        return (
            lead
            + event
            + "、"
            + calm
            + "ものの、"
            + detail
            + "だけに、"
            + concern
            + "なんですね。"
        )
    if (
        not why
        and cue["cue"].endswith("予定があった")
        and focus.startswith("迷惑")
        and not item.link
    ):
        return (
            lead
            + detail
            + "んですね。"
            + event
            + "ときは"
            + calm
            + "けれど、"
            + concern
            + "ですよね。"
        )
    if cue["cue"].endswith("近い"):
        if item.actor == "同僚" and detail.startswith(item.who):
            detail = detail.replace(item.who, "その方", 1)
        care = f"{detail}と、{concern}になりますよね。"
    elif cue["cue"].endswith("忙しい"):
        care = f"{detail}だけに、{concern}ですよね。"
    elif (
        subject.endswith("が")
        and cue["cue"].endswith(("そうだった", "疲れていた"))
        and focus.startswith("無理")
    ):
        if not why and item.link:
            return (
                lead
                + event
                + "、"
                + calm
                + "けれど、"
                + cue["cue"]
                + item.who
                + "に"
                + concern
                + "でもあるんですね。"
            )
        care = f"{cue['cue']}{item.who}に{concern}ですよね。"
    elif cue["cue"].endswith(("そうだった", "疲れていた", "遅くなった")):
        care = f"{detail}ことを思うと、{concern}ですよね。"
    else:
        care = f"{detail}ことを思うと、{concern}になりますよね。"
    return lead + start + care + _follow(wish, item.who)


def messages(source):
    if material := _material(source):
        return [
            {
                "role": "system",
                "content": "Emlisから本人に宛てたお返事です。心配は本人の気持ちです。実際に無理をしたか、相手がどう感じたかは分かりません。下書きの意味と強さを残し、読みやすい敬語に整え、本文だけを返してください。質問・助言・性格の評価は足しません。",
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
            return text.strip().replace("、", "").replace("のですね。", "んですね。")

        if (
            draft
            and plain(body) == plain(draft)
            and not re.search(r"、、|、。|^、", draft)
        ):
            return draft.strip()
        return body


def chart(current, reply, comparison, score):
    if (
        not comparison
        or not read(current)
        or comparison.get("previous_day_id")
        or "先に書" in reply
        or "前日" in reply
    ):
        return
    now = {x["type"]: x["strength"] for x in current["emotion_details"]}
    past = comparison["previous"]
    if (
        comparison["current"] != now
        or not past.keys() <= now.keys()
        or any(x not in score for x in past.values())
    ):
        return
    when = "この日、先に書いてくれたとき" if comparison["same_day"] else "前日"
    changes = []
    for name in ("不安", "平穏"):
        if name in past and past[name] != now[name]:
            stronger = score[now[name]] > score[past[name]]
            if name == "不安":
                changes.append("不安が" + ("強く" if stronger else "弱く"))
            else:
                changes.append(
                    "穏やかな気持ち"
                    + ("は" if changes else "が")
                    + ("強く" if stronger else "弱く")
                )
    if changes:
        return (
            reply
            + "\n\n"
            + when
            + "に比べると、今回は"
            + "、".join(changes)
            + "なっていたんですね。"
        )
