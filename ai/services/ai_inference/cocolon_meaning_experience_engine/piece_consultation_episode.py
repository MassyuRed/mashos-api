"""Select a complete authored episode, never a superseded choice or one voice."""
import re

from .piece_interactions import _PEER, _SELF
from .setting_concern import _ASSIGNED_ROLE_NAME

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


_CHANGE = re.compile(
    rf'(?:(?P<why>[^。「」！？!?\s、]{{2,38}}(?:たかった|なった|いた)ので)、)?'
    rf'(?P<writer>{_SELF})は、?(?:(?P<participation>参加(?:する|しない|を見送る))'
    r'(?P<mode>と決めた|ことにした|と書いた)|(?P<original>最初から|初めから)'
    r'(?P<actual>参加(?:する|しない|を見送る))と決めていた|'
    r'(?P<duty>[^。、「」!！?？\s]{1,16})を(?P<answer>引き受ける|断る)(?:と決めた|ことにした)|'
    r'(?P<option>[^。、「」!！?？\s]{1,16})を選んだ)。')
_FIX = re.compile(r'(?P<next>再|もう一度)?訂正(?:[：:]|して、|。)')


# With no written subject, require a role rather than treating an
# arbitrary string before を (possibly a person's name) as a duty.
_DUTY_LABEL = (
    rf'(?:{_ASSIGNED_ROLE_NAME}|(?:進行|案内|受付|記録|会計|連絡|発表|準備|売り子|'
    r'音響|照明|審判|放送|伴奏|撮影|設営|片付け|片づけ|誘導|配布|会場整理|'
    r'書記|司会|運営|手伝い|当番|買い出し|集金|宣伝|広報)(?:係|役|の?担当)?)')
_NEXT_DUTY = re.compile(
    rf'(?:(?P<duty>{_DUTY_LABEL})を(?P<answer>引き受ける|断る)'
    r'|(?P<participation>参加(?:する|しない|を見送る)))(?:と決めた|ことにした)。')


# Keep the whole account. A new sentence need not concern the most
# recently named decision. Bind each change to its own written subject.
_FIELD = (r'集合時刻|集合時間|集合場所|開始時刻|開始時間|移動手段|交通手段|行き先|'
          r'出発時刻|出発時間|出発日|持ち物|品物|会場|場所|日時|日程|曜日|時間|'
          r'時刻|手段|曲目|演目|担当|予算|色|献立|料理|主食|飲み物|宿泊先')
_FIELD_CHOICE = re.compile(
    rf'(?:(?P<reason>[^。、「」！？!?\s]{{2,36}}ので)、)?'
    rf'(?:(?P<writer>{_SELF})は、?)?(?:(?P<event>[^。、「」！？!?\s]{{1,24}}?)の)?'
    rf'(?P<field>{_FIELD})[をは](?P<value>[^。、「」！？!?\s]{{1,24}}?)に'
    r'(?P<verb>決めた|決め直した|した)。')
_REPLACE_VALUE = re.compile(
    r'(?P<previous>[^。、「」！？!?\s]{1,24})を(?P<value>[^。、「」！？!?\s]{1,24})に(?:決め直した|した)。')
_MIXED_MARKER = re.compile(r'(?P<again>再|もう一度)?訂正(?:して、|[、：:]|(?=。))')
_FIELD_MARKER = re.compile(rf'(?P<field>{_FIELD})を(?P<again>再|もう一度)?訂正[、：:]'
                           r'(?:(?P<reason>[^。、「」！？!?\s]{2,36}ので)、)?'
                           r'(?P<value>[^。、「」！？!?\s]{1,24}?)に(?:決めた|した)。')
# Do not assume that two spellings of the same dimension are independent.
_OVERLAP = (frozenset(('集合時刻','集合時間','開始時刻','開始時間','出発時刻','出発時間','時刻','時間','日時')),
            frozenset(('会場','集合場所','場所')), frozenset(('交通手段','移動手段','手段')),
            frozenset(('日程','日時','曜日','出発日')))


# An author can undo a correction without revoking the underlying event.
# Ignore no other retraction. The complete line is always kept in the Piece.
_UNDO = re.compile(
    rf'(?:(?P<field>{_FIELD})の|(?P<last>この|今の|直前の|最後の|さっきの))?'
    r'訂正を(?:取り消した|取り消しました|取り消す|撤回した|撤回する|撤回します|撤回しました)。')


# Short two-field corrections do not have a longer episode to establish
# the topic. Only accept non-identifying schedule values of the right kind.
def _schedule_value(event, field, value):
    from piece_v2_generation import _DIARY_ACTIVITY_TOPIC
    meal = not event or re.fullmatch(r'(?:朝食|昼食|夕食|食事|同窓|歓迎|送別|懇親)会', event)
    if not meal and not re.fullmatch(
            rf'{_DIARY_ACTIVITY_TOPIC}|遠足|花見|(?:演奏|発表|朗読|読書|上映)会', event):
        return False
    # Generic meal categories can be matched by field. Keep named venues,
    # personal dietary details and other free text out of this reading.
    if meal:
        if field == '飲み物':
            return bool(re.fullmatch(r'水|お茶|紅茶|緑茶|麦茶|コーヒー|ジュース', value))
        if field in ('料理', '献立'):
            return bool(re.fullmatch(r'和食|洋食|中華(?:料理)?', value))
        if field in ('会場', '集合場所', '場所') and re.fullmatch(
                r'(?:和食|洋食|中華料理)店|食堂|レストラン|喫茶店|カフェ', value):
            return True
    if field == '曜日':
        return bool(re.fullmatch(r'[月火水木金土日]曜(?:日)?', value))
    if field in ('会場', '集合場所', '場所'):
        return bool(re.fullmatch(
            r'(?:駅の)?[東西南北]口|駅前|[正裏校東西南北]門|改札前|公園|広場|体育館|講堂|図書館|[大小]?ホール',
            value))
    return bool(re.fullmatch(r'(?:集合|開始|出発)?(?:時刻|時間)', field)
                and re.fullmatch(r'午前|午後|正午|(?:午前|午後)?(?:[0-9０-９]{1,2}|[一二三四五六七八九十]{1,3})時'
                                 r'(?:半|[0-9０-９一二三四五六七八九十]{1,3}分)?', value))


def _parallel_choices(sentences, *, whole_record=False):
    short = len(sentences) < 4
    if (short and not whole_record) or not 2 <= len(sentences) <= 10 or len(''.join(sentences)) > 420:
        return False
    first = _START.fullmatch(sentences[0])
    if first and (short or first['count'] or _UNRESOLVED.search(first['topic'])):
        return False
    writer = first['writer'] if first else None
    event = first['topic'] if first else None
    # Count updates separately. A switch of field does not close its history.
    choices = {}
    seen_values = {}
    amendments = []
    undone = False
    pending = None
    after_gap = False
    for line in sentences[int(bool(first)):]:
        if choices and not pending and _separate_event(line):
            if short or after_gap or undone:
                return False
            after_gap = True
            continue
        if undo := _UNDO.fullmatch(line):
            if first or pending or not amendments or undone or after_gap:
                return False
            target = undo['field']
            if target is None:
                if not undo['last'] and len(amendments) != 1:
                    return False
                target = amendments[-1]
            if target not in amendments or len(choices[target]) < 2:
                return False
            choices[target].pop()
            undone = True
            continue
        marker = _MIXED_MARKER.match(line)
        if marker:
            if pending or not choices:
                return False
            pending = marker
            line = line[marker.end():]
            if line == '。':
                continue
        own = None
        if first:
            item = _CHANGE.fullmatch(line)
            own = item['writer'] if item else None
            if not item and choices:
                item = _NEXT_DUTY.fullmatch(line)
            if (not item or not (item['duty'] or item['participation'])
                    or item.groupdict().get('mode') == 'と書いた'):
                return False
            field = item['duty'] or '参加'
            value = item['answer'] or (item['participation'] == '参加する')
            if _UNRESOLVED.search(field) or re.search(
                    r'相談|訂正|[はが].*と(?:言|書)', item.groupdict().get('why') or ''):
                return False
            changed = bool(pending)
        elif pending and (item := _REPLACE_VALUE.fullmatch(line)) and not _FIELD_CHOICE.fullmatch(line):
            # 「訂正、九時を十時にした」 identifies an item by its
            # currently selected value. Do not infer one from proximity.
            old, value = item['previous'], item['value']
            matches = seen_values.get(old, set())
            if len(matches) != 1 or re.fullmatch(_FIELD, old):
                return False
            field, = matches
            if choices[field][-1] != old:
                return False
            changed = True
        elif item := _FIELD_MARKER.fullmatch(line):
            if pending or not choices:
                return False
            field, value = item['field'], item['value']
            pending, changed = item, True
        else:
            item = _FIELD_CHOICE.fullmatch(line)
            if not item or (not choices and not (item['writer'] and (item['event'] or whole_record))):
                return False
            if not choices:
                writer, event = item['writer'], item['event'] or ''
            field, value = item['field'], item['value']
            own = item['writer']
            if (item['event'] and item['event'] != event) or _UNRESOLVED.search(event):
                return False
            changed = bool(pending) or item['verb'] == '決め直した'
        if short and (item.groupdict().get('reason') or not _schedule_value(event, field, value)):
            return False
        if not first and (_UNRESOLVED.search(value) or re.search(
                r'相談|訂正|[はが].*と(?:言|書)', item.groupdict().get('reason') or '')):
            return False
        # After an unrelated event require an explicit author or a
        # correction naming the field, never an implicit previous value.
        if after_gap and not (own or _FIELD_MARKER.fullmatch(line)
                              or first and pending and field in choices and item['duty']):
            return False
        after_gap = False
        if own and own != writer:
            return False
        # With no explicit subject for the new decision, a reported
        # statement from another speaker can break narrator continuity.
        if not first and not own and re.search(
                rf'{_PEER}[はが](?:言った|話した|書いた|決めた)', item.groupdict().get('reason') or ''):
            return False
        if field not in choices and not first and any(
                field in group and not group.isdisjoint(choices) for group in _OVERLAP):
            return False
        earlier = choices.setdefault(field, [])
        if (changed != bool(earlier) or (pending and pending['again'] and len(earlier) < 2)
                or earlier and earlier[-1] == value):
            return False
        if changed:
            amendments.append(field)
        earlier.append(value)
        seen_values.setdefault(value, set()).add(field)
        pending = None
    counts = sorted(map(len, choices.values()))
    if pending is not None or after_gap:
        return False
    if short:
        return counts in ([2], [1, 2]) and len(amendments) == 1 and not undone
    if not first and 2 <= len(counts) <= 3 and amendments:
        # All initial values and every change must have an explicit key.
        # The narrative limit still applies to the complete sequence.
        return True
    return counts in ([1, 3], [1, 4], [1, 1, 3], [1, 1, 4], [2, 2], [2, 3], [3, 3])


