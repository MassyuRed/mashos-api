"""Read a shared purpose without assigning either person's decision to the other."""
from dataclasses import dataclass
import re

from .ordinary_choice_evidence import (
    _COMPANION, _NAMED_CONTEXT, _REQUEST_EVENT, _SELF, _STOPS, _request_reply, WrittenChoice,
)


PURPOSE_EDGE = '返事に共通する目的'
DIFFERENCE_EDGE = '依頼に対する返事の違い'
# Match the beneficiary and the whole purpose. Two notes mentioning a
# colleague or a request do not by themselves establish a shared aim.
_PURPOSE = re.compile(
    rf'(?P<person>{_COMPANION}|相手|パートナー)'
    r'(?:が(?:(?:自分の|自分で|自分から)?(?:希望|意見|考え|気持ち|都合|予定)を(?:言える|伝えられる|話せる)|'
    r'(?:自分で)?(?:予定を確認したい|考えたい|断りたい)と(?:言える|伝えられる)|'
    r'(?:自分で|自分から|自分のペースで)?(?:選べる|決められる|断れる|考えられる|返事ができる|返事をできる)|'
    r'(?:断り|返事をし|意見を言い|希望を言い)やすい|(?:自分で)?予定を確認できる)ように|'
    r'にも?(?:(?:自分で)?(?:決める|選ぶ|考える|断る|返事をする|予定を確認する|希望を言う)(?:余地|時間)|'
    r'選択肢|考える余裕)を(?P<verb>残|確保)(?:したかった(?:ので|から)|したくて|す(?:る)?ために))')
# An explicit aim in the writer's own decision can be read without
# claiming that they actually checked, consulted, protected or secured it.
_PERSONAL_AIM = re.compile(
    rf'(?:(?:{_COMPANION}との)?{_NAMED_CONTEXT}を(?:確認する|確かめる|調整する|守る|確保する|優先する|大切にする|聞く|考える|進める|終える|終わらせる)|'
    rf'{_COMPANION}(?:に|と)相談する|{_COMPANION}と(?:話す|会う|過ごす))ために')
# A complete earlier action by the named person, not a prediction that
# they will agree. Preserve the content of speech, including したい.
_BEFORE_REPLY = re.compile(
    r'(?:(?P<quoted>「)?(?:自分で)?(?:予定を確認したい|予定を確かめたい|予定を確認してから返事をしたい|考えたい|少し考えたい|断りたい|'
    r'引き受けたい|予定がある|参加できない|都合が悪い|休みたい)(?(quoted)」)と'
    r'(?:伝え|答え|言っ|言えたのを見届け|伝えたのを聞い|言ったのを聞い)|'
    r'断っ|引き受け|返事を?し|希望を伝え|予定を確認し|自分で決め)'
    r'(?:た(?:後|あと)(?:で|に)?|てから)')


@dataclass(frozen=True)
class _Reply:
    event: str
    decision: str
    purpose: str
    intent: str
    timing: str
    action: str
    plain: str
    polite: str


def _read(text, *, contrast=False):
    event = _REQUEST_EVENT.match(text)
    if not event or not text[event.end():].startswith('。'):
        return None
    tail = text[event.end() + 1:].rstrip('。．.')
    purpose = _PURPOSE.match(tail)
    if not purpose and not contrast:
        return None
    person = purpose['person'] if purpose else ''
    aim = purpose or _PERSONAL_AIM.match(tail)
    remainder = tail[aim.end():].lstrip('、，, ') if aim else tail
    timing = ''
    if person and remainder.startswith(person + 'が'):
        previous = _BEFORE_REPLY.match(remainder, len(person) + 1)
        if not previous:
            return None
        timing = remainder[:previous.end()]
        remainder = remainder[previous.end():].lstrip('、，, ')
    action = _SELF.sub('', remainder, count=1)
    prefix = re.match(r'(?:いったん|一旦|一度)?', action)[0]
    reply = _request_reply(event[0], action[len(prefix):])
    if not reply:
        return None
    prefix += reply.modifier
    phrase = aim[0] if aim else ''
    if not purpose:
        intent = phrase.removesuffix('ために')
    elif purpose['verb']:
        stem = phrase[:purpose.end('verb')]
        intent = stem + ('す' if purpose['verb'] == '残' else 'する')
        if phrase.endswith('ために') and phrase != intent + 'ために':
            return None
    else:
        intent = phrase + 'する'
    # A polite inflection or immediate answer alone is not a different
    # decision. Keep the qualification in the visible branch.
    decision = {'お断りした': '断った', 'お引き受けした': '引き受けた'}.get(reply.forms[0], reply.forms[0])
    if decision.endswith('保留した'):
        decision = '保留した'
    return _Reply(event[0], decision, phrase, intent, timing, action, prefix + reply.forms[0], prefix + reply.forms[1])


