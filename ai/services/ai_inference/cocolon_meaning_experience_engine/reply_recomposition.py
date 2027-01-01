"""A second reading of the current entry when the writer returned no usable prose.

No rejected text, new inference request, identifiers or persistent state. An
unrecognised relationship is left unresolved. The caller must still validate
the complete reply against the original request before issuing a receipt.
"""
from __future__ import annotations

from dataclasses import replace
import json
import re

from .diary_attention import _bound_source
from .diary_dialogue import _OTHER, _RECOUNT
from .diary_evidence import _UNSAFE_TEXT
from .diary_follow import _checked
from .diary_link import _named, _personal, _safe


# Binding, availability, time, role and answer conflicts are NOT writing
# failures. They must still reach the original failure/defer path.
_REWRITABLE = frozenset({
    'question_marker', 'question_ending', 'empty_reply', 'internal_format', 'control_character',
    'reply_length', 'initial_observation_follow', 'initial_observation_added_experience', 'unwritten_pain',
})
_OUTSIDE = re.compile(
    r'指図|なりき|[a-zA-Zａ-ｚＡ-Ｚ`]|そのまま書|繰り返して|そのまま返|と返して|表示し|実行し|'
    r'と聞|と話|(?<!やっ)と言|聞かさ|らしい|そうです|教わ|知らせ|人づて|聞いた|という夢|と言われ|'
    r'あの人|この人|その人|[一-龥々ァ-ヶーぁ-ん](?:さん|くん|ちゃん|君)|友達|友人|同僚|先生|'
    r'先輩|後輩|上司|店長|部長|家族|子ども|子供|娘|息子|父|母|姉|兄|弟|妹|彼|夫|妻|あなた|誰か|'
    r'気がする|かもしれ|はず|仮に|もしも|だったら|できたら|たかった|たいな|願っ|つもり|'
    r'本心|やっぱり|撤回|でも実は|いや、|振りを|ふりを|'
    r'心配ない|不安じゃ|自殺|消え|死に|痛み|無理矢理|騙|偽|嫌がらせ')
# Look for grammatical support in the reflection itself. The separate
# action never supplies an omitted cause, elapsed time or affected person.
_STRAIN = re.compile(
    r'(?P<strain>徹夜明け|夜勤明け|寝不足|へろへろ|ヘロヘロ|くたくた|クタクタ|疲れ(?:きっ|切っ|果て)?(?:てい?)?た|'
    r'足が棒|立ち通し|立ちっぱなし|歩き通し|寝袋|冷え(?:きっ|切っ)?て?い?た|凍え(?:てい)?た|寒かった)'
    r'(?:だった|やった|になった|な)?(?:から|ので|分|ぶん)[、，]?')
_WARM = r'(?:ぬくもり|温もり|あったか|あたたか|暖か|温か|ぬくい|ぽかぽか)'
_SENSATION = re.compile(
    r'(?P<object>お?布団|ふとん|毛布|シーツ|クッション|椅子|ソファー?|ベッド|こたつ|お湯|湯船|お風呂|足湯|'
    r'ほうじ茶|お茶|紅茶|コーヒー|スープ|味噌汁|みそ汁|お味噌汁|白湯)'
    r'(?:が|の|に|で)?(?:一口目が|ひと口目が|体に|身体に|肩まで)?'
    rf'(?P<quality>{_WARM}|ふわふわ|やわらか|柔らか|心地よ|気持ちよ|しみ|染み|沁み|ぬくもって)')
_GOOD = re.compile(
    r'幸せ|しあわせ|嬉し|うれし|ほっとし|ホッとし|安心し|癒[や]?され|力が.{0,5}抜け|楽になっ|ほぐれ|ゆるん')
