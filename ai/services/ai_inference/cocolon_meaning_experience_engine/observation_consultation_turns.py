"""Read both sides of an exchange without giving one listener the other's words."""
from __future__ import annotations

import re
from collections import deque
from itertools import groupby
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
           r'やめる|続ける|休む|行く|行かない|保留にする|[一-鿿々ァ-ヺー]{2,10}(?:する|しない))')
_BEFORE = re.compile(rf'(?:{_SELF})?(?P<old>{_CHOICE})(?P<ending>つもりだった|と決めた|ことにした)')
_REVISE = re.compile(
    rf'(?:{_SELF})?(?:(?:(?:もう一度|さらに|改めて)[、，,]?)?(?:その|前の|先ほどの)?判断を再?訂正して?[、，,]?'
    rf'(?P<new>{_CHOICE})(?:と決めた|ことにした)|'
    rf'「(?P<before>{_CHOICE})」から「(?P<after>{_CHOICE})」に(?:判断を)?再?訂正した)')
_WRITTEN = re.compile(_SELF + rf'(?P<topic>{_NAMED_SUBJECT})を(?P<original>{_CHOICE})と書いた')
_REWRITTEN = re.compile(rf'再?訂正して?[、，,]?(?P<edit>{_CHOICE})と書いた')
_CLARIFIED = re.compile(rf'(?:最初から|初めから)(?P<actual>{_CHOICE})(?P<ending>と決めていた|つもりだった)')


def _number(index):
    return _NUMBER.index(index) + 1 if index in _NUMBER else int(index)


def _corrected_record(lines, action, follow):
    """Correcting the account of a decision is not changing the decision."""
    event = _TURN.fullmatch(action)
    if len(lines) < 4 or not event or not event['to'] or lines[-2] != '再訂正':
        return None
    first, final = _WRITTEN.fullmatch(lines[0]), _CLARIFIED.fullmatch(lines[-1])
    if not first or not final or first['topic'] != event['topic']:
        return None
    edits = [_REWRITTEN.fullmatch(line) for line in lines[1:-2]]
    if not all(edits):
        return None
    for choice in [first['original'], *(edit['edit'] for edit in edits), final['actual']]:
        if 'を' in choice and choice.partition('を')[0] != event['topic']:
            return None
    name = _RECIPIENT.get(event['to'], event['to'])
    return (f'{event["topic"]}について、{name}に相談したと伺いました。'
            f'書き直してくださったとおり、ご自身は{lines[-1]}のですね。' + follow)


def _revisions(lines, total):
    # Order the account by the stated position, not the order of the
    # sentences. Each quoted prior decision must match the latest one.
    ordered = {}
    for line in lines:
        mark = _ORDINAL.match(line)
        if not mark:
            return None
        label = mark['index']
        position = 1 if label == '最初' else total if label == '最後' else _number(label[0])
        detail = line[mark.end():]
        if position > total:
            return None
        # Two statements about one round require an explicit second
        # correction and its exact prior value. They are not two visits.
        if position in ordered and (position == 1 or '再訂正' not in detail):
            return None
        ordered.setdefault(position, []).append((label, detail))
    if 1 not in ordered or len(ordered) < 2:
        return None
    before, original = ordered.pop(1)[0]
    first = _BEFORE.fullmatch(original)
    if not first:
        return None
    current = first['old']
    when = '最初、' if before == '最初' else before + 'に'
    past = 'つもりで' if first['ending'] == 'つもりだった' else 'と決め'
    parts = [f'ご自身は{when}{current}{past}']
    changes = [(label, line, i > 0) for pos in sorted(ordered)
               for i, (label, line) in enumerate(ordered[pos])]
    for i, (label, line, again) in enumerate(changes):
        changed = _REVISE.fullmatch(line)
        if not changed or (again and not changed['before']):
            return None
        if changed['before'] and changed['before'] != current:
            return None
        new = changed['new'] or changed['after']
        if new == current:
            return None
        if len(changes) == 1:
            parts.append(f'{label}にその判断を訂正し、{new}ことにした')
        else:
            verb = '訂正' if i == 0 else '再訂正'
            ending = 'した' if i + 1 == len(changes) else 'し'
            scope = 'さらにその回の判断を' if again else f'{label}には'
            parts.append(f'{scope}「{new}」と{verb}{ending}')
        current = new
    return '、'.join(parts) + 'のですね。'


