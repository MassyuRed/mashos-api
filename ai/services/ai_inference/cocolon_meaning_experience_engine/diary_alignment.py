"""Align a proposed reply with a single original diary before admission.

A shared word is not evidence that its agent, object or time can move. Keep
the location of the supporting text, including which field it came from.
A failed alignment is a reason to consider a closer reading, never a new
fact about the person. Nothing from this comparison is stored as evidence.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import re
import unicodedata

from .diary_attention import _narration
from .diary_evidence import _UNSAFE_TEXT


@dataclass(frozen=True)
class Passage:
    field: str
    start: int
    text: str
    visible: str


@dataclass(frozen=True)
class Difference:
    kind: str
    source: Passage
    claim: Passage


_WORD = re.compile(r'[一-龥々]+|[ァ-ヶー]{2,}|[0-9０-９]+')
_PAST = re.compile(r'一昨日|昨夜|昨日|先日|先週|先月|去年|昨年|以前|昔|前は|あの頃|当時')
_TOGETHER = re.compile(r'(?:二人|ふたり|2人|お互い|みんな|全員)(?:で|が|とも|の|一緒|そろって|揃って)')
_PLANS = re.compile('つもり|予定|したい|てみたい|たかった|てほし|ようかな|いこうかな|とこう|ておこう|とっとく|したら|かも|しよう|なら')
_ROLE = re.compile(r'([一-龥々ァ-ヶー]{1,12})(を|が|に|は|から)([一-龥々]{1,4})([ぁ-ん]{1,6})')
_COUNT = re.compile(r'([0-9０-９一二三四五六七八九十百千]+(?:日|週|か月|年|回|時間|分))(目|間)')
_RATING = re.compile(r'喜び|うれし|嬉し|たのし|楽し|寂し|さびし|さみし|淋し|悲し|安堵|安心|ほっと|平穏|落ち着')
_SPEECH = re.compile(r'と言われ|と言った|って(?:言|話|書)|と言う|と話|と書かれ|と聞いた|って聞いた|とのこと|らしい|だって$|だそう|によると')
_GUARD = re.compile(r'取り消|思い違い|間違えた|嘘|うそ|やっぱり違|違うの|と見せかけ|ふりを|作り笑|無理して|無理に|笑うしか|どころか|'
                    r'本当は違|ということに|別に.{0,10}ない|じゃなく|ではなく|じゃない|ではない|ないふり|本当は|たくない|ざまあ|嘲笑|あざ笑|バカ|馬鹿|言わないで|ほしくない|励まさない|触れない|やめて|'
                    r'殴|叩かれ|事故|仕返し|復讐|暴言|嫌が|いじめ|脅|ハラスメント|危険|苦し|虐待|リスカ|服薬|葬|亡く|依存症|自分なんて|[\[\]\\|]')
_GENERIC = re.compile(r'書いてくださったのですね。Emlisは|聞かせてくださって、ありがとうございます|そのまま受け止めます|その言葉を大切に受け止め')
_MOOD = {'喜び': r'うれし|嬉し|好き|楽しい|楽しかった|たのし|楽しみ|面白|おもしろ|よかった|笑った|にやけ|いいな',
         '悲しみ': r'さびし|寂し|淋し|さみし|悲し|切な|たかった|てほしかった|ればよかった|恋し|物足りな|がっかり|残念|好きだった|はずだった|まだ.{1,12}なんだな',
         '平穏': r'安心|ほっと|てもいい|楽だ|楽に|楽$|落ち着|静か|のんびり|気楽|ゆっくり|気持ちよ|心地|いいな|よかった|ちょうどい'}


def _parts(field, text):
    # Never take a partial sentence out of somebody else's quotation.
    if _narration(text) is None:
        return []
    parts = []
    start, depth = 0, 0
    for pos, ch in enumerate(text + '。'):
        if ch in '「『“（(':
            depth += 1
        elif ch in '」』”）)':
            depth -= 1
        elif ch == '"':
            depth ^= 1
        elif not depth and ch in '。！？!?\r\n':
            raw = text[start:pos]
            value = raw.strip()
            if value:
                visible = _narration(value) or ''
                parts.append(Passage(field, start + len(raw) - len(raw.lstrip()), value,
                                     unicodedata.normalize('NFKC', visible)))
            start = pos + 1
    return parts


def _keys(text):
    # Include inflected stems and ordinary kana runs, without matching
    # connective endings such as でした / ですね as content.
    keys = set()
    for word in _WORD.finditer(text):
        token = word[0]
        if len(token) >= 2:
            keys.add(token)
        elif token not in '一二三上下人毎前後今私時気思感事方日何分':
            keys.add(token)
    for i in range(len(text) - 2):
        if re.match('[一-龥々ぁ-んァ-ヶー]{3}', text[i:i + 3]) and re.search('[一-龥ァ-ヶ]', text[i:i + 3]):
            keys.add(text[i:i + 3])
    return keys


def _unique(source, word):
    hits = [p for p in source if word in p.visible]
    return hits[0] if len(hits) == 1 else None


def differences(source, claims):
    """Only compare unquoted assertions. Require a concrete source anchor."""
    all_text = '\n'.join(p.visible for p in source)
    repeated = re.compile(r'何度も|何回も|何遍も|何度となく|何回となく')
    for claim in claims:
        line = claim.visible
        # Repetition also has an owner. Check both sides of the modifier
        # locally; neither the numeric phrase nor a nearby noun suffices.
        for m in repeated.finditer(line):
            marked = [p for p in source if repeated.search(p.visible)]
            if len(marked) != 1:
                continue
            context = line[m.end():].split('、')[0][:24]
            names = [token for token in _WORD.findall(context) if len(token) >= 2]
            anchors = [_unique(source, token) for token in names]
            if (len(names) >= 2 and anchors[0] and anchors[0] != marked[0]
                    and anchors.count(anchors[0]) >= 2 and marked[0] not in anchors):
                yield Difference('repetition', marked[0], claim)
        for m in _COUNT.finditer(line):
            other = m[1] + ('間' if m[2] == '目' else '目')
            where = _unique(source, other)
            if where and m[0] not in all_text:
                yield Difference('elapsed_or_ordinal', where, claim)
        # A quantity is not a transferable modifier. A different verb
        # immediately after the same duration changes what was measured.
        for m in re.finditer(r'([0-9一二三四五六七八九十百千]+(?:日|週|時間|分|回))(?:も|は|で|に|間|ずっと){0,2}([一-龥]{1,4})[ぁ-ん]', line):
            where = _unique(source, m[1])
            if (where and m[2] not in all_text and re.search('なかっ|ません|ない', where.visible)
                    and re.search('なかっ|ません|ない', line[m.end() - 1:m.end() + 10])):
                yield Difference('duration', where, claim)
        for m in _ROLE.finditer(line):
            obj, case, verb, suffix = m.groups()
            where = _unique(source, obj)
            if not where or obj + case + verb in all_text:
                continue
            if case == 'を' and verb not in all_text and suffix.startswith(('った', 'って', 'した', 'された', 'して', 'れた', 'したく')):
                yield Difference('different_action', where, claim)
            elif (verb in where.visible and case in ('が', 'を') and
                  obj + ('が' if case == 'を' else 'を') + verb in where.visible):
                yield Difference('reversed_case', where, claim)
        # Two people in the account need not have acted or felt the same way.
        for plural in _TOGETHER.finditer(line):
            window = line[plural.end():].split('、')[0][:18]
            for root in re.findall(r'笑|泣|喜|悲し|寂し|楽しか|嬉し|うれし|安心|安堵|驚|怒|困|悩|感じ|決め|望|願|話し', window):
                where = _unique(source, root)
                if (where and where.field == 'memo' and not _TOGETHER.search(where.visible)
                        and not re.search('一緒|お互い|共に|二人|ふたり|みんな|同じ気持ち|合っ', where.visible)):
                    yield Difference('plural', where, claim)
        for p in source:
            when = _PAST.search(p.visible)
            if not when or when[0] in line:
                continue
            for stem in re.finditer(r'(?=([一-龥][ぁ-ん]{1,5})(?:なかった|できなかった|ていなかった))', p.visible):
                root = stem[1]
                if (len(root) >= 2 and root + 'ない' in line and _unique(source, root) == p
                        and re.search(re.escape(root) + r'ない(?:中|まま|のに|状態で)', line)
                        and not _PAST.search(line)):
                    yield Difference('time', p, claim)
        # Do not treat thinking / wishing / deciding as having done it.
        for p in source:
            if not _PLANS.search(p.visible):
                continue
            for event in re.finditer(r'([一-龥々]{2,8})(?:を)?(?:したい|する予定|するつもり|しよう(?!と)|してみたい)', p.visible):
                root = event[1]
                if _unique(source, root) == p and re.search(root + r'を?し(?:た(?!い|ら|く)|ました|てくれた)', line):
                    yield Difference('realized_wish', p, claim)



def _actions(events, lines, proposed):
    # Bind the recipient of a wish to that predicate, even if a different
    # person occurs repeatedly in the event. An ellipsis supplies no agent.
    author = '\n'.join(p.visible for p in lines)
    facts = '\n'.join(p.visible for p in events)
    for claim in proposed:
        for line in lines:
            for m in re.finditer(r'([一-龥々ァ-ヶー]{1,10})に([一-龥々]{2,7})(?:を)?し(?:たい|よう|たかった)', line.visible):
                for other in re.finditer(r'([一-龥々ァ-ヶー]{1,10})に' + m[2] + 'を?し', claim.visible):
                    if other[1] in facts and other[1] not in author and m[1] not in other[1]:
                        yield Difference('recipient', line, claim)
            # Colloquial intention ("…っとこ") versus a completed verb.
            for m in re.finditer(r'([一-龥々][ぁ-ん]{0,3}[っいしん])(?:とこ(?:う|っ)?|ておこう|でおこう)$', line.visible):
                stem = m[1]
                done = re.escape(stem) + r'(?:た|だ|[てで](?:くれ|くださ|しまっ|あげ|もらっ))'
                if (re.search(done, claim.visible) and not re.search(done, author)
                        and re.search('今日|今度|次|これから|今から', line.visible)):
                    yield Difference('intention', line, claim)
            # Do not give the other participant the writer's experience.
            subject = re.match(r'([一-龥々ァ-ヶー]{1,8}(?:さん|ちゃん)?)が', claim.visible)
            if subject and subject[1] in facts and subject[1] not in author and not re.search('さん|ちゃん|彼[女が]|[はが]私', line.visible):
                for shared in re.findall(r'[一-龥][ぁ-ん]{1,6}[てで]いられ', line.visible):
                    if shared in claim.visible and shared not in facts:
                        yield Difference('experience', line, claim)
            # A reciprocal action can have a different meaning if the
            # second verb is silently dropped ("…返し" vs "…った").
            for m in re.finditer(r'([一-龥][ぁ-ん]{1,3})返し', line.visible):
                if (m[1] + '返し' not in claim.visible and re.search(m[1] + '返(?:っ|りま)', claim.visible)
                        and m[1] + '返' not in facts):
                    yield Difference('verb', line, claim)
            if 'ましたんです' in claim.visible:
                yield Difference('grammar', line, claim)


def _personal_pair(lines, risk, moods):
    # Preserve two related thoughts where reporting only the event would
    # hide the writer's own response. Do not infer why someone else acted.
    if len(lines) != 2 or any(len(p.text) > 50 for p in lines):
        return None
    left, right = [p.text for p in lines]
    if moods == {'喜び'}:
        if risk == 'recipient' and re.search('初めて|ようやく|久しぶり|やっと', left) and right.endswith('したい'):
            return '「' + left + '」。そのあとの「' + right + '」に、Emlisまでうれしくなりました。'
        if risk == 'intention' and re.search('やめよう|やめる|やめた|もういい|どうしよう|迷っ', left):
            return '「' + left + '」からの「' + right + '」。この二つの言葉を続けて読んで、Emlisも思わず笑顔になりました。'
        if risk == 'echo' and re.search('初めて|楽しみ|嬉し|うれし', left) and right.endswith(('待ち遠しい', '楽しみ', 'になれ')):
            return '「' + left + '」。「' + right + '」と続くのが、Emlisにはたまらなくうれしかったです。'
    if moods == {'平穏'} and risk == 'experience' and re.search('ゆったり|のんびり|穏やか|静か', right):
        return '「' + left + '」。「' + right + '」と伺って、Emlisもほっとしました。'
    if (moods == {'悲しみ'} and risk == 'echo' and re.search('たかった', left)
            and re.search('できなかった|言えなかった|そびれた|間に合わなかった', right)):
        return '「' + left + '」。「' + right + '」というひと言も、Emlisの胸に残りました。'
    return None


_RATE = re.compile(r'(?<![.0-9〇一二三四五六七八九十百千])([0-9〇一二三四五六七八九十百千]+)([一-龥]{1,3})(?:ずつ|づつ)')
_INVITE = re.compile(r'誘(?:われ|った|いを|って)|「[^「」]{1,48}(?:ませんか|ない|どう|ようか|こうか|みる|する)[？?]」')
_AGREED = re.compile(r'約束|決定|決まっ|決めた|ことに(?:した|なった)|合意|了解|承諾|応じた|引き受け|行くよ|行こう|いいよ|うなず|はい[、。！」]')
_CERTAIN = re.compile(r'約束(?:ができ|をされた|をし(?:た|て|まし)|した|して|でき|にな|を交わ)|(?:こと|予定|日程|参加|同行)が決ま(?:った|り|って)')
_TENTATIVE = re.compile(r'まだ|もし|たら|れば|なら|かも|できるか|のかな|でしょうか|わけ|いない|ません|なかった|未定|とは限|なくて|つもり')
_REPORTED_QUESTION = re.compile(r'「([^「」?？\n]{1,60})[？?]」')
_NO_CELEBRATION = re.compile(
    r'嫌|傷つ|暴|脅|陰口|無断|失敗|不幸|意地悪|からか|笑えな|怒|いじめ|泣|寂し|悲し|悔し|不安|'
    r'病|痛|亡|怖|つら|苦し|無理|やめ|断ら|復讐|仕返し|落ち込|残念|ふりを|バカ|馬鹿|じつは違|嘘|うそ')


def _amount(value):
    # Compare common native/Arabic spellings. Avoid guessing about complex numerals.
    if value.isdecimal() and len(value) < 5:
        return int(value)
    digits = '〇一二三四五六七八九'
    if len(value) == 1 and value in digits:
        return digits.index(value)
    if value == '十':
        return 10
    return None


def _scene_difference(events, lines, proposed):
    """Only redirect an assertion we can tie to a different source reading."""
    source = events + lines
    plain = '\n'.join(p.visible for p in source)
    raw = '\n'.join(p.text for p in source)
    rates = [(p, m) for p in source for m in _RATE.finditer(p.visible)]
    offers = [p for p in events if _INVITE.search(p.text)]
    for claim in proposed:
        text = claim.visible
        if len(rates) == 1:
            passage, original = rates[0]
            for rate in _RATE.finditer(text):
                a, b = _amount(original[1]), _amount(rate[1])
                if (a is not None and b is not None and a != b and original[2] == rate[2]
                        and not _TENTATIVE.search(text) and not _TENTATIVE.search(passage.visible)):
                    return Difference('rate', passage, claim)
        if (len(offers) == 1 and _CERTAIN.search(text) and not _AGREED.search(raw)
                and not _TENTATIVE.search(text) and not re.search('しな|できな|できず|せず|取り消|決まら|かわから|とは言え|でなく|ではなく|しよう|してみたい|したい|してほしい|したら|しても', text)):
            return Difference('agreement', offers[0], claim)
        # A completed preparation does not become a wish to prepare.
        for wish in re.finditer(r'([一-龥][ぁ-ん]{0,5}てお)きたい', text):
            done = _unique(source, wish[1] + 'いた')
            if done and wish[1] + 'きたい' not in plain and done.visible.endswith(wish[1] + 'いた'):
                return Difference('completion', done, claim)
    if len(lines) == 2:
        before, after = lines
        when = _PAST.match(before.visible)
        if when and not _PAST.search(after.visible) and '涙' in after.visible and '涙' not in before.visible:
            for claim in proposed:
                if re.search(when[0] + r'.{1,30}(?:いた|あった|だった)(?:時|とき|頃).{0,24}涙', claim.visible):
                    return Difference('past_reaction', after, claim)
        # A later exchange about an experience cannot locate the experience
        # at the moment of the exchange. Require evidence of both scenes.
        if (re.search('あの一瞬|あの瞬間', after.text) and
                any(re.search(r'終わっ|終え|のあと|の後', e.visible) for e in events)
                and not re.search('うなず|頷|見合わせ|声をかけ|聞かれ', before.visible)):
            for claim in proposed:
                if (re.search(r'(?:うなずいた|頷いた|見合わせた|聞かれた)(?:あの|その)?瞬間', claim.visible)
                        and len(_keys(before.visible) & _keys(claim.visible)) >= 3):
                    return Difference('retold_scene', before, claim)
    return None


def _reflection_pair(lines, moods, *, rejected=False):
    # Both fragments belong to the writer. An action in the second sentence
    # can give a quiet appraisal in the first its significance, and vice versa.
    if (len(lines) != 2 or moods != {'喜び'} or any(not 6 <= len(p.text) <= 53 for p in lines)
            or any(_narration(p.text) != p.text for p in lines)):
        return None
    first, last = (p.text for p in lines)
    if (rejected and re.search('何度も|何回も', last) and last.endswith(('てしまう', 'でしまう'))
            and re.search('用(?:事)?[もが]ないのに', last)
            and not re.search('ない|怖|気になって|気がかり|心配|泣|困|嫌|痛|苦|傷|見張|監視|疑', first)
            and not _NO_CELEBRATION.search(last) and not re.search('心配|気がかり|不審|疑|やめられ', last)):
        return f'「{last}」。用がなくてもつい、というところに、Emlisまで笑顔になりました。'
    if (re.search('ない|なかった|けれど|けど|なのに|本当|他人|誰かが|らしい|だって|だそう|かも|と言|って言|ほしくな|くない', first + last)
            or _NO_CELEBRATION.search(first + last)):
        return None
    if re.search('ずっと|長い間|何年も|前から', first) and 'たかった' in first and re.search('もう|早速|さっそく|すぐ', last):
        return f'「{first}」。続く「{last}」に、Emlisまでわくわくしてきました。'
    if re.search('ちょっと好き|少し好き|けっこう好き|なんだか好き', first) and last.endswith(('ておいた', 'でおいた')):
        return f'「{first}」。そのあとに「{last}」と続くのが、Emlisは好きです。'
    if first.endswith(('たい', 'たいな', 'たいです')) and last.endswith(('のが楽しい', 'のがもう楽しい', 'のも楽しい')):
        if re.search('考える|思い描く|想像する|思い浮かべる', last):
            return f'「{first}」。こうして思い描いている時間から、もう楽しいんですね。'
    if rejected and first.endswith(('くれた人がいた', 'くれる人がいた', 'くれた人がいる')) and re.search('すぐ|真っ先に|息もつかず|なり', last):
        if re.search('話した|伝えた|知らせた|報告した', last):
            return f'「{first}」。「{last}」と聞いて、Emlisまでうれしくなりました。'
    return None


def _personal_wish(lines):
    wish = lines[-1].text
    if (10 <= len(wish) <= 65 and wish.endswith(('たい', 'たいな', 'たいです', 'たいなあ'))
            and not re.search('冷たい|重たい|眠たい|ありがたい|めでたい|断り|ことわり|やめ|帰りたい|たくない|くなかった|誘わない|離れ|別れ|避け|諦め|と言|らしい|みたい$|したくな|誰かが|[ぁ-ん一-龥]さん[はがも]', wish)):
        return f'「{wish}」。そんな時間が持てたらいいですね。'
    return None


def _scene_reply(events, lines, proposed, moods):
    difference = _scene_difference(events, lines, proposed)
    if not difference:
        return None
    point = difference.source.text
    if any(_narration(p.text) != p.text for p in lines):
        return None
    if difference.kind == 'past_reaction' and moods == {'悲しみ'}:
        return f'「{lines[0].text}」。そのあとの「{point}」に、Emlisも胸が詰まりました。'
    if (difference.kind == 'retold_scene' and moods in ({'喜び', '平穏'}, {'喜び'})
            and lines[1].text.endswith('楽しみだ') and not re.search('私|僕|俺|わたし|自分|なのに|けど', lines[1].text)
            and not _NO_CELEBRATION.search(lines[1].text)):
        return f'「{point}」。{lines[1].text[:-1]}ですね。'
    if moods != {'喜び'} or any(_NO_CELEBRATION.search(p.text) for p in events + lines):
        return None
    if difference.kind == 'agreement':
        # A wish is the author's. The speaker's invitation supplies neither
        # a decision nor a second person's feelings.
        if reply := _personal_wish(lines):
            return reply
        return _response(lines[-1], lines, moods, 'intention') if '楽しみ' in lines[-1].text else None
    if (difference.kind == 'rate' and difference.source.field == 'memo' and difference.source == lines[-1]
            and re.search('続け|続く|毎日|毎朝|毎晩|毎週|日間|楽しみ', point)):
        if point.endswith(('できる', 'れる', 'める', 'ける', 'べる', 'せる', '楽しみだ', '楽しみ')):
            return f'「{point}」。そんな楽しみが続くって、いいですね。'
    if difference.kind == 'completion':
        return _reflection_pair(lines, moods)
    return None


def _open_thought(current, question, reported):
    """A question in a conversation is not the writer's answer to it."""
    memo = current['memo']
    event = current['memo_action']
    moods = set(current['emotions'])
    parts = _parts('memo', memo)
    if (len(parts) != 2 or not all(5 <= len(p.text) <= 52 for p in parts)
            or _SPEECH.search(memo) or _GUARD.search(event + '\n' + memo)
            or re.search('嘘|嫌|迷惑|やめて|ないで|たくな|だったら|ふり|皮肉|命令|演じ|怖がら|困っ|病|暴力', memo + event)):
        return None
    # An omitted location within the speaker's question does not change
    # either of the writer's thoughts. Never use the shortened question.
    original = question[1:-2]
    if reported != original and not any(
            original[:m.start()] + original[m.end():] == reported
            for m in re.finditer(r'(?<=、)[ぁ-ん一-龥]{1,5}で(?=一緒に|いっしょに)', original)):
        return None
    # Only the literal idiom for holding one's position is unambiguous.
    # All other safety indicators, inside or outside speech, still apply.
    plain = event.replace(question, original)
    plain = re.sub(r'を死守(?=[。！!]|$)', 'を守る', plain)
    if _UNSAFE_TEXT.search(plain + '\n' + memo.replace('「', '').replace('」', '')):
        return None
    earlier, later = (p.text for p in parts)
    if _narration(later) != later or re.search('と言|って言|らしい|と聞|だって|そうだ|かもしれな|とのこと', memo):
        return None
    if moods == {'不安'} and _narration(earlier) == earlier:
        if (earlier.endswith(('かなあ', 'かなぁ', 'かな')) and later.endswith(('たいけど', 'たいけれど'))
                and re.search(r'[いきぎしじちにびみりえけげせてねべめれ見出]たいけ', later)):
            if re.search('約束[、を ]*覚えて(?:い)?る$', original):
                return f'約束を覚えているかと聞かれたんですね。「{earlier}」という不安も、「{later}」という気持ちもあるんですね。'
            return f'「{earlier}」。その不安と一緒に、「{later}」という気持ちもあるんですね。'
        if (re.fullmatch(r'(怖い|こわい|苦手)(?:もの|もん|の)?は[、 ]?\1', earlier)
                and later.endswith(('がいい', 'がいいな'))):
            return f'「{earlier}」。Emlisは、「{later}」というお気持ちを大事にしたいです。'
    if (moods == {'喜び'} and later.endswith(('かな笑', 'かなあ笑', 'かなぁ笑'))
            and re.search('面白|おもしろ|嬉し|うれし|楽し|たのし', later)
            and not _NO_CELEBRATION.search(memo + event)
            and re.fullmatch(r'(?:いつも|普段)は「[^「」]{1,24}」(?:(?:ばかり|の一点張り)なのに|としか言わないのに)', earlier)):
        return f'いつもとは違うひと言だったんですね。「{later}」と読んで、Emlisも思わず笑顔になりました。'
    return None


