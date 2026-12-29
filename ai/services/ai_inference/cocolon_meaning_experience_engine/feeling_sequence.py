"""Read two expressly timed reactions in event order, not selection order.

Ask about the later reaction first. A cause belongs only to the moment
that was asked about. Neither the event nor the other feeling is a cause
by default. A separate, unasked question must never supply an answer.
"""

from __future__ import annotations

import json
import re
from typing import NamedTuple

from .observation_setting import _single_setting

# Bound the whole name, not an arbitrary prefix. A name of a person,
# a quoted statement or a plan must never become our writer's action.
_SESSION = (
    r"(?:(?:英会話|英語|中国語|韓国語|日本語|数学|理科|歴史|プログラミング|簿記|デザイン|"
    r"写真|料理|お菓子作り|パン作り|陶芸|絵画|書道|手芸|編み物|ダンス|ヨガ|水泳|テニス|"
    r"音楽|歌|合唱|合奏|ピアノ|ギター|バイオリン|ヴァイオリン|ウクレレ)の"
    r"(?:体験会|体験授業|体験レッスン|体験教室|教室|レッスン|授業|練習会|練習|勉強会|発表会|講習会|講座|研修|セミナー)|"
    r"(?:チーム|部署|部活|サークル|委員会|プロジェクト)の(?:会議|打ち合わせ|ミーティング|練習会|発表会)|"
    r"(?:新人|新入社員|社内|防災|防犯|接客|救命|安全|リーダー)研修|個人面談|三者面談|進路面談)"
)
# Only first-person markers, and only where the next predicate names
# the participant. Don't strip a topic from a quote or an event ending.
_SELF = r"(?:私|僕|わたし|ぼく)[はが][、，,]?"
_EVENT = re.compile(
    rf"(?P<end>{_SESSION}|(?:初めての|最後の|今日の|今学期の|今年の|今週の)?"
    r"(?:面談|面接|試験|テスト|発表会|発表|演奏会|コンサート|プレゼン|実習|研修|練習|部活|試合|大会|合宿|"
    r"授業|講義|レッスン|練習会|ゼミ|セミナー|講座|講習会|読書会|勉強会|交流会|説明会|体験会|懇親会|送別会|歓迎会|同窓会|食事会|卒業式|入学式|展示会|展覧会|公演|文化祭|学園祭|イベント|会議|打ち合わせ|プロジェクト))"
    r"が終わ(?:った|りました)|"
    rf"(?:{_SELF})?(?P<outing>{_SESSION}|会議|打ち合わせ|練習会|レッスン|ゼミ|セミナー|授業|講義|読書会|講座|講習会|勉強会|交流会|説明会|体験会|懇親会|同窓会|歓迎会|送別会|食事会|演奏会|発表会|研修|大会|イベント)"
    r"に参加し(?:た|ました)|"
    r"(?P<since>久しぶりに|初めて)?(?P<met>友達|友人|同僚|先生|先輩|後輩|家族|仲間|同級生)(?:と|に)会(?:った|いました)|"
    r"(?P<role>リーダー|班長|部長|進行役|代表|司会|発表|幹事|当番|新しい仕事)を任され(?:た|ました)|"
    r"(?P<start>(?:新しい|初めての)?(?:仕事|アルバイト|バイト|習い事|レッスン|勉強|練習|生活|活動))を始め(?:た|ました)|"
    r"(?P<do>(?:(?:友達|友人|同僚|先輩|後輩|家族|仲間|みんな)と)?(?:初めて)?(?:一人で|二人で|一緒に)?"
    r"(?:演奏|発表|参加|合唱|出演|登壇|出勤|食事を|買い物を|練習を|旅行を|話を))し(?:た|ました)"
)
_SPLIT = re.compile(
    r"(?:(?:んだ|のだ)?(?:けれども?|けど)|のに|[。．.！!]\s*(?:でも|けれども?|けど|ただ|その後)?)[、，,]?\s*"
)
_FIRST = re.compile(
    r"(?P<time>始まる前は|始まるまでは|行く前は|行くまでは|会う前は|会うまでは|参加する前は|参加するまでは|"
    r"前半は|その場では|その場で|そのときは|その時は|あのときは|当時は|最初は|初めは|はじめは|最初のうちは)"
    r"[、，]?(?P<state>.+)"
)
_LATER = re.compile(
    r"(?P<time>終わったら|終わってみたら|終わってから|終わって|始まったら|始まってみたら|"
    r"行ってみたら|会ってみたら|会ったら|参加してみたら|実際に会ったら|実際に行ってみたら|"
    r"今は|いまは|途中から|途中で|後半は|後半から|終盤は|終盤から|最後は|終わる頃には|終わるころには|そのあと|その後|帰りには|帰り道で|帰り道に|帰り道は|帰りの電車で|帰ってからは|帰ってから|帰宅してから|"
    r"家に帰ってから|家に着いたら|家に帰ると|一人になってから|翌日になって|あとから|後から)"
    r"[、，]?(?P<state>.+)"
)
_FEEL = re.compile(
    r"(?P<degree>少し|ちょっと|とても|すごく|かなり)?"
    r"(?P<term>腹が立|いらいら|イライラ|うれし|嬉し|楽しみ|楽し|さびし|さみし|寂し|悲し|不安|心配|緊張|ほっと|安心)"
    r"(?P<end>った|つ|ちました|っていた|ってた|っていました|ってる|っている|っています|かった|くなった|くなりました|い|だった|でした|になった|になりました|だ|した|しました|していた|してた|していました|している|してる|しています)?(?:です)?"
)
_KIND = {
    "腹が立": "怒り",
    "イライラ": "怒り",
    "うれし": "喜び",
    "嬉し": "喜び",
    "楽し": "喜び",
    "楽しみ": "喜び",
    "悲し": "悲しみ",
    "寂し": "悲しみ",
    "さみし": "悲しみ",
    "さびし": "悲しみ",
    "不安": "不安",
    "心配": "不安",
    "緊張": "不安",
    "ほっと": "平穏",
    "安心": "平穏",
}
_LEVEL = {"weak": "少し", "medium": "", "strong": "とても"}
_SPOKEN = {
    "ちました": "った",
    "ってた": "っていた",
    "っていました": "っていた",
    "ってる": "っている",
    "っています": "っている",
    "くなりました": "くなった",
    "になりました": "になった",
    "しました": "した",
    "でした": "だった",
    "しています": "している",
    "してる": "している",
    "してた": "していた",
    "していました": "していた",
    "だ": "",
}
_WHEN = {
    "その時は": "そのときは",
    "初めは": "最初は",
    "はじめは": "最初は",
    "いまは": "今は",
    "その後": "そのあと",
    "帰り道で": "帰り道で",
}
_TERMS = {"いらいら": "イライラ", "嬉し": "うれし", "さびし": "寂し", "さみし": "寂し"}


class Moment(NamedTuple):
    time: str
    stem: str
    ending: str
    level: str

    @property
    def mood(self):
        return _KIND[self.stem]

    @property
    def wording(self):
        return self.level + self.stem + self.ending

    def question(self):
        past = self.ending.endswith("た")
        if self.stem == "腹が立":
            return (
                self.time
                + "、どんなことに腹が立"
                + ("ちましたか？" if past else "っていますか？")
            )
        if self.stem in ("ほっと", "安心", "緊張", "イライラ"):
            return (
                self.time
                + "、どんなことに"
                + self.stem
                + ("しましたか？" if past else "していますか？")
            )
        if self.stem == "楽しみ":
            return (
                self.time
                + "、何を楽しみにしてい"
                + ("ましたか？" if past else "ますか？")
            )
        if self.stem in ("心配", "不安"):
            return self.time + "、何が気がかり" + ("でしたか？" if past else "ですか？")
        if self.ending == "くなった":
            if self.mood == "悲しみ":
                return self.time + "、どんなことに" + self.stem + "さを感じましたか？"
            return (
                self.time + "、どんなことがきっかけで" + self.stem + "くなりましたか？"
            )
        return (
            self.time
            + "、どんなことが"
            + self.stem
            + ("かったですか？" if past else "いですか？")
        )


def _moment(part, selected):
    if not part or not (feel := _FEEL.fullmatch(part["state"])):
        return
    stem = _TERMS.get(feel["term"], feel["term"])
    end = _SPOKEN.get(feel["end"], feel["end"] or "")
    if end not in (
        ("った", "っていた", "っている", "つ")
        if stem == "腹が立"
        else ("した", "していた", "している")
        if stem in ("緊張", "ほっと", "安心", "イライラ")
        else ("だった", "になった", "")
        if stem in ("心配", "不安", "楽しみ")
        else ("かった", "くなった", "い")
    ):
        return
    amount = {"ちょっと": "少し", "すごく": "とても", "かなり": "とても"}.get(
        feel["degree"], feel["degree"] or ""
    )
    actual = selected.get(_KIND[stem], amount)
    if amount and amount != actual:
        return
    return Moment(_WHEN.get(part["time"], part["time"]), stem, end, actual)


def _event(match, category):
    session = match["end"] or match["outing"]
    if session and re.fullmatch(_SESSION, session):
        if match["outing"]:
            setting = {"仕事": "お仕事で", "趣味": "趣味で"}.get(category, "")
            if category == "学習" and session.endswith(
                ("体験会", "発表会", "練習会", "研修")
            ):
                setting = "勉強の一環で"
            return setting + session + "に参加した"
        setting = {"仕事": "お仕事の", "趣味": "趣味の"}.get(category, "")
        if category == "仕事" and session.startswith(
            ("チームの", "部署の", "プロジェクトの")
        ):
            setting = "お仕事での"
        return setting + session + "が終わった"
    if match["end"]:
        title = match["end"]
        if title in (
            "発表",
            "発表会",
            "練習",
            "練習会",
            "レッスン",
            "セミナー",
            "説明会",
            "体験会",
            "合宿",
            "研修",
            "面談",
            "会議",
            "打ち合わせ",
            "送別会",
            "プロジェクト",
        ):
            title = {
                "仕事": "お仕事での",
                "趣味": "趣味の",
                "学習": "勉強の場での",
            }.get(category, "") + title
        return title + "が終わった"
    if match["outing"]:
        topic = match["outing"]
        env = {"仕事": "お仕事での", "趣味": "趣味の"}.get(category, "")
        if category == "学習" and topic not in (
            "勉強会",
            "講座",
            "講習会",
            "授業",
            "講義",
            "ゼミ",
        ):
            env = "勉強の場での"
        if topic in ("同窓会", "食事会") or (
            topic in ("歓迎会", "送別会") and category != "仕事"
        ):
            env = ""
        return env + topic + "に参加した"
    if match["met"]:
        from .spoken_words import _person

        return (match["since"] or "") + _person(match["met"]) + "に会った"
    if match["role"]:
        setting = {
            "仕事": "お仕事で",
            "趣味": "趣味の活動で",
            "学習": "勉強の場で",
        }.get(category, "")
        return (
            (setting if "仕事" not in match["role"] else "")
            + match["role"]
            + "を任された"
        )
    if match["start"]:
        return match["start"] + "を始めた"
    act = match["do"]
    if act.startswith(("友人と", "友達と")):
        act = ("ご" if act.startswith("友人") else "お") + act
    return act + "した"


class Sequence(NamedTuple):
    event: str
    early: Moment
    late: Moment


