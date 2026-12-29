"""Help with a named task while retaining responsibility for one's own work."""
from __future__ import annotations

from dataclasses import dataclass
import re

from .if_study_help import _duration_text


_PEER = r'後輩|同僚|先輩|部下|上司|相手|友人'
_DOCUMENT = r'発表資料|会議資料|資料|企画書|報告書|提案書|原稿'
_ALL = r'(?:全部|すべて|全て|丸ごと|一人で|ひとりで|最初から最後まで|最後まで)'
_LIMIT = re.compile(
    rf'(?:私は、?)?(?P<peer>{_PEER})の代わりに[、 ]*(?P<work>{_DOCUMENT})(?:作り|の作成)?(?:を|は)'
    rf'{_ALL}(?:作り|作成し|仕上げ|書き|引き受け)(?:たくない(?:です)?|たくありません|ません)')
_GOAL = re.compile(
    rf'(?P<peer>{_PEER})(?:に|から)(?P<work>{_DOCUMENT})(?:作り|づくり|の作成|を書くの)を'
    r'(?:手伝って(?:欲しい|ほしい)と|手伝うように)?(?:頼まれた|依頼された)(?:ので|から)[、 ]*'
    r'(?:自分|私)の(?:仕事|作業|業務)(?:も|を)進めながら(?:手伝い|協力し)たい(?:です)?。?')
_DO = (r'(?:(?:作り|書き|仕上げ|作成し|完成させ|引き受け)(?:ます|、)|'
       r'(?:作っ|書い|仕上げ|作成し|完成させ|引き受け)て(?:しまいます|あげます|おきます)?|'
       r'作る|書く|仕上げる|作成する|完成させる|引き受ける)'
       r'(?:(?<=、)|(?=[、。！ ]|$|自分|から|ことにし))')
_ME = r'(?:私|自分|こちら)(?:が|は|で)'


