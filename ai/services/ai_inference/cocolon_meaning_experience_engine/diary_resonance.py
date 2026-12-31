"""Read past a bare quotation in an approved, first-turn diary response.

Only the outer shape of the old response is relevant. Recover both ends of
a relation from the bound diary itself. A quoted utterance can be heard or
answered, but does not establish that the speaker actually did anything.
"""
from __future__ import annotations

import re

from .diary_alignment import _GUARD, _REPORTED_QUESTION, _SPEECH
from .diary_attention import _narration, bound_exchange
from .diary_evidence import _UNSAFE_TEXT
from .diary_follow import _checked


def _bare(draft, memo, lines):
    # Match complete approved fallbacks only. Do not throw away another
    # observation, a qualification, or a follow-up after a quoted passage.
    if draft == f'「{memo.removesuffix("。")}」と書いてくださったのですね。Emlisはその言葉を大切に受け止めています。':
        return True
    if draft in (f'「{lines[-1]}」。最後のこのひと言が、Emlisの心に残りました。',
                 f'「{lines[-1]}」。その機会があるといいですね。',
                 f'「{lines[-1]}」。そんな時間が持てたらいいですね。'):
        return True
    return any(draft == f'「{line}」。そのとき、そうかもしれないと感じていらっしゃったんですね。'
               for line in lines)


def _shared(turns, lines):
    # The same completed verb alone does not imply reciprocity. Require the
    # writer's first person, timing, and explicit appraisal of the overlap.
    pair = re.fullmatch(
        r'(?:私|わたし|僕|ぼく|俺|おれ|あたし)も(やっと|ようやく|ついに)?'
        r'([^、。！？]{1,22})を(覚えた|見つけた|買った|読んだ|作った|手に入れた|見た)'
        r'(?:ところ|ばかり)(?:だった)?から、?(?:なんか|なんだか)?'
        r'(おあいこ|お揃い|おそろい|お互い様|お互いさま)で(?:嬉し|うれし)かった', lines[-1])
    if pair and sum(1 for t in turns if re.fullmatch(
            pair[3] + r'(?:[！!。]?|。(?:じゃあ|では)?また(?:明日|今度|来週|ね)?)', t)) == 1:
        return (f'ご自身も「{pair[2]}」を{pair[1] or ""}{pair[3]}ところに、あの「{pair[3]}」だったんですね。'
                f'「{pair[4]}」って、Emlisまでちょっとうれしくなります。')

    # An affirmative reply, then a direct "me too" to the *same* topic.
    # Keep the initial difficulty and the writer's own sense of belonging.
    if len(lines) < 2 or len(turns) < 3 or turns[-2] not in ('うん', 'はい', 'そう'):
        return None
    quiet = re.search(r'(?:^|、)([^、。！？]{2,22}こと)を誰にも(?:言えずにいた|言えなかった)$', lines[-2])
    topic = re.fullmatch(r'(?:まだ|もう)?([一-龥][ぁ-ん]{2,10})[?？]', turns[-3])
    if (quiet and topic and quiet[1].endswith(topic[1] + 'こと')
            and re.fullmatch(r'(?:私|わたし|僕|ぼく|俺|おれ|あたし)も[!！]?', turns[-1])
            and re.fullmatch(r'(?:あんなに|こんなに)?(?:元気よく|すんなり|あっさり)?仲間に入れてもらえるなんて(?:ね)?', lines[-1])):
        return (f'「{quiet[1]}」を誰にも言えずにいたところに、あの「{turns[-1]}」だったんですね。'
                'Emlisにも、仲間に誘ってくれるような声に聞こえます。')


def _witness(turns, lines):
    # A report of something done independently, an earlier occasion added
    # by a speaker, and a qualified hope to see it for oneself. No milestone
    # or promise: preserve both the report and the limit on the wish.
    if len(lines) < 3 or not lines[-2].endswith(('知らなかった', '知らずにいた')):
        return None
    also = re.fullmatch(r'(昨日|きのう|前|この前|先週|さっき)も(?:だよ)?[！!]?', turns[-1])
    heard = re.search(r'(?:^|。)((?:あ、|そう、)?(?:今日|きょう|今朝)は?自分で[^。？?]{1,10}'
                      r'(?:たんです|たんだ|ました|た)(?:よ)?[！!]?)$', turns[-2])
    hope = re.fullmatch(r'([^、]{1,10})は(?:まあ)?(?:無理でも|難しくても)、'
                        r'([^、]{1,15}は)(ちょっと|少し)?見てみたい', lines[-1])
    if (also and heard and hope and also[1] + 'も' in lines[-3]
            and not re.search('ない|なかっ|なく|なさ|できず|けど|でも', heard[1])):
        return (f'「{heard[1]}」に「{turns[-1]}」まで続くと、ご自身の目で見てみたくなりますね。'
                f'{hope[1]}は難しくても、{hope[2]}{hope[3] or ""}見られるといいですね。')