_DISPUTED = re.compile(
    r'ない|なかっ|なく|わけ|嫌|寂し|悲し|辛い|逆に|怖|不安|不快|残念|悔し|なれず|過去|思い出|ようだ|'
    r'たらいい|だったら|なら|れば|たい|ほしい|かも|だろう|かな|そう[だに]|そう$|みたい|と思っ|'
    r'だって|のか|なのか|のに|けれど|けど|勘違い|という|むしろ|過ぎた|だめ|ダメ|幸せそう|はず|じゃな')
_PREFIX = re.compile(
    rf'(?:いつもの|ふわっとした|ふかふかの|熱い|{_WARM}い|やっと|今|ようやく|ほんまに|本当に|すごく|とても){{0,3}}')
# A separate, affirmative statement of bodily comfort is not enough to
# attach a different, unrelated happy event to this sensation.
_REACTION = re.compile(
    r'(?:い|く|くて|すぎて|過ぎて|る|て|で|さに|さが|くって|いのが|かった|かな)?[、，]?'
    r'(?:少し|ちょっと|すごい|すごく|とても|本当に|こんなに|なんか)?'
    r'(?:しあわせ|幸せ|嬉しい|うれしい|嬉しかった|うれしかった|ほっとした|ホッとした|安心した|癒[や]?され(?:た|る))?'
    r'(?:だった|だ|です|でした|なあ?|なぁ|よ|ね)?')

_INTERVAL = re.compile(
    r'^(?P<interval>(?:約|およそ)?[0-9０-９一二三四五六七八九十半何]{1,5}(?:時間|日|週間)ぶり(?:ぐらい|くらい)?|久しぶり|久々)'
    r'に(?P<act>寝転んだ|寝転がった|横になった|座った|腰を下ろした|足を伸ばした|脚を伸ばした)'
    r'(?:から|ので|ら|と|瞬間|とき|時)[、，]?')
_SETTLED = re.compile(r'(?:ほっとした|安心した|うれしい|嬉しい|うれしかった|嬉しかった)。?$')


def _single_record(request, *, opening=False):
    """Keep a separately bound short observation, if the writer had one."""
    from .natural_reply import INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION

    if not request.writer_material_json or json.loads(request.material_json).get('response_purpose'):
        return None
    writer = json.loads(request.writer_material_json)
    observation = ''
    if writer.get('source_context_version') == INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION:
        focus = writer.pop('initial_observation_follow', None) or {}
        excerpt = focus.get('excerpt') or ''
        if (not _SETTLED.fullmatch(excerpt)
                or focus != dict(kind='気持ち', excerpt=excerpt, feeling=excerpt.removesuffix('。'), anchor=None)):
            return None
        del writer['source_context_version']
        request = replace(request, writer_material_json=json.dumps(writer))
        observation = excerpt
    bound = _bound_source(request)
    if not bound:
        return None
    current = bound[1]
    if observation:
        memo = current['memo'].strip()
        if not (memo.startswith(observation) if opening else memo.endswith(observation)):
            return None
        if memo.count(observation.removesuffix('。')) != 1:
            return None
    return current, observation


def after_short_reply(request):
    """The compact writer saw only a feeling. Re-read both bound fields.

    Never interpret the meaning of the answer, turn it into the diarist's
    words or infer the cause of a bodily reaction.
    """
    if getattr(request, 'recipient_display_name_call', None):
        return None
    bound = _single_record(request, opening=True)
    if not bound:
        return None
    current, observation = bound
    if (observation not in ('うれしい。', '嬉しい。') or current['emotions'] != ['喜び']
            or current['emotion_details'][0]['strength'] != 'medium'):
        return None
    message = re.fullmatch(
        r'(告白した|気持ちを伝えた|思いを伝えた|本音を話した|好きだと伝えた)。'
        r'(?:お?返事|返信|答え)は「(?:私も|わたしも|僕も|ぼくも|俺も|うちも|うん|ありがとう)」。?',
        (current.get('memo_action') or '').strip())
    sensation = re.fullmatch(
        r'今(?:も)?、?まだ(手|指先|声|膝)が(?:震え|ふるえ)てい?る。?',
        current['memo'].strip()[len(observation):])
    if not message or not sensation:
        return None
    return _checked(f'「{observation}」\n\n{message[1]}あと、短いお返事をもらったんですね。'
                    f'今もまだ{sensation[1]}が震えていると伺って、Emlisも一緒に喜びたい気持ちです。', current)


