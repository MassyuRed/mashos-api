"""Use a selected setting to situate an action, never to supply a motive."""
from __future__ import annotations

import re

# These are broad topics, not people, locations or inferred events.
_TOPICS = {
    '仕事': 'お仕事', '学習': '勉強', '趣味': '趣味', '生活': '日々の暮らし',
    '健康': '健康', '恋愛': '恋愛', '人間関係': '人との関わり',
    '価値観': '大切にしていること', '人生': '人生',
}


def _single_setting(original):
    labels = original.get('category')
    if not isinstance(labels, (list, tuple)) or len(labels) != 1:
        return ''
    return labels[0] if isinstance(labels[0], str) and labels[0] in _TOPICS else ''


def _context(setting):
    if setting in ('仕事', '学習', '趣味', '人間関係'):
        return _TOPICS[setting] + 'で'
    if setting == '生活':
        return '日々の暮らしの中で'
    if setting:
        return _TOPICS[setting] + 'のことで'
    return ''


def _when(match):
    if match.string.startswith(('今日も', 'きょうも')):
        return '今日も'
    if match.string.startswith(('今日', 'きょう')):
        return '今日は'
    if match.string.startswith(('今も', 'いまも')):
        return '今も'
    return '今' if match.string.startswith(('今', 'いま')) else ''


def feeling_in_context(match, original, prompt):
    """The selected category establishes a topic. The event is unknown."""
    topic = _context(_single_setting(original))
    if not topic:
        return prompt
    when = _when(match)
    if prompt.startswith('何についてのお返事'):
        if _single_setting(original) in ('仕事', '学習', '趣味'):
            return topic + '、' + prompt
        return prompt
    if prompt.startswith('何に間に合'):
        lead = topic + '、' if topic in ('お仕事で', '勉強で', '趣味で') else ''
        return (when + '、' if when else '') + lead + prompt
    if prompt == 'どんなことを伝えられたんですか？':
        if _single_setting(original) == '人間関係':
            return (when + '、' if when else '') + '相手にどんなことを伝えられたんですか？'
    if prompt == '何を終えられたんですか？':
        return (when + '、' if when else '') + topic + 'ひと区切りついたのは、どんなことですか？'
    if prompt.endswith('どんなことが心配ですか？') and topic.endswith('ことで'):
        topic = topic.removesuffix('のことで') + 'について、'
    if prompt.startswith(('どんなことが不安', 'どんなことに安心')) and topic.endswith('ことで'):
        topic = topic.removesuffix('のことで') + 'について、'
    return (when + '、' if when else '') + topic + prompt


def short_difficulty(original, feeling):
    from .emlis_question import standalone_feeling_match

    match = standalone_feeling_match(original.get('memo') or '', original.get('memo_action') or '')
    if (not match or match['adjective'] not in ('きつかった', 'きつい', 'しんどかった', 'しんどい')
            or not feeling or len(original.get('emotions') or ()) != 1):
        return None
    topic = _context(_single_setting(original))
    when = _when(match)
    state = (match['intensity'] or '') + match['adjective']
    lead = when + topic + ('、' if when or topic else '') + state + 'んですね。'
    mood = original['emotions'][0]
    if mood == '悲しみ':
        if state == 'きつかった' and topic and when in ('今日は', '今日も', ''):
            lead = when + topic + 'きついことがあったんですね。'
        if not topic:
            return f'{when}{state}んですね。{feeling}が、短い言葉からも伝わってきました。'
        return lead + f'{feeling.removesuffix("気持ち")}思いをされたことが伝わってきます。'
    if mood == '不安':
        return lead + f'{feeling}が少しでも和らぎますように。'
    if mood == '怒り':
        return lead + f'{feeling}にも、耳を傾けたいです。'
    return None


def _writing_subject(subject, setting):
    # Do not turn an assignment into a job or supply a recipient. Name
    # the setting only once, as part of what the writer wants to do.
    if setting == '仕事':
        return 'お仕事の' + subject
    if setting == '学習':
        return '勉強の' + subject
    if setting == '趣味':
        return '趣味で取り組む' + subject
    return subject


