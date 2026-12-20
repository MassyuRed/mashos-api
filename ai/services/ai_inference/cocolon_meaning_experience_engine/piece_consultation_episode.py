"""Select a complete authored episode, never a superseded choice or one voice."""
import re

from .piece_interactions import _PEER, _SELF

# A correction of the account and a change in the decision are different
# events. Preserve the literal marker, chronology and both source clauses.
_TOPIC = r'[^「」。、！？!?\s]{1,32}?'
_START = re.compile(rf'(?P<writer>{_SELF})は、?(?P<peer>{_PEER})に(?P<topic>{_TOPIC})'
                    r'(?:について|の件で|のことで)(?P<count>[三3３]回)?相談(?:した|しました)。')
_AGAIN = r'(?:もう一度|もう一回|改めて|再び|また|二度目に|二回目に)'
_CHOICE = r'[^「」。、！？!?\s]{1,42}?'
_DECIDED = re.compile(rf'(?:最初は|初めは|まずは)?(?P<choice>{_CHOICE})'
                      r'(?:ことにした|と決めた|ことにしました|と決めました)。')
_REVISED = re.compile(rf'(?:(?:考え直して|考え直し|[^。、「」]{{1,38}}たかったので)、)?'
                      rf'(?:(?P<old>{_CHOICE})のをやめて、)?(?P<choice>{_CHOICE})'
                      r'(?:ことにした|と決めた|と決め直した|ことにしました|と決めました)。')
_WRITTEN = re.compile(rf'(?P<old>{_CHOICE})と書いた(?:が、|のは間違いで、|。訂正。(?P=old)のではなく、)'
                       rf'(?P<new>{_CHOICE})(?:のが正しい|ことにした|と決めた)。')
_UNRESOLVED = re.compile(
    rf'相談|訂正|取り消|誤り|間違|本当|実際|ではなく|やっぱり|仮に|かもしれ|らしい|と聞|と言|と書|と話|'
    rf'誰か|その|この|あの|[はが]|{_PEER}(?:も|に|から)|{_SELF}(?:も|に)')


def _stated_decision(sentences):
    # Use the same full-source boundaries as the reflection question. Only
    # the source is used here, never the question, an answer or a map.
    text = ''.join(sentences)
    if len(sentences) not in (2, 4) or '相談' not in text:
        return False
    from .deep_insight_decisions import decision
    choice = decision(text)
    if not choice or not sentences[-1].endswith(choice.quote + '。'):
        return False
    if len(sentences) == 2:
        speakers = [_UTTERANCE.fullmatch(line) for line in choice.context]
        return (choice.kind == '話者別の発言' and all(speakers)
                and len({m['speaker'] for m in speakers}) >= 2)
    writer = re.match(_SELF, text)
    if not writer or not re.search(re.escape(writer[0]) + r'[はが]', choice.quote):
        return False
    return not any(p != writer[0] for p in re.findall(rf'({_SELF})[はが]', text))


def _revision(sentences):
    if len(sentences) == 4 and _stated_decision(sentences):
        return True
    first = _START.fullmatch(sentences[0])
    if not first or _UNRESOLVED.search(first['topic']):
        return False
    peer, writer, topic = (re.escape(first[k]) for k in ('peer', 'writer', 'topic'))
    if first['count']:
        # The total is not evidence of a third decision. An explicit final
        # exchange can be kept, but the third outcome may be entirely absent.
        if len(sentences) not in (3, 4):
            return False
        if len(sentences) == 4 and not re.fullmatch(
                rf'[三３3]回目は(?:{writer}が)?{peer}の話を聞いた。', sentences[3]):
            return False
        one = re.fullmatch(r'[一1１]回目は、?(.+)', sentences[1])
        two = re.fullmatch(r'[二2２]回目[には]、?(.+)', sentences[2])
        if not (one and two):
            return False
        initial = _DECIDED.fullmatch(one[1])
        final = _REVISED.fullmatch(two[1])
        return bool(initial and final and not final['old'] and initial['choice'] != final['choice']
                    and not _UNRESOLVED.search(one[1]) and not _UNRESOLVED.search(two[1]))
    repeat = re.compile(
        rf'(?:その後、|そのあと、|次に、)?(?:{writer}は、?)?(?:同じ)?{peer}に'
        rf'(?:{_AGAIN}(?:{topic}(?:について|の件で|のことで)|同じ件で)|'
        rf'(?:{topic}(?:について|の件で|のことで)|同じ件で){_AGAIN})相談(?:した|しました)。')
    repeated = [i for i, s in enumerate(sentences) if repeat.fullmatch(s)]
    if repeated == [2, 4] and len(sentences) == 5 and not re.search(r'二[度回]目', sentences[4]):
        # A further consultation alone says nothing about another change.
        return _revision(sentences[:4])
    if len(repeated) != 1:
        return False
    remaining = [s.removeprefix(first['writer'] + 'は') for i, s in enumerate(sentences[1:], 1)
                 if i != repeated[0]]
    if repeated[0] in (1, len(sentences) - 1) and (fix := _WRITTEN.fullmatch(''.join(remaining))):
        before, after = fix['old'], fix['new']
    elif (repeated[0] == 2 and len(remaining) == 2
          and (initial := _DECIDED.fullmatch(remaining[0]))
          and (final := _REVISED.fullmatch(remaining[1]))):
        before, after = initial['choice'], final['choice']
        if final['old'] and final['old'] != before:
            return False
        if _UNRESOLVED.search(remaining[1].split('、')[0]) and '、' in remaining[1]:
            return False
    else:
        return False
    return before != after and not any(_UNRESOLVED.search(v) for v in (before, after))


