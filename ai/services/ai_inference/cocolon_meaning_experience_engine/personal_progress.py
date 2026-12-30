"""Read a person's target, actual progress and the part they value separately.

Counts belong to the same activity only if both the unit and the verbs agree.
A personal milestone can matter even if the intended amount was not reached.
"""
from __future__ import annotations

import json
import re
from typing import NamedTuple

_COUNT = r'[1-9１-９][0-9０-９]{0,5}'
_UNIT = r'ページ|枚|本|問|キロ|km|ｋｍ|曲|個|字|文字|分|冊|周'
_DAY = r'(?:今日|きょう|昨日|きのう|今朝|今夜|今回)'
_SUBJECT = (
    rf'(?:(?P<day>{_DAY})は?、?)?(?:(?P<thing>資料|スライド|企画書|報告書|レポート|原稿|小説|文章|'
    r'発表資料|課題|宿題|問題|過去問|練習問題|英単語|単語|漢字|動画|写真|本|曲|ピアノ|ギター|イラスト|絵)を)?'
)
_GOAL = (
    rf'(?:(?:目標は|目標が)(?P<goal>{_COUNT})(?P<unit>{_UNIT})(?:だった|でした)?|'
    rf'(?P<plan>{_COUNT})(?P<size>{_UNIT})(?P<verb>書く|描く|走る|弾く|作る|読む|解く|覚える|編集する|練習する|歩く|勉強する)'
    r'(?:(?:つもり|予定)(?:だった|でした)?|のが目標(?:だった|でした)?))'
    r'(?:で、|だけど、?|けど、?|けれども?、?|が、|[。．.]\s*|\n+)'
)
_RESULT = (
    rf'(?:(?P<today>{_DAY})は?、?)?'
    # Elapsed time and a completed warm-up are context, not quantities
    # to subtract from a goal. Preserve the wording next to the result.
    rf'(?P<context>(?:(?:{_COUNT}時間)?{_COUNT}分|{_COUNT}時間)(?:で|(?:間)?(?:歩い|走っ)てから、?))?'
    rf'(?P<actual>{_COUNT})(?P<amount>{_UNIT})(?:まで|は|だけ)?'
    r'(?P<result>書(?:いた|けた|きました|けました)|描(?:いた|けた|きました|けました)|'
    r'走(?:った|れた|りました|れました)|弾(?:いた|けた|きました|けました)|作(?:った|れた|りました|れました)|'
    r'読(?:んだ|めた|みました|めました)|解(?:いた|けた|きました|けました)|覚え(?:た|られた|ました|られました)|'
    r'歩(?:いた|けた|きました|けました)|(?:編集|練習|勉強)(?:し|でき)(?:た|ました))')

_TASK = re.compile(_SUBJECT + _GOAL + _RESULT)
_RESULT_FIRST = re.compile(
    _SUBJECT + _RESULT + rf'(?:[。．.]\s*|\n+|[、，,])(?:目標は|目標が)(?P<goal>{_COUNT})(?P<unit>{_UNIT})(?:だった|でした)?')
_PART = re.compile(_SUBJECT + rf'(?P<goal>{_COUNT})(?P<unit>{_UNIT})(?:中|のうち)[、，,]?' + _RESULT)


def _task(text):
    # The size of a set (25問中17問) is not a personal target.
    return _TASK.fullmatch(text) or _RESULT_FIRST.fullmatch(text) or _PART.fullmatch(text)


# A goal can precede the name of the task. Anchor the entire record:
# a person's result cannot be borrowed from an adjacent sentence.
_STOP = r'(?:[。．.]\s*|\n+)'
_MY = r'(?:私|僕|自分)'
_SCOPE = re.compile(
    rf'(?:(?P<owner>友達|友人|兄|弟|姉|妹|同僚|先輩|昨日)の目標は(?P<other>{_COUNT})(?P<ou>{_UNIT})(?:だった|でした)?{_STOP})?'
    rf'(?:(?P<mine>{_MY}|今日)の)?目標は(?P<amount>{_COUNT})(?P<unit>{_UNIT})(?:だった|でした)?{_STOP}'
    rf'(?:{_MY}は、?)?(?P<done>{_SUBJECT}[^。！？\n]{{2,42}})')
_FIRST_GOAL = rf'(?:最初|当初)の目標は(?P<before>{_COUNT})(?P<unit>{_UNIT})(?:だった|でした)?{_STOP}'
_CHANGE_GOAL = (rf'(?:途中で|その後|あとで)、?(?:目標を)?(?P<after>{_COUNT})(?P<size>{_UNIT})'
                r'に(?:変えた|変えました|変更した|変更しました)')
_REVISED_FIRST = re.compile(_FIRST_GOAL + _CHANGE_GOAL + _STOP + r'(?P<done>[^。！？\n]{2,48})')
_REVISED_LAST = re.compile(r'(?P<done>[^。！？\n]{2,48})' + _STOP + _FIRST_GOAL + _CHANGE_GOAL)
_NAMED_RESULT = re.compile(
    _SUBJECT + rf'(?P<target>{_COUNT})(?P<unit>{_UNIT})(?P<verb>読む|書く|作る|弾く|解く|描く|歩く|走る|覚える|練習する|編集する)'
    rf'(?:予定|つもり)(?:だった|でした){_STOP}実際に(?P<did>[^。！？\n]{{2,10}})のは(?P<actual>{_COUNT})(?P<size>{_UNIT})(?:だった|でした)?')


def _scoped_task(text):
    # Return only an explicitly linked result, its own earlier goal (if
    # revised), and whether this goal was distinguished from another one.
    if act := _task(text):
        return act, '', False
    if change := _REVISED_FIRST.fullmatch(text) or _REVISED_LAST.fullmatch(text):
        if change['unit'] == change['size'] and int(change['before']) != int(change['after']):
            act = _RESULT_FIRST.fullmatch(change['done'] + '。目標は' + change['after'] + change['size'])
            if act:
                return act, change['before'] + change['unit'], False
    if goal := _SCOPE.fullmatch(text):
        owner, mine = goal['owner'], goal['mine']
        if owner and (not mine or goal['ou'] != goal['unit'] or (owner == '昨日') != (mine == '今日')):
            return None, '', False
        if mine == '今日' and goal['day'] not in (None, '今日', 'きょう', '今朝', '今夜'):
            return None, '', False
        task = goal['done'] + '。目標は' + goal['amount'] + goal['unit']
        if mine == '今日' and not goal['day']:
            task = '今日は' + task
        if act := _RESULT_FIRST.fullmatch(task):
            return act, '', bool(owner or mine)
    if pair := _NAMED_RESULT.fullmatch(text):
        plan = text[:pair.start('target')] + pair['target'] + pair['unit'] + pair['verb'] + '予定。'
        act = _TASK.fullmatch(plan + pair['actual'] + pair['size'] + pair['did'])
        if act and act['result'] == pair['did']:
            return act, '', True
    if start := re.match(_MY + 'は、?', text):
        return _task(text[start.end():]), '', True
    return None, '', False