def _parts(memo, action):
    # An inline event must be a complete boundary sentence. Keep both
    # reactions in written order for source checks and answer replay.
    if not action:
        whole = memo.rstrip("。．.！!")
        parts = re.split(r"[。．.！!]\s*|\n+", whole, maxsplit=1)
        if len(parts) == 2:
            if _EVENT.fullmatch(parts[0]):
                return parts[1], parts[0]
            tail = re.fullmatch(r"(.+)[。．.！!]\s*([^。．.！!\n]+)", whole, re.S)
            if (
                tail
                and (event := _EVENT.fullmatch(tail[2]))
                and (event["end"] or event["outing"])
            ):
                return tail[1], tail[2]
    return memo, action


def _retrospective(clauses, levels, memo, event):
    """Only absolute times can reverse the written order of a contrast."""
    if not (event["end"] or event["outing"]):
        return
    link = memo[len(clauses[0]) : len(memo) - len(clauses[1])]
    if re.search("その後|そのあと", link):
        return
    early = _moment(_FIRST.fullmatch(clauses[1]), levels)
    late = _moment(_LATER.fullmatch(clauses[0]), levels)
    if not early or not late or not late.ending.endswith("た"):
        return
    if early.time == "前半は" and late.time.startswith(
        ("後半", "終盤", "最後", "終わる")
    ):
        return early, late
    if early.time == "最初は" and late.time.startswith(
        (
            "途中",
            "後半",
            "終盤",
            "最後",
            "終わる",
            "帰り道",
            "帰ってから",
            "帰宅してから",
        )
    ):
        return early, late


# The change can be anchored by an action rather than "前半" and "後半".
# Keep an unmarked initial concern unmarked. "緊張したけど話し始めたら…"
# doesn't say whether they were tense at home or already in the room.
_LISTENING = re.compile(
    r"(?P<time>(?:説明を聞いて(?:いる|いた|る|た)(?:うちは|ときは|時は|間は))?)[、，]?(?P<state>.+)"
)
_TRIED = re.compile(
    r"(?P<time>(?:実際に)?(?:やってみ|試してみ|(?:話し|弾き|歌い|踊り|作り)始め)(?:たら|ると))[、，,]?(?P<state>.+)"
)


def _trying(clauses, levels, memo, event):
    if not (event["outing"] or event["end"]):
        return
    link = memo[len(clauses[0]) : len(memo) - len(clauses[1])]
    if "その後" in link or "のに" in link:
        return
    initial = _moment(_LISTENING.fullmatch(clauses[0]), levels)
    result = _moment(_TRIED.fullmatch(clauses[1]), levels)
    if (
        not initial
        or not result
        or initial.mood != "不安"
        or initial.ending == "になった"
    ):
        return
    if (
        result.mood not in ("喜び", "平穏")
        or not result.ending.endswith("た")
        or result.stem == "楽しみ"
    ):
        return
    if not initial.time and not re.search(r"けど|けれど|でも", link):
        return
    return initial, result


def parse(memo, action, current=None):
    memo, action = _parts(memo, action)
    if not (event := _EVENT.fullmatch(action)) or len(memo) > 128:
        return
    clauses = _SPLIT.split(memo)
    if len(clauses) == 1:
        clauses = re.split(r"\n+", memo)
    if len(clauses) != 2:
        return
    levels = {}
    if current is not None:
        details = current.get("emotion_details") or []
        if (
            not 1 <= len(details) <= 2
            or current.get("emotions") != [d.get("type") for d in details]
            or any(d.get("strength") not in _LEVEL for d in details)
        ):
            return
        levels = {d.get("type"): _LEVEL[d["strength"]] for d in details}
        if len(levels) != len(details):
            return
    early = _moment(_FIRST.fullmatch(clauses[0]), levels)
    late = _moment(_LATER.fullmatch(clauses[1]), levels)
    if not early and not late:
        if pair := _retrospective(clauses, levels, memo, event) or _trying(
            clauses, levels, memo, event
        ):
            early, late = pair
    if not late and re.fullmatch(
        r"[。．.]\s*その後[、，,]?\s*",
        memo[len(clauses[0]) : len(memo) - len(clauses[1])],
    ):
        # Here その後 supplies the time. In その後、帰ってから it
        # introduces a more specific time that the reader already kept.
        late = _moment(_LATER.fullmatch("その後" + clauses[1]), levels)
    if (
        not early
        or not late
        or early.mood == late.mood
        or not early.ending.endswith("た")
        or (levels and set(levels) not in ({late.mood}, {early.mood, late.mood}))
    ):
        return
    if (early.time == "前半は" or late.time.startswith(("終わる", "最後は"))) and not (
        event["end"] or event["outing"]
    ):
        return
    # A pre-event feeling belongs to the particular event that follows.
    # A conditional or future entry must not become an actual meeting.
    before = _before_event(early.time)
    after = _after_event(late.time)
    if before or after:
        if not (event["end"] or event["met"] or event["outing"]):
            return
        if (before == "meet" or after == "meet") and not event["met"]:
            return
        if (before == "attend" or after == "attend") and not event["outing"]:
            return
        if event["met"] and (before != "meet" or after not in (None, "meet")):
            return
        if after and (not before or not late.ending.endswith("た")):
            return
    return Sequence(_event(event, _single_setting(current or {})), early, late)


def _before_event(time):
    for verb, kind in (
        ("行く", "go"),
        ("参加する", "attend"),
        ("会う", "meet"),
        ("始まる", "start"),
    ):
        if time.startswith(verb):
            return kind


def _after_event(time):
    for verb, kind in (
        ("行っ", "go"),
        ("参加し", "attend"),
        ("会っ", "meet"),
        ("始まっ", "start"),
        ("終わっ", "end"),
    ):
        if time.removeprefix("実際に").startswith(verb):
            return kind


def _subject(seq):
    return (
        seq.event.removesuffix("が終わった")
        .removesuffix("に参加した")
        .removesuffix("に会った")
    )


def _session_question(seq, moment):
    """Name the activity on the first turn. On the return to an earlier
    feeling, use the time or part of the event that has not been explained."""
    title = _subject(seq)
    if not re.fullmatch(_SESSION, title) or _before_event(seq.early.time):
        return
    when = moment.time
    if moment is seq.early:
        if when in ("前半は", "最初は") and moment.stem == "緊張":
            return title.split("の")[-1] + "の" + when + "、何に緊張していましたか？"
        if when == "最初は" and moment.mood == "怒り":
            return (
                "最初は、何に"
                + moment.stem
                + ("ちましたか？" if moment.stem == "腹が立" else "しましたか？")
            )
        return moment.question()
    if when.startswith(("帰り", "帰って", "帰宅")):
        if when == "帰り道は" and moment.stem == "寂し" and moment.ending == "かった":
            return f"{title}の帰り道、何を寂しく感じましたか？"
        return moment.question()
    if when.startswith(("後半", "途中", "終盤", "最後", "終わる")):
        if moment.stem == "楽し" and moment.ending == "かった":
            if when == "後半は":
                return f"{title}で、後半に楽しかったのはどんなことでしたか？"
            return title + "で、" + moment.question()
        if moment.ending == "くなった" and when == "途中から":
            return f"{title}で、途中から{moment.stem}くなったのは何がきっかけでしたか？"
        if moment.mood == "平穏" and moment.ending.endswith("た"):
            if when.startswith("終わる"):
                return f"{title}が終わる頃、何に{moment.stem}しましたか？"
            if when in ("後半は", "最後は", "終盤は"):
                return f"{title}の{when}、何に{moment.stem}しましたか？"
            return f"{title}で、" + moment.question()
    return moment.question()


def _try_point(seq):
    if not _TRIED.fullmatch(seq.late.time + seq.late.wording):
        return
    return (
        seq.late.time.removeprefix("実際に").removesuffix("たら").removesuffix("ると")
    )


def _question(seq, moment):
    if point := _try_point(seq):
        if moment is seq.early:
            if moment.time:
                if moment.stem == "緊張":
                    return "説明を聞いていたときは、どんなことに緊張していましたか？"
                return "説明を聞いていたときは、何が気がかりでしたか？"
            if moment.stem == "緊張":
                return "緊張していたときは、どんなことが気になっていましたか？"
            return (
                "どんなことが心配でしたか？"
                if moment.stem == "心配"
                else "不安に感じていたのはどんなことでしたか？"
            )
        title = _subject(seq)
        lead = (
            title
            + "で"
            + ("実際に" if point in ("試してみ", "やってみ") else "")
            + point
            + "て"
        )
        if moment.mood == "平穏":
            return f"{lead}、どんなことに{moment.stem}しましたか？"
        if moment.ending == "くなった":
            return f"{lead}から、{moment.stem}くなったきっかけは何でしたか？"
        return f"{lead}、{moment.stem}かったのはどんなことでしたか？"
    if prompt := _session_question(seq, moment):
        return prompt
    if seq.early.time == "前半は" and seq.event.endswith("に参加した"):
        topic = _subject(seq)
        if moment is seq.early or moment.time.startswith("後半"):
            return moment._replace(time=topic + "の" + moment.time).question()
        if moment.time == "帰り道は":
            return moment._replace(time=topic + "の帰り道で").question()
    if (
        moment is seq.early
        and seq.early.time in ("そのときは", "その場では")
        and seq.late.time in ("帰宅してから", "帰りには")
        and seq.event.endswith("が終わった")
    ):
        return moment._replace(time=seq.event + "ときは").question()
    if not _before_event(seq.early.time):
        return moment.question()
    prefix = _subject(seq)
    if moment is seq.early:
        if moment.time.startswith("始まる"):
            prefix += "が"
        else:
            prefix += "に"
        if moment.stem == "緊張":
            return prefix + moment.time + "、どんなことに緊張していましたか？"
        return prefix + moment.question()
    after = _after_event(moment.time)
    if moment.time == "終わってから":
        lead = prefix + "が終わってから"
    elif after in ("end", "start"):
        lead = prefix + ("が終わったとき" if after == "end" else "が始まったとき")
    elif after in ("go", "attend"):
        lead = prefix + "に" + ("行ってみて" if after == "go" else "参加してみて")
    elif after == "meet":
        lead = prefix + "に会ってみて"
    else:
        return moment.question()
    if moment.stem == "ほっと":
        return lead + "、どんなことにほっとしましたか？"
    return moment._replace(time=lead).question()


def read(current):
    return parse(
        (current.get("memo") or "").strip().rstrip("。．.！!"),
        (current.get("memo_action") or "").strip().rstrip("。．."),
        current,
    )


def experience(memo, action):
    from .emlis_question import OpenExperience

    if event := parse(memo, action):
        memo, action = _parts(memo, action)
        return OpenExperience(
            _question(event, event.late),
            event.event + "んですね。",
            action,
            memo,
            pending=True,
            reflection="mixed_relief",
            task_verb="sequence",
        )


