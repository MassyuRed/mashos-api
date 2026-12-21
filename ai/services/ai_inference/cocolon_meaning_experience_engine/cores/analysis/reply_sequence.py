"""Keep the writer's successive answers and their local reasons in order."""
from dataclasses import dataclass, replace
import re

from .ordinary_choice_evidence import (
    _INVITATION_EVENT, _PLAN_CHANGE, _REQUEST_EVENT, _SELF, _STOPS,
    _invitation_choice, _request_reply, WrittenChoice,
)

SEQUENCE_EDGE = '返事が変わった経緯'
_ORDER = r'(?:その後|そのあと|あとで|後で|でも|しかし|結局|最後は|最終的に)[、，, ]*'
_NEXT = re.compile(rf'(?<=た)(?:(?:けれども?|けど|ものの|が)[、，, ]*(?:{_ORDER})?|。{_ORDER})')
_FIRST = re.compile(r'^(?:いったん|一旦|一度|最初は|初めは)[、，, ]*')
_CANCELLED = re.compile(r'(?:別の予定|急用|仕事|約束)がなくなった')
_CAUSE = re.compile(r'(?:(.+)(?:ので|から)[、，, ]*)?(.+)')


@dataclass(frozen=True)
class _Step:
    action: str
    decision: str
    reason: str
    plain: str
    polite: str


_AVAILABILITY = re.compile(
    r'(?:時間|先約|予定|余裕|時間に余裕|仕事|用事|約束)が(?:あった|なかった)|'
    r'(?:先約|予定|仕事|用事)と(?:重なった|重なっていた)|'
    r'(?:午前中?|午後|前半|後半)だけでよくなった|(?:同僚|後輩|友人)と分担できることになった')
_REASON_CORRECTION = re.compile(
    r'。(?P<action>断った|引き受けた)理由(?:だけ)?を「(?P<old>[^「」。]+)」から'
    r'「(?P<new>[^「」。]+)」[にへ]訂正(?:した|しました)?$')
_REASON_REPLACEMENT = re.compile(
    r'。(?P<action>断った|引き受けた)理由は、?(?P<old>[^「」。]+?)からではなく、?'
    r'(?P<new>[^「」。]+?)から(?:だ|です)$')


def _explained_switch(steps):
    # Two answers suffice only if both decisions carry their own stated
    # conditions. A mere mention of a schedule is not a reason.
    return (len(steps) == 2 and {s.decision for s in steps} == {'承諾', '断った'}
            and all(_AVAILABILITY.fullmatch(s.reason) or _PLAN_CHANGE.fullmatch(s.reason)
                    or _CANCELLED.fullmatch(s.reason) for s in steps))


def _step(event, text, invitation, *, switch=False):
    words = _CAUSE.fullmatch(text)
    if not words:
        return None
    reason, action = words.groups('')
    changed = _PLAN_CHANGE.fullmatch(reason) or _CANCELLED.fullmatch(reason)
    if switch and reason:
        changed = changed or _AVAILABILITY.fullmatch(reason)
        action = re.sub(r'^(?:一度|いったん|一旦)[、 ]*', '', action)
    context = event if not reason or changed else event + '。' + reason + 'ので'
    reply = _request_reply(context, action, invitation=invitation, allow_assent=True)
    if (not reply or reply.prior or reply.earlier or reply.considered or reply.grounds
            or reply.thought and reply.thought != reason):
        return None
    decision = _invitation_choice(reply.forms) if invitation else reply.forms[0]
    if decision.endswith('保留した'):
        decision = '保留した'
    elif invitation and not (decision in ('断った', '見送った', '応じた') or decision.endswith('と答えた')):
        # Attending a gathering was not another reply to the invitation.
        return None
    decision = {'お断りした': '断った', 'お引き受けした': '引き受けた'}.get(decision, decision)
    if not invitation and decision in ('了承した', '承諾した', '引き受けた'):
        decision = '承諾'
    if invitation and decision != '保留した':
        # A change of wording from 行くと答えた to 参加すると伝えた
        # alone is not a reversal. Preserve the exact wording in prose.
        decision = ('承諾' if decision in ('行くと答えた', '参加すると答えた', '出席すると答えた', '応じた')
                    else '辞退')
    return _Step(action, decision, reason, *(reply.modifier + form for form in reply.forms))


def _read(text):
    event = _REQUEST_EVENT.match(text) or _INVITATION_EVENT.match(text)
    if not event or not text[event.end():].startswith('。'):
        return None
    invitation = event.re is _INVITATION_EVENT
    tail = text[event.end() + 1:].rstrip('。．.')
    correction = _REASON_CORRECTION.search(tail) or _REASON_REPLACEMENT.search(tail)
    if correction:
        tail = tail[:correction.start()]
    parts = _NEXT.split(tail)
    if len(parts) > 1:
        parts[0] = _FIRST.sub('', _SELF.sub('', parts[0], count=1))
    steps = []
    for part in parts:
        step = _step(event[0], part, invitation, switch=not invitation and len(parts) == 2)
        if not step or (steps and step.decision == steps[-1].decision):
            return None
        steps.append(step)
    if correction:
        if not _explained_switch(steps) or correction['old'] == correction['new']:
            return None
        matches = [i for i, s in enumerate(steps)
                   if s.plain == correction['action'] and s.reason == correction['old']]
        if len(matches) != 1:
            return None
        index, = matches
        steps[index] = replace(steps[index], reason=correction['new'])
        if not _explained_switch(steps):
            return None
    return event, steps


