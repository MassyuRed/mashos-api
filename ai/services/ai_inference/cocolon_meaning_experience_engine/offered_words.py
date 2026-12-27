"""The speaker's offer, its meaning to the listener and the listener's wish are separate."""
from __future__ import annotations

import re

from .observation_setting import _single_setting
from .spoken_words import _PERSON, _address, _fits, _person

_WORDS = (r'(?:(?:無理なら|難しければ|忙しかったら|都合が悪ければ)?断っても?いい(?:よ|です)?|'
          r'無理(?:を)?しなくて(?:も)?いい(?:よ|です)?|無理しないで(?:ね)?|'
          r'(?:そんなに)?(?:急がなくて(?:も)?いい|急がないで|ゆっくりでいい|自分のペースでいい)(?:よ|ね|です)?|'
          r'(?:いつでも|困ったら)?(?:相談して|頼って|声をかけて)(?:ね|ください)?|'
          r'(?:少し|一緒に)?(?:手伝おうか|手伝いますよ|手伝うよ|やろうか))')
_OFFER = re.compile(rf'(?P<who>{_PERSON})(?:に|から)(?P<mark>「)?(?P<words>{_WORDS})(?(mark)」)'
                    r'(?:と|って)言われ(?:た|ました)')
_STATES = {
    'decline': ('不安', r'(?:かえって|逆に)?断り(?:にく|づら)(?:かった|くなった|くなりました)'),
    'pressure': ('不安', r'(?:かえって|逆に)?(?:焦った|焦りました|気が重くなった|気が重くなりました|不安になった)'),
    'torn': ('不安', r'(?:少し|ちょっと)?(?:困った|困りました|迷った|迷いました|戸惑った|戸惑いました)'),
    'ease': ('平穏', r'(?:少し|ちょっと|とても)?(?:ほっとした|ほっとしました|安心した|安心しました|気が楽になった|気が楽になりました)'),
    'glad': ('喜び', r'(?:少し|ちょっと|とても)?(?:うれし|嬉し|ありがた|有り難)かった(?:です)?'),
}
_REASON = re.compile(
    r'(?P<reason>(?P<fear>断ったら(?:期待を裏切る|失望される|嫌われる|迷惑をかける)(?:気がした|と思った))|'
    r'(?P<care>(?:相手|周り|みんな|同僚|友達)に(?:負担をかけたくない|迷惑をかけたくない))|'
    r'(?P<rest>(?:本当は)?(?:休みたい|休みたかった|家にいたい|一人でいたい))|'
    r'(?P<choice>(?:自分で決めて|自分で選んで|断って|休んで|無理をしなくて|無理しなくて)も?いいと思えた)|'
    r'(?P<pace>急がなくて(?:も)?いいと思えた|自分のペースで進めたい|自分でやってみたい|自分で考えたい)|'
    r'(?P<support>(?:もう)?一人で(?:抱え|抱え込ま|頑張ら|やら)なくて(?:も)?いいと思えた|相談できると思った)|'
    r'(?P<due>(?:提出期限|期限|締め切り|締切)が(?:明日|今日|近い)))'
    r'(?:だから|から|なので|ので|ん)?(?:です)?')
_WISH = re.compile(
    r'(?P<wish>(?P<trust>頼りにしてほしい|信頼してほしい|役に立ちたい|期待に応えたい)|'
    r'(?P<value>(?:(?:自分|私|家族)の|(?:家族|友人|両親|子ども)との|休む|一人の|自分で考える)時間|'
    r'(?:自分の)?(?:予定|体調|健康|時間|気持ち|生活|仕事)|先約|睡眠|約束)|'
    r'(?P<work>(?:企画書|資料|レポート|原稿|課題|書類|見積書)の(?:確認|作成|提出|書き方)|仕事の進め方|今後の予定)|'
    r'(?P<aim>(?:納得できるまで|提出する前に|もう一度|ゆっくり|自分で)(?:見直したい|考えたい|確認したい|仕上げたい)))'
    r'(?:を大切にしたい|を守りたい|を確保したい)?(?:です)?')