_UNCLEAR = r"(?P<unknown>(?:まだ|今は)?(?:よく)?(?:わからない|わかりません|分からない|分かりません|(?:わか|分か)んないよ?))(?:です)?"
_PART = r"[ぁ-んァ-ヶー一-龥々〇0-9０-９]{1,40}"
# A person can describe the effect of someone else's action. A quotation,
# a correction or another person's point of view needs the complete writer.
_COMPETING = re.compile(
    r"訂正|やっぱり|ではなく|じゃなく|けど|けれど|と言|らしい|(?<!休)みたい|かもしれ|そうです|と聞いた|"
    r"うれし|嬉し|寂し|悲し|安心|不安|ほっと|楽しかった|怒っ|腹が立|イライラ|いらいら|思い込|"
    r"あなた|Emlis|代わりに|[私僕俺]の|誰(?!もいな)|命令|指示|それは|あれは|さんは|さんが|"
    r"(?:友達|友人|母|父|先輩|同僚|先生|後輩|兄|姉|弟|妹|家族|私|僕|相手|みんな|彼女?)(?:は|が|も)"
    r"(?!(?:拍手して|話を聞いて|応援して|笑って|来て|見に来て)くれた)"
)
# Do not infer playing an instrument from the ambiguous verb 弾けた alone.
_PERFORMED = (
    r"(?:初めて|やっと|ようやく|一人で|一緒に|みんなで)?"
    r"(?:練習していた|練習してた|好きな|新しい|難しい|同じ)?"
    r"(?:曲|課題曲|楽曲|一曲|伴奏|ピアノ|ギター|バイオリン|ヴァイオリン|ベース|ウクレレ)[をが]"
    r"(?:最後まで|通して|止まらずに|間違えずに|一人で|初めて|うまく|ちゃんと)?弾けた"
)
_LANGUAGE = r"(?:英語|日本語|韓国語|中国語)"
_CONVERSATION = rf"(?:同僚と|先生と|先輩と|友達と|仲間と|みんなで)?(?:初めて|自分から)?{_LANGUAGE}で(?:話せた|質問できた|発表できた)"
_CRAFT = r"(?:初めて|一人で|自分で|やっと|ようやく)?(?:お?皿|お?茶碗|カップ|湯のみ|湯呑み|作品|パン|ケーキ|クッキー|お菓子|マフラー)[をが](?:作れた|できた|焼けた|編めた)"
_GROUP = r"(?:みんなで|一緒に|二人で|友達と|仲間と|同僚と|先輩と)"
_PRACTICAL = (
    r"(?:一人で|自分で)(?:説明できた|(?:手順|やり方|使い方)を(?:覚えられた|思い出せた)|(?:問題|課題)を解けた)|"
    rf"(?:{_GROUP}|みんなと)(?:踊れた|歌えた|(?:パン|ケーキ|クッキー)を焼けた)"
)
_ACTIVITY = rf"(?:{_CONVERSATION}|{_PERFORMED}|{_CRAFT}|{_PRACTICAL})"
# A third person may have done the very same activity. Even when their
# name isn't in a kinship list, leave the whole answer to the full writer.
_OTHER_PERFORMER = re.compile(rf".+[がはも]{_ACTIVITY}")
_BECAUSE = r"(?:(?:ので|から|こと)(?:です)?|んです)"
_CAUSE = re.compile(
    rf"(?P<focus>{_PART}か)(?:どうか)?(?:が)?(?:心配|不安)(?P<tense>でした|だった|です)?(?:からです)?|"
    rf"(?:{_SELF}(?={_ACTIVITY}{_BECAUSE}$))?"
    rf"(?P<reason>{_ACTIVITY}|{_PART}(?:できた|いた|なった|なかった|届いた|くれた|解けた|終わった|られた|"
    r"えた|れた|せた|出た|った|した|なる|なくなる|いない|ない|きた|られる|できる|ある|いる|かる|する|分かった|済んだ|ずれる|会える|話せる|明日だ|明後日だ|近い))"
    rf"{_BECAUSE}|{_UNCLEAR}"
)
# In an answer to an issued question the speaker can omit からです.
# Keep the shorter grammar closed over whole events. Accepting any bare
# predicate would treat a report, an instruction or a second speaker as
# the reason for this particular feeling.
_ENDING = (
    r"(?:予定通りに?|無事に|時間通りに?|定刻に|時間内に|早く|やっと|ようやく)終わった"
)
_BRIEF_REASON = re.compile(
    rf"(?:{_SELF}(?={_ACTIVITY}(?:んだよ?|よ)?$))?"
    rf"(?P<reason>{_ACTIVITY}|{_ENDING}|"
    r"(?:最後まで|通して)(?:曲|課題曲)[をが]弾けた|"
    r"(?:何度も)?形が崩れた|(?:みんなに|先生に|同僚に|先輩に)意見を聞いてもらえた|"
    r"(?:みんなで|一緒に|二人で|友達と|仲間と|同僚と|先生と|先輩と|自分から|一人で)?"
    r"(?:ゆっくり|最後まで|初めて)?(?:話せた|話ができた|質問できた|演奏できた|練習できた|発表できた|参加できた|問題を解けた|課題を解けた)|"
    r"(?:話|意見|発言)を(?:聞いてもらえた|聞いてもらえなかった|聞いてくれた|聞いてくれなかった)|"
    r"(?:発言の途中で|途中で)?(?:話|発言|言葉)を遮られた|意見が無視された|"
    r"(?:手順|やり方|使い方|解き方)を(?:覚えられた|思い出せた)|"
    r"(?:何度も)?(?:同じところで|同じ場所で)?(?:何度も)?失敗した|"
    r"誤解が解けた|(?:予定|方針|日程|時間)が決まった|何も決まらなかった|"
    r"(?:(?:みんな|仲間|友達|同僚)に)?(?:毎日|毎週|もう)?会えなくなる|時間が足りなかった)(?:んだよ?|よ)?|"
    r"(?P<focus>(?:知っている人がいる|時間が足りる|間に合う|(?:内容に)?ついていける|"
    r"(?:一人で|自分で|最後まで|うまく)?(?:話せる|弾ける|使える|答えられる|できる)|"
    r"声が出る|(?:手順|やり方|使い方)を覚えられる|(?:実演|演奏|発表|質問|説明|準備)ができる|質問に答えられる|(?:発音|英語|言葉)が通じる)か)(?:どうか)?(?P<tense>です)?|"
    rf"{_UNCLEAR}"
)
_WISH = re.compile(
    rf"(?P<wish>(?:今は|これからは|また|来月|次は|今度は)?、?{_PART}(?:たい|てほしい)|"
    r"また参加|(?:次は|今度は|また)、?(?:最後まで|ゆっくり|一緒に|自分から|一人で)?"
    rf"(?:話す|参加する|練習する|演奏する|試す|発表する|質問する))(?:です)?|{_UNCLEAR}"
)


# An explicit self-repair can replace just one answer. Keep the whole
# saved answer for audit, but do not present a retracted clause as evidence.
_REPAIR_MARKER = r"(?:(?:訂正(?:します)?|言い直すと|正しくは|正確には|違った)[、，,。]?|(?:いや|ううん)[、，,])"
_REPAIR = re.compile(
    r"(?P<first>[^。．.！？!?「」]{1,65})[。．.]\s*"
    + _REPAIR_MARKER
    + r"\s*(?P<last>[^。．.！？!?「」]{1,65})"
)
_REJECTED = re.compile(
    r"(?P<first>[^。．.！？!?「」、，,]{1,45}から)(?:では|じゃ)なく(?:て)?[、，,]?\s*(?P<last>[^。．.！？!?「」、，,]{1,55}から(?:です)?)"
)


def _current_response(text, pattern, previous):
    """Require a complete compatible pair, never guess from a suffix."""

    def match(value, start=0):
        result = pattern.fullmatch(value, start)
        if not result and pattern is _CAUSE:
            return _BRIEF_REASON.fullmatch(value, start)
        return result

    repair = _REPAIR.fullmatch(text)
    if repair is None and pattern is _CAUSE:
        repair = _REJECTED.fullmatch(text)
    if not repair:
        return match(text)
    old, new = (match(repair[k]) for k in ("first", "last"))
    if not old or not new or old["unknown"]:
        return

    def content(m):
        return (m["focus"] or m["reason"]) if pattern is _CAUSE else m["wish"]

    withdrawn = content(old)
    if _COMPETING.search(withdrawn) or re.search(
        "訂正|正確には|実は|ではなく|じゃなく", text[repair.start("last") :]
    ):
        return
    if any(withdrawn in (p["focus"], p["reason"]) for p in previous):
        return
    if not new["unknown"]:
        active = content(new)
        if active == withdrawn or _COMPETING.search(active):
            return
        if pattern is _CAUSE and bool(old["focus"]) != bool(new["focus"]):
            return
    return match(text, repair.start("last"))


def rows(scene, answers):
    if not 1 <= len(answers) <= 3:
        return
    sequence = parse(scene.feeling, scene.subject)
    result = []
    for i, response in enumerate(answers):
        text = response.strip().rstrip("。．.！!")
        if i < 2:
            moment = (sequence.late, sequence.early)[i]
            match = _current_response(text, _CAUSE, result)
            if not match:
                return
            if match["focus"]:
                if (
                    moment.mood != "不安"
                    or (match["tense"] == "です" and moment.ending)
                    or (match["tense"] in ("でした", "だった") and not moment.ending)
                ):
                    return
                part = match["focus"]
            else:
                part = match["reason"]
        else:
            match = _current_response(text, _WISH, result)
            if not match:
                return
            part = match["wish"]
        if (
            (part and (_COMPETING.search(part) or _OTHER_PERFORMER.fullmatch(part)))
            or (result and result[-1]["unknown"])
            or (i == 1 and part and part in (result[0]["reason"], result[0]["focus"]))
        ):
            return
        result.append(match)
    return result


def _third_after_anger(sequence, later):
    # The second question was about an earlier moment. Name what
    # we are returning to, without presuming who was responsible.
    if sequence.late.mood == "怒り":
        if task := re.fullmatch(
            r"(作業|仕事|担当|業務|当番)が(?:全部|すべて|全て)?回ってきた", later
        ):
            return f"回ってきた{task[1]}について、これからどうしたいですか？"
        if later.endswith("決まらなかった"):
            return "決まらなかったことについて、これからどうしたいですか？"
        if re.search(r"話を(?:聞いて|遮られ)|意見を聞いて|意見が無視され", later):
            return "次に話す機会があったら、相手に伝えたいことはありますか？"
        return (
            sequence.late.stem
            + sequence.late.ending
            + "ことについて、これからどうしたいですか？"
        )
    if sequence.early.mood != "怒り":
        return
    if sequence.late.mood == "悲しみ":
        if "話を聞いてもらえなかった" in later:
            return "もう一度話す機会があったら、どんなふうに話したいですか？"
        if "会えなくなる" in later:
            return "これからは、どんなふうに会えたらうれしいですか？"
    if (
        sequence.late.mood == "平穏"
        and sequence.late.time == "今は"
        and later == "誤解が解けた"
    ):
        return "誤解が解けた今、これからどうしたいですか？"
    if sequence.late.mood == "喜び" and sequence.event.endswith("練習が終わった"):
        return "また練習するとしたら、何をやってみたいですか？"


def _next_activity(seq, later, earlier):
    """Follow the concrete activity they mentioned, never infer it from the title."""
    if seq.late.mood == "平穏":
        if re.fullmatch(
            r"(?:手順|やり方|使い方|解き方)を(?:覚えられた|思い出せた)", later
        ):
            return f"その{later.partition('を')[0]}を試してみたい場面はありますか？"
        if later.endswith("意見を聞いてもらえた"):
            return "次の機会には、どんなことを話してみたいですか？"
    if seq.late.mood == "悲しみ" and later.endswith("会えなくなる"):
        return "これからも一緒にしたいことはありますか？"
    if seq.late.mood != "喜び":
        return
    if re.fullmatch(_CONVERSATION, later):
        language = re.search(_LANGUAGE, later)[0]
        if earlier == "質問に答えられるか":
            return f"次に{language}で話すとしたら、やってみたいことはありますか？"
        return f"今度は{language}で、どんなことを話してみたいですか？"
    if re.fullmatch(_CRAFT, later):
        verb = (
            "編んで"
            if later.endswith("編めた")
            else "焼いて"
            if later.endswith("焼けた")
            else "作って"
        )
        return f"次に{verb}みたいものはありますか？"
    if re.fullmatch(r"(?:最後まで|通して)(?:曲|課題曲)[をが]弾けた", later):
        return "次はどんなふうに演奏してみたいですか？"


