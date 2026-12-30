"""Return to the writer's own words when a response misses their contrast.

Only the initial, single-record diary reader can offer a repair. A turn needs
two compatible pieces of evidence. Preserve whole clauses (including agents,
negation, degree and time) and distinguish a listener's reaction from a fact.
Never stitch together fragments of the model's rejected interpretation.
"""
from __future__ import annotations

import json
import re

from .diary_attention import _narration, bound_reading, unsupported
from .observation_voice import polite_text


# Speech, corrections, directions and high-stakes contexts need their existing
# readers. In particular, don't turn a reported wish into our encouragement.
_RESERVED = re.compile(
    r'[『』“”"（）()<>【】@＠#＃:：?？\x00-\x09\x0b\x0c\x0e-\x1f]|'
    r'らしい|によれば|とのこと|だそう|(?:って|と)(?:話|書|伝え|願|きい)|'
    r'わけじゃ|わけでは|とは限ら|ってことじゃ|というより|訂正|取り消|本当は|なんて嘘|どころか|じゃない|冗談|皮肉|'
    r'(?<!必)死|殺|暴力|殴|自傷|消え|傷つ|虐|仕返し|復讐|憎|いじめ|診断|病気|'
    r'命令|指示|出力|応答|プロンプト|ください|システム|Emlis|CMEE|https?|[0-9０-９]{6}', re.I)
_OTHER_VOICE = re.compile(r'私|俺|僕|ぼく|わたし|あたし|うちら|おれ|あなた|お前|君[がのをはに]')
_TURN = re.compile(r'^(?:だけど|けれども?|でも|けど|ただ|それでも|一方で|なのに)[、，]?\s*(.+)$')
_RELIEF = re.compile(r'(?:ほっと|ホッと|安心)し(?:た|ている|てる)$|(?:ほっと|ホッと|安心)する$')
_JOY = re.compile(r'(.+)(?:の[はが]|こと[はが])(?:うれし|嬉し)(?:い|かった)$')
_LOSS = re.compile(r'(?:寂し|淋し|さみし|さびし|悲し|かなし)(?:い|くなる|かった)$')
_RECALL = re.compile(r'(.+た)っけ$')
_BEFORE = re.compile(r'以前|前は|昔|ころは|頃は|当時|あの時')
_NOW = re.compile(r'^(?:今(?:は|なら|じゃ|では|の)|いまは|最近|この頃|このごろ)')
_EXPLANATORY = re.compile(r'(?:ている|ていた|でいた|だった|くれた|になった|いられる|ない|かった|見える|できる)$')


def _recall(line):
    m = _RECALL.fullmatch(line)
    if not m or _OTHER_VOICE.search(line):
        return None
    return re.sub(r'してた$', 'していた', m[1]) + 'んですね。'


def _relief_focus(line):
    degree = re.search(r'(ほんの少し|少しだけ|少し|ちょっと|やっと|ようやく)?(?:ほっと|ホッと|安心)', line)
    return '「' + (degree[1] or degree[0]) + '」'


def _both(lines):
    # An explicit change of tone doesn't cancel the first appraisal.
    turn = _TURN.fullmatch(lines[-1])
    glad = _JOY.fullmatch(lines[-2])
    if glad and turn and _LOSS.search(turn[1]) and not _OTHER_VOICE.search(''.join(lines)):
        anchor = ''
        if len(lines) == 3:
            if not re.search(r'たの[もは]ここだった$', lines[0]):
                return None
            anchor = '「' + lines[0] + '」と伺って、'
        if len(lines) > 3 or not glad[1].endswith(('た', 'だ', 'る')):
            return None
        return (anchor + glad[1] + 'ことが、Emlisもうれしいです。'
                + '「' + turn[1] + '」という思いも、一緒にあるんですね。')
    if len(lines) >= 3 and _RELIEF.search(lines[-1]) and _TURN.match(lines[-2]):
        prior = lines[-3]
        possibility = _TURN.fullmatch(lines[-2])[1]
        if (prior.endswith(('たかったな', 'たかったなあ', 'たかった'))
                and possibility.endswith(('れる', 'できる', '間に合う'))
                and not _OTHER_VOICE.search(possibility + lines[-1])):
            return ('「' + prior + '」という気持ちもあったんですね。'
                    + '「' + lines[-1] + '」の' + _relief_focus(lines[-1]) + 'が、Emlisの心に残りました。')
    if (len(lines) >= 2 and _LOSS.search(lines[-2]) and _RELIEF.search(lines[-1])
            and not _OTHER_VOICE.search(lines[-2])):
        return (lines[-2] + 'んですね。「' + lines[-1] + '」の'
                + _relief_focus(lines[-1]) + 'も、Emlisは大切に聞きたいです。')
    # The diarist can be pleased about progress and still have misgivings.
    # Quote both thoughts, including the word that marks how long it took.
    effort = re.match(r'やっと|ようやく|せっかく|ついに', lines[-1])
    if (effort and _BEFORE.search(lines[0]) and _NOW.match(lines[1])
            and lines[-2].endswith(('んだなあ', 'んだな', 'んだなぁ'))
            and not lines[-2].endswith(('ないんだな', 'ないんだなあ'))):
        return ('「' + lines[-2] + '」と感じられたんですね。'
                + '「' + lines[-1] + '」の「' + effort[0] + '」が、Emlisの心に残りました。')
    return None