def _unsent_invitation(event, memo, current):
    """A message imagined in the future is neither sent nor an AI question."""
    from .diary_alignment import _GUARD

    if (current['emotions'] != ['悲しみ'] or current['emotion_details'][0]['strength'] != 'medium'
            or not event or len(event) > 460 or len(memo) > 180):
        return None
    thought = re.fullmatch(
        r'(?:(?:ずっと)?前から(?:聞いて|知って)い?たのに、?)?'
        r'((?:今になって|いまになって|今ごろになって|今頃になって)'
        r'(?:寂し|さみし|さびし|淋し)(?:い|くなった|くて(?:しょうがない|仕方ない|たまらない)))。'
        r'(明日|来週|来月|次の休み|週末)(あたり|くらいに|に)?、?(?:つい|普通に|いつも通りに?)?'
        r'「([^「」。！？!?]{1,30}(?:しない|行かない|来ない|会わない|食べない|飲まない|遊ばない))[？?]」'
        r'(?:とか|って|と)(?:つい)?送っ(?:ちゃい|てしまい)そう。?', memo)
    if not thought:
        return None
    raw = event + '\n' + thought[4]
    if (_GUARD.search(raw) or _UNSAFE_TEXT.search(raw)
            or re.search(r'夢|例えば|冗談|作り話|人づて|と言って|って言って|の話だ|らしい|送った|送ってしまった|[a-zA-Z]', raw)):
        return None
    when = thought[2] + (thought[3] or '')
    return _checked(f'{when}、ふとお誘いの連絡をしてしまいそうなんですね。'
                    f'「{thought[1]}」という言葉が、Emlisにも切なく響きました。', current)