def prompt(scene, matches):
    if not matches or len(matches) >= 3 or any(m["unknown"] for m in matches):
        return
    sequence = parse(scene.feeling, scene.subject)
    if len(matches) == 1:
        # The earlier reaction is independent. Don't assume it persisted.
        return "pending_wish", _question(sequence, sequence.early)
    later = matches[0]["reason"] or matches[0]["focus"]
    # With an explicit speaker we can name the conversation partner
    # without assuming either person is committed to a next meeting.
    if sequence.late.mood == "喜び" and re.match(_SELF, matches[0][0]):
        partner = re.fullmatch(
            r"(同僚|先生|先輩|友達|仲間)と(" + _LANGUAGE + ")で話せた", later
        )
        if partner:
            who = {"同僚": "同僚の方", "友達": "お友達"}.get(partner[1], partner[1])
            return (
                "pending_priority",
                f"また{who}と{partner[2]}で話せるなら、どんなことを話してみたいですか？",
            )
    if _try_point(sequence):
        if sequence.late.mood == "喜び" and later.endswith(
            ("パンを焼けた", "パンが焼けた")
        ):
            return "pending_priority", "次はどんなふうにパンを焼いてみたいですか？"
        if specific := _next_activity(sequence, later, matches[1]["focus"]):
            return "pending_priority", specific
        if later.endswith(("歌えた", "踊れた")):
            action = "歌って" if later.endswith("歌えた") else "踊って"
            return "pending_priority", f"次はどんなふうに{action}みたいですか？"
        if later.endswith("焼けた"):
            return "pending_priority", "次に焼いてみたいものはありますか？"
        if later.endswith("説明できた"):
            return (
                "pending_priority",
                "次に説明するとき、試してみたいことはありますか？",
            )
        if later.endswith(("を思い出せた", "を覚えられた")):
            topic = re.search(r"手順|やり方|使い方", later)
            if topic:
                return (
                    "pending_priority",
                    f"その{topic[0]}について、これからやってみたいことはありますか？",
                )
    if re.fullmatch(_SESSION, _subject(sequence)) and (
        specific := _next_activity(sequence, later, matches[1]["focus"])
    ):
        return "pending_priority", specific
    # A short reply can name what they did without naming a motive.
    # Keep already-issued questions for the longer forms replayable.
    if matches[0].re is _BRIEF_REASON:
        prior = matches[1]["reason"] or ""
        if sequence.late.mood == "喜び" and later.endswith(
            ("問題を解けた", "課題を解けた")
        ):
            return (
                "pending_priority",
                "次はどんな問題に取り組んでみたいですか？"
                if later.endswith("問題を解けた")
                else "次はどんな課題に取り組んでみたいですか？",
            )
        if (
            sequence.late.mood == "平穏"
            and sequence.late.time.startswith(("最後は", "終わる"))
            and later.endswith("が決まった")
        ):
            return "pending_priority", later.removesuffix(
                "た"
            ) + "て、まずやってみたいことはありますか？"
        if sequence.late.mood == "喜び" and re.fullmatch(_PERFORMED, later):
            return "pending_priority", "次に演奏するとしたら、何を弾いてみたいですか？"
        if (
            sequence.late.mood in ("喜び", "平穏")
            and not _before_event(sequence.early.time)
            and later.endswith(("話せた", "話ができた", "演奏できた"))
        ):
            if later.endswith("演奏できた"):
                return "pending_priority", "次はどんなふうに演奏してみたいですか？"
            return (
                "pending_priority",
                "また話す機会があれば、どんなふうに話してみたいですか？",
            )
        if sequence.late.mood == "悲しみ" and later.endswith("会えなくなる"):
            return (
                "pending_priority",
                "これからは、どんなふうに会えたらうれしいですか？",
            )
        if later.endswith("話を聞いてもらえなかった") or (
            prior.endswith("話を遮られた") and later == "誤解が解けた"
        ):
            return (
                "pending_priority",
                "もう一度話す機会があったら、どんなふうに話したいですか？",
            )
    if specific := _third_after_anger(sequence, later):
        return "pending_priority", specific
    if _before_event(sequence.early.time) and later.endswith("する時間がなくなる"):
        ask = (
            "これからも、一緒に続けたいことはありますか？"
            if "一緒に" in later
            else "その時間の中で、これからも続けたいことはありますか？"
        )
    elif _before_event(sequence.early.time) and sequence.late.mood == "喜び":
        ask = (
            _subject(sequence) + "で、またやってみたいことはありますか？"
            if not sequence.event.endswith("会った")
            else "また会えたら、どんなふうに過ごしたいですか？"
        )
    elif _before_event(sequence.early.time) and sequence.late.mood == "平穏":
        if sequence.event.endswith("会った"):
            ask = "これから、その方とはどんなふうに過ごしたいですか？"
        else:
            ask = "次に同じような機会があったら、試してみたいことはありますか？"
    elif "練習" in later and "時間" in later:
        ask = (
            "みんなで練習していた時間を振り返ると、これからも続けたいことはありますか？"
            if "みんなで練習" in later
            else "これからも続けたい練習はありますか？"
        )
    elif "会え" in later or "一緒に働け" in later:
        ask = (
            "その方と、これからどう過ごせたらうれしいですか？"
            if "先輩と" in later
            else "また会うことについて、今はどうしたいですか？"
        )
    elif "家に誰も" in later:
        ask = "今、どんなふうに過ごしたいですか？"
    elif sequence.early.mood == "怒り" and sequence.late.mood == "悲しみ":
        ask = "悲しいと感じたことについて、これからどうしたいですか？"
    elif sequence.late.mood == "不安":
        ask = "今、何か自分でしておきたいことはありますか？"
    elif "写真" in later:
        ask = "その写真を見て、これからしたいと思ったことはありますか？"
    elif sequence.late.mood == "喜び":
        ask = "これからもやってみたいことはありますか？"
    else:
        ask = "今回の経験をふまえて、次に試してみたいことはありますか？"
    return "pending_priority", ask


def _earlier_ending(source, seq):
    """Compare only one admitted parallel event, not two similarly named people."""
    rows = source.get("past_user_records") or []
    if not rows:
        return ""
    if len(rows) != 1 or any(
        rows[0].get(k)
        for k in (
            "answers",
            "interpretation_corrections",
            "user_frame_feedback",
            "eius_context",
        )
    ):
        return None
    prior = rows[0].get("original") or {}
    category = _single_setting(source["current"])
    if not category or category != _single_setting(prior):
        return None
    earlier = read(prior)
    if (
        earlier
        and earlier.event == seq.event
        and seq.event.endswith("に参加した")
        and _try_point(seq)
        and _try_point(seq) == _try_point(earlier)
        and earlier.late.mood != seq.late.mood
        and seq.early.stem == earlier.early.stem
    ):
        title = _participation_title(seq)
        label = "以前" + title if "参加した" in title else "前に参加した" + title
        return f"{label}では、{earlier.late.time}{earlier.late.wording}と話してくれましたね。"
    if (
        earlier
        and earlier.event == seq.event
        and seq.event.endswith("に参加した")
        and not _subject(seq).startswith(
            ("初めての", "最後の", "今日の", "今週の", "今学期の", "今年の")
        )
        and seq.early.time == earlier.early.time == "前半は"
        and seq.late.time == earlier.late.time == "後半は"
        and seq.early.stem == earlier.early.stem
        and seq.late.mood != earlier.late.mood
    ):
        title = _participation_title(seq)
        label = "以前" + title if "参加した" in title else "前に参加した" + title
        return f"{label}の後半は、{earlier.late.wording}と話してくれましたね。"
    if (
        not earlier
        or earlier.event != seq.event
        or not seq.event.endswith("が終わった")
        or _subject(seq).startswith(
            ("初めての", "最後の", "今日の", "今週の", "今学期の", "今年の")
        )
        or _before_event(seq.early.time) != "start"
        or seq.early != earlier.early
        or _after_event(seq.late.time) != "end"
        or earlier.late.time != seq.late.time
        or earlier.late.mood == seq.late.mood
    ):
        return None
    when = "終わってから" if earlier.late.time == "終わってから" else "終わったときに"
    return (
        f"以前の{_subject(seq)}では、{when}{earlier.late.wording}と話してくれましたね。"
    )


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
    seq = read(current)
    if not seq:
        return
    from .spoken_words import _bound

    answers = source.get("current_answers") or []
    found = (
        _bound(
            (
                *_parts(
                    current["memo"].strip().rstrip("。．.！!"),
                    (current.get("memo_action") or "").strip().rstrip("。．."),
                ),
                "",
                "",
                answers,
            ),
            current,
        )
        if answers
        else []
    )
    if found is not None and (earlier := _earlier_ending(source, seq)) is not None:
        return seq, found, earlier


def _clause(moment, evidence):
    head = moment.time + (
        "、" if moment.time and evidence and not evidence["unknown"] else ""
    )
    if evidence is None or evidence["unknown"]:
        return head + moment.wording
    if evidence["focus"]:
        focus = evidence["focus"]
        if moment.stem == "緊張":
            return head + focus + "気になって、" + moment.wording
        if re.search(r"何|どんな|どう|どこ|いつ|誰|なぜ", focus):
            return head + focus + "、" + moment.wording
        return head + focus + "どうか、" + moment.wording
    cause = evidence["reason"]
    if cause.endswith("なかった") and (
        moment.mood in ("平穏", "喜び") or "誰もいなかった" in cause
    ):
        return head + cause[:-3] + "くて、" + moment.wording
    if moment.stem == "楽しみ":
        return head + cause + "のが" + moment.wording
    # The same suffix also occurs in verbs such as 分かった.
    # Connecting with ので keeps both readings intact.
    if moment.mood in ("喜び", "平穏") and cause.endswith("かった"):
        return head + cause + "ので、" + moment.wording
    if (
        moment.mood == "喜び"
        and cause.endswith("た")
        and ("ことが" in cause or moment.stem == "楽し" or moment.ending == "くなった")
    ):
        return head + cause[:-1] + "て、" + moment.wording
    if moment.mood == "怒り":
        return head + cause + "ことに" + moment.wording
    if moment.mood == "悲しみ" and cause.endswith("もらえなかった"):
        return head + cause + "ことが" + moment.wording
    if moment.mood == "喜び" and moment.ending in ("い", "かった"):
        return head + cause + "のが" + moment.wording
    if moment.mood == "平穏" and cause.endswith("た"):
        return head + cause[:-1] + "て、" + moment.wording
    if moment.mood in ("悲しみ", "不安") and cause.endswith(
        ("なくなる", "会えない", "働けない")
    ):
        return head + cause + "と思うと、" + moment.wording
    if cause.endswith("分からない") and moment.mood == "悲しみ":
        return head + cause[:-1] + "くて、" + moment.wording
    if cause.endswith("気になった") and moment.mood == "不安":
        return head + cause[:-2] + "って、" + moment.wording
    return head + cause + "から、" + moment.wording