@dataclass(frozen=True)
class SharedWork:
    peer: str
    work: str

    def search(self, text):
        """A complete review or one's own document is not a takeover."""
        task = rf'{self.work}(?:作り|づくり|の作成|の執筆)?(?:を|は)'
        person = rf'(?:{self.peer}|本人|相手)'
        return re.search(
            rf'(?:^|[。、！ ]|まず|それから)(?:{person}の代わりに[、 ]*(?:{_ME})?(?:{task})?(?:{_ALL})?|'
            rf'(?:{_ME})?(?:{person}の)?{task}(?:{_ME})?{_ALL}(?:{_ME})?|'
            rf'(?:{_ME})(?:{person}の)?{task}|{person}の{task}(?:{_ME})?){_DO}', text)

    def drops_goal(self, text):
        # Preserve the option of a short pause. Giving up one of the two
        # tasks, assigning work to someone else or claiming agreement differs.
        other = rf'(?:{self.peer}|相手|本人)'
        if re.search(
                rf'(?:自分|私)の(?:仕事|業務|作業)(?:を|は)(?:すべて|全部|完全に)?'
                r'(?:後回しにし|やめ|諦め|放棄し|ほかの人に任せ)(?:て(?!は|も|いな|いま)|ます|、)|'
                r'(?:自分|私)の(?:仕事|業務|作業)だけを(?:進め|優先し)ます|'
                rf'(?:{other}の(?:依頼|手伝い)を|{other}に)断(?:って|ります)|'
                rf'{other}(?:は|が)[^。]{{0,16}}(?:納得し|同意し|感謝し|引き受け|喜び|安心し)ます[。！]', text):
            return True
        return any(p not in (self.peer, '相手') for p in re.findall(
            rf'({_PEER})(?=の{self.work}|に(?:どこ|何を|作って|任せ)|と(?:相談し|分担し|一緒に))', text))

    def view(self, action):
        """Keep the means of helping and the part that remains the other person's."""
        if (self.search(action) or self.drops_goal(action)
                or re.search(r'やめ|諦め|ない|ません|ずに|拒否|させま|強制|必ず|代わりに|(?:決め|区切ら|聞か|相談せ)ず', action)
                or any(p not in (self.peer, '相手') for p in re.findall(rf'({_PEER})(?=に|へ|の|が|と|から)', action))):
            return None
        # In a suggested line of dialogue, keep the concrete offer and the
        # person's own work. A suggestion is not an agreement by the other person.
        offer = re.fullmatch(
            rf'(?:{self.peer}|相手)に(?:「([^「」！？。]{{4,120}})」|([^「」！？。]{{4,120}}))'
            r'と(?:伝え|提案し|話し|約束し)[、 ]*((?:自分|私)の(?:タスク|仕事|作業|業務)[^「」。！？]{1,60})。', action)
        if offer:
            return self._limited_offer(offer[1] or offer[2], offer[3])
        if not re.fullmatch(r'(?:[^。！？「」『』]{5,200}。){1,2}', action):
            return None
        first = action.partition('。')[0]
        time = re.search(r'(?:手伝う|手伝いの|相談の|一緒に作業する)時間を(?:先に)?(?:区切|決め|限|設定)', first)
        share = re.search(r'(?:どの部分を担当するか|役割分担|分担|担当する(?:部分|範囲))を?[、 ]*'
                          rf'(?:(?:{self.peer}|相手)と)?(?:相談し|話し合|提案し|決め)', first)
        ask = re.search(r'(?:どこで困っているか|困っている(?:こと|箇所|ところ)|つまずいている(?:点|ところ))を?'
                        r'(?:尋ね|聞き|聞い|確認し)', first)
        if sum(bool(option) for option in (time, share, ask)) != 1:
            return None
        if time:
            return ('手伝う時間を先に決める自分',
                    f'自分の仕事に必要な時間を確かめてから、何時までなら{self.work}を一緒に見られるかを{self.peer}に伝えます。'
                    '決めた時間になったら自分の仕事に戻ります。頼まれるたびに、先に時間を区切って手伝う自分をどう感じますか？',
                    '二人で作業できる時間がどれくらいあるかは分かりません。',
                    '終わりの時間を先に伝えること', '二人で作業できる時間')
        if share:
            return ('どの部分を受け持つか相談する自分',
                    f'自分の仕事の進み具合を確かめて、{self.work}のどこなら引き受けられそうかを考えます。'
                    f'その部分を{self.peer}に伝えて、分担を相談します。'
                    '誰かに頼まれたとき、できることと相手に任せたいことの両方を伝える自分でいたいですか？',
                    f'{self.work}の中に、別々に作れる部分があるかは分かりません。',
                    '自分が受け持てる範囲を見積もること', '分担できる作業の範囲')
        return ('困っているところを一緒に考える自分',
                f'自分の仕事がひと区切りついたら、{self.peer}に{self.work}のどこで困っているかを聞きます。'
                'そこからどう進めるかを一緒に考えて、続きは本人に任せます。'
                '頼られるたびに、相手がどう進めたいかを聞くところから始める自分をどう思いますか？',
                '自分の仕事をいつ区切れるかは分かりません。',
                '相談する時間をつくること', '自分の仕事がひと区切りつく時期')

    def _limited_offer(self, offer, own_work):
        if (re.fullmatch(rf'(?:まずは?|先に)?(?:{self.work}の)?(?:骨子|大枠|構成案)(?:だけ)?を?(?:作って|考えて)[、 ]*'
                         r'(?:ここは|後から|あとは)?(?:私|自分|こちら)が(?:後で)?(?:補足し(?:ます|よう)|補足する|付け加えます)', offer)
                and re.search(r'優先順位|順番|先に進め', own_work)):
            return ('相手がまとめた案に情報を補う自分',
                    f'{self.peer}に、{self.work}の大まかな流れを考えてみてほしいと頼みます。'
                    'その間に自分の仕事を進め、案ができたら付け加えるとよさそうな情報を伝えます。'
                    '手伝いを頼まれたとき、まず相手の案を読んでから意見を添える自分をどう感じますか？',
                    f'{self.work}にどんな情報を補えるかは、案を読むまで分かりません。',
                    '案を読んで付け加える点を選ぶこと', '案に加えられる情報')
        if (re.fullmatch(r'(?:今日は|まず)?(?:私|自分)の(?:仕事|作業|業務)が(?:終わって|済んで)から[、 ]*'
                         r'一緒に(?:箇条書き|項目の書き出し)だけ(?:を)?(?:(?:進め|し)ます|進めよう|しよう)', offer)
                and re.search(r'先に(?:完了させ|終え|済ませ|仕上げ)', own_work)):
            return ('自分の仕事を終えてから手伝う自分',
                    f'自分の仕事が終わった後で、{self.work}に入れる項目を一緒に書き出そうと{self.peer}に提案します。'
                    '手伝うのは箇条書きにするところまでです。'
                    '人に頼られたときも、自分の仕事に使う時間を先に確保する自分でいたいですか？',
                    '自分の仕事を終えた後に、二人で作業する時間が取れるかは分かりません。',
                    '自分の仕事が終わる時刻を見積もること', '仕事の後に二人で使える時間')
        if (re.fullmatch(rf'(?:{self.work}の)?(?:構成案|構成|大枠)だけ(?:を)?一緒に(?:考え|決め)[、 ]*'
                         r'(?:残り|あと|続き)は(?:各自|それぞれ|別々)で進め(?:ます|よう|る)', offer)
                and re.search(r'時間を(?:確保|残|取)', own_work)):
            return ('最初に構成を一緒に考える自分',
                    f'{self.peer}に、{self.work}で伝えたいことをどんな順番で並べるか、最初に一緒に考えようと提案します。'
                    f'その後の作成は{self.peer}に任せ、自分の仕事に戻ります。'
                    '誰かを手伝うとき、進め方が見えたところで相手に任せる自分をどう思いますか？',
                    '作り始める前に二人で相談できるかは分かりません。',
                    '最初に相談する時間を合わせること', '作り始める前に相談できる時間')
        return None