# Dictionary form, completed action, valid units. Preserve both numbers
# exactly as written, including full-width digits.
_VERB = {
    '書': ('書く', '書いた', 'ページ 枚 本 字 文字'), '描': ('描く', '描いた', 'ページ 枚'),
    '走': ('走る', '走った', 'キロ km 分 周'), '弾': ('弾く', '弾いた', '曲 分'),
    '作': ('作る', '作った', 'ページ 枚 本 個'), '読': ('読む', '読んだ', 'ページ 字 文字 冊 本'),
    '解': ('解く', '解いた', '問'), '覚': ('覚える', '覚えた', '個 曲 字 文字'),
    '編': ('編集する', '編集した', '本 枚'), '練': ('練習する', '練習した', '分'),
    '歩': ('歩く', '歩いた', 'キロ km 分 周'), '勉': ('勉強する', '勉強した', '分'),
}
_LEVEL = {'weak': '少し', 'medium': '', 'strong': 'とても'}
_SCALE = r'(?P<degree>ちょっと|少し|すごく|とても)?'
_LOSS = re.compile(_SCALE + r'(?P<loss>悔しい|くやしい|残念)(?:です)?')
_SHORT = re.compile(r'(?:全部|最後まで)(?:は|が)?(?:終わらなかった|できなかった|出来なかった)|目標(?:に|まで)は?届かなかった')
_JOY = re.compile(r'(?P<source>(?:ここまで|これだけ|少しでも|初めて一人で|初めて自分で)(?:できて|出来て|進めて))?'
                  + _SCALE + r'(?:嬉しい|うれしい)(?:です)?')
_SEP = re.compile(r'(?:(?:だ)?(?:けど|けれども?)|[。．.!！]\s*(?:でも|だけど|ただ)?|\n+)[、，,]?\s*')
_UNKNOWN = re.compile(r'(?:まだ|今は)?(?:よく|うまく)?(?:わからない|分からない|分かりません|わかりません|言えない|言えません|決めていない|決めていません|特にありません)')
# Keep the comparison and the decision distinct.  In particular a choice
# to stop is not a new numeric target or evidence of exhaustion.
_EASIER = r'(?:前|以前)よりも?(?:楽|ラク|らく)に(?:走れた|歩けた|書けた|読めた|解けた|弾けた|描けた|覚えられた|編集できた)'
_BOUNDARY = (r'(?:初めて)?(?:自分で(?:ここまで(?:と|って)|(?:やめ時|止め時|切り上げるタイミング)を)決められた|'
             r'(?:止め時|やめ時|切り上げるタイミング)を自分で決められた|自分で(?:区切れた|区切りをつけられた))')
_DECISION = re.compile(_BOUNDARY)
_EXPLICIT_JOY = re.compile(
    rf'(?P<point>{_EASIER}|{_BOUNDARY})(?:こと|の)が、?{_SCALE}(?:嬉し|うれし)(?:い|かった)(?:です)?')
_POINT = re.compile(
    rf'(?P<point>{_EASIER}|{_BOUNDARY}|(?:初めて|やっと|ようやく)?(?:一人で|自分で|最後まで|一気に|自分の言葉で|自分の力で|'
    r'途中で歩かずに|途中で止まらずに|止まらずに|休まずに|前より楽に|前より早く|昨日より多く|昨日より長く|'
    rf'苦手な問題が|難しい問題が|時間内に(?:{_COUNT}(?:{_UNIT}))?)?'
    r'(?:書けた|描けた|弾けた|走れた|作れた|解けた|覚えられた|歩けた|読めた|編集できた|できた|続けられた|進められた|'
    r'書き始められた|始められた|取りかかれた|集中できた|手をつけられた|諦めなかった|あきらめなかった|'
    r'締め切りに間に合いそうな|締切に間に合いそうな|楽しかった))(?:ところ|こと|の)?(?:です|んです)?')
_WHY = re.compile(
    r'(?P<why>(?:前は|これまで|昨日は|いつも|今までは?|ずっと|毎日|以前は)?'
    r'(?:(?:先輩|上司|先生|友達|家族|同僚)に(?:手伝って|教えて|見て)もらっていた|'
    r'途中で(?:歩いていた|止まってしまった|やめていた|諦めていた)|初めてだった|苦手だった|心配だった|不安だった|'
    r'先延ばしにしていた|後回しにしていた|解き方が分からなかった|自信がなかった|'
    r'(?:少しずつ|繰り返し|何度も)?(?:練習|勉強|復習)して(?:きた|いた)|'
    r'(?:一人で|自分で|自分の言葉で|最後まで)?(?:できなかった|書けなかった|描けなかった|走れなかった|'
    r'弾けなかった|読めなかった|解けなかった|続かなかった|覚えられなかった)))(?:から|ので|ん)?(?:です)?')
_NEXT = re.compile(
    rf'(?P<next>(?:次は|今度は|明日[はも]?|今日[はも]?|今は|しばらくは|今週は|まずは|いったん)?、?'
    rf'(?:もう一度|もう|残りを|続きを|仕上げまで|最後まで|少しずつ)?(?:自分で|一人で|ゆっくり)?'
    rf'(?:(?:同じ距離を|同じ曲を|{_COUNT}(?:{_UNIT}))?(?:走り|弾き|読み|書き|解き|描き|覚え|作り|歩き)|'
    r'やり|やってみ|仕上げ|練習し|続け|休み|読み返し|ここまでにし|挑戦し)たい)(?:です)?')


class Progress(NamedTuple):
    thing: str
    day: str
    target: str
    actual: str
    verb: str
    past: str
    states: dict
    focus: str
    context: str
    part: bool
    result_first: bool
    previous_goal: str
    scoped: bool


def parts(memo, action):
    if not action and len(memo) <= 180:
        for sep in re.finditer(r'[。．.]\s*|\n+', memo):
            if _scoped_task(memo[:sep.start()])[0]:
                return memo[sep.end():], memo[:sep.start()]
    return memo, action


