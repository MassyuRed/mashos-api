"""Keep the stated time, person and reason together across repeated contacts."""
from dataclasses import dataclass
import re

from .activity_options import _CONTACT, _DIARY_LINK, _RELATIVE_CONTACT, _RESTATED, _UNSURE, _method_option, _option
from .diary_options import (
    _ADJACENT_LINK, _CONTACT_REATTRIBUTION, _OTHER_CONTACT, _QUALIFICATION,
    _RESTATED_EXCLUSION, _covers, _desire,
)
from .ordinary_choice_evidence import (
    _OTHER_ACTOR, _START_OF_SCENE, _STOPS, WrittenChoice, source_context_allows_finite_hints,
)

CONTACT_EDGE = '連絡したときの事情'
_TIME = re.compile(
    r'(?P<when>(?:午前|午後)?(?:[0-9０-９]{1,2}|[一二三四五六七八九十]{1,3})時(?:半|ごろ|頃)?|'
    r'早朝|今朝|今夜|昨夜|朝|昼休み|昼過ぎ|昼|夕方|夜|午前中|午後|午前|最初|[一二三四五1-5１-５](?:回目|度目))(?:には|にも|は|に|も)?[、，, ]*')
# 知らせたかった expresses a wish to pass information on. 知らなかった
# is an unrelated predicate and must still be excluded.
_INFORM = re.compile(r'(?:早く|すぐに?)?(?:(?:帰り|到着|出発|集合|迎え|予約)の)?'
                     r'(?:到着|出発|帰宅|無事|時間|日時|時刻|場所|予定|日程|結果|変更)を知らせたかった')


@dataclass(frozen=True)
class _Contact:
    when: str
    person: str
    plain: str
    polite: str
    method: str
    reason: str = ''

    @property
    def key(self):
        return self.when, self.person, self.method

    @property
    def label(self):
        return f'{self.when}、{self.plain}' if self.when else self.plain

    def sentence(self):
        return f'{self.label}のは、{self.reason}からだ。'


def candidate(text):
    return bool(_OTHER_CONTACT.search(text) and (_CONTACT.search(text) or _RELATIVE_CONTACT.search(text)))


def _contact(when, text, reason=''):
    actual = re.sub(r'^(?:私|わたし|僕|ぼく|俺|自分)[はが][、，, ]*', '', text)
    match = _CONTACT.fullmatch(actual) or _RELATIVE_CONTACT.fullmatch(actual)
    if not match or _UNSURE.search(reason) or re.search(r'たぶん|多分|おそらく', reason):
        return None
    if not reason or _INFORM.fullmatch(reason):
        option = _method_option(reason, 'ので', text, actual, relatives=True)
    else:
        option = _option(None, reason, 'ので', text, diary=True, relatives=True)
    if option and source_context_allows_finite_hints(actual):
        return _Contact(when, match['person'], option.plain, option.polite, option.alternative, option.reason)


def _parse(sentence):
    prefix = _TIME.match(sentence)
    if not _OTHER_CONTACT.search(sentence):
        return
    when = prefix['when'] if prefix else ''
    body = sentence[prefix.end() if prefix else 0:].removesuffix('。')
    if target := _RESTATED.fullmatch(body):
        return 'reason', _contact(when, target['target'], target['reason'])
    if direct := _DIARY_LINK.fullmatch(body):
        if prefix and prefix[0] == when:  # Do not split 朝日を or 夜道を into a time and a reason.
            return
        reason = direct['reason'] + ('たかった' if direct['link'] == 'たくて' else '')
        return 'linked', _contact(when, direct['action'], reason)
    return 'action', _contact(when, body)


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
        for sentence in (s.strip() for s in re.split(r'(?<=[。！？!?\r\n])', text)):
            if not sentence:
                continue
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
            root = dict(field=number, quote=sentence)
            if kind != 'reason':
                # Only an independently recorded act can establish the event.
                citations = ((number, quote) for mode, quote in origins.get(number, ())
                             if mode == 'RECORDED' and (number, quote.strip(_STOPS)) in events)
                if contact.key in actions:
                    return
                if not _covers(text, number, sentence, citations):
                    uncited.add(contact.key)
                actions[contact.key] = (name, root, contact)
            if kind != 'action':
                passages = thoughts if _desire(contact.reason) else events
                if contact.key in reasons or not _covers(text, number, sentence, passages):
                    return
                reasons[contact.key] = (name, root, contact)
    if not reasons or not reasons.keys() <= actions.keys() or len({k[1] for k in actions}) != 1:
        return
    if not all(when for when, _, _ in actions):
        # Without a time marker every method must be unique. One omitted
        # marker must not match whichever act still has no explanation.
        if any(when for when, _, _ in actions) or actions.keys() != reasons.keys():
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
    steps = [_parse(r['quote'])[1] for r in roots]
    return ''.join(step.sentence() for step in steps if step.reason)


def _saved(text):
    if not text.endswith('。'):
        return
    steps = []
    for sentence in text[:-1].split('。'):
        parsed = _parse(sentence + '。')
        if not parsed or parsed[0] != 'reason' or not parsed[1] or parsed[1].sentence() != sentence + '。':
            return
        steps.append(parsed[1])
    if len({s.key for s in steps}) == len(steps):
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
        labels.append('／'.join(s.label for s in group))
        same_time = len(group) != len({s.when for s in group})
        reasons = []
        for s in group:
            target = f'{s.when}の{s.method}' if same_time and s.when else s.when or s.method
            reasons.append(f'{target}は{s.reason}')
            when = s.when + 'は' if s.when else ''
            brief.append(f'{when}{s.reason}ので、{s.polite}。')
            details.append(f'{s.label}のは、{s.reason}からです。')
        contexts.append(['選んだ理由', '。'.join(reasons)])
    if len(steps) > 2:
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