def split_decision(memo, action):
    """Recognise a complete two-field history, never an extracted fragment.

    A missing event title is safe only when both fields are kept in full.
    Each change must refer to its own current value or field. Return None
    outside the supported forms, False for an unresolved continuation.
    """
    # A completed conversation with an unrelated later action remains a
    # complete memo. A conversation can cross the field boundary after
    # the introduction, an attributed turn or the writer's withdrawal.
    last = memo.removesuffix('。').rsplit('。', 1)[-1]
    turns = memo.count('「') == 2 and '「' not in action and '「' in last
    scene = _SCENE.match(memo)
    writer_turn = scene and (_WRITER_TURN.search(memo) or _WRITER_TURN.search(action))
    dialogue = scene and ('「' in memo and '「' in action or turns and memo.count('。') == 3
                          or writer_turn and (scene.end() == len(memo) or '「' in last
                                              or _TAKE_BACK.search(last + '。')))
    transfer = turns and memo.count('。') == 2 and _RECIPIENT_TOPIC.match(memo)
    if not (dialogue or transfer or (('訂正' in action or '決め直した' in action) and _FIELD_CHOICE.match(memo))):
        return None
    from .piece_source import _ACCOUNT_RETRACTION, _QUALIFIED_CONTEXT
    text = memo + action
    if (len(text) > 420 or not memo.endswith('。') or not action.endswith('。')
            or re.search(r'[\r\n\u2028\u2029]', text)
            or _QUALIFIED_CONTEXT.search(text)):
        return False
    lines = [item + '。' for item in text[:-1].split('。')]
    if dialogue and writer_turn:
        return _writer_conversation(lines, scene)
    if _ACCOUNT_RETRACTION.search(text):
        return False
    if transfer:
        return _recipient_dialogue(lines)
    if dialogue:
        return len(lines) == 4 and _two_named_turns(lines[1:3], scene) and _dialogue(lines)
    return _parallel_choices(lines, whole_record=True)


def corrected_sequence(sentences):
    """A written correction must not be shortened to the first or last verdict."""
    if _parallel_choices(sentences):
        return True
    if not 4 <= len(sentences) <= 8:
        return False
    first = _START.fullmatch(sentences[0])
    if not first or first['count'] or _UNRESOLVED.search(first['topic']):
        return False
    rest = ''.join(sentences[1:])
    if len(rest) > 420:
        return False
    pattern = re.compile(
        rf"(?:{re.escape(first['writer'])}は)?{re.escape(first['peer'])}に"
        rf"{re.escape(first['topic'])}(?:について|の件で|のことで){_AGAIN}相談(?:した|しました)。")
    history = []
    while rest:
        if history:
            if len(history) == 1 and (repeat := pattern.match(rest)):
                rest = rest[repeat.end():]
            fix = _FIX.match(rest)
            if not fix or (len(history) == 1 and fix['next']):
                return False
            rest = rest[fix.end():]
        change = _CHANGE.match(rest)
        if (not change or change['writer'] != first['writer']
                or _UNRESOLVED.search(change['option'] or change['duty'] or '')
                or re.search(r'訂正|相談|間違|撤回|他人|[はが].*と(?:言|書)', change['why'] or '')):
            return False
        if history and (bool(change['option']) != bool(history[0]['option'])
                        or change['duty'] != history[0]['duty']):
            return False
        history.append(change)
        rest = rest[change.end():]
    if not 3 <= len(history) <= 4:
        return False
    if any(x['mode'] == 'と書いた' or x['original'] for x in history):
        if not history[-1]['original'] or not all(x['mode'] == 'と書いた' for x in history[:-1]):
            return False
    choices = [x['option'] or x['answer'] or (x['participation'] or x['actual']) == '参加する'
               for x in history]
    return all(a != b for a, b in zip(choices, choices[1:]))


_PAIR = rf'(?P<one>{_PEER})と(?P<two>{_PEER})'
_SCENE = re.compile(
    rf'(?P<writer>{_SELF})は、?(?:両親|家族|{_PAIR}|(?P<solo>{_PEER}))'
    rf'(?:(?:に|と)(?P<topic>{_TOPIC})について(?:相談した|話した)|の話を聞いた)。')
_RECORD = re.compile(
    rf'(?:(?:二人の返事は|やり取りを)|{_PAIR}のやり取りは)?「(?P<body>[^「」『』\n]+(?:」「[^「」『』\n]+){{0,3}})」'
    r'(?:と言われた|だった|と話した|と記録した|というやり取りがあった)。')
_UTTERANCE = re.compile(rf'(?P<speaker>{_PEER}|{_SELF})[：:][ 　]?(?P<words>[^：「」:。!?！？\s]{{1,60}})')
_SPEECH = re.compile(rf'(?P<speaker>{_PEER})は「[^：「」:。!?！？\s]{{1,60}}」と言った。')
_OUTCOME = re.compile(r'[^「」。、！？!?\s]{1,48}(?:した|決めた|したい|聞いた|いた|った|んだ|借りた|受けた|ました)。')


_SEPARATE = re.compile(rf'(?:(?P<topic>{_TOPIC})の相談で、)?(?P<speaker>{_PEER})「[^「」：:。!?！？\s]{{1,60}}」。')
_FAMILY = re.compile('父|母|兄|姉|弟|妹|祖父|祖母|息子|娘|夫|妻')
_UNNAMED = re.compile(r'[^：「」:。!?！？\s]{1,60}')


def _repeated_speech(sentences):
    # No inference from the alternation of speakers. Require the literal
    # repetitions and an independent, explicitly first-person outcome.
    if not 3 <= len(sentences) <= 5:
        return False
    writer = re.match(rf'{_SELF}は', sentences[-1])
    if not writer or not _OUTCOME.fullmatch(sentences[-1][writer.end():]):
        return False
    if _UNRESOLVED.search(sentences[-1][writer.end():]):
        return False
    speech = sentences[:-1]
    if _SPEECH.fullmatch(speech[0]):
        return len(set(speech)) == 1
    turns = [_SEPARATE.fullmatch(line) for line in speech]
    if not (all(turns) and turns[0]['topic']) or any(t['topic'] for t in turns[1:]):
        return False
    words = [t[0][t.start('speaker'):] for t in turns]
    return len(set(words)) < len(words) and not _UNRESOLVED.search(turns[0]['topic'])


_WORDS = r'「([^「」『』：:。\s]{1,60})」'
_POSTPOSED = re.compile(rf'{_WORDS}と(?:(?:言った|話した|答えた)のは({_PEER})(?:だ|だった)|'
                        rf'({_PEER})が(?:言った|話した|答えた))。')
_QUOTED_LIST = re.compile(rf'(?:{_WORDS}){{2,4}}。')
_NAMED_ORDER = re.compile(rf'発言者は順に(?P<names>{_PEER}(?:、{_PEER}){{1,3}})だった。')
_THREE = (
    re.compile(rf'最初と最後の発言は({_PEER})、二つ目は({_PEER})だった。'),
    re.compile(rf'最初と最後は({_PEER})の発言で、二つ目は({_PEER})の発言だった。'),
)
_ORDER = (
    rf'最初の発言は({_PEER})、二つ目の発言は({_PEER})だった。',
    rf'最初の発言は({_PEER})、二つ目は({_PEER})だった。',
    rf'最初の発言は({_PEER})で、次の発言は({_PEER})だった。',
    rf'一つ目は({_PEER})の発言で、二つ目は({_PEER})の発言だった。',
    rf'前者は({_PEER})、後者は({_PEER})の(?:言葉|発言)だった。',
    rf'最初に言ったのは({_PEER})で、次に言ったのは({_PEER})だった。',
)
_ORDER = tuple(re.compile(pattern) for pattern in _ORDER)
_TOPIC_LEAD = re.compile(rf'(?P<topic>{_TOPIC})の相談で、?')
_CHOICE_END = re.compile(rf'(?:[^。、「」！？!?\s]{{2,38}}ので、)?({_SELF})は')
_RETURN = re.compile(
    rf'(?:(?P<before>{_PEER})は{_WORDS}と|{_WORDS}と(?P<after>{_PEER})が)言い、'
    rf'{_WORDS}と言い(?:換え|直し)(?:た後)?、(?:また|最後に|再び|もう一度)?{_WORDS}と言った。')
_INTERRUPTED = re.compile(
    rf'(?P<owner>{_PEER})[はが]{_WORDS}と言い、{_WORDS}と言い(?:換え|直し)、'
    rf'({_PEER})[はも]{_WORDS}と言った(?:後|あと)、(?P=owner)[はが](?:また|もう一度|再び)?{_WORDS}と言った。')
_RESTATEMENT = re.compile(
    rf'({_PEER})[はが]{_WORDS}と言い、{_WORDS}と言い(?:換え|直し)た。')
_TURN = re.compile(
    rf'(?:次に|最後に|その後|また)?(?:({_PEER})[はも])?(?:また|もう一度|再び)?'
    rf'{_WORDS}と(言った|言い換えた|言い直した)。')


def _speaker_order(count, credit):
    """Keep positions even when two people say the same words or swap places."""
    if listing := _NAMED_ORDER.fullmatch(credit):
        names = tuple(listing['names'].split('、'))
        if len(names) == count:
            return names
    elif count in (2, 3):
        for pattern in (_ORDER if count == 2 else _THREE):
            if order := pattern.fullmatch(credit):
                a, b = order.groups()
                return (a, b) if count == 2 else (a, b, a)


def _group_speakers(quotation, credit):
    if _QUOTED_LIST.fullmatch(quotation):
        return set(_speaker_order(quotation.count('「'), credit) or ())


_CREDIT_FIX = re.compile(r'(?P<again>再)?訂正[。、：:]')
_POSITION = re.compile(rf'(最初|一つ目|二つ目|三つ目|四つ目)の発言は'
                       rf'(?:({_PEER})(?:では|じゃ)なく、?)?({_PEER})だった。')
_INDEX = {'最初': 0, '一つ目': 0, '二つ目': 1, '三つ目': 2, '四つ目': 3}


def _changed_speakers(lines, expected):
    """Validate a credit amendment, never silently reassign a neighbouring line."""
    if len(lines) < 2:
        return False
    cut = next((i for i, line in enumerate(lines) if _CREDIT_FIX.match(line)), None)
    if not cut:
        return False
    prior = lines[:cut]
    single = None
    if len(prior) == 1 and (quoted := re.fullmatch(r'「([^「」]+)」。', prior[0])):
        turns = [_UTTERANCE.fullmatch(line) for line in quoted[1].split('。')]
        if not 2 <= len(turns) <= 4 or not all(turns):
            return False
        old = tuple(turn['speaker'] for turn in turns)
    elif len(prior) == 2 and _QUOTED_LIST.fullmatch(prior[0]):
        old = _speaker_order(prior[0].count('「'), prior[1])
        if not old:
            return False
    else:
        turns = [_POSTPOSED.fullmatch(line) for line in prior]
        if not turns or not all(turns):
            return False
        if len(turns) == 1:
            single = turns[0][1]
        old = tuple(t[2] or t[3] for t in turns)
    if expected and not set(old) <= expected:
        return False
    # Evaluate each amendment against the most recent explicit credit.
    # A position is required when the same quote occurs more than once.
    changed = set()
    changes = 0
    while cut < len(lines):
        if undo := _UNDO.fullmatch(lines[cut]):
            # There is no later statement to reconcile. This is a literal
            # withdrawal of a credit correction, never of the quotation.
            return (cut == len(lines) - 1 and not undo['field'] and changes > 0
                    and (changes == 1 or bool(undo['last'])))
        marker = _CREDIT_FIX.match(lines[cut])
        if not marker or (not changed and marker['again']):
            return False
        update = lines[cut][marker.end():]
        cut += 1
        if not update and marker[0].endswith('。') and cut < len(lines):
            update = lines[cut]
            cut += 1
        if revised := _POSTPOSED.fullmatch(update):
            if revised[1] != single:
                return False
            new = (revised[2] or revised[3],)
        elif position := _POSITION.fullmatch(update):
            index = _INDEX[position[1]]
            if (index >= len(old) or (position[2] and old[index] != position[2])
                    or (marker['again'] and index not in changed)):
                return False
            new = old[:index] + (position[3],) + old[index + 1:]
        else:
            new = _speaker_order(len(old), update)
        if not new or old == new or (expected and not set(new) <= expected):
            return False
        changed.update(i for i, pair in enumerate(zip(old, new)) if pair[0] != pair[1])
        old = new
        changes += 1
    return bool(changed)


