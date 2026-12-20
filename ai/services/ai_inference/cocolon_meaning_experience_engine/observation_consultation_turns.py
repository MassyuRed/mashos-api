"""Read both sides of an exchange without giving one listener the other's words."""
from __future__ import annotations

import re
from typing import NamedTuple

from emlis_ai_grounded_observation_plan import _top_level_text

from .emlis_question import (
    _ADVICE, _CONSULT_PARTICIPANT, _LISTEN_DECISION, _LISTEN_HOW, _LISTENER_IMPRESSION,
    _LISTENER_SELF, _NAMED_SUBJECT, _RECIPIENT,
)

# A response belongs to the listener of this specific turn. Neither the
# position of a wish in the memo nor a change of subject alone proves a switch.
_SELF = rf'{_LISTENER_SELF}[はが][、，,]?'
_TURN = re.compile(
    rf'(?:(?:{_SELF})?(?P<source>{_CONSULT_PARTICIPANT})から|'
    rf'{_SELF}(?P<to>{_CONSULT_PARTICIPANT})に|'
    rf'(?P<caller>{_CONSULT_PARTICIPANT})[はが]{_LISTENER_SELF}に)[、，,]?'
    rf'(?P<topic>{_NAMED_SUBJECT})(?:についての?|のことで|の)[、，,]?相談'
    r'(?(source)(?:を?され(?:た|ました)|を受け(?:た|ました))|を?し(?:た|ました))')
_FIRST = re.compile(r'(?:(?:まずは?|最初は|最初に|はじめは)[、，,]?)?')
_NEXT = re.compile(r'(?:(?:その後|そのあと|続いて|それから|次に|次は|途中から)[、，,]?)?'
                   r'(?:(?:今度は|こんどは|逆に)[、，,]?)?')
_RESPONSE = re.compile(
    rf'(?P<actor>{_LISTENER_SELF}|{_CONSULT_PARTICIPANT})[はが][、，,]?'
    rf'(?P<reply>{_LISTEN_DECISION}|{_ADVICE}を?(?:した|しました)|'
    r'(?:自分の)?(?:意見|考え)を(?:伝えた|伝えました)|'
    rf'(?:(?:{_ADVICE}を?せずに?|口を(?:挟|はさ)まずに?|意見を言わずに?)[、，,]?)?'
    rf'(?:(?:まずは?|ひとまず)[、，,]?)?(?:{_LISTEN_HOW})?話(?:だけ)?を(?:{_LISTEN_HOW})?'
    r'(?:聞|聴)(?:いた|きました|くことに(?:した|しました)))')
_REQUEST = (r'(?:(?:(?:アドバイス|助言|解決策)はいらない[。、])?'
            r'(?:ただ|まずは?)?(?:話|気持ち|自分の考え|自分の意見)(?:だけ)?を(?:聞|聴)いて|'
            r'(?:意見|考え)を聞かせて|(?:一緒に)?(?:解決策|解決方法|方法)を考えて|'
            rf'{_ADVICE}(?:を?して|が))(?:ほ|欲)し')
_QUOTE = re.compile(
    rf'「(?P<words>{_REQUEST}い(?:です)?|(?:少し|とても)?(?:不安|心配)(?:だ|です)?)」'
    r'(?:と|って)(?:伝えた|話した|言った|伝えました|話しました|言いました)')
_WISH = re.compile(rf'(?P<wish>{_REQUEST}かった)(?:です)?')


class _Turn(NamedTuple):
    person: str
    writer_asked: bool
    topic: str
    response: str
    marker: str


def _turns(action):
    # No unconsumed clause, switch of partner, negation of the event or
    # conditional. A participant may be named twice with two different topics.
    # Only join explicit subjects. "相談し、姉が助言した" supplies a
    # different actor. "相談し、助言した" alone does not.
    action = re.sub(r'(相談(?:を?され|を受け|を?し))て?[、，,]', r'\1た。', action)
    parts = re.split(r'。\s*', action)
    if not 2 <= len(parts) <= 4:
        return None
    turns = []
    for marker in (_FIRST, _NEXT):
        if not parts:
            return None
        scene = parts.pop(0)
        prefix = marker.match(scene).group()
        turn = _TURN.fullmatch(scene, len(prefix))
        if not turn:
            return None
        person = turn['to'] or turn['source'] or turn['caller']
        reply = ''
        if parts and (answer := _RESPONSE.fullmatch(parts[0])):
            if turn['to']:
                if answer['actor'] != person:
                    return None
            elif not re.fullmatch(_LISTENER_SELF, answer['actor']):
                return None
            parts.pop(0)
            reply = (answer['reply'].replace('きました', 'いた').replace('しました', 'した')
                     .replace('伝えました', '伝えた').replace('しませんでした', 'しなかった'))
        turns.append(_Turn(person, bool(turn['to']), turn['topic'], reply, prefix))
    if parts:
        return None
    first, second = turns
    if first.person == second.person and first.writer_asked != second.writer_asked:
        return turns