_PAIR = rf'(?P<one>{_PEER})と(?P<two>{_PEER})'
_SCENE = re.compile(
    rf'(?P<writer>{_SELF})は、?(?:両親|家族|{_PAIR})'
    rf'(?:(?:に|と)(?P<topic>{_TOPIC})について(?:相談した|話した)|の話を聞いた)。')
_RECORD = re.compile(
    rf'(?:(?:二人の返事は|やり取りを)|{_PAIR}のやり取りは)?「(?P<body>[^「」『』\n]+)」'
    r'(?:と言われた|だった|と話した|と記録した|というやり取りがあった)。')
_UTTERANCE = re.compile(rf'(?P<speaker>{_PEER}|{_SELF})[：:][ 　]?(?P<words>[^：「」:。!?！？\s]{{1,60}})')
_SPEECH = re.compile(rf'(?P<speaker>{_PEER})は「[^：「」:。!?！？\s]{{1,60}}」と言った。')
_OUTCOME = re.compile(r'[^「」。、！？!?\s]{1,48}(?:した|決めた|したい|聞いた|いた|った|んだ|受けた|ました)。')


def _dialogue(sentences):
    scene = _SCENE.fullmatch(sentences[0])
    if not scene or _UNRESOLVED.search(scene['topic'] or ''):
        return False
    writer = scene['writer']
    if not sentences[-1].startswith(writer + 'は'):
        return False
    outcome = sentences[-1][len(writer) + 1:]
    if not _OUTCOME.fullmatch(outcome) or _UNRESOLVED.search(outcome):
        return False
    named = {scene['one'], scene['two']} if scene['one'] else set()
    if '両親' in scene[0] and not named:
        named = {'父', '母'}
    if len(sentences) == 3 and (record := _RECORD.fullmatch(sentences[1])):
        if record['one'] and {record['one'], record['two']} != named:
            return False
        lines = re.split('[。！？!?]', record['body'].rstrip('。！？!?'))
        matches = [_UTTERANCE.fullmatch(line.strip()) for line in lines]
    else:
        matches = [_SPEECH.fullmatch(s) for s in sentences[1:-1]]
    if not (2 <= len(matches) <= 6 and all(matches)):
        return False
    speakers = {m['speaker'] for m in matches} - {writer}
    if len(speakers) < 2 or any(re.fullmatch(_SELF, p) for p in speakers):
        return False
    return (speakers == named if named else
            all(re.fullmatch('父|母|兄|姉|弟|妹|祖父|祖母|息子|娘|夫|妻', p) for p in speakers))


def consultation_span(memo, paragraphs, action):
    from .piece_source import (_ACCOUNT_OUTSIDE, _ACCOUNT_RETRACTION, _HIGHLIGHT_START,
                               _OTHER_DECISION, _QUALIFIED_CONTEXT)
    from piece_v2_expression import _DEPENDENT_START
    from piece_v2_generation import _sentences
    from piece_v2_contract import PieceContractError

    if not isinstance(action, str) or _HIGHLIGHT_START.search(memo):
        return
    lines = [p for p in paragraphs if p[0].strip()]
    for start, line in enumerate(lines):
        if not re.match(rf'{_SELF}は', line[0].strip()) and 'の相談で「' not in line[0]:
            continue
        if '相談' not in line[0] and '話' not in line[0]:
            continue
        for stop in range(min(start + 3, len(lines)), start, -1):
            excerpt = memo[line.start():lines[stop - 1].end()]
            if len(excerpt) > 420:
                continue
            try:
                sentences = _sentences(excerpt, saved_paragraphs=True, allow_written_labels=True)
            except PieceContractError:
                continue
            if len(sentences) == 2:
                if not _stated_decision(sentences):
                    continue
            elif not 3 <= len(sentences) <= 6 or not (_revision(sentences) or _dialogue(sentences)):
                continue
            # Only the explicitly matched reversal of the same initial
            # choice may contain this marker. Other retractions still veto.
            content = excerpt
            if (len(sentences) >= 4 and excerpt.count('のをやめて、') == 1
                    and (final := _REVISED.fullmatch(sentences[3])) and final['old']):
                content = excerpt.replace('のをやめて、', '', 1)
            if _ACCOUNT_RETRACTION.search(content):
                continue
            outside = [p[0].strip() for p in lines[:start] + lines[stop:]] + [action.strip()]
            if any(_ACCOUNT_RETRACTION.search(s) or _ACCOUNT_OUTSIDE.search(s)
                   or _OTHER_DECISION.search(s) or _QUALIFIED_CONTEXT.search(s)
                   or _DEPENDENT_START.match(s) or re.search(
                       r'訂正|相談|書き直|実際|本当|判断|撤回|見直し|決め直|約束|言った|話した|発言|'
                       r'やり取り|[一二三１２３123]回目|「|」|『|』|なかった|ていない|ていません|返事|答えた|フィクション', s)
                   for s in outside):
                continue
            return line.start(), lines[stop - 1].end()
