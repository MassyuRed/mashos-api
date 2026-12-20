"""Read one complete exchange in a saved diary without rearranging it."""
import re


_SELF = r'(?:私|わたし|僕|ぼく|俺|おれ)'
_PEER = (r'(?:親友|友達|友だち|友人|同僚|上司|部長|課長|店長|先輩|後輩|部下|先生|同級生|同期|'
         r'父|母|祖父|祖母|兄|姉|弟|妹|息子|娘|夫|妻|叔父|叔母|伯父|伯母|いとこ)')
_TIME = (r'(?:今朝|今夜|昨夜|朝|午前中|午前|午後|昼休み|昼|夕方|夜|仕事帰り|帰り|'
         r'(?:午前|午後)?[0-9０-９一二三四五六七八九十]{1,3}時(?:半|ごろ|頃)?)')
_SETTING = rf'(?P<writer>{_SELF})は、?(?P<when>{_TIME})(?:に|、|には|にも)?、?'
_START = rf'{_SETTING}(?P<peer>{_PEER})に'
_CALL = r'電話(?:をかけ|し)(?:た|ました)'
_NOTE = r'(?:メール|メッセージ|LINE)を'
_SEND = r'送(?:った|りました)'
_NUMBER = r'(?:[一二三四五六七八九十]|[1-9１-９][0-9０-９]?)'
_COUNT = rf'{_NUMBER}(?:回|度)'
_MESSAGES = rf'{_NUMBER}(?:回|度|通)'
_SINGLE = rf'(?:{_CALL}|{_NOTE}{_SEND})'
_COUNTED = re.compile(
    rf'{_START}(?:{_COUNT}{_CALL}|電話を{_COUNT}かけ(?:た|ました)|'
    rf'{_NOTE}{_MESSAGES}{_SEND}|{_MESSAGES}{_NOTE}{_SEND})。')
_REVIEWED = re.compile(
    rf'{_SETTING}(?P<item>[^、。「」！？!?\s]{{1,30}})を{_COUNT}'
    r'(?:見直し|読み返し|確認し|見返し|点検し)(?:た|ました)。')
_ORDERED = re.compile(rf'(?P<order>{_NUMBER})(?P<unit>度|回|通)目(?:に|の連絡|の理由)?は、?(?P<why>.+)')
_ACTION = re.compile(
    rf'{_START}(?P<again>もう一度|もう一回|もう一通|再び|また)?(?P<act>{_SINGLE})。')
_WHY = re.compile(r'[^。、「」！？!?\s]{2,76}た(?:かった|くなかった)から(?:だ|です)。')


def _purpose(text):
    from piece_v2_expression import _REFERENCE
    return (_WHY.fullmatch(text) is not None and not _REFERENCE.search(text)
            and not re.search(r'と(?:言|聞い|話し)|かもしれ|ようだ|[はが]|(?:父|母|兄|姉|妹|弟|友人|同僚)も', text))


def _number(value):
    return int(value) if value.isdecimal() else '一二三四五六七八九十'.index(value) + 1


def _numbered_account(head, details):
    # Count and ordinal are written by the author. Missing reasons are
    # neither assigned to another contact nor turned into extra text.
    count = re.search(rf'({_NUMBER})(回|度|通)', head[0][head.end('when'):])
    if not count:
        return False
    if head.re is _REVIEWED and re.search(rf'[はがを]|と(?:言|聞)|その|あの|{_NUMBER}(?:通|回|度)', head['item']):
        return False
    total = _number(count[1])
    if total < 2 or not details or (total == 2 and len(details) != 2):
        return False
    seen, units, reasons = set(), set(), 0
    for detail in details:
        entry = _ORDERED.fullmatch(detail)
        if not entry or (entry['unit'] == '通') != (count[2] == '通'):
            return False
        index = _number(entry['order'])
        if index > total or index in seen:
            return False
        if _purpose(entry['why']):
            reasons += 1
        elif total == 2 or not re.fullmatch(r'(?:理由を)?(?:覚えていない|思い出せない|覚えていません|思い出せません)。',
                                            entry['why']):
            return False
        units.add(entry['unit'])
        seen.add(index)
    return len(units) == 1 and reasons > 0


