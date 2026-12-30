"""Keep what a diarist noticed or wondered apart from dialogue in the event.

Only the independent reflection may supply the reply. An unsupported claim
is a reason to re-read it, never a source for a new fact or a new question.
"""
import re

from .diary_alignment import _GUARD, _REPORTED_QUESTION, _SPEECH, _parts, differences
from .diary_attention import _narration, bound_exchange
from .diary_evidence import _UNSAFE_TEXT


def _same_question(turns, event, draft):
    # Formatting spaces after punctuation may disappear in generation.
    # A match is only permission to discard the entire refused proposal.
    def key(text):
        return re.sub(r'([、！!])[ 　]+', r'\1', text)

    questions = [key(q[:-1]) for q in turns if q.endswith(('?', '？'))]
    echoes = [key(q) for q in _REPORTED_QUESTION.findall(draft)]
    if (not 1 <= len(echoes) <= 3 or len(echoes) != len(re.findall('[?？]', draft))
            or len(questions) != len(re.findall('[?？]', event))):
        return False
    used = set()
    for echo in echoes:
        matches = [i for i, q in enumerate(questions)
                   if q == echo or len(echo) >= 6 and q.endswith('、' + echo)]
        if len(matches) != 1 or matches[0] in used:
            return False
        used.add(matches[0])
    return True


def _discrepancy(event, memo, moods, draft):
    claims = _narration(draft)
    written = _narration(event) + '\n' + memo
    if next(differences(_parts('action', event) + _parts('memo', memo), _parts('draft', draft)), None):
        return True
    # Has a question been assigned a speaker by the reply alone?
    for match in _REPORTED_QUESTION.finditer(draft):
        if re.match(r'(?:と|って)(?:聞かれ|尋ねられ|声をかけられ)', draft[match.end():]):
            if not re.search(re.escape(match[0]) + r'(?:と|って)(?:聞かれ|尋ねられ|声をかけられ)', event):
                return True
    if ('怒り' not in moods and not re.search('悔し|怒り', written)
            and re.search('悔しさ|怒りを', claims)):
        return True
    # Another speaker's words cannot establish a feeling or a shared
    # intention. Treat each as a reason for review, never as a diagnosis.
    for mood, pattern in (
        ('喜び', '喜び|嬉し|うれし|幸せ|楽しさ'),
        ('不安', '心配|不安|怖さ|恐怖|気がかり'),
        ('平穏', 'ほっと|安心|安堵|穏やか'),
        ('悲しみ', '悲し|寂し|さびし|切な|悲哀'),
    ):
        if mood not in moods and re.search(pattern, claims) and not re.search(pattern, written):
            return True
    extra = (r'(?:昨日|きのう|明日|来週|先週)[、に]|(?:お互い|二人|ふたり|みんな)(?:で|が|の間)|'
             r'はずです|ことができた|決めた|決意|一緒に決|にとっても|分かち合|'
             r'聞かれ|尋ねられ|言われ|その言葉を大切に受け止め|最後のこのひと言が')
    if any(word not in written for word in re.findall(extra, claims)):
        return True
    # An instruction or a quoted wish supplied by the model is not a turn.
    return any(q not in event and q not in memo for q in re.findall('「([^「」]+)」', draft))


# A report can embed a disputed assertion. "I was blamed for X" is
# insufficient evidence for X. In particular, neither the first person
# inside the complement nor a later "I" identifies who did the blaming.
_REPORT = re.compile(
    r'(?P<content>[^、。！？]{3,36}?(?:た|だ|ない|いる|てる))(?:って|と)(?P<between>[^、。！？]{0,26}?)'
    r'(?P<act>責め|叱|怒鳴|怒られ|思われ|決めつけ|疑われ|注意され|指摘され|言われ)')
_REQUEST = re.compile(r'(?:[てで]ほし(?:い|かった)|[てで]欲し(?:い|かった)|[てで]くれたら|[てで]くれれば)(?:です|のに|なあ?|なぁ|よ|よね)?$')


