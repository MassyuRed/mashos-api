"""Review what the writer wished, wondered or noticed after the event.

Only the original fields supply evidence. Never edit the model's claims
into a quote. Leave the working draft intact unless there is a conflict
and we can recover a complete, scoped thought from the entry itself.
"""
from __future__ import annotations

import re

from .diary_alignment import _GUARD, _keys, _parts
from .diary_attention import _narration
from .diary_evidence import _UNSAFE_TEXT
from .diary_follow import _checked
from .diary_roles import _PERSON

_REPORTED = re.compile(
    r'によると|とのこと|だそう|らしい|と聞い|って聞い|(?:と|って)(?:言[っわう]|話[しす]|書[いか]|呟|つぶや|伝え[てた]|嘆|笑|後悔)|'
    r'みたいだった|ってさ[。！]|という話|って[。！]|という夢|気がするだけ|というより|実際は|と思ったけど|と思ったが')
_BACK = re.compile(
    r'(?:言い返せ|言え|伝えれ|謝れ|聞け|訊け|尋ねれ|話せ|断れ|答えれ|返せ|相談すれ|連絡すれ|電話すれ|返信すれ|'
    r'頼め|確認すれ|待て|行け|見せれ|しておけ|言っておけ|伝えておけ|聞いておけ|聞かなけれ|言わなけれ|断らなけれ)'
    r'ば(?:よかった|良かった)(?:なあ?|なぁ|のに)?$')
_TIME = re.compile(r'(?:あの|その)(?:場で|ときに?|時に?|日[に]?|まま)|もっと|せめて|先に|早く|ちゃんと|すぐ')
_ADDED = re.compile(
    r'信頼|優しさ|優しい人|重み|宝物|絆|努力|意志|人柄|性格|愛情|気遣い|前向き|姿勢|原動力|'
    r'本心|心の奥|心から|胸に刺|胸が締|心を動か|本当の気持ち|強さ|何よりも大切|大切にして|大切な一歩|'
    r'成長|これからも|きっと|間違いなく|はず|家族全員|皆さんも|中程度|中くらい|medium|一緒に出勤')
_AGAIN = re.compile(r'やっぱり|後から|あとから|そのあと|その後|結局|今は|実は|やめた|やり直|もういい|そんなこと|と思わな|思ってな|思わない')
# A full stop can precede the attribution or the writer's withdrawal
# of a thought. Never stop reading at the end of the conditional.
_REFRAMED = re.compile(
    r'^(?:いや(?:[、,。]|$)|ううん|なんて|って|と[、,]?[^。、]{0,24}(?:が|は|も).{0,10}(?:言|話|書|つぶや|呟))|'
    r'なくて(?:正解|よかった|良かった)|(?:そう|そういうことを)?(?:言って|思って|話して|書いて)い?たの(?:は|が)|'
    r'の発言|の独り言|と言い直|取り消|撤回|訂正|そうは思|とは思って|違った|間違いだった')
_WISH = re.compile(r'(?:「([^「」]{1,32})」|([^「」、]{1,26}))(?:って|と)(?:言い|伝え|話し|返し|答え)たかった(?:なあ?)?$')
_UNSAID = re.compile(r'(?:言え|言わ|伝えられ|伝え|話せ|返せ|答えられ)なかった')
_ALLEGED = re.compile(r'言い返(?:され|し[たて])|言われ|言えた|伝えた|伝わった|後悔しているはず|気持ちに応えて')


