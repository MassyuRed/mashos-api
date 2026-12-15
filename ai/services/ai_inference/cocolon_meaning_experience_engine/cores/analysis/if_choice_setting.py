"""Keep a proposed way of choosing within the person's own setting.

The activity and constraint come from the person. Only a separable action
(e.g. listening rather than a guessed train journey) can be carried over
from a proposed scene. Do not complete a partial set or a personal option.
"""
from __future__ import annotations

import re

from .if_choice_commitments import _KEEP_TIME, _OPTIONAL_ACTION, proposal_in_context, time_choices, timing_condition

_LANGUAGE = r'(?:[一-龥々ァ-ヴー]{1,10}語|英会話)'
_HOME = re.compile(r'(?:家|自宅)で(' + _LANGUAGE + r')の(?:勉強|学習|練習)を(?:続け|し)たい(?:です)?。?')
_SLEEP = re.compile(r'(?:睡眠時間|寝る時間)[はを]削りたくない(?:です)?。?')
_CIRCLE = re.compile(r'(?:[一-龥々ぁ-んァ-ヴー]{1,16}と)?(読書会|輪読会|読書の会)を'
                     r'(?:続け|開き|し)たい(?:です)?。?(?:何を大事にするか考えたい。?)?')


def _at_home(topic, label, action):
    if re.search(r'早起き|早く起き|遅くまで|寝る時間を遅|でしかできない|でなければ|ないとできない', action):
        return None
    if re.search(r'朝|起床後', label) and re.search(
            r'朝|起きた後|起床後|睡眠時間を削らず', action):
        return ('朝の余裕に合わせて始める自分',
                f'いつもの時間に起きて、家で朝の支度をする前に余裕があれば、{topic}の勉強を始めます。'
                'その日の朝にできる分を決めていく自分を、どう感じますか？',
                '朝の支度の前に時間が取れるかは、日によって変わります。',
                '朝の予定に合わせて勉強する量を決めること', '朝の支度にかかる時間')
    listen = re.search(r'(短い物語|短い話|会話|音声|朗読|短い文章)を(聴|聞)く(?:こと|。|、|$)', action)
    if listen and re.search(r'寝る前|就寝前|夜', action + label):
        return (f'夜に{listen[1]}を{listen[2]}く自分',
                f'夜、家で時間が取れたら、{topic}で{listen[1]}を{listen[2]}きます。寝る時間が来たら途中でも区切ります。'
                'まだ聴きたいときにも、続きを別の日に残す自分をどう思いますか？',
                '寝る時間までにどれだけ聴けるかは、その日の予定によります。',
                f'{listen[1]}を選んでおくこと', '夜に使える時間')
    review = re.search(r'(単語|表現|言い回し)を(?:復習|練習)(?:する|します|し、)', action)
    if review and re.search(r'隙間時間|すきま時間|合間|空き時間', action) and re.search(
            r'(景色|風景|身近なもの|目に入るもの).{0,8}(結びつけ|結び付け|思い出)', action):
        return ('身近なものと結びつけて覚える自分',
                f'家で少し時間が空いたら、目に入ったものと結びつけて{topic}の{review[1]}を復習します。'
                '寝る時間はそのままに、普段の暮らしの中で学ぶきっかけを見つける自分をどう感じますか？',
                f'その場で思い出せる{review[1]}は、そのとき目に入るものによります。',
                f'覚えたい{review[1]}を選ぶこと', '家での空き時間')
    return None


def _in_a_group(action):
    if re.search(r'発表させ|全員に求め|感想を禁|話してはいけ|発言させ|発言を(?:禁止|求める)|義務付け|自由にしない|認めない', action):
        return None
    if re.search(r'自分のペース|各自のペース', action) and re.search(r'短く(?:共有|話)|一言だけ', action):
        return ('相手が読み終えるのを待つ自分',
                'それぞれのペースで本を読んだ後、希望する人が短く感想を話せる時間を取ります。'
                '自分が話したいことがあるときも、まず相手が読み終えるのを待つ自分をどう感じますか？',
                '読んだ後にどれだけ時間を取れるかは、その日の進み方によります。',
                '読む時間と話せる時間を分けること', '集まりの終了時刻')
    if re.search(r'自由な(?:対話|会話)|自由に話', action) and re.search(r'流れ|順番を決めず', action):
        return ('会話の流れに任せる自分',
                '感想を話す順番を決めず、誰かが話し始めたら、そこから話を広げます。聞くだけの人がいても、そのまま続けます。'
                'その場で出てきた言葉を大事にして話を進める自分をどう思いますか？',
                '話題が出てくるまで、どのくらい間が空くかは分かりません。',
                '話し始めるまでの間を待つこと', '話題が出てくるタイミング')
    if re.search(r'(?:本を読むこと|読む時間|読書)(?:だけ|に絞)', action) and re.search(r'自由|任意|任せ', action):
        return ('一緒に読む時間を中心にする自分',
                '集まっている間はそれぞれ本を読みます。感想を話したい人は、読み終えた後に自由に話せます。'
                '言葉を交わさない日にも、一緒に読む時間を大切にする自分をどう感じますか？',
                '同じ場所で静かに読めるかは、その日の環境によります。',
                'それぞれが読む時間を確保すること', '集まる場所の様子')
    return None