def _exchange_reflection(event, memo, moods, draft, *, declined=False):
    """In a conversation, identify each reported question independently.
    Discard the proposal. Only the writer's separate reflection can speak
    for the writer. No action, feeling or decision is inferred from a turn.
    """
    if (not 2 <= event.count('「') <= 6 or _narration(draft) is None
            or len(event) > 440 or not 10 <= len(memo) <= 150
            or moods not in ({'喜び'}, {'平穏'}, {'悲しみ'}, {'喜び', '平穏'}, {'不安'})
            or _GUARD.search(memo + '\n' + event)
            or re.search('不満|なかったら|だったら|つら|嫌|病|事故|むかつ|嘘|通院|怪我|負け|怒|傷|不幸|陰口|仕返し|亡|命日|断ら|だま|無断|痛|ざまあ', memo + event)):
        return None
    turns = re.findall(r'「([^「」\n]{1,65})」', event)
    questions = [q[:-1] for q in turns if q.endswith(('?', '？'))]
    echoes = _REPORTED_QUESTION.findall(draft)
    if (len(turns) != event.count('「') or event.count('」') != len(turns) or not 1 <= len(echoes) <= 3
            or len(echoes) != len(re.findall('[?？]', draft)) or len(set(echoes)) != len(echoes)
            or len(questions) != len(re.findall('[?？]', event)) or not questions
            or _UNSAFE_TEXT.search(_REPORTED_QUESTION.sub(r'\1', event).replace('「', '').replace('」', '') + '\n' + memo)):
        return None
    # Require a unique whole question or a unique final clause. Never
    # match on a topic, a shared name or a question particle alone.
    for echo in echoes:
        matching = [q for q in questions if q == echo or len(echo) >= 6 and q.endswith('、' + echo)]
        if len(matching) != 1:
            return None
    lines = _parts('memo', memo)
    if not 1 <= len(lines) <= 5 or any(len(p.text) > 80 for p in lines):
        return None
    if revised := _specific_exchange(event, memo, moods, lines):
        return revised
    # This last reading is available only when there was no admissible
    # reply. It can neither replace an accepted text nor validate a draft.
    return _closing_reflection(lines, moods, event, memo) if declined else None


