"""Keep the stated time, person and reason together across repeated contacts."""
from dataclasses import dataclass
import re
from unicodedata import normalize

from .activity_options import _CONTACT, _DIARY_LINK, _RELATIVE_CONTACT, _RESTATED, _UNSURE, _method_option, _option
from .diary_options import (
    _ADJACENT_LINK, _CONTACT_REATTRIBUTION, _OTHER_CONTACT, _QUALIFICATION,
    _RESTATED_EXCLUSION, _covers, _desire,
)
from .ordinary_choice_evidence import (
    _NAMED_CONTEXT, _OTHER_ACTOR, _START_OF_SCENE, _STOPS, WrittenChoice, source_context_allows_finite_hints,
)

CONTACT_EDGE = '連絡したときの事情'
_CLOCK = (r'(?:午前|午後)?(?:[0-9０-９]{1,2}|[一二三四五六七八九十]{1,3})時(?:半|ごろ|頃)?|'
          r'早朝|今朝|今夜|昨夜|朝|昼休み|昼過ぎ|昼|夕方|夜|午前中|午後|午前')
_ORDINAL = r'最初|[一二三四五六七八九1-9１-９](?:回目|度目|通目)'
_TIME = re.compile(
    rf'(?P<when>{_CLOCK})(?:(?:の|(?:には|にも|は|に|も)?[、，, ]+)(?P<order>{_ORDINAL}))?'
    rf'|(?P<single>{_ORDINAL})')
_NUMBERED = re.compile(rf'(?P<to>[^、。]{{1,16}}に)(?P<order>{_ORDINAL})の(?P<action>電話.+|(?:メール|メッセージ|LINE|手紙)を送.+)')
_SEPARATOR = re.compile(r'(?:には|にも|は|に|も)?[、，, ]*')
_TWICE = re.compile(
    rf'(?P<clock>{_CLOCK}){_SEPARATOR.pattern}(?P<to>[^、。]{{1,16}}に)[二２2](?P<unit>回|度|通)'
    r'(?P<verb>電話(?:をかけ|を?し)(?:た|ました)|(?:メール|メッセージ|LINE|手紙)を(?:送った|送りました))。')
_NUMBERED_REASON = re.compile(
    r'(?P<order>[一二１２12](?:度目|回目|通目))は[、，, ]*(?P<reason>[^、，,。！？!?\n]{2,48})(?:から|ため)(?:だ|です)。')
# Alternate spellings must not create a second event.
_NUMBERS = str.maketrans('一二三四五六七八九', '123456789')
_FOCUS = re.compile(r'([^、。]{1,20})を(?:聞き|確認し|決め|知らせ|伝え|残し|見せ|添え|届け|相談し|尋ね)たかった')
_DELIVERY = re.compile(
    rf'(?P<to>[^、。]{{1,16}})に(?:(?P<item>{_NAMED_CONTEXT})を(?P<via>メール|LINE)で'
    rf'|(?P<channel>メール|LINE)で(?P<file>{_NAMED_CONTEXT})を)(?P<verb>送った|送りました)')
# 知らせたかった expresses a wish to pass information on. 知らなかった
# is an unrelated predicate and must still be excluded.
_INFORM = re.compile(r'(?:早く|すぐに?)?(?:(?:帰り|到着|出発|集合|迎え|予約)の)?'
                     r'(?:到着|出発|帰宅|無事|落とし物|忘れ物|時間|日時|時刻|場所|予定|日程|結果|変更)を知らせたかった')


@dataclass(frozen=True)
class _Contact:
    when: str
    person: str
    plain: str
    polite: str
    method: str
    reason: str = ''
    item: str = ''

    @property
    def focus(self):
        match = _FOCUS.fullmatch(self.reason)
        return match[1] if match else ''

    @property
    def key(self):
        slot = normalize('NFKC', self.when).translate(_NUMBERS).replace('最初', '1回目')
        return slot.replace('度目', '回目').replace('通目', '回目'), self.person, self.method

    @property
    def label(self):
        return f'{self.when}、{self.plain}' if self.when else self.plain

    def sentence(self, *, linked=False):
        if linked:
            return f'{self.when}、{self.reason}ので、{self.plain}。'
        return f'{self.label}のは、{self.reason}からだ。'


def candidate(text):
    return bool(_OTHER_CONTACT.search(text) and (
        _CONTACT.search(text) or _RELATIVE_CONTACT.search(text)
        or _DELIVERY.search(text) or _NUMBERED.search(text) or _TWICE.match(text)))