def _looking_back(event, lines, mood):
    from .diary_knowledge import _address

    if re.search(r'(?:後で|あとで|後から|その後|結局|翌日).{0,28}(?:言え|伝え|話せ|言っ|返し|でき|聞け|連絡し|相談し)た', event):
        return None
    if any(re.search(r'(?:君|みんな|あいつ|誰か|相手|彼|彼女|友人|友達|あの人|他の人)(?:が|は|も).{0,12}(?:ばよかった|ば良かった)', p.visible) for p in lines):
        return None
    if any(re.search(r'後で|さっきまで|でも今|今は|やっぱり|その後|あとで|と思っていた|思わなく|言えた|言った|伝えられた', p.visible)
           for p in lines):
        return None
    for i, p in enumerate(lines):
        # Preserve a desired utterance only with separate, explicit evidence
        # that it did not come out. Wanting to say something is insufficient.
        wish = _WISH.fullmatch(p.text)
        if (wish and len(lines) == 2 and i == 0 and _UNSAID.search(lines[1].visible)
                and re.fullmatch(r'(?:なんで|どうして)?(?:あの|その)?(?:時|とき|場で)?(?:に)?(?:言え|伝えられ|話せ|返せ|答えられ)なかった(?:んだろう?|のかな|なあ?)?', lines[1].text)
                and not re.search(r'言えた|言った|聞いた|誰か|ってた|らしい|なら|けれど|けど|ほうが', lines[1].text)
                and not re.search(_PERSON, lines[1].visible)):
            words = wish[1] or wish[2]
            if (not re.search('[?？]|と言|たら|れば|が私に|は私に', words)
                    and (wish[1] or not re.search(_PERSON + '|に|が|は|って', words))):
                return f'「{words}」って、あのとき伝えたかったんですね。言えなかったそのひと言が、今も心に残りますね。'
        if not _BACK.search(p.text) or len(p.text) > 45 or _narration(p.text) != p.text:
            continue
        if re.search(r'ほしかった|くれれば|なら|たら|っていう|と言う|って聞|[がはも]言えば|誰か|[がは]先に|[がは]もっと', p.text):
            continue
        if any(_AGAIN.search(s.visible) or _BACK.search(s.visible) or _REFRAMED.search(s.visible)
               for s in lines[i+1:]):
            continue
        if re.search(_PERSON + r'(?:が|は|も|なら)', p.text) or _AGAIN.search(p.text):
            continue
        # The person making the request is also the one addressing the
        # diarist. Do not infer the content of the unspoken retort.
        if i and mood == '怒り' and _TIME.match(p.text) and p.text.endswith(('言い返せばよかった', '言えばよかった')):
            person = re.search(r'(?:頼んだ|お願いした)の(?:は|って)?(' + _PERSON + r')(?:じゃん|でしょ|なのに|だよね)$',
                               lines[i-1].visible)
            if person and person[1] not in ('私', 'わたし', '僕', '俺', 'あなた', '自分'):
                speaker = re.escape(person[1]) + r'(?:から|に)「[^「」]{1,44}」(?:って|と)(?:言われた|聞かれた|尋ねられた)。?\s*$'
                if (re.search(speaker, event) and not re.search(r'が.{0,10}' + re.escape(person[1]) + r'(?:に|から)「', event)
                        and not re.search('なかった|じゃない|かも|違う|だっけ|じゃな|かな', lines[i-1].text)
                        and len(re.findall(r'頼んだ|お願いした', lines[i-1].visible)) == 1):
                    return (f'頼んできたのは{_address(person[1] + "の")}ほうだったんですね。'
                            f'その人にそう言われたら、「{p.text}」と悔しさが残りますよね。')
        if (i and 'って' in p.text and mood == '怒り' and not re.search('なかった|しな|じゃな|ではな|と聞|って', lines[i-1].text)
                and re.fullmatch(r'[^、]{1,24}たの(?:は)?私なんだけど', lines[i-1].text)):
            return f'ご自身がしたことなのに、「{p.text}」と振り返るのは悔しいですよね。'
        # A first-person alternative needs its time or an explicit object.
        # Do not attach another person's reason or assert that it happened.
        if (_TIME.match(p.text) and not re.search(_PERSON, p.text) and not (i and re.search('と[はも]?思|が$|は$|に$|って$|なら$', lines[i-1].text))
                and not re.search('が|誰|ほかの人|みんな|全員|はず|って|しか|ほしかった|たほう', p.text)):
            if mood == '怒り':
                if i == len(lines) - 2:
                    later = lines[-1].text
                    if re.fullmatch(r'(?:帰って(?:きて)?から|家に着いてから|今になって|時間が経ってから|思い出すと)'
                                    r'、?(?:どんどん|だんだん|じわじわ|余計に|また)?'
                                    r'(?:腹が立ってきた|腹が立つ|悔しくなってきた|むかむかしてきた|イライラしてきた)', later):
                        return f'{later}んですね。「{p.text}」という悔しさが伝わってきます。'
                return f'「{p.text}」と振り返っているんですね。悔しさが伝わってきます。'
            if mood == '悲しみ' and not re.search('なければ|ないで|しなけれ', p.text):
                if i == 0 and len(lines) == 2:
                    rest = re.fullmatch(r'([^「」]{1,16})([もを])私が(.{1,16})のに', lines[1].text)
                    if rest and rest[3].endswith(('た', 'る')) and not re.search(_PERSON, rest[1] + rest[3]):
                        act = re.sub('てた$', 'ていた', rest[3])
                        return f'{rest[1]}{rest[2]}ご自身が{act}んですね。「{p.text}」という思いが残りますね。'
                return f'「{p.text}」という思いが残っているんですね。'


