"""A request was accepted. What it meant to the writer can still be open."""
from __future__ import annotations

import re

_REQUEST = re.compile(
    r'(?:私は[、,]?)?(?P<who>同僚|上司|先輩|後輩|家族|友人|友達|先生|部長|店長|仲間)(?:から|に)'
    r'(?P<task>(?:追加の|急ぎの|別の)?(?:作業|仕事)|資料の作成|資料作り|会議の進行|司会|受付|'
    r'当番|手伝い|手伝うこと|シフトの交代|代わりの出勤|休日出勤|原稿の確認|発表|部活の手伝い)'
    r'を頼まれ(?:て)?[、，,]?引き受け(?:た|ました)')
_BELIEF = (r'(?P<if>断れば|断ると|断ったら)(?P<fear>頼りにされなくなる|もう頼まれなくなる|'
           r'嫌われる|がっかりされる|迷惑をかける|相手が困る)と思(?:った|いました|っていた|っていました)')
_PREFERENCE = (r'(?P<when>今日は|今日中に|今日のうちに)?[、，,]?(?:本当は[、，,]?)?(?P<first>先に)?'
               r'(?P<own>(?:自分|私)の(?:作業|仕事|課題|勉強|宿題|準備|練習|原稿|レポート))を'
               r'(?P<order>先に|先に全部|先に自分で)?(?P<want>終え|終わらせ|済ませ|仕上げ)たかった(?:です)?')
_THOUGHT = re.compile(_BELIEF + r'(?:[。．.]\s*(?:でも|けれど|ただ)[、，,]?\s*' + _PREFERENCE + ')?')
_WISH = re.compile(_PREFERENCE)
_CONCERN = re.compile(r'(?:(?:今日|今)は)?(?:少し|ちょっと)?(?:気がかり|心配|不安)(?:です)?')
_SKILL = re.compile(r'(?:(?:自分|私)の)?得意なことで(?:(?P<who>人|相手|誰か|みんな)の)?役に立てる(?:の|こと)が'
                    r'(?P<level>とても|すごく|少し|ちょっと)?(?:うれしい|嬉しい)(?:です)?')

_PAST = re.compile(
    r'(?P<past>(?:前に|以前|この前|前回)(?:一度)?断った(?:あと|後)[、，,]?(?:しばらく|しばらくの間|その後)?'
    r'(?:頼まれなかった|声をかけられなかった|誘われなかった|連絡がなかった|話せなかった))(?:から|ため)?(?:です)?')
_MOTIVE = re.compile(
    r'(?P<motive>(?:相手|同僚|上司|友人|友達|家族|先輩|後輩)(?:を待たせたくなかった|を助けたかった|'
    r'の力になりたかった|の負担を減らしたかった|に迷惑をかけたくなかった|が困っていた)|'
    r'手伝いたかった|時間があった|断りづらかった|断りにくかった)(?:から|ため)?(?:です)?')
_OPEN = re.compile(r'(?P<open>(?:自分の|私の)?(?:作業|仕事|課題|宿題|準備|原稿|レポート|資料の作成)が'
                   r'(?:(?:締め切り|期限|提出日)に)?間に合うか(?:どうか)?)(?:が)?(?:気にな(?:る|ります|っている|っています)|心配(?:です)?)')
_GOAL = re.compile(
    r'(?P<goal>(?:今日中に|今日のうちに|明日までに|今週中に|夕方までに|午前中に|定時までに)?(?:自分の|私の)?'
    r'(?:(?:仕事|作業|宿題|勉強|課題|原稿|資料|レポート)(?:を|に))?(?:集中し|終え|仕上げ|終わらせ|取りかかり|済ませ|(?:半分|最後|途中|三分の一)まで進め|'
    r'(?:[1-9１-９一二三四五六七八九]時間|[1-5１-５][0０]分|一時間半|半日)(?:だけ|ほど|くらい)?(?:を)?(?:確保し|使い|取り)))'
    r'(?P<tense>たかった|たい)(?:です)?')
_NEXT = re.compile(
    r'(?:次は|今度は)?[、，,]?(?P<next>(?:先に|まず)?(?:予定|締め切り|期限|作業量|自分の予定)を確認してから'
    r'(?:返事|返信)をしたい|(?:先に)?(?:自分の)?(?:仕事|作業|課題)を終えてから手伝いたい|'
    r'いったん考えたい|一度考えてから返事をしたい|事情を説明したい|断りたい)(?:です)?')
_VALUE = re.compile(r'(?P<value>締め切り|期限|自分の作業|自分の時間|相手の都合|約束|作業の質|相手との関係)(?:です)?')
_TASK = re.compile(r'(?P<skill>資料作り|資料の作成|デザイン|表計算|文章を書くこと|絵を描くこと|'
                   r'人に教えること|人前で話すこと|司会|料理|写真撮影|英語|翻訳|計算|プログラミング)(?:です)?')