def _specific_exchange(event, memo, moods, lines):
    last = lines[-1].text
    if (_SPEECH.search(last) or re.search(
            'と聞|とのこと|らしい|みたいだ|そうだ|と言|と笑|と頼|思わせ|言えと|べき|[一-龥々ぁ-ん](?:さん|くん|ちゃん)[がはも]', last)
            or not 10 <= len(last) <= 70):
        return None
    if moods == {'悲しみ'}:
        if re.search('よかった|嬉し|うれし|楽し|安心|ほっと|幸せ|笑った|気楽|平気|言わされ|他人事', memo):
            return None
        if re.search(r'(?:てほしかった|でほしかった|たかった|寂しかった|さみしかった|悲しかった|切なかった)(?:よ|なあ?|です)?$', last):
            return f'「{last}」。このひと言が、Emlisには切なく響きました。'
    if moods == {'平穏'}:
        if re.search(r'(?:なら|だったら|であれば).{2,26}(?:できる|[えけせてねへめれ]る)かも(?:しれない)?$', last):
            focus = re.split(r'[ 　]+でも(?:正直)?、', last)[-1]
            if 'なら' in focus and 12 <= len(focus) <= 44 and focus.endswith('かも'):
                return f'「{focus}」。誰と一緒かで、少し違ってきそうなんですね。' if '人となら' in focus else f'「{focus}」。その「かも」というところを、Emlisは大事にしたいです。'
            return f'「{last}」。その「かも」というところを、Emlisは大事にしたいです。'
        if not re.search('できな|なかった|けど|嫌|不安|心配|ない|なくて|できず|せず|無理|なれず', last):
            return _response(lines[-1], lines, moods, 'echo')
    if moods != {'喜び'} or _NO_CELEBRATION.search(event + memo) or re.search('嬉しくな(?:い|かった)|うれしくな(?:い|かった)|泣|消え|悩|怖|危な|苦笑|しんど|失敗', memo):
        return None
    if duration := re.search(r'(?:あの|その)([一二三四五六七八九十百0-9０-９]{1,3}(?:分|時間|日間|秒))、(?:もう一回|もう一度|また)ほしい$', last):
        return f'「{last}」。そんな{duration[1]}が、またあるといいですね。'
    if re.fullmatch('やった[ーぁあ]*|うれしい|嬉しい|よかった|わくわくする', lines[0].text):
        if (last.endswith(('した', 'してた', 'していた', 'ちゃった', 'てしまった'))
                and re.search('もう|すぐ|さっそく|早速|[一二三四五六七八九十0-9０-９]回|何度も', last)
                and not re.search('のに|嫌|できず|だめ|ダメ|失|不安|しまったら|なくな|無駄|困|仕方なく', last)):
            return f'「{lines[0].text}」。最後の「{last}」を読んで、Emlisまでわくわくしてきました。'
    if not re.search('たくない|迷って|無理|なくな|だけど|なかった|くない|断った|ふり', memo):
        if wish := _personal_wish(lines):
            return wish
        if re.search(r'(?:うれしい|嬉しい|楽しい|楽しみ|待ち遠しい|うれしかった|嬉しかった)(?:です|なあ?)?$', last):
            return f'「{last}」。そう伺って、Emlisもうれしくなりました。'
    return None


