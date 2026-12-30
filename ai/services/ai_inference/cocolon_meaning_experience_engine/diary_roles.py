"""Compare participants in a diary with those in a candidate reply.

A quoted request has a speaker and an addressee. An actual transfer has
a source and a recipient. Their orders need not match: neither an offer
nor a request proves that something was handed over. Keep a single clear
episode local to this reading. Never reconstruct a disputed speaker.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .diary_alignment import _GENERIC, _GUARD, _parts
from .diary_attention import _bound_source, _narration
from .diary_dialogue import _REPORT, _turns
from .diary_follow import _checked
from .diary_link import _OTHER_VOICE, _REPORTED, _UNREALIZED, _safe

# The word preceding a verb alone is not a role. Require a case marker
# and both participants. Match the longest kinship / social role first.
_PERSON = (
    r'(?:息子さん|娘さん|お兄さん|お姉さん|お母さん|お父さん|おばあちゃん|おじいちゃん|'
    r'(?:(?:知らない|初めて会った|近くの|隣の|となりの|向かいの|同じ(?:班|組|クラス|学年|チーム)の|その|あの|小さい|小さな)'
    r'(?:男の子|女の子|子ども|子|人|友達|友だち|子供))|'
    r'彼女|彼氏|長男|次男|長女|次女|息子|娘|甥っ子|姪っ子|甥|姪|祖父|祖母|孫|'
    r'兄|姉|弟|妹|夫|妻|母|父|先生|先輩|後輩|友人|友達|友だち|同僚|同級生|'
    r'上司|店長|部長|課長|主任|相手|いとこ|叔母|伯母|叔父|伯父|わたし|私|僕|自分|あなた|俺|[一-龥々ァ-ヶ]{1,5}(?:さん|くん|ちゃん))')
_SUBJECT = re.compile('(' + _PERSON + ')(?:が|は)')
_PARTY = re.compile('(' + _PERSON + ')(?:に|へ|から)')
_PAIR = re.compile('(' + _PERSON + ')(?:が|は)、?(' + _PERSON + ')(に|へ|から)')
# Verb direction is relative to the grammatical subject. Give and
# receive are opposite views of the same event, as are lend and borrow.
_VERBS = (
    ('loan', True, r'貸して(?:もらっ|いただい)[たて]|借り(?:まし)?[たて]'),
    ('loan', False, r'貸してくれ[たて]|貸し(?:まし)?[たて](?!もら|いただ)'),
    ('gift', True, r'受け取っ[たて]|もらっ[たて]|貰っ[たて]|いただい[たて]'),
    ('gift', False, r'(?:手?渡し|贈っ)てくれ[たて]|手?渡し[たて]|あげ[たて]|(?<!て)くれ[たて]|贈っ[たて]'),
    ('care', True, r'預かっ[たて]'),
    ('care', False, r'預け[たて]'),
    ('lesson', True, r'教えて(?:もらっ|いただい)[たて]|教わっ[たて]'),
    ('lesson', False, r'教え[たて](?!もら|いただ)'),
)
_ACTION = re.compile('|'.join('(' + pat + ')' for _, _, pat in _VERBS))
_UNSETTLED = re.compile(
    r'たのか|たかどう|た気が|たかも|貸したい|借りたい|たことはない|たことがない|たとしたら|てほし|てみたい|たと思|と思っていた|たって|たんだって|たとか|たのかな|たかも|つもり|たかった|かもしれ|ならば|たらしい|らしい|らしく|たそう|という話|たはず|ことにした|'
    r'わけでは|のでは|んじゃ|ていない|てない|はずだ|思い込|見間違|誤解|仮に|訂正|言い直|'
    r'と聞いた|だそう|たようだ|たと言|って聞いた|かどうか|夢の中|負け惜しみ|だけの話|言わされた|無理やり')
_LATER = re.compile(r'^(?:次|今度|これから|また|来週|明日|この先|いつか|今後)')
_CLAIM = re.compile(r'引き受け|承諾した|実現した|約束した|決めた|決断した|もう決ま|快諾|応じた|実行した|できたんですね')


def _role(word):
    if word in ('私', 'わたし', '俺', '僕', 'あなた'):
        return '私'
    if word in ('息子さん', '娘さん'):
        return word[:-2]
    return word


@dataclass(frozen=True)
class Exchange:
    kind: str
    giver: str
    receiver: str
    action: str
    item: str
    speaker: str = ''

    def contradicts(self, proposal):
        if not proposal or self.kind != proposal.kind:
            return False
        # Do not merge distinct objects just because the people match.
        if self.item and proposal.item and not (
                self.item.endswith(proposal.item) or proposal.item.endswith(self.item)):
            return False
        return ((self.giver, self.receiver) == (proposal.receiver, proposal.giver)
                and self.giver != self.receiver)


def _item(words):
    match = re.search(r'([ァ-ヶー]{2,15}|[一-龥々]{1,10})を?$', words)
    return match[1] if match else ''


def exchange(text, *, source):
    """Return an oriented, completed action. Ignore verbs inside quotes."""
    outside = _narration(text)
    if not outside:
        return None
    if source and (_UNSETTLED.search(outside) or _GUARD.search(outside)
                   or re.search('夢で|たはず|勘違い|本当は|誤り|はずだった|取り消|誤報|と聞いた|間違いだった|空想|想像した|た気がする', outside)):
        return None
    actions = list(_ACTION.finditer(outside))
    if source and len(actions) != 1:
        return None
    for action in actions:
        if re.match('とは|という|ら|い[たるな]|いない|ない|ほしい|みたい|ほしかった|くれ|いたら|あるなら|そう|つもり|はず|かも|ほし|わけ|もら', outside[action.end():]):
            continue
        # A past-form prefix is not a completed act. In particular,
        # たがる, たことはない and たと勘違い must stay intact.
        after = outside[action.end():]
        if source:
            if action[0].endswith('た'):
                if not re.match(r'^(?:[。！!\n]|$)', after):
                    continue
            elif not re.match(r'^、?(?:一緒に|二人で|ふたりで|すぐに|そのまま|さっそく|早速)', after):
                continue
        prefix = outside[:action.start()]
        pairs = list(_PAIR.finditer(prefix))
        if not pairs:
            continue
        pair = pairs[-1]
        who, other, case = pair.groups()
        mid = prefix[pair.end():]
        if len(mid) > 56 or _SUBJECT.search(mid) or _PARTY.search(mid) or _ACTION.search(mid):
            continue
        if source and (len(pairs) != 1 or len(_SUBJECT.findall(outside)) != 1):
            continue
        kind, inward, _ = _VERBS[action.lastindex - 1]
        if (case == 'から' and not inward) or (case == 'へ' and inward):
            continue
        # Cross a sentence boundary only after one explicitly attributed
        # request and only to the immediately following completed act.
        speaker = ''
        if source and ' ' in mid:
            first = re.match(r'\s+(?:って|と)(?:言えた|言った|頼んだ|お願いした|聞いた|尋ねた|訊いた|声をかけた|聞けた|頼めた|お願いできた)[。、\n]', mid)
            if not first or len(_turns(text, source=True)) != 1:
                continue
            # The following sentence may switch to the other person:
            # 貸してくれた takes the lender's perspective. It cannot
            # inherit the subject of a request to borrow.
            if 'くれ' in action[0] or not inward:
                continue
            speaker = who
            mid = mid[first.end():]
        if re.search(r'[。！？?「」『』\n ]|(?:けど|のに|たあと|手伝|代わりに)', mid):
            continue
        if source and ('が' in mid or 'から' in mid or 'には' in mid or 'なら' in mid
                       or re.search('と思|とい(?:う|って)|なら|(?:ので|けれど|にも|にもかかわらず)', mid)):
            continue
        subject, partner = _role(who), _role(other)
        if subject == partner:
            continue
        giver, receiver = (partner, subject) if inward else (subject, partner)
        phrase = prefix[pair.start():] + action[0]
        return Exchange(kind, giver, receiver, phrase, _item(mid), speaker)
    return None


def _reported(event, draft):
    """A clipped request is admissible for discarding, never as proof."""
    outside = _narration(draft)
    if outside is None or re.search(r'[?？]|(?:ます|です|ました|でした|でしょう)か(?:[。\s]|$)|教えてください|聞かせてください', outside):
        return False
    questions = [t for t in _turns(event, source=True) if t.question]
    echoes = [t for t in _turns(draft, source=False) if t.question]
    if len(questions) != 1 or not 1 <= len(echoes) <= 2:
        return False
    if any(not (_REPORT.match(q.after) or re.match('(?:と|って)(?:覚えて|普通に声をかけ)', q.after)) for q in echoes):
        return False
    initial = questions[0].text
    for q in echoes:
        if q.text == initial:
            continue
        if not initial.endswith(q.text) or len(q.text) < 5 or not re.search('貸し|借り|くれ|もら|いい|渡し|頼|教え', q.text):
            return False
        if re.search('ない|だけ|以外|なら|嫌|なけれ', initial[:-len(q.text)]):
            return False
    return True


def _spoken_change(act, event, lines, moods):
    # Repeating the request would itself be a new question. Retain
    # what the writer witnessed before and after saying it instead.
    if (act.kind != 'loan' or not act.speaker or not act.item or moods != {'喜び'}
            or not 1 <= len(lines) <= 2 or act.speaker in ('私', 'わたし', '僕', '俺', '自分')):
        return None
    earlier = re.fullmatch(r'((?:この前|前回|先週|前|昨日|去年|以前|いつも|少し前|こないだ|今まで).{2,32})(?:のに|けど|けれど)', lines[0])
    turns = _turns(event, source=True)
    if not earlier or not re.search('隠れ|言えな|黙っ|話せな|頼めな|うつむ|泣い|もじもじ|できなかっ', earlier[1]):
        return None
    if not turns or not re.search('貸し|借り', turns[0].text) or not re.match('(?:と|って)(?:言え|聞け|頼め|お願いでき)', turns[0].after):
        return None
    if re.search('なかったふり|振り|今も|今は|自分でなく|代わりに|わざと', ''.join(lines)):
        return None
    speaker = act.speaker + ('さん' if act.speaker in ('息子', '娘') else '')
    if _role(act.speaker) != act.receiver:
        return None
    direction = act.item + 'を借りた'
    if len(lines) == 2:
        if not _LATER.match(lines[1]) or not re.search('いい(?:な|ね|ねえ|なあ|なぁ)?$|楽しみ(?:だ|です)?$', lines[1]):
            return None
        return (f'「{earlier[1]}」のに、今回は{speaker}が自分から声をかけて、{direction}んですね。'
                f'「{lines[1]}」というお気持ちに、Emlisも笑みがこぼれました。')
    return f'「{earlier[1]}」のに、今回は{speaker}が自分から声をかけて、{direction}んですね。その一歩をEmlisも一緒に喜びたいです。'


def _true_action(act, memo, moods):
    # Use the original complete clause rather than synthesizing a
    # reverse passive. Keep the writer's reaction outside that act.
    if (act.speaker or not act.action.endswith('た') or len(act.action) > 41
            or re.search(r'そうに|そうだった|とみられ|らしい|と感じたよう|かもしれ|たがって|という夢|って言|まさか|ふりを', memo)):
        return None
    words = memo.rstrip('。！!')
    if not 4 <= len(words) <= 55 or re.search(r'[「」『』？?\n]|らしい|だそう|と言|って言', words):
        return None
    text = f'「{act.action}」んですね。'
    if re.search('なかったわけ|なかったら|ならいい|のであれば|そうな|と言|気がしない|なかったことに|のふり|てみたい|だろう', words):
        return None
    if not re.search('私まで|僕まで|私も|自分も|私が|私は|僕は', words) and _SUBJECT.search(words):
        return None
    if moods == {'喜び'} and re.search(r'(?:うれし|嬉し|ありがた)(?:い|かった|くなった)|楽しかった|よかった|楽しみ', words):
        return text + f'「{words}」と伺って、Emlisもうれしくなりました。'
    if moods == {'不安'} and re.search('心配|気がかり|不安|かな|どうしよう', words):
        if concern := re.fullmatch('(.{3,22}く)て、(.{3,24}ないか)心配になった', words):
            return text + f'{concern[1]}ては、「{concern[2]}」と気にかかりますよね。'
        if '。' in words:
            a, b = words.split('。', 1)
            if not a.endswith('かな') or not b.endswith(('心配', '心配だ', '気がかり')):
                return None
            return text + f'「{a}」と、そのあとのことまで気にかけていらっしゃるんですね。'
        return text + f'「{words}」と、そのあとのことも気がかりですね。'
    if moods == {'平穏'} and re.search('ほっとした|助かった|安心した', words):
        if reason := re.fullmatch(r'(.{2,30}(?:心配|不安)だった)から、(助かった|ほっとした|安心した)', words):
            return text + f'「{reason[1]}」分、「{reason[2]}」というお気持ちがよく伝わってきました。'
        return text + f'「{words}」と伺って、Emlisもほっとしました。'
    return None


_PENDING = re.compile(
    r'まだ(?:返事|回答|返信|返答|決めて)|(?:返事|返信|回答|返答|結論)(?:は|を)?(?:まだ|保留|明日|後日|待|一日待)|'
    r'(?:明日|あとで|後で)(?:返事|返信|答え)|考えさせて|確認してから決め|黙っていた$')
_INTENT = re.compile(r'(?:たい|いいな|いいね|たかった)(?:な|なあ|なぁ|ね|よ|です)?$')
_ASSUMED = re.compile(r'きっと|はずです|に違い|間違いなく|乗り越え|できましたね|かないました|叶いました|実現した')


def _unanswered(event, lines, moods, draft, rejected):
    """A question and a deferred answer establish neither consent nor a transfer."""
    facts = (_narration(event) or '').rstrip('。！')
    turns = _turns(event, source=True)
    if (len(turns) != 1 or not turns[0].question or not 1 <= len(lines) <= 2
            or not _PENDING.search(facts) or _ACTION.search(facts)
            or not re.search('貸し|借り|もら|あげ|渡|くれ|教え|お願い|引き受け', turns[0].text)
            or re.search('結局|その後|そしたら|やっぱり|返事した|返した|決まった|断った|応じた|承諾', facts)
            or not (rejected or _CLAIM.search(draft) or _ACTION.search(_narration(draft) or '')
                    or _GENERIC.search(draft) or re.search(
                        '譲ってほしい|あげてほしい|貸してほしい|飾らせ|約束をし|受け取ら|承諾|あなたが|あなたの|踏み出した|もらってほしい', draft))):
        return None
    last = lines[-1]
    if (moods == {'喜び'} and re.fullmatch(
            r'.{1,30}(?:お願い|相談|質問|頼むこと|話すこと|言うこと)(?:が)?できた(?:こと|の)(?:が|は)(?:うれし|嬉し)(?:い|かった)', last)):
        return f'「{last}」んですね。返事を待つ間にも、その一歩は一緒に喜びたいです。'
    if (moods == {'不安'} and len(lines) == 1
            and (choice := re.fullmatch(r'(.{1,18}たい)(?:けど|けれど)、?(.{1,28}てから決めたい)', last))):
        return f'「{choice[1]}」というお気持ちと、「{choice[2]}」という慎重さ、どちらも大切にしたいですね。'
    if (moods == {'不安'} and len(lines) == 2 and _INTENT.search(lines[0])
            and re.fullmatch('でも.{2,32}(?:かもしれない|かも|心配だ|心配)', last)):
        return f'「{lines[0]}」。そこに「{last}」という心配もあって、すぐにはお返事しづらいですね。'
    if (moods == {'悲しみ'} and len(lines) == 1 and re.fullmatch(
            r'.{1,25}(?:たら|れば).{2,24}たかった(?:なあ?|なぁ)?', last)):
        return f'「{last}」。その先のことまで思い描いていた分、切ないですね。'
    return None


def _perspective(event, lines, moods, draft, rejected):
    if len(lines) != 2 or any(len(v) > 54 for v in lines):
        return None
    first, last = lines
    if (moods == {'喜び', '怒り'} and re.search('聞かれ|問われ|言われ', event)
            and (initial := re.fullmatch('(.{4,25}のか)と、?((?:少し|ちょっと)?(?:むっとした|イラッとした|腹が立った))', first))
            and (learned := re.fullmatch('(?:あとで|後で|後から|あとから)(.{2,26}[てで]くれた)と知って、ありがたかった', last))
            and re.search('うれしく|笑顔|喜び|一緒に喜|うれしい|嬉しく|ありがたかった', draft)):
        return (f'「{initial[1]}」と{initial[2]}んですね。'
                f'あとで「{learned[1]}」と知ったときのありがたさも、最初のお気持ちも、両方伝わってきました。')
    # Compare the complement of 思う with the actual discovery. Never
    # reverse the two, or treat the original belief as the punchline.
    surprise = re.fullmatch(r'(.{1,19})だと思ってい?たのが(.{1,19})だったのには笑った', first)
    if (surprise and '喜び' in moods and moods <= {'喜び', '不安'} and surprise[1] != surprise[2]
            and not re.search('(?:さん|彼|友達|母|父|娘|息子|同僚|先生)[がは]|嘲|悪口|ばか|バカ|怪我|けが', first)
            and surprise[1] in draft and not (surprise[1] + 'だと思って' in draft and surprise[2] + 'だった' in draft)):
        return (f'「{surprise[1]}」だと思っていたのが、実は「{surprise[2]}」だったんですね。'
                'その取り違えに気づいたときの面白さが、Emlisにも伝わってきました。')
    # Distinguish a remembered detail from an unsupported attribute,
    # and the person's aim from an accomplished outcome.
    if (moods == {'喜び'} and re.match('去年|前回|昨年|この前|以前|先月', first)
            and re.search('れず$|できず$|なかった$', first)
            and re.match('(?:今度|次|今回|今年|今月)こそ', last) and _INTENT.search(last)
            and ('覚えて' in event or '覚えて' in draft)
            and (rejected or _ASSUMED.search(draft) or _GENERIC.search(draft)
                 or ('名前' not in event + first + last and '名前' in draft))):
        return f'「{first}」。それだけに、「{last}」という願いがかなうのを、Emlisも楽しみにしています。'
    if (moods == {'不安'} and '聞かれ' in event and _INTENT.search(last)
            and (uncertain := re.fullmatch(r'(.{2,24}(?:聞こえなかった|わからなかった|分からなかった))けど、(.{3,25}よかったかな)', first))
            and _LATER.match(last) and (_ASSUMED.search(draft) or _GENERIC.search(draft)
                                        or '聞こえなかった' not in draft or '和らげ' in draft)):
        return (f'「{uncertain[1]}」。それでも「{uncertain[2]}」と気にかかっているんですね。'
                f'「{last}」というお気持ちも、Emlisは大事に受け止めました。')
    if (moods == {'怒り'} and first.endswith(('と思ってたのに', 'と思っていたのに'))
            and 'はず' in event and re.search('来ない|こない|届かない|間に合わなかった', event)
            and last.endswith(('まま', 'ままだ', 'ままです')) and not _SUBJECT.search(first)
            and re.search('届かず|台無し|待ち合わせ|裏切ら|気持ち|受け止め|叶わ|重さ|済ませた', draft)):
        return f'「{first}」。準備をして待っていた分、今も「{last}」というのは、もどかしいですね。'
    return None


def _reply_state(event, lines, moods, draft):
    """Check who made an offer and whether the writer actually answered it."""
    from .diary_offer import _INCOMING, _awaiting_reply, _prospect

    turns = _turns(event, source=True)
    if (len(turns) != 1 or not turns[0].question or not _INCOMING.match(turns[0].after)
            or not 1 <= len(lines) <= 2 or not all(3 <= len(s) <= 47 for s in lines)
            or _OTHER_VOICE.search(event)
            or _REPORTED.search(re.sub(r'^(つい|思わず|勢いで)(いいよ|いいですよ|うん)って言っちゃった', '', ''.join(lines)))
            or re.search(r'後で断|引き受け|応じた|と答え|と返し|と伝え|約束|承諾|返事した|と頼んだ|と言った', event)
            or re.search(r'[?？]|やっぱり|冗談|なんて|振りを|ことにした|と言われ', ''.join(lines))):
        return None
    if len(lines) == 1:
        if re.search(r'かどうか|引き受け|約束|返事をした|決めた|承諾|応じた|乗せてもら', draft):
            return _awaiting_reply(lines[0], moods)
        return None
    first, last = lines
    spoken = turns[0].text
    # A repeated word in the question belongs to the other speaker. A
    # possible next outing is not yet a promise to attend.
    if (re.fullmatch(r'もう「[^「」]{2,10}も」なんだ(?:ね|な)?', first)
            and _INTENT.search(last) and not re.search('[「」『』]', last)
            and re.search('約束|決ま|一緒に行けた|伝えられ|引き受け', draft)):
        word = first.split('「')[1].split('」')[0]
        if moods == {'喜び'} and spoken.startswith(word) and re.search('(?:僕|私|わたし|俺|自分|こっち)から', last):
            return f'もう「{word}」と声をかけてもらえたんですね。「{last}」という言葉からも、次を楽しみにしているお気持ちが伝わってきます。'
        return None
    if re.search('[「」『』]', first + last):
        return None
    if (moods == {'平穏'} and 'つもり' in first and _INTENT.search(last)
            and re.search('伝えられ|断れ|断った|伝えた|言えた|返事をした', draft)):
        return _prospect(first, last, moods, spoken)
    if (moods == {'悲しみ'} and re.fullmatch(r'.{1,23}たがってい?たのは.{0,15}' + _PERSON + 'の方', first)
            and re.fullmatch('(?:俺|私|僕|わたし)は.{1,23}こりごり(?:だ|です)?', last)
            and re.search('もらえた|話せた|吐き出せ|たがって|聞いて|伝え', draft)):
        return f'「{first}」だったんですね。「{last}」というご自身の思いも大事にしたいです。'
    if (moods == {'不安'} and re.search('くれない|お願い|もらえない|頼め', spoken)
            and re.fullmatch('(?:つい|思わず|勢いで)(?:いいよ|いいですよ|うん)って言っちゃった', first)
            and re.search('先に.{1,16}(?:ば|たら)よかった$', last)
            and re.search('もらう|もらえる|もらった|不注意|反省|軽率|後悔', draft)):
        return f'「{first}」あとで、「{last}」ということが気にかかっているんですね。'
    if (moods == {'不安'} and re.search('お願いでき|頼め', spoken) and first.endswith('無理')
            and (limit := re.fullmatch('(.{2,22}だけ)ならどうですか(?:って|と)(明日|今度|来週)相談しに行く', last))
            and re.search('にお願い|に頼む|前向き|決まり|頼んだ|依頼する', draft)):
        return (f'頼まれたことに「{first}」と感じていらっしゃるんですね。'
                f'「{limit[1]}」ならどうかと、{limit[2]}相談してみるおつもりなんですね。')
    if (moods == {'悲しみ'} and re.search('もらえばよかった(?:なあ?)?$', first)
            and re.search('なら.{1,24}たのに$', last) and re.search('悔や|後悔|ではな|じゃな|一瞬', draft)):
        return f'「{last}」。そう思うと、「{first}」と心に残りますよね。'
    if (moods == {'喜び'} and _INTENT.search(first) and _INTENT.search(last)
            and re.search('実現|もう決|約束|引き受け|月の記録|決定|仕上が|完成し', draft)):
        return _prospect(first, last, moods, spoken)
    return None


def _mismatch(act, draft, memo):
    if act.contradicts(exchange(draft, source=False)) or _GENERIC.search(draft):
        return True
    narration = _narration(draft) or ''
    if act.speaker and 'そう書いたあと' in draft:
        return True
    if not act.item or act.item not in draft:
        return False
    if act.speaker:
        # A date in the reflection describes the earlier state, not
        # the date of the transfer. Keep a possible reunion in the future.
        return (bool(re.match(r'(?:昨日|先週|先月|昨年|去年|以前)', memo))
                and (memo[:2] in narration.split('。')[0]
                     or '声をかけ' not in draft and '言え' not in draft and '聞け' not in draft))
    if act.receiver != '私' and act.receiver not in narration and act.giver in narration:
        # A passive without a stated recipient leaves out a known
        # participant, often making an observer sound like the recipient.
        return bool(re.search('渡され|贈られ|預けられ|貸され|もらっ|いただい|教えられ|あなたに', narration))
    if '私' not in (act.receiver, act.giver):
        return bool(re.search('助けてくれ|あなたに|あなたが|借りてくれ|貸してくれ', narration))
    return False


# Japanese often omits the writer. Do not infer a first person. Keep
# the actual case-marked clause, its tense, and the described object.
def _short_act(event, lines, moods, draft):
    facts = event.rstrip('。！!')
    if (not facts or _UNSETTLED.search(facts) or _OTHER_VOICE.search(facts)
            or re.search('[「」『』？?]|らしい|と言|って言', facts) or len(lines) > 2):
        return None
    simple = re.fullmatch(r'(' + _PERSON + r')(に|から)([^。、がには]{1,16})を(借りた|貸した|預けた|預かった|あげた|もらった|渡した|教わった|教えた)', facts)
    if simple and len(facts) <= 36:
        other, case, item, verb = simple.groups()
        if case == 'から' and verb not in ('借りた', 'もらった', '預かった', '教わった'):
            return None
        giving = verb in ('貸した', '渡した', 'あげた', '教えた', '預けた')
        opposite = {'貸した': '借り', '借りた': '貸し', 'あげた': 'もら', '渡した': '受け取',
                    'もらった': 'あげ', '教えた': '教わ', '教わった': '教え', '預けた': '預か', '預かった': '預け'}
        outside = _narration(draft) or ''
        conflict = bool(re.search(re.escape(other) + r'(?:さん)?(?:に|から).{0,18}' + re.escape(item)
                                  + r'(?:を)?' + opposite[verb], outside))
        if (giving and moods == {'喜び'} and len(lines) == 2 and lines[0].endswith(('とは', 'んだ', 'んだな', 'なあ'))
                and re.fullmatch(r'(?:しばらく|当分|もう少し).{1,22}てほしい(?:なあ?)?', lines[1])
                and (lines[1] not in draft or conflict) and not _SUBJECT.search(''.join(lines))):
            return (f'「{facts}」あとの「{lines[0]}」という驚きが伝わってきました。'
                    f'「{lines[1]}」と思うほどなんですね。')
        if conflict or _GENERIC.search(draft):
            return _true_action(Exchange('single', '', '', facts, item), '。'.join(lines), moods)
    last = lines[-1]
    if (moods == {'喜び'} and last.endswith(('想像するだけでにやける', '想像するだけでうれしい', '想像するだけで嬉しい'))
            and (sent := re.search('(' + _PERSON + 'に[^。、]{1,22}(?:渡した|あげた|贈った))$', facts))
            and not _SUBJECT.search(facts) and not _SUBJECT.search(last) and '想像' in draft):
        return f'「{sent[1]}」んですね。「{last}」。その先の光景を思い浮かべる時間まで、楽しみのひとつですね。'
    if len(lines) != 2:
        return None
    first = lines[0]
    # Carry direction in the whole event, including the third party
    # the actor visited. 取りに来る and 取ってくる are not equivalent.
    if (moods == {'悲しみ'} and re.search(_PERSON + 'が.{1,12}(?:て|で)きてくれた$', facts)
            and len(facts) <= 49 and re.search('せちゃった|させてしまった|せてしまった', first)
            and re.search('(?:今度|次)は(?:自分|私|僕|わたし|俺)が.{1,19}たい$', last)
            and re.search('に来て|に来た|にくれ|必要がなかった|罪悪感|責任感', draft)):
        return f'「{facts}」んですね。「{first}」と気にかけていることが、「{last}」という言葉にも表れていますね。'
    return None


def _request_view(event, lines, moods, draft, rejected):
    turns = _turns(event, source=True)
    if len(turns) != 1 or not 1 <= len(lines) <= 3 or max(map(len, lines)) > 52:
        return None
    turn = turns[0]
    outside = _narration(event) or ''
    if (not outside or _OTHER_VOICE.search(event) or _REPORTED.search(''.join(lines))
            or re.search('勘違い|言い間違い|空想|本当は|思い違い|後で訂正|と見せかけ|冗談|という夢|言わされ|相手の話|だそう|やっぱり|取り消', event)):
        return None
    # Quote followed by XがYに頼んだ. A future offer to do something
    # has a speaker and beneficiary, but no completed delivery.
    request = re.search(' (?:と|って)' + _PAIR.pattern + r'(?:お願いした|頼んだ|依頼した)。(.{2,28})[。！]?$',
                        outside)
    if request and turn.question and len(lines) == 2:
        speaker, helper, case, plan = request.groups()
        if case != 'に' or _role(speaker) == _role(helper) or _role(helper) == '私':
            return None
        if (_role(speaker) == '私' and moods == {'平穏'} and _LATER.match(plan)
                and (future := re.fullmatch('(.{2,23}てくれる)(?:って|そうだ|とのこと)[。！]?', plan))
                and lines[0].endswith(('よかった', 'ほっとした', '安心した'))
                and lines[1].endswith(('そう', 'そうだ', 'そうです', 'そうな気がする'))
                and re.search('確信|間違いな|喜び|もう届|届いた|受け取っ|実現|きっと|必ず|スムーズ|無事に|もらった', draft)):
            return (f'{helper}にお願いして、「{future[1]}」と聞けたんですね。'
                    f'「{lines[1]}」と見通しが立ったときの安堵が、Emlisにも伝わってきました。')
    if not re.search('と聞かれ|って聞かれ|と尋ねられ|って尋ねられ|から電話|と電話|から連絡|と言ってくれ|って言ってくれ|と声をかけられ|って。?$', outside):
        return None
    if len(lines) == 3:
        recall, wish, doubt = lines
        if ('悲しみ' in moods and moods <= {'悲しみ', '不安'} and re.search('(?:うん|いいよ|はい)(?:って|と)(?:言った|答えた|返事した)', outside)
                and re.fullmatch('(?:後から|あとから|あとで|後で|帰ってから).{1,25}(?:に気づいた|を思い出した)', recall)
                and wish.endswith(('たかった', 'たかったな', 'たかったなあ', 'たかったのに'))
                and re.fullmatch('まだ.{1,17}かなあ?', doubt)):
            return (f'「{recall}」んですね。'
                    f'「{wish}」という心残りがあって、「{doubt}」と今も気になりますよね。')
        return None
    if len(lines) != 2:
        return None
    first, last = lines
    call = re.search('(?:と|って)(' + _PERSON + ')から(?:電話|連絡)', outside)
    if call and '電話' in outside and not _SUBJECT.search(first + last):
        caller = call[1]
        if moods == {'怒り'} and (rejected or re.search('怒り|台無し|強く|中断|起きた', draft)):
            cut = re.fullmatch(r'せっかく(.{1,19}(?:た|だ)(?:ところ|とこ|ばかり))だったのに', last)
            if cut and re.fullmatch('それで(?:起き|目が覚め|起こされ)たんだ(?:よ|ってば|けど|よね)?', first):
                return f'{caller}からの電話で「{first}」ということだったんですね。せっかく「{cut[1]}」で起こされるのは、腹が立ちますよね。'
        if (moods <= {'平穏', '喜び'} and '平穏' in moods and 'いつぶり' in first and '声' in last
                and last.endswith(('ほっとした', '安心した')) and caller not in draft):
            return f'{caller}からの電話に「{first}」と感じたんですね。「{last}」という言葉から、安堵が伝わってきました。'
    if (turn.question and _LATER.match(turn.text) and '不安' in moods
            and re.search('(?:いいよ|うん|はい)(?:と|って)(?:答えた|言った|返事した)', outside)
            and re.search('前に.{0,8}(?:返事|答え|引き受け)', first)
            and re.search('確か|たしか|かも|気がする|だったっけ', last)
            and re.search('記憶|怒り|決断|あった|責任感|現実|準備不足|確定', draft)):
        return (f'引き受けてから「{last}」と気になったんですね。'
                f'そう思うと、「{first}」とご自身に言いたくもなりますよね。')
    if (moods == {'喜び', '不安'} and turn.question and 'いつ' in turn.text and '一緒' not in turn.text
            and re.fullmatch('一緒に.{1,24}(?:たら|れば)いいなあ?', first)
            and re.fullmatch('誘うのは.{0,12}(?:照れる|恥ずかしい|緊張する)', last)):
        return f'「{first}」と思っていても、いざ声をかけるとなると、「{last}」というお気持ちもあるんですね。'
    if ('悲しみ' in moods and moods <= {'悲しみ', '不安'} and '答えた' in outside
            and re.search('でいいのに|で足りるのに', first) and re.search('つい|思わず|口が勝手に', first)
            and re.search('帰って|あとで|帰宅|後から|あとから', last) and last.endswith(('寂しくなった', '悲しくなった'))):
        return f'「{first}」んですね。その場で答えたあと、「{last}」という言葉が、Emlisには切なく響きました。'
    return None


def _declined_offer(event, lines, moods, draft, rejected):
    """Receive explicit gratitude for being approached despite declining.

    In this branch the provider's entire interpretation is discarded,
    including any speculation about why the two people are speaking again.
    Require both the refusal and the writer's explicit appraisal. Never
    turn the offer into an acceptance or assume reconciliation.
    """
    if (moods != {'喜び'} or len(lines) != 2 or _REPORTED.search(''.join(lines))
            or not re.search(r'(?:断った|遠慮した)[。！]?$', event)
            or lines[1] not in ('それがありがたかった', 'それが嬉しかった', 'それがうれしかった')):
        return None
    turns = _turns(event, source=True)
    if (len(turns) != 1 or not turns[0].question
            or not re.search('(?:貸そう|貸しましょう|あげよう|手伝おう|しよう|送ろう|届けよう|持とう|しましょう)か$', turns[0].text)
            or not re.search('(?:言って|声をかけて|聞いて|申し出て|誘って)くれた', turns[0].after)):
        return None
    contrast = re.fullmatch('(.{2,22}た)のに、(.{3,30}(?:声をかけ|話しかけ)てくれた)', lines[0])
    if not contrast:
        return None
    if rejected:
        # An exact, attributed quotation and a single speculative clause
        # are grounds to rebuild from the diary alone, never to pass or
        # shorten a model question. Reject unquoted or additional prompts.
        echoes = [x for x in _turns(draft, source=False) if x.question]
        outside = _narration(draft) or ''
        if (len(echoes) != 1 or echoes[0].text != turns[0].text
                or not re.match('(?:と|って)(?:普通に|いつも通りに)?(?:声をかけ|話しかけ|言っ|聞い)', echoes[0].after)
                or re.search(r'[?？]|(?:ます|です|ました|でした|ません)か(?:[。\s]|$)|教えて|聞かせて|ください', outside)
                or outside.count('でしょうか') > 1):
            return None
    feeling = 'ありがたかった' if 'ありがた' in lines[1] else 'うれしかった'
    return (f'「{contrast[1]}」のに、「{contrast[2]}」。'
            f'お断りはしても、声をかけてもらえたことが{feeling}んですね。')


def _plain_turn(event, lines, moods, draft):
    """Resolve a single exchange even when the diary has no quotation marks.

    誰に聞かれた and 誰に聞いた have opposite subjects. てくれる is a
    proposed service when followed by a deferred decision, not a request
    made of its recipient. Avoid resolving a dropped subject over a switch
    of speakers, multiple answers, a correction or a change of subject.
    """
    if (not 1 <= len(lines) <= 2 or any(len(line) > 55 for line in lines)
            or re.search('[「」『』？?]|と言われ|らしい|と聞いた|伝聞|勘違い|夢だった|頼まれたふり|実は違|訂正した|代わりに答え', event)
            or re.search('誰かの話|気のせい|やっぱり|実は違|冗談|と言われ|わざと|だそう|だったら', ''.join(lines))):
        return None

    reply = re.fullmatch(
        r'([^。]{0,39}?)(' + _PERSON + r')(?:に|から)、?([^。]{0,23}?)(?:聞かれた|訊かれた|尋ねられた)[。、]'
        r'(?:私は|僕は|私が|僕が)?([^。、「」]{1,19}?)(?:って|と)(?:答えた|返した|返事した)[。！!]?', event)
    if reply and _role(reply[2]) != '私' and not _SUBJECT.search(''.join(reply.groups())):
        other, answer = reply[2], reply[4]
        # Look for the answer attached to the wrong actor, not just for
        # both words in the same text. No claim of an identical reply.
        if (not _SUBJECT.search(answer) and not _PARTY.search(answer)
                and not re.search('言わされ|本当は|誰|だったか|答え|友達|友人|同僚', answer)
                and not re.search('が|は、|言って|って言|に聞かれ|にも', reply[1] + reply[3])):
            text = re.escape(answer) + r'[」』]?(?:と|って)(?:答えた|返した|返事した)'
            wrong = re.search(text + re.escape(other), draft) or re.search(
                re.escape(other) + r'(?:さん)?(?:が|は)[「『]?' + text, draft)
            if (wrong and moods == {'喜び'} and len(lines) == 2
                    and re.search('(?:自分|私|僕|俺|こっち)も.{0,12}(?:聞こう|尋ねよう|訊こう|聞きたかった)', lines[0])
                    and re.search('面白かった|楽しかった|笑った|うれしかった', lines[1])):
                return (f'{other}に聞かれて「{answer}」と答えたけれど、ご自身も聞きたかったんですね。'
                        f'「{lines[1]}」と伺って、Emlisも笑みがこぼれました。')

    offer = re.fullmatch('(' + _PERSON + r')が(私|僕|俺|わたし)に、?([^。]{2,33}[てで]くれる)'
                         r'(?:って|と)(?:言って|申し出て|声をかけて)くれた。[。 ]*(?:返事|返答|回答|決断)は(?:まだ|保留|明日)[。！!]?', event)
    if (offer and _role(offer[1]) != '私' and '不安' in moods and len(lines) == 1
            and not _SUBJECT.search(offer[3]) and not re.search('断っ|お願いした|頼んだ|引き受け|頼まれ', offer[3])):
        contrast = re.fullmatch('(.{1,15}(?:助かる|嬉しい|うれしい)|助かる|うれしい|嬉しい)(?:けど|けれど)、?(.{2,35}頼み(?:づらい|にくい))', lines[0])
        reversed_actor = re.search(re.escape(offer[1]) + r'(?:さん)?(?:から|に).{0,33}(?:頼まれ|お願いされ|依頼され)', draft)
        if contrast and (reversed_actor or _CLAIM.search(draft) or _GENERIC.search(draft)):
            return (f'{offer[1]}から「{offer[3]}」という申し出があったんですね。'
                    f'「{contrast[1]}」けれど、「{contrast[2]}」という迷いもあるんですね。')

    return None


def _teaching_concern(event, memo, draft, moods):
    # Only an error in an instruction the writer gave to another person.
    # A standalone correction, a retraction or an EIUS entry is out of scope.
    if (moods != {'不安'} or not re.search('れないかもしれないという不安|れないことが心配', draft)
            or not re.search('(?:私|僕|わたし|俺)が' + _PERSON + 'に教えた', event)
            or not re.search('逆だった|間違っていた|違っていた|誤っていた', event)
            or _OTHER_VOICE.search(event)):
        return None
    concern = re.fullmatch(r'([^。]{2,35}教わった(?:通り|とおり)に[^。]{2,24}れたりしないかな)。'
                           r'(早く|すぐ|今すぐ)(?:訂正|修正|連絡)したい[。！!]?', memo)
    # In a closed statement Xが私に教えてくれた describes past
    # feedback. A standalone 教えて is still a request, never evidence.
    past = re.sub('(' + _PERSON + r'が(?:私|僕|わたし|俺)に)教えてくれた(?=[。！!]|$)',
                  r'\1伝えてくれた', event)
    if (not concern or not _safe(past, concern[1]) or _GUARD.search(event + memo)
            or _OTHER_VOICE.search(concern[1]) or _REPORTED.search(concern[1])):
        return None
    return (f'「{concern[1]}」と気にかかっているんですね。'
            f'ご自身が教えたことだからこそ、{concern[2]}伝え直したいお気持ちもよくわかります。')


def _name(person):
    return person + 'さん' if person in ('息子', '娘') else person


def _confirmed_loan(event):
    """Bind the speaker of one request to the explicitly completed loan.

    聞かれた reverses the speaker, and an offer need not be a request
    to borrow. Neither is interchangeable with 聞いた. In the second
    clause, require the same parties even when one of them is elided.
    """
    turns = _turns(event, source=True)
    if (len(turns) != 1 or not turns[0].question
            or not re.search('貸して|借りて|借りられ|借りたい|貸し(?:てもら|てくれ)', turns[0].text)
            or re.search('代わり|又貸し|代役|嫌|以外|だったら|じゃなく|らしい|誰が|どっち', turns[0].text)
            or not _narration(event)):
        return None
    outside = _narration(event)
    # Here と聞いた directly follows the single attributed question.
    # Other reports, including indirect speech, stay out of scope.
    voice = re.sub(r' (?:と|って)聞いた(?=[。、])', ' ', outside)
    if _UNSETTLED.search(voice) or _OTHER_VOICE.search(voice):
        return None
    match = re.fullmatch(
        r'([^ 。！？]{0,28}?)' + _PAIR.pattern +
        r' (?:と|って)(?:聞い|訊い|尋ね|声をかけ|頼ん|お願いし|言っ|聞け|言え|頼め)(?:た|て|だ|で)[。、]?'
        r'([^ 。！？]{2,56})[。！!]?', outside)
    if not match:
        return None
    start, who, whom, particle, after = match.groups()
    if (particle != 'に' or _SUBJECT.search(start) or _PARTY.search(start) or _role(who) == _role(whom)
            or _role(who) in ('私', '自分') or _role(whom) in ('私', '自分')):
        return None
    if other := exchange(after, source=True):
        if other.kind != 'loan' or (other.receiver, other.giver) != (_role(who), _role(whom)):
            return None
        return other
    if re.search(r'[^。]*[はが]', re.sub('^' + re.escape(who) + '[はが]', '', after)):
        return None
    # Only accept a repeated counterparty or the original questioner.
    # Never resolve a new name or third-party pronoun to the asker.
    m = re.fullmatch('(?:' + re.escape(who) + '[がは])?(?:' + re.escape(whom)
                     + '(?:から|に))?([^、。]{1,19}?)を(?:借りた|貸してもらった|借りて(?:出かけた|帰った|使った))', after)
    if (not m or _SUBJECT.search(m[1]) or _PARTY.search(m[1])
            or re.search('他の人|ほかの人|別の|代わり|[がはにへ]|から|けど|のに', m[1])):
        return None
    return Exchange('loan', _role(whom), _role(who), after, m[1], who)


def _loan_response(event, lines, moods, draft, rejected):
    if len(lines) != 1 or len(lines[0]) > 47 or len(moods) != 1:
        return None
    loan = _confirmed_loan(event)
    if not loan or not loan.item or re.search('他の|別の|代わり|という|ふり|噂', event):
        return None
    if not (rejected or _GENERIC.search(draft) or loan.contradicts(exchange(draft, source=False))
            or loan.receiver not in draft or loan.giver not in draft
            or re.search('貸そう|貸し出そう|借りようとした|貸すことに|貸してしまった|記録されています|知らせを聞い|申し出た|貸してあげ|貸すと', draft)):
        return None
    words = lines[0]
    if re.search('そうな|見えた|ようだった|ふり|気がしない|かのよう|みたい|かわいそう|だろう|と聞いた|べき|のはず|そうだ', words):
        return None
    who, whom = _name(loan.receiver), _name(loan.giver)
    phrase = f'{who}が{whom}から{loan.item}を借りたんですね。'
    if moods == {'喜び'}:
        if (focus := re.fullmatch(re.escape(loan.receiver) + 'が(.{2,33})(?:のが|ことが)(?:うれし|嬉し)かった', words)):
            return phrase + f'「{focus[1]}」ことがうれしかったと伺って、Emlisも一緒に喜びたいです。'
        if words.endswith(('嬉しかった', 'うれしかった', '嬉しくなった', 'うれしくなった')) and not _SUBJECT.search(words):
            return phrase + f'「{words}」と伺って、Emlisも笑みがこぼれました。'
    if moods == {'平穏'} and not re.search('(?:さん|娘|子供|母|父|兄|姉|弟|妹|友達)もほっと', words) and (relief := re.fullmatch('(.{3,32}[てで])、?(?:私も|僕も)?(?:ほっとした|安心した)', words)):
        return phrase + f'「{relief[1]}」、ほっとひと息つけたことが伝わってきました。'
    if moods == {'不安'} and words.endswith(('心配になった', '心配だった', '心配')):
        if doubt := re.fullmatch('(.{2,20})から、(.{2,23}か)心配(?:になった|だった)?', words):
            return phrase + f'「{doubt[1]}」だけに、「{doubt[2]}」と気にかかりますよね。'
        if cause := re.fullmatch('(.{3,28}く)て、(?:見ていて|そばで見ていて)心配(?:になった|だった)?', words):
            return phrase + f'{cause[1]}て、見守っている間も気がかりですね。'
    return None


def receive(request, draft, *, rejected=False):
    if not isinstance(draft, str) or not draft or len(draft) > 700:
        return None
    bound = _bound_source(request)
    if not bound:
        return None
    current = bound[1]
    event, memo = current.get('memo_action') or '', current.get('memo') or ''
    if not rejected and len(event) <= 490 and len(memo) <= 130 and _narration(draft) is not None:
        if repair := _teaching_concern(event, memo, draft, set(current['emotions'])):
            return _checked(repair, current)
    # Check a highlighted time expression as text. A literal reference
    # to distinguishing objects is not an injury report.
    plain = re.sub(r'^もう「([^「」]{2,10}も)」(?=なんだ(?:ね|な)?。)', r'もう\1', memo)
    plain = plain.replace('見分けがついたのに', '区別がついたのに')
    if (not event or not memo or len(event) > 490 or len(memo) > 130 or not _safe(event, plain)
            or _OTHER_VOICE.search(memo) or _GUARD.search(event + memo)
            or _narration(draft) is None):
        return None
    moods = set(current['emotions'])
    lines = [part.text for part in _parts('memo', memo)]
    if response := _declined_offer(event, lines, moods, draft, rejected):
        return _checked(response, current)
    if rejected and not _reported(event, draft):
        return None
    if not rejected and (reply := _reply_state(event, lines, moods, draft)):
        return _checked(reply, current)
    # A desire to enjoy the next occasion is not enjoyment of this one.
    if (not lines or _REPORTED.search(memo) or _UNREALIZED.search(re.sub('楽しみたい[な。！!]*$', '', memo))
            or re.search(r'[「」『』？?]|誰かに言わ|と言われ|だろう|かのよう|思わされた', memo)):
        return None
    if not rejected and (response := _plain_turn(event, lines, moods, draft)):
        return _checked(response, current)
    if '？' in event or '?' in event:
        if paired := _loan_response(event, lines, moods, draft, rejected):
            return _checked(paired, current)
    act = exchange(event, source=True)
    if act and (rejected or _mismatch(act, draft, memo)):
        result = _spoken_change(act, event, lines, moods) or _true_action(act, memo, moods)
        if result:
            return _checked(result, current)
    read = _unanswered(event, lines, moods, draft, rejected) or _perspective(event, lines, moods, draft, rejected)
    if not read:
        read = _request_view(event, lines, moods, draft, rejected) or _short_act(event, lines, moods, draft)
    return _checked(read, current)