def _contrast(event, lines, moods, turns):
    if moods == {'平穏'} and len(lines) >= 3:
        # Different activities in the shared scene, explicitly recalled
        # by the diarist. Do not infer what it meant to the other person.
        scene = re.search(r'(?:^|[、。])((?:向こう|相手|彼|彼女)は([^、。「」を]{1,12})を[^、。「」]{1,8}[てで]'
                          r'(?:私|僕|俺|わたし|ぼく)は([^、。「」を]{1,14})を[^、。「」]{1,8}[ただ])。?$', event)
        memory = re.fullmatch(r'(一緒に(?:住んで|暮らして|過ごして)い?た(?:頃|ころ))'
                              r'(?:こんなん|こんな感じ|こう)(?:やった|だった)(?:なあ?|ね)?', lines[-3])
        if (scene and scene[2] != scene[3] and memory and not re.search('ない|なかっ|なく|ずに', scene[1])
                and re.search(r'(?:苦手で?|気まずくて|しんどくて|つらくて)$', lines[-2])
                and re.fullmatch(r'今日は.{0,20}(?:楽やった|楽だった|気楽だった|楽に過ごせた)', lines[-1])):
            return (f'「{scene[1]}」。それぞれ別のことをしている時間が、「{memory[1]}」と重なったんですね。'
                    f'「{lines[-1]}」と伺って、Emlisもほっとしました。')
    if moods <= {'喜び', '平穏'} and '喜び' in moods:
        if shared := _shared(turns, lines) or _witness(turns, lines):
            return shared
        # The writer makes scarcity a reason for affection, then endorses
        # a particular choice. Don't guess how the two were used together.
        if len(lines) >= 2:
            rare = re.fullmatch(r'([^、]{1,18}しかない)と思うと(?:なおさら|余計に|いっそう)'
                                r'(かわいい|可愛い|愛おしい|いとおしい)', lines[-2])
            choice = re.fullmatch(r'(?:[^、]{1,12}、)?([^、]{1,15}で正解(?:でした|だった))', lines[-1])
            if rare and choice:
                feeling = 'かわいさ' if rare[2] in ('かわいい', '可愛い') else '愛おしさ'
                return (f'「{rare[1]}」の「しか」が、ここでは{feeling}を増すんですね。'
                        f'Emlisには、最後の「{choice[1]}」までうれしそうに聞こえました。')
    if moods == {'不安'} and len(turns) == 3 and 2 <= len(lines) <= 3:
        # A prior concern explains a startle. Quote the reply without
        # endorsing the explanation, judging the risk or advising action.
        worry = re.fullmatch(r'([^、]{2,24})(?:って|と)思ってい?たから図星(?:を)?つかれたかと', lines[1])
        if (worry and re.fullmatch(r'(?:びびった|びっくりした|どきっとした)[ー〜！!]*', lines[0])
                and all(t.endswith(('？', '?')) for t in turns[:2])
                and re.search(r'」(?:と|って)(?:聞かれた|尋ねられた)。', event)
                and re.search(r'」(?:と|って)(?:聞き返したら|尋ね返したら)「', event)
                and re.fullmatch(r'(?:いや、)?(?:皆さん|みなさん|全員)に(?:伺って|聞いて)い?るんです(?:よ)?', turns[-1])):
            return (f'「{worry[1]}」と思っていたところに、あの質問だったんですね。'
                    f'「{turns[-1]}」というお返事の前に、思わずドキッとしますね。')


def _exchange(request, draft: str) -> str | None:
    if not isinstance(draft, str) or not draft.startswith('「') or len(draft) > 300:
        return None
    current = bound_exchange(request)
    if not current:
        return None
    event, memo = current['memo_action'], current['memo']
    if not 10 <= len(memo) <= 210 or len(event) > 440 or _narration(event) is None:
        return None
    lines = [s.strip() for s in re.split(r'[。\n]', memo) if s.strip()]
    if not 1 <= len(lines) <= 6 or not _bare(draft, memo, lines):
        return None
    turns = re.findall(r'「([^「」\n]{1,65})」', event)
    text = event + '\n' + memo
    if (not 2 <= len(turns) <= 6 or len(turns) != event.count('「') or len(turns) != event.count('」')
            or _UNSAFE_TEXT.search(_REPORTED_QUESTION.sub(r'\1', event).replace('「', '').replace('」', '') + '\n' + memo)
            or _GUARD.search(text) or _SPEECH.search(memo)
            or re.search('そうだ(?:った)?と|と聞いた|って聞いた話|とのこと|うわさ|噂|という話|の話では|'
                         'と聞かされ|によれば|との話|人づて|らしい|だそう|と伝え聞|言ってな|言っていな|'
                         '怖|つらい|しんどい|悲しい|実は違|錯覚|空想|妄想|演技|想像|夢だった|やっぱりやめ|やめた|'
                         '嘲|不満|通院|怪我|診察|仕返し|亡|命日|薬|治療|病院|言わされ|なりすま|無断|痛い|指図|教えて', text)):
        return None
    # A passing startle would understate ongoing, stronger anxiety.
    if any(e['type'] == '不安' and e['strength'] != 'weak' for e in current['emotion_details']):
        return None
    return _checked(_contrast(event, lines, set(current['emotions']), turns), current)