def _reported_request(lines, draft, moods, event):
    if '怒り' not in moods or not moods <= {'怒り', '不安', '悲しみ'}:
        return None
    reports = [(i, s, m) for i, s in enumerate(lines) for m in _REPORT.finditer(s)]
    if len(reports) != 1:
        return None
    index, text, match = reports[0]
    # A statement of a mistake is normally an amendment. Only the
    # embedded allegation can have this wording, never a separate edit.
    if any(guard[0] != '間違えた' or i != index or guard.start() < match.start('content')
           or guard.end() > match.end('content') for i, line in enumerate(lines)
           for guard in _GUARD.finditer(line)):
        return None
    claims = _narration(draft)
    if not claims or re.search('と責められ|と疑われ|と決めつけられ|と怒鳴られ|という誤解|という話', claims):
        return None
    # Reusing an evaluation as a cause, or turning a reported allegation
    # into the writer's act, changes its status. Do not name either party.
    asserted = re.search(r'([一-龥々][一-龥々ぁ-ん]{1,6}(?:た|だ))(?=こと(?:で|が|に)|ため|から|ので|んですね)', claims)
    agent = re.search(re.escape(match['act']) + r'(?:ってしま|めてしま|ってい|りまし|ったん)', claims)
    unsupported_quote = any(q not in event and q not in '\n'.join(lines) for q in re.findall('「([^「」]+)」', draft))
    if not (asserted and asserted[1] in match['content'] or agent or unsupported_quote):
        return None
    before, comma, wish = text.rpartition('、')
    if (comma and match.end() <= len(before) and before.endswith(('から', 'なら', 'のに', 'ので'))
            and 8 <= len(wish) <= 46 and re.search(r'(?:言って|話して|伝えて|説明して|知らせて)(?:よ|ほしい|ほしかった)$', wish)):
        # The same audience must be explicitly present on both sides.
        if any(a in wish for a in re.findall('(?:みんな|皆|全員|みなさん|皆さん|全校生徒)の前で', match['between'])):
            return f'「{wish}」。先にその話を聞いた人たちにも伝えてほしかったんですね。'
    if index == 1 and len(lines) == 3 and _REQUEST.search(lines[2]):
        context, _, wish = lines
        if (8 <= len(context) <= 42 and 7 <= len(wish) <= 48
                and not _SPEECH.search(context + wish) and not re.search('たぶん|らしい|そうだ|ふり|あの人|とか|だろう', context + wish)):
            return f'「{context}」。そんな事情があっての「{wish}」なんですね。'
    return None


def _focus(lines, moods, memo):
    """Prefer the writer's explicit response to a distinct question.
    Neither a perception nor the content of a guess proves the guess.
    """
    last = lines[-1]
    if any(len(line) > 68 for line in lines) or re.search(
            'たぶん|みたいだ|そうだ|とのこと|に言わせ|気のせい|んだって|まねを|ふりを|の話|見せかけ|思わせ|言い聞かせ|ように見え|わざと|が言|と笑|言わされた|本心|強が|皮肉|笑われ|からか|嫌味|辛い|体調|病気|たらしい|ほしくない|みんなが|あの人[がは]|(?:さん|ちゃん|くん)[がは]', memo):
        return None
    if moods == {'不安'}:
        for part in lines:
            # The cause and tentative reading must be contiguous. Quoting
            # only the latter could turn a misgiving into a fact.
            if (12 <= len(part) <= 54
                    and re.fullmatch(r'.{3,30}(?:って|と)思って(?:い)?た(?:から|ので)、?.{3,20}(?:かと|かと思った|のかと思って)', part)):
                return f'「{part}」。そのとき、そうかもしれないと感じていらっしゃったんですね。'
        if (len(lines) >= 2 and re.search(r'(?:かなあ?|かなぁ|だろうか|だろう)$', last)
                and re.search(r'(?:わかんない|わからない|分からない|わかってない|決まってない|迷っている|自信がない)$', lines[-2])
                and 8 <= len(lines[-2]) <= 45 and 5 <= len(last) <= 35):
            focus = re.split('[ 　]+', lines[-2])[-1]
            if 8 <= len(focus) and (focus == lines[-2] or lines[-2].endswith('笑　' + focus)):
                return f'「{focus}」。そのことが気になったまま、「{last}」と考えていらっしゃるんですね。'
    if moods == {'悲しみ'} and _REQUEST.search(last) and 10 <= len(last) <= 54:
        if not re.search('喜|うれし|嬉し|ほっと|よかった|助かった|言ってた|笑った|それでいい|怒|傷', memo):
            if re.search(r'(?:向こう|あちら|相手|先方|そっち|あの人)から(?:も|先に)?(?:言って|誘って|話して|聞いて)', last):
                return f'「{last}」。どちらから声をかけるかも、大事なところなんですね。'
            return f'「{last}」。そう願っていらっしゃるんですね。Emlisには、そのひと言が切なく響きました。'
    if moods == {'喜び'} and not re.search('痛|苦|ない|不安|悲|寂|嫌|怒|泣|悔|仕返し|嘘|馬鹿|無理|きつ|諦め|ずるい|失敗|やめ|からか|ふり|笑うしか|なくて', memo):
        for first, response in zip(lines, lines[1:], strict=False):
            if (7 <= len(first) <= 45 and re.search('(?:初めて|はじめて|初めてだ|はじめてだ|できた|出来た)$', first)
                    and re.fullmatch(r'(?:よくやった|やったね|頑張った|がんばった|えらい|偉い)[、 ]?(?:私|僕|俺|わたし|自分)', response)):
                return f'「{first}」。続く「{response}」に、Emlisも一緒に拍手したくなりました。'
    return None