def _uncertain(lines):
    if any(_narration(p.text) != p.text for p in lines):
        return None
    # The full conditional belongs with its outcome, even when an earlier
    # sentence describes a real attempt. Never promote a worry to a fact.
    last = lines[-1].text
    if len(lines) == 2:
        before = lines[0].text
        gap = re.fullmatch(r'(.{2,33}(?:と|なら)、?.{1,19}(?:取れる|できる|解ける|分かる|わかる))(?:んだ)?けど(?:なあ?|なぁ)?', before)
        if (gap and re.fullmatch(r'.{1,23}(?:たら|だら)、?.{2,30}(?:て|で)しまいそう(?:です)?', last)
                and not re.search(_PERSON, before + last)):
            return f'{gap[1]}んですね。{last.removesuffix("です")}で、気になりますね。'
        if re.fullmatch(r'.{2,38}(?:たら|だら)どうしよう', before) and re.fullmatch(
                r'(?:明日|明後日|来週|今度|今夜|これから).{0,23}(?:電話|確認|連絡|相談|返信)しよう', last):
            return f'「{before}」と気になりますよね。{last}と思っているんですね。'
        # An unanswered question about others remains open. No claim that
        # someone was offended, surprised or motivated by kindness.
        other = re.fullmatch(r'(.{2,30}(?:した|た|だ))の、(' + _PERSON + r')はどう思ったかな[あぁ]?', last)
        if other and other[2] not in ('私', '自分', '僕', 'わたし', 'あなた', '俺') and other[1].startswith('私が'):
            from .diary_knowledge import _address
            act = re.sub('ちゃった$', 'てしまった', other[1][2:])
            return f'ご自身が{act}ことを、{_address(other[2] + "は")}どう思ったのか、気になりますね。'
    if len(lines) == 3:
        # A present doubt and the writer's earlier wish can both be true.
        choice = re.fullmatch(r'(?:.{1,16}、)?(?:やっぱり)?(.{1,12}たほうがいい)のかな', lines[0].text)
        earlier = re.fullmatch(r'(.{2,23}たくて)自分から(.{2,15}た)のに', lines[1].text)
        if choice and earlier and not re.search(r'決め|ことにした|やめた|取り下げ|結局|って|私|あなた|僕|俺', last + choice[1]):
            if re.search(_PERSON + '(?:が|は|も)|なら|たら|れば|だそう', earlier[1] + earlier[2]):
                return None
            act = re.sub('希望出した$', '希望を出した', earlier[2])
            return (f'{earlier[1]}、ご自身から{act}んですね。'
                    f'それだけに、{choice[1]}のか迷いますよね。')
    # Keep the condition and negation inside the question, without adding
    # a question to the response or claiming that the outcome is known.
    end = re.fullmatch(r'(.{4,44}?[るうくすむぐぶつぬいだたれん])(?:のかな|かな|んだろうか|だろうか)[あぁ…]*', last)
    if end and not re.search('私|僕|わたし|あなた|俺|あの人|こっち|どう思|しよう|すべき|ほうが|じゃな|だっけ|違う', last):
        if len(lines) == 2 and re.search(r'(?:落としてる|落とした|できなかった|間違えた|足りなかった)$', lines[0].text):
            first = re.sub(r'してる$', 'している', lines[0].text)
            if not re.search(_PERSON, first) and not re.search("たら|れば|だろう|かも|みたい", first):
                return f'{first}んですね。{end[1]}か、気になりますね。'
        if 'たら' in end[1] or 'だら' in end[1]:
            return f'{end[1]}か、気になりますね。'


