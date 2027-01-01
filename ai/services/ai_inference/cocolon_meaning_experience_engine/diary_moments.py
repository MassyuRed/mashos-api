"""Read a change of perspective across a short first-person account.

Only the writer supplies the two moments. Reported questions can explain
why a proposal was rejected, but never supply an answer, a motive, or
words for the new reply. This reader has no history or model of its own.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .diary_alignment import _parts
from .diary_attention import _bound_source, _narration
from .diary_dialogue import _OTHER as _PERSON, _turns
from .diary_follow import _checked
from .diary_link import _OTHER_VOICE, _REPORTED, _reported_only, _safe

_OTHER = re.compile(_PERSON.pattern + r'|(?:監督|店長|社長|上長|コーチ|顧客|リーダー|同級生|同期|仲間|本人|誰か|あの方|他の人|連れ)[はがも]')

# The action can belong to another person, but the appraisal must belong
# to the writer. A reported desire followed by 言ってくれたのが is the
# object of the writer's feeling, not an intention of the writer.
_UNCLEAR = re.compile(
    r'伝聞|自分の話では|誰かの|他人の|人の気持ち|聞いた話|と聞いた|と聞き|言ってた|そう言|とのこと|'
    r'そうだった|と言われ|だそう|らしい|らしく|かもしれない|見えただけ|ように見え|思われ|と言わせ|'
    r'という話|という設定|想像の話|夢の中|だとしたら|もしも|のつもり|気のせい|誰だか|が言って|が話して|そうだと|人づて|受け売り|勘違い|と思ってたけど違|言わされた|と思いきや|って話|聞いたところ|と聞かされた|と教わった|人のせい|'
    r'皮肉|ふり|強が|苦笑|無理やり|だけの話|聞かないで|って言われ|今のは|そうじゃ|実は違|実際は違|話は別|'
    r'訂正|撤回|取り消|どうでもいい|触れないで|嘲笑|笑われ|嫌々|どうせ|褒めないで|ほめないで|人のこと')
_LATER = re.compile(
    r'^(?:翌|次の|あとで|後で|夜に|夕方|今朝|朝に|今夜|今は|今日は|[一二三四五六七八九十何0-9０-９]+(?:分|時間|日|週間|年)後|'
    r'しばらく|後から|あとから|その後|そのあと|あれから|ようやく|やがて|結局|帰り|帰宅|帰って|家に|家で|'
    r'途中から|遅れて|さっき|寝る前|朝にな|日が|昼に|昼休み|午後|その晩|それから|今になって)')
_DENIED = re.compile(
    r'ばよかった|たらよかった|のは.{1,12}(?:だけ|の方|さん|くん|姉|妹|弟|兄|親|父|母|彼|娘|息子|友人)|'
    r'とは思え|とは思わ|できず|なれず|かな[ぁあ]?$|はず|かも|なれば|のだろう|てほしい|られなかった|くもな|'
    r'だったら|れたら|たそう|そうだ$|たい$|かどうか|たくて|に見え|だったそう|しくはな|と言うだけ|というだけ|'
    r'ないふり|なくなかった|気もしない|なわけ|もんか|なかったこと|くなかった|くない|ではなかった|'
    r'と思っただけ|と思わせ|かのように|はずなのに|ということにした|どころ|なったらな|ためだったら|'
    r'たふり|なかったら|ふりを|なりたかった|したかっただけ|(?:なり|し)そうだった')
_SELF = r'(?:自分|私|わたし|僕|俺|あたし|こっち|自分の方)'
_RECEIVED = re.compile(r'(?:て|で)くれた(?:こと)?(?:と知(?:って|り|ったら)|のを知って|と分かって|とわかって|と気づいて|と聞いて|からだと知って)')
_TURN = re.compile(r'(?:[たっ]たら|いたら|したら|見たら|聴いたら|聞いたら|てみたら|くと|見ると|ると|ったとき|った時|知って|ってから|してから|た途端|瞬間|たあと|た後|ていて|いて|知り|わかって|分かって|気づいて|気づき)')
_SIGNS = {
    '喜び': r'うれし|嬉し|楽し|浮き立|わくわく|ワクワク|胸が弾|喜んだ|気分が上が|頬が緩|にやけ|にやにや|よかった|ありがた',
    '悲しみ': r'悲し|寂し|さみし|がっかり|がっくり|しょんぼり|落ち込|切な|涙|泣いて|泣け|ショック|つらかっ',
    '不安': r'心配|不安|緊張|身構え|どうしよう|気がかり|こわかっ|怖かっ|固まっ|どきどき|ドキドキ|そわそわ|はらはら|ハラハラ|怖い|焦っ',
    '怒り': r'腹が?立|いらっと|イラッと|イライラ|いらいら|悔し|むっと|ムッと|頭にき|はらわた|引っかか',
    '平穏': r'ほっと|ホッと|心が静ま|穏やか|落ち着い|安心し|気が楽|力が.{0,6}抜け|のんびり|ゆるん|ほぐれ',
}
_SIGNS = {key: re.compile(value) for key, value in _SIGNS.items()}
_NOT_REAL = re.compile(
    r'(?:喜ん|落ち着|安心|ほっと|嬉し|うれし|楽し|心配|悲し|寂し|腹が立|不安|怖|気がかり|泣|心が静ま)'
    r'[^、。]{0,9}(?:ない|なかっ|なく|できず|られず|ません|させ|しな|わけ|そうに|ほし|そうな顔|といい|たい|だろう|みたいだ|てほし)')
_STOP = re.compile(r'(?:けど|なのに|だけど|から|そうな|したら|のが|かもしれず|つもりで|って|なら|とか|のに|、|ように|とも|なければ|らしく)$')


@dataclass(frozen=True)
class Moment:
    words: str
    feeling: str
    start: int

    @property
    def before(self):
        return self.words[:self.start]

    def focus(self):
        """Retain degree words and the predicate; shorten only at a clause edge."""
        cuts = [m.end() for m in re.finditer('、', self.before)]
        for edge in reversed(cuts):
            if 9 <= len(self.words[edge:]) <= 33:
                return self.words[edge:]
        return self.words


def _read(words, moods):
    if _DENIED.search(words) or _NOT_REAL.search(words) or _STOP.search(words):
        return None
    matches = [(key, pat.search(words)) for key, pat in _SIGNS.items() if key in moods]
    found = [(key, m) for key, m in matches if m]
    if len(found) != 1:
        return None
    key, m = found[0]
    if _OTHER.search(words):
        # The other person's behaviour is an embedded object, and must
        # end before the writer's feeling. Retain the whole subject.
        if not _RECEIVED.search(words[:m.start()]) or _OTHER.search(words[m.start():]):
            return None
        if len(_OTHER.findall(words)) != 1:
            return None
    if re.search(r'みたいな顔|の気持ち|の様子|そうな顔|って言|と言っ|気持ちらし|そうに見|そうにし|そうだった', words[m.start():]):
        return None
    return Moment(words, key, m.start())


def _reported(event, draft):
    """Match one clipped reported question; the entire draft is discarded."""
    if not draft or len(draft) > 700 or not re.search('[?？]', event):
        return False
    outside = _narration(draft)
    if outside is None or re.search(r'(?:ます|です|でした|ません|ました|でしょう)か(?:[。．.\s]|$)|聞かせてください|教えてください', outside):
        return False
    if _reported_only(event, draft):
        return True
    source = [t for t in _turns(event, source=True) if t.question]
    echo = [t for t in _turns(draft, source=False) if t.question]
    if len(source) == 2 and 2 <= len(echo) <= 3:
        # Two different questions in an exchange. A second quotation of
        # the reply must match it too. Never restore the omitted count.
        if not re.match(r'(?:と|って)(?:送|誘|聞|尋|訊|書)', source[0].after):
            return False
        initial = re.sub(r'(?:一回|一度|１回|1回)(?=集ま|会|行|試|話|やっ)', '', source[0].text)
        return (len(initial) >= 5 and echo[0].text in (source[0].text, initial)
                and source[0].text != source[1].text
                and all(t.text == source[1].text for t in echo[1:]))
    if len(source) != 1 or len(echo) != 1:
        return False
    if not re.match('(?:と|って)(?:聞|尋|話|誘|声|言|訊|問|提案)|という(?:言葉|質問|声|ひと言)', echo[0].after):
        return False
    tail = re.sub('(?<=ます)か$', '', echo[0].text)
    original = source[0].text
    # A topicalised direct object can be restored in reported speech.
    topic = re.fullmatch(r'(?:この|あの|その)([一-龥々ぁ-んァ-ヶー]{2,9})、(.{6,40})', original)
    if topic and echo[0].text == topic[1] + 'を' + topic[2]:
        return True
    if not 5 <= len(tail) < len(original) or not original.endswith(tail):
        return False
    omitted = original[:-len(tail)]
    if len(tail) == 5 and not re.fullmatch('.{1,38}[、，,](?:今日は|今は|明日は|今回は)', omitted):
        return False
    return (bool(re.search(r'(?:[、，,]|それって|これって|って|は|を|なら|私と|僕と|自分と)$', omitted))
            and not re.search('なかっ|ない|いけな|ません|だけ|なければ|以外|ずに|嫌', omitted))


def _echoed_word(event, memo, moods):
    # The word that mattered was actually in the question, and quoted
    # separately by the author. It is not a newly agreed arrangement.
    if moods != {'喜び'}:
        return None
    turns = [t.text for t in _turns(event, source=True) if t.question]
    match = re.fullmatch(r'もう「([^「」！？?。]{2,10}も)」(?:なんだ|なんだな|かあ|なんだね)[。！\n]+(.{5,36}(?:いい気がする|ようかな|たいな|みたいな))。?', memo)
    if not match or len(turns) != 1 or not turns[0].startswith(match[1]):
        return None
    word, future = match.groups()
    if (not _safe(event, memo.replace('「', '').replace('」', '')) or _OTHER.search(future)
            or not re.search(r'(?:自分|私|わたし|僕|俺|こっち)から', future)
            or not re.search(r'たまたま|偶然|初めて', _narration(event) or '')):
        return None
    prior = re.search(r'(?:昨日は|きのうは|この前は)?(?:たまたま|偶然)(?:一緒になった|会った|隣になった|居合わせた|一緒だった|顔を合わせた)(?:だけ)?', _narration(event) or '')
    if not prior or _OTHER.search(prior.string[:prior.start()].split('。')[-1]) or re.search('嫌|気まず|困る|断り|なくて|苦手|無理|じゃない|ほしくない', future):
        return None
    return f'「{prior[0]}」。それがもう「{word}」なんですね。「{future}」と伺って、Emlisまでうれしくなりました。'


def _perspective(first, last, moods):
    if any(_DENIED.search(line) or _NOT_REAL.search(line) for line in (first, last)):
        return None
    if '不安' in moods and '平穏' in moods and not _OTHER.search(first) and _SIGNS['不安'].search(first):
        own = re.search(r'(途中から|後半|それから|最後|その後|そのあと)(?:に|は|には)?(' + _SELF + r'(?:も|は|が).{3,30}(?:聞けた|話せた|言えた|笑えた|質問できた|尋ねられた|相談できた))$', last)
        if own and not re.search('無理に|つもり|言わされ|聞かされ|代わりに|仕方なく', last):
            timing = own[1] + ('は' if own[1].endswith('から') else 'には')
            return f'「{first}」。{timing}「{own[2]}」と伺って、Emlisもほっとしました。'
    if _OTHER.search(first + last):
        return None
    if '不安' in moods:
        worry = re.fullmatch(r'(.{3,22}た)(?:けど|けれど|のに)、(.{4,32}(?:たらどうしよ[うぅ]?|かもしれない|どうなったかな))', first)
        if worry and re.search(r'(?:たびに|度に|何度も|何回も|つい|ずっと).{1,24}(?:しまう|ちゃう|ている|てる|直す)$', last):
            return f'「{worry[1]}」あとも、「{worry[2]}」と気にかかっているんですね。{last}のも無理はないと思います。'
    if re.search('失敗か|だめか|ダメか|うまくいかな|気に入らな|ばっかり|ばかり', first) and '平穏' in moods:
        change = re.fullmatch('(.{3,26}見たら)、(.{4,30})(?:に|と)思えてきた', last)
        if change and re.search('そう|かも|このまま', change[2]) and not _NOT_REAL.search(last):
            return f'「{first}」。{change[1]}「{change[2]}」と思えてきたんですね。同じものの見え方がふっと変わる瞬間が伝わってきました。'
    return None


def _progression(early, late, event):
    a, b = early.words, late.words
    if early.feeling == late.feeling or not (_LATER.search(b) or _RECEIVED.search(b) or _TURN.search(late.before.rstrip('、'))):
        return None
    if not _LATER.search(b) and re.search(r'以前|それより前|あの頃|もともと|昨日|さっきは|先週|去年|初めは', b):
        return None
    if re.search('(?:と思ったら|はずだったのに|というのは違|気持ちにはなれ|と言っただけ|何も感じ|人のこと|代わりに|の真似|と言いながら|知らないうちに|と勘違い|うれしくは|くもない|れなかった|思い出しただけ|そうなだけ|悲しくも|回想|の話だ|見せただけ)', a+b):
        return None
    if re.search('死|暴力|自傷|復讐|悪口|泣かせ|裏切|見下|嫌がらせ|失敗してほし|ざまあ|思い込んだだけ', a+b):
        return None
    if late.feeling == '喜び':
        if _RECEIVED.search(b) and early.feeling in ('怒り','不安'):
            rethink = re.fullmatch('(.{2,20})かと、?(.{3,20})', a)
            if rethink and re.search('と知(?:り|って)', b):
                action, _, rest = re.split('(と知(?:り|って))、?', b, maxsplit=1)
                return f'「{rethink[1]}か」と思って{rethink[2]}んですね。「{action}」と知ったあとの「{rest}」に、Emlisまでうれしくなりました。'
        if early.feeling == '悲しみ':
            prior = re.fullmatch('(.{3,23}のに)と、?(.{4,17})', a)
            if prior and re.search('胸が弾|うれし|嬉し|楽しい', b):
                # What the other person suggested can matter again. Only
                # use a noun that the writer independently acted on later.
                shared = re.match(r'(.{1,7})、([一-龥々ぁ-んァ-ヶー]{2,8})に沿って(.{3,38}(?:したら|いたら))、(.{3,14})$', b)
                if shared and any(t.question and t.text.startswith(('この'+shared[2]+'、', shared[2]+'、')) for t in _turns(event, source=True)):
                    return f'「{prior[1]}」と、{prior[2]}んですね。{shared[1]}、その{shared[2]}に沿って{shared[3]}「{shared[4]}」と伺って、Emlisもうれしくなりました。' if re.search('描き|書き|付け足|編|縫|彫', shared[3]) else None
                return f'「{prior[1]}」と、{prior[2]}んですね。それだけに、「{b}」と伺って、Emlisもうれしくなりました。'
        if early.feeling in ('不安','悲しみ','怒り'):
            return f'「{early.focus()}」というところからのお話だったので、「{b}」と聞いて、Emlisまでうれしくなりました。'
    if late.feeling == '悲しみ':
        if early.feeling == '平穏':
            return f'「{a}」。そのあとの「{b}」というお話が、Emlisにはいっそう切なく響きました。'
        if early.feeling == '喜び':
            return f'「{early.focus()}」。そのときのうれしさを伺うと、あとからの「{b}」というお話が切なく響きました。'
    if late.feeling == '不安' and early.feeling == '喜び':
        spoken = re.fullmatch('(.{2,21})(と言ってくれた|と伝えてくれた|と申し出てくれた)のが、?(.{3,25}(?:うれし|嬉し)かった)', a)
        if spoken and re.search('見て|聞いて|眺め|見守', b):
            return f'「{spoken[1]}」{spoken[2]}のが、{spoken[3]}んですね。いざ見守るときの「{b}」というお気持ちも、よく伝わってきます。' if '見て' in b or '見守' in b else None
        if re.search('少し|ちょっと|ほんの', a) and re.search('ひどく|すごく|とても|かなり|すごい|強く', b):
            if a.startswith(('やっと', 'ようやく')) and '、' in a:
                wish, joy = a.split('、', 1)
                if wish.endswith('と') and joy.endswith('た'):
                    return f'「{wish[:-1]}」と、{joy}んですね。その「{wish[:3] if a.startswith("やっと") else "ようやく"}」がある分、「{b}」というお話が、Emlisには重く響きました。'
            return f'「{a}」。そのときのお気持ちも、「{b}」という不安も、両方を大切にしたいです。'
        return f'「{a}」。そのときのうれしさと、あとから「{b}」と感じたことは、どちらも大事にしたいです。'
    if late.feeling == '平穏':
        if early.feeling == '悲しみ' and re.search('最後|終わり|もう会え|別れ|離れる', a):
            if '最後' in a and '少しずつ' in b and '、' in b:
                time, later = b.split('、', 1)
                return f'「{a}」んですね。{time}には「{later}」と伺って、Emlisも少しほっとしました。' if time.endswith(('頃','ころ','夕方','夜','朝')) else None
            return f'「{a}」んですね。「{b}」という時間もあったと伺って、Emlisは少しほっとしました。'
        if early.feeling in ('不安','怒り'):
            return f'「{early.focus()}」というところから「{b}」と伺って、Emlisもほっとしました。'
    return None


def _invitation(event, memo, draft, moods, bare):
    # The writer's rhetorical question expresses a wish. It is neither
    # a new question from Emlis nor proof of deliberate exclusion.
    if not moods <= {'悲しみ', '怒り'} or re.search('[「」『』?？]', event):
        return None
    note = re.fullmatch(
        r'((?:せめて)?(?:一言|ひと言)?(声を?かけ|誘っ)てくれても(?:よくない|いいじゃん|よかったんじゃない))'
        r'[？?]\s*(?:どうせ)?([^。、！？?「」]{0,20}(?:行けなかった|行けない|参加できなかった|参加できない))けど(?:さ|ね|な)?。?', memo)
    if (not note or _OTHER.search(memo) or _UNCLEAR.search(note[3])
            or re.search('誘わ|来な|言われ|聞いた|聞かれ|と言|って言|言った|思わな', note[3]) or not _safe(event, note[3])):
        return None
    if not re.search('集ま|集まり|打ち上げ|飲み会|ご飯|同窓会|忘年会|食事会|ランチ|遊びに', event):
        return None
    if bare:
        if not re.search(r'Emlis\s*も.{0,80}感じている', draft) or re.search('[？?]', draft):
            return None
    else:
        echoed = [t for t in _turns(draft, source=False) if t.question]
        if (len(echoed) != 1 or echoed[0].text != note[1]
                or not re.match('と(?:思|感じ|書)', echoed[0].after)
                or re.search('(?:ます|です|でした|ません|ました|でしょう)か|教えてください', _narration(draft) or '')):
            return None
    wish = '誘って' if note[2] == '誘っ' else '声をかけて'
    return f'「{note[3]}」と思っていても、行けるかどうかと、{wish}ほしかったことは別ですよね。'


def _plans(event, memo, moods):
    """Plans stay prospective even when the proposal uses the past tense."""
    if '喜び' not in moods or _OTHER.search(memo) or _REPORTED.search(memo):
        return None
    lines = [line.strip() for line in re.split('[。！!\n]+', memo) if line.strip()]
    if len(lines) != 2 or not all(4 <= len(line) <= 50 for line in lines):
        return None
    first, last = lines
    # A proposed next step following a reported invitation is still
    # the author's plan. Do not decide who accepted the invitation.
    plan = re.fullmatch(r'(.{2,12}(?:までに|に向けて))(.{2,25})[、，,](.{2,16}(?:しとく|しておく|してみる|しよう|やっておく|する))', first)
    if (plan and moods == {'喜び'} and re.fullmatch(r'(?:久々に|久しぶりに|また|すごく|ちょっと|今から)?(?:燃えてい?る|わくわくしてい?る|楽しみだ|楽しみ)', last)
            and not _DENIED.search(first) and not re.search('嫌|無理|仕返し|負か|復讐', first)
            and any(t.question and re.match('(?:と|って)(?:誘|聞|申し込|声をかけ)', t.after)
                    for t in _turns(event, source=True))):
        return f'「{first}」と、もう次にやることが浮かんでいるんですね。「{last}」という言葉から、その勢いがEmlisにも伝わってきました。'
    # A tentative wish and uncertainty about another person's answer
    # can coexist. There is no acceptance or agreed date to report.
    tentative = re.fullmatch(r'(?:そこまで|それ|そんなこと|まだ何も)(?:は)?考えて(?:い)?なかった(?:笑|w)?[ 、　,]*(?:でも|けど)(.{2,28}たい(?:かも|なあ?|気がする))', first)
    waiting = re.fullmatch(r'(.{1,16}(?:返事|反応|返答|返信))が気にな(?:る|ってい?る)', last)
    if (tentative and waiting and moods == {'喜び', '不安'}
            and not re.search('たくない|やめ|断り|無理|嫌|怖い|たくなかった', first)):
        return f'そこまでは考えていなかったのに、「{tentative[1]}」と思い始めたんですね。少し楽しみな分、{waiting[1]}も気になりますよね。'
    return None


def _reconsider(event, memo, draft, moods):
    """Separate the scene from the writer's subsequent appraisal.

    Only use a reported detail in its original direction. In particular
    a later effort cannot have caused an earlier measurement. Do not
    make an unstated explanation out of a missing quantity.
    """
    if (re.search('[「」『』?？]', memo) or _REPORTED.search(memo) or _UNCLEAR.search(memo)
            or not _safe(event, memo) or re.search('取消|訂正|嫌味|皮肉|強が|代わりに|わざと', event)):
        return None
    words = [v.strip() for v in re.split(r'[。！!\n]+', memo) if v.strip()]
    if not 1 <= len(words) <= 4 or any(len(v) > 60 for v in words):
        return None
    first, last = words[0], words[-1]
    # A gap is not a score gained, a count of actions, or a cause.
    gap = re.fullmatch(r'(?:あと|後)([0-9０-９一二三四五六七八九十]{1,4})(点|秒|分|本|問|人|票|枚|回|個|キロ)', first)
    if (gap and 2 <= len(words) <= 3 and '怒り' in moods and not _OTHER.search(memo)
            and re.match(r'(?:ほんとに|本当に|すごく|ちょっと|とても)?悔しくて', words[1])
            and re.search('(?:直した|やり直した|見た|振り返った|練習した|調べた)$', words[1])
            and (len(words) == 2 or re.fullmatch(r'.{1,13}(?:なら|だと|では)(?:できる|解ける|いける)のに', last))
            and re.search(r'[0-9０-９]+\s*' + gap[2], event) and re.search('達成|乗り越え|原動力|伸び|向上|増え|上が', draft)):
        contrast = f'「{last}」と思うと、' if len(words) == 3 else ''
        return f'{contrast}「{first}」がなおさら悔しいですよね。「{words[1]}」と伺って、そのままにはしておけなかったお気持ちが伝わってきました。'
    if moods == {'不安'} and not _OTHER.search(memo):
        # An already corrected item and other possible mistakes are not
        # the same thing. Correction is not evidence of relief.
        unresolved = re.fullmatch(r'(.{1,10}たいのに)[、，,]?((?:ほか|他)にも.{2,25}(?:そうで|かと|気になって))(.{1,12}(?:ない|なかった))', first)
        if (len(words) == 1 and unresolved and re.search('直してくれた|直してもらった|修正してもらった|訂正してくれた', event)
                and (unresolved[3] not in draft or re.search('安心|ほっと|一安心|解消', draft))):
            return f'気づいた分は直してもらえても、「{unresolved[2]}{unresolved[3]}」んですね。「{unresolved[1]}」というお気持ちが、なおさら切実に伝わってきます。'
        # X に ... って聞いたら is not a question asked by X.
        lingering = re.fullmatch(r'((?:帰って|帰宅して|家に着いて|終わって|帰ってきて)からも)(.{1,19}が頭から離れない)', last)
        if (len(words) == 2 and lingering and re.search('(?:見え|聞こえ|気づい|わかっ|分かっ)てなかった$', first)
                and re.search('に.{2,25}(?:って|と)聞いたら', event) and '聞かれ' in draft):
            return f'「{first}」と気づいたときのことが、{lingering[1]}残っているんですね。「{lingering[2]}」ほど、気がかりなのですね。'
    if len(words) == 2 and '平穏' in moods and not _OTHER.search(memo):
        perspective = re.fullmatch(r'(.{2,24}で見たとき)より、(.{1,24}で見る方が(?:ずっと|少し|とても)?(?:いい|好き|落ち着く))', first)
        if (perspective and re.fullmatch('(?:今度|次)は.{2,28}(?:ろう|よう|たい)', last)
                and re.search('見せられ|つなが|きっかけ|その瞬間', draft)):
            return f'「{perspective[1]}」と比べて、「{perspective[2]}」んですね。見る場所で印象が変わったお話に続く「{last}」に、Emlisも次が楽しみになりました。'
    if moods == {'喜び', '悲しみ'} and len(words) == 3:
        # Preserve which way the question travelled, even though the
        # writer describes worrying about the other person now.
        reverse = re.fullmatch('(?:最近|この頃|このごろ)は(.{1,12}が.{1,20}を心配する)ことばかりで', first)
        remembered = re.fullmatch(r'((?:私|僕|わたし|自分)が.{1,14}頃)も(毎回|いつも|よく)これ聞かれた(?:ね|なあ?)?', words[1])
        if (reverse and remembered and re.match(r'(?:こっち|私|自分|わたし|僕)が', reverse[1]) and len([t for t in _turns(event, source=True) if t.question]) == 1
                and re.search('安心感|不安|安全|弱々しい|心配', draft) and not re.search('嫌|違う|困った', last)):
            return f'この頃は「{reverse[1]}」側なのに、今回は「{remembered[1]}」にも{remembered[2]}聞かれたひと言だったんですね。「{last}」というお話から、うれしさと寂しさが一緒に伝わってきます。'
        regret = re.fullmatch(r'((?:こっち|私|自分|僕|わたし)も.{1,20}(?:しとけ|しておけ|渡せ|持ってくれ|持っていけ)ばよかった)', last)
        if (regret and re.search(r'毎(?:朝|日|週|晩).{0,6}(?:会って|顔を合わせ)', first)
                and re.search('を.{0,10}(?:くれた|もらった|いただいた)', event) and re.search('人が[二三四五六七八九十0-9０-９]人', words[1]) and not _OTHER.search(last)):
            return f'「{first}」。それだけ顔を合わせてきた方たちから受け取ったうれしさに、「{last}」という思いも重なったんですね。'
    return None


def _contrast(event, memo, moods):
    """An indirect report and the writer's own reaction have different certainty."""
    if (not _safe(event, memo) or _REPORTED.search(memo.replace('って言ってあるらしい。', '。')) or re.search('訂正|撤回|という設定|ふり|強が|嫌味|皮肉|夢の中|想像', memo)
            or not any(t.question for t in _turns(event, source=True))):
        return None
    burden = re.fullmatch(
        r'([^。！？「」]{3,30}(?:言ってある|伝えた|言った|話した)らしい)。'
        r'((?:間に入る|間に立つ|調整する|仲を取り持つ)の)(.{0,7}疲れた)。?', memo)
    if (burden and '怒り' in moods and not _OTHER.search(burden[2] + burden[3])
            and re.fullmatch('(?:ほんとに?|本当に|もう|すごく|とても)?疲れた', burden[3])):
        return f'「{burden[1]}」とのことなんですね。「{burden[2]}{burden[3]}」というひと言から、やりとりの負担が伝わってきます。'
    # A change noticed through an everyday action, without guessing
    # what the writer looked like before the event.
    noticed = re.fullmatch(
        r'([^。！？「」]{1,12}(?:すずしっ|涼しっ|軽い|かるい|軽っ|楽だ|らくちん))！[ 　]*'
        r'([^。！？「」]{1,26}[0-9０-９一二三四五六七八九十].{1,8}でも(?:多かった|余った|足りた))。?', memo)
    if (noticed and moods == {'喜び'} and not _OTHER.search(memo)
            and re.search('切っ|ばっさり|短く|減らし|軽く', event)):
        return f'「{noticed[1]}！」という弾んだ声が聞こえてきそうです。「{noticed[2]}」というところにも、変化が表れていますね。'
    return None



