"""Read both sides of an exchange without giving one listener the other's words."""
from __future__ import annotations

import re
from collections import deque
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
    rf'(?:(?:{_SELF})?(?P<source>{_CONSULT_PARTICIPANT})からも?|'
    rf'{_SELF}(?P<to>{_CONSULT_PARTICIPANT})に|'
    rf'(?P<caller>{_CONSULT_PARTICIPANT})[はが]{_LISTENER_SELF}に)[、，,]?'
    rf'(?:(?P<same>同じ)(?:(?:件|用件|こと|内容|話題)(?:で|について|の))?|'
    rf'(?P<topic>{_NAMED_SUBJECT})(?:についての?|のことで|の))[、，,]?相談'
    r'(?(source)(?:を?され(?:た|ました)|を受け(?:た|ました))|を?し(?:た|ました))')
_FIRST = re.compile(r'(?:(?:まずは?|最初は|最初に|はじめは)[、，,]?)?')
_NEXT = re.compile(r'(?:(?:その後|そのあと|続いて|それから|次に|次は|途中から|最後に|最後は|また|再び)[、，,]?)?'
                   r'(?:(?:今度は|こんどは|逆に)[、，,]?)?')
_RESPONSE = re.compile(
    rf'(?:(?P<actor>{_LISTENER_SELF}|{_CONSULT_PARTICIPANT})[はが][、，,]?)?'
    rf'(?P<reply>{_LISTEN_DECISION}|{_ADVICE}を?(?:した|しました)|'
    r'(?:自分の)?(?:意見|考え)を(?:伝えた|伝えました)|'
    rf'(?:(?:{_ADVICE}を?せずに?|口を(?:挟|はさ)まずに?|意見を言わずに?)[、，,]?)?'
    rf'(?:(?:まずは?|ひとまず)[、，,]?)?(?:{_LISTEN_HOW})?話(?:だけ)?を(?:{_LISTEN_HOW})?'
    r'(?:聞|聴)(?:いた|きました|くことに(?:した|しました)))')
_REQUEST = (r'(?:(?:(?:アドバイス|助言|解決策)はいらない[。、])?'
            r'(?:ただ|まずは?)?(?:話|気持ち|自分の考え|自分の意見)(?:だけ)?を(?:聞|聴)いて|'
            r'(?:意見|考え)を聞かせて|一緒に考えて|(?:一緒に)?(?:解決策|解決方法|方法)を考えて|'
            rf'{_ADVICE}(?:を?して|が))(?:ほ|欲)し')
_WORDS = rf'「(?P<words>{_REQUEST}い(?:です)?|(?:少し|とても)?(?:不安|心配)(?:だ|です)?)」'
_QUOTE = re.compile(_WORDS + r'(?:と|って)(?:伝えた|話した|言った|伝えました|話しました|言いました)')
_HEARD = re.compile(rf'(?:(?P<person>{_CONSULT_PARTICIPANT})(?:から|に))?' + _WORDS
                    + r'(?:と|って)(?P<verb>言われ|頼まれ)(?:た|ました)')
_BACK = rf'(?P<topic>最初|{_NAMED_SUBJECT})の(?:話題?|相談)に戻'
_RESUMED = re.compile(rf'(?:(?P<person>{_CONSULT_PARTICIPANT})と)?' + _BACK
                      + r'(?P<verb>った|りました|り|って|ると)(?:[、，,](?P<reply>.+))?')
_RESUMED_NOTE = re.compile(_BACK + r'った(?:とき|時|際|後|あと)(?:に|は)?[、，,]?')
_WISH = re.compile(rf'(?P<wish>{_REQUEST}かった)(?:です)?')


class _Turn(NamedTuple):
    person: str
    writer_asked: bool | None
    topic: str
    response: str
    marker: str
    # Revisiting a topic does not imply another consultation. Keep every
    # possible partner, including those who did not speak most recently.
    partners: tuple[str, ...] = ()


