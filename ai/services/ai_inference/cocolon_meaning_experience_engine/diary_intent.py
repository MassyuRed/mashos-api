"""Keep an expressed intention separate from a result or a reported action."""
from __future__ import annotations

import re

from .diary_attention import _narration
from .diary_dialogue import _OTHER, _turns
from .diary_link import _REPORTED, _safe


# A single utterance can contain a question and an offer. Match the
# complete question, including the question mark, in that order. The
# remaining offer cannot supply evidence of acceptance.
def _question(event, draft):
    source = _turns(event, source=True)
    if any(t.question for t in source):
        return True
    quote = re.search(r'[「『]([^「」『』？?。]{3,40})[？?][ 　]*([^「」『』？?。]{2,28}(?:ようか|おうか|こうか|ろうか|ますよ))[」』]', event)
    echoes = [t for t in _turns(draft, source=False) if t.question]
    outside = _narration(draft)
    return (quote and len(echoes) == 1 and quote[1] == echoes[0].text
            and re.match(r'(?:と|って)(?:声|聞|尋|話|言|訊)', echoes[0].after)
            and outside is not None and not re.search('ですか|ますか|でしょうか|ください', outside))


_SELF = r'(?:こっち|わたし|私|僕|自分|俺)'
_WISH = re.compile(
    rf'(?:{_SELF}(?:は|も))?((?:今度|次|いつか|せめて|本当は|今度こそ|できれば|また|もう|一度|もっと|これから|今年|来年|来週|明日|やっぱり|少し|ちょっと|このまま)?'
    r'[^。！？?「」]{2,32}(?:したい|きたい|いたい|りたい|[てで読飲休住踏]みたい|えたい|けたい|べたい|せたい|めたい|たかった|たくなった|といいな|てほしい|てほしかった)(?:なあ?|よ|んだよね|かも|けど|んよね)?)$')
_UNSAFE = re.compile(
    r'皮肉|無理に|言わされ|振りを|ふりを|思い込|誰かが|教えて|話していた|と言っ|聞かされた|'
    r'だそう|願うふり|本当は違|訂正|言い直|取り消|やめた|やめて|嫌が|傷つけ|殴|自傷|嘘|'
    r'という話|そうじゃない|わけじゃ|でなく|とは思わ|つもりは|他人|ために言|らしい|だったらしい|だなんて')
_OVERSTATED = re.compile(
    r'もらえた|くれたんですね|叶った|かなった|実現|できたんですね|伝えられた|形にし|伝わった|'
    r'決まった|引き受けた|任され|実行した|乗り越え|達成|約束をした|責任感|成長の|証拠|自信につな')


def _wish(event, lines, draft, moods, rejected):
    if not 1 <= len(lines) <= 3 or _OTHER.search(''.join(lines)):
        return None
    wish = _WISH.fullmatch(lines[-1])
    if not wish or re.search('なりき|みたいな|だったみたい|だったなあ|痛い|死にたい|消えたい|たかっただけ|痛かった|寒かった|暑かった|眠たかった|重たかった|冷たかった', wish[1]):
        return None
    if not rejected and not _OVERSTATED.search(draft):
        return None
    desire = wish[1]
    if len(lines) == 1:
        if rejected and '喜び' in moods and desire.startswith(('次', '今度', 'いつか', 'また', '来週')):
            return f'「{desire}」と、もう次のことを思い描いていらっしゃるんですね。Emlisも楽しみになりました。'
        return None
    first = lines[0]
    if '怒り' in moods and len(lines) == 3 and first.startswith(('なんで', 'どうして', 'なぜ')):
        then = re.match('(?:去年|前回|この前|先週|昨日|前は|前に)', lines[1])
        if then and then[0] not in ('前は', '前に') and desire.startswith(('今回', '今年', '今度', '今日は', '次は')):
            return f'「{first}」と、その場で引っかかったんですね。{then[0]}のことを思い返すと、「{desire}」というお気持ちもよくわかります。'
    if len(lines) != 2 or len(first) > 45:
        return None
    if '悲しみ' in moods and re.search('たかった|てほしかった', desire):
        if re.search('(?:たら|れば)なあ?$|できなかった|なかった|間に合わず|無理だった|残念だった|帰ってきた', first):
            return f'「{first}」。そう思いながらの「{desire}」に、心残りが伝わってきました。'
    if re.search('できなかった|なかった|うまくいかず|失敗した|難しかった|苦手だった|しまった|足りず|ちゃった', first):
        if '不安' in moods and re.search('次|今度|これから|明日|もう|せめて|ちゃんと|今は', desire):
            return f'「{first}」んですね。「{desire}」と思っているからこそ、そこが気がかりですよね。' if first.endswith('た') else None
        if '喜び' in moods and re.match('今度|次|また|いつか|もう', desire):
            return f'「{first}」。それでも「{desire}」と伺って、次を楽しみにしているお気持ちが伝わってきます。'
    if not rejected:
        return None
    if '喜び' in moods and re.search('うれし|嬉し|おもしろ|面白|楽しかった|笑った|ほっとした|よかった', first):
        if not re.search('なかった|じゃない|とは違|無理|なくて|ればよかった|たらよかった', first):
            return f'「{first}」というお話のあとに続く「{desire}」に、楽しみが広がっていくのを感じます。'
    return None


