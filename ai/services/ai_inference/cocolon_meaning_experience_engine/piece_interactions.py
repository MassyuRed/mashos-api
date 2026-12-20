"""Read one complete exchange in a saved diary without rearranging it."""
import re


_SELF = r'(?:私|わたし|僕|ぼく|俺|おれ)'
_PEER = (r'(?:親友|友達|友だち|友人|同僚|上司|先輩|後輩|部下|先生|同級生|同期|'
         r'父|母|祖父|祖母|兄|姉|弟|妹|息子|娘|夫|妻|叔父|叔母|伯父|伯母|いとこ)')
_TIME = (r'(?:今朝|今夜|昨夜|朝|午前中|午前|午後|昼休み|昼|夕方|夜|仕事帰り|帰り|'
         r'(?:午前|午後)?[0-9０-９一二三四五六七八九十]{1,3}時(?:半|ごろ|頃)?)')
_START = rf'(?P<writer>{_SELF})は、?(?P<when>{_TIME})(?:に|、|には|にも)?、?(?P<peer>{_PEER})に'
_CALL = r'電話(?:をかけ|し)(?:た|ました)'
_NOTE = r'(?:メール|メッセージ|LINE)を'
_SEND = r'送(?:った|りました)'
_TWICE = r'[二2２](?:回|度)'
_SINGLE = rf'(?:{_CALL}|{_NOTE}{_SEND})'
_COUNTED = re.compile(
    rf'{_START}(?:{_TWICE}{_CALL}|電話を{_TWICE}かけ(?:た|ました)|'
    rf'{_NOTE}(?:{_TWICE}|[二2２]通){_SEND}|(?:{_TWICE}|[二2２]通){_NOTE}{_SEND})。')
_ORDERED = re.compile(r'(?P<order>[一二12１２])(?P<unit>度|回|通)目(?:に|の連絡)?は、?(?P<why>.+)')
_ACTION = re.compile(
    rf'{_START}(?P<again>もう一度|もう一回|もう一通|再び|また)?(?P<act>{_SINGLE})。')
_WHY = re.compile(r'[^。、「」！？!?\s]{2,76}た(?:かった|くなかった)から(?:だ|です)。')


def _purpose(text):
    from piece_v2_expression import _REFERENCE
    return (_WHY.fullmatch(text) is not None and not _REFERENCE.search(text)
            and not re.search(r'と(?:言|聞い|話し)|かもしれ|ようだ|[はが]|(?:父|母|兄|姉|妹|弟|友人|同僚)も', text))


def _repeated(lines):
    if len(lines) == 3 and (head := _COUNTED.fullmatch(lines[0])):
        first, second = (_ORDERED.fullmatch(s) for s in lines[1:])
        if not first or not second or first['unit'] != second['unit']:
            return False
        if (first['unit'] == '通') != ('通' in head[0]):
            return False
        # Keep the written order, even when the second call is explained first.
        return ({'一' if m['order'] in '一1１' else '二' for m in (first, second)} == {'一', '二'}
                and all(_purpose(m['why']) for m in (first, second)))
    if len(lines) == 4 and all(_purpose(s) for s in lines[1::2]):
        a, b = (_ACTION.fullmatch(s) for s in lines[::2])
        return (a is not None and b is not None and not a['again']
                and (b['again'] is not None or lines[1] != lines[3])
                and not (b['again'] == 'もう一通' and '電話' in a['act'])
                and all(a[key] == b[key] for key in ('writer', 'when', 'peer', 'act')))
    return False


_TOPIC = r'[^「」。、！？!?\s]{1,36}?(?:について|のことで|の件で|を)'
_ASK = re.compile(
    rf'(?:(?P<writer>{_SELF})[はもが]、?)?(?P<peer>{_PEER})(?P<direction>に|から)も?、?'
    rf'(?P<topic>{_TOPIC})相談(?P<verb>した|しました|された|されました)。')
_ASKED_BY_PEER = re.compile(
    rf'(?P<peer>{_PEER})[がはも]、?(?P<writer>{_SELF})に、?'
    rf'(?P<topic>{_TOPIC})相談(?:した|しました)。')