def _dialogue_parts(sentences, scene):
    # The writer may have added the correction after recording a choice.
    # Locate the outcome for validation only. Never reorder the source.
    outcomes = [i for i in range(int(bool(scene)), len(sentences))
                if _CHOICE_END.match(sentences[i])]
    if len(outcomes) != 1:
        return [], '', False
    index, = outcomes
    if (index + 1 < len(sentences) and not _CREDIT_FIX.match(sentences[index + 1])
            and not _UNDO.fullmatch(sentences[index + 1])):
        return [], '', False
    return (sentences[int(bool(scene)):index] + sentences[index + 1:],
            sentences[index], index != len(sentences) - 1)


def _named_turns(lines):
    if len(lines) != 2:
        return False
    said = {}
    for line in lines:
        if turn := _BEFORE_WORDS.fullmatch(line):
            who, words, verb = turn.groups()
        elif turn := _AFTER_WORDS.fullmatch(line):
            words, who, verb = turn.groups()
        elif echo := re.fullmatch(rf'({_PEER})も{_WORDS}と言った。', line):
            who, words = echo.groups()
            if words not in said.values():
                return False
            verb = '言った'
        else:
            return False
        if verb in ('言い換えた', '言い直した'):
            return False
        said[who] = words
    return said if len(said) == 2 else False


def _two_named_turns(lines, scene):
    """Both speakers must occur in the introduction and in their own turns."""
    return bool(scene and scene['one'] and (said := _named_turns(lines))
                and set(said) == {scene['one'], scene['two']})


_RECIPIENT_TOPIC = re.compile(
    r'(?:資料|書類|報告書|申請書|原稿|見積書|企画書|レポート)の(?:提出先|送り先|渡し先)(?:について|の相談で)、')


def _recipient_dialogue(lines):
    """Keep the proposed recipients distinct from the writer's actual choice."""
    if len(lines) != 3 or not (topic := _RECIPIENT_TOPIC.match(lines[0])):
        return False
    said = _named_turns([lines[0][topic.end():], lines[1]])
    return bool(said and all(re.fullmatch(rf'{_PEER}に(?:渡す|送る|提出する)', words)
                             for words in said.values())
                and re.fullmatch(rf'{_SELF}は{_PEER}に(?:渡した|送った|提出した|渡しました|送りました|提出しました)。', lines[2]))


def _attributed_dialogue(sentences, scene):
    # An attribution is usable only together with the actual quoted clause
    # and the separate outcome. Never swap names to match the introduction.
    if not 2 <= len(sentences) <= 6:
        return False
    lines, decision, trailing = _dialogue_parts(sentences, scene)
    end = _CHOICE_END.match(decision)
    if end and re.search(r'相談|訂正|[はが].*と(?:言|書)', end[0]):
        return False
    if not end or scene and (end[1] != scene['writer'] or _UNRESOLVED.search(scene['topic'] or '')):
        return False
    outcome = decision[end.end():]
    if not (_OUTCOME.fullmatch(outcome) or re.fullmatch(r'[^。、「」\s]{1,32}を植えた。', outcome)):
        return False
    if _UNRESOLVED.search(outcome):
        return False
    if not lines:
        return False
    if not scene and (lead := _TOPIC_LEAD.match(lines[0])):
        if _UNRESOLVED.search(lead['topic']):
            return False
        lines[0] = lines[0][lead.end():]
    if scene:
        expected = {s for s in (scene['one'], scene['two'], scene['solo']) if s}
        if not expected and '両親' in scene[0]:
            expected = {'父', '母'}
        if not expected:
            return False
    else:
        expected = None
    if trailing or any(_CREDIT_FIX.match(line) for line in lines):
        return _changed_speakers(lines, expected)
    if len(lines) == 1 and (utterance := _RETURN.fullmatch(lines[0])):
        before, leading, trailing, after, middle, last = utterance.groups()
        who, first = before or after, leading or trailing
        return first == last != middle and (not expected or expected == {who})
    if len(lines) == 1 and (interrupted := _INTERRUPTED.fullmatch(lines[0])):
        owner, first, second, other, echoed, last = interrupted.groups()
        return (owner != other and first == last != second and echoed in (first, second)
                and (not expected or expected == {owner, other}))
    if len(lines) == 2 and (names := _group_speakers(*lines)):
        return len(names) >= 2 and (not expected or expected == names)
    if _two_named_turns(lines, scene):
        return True
    if not 2 <= len(lines) <= 4:
        return False
    attributed = [_POSTPOSED.fullmatch(line) for line in lines]
    if all(attributed):
        names = {m[2] or m[3] for m in attributed}
        return len(names) >= 2 and (not expected or expected == names)
    # Only the sole named speaker can be omitted in a follow-up line.
    # Retain the literal middle statement, even if it sounds synonymous.
    if len(lines) < 3:
        return False
    by_speaker = {}
    for line in lines:
        if not by_speaker and (pair := _RESTATEMENT.fullmatch(line)):
            who, initial, revised = pair.groups()
            by_speaker[who] = [(initial, '言った'), (revised, '言い換えた')]
            continue
        if turn := _TURN.fullmatch(line):
            who, words, verb = turn.groups()
            if not who:
                if not expected or len(expected) != 1 or not by_speaker:
                    return False
                who, = expected
            prefix = line[:line.index('「')]
            if re.search('また|もう一度|再び', prefix) and who not in by_speaker:
                return False
            if 'も' in prefix.replace('もう一度', '') and not by_speaker:
                return False
        elif post := _POSTPOSED.fullmatch(line):
            who, words, verb = post[2] or post[3], post[1], '言った'
        else:
            return False
        by_speaker.setdefault(who, []).append((words, verb))
    if expected and expected != set(by_speaker):
        return False
    # Validate *all* speakers, including anybody interrupting a restatement.
    # A second person's identical words are never part of the first chain.
    primary = [turns for turns in by_speaker.values() if len(turns) > 1]
    if len(primary) != 1:
        return False
    remarks, = primary
    if remarks[0][1] != '言った' or remarks[1][1] == '言った':
        return False
    if any(a[0] == b[0] for a, b in zip(remarks, remarks[1:])):
        return False
    others = [turns[0] for turns in by_speaker.values() if turns is not remarks]
    if any(verb != '言った' for _, verb in others):
        return False
    if len(remarks) == 3 and remarks[0] == remarks[-1]:
        return True
    return (len(others) == 1 and all(verb != '言った' for _, verb in remarks[1:])
            and any(others[0][0] == words for words, _ in remarks))


# Use only the labels the writer explicitly introduced. A shared role
# on its own cannot resolve an unlabeled turn. The labels are not names
# to substitute into the output. Keep the exact, complete original.
_ALIAS = r'[A-Za-zＡ-Ｚａ-ｚ一-龥々ァ-ヺー]{1,12}さん'
_LABEL_ROLE = r'(?:友人|同僚|上司|部下|先輩|後輩|先生)'
_LABELED_SCENE = re.compile(
    rf'(?P<writer>{_SELF})は、?(?P<role>{_LABEL_ROLE})の(?P<a>{_ALIAS})と'
    rf'(?P=role)の(?P<b>{_ALIAS})(?:と(?P=role)の(?P<c>{_ALIAS}))?[にと](?P<topic>{_TOPIC})について(?:話した|相談した)。')
_LABELED_TURN = re.compile(
    rf'(?:(?P<role>{_PEER})の)?(?P<who>{_ALIAS})[はも]{_WORDS}と(?:言った|話した)。')


_PARALLEL_QUOTES = re.compile(
    rf'(?P<topic>{_TOPIC})の相談で、?(?P<role>{_LABEL_ROLE})の(?P<a>{_ALIAS})'
    rf'{_WORDS}(?P=role)の(?P<b>{_ALIAS}){_WORDS}(?:(?P=role)の(?P<c>{_ALIAS}){_WORDS})?。')


def paired_speakers(text):
    """Allow two or three distinguishable people of the same role in a complete scene only."""
    import unicodedata
    if 'さん' not in text or '\n' in text or '\r' in text or not text.endswith('。'):
        return None
    sentences = [s + '。' for s in text[:-1].split('。')]
    if len(sentences) == 2:
        scene = _PARALLEL_QUOTES.fullmatch(sentences[0])
    elif 4 <= len(sentences) <= 6:
        scene = _LABELED_SCENE.fullmatch(sentences[0])
    else:
        return None
    if not scene or _UNRESOLVED.search(scene['topic']):
        return None
    names = tuple(name for name in scene.group('a', 'b', 'c') if name)
    stems = {unicodedata.normalize('NFKC', name[:-2]).casefold() for name in names}
    if len(stems) != len(names) or text.count('さん') != len(names) + len(sentences) - 2:
        return None
    # The name may reappear without さん, including in a quotation or
    # outcome. Do not guess whether a bare word refers to the same person.
    labels = '|'.join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    remainder = unicodedata.normalize('NFKC', re.sub(labels, ' ', text)).casefold()
    if any(stem in remainder for stem in stems):
        return None
    spoken = set()
    for line in sentences[1:-1]:
        turn = _LABELED_TURN.fullmatch(line)
        if not turn or turn['role'] is not None:
            return None
        spoken.add(turn['who'])
    end = _CHOICE_END.match(sentences[-1])
    if not end or (len(sentences) > 2 and (spoken != set(names) or end[1] != scene['writer'])):
        return None
    action = sentences[-1][end.end():]
    if not _OUTCOME.fullmatch(action) or _UNRESOLVED.search(action):
        return None
    return scene['role'], names


_TRIO = re.compile(
    rf'(?P<writer>{_SELF})は、?{_PAIR}と(?P<three>{_PEER})[にと]'
    rf'(?P<topic>{_TOPIC})について(?:相談した|話した)。')
_SAID = r'(言った|話した|答えた|聞いた|言い直した|言い換えた)'
_BEFORE_WORDS = re.compile(rf'({_PEER})[はが]{_WORDS}と{_SAID}。')
_AFTER_WORDS = re.compile(rf'{_WORDS}と({_PEER})が{_SAID}。')
_WRITER_TURN = re.compile(rf'{_SELF}[はがも]「|」と{_SELF}が')
_SPOKEN_BEFORE = re.compile(rf'({_SELF}|{_PEER})([はがも]){_WORDS}と{_SAID}。')
_SPOKEN_AFTER = re.compile(rf'{_WORDS}と({_SELF}|{_PEER})が{_SAID}。')
_TAKE_BACK = re.compile(
    rf'({_SELF})は(?:(言い直し|言い換え)|{_WORDS}と(言い直し|言い換え)たの)を(?:取り消した|撤回した)。')
_WRITER_CHOICE = re.compile(rf'({_SELF})は({_CHOICE})(?:を選んだ|を選ばなかった|に決めた|にした)。')


def _after_time(line):
    marker = _LATER_REPLY.match(line)
    return line[marker.end():] if marker else line


def _writer_conversation(lines, scene):
    """Keep each speaker's own words separate from the writer's actual choice."""
    from .piece_source import _ACCOUNT_RETRACTION
    # A third peer can otherwise be swallowed by the topic in _SCENE.
    if (not 4 <= len(lines) <= 6 or _TRIO.fullmatch(lines[0])
            or not scene['topic'] or _UNRESOLVED.search(scene['topic'])
            or _OTHER_ACCOUNT.search(''.join(lines))):
        return False
    writer = scene['writer']
    peers = [scene['solo']] if scene['solo'] else [scene['one'], scene['two']]
    if not all(peers) or len(set(peers)) != len(peers):
        return False
    outcome = _WRITER_CHOICE.fullmatch(_after_time(lines[-1]))
    if (not outcome or outcome[1] != writer or _UNRESOLVED.search(outcome[2])
            or re.search('ことにした|つもり|ふり|代わり|はず|もし', lines[-1])
            or _ACCOUNT_RETRACTION.search(lines[0] + lines[-1])):
        return False
    spoken = {}
    revision = None
    for original in lines[1:-1]:
        line = _after_time(original)
        if undo := _TAKE_BACK.fullmatch(line):
            # Only a withdrawal of the author's own specific rewording.
            # It neither cancels the entire account nor implies a choice.
            if (not revision or undo[1] != writer or (undo[2] or undo[4]) != revision[0]
                    or undo[3] and undo[3] != spoken[writer]):
                return False
            spoken[writer] = revision[1]
            revision = None
            continue
        if _ACCOUNT_RETRACTION.search(line):
            return False
        if turn := _SPOKEN_BEFORE.fullmatch(line):
            who, particle, words, verb = turn.groups()
            if particle == 'も' and (who in spoken or words not in spoken.values()):
                return False
        elif turn := _SPOKEN_AFTER.fullmatch(line):
            words, who, verb = turn.groups()
        else:
            return False
        if verb in ('言い直した', '言い換えた'):
            if who not in spoken or spoken[who] == words:
                return False
            if who == writer:
                revision = (verb[:-1], spoken[who])
        elif who == writer:
            revision = None
        spoken[who] = words
    return set(spoken) == {writer, *peers}