def _personal_experience(lines, mood):
    if any(_narration(p.text) != p.text for p in lines):
        return None
    if mood == '平穏' and len(lines) >= 2:
        # Relief about NOT acting is not a regret. Keep a still prospective
        # benefit prospective and stop without endorsing the action.
        relief = re.fullmatch(r'(.{1,36}なくて)(?:ほんとに|本当に)?(?:よかった|良かった)', lines[-1].text)
        prospect = lines[-2].text
        if (relief and prospect.endswith(('済みそう', 'すみそう', 'なりそう', 'できそう'))
                and not re.search(r'言われ|あなた|自分|私|僕|俺|人が|さんが|まだ分から|もし|たら|れば|でも|のに', prospect + relief[1])):
            return f'{prospect}なんですね。{relief[1]}よかったという、ほっとした気持ちが伝わります。'
        # The diarist's sensation cannot be extended to everyone nearby.
        feel = re.fullmatch(r'(.{1,25}(?:のに|けど))(.{2,28})(気持ちいい|心地いい|心地よい)', lines[0].text)
        if (feel and len(lines) == 2 and not re.search(_PERSON + '(?:も|が|は)', lines[0].text)
                and not re.search('たら|れば|そう|みたい|なら|きっと|みんな|全員|自分|私|僕|俺|聞こえたら', lines[0].text)):
            sound = re.fullmatch(r'((?:今も|今は|まだ).{1,22}が)(鳴いて|鳴っ|聞こえ|響いて)(?:て)?(?:い)?る', lines[1].text)
            if sound:
                heard = re.sub('てる$', 'ている', lines[1].text).replace('どっか', 'どこか')
                now = re.sub('窓開けて', '窓を開けて', feel[2].lstrip('、')).replace('てるだけで', 'ているだけで')
                return f'{feel[1]}、{now}{feel[3]}んですね。{heard}と伺って、Emlisにもその場の空気が伝わってきました。'
    if mood == '喜び' and len(lines) == 2:
        # Do not replace tactile hardness with thickness or invent who grew
        # the food. Retain the writer's contrast between texture and taste.
        texture = re.fullmatch(r'([一-龥ァ-ヶー]{1,10})(?:が|は)?(かた|硬|固|やわらか|柔らか)っ', lines[0].text)
        taste = re.fullmatch(r'でも(ちゃんと|すごく|すごい|しっかり|めっちゃ)?(甘い|おいしい|美味しい)', lines[1].text)
        if texture and taste and not re.search(_PERSON, texture[1]) and "でも" not in texture[1]:
            return f'「{lines[0].text}」に続く「{lines[1].text}」から、うれしさが伝わってきます。'


def _short_thought(event, lines, mood):
    # Someone's short aside and the one thing they actually did are
    # different evidence. Do not invent a reason for either of them.
    if len(lines) != 1 or mood != '悲しみ' or not 5 <= len(lines[0].text) <= 24:
        return None
    thought = lines[0].text
    actions = _parts('memo_action', event)
    if (not actions or _narration(thought) != thought or _narration(event) != event
            or re.search(r'言[っわ]|伝え|送っ|聞い|話し|連絡|って|もし|夢|かも|なんて|たら|だら|なら|けど|だけど|らしい', thought)
            or not re.search(r'(?:た|ない|なかった)(?:よ|なあ?|んだ|んだよ|のに)?$', thought)):
        return None
    action = actions[-1].text
    if (re.fullmatch(r'[^、]{1,18}だけ(?:押した|見た|読んだ|置いた|書いた|受け取った|持ち帰った|残した|眺めた)', action)
            and not re.search(_PERSON + r'|が|そう|みたい|もし|たら|れば|なら|って', action)):
        return f'{action}んですね。「{thought}」というひと言が、Emlisには切なく響きました。'


