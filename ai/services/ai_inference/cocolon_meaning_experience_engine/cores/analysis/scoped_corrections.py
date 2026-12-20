"""Keep corrections local to each explicitly named decision in a multi-choice memo."""
from dataclasses import dataclass
import re

from .consultation_turns import _SELF
from .ordinary_choice_evidence import _NAMED_CONTEXT, WrittenChoice, source_context_allows_finite_hints
from .repeated_corrections import _REASON as _DECISION_REASON
from .revised_consultations import _sentences


SCOPED_EDGE = '訂正した項目とほかの判断'
ALTERNATING_EDGE = '交互に訂正した二つの項目'
SCOPED_EDGES = (SCOPED_EDGE, ALTERNATING_EDGE)
_CLOCK = ('集合時刻', '集合時間', '開始時刻', '出発時刻', '開演時刻', '終了時刻')
_PLACE = ('会場', '集合場所', '開催場所', '展示場所', '出発場所', '行き先', '集合地点')
_KINDS = _CLOCK + _PLACE + ('移動手段', '交通手段', '昼食', '持ち物')
_ALIASES = (('会場', '開催場所'), ('集合場所', '集合地点'), ('集合時刻', '集合時間'), ('移動手段', '交通手段'))
_KEY = '(?:' + '|'.join(_KINDS) + ')'
_TIME = (r'(?:正午|(?:午前|午後)?(?:[0-9０-９]{1,2}|[一二三四五六七八九十]{1,3})時'
         r'(?:半|[0-9０-９一二三四五六七八九十]{1,3}分)?)')
_REASON = (rf'(?:{_DECISION_REASON}|(?P<local>(?:始発|電車|バス|徒歩)で(?:行ける|間に合う)|(?:駅|家|自宅)から近い'
           r'|(?:目印|屋根|ベンチ)がある|(?:水道|電源|窯|駐車場|調理台)が(?:ある|使える)'
           r'|(?:全員|みんな)が集まれる|(?:準備|支度)が間に合う'
           r'|(?:道に迷いにくい|雨を避けられる|時間に余裕がある|混雑を避けられる)))')
_PREFIX = rf'(?P<actor>{_SELF})?(?:{_REASON}(?:ので|から)、)?(?(actor)|(?P<later>{_SELF})?)'
_NAMED = rf'(?:(?P<event>{_NAMED_CONTEXT})の)?(?P<key>{_KEY})(?:は|を)'
_VALUE = rf'(?P<item>{_TIME}|{_NAMED_CONTEXT})に(?:決めた|した)。'
_CHOICE = re.compile(_PREFIX + _NAMED + _VALUE)
_REPLACEMENT = re.compile(_PREFIX + rf'(?:{_NAMED})?' + _VALUE)
_MARKER = re.compile(rf'(?:{_SELF})?(?:(?:(?P<event>{_NAMED_CONTEXT})の)?(?P<key>{_KEY})'
                     r'(?:だけ)?(?:を|は|の)?)?(?P<mark>再々訂正|再訂正|もう一度訂正|訂正)(?:します)?[。、：:]')


def candidate(text):
    return text.count('訂正') >= 2 and sum(key in text for key in _KINDS) >= 2


@dataclass(frozen=True)
class _Decision:
    key: str
    item: str
    why: str

    @property
    def reason(self):
        return f'{self.key}を{self.item}に決めたのは、{self.why}から'

    def describe(self, detail):
        if self.why and detail:
            return self.reason + 'です。'
        cause = self.why + 'ので、' if self.why else ''
        return f'{cause}{self.key}は{self.item}に決めました。'