# A reason in one clause belongs to that decision, not to a later edit.
_REASON = r'[^。「」『』、，,]{1,36}(?:た|たい|ない|ある|いる)(?:ので|から)'
_NAMED_DECISION = re.compile(
    rf'(?:(?P<lead>{_REASON})[、，,]?{_SELF}|{_SELF}(?:(?P<reason>{_REASON})[、，,]?)?)'
    rf'(?P<item>{_NAMED_SUBJECT})を(?P<choice>{_CHOICE})(?:と決めた|ことにした)')
_NAMED_CHANGE = re.compile(
    rf'(?:{_SELF})?(?P<item>{_NAMED_SUBJECT})の判断を'
    rf'(?:「(?P<before>{_CHOICE})」から「(?P<after>{_CHOICE})」に再?訂正した|'
    rf'再?訂正して?[、，,]?(?:(?P<reason>{_REASON})[、，,]?)?(?P<new>{_CHOICE})(?:と決めた|ことにした))')


def _named_decisions(lines, action, follow, anxiety):
    """Validate a correction against its own item, then report in source order."""
    from .observation_voice import _ERRAND

    event = _TURN.fullmatch(action)
    if not event or not event['to'] or not event['topic']:
        return None
    choices, revisions, sequence = {}, {}, []
    for line in lines:
        # Keep an intervening errand in its own sentence. It neither
        # explains a change nor resets the previous choice for an item.
        if sequence and _ERRAND.fullmatch(line):
            sequence.append((None, None, line.replace('寄りました', '寄った'), ''))
            continue
        if initial := _NAMED_DECISION.fullmatch(line):
            item = initial['item']
            if item in choices or 'を' in initial['choice']:
                return None
            choices[item] = (initial['choice'], initial['lead'] or initial['reason'] or '')
            sequence.append((0, item, *choices[item]))
            continue
        change = _NAMED_CHANGE.fullmatch(line)
        if not change or change['item'] not in choices:
            return None
        target = change['item']
        changes = revisions.setdefault(target, [])
        last = changes[-1][0] if changes else choices[target][0]
        if (change['before'] and change['before'] != last) or (not changes and '再訂正' in line):
            return None
        updated = change['after'] or change['new']
        if 'を' in updated or updated == last:
            return None
        changes.append((updated, change['reason'] or ''))
        sequence.append((len(changes), target, *changes[-1]))
    if len(choices) < 2 or not revisions or any(len(edits) < 2 for edits in revisions.values()):
        return None
    who = _RECIPIENT.get(event['to'], event['to'])
    parts = [f'{event["topic"]}について、{who}に相談したのですね。']
    intervening = any(stage is None for stage, *_ in sequence)
    if sequence[-1][0] is None:
        return None
    if len(revisions) > 1 or intervening:
        # Join consecutive decisions at the same stage without regrouping by item.
        offset = 0
        for stage, group in groupby(sequence, key=lambda entry: entry[0]):
            if stage is None:
                for _, _, fact, _ in group:
                    parts.append(f'{fact}ことも伺いました。')
                    offset += 1
                continue
            statements = [f'{item}は{why}「{choice}」' for _, item, choice, why in group]
            offset += len(statements)
            choices_text = '、'.join(statements)
            if not stage:
                parts.append(choices_text + 'と決めたと伺いました。')
            elif stage == 1:
                parts.append('その後、' + choices_text + 'と訂正したのですね。')
            elif offset == len(sequence) and anxiety is not None:
                # The writer's feeling and their last choices are both explicit.
                # The record need not say that one led to the other.
                feeling = {'少し': '少し不安な気持ち', '': '不安', 'とても': '強い不安'}[anxiety]
                if intervening:
                    parts.append(f'最後に、{choices_text}と改めたのですね。')
                    parts.append(f'判断を見直したいきさつも、今の{feeling}も、Emlisに聞かせてくださってありがとうございます。')
                    return ''.join(parts)
                parts.append(f'最後に、{choices_text}と改めたことも、今の{feeling}も、Emlisに伝わりました。')
                # Only the latest decision on each item determines whether
                # it is still open. Do not transfer a reason between edits.
                final = {item: choice for _, item, choice, _ in sequence}
                held = [item for item, choice in final.items() if choice == '保留にする']
                if len(held) == 1:
                    parts.append(f'{held[0]}のことは、ご自身のペースで考えられますように。')
                else:
                    parts.append('その不安が少しでも和らぎますように。')
                return ''.join(parts)
            else:
                parts.append('さらに、' + choices_text + 'と改めたと伺いました。')
        return ''.join(parts) + follow
    target, changes = next(iter(revisions.items()))
    decisions = []
    for item, (choice, reason) in choices.items():
        when = '初めに' if item == target else ''
        decisions.append(f'{item}は{when}{reason or ""}{choice}と決め')
    parts.append('、'.join(decisions) + 'たと伺いました。')
    parts.append(f'{target}については、')
    for choice, why in changes[:-1]:
        parts.append(f'{why}「{choice}」と訂正したあと、')
    final, why = changes[-1]
    parts.append(f'{why}「{final}」と改めたのですね。')
    return ''.join(parts) + follow


