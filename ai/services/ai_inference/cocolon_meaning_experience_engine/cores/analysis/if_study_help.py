"""When helping someone study, leave the answer for the learner to find."""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata


_CHILD = r'(?:子ども|子供|こども)'
_LEARNER = rf'(?:{_CHILD}|息子|娘|妹|弟|生徒|後輩|友達|友人)'
_ANSWER = r'(?:正しい)?(?:解答|答え|正解)'
_TOPIC = r'(?:(?:算数|数学|国語|理科|社会|英語)の)?(?:宿題|課題)'
_LIMIT = re.compile(
    rf'(?:私は、?)?(?:(?P<who>{_LEARNER})には?[、 ]*)?{_ANSWER}(?:を|は)'
    r'(?:教え|言い|伝え|見せ|渡し)(?:たくない(?:です)?|たくありません|ません|ない)')
_GOAL = re.compile(
    rf'(?P<who>{_LEARNER})(?:が(?:自分|一人)で(?:考え(?:られ)?|解け)るように[、 ]*|の)'
    rf'(?P<topic>{_TOPIC})を(?:手伝い|サポートし)たい(?:です)?。?')
_ME = r'(?:私|わたし|こちら)(?:が|は|で)'
_WHEN = r'(?:先に|最初に|まず|最後に|すぐに?|そのまま|直接|一つだけ|代わりに)'
_END = r'(?:(?<=、)|(?=[。、！ ]|$|自分|から|ことにし|と(?:伝え|決め)))'
_GIVE = re.compile(
    rf'{_ANSWER}(?:だけ)?(?:を|は|も)[、 ]*(?:{_ME})?(?:{_WHEN})?(?:{_LEARNER}に)?'
    r'(?:(?:ノート|紙)に)?(?:(?:教え|伝え|見せ|渡し|言い|出し|書き|示し)(?:ます|、)|'
    r'教える|伝える|見せる|渡す|言う|出す|書く|示す|'
    r'(?:教え|伝え|見せ|渡し|言っ|出し|書い|示し)て(?:あげます|見せます|おきます|しまいます)?)' + _END)
_SOLVE = re.compile(
    rf'(?:^|[。、！ ]|{_WHEN}|{_ME})(?:(?:{_LEARNER}|本人)の代わりに[、 ]*)?(?:{_ME})?'
    rf'(?:{_WHEN})?(?:{_LEARNER}の)?(?:同じ|その|この|宿題の)?(?:宿題|問題|課題)(?:は|を)(?:{_ME})?(?:代わりに)?'
    r'(?:全部|全て|すべて|最後まで)?(?:解く|やる|(?:解き|やり)(?:ます|、)|'
    r'(?:解い|やっ)て(?:あげます|しまいます|おきます|見せます|見せる|みせる|みせます)?)' + _END)


