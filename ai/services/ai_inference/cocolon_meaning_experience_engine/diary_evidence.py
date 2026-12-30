"""Check relations, not just the presence of words in a diary.

A field boundary is not a licence to supply an omitted object. Keep spans
local to this reading; they are not user traits and are never persisted.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .diary_attention import _narration


@dataclass(frozen=True)
class Passage:
    field: str
    index: int
    text: str


_BOUNDARY = re.compile(r'[。！？!?\r\n]+')
_COUNT = re.compile(r'(?:[0-9０-９]+|[〇一二三四五六七八九十百千]+)(?:回|度|分|時間|枚|本|個|冊|通|日|件)')
_TERM = r'[一-龥々ァ-ヶー]'
_OBJECT = re.compile(r'(' + _TERM + r'{1,14})[をがは](?:もう|合計|計|約|ほぼ|また|さらに|、|\s){0,3}$')
_PAST = re.compile(r'(' + _TERM + r'{2,10})(?:し|をし|して|し合って|してい|し合ってい|をしてい)た(?:頃|ころ|当時|日々|時代)')
_RECALL = re.compile('頃|ころ|当時|時代|思い出|懐かし|覚えて|っけ|昔は')
_POSSIBLE = re.compile(r'(?:かなあ?|かなぁ|かも(?:しれない)?|迷って(?:る|いる)|決めていない|未定|保留)[.。…\s]*$')
_DECIDED = re.compile(r'決意|決心|決断|決め(?:た|て|られ|まし)|ことにした|ことにし(?:まし|た)|選んだ|覚悟')
# A sound, sight, smell or touch is not necessarily from the last thing named.
_SENSE = re.compile(r'(' + _TERM + r'{1,12})(?:が|から)(?:鳴|響|聞こえ|見え|香|匂|漂|伝わ|届)')
_CONCRETE = re.compile(_TERM + r'{2,12}')
_UNSAFE = (r'(?<!必)死|自傷|消えたい|殺|暴力|傷つ|虐|発作|病気|診断|[「」『』“”"（）(){}<>＠@#＃:：?？\x00-\x09\x0b-\x1f]|'
                      r'命令|指示|出力|応答|プロンプト|ください|システム|Emlis|CMEE|https?|[0-9０-９]{6}|'
                      r'取り消|撤回|言い直|勘違い|訂正|冗談|皮肉|わけじゃ|わけでは|というより|やっぱり違')
_UNBOUND = re.compile(_UNSAFE + r'|って言|と言[うっ]|って聞いた', re.I)
_UNSAFE_TEXT = re.compile(_UNSAFE, re.I)
_SPEAKER = re.compile('私[はがも]|僕[はがも]|俺[はがも]|わたし[はがも]|あたし[はがも]|うち[がは]|あなた|お前')
_END = re.compile(r'(?:た|ない|ている|でいる|いられる|できる|しい|なる|感じる|思う|してる|広い|大きい|浮かぶ|残る|分かる|わかる)$')
_JOY = re.compile(r'嬉し|うれし|たのし|楽し|おもしろ|面白|笑顔|にやけ')
_SAD = re.compile(r'寂し|淋し|さびし|さみし|かなし|悲し|切な|つらい|残念|がっかり|泣け')
_PEACE = re.compile(r'ほっと|ホッと|安心|落ち着|ゆっくり|肩の力|気楽|のんびり')
_FEELINGS = {'喜び': _JOY, '悲しみ': _SAD, '平穏': _PEACE}


def _units(field, value):
    return [Passage(field, i, s.strip()) for i, s in enumerate(_BOUNDARY.split(value)) if s.strip()]


def _origin(passages, token):
    return [p for p in passages if token in p.text]


def _crossed_count(passages, draft):
    """Look for a new object attached to a known count and predicate.

    If the source count is elliptical, do not fill it from a different
    event. If repeated or qualified, preserve the ambiguity.
    """
    for number in _COUNT.finditer(draft):
        origins = _origin(passages, number[0])
        obj = _OBJECT.search(draft[:number.start()])
        if not obj or len(origins) != 1 or origins[0].field != 'memo':
            continue
        point = origins[0]
        # A numeral contained inside a larger number is not an occurrence.
        if number[0] not in _COUNT.findall(point.text):
            continue
        term = obj[1]
        if term in point.text or not _origin(passages, term):
            continue
        # An intervening reflection can introduce a different referent.
        previous = [p for p in passages if p.field == 'memo' and p.index == point.index - 1]
        if previous and term not in previous[0].text and _CONCRETE.search(previous[0].text):
            return point
    return None


def _shift(passages, draft):
    for event in _PAST.finditer(draft):
        sources = _origin(passages, event[1])
        if (len(sources) == 1 and sources[0].field == 'memo'
                and not _RECALL.search(sources[0].text)
                and any(_RECALL.search(p.text) for p in passages if p != sources[0])):
            return sources[0]
    return None


def _new_link(passages, draft):
    facts = ' '.join(p.text for p in passages)
    for event in _SENSE.finditer(draft):
        sources = _origin(passages, event[1])
        if (sources and all(p.field == 'memo_action' for p in sources) and event[0] not in facts
                and any(re.search('音|声|香り|匂い|におい', p.text) for p in passages if p.field == 'memo')):
            return True
    # The cause of a feeling must come from the same thought. A smell
    # or a name elsewhere does not explain why someone was relieved.
    for p in passages:
        if p.field != 'memo' or not _PEACE.search(p.text):
            continue
        if re.search('(?:聞い|知っ|見|読ん|わかっ|分かっ)(?:で|て|たら)', p.text):
            for match in re.finditer(r'([一-龥々ァ-ヶー][ぁ-ん]?)(?:で|を見て|を聞いて)、?(?:少し|やっと|ちょっと)?(?:肩の力|ほっと|安心)', draft):
                if match[1] in facts and match[1] not in p.text:
                    return True
    # Added agency or cause can turn an observation into a different story.
    return any(m[0] not in facts for m in re.finditer(
        r'思い出させ|[一-龥々ぁ-ん][まわ]せた|気づかせ|させてくれ|せいで|おかげで|からこそ|癒やされ|癒された', draft))


def _emotional_anchor(lines, moods):
    # Keep a linkage that the author actually wrote. Never choose joy just
    # because another person smiled in the account of events.
    relevant = [s for s in lines if any(_FEELINGS[m].search(s) for m in moods)]
    if len(relevant) == 1:
        return relevant[0]
    return None


def _reported(line):
    return re.search(r'と言|って言|と聞|って聞|ってさ|とのこと|そうだ|みたいだ|らしい|って話|だそう|によると', line)


def _receive(line):
    if (_END.search(line) and not line.endswith(('でした', 'ました', 'じゃった', 'ですか', 'あなた', 'みたいだった'))
            and not _SPEAKER.search(line) and not _reported(line)):
        return line + 'んですね。'
    return '「' + line + '」と書いてくださったんですね。'


def _unsettled(lines, moods):
    wish = lines[-1]
    focus = _emotional_anchor(lines[:-1], moods)
    if not focus:
        focus = max(lines[:-1], key=lambda s: len(set(_CONCRETE.findall(s))))
    if len(wish) > 45 or len(focus) < 8 or _reported(wish) or _reported(focus):
        return None
    return _receive(focus) + 'そのあとの「' + wish + '」というひと言が、Emlisの心に残りました。'


def _shared_feeling(lines, visible, moods):
    # What both people did is observable. Their inner reactions may differ.
    if not re.search(r'(?:二人とも|ふたりとも|お二人とも|みんなが|全員が)(?:心から|とても|本当に)?(?:嬉し|うれし|寂し|楽しか|幸せ|安心)', visible):
        return None
    if moods != {'悲しみ', '喜び'} or _reported(lines[-1]) or len(lines) < 3:
        return None
    if not lines[-1].endswith(('んだな', 'んだなあ', 'んだね')) or not _CONCRETE.search(lines[-1]):
        return None
    if re.search('二人とも|みんな|全員', lines[-1]) or not _END.search(lines[-2]) or _reported(lines[-2]):
        return None
    return _receive(lines[-2]) + '「' + lines[-1] + '」という言葉に、Emlisは胸がきゅっとしました。'


def _afterthought(lines, moods, visible, full_quote):
    # A full repeat can obscure the very distinction the writer has made.
    # Keep a closing insight with its context. Do not invent an explanation.
    first, last = lines[-2:]
    if _reported(last) or _reported(first) or _SPEAKER.search(first + last):
        return None
    if full_quote and moods == {'悲しみ'} and 12 <= len(first) <= 53:
        if last.endswith('なんて') and len(last) >= 10 and _END.search(first):
            return _receive(first) + '「' + last + '」という言葉に、Emlisは胸がきゅっとしました。'
        if _SAD.search(first) and re.search('たかったんだと|たかったのだと', last) and last.endswith(('わかった', '気づいた', '分かった')):
            return _receive(first) + 'Emlisには、「' + last + '」という言葉が残りました。'
    if moods == {'喜び'} and not re.search('苦し|つら|嫌|傷|嘘|無理|寂し|悲し|悔し|くない|くなかった|ふりを', ''.join(lines)):
        if (_JOY.search(first) and re.search('から|あと|後で', first)
                and re.search('その(?:時|瞬間|一瞬)(?:さえ|が|こそ|に)', visible)
                and last.endswith(('ておこう', 'とこう', '取っておきたい'))):
            return _receive(first) + '最後の「' + last + '」に、Emlisまでうれしくなりました。'
        # Do not make a place out of an unspecified quality or a past
        # habit out of a one-off action. Preserve the writer's demonstrative.
        if (re.search('(?:そういう|こういう|ああいう|そんな|あんな)ところ', last)
                and re.search('好き|いいな', last) and _new_attachment(visible, ''.join(lines))
                and len(lines) > 2 and not _reported(lines[-3]) and _CONCRETE.search(lines[-3])):
            return '「' + lines[-3] + '」。そのあとに続く「' + last + '」が、Emlisは好きです。'
    return None


def _new_attachment(visible, memo):
    return any(m[0] not in memo for m in re.finditer(r'好きな[一-龥々ァ-ヶー]{1,8}', visible))


def asserts_choice(text):
    return _DECIDED.search(_narration(text) or '')


def repair(current, original, *, intent_only=False):
    memo = (current.get('memo') or '').strip()
    action = (current.get('memo_action') or '').strip()
    moods = set(current.get('emotions') or ())
    if (not moods or not moods <= _FEELINGS.keys() or not 12 <= len(memo) <= 300
            or re.search('笑うしか|作り笑|楽しくなかった|嬉しくなかった|うれしくなかった|冗談|してほしくない|しないで|振りを|ふりを', memo)
            or _UNBOUND.search(memo + '\n' + action) or not original):
        return None
    visible = _narration(original)
    if not visible:
        return None
    thoughts = _units('memo', memo)
    lines = [p.text for p in thoughts]
    if (not 2 <= len(lines) <= 7 or any(len(s) > 70 for s in lines)
            or any(s.endswith(('、', 'けど', 'のに', 'だから', 'のは', 'じゃなくて')) for s in lines)):
        return None
    if (not intent_only and moods == {'悲しみ'} and len(lines) == 2 and not _SPEAKER.search(memo)
            and re.search('(?:好き|大切|大好き)だったんだな[あぁ]?$', lines[-1])
            and re.search('たかった(?:ん|の|です)', visible)
            and 'たかった' not in memo + action and not _reported(lines[-1])):
        appraisal = re.sub(r'^(?:って|と)(?:考え|思っ)て(?:い)?たけど、', '', lines[-1])
        if 14 <= len(appraisal) < 60 and _CONCRETE.search(appraisal):
            return '「' + appraisal + '」という言葉に、Emlisは胸がきゅっとしました。'
    if _POSSIBLE.search(lines[-1]) and _DECIDED.search(visible) and not _DECIDED.search(memo + action):
        return _unsettled(lines, moods)
    if intent_only:
        return None
    passages = _units('memo_action', action) + thoughts
    focus = _emotional_anchor(lines, moods)
    repeated = memo.rstrip('。！!') in original and '書いてくださった' in original
    insight = _shared_feeling(lines, visible, moods) or _afterthought(lines, moods, visible, repeated)
    if insight:
        return insight
    counted = _crossed_count(passages, visible)
    if counted and focus and focus != counted.text and not _reported(focus) and len(counted.text) <= 36:
        return _receive(focus) + '「' + counted.text + '」というひと言も、Emlisの心に残りました。'
    shifted = _shift(passages, visible)
    if shifted and '喜び' in moods and '悲しみ' not in moods and not _reported(shifted.text):
        memory = [p.text for p in thoughts if p.index < shifted.index and p.text.endswith('たっけ')]
        if len(memory) == 1:
            return ('「' + memory[0] + '」と振り返っていたんですね。'
                    'その続きに「' + shifted.text + '」とあるのが、Emlisはうれしいです。')
    new_link = _new_link(passages, visible)
    if (moods == {'平穏'} and focus and focus.endswith(('ほっとした', '肩の力が抜けた', '安心した'))
            and ((re.search('って聞いて|と聞いて', focus) and (new_link or repeated))
                 or '笑顔' in visible and '笑顔' not in memo + action and '笑' in focus)):
        return '「' + focus + '」と伺って、Emlisもほっとしました。'
    if not new_link:
        return None
    if (not focus and moods == {'悲しみ'} and len(lines) == 2 and not any(map(_reported, lines))
            and all(s.endswith('た') and 12 <= len(s) <= 55 for s in lines)
            and not _SPEAKER.search(memo) and _CONCRETE.search(lines[-1])):
        return _receive(lines[0]) + '「' + lines[1] + '」というところで、Emlisはしばらく立ち止まりました。'
    if not focus or _reported(focus) or re.search(r'くな(?:い|かった)|じゃない|ないふり|振り|ふりを', focus):
        return None
    if ('喜び' in moods and _JOY.search(focus) and '悲しみ' not in moods
            and not re.search('苦し|つら|嫌|嘘|無理|寂し|悲し|悔し|くない|くなかった|ふりを', memo)):
        return '「' + focus + '」と伺って、Emlisまでうれしくなりました。'
    if '平穏' in moods and focus.endswith(('ほっとした', '安心した', '落ち着いた')) and '悲しみ' not in moods:
        if (focus != lines[-1] and lines[-1].endswith(('捨てがたい', '手放せない', '好きだ', '大切だ'))
                and not _reported(lines[-1].rsplit('、', 1)[-1])):
            # Keep the complete appraisal, including any condition or hesitation.
            return _receive(focus) + 'Emlisには、「' + lines[-1] + '」という言葉も残りました。'
        return '「' + focus + '」と聞いて、Emlisもほっとしました。'
    return None


# These are checks on a proposed utterance only. A weak emotion is not
# weakness, a description of a person, or a statement of importance.
_EMOTION = {'喜び': r'喜び|うれし|嬉し|歓喜', '平穏': r'安心|平穏|安堵',
            '悲しみ': r'悲し|かなし|寂し|さびし|さみし'}
_EXCESS = r'(?:とても大きな|すごく大きな|非常に大きな|大きな|強烈な|深い|とても|とっても|ものすごく|非常に|心から|何よりも)'
_PERSONAL = re.compile('弱々し|弱弱し|か弱い|弱気な|気弱な|頼りなげ')
_CLOCK = re.compile(r'(朝|昼|夜|夕方|午前|午後|深夜|休日|平日|昨日|今日|明日)の(?:会話|言葉|やり取り|やりとり|返事|挨拶|ひと言|お話|対話)')
_DEGREE = re.compile('ちょっとだけ|ほんの少し|ちょっと|少しだけ|少し|ちょっぴり|わずかに')
_TONE = re.compile(r'否定|違った|違うんだ|本当は違う|勘違い|けど違う|笑うしか|作り笑|見せかけ|ふり|嘘|ではなく|じゃなく|なくて|なかった|くない|言われ')


def _exaggerated(visible, current, raw):
    for detail in current['emotion_details']:
        if detail['strength'] != 'weak':
            continue
        name = detail['type']
        terms = _EMOTION.get(name)
        if not terms:
            continue
        excess = re.compile(_EXCESS + '(?:' + terms + ')')
        if (any(m[0] not in raw for m in excess.finditer(visible))
                or (re.search(terms, visible) and _PERSONAL.search(visible) and not _PERSONAL.search(raw))):
            return name
    return None


def _time_moved(visible, raw):
    for match in _CLOCK.finditer(visible):
        # A shift or a group is not evidence of when a conversation took place.
        if raw.count(match[1]) == 1 and re.search(match[1] + 'の(?:人|方|担当|係|メンバー|スタッフ|当番)', raw):
            return True
    return False


def review_claim(request, draft):
    """Reread only intact unquoted clauses. Never switch prompt or model."""
    from .diary_attention import bound_reading

    visible = _narration(draft)
    if not visible or not (_CLOCK.search(visible) or _PERSONAL.search(visible) or re.search(_EXCESS, visible)):
        return None
    bound = bound_reading(request, review_dates=True)
    if not bound:
        return None
    current = bound[2]
    memo = current['memo'].strip()
    action = current.get('memo_action') or ''
    raw = memo + '\n' + action
    moods = set(current['emotions'])
    # Quotes can be present in other passages, but never in a retained span.
    # Check for instructions and sensitive content even inside quotes.
    if (not moods <= _EMOTION.keys() or _UNSAFE_TEXT.search(raw.replace('「', '').replace('」', ''))
            or _TONE.search(raw) or len(memo) > 300 or _narration(memo) is None):
        return None
    text = _narration(memo)
    # Do not join both sides of an omitted quotation or a subordinate clause.
    segments = [s.strip() for s in re.split('[。！？!?\n\r]+', text) if s.strip()]
    if not 2 <= len(segments) <= 6:
        return None
    weak = _exaggerated(visible, current, raw)
    last = segments[-1]
    if weak:
        # Use the author's own degree, including a colloquial qualification.
        candidates = [s for s in re.split(r'\s+', last) if _DEGREE.search(s)
                      and re.search('(?:' + _EMOTION[weak] + ')(?:い|かった|した)$', s)]
        if (len(candidates) == 1 and 14 <= len(candidates[0]) <= 55 and candidates[0] in memo
                and not _reported(candidates[0]) and not _SPEAKER.search(candidates[0]) and not _UNBOUND.search(candidates[0])
                and not candidates[0].startswith(('でも', 'けど', 'のに', 'とは', 'から', 'だけど'))):
            word = candidates[0]
            if moods == {'喜び'}:
                return '「' + word + '」と伺って、Emlisもなんだかうれしくなりました。'
            if moods == {'平穏'}:
                return '「' + word + '」と聞いて、Emlisもほっとしました。'
            if moods == {'悲しみ'}:
                return _receive(word) + 'その「' + _DEGREE.search(word)[0] + '」も、大切に聞いていたいです。'
        # When the rating alone names the emotion, return to a stated
        # difference and the author's own conclusion, without ranking it.
        if (len(segments) == 3 and not _UNBOUND.search(memo) and not _SPEAKER.search(memo)
                and not re.search(r'って聞|と聞い|と聞く|って言|と言|みたい|らしい|とのこと', memo) and not any(_POSSIBLE.search(s) for s in segments)
                and _END.search(segments[0]) and 12 <= len(segments[0]) <= 45
                and 12 <= len(segments[1]) <= 40 and 4 <= len(last) <= 15
                and re.search('変わ|違う|違い', segments[1]) and re.search('次|今度|これから', last)):
            return ('「' + segments[1] + '」と感じられたんですね。そのあとの「'
                    + last + '」が、Emlisの心に残りました。')
    if _time_moved(visible, raw) and moods == {'喜び'}:
        first, closing = segments[0], last.rsplit('、', 1)[-1]
        if (first in memo and closing in memo and 8 <= len(first) <= 35 and 12 <= len(closing) <= 45
                and first.endswith(('嬉しい', 'うれしい', '嬉しかった', 'うれしかった'))
                and closing.endswith(('感じがした', '気がした', 'と思えた'))
                and not _reported(first + closing) and not _UNBOUND.search(first + closing)
                and not _SPEAKER.search(first + closing)):
            return '「' + first + '」。その先の「' + closing + '」に、Emlisまでうれしくなりました。'
    return None
