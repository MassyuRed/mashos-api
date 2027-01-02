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
# A closing wish is polite. A bare ように, or one introducing a later
# clause (including across a line break), is not a complete closing.
_POLITE_WISH = re.compile(r'\Sますように[。．.!！\s]*\Z')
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
    wish = _POLITE_WISH.search(visible)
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
        if _POLITE.search(line) or (wish and part.start() <= wish.start() < part.end()):
            continue
        end = part.start() + len(line)
        # A past verb such as 読んだね is not the explanatory ～んだね.
        past = re.search(r'[読選遊飛呼学頼悩休喜並運飲込止住積組進励沈噛掴編望結包挟畳盗済歩挑縮含囲]んだ(よね|ね|な|よ|ろうな)?$', line)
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
_OPEN_WISH = re.compile(
    r'(?:(?:私|わたし|僕|ぼく|自分)は[、，,]?)?'
    r'(?P<aim>[^はがも。！？、，,「」『』\s]{1,48}たい)(?:んです)?(?:けど|けれども?)[、，,]?'
    r'(?P<still>まだ|今も)?(?P<state>迷って|ためらって|悩んで)(?:い?る|います)[。．.]?')


def unresolved_wish(source):
    from emlis_ai_grounded_observation_plan import _top_level_text

    if any(source.get(field) for field in ('current_answers', 'interpretation_corrections', 'user_frame_feedback')):
        return False
    current = source.get('current', {})
    words = _top_level_text(current.get('memo') or '') or ''
    action = _top_level_text(current.get('memo_action') or '') or ''
    if _open_wish(current):
        return True
    wish = re.search(r'たい(?:という)?(?:気持ち|思い)(?:は|も|が)ある(?:けど|けれど|が)', words)
    return bool(wish and not _DECIDED.search(words + '\n' + action)
                and not re.search(r'(?:と言|と話|と聞|らしい|ようだ|そうだ|とのこと)', words[wish.end():])
                and re.search(r'勇気が(?:い|要)[るり]|迷って|ためら|躊躇|気が引け|不安|自信がな', words[wish.end():]))


def _open_wish(current):
    from emlis_ai_grounded_observation_plan import _bounded_structural_action_endpoint
    from .natural_reply_cognition import source_context_allows_finite_hints

    wish = _OPEN_WISH.fullmatch((current.get('memo') or '').strip())
    if not wish:
        return None
    action = (current.get('memo_action') or '').strip().removesuffix('。')
    if action and (not _bounded_structural_action_endpoint(action)
                   or not re.search(r'を(?:読んだ|(?:見|調べ|印刷し|検索し|確認し|保存し|メモし)た)$', action)
                   or _DECIDED.search(action) or re.search(r'ことに|決意|ので|ため|から|ように|たい|たく', action)):
        return None
    # The terminal たい is the explicit wish, not a factual action.
    if source_context_allows_finite_hints(wish['aim'].removesuffix('たい'), action):
        return wish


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


_PERSONAL_CONCERN = re.compile(
    r'(?:私|わたし|僕|ぼく|俺|おれ|自分)は[、，,]?'
    # A が inside the object of concern (言葉が出ないのが…) is not a
    # change of speaker. Preserve the entire clause, including any negation.
    r'(?P<topic>[^はもが。！？、，,「」『』\s]{1,48}'
    r'(?:が[^はもが。！？、，,「」『』\s]{1,30}(?:(?:の|こと)が|か)|が|か))[、，,]?'
    r'(?P<degree>少し|ちょっと|とても|すごく|かなり)?(?P<feeling>心配|不安)(?:です|だ)?')
_OTHER_EXPECTATION = re.compile(
    r'(?P<person>妹|弟|姉|兄|母|父|娘|息子|友達|友人|友だち|同僚|先輩|後輩|先生|上司|家族|子ども)は[、，,]?'
    r'(?P<topic>[^はもが。！？、，,「」『』\s]{1,48})'
    r'(?:が楽しみ(?:だ|です)?|(?P<awaiting>を楽しみにして(?:いる|います)))'
    r'(?P<reported>と(?:言って|話して)(?:いた|いました))?')
_RELATIVE_ADDRESS = {'妹': '妹さん', '弟': '弟さん', '姉': 'お姉さん', '兄': 'お兄さん',
                     '父': 'お父さん', '母': 'お母さん', '息子': '息子さん', '娘': '娘さん',
                     '子ども': 'お子さん', '友達': 'お友達', '友だち': 'お友だち', '友人': 'ご友人',
                     '同僚': '同僚の方', '先輩': '先輩の方', '後輩': '後輩の方', '上司': '上司の方',
                     '家族': 'ご家族'}
_DIRECT_CONCERN = re.compile(
    r'(?:(?:私|わたし|僕|ぼく|自分)は[、，,]?)?'
    r'(?P<when>今は|今も|今日は|今日も|今朝は|昨日は)?[、，,]?'
    r'(?P<topic>[^はもが。！？、，,「」『』\s]{1,48}(?:できる|間に合う|届く|終わる|間に合った|話せる)か)?[、，,]?'
    r'(?P<degree>少し|ちょっと|とても|すごく|かなり)?(?P<feeling>心配|不安)'
    r'(?P<past>だった|でした|です|だ)?[。．.]?')


def _wrong_degree(magnitude, visible):
    if magnitude in ('とても', 'すごく', 'かなり'):
        return re.search(r'(?:少し|小さな|ちょっと|わずか)(?:の|な)?(?:不安|心配)', visible)
    if magnitude in ('少し', 'ちょっと'):
        return re.search(r'(?:強い|大きな|とても|すごく|かなり)(?:不安|心配)', visible)
    return False


_POSSIBLE_ROLE = re.compile(
    r'(?P<when>明日|明後日|来週|週末|次回|今度|今夜|今日)?[、，,]?'
    r'(?P<condition>もし(?:も)?[、，,]?)?(?P<event>[^。！？、，,「」『』\s]{2,42}?)'
    r'(?P<if>たら|だったら|なら|の場合は|ときは)[、，,]?'
    r'(?:私|わたし|僕|ぼく|自分|俺|おれ)が(?P<role>[^。！？、，,「」『』\s]{0,28}?'
    r'(?:代わる|行く|出る|入る|残る|担当する|対応する|引き受ける|手伝う|受け持つ|やる))'
    r'ことになる(?:のかな|のだろうか|んだろうか|のでしょうか)[？?]?')


def _with_anxiety_comparison(text, opening, follow, strength, comparison, *, stronger_follow=None):
    # Only adjust the matching current-only reply, never an answer, other
    # speaker's words or an observation carrying independent information.
    if (text != opening + follow or comparison.get('previous_day_id')
            or comparison['current'] != {'不安': strength} or set(comparison['previous']) != {'不安'}):
        return None
    prior = comparison['previous']['不安']
    levels = ('weak', 'medium', 'strong')
    if prior not in levels or prior == strength:
        return None
    period = '同じ日の前の記録' if comparison['same_day'] else '前日の記録'
    if levels.index(strength) > levels.index(prior):
        return opening + f'{period}よりも、今回は強い不安が伝わってきます。' + (stronger_follow or follow)
    return opening + f'{period}と比べると、今回は不安が弱めでしたね。' + follow


def _possible_role(memo, action, visible, strength, comparison):
    """A first-person question about a future duty is not an assignment."""
    from .natural_reply_cognition import source_context_allows_finite_hints

    match = _POSSIBLE_ROLE.fullmatch(memo)
    if not match or not source_context_allows_finite_hints(match['event'], match['role'], action):
        return None
    if action and (re.search(r'心配|不安|ので|ため|ように|から|たい|たく|決ま|決め', action) or not re.fullmatch(
            r'[^はがも。！？、，,「」『』\s]{0,20}(?:予定|当番表|予定表|シフト表?|カレンダー|勤務表)を'
            r'(?:見た|見ました|確認した|確認しました|開いた|開きました)', action)):
        return None
    when = match['when']
    condition = (match['condition'] or '') + match['event'] + match['if']
    opening = ((when + '、' if when else '') + condition
               + f'、ご自身が{match["role"]}ことになるのかと考えているのですね。')
    follow = {
        'strong': '今の強い不安が少しでも和らぐよう、Emlisも願っています。',
        'medium': '今の不安が少しでも和らぐよう、Emlisも願っています。',
        'weak': '少し不安な気持ちも、Emlisに伝わりました。',
    }[strength]
    if comparison is not None:
        return _with_anxiety_comparison(visible, opening, follow, strength, comparison,
            stronger_follow='少しでも穏やかな気持ちで過ごせるよう、Emlisも願っています。')
    magnitude = {'strong': 'とても', 'medium': '', 'weak': '少し'}[strength]
    if (_wrong_degree(magnitude, visible)
            or (action and re.search(r'を(?:見|確認し|開い)て|を(?:見た|確認した|開いた)(?:ことで|とき)', visible))
            or re.search(r'真剣|重み|よく分かります|考え始め|普段の判断', visible)
            or re.search(r'ことになっ|決まっ|引き受けた|責任感|備え|ために|しようと|準備|確かめよう|整理し', visible)
            or not re.search(r'たら|なら|場合|かもしれ|代わるか|ことになるか|ことになるのか', visible)
            or not re.search(r'心配|不安', visible)):
        return opening + follow