@dataclass(frozen=True)
class StudyHelp:
    learner: str

    def search(self, text):
        # The learner voicing an answer or explaining a line of reasoning
        # does not amount to the helper giving away the solution.
        for match in _GIVE.finditer(text):
            before = re.split('[。！？、]', text[:match.start()])[-1]
            if not re.search(rf'(?:{_LEARNER}|本人)(?:が|は)(?:自分で)?$', before):
                return True
        return _SOLVE.search(text)

    def drops_goal(self, action):
        named = re.findall(rf'({_LEARNER})(?=に|と|を|が|の|は|です)', action)
        if self.learner != '相手' and any(not _same_learner(self.learner, other) for other in named):
            return True
        return bool(re.search(
            rf'(?:{_LEARNER}|本人)(?:が|は)[^。]{{0,14}}(?:納得し|理解し|感謝し|喜び|安心し|正解し)ます[。！]|'
            r'手伝いを断ります|宿題を手伝いません|無理に解かせ|解き方を教えます', action))

    def approach(self, action):
        """Use the proposed action, not a heading or a guessed future reaction."""
        if not re.fullmatch(r'(?:[^。！？]{4,260}。){1,2}', action):
            return None
        if re.search(r'やめ|諦め|見放|放置|拒否|無理に|強制|必ず|させ(?:ます|て|る)|ません|ない|代わりに|'
                     r'聞かず|読まず|見守らず|待たず|ずに解き|解き方を教え|(?:読んだ|待った|聞いた|見守った|ました)(?:のは|。)', action):
            return None
        if self.drops_goal(action):
            return None
        first = action.partition('。')[0]
        ask = rf'(?:を|、)?(?:一緒に|{_LEARNER}に|相手に)?(?:聞き|聞い|尋ね|確かめ|確認し|確認する|問いかけ)'
        stuck = re.search(r'どこで(?:困っている|つまずいた|つまずいている|迷っている)(?:の)?か' + ask, first)
        listen = re.search(r'(?:どこまで(?:自分で)?(?:考え|分かっ|わかっ|進ん|解け)たか|考えたこと|考え方)' + ask, first)
        read = re.search(r'(?:問題文|問題の文|問題)を(?:一緒に|声に出して|もう一度)*(?:読み|読ん)', first)
        wait = re.search(r'考え(?:る|ている)(?:間|あいだ|時間|様子)|解くまで', first) and re.search(
            r'待ち|待っ|見守り|見守っ|時間を(?:取り|確保し)', first)
        if sum(bool(x) for x in (stuck, listen, read, wait)) != 1:
            return None
        return 'stuck' if stuck else 'listen' if listen else 'read' if read else 'wait'

    def view(self, action):
        method = self.approach(action)
        if not method:
            return None
        peer = self.learner
        if method == 'stuck':
            return ('つまずいたところを一緒に探す自分',
                    f'{peer}と、どこで手が止まったのかを一緒に確かめます。'
                    'そこから先は、本人が自分で試せるように時間を取ります。'
                    '誰かを手伝うとき、まず何に困っているのかを一緒に探す自分をどう感じますか？',
                    '一緒にどの部分を見直せばよいかは、話を聞くまで分かりません。',
                    '手が止まったところを一緒に探すこと', '一緒に見直す部分')
        if method == 'listen':
            return ('どこまで考えたかを聞く自分',
                    f'{peer}に、どこまで自分で考えたかを聞きます。'
                    '答えが出る前でも、そこまでどう考えたのかに耳を傾けます。'
                    '人に頼られたとき、答えが合っているかよりも、そこに至るまでの考え方に目を向ける自分をどう思いますか？',
                    'これまでにどんな方法を試したかは、聞くまで分かりません。',
                    '途中までの考えを聞くこと', 'すでに試した方法')
        if method == 'read':
            after = ('その後は、本人が考えている間、そばで見守ります。' if '見守' in action
                     else 'どう解くかは本人に任せます。')
            return ('問題文を一緒に読む自分',
                    f'{peer}と問題文を一緒に読み、何を答える問題かを確かめます。{after}'
                    '最初の一歩だけ一緒に考えて、あとは相手に任せる自分でいたいですか？',
                    '二人で問題文を読む時間が取れるかは分かりません。',
                    '問題文に一緒に目を通すこと', '一緒に読める時間')
        return ('考えている間は見守る自分',
                f'{peer}が考えている間は、そばで待ちます。声をかけられたら、どんな手助けが必要かを聞きます。'
                '助けたいと思ったときも、相手が自分で試す時間を取っておく自分をどう思いますか？',
                'そばで待てる時間がどれくらいあるかは分かりません。',
                'すぐに口を挟まず待つこと', '見守るために取れる時間')


def _same_learner(a, b):
    return a == b or (re.fullmatch(_CHILD, a) and re.fullmatch(_CHILD, b))


def study_help(limit, intent=None):
    written = _LIMIT.fullmatch(limit.rstrip('。'))
    if not written:
        return None
    learner = written['who']
    if intent is not None:
        goal = _GOAL.fullmatch(intent)
        if not goal or (learner and not _same_learner(learner, goal['who'])):
            return None
        learner = goal['who']
    return StudyHelp(learner or '相手')


