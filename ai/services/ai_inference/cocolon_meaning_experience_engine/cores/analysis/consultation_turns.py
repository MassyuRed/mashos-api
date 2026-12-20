"""Reconstruct both directions of a consultation from complete first-person accounts."""
import re
from dataclasses import dataclass

from .diary_options import _covers
from .ordinary_choice_evidence import WrittenChoice, source_context_allows_finite_hints


CONSULT_EDGE = '相談を聞いた理由と相談した理由'
_PERSON = r'(?P<person>友人|友達|友だち|親友|同僚|先輩|後輩|上司|先生|同級生|パートナー|祖父|祖母|父|母|兄|姉|弟|妹)'
_TOPIC = r'(?P<topic>[一-龥々ァ-ヴー]{1,8}(?:の[一-龥々ァ-ヴー]{1,6})?)(?:について|の)'
_SELF = r'(?:私|わたし|僕|ぼく|俺)[はが]、?'
_REASON = (r'(?P<reason>(?:もっと|よく|詳しく|ちゃんと)?(?:[一-龥々ァ-ヴー]{1,8}の)?'
           r'(?:[一-龥々ァ-ヴー]{1,10}|気持ち|進め方|考え方|決め方|やり方|悩み|話の続き)を'
           r'(?:知り|聞き|確かめ|決め|整理し|理解し|確認し|伝え|教えてもらい|もらい|受け止め)た'
           r'|(?:少しでも)?(?:力|支え)になりた|一緒に考えた|安心してほし|意見がほし)'
           r'(?:かった(?:ので|から)|くて)、?')
# Accept the subject on either side of the reason. No omitted or third-person actor.
_CAUSE = rf'(?:(?P<before>{_SELF}))?{_REASON}(?(before)|{_SELF})'
_RECEIVED = re.compile(_PERSON + r'から' + _TOPIC + r'相談(?:された。|を受けた。|され、|を受け、)'
                       + _CAUSE + r'(?P<listening>(?:最後まで|黙って|じっくり|ゆっくり|静かに)?話を聞)いた。')
_ASKED = re.compile(_CAUSE + _PERSON + r'に' + _TOPIC + r'相談を?した。')
_CHANGE = re.compile(r'(?:その後|そのあと|次に|今度は|続いて|それから|その次に)、?')


@dataclass(frozen=True)
class _Turn:
    person: str
    topic: str
    why: str
    listening: str | None

    @property
    def label(self):
        if self.listening:
            return f'{self.topic}について{self.person}の話を聞いた'
        return f'{self.person}に{self.topic}の相談をした'

    def describe(self, *, detail):
        if self.listening:
            start = f'{self.person}から{self.topic}の相談を受けたとき、'
            if detail:
                return f'{start}{self.listening}いたのは、{self.why}からです。'
            return f'{start}{self.why}ので、{self.listening}きました。'
        if detail:
            return f'{self.why.removesuffix("かった")}くて、{self.person}に{self.topic}について相談しました。'
        return f'{self.why}ので、{self.person}に{self.topic}について相談しました。'


def _turns(text):
    # Consume the entire account. A later correction, another speaker or
    # an unconnected decision must not shift a motive to the next turn.
    parts = _CHANGE.split(text)
    if len(parts) != 2:
        return
    for patterns in ((_RECEIVED, _ASKED), (_ASKED, _RECEIVED)):
        matches = [p.fullmatch(t) for p, t in zip(patterns, parts, strict=True)]
        if not all(matches) or matches[0]['person'] != matches[1]['person']:
            continue
        if not all(source_context_allows_finite_hints(m['topic'], m['reason']) for m in matches):
            return
        return tuple(_Turn(m['person'], m['topic'], m['reason'] + 'かった', m.groupdict().get('listening'))
                     for m in matches)


def consultation_choice(record, fields, origins):
    from .semantic_admission import _semantic_qualification_spans

    if set(fields) != {'memo'}:
        return
    field, text = fields['memo']
    number = field['field']
    if (field['text'] != text or not field.get('fragment_is_complete_field', True)
            or any(mode != 'RECORDED' for mode, _ in origins.get(number, ()))):
        return
    turns = _turns(text)
    if not turns:
        return
    # A model can group the first reason and the second action together.
    # Require every sentence as an independently cited recorded fact and
    # recover the pairing from grammar, never from the order of citations.
    sentences = _semantic_qualification_spans(text)
    citations = [(number, quote) for _, quote in origins.get(number, ())]
    if ''.join(sentences) != text or not all(_covers(text, number, s, citations) for s in sentences):
        return
    roots = tuple(dict(field=number, quote=s) for s in sentences)
    heard = next(t for t in turns if t.listening)
    return WrittenChoice(record, roots, heard.why, heard.listening + 'いた', tuple(t.label for t in turns),
                         'consultation_turns', paired_topic=turns[0].person)


def comparison(explanations):
    groups = [_turns(text) for text in explanations]
    if len(groups) != 2 or not all(groups) or groups[0][0].person != groups[1][0].person:
        return
    person = groups[0][0].person
    labels, contexts, brief, details = [], [], [], []
    for first, second in groups:
        labels.append(f'{first.label}／{second.label}')
        reasons = [f'{t.topic}の{"話を聞いた" if t.listening else "相談をした"}のは、{t.why}から'
                   for t in (first, second)]
        contexts.append(['選んだ理由', '。'.join(reasons)])
        for lines, detail in ((brief, False), (details, True)):
            prefix = '別の記録では、' if lines else ''
            lines.append(prefix + first.describe(detail=detail) + 'その後、' + second.describe(detail=detail))
    if (labels[0] == labels[1] or max(map(len, labels)) > 52
            or max(len(c[1]) for c in contexts) > 160):
        return
    title = f'{person}の相談を聞いたときと、自分から相談したとき'
    # The edge caption must still cover both records when the full
    # explanation is too long to fit on the edge.
    criterion = 'どちらの記録でも、相談する側と話を聞く側が途中で入れ替わっています。'
    brief.insert(0, criterion)
    if bool(groups[0][0].listening) != bool(groups[1][0].listening):
        details.insert(0, f'{person}の話を聞いてから自分の相談をしたときも、先に自分の相談をしたときもあります。')
    if max(len(''.join(brief)), len(''.join(details))) > 360:
        return
    return dict(title=title, criterion=criterion, description=''.join(brief), detail=''.join(details),
                labels=labels, contexts=contexts)