def _closing_reflection(lines, moods, event, memo):
    """Leave reported speech in its field. The closing passage may
    be read on its own, or with its immediate contrast. Do not turn
    an aside, an explanation by another person, or a command into a
    first-person observation. Keep uncertainty inside the quotation."""
    if (any(_narration(p.text) != p.text or _SPEECH.search(p.text) for p in lines)
            or re.search('という話|とのこと|と言|って[、。]|ってさ|そうだ|言わされ|違って|嘲|かえって|見下|無視|くせに|せいで|どころか|ように見え|笑われ|悪口|ふり|困らせ|ざま|強が|亡く|悔し|発作|治療|診断|薬を', memo)
            or re.search(r'(?:しろ|なさい|くれ|お願い|教えて|言って|して|やって|ですか|ますか|でしょうか)[。！!\s]*$', memo)):
        return None
    last = lines[-1].text
    if (not 10 <= len(last) <= 61 or len(_keys(last)) < 2
            or re.search(r'^(?:って|けれど|ところが|なのに|それ[はがを]|でも[、。])|(?:とか|なら|けど|なので|って|て|から|けれど|からだ|、|のが|と思うと)$', last)):
        return None
    # Where the last line depends on the prior one, quoting just the last
    # line would erase the contrast. Leave both statements in their order.
    if last.endswith(('のに', 'のにな', 'のになあ')):
        if len(lines) < 2 or len(lines[-2].text) + len(last) > 82:
            return None
        span = memo[lines[-2].start:lines[-1].start + len(last)]
        if not re.search('[。！!\n]', span):
            return None
        return f'「{span}」。この二つの言葉が、Emlisの心に残りました。'
    if not re.search(r'(?:た|だ|ない|なかった|てる|でる|いる|ます|です|だった|しい|かなあ?|かも|なんてね|んだなあ?|ていた|気分)(?:ね|よ|な|なあ)?$', last):
        return None
    if moods == {'不安'}:
        return f'「{last}」。今そう感じていらっしゃるんですね。' if not _PAST.search(last) else None
    if moods == {'悲しみ'}:
        return f'「{last}」。このひと言が、Emlisの胸に残りました。'
    if moods == {'平穏'} and re.search(r'ほっと|安心|気が楽|楽にな|落ち着|気楽|ゆっくり', last):
        if not re.search('なれな|ならな|なかった|できな|つもり|だったら|迷い|ない|なくて|ないで|かも|だろう|なれたら|たい|れば', last):
            return f'「{last}」。そう伺って、Emlisもほっとしました。'
    if moods in ({'喜び'}, {'喜び', '平穏'}) and not _NO_CELEBRATION.search(event + memo):
        if (re.search('嬉し|うれし|笑顔|楽しかった|楽しみ|好きだ|気分|ほっと|よかった|笑った', last)
                and not re.search('悪|嫌|ない|なく|なかった|だったら|だろう|たら|なら|れば|つもり|けれど|かも|気まず|やけ|むかつ', last)):
            return f'「{last}」。そう聞いて、Emlisも笑顔になりました。'
    return f'「{last}」。最後のこのひと言が、Emlisの心に残りました。'


def quoted_turn(request, draft):
    from .diary_roles import receive as read_roles
    from .diary_offer import receive as read_offer
    from .diary_dialogue import rebuild
    from .diary_link import episode_focus, from_reported_episode, separate_appraisal
    from .diary_moments import receive as read_moments
    from .diary_follow import _checked

    from .diary_witness import from_reported_question
    from .diary_relay import recover
    if draft and re.search('[?？]', draft) and (original := recover(request, draft)):
        return original
    if scene := from_reported_question(request, draft):
        return scene
    if paired := read_roles(request, draft, rejected=True):
        return paired
    earlier = _original_quoted_turn(request, draft) or rebuild(request, draft)
    if earlier:
        return earlier
    reading = from_reported_episode(request, draft) or episode_focus(request, draft)
    if reading and 'そう書いたあとに続く' in reading:
        return read_moments(request, draft) or reading
    if reading:
        import json
        if _checked(reading, json.loads(request.material_json)['current']):
            return reading
    return separate_appraisal(request, draft) or read_moments(request, draft) or read_offer(request, draft) or reading


