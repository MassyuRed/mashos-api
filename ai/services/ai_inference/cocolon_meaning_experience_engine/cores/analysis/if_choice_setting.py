"""Keep a proposed way of choosing within the person's own setting.

The activity and constraint come from the person. Only a separable action
(e.g. listening rather than a guessed train journey) can be carried over
from a proposed scene. Do not complete a partial set or a personal option.
"""
from __future__ import annotations

import re

from .if_choice_commitments import proposal_in_context, time_choices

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
        if _SLEEP.fullmatch(limit):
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
            view = proposal_in_context(limit, intent, action, ' '.join(row['frictions']))
        if not view:
            return None
        title, idea, point, effort, factor = view
        rows.append(dict(row, label=title, nodes=[anchor, dict(step, text=idea if intent else action),
                          dict(unknown, text=point)], frictions=[effort], unmodelled_factors=[factor]))
    if len(conditions) == 1 and len({row['label'] for row in rows}) == 3:
        return dict(packet, scenarios=rows)
    return None