# Unattributed lines and strings of direct quotes stay in the account,
# but never supply a known person's words, even at the start or end.
_UNCREDITED = re.compile(
    rf'{_WORDS}(?:と(?:いう声[もが]あった|(?:いう)?声がした|返事があった|聞こえた))?。')
_IMPLICIT_TURN = re.compile(rf'{_WORDS}と(?:言った|答えた)。')
_RESCHEDULE = re.compile(
    rf'(?:(?P<writer>{_SELF})は、?)?(?P<field>{_FIELD})を'
    r'(?:(?P<old>[^。、「」！？!?\s]{1,24}?)から)?(?P<value>[^。、「」！？!?\s]{1,24}?)に'
    r'(?P<verb>決めた|した|決め直した|変えた|変更した|戻した)。')


def _writer_update(line, writer, choices, *, continued=False):
    """Resolve each update against the named target, never the most recent line."""
    if item := _RESCHEDULE.fullmatch(line):
        key, value = ('field', item['field']), item['value']
        previous = choices.get(key, ())
        if not previous and any(item['field'] in group and ('field', peer) in choices
                                for group in _OVERLAP for peer in group):
            return False
        if ((item['writer'] != writer and not (continued and previous and not item['writer']))
                or _UNRESOLVED.search(value) or 'から' in value
                or bool(previous) != (item['verb'] not in ('決めた', 'した'))
                or item['old'] and (not previous or item['old'] != previous[-1])
                or item['verb'] == '戻した' and value not in previous):
            return False
    elif item := _CHANGE.fullmatch(line) or (continued and _NEXT_DUTY.fullmatch(line)):
        if ((item.re is _CHANGE and (item['writer'] != writer or item['why'] or item['mode'] == 'と書いた'))
                or not (item['participation'] or item['duty'])):
            return False
        if _UNRESOLVED.search(item['duty'] or ''):
            return False
        key = ('duty', item['duty']) if item['duty'] else ('participation', None)
        value = item['answer'] or (item['participation'] == '参加する')
    else:
        return False
    history = choices.setdefault(key, [])
    if history and history[-1] == value:
        return False
    history.append(value)
    return True


def _separate_event(line):
    from .piece_interactions import _INTERRUPTION, _OTHER_ACTOR
    from .piece_source import _OTHER_DECISION, _QUALIFIED_CONTEXT
    return bool(_INTERRUPTION.fullmatch(line)
                and not _OTHER_ACTOR.search(line) and not _OTHER_DECISION.search(line)
                and not _DIALOGUE_UPDATE.search(line) and not _QUALIFIED_CONTEXT.search(line)
                and not re.search(r'は|が(?!鳴った|届いた|止んだ|降った|沸いた)|ので|から|ため|代わり|訂正', line))


def _interrupted_choices(sentences):
    """Retain intervening events as events, never as reasons for a change."""
    if not 4 <= len(sentences) <= 6:
        return False
    choices = {}
    if scene := _START.fullmatch(sentences[0]):
        if scene['count'] or _UNRESOLVED.search(scene['topic']):
            return False
        writer = scene['writer']
    else:
        first = _FIELD_CHOICE.fullmatch(sentences[0])
        if (not first or not first['writer'] or not first['event'] or first['reason']
                or first['verb'] == '決め直した' or _UNRESOLVED.search(first['event'])
                or _UNRESOLVED.search(first['value']) or 'から' in first['value']):
            return False
        choices[('field', first['field'])] = [first['value']]
        writer = first['writer']
    gaps, continued = 0, bool(choices)
    for index, line in enumerate(sentences[1:], 1):
        if _writer_update(line, writer, choices, continued=continued):
            continued = True
            continue
        if not choices or index == len(sentences) - 1 or not _separate_event(line):
            return False
        gaps += 1
        continued = False
    return (1 <= gaps <= 2 and sum(map(len, choices.values())) >= 3
            and any(len(history) >= 2 for history in choices.values()))


def _alternating_dialogue(sentences, scene):
    """Keep all named turns and the writer's decisions, in their actual order."""
    if not 4 <= len(sentences) <= 6:
        return False
    if scene:
        peers = [scene['one'], scene['two']]
        if scene.re is _TRIO:
            peers.append(scene['three'])
        elif scene[0].startswith((scene['writer'] + 'は両親', scene['writer'] + 'は、両親')):
            peers = ['父', '母']
        if not all(peers) or len(set(peers)) != len(peers):
            return False
        writer, topic, lines = scene['writer'], scene['topic'], sentences[1:]
    elif lead := _TOPIC_LEAD.match(sentences[0]):
        # The first explicit decision can precede a series of unmarked
        # changes. Never look inside quoted words for the narrator.
        author = next((m[1] for line in sentences[1:] if (m := _CHOICE_END.match(line))), None)
        if not author:
            return False
        peers, writer, topic = [], author, lead['topic']
        lines = [sentences[0][lead.end():], *sentences[1:]]
    else:
        return False
    if not topic or _UNRESOLVED.search(topic):
        return False

    speakers, changes, choices = {}, set(), {}
    uncredited = False
    needs_next_speaker = False
    continued = False
    for line in lines[:-1]:
        # A named or anonymous turn breaks the writer's own sequence.
        if speakers and _writer_update(line, writer, choices, continued=continued):
            continued = True
            continue
        continued = False
        if turn := _BEFORE_WORDS.fullmatch(line):
            who, words, verb = turn.groups()
        elif turn := _AFTER_WORDS.fullmatch(line):
            words, who, verb = turn.groups()
        elif _UNCREDITED.fullmatch(line) or _QUOTED_LIST.fullmatch(line):
            uncredited = True
            continue
        elif peers and speakers and not uncredited and _IMPLICIT_TURN.fullmatch(line):
            # 「...」と言った without a subject is supported only between
            # independently named turns, not as a trailing attribution.
            uncredited = needs_next_speaker = True
            continue
        else:
            return False
        # A change belongs to the previous words of this speaker alone.
        if verb in ('言い換えた', '言い直した'):
            if uncredited or who not in speakers or speakers[who] == words:
                return False
            changes.add(who)
        speakers[who] = words
        needs_next_speaker = False
    if not 2 <= len(speakers) <= 3 or peers and set(peers) != set(speakers):
        return False
    if needs_next_speaker:
        return False
    if choices:
        return (_writer_update(lines[-1], writer, choices, continued=continued)
                and any(len(history) > 1 for history in choices.values()))
    # Single-speaker returns and echoes have their own stricter checks.
    if not uncredited and len(speakers) != 3 and len(changes) != 2:
        return False
    prefix = writer + 'は'
    outcome = lines[-1].removeprefix(prefix)
    return bool(lines[-1].startswith(prefix) and _OUTCOME.fullmatch(outcome)
                and not _UNRESOLVED.search(outcome))


def _dialogue(sentences):
    if _recipient_dialogue(sentences) or paired_speakers(''.join(sentences)):
        return True
    # Read the longest explicit participant list first. Otherwise the
    # third person can be swallowed by the topic of a two-person scene.
    if trio := _TRIO.fullmatch(sentences[0]):
        return _alternating_dialogue(sentences, trio)
    scene = _SCENE.fullmatch(sentences[0])
    if _attributed_dialogue(sentences, scene) or _alternating_dialogue(sentences, scene):
        return True
    if not scene:
        return _repeated_speech(sentences)
    if _UNRESOLVED.search(scene['topic'] or ''):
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
        lines = re.split('[。！？!?](?:」「)?|」「', record['body'].rstrip('。！？!?'))
        matches = [_UTTERANCE.fullmatch(line.strip()) for line in lines]
        if not 2 <= len(lines) <= 6:
            return False
        if not all(matches):
            # A missing name never inherits an adjacent label. Retain the
            # intact quotation and the separate writer's outcome together.
            if (scene['solo'] or any(not m and not _UNNAMED.fullmatch(line.strip())
                                     for line, m in zip(lines, matches))):
                return False
            known = {m['speaker'] for m in matches if m}
            if not known:
                return len(named) == 2 and record[0].startswith('二人の返事は')
            if not named:
                return all(_FAMILY.fullmatch(p) for p in known)
            return len(named) == 2 and known <= named
    else:
        matches = [_SPEECH.fullmatch(s) for s in sentences[1:-1]]
    if not (2 <= len(matches) <= 6 and all(matches)):
        return False
    speakers = {m['speaker'] for m in matches} - {writer}
    if scene['solo']:
        said = [m[0] for m in matches if m['speaker'] == scene['solo']]
        return speakers == {scene['solo']} and len(set(said)) < len(said)
    if len(speakers) < 2 or any(re.fullmatch(_SELF, p) for p in speakers):
        return False
    return (speakers == named if named else
            all(_FAMILY.fullmatch(p) for p in speakers))


_INSCRIPTION = re.compile(r'(?:名前|地名|文字|時刻|日付|番号|案内|住所|値段|店名)が書いて(?:あった|ありました|ある)(?=。|$)')


# A later clarification of the actor, cancellation or imagined scene
# cannot be dropped. 頼まれた資料 by itself does not revise a decision.
_REQUEST_OUTSIDE = re.compile(
    r'(?:も|を|は)受け(?:た|て|まし)|断ら|断る|断れ|頼まれ(?:た(?:[。、！？]|の|から|が|けど|$)|まし|て)|引(?:き)?受|承諾|辞退|断っ|断り|返事を|ことにした|'
    r'(?:(?:依頼|頼み|担当|用件|内容)(?:自体)?(?:は|が|を)|の代わりに)[^。]{0,40}(?:変わ|替わ|変更|になっ)|'
    r'(?:依頼|頼み|仕事|話)(?:自体)?(?:は|が|を)(?:なくな|無くな|流れ|なくし|取り下げ|中止|消え|白紙|キャンセル)|'
    r'夢(?:だ|で|を見|の中)|想像(?:だ|で|の話)|実話では')
_REQUESTED = re.compile(
    rf'(?:(?P<self>{_SELF})は、?)?(?P<peer>{_PEER})(?:と(?P<other>{_PEER}))?'
    r'(?:から|に)(?(other)それぞれ|(?P<also>も)?)'
    r'(?P<task>[^。「」！？!?\s]{1,40})を頼まれ(?:た|ました)。')
_REQUEST_ACTION = (r'(?:その場で|すぐに|今回は|いったん|一旦)?'
                   r'(?:(?:引き受ける|断る)ことに(?:した|決めた|しました|決めました)|'
                   r'引き受け(?:た|ました)|断(?:った|りました)|'
                   r'(?:返事|回答|判断)を(?:いったん|一旦)?保留(?:した|しました))')
_REASON = r'[^。、「」！？!?\s]{2,60}?'
_REQUEST_RESPONSE = re.compile(
    rf'(?:(?P<before>{_SELF})は、?)?'
    rf'(?:(?P<why>{_REASON})(?:ので|から|と思って)、?(?:(?P<after>{_SELF})は、?)?)?'
    rf'(?P<action>{_REQUEST_ACTION})。')