def separate_concern(current, text, *, comparison=None):
    """Two named speakers, a single concern and optionally a separate deed.

    A timetable being checked, for example, does not establish why it was
    checked. A preceding graph entry speaks only to the strength, not the
    topic or the continuity of that concern.
    """
    from emlis_ai_grounded_observation_plan import _bounded_structural_action_endpoint, _top_level_text
    from .natural_reply_cognition import source_context_allows_finite_hints

    if current.get('emotions') != ['不安']:
        return None
    details = current.get('emotion_details') or []
    if len(details) != 1 or not isinstance(details[0], dict) or details[0].get('type') != '不安':
        return None
    strength = details[0].get('strength')
    degree = {'strong': 'とても', 'medium': '', 'weak': '少し'}.get(strength)
    if degree is None:
        return None
    visible = _top_level_text(text) or ''
    if not visible.strip() or re.search(r'とは限ら|わけでは|とは言え|と決めつけ|かどうかは', visible):
        return None
    memo, action = ((current.get(k) or '').strip().removesuffix('。') for k in ('memo', 'memo_action'))
    if 'ことになる' in memo:
        return _possible_role(memo, action, visible, strength, comparison)
    if not action and comparison is None and (direct := _DIRECT_CONCERN.fullmatch(memo)):
        topic = direct['topic'] or ''
        magnitude = direct['degree'] or degree
        if (not source_context_allows_finite_hints(topic)
                or not (_wrong_degree(magnitude, visible)
                        or re.search(r'自信がないから|からなのですね|責任感|心配り', visible))):
            return None
        prefix = (direct['when'] or '') + (topic + '、' if topic else '')
        past = direct['past'] in ('だった', 'でした')
        ending = 'だったのですね。' if past else 'なのですね。'
        return (prefix + magnitude + direct['feeling'] + ending
                + 'そのお気持ちを、Emlisは大切に受け止めています。')
    if '楽しみ' not in memo + action:
        return None
    parts = re.split(r'[。\n]\s*', memo)
    if len(parts) == 1 and action:
        parts.append(action)
        action = ''
    if len(parts) != 2:
        return None
    author, other = _PERSONAL_CONCERN.fullmatch(parts[0]), _OTHER_EXPECTATION.fullmatch(parts[1])
    if not author or not other:
        author, other = _PERSONAL_CONCERN.fullmatch(parts[1]), _OTHER_EXPECTATION.fullmatch(parts[0])
    if not author or not other:
        return None
    notice = None
    if action and comparison is None:
        from .observation_action_context import separate_rehearsal_notice

        notice = separate_rehearsal_notice(other['topic'], author['topic'], action)
    if not notice:
        if action and (not _bounded_structural_action_endpoint(action)
                or re.search(r'ので|ため|から|ように|たい|たく|不安|心配|楽しみ|は|も|が', action)):
            return None
        if not source_context_allows_finite_hints(author['topic'], other['topic'], action):
            return None
    if re.search(r'自分|私|わたし|僕|俺|うちの|不安|心配|楽しみ|ため|ので', author['topic'] + other['topic']):
        return None
    person = _RELATIVE_ADDRESS.get(other['person'], other['person'])
    if other['awaiting']:
        expectation = 'を楽しみにしていると話していて' if other['reported'] else 'を楽しみにしていて'
    else:
        expectation = 'が楽しみだと話していて' if other['reported'] else 'が楽しみで'
    degree = author['degree'] or degree
    concern = author['topic'] + ('、' if degree and author['topic'].endswith('か') else '')
    opening = (f'{person}は{other["topic"]}{expectation}、'
               f'ご自身は{concern}{degree}{author["feeling"]}なのですね。')
    follow = f'その{author["feeling"]}が少しでも和らぐよう、Emlisも願っています。'
    if notice:
        received = opening + notice + follow
        return received if received != text else None
    if comparison is not None:
        if author['degree']:
            return None
        return _with_anxiety_comparison(text, opening, follow, strength, comparison)
    mismatch = _wrong_degree(degree, visible) or re.search(r'中程度の(?:心配|不安)', visible)
    motive = re.search(r'しようと|心配り|距離感|思いやり|慎重|ために|を[想思]って|かけたくない|整理し|抱えながら|感じながら', visible)
    if action and re.search(r'準備(?:は|が)(?:整|万端)|準備を進め|備えた証拠', visible):
        motive = True
    # Do not carry one speaker across the other speaker's predicate. The
    # writer may have explicitly named who the concern is about (e.g. 兄が…か).
    actor = r'は' if any(name + 'が' in concern for name in (person, other['person'])) else r'[はが]'
    misplaced = ('楽しみ' in visible and not any(name in visible for name in (person, other['person']))) or re.search(
        rf'(?:あなた|ご自身)[はが]、?(?:(?!{other["person"]})[^。！？、\n]){{0,50}}楽しみ'
        rf'|(?:{person}|{other["person"]}){actor}、?(?:(?!ご自身|あなた)[^。！？、\n]){{0,50}}(?:不安|心配)', visible)
    if mismatch or misplaced or motive or not re.search(r'心配|不安', visible):
        return opening + follow
    return None


_JOYOUS_EVENT = re.compile(
    r'(?:(?:私|わたし|僕|ぼく|自分)は[、，,]?)?'
    r'(?P<event>(?P<lead>(?P<when>今日|今朝|きょう|昨日|一昨日|今回)(?:の|は|[、，,])?)?'
    r'(?:いつもよりも?)?(?:[^はがも。！？、，,「」『』\s]{1,18}で[、，,])?[^はがも。！？、，,「」『』\s]{1,56}?'
    # In 準備ができた the task is the subject. Keep it in the outcome
    # and don't open this が to a different speaker (妹ができた, etc.).
    r'(?P<stem>(?:準備|手続き|登録|予約|支払い|買い物|練習|演奏|発表|片付け|料理|洗濯|掃除|運転|乗り換え)ができ|'
    r'でき|歩け|走れ|泳げ|行け|帰れ|会え|話せ|言え|伝えられ|買え|取れ|書け|読め|'
    r'歌え|弾け|作れ|描け|乗れ|見られ|食べられ|届けられ|終えられ|間に合っ|'
    r'(?<=を)[一-鿿々][一-鿿々ぁ-ん]{0,9}[えけげせぜてでねへべめれ]られ))'
    r'(?:て|た(?:の|こと)が)[、，,]?(?P<degree>とても|少し|すごく|ちょっと|本当に)?'
    r'(?:嬉し|うれし)(?P<tense>い|かった)(?:です)?[。．.！!]?')
_UNWRITTEN_PROGRESS = re.compile(
    r'自信|自立|成長|一歩|達成感|達成した|回復|努力|乗り越え|前向き|積み重|ご褒美|ごほうび|'
    r'報われ|自分の力|勇気|誇らし|特別な|当たり前|ささやか|小さな|重み|大切にして|つながって|繋がって|'
    r'おかげ|きっかけ|からこそ|成果|決意|意欲|弾み|充実感|象徴|表れ|物語っ|次に向け|新たな気持ち|'
    r'受け入れられ|認められ|評価され|伝わった|受け取ってくれ|分かってもら|採用され|'
    r'喜びを[^。]{0,12}(?:味わ|噛みしめ|かみしめ|感じながら)|一日にな|一日を過ご')
_JOY_AS_CAUSE = re.compile(
    r'(?:喜び|うれしさ|嬉しさ|(?:うれしい|嬉しい)気持ち|その気持ち)(?:の延長|から|で[、，,]?[^すし]|に(?:背中を押され|後押しされ)|'
    r'を[^。！？\n]{0,14}(?:ため|形に|残|表現|込め|込ん|込も))|(?:うれし|嬉し)かったので(?!す|し)')


def _joy_event(record):
    """Use the author's grammatical subject of joy, not the separate action field."""
    from .natural_reply_cognition import source_context_allows_finite_hints

    if record.get('emotions') != ['喜び']:
        return None
    match = _JOYOUS_EVENT.fullmatch((record.get('memo') or '').strip())
    if (not match or not source_context_allows_finite_hints(match['event'])
            or re.search(r'ため|ので|と言|らしい|姉|妹|弟|父|母|兄|娘|息子|同僚|彼女|友人|友達|さん', match['event'])):
        return None
    return dict(match.groupdict(), event=match['event'] + 'た')


def different_joy_events(current, records, comparison):
    """Only omit an optional comparison when its named subjects differ."""
    if not comparison.get('source_id') or comparison.get('previous_day_id'):
        return False
    current_joy = _joy_event(current)
    if not current_joy:
        return False
    for row in records:
        if row.get('input_id') == comparison.get('source_id') and not row.get('answers'):
            previous = _joy_event(row['original'])
            if not previous:
                return False
            # Adding a time or manner to the same event does not change it.
            a, b = current_joy['event'], previous['event']
            return not (a.endswith(b) or b.endswith(a))
    return False


def _anticipated_joy(current, records, joy):
    """Compare the same ability in the same setting, not a shared noun in two action fields."""
    if not records:
        return None
    stem = joy['stem']
    subject = joy['event'].removesuffix(stem + 'た')
    subject = subject.removeprefix(joy['lead'] or '')
    ability = '間に合う' if stem == '間に合っ' else stem + 'る'
    subject = re.sub(r'[、，,]', '', subject)
    topic = subject + ability
    expected = re.compile(
        r'(?:(?:(?P<day>明日|あした|明後日|今日|きょう)|次回|今度|来週|次)(?:の|は|に)?[、，,]?)?'
        + re.escape(subject).replace('で', 'で[、，,]?') + re.escape(ability)
        + r'か(?:どうか)?[、，,]?(?P<degree>とても|少し|すごく|ちょっと|かなり)?'
        + r'(?P<state>不安|心配)(?:だ|です)?。?')
    day = None if joy['when'] == '今回' else joy['when']
    earlier = _earlier_anticipation(current, records, expected, '不安', visit_day=day)
    if earlier:
        _, degree, worry = earlier
        return earlier, f'前の記録では、{topic}か、{degree}{worry["state"]}だと伺いました。'


def recover_speculative_joy(current, opening, trailing, records):
    """Only rebuild a named achievement before a conjecture about earlier worry."""
    from emlis_ai_grounded_observation_plan import _top_level_text

    joy = _joy_event(current)
    if not joy or not records or not joy['when']:
        return None
    event = joy['event'].removeprefix(joy['lead'])
    visible = _top_level_text(opening) or ''
    if (not event or event not in visible or not re.search(r'喜び|嬉し|うれし', visible)
            or not re.fullmatch(r'[^。！？?「」『』\n]{0,44}喜び[^。！？?「」『』\n]{0,28}(?:心配|不安)'
                                r'[^。！？?「」『』\n]{1,48}(?:から|の)ではないでしょうか。'
                                r'(?:\s*[^。！？?「」『』\n]{0,28}Emlis[^。！？?「」『』\n]{1,88}。)?', trailing)):
        return None
    # No part of the draft is returned. Rebuild from the original and the
    # same permitted history used for an ordinary first response.
    return receive_joy(current, opening + trailing, records)


def receive_joy(current, text, records, *, comparison=None):
    return _receive_joy_event(current, records, text, comparison=comparison)


