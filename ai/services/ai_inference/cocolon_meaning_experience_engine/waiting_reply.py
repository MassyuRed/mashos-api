"""Read a wait, an interpretation of the silence and a next step separately."""
from __future__ import annotations

import re

from .observation_setting import _single_setting
from .spoken_words import _PERSON, _fits, _person

_PENDING = re.compile(r'(?:まだ|なかなか)?(?:返事|返信|連絡)が(?:まだ|なかなか)?'
                      r'(?:来ない|こない|ない|届かない|返ってこない|返って来ない|ありません|来ません|届きません)(?:ん?です)?')
_SENT = re.compile(rf'(?P<who>{_PERSON})に(?:(?P<item>手紙|メッセージ|メール|企画書|資料|原稿|レポート|写真|申請書|見積書)を'
                   r'送(?:った|りました)|(?P<question>(?:明日|今日|週末|来週)の(?:待ち合わせ|集合|打ち合わせ)?'
                   r'(?:時間|場所|時刻|予定))を聞(?:いた|きました))')
_ABSENT = re.compile(rf'({_PERSON})から{_PENDING.pattern}')
_SPECULATION = re.compile(r'(?:(?:嫌われた|怒らせた|怒らせてしまった|何かあった)の?|大丈夫(?:なの)?)かな(?:あ)?')
_WHY = re.compile(
    r'(?:(?P<usual>(?:いつも|普段)は(?:すぐ|すぐに|その日のうちに)(?:返事|連絡|返信)が(?:来る|くる|ある))|'
    r'(?P<due>(?:提出期限|締め切り|締切|期限)が(?:明日|今日|今夜|近い))|'
    r'(?P<plan>(?:(?:明日|今日|週末|来週)の)?(?:集合時間|時間|場所|予定|待ち合わせ場所|待ち合わせの時間)を決めたい)|'
    r'(?P<tone>(?:言い方が|少し)?(?:きつかった|冷たかった|そっけなかった|失礼だった|説明が足りなかった)かもしれない))'
    r'(?:だから|から|なので|ので|なん|ん)?(?:です)?')
_NEED = re.compile(
    r'(?:(?P<health>(?:体調を崩していない|無事に着いた|元気でいる|大丈夫)か)(?:が)?(?:心配|気になります|気になる)|'
    r'(?P<fact>(?:修正が必要か|どこまで直せばいいか|見てもらえたか|予定が合うか|参加できるか))(?:どうか)?(?:を)?(?:知りたい|確かめたい)|'
    r'(?P<prep>(?:電車|バス|新幹線)の時間を調べたい|出発時間を決めたい|切符を買いたい|予約をしたい)|'
    r'(?P<meant>感謝の気持ち|ありがとうという気持ち|謝りたい気持ち|お礼|断った理由))(?:です)?')
_NEXT = re.compile(r'(?P<time>今日中に|今夜までに|明日までに|明日の朝に|今夜|明日|後で|あとで)?'
                   r'(?P<step>(?:もう一度|自分から)?(?:連絡したい|電話したい|電話してみたい|確認したい|メールしたい|'
                   r'聞いてみたい|メッセージを送りたい)|直接会って話したい|もう少し待ちたい|少し待ちたい)(?:です)?')
SEQUENCE = (_WHY, _NEED, _NEXT)

# Possible mistakes are a separate branch. A request for another look is
# not evidence that a mistake exists, nor that the request has been sent.
_RECHECK = re.compile(
    r'(?P<detail>(?:金額|数字|数量|日付|名前|宛先|曜日|時間|場所|住所|日程|会場|単価|桁数)を'
    r'(?:一桁|1桁|１桁|一つ)?(?:書き間違えた|間違えた|打ち間違えた|間違えたかもしれない))'
    r'(?:気がして|気がするので|と思って|ので|から)、?(?P<ask>(?:もう一度)?(?:見直して|確認して|確かめて)ほしい)(?:です)?')