def _wish_line(wish):
    # A wish is not a promise or a completed action.
    if wish == "また参加":
        return "また参加したいんですね。"
    if wish.endswith(("する", "話す", "試す")):
        stem = wish[:-2] + "しよう" if wish.endswith("する") else wish[:-1] + "そう"
        return stem + "と思っているんですね。"
    for tail, possible in (
        ("電話したい", "電話できる"),
        ("話したい", "話せる"),
        ("試したい", "試せる"),
        ("確認したい", "確認できる"),
        ("挑戦したい", "挑戦できる"),
        ("分担したい", "分担できる"),
        ("会いたい", "会える"),
        ("集まりたい", "集まれる"),
        ("演奏したい", "演奏できる"),
        ("発表したい", "発表できる"),
        ("弾きたい", "弾ける"),
        ("練習をしたい", "練習ができる"),
        ("手紙を書きたい", "手紙を書ける"),
    ):
        if wish.endswith(tail):
            return wish[: -len(tail)] + possible + "といいですね。"
    if wish.endswith("てほしい"):
        return wish + "と思っているんですね。"
    if wish.endswith("休みたい"):
        return wish[:-3] + "めるといいですね。"
    return wish + "と思っているんですね。"


def _before_and_after(seq, early, late, evidence):
    """First listen to the change. With answers, connect it to the person's reasons."""
    topic = _subject(seq)
    before = topic + ("が" if seq.early.time.startswith("始まる") else "に") + early
    moment = seq.late
    end = "んですね。" if moment.ending else "なんですね。"
    if not evidence:
        if (
            moment.mood == "平穏"
            and seq.early.level == "少し"
            and moment.level == "とても"
            and _after_event(moment.time) == "end"
        ):
            return before + "けれど、" + late + end
        if moment.mood == "平穏":
            close = (
                "Emlisもほっとしました。"
                if moment.stem == "安心"
                else "Emlisも安心しました。"
            )
            if moment.time in ("会ってみたら", "会ったら", "実際に会ったら"):
                return before + "けれど、" + late + "んですね。" + close
            return before + "んですね。" + late + "と聞いて、" + close
        if (
            moment.mood == "喜び"
            and moment.stem == "楽し"
            and moment.ending == "かった"
        ):
            return before + "んですね。" + late + "と聞けて、Emlisもうれしいです。"
        return before + "けれど、" + late + end
    if evidence[0]["unknown"]:
        return (
            before
            + "けれど、"
            + late
            + end
            + "何がきっかけだったのかは、まだはっきりしないんですね。"
        )
    # A later answer may explain a reaction, not the action itself.
    # Keep the sequence, but avoid three chains of 「〜て、〜て」.
    reason = evidence[0]["reason"]
    if _after_event(moment.time) == "end":
        when = "終わったとき" if moment.time != "終わってから" else "終わってから"
        late = when + late.removeprefix(moment.time)
        if moment.mood == "平穏" and reason:
            late = (
                when
                + ("に" if when.endswith("とき") else "")
                + moment.wording
                + "のは、"
                + reason
                + "から"
            )
            end = "だったんですね。"
        elif reason and reason.endswith("なくなる"):
            late = when + "、" + reason + "と思って" + moment.wording
    if len(evidence) > 1 and evidence[1]["unknown"]:
        return before + "んですね。" + late + end
    wish = evidence[2]["wish"] if len(evidence) == 3 else None
    if (
        not wish
        and moment.mood == "喜び"
        and moment.stem == "楽し"
        and moment.ending == "かった"
    ):
        return before + "んですね。" + late + "と聞けて、Emlisもうれしいです。"
    if moment.mood == "平穏" and reason and _after_event(moment.time) == "end":
        body = before + "んですね。" + late + end
        if re.fullmatch(_ENDING, reason):
            body = (
                before
                + "けれど、"
                + reason[:-1]
                + "て、"
                + moment.wording
                + "んですね。"
            )
        elif reason.endswith("なかった"):
            # Keep what did not happen as the object of relief, rather
            # than repeating the writer's earlier worry as the reason.
            body = (
                before
                + "けれど、"
                + when
                + "、"
                + reason
                + "ことに"
                + moment.wording
                + "んですね。"
            )
        elif len(evidence) == 1 or wish:
            close = (
                "Emlisも安心しました。"
                if moment.stem == "ほっと"
                else "Emlisもほっとしました。"
            )
            detail = _clause(moment._replace(time=when), evidence[0])
            body = before + "んですね。" + detail + "と聞いて、" + close
    elif len(evidence) > 1 and _after_event(moment.time) == "meet":
        body = before + "んですね。" + late + end
    else:
        body = before + "けれど、" + late + end
    if not wish:
        return body
    if (
        wish in ("また参加したい", "また参加")
        and seq.event.endswith("に参加した")
        and moment.mood == "喜び"
    ):
        return body + "また参加したいと思える時間になったこと、Emlisもうれしいです。"
    if (
        reason
        and reason.endswith("する時間がなくなる")
        and wish == reason.removesuffix("する時間がなくなる") + "したい"
    ):
        return body + "これからも" + wish + "というお気持ちが伝わってきます。"
    return body + _wish_line(wish)


def _participation_title(seq):
    """Use the category as the context for attending, not the reason for going."""
    if not seq.event.endswith("に参加した"):
        return
    subject = _subject(seq)
    for prefix in (
        "お仕事での",
        "お仕事で",
        "趣味の",
        "趣味で",
        "勉強の場での",
        "勉強の一環で",
    ):
        if subject.startswith(prefix):
            activity = subject[len(prefix) :]
            if prefix == "勉強の一環で" and "の" in activity:
                topic, _, occasion = activity.partition("の")
                return f"{topic}の勉強で参加した{occasion}"
            lead = {
                "お仕事での": "お仕事で",
                "勉強の場での": "勉強で",
                "趣味の": "趣味で",
            }.get(prefix, prefix)
            return lead + "参加した" + activity
    return subject


def _during_activity(seq, early, late, evidence):
    """Focus a short reply on the change. Separate a concrete success from
    a wish about next time, and keep a loss distinct from the good moment."""
    if (
        seq.early.time not in ("最初は", "前半は")
        or not seq.late.ending.endswith("た")
        or not seq.late.time.startswith(
            ("後半", "途中", "最後", "終盤", "終わる", "帰り道")
        )
        or not seq.event.endswith(("に参加した", "が終わった"))
    ):
        return
    title = _participation_title(seq) or _subject(seq)
    lead = (
        "、" if "参加した" in title else "の" if seq.early.time == "前半は" else "で、"
    )
    start = title + lead + early.replace("は、", "は", 1)
    when = seq.late.time
    if when == "途中から":
        when += "は"
    finish = when + late.removeprefix(seq.late.time).lstrip("、")
    if seq.late.mood == "怒り":
        return
    if evidence and evidence[-1]["unknown"]:
        # The reason is open. The experience itself isn't in doubt.
        if (
            len(evidence) == 1
            and seq.late.stem == "楽し"
            and seq.late.ending == "かった"
        ):
            return (
                "何が楽しかったのかは、まだはっきりしないのですね。"
                f"{start}ことも、{finish}ことも、Emlisには伝わっています。"
            )
        return
    wish = evidence[2]["wish"] if len(evidence) == 3 else ""
    reason = evidence[0]["reason"] if evidence else ""
    change = f"{start}けれど、{finish}"
    if seq.late.mood == "喜び" and seq.late.stem in ("楽し", "うれし"):
        if not reason:
            # Do not claim a first conversation or a successful exercise
            # from attendance alone. The contrast may be enough.
            if seq.early.mood == "不安" and seq.late.stem == "楽し":
                if seq.early.level == "とても":
                    return f"{change}と聞いて、Emlisもほっとしました。"
                return f"{change}んですね。"
            if seq.early.mood == "怒り" and seq.late.ending == "くなった":
                # Enjoyment does not establish that the earlier irritation
                # disappeared. Give the two moments equal space.
                return f"{start}ことも、{finish}ことも、Emlisに伝わってきました。"
            if seq.early.mood == "不安" and seq.late.ending == "くなった":
                return f"{change}と聞いて、Emlisもほっとしました。"
            return change + "んですね。"
        if wish and not wish.endswith("たい"):
            # Keep the author's plan or request separate from a personal wish.
            return
        if re.fullmatch(_CONVERSATION, reason) or re.fullmatch(_CRAFT, reason):
            if reason.startswith("初めて") and seq.late.time in (
                "途中から",
                "後半は",
                "終盤は",
                "最後は",
            ):
                if not wish:
                    # A first success deserves its own sentence. It need
                    # not be translated into an achievement or a lesson.
                    if re.fullmatch(_CRAFT, reason):
                        return (
                            f"{reason}こと、Emlisも一緒に喜びたいです。"
                            f"{start}けれど、{when}{seq.late.wording}んですね。"
                        )
                    if seq.late.stem == "楽し" and seq.late.ending == "かった":
                        return (
                            f"{start}けれど、{when}{reason}ことが{seq.late.wording}のですね。"
                            "その初めての経験を、Emlisも一緒に喜びたいです。"
                        )
                    return f"{reason}と聞いて、Emlisもうれしいです。{start}けれど、{when}{seq.late.wording}んですね。"
                if seq.late.ending == "くなった":
                    at = seq.late.time.removesuffix("は") + (
                        "に" if seq.late.time.endswith("は") else ""
                    )
                    turn = f"{at}{seq.late.wording}のは、{reason}からだったんですね。"
                else:
                    turn = f"{when}{reason}ことが{seq.late.wording}んですね。"
                if re.fullmatch(_CONVERSATION, reason):
                    if (
                        seq.late.stem == "楽し"
                        and reason.endswith("話せた")
                        and wish.endswith("自己紹介もしたい")
                    ):
                        language = re.search(_LANGUAGE, reason)[0]
                        return f"{start}けれど、{turn}「{wish}」という言葉からも、{language}で話す楽しさが伝わってきます。"
                    return f"{start}けれど、{turn}「{wish}」という今の気持ちを、Emlisも応援しています。"
                return f"{start}けれど、{turn}「{wish}」と聞いて、Emlisも楽しみになりました。"
            if not wish:
                if seq.late.ending == "かった":
                    if reason.endswith("話せた") and seq.late.stem == "楽し":
                        # The quote is their answer. The degree comes from
                        # the selected feeling, not the words they wrote.
                        return (
                            f"{start}のですね。「{reason}」というひと言から、"
                            f"{when}{seq.late.wording}ことが伝わってきました。"
                        )
                    return f"{start}けれど、{when}{reason}ことが{seq.late.wording}んですね。"
                return f"{start}んですね。{finish}と聞けて、Emlisもうれしいです。"
            if (
                seq.early.stem == "緊張"
                and evidence[1]["focus"] == "質問に答えられるか"
                and re.fullmatch(r"(?:今度は|次は)、?自分から質問したい", wish)
            ):
                return (
                    f"{start}のですね。{finish}と聞いて、Emlisもうれしいです。"
                    f"「{wish}」と、今は質問する側にも気持ちが向いていますね。"
                )
            return f"{change}んですね。{wish}というお気持ち、Emlisも応援しています。"
        if not wish and re.fullmatch(
            rf"{_GROUP}(?:演奏できた|練習できた|歌えた|問題を解けた|話せた)", reason
        ):
            if seq.late.ending == "かった":
                return (
                    f"{start}けれど、{when}{reason}ことが{seq.late.wording}んですね。"
                )
            return f"{change}んですね。"
        if re.fullmatch(r"(?:最後まで|通して)(?:曲|課題曲)[をが]弾けた", reason):
            if not wish:
                if seq.late.time == "途中から":
                    return f"{start}けれど、途中から{seq.late.wording}のは、{reason}からだったんですね。"
                return f"{change}んですね。"
            if evidence[1]["focus"] == "一人で弾けるか" and re.fullmatch(
                r"(?:今度は|次は)、?一人で演奏したい", wish
            ):
                return (
                    f"{change}と聞いて、Emlisもほっとしました。"
                    f"「{wish}」という今のお気持ちを、応援しています。"
                )
            return f"{change}んですね。{wish}という気持ちを、Emlisも応援しています。"
    if seq.late.mood == "平穏" and seq.early.mood == "不安":
        echo = "安心しました。" if seq.late.stem == "ほっと" else "ほっとしました。"
        if not reason:
            if seq.early.level == "とても" or seq.late.level == "とても":
                return f"{change}と聞いて、Emlisも{echo}"
            return change + "んですね。"
        if re.fullmatch(r"(?:予定|方針|日程|時間)が決まった", reason):
            return change + "んですね。" + (_wish_line(wish) if wish else "")
        if re.fullmatch(
            r"(?:手順|やり方|使い方|解き方)を覚えられた|(?:みんなに|先生に|同僚に|先輩に)意見を聞いてもらえた",
            reason,
        ):
            if wish:
                if (
                    reason.endswith("を覚えられた")
                    and evidence[1]["focus"] == "一人でできるか"
                    and re.fullmatch(r"(?:今度は|次は)、?一人で試したい", wish)
                ):
                    # The same phrase belongs to two different times:
                    # an earlier worry and the person's own next wish.
                    return (
                        f"{change}ことが伝わってきました。"
                        f"最初は気がかりだった「一人で」が、今は「{wish}」という"
                        "希望の中にあるのが、Emlisの心に残りました。"
                    )
                if reason.endswith("意見を聞いてもらえた") and wish.endswith(
                    "提案したい"
                ):
                    return f"{change}んですね。「{wish}」という言葉から、ご自分の考えを伝えたい気持ちも感じました。"
                return change + "んですね。" + _wish_line(wish)
            if reason.endswith("意見を聞いてもらえた") and when.startswith("終わる"):
                return f"{start}けれど、{when.removesuffix('は')}{seq.late.wording}のは、{reason}からだったんですね。"
            if reason.endswith("を覚えられた") and when == "最後は":
                return f"{start}けれど、最後に{seq.late.wording}のは、{reason}からだったんですね。"
            return f"{change}と聞いて、Emlisも{echo}"
    if seq.late.mood == "悲しみ" and when == "帰り道は" and seq.early.mood == "喜び":
        if (
            wish
            and reason
            and reason.endswith("会えなくなる")
            and re.fullmatch(r"また(?:みんなで|仲間と|一緒に)歌いたい", wish)
            and re.fullmatch(_GROUP + "歌えた", evidence[1]["reason"] or "")
        ):
            return (
                f"{start}ことも、{finish}ことも、Emlisに伝わってきました。"
                f"「{wish}」という言葉に、一緒に歌う時間への思いを感じます。"
            )
        if not wish:
            if not reason and seq.late.level == "とても":
                return f"{start}ことも、{finish}ことも、Emlisに伝わってきました。"
            return change + "んですね。"