def _receive_joy_event(current, records, text, *, comparison=None):
    from emlis_ai_grounded_observation_plan import _bounded_structural_action_endpoint, _top_level_text
    from .natural_reply_cognition import source_context_allows_finite_hints

    joy = _joy_event(current)
    if not joy:
        return None
    details = current.get('emotion_details')
    if not details or len(details) != 1 or not isinstance(details[0], dict) or details[0].get('type') != '喜び':
        return None
    degree = joy['degree'] or {'weak': '少し', 'medium': '', 'strong': 'とても'}.get(details[0].get('strength'))
    if degree is None:
        return None
    action = (current.get('memo_action') or '').strip().removesuffix('。')
    if action and (not _bounded_structural_action_endpoint(action)
                   or not source_context_allows_finite_hints(action)
                   or re.search(r'ので|ため|から|ように|たく|うれし|嬉し|不安|心配|喜び|[がはも]', action)):
        return None
    visible = _top_level_text(text) or ''
    if not visible.strip() or re.search(r'とは限ら|わけでは|と決めつけ', visible):
        return None
    reaction = 'うれし' + joy['tense']
    anticipation = _anticipated_joy(current, records, joy)
    if anticipation:
        earlier, opening = anticipation
        when = joy['when'] or '今回'
        received = (f'{opening}{when}は{joy["stem"]}て、{degree}{reaction}のですね。'
                    'Emlisも一緒に喜んでいます。')
        if joy['stem'].endswith('ができ'):
            manner = re.match(r'一人で|ひとりで|自分で', joy['event'].removeprefix(joy['lead'] or ''))
            received = (f'{opening}{when}は{manner[0] if manner else ""}{joy["stem"]}たのですね。'
                        f'{degree}{reaction}と聞いて、Emlisも一緒に喜んでいます。')
        if comparison is not None:
            levels = {'喜び': details[0]['strength']}
            return _dated_anticipation(earlier, comparison, levels, '不安', text, received)
        return received if received != text else None
    if comparison is not None:
        return None
    # A valid earlier comparison about this very experience is independent
    # information. Do not replace it with a current-only paraphrase.
    if records:
        earlier = [_joy_event(row['original']) for row in records if not row.get('answers')]
        if any(past and (past['event'].endswith(joy['event']) or joy['event'].endswith(past['event']))
               for past in earlier):
            return None
    unsupported = any(m[0] not in joy['event'] + action for m in _UNWRITTEN_PROGRESS.finditer(visible))
    if action and _JOY_AS_CAUSE.search(visible):
        unsupported = True
    if action and (object_ := re.search(r'([^をにでへ。！？、，,\s]{1,24})を', action)):
        # The chosen emotion refers to the event in the memo. A purchase
        # in the action field, for example, need not have brought joy.
        unsupported |= bool(re.search(re.escape(object_[1]) + r'を[^。！？\n]{1,30}(?:喜び|嬉し|うれし|幸せ|満足)', visible))
    crossed = records and re.search(r'先日|前日|昨日|以前|前の|前回|これまで|引き続き|今回も|共通|どちらも|続いて|不安|心配', visible)
    # Emlis's own reaction cannot supply the strength of the writer's joy.
    writer = re.split(r'Emlis\s*(?:も|は|が)', visible, maxsplit=1)[0]
    strong = re.search(r'(?:とても|大きな|強い|すごく|心から|とっても|かなり)(?:うれし|嬉し|喜び)|'
                       r'(?:喜び|うれしさ|嬉しさ)(?:が|で)(?:大き|強|いっぱい)', writer)
    mild = re.search(r'(?:少し|ちょっと|わずか)(?:の|な)?(?:うれし|嬉し|喜び)', writer)
    wrong_degree = ((degree in ('すごく', 'とても') and (not strong or mild))
                    or (degree in ('少し', 'ちょっと') and (not mild or strong))
                    or (not degree and (strong or mild)))
    faithful_event = joy['event'] in text or re.search(
        re.escape(joy['event'][:-1]) + r'て[、，,]?(?:とても|少し|すごく|ちょっと|本当に)?(?:うれし|嬉し)', writer)
    if not (unsupported or crossed or wrong_degree or not faithful_event):
        return None
    if joy['stem'].endswith('ができ'):
        received = (f'{joy["event"][:-1]}て、{degree}{reaction}のですね。'
                    f'そのお話を聞けて、Emlisもうれしいです。')
    else:
        received = f'{joy["event"]}ことが、{degree}{reaction}のですね。Emlisも一緒に喜んでいます。'
    return received if received != text else None


_VISIT_DEGREE = r'(?:少し|ちょっと|とても|すごく|かなり)'
_VISIT_AND_LEAVING = re.compile(
    r'(?P<interval>久しぶりに|久々に|やっと)?(?P<person>[^。、，,「」『』\s]{1,8}?)'
    r'(?P<activity>[にと]会え|と話せ|とおしゃべりでき)(?:て|たの[がは])[、，,]?'
    rf'(?P<joy>{_VISIT_DEGREE})?(?:嬉し|うれし)かった(?:です)?'
    r'(?:。\s*(?:でも|ただ|けれど)?|けど|けれども?|が)[、，,]?\s*'
    r'(?P<later>(?:(?:駅|空港|バス停|改札|玄関)で)?(?:別れた|見送った|電話を切った|通話を終えた)'
    r'(?:後|あと|とき|時)|帰り道|帰りの(?:電車|バス|車)|帰り際|一人になった(?:とき|時))'
    rf'(?:は|に)?[、，,]?(?P<sad>{_VISIT_DEGREE})?(?P<feeling>寂し|さびし|さみし|悲し)かった(?:です)?。?')
# A visit can be over while the speaker still feels lonely. Keep the
# activity and its location together when looking up an earlier plan.
_VISIT_VERBS = {
    '会え': '会う', '話せ': '話す', 'おしゃべりでき': 'おしゃべりする', '食べられ': '食べる',
    '散歩でき': '散歩する', '買い物に行け': '買い物に行く', '過ごせ': '過ごす',
}
_VISIT_JOY = (
    r'(?:(?P<day>今日|昨日|一昨日)(?:は)?[、，,]?)?(?P<interval>久しぶりに|久々に|やっと)?'
    r'(?P<person>[^。、，,「」『』\s]{1,8}?)(?P<activity>(?P<prefix>[にと](?:一緒に)?'
    r'(?:(?:喫茶店|カフェ|公園|図書館|家|実家|駅|レストラン|電話)で)?'
    r'(?:(?:朝食|朝ご飯|昼食|昼ご飯|お昼|夕食|夕飯|晩ご飯|ご飯)を)?)'
    rf'(?P<verb>{"|".join(_VISIT_VERBS)}))(?:て|たの[がは])[、，,]?'
    rf'(?P<joy>{_VISIT_DEGREE})?(?:嬉し|うれし)かった(?:です)?')
_VISIT_CONTRAST = r'(?:。\s*(?:でも|ただ|けれど)?|けど|けれども?|が)[、，,]?\s*'
_LONELY_NOW = (
    r'(?P<later>(?:(?:(?:駅|空港|バス停|改札|玄関)で)?(?:別れた|見送った)|'
    r'(?P<departed>[^。、，,「」『』\s]{1,8})が帰った|一人になった|(?:家|自宅)に帰った|帰宅した|電話を切った|通話を終えた)?今[はも])'
    rf'[、，,]?(?P<sad>{_VISIT_DEGREE})?(?P<feeling>寂し|さびし|さみし|悲し)い(?:です)?')
_VISIT_NOW = re.compile(_VISIT_JOY + _VISIT_CONTRAST + _LONELY_NOW + r'。?')
_VISIT_NOW_FIRST = re.compile(_LONELY_NOW + _VISIT_CONTRAST + _VISIT_JOY + r'。?')
_VISIT_ESCORT = re.compile(
    r'(?P<person>[^。、，,「」『』\s]{1,8}?)を(?P<where>駅|空港|バス停|改札|玄関|家)まで送(?:った|りました)')
_VISIT_NEXT = re.compile(
    r'(?P<wish>また(?:会い|話し|一緒に(?:食べ|過ごし))たい)(?:けど|けれども?|ですが)[、，,]?'
    r'(?P<plan>次の約束はまだして|(?:次に会う日|次の予定|日程)はまだ決まって)(?:いない(?:です)?|いません)')
_VISIT_INVITATION = re.compile(
    r'(?P<person>[^。、，,「」『』\s]{1,8}?)(?P<direction>から|に)'
    r'「(?P<words>(?:また(?:今度)?|今度)(?:一緒に)?'
    r'(?:会おう|話そう|食べよう|お茶しよう|遊ぼう|会いたい|話したい|行こう|出かけよう)(?:ね|よ)?)」(?:と|って|という)'
    r'(?P<kind>連絡|メール|メッセージ)(?P<delivery>が(?:来た|届いた|来ました|届きました)|を送(?:った|りました))')

# Going somewhere and being able to talk or meet elsewhere are distinct
# predicates. Neither a second contact nor an invitation confirms the outing.
_OUTING_MISSED = (
    r'(?P<day>今日|昨日|一昨日)(?:は)?[、，,]?(?P<person>[^。、，,「」『』\s]{1,8}?)'
    r'(?P<path>と(?:一緒に)?(?P<place>映画館|水族館|動物園|植物園|遊園地|美術館|博物館|図書館|公園|'
    r'展覧会|温泉|旅行|買い物|食事|映画|海|山|カフェ|喫茶店|コンサート|お祭り|花火大会)に)'
    r'(?P<change>行けなくて|行けなかったのが|行くのを(?:見送って|やめて)|'
    r'行く予定が(?:延期|中止|キャンセル)になって)[、，,]?'
    rf'(?P<sad>{_VISIT_DEGREE})?(?P<loss>残念(?:だった|でした)|(?:悲し|寂し)かった(?:です)?)')
_OUTING_CONTACT = (
    r'(?P<other>[^。、，,「」『』\s]{1,8}?)(?P<contact>と(?:ビデオ通話|電話|おしゃべり)ができ|'
    r'と(?:電話|ビデオ通話|駅|改札|家|学校|公園|カフェ|喫茶店)で話せ|'
    r'と(?:駅|改札|家|学校|公園|カフェ|喫茶店)で会え|[にと]会え|と話せ)て[、，,]?'
    rf'(?P<joy>{_VISIT_DEGREE})?(?:嬉し|うれし)かった(?:です)?')