_SHARED = re.compile(r'(?P<unsaid>(?:まだ)?(?:伝えていません|伝えてない|言っていません|言ってない|頼んでいません|まだです))|'
                     r'(?P<said>(?:もう|すでに)?(?:伝えた|伝えました|頼みました|言いました))')
_CHANNEL = re.compile(r'(?P<when>今夜|今日中に|明日|あとで|後で|すぐに)?(?P<how>メール|電話|メッセージ|チャット)で'
                      r'(?P<verb>頼みたい|伝えたい|お願いしたい|聞いてみたい)(?:です)?')
CHECK_SEQUENCE = (_RECHECK, _SHARED, _CHANNEL)


def answer_sequence(scene, answers):
    if (answers and (_PENDING.fullmatch(scene.feeling) or _WORRIED.fullmatch(scene.feeling))
            and _RECHECK.fullmatch(answers[0].strip().rstrip('。．.'))):
        return CHECK_SEQUENCE
    return SEQUENCE
_TOPIC = re.compile(rf'(?P<who>{_PERSON})(?:から(?P<what>[^。、]{{1,12}})の(?:返事|返信)が(?:来た|来ました)|'
                    r'を(?P<invite>食事|旅行|映画|ランチ|夕食)に誘(?:った|いました))')
_RECEIVED = re.compile(r'(?:やっと|ようやく)(?:返事|返信|連絡)が(?:来た|きた|来ました|きました)')
_WORRIED = re.compile(r'(?:まだ|なかなか)?(?:返事|返信|連絡)が(?:まだ|なかなか)?'
                      r'(?:(?:来|こ|届か)なくて|なくて|返ってこなくて)[、，,]?(?:不安|心配)(?:です)?')
_RECEIPT = re.compile(rf'({_PERSON})から(無事に(?:着いた|帰った)|到着した|家に着いた)と(?:連絡|返事|返信)が(?:来た|来ました)')
_INVITATION = re.compile(rf'({_PERSON})から(一緒に(?:行こう|行きたい|やろう)|ぜひ行きたい)と(?:返事|返信|連絡)が(?:来た|来ました)')
_CHANGE = re.compile(rf'({_PERSON})から(企画書|資料|原稿|レポート)の(修正|書き直し|変更)を頼まれ(?:た|ました)')


_CANCEL = re.compile(rf'({_PERSON})との(約束|予定|食事|旅行)が(?:なくなった|なくなりました|中止になった|中止になりました)')


def paired_news(current):
    from . import receiving_news
    from . import mixed_relief
    from . import recognized_work
    if receiving_news.read(current) or mixed_relief.read(current) or recognized_work.read(current):
        return True
    memo = (current.get('memo') or '').strip().rstrip('。．.！!')
    action = (current.get('memo_action') or '').strip().rstrip('。．.')
    details = current.get('emotion_details') or []
    if len(details) != 1 or current.get('emotions') != [details[0].get('type')]:
        return False
    label = details[0]['type']
    from .offered_words import supports
    if supports(memo, action, label, {'weak': '少し', 'strong': 'とても'}.get(details[0].get('strength'), '')):
        return True
    if not action and label == '喜び' and memo in ('うれしかった', '嬉しかった', 'うれしかったです', '嬉しかったです'):
        return bool(_single_setting(current))
    return bool((label == '悲しみ' and memo in ('悲しかった', '悲しかったです') and _CANCEL.fullmatch(action)) or
                (label == '平穏' and memo in ('少しほっとした', 'ほっとした') and _RECEIPT.fullmatch(action)))


def sent_event(sent):
    who = _person(sent['who'])
    if sent['item']:
        return f"{who}に{sent['item']}を送った"
    return f"{who}に{sent['question']}を聞いた"