# The choice of duration, tools or a place is independent of the activity.
# A proposal may mention a cafe or a journey, but a person who specified
# home did not offer to go there. Retain only a separable decision.
_LOCATION = re.compile(
    r'(?:(?:忙しい日|平日|休日|休みの日)(?:に|は|にも|でも)、?)?(家|自宅)で'
    r'((?:好きな)?(?:[一-龥々ァ-ヴー]{1,12}を(?:描く|書く|読む|作る|弾く|練習する)|'
    r'[一-龥々ァ-ヴー]{1,12}の(?:練習|勉強)をする))'
    r'(?:時間を(?:持ち|作り|取り|つくり|確保し)たい|ことを続けたい)(?:です)?。?')
_START = {'描く': '描き', '書く': '書き', '読む': '読み', '作る': '作り', '弾く': '弾き', 'する': 'し'}


def outside_home(intent, words):
    """Do not admit a partial set which still moves the activity elsewhere."""
    return _LOCATION.fullmatch(intent) is not None and any(
        re.search(r'(?:カフェ|喫茶店|公園|職場|通勤電車|図書館|入浴中|浴室)(?:の(?:隅|席))?[でに]', text)
        for text in words)


def _at_a_fixed_place(intent, label, action, period):
    goal = _LOCATION.fullmatch(intent or '')
    if intent is not None and not goal:
        return None
    where, activity = goal.groups() if goal else ('', '')
    if activity:
        stem = next((_START[k] for k in _START if activity.endswith(k)), None)
        if (not stem or stem + 'ます' not in action or stem + 'ません' in action
                or re.search(r'たくない|と書いて|「|」', action)):
            return None
    if re.search(r'早起き|早く起き|夜更かし|延長|でしか|でなければ|必ず|やめ|諦め|断念|禁止', action):
        return None
    rest = '寝る時間' if period in ('睡眠時間', '睡眠', '寝る時間') else '休憩の時間'
    if re.search(r'短時間|少しずつ|短く区切', label) and re.search(r'少し|だけ|短時間|短く', action):
        return ('その日にできる分を決める自分',
                f'{rest}を確保したうえで、{where}で{activity}時間がどれくらいあるか確かめます。'
                '忙しい日にも、その日にできる分を決めて少しずつ続ける自分を、どう感じますか？',
                '今日はどれくらい時間を取れるかは分かりません。',
                'その日の予定を見て区切りを決めること', 'その日に使える時間')
    if re.search(r'道具|用具|手段', label) and re.search(r'アプリ|スマホ|端末|道具|用具|手元', action):
        return ('準備の手間で道具を選ぶ自分',
                f'{where}で{activity}とき、準備や片付けにかかる時間も考えて、すぐに使える道具を選びます。'
                f'{rest}を守るために、やり方を工夫して準備の時間を短くします。これからもそんな自分でいたいですか？',
                'すぐに使える道具が手元にあるかは分かりません。',
                '手元の道具を見比べること', '家にある道具と準備にかかる時間')
    if re.search(r'場所|空間|環境', label) and re.search(r'場所|部屋|机|席|隅|カフェ|自宅|家の中', action):
        return ('すぐに始められる場所を整える自分',
                f'{rest}を変えずに、{where}の中で{activity}場所を探します。'
                '少し時間が空いたらすぐに始められるように、その場所を整えておきます。'
                'やりたいことのために、先に環境を整える自分をどう思いますか？',
                '使いたいときにその場所が空いているかは分かりません。',
                '使える場所を見つけて整えること', '家の中で場所を使える時間帯')
    return None


