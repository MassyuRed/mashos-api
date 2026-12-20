"""Bind a reflection question to an explicit correction or the writer's own turn."""
from dataclasses import dataclass, replace
import re

from .deep_insight_consultations import _PERSON, _SELF, _TOPIC, _WHY
from .deep_insight_decisions import Decision, _ASK, _CHOICE, _LABEL, _ME, _repeated, decision
from .natural_reply_cognition import source_context_allows_finite_hints


_FINAL = "最後の訂正後の判断の理由"
_REPEATED = "本人が繰り返し述べた判断の理由"
_CORRECTION = re.compile(r"(?:再|再々|もう一度)?訂正(?:します)?")
_FIELD = r"会場|集合場所|開催場所|展示場所|出発場所|行き先|日程|開催日|集合時刻|出発時刻|開始時刻|移動手段|持ち物"
_SUBJECT = re.compile(rf"{_SELF}(?P<subject>(?:(?P<event>{_TOPIC})の)?(?P<field>{_FIELD}))を")
_AMEND = re.compile(rf"(?P<field>{_FIELD})(?:だけ)?[をは](?P<mark>{_CORRECTION.pattern})(?:、(?P<act>.+))?")
_EVENT = re.compile(rf"{_SELF}(?P<subject>{_TOPIC})(?:に|への)")
_PLACE = re.compile(rf"(?P<item>{_TOPIC}|[一二三四五六七八九十0-9０-９]{{1,3}}時半?)に決めた")
_PREFIX = re.compile(rf"(?:(?:{_SELF})?(?P<why>{_WHY})|(?:{_SELF}))")
_OPTION = re.compile(r"(参加する|参加しない|参加を見送る)(?:と決めた|ことにした)")
_HEAD = r"(?P<topic>[一-龥々ァ-ヴー][あ-ん一-龥々ァ-ヴー]{0,14})の相談(?:で、?|。)"
_DIALOGUE = re.compile(_HEAD + r"「(?P<lines>[^「」]+)」(?:。(?P<after>[^。]+))?。?")
_TURN = re.compile(rf"(?P<person>{_PERSON}|伯母|伯父|叔母|叔父)?「(?P<speech>[^「」：:。！？]{{1,60}})[。！？]?」[。、]?")
_DECIDED = re.compile(rf"(?P<reason>{_WHY})?(?P<self>{_SELF})?(?P<act>{_TOPIC}に(?:すると)?決めた)")
_MEAL = re.compile(
    rf"(?P<reason>{_WHY})?(?P<self>{_SELF})?"
    r"(?P<act>(?:おにぎり|お弁当|焼き魚|うどん|そば|ご飯|ごはん)(?:を選んだ|に決めた|にすると決めた))")


_SPEAKER = rf"(?:{_PERSON}|伯母|伯父|叔母|叔父)"
_ACTOR = rf"(?:{_SPEAKER}|私|僕|わたし|ぼく|俺)"
_SAID = r"(?:言った|話した|答えた|提案した)"
_WORDS = r"[^「」：:。！？]{1,60}"
_AFTER_QUOTE = re.compile(
    rf"「(?P<words>{_WORDS})[。！？]?」(?:と(?P<who>{_ACTOR})[はが]{_SAID}"
    rf"|と{_SAID}のは(?P<last>{_ACTOR})(?:だった|だ)?|は(?P<owner>{_ACTOR})の発言だった)。")
_EXPLAINED = re.compile(
    rf"「(?P<first>{_WORDS})(?:」「|。)(?P<second>{_WORDS})」。"
    rf"(?:(?P<ordered>発言者は順に|話したのは順に)、?|(?:最初|一つ目|1つ目)の発言は)"
    rf"(?P<one>{_ACTOR})(?(ordered)[、と]|、(?:次|二つ目|2つ目)の発言は)(?P<two>{_ACTOR})(?:だった|だ)。")
