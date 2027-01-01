"""Keep a choice the writer wondered about separate from another person's response."""
import json
import re

from .diary_evidence import _UNSAFE_TEXT
from .observation_setting import _single_setting
from .spoken_words import _PERSON

_OTHER = re.compile(rf'(?:{_PERSON}|弟|妹|娘|息子|祖父|祖母|子ども|子供|仲間|お客さん|[一-龥々]{{1,5}}さん)(?=が|は|に|と|の)')
_OPEN = re.compile(r'(?:かな[あぁ]?|だろうか|迷って(?:い)?る|悩んで(?:い)?る)(?:[。！!\s]|$)')
_CHOICE = re.compile(r'(?:迷っ(?:て|た末に)|悩ん(?:で|だ末に))(?:結局|やっと|最後に|最終的に|思い切って|そのまま|、){0,2}(?:残した|選んだ|決めた|変えた|直した|作った|つけた|付けた)(?!い|ら|かった|く|そう|つもり|はず|わけ|ふり|と聞|らしい)')
_EXCLUDE = re.compile(r'言われたそう|らしい|によると|とのこと|訂正|聞いた話|だったら|わけでは|とは限|勘違い')
_DETAIL = '今回は、現在の記録で、本人が迷った末に選んだ細部と、それに対して相手が実際にしたことを大切にしてください。前の記録に同じものについての迷いがあれば、その原文を短く正確に引用し、以前そう書いていたことを振り返ります。つながりが確かでなければ今の話だけに応じます。本人と一緒にその場面を喜ぶ自然な二文を、どちらも丁寧語で返します。日付や経過、因果関係、相手の内心や意図は書かず、喜びの強さを足しません。'


def _entry(source, request, *, comparison=False):
    if (not getattr(request, 'writer_material_json', None) or getattr(request, 'eius_context_json', None)
            or getattr(request, 'eius_reread', False) or getattr(request, 'recipient_display_name_call', None)
            or getattr(request, 'account_scope', False) or getattr(request, 'long_entry', False)
            or any(source.get(k) for k in ('current_answers', 'prior_answers', 'interpretation_corrections',
                                           'user_frame_feedback', 'watashi_map_reception', 'response_purpose',
                                           'kokoro_comparison'))):
        return
    current = source.get('current') or {}
    if (current.get('emotions') != ['喜び'] or current.get('is_secret')
            or not current.get('memo') or not current.get('memo_action')):
        return
    words = current['memo'] + '。' + current['memo_action']
    # A single utterance in the action field may accompany the
    # writer's comparison. Only the writer's separate memo can be
    # quoted in that reading. Screen the utterance itself as well.
    inspect = words
    if comparison and re.fullmatch(r'[^「」]{2,100}「[^「」]{1,60}」(?:って|と話した|と言った)?。?', current['memo_action']):
        inspect = current['memo'] + '。' + current['memo_action'].replace('「', '').replace('」', '')
    if len(words) > 400 or _UNSAFE_TEXT.search(inspect) or _EXCLUDE.search(words):
        return
    from .shared_joy import _bound_joy_fields
    if _bound_joy_fields(source, request, current):
        return current


def _pair(source, request):
    if len(source.get('past_user_records') or []) != 1:
        return
    current = _entry(source, request)
    if not current:
        return
    from .kokoro_history import _bound_fields
    record, = source['past_user_records']
    old = record.get('original') or {}
    earlier = old.get('memo') or ''
    action = old.get('memo_action') or ''
    if (old.get('is_secret') or not earlier or not action
            or not _single_setting(current) or _single_setting(current) != _single_setting(old)
            or old.get('emotions') != ['喜び'] or len(earlier) + len(action) > 400
            or _UNSAFE_TEXT.search(earlier + action) or _EXCLUDE.search(earlier + action)
            or getattr(request, 'eius_record_ids', ()) != (record.get('input_id'),)):
        return
    view = json.loads(request.writer_material_json)['records'][1]
    if _bound_fields(old, view, ['memo', 'memo_action']):
        return old