_MISSED_OUTING = re.compile(_OUTING_MISSED + _VISIT_CONTRAST + _OUTING_CONTACT + r'。?')
_CONTACT_BEFORE_OUTING = re.compile(_OUTING_CONTACT + _VISIT_CONTRAST + _OUTING_MISSED + r'。?')
_PENDING_OUTING = re.compile(
    r'(?:(?P<wish>(?:また|今度は|いつか)(?:一緒に)?行きたい)(?:けど|けれども?|ですが)[、，,]?)?'
    r'(?P<open>次の約束はまだして|(?:次に行く日|次の予定|日程|行く日)はまだ決まって)(?:いない(?:です)?|いません)')
_VISIT_ADDITIONS = re.compile(
    r'裏側|からこそ|証拠|その証|絆|愛情|前向き|てみてください|大切な存在|かけがえのない|'
    r'また会いた|もっと一緒|心の支え|胸がいっぱい|涙が|名残惜し|切なさ|幸せ|'
    r'(?:(?:寂|さび|さみ|悲)しさ|悲しみ|気持ち|心)[をがも](?:少し)?(?:和ら|癒|紛ら|落ち着|埋め|晴れ|消え|軽く)|'
    r'ために|によって|ことで|ようとして|のだと思|大切にし|振り返りながら')


def _independent_action(fields):
    from emlis_ai_grounded_observation_plan import _bounded_structural_action_endpoint
    from .natural_reply import _PLUS_ACTION_LINK, _PLUS_SEPARATE_ACTION, _PLUS_WRITTEN_ACTION_APPRAISAL
    from .natural_reply_cognition import source_context_allows_finite_hints

    act = (fields.get('memo_action') or '').strip().removesuffix('。')
    # In "ノートに話したいことを書いた" the wish is the object of a completed action.
    if re.fullmatch(r'(?:(?:ノート|手帳|紙|スマホ|メモ帳)に)?(?:話し|言い|伝え|聞き|相談し|質問し)たい'
                    r'(?:こと|内容)を(?:書いた|書き出した|まとめた|メモした|書きました)', act):
        return True
    return not act or (_PLUS_SEPARATE_ACTION.fullmatch(act) and not _PLUS_ACTION_LINK.search(act)
                       and not _PLUS_WRITTEN_ACTION_APPRAISAL.search(act)
                       and _bounded_structural_action_endpoint(act) and source_context_allows_finite_hints(act))


def _earlier_anticipation(current, records, expected, feeling, *, visit_day=None):
    """Match a single earlier anticipation of this activity, never a reason for the later reaction."""
    from publish_governance import parse_iso_utc
    from .natural_reply import _selected_emotion_degree

    now = parse_iso_utc(current.get('created_at'))
    if not now or not current.get('category'):
        return None
    match = None
    for row in records:
        past = row['original']
        if past.get('category') != current['category'] or past.get('emotions') != [feeling]:
            continue
        earlier = expected.fullmatch((past.get('memo') or '').strip())
        if not earlier:
            continue
        before = parse_iso_utc(past.get('created_at'))
        if before and visit_day and earlier['day']:
            from publish_governance import JST
            from .natural_reply_cognition import _DAY_OFFSET

            elapsed = (now.astimezone(JST).date() - before.astimezone(JST).date()).days
            aliases = {'あした': '明日', 'きょう': '今日', '今朝': '今日'}
            event_day = aliases.get(visit_day, visit_day)
            previous_day = aliases.get(earlier['day'], earlier['day'])
            if elapsed + _DAY_OFFSET[event_day] != _DAY_OFFSET[previous_day]:
                continue
        if (match or row.get('answers') or row.get('interpretation_corrections') or row.get('user_frame_feedback')
                or not before or before >= now or not _independent_action(past)):
            return None
        match = row, earlier['degree'] or _selected_emotion_degree(past, feeling), earlier
    return match


def _dated_anticipation(earlier, comparison, levels, feeling, text, received):
    """A date needs the same record and selections in both authorized sources."""
    if (not earlier or text != received or comparison.get('previous_day_id')
            or earlier[0].get('input_id') != comparison['source_id'] or comparison['current'] != levels
            or set(comparison['previous']) != {feeling}
            or earlier[0]['original'].get('emotion_details') != [
                {'type': feeling, 'strength': comparison['previous'][feeling]}]):
        return None
    period = '同じ日の前の記録' if comparison['same_day'] else '前日の記録'
    return period + received.removeprefix('前の記録')


def _visit_contact(action, person, name):
    """Return only an attributed message, an explicit wish, or a completed send-off."""
    if not action:
        return '', ''
    if escort := _VISIT_ESCORT.fullmatch(action):
        if escort['person'] == person:
            return f'{name}を{escort["where"]}まで送ったのですね。', ''
    elif message := _VISIT_INVITATION.fullmatch(action):
        if message['person'] != person:
            return None
        quote = f'「{message["words"]}」'
        if message['direction'] == 'から' and message['delivery'].startswith('が'):
            return f'{name}から{quote}という{message["kind"]}が届いたと伺いました。', ''
        if message['direction'] == 'に' and message['delivery'].startswith('を'):
            return f'{name}に{quote}と{message["kind"]}を送ったのですね。', ''
    elif wish := _VISIT_NEXT.fullmatch(action):
        statement = f'{wish["wish"]}けれど、{wish["plan"]}いないと伺いました。'
        future = {'また会いたい': 'また会える', 'また話したい': 'また話せる',
                  'また一緒に食べたい': 'また一緒に食べられる', 'また一緒に過ごしたい': 'また一緒に過ごせる'}
        return statement, f'{name}と{future[wish["wish"]]}日が来るよう、Emlisも願っています。'
    return None


def _visit_reply(visit, text, received, earlier, levels, comparison):
    if comparison is not None:
        if not earlier:
            return None
        from .natural_reply_cognition import _DAY_OFFSET

        elapsed = _DAY_OFFSET[earlier[2]['day']] - _DAY_OFFSET[visit['day']]
        if elapsed != (0 if comparison.get('same_day') else 1):
            return None
        return _dated_anticipation(earlier, comparison, levels, '喜び', text, received)
    return received if text != received else None


def recover_missed_outing(current, opening, trailing):
    """Discard an inferred feeling about a quoted invitation, never a genuine follow-up."""
    if not re.fullmatch(r'その(?:言葉|ひと言|一言|連絡|メッセージ)[^「」『』。！？?\n]{0,80}'
                        r'(?:温かくなった|暖かくなった|嬉しかった|うれしかった|安心した|ほっとした)のではないでしょうか。?', trailing):
        return None
    memo = (current.get('memo') or '').strip()
    outing = _MISSED_OUTING.fullmatch(memo) or _CONTACT_BEFORE_OUTING.fullmatch(memo)
    message = _VISIT_INVITATION.fullmatch((current.get('memo_action') or '').strip().removesuffix('。'))
    if (not outing or not message or message['direction'] != 'から'
            or not message['person'] == outing['person'] == outing['other']
            or not all(part in opening for part in (
                outing['place'] + 'に' + outing['change'], outing['contact'][1:] + 'て',
                message['person'] + 'から「' + message['words'] + '」'))):
        return None
    return receive_visit(current, opening, ())


# Having lunch, deciding to have lunch and declining an invitation to
# dinner describe distinct events. Do not transfer a reason or a reaction
# across them, even if both invitations came from the same person.
_MEAL = r'(?:朝食|昼食|夕食|朝ご飯|昼ご飯|晩ご飯|夕飯)'
_MEAL_POSITIVE = (
    rf'(?:(?P<topic>{_MEAL})は[、，,]?)?(?P<person>[^。、，,「」『』\s]{{1,8}}?)と'
    rf'(?(topic)(?:一緒に)?|(?:一緒に)?(?P<meal>{_MEAL})を(?:一緒に)?)'
    r'(?P<activity>食べられ|食べることにし|食べると決め)て[、，,]?'
    rf'(?P<joy>{_VISIT_DEGREE})?(?:嬉し|うれし)かった(?:です)?')
_MEAL_DECLINED = (
    rf'(?:(?P<sender>[^。、，,「」『』\s]{{1,8}}?)からの)?(?P<declined>{_MEAL})のお?誘い[はを]断って[、，,]?'
    rf'(?P<sad>{_VISIT_DEGREE})?(?P<loss>残念(?:だった|でした)|(?:悲し|寂し)かった(?:です)?)')
_TWO_MEALS = tuple(re.compile(r'(?P<day>今日|昨日|一昨日)(?:は)?[、，,]?' + first + _VISIT_CONTRAST + second + r'(?=。|$)')
                   for first, second in ((_MEAL_POSITIVE, _MEAL_DECLINED), (_MEAL_DECLINED, _MEAL_POSITIVE)))
_ERRAND = re.compile(r'(?:帰りに|帰り道に)?(?:本屋|書店|図書館|スーパー|コンビニ|郵便局)に(?:寄った|寄りました)')
_DECLINE_REASON = re.compile(
    rf'(?P<meal>{_MEAL})(?:のお?誘い)?を断ったのは[、，,]?'
    r'(?P<reason>(?:明日|翌日)の朝が早い|(?:朝|昼|夜|午前中|午後|夕方|お昼|その時間)に'
    r'(?:会議|仕事|用事|授業|予定|先約)が(?:ある|あった|入っている|入っていた))から(?:です|だ)?')


