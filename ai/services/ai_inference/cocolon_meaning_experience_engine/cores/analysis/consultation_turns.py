"""Reconstruct both directions of a consultation from complete first-person accounts."""
import re
from dataclasses import dataclass

from .diary_options import _covers
from .ordinary_choice_evidence import WrittenChoice, source_context_allows_finite_hints


CONSULT_EDGE = '相談を聞いた理由と相談した理由'
_ROLE = r'友人|友達|友だち|親友|同僚|先輩|後輩|上司|先生|同級生|パートナー|祖父|祖母|父|母|兄|姉|弟|妹'
_PERSON = rf'(?P<person>{_ROLE})'
_TOPIC = r'(?P<topic>[一-龥々ァ-ヴー]{1,8}(?:の[一-龥々ァ-ヴー]{1,6})?)(?:について|の)'
_SELF = r'(?:私|わたし|僕|ぼく|俺)[はが]、?'
_REASON = (r'(?P<reason>(?:もっと|よく|詳しく|ちゃんと)?(?:[一-龥々ァ-ヴー]{1,8}の)?'
           r'(?:[一-龥々ァ-ヴー]{1,10}|気持ち|進め方|考え方|決め方|やり方|悩み|話の続き)を'
           r'(?:知り|聞き|確かめ|決め|整理し|理解し|確認し|伝え|教えてもらい|もらい|受け止め)た'
           r'|(?:少しでも)?(?:力|支え)になりた|一緒に考えた|安心してほし|意見がほし)'
           r'(?:かった(?:ので|から)|くて)、?')
# Accept the subject on either side of the reason. No omitted or third-person actor.
_CAUSE = rf'(?:(?P<before>{_SELF}))?{_REASON}(?(before)|{_SELF})'
_ACTION_START = rf'(?:{_CAUSE}|{_SELF})'


def _consultation_patterns(person, topic=_TOPIC):
    received = re.compile(person + r'から' + topic + r'相談(?:された。|を受けた。|され、|を受け、)'
                          + _ACTION_START + r'(?P<listening>(?:最後まで|黙って|じっくり|ゆっくり|静かに)?話を聞)いた。')
    asked = re.compile(_ACTION_START + person + r'に' + topic + r'(?P<verb>相談を?した)。')
    return received, asked


_RECEIVED, _ASKED = _consultation_patterns(_PERSON)
_CHANGE = re.compile(r'(?:その後|そのあと|次に|今度は|続いて|それから|その次に)、?')


@dataclass(frozen=True)
class _Turn:
    person: str
    topic: str
    why: str
    listening: str | None
    verb: str

    @property
    def label(self):
        if self.listening:
            return f'{self.topic}について{self.person}の話を聞いた'
        return f'{self.person}に{self.topic}の相談をした'

    @property
    def action(self):
        return self.topic + ('の話を聞いた' if self.listening else 'の相談をした')

    def describe(self, *, detail):
        if not self.why:
            if self.listening:
                return f'{self.person}から{self.topic}の相談を受け、{self.listening}きました。'
            return f'{self.person}に{self.topic}について相談しました。'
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
    if not 2 <= len(parts) <= 4:
        return
    turns = []
    for part in parts:
        match = _RECEIVED.fullmatch(part) or _ASKED.fullmatch(part)
        if not match:
            return
        listening = match.groupdict().get('listening')
        if turns and (match['person'] != turns[0].person or bool(listening) == bool(turns[-1].listening)):
            return
        why = match['reason'] + 'かった' if match['reason'] else ''
        if (len(parts) == 2 and not why) or not source_context_allows_finite_hints(match['topic'], why):
            return
        verb = listening + 'いた' if listening else match['verb']
        turns.append(_Turn(match['person'], match['topic'], why, listening, verb))
    # Do not attach an unnumbered reason to an indistinguishable action.
    if any(t.why for t in turns) and len({t.action for t in turns}) == len(turns):
        return tuple(turns)