_NEXT = re.compile(
    r'(?P<when>今日は|今回は|今度は|明日|明日の朝に|今日中に|後で|あとで|まずは|先に)?'
    r'(?P<step>(?:休みたい|断りたい|相談したい|引き受けたい|待ってほしい|少し待ってほしい|'
    r'できる範囲だけ引き受けたい|できるところだけ手伝いたい|予定を確認してから返事をしたい|'
    r'一度考えてから返事をしたい|手伝ってほしい|一緒に確認したい|'
    r'(?:もう一度|自分で|ゆっくり)?(?:見直したい|読みたい|確認したい|考えたい|伝えたい)))(?:です)?')
SEQUENCE = (_REASON, _WISH, _NEXT)
_GOOD_NEWS = re.compile(rf'({_PERSON}|妹|弟)から(内定が決まった|内定をもらった|試験に合格した|就職が決まった)と連絡が(?:来た|来ました)')
_MOVE = re.compile(rf'({_PERSON})の引っ越しを手伝(?:った|いました)')
_LESS = re.compile(r'(?P<less>(?:会える|一緒に過ごせる)(?:日|時間|機会)が(?:減る|少なくなる)|なかなか会えなくなる)(?:から|ので|ん)?(?:です)?')


def reading(memo, action):
    if memo in ('うれしい', '嬉しい', 'うれしかった', '嬉しかった') and _GOOD_NEWS.fullmatch(action):
        return 'news', '喜び'
    if memo in ('少し寂しい', '寂しい', 'さみしい', 'ちょっと寂しい') and _MOVE.fullmatch(action):
        return 'move', '悲しみ'
    if _OFFER.fullmatch(action):
        for kind, (mood, pattern) in _STATES.items():
            if re.fullmatch(pattern, memo):
                return kind, mood
    return '', ''


def supports(memo, action, mood, degree):
    kind, expected = reading(memo, action)
    if (not kind or mood != expected or (memo.startswith(('少し', 'ちょっと')) and degree != '少し')
            or (memo.startswith('とても') and degree != 'とても')):
        return False
    return True


def experience(memo, action):
    from .emlis_question import OpenExperience
    kind, _ = reading(memo, action)
    if not kind or kind == 'news':
        return
    if kind == 'move':
        event = f'{_person(_MOVE.fullmatch(action)[1])}の引っ越しを手伝った'
        question = '引っ越しを手伝って、どんなことに寂しさを感じましたか？'
    else:
        m = _OFFER.fullmatch(action)
        who, words = _person(m['who']), m['words']
        event = f'{who}から「{words}」と言われた'
        lead = f'{who}の「{words}」という言葉を聞いて、'
        if kind == 'decline':
            question = lead + 'どんなことが頭に浮かんで、断りづらくなりましたか？'
        elif kind == 'pressure':
            question = lead + '特に何が気になりましたか？'
        elif kind == 'torn':
            feeling = '困りました' if '困' in memo else '迷いました' if '迷' in memo else '戸惑いました'
            question = lead + f'どんなところで{feeling}か？'
        elif kind == 'ease':
            question = lead + ('どんなところで気が楽になりましたか？' if '楽' in memo else 'どんなところにほっとしましたか？')
        else:
            question = lead + ('何がいちばんありがたかったですか？' if 'ありがた' in memo else 'どんなところがうれしかったですか？')
    return OpenExperience(question, event + 'んですね。', event, memo, pending=True, reflection='offered_words')