def _comfort(lines, mood, observation):
    """Keep a written strain → sensation link apart from later relief.

    An interval ending in lying down or sitting describes that act alone.
    Never turn it into the duration of sleep, work, or a medical condition.
    """
    if mood not in ('喜び', '平穏'):
        return None
    memo = '。'.join(lines)
    if not _GOOD.search(memo) or _DISPUTED.search(memo):
        return None
    links = [(i, m) for i, line in enumerate(lines) for m in _STRAIN.finditer(line)]
    if len(links) != 1:
        return None
    i, link = links[0]
    before, later = lines[i][:link.start()], lines[i][link.end():]
    # Personal subject only. Do not infer the diarist from a named subject,
    # an object cooling or a change someone else witnessed.
    if re.search('は|が|も、|だけ|って|には|なら|られた', before.removeprefix('私は').removeprefix('今日は')):
        return None
    prefix = _PREFIX.match(later)
    sensation = _SENSATION.match(later, prefix.end())
    if not sensation or not _REACTION.fullmatch(later[sensation.end():]):
        return None
    if not _GOOD.search(later) and not (i + 1 < len(lines) and _SETTLED.fullmatch(lines[i+1])):
        return None
    obj, quality = sensation.groups()
    strain = link['strain']
    if strain in ('立ち通し', '立ちっぱなし', '歩き通し'):
        lead = strain + 'だった分、'
    elif strain == '寝袋':
        if not re.fullmatch('(?:[0-9０-９一二三四五六七八九十]+日間)?ずっと', before):
            return None
        lead = 'ずっと寝袋で過ごしたあとの、'
    elif strain.startswith(('冷え', '寒', '凍')):
        lead = '冷えた体に、'
    elif shift := re.search(r'徹夜明け|夜勤明け|寝不足', lines[i][:link.end()]):
        lead = shift[0] + 'の体に、'
    else:
        lead = 'お疲れの体に、'
    if quality in ('しみ', '染み', '沁み'):
        item = obj + ('の最初のひと口' if '口目' in sensation[0] else '')
        first = lead + item + 'がしみたんですね。'
    else:
        name = 'お布団' if obj in ('布団', 'ふとん') else obj
        if re.match(_WARM, quality) or quality == 'ぬくもって':
            first = lead + name + 'のぬくもりがしみるんですね。'
        else:
            first = lead + name + 'の' + ('柔らかさ' if quality == 'ふわふわ' else '心地よさ') + 'がうれしいんですね。'
    if observation:
        return first
    intervals = [m for line in lines[i+1:] if (m := _INTERVAL.match(line)) and _GOOD.search(line[m.end():])]
    if len(intervals) == 1:
        interval, act = intervals[0].groups()
        if act in ('寝転んだ', '寝転がった'):
            act = '横になった'
        if '心地よさ' in first:
            return f'{interval}に{act}んですね。{obj}に感じた幸せが、Emlisにも伝わってきます。' if '幸せ' in later else first
        return first + f'{interval}に{act}ときの心地よさが、Emlisにも伝わってきます。'
    if '幸せ' in later or 'しあわせ' in later:
        word = '幸せ' if '幸せ' in later else 'しあわせ'
        return first + f'「{word}」と伺って、Emlisもほっとしました。'
    if re.search('ほっとし|安心し|ホッとし', memo):
        return first + 'ほっとしたと伺えて、Emlisもうれしいです。'
    if re.search('癒[や]?され|楽になっ|力が.{0,5}抜け|ゆるん', memo):
        return first + 'そのひとときの心地よさが、Emlisにも伝わってきます。'
    return first


def _short_moment(memo, mood):
    # Name the opportunity, without claiming sleep or a subsequent recovery.
    relief = re.fullmatch(
        r'(?:.{0,20}(?:くたくた|クタクタ|へろへろ|ヘロヘロ|疲れた)。)?'
        r'(足を伸ばせる|脚を伸ばせる|横になれる|座れる|ひと息つける|休める)(?:こと|の)が'
        r'(こんなに|こんなにも|すごく|とても)?(?:嬉しい|うれしい|幸せ)(?:とは|なんて)?', memo)
    if relief and mood == '喜び':
        return (f'{relief[1]}ことが、{relief[2] or ""}うれしいんですね。'
                'その時間をゆっくり過ごせますように。')
    if mood == '喜び':
        moment = re.fullmatch(
            r'(やっと|ようやく|初めて)(?:、)?(言えた|伝えられた|書けた|読めた|できた|終わった|完成した|弾けた|話せた)', memo)
        if moment:
            return f'{moment[2]}んですね。「{moment[1]}」というひと言に、Emlisもうれしくなりました。'
    if mood == '不安':
        waiting = re.fullmatch(
            r'((?:(?:今日|明日|今週|来週|週末|次|これから)の)?(?:予定|日程|時間|行き先|当番|担当))が'
            r'(まだ)?(?:決まらなくて|決まらず|決まっていなくて|決まってなくて)[、，]?(落ち着かない|心配|不安)(?:です)?', memo)
        if waiting:
            feeling = waiting[3] + ('な' if waiting[3] != '落ち着かない' else '')
            return (f'{waiting[1]}が{waiting[2] or ""}決まらず、{feeling}んですね。'
                    '見通しが立つといいですね。')
    if mood in ('悲しみ', '不安'):
        hard = re.fullmatch(
            r'(今日|今)?(?:は)?(じっとしていても|何もしていなくても|休んでいても)(今日|今)?(?:は)?'
            r'(しんどい|つらい|きつい)(?:です)?', memo)
        if hard and not (hard[1] and hard[3]):
            when = (hard[1] or hard[3] or '') + 'は、' if hard[1] or hard[3] else ''
            return f'{when}{hard[2]}{hard[4]}んですね。少しでも楽に過ごせる時間がありますように。'
    return None