def _resume(scene, prefix, turns, parts):
    back = _RESUMED.fullmatch(scene)
    if not back or not turns:
        return None
    topic = back['topic']
    if topic == '最初':
        topic = turns[0].topic
    named = back['person']
    people = tuple(dict.fromkeys(t.person for t in turns if t.topic == topic and not t.partners))
    if not people or (named and named not in people):
        return None
    if named:
        people = (named,)
    if back['reply']:
        if not _RESPONSE.fullmatch(back['reply']):
            return None
        parts.appendleft(back['reply'])
    elif back['verb'] in ('り', 'って', 'ると'):
        return None
    return _Turn(people[0] if len(people) == 1 else '', None, topic, '', prefix, people)


def _turns(action, *, repeated=False):
    # Only join explicit subjects. "相談し、姉が助言した" supplies a
    # different actor. "相談し、助言した" alone does not.
    action = re.sub(r'(相談(?:を?され|を受け|を?し))て?[、，,]', r'\1た。', action)
    parts = deque(re.split(r'。\s*', action))
    turns = []
    while parts:
        marker = _NEXT if turns else _FIRST
        scene = parts.popleft()
        prefix = marker.match(scene).group()
        if repeated and (ordinal := _ORDINAL.match(scene)):
            value = ordinal['index']
            if value == '最初' and turns:
                return None
            if value not in ('最初', '最後') and _number(value[0]) != len(turns) + 1:
                return None
            prefix = ordinal.group()
        text = scene[len(prefix):]
        if turn := _TURN.fullmatch(text):
            person = turn['to'] or turn['source'] or turn['caller']
            topic = turn['topic']
            if turn['same']:
                topics = {t.topic for t in turns}
                if len(topics) != 1:
                    return None
                topic, = topics
            entry = _Turn(person, bool(turn['to']), topic, '', prefix)
            if not repeated and turns and turns[-1].person == person and turns[-1].writer_asked == entry.writer_asked:
                return None
        elif not (entry := _resume(text, prefix, turns, parts)):
            return None
        if parts and (answer := _RESPONSE.fullmatch(parts[0])):
            actor = answer['actor']
            writer = actor and re.fullmatch(_LISTENER_SELF, actor)
            if entry.partners:
                if actor and not writer and actor not in entry.partners:
                    return None
            elif (entry.writer_asked and actor != entry.person) or (not entry.writer_asked and not writer):
                return None
            parts.popleft()
            reply = (answer['reply'].replace('きました', 'いた').replace('しました', 'した')
                     .replace('伝えました', '伝えた').replace('しませんでした', 'しなかった'))
            if entry.partners:
                if actor:
                    reply = ('ご自身' if writer else _RECIPIENT.get(actor, actor)) + 'は' + reply
                else:
                    # Do not silently attach an unsourced action to the preceding speaker.
                    reply = f'「{answer["reply"]}」'
            entry = entry._replace(response=reply)
        if prefix.startswith('最後') and parts:
            return None
        turns.append(entry)
    if len(turns) < 2:
        return None
    if not any(t.partners for t in turns) and len({t.person for t in turns}) > 1:
        # Do not expand a two-person consultation to unrelated people.
        if len({(t.person, t.topic) for t in turns}) == len({t.topic for t in turns}):
            return None
    return turns


def _account(part, person):
    """The writer can quote a request, state a private wish or infer the other person's wish."""
    if writer := re.match(_SELF, part):
        if spoken := _QUOTE.fullmatch(part, writer.end()):
            return 'own', spoken['words']
        if wanted := _WISH.fullmatch(part, writer.end()):
            return 'wish', wanted['wish'].replace('自分の', 'ご自身の')
        if (part.startswith(person + 'が', writer.end())
                and (view := _LISTENER_IMPRESSION.fullmatch(part, writer.end()))
                and view.end('thought') == len(part)):
            verb = '思い' if view['thought'].startswith('思') else '感じ'
            return 'guess', f'「{view["reading"]}{view["opinion"] or ""}」と{verb}'
    elif speaker := re.match(re.escape(person) + r'[はが][、，,]?', part):
        if spoken := _QUOTE.fullmatch(part, speaker.end()):
            return 'said', spoken['words']