def guidance(source, request):
    """A cue to read both fields, never evidence that the two events are related."""
    current = source.get('current') or {}
    memo = current.get('memo') or ''
    choice = _CHOICE.search(memo)
    if not choice:
        return
    old = _pair(source, request)
    if not old or not _OPEN.search(old['memo']):
        return
    earlier, action = old['memo'], old['memo_action']
    # Another speaker's choice, a reported choice and an intention
    # cannot establish that the diarist actually made this decision.
    leading = re.split(r'[。！？\s]', memo[:choice.start()])[-1]
    if (_OTHER.search(leading) or re.search(r'という話|と聞|そうだ|とはいえ|だったら|ならば|のではな|のじゃな|とは言|とはい', memo)
            or re.search(r'[^私僕]が(?:ずっと|散々|さんざん|少し)?$', leading)
            and not re.search(r'(?:わたし|自分)が(?:ずっと|散々|さんざん|少し)?$', leading)):
        return
    now = current['memo'] + '。' + current['memo_action']
    then = earlier + '。' + action
    people = set(_OTHER.findall(now))
    # A shared person or category alone is insufficient. Short nouns
    # need an explicit particle and the same participant as well.
    common = any(w in now and w not in people for w in re.findall('[一-龥々ァ-ヶー]{2,}', action))
    noun = any(re.search('(?<![一-龥々])' + w + '[はがのもをにとでっ]', now)
               for w in re.findall(r'(?<![一-龥々])([一-龥])(?=[はがのもをにとでっ])', then)
               if w not in '私僕家今時日気手事人' and w not in people)
    if not people or not (common or (people & set(_OTHER.findall(then)) and noun)):
        return
    return _DETAIL


def _earlier_question(source, request, current, draft):
    """Recall a prior open question without claiming the change worked."""
    from .observation_voice import polite_text
    if not re.search('つなが|繋が|功を奏|おかげ|実を結|報われ', draft):
        return
    old = _pair(source, request)
    if not old:
        return
    memo, event = current['memo'], current['memo_action']
    earlier, work = old['memo'], old['memo_action']
    if re.search('おかげ|つなが|繋が|だから|だったら|だろう|かもしれ|らしい|ではない|じゃない', memo + event):
        return
    # Two distinct, specific elements of the scene must occur in the
    # two original action fields. A topic label or a person's name
    # cannot establish this connection on its own.
    common = {w for w in re.findall('[一-龥々ァ-ヶー]{2,}', work)
              if w in event and w not in ('今日', '昨日', '明日', '今回', '自分', '一緒', '時間', '最初', '最後')
              and not _OTHER.search(w + 'が')}
    if len(common) < 2 or not any(w in draft for w in common):
        return
    doubts = [q.strip() for q in re.split('[。！!\n]', earlier) if _OPEN.search(q)]
    if (len(doubts) != 1 or not re.fullmatch(r'[^「」]{4,35}かな[あぁ]?', doubts[0])
            or re.search('と言|って|との|聞い|話し|書いて|だそう', earlier)):
        return
    parts = [line.strip() for line in re.split(r'[。！!\n]', memo) if line.strip()]
    if (len(parts) < 2 or not (feeling := re.fullmatch(r'(?:見|聞い|聴い)てい?る(?:私|僕|自分)の(?:方|ほう)が'
                                         r'(わくわく|ワクワク|うきうき|ウキウキ)した', parts[-1]))):
        return
    # Both quotations must come from a single field, in different
    # records. The reader's own feeling remains attached to watching.
    point = parts[-2]
    if not (4 <= len(point) <= 30 and re.search(r'また|もう一度|もう一回|二度|何度', point)
            and not re.search('なかっ|ない|せず|なら|かも|そうだ|たら|って言', point.removeprefix('しかも'))):
        return
    response = (f'以前、「{doubts[0]}」と書いていましたね。'
                f'「{point}」のところを読んで、Emlisまで{feeling[1]}しました。')
    return response if polite_text(response) == response else None


def _relative_memory(text, source, request):
    """Remembering better does not imply being the only one who remembers."""
    if not re.search('自分だけ|ご自身だけ|あなただけ|とても', text):
        return
    memo = (source.get('current') or {}).get('memo') or ''
    evidence = re.fullmatch(
        r'([^。！？]{0,18}(?:私|僕|わたし|自分)の(?:方|ほう)がよく覚えて(?:い)?る)と思って(?:い)?た。'
        r'([^。！？]{2,30}にも(?:分か|わか)るんだね)。((?:なんか|ちょっと|少し)(?:嬉し|うれし)い)。?', memo)
    if not evidence or re.search('だけ|と聞|と言|本当は|実は|けど|なのに|冗談|かも', memo):
        return
    current = _entry(source, request, comparison=True)
    if not current or not _OTHER.search(evidence[2].replace('ちゃんにも', 'にも').replace('さんにも', 'にも')) or re.search(
            '否定|らしい|と言ってない|とは言|聞いた話|って聞|だったら|たそう', current['memo_action']):
        return
    from .diary_follow import _checked
    return _checked(f'「{evidence[1]}」と思っていたんですね。'
                    f'「{evidence[2]}」と気づいて、{evidence[3]}んですね。', current)