_REPHRASED = re.compile(
    rf"(?P<who>{_SPEAKER})[はが]「(?P<first>{_WORDS})」と言い、"
    rf"「(?P<second>{_WORDS})」と(?:言い換え|言い直し)(?:た(?:後|あと|が)|て)?、"
    rf"(?:もう一度|再び|最後に)「(?P=first)」(?:と{_SAID}|に戻った)。")


_SPEAKER_FIX = re.compile(
    rf"(?:発言者を)?(?:再)?訂正[。、：](?:(?P<point>最初|一つ目|二つ目|三つ目|最後|[1-3]つ目)の発言者?"
    rf"|「(?P<words>{_WORDS})」(?:と言ったの)?)は"
    rf"(?P<old>{_ACTOR})ではなく、?(?P<new>{_ACTOR})(?:だ|だった|でした)。")
_ECHO_FIRST = re.compile(
    rf"(?P<who>{_SPEAKER})[はが]「(?P<first>{_WORDS})」と言い、(?P<other>{_SPEAKER})も「(?P=first)」と{_SAID}。"
    rf"(?P=who)[はが]「(?P<middle>{_WORDS})」と(?:言い換え|言い直し)た(?:後|あと)、"
    rf"(?:もう一度|再び|最後に)「(?P=first)」と{_SAID}。")
_SHARED = re.compile(
    rf"(?P<who>{_SPEAKER})[はが]「(?P<first>{_WORDS})」と言い、「(?P<middle>{_WORDS})」と(?:言い換え|言い直し)た(?:。|後、|あと、)"
    rf"(?P<other>{_SPEAKER})も「(?P<echo>(?P=middle)|(?P=first))」と{_SAID}。"
    rf"(?P=who)[はが](?:もう一度|再び|最後に)「(?P=first)」と{_SAID}。")


@dataclass(frozen=True)
class Occurrence(Decision):
    start: int
    target: str
    unnamed: tuple[str, ...] = ()
    corrections: tuple[str, ...] = ()
    attribution: str = ""

    def review(self):
        if self.target == _FINAL:
            detail = {"訂正の経緯": list(self.context), "最後の訂正後": self.quote}
        else:
            detail = {"話者が明記されたほかの人の発言": list(self.context),
                      "話者が不明な発言": list(self.unnamed)}
            if self.corrections:
                detail["発言者の訂正"] = list(self.corrections)
                detail["本人の判断の出典"] = {"位置": self.attribution, "原文": self.quote}
        return {**detail, "本人の判断": self.quote, "判断の理由": [self.reason] if self.reason else []}


def _standalone(text, rows):
    # A single subject may be stated once before successive corrections.
    # The rest of each clause must be only the choice on that subject.
    if len(rows) not in (5, 7, 9):
        return None
    if opening := _SUBJECT.match(rows[0]):
        pattern = _PLACE
    elif opening := _EVENT.match(rows[0]):
        pattern = _OPTION
    else:
        return None
    subject = opening["subject"]
    if not source_context_allows_finite_hints(subject):
        return None
    previous = None
    for i in range(0, len(rows), 2):
        if i and not _CORRECTION.fullmatch(rows[i - 1]):
            return None
        action = rows[i] if i else rows[i][opening.end():]
        prefix = _PREFIX.match(action)
        why = (prefix["why"] or "") if prefix else ""
        if prefix:
            action = action[prefix.end():]
            if why and (actor := re.match(_SELF, action)):
                action = action[actor.end():]
        step = pattern.fullmatch(action)
        if not step or (previous and step[1] == previous) or not source_context_allows_finite_hints(step[1]):
            return None
        previous = step[1]
    if pattern is _PLACE:
        statement = f"{subject}を{previous}に決めた"
    else:
        link = "への" if previous.startswith("参加を") else "に"
        statement = f"{subject}{link}{previous}と決めた"
    return Occurrence(rows[-1], action, f"最後の訂正では、{statement}と書かれています。そう決めたのはなぜですか？",
                      "複数回の訂正", tuple(rows[:-1]), why, text.rindex(rows[-1]), _FINAL)


