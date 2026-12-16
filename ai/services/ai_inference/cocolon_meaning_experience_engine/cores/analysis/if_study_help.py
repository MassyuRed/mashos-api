"""When helping someone study, leave the answer for the learner to find."""
from __future__ import annotations

from dataclasses import dataclass
import re


_CHILD = r'(?:子ども|子供|こども)'
_LEARNER = rf'(?:{_CHILD}|息子|娘|妹|弟|生徒|後輩|友達|友人)'
_ANSWER = r'(?:正しい)?(?:解答|答え|正解)'
_LIMIT = re.compile(
    rf'(?:私は、?)?(?:(?P<who>{_LEARNER})には?[、 ]*)?{_ANSWER}(?:を|は)'
    r'(?:教え|言い|伝え|見せ|渡し)(?:たくない(?:です)?|たくありません|ません|ない)')
_GOAL = re.compile(
    rf'(?P<who>{_LEARNER})(?:が(?:自分|一人)で(?:考え(?:られ)?|解け)るように[、 ]*|の)'
    r'(?:宿題|算数の宿題|数学の宿題|課題)を(?:手伝い|サポートし)たい(?:です)?。?')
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

    def view(self, action):
        """Use the proposed action, not a heading or a guessed future reaction."""
        if not re.fullmatch(r'(?:[^。！？]{4,260}。){1,2}', action):
            return None
        if re.search(r'やめ|諦め|見放|放置|拒否|無理に|強制|必ず|させ(?:ます|て|る)|ません|ない|代わりに|'
                     r'聞かず|読まず|見守らず|待たず|ずに解き|解き方を教え|(?:読んだ|待った|聞いた|見守った|ました)(?:のは|。)', action):
            return None
        peer = self.learner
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
        if stuck:
            return ('つまずいたところを一緒に探す自分',
                    f'{peer}と、どこで手が止まったのかを一緒に確かめます。'
                    'そこから先は、本人が自分で試せるように時間を取ります。'
                    '誰かを手伝うとき、まず何に困っているのかを一緒に探す自分をどう感じますか？',
                    '一緒にどの部分を見直せばよいかは、話を聞くまで分かりません。',
                    '手が止まったところを一緒に探すこと', '一緒に見直す部分')
        if listen:
            return ('どこまで考えたかを聞く自分',
                    f'{peer}に、どこまで自分で考えたかを聞きます。'
                    '答えが出る前でも、そこまでどう考えたのかに耳を傾けます。'
                    '人に頼られたとき、答えが合っているかよりも、そこに至るまでの考え方に目を向ける自分をどう思いますか？',
                    'これまでにどんな方法を試したかは、聞くまで分かりません。',
                    '途中までの考えを聞くこと', 'すでに試した方法')
        if read:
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
