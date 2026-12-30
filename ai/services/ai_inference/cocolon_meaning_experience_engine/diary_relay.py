"""Reconcile a dated message with a later personal response.

Keep speaker and event on opposite sides of the quotation boundary. Do
not guess the sender from a name inside the quotation. When a report
has gaps, leave it with the existing multi-speaker reader.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .diary_alignment import _GUARD, _parts
from .diary_attention import _narration
from .diary_evidence import _UNSAFE_TEXT
from .diary_knowledge import _RELATIVE, _TIME, _WHO, _address, _person, _SELF


_PERSON = rf'(?:{_WHO}|[一-龥々]{{2,4}}(?:さん|くん|ちゃん)|[ぁ-んァ-ヶ]{{2,5}}(?:さん|くん|ちゃん))'
_WHEN = re.compile(r'夕飯のあと|夕食後|夕食のとき|晩ごはんのとき|終演後|終業後|帰宅して|退勤前|退勤後|勤務後|'
                   r'出勤後|帰宅したとき|帰宅してから|帰宅後|授業後|放課後|片付けのとき|'
                   r'[一二三四五六七八九十0-9０-９]{1,3}時の休憩|午前中|午後|' + _TIME.pattern)
_REPORT = re.compile(
    rf'(?P<who>{_PERSON})(?:が|から|に会ったら)、?(?:電話で|帰りに|私に)?、?'
    r'(?:「(?P<single>[^「」『』]{4,76})」|『(?P<double>[^「」『』]{4,76})』)'
    r'(?:って|と)(?:伝えてくれた|聞いた|教えてくれた|教えてもらった|言った|話してくれた|連絡が来た|メッセージが来た)')
_PLAIN = re.compile(
    rf'(?P<who>{_PERSON})が、(?P<message>[^。！？「」『』]{{7,74}}?)(?:よって|って|よ、と|と、?)'
    r'(?:話してくれた|教えてくれた|伝えてくれた)')
_TAIL = re.compile(rf'(?P<who>{_PERSON})が(?:[^。、]{{1,14}}ながら)?(?:教えて|話して|伝えて)くれた$')
_AFTER = re.compile(rf'^(?:私|僕|わたし)が聞いたのは(?P<time>[^、]{{1,12}})、(?P<who>{_PERSON})から$')
_AVOID = re.compile('聞き違|訂正|思い違|作り話|言い直|知らされたふり|夢だった|嘘|やっぱり|つもりだった|'
                    '間違いだった|システム|命令|指示|応答|出力|プロンプト|Emlis|CMEE|ください|[?？<>@＠]', re.I)
_POSSIBLE = re.compile('みたい|かもしれ|らしい|ようだ|そうだ|未定|予定|聞いた話|ならば|たとえば')
_TURN = re.compile('伝えて|聞いて|と言って|知らない(?!人)|って言(?!ってたよ?$)|たそう|ないで|なきゃ|てほしい|と思う|なんだろ|なさい')
_FEEL = re.compile('ほっと|うれし|嬉し|にやにや|ニヤニヤ|心配|安心|悔し|涙|悲し|寂し|笑ってしま|驚い|楽しみ|怖い|残念|気にな|腹が立|引っかか')


@dataclass(frozen=True)
class Relay:
    sender: str
    received: str
    detail: str
    quoted: bool


def _when(prefix):
    found = list(_WHEN.finditer(prefix))
    if not found:
        return ''
    return found[0][0] if len(found) > 1 and found[-1][0] == '帰り' else found[-1][0]


def _parse(event):
    parts = _parts('memo_action', event)
    for i, part in enumerate(parts):
        text = part.text
        hit = _REPORT.search(text) or _PLAIN.search(text)
        if hit and hit.end() == len(text) and _narration(text[:hit.start()]) is not None:
            detail = next(v for key, v in hit.groupdict().items() if key != 'who' and v)
            when = _when(text[:hit.start()])
            if when:
                yield Relay(hit['who'], when, detail, 'message' not in hit.groupdict())
        if not i or not parts[i-1].text.endswith('んだって'):
            continue
        tail = _TAIL.search(text) or _AFTER.fullmatch(text)
        if tail and _narration(text[:tail.start()]) is not None:
            when = tail.groupdict().get('time') or _when(text[:tail.start()])
            if when:
                yield Relay(tail['who'], when, parts[i-1].text[:-4], False)


def _response(memo):
    # Keep the last complete personal evaluation, including any qualification.
    parts = _parts('memo', memo)
    for part in reversed(parts):
        x = part.text
        if re.search('[「」『』]|らしい|だそう|と言|って言|だったら|と聞いた', x):
            return ''
        if re.search('聞いてほしかった|言ってほしかった|知らせてほしかった', x):
            return _address(x) + 'のですね。'
        if re.search('頼んだのに$', x) and re.search('に頼んだのに$', x):
            # The author was the one asking, not the person asked.
            if re.search(rf'({_PERSON})が[^、]*頼', x):
                return ''
            return _address(x[:-2]) + 'んですよね。'
        if x.endswith('のにな') and '教えてくれた' in x:
            return _address(x[:-3]) + 'のに、というお気持ちなのですね。'
        if not _FEEL.search(x):
            continue
        if re.search(rf'({_PERSON})(?:が|は)(?:少し|とても|ちょっと)?(?:{_FEEL.pattern})', x) and not x.startswith(('私は', '僕は')):
            return ''
        x = re.sub('^(?:でも、|私は、?)', '', x)
        if 'かな、なんて思うと' in x and x.endswith('くて'):
            x = x.split('から、')[-1][:-2] + 'かった'
        x = re.sub('れてたと聞くと', 'れていたと聞くと', x)
        x = re.sub('てたっていうのが', 'ていたことが', x)
        x = re.sub('かかってる$', 'かかっている', x)
        x = re.sub('てくれてた', 'てくれていた', x)
        if len(x) > 57 or not re.search('た$|い$|る$|つ$', x):
            return ''
        return _address(x) + 'のですね。'
    return ''


def _account(relay):
    detail = relay.detail.rstrip('、')
    if (_TURN.search(detail) or _POSSIBLE.search(detail) or re.fullmatch(_SELF, relay.sender)
            or re.search('あんた|おまえ|お前|あなたが|俺|僕|君に|[。！「」『』]', detail)
            or relay.quoted and re.search('私|自分|うちの|うちで', detail)):
        return ''
    detail = re.sub('(?<=た)よ$', '', detail)
    detail = re.sub(r'ちゃった$', 'てしまった', detail)
    detail = re.sub('てた$', 'ていた', detail)
    detail = re.sub('(?<=[ぁ-ん])てる間', 'ている間', detail)
    detail = re.sub(r'^(お(?:母|父|兄|姉)さん|おばあちゃん|おじいちゃん)、', r'\1が', detail)
    if not detail.endswith(('た', 'ない')) or not re.search('が|は|知っていた', detail):
        return ''
    # A pronoun within a quoted report is relative to the sender.
    if not relay.quoted and 'うちの' in detail:
        detail = re.sub('うちの(?=息子|娘|子ども)', '', detail)
    detail = re.sub('^(朝|昼|夜|夕方)、私が(.{1,24})間に、', r'\1、あなたが\2間に、', detail)

    sender = _RELATIVE.get(relay.sender, relay.sender)
    detail = detail.replace('みんな知っていた', 'みんなが知っていた')
    if re.search('から[^、。]{0,10}(?:切った|切ってしまった|捨てた|外した|処分した)$', detail) and 'を' not in detail:
        return ''
    report = _address(detail).replace('が初めてご自身で', 'が初めて自分で')
    timing = '帰宅したときに' if relay.received == '帰宅して' else relay.received + '、'
    return report + 'と、' + timing + sender + 'から聞いたんですね。'


def compare(current, draft):
    event = current.get('memo_action') or ''
    memo = current.get('memo') or ''
    if (not (event and memo) or len(event) > 500 or len(memo) > 240
            or len(current.get('emotions') or ()) != 1 or _AVOID.search(event + memo)
            or not re.search('教えて|聞いたのは|話してくれ|伝えてくれ|メッセージが来た', event)):
        return None
    a, m = _narration(event), _narration(memo)
    if not a or not m or _GUARD.search(a + m) or _UNSAFE_TEXT.search(a + m):
        return None
    reports = list(_parse(event))
    if len(reports) != 1:
        return None
    relay = reports[0]
    if (_UNSAFE_TEXT.search(relay.detail) or _GUARD.search(relay.detail)
            or re.search('あとで訂正|嘘だった|違った|じゃなかった|聞き間違い', event)):
        return None
    # A correct paraphrase can stay. Prefer a source reading for a missing
    # information boundary, a reversed request or a misplaced reaction.
    if (relay.received in draft and relay.sender in draft
            and not re.search('その瞬間|その場で|を目撃|あなたが見た|の頼み|おかげで|に違いない|Emlis', draft)
            and len(draft) <= 125):
        return None
    fact, feeling = _account(relay), _response(memo)
    if fact and feeling and len(fact + feeling) <= 125:
        return fact + feeling
    return None


def _original(event, memo, moods):
    # Uncertainty about whom the question referred to belongs to the
    # writer. A conditional response cannot be upgraded to recognition.
    origin = re.search(rf'({_PERSON})いわく、[^。]*「[^「」]+[？?]」[^。]*(?:そうだ|らしい)', event)
    hope = re.fullmatch(r'(?:私|僕|わたし)のことかな。そうだったら((?:ちょっと|少し)?(?:嬉しい|うれしい))。?', memo)
    if origin and hope and moods == {'喜び'}:
        return (origin[1] + 'から聞いた話に、ご自身のことかなと思ったんですね。'
                'もしそうだったら' + hope[1] + '、というお気持ちなのですね。')
    # The author is asked about a perception and explicitly cannot
    # confirm it. Their intention to check is neither a cause nor proof.
    asked = re.search(r'([^。、]{1,12}に[^。、]{1,13}(?:音|声)がする)けど[^。、]*聞こえますかって(?:尋ね|聞か)ら?れた。', event)
    unknown = re.search(r'(?:私は|僕は|わたしは)([^。、]{3,24})から分からない。', event)
    wish = re.fullmatch(r'[^。？?]{1,18}[？?]\s*([^。？?]{3,36}てみようかな)。?', memo)
    if asked and unknown and wish and moods == {'不安'}:
        return (asked[1].removesuffix('がする') + 'が聞こえるか尋ねられても、'
                + unknown[1] + 'ので分からなかったんですね。'
                + wish[1] + 'と考えているのですね。')
    # A retrospective permission question doesn't imply permission.
    permission = re.match(r'「[^「」]{1,35}いい[？?]」って聞かれたの、([^。、]{2,10})。', event)
    prior = re.search(r'もう([^。、]{3,35}まで)書いてあった。?$', event)
    refusal = re.fullmatch(r'[^。？?]{2,20}[？?]\s*([^。？?]{2,30}なんて一度も言ってない)。?', memo)
    if permission and prior and refusal and moods == {'怒り'} and _WHEN.fullmatch(permission[1]):
        return ('聞かれたのは' + permission[1] + 'なのに、もう' + _address(prior[1]) + '書いてあったんですね。'
                + refusal[1].replace('言ってない', '言っていない') + 'のですよね。')
    # A quoted request to pass on a message is not a request to Emlis.
    sender = re.search(rf'({_PERSON})に呼ばれた。[^。]+「[^「」]{{4,60}}伝えてください」って言ってたよ、と。', event)
    thought = re.fullmatch(r'(?:ああ、)?([^。、]{3,24}と思ったら)、([^。、]{3,30}かった)。?', memo)
    if sender and thought and moods == {'喜び'} and '会えずじまい' in event:
        # Preserve both occasions. The person leaving the message
        # need not have met the author when doing so.
        call = re.fullmatch(r'([^。、]{2,20}(?:のあと|の後|終わってから|終えたあと|帰りに))', event[:sender.start()])
        visit = re.match(r'([^。、「」]{2,20}(?:子|方|人|さん|先生))が([^。、「」]{2,20})に来て、', event.split('。', 1)[-1])
        detail = ''
        if (call and visit and not re.search(r'私|自分|僕|俺|あなた|「|」', call[1] + visit[0])
                and not re.search('かも|みたい|らしい|もし|ない|なかった', visit[0])):
            visitor = visit[1].removesuffix('子') + '方' if visit[1].endswith('た子') else visit[1]
            later = call[1].replace('終わってから', '終わったあと')
            detail = (visitor.replace('うちの店', 'お店') + 'が' + visit[2] + 'に来たときの伝言を、'
                      + later + '、' + sender[1] + 'から聞いたんですね。')
        return ((detail or '会えずじまいだった方の伝言を' + sender[1] + 'から聞いたんですね。')
                + thought[1].replace('してる', 'している') + '、' + thought[2] + 'のですね。')
    return None


def recover(request, draft):
    """Discard the rejected answer completely. Only the source supplies prose."""
    from .diary_attention import _bound_source
    from .diary_follow import _checked

    if (not draft or len(draft) > 700 or getattr(request, 'recipient_display_name_call', None)):
        return None
    bound = _bound_source(request)
    if not bound:
        return None
    current = bound[1]
    event, memo = current.get('memo_action') or '', current.get('memo') or ''
    if not event or not memo or len(event) > 500 or len(memo) > 180 or len(current.get('emotions') or ()) != 1:
        return None
    if _narration(event) is None or _narration(memo) != memo:
        return None
    prose = re.sub('[？?]', '', (_narration(event) or '') + memo)
    details = event.replace('伝えてください」', '伝言」')
    if _UNSAFE_TEXT.search(prose) or _GUARD.search(prose) or _AVOID.search(re.sub('[？?]', '', details + memo)):
        return None
    answer = _original(event, memo, set(current['emotions']))
    return _checked(answer, current)


_RESULT = re.compile(
    rf'(?P<actor>{_WHO})が(?:(?:描いた|書いた|作った|撮った|提出した|応募した)?[一-龥々ァ-ヶー]{{1,14}}[がにで])?'
    r'(?:入選した|選ばれた|採用された|当選した|受賞した|優勝した|合格した)')
_INFORMANT = re.compile(
    rf'(?:その)?結果[はを]、?(?P<before>帰りに|{_WHEN.pattern})?、?(?P<sender>{_WHO})から、?'
    rf'(?P<after>帰りに|{_WHEN.pattern})?聞いた')
_REPORTED_REACTION = re.compile(
    rf'(?P<actor>{_WHO})[はが]、?(?P<reaction>(?:とても|すごく|少し)?'
    r'(?:びっくりしていた|驚いていた|喜んでいた|笑っていた|ほっとしていた))そう(?:だ|です)?')
_SHARED_JOY = re.compile(r'(?:私|わたし|僕|ぼく|自分)((?:まで|も)(?:ちょっと|少し|すごく|とても)?(?:嬉し|うれし)(?:くなった|かった))')
_WITNESSED = re.compile(
    r'(?:驚き|様子|笑顔|表情|反応|姿|驚いているところ|喜んでいるところ)を(?:直接|その場で)?'
    r'(?:見て[、，]?|目にして[、，]?|目の当たりにして[、，]?)(?=(?:自分|ご自身|あなた|私|僕|嬉し|うれし))')


def review_relay(request, text):
    """Do not turn a relayed reaction into a sight witnessed by the writer."""
    from .diary_attention import _bound_source
    from .diary_follow import _checked

    if (not text or len(text) > 700 or request.recipient_display_name_call
            or not _WITNESSED.search(_narration(text) or '')
            or re.search(r'見ていない|たわけ|たのでは|たのでなく|たのなら|[？?]', text)):
        return None
    bound = _bound_source(request)
    if not bound:
        return None
    current = bound[1]
    event, memo = current.get('memo_action') or '', current.get('memo') or ''
    if (current.get('emotions') != ['喜び'] or not event or not memo or len(event) + len(memo) > 180
            or any(pattern.search(event + memo) for pattern in (_GUARD, _UNSAFE_TEXT, _AVOID))
            or _POSSIBLE.search(event)):
        return None
    facts, feelings = _parts('memo_action', event), _parts('memo', memo)
    if len(facts) != 2 or len(feelings) != 2:
        return None
    result, report = _RESULT.fullmatch(facts[0].text), _INFORMANT.fullmatch(facts[1].text)
    reaction, own = _REPORTED_REACTION.fullmatch(feelings[0].text), _SHARED_JOY.fullmatch(feelings[1].text)
    if not (result and report and reaction and own):
        return None
    # Only the result has a named source. Do not assume that the same
    # person also reported the reaction, or that this was the first news.
    actor, sender = _person(result['actor']), _person(report['sender'])
    if (len({actor, sender, '私'}) != 3 or _person(reaction['actor']) != actor
            or bool(report['before']) == bool(report['after'])):
        return None
    when = report['before'] or report['after']
    account = _address(result[0]) + 'と、' + when + _RELATIVE.get(sender, sender) + 'から聞いたんですね。'
    sentiment = _RELATIVE.get(actor, actor) + 'は' + reaction['reaction'] + 'そうで、ご自身' + own[1] + 'のですね。'
    return _checked(account + sentiment, current)