def parse(memo, action):
    memo, action = parts(memo, action)
    if len(memo) > 130 or len(action) > 130:
        return None
    act, previous_goal, scoped = _scoped_task(action)
    if not act:
        return None
    goal = act['goal'] or act['plan']
    unit = act['unit'] or act['size']
    verb, past, valid = _VERB[act['result'][0]]
    if (unit != act['amount'] or unit.replace('ｋｍ', 'km') not in valid.split()
            or act.groupdict().get('verb') and act['verb'] != verb or int(act['actual']) >= int(goal)
            or act['day'] and act['today'] and act['day'] != act['today']):
        return None
    if act['thing']:
        # Require an ordinary pairing of the named task and the activity.
        # Never infer that the second amount is a previous or future goal.
        topic = act['thing']
        allowed = {
            '解く': ('問題', '練習問題', '過去問', '課題', '宿題'),
            '練習する': ('ギター', 'ピアノ', '曲'), '弾く': ('ギター', 'ピアノ', '曲'),
            '編集する': ('動画', '写真', '原稿'), '描く': ('絵', 'イラスト'),
            '覚える': ('漢字', '単語', '英単語', '曲'), '勉強する': ('漢字', '英単語', '単語'),
            '作る': ('資料', 'スライド', '企画書', '報告書', '発表資料', '動画'),
            '書く': ('資料', 'レポート', '原稿', '小説', '文章', '企画書', '報告書', '課題', '宿題'),
            '読む': ('本', 'レポート', '原稿', '資料', '小説', '文章', '企画書', '報告書'),
        }
        if topic not in allowed.get(verb, ()):
            return None
    context = act['context'] or ''
    if context:
        if unit == '分':
            return None
        if not context.endswith('で'):
            # A separate stretch of walking is not a running achievement
            # (and vice versa). Do not merge two runs into one figure.
            if verb != ('走る' if '歩い' in context else '歩く') or act['thing']:
                return None
    states = {}
    segments = _SEP.split(memo)
    if not 1 <= len(segments) <= 2:
        return None
    for segment in segments:
        if m := _JOY.fullmatch(segment) or _EXPLICIT_JOY.fullmatch(segment):
            if '喜び' in states:
                return None
            states['喜び'] = m
        elif m := _LOSS.fullmatch(segment):
            states['悲しみ'] = m
        elif not _SHORT.fullmatch(segment):
            return None
    if '喜び' not in states:
        return None
    joy = states['喜び']
    if joy.re is _EXPLICIT_JOY:
        focus = _normalize_point(joy['point'])
    else:
        focus = joy['source'] or ''
        focus = focus[:-1] + 'た' if focus.startswith('初めて') else ''
    item = Progress(act['thing'] or '', act['today'] or act['day'] or '', goal+unit,
                    act['actual'] + unit, verb, past, states, focus, context, act.re is _PART, act.re is _RESULT_FIRST,
                    previous_goal, scoped)
    if focus.startswith('前より楽に') and not focus.endswith(_potential(item)):
        return None
    return item


def _normalize_point(point):
    return re.sub(r'^(?:前|以前)よりも?(?:楽|ラク|らく)に', '前より楽に', point)


def _fields(current):
    return parts((current.get('memo') or '').strip().rstrip('。．.!！'), (current.get('memo_action') or '').strip().rstrip('。．.'))


def read(current):
    item = parse(*_fields(current))
    if not item:
        return None
    grades = {e.get('type'): e.get('strength') for e in current.get('emotion_details') or ()}
    if (list(grades) != current.get('emotions') or len(current['emotion_details']) != len(item.states)
            or set(grades) != set(item.states)):
        return None
    for label, grade in grades.items():
        stated = item.states[label]['degree']
        if grade not in _LEVEL or (stated and grade != ('weak' if stated in ('少し', 'ちょっと') else 'strong')):
            return None
    return item


# A weekly/monthly intention and one day's activity do not describe a
# shortfall. Keep the writer's units and spelling without subtracting.
_DISTANCE = rf'(?:{_COUNT}|[一二三四五六七八九十百]{{1,4}})'
_PERIOD = re.compile(
    rf'(?P<period>今週|今月)は(?P<goal>{_DISTANCE})(?P<unit>キロ|km|ｋｍ)(?P<verb>走る|歩く)'
    rf'(?:つもり|予定)で、?今日は(?P<actual>{_DISTANCE})(?P=unit)(?P<done>走った|歩いた)')
_EASE = re.compile(
    rf'(?P<before>(?:以前|前)は{_DISTANCE}(?P<unit>キロ|km|ｋｍ)でも苦しかった)。'
    r'今日は(?:楽|らく|ラク)に(?P<action>走れた|歩けた)(?:の|こと)が(?:嬉しい|うれしい)(?:です)?')


def period_reply(current):
    if (current.get('emotions') != ['喜び']
            or current.get('emotion_details') != [{'type':'喜び', 'strength':'medium'}]):
        return None
    memo, action = _fields(current)
    plan = _PERIOD.fullmatch(action)
    if not plan or plan['verb'][0] != plan['done'][0]:
        return None
    today = plan['actual'] + plan['unit']
    if point := _EXPLICIT_JOY.fullmatch(memo):
        if _DECISION.fullmatch(point['point']) and not point['degree']:
            valued = point['point'].replace('自分で', 'ご自身で')
            return f"今日は{today}{plan['done']}んですね。{valued}こと、Emlisも一緒に喜びたいです。"
    if change := _EASE.fullmatch(memo):
        if change['unit'] == plan['unit'] and change['action'][0] == plan['verb'][0]:
            return f"{change['before']}のに、今日は{today}を楽に{change['action']}んですね。その違いがうれしいですね。"


def _stage(item, replies):
    if len(replies) >= 3 or any(m.re in (_NEXT, _UNKNOWN) for m in replies):
        return None
    if replies and replies[0].re is _POINT and _DECISION.fullmatch(replies[0]['point']):
        return None
    if not item.focus and not replies:
        return _POINT
    if not any(m.re is _WHY for m in replies):
        return _WHY
    return _NEXT


def _potential(item):
    return {
        '書く': '書けた', '描く': '描けた', '走る': '走れた', '弾く': '弾けた', '作る': '作れた',
        '読む': '読めた', '解く': '解けた', '覚える': '覚えられた', '編集する': '編集できた',
        '歩く': '歩けた', '練習する': '練習できた', '勉強する': '勉強できた',
    }[item.verb]