_REQUEST_BECAUSE = re.compile(
    rf'(?P<action>{_REQUEST_ACTION})のは、?(?P<why>{_REASON})から(?:だ|です)。')
_CHECKED_SCHEDULE = re.compile(
    rf'(?:(?P<self>{_SELF})は、?)?(?:手帳|予定表|カレンダー|自分の予定|予定)を'
    r'(?:見た|確認した|見ました|確認しました)。')


_LATER_REPLY = re.compile(r'(?:翌日|次の日|翌朝|次の朝|その日の夜|その日の夕方|翌週|二日後)(?:に|は)?、?')


def _request_reason(why):
    from .piece_source import _OTHER_DECISION
    return not (_OTHER_DECISION.search(why) or re.search(
        rf'訂正|仮に|と思い込|頼まれ|(?:{_PEER}|誰か|相手|.+さん)(?:は|が(?:代わりに)?(?:引き受け|断|返事|頼))|'
        rf'{_PEER}(?:から)?の(?:分|依頼|頼み)[はをも]|'
        rf'(?:と(?:言|話|書|聞)|らしい|そうだ|かもしれ)', why))


# Bind each answer to a (requester, task) pair. These keys are used only
# for recognition. The author always receives the original ordered clauses.
_OWNER_PREFIX = re.compile(rf'(?P<self>{_SELF})は、?')
_NEW_ANSWER = re.compile(
    r'(?:訂正|再訂正|言い直すと|やっぱり|考え直して|予定が変わって|結局|後日|その後|そのあと|その日の夜|翌日|翌朝|次の日|二日後)(?:に|は)?、?')
_RECONSIDERED = re.compile(
    r'(?:(?:予定|勤務時間|都合)が変わり|(?:予定|勤務表|時間割)を確認してから|'
    r'(?:あとから|後から)(?:時間が足りない|間に合わない)と分かって)、?')
_PAIR_CAUSE = re.compile(rf'(?P<reason>{_REASON})(?:ので|から)、?')
_PAIR_ANSWER = re.compile(
    r'(?:(?:迷ったけど|迷ったが|悩んだ末に|悩んだけど|引き受けたかったけど)、?)?'
    rf'(?P<answer>{_REQUEST_ACTION}|受けた|受けました|保留した|保留しました|'
    r'(?:引き受ける|断る)と(?:伝え|答え|返事を?し)(?:た|ました)|'
    r'(?P<unanswered>(?:まだ返事[をは]|返事[をは](?:まだ)?)して(?:いない|いません)|'
    r'返事を待ってもら(?:った|いました)))。')
_BOTH = re.compile(r'(?:どちらも|両方とも|両方を|両方|二つとも|二つを)')
_THREE_TASKS = re.compile(r'[三3３]つ(?:とも|を)')
_REMAINING_TWO = re.compile(r'残りの?[二2２]つ(?:とも|を|は)')
_PAIR_JUNCTION = re.compile(
    r'(?:(引き受けた|断った)(?:が|けど|けれども?)|(引き受け|断り|引き受けて|断って))、')
_PAIR_FORMS = {'引き受け': '引き受けた', '引き受けて': '引き受けた', '断り': '断った', '断って': '断った'}
_REPLACEMENT = re.compile(
    rf'(?P<old>{_TOPIC})(?:の依頼(?:が|は)|から)(?P<new>{_TOPIC})に'
    r'(?:変わった|変わりました|変更になった|変更になりました)。')
_SUBSTITUTE = re.compile(
    rf'(?P<peer>{_PEER})(?:から|に)(?P<old>{_TOPIC})の代わりに(?P<new>{_TOPIC})を頼まれ(?:た|ました)。')


def _outside_request(scene, text):
    if _REQUEST_OUTSIDE.search(text):
        return True
    if not re.search('変わ|変更', text):
        return False
    # An omitted old task after 翌日 is unresolved. A change that names
    # both sides (雨から雪に変わった) need not refer to this request.
    for clause in re.split(r'[。\r\n\u2028\u2029]', text):
        time = _LATER_REPLY.match(clause)
        update = clause[time.end():] if time else clause
        if change := _REPLACEMENT.fullmatch(update + '。'):
            if change['old'] in scene:
                return True
        elif time and re.fullmatch(rf'{_TOPIC}に(?:変わった|変わりました|変更になった|変更になりました)', update):
            return True
    return False


def _task_names(task):
    names = re.split('[と、]', task)
    if len(names) > 3 or len(set(names)) != len(names):
        return ()
    for name in names:
        if (not name or _UNRESOLVED.search(name) or re.search(
                r'頼まれ|引き受け|断った|さん|どちら|両方|のうち|[をやもか]|選択|代わり|どっち', name)):
            return ()
    return tuple(names)


def _answer_lines(line):
    # Split for recognition only. No reconstructed sentence is published.
    while joint := _PAIR_JUNCTION.search(line):
        yield line[:joint.start()] + (joint[1] or _PAIR_FORMS[joint[2]]) + '。'
        line = line[joint.end():]
    yield line


def _request_labels(key):
    peer, task = key
    yield task
    if 'の' in task:
        yield task.rsplit('の', 1)[-1]
    for part in ('の分', 'の依頼', 'からの依頼', 'の頼み', 'の' + task, 'からの' + task):
        yield peer + part


def _target_prefixes(line, keys):
    # A shortened noun (冊子の校正 → 校正) or a peer's name must
    # identify just one request. Never guess between two kinds of 受付.
    first, joint, rest = line.partition('と')
    prefix = ''
    targets = ()
    if joint and len(keys) in (2, 3):
        targets = tuple(key for key in keys if first in _request_labels(key))
        if len(targets) == 1:
            prefix = first + joint
            line = rest
        else:
            targets = ()
    return [(targets + (key,), prefix + label, suffix)
            for key in keys for label in _request_labels(key) if label
            for suffix in ('だけは', 'だけを', 'だけ', 'を', 'は', 'も')
            if line.startswith(label + suffix)]


_RESTATED_REASON = re.compile(
    rf'(?:再)?訂正[、：:](?P<task>{_TOPIC})を(?P<action>断った|引き受けた)のは、?'
    rf'(?P<new>{_REASON})から(?:だ|です)。')


def _changed_request_reason(line, keys, answers, reasons):
    """Recognize an edit only when the task, action and previous reason agree."""
    from .request_reason_revision import read_reason_revision
    revision = read_reason_revision(line) or _RESTATED_REASON.fullmatch(line)
    if not revision:
        return None
    targets = [key for key in keys if revision['task'] in _request_labels(key)]
    if len(targets) != 1:
        return False
    key, = targets
    old = reasons.get(key)
    new = revision['new']
    state = 'no' if revision['action'].startswith('断') else 'yes'
    if (not old or old != revision.groupdict().get('old', old) or old == new
            or answers.get(key) != state or not re.fullmatch(_REASON, new)
            or not _request_reason(new) or _REQUEST_OUTSIDE.search(new)
            or re.search(r'ではなく|じゃなく|撤回|取り消', new)):
        return False
    reasons[key] = new
    return True


# Match each correction against the reasons still active at that point.
# Retain the original trail, including unchanged reasons and connectives.
_COORDINATED_CAUSES = re.compile(
    rf'(?:(?P<before>{_SELF})は、?)?(?P<first>{_REASON}た)し、?'
    rf'(?:(?P<middle>{_REASON}た)し、?)?(?P<last>{_REASON})'
    rf'(?:ので|から)、?(?:(?P<after>{_SELF})は、?)?'
    rf'(?:(?:(?P<task>{_TOPIC})を)?(?P<reply>引き受けた|断った|引き受けました|断りました)|'
    r'(?P<event>(?:バス|電車|タクシー|徒歩|自転車|地下鉄)で(?:帰った|通勤した|通学した)|'
    r'(?:川沿い|海沿い|公園|遊歩道|河川敷)を(?:歩いた|走った|散歩した)|'
    r'(?:お?弁当|お?惣菜|パン)を買って帰った|(?:家|自宅)で休んだ|(?:早めに|早く)?寝た|'
    r'(?:朝食|昼食|夕食|夕飯|お?弁当|スープ|味噌汁)を作った|洗濯物を(?:乾燥機にかけた|部屋に干した)|'
    r'(?:家|自宅|図書館|カフェ|喫茶店|自習室)で(?:勉強した|仕事をした|(?:本|小説|新聞)を読んだ)))。')
_EDIT_LEAD = r'(?:(?:再|もう一度)?訂正[、：:]|(?:いや|正確には|正しくは|本当は|実際は)、?)?'
_EDIT_REASON = re.compile(
    rf'{_EDIT_LEAD}(?P<old>{_REASON})(?:(?P<because>から)|の|ん)'
    rf'(?:では|じゃ)なくて?、?(?P<new>{_REASON})(?(because)から(?:です|だ)?)。')
_EDIT_LITERAL = re.compile(
    rf'{_EDIT_LEAD}「(?P<old>{_REASON})」ではなく、?「(?P<new>{_REASON})」(?:です|だ)?。')
_REASON_CHANGE = re.compile(r'訂正|ではなく|じゃなく')
_PAST_CAUSE = re.compile(
    r'(?:先約|予定|仕事|授業|通院の予定|時間|準備する時間|準備の時間|経験|余裕|体力|気力|'
    r'人手|予算)が(?:あった|なかった)|(?:予定|時間)が空いた|'
    r'(?:体調|具合|天気)が(?:悪かった|良かった)|(?:翌朝|次の日の朝|明日の朝)が早かった|'
    r'荷物が重かった|(?:雨|風|雪)が強かった|(?:自転車|車)が(?:使えなかった|壊れていた)|'
    r'(?:仕事|学校)が忙しかった|(?:頭|お腹|足|腰)が痛かった|お腹が空いていた|体が冷えていた|'
    r'(?:冷蔵庫に)?(?:野菜|食材|材料)が(?:余っていた|残っていた)|(?:席|部屋)が空いていた|'
    r'(?:本|資料|道具)が必要だった|(?:家|自宅|職場)では集中できなかった|'
    r'(?:準備する時間|準備の時間|時間|体力|気力|人手|予算)が(?:足りなかった|残っていなかった|残っていた)|'
    r'疲れていた|(?:腰|足|膝|腕)を痛めていた|(?:仕事|試験|授業|予定)と重なった|'
    r'(?:近所の人と知り合い|星を見|人前で話し|(?:地域の活動|仲間|家族)を支え|'
    r'(?:友人|仲間|後輩)を応援し|体を動かし|気分転換を?し|(?:食費|交通費|時間)を節約し|'
    r'(?:静かな場所で)?集中し|(?:料理|読書|散歩)を楽しみ|(?:一人|ひとり)になり|海を見|'
    r'(?:温かい|冷たい)ものを食べ|早く乾かし|'
    r'洗い物を減らし|外の空気を吸い|早く休み|挑戦し)たかった')


def _cause_key(text):
    # Normalize the additive particle only, never the も in もの.
    if _PAST_CAUSE.fullmatch(text):
        return text
    key = text.replace('も', 'が', 1)
    return key if _PAST_CAUSE.fullmatch(key) else None