def receive_revision(memo, action, follow, *, anxiety=None):
    """Bind each change to its consultation without implying the decision was acted on."""
    lines = re.split(r'。\s*', memo)
    if len(lines) >= 4 and (named := _named_decisions(lines, action, follow, anxiety)):
        return named
    if len(lines) >= 2 and lines[-2] == '再訂正':
        return _corrected_record(lines, action, follow)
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
        n, unit = len(turns), '度' if '度目' in memo else '回'
    if n > len(_NUMBER) or not (decision := _revisions(lines, n)):
        return None
    name = _RECIPIENT.get(who, who)
    opening = f'{topic}について、{name}に{_NUMBER[n - 1]}{unit}相談したのですね。'
    replies = [f'{_NUMBER[i]}{unit}目に{t.response}' for i, t in enumerate(turns) if t.response]
    heard = f'{name}は' + _join_actions(replies) + 'と伺いました。' if replies else ''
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
    rf'(?:[。；;／/\n\r]\s*|(?:[、，,　 \t]|(?<=[？?！!]))\s*(?={_SPEAKER}\s*[:：])|$)')


_SAY = r'(?:言った|話した|伝えた|言い換えた|繰り返した|言いました|話しました|伝えました|言い換えました|繰り返しました)'
_SEPARATE_LINE = re.compile(
    rf'(?:(?P<label>{_SPEAKER})(?P<link>[はがも])?[、，,：:]?\s*)?'
    r'(?P<quote>「[^「」『』]{1,80}」|『[^「」『』]{1,80}』)'
    rf'(?:(?:(?:と|って)(?:(?P<actor>{_SPEAKER})(?P<actor_link>[はがも]))?|。\s*そう)(?P<said>{_SAY})'
    rf'(?:のは(?P<source>{_SPEAKER})(?:だった|でした))?|'
    rf'は(?P<owner>{_SPEAKER})の(?:発言|言葉)(?:だった|でした))?'
    r'(?:[。\n\r]\s*|\s*(?=[「『])|$)')
_POSITION = rf'(?:最初|最後|[1-9１-９{_NUMBER}](?:つ|番|回)目)'
_CREDIT = re.compile(
    rf'(?P<places>{_POSITION}(?:と{_POSITION})*)(?:の(?:発言|言葉))?(?:は|に話したのは|に言ったのは)'
    rf'(?P<person>{_SPEAKER})(?:の(?:発言|言葉))?(?:だった|でした|で)')


_CREDIT_EDIT = re.compile(
    rf'(?:(?P<single>発言者は|そう(?:言った|話した)のは)|(?P<position>{_POSITION}|直前)(?:の(?:発言者?|言葉))?(?:は|に話したのは|に言ったのは)|'
    r'「(?P<words>[^「」]+)」(?:と言ったのは|と話したのは|の発言者は|は))'
    rf'(?:(?P<old>{_SPEAKER})(?:の(?:発言|言葉))?(?:ではなく|じゃなく)[、，,]?)?'
    rf'(?P<new>{_SPEAKER})(?:の(?:発言|言葉))?(?:だった|でした)')
_CREDIT_MOVE = re.compile(
    rf'(?:(?P<single>発言者)|(?P<position>{_POSITION}|直前)の発言者|「(?P<words>[^「」]+)」の発言者)を'
    rf'(?P<old>{_SPEAKER})から(?P<new>{_SPEAKER})に(?P<again>再)?訂正(?:した|しました)')