@dataclass(frozen=True)
class _ScopedCorrection(Occurrence):
    subject: str = ""
    unchanged: tuple[str, ...] = ()

    def review(self):
        return {**super().review(), "訂正の対象": self.subject, "訂正していない判断": list(self.unchanged)}


def _mixed(text, rows):
    # Keep the written order, require a unique antecedent for every amendment,
    # and never let the most recent unrelated decision supply a missing subject.
    if not 4 <= len(rows) <= 11:
        return None
    fields, changes, history = {}, [], []
    target = event = ""
    i = 0
    while i < len(rows):
        raw = rows[i]
        if change := _AMEND.fullmatch(raw):
            if (change["field"] not in fields or (target and change["field"] != target)
                    or (not changes and change["mark"] not in {"訂正", "訂正します"})
                    or (change["mark"].startswith("再々") and len(changes) != 4)):
                return None
            target = change["field"]
            action = change["act"]
            if not action:
                i += 1
                if i >= len(rows):
                    return None
                action = rows[i]
            history.extend([raw.partition("、")[0], action])
            changes.extend([change["mark"], action])
            # The same literal may also be the value of a later, unrelated field.
            start = sum(len(row) + 1 for row in rows[:i + 1]) - len(action) - 1
        elif opening := _SUBJECT.match(raw):
            name = opening["field"]
            if (name in fields or not _PLACE.fullmatch(raw[opening.end():])
                    or (opening["event"] and event and opening["event"] != event)):
                return None
            event = event or opening["event"]
            fields[name] = (opening["subject"], raw)
        else:
            return None
        i += 1
    if not target or len(fields) < 2 or len(changes) < 4:
        return None
    subject, original = fields.pop(target)
    scoped = _standalone(text, [original, *changes])
    if not scoped:
        return None
    for step in [original, *changes[1::2]]:
        clock = re.search(r"[一二三四五六七八九十0-9０-９]時半?に決めた$", step)
        if bool(clock) != target.endswith("時刻"):
            return None
    return _ScopedCorrection(scoped.quote, scoped.act, scoped.question, scoped.kind, (original, *history[:-1]),
                             scoped.reason, start, _FINAL, subject=subject, unchanged=tuple(r for _, r in fields.values()))


_OTHER_FIELD = re.compile(rf"(?:{_SELF})?(?P<field>{_FIELD})[はを]")
_CLOCK = re.compile(r"(?:午前|午後)?[一二三四五六七八九十0-9０-９]{1,3}時半?|正午")
_RESULT = re.compile(
    rf"(?:{_SELF})?(?:(?P<why>[^。、：「」]{{2,32}})(?:ので|から)、(?:{_SELF})?)?"
    rf"(?P<act>(?P<value>{_TOPIC}|{_CLOCK.pattern})に決めた)")


@dataclass(frozen=True)
class Alternating(Occurrence):
    subject: str = ""
    other: tuple[str, ...] = ()
    other_field: str = ""

    def read_fields(self):
        return {
            "別の項目": {"項目": self.other_field, "原文の順序": list(self.other)},
            "質問の項目": {"項目": self.subject, "原文の順序": [*self.context, self.quote]},
        }

    def matches_other(self, action, reason):
        stated = _RESULT.fullmatch(self.other[-1])
        if not stated or action != stated["act"]:
            return False
        if not stated["why"]:
            return reason == ""
        clause = self.other[-1][stated.start("why"):].partition("、")[0]
        return reason in (stated["why"], clause)

    def review(self):
        return {**super().review(), "今回尋ねる項目": self.subject, "別の項目の訂正": list(self.other)}

    def sibling_status(self, text):
        if blocked := super().sibling_status(text):
            return blocked
        # The action field may explain a particular item without repeating
        # its author, for example 会場は水道があるので、実習室に決めた。
        key = self.subject.rsplit("の", 1)[-1]
        target = re.escape(self.act)
        for line in text.strip().split("。"):
            if named := _OTHER_FIELD.match(line):
                if named["field"] != key:
                    continue
                line = line[named.end():].lstrip("、")
            # The other field can also identify the chooser or put the
            # explanation after the decision. Don't treat a disavowal as a reason.
            if re.search(rf"{target}のは、?(?:(?:私|僕|わたし|ぼく|俺)(?:では|じゃ)な|{_SPEAKER}(?:です|だ|でした))", line):
                return "quote_unbound"
            if re.fullmatch(rf"(?:{_SELF})?{target}(?:のは|理由は)、?.{{2,40}}(?:から|ため)(?:だ|です|でした)?", line):
                return "known_reason"
            if (action := _RESULT.fullmatch(line)) and action["act"] == self.act and action["why"]:
                return "known_reason"
            if re.fullmatch(rf"(?:{_SELF})?.{{1,16}}の(?:希望|要望|都合|提案)で、?(?:{_SELF})?{target}", line):
                return "known_reason"
        return None