def _claimed_answer(turns, event, memo, draft):
    # Check a complete past predicate, not its topic. A question like
    # "Did you do it yourself?" is not affirmative evidence of agency.
    outside = _narration(event)
    claim = _narration(draft)
    if not claim or outside is None:
        return False
    for turn in turns:
        if not turn.question:
            continue
        proposition = re.fullmatch(r'(?:.*[、。])?((?:自分で|ひとりで|一人で|ふたりで|二人で|一緒に|みんなで).{1,16}[ただ])(?:の|んですか|のですか)?', turn.text)
        if proposition and proposition[1] not in outside + '\n' + memo:
            if re.search(re.escape(proposition[1]) + '(?:こと|んですね|のですね|とき|時|のを|姿|から|ので)', claim):
                return True
    return False


def _listening(current, draft):
    from .diary_dialogue import _guarded, _listen, _read_memo, _relation, _turns
    from .diary_alignment import _parts

    event, memo = current.get('memo_action') or '', current.get('memo') or ''
    if not 8 <= len(memo) <= 210 or len(event) > 440:
        return None
    moods = set(current['emotions'])
    thanks = draft == '今のお気持ちを聞かせてくださって、ありがとうございます。'
    # A familiar parting that did not come out is not spoken dialogue.
    # Keep both the quoted words and their unrealised status.
    if thanks and moods == {'悲しみ'} and not _UNSAFE_TEXT.search(event):
        pause = re.fullmatch(r'(?:いつもなら|普段なら)「([^「」!！?？。]{2,18})」(?:って|と)言って.{0,12}ところで'
                             r'(?:言葉が詰まった|言葉が出なかった)。([^。「」]{5,26}(?:られそうにない|られなかった))。?', memo)
        if pause and not _guarded(event, memo.replace('「', '').replace('」', '')):
            return f'いつもの「{pause[1]}」が出てこなかったんですね。「{pause[2]}」と続くのが、Emlisには切なく響きました。'
    if _guarded(event, memo):
        return None
    turns = _turns(event, source=True) if event else []
    if event and not turns and (_UNSAFE_TEXT.search(event) or _narration(event) != event):
        return None
    lines = [part.text for part in _parts('memo', memo)]
    if not 1 <= len(lines) <= 6 or any(len(line) > 78 for line in lines):
        return None
    # An intensity label is not the writer's own wording. Nor does an
    # omitted reason authorise the model to rank what mattered most.
    label = re.search('(?:中程度|弱め|中くらい|強め|弱い強度|強い強度)の(?:怒り|喜び|悲しみ|不安|平穏)', draft)
    ranked = (re.search(r'(?:一番|いちばん|最大|最も)の?(?:喜び|楽しみ|悲しみ|幸せ|不安|理由)', draft)
              and not re.search('一番|いちばん|最も|最大|何より', memo + event))
    if not (thanks or _bare(draft, memo, lines) or _claimed_answer(turns, event, memo, draft) or label or ranked):
        return None
    result = _relation(lines, moods, event) or _read_memo(lines, moods, memo, declined=False)
    if result or not any(t.question for t in turns):
        return result
    # When the prior response is merely a receipt, keep one complete
    # thought. Require a marked contrast or emphasis in the reflection.
    if (thanks or _bare(draft, memo, lines)) and re.search(
            r'けど、|のに、|以前|いつも|たびに|何度も|せっかく|やっと|初めて|ようやく|ふだん|普段|何回も|たった|今でも|今日は|一番|いちばん', memo):
        return _listen(lines, moods)
    return None


_STRENGTH = re.compile(
    r'(?<![a-zA-Z])(?:[「『"“]?(weak|medium|strong)(?:（(?:弱め|中程度|強め)）)?[」』"”]?'
    r'|中程度|中くらい|弱い強度|強い強度)の(?P<mood>怒り|喜び|悲しみ|不安|平穏)', re.I)