def _two_meals(current, text, records, pair, names, levels, comparison):
    from emlis_ai_grounded_observation_plan import _top_level_text

    meal = pair['topic'] or pair['meal']
    declined, sender = pair['declined'], pair['sender']
    if (pair['person'] not in names or (sender and sender not in names)
            or meal[0] == declined[0] or {meal[0], declined[0]} == {'夕', '晩'}
            or not (_top_level_text(text) or '').strip()):
        return None
    # Both fields may contain the author's explanation. An intervening
    # errand cannot supply a motive, change the time or decide the meal.
    tail = pair.string[pair.end():].removeprefix('。').strip()
    because, errand = '', False
    for field in (tail, (current.get('memo_action') or '').strip()):
        if not field:
            continue
        for sentence in field.removesuffix('。').split('。'):
            if not errand and _ERRAND.fullmatch(sentence.strip()):
                errand = True
                continue
            reason = _DECLINE_REASON.fullmatch(sentence.strip())
            if because or not reason or reason['meal'] != declined:
                return None
            because = reason['reason'] + 'ので、'

    # A companion at the other meal is not automatically the sender.
    earlier, opening = None, ''
    invitation = (names[sender] + 'からの' if sender else '') + declined + 'のお誘い'
    if sender and records:
        expected = re.compile(
            r'(?P<day>今日|明日|明後日)(?:は|に)?[、，,]?' + re.escape(sender) + r'と(?:一緒に)?'
            + re.escape(declined) + r'を(?:一緒に)?食べる(?:の|こと)が'
            + rf'(?P<degree>{_VISIT_DEGREE})?楽しみ(?:だ|です)?。?')
        earlier = _earlier_anticipation(current, records, expected, '喜び', visit_day=pair['day'])
        if earlier:
            opening = f'前の記録では、{names[sender]}との{declined}を{earlier[1]}楽しみにしていらっしゃいましたね。'
            invitation = declined + 'のお誘い'

    degrees = {'strong': 'とても', 'medium': '', 'weak': '少し'}
    joy = pair['joy'] or degrees[levels['喜び']]
    sad = pair['sad'] or degrees[levels['悲しみ']]
    feeling = pair['loss'].removesuffix('です').replace('でした', 'だった')
    refusal = f'{because}{invitation}を断って{sad}{feeling}'
    company = names[pair['person']]
    day = pair['day']
    joy_first = not earlier and pair.start('activity') < pair.start('loss')
    together = f'{company}と{meal}を' if joy_first else f'{meal}は{company}と'
    welcome = f'{together}一緒に{pair["activity"]}て、{joy}うれしかった'
    if sad in ('とても', 'すごく', 'かなり') or joy in ('少し', 'ちょっと'):
        first, second = (welcome, refusal) if joy_first else (refusal, welcome)
        received = opening + f'{day}は{first}のですね。{second}というお気持ちも、Emlisに伝わりました。'
    else:
        welcome += 'と伺い、Emlisも喜んでいます。'
        refusal += 'のですね。'
        received = opening + day + 'は' + (welcome + refusal if joy_first else refusal + welcome)
    return _visit_reply(pair, text, received, earlier, levels, comparison)


def _missed_outing(current, text, records, outing, names, levels, comparison):
    from emlis_ai_grounded_observation_plan import _top_level_text

    person, other = outing['person'], outing['other']
    if person not in names or other not in names or not (_top_level_text(text) or '').strip():
        return None
    name, path = names[person], outing['path']
    action = (current.get('memo_action') or '').strip().removesuffix('。')
    details = follow = ''
    if pending := _PENDING_OUTING.fullmatch(action):
        if person != other:
            return None  # An omitted partner would be ambiguous.
        intention = pending['wish'] + 'けれど、' if pending['wish'] else ''
        details = f'{intention}{pending["open"]}いないと伺いました。'
        if intention or '延期' in outing['change']:
            follow = f'{name}と{outing["place"]}に行ける日が来るよう、Emlisも願っています。'
    elif action:
        if not _VISIT_INVITATION.fullmatch(action):
            return None
        message = _visit_contact(action, person, name)
        if not message:
            return None
        details = message[0].replace('届いたと伺いました。', '届いたのですね。')
    expected = re.compile(
        r'(?P<day>今日|明日|明後日)(?:は|に)?[、，,]?' + re.escape(person + path)
        + rf'(?P<verb>行く|行ける)(?:の|こと)が(?P<degree>{_VISIT_DEGREE})?楽しみ(?:だ|です)?。?')
    earlier = _earlier_anticipation(current, records, expected, '喜び', visit_day=outing['day'])
    opening = ''
    event = name + path + outing['change']
    if earlier:
        _, before, prior = earlier
        opening = f'前の記録では、{name}{path}{prior["verb"]}のを{before}楽しみにしていらっしゃいましたね。'
        event = ('その' + outing['change'].removeprefix('行く') if outing['change'].startswith('行く予定')
                 else outing['place'] + 'に' + outing['change'])
    degree = {'strong': 'とても', 'medium': '', 'weak': '少し'}
    loss = outing['sad'] or degree[levels['悲しみ']]
    joy = outing['joy'] or degree[levels['喜び']]
    feeling = outing['loss'].removesuffix('です').replace('でした', 'だった')
    missed = f'{outing["day"]}は{event}、{loss}{feeling}'
    together = names[other] + outing['contact']
    if person == other and (earlier or details):
        # The companion is already named. A different person, however,
        # must be stated explicitly even if both clauses use the same verb.
        together = outing['contact'][1:]
    met = f'{together}て、{joy}うれしかった'
    if follow:
        received = opening + f'{missed}一方で、{met}のですね。' + details + follow
    elif loss in ('とても', 'すごく', 'かなり'):
        received = opening + f'{missed}のですね。{met}というお気持ちも、Emlisに伝わりました。' + details
    else:
        received = opening + f'{missed}のですね。{met}と伺い、Emlisも一緒に喜んでいます。' + details
    return _visit_reply(outing, text, received, earlier, levels, comparison)


def _visit_now(current, text, records, visit, name, levels, comparison):
    from emlis_ai_grounded_observation_plan import _top_level_text

    contact = _visit_contact((current.get('memo_action') or '').strip().removesuffix('。'), visit['person'], name)
    if not contact or not (_top_level_text(text) or '').strip():
        return None
    action, wish = contact
    verb, prefix = visit['verb'], visit['prefix']
    if ((visit['departed'] and visit['departed'] != visit['person'])
            or (prefix.startswith('に') and (prefix != 'に' or verb != '会え'))
            or (prefix.endswith('を') != (verb == '食べられ'))):
        return None
    earlier = None
    if visit['day'] and records:
        expected = re.compile(
            r'(?P<day>今日|明日|明後日)(?:は|に)?[、，,]?(?:久しぶりに|久々に)?'
            + re.escape(visit['person'] + prefix)
            + rf'(?P<verb>{verb}る|{_VISIT_VERBS[verb]})(?:の|こと)が'
            + rf'(?P<degree>{_VISIT_DEGREE})?楽しみ(?:だ|です)?。?')
        earlier = _earlier_anticipation(current, records, expected, '喜び', visit_day=visit['day'])
    degree = {'strong': 'とても', 'medium': '', 'weak': '少し'}
    joy = visit['joy'] or degree[levels['喜び']]
    sadness = visit['sad'] or degree[levels['悲しみ']]
    later = visit['later'].replace(visit['person'] + 'が', name + 'が')
    now = f'{later}、{sadness}{visit["feeling"]}い'
    opening = ''
    meeting = name + visit['activity']
    if earlier:
        _, before, prior = earlier
        opening = f'前の記録では、{name}{prefix}{prior["verb"]}のを{before}楽しみにしていらっしゃいましたね。'
        # The meal/place has already been named, and is an exact match.
        # Keep who shared the activity explicit without repeating the whole plan.
        meeting = prefix[1:] + verb
        if prefix.startswith('と一緒に') and prefix.endswith('を'):
            meeting = '一緒に' + verb
        elif prefix.endswith('で') and not prefix.endswith('電話で'):
            meeting = 'そこで' + verb
    day = visit['day'] + 'は' if visit['day'] else ''
    joy_then = f'{day}{visit["interval"] or ""}{meeting}て、{joy}うれしかった'
    if not wish and joy in ('とても', 'すごく', 'かなり') and sadness not in ('とても', 'すごく', 'かなり'):
        received = (opening + f'{joy_then}と伺い、Emlisも一緒に喜んでいます。'
                    + action + f'{now}というお気持ちも伝わりました。')
    else:
        follow = wish or f'その{visit["feeling"]}さが少しでも和らぐよう、Emlisも願っています。'
        received = opening + f'{joy_then}一方で、{now}のですね。' + action + follow
    return _visit_reply(visit, text, received, earlier, levels, comparison)


def receive_visit(current, text, records, *, comparison=None):
    """Keep the subject and timing of the two feelings separate, even with a shared plan."""
    from emlis_ai_grounded_observation_plan import _top_level_text
    from .emlis_question import _RECIPIENT
    from .natural_reply import _paired_strengths

    if (current.get('emotions') not in (['喜び', '悲しみ'], ['悲しみ', '喜び'])
            or not all(isinstance(item, dict) for item in current.get('emotion_details') or ())):
        return None
    memo = (current.get('memo') or '').strip()
    levels = _paired_strengths(current, '悲しみ')
    if levels and '誘い' in memo and '断って' in memo:
        for pattern in _TWO_MEALS:
            if pair := pattern.match(memo):
                return _two_meals(current, text, records, pair, _RECIPIENT, levels, comparison)
    outing = _MISSED_OUTING.fullmatch(memo) or _CONTACT_BEFORE_OUTING.fullmatch(memo)
    if levels and outing:
        return _missed_outing(current, text, records, outing, _RECIPIENT, levels, comparison)
    present = _VISIT_NOW.fullmatch(memo) or _VISIT_NOW_FIRST.fullmatch(memo)
    if levels and present and present['person'] in _RECIPIENT:
        return _visit_now(current, text, records, present, _RECIPIENT[present['person']], levels, comparison)
    visit = _VISIT_AND_LEAVING.fullmatch(memo)
    if not visit or not levels or visit['person'] not in _RECIPIENT or not _independent_action(current):
        return None
    name = _RECIPIENT[visit['person']]
    activity = visit['activity']
    plain = {'に会え': 'に会う', 'と会え': 'と会う', 'と話せ': 'と話す', 'とおしゃべりでき': 'とおしゃべりする'}
    expected = re.compile(
        r'(?:(?:明日|あした|今度|週末)(?:は|に)?[、，,]?)?(?:久しぶりに|久々に)?'
        + re.escape(visit['person']) + rf'(?:{activity}る|{plain[activity]})(?:の|こと)が'
        + rf'(?P<degree>{_VISIT_DEGREE})?楽しみ(?:だ|です)?。?')
    earlier = _earlier_anticipation(current, records, expected, '喜び')
    degree = {'strong': 'とても', 'medium': '', 'weak': '少し'}
    joy = visit['joy'] or degree[levels['喜び']]
    sad = visit['sad'] or degree[levels['悲しみ']]
    meeting = (visit['interval'] or '') + name + visit['activity']
    later = f'{visit["later"]}は、{sad}{visit["feeling"]}かった'
    if levels['悲しみ'] == 'strong':
        text_now = (f'{meeting}て{joy}うれしかった一方で、{later}のですね。'
                    f'その{visit["feeling"]}さが少しでも和らぐよう、Emlisも願っています。')
    elif earlier and visit['interval']:
        text_now = (f'{visit["interval"]}{visit["activity"][1:]}て、{joy}うれしかったと聞いて、'
                    f'Emlisもうれしいです。{later}のですね。')
    elif visit['activity'].startswith(('と話', 'とおしゃべり')):
        text_now = (f'{meeting}たことが{joy}うれしかったのですね。'
                    f'{later}というお気持ちも、Emlisに伝わりました。')
    else:
        text_now = f'{meeting}て、{joy}うれしかったと伺って、Emlisも一緒に喜んでいます。{later}のですね。'
    if earlier:
        _, before, _ = earlier
        text_now = (f'前の記録では、{name}{visit["activity"]}るのを{before}楽しみにしていらっしゃいましたね。'
                    f'{text_now}')
    if comparison is not None:
        return _dated_anticipation(earlier, comparison, levels, '喜び', text, text_now)
    visible = _top_level_text(text)
    if not visible or text == text_now:
        return None
    if (earlier and not re.search(r'楽しみに|楽しみだ', visible)) or _VISIT_ADDITIONS.search(visible):
        return text_now
    for label, feeling in (('喜び', '嬉し|うれし|喜び'), ('悲しみ', '寂し|さみし|さびし|悲し')):
        for match in re.finditer(rf'(?:(?P<strong>とても|強い|大きな|すごく|かなり)|'
                                 rf'(?P<weak>少しの?|ちょっと|小さな))?(?:{feeling})', visible):
            if match.lastgroup and match.lastgroup != levels[label]:
                return text_now