def experience(memo, action):
    from .emlis_question import OpenExperience
    if (_PENDING.fullmatch(memo) or _WORRIED.fullmatch(memo)) and (sent := _SENT.fullmatch(action)):
        event = sent_event(sent)
        if _WORRIED.fullmatch(memo):
            about = sent['item'] or sent['question']
            question = f"{_person(sent['who'])}からの返事を待っている今、{about}のことで何が気になっていますか？"
        else:
            question = f"{event}あと、返事を待つ間にどんなことが気になっていますか？"
    elif _SPECULATION.fullmatch(memo) and (wait := _ABSENT.fullmatch(action)):
        event = f'{_person(wait[1])}からまだ返事が来ていない'
        question = f'{_person(wait[1])}からの返事を待つうちに、「{memo}」と思ったきっかけは何でしたか？'
    elif memo in ('返信が来た', '返事が来た', '連絡が来た') and (change := _CHANGE.fullmatch(action)):
        event = f'{_person(change[1])}から{change[2]}の{change[3]}を頼まれた'
        question = f'{change[2]}の{change[3]}を頼まれて、どんなところが気になっていますか？'
    else:
        return
    return OpenExperience(question, event + 'んですね。', event, memo, pending=True, reflection='waiting_reply')


def prompt(matches):
    first = matches[0]
    if first.re is _RECHECK:
        if len(matches) == 1:
            return 'pending_wish', f"「{first['ask']}」ということは、もう相手に伝えましたか？"
        if matches[1]['unsaid']:
            return 'pending_priority', 'これから伝えるとしたら、どんなふうに伝えたいですか？'
        return None
    if len(matches) == 2:
        if matches[1]['meant']:
            return 'pending_priority', 'その気持ちを伝えるとしたら、どんなふうに伝えたいですか？'
        if matches[1]['health']:
            return 'pending_priority', '今、何かしてみたいことはありますか？'
        if matches[1]['fact']:
            return 'pending_priority', f"{matches[1]['fact']}、どんなふうに確かめたいですか？"
        if matches[1]['prep'] and first['plan']:
            return 'pending_priority', '予定を決めるために、次はどうしたいですか？'
        return 'pending_priority', 'このあと、どうしたいと思っていますか？'
    if first['usual']:
        return 'pending_wish', 'いつもと違うことで、特に心配になったことはありますか？'
    if first['tone']:
        return 'pending_wish', 'そのとき、相手にいちばん伝えたかったことは何ですか？'
    if first['due']:
        return 'pending_wish', '期限までに、どんなことを確かめておきたいですか？'
    return 'pending_wish', f"{first['plan']}のは、どうしてですか？"


def single(memo):
    return _PENDING.fullmatch(memo) or _WORRIED.fullmatch(memo) or _RECEIVED.fullmatch(memo)


def topic(memo, text):
    if _RECEIVED.fullmatch(memo):
        received = _TOPIC.fullmatch(text)
        if received and received['what'] in ('レポート', '試験', '課題', '企画書', '資料', '原稿', '予定', '日程', '面接'):
            return f"{_person(received['who'])}から{received['what']}の返事が"
    elif _PENDING.fullmatch(memo) or _WORRIED.fullmatch(memo):
        if sent := _SENT.fullmatch(text):
            return sent_event(sent)
        if (invite := _TOPIC.fullmatch(text)) and invite['invite']:
            return f"{_person(invite['who'])}を{invite['invite']}に誘った"