def prompt(matches):
    first = matches[0]
    if first.re is _LESS:
        return None
    if len(matches) == 2:
        if matches[1]['work']:
            return 'pending_priority', f"{matches[1]['work']}について、次はどうしたいですか？"
        if matches[1]['trust'] or first['care']:
            return 'pending_priority', '相手には、どんなふうに返事をしたいですか？'
        if first['pace'] or first['due']:
            return 'pending_priority', 'ここから、どんなふうに進めたいですか？'
        if matches[1]['value']:
            value = _address(matches[1]['value'])
            return 'pending_priority', f'{value}を大切にするために、今はどうしたいですか？'
        return 'pending_priority', '今はどうしたいですか？'
    if first['support']:
        return 'pending_wish', 'もし相談するとしたら、どんなことを話したいですか？'
    if first['fear']:
        return 'pending_wish', 'その人との関わりで、どんなことを大切にしたいですか？'
    if first['care']:
        return 'pending_wish', '相手のことも考えながら、ご自身としては何を大切にしたいですか？'
    if first['due'] or first['pace']:
        return 'pending_wish', '今の進め方で、大切にしたいことは何ですか？'
    return 'pending_wish', '今のご自身にとって、大切にしたいことは何ですか？'


def guidance(memo, action):
    kind, _ = reading(memo, action)
    if kind == 'news':
        return '知らせを受け取った本人と一緒に喜びます。内定や合格を本人のものにしません。'
    if kind == 'move':
        return '引っ越す人と手伝った本人を分け、寂しさの理由は答えがなければ作りません。'
    return ('今、目の前でこの話をしてくれた方に直接話しかけます。本人の代わりに日記を書きません。'
            '相手の呼び名と実際に言われた言葉を残し、本人の受け取り方とつなぎます。'
            '本人の言葉を生かし、気持ちの程度を変えずに返します。一般論や前置きは要りません。'
            '断った、引き受けたなど、返事を決めたことにはしません。')


def _earlier(source, offer, kind):
    old = source.get('past_user_records') or []
    if not old:
        return ''
    if len(old) != 1 or any(old[0].get(k) for k in ('answers', 'interpretation_corrections', 'user_frame_feedback')):
        return
    prior = old[0].get('original') or {}
    topic = _single_setting(source['current'])
    other = _OFFER.fullmatch((prior.get('memo_action') or '').strip().rstrip('。．.'))
    if not other or (other['who'], other['words']) != (offer['who'], offer['words']):
        return
    if not topic or topic != _single_setting(prior):
        return ''
    previous = (prior.get('memo') or '').strip().rstrip('。．.！!')
    old_kind, emotion = reading(previous, other[0])
    if not emotion or prior.get('emotions') != [emotion]:
        return
    if old_kind == 'ease' and kind == 'decline':
        return '以前は、同じ言葉を聞いてほっとしたんですね。'
    if old_kind == 'decline' and kind == 'ease':
        return '以前は、同じ言葉を聞いて断りづらく感じたんですね。'


def _grounded(draft, words, who, response, mood, degree, matches):
    """Keep the model's phrasing if it carries the source and each new answer."""
    if not draft or len(draft) > (360 if matches else 110) or not draft.endswith('。'):
        return False
    anchors = [who, words, response]
    for row in matches:
        anchors.extend(_address(v) for v in row.groupdict().values() if v)
    if not _fits(draft, degree, mood, anchors, answered=bool(matches)):
        return False
    if not re.search(re.escape(who) + r'(?:から|の|に|が)', draft):
        return False
    remaining = draft
    for anchor in sorted(set(anchors), key=len, reverse=True):
        remaining = remaining.replace(anchor, '')
    if re.search(r'くれた|優し|当然|はず|べき|大丈夫|せい|してください|ましょう|自分から|断れ|引き受けた|'
                 r'なくていい|ではな|じゃな|わけで|ことはな|というより|できた|たほうが|[「」]と伝えた', remaining):
        return False
    if re.search(r'[一-龥々ァ-ヴ]', re.sub(
            r'不安|言葉|声|言|聞|感|今|少|気持|思|時|心配|答|一言|大切|話|受|返事|自分|考|願|方', '', remaining)):
        return False
    if len(matches) == 3 and not re.search(re.escape(matches[-1]['step']) + r'(?:と|んです|のです|ですね)', draft):
        return False
    return all(re.search('(?:ですね|ますね|ましたね|でしたね|です|ます|ですよね|ますよね)$', part.strip())
               for part in draft[:-1].split('。'))