def _repeated(lines):
    if not lines:
        return False
    if head := _COUNTED.fullmatch(lines[0]) or _REVIEWED.fullmatch(lines[0]):
        return _numbered_account(head, lines[1:])
    actions, reasons = [], []
    for text in lines:
        if action := _ACTION.fullmatch(text):
            if not actions and action['again']:
                return False
            if actions and any(action[key] != actions[0][key] for key in ('writer', 'when', 'peer', 'act')):
                return False
            if action['again'] == 'もう一通' and '電話' in action['act']:
                return False
            actions.append(action)
            reasons.append(None)
        elif reasons and reasons[-1] is None and _purpose(text):
            reasons[-1] = text
        else:
            return False
    if len(actions) == 2:
        return all(reasons) and (bool(actions[-1]['again']) or reasons[0] != reasons[1])
    # Without an explicit count, a rephrased statement is not necessarily
    # another event. Require a repeat marker at each further contact.
    return len(actions) >= 3 and any(reasons) and all(a['again'] for a in actions[1:])


_TOPIC = r'[^「」。、！？!?\s]{1,36}?(?:について|のことで|の件で|を)'
_SAME_TOPIC = re.compile(r'同じ(?:(?:件|用件|こと|話題|内容)(?:で|について|の|を))?')
_NOMINAL = r'(?:[^「」。、！？!?\s]{1,36}の|同じ)(?=相談を受け)'
_ASK = re.compile(
    rf'(?:(?P<writer>{_SELF})[はもが]、?)?(?P<peer>{_PEER})(?P<direction>に|から)も?、?'
    rf'(?P<topic>{_TOPIC}|同じ(?:件|用件|こと|話題|内容)で|{_NOMINAL})相談(?P<verb>した|しました|された|されました|を受けた|を受けました)。')
_ASKED_BY_PEER = re.compile(
    rf'(?P<peer>{_PEER})[がはも]、?(?P<writer>{_SELF})に、?'
    rf'(?P<topic>{_TOPIC}|同じ(?:件|用件|こと|話題|内容)で)相談(?:した|しました)。')
_PIVOT = re.compile(r'(?:その後|そのあと|今度は|次は|次に|それから|続いて|途中から|逆に|反対に|最後に|最後は|もう一度)、?')
_LISTEN = re.compile(r'(?:最後まで|じっくり|黙って|口を挟まずに|意見を言わずに)?'
                     r'(?:話|相談|悩み)を(?:最後まで|じっくり|黙って)?(?:聞|聴)(?:いた|きました)。')
_RESPONSE = re.compile(r'(?:最後まで|じっくり|黙って)?(?:話|相談|悩み)を(?:聞|聴)いてくれ(?:た|ました)。'
                       r'|(?:具体的な)?(?:意見|案|提案|アドバイス)を(?:(?:出し|話し|し)て)?くれ(?:た|ました)。')


def _turn(text):
    ask = _ASK.fullmatch(text)
    if ask:
        if ask['verb'].startswith(('され', 'を受け')) != (ask['direction'] == 'から'):
            return None
        turn = ask.groupdict()
    elif ask := _ASKED_BY_PEER.fullmatch(text):
        turn = dict(ask.groupdict(), direction='から')
    else:
        return None
    if re.search(rf'は|が|と(?:言|聞)|その|あの|この|相談|かもしれ|(?:から|に)(?:も|{_SELF})|だれか|{_PEER}に', ask['topic']):
        return None
    return turn


_TOPIC_RETURN = re.compile(
    rf'(?P<topic>[^、。「」！？!?\s]{{1,36}})の話に戻(?:って|ると|り)、?'
    rf'(?:(?P<writer>{_SELF})[はが]、?)?(?:(?P<peer>{_PEER})(?P<direction>に|から))?'
    r'(?:また|もう一度|再び)?相談(?P<verb>した|しました|された|されました|を受けた|を受けました)。')
_ADVICE = re.compile(r'(?:具体的な)?(?:(?:意見|考え|案)を伝え|提案をし|案を出し)(?:た|ました)。')


def _topic_key(turn):
    return re.sub(r'(?:について|のことで|の件で|を|の)$', '', turn['topic'])


def _resumed_turn(text, history, writer):
    # A repeated topic alone cannot select a person from several
    # conversations. Never create a new peer, subject or turn number.
    m = _TOPIC_RETURN.fullmatch(text)
    if not m or m['writer'] not in (writer, None):
        return None
    direction = 'から' if m['verb'].startswith(('され', 'を受け')) else 'に'
    if m['direction'] not in (direction, None):
        return None
    options = [turn for turn in history[:-1] if _topic_key(turn) == m['topic']
               and turn['direction'] == direction and m['peer'] in (turn['peer'], None)]
    if len(options) == 1 and _topic_key(history[-1]) != m['topic']:
        return options[0]