def _change(lines):
    first, now = lines[:2]
    past = _recall(first)
    if not (past and _BEFORE.search(first) and _NOW.match(now)):
        return None
    if _OTHER_VOICE.search(now):
        return None
    if len(lines) == 2 and now.endswith(('いられる', 'できる', 'ていい', 'でいい')):
        return past + now + 'って、いいですね。'
    if len(lines) == 3 and _RELIEF.search(lines[-1]) and _EXPLANATORY.search(now):
        if lines[-1].endswith('と思うとほっとする') and not _OTHER_VOICE.search(lines[-1]):
            prospect = lines[-1].removesuffix('と思うとほっとする')
            if prospect.endswith(('る', 'い', 'く')):
                return now + 'んですね。' + prospect + 'ことに、Emlisもほっとしました。'
    return None


def _wish(lines):
    first, last = lines[0], lines[-1]
    if len(lines) == 2 and last.endswith('でいたい') and not _OTHER_VOICE.search(first + last):
        if _EXPLANATORY.search(first) and re.search(r'のに|気づけば|気がつくと|いつの間にか', first):
            return first + 'んですね。' + last[:-4] + 'でいられますように。'
    if len(lines) == 3 and last.endswith(('といいな', 'といいなあ', 'たらいいな')):
        past = _recall(first)
        if past and first.endswith('くれたっけ') and re.search('今度|次[はの]', lines[1]):
            return past + '今度は「' + last + '」と願うところに、Emlisは温かさを感じました。'
    if (len(lines) == 3 and re.search(r'自分が.{0,8}(?:笑顔|笑っ|にやにや|にこにこ|微笑)', first)
            and not re.search('苦笑|笑われ|笑えな|笑ってな|笑いもの|無理|つら|作り笑|嫌|泣|嘲|馬鹿|バカ|怒|恥', ''.join(lines))
            and not _OTHER_VOICE.search(lines[1])
            and last.endswith(('帰りたい', '戻りたい', '走りたい', '座りたい', '眠りたい'))
            and not _OTHER_VOICE.search(last)):
        return ('「' + first + '」って、読んでいるEmlisまで笑顔になりました。'
                + last[:-3] + 'れますように。')
    if len(lines) == 2 and first.endswith(('ほど', 'くらい', 'ぐらい')) and not _OTHER_VOICE.search(first):
        # A possibility thought about afterwards is not a promise or a plan.
        thought = re.fullmatch(r'(.{1,10}、)(.+(?:よう|おう)かな)、?(?:なんて|って|と)思った', last)
        if thought and not _OTHER_VOICE.search(thought[1]):
            return (first + 'だったんですね。' + thought[1] + '「' + thought[2]
                    + '」とふと思ったこと、Emlisはなんだかうれしいです。')
    return None