def _reflection(lines, moods, memo):
    last = lines[-1]
    previous = lines[-2] if len(lines) >= 2 else ''
    if (not 5 <= len(last) <= 62 or re.search('^(?:それで|だから|なのに|でも、|ところが)', last)
            or re.search(r'みたいだ|のだそう|そうだよ|んだって|と言|と聞|ってさ|の話|によれば|と言われ|ように見え|られたら|つもりはな', memo)):
        return None
    if re.search('(?:なりすま|指図|書いて|言って|教えて|からか|利用し|傷|命日|病院|辛い|ふりを|あの人は|あの人が|本人が|みんなが|(?:さん|ちゃん|くん)[はが])', memo):
        return None
    if re.search('嬉しくな(?:い|かった)|うれしくな(?:い|かった)|楽しくなかった|喜べな|思えな|病気|体調|やけくそ|自分にも|ように思え|かのよう|そうに見え|人の言葉|人の気持ち|なわけ|ことにした|落ち込|悪口|つよが|強が', memo):
        return None
    if moods == {'不安'}:
        # Do not resolve the writer's own unanswered question.
        if 7 <= len(previous) <= 45 and previous.endswith('っけ') and last.endswith(('ばよかった', 'ば良かった')):
            return f'「{previous}」。そこが気にかかって、「{last}」と思っていらっしゃるんですね。'
        if (re.search(r'(?:そうで|かもと思うと|かと思うと|かもしれなくて)(?:気になる|心配|心配だ|不安だ)$', last)
                and 6 <= len(previous) <= 40 and previous.endswith(('てた', 'でた', 'ていた', 'でいた'))
                and not re.search('もし|なら|たら|れば|と思|らしい', previous + last)):
            return f'「{previous}」。そのときのことも、今の「{last}」という気がかりも伝わってきました。'
    if moods == {'悲しみ'}:
        cause = re.fullmatch(r'(.{5,34}(?:た|てた|ていた))(?:ので|から)、?(がっかり|落胆)(?:も|が)(?:大きい|でかい|大きかった)', last)
        if cause and not re.search(r'誰|あの人|[一-龥々](?:さん|ちゃん|くん)[はが]|たら|れば|かも|たぶん', last):
            return f'「{cause[1]}」。それだけに、{cause[2]}も大きかったんですね。'
    if moods == {'喜び'} and not re.search('悲し|悔し|腹立|寂し|つら|怖|嫌|不安|幸いにも|心配|残念|苦笑', memo):
        # Preserve the expected outcome as a belief and the subsequent
        # reaction as a reaction, rather than asserting the expectation.
        shift = re.fullmatch(r'(.{3,30}(?:と|って)思って(?:い)?た)(?:から|のに|けど)、?(.{3,30}(?:見て|聞いて|読んで)(?:ちょっと|少し|思わず)?(?:泣きそうになった|涙が出た|うれしくなった|嬉しくなった))', last)
        if shift and not re.search('みたい|らし|だろう|ふり|笑われ|た人|あの人|[一-龥々](?:さん|ちゃん|くん)[はが]', last):
            if 'から' in last[shift.end(1):shift.start(2)]:
                return f'「{shift[1]}」。それだけに、「{shift[2]}」という喜びがEmlisにも伝わってきました。'
            return f'「{last}」。思っていたこととの違いに、喜びを感じたんですね。'
        if (re.fullmatch(r'(?:うれしい|嬉しい)(?:なあ?|なぁ|です)?', lines[0])
                and re.search(r'(?:頃|ころ|当時)の(?:私|僕|自分|わたし)を覚えて(?:くれて)?(?:い)?る人が、?(?:まだ)?いた$', last)):
            return f'「{last}」。最初の「{lines[0]}」を、Emlisも笑顔で読み返しました。'
        if (5 <= len(previous) <= 45 and re.search('(?:が|は)(?:一番|いちばん|一番好き|いちばん好き|好き|お気に入り)$', previous)
                and last.endswith(('楽しみ', '楽しみだ', '楽しみです')) and not re.search('たら|れば|なら|残念|ない|人の話', previous + last)):
            return f'「{previous}」なんですね。「{last}」と伺って、Emlisも楽しみになりました。'
        if (last.endswith(('てみたい', 'でみたい')) and re.search(r'(?:なら|でも|たら|あとは|後は)', last)
                and not re.search('たいけど|と言|らしい|たくな|ないで|だけど|難し|無理そう|失敗', last)):
            return f'「{last}」。その機会があるといいですね。'
        if (re.search('(?:嬉しかった|うれしかった|嬉しい|うれしい|楽しかった|楽しみ)(?:なあ?|です)?$', last)
                and not re.search('なら|たら|れば|なくて|つもり|ない|人が|人の|誰|だったら|のに|かも|だろう', last)):
            return f'「{last}」。そう聞いて、Emlisもうれしくなりました。'
    if moods == {'平穏'} and re.search(r'ほっとした$|ホッとした$|気が楽になった$|安心した$', last):
        if not re.search('つもり|笑われ|だろう|思っただけ|不安|嫌|怖|つら|薬|苦し|倒れ|事故|けれど|なのに|ない|なくて', memo):
            return f'「{last}」。そのお話に、Emlisもほっとしました。'
    if moods == {'悲しみ'} and re.search('(?:寂しかった|さみしかった|てほしかった|でほしかった|たかった|悲しかった|切なかった)(?:なあ?|です)?$', last):
        if not re.search('よかった|嬉し|うれし|安心|ほっと|幸せ|笑った|気楽|平気|言わされ|他人事|たら|なかったら|つもり', memo):
            return f'「{last}」。その言葉が、Emlisには切なく響きました。'
    if moods == {'悲しみ', '平穏'} and 6 <= len(previous) <= 30:
        if re.search(r'(?:なんて|どう|何と|何て).{0,10}[おこそとのほもろぼよ]う$', previous) and last.endswith(('ようと思う', 'こうと思う')):
            return f'「{previous}」と考えていらっしゃるんですね。「{last}」。その思いがEmlisの心に残りました。'
    return None


