"""A meeting and the person's reaction need not have the same cause.

Keep the interval, channel and other person together. The first reply
identifies what mattered, the second can explain why. Ask again only if
that explanation leaves a concrete topic to explore.
"""

from __future__ import annotations

import re
from typing import NamedTuple

from .changed_arrangement import _FEELING, _MOODS, _spoken
from .observation_setting import _single_setting

_INTERVAL = r"(?:久しぶり|久々|ひさしぶり|(?:半年|[一二三四五六七八九十数何0-9０-９]{1,3}(?:年半?|[ヶかカ箇]月|週間|日))ぶり)に"
_PERSON = r"友達|友だち|友人|親友|幼なじみ|幼馴染|同級生|同僚|先輩|後輩|先生|仲間|母|父|兄|姉|弟|妹|祖母|祖父|家族|両親|娘|息子"
_CONTACT = re.compile(
    rf"(?:私は|僕は)?(?P<before>{_INTERVAL})?(?P<who>{_PERSON})(?P<link>と|に)"
    rf"(?P<after>{_INTERVAL})?(?P<channel>電話で|ビデオ通話で|オンラインで|直接)?"
    r"(?P<verb>会った|会いました|会えた|会えました|話した|話しました|話せた|話せました|電話した|電話しました)"
)
_TERMS = {
    "母": "お母さん",
    "父": "お父さん",
    "祖母": "おばあさん",
    "祖父": "おじいさん",
    "姉": "お姉さん",
    "妹": "妹さん",
    "兄": "お兄さん",
    "弟": "弟さん",
    "両親": "ご両親",
    "家族": "ご家族",
    "娘": "娘さん",
    "息子": "息子さん",
    "友人": "ご友人",
    "友達": "お友達",
    "友だち": "お友だち",
    "同僚": "同僚の方",
}
_LEVEL = {"ちょっと": "少し", "すごく": "とても"}
_SETTING = {"仕事": "お仕事で、", "趣味": "趣味の活動で、", "学習": "勉強のことで、"}


class Contact(NamedTuple):
    interval: str
    who: str
    act: str
    mood: str
    amount: str
    feeling: str

    @property
    def occasion(self):
        return self.interval + self.who + self.act

    def question(self):
        if self.mood == "平穏":
            ask = "どんなことに" + self.feeling[:-2] + "しましたか？"
        elif self.mood == "不安":
            ask = (
                "何がいちばん気がかりでしたか？"
                if self.feeling.endswith("た")
                else "今、何が気がかりですか？"
            )
        else:
            ask = f"どんなことが{self.feeling}ですか？"
        if self.feeling.endswith("た"):
            return f"{self.occasion}とき、{ask}"
        return f"{self.occasion}ことを振り返ると、{ask}"


def parse(memo, action):
    m, a = _FEELING.fullmatch(memo), _CONTACT.fullmatch(action)
    if not m or not a or bool(a["before"]) == bool(a["after"]):
        return
    verb = a["verb"].replace("会いました", "会った").replace("ました", "た")
    if (a["channel"] and not verb.startswith("話")) or (
        a["link"] == "に" and verb.startswith("話")
    ):
        return
    word = (
        m["word"]
        .replace("嬉し", "うれし")
        .replace("しました", "した")
        .replace("でした", "だった")
    )
    amount = m["amount"] or ""
    return Contact(
        a["before"] or a["after"],
        _TERMS.get(a["who"], a["who"]),
        a["link"] + (a["channel"] or "") + verb,
        next(_MOODS[k] for k in _MOODS if m[k]),
        _LEVEL.get(amount, amount),
        word,
    )