def _alternating(text, rows):
    # A later correction to B cannot cancel A's decision or explain its reason.
    if not 6 <= len(rows) <= 14 or not (first := _SUBJECT.match(rows[0])) or not first["event"]:
        return None
    second = _OTHER_FIELD.match(rows[1])
    if not second or second["field"] == first["field"]:
        return None
    history, last = {}, {}
    for line, opening in zip(rows[:2], (first, second)):
        key = opening["field"]
        value = _RESULT.fullmatch(line[opening.end():])
        if not value or key.endswith("時刻") != bool(_CLOCK.fullmatch(value["value"])):
            return None
        history[key] = [line]
        last[key] = (value, None, None)
    steps, i = [], 2
    while i < len(rows):
        marker = _AMEND.fullmatch(rows[i])
        if not marker or marker["field"] not in last or "だけ" in marker[0]:
            return None
        key = marker["field"]
        count = steps.count(key)
        if ((steps and key == steps[-1]) or (not count and marker["mark"].startswith(("再", "もう")))
                or (marker["mark"].startswith("再々") and count != 2)):
            return None
        label = rows[i].partition("、")[0]
        body = marker["act"]
        if not body:
            i += 1
            if i >= len(rows):
                return None
            body = rows[i]
        change = _RESULT.fullmatch(body)
        if (not change or change["value"] == last[key][0]["value"]
                or key.endswith("時刻") != bool(_CLOCK.fullmatch(change["value"]))
                or (change["why"] and re.search(r"訂正|撤回|決めた|選んだ|ではなく", change["why"]))):
            return None
        start = sum(len(r) + 1 for r in rows[:i + 1]) - len(body) - 1
        last[key] = (change, body, start)
        history[key].extend((label, body))
        steps.append(key)
        i += 1
    if len(steps) < 4 or len(steps) % 2:
        return None
    for key in reversed(steps[-2:]):
        choice, quote, start = last[key]
        if choice["why"]:
            continue
        subject = first["event"] + "の" + key
        if not source_context_allows_finite_hints(subject, quote):
            return None
        other = next(name for name in history if name != key)
        question = f'{subject}について、訂正後の記録には{choice["value"]}とあります。そう決めたのはなぜですか？'
        return Alternating(quote, choice["act"], question, "複数回の訂正", tuple(history[key][:-1]),
                            "", start, _FINAL, subject=subject, other=tuple(history[other]), other_field=other)
    return None


def _corrected(text):
    rows = text.removesuffix("。").split("。")
    if "相談" not in text:
        return _standalone(text, rows) or _mixed(text, rows) or _alternating(text, rows)
    if len(rows) < 7 or len(rows) > 11 or len(rows) % 2 == 0 or not _repeated(rows[:5]):
        return None
    first = _ASK.fullmatch(rows[0])
    if not first or rows[3] not in ("訂正", "訂正します"):
        return None
    previous = None
    # Each amendment must name a real, contrary choice on this same issue.
    # Do not carry a reason for a retracted decision to its replacement.
    for i in (1, *range(4, len(rows), 2)):
        if i >= 6 and not _CORRECTION.fullmatch(rows[i - 1]):
            return None
        choice = _CHOICE.fullmatch(rows[i])
        if not choice or choice["self"] != first["self"] or choice["start"]:
            return None
        selected = _OPTION.fullmatch(choice["act"])
        if not selected or previous is not None and (selected[1] == "参加する") == (previous == "参加する"):
            return None
        previous = selected[1]
    topic, person = first["topic"], first["person"]
    if not source_context_allows_finite_hints(topic, person):
        return None
    question = (f"{person}に相談した{topic}について、最後の訂正では{previous}と書かれています。"
                "そう決めたのはなぜですか？")
    return Occurrence(rows[-1], choice["act"], question, "複数回の訂正", tuple(rows[:-1]),
                      choice["reason"] or "", text.rindex(rows[-1]), _FINAL)


