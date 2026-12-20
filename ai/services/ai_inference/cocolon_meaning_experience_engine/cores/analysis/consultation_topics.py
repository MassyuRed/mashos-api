"""Keep the person, direction and motive together when a consultation topic repeats."""
from dataclasses import dataclass
import re

from .consultation_turns import _ACTION_START, _CHANGE, _REASON, _ROLE, _Turn, _consultation_patterns
from .diary_options import _covers
from .ordinary_choice_evidence import WrittenChoice, source_context_allows_finite_hints


TOPIC_EDGE = '同じ話題での相談'
_NAME = r'(?:[一-龥々]{1,4}|[ァ-ヴー]{2,7}|[A-ZＡ-Ｚ])さん'
_PERSON = rf'(?P<person>{_ROLE}|叔母|伯母|叔父|伯父|{_NAME})'
_RECEIVED, _ASKED = _consultation_patterns(_PERSON)
_SAME_RECEIVED, _SAME_ASKED = _consultation_patterns(_PERSON, r'も?同じ(?:用件|件|話題)(?:について|の|で)')
_BACK = re.compile(r'(?P<topic>[^。、]{1,15})の話に戻(?:って|り)、')
_BACK_BOUNDARY = re.compile(r'(?<=。)(?=[^。、]{1,15}の話に戻(?:って|り)、)')
_AGAIN = _PERSON + r'に(?:改めて|また|もう一度)?(?P<verb>相談を?した)。'
_EXPLICIT = re.compile(_ACTION_START + _AGAIN)
_ELLIPTICAL = re.compile(rf'(?:{_REASON})?' + _AGAIN)


@dataclass(frozen=True)
class _TopicTurn(_Turn):
    returning: bool = False

    @property
    def heading(self):
        if self.returning:
            return f'{self.topic}の話に戻って{self.person}に相談した'
        return self.label

    def sentence(self, detail):
        text = self.describe(detail=detail)
        if self.returning:
            # Name the earlier topic once. Never supply an ordinal.
            text = f'{self.topic}の話に戻り、' + text.replace(f'{self.person}に{self.topic}について', self.person + 'に')
        return text


def _account(text):
    parts = [p for section in _CHANGE.split(text) for p in _BACK_BOUNDARY.split(section)]
    if not 1 <= len(parts) <= 4:
        return
    turns = []
    for index, part in enumerate(parts):
        back = _BACK.match(part)
        if back:
            # Only an explicit return to an earlier topic, with a different
            # subject matter in between, can bind the final consultation.
            if index < 2 or index != len(parts) - 1:
                return
            topic = turns[0].topic if back['topic'] == '最初' else back['topic']
            body = part[back.end():]
            match = _EXPLICIT.fullmatch(body)
            if not match and all(not t.listening for t in turns):
                # Omitted I is readable here only with uninterrupted
                # first-person agency and a separately named recipient.
                match = _ELLIPTICAL.fullmatch(body)
            if (not match or topic == turns[-1].topic
                    or not any(t.topic == topic and t.person == match['person'] for t in turns[:-1])):
                return
            listening = None
        else:
            match = _RECEIVED.fullmatch(part) or _ASKED.fullmatch(part)
            if match:
                topic = match['topic']
            else:
                # 同じ件 needs a unique subject earlier in this memo.
                # Never borrow a topic from another record or question.
                match = _SAME_RECEIVED.fullmatch(part) or _SAME_ASKED.fullmatch(part)
                if not match or len({t.topic for t in turns}) != 1:
                    return
                topic = turns[0].topic
            listening = match.groupdict().get('listening')
            if any((t.topic, t.person, bool(t.listening)) == (topic, match['person'], bool(listening)) for t in turns):
                return
        why = match['reason'] + 'かった' if match['reason'] else ''
        if not source_context_allows_finite_hints(match['person'], topic, why):
            return
        verb = listening + 'いた' if listening else match['verb']
        turns.append(_TopicTurn(match['person'], topic, why, listening, verb, bool(back)))
    if not any(t.why for t in turns):
        return
    if not turns[-1].returning and len({t.topic for t in turns}) != 1:
        return
    return turns[-1].topic, turns