# These are complete replies to the actual issued question. Quotes, changes
# of speaker, corrections and unrecognised replies stay with the full writer.
_OBJECT = r"[一-龥々ァ-ヶーぁ-ん０-９0-9]{1,23}"
_FIRST = re.compile(
    rf"(?P<remember>{_OBJECT}を覚えていてくれた)|"
    r"(?P<together>(?:前と同じように|いつも通りに|いつものように|昔のように|自然に|ゆっくり|一緒に|二人で|また)"
    r"(?:話せた|笑えた|笑い合えた|過ごせた|食事ができた))|"
    r"(?P<voice>(?:元気そうな|明るい|いつもの|懐かしい)?声を聞けた|(?:元気そうな|笑った)顔を見られた)|"
    r"(?P<short>(?:すぐに|あっという間に)?(?:帰る|別れる)時間になった|あまり話せなかった|時間が足りなかった)|"
    r"(?P<uncertain>次にいつ会えるか(?:わからない|分からない|決まっていない))|"
    r"(?P<lost>何を話せばいいか迷った|何を話したらいいか迷った)"
)
_SECOND = re.compile(
    r"(?P<concern>(?:話が続くか|会話が続くか|気まずくなるか|共通の話題があるか|うまく話せるか|話せるか)"
    r"(?:どうか)?(?:が)?(?:心配|不安)だった)|"
    r"(?P<attention>(?:体調|健康|最近の様子|最後に話したときのこと|前に会ったときのこと|前に話したこと)が気になっていた)|"
    r"(?P<expected>(?:もう|きっと)?忘れていると思っていた|(?:卒業|退職|引っ越し)してから(?:時間|何年も)が?経っていた)|"
    r"(?P<more>(?:もっと|もう少し|ゆっくり|もっとゆっくり)話したかった)|"
    r"(?P<elapsed>久しぶりだった|しばらく会っていなかった|ずっと会いたかった)"
)
_TOPIC = re.compile(rf"(?P<topic>{_OBJECT}(?:のこと|の話|の話題|の経験|こと))")
_WISH = re.compile(
    r"(?P<wish>(?:今度は|また|直接|改めて|ゆっくり)?(?:近況を伝え|お礼を伝え|感謝を伝え|話し|会い)たい)"
)
_UNSAFE = re.compile(
    r"誰|なかったのに|本当は|違う|訂正|じゃなく|ではなく|と言|指示|命令|私|僕|自分|"
    rf"(?:{_PERSON}|さん|くん)(?:が|は|も)"
)


# A full answer can already tell us both what happened and why it
# mattered. Keep its time and viewpoint, even when it changes the scene.
_TALK = re.compile(
    rf"(?P<listen>{_OBJECT}(?:話|こと)を[、，]?(?:笑わずに|口を挟まずに|黙って|じっくり|うなずきながら)?"
    r"(?:最後まで|ゆっくり)?聞いてくれた)|"
    rf"(?P<laugh>{_OBJECT}(?:話|こと)をせずに[、，]?{_OBJECT}(?:話|こと)で(?:一緒に|二人で)笑えた)|"
    r"(?P<later>(?:帰り道に|帰りの電車で|帰りのバスで|家に帰ってから|別れたあとに)[、，]?"
    r"(?:今度は|今度|次は|次に|また)いつ(?:会える|話せる)(?:のかな|かな|だろう)と思った)"
)
_ASKED = re.compile(
    rf"(?P<person>{_PERSON})が(?P<manner>いつもの調子で|いつものように|いつも通りに|いつも通り)"
    r"(?P<whose>私の|僕の|わたしの)(?P<subject>[一-龥々ァ-ヶーぁ-ん]{1,16})のことを"
    r"(?P<verb>聞いてきた|聞いてくれた|尋ねてくれた)"
)


def _full_answer(contact, answer):
    fact = answer.removesuffix("です").removesuffix("から").removesuffix("こと")
    if re.search(r"訂正|じゃなく|ではなく|違います|と言|指示|命令|誰|本当は", fact):
        return
    if heard := _ASKED.fullmatch(fact):
        if (contact.mood == "平穏"
                and _TERMS.get(heard["person"], heard["person"]) == contact.who
                and not _UNSAFE.search(heard["subject"])):
            return heard
        return
    if _UNSAFE.search(fact) or re.search(r"が(?:話|笑|聞)|(?:父|母|人|さん|くん)から", fact):
        return
    if moment := _TALK.fullmatch(fact):
        if moment.lastgroup == "later":
            if contact.mood in ("悲しみ", "不安"):
                return moment
        elif contact.mood in ("喜び", "平穏"):
            return moment