def _conversation(text, match):
    others, unnamed, own = [], [], []
    for part in re.finditer(r"[^。／/\n]+", match["lines"]):
        line = part[0].strip()
        label = _LABEL.match(line)
        if not label:
            if _LABEL.search(line) or "：" in line or ":" in line:
                return None
            unnamed.append(line)
        elif label[1] in _ME:
            quote = line[label.end():].strip()
            own.append((quote, match.start("lines") + part.start() + part[0].index(quote)))
        elif label[1] in {"誰か", "誰", "不明"}:
            unnamed.append(line[label.end():].strip())
        else:
            others.append(line)
    return _own_turn(text, match["topic"], own, others, unnamed, match["after"])


def _corrected_speaker(text):
    head = re.match(_HEAD, text)
    if not head:
        return None
    offset = head.end()
    remarks = []
    if pair := _EXPLAINED.match(text, offset):
        remarks = [(pair[name], pair[word], pair.start(word)) for name, word in
                   (("one", "first"), ("two", "second"))]
        offset = pair.end()
    else:
        while turn := _AFTER_QUOTE.match(text, offset):
            who = turn["who"] or turn["last"] or turn["owner"]
            remarks.append((who, turn["words"], turn.start("words")))
            offset = turn.end()
    fixes = []
    while fix := _SPEAKER_FIX.match(text, offset):
        if fix["words"]:
            found = [i for i, (_, words, _) in enumerate(remarks) if words == fix["words"]]
            if len(found) != 1:
                return None
            position, = found
        else:
            position = {"最後": len(remarks) - 1, "二つ目": 1, "2つ目": 1, "三つ目": 2, "3つ目": 2}.get(fix["point"], 0)
        if not 0 <= position < len(remarks) or fix["new"] == fix["old"]:
            return None
        previous, words, start = remarks[position]
        if previous != fix["old"]:
            return None
        remarks[position] = (fix["new"], words, start)
        fixes.append(fix[0][:-1])
        offset = fix.end()
    if not fixes:
        return None
    own = [(words, start) for who, words, start in remarks if who in _ME]
    others = [f"{who}：{words}" for who, words, _ in remarks if who not in _ME]
    attribution = "訂正後の発言者が本人の引用" if own else "引用と発言者の訂正に続く本人の記述"
    choice = _own_turn(text, head["topic"], own, others, [], text[offset:].removesuffix("。"), separate=True)
    return replace(choice, corrections=tuple(fixes), attribution=attribution) if choice else None


def _reported(text, head):
    # Each trailing attribution must cover exactly one remark, or specify
    # both speakers in order. A nearby "I" within a quote is not the author.
    offset = head.end()
    others, own = [], []
    if pair := _EXPLAINED.match(text, offset):
        for label, line in (("one", "first"), ("two", "second")):
            if pair[label] in _ME:
                own.append((pair[line], pair.start(line)))
            else:
                others.append(f'{pair[label]}：{pair[line]}')
        offset = pair.end()
    elif turn := _SHARED.match(text, offset) or _ECHO_FIRST.match(text, offset):
        if turn["first"] == turn["middle"] or turn["who"] == turn["other"]:
            return None
        order = [("who", "first"), ("who", "middle"), ("who", "first")]
        if turn.re is _SHARED:
            order.insert(2, ("other", "echo"))
        else:
            order.insert(1, ("other", "first"))
        others = [f'{turn[actor]}：{turn[line]}' for actor, line in order]
        offset = turn.end()
    elif turn := _REPHRASED.match(text, offset):
        if turn["first"] == turn["second"]:
            return None
        others = [f'{turn["who"]}：{turn[key]}' for key in ("first", "second", "first")]
        offset = turn.end()
    else:
        while turn := _AFTER_QUOTE.match(text, offset):
            if (turn["who"] or turn["last"] or turn["owner"]) in _ME:
                own.append((turn["words"], turn.start("words")))
            else:
                others.append(turn[0][:-1])
            offset = turn.end()
    if not others:
        return None
    return _own_turn(text, head["topic"], own, others, [], text[offset:].removesuffix("。"), separate=True)