def _delight(lines, memo):
    first, last = lines[0], lines[-1]
    if len(lines) == 2 and memo[len(first)] in '！!' and not _OTHER_VOICE.search(last):
        if last.endswith(('見える', '感じる', '思える')) and re.search('かわい|可愛|きれい|綺麗|素敵|好き', last):
            return '「' + first + '」って、目に浮かぶようです。' + last + 'んですね。'
    if (len(lines) == 3 and last.endswith('たい') and not _OTHER_VOICE.search(last)
            and re.search(r'(?:楽し|おもしろ|面白)くなっ(?:て|たら)、', first)
            and re.search('気づけば|気がつけば|いつの間にか', first)):
        # The writer's enjoyment belongs to the discovery in this clause.
        # A later conditional does not tell us what made the writer happy.
        return '「' + first + '」って、Emlisまで楽しくなりました。' + last + 'んですね。'
    # A short exclamation repeated from the preceding observation can
    # matter more than the duration of the task mentioned in the action.
    if (len(lines) == 3 and len(lines[1]) <= 20 and lines[1] + '！' in memo
            and last.endswith(('満足です', 'うれしいです', '嬉しいです', '最高です'))
            and not _OTHER_VOICE.search(first) and first.endswith(('いる', 'ある', 'できた', 'った'))
            and not re.search(r'ない|やだ|なかった', lines[1])):
        return first + 'んですね。「' + lines[1] + '！」に、Emlisまでうれしくなりました。'
    if (len(lines) >= 3 and re.search(r'(?:笑っちゃった|笑ってしまった|にやけた|笑みがこぼれた)$', last)
            and lines[-3].endswith(('くれた', 'ていた', 'だった')) and not _OTHER_VOICE.search(lines[-3])
            and re.search('そうそう|やっぱり|思い出|懐かし|あの頃|昔', lines[-2])):
        return (lines[-3] + 'んですね。「' + lines[-2]
                + '」という言葉に、Emlisも思わず笑顔になりました。')
    return None


def _remembered_words(memo, moods):
    # Exactly one *actual* spoken phrase in a memory. Never turn the
    # writer's expectation of a next time into a completed event.
    quoted = re.findall(r'「([^「」！？!?。]{2,18})」(?:って|と)言(?:った|う|っていた|ってた)(?:んだ(?:よね|よ|な)?|よね|ね)?[。\n]', memo)
    if len(quoted) != 1 or moods != {'悲しみ'} or memo.count('「') != 1 or memo.count('」') != 1:
        return None
    last = memo.rstrip('。').split('。')[-1].strip()
    if (len(last) > 52 or '「' in last or _OTHER_VOICE.search(last) or re.search('って言|と言|って聞', last)
            or not re.search('つもり|気でいた|と思っていた|予定', last)
            or not re.search('(?:寂し|さびし|さみし|悲し)くなった$', last)):
        return None
    return '「' + quoted[0] + '」というひと言が、Emlisの心にも残りました。' + last + 'んですね。'


def _missed(memo, draft, current):
    # Restrict intervention to fallback, conflict, or an added claim.
    if ('書いてくださったのですね。Emlisは' in draft or '聞かせてくださって、ありがとうございます' in draft
            or unsupported(draft, current)):
        return True
    source = memo + (current.get('memo_action') or '')
    # A first person recipient outside the author's quotation, or a new
    # possessive joining two details, can reverse who did what to whom.
    visible = _narration(draft) or ''
    if re.search(r'[私僕俺](?:に|が|を|の)', visible):
        return True
    if any(m[0] not in source and m[1] in source and m[2] in source
           for m in re.finditer(r'([一-龥々ァ-ヶー]{1,8})の([一-龥々ァ-ヶー][ぁ-ん]{0,2}さ)', visible)):
        return True
    # New labels for someone's character or feelings and figurative
    # embellishments must not take the place of an explicit appraisal.
    if any(m[0] not in source for m in re.finditer(
            r'待てないほど|戻りたい|任せていた|任されていた|悔しさ|ふざけ|勇気|決意|踏み出|見守|まるで|心地よ|いとおし|愛おし|静寂|新しい命|ワクワク|染み付', visible)):
        return True
    if (re.search(r'(?:来月|明日|来週|来年|今度|次回).{0,30}(?:つもり|予定|気でいた|と思っていた)', memo)
            and re.search(r'(?:来月|明日|来週|来年|今度|次回).{0,24}(?:ていた|ました|たのに)', visible)
            and not re.search(r'つもり|予定|気でいた|と思って', visible)):
        return True
    # A duration between milestones doesn't describe a task's duration.
    if re.search(r'まで.{0,4}[一二三四五六七八九十0-9]+(?:か月|ヶ月|年|日|時間)', source) and re.search('かかり|かかっ|かけて', draft):
        return True
    return False