def _writing_follow(criterion, wish, topic, setting):
    # A stated next step and a priority are different. The closing
    # should speak to how this particular step could serve that aim.
    if wish:
        step = ('最初の一行' if '一行' in wish else '見出し' if '見出し' in wish
                else '書き出し' if '書き出し' in wish else '')
        if criterion in ('わかりやすさ', '分かりやすさ', '読みやすさ') and step:
            return (f'大切にしたいのは{criterion}なのですね。'
                    f'その{step}から、読み手にすっと内容が届くといいですね。')
        if criterion == '自分のペース':
            return f'{step or "書くこと"}に、ご自身のペースで向き合える時間がありますように。'
        if criterion:
            priority = criterion + ('こと' if criterion.endswith(('たい', 'ない')) else '')
            return f'{priority}を大事にしながら、書きたいことを形にできるといいですね。'
        if step:
            return f'その{step}に、今書きたいことを込められたらと思います。'
    if topic == '構成':
        return '書きたいことを、どんな順番で並べるかが見えてくるといいですね。'
    if topic == '書き出し':
        if setting == '仕事':
            return '最初に何を伝えたいか、しっくりくる言葉が見つかるといいですね。'
        if setting == '趣味':
            return '書き出すときに、ご自身で「これだ」と思える言葉に出会えますように。'
        return '最初のひと言を、納得のいく形で書けたらいいですね。'
    if topic in ('提出期限', '締切', '締め切り', '締切り', '締め切', '期限', '残り時間'):
        return '落ち着いて書ける時間がありますように。'
    return ''


def _reply_follow(topic, wish, criterion, setting):
    if criterion:
        if criterion == '正確さ':
            return '正確さを大切にされているのですね。書いた言葉が意図したとおりに届いてほしいです。'
        if criterion in ('相手の気持ち', '相手の都合'):
            return (f'{criterion}を大切にしながら、ご自身の思いも伝えられるといいですね。')
        if criterion == '丁寧さ' and '丁寧に' in wish:
            return 'いつ返すにしても、その丁寧さが相手の方に伝わるといいですね。'
        priority = criterion + ('こと' if criterion.endswith(('たい', 'ない')) else '')
        return f'{priority}を大事にできるタイミングで返せたらと思います。'
    if topic in ('文面', '言い方', '伝え方', 'メールの内容', '返信の内容', '返事の内容'):
        if setting == '仕事':
            return '下書きの中で、伝えたい要点がすっきりまとまるといいですね。'
        if setting in ('恋愛', '人間関係'):
            return 'その下書きに、ご自身の思いを素直にのせられたらと思います。'
        return '読み返したときに、ご自身で納得できる文になるといいですね。'
    if topic in ('相手の都合', '相手の気持ち', '時間帯'):
        return 'お互いに無理のないときにやりとりができたらと思います。'
    return ''