def focus(memo, action, mood):
    if not action and single(memo):
        if _RECEIVED.fullmatch(memo) and mood in ('平穏', '喜び'):
            return 'ようやく返事が届いたことに触れます。どんな返事だったかは決めつけません。'
        if (_PENDING.fullmatch(memo) and mood in ('不安', '悲しみ')) or (_WORRIED.fullmatch(memo) and mood == '不安'):
            return 'まだ返事が届いていません。選んだ気持ちだけを受け取り、いつ届くか、相手がどう思っているかは補いません。'
    if mood == '不安' and experience(memo, action):
        if _CHANGE.fullmatch(action):
            return '返信は届きました。修正を頼まれたことに触れ、評価や修正の結果に踏み込みません。'
        return ('まだ返事は届いていません。本人が何を待っているのか、今なぜ気になるのかを読み取ります。'
                '相手がどう受け取ったか、なぜ返事がないのかは分かりません。本人の推測は推測のままにします。')
    if mood == '悲しみ' and memo in ('悲しかった', '悲しかったです') and _CANCEL.fullmatch(action):
        return '誰とのどんな予定がなくなったのかと、その時の悲しみを受け取ります。理由や次の予定は補いません。'
    if mood == '平穏' and memo in ('少しほっとした', 'ほっとした') and _RECEIPT.fullmatch(action):
        return '誰からどんな知らせがあったかに触れます。連絡が来るまでの気持ちは想像しません。'
    if mood == '喜び' and memo in ('返事が来てうれしい', '返事が来て嬉しい') and _INVITATION.fullmatch(action):
        return '受け取った返事のどの言葉がうれしかったかを大切にし、実際に出かけたとは書きません。'


def _prior(source, sent):
    history = source.get('past_user_records') or []
    if not history:
        return ''
    if not sent or len(history) != 1 or any(history[0].get(k) for k in (
            'answers', 'interpretation_corrections', 'user_frame_feedback')):
        return
    old = history[0].get('original') or {}
    setting = _single_setting(source['current'])
    previous = _SENT.fullmatch((old.get('memo_action') or '').strip().rstrip('。．.'))
    if not previous or previous.groups() != sent.groups():
        return
    if not setting or setting != _single_setting(old):
        return ''
    if old.get('emotions') == ['平穏'] and _RECEIVED.fullmatch((old.get('memo') or '').strip().rstrip('。．.！!')):
        return f"以前、{sent_event(sent)}ときは、返事が届いてようやくほっとできたんですね。"


