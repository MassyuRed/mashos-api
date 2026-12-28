"""Respond to changed arrangements without inferring their cause or effect.

Keep the two endpoints as written. A day of the week cannot tell us
whether an event was brought forward or postponed. A change of venue
does not tell us who can attend or whether they have made the trip.
"""
from __future__ import annotations

import re
from typing import NamedTuple

from .observation_setting import _single_setting

_CHANGE = re.compile(
    r'(?P<topic>[一-龥々ぁ-んァ-ヶー０-９0-9]{2,30})(?:は|が)'
    r'(?P<old>[^、。\s]{1,18})から(?P<new>[^、。\s]{1,18})に'
    r'(?:変わった|変わりました|変更になった|変更になりました|変更された|変更されました)')
_EVENT = re.compile(
    r'(?:会|日|時間|時刻|予定|日程|期限|締め切り|締切|当番|場所|会場|方法|形式|教室|講座|面談|面接|'
    r'研修|授業|練習|打ち合わせ|打合せ|集まり|会議|予約|試験|発表|リハーサル|レッスン|試合|式|旅行|遠足|観戦|通院)$')
_ENDPOINTS = tuple(map(re.compile, (
    (r'(?:(?:(?:今週|来週|再来週)の?)?[月火水木金土日]曜(?:日)?|今日|明日|明後日|今週|来週|再来週|今月|来月|今週末|来週末|平日|週末|祝日|'
    r'(?:(?:[0-9０-９]{1,2})月)?[0-9０-９]{1,2}日)'),
    r'(?:午前|午後|朝|昼|夕方|夜|(?:午前|午後)?[一二三四五六七八九十〇0-9０-９]{1,3}時(?:半|[0-9０-９]{1,2}分)?)',
    r'(?:対面|オンライン|電話|ビデオ通話|会場参加|現地開催|オンライン開催|対面開催|会場での開催)',
    r'[一-龥々ァ-ヶーA-ZＡ-Ｚ0-9０-９]{1,14}(?:会館|館|口|駅|室|ホール|公園|広場|会場|センター|ビル|校|体育館|店)',
)))
_FEELING = re.compile(
    r'(?P<amount>少し|ちょっと|とても|すごく)?'
    r'(?P<word>(?P<relief>ほっと|安心)(?:した|しました)|(?P<joy>うれし|嬉し)(?:い|かった)|'
    r'(?P<loss>悲し|寂し|さびし|さみし)(?:い|かった)|(?P<concern>不安|心配)(?:だった|でした)?)(?:です)?')
_MOODS = {'relief': '平穏', 'joy': '喜び', 'loss': '悲しみ', 'concern': '不安'}


class Change(NamedTuple):
    topic: str
    old: str
    new: str
    sense: str
    word: str
    amount: str

    def supports(self, mood, degree):
        return mood == _MOODS[self.sense] and (not self.amount or self.amount == degree)

    def question(self):
        # No causal link between the memo and the action before the first answer.
        if self.sense == 'relief':
            return f'どんなことに{self.word[:-2]}しましたか？'
        if self.sense == 'concern':
            return '今、どんなことが気がかりですか？' if self.word in ('心配', '不安') else 'そのとき、何が気がかりでしたか？'
        if self.sense == 'joy':
            return 'どんなことがいちばんうれしかったですか？' if self.word.endswith('た') else 'どんなことがいちばんうれしいですか？'
        return f'どんなことが、いちばん{self.word}ですか？'


def parse(memo, action):
    if len(action) > 90 or not (m := _FEELING.fullmatch(memo)) or not (a := _CHANGE.fullmatch(action)):
        return
    if (not _EVENT.search(a['topic']) or a['old'] == a['new']
            or re.match(r'(母|父|姉|兄|弟|妹|娘|息子|夫|妻|友達|友人|同僚|相手|先輩|後輩)の', a['topic'])
            or re.search('は|が|を|から|では|だと|らしい|聞いた|初めて|すでに|なら|そうな|前は|本当|予定の', a['topic'])
            or not any(p.fullmatch(a['old']) and p.fullmatch(a['new']) for p in _ENDPOINTS)):
        return
    sense = next(name for name in _MOODS if m[name])
    word = m['word'].replace('嬉し', 'うれし').replace('しました', 'した').replace('でした', 'だった')
    amount = (m['amount'] or '').replace('ちょっと', '少し').replace('すごく', 'とても')
    return Change(a['topic'], a['old'], a['new'], sense, word, amount)


