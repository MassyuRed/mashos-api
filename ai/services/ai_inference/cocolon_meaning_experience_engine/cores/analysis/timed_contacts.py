"""Keep the stated time, person and reason together across repeated contacts."""
from dataclasses import dataclass, replace
import re
from unicodedata import normalize

from .returned_topic import covers_return, returned_clause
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
_QUANTITY = r'(?:[一二三四五六七八九十]|[1-9１-９][0-9０-９]?)'
_COUNTED = re.compile(
    rf'(?:(?:私|わたし|僕|ぼく|俺|自分)[はが]、?)?(?P<clock>{_CLOCK}){_SEPARATOR.pattern}(?P<to>[^、。]{{1,16}}に)(?P<count>{_QUANTITY})(?P<unit>回|度|通)'
    r'(?P<verb>電話(?:をかけ|を?し)(?:た|ました)|(?:メール|メッセージ|LINE|手紙)を(?:送った|送りました))。')
_NUMBERED_REASON = re.compile(
    rf'(?P<order>(?P<index>{_QUANTITY})(?:度目|回目|通目))は[、，, ]*'
    r'(?P<reason>[^、，,。！？!?\n]{2,48})(?:から|ため)(?:だ|です)。')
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
    series: str = ''
    again: str = ''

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
        if not self.reason:
            return self.label + '。'
        if linked:
            return f'{self.when}、{self.reason}ので、{self.plain}。'
        return f'{self.label}のは、{self.reason}からだ。'


def candidate(text):
    return bool(_OTHER_CONTACT.search(text) and (
        _CONTACT.search(text) or _RELATIVE_CONTACT.search(text)
        or _DELIVERY.search(text) or _NUMBERED.search(text) or _COUNTED.match(text)))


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


def _number(text):
    return 10 if text == '十' else int(normalize('NFKC', text).translate(_NUMBERS))


def _resumed(sentences):
    if len(sentences) != 3 or not (header := _COUNTED.fullmatch(sentences[0])):
        return
    if _number(header['count']) < 2 or _RESTATED_EXCLUSION.search(''.join(sentences)):
        return
    action = header['to'] + header['verb']
    first = _contact(header['clock'], action)
    if not first or first.method == '電話' and header['unit'] == '通':
        return
    topics = {first.method, first.person + 'への' + first.method}
    clause = returned_clause(*sentences[1:], topics)
    if not clause:
        return
    # A new mention of 「また電話した」 gives no reliable total or
    # ordinal. Keep the literal phrase separate from the earlier count.
    repeat = _DIARY_LINK.fullmatch(clause[:-1])
    if repeat and repeat['action'].startswith(('また', 'もう一度', '再び')):
        named = first.person + 'への' + first.method
        actor = r'(?:私|わたし|僕|ぼく|俺|自分)[はが]'
        if (not (re.match(actor, sentences[0]) or re.match(actor, header['to']))
                or not returned_clause(*sentences[1:], {named})):
            return
        performed = r'電話した|電話をかけた' if first.method == '電話' else first.method + 'を送った'
        if not re.fullmatch(rf'(?:また|もう一度|再び)(?:{performed})', repeat['action']):
            return
        reason = repeat['reason'] + ('たかった' if repeat['link'] == 'たくて' else '')
        if step := _contact(first.when, action, reason):
            return replace(step, series=sentences[0], again=repeat['action'])
        return
    if numbered := _NUMBERED_REASON.fullmatch(clause):
        if _number(numbered['index']) > _number(header['count']):
            return
        when = first.when + 'の' + numbered['order']
        reason = numbered['reason']
    else:
        verb = r'電話した|電話をかけた|かけた' if first.method == '電話' else rf'{first.method}を送った|送った'
        why = re.fullmatch(rf'(?:(?:{first.person}に)?(?:{verb})(?:のは|理由は)|理由は)?、?'
                           rf'([^、。]{{2,48}})(?:から|ため)(?:だ|です)。', clause)
        if not why:
            return
        when, reason = first.when, why[1]
    if step := _contact(when, action, reason):
        return replace(step, series=sentences[0])