def _contact(when, text, reason=''):
    actual = re.sub(r'^(?:私|わたし|僕|ぼく|俺|自分)[はが][、，, ]*', '', text)
    if numbered := _NUMBERED.fullmatch(actual):
        if when and not re.fullmatch(_CLOCK, when):
            return
        when = (when + 'の' if when else '') + numbered['order']
        actual = text = numbered['to'] + numbered['action']
    delivery = _DELIVERY.fullmatch(actual)
    if delivery:
        if not source_context_allows_finite_hints(actual):
            return
        # Validate the recipient and reason with the existing method reader.
        # Restore the complete original object and verb below.
        stem = actual[:delivery.start('verb')]
        actual = delivery['to'] + 'に' + (delivery['via'] or delivery['channel']) + 'を送った'
        text = actual
    match = _CONTACT.fullmatch(actual) or _RELATIVE_CONTACT.fullmatch(actual)
    if (not match or when.endswith('通目') and match['verb'].startswith('電話')
            or _UNSURE.search(reason) or re.search(r'たぶん|多分|おそらく', reason)):
        return None
    if not reason or _INFORM.fullmatch(reason):
        option = _method_option(reason, 'ので', text, actual, relatives=True)
    else:
        option = _option(None, reason, 'ので', text, diary=True, relatives=True)
    if option and source_context_allows_finite_hints(actual):
        if delivery:
            return _Contact(when, match['person'], stem + '送った', stem + '送りました',
                            option.alternative, option.reason, delivery['item'] or delivery['file'])
        return _Contact(when, match['person'], option.plain, option.polite, option.alternative, option.reason)


def _parse(sentence):
    prefix = _TIME.match(sentence)
    if not _OTHER_CONTACT.search(sentence):
        return
    when, end = '', 0
    if prefix:
        when = prefix['when'] or prefix['single']
        if prefix['order']:
            when += 'の' + prefix['order']
        end = _SEPARATOR.match(sentence, prefix.end()).end()
    body = sentence[end:].removesuffix('。')
    if target := _RESTATED.fullmatch(body):
        return 'reason', _contact(when, target['target'], target['reason'])
    if direct := _DIARY_LINK.fullmatch(body):
        if prefix and end == prefix.end():  # Do not split 朝日を or 夜道を into a time and a reason.
            return
        reason = direct['reason'] + ('たかった' if direct['link'] == 'たくて' else '')
        return 'linked', _contact(when, direct['action'], reason)
    return 'action', _contact(when, body)


def _counted(sentences):
    # Resolve abbreviated 一度目 / 二度目 only for a complete account:
    # one actor, exactly two explicitly recorded contacts and exactly
    # one numbered explanation per contact. No nearest-event inference.
    if len(sentences) != 3 or not (header := _TWICE.fullmatch(sentences[0])):
        return
    action = header['to'] + header['verb']
    steps = {}
    for sentence in sentences[1:]:
        reason = _NUMBERED_REASON.fullmatch(sentence)
        if not reason or header['unit'] == '通' and header['verb'].startswith('電話'):
            return
        when = header['clock'] + 'の' + reason['order']
        step = _contact(when, action, reason['reason'])
        if not step:
            return
        steps[normalize('NFKC', reason['order'][0]).translate(_NUMBERS)] = step
    if set(steps) == {'1', '2'}:
        return [steps['1'], steps['2']]


def _event_key(step, kind):
    # A reason can distinguish an event only if the author connected
    # both in one sentence. It cannot resolve a later ambiguous のは.
    focus = step.focus if kind == 'linked' and step.when and not step.item else ''
    return step.key + (step.item, focus)


def _distinct(keys):
    by_method = {}
    for when, person, method, item, focus in keys:
        group = by_method.setdefault((when, person, method), [])
        if group and (not when or re.search(r'回目$', when)
                      or not (item and group[0][0] or focus and group[0][1])):
            return False
        group.append((item, focus))
    return True