# The reason for the feeling and the practical question it leaves open
# are different slots. A named conflict is not the same as a missed event.
_CONCERN = re.compile(r'(?P<subject>.+?か)(?:どうか)?(?:が)?(?:心配|不安)(?:です)?')
_PERSON = re.compile(r'(?:娘|息子|姉|兄|妹|弟|父|母|祖父|祖母|夫|妻|先生|友達|友人|同僚|後輩|先輩|さん|私|僕|自分|'
                     r'家族|友だち|上司|彼|彼女|相手|あの人|君|くん|ちゃん|部長|社長)(?:が|は)')
_ADDRESS = {'娘': '娘さん', '息子': '息子さん', '母': 'お母さん', '父': 'お父さん', '妹': '妹さん',
            '弟': '弟さん', '兄': 'お兄さん', '姉': 'お姉さん', '友達': 'お友達', '友人': 'ご友人'}
_STOP = re.compile(r'じゃな|ではな|ではあり|なくて|と思|かも|らしい|けど|だけど|けれど|という|ていない|と話して|'
                   r'なくな|って聞|って言|訂正|言いたく|答えたく|ようだ|そうで|実際は|[「」]')
_STATED = re.compile(r'[一-龥々ァ-ヶーぁ-ん０-９0-9]{1,42}(?:た|だ|い|る|す|く|ぐ|ぶ|む|う)$')
_ROLE = (
    ('time', re.compile(r'.+(?:の時間を使える|の時間が取れる|に余裕ができた|時間ができた|の時間が増えた)$')),
    ('anticipation', re.compile(r'.+(?:を楽しみにしていた|を楽しみにしてた|を期待していた)$')),
    ('overlap', re.compile(r'.+(?:と重なった|と重なってしまった|に重なった|とかぶった)$')),
    ('clear', re.compile(r'.+(?:と重ならずに済んだ|と重ならずにすんだ|とかぶらずに済んだ)$')),
    ('able', re.compile(r'.*(?:行ける|会える|話せる|参加できる|出られる|間に合う|聞ける|見られる|通える)$')),
)
_BACKGROUND = re.compile(r'.+(?:たかった|楽しみにしていた|残っている|続いている|必要だ|場所だ|建物だ|会場だ|街だ|駅だ|日だ|予定だ|時間だ|話せる|会える|できる|行ける|聞ける|間に合う)$')
_NOUN = re.compile(r'[一-龥々ァ-ヶーぁ-ん０-９0-9]{2,32}(?:[一-龥々ァ-ヶー]|直し|見直し|手入れ|話し合い|やりとり|楽しみ|片付け|買い物|読み返し)$')
# A stated wish can be retained even if it has no natural potential
# form here. Never treat an unfamiliar verb as proof of completion.
_INTENT = re.compile(
    r'(?:終わらせ|伝え|確かめ|考え|見|会い|行き|聞き|書き|話し|読み|作り|歩き|し|決め|届け|続け|取り|み'
    r'|弾き|踊り|歌い|演じ|描き|走り|泳ぎ|学び|教え|習い|試し|遊び|楽しみ|見届け|覚え|過ごし|休み'
    r'|訪ね|巡り|食べ|飲み|撮り|集め|磨き|焼き|縫い|仕上げ|聴き|帰り|着き)たい$')


class Answers(NamedTuple):
    kind: str
    reason: str
    detail: str
    goal: str


def _address(text):
    return re.sub(r'^(娘|息子|母|父|妹|弟|兄|姉|友達|友人)(?=の|と|に|も|から)', lambda m: _ADDRESS[m[1]], text)