def _counted(sentences):
    # Bind abbreviated explanations to their explicit numbers, irrespective
    # of the order in which they appear. Never fill in a missing reason.
    if len(sentences) < 2 or not (header := _COUNTED.fullmatch(sentences[0])):
        return
    count = _number(header['count'])
    if count < 2 or count == 2 and len(sentences) != 3:
        return
    if header['unit'] == '通' and header['verb'].startswith('電話'):
        return
    steps = {}
    for sentence in sentences[1:]:
        reason = _NUMBERED_REASON.fullmatch(sentence)
        if not reason:
            return
        index = _number(reason['index'])
        when = header['clock'] + 'の' + reason['order']
        step = _contact(when, header['to'] + header['verb'], reason['reason'])
        if index > count or index in steps or not step:
            return
        steps[index] = replace(step, series=sentences[0]) if count >= 3 else step
    return [steps[i] for i in sorted(steps)]


def review_numbered_contacts(fields, nodes):
    """Preview only. The final comparison still requires resolved evidence."""
    if not any(_COUNTED.match(f['text']) for f in fields):
        return nodes
    reviewable = set()
    for field in fields:
        text = field['text']
        if (field['source_role'] != 'ORIGINAL_INPUT' or field['field_path'] != 'memo'
                or not text.endswith('。') or not field.get('fragment_is_complete_field', True)):
            continue
        sentences = [s + '。' for s in text[:-1].split('。')]
        counted = _counted(sentences)
        if not (counted and counted[0].series):
            if len(sentences) != 2 or not all(_parse(s) for s in sentences):
                continue
            (kind, act), (other, why) = map(_parse, sentences)
            if not (kind == 'action' and other == 'reason' and act and why and act.key == why.key):
                continue
        reviewable.update((field['field'], q) for q in (*sentences, ''.join(sentences[:2]), text))
    def preview(unit):
        if unit['source_mode'] == 'RECORDED' and unit['unknowns'] and all(
                (u['source_field'], u['source_quote']) in reviewable for u in unit['unknowns']):
            return dict(unit, unknowns=[])
        return unit
    return [dict(n, units=[preview(u) for u in n['units']]) if n['perspective'] == 'SELF' else n for n in nodes]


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


def _series_kind(group):
    if group[0].series:
        return 'counted'
    if len(group) < 3 or len({(s.person, s.method) for s in group}) != 1:
        return
    if all(s.item for s in group) and len({s.when for s in group}) == 1:
        return 'items'
    if any(s.item or 'の' not in s.when for s in group):
        return
    clocks = {s.when.partition('の')[0] for s in group}
    orders = [s.when.partition('の')[2] for s in group]
    if (len(clocks) == 1 and all(s != '最初' for s in orders)
            and {_number(s[:-2]) for s in orders} == set(range(1, len(group) + 1))):
        return 'ordered'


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
        if resumed := _resumed(sentences):
            if (set(fields) != {'memo'} or not set(sentences) <= spans
                    or not covers_return(text, number, sentences, origins)):
                return
            return [resumed], tuple(dict(field=number, quote=s) for s in sentences)
        if counted := _counted(sentences):
            if (set(fields) != {'memo'} or not set(sentences) <= spans
                    or not _covers(text, number, sentences[0], citations)):
                return
            # PLAN sometimes selects just the count and the first explanation.
            # A fully recorded prefix may extend only to the exact, directly
            # numbered remainder of the same complete first-person input.
            closed = (counted[0].series and field['source_role'] == 'ORIGINAL_INPUT'
                      and ''.join(sentences) == text and _covers(text, number, sentences[1], citations)
                      and all(mode == 'RECORDED' for mode, _ in origins.get(number, ())))
            for sentence in sentences[1:]:
                passages = thoughts if _desire(_NUMBERED_REASON.fullmatch(sentence)['reason']) else events
                if not _covers(text, number, sentence, passages) and not closed:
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
    keep_actions = _series_kind([item[2] for item in actions.values()])
    steps, roots = [], []
    for key, (name, act, action) in actions.items():
        if key not in reasons:
            if keep_actions:
                steps.append(action)
                roots.append(act)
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
    return WrittenChoice(record, roots, next(s.reason for s in steps if s.reason), roots[0]['quote'].removesuffix('。'),
                         tuple(dict.fromkeys(s.method for s in steps)), 'timed_contacts', paired_topic=steps[0].person)