def _accounts(memo, person, *, first_writer=None):
    # A period inside a quotation is not a change of speaker.
    visible = _top_level_text(memo)
    if not visible or visible.count('。') != 1:
        return None
    split = visible.index('。')
    notes = {}
    for i, part in enumerate((memo[:split].strip(), memo[split + 1:].strip())):
        note = _account(part, person)
        if not note:
            return None
        kind, words = note
        notes[kind] = words
        if i == 0 and first_writer is not None and (kind in ('own', 'wish')) != first_writer:
            return None
    if ('own' in notes or 'wish' in notes) and ('said' in notes or 'guess' in notes):
        return tuple(notes.get(k) for k in ('own', 'wish', 'said', 'guess'))


_NUMBER = '一二三四五六七八九'
_ORDINAL = re.compile(rf'(?P<index>最初|最後|[1-9１-９{_NUMBER}](?:度|回)目)(?:の相談)?(?:には?|では?|は)[、，,]?')
_SUBJECT = re.compile(rf'(?P<topic>{_NAMED_SUBJECT})(?:の相談では?|の相談は|については?|のことで)[、，,]?')


# A later choice is a revision only when the writer says so. Keep the
# consultation number distinct from carrying out the decision.
_COUNTED = re.compile(_SELF + rf'(?P<person>{_CONSULT_PARTICIPANT})に(?P<topic>{_NAMED_SUBJECT})'
                      rf'(?:について|のことで)[、，,]?(?P<count>[2-9２-９{_NUMBER[1:]}])(?P<unit>回|度)'
                      r'相談(?:した|しました)')
_CHOICE = (rf'(?:(?:{_NAMED_SUBJECT})を)?(?:引き受ける|引き受けない|受ける|受けない|断る|断らない|見送る|'
           r'やめる|続ける|休む|行く|行かない|[一-鿿々ァ-ヺー]{2,10}(?:する|しない))')
_BEFORE = re.compile(rf'(?:{_SELF})?(?P<old>{_CHOICE})(?P<ending>つもりだった|と決めた|ことにした)')
_REVISE = re.compile(
    rf'(?:{_SELF})?(?:(?:その|前の|先ほどの)判断を訂正して?[、，,]?(?P<new>{_CHOICE})(?:と決めた|ことにした)|'
    rf'「(?P<before>{_CHOICE})」から「(?P<after>{_CHOICE})」に(?:判断を)?訂正した)')


def _number(index):
    return _NUMBER.index(index) + 1 if index in _NUMBER else int(index)


def receive_revision(memo, action, follow):
    """The ordinal belongs to the named interaction, never the last one by default."""
    first, sep, later = memo.partition('。')
    before, after = _ORDINAL.match(first), _ORDINAL.match(later.strip())
    if not sep or not before or not after:
        return None
    early, late = first[before.end():], later.strip()[after.end():]
    if _REVISE.fullmatch(early):
        before, after = after, before
        early, late = late, early
    initial, changed = _BEFORE.fullmatch(early), _REVISE.fullmatch(late)
    if not initial or not changed or after['index'] == '最初' or before['index'] == '最後':
        return None
    if before['index'] != '最初' and _number(before['index'][0]) != 1:
        return None
    old = initial['old']
    new = changed['new'] or changed['after']
    if old == new or (changed['before'] and changed['before'] != old):
        return None
    turns = []
    if counted := _COUNTED.fullmatch(action):
        who, topic = counted['person'], counted['topic']
        n, unit = _number(counted['count']), counted['unit']
    else:
        turns = _turns(action, repeated=True)
        if not turns or not all(t.writer_asked for t in turns):
            return None
        who, topic = turns[0].person, turns[0].topic
        if any(not t.marker or (t.person, t.topic) != (who, topic) for t in turns[1:]):
            return None
        n, unit = len(turns), '度' if '度' in after['index'] else '回'
    position = after['index']
    if n > len(_NUMBER) or (position != '最後' and not 1 < _number(position[0]) <= n):
        return None
    name = _RECIPIENT.get(who, who)
    opening = f'{topic}について、{name}に{_NUMBER[n-1]}{unit}相談したのですね。'
    replies = [f'{_NUMBER[i]}{unit}目に{t.response}' for i, t in enumerate(turns) if t.response]
    heard = f'{name}は' + _join_actions(replies) + 'と伺いました。' if replies else ''
    when = '最初、' if before['index'] == '最初' else before['index'] + 'に'
    past = 'つもりで' if initial['ending'] == 'つもりだった' else 'と決め'
    decision = f'ご自身は{when}{old}{past}、{position}にその判断を訂正し、{new}ことにしたのですね。'
    return opening + heard + decision + follow