def _reason(text):
    # 「場所だからです」 retains its copula, 「済んだから」 its past tense.
    return _address(text.removesuffix('です').removesuffix('から').removesuffix('こと'))


def _answers(change, rows):
    if not rows or len(rows) > 3:
        return
    words = [r[0] for r in rows]
    if any(_PERSON.search(w) or _STOP.search(w) for w in words):
        return
    if (m := _CONCERN.fullmatch(words[0])) and change.sense == 'concern':
        reason, kind = m['subject'], 'concern'
    else:
        reason = _reason(words[0])
        kind = next((k for k, p in _ROLE if p.fullmatch(reason)), None)
        if not kind or change.sense == 'concern':
            # A fully expressed reason outside the practical distinctions
            # below can stand on its own. Do not invent a question about it.
            if len(words) == 1 and words[0].endswith('からです') and _STATED.fullmatch(reason):
                return Answers('given', reason, '', '')
            return
    detail = goal = ''
    if len(words) > 1:
        if kind in ('time', 'anticipation'):
            detail = _address(words[1].removesuffix('です').removesuffix('のこと'))
            if not _NOUN.fullmatch(detail):
                return
        else:
            detail = _reason(words[1])
            if not _BACKGROUND.fullmatch(detail):
                return
    if len(words) == 3:
        goal = _address(words[2].removesuffix('です'))
        if not _INTENT.search(goal):
            return
    return Answers(kind, reason, detail, goal)


def prompt(scene, rows):
    change = parse(scene.feeling, scene.subject)
    if not change or not (answers := _answers(change, rows)):
        return
    kind, reason, detail, _ = answers
    if kind == 'given':
        return
    if not detail:
        if kind == 'concern':
            return 'reason', f'{reason}どうかが気になるのは、どうしてですか？'
        if kind == 'time':
            if reason.endswith('に余裕ができた'):
                topic = reason.removesuffix('に余裕ができた')
                return 'detail', f'{topic}で、時間に余裕があると特に助かるのはどんなところですか？'
            return 'detail', 'その時間を、どんなことに使いたいですか？'
        if kind == 'anticipation':
            return 'detail', '特に楽しみにしていたのは、どんな時間ですか？'
        if kind == 'overlap':
            return 'wish', '二つの予定について、もともとはどうしたいと思っていましたか？'
        if kind == 'clear':
            return 'meaning', f'{change.topic}について、もともとどんな思いがありましたか？'
        if change.sense == 'relief':
            return 'meaning', f'{reason}ことで、今回{change.word}のはどうしてですか？'
        return 'meaning', f'{reason}のが{change.word}のは、どうしてですか？'
    if kind == 'time':
        if detail.endswith('移動'):
            return 'next', f'{detail}では、どんなことができたらいいですか？'
        return 'next', f'{detail}では、特にどんなことをしたいですか？'
    if kind == 'concern':
        return 'next', '今のうちに、しておきたいことはありますか？'
    if kind == 'overlap':
        return 'next', '予定が重なった今、どうしたいですか？'
    if kind == 'clear':
        return 'next', f'{change.topic}では、どんなふうに過ごしたいですか？'
    if kind == 'anticipation':
        return 'next', 'また機会があれば、どんなことをしたいですか？'
    return 'next', 'その機会に、どんなことをしたいですか？'


def _spoken(draft, *possibilities):
    """Keep a model's natural phrasing at the clause where it is grounded.

    A free choice of ending or a different join in one sentence must not
    give an invented date, participant or reason in another one a pass.
    """
    if draft:
        for line in draft.split('。'):
            sentence = re.sub(r'Emlis +(?=[にも])', 'Emlis', line.strip()) + '。'
            plain = sentence.replace('、', '').replace('嬉し', 'うれし').replace('のですね。', 'んですね。')
            for candidate in possibilities:
                if plain == candidate.replace('、', '').replace('のですね。', 'んですね。'):
                    return sentence
    return possibilities[0]