def receive(source, fields, matches, draft):
    memo, action, mood, degree, answers = fields
    if not supports(memo, action, mood, degree):
        return
    kind, _ = reading(memo, action)
    if kind in ('move', 'news') and source.get('past_user_records'):
        return
    if kind == 'news' and not answers:
        who, event = _GOOD_NEWS.fullmatch(action).groups()
        person = who + 'さん' if who in ('妹', '弟') else _person(who)
        return f'{person}から{event}と連絡があったんですね。{degree}うれしい知らせですね。'
    if kind == 'move':
        who = _person(_MOVE.fullmatch(action)[1])
        if matches:
            return f"{who}の引っ越しを手伝って、これから{matches[0]['less']}ことが{degree}寂しいんですね。"
        return f'{who}の引っ越しを手伝って、今は{degree}寂しさを感じているんですね。'
    offer = _OFFER.fullmatch(action)
    if not offer:
        return
    who, words = _person(offer['who']), offer['words']
    previous = _earlier(source, offer, kind)
    if previous is None:
        return
    if kind == 'decline':
        response = ('かえって' if memo.startswith(('かえって', '逆に')) else '') + '断りづらかった'
    elif kind == 'pressure':
        response = ('かえって' if memo.startswith(('かえって', '逆に')) else '') + (
            '焦った' if '焦' in memo else '気が重くなった' if '重' in memo else '不安になった')
    elif kind == 'torn':
        response = '迷った' if '迷' in memo else '戸惑った' if '戸惑' in memo else '困った'
    elif kind == 'ease':
        response = '気が楽になった' if '楽' in memo else '安心した' if '安心' in memo else 'ほっとした'
    else:
        response = 'ありがたかった' if re.search('ありがた|有り難', memo) else 'うれしかった'
    cue = f'{who}の「{words}」'
    # Where the answer repeats the offer, reflect it once in the
    # writer's own perspective, without quoting the same words twice.
    repeated = matches and matches[0]['reason'] == words.removesuffix('よ').removesuffix('ね') + 'と思えた'
    if not repeated and not source.get('past_user_records') and _grounded(draft, words, who, response, mood, degree, matches):
        return draft
    now = '今回は' if previous else ''
    if not matches:
        if kind == 'decline':
            if memo.endswith(('くなった', 'くなりました')):
                change = response.removesuffix('かった') + 'くな'
                state = change + (f'り、{degree}不安だったんですね。' if degree else 'ったんですね。')
                return previous + f'{now}{who}に「{words}」と言われたあと、{state}'
            state = response + 'んですね。' if not degree else response.removesuffix('かった') + f'くて、{degree}不安だったんですね。'
            return previous + f'{now}{who}に「{words}」と言われても、{state}'
        if kind == 'ease':
            return previous + f'{now}{cue}というひと言に、{degree}{response}んですね。'
        if kind == 'glad':
            return f'「{words}」と{who}に声をかけてもらえたことが、{degree}{response}んですね。'
        return f'{who}から「{words}」と言われて、{degree}{response}んですね。'
    first = matches[0]
    reason = _address(first['reason'])
    second = matches[1] if len(matches) > 1 else None
    last = matches[2] if len(matches) == 3 else None
    value = _address(second['wish']) if second else ''
    step = (last['when'] or '') + last['step'] if last else ''
    # Even when part of a draft overreaches, its focus may be supported.
    # Use the order only for an expressed wish, never for a guessed reason.
    wish_first = bool(second and second['trust'] and first['fear'] and not previous and draft
                      and draft.lstrip().startswith((value, f'「{value}」', f'{who}に{value}')))
    if first['fear']:
        # A feared outcome is not a decision or another person's reaction.
        feeling = f'{degree}不安で、' if degree and kind == 'decline' else degree
        if kind == 'pressure' and not wish_first:
            start = f'{now}{who}に「{words}」と言われても、{reason}ので、{degree}{response}んですね。'
        elif wish_first:
            wish = f'{who}に{value}' if value.endswith('ほしい') else f'{value}という思いがある'
            start = (f'{wish}んですね。「{words}」と言われても、{reason}ので、'
                     f'{feeling}{response}んですね。')
        else:
            start = (f'{now}{who}に「{words}」と言われたとき、{reason}んですね。'
                     f'{feeling}{response}んですね。')
    elif first['care']:
        start = f'{now}{who}に「{words}」と言われても、{reason}という思いがあって、{degree}{response}んですね。'
    elif repeated:
        start = f'{now}{who}の言葉で{reason}んですね。'
        if kind == 'ease' and response == '安心した':
            thought = reason.removesuffix('と思えた')
            start = f'{now}{who}の言葉を聞いて、「{thought}んだ」と{degree}安心したんですね。'
        else:
            start += f'そのときは{degree}{response}んですね。'
    elif first['support'] or first['choice'] or reason.endswith('と思えた'):
        belief = reason.removesuffix('た')
        start = f'{now}{cue}という言葉で、{belief}て、{degree}{response}んですね。'
    elif first['due']:
        due = reason if reason.endswith('近い') else reason.replace('が', 'は')
        start = f'{due}ですから、「{words}」という{who}の言葉に、{degree}{response}んですね。'
    else:
        start = f'{now}{reason}という気持ちがあって、{who}に「{words}」と言われたとき、{degree}{response}んですね。'
    start = previous + start
    if not second:
        return start
    if wish_first:
        return start + (f'今は、{step}と思っているんですね。' if last else '')
    if second['trust']:
        wish = f'{who}に{value}' if value.endswith('ほしい') else value
        if last and last['step'].startswith('できる範囲'):
            return start + f'{wish}という気持ちも大事にしながら、{last["when"] or ""}ご自身にできる範囲で引き受けたいのですね。'
        start += f'{wish}という思いもあるんですね。'
    elif second['work'] and first['support']:
        if last and last['step'] == '相談したい':
            when = last['when'] or ''
            if kind in ('glad', 'ease'):
                return start + f"{when}、{value}について{who}に相談できるといいですね。".lstrip('、')
            return start + f"{when}、{value}について{who}に相談したいのですね。".lstrip('、')
        start += f'相談したいのは、{value}のことなんですね。'
    elif second['aim']:
        if last and last['step'].endswith(('読みたい', '見直したい')):
            if value.endswith('見直したい') and step.endswith('見直したい'):
                if value == '提出する前に見直したい' and last['when']:
                    return start + f"提出前の見直しは、{last['when']}済ませたいのですね。"
                return start + f"{value.removesuffix('見直したい')}、{step}と思っているんですね。"
            return start + f'{value}から、{step}と思っているんですね。'
        start += f'{value}んですね。'
    elif second['value']:
        if first['care'] and last and '予定' in value and '予定を確認' in step:
            return start + f"お返事は、{last['when'] or ''}{value}を確かめてからにしたいのですね。"
        if last:
            if first['rest'] and reason == '本当は' + last['step'] and last['when']:
                return (previous + f'{now}{who}に「{words}」と言われても、{degree}{response}んですね。'
                        f'本当は、{value}を大切にして{step}と思っているんですね。')
            if first['pace'] and value.endswith('時間') and '待ってほしい' in step:
                return start + f'{value}がほしくて、{step}のですね。'
            return start + f'{value}を大切にしたくて、{step}と思っているんですね。'
        start += f'{value}も大切にしたいんですね。'
    elif second['work']:
        start += f'{value}のことを考えているんですね。'
    return start + (f'{step}と思っているんですね。' if last else '')
