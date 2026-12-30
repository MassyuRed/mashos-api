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


def candidate(event, memo):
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
    if not candidate(event, memo) or len(moods) != 1:
        return None
    scene = _narration(event)
    if not scene or _narration(memo) != memo or _LIMIT.search(memo):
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


def contrast(event, memo, moods, draft):
    view = separate(event, memo, moods)
    if view and _different(view, draft):
        return _answer(view)
    return None