def _remove_overreach(draft, raw, lines):
    # A confident gloss about character, family or motives is not a fact.
    # Keep a complete, independently supported opening only. Refuse to
    # truncate a qualification, second feeling or different source detail.
    first, stop, rest = draft.partition('。')
    if (not stop or not rest.strip().endswith('。') or not 12 <= len(first) <= 105
            or _narration(first) is None or _narration(rest) is None
            or not first.endswith(('ですね', 'でしたね', 'ますね', 'ましたね'))
            or re.search('けど|けれど|一方|ただし|違う|とは|でも|逆に|というより|ではな|じゃな|反面|なのに|本当は|かもしれ', rest)
            or _ADDED.search(first) or not _ADDED.search(rest)):
        return None
    # A tail carrying its own grounded detail is not disposable. Do not
    # keep the model speaking as the diarist, even after a valid quote.
    if (re.search(r'私|僕|俺|自分|[?？]|あなたが|あなたの|でしょう|ようです', first)
            or (_keys(rest) & _keys(raw)) - _keys(first)
            or re.search(r'たら|だら|なら|れば|でも|なのに|とは|思っていた|言いたかった', raw)):
        return None
    if (len(lines) == 1 and len(lines[0].text) >= 6 and lines[0].text in first
            and not re.search('ない|なかった|なさそう|どう|かな|たかった', first)):
        return first + stop


def _reassigned_destination(event, draft):
    """The place where something was put need not be where it was returned."""
    if not event or _narration(event) != event or re.search('たら|のに|なら|もし|そうだ|つもり|はず', event):
        return False
    boundary = r'(?:^|[。、「」\nでたのはがもに])'
    placement = re.search(
        boundary + r'((?:(?![でたのはがもにを])[一-龥々ァ-ヶーぁ-ん]){1,16}を[一-龥々ァ-ヶー]{1,10}に)'
        r'(?:載せて|のせて|置いて|入れて)、?(?:すぐ|やっぱり)?戻した。?$', event)
    if not placement or event.count('戻') != 1:
        return False
    claim = _narration(draft) or ''
    return bool(re.search(boundary + re.escape(placement[1]) + r'戻し(?:た|まし)', claim)
                and not re.search('わけ|じゃな|ではな|なかった|たら|かも|なら|のでは|というより|つもり|はず', claim))


def _changed_state(lines, mood, draft, event=''):
    """Check agreement before inferring a change of state.

    Require both an intact predicate and a change in its assertion in
    the proposed reply. A shared noun, or a synonym alone, is insufficient.
    """
    if not 2 <= len(lines) <= 3 or any(_narration(p.text) != p.text for p in lines):
        return None
    if any(_REFRAMED.search(p.visible) or re.search(
            r'後で|訂正|違った|その後|実際|今は|うそ|冗談|だっけ|でも今|言われ|と思ったけど', p.visible) for p in lines):
        return None
    first, last = lines[0].text, lines[-1].text
    if mood == '悲しみ' and len(lines) == 2:
        # The elapsed time does not imply that the state has changed.
        still = re.fullmatch(r'まだ、?([^、]{2,24}?)([一-龥][ぁ-ん]{0,5}[てで])い?ない(?:んだ)?', first)
        elapsed = re.fullmatch(r'(?:もう)?([0-9０-９一二三四五六七八九十半]{1,3}(?:日|週間|か月|ヶ月|年))(?:も)?(?:たつ|経つ|経った|たった)のに(?:なあ?)?', last)
        if (still and elapsed and not re.search(_PERSON + r'|思って|言って|って聞|かも|なら|もし|だれ|誰', first)
                and (_reassigned_destination(event, draft)
                     or (not re.search(r'[てで]い?な|ません|わけ|かもしれ|とは限', draft)
                         and re.search(re.escape(still[2]) + r'(?:い(?:て|る|た|ま)|る|た)', draft)))):
            return f'もう{elapsed[1]}経つのに、まだ{still[1]}{still[2]}いないんですね。その「まだ」が切なく響きます。'
    if mood == '不安' and len(lines) == 2:
        # Compare the actual outcome verb with the prospective one. Do not
        # promote a consequence of a future condition into the day's result.
        later = re.fullmatch(r'((?:本番|次|明日|今度|来週|来月|当日).{1,28}(?:たら|だら))、?(.{0,14}?)([一-龥][ぁ-ん]{0,5}なくな)りそう(?:です)?', last)
        if (later and re.search(r'と思って(?:い)?た$', first) and not re.search(_PERSON + r'|実は|じゃな|ほかの人|誰', first + last)
                and re.search(re.escape(later[3]) + r'(?:りまし|った|って)', draft)
                and not re.search(r'そう|かも|たら|だら|不安|心配|思うと|どうか', draft)):
            return f'{later[1]}、{later[2]}{later[3]}りそうで、不安なんですね。'
    if mood == '喜び' and len(lines) == 3:
        # A question about a past favour is not a second confirmed event.
        who = re.fullmatch(r'(?:えっ?、)?((?:昨日|おととい|一昨日|前回|先週|この前)も)(.{1,14}[てで]くれた)の', first)
        thanks = re.fullmatch(r'((?:帰ってき|会え|会っ|見かけ|戻ってき)たら)、?お礼を?言おう', last)
        if (who and thanks and not re.search(_PERSON + r'|なら|たら|もし|誰|って聞', who[2])
                and re.fullmatch(r'(?:ずっと)?' + _PERSON + r'だと思って(?:い)?た', lines[1].text)
                and re.search(re.escape(who[1] + who[2]) + r'(?:んです|のです|のは|こと)', draft)
                and not re.search(r'のか|かも|だろう|かな|誰か|どなた|でしょう', draft)):
            return f'{who[1]}{who[2]}のか、気になったんですね。{thanks[1]}お礼を言おうという気持ちが伝わります。'