def _remembered_words(current, draft):
    # A past remark remembered by someone else matters in its own right.
    # Do not turn the person's reaction into a theory about the relationship.
    if current['emotions'] != ['喜び'] or (not _STRENGTH.search(draft) and '覚えて' in draft and '証' not in draft):
        return None
    memo, event = current.get('memo') or '', current.get('memo_action') or ''
    if (len(memo + event) > 400 or _GUARD.search(memo + event) or _UNSAFE_TEXT.search(memo)
            or _UNSAFE_TEXT.search(event.replace('「', '').replace('」', '')) or _narration(event) is None):
        return None
    past = re.search(
        r'(?:前に|こないだ|この前|以前)私が(?:[^。、]{1,18}(?:とき|時)に)?'
        r'(おいしい|美味しい|楽しい|好き|いいな|きれい|可愛い|欲しい|ほしい)って言って(?:い)?たからって。'
        r'(?:そんなの|そんなこと|それを|あのことを)?覚えて(?:い)?てくれた(?:んだ|んだな|んだね)?[。！!]*$', memo)
    if not past or re.search('覚えていな|覚えてな|喜べない|冗談|なんて言ってな', memo + event):
        return None
    return _checked(f'前に「{past[1]}」って言ったこと、ちゃんと覚えていてくれたんですね。'
                    'Emlisまでうれしくなりました。', current)


def _without_strength(current, draft):
    """Keep personal language. A metadata label isn't a second observation."""
    match = _STRENGTH.search(draft)
    if not match or current['emotions'] != [match['mood']]:
        return None
    event, memo = current.get('memo_action') or '', current.get('memo') or ''
    source = event + '\n' + memo
    if (_STRENGTH.search(source) or re.search(r'weak|medium|strong|中程度|中くらい|強度', source, re.I)
            or _GUARD.search(source) or _UNSAFE_TEXT.search(source)):
        return None
    # A complete first sentence may already address the author's thought.
    # Don't keep the model's later attempt to derive a scale from the event.
    start, stop, _ = draft.partition('。')
    first = memo.split('。', 1)[0].strip()
    if (stop and len(start) < match.start() and len(first) >= 6 and first.replace('ていた', 'てた') in start.replace('ていた', 'てた')
            and not re.search(r'(?:^|[。\n])でも|なのに|けれど|一方|わけ|反面|だけど|はず|きっと|たぶん', source + start)
            and not re.search(r'じゃな|ではな|というより|のでは|わけ|否定', draft)
            and start.endswith(('ですね', 'でしたね', 'ますね', 'ましたね'))):
        if kept := _checked(start + stop, current):
            return kept
    # Never remove a negation or a sentence around the label. Only remove
    # the attached modifier, then require the usual complete reply checks.
    if not re.search(r'じゃな|ではな|というより|のでは|わけ|否定|選ん|強度', draft):
        return _checked(_STRENGTH.sub(r'\g<mood>', draft), current)


# A medium selection does not justify adding either extreme. Restrict
# edits to one directly stated feeling, never a quote or a reported mood.
_DEGREE = re.compile(r'とても|すごく|かなり|すごい|ちょっと|少し|すこし|ほんの|わずか|いっぱい|'
                     r'すぎ|過ぎ|ものすご|めっちゃ|めちゃ|本当に|ほんと|すごかっ|強い|強く|弱い|弱く|'
                     r'最高|最低|最悪|こんなに|こんなにも|あんなに|あれほど|超|[！!]|たまら|しかたな|仕方な|しょうがな|ほど|くらい|ぐらい|だいぶ|心から|たいへん|大変')
_SCALED_MOOD = re.compile(
    r'(?:^|[。、\n]|ことが|のが)(?P<degree>とても|すごく|かなり|少し|ちょっと)'
    r'(?P<mood>嬉し|うれし|悲し|かなし|不安|心配|穏やか)'
    r'(?:かった|い|な|だった)?(?:んですね|のですね|気持ち(?:が|も)伝わってき(?:ます|ました)|'
    r'気持ちがある(?:ことが伝わってきます|のですね|んですね))[。！!]$')
_FEELINGS = {'嬉し': '喜び', 'うれし': '喜び', '悲し': '悲しみ', 'かなし': '悲しみ',
             '不安': '不安', '心配': '不安', '穏やか': '平穏'}


def _unstated_degree(current, draft):
    scaled = _SCALED_MOOD.search(draft)
    if not scaled:
        return
    mood = _FEELINGS[scaled['mood']]
    if (current.get('emotions') != [mood]
            or current.get('emotion_details') != [dict(type=mood, strength='medium')]):
        return
    raw = (current.get('memo_action') or '') + '\n' + current['memo']
    both = raw + '\n' + draft
    if (len(raw) > 250 or _DEGREE.search(raw) or len(_DEGREE.findall(draft)) != 1
            or _UNSAFE_TEXT.search(both) or _SPEECH.search(both) or _GUARD.search(both)
            or re.search(r'ようだ|ように|みたい|じゃな|ではな|けれど|けど|のに|それでも|'
                         r'なら|たら|だら|れば|かも|らしく|そうです|つもり|ふり|しかない|'
                         r'と感じたのは|(?:私|僕|彼|彼女|相手|家族|みんな|さん|ちゃん|くん)[はがも]', both)):
        return
    from .diary_roles import _SUBJECT
    if _SUBJECT.search(both):
        return
    return _checked(draft[:scaled.start('degree')] + draft[scaled.end('degree'):], current)


