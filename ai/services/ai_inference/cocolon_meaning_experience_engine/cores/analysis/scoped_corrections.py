"""Keep corrections local to one explicitly named decision in a multi-choice memo."""
from dataclasses import dataclass
import re

from .consultation_turns import _SELF
from .ordinary_choice_evidence import _NAMED_CONTEXT, WrittenChoice, source_context_allows_finite_hints
from .repeated_corrections import _REASON as _DECISION_REASON
from .revised_consultations import _sentences


SCOPED_EDGE = '訂正した項目とほかの判断'
_CLOCK = ('集合時刻', '集合時間', '開始時刻', '出発時刻', '開演時刻', '終了時刻')
_PLACE = ('会場', '集合場所', '開催場所', '展示場所', '出発場所', '行き先', '集合地点')
_KINDS = _CLOCK + _PLACE + ('移動手段', '交通手段', '昼食', '持ち物')
_ALIASES = (('会場', '開催場所'), ('集合場所', '集合地点'), ('集合時刻', '集合時間'), ('移動手段', '交通手段'))
_KEY = '(?:' + '|'.join(_KINDS) + ')'
_TIME = (r'(?:正午|(?:午前|午後)?(?:[0-9０-９]{1,2}|[一二三四五六七八九十]{1,3})時'
         r'(?:半|[0-9０-９一二三四五六七八九十]{1,3}分)?)')
_REASON = (rf'(?:{_DECISION_REASON}|(?P<local>(?:始発|電車|バス|徒歩)で(?:行ける|間に合う)|(?:駅|家|自宅)から近い'
           r'|(?:目印|屋根|ベンチ|駐車場)がある|(?:全員|みんな)が集まれる'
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
    revised: tuple[_Decision, ...]
    others: tuple[_Decision, ...]

    @property
    def scope(self):
        return self.revised[0].key

    @property
    def decisions(self):
        return (self.revised[-1], *self.others)

    @property
    def subject(self):
        return self.event, tuple(sorted(d.key for d in self.decisions))

    @property
    def key(self):
        return self.subject, self.scope, tuple(d.item for d in self.revised), tuple(
            sorted((d.key, d.item) for d in self.others))

    @property
    def outcome(self):
        # Reordering the other decisions in the text does not change
        # what was corrected or the final value of any item.
        return self.scope, {d.key: d.item for d in self.decisions}

    @property
    def label(self):
        revised, *unchanged = self.decisions
        return f'{revised.key}は{revised.item}に訂正、' + '、'.join(f'{d.key}は{d.item}' for d in unchanged)

    @property
    def history(self):
        first, second, *later = [f'「{d.item}」' for d in self.revised]
        ending = 'と' if len(later) == 1 else 'の順に'
        return f'{self.scope}の記載を{first}から{second}に訂正し、さらに' + '、'.join(later) + ending + '書き直しました'

    @property
    def reasons(self):
        return [d.reason for d in self.decisions if d.why]

    @property
    def context(self):
        if self.reasons:
            return ['記録にある理由', '。'.join(self.reasons)]
        return ['訂正の経緯', self.history]

    def describe(self, detail):
        body = self.history + '。'
        if self.revised[-1].why:
            body += self.revised[-1].describe(detail)
        return body + ''.join(d.describe(detail) for d in self.others)


def _read(text):
    if not candidate(text):
        return
    parts = _sentences(text)
    if not 4 <= len(parts) <= 11:
        return
    event, scope = '', ''
    decisions, revised = {}, []
    while parts:
        sentence = parts.pop(0)
        marker = _MARKER.match(sentence)
        if marker:
            body = sentence[marker.end():] or (parts.pop(0) if parts else '')
            match = _REPLACEMENT.fullmatch(body)
            if not match:
                return
            key = marker['key'] or match['key']
            # A bare 再訂正 is ambiguous once two choices are in play.
            # Neither sentence order nor the type of value supplies a target.
            if (key not in decisions or scope and scope != key
                    or marker['event'] and marker['event'] != event
                    or marker['mark'] != '訂正' and not revised
                    or marker['mark'] == '再々訂正' and len(revised) != 3):
                return
            if match['key'] and match['key'] != key:
                return
            if not revised:
                scope = key
                revised.append(decisions[key])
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
            if revised[-1].item == choice.item:
                return
            revised.append(choice)
        else:
            decisions[key] = choice
    if (not 2 <= len(decisions) <= 3 or not 3 <= len(revised) <= 5
            or any(a in decisions and b in decisions for a, b in _ALIASES)):
        return
    return _Record(event, tuple(revised), tuple(d for k, d in decisions.items() if k != scope))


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
            if not marker or marker['key'] != reading.scope or text.count(part) < 2:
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
    if a.subject != b.subject or a.outcome == b.outcome or a.label == b.label:
        return
    title = a.event + 'の' + 'と'.join(d.key for d in a.decisions)
    if a.scope == b.scope:
        criterion = f'どちらの記録でも、繰り返し訂正したのは{a.scope}だけです。'
    else:
        criterion = f'繰り返し訂正したのは、一つ目の記録では{a.scope}、二つ目では{b.scope}です。'
    brief = criterion + a.describe(False) + '別の記録では、' + b.describe(False)
    detail = criterion + a.describe(True) + '別の記録では、' + b.describe(True)
    labels, contexts = [a.label, b.label], [a.context, b.context]
    if (max(len(brief), len(detail)) > 360 or max(len(c[1]) for c in contexts) > 160
            or max(map(len, labels)) > 52 or len(title) > 60):
        return
    return dict(title=title, criterion=criterion, description=brief, detail=detail,
                labels=labels, contexts=contexts, summarize_reasons=True)