def _response(text, turn, writer):
    peer = turn['peer']
    if turn['direction'] == 'に':
        return re.fullmatch(rf'{peer}[はが]、?(?:まず)?(?:{writer}の)?(?:{_RESPONSE.pattern})', text)
    subject = re.escape(_topic_key(turn).rsplit('の', 1)[-1])
    return (
        re.fullmatch(rf'(?:{writer}[はが]、?)?(?:まず)?(?:{peer}の)?{_LISTEN.pattern}', text) or
        re.fullmatch(rf'{writer}[はが]、?(?:{peer}には?)?(?:{_ADVICE.pattern})', text)
        or re.fullmatch(rf'{writer}[はが]、?{subject}の案を出した。', text))


_JOINT = re.compile(rf'(?P<writer>{_SELF})は、?(?P<one>{_PEER})と(?P<two>{_PEER})(?P<request>(?:に|から).+)')


def _joint_replies(first, lines):
    # The order in which two people answer need not be the order of
    # their names. Require one explicitly named response for each.
    if len(lines) != 3 or first['one'] == first['two']:
        return ()
    writer = first['writer']
    turn = _turn(first['two'] + first['request'])
    if not turn or _SAME_TOPIC.fullmatch(turn['topic']):
        return ()
    remaining = {first['one'], first['two']}
    for reply in lines[1:]:
        named = [peer for peer in remaining if (
            re.match(rf'{peer}[はが]', reply) if turn['direction'] == 'に'
            else re.match(rf'{writer}[はが]、?{peer}[のに]', reply))]
        if len(named) != 1 or not _response(reply, dict(turn, peer=named[0]), writer):
            return ()
        remaining.remove(named[0])
    return (1, 2)


def exchange_starts(lines):
    """Validate replies against the current peer, not the first one."""
    if not lines:
        return ()
    if joint := _JOINT.fullmatch(lines[0]):
        return _joint_replies(joint, lines)
    first = _turn(lines[0])
    if not first or _SAME_TOPIC.fullmatch(first['topic']):
        return ()
    writer = first['writer']
    if not writer:
        # A subjectless passive start needs the author's own explicit
        # reply before switching contacts.
        reply = re.match(rf'({_SELF})[はが]', lines[1]) if len(lines) > 1 else None
        if first['direction'] != 'から' or not reply or not _response(lines[1], first, reply[1]):
            return ()
        writer = reply[1]

    history, i, starts = [first], 1, []
    while i < len(lines):
        previous = history[-1]
        if _response(lines[i], previous, writer):
            i += 1
            if i == len(lines):
                break
        pivot = _PIVOT.match(lines[i])
        text = lines[i][pivot.end():] if pivot else lines[i]
        following = _turn(text)
        if not following:
            following = _resumed_turn(text, history, writer)
            if not following:
                return ()
        else:
            if following['writer'] not in (writer, None):
                return ()
            same_peer = following['peer'] == previous['peer']
            if _SAME_TOPIC.fullmatch(following['topic']):
                if same_peer or any(_topic_key(t) != _topic_key(first) for t in history):
                    return ()
                following['topic'] = first['topic']
            if same_peer:
                if (previous['direction'] == following['direction']
                        or (not following['writer'] and not pivot)):
                    return ()
            elif (_topic_key(following) != _topic_key(previous)
                    or (not following['writer'] and not pivot
                        and not text.startswith(following['peer'] + following['direction'] + 'も'))):
                return ()
        starts.append(i)
        history.append(following)
        i += 1
    return tuple(starts)


_CHECK = r'(?:見直し|読み返し|確認し|見返し|点検し)(?:た|ました)'
_CHECK_ONCE = re.compile(rf'{_SETTING}(?P<item>[^、。「」！？!?\s]{{1,30}})を(?P<act>{_CHECK})。')
# A single unrelated event can interrupt an account. It stays in
# the excerpt; it cannot introduce another possible writer or contact.
_INTERRUPTION = re.compile(
    r'(?:途中で|その後、|そのあと、|それから、?|いったん|一度)?'
    r'[^「」。、！？!?\s]{1,48}(?:鳴った|届いた|止んだ|降った|沸いた|着いた|'
    r'片付けた|片づけた|洗った|干した|飲んだ|食べた|閉めた|開けた|休んだ|出た)。')
_OTHER_ACTOR = re.compile(rf'{_SELF}|{_PEER}|さん|[「」]|誰|だれ|別の人|代わりに|と言|相談|連絡|話し|'
                          r'電話|メール|LINE|メッセージ|見直し|読み返し|確認し|見返し|点検し|たかった')