# A person saw Y, which they say looks like X. Restore that whole noun
# phrase only when the draft reports seeing the very same X as a fact.
_RESEMBLANCE = re.compile(
    r'(?:^|[、のにでがはを])(?P<phrase>(?P<label>[一-龠々]{2,8})らしき[一-龠々]{1,6})'
    r'(?:に気[づ付]いた|に気が[つ付]いた|を見つけた|を見た|を目にした)[。.]?$')


def _apparent_object(current, draft):
    event = current.get('memo_action') or ''
    if 'らしき' not in event:
        return
    from .diary_roles import _SUBJECT
    match = _RESEMBLANCE.search(event)
    raw = event + '\n' + current['memo']
    both = raw + '\n' + draft
    if (not match or len(raw) > 250 or raw.count('らしき') != 1
            or raw.count(match['label']) != 1 or draft.count(match['label']) != 1
            or _UNSAFE_TEXT.search(both) or _SPEECH.search(both) or _GUARD.search(both)
            or _SUBJECT.search(event) or _SUBJECT.search(draft)
            or re.search(r"[‘’'〈〉《》]|と言|って[言聞]|とは|違|実は|確か|確認|間違|判明|実際|正体|結局|"
                         r"だった|分か|わかっ|断[るっり]|否定|なかった|ではな|じゃな|でなく|じゃなく|勘違|取り違", both)
            or re.search(r'らし|っぽ|みたい|よう[なにだで]|かも|かどうか|似て|に見え|思[えっう]|ない|ません|わけ|はず', draft)):
        return
    found = re.search(r'(?:^|[、のにでがは])(' + match['label'] + r')を(?:見つけ|目にし|見[てたる])', draft)
    if found:
        return _checked(draft[:found.start(1)] + match['phrase'] + draft[found.end(1):], current)


# A potential verb can be just one kana away from a passive. Only
# intervene when the entire source is an unqualified first-turn action.
_ACTION_FORMS = {
    '断れた': ('断る', '断られ'), '頼めた': ('頼む', '頼まれ'),
    '誘えた': ('誘う', '誘われ'), '呼べた': ('呼ぶ', '呼ばれ'),
    '言えた': ('言う', '言われ'), '聞けた': ('聞く', '聞かれ'),
}


def _who_acted(current, draft):
    if current.get('memo_action'):
        return
    match = re.fullmatch(r'((?:今日|今回|昨日|今朝)(?:は|も)?、?)?'
                         r'(断れた|頼めた|誘えた|呼べた|言えた|聞けた)[。！!]?', current['memo'].strip())
    if not match:
        return
    active, passive = _ACTION_FORMS[match[2]]
    # A quote, a correction, or a separately qualified clause isn't a
    # declaration that the user was on the receiving end.
    if not re.match(r'(?:(?:今日|今回|昨日|今朝)(?:は|も)?、?)?'
                    + passive + r'(?:た(?:ん|の)ですね|ましたね)[。！!]', draft):
        return
    when = (match[1] or '').rstrip('、')
    return _checked(f'{when}ご自身で{active}ことができたんですね。', current)