def _question(item, replies):
    stage = _stage(item, replies)
    if stage is _POINT:
        if item.previous_goal:
            if item.thing:
                return f'{item.thing}を{item.actual}{_potential(item)}中で、どんなことがうれしかったですか？'
            return f'{item.actual}{_potential(item)}とき、何がいちばんうれしかったですか？'
        if item.verb == '練習する' and item.thing:
            return f'{item.thing}を{item.actual}練習してみて、何がいちばんうれしかったですか？'
        if item.part and item.verb == '解く':
            return f'{item.actual}解けた中で、どんなことがうれしかったですか？'
        if item.context:
            # Do not presume that speed was the reason for the feeling.
            result = item.actual + _potential(item)
            if item.verb in ('走る', '歩く'):
                return f'{result}とき、どんなことがうれしかったですか？'
            topic = item.thing + 'を' if item.thing else ''
            if item.verb == '解く':
                return f'{item.actual}解けた中で、特にうれしかったのはどんなことですか？'
            return f'{topic}{result}とき、どんなことがうれしかったですか？'
        if item.verb in ('歩く', '走る'):
            return f'{item.actual}{item.past}とき、どんなことがうれしかったですか？'
        if item.verb == '解く':
            return f'{item.actual}解けた中で、特にうれしかったのはどんなことですか？'
        if item.thing:
            return f'{item.thing}を{item.actual}{_potential(item)}ことで、何がうれしかったですか？'
        return f'{item.actual}{_potential(item)}中で、特にうれしかったのはどんなことですか？'
    if stage is _WHY:
        point = item.focus or replies[0]['point']
        if point.startswith(('締め切り', '締切')):
            return 'ここまで進む前は、締め切りのことをどう感じていましたか？'
        if item.context and point.startswith(('一人で', '自分の力で')):
            return '今回はご自身の力でできたことが、なぜうれしかったのですか？'
        if point.startswith('時間内に'):
            return '時間内にできたことがうれしかったのは、どうしてですか？'
        if point.startswith('自分の言葉で'):
            return 'これまでは、自分の言葉で書くことについて、どう感じていましたか？'
        if point.startswith('昨日より'):
            return point + 'のは、どんなことがあったからだと思いますか？'
        if point == '集中できた':
            return '集中できたことが特にうれしかったのは、どうしてですか？'
        if point.startswith('前より'):
            return point + 'のは、何が変わったからだと思いますか？'
        if point.startswith(('初めて一人で', '初めて自分で')):
            method = {'書く': '書いて', '弾く': '弾いて', '走る': '走って', '作る': '作って', '解く': '解いて'}
            method.update({'描く': '描いて', '読む': '読んで', '覚える': '覚えて', '歩く': '歩いて',
                           '編集する': '編集して', '練習する': '練習して', '勉強する': '勉強して'})
            return 'これまでは、どんなふうに' + (item.thing + 'を' if item.thing else '') + method[item.verb] + 'いましたか？'
        if point.startswith(('最後まで', '途中で', '休まず', '止まらず')):
            return point + 'ことが、今回はなぜうれしかったのですか？'
        if point.startswith('苦手な') or point.startswith('難しい'):
            return 'その問題を解けたことが、どうして特にうれしかったのですか？'
        if point.startswith('やっと'):
            if point == 'やっと書き始められた':
                return '書き始めるまでに、どんなことがありましたか？'
            return point[3:] + 'ことがうれしかったのは、どうしてですか？'
        return point + 'ことがうれしかったのは、どうしてですか？'
    if stage is _NEXT:
        if item.verb == '練習する' and item.thing:
            return f'次に{item.thing}を練習するとしたら、どんなふうに取り組みたいですか？'
        if (item.context or item.result_first or item.scoped) and item.thing and item.verb in ('作る', '書く', '編集する'):
            return f'{item.thing}の続きは、どうしたいですか？'
        if item.verb in ('走る', '歩く'):
            return '次に' + item.verb + 'としたら、どんなふうに' + ('走り' if item.verb == '走る' else '歩き') + 'たいですか？'
        if item.verb in ('解く', '覚える', '勉強する'):
            return 'ここまで取り組んでみて、このあとはどうしたいですか？'
        if item.verb == '弾く':
            return '次に弾くとしたら、どんな曲を弾きたいですか？'
        if item.verb == '読む' and item.thing:
            return f'このあと、{item.thing}の続きはどうしたいですか？'
        if item.thing:
            return f'{item.thing}のこと、ここからはどうしたいですか？'
        return 'ここまでやってみて、このあとはどうしたいですか？'


def experience(memo, action):
    from .emlis_question import OpenExperience
    item = parse(memo, action)
    if not item or item.states['喜び'].re is _EXPLICIT_JOY:
        return None
    return OpenExperience(_question(item, []), item.actual + item.past + 'んですね。', action, memo,
                          pending=True, reflection='mixed_relief', task_verb='progress')


def rows(scene, answers):
    item = parse(scene.feeling, scene.subject)
    if not item or not 1 <= len(answers) <= 3:
        return None
    replies = []
    for raw in answers:
        stage = _stage(item, replies)
        if not stage:
            return None
        answer = raw.strip().rstrip('。．.！!')
        if stage is _POINT:
            # Only remove a complete first-person comparison frame.  Never
            # search inside a denial, a quote or someone else's experience.
            frame = re.fullmatch(
                rf'(?P<usual>いつもは無理をするけど、?)?(?P<today>今日は、?)?'
                rf'(?P<point>{_EASIER}|{_BOUNDARY})(?:(?:の|こと)が(?:うれし|嬉し)(?:かった|い)|こと|の|ところ)?(?:です)?',
                answer)
            if frame:
                if frame['today'] and item.day in ('昨日', 'きのう'):
                    return None
                if frame['usual'] and (not frame['today'] or not _DECISION.fullmatch(frame['point'])):
                    return None
                answer = _normalize_point(frame['point'])
        row = _UNKNOWN.fullmatch(answer) or stage.fullmatch(answer)
        if not row:
            return None
        if row.re is _POINT:
            result = row['point']
            if result.startswith(('苦手な問題が', '難しい問題が')) and item.verb != '解く':
                return None
            endings = ('書けた', '描けた', '弾けた', '走れた', '作れた', '解けた', '覚えられた', '歩けた', '読めた', '編集できた')
            if result.endswith(endings) and not result.endswith(_potential(item)):
                return None
            if ('書き始め' in result and item.verb != '書く') or ('歩かず' in result and item.verb != '走る'):
                return None
            quantities = re.findall(rf'{_COUNT}(?:{_UNIT})', row['point'])
            if quantities and quantities != [item.actual]:
                return None
            if row['point'] in ('できた', '進められた', '楽しかった'):
                return None
        if row.re is _NEXT:
            wish = row['next']
            if wish.endswith('ここまでにしたい') and '仕上げ' in wish:
                return None
            if count := re.search(rf'{_COUNT}({_UNIT})', wish):
                if re.sub(_COUNT, '', item.actual) != count[1]:
                    return None
                if not wish[count.end():].startswith(item.past[0]):
                    return None
            if ('同じ距離を' in wish and item.verb not in ('走る', '歩く')) or ('同じ曲を' in wish and item.verb != '弾く'):
                return None
        replies.append(row)
    return replies


def prompt(scene, replies):
    item = parse(scene.feeling, scene.subject)
    if item and replies and (question := _question(item, replies)):
        return ('pending_wish' if len(replies) == 1 else 'pending_priority'), question


def _setting(current):
    labels = current.get('category') or ()
    if isinstance(labels, (list, tuple)):
        remaining = set(labels) - {'人間関係'}
        if len(remaining) == 1:
            return next(iter(remaining))
    return ''


