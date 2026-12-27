"""Question wording from an admitted scene and the writer's own reaction.

The choice of target and evidence stays with emlis_question. A historical
prompt can be reconstructed for comparisons, never to reword a stored turn.
"""
from __future__ import annotations

import re


_LEGACY_RECEIVED = re.compile(r'「([^「」。！？\r\n]{1,80})」は、あなたにはどんな意味として届きましたか。')
_LEGACY_BACKGROUND = 'という気持ちについて、何か思い当たることはありますか？'
BACKGROUND = 'という気持ちが生まれたきっかけに、何か心当たりはありますか？'
_DEGREE = r'(?:あまり|少し|ちょっと|まだ|全然|とても|本当に|かなり)?'
_NOUN = {'嬉し': '嬉しさ', 'うれし': 'うれしさ', '楽し': '楽しさ', '寂し': '寂しさ', 'さびし': 'さびしさ',
         'さみし': 'さみしさ', '悲し': '悲しさ', '苦し': '苦しさ', 'つら': 'つらさ', '辛': '辛さ',
         '怖': '怖さ', 'こわ': 'こわさ', '不安': '不安', '緊張': '緊張'}
# Keep the incoming verb intact, including a polite or first-person source.
# Never append とき directly to a polite past or speak as the writer.
_OCCASION = re.compile(
    r'(?:「(?P<quoted>[^「」。！？\r\n]{1,48})」という場面で|'
    r'(?P<event>[^「」。！？\r\n]{1,48}?)(?:とき|直後|瞬間|あと|途端))、'
    rf'(?:どんなことに{_DEGREE}(?:{"|".join(_NOUN.values())})を感じ(?:ました|ています)か？'
    r'|[^「」。！？\r\n]{1,40}理由に、何か心当たりはありますか？'
    r'|ご自身の気持ちに影響したのは、どんなことですか？)')


def received_prompt(event, reaction):
    """Only realize a feeling when the caller bound it to this event."""
    when = 'とき'
    if reaction:
        moment = re.match(r'(直後|あと|後|瞬間|途端)', reaction[0])
        if moment:
            when = 'あと' if moment[1] == '後' else moment[1]
    prefix = (f'「{event}」という場面で' if event.endswith('ました')
              or re.match(r'^(?:私|わたし|僕|ぼく|俺|おれ|自分)(?:は|が|の)', event) else event + when)
    if reaction:
        stem, ending = reaction['stem'], reaction['ending']
        before = reaction[0][:reaction.start('stem')]
        degree = re.search(_DEGREE + '$', before)[0]
        if stem in _NOUN and not ending.startswith('くな') and degree not in ('あまり', '全然', 'まだ'):
            tense = 'ています' if ending in ('い', 'です', 'だ') else 'ました'
            return f'{prefix}、どんなことに{degree}{_NOUN[stem]}を感じ{tense}か？'
        # Never turn a negated reaction into its opposite (e.g. 嬉しくなかった).
        return f'{prefix}、{degree}{stem}{ending}理由に、何か心当たりはありますか？'
    return f'{prefix}、ご自身の気持ちに影響したのは、どんなことですか？'


_CONVERSATION_DEGREE = r'(?:少し|ちょっと|とても|すごく|かなり|まだ|今も)?'
_CONVERSATION_FOCUS = re.compile(
    r'(?P<scene>[^。！？\r\n]{1,72}?(?:とき|直後|瞬間|という場面で))、'
    rf'(?:どんなことが{_CONVERSATION_DEGREE}(?:不安|心配)(?:です|でした)か？'
    rf'|どんなところに{_CONVERSATION_DEGREE}戸惑(?:いました|っています)か？'
    rf'|{_CONVERSATION_DEGREE}複雑な気持ちになったきっかけは何でしたか？'
    r'|「[^「」\r\n]+」とのことですが、きっかけに心当たりはありますか？)')