def _accounts(memo, person, *, first_writer=None):
    # A period inside a quotation is not a change of speaker.
    visible = _top_level_text(memo)
    if not visible or visible.count('。') != 1:
        return None
    split = visible.index('。')
    own = said = guess = wish = None
    for i, part in enumerate((memo[:split].strip(), memo[split + 1:].strip())):
        if writer := re.match(_SELF, part):
            if spoken := _QUOTE.fullmatch(part, writer.end()):
                own = spoken['words']
            elif wanted := _WISH.fullmatch(part, writer.end()):
                wish = wanted['wish'].replace('自分の', 'ご自身の')
            elif (part.startswith(person + 'が', writer.end())
                  and (view := _LISTENER_IMPRESSION.fullmatch(part, writer.end()))
                  and view.end('thought') == len(part)):
                verb = '思い' if view['thought'].startswith('思') else '感じ'
                guess = f'「{view["reading"]}{view["opinion"] or ""}」と{verb}'
        elif speaker := re.match(re.escape(person) + r'[はが][、，,]?', part):
            if spoken := _QUOTE.fullmatch(part, speaker.end()):
                said = spoken['words']
        if i == 0 and first_writer is not None and bool(own or wish) != first_writer:
            return None
    if (own or wish) and (said or guess):
        return own, wish, said, guess


def _exchange(memo, action):
    # The two fields may instead each contain a whole turn. In this form
    # require the words in each field to match the person who sought help.
    paired = '相談' in memo
    if paired:
        notes, actions = [], []
        for field in (memo, action):
            visible = _top_level_text(field)
            if not visible or visible.count('。') not in (1, 2):
                return None
            start, stop = visible.index('。'), visible.find('。', visible.index('。') + 1)
            stop = len(field) if stop < 0 else stop
            notes.append(field[start + 1:stop].strip())
            actions.append(field[:start] + field[stop:])
        memo, action = '。'.join(notes), '。'.join(actions)
    turns = _turns(action)
    if not turns or (paired and not turns[1].marker):
        return None
    accounts = _accounts(memo, turns[0].person, first_writer=turns[0].writer_asked if paired else None)
    if accounts:
        return turns, accounts


def _past_response(prior, current):
    """Compare only the writer's listening, even when it came first last time."""
    if not prior:
        return ''
    previous = _exchange(*((prior.get(k) or '').strip().removesuffix('。') for k in ('memo', 'memo_action')))
    if not previous:
        return ''
    older, _ = previous
    if {(t.person, t.writer_asked, t.topic) for t in older} != {(t.person, t.writer_asked, t.topic) for t in current}:
        return ''
    before, now = (next(t.response for t in pair if not t.writer_asked) for pair in (older, current))
    if before and now and before != now:
        return before
    return ''


def receive_exchange(current, memo, action, prior, follow):
    from .natural_reply import _decision_feeling

    exchange = _exchange(memo, action)
    if not exchange:
        return None
    turns, (own, wish, said, guess) = exchange
    person = turns[0].person
    who = _RECIPIENT.get(person, person)
    previous = _past_response(prior, turns)
    parts = []
    for turn in turns:
        if turn.writer_asked:
            recipient = '' if turn.response else who + 'に'
            opening = f'ご自身が{recipient}{turn.topic}について相談し'
            request = f'、「{own}」と伝え' if own else ''
            reply = f'たとき、{who}が{turn.response}' if turn.response else 'た'
            parts.append(f'{opening}{request}{reply}と伺いました。')
        else:
            event = f'{who}から{turn.topic}について相談を受け'
            if said:
                thought = f'「{said}」と言われ'
                statement = thought + 'た'
            else:
                thought = guess
                statement = guess.removesuffix('思い') + '思った' if guess.endswith('思い') else guess + 'た'
            if turn.response:
                statement = f'{thought}、{turn.response}'
            parts.append(f'{event}、{statement}のですね。')
    if wish:
        feeling = _decision_feeling(current)
        if feeling == 'とても不安な気持ち':
            feeling = '強い不安'
        subject = '思い' if wish.startswith('ご自身の') else 'ご自身の思い'
        follow = f'{wish}という{subject}も、{feeling}も、Emlisに伝わりました。'
    earlier = ''
    if previous:
        subject = next(t.topic for t in turns if not t.writer_asked)
        earlier = f'以前、{who}から{subject}について相談を受けたときは、{previous}のですね。今回は、'
    # Do not supply a time relation where the writer just listed both roles.
    then = 'その後、' if turns[1].marker and not turns[1].marker.startswith('逆に') else '一方、'
    return earlier + then.join(parts) + follow