_ACTIVITY = r'(?:運転|通勤|出勤|登校|外出|旅行|一人旅|出張|発表|面接|試験|テスト|本番|試合|練習|演奏|発表会|演奏会|打ち合わせ)'
_BEFORE_AND_AFTER = re.compile(
    rf'(?:(?P<occasion>(?:久しぶりの|久々の|初めての)?(?P<activity>{_ACTIVITY}))(?:です|でした)?[。、，,]\s*)?'
    rf'(?P<before>(?:(?:家|自宅|駅|会社)を出る|出かける|出発する|始まる|話す|乗る|行く|始める|'
    rf'(?P<subject>{_ACTIVITY})(?:の|する|が始まる))(?:前|直前|まで))は[、，,]?'
    rf'(?P<anxiety>{_VISIT_DEGREE})?(?P<feeling>不安|心配)(?:だった|でした)'
    r'(?:。\s*(?:でも|けれど)?|けれども?|けど|が)[、，,]?\s*'
    r'(?P<outcome>(?:無事に?|なんとか|何とか|やっと|予定通りに?|時間通りに?)?'
    r'(?:帰って(?:こられ|来られ|これ|き)|帰れ|戻って(?:こられ|き)|戻れ|着い|たどり着け|到着でき|'
    r'間に合っ|終わっ|終えられ|終え|話せ|伝えられ|説明でき|発表でき|演奏でき|弾け|歌え|やり切れ)'
    r'(?:て|たら|たときは))[、，,]?'
    rf'(?P<relief>{_VISIT_DEGREE}|心から)?(?P<reaction>ほっと|ホッと|安心)(?:した|しました)。?')
_ADDED_RESOLUTION = re.compile(
    r'乗り越え|勇気|絆|愛情|思いやり|責任感|成長|自信|成功体験|事前に|おかげ|からこそ|'
    r'のために|に違い|に備え|慎重|見事|証拠|平穏な|不安を抱えながら|不安(?:は|が|も)(?:消え|なくな|解消)|'
    r'不安を(?:感じてい|抱えてい)|安心させ|安心してくれ|してみてください')


def receive_timed_relief(current, text, records, *, comparison=None):
    """A concern before an event and relief at an outcome have different times and degrees."""
    from emlis_ai_grounded_observation_plan import _top_level_text
    from .natural_reply import _paired_strengths

    if set(current.get('emotions') or ()) != {'平穏', '不安'}:
        return None
    levels = _paired_strengths(current, '平穏', first='不安')
    scene = _BEFORE_AND_AFTER.fullmatch((current.get('memo') or '').strip())
    if (not levels or not scene or not _independent_action(current)
            or (scene['activity'] and scene['subject'] and scene['activity'] != scene['subject'])):
        return None
    activity = scene['activity'] or scene['subject']
    earlier = None
    if activity and records:
        expected = re.compile(
            r'(?:(?:明日|あした|今度|週末)(?:は|に|の)?[、，,]?)?'
            rf'(?P<topic>(?:久しぶり[にの]|久々[にの]|初めての)?{activity}(?:する(?:の|こと))?)[がは]'
            rf'(?P<degree>{_VISIT_DEGREE})?(?P<state>不安|心配)(?:だ|です)?。?')
        earlier = _earlier_anticipation(current, records, expected, '不安')
    worry = scene['anxiety'] or {'strong': 'とても', 'medium': '', 'weak': '少し'}[levels['不安']]
    relief = scene['relief'] or {'strong': '心から', 'medium': '', 'weak': '少し'}[levels['平穏']]
    stage = scene['before'] + 'は' + worry + scene['feeling'] + 'だった'
    trip = re.fullmatch(r'(母|父|妹|弟|姉|兄|友人|友達|娘|息子|子ども)を(駅|空港|学校|会社|バス停|実家|自宅)まで送(?:った|りました)。?',
                        (current.get('memo_action') or '').strip()) if activity == '運転' else None
    drive = f'{_RELATIVE_ADDRESS[trip[1]]}を{trip[2]}まで送った' if trip else ''
    lead = scene['occasion'] + 'で、' if scene['occasion'] else ''
    if scene['subject'] and scene['occasion']:
        lead = scene['occasion'].removesuffix(scene['subject'])
    if earlier:
        _, degree, prior = earlier
        lead = f'前の記録では、{prior["topic"]}が{degree}{prior["state"]}だったと伺いました。'
        lead += f'{drive}今回は、' if drive else '今回は、'
        if scene['before'].endswith('前'):
            stage = f'{scene["before"]}に{worry}{scene["feeling"]}があった'
    elif drive:
        lead += drive + 'のですね。'
    result = scene['outcome'] + relief + scene['reaction'] + 'した'
    if earlier:
        received = f'{lead}{stage}のですね。{result}と聞いて、Emlisも安心しました。'
    elif drive:
        received = f'{lead}{stage}けれど、{result}と伺い、Emlisも安心しました。'
    else:
        received = f'{lead}{stage}けれど、{result}のですね。Emlisもほっとしました。'
    if comparison is not None:
        return _dated_anticipation(earlier, comparison, levels, '不安', text, received)
    visible = _top_level_text(text)
    if not visible or text == received:
        return None
    if (_ADDED_RESOLUTION.search(visible) or scene['before'] not in visible or not polite_text(text)
            or (earlier and not re.search(r'以前|前回|前日の記録|前の記録', visible))
            or _wrong_degree(worry, visible)
            or (worry and worry + scene['feeling'] not in visible)
            or (relief and relief + scene['reaction'] not in visible)):
        return received


def _address_comparison(text, request):
    """An explanation belongs to its old occasion. Restore a dropped condition only there."""
    if not text or not getattr(request, 'eius_context_json', None):
        return None
    from .natural_reply import _eius_simple_comparison
    pair = [{}, {'content': request.writer_material_json}]
    if not _eius_simple_comparison(request, pair):
        return None
    paragraphs = re.fullmatch(r'(前回は[^。！？「」]+。)\s*(今回は[^。！？「」]+。)', text)
    if not paragraphs:
        return None
    then, now = paragraphs.groups()
    shown = json.loads(pair[-1]['content'])
    current = shown['今回お返事する記録']['本人の言葉'][0]
    note = shown['以前の記録とその補足'][0]['本人が後から教えてくれたこと'][0]
    if report := re.fullmatch(r'今回は、?(.+[ただ])と記録されています。', now):
        if report[1] in current and not re.search(r'[「」『』]|訂正|ではな|じゃな|つもり|予定|はず|かもしれ|らしい', current):
            now = '今回は' + report[1] + 'んですね。'
    reason = re.fullmatch(r'(ほっとした|安心した|うれしかった|嬉しかった)のは、?(私が)?'
                          r'([ぁ-んァ-ヶー一-龥々]{2,48}くれた)からです。?', note)
    if (reason and then.endswith('と教えてくれました。')
            and not re.search('ではなく|じゃなく|なかった|とは|指示|命令', note)):
        actor = 'ご自身が' if reason[2] else ''
        then = '前回' + reason[1] + 'のは、' + actor + reason[3] + 'からだったんですね。'
    return then + now if then + now != ''.join(paragraphs.groups()) else None