def _invitation(intent, action):
    # Keep the size of a group or the invitation. Knowing anyone's name,
    # interests or response in advance is not a condition of participation.
    if intent is not None and (not re.search(r'集まり|会合|交流会|勉強会|ワークショップ|イベント|集会', intent)
            or not re.search(r'参加しやす|話しやす|過ごしやす|入りやす|初めて|初参加', intent)
            or re.search(r'たくな|たくありま|禁止|避け|やめ|必要はない', intent)):
        return None
    if re.search(r'必ず|強制|全員に求め|義務|無理やり|禁止|話しかけません|提案しません|話しません|やめます|「|」', action):
        return None
    small = re.search(r'(?:グループ分け|小グループ|少人数)[^。]{0,16}提案します', action)
    if small:
        topics = re.search(r'((?:[一-龥々ァ-ヴー]{2,10}や)?[一-龥々ァ-ヴー]{2,10})を(?:テーマ|話題)に', action)
        theme = f'{topics[1]}のように、' if topics and all(t in ('音楽', '映画', '読書', 'スポーツ', '料理', '旅行', '本', 'ゲーム', '美術', '写真')
                                           for t in topics[1].split('や')) else ''
        return ('どこで過ごすかを相手に委ねる自分',
                f'{theme}話題ごとに小さなグループを作ることを提案します。'
                '自己紹介は自由で、話を聞くだけでもいいと伝えます。'
                'どこでどう過ごすかを一人ひとりに任せる自分を、どう感じますか？',
                'いくつかのグループに分かれる場所があるかは分かりません。',
                '選べる話題をいくつか考えておくこと', '会場の広さと席の配置')
    if re.search(r'隣の人|二人で|一対一', action) and re.search(r'会話|話題|話し|話す', action):
        return ('まず隣の人と話す自分',
                '全員の前で自己紹介を求めず、まず自分から隣の人に身近な話題を一つ出します。'
                '初めて来た人がいるときは、大勢で話す前に、二人で話せる時間をつくります。'
                'そんな自分をどう思いますか？',
                '隣の人と話す時間を取れるかは分かりません。',
                '自分から話せる話題を考えること', '集まりの合間に使える時間')
    if re.search(r'共通の|趣味|話題', action) and re.search(r'個別に話しかけます|一人ずつ声をかけます', action):
        return ('共通の話題をきっかけに人をつなぐ自分',
                '自己紹介の順番を決めず、自分から一人ずつ声をかけます。'
                '同じ話題に関心がある人がいたら、一緒に話してみたいかをそれぞれに聞きます。'
                '人をつなぐ前に、まず本人の希望を確かめる自分でいたいですか？',
                '会話のきっかけになる共通の話題があるかは分かりません。',
                '一緒に話したいかをそれぞれに聞くこと', 'その場で出てきた話題')
    return None


def situated_choices(packet, intent, *, optional_voice, check_text):
    """A saved direction has no intent text. Recover the same title and factors
    from the committed raw candidates alone. Never use a free-form saved note.
    """
    if len(packet['scenarios']) != 3:
        return None
    meeting = time_choices(packet, intent, check_text)
    if meeting is not None:
        return meeting
    rows, conditions = [], set()
    for row in packet['scenarios']:
        if ([n['origin'] for n in row['nodes']] != ['OBSERVED_ANCHOR', 'SIMULATED_EXTENSION', 'UNKNOWN']
                or len(row['required_conditions']) != 1 or row['required_conditions'][0]['source_refs'] != [2]
                or type(row['frictions']) is not list or type(row['unmodelled_factors']) is not list
                or not 1 <= len(row['unmodelled_factors']) <= 12 or len(row['frictions']) > 12):
            return None
        anchor, step, unknown = row['nodes']
        limit = check_text(row['required_conditions'][0]['text'])
        conditions.add(limit)
        label, action = check_text(row['label']), check_text(step['text'])
        for part in (unknown['text'], *row['frictions'], *row['unmodelled_factors']):
            check_text(part)
        period = _KEEP_TIME.fullmatch(limit.rstrip('。'))
        voluntary = _OPTIONAL_ACTION.fullmatch(limit.rstrip('。'))
        if period and (intent is None or _LOCATION.fullmatch(intent)):
            view = _at_a_fixed_place(intent, label, action, period['time'])
            if not view and intent is None and _SLEEP.fullmatch(limit):
                view = _at_home('', label, action)
        elif voluntary and voluntary['activity'] == '自己紹介':
            view = _invitation(intent, action)
        elif _SLEEP.fullmatch(limit):
            goal = _HOME.fullmatch(intent or '')
            if intent is not None and not goal:
                return None
            topic = goal[1] if goal else ''
            languages = set(re.findall(_LANGUAGE, label + ' ' + action)) - {'物語', '単語', '用語', '熟語'}
            if topic and languages != {topic}:
                return None
            view = _at_home(topic, label, action)
        elif optional_voice([limit]) and '。' not in limit.rstrip('。'):
            group = _CIRCLE.fullmatch(intent or '')
            if intent is not None and (not group or group[1] not in action):
                return None
            view = _in_a_group(action)
        else:
            view = proposal_in_context(limit, intent, action, ' '.join(row['frictions']),
                                       label=label, factor=' '.join(row['unmodelled_factors']))
        if not view:
            return None
        title, idea, point, effort, factor = view
        # Waiting for the other person or a schedule governs the choice.
        # It is not a claim about what happens afterwards. Keep any links
        # already supplied by the model and replay from the same receipt.
        if timing_condition(limit, intent) and all(edge['condition_refs'] == [] for edge in row['edges']):
            constraint = row['required_conditions'][0]['condition_id']
            row = dict(row, edges=[
                dict(edge, condition_refs=[constraint])
                if edge['from'] == anchor['node_id'] and edge['to'] == step['node_id'] else edge
                for edge in row['edges']])
        rows.append(dict(row, label=title, nodes=[anchor, dict(step, text=idea if intent else action),
                          dict(unknown, text=point)], frictions=[effort], unmodelled_factors=[factor]))
    if len(conditions) == 1 and len({row['label'] for row in rows}) == 3:
        return dict(packet, scenarios=rows)
    return None