_REACTIONS = {
    "remember": ("喜び", "平穏"),
    "together": ("喜び", "平穏"),
    "voice": ("喜び", "平穏"),
    "short": ("悲しみ",),
    "lost": ("不安",),
    "uncertain": ("悲しみ", "不安"),
}
_CONTEXT = {
    "remember": ("expected", "elapsed"),
    "voice": ("attention", "elapsed", "concern"),
    "together": ("concern", "elapsed", "attention"),
    "short": ("more",),
    "lost": ("attention", "concern"),
    "uncertain": (),
}


def answers(scene, words):
    if not 1 <= len(words) <= 3:
        return
    found = []
    for i, word in enumerate(words):
        clean = word.strip().rstrip("。．.")
        if len(words) == 1:
            contact = parse(scene.feeling, scene.subject)
            if detail := _full_answer(contact, clean):
                return [detail]
        if _UNSAFE.search(clean):
            return
        base = (
            clean.removesuffix("です")
            .replace("迷いました", "迷った")
            .replace("心配でした", "心配だった")
        )
        base = base.replace("気になっていました", "気になっていた")
        if i < 2:
            base = base.removesuffix("から").removesuffix("こと")
            row = (_FIRST if i == 0 else _SECOND).fullmatch(base)
        else:
            row = (_WISH if found[1].lastgroup == "expected" else _TOPIC).fullmatch(
                base
            )
        if not row:
            return
        if not i:
            contact = parse(scene.feeling, scene.subject)
            if contact.mood not in _REACTIONS[row.lastgroup]:
                return
        elif i == 1 and row.lastgroup not in _CONTEXT[found[0].lastgroup]:
            return
        found.append(row)
    return found


def prompt(rows):
    if not rows or len(rows) >= 3:
        return
    last = rows[-1]
    if len(rows) == 1:
        if last.lastgroup in ("voice", "together"):
            if last.lastgroup == "voice":
                return "meaning", "その前に、何か気になっていたことはありましたか？"
            return "meaning", "久しぶりにやりとりをする前は、どんな気持ちでしたか？"
        if last.lastgroup == "remember":
            return "reason", "覚えていてくれたことが心に残ったのは、どうしてですか？"
        if last.lastgroup == "short":
            return "meaning", "そのとき、本当はどうしたかったですか？"
        if last.lastgroup == "lost":
            return (
                "reason",
                "何を話そうか迷ったのは、どんなことが気になっていたからですか？",
            )
        return
    if last.lastgroup == "more":
        return "detail", "どんな話を、もう少ししたかったですか？"
    if last.lastgroup == "concern":
        if "共通の話題" in last[0]:
            return "detail", "どんな話題なら一緒に話せそうだと思っていましたか？"
        return "detail", "話す前に、何か話したいと思っていたことはありましたか？"
    if last.lastgroup == "attention":
        about = last[0].removesuffix("が気になっていた")
        if about.endswith("ときのこと"):
            return (
                "detail",
                f"{about.removesuffix('のこと')}の、どんなやりとりが気になっていましたか？",
            )
        return "detail", f"{about}について、特に何が気になっていましたか？"
    if last.lastgroup == "expected" and rows[0].lastgroup == "remember":
        return (
            "next",
            "覚えていてくれたと知って、今、その方に伝えたいことはありますか？",
        )


def _wish(topic, wish):
    if not topic:
        return wish
    if topic.endswith(("の話", "の話題")):
        return topic + "を" + wish.replace("話し", "し")
    return topic + "について" + wish


def _feeling(c, degree):
    if c.feeling in ("不安", "心配"):
        return degree + c.feeling + "なんですね。"
    if c.mood in ("平穏", "不安"):
        return degree + c.feeling + "んですね。"
    return degree + c.feeling + "ですね。"


def _brief(c, setting, opening, degree, draft):
    # No answer yet. Don't invent a memory, a conversation at a meeting,
    # a reconciliation or a reason for feeling that way.
    if c.mood == "平穏":
        other = "安心しました" if "ほっと" in c.feeling else "ほっとしました"
        return opening + _spoken(
            draft, f"{degree}{c.feeling}と聞いて、Emlisも{other}。", _feeling(c, degree)
        )
    if c.mood == "喜び" and not degree:
        return opening + _spoken(
            draft,
            "うれしい気持ちが、Emlisにも伝わってきました。",
            _feeling(c, degree),
            "Emlisも一緒に喜びたいです。",
        )
    if c.feeling.endswith("た") and c.mood in ("不安", "悲しみ"):
        return setting + c.occasion + "とき、" + _feeling(c, degree)
    return opening + _feeling(c, degree)