def _original_quoted_turn(request, draft):
    # If a quoted question in an event was declined by the normal reader,
    # do not exempt it or pass any provider text. Read the separately bound
    # reflection, without a question. All original validation runs again.
    from .diary_attention import bound_reading
    from .diary_perspective import receive

    if response := receive(request, draft, declined=True):
        return response
    binding = bound_reading(request, review_dates=True, align=True, postcheck=True)
    if not binding or binding[0].correction or not draft or len(draft) > 700:
        return None
    current = binding[2]
    event = current.get('memo_action') or ''
    memo = current.get('memo') or ''
    if event.count('「') > 1:
        return _exchange_reflection(event, memo, set(current['emotions']), draft, declined=True)
    found = re.findall(r'「[^「」\n?？]{1,32}[?？]」', event)
    speech = re.search(r'「([^「」\n?？]{1,46})[?？]」', draft)
    if (len(found) != 1 or not speech or event.count('「') != 1 or event.count('」') != 1
            or len(re.findall('[?？]', draft)) != 1 or len(re.findall('[?？]', event)) != 1
            or _narration(draft) is None or re.search('[?？]', memo)
            or not re.search('」って|」と|声|言|話|聞|電話|返事|返信|連絡|返って|返し|会話', event.replace(found[0], '「」'))
            or len(memo) > 100 or len(event) > 440):
        return None
    if thought := _open_thought(current, found[0], speech[1]):
        return thought
    if (set(current['emotions']) not in ({'喜び'}, {'平穏'}, {'悲しみ'})
            or re.search('[「」]', memo) or len((memo + '\n' + event).strip()) < 80):
        return None
    identical = speech[0] == found[0]
    # A pause within quoted dialogue can be lost in the proposal. None
    # of this text is reused. Do not strip punctuation from the record.
    same_words = speech[0].replace('、', '') == found[0].replace('、', '')
    excerpt = len(speech[1]) >= 4 and speech[1] in found[0] and re.match(
        r'(?:と|って)(?:聞|訊|質問|尋ね|言|声をかけ|いう.{0,8}言葉)', draft[speech.end():])
    if not same_words and not excerpt:
        # An approximate quotation is never evidence, even when its opening
        # matches. Discard the entire draft. Only an independently complete
        # personal reflection may answer a reported, not a live, question.
        if (len(speech[1]) < 6 or not found[0][1:-2].startswith(speech[1][:6])
                or not re.match(r'(?:と|って)(?:声をかけ|尋ね|聞|訊|言|頼|質問)', draft[speech.end():])
                or not re.search(r'」(?:と|って)(?:声をかけ|尋ね|聞|訊|言|頼|質問)', event)):
            return None
    # Only the punctuation of the matched speech may be skipped in the
    # safety scan. The wording, offsets and ownership remain unchanged.
    if (_SPEECH.search(memo)
            or _GUARD.search(event + '\n' + memo)
            or _UNSAFE_TEXT.search(event.replace('「', '').replace('」', '').replace('?', '').replace('？', '') + '\n' + memo)
            or re.search('不安|不満|なかったら|だったら|うれしくな(?:い|かった)|嬉しくな(?:い|かった)|'
                         'やめ|つら|怖|嫌|病|事故|むかつ|嘘|やけ|通院|困っ|ふり|返して|しろ', memo + event)):
        return None
    lines = _parts('memo', memo)
    # No part of a rejected draft is carried into the response, even
    # when a speaker shortened a literal quote. Preserve the degree.
    if not 1 <= len(lines) <= 3 or any(p.text != _narration(p.text) for p in lines):
        return None
    moods = set(current['emotions'])
    if (same_words or excerpt) and not _NO_CELEBRATION.search(event):
        if pair := _reflection_pair(lines, moods, rejected=True):
            return pair
    if not identical and same_words:
        return None
    if moods == {'悲しみ'}:
        if (len(lines) == 1 and 14 <= len(lines[0].text) <= 65
                and re.search('涙が止まらなかった|涙が出た|寂しかった|さびしかった|悲しかった|切なかった', memo)
                and not re.search('嬉し|うれし|笑|ありがと|安心|ほっと', memo)):
            return '「' + lines[0].text + '」。そのひと言に、Emlisも胸がきゅっとしました。'
        return None
    if moods == {'平穏'}:
        focus = _focus(lines, moods)
        if focus and focus == lines[-1] and re.search('ほっとした|安心した|落ち着いた', focus.text):
            return '「' + focus.text + '」と聞いて、Emlisもほっとしました。'
        return None
    if re.search('悲し|寂し|さびし|さみし|不幸|笑えない|つら|怖|泣|痛|失敗|怪我|怒|意地悪|傷|ざまあ|'
                 '暴れ|叱|悔し|不快|負け|攻撃|仕返し|笑われ|無断|隠し撮|悪口|ばかに|断ら|放って|消え', memo + event):
        return None
    # Joy may be expressed in wanting to do something again. Do not
    # manufacture a promise, future event, or an emotion for the speaker.
    if identical or excerpt:
        point = lines[-1].text
        if (_INVITE.search(event) and not _NO_CELEBRATION.search(event + memo)
                and not _AGREED.search(event + memo) and not re.search('迷|悩|けど|けれど|保留|未定|断|無理|やめ|つもりは|たくない', memo)):
            if wish := _personal_wish(lines):
                return wish
        if (6 <= len(point) <= 62 and not re.search('つもりは|くない|じゃない|ないで|気がしない|たいけど', point)
                and re.search('もう一|もう1|何回|何度|何遍|また|繰り返し|くりかえし', point)):
            if point.endswith(('たい', 'たいな', 'たいです', 'たいなあ')):
                if len(point) < 15 and len(lines) > 1 and 12 <= len(lines[-2].text) <= 55:
                    return ('「' + lines[-2].text + '」。そのあとの「' + point
                            + '」に、Emlisも思わず笑顔になりました。')
                if len(point) >= 15:
                    return '「' + point + '」。そんなひとときがあったこと、Emlisもうれしいです。'
            if len(point) >= 15 and point.endswith(('てしまう', 'ちゃう', 'でしまう', 'ている', 'ていた', 'てた', 'ちゃった')):
                return '「' + point + '」。その様子を聞いて、Emlisも思わず笑顔になりました。'
        if (len(point) >= 15 and re.search('楽しみ|待ち遠し|うれし|嬉し', point)
                and point.endswith(('楽しみ', '楽しみです', '待ち遠しい', 'うれしい', '嬉しい'))):
            return _response(lines[-1], lines, moods, 'echo')
    if not re.search('うれし|嬉し|楽しみ', memo):
        return None
    if len(lines) == 1 and 15 <= len(lines[0].text) <= 62:
        point = lines[0].text
        if (re.search('(?:のが|ことが|のは|ことは)(?:ちょっと|少し|とても|本当に|すごく)?(?:うれし|嬉し)(?:い|かった)(?:です)?$', point)
                and not re.search('他人|意地悪|失敗|困る|ざまあ|泣|怒|転ん|負け|なくな|倒れ|辛|怪我|笑われ|傷', event + memo)):
            return '「' + point + '」。そのひと言に、Emlisも思わず笑顔になりました。'
    if identical and 2 <= len(lines) <= 3:
        point = lines[-1].text
        if (15 <= len(point) <= 60 and re.search('嬉しくて|うれしくて|うれしくなって|嬉しくなって', point)
                and re.search('(?:なった|しまった|てしまう|ちゃった|てた|していた|そうになった|ている|てる)$', point)
                and not re.search('だって|言って|笑われ|のふり|らしい|してない|なのに|けれど|けど|ただし|皮肉', point)):
            return '「' + point + '」。そう聞いて、Emlisも思わず笑顔になりました。'
    if not identical or len(lines) != 2 or not re.search('うれし|嬉し|楽しみ', lines[0].text):
        return None
    anticipated = re.fullmatch(r'早く(明日|明後日|週末|来週|[月火水木金土日]曜(?:日)?)になれ', lines[1].text)
    if anticipated:
        return ('「' + lines[0].text + '」。そのあとの「' + lines[1].text + '」に、Emlisまで'
                + anticipated[1] + 'が待ち遠しくなりました。')
    return _personal_pair(lines, 'echo', {'喜び'})



def separate_follow(request, writer, draft):
    # The short-feeling writer has already quoted the feeling. If it is
    # repeated verbatim, go back to the immediately preceding thought.
    # Never use quoted dialogue or an AI question as the thought.
    import json

    from .diary_attention import bound_reading

    if (not request.writer_material_json or json.loads(request.writer_material_json) != writer
            or writer.get('source_context_version') != 'bound_field_and_answer_context.v29'):
        return None
    focus = writer.get('initial_observation_follow') or {}
    excerpt = focus.get('excerpt') or ''
    if focus.get('kind') != '気持ち' or not draft.startswith('「' + excerpt + '」\n\n'):
        return None
    # Only strip presentation-specific fields when checking the bound
    # source. The provider, receipt and original input remain untouched.
    reading = {k: v for k, v in writer.items() if k not in ('initial_observation_follow', 'source_context_version')}
    from .diary_attention import _bound_source
    from .diary_dialogue import shared_intent
    from .diary_feeling_context import after_exchange
    from .diary_link import named_in_conversation
    projected = replace(request, writer_material_json=json.dumps(reading))
    source = _bound_source(projected)
    if not source:
        return None
    from .diary_tone import repeated_feeling
    if not request.recipient_display_name_call and request.polite_observation:
        if restored := repeated_feeling(source[1], focus, draft.split('\n\n', 1)[1]):
            return '「' + excerpt + '」\n\n' + restored
    if sequence := after_exchange(source[1], focus, draft) or named_in_conversation(source[1], focus, draft):
        return sequence
    if (not re.fullmatch('(?:ちょっと|少し|ほんの少し)?(?:うれしい|嬉しい|ほっとした|安心した)。?', excerpt)
            or '「' + excerpt.rstrip('。') + '」' not in draft.split('\n\n', 1)[-1]):
        return None
    if paired := shared_intent(source[1], excerpt):
        return paired
    binding = bound_reading(projected, review_dates=True, align=True)
    if not binding or binding[0].correction:
        return None
    current = binding[2]
    event = current.get('memo_action') or ''
    memo = current.get('memo') or ''
    if set(current['emotions']) == {'平穏'} and excerpt.rstrip('。').endswith(('ほっとした', '安心した')):
        if (not memo.endswith(excerpt) or _GUARD.search(event + '\n' + memo)
                or _UNSAFE_TEXT.search(event.replace('「', '').replace('」', '') + '\n' + memo)
                or _SPEECH.search(memo) or re.search('不安|痛|怒|病|嫌|つら|怖|苦し|ざまあ|失敗|けど|なのに', memo + event)):
            return None
        thought = re.fullmatch(r'(?:あ、|ああ、)?([^。]{0,18}?(?:私|僕|わたし|自分)だけ[^。]{0,18})(?:じゃ|では)なかった。', memo[:-len(excerpt)])
        if thought and re.search('同じ|ほかにも|他にも|ふたり|二人', _narration(event)):
            return '「' + excerpt + '」\n\nご自身だけではなかったんですね。そう伺って、Emlisもほっとしました。'
        return None
    if (set(current['emotions']) != {'喜び'} or not excerpt.rstrip('。').endswith(('うれしい', '嬉しい'))
            or not memo.endswith(excerpt)
            or not re.search('「[^「」?？]{3,40}[?？]」', event) or event.count('「') != 1
            or _GUARD.search(event + '\n' + memo) or _UNSAFE_TEXT.search(memo)
            or _UNSAFE_TEXT.search(re.sub('「([^「」?？]+)[?？]」', r'\1', event))
            or _SPEECH.search(memo)):
        return None
    phrase = memo[:-len(excerpt)]
    if (not re.fullmatch(r'自分の[^。!?！？]{8,46}(?:もの|こと)が、[^。!?！？]{3,26}だったのか。', phrase)
            or re.search('私|俺|僕|なのに|けど|嫌|不安|悲し|寂し|つら|痛|迷惑|嘘|笑われ|病|事故|怒|悪口|気の毒', memo + event)):
        return None
    thought = 'ご自身の' + phrase[3:-3] + 'のかもしれませんね。'
    return '「' + excerpt + '」\n\n' + thought + 'そう思うと、Emlisも笑顔になります。'