def _activity(item, setting):
    if not item.thing:
        return ''
    if setting == '仕事':
        return 'お仕事の' + item.thing
    if setting == '学習' and item.thing in ('レポート', '資料', 'スライド', '課題'):
        return '勉強で使う' + item.thing if item.thing in ('資料', 'スライド') else item.thing
    if setting == '趣味' and item.thing in ('写真', '動画', '原稿', '小説', '絵', 'イラスト'):
        return '趣味の' + item.thing
    return item.thing


def _known(source):
    if any(source.get(k) for k in ('interpretation_corrections', 'prior_answers', 'user_frame_feedback', 'watashi_map_reception')):
        return None
    current = source.get('current') or {}
    item = read(current)
    if not item:
        return None
    from .spoken_words import _bound
    answers = source.get('current_answers') or []
    replies = _bound((*_fields(current), '', '', answers), current) if answers else []
    if replies is None:
        return None
    facts = {'point': item.focus}
    for row in replies:
        if row.re is _UNKNOWN:
            facts['unknown'] = row[0]
        else:
            facts.update(row.groupdict())
    if answers and _DECISION.fullmatch(facts['point']):
        facts['usually'] = answers[0]['text'].strip().startswith('いつもは無理をするけど')
    levels = {e['type']: _LEVEL[e['strength']] for e in current['emotion_details']}
    setting = _setting(current)
    prior = source.get('past_user_records') or []
    earlier = None
    if prior:
        if len(prior) != 1 or any(prior[0].get(k) for k in ('answers', 'interpretation_corrections', 'user_frame_feedback')):
            return None
        old = prior[0].get('original') or {}
        earlier = read(old)
        if (not earlier or not setting or _setting(old) != setting or earlier.thing != item.thing
                or earlier.target != item.target or earlier.verb != item.verb or earlier.part != item.part
                or item.day in ('昨日', 'きのう')):
            return None
    return item, _activity(item, setting), levels, facts, earlier


def _scene(item, subject, earlier):
    day = item.day + 'は' if item.day else ''
    topic = subject + '、' if subject and subject != '問題' else ''
    if earlier:
        return (f'{topic}同じ{item.target}を目指して、前回は{earlier.actual}、'
                f'今回は{item.actual}{_potential(item)}んですね。')
    if item.verb == '解く':
        return f'{day}{topic}{item.target}を目指して、{item.actual}解けたんですね。'
    if item.verb == '覚える':
        return f'{topic}{day}{item.target}を目指して{item.actual}覚えたんですね。'
    return f'{topic}{item.target}を目指して、{day}{item.actual}{_potential(item)}んですね。'


def _without_point(item, subject, levels, earlier):
    joy = levels['喜び'] + 'うれしい'
    when = item.day + 'は' if item.day else ''
    topic = subject + '、' if subject and subject != '問題' else ''
    opening = topic + when
    action = item.actual + _potential(item)
    if '悲しみ' not in item.states:
        if earlier:
            return _scene(item, subject, earlier) + f'目標に届かなくても、ここまで進めたのが{joy}んですね。'
        if item.verb == '解く':
            return f'{opening}{item.target}全部は解けなくても、{item.actual}解けたのが{joy}んですね。'
        if item.verb in ('書く', '描く') and item.thing:
            return f'{opening}{item.target}には届かなかったけれど、{action}のが{joy}んですね。'
        return f'{opening}目標の{item.target}には届かなくても、{action}のが{joy}んですね。'
    hurt = _loss(item, levels)
    if earlier:
        opening = _scene(item, subject, earlier)
        return opening + f'目標に届かなかったのは{hurt}んですね。ここまで進めたことは{joy}んですね。'
    if next(iter(item.states)) == '喜び':
        return f'{opening}{action}のは{joy}けれど、{item.target}に届かなかったのは{hurt}んですね。'
    if hurt.endswith('な'):
        return f'{opening}{item.target}に届かず{hurt}気持ちもありますが、{action}のは{joy}んですね。'
    if item.verb == '走る':
        return f'{opening}{item.target}に届かず{hurt}けれど、{action}のは{joy}んですね。'
    if item.verb == '弾く':
        if not levels['喜び'] and hurt.endswith('悔しい'):
            return f'{opening}{item.target}には届かず{hurt}けれど、{action}喜びもあるんですね。'
    if item.verb == '覚える' and subject:
        return f'{subject}の目標は{item.target}。届かず{hurt}けれど、{when}{action}のが{joy}んですね。'
    if item.verb == '書く' and not subject:
        return f'{when}目標の{item.target}に届かず{hurt}けれど、{action}喜びもあるんですね。' if not levels['喜び'] else (
            f'{when}目標の{item.target}に届かず{hurt}けれど、{action}のが{joy}んですね。')
    return f'{opening}{item.target}には届かず{hurt}けれど、{action}のが{joy}んですね。'


def _loss(item, levels):
    word = item.states['悲しみ']['loss'].replace('くやしい', '悔しい')
    return levels['悲しみ'] + ('残念な' if word == '残念' else word)


def _importance(item, levels, facts):
    reason = facts.get('why') or ''
    point = facts['point']
    joy = levels['喜び'] + 'うれしい'
    if not reason:
        return f'{point}のが{joy}んですね。'
    if reason.endswith('もらっていた') and point.startswith('初めて'):
        return f'{reason}ところを、今回は{point}。それが{joy}んですね。'
    if reason.endswith('歩いていた') and point == '途中で歩かずに走れた':
        return f'{reason}分、今回は{item.actual}を歩かずに走りきれたのが{joy}んですね。'
    if reason.endswith('書けなかった') and point == '自分の言葉で書けた':
        return f'{reason}だけに、今回は{point}のが{joy}んですね。'
    if point.startswith('前より'):
        return f'{reason}こともあって、{point}のが{joy}んですね。'
    if reason == '初めてだった':
        return f'{point}のは初めてで、{joy}んですね。'
    if ('先延ばし' in reason or '後回し' in reason) and point.startswith(('やっと書き始め', 'やっと始め', 'やっと手をつけ')):
        return f'{reason}ことに、やっと手をつけられたのが{joy}んですね。'
    return f'{reason}だけに、{point}のが{joy}んですね。'