def _change_in_context(seq, early, late, evidence):
    """Connect each answer to the moment it explained; don't name a culprit."""
    if activity := _during_activity(seq, early, late, evidence):
        return activity
    if (
        seq.early.time == "最初は"
        and seq.event.endswith("が終わった")
        and seq.late.time.startswith(("帰り", "帰って", "帰宅"))
        and len(evidence) > 1
        and re.fullmatch(_ENDING, evidence[1]["reason"] or "")
    ):
        why = evidence[1]["reason"]
        start = (
            seq.event.removesuffix("終わった")
            + why[:-1]
            + "て、最初は"
            + seq.early.wording
        )
    elif seq.early.time in ("その場では", "その場で", "そのときは"):
        event = seq.event
        # Avoid repeating 終わった when the reply supplies a precise ending.
        if (
            len(evidence) >= 2
            and event.endswith("が終わった")
            and re.fullmatch(_ENDING, evidence[1]["reason"] or "")
        ):
            start = event.removesuffix("終わった") + early.removeprefix(
                seq.early.time
            ).lstrip("、")
        else:
            start = event + "ときは、" + early.removeprefix(seq.early.time).lstrip("、")
    elif seq.event.endswith("が終わった") and seq.late.time == "今は":
        start = early
        late = seq.event + late
    elif seq.late.time.startswith(
        ("途中", "後半", "終盤", "最後", "終わる")
    ) and seq.event.endswith("が終わった"):
        start = _subject(seq).replace("お仕事での", "お仕事の") + "で、" + early
    else:
        start = seq.event[:-1] + "て、" + early
    end = "んですね。" if seq.late.ending else "なんですね。"
    if not evidence and seq.early.stem == "緊張":
        if seq.late.mood == "平穏":
            echo = "ほっとしました。" if seq.late.stem == "安心" else "安心しました。"
            return start + "んですね。" + late + "と聞いて、Emlisも" + echo
        if seq.late.stem == "楽し" and seq.late.ending == "かった":
            return start + "んですね。" + late + "と聞けて、Emlisもうれしいです。"
    if evidence and evidence[0]["unknown"]:
        return (
            start
            + "けれど、"
            + late
            + end
            + "何がきっかけだったのかは、まだはっきりしないのですね。"
        )
    if not evidence or len(start + late) < 54:
        body = start + "けれど、" + late + end
    else:
        body = start + "んですね。" + late + end
    if seq.late.mood == "喜び" and evidence and seq.late.stem == "楽し":
        body = start + "んですね。" + late + "と聞いて、Emlisもうれしいです。"
    elif seq.late.mood == "平穏" and evidence:
        response = "安心しました。" if seq.late.stem == "ほっと" else "ほっとしました。"
        body = start + "んですね。" + late + "と聞いて、Emlisも" + response
    if len(evidence) == 3 and (wish := evidence[2]["wish"]):
        if seq.late.mood == "怒り":
            reason = evidence[0]["reason"] or ""
            if reason.endswith("決まらなかった") and wish == "もう一度話したい":
                return body + "決まらなかったことを、もう一度話せるといいですね。"
            if (
                reason.endswith("回ってきた")
                and reason.startswith(("作業が", "仕事が", "業務が"))
                and wish.endswith("で分担したい")
                and "を" not in wish
            ):
                return body + "その" + reason[:2] + "を、" + _wish_line(wish)
        if (
            seq.late.mood == "怒り"
            and wish.endswith("てほしい")
            and evidence[0]["reason"]
            and "意見" in evidence[0]["reason"]
            and "意見" in wish
        ):
            return body + "「" + wish + "」という思いが、Emlisにも伝わってきました。"
        return body + _wish_line(wish)
    return body


def _try_reply(seq, early, late, evidence):
    """Keep the concern, what actually happened, and a later wish distinct."""
    title = _participation_title(seq) or _subject(seq)
    prefix = title + ("、" if "参加した" in title else "では、")
    point = _try_point(seq)
    result = seq.late.wording
    reason = evidence[0]["reason"] if evidence else ""
    wish = evidence[2]["wish"] if len(evidence) == 3 else ""
    concern = evidence[1]["focus"] if len(evidence) > 1 else ""
    start = prefix + early.replace("は、", "は", 1)
    when = seq.late.time + ("、" if seq.late.time.endswith("ると") else "")
    contrast = f"{start}けれど、{when}{result}"
    echo = "安心しました" if seq.late.stem == "ほっと" else "ほっとしました"
    if not reason:
        if evidence:
            # No reason was supplied. There's still an actual experience.
            if seq.late.ending == "かった":
                unknown = f"何が{seq.late.stem}かったのか"
            elif seq.late.mood == "平穏":
                unknown = f"どんなことに{seq.late.stem}したのか"
            else:
                unknown = "何がきっかけだったのか"
            return f"{unknown}は、まだ分からないのですね。{start}ことも、{when}{result}ことも、Emlisは大切に受け止めています。"
        if seq.late.mood == "平穏":
            return f"{contrast}と聞いて、Emlisも{echo}。"
        if seq.early.level == "とても":
            return f"{start}のですね。{when}{result}と聞けて、Emlisもうれしいです。"
        if seq.late.ending == "くなった":
            return f"{start}ことも、{when}{result}ことも、Emlisには伝わっています。"
        if seq.early.stem == "緊張":
            return f"{contrast}と聞けて、Emlisもほっとしました。"
        return f"{contrast}んですね。"

    # Don't repeat an action as both scene-setting and a reason. In
    # particular "弾き始めたら、最後まで弾けて" collapses two moments.
    if seq.late.mood == "平穏":
        body = f"{start}のですね。{late}と聞いて、Emlisも{echo}。"
    elif point in ("試してみ", "やってみ"):
        if reason.startswith("初めて") and seq.late.ending == "かった":
            body = f"{start}のですね。{reason}ことが{result}と聞けて、Emlisもうれしいです。"
        elif (
            seq.late.stem == "楽し"
            and seq.late.ending == "かった"
            and reason.endswith("た")
        ):
            body = f"{start}のですね。実際に{reason}ことが{result}のだと、Emlisにも伝わってきました。"
        elif seq.late.stem == "うれし" and seq.late.ending == "かった":
            body = f"{start}けれど、{late}んですね。"
        else:
            body = f"{start}のですね。{late}んですね。"
    elif reason.endswith("弾けた") and point == "弾き始め":
        body = contrast + "のですね。" + reason + "と聞けて、Emlisもうれしいです。"
    elif point in ("歌い始め", "踊り始め", "話し始め") and reason.endswith(
        ("歌えた", "踊れた", "話せた")
    ):
        # Use "一緒に〜" only with the partner supplied by the writer.
        if seq.late.stem == "楽し" and seq.late.ending == "かった":
            body = f"{start}けれど、{point}てからは、{reason}ことが{result}んですね。"
        else:
            body = f"{contrast}んですね。{reason}こと、Emlisも一緒に喜びたいです。"
    else:
        body = f"{start}のですね。{late}と聞いて、Emlisもうれしいです。"
    if len(evidence) == 2 and evidence[-1]["unknown"]:
        return body + "何が気がかりだったかは、まだ分からないのですね。"
    if not wish:
        return body
    if (
        seq.late.mood == "喜び"
        and concern == "一人でできるか"
        and re.fullmatch(r"(?:次は|今度は)一人で(?:焼き|作り|弾き|やってみ)たい", wish)
    ):
        # Both the earlier worry and the wish explicitly name doing it alone.
        return f"{start}けれど、{late}んですね。気がかりだった「一人で」が、今は「{wish}」という言葉の中にあるのが、Emlisの心に残りました。"
    if (
        seq.late.mood == "喜び"
        and reason.endswith("歌えた")
        and wish == "また" + reason[:-3] + "歌いたい"
    ):
        return (
            contrast
            + f"んですね。{reason}喜びが、「{wish}」という言葉にも感じられました。"
        )
    if (
        concern
        and concern.endswith("を覚えられるか")
        and reason.endswith(concern.removesuffix("覚えられるか") + "思い出せた")
        and wish.endswith("教えたい")
    ):
        return body + f"「{wish}」と、今は教える側にも気持ちが向いているんですね。"
    if (
        seq.late.stem == "楽し"
        and reason.endswith("踊れた")
        and wish.endswith("踊りたい")
    ):
        return (
            contrast
            + f"んですね。{reason}楽しさが、「{wish}」という言葉からも感じられました。"
        )
    if (
        reason.endswith("問題を解けた")
        and wish.endswith("問題も解きたい")
        and seq.late.stem == "うれし"
    ):
        return body + f"「{wish}」と聞けて、Emlisもうれしいです。"
    if wish.endswith("こねたい"):
        return body + wish[:-2] + "られるといいですね。"
    return body + _wish_line(wish)