def _open_choice(request):
    # Only the invitation is a fact. Preserve the wish as a wish and the
    # decision as still open, even if the writer supplied a premature answer.
    bound = _bound_source(request, insight=True)
    if not bound or json.loads(request.material_json).get('response_purpose'):
        return None
    current = bound[1]
    event = re.fullmatch(
        r'(転職|異動|転勤|転居|引っ越し|転校|移籍|進学|留学|独立|引き継ぎ|昇進)の(話|打診|誘い)が(?:きた|来た|あった)。?',
        (current.get('memo_action') or '').strip())
    wish = re.fullmatch(
        r'((?:今の|この)(?:場所|職場|会社|チーム|仕事|学校|環境|部署)|ここ)で'
        r'(やりきりたい|やり切りたい|続けたい|働きたい|学びたい|頑張りたい|挑戦したい)'
        r'(?:という)?(?:思い|気持ち)(?:も|が)ある[。\n]+'
        r'(何を|どれを|どちらを|どっちを|どの道を)選ぶか[、]?(?:もう少し|ゆっくり|じっくり)?考えたい。?',
        current['memo'].strip())
    if not event or not wish:
        return None
    place, hope, choice = wish.groups()
    return _checked(f'{event[1]}の{event[2]}があっても、{place}で{hope}気持ちがあるんですね。'
                    f'その思いも大切にしながら、{choice}選ぶか考えたいのですね。', current)


def _surprised_reaction(event, memo, current):
    """A self-quotation can be followed by a complete, positive experience.

    Recognize the whole reported thought, never delete a question mark from
    the author's text or a provider response. Check the two assertions on
    their own terms; the question is not evidence of a change over time.
    """
    if memo.count('？') + memo.count('?') != 1 or current['emotions'] != ['喜び']:
        return None
    thought = re.fullmatch(
        r'(?:[^。、！？!?]{1,32}(?:とき|時|たら)、)?'
        r'(こんな(?:に)?(?:いい|良い|きれいな|綺麗な|素敵な|おいしい|美味しい)[一-龥ァ-ヶー]{1,8})'
        r'(?:だった|した|だ)っけ[？?]って(?:思った|なった)。'
        r'(?:気持ちよくて|心地よくて|楽しくて)([^。、！？!?]{2,30}(?:て|で))い?た。?', memo)
    if not thought:
        return None
    description, continued = thought.groups()
    checked = memo.replace('？って', 'って').replace('?って', 'って')
    raw = event + '\n' + checked
    if (len(raw) > 440 or _UNSAFE_TEXT.search(raw) or not _safe(event, checked)
            or _OUTSIDE.search(raw) or _OTHER.search(raw) or _RECOUNT.search(raw)
            or not _personal(checked) or re.search('けれど|のに|けど|なくて|なかった|じゃな|ないで|してほしい|と言', raw)):
        return None
    feeling = '楽しさ' if '。楽しくて' in memo else '心地よさ'
    return _checked(f'「{description}」と思ったんですね。{continued}いたと聞くと、その{feeling}が伝わってきます。', current)