def _different_roles(event, lines, draft, moods):
    if len(lines) < 2:
        return None
    # The person who relays news need not be its subject. Retain the
    # writer's conjecture as such. Do not assert the subject's feelings.
    relay = re.search(r'([^、。「」]{1,8})から、([^、。「」]{1,8})が.{1,32}と(?:電話|連絡|メール|知らせ)', event)
    if relay and len(lines) == 2 and relay[1] != relay[2] and moods == {'喜び', '不安'}:
        later = re.fullmatch(re.escape(relay[1]) + r'は.{2,16}けど、(.{3,32}だろうな)って、(.{4,28})', lines[1])
        if (later and re.search('わくわく|ワクワク|うれし|嬉し|喜んで', lines[0])
                and re.search('さっきから|今も|いまも|ずっと', later[2])
                and re.search(re.escape(relay[1]) + '[がは].{0,18}(?:一人|不安|心細|待って)', draft)
                and not _OTHER.search(later[1] + later[2])):
            return f'「{lines[0]}」。今は「{later[1]}」と気になって、「{later[2]}」ほどなんですね。'
    if len(lines) == 3 and '不安' in moods:
        contrast = re.fullmatch('(.{2,22}(?:落ち着いた|安心した|ほっとした))のは(.{1,8})の方', lines[0])
        own = re.fullmatch(_SELF + 'は(.{2,30}(?:緊張していた|どきどきしてた|バクバクだった|不安だった))', lines[1])
        if contrast and own and not _OTHER.search(own[1]) and re.fullmatch('(?:今|いま)は.{1,22}(?:できそう|落ち着いた|ほっとした)', lines[2]):
            return f'「{lines[0]}」で、ご自身は「{own[1]}」んですね。「{lines[2]}」と伺って、Emlisもほっとしました。'
    # Editing one field does not imply that an error in a different
    # field was fixed. Refer to each by its own name.
    fixed = re.fullmatch(r'([^。、]{1,7})は(?:昨日|一昨日|前に|先週|先に|もう)?(?:直した|修正した|変えた)から大丈夫と油断してい?た', lines[0])
    remaining = re.search(r'(?:の|に)([一-龥々ァ-ヶー]{2,7})が残ってい?た', event)
    if (fixed and remaining and len(lines) == 2 and '不安' in moods and fixed[1] != remaining[1]
            and re.fullmatch('(?:あぶなかった|危なかった|ひやっとした|冷や汗かいた)[〜～…]*', lines[1])
            and re.search('気づい|気付い|見つけ', event) and not _OTHER.search(lines[0])):
        return f'{fixed[1]}は直してあっても、残っていたのは{remaining[1]}だったんですね。気づいたときの「{lines[1]}」という声が聞こえてきそうです。'
    return None


def reconsider(event, memo, draft, moods, *, reported, rejected):
    if (not _safe(event, memo) or _REPORTED.search(memo) or _UNSAFE.search(memo)
            or re.search('[「」『』?？]', memo) or re.search('訂正|撤回|言い直|架空の話', event)):
        return None
    lines = [s.strip() for s in re.split(r'[。！!…\n]+', memo) if s.strip()]
    if not lines or any(len(s) > 65 for s in lines):
        return None
    if not rejected:
        if result := _different_roles(event, lines, draft, moods):
            return result
    if not reported and not _question(event, draft):
        return None
    if rejected and not reported and any(t.question for t in _turns(event, source=True)):
        # A different question from the writer's is never eligible.
        source = {t.text for t in _turns(event, source=True) if t.question}
        echoed = [t for t in _turns(draft, source=False) if t.question]
        outside = _narration(draft)
        if (len(echoed) != 1 or echoed[0].text not in source or outside is None
                or re.search('ですか|ますか|でしょうか|ください', outside)
                or not re.match('(?:って|と)(?:確認|質問|言|聞|話|声|誘|訊)', echoed[0].after)):
            return None
    return _wish(event, lines, draft, moods, rejected)