def sequence_candidate(text):
    # Also recognize a memo whose final action is in the separate action field.
    if len(text) > 120 or not (event := _REQUEST_EVENT.match(text) or _INVITATION_EVENT.match(text)):
        return False
    changes = len(_NEXT.findall(text))
    return changes >= 2 or (changes == 1 and event.re is _REQUEST_EVENT
                            and len(re.findall('ので|から', text[event.end():])) >= 2)


def has_repeated_change(text):
    parsed = _read(text)
    return bool(parsed and (len(parsed[1]) >= 3 or _explained_switch(parsed[1])))


def final_reply_reviews(fields):
    """Preview a review of the complete final clause, never its reason or action alone."""
    reviews = set()
    for field in fields:
        text = field['text']
        if (field['field_path'] != 'memo' or not sequence_candidate(text)
                or not has_repeated_change(text)):
            continue
        final = _NEXT.split(text)[-1]
        if text.find(final) == text.rfind(final):
            reviews.add((field['field'], final))
    return reviews


def passage(roots):
    if len(roots) == 1:
        return roots[0]['quote'].rstrip('。．.') + '。'
    first = roots[0]['quote'].rstrip(_STOPS)
    separator = '、' if first.endswith(('ので', 'から')) else '。'
    return first + separator + roots[1]['quote'].rstrip('。．.') + '。'


def recorded_sequence(record, roots, events, memo_events):
    from .semantic_admission import _semantic_qualification_spans

    parsed = _read(passage(roots))
    if not parsed:
        return None
    event, steps = parsed
    # A shorter plan may select just the responses. Preserve the complete
    # original field as evidence and require every answer and reason.
    for i, root in enumerate(roots):
        selected = events if i else memo_events
        number, text = root['field'], root['quote']
        if (number, text.strip(_STOPS)) not in selected:
            spans = _semantic_qualification_spans(text)
            if not spans or ''.join(spans) != text:
                return None
            # The writer may cite an event and then two adjacent replies
            # as one quote. Only a lossless cover at sentence boundaries
            # counts. No skipped, repeated or clipped words.
            covered = {0}
            # The only recoverable omission is the independent opening
            # sentence naming this request. It must be present verbatim
            # in this very memo, never inferred from another record.
            if i == 0 and len(spans) > 1 and spans[0] == event[0] + '。':
                covered.add(1)
            for end in range(1, len(spans) + 1):
                if any((number, ''.join(spans[start:end]).strip(_STOPS)) in selected for start in covered):
                    covered.add(end)
            if len(spans) not in covered:
                return None
    last = steps[-1]
    return WrittenChoice(record, tuple(roots), event[0], last.action, (last.decision,),
                         'reply_sequence', paired_topic=event['target'])


def _label(steps):
    if len(steps) == 1:
        return steps[0].plain
    return ''.join(step.plain + 'あと、' for step in steps[:-2]) + steps[-2].plain + 'が、最後は' + steps[-1].plain


def comparison(explanations):
    left, right = map(_read, explanations)
    if not left or not right:
        return None
    (a, first), (b, second) = left, right
    both_explained = _explained_switch(first) and _explained_switch(second)
    if (a.re is not b.re or a['target'] != b['target']
            or (max(len(first), len(second)) < 3 and not both_explained)
            or [(s.decision, s.reason) for s in first] == [(s.decision, s.reason) for s in second]):
        return None
    subject = a['target'] + ('の誘い' if a.re is _INVITATION_EVENT else 'の依頼')
    title = subject + 'にどう答えたか'
    if a.re is _REQUEST_EVENT and 'の' in a['target']:
        title = a['target'] + 'を頼まれたときの返事'
    if first[-1].decision == second[-1].decision:
        criterion = (f'どちらの場面でも、最後は{first[-1].polite}。'
                     if first[-1].plain == second[-1].plain else 'どちらの場面でも、最後の返事は同じでした。')
    else:
        criterion = f'最後の返事を比べると、{first[-1].plain}ときと、{second[-1].plain}ときがありました。'
    events = [re.sub('ました$', 'た', event[0].replace('ありました', 'あった')) for event in (a, b)]
    leads = [events[0] + 'とき', '別のとき' if events[0] == events[1] else events[1] + 'とき']
    brief, detail, labels, contexts = [], [], [], []
    for lead, (event, steps) in zip(leads, (left, right), strict=True):
        labels.append(_label(steps))
        final = steps[-1]
        contexts.append(['選んだ理由', final.reason] if final.reason else ['一緒に書いたこと', event[0]])
        for index, step in enumerate(steps):
            if len(steps) == 1:
                start, when = lead + 'は、', lead + 'に'
            elif index == 0:
                start, when = lead + '、最初は', lead + '、最初に'
            elif index == len(steps) - 1:
                start, when = '最後は', '最後に'
            else:
                start = when = 'その後、'
            reason = step.reason + 'ので、' if step.reason else ''
            brief.append(start + reason + step.polite + '。')
            detail.append(f'{when}{step.plain}のは、{step.reason}からです。' if step.reason else brief[-1])
    if both_explained and labels[0] == labels[1]:
        labels = [f'{before.reason}ので{before.plain}が、{after.reason}ので{after.plain}'
                  for before, after in (first, second)]
    description, detail = criterion + ''.join(brief), ''.join(detail)
    if max(map(len, labels)) > 52 or max(len(detail), len(description)) > 360:
        return None
    return dict(title=title, criterion=criterion, description=description, detail=detail,
                labels=labels, contexts=contexts)