def _unsettled_past(current, draft):
    """Keep a thought's date attached to the thought, not to its object."""
    from .diary_accounts import _PAST_DENIAL, recollection, tentative_thought

    memo = (current.get('memo') or '').strip()
    if not recollection(current):
        return
    if _PAST_DENIAL.fullmatch(memo):
        # Keep a complete contrast in the writer's own terms. Reject
        # appended generic advice or commentary, never the qualification.
        past, _, now = memo.partition('。')
        first, stop, extra = draft.partition('。')
        topic = re.split('わけじゃ|わけでは', past)[0]
        when = re.match(r'[^、 ]*?(?:初めて|はじめて|やっと|ようやく)', now)
        if (stop and extra.strip() and when and first.startswith(topic)
                and when[0] in first and re.search('わけ(?:じゃ|では)ない', first)
                and not re.search('とは限ら|でもな|とは言え|かもしれないけど|分からない', extra)
                and all(word in first for word in re.findall(r'[一-龥々ァ-ヶー]+|かも', now))
                and re.match(r'(?:そんな|その|この)変化', extra.strip())
                and re.search('ですね$|ましたね$', first)):
            return _checked(first + stop, current)
        return
    parts = tentative_thought(memo)
    if not parts:
        return
    # The diarist wondered this on a given day; it does not follow that
    # the sound, place or action they mention occurred on that same day.
    if parts.start('day') == 0:
        from .diary_knowledge import _RELATIVE

        # Expand common contractions without changing a past verb like 捨てた.
        claim = re.sub(r'(って|して|いて|んで)た$', r'\1いた', parts['claim'])
        # A relative in "waiting for my sister's reply" is not the speaker.
        person, link, detail = claim.partition('の')
        if link and person in _RELATIVE:
            claim = _RELATIVE[person] + link + detail
        claim = re.sub(r'([るうくすつむぐぶぬ]と)(?=(?:以前|昔|前々|ずっと前|前)から)', r'\1、', claim)
        when = parts['day'] + (parts['later'] or '') + (parts['how'] or '')
        thought = f"{claim}{parts['hedge']}、と{when}思った"
        if parts['open']:
            thought += 'けれど、' + parts['open'].replace('自分でも', 'ご自身でも')
        return _checked(thought + 'んですね。', current)
    claim = re.sub(r'([てで])た$', r'\1いた', parts['claim'])
    thought = f"{parts['day']}{parts['how'] or ''}思われたんですね。"
    if '確信' in memo or '確か' in memo:
        return _checked(f'{claim}のかな、と{thought}', current)
    return _checked(f'{claim}のかもしれないと、{thought}', current)


def hearing_two_people(current):
    """The speaker of a quote need not be the person mentioned last.

    'X の話' may be about X or from X. Keep that ambiguity, and do not
    resolve 自分 to the diarist when the subject of the verb has changed.
    """
    from .diary_knowledge import _RELATIVE

    memo = (current.get('memo') or '').strip()
    action = current.get('memo_action') or ''
    if (current.get('emotions') != ['喜び'] or not 18 <= len(memo) <= 230
            or len(action) > 200 or _UNSAFE_TEXT.search(action)
            or re.search('取り違|誤解|作り話|嘘|うそ|間違|夢だった|言い間違', memo + action)):
        return
    parts = re.fullmatch(
        r'(?:「(?P<q>[^「」『』。！？!?]{2,90})。?」|『(?P<q2>[^「」『』。！？!?]{2,90})。?』)'
        r'(?:と|って)(?P<speaker>[一-龥]{1,2})が(?:言った|話した|教えてくれた)。'
        r'(?P<surprise>(?:私|わたし|僕|ぼく)は(?:あんな|そんな|あれ|それ)[ぁ-ん一-龥ー]{0,14}'
        r'[？?]って(?:びっくりした|驚いた)(?:けど|けれど)、?)?'
        r'(?P<last>[一-龥]{1,2})(?P<topic>の話を(?:聞|聴)けて|が(?:自分のことを)?話してくれた(?:こと|の)が)'
        r'(?:うれ|嬉)しかった。?', memo)
    if not parts or parts['speaker'] == parts['last']:
        return
    speaker, last = (_RELATIVE.get(parts[k]) for k in ('speaker', 'last'))
    if not (speaker and last) or _UNSAFE_TEXT.search(parts['q'] or parts['q2']):
        return
    # Resolve only the clauses the writer explicitly owns. Never infer
    # that the two accounts were related or which mattered more.
    if parts['surprise']:
        surprise = parts['surprise'].replace('？', '').replace('?', '')
        if _UNSAFE_TEXT.search(surprise):
            return
        lead = f'{speaker}の言葉には驚かれたんですね。'
    else:
        lead = ''
    if parts['topic'].startswith('の話'):
        joy = f'{last}の話を聞けたこと'
    else:
        joy = f'{last}が話してくれたこと'
    return _checked(lead + f'{joy}が、うれしかったんですね。', current)