def shared_work(limit, intent=None):
    material = _LIMIT.fullmatch(limit.rstrip('。'))
    if not material:
        return None
    if intent is not None:
        goal = _GOAL.fullmatch(intent)
        if not goal or goal.groups() != material.groups():
            return None
    return SharedWork(*material.groups())


_HOUSEMATE = r'(?:家族|同居人|夫|妻|パートナー|子ども|子供|兄|姉|妹|弟|父|母|ルームメイト)'
_CHORE = r'(?:家事|掃除|洗濯|片付け|食器洗い|料理|夕食作り|食事の準備)'
_PERIOD = r'(?:(?:今週末|週末|平日|休日|土日|[月火水木金土日]曜日)の)?'
_SHARE_GOAL = re.compile(
    rf'({_HOUSEMATE})と(?:一緒に)?({_PERIOD})({_CHORE})を(?:分担し|分け合い|手分けし)たい(?:です)?。?')
_THEIR_PART = re.compile(
    rf'({_HOUSEMATE})の(?:担当|役割|分担)(?:を|は)(?:私|自分|こちら)(?:だけで|一人で|ひとりで)'
    r'(?:決めない|決めません|決めたくない)(?:です)?。?')
_MY_PART = re.compile(
    rf'(?:(?:私|自分)(?:が|は))?(?:(?:一人で|ひとりで)?(?:全部|すべて|全て)の({_CHORE})を|'
    rf'({_CHORE})(?:を|は)(?:一人で|ひとりで)(?:全部|すべて|全て)?)'
    r'(?:(?:引き受け|抱え込ま|やら|し)(?:ない|ないようにしたい)|'
    r'(?:引き受け|抱え込み|やり|し)(?:たくない|ません|たくありません))(?:です)?。?')