def _resumed_note(part, turn):
    """Preserve an omitted subject when several people discussed the same matter."""
    if quote := _HEARD.fullmatch(part):
        speaker = quote['person'] or turn.person
        if speaker and speaker not in turn.partners:
            return None
        source = _RECIPIENT.get(speaker, speaker) + 'から' if speaker else ''
        return f'{source}「{quote["words"]}」と{quote["verb"]}'
    if quote := _QUOTE.fullmatch(part):
        # Active speech without a subject can also be the writer's words.
        return f'「{quote["words"]}」という言葉があり'
    for person in turn.partners:
        note = _account(part, person)
        if not note:
            continue
        kind, words = note
        if kind == 'said':
            return f'{_RECIPIENT.get(person, person)}が「{words}」と話し'
        if kind == 'guess':
            return f'{_RECIPIENT.get(person, person)}について{words}'
        if kind == 'own':
            return f'ご自身が「{words}」と伝え'
        if kind == 'wish':
            return words.removesuffix('かった') + 'いという思いがあり'


def _notes_by_turn(memo, turns):
    """Match the actual speaker along with the role, subject and any explicit position."""
    visible = _top_level_text(memo)
    if not visible or visible.count('。') >= len(turns):
        return None
    notes = {}
    start = 0
    for end in (m.start() for m in re.finditer(r'。|$', visible)):
        part = memo[start:end].strip()
        start = end + 1
        if back := _RESUMED_NOTE.match(part):
            topic = back['topic'] if back['topic'] != '最初' else turns[0].topic
            matches = [(i, ('back', detail)) for i, turn in enumerate(turns)
                       if turn.partners and turn.topic == topic
                       and (detail := _resumed_note(part[back.end():], turn))]
        else:
            order = _ORDINAL.match(part)
            subject = _SUBJECT.match(part) if not order else None
            index = None
            if order:
                value = order['index']
                if value in ('最初', '最後'):
                    index = 0 if value == '最初' else len(turns) - 1
                else:
                    index = _number(value[0]) - 1
                if index >= len(turns) or any(not t.marker and not t.partners for t in turns[1:]):
                    return None
                if any(t.partners for t in turns[:index + 1]):
                    return None
            prefix = order or subject
            words = part[prefix.end():] if prefix else part
            matches = []
            for i, turn in enumerate(turns):
                if index is not None and index != i or subject and subject['topic'] != turn.topic:
                    continue
                if turn.partners:
                    if _resumed_note(words, turn):
                        return None  # No evidence that these words came before the return.
                    continue
                note = _account(words, turn.person)
                if note and (note[0] in ('own', 'wish')) == turn.writer_asked:
                    matches.append((i, note))
        # Never infer a match by eliminating notes already used.
        if len(matches) != 1 or matches[0][0] in notes:
            return None
        i, note = matches[0]
        notes[i] = note
    return notes