def receive_review(scene, rows, original, action, feeling):
    """Only consume admitted current answers. Do not use a draft as proof
    of sending, a reread as a writing milestone, or a worry as an outcome.
    """
    if not scene.reviewed_material or not feeling or not action or len(original.get('emotions', [])) != 1:
        return None
    mood = original['emotions'][0]
    if mood not in ('不安', '悲しみ'):
        return None
    if scene.daily_choice in ('reach_out', 'find_words') or (scene.daily_choice == 'timing' and rows):
        from .message_deliberation import receive
        return receive(scene, rows, original, action, feeling)
    setting = _single_setting(original)
    topic = concern = wish = criterion = ''
    if rows:
        first = rows[0]
        topic = first['topic']
        particle = '' if topic.endswith('か') else 'が'
        concern = topic + particle + (first['degree'] or '') + (first['mood'] or '気になる')
        if len(rows) >= 2:
            wish = rows[1]['wish']
        if len(rows) == 3:
            criterion = rows[2]['value']
    emotion = feeling.removesuffix('気持ち').removesuffix('な')
    if scene.daily_choice == 'start_writing':
        subject = _writing_subject(scene.subject, setting)
        state = f'{subject}{scene.held_link}、{scene.feeling}'
        draft = re.search(r'(?:書いた|作った)下書きを', action)
        if draft:
            lead = f'{action}のですね。'
            if not rows:
                return lead + f'{state}今、{feeling}もあるのですね。'
            if topic in ('提出期限', '締切', '締め切り', '締切り', '締め切', '期限', '残り時間'):
                line = f'{state}中で{concern}のですね。'
                if not wish:
                    return (lead + line + f'{feeling}が少しでも和らいで、'
                            '下書きの続きに落ち着いて向き合える時間がありますように。')
                follow = _writing_follow(criterion, wish, topic, setting)
                if follow:
                    if criterion in ('読みやすさ', 'わかりやすさ', '分かりやすさ') and '見出し' in wish:
                        return (lead + f'{state}中で、{concern}のですね。{feeling}がある一方で、'
                                f'「{wish}」という思いもあるんですね。'
                                f'{criterion}を大切に、見出しだけでもその先が見えてくるような言葉が見つかるといいですね。')
                    return (lead + f'{state}中で、{concern}のですね。{feeling}を抱えながらも、'
                            + f'「{wish}」と思っているんですね。' + follow)
        if not rows:
            if mood == '不安':
                return (f'{state}中で、{action}のですね。'
                        f'{emotion}な今、最初のひと言を焦らずに探せるといいですね。')
            return f'{state}のですね。{feeling}を抱えながらも、{action}ことが心に残りました。'
        follow = _writing_follow(criterion, wish, topic, setting)
        if not follow:
            return None
        lead = f'{state}中で、{action}のですね。'
        if wish:
            return (lead + f'{concern}とのこと。{feeling}を抱えながらも、'
                    f'「{wish}」と思っていらっしゃるのですね。' + follow)
        return (lead + f'{concern}のですね。'
                f'{feeling}もある今、' + follow)
    if scene.daily_choice == 'timing':
        context = {'仕事': 'お仕事のやりとりで、', '恋愛': '恋愛のことで、',
                   '人間関係': '相手の方とのやりとりで、', '趣味': '趣味にまつわるやりとりで、',
                   '学習': '勉強にまつわるやりとりで、'}.get(setting, '')
        lead = f'{context}{scene.daily_status}のですね。'
        if not rows:
            return lead + f'{action}今、{feeling}が和らぐひとときがありますように。'
        follow = _reply_follow(topic, wish, criterion, setting)
        if not follow:
            return None
        if wish:
            return (lead + f'{action}今、{concern}とのこと。'
                    f'{feeling}がある中で、「{wish}」という言葉が心に残りました。' + follow)
        return (lead + f'{action}今、{concern}とのこと。'
                f'{feeling}がある中でも、' + follow)
    return None


# Keep the scope of a single first-person answer. No decisions, relative
# clauses naming a third party, quotation, advice, or hypothetical episodes.
_UNUSED = re.compile(
    r'(?P<work>(?:準備|用意)した|作った|書いた|まとめた)'
    r'(?P<item>資料|原稿|企画書|報告書|発表資料|作品|案|提案|文章|下書き)を'
    r'(?P<where>(?:会議|打ち合わせ|発表|発表会|本番|授業|展示会)で)?'
    r'(?P<act>使って|読んで|見て|取り上げて|聞いて|採用して)もらえ(?:ませんでした|なかった)')
_REPEATED = re.compile(
    r'(?P<count>何度|何回|[一二三四五六七八九十0-9０-９]{1,3}回)'
    r'(?P<attempt>解い|練習し|やっ|試し|書き直し|見直し|読み返し)ても'
    r'(?P<result>(?:答え|計算|数字)が合いませんでした|(?:答え|計算|数字)が合わなかった|'
    r'(?:(?:曲|課題|演奏|練習曲)の)?最後まで(?:弾け|歌え|でき|走れ|読め|書け)(?:ませんでした|なかった))')
_EXCHANGE = re.compile(
    r'(?P<person>友人|友達|友だち|家族|同僚|先輩|後輩|上司|相手)(?P<link>と|との)'
    r'(?P<what>話|会話|やりとり)が(?P<gap>かみ合|噛み合|かみあ)(?:いませんでした|わなかった)')
_WAITED = re.compile(r'(?P<what>(?:(?:検査|面接|試験|審査|選考)の)?結果|返事|返信|連絡|回答|発表)を待って(?:いました|いた)')
_REST = re.compile(r'(?P<events>予定|用事|作業|行事|締め切り|締切)が(?P<how>重なって|続いて)(?P<rest>休め|眠れ)(?:ませんでした|なかった)')


def is_rest_constraint(text):
    return _REST.fullmatch(text) is not None