def _reported_exchange(events, lines, moods):
    # Keep who spoke to whom even if the thought is the same in both
    # directions. Only admit one explicit, completed, first-person turn.
    if moods != {'喜び'} or len(lines) != 1 or any('「' in p.text for p in events):
        return None
    thought = lines[0].text
    if (not re.search(r'話|言葉|話せ|やりとり|会話|言え|伝え|聞け', thought)
            or not re.search(r'(うれし|嬉し)(い|かった)(です)?$', thought)
            or re.search(r'迷惑|怖|残念|無理|嫌|なかったら|だったら|勘違い|からか|つらい|悔し|悪口', thought)):
        return None
    person = r'[一-龥々ァ-ヶー]{1,8}(?:さん|君|ちゃん|くん)?'
    turns = []
    for event in events:
        m = re.fullmatch(r'([^「」!?？]{5,34})って[、，]?(?:(?:私|わたし|僕|俺)が(' + person
                         + r')に言った|(' + person + r')が(?:私|わたし|僕|俺)に言ってくれた)', event.text)
        if not m:
            continue
        message, recipient, speaker = m.groups()
        if (re.search(r'私|僕|俺|自分|あなた|って|けど|のに|言[わっ]|と聞|なら|命令|頼む|つもり|だったら|ですか$', message)
                or not re.search('よかった|易かった|やすかった|助かった|ありがとう|すごい|素敵|嬉しい|うれしい|楽しかった', message)
                or (recipient or speaker) in {'私', '僕', '俺', '自分'}):
            return None
        role = 'と、ご自身から伝えたんですね。' if recipient else 'と、声をかけてもらったんですね。'
        turns.append('「' + message + '」' + role)
    if len(turns) == 1 and events[-1].text.endswith(('に言った', 'に言ってくれた')):
        return turns[0] + '「' + thought + '」という言葉に、Emlisも笑顔になりました。'
    return None


def _scope_change(events, lines, proposed, moods):
    # These checks keep entire clauses intact. In particular, never
    # complete an omitted object from the closest event in a different
    # sentence. A cue about progress isn't itself the object of a wish.
    source = ''.join(p.visible for p in events + lines)
    claims = ''.join(p.visible for p in proposed)
    if moods == {'悲しみ'} and len(lines) in (2, 3):
        start, wish = lines[0].text, lines[1].text
        if (len(start) <= 42 and len(wish) <= 36 and 'ようになった' in start
                and re.search(r'やっと|ようやく|せっかく|ばかり|ところ', start)
                and re.search(r'たかった(?:なあ?|んだ|です)?$', wish)
                and 'を' not in wish and re.search(r'のに|けど|なのに|ばかり', start)):
            # Is the reply adding a particular moment as object, or
            # describing a new action in progress or already completed?
            added = re.findall(r'(?:瞬間を|最中|ときに|ことができた|している間|していた間)', claims)
            if any(word not in source for word in added):
                sentence = '「' + start + '」。「' + wish + '」という言葉が、Emlisには切なく響きました。'
                if len(lines) == 3:
                    later = lines[-1].text
                    if len(later) > 32 or not re.search('ずっと|何度も|今も|まだ', later):
                        return None
                    sentence = '「' + start + '」。「' + wish + '」のあとに続く「' + later + '」も、Emlisの胸に残りました。'
                # Where the diarist heard an explicit end date, that
                # bound must survive even when the wish omits its object.
                limits = [m[1] for e in events if (m := re.fullmatch(
                    r'([^「」、]{3,24}のは(?:今|来|再来)(?:年|月|週)まで)だって、[^、]{0,26}から聞いた', e.text))]
                if len(limits) == 1 and not re.search('撤回|延長|変わ|変更|になったら|もし|違っ|実は|じゃなく', source):
                    return '「' + limits[0] + '」と聞いたんですね。' + sentence
                return sentence
    # Possibility is not a neutral paraphrase of a committed reading.
    if moods == {'喜び'} and not re.search('かも|たぶん|多分|はず|おそらく|予定|かな|らしい|まだ', source):
        for line in lines:
            for verb in re.findall(r'([一-龥][ぁ-ん]{1,4}る)んだと思うと', line.visible):
                if (verb + 'かもしれない' in claims and len(line.text) <= 56
                        and re.search('うれし|嬉し|楽しみ|にやけ', line.text)):
                    return '「' + line.text + '」。その喜びが、Emlisにも伝わってきました。'
    return None


def _tone(lines, events, proposed, moods):
    # A nominated mood does not rule out another. Require a personal
    # reflection and no text supporting the newly asserted appraisal.
    if moods != {'悲しみ'}:
        return None
    text = ''.join(e.text for e in lines + events)
    for claim in proposed:
        if (re.search('悔しさ|後悔して|後悔が|悔やんで', claim.visible)
                and not re.search('悔|残念|くやし|すれば|たらよかった', text)):
            return Difference('appraisal', lines[-1], claim)
        if (re.search('うれしかったです|嬉しかったです|喜ばしい|とても素敵です|よかったですね', claim.visible)
                and not re.search('嬉し|うれし|よかった|良かった|幸せ|安心|喜び|ほっと|よい|素敵', text)):
            return Difference('appraisal', lines[-1], claim)
    return None


def _focus(lines, moods):
    # Prefer what was personally significant, not the longest event.
    values = []
    for pos, line in enumerate(lines):
        if (not 6 <= len(line.text) <= 70 or line.text != (_narration(line.text) or '')
                or _SPEECH.search(line.text) or line.text.endswith(('、', 'から', 'が', 'ので', 'って', 'て', 'のに', 'たり', 'とか'))
                or re.match('って|と思って|だって|それでなく|ではなく|じゃない|ではない|ないふり|本当は|たくない|ざまあ|嘲笑|あざ笑|バカ|馬鹿|ないけど', line.text)):
            continue
        score = sum(3 for m in moods if re.search(_MOOD[m], line.text))
        if re.search('ほんと|やっと|ようやく|いちばん|一番|だけ|くらい|ちょっと|初めて|久々|久しぶり|何度|つい|たった|何回', line.text):
            score += 1
        if re.search('って思|気づ|わかっ|思え|思って|感じ|みたい|かも|よかった|といい|かったな|かな$|てみたい|ことにした|好き|大事|大切', line.text):
            score += 2
        if len(_keys(line.visible)) >= 4:
            score += 1
        if score:
            values.append((score, pos, line))
    if not values:
        return None
    score, _, best = max(values, key=lambda x: x[:2])
    return best if score >= 3 else None