def _compose(seq, evidence):
    early = _clause(seq.early, evidence[1] if len(evidence) > 1 else None)
    late = _clause(seq.late, evidence[0] if evidence else None)
    if _try_point(seq):
        return _try_reply(seq, early, late, evidence)
    end = "なんですね。" if not seq.late.ending else "んですね。"
    if _before_event(seq.early.time):
        return _before_and_after(seq, early, late, evidence)
    if (
        "怒り" in (seq.early.mood, seq.late.mood)
        or seq.late.time in ("帰宅してから", "帰りには", "帰り道は", "帰ってからは")
        or (
            seq.late.time.startswith(("途中", "後半", "終盤", "最後", "終わる"))
            and seq.event.endswith(("に参加した", "が終わった"))
        )
    ):
        return _change_in_context(seq, early, late, evidence)
    if (
        seq.early.time in ("その場では", "その場で", "そのときは")
        and seq.early.mood == "喜び"
        and seq.late.mood == "悲しみ"
    ):
        first = early.removeprefix(seq.early.time).lstrip("、")
        when = seq.event + "ときは"
        if len(evidence) > 1:
            body = when + "、" + first + "んですね。" + late + end
        else:
            body = when + first + "けれど、" + late + end
    elif (
        seq.event.endswith("が終わった")
        and seq.early.time == "最初は"
        and seq.late.time == "今は"
    ):
        body = early + "んですね。" + seq.event + late + end
    else:
        intro = seq.event + "んですね。"
        if seq.early.time in ("そのときは", "その場では", "その場で"):
            intro = seq.event[:-1] + "て、"
        if len(evidence) > 1 or (seq.late.time != "今は" and "。" not in intro):
            body = intro + early + "んですね。" + late + end
        else:
            body = intro + early + "けれど、" + late + end
    if len(evidence) == 3 and evidence[2]["wish"]:
        body += _wish_line(evidence[2]["wish"])
    elif evidence and evidence[-1]["unknown"]:
        if len(evidence) <= 2:
            unknown = seq.late if len(evidence) == 1 else seq.early
            if unknown.stem == "楽しみ":
                tense = "いた" if unknown.ending.endswith("た") else "いる"
                return (
                    body
                    + f"何を楽しみにして{tense}のかは、まだはっきりしないんですね。"
                )
            body += (
                unknown.stem
                + (
                    "だった"
                    if unknown.stem in ("不安", "心配")
                    else "した"
                    if unknown.stem in ("ほっと", "安心", "緊張")
                    else "かった"
                )
                + "理由は、まだはっきりしないんですね。"
            )
    elif seq.late.mood == "平穏":
        if seq.late.stem == "安心":
            body = body[: -len(end)] + "と聞いて、Emlisもほっとしました。"
        else:
            body = body[: -len(end)] + "と聞いて、Emlisも安心しました。"
    elif seq.late.mood == "喜び" and seq.late.time == "今は":
        if seq.late.stem == "楽しみ":
            return body
        body = (
            body[: -len(end)] + "と聞いて、Emlisも一緒に喜びたくなりました。"
            if seq.late.stem == "うれし"
            else body[: -len(end)] + "と聞いて、Emlisもうれしいです。"
        )
    return body


def _with_history(seq, earlier, body):
    if seq.event.endswith("に参加した"):
        if _try_point(seq):
            title = _participation_title(seq)
            body = body.removeprefix(
                title + ("、" if "参加した" in title else "では、")
            )
        body = body.removeprefix(seq.event[:-1] + "て、")
        title = _participation_title(seq)
        for sep in ("、", "の"):
            body = body.replace(title + sep + "前半は", "前半は", 1)
    return earlier + "今回は、" + body


def messages(source):
    reading = _material(source)
    if not reading:
        return
    seq, evidence, earlier = reading
    facts = {
        "出来事": seq.event,
        "先の気持ち": seq.early.time + seq.early.wording,
        "あとの気持ち": seq.late.time + seq.late.wording,
        "やりとり": [
            [
                a["ai_question_context"],
                a["text"] if m[0] == a["text"].strip().rstrip("。．.！!") else m[0],
            ]
            for a, m in zip(source.get("current_answers", []), evidence)
        ],
        "下書き": _compose(seq, evidence),
    }
    if earlier:
        facts["以前の同じ場面"] = earlier
        facts["下書き"] = _with_history(seq, earlier, facts["下書き"])
    return [
        {
            "role": "system",
            "content": (
                "聞き手のEmlisとして、ご本人への返事だけを書きます。下書きの事実と気持ちの強さを保ち、"
                "自然な敬語で話しかけます。いつの気持ちなのかを区別します。あとで感じたことを、その場で"
                "感じていたことにしません。回答で分かった理由は聞いた時点にだけ結びます。"
                "続いている気持ち、相手の内心、書いていない理由や教訓を補いません。質問はしません。"
                + (
                    "言葉の量は答えに合わせ、最後に伝えた希望は未来のこととして扱います。"
                    if evidence
                    else "短く二文以内にします。"
                )
            ),
        },
        {"role": "user", "content": json.dumps(facts, ensure_ascii=False)},
    ]


def _join_moments(seq, evidence, reply):
    """Put a change during one activity in a single spoken contrast.

    Keep the next wish on its own. Do not join two unrelated events,
    a long account, or a current feeling with the earlier one.
    """
    if (
        seq.early.time not in ("最初は", "前半は")
        or not seq.late.time.startswith(
            ("途中", "後半", "終盤", "帰りには", "帰り道は")
        )
        or not seq.event.endswith(("が終わった", "に参加した"))
    ):
        return reply
    earlier = _clause(seq.early, evidence[1])
    later = _clause(seq.late, evidence[0])
    # Reconstruct only the pair that the two answered questions explain.
    separate = earlier + "んですね。" + later + "んですね。"
    head, match, wish = reply.partition(separate)
    if not match or "。" in head or not wish:
        return reply
    early = earlier.removeprefix(seq.early.time).lstrip("、")
    late = later.removeprefix(seq.late.time).lstrip("、")
    when = seq.late.time + ("は" if seq.late.time.endswith("から") else "")
    together = head + seq.early.time + early + "けれど、" + when + late + "んですね。"
    return together + wish if len(together) <= 78 else reply


def _wish_in_context(seq, evidence, body):
    """Keep a stated wish in the writer's voice when the earlier turns ground it.

    Bind an action to its object or a person to their own experience.
    A wish is neither an instruction from Emlis nor an agreed next step.
    """
    late, early, choice = evidence
    reason, prior = late["reason"] or "", early["reason"] or ""
    focus, wish = early["focus"] or "", choice["wish"]
    account = (
        _compose(seq, evidence[:2])
        if seq.late.mood == "怒り"
        else body.removesuffix(_wish_line(wish))
    )
    present = seq.late.time == "今は" and account.endswith(
        seq.late.wording + "んですね。"
    )
    if (
        seq.late.mood == "悲しみ"
        and seq.late.ending in ("かった", "くなった")
        and seq.late.time in ("帰りには", "帰宅してから", "帰り道は")
        and account.endswith(seq.late.wording + "んですね。")
    ):
        # The sadness arose on the way home. The wish is what they
        # told us now, not a promise made earlier with someone else.
        missed = reason.endswith("会えなくなる") and re.fullmatch(
            r"また(?:会い|集まり)たい", wish
        )
        unheard = reason.endswith("話を聞いてもらえなかった") and re.fullmatch(
            r"(?:もう一度|また)(?:ゆっくり)?話したい", wish
        )
        if missed or unheard:
            return account + f"{wish}という今のお気持ちも、Emlisに伝わってきました。"
    if (
        _before_event(seq.early.time)
        and _after_event(seq.late.time) == "end"
        and seq.late.mood == "平穏"
        and re.fullmatch(_ENDING, reason)
        and account.endswith(seq.late.wording + "んですね。")
    ):
        # Relief belongs to the ending. What they want to try next is
        # independent and need not be an explanation of that relief.
        echo = "ほっとしました。" if seq.late.stem == "安心" else "安心しました。"
        return (
            account.removesuffix("んですね。")
            + "と聞いて、Emlisも"
            + echo
            + _wish_line(wish)
        )
    if seq.late.mood in ("喜び", "平穏") and seq.late.ending.endswith("た"):
        shared = re.fullmatch(
            r"(?:みんなで|一緒に|二人で|同僚と|友達と|仲間と)(話せた|演奏できた|練習できた)",
            reason,
        )
        solo = re.fullmatch(
            r"(?:今度は|次は)、?(?:一人で|自分から)(話し|演奏し|練習し)たい", wish
        )
        if (
            shared
            and solo
            and {"話せた": "話し", "演奏できた": "演奏し", "練習できた": "練習し"}[
                shared[1]
            ]
            == solo[1]
        ):
            if account.endswith("と聞いて、Emlisもうれしいです。"):
                return (
                    account.removesuffix("と聞いて、Emlisもうれしいです。")
                    + f"んですね。{wish}と聞けて、Emlisもうれしいです。"
                )
            return account + f"{wish}というお気持ち、Emlisも応援しています。"
    if present and seq.late.mood == "悲しみ" and seq.late.ending == "い":
        # Speaking and being heard belong to the same exchange. A
        # different object or a reported speaker does not qualify.
        speech = (
            re.search(r"(?:話|意見|発言)を(?:聞いてもらえ|聞いてくれ)なかった$", reason)
            and re.search(r"(?:話|発言|言葉)を(?:途中で)?遮られた$", prior)
            and re.fullmatch(
                r"(?:次は|今度は|もう一度|また)、?(?:最後まで|ゆっくり|きちんと)?(?:話し|伝え)たい",
                wish,
            )
        )
        reunion = reason.endswith(("会えなくなる", "会えない")) and re.fullmatch(
            r"また(?:会い|集まり)たい", wish
        )
        if speech or reunion:
            return account.removesuffix("いんですね。") + f"くて、{wish}んですね。"
    if present and seq.late.ending.endswith("いる"):
        # The writer named something they want to check themselves,
        # or said how they would like the work to be shared.
        check = re.fullmatch(
            r"(?:まずは?|最初に)、?([一-龥ァ-ヶー]{2,12})を(?:確認し|確かめ|調べ)たい",
            wish,
        )
        if (
            check
            and seq.late.mood == "平穏"
            and focus.startswith((check[1] + "を", check[1] + "が"))
        ):
            return account.removesuffix("いるんですね。") + f"いて、{wish}んですね。"
        task = re.fullmatch(
            r"(作業|仕事|業務)が(?:全部|すべて|全て)?回ってきた", reason
        )
        if (
            task
            and seq.late.mood == "怒り"
            and re.fullmatch(
                r"(?:みんな|皆|チーム|二人|一緒)で(?:分担し|分け)たい", wish
            )
        ):
            return (
                account.removesuffix("いるんですね。")
                + f"いて、その{task[1]}を{wish}んですね。"
            )
    if (
        seq.late.mood == "怒り"
        and reason.endswith("決まらなかった")
        and prior.endswith(("話を聞いてもらえた", "話を聞いてくれた", "話せた"))
        and re.fullmatch(r"(?:もう一度|また)、?(?:ゆっくり)?話したい", wish)
        and seq.late.time != "今は"
        and seq.late.ending in ("した", "った")
        and account.endswith("たんですね。")
    ):
        return (
            account.removesuffix("たんですね。") + f"て、今はそのことを{wish}んですね。"
        )
    if (
        seq.late.mood == "喜び"
        and re.fullmatch(_PERFORMED, reason)
        and re.search("曲[をが]", reason)
    ) and re.fullmatch(
        r"(?:(?:今度は|次は)、?)?(?:別の|他の|新しい|違う)曲(?:も弾き|にも?挑戦し)たい",
        wish,
    ):
        if seq.late.stem == "うれし" and seq.late.ending == "かった":
            return account + f"{wish}と聞いて、Emlisも楽しみになりました。"
        if (
            seq.late.stem == "楽し"
            and wish.endswith("弾きたい")
            and account.endswith("と聞いて、Emlisもうれしいです。")
        ):
            return (
                account.removesuffix("と聞いて、Emlisもうれしいです。")
                + f"んですね。{wish}という言葉からも、弾く楽しさが伝わってきます。"
            )
    if seq.late.stem == "楽し" and seq.late.ending in ("かった", "くなった"):
        target = re.fullmatch(
            r"(?:今度は|次は)、?(?:別の|他の|新しい)(問題|課題|曲|作品)にも?(?:挑戦し|取り組み)たい",
            wish,
        )
        if (
            target
            and account.endswith("と聞いて、Emlisもうれしいです。")
            and (
                re.search(target[1] + r"を(?:解け|作れ)た$", reason)
                or (
                    target[1] == "曲"
                    and re.search("曲[をが]", reason)
                    and re.fullmatch(_PERFORMED, reason)
                )
            )
        ):
            return (
                account.removesuffix("と聞いて、Emlisもうれしいです。")
                + f"んですね。{wish}という言葉からも、その楽しさが伝わってきます。"
            )