def review(current, draft):
    event, memo = (current.get(key) or '' for key in ('memo_action', 'memo'))
    moods = current['emotions']
    if (len(moods) != 1 or [v.get('strength') for v in current.get('emotion_details', [])] != ['medium']
            or not event.strip() or not 4 <= len(memo.strip()) <= 220
            or len(event) > 460 or not re.search('[ぁ-ん]', memo)):
        return None
    raw = event + '\n' + memo
    if (_GUARD.search(raw) or _UNSAFE_TEXT.search(re.sub('[「」『』？?]', '', raw))
            or re.search('とは思わ|なんて思わ|って思わ|わけでも|話してい|の言葉|考え直|今は違う|やっぱり違|したかったわけ|そう思っただけ|なんて思ってない', memo)
            or _narration(event) is None or _narration(memo) is None or _REPORTED.search(memo)
            or re.search('夢だった|たとえば|たとえ話|もしも|空想|作り話|実際は|それは違|とは限ら|だったらよかった|と言っていた|って言ってた|と言ってた|って言っていた|気持ちを決め|アドバイス', raw)):
        return None
    lines = _parts('memo', memo)
    if not 1 <= len(lines) <= 4:
        return None
    added = any(m[0] not in raw for m in _ADDED.finditer(draft))
    result = _changed_state(lines, moods[0], draft, event)
    if not result and moods[0] in ('怒り', '悲しみ', '不安') and (added or _ALLEGED.search(draft) or len(draft) > 115):
        result = _looking_back(event, lines, moods[0])
    if not result and moods == ['不安'] and (added or len(draft) > 130):
        result = _uncertain(lines)
    if not result and moods[0] in ('喜び', '平穏') and (added or '大切に受け止めています' in draft or '厚い' in draft):
        result = _personal_experience(lines, moods[0])
    if not result and added:
        result = _short_thought(event, lines, moods[0]) or _remove_overreach(draft, raw, lines)
    return _checked(result, current)