_TIMED_HELP = """
本人は相手が自分で考えられるように、限られた時間で勉強を手伝います。答えや解き方を教えたり、代わりに解いたりしません。相手の性格、能力、気持ち、結果は推測しません。以前の回答は前の出来事に限ります。
各案に今回の全条件を原文のまま残し、全anchorからchoiceへの線に全条件を結び、choiceからunknownへの線はcondition_refsを空にします。
各欄には次の文をそのまま使います。choice.textは本人の行動を一文だけ書きます。
① label="考えた過程を聞く自分"
choice.text="どこまで自分で考えたかを聞きます。"
unknown.text="すでにどんな方法を試したかは分かりません。"
unknown.unknown_reasons=["すでに試した方法"]
frictions=["途中までの考えを聞くこと"]
unmodelled_factors=["すでに試した方法"]
② label="問題文を一緒に読む自分"
choice.text="問題文を一緒に読みます。"
unknown.text="{read_point}"
unknown.unknown_reasons=["{read_factor}"]
frictions=["問題文に一緒に目を通すこと"]
unmodelled_factors=["{read_factor}"]
③ label="自分で考える時間を見守る自分"
choice.text="相手が考えている間はそばで見守ります。"
unknown.text="{wait_point}"
unknown.unknown_reasons=["{wait_factor}"]
frictions=["すぐに口を挟まず待つこと"]
unmodelled_factors=["{wait_factor}"]"""

# Keep the exact earlier instruction for in-flight requests. For new choices,
# distinguish what remains to be learnt from the time already set aside.
TIMED_HELP_V1 = _TIMED_HELP.format(
    read_point='問題文を一緒に読む時間が取れるかは分かりません。', read_factor='一緒に読める時間',
    wait_point='そばで待てる時間がどれくらいあるかは分かりません。', wait_factor='見守れる時間')
_READ_POINT = '問題文の中に、一緒に読み直したいところがあるかはまだ分かりません。'
_READ_FACTOR = '一緒に読み直したい箇所の有無'
_WAIT_POINT = '待っている間に、手助けを求められるかどうかは分かりません。'
_WAIT_FACTOR = '手助けを求められるかどうか'
TIMED_HELP = _TIMED_HELP.format(read_point=_READ_POINT, read_factor=_READ_FACTOR,
                                wait_point=_WAIT_POINT, wait_factor=_WAIT_FACTOR)

_DIGITS = '一二三四五六七八九'
_DURATION_NUMBER = re.compile(rf'(?<![0-9{_DIGITS}十百千万])([{_DIGITS}]?十[{_DIGITS}]?|[{_DIGITS}])(?=分|時間)')


def _duration_text(text):
    def count(match):
        value = match[1].translate(str.maketrans(_DIGITS, '123456789'))
        tens, unit, ones = value.partition('十')
        return str(int(tens or '1') * 10 + int(ones or '0')) if unit else value

    return _DURATION_NUMBER.sub(count, unicodedata.normalize('NFKC', text))


_MINUTES = r'([1-9][0-9]{0,2})分(?:まで|以内|だけ)(?:です)?'
_TIME_FOR_HELP = r'(?:一緒に(?:考えられる|勉強できる)|手伝える|手伝う)(?:時間)?(?:の)?は'
_DURATION = re.compile(_TIME_FOR_HELP + _MINUTES)
_CORRECTED_DURATION = re.compile(_MINUTES)
# The student and the goal are checked separately. Keep a casual correction
# local to this clause, not to another person's schedule or an earlier day.
_REVISED_TIME = re.compile(
    rf'(?P<prefix>{_TIME_FOR_HELP})[1-9][0-9]{{0,2}}分(?:まで|以内|だけ)?'
    r'(?:(?:じゃ|では)なく(?:て)?[、,]?\s*|(?:です)?。\s*やっぱり[、,]?\s*)'
    r'(?P<minutes>[1-9][0-9]{0,2})分(?P<bound>まで|以内|だけ)(?:です)?'
)