def _brief_contrast(current):
    """Express the selected feeling at its actual focus, preserving roles and tense."""
    memo, action = ((current.get(k) or '').strip().removesuffix('。') for k in ('memo', 'memo_action'))
    details = current.get('emotion_details') or ()
    if len(details) != 1 or current.get('emotions') != [details[0].get('type')]:
        return None
    mood = details[0]['type']
    degree = {'weak':'少し', 'medium':'', 'strong':'とても'}.get(details[0].get('strength'))
    if degree is None or not (memo and action) or re.search(r'[。！？「」『』\r\n]',memo + action):
        return None
    if mood == '悲しみ':
        weather = re.fullmatch(r'(?P<when>ずっと|前から|あんなに)?楽しみにしてい?たのに[、，]?(雨|雪|大雨|台風|強風)(?:だった|でした)?', memo)
        if weather and re.fullmatch(r'(?:今朝|朝|今日)?(?:窓の外|外|空)を(?:見た|見ました)', action):
            waiting = (weather['when'] or '') + '楽しみにしていた'
            view = action.removesuffix('見ました') if action.endswith('見ました') else action.removesuffix('見た')
            return f'{view}見たら{weather[2]}だったんですね。{waiting}分、{degree}残念でしたね。'
    if mood == '不安':
        event = re.fullmatch(r'(?P<place>(?:(?:今日|朝|昼|夕方|午後|午前)の)?(?:会議|授業|ゼミ|朝礼|集会|発表会))で'
                             r'(?P<topic>[^「」『』。がはをで、]{1,24}?)(?:について|を)(?P<verb>発表|説明|報告)(?:した|しました)?', action)
        if event and not re.search(r'ず|ない|なかった|(?:上司|同僚|友達|先生|母|父|部長|先輩|後輩|さん|彼女|本人)の代わりに', action):
            difficulty = re.fullmatch(r'(手|声|足)が震えて[、，]?(うまく|上手く)?(話せなかった|話せませんでした|言葉が出なかった)', memo)
            if difficulty:
                words = (difficulty[2] or '') + difficulty[3].replace('話せませんでした','話せなかった')
                return (f"{event['place']}で{event['topic']}について{event['verb']}したとき、"
                        f"{difficulty[1]}が震えて{words}んですね。{degree}不安でしたね。")
    if mood == '怒り':
        unwelcome = re.fullmatch(r'(休日|休みの日|休暇中|休憩中|夜中)(まで|にも|にまで)(連絡|仕事の連絡|電話|メール)が来るのは嫌(?:だ|です)?', memo)
        if unwelcome and re.fullmatch(r'(メッセージ|チャット|メール|アプリ|画面)を閉じ(?:た|ました)', action):
            return (f'{action.split("を")[0]}を閉じたんですね。'
                    f'{unwelcome[1]}{unwelcome[2]}{unwelcome[3]}が来るのは、{degree}腹が立ちますよね。')
    if mood == '喜び' and memo in ('続きを読みたい', '続きを読みたいです', '続きが読みたい'):
        bookshop = re.fullmatch(r'((?:(?:駅|近所|街|商店街|学校|大学)の)?(?:本屋|書店|図書館))に立ち寄(?:った|りました)', action)
        if bookshop:
            return f'{bookshop[1]}に立ち寄ったんですね。続きを読みたいという言葉から、{degree}楽しみにしているのが伝わってきます。'
    return None


def _declined_invitation(current):
    """A wish and a check before declining do not imply a forced decision."""
    if current.get('emotions') != ['悲しみ']:
        return None
    details = current.get('emotion_details') or []
    if len(details) != 1 or details[0].get('type') != '悲しみ':
        return None
    degree = {'weak': '少し', 'medium': '', 'strong': 'とても'}.get(details[0].get('strength'))
    words = re.fullmatch(
        r'(?P<degree>本当に|本当は|ほんとは|ほんとうに|ずっと|すごく)?'
        r'(?P<wish>行き|参加し)(?:たかった|たかったです)(?:けれども?|けど|のに|[。．.]\s*(?:でも|だけど)?)'
        r'[、，]?\s*(?P<limit>(?:当日までに|それまでに)?(?:最後まで読め|読み切れ|読み終えられ|読み終われ|準備が間に合い|時間が取れ|都合がつき))'
        r'そうに(?:は|も)?(?:なかった|ありませんでした)[。．.]?', (current.get('memo') or '').strip())
    if not words or degree is None:
        return None
    from .deep_insight_decisions import InvitationReply, task_replies
    from .spoken_words import _person
    choices = task_replies((current.get('memo_action') or '').strip())
    if len(choices) != 1 or not isinstance(choices[0], InvitationReply):
        return None
    choice = choices[0]
    if choice.act not in ('断った', '断りました') or not choice.checked:
        return None
    if '読' in words['limit'] and choice.task != '読書会':
        return None
    wish = (words['degree'] or '') + words['wish'] + 'たかった'
    return (f"{_person(choice.requester)}に誘われた{choice.task}、{wish}んですね。"
            f"{choice.checked}うえでお断りしたけれど、{words['limit']}そうになかったこと、{degree}残念でしたね。")


def _history_opening(text, source, request):
    """A plain comparison must not erase a separately supported first sentence."""
    from .diary_alignment import _GUARD, _SPEECH
    from .diary_evidence import _UNSAFE_TEXT
    from .observation_setting import _single_setting

    if (not source.get('past_user_records') or getattr(request, 'eius_context_json', None)
            or getattr(request, 'recipient_display_name_call', None)
            or any(source.get(k) for k in ('current_answers', 'interpretation_corrections',
                    'user_frame_feedback', 'response_purpose', 'watashi_map_reception', 'kokoro_comparison'))):
        return
    current = source.get('current') or {}
    memo = current.get('memo') or ''
    topic = _single_setting(current)
    if (not topic or current.get('memo_action') or current.get('emotions') != ['喜び']
            or current.get('emotion_details') != [{'type': '喜び', 'strength': 'medium'}]
            or _GUARD.search(memo) or _SPEECH.search(memo) or _UNSAFE_TEXT.search(memo)
            or re.search(r'の話|によれば|の言葉|の手紙|の日記|聞いた|語っ|言っ|続けた|引用|書いてあった', memo)):
        return
    # Only the person's own final appraisal in the currently admitted memo.
    # No inferences from a shared word in the earlier records or in the tail.
    last = memo.strip().removesuffix('。').rsplit('。', 1)[-1].strip()
    match = re.fullmatch(
        r'(?:(?:早く|速く|時間内に|予定より早く)(?:終わった|済んだ|終えた|できた)ことよりも?、)?'
        r'(今回|今日)は(自分(?:から|で)[一-龥々ぁ-んァ-ヶー]{2,42}たことが(?:うれし|嬉し)かった)(?:です)?', last)
    if not match:
        return
    opening, _, tail = text.partition('。')
    point = opening.removeprefix(topic + 'の場面で、').removeprefix(match[1] + 'は')
    if not tail.strip() or point not in (match[2] + 'のですね', match[2] + 'んですね'):
        return
    writer = json.loads(getattr(request, 'writer_material_json', None) or '{}')
    records = writer.get('records') or []
    if (len(records) < 2 or records[0].get('scope') != 'CURRENT_INPUT'
            or any(record.get('scope') != 'PAST_RECORD' for record in records[1:])
            or writer.get('response_purpose') or writer.get('watashi_map_reception')
            or writer.get('initial_observation_follow') or writer.get('user_frame_feedback')
            or records[0].get('source_updates') or records[0].get('conflicts')):
        return
    fields = records[0].get('active_fields') or []
    if (len(fields) == 1 and fields[0].get('source_role') == 'ORIGINAL_INPUT'
            and fields[0].get('field_path') == 'memo' and fields[0].get('text') == memo
            and records[0].get('metadata') == {k: current.get(k) for k in
                ('created_at', 'category', 'emotions', 'emotion_details')}):
        return opening + '。'


def _linked_reflection(text):
    """Join a plain description to its own polite continuation, never a quotation.

    Only change punctuation in a single paragraph. The following clause
    must refer back explicitly, with no new speaker or reversals.
    """
    from emlis_ai_grounded_observation_plan import _top_level_text

    visible = _top_level_text(text)
    if not visible:
        return None
    changes = []
    for part in _SENTENCE.finditer(visible):
        end = part.end()
        # A demonstrative must introduce the very next clause. Require
        # that clause to be polite by itself and keep quotation boundaries.
        # Do not guess from a dictionary of scene-specific verb endings.
        following = _SENTENCE.match(visible, end + 1)
        if (visible[end:end+1] != '。' or not following
                or not re.match(r'(?:そんな|その|そうした|こうした)(?:ふうに|風に|[ぁ-んァ-ヶ一-鿿々ー]{1,25}(?:が|は|を|も|に|へ|で|こそ))', following[0])
                or not _POLITE.search(following[0].rstrip())):
            continue
        line = part[0].strip()
        if (not 3 <= len(line) <= 100 or _POLITE.search(line)
                or re.search(r'(?:なさい|ください|しろ|せよ|すべき|だろう|とのこと|と聞いた|らしい|です|ます|でしょう|という話)$|命令|Emlis|[?？]', line)
                or not re.search(r'[ぁ-んァ-ヶ一-鿿々ー]$',line)
                or re.search(r'(?:そんな|その|そうした|こうした)(?:ことはない|はずはない|わけでは|ふうには|風には|後[、でに]|あと[、でに]|翌|一方|日[はも]|人[はが]|頃)', following[0])):
            continue
        changes.append(end)
    if not changes:
        return None
    chars = list(text)
    for end in changes:
        chars[end] = '、'
    return polite_text(''.join(chars))


def _independent_feeling(text, request, source):
    """Retain one complete, independently grounded sentence from an admitted reply.

    A disfluent preface can contain a different time or person. Never splice
    it into a later contrast, and never use a sentence from a rejected draft.
    """
    from .long_entry import eligible
    from .diary_attention import unsupported
    from .diary_evidence import _UNSAFE_TEXT
    from emlis_ai_grounded_observation_plan import _top_level_text

    if source.get('current_answers') or not eligible(request):
        return None
    current = source['current']
    mood = {('喜び',): 'うれし|嬉し', ('悲しみ',): '悲し|寂し'}.get(tuple(current.get('emotions') or []))
    if not mood:
        return None
    memo = _top_level_text(current.get('memo') or '')
    action = _top_level_text(current.get('memo_action') or '')
    visible = _top_level_text(text)
    if not memo or action is None or not visible or re.search('撤回|訂正|言い直|嘘だった|違った|勘違い', memo):
        return None
    if not re.search(r'(?:'+mood+r')(?:い|かった)',memo):
        return None
    candidates = []
    for part in _SENTENCE.finditer(visible):
        line = text[part.start():part.end()].strip()
        if not line.startswith(('でも、', 'そして、', '一方で、', 'それでも、')):
            continue
        line = line.split('、', 1)[1]
        if (not 15 <= len(line) <= 112 or _UNSAFE_TEXT.search(line)
                or not re.search(r'ことが、?(?:とても|本当に|純粋に|何よりも){0,2}(?:'+mood+r')(?:かった|い)(?:の|ん)ですね$', line)
                or re.search(r'それ|あれ|その|あの|以前|昔|前回|昨日|だったら|らしい|だから|かもしれ|と言|って言|と聞|私|僕|母は|父は|さん[がは]|未定|わからな', line)
                or unsupported(line+'。',current)):
            continue
        # Independent concrete anchors, with any named party in this record.
        tokens = re.findall(r'[一-鿿々ァ-ヶー]{2,}(?:さん|くん|ちゃん)?',line)
        if (len({s for s in tokens if s in memo+action}) < 2
                or any(s not in memo+action for s in tokens if s.endswith(('さん','くん','ちゃん')))):
            continue
        candidates.append(line+'。')
    return candidates[0] if len(candidates) == 1 else None