def shared_discovery(current):
    """Keep a relative's discovery distinct from the writer's surprise.

    An embedded question is not an invitation to ask the writer a question.
    Only an explicit first-person reaction to the same speaker is usable.
    """
    from .diary_knowledge import _RELATIVE
    from .natural_reply import (_DATED_REALIZATION_TIME, _EARLIER_PREFERENCE_TIME,
                                _EARLIER_REACTION_FORMS, _INITIAL_REALIZATION_WORD)
    memo = (current.get('memo') or '').strip()
    action = current.get('memo_action') or ''
    if (current.get('emotions') != ['喜び'] or len(memo) > 220 or len(action) > 200
            or _UNSAFE_TEXT.search(action) or re.search('訂正|言い直|嘘|冗談|誤解|勘違い|人違い|取り消', action + memo)):
        return
    shared = re.fullmatch(
        r'「(?P<object>[一-龥々ァ-ヶーぁ-ん]{2,32})を(?P<sense>聞く|見る)と、?'
        rf'(?P<earlier>{_EARLIER_PREFERENCE_TIME})(?P<feeling>[ぁ-ん一-龥]{{3,12}}?)'
        r'(?:ことに|んだと|んだって)、?'
        rf'(?P<day>{_DATED_REALIZATION_TIME})(?:{_INITIAL_REALIZATION_WORD}いた)(?:の|んだ)?。?」'
        r'(?:と|って)(?P<who>[一-龥]{1,2})が(?:言った|話した|教えてくれた)。'
        r'(?:私|わたし|僕|ぼく)は(?:あんな|そんな|あれ|それ)[ぁ-ん一-龥ー]{0,14}[？?]って'
        r'(?:びっくりした|驚いた)(?:けど|けれど)、?(?P=who)の話を聞けて(?:嬉|うれ)しかった。?', memo)
    if not shared:
        return
    who = _RELATIVE.get(shared['who'])
    feeling = re.sub(r'([てで])た$', r'\1いた', shared['feeling'])
    subject = shared['object']
    if (not who or feeling not in _EARLIER_REACTION_FORMS
            or re.search(r'[がはもをにでと]|って|そう|自分|彼|私|僕|俺|わたし|ぼく', subject)
            or _UNSAFE_TEXT.search(subject)):
        return
    return _checked(f"{who}は、{subject}を{shared['sense']}と{shared['earlier']}{feeling}ことに、"
                    f"{shared['day']}気づいたんですね。驚きながらも、{who}の話を聞けたことがうれしかったんですね。", current)


def _recognition(current, draft, *, focused):
    """Distinguish a habitual response from the occasion it was noticed.

    A relative's complete utterance is evidence of what they said. Never
    change who noticed it, or attach an event in a separate field to it.
    """
    from .diary_knowledge import _RELATIVE
    from .natural_reply import (_WRITTEN_LATER_PERCEPTION_REALIZATION,
                                _WRITTEN_PERCEPTUAL_RECOGNITION)

    memo = (current.get('memo') or '').strip().removesuffix('。')
    if (current.get('emotions') != ['平穏'] or len(memo) > 170
            or _UNSAFE_TEXT.search(current.get('memo_action') or '')):
        return
    # Require exactly one named speaker before or after the complete quote.
    reported = re.fullmatch(
        r'(?:(?P<before>[一-龥]{1,2})[がは]、?)?(?:「(?P<a>[^「」『』]+)」|『(?P<b>[^「」『』]+)』)'
        r'(?:と|って)(?:(?P<after>[一-龥]{1,2})が)?(?:言った|言いました|話した|話しました)', memo)
    if reported:
        if bool(reported['before']) == bool(reported['after']):
            return
        who = _RELATIVE.get(reported['before'] or reported['after'])
        words = (reported['a'] or reported['b']).removesuffix('。')
        source = _WRITTEN_LATER_PERCEPTION_REALIZATION.fullmatch(words)
        if not who or not source or _UNSAFE_TEXT.search(words):
            return
        if not re.search(r'[「『]|ありがとうございます|心地よい|片付け|穏やかな一日', draft) and who in draft:
            return
        return _checked(
            f"{who}が{source['day']}{source['manner'] or ''}気づいたのは、"
            f"{source['object']}を{source['condition']}と{source['earlier']}{source['state']}ことなんですね。", current)

    # The second sentence may name how much of that very feeling remains.
    # Never infer this degree from a selection, or discard a different turn.
    if _UNSAFE_TEXT.search(memo):
        return
    if focused:
        # The author already knew one thing. The new discovery has its
        # own complement: attaching it as a cause reverses the account.
        known = re.fullmatch(
            r'(以前から|昔から|ずっと前から|前から)([^。！？、]{2,38})のは'
            r'(?:知って|分かって|わかって)い?た。'
            r'(今日|昨日|今朝|さっき|先ほど)気[づ付]いたのは、?([^。！？]{2,48})こと', memo)
        if known:
            return _checked(f'{known[2]}のは、{known[1]}分かっていたんですね。'
                            f'{known[3]}気づかれたのは、{known[4]}ことだったんですね。', current)
    echo = draft.startswith('「' + memo + '」')
    # Expand only a complete, first-person perception. In a casual
    # recollection んだって can precede a discovery, not a second speaker.
    casual = re.sub(r'([てで])た(?:んだ(?:って|と)|ことに)[、，]?(?=今日|昨日|今朝|さっき|先ほど|きょう|きのう)',
                    r'\1いたことに', memo)
    simple = _WRITTEN_LATER_PERCEPTION_REALIZATION.fullmatch(casual)
    if simple and (focused or casual != memo):
        action = current.get('memo_action') or ''
        linked = (re.search(r'ので|からこそ|おかげ|ながら|そのため|ために', action)
                  or any(word in memo for word in re.findall(r'[一-龥々ァ-ヶー]{2,}', action)))
        both = simple['day'] in draft and re.search(r'以前から|前々から|昔から|前から', draft)
        if not linked and (echo or not both):
            return _checked(
                f"{simple['day']}{simple['manner'] or ''}気づかれたのは、{simple['object']}を"
                f"{simple['condition']}と{simple['earlier']}{simple['state']}ことなんですね。", current)
    first, _, last = memo.partition('。')
    source = _WRITTEN_PERCEPTUAL_RECOGNITION.fullmatch(first)
    if not source or (source['occurrence'], source['condition']) not in {('聞いて', '聞く'), ('見て', '見る')}:
        return
    if last and not re.fullmatch(r'(?:弱くても|かすかでも|淡くても|少しでも)(?:確かに|ちゃんと)残る穏やかさ(?:です|だ)?', last):
        return
    if not last and (not focused or (not echo and source['day'] in draft and re.search(r'気[づ付]|分か|わか', draft))):
        return
    if (not re.fullmatch(r'[一-龥々ぁ-んァ-ヶー]{1,24}', source['detail'])
            or not re.fullmatch(r'[一-龥々ァ-ヶー]{1,16}[ぁ-ん]{0,3}', source['perceived'])
            or re.search(r'[はがをもとに]|(?:ない|なく|ずに|らしい|ようだ|という)', source['object'] + source['detail'])):
        return
    ref = first[source.end('earlier'):source.start('detail')].removeprefix('その')
    # Keep location qualifiers: 隣の家の風鈴 must not become 家の風鈴.
    subject = first[source.end('day') + 1:source.start('perceived')]
    event = f"{subject}{ref}{source['detail']}を{source['condition']}と、{source['earlier']}{source['state']}"
    if last:
        degree = last.partition('穏やかさ')[0]
        return _checked(f"{event}んですね。{source['day']}気づいた、"
                        f"{degree}穏やかさがEmlisにも伝わってきました。", current)
    sense = '聞いて' if source['condition'] == '聞く' else '見て'
    return _checked(f"{event}ことに、{source['day']}{source['manner'] or ''}気づいたんですね。"
                    f"どんな{source['perceived']}なのか、Emlisも{sense}みたくなりました。", current)