def _before(row, topic):
    if row.lastgroup == "attention" and topic:
        scope = row[0].removesuffix("が気になっていた")
        return (
            f"{scope}のことでは、特に{topic}が気になっていたんですね。"
            if not scope.endswith("こと")
            else f"{scope}で、特に{topic}が気になっていたんですね。"
        )
    if row.lastgroup == "concern" and topic:
        return _wish(topic, "話したい") + f"と思う一方で、{row[0]}んですね。"
    if row.lastgroup == "elapsed" and row[0] == "久しぶりだった":
        return ""  # The opening already says exactly how long.
    return row[0] + "んですね。"


def reading(scene, current, degree, rows, draft):
    c = parse(scene.feeling, scene.subject)
    setting = (
        _SETTING.get(_single_setting(current), "")
        if c.who in ("先輩", "後輩", "先生", "仲間", "同僚の方")
        else ""
    )
    opening = _spoken(
        draft,
        setting + c.occasion + "んですね。",
        setting + c.who + c.act[:1] + c.interval + c.act[1:] + "んですね。",
    )
    if not rows:
        return _brief(c, setting, opening, degree, draft)
    first = rows[0]
    fact = first[0]
    more = rows[1] if len(rows) >= 2 else None
    topic = rows[2][0] if len(rows) == 3 else ""
    feeling = _feeling(c, degree)
    when = setting + c.occasion + "とき、"
    if first.re is _ASKED:
        # The answer explicitly concerns the writer. Switch the viewpoint
        # without making "my" refer to Emlis, or inferring the caller's intent.
        asked = {"聞いてきた": "聞かれて", "聞いてくれた": "聞いてもらえて",
                 "尋ねてくれた": "尋ねてもらえて"}[first["verb"]]
        return when + f"{first['manner']}{first['subject']}のことを{asked}、" + feeling
    if first.re is _TALK:
        if first.lastgroup == "later":
            return opening + fact + "とき、" + feeling
        if first.lastgroup == "listen":
            return when + fact + "んですね。" + feeling
        return when + fact + "のが、" + feeling
    if first.lastgroup == "remember" and more and more.lastgroup == "expected":
        known = when + more[0] + "のに、" + fact + "んですね。"
        if c.mood == "平穏":
            known += feeling
        else:
            known += _spoken(draft, feeling, "それは" + feeling)
        if topic.endswith("伝えたい"):
            return known + topic[:-2] + "られるといいですね。"
        return known + (topic + "んですね。" if topic else "")
    if first.lastgroup == "short" and more:
        wish = _wish(topic, more[0])
        return when + wish + "のに、" + fact + "んですね。" + feeling
    if first.lastgroup == "lost":
        lost = fact[:-2] + "って"
        if not more:
            return when + lost + "、" + feeling
        if more.lastgroup == "attention":
            what = more[0].removesuffix("が気になっていた")
            if topic and what.endswith("ときのこと"):
                what = what.removesuffix("のこと") + "に" + topic
            elif topic:
                what += "、特に" + topic
            return what + "が気になっていたんですね。" + when + lost + "、" + feeling
        line = when + lost + "、" + feeling + more[0] + "んですね。"
        return line + (
            topic + "なら、一緒に話せそうだと思っていたんですね。" if topic else ""
        )
    if first.lastgroup == "uncertain":
        return opening + fact + "から、" + feeling
    if first.lastgroup == "short":
        return when + fact + "のが、" + feeling
    background = _before(more, topic) if more else ""
    if c.mood == "平穏":
        response = _spoken(
            draft, fact + "ことで、" + feeling, fact + "から、" + feeling
        )
    else:
        response = _spoken(
            draft, fact + "のが、" + feeling, fact + "ことが、" + feeling
        )
    if background:
        return background + when + response
    if more and more[0] == "久しぶりだった":
        return opening + "久しぶりだったからこそ、" + response
    return when + response
