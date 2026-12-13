"""Final, quotation-aware checks for the words Emlis addresses to the writer."""

from __future__ import annotations

import json
import re

# A quoted line belongs to the person being quoted. Only check the enclosing
# sentence. Keep the original offsets, including punctuation and whitespace.
_SENTENCE = re.compile(r'[^。．.！？!?\r\n]+')
_POLITE = re.compile(
    r'(?:です|ます|でした|ました|ません(?:でした)?|でしょう|ましょう|ください|ございます|'
    r'いただければ幸いです|いたします|おります)(?:ね|よ|よね|なあ|なぁ)?[。!！…・〜～]*$')
_ENDINGS = (
    ('んだろうな', 'のでしょうね'), ('のだろうな', 'のでしょうね'),
    ('のだな', 'のですね'), ('んだな', 'んですね'), ('んだね', 'んですね'),
    ('んだよね', 'んですよね'), ('だよね', 'ですよね'), ('だな', 'ですね'),
    ('だね', 'ですね'), ('だよ', 'ですよ'), ('だった', 'でした'),
    ('のだ', 'のです'), ('そうだ', 'そうです'), ('つもりだ', 'つもりなのですね'),
    ('ている', 'ています'), ('でいる', 'でいます'), ('読める', '読めます'),
    ('思う', '思います'), ('感じる', '感じます'), ('伝わった', '伝わりました'),
    ('ある', 'あります'), ('こと', 'ことですね'), ('だろう', 'でしょう'),
    ('だったね', 'でしたね'), ('かったね', 'かったですね'),
)
# These adjectives are unambiguous in their uninflected form. In particular
# arbitrary past verbs ending in た must not receive a mechanical です suffix.
_ADJECTIVE = re.compile(r'(?:嬉し|うれし|悲し|かなし|寂し|さみし|さびし|つら|辛|苦し|難し|怖|すご|よ)'
                        r'(?:い|かった|くなかった|くない)$')


_EXPERIENCE = re.compile(
    r'(?:思わなかった|思っていた|思った|感じた|分からない|わからない|分からなかった|'
    r'迷っていた|決めた|[^い]たい|[いえしきみっんれ]たかった|んでいた|くれた)$')


def polite_text(text: str) -> str | None:
    from emlis_ai_grounded_observation_plan import _top_level_text

    visible = _top_level_text(text)
    if visible is None:
        return None
    changes = []
    count = 0
    for part in _SENTENCE.finditer(visible):
        line = part[0].rstrip()
        if not line:
            continue
        if line.endswith(('、', '，', ',')):
            if not visible[part.end():].strip():
                return None
            continue
        count += 1
        if _POLITE.search(line):
            continue
        end = part.start() + len(line)
        # A past verb such as 読んだね is not the explanatory ～んだね.
        past = re.search(r'[読選遊飛呼学頼悩]んだ(よね|ね|な|よ|ろうな)?$', line)
        if past:
            changes.append((end - len(past[1] or ''), end, 'のでしょうね' if past[1] == 'ろうな' else 'のですね'))
            continue
        if _ADJECTIVE.search(line) or _EXPERIENCE.search(line):
            speaker = re.search(r'Emlis\s*(?:は|も|には)', line)
            if speaker and line.endswith(('感じた', '思った')):
                changes.append((end - 2, end, 'じました' if line.endswith('感じた') else 'いました'))
            elif speaker and _ADJECTIVE.search(line):
                changes.append((end, end, 'です'))
            else:
                changes.append((end, end, 'のですね'))
            continue
        if re.search(r'(?:[るいれたうくすむぬぶつ]|な)んだ$', line):
            changes.append((end - 1, end, 'です'))
            continue
        # Attach a topical fragment to the sentence it introduces.
        if (line.endswith(('こと', '選び', '気持ち', '思い', 'とき', '時'))
                and visible[end:end+1] == '。' and visible[end+1:].strip()):
            changes.append((end, end + 1, '、'))
            continue
        if re.search(r'(?:気持ち|思い|不安|大切|大事|事実|心配|もの|こと|はず|よう|わけ|から)だ$', line):
            changes.append((end - 1, end, 'です'))
            continue
        for plain, polite in _ENDINGS:
            if line.endswith(plain):
                changes.append((end - len(plain), end, polite))
                break
        else:
            return None
    if not count:
        return None
    if not changes:
        return text
    parts, offset = [], 0
    for start, end, value in changes:
        parts.extend((text[offset:start], value))
        offset = end
    return ''.join((*parts, text[offset:]))


# "Xと思った。Yより嬉しかった。Zしたいけど…" distinguishes a personal
# interpretation from a fact, a comparison from a cause, and a wish from a
# completed choice. Never infer a decision from a separate preparatory action.
_APPRAISAL = re.compile(
    r'(?P<view>[^。！？「」『』\n]{3,110}?)(?:って|と)(?:思った|感じた|思いました|感じました)。\s*'
    r'(?P<alternative>[^。！？「」『』\n]{2,72}?よりも?)[、，]?(?P<degree>ずっと|とても|すごく|もっと|何倍も)?'
    r'(?P<joy>嬉しかった|うれしかった)(?:です)?。\s*'
    r'(?P<wish>[^。！？「」『』\n]{2,78}?たい)(?:という)?気持ち(?:は|も|が)ある(?:けど|けれども?|が)[、，]?'
    r'(?P<concern>[^。！？「」『』\n]{2,100}?(?:勇気がいる|勇気が要る|気が引ける|不安だ|迷っている))'
    r'(?:なあ?|なぁ|んです|のです)?[。！]?')