_JOINT = re.compile(rf'(?:{_SELF})?(?P<first>{_CONSULT_PARTICIPANT})と(?=(?:{_CONSULT_PARTICIPANT})から)')
_DIRECTED_REPLY = re.compile(
    _SELF + rf'(?P<person>{_CONSULT_PARTICIPANT})'
    + rf'(?P<reply>の話を(?:{_LISTEN_HOW})?(?:聞|聴)いた|'
    + rf'に(?:{_ADVICE}をした|(?:自分の)?(?:意見|考え)を伝えた))')


# A quotation can contain several speakers, including a return to an
# earlier speaker. A label stops at the boundary of its utterance.
_UNNAMED = r'(?:話者不明|話し手不明|不明|誰か|[?？])'
_SPEAKER = rf'(?:{_CONSULT_PARTICIPANT}|{_LISTENER_SELF}|{_UNNAMED})'
_QUOTED_LINE = re.compile(
    rf'(?:(?P<label>{_SPEAKER})\s*[:：]\s*)?'
    rf'(?P<words>{_REQUEST}い(?:です)?|[^「」『』。:：；;／/\n\r]{{1,70}}?)'
    rf'(?:[。；;／/\n\r]\s*|[、，,　 \t]\s*(?={_SPEAKER}\s*[:：])|$)')


def _dialogue(memo, people):
    if (memo[:1], memo[-1:]) not in (('「', '」'), ('『', '』')):
        return None
    body = memo[1:-1].strip()
    offset = 0
    lines = []
    speakers = set()
    while offset < len(body):
        line = _QUOTED_LINE.match(body, offset)
        if not line or not (words := line['words'].strip()):
            return None
        speaker = line['label']
        if speaker in people:
            speakers.add(speaker)
            name = _RECIPIENT.get(speaker, speaker)
        elif speaker and re.fullmatch(_LISTENER_SELF, speaker):
            speakers.add('self')
            name = 'ご自身'
        else:
            if speaker and not re.fullmatch(_UNNAMED, speaker):
                return None
            if not speaker and not re.fullmatch(_WORDS, f'「{words}」'):
                return None
            name = ''
        lines.append((name, words))
        offset = line.end()
    if len(lines) < 2 or not speakers or (len(speakers) == 1 and all(n for n, _ in lines)):
        return None
    parts = []
    pending, seen = [], set()
    for name, words in lines:
        if name and name not in seen:
            seen.add(name)
            pending.append(f'{name}は「{words}」')
            continue
        if pending:
            parts.append('、'.join(pending) + 'と話したのですね。')
            pending.clear()
        source = f'{name}からは' if name else ''
        parts.append(f'{source}「{words}」という言葉もありましたね。')
    if pending:
        parts.append('、'.join(pending) + 'と話したと伺いました。')
    return ''.join(parts)


def _join_actions(actions):
    def stem(text):
        if text.endswith(('聞いた', '聴いた')):
            return text[:-2] + 'き'
        if text.endswith('しなかった'):
            return text.removesuffix('しなかった') + 'せず'
        return text[:-1]

    return ''.join(stem(r) + '、' for r in actions[:-1]) + actions[-1]