def _unanswered_thought(event, memo, current):
    """A rhetorical wish or a gap between an arrangement and its reality.

    Only the author's own clause may supply the wish. Never assert why
    another person acted, whether they apologised or what will happen.
    """
    from .diary_alignment import _GUARD
    from .diary_attention import _narration
    from .diary_roles import _PERSON

    raw = event + '\n' + memo
    if (not event or len(raw) > 480 or _GUARD.search(raw) or _narration(raw) != raw
            or re.search('訂正|皮肉|ふりを|嘘|冗談|言い直|仕返し|暴言|命令|[a-zA-Z]', raw)):
        return None
    if current['emotions'] == ['怒り']:
        # A separate, complete rhetorical question in the reflection.
        # The wording is desired, not evidence of an actual conversation.
        wish = re.search(
            r'(?:^|[。\n])(?:せめて|まず|せめてまず)?[、 ]?'
            r'(ごめん(?:なさい)?|ありがとう(?:ございます)?|すみません|大丈夫|お疲れさま|お疲れ様)'
            r'(?:の|っていう|という)(?:一言|ひと言|ひとこと)(?:くらい|ぐらい)(?:は)?'
            r'あっても(?:よくない|いいんじゃない|いいのに)[？?](?P<after>[^？?]*)$', memo)
        if (not wish or len(re.findall('[?？]', raw)) != 1
                or _UNSAFE_TEXT.search(raw.replace('？', '').replace('?', ''))):
            return None
        if re.search(r'と言|って言|って聞|かと思|私が|私の方|私のほう|私から|だって[。]|なんて', wish['after']):
            return None
        if wish['after'].strip() and not re.fullmatch(r'[^。！？!?]{2,40}のに[。…]*', wish['after'].strip()):
            return None
        after = wish['after'].strip()
        contrast = re.fullmatch(r'(昨日|今日|明日|その日)(?:は)?([^。、]{0,14}(?:予約|支度|準備|約束|計画))を?して(?:い)?たのに。?', after)
        lead = ''
        if contrast and not re.search(_PERSON, after) and not re.search(r'が|から|けど|らしい|そう|って|ない|なかった', after):
            lead = f'{contrast[1]}は{contrast[2]}をしていたんですね。'
        return _checked(lead + f'せめて「{wish[1]}」のひと言はほしいですよね。', current)
    if current['emotions'] != ['不安'] or _UNSAFE_TEXT.search(raw) or not _safe(event, memo):
        return None
    # Keep a first appointment separate from the writer's inability to
    # picture doing the activity. Neither is evidence of ability or failure.
    date = re.search(r'(?:^|[。！!])\s*((?:初回|最初|一回目)の[一-龥ァ-ヶー]{1,10})は'
                     r'((?:来週|再来週|今週)の[月火水木金土日]曜(?:日)?|明日|明後日|週末)。?$', event)
    image = re.fullmatch(r'(?:[^。、]{1,22}(?:けど|のに|ものの)、?)?(?:本当に|まだ|全然)?'
                         r'(自分が[^。、]{1,24}(?:ところ|とこ|姿))(?:を|が)?(?:まだ|全然)?想像できない'
                         r'(?:。[^。]{0,52})?。?', memo)
    if (not date or not image or _OUTSIDE.search(raw) or _OTHER.search(raw) or _RECOUNT.search(raw)
            or re.search(r'できないわけ|なくなった|延期|取り消|中止|行かない|やめた|と思ったけど|今は|できるように|想像できた|想像がついた|だめだったら', raw)):
        return None
    return _checked(f'{date[1]}は{date[2]}と決まっても、「{image[1]}」はまだ想像がつかないんですね。', current)


