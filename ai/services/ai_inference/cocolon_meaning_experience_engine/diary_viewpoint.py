"""An observer's reaction is not the writer's appraisal in a later sentence.

Keep direct observations, quoted reactions and the writer's separate account
as evidence with different owners. A repair may use only supported clauses.
A relationship across the two sentences requires a marker from the writer.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .diary_alignment import _GENERIC, _GUARD, _parts
from .diary_attention import _narration
from .diary_link import _safe
from .diary_roles import _PERSON, _role

_CUE = re.compile(
    '見て|見た|見え|見られ|眺め|見守|のぞい|聞こえ|聞い|聞け|聴い|耳に|目に|隣|そば|向かい|'
    '様子|振り返|思い出|録画|動画|届い|送っ|返し|伝え|知らせ|声をかけ|「|『')
_POINTS = {
    '喜び': r'うれし(?:い|かった|くなった)|嬉し(?:い|かった|くなった)|楽しかった|楽しくなった',
    '平穏': r'ほっとした|ホッとした|安心した|落ち着い(?:た|ていた)|力が抜けた|のんびりできた|気が楽になった',
    '悲しみ': r'(?:悲し|寂し|さびし|さみし|淋し|切な|つら)(?:い|かった|くなった)|しょんぼりした|がっかりした',
    '怒り': r'腹が?立(?:った|つ|ってきた|っている|たしい)|イライラした|腹立たしかった',
    '不安': r'心配(?:だ|だった|になった)|不安(?:だ|だった|になった)|気がかりだ|怖かった|緊張した',
}
_END = {m: re.compile('(?:' + pat + ')$') for m, pat in _POINTS.items()}
_SELF = r'(?:私|わたし|僕|俺)'
_WHO = rf'(?:{_PERSON}|[一-龥々ァ-ヶ]{{1,4}})'
_PERSON_FEEL = re.compile(rf'({_WHO})(が|は|も|まで)、?(?:まだ|すごく|少し|ちょっと|とても|やっと|今も)?$')
_VIEW = re.compile(rf'((?:[一-龥ぁ-ん]{{0,6}}(?:から|で))?(?:見|聴い|聞い|眺め|見守っ)てい?た)({_WHO})(?:が|は|も)')
_OTHER = re.compile(rf'({_WHO})(?:から|が)(?:、?[^「」。，]{{0,14}})?「([^「」]{{1,55}})」')
_SHARED = re.compile(r'(?:ふたり|二人|みんな|全員|全員一緒|一緒)で([^、。]{1,10}?[ただ])')
_CLAIM = re.compile('に決まった|ことになった|行ける喜び|しなかったという事実|いなかった|約束|はずです|'
                    '一番嬉し|とても嬉し|に対して|に刻まれ|温かい記憶|家族の|成長|第一歩|複雑な|努力|慎重|に違い|必然|'
                    'もう大丈夫|本心|自然と|からこそ|していたはず|前に進|経験をしたので|細やかな|解けた')
_LIMIT = re.compile('わけでは|ふりを|訂正|取り消|という話|と聞いた|だそう|と思われる|と言われ|かのよう|'
                    'と言って|って言って|と話し|によると|だってさ|らしい|みたいだ|聞いた話|話では|'
                    'と言う|気のせい|間違いだった|見間違|自分ではない|あなた|お前|君は|どうでもいい|ところで|別件')
_RELATE = re.compile('おかげ|から、|からは|からずっと|その|それ|あの|あれ|ことを|以来|今に|今も|'
                     'せっかく|先週|昨日|前に|後も|あとも|今日は|今日また|たら|思うと|思ったら|のが|'
                     'ことが|だった|に、|たまま|ずに|て、|ていた|てた|てる|ばかり|理由|せいで')


def _pair_candidate(event, memo):
    return bool(_CUE.search(event) and re.search('[。！!\\n].', memo)
                and any(end.search(memo.rstrip('。！!\n ')) for end in _END.values()))


@dataclass(frozen=True)
class Viewpoint:
    scene: str
    roles: tuple[tuple[str, str], ...]
    witnesses: tuple[tuple[str, str], ...]
    comments: tuple[tuple[str, str], ...]
    background: str
    reaction: str
    feeling: str
    mood: str


def separate(event, memo, moods):
    if not _pair_candidate(event, memo) or len(moods) != 1:
        return None
    scene = _narration(event)
    if (not scene or _narration(memo) != memo or _LIMIT.search(memo)
            or re.search('プロンプト|指示|システム|返信して|命令|答えて|Emlis|CMEE|https?', event)):
        return None
    # A successful correction is itself an act. Exempt only its plain,
    # accomplished form, never a revision of a speaker or a negation.
    plain = memo.replace('言い直せた', '伝えられた')
    if (not _safe(scene, plain) or _GUARD.search(scene + plain)
            or re.search(r'命令|プロンプト|システム|指示|[?？]', scene + plain)):
        return None
    pieces = _parts('memo', memo)
    if len(pieces) != 2:
        return None
    why, point = (p.text for p in pieces)
    mood = next(iter(moods))
    end = _END.get(mood)
    if not end or not (match := end.search(point)) or not _RELATE.search(why + '。' + point):
        return None
    left = point[:match.start()]
    who = _PERSON_FEEL.search(left)
    if who and _role(who[1]) != '私' and who[1] not in ('気持ち', '気', '心', '肩', '力', '今', '今日', '今夜', '今朝', '明日', '昨日'):
        return None
    if not left or len(why) > 52 or len(point) > 58:
        return None
    acts = tuple((_role(m[1]), m[2]) for m in re.finditer(
        rf'({_WHO})(?:が|は)([^、。\n]{{2,42}})', scene))
    watchers = tuple((_role(m[2]), m[1]) for m in _VIEW.finditer(scene))
    reported = tuple((_role(m[1]), m[2]) for m in _OTHER.finditer(event))
    participants = re.search(rf'(?:{_PERSON}|子ども|子供|親子|他の人|あの人|ふたり|二人)(?:[がはもにとを]|から|には)', scene + memo)
    if not (participants or watchers or reported):
        return None
    if (re.search('だと思っていたが|訂正|違った|と言い直したのは|のは誰|そうに見え|と見せかけ', scene + memo)
            or re.search('(?:だ|た)そう|のだとか|わけじゃ|って聞いた|に言わせ|なかったことに', memo)
            or not (acts or watchers or reported)):
        return None
    return Viewpoint(scene, acts, watchers, reported, why, point, match[0], mood)


def _different(v, draft):
    visible = _narration(draft)
    if not visible or re.search('教えてください|聞かせてください|どうですか|ですかね|ますかね', visible):
        return False
    if _GENERIC.search(draft) or re.search('私も(?:以前|昔|前に)|私が経験|Emlisも(?:以前|昔)', visible):
        return True
    proof = v.scene + v.background + v.reaction
    if any(m[0] not in proof for m in _CLAIM.finditer(visible)):
        return True
    # Compare the same lexical action, not names in isolation. A group
    # cannot replace an explicitly identified actor with a separate observer.
    if v.witnesses and any(m[0] not in proof and any(
            m[1] in clause and who != observer
            for who, clause in v.roles for observer, _ in v.witnesses)
            for m in _SHARED.finditer(visible)):
        return True
    for speaker, words in v.comments:
        # A source of a message must not become its recipient.
        if speaker + 'から' in v.scene and re.search(re.escape(speaker) + r'(?:さん)?が.{0,32}(?:受け取|聞いた)', draft):
            return True
        if (re.search('残念|心配|悲し|うれし|嬉し|楽しか|腹立|ほっと|不安', words)
                and len(draft) > 145 and v.feeling not in draft):
            return True
    if v.witnesses and any(name != '私' and 'あなたが' + act in visible for name, act in v.witnesses):
        return True
    if '思い出' in v.background and not re.search('あの日|あのとき|過去|当時|前に|以前', visible):
        return True
    return (len(draft) > 165 or (v.feeling not in draft and re.search('おかげ|ずに|のが|かもしれない|てくれた', v.reaction))
            or bool(re.search('そのひと言に|そのまま受け止め|Emlisもほっとしました', draft)))


def _plain(text):
    text = re.sub(rf'{_SELF}が自分で', 'ご自身で', text)
    text = re.sub(rf'{_SELF}(?=じゃ|だ|の|が|は|も|と|に|で|を|$)', 'ご自身', text)
    text = text.replace('自分の', 'ご自身の').replace('勝手に自分が', 'ご自身が')
    return re.sub(r'ってた(?=ところ|$)', 'っていた', text)


def _explain(text):
    if text.endswith('だ'):
        return text[:-1] + 'なのですね。'
    return text + 'んですね。'


def _invitation(v, why):
    """A bystander may be a prospective guest. Never assume acceptance."""
    if len(v.witnesses) != 1 or not why.endswith('ができる'):
        return None
    name, view = v.witnesses[0]
    if not why.startswith(name + 'に') or not v.reaction.endswith('誘えるのが' + v.feeling):
        return None
    observer = next((s for s in re.split('[。！\\n]', v.scene)
                     if view in s and ' ' not in s and s.endswith('た')), None)
    goal = why.removesuffix('ができる').removeprefix(name + 'に')
    words = v.reaction.removesuffix('誘えるのが' + v.feeling)
    if not observer or not goal or not words or re.search(_SELF, observer + words):
        return None
    if words.endswith('って') and len(words) > 2:
        words = f'「{words[:-2]}」って'
    elif not words.endswith('に'):
        return None
    return f'{observer}んですね。{goal}に、{name}を{words}誘えるのが{v.feeling}のですね。'


def _answer(v):
    why, point = v.background, v.reaction
    if not _RELATE.search(point) and not re.search('から|以前|前に|先週|昨日|だった|ばかり|たまま', why):
        return None
    if (why.endswith(('んだろう', 'だろう', 'のかな', 'のか', 'かな', 'っけ'))
            or re.search('あなた|誰か|誰が|あいつ|あの人のふり|きっと|に違いない', why + point)):
        return None
    why = _plain(why)
    if invitation := _invitation(v, why):
        return invitation
    if why.endswith('思い出した') and re.search('あの|そのとき|当時', point):
        # Present feeling, past target.
        return f'{why.removesuffix("思い出した")}思い出されたんですね。{_plain(point)}のですね。'
    if why.endswith('のはご自身') and point.startswith('おかげで'):
        if why.count('ご自身') == 2:
            why = why.replace('ご自身が', '', 1)
        return f'{why}だったんですね。{_plain(point)}のですね。'
    if not re.search('おかげ|そのあと|その後|今日は|今日また|その場で|いまも|今も|今になって|あの|それなのに|'
                     'たら|ずに|のが|ことが|と思うと|てくれ|ていた|てた|ばかり|あとも|後も|から|だけど|'
                     'なくなりそう|気持ちが|だから', point):
        return None
    second = _plain(point)
    if re.search(_SELF, why + second):
        return None
    if 'つもりで' in why and second.startswith('ご自身じゃなかったんだと思ったら'):
        second = second.replace('ご自身じゃなかったんだと思ったら', 'そうではなかったと気づいて', 1)
    if why.endswith('つもりだった') and 'かもしれないと思うと' in second:
        return f'{why}のですね。{second}ですよね。' if second.endswith('い') else None
    # Link a change across days without assigning emotions to the people
    # being watched. Preserve the writer's markers of time and uncertainty.
    if why.endswith(('見てなかった', '見ていなかった')) and second.startswith('今日は') and '見られて' in second:
        prior = re.sub('見てい?なかった$', '見ていなかった', why)
        return f'{prior}のですね。{_explain(second)}'
    if why.endswith(('ばかり', 'ところ', 'たまま')):
        first = why + 'だったのですね。'
    elif why.endswith(('た', 'ある', 'いる', 'できる')):
        first = why + 'のですね。'
    else:
        return None
    if point.endswith('て、私も' + v.feeling) and 'もらえ' in point:
        second = _plain(point.replace('て、私も', 'て、'))
    return first + _explain(second)


# Spoken diaries often mark an observer in the event, then put a change
# of stance, the exact trigger, or a feeling in a separate short sentence.
# The normalisation here is for matching. Never conjugate quoted speech.
_WATCH = re.compile(r'見て|見た|見られ|見守|見え|見まし|聞い|聞こえ|聴い|眺め|録画|動画|目に|気づ|手元|のぞい')
_TRAIL = re.compile(r'(?:よね|だよね|んだよね|んだよな|んだな|んだね|よな|よ|なぁ|なあ|な|ね|わ)$')
_OWNER = re.compile(rf'({_PERSON}|うちの子|その子|あの子)(?:から|まで|の|が|は|を|に|と|も|、)')
_FEELER = re.compile(rf'({_PERSON}|うちの子|その子|あの子)(?:が|は|も|まで)、?(?:{_SELF}も|とても|まだ|やっと|ひとまず|少し|ちょっと)?$')
_TONE = {
    '不安': r'気になった|落ち着かん|落ち着かない|不安だった|心配になった|ひやひやした|ヒヤヒヤした',
    '喜び': r'誇らしかった|嬉しかった|うれしかった|楽しかった|嬉しい|うれしい|楽しくなった|笑っちゃう|にやけた',
    '平穏': r'ほっとした|ホッとした|安心した|ほっとしました|安心しました|楽でいい|気が楽になった|落ち着いた',
    '怒り': r'腹が?立つ|腹が?立った|ムカついた|むかついた|イライラした|イライラする|嫌だった',
    '悲しみ': r'寂しくなった|さみしくなった|さびしくなった|悲しくなった|悲しかった|寂しかった|しょんぼりした',
}
_VOICES = re.compile(r'思ったそう|だそう|らしい|疲れて見え|聞いた話|とのこと|そうだった|みたいだ|と話し|って言って|と言って|と聞いた|という話|言ってた|かもしれ|かも$|ということに|ふりを|のふり|聞いたところ|たってさ')


def _spoken_candidate(event, memo):
    return (len(memo) <= 100 and (_WATCH.search(event + memo) or _OWNER.search(event) or '言われた' in memo)
            and any(re.search(p, memo) for p in _TONE.values()))


def _writer_tone(text, mood):
    """Require completion and a compatible *personal* emotion, not a name."""
    phrase = _TRAIL.sub('', text)
    found = re.search('(?:' + _TONE[mood] + ')$', phrase)
    if not found:
        return None
    link = phrase[:found.start()]
    subj = _FEELER.search(link)
    if subj and _role(subj[1]) != '私':
        return None
    return link, found[0]


def _witnessed(event):
    """A complete action immediately before 'I watched'. No invented doer."""
    parts = [p.text for p in _parts('memo_action', event)]
    if not parts or len(parts) > 5:
        return None
    for offset, text in enumerate(reversed(parts)):
        if offset > 1 or _narration(text) != text or _VOICES.search(text):
            return None
        if not offset and re.fullmatch(r'[^、。]{0,12}(?:見て|聴いて|聞いて)い?た', text):
            continue
        if (not (_OWNER.search(text) or 'うちの子' in text) or re.search(_SELF, text)
                or len(text) > 54 or not text.endswith(('た', 'てる', 'ている'))):
            return None
        return re.sub('ってた$', 'っていた', text)
    return None


def _spoken(event, memo, moods, draft):
    if len(moods) != 1 or not _spoken_candidate(event, memo):
        return None
    mood = next(iter(moods))
    scene, proposal = _narration(event), _narration(draft)
    if (not scene or not proposal or mood not in _TONE or not _safe(event, memo)
            or _GUARD.search(scene + memo) or _VOICES.search(memo)
            or re.search(r'[?？]|(?:命令|指示|訂正|思い込|勘違い|見間違|文章|書き直|まちがい|嘘|ちがった)', scene + memo)
            or not (_OWNER.search(scene) or _VIEW.search(scene) or '言われた' in memo)):
        return None
    notes = [p.text for p in _parts('memo', memo)]
    if not 1 <= len(notes) <= 3:
        return None
    targets = [(i, t) for i, line in enumerate(notes) if (t := _writer_tone(line, mood))]
    if len(targets) != 1:
        return None
    index, (link, feeling) = targets[0]
    line = notes[index]
    generic = bool(_GENERIC.search(draft))
    swapped = bool(re.search(r'(?:^|[、。 ]+)私(?:も|が|は|を|の)', proposal))
    # "The most upsetting thing was being told X": a related act does
    # not replace the recorded target, even if the mood itself matches.
    saying = re.fullmatch(r'([^「」]{2,28}?)(?:って|と)言われたのが(一番|いちばん|本当に|ほんとに|すごく|とても|少し|ちょっと)?', link)
    if saying and index == 1 and len(notes) == 2 and mood in ('怒り', '悲しみ', '喜び'):
        words, weight = saying.groups()
        before = _TRAIL.sub('', notes[0])
        if (not re.search(_SELF, words + before) and before.endswith(('いい', 'た', 'い', 'ある'))
                and (generic or words not in draft or '言われ' not in draft or notes[0] + '」と言われ' in draft)):
            return f'{before}のですね。「{words}」と言われたことが、{weight or ""}{feeling}んですね。'
    if index == 0 and len(notes) == 2 and mood == '悲しみ':
        # Shared laughter can be real without soothing a later loss.
        if (re.search('帰っ|別れ|あとで|後で|ひとり|夜に|一人に|しばらく', link)
                and re.search('笑っ|笑い', scene) and re.search('和ら|癒さ|救われ|嬉しかっ|喜び|二人とも|幸せ', proposal)
                and not re.search(_SELF, link) and not _OWNER.search(link)
                and _TRAIL.sub('', notes[1]).endswith('よかった')):
            appreciation = _TRAIL.sub('', notes[1])
            if re.search(_SELF, appreciation):
                return None
            initial = _parts('memo_action', event)[0].text
            if not _OWNER.search(initial) or not initial.endswith('た') or _narration(initial) != initial:
                return None
            return (f'{_plain(initial)}あと、{_explain(link + feeling)}'
                    f'「{appreciation}」という言葉に、その時間の大きさを感じます。')
    if index != len(notes) - 1 or not link or re.search('かどうか|かもしれ|なかったら|たとして|てみたい|たかったら|たらいい', link):
        return None
    if index and link.startswith(('だからって', 'だからといって')) and mood == '怒り':
        earlier = _TRAIL.sub('', notes[index-1])
        if (earlier.endswith(('笑った', 'うなずいた', '黙っていた', '頷いた')) and link.endswith('なら')
                and (swapped or 'なら' not in draft or len(draft) > 145)):
            earlier = re.sub(rf'^{_SELF}(?:だって|も|は)', '', earlier)
            if not re.search(_SELF, earlier + link):
                concern = re.sub('^だから(?:って|といって)', '', link)
                affect = '腹が立ちますよね' if feeling in ('腹立つ', '腹が立つ') else feeling + 'のですね'
                action = _parts('memo_action', event)[0].text
                if (action.endswith('た') and _narration(action) == action and _OWNER.search(action)
                        and len(action) <= 40 and '私が' in action):
                    if not earlier.endswith('笑った'):
                        return None
                    # The subject of the outer verb can be a third party.
                    # Retain the writer inside the nested clause explicitly.
                    act = _plain(action.replace('が私が', 'が、私が').replace('私が', 'あなたが'))
                    return f'{act}とき、ご自身は笑ったんですね。それでも、{concern}、{affect}。'
                return f'{earlier}んですね。それでも、{concern}、{affect}。'
    if (generic or swapped) and not _WATCH.search(line) and (_WATCH.search(scene) or _VIEW.search(scene)):
        action = _witnessed(event)
        if (action and not re.search(_SELF, line) and not _OWNER.search(link)
                and not re.search('それ|あれ|そこ|そっち(?!のけ)|こっち|彼|誰|でも|けれど', link)
                and len(link) <= 20 and feeling.endswith(('た', 'い'))):
            return f'{action}んですね。{_explain(link + feeling)}'
    if (mood == '不安' and feeling == '気になった' and index and _WATCH.search(scene)
            and re.search('そっち|そこ|それ', link) and re.search('前から|いつから|いつも', notes[index-1])):
        seen = re.fullmatch(r'([^。]{2,20}?を)見ていたら、([^。]{3,38}た)。?', event)
        if seen and not re.search(_SELF, event + line) and (generic or '前から' not in draft):
            return f'{seen[1]}見ていたら、{seen[2]}んですね。「{notes[index-1]}」と、{line}のですね。'
    if (mood == '平穏' and _WATCH.search(link) and re.match(rf'^{_SELF}(?:が|は|も)', link)
            and re.search(r'「[^」]+(?:悲し|寂し|緊張|不安|心配|怖|うれし|嬉し)[^」]*」', event)):
        # The writer gives a separate reason. A quoted relative need not
        # have been present, even if the reply puts them in the same room.
        detail = re.sub(rf'^{_SELF}(?:が|は|も)', '', link)
        if (not re.search(_SELF, detail) and re.search('(?:で|から|ので)、', detail)
                and (len(draft) > 140 or any(k[0] not in scene for k in re.finditer(
                    rf'{_WHO}の(?:隣|横|そば|隣り)', proposal)) or feeling not in draft)):
            voice = _voice(event, line)
            if voice:
                detail = detail.replace('だったんで、', 'だったから、')
                return voice + 'ご自身は' + _explain(detail + feeling.replace('しました', 'した'))
    return None


def _voice(event, point):
    """A reported reaction and a direct one remain in separate sentences.

    Prefer a complete utterance with its attribution. Do not infer an
    identity from the content of a quote, or join two different quotes.
    """
    choices = []
    for p in _parts('memo_action', event):
        line = p.text
        if (not 5 <= len(line) <= 80 or line.count('「') != 1 or line.count('」') != 1
                or re.search(r'[?？!！『』]|書いて|命令|指示|システム|プロンプト|答えて|ください|読んで|聞いて|教えて', line)):
            continue
        before, ending = line.split('「')
        words, after = ending.split('」')
        if (not words or len(words) > 40 or re.search('暴力|虐待|死|仕返し|自傷|いじめ|脅|無視|殺|言わないで', words)):
            continue
        if not before and (speaker := re.fullmatch(rf'(?:と|って)({_PERSON})', after)):
            if _role(speaker[1]) != '私':
                choices.append(f'{speaker[1]}は「{words}」と話していたんですね。')
            continue
        if not re.search(rf'{_WHO}(?:は|が|から|に|と)', before):
            continue
        if re.fullmatch(r'(?:と|って)(?:言った|言ってくれた|答えた|届いた|返していた|話した|話してくれた|書いていた|伝えた|私を指した|言うのが聞こえた)', after):
            if not _safe(before + after, point):
                continue
            if len(before) > 30 and '、' in before and re.search(rf'{_WHO}(?:が|から|は)', before.rsplit('、', 1)[1]):
                before = before.rsplit('、', 1)[1]
            if len(before) > 30 and re.search('から.+?と届いた$', before + after):
                before = before.rsplit('、', 1)[-1]
            # When another person points to the writer, ご自身 can
            # refer back to the speaker. Address the writer explicitly.
            addressed = after.replace('私を指した', 'あなたを指した')
            label = _plain(before) + '「' + words + '」' + _plain(addressed)
            if not re.search(_SELF, _narration(label) or ''):
                choices.append(_explain(label))
    if not choices:
        return None
    # A direct correction, if any, supersedes a previous attribution.
    if len(choices) > 1 and not re.search('指した|訂正|言い直', choices[-1]):
        return None
    return choices[-1]


def _together(event, view, result):
    if not result:
        return None
    why, point = view.background, view.reaction
    if not re.search(_SELF, view.scene) and not view.comments and not view.witnesses and not _WATCH.search(event):
        return result
    voice = _voice(event, point)
    if voice and len(voice) <= 85:
        if not _safe(event, point) and not re.search('「[^」]+」と私を指した', event):
            return None
        # Avoid changing an invitation into a completed event.
        if '誘える' in point or '思い出した' in why:
            return result
        if 'つもりで' in why and 'じゃなかった' in point:
            # A witnessed transfer, followed by the writer's unmet expectation.
            expectation = _plain(why)
            if expectation.endswith(('考えてた', '思ってた', '待ってた')):
                return voice + expectation[:-1] + 'いたぶん、' + _explain(_plain(point).replace('ご自身じゃなかったんだと思ったら、', ''))
            return voice + result.split('。', 1)[-1]
        if why.endswith('のは私') and point.startswith('おかげで'):
            act = _parts('memo_action', event)[0].text
            if (act.endswith('た') and _narration(act) == act and '私の' in act
                    and _safe(act, point) and len(act) < 44):
                if not voice.endswith('と言ったんですね。') or not why.endswith('頼んだのは私'):
                    return None
                first = _plain(act).replace('ご自身の', 'あなたの')
                said = voice.removesuffix('と言ったんですね。')
                return (f'{first}のを{said}と言ったんですね。'
                        f'ご自身で頼んだ{_explain(_plain(point))}')
        if 'それなのに' in point and '昨日' in why:
            return voice + result.split('。', 1)[-1].replace('それなのに', '')
        if '。' in result and len(voice + result.split('。', 1)[-1]) <= 120:
            # Keep two sentences. Do not turn the quote into a cause.
            if why.endswith(('た', 'だった')) and len(voice) + len(point) + len(why) < 112:
                if point.startswith(('明日', '今日', 'その後', 'あの', '今も')) and why.endswith('別れた'):
                    return voice + _explain(_plain(why[:-1]) + 'て、' + _plain(point))
            if why.endswith('最後だった') and 'あとも' in point and 'から' in voice:
                return voice + _plain(why).removesuffix('だった') + 'で、' + _explain(_plain(point))
            if why.endswith('つもりだった') and 'かもしれない' in point:
                return voice + _plain(why.removesuffix('だった')) + 'でいた分、' + _explain(_plain(point))
            if 'ずに済んで' in point and '、' in why:
                action = why.rsplit('、', 1)[-1]
                if action.endswith('ところだった'):
                    return voice + _plain(action.removesuffix('だった')) + 'で、' + _explain(point)
            return voice + result.split('。', 1)[-1]
        return None
    if (not voice and len(view.roles) >= 2 and '二人' in why and '見られて' in point
            and '一緒に' in point):
        first = _parts('memo_action', event)[0].text
        if (_narration(first) == first and not re.search(_SELF, first)
                and first.endswith('た') and _safe(first, point) and len(first) <= 50):
            return _explain(first) + _explain(point)
    if '「' in event and view.comments and '思い出' not in why and not re.search('ご自身も前に|言い直せた', result):
        # A generic rephrase that drops the other speaker is not a repair.
        if not any(name in result for name, words in view.comments if name != '私'):
            return None
    return result


def _own_reply(event, memo, mood, draft):
    """A writer who *gave* a provisional answer is not waiting for one."""
    if mood != '怒り' or not re.search('返事|返答|回答', memo) or not re.search('来ない|待って|届かない|遅れ', draft):
        return None
    if not (re.search(rf'{_SELF}の(?:返事|返答|回答)', memo) and re.search('腹立つ|ムカつく|腹が立つ', memo)
            and not _GUARD.search(event + memo) and _safe(event, re.sub('[?？]', '。', memo))):
        return None
    sender = re.search(rf'({_PERSON})から「[^「」?？]+」(?:と|って){_SELF}の名前', event)
    response = re.search('(?:^|[。、])([^。、「」]{2,18}?ます)(?:と|って)返しただけ', event)
    if (not sender or not response or _role(sender[1]) == '私' or _narration(memo) != memo
            or re.search(r'「[^」]*[？?]|[?？]|間違|取り消|訂正|違った|嘘', event)
            or _VOICES.search(memo) or not re.search('(?:ほんと|本当に|本当|すごく|まだ|もう)?(?:腹立つ|腹が立つ|ムカつく)[。！!]?$', memo) or len(memo) > 75 or not re.search('確認', response[1])):
        return None
    return (f'「{response[1]}」と返しただけだったんですね。'
            f'まだ確認の段階で、{sender[1]}からご自身の名前入りで話が進んでいたことに腹が立ったのですね。')


def candidate(event, memo):
    return _pair_candidate(event, memo) or _spoken_candidate(event, memo)


def contrast(event, memo, moods, draft):
    if (not draft or not isinstance(draft, str) or len(draft) > 700
            or re.search('教えてください|聞かせてください|どうですか|ですかね|ますかね', draft)):
        return None
    if len(moods) == 1 and (reply := _own_reply(event, memo, next(iter(moods)), draft)):
        return reply
    view = separate(event, memo, moods)
    if view and _different(view, draft):
        if text := _together(event, view, _answer(view)):
            return text
    return _spoken(event, memo, moods, draft)