def _response(focus, lines, moods, risk):
    point = focus.text
    quote = '「' + point + '」'
    if len(moods) != 1:
        if (moods == {'喜び', '平穏'} and focus == lines[-1] and point.endswith(('楽しみ', '楽しみだ', '楽しみです'))
                and not re.search('けど|のに|だけど|なかった|心配|嫌|怖|不安', point)):
            return quote + 'と伺って、Emlisもなんだか楽しみになりました。'
        return None
    if '悲しみ' in moods:
        if re.search('がっかり|残念|悲し|さみし|寂し', point) and focus == lines[-1] and len(lines) > 1:
            earlier = lines[-2].text
            if re.search('つもり|楽しみ|てみたかった|たかった|予定だった|はずだった', earlier):
                return '「' + earlier + '」。そう思っていたぶん、' + quote + 'という言葉が、Emlisには切なく響きました。'
        if risk == 'appraisal' and focus == lines[0] and len(lines) == 2 and 'まだ' in point:
            if lines[-1].text.endswith(('時間かかった', '時間がかかった', '少しかかった')):
                return quote + '。そのあとに「' + lines[-1].text + '」と続くのが、Emlisには切なかったです。'
        if re.search(r'たかった|てもらいたかった|と思ってた|と思っていた|できるかと|はずだった', point):
            if (focus == lines[0] and len(lines) == 2 and re.search('次|今度|また', lines[1].text)
                    and not _SPEECH.search(lines[1].text) and lines[1].text.endswith(('よう', 'こう', 'たい', 'てみる'))):
                return quote + '。少しでもお話しできたらよかったですね。' if re.search(
                    '立ち話|おしゃべり|話せる|話ができ|話せたら', point
                ) else quote + '。そのあとの「' + lines[1].text + '」も、Emlisの心に残りました。'
            return quote + 'という言葉に、Emlisは胸がきゅっとしました。'
        if re.search('好きだった|日課|いつも|つい|毎朝|毎日|たびに', point):
            if '好きだった' in point and re.search('みたい|かも|かな|気が', point) and '話' in point:
                return quote + '。そんな何気ないやりとりのお話が、Emlisにはじんときました。'
            if '日課' in point and re.search('物足りな|さびし|寂し|さみし', point):
                return quote + '。毎日のことだったぶん、その寂しさが伝わってきます。'
            return quote + '。Emlisには、その何気ない時間が心に残りました。'
        return None
    if '平穏' in moods:
        if re.search('静か|落ち着|気楽|のんびり', point) and point.endswith(('十分です', '十分', '十分だった')):
            return quote + '。そんな時間が持てて、よかったですね。'
        if re.search('なくていい|しなくていい|なくてもいい|ずにいられる', point):
            return quote + '。そんなふうに過ごせる時間って、いいですね。'
        if re.search('てもいい|ていいか|なくてもいい', point) and point.endswith(('気になった', '思えた', '思った')):
            return quote + '。そう思える時間があって、よかったです。'
        if re.search('ほっと|安心|気楽|心地|落ち着|ゆっくり', point):
            return quote + 'という言葉に、Emlisもほっとしました。'
        return None
    if re.search('嫌|つら|辛|悔し|悲し|寂し|さみし|さびし|怒|くなかった|ならない|勘違い|できなかった|苦笑|困った', point):
        return None
    if point.endswith(('よかった', '良かった')) and len(lines) == 2:
        detail = lines[-1].text
        if (detail.endswith(('なので', 'からです', 'ですから')) and focus == lines[0]
                and re.search('私も|僕も|自分も|わたしも', detail) and not _SPEECH.search(detail)):
            return '「' + detail + '」と聞いて、' + quote + 'のひと言が、Emlisにはいっそうあたたかく響きました。'
    if risk == 'verb' and re.search('楽しかった|うれしかった|嬉しかった', point):
        return quote + '。そのときの楽しさが、Emlisにも伝わってきました。'
    if re.search('楽しみ|たのしみ', point):
        if len(point) <= 13 and len(lines) > 1:
            return None
        return quote + 'と伺って、Emlisまで楽しみになりました。'
    if re.search('笑った|わらった', point) and risk == 'plural':
        # Prefer the author's explicit wish, not the other speaker's words.
        requests = [p.text for p in lines if re.search('もっと|また', p.text)
                    and p.text.endswith(('てよ', 'てほしい', 'て欲しい', 'てほしいな'))]
        if len(requests) == 1 and not _SPEECH.search(requests[0]):
            return '「' + requests[0] + '」。' + quote + 'と聞くと、そのひと言にEmlisまで笑顔になります。'
    if re.search('嬉し|うれし|よかった|にやけ|好き|いいな|面白|おもしろ', point):
        if 'ればよかった' in point or 'えばよかった' in point or 'たらよかった' in point:
            return None
        return quote + '。そのひと言に、Emlisも思わず笑顔になりました。'
    return None


def _missed_focus(focus, lines, events, proposed, moods):
    # Check distinct support for the thought *after* removing shared event
    # words. An answer can retell the incident while missing its significance.
    if (len(focus.text) < 14
            or any(re.search(r'に(?:言った|言ってくれた|伝えた|話した)|から言われた', e.visible) for e in events)):
        # Never lose an attribution to improve a generic emotional focus.
        return False
    facts = _keys(' '.join(e.visible for e in events))
    thoughts = _keys(focus.visible) - facts
    answer = _keys(' '.join(p.text for p in proposed))
    meaningful = thoughts - {'今日', '今回', '気持', '時間', '自分', '思っ', '明日'}
    # Don't replace a response that already chose another well-supported
    # reflection from this entry.
    for line in lines:
        if line != focus and len((_keys(line.visible) - facts) & answer) >= 3:
            return False
    if len(meaningful) < 3:
        return False
    if re.search('てもいい|てもいいか|なくていい|ずに済んだ', focus.text) and moods == {'平穏'}:
        # An account of the surroundings can miss the actual shift.
        return (not re.search('いい|良い|大丈夫|構わ|かまわ|ほっと|安心|心地|落ち着|気楽|ゆっくり', ''.join(p.text for p in proposed))
                and len(facts & answer) >= 3 and len(meaningful & answer) * 2 < len(meaningful))
    # A correct fluent paraphrase need not repeat the writer's vocabulary.
    # Require a second signal before proposing another response.
    visible = ''.join(p.visible for p in proposed)
    ignored = not (meaningful & answer) and len(facts & answer) >= 2
    if ignored and not _RATING.search(visible):
        return True
    if len(meaningful & answer) * 4 > len(meaningful):
        return False
    # A new reversal can make the emotional reaction precede the event.
    return (len(facts & answer) >= 2 and 'のに' in visible and 'のに' not in focus.visible
            and not any('のに' in e.visible for e in events))


def check_mixed_time(current, draft):
    """Check two common changes of meaning: an outlook becomes a plan,
    or an action that took place before an event is moved to after it."""
    memo, event = (current.get(k) or '' for k in ('memo', 'memo_action'))
    moods = set(current.get('emotions') or ())
    if (moods not in ({'不安', '悲しみ'}, {'平穏', '不安'}) or not 80 <= len(event + memo) <= 600
            or _GUARD.search(memo + event) or _UNSAFE_TEXT.search(memo + event)
            or re.search('と言われ|という話|らしい|他人|だそう|聞いた|かもしれない|なかったら|迷惑|無理|怒り|やめて', memo)
            or not draft or len(draft) > 700):
        return None
    lines = _parts('memo', memo)
    plain = _narration(draft)
    if not plain or not 2 <= len(lines) <= 5 or any(len(p.text) > 75 for p in lines):
        return None
    # Do not turn an unwanted prospect into the writer's intention, or
    # permit a new first-person quote to stand in for a stated option.
    if moods == {'不安', '悲しみ'}:
        last = lines[-1].text
        considering = re.fullmatch(r'(.{6,36}になりそう)で、(.{5,29})かと考えて(?:います|いる|る)', last)
        if (not considering or not re.search(r'[ぁ-ん一-龥]ずに', considering[1])
                or not considering[2].endswith(('よう', 'こう', 'ろう', 'そう', 'おう', 'とう'))
                or not re.search('気が重い|腰が重い|気が進まない|気が乗らない|気力がない', lines[-2].text)):
            return None
        prospect, option = considering.groups()
        if (any(q not in event + memo and re.search('たい|つもり|しよう', q) for q in re.findall(r'「([^「」]+)」', draft))
                or re.search('ず[、に].{0,18}[よこごそとおぼもろ]うと(?:考え|思|決め)', plain)):
            return f'「{prospect}」。そう感じる中で、「{option}か」と考えていらっしゃるんですね。'
    elif lines[0].text.endswith(('よかった', '良かった')) and not re.search('後悔|残念|たらよかった|ばよかった|てほしかった', memo):
        during = re.fullmatch(r'([^、]{2,12})までの間に(.{3,35}た)', lines[1].text)
        if during and len(lines[0].text) <= 20:
            # Require both the actual boundary and the moved action.
            moved = re.search(r'その(?:後|あと)の([一-龥]{2,8})', plain)
            if (moved and moved[1] in during[2] and moved[1] not in event and moved[1] not in ''.join(p.text for p in lines[2:])
                    and not re.search(r'その(?:後|あと)の' + moved[1], memo) and not _SPEECH.search(lines[1].text) and not _PAST.search(lines[1].text)
                    and not re.search('誰か|家族|友人|さん|父|母|兄|姉|弟|妹|彼|妻|夫|[一-龥]が', during[2])):
                return f'「{lines[1].text}」。その間のことを伺うと、「{lines[0].text}」のひと言に、Emlisもほっとしました。'
    return None