def _reaction_after_question(current, memo, event):
    """A quoted invitation or a self-question can be separate from a definite feeling."""
    raw = event + '\n' + memo
    if (len(raw) > 300 or re.search(r'らしい|と聞いた|だそう|ふりを|と言われ|と話して|訂正|じゃなく|わけでは|[a-zA-Z]', raw)):
        return
    if current['emotions'] == ['悲しみ']:
        # The loss concerns being able to invite, not a refusal or an
        # end to the relationship. Require exactly one quoted invitation.
        loss = re.fullmatch(
            r'(?:次からは|これからは|もう)(?P<time>[^。、「」『』？?]{0,20}(?:に|あと|後))?'
            r'(?P<invite>「[^。、「」『』？?]{2,20}[？?]」)(?:って|と)誘えない(?:んだな|んだ|な)?。'
            r'(?P<where>[^。、「」『』？?]{1,22}?(?:で|に))(?P<degree>急に|ふと|少し|すごく|とても)?'
            r'(?:さび|寂)しくなった。?', memo)
        if (loss and not _UNSAFE_TEXT.search(re.sub(r'「([^「」\n？?]{1,22})[？?]?」', r'\1', raw))
                and not re.search(r'[がは]|さん|友人|友達|親友|先輩|後輩|家族|両親|[父母姉妹兄弟]', (loss['time'] or '') + loss['where'])
                and not re.search('かどうか|未定|かも|そうだ|もし|たら|なら|つもり|予定|まだ|わから|分から|ない|なかった', event)
                and re.search(r'(?:引っ越す|引越す|転勤する|転校する|卒業する|異動する|退職する|遠くに行く)(?:友達|友人|同僚|親友|先輩|後輩)', event)):
            return _checked(f"{loss['invite']}というひと言を、{loss['time'] or ''}もうかけられないんですね。"
                            f"{loss['where']}{loss['degree'] or ''}寂しくなったこと、Emlisにも伝わってきました。", current)
    if current['emotions'] == ['怒り']:
        # The author gave a reason for the anger. Do not infer whether
        # the other person heard the request, forgot it or meant harm.
        wish = re.search(r'(?:^|。)(?:昨日|今朝|前に|さっき|先に)、?([^。、「」？?]{2,25}ほしい)(?:って|と)伝えたのに。?$', event)
        reaction = re.fullmatch(r'([^。、「」？?]{2,26}(?:ところ|ばかり)だった)から、?'
                                r'(さすがに|本当に|すごく|とても)?腹が立った。'
                                r'(?:あの|その)(?:一言|ひと言|ひとこと)、?何だったんだろう[。？?]?', memo)
        if (wish and reaction and not _UNSAFE_TEXT.search(raw.rstrip('?？'))
                and not re.search(r'が|さん|だけど|らしい|言った|聞いた|[「」]|(?:私|彼|母|父|友人|同僚|相手)は', wish[1] + reaction[1])):
            return _checked(f"{wish[1]}と、前もって伝えていたんですよね。"
                            f"{reaction[1]}から、{reaction[2] or ''}腹が立ったんですね。", current)


def _unexpected_invitation(request):
    """A prior record need not explain a present reversal the writer stated."""
    from .shared_joy import _bound_joy_fields
    from .natural_reply import SOURCE_CONTEXT_VERSION

    if (not request.writer_material_json or not request.polite_observation or request.brief_free_turn
            or request.eius_reread or request.eius_context_json or request.recipient_display_name_call
            or request.account_scope or request.regenerate_initial or len(request.eius_record_ids) != 1):
        return
    source = json.loads(request.material_json)
    current = source.get('current') or {}
    memo, event = (current.get(k) or '' for k in ('memo', 'memo_action'))
    if (not event or current.get('is_secret') or current.get('emotions') != ['喜び']
            or any(source.get(k) for k in ('current_answers', 'prior_answers', 'response_purpose', 'user_frame_feedback',
                                           'interpretation_corrections', 'watashi_map_reception', 'kokoro_comparison'))):
        return
    # No inviter, outcome of the invitation, or cause for the reaction is inferred.
    pair = re.fullmatch(
        r'まさか、?([一-龥々ぁ-んァ-ヶー]{1,18}に)?(もう一(?:回|度)[一-龥々ぁ-んァ-ヶー]{1,12}う)(?:って|と)誘われるとは[！!]\s*'
        r'(?:こっちは|こちらは|私は|僕は)?([一-龥々ぁ-んァ-ヶー]{1,20}つもりだったのに)、?'
        r'((?:私|僕|わたし|自分)の(?:方|ほう)が(?:目が覚め|夢中になっ|本気になっ|楽しくなっ)(?:ちゃっ)?た)。?', memo)
    if (not pair or not _safe(event, memo) or not _personal(memo) or '誘' in event
            or _UNSAFE_TEXT.search(event.replace('「', '').replace('」', ''))
            or _OUTSIDE.search((pair[1] or '') + pair[2] + pair[3].removesuffix('つもりだったのに'))
            or re.search('否定|訂正|勘違い|夢の中|夢で|らしい|と聞|もしも|だったら|かもしれ|なかった', event + memo)):
        return
    past = source.get('past_user_records') or []
    if len(past) != 1 or past[0].get('input_id') != request.eius_record_ids[0]:
        return
    writer = _bound_joy_fields(source, request, current)
    if writer and writer.get('source_context_version') == SOURCE_CONTEXT_VERSION:
        return _checked(f'{pair[1] or ""}「{pair[2]}」と誘われたんですね。'
                        f'{pair[3]}、「{pair[4]}」と伺って、Emlisも思わず笑顔になりました。', current)