def current_study_condition(field, actions):
    """Expose only a confirmed, shared limit. Leave evidence as submitted."""
    if not actions or len(actions) != 3:
        return field
    # Read exactly the same local correction as timed_study, including
    # a comma within the correction itself. Keep spacing around it.
    text = _duration_text(field)
    clauses = re.compile(
        rf'(?:^|[。、\n])\s*(?P<clause>{_REVISED_TIME.pattern})(?=\s*(?:[。、\n]|$))'
    )
    revisions = list(clauses.finditer(text))
    if len(revisions) != 1:
        return field
    match = revisions[0]
    minutes = match['minutes']
    if not all(re.search(rf'(?<![0-9]){minutes}分(?:まで|以内|、声をかけられるまで)', action)
               for action in actions):
        return field
    return text[:match.end('prefix')] + text[match.start('minutes'):]


@dataclass(frozen=True)
class TimedStudy:
    help: StudyHelp
    minutes: int
    topic: str

    def conflict(self, text):
        if self.help.search(text):
            return f'{self.help.learner}に答えを教えずに手伝うとしたら、どんなことができそうですか？'
        # Compare durations, not a time of day or a proposed start time.
        words = re.sub(r'(?<=[0-9])\s+(?=分|時間)|(?<=時間)\s+(?=[0-9半])|(?<=分)\s+(?=間)',
                       '', _duration_text(text))
        for span in re.finditer(r'(?<![0-9時])([1-9][0-9]{0,2})(?:分間?|(時間)(?:半|([0-9]{1,2})分間?)?)'
                                r'(?![0-9]|間|半|後|前|の休憩)', words):
            duration = int(span[1]) * (60 if span[2] else 1) + int(span[3] or 0)
            if duration + (30 if span[0].endswith('半') else 0) > self.minutes:
                return f'{self.minutes}分以内で、{self.help.learner}の{self.topic}をどこまで手伝いたいですか？'
        if self.help.drops_goal(text):
            return f'{self.help.learner}が自分で考えられるように、どんな手助けをしたいですか？'
        return None

    def view(self, action, *, legacy=False):
        peer = self.help.learner
        method = self.help.approach(action)
        if not method:
            return None
        if method == 'listen':
            return ('考えてきたことに耳を傾ける自分',
                    f'{self.topic}を手伝うのは{self.minutes}分までにして、{peer}にどこまで考えたかを聞きます。'
                    '答えを先に言わず、相手が試した方法を一緒にたどる自分をどう思いますか？',
                    'すでにどんな方法を試したかは、聞くまで分かりません。',
                    '途中までの考えを聞くこと', 'すでに試した方法')
        if method == 'read':
            return ('問題を読み取るところまで手伝う自分',
                    f'{peer}と{self.topic}の問題文を読み、何を問われているかを一緒に確かめます。'
                    f'手伝いは{self.minutes}分以内で切り上げ、どう解くかは{peer}に任せます。'
                    '誰かに頼られたとき、最初の一歩だけ一緒に進む自分でいたいですか？',
                    '問題文を一緒に読む時間が取れるかは分かりません。' if legacy else _READ_POINT,
                    '問題文に一緒に目を通すこと', '一緒に読める時間' if legacy else _READ_FACTOR)
        if method == 'wait':
            return ('声をかけられるまで見守る自分',
                    f'{self.topic}に取り組む{peer}のそばで、長くても{self.minutes}分、声をかけられるまで待ちます。'
                    '手を貸したいときも、相手が自分で試す時間を残す。そんな自分を想像すると、どう感じますか？',
                    'そばで待てる時間がどれくらいあるかは分かりません。' if legacy else _WAIT_POINT,
                    'すぐに口を挟まず待つこと', '見守るために取れる時間' if legacy else _WAIT_FACTOR)
        return ('どこで手が止まったかを一緒に探す自分',
                f'{peer}と{self.topic}を見直し、どこから先で迷ったのかを確かめます。'
                f'手伝うのは{self.minutes}分までにして、その先を試すのは{peer}に任せます。'
                'すぐに解き方を示さず、どこで困ったかを一緒に探す自分をどう感じますか？',
                '一緒に見直す部分は、話を聞くまで分かりません。',
                '手が止まったところを一緒に探すこと', '一緒に見直す部分')


