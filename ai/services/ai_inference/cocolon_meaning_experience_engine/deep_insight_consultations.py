"""Bind a personal consultation or listening action to its stated topic and counterpart."""
from dataclasses import dataclass, replace
import re


_PERSON = r"友人|友達|友だち|親友|同僚|先輩|後輩|上司|先生|同級生|パートナー|祖父|祖母|父|母|兄|姉|弟|妹"
_TOPIC = r"[一-龥々ァ-ヴー]{1,12}(?:の[一-龥々ァ-ヴー]{1,10})?"
_SELF = r"(?:私|わたし|僕|ぼく|俺)[はが]、?"
_WHY = r"[^。！？!?、，,\n]{2,40}(?:たので|たから|たくて)、?"
_AUTHOR = rf"(?:{_SELF}(?P<reason>{_WHY})?|(?P<before>{_WHY}){_SELF})"
_JOIN = r"(?:(?:その後|次に|今度は|続いて|それから)、?)?"
_RECEIVED = re.compile(
    rf"{_JOIN}(?P<person>{_PERSON})から(?P<topic>{_TOPIC})(?:について|の)相談"
    r"(?:された|を受けた|され、|を受け、)")
_ACT = (r"(?P<act>(?:最後まで|黙って|じっくり|ゆっくり|静かに)?話を聞いた|"
        r"助言を控えた|アドバイスを控えた|自分の意見を伝えた)")
_LISTEN = re.compile(_AUTHOR + _ACT)
_ASKED = re.compile(
    rf"{_JOIN}{_AUTHOR}(?P<person>{_PERSON})に(?P<topic>{_TOPIC})(?:について|の)相談を?した")
_RETURN_SCENE = (
    rf"{_JOIN}(?P<topic>{_TOPIC})の話(?:題)?に戻(?:って|り|ったとき)、?{_SELF}"
    rf"(?P<person>{_PERSON})に(?P<again>もう一度|再び|改めて)?相談を?した")
_RETURN = re.compile(_RETURN_SCENE)
_RETURN_SIGNAL = re.compile(r"話(?:題)?に戻|(?:さっき|先ほど|前)の話|話を戻")
_REASON_END = r"(?:のは|理由は)、?[^。！？!?、，,\n]{2,40}たから(?:です|だ)?"
_RETURN_EXPLANATION = re.compile(_RETURN_SCENE + _REASON_END)
_RESUMED_REASON = re.compile(
    rf"{_JOIN}(?P<topic>{_TOPIC})の話(?:題)?に戻(?:って|り|ると)、?(?:{_SELF})?"
    rf"(?:(?:(?P<person>{_PERSON})に)?相談を?した(?:のは|理由は)、?)?"
    r"(?!.*(?:相談|電話|メール|LINE|したのは))[^。！？!?、，,\n]{2,40}たから(?:です|だ)?")
_COUNT = r"[一二三四五六七八九十0-9０-９]+(?:回|通|度)(?!目)"
_CHANNEL = r"(電話|メール|LINE)"
_CONTACT_GROUP = re.compile(rf"{_COUNT}の?{_CHANNEL}|{_CHANNEL}を?{_COUNT}")
_CONTACT_RETURN = re.compile(
    r"(?:電話|メール|LINE)(?:の話(?:題)?に戻|に話を戻)|(?:前の|その)話に戻")
_EXPLANATION = re.compile(
    rf"(?:{_SELF})?(?P<person>{_PERSON})に(?P<topic>{_TOPIC})(?:について|の)相談を?した{_REASON_END}")
_LISTEN_EXPLANATION = re.compile(
    rf"(?:{_SELF})?(?P<person>{_PERSON})から(?P<topic>{_TOPIC})(?:について|の)相談"
    rf"(?:された|を受けた)とき、?(?:{_SELF})?{_ACT}{_REASON_END}")
_UNCERTAIN = re.compile(r"たぶん|多分|おそらく|訂正|取り消|撤回|ではなく|勘違い|間違|かもしれ|らしい")


@dataclass(frozen=True)
class Consultation:
    person: str
    topic: str
    act: str
    quote: str
    scene: str
    reason: str = ""
    returned: bool = False

    @property
    def key(self):
        return self.person, self.topic, self.act, self.returned

    def question(self):
        if self.returned:
            return f"{self.topic}の話に戻ったとき、どうして{self.person}に{self.act}のですか？"
        if self.act == "相談した":
            return f"{self.topic}について、どうして{self.person}に相談したのですか？"
        return f"{self.person}から{self.topic}について相談されたとき、どうして{self.act}のですか？"

    def review(self):
        return {"相手": self.person, "話題": self.topic, "本人の行動": self.act,
                "actions": [self.scene], "reasons": [self.reason] if self.reason else []}