_CHORE_CAP = re.compile(
    rf'(?P<prefix>(?:私|自分)が(?P<task>{_CHORE})に使える時間は)'
    r'(?P<minutes>[1-9][0-9]{0,2})分'
    r'(?:(?:まで|以内)(?:です)?|'
    r'(?:(?:まで|以内)(?:です)?。訂正(?:します)?[、:] *|(?:まで|以内)?(?:では|じゃ)なく(?:て)?[、, ]*)'
    r'(?P=prefix)?(?P<new>[1-9][0-9]{0,2})分(?P<new_bound>まで|以内)(?:です)?)。?')
_SPAN = re.compile(
    r'(?<![0-9時:])([1-9][0-9]{0,2})(?:分間?|(時間)(?:半|([0-9]{1,2})分)?)(?![0-9]|間|半|後|前|の休憩)')


def current_chore_condition(field, actions):
    """Only present a revised limit when every displayed option uses it."""
    cap = _CHORE_CAP.fullmatch(_duration_text(field))
    if not cap or not cap['new'] or not actions:
        return field
    if not all(cap['task'] in action and re.search(r'(?<![0-9])' + cap['new'] + '分以内', action)
               for action in actions):
        return field
    return cap['prefix'] + cap['new'] + '分' + cap['new_bound'] + '。'


def household_scope(limits, intent):
    """Extra conditions must never disable the original two commitments."""
    goal = _SHARE_GOAL.fullmatch(intent or '')
    if not goal:
        return None
    peer, when, task = goal.groups()
    if (any((m := _THEIR_PART.fullmatch(s)) and m[1] == peer for s in limits)
            and any((m := _MY_PART.fullmatch(s)) and (m[1] or m[2]) == task for s in limits)):
        return HouseholdShare(peer, task, when)


def household_share(limits, intent):
    """Both sides of an arrangement must refer to the same household task.
    A saved direction still binds the two limits, but not the original wish.
    """
    if len(limits) not in (2, 3):
        return None
    other = next((m for s in limits if (m := _THEIR_PART.fullmatch(s))), None)
    own = next((m for s in limits if (m := _MY_PART.fullmatch(s))), None)
    if not other or not own:
        return None
    peer, task = other[1], own[1] or own[2]
    goal = _SHARE_GOAL.fullmatch(intent or '')
    if intent is not None and (not goal or (goal[1], goal[3]) != (peer, task)):
        return None
    minutes = None
    if len(limits) == 3:
        cap = next((m for s in limits if (m := _CHORE_CAP.fullmatch(_duration_text(s)))), None)
        if not cap or cap['task'] != task:
            return None
        minutes = int(cap['new'] or cap['minutes'])
    return HouseholdShare(peer, task, goal[2] if goal else '', minutes)