def _read_events(fields, events, thoughts, origins):
    from .semantic_admission import _semantic_qualification_spans

    actions, reasons = {}, {}
    uncited = set()
    for name, (field, text) in fields.items():
        if (field['source_role'] not in ('ORIGINAL_INPUT', 'USER_DEEP_INSIGHT_ANSWER')
                or not field.get('fragment_is_complete_field', True) or field['text'] != text
                or _RESTATED_EXCLUSION.search(text)):
            return
        number = field['field']
        spans = set(_semantic_qualification_spans(text))
        sentences = [s.strip() for s in re.split(r'(?<=[。！？!?\r\n])', text) if s.strip()]
        citations = [(number, quote) for mode, quote in origins.get(number, ())
                     if mode == 'RECORDED' and (number, quote.strip(_STOPS)) in events]
        if counted := _counted(sentences):
            if (set(fields) != {'memo'} or not set(sentences) <= spans
                    or not _covers(text, number, sentences[0], citations)):
                return
            for sentence in sentences[1:]:
                passages = thoughts if _desire(_NUMBERED_REASON.fullmatch(sentence)['reason']) else events
                if not _covers(text, number, sentence, passages):
                    return
            return counted, tuple(dict(field=number, quote=s) for s in sentences)
        for sentence in sentences:
            parsed = _parse(sentence)
            if not parsed:
                if (not source_context_allows_finite_hints(sentence) or _QUALIFICATION.search(sentence)
                        or _OTHER_ACTOR.search(_START_OF_SCENE.sub('', sentence))
                        or _OTHER_CONTACT.search(sentence) or _ADJACENT_LINK.search(sentence)
                        or _CONTACT_REATTRIBUTION.search(sentence)):
                    return
                continue
            kind, contact = parsed
            if not contact or sentence not in spans or len(sentence) > 120:
                return
            key = _event_key(contact, kind)
            root = dict(field=number, quote=sentence)
            if kind != 'reason':
                # Only an independently recorded act can establish the event.
                if key in actions:
                    return
                if not _covers(text, number, sentence, citations):
                    uncited.add(key)
                actions[key] = (name, root, contact)
            if kind != 'action':
                passages = thoughts if _desire(contact.reason) else events
                if key in reasons or not _covers(text, number, sentence, passages):
                    return
                reasons[key] = (name, root, contact)
    if not reasons or not reasons.keys() <= actions.keys() or len({k[1] for k in actions}) != 1:
        return
    if not _distinct(actions):
        return
    if not all(k[0] for k in actions):
        # Without a time marker every method must be unique. One omitted
        # marker must not match whichever act still has no explanation.
        if any(k[0] for k in actions) or actions.keys() != reasons.keys():
            return
    if uncited:
        # A plan can select the explanations as a single passage.
        # Recover an omitted action only for an exact, closed account:
        # an uninterrupted list of distinct acts, then one fully named,
        # separately recorded explanation per act. No surrounding material,
        # partial target, competing reading or inferred event can enter.
        if (set(fields) != {'memo'} or actions.keys() != reasons.keys()
                or any(step.reason for _, _, step in actions.values())):
            return
        field, text = fields['memo']
        number = field['field']
        if (field['source_role'] != 'ORIGINAL_INPUT'
                or any(mode != 'RECORDED' for mode, _ in origins.get(number, ()))
                or ''.join(root['quote'] for _, root, _ in (*actions.values(), *reasons.values())) != text):
            return
        for key, (_, root, _) in actions.items():
            cause = reasons[key][1]['quote']
            if (not root['quote'].endswith('。')
                    or not cause.startswith((root['quote'][:-1] + 'のは', root['quote'][:-1] + '理由は'))
                    or not _covers(text, number, cause, events)):
                return
    steps, roots = [], []
    for key, (name, act, action) in actions.items():
        if key not in reasons:
            continue
        source, cause, step = reasons[key]
        if name == source:
            text = fields[name][1]
            if text.index(act['quote']) > text.index(cause['quote']):
                return
        elif (name, source) != ('memo_action', 'memo'):
            return
        if action.plain != step.plain:
            return
        steps.append(step)
        roots.append(act)
        if cause != act:
            roots.append(cause)
    return steps, tuple(roots)


def timed_choice(record, fields, events, thoughts, origins):
    if not any(candidate(text) for _, text in fields.values()):
        return
    parsed = _read_events(fields, events, thoughts, origins)
    if not parsed:
        return
    steps, roots = parsed
    return WrittenChoice(record, roots, steps[0].reason, roots[0]['quote'].removesuffix('。'),
                         tuple(dict.fromkeys(s.method for s in steps)), 'timed_contacts', paired_topic=steps[0].person)


def passage(roots):
    steps = _counted([r['quote'] for r in roots])
    if not steps:
        steps = [s for r in roots if (s := _parse(r['quote'])[1]).reason]
    slots = [s.key for s in steps]
    return ''.join(s.sentence(linked=not s.item and slots.count(s.key) > 1) for s in steps)