def _sentences(text):
    return [s.strip() for s in re.split(r"[。\n\r]", text) if s.strip()]


def turns(text):
    if "相談" not in text:
        return ()
    rows = _sentences(text)
    result = []
    for i, row in enumerate(rows):
        if match := _ASKED.fullmatch(row):
            result.append(Consultation(match["person"], match["topic"], "相談した", row, row,
                                       row if match["reason"] or match["before"] else ""))
        elif match := _RETURN.fullmatch(row):
            if any((t.person, t.topic, t.act) == (match["person"], match["topic"], "相談した") for t in result):
                result.append(Consultation(match["person"], match["topic"], (match["again"] or "") + "相談した",
                                           row, row, returned=True))
        elif match := _RECEIVED.match(row):
            rest = row[match.end():]
            if rest:
                if not match[0].endswith("、"):
                    continue
                action, quote, scene = rest, row, row
            else:
                if i + 1 == len(rows) or (i and _RECEIVED.fullmatch(rows[i - 1])):
                    continue
                action = quote = rows[i + 1]
                scene = row + "。" + action
            if own := _LISTEN.fullmatch(action):
                result.append(Consultation(match["person"], match["topic"], own["act"], quote, scene,
                                           quote if own["reason"] or own["before"] else ""))
    return tuple(result)


def consultation_for(text, quote, extra=""):
    if "相談" not in text:
        return None
    entries = turns(text)
    current = [t for t in entries if t.quote == quote]
    if len(current) != 1:
        return None
    turn, = current
    if turn.reason or sum(t.key == turn.key for t in entries) != 1:
        return turn
    # The action and the explanation may be in two fields of the
    # same record. A matching topic alone is not a matching action.
    for other in turns(extra):
        if other.key == turn.key and other.reason and not _UNCERTAIN.search(other.reason):
            return replace(turn, reason=other.reason)
    for field in (text, extra):
        for row in _sentences(field):
            # A resumed explanation refers back to a named topic. Only a
            # unique consultation can inherit its missing participant.
            if (not turn.returned and turn.act == "相談した" and (why := _RESUMED_REASON.fullmatch(row))
                    and why["topic"] == turn.topic and why["person"] in (None, turn.person)
                    and not _UNCERTAIN.search(row)):
                return replace(turn, reason=row)
            if turn.returned:
                why = _RETURN_EXPLANATION.fullmatch(row)
            else:
                why = _EXPLANATION.fullmatch(row) or _LISTEN_EXPLANATION.fullmatch(row)
            if why and not _UNCERTAIN.search(row):
                act = why.groupdict().get("act") or (why.groupdict().get("again") or "") + "相談した"
                key = why["person"], why["topic"], act, turn.returned
                if key == turn.key:
                    return replace(turn, reason=row)
    return turn


def ambiguous_consultation(text, sentence):
    # A later explanation of one call or message cannot safely be
    # assigned to a particular occurrence of a grouped, unindexed act.
    if (group := _CONTACT_GROUP.search(sentence)) and _RETURN_SIGNAL.search(text):
        channel = group[1] or group[2]
        if any(_CONTACT_RETURN.search(row) and (channel in row or "その話" in row or "前の話" in row)
               for row in _sentences(text)):
            return True
    if "相談" not in text:
        return False
    entries = turns(text)
    selected = [t for t in entries if t.quote == sentence]
    if selected:
        turn = selected[0]
        if (turn.act == "相談した" and sum(t.topic == turn.topic for t in entries) > 1
                and any((why := _RESUMED_REASON.fullmatch(row)) and why["topic"] == turn.topic
                        and not why["person"] for row in _sentences(text))):
            return True
        return bool(_UNCERTAIN.search(text)) or len(selected) != 1 or sum(
            t.key == selected[0].key for t in entries) != 1
    if re.search(r"相談|話を聞|助言|アドバイス|意見を伝え", sentence):
        rows = _sentences(text)
        if _RETURN_SIGNAL.search(sentence) or any(
                row == sentence and i and _RETURN_SIGNAL.search(rows[i - 1]) for i, row in enumerate(rows)):
            return True
    if (text.count("相談") >= 2 or _RECEIVED.match(sentence)) and re.search(_ACT, sentence):
        return not bool(_LISTEN_EXPLANATION.fullmatch(sentence))
    return False


def sole_unexplained(text):
    entries = turns(text)
    if len(entries) < 2 or _UNCERTAIN.search(text):
        return None
    if len({entry.topic for entry in entries}) != 1 or len({entry.person for entry in entries}) != len(entries):
        return None
    if "。".join(t.scene for t in entries) != text.removesuffix("。"):
        return None
    missing = [t for t in entries if not t.reason]
    if len(missing) == 1:
        return missing[0]
    return None