def recompose(request, reason: str) -> str | None:
    """Offer a new, grounded candidate. A declined draft is never an input."""
    if reason not in _REWRITABLE:
        return None
    if reason in ('question_marker', 'question_ending') and getattr(request, 'long_entry', False):
        from .long_entry import recover

        if result := recover(request):
            return result
    if reason == 'initial_observation_follow' and (result := after_short_reply(request)):
        return result
    resolved = _single_record(request)
    if not resolved:
        if reason == 'question_ending' and (received := _unexpected_invitation(request)):
            return received
        return _open_choice(request)
    current, observation = resolved
    memo, event = (str(current.get(k) or '').strip() for k in ('memo', 'memo_action'))
    raw = memo + '\n' + event
    moods = current['emotions']
    if reason == 'question_marker' and not observation and not getattr(request, 'recipient_display_name_call', None):
        from .diary_possibility import recover_intent
        from .diary_resonance import hearing_two_people, shared_discovery
        if result := hearing_two_people(current) or shared_discovery(current):
            return result
        if result := _unsent_invitation(event, memo, current):
            return result
        if result := recover_intent(current):
            return result
        if result := _surprised_reaction(event, memo, current):
            return result
    if (reason in ('question_marker', 'question_ending') and not observation
            and not getattr(request, 'recipient_display_name_call', None)):
        if result := _unanswered_thought(event, memo, current):
            return result
        from .diary_attribution import _result_before_outlook
        if result := _checked(_result_before_outlook(current), current):
            return result
        if result := _reaction_after_question(current, memo, event):
            return result
    if (len(moods) != 1 or len(raw) > 900 or _UNSAFE_TEXT.search(raw)
            # The end of 片づけ + the subject marker is not an injury report.
            or not _safe(event.replace('片づけが', '片付けが'), memo)
            or re.search('けれど|のに|けど|たそう|だったそう|わけだ|の話です|の話だ', memo)
            or _OUTSIDE.search(raw) or _OTHER.search(raw) or _RECOUNT.search(raw)
            or not _personal(memo)):
        return None
    lines = [s.strip() for s in re.split(r'[。！？!\n]+', memo) if s.strip()]
    if not 1 <= len(lines) <= 5 or any(len(s) > 85 for s in lines):
        return None
    body = _comfort(lines, moods[0], observation)
    if observation:
        if not body or lines[-1] != observation.removesuffix('。'):
            return None
        return _checked(f'「{observation}」\n\n{body}', current)
    if not body:
        body = _short_moment('。'.join(lines), moods[0])
    if not body:
        # Reuse established relation and short-scene readers, never the
        # unsupported draft that would normally trigger their corrections.
        from .everyday_moment import receive
        from .observation_focus import receive_short_record
        source = json.loads(request.material_json)
        linked = _named(lines, set(moods))
        body = linked.response if linked else receive_short_record(source, None) or receive(source, None)
    return _checked(body, current)