_EFFECT = re.compile(r'(?P<effect>(?:相手|同僚|友人|友達|みんな)の(?:負担を減らせた|役に立てた)|'
                     r'喜んでもらえた|一緒に作れた|ありがとうと言われた|手伝えた)(?:から|こと|ところ)?(?:です)?')

def _read(memo):
    for kind, pattern in (('expectation', _THOUGHT), ('preference', _WISH), ('concern', _CONCERN), ('skill', _SKILL)):
        if m := pattern.fullmatch(memo):
            return kind, m
    return None, None


def _address(text):
    return text.replace('自分の', 'ご自身の').replace('私の', 'ご自身の').replace('友人', 'ご友人').replace('友達', 'お友達').replace('家族', 'ご家族')


def experience(memo, action):
    from .emlis_question import OpenExperience
    if not (event := _REQUEST.fullmatch(action)):
        return None
    kind, thought = _read(memo)
    if not thought:
        return None
    who, task = _address(event['who']), event['task']
    subject = f'{who}から{task}を頼まれ'
    if kind == 'expectation':
        prompt = f"断ると{thought['fear']}と思ったのは、何かきっかけがありましたか？"
    elif kind == 'preference':
        prompt = f'{task}を引き受ける決め手になったのは、どんなことでしたか？'
    elif kind == 'skill':
        prompt = '今回頼まれたことで、生かせそうな得意分野は何ですか？'
    else:
        prompt = f"{task}を引き受けた今、どんなことが気にかかっていますか？"
    return OpenExperience(prompt, subject + 'て、引き受けたんですね。', subject, memo,
                          pending=True, reflection=kind)


_PATTERNS = {
    'expectation': (_PAST, _GOAL, _NEXT),
    'preference': (_MOTIVE, _GOAL, _NEXT),
    'concern': (_OPEN, _GOAL, _VALUE),
    'skill': (_TASK, _EFFECT),
}


def rows(scene, answers):
    patterns = _PATTERNS[scene.reflection]
    if not 1 <= len(answers) <= len(patterns):
        return None
    result = [p.fullmatch(a.strip().rstrip('。．.')) for p, a in zip(patterns, answers)]
    return result if all(result) else None


def prompt(scene, answers):
    if not answers or len(answers) >= len(_PATTERNS[scene.reflection]):
        return None
    if len(answers) == 2:
        if scene.reflection == 'concern':
            return 'pending_priority', '頼まれたこととご自身の予定を考えると、特に大切にしたいことは何ですか？'
        return 'pending_priority', 'また同じように頼まれたら、今度はどうしたいですか？'
    if scene.reflection == 'skill':
        return 'pending_wish', f"{answers[0]['skill']}で役に立てると感じて、特にうれしかったのはどんなことですか？"
    if scene.reflection == 'concern':
        return 'pending_wish', 'どこまで進められたら、ひとまず安心できそうですか？'
    thought = _read(scene.feeling)[1]
    if thought['own']:
        return 'pending_wish', f"{_address(thought['own'])}には、どんなふうに時間を使いたかったですか？"
    return 'pending_wish', '今回頼まれたとき、ご自身はどうしたいと思っていましたか？'


def _context(source):
    if any(source.get(k) for k in ('prior_answers', 'interpretation_corrections', 'user_frame_feedback')):
        return None
    current = source.get('current') or {}
    memo = (current.get('memo') or '').strip().rstrip('。．.！!')
    action = (current.get('memo_action') or '').strip().rstrip('。．.')
    scene = experience(memo, action)
    details = current.get('emotion_details') or []
    if not scene or len(details) != 1:
        return None
    mood = details[0].get('type')
    if (current.get('emotions') != [mood] or mood not in ('不安', '喜び', '悲しみ')
            or (scene.reflection == 'skill') != (mood == '喜び')):
        return None
    degree = {'weak': '少し', 'medium': '', 'strong': 'とても'}.get(details[0].get('strength'))
    if degree is None:
        return None
    if scene.reflection == 'skill':
        level = _SKILL.fullmatch(memo)['level']
        if level and degree != ('少し' if level in ('少し', 'ちょっと') else 'とても'):
            return None
    if scene.reflection == 'concern' and mood != '不安':
        return None
    if scene.reflection == 'concern' and re.search('少し|ちょっと', memo) and degree != '少し':
        return None
    answers = source.get('current_answers') or []
    matches = []
    if answers:
        matches = rows(scene, [a['text'] for a in answers])
        if not matches or answers[0]['ai_question_context'] != scene.prompt:
            return None
        for n in range(1, len(matches)):
            if answers[n]['ai_question_context'] != prompt(scene, matches[:n])[1]:
                return None
    return scene, matches, degree, mood