def receive(request, draft: str) -> str | None:
    if not isinstance(draft, str) or not draft or len(draft) > 700:
        return None
    from .diary_attention import _bound_source

    bound = _bound_source(request)
    if not bound:
        # A bare-feeling prompt can yield a valid but context-free echo.
        # Recheck the complete record, never the feeling alone.
        if draft.startswith(('「うれしい。」\n\n', '「嬉しい。」\n\n')) and not re.search('返事|震え|ふるえ', draft):
            from .reply_recomposition import after_short_reply
            return after_short_reply(request)
        return None
    current = bound[1]
    from .diary_link import read
    from .diary_moments import receive as read_moments
    from .diary_roles import receive as read_roles
    from .diary_witness import receive as read_witness
    from .diary_knowledge import mixed_turn, receive as read_knowledge
    if not getattr(request, 'recipient_display_name_call', None):
        if getattr(request, 'account_scope', False) and (scene := _unsettled_past(current, draft)):
            return scene
        if scene := hearing_two_people(current) or shared_discovery(current):
            return scene
        if scene := _recognition(current, draft, focused=getattr(request, 'account_scope', False)):
            return scene
        if getattr(request, 'diary_attention', False):
            from .diary_scope import receive as review_scope
            if scene := review_scope(current, draft):
                return scene
        if scene := _who_acted(current, draft) or _remembered_words(current, draft) or _without_strength(current, draft):
            return scene
        from .diary_offer import invitation_response
        if scene := invitation_response(current, draft):
            return scene
        from .diary_possibility import review as review_alternatives
        if scene := review_alternatives(current, draft):
            return scene
        if scene := mixed_turn(current, draft):
            return scene
        from .personal_progress import period_reply
        if scene := _checked(period_reply(current), current):
            return scene
        if getattr(request, 'diary_attention', False):
            from .diary_knowledge import receive_pending
            if scene := receive_pending(current, draft):
                return scene
        if scene := read_knowledge(current, draft):
            return scene
        if 'いわく' in (current.get('memo_action') or '') or '伝えてください」' in (current.get('memo_action') or ''):
            from .diary_relay import recover
            if scene := recover(request, draft):
                return scene
    if scene := read_witness(current, draft):
        return scene
    if paired := read_roles(request, draft):
        return paired
    scene = (_exchange(request, draft) or _checked(read(current, draft), current)
             or _checked(_listening(current, draft), current) or read_moments(request, draft, bare=True))
    if scene or getattr(request, 'recipient_display_name_call', None):
        return scene
    return _apparent_object(current, draft) or _unstated_degree(current, draft)