def _amended_reasons(lines):
    from .request_reason_revision import read_reason_revision
    if not 2 <= len(lines) <= 5 or not _REASON_CHANGE.search(lines[-1]):
        return False
    lead = _REQUESTED.fullmatch(lines[0])
    index = int(bool(lead))
    decision = _COORDINATED_CAUSES.fullmatch(lines[index])
    if not decision or len(lines) <= index + 1 or decision['before'] and decision['after']:
        return False
    writer = decision['before'] or decision['after']
    task = decision['task']
    if lead:
        if (not (writer or lead['self']) or lead['also'] or lead['other']
                or decision['event'] or task and task != lead['task']
                or writer and lead['self'] and writer != lead['self']):
            return False
        task = lead['task']
    elif not writer or not (task or decision['event']):
        return False
    if task and (_task_names(task) != (task,) or re.search(
            rf'は|が|と|から|(?:(?:{_PEER}|他人|誰か|相手)の)|訂正|仮定|取り消|撤回|指示|命令', task)):
        return False
    reasons = [_cause_key(decision[key]) for key in ('first', 'middle', 'last') if decision[key]]
    if not all(reasons) or len(set(reasons)) != len(reasons):
        return False
    for sentence in lines[index + 1:]:
        edit = _EDIT_REASON.fullmatch(sentence) or _EDIT_LITERAL.fullmatch(sentence)
        if not edit:
            edit = read_reason_revision(sentence)
            if (not edit or not task or edit['task'] not in (None, task)
                    or edit['action'] != decision['reply']):
                return False
        old, new = _cause_key(edit['old']), _cause_key(edit['new'])
        if old not in reasons or not new or new in reasons:
            return False
        reasons[reasons.index(old)] = new
    return True


# A helper can make an offer or specify a deadline. Only the writer's
# separately stated answer can close a task. Keep the quotation verbatim.
_OFFER_WORDS = (rf'「(?P<task>{_TOPIC})(?:なら手伝える|は私がやる|は(?:明日|翌日|来週|週末)でもいい)」と')
_OFFER_LEAD = re.compile(rf'(?P<peer>{_PEER})が{_OFFER_WORDS}言(?:った|ってくれた|いました)。')
_OFFER_AFTER = re.compile(rf'{_OFFER_WORDS}(?P<peer>{_PEER})が言(?:った|ってくれた|いました)。')


_ANSWER_STATE = {'引き受けた': 'yes', '断った': 'no', '保留した': 'hold', '返事を保留した': 'hold'}
_WRITTEN_ANSWER = '|'.join(_ANSWER_STATE)
_RETRACTED_ANSWER = re.compile(
    rf'(?:再)?訂正、(?P<task>{_TOPIC})は(?:(?P<old>{_WRITTEN_ANSWER})のではなく、?|'
    rf'(?P<negative>断らずに|引き受けずに))(?P<new>{_WRITTEN_ANSWER})。')
_NARROWED_ANSWER = re.compile(
    rf'(?:再)?訂正、(?P<old>引き受けた|断った)のは(?P<kept>{_TOPIC})だけで、?'
    rf'(?P<changed>{_TOPIC})は(?P<new>{_WRITTEN_ANSWER})。')
_EXCHANGED_ANSWERS = re.compile(
    rf'(?:再)?訂正、(?P<old>引き受けた|断った)のは(?P<first>{_TOPIC})ではなく、?'
    rf'(?P<second>{_TOPIC})だった。(?P=first)は(?P<new>引き受けた|断った)。')


def _reply_edit(tail, keys, answers):
    """Return the corrected answers and number of complete clauses used.

    Require a closed account before the edit. In particular, moving one
    answer to a different request does not answer the old request by itself.
    """
    def target(label):
        hits = [key for key in keys if label in _request_labels(key)]
        return hits[0] if len(hits) == 1 else None

    if edit := _RETRACTED_ANSWER.fullmatch(tail[0]):
        old = (_ANSWER_STATE[edit['old']] if edit['old'] else
               'no' if edit['negative'] == '断らずに' else 'yes')
        task = target(edit['task'])
        if answers.get(task) == old != _ANSWER_STATE[edit['new']]:
            return answers | {task: _ANSWER_STATE[edit['new']]}, 1
    elif edit := _NARROWED_ANSWER.fullmatch(tail[0]):
        changed = target(edit['changed'])
        if (len(keys) == 2 and {target(edit['kept']), changed} == set(keys)
                and set(answers.values()) == {_ANSWER_STATE[edit['old']]}
                and edit['old'] != edit['new']):
            return answers | {changed: _ANSWER_STATE[edit['new']]}, 1
    elif len(tail) >= 2 and (edit := _EXCHANGED_ANSWERS.fullmatch(''.join(tail[:2]))):
        first, second = target(edit['first']), target(edit['second'])
        if (first != second and edit['old'] != edit['new']
                and answers.get(first) == _ANSWER_STATE[edit['old']]
                and answers.get(second) == _ANSWER_STATE[edit['new']]):
            return answers | {first: answers[second], second: answers[first]}, 2
    return None


# A decision and what actually got done are different claims. Here every
# task needs its own stated outcome. Never turn an offer into work done.
_FINISHED = r'(?:(?:済ませ|終わらせ|完了し)(?:た|ました)|終わ(?:った|りました))'
_UNFINISHED = (r'(?:(?:まだ)?(?:(?:終わって|できて|して|始めて)い(?:ない|ません)|(?:途中|練習中)(?:だ|です))|'
               r'(?:明日|翌日|来週)に回し(?:た|ました)|これから(?:だ|です))')
_TASK_STATE = re.compile(rf'(?:(?P<actor>{_SELF}|{_PEER})が)?(?:もう|昨日|今日|今朝)?(?P<result>{_FINISHED}|{_UNFINISHED})。')
_SHARED_TASK = re.compile(rf'(?P<first>{_TOPIC})も(?P<second>{_TOPIC})も')
_WORK_CONTRAST = re.compile(rf'(?P<first>{_TOPIC}{_FINISHED})(?:けど|けれども?|が)、(?P<second>.+)')
_PARTIAL_WORK = re.compile(
    rf'(?:訂正|言い直すと)、(?:終わったのは(?P<one>{_TOPIC})だけで|'
    rf'(?P<kept>{_TOPIC})は{_FINISHED}(?:けど|けれども?|が))、?'
    rf'(?P<other>{_TOPIC})は{_UNFINISHED}。')


def _reported_progress(request, lines, *, answers=None, writer=None, implicit=False):
    tasks = _task_names(request['task'])
    if len(tasks) < 2 or request['other'] or request['also']:
        return False
    keys = [(request['peer'], task) for task in tasks]
    labels = {}
    for key in keys:
        for label in _request_labels(key):
            labels[label] = key if label not in labels else None
    writer = writer or request['self']
    # A recipient can do only the tasks they accepted in this reading.
    # Never infer a change of mind, or count a helper's work as theirs.
    if answers is not None:
        accepted = {key for key, state in answers.items() if state == 'yes'}
        if not accepted or set(answers) != set(keys):
            return False
    results = {}
    named_actors = []
    offered = set()
    for index, sentence in enumerate(lines):
        if offer := _OFFER_LEAD.fullmatch(sentence) or _OFFER_AFTER.fullmatch(sentence):
            task = labels.get(offer['task'])
            if not task or task in results or task in offered:
                return False
            offered.add(task)
            continue
        if edit := _PARTIAL_WORK.fullmatch(sentence):
            return (index == len(lines) - 1 and len(keys) == len(results) == 2 and not named_actors
                    and all(re.fullmatch(_FINISHED, value) for value in results.values())
                    and {labels.get(edit['one'] or edit['kept']), labels.get(edit['other'])} == set(keys))
        if owner := _OWNER_PREFIX.match(sentence):
            if writer and writer != owner['self']:
                return False
            writer = owner['self']
            sentence = sentence[owner.end():]
        if not writer and not implicit:
            return False
        if contrast := _WORK_CONTRAST.fullmatch(sentence):
            clauses = [contrast['first'] + '。', contrast['second']]
        elif '済ませ、' in sentence:
            first, second = sentence.split('済ませ、', 1)
            clauses = [first + '済ませた。', second]
        else:
            clauses = [sentence]
        for line in clauses:
            if group := _BOTH.match(line) or _THREE_TASKS.match(line):
                if len(keys) != (2 if group.re is _BOTH else 3):
                    return False
                targets, particle, line = keys, '', line[group.end():]
            elif shared := _SHARED_TASK.match(line):
                targets = [labels.get(shared['first']), labels.get(shared['second'])]
                if None in targets or targets[0] == targets[1]:
                    return False
                particle, line = '', line[shared.end():]
            else:
                hits = _target_prefixes(line, keys)
                if len(hits) != 1:
                    return False
                targets, label, particle = hits[0]
                line = line[len(label + particle):].lstrip('、')
            state = _TASK_STATE.fullmatch(line)
            if not state or len(set(targets)) != len(targets) or results.keys() & set(targets):
                return False
            if answers is not None:
                if state['actor'] and state['actor'] != writer:
                    if any(answers[t] != 'no' or state['actor'] != t[0] for t in targets):
                        return False
                elif (not set(targets) <= accepted
                      or named_actors and named_actors[-1] != writer and not (state['actor'] or owner)):
                    return False
            if state['actor']:
                if re.fullmatch(_SELF, state['actor']) and state['actor'] != writer:
                    return False
                named_actors.append(state['actor'])
            if particle == 'も' and state['result'] not in results.values():
                return False
            results.update(dict.fromkeys(targets, state['result']))
    if answers is not None:
        return accepted <= results.keys() and offered <= results.keys()
    # When another person performed work, retain a named action by
    # the writer as well. A later subjectless verb is ambiguous.
    if any(actor != writer for actor in named_actors):
        return len(named_actors) == len(results) == len(keys) and writer in named_actors
    return len(results) == len(keys)


