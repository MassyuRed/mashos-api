"""Bind a stated purpose to its numbered review of the same written material."""
from dataclasses import dataclass
import re
from unicodedata import normalize

from .diary_options import _covers
from .returned_topic import covers_return, returned_clause
from .ordinary_choice_evidence import _NAMED_CONTEXT, WrittenChoice, source_context_allows_finite_hints


REVIEW_EDGE = '回ごとに書かれた理由'
UNNUMBERED_EDGE = '記録にある理由'
REVIEW_EDGES = (REVIEW_EDGE, UNNUMBERED_EDGE)
_ACTOR = r'(?:私|わたし|僕|ぼく|俺|自分)[はが]、?'
_TIME = r'(?:朝|昼|夜|今朝|昨夜|午前中|午前|午後|夕方|昼休み|早朝|[0-9０-９]{1,2}時)'
_DIGIT = r'(?:[一二三四五六七八九十]|[1-9１-９][0-9０-９]?)'
_HEADER = re.compile(
    rf'(?P<before>{_ACTOR})?(?P<time>{_TIME})(?:は|に|には)?、?(?(before)|{_ACTOR})'
    rf'(?P<object>{_NAMED_CONTEXT})を(?P<count>{_DIGIT})(?P<unit>回|度)'
    r'(?P<verb>読み返|見直|見返|書き直)(?:した|しました)。')
_GOAL = (
    rf'(?P<reason>(?:{_NAMED_CONTEXT}|読み方|間違い|誤り|言い回し)を'
    r'(?:確かめ|確認し|見つけ|調べ|直し|覚え|練習し|整理し|調整し|減らし)たかった)(?:から|ため)(?:だ|です)。')
_PURPOSE = re.compile(rf'(?P<index>{_DIGIT})(?P<unit>回|度)目は、?{_GOAL}')
_NUMBERS = str.maketrans('一二三四五六七八九', '123456789')


def candidate(text):
    return bool(_HEADER.match(text))


def _number(value):
    return 10 if value == '十' else int(normalize('NFKC', value).translate(_NUMBERS))


@dataclass(frozen=True)
class _Review:
    when: str
    subject: str
    count: str
    verb: str
    reasons: tuple
    incomplete: bool

    @property
    def topic(self):
        return f'{self.subject}を{self.verb}した'

    @property
    def label(self):
        return f'{self.when}、{self.subject}を{self.count}{self.verb}した'


def _read(text):
    if not text.endswith('。'):
        return
    header = _HEADER.match(text)
    if not header or _number(header['count']) < 3:
        return
    # A named report is the direct object of 見直した / 読み返した.
    # The contained の報告 is not an attribution to another speaker.
    context = header['object'].removesuffix('の報告書')
    reasons = {}
    sentences = [part + '。' for part in text[header.end():-1].split('。')]
    if len(sentences) == 2:
        name = header['object']
        clause = returned_clause(*sentences, {name, name.split('の')[-1]})
        if clause:
            returned = re.fullmatch(rf"(?:{header['verb']}した(?:のは|理由は)|理由は)?、?{_GOAL}", clause)
            if returned and source_context_allows_finite_hints(context, returned['reason']):
                return _Review(header['time'], name, header['count'] + header['unit'],
                               header['verb'], (('', returned['reason']),), False)
            sentences = [clause]
    for sentence in sentences:
        purpose = _PURPOSE.fullmatch(sentence)
        if not purpose or not source_context_allows_finite_hints(context, purpose['reason']):
            return
        index = _number(purpose['index'])
        if index > _number(header['count']) or index in reasons:
            return
        ordinal = purpose['index'] + purpose['unit'] + '目'
        reasons[index] = (ordinal, purpose['reason'])
    return _Review(header['time'], header['object'], header['count'] + header['unit'],
                   header['verb'], tuple(reasons[k] for k in sorted(reasons)), len(reasons) < _number(header['count']))


def review_choice(record, fields, origins):
    from .semantic_admission import _semantic_qualification_spans

    if set(fields) != {'memo'}:
        return
    field, text = fields['memo']
    number = field['field']
    if (field['source_role'] not in ('ORIGINAL_INPUT', 'USER_DEEP_INSIGHT_ANSWER')
            or not field.get('fragment_is_complete_field', True) or field['text'] != text
            or any(mode != 'RECORDED' for mode, _ in origins.get(number, ()))):
        return
    review = _read(text)
    if not review:
        return
    sentences = _semantic_qualification_spans(text)
    citations = [(number, quote) for _, quote in origins.get(number, ())]
    if (not covers_return(text, number, sentences, origins)
            and (''.join(sentences) != text or not all(_covers(text, number, s, citations) for s in sentences))):
        return
    roots = tuple(dict(field=number, quote=s) for s in sentences)
    return WrittenChoice(record, roots, review.reasons[0][1], sentences[0], (review.topic,),
                         'repeated_review', paired_topic=review.topic)


def comparison(explanations):
    records = [_read(text) for text in explanations]
    if len(records) != 2 or not all(records) or records[0].topic != records[1].topic:
        return
    if {reason for _, reason in records[0].reasons} == {reason for _, reason in records[1].reasons}:
        return
    labels, contexts, brief, details = [], [], [], []
    for record in records:
        lead = '別の記録では、' if brief else ''
        when = record.when + ('、' if record.when in ('昨夜', '今朝') else 'に')
        start = f'{lead}{when}{record.subject}を{record.count}{record.verb}しました。'
        brief.append(start)
        details.append(start)
        if not record.reasons[0][0]:
            reason = record.reasons[0][1]
            note = '何回目のことかは書かれていません'
            labels.append(record.label + '（何回目の理由かは不明）')
            contexts.append(['記録にある理由', reason + '。' + note])
            brief.append(f'理由は「{reason}」です。')
            details.append(f'{record.verb}した理由として「{reason}」と書いています。')
            if any(r.reasons[0][0] for r in records):
                brief.append(note + '。')
                details.append(note + '。')
            continue
        labels.append(record.label + '（' + '・'.join(n for n, _ in record.reasons) + 'の理由）')
        why = []
        for order, reason in record.reasons:
            why.append(f'{order}は{reason}')
            brief.append(f'{order}は、{reason}からです。')
            details.append(f'{order}に{record.verb}したのは、{reason}からです。')
        if record.incomplete:
            why.append('ほかの回の理由は書かれていません')
            if not all(r.incomplete for r in records):
                brief.append(why[-1] + '。')
                details.append(why[-1] + '。')
        contexts.append(['選んだ理由', '。'.join(why)])
    if not any(r.reasons[0][0] for r in records):
        note = 'どちらも、何回目のことかは書かれていません。'
        brief.append(note)
        details.append(note)
    if all(r.incomplete for r in records):
        other = 'どちらの記録にも、ほかの回の理由は書かれていません。'
        brief.append(other)
        details.append(other)
    if labels[0] == labels[1]:
        labels = ['一方の記録／' + labels[0], 'もう一方の記録／' + labels[1]]
    if (max(map(len, labels)) > 52 or max(len(c[1]) for c in contexts) > 160
            or max(len(''.join(brief)), len(''.join(details))) > 360):
        return
    edge = REVIEW_EDGE if all(r.reasons[0][0] for r in records) else UNNUMBERED_EDGE
    return dict(edge=edge, title=records[0].topic + '理由', criterion=brief[0], description=''.join(brief),
                detail=''.join(details), labels=labels, contexts=contexts, summarize_reasons=True)