def instructions(source):
    situation = _context(source)
    if not situation:
        return ''
    scene, answers, degree, mood = situation
    points = {
        'expectation': '断った場合に想像したことと、実際に引き受けた事実を分けます。予想を相手の気持ちや引き受けた理由と決めつけません。不安を克服したとも言えません。',
        'preference': '先に済ませたかったことと実際に引き受けたことの違いに注目します。元の作業ができなかったとは書かれていません。',
        'skill': '得意なことを生かせるうれしさに応じます。成果や相手の反応は本人が話した範囲だけです。',
        'concern': '引き受けたあと何が気になるかに焦点を絞ります。まだ間に合わないと決まったわけではありません。',
    }
    depth = '短く一、二文。書かれていない理由を足さないでください。'
    if answers:
        depth = ('本人の回答から初めて分かったことを中心に、元の気持ちとのつながりを自然に伝えます。'
                 '何文にするかは内容に合わせます。最後の回答を繰り返すだけで終わらず、'
                 'どんな事情があり何を大切にしたいと聞いたかに応じて一言添えてください。')
    return points[scene.reflection] + depth + '新しい質問や助言、性格の評価はしません。'


def _history(source, scene):
    # Same category, same request and same grammatical subject. Do not
    # imply that the coworker, the task instance or the motive is identical.
    from .observation_setting import _single_setting
    category = _single_setting(source['current'])
    if not category or scene.reflection not in ('expectation', 'preference', 'concern'):
        return ''
    past = source.get('past_user_records') or []
    if len(past) != 1:
        return ''
    record = past[0]
    if any(record.get(k) for k in ('interpretation_corrections', 'answers', 'user_frame_feedback')):
        return ''
    saved = record.get('original') or {}
    old = experience((saved.get('memo') or '').strip().rstrip('。．.！!'),
                     (saved.get('memo_action') or '').strip().rstrip('。．.'))
    if not old or old.subject != scene.subject or old.reflection != 'skill':
        return ''
    if saved.get('emotions') != ['喜び']:
        return ''
    if category != _single_setting(saved):
        return None
    return f'以前、{old.subject}たときは、得意なことで役に立てるのがうれしかったんですね。'



def _desired(thought):
    order = thought['first'] or thought['order'] or ''
    return (thought['when'] or '') + _address(thought['own']) + 'を' + order + thought['want'] + 'たかった'


def _goal(thought, answer):
    wish = _desired(thought) if thought['own'] else ''
    if not answer:
        return wish
    goal = _address(answer['goal'] + answer['tense'])
    if not wish or goal == wish:
        return goal
    own = _address(thought['own'])
    # Only combine matching actions and time frames. Wanting to start
    # something by tonight is not wanting to have it finished by tonight.
    for day in ('今日中に', '今日のうちに'):
        if (thought['when'] in (None, '今日は', day) and goal.startswith(day + own + 'を')
                and goal.endswith(('終えたかった', '終わらせたかった', '済ませたかった'))
                and thought['want'] in ('終え', '終わらせ', '済ませ')):
            return day + wish.removeprefix(thought['when'] or '')
    if goal == own + 'に集中したかった':
        return wish.replace(own + 'を', own + 'に集中して、')
    return wish + 'んですね。' + goal