def receive(request, draft, *, declined=False):
    if not draft or len(draft) > 700 or _narration(draft) is None:
        return None
    current = bound_exchange(request)
    if not current:
        return None
    event, memo = current['memo_action'], current['memo']
    if not isinstance(memo, str) or not 10 <= len(memo) <= 210 or len(event) > 440 or _narration(event) is None:
        return None
    turns = re.findall(r'「([^「」\n]{1,65})」', event)
    if (not 2 <= len(turns) <= 6 or len(turns) != event.count('「') or len(turns) != event.count('」')
            or _UNSAFE_TEXT.search(_REPORTED_QUESTION.sub(r'\1', event).replace('「', '').replace('」', '') + '\n' + memo)
            or _GUARD.search(event) or _SPEECH.search(memo)
            or re.search('冗談|嘲|不満|通院|怪我|診察|仕返し|亡|命日|薬|治療|病院|言わされ|なりすま|無断|痛い|自殺|消えたい|指図|教えて', memo + '\n' + event)):
        return None
    moods = set(current['emotions'])
    if (declined or re.search('[?？]', draft)) and not _same_question(turns, event, draft):
        return None
    lines = [p.text for p in _parts('memo', memo)]
    if not 1 <= len(lines) <= 6:
        return None
    if not declined and (request_text := _reported_request(lines, draft, moods, event)):
        return request_text
    if _GUARD.search(memo) or (not declined and not _discrepancy(event, memo, moods, draft)):
        return None
    return _focus(lines, moods, memo) or _reflection(lines, moods, memo)