_DECIDED = re.compile(
    r'ことにし(?:た|ました)|決(?:め|まっ|定|心|断)|申し込(?:んだ|みました)|(?:応募|出品|参加|申請)し(?:た|ました)|やめ(?:た|ました)')


def unresolved_wish(source):
    from emlis_ai_grounded_observation_plan import _top_level_text

    if any(source.get(field) for field in ('current_answers', 'interpretation_corrections', 'user_frame_feedback')):
        return False
    current = source.get('current', {})
    words = _top_level_text(current.get('memo') or '') or ''
    action = _top_level_text(current.get('memo_action') or '') or ''
    wish = re.search(r'たい(?:という)?(?:気持ち|思い)(?:は|も|が)ある(?:けど|けれど|が)', words)
    return bool(wish and not _DECIDED.search(words + '\n' + action)
                and not re.search(r'(?:と言|と話|と聞|らしい|ようだ|そうだ|とのこと)', words[wish.end():])
                and re.search(r'勇気が(?:い|要)[るり]|迷って|ためら|躊躇|気が引け|不安|自信がな', words[wish.end():]))


def _appraisal(source):
    current = source.get('current', {})
    if '喜び' not in (current.get('emotions') or ()):
        return None
    match = _APPRAISAL.fullmatch((current.get('memo') or '').strip())
    if not match:
        return None
    consideration = match['concern'].removesuffix('だ')
    ending = 'なのですね' if consideration.endswith('不安') else 'のですね'
    view = match['view'].removesuffix('んだな')
    if view.startswith('自分が'):
        view = 'ご自身が' + view[3:]
    return (f'{match["alternative"]}、{view}と思えたことが、{match["degree"] or ""}{match["joy"]}のですね。'
            f'\n\n{match["wish"]}一方で、{consideration}{ending}。')


def _unwritten_conclusion(text, current):
    from emlis_ai_grounded_observation_plan import _top_level_text

    visible = _top_level_text(text) or ''
    source = (current.get('memo') or '') + '\n' + (current.get('memo_action') or '')
    # Registering a deadline is not registering an application.
    if (re.search(r'(?:締め?切り?|期限|期日)(?:だけ)?を.{0,24}(?:登録|記入|メモ|入れ)', source)
            and re.search(r'(?:応募|申請|申し込み|申込み|参加)を.{0,20}(?:登録|記入|メモ|入れ)', visible)
            and not re.search(r'(?:応募|申請|申し込み|申込み|参加)を.{0,20}(?:登録|記入|メモ|入れ)', source)):
        return True
    return any(re.search(pattern, visible) and not re.search(pattern, source) for pattern in (
        r'自信を持(?:ち|つ|った|ってい[るま])', r'成功体験', r'一歩を?踏み出', r'乗り越え', r'勇気が(?:少し|まだ)?足りな',
        r'前向きに進', r'決(?:めた|めました|めている|めています|断した|断しました|定した|心した)|'
        r'ことにし(?:た|ました)|申し込(?:んだ|みました)|(?:応募|出品|参加|申請)し(?:た|ました)', r'(?:の|た)証拠'))


def _source_reception(source):
    # Do not echo a discarded answer or use old inputs as a fallback.
    if source.get('interpretation_corrections') or source.get('user_frame_feedback'):
        return 'ご自身の言葉で伝え直してくださって、ありがとうございます。'
    answers = source.get('current_answers')
    if answers:
        return '今お話しくださったことも、Emlisは大切に受け止めています。'
    current = source.get('current', {})
    memo = (current.get('memo') or '').strip().removesuffix('。')
    if 0 < len(memo) <= 108 and not re.search(r'[「」『』?？\n<>]', memo):
        return f'「{memo}」と書いてくださったのですね。Emlisはその言葉を大切に受け止めています。'
    return '今のお気持ちを聞かせてくださって、ありがとうございます。'


def respectful_observation(text, request, *, initial):
    """Work only on an admitted reply and its current authorized material."""
    source = json.loads(request.material_json)
    current = source.get('current', {})
    polite = polite_text(text)
    if initial and unresolved_wish(source):
        unsupported = _unwritten_conclusion(text, current)
        if unsupported or not polite or 'より' not in text:
            comparison = _appraisal(source)
            if comparison:
                call = getattr(request, 'recipient_display_name_call', '')
                return f'{call}、\n{comparison}' if call and text.startswith(call + '、') else comparison
        if unsupported:
            # Preserve independently grounded sentences if one claim turned
            # an explicitly unresolved wish into a decision.
            from emlis_ai_grounded_observation_plan import _top_level_text

            visible = _top_level_text(text) or ''
            spans = re.finditer(r'[^。！？!?\n]+[。！？!?]?', visible)
            safe = ''.join(text[m.start():m.end()] for m in spans
                           if not _unwritten_conclusion(text[m.start():m.end()], current))
            polite = polite_text(safe.strip())
    return polite or _source_reception(source)