def receive_joint(memo, action, follow):
    """Two named speakers in one consultation do not make two separate events."""
    opening, *responses = re.split(r'。\s*', action)
    first = _JOINT.match(opening)
    if not first or not (event := _TURN.fullmatch(opening, first.end())):
        return None
    people = (first['first'], event['source'])
    if not people[1] or people[0] == people[1] or not event['topic']:
        return None
    turns = [_Turn(person, False, event['topic'], '', '') for person in people]
    dialogue = _dialogue(memo, people)
    notes = {} if dialogue else _notes_by_turn(memo, turns)
    if not notes and not dialogue:
        return None
    names = {person: _RECIPIENT.get(person, person) for person in people}
    parts = ['と'.join(names.values()) + f'から{event["topic"]}について相談されたのですね。']
    remarks = []
    for i, (kind, words) in notes.items():
        name = names[people[i]]
        remarks.append(f'{name}は「{words}」と話し' if kind == 'said' else f'{name}については、{words}')
    parts.append(dialogue or _past_clause('、'.join(remarks)) + 'と伺いました。')
    replies = []
    for response in responses:
        directed = _DIRECTED_REPLY.fullmatch(response)
        if not directed or directed['person'] not in people:
            return None
        act = directed['reply'].replace('自分の', 'ご自身の')
        replies.append(names[directed['person']] + act)
    if replies:
        parts.append('ご自身は' + _join_actions(replies) + 'のですね。')
    return ''.join(parts) + (_speaker_follow(follow) if dialogue else follow)


def _speaker_follow(follow):
    # A quoted speaker's feeling need not be the writer's selected feeling.
    if follow.startswith('今の少し悲しい'):
        return follow.replace('今の少し悲しい', '少し悲しいというご自身の', 1)
    return follow


def _past_clause(words):
    return words[:-1] + 'った' if words.endswith(('あり', '思い')) else words + 'た'


def _resumed_scene(turn, words, ending):
    opening = f'{turn.topic}の話に戻ったとき、'
    if turn.response and not turn.response.startswith('「'):
        detail = words + '、' if words else ''
        return opening + detail + turn.response + ending
    if words:
        scene = opening + _past_clause(words) + ending
        if turn.response:
            scene += turn.response + 'とも書かれていました。'
        return scene
    if turn.response:
        return opening + turn.response + 'と書かれていました。'
    return f'{turn.topic}の話に戻った' + ending


def _receive_multiple(memo, turns, follow):
    dialogue = None
    if all(t.writer_asked is False for t in turns) and len({t.topic for t in turns}) == 1:
        dialogue = _dialogue(memo, {t.person for t in turns})
    notes = {} if dialogue else _notes_by_turn(memo, turns)
    if not notes and not dialogue:
        return None
    parts = []
    for i, turn in enumerate(turns):
        kind, words = notes.get(i, ('', ''))
        link = turn.marker.rstrip('、，,')
        prefix = link + '、' if link else ''
        ending = 'と伺いました。' if i % 2 else 'のですね。'
        who = _RECIPIENT.get(turn.person, turn.person)
        if turn.partners:
            parts.append(prefix + _resumed_scene(turn, words, ending))
            continue
        if turn.writer_asked:
            if kind == 'wish':
                scene = f'ご自身が{who}に{turn.topic}について相談したときは、{words}'
                if turn.response:
                    scene = scene.removesuffix('かった') + f'いという思いがあり、{who}が{turn.response}'
            else:
                recipient = '' if turn.response else who + 'に'
                request = f'「{words}」と' if kind == 'own' else ''
                scene = f'ご自身が{recipient}{turn.topic}について{request}相談した'
                if turn.response:
                    scene += f'とき、{who}が{turn.response}'
        else:
            request = f'「{words}」と' if kind == 'said' else ''
            scene = f'{who}から{turn.topic}について{request}相談され'
            if kind == 'guess':
                scene += '、' + words
            if turn.response:
                scene += '、' + turn.response.replace('自分の', 'ご自身の')
            else:
                scene = _past_clause(scene)
        parts.append(prefix + scene + ending)
    if dialogue:
        parts.append(dialogue)
        return ''.join(parts) + _speaker_follow(follow)
    if follow.startswith('今の少し'):
        follow = follow.removeprefix('今の')
    return ''.join(parts) + follow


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
    if (not turns or len(turns) != 2 or (paired and not turns[1].marker)
            or turns[0].person != turns[1].person or turns[1].partners):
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

    turns = _turns(action)
    if turns and (len(turns) > 2 or turns[0].person != turns[1].person or turns[1].partners):
        return _receive_multiple(memo, turns, follow)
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
