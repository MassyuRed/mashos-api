"""Keep preparations, first performances and repeated decisions distinct."""
from dataclasses import dataclass
import re


# Only the explicit first reading belongs in this branch. A first visit
# as a listener and the first time performing are different experiences.
_FIRST_READING = re.compile(
    r'(?:(?:私|僕|わたし)は、?)?初めて(?:地域の|地元の|学校の|近所の)?朗読会で'
    r'(?:自分の|自作の)(?:作品|短編|物語|詩|小説)を(?:読み|読んでみ|朗読し|朗読してみ)たい(?:です)?')
_CHOSEN_WORK = re.compile(
    r'(?:(?:私|僕|わたし)は、?)?(?:自作|自分)の(?:作品|短編|物語|詩|小説)を'
    r'(?:読む|朗読する)(?:ことにし|ことに決め|と決め)(?:た|ました)')
_VISITED_SITE = re.compile(
    r'(?:(?:私|僕|わたし)は、?)?(?:朗読会の)?会場(?:の下見に(?:も)?行(?:った|きました)|を下見し(?:た|ました))')
_PRIOR_READING = re.compile(
    r'(?:前回|以前|昨年|去年)の(?:地域の|地元の|学校の)?朗読会で(?:自分が|私が)?'
    r'(?:好評だった|評判の良かった|評価された|読んだ|朗読した|使った|発表した)')
_REPEAT_VISIT = re.compile(
    r'(?:^|。)(?:まず[、 ]?)?(?:朗読会の)?会場(?:の下見に行(?:く|きます)|を下見(?:する|します))(?=。|$|自分)')
_SWITCH_WORK = re.compile(
    r'(?:(?:朗読する|読む)?(?:作品|短編|原稿)を(?:選び直す|選び直します|変更する|変更します)|'
    r'(?:別の人|ほかの人|他人|他の人)の(?:作品|短編|原稿)を(?:読む|読みます|朗読する|朗読します))'
    r'(?=。|、|$|自分|ことにし)')


@dataclass(frozen=True)
class FirstReading:
    chosen: bool
    visited: bool

    def conflicts(self, text):
        return bool(_PRIOR_READING.search(text) or (self.visited and _REPEAT_VISIT.search(text))
                    or (self.chosen and _SWITCH_WORK.search(text)))


def first_reading(intent):
    sentences = [s.strip() for s in re.split(r'[。\n]', intent) if s.strip()]
    if not sentences or not _FIRST_READING.fullmatch(sentences[-1]):
        return None
    # Both facts can precede the wish. Do not bridge a correction or
    # attribute an intervening third party's action to the writer.
    prior = sentences[:-1]
    if any(re.search(r'変更|取り消|なかった|やめ|未定|ません|撤回', s) for s in prior):
        prior = []
    return FirstReading(any(_CHOSEN_WORK.fullmatch(s) for s in prior),
                        any(_VISITED_SITE.fullmatch(s) for s in prior))


# The model can repeat the conditions inside an action. Only simplify
# that clause when it is bound to the two written privacy restrictions.
_PRIVATE = (r'(?:本名|実名)を出さず、(?:朗読の)?(?:音声|動画|音声や動画)(?:も|は|を)'
            r'(?:ネットに)?公開しない')
_ACOUSTICS = re.compile(
    r'会場の下見で(?:読み上げる|朗読する|読む)(?:位置|場所)と(?:音|声)の響きを(?:メモし|記録し)ます。'
    rf'(?:{_PRIVATE}(?:ルール|条件)を(?:事前に)?確認します。)?')
_PASSAGE = re.compile(
    r'(?:作品|短編|物語|詩|小説)の(?:核心となる|大切な|大事な|伝えたい)一文を(?:何度も|繰り返し)読み'
    rf'(?:ます。|、{_PRIVATE}ことを(?:心に誓い|確認し)ます。)')
_PARTICIPATE = re.compile(
    rf'{_PRIVATE}(?:という)?条件を(?:明確にし|確認し)、朗読会への参加を(?:決定し|決め)ます。')


def _private_reading_step(text, visited):
    if visited and _ACOUSTICS.fullmatch(text):
        return ('会場を思い浮かべて準備する自分',
                '下見した会場を思い浮かべ、どこに立って読むか、声がどう響きそうかをメモします。'
                '初めてのことに取り組むとき、当日の様子を想像して準備する自分をどう感じますか？',
                '当日どの位置で読めるかは分かりません。',
                '読む位置と声の響きを考える時間', '当日に立てる場所')
    if _PASSAGE.fullmatch(text):
        return ('伝えたい一文を読み込む自分',
                '作品の中で特に伝えたい一文を、間の取り方を変えながら何度か声に出して読みます。'
                'これからも、伝えたいことに合う表現を試しながら選ぶ自分でいたいですか？',
                'どの読み方がしっくりくるかは、試してみるまで分かりません。',
                '同じ一文を何度か読み比べる時間', '伝えたいことに合う間の取り方')
    if _PARTICIPATE.fullmatch(text):
        return ('参加の条件を確かめる自分',
                '本名を出さず、朗読の音声や動画がネットに公開されない形で参加できるかを主催者に尋ねます。'
                '返事を聞いてから参加するかどうかを決めます。'
                '新しいことを始める前に、守りたいことを相手に伝える自分をどう思いますか？',
                '希望する条件で参加できるかは、主催者に確認するまで分かりません。',
                '主催者に希望を伝えて返事を待つこと', '朗読会での名前や記録の扱い')


# Match only the proposed preparation. The person's earlier decision and
# venue visit are not material for a new step and cannot supply its wording.
def reading_step(text, limits, *, visited):
    # A set of saved choices retains its conditions, even though the
    # original intention is no longer part of the selected direction.
    if (any(re.fullmatch(r'(?:本名|実名)は出さない。?', item) for item in limits)
            and any(re.fullmatch(r'(?:朗読の)?(?:音声や動画|動画や音声)をネットに公開しない。?', item)
                    for item in limits)):
        if view := _private_reading_step(text, visited):
            return view
    if re.fullmatch(r'(?:自宅|家)で(?:自分の)?声の響きを(?:確かめる|確かめます|確認する|確認します)。', text):
        return ('声の響きを確かめる自分',
                '家で作品を読み上げ、自分の声の響きを確かめます。'
                '人前で何かをするとき、まず一人で試してみる自分をどう感じますか？',
                '会場で声がどう響くかは分かりません。', '声に出して読んでみる時間', '会場での声の響き')
    peer = re.fullmatch(r'(?:朗読会の前に|人前で読む前に)?(友人|友達|友だち|家族)に(?:一度)?(?:聞いて|聴いて)もら(?:う|います)。', text)
    if peer:
        return (f'{peer[1]}に聞いてもらう自分',
                f'朗読会の前に、{peer[1]}に朗読を聞いてもらえるか尋ねます。'
                '新しいことに挑むとき、誰かに聞いてもらう機会をつくる自分でいたいですか？',
                f'{peer[1]}に聞いてもらえる時間があるかは分かりません。',
                f'{peer[1]}と時間を合わせること', f'{peer[1]}の都合')
    name = re.fullmatch(r'(ペンネーム|別名|仮名)で(?:朗読会への)?参加を申し込(?:む|みます)。', text)
    if name:
        return (f'{name[1]}での参加を確かめる自分',
                f'朗読会に{name[1]}で参加できるかを確かめてから、申し込むかどうかを決めます。'
                'どこまで自分のことを伝えるかを決めてから動く自分を、どう思いますか？',
                f'{name[1]}で参加できるかは分かりません。',
                '申し込みの条件を調べること', '参加するときに使える名前')