def _resumed_action(lines):
    """Keep the entire interruption and return. Never synthesize an ordinal."""
    if len(lines) not in (4, 5):
        return ()
    contact = _ACTION.fullmatch(lines[0])
    head = contact or _CHECK_ONCE.fullmatch(lines[0])
    if not head or (contact and contact['again']):
        return ()
    gap = 2 if _purpose(lines[1]) else 1
    if len(lines) != gap + 3 or not _purpose(lines[-1]):
        return ()
    event = lines[gap]
    if contact:
        target = re.escape(head['peer']) + 'に'
        if '電話' in head['act']:
            event = event.removeprefix(head['peer'] + 'との電話を切って')
        is_message = '電話' not in head['act']
    else:
        if re.search(r'[はがを]|と(?:言|聞)|その|あの', head['item']):
            return ()
        target = re.escape(head['item']) + 'を'
        is_message = False
    if (not _INTERRUPTION.fullmatch(event) or _OTHER_ACTOR.search(event)
            or re.search(r'は|が(?!鳴った|届いた|止んだ|降った|沸いた)', event)):
        return ()
    marker = r'(?:また|もう一度|もう一回|再び' + ('|もう一通' if is_message else '') + ')'
    if not re.fullmatch(
            rf"(?:その後、|そのあと、|それから、?)?(?:{head['writer']}は、?)?"
            rf"(?:{marker}(?:{target})?|{target}{marker}){head['act']}。", lines[gap + 1]):
        return ()
    return gap, gap + 1


def _returned_contact(lines):
    """An explicit return to a series can leave the occurrence unstated."""
    if len(lines) != 3:
        return False
    head = _COUNTED.fullmatch(lines[0])
    other = re.fullmatch(rf'別(?:件|の用件)で(?P<peer>{_PEER})に{_SINGLE}。', lines[1])
    if not head or not other or head['peer'] == other['peer']:
        return False
    count = re.search(rf'({_NUMBER})(?:回|度|通)', lines[0][head.end('peer'):])
    if not count or _number(count[1]) < 2:
        return False
    medium = re.search('電話|メール|メッセージ|LINE', lines[0])[0]
    prefix = f"{head['peer']}への{medium}の話に戻"
    resume = re.fullmatch(re.escape(prefix) + r'(?:ると|って|り)、(.+)', lines[2])
    if not resume or re.search(rf'{_NUMBER}(?:回|度|通)目|最初|最後|初めて|何度目|何回目', resume[1]):
        return False
    action = '電話した' if medium == '電話' else medium + 'を送った'
    if resume[1].startswith(action + 'のは'):
        return _purpose(resume[1][len(action + 'のは'):].removeprefix('、'))
    return resume[1].endswith('た。') and _purpose(resume[1][:-1] + 'からだ。')


def interaction_starts(lines):
    return exchange_starts(lines) or _resumed_action(lines)


def interaction_span(memo, paragraphs, action):
    """Accept exactly one self-contained interaction, with no competing account."""
    from .piece_source import (
        _ACCOUNT_OUTSIDE, _ACCOUNT_RETRACTION, _HIGHLIGHT_START, _OTHER_DECISION, _QUALIFIED_CONTEXT,
    )
    from piece_v2_expression import _DEPENDENT_START

    if (not isinstance(action, str) or _HIGHLIGHT_START.search(memo)
            or _ACCOUNT_RETRACTION.search(memo + '\n' + action) or _OTHER_DECISION.search(memo)):
        return None
    lines = [p for p in paragraphs if p[0].strip()]
    texts = [p[0].strip() for p in lines]
    matches = []
    for start, line in enumerate(texts):
        if not re.match(rf'(?:{_SELF}[はが]|{_PEER}(?:[はが]|から))', line):
            continue
        for end in range(start, min(start + 3, len(lines))):
            if not texts[end].endswith('。'):
                break
            part = ''.join(texts[start:end + 1])
            if len(part) > 420:
                break
            sentences = re.findall(r'[^。]+。', part)
            if ''.join(sentences) == part and (
                    _repeated(sentences) or _returned_contact(sentences) or interaction_starts(sentences)):
                # A reply or a further change of speaker can complete a
                # shorter exchange. Never discard a separate conversation.
                if not matches or matches[-1][1] < end:
                    if matches and matches[-1][0] == start:
                        matches[-1] = (start, end)
                    else:
                        matches.append((start, end))
    if len(matches) != 1:
        return None
    start, end = matches[0]
    review = _REVIEWED.match(texts[start]) or _CHECK_ONCE.match(texts[start])
    for text in [*texts[:start], *texts[end + 1:], action.strip()]:
        if ((review and re.search(r'見直し|読み返し|確認し|見返し|点検し', text))
                or _DEPENDENT_START.match(text) or _OTHER_DECISION.search(text)
                or _ACCOUNT_OUTSIDE.search(text) or _QUALIFIED_CONTEXT.search(text)
                or re.search(r'話に戻|相談|電話|メール|LINE|メッセージ|時点|(?:話|悩み)を[聴聞]|から(?:だ|です)。|'
                             r'助言|アドバイス|提案|(?:意見|案)を|返事|返答|取り違え|架空|空想|(?:台本|練習|例)だ|ただし|'
                             r'訂正|実際[には]|本当は|ていな|なかった|ていません|日記の|の話|の理由|'
                             r'[一二三四五六七八九十0-9０-９](?:通|回|度)目|(?:書い|話し|聞い)たのは', text)):
            return None
    return lines[start].start(), lines[end].end()


