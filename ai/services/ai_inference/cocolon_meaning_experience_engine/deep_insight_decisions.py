"""Separate an author's effective decision from earlier notes and other speakers."""
from dataclasses import dataclass
import re

from .deep_insight_consultations import _PERSON, _SELF, _TOPIC, _WHY


_AGAIN = r"(?:もう一度|もう一回|再び|改めて)"
_ASK = re.compile(
    rf"(?:(?:その後|続いて)、?)?(?P<lead>{_AGAIN}、?)?(?P<self>{_SELF})?(?P<person>{_PERSON})に(?P<topic>{_TOPIC})"
    rf"(?:について|の)(?P<again>{_AGAIN})?相談を?した")
_PARTICIPATION = r"(?:参加(?:する|しない)|参加を見送る)(?:と決めた|ことにした)"
_ACTION = rf"(?:{_PARTICIPATION}|{_TOPIC}を(?:選んだ|(?:使う|借りる|選ぶ)と決めた))"
_CHOICE = re.compile(
    rf"(?P<reason>{_WHY})?(?P<self>{_SELF})?(?P<start>最初から|初めから)?(?P<act>{_ACTION}|"
    r"(?:参加(?:する|しない)|参加を見送る)と決めていた)")
_ERROR = re.compile(rf"「(?P<act>{_ACTION})」と書いたのは(?:誤り|間違い)だった")
_LABEL = re.compile(r"([ぁ-んァ-ヶ一-龥々ーA-Za-z]{1,12})[：:]")
_ME = {"私", "わたし", "僕", "ぼく", "俺"}
_DIALOGUE = re.compile(
    rf"(?P<topic>{_TOPIC})の相談で、?「(?P<lines>[^「」]+)」"
    r"(?:と(?:二人が|みんなで)?話した)?(?:。(?P<after>[^。]+))?。?")
_REVOKED = re.compile(r"」と書いたのは(?:誤り|間違い)|と書いたが[、， ]*訂正")


@dataclass(frozen=True)
class Decision:
    quote: str
    act: str
    question: str
    kind: str
    context: tuple[str, ...]
    reason: str

    def sibling_status(self, text):
        """Only the same record's other field can extend this reading."""
        if re.search(r"訂正|撤回|ではなく|取り消|誤り|間違い|未定|決めていない", text):
            return "quote_unbound"
        target = re.escape(self.act)
        if self.kind == "記録の書き間違い":
            target = r"(?:最初から|初めから)?" + re.escape(re.sub(r"^(?:最初から|初めから)", "", self.act))
        for line in text.strip().strip("。").split("。"):
            if re.fullmatch(rf"(?:{_SELF}{_WHY}|{_WHY}{_SELF}){target}", line):
                return "known_reason"
            if re.fullmatch(rf"(?:{_SELF})?{target}(?:のは|理由は)、?[^。]{{2,40}}から(?:だ|です)?", line):
                return "known_reason"
            if re.fullmatch(r"理由は、?[^。]{2,40}から(?:だ|です)?", line):
                # With two decisions an unlabelled reason can belong to either.
                return "quote_unbound"
        return None

    def review(self):
        if self.kind == "話者別の発言":
            fields = {"ほかの話者の発言": list(self.context)}
        elif self.kind == "記録の書き間違い":
            fields = {"相談した記述": list(self.context[:-1]), "誤記として取り消した記述": self.context[-1]}
        else:
            fields = {"判断前の経緯": list(self.context)}
        return {**fields, "本人の判断": self.quote, "判断の理由": [self.reason] if self.reason else []}


def _repeated(rows):
    if len(rows) not in (4, 5) or not (first := _ASK.fullmatch(rows[0])):
        return None
    if not first["self"] or first["again"] or first["lead"] or not (last := _CHOICE.fullmatch(rows[-1])):
        return None
    mistake = _ERROR.fullmatch(rows[-2])
    if mistake:
        if len(rows) != 4 or not last["start"] or not last["act"].endswith("と決めていた"):
            return None
        repeat, kind = rows[1], "記録の書き間違い"
        earlier = mistake["act"]
    else:
        if (not (old := _CHOICE.fullmatch(rows[1])) or old["start"] or last["start"]
                or old["act"].endswith("決めていた") or last["act"].endswith("決めていた")):
            return None
        if len(rows) == 5 and rows[3] not in {"訂正", "訂正します"}:
            return None
        repeat, kind = rows[2], "訂正後の判断" if len(rows) == 5 else "再相談後の判断"
        earlier = old["act"]
    again = _ASK.fullmatch(repeat)
    if not again or bool(again["lead"]) == bool(again["again"]):
        return None
    person, topic = first["person"], first["topic"]
    if (person, topic) != (again["person"], again["topic"]):
        return None
    act = last["act"]
    if act.startswith("参加") or earlier.startswith("参加"):
        if not (act.startswith("参加") and earlier.startswith("参加")):
            return None
        if act.startswith("参加する") == earlier.startswith("参加する"):
            return None
    elif act == earlier or act.partition("を")[2] != earlier.partition("を")[2]:
        return None
    if mistake:
        lead = f"{person}に相談した{topic}" + ("に" if act.startswith("参加す") else "について")
        question = f"{lead}、{last['start']}{act}のはなぜですか？"
    else:
        link = "への" if act.startswith("参加を") else ("に" if act.startswith("参加") else "について、")
        question = f"{person}にもう一度相談したあと、{topic}{link}{act}のはなぜですか？"
    return Decision(rows[-1], (last["start"] or "") + act, question, kind, tuple(rows[:-1]), last["reason"] or "")


def _dialogue(match):
    lines = tuple(s.strip() for s in re.split(r"[。\n／/]", match["lines"]) if s.strip())
    own = []
    if len(lines) < 2:
        return None
    others = []
    for line in lines:
        label = _LABEL.match(line)
        if not label or _LABEL.search(line, label.end()) or not line[label.end():].strip():
            return None
        if label[1] in {"誰か", "誰", "不明"}:
            return None
        if label[1] in _ME:
            own.append(line[label.end():].strip())
        else:
            others.append(line)
    if match["after"]:
        own.append(match["after"])
    if len(own) != 1 or not others or not (last := _CHOICE.fullmatch(own[0])):
        return None
    if match["after"] and not last["self"]:
        return None
    if last["start"] or last["act"].startswith("参加"):
        return None
    act = last["act"]
    question = f'{match["topic"]}の相談で、あなたが{act}のはなぜですか？'
    return Decision(own[0], act, question, "話者別の発言", tuple(others), last["reason"] or "")


def decision(text):
    if "相談" not in text:
        return None
    if quoted := _DIALOGUE.fullmatch(text):
        return _dialogue(quoted)
    if text.count("相談") >= 2:
        return _repeated([s.strip() for s in text.split("。") if s.strip()])
    return None


def protected(text, quote):
    """Reject ambiguous, superseded or unattributed fragments before writing."""
    if "「" in text or "『" in text:
        dialogue = bool(_LABEL.search(text)) or text.count("「") + text.count("『") > 1
        if dialogue and (any(quote in group[1] for group in re.finditer(r"[「『]([^「」『』]*)[」』]", text))
                         or ("相談" in text and re.search(r"決め|選んだ", quote))):
            return True
    if _REVOKED.search(text):
        return True
    if text.count("相談") >= 2 and re.search(r"決め|ことにした|選んだ", text):
        return bool(re.search(rf"{_AGAIN}|訂正|取り消|間違い", text))
    return False