def receive(text, source, request):
    """Never append a guessed trait, favourite or cause to an already complete scene."""
    from .diary_follow import _checked
    if memory := _relative_memory(text, source, request):
        return memory
    if not re.search(r'お気に入り|穏やか|心地よ|優しさ|こだわり|伝わった|届いていた|大切にしていた|とても|幸せ|心強|さっき|先ほど|つなが|繋が|功を奏|おかげ|実を結|報われ', text):
        return
    current = _entry(source, request)
    if not current:
        return
    memo, event = current['memo'], current['memo_action']
    words = memo + '。' + event
    if ('さっきまで' in text and text.count('さっきまで') == 1 and (past := _pair(source, request))
            and not re.search('さっき|先ほど|直前|ついさっき', words + past['memo'] + past['memo_action'])):
        # Two details found only in the earlier record. Neither a recent
        # time nor a duration follows from having done the activity.
        prefix, _, tail = text.partition('さっきまで')
        anchors = {w for w in re.findall('[一-龥々ァ-ヶー]{2,}', past['memo_action'])
                   if w in tail[:18] and w not in words and not _OTHER.search(w + 'が')
                   and w not in ('時間', '調整', '練習', '変更', '作業', '昨日', '今回', '以前', '趣味')}
        if (len(anchors) >= 2 and prefix.rstrip().endswith('。') and tail.startswith(tuple(anchors))
                and not re.search('否定|ではな|じゃな|という話|らしい|と思ったけど', tail)):
            from .observation_voice import polite_text
            retold = prefix + '以前、' + re.sub(r'(?:とても)?(?:嬉し|うれし)い喜びへと', '喜びへと', tail)
            if polite_text(retold) == retold:
                return retold
    if source.get('past_user_records') and (memory := _earlier_question(source, request, current, text)):
        return memory
    if source.get('past_user_records') and guidance(source, request):
        # Keep a bounded recollection and the observation itself. A later
        # interpretation is not proof of what the listener understood.
        from .observation_voice import polite_text
        old = source['past_user_records'][0]['original']
        history = old['memo'] + '。' + old['memo_action']
        # A short hesitation from a prior record can be retold as "just
        # now", or slightly paraphrased inside quotes. Only restore a
        # unique literal match, never an invented quote, speaker or time.
        original = text
        if (not polite_text(text) or not text.endswith('。') or re.search(r'昨日|[？?]', text)):
            return
        quoted = re.search(r'(?:^|[。\n])(?:さっき|先ほど)は、?「([^「」]{3,28})」と(?:迷|悩)', text)
        if quoted and not re.search('さっき|先ほど', history + words):
            # Keep particles and elongation as the diarist wrote them.
            def plain(s):
                return re.sub(r'(?<=[一-龥])を(?=[一-龥])', '', s, count=1).removesuffix('あ').removesuffix('ぁ')
            options = [frag for frag in re.split(r'[。、！\n]', old['memo'])
                       if _OPEN.search(frag) and plain(frag) == plain(quoted[1])]
            if len(options) == 1 and quoted[1] not in words:
                text = (text[:quoted.start()] + ('。' if quoted[0].startswith('。') else '')
                        + '以前は「' + options[0] + text[quoted.end(1):])
        if (re.search('さっき|先ほど', text)
                or any(not any(q in field for field in (old['memo'], old['memo_action'], memo, event))
                       for q in re.findall('「([^」]+)」', text))):
            return
        parts = [line.strip() for line in text[:-1].split('。') if line.strip()]
        for i, line in enumerate(parts[1:], 1):
            if not re.search('伝わった|届いていた|大切にしていた|とても(?:嬉し|うれし|幸せ)', line):
                continue
            opening = '。'.join(parts[:i]) + '。'
            if (len(opening) <= 136 and polite_text(opening) == opening
                    and re.search('迷|悩', opening) and re.search('残し|決め|選ん', opening)
                    and any(word in opening for word in _OTHER.findall(words))
                    and re.search('嬉し|うれし|くれ|もら|くださ', opening)
                    and not re.search('じゃない|ではない|けれど|かもしれ|ただし|本当は', '。'.join(parts[i:]))):
                return opening
        if text != original and polite_text(text) == text:
            return text
        return
    if (source.get('past_user_records') and re.search('先ほど|さっき', text)
            and re.search(r'誘ってくれた|誘われた', event)
            and re.search(r'待ち遠しい|楽しみ', memo)
            and (old := _pair(source, request))
            and not re.search('先ほど|さっき|以前|もう一度|初めて', words + old['memo'] + old['memo_action'])):
        # The invitation is real. Joining is still ahead. Keep a
        # place-specific feeling distinct from a later thought.
        before = re.fullmatch(r'[^。！？]{2,44}。([^。！？]{4,34}(?:照れる|緊張する|恥ずかしい))。?', old['memo'])
        today = re.fullmatch(r'([^。！？]{3,22}ていいんだな)。([^。！？]{2,24}(?:待ち遠しい|楽しみ))。?', memo)
        same = any(w in event and w in text and w not in ('練習', '時間', '今日', '昨日', '自分', '一緒')
                   for w in re.findall(r'[一-龥々ァ-ヶー]{3,}', old['memo_action']))
        if (before and today and same and '誘' in text and today[1] in text
                and not re.search('なら|なかっ|なかった|だそう|らしい|やめた|断った|保留|まだ|かも', words)
                and not _OTHER.search(before[1])):
            return (f'以前は「{before[1]}」と書いていましたね。'
                    f'今回のお誘いに「{today[1]}」と感じて、{today[2]}{"な" if today[2].endswith("楽しみ") else ""}んですね。')
    if (not source.get('past_user_records') and '優しさ' in text and not re.search('やさし|優し|親切', words)
            and _CHOICE.search(memo) and '気づ' in memo):
        first, sep, tail = text.partition('。')
        if sep and '気づ' in first and '優しさ' in tail and any(w in first for w in _OTHER.findall(words)):
            return _checked(first + '。', current)
    if ('心強' in text and not re.search('心強|安心|ほっと|励ま', words)
            and (shared := re.fullmatch(r'([^。！？]{3,34}の[、は]?(?:私|わたし|僕|自分)だけ(?:じゃ|では)なかった)。'
                                       r'((?:少し|ちょっと)(?:嬉しい|うれしい|嬉しかった|うれしかった))。?', memo))
            and re.search('二人とも|ふたりとも|同じ', event)):
        return _checked(f'「{shared[1]}」と気づいたことが、{shared[2]}んですね。', current)
    old_fields = [r.get('original') or {} for r in source.get('past_user_records') or []]
    # A preference explicitly attached to a different sample
    # does not make the item being used for the first time a favourite.
    def preferences(record):
        original = (record.get('memo') or '') + '。' + (record.get('memo_action') or '')
        if '見本' not in words and '見本' not in text:
            original = re.sub('見本の(?:ほう|方)が好き', '', original)
        return re.search('好き|嫌い|大切|大事|好み|気に入', original)

    if ('お気に入り' in text and not any(
            preferences(r)
            for r in old_fields) and 'お気に入り' not in words and '気に入' not in words
            and not re.search('好き|嫌い|大切|大事|好み', words)
            and re.search('初めて|はじめて', event)):
        # Only the last sentence, and only if joy and an actual detail
        # remain in the earlier sentences.
        first, sep, _ = text.rstrip('。').rpartition('。')
        if (sep and 'お気に入り' not in first and re.search('うれし|嬉し|喜び', first)
                and any(w in first for w in re.findall('[一-龥々ァ-ヶー]{2,}', memo))):
            return _checked(first + '。', current)
    if (not source.get('past_user_records') and re.search('穏やか|心地よ', text)
            and not re.search('穏やか|心地よ|のんびり|落ち着|ゆっくり', words)):
        contrast = re.fullmatch(r'(?:(?:久しぶり|久々|初めて|今日|きょう)の([一-龥々ァ-ヶー]{2,10})。)?(?:きょうは|今日は)?([^。！？、]{2,24}なかった)(?:けど|けれど)、?'
                                r'((?:なんか|なんだか)?(?:いい|良い|楽しい|面白い)(?:日|一日|時間)だった)。?', memo)
        if contrast and not _OTHER.search(memo) and not re.search('はず|と言|って|そうだ|のに|じゃな|わけ|かな|そうで|じゃなく', words):
            scene = f'{contrast[1]}で' if contrast[1] else ''
            return _checked(f'{scene}{contrast[2]}んですね。'
                            f'それでも「{contrast[3]}」と伺って、Emlisもうれしくなりました。', current)