def passage(roots):
    sentences = [r['quote'] for r in roots]
    if _resumed(sentences):
        return ''.join(sentences)
    steps = _counted(sentences)
    if steps and steps[0].series:
        return steps[0].series + ''.join(f'{s.when.split("の")[-1]}は、{s.reason}からだ。' for s in steps)
    if not steps:
        parsed = [_parse(r['quote']) for r in roots]
        explained = {(s.key, s.item) for kind, s in parsed if kind == 'reason'}
        steps = [s for kind, s in parsed if kind != 'action' or (s.key, s.item) not in explained]
    if _series_kind(steps) == 'ordered' and not all(s.reason for s in steps):
        # All positions from 1 to n are individually recorded. A missing
        # reason is never counted as an omitted event or assigned by order.
        first = steps[0]
        clock = first.when.partition('の')[0]
        unit = '回' if first.method == '電話' else '通'
        verb = first.plain.removeprefix(first.person + 'に')
        header = f'{clock}、{first.person}に{len(steps)}{unit}{verb}。'
        return header + ''.join(f'{s.when.split("の")[-1]}は、{s.reason}からだ。' for s in steps if s.reason)
    slots = [s.key for s in steps]
    return ''.join(s.sentence(linked=not s.item and slots.count(s.key) > 1) for s in steps)


def _saved(text):
    if not text.endswith('。'):
        return
    sentences = [sentence + '。' for sentence in text[:-1].split('。')]
    if resumed := _resumed(sentences):
        return [resumed]
    counted = _counted(sentences)
    if counted and counted[0].series:
        return counted
    steps, keys = [], set()
    for sentence in text[:-1].split('。'):
        parsed = _parse(sentence + '。')
        if not parsed or parsed[0] not in ('reason', 'linked', 'action') or not parsed[1]:
            return
        kind, step = parsed
        key = _event_key(step, kind)
        if key in keys or step.sentence(linked=kind == 'linked') != sentence + '。':
            return
        keys.add(key)
        steps.append(step)
    if not all(s.reason for s in steps) and not (_series_kind(steps) == 'items' and any(s.reason for s in steps)):
        return
    if _distinct(keys):
        return steps


