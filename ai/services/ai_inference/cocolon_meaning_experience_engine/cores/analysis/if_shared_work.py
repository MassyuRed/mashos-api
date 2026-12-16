"""Help with a named task while retaining responsibility for one's own work."""
from __future__ import annotations

from dataclasses import dataclass
import re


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