def own_activity(event, memo, *, excerpt=None):
    """Keep a literal desire distinct from an independently recorded activity.

    The memo supplies a wish and a reaction. Only the action field can
    establish whether the writer was alone. In particular, a short quoted
    feeling provides no evidence that it took a long time to get there.
    """
    if (not 1 <= len(event) <= 76 or not 1 <= len(memo) <= 66 or not _safe(event, memo)
            or _narration(event) != event or _UNCLEAR.search(event + memo)
            or _OTHER_VOICE.search(event + memo) or _REPORTED.search(event + memo)):
        return
    wish, _, feeling = memo.removesuffix('。').partition('。')
    if (not re.fullmatch(r'(?:ほんの少し|少し|ちょっと|心底|すっかり|本当に|ああ、)?'
                         r'(?:くつろげた|落ち着いた|ほっとした|ホッとした|安心した|気が楽になった)'
                         r'(?:なあ?|なぁ|よ|ね)?', feeling)
            or excerpt and feeling != excerpt.removesuffix('。')):
        return
    wanted = re.fullmatch(r'(ずっと|前から|今日は|今夜は)?(?:ひとり|一人)(?:きり)?'
                          r'(?:の時間が(?:欲|ほ)しかった|で[一-龥々ぁ-んァ-ヶー]{1,14}たかった)'
                          r'(?P<fit>(?:ので|から)、?ちょうどよかった)?', wish)
    if not wanted or re.search(r'たくな|なく|ない|ほか|誰|せず|頼ま|言われ|たら|てもら|させ|ふり|けど|[はがも].+たかった', wish.removeprefix('今日は').removeprefix('今夜は')):
        return
    # Discard only a separate temporal preface. A subject anywhere in the
    # remaining scene, including a bare name, blocks this interpretation.
    scene = re.sub(r'^[一-龥々ァ-ヶー]{1,8}が[一-龥々ぁ-んァ-ヶー]{2,13}た(?:あと|後)、', '', event.removesuffix('。'))
    act = re.fullmatch(r'(?:(?:今日|夕方|夜|今夜|昼休み|午後|午前|朝|帰り|帰宅後)(?:は|に)?、?)?'
                       r'(?:[一-龥々ァ-ヶー]{1,10}(?:の[一-龥々ァ-ヶー]{1,8})?で、?)?'
                       r'(?P<alone>一人|ひとり)(?:きり)?(?:で、?|、)'
                       r'(?P<act>[一-龥々ぁ-んァ-ヶー]{1,26}を[一-龥々ぁ-んァ-ヶー]{1,11}[ただ])', scene)
    if (not act or _OTHER.search(scene) or re.search(
            r'[はがもと]|なかっ|ない|せず|たく|たい|たかっ|だった|つもり|予定|約束|ように|られ|された|させ|頼|'
            r'一緒|いっしょ|言っ|聞か|したら|ふり|真似|だけ|代わり|できず|[てで]くれ|思っ|夢', act['act'])):
        return
    if excerpt:
        # The caller retains the required literal feeling on its own line.
        if wanted['fit']:
            # Leave the solo qualifier on the wish, instead of repeating it.
            simpler = scene[:act.start('alone')] + act['act']
            return f'{simpler}んですね。{wish[:wanted.start("fit")]}お気持ちに、ちょうど合っていたのですね。'
        return f'{scene}んですね。{wish}というお気持ちも伝わってきます。'
    if wanted[1] in ('ずっと', '前から') and '時間が' in wish and not wanted['fit']:
        return (f'{scene}んですね。「{feeling}」というひと言から、'
                f'{wanted[1]}ほしかったひとりの時間の心地よさが伝わってきます。')
    return f'{scene}んですね。{wish}という思いも、「{feeling}」という実感も伝わってきます。'