_CREDIT_MARKER = re.compile(r'(再)?訂正(?:して|します)?[。:：、，,]\s*')


def _trailing_edits(memo):
    """Only explicit speaker replacements outside the quoted speech update an attribution."""
    if not re.search('訂正|ではなく|じゃなく', memo):
        return memo, []
    visible = _top_level_text(memo)
    if visible is None:
        return memo, []
    boundaries = [i for i, char in enumerate(visible) if char == '。']
    end, edits = len(memo), []
    while boundaries:
        start = boundaries.pop()
        # 「訂正。…」 can span two sentences. A bare contrast must name both
        # parties and explicitly identify an utterance, not merely a position.
        if boundaries and _CREDIT_MARKER.fullmatch(memo[boundaries[-1] + 1:start + 1].lstrip()):
            start = boundaries.pop()
        clause = memo[start + 1:end].strip()
        marker = _CREDIT_MARKER.match(clause)
        if marker:
            clause = clause[marker.end():]
        if edit := _CREDIT_MOVE.fullmatch(clause):
            again = edit['again']
        elif edit := _CREDIT_EDIT.fullmatch(clause):
            if not marker and (not edit['old'] or not re.search('発言|言葉|言った|話した', visible[start + 1:end])):
                break
            again = None
        else:
            break
        edits.append((bool(again or (marker and marker[1])), edit))
        end = start
    edits.reverse()
    return memo[:end], edits


def _position(label, count):
    return 0 if label == '最初' else count - 1 if label in ('最後', '直前') else _number(label[0]) - 1


def _edit_credits(raw, edits, people):
    # Never replace all identical quotations or use the other participant by elimination.
    changed = set()
    for again, edit in edits:
        if not (edit['new'] in people or re.fullmatch(_LISTENER_SELF, edit['new'])):
            return False
        if edit['single']:
            if len(raw) != 1:
                return False
            index = 0
        elif edit['position']:
            index = _position(edit['position'], len(raw))
        else:
            matches = [i for i, (_, words, _) in enumerate(raw) if words == edit['words']]
            if len(matches) != 1:
                return False
            index = matches[0]
        if index >= len(raw) or (again and index not in changed):
            return False
        previous, words, verb = raw[index]
        if not previous or re.fullmatch(_UNNAMED, previous) or (edit['old'] and edit['old'] != previous):
            return False
        if previous == edit['new'] or (re.fullmatch(_LISTENER_SELF, previous) and re.fullmatch(_LISTENER_SELF, edit['new'])):
            return False
        raw[index] = edit['new'], words, verb
        changed.add(index)
    return True


def _credits(tail, count):
    """Use only stated positions. The same words can occur at several offsets."""
    if not tail.endswith(('だった', 'でした')):
        return None
    assigned = {}
    for part in re.split(rf'[、，,。]\s*|(?<=で)(?={_POSITION})', tail):
        credit = _CREDIT.fullmatch(part)
        if not credit:
            return None
        for label in credit['places'].split('と'):
            index = _position(label, count)
            if index >= count or index in assigned:
                return None
            assigned[index] = credit['person']
    return assigned