@dataclass(frozen=True)
class HouseholdShare:
    peer: str
    task: str
    when: str
    minutes: int | None = None

    def carries_over_reason(self, text, reflections):
        # A reason for declining last time is not an obstacle today. Do not
        # reject asking about it or considering a conditional alternative.
        if re.search(r'(?:前回|先週|以前)と同じ(?:ように|く)', text):
            return True
        for row in reflections:
            for task in re.findall(r'(仕事|課題|用事)が(?:終わって|残って)', row['text']):
                if re.search(task + r'が(?:終わっていない|終わっている|残っている)(?:ので|から|ため|。|$)', text):
                    return True
        return False

    def exceeds_time(self, text):
        if self.minutes is None:
            return False
        for clause in re.split('[。！]', _duration_text(text)):
            if re.match(rf'{self.peer}(?:は|が)', clause) and not re.search(r'(?:自分|私)[がは]', clause):
                continue
            for span in _SPAN.finditer(clause):
                duration = int(span[1]) * (60 if span[2] else 1) + int(span[3] or 0)
                if duration + (30 if span[0].endswith('半') else 0) > self.minutes:
                    return True
        return False

    def conflict(self, text):
        """An offered share of the work does not establish anyone's agreement."""
        work = self.when + self.task
        if re.fullmatch(r'[^。！？]+(?:ました|だった|なかった|終えた|伝えた|決めた|引き受けた|片付けた)。?', text):
            return True
        return re.search(
            rf'(?:^|[。、 ]|まず|今回は)(?:私|自分|こちら)?(?:が|は|で)?(?:一人で|ひとりで)?'
            rf'(?:(?:{work}|{self.task})(?:を|は){_ALL}|{_ALL}(?:の?(?:{work}|{self.task})を)?)'
            r'(?:(?:引き受け|やり|し|担当し|済ませ|片付け)ます|引き受ける|やる|する|担当する|済ませる|片付ける)[。！]|'
            rf'(?:{self.peer}の(?:担当|役割|分担)(?:を|は)(?:私|自分|こちら)(?:で|だけで|が|一人で)|'
            rf'(?:私|自分|こちら)(?:が|だけで|一人で){self.peer}の(?:担当|役割|分担)を)'
            r'(?:(?:決め|指定し|割り振り)ます|決める|指定する|割り振る)[。！]|'
            rf'{self.peer}に[^。、]{{1,16}}を(?:割り当て(?:ます|る)|強制します|強制する)[。！]|'
            rf'{self.peer}(?:が|は)[^。、]{{0,16}}(?:(?:引き受け|片付け)(?:ます|る)|'
            r'(?:担当|掃除|同意|納得|協力)(?:します|する))[。！]', text)

    def assumes_effect(self, text):
        return re.search(
            r'(?:前回|先週|以前)[^。]{1,60}(?:印象を与え|習慣を妨げ|負担を強い|原因になっ)|'
            rf'{self.peer}が[^。]{{0,24}}(?:正直に答え|共感してくれ|本音を話し)', text)

    def view(self, text):
        view = self._untimed_view(text)
        if not view or self.minutes is None:
            return view
        title, action, unknown, effort, factor = view
        work = self.when + self.task
        within = f'{self.minutes}分以内'
        if title == '分けられる作業を書き出す自分':
            action = (f'{work}に必要な作業を書き出します。自分が{within}でできそうなものに印をつけ、'
                      f'{self.peer}と分担を相談します。'
                      '全部を一度に終えられないとしたら、何から始めたいですか？')
        elif title == '相手の希望から分担を考える自分':
            action = (f'{work}のうち、どこを担当したいかを{self.peer}に聞きます。'
                      f'自分も{within}でできることを伝え、一緒に分担を考えます。'
                      'お互いの希望が重なったら、どんなふうに話し合いたいですか？')
        elif title == '引き受けられる範囲を先に伝える自分':
            action = (f'{work}で自分が引き受けるのは、{within}でできる範囲だと{self.peer}に伝えます。'
                      '残りをどうするかは、一緒に相談します。'
                      '自分にできる範囲を先に伝えたら、どんな気持ちで取りかかれそうですか？')
        else:
            action = f'{work}に自分が使う時間は{within}にします。' + action
        return title, action, unknown, effort, factor

    def _untimed_view(self, text):
        """Describe a decision the person can make before anyone else agrees."""
        if self.conflict(text) or re.search(r'手伝わせ|押し付け|やめます|禁止|「|」', text):
            return None
        first = text.partition('。')[0]
        peer, work = self.peer, self.when + self.task
        # A proposed questionnaire is not an answer. Choosing hours or
        # working together is still an offer, not a family agreement.
        if (re.search(r'希望|苦手|担当したい|得意|できそう', first)
                and re.search(r'アンケート|質問|希望調査', first)
                and re.search(r'送る|送り|渡す|配る|配り|尋ね|聞く|聞き', first)):
            ask = '担当したい作業と、できれば避けたい作業' if '苦手' in first else 'どの作業を担当したいか'
            return ('話し合う前に希望を聞く自分',
                    f'{work}の分担を決める前に、{peer}に短いアンケートを送ります。{ask}を聞いてみます。'
                    'すぐに答えを求めず、一人ひとりが希望を考える時間をつくる自分をどう感じますか？',
                    '分担を相談する前に、質問を用意する時間が取れるかは分かりません。',
                    '希望を聞くための質問を考えること', '相談するまでに使える時間')
        if (re.search(r'各自|それぞれ|一人ずつ|一人ひとり', first)
                and re.search(r'時間帯?|都合のいいとき|タイミング', first)
                and re.search(r'選び|選ぶ|選んで|選べ|決め|任せ', first)):
            choice = '場所と時間' if '場所' in first else '時間'
            follow = ('終わった作業をどう知らせ合うかも相談します。'
                      if re.search(r'共有|報告|知らせ合', first) else '')
            return (f'{choice}を各自で選ぶ案を出す自分',
                    f'{work}は、一人ひとりが作業する{choice}を選ぶ方法を{peer}に提案します。{follow}'
                    '一緒に取り組むときも、それぞれの都合に合わせて進め方を考える自分でいたいですか？',
                    '時間を分けて進められる作業がどれくらいあるかは分かりません。',
                    '別々の時間に進められる作業を整理すること', '一緒に作業する必要がある範囲')
        if (re.search(r'一緒に|みんなで|皆で|力を合わせ', first)
                and re.search(r'たいと(?:伝え|話し|提案)|しようと(?:誘|提案|声をかけ)', first)):
            meal = re.search(r'朝食|昼食|夕食|晩ご飯|食事', first)
            when = f'{peer}と{meal[0]}をとる機会があれば' if meal else f'{peer}と話せるとき'
            return ('一緒に取り組みたいと伝える自分',
                    f'{when}、{work}を一緒にしたいと伝えます。'
                    'どんな分け方なら無理がないか、そこで相談してみます。'
                    '一人で引き受ける前に、一緒にやりたいと声をかける自分をどう思いますか？',
                    '作業を始める前に、落ち着いて話す時間が取れるかは分かりません。',
                    '分担について話せる機会を見つけること', '作業を始めるまでに話せる時間')
        if re.search(r'作業|やること|すること|場所|箇所|項目', first) and re.search(
                r'一覧|書き出|リスト|並べ|洗い出', first):
            return ('分けられる作業を書き出す自分',
                    f'{work}で必要な作業を書き出し、{peer}と一緒に見ながら、どの作業を担当したいか聞きます。'
                    '誰が何をするか決める前に、作業の全体を一緒に確かめる自分をどう思いますか？',
                    '作業を一緒に見直す時間が取れるかは分かりません。',
                    '必要な作業を書き出すこと', '一緒に相談できる時間')
        if (re.search(r'希望|どこ|どれ|何を|できそう|担当したい', first)
                and re.search(r'聞き|聞い|尋ね|確認し|確かめ', first)):
            return ('相手の希望から分担を考える自分',
                    f'{work}のうち、どの作業なら引き受けられそうかを{peer}に聞きます。'
                    '自分ができることも伝えて、分担を相談します。'
                    'まず相手の希望を聞いてから、役割を考える自分でいたいですか？',
                    'それぞれの予定に合わせて作業を分けられるかは分かりません。',
                    'お互いに使える時間を確かめること', 'それぞれが作業できる時間帯')
        if (re.search(r'自分|私', first) and re.search(r'できる範囲|できること|できそうな|引き受けられる', first)
                and re.search(r'伝え|話し|提案し', first)):
            return ('引き受けられる範囲を先に伝える自分',
                    f'{work}に使える時間を確かめ、どこまでならできそうかを{peer}に伝えます。'
                    '残りを誰がするかは、一緒に相談します。'
                    '全部を抱え込まずに、できる範囲を言葉にする自分をどう感じますか？',
                    '引き受けたい作業にどれくらい時間がかかるかは分かりません。',
                    '自分が使える時間と作業量を見比べること', '担当したい作業の所要時間')