def _event(change, current, draft):
    category = _single_setting(current)
    topic = change.topic
    if not topic.startswith(('お仕事', '仕事', '趣味', '勉強', '学校', '学習')):
        if category == '仕事':
            topic = ('お仕事で、' if 'の' in topic else 'お仕事の') + topic
        elif category == '趣味':
            topic = '趣味の活動で、' + topic
        elif category == '学習' and not topic.startswith(('授業', '試験', 'レポート', '課題')):
            topic = '勉強のことで、' + topic
    changed = f'{change.old}から{change.new}'
    short = topic.replace('趣味の活動で、', '趣味の', 1)
    return _spoken(draft, f'{topic}が{changed}に変わったんですね。',
                   f'{topic}は{changed}に変わったんですね。',
                   f'{topic}が{changed}に変更になったんですね。',
                   f'{topic}が{changed}へと変わったんですね。',
                   f'{short}が{changed}になったんですね。')


def _feeling(change, degree):
    if change.sense == 'concern' and change.word in ('不安', '心配'):
        return degree + change.word + 'なんですね。'
    if change.sense == 'relief':
        return degree + change.word[:-2] + 'されたんですね。'
    return degree + change.word + 'んですね。'


def _reason_and_feeling(change, answers, degree, draft):
    kind, reason, detail, _ = answers
    feeling = _feeling(change, degree)
    if kind == 'given':
        because = (reason[:-1] + 'なので、') if reason.endswith('だ') else reason + 'ので、'
        return _spoken(draft, reason + 'から、' + feeling, because + feeling)
    if kind == 'concern':
        context = ''
        if detail:
            context = (detail[:-1] + 'なので、') if detail.endswith('だ') else detail + 'ので、'
        return _spoken(draft, f'{context}{reason}、{feeling}', f'{context}{reason}どうか、{feeling}')
    if kind == 'time':
        if reason.endswith('る'):
            if detail and reason.endswith('を使える'):
                reason = reason.removesuffix('使える') + detail + 'に使える'
            suffix = 'ので、' if change.sense == 'relief' else 'のが、'
            return _spoken(draft, reason + suffix + feeling, reason + 'から、' + feeling)
        lead = reason[:-1] + 'て、'
        return _spoken(draft, lead + feeling, lead + degree + change.word + 'んですね。',
                       lead + degree + change.word + 'ですね。')
    if kind == 'anticipation':
        if detail:
            if reason.endswith(('のを楽しみにしていた', 'のを楽しみにしてた')):
                awaited = reason.partition('のを楽しみ')[0]
                return f'{awaited}のを楽しみにしていたんですね。特に{detail}を心待ちにしていた分、{feeling}'
            return f'{reason}だけに、{feeling}特に楽しみだったのは、{detail}だったんですね。'
        return f'{reason}だけに、{feeling}'
    if kind in ('overlap', 'clear'):
        # Do not infer a cancellation or say they went. The other
        # commitment and the wish, if any, came from separate replies.
        lead = ''
        if detail:
            lead = _detail(detail)
            if kind == 'overlap' and detail.endswith('たかった'):
                lead = detail + 'のに、'
            if kind == 'clear' and detail.endswith('たかった'):
                lead = detail + 'だけに、'
        return lead + reason[:-1] + ('で、' if reason.endswith('だ') else 'て、') + feeling
    if kind == 'able':
        lead = _detail(detail) if detail else ''
        if answers.goal and detail.endswith(('話せる', '会える')):
            lead = ''
        if change.sense == 'relief':
            return lead + _spoken(draft, reason + 'ので、' + feeling, reason + 'ことに、' + feeling,
                                  reason + 'ので、' + degree + change.word + 'んですね。')
        return lead + _spoken(draft, reason + 'のが、' + feeling, reason + 'ことが、' + feeling,
                              reason + 'から、' + feeling, reason + 'のが、' + degree + change.word + 'ですね。')


def _detail(detail):
    return detail[:-1] + 'なんですね。' if detail.endswith('だ') else detail + 'んですね。'