def receive_difficulty_answer(current, answer, degree, *, resolved):
    """Use an answered circumstance only for the feeling it actually addresses."""
    from .emlis_question import standalone_feeling_match

    match = standalone_feeling_match(current.get('memo') or '', current.get('memo_action') or '')
    if not match or match['adjective'] not in ('きつかった', 'しんどかった') or match['intensity']:
        return None
    text = answer.strip().removesuffix('。')
    when = _when(match)
    moment = when + '、' if when else ''
    state = match['adjective']
    if current.get('emotions') == ['不安'] and resolved and (wait := _WAITED.fullmatch(text)):
        return (f'{moment}{wait["what"]}を待つ時間が{state}んですね。'
                f'{degree}不安な中でのお話を聞かせてくださって、ありがとうございます。')
    if current.get('emotions') != ['悲しみ']:
        return None
    # The observation may restate a result only when its binding
    # to the current question and its original time were confirmed.
    if not resolved:
        return None
    if rest := _REST.fullmatch(text):
        return (f'{moment}{rest["events"]}が{rest["how"]}{rest["rest"]}なかったのですね。'
                f'{degree}悲しくて{state}んですね。少しでもほっとできる時間がありますように。')
    if unused := _UNUSED.fullmatch(text):
        item = unused['work'] + unused['item']
        return (f'{moment}{item}を{unused["where"] or ""}{unused["act"]}もらえず、{degree}悲しかったんですね。'
                f'「{state}」というひと言を聞いて、{unused["item"]}を{unused["work"]}時間のことを思いました。')
    if effort := _REPEATED.fullmatch(text):
        result = effort['result'].replace('合いませんでした', '合わなかった').replace('ませんでした', 'なかった')
        attempts = effort['count'] + effort['attempt'] + 'ても'
        if '最後まで' in result:
            closing = {'弾け': '弾く', '歌え': '歌う', '走れ': '走る', '読め': '読む', '書け': '書く'}
            verb = result.split('最後まで')[-1].removesuffix('なかった')
            if verb in closing:
                end = '最後の音まで' if verb in ('弾け', '歌え') else '最後まで'
                return (f'{moment}{attempts}{result}のが、{degree}悲しくて{state}んですね。'
                        f'また{closing[verb]}機会には、{end}{verb}ますように。')
        return (f'{moment}{attempts}{result}のですね。'
                f'「{attempts}」のひと言に、{degree}悲しくて{state}お気持ちが表れているように感じました。')
    if exchange := _EXCHANGE.fullmatch(text):
        person = exchange['person']
        who = {'友人': 'ご友人', '家族': 'ご家族', '相手': '相手の方'}.get(person, person)
        return (f'{moment}{who}{exchange["link"]}{exchange["what"]}が{exchange["gap"]}わなかったのが、'
                f'{degree}悲しくて{state}んですね。'
                '気持ちよく言葉を交わせるときが来るといいですね。')
    return None


def placed_activity(source, draft):
    """The writer chose a setting for a reason. They did not report achieving it."""
    if any(source.get(k) for k in ('interpretation_corrections', 'prior_answers', 'current_answers',
                                   'user_frame_feedback', 'past_user_records')):
        return None
    current = source.get('current') or {}
    if current.get('emotions') != ['平穏'] or len(current.get('emotion_details') or ()) != 1:
        return None
    detail = current['emotion_details'][0]
    if detail.get('type') != '平穏' or detail.get('strength') not in ('weak', 'medium', 'strong'):
        return None
    from .cores.analysis.activity_places import _WANT_LINK, read
    memo = (current.get('memo') or '').strip()
    action = (current.get('memo_action') or '').strip()
    if not action or not _WANT_LINK.search(memo):
        return None
    scene = read(memo + action)
    if not scene or not scene.reason.endswith(('たかった', 'たくなかった')):
        return None
    scale = {'weak': '少し', 'medium': '', 'strong': 'とても'}[detail['strength']]
    reason = scene.reason.removesuffix('かった') + 'くて'
    topic = _single_setting(current)
    activity = scene.activity
    if topic in ('仕事', '学習', '趣味') and scene.plain.startswith(('原稿を', 'レポートを', '資料を')):
        activity = scene.place + 'で' + _TOPICS[topic] + 'の' + scene.plain
    if draft and re.fullmatch(re.escape(reason) + '、?' + re.escape(activity) +
                              '(?:の|ん)ですね。' + re.escape(scale) + '穏やかな気持ち(?:だった|でいた)んですね。', draft):
        return draft
    return (f'{reason}、{activity}んですね。'
            f'そのときの{scale}穏やかな気持ちも伝わってきました。')