def _confirmed_actions(text, number, sentences, citations):
    # A closed first-person memo can contain more separate sentences than
    # the selected evidence slots. Require two distinct, complete self
    # actions (one with its reason), not two copies of the same citation.
    confirmed = [s for s in sentences if s.endswith(('相談した。', '相談をした。', '話を聞いた。'))
                 and _covers(text, number, s, citations)]
    return len(set(confirmed)) >= 2 and any(re.search(_REASON, s) for s in confirmed)


def consultation_choice(record, fields, origins, *, recurring=False):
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
    # Recover the pairing from complete clauses, not citation order.
    # The previous two-turn reading still requires every sentence cited.
    sentences = _semantic_qualification_spans(text)
    citations = [(number, quote) for _, quote in origins.get(number, ())]
    if ''.join(sentences) != text:
        return
    complete = all(_covers(text, number, s, citations) for s in sentences)
    if len(turns) > 2:
        if not recurring or (not complete and (field['source_role'] != 'ORIGINAL_INPUT'
                or not _confirmed_actions(text, number, sentences, citations))):
            return
        # Cite the entire original, including the direction of every
        # consultation and turns with no stated motive.
        roots = (dict(field=number, quote=text),)
    elif complete:
        roots = tuple(dict(field=number, quote=s) for s in sentences)
    else:
        return
    motivated = [t for t in turns if t.why]
    chosen = next((t for t in motivated if t.listening), motivated[0])
    return WrittenChoice(record, roots, chosen.why, chosen.verb, tuple(t.label for t in turns),
                         'consultation_turns', paired_topic=turns[0].person)


def comparison(explanations):
    groups = [_turns(text) for text in explanations]
    if len(groups) != 2 or not all(groups) or groups[0][0].person != groups[1][0].person:
        return
    person = groups[0][0].person
    recurring = any(len(group) > 2 for group in groups)
    labels, contexts, brief, details = [], [], [], []
    for group in groups:
        labels.append('／'.join(t.action if recurring else t.label for t in group))
        reasons = [f'{t.action}のは、{t.why}から' for t in group if t.why]
        contexts.append(['選んだ理由' if len(reasons) == len(group) else '記録にある理由', '。'.join(reasons)])
        links = ('', '次に、', 'その後、', '続いて、') if recurring else ('', 'その後、')
        for lines, detail in ((brief, False), (details, True)):
            prefix = '別の記録では、' if lines else ''
            lines.append(prefix + ''.join(links[i] + t.describe(detail=detail) for i, t in enumerate(group)))
    if (labels[0] == labels[1] or max(map(len, labels)) > 52
            or max(len(c[1]) for c in contexts) > 160):
        return
    title = f'{person}の相談を聞いたときと、自分から相談したとき'
    # The edge caption must still cover both records when the full
    # explanation is too long to fit on the edge.
    criterion = 'どちらの記録でも、相談する側と話を聞く側が途中で入れ替わっています。'
    if recurring:
        first, second = (('一度', '二度', '三度')[len(group) - 2] for group in groups)
        if first == second:
            criterion = f'どちらの記録でも、相談する側と聞く側が{first}入れ替わっています。'
        else:
            criterion = f'相談する側と聞く側が、一つ目の記録では{first}、二つ目の記録では{second}入れ替わっています。'
    brief.insert(0, criterion)
    if recurring:
        details.insert(0, criterion)
    elif bool(groups[0][0].listening) != bool(groups[1][0].listening):
        details.insert(0, f'{person}の話を聞いてから自分の相談をしたときも、先に自分の相談をしたときもあります。')
    if max(len(''.join(brief)), len(''.join(details))) > 360:
        return
    return dict(title=title, criterion=criterion, description=''.join(brief), detail=''.join(details),
                labels=labels, contexts=contexts, summarize_reasons=recurring)