def receive(source, fields, matches, draft):
    memo, action, mood, degree, answers = fields
    sent = _SENT.fullmatch(action)
    prior = _prior(source, sent)
    if prior is None:
        return
    if not action:
        what = topic(memo, matches[0]) if matches else ''
        if _RECEIVED.fullmatch(memo):
            state = 'ほっとしている' if mood == '平穏' else 'うれしい'
            return f'{what or "返事が"}やっと届いて、{degree}{state}んですね。'
        lead = what + 'あと、' if what else ''
        feeling = '不安' if mood == '不安' else '悲しい気持ち'
        return f'{lead}まだ返事が来なくて、{degree}{feeling}なんですね。'
    if cancel := _CANCEL.fullmatch(action):
        return f'{_person(cancel[1])}との{cancel[2]}がなくなって、{degree}悲しかったんですね。'
    if arrived := _RECEIPT.fullmatch(action):
        return f'{_person(arrived[1])}から{arrived[2]}と連絡があって、{degree}ほっとしたんですね。'
    if invite := _INVITATION.fullmatch(action):
        return f'{_person(invite[1])}からの「{invite[2]}」のひと言、{degree}うれしいですね。'
    scene = experience(memo, action)
    if not scene or mood != '不安':
        return
    event = scene.subject
    change = _CHANGE.fullmatch(action)
    doubt = _SPECULATION.fullmatch(memo)
    possible = f'「{memo}」と、' if doubt else ''
    state = f'{degree}不安なんですね。'
    if sent and _WORRIED.fullmatch(memo) and not prior:
        who = _person(sent['who'])
        context = _single_setting(source['current'])
        item = sent['item']
        if item and context == '仕事' and item in ('原稿', '資料', '見積書', 'レポート', '企画書'):
            item = 'お仕事の' + item
        about = f"{who}に送った{item}" if item else f"{who}に聞いた{sent['question']}"
        feeling = '心配' if '心配' in memo else '不安'
        if not matches:
            if sent['question']:
                return f"{sent['question']}を{who}に聞いたものの、まだ返事がなくて{degree}{feeling}なんですね。"
            return f"{about}について、まだ返事が来なくて{degree}{feeling}なんですね。"
        if matches[0].re is _WHY and matches[0]['due'] and item:
            if len(matches) == 1:
                due = matches[0]['due']
                deadline, when = due.split('が')
                timing = due + '中で' if when == '近い' else f'{when}が{deadline}なのに'
                return f"{timing}、{about}についてまだ返事がなくて、{degree}{feeling}なんですね。"
            if matches[1]['fact']:
                fact = matches[1]['fact']
                due = matches[0]['due']
                ending = 'のに' if due.endswith('近い') else 'なのに'
                intro = f"{due}{ending}、{about}についてまだ返事が来ていなくて、{degree}{feeling}なんですね。"
                if len(matches) == 2:
                    return intro + f'{fact}、確かめておきたいんですね。'
                when, step = matches[2]['time'] or '', matches[2]['step']
                if step == '確認したい':
                    return intro + f'{fact}、{when}確かめておきたいところですね。'
                if step in ('メールしたい', '電話したい', '連絡したい'):
                    return intro + f"{fact}を確かめるために、{when}{step}と思っているんですね。"
        if matches[0].re is _WHY and matches[0]['plan'] and sent['question']:
            plan = matches[0]['plan']
            prep = matches[1]['prep'] if len(matches) > 1 else None
            if len(matches) == 1:
                return (f"{who}に{sent['question']}を聞いたんですね。{plan}のにまだ返事が来なくて、"
                        + f"{degree}{feeling}なんですね。")
            if prep:
                prefix = f'{prep}から、{plan}んですね。'
                tail = f"{who}に{sent['question']}を聞いたあとも返事がなくて、{degree}{feeling}なんですね。"
                if len(matches) == 2:
                    return prefix + tail
                when = matches[2]['time'] or ''
                if matches[2]['step'] == 'もう一度連絡したい':
                    return (f"{who}に{sent['question']}を聞いてもまだ返事がなくて、{degree}{feeling}なんですね。"
                            + f"{prep}から、{plan}という思いもあって、"
                            + f"{when}もう一度連絡したいのですね。")
    if not matches:
        if change:
            return f'{event}ことが、今は{state}'
        if doubt:
            return f'{event}なかで、{possible}{degree}心配しているんですね。'
        if (not prior and _fits(draft, degree, mood, [_person(sent['who']), sent['item'] or sent['question']])
                and re.search(r'(返事|返信|連絡)が(?:まだ)?(?:来な|来ていな|なく|ない)', draft)
                and not re.search(r'届いた|返事が来た|無視|忙し|嫌われ|事情|意図|返してくれ|つら|焦|不安の|からこそ|証|はず', draft)):
            return draft
        if not prior and sent['question']:
            return f"{_person(sent['who'])}に{sent['question']}を聞いて、まだ返事がなくて{state}"
        if not prior and sent['item'] not in ('メール', 'メッセージ', '連絡'):
            return f"{_person(sent['who'])}に送った{sent['item']}の返事がまだなくて、{state}"
        return prior + f'{event}あと、まだ返事が来なくて{state}'
    if sent and matches[0].re is _RECHECK:
        detail, wish = matches[0]['detail'], matches[0]['ask']
        possible = detail if detail.endswith('かもしれない') else detail + 'かもしれない'
        start = '今回は' if prior else f'{event}あと、'
        body = f'{start}まだ返事がなくて、「{possible}」と、{degree}不安なんですね。'
        if len(matches) == 1:
            return prior + body + f'そこを{wish}と思っているんですね。'
        if matches[1]['said']:
            return prior + ('' if prior else f'{event}んですね。') + (
                f'{wish}と伝えたんですね。まだ返事がなくて、「{possible}」と、{degree}不安なんですね。')
        if len(matches) == 2:
            return prior + body + f'{wish}ということは、まだ相手に伝えていないんですね。'
        how = matches[2]
        return (prior + body + f"{wish}ということはまだ伝えていなくて、"
                f"{how['when'] or ''}{how['how']}で{how['verb']}んですね。")
    if not prior and sent and (body := _grounded_draft(draft, sent, matches, degree)):
        return body
    return prior + _answered(scene, sent, matches, degree, compared=bool(prior))