def _individual_quotes(text):
    # A self-report following several quotations has its own speaker.
    # An unlabelled quotation never inherits a nearby person's name.
    head = re.match(_HEAD, text)
    if not head:
        return None
    if reported := _reported(text, head):
        return reported
    offset = head.end()
    others, unnamed = [], []
    while turn := _TURN.match(text, offset):
        if turn["person"]:
            others.append(turn[0].rstrip("。、"))
        else:
            unnamed.append(turn["speech"])
        offset = turn.end()
    if len(others) + len(unnamed) < 2:
        return None
    return _own_turn(text, head["topic"], [], others, unnamed, text[offset:].removesuffix("。"), separate=True)


def _own_turn(text, topic, own, others, unnamed, after, *, separate=False):
    if after:
        if own:
            return None
        own.append((after, text.rindex(after)))
    # Even if every surrounding remark is anonymous, the final first-person
    # sentence outside the quotes or an explicit 私： is still attributable.
    if not own or len(set(q for q, _ in own)) != 1 or (not others and len(unnamed) < 2):
        return None
    quote, start = own[-1]
    choice = _CHOICE.fullmatch(quote)
    if choice and (choice["start"] or choice["act"].startswith("参加")):
        return None
    choice = choice or _DECIDED.fullmatch(quote)
    if not choice and topic in {"食事", "朝食", "昼食", "夕食", "昼飯", "夕飯", "ランチ", "ディナー", "献立"}:
        choice = _MEAL.fullmatch(quote)
    if not choice or (after and not choice["self"]):
        return None
    if text.count(quote) != len(own) or not source_context_allows_finite_hints(topic, quote):
        return None
    if any(re.search(r"訂正|撤回|取り消|決めた|選んだ|理由|ので|からだ", row) for row in unnamed):
        return None
    if not unnamed and len(own) == 1 and not separate:
        return None
    question = f'{topic}の相談で、あなたが{choice["act"]}のはなぜですか？'
    return Occurrence(quote, choice["act"], question, "話者別の発言", tuple(others), choice["reason"] or "",
                      start, _REPEATED if len(own) > 1 else "引用した内容の理由", tuple(unnamed))


def unresolved(text, quote):
    if "訂正" in text and "「" in text and ("発言" in text or _SPEAKER_FIX.search(text)):
        return True
    if text.count("訂正") >= 2 and re.search(r"決め|ことにした|選んだ", quote):
        return True
    group = _DIALOGUE.fullmatch(text)
    if "相談" in text and "」" in text and ("と言った" in text or "発言" in text or _AFTER_QUOTE.search(text)):
        if any(quote in part for part in re.findall(r"「([^「」]+)」", text)):
            return True
    return bool(group and quote in group["lines"] and "。" in group["lines"])


def for_question(text):
    """Leave the Piece reader unchanged. A repeated quote needs its own exact offset."""
    if "訂正" in text and "「" in text and ("発言" in text or _SPEAKER_FIX.search(text)):
        return _corrected_speaker(text)
    if text.count("訂正") >= 2:
        return _corrected(text)
    if "相談" not in text:
        return None
    if single := decision(text):
        return single
    if (quoted := _DIALOGUE.fullmatch(text)) and (bound := _conversation(text, quoted)):
        return bound
    if "「" in text:
        return _individual_quotes(text)
    return None