@dataclass(frozen=True)
class _Record:
    event: str
    initial: tuple[_Decision, ...]
    changes: tuple[_Decision, ...]

    @property
    def targets(self):
        return tuple(dict.fromkeys(d.key for d in self.changes))

    @property
    def decisions(self):
        final = {d.key: d for d in self.changes}
        return (*final.values(), *(d for d in self.initial if d.key not in final))

    @property
    def subject(self):
        return self.event, tuple(sorted(d.key for d in self.initial))

    @property
    def key(self):
        return (self.subject, tuple(sorted((d.key, d.item) for d in self.initial)),
                tuple((d.key, d.item) for d in self.changes))

    @property
    def outcome(self):
        # Reordering items in the text does not change which ones were
        # corrected or the final value of any item.
        return set(self.targets), {d.key: d.item for d in self.decisions}

    @property
    def label(self):
        if len(self.targets) == 2:
            first = {d.key: d.item for d in self.initial}
            changes = []
            for d in self.decisions:
                if d.key not in self.targets:
                    changes.append(f'{d.key}は{d.item}')
                elif first[d.key] == d.item:
                    changes.append(f'{d.key}は当初の{d.item}に訂正')
                else:
                    changes.append(f'{d.key}は{first[d.key]}から{d.item}へ')
            label = '／'.join(changes)
            if len(label) > 52:
                # The full order is in the explanation. Keep all final
                # decisions on the node rather than clipping a place name.
                return '／'.join(f'{d.key}は{d.item}' for d in self.decisions)
            return label
        revised, *unchanged = self.decisions
        return f'{revised.key}は{revised.item}に訂正、' + '、'.join(f'{d.key}は{d.item}' for d in unchanged)

    @property
    def history(self):
        if len(self.targets) == 2:
            opening = '、'.join(f'{d.key}を{d.item}' for d in self.initial if d.key in self.targets)
            edits = [f'{d.key}を{d.item}に' for d in self.changes]
            rounds = ['、'.join(edits[i:i + 2]) for i in range(0, len(edits), 2)]
            return f'最初に{opening}と書いています。' + '訂正しました。その後、'.join(rounds) + '訂正しました'
        scope, = self.targets
        first = next(f'「{d.item}」' for d in self.initial if d.key == scope)
        second, *later = [f'「{d.item}」' for d in self.changes]
        ending = 'と' if len(later) == 1 else 'の順に'
        return f'{scope}の記載を{first}から{second}に訂正し、さらに' + '、'.join(later) + ending + '書き直しました'

    @property
    def reasons(self):
        return [d.reason for d in self.decisions if d.why]

    @property
    def grouped_history(self):
        # Preserve each occurrence, including returning to an earlier
        # value. The first key here is the first target of a correction.
        items = []
        for key in self.targets:
            values = '、'.join(f'「{d.item}」' for d in (*self.initial, *self.changes) if d.key == key)
            items.append(f'{key}の記載は{values}の順です')
        return '。'.join(items)

    @property
    def context(self):
        if self.reasons:
            return ['記録にある理由', '。'.join(self.reasons)]
        if len(self.targets) == 2 and len(self.history) > 160:
            return ['訂正の経緯', self.grouped_history]
        return ['訂正の経緯', self.history]

    def describe(self, detail, *, grouped=False):
        body = (self.grouped_history if grouped else self.history) + '。'
        return body + ''.join(d.describe(detail) for d in self.decisions if d.why or d.key not in self.targets)


def _read(text):
    if not candidate(text):
        return
    parts = _sentences(text)
    if not 4 <= len(parts) <= 19:
        return
    event = ''
    decisions, changes = {}, []
    before_edits = set()
    while parts:
        sentence = parts.pop(0)
        marker = _MARKER.match(sentence)
        if marker:
            if not changes:
                before_edits = set(decisions)
            body = sentence[marker.end():] or (parts.pop(0) if parts else '')
            match = _REPLACEMENT.fullmatch(body)
            if not match:
                return
            key = marker['key'] or match['key']
            # A bare 再訂正 is ambiguous once two choices are in play.
            # Neither sentence order nor the type of value supplies a target.
            prior = [d for d in changes if d.key == key]
            if (key not in decisions
                    or marker['event'] and marker['event'] != event
                    or marker['mark'] != '訂正' and not prior
                    or marker['mark'] == '再々訂正' and len(prior) != 2):
                return
            if match['key'] and match['key'] != key:
                return
        else:
            match = _CHOICE.fullmatch(sentence)
            if not match or (key := match['key']) in decisions:
                return
            if not decisions:
                if not (match['actor'] or match['later']) or not match['event']:
                    return
                event = match['event']
        if match['event'] and match['event'] != event:
            return
        item = match['item']
        why = match['reason'] or match['local'] or ''
        if ((key in _CLOCK) != bool(re.fullmatch(_TIME, item))
                or item in ('未定', '保留', '中止', '延期', '不明', '仮決定')
                or not source_context_allows_finite_hints(event, item, why)):
            return
        choice = _Decision(key, item, why)
        if marker:
            if (prior[-1] if prior else decisions[key]).item == choice.item:
                return
            changes.append(choice)
        else:
            decisions[key] = choice
    if (not 2 <= len(decisions) <= 3 or any(a in decisions and b in decisions for a, b in _ALIASES)):
        return
    record = _Record(event, tuple(decisions.values()), tuple(changes))
    if len(record.targets) == 1 and 2 <= len(changes) <= 4:
        return record
    # Require two independently identified chains and at least two
    # replacements in each. Both initial values must precede the edits
    # reported together. An unchanged third item is kept separately.
    if (len(record.targets) == 2 and before_edits.issuperset(record.targets) and 4 <= len(changes) <= 8
            and all(a.key != b.key for a, b in zip(changes, changes[1:]))):
        return record