def _series_view(group):
    first = group[0]
    if not first.series:
        items = '、'.join(s.item for s in group)
        caption = f'{first.when}、{first.person}に{first.method}で送った{items}'
        lead = f'{first.when}、{first.person}に{first.method}で{items}を送りました。'
        reasons = [f'{s.item}を送ったのは、{s.reason}から' for s in group if s.reason]
        unknown = 'と'.join(s.item for s in group if not s.reason) + 'を送った理由は書かれていません'
        body = ''.join(r + 'です。' for r in reasons)
        return caption, ['選んだ理由', '。'.join([*reasons, unknown])], lead, body, body, unknown + '。'
    header = _COUNTED.fullmatch(first.series)
    count = _number(header['count'])
    unit = header['unit']
    clock = header['clock']
    method = first.method
    amount = header['count'] + unit
    base = f'{clock}、{first.person}に{amount}'
    if method == '電話':
        action = base + '電話した'
        lead = base + '電話しました。'
    else:
        action = base + method + 'を送った'
        lead = base + method + 'を送りました。'
    if first.when == clock:
        which = '何回目の電話' if method == '電話' else 'どの' + method
        note = f'{which}のことかは書かれていません。'
        if first.again:
            title = action + f'／{first.again}理由'
            body = f'{first.again}理由は「{first.reason}」です。'
            detail = f'{first.again}のは、{first.reason}からです。'
            why = f'{first.again}のは、{first.reason}から。'
            return title, ['記録にある理由', why + note[:-1]], lead, body, detail, note
        body = f'理由は「{first.reason}」です。'
        detail = f'{first.person}への{method}について、「{first.reason}」と書いています。'
        context = ['記録にある理由', f'{first.reason}。' + note[:-1]]
        counter = '何通目' if unit == '通' else '何回目'
        return action + f'（{counter}の理由かは不明）', context, lead, body, detail, note
    orders = [s.when.split('の')[-1] for s in group]
    reasons = [f'{order}は{s.reason}' for order, s in zip(orders, group, strict=True)]
    body = ''.join(f'{reason}からです。' for reason in reasons)
    performed = 'に電話した' if method == '電話' else 'を送った'
    detail = ''.join(f'{order}{performed}のは、{s.reason}からです。' for order, s in zip(orders, group, strict=True))
    note = ''
    if len(group) < count:
        missing = set(range(1, count + 1)) - {_number(order[:-2]) for order in orders}
        if len(missing) == 1:
            index, = missing
            digits = '一二三四五六七八九十' if header['count'] in '一二三四五六七八九十' else ''
            other = (digits[index - 1] if digits else str(index)) + unit + '目'
        else:
            other = 'ほかの' + method
        unknown = f'{other}の理由は書かれていません'
        note = unknown + '。'
        reasons.append(unknown)
    return (action + '（' + '・'.join(orders) + 'の理由）', ['選んだ理由', '。'.join(reasons)],
            lead, body, detail, note)


def comparison(explanations):
    """Recheck the saved time and explanation for every branch before opening Premium."""
    groups = [_saved(text) for text in explanations]
    if not all(groups):
        return
    steps = [step for group in groups for step in group]
    people = {s.person for s in steps}
    if len(people) != 1 or len({s.reason for s in steps if s.reason}) < 2:
        return
    # Two untimed single actions already have a dedicated reading.
    if len(steps) == 2 and not all(s.when for s in steps):
        return
    person = steps[0].person
    title = person + ('に電話した理由' if all(s.method == '電話' for s in steps) else 'に連絡した理由')
    labels, contexts, brief, details = [], [], [], []
    combined = [bool(g[0].series or not all(s.reason for s in g)) for g in groups]
    views = [_series_view(g) if aggregate else None for g, aggregate in zip(groups, combined, strict=True)]
    # Keep each node self-contained, but mention an identical gap only once in the text.
    shared = views[0][-1] if all(views) and views[0][-1] == views[1][-1] else ''
    for group, view in zip(groups, views, strict=True):
        if view:
            caption, context, lead, body, detail, note = view
            if not shared:
                body += note
                detail += note
            if brief:
                lead = '別の記録では、' + lead.replace('、', 'に', 1).replace(person + 'に', person + 'へ', 1)
            labels.append(caption)
            contexts.append(context)
            brief.extend((lead, body))
            details.extend((lead, detail))
            continue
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
    if shared:
        brief.append('どちらの記録にも、' + shared)
        details.append('どちらの記録にも、' + shared)
    same_label = labels[0] == labels[1]
    if same_label:
        # These are two source records, not necessarily two different
        # occasions. Never manufacture a call number from record order.
        topics = [group[0].focus for group in groups]
        if len(steps) == 2 and all(topics) and topics[0] != topics[1]:
            labels = [f'{label}（{topic}）' for label, topic in zip(labels, topics, strict=True)]
        else:
            labels = ['一方の記録／' + labels[0], 'もう一方の記録／' + labels[1]]
    if not combined[1] and (combined[0] or len(steps) > 2 or same_label):
        # The record boundary matters, especially when each record
        # mentions a different time. Do not imply one chronological day.
        boundary = 2 if combined[0] else len(groups[0])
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
                labels=labels, contexts=contexts, summarize_reasons=any(combined))