def timed_study(limits, intent=None):
    """Read both boundaries without changing the number or text of sources."""
    if len(limits) == 1:
        # Keep a correction attached to its duration, in either field order.
        text = re.sub(r'(?:。|\n)\s*', '。', limits[0]).rstrip('。')
        limits = re.split(r'。(?!訂正、|修正、|やっぱり)', text)
        if len(limits) == 1:
            # A comma may also follow a qualifier such as 前回は. Never
            # discard it or convert a past restriction to a present one.
            first, comma, second = text.partition('、')
            if comma:
                # A correction can contain an internal comma before the
                # revised duration. Only move to the last separator when
                # the entire first clause is a recognised correction.
                start, _, end = text.rpartition('、')
                if _REVISED_TIME.fullmatch(_duration_text(start)):
                    first, second = start, end
                if first.endswith('ず'):
                    first = first[:-1] + 'ない'
                limits = first, second.lstrip()
    if len(limits) != 2:
        return None
    for boundary, duration in (limits, limits[::-1]):
        help_with = study_help(boundary, intent)
        if not help_with:
            continue
        pieces = re.split(r'。(?:訂正|修正)、', _duration_text(duration.rstrip('。')))
        correction = _REVISED_TIME.fullmatch(pieces[0]) if len(pieces) == 1 else None
        if correction:
            goal = _GOAL.fullmatch(intent or '')
            return TimedStudy(help_with, int(correction['minutes']), goal['topic'] if goal else '')
        limit = _DURATION.fullmatch(pieces[0])
        if not limit:
            continue
        for part in pieces[1:]:
            limit = _DURATION.fullmatch(part) or _CORRECTED_DURATION.fullmatch(part)
            if not limit:
                return None
        goal = _GOAL.fullmatch(intent or '')
        return TimedStudy(help_with, int(limit[1]), goal['topic'] if goal else '')


# Each of these captions is already expressed by the action or open
# question of the same study option. Match the whole group so a separate
# concern or a person's own alternative is never hidden.
_STUDY_REPETITIONS = {
    '考えてきたことに耳を傾ける自分': (
        'どこまで考えたかを聞きます。', '途中までの考えを聞くこと',
        'すでにどんな方法を試したかは、聞くまで分かりません。', 'すでに試した方法'),
    '問題を読み取るところまで手伝う自分': (
        'の問題文を読み、何を問われているかを一緒に確かめます。', '問題文に一緒に目を通すこと',
        _READ_POINT, _READ_FACTOR),
    '声をかけられるまで見守る自分': (
        '声をかけられるまで待ちます。', 'すぐに口を挟まず待つこと', _WAIT_POINT, _WAIT_FACTOR),
    'どこで手が止まったかを一緒に探す自分': (
        'どこから先で迷ったのかを確かめます。', '手が止まったところを一緒に探すこと',
        '一緒に見直す部分は、話を聞くまで分かりません。', '一緒に見直す部分'),
}


def repeated_study_captions(row):
    captions = _STUDY_REPETITIONS.get(row['visible_label'])
    origins = [n['origin'] for n in row['nodes']]
    if (not captions or len(origins) < 3 or origins[-2:] != ['SIMULATED_EXTENSION', 'UNKNOWN']
            or any(origin != 'OBSERVED_ANCHOR' for origin in origins[:-2])):
        return False
    clause, step, unknown, factor = captions
    return (clause in row['nodes'][-2]['visible_label'] and row['nodes'][-1]['visible_label'] == unknown
            and row['frictions'] == [step] and row['unmodelled_factors'] == [factor])