def scoped_choice(record, fields, origins):
    if set(fields) != {'memo'}:
        return
    field, text = fields['memo']
    number = field['field']
    if (field['source_role'] not in ('ORIGINAL_INPUT', 'USER_DEEP_INSIGHT_ANSWER')
            or field['text'] != text or not field.get('fragment_is_complete_field', True)
            or not (reading := _read(text))):
        return
    sources = origins.get(number, ())
    if not sources or any(mode != 'RECORDED' for mode, _ in sources):
        return
    # Locate each occurrence separately. In particular a second reference
    # to an earlier value cannot stand for the last correction.
    spans = [(text.index(q), text.index(q) + len(q)) for _, q in sources if text.count(q) == 1]
    start = 0
    for part in _sentences(text):
        end = start + len(part)
        if not any(a <= start and end - 1 <= b for a, b in spans):
            # A repeated standalone marker can be hidden from the menu.
            # Require the explicit target, the identical marker twice and
            # every replacement value independently covered by position.
            marker = _MARKER.fullmatch(part)
            if not marker or marker['key'] not in reading.targets or text.count(part) < 2:
                return
        start = end
    return WrittenChoice(record, (dict(field=number, quote=text),), reading.event, _sentences(text)[0][:-1],
                         (reading.label,), 'scoped_corrections', paired_topic='・'.join((reading.event, *reading.subject[1])))


def prefer_stated_reasons(cases):
    # Keep the whole answer, including its own evidence identifier, when
    # it explains the same series of corrections more fully.
    records = [_read(case.roots[0]['quote']) for case in cases]
    deferred = {c.record for c, r in zip(cases, records, strict=True)
                if any(r.key == other.key and set(r.reasons) < set(other.reasons) for other in records)}
    return sorted(cases, key=lambda choice: choice.record in deferred)


def comparison(explanations):
    records = [_read(text) for text in explanations]
    if len(records) != 2 or not all(records):
        return
    a, b = records
    if len(a.targets) != len(b.targets) or a.subject != b.subject or a.outcome == b.outcome or a.label == b.label:
        return
    title = a.event + 'の' + 'と'.join(d.key for d in a.decisions)
    alternating = len(a.targets) == 2
    if alternating:
        if set(a.targets) != set(b.targets):
            return
        criterion = f'どちらの記録でも、{a.targets[0]}と{a.targets[1]}を交互に訂正しています。'
    elif a.targets == b.targets:
        criterion = f'どちらの記録でも、繰り返し訂正したのは{a.targets[0]}だけです。'
    else:
        criterion = f'繰り返し訂正したのは、一つ目の記録では{a.targets[0]}、二つ目では{b.targets[0]}です。'
    brief = criterion + a.describe(False) + '別の記録では、' + b.describe(False)
    detail = criterion + a.describe(True) + '別の記録では、' + b.describe(True)
    if alternating and max(len(brief), len(detail)) > 360:
        # Repeating both key names in every round can alone exhaust the
        # display budget. Shorten the account, never the evidence.
        brief = criterion + a.describe(False, grouped=True) + '別の記録では、' + b.describe(False, grouped=True)
        detail = criterion + a.describe(True, grouped=True) + '別の記録では、' + b.describe(True, grouped=True)
    labels, contexts = [a.label, b.label], [a.context, b.context]
    if (max(len(brief), len(detail)) > 360 or max(len(c[1]) for c in contexts) > 160
            or max(map(len, labels)) > 52 or len(title) > 60):
        return
    return dict(title=title, criterion=criterion, description=brief, detail=detail,
                labels=labels, contexts=contexts, summarize_reasons=True,
                edge=ALTERNATING_EDGE if alternating else SCOPED_EDGE)


def plan_guidance(material):
    """Give each complete memo its own allocation, before selecting evidence."""
    import json
    from analysis_plan_source_choices import prepare
    from .semantic_admission import _semantic_qualification_spans

    fields = material['fields']
    if len(fields) != 2 or len(material['records']) != 2:
        return ''
    spans_by_field = {}
    for field, record in zip(fields, material['records'], strict=True):
        if (field['record'] != record['record'] or field['source_role'] != 'ORIGINAL_INPUT'
                or field['field_path'] != 'memo' or not field.get('fragment_is_complete_field', True)):
            return ''
        text = field['text']
        reading = _read(text)
        if not reading or len(reading.targets) != 2 or len(reading.initial) != 2:
            return ''
        spans = _semantic_qualification_spans(text)
        if ''.join(spans) != text or len(spans) > 8:
            return ''
        spans_by_field[field['field']] = spans
    # Use only the existing menu. One cue selects its whole original
    # sentence, including the new value and any attached reason.
    _, choices, _ = prepare(material)
    cues = {}
    for (field, cue), quote in choices.items():
        cues.setdefault((field, quote), cue)
    nodes = []
    for index, (field, spans) in enumerate(spans_by_field.items(), 1):
        if any((field, sentence) not in cues for sentence in spans):
            return ''
        evidence = [dict(quote=cues[field, sentence], field=field) for sentence in spans]
        nodes.append(dict(node_id=f'n{index}', units=[dict(evidence=evidence[:4]), dict(evidence=evidence[4:])]))
    return (' 今回は二つの項目の記載を交互に訂正しています。訂正前、途中、最後の判断は省けません。'
            '両方の記録について、各文を一度ずつ選ぶ今回のnodesは次の通りです。'
            + json.dumps(nodes, ensure_ascii=False, separators=(',', ':')))
