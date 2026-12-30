"""Read an appraisal and what it attaches to, before writing the follow.

A quoted action, an event recalled by the diarist and a feeling about the
event are not interchangeable. Keep the positions in the original diary;
use adjacency to locate a scene, never to supply a causal conjunction.
No inference, reply or new profile is persisted by this reader.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .diary_alignment import _parts
from .diary_attention import _narration
from .diary_dialogue import _guarded, _OTHER, _turns, dialogue_only
from .diary_evidence import _UNSAFE_TEXT


@dataclass(frozen=True)
class Link:
    relation: str
    scene: str
    point: str
    mood: str
    response: str


# A link can be less specific than a cause. In particular a wish is not
# an action and two things happening in succession need not be related.
_FEELING = {
    '怒り': r'腹(?:が)?立(?:つ|った)|むかつく|むかついた|ムカつく|頭にきた|悔し(?:い|かった)|イライラした',
    '喜び': r'(?:うれし|嬉し|楽し|たのし|おもしろ|面白)(?:い|かった)|よかった|良かった|楽しみ',
    '不安': r'心配|不安|気がかり|気にな(?:る|った)|怖(?:い|かった)|こわ(?:い|かった)|落ち着かない',
    '悲しみ': r'(?:悲し|かなし|寂し|さびし|さみし|淋し|つら|切な)(?:い|かった)|こたえた|残念だった|がっかりした',
    '平穏': r'(?:ほっと|ホッと|安心)した|気が楽になった|落ち着いた|心地よかった|気が楽だった',
}
_DEGREE = r'(?:ほんとに?|本当に|ちょっと|少しだけ|少し|ほんの少し|かなり|ずっと|やけに|妙に|すごく|一番|いちばん|何より|なにより|すごい|とても|思いのほか|思ったより|予想以上に|地味に|ものすごく|なんだか|なんか|けっこう|結構|まだ|今も|やっと|ようやく)'
_END = r'(?:んだ(?:よな|よ|なあ?|ね)?|んです|だ|です|だった|なあ?|なぁ|よな|よ|わ|ね)?$'
_CUE = {m: re.compile(r'(?P<level>' + _DEGREE + r')?(?P<affect>' + pattern + ')' + _END)
        for m, pattern in _FEELING.items()}
_REPORTED = re.compile(
    r'によると|話では|とのこと|そう言って|らしい|だって$|だそう|そうだよ|てたそう|そうだったと|との話|'
    r'と言(?:う|っ|ってい)|って(?:言|聞|話|書)|と思われ|聞いた話|そうに見え|話していた|のだとか|伝え聞|'
    r'ふりを|うわさ|噂|人づて|気のせい|言わされ|思い込|笑われ|わざと|強が|誰かが|誰かは')
_LATER = re.compile(r'^(?:でも|いや|ところが|だけど|やっぱり|今は|もう平気|勘違い|本当は|結局違|そうでも)|と思ったけど|そうじゃ|やめることに')
_BAD = re.compile(r'自傷|脅迫|事故|葬|(?<!付)けが|怪我|体調|治療|(?<!釉)薬|失敗してよかった|憎|笑いもの|ざまあ|嫌がらせ|苦しん|災害|裏切|暴言|復讐|偽物|やり返|なりすまし')
_LIGHT = re.compile('書いてくださったのですね。Emlisは|その言葉を大切に|聞かせてくださって、ありがとうございます|最後のこのひと言|その機会があると|そう伺って、Emlis|その一場面が浮かんで|そのひと言に、Emlis|Emlisの心に残り|伝わってきます。$')
_LABEL = re.compile('一番の(?:喜び|幸せ|理由)|何よりも|心の奥|勇気|努力の証|きっかけになった|証拠|証です|自信につなが|愛情|信頼関係|前向き|成長の|正しい選択|責任感|優しさ|安心感|深い絆|本心|お互いの気持ち|温かい思い出|中程度の|弱い喜び|強い喜び|達成感|かけがえのない')
_PREVIOUS = re.compile(r'いつも|これまで|今まで|毎回|たびに|普段|この前|以前|前は|前なら|前回|先週|先月|去年|昔|当時|あの頃|あのとき|ずっと|しばらく|久しぶり|何度も')
_TODAY = re.compile(r'今回|今日|今朝|今夜|今は|今度|初めて|はじめて|ようやく|やっと')
_OTHER_TOPIC = re.compile(r'そういえば|ところで|話は変わ|関係ないけど|話が変わ|それはさておき|別件|それとは別|それとこれとは|の話は終わり|関係なく|無関係')
_QUOTE_THOUGHT = re.compile(r'^(?:まあ|正直|それと|で)、')


def _support(text, target):
    """A concrete object or a run with a content word, not a pronoun."""
    words = re.findall(r'[一-龥々]{2,}|[ァ-ヶー]{3,}|[一-龥々][ぁ-ん]{1,3}(?=[をにでとがもは、。]|$)', text)
    return [w for w in words if w not in {
        '自分','今日','明日','昨日','今回','今度','先週','今週','気持','一緒','本当','全然','最初','最後','最近','一番','初めて',
        '気が','少し','二人','相手','言葉','それ','話を','全部','以前','先月','思った','思って','前に','今は','何度',
    } and w in target]


def _personal(line):
    return not (_OTHER.search(line) or _REPORTED.search(line) or re.search(
        r'そうだ(?:った)?$|たぶん|かもしれ|ではない|みたいだ|誰かの|かのよう|かどうか|つもりだったけど|'
        r'せいにし|だけだったら|なかったら|たらよかった|ればよかった|どっちか|したなら|のなら|してほしくない|みせた', line))


def _named(lines, moods):
    """The writer names the target of the feeling in the same clause."""
    found = []
    for i, line in enumerate(lines):
        if (not 7 <= len(line) <= 70 or not _personal(line)
                or any(_LATER.search(s) for s in lines[i+1:])):
            continue
        for mood in moods:
            match = _CUE[mood].search(line)
            if not match or match['affect'] == '楽しみ':
                continue
            head = line[:match.start()].rstrip('、')
            linked = re.fullmatch(r'(.{3,42}?)(のが|ことが|ところが|おかげで|から|ので|だけで|なのが|のは|ことは|ところは)', head)
            if not linked:
                continue
            point, marker = linked.groups()
            if re.search(r'^(?:なんで|なぜ|まさか|誰か|もし)|だったら|かなと思|という話を聞|てほしく|と思っていたら|じゃな|聞き間違|ばかに|ふざけ|どころか|噂|そうな|(?:のに|けど|けれど|ので|から)、', point):
                continue
            if marker in ('から','ので') and not re.search(r'(た|だ|る|ない|ている|です|だった|くれた|できた|かった|言う|思う)$', point):
                continue
            if not re.search(r'[一-龥々ァ-ヶ]', point):
                continue
            if mood in ('喜び','平穏') and re.search(r'不安|嫌|失敗|苦|悔し|怒|怖|つら|悲し|悪口|泣|心配|後悔|あきらめ|笑われ|せいで|諦め', line):
                continue
            found.append((i, mood, point, marker, match['level'] or '', match['affect'] + (match.string[match.end('affect'):][:3] if match.string[match.end('affect'):].startswith('だった') else '')))
    if len(found) != 1:
        return None
    i, mood, point, marker, level, affect = found[0]
    line = lines[i]
    affect = {'腹立つ': '腹が立つ', '腹立った': '腹が立った'}.get(affect, affect)
    if affect in ('楽しみ', '気がかり', '不安', '心配'):
        affect += 'な'
    if level == 'ほんと':
        level = '本当に'
    prior = lines[i-1] if i else ''
    after = lines[i+1] if i+1 < len(lines) else ''
    if len(point) < 5 or len(point) > 38:
        return None
    observed = point + marker
    if observed not in line or (len(observed) < 7 and not level):
        return None
    # Retain the boundary of a claim like "as though I had forgotten".
    # Assigning the verb to the writer here would reverse the record.
    if re.search(r'(?:みたいな|かのような|ような)(?:話|扱い|言い方|こと|感じ)(?:になる|にされる|になった|にされた|をされた|をされる)?$', point):
        if mood not in ('怒り', '悲しみ'):
            return None
        if after and _personal(after) and after.endswith(('た', 'ない')) and re.search(r'説明|伝え|話す|言う|弁解|訂正|言い返', after) and re.search(
                r'できなかった|なかった|言えなかった|時間がない|暇がない|なかったよ$', after) and len(after) <= 35:
            return Link('framing', after, point, mood,
                        f'「{point}」。そんなふうに話が進むことに{level}{affect}んですね。「{after}」と伺って、Emlisももどかしく感じます。')
        return Link('framing', prior, point, mood, f'「{point}」。そんなふうに受け取られることが、{level}{affect}んですね。')
    if mood == '怒り' and ('不安' in moods or '悲しみ' in moods):
        return None
    if marker == 'だけで' and mood in ('喜び','平穏') and level not in ('まだ','今も'):
        if affect.endswith('た') or affect.endswith('い'):
            return Link('extent', prior, point, mood, f'「{observed}」、{level}{affect}んですね。そこに目を留めていらしたことが、Emlisの心に残りました。')
    if level in ('一番','いちばん','何より'):
        return Link('priority', prior, point, mood, f'「{point}」。そこが{level}{affect}んですね。')
    if level in ('ちょっと','少しだけ','少し','ほんの少し') and mood in ('平穏','喜び') and affect.endswith(('い','た')):
        if prior and _PREVIOUS.search(prior) and _personal(prior) and len(prior) <= 34:
            return Link('degree', prior, point, mood,
                        f'「{prior}」。そこからの「{line}」と伺うと、その「{level}」も大切にしたいです。')
    # Require an explicit grammatical link for a reason. A bare
    # sequence ('after X, Y') is never rewritten as 'because of X'.
    if marker in ('から','ので','おかげで'):
        if len(moods) != 1 or len(lines) > 3 or after and not _personal(after):
            return None
        if prior and len(prior) <= 35 and _personal(prior) and _PREVIOUS.search(prior):
            return Link('reason', prior, point, mood,
                        f'「{prior}」。それが今度は「{point}」とのことで、{level}{affect}んですね。')
        if mood == '不安' and after and len(after) <= 36 and re.search('(?:かなあ?|だろうか|のかなあ?)$', after) and not _OTHER.search(after):
            return Link('reason', after, point, mood,
                        f'「{point}」。そこが{level}{affect}んですね。「{after}」と、思い当たることを探しているんですね。')
        if after and len(after) <= 28 and re.search('何度も|何回も|もう一度|また|今でも|しばらく|ずっと|つい|思わず', after):
            return Link('reason', after, point, mood,
                        f'「{point}」。それで{level}{affect}んですね。そのあとの「{after}」まで、心に残りました。')
        return None
    if mood in ('不安','悲しみ','怒り'):
        return None
    if _personal(prior) and len(prior) <= 38 and _PREVIOUS.search(prior) and not re.search('ないのに|思ったら', line):
        if mood == '喜び' and affect.endswith(('い','た')):
            return Link('before', prior, point, mood,
                        f'「{prior}」。そこまでのことを思うと、「{point}」というところをEmlisも一緒に喜びたいです。')
    return None


def _sequence(event, lines, moods):
    """Look for the same object under two readings or times."""
    if len(lines) < 2:
        return None
    first, penultimate, last = lines[0], lines[-2], lines[-1]
    observed = _narration(event) or ''
    if moods <= {'悲しみ', '平穏'} and '悲しみ' in moods:
        # A stance on the whole can coexist with an exception for one
        # detail. Preserve exactly what the wish applies to.
        wish = re.fullmatch(r'((?:あの|この|その)?[一-龥々ァ-ヶー]{1,14})(だけ|だけは|だけでも)(.{1,18}たかった)(?:なあ?|よ)?', penultimate)
        if (len(lines) >= 3 and wish and _personal(penultimate + last)
                and not re.search('たくな|なければ|じゃな|ほっと|楽しみ|行けた|やめ|やっぱり|かな|思ってた', penultimate + last)
                and re.fullmatch(r'.{1,20}(?:は|だけは|だけ)(?:.{0,12})(?:た|できた|残った)', last)):
            core = re.sub(r'^(?:あの|この|その)', '', wish[1])
            if (core in observed and re.search('聞いたとき|聞いた時|聞いた頃|最初は|そのとき|初めは|思ってた|思っていた', first)
                    and re.search('仕方(?:が)?ない|しょうがない|しかたない|そういうもの|平気|大丈夫|何とも|いいか', first)
                    and not re.search('嫌|無理|どうしよう|仕方(?:が)?なかった|平気じゃ|平気では|大丈夫じゃ|ふり', first)):
                trace = re.search(re.escape(core) + r'に残ってい?る([^、。「」]{2,16})を見', observed)
                if trace and not _UNSAFE_TEXT.search(trace[1]) and _personal(trace[1]):
                    return Link('exception', trace[0], penultimate, '悲しみ',
                                f'「{penultimate}」。{trace[1]}が残る{core}だったんですね。'
                                f'そのあとに続く「{last}」が、Emlisには切なく響きました。')
                return Link('exception', last, penultimate, '悲しみ',
                            f'「{penultimate}」。仕方ないかと思っていても、その{core}は手元に残したかったんですね。'
                            if re.search('仕方(?:が)?ない|しかたない|しょうがない', first) and re.search('持って|残し|取って', wish[3]) else
                            f'「{penultimate}」。それまでのことを思うと、その「{wish[2]}」が切なく響きます。')
    if moods <= {'喜び', '平穏'} and '喜び' in moods and all(_personal(s) for s in lines):
        if re.search('泣|悲し|つら|怖|不安|苦笑|痛|笑われ|嫌|からか|嘲|無理|負け|悔|寂し|失敗|ふざけ|残念|気まず|馬鹿|しんど', ''.join(lines)):
            return None
        shared = re.match(r'(?:二人|ふたり|みんな|皆|全員)(?:して|で|とも|一緒に)', penultimate)
        laughter = re.fullmatch(r'(?:あんなに|あれだけ|こんなに|こんなにも|あれほど|これほど)?(?:一緒に)?(?:笑った|わらった|笑えた|大笑いした)(?:のは|の|なんて|のって)(?:ほんとに|本当に)?(?:久しぶり|久々|ひさしぶり)(?:だなあ?|だった|だ|だよ|です)?', last)
        if shared and laughter and len(penultimate) <= 35 and not re.search('悪口|からか|のことを笑|だます|騙|笑いもの|傷つ|見下', event + penultimate):
            if len(lines) == 3 and re.fullmatch(r'(?:向こう|むこう|あっち)は[^、]{1,12}、(?:こっち|こちら|私は)は?[^、]{1,12}', first) and last.startswith('あんなに'):
                return Link('shared', penultimate, last, '喜び',
                            f'「{first}」。{penultimate}なんて、その光景を思い浮かべてEmlisも笑顔になりました。'
                            'あんなに笑ったのは久しぶりだったんですね。')
            return Link('shared', penultimate, last, '喜び',
                        f'「{penultimate}」。そんなひとときに、久しぶりにあんなに笑えたんですね。Emlisまで笑顔になります。'
                        if last.startswith('あんなに') else f'「{penultimate}」。久しぶりに笑えたのが、そんなひとときだったんですね。')
        if (len(last) <= 42 and _TODAY.search(last) and _PREVIOUS.search(penultimate)
                and not re.search('言われ|言ったら|まだ|ない|けど|のに|やっとじゃ|だったら|もし', last)):
            done = re.search(r'(?:できた|言えた|話せた|歌えた|書けた|聞けた|伝えられた|行けた|出せた|乗れた|読めた)(?:よ|んだ|なあ?)?$', last)
            if (done and len(penultimate) <= 37 and _support(penultimate, last)
                    and re.search('できなかった|たかった|言えなかった|諦めていた|諦めかけ|できず|迷っていた', penultimate)):
                return Link('milestone', penultimate, last, '喜び',
                            f'「{penultimate}」。「{last}」。ここまでのお話を伺って、Emlisも一緒に喜びたいです。')
    return None


def _safe(event, memo):
    # A past act of telling someone, immediately after quoting our
    # answer, is not an imperative. Do not allow a bare request.
    past = re.sub(r'(?<=[」』])と教えて(?:あげた|やった|おいた|いた|くれた)(?=[。、！\n]|$)', '', event)
    past = re.sub(r'教えてね(?=」と答えて、)', '', past)
    past = re.sub(r'(?<=」と)答えて(?=、)', '', past)
    # The progressive form describes an action, not a command.
    reported = re.sub(r'書いてい?る(?=。|$)', '書く', memo)
    return (not _guarded(past, reported) and not _BAD.search(event + memo)
            and not _OTHER_TOPIC.search(memo) and not _UNSAFE_TEXT.search(memo)
            and not re.search('今のは違う|やっぱり違|ということにした|本音は|本当の理由|いや違|聞かないで|ほっといて|何も言わないで', memo))


def _needs_reading(link, draft, event, memo):
    from .diary_follow import _covered
    if not draft or len(draft) > 700 or re.search(r'[？?]', _narration(draft) or ''):
        return False
    if link.response == draft:
        return False
    if link.relation in ('shift', 'recall', 'anticipation', 'wish') and re.search(
            '胸が締め付け|思い知ら|証し|我慢|正解|正しい|中程度|必ず|できませんでした|とても自然|確信|きっと|報われ|という事実|という現実|風の中|からこそ|しかでき|に違い|でしょうね|を選んで', draft):
        return True
    if _LIGHT.search(draft):
        return True
    if any(m[0] not in event + memo for m in _LABEL.finditer(draft)):
        return True
    if link.relation in ('focus','delay') and len(draft) > len(memo) * 2:
        return True
    if not _covered(link.point, draft):
        return True
    if link.relation in ('framing', 'exception', 'shared', 'milestone', 'shift', 'wish', 'recall', 'anticipation'):
        return not _covered(link.scene, draft) or len(draft) > 2 * len(memo)
    return False


def read(current, draft, *, declined=False):
    """Caller has verified the material against its single original source."""
    event, memo = current.get('memo_action') or '', current.get('memo') or ''
    moods = set(current.get('emotions') or ())
    if (not draft or len(draft) > 700 or not moods or not moods <= _CUE.keys() or not 8 <= len(memo) <= 280
            or not 1 <= len(event) <= 640 or _narration(event) is None):
        return None
    if declined:
        # Past questions can appear in either input. A bare question
        # requires an explicit attribution in the same thought.
        if internal := _asked_in_memory(event, memo, moods, draft):
            return internal
    else:
        if special := _recollection(event, memo, moods, draft):
            return special
    if not _safe(event, memo):
        return _contextual_change(event, memo, moods, draft) if declined else None
    if declined and not dialogue_only(event, draft):
        # Discard the entire proposal, including the assistant's
        # speculative question. Only the writer's explicit reason for
        # wondering and their own unresolved thought may be read.
        if (moods != {'不安'} or not draft or len(draft) > 700 or draft.count('ことでしょうか。') != 1
                or not dialogue_only(event, draft.partition('ことでしょうか。')[0] + '。')
                or re.search('[？?]|か。', draft.partition('ことでしょうか。')[2])):
            return None
        parts = [p.text for p in _parts('memo', memo)]
        if len(parts) != 2 or not parts[-1].endswith(('かな','かなあ','だろうか')):
            return None
        named = _named(parts, moods)
        return named.response if named and named.relation == 'reason' and named.scene == parts[-1] else None
    if _UNSAFE_TEXT.search(event) and not _turns(event, source=True):
        return None
    lines = [p.text for p in _parts('memo', memo)]
    if not 1 <= len(lines) <= 7 or any(len(s) > 85 for s in lines):
        return None
    link = (_named(lines, moods) or _sequence(event, lines, moods) or _turning_point(event, lines, moods)
            or _perspective(event, lines, moods, declined=declined)
            or _two_moments(lines, moods) or _listen_for_change(lines, moods, declined=declined))
    if not link or link.mood not in moods or len(link.response) > 125 or not (declined or _needs_reading(link, draft, event, memo)):
        return None
    return link.response


_CHANGE = {
    '不安': r'焦ってきた|不安になった|心配になってきた|怖くなった|落ち着かなくなった|不安になってきた',
    '悲しみ': r'涙が出てきた|泣けてきた|悲しくなった|寂しくなった|さみしくなった|泣いてしまった',
    '怒り': r'腹が立ってきた|イライラしてきた|腹が立った|むかむかしてきた',
    '平穏': r'力が抜けた|ほっとした|ホッとした|安心した|落ち着いた|楽になった|肩の力が抜けた',
    '喜び': r'うれしくなった|嬉しくなった|楽しくなった|楽しくなってきた|顔がゆるんだ|にやけてきた',
}
_TURN = r'(?:その場では|あの場では|そのときは|最初は|あの時は|その時は|その場は|はじめは|初めは|朝は|さっきは)'
_TIME = re.compile('昼休み|帰り|家に|帰って|夜に|夜にな|そのあと|その後|あとで|後から|になって|夕方|寝る前|てから|そこで|見たら|瞬間|そのとき|その時|ひとりに|一人に')
_UNVERIFIED = re.compile('なぜだか|理由は|関係な|違った|違う|逆に|かもしれ|みたい|という話|そう思|分から|わから|気がする|つもり|きっと|(?<!似た)ような|はず|もし|勘違い|考えてただけ|からかった|あとで聞|って話')


def _turning_point(event, lines, moods):
    """Separate a response at the scene from a later reaction.

    Look for an actual transition in the person's own account. Also
    handle the converse order: the writer gives an emotional evaluation
    and *then* names which part mattered. Do not rank it by recency.
    """
    if (len(moods) != 1 or len(lines) > 4 or not all(_personal(line) for line in lines)
            or _UNVERIFIED.search(''.join(lines)) or any(_LATER.match(x) for x in lines[1:])):
        return None
    mood, = moods
    change = re.compile(r'(' + _DEGREE + r'|じわじわ|急に|ふと|だんだん|少しずつ|やっと|一気に|初めて|不意に)?(' + _CHANGE[mood] + ')' + _END)
    # The time of the feeling moves, not the speaker or the cause.
    for i, line in enumerate(lines):
        hit = change.search(line)
        if not hit or len(line) > 64 or not _TIME.search(line[:hit.start()]):
            continue
        first = re.fullmatch('(' + _TURN + r'.{2,22}?)(?:けど|けれど|のに|が、)、?(.{3,24})', line[:hit.start()])
        if first and _TIME.search(first[2]) and not re.search('なら|せい|ふり|ために|言われ|思った', first[2]):
            return Link('delay', first[1], first[2] + hit[0], mood,
                        f'「{first[1]}」。{hit[1] or ""}{hit[2]}のは、{first[2]}だったんですね。'
                        'そのときと、あとから湧いてきたお気持ちの違いが心に残りました。'
                        if first[2].endswith('から') and re.search('笑っ|笑顔', first[1]) else
                        f'「{first[1]}」。そのときと、「{first[2]}{hit[0]}」というときとで、お気持ちが動いたんですね。')
        if not i or i != len(lines) - 1:
            continue
        prior = lines[i-1]
        if (8 <= len(prior) <= 32 and re.search('平気だった|笑った|笑えた|不思議|何とも|気にしてなかった|気にしなかった|何も感じ', prior)
                and hit.start() >= 6 and re.search('て、そこで$|たら、?$|瞬間に?、?$|ときに?、?$', line[:hit.start()])):
            detail = line[:hit.start()].removesuffix('そこで').rstrip('、')
            if detail.endswith('て') and '、' in detail:
                detail = detail.rsplit('、', 1)[-1]
            if 6 <= len(detail) <= 32:
                return Link('delay', prior, detail, mood,
                            f'「{prior}」。{detail}、そこで{hit[1] or ""}{hit[2]}んですね。'
                            'あとからふっと涙が出てくることもありますね。'
                            if '泣け' in hit[2] and detail.endswith('て') else
                            f'「{prior}」。そのときと、あとで「{line}」と書かれたときと、お気持ちに動きがあったんですね。')
    if len(lines) < 2:
        return None
    last = lines[-1]
    point = re.fullmatch(r'(.{5,32}?)(?:のが|ことが|ところが|のは)(?:特に|いちばん|一番|すごく|やっぱり)?(好き|好きだ|好きだった|楽しみ|楽しみだった)(?:なあ?|なんだ)?', last)
    if point and mood in ('平穏', '喜び') and not re.search('嫌|迷|けど|のに|苦手|やめ|なくな|なかった|できず|だったら', ''.join(lines)):
        scene = _QUOTE_THOUGHT.sub('', lines[-2])
        if (len(scene) <= 40 and re.search('ずっと|ひとつずつ|一つずつ|何度も|しばらく|ゆっくり|何回も', scene + last)
                and (_support(scene, event) or _support(scene, last) or re.search(r'^(?:ひとつずつ|一つずつ|何度も|そのたびに)', last))):
            predicate = {'好き': 'お好きなんですね', '好きだ': 'お好きなんですね', '好きだった': 'お好きだったんですね',
                         '楽しみ': '楽しみなんですね', '楽しみだった': '楽しみだったんですね'}[point[2]]
            return Link('focus', scene, point[1], mood,
                        f'「{scene}」。その中でも「{point[1]}」のが{predicate}。')
    # A reason given second should keep the author's degree, even when
    # the model has chosen a more prominent detail from the event.
    reverse = re.fullmatch(r'((?:' + _DEGREE + ')?(?:' + _FEELING[mood] + r'))(?:のは|のって|のが)、?(.{4,38}?)(?:こと|ところ|から|おかげ|の)(?:だ|だった|です|なんだ|なんだよな)?', last)
    if reverse and not re.search('けど|のに|からか|かな|だったら|なんて|じゃ|よりも|だろう', last):
        return Link('focus', lines[-2], reverse[2], mood,
                    f'「{reverse[2]}」。そこに「{reverse[1]}」というお気持ちがつながっていたんですね。')
    return None


def _asked_in_memory(event, memo, moods, draft):
    """A remembered question without quote marks needs its own source.

    Only reuse the diarist's account of remembering and reacting. The
    reported question (possibly about somebody else) stays out of the reply.
    """
    if (moods != {'喜び'} or re.search('[?？「『]', event) or not draft
            or not re.search('[?？]', memo) or len(re.findall('[?？]', memo)) != 1):
        return None
    exchange = re.fullmatch(
        r'([^。！？?]{6,44}(?:覚えて|憶えて)い?てくれ(?:た|てた)(?:んだなあ?|んだ|んだね|んだなぁ)?)。'
        r'([^。！？?]{5,32})[？?](?:って|と)(?:聞かれ|尋ねられ|訊かれ)て、?'
        r'((?:なんか|少し|じんわり|ちょっと|すごく)?(?:じんときた|じーんときた|嬉しかった|うれしかった))。?', memo)
    if not exchange or _UNSAFE_TEXT.search(event) or _guarded(event, '') or _BAD.search(event) or _OTHER_TOPIC.search(event):
        return None
    first, question, reaction = exchange.groups()
    if not _safe(event, first + '。' + question + '。' + reaction) or _OTHER_TOPIC.search(memo):
        return None
    if (not re.search('私が|自分が|前に|以前|前の|昔|前に話し|ぽろっと|何気なく', first)
            or not _personal(first) or _UNSAFE_TEXT.search(question)
            or re.search('嫌|悪|やめ|なかった|嘘|心配|同情|怖|つらい|不安', memo)
            or not dialogue_only(f'「{question}？」と聞かれた。', draft)):
        return None
    return f'「{first}」。ふと聞かれたひと言で、それに気づいたんですね。「{reaction}」と伺って、Emlisまで温かい気持ちになりました。'


def _recollection(event, memo, moods, draft):
    """Preserve a wish addressed to a past self, never mark it fulfilled."""
    if (not moods <= {'喜び','平穏'} or '喜び' not in moods or _UNSAFE_TEXT.search(event)
            or not draft or re.search(r'[？?]', draft)):
        return None
    wish = re.fullmatch(
        r'([^。]{0,16}「([^「」。]{3,24})」(?:って|と)書いてあ(?:る|った))。'
        r'((?:今|今日)[^。]{5,40})。((?:昔|当時|あの頃|前)の(?:私|自分)に(?:ちょっとだけ|少し|そっと|こっそり)?(?:聞かせ|見せ|伝え))てあげたい。?', memo)
    if not wish or not _safe(event, memo.replace('「', '').replace('」', '')):
        return None
    if (not re.search('年前|あの頃|当時|昔', event) or not _personal(wish[3])
            or not re.match(r'^(?:(?:一番上|最初|最後|上|下|端|そこ|真ん中)に)?(?:大きな字で|小さな字で)?「', memo)
            or not re.search('自分で書いた|私が書いた|昔の自分の|書いた(?:やりたいこと|夢|目標|日記|メモ)', event)
            or re.search('さん|父|母|娘|息子|兄|姉|妹|弟|友達|友人|他人|先生|相手|誰か|彼|あの人|祖母|仲間|妻|夫|手紙|借り|人の|もらった', event)
            or not re.search('聞かせてあげられ|見せてあげられ|伝えられ|教えてあげられ|ことができ|できたんです', draft)):
        return None
    return f'「{wish[2]}」。今は「{wish[3]}」と伺って、Emlisも笑顔になりました。{wish[4]}てあげたいと思っていらっしゃるんですね。'


def _perspective(event, lines, moods, *, declined):
    """Compare the conditions of two experiences and the direction of
    a wish. The one who was present then may not be present later.
    """
    first, last = lines[0], lines[-1]
    memo = '。'.join(lines)
    if declined and (response := _remembered(lines, moods, event)):
        return response
    if (_UNVERIFIED.search(memo) or _OTHER.search(memo) or _REPORTED.search(memo)
            or any(_LATER.match(s) for s in lines[1:]) or len(lines) > 4):
        return None
    if len(lines) == 1:
        # A past desire does not prove fulfilment. Only acknowledge
        # what the speaker wanted, in the setting they themselves named.
        wanted = re.fullmatch(r'(.{4,22}?)(?:の|こと)、(ずっと|前から|一度|いつか|いっぺん)(?:やって|試して)みたかった(?:んだよね|んだ|なあ?|んだよ)?', first)
        outside = _narration(event) or ''
        if (declined and wanted and moods == {'喜び'} and not re.search('ない|無理|残念|断|仕方|できず|悲し|我慢', memo + outside)
                and _support(wanted[1], outside) and re.search('てた|もらった|できた|行った|した|いた|買った', outside)):
            return Link('wish', outside, wanted[1], '喜び',
                        f'「{wanted[1]}」。{wanted[2]}やってみたかったことだったんですね。'
                        'そう伺うと、その光景が浮かんで、Emlisも笑顔になりました。')
        return None
    if len(first) > 46 or len(last) > 56:
        return None
    if moods <= {'怒り', '不安'}:
        when = re.search(r'(昼間|昼|日中|朝|明るい時間)(?:だし|に|で|は|なら|だったし|だったから|だった)', first)
        later = re.search(r'(夜中|夜遅く|夜|深夜|暗い時間)に([^、]{0,16}?)(一人|ひとり)で([^、]{1,11}?)(?:ことになるの|ことになる|こと|の)、', last)
        ask = re.search(r'((?:もうちょっと|もう少し|もっと|ちゃんと)?(?:一緒に|いっしょに)?考えてほしい)(?:よ|なあ?)?$', last)
        if (when and later and ask and len(lines) == 2 and re.search('ふたり|二人|一緒|みんな', first)
                and re.search('私が|僕が|自分が|わたしが', last) and not re.search('ない|なかった|なくて|たら|なら|けど', last)):
            together = '二人で' if '二人' in first else 'ふたりで' if 'ふたり' in first else '一緒に'
            return Link('shift', first, last, '不安' if '不安' in moods else '怒り',
                        f'{when[1]}に{together}いるときと、{later[1]}に{later[2]}{later[3]}で{later[4]}ときでは、状況が違いますね。'
                        f'そこまで含めて「{ask[1]}」というお気持ちなんですね。')
        # A remembered precaution is stronger evidence of the reason
        # for anger than any motives attributed to the other person.
        if (moods == {'怒り'} and re.fullmatch(r'(?:ほんっとに|本当に|ほんとに|すごく|かなり|もう|とても)?腹が?立(?:つ|った)', first)
                and re.fullmatch(r'.{3,28}(?:伝え|知らせ|話し|確認し|連絡し|お願いし|説明し|頼んでおい)たのに(?:なあ?)?', lines[1])
                and re.search('わざわざ|昨日|前から|前に|何回も|何度も|先に|あらかじめ|前もって', lines[1])):
            return Link('reason', first, lines[1], '怒り',
                        f'「{lines[1]}」。伝えておいたことがあるだけに、なおさら腹が立ちますね。')
    past = lines[-2]
    if len(past) > 44:
        return None
    if moods <= {'平穏','喜び'} and _PREVIOUS.search(past) and (_TODAY.search(last) or last.startswith('今の')):
        if (re.search('と思ってたのに|と思っていたのに|って思ってたのに|つもりだったのに', past)
                and re.search('想像できる|思い描ける|考えられる', last)
                and not re.search('できない|避け|悪い|最悪|怖|嫌|がっかり|心配|不安', memo)):
            return Link('shift', past, last, '平穏' if '平穏' in moods else '喜び',
                        f'「{past}」。それが今では「{last}」と思えるんですね。'
                        'これからのご自身の姿が、以前とは少し違って見えているんですね。')
    if moods <= {'悲しみ','不安'} and '悲しみ' in moods:
        hope = re.fullmatch(r'(.{3,25}?(?:でいいから|でもいいから|でいいし|でもいいし))、?((?:また|もう一度|もう一回|今度は).{2,22}たい)(?:なあ?)?', last)
        if (hope and _PREVIOUS.search(first) and re.search('といい|と良い|ますように|ほしい|ほしかった', past)
                and not re.search('行きたく|しかたない|無理|つもり|予定', last)):
            return Link('wish', past, last, '悲しみ',
                        f'「{past}」。そんな願いと一緒に、「{hope[2]}」と思っていらっしゃるんですね。'
                        f'「{hope[1]}」のひと言にも、そのお気持ちを感じます。')
    return _emotional_sequence(lines, moods)


def _emotional_sequence(lines, moods):
    """A first reaction can be followed by a memory, a plan, or relief.
    Preserve which part is still tentative and which has actually happened.
    """
    first, last = lines[0], lines[-1]
    if len(lines) == 2:
        if moods == {'悲しみ'}:
            memory = re.fullmatch(r'(.{5,32})(?:の|こと)、?((?:すごく|けっこう|かなり|結構|結局|やっぱり|とても|案外)?好きだった)(?:んだなあ?|んだ|なあ?|よな)?', last)
            if (memory and _TIME.search(first) and re.search(r'(?:急に|ふと|少し|ちょっと)?(?:寂しく|悲しく|さびしく|さみしく|切なく)なった$', first)
                    and not re.search('けど|なのに|(?<!くだら)ない|なかった|やめ|嫌|つらい|ために', last)):
                return Link('recall', first, memory[1], '悲しみ',
                            f'「{first}」。「{memory[1]}」。そんな時間を思い返していらっしゃるんですね。'
                            f'「{memory[2]}」という言葉が、Emlisには切なく響きました。')
        if moods == {'不安'}:
            # No certainty, no fabricated negative outcome, no advice.
            worry = re.fullmatch(r'(.{6,37}(?:できる|言える|答えられる|話せる|間に合う|覚えられる|やれる|行ける|慣れる|続けられる|対応できる)(?:ようになる)?)(かなあ?|だろうか|のかなあ?)', last)
            if worry and re.search('似て|似た|多くて|多い|たくさん|びっくり|初めて|はじめて|難し|覚え|慣れ|区別', first):
                return Link('anticipation', first, last, '不安',
                            f'「{first}」。もうその先のことまで考えて、「{last}」と気にかけていらっしゃるんですね。')
            plan = re.fullmatch(r'(.{4,24}?(?:直した|確認した|確かめた|調べた|やった|読んだ|見た))(?:けど|けれど)、?(.{4,28}?(?:てもらおう|てみよう|ておこう|頼もう))', last)
            if plan and re.search('あとも|後も|まだ|今でも|あれから|しばらく', first):
                return Link('anticipation', first, last, '不安',
                            f'「{first}」。{plan[1]}ところで終わりにせず、「{plan[2]}」と考えているんですね。')
        if moods == {'不安', '平穏'}:
            phases = re.fullmatch(r'(.{2,12}まで)(.{2,16}?)け(?:れど|ど)、?((?:その後|そこから|最後|後半|終わり|あと|後|途中から).{2,21})ほっとした', last)
            if (phases and re.search('不安|心配|緊張|どきどき|ドキドキ|ばくばく|バクバク|怖|こわ|迷っ', phases[2])
                    and re.search('くれた|もらえた|できた|言えた', first)):
                return Link('shift', phases[1] + phases[2], phases[3], '平穏',
                            f'「{phases[1]}{phases[2]}」。そこから「{first}」というやり取りがあったんですね。'
                            f'{phases[3]}ほっとしたと伺って、Emlisもほっとしました。')
    if len(lines) == 3 and moods == {'悲しみ'}:
        wish = lines[1]
        when = re.fullmatch(r'(.{3,22}?(?:か|のか|こと|た|ない))と思うと(寂しい|悲しい|さみしい|さびしい|切ない)', last)
        if (when and re.search('いつも|毎回|毎朝|毎晩|たびに|よく', first)
                and re.search('くれてい?た|もらってい?た', first)
                and re.fullmatch(r'.{1,28}(?:たかった|しておけばよかった|言えばよかった)(?:なあ?|よ)?', wish)):
            return Link('recall', first, wish, '悲しみ',
                        f'「{first}」。そんなふうにしてくれていた方に、「{wish}」というお気持ちなんですね。'
                        f'{when[1]}と思うと、{when[2]}ですね。')
    return None


def _remembered(lines, moods, event):
    """A possible future in reported speech is not an agreement."""
    if len(lines) == 3 and moods == {'喜び', '不安'}:
        before, meaning, memory = lines
        later = re.search('来年|来月|次の年|次の春|来週|今度|この先|これから', meaning)
        if (later and any(t.question and later[0] in t.text for t in _turns(event, source=True))
                and re.fullmatch('.{4,36}(?:びくびく|ビクビク|そわそわ|心配|不安)(?:していた|してた|だった)', before)
                and re.fullmatch('.{2,14}の中では.{4,27}(?:んだなあ?|んだね|んだ|のか)', meaning)
                and re.fullmatch('.{0,24}(?:何度も|何回も|ずっと).{0,12}(?:声|言葉|ひと言|一言)を思い出した', memory)
                and all(_personal(x) for x in lines) and not _UNVERIFIED.search(''.join(lines))):
            return Link('recall', before, meaning, '喜び',
                        f'「{before}」。そんなときに聞いた{later[0]}の話を、「{meaning}」と受け止めたんですね。'
                        'その声を繰り返し思い出していたことが心に残りました。')
    if (len(lines) == 2 and moods == {'悲しみ'} and _OTHER.match(lines[0])
            and not _REPORTED.search(lines[0]) and not _UNVERIFIED.search(lines[1])):
        feeling = re.fullmatch(r'(?:私|自分|僕|わたし)は(.{5,30}?(?:ないんだ|なくなるんだ|最後なんだ))って、'
                               r'(.{2,18}(?:途中|最中|帰り道|とき)(?:に|で)?)急に実感が湧いてきて、.{2,18}た', lines[1])
        if feeling and _personal(lines[1]):
            return Link('delay', feeling[2], feeling[1], '悲しみ',
                        f'「{feeling[1]}」。それを急に実感したのは、{feeling[2].rstrip("にで")}だったんですね。'
                        'その瞬間のことが、Emlisにも切なく感じられました。')
    return None


def _listen_for_change(lines, moods, *, declined):
    """Last resort for a verified report. Read a complete self-report
    in its own right. Adjacency alone cannot establish a reason.
    """
    if (not declined or len(lines) > 5 or not all(_personal(x) for x in lines)
            or _UNVERIFIED.search(''.join(lines)) or any(_LATER.match(s) for s in lines[1:])
            or re.search('のに|他の人|みたいな|られたら|ふり|嘲|気のせい|なのかも|言わされ|言うしか|人のこと|笑いもの|無理|ばかに|嫌い|たくない|いじら|しなきゃ', ''.join(lines))):
        return None
    # A feeling modifying one clear object is a stronger anchor than
    # an isolated emotion word or a selection in the category picker.
    hits = []
    for i, sentence in enumerate(lines):
        for mood in moods:
            if not 8 <= len(sentence) <= 43:
                continue
            match = _CUE[mood].search(sentence)
            if not match:
                continue
            point = sentence[:match.start()].rstrip('、')
            if not re.search('のが|ことが|のは|ところが|くれた|ていて|とき|てから|だけで|たら|おかげ|それが|そこが|たのに|てたのに|たこと|たんだと|たから|るから|思うと|言われて|たので|るので|た瞬間', point):
                continue
            if len(point) >= 4 and not re.search('ばよかった|たらよかった|だろう|気がした|なら|としても|誰か|なのに|わけで|だったら', sentence):
                hits.append((i, sentence, point, mood))
    if len(hits) != 1:
        return None
    index, sentence, point, mood = hits[0]
    if len(lines) > index + 1 and index != len(lines)-2:
        return None
    if len(moods) > 1:
        return None
    if mood in ('平穏','喜び') and re.search('落ち込|無視|嫌|苦し|怒|怖|つら|悲し|悪口|泣|悔し|不安|心配|やめ|諦め|あきらめ', ''.join(lines)):
        return None
    if index + 1 < len(lines):
        last = lines[-1]
        if not (6 <= len(last) <= 32 and re.search('思い出|今でも|今も|しばらく|ずっと|ふと|何度も|帰って|たびに|また|もう一度|何回も|つい|思わず', last)):
            return None
        return Link('focus', last, point, mood,
                    f'「{sentence}」。そのときのお気持ちを伺うと、続く「{last}」というひと言も心に残ります。')
    if index:
        prior = lines[index-1]
        if 5 <= len(prior) <= 33 and (_PREVIOUS.search(prior) or _support(prior, point)):
            return Link('focus', prior, point, mood,
                        f'「{prior}」。そのお話を伺ってから「{sentence}」と読むと、そこに心が動いたことが伝わってきます。')
    return None


def _contextual_change(event, memo, moods, draft):
    """Resolve a joke *told* and a report of somebody's availability
    separately from sarcasm, corrections and third-party feelings.
    Neither original nor generated speech is edited for admission.
    """
    if _OTHER_TOPIC.search(memo) or _guarded(event, '') or _BAD.search(event):
        return None
    # "I repeated it more slowly" directly after being asked to repeat
    # describes an action, not a correction of the diary. Require both.
    report = event
    if moods == {'喜び','不安'} and event.count('言い直') == 1:
        report = re.sub(r'(もう一(?:度|回)言ってくれる[？?]」(?:って|と)(?:[一-龥々]{1,4}で)?言われた。'
                        r'(?:ゆっくり|はっきり|大きな声で))言い直したら(?=[^。！？]{0,12}笑ってくれた。?$)', r'\1繰り返したら', event)
    if not dialogue_only(report, draft):
        return None
    lines = [p.text for p in _parts('memo', memo)]
    if len(lines) == 3 and moods == {'喜び','不安'}:
        then, unexpected, now = lines
        if (not re.fullmatch(r'.{3,31}(?:と思って|かと思って).{1,21}(?:てた|ていた|た)', then)
                or not re.match('まさか|ところが|実は', unexpected)
                or not re.fullmatch(r'(?:今度|今回|今日|あれ|それ)(?:の)?は(?:ちょっと|少し|ほんの少し)?自信(?:が|に)?(?:ついた|なった)', now)
                or not _personal(then) or not _personal(now)):
            return None
        context = re.sub(r'((?:私|自分|僕)の)冗談を(?=.{1,20}(?:聞かせ|伝え|話し))', r'\1話を', unexpected)
        if (_safe(event, '。'.join((then, context, now))) and not _REPORTED.search(unexpected)
                and not re.search('違う|違った|あとから|ないのに|だけど|まだ|ふり|わざと|言わされ|笑われ', unexpected)):
            if len(then) + len(unexpected) + len(now) <= 65:
                return f'「{then}」。それが「{unexpected}」という驚きに変わったんですね。「{now}」と伺って、Emlisもうれしくなりました。'
            return None
    if len(lines) == 2 and moods == {'不安'}:
        worry, reason = lines
        if (not re.fullmatch(r'.{3,37}(?:みたいになってる|みたいに聞こえた|みたいだった|と思われた|に見えた)かも(?:しれない)?', worry)
                or not _personal(worry.removesuffix('かもしれない'))
                or not re.fullmatch(r'[^、]{2,16}って言ってた(?:人|子|友達|友人)、.{4,24}から(?:さ|な|ね)?', reason)
                or not _safe(event, worry + '。' + reason.replace('って言ってた', 'という', 1))
                or re.search('つら|悲し|うれし|嬉し|喜ん|怒っ|落ち込|寂し|嫌|怖|苦し', reason)):
            return None
        return f'「{reason}」。そういう事情があったんですね。伝えたかったことがどう届いたのか、「{worry}」と気になったんですね。'
    return None


def _two_moments(lines, moods):
    """Compare what felt acceptable, what is still open, or what
    surprised the writer about their own reaction. Preserve uncertainty.
    """
    if (len(lines) not in (2,3) or not all(_personal(s) for s in lines)
            or any(_LATER.match(s) for s in lines[1:]) or _UNVERIFIED.search(''.join(lines))
            or any(len(s) > 45 for s in lines)):
        return None
    first, past, last = lines[0], lines[-2], lines[-1]
    if (moods == {'不安'} and len(lines) == 3 and re.search('は(?:まあ|別に|それで|もう|まだ)?(?:いい|平気|大丈夫)$', first)
            and re.search('もう|ない|なくて|売り切|残り|しか|一本|一枚|少し|足り|あと|だけ|ぎりぎり|ギリギリ', past)
            and re.fullmatch('.{2,24}(?:かなあ?|だろうか|のかなあ?)', last)):
        return Link('anticipation', past, last, '不安',
                    f'「{first}」。そこはそう思えても、「{past}」となると、{last}と気になりますね。')
    if (moods == {'喜び'} and re.search('自分で|自分でも|自分が|自分の', last)
            and re.search('気づい|気付い|気がつい', last) and re.search('にやにやした|笑った|笑えた|嬉しかった|うれしかった|笑っちゃった', last)
            and not re.search('嫌|悪|怖|苦|泣|失敗|悲|無理|人のこと|おかしい|笑われ|腹が立', past + last)):
        own = re.search('(?:^|、)((?:私|僕|自分|わたし).{5,32}(?:してる|つもりで.{2,12}る|なってた|ていた|てた))$', past)
        if own:
            return Link('shift', past, last, '喜び',
                        f'「{own[1]}」。ご自身が自然にそう考えていたことに、ふと気づいたんですね。'
                        f'「{last}」と伺って、Emlisも笑顔になりました。')
    if moods == {'平穏','悲しみ'} and len(lines) == 2:
        fading = re.fullmatch(r'(.{4,31}(?:聞い|見|過ごし|作っ|話し|歩い|触っ)て(?:い)?たら)、?'
                              r'(いつの間にか|いつのまにか|気づいたら|気付いたら)(寂しさ|寂しいの|さみしさ|悲しさ|さびしさ)(?:が)?(?:消えて|薄れて|和らいで)い?た', first)
        if fading and not re.search('相手|誰か|みんな|ほかの|人の|その人', first):
            return Link('shift', first, fading[1], '平穏',
                        f'「{last}」。{fading[1]}、{first[len(fading[1]):].lstrip("、")}んですね。'
                        'そうやって過ごせた時間のお話に、Emlisもほっとしました。')
    return None


def final_appraisal(event, lines, moods):
    """Last pass for an already verified report, after all earlier
    readings declined. Extract the target from the writer's predicate.
    Neither quote the whole diary nor infer that an event caused a mood.
    """
    if (len(lines) > 4 or len(moods) != 1 or not all(_personal(line) for line in lines)
            or _BAD.search(event) or not _safe(event, '。'.join(lines))
            or any(len(line) > 57 for line in lines)
            or re.search('みたい|けど本当は|ふり|だろう|違う|らしい|嘲|他の人|聞いた|だったら|なら|たらよかった|てほしい|られたら|誰か|どうせ|願望|うわさ|と話し|と思う人|笑われ|仕方なく|のに、|言い聞かせ|言った|言って|でしょう|っぽい|と言|誤解|あの人の|そうな|かも', ''.join(lines))):
        return None
    mood, = moods
    if mood not in _CUE:
        return None
    last = lines[-1]
    # An action can be finished while an emotion persists. Retain the
    # type of reaction, its time span, and any adverb modifying it.
    turn = re.fullmatch(r'(.{4,25}?)(?:けど|けれども|けれど|のに)、?(.{3,28})', last)
    if turn and turn[1].endswith(('た', 'だ', 'てる', 'ない')) and not _LATER.search(turn[1]) and not re.search('過去|彼|友人|相手|みんな|あの人|みたい|気がした', last):
        enduring = {
            '不安': '不安|気にな|そわそわ|ソワソワ|心配|怖|落ち着かな|ドキドキ|焦っ|緊張',
            '悲しみ': '寂し|悲し|さみし|さびし|泣い|切な|泣け',
            '怒り': '腹が?立|イライラ|いらいら|悔し|ムカムカ|むかむか',
            '喜び': '嬉し|うれし|楽し|にやにや|笑顔|笑って',
            '平穏': 'ほっとし|安堵|安心|落ち着いて|穏やか|気が楽',
        }
        reaction = turn[2]
        if (re.search('ずっと|まだ|帰ってから|あとも|後も|しばらく|今も|最後まで|今でも|それから|一日中|夜まで', reaction)
                and re.search(enduring[mood], reaction) and re.search('てた$|ていた$|てる$|ている$|かった$|しい$|ままだった$', reaction)
                and not re.search('ない|消え|やっと|なくな|薄れ|おさま|収ま|なかった|無理|我慢|おかしい|笑った|喜んでた|痛い', reaction)):
            return f'「{turn[1]}」。それで気持ちまで切り替わったわけではなかったんですね。「{reaction}」というところが心に残りました。'
    # Preserve the object of a plain, grammatically bound feeling.
    hit = _CUE[mood].search(last)
    if not hit:
        return None
    head = last[:hit.start()].rstrip('、')
    split = re.fullmatch(r'(.{5,36}?)(ことが|のが|ところが|なのが|のは|ことは|ところは|の|こと|だけで|ときに|とき|たら|から|ので)', head)
    if (not split or not re.search('[一-龥々ァ-ヶ]', split[1])
            or re.search('のに|たら|れば|けど|かどうか|かな|のか|人の|せいで|なぜ|だろ|気がす|つもり|ような|てほしかった', split[1])):
        return None
    point, marker = split.groups()
    if marker in ('たら','から','ので','だけで','ときに','とき'):
        point = head
    feeling = hit[0]
    if len(lines) > 1:
        earlier = lines[-2]
        if (4 <= len(earlier) <= 32 and re.search('前に|先に|以前|何度|一度|昨日|さっき|朝|あらかじめ|あんなに|ちゃんと|いつも|せっかく|わざわざ|もう|最初|ずっと|この前', earlier)
                and not re.search('言わ|けど|せい|なのに|のに|嫌|つら|怖|なかったら|だろ|なのか|しかない', earlier)
                and re.search('また|もう一度|もう一回|みんなの前|何度も|今度|今日|今回|やっと|初めて|それでも|それなのに', point)):
            return f'「{earlier}」。そのあとで「{point}」と続くところに、「{feeling}」というお気持ちが表れていますね。' if re.search('確認|話し|話す|言っ|伝え|相談|頼ん|決め', earlier) else None
    if mood in ('喜び','平穏') and re.search('泣|嫌|つら|苦|不安|悪|怖|悲|寂し|無理|悔し|怒|残念|やめ|失敗|反対|迷惑|ぼろぼろ', ''.join(lines)):
        return None
    if marker in ('から','ので','ときに','とき','たら'):
        return None
    return f'「{point}」。そこが心に残って、「{feeling}」という言葉になったんですね。'


def named_in_conversation(current, focus, draft):
    """A remembered word must be inside a single question, and be
    explicitly identified as a name or form of address in the memo.
    An echo in the proposed follow supplies no evidence of its meaning.
    """
    excerpt = focus.get('excerpt') or ''
    feeling = excerpt.removesuffix('。')
    if (focus != {'kind': '気持ち', 'excerpt': excerpt, 'feeling': feeling, 'anchor': None}
            or not re.fullmatch('(?:とても|すごく|ちょっと|少し)?(?:嬉しい|うれしい)', feeling)
            or set(current['emotions']) != {'喜び'} or feeling not in draft.partition('\n\n')[2] or re.search('[?？]', draft)):
        return None
    event, memo = current.get('memo_action') or '', current.get('memo') or ''
    if (not memo.endswith(excerpt) or memo.count(feeling) != 1 or not _safe(event, memo)
            or len(event) > 500 or len(memo) > 160 or re.search('不安|嫌|嘘|悲|怖|つら|からかい|からかっ|バカ|馬鹿|あだ名|悪口|なかった|かもしれ|みたい|なら|だったら', event + memo)):
        return None
    turns = _turns(event, source=True)
    if (len(turns) != 1 or not turns[0].question or not re.match('(?:って|と)(?:言われ|聞かれ|尋ねられ|呼ばれ|訊かれ)た', turns[0].after)):
        return None
    parts = [part.text for part in _parts('memo', memo)]
    if len(parts) != 3 or not all(_personal(line) for line in parts):
        return None
    naming = re.fullmatch(r'(.{3,32}?)(?:のこと|を)、?([^、。]{2,12}?)(?:って|と)(?:呼んでる|呼んでいる|呼んでた|呼んでいた|呼んだ)', parts[0])
    if (not naming or not re.fullmatch('(?:.{0,16})(?:何度も|何回も|繰り返し)(?:あの言葉を|その言葉を|それを)?思い出した', parts[1])
            or not re.search(r'(?:^|[、 ])' + re.escape(naming[2]) + '(?:に|を|も|は|で|が|の|って|、|$)', turns[0].text)):
        return None
    if re.search('私|わたし|僕|俺|ぼく|おれ|あなた|あいつ|彼|自分|って言|けど|のに|てほし|かどうか|もしか|たら|だと|なさそう|なかった', parts[0] + parts[1]):
        return None
    return (f'「{excerpt}」\n\n{naming[1]}のことを、{naming[2]}と呼んでいたんですね。'
            f'{parts[1]}と伺って、Emlisも笑顔になりました。')


# The normal readers may still have no reply. A pair of independent
# affect predicates gives us a contrast even when there is no sentence
# saying which of the two matters more. Read both, in source order.
_SIGNALS = {
    '喜び': re.compile(r'うれし|嬉し|楽し|たのし|浮かれ|笑顔|にやにや|ニヤニヤ|わくわく|ワクワク|待ち遠し|よかった|笑えた|ありがた|喜ん|報われ|気分が上が'),
    '不安': re.compile(r'不安|気がかり|心配|怖|こわい|緊張|身構え|焦っ|そわそわ|びくびく|どきどき|ドキドキ|自信がなく|自信なく|気にな|落ち着かな|ばくばく|ハラハラ|ひやひや|大丈夫かな'),
    '怒り': re.compile(r'腹が?立|むっと|ムッと|いらいら|イライラ|ムカ|むかつ|頭にき|悔し|納得できな|引っかか|もやもや|モヤモヤ'),
    '悲しみ': re.compile(r'寂し|淋し|さみし|さびし|悲し|しょんぼり|がっかり|泣け|泣い|落ち込|残念|つらい|つらかった|切な|恋し|しんど|惜し|会いたくな|こたえ'),
    '平穏': re.compile(r'ほっと|ホッと|安心|落ち着い|力が抜け|和らい|楽にな|気が楽|ゆっくり|のんびり|もういいか|救われ|ああよかった|心地よ|穏やか'),
}


def _reported_only(event, draft):
    from .diary_dialogue import _key
    if not draft or len(draft) > 700 or not re.search('[？?]', draft):
        return False
    if dialogue_only(event, draft):
        return True
    # An explicitly reported clipped question can locate a conversation.
    # Never repeat a clipped question: its missing condition, object or
    # speaker may change its meaning. Require one unique source turn.
    if re.search('(?:です|でした|ました|ます|ません|でしょう|ましょう)か(?:[。．.\n]|$)', _narration(draft) or ''):
        return False
    source = [t for t in _turns(event, source=True) if t.question]
    echoes = [t for t in _turns(draft, source=False) if t.question]
    if len(source) != 1 or not 1 <= len(echoes) <= 2:
        return False
    full = _key(source[0].text)
    if len(echoes) == 2 and _key(echoes[0].text) != full:
        return False
    echo = echoes[-1]
    if not re.match('(?:と|って)(?:いう|言|聞|認め|声|尋ね|誘|提案|頼|伝え|返|書)', echo.after):
        return False
    tails = re.split(r'[、，,]|(?<=たら)|(?<=だら)', source[0].text)[1:]
    if len(echoes) == 2 and source[0].text.endswith('に' + echo.text):
        tails.append(echo.text)
    for tail in tails:
        # Check the complete final predicate. Do not drop a negation,
        # change a verb or accept a fragment in the middle of a turn.
        if len(tail) < (6 if len(echoes) == 2 else 7) or not full.endswith(_key(tail)):
            continue
        if tail == echo.text or re.sub('てもいいかな$', 'ていいかな', tail) == echo.text:
            return True
    return False


# A trailing attribution changes the voice of the entire preceding
# passage, even if it starts a new sentence.
_OTHER_VOICE = re.compile(
    r'から聞|に聞いた話|から教わ|に教わ|から教えられ|伝えられ|と聞いた|と、?聞かされた|と聞きました|'
    r'の話によ|の話だと(?!分か|わか|知っ|気付|気づ)|受け売り|と言っていた|って言ってた|から言われ|という話|との話|'
    r'(?:^|[。！!\n])(?:と(?!っさに|うとう|りあえず|きどき|ても|ころが)|って|だと|そう[、,])、?.{0,20}(?:話|言|聞|語|書|伝|教|述|連絡)|'
    r'訂正|取り消|やっぱり違|実は違|本当は違|解釈を変え|出力|指示通り|してください')


# Do not mirror a positive word that the writer denies, hopes for,
# attributes to somebody else or subsequently takes back.
_UNREALIZED = re.compile(
    r'(?:安心|ほっと|ホッと|落ち着|心地よ|気が楽|楽にな|嬉し|うれし|楽し|喜|笑|ほぐれ|和ら|力が抜け|よかった)'
    r'[^、。]{0,10}(?:ない|なかっ|なく|なさ|ずに|ません|しな|ないまま|わけ|どころ|できず|れず|たら|ほし|たい|ふり|はず|振り|そうだ|そうに|のに|できな|かも|るなら|だろう|だったら|ならば|願っ|反対|らしい|つもり|たかった)'
    r'|実は違|取り消|負け惜しみ|本心じゃ|まだまだ無理|思い違い|まちがい|嘘だった|うそだった|と言っただけ|に見えた|と思いきや')
_NEGATIVE_END = re.compile('悲し|寂し|さみし|落ち込|つら|辛い|苦し|無理|悔し|苦笑|泣|不安|怖い|怒っ|嫌だ|困っ|もう嫌|しんど|後悔|ぞっと|残念|傷つ|腹が?立|心配|がっかり|が気がかり')


def from_reported_episode(request, draft):
    """Only after the earlier readings failed. All output is built
    from the bound first-person text and goes through the normal checks.
    """
    from .diary_attention import _bound_source
    bound = _bound_source(request)
    if not bound:
        return None
    current = bound[1]
    event, memo = current.get('memo_action') or '', current.get('memo') or ''
    moods = set(current.get('emotions') or ())
    if (not 1 <= len(moods) <= 2 or not moods <= _SIGNALS.keys() or not 8 <= len(memo) <= 154 or _UNREALIZED.search(memo) or _OTHER_VOICE.search(memo)
            or not 1 <= len(event) <= 520 or not _safe(event, memo) or not _reported_only(event, draft)
            or _OTHER.search(memo) or _REPORTED.search(memo)
            or re.search('発言|引用|相手の|誰かの|人の気持ち|他人|伝聞|噂|本音|逆の意味|わざと|たくなかった|らしく|ふり|仕方なく|我慢|苦笑|強がり|思われ|嘲笑|怒られ|見せかけ|せいで|やめて|かのように|気のせい|笑われ|命じ|いじめ|言い聞かせ|心配させ|傷つ|何も感じ|言ったそう|言われただけ', memo)):
        return None
    lines = [p.text for p in _parts('memo', memo)]
    if not 1 <= len(lines) <= 4 or any(len(line) > 62 for line in lines):
        return None
    if any(_LATER.search(s) for s in lines[1:]):
        return None
    # Two self-reported emotions, possibly in one sentence. An initial
    # expectation is not proof that its imagined outcome occurred.
    if len(moods) == 2:
        clauses = lines
        if len(lines) == 1:
            clauses = re.split(r'(?<=分)、|(?<=けど)、|(?<=のに)、|(?<=たら)、|(?<=から)、', lines[0])
        if len(clauses) != 2 or not all(4 <= len(p) <= 41 for p in clauses):
            return None
        left, right = clauses
        signals = [{m for m in moods if _SIGNALS[m].search(line)} for line in clauses]
        if (any(len(group) != 1 for group in signals) or signals[0] == signals[1]
                or re.search('くなかった|しくない|ではなかった|じゃなかった|はしない|言ってた|喜んでた|笑ってた|させた|っていたら|のかな|かもしれない。', memo)):
            return None
        before, after = (next(iter(group)) for group in signals)
        if before == '喜び' and after == '不安':
            specific = re.fullmatch(r'(.{2,18})だけ、(.{3,21})', right)
            if specific and left.endswith('楽しみ') and specific[2].endswith('心配'):
                return f'「{left}」。その中で、気にかかるのは{specific[1]}なんですね。「{specific[2]}」というお気持ちも一緒に受け取りました。'
            if re.search('だけ|一つ|ひとつ|そこ|その点|ただ|でも|けど|ちょっと|少し', right):
                return f'「{left}」。その楽しみと一緒に、「{right}」という心配もあるんですね。' if '楽しみ' in left else None
        if before == '喜び' and after == '悲しみ' and re.search('期待|浮かれ|楽しみ|わくわく|ワクワク', left):
            earlier = left.removesuffix('分')
            return f'「{earlier}」。そう思っていたところに「{right}」と続くのが、Emlisにも切なく響きました。'
        if before == '不安' and after in ('喜び','平穏') and not _NEGATIVE_END.search(right):
            if re.search('たら|つかの間|あと|ところが|途端|すると|でも|一瞬|けど|てみると|そしたら|気づけば|分かった|いざ', memo):
                end = 'Emlisもほっとしました。' if after == '平穏' else 'Emlisも笑顔になりました。'
                return f'「{left}」。そこから「{right}」と思える時間になったと伺って、{end}'
        if re.search('そのあと|でも|それでも|けど|帰り|あとから|だったのに|なったら|してたら|気づいたら|帰って|今は|あれから', right):
            return f'「{left}」。そのときのお気持ちも、あとからの「{right}」も、どちらも大事に受け取りたいです。'
        return None
    mood, = moods
    if not all(_personal(x) for x in lines):
        return None
    hit = _SIGNALS[mood].search(lines[-1])
    if re.search('なかったら|楽しくない|嬉しくない|くなかった|といいな|かもしれない|らしかった|もしかして|気がする|はず|なわけない|かなと思|そうにして|喜んで|人のこと|あれが|かと思ったら', memo):
        return None
    left = lines[-2] if len(lines) > 1 else ''
    right = lines[-1]
    if len(left) > 40 or len(right) > 54:
        return None
    if not hit:
        # If a real wish or a question to oneself is still open, keep
        # it open. No cause or answer is extracted from the dialogue.
        if not left or not 6 <= len(right) <= 36:
            return None
        if mood == '不安' and re.search('かなあ?$|だろうか$|かもしれない$|どうしよう$', right) and re.search('まだ|何度も|どうして|不安|気にな|心配|前も|いつも|ずっと|昨日|今度|また|何回も', left):
            return f'「{left}」。そこから「{right}」と考えていらっしゃるんですね。まだ答えが出ないところが気にかかりますね。'
        if mood == '悲しみ' and re.search('たかったなあ?$|てほしかった$|言えばよかった$', right) and re.search('久しぶり|もう|今も|前は|いつも|最後|一度|昔|また|あの頃|何度', left):
            return f'「{left}」。そこまでのお話を伺うと、「{right}」というひと言が、Emlisには切なく響きます。'
        return None
    if left and (re.search('その場|声|即答|笑っ|返事|何とも|引き受け|その時|最初|頷い|うなず|断っ|言え|答え|拍手|思った|そっぽ|大丈夫', left)
                 and (re.search('たら|ふと|急に|やっと|だんだん|あと|後から|思い出|帰り|帰って|夜に|一人に|今ごろ|家で|突然', right))):
        # An intention, silence or a thought is not a reply. Even an
        # explicit response may have been interrupted before completion.
        if re.search('しよう|言おう|返そう|断ろう|と思っ|できな|言えな|返せな|つもり|する前|言う前|しそびれ|かけた|しない|せず|の途中', left):
            return f'「{left}」。そこから「{right}」と気持ちが動いていったんですね。'
        if re.search(r'(?:返事した|と答えた|引き受けた|と断った|うなずいた|頷いた)$', left):
            return f'「{left}」。そのときはそう応じられても、「{right}」というのは、あとからのことだったんですね。'
        return f'「{left}」。そのときのことと、続く「{right}」というお気持ちを一緒に受け取りました。'
    if mood == '不安' and left and re.search('心配|不安|気がかり|気にな', left) and re.search('そう|かな|かも|だろう|と思う|もし|たら|なると|すると', right):
        return f'「{left}」。実際にどんなときに困りそうなのか、「{right}」と、そこまで考えていらっしゃるんですね。'
    target = re.fullmatch('(.{5,38}?)(?:ことが|ところが|のが|ことは|のは|のって)、?([^、。]{3,23})', right)
    if target and _SIGNALS[mood].search(target[2]) and not re.search('のに|けど|他の|かどうか|では|みたい|じゃ|たら|ほしい|なら|あの人', target[1]):
        if mood == '喜び' and re.fullmatch('.{0,15}(うれし|嬉し)(い|かった)(なあ?)?', target[2]):
            if not re.search('嫌|悪|惨め|悔|失敗|馬鹿|笑われ|苦し|怒|泣|ひどい|困|なくて|蹴|負け', memo + event):
                return f'「{target[1]}」。そこが「{target[2]}」と伺って、Emlisも一緒に喜びたいです。'
    if not left and re.search('けど、|けれど、|のに、|たら、|とき、|あと、|から、|分、|ので、', right):
        earlier, _, later = right.rpartition('、')
        if len(earlier) >= 6 and len(later) >= 5 and _SIGNALS[mood].search(later) and not re.search('みたい|そうな|だろう|ないか|かも|そうだ|人の|相手|誰か', right):
            if re.search('やっと|少し|ちょっと|すごく|一番|いちばん|初めて|ふと|急に|じわじわ|いつも|何度|ずっと|何回|まだ|帰り|今も|あの時|あのとき', later):
                return f'「{earlier}」と振り返ったあとに続いた「{later}」。そこにお気持ちの動きを感じました。'
    if left and re.search('ずっと|何度も|初めて|前は|これまで|つい|そのとき|今でも|今も|いつも|前に|久しぶり', left + right):
        if re.search('だけ|こと|のが|のは|のに|たら|くれた|もらえ|言えた|していた|たとき|たあと|思い出', left + right) and not re.search('でも|だけど|というか|らしい|人の|笑われ|あの人|それなのに|かも', right):
            return f'「{left}」。そのことを伺うと、「{right}」というひと言がいっそう心に残ります。'
    return None


def _episode_scope(event, memo, draft):
    """A clipped question is only a trigger to discard a suggestion.
    The re-reading does not consume a word of the proposed response.
    """
    if not draft or len(draft) > 700 or len(event) > 560 or len(memo) > 210:
        return False
    if not re.search('[?？]', event) or not re.search('[?？]', draft):
        return False
    # A reaction consisting solely of an interjection and several
    # question marks is neither a question for Emlis nor its reply.
    exclamation = re.match(r'^(?:は|え|えっ|はあ)[?？]{2,5}(?=[ 　])', memo)
    if exclamation:
        if draft.count('「' + exclamation[0] + '」') != 1:
            return False
        draft = draft.replace('「' + exclamation[0] + '」', '')
        memo = memo[exclamation.end():].strip()
    if not _safe(event, memo):
        return False
    if _reported_only(event, draft):
        return True
    # A full stem from the start of a single question is safe to
    # *discard* when the proposed quotation also has a reporting verb.
    # Never use such a stem to infer a decision or a promised action.
    source = [turn for turn in _turns(event, source=True) if turn.question]
    echo = [turn for turn in _turns(draft, source=False) if turn.question]
    return (len(source) == len(echo) == 1 and len(echo[0].text) >= 6
            and source[0].text.startswith(echo[0].text) and echo[0].text.endswith(('で','に','から','まで'))
            and re.match('(?:と|って)(?:聞|言|尋|質問)', echo[0].after)
            and not re.search(r'(?:ます|です|でした|ました|しょう|ません)か(?:[。．.\n]|$)', _narration(draft) or ''))


def episode_focus(request, draft):
    """Find the writer's own emphasis across sentence boundaries.

    An emotion label alone cannot identify a cause. Select whole spans,
    including qualifiers and unresolved alternatives. At least one span
    must mark a change, a repetition, an appraisal or an open thought.
    Called only when the prior readers returned no candidate.
    """
    from .diary_attention import _bound_source
    bound = _bound_source(request)
    if not bound:
        return None
    current = bound[1]
    event, memo = current.get('memo_action') or '', current.get('memo') or ''
    moods = set(current.get('emotions') or ())
    if (not moods or len(moods) > 2 or not moods <= _SIGNALS.keys() or not _episode_scope(event, memo, draft)
            or re.search('第三者|他人|聞いた話|人の気持ち|他の人|伝聞|わざと|ふりを|強がり|仕方なく|心にもない|喜べない|言ってた|よかったのに|笑うしか|記事|小説|演じ|見せかけ|皮肉|言わされた|と言わせ|ざまあ|あざ笑|あとで否定|聞き間違い|別の話|関係ない|気のせい|独り言|言わないで|触れてほしく|扱わないで|だけど違|実は違|やっぱり違|ほめないで', memo)):
        return None
    parts = [p.text for p in _parts('memo', memo)]
    if not 1 <= len(parts) <= 5 or any(len(s) > 63 for s in parts) or _OTHER_VOICE.search(memo):
        return None
    if (_REPORTED.search(memo.replace('って聞き返し', 'と聞き返し'))
            or _UNREALIZED.search(memo.replace('落ち着かない', '') if moods == {'不安'} else memo)):
        return None
    # Keep the other person's behaviour out of a first-person
    # appraisal. Competing explanations are never ranked.
    possible = re.compile('かなあ?$|かも(?:しれない)?$|だろうか$|せいか|気もする|なのか|どうしよ|分からない|わからない|かどうか')
    temporal = re.compile('そのとき|その時|その場|最初|初め|即答|とっさに|先に|瞬間|さっき|あのとき|以前|前の|前は|あの頃|の頃|ずっと|今日|今朝|今夜|今は|今でも|今ごろ|帰り|帰って|あとから|後から|たびに|たら|夜に|しばらく|今まで|昨日|先週|前回|いつも|毎回|この前|いつの間に|来年|来月|この先')
    emphasis = re.compile('やっと|わざわざ|ちゃんと|せっかく|たった|だけ|ぐらい|くらい|ほんの|少し|ちょっと|ずっと|何度|何回|はじめて|初めて|最後|一緒|本当に|ほんと|こんなに|こんな|まさか|一番|いちばん|気づ|気付|分かった|しか|前に|もう|まで')
    contrast = re.compile('けど|のに|でも|それでも|だけど|それなのに|一方|が、|くせに|分、|だったのが|ところが|たら|はずが|実際|てみると')
    # Score the author's wording before looking at ordering. Another
    # person's sentence, hearsay or a fragment cannot win by being last.
    candidates = []
    for idx, s in enumerate(parts):
        if (not 5 <= len(s) <= 54 or _OTHER.search(s) or _REPORTED.search(s)
                or re.search('〜|言ってた|話してた|ってさ|言ったそう|と聞いた|人から|人の話|の話だと|ように見え|だそう|伝えられた|ようだった|らしく|と言わ|って言わ|のせいに|だとか|と言[うっ]|言ったのは|と言え|あの人の|彼の気持ち|相手の気持ち|誰かの|知らないけど|思われ|と話し|って話|ようにして|一人称|ふり|言ってね|してください|お願い$|言って$|と思わせ|勘違い|前言|覚えてないけど', s)
                or s.endswith(('、','とか','って','だったら','なのにね','なので','だけど','かもしれず','けれど','みたいな','けど','らしい'))):
            continue
        signals = {m for m in moods if _SIGNALS[m].search(s)}
        uncertainty = possible.search(s)
        time = temporal.search(s)
        stressed = emphasis.search(s)
        pivot = contrast.search(s)
        wish = re.search('ほしい|ほしかった|たかった|したい|会いたい|聞いてよ|聞いてほし|もう一度|言えばよかった|たいな|てみたい', s)
        if not (signals or uncertainty or time or stressed or pivot or wish):
            continue
        score = 5*bool(signals) + 3*bool(uncertainty or wish) + 2*bool(stressed) + 2*bool(time) + bool(pivot)
        candidates.append((score, idx, s, signals, uncertainty, time, stressed, pivot, wish))
    if not candidates or len(candidates) > 4:
        return None
    ranked = sorted(candidates, key=lambda e: (-e[0],e[1]))
    _, idx, point, signals, uncertain, when, stress, pivot, wish = ranked[0]
    if (any(re.search('訂正|(?<!こんなに)違う|やっぱり|気のせい|否定|今は平気|もう平気|取り消|反対|もう大丈夫|本当の|よく考えたら|本当は', x) for x in parts[idx+1:])
            or re.search('なかったことに|という設定|人のこと|のつもり|ではない|不安じゃ|なわけ|そういう意味|そう思ったのは|誰の話', memo)):
        return None
    # Two tentative readings cannot be combined to make a single fact.
    guesses = [s for s in parts if possible.search(s)]
    if guesses and '不安' in moods:
        open_line = next((p[2] for p in ranked if p[4] and len(p[2]) <= 40), None)
        if open_line:
            if '怒り' in moods and any(re.search('^自分に(?:腹が?立|怒|イライラ)', x[2]) and not x[4] for x in candidates):
                return f'ご自身に腹が立つ気持ちと、「{open_line}」という心配が、どちらもあるんですね。'
            if len(guesses) >= 2:
                return f'「{open_line}」。いくつも思い当たることがあると、どれとも決められないまま気になりますね。'
            if len(parts) > 1 and open_line == parts[-1] and not _OTHER.search(parts[-2]) and not _REPORTED.search(parts[-2]) and re.search('だったから|以前|前の|前回|先週|この前|何度も', parts[-2]):
                return f'「{parts[-2]}」。以前のことが頭に浮かんで、「{open_line}」と気になっているんですね。'
            return f'「{open_line}」。まだ分からないところを、あれこれ考えてしまいますね。'
    if guesses and len(guesses) >= 2 and signals and idx == 0 and not uncertain:
        return f'「{point}」。いくつか思い当たることがあっても、どれが理由かは決めずに、そのときのお気持ちを受け取りたいです。'
    # Keep a request distinct from a reaction. A positive outcome
    # does not imply consent to the way it happened.
    wants = [x for x in candidates if x[-1] and not x[4]]
    if len(wants) == 1 and '怒り' in moods and '喜び' in moods:
        positive = next((p for p in candidates if '喜び' in p[3] and p[1] < wants[0][1]), None)
        if positive and not re.search('ない|なかった|嫌|やめ|無理|嘲', positive[2]):
            return f'「{positive[2]}」。それと、「{wants[0][2]}」というお気持ちは別ですよね。'
    if any(_OTHER.search(x) for x in parts):
        return None
    if len(candidates) > 1:
        # Require two distinct statements. Preserve their original
        # order and avoid treating the first as the cause of the second.
        first, last = sorted(ranked[:2], key=lambda e:e[1])
        a,b = first[2],last[2]
        if len(a) + len(b) > 82 or (last[1] != first[1]+1 and _OTHER.search(memo)):
            return None
        if ('怒り' in moods and re.search('毎回|いつも|何度も|前も|この前も|昨日も|ばっかり', a+b) and (not guesses or re.search('毎回|いつも|昨日も|何度も', b))
                and not re.search('落ち着|許せ|気にしな|怒ってな|もういい|笑って|よかった|なかったら', a+b)):
            return f'「{a}」。そこに「{b}」と続くと、今回だけのことではないという思いが伝わってきます。'
        if guesses:
            return None
        later = ''.join(parts[last[1]:])
        if _NEGATIVE_END.search(later) or re.search('と言|らしい|そうだった|よかったら|むしろ|ほしい|みたいだった|だったら|なんて|そのはず', later):
            return None
        if ('平穏' in moods and '不安' in moods and '不安' in first[3] and '平穏' in last[3]
                and not re.search('なくて|なくな|なかった|なくし|言われ|逆に|くれな|ほっとできず', b)):
            if last[1]+2 == len(parts) and re.search('だけで、?こんなに違う$', parts[-1]) and _personal(parts[-1]):
                return f'「{a}」というときから、力が抜けるまでの間に、「{parts[-1]}」と思うほどの違いがあったんですね。' if '力が抜けた' in b else None
            return f'「{a}」。そのあとで「{b}」と伺うと、Emlisもほっとしました。'
        if ('喜び' in moods and re.search('気づ|身につ|できるよう|できた|読めた|言えた|書けた|終えた', b)
                and re.search('前に|初め|最初|先週|前回|初めて|やっと|気づ|分かった|何度も', a+b)
                and not re.search('嫌|苦|仕方なく|残念|泣|落ち込|うまくいか|できず|できなかった|けれど|無理|させられ', b)):
            if last[1]+2 == len(parts) and re.search('身につく|できるもの|できるんだ', parts[-1]) and _personal(parts[-1]):
                return f'「{b}」。前との違いにご自身で気づいて、「{parts[-1]}」と思えたことが、Emlisもうれしいです。'
            return f'「{a}」。そこから「{b}」とご自身で感じられたことが、Emlisもうれしいです。'
        if '喜び' in moods and re.search('にやにや|笑み|笑った|うれし|嬉し|楽しかった', a+b) and not re.search('怒り|嫌|悪|諦め|悔し|苦笑|くなかった|なかったら|笑うしか|笑われ|泣|つら|無理|しんど|不安|ほしくなかった', a+b):
            if last[1]+2 == len(parts) and '思い出' in b and re.search('(?:予定|計画|未来|話).{0,16}(?:私|自分|僕|わたし)(?:がいる|もいる|も入ってる)$', parts[-1]):
                return f'「{parts[-1]}」。そう思いながら、あとから「{b}」と伺って、Emlisも笑顔になりました。'
            return f'「{a}」。そのあとに続く「{b}」と伺って、Emlisも笑顔になりました。'
        if first[5] and last[5] and not re.search('指示|個人情報|秘密|迷惑|やめて|そうに見え|苦笑|皮肉|無理|嘘', memo):
            if '平穏' in moods and re.search('今は心地よ|今は穏やか', b) and re.search('頃|以前|前は', a):
                return f'「{a}」。あの頃と今とで、時間の感じ方が変わったんですね。「{b}」という言葉に、Emlisもほっとしました。' if re.search('時間|一日|毎日|長かっ|短かっ', a) else None
            return f'「{a}」。そのときのことと、「{b}」という今のお話を、重ねて読ませていただきました。' if re.search('今朝|今は|今日|今の|今も|今回は', b) else None
        if '不安' in last[3] and 'ありがた' in a and b.startswith('でも') and not re.search('なかっ|じゃない|くない|なくなった|なくて|嫌|ふり', a+b):
            return f'「{a}」。ありがたく思えたことと、「{b}」という気がかりは、同時にあってもおかしくないですよね。'
        if (first[3] or last[3] or first[7] or last[7]) and (first[5] or last[5] or first[6] or last[6]):
            return f'「{a}」。そう書いたあとに続く「{b}」にも、お気持ちが表れていますね。'
    if len(parts) == 1 and signals and (pivot or when or stress) and not uncertain and not _OTHER.search(memo):
        if stress and len(point) > len(stress[0])+5:
            return f'「{point}」。とくに「{stress[0]}」のところに、今回のお気持ちが表れていますね。'
        if pivot and len(point) > 12:
            return f'「{point}」。そのひと言の中に、気持ちの移り変わりが伝わってきます。'
    return None


def _short_report(event, draft):
    """Discard only a recognisable reported fragment, never an open question."""
    from .diary_dialogue import _key
    spoken = [x for x in _turns(event, source=True) if x.question]
    proposed = [x for x in _turns(draft, source=False) if x.question]
    if len(spoken) != 1 or len(proposed) != 1:
        return False
    short = proposed[0]
    if not re.match(r'(?:と|って)(?:指摘|尋|聞|言|質問|声|誘|頼|確認|訊|問)', short.after):
        return False
    if re.search('(?:です|でした|ました|ます|ません|でしょう)か(?:[。．.\\n]|$)', _narration(draft) or ''):
        return False
    original, echo = _key(spoken[0].text), _key(short.text)
    if not 7 <= len(echo) < len(original):
        return False
    # A unique suffix with the same predicate and polarity. No content of
    # this question (including the omitted phrase) is used in the reply.
    if original.count('ちょっと') == 1 and original.replace('ちょっと', '').endswith(echo):
        return not re.search('ない|なかっ|ぬか|ずに|ません|以外|だけ|嫌', original[:len(original)-len(echo)])
    return original.endswith(echo) and not re.search('ない|なかっ|ぬか|ずに|ません|以外|だけ|嫌', original[:-len(echo)])


def separate_appraisal(request, draft):
    """Read the two sides of a contrast in the writer's own words.

    Never use an emotion selection to supply a cause. In particular, the
    left span can be a spoken response, not the writer's feeling at all.
    Only pair full adjacent statements or an explicitly marked clause.
    """
    from .diary_attention import _bound_source
    bound = _bound_source(request)
    if not bound or not draft or len(draft) > 700:
        return None
    cur = bound[1]
    event, memo = cur.get('memo_action') or '', cur.get('memo') or ''
    moods = set(cur.get('emotions') or ())
    if (not 1 <= len(moods) <= 2 or not moods <= _SIGNALS.keys()
            or not 9 <= len(memo) <= 118 or not 4 <= len(event) <= 520
            or not _safe(event, memo) or _OTHER.search(memo) or _OTHER_VOICE.search(memo)
            or _REPORTED.search(memo) or not (_reported_only(event, draft) or _short_report(event, draft))
            or re.search('聞いた話|かもしれ|だろうか|なのかな|あの人の|相手の気持ち|(?<!ばか)らしく|誰かの|人の話|そうだった|のだそう|事実は|そうに|らしい|わざと|作り笑|されただけ|ふり|そう思ったのは|本当は|言っていた|言ってた|伝聞|記事|物語|小説|演じ|言わせ|嘘|なかったこと|後で否定|違った|人の気持ち|言わないで|触れないで|書かないで|知らないけど|指示|言い聞かせ|人から|と言われ|って言われ|そうでも|結局違|忘れてほし', memo)):
        return None
    lines = [p.text for p in _parts('memo', memo)]
    if not (1 <= len(lines) <= 3 and all(3 <= len(line) <= 64 for line in lines)):
        return None
    point = lines[-1]
    # A final emotion may be attached to an encounter within that sentence,
    # not to the decision or reply in its first clause.
    turn = re.fullmatch(r'(.{4,30}?(?:答えた|言えた|返事した|断った|返した|笑った|うなずいた|言った))(?:のに|けど|けれど)、?(.{4,38}(?:たら|瞬間|とき|途端|時に))、?(.{3,24})', point)
    if turn and not _UNREALIZED.search(memo) and any(_SIGNALS[m].search(turn[3]) for m in moods):
        return f'「{turn[1]}」。そのときはそうお返事をしても、あとになって「{turn[2]}、{turn[3]}」と、気持ちが動いたんですね。'
    if len(lines) == 1:
        split = re.fullmatch(r'(.{5,34}?)(?:んだけど|けれども|けれど|けど|のに|一方で|というより|それでも)、(.{5,52})', point)
        if not split:
            return None
        before, point = split.groups()
    else:
        before = lines[-2]
    if len(before) + len(point) > 76 or before.endswith(('から、', 'とか', 'かも', 'みたいな', 'だけど')):
        return None
    signal = {m for m in moods if _SIGNALS[m].search(point)}
    if ('不安' in signal and re.search('ありがた|よかった|嬉し|うれし|助かっ|ほっと', before)
            and re.search('でも|けど|一方|思うと|考えると|なのに', memo)
            and not re.search('なかった|なくて|くない|なくなった|嘘|嫌|無理|たらよかった|のにな|不安はない|心配ない|気にならない', before+point)):
        return f'「{before}」。そう思うことと、「{point}」という気がかりは、両方あっていいと思います。'
    if _UNREALIZED.search(memo):
        return None
    if '悲しみ' in signal and re.search('気にならない|気にしてない|構わない|どうでもいい|気にしていない', before):
        return f'「{before}」。それよりも、「{point}」というところに、お気持ちが向いていたんですね。'
    if '怒り' in moods:
        if re.search('何度も|何回も|夜中まで|ずっと|時間をかけ|やっと|わざわざ|せっかく', before) and re.search('私が|私の|自分|目の前|言い方|よくそんな|言える|言われ|横にい', point):
            return f'「{before}」。そこまでのお話を聞くと、「{point}」というひと言に、腹が立つお気持ちが伝わってきます。'
        if '悲しみ' in moods and re.search('ごめん|謝|一言|ひと言', point) and re.search('なくて|なかった|もない|もなく', point) and re.search('楽しみ|期待|待って', point):
            return f'「{point}」。楽しみにしていた分、そのひと言がなかったことがこたえますね。' if '楽しみにして' in point and re.search('(?:一言|ひと言)(?:も|すら)(?:なく|なかっ|ない)', point) else None
    # Stay with the writer's contrast when a precise cause is unavailable.
    if '平穏' in moods and re.search('力が(?:す[ーう]?っと|ふっと|すとんと|少し|やっと|ようやく)抜けた', point):
        signal.add('平穏')
    if not signal:
        return None
    if ('平穏' in signal and not _NEGATIVE_END.search(point) and not re.search('嫌|怒り|苦し|無理|しんどい|つらい|泣いて', before)
            and re.search('ほっとした|力が.{0,6}抜けた|落ち着いた|気が楽になった|安心した', point)
            and re.search('私には|自分には|したら|たら、|しばらく|やっと|ようやく|ちょうど|いつの間に', memo)):
        return f'「{before}」。そのあとで「{point}」と伺って、Emlisまでほっとしました。'
    if re.search('たのに|けれど|けど|でも、|はずだった|思っていた|つもりだった|一方で|ところが|実際には|ほんとは', memo):
        return f'「{before}」。そのときのお気持ちと、続く「{point}」の両方を大切にしたいです。' if any(p.search(before) for p in _SIGNALS.values()) else None
    return None