def _follow(facts):
    wish = facts.get('next')
    if not wish:
        return ''
    if wish.endswith('残りを自分で仕上げたい'):
        return wish.removesuffix('残りを自分で仕上げたい') + '残りをご自身で仕上げたいんですね。'
    if wish.endswith('休みたい'):
        return wish.removesuffix('休みたい').removesuffix('ゆっくり') + 'ゆっくり休めますように。'
    if wish.endswith('ここまでにしたい'):
        return wish.removesuffix('ここまでにしたい') + 'ここで一区切りですね。'
    if wish.endswith('同じ距離を走りたい'):
        return wish.removesuffix('走りたい') + '走れるといいですね。'
    if wish.endswith('続きをやりたい'):
        when = wish.removesuffix('続きをやりたい')
        return (when + '、' if when else '') + '続きに取り組めるといいですね。'
    if wish.endswith('読み返したい'):
        return wish.removesuffix('読み返したい') + '読み返してみたいんですね。'
    for ending, possible in (('仕上げたい', '仕上げられる'), ('書きたい', '書ける'), ('走りたい', '走れる'),
                             ('弾きたい', '弾ける'), ('読みたい', '読める'), ('やりたい', 'できる'), ('練習したい', '練習できる'),
                             ('続けたい', '続けられる')):
        if wish.endswith(ending):
            return wish.removesuffix(ending) + possible + 'といいですね。'
    return wish + 'と思っているんですね。'


def _measured_reply(item, subject, levels, facts, earlier):
    topic = subject + 'を' if subject else ''
    day = item.day + 'は' if item.day else ''
    result = item.context + item.actual + _potential(item)
    joy = levels['喜び'] + 'うれしい'
    point, reason = facts['point'], facts.get('why', '')
    hurt = _loss(item, levels) if '悲しみ' in levels else ''
    setback = f'目標の{item.target}には届かず' + hurt
    join = '気持ちもありますが、' if hurt.endswith('な') else 'けれど、'
    if item.scoped and point and not earlier and hurt:
        if point == '自分の言葉で書けた' and reason.endswith('自分の言葉で書けなかった'):
            return (f'{day}{topic}{result}んですね。{setback}{join}'
                    + f'{reason}分、今回は自分の言葉で表せたことが{joy}のですね。' + _follow(facts))
        if point == '集中できた' and subject and item.verb == '読む':
            if not reason or reason.endswith('続かなかった'):
                past = f'{reason}読書に、' if reason else ''
                return (f'{day}{topic}{result}んですね。{setback}{join}'
                        + f'{past}今回は集中できたことが{joy}のですね。' + _follow(facts))
        if point.startswith('時間内に') and item.actual in point and reason == '初めてだった':
            return (f'{day}{topic}{result}んですね。{setback}{join}'
                    + f'初めて時間内にここまで進められたのが{joy}のですね。' + _follow(facts))
    if item.scoped and point and not earlier and hurt and point.startswith('昨日より') and reason:
        return (f'{day}{topic}{result}んですね。{setback}{join}'
                + f'{reason}分、{point}ことが{joy}のですね。' + _follow(facts))
    if item.result_first and point and not earlier and hurt:
        if subject and point == 'やっと書き始められた' and reason.endswith(('先延ばしにしていた', '後回しにしていた')):
            return (f'{reason}{subject}を、{day}{item.context}{item.actual}書けたんですね。'
                    + f'{setback}{join}やっと書き始められたことが{joy}のですね。' + _follow(facts))
        if subject and item.verb == '練習する' and point == '集中できた' and reason.endswith('続かなかった'):
            return (f'{day}{topic}{result}んですね。'
                    + f'{setback}{join}{reason}練習に集中できたことが{joy}のですね。'
                    + _follow(facts))
    if item.part:
        original = f'{subject + "は" if subject else ""}{item.target}のうち{result}'
        if earlier:
            original = f'{subject + "は" if subject else ""}同じ{item.target}のうち、前回は{earlier.actual}、今回は{result}'
        opening = day + original + 'んですね。'
        if point:
            if point in ('苦手な問題が解けた', '難しい問題が解けた') and reason.endswith('解き方が分からなかった'):
                if not earlier and not item.context and item.verb == '解く':
                    task = subject or '問題'
                    lead = f'{day}{task}{item.target}のうち、解けた{item.actual}の中には、{reason}問題もあったんですね。'
                else:
                    lead = opening + f'その中には、{reason}問題もありました。'
                return lead + (hurt + join if hurt else '') + f'{point}ことが{joy}のですね。' + _follow(facts)
            detail = _importance(item, levels, facts)
            return opening + ((hurt + join) if hurt else '') + detail + _follow(facts)
        if hurt:
            return day + original + f'ことが{joy}一方で、{hurt}気持ちもあるんですね。'
        return day + original + f'ことが{joy}んですね。'
    if not earlier and not point:
        if not hurt:
            return f'目標の{item.target}には届かなくても、{day}{topic}{result}のが{joy}んですね。'
        if item.scoped and subject and item.verb == '作る':
            return (f'{day}{topic}{result}んですね。'
                    + f'ここまで進んだのは{joy}けれど、目標の{item.target}に届かなかったのは{hurt}んですね。')
        if item.scoped and subject and item.verb == '読む':
            return (f'{day}{subject}は{result}んですね。'
                    + f'{setback}{join}そこまで読めたのは{joy}のですね。')
        if item.result_first and subject and item.verb == '読む':
            return f'{day}{topic}{result}ことは{joy}けれど、目標の{item.target}に届かなかったのは{hurt}んですね。'
        if item.result_first and item.verb in ('走る', '歩く'):
            return f'{day}{result}のが{joy}一方で、目標の{item.target}に届かなかったのは{hurt}んですね。'
        if next(iter(item.states)) == '喜び':
            return f'{day}{topic}{result}のは{joy}けれど、目標の{item.target}に届かなかったのは{hurt}んですね。'
        if subject and item.verb == '練習する':
            return f'{day}{topic}{result}ことが{joy}反面、目標の{item.target}に届かなかったのは{hurt}んですね。'
        if subject:
            return f'{setback}{join}{day}{topic}{result}ことが{joy}んですね。'
        return f'{setback}{join}{day}{result}のが{joy}んですね。'

    if earlier:
        lead = (f'{subject + "は" if subject else ""}同じ{item.target}を目指して、'
                f'前回は{earlier.context}{earlier.actual}、今回は{result}んですね。')
        setback = '目標には届かず' + hurt
    else:
        lead = f'{day}{topic}{result}んですね。'
    if not point:
        meaning = f'ここまで進めたことが{joy}ですね。'
    elif point.startswith(('初めて一人で', '初めて自分で')) and not earlier and subject:
        # Name what changed before returning to the amount still to do.
        if not reason or reason.endswith('もらっていた'):
            main = f'{day}{topic}{result}んですね。'
            if reason:
                if item.verb == '書く' and point == '初めて一人で書けた':
                    return (f'{reason}{subject}を、{day or "今回は"}{item.context}{item.actual}書けたんですね。'
                            + (f'{setback}{join}' if hurt else f'目標の{item.target}までいかなくても、')
                            + f'初めて一人でここまで書けたことが{joy}のですね。' + _follow(facts))
                main = f'{subject}は、{reason}んですね。'
                meaning = f'{day or "今回は"}{item.context}{item.actual}、{point}ことが{joy}のですね。'
            else:
                meaning = f'{joy}のは、{point}ことなんですね。'
            if not reason and hurt:
                return f'{day}{topic}{item.context}{item.actual}、{point}んですね。{setback}{join}ご自身の力でここまで進めたのは{joy}ですね。'
            return main + (f'{setback}{join}' if hurt else f'目標の{item.target}に届かなくても、') + meaning + _follow(facts)
        meaning = _importance(item, levels, facts)
    elif reason.endswith('もらっていた'):
        meaning = f'{reason}分、今回は{point}のが{joy}ですね。'
    elif not earlier and point.startswith(('初めて一人で', '自分の力で', '一人で')) and not reason:
        lead = ''
        meaning = f'{day}{topic}{item.context}{item.actual}、{point}のが{joy}んですね。'
    elif not earlier and point.startswith('時間内に') and item.actual in point:
        meaning = (f'{reason}だけに、' if reason else '') + f'時間内にここまで進められたのが{joy}ですね。'
    elif point == '集中できた' and not earlier and item.verb == '練習する':
        if not reason and hurt:
            return f'{setback}{join}{day}{topic}集中して{result}ことが{joy}んですね。'
        prefix = reason + 'だけに、' if reason else ''
        return (f'{day}{topic}{result}んですね。' + (f'{setback}{join}' if hurt else f'目標の{item.target}に届かなくても、')
                + f'{prefix}集中できたことが{joy}んですね。' + _follow(facts))
    elif not earlier and point == '途中で歩かずに走れた' and reason.endswith('歩いていた'):
        meaning = f'{reason}分、今回は途中で歩かずに走りきれたのが{joy}ですね。'
    else:
        meaning = _importance(item, levels, facts).replace('うれしいんですね。', 'うれしいですね。')
    if hurt:
        if point == '前より楽に走れた' and not earlier and reason.endswith('練習してきた'):
            return (f'{day}{result}んですね。目標の{item.target}に届かなかったのは{hurt}{join}'
                    + f'{reason}ぶん、前より楽に走れたことが{joy}のですね。' + _follow(facts))
        meaning = setback + join + meaning
    elif not earlier:
        meaning = f'目標の{item.target}に届かなくても、' + meaning
    return lead + meaning + _follow(facts)