def _own_time(event, memo, *, excerpt=None):
    """A finished activity, a wish for time alone, and a direct reaction.

    Keep the action and the wish in separate clauses. The activity does
    not prove the writer was alone, or that the wish caused a decision.
    """
    if len(event) > 66 or len(memo) > 65 or not _safe(event, memo):
        return
    words = re.fullmatch(
        r'(?:(?P<wish>(?:一人|ひとり)(?:の|きりの|(?:きり)?で(?:黙って|静かに|ゆっくり|のんびり|ぼんやり|ただ)?'
        r'(?:[一-龥々ァ-ヶー]{1,10}を)?(?:過ごす|読む|食べる|すする|飲む|聴く|聞く|弾く|描く|書く|見る|眺める|歩く|休む|考える|散歩する|ぼんやりする|のんびりする))時間)'
        r'(?:が|を)(?:ほしかった|欲しかった)|(?P<solo>(?:一人|ひとり)(?:きり)?で過ごしたかった))(?:です)?。'
        r'(?P<feeling>(?:少し|ちょっと|やっぱり|なんだか)?(?:落ち着く|落ち着いた|ほっとした|ホッとした|'
        r'ほっとする|安心した|気が楽だ|気が楽になった|気持ちが静まった)(?:なあ?|なぁ|よ|ね)?)。?', memo)
    if (not words or re.search(r'なく|ない|いな|けど|ずに|ぬまま|なら|より|せず|誰|人と|ふり|ほか|ため|ほしい|って言|たく|たい|たら|させ|られる', memo)):
        return
    # One bounded, affirmative action. A preceding declined invitation is
    # optional. Never move another person's act into the writer's voice.
    act = re.fullmatch(
        r'(?:(?P<offer>(?:いつもの|今日の|夕食の|食事の|飲み会の)?お?誘い)[、はを]、?'
        r'(?P<day>今日は|今夜は|今回は)?(?:お?断りして|断って)、?)?'
        r'(?P<scene>(?:(?:今日は|今夜は|昼休みに|帰宅後に)、?)?'
        r'(?:(?:[一-龥々ァ-ヶー]{1,8}|うち|おうち|ここ|いつもの店|いつもの公園)で)?'
        r'(?:(?:(?![がはとでをにへて])[一-龥々ぁ-んァ-ヶー]){1,12}を(?:食べた|飲んだ|読んだ|見た|聴いた|聞いた|弾いた|描いた|書いた|'
        r'作った|眺めた|歩いた|した)|散歩した|休んだ|過ごした|ひと休みした))。?', event)
    if (not act or _OTHER.search(event) or re.search(
            r'[はがもと]|られて|一緒|いっしょ|代わり|頼まれ|無理|だけ|言われ|二人|ふたり|みんな|家族|仲間|同僚|友人|友達|彼女|'
            r'さん|くん|ちゃん|親|兄|姉|弟|妹|母|父|娘|息子|夫|妻|誰|ない|なく|つもり|言う|という|とき|とこ|でも|けど',
            re.sub(r'^(?:今日は|今夜は|いつもの)', '', act['scene']))):
        return
    opening = act['scene']
    if act['offer']:
        if act['day'] and opening.startswith(('今日は', '今夜は')):
            return
        offer = re.sub(r'お?誘い$', 'お誘い', act['offer'])
        opening = f'{act["day"] or ""}{offer}を断って、{opening}'
    wish = words['solo'] or words['wish'] + 'がほしかった'
    if excerpt:
        if words['feeling'] != excerpt.removesuffix('。'):
            return
        return f'{opening}んですね。{wish}というお気持ちも伝わってきます。'
    return (f'{opening}んですね。{wish}というお気持ちも、'
            f'「{words["feeling"]}」という実感も伝わってきます。')