_COUNT_MARKER = re.compile(
    rf'(?<![0-9０-９一二三四五六七八九十 ]) ?(?P<number>{_NUMBER}) ?(?P<unit>回|度|通)'
    r'(?=目|相談|電話|メール|メッセージ|LINE|送|かけ|確認|見直|見返|読み返|点検|は|も|だけ|、|。)')


def _count_spelling(text, literal):
    """Align only equal counts. Never copy prose, invent a number or fix a wrong unit."""
    wanted = list(_COUNT_MARKER.finditer(literal))
    found = list(_COUNT_MARKER.finditer(text))
    if len(wanted) != len(found):
        return text
    output, start = [], 0
    for original, actual in zip(wanted, found):
        if (_number(original['number']) != _number(actual['number'])
                or original['unit'] != actual['unit']):
            return text
        output.extend((text[start:actual.start()], original[0]))
        start = actual.end()
    return ''.join(output) + text[start:]


def received_interaction_fields(material, slots, fields):
    """Unpack a complete, exact numbered account before normal Piece validation."""
    from .piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    control = material['control']
    if (control.get('realization_profile') != MODEL_MEMO_SELECTION_PROFILE
            or control.get('source_stage') != 'normal_observation'
            or control.get('requested_format') not in (None, 'short_essay')
            or 'layout_fit_max_characters' in control or control.get('original_memo_only')
            or len(material['sources']) != 1 or not slots):
        return fields
    source = material['sources'][0]
    original = source.get('original')
    if (not isinstance(original, dict) or source.get('role') != 'ORIGINAL_INPUT'
            or source.get('source_id') != original.get('id') or not isinstance(original.get('memo'), str)):
        return fields
    memo = original['memo']
    for key, slot in slots.items():
        if (slot.get('field_path') != 'memo' or slot.get('source_id') != source.get('source_id')
                or type(fields[key]) is not str
                or memo[slot['scalar_start']:slot['scalar_end']] != slot['literal']):
            return fields
    literal = {key: slot['literal'] for key, slot in slots.items()}
    if fields == literal or not any(_number(m['number']) >= 3 for text in literal.values()
                                    for m in _COUNT_MARKER.finditer(text)):
        return fields
    # A colon is a separator only if the first slot already contains both
    # entire paragraphs in order, including both final stops and no edits.
    if (control.get('long_memo_selection') and tuple(slots) == ('memo_0', 'memo_1')
            and fields['memo_1'] in (':', ': ') and fields['memo_0'] == literal['memo_0'] + literal['memo_1']
            and _repeated(re.findall(r'[^。]+。', fields['memo_0']))
            and memo[slots['memo_0']['scalar_end']:slots['memo_1']['scalar_start']] in ('\n', '\r\n')):
        cut = len(literal['memo_0'])
        return {'memo_0': fields['memo_0'][:cut], 'memo_1': fields['memo_0'][cut:]}
    account = ''.join(literal.values())
    if not re.search(r'電話|メール|メッセージ|LINE|見直し|読み返し|確認し|見返し|点検し', account):
        from .piece_consultation_episode import _revision
        sentences = re.findall(r'[^。]+。', account)
        if (not control.get('long_memo_selection') or '回相談' not in account
                or ''.join(sentences) != account or not _revision(sentences)):
            return fields
    aligned = {key: _count_spelling(text, literal[key]) for key, text in fields.items()}
    return aligned if aligned == literal else fields