def _request_series(lines, *, reply_start=0):
    if _amended_reasons(lines):
        return True
    if not 2 <= len(lines) <= 6 or not (first := _REQUESTED.fullmatch(lines[0])):
        return False
    from .piece_source import _QUALIFIED_CONTEXT
    # Both fields may omit 私. Only allow this for explicitly targeted
    # replies or outcomes for multiple tasks, with no other speaker.
    implicit = (0 < reply_start < len(lines) and all(_REQUESTED.fullmatch(s) for s in lines[:reply_start])
                and not any(_REQUESTED.fullmatch(s) for s in lines[reply_start:])
                and not any(re.search(rf'{_SELF}|「|」|さん|(?:{_PEER})(?:は|が)', s) for s in lines))
    if (not any(_QUALIFIED_CONTEXT.search(line) for line in lines)
            and _reported_progress(first, lines[1:], implicit=implicit)):
        return True
    reasons = {}
    keys, owners, answers, retired = [], set(), {}, set()
    # A bare answer is local only directly after an unambiguous request.
    pending = None
    offered = set()
    for index, sentence in enumerate(lines):
        # The reply may be complete before the work is. Check the entire
        # remaining account, tied to the current state of each request.
        if answers and len(answers) == len(keys) and not retired:
            rest, current = lines[index:], answers
            if sentence.startswith(('訂正、', '再訂正、')) and (edit := _reply_edit(rest, keys, answers)):
                current, used = edit
                rest = rest[used:]
                if not rest:
                    return True
            # A later progress report must agree with the corrected reply,
            # even if both fields omitted the writer's pronoun.
            if (len(keys) >= 2 and (len(owners) == 1 or implicit)
                    and not any(_QUALIFIED_CONTEXT.search(s) for s in rest)
                    and _reported_progress(first, rest, answers=current,
                                           writer=next(iter(owners), None), implicit=implicit)):
                return True
        if reasons and (changed := _changed_request_reason(sentence, keys, answers, reasons)) is not None:
            # Only the exact contrast between the checked old and new grounds
            # is a permitted qualification. Other uncertainty stays unresolved.
            if (not changed or _QUALIFIED_CONTEXT.search(sentence.replace('からではなく', '', 1))):
                return False
            continue
        if _QUALIFIED_CONTEXT.search(sentence):
            return False
        # A change to the work itself does not carry an earlier yes or no
        # to the new task. Require its own reply, even after a prior answer.
        time = _LATER_REPLY.match(sentence)
        update = sentence[time.end():] if time else sentence
        if replacement := _REPLACEMENT.fullmatch(update) or _SUBSTITUTE.fullmatch(update):
            peer = replacement.groupdict().get('peer')
            hits = [key for key in keys if (not peer or peer == key[0])
                    and replacement['old'] in (key[1], key[1].rsplit('の', 1)[-1])]
            new = replacement['new']
            if len(hits) != 1 or _task_names(new) != (new,):
                return False
            old, = hits
            key = (old[0], new)
            if key in keys or key in retired:
                return False
            retired.add(old)
            keys[keys.index(old)] = key
            answers.pop(old, None)
            reasons.pop(old, None)
            pending = key if len(keys) == 1 else None
            continue
        if request := _REQUESTED.fullmatch(sentence):
            tasks = _task_names(request['task'])
            additions = [(request['peer'], task) for task in tasks]
            if other := request['other']:
                if len(tasks) != 1 or other == request['peer']:
                    return False
                additions.append((other, tasks[0]))
            if (not tasks or len(keys) + len(additions) > 3 or any(k in keys or k in retired for k in additions)
                    or request['also'] and not all(any(t == task for _, t in keys) for task in tasks)):
                return False
            if request['self']:
                owners.add(request['self'])
            keys.extend(additions)
            pending = additions[0] if len(additions) == 1 and len(keys) == len(answers) + 1 else None
            continue
        if offer := _OFFER_LEAD.fullmatch(sentence) or _OFFER_AFTER.fullmatch(sentence):
            targets = [key for key in keys if offer['task'] in _request_labels(key)]
            if len(targets) != 1 or targets[0] in answers or targets[0] in offered:
                return False
            offered.add(targets[0])
            pending = None
            continue
        # A single time marker may govern two coordinated answers. Never
        # let one marker change the same task twice within a sentence.
        inherited, addressed = None, set()
        for line in _answer_lines(sentence):
            change = _NEW_ANSWER.match(line)
            if change:
                line = line[change.end():]
            if answers and (event := _RECONSIDERED.match(line)):
                line = line[event.end():]
                change = change or event
            if initial := re.match(r'(?:いったん|一度は?|最初は)、?', line):
                line = line[initial.end():]
            if owner := _OWNER_PREFIX.match(line):
                owners.add(owner['self'])
                line = line[owner.end():]
                if not initial and (prefix := re.match(r'(?:いったん|一度|最初は)、?', line)):
                    line = line[prefix.end():]
            if len(owners) != 1 and not (implicit and len(keys) > 1):
                return False
            hits = _target_prefixes(line, keys)
            cause = _PAIR_CAUSE.match(line)
            if cause and not hits:
                if _target_prefixes(line, retired) or not _request_reason(cause['reason']):
                    return False
                line = line[cause.end():]
                if not change and (later := _LATER_REPLY.match(line)):
                    line = line[later.end():]
                    change = later
                hits = _target_prefixes(line, keys)
            else:
                cause = None
            if group := _BOTH.match(line) or _THREE_TASKS.match(line):
                if len(keys) != (2 if group.re is _BOTH else 3) or answers:
                    return False
                targets, particle = keys, ''
                line = line[group.end():]
            elif rest := _REMAINING_TWO.match(line):
                if len(keys) != 3 or len(answers) != 1:
                    return False
                targets, particle = [key for key in keys if key not in answers], ''
                line = line[rest.end():]
            else:
                if not hits and pending and not implicit:
                    targets, particle = [pending], ''
                elif (not hits and change and len(keys) == 1 and not retired
                      and answers.get(keys[0]) in ('no', 'yes') and cause
                      and '訂正' not in change[0]):
                    # Only one continuing request, with a new time and
                    # reason. A bare answer cannot disambiguate two tasks.
                    targets, particle = keys, ''
                elif len({hit[0] for hit in hits}) == 1:
                    targets, label, particle = hits[0]
                    if len(set(targets)) != len(targets):
                        return False
                    line = line[len(label + particle):].lstrip('、')
                else:
                    return False
            if addressed.intersection(targets):
                return False
            addressed.update(targets)
            if change and (_LATER_REPLY.fullmatch(change[0]) or change[0].startswith('後日')):
                inherited = change
            elif hits:
                change = change or inherited
            if not cause and (after := _PAIR_CAUSE.match(line)):
                if not _request_reason(after['reason']):
                    return False
                cause = after
                line = line[after.end():]
            if not (match := _PAIR_ANSWER.fullmatch(line)):
                return False
            answer = match['answer']
            state = ('pending' if match['unanswered'] else 'hold' if '保留' in answer
                     else 'no' if '断' in answer else 'yes')
            correcting = change and ('訂正' in change[0] or '言い直すと' in change[0])
            for target in targets:
                if target in answers:
                    if state == 'pending' and not correcting:
                        return False
                    if answers[target] == state or not (change or particle == 'も'):
                        return False
                elif correcting:
                    return False
                if particle == 'も' and not any(k != target and v == state for k, v in answers.items()):
                    return False
                answers[target] = state
                reasons[target] = cause['reason'] if cause else None
            pending = None
    return (len(owners) == 1 or implicit) and len(answers) == len(keys) and offered <= answers.keys()


def _request_decision(sentences, *, reply_start=0):
    """Keep the hold and the later answer with their respective reasons."""
    if _request_series(sentences, reply_start=reply_start):
        return True
    if not 2 <= len(sentences) <= 6 or not (start := _REQUESTED.fullmatch(sentences[0])):
        return False
    from .piece_source import _QUALIFIED_CONTEXT
    if (start['also'] or start['other'] or '、' in start['task'] or _UNRESOLVED.search(start['task'])
            or _QUALIFIED_CONTEXT.search(''.join(sentences))
            or re.search(r'頼まれ|引き受け|断った', start['task'])):
        return False
    writers = {start['self']} - {None}
    checked = False
    held = False
    later = False
    index = 1
    while index < len(sentences):
        line = sentences[index]
        index += 1
        if held and not later and (time := _LATER_REPLY.match(line)):
            line = line[time.end():]
            later = True
        if not checked and (check := _CHECKED_SCHEDULE.fullmatch(line)):
            checked = True
            if check['self']:
                writers.add(check['self'])
            continue
        response = _REQUEST_RESPONSE.fullmatch(line)
        if not response or response['before'] and response['after']:
            return False
        writer = response['before'] or response['after']
        if writer:
            writers.add(writer)
        if len(writers) != 1 or not (start['self'] or writer or held):
            return False
        hold = '保留' in response['action']
        if held and (not later or hold or 'その場で' in response['action']):
            return False
        why = response['why']
        if not why and index < len(sentences) and (because := _REQUEST_BECAUSE.fullmatch(sentences[index])):
            if because['action'] != response['action']:
                return False
            why = because['why']
            index += 1
        if why and not _request_reason(why):
            return False
        # A correction to the reason does not reverse the answer.
        # Require the same action explicitly, with old and new grounds.
        if why and not hold and index < len(sentences):
            for count, revision in enumerate(sentences[index:]):
                marker = _CREDIT_FIX.match(revision)
                if not marker or bool(marker['again']) != bool(count):
                    return False
                amended = _REQUEST_BECAUSE.fullmatch(revision[marker.end():])
                if (not amended or amended['action'] != response['action']
                        or not _request_reason(amended['why'])):
                    return False
            return True
        if index == len(sentences):
            return bool(why or held)
        if not hold:
            return False
        held = True
    return False


_OTHER_ACCOUNT = re.compile(
    rf'(?:私|僕|わたし)の話(?:では|じゃ)(?:ない|ありません)|代わってもら|代わってくれ|'
    rf'(?:のは|だったのは)、?(?:(?:私|僕|わたし)でなく)?(?:{_PEER}|他人|別人|[^。]{{1,12}}さん)(?:だ|です|でした|で、|[。！？]|$)|'
    rf'(?:{_PEER}|他人|別人|さん)のもの(?:だ|です|でした|[。！？]|$)|'
    r'(?:返事|返答|判断|答え)(?:は|を|が)(?:変え|変わ|逆)|(?:は|が)逆だった|'
    rf'例文|仮の話|あくまで予想|(?:予想|想定|空想)(?:だ|です|でした)|夢(?:だ|で|の中)|(?:昔|他人|別人|{_PEER})の話(?:だ|です|でした|[。！？]|$)|'
    rf'(?:決めた|選んだ|書いた|話した|伝えた|頼まれた|引き?受けた|断った|保留した|言った)のは'
    rf'、?(?:私の|僕の|わたしの)?(?:別人|他人|{_PEER}|[^。]{{1,12}}さん)|'
    rf'(?:{_PEER}|別人|他人)が(?:勝手に|代わりに|私の代わりに)書い|'
    r'(?:それ|その話|この話|その説明|その答え|その返事)(?:は|が)違(?:う|いま)|'
    r'その予定(?:は|が)(?:なくな|無くな|変わ)|てなんかいない|'
    r'(?:依頼|頼み|仕事|話)(?:自体)?(?:は|が|を)(?:なくな|無くな|流れ|なくし|取り下げ|中止|消え|白紙|キャンセル)')


_REPLY_IN_ACTION = re.compile(
    r'断[らりるれっ]|引き?受|承諾|辞退|受けた|受けま|受けて|返事|返答|保留|代わりに|逆だった|'
    r'依頼を|辞めた|変更した|翻した|取りやめ|頼みを|ことにし(?:た|まし)')


_DIALOGUE_UPDATE = re.compile(
    r'「|」|言い(?:直|換)|選び直|決め直|決めていな|選んでいな|選んだ|'
    r'参加(?:した|しな|する|を見送)|引き?受け|断[っりる]|'
    r'声の主|(?:声|発言|言葉|返事)(?:は|を出したのは|をしたのは)|'
    r'(?:一言|ひと言|提案|発言者)(?:だけ)?(?:は|が)|(?:言った|話した|答えた)のは|'
    r'(?:^|[。！？!?、\n])実は|'
    r'(?:予約|宿|宿泊先|お?店|会場|場所)を(?:変えた|変えました)|'
    r'(?:理由|きっかけ|決め手)(?:は|が|だった|だ|です|にな)|から(?:だ|です)。|'
    r'(?:最終的に|最後[には]|最終的な)[^。！？!?\n]{1,36}にした|'
    r'(?:^|[。！？!?\n])[^。！？!?\nを]{1,36}に(?:変え|戻し)|'
    rf'(?:{_FIELD})[をは](?:変え|戻し|[^。！？!?\n]{{1,50}}に(?:変え|戻し|した))|'
    r'(?:方針|意見|予定|気持ち|答え|判断)(?:は|を|が)(?:変わ|変え|逆)')


def has_choice_update(memo):
    return (bool(re.search(rf'(?:{_FIELD})を[^。！？!?\n]{{1,50}}に(?:変えた|変更した|戻した|決め直した)', memo))
            or '訂正' in memo and bool(re.search(rf'(?:{_FIELD})[をは]', memo))
            or '相談' in memo and memo.count('ことにした') + memo.count('と決めた') >= 2)


def _reassigned_duty(memo, other):
    """Do not detach a role assignment from the writer's earlier intent."""
    if not re.search(r'担当|任せ|へ変え|に替え|代わっ', other):
        return False
    duties = re.findall(rf'({_DUTY_LABEL})を(?:断る|引き受ける)', memo)
    return bool(duties and (re.search(r'(?:担当者|決定)[はがを]', other)
                            or any(role in other for role in duties)))