def _reply(scene, answers, degree, mood, previous):
    kind, thought = _read(scene.feeling)
    task = scene.subject.removesuffix('を頼まれ')
    who, name = task.split('から', 1)
    accepted = f'{who}から頼まれた{name}を引き受けた'
    if previous:
        accepted = f'頼まれた{name}を引き受けた'
    state = degree + ('悲しい' if mood == '悲しみ' else '不安な') + '気持ち'
    feeling = degree + ('悲しい' if mood == '悲しみ' else '不安な')
    if kind == 'skill':
        target = (thought['who'] + 'の') if thought['who'] else ''
        if len(answers) == 2:
            effect = _address(answers[1]['effect'])
            return (f"{accepted}んですね。得意な{answers[0]['skill']}で、"
                    f'{effect}ことが{degree}うれしかったんですね。')
        skill = '得意な' + answers[0]['skill'] + 'で' if answers else '得意なことで'
        return f'{accepted}んですね。{skill}{target}役に立てるのは、{degree}うれしいですね。'
    if kind == 'concern':
        if not answers:
            return f'{accepted}今、{state}があるんですね。'
        concern = _address(answers[0]['open'])
        body = f'{accepted}今、{concern}、{degree}不安なんですね。'
        if len(answers) > 1:
            goal = _address(answers[1]['goal'] + answers[1]['tense'])
            if len(answers) == 2:
                body += f'{goal}んですね。'
            else:
                value = _address(answers[2]['value'])
                if value in ('締め切り', '期限'):
                    body += f'大切にしたいのは{value}で、{goal}んですね。'
                    if concern.startswith('ご自身の') and goal.endswith(('仕上げたい', '終えたい')):
                        body += 'ご自身の作業を仕上げる時間も取れるといいですね。'
                else:
                    body += f'{goal}という思いがあって、特に大切にしたいのは{value}なんですね。'
        return body
    wish = _goal(thought, answers[1] if len(answers) > 1 else None)
    if kind == 'expectation':
        worry = thought['if'] + thought['fear']
        if answers:
            earlier = answers[0]['past']
            body = f'{earlier}ことがあって、今回は{worry}と思ったんですね。'
        else:
            body = f'{worry}と思ったんですね。'
            if wish:
                return f'{wish}けれど、{accepted}んですね。{worry}という思いがあって、今は{state}なんですね。'
        if wish:
            if wish.endswith('たい'):
                body += f'{accepted}今は{feeling}んですね。{wish}というお気持ちもあるんですね。'
            else:
                body += f'{wish}けれど、{accepted}今は{feeling}んですね。'
        else:
            body += f'{accepted}今は{feeling}んですね。'
    else:
        if not answers:
            return f'{wish}けれど、{accepted}んですね。今は{state}もあるんですね。'
        motive = _address(answers[0]['motive'])
        body = f'{who}から頼まれた{name}を引き受けたのは、{motive}からなんですね。'
        body += f'本当は{wish}という思いもあって、今は{feeling}んですね。'
    if len(answers) == 3:
        next_time = _address(answers[2]['next'])
        if next_time.endswith('確認してから返事をしたい'):
            check = next_time.removesuffix('確認してから返事をしたい')
            if check.endswith(('締め切りを', '期限を')) and 'ご自身の' in wish:
                body += f'次は{check}確かめて、ご自身の予定と照らし合わせてから返事ができるといいですね。'
            else:
                body += f'次は{check}確かめてから、返事ができるといいですね。'
        elif next_time.endswith('手伝いたい'):
            body += f'次は{next_time.removesuffix("手伝いたい")}手伝えるといいですね。'
        else:
            body += f'次は{next_time}と思っているんですね。'
    return body


def receive(source, candidate):
    context = _context(source)
    if not context:
        return None
    scene, answers, degree, mood = context
    prior = _history(source, scene)
    if source.get('past_user_records') and prior == '':
        return None
    if not prior and candidate and (natural := _grounded_draft(scene, answers, degree, mood, candidate)):
        return natural
    return (prior or '') + _reply(scene, answers, degree, mood, prior)


def _grounded_draft(scene, answers, degree, mood, text):
    """Trust a bounded 9B draft when it already covers the event and the feeling."""
    if scene.reflection not in ('skill', 'concern') or len(answers) > 1:
        return None
    if (text.count('。') not in (1, 2) or len(text) > 114
            or re.search(r'記録|伝わっ|確かに|選択|強さ|だから|からこそ|考え|乗り越|感じ取|受け止|'
                         r'でしょう|素敵|優し|はず|きっと|かもしれ|喜ばれ|感謝|不安で|中程度|前から|'
                         r'らしい|ません|けれども|ない|なかった|結果|思い切|証|[？?「」]', text)):
        return None
    who, task = scene.subject.removesuffix('を頼まれ').split('から')
    if (not all(t in text for t in (who, task)) or not re.search('引き受け(?:た|ました|られた|られました)', text)
            or not text.endswith(('ですね。', 'ましたね。', 'ますね。', 'です。'))):
        return None
    if any(word in text for word in ('とても', '少し', 'ちょっと', 'すごく', '本当に', '大きな', '強い') if word != degree):
        return None
    if mood == '喜び':
        required = ['得意', '役に立てる', degree + 'うれし']
        if answers:
            required.append(answers[0]['skill'])
    else:
        required = [degree + '不安']
        if answers:
            required.append(_address(answers[0]['open']))
    if all(word in text for word in required):
        return text


def with_chart(scene, original, reply, comparison):
    """Only fold the exact, separately revocable comparison into a present feeling."""
    if scene.reflection not in _PATTERNS or original.get('emotions') != ['不安']:
        return None
    for day, earlier in (('同じ日の前の記録', '同じ日に先に書いたとき'), ('前日の記録', '前日')):
        for direction in ('強く', '弱く'):
            if comparison != f'{day}にも不安があり、今回はそのときより{direction}記録していましたね。':
                continue
            for degree in ('とても', '少し', ''):
                for ending in ('なんですね。', 'な気持ちがあるんですね。', 'な気持ちもあるんですね。'):
                    original_state = f'今は{degree}不安{ending}'
                    if reply.count(original_state) != 1:
                        continue
                    line = f'今は{degree}不安で、{earlier}よりもその気持ちを{direction}感じているんですね。'
                    return reply.replace(original_state, line)
    return None