def _saved(text):
    if not text.endswith('。'):
        return
    steps, keys = [], set()
    for sentence in text[:-1].split('。'):
        parsed = _parse(sentence + '。')
        if not parsed or parsed[0] not in ('reason', 'linked') or not parsed[1]:
            return
        kind, step = parsed
        key = _event_key(step, kind)
        if key in keys or step.sentence(linked=kind == 'linked') != sentence + '。':
            return
        keys.add(key)
        steps.append(step)
    if _distinct(keys):
        return steps


def comparison(explanations):
    """Recheck the saved time and explanation for every branch before opening Premium."""
    groups = [_saved(text) for text in explanations]
    if not all(groups):
        return
    steps = [step for group in groups for step in group]
    people = {s.person for s in steps}
    if len(people) != 1 or len({s.reason for s in steps}) < 2:
        return
    # Two untimed single actions already have a dedicated reading.
    if len(steps) == 2 and not all(s.when for s in steps):
        return
    person = steps[0].person
    title = person + ('に電話した理由' if all(s.method == '電話' for s in steps) else 'に連絡した理由')
    labels, contexts, brief, details = [], [], [], []
    for group in groups:
        slots = [s.key for s in group]
        captions = []
        same_time = len(group) != len({s.when for s in group})
        reasons = []
        for s in group:
            repeated = slots.count(s.key) > 1
            clock, _, number = s.when.partition('の')
            if number and len(group) > 1 and s.method == '電話':
                call = f'{person}に{number}の電話をかけ'
                captions.append(f'{clock}、{person}への電話（{number}）')
                reasons.append(f'{number}は{s.reason}')
                brief.append(f'{clock}、{s.reason}ので、{call}ました。')
                details.append(f'{clock}、{call}たのは、{s.reason}からです。')
                continue
            captions.append(s.label + (f'（{s.focus}）' if repeated and not s.item else ''))
            target = f'{s.when}の{s.method}' if same_time and s.when else s.when or s.method
            if repeated and s.item:
                reasons.append(f'{s.when}に{s.item}を送ったのは、{s.reason}から')
            elif repeated:
                reasons.append(s.reason)
            else:
                reasons.append(f'{target}は{s.reason}')
            when = s.when + 'は' if s.when else ''
            brief.append(f'{when}{s.reason}ので、{s.polite}。')
            details.append(f'{s.label}のは、{s.reason}からです。')
        labels.append('／'.join(captions))
        contexts.append(['選んだ理由', '。'.join(reasons)])
    same_label = labels[0] == labels[1]
    if same_label:
        # These are two source records, not necessarily two different
        # occasions. Never manufacture a call number from record order.
        topics = [group[0].focus for group in groups]
        if len(steps) == 2 and all(topics) and topics[0] != topics[1]:
            labels = [f'{label}（{topic}）' for label, topic in zip(labels, topics, strict=True)]
        else:
            labels = ['一方の記録／' + labels[0], 'もう一方の記録／' + labels[1]]
    if len(steps) > 2 or same_label:
        # The record boundary matters, especially when each record
        # mentions a different time. Do not imply one chronological day.
        boundary = len(groups[0])
        second = groups[1][0]
        act = second.polite
        if second.when:
            act = second.when + 'に' + act.replace(person + 'に', person + 'へ', 1)
        brief[boundary] = f'別の記録では、{second.reason}ので、{act}。'
        if second.reason.endswith('たかった'):
            wish = second.reason.removesuffix('たかった') + 'たくて'
            details[boundary] = f'別の記録では、{wish}、{act}。'
        else:
            details[boundary] = '別の記録では、' + details[boundary]
    # Compare the directions of communication only when both intentions
    # are explicitly reported for the same medium and recipient.
    if len({s.method for s in steps}) == 1:
        confirm = any(s.reason.endswith('を確認したかった') for s in steps)
        inform = any(s.reason.endswith(('を知らせたかった', 'を伝えたかった')) for s in steps)
        if confirm and inform:
            details.insert(0, f'{steps[0].method}で{person}に確認したいことも、自分から伝えたいこともありました。')
    if (labels[0] == labels[1] or max(map(len, labels)) > 52 or max(map(len, contexts[0] + contexts[1])) > 160
            or max(len(''.join(brief)), len(''.join(details))) > 360):
        return
    return dict(title=title, criterion=brief[0], description=''.join(brief), detail=''.join(details),
                labels=labels, contexts=contexts)