def revised_in_action(memo, action):
    """A separate correction must not silently turn the first version into a Piece."""
    # If an edit failed to bind to a current reason, the memo alone would
    # still present the withdrawn explanation as the author's final account.
    if _REASON_CHANGE.search(action) and re.search(r'たし、?[^。！？!?]{2,60}(?:ので|から)', memo):
        return True
    conversation = memo.count('「') >= 2 or has_choice_update(memo)
    if not (conversation or '頼まれ' in memo or '訂正' in memo or ('「' in memo and 'さん' in memo)):
        return False
    from .piece_source import _ACCOUNT_RETRACTION, _OTHER_DECISION, _QUALIFIED_CONTEXT
    return bool(_ACCOUNT_RETRACTION.search(action) or _QUALIFIED_CONTEXT.search(action)
                or _OTHER_ACCOUNT.search(action) or re.search(
                    r'訂正|書き直|見直し|決め直|選び直|実際は|本当は|選んでいない|断っていない|引き受けていない|'
                    r'やめた|取り消した|白紙に戻|キャンセルした|なかったことに|取り下げた', action)
                or conversation and (_DIALOGUE_UPDATE.search(action) or _OTHER_DECISION.search(action)
                                     or _reassigned_duty(memo, action))
                or '頼まれ' in memo and (_REPLY_IN_ACTION.search(action) or _outside_request(memo, action)))


def unstopped_request(memo, action):
    """One written request and one explicit reply, separated by the saved field boundary.

    The added stops are for recognition only. A clause cut off mid-thought
    or a question in either field cannot supply a missing answer.
    """
    if (not memo or not action or '頼まれ' not in memo or len(memo) + len(action) > 420
            or memo.endswith('。') and action.endswith('。')):
        return False
    from .piece_source import _ACCOUNT_RETRACTION
    from piece_v2_generation import _OMITTED_ACCOUNT_QUESTION
    clauses = [part.removesuffix('。') for part in (memo, action)]
    return (all(not re.search(r'[。！？!?\s「」『』]', part)
                and not _OMITTED_ACCOUNT_QUESTION.search(part) for part in clauses)
            and not _ACCOUNT_RETRACTION.search(memo + action)
            and _request_series([part + '。' for part in clauses]))


def kept_unstopped_request(meaning, nodes):
    """Re-establish the original two whole fields before accepting missing stops."""
    from .piece_source import PieceSourceMeaning
    if (type(meaning) is not PieceSourceMeaning or meaning.saved_snapshot is None
            or meaning.original_memo_only or len(nodes) != 2):
        return False
    memo, action = (node.value for node in nodes)
    return (unstopped_request(memo, action)
            and meaning.saved_snapshot.original_text == memo + '\n\n' + action
            and [e.field_path for e in meaning.evidence] == ['memo', 'memo_action'])


_TWICE = re.compile(
    r'(?:私は|僕は)?前回も今回も、?(?:同僚|先輩|上司|後輩|友人|友達|先生)(?:から|に)'
    r'(?:(?P<task>会議の進行|シフトの交代|残業|休日出勤|資料の作成|当番|手伝い|司会)を頼まれ|'
    r'(?:食事|飲み会|旅行|映画|ランチ|夕食|買い物)に誘われ)(?:た|ました)。')


def repeated_replies(memo, action):
    '''Two occasions are not a correction to the same request.'''
    if not (occasion := _TWICE.fullmatch(memo)):
        return False
    yes = r'引き受け(?:た|ました)' if occasion['task'] else r'(?:参加し(?:た|ました)|行った|行きました)'
    no = r'断(?:った|りました)'
    return any(re.fullmatch(rf'前回は{before}。今回は{now}。', action)
               for before, now in ((yes, no), (no, yes)))


def saved_request_and_reply(memo, action):
    """Do not drop the reply when the author used the separate action field."""
    if repeated_replies(memo, action) or unstopped_request(memo, action):
        return True
    if (len(memo) + len(action) > 420 or
            not all(line.endswith('。') and not re.search(r'[\r\n\u2028\u2029]', line)
                    for line in (memo, action))):
        return False
    lines = [item + '。' for item in (memo + action)[:-1].split('。')]
    from .piece_source import _ACCOUNT_RETRACTION
    if _ACCOUNT_RETRACTION.search(memo + action):
        # 正しくは can qualify one named reason without retracting the event.
        # Exempt only that lead-in after validating the entire edit sequence.
        return ('正しくは' in memo + action and _amended_reasons(lines)
                and not any(_ACCOUNT_RETRACTION.search(line.removeprefix('正しくは')) for line in lines))
    return _request_decision(lines, reply_start=memo.count('。')) if '頼まれ' in memo else _amended_reasons(lines)


def task_object_particle(memo, action):
    """Locate only the object は in 私は〇〇は断った / 引き受けた.

    The second topic must name a single requested task. The narrator,
    every quoted character and the contrasting second decision stay put.
    """
    if not (isinstance(memo, str) and isinstance(action, str) and len(memo) + len(action) <= 420):
        return None
    request = _REQUESTED.fullmatch(memo)
    if not request or request['other'] or request['also']:
        return None
    tasks = _task_names(request['task'])
    if len(tasks) < 2:
        return None
    start = 0
    if offer := _OFFER_LEAD.match(action) or _OFFER_AFTER.match(action):
        start = offer.end()
    owner = _OWNER_PREFIX.match(action, start)
    if not owner or request['self'] and request['self'] != owner['self']:
        return None
    hits = _target_prefixes(action[owner.end():], [(request['peer'], task) for task in tasks])
    if len(hits) != 1:
        return None
    (targets, label, particle), = hits
    index = owner.end() + len(label)
    if (len(targets) != 1 or particle != 'は' or label not in (targets[0][1], targets[0][1].rsplit('の', 1)[-1])
            or not re.match(r'(?:断っ|断り|引き受け)', action[index + 1:])
            or not saved_request_and_reply(memo, action)):
        return None
    return index


def paired_action(excerpt, action):
    return bool(action and excerpt and action.endswith('。') and excerpt.endswith('。')
                and (saved_request_and_reply(excerpt, action)
                     or _SCENE.match(excerpt) and split_decision(excerpt, action)))


def local_reference_span(lines, index):
    """Locate just the demonstrative backed by a complete local exchange."""
    if index == 0 or not lines:
        return
    line = lines[index]
    if line.startswith('この訂正を'):
        if _UNDO.fullmatch(line) and (_parallel_choices(lines) or
                                     _attributed_dialogue(lines, _SCENE.fullmatch(lines[0]))):
            return 0, len('この')
    elif 'その場で' in line and _request_decision(lines):
        response = _REQUEST_RESPONSE.fullmatch(line)
        if response and response['action'].startswith('その場で'):
            start = line.rindex('その場で')
            return start, start + len('その')
    elif (index == len(lines) - 2 and re.match(r'「それ(?:でいい|がいい|にしよう)(?:ね|よ)?」', line)
          and (_UNCREDITED.fullmatch(line) or _QUOTED_LIST.fullmatch(line)) and _dialogue(lines)):
        # An unidentified reply is not the author's choice. Keep it literal
        # only when the neighbouring named proposal and decision explicitly
        # repeat the same option. Do not resolve any other words in the quote.
        previous = _BEFORE_WORDS.fullmatch(lines[index - 1]) or _AFTER_WORDS.fullmatch(lines[index - 1])
        decision = re.fullmatch(rf'{_SELF}は([^。、「」！？!?\s]{{1,24}})(?:に決めた|を選んだ|にした)。', lines[-1])
        if previous and decision:
            words = previous[2] if previous.re is _BEFORE_WORDS else previous[1]
            suggestion = r'(?:がいい|にしよう|なら(?:明るい|軽い|早い|近い|間に合う|大丈夫))(?:ね|よ)?'
            if re.fullmatch(re.escape(decision[1]) + suggestion, words):
                return 1, 4  # それで / それが / それに, including the particle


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
        if not re.search('相談|話|「|決めた|頼まれ|にした', line[0]):
            continue
        for stop in range(min(start + 3, len(lines)), start, -1):
            excerpt = memo[line.start():lines[stop - 1].end()]
            if len(excerpt) > 420:
                continue
            try:
                sentences = _sentences(excerpt, saved_paragraphs=True, allow_written_labels=True,
                                       request_action=action)
            except PieceContractError:
                continue
            # The whole action travels with the excerpt if and only if the
            # two fields together describe a single resolved episode.
            linked = paired_action(excerpt, action)
            request = linked or _request_decision(sentences)
            if request:
                if (not linked and (_outside_request(excerpt, action) or _REPLY_IN_ACTION.search(action))) or any(
                        _outside_request(excerpt, p[0]) for p in lines[:start] + lines[stop:]):
                    continue
            elif len(sentences) == 2:
                if not (_stated_decision(sentences) or _attributed_dialogue(sentences, None)
                        or paired_speakers(excerpt)):
                    continue
            elif not (corrected_sequence(sentences) or _interrupted_choices(sentences)
                      or 3 <= len(sentences) <= 6 and (_revision(sentences) or _dialogue(sentences))):
                continue
            # Only the explicitly matched reversal of the same initial
            # choice may contain this marker. Other retractions still veto.
            content = excerpt
            if (len(sentences) >= 4 and excerpt.count('のをやめて、') == 1
                    and (final := _REVISED.fullmatch(sentences[3])) and final['old']):
                content = excerpt.replace('のをやめて、', '', 1)
            # An exact order line is part of the observed conversation,
            # not a disclaimer such as 小説の中の発言. Exempt only that line.
            if len(sentences) >= 3 and _group_speakers(
                    _TOPIC_LEAD.sub('', sentences[-3]), sentences[-2]):
                content = ''.join(sentences[:-2]) + sentences[-1]
            elif '訂正' in excerpt and 'の発言' in excerpt:
                # Exempt only the validated names. The quotation, topic and
                # writer's own words remain subject to all retraction checks.
                scene = _SCENE.fullmatch(sentences[0])
                lines_in_scene, decision, _ = _dialogue_parts(sentences, scene)
                if lines_in_scene:
                    lines_in_scene[0] = _TOPIC_LEAD.sub('', lines_in_scene[0])
                if _changed_speakers(lines_in_scene, None):
                    content = ''.join(line for line in sentences if '「' in line) + sentences[0] + decision
            if '訂正を' in content and (_parallel_choices(sentences)
                    or any(_CREDIT_FIX.match(line) for line in sentences) and _dialogue(sentences)):
                content = ''.join(line for line in sentences if not _UNDO.fullmatch(line))
            if linked and _WRITER_TURN.search(excerpt) and _ACCOUNT_RETRACTION.search(content):
                # The complete pair already verified the author, kind and
                # target of this withdrawal. Keep all other vetoes in force.
                content = ''.join(line for line in sentences if not _TAKE_BACK.fullmatch(_after_time(line)))
            if _ACCOUNT_RETRACTION.search(content):
                continue
            outside = [p[0].strip() for p in lines[:start] + lines[stop:]] + ([] if linked else [action.strip()])
            # One or even both turns may be in the second field. The
            # surrounding paragraphs must not revise either half.
            conversation = linked and _SCENE.match(excerpt)
            if (conversation or excerpt.count('「') >= 2 or has_choice_update(excerpt)) and any(
                    _DIALOGUE_UPDATE.search(s) or _reassigned_duty(excerpt, s)
                    or conversation and any(_WRITER_CHOICE.fullmatch(_after_time(part + '。'))
                                            for part in s.split('。') if part)
                    for s in outside):
                continue
            # An inscription is not an attribution. Check every other word
            # for reports, other decisions and qualifications as before.
            if any(_ACCOUNT_RETRACTION.search(s) or _OTHER_ACCOUNT.search(s)
                   or _ACCOUNT_OUTSIDE.search(_INSCRIPTION.sub('', s))
                   or _OTHER_DECISION.search(s) or _QUALIFIED_CONTEXT.search(s)
                   or _DEPENDENT_START.match(s) or re.search(
                       r'訂正|相談|書き直|実際|本当|判断|撤回|見直し|決め直|約束|言った|話した|発言|'
                       r'やり取り|[一二三１２３123]回目|「|」|『|』|なかった|ていない|ていません|返事|答えた|フィクション', s)
                   for s in outside):
                continue
            return line.start(), lines[stop - 1].end()