def topic_choice(record, fields, origins):
    from .semantic_admission import _semantic_qualification_spans

    if set(fields) != {'memo'}:
        return
    field, text = fields['memo']
    number = field['field']
    if (field['text'] != text or not field.get('fragment_is_complete_field', True)
            or not (account := _account(text))):
        return
    topic, turns = account
    readings = origins.get(number, ())
    if any(mode != 'RECORDED' for mode, _ in readings):
        # The writer can label the entire memo as a wish because it starts
        # with a purpose. Require a separate, explicit first-person past
        # action for each recipient. No fragments, omissions or mixed modes.
        if (field['source_role'] != 'ORIGINAL_INPUT' or readings != [('PERSON_WISH', text)]
                or len({t.person for t in turns}) < 2
                or any(t.listening or t.returning or not t.why for t in turns)):
            return
    sentences = _semantic_qualification_spans(text)
    citations = [(number, quote) for _, quote in readings]
    if ''.join(sentences) != text:
        return
    covered = [_covers(text, number, s, citations) for s in sentences]
    if not all(covered):
        # The model may cite the opening exchanges twice and omit the
        # return. Recover only a final, fully parsed sentence in the same
        # original memo. All preceding actions must be independently
        # cited first-person consultations, with one exact antecedent.
        last = turns[-1]
        if (field['source_role'] != 'ORIGINAL_INPUT' or not last.returning
                or len(sentences) != len(turns) or not all(covered[:-1])
                or last.topic + 'の話に戻' not in sentences[-1]
                or any(t.listening for t in turns)
                or any(mode != 'RECORDED' or quote not in sentences[:-1] for mode, quote in readings)
                or sum(t.topic == last.topic for t in turns[:-1]) != 1):
            return
    chosen = next(t for t in turns if t.why)
    return WrittenChoice(record, (dict(field=number, quote=text),), chosen.why, chosen.verb,
                         tuple(t.heading for t in turns), 'topic_consultations', paired_topic=topic)


def _overview(topic, groups):
    returns = [g[-1].returning for g in groups]
    if any(returns):
        where = 'どちらの記録でも' if all(returns) else ('一つ目の記録では' if returns[0] else '二つ目の記録では')
        return f'{topic}の話に戻ったときの相談', f'{where}、別の話題を挟んで{topic}の相談に戻っています。'
    heard, asked = [], []
    for group in groups:
        for t in group:
            people = heard if t.listening else asked
            if t.person not in people:
                people.append(t.person)
    if len(set(heard + asked)) < 2:
        return
    listeners, recipients = 'と'.join(heard), 'と'.join(asked)
    if not asked:
        return f'{topic}について相談を受けたとき', f'{topic}について、{listeners}の相談をそれぞれ聞いています。'
    if not heard:
        return f'{topic}について相談した相手', f'{topic}について、{recipients}にそれぞれ相談しています。'
    to_whom = '' if set(heard) == set(asked) else recipients + 'に'
    return (f'{topic}の相談を聞いたときと、自分から相談したとき',
            f'{topic}について、{listeners}の相談を聞いたときも、{to_whom}自分から相談したときもあります。')


def _label(group):
    if len(group) == 1:
        return group[0].heading
    # The diagram has three lines. State the topic only once for
    # consecutive consultations in the same direction.
    people = '、'.join(t.person for t in group)
    if all(t.listening for t in group):
        return f'{group[0].topic}の相談を{people}の順に聞いた'
    if all(not t.listening for t in group):
        if group[-1].returning:
            return '、'.join(f'{t.person}に{t.topic}' for t in group) + 'の相談'
        return f'{group[0].topic}は{people}の順に相談した'
    return '／'.join(t.heading for t in group)


def comparison(explanations):
    accounts = [_account(text) for text in explanations]
    if len(accounts) != 2 or not all(accounts) or accounts[0][0] != accounts[1][0]:
        return
    groups = [turns for _, turns in accounts]
    if not (overview := _overview(accounts[0][0], groups)):
        return
    title, criterion = overview
    labels, contexts = [], []
    brief, details = [criterion], [criterion]
    for index, group in enumerate(groups):
        labels.append(_label(group))
        reasons = [f'{t.heading}のは、{t.why}から' for t in group if t.why]
        contexts.append(['選んだ理由' if len(reasons) == len(group) else '記録にある理由', '。'.join(reasons)])
        for i, t in enumerate(group):
            link = ('別の記録では、' if index else '') if i == 0 else ('', '次に、', 'その後、', '続いて、')[i]
            if t.returning:
                link = ''
            brief.append(link + t.sentence(False))
            details.append(link + t.sentence(True))
    if (labels[0] == labels[1] or max(map(len, labels)) > 52 or max(len(c[1]) for c in contexts) > 160
            or max(len(''.join(brief)), len(''.join(details))) > 360):
        return
    return dict(title=title, criterion=criterion, description=''.join(brief), detail=''.join(details),
                labels=labels, contexts=contexts, summarize_reasons=True)