def _grounded_draft(draft, sent, matches, degree):
    """Use the model's own phrasing when all facts, including the wish, remain in scope."""
    if not draft or len(draft) > 340 or not draft.endswith('。'):
        return
    facts = [_person(sent['who']), sent['item'] or sent['question']]
    for match in matches:
        facts.extend(value for value in match.groups() if value)
    if not _fits(draft, degree, '不安', facts, answered=True):
        return
    if not re.search(r'(?:返事|返信|連絡)が(?:まだ)?(?:来なくて|来ない|来ていな|なくて|ない|届かない|届いていな)', draft):
        return
    if not re.search(r'送(?:り|った|って|られ)' if sent['item'] else r'聞(?:い|き|かれ)', draft):
        return
    # A plausible but unsupported reason for the silence, or a second
    # invented feeling, cannot be justified by the presence of keywords.
    rest = draft
    for fact in sorted(facts, key=len, reverse=True):
        rest = rest.replace(fact, '')
    if (re.search(r'なのに来た|ではな|わけで|なくは|どうしても|ください|ましょう|なさい|といいけど|'
                  r'返信が来た|返事が来た|届きました|くれた|すべき|ませんか|ふさわし|というより|'
                  r'不安はな|不安がな|不安でない|不安じゃ|だけで|ことなく|きっと|もちろん|せいで|よくある|ためら|推測|届いた|来ている|ないことはない', rest)
            or re.search(r'[一-龥々ァ-ヴ]', re.sub(
                r'返事|返信|連絡|送|届|聞|来|不安|心配|待|今|気持|思|感|願|時|間|少|事|大丈夫|'
                r'確認|考|次|準備|様子|伝|言葉|話|直接|本当|必要|決|気|大切|欲|自分|考', '', rest))):
        return
    if len(matches) == 3:
        wish = matches[-1]['step']
        if not re.search(re.escape(wish) + r'(?:と(?:思|考)|んです|のです|ですね|お気持ち|という)', draft):
            return
    if any(not re.search(r'(?:ですね|ますね|ましたね|でしたね|です|ます|ですよね|ますよね|でしょうね)$', sentence.strip())
           for sentence in draft[:-1].split('。')):
        return
    return draft