def _dialogue_lines(memo, people):
    """Keep each occurrence in source order, even where two words are identical."""
    memo, edits = _trailing_edits(memo)
    end = max(memo.rfind('」'), memo.rfind('』')) + 1
    tail = memo[end:].lstrip('。 \n\r')
    if end and re.match(_POSITION, tail):
        memo = memo[:end]
    else:
        tail = ''
    separate = memo.count('「') + memo.count('『') > 1 or bool(end and memo[end:])
    if separate:
        body, pattern = memo, _SEPARATE_LINE
    elif (memo[:1], memo[-1:]) in (('「', '」'), ('『', '』')):
        body, pattern = memo[1:-1].strip(), _QUOTED_LINE
    else:
        return None
    offset, raw, attributed = 0, [], bool(tail or edits)
    also = set()
    while offset < len(body):
        line = pattern.match(body, offset)
        if not line:
            return None
        speaker = line['label']
        verb = line['said'] if separate else ''
        if separate:
            if 'も' in (line['link'], line['actor_link']):
                also.add(len(raw))
            labels = [line[k] for k in ('label', 'actor', 'source', 'owner') if line[k]]
            if len(labels) > 1 or (verb and not labels) or (line['link'] and not verb):
                return None
            if labels and not speaker:
                attributed, speaker = True, labels[0]
        words = (line['quote'][1:-1] if separate else line['words']).strip()
        if separate and re.search('[:：]', words):
            inner = _QUOTED_LINE.fullmatch(words)
            if speaker or not inner or not inner['label']:
                return None
            speaker, words = inner['label'], inner['words'].strip()
        if not words:
            return None
        raw.append((speaker, words, verb or ''))
        offset = line.end()
    if not raw or (len(raw) < 2 and not attributed):
        return None
    assigned = _credits(tail, len(raw)) if tail else {}
    if assigned is None:
        return None
    for index, speaker in assigned.items():
        if raw[index][0]:
            return None
        raw[index] = speaker, *raw[index][1:]
    if edits and not _edit_credits(raw, edits, people):
        return None
    lines, previous, restatements = [], {}, set()
    for i, (speaker, words, verb) in enumerate(raw):
        if speaker in people:
            name = _RECIPIENT.get(speaker, speaker)
        elif speaker and re.fullmatch(_LISTENER_SELF, speaker):
            name = 'ご自身'
        else:
            if speaker and not re.fullmatch(_UNNAMED, speaker):
                return None
            if not speaker and re.search('訂正|撤回|取り消|勘違い|言っていない', words):
                return None
            # An unlabelled 私 inside a quote is not the author of the record.
            name = ''
        if i in also and not (name and any(n and n != name and w == words for n, w in lines)):
            return None
        if verb.startswith('言い換'):
            if not name or name not in previous or previous[name] == words:
                return None
            restatements.add(i)
        if verb.startswith('繰り返') and (not name or (name, words) not in lines):
            return None
        lines.append((name, words))
        previous[name] = words
    named = [name for name, _ in lines if name]
    if len(named) == len(lines):
        # Ordinary one-to-one notes already have their own speaker/turn binding.
        if not attributed and not restatements and (separate or len(set(named)) == 1) and len(set(lines)) == len(lines):
            return None
    elif not named and len(people) < 2:
        return None
    return lines, restatements, bool(edits)


def _dialogue(memo, people):
    return _dialogue_text(_dialogue_lines(memo, people))