def _personal_change(item, subject, levels, facts, earlier):
    """Anchor the follow-up in the person's own comparison or decision."""
    point = facts['point']
    choice = _DECISION.fullmatch(point)
    if not choice and not re.fullmatch(_EASIER, point):
        return None
    # A total such as 25問中 is not a goal. Keep its own existing rendering.
    if item.part:
        return None
    reason = facts.get('why', '')
    if reason and not reason.endswith(('してきた', 'していた')):
        return None
    when = item.day + 'は' if item.day else ''
    topic = subject + 'を' if subject else ''
    if earlier:
        when = f'前回は{earlier.actual}、今回は'
    target = (f'目標を{item.previous_goal}から{item.target}に変えて、' if item.previous_goal
              else f'{item.target}を目指して、')
    joy = levels['喜び'] + 'うれしい'
    # A shortfall and an emotion may coexist without the former being
    # the stated cause of the latter. Only bind the focus of joy.
    loss = _loss(item, levels) if '悲しみ' in levels else ''
    # 残念ですが can sound as if Emlis is passing judgment on the decision.
    contrast = (loss + ('気持ちもあるけれど、' if loss.endswith('な') else 'けれど、')) if loss else ''
    measure = when + topic + item.context + item.actual
    scene = f'{target}{measure}{_potential(item)}んですね。'
    if choice:
        # The person chose a stopping point. It says nothing about the
        # wisdom of stopping, nor about a desire to go further next time.
        if '区切' in point:
            decision = 'ご自身で区切りをつけられた'
        elif 'ここまで' in point:
            decision = '「ここまで」とご自身で決められた'
        else:
            decision = '切り上げるタイミングをご自身で決められた'
        if point.startswith('初めて'):
            decision = '初めて' + decision
        usual = 'いつもは無理をするところで' if facts.get('usually') else ''
        return scene + f'{contrast}{usual}{decision}のは、{joy}ですね。'
    # Preserve an explicit wish. Let a question about the cause end
    # without further explanation if the person said they did not know.
    lead = reason + '分、' if reason else ''
    if facts.get('next') or facts.get('unknown') or earlier:
        return scene + f'{contrast}{lead}{point}のが{joy}ですね。' + _follow(facts)
    result = f'{measure}を{point}' if not topic else f'{measure}、{point}'
    observation = f'{target}{lead}{result}のが{joy}んですね。'
    if item.verb in ('走る', '歩く') and item.actual.endswith(('キロ', 'km', 'ｋｍ')):
        parallel = loss + '気持ちもある中で、' if loss else ''
        return observation + parallel + '距離だけでは見えないその変化を、Emlisも一緒に喜びたいです。'
    return scene + f'{contrast}{lead}{point}のは、{joy}ですね。'