def _retelling(memo, draft, moods):
    # Keep the writer's first person out of Emlis's own voice.
    if moods == {'喜び'} and re.search('私も.{2,24}(?:経験|ことがあ)', draft):
        shared = re.fullmatch(
            r'(.{0,12})(?:二人|ふたり)(?:して|で)「([^「」？?]{1,16})」(?:って|と)言って笑った。'
            r'(?:私|僕|わたし|自分)も(?:前に|以前)(同じ.{2,15})(?:ことが?ある)(?:んだよね|んだ|んです|よ)?。?', memo)
        if shared and not _OTHER.search(memo) and shared[2] in draft and not re.search('嫌|嘲|仕方なく|苦笑|無理', memo):
            return f'以前、{shared[3]}ことがあったんですね。{shared[1]}お二人で「{shared[2]}」と笑った場面が目に浮かんで、Emlisも思わず笑みがこぼれました。'
    if moods == {'悲しみ'}:
        elapsed = re.fullmatch(r'もう(半年|[一二三四五六七八九十0-9０-９]{1,3}(?:か月|ヶ月|年|週間|日))(?:たつ|経つ|経った)のに。今日は(だめだ|ダメだ|つらい|辛い)。?', memo)
        if elapsed and ('その言葉を大切に' in draft or '悲しみ' in draft):
            return f'「もう{elapsed[1]}」と思っても、「今日は{elapsed[2]}」という日なんですね。過ぎた時間の長さだけで、今のお気持ちは決まりませんよね。'
    return None