def conversation_prompt(occasion, reaction, *, specific=False):
    """Do not echo そのとき after the event has already supplied the time."""
    text = re.sub(r'^(?:その(?:とき|時|直後|瞬間)(?:には|は|に)?[、，,]?)?'
                  r'(?:(?:私|わたし|僕|ぼく|自分)は[、，,]?)?', '', reaction)
    if specific:
        feeling = re.fullmatch(
            rf'({_CONVERSATION_DEGREE})(寂し|さびし|さみし|悲し|怖|こわ|苦し|つら|辛)(かった|い)(?:んです|です)?', text)
        if feeling:
            tense = 'ました' if feeling[3] == 'かった' else 'ています'
            return f'{occasion}、どんなことに{feeling[1]}{_NOUN[feeling[2]]}を感じ{tense}か？'
        tension = re.fullmatch(rf'({_CONVERSATION_DEGREE})緊張(?:した|しました)', text)
        if tension:
            return f'{occasion}、どんなことに{tension[1]}緊張しましたか？'
    match = re.fullmatch(rf'({_CONVERSATION_DEGREE})(不安|心配|複雑|戸惑)(.*)', text)
    if match:
        degree, feeling, ending = match.groups()
        if feeling == '戸惑':
            tense = 'っています' if ending.startswith('って') else 'いました'
            return f'{occasion}、どんなところに{degree}戸惑{tense}か？'
        if feeling == '複雑':
            return f'{occasion}、{degree}複雑な気持ちになったきっかけは何でしたか？'
        tense = 'です' if ending in ('です', 'だ', '') else 'でした'
        return f'{occasion}、どんなことが{degree}{feeling}{tense}か？'
    return f'{occasion}、「{text}」とのことですが、きっかけに心当たりはありますか？'


def quoted_prompt(quote, verb, reaction, link):
    """Keep quoted words separate from the writer's response to them."""
    focus = re.fullmatch(
        r'(?:その(?:言葉|一言)(?:が|は)[、，,]?|その(?:とき|時|直後|瞬間)[、，,]?)?'
        r'(まだ|ずっと|今も|少し|なぜか|なんとなく)?(引っかか|気にな)(った|りました|っている|っています)', reaction)
    if focus:
        degree, feeling, ending = focus.groups()
        tense = 'っています' if ending.startswith('って') else 'りました'
        modifier = '、' + degree if degree and degree not in {'なぜか', 'なんとなく'} else ''
        return f'「{quote}」という言葉のどんなところが{modifier}{feeling}{tense}か？'
    moment = re.match(r'その(直後|瞬間)', reaction)
    when = moment[1] if moment else link if link in {'直後', '瞬間'} else 'とき'
    return conversation_prompt(f'「{quote}」と{verb}た{when}', reaction)


def received_question_event(prompt: str) -> str | None:
    """Extract the authored event only from a previously bound question."""
    if not prompt:
        return None
    old = _LEGACY_RECEIVED.fullmatch(prompt)
    if old:
        return old[1]
    current = _OCCASION.fullmatch(prompt)
    if current:
        return current['event'] or current['quoted']
    return None


def feeling_prompt(match):
    if 'occasion' in match.groupdict():
        from .observation_focus import occasion_prompt
        return occasion_prompt(match)
    adjective, noun = match['adjective'], match['nominal']
    if adjective:
        return f'どんなことが{adjective}ですか？'
    if noun == '不安':
        return 'どんなことが不安でしたか？' if match['past'] else 'どんなことが不安ですか？'
    tense = 'ました' if match['past'] else 'ています'
    return f'どんなことに{noun}を感じ{tense}か？'