_PIVOT = re.compile(r'(?:その後|そのあと|今度は|次は|続いて|途中から|逆に|反対に)、?')
_LISTEN = re.compile(r'(?:最後まで|じっくり|黙って|口を挟まずに|意見を言わずに)?'
                     r'(?:話|相談|悩み)を(?:聞|聴)(?:いた|きました)。')
_RESPONSE = re.compile(r'(?:最後まで|じっくり|黙って)?(?:話|相談|悩み)を(?:聞|聴)いてくれ(?:た|ました)。'
                       r'|(?:具体的な)?(?:意見|案|提案|アドバイス)を(?:(?:出し|話し|し)て)?くれ(?:た|ました)。')


def _turn(text):
    ask = _ASK.fullmatch(text)
    if ask:
        if ask['verb'].startswith('され') != (ask['direction'] == 'から'):
            return None
        turn = ask.groupdict()
    elif ask := _ASKED_BY_PEER.fullmatch(text):
        turn = dict(ask.groupdict(), direction='から')
    else:
        return None
    if re.search(rf'は|が|と(?:言|聞)|その|あの|この|相談|かもしれ|(?:から|に)(?:も|{_SELF})|だれか|{_PEER}に', ask['topic']):
        return None
    return turn


def exchanged_turn(lines):
    """Return the index of the second consultation, or None for ambiguous turns."""
    if not 2 <= len(lines) <= 4:
        return None
    first = _turn(lines[0])
    if not first or not first['writer']:
        return None
    writer, peer = first['writer'], first['peer']

    def response(text, turn):
        if turn['direction'] == 'に':
            who, other, predicate = peer, writer, _RESPONSE
        else:
            who, other, predicate = writer, peer, _LISTEN
        return re.fullmatch(rf'{who}[はが]、?(?:まず)?(?:{other}の)?(?:{predicate.pattern})', text)

    i = 2 if response(lines[1], first) else 1
    if i >= len(lines) or len(lines) > i + 2:
        return None
    pivot = _PIVOT.match(lines[i])
    second = _turn(lines[i][pivot.end():] if pivot else lines[i])
    if (not second or second['writer'] not in (writer, None) or second['peer'] != peer
            or first['direction'] == second['direction']
            or (not second['writer'] and not pivot)):
        return None
    if len(lines) == i + 2 and not response(lines[-1], second):
        return None
    return i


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
        if not re.match(rf'(?:{_SELF}|{_PEER})[はが]', line):
            continue
        for end in range(start, min(start + 3, len(lines))):
            if not texts[end].endswith('。'):
                break
            part = ''.join(texts[start:end + 1])
            if len(part) > 420:
                break
            sentences = re.findall(r'[^。]+。', part)
            if (''.join(sentences) == part and (_repeated(sentences)
                    or exchanged_turn(sentences) is not None)):
                # A separate reply can complete an otherwise valid pair.
                # Prefer the full exchange. A separate competing pair is ambiguous.
                if matches and matches[-1][0] == start:
                    matches[-1] = (start, end)
                else:
                    matches.append((start, end))
    if len(matches) != 1:
        return None
    start, end = matches[0]
    for text in [*texts[:start], *texts[end + 1:], action.strip()]:
        if (_DEPENDENT_START.match(text) or _OTHER_DECISION.search(text)
                or _ACCOUNT_OUTSIDE.search(text) or _QUALIFIED_CONTEXT.search(text)
                or re.search(r'相談|電話|メール|LINE|メッセージ|時点|(?:話|悩み)を[聴聞]|から(?:だ|です)。|'
                             r'助言|アドバイス|提案|(?:意見|案)を|返事|返答|取り違え|架空|空想|(?:台本|練習|例)だ|ただし|'
                             r'訂正|実際[には]|本当は|ていな|なかった|ていません|日記の|の話|の理由|'
                             r'[一二12１２](?:通|回|度)目|(?:書い|話し|聞い)たのは', text)):
            return None
    return lines[start].start(), lines[end].end()