def _connected_close(seq, evidence, body):
    """Use links supplied across answers, never just a shared topic word."""
    # These two past reactions have explicit, different points in time.
    # Preserve each reason and any separate wish after the second reaction.
    if (
        evidence
        and seq.event.endswith("が終わった")
        and seq.early.time == "最初は"
        and seq.late.time in ("帰り道は", "帰ってからは")
        and seq.early.ending.endswith("た")
        and seq.late.ending.endswith("た")
        and seq.early.mood != seq.late.mood
    ):
        head, boundary, rest = body.partition(
            seq.early.wording + "んですね。" + seq.late.time
        )
        if boundary and "。" not in head:
            joined = (
                head
                + seq.early.wording
                + "けれど、"
                + seq.late.time
                + rest.lstrip("、")
            )
            if len(joined.partition("。")[0]) <= 78:
                body = joined
    if len(evidence) != 3 or not (wish := evidence[-1]["wish"]):
        return body
    if linked := _wish_in_context(seq, evidence, body):
        return _join_moments(seq, evidence, linked)
    later, earlier = evidence[:2]
    close = _wish_line(wish)
    if not body.endswith(close):
        return body
    account = body.removesuffix(close)
    focus = earlier["focus"] or ""
    reason = later["reason"] or ""
    # When a concern is what they chose to practise, reflect that choice,
    # without predicting the outcome or attributing relief to the practice.
    practice = re.fullmatch(r"(次は|今度は|これからは)、?(.+?)の練習をしたい", wish)
    if (
        focus
        and practice
        and (
            seq.early.time in ("最初は", "最初のうちは")
            or _before_event(seq.early.time)
        )
    ):
        topic = practice[2]
        action = focus.removesuffix("か")
        if (
            topic == "質疑応答"
            and action in ("質問に答えられる", "質問にうまく答えられる")
        ) or (
            action
            in (
                topic + "ができる",
                topic + "をうまくできる",
                topic + "を最後までできる",
            )
        ):
            if _before_event(seq.early.time):
                return (
                    account
                    + f"{practice[1]}、気がかりだった{topic}の練習ができるといいですね。"
                )
            return (
                account
                + f"{practice[1]}、最初に気がかりだった{topic}の練習をしたいんですね。"
            )
    # "Can I ...?" and "I want to ... more" refer to the same action.
    if (
        seq.late.mood == "喜び"
        and seq.late.time == "今は"
        and wish.startswith("もっと")
    ):
        for action in ("覚え", "教え", "伝え", "続け"):
            if focus.endswith(action + "られるか") and wish.endswith(action + "たい"):
                obj = focus[: -(len(action) + 4)]
                if len(obj) >= 2 and obj.endswith("を") and obj in wish:
                    return (
                        account
                        + f"{wish}という今のお気持ちを聞いて、Emlisもうれしいです。"
                    )
    # The next step is a wish expressed in the very same present concern.
    if (
        later["focus"]
        and seq.late.time == "今は"
        and not seq.late.ending
        and wish.startswith(("まず", "最初に"))
        and account.endswith("なんですね。")
    ):
        return (
            account.removesuffix("なんですね。")
            + f"な中で、{wish}と思っているんですね。"
        )
    # Repeat participation matters here. Keep the person's wish separate
    # from our response, and don't imply that the group has plans to meet.
    if seq.late.mood == "悲しみ":
        group = re.fullmatch(
            r"(みんな|仲間|友人|友達|同僚)(で|と)(練習|演奏|合唱|勉強|活動)する時間がなくなる",
            reason,
        )
        if group and re.fullmatch(
            r"また" + group[1] + r"(?:で|と)(?:演奏|練習|合唱|勉強|活動)したい", wish
        ):
            return (
                account
                + f"{wish}という言葉からも、一緒に過ごした時間を大切に思う気持ちが伝わってきます。"
            )
        if (
            reason.endswith("一緒に働けない")
            and earlier["reason"] in ("お礼を伝えられた", "お礼を言えた")
            and (
                person := re.fullmatch(
                    r"(先輩|後輩|同僚|上司|先生)と(?:もう)?一緒に働けない", reason
                )
            )
            and wish == person[1] + "に手紙を書きたい"
        ):
            return account + f"お礼を伝えたあとも、{wish}と思っているんですね。"
    return body


def receive(source, draft):
    reading = _material(source)
    if not reading:
        return
    seq, evidence, earlier = reading
    body = _compose(seq, evidence)
    if not _try_point(seq):
        body = _connected_close(seq, evidence, body)
    if earlier:
        body = _with_history(seq, earlier, body)

    # Keep fluent joins, never let a change of subject, tense or degree pass.
    def plain(s):
        return (
            re.sub(r"[\s、，]", "", s)
            .replace("嬉し", "うれし")
            .replace("のですね。", "んですね。")
            .replace("けど", "けれど")
        )

    candidate = body
    if draft and _try_point(seq):
        # Keep a polite equivalent only in the writer's own attendance
        # clause. A change in voice elsewhere could reverse the actor.
        title = _participation_title(seq)
        if title and "参加した" in title and body.startswith(title):
            honorific = title.replace("参加した", "参加された", 1)
            if draft.strip().startswith(honorific):
                candidate = honorific + body[len(title) :]
        draft = re.sub(r"Emlis[ 　]+(?=[のにはもが])", "Emlis", draft)
    if (
        draft
        and plain(draft) == plain(candidate)
        and (reading[1] or draft.count("。") <= 2)
    ):
        return draft.strip()
    return body


def chart(current, reply, comparison, score):
    """Refer to the earlier selection, not to an invented earlier event."""
    seq = read(current)
    if (
        not seq
        or comparison.get("previous_day_id")
        or "先に書" in reply
        or "前日" in reply
        or comparison["current"]
        != {d["type"]: d["strength"] for d in current["emotion_details"]}
    ):
        return
    now, before = comparison["current"], comparison["previous"]
    if (
        not before
        or not before.keys() <= now.keys()
        or any(x not in score for x in before.values())
    ):
        return
    terms = {
        "平穏": "気持ちが穏やか",
        "怒り": "怒りが強かった",
        "喜び": "喜びが強かった",
        "不安": "不安が強かった",
        "悲しみ": "悲しみが強かった",
    }
    changed = [
        m.mood
        for m in (seq.early, seq.late)
        if m.mood in before and now[m.mood] != before[m.mood]
    ]
    if not changed:
        return
    previous = "この日、先に書いてくれたとき" if comparison["same_day"] else "前日"

    def stronger(label):
        return score[now[label]] > score[before[label]]

    if (
        seq.early.time == "前半は"
        and set(changed) == {"不安", "喜び"}
        and stronger("喜び") != stronger("不安")
    ):
        when = "ひとつ前の記録" if comparison["same_day"] else "前日の記録"
        shift = (
            "不安が小さく、喜びが大きかった"
            if stronger("喜び")
            else "喜びが小さく、不安が大きかった"
        )
        return reply + "\n\n" + f"{when}よりも、今回は{shift}んですね。"
    if len(changed) == 2 and stronger(changed[0]) != stronger(changed[1]):
        more, less = sorted(changed, key=stronger, reverse=True)
        if "平穏" in changed:
            other = more if less == "平穏" else less
            when, contrast = (
                (previous, "今回") if less == "平穏" else ("今回", previous)
            )
            return (
                reply
                + "\n\n"
                + f"{when}のほうが気持ちは穏やかで、{other}は{contrast}のほうが強かったんですね。"
            )
        phrase = terms[more].removesuffix("かった") + "くて"
        latter = terms[less]
        return (
            reply
            + "\n\n"
            + f"今回のほうが{phrase}、{previous}のほうが{latter}んですね。"
        )
    names = {
        "怒り": "怒り",
        "喜び": "喜び",
        "悲しみ": "悲しみ",
        "平穏": "穏やかな気持ち",
        "不安": "不安",
    }
    feelings = "も".join(names[label] for label in changed)
    subject = feelings + ("も" if len(changed) > 1 else "は")
    if stronger(changed[0]):
        line = f"{previous}に比べて、{subject}今回のほうが強かったんですね。"
    else:
        line = f"{subject}今回よりも、{previous}のほうが強かったんですね。"
    return reply + "\n\n" + line


def active_repair(scene, answers, spans):
    """A correction is local to one answer. Keep source references to both parts."""
    if (
        not scene
        or scene.reflection != "mixed_relief"
        or scene.task_verb != "sequence"
        or len(spans) != 2
        or not answers
    ):
        return
    matched = rows(scene, answers)
    if not matched or not matched[-1].start() or matched[-1]["unknown"]:
        return
    raw = answers[-1].strip().rstrip("。．.！!")
    repair = _REPAIR.fullmatch(raw)
    if (
        not repair
        or repair["first"] != spans[0].raw_text
        or not raw.endswith(spans[1].raw_text)
    ):
        return
    if not re.fullmatch(
        _REPAIR_MARKER + r"\s*" + re.escape(repair["last"]),
        spans[-1].raw_text,
    ):
        return
    return matched[-1].re.fullmatch(
        spans[-1].raw_text, len(spans[-1].raw_text) - len(repair["last"])
    )