def legacy_question_prompt(prompt: str) -> str:
    """Compare an already bound question with the exact previous version."""
    # Keep task, speaker and reply separate. These are only the previous
    # wordings of the same target, never a match between two new tasks.
    if match := re.fullmatch(r'[^、。！？]+相談を(?:受け|聞い)た際、((?:助言|アドバイス|提案)[^。！？]+)のはどうしてですか？', prompt):
        return f'そのとき、{match[1]}のはどうしてですか？'
    if match := re.fullmatch(r'[^「」。！？\n]+を((?:引き受ける|引き受けない|断る)[^。！？\n]+)ときの決め手は何でしたか？', prompt):
        return f'{match[1]}決め手は何でしたか？'
    if match := re.fullmatch(r'[^「」。！？\n]+を頼まれたとき、(.+)のはどうしてですか？', prompt):
        return f'{match[1]}とき、何が決め手になりましたか？'
    if re.fullmatch(r'職場で別の人から.+を頼まれたら、何を基準に返事を決めますか？', prompt):
        return '職場で別の人から同じことを頼まれたら、どんなふうに返事を決めますか？'
    if match := re.fullmatch(r'もし(.+?)から.+を頼まれて、先約と重なっていたら、どう返事をしますか？', prompt):
        return f'もし{match[1]}から同じことを頼まれて、先約と重なっていたら、どう返事をしますか？'
    if re.fullmatch(r'.+を頼まれて予定を確かめるとき、返事を決めるうえで何を大切にしていますか？', prompt):
        return '予定を確かめるとき、何を大切にしていますか？'
    if re.fullmatch(r'仕事で.+を頼まれたとき、どんな事情があれば返事が変わりそうですか？', prompt):
        return '仕事の依頼でも、どんなときに返事が変わりますか？'
    if match := re.fullmatch(r'(.+)のお誘いに、今回とは違う返事をするとしたら、どんなときですか？', prompt):
        return f'{match[1]}に誘われたら、どんなときに判断が変わりそうですか？'
    if match := re.fullmatch(r'「(.+)」とのことですが、誘いに応じるかどうかを決めるとき、何を大切にしていますか？', prompt):
        return f'「{match[1]}」というお話で、特に大切にしていることは何ですか？'
    event = received_question_event(prompt)
    if event:
        return f'「{event}」は、あなたにはどんな意味として届きましたか。'
    if match := re.fullmatch(r'「(.+)」と感じたとき、何かできたらよかったと思うことはありましたか？', prompt):
        return (f'「{match[1]}」は、やりたかったことには手が届かなかった、ということでしょうか。'
                '違っていたら、その意味を教えてください。')
    if prompt.endswith(BACKGROUND):
        return prompt.removesuffix(BACKGROUND) + _LEGACY_BACKGROUND
    if match := re.fullmatch(r'どんなことが((?:つら|辛|しんど|苦し|悲し|怖|こわ|寂し|さびし|さみし|嬉し|うれし)(?:かった|い))ですか？', prompt):
        return f'なにが{match[1]}んですか？'
    if match := re.fullmatch(r'どんなことが不安(です|でした)か？', prompt):
        return 'なにが不安だったんですか？' if match[1] == 'でした' else 'なにが不安なんですか？'
    if match := re.fullmatch(r'どんなことに(安心|幸せ)を感じ(ました|ています)か？', prompt):
        return f'なにが{match[1]}{"だった" if match[2] == "ました" else "な"}んですか？'
    if match := _CONVERSATION_FOCUS.fullmatch(prompt):
        if quote := re.fullmatch(r'「([^「」]+)」と(?:言われ|伝えられ|声をかけられ)た(?:とき|直後|瞬間)', match[1]):
            return f'「{quote[1]}」という言葉を、どう受け取りましたか？'
        return f'{match[1]}、どんなことが心に残りましたか？'
    if match := re.fullmatch(r'「([^「」]+)」という言葉のどんなところが.+か？', prompt):
        return f'「{match[1]}」という言葉を、どう受け取りましたか？'
    if match := re.fullmatch(r'「(.+)」と書かれていますが、(?:そう感じた|そうした)きっかけに心当たりはありますか？', prompt):
        return f'「{match[1]}」という場面で、理由として思い当たることはありますか。'
    if re.fullmatch(r'「.+」と決めたのは、どんな理由からですか？', prompt):
        return 'そう決めたのは、どんな理由からですか？'
    if re.fullmatch(r'「.+」という選択を変えるとしたら、どんなときですか？', prompt):
        return '別の選択をするとしたら、どんなときですか？'
    if re.fullmatch(r'「.+」という選び方で、特に大切にしていることは何ですか？', prompt):
        return 'その選び方で、特に大切にしていることは何ですか？'
    if re.fullmatch(r'「.+」と判断するうえで、何を大切にしていますか？', prompt):
        return 'そう判断するとき、何を大切にしていますか？'
    if re.fullmatch(r'「.+」とのことですが、仕事の依頼だったことも関係していましたか？', prompt):
        return '仕事の依頼だったことも、そう考えた理由の一つですか？'
    return prompt


def same_question_prompt(left: str | None, right: str | None) -> bool:
    """Two differing new prompts never match merely because the old form was less precise."""
    if left == right:
        return True
    if not left or not right:
        return False
    return legacy_question_prompt(left) == right or legacy_question_prompt(right) == left