# Encourage only an activity the person actually wished for. Do not turn
# arbitrary verbs or a negative wish into an endorsement.
_POTENTIAL = {
    '弾き': '弾け', '踊り': '踊れ', '歌い': '歌え', '聴き': '聴け', '描き': '描け',
    '聞き': '聞け', '話し': '話せ', '歩き': '歩け', '読み': '読め', '書き': '書け', '行き': '行け',
    '確かめ': '確かめられ', '終わらせ': '終えられ', '会い': '会え', '見': '見られ',
    '確認し': '確認でき', '相談し': '相談でき', '参加し': '参加でき', '見直し': '見直せ',
}
_POSSIBLE = re.compile('(' + '|'.join(_POTENTIAL) + ')たい$')


def _wish(change, answers, draft):
    kind, reason, detail, goal = answers
    if not goal:
        if kind == 'time' and detail and reason.endswith('に余裕ができた'):
            return f'特に{detail}のときに助かるんですね。'
        if kind == 'time' and detail and not reason.endswith('を使える'):
            return f'その時間を{detail}に使いたいんですね。'
        if kind == 'clear' and not detail and change.sense == 'relief':
            return 'Emlisも安心しました。'
        return ''
    if (not (verb := _POSSIBLE.search(goal)) or re.search('ない|なく|せず|だけ|こっそり|無断|勝手|たい.+たい', goal)):
        if kind == 'able' and detail.endswith(('話せる', '会える')):
            return f'{detail}その機会に、{goal}んですね。'
        if kind == 'clear':
            return f'{goal}という思いもあるんですね。'
        return (f'{detail}では、' if kind == 'time' else '') + goal + 'んですね。'
    wish = goal[:verb.start()] + _POTENTIAL[verb[1]]
    if kind == 'time':
        if detail.endswith('移動'):
            return f'{detail}では、{wish}ますように。'
        if reason.endswith('を使える'):
            return f'その時間に、{wish}るといいですね。'
        wish_line = f'{detail}のときに、{wish}ますように。'
        if reason.endswith('に余裕ができた'):
            return _spoken(draft, wish_line, 'その余裕で、' + wish_line)
        return wish_line
    if kind == 'clear':
        if goal.startswith('当日は'):
            return '当日は、' + wish.removeprefix('当日は') + 'ますように。'
        return wish + 'ますように。'
    if kind == 'concern':
        return wish + 'るといいですね。'
    if kind == 'able':
        if detail.endswith(('話せる', '会える')):
            return f'{detail}その機会に、{wish}るといいですね。'
        if '一緒に' in reason and '二人で' in detail and '二人' not in goal:
            when = '帰りに' if wish.startswith('帰りに') else ''
            return f'{when}お二人で{wish.removeprefix(when)}ますように。'
    if kind == 'anticipation' and goal.startswith(('次は', '今度は')):
        return wish + 'るといいですね。'
    return wish + 'ますように。'


def reading(scene, current, degree, rows, draft):
    change = parse(scene.feeling, scene.subject)
    opening = _event(change, current, draft)
    if not rows:
        if change.sense == 'relief':
            response = '安心しました' if change.word.startswith('ほっと') else 'ほっとしました'
            return opening + _spoken(draft, f'{degree}{change.word[:-2]}されたと聞いて、Emlisも{response}。',
                                     f'{degree}{change.word}と聞いて、Emlisも{response}。')
        if change.sense == 'joy' and degree != '少し':
            if degree:
                return opening + f'どれほど{change.word}か、Emlisにも伝わってきました。'
            return opening + _spoken(draft, 'うれしいお気持ちが、Emlisにも伝わってきました。',
                                     'うれしいお気持ち、Emlisにも伝わってきました。',
                                     'うれしいお気持ち、伝わってきました。')
        if change.sense == 'loss':
            return opening + degree + change.word + 'ですね。'
        if change.word.endswith('た'):
            return opening + _feeling(change, degree)
        return opening + _spoken(draft, '今は' + _feeling(change, degree), _feeling(change, degree))
    if answers := _answers(change, rows):
        return opening + _reason_and_feeling(change, answers, degree, draft) + _wish(change, answers, draft)