def receive(request, draft, *, bare=False):
    bound = _bound_source(request)
    if not bound:
        return None
    cur = bound[1]
    event = cur.get('memo_action') or ''
    memo = (cur.get('memo') or '').strip()
    moods = set(cur.get('emotions') or ())
    if (not isinstance(draft, str) or not 1 <= len(moods) <= 2 or not moods <= _SIGNS.keys()
            or not 10 <= len(memo) <= 150 or len(event) > 500
            or _OTHER_VOICE.search(memo) or not draft or len(draft) > 700):
        return None
    receipt = draft == f'「{memo.removesuffix("。")}」と書いてくださったのですね。Emlisはその言葉を大切に受け止めています。'
    if (bare and not receipt and cur['emotions'] == ['平穏']
            and not getattr(request, 'recipient_display_name_call', None)
            and not re.search(r'[？?「」]|(^|[、。])(?:私|僕|俺)|ではない|なかった|かもしれない|かどうか', draft)
            and not _OTHER.search(draft) and not re.search(r'一人|ひとり', event)
            and re.search(r'(?:一人|ひとり)(?:きり)?(?:で|の時間)[^。]{0,21}(?:過ごせ|過ごし|過ごす時間に|持て|楽しめ|確保でき|取れた|とれた|できた)', draft)
            and not re.search('たかった|ほしかった|欲しかった|たくて|い気持ち', draft)):
        # A wish in the memo does not establish that the activity was solo.
        if personal := _own_time(event, memo):
            return _checked(personal, cur)
    if bare and receipt:
        if (cur['emotions'] == ['平穏'] and not getattr(request, 'recipient_display_name_call', None)
                and (personal := _own_time(event, memo) or own_activity(event, memo))):
            return _checked(personal, cur)
        if simple := _contrast(event, memo, moods):
            return _checked(simple, cur)
    if 'くれても' in memo and re.search('[?？]', memo):
        return _checked(_invitation(event, memo, draft, moods, bare), cur)
    # This is an already validated reflection, not a rejected question.
    # Parenthetical commentary need not be parsed as another utterance.
    if bare and (not re.search('[？?]', draft) or (
            'ばよかった' in memo and draft.count('？') + draft.count('?') == 1
            and any(t.question and '「' + t.text + '？」' in draft for t in _turns(event, source=True)))):
        if revised := _reconsider(event, memo, draft, moods):
            return _checked(revised, cur)
    from .diary_intent import reconsider
    if _UNCLEAR.search(memo):
        return None
    reported = not bare and _reported(event, draft)
    if intent := reconsider(event, memo, draft, moods, reported=reported, rejected=not bare):
        return _checked(intent, cur)
    if bare:
        if not re.search('[？?]', draft) and _safe(event, memo.replace('「', '').replace('」', '')):
            if revised := _retelling(memo, draft, moods):
                return _checked(revised, cur)
        if not receipt:
            return None
    elif not reported:
        return None
    if '「' in memo:
        return _checked(_echoed_word(event, memo, moods), cur)
    if not _safe(event, memo) or _REPORTED.search(memo.replace('と言ってくれたのが', 'のが')):
        return None
    if not bare and (plan := _plans(event, memo, moods)):
        return _checked(plan, cur)
    parts = [part.text for part in _parts('memo', memo)]
    if len(parts) != 2 or not all(5 <= len(s) <= 61 and not _STOP.search(s) for s in parts):
        return None
    a, b = parts
    result = _perspective(a, b, moods)
    if not result:
        first, last = (_read(line, moods) for line in parts)
        if first and last:
            result = _progression(first, last, event)
    return _checked(result, cur)