def _revisited_joy(text, request, source):
    """A writer may revisit a discovery or only want to do so. Keep the original verb."""
    current = source['current']
    memo = current.get('memo') or ''
    if (not re.search(r'何(?:度|回)も', memo) or len(memo) > 120
            or current.get('emotions') != ['喜び'] or current.get('memo_action')
            or not getattr(request, 'writer_material_json', None)
            or not getattr(request, 'polite_observation', False)
            or request.eius_reread or request.eius_context_json or request.account_scope
            or any(source.get(k) for k in ('current_answers', 'prior_answers', 'past_user_records',
                    'interpretation_corrections', 'user_frame_feedback', 'watashi_map_reception',
                    'kokoro_comparison', 'response_purpose'))):
        return None
    from .diary_attention import _source_fields
    from .diary_evidence import _UNSAFE_TEXT
    from .diary_follow import _checked
    from emlis_ai_grounded_observation_plan import _top_level_text

    writer = json.loads(request.writer_material_json)
    fields = _source_fields(writer)
    if (not fields or fields[0].get('memo') != memo or fields[0].get('memo_action')
            or any(current.get(k) != writer['records'][0]['metadata'].get(k)
                   for k in ('created_at', 'category', 'emotions', 'emotion_details'))
            or _UNSAFE_TEXT.search(memo) or _top_level_text(memo) != memo):
        return None
    # Two consecutive statements by the author, with an explicit link to joy.
    # Do not complete the verb from a stem or turn a number of wishes into acts.
    pair = re.fullmatch(
        r'([一-龥々ァ-ヶーぁ-ん、]{3,55}(?:た|んだ))。[\n ]*'
        r'(?:嬉し|うれし)くて、?(何(?:度|回)も[一-龥々ァ-ヶーぁ-ん]{1,24}(?:た|だ|たい))。?', memo)
    if not pair:
        return None
    moment, again = pair.groups()
    if (re.search('と言|って言|と話|という|と聞|そうだ|ようだ|らしい|誰か|兄弟|家族が|自分以外|'
                  'さん|[父母姉妹兄弟娘彼友君親人](?:が|は|も)|私たち|一緒に|みんなで|嬉し|うれし|'
                  'なかった|ない|悲し|嫌な|つらい|けれど|だったら|願い|つもり|想像|冗談|夢だ', moment)
            or re.search('が|は|と言|と聞|らしい|そうだ|ほしかった|たかった|つもり|なかった|という|夢だ|ふり|たがっ|と話|なかっ|'
                         '欲しい|なりたい|ようだ|と言わ|いない|られた|された|くれた|もらった|[父母姉妹兄弟]', again)):
        return None
    draft = _top_level_text(text)
    if not draft or re.search('わけでは|とは限ら|[？?]', draft):
        return None
    wish = again.endswith('たい')
    extra = re.search('愛おし|大切|かけがえ|幸せ|目に浮か|姿が|真っ直ぐ|心の支え|特別なもの|してしまうほど|思い出深', draft)
    if not extra and (again in draft or not wish and not re.search('たくな|たい|たかった', draft)):
        return None
    details = current.get('emotion_details') or []
    if len(details) != 1 or details[0].get('type') != '喜び':
        return None
    # Leave the quotation untouched, including the distinction between
    # a completed action and a wish. Keep the event in the writer's order.
    moment = re.sub(r'てた$', 'ていた', moment)
    moment = re.sub(r'(?<![一-龥々])(祖父|祖母)の',
                    lambda m: ('おじいさん' if m[1] == '祖父' else 'おばあさん') + 'の', moment)
    if moment.startswith('自分の'):
        moment = 'ご自身の' + moment[3:]
    if wish:
        last = f'「{again}」という言葉から、そのときのうれしさがEmlisにも伝わってきます。'
    elif '初めて' in moment and details[0].get('strength') != 'weak':
        last = f'「{again}」というお話に、Emlisまでうれしくなりました。'
    elif details[0].get('strength') == 'strong':
        last = f'「{again}」と伺って、どれほどうれしかったかがEmlisにも伝わってきました。'
    else:
        last = f'「{again}」というところに、そのときの喜びが表れていますね。'
    return _checked(f'{moment}んですね。{last}', current)


def _receive_selected_feelings(text, source, request):
    """Keep the admitted scene. A second selection supplies no event or date."""
    from .observation_focus import _paired_reaction
    pair = _paired_reaction(source, request)
    if not pair or not text or re.search(r'[「」『』？?]', text):
        return
    reaction, second, other, level = pair
    first, _, follow = text.partition('。')
    # Only touch a reply that already received the named feeling with its
    # own degree. Preserve a natural paraphrase and do not add it twice.
    if reaction not in first or '。' in follow.strip().rstrip('。'):
        return
    alternate = {'喜び': r'嬉し|うれし|喜び', '悲しみ': r'悲し|寂し|さみし|さびし|かなし',
                 '平穏': r'穏やか|平穏', '不安': r'不安|心配', '怒り': r'怒り|腹立'}[other]
    if re.search(alternate, first):
        return
    # The second mood was selected, not described in the diary. Do not
    # attribute it to a particular action or say the writer explained it.
    linked = re.search(r'た(?:際|とき|時|瞬間|ことで|ことに|あと|後)|からこそ|のせい|による|きっかけ|'
                       r'綴った|書いてくださった|お話ししてくださった', follow)
    repeated = '伝わって' in follow and '届き' in follow
    if not linked and not repeated and re.search(alternate, follow):
        return
    if level == 'weak' and other in ('悲しみ', '喜び'):
        quality = '悲しい' if other == '悲しみ' else 'うれしい'
        return f'{first}。少し{quality}気持ちもあるのですね。'
    return first + '。' + second + ('も伝わってきました。' if level == 'strong' else 'もあるのですね。')


def respectful_observation(text, request, *, initial):
    """Work only on an admitted reply and its current authorized material."""
    source = json.loads(request.material_json)
    current = source.get('current', {})
    # This reconstruction uses only the two authorized sources, never
    # a draft's quotes. The diary check below has only the current input.
    if initial and getattr(request, 'eius_context_json', None):
        from .history_explained_time import receive as receive_explained_time
        if explanation := receive_explained_time(text, source, request):
            return explanation
    if initial and '喜び' in (current.get('emotions') or ()):
        if revisited := _revisited_joy(text, request, source):
            return revisited
        from .shared_joy import receive as receive_shared_joy
        if shared := receive_shared_joy(text, source, request):
            return shared
    if getattr(request, 'diary_attention', False):
        from .diary_attention import unbound_perception, unsupported as unsupported_diary
        if unsupported_diary(text, current):
            return _source_reception(source)
        text = unbound_perception(text, current)
    polite = polite_text(text)
    if not polite and (getattr(request, 'long_entry', False) or source.get('current_answers')):
        polite = _linked_reflection(text)
    if initial and polite and len(current.get('emotions') or ()) == 2:
        if received := _receive_selected_feelings(polite, source, request):
            return received
    from .commitment_review import receive_review
    from .observation_focus import receive_short_record
    from .accepted_request import receive as receive_request
    from .spoken_words import receive as receive_words
    grounded = (_address_comparison(polite, request) or receive_words(source, polite)
                or receive_request(source, polite) or receive_short_record(source, polite)
                or receive_review(source, polite))
    if grounded:
        # Keep the original quote that was issued as part of the receipt.
        writer = json.loads(getattr(request, 'writer_material_json', None) or '{}')
        excerpt = (writer.get('initial_observation_follow') or {}).get('excerpt')
        if excerpt:
            prefix = f'「{excerpt}」\n\n'
            if not text.startswith(prefix) or excerpt.removesuffix('。') in grounded:
                return polite
            return prefix + grounded
        return grounded
    if initial and not any(source.get(field) for field in (
            'current_answers', 'interpretation_corrections', 'user_frame_feedback')):
        if not source.get('past_user_records') and not source.get('watashi_map_reception') and not getattr(request, 'eius_context_json', None):
            if invitation := _declined_invitation(current):
                return invitation
        if getattr(request, 'brief_free_turn', False) and not source.get('past_user_records'):
            if contrast := _brief_contrast(current):
                return contrast
        from .natural_reply import receive_named_concern
        from .observation_action_context import receive_action_context

        action = receive_action_context(current, text, source.get("past_user_records") or ())
        if action:
            return action

        visit = receive_visit(current, text, source.get('past_user_records') or ())
        if visit:
            return visit
        relief = receive_timed_relief(current, text, source.get('past_user_records') or ())
        if relief:
            return relief
        paired = receive_named_concern(current, text, records=source.get('past_user_records') or ())
        if paired:
            return paired
        joy = receive_joy(current, text, source.get('past_user_records') or ())
        if joy:
            return joy
    if initial and not any(source.get(field) for field in (
            'current_answers', 'past_user_records', 'interpretation_corrections', 'user_frame_feedback')):
        from .initial_observation_scope import receive_initial_scope

        received = receive_initial_scope(current, text, request=request) or separate_concern(current, text)
        if received:
            return received
    if initial and unresolved_wish(source):
        unsupported = _unwritten_conclusion(text, current)
        if unsupported and not source.get('past_user_records') and (wish := _open_wish(current)):
            return (f'{wish["aim"]}一方で、{wish["still"] or ""}{wish["state"]}いるのですね。'
                    'どちらのお気持ちも、Emlisは大切に受け止めています。')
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
    if not polite and initial:
        opening = _history_opening(text, source, request)
        if opening:
            return opening
    if getattr(request, 'long_entry', False):
        from .long_entry import preserve_distinction, recover

        grounded = preserve_distinction(request, polite) if polite else recover(request)
        if not grounded and not polite:
            grounded = _independent_feeling(text, request, source)
        if grounded:
            return grounded
    return polite or _source_reception(source)
