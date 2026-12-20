"""Separate a change of mind from a correction to the written account."""
from dataclasses import dataclass
import re

from .consultation_topics import _PERSON
from .consultation_turns import _SELF, _TOPIC
from .diary_options import _covers
from .ordinary_choice_evidence import WrittenChoice, source_context_allows_finite_hints


REVISION_EDGE = '繰り返し相談したときの判断'
_FIRST = re.compile(_SELF + _PERSON + 'に' + _TOPIC + r'相談を?した。')
_REPEAT = r'(?:もう一度|もう一回|再び|改めて)、?'
_AGAIN = re.compile(rf'(?:その後、|続いて、)?(?P<before>{_REPEAT})?(?:{_SELF})?'
                    + _PERSON + rf'に(?:{_TOPIC}|同じ(?:件|用件)(?:について|で))'
                    + rf'(?(before)|{_REPEAT})相談を?した。')
_ACTIVITY = r'参加|出席|出演|出品|出展|応募|予約|申請|申込'
_ACTION = (rf'(?P<action>(?P<activity>{_ACTIVITY})(?:する|を見送る|しない)'
           r'|[一-龥々ァ-ヴー]{1,8}を(?P<verb>使う|借りる|選ぶ))')
_REASON = (r'(?P<why>(?:日程|予定|時間)が重なった|(?:準備|練習)の時間が足りなかった|雨が降った'
           r'|(?:仲間|友人|家族|みんな)と(?:歌い|出演し|出品し|参加し|発表し)たかった)')
_DECISION = re.compile(rf'(?:{_REASON}(?:ので|から)、)?(?:{_SELF})?(?P<start>最初から|初めから)?'
                       + _ACTION + r'(?:(?P<past>と決めていた|ことにしていた)|と決めた|ことにした'
                       r'|(?P<change>と決め直した|ことに決め直した|ことに変更した))。')
_MISTAKE = re.compile(r'「' + _ACTION + r'(?:と決めた|ことにした)」と書いたのは(?:誤り|間違い)だった。')


@dataclass(frozen=True)
class _Revision:
    person: str
    topic: str
    kind: str
    before: str
    final: str
    reason: str
    continued: bool

    @property
    def label(self):
        if self.kind == 'changed':
            return f'{self.before}と決めた後、{self.final}ことにした'
        if self.kind == 'written':
            return f'最初から{self.final}と決めていた'
        return f'訂正後は{self.final}と記録した'

    @property
    def context(self):
        if self.reason:
            choice = self.label if self.kind == 'written' else f'{self.final}と決めた'
            return ['判断の理由', f'{choice}のは、{self.reason}から']
        if self.kind == 'written':
            return ['記録の訂正', f'「{self.before}」と書いたのは誤りだった']
        return ['判断', f'{self.final}と決めた']

    def describe(self, detail):
        if self.kind == 'changed':
            intro = f'{self.before}と決めた後、{self.person}にもう一度相談しました。'
        elif self.kind == 'written':
            intro = f'「{self.before}」という記述は書き間違いでした。'
        else:
            intro = '訂正後の記録には、'
        when = '最初から' if self.kind == 'written' else ''
        ending = {'changed': 'ことにしました。', 'written': 'と決めていました。',
                  'latest': 'と決めたとあります。'}[self.kind]
        why = self.reason + 'ので、' if self.reason else ''
        after = f'その後、{self.person}に同じ件でもう一度相談しました。' if self.continued else ''
        if detail and why:
            if self.kind == 'latest':
                intro = '訂正後の記録によると、'
            return f'{intro}{self.context[1]}です。{after}'
        return f'{intro}{why}{when}{self.final}{ending}{after}'


def _sentences(text):
    # The model menu drops a sentence duplicated inside a longer one.
    # Here each boundary is literal and all clauses must match in full.
    return [part + '。' for part in text[:-1].split('。')] if text.endswith('。') else []


def _same_consultation(first, sentence):
    repeat = _AGAIN.fullmatch(sentence)
    return (repeat is not None and repeat['person'] == first['person']
            and (not repeat['topic'] or repeat['topic'] == first['topic']))