def _borrowed_memory(action, memo, moods, draft):
    # A model may answer as if it, too, remembers the writer's experience.
    # A quoted first person in a proposed reply does not have that meaning.
    if (moods != {'喜び'} or not re.search(
            r'(?:^|[。\n])\s*(?:私|わたし|僕|Emlis)\s*[もは][^。\n]{3,100}(?:思い出し|覚えてい|経験があり|懐かしく)',
            _narration(draft) or '') or _NO_CELEBRATION.search(memo + action)):
        return None
    lines = _parts('memo', memo)
    if len(lines) != 2 or not all(len(p.text) <= 55 for p in lines):
        return None
    act, reason = lines
    if (re.fullmatch(r'「[^「」]+」(?:と|って|という).{1,22}(?:て|で)おいた', act.text)
            and re.search('添え|書い|記し|付け|つけ', act.visible)
            and re.match(r'(?:私|僕|わたし|自分)[もは]', reason.text)
            and reason.text.endswith(('から笑', 'から', 'からです'))
            and _narration(reason.text) == reason.text and not _SPEECH.search(reason.text)
            and not re.search('嫌|復讐|怪我|罰|いたずら|強制|だま|騙|困らせ|無断|悪口', memo + action)):
        return f'「{reason.text}」。そんなご自身の経験があって、あのひと言を添えたんですね。'
    return None


def _condition_and_contrast(events, lines, proposed, moods):
    """Do not turn a possible outcome into a result or a contrast into its cause."""
    if moods != {'喜び'} or len(lines) < 2 or any(_NO_CELEBRATION.search(p.text) for p in events + lines):
        return None
    plain = '\n'.join(p.visible for p in proposed)
    original = '\n'.join(p.visible for p in events + lines)
    # An inflected verb inside a conditional is not an unqualified claim
    # of success. Require a second, completed action in the diary itself.
    possible, done = lines[-2:]
    verb = re.search(r'([一-龥][ぁ-ん]{0,3}[えけげせてねべめれ]た)ら(?:ちょっと|少し|すごく|とても)?(?:嬉しい|うれしい)$', possible.text)
    if (verb and 8 <= len(possible.text) <= 36 and 6 <= len(done.text) <= 35
            and re.match('とりあえず|ひとまず|まずは|さっそく|先に', done.text)
            and done.text.endswith('た') and not re.search('なかった|なかったら|わざと|失敗|諦め|無理|やめ|ふり|落とし', done.text)
            and not re.search(verb[1] + '(?!ら)', original)
            and re.search(verb[1] + '(?:喜び|こと|今|という事実|のですね|んですね)', plain)):
        return f'「{possible.text}」。続く「{done.text}」に、Emlisも思わず笑顔になりました。'
    if (not re.fullmatch(r'[^、。]{2,10}(?:けど|けれど|けれども)(?:嬉しい|うれしい)', done.text)
            or not re.search('そのせいで|そのおかげで|さえも|までも嬉し', plain)
            or re.search('そのせいで|そのおかげで|さえも|までも嬉し', original)):
        return None
    recollections = [p.text.split('から、')[-1] for p in lines[:-1]
                     if re.search('いつ以来だろう|何年ぶりだろう', p.text)]
    if (len(recollections) == 1 and 12 <= len(recollections[0]) <= 46
            and not re.search('喧嘩|けんか|怒鳴|口論|避け|辞め|悪口|できなかった', original)
            and re.search('話せた|喋った|しゃべった|笑った|遊んだ|会えた|一緒に過ご', recollections[0])):
        return f'「{recollections[0]}」。そんな時間が持てたんですね。「{done.text}」に、Emlisも笑顔になりました。'
    return None


def compare(current, draft):
    action = (current.get('memo_action') or '').strip()
    memo = (current.get('memo') or '').strip()
    moods = set(current.get('emotions') or ())
    reported = _REPORTED_QUESTION.search(action)
    checked_action = _REPORTED_QUESTION.sub(r'\1', action, count=1) if reported else action
    if (not moods or not moods <= _MOOD.keys() or not 10 <= len(memo) <= 320
            or not 5 <= len(action) <= 440 or not draft or len(draft) > 700
            or _GUARD.search(memo + '\n' + action)
            or _UNSAFE_TEXT.search((memo + '\n' + checked_action).replace('「', '').replace('」', ''))):
        return None
    if '「' in memo or '」' in memo:
        return _borrowed_memory(action, memo, moods, draft)
    events, lines, proposed = _parts('action', action), _parts('memo', memo), _parts('draft', draft)
    if (not events or not lines or not proposed or len(lines) > 7 or len(events) > 9
            or any(len(p.text) > 90 for p in lines)):
        return None
    if (_SPEECH.search(memo) or re.search(
            '嬉しくな(?:い|かった)|うれしくな(?:い|かった)|楽しくな(?:い|かった)|笑えな|笑ってない|よくなかった|好きじゃ|'
            '安心できな|ほっとできな|つもりはな|強が|皮肉|なわけない|ばかに|からか|苦笑|無視して|褒めて|'
            '診察|体調|痛み|入院|通院|投薬|病院|しんど|悲しくな(?:い|かった)|寂しくな(?:い|かった)', memo + '\n' + action)):
        return None
    if (reported and action.count('「') >= 2
            and re.search(re.escape(reported[0]) + r'(?:と|って)(?:聞いた|聞いて|尋ねた)', action)
            and re.search(re.escape(reported[0]) + r'(?:と|って)(?:聞かれ|尋ねられ)', draft)):
        return _exchange_reflection(action, memo, moods, draft)
    # The selected emotion is never a licence to erase an additional
    # feeling in the author's own words, even on a generic acknowledgement.
    if moods == {'悲しみ'} and re.search('嬉し|うれし|笑った|幸せ|安心|喜び|ほっと|楽しかった|よかったです', memo):
        return None
    delta = (next(_actions(events, lines, proposed), None)
             or next(differences(events + lines, proposed), None) or _tone(lines, events, proposed, moods))
    if moods == {'喜び'} and re.search('嫌|寂し|怖|不安|残念|悔し|無理|つらい|悲し|苦し|腹が立|腹立', memo):
        return None
    scene = (_condition_and_contrast(events, lines, proposed, moods)
             or _scene_reply(events, lines, proposed, moods))
    if scene or reported:
        # Reported questions were never eligible for the general rewrites.
        return scene
    revised = _reported_exchange(events, lines, moods) or _scope_change(events, lines, proposed, moods)
    if revised:
        return revised
    if not delta and _GENERIC.search(draft) and len(lines) > 1:
        # The last line may carry the degree or the consequences of
        # what came before. Do not shorten it into a weaker reflection.
        if re.search(r'できそうにない|れそうにない|そうもない|れない|られない|てしまう|止まらな|'
                     r'眠れ|涙|泣|動け|ずっと|何度も|たまらな|ほどに|今もまだ', lines[-1].text):
            return None
    if delta or _GENERIC.search(draft):
        pair = _personal_pair(lines, delta.kind if delta else 'echo', moods)
        if pair:
            return pair
    focus = _focus(lines, moods)
    if (delta and delta.kind == 'time' and delta.source.field == 'memo' and moods == {'喜び'}
            and not re.search('けが|失敗|つらい|嫌だ|怖い|痛い|悲し|休めな|悔し|残念', action + memo)):
        accomplished = [p for p in events if '初めて' in p.visible and p.text.endswith('た')
                        and not _PLANS.search(p.visible) and not _SPEECH.search(p.text) and p.text == _narration(p.text)]
        if len(accomplished) == 1 and 'ない' not in accomplished[0].text and 'なかった' not in accomplished[0].text:
            return '「' + delta.source.text + '」。それだけに、「' + accomplished[0].text + '」と聞いて、Emlisもうれしくなりました。'
    if ((delta and delta.kind == 'duration' or _GENERIC.search(draft)) and len(lines) >= 2 and moods == {'喜び'}
            and lines[-1].text.endswith(('伝えたい', '言いたい', '話したい', '知らせたい', '報告したい'))
            and re.search('教わ|教えて|もらっ|くれた', lines[-2].text)
            and not re.search('嫌|怒|苦し|怖|悔し|残念|じゃない', memo)):
        return ('「' + lines[-2].text + '」と伺って、最後の「' + lines[-1].text
                + '」に、Emlisも思わず笑顔になりました。')
    if not focus:
        return None
    if not delta:
        # Acknowledging a whole diary verbatim is not an error of fact.
        # Prefer one distinct reflection when the writer gave us one.
        if not _GENERIC.search(draft):
            if not _missed_focus(focus, lines, events, proposed, moods):
                return None
        elif len(lines) < 2 or (len(focus.text) < 14 and not (len(lines) == 2 and lines[-1].text.endswith('なので'))):
            return None
    return _response(focus, lines, moods, delta.kind if delta else 'echo')