def _compose(item, subject, levels, facts, earlier):
    if response := _personal_change(item, subject, levels, facts, earlier):
        return response
    if item.previous_goal:
        topic = subject + 'を' if subject else ''
        when = item.day + 'は' if item.day else ''
        result = item.context + item.actual + _potential(item)
        change = f'{item.previous_goal}から{item.target}に'
        joy = levels['喜び'] + 'うれしい'
        hurt = _loss(item, levels).removesuffix('な') if '悲しみ' in levels else ''
        contrast = (f'目標に届かなかったのは{hurt}' + ('ですが、' if hurt.endswith('残念') else 'けれど、')) if hurt else ''
        if earlier:
            opening = (f'{subject + "は" if subject else ""}前回は{earlier.context}{earlier.actual}、'
                       f'今回は目標を{change}変えて、{result}んですね。')
        elif not facts['point']:
            if item.verb == '走る' and hurt:
                return (f'{when}{result}んですね。目標を{change}変えて、そこまでは届かず'
                        + hurt + ('ですが、' if hurt.endswith('残念') else 'けれど、') + f'走れたことは{joy}のですね。')
            return f'目標を{change}変えたんですね。{contrast}{when}{topic}{result}ことが{joy}のですね。'
        elif subject and facts['point'] == 'やっと書き始められた':
            reason = facts.get('why', '')
            if not reason or reason.endswith(('先延ばしにしていた', '後回しにしていた')):
                opening = f'{reason}{subject}を、{when}{result}んですね。'
                setback = f'目標を{change}変えて'
                if hurt:
                    setback += f'、そこまで届かなかったのは{hurt}' + ('ですが' if hurt.endswith('残念') else 'けれど')
                return opening + setback + f'、やっと書き始められたことが{joy}のですね。' + _follow(facts)
            opening = f'目標を{change}変えて、{when}{topic}{result}んですね。'
        else:
            opening = f'目標を{change}変えて、{when}{topic}{result}んですね。'
        detail = _importance(item, levels, facts) if facts['point'] else f'ここまで進めたことが{joy}のですね。'
        if detail.endswith('うれしいんですね。'):
            detail = detail.removesuffix('んですね。') + 'ですね。'
        return opening + contrast + detail + _follow(facts)
    if item.context or item.result_first or item.part or item.scoped:
        return _measured_reply(item, subject, levels, facts, earlier)
    if not facts['point']:
        return _without_point(item, subject, levels, earlier)
    intro = _scene(item, subject, earlier)
    meaning = _importance(item, levels, facts)
    joy = levels['喜び'] + 'うれしい'
    point, reason = facts['point'], facts.get('why', '')
    if not earlier and '悲しみ' not in levels and not reason and not item.day:
        if subject and point in ('初めて一人で' + _potential(item), '初めて一人でできた'):
            topic = subject
            return (f'{topic}は目標の{item.target}に届かなくても、'
                    f'初めて一人で{item.actual}{_potential(item)}のが{joy}んですね。')
        if point in ('締め切りに間に合いそうな', '締切に間に合いそうな') and subject:
            return (f'{subject}は目標の{item.target}までいかなくても、{item.actual}{_potential(item)}ことで、'
                    f'{point}のが{joy}んですね。')
        if point == '自分の言葉で書けた' and subject:
            return f'{subject}は目標の{item.target}に届かなくても、{item.actual}をご自身の言葉で書けたのが{joy}んですね。'
        if point in ('苦手な問題が解けた', '難しい問題が解けた'):
            return f'目標の{item.target}のうち、{item.actual}解けたんですね。その中でも、{point}のが{joy}ですね。'
    if not earlier and not item.day and '悲しみ' not in levels and subject and item.verb in ('書く', '描く'):
        if reason.endswith('もらっていた') and point in ('初めて一人でできた', '初めて一人で' + _potential(item)):
            intro = f'{reason}{subject}を、今回は初めて一人で{item.actual}{_potential(item)}んですね。'
            meaning = f'目標の{item.target}には届かなくても、ご自身の力でここまで進められたのは{joy}ですね。'
        elif reason.endswith('自分の言葉で書けなかった') and point == '自分の言葉で書けた':
            intro = f'{reason}{subject}を、今回は{item.actual}書けたんですね。'
            meaning = f'{item.target}には届かなくても、ご自身の言葉で書けたことが{joy}んですね。'
    if '悲しみ' in levels:
        hurt = _loss(item, levels)
        bridge = '気持ちもありますが、' if hurt.endswith('な') else 'けれど、'
        if next(iter(item.states)) == '喜び':
            meaning = meaning.removesuffix('んですね。') + 'けれど、' + f'目標に届かなかったのは{hurt}んですね。'
        elif item.verb == '走る' and not earlier:
            day = item.day + 'は' if item.day else ''
            intro = f'目標の{item.target}には届かず、{hurt}{bridge}'
            if point == '途中で歩かずに走れた':
                if reason.endswith('途中で歩いていた'):
                    intro = f'{day}{item.actual}。目標の{item.target}に届かなかったのは{hurt}んですね。'
                    meaning = f'{reason}分、今回は歩かずに走りきれたのが{joy}ですね。'
                else:
                    lead = f'{reason}だけに、' if reason else ''
                    meaning = f'{lead}{day}{item.actual}を歩かずに走りきれたのが{joy}んですね。'
            elif point == '前より楽に走れた':
                if reason and not reason.endswith('してきた'):
                    intro = _scene(item, subject, earlier)
                    meaning = f'目標には届かず{hurt}{bridge}' + meaning
                    return intro + meaning + _follow(facts)
                lead = f'{reason}分、' if reason else ''
                meaning = f'{lead}{day}{item.actual}を{point}のが{joy}んですね。'
            else:
                intro = _scene(item, subject, earlier)
                meaning = f'目標には届かず{hurt}{bridge}' + meaning
        elif point.startswith('やっと') and reason.endswith('していた') and not earlier:
            intro = f'{item.day}は{item.actual}。' if item.day else f'{item.actual}{_potential(item)}んですね。'
            meaning = f'目標の{item.target}には届かず{hurt}{bridge}' + meaning
        else:
            meaning = f'目標には届かず{hurt}{bridge}' + meaning
    if intro.endswith('んですね。') and meaning.endswith('うれしいんですね。'):
        meaning = meaning.removesuffix('んですね。') + 'ですね。'
    return intro + meaning + _follow(facts)


def messages(source):
    if data := _known(source):
        return [{'role': 'system', 'content': (
            'Emlisから日記を書いた本人へのお返事です。読点と文末を読みやすく整え、本文だけを返します。'
            '自然なところは残します。目標と実際にできたこと、数字、感情の強さ、本人が喜んだ理由は変えません。'
            '励ましや助言、評価、質問を足しません。')},
            {'role': 'user', 'content': json.dumps({'下書き': _compose(*data)}, ensure_ascii=False)}]


def receive(source, draft):
    if data := _known(source):
        body = _compose(*data)
        def wording(text):
            return text.replace('、', '').replace('のですね。', 'んですね。').replace('けれど', 'けど')
        # Japanese numerals often come back padded with ASCII spaces.
        # Only strip padding outside digit runs and compare the entire
        # result, including the exact spelling and width of both counts.
        if draft:
            polished = re.sub(r'(?<!\d) +(?=\d)|(?<=\d) +(?!\d)', '', draft.strip())
            if not re.search(r'(?:^|[。、])、|、。|\s|\d、\d', polished) and wording(polished) == wording(body):
                return polished
        return body


def chart(current, reply, comparison, score):
    item = read(current)
    if not item or comparison.get('previous_day_id'):
        return None
    levels = {e['type']: e['strength'] for e in current['emotion_details']}
    if levels != comparison['current'] or not comparison['previous'].keys() <= levels.keys():
        return None
    changes = []
    for mood in item.states:
        prior = comparison['previous'].get(mood)
        if prior in score and prior != levels[mood]:
            changes.append(mood + ('は大きく' if score[levels[mood]] > score[prior] else 'は小さく'))
    if changes:
        when = '同じ日の前の記録' if comparison['same_day'] else '前日'
        if item.context and len(changes) == 1:
            return reply + '\n\n' + when + 'と比べると、' + changes[0].replace('は', 'が') + 'なっていますね。'
        return reply + '\n\n' + when + 'と比べて、今回は' + '、'.join(changes) + 'なっています。'