def _account(sentences):
    if not sentences or not (first := _FIRST.fullmatch(sentences[0])):
        return
    continued = _same_consultation(first, sentences[-1])
    if continued:
        sentences = sentences[:-1]
    if len(sentences) not in (4, 5):
        return
    last = _DECISION.fullmatch(sentences[-1])
    if not last:
        return
    # A first-person report of a writing error is different from a
    # decision followed by a new decision. An unqualified 訂正 does
    # not establish either history; only use the corrected statement.
    old = _MISTAKE.fullmatch(sentences[-2])
    if old:
        kind, again = 'written', sentences[-3]
        if not last['start'] or not last['past']:
            return
        if len(sentences) == 5:
            earlier = _DECISION.fullmatch(sentences[1])
            if (not earlier or earlier['action'] != old['action'] or earlier['start']
                    or earlier['past'] or earlier['why'] or earlier['change']):
                return
    else:
        old = _DECISION.fullmatch(sentences[1])
        if (not old or old['start'] or old['past'] or old['why'] or old['change']
                or last['start'] or last['past']):
            return
        kind, again = 'changed', sentences[2]
        if len(sentences) == 5:
            if sentences[3] not in ('訂正。', '訂正します。') or last['change']:
                return
            kind = 'latest'
        # Two different venues can both be used. Require explicit
        # replacement before describing a change in that case.
        if old['verb'] and kind == 'changed' and not last['change']:
            return
    if not _same_consultation(first, again):
        return
    if old.group('activity', 'verb') != last.group('activity', 'verb') or old['action'] == last['action']:
        return
    if old['activity'] and not any(m['action'].endswith('する') for m in (old, last)):
        return
    if not source_context_allows_finite_hints(
            first['person'], first['topic'], old['action'], last['action'], last['why'] or ''):
        return
    return _Revision(first['person'], first['topic'], kind, old['action'], last['action'], last['why'] or '', continued)


def revised_choice(record, fields, origins):
    if set(fields) != {'memo'}:
        return
    field, text = fields['memo']
    number = field['field']
    sentences = _sentences(text)
    if (field['text'] != text or not field.get('fragment_is_complete_field', True)
            or ''.join(sentences) != text or not (account := _account(sentences))):
        return
    readings = origins.get(number, ())
    if not readings or any(mode != 'RECORDED' for mode, _ in readings):
        return
    citations = [(number, quote) for _, quote in readings]
    # The opening may be absent from the model's citations. Recover only
    # the explicit first-person consultation repeated verbatim in the
    # cited second exchange, never a decision, another speaker or answer.
    if not all(_covers(text, number, s, citations) for s in sentences[1:]):
        return
    # An identical consultation can appear both before and after the
    # correction. A passage covering only the earlier occurrence cannot
    # establish the later one. Require an unambiguous citation of the tail.
    if (account.continued and text.count(sentences[-1]) > 1
            and not any(q.endswith(sentences[-1]) and text.endswith(q) and text.count(q) == 1
                        for _, q in readings)):
        return
    if not _covers(text, number, sentences[0], citations):
        if field['source_role'] != 'ORIGINAL_INPUT' or not any(sentences[0] in s for s in sentences[1:]):
            return
    return WrittenChoice(record, (dict(field=number, quote=text),), account.final, sentences[0][:-1],
                         (account.label,), 'revised_consultations', paired_topic=account.person + 'に' + account.topic)


def prefer_stated_reasons(cases):
    # A reflection can restate the same consultation with its reason.
    # Prefer that complete source, including its own evidence ID. Never
    # attach the reason to a separate record that did not state one.
    accounts = [_account(_sentences(c.roots[0]['quote'])) for c in cases]
    explained = {(a.kind, a.before, a.final, a.continued) for a in accounts if a.reason}
    primary, fallback = [], []
    for choice, a in zip(cases, accounts, strict=True):
        if not a.reason and (a.kind, a.before, a.final, a.continued) in explained:
            fallback.append(choice)
        else:
            primary.append(choice)
    return primary + fallback


def comparison(explanations):
    accounts = [_account(_sentences(text)) for text in explanations]
    if len(accounts) != 2 or not all(accounts):
        return
    a, b = accounts
    if (a.person, a.topic) != (b.person, b.topic) or a.label == b.label:
        return
    title = f'{a.person}に{a.topic}について相談したときの判断'
    criterion = f'どちらの記録でも、{a.person}に{a.topic}について繰り返し相談しています。'

    def describe(detail):
        return criterion + a.describe(detail) + '別の記録では、' + b.describe(detail)

    brief, detail = describe(False), describe(True)
    if max(len(brief), len(detail)) > 360:
        return
    return dict(title=title, criterion=criterion, description=brief, detail=detail,
                labels=[a.label, b.label], contexts=[a.context, b.context], summarize_reasons=True)