def _answered(scene, sent, matches, degree, *, compared=False):
    event = scene.subject
    first = matches[0]
    second = matches[1] if len(matches) >= 2 else None
    last = matches[2] if len(matches) == 3 else None
    fear = scene.feeling if _SPECULATION.fullmatch(scene.feeling) else ''
    change = not sent and not fear
    who = _person(sent['who']) if sent else event.partition('から')[0]
    if compared:
        event = '今回も' + (sent['item'] + 'を送った' if sent['item'] else sent['question'] + 'を聞いた')
    # When the person gave a reason for wanting a specific answer, that
    # connection matters more than repeating the question or the chronology.
    if first['usual'] and not change:
        ordinary = re.sub(r'(?:返事|返信|連絡)が(?:来る|くる|ある)$', '返事が来る', first['usual'])
        base = f"{ordinary}のに、{who}からまだ返事がないんですね。"
        if sent and sent['item']:
            base = f"{who}に{sent['item']}を送ったんですね。{ordinary}のに、今回はまだ返事がなくて、"
        if second and second['health']:
            if (sent and sent['item'] and last and last['step'] == '電話してみたい'):
                return (f"{who}に{sent['item']}を送って、{ordinary}のに、今回はまだなんですね。"
                        f"{second['health']}{degree}心配で、{last['time'] or ''}電話で様子を確かめてみたいんですね。")
            worry = f"{second['health']}、{degree}気がかりなんですね。"
            if fear:
                worry = f"「{fear}」と、{second['health']}心配しているんですね。"
                if degree:
                    worry = f"「{fear}」と、{second['health']}、{degree}心配なんですね。"
            base += worry
        else:
            base = ((base if sent and sent['item'] else f"{who}からは{ordinary}のに、今回はまだ返事がなくて、")
                    + (f"「{fear}」と" if fear else '') + f"{degree}不安なんですね。")
    elif first['tone'] and not change:
        thought = first['tone']
        if sent:
            lead = f"{who}に送った{sent['item']}" if sent['item'] else f"{who}に{sent['question']}を聞いたとき"
            base = f"{lead}のことが気になっているんですね。"
            if not second:
                return f"{event}あとも返事がなくて、「{thought}」と、{degree}不安なんですね。"
            if second['meant']:
                base = f"{lead}に込めたかったのは、{second['meant']}だったんですね。" if sent['item'] else (
                    f"{lead}に伝えたかったのは、{second['meant']}だったんですね。")
            base += f'まだ返事がなくて、「{thought}」と、{degree}不安になっているんですね。'
        else:
            base = f'{event}んですね。'
            if second and second['meant']:
                base = f"{who}に伝えたかったのは、{second['meant']}だったんですね。まだ返事がないなかで、"
            base += f'「{thought}」と思うと、「{fear}」と、{degree}不安になるんですね。'
    elif first['plan'] and sent:
        plan = first['plan']
        need = f"{second['prep']}から、" if second and second['prep'] else ''
        if sent['question'] and plan == sent['question'] + 'を決めたい':
            base = f"{need}{plan}んですね。{who}に聞いてみたものの、まだ返事がなくて{degree}不安なんですね。"
        else:
            base = f"{need}{plan}んですね。{event}あと、返事が来なくて{degree}不安なんですね。"
    elif first['due'] and not fear:
        deadline = first['due']
        if change:
            if second and second['fact'] and last and last['step'] == '確認したい':
                return (f"{event}んですね。{deadline}ということもあって、{degree}不安になりますね。"
                        f"{second['fact']}、{last['time'] or ''}確認しておきたいんですね。")
            base = f"{event}んですね。{deadline}ということもあって、{degree}不安なんですね。"
        else:
            due = deadline if deadline.endswith('近い') else deadline.replace('が', 'は')
            if compared:
                base = f"今回はまだ返事がなくて、{deadline}ということもあって{degree}不安なんですね。"
            else:
                base = f"{event}あと、まだ返事が来ていないんですね。{due}ですし、{degree}不安になりますね。"
    else:
        reason = next(v for v in first.groups() if v)
        base = f"{event}んですね。「{reason}」ということもあって、"
        base += (f"「{fear}」と" if fear else '') + f"{degree}不安なんですね。"
    if second:
        if second['health'] and (not first['usual'] or change):
            base += f"{second['health']}が気がかりなんですね。"
        elif second['meant'] and (not first['tone'] or change):
            base += f"伝えたかったのは{second['meant']}なんですね。"
        elif second['prep'] and not (first['plan'] and sent):
            base += f"{second['prep']}んですね。"
        elif second['fact']:
            if last and last['step'] == '確認したい':
                return base + f"{second['fact']}、{last['time'] or ''}確かめられるといいですね。"
            base += f"{second['fact']}、確かめておきたいんですね。"
    if not last:
        return base
    when, step = last['time'] or '', last['step']
    if not when and step == '直接会って話したい' and second['meant']:
        return base + '直接会えたときに、その気持ちを言葉にできるといいですね。'
    if step == '電話してみたい' and second['health']:
        return base + f'{when}電話で様子を確かめられるといいですね。'
    if first['plan'] and step.endswith('連絡したい') and second['prep']:
        if step == 'もう一度連絡したい' and '時間' in first['plan']:
            return base + f'{when}もう一度連絡して、時間が決まるといいですね。'
    return base + f'{when}{step}と思っているんですね。'