def passage(roots):
    if len(roots) == 1:
        return roots[0]['quote'].rstrip('。．.') + '。'
    return roots[0]['quote'].rstrip(_STOPS) + '、' + roots[1]['quote'].rstrip('。．.') + '。'


def recorded_purpose(record, roots, thoughts, events, memo_events, *, contrast=False):
    reply = _read(passage(roots), contrast=contrast)
    if not reply or not reply.purpose:
        return None
    number, last = roots[0]['field'], roots[-1]['field']
    # The model can cite the setting, aim and reply in separate units.
    # A wish can witness an aim only. The last action must be the end of
    # a recorded passage, never a word inside the preceding report.
    if (not any(f == number and reply.event in q for f, q in memo_events)
            or not any(f == number and reply.purpose in q for f, q in thoughts)
            or not any(f == last and q.endswith(reply.action) for f, q in (events if len(roots) == 2 else memo_events))
            or reply.timing and not any(f in (number, last) and reply.timing in q for f, q in memo_events)):
        return None
    return WrittenChoice(record, tuple(roots), reply.purpose, reply.action, (reply.plain, reply.polite),
                         'reply_purpose', paired_topic=reply.intent)


def comparison(explanations):
    """Build both projections from the same pair of complete original passages."""
    x, y = map(_read, explanations)
    if not x or not y or x.intent != y.intent or x.decision == y.decision:
        return None
    pair = (x, y)
    events = [re.sub(r'ました$', 'た', r.event) for r in pair]
    same = events[0] == events[1]
    title = f'{x.plain}ときと{y.plain}ときの共通点'
    goal = x.intent[:-2] + 'したい' if x.intent.endswith('する') else x.intent[:-1] + 'したい'
    criterion = f'どちらの場面にも、{goal}という思いがありました。'
    starts = [events[0] + 'とき、', '別のときは、'] if same else [event + 'とき、' for event in events]
    titles, summaries, details = [], [], []
    for event, start, r in zip(events, starts, pair, strict=True):
        when = r.timing + '、あなたは' if r.timing else ''
        summaries.append(start + when + r.polite + '。')
        heading = '' if same else event + 'とき、'
        titles.append(heading + when + r.plain)
        if r.timing:
            lead = '別のときに' if start == '別のときは、' else start
            details.append(f'{lead}あなたが{r.plain}のは、{r.timing.removesuffix("で").removesuffix("に")}です。')
        else:
            details.append(start + r.polite + '。')
    description = criterion + ''.join(summaries)
    detail = ''.join(details) + f'返事は違っても、どちらも{x.intent}ためでした。'
    if len(title) > 60 or max(map(len, titles)) > 80 or max(len(description), len(detail)) > 360:
        return None
    return dict(title=title, criterion=criterion, description=description, labels=[r.action for r in pair],
                detail=detail, contexts=[['行動の目的', r.purpose.removesuffix('ので').removesuffix('から')]
                                         for r in pair], flow_titles=titles)


def difference(explanations):
    """Contrast two replies to the same task without giving them a shared motive."""
    pair = [_read(text, contrast=True) for text in explanations]
    x, y = pair
    if not x or not y or x.decision == y.decision or x.intent == y.intent:
        return None
    tasks = [_REQUEST_EVENT.fullmatch(r.event)['target'] for r in pair]
    if tasks[0] != tasks[1]:
        return None
    events = [re.sub(r'ました$', 'た', r.event) for r in pair]
    same = events[0] == events[1]
    title = tasks[0] + 'を頼まれたときの二つの返事'
    both = bool(x.intent and y.intent)
    contexts, summaries, details, titles, replies = [], [], [], [], []
    for i, r in enumerate(pair):
        start = '別のときは、' if i and same else events[i] + 'とき、'
        when = r.timing + '、あなたは' if r.timing else ''
        cause = r.purpose + '、' if r.purpose else ''
        summaries.append(start + cause + when + r.polite + '。')
        replies.append(start + when + r.polite + '。')
        # Do not draw an arrow from a request to a reply as if the request
        # itself were a reason. Keep the lone purpose on its own branch.
        context = (['行動の目的', r.purpose.removesuffix('ので').removesuffix('から')]
                   if r.intent else ['一緒に書いたこと', r.event])
        contexts.append(context)
        heading = '' if same else events[i] + 'とき、'
        titles.append(heading + ('' if both else cause) + when + r.plain)
        if r.intent:
            details.append(f'{r.plain}のは、{r.intent}ためでした。')
    if same and not (x.timing or y.timing):
        contrast = f'{events[0]}とき、{x.plain}ことも、{y.plain}こともありました。'
    else:
        contrast = ''.join(replies)
    description = ''.join(summaries)
    criterion = summaries[0]
    detail = contrast + ''.join(details)
    if len(criterion) > 160 or max(map(len, titles)) > 80 or max(len(description), len(detail)) > 360:
        return None
    return dict(title=title, criterion=criterion, description=description, labels=[r.action for r in pair],
                detail=detail, contexts=contexts, flow_titles=titles)