def _dialogue_text(parsed):
    if not parsed:
        return None
    lines, restated, corrected = parsed
    # An unlabelled tail is not a continuation by the last named speaker.
    # Report a question *as* a question, keeping the original quoted record
    # intact without asking it again in Emlis's own voice.
    end = len(lines)
    while end and not lines[end - 1][0]:
        end -= 1
    if any(words.endswith(('？', '?')) for _, words in lines[:end]):
        # A question can also be followed by a newly named speaker. Keep
        # that boundary instead of extending the previous attribution.
        parts = []
        for person, words in lines:
            label = person + 'から' if person else ''
            if words.endswith(('？', '?')) and words.rstrip('？?'):
                parts.append(f'{label}「{words.rstrip("？?")}」という問いかけ')
            else:
                parts.append(f'{label}「{words}」という言葉')
        return 'があり、'.join(parts) + 'があったのですね。'
    if end < len(lines) and ((end and len(lines) - end > 1)
                             or any(words.endswith(('？', '?')) for _, words in lines[end:])):
        prefix = _dialogue_text((lines[:end], restated, corrected)) if end else ''
        remarks = []
        for _, words in lines[end:]:
            if words.endswith(('？', '?')) and words.rstrip('？?'):
                remarks.append(f'「{words.rstrip("？?")}」という問いかけ')
            else:
                remarks.append(f'「{words}」という言葉')
        return prefix + 'や、'.join(remarks) + ('も' if prefix else 'が') + 'ありましたね。'
    if len(lines) == 1:
        name, words = lines[0]
        return f'{name}は「{words}」と話したと伺いました。' if name else None
    if (len(lines) == 3 and lines[0] == lines[2] and lines[0] != lines[1]
            and lines[0][0] and lines[0][0] == lines[1][0]):
        name, words = lines[0]
        verb = '言い換え' if 1 in restated else '話し'
        return (f'{name}は「{words}」と話し、途中で「{lines[1][1]}」と{verb}てから、'
                f'もう一度「{words}」と話したと伺いました。')
    if not any(name for name, _ in lines):
        return '、'.join(f'「{words}」' for _, words in lines) + 'という言葉があったのですね。'
    if len(set(lines)) == 1:
        name, words = lines[0]
        count = _NUMBER[len(lines) - 1] if len(lines) <= len(_NUMBER) else str(len(lines))
        return f'{name}は「{words}」と{count}度話したと伺いました。'
    if (corrected and not restated and len(set(lines)) == len(lines)
            and lines[0][0] == lines[1][0] and all(name for name, _ in lines)):
        # Consecutive remarks by the same speaker can share one attribution.
        parts = []
        offset = 0
        for name, group in groupby(lines, key=lambda line: line[0]):
            phrases = [f'「{words}」' for _, words in group]
            offset += len(phrases)
            if len(phrases) > 1:
                parts.append(name + 'は' + '、'.join(phrases[:-1]) + 'と話し、' + phrases[-1] + 'とも話したと伺いました。')
            else:
                when = '最後に' if offset == len(lines) else '続いて'
                parts.append(f'{when}{phrases[0]}と話したのは{name}だったのですね。')
        return ''.join(parts)
    parts = []
    pending, seen = [], set()
    occurrences = set()
    for i, (name, words) in enumerate(lines):
        if name and name not in seen:
            seen.add(name)
            occurrences.add((name, words))
            particle = 'も' if restated and any(n and w == words for n, w in lines[:i]) else 'は'
            pending.append(f'{name}{particle}「{words}」')
            continue
        repeated = name and (name, words) in occurrences
        if i in restated and len(pending) == 1 and lines[i - 1][0] == name:
            parts.append(f'{pending.pop()}と話し、「{words}」と言い換えたのですね。')
            occurrences.add((name, words))
            continue
        if pending:
            ending = 'と話したと伺いました。' if corrected else 'と話したのですね。'
            parts.append('、'.join(pending) + ('と話し、' if repeated else ending))
            pending.clear()
        if i in restated:
            parts.append(f'{name}は「{words}」と言い換えたのですね。')
        elif repeated:
            parts.append(f'{name}はもう一度「{words}」と話したと伺いました。')
        elif corrected and name:
            when = '最後に' if i + 1 == len(lines) else ''
            parts.append(f'{when}「{words}」と話したのは{name}だったのですね。')
        elif not name and i and i + 1 < len(lines) and lines[i + 1][0]:
            parts.append(f'「{words}」という言葉もあり、')
        else:
            source = f'{name}からは' if name else ''
            parts.append(f'{source}「{words}」という言葉もありましたね。')
        occurrences.add((name, words))
    if pending:
        parts.append('、'.join(pending) + 'と話したと伺いました。')
    return ''.join(parts)


def receive_single_dialogue(memo, event, follow):
    if dialogue := _dialogue(memo, (event[2]['consultation'],)):
        return event[0] + 'のですね。' + dialogue + _speaker_follow(follow)


def _join_actions(actions):
    def stem(text):
        if text.endswith(('聞いた', '聴いた')):
            return text[:-2] + 'き'
        if text.endswith('しなかった'):
            return text.removesuffix('しなかった') + 'せず'
        return text[:-1]

    return ''.join(stem(r) + '、' for r in actions[:-1]) + actions[-1]


def receive_joint(memo, action, follow, *, dialogue_follow=None):
    """Two named speakers in one consultation do not make two separate events."""
    opening, *responses = re.split(r'。\s*', action)
    first = _JOINT.match(opening)
    if not first or not (event := _TURN.fullmatch(opening, first.end())):
        return None
    people = (first['first'], event['source'])
    if not people[1] or people[0] == people[1] or not event['topic']:
        return None
    turns = [_Turn(person, False, event['topic'], '', '') for person in people]
    parsed = _dialogue_lines(memo, people)
    dialogue = _dialogue_text(parsed)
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
    if dialogue:
        # A joint consultation does not mean that both people spoke.
        speakers = {speaker for speaker, words in parsed[0]}
        if dialogue_follow and speakers == set(names.values()):
            follow = dialogue_follow('お二人の言葉')
        elif dialogue_follow and '' in speakers:
            follow = dialogue_follow(event['topic'] + 'のお話')
        else:
            follow = _speaker_follow(follow)
    return ''.join(parts) + follow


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