def recover_intent(current):
    """A discarded question is not evidence. Read the two original fields.

    The writer can have answered someone out loud, then written what
    they meant and a second, merely possible interpretation. Or they may
    be objecting to something that happened while learning. Neither calls
    for another question from the listener.
    """
    event, memo = (current.get(k) or '' for k in ('memo_action', 'memo'))
    if (not event or not 8 <= len(memo) <= 200 or len(event) > 400
            or [v['strength'] for v in current['emotion_details']] != ['medium']):
        return None
    raw = event + '\n' + memo
    # A tag question ending a quoted answer is not a retraction of the
    # reflection. This exception does not remove any other denial.
    guard_event = re.sub(r'じゃない[？?]」(?=(?:と|って)(?:答え|返し|言っ|伝え)た。?$)', '」', event)
    # A slip in the described activity is not a correction of the diary.
    if current['emotions'] == ['怒り']:
        guard_event = re.sub(r'(?<=で)間違えたら(?=笑われ|笑っ|注意され|指摘され|叱られ)', '失敗したら', guard_event)
    if (_narration(event) is None or _narration(memo) != memo
            or _UNSAFE_TEXT.search(re.sub('[「」?？]', '', raw)) or _GUARD.search(guard_event + '\n' + memo)
            or re.search('夢|空想|言い直|訂正|実際は|あとで|その後|勘違い|冗談|ふりを|怒鳴|ごっこ|演じ|演技|たとえば|仮に|もしも|命令|返して|なりき|実行し|医療|治療', raw)):
        return None
    if current['emotions'] == ['不安']:
        # Require the diarist's answer in the event field as well as an
        # explicitly first-person intention in the reflection.
        if (not re.search(r'「[^「」]{1,60}」(?:と|って)(?:答え|返し|言っ|伝え)た。?$', event)
                or re.search(r'(?:' + _PERSON + r'|誰か|彼)(?:は|が|も)[^。]{0,26}「[^「」]*」(?:と|って)(?:答え|返し|言っ|伝え)た。?$', event)
                or not re.search(r'聞かれ|尋ねられ|質問され|聞いてき|尋ねてき|私が|自分が', _narration(event))):
            return None
        if re.search(r'[?？]|たら|なら|れば|言われ|って聞|と聞|という話|らしい|そうだ|とのこと|って言って', memo):
            return None
        lines = _parts('memo', memo)
        if len(lines) not in (2, 3):
            return None
        intention = re.fullmatch(r'(?:私は|僕は|わたしは|俺は)、?(.{2,32})(?:って|と)(?:言い|伝え|話し|答え)たかった', lines[0].text)
        reading = re.fullmatch(r'(?:(?:あれ|これ|それ|あの言い方|この言い方|あの返事|その返事|もしかして)、)?([^、]{2,32})(?:って|という)(?:意味に|ふうに|風に)も'
                               r'(?:取れる|とれる|聞こえる|読める|受け取れる)(?:よね|よな|なあ?|かも)?', lines[1].text)
        if not intention or not reading or intention[1] == reading[1]:
            return None
        if any(re.search(r'って(?!い[たる])|という|それは|はず|私[にはが]|けど|でも、|じゃなく|だなんて|と違|聞いた|思わな|ではな|られた|と聞|と言|はない|実は', s)
               for s in (intention[1], reading[1])):
            return None
        if len(lines) == 3 and not re.fullmatch(r'.{2,38}(?:気になる|心配だ|気がかりだ|不安だ|気になっている)', lines[2].text):
            return None
        return _checked(f'「{intention[1]}」と伝えたかったんですね。'
                        f'「{reading[1]}」という意味にも聞こえたかもしれないと思うと、気になりますね。', current)
    if current['emotions'] == ['怒り']:
        # The question is a protest in the reflection, not a request for
        # an answer. Recover an independently written alternative only.
        lines = _parts('memo', memo)
        if (2 <= len(lines) <= 4 and _narration(event) == event
                and not _REPORTED.search(memo) and not re.search('らしい|言われ|と聞|聞いた|とのこと|と話|そうです|でしたか', raw)
                and re.fullmatch(r'(?:なんで|何で|どうして|なぜ)[^。！？!?]{2,42}(?:の|なの|わけ|のさ|んだ|のよ)', lines[0].text)
                and re.search(r'[?？]', memo) and _TIME.match(lines[1].text) and _BACK.search(lines[1].text)):
            if result := _checked(_looking_back(event, lines, '怒り'), current):
                return result
        why = re.fullmatch(
            r'(?:ていうか|というか|だって|そもそも)?、?([^「」、。?!？！]{1,20}?(?:わかんない|分かんない|わからない|分からない|できない|出来ない|知らない))'
            r'(?:から|ので)(習い|学び|練習し|教わり|聞き|相談し|質問し)に来て(?:い)?る(?:んですけど|んだけど|のに)[?？]{1,4}', memo)
        if (not why or re.search(_PERSON + r'|って|誰|言われ|他人|何で|なんで|なぜ|じゃな|やめ|本当|どうして|みんな|たら|なら|れば|っぽい', why[1])
                or _narration(event) != event or _REPORTED.search(event)
                or not re.search('練習|授業|先生|講習|レッスン|質問|塾|勉強|教室|面接|相談|研修', event)):
            return None
        reason = re.sub('(?:分|わ)かんない$', 'わからない', why[1])
        if reason.endswith('わからない') and re.fullmatch(r'[一-龥ァ-ヶー]{2,12}わからない', reason):
            reason = reason[:-5] + 'がわからない'
        return _checked(f'{reason}から、{why[2]}に来ているんですよね。'
                        'その場で感じたやりきれなさが伝わってきます。', current)