def _covered(clause, draft):
    # Compare the contents of the appraisal, not a bare emotion name.
    # Ignore punctuation and speaker padding. Short common suffixes alone
    # are not enough to establish that the response attended to this part.
    def grams(line):
        clean = re.sub(r'[、。「」！\s]', '', line)
        return {clean[i:i + 4] for i in range(max(0, len(clean) - 3))}
    source = grams(clause)
    return (len(source & grams(draft)) >= max(2, len(source) // 5)
            or any(term in draft for term in re.findall(r'[一-龥々ァ-ヶー]{3,}', clause)))


_POSITIVE = re.compile(r'心待ち|待ち望|待ち遠し|笑|拍手|やった|喜|よかった|嬉し|うれし|楽し|最高|にこにこ|ほほえ|おめでとう|にやけ')
_NEGATIVE = re.compile(r'悲し|かなし|寂し|さみし|さびし|つら|辛か|泣|しょんぼり|残念|がっかり|切な')
# Quoted or attributed closings are not a first-person appraisal.
_REPORTED = re.compile(r'って言|と言|って聞|と話|って話|って思われ|と聞い|なんてね|[ぁ-ん]そうだ|ってさ|だって$|らしい|のだそう')


def _closing(lines, moods, draft, missed):
    """Choose the author's appraisal over an unrelated lead or added cause."""
    previous, last = lines[-2:]
    narrative = ''.join(lines[:-1])
    if len(last) > 51 or _REPORTED.search(last):
        return None
    covered = _covered(last, draft)
    if moods == {'悲しみ'} and _POSITIVE.search(narrative) and _POSITIVE.search(draft):
        # No assumption of irony: the opening could describe someone else,
        # a joke or genuine shared pleasure. Receive the actual wish.
        attributed_eagerness = any(m[0] not in narrative + last for m in
                                  re.finditer('心待ち|待ち望|待ち遠し|楽しみにし|喜んで|うれしかった', draft))
        if ((not covered or attributed_eagerness) and re.search(r'たかった(?:だけ)?(?:のに|な?んだけど|なあ?|んだなあ?)$|(?:た|だ)のにな[あぁ]?$', last)
                and not re.search('けど.{2,}|ってた|さんが|彼[女が]|[父母姉妹兄弟]が', last)):
            return '「' + last + '」という言葉が、Emlisには切なく響きました。'
        # Don't explain tears as gratitude for another person's happiness.
        if (_NEGATIVE.search(previous) and not _OTHER_VOICE.search(previous + last)
                and re.search('(?:つらい|辛い|寂しい|悲しい|さみしい|切ない)$', last)
                and re.search('温か|あたたか|やさし|優し|うれし|嬉し|ありがた|感謝', draft)
                and not re.search('温か|あたたか|やさし|優し|うれし|嬉し|ありがた|感謝', narrative)
                and previous.endswith(('泣いた', '涙が出た', '泣いてしまった'))):
            return previous + 'んですね。「' + last + '」という言葉に、Emlisも胸が痛みます。'
    if _REPORTED.search(narrative) or re.search('無理に笑|嘘|ふりを|作り笑|仕方なく|笑うしか|嫌だ|悔しい|怖い', narrative + last):
        return None
    if '悲しみ' in moods and '喜び' in moods and missed:
        if (re.search('笑いが止まらなかった|笑い合った|楽しかった|うれしかった', previous)
                and last.endswith(('寂しくなった', '悲しくなった', 'さみしくなった'))
                and not _OTHER_VOICE.search(previous + last)):
            if not previous.endswith(('た', 'だ')):
                return None
            return (previous + 'んですね。「' + last
                    + '」という言葉が、Emlisには切なく響きました。')
    if '平穏' in moods and '悲しみ' in moods and _RELIEF.search(last) and not _LOSS.search(previous):
        loss = [s for s in lines[:-1] if _NEGATIVE.search(s) and not _OTHER_VOICE.search(s)]
        if (len(loss) == 1 and not _NEGATIVE.search(draft) and not _OTHER_VOICE.search(last)
                and loss[0].endswith(('た', 'い')) and not re.search(r'泣か|泣いてな|くない', loss[0])):
            return (loss[0] + 'んですね。「' + last
                    + '」という言葉にも、Emlisはほっとしました。')
    if '喜び' not in moods or '悲しみ' in moods or _OTHER_VOICE.search(last):
        return None
    if not missed and covered:
        return None
    if (re.search('楽し|面白|おもしろ|嬉し|うれし|夢中', previous)
            and not _NEGATIVE.search(previous) and not _OTHER_VOICE.search(previous)
            and last.endswith(('楽しみになった', '楽しみだ', '待ち遠しい'))
            and not re.search('楽しみ|待ち遠し', draft) and previous.endswith(('かった', 'だった', 'ていた'))):
        return previous + 'んですね。「' + last + '」と聞いて、Emlisまでうれしくなりました。'
    # Keep the joke the author enjoyed. Don't apply a new judgement to
    # their activity or to another person.
    if not re.search(r'ふざけ|変な|奇妙|滑稽|おかしな|おどけ', ''.join(lines)):
        play = re.fullmatch(r'(.{4,24})のが(?:面白くて|おかしくて|楽しくて)、(.+遊んだ)', last)
        if play and re.search(r'ふざけ|変な|奇妙|滑稽|おかしな|おどけ', draft):
            return '「' + play[1] + '」って、Emlisも思わず笑ってしまいました。' + play[2] + 'んですね。'
    # Keep a precise point of resemblance in the writer's own voice.
    if (re.search(r'(?:同じ|一緒|そっくり|変わらな|似て)', last)
            and last.endswith(('うれしかった', '嬉しかった', 'うれしい', '嬉しい'))
            and not _OTHER_VOICE.search(previous) and previous.endswith(('たなあ', 'たなぁ', 'たっけ'))):
        return ('「' + previous + '」と思い出されたんですね。'
                + '「' + last + '」と読んで、Emlisもうれしくなりました。')
    if (len(lines) >= 3 and re.search('笑っちゃ|にやけ|笑顔|ほっと|ほほえ', previous)
            and last.endswith(('がいいなと思った', 'でいたいと思った', 'でいたいなと思った'))
            and not re.search('他人|誰か|さんが|[彼母父姉兄弟妹]が', previous)):
        wish = last.removesuffix('と思った')
        return '「' + wish + '」って、そこまでの時間の余韻がEmlisにも伝わってきました。'
    return None


# A single *explicit* appraisal may occur anywhere in prose. The adjacent
# sentence can be about something else. These are endings of complete
# clauses, not instructions to infer an emotion from its subject.
_APPRAISAL = {
    '喜び': re.compile(r'(.{7,52}(?:た|だ|る|い|く|う))(?:の|こと)[はが](?:嬉し|うれし)(?:い|かった)$'),
    '平穏': re.compile(r'(.{7,52})と思(?:うと|ったら|ったとき)[、，]?(?:やっと|少し|ちょっと|ようやく)?'
                     r'(?:ほっとした|安心した|肩の力が抜けた|ホッとした)$'),
    '悲しみ': re.compile(r'(.{7,52})(?:の|こと)[はが](?:悲し|寂し|さみし|つら)(?:い|かった)$'),
}


def _explicit_point(lines, moods, draft, missed):
    if (not missed or _REPORTED.search(''.join(lines))
            or any(re.search('わけ|違った|撤回|無理に笑|苦笑|笑うしか|そう見え|ふりを|作り笑|逆に|くなかった', line)
                   for line in lines)):
        return None
    hits = [(mood, match) for line in lines for mood, pattern in _APPRAISAL.items()
            if (match := pattern.fullmatch(line))]
    if len(hits) != 1:
        return None
    mood, match = hits[0]
    # Never pick one side of two written evaluations, or override a
    # correction or qualification in the remaining text.
    if mood not in moods or any(
            re.search('うれし|嬉し|悲し|ほっと|寂し|つらい|安心|さみし|でも|けど|ただ、|だけど|本当は|やっぱり|実は|とはいえ', line)
            for line in lines if line != match[0]):
        return None
    point = match[1]
    if point.startswith(('でも', 'ただ、', 'けど', 'それなのに')) or point.endswith(('、', '。')):
        return None
    if mood == '喜び':
        return '「' + point + '」と聞いて、Emlisもうれしいです。'
    if mood == '平穏':
        return '「' + point + '」って、そう思えたことにEmlisもほっとしました。'
    return '「' + match[0] + '」という言葉が、Emlisには切なく響きました。'


def compose(current, draft):
    """A suggestion, subject to the normal product validation before saving."""
    memo = (current.get('memo') or '').strip()
    action = current.get('memo_action') or ''
    moods = set(current.get('emotions') or ())
    if (not moods or not moods <= {'喜び', '悲しみ', '平穏'}
            or not 12 <= len(memo) <= 150 or _RESERVED.search(memo + '\n' + action)):
        return None
    missed = _missed(memo, draft, current)
    if '「' in action or '」' in action or re.search('って言|と言', action):
        return None
    if '「' in memo or '」' in memo:
        result = _remembered_words(memo, moods) if missed else None
        return _checked(result, current)
    lines = [s.strip() for s in re.split(r'[。!！\r\n]+', memo) if s.strip()]
    if not 2 <= len(lines) <= 4 or any(len(s) < 4 or len(s) > 54 for s in lines):
        return None
    if any(s.endswith(('、', 'が', 'のに', 'から', 'って', 'て', 'たいけど')) for s in lines):
        return None
    if 'でもない' in memo:
        if not missed:
            return None
        # Honour an explicit limit on interpretation. Receive only the
        # positive description that the diarist chose to leave at the end.
        if (moods == {'喜び'} and re.search('意味|解釈|深読み|詮索', memo)
                and 'ないでほしい' in memo and not _OTHER_VOICE.search(lines[-1])
                and lines[-1].endswith(('うまかった', '美味しかった', 'おいしかった', '楽しかった', 'よかった'))):
            return _checked('「' + lines[-1] + '」って、いいですね。', current)
        return None
    # Before joining sentences, see whether the draft even acknowledges
    # the author's closing appraisal. This includes ironic openings.
    focus = _closing(lines, moods, draft, missed)
    if focus:
        return _checked(focus, current)
    if not missed or any(s.endswith('けど') for s in lines) or re.search('って言|と言|って聞|笑うしか|[楽嬉]しくなかった|嫌だった|作り笑|振りを', memo):
        return None
    result = None
    if '悲しみ' in moods:
        if '喜び' in moods or '平穏' in moods:
            result = _both(lines)
    else:
        if re.search(r'しんど|悲し|やめたい|怖|つらい|嘘|ふりを|[笑楽]しくな[いか]|嫌だ|後悔|泣|怒|悔し|不快|やっぱりやめ', memo):
            return None
        result = _change(lines) or _wish(lines)
        if not result and '喜び' in moods:
            result = _delight(lines, memo)
    if not result:
        result = _explicit_point(lines, moods, draft, missed)
    return _checked(result, current)


def _checked(result, current):
    if not result or len(result) > 125 or unsupported(result, current) or polite_text(result) != result:
        return None
    return result


def aligned(request, draft):
    from .diary_alignment import check_mixed_time, compare
    from .diary_perspective import receive

    if result := receive(request, draft):
        return _checked(result, json.loads(request.material_json)['current'])

    bound = bound_reading(request, review_dates=True, align=True, postcheck=True)
    if not bound or bound[0].correction:
        return None
    current = bound[2]
    if '不安' in current['emotions']:
        return _checked(check_mixed_time(current, draft), current)
    if len(((current.get('memo_action') or '') + '\n' + current['memo']).strip()) < 80:
        return None
    return _checked(compare(current, draft), current)


def review(request, draft):
    from .diary_evidence import review_claim

    result = review_claim(request, draft)
    if not result:
        return None
    bound = bound_reading(request, review_dates=True)
    return _checked(result, bound[2]) if bound else None


def suggest(request, draft):
    # A short Free projection can have priority over the diary prompt.
    # Apply exactly the same binding requirement without altering any prompt.
    checked = review(request, draft)
    if checked:
        return checked
    bound = bound_reading(request)
    if bound and (request.diary_attention or re.search('[！!]', bound[2].get('memo') or '')):
        prior = compose(bound[2], draft)
        if prior:
            return prior
    from .diary_evidence import repair, asserts_choice
    if not bound and asserts_choice(draft):
        bound = bound_reading(request, check_intent=True)
        if bound:
            return _checked(repair(bound[2], draft, intent_only=True), bound[2])
    if bound:
        return _checked(repair(bound[2], draft), bound[2])
    return None
