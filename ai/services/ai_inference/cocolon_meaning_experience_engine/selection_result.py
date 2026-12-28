"""What being chosen meant to the writer, without assuming a win, a loss or a motive."""
from __future__ import annotations

import re
from typing import NamedTuple

from .observation_setting import _single_setting

_AUTHOR = {'私': 'ご自身', 'わたし': 'ご自身', '自分': 'ご自身', '僕': 'ご自身',
           '同僚': '同僚の方', '友達': 'お友達', '友人': 'ご友人', '先輩': '先輩', '後輩': '後輩',
           '妹': '妹さん', '姉': 'お姉さん', '兄': 'お兄さん', '弟': '弟さん'}
_OUTCOME = re.compile(
    rf'(?P<owner>{"|".join(_AUTHOR)})(?P<work>の(?:案|企画案|作品|提案)|が撮った写真|が描いた絵|が書いた文章)'
    r'(?:が|は)(?P<result>選ばれたら(?:うれし|嬉し)い(?:です)?|選ばれ(?:た|ました|なかった(?:です)?|ませんでした))')
_READ = re.compile(r'(?P<item>選考結果|審査結果|結果|選考の結果|審査の結果|展示作品の発表|結果発表|採用案の発表)を見(?:た|ました)')
_SUBMIT = re.compile(r'(?P<item>企画案|案|提案|作品|写真|絵|文章)を(?P<verb>出した|出しました|提出した|提出しました|応募した|応募しました)')
_CONTEXT = {'仕事': 'お仕事で、', '趣味': '趣味の活動で、', '学習': '勉強のことで、'}


class Result(NamedTuple):
    owner: str
    work: str
    state: str
    event: str

    @property
    def mine(self):
        return self.owner == 'ご自身'

    @property
    def subject(self):
        return self.owner + self.work

    def question(self, mood=None):
        if self.state == 'hope':
            return f'{self.subject}が選ばれたらうれしいと思うのは、どうしてですか？'
        if self.state == 'missed':
            return f'{self.subject}が選ばれなかったとき、どんなことが心に残りましたか？'
        if mood == '不安':
            return f'{self.subject}が選ばれた今、何がいちばん気がかりですか？'
        if mood == '悲しみ':
            return f'{self.subject}が選ばれたと知ったとき、どんな思いが悲しさにつながりましたか？'
        if mood == '喜び':
            return f'{self.subject}が選ばれて、どんなことが特にうれしかったですか？'
        return f'{self.subject}が選ばれたと知って、まずどんなことを思いましたか？'

    def supports(self, mood):
        if self.state == 'hope':
            return mood == '喜び'
        if self.state == 'missed':
            return mood == '悲しみ'
        return mood in ('喜び', '不安', '悲しみ')


def replay(scene, issued):
    event = parse(scene.feeling, scene.subject)
    if event and any(event.supports(mood) and event.question(mood) == issued for mood in ('喜び', '悲しみ', '不安')):
        return scene._replace(prompt=issued)


def parse(memo, action):
    entry = _OUTCOME.fullmatch(memo)
    if not entry:
        return
    owner = _AUTHOR[entry['owner']]
    work = entry['work']
    # Submitting an idea is not a decision about it. Conversely, seeing
    # a colleague's name in a list tells us nothing about one's own entry.
    if 'たら' in entry['result']:
        submitted = _SUBMIT.fullmatch(action)
        if not submitted or owner != 'ご自身':
            return
        item = submitted['item']
        if not (work.endswith(item) or item == '企画案' and work == 'の案'):
            return
        verb = submitted['verb'].replace('しました', 'した')
        return Result(owner, work, 'hope', item + 'を' + verb)
    record = _READ.fullmatch(action)
    if (not record or record['item'] == '展示作品の発表' and work in ('の案', 'の企画案', 'の提案')
            or record['item'] == '採用案の発表' and work not in ('の案', 'の企画案', 'の提案')):
        return
    missed = entry['result'].startswith(('選ばれな', '選ばれません'))
    return Result(owner, work, 'missed' if missed else 'chosen', record['item'])


# Each answer determines which, if any, new point remains open. An act
# and an unfulfilled wish about that act must never occupy the same slot.
_REASON = re.compile(
    r'(?:(?P<effort>(?:何度も|何回も|時間をかけて|ずっと)?(?:練り直した|作り直した|書き直した|考え直した|描き直した|工夫した))'
    r'(?P<item>案|企画案|作品|絵|文章)だった|'
    r'(?P<joint>(?:みんな|皆|仲間|二人|チーム)で(?:考えた|作った|仕上げた)(?:案|企画案|作品))だった|'
    r'(?P<longing>(?:ずっと|以前から|前から)(?:(?:演奏し|歌い|弾き)たかった曲|撮りたかった(?:景色|風景|場所)))だ(?:った)?|'
    r'(?P<first>初めて(?:自分から|自分で)?(?:提案した|応募した|提出した))|'
    r'(?P<support>(?:ずっと|前から)?相談に乗っていた)|'
    r'(?P<shared>一緒に(?:撮影に行った|写真を撮った|出かけた|準備した)))'
    r'(?:から(?:です)?|ので(?:す)?|んです)')
_WANT = re.compile(r'(?P<wish>(?:私|自分|僕|わたし)の(?P<item>企画案|案|提案|作品|写真|絵|文章)も(?:見て|読んで|聞いて)(?:ほし|欲し)かった)(?:です)?')
_WORRY = re.compile(r'(?P<worry>[^。、]{2,34}?か)(?:どうか)?(?:が)?(?:心配|不安)(?:です)?')
_RESPONSE = re.compile(r'(?P<detail>[^。、]{2,42})(?:です|でした)')
_UNKNOWN = re.compile('わからな|分からな|分かりません|わかりません|答えたく|訂正|違いま|じゃな|ではな|やめて|ないです|思い出せ|知らな')
_TOPIC = re.compile(r'[ぁ-んァ-ヶー一-龥々〇0-9０-９]{1,36}(?:説明|部分|項目|表現|デザイン|使い方|構成|'
                    r'内容|文章|配色|色|形|場所|時期|曲|海|風景|空|山|町|街|景色|人|本|研修|授業|活動|イベント|企画|練習|発表|展示|旅行|会)')
_FUTURE = re.compile(r'[^。、]{1,40}(?:したい|みたい|伝えたい|続けたい|行きたい|撮りたい|描きたい|'
                     r'歌いたい|書きたい|話したい|考えたい|聞きたい|見たい|会いたい|てほしい|でほしい)')


def _first(event, text):
    if m := _REASON.fullmatch(text):
        if m['effort']:
            if not event.mine or event.work != 'の' + m['item']:
                return
            return 'effort', m['effort']
        if m['joint'] and event.mine and m['joint'].endswith(event.work[1:]):
            return 'joint', m['joint']
        if (m['first'] and event.mine and event.work.endswith(('案', '提案'))
                and event.state in ('hope', 'missed')):
            return 'first', m['first']
        if m['support'] and not event.mine:
            return 'support', m['support']
        if m['shared'] and not event.mine and event.work == 'が撮った写真':
            return 'shared', m['shared']
        if m['longing'] and event.mine and event.state == 'chosen':
            if m['longing'].endswith('曲') and event.work.endswith(('案', '提案')):
                return 'music', m['longing']
            if '撮りたかった' in m['longing'] and event.work == 'が撮った写真':
                return 'photo', m['longing']
    if not event.mine and (m := _WANT.fullmatch(text)) and event.work.endswith(m['item']):
        return 'wish', re.sub('^(私|自分|僕|わたし)の', 'ご自身の', m['wish'])
    if event.state == 'chosen' and (m := _WORRY.fullmatch(text)) and not m['worry'].endswith('どうか'):
        return 'worry', m['worry']


def _second(kind, text):
    if kind == 'support' and text.endswith(('考えました', '考えた', '練習しました', '練習した', '話し合いました', '話し合った')):
        return text.replace('考えました', '考えた').replace('練習しました', '練習した').replace('話し合いました', '話し合った')
    if not (m := _RESPONSE.fullmatch(text)):
        return
    fact = m['detail']
    if kind in ('worry', 'wish'):
        if fact.endswith(('たから', 'いから', 'るから')):
            return fact[:-2]
    elif kind in ('joint', 'shared'):
        if fact.endswith(('たこと', 'だこと')):
            return fact[:-2]
    elif kind in ('music', 'first', 'effort', 'photo'):
        part = fact.removesuffix('のこと')
        if (_TOPIC.fullmatch(part) and (kind != 'music' or part.endswith('曲'))
                and (kind != 'photo' or part.endswith(('場所', '海', '風景', '空', '山', '町', '街', '景色')))):
            return part


def _steps(scene, rows):
    event = parse(scene.feeling, scene.subject)
    words = [row[0] for row in rows]
    if not event or not words or any(_UNKNOWN.search(s) or re.search(
            r'(?:私|僕|自分|わたし|母|父|妹|弟|姉|兄|同僚|友達|友人|先生|先輩|後輩|相手|あの人|さん)(?:が|は|も)|'
            r'(?:娘|息子|家族|妻|夫|親|上司|彼|彼女|友だち|君|くん|ちゃん|他の人)(?:が|は|も)|'
            r'ようだ|かもしれ|けれど|けど|と言|と聞|と話|らしい|なかった|ません|指示|命令', s) for s in words):
        return
    if not (step := _first(event, words[0])):
        return
    kind, first = step
    expected = ('悲しみ' if kind == 'wish' or event.state == 'missed' else
                '不安' if kind == 'worry' else '喜び')
    if scene.prompt != event.question(expected) or (event.state != 'chosen' and kind != 'first'):
        return
    second = third = ''
    if len(words) >= 2:
        second = _second(kind, words[1])
        if not second:
            return
    if len(words) == 3:
        goal = words[2].removesuffix('です')
        if kind == 'effort':
            if not goal.endswith(('したかった', '伝えたかった', 'てほしかった')):
                return
        elif not _FUTURE.fullmatch(goal):
            return
        third = goal
    return event, kind, first, second, third


def prompt(scene, rows):
    if not (data := _steps(scene, rows)):
        return
    event, kind, first, second, _ = data
    if len(rows) == 1:
        if kind == 'effort':
            return 'detail', f'{first}のは、特にどんなところですか？'
        if kind == 'joint':
            act = '考える' if '考えた' in first else '作る'
            return 'meaning', f'一緒に{act}中で、特に心に残ったのはどんなことですか？'
        if kind == 'music':
            return 'meaning', 'その曲には、どんな思い入れがありますか？'
        if kind == 'photo':
            subject = '場所' if first.endswith('場所') else '景色'
            return 'detail', f'{first.split("撮り")[0]}撮りたかったのは、どんな{subject}ですか？'
        if kind == 'first':
            return 'detail', 'どんなことを提案したんですか？' if '提案' in first else 'どんなものを出したんですか？'
        if kind == 'support':
            return 'detail', '相談に乗ったとき、どんな話をしたのですか？'
        if kind == 'shared':
            return 'meaning', '一緒に過ごした時間の中で、特に覚えていることはありますか？'
        if kind == 'wish':
            return 'reason', f"{first.removesuffix('かった')}いと思ったのは、どうしてですか？"
        return 'reason', f'{first}どうかが気がかりなのは、どうしてですか？'
    if kind == 'effort':
        return 'wish', f'{second}で、どんなことを伝えたかったのですか？'
    if kind == 'support':
        return 'next', f'{event.owner}に、今伝えたいことはありますか？'
    if kind == 'wish':
        return 'next', '次に同じような機会があったら、どうしたいですか？'
    if kind == 'worry':
        return 'next', '今、できたらいいなと思うことはありますか？'
    if kind == 'shared':
        return 'next', f'これから{event.owner}と一緒にやってみたいことはありますか？'
    if kind == 'photo':
        return 'next', 'これから撮ってみたい景色はありますか？'
    if kind == 'music':
        act = '歌って' if '歌い' in first else '弾いて' if '弾き' in first else '演奏して'
        return 'next', f'その曲を、どんなふうに{act}みたいですか？'
    if kind == 'first' and event.state == 'hope':
        return 'next', 'その案が実現したら、どんなふうになるとうれしいですか？'
    return 'next', '今回のことをふりかえって、次はどうしたいですか？'


def _outcome(event, context):
    if event.state == 'hope':
        return f'{context}{event.event}んですね。'
    if event.event in ('展示作品の発表', '採用案の発表'):
        context = event.event + 'で、'
    verb = 'は選ばれなかった' if event.state == 'missed' else 'が選ばれた'
    return f'{context}{event.subject}{verb}んですね。'


def _opening(event, context, mood, degree):
    if event.state == 'hope':
        item, verb = event.event.split('を')
        if event.work.startswith('が'):
            return f'{context}{event.event}んですね。{event.subject}が選ばれたら、{degree}うれしいですね。'
        return f'{context.rstrip("、")}{verb}{item}が選ばれたら、{degree}うれしいですね。'
    result = _outcome(event, context).removesuffix('たんですね。')
    if mood == '不安':
        return f'{result}たと知った今、{degree}不安なんですね。'
    if mood == '悲しみ':
        return f'{result}たと知ったとき、{degree}悲しかったですね。'
    text = f'{result}て、{degree}うれしかったんですね。'
    if event.mine and degree == 'とても':
        text += 'おめでとうございます。'
    return text


def _now(hope):
    if not hope:
        return ''
    hope = re.sub('^(次は|今度は)自分で', r'\1ご自身で', hope)
    return hope + ('のですね。' if hope.startswith(('次', '今度', 'これから')) else 'と思っているんですね。')


def _felt(event, context, mood, degree, kind, first, second, third):
    """Shift the focus when the answer names a wish, a companion or a concern."""
    start = _outcome(event, context)
    happy = degree + 'うれしかったですね。'
    if mood == '不安' and kind == 'worry':
        concern = f'{first}、{degree}不安なんですね。'
        if second:
            concern = f'{second}ので、' + concern
        return start + concern + _now(third)
    if mood == '悲しみ' and kind == 'wish':
        # A wish to have one's own proposal seen does not establish it
        # was overlooked, nor that the author also entered the selection.
        if second:
            return (f'{second}から、{first}んですね。'
                    f'{context}{event.subject}が選ばれたと知ったとき、{degree}悲しかったですね。' + _now(third))
        return start + f'{first}だけに、{degree}悲しかったですね。'
    if kind == 'first':
        # Incorporate the subject of the proposal only after the writer
        # identifies it. Keep the application separate from its outcome.
        named = first.replace('自分から', 'ご自身から').replace('自分で', 'ご自身で')
        if event.state == 'hope':
            topic = f'{second}について、' if second else ''
            body = f'{context}{topic}{named}んですね。'
            body += f'今回出した{event.event.split("を")[0]}が選ばれたら、{degree}うれしいですね。'
            if third:
                body += f'もし実現したら、{third}と思っているのですね。'
            return body
        if event.state == 'missed':
            topic = f'{second}について、' if second else context
            return (f'{topic}{named}んですね。'
                    f'その{event.work[1:]}が今回は選ばれなくて、{degree}悲しかったですね。' + _now(third))
    if mood != '喜び' or event.state != 'chosen':
        return
    if kind == 'effort':
        if not second:
            return f'{context.rstrip("、")}選ばれたのは、{first}{event.work[1:]}だったんですね。{happy}'
        aim = ''
        if third:
            aim = (third[:-3] + 'くて、') if third.endswith('ほしかった') else (third[:-4] + 'たくて、')
        return (f'{aim}{second}を{first}んですね。'
                f'{context}その{event.work.removeprefix("の")}が選ばれたこと、{happy}')
    if kind == 'joint':
        text = f'{first}が、{context.rstrip("、")}選ばれて、{happy}'
        if second:
            text += f'特に心に残っているのは、{second}ことなんですね。'
        return text + _now(third)
    if kind == 'music':
        # It is the idea that was selected. A performance is still ahead.
        line = f'{first}を提案したんですね。'
        if second:
            if second.endswith('好きな曲'):
                line = f'{second[:-2]}で、{first}だったんですね。'
            else:
                line = f'{first}は、{second}だったんですね。'
        return line + f'{context}{event.subject}が選ばれて、{happy}' + _now(third)
    if kind == 'support':
        if not second:
            return f'{context}{first}{event.subject}が選ばれて、{happy}'
        return (f'{event.owner}の相談に乗って、{second}んですね。'
                f'{context}その方{event.work}が選ばれたのは、{happy}' + _now(third))
    if kind == 'photo':
        line = f'{first}を写真に収めたんですね。'
        if second:
            line = f'{second}は、{first}だったんですね。'
        selection = '展示作品に' if event.event == '展示作品の発表' else ''
        return line + f'ご自身で撮ったその一枚が{selection}選ばれて、{happy}' + _now(third)
    if kind == 'shared':
        if second:
            return (f'{event.owner}と{first}とき、特に心に残ったのは、{second}ことなんですね。'
                    f'{event.event}で、{event.subject}が選ばれたと知って、{happy}' + _now(third))
        return f'{event.owner}と{first}んですね。{event.event}で、{event.subject}が選ばれたと知って、{happy}'


_SCENERY = re.compile(r'(?:今度は|次は|いつか)?(?P<view>[ぁ-んァ-ヶー一-龥々]{1,20}(?:海|景色|空|山|町|街|風景))を撮りたい')
_RESOURCES = re.compile(r'(?P<step>準備|練習|制作|作業|設営|開発|打ち合わせ)(?:の)?(?:期間|時間|日数)が(?:短い|少ない)')
_DISCUSS = re.compile(r'(?:(?P<step>準備|練習|制作|作業|設営|開発|打ち合わせ)に)?必要な(?P<unit>日数|時間|期間)を相談したい')
_MUSIC = re.compile(r'(?:(?:仲間|みんな|友達|家族|二人)と(?:一緒に)?)?(?:演奏し|歌い|弾き)たい')
_PERFORM = {'演奏したい': '演奏できる', '歌いたい': '歌える', '弾きたい': '弾ける'}


def _respond(event, kind, first, second, third, degree, text):
    """Join a wish to the relevant earlier answer, never to a hypothetical result."""
    if not text:
        return
    if not third:
        if second or degree == '少し':
            return text
        if kind == 'joint':
            return text + first.split('で')[0] + 'で、その喜びを分かち合えるといいですね。'
        if kind in ('effort', 'photo'):
            return text + 'おめでとうございます。'
        if kind == 'first' and event.state == 'hope':
            return text + 'よい知らせが届くよう、Emlisも願っています。'
        if kind == 'support':
            return text + event.owner + 'と一緒に喜べるといいですね。'
        return text

    if kind == 'effort' and second.endswith('説明') and third.endswith('ようにしたかった'):
        return text + 'その説明で、伝えたかったことがすっと届くといいですね。'
    if kind == 'first' and event.state == 'hope' and third.endswith('場にしたい'):
        place = next((v for v in ('研修', '授業', '練習', '活動') if second.endswith(v)), '')
        if place:
            return (text.partition('もし実現したら、')[0]
                    + f'その{place}を、{third}という思いをEmlisも応援しています。')
    if not text.endswith(_now(third)):
        return text
    earlier = text.removesuffix(_now(third))
    if kind == 'joint' and re.fullmatch('(?:次|今度)も一緒に(?:考え|作り)たい', third):
        act = '考えられる' if '考えたい' in third else '作れる'
        again = third.split('一緒に')[0] + '一緒に'
        if 'お互い' in second and second.endswith(('聞けた', '聞いた', '聞き合えた')):
            return earlier + f'{again}、そんなふうに声を聞き合いながら{act}といいですね。'
        return earlier + f'{again}{act}といいですね。'
    if kind == 'music' and _MUSIC.fullmatch(third):
        wish = re.sub(r'(演奏したい|歌いたい|弾きたい)$', lambda m: _PERFORM[m[0]], third)
        song = 'その曲'
        if second.endswith('好きな曲'):
            song = second
            earlier = f'{first}を提案したんですね。' + earlier.partition('。')[2]
        return earlier + f'{song}を{wish}日が、Emlisも楽しみです。'
    if kind == 'support' and re.fullmatch('(?:お祝い|おめでとう|感謝)の(?:言葉|気持ち)を伝えたい', third):
        if second.endswith(('一緒に考えた', '一緒に練習した')):
            return (earlier.partition('。')[2].replace('その方', event.owner, 1)
                    + f'相談に乗って、{second}お相手に、今度は{third}んですね。')
        return earlier + f'{event.owner}に、{third[:-2]}られるといいですね。'
    if kind == 'wish' and re.fullmatch('(?:次|今度)は自分で説明したい', third):
        return earlier + third.split('は')[0] + 'は、ご自身で説明できる機会がありますように。'
    if kind == 'first' and second.endswith('本') and re.fullmatch('(?:別|次|他)の機会に紹介したい', third):
        return earlier + f'その本を、{third.removesuffix("したい")}できるといいですね。'
    if (kind == 'worry' and (concern := _RESOURCES.fullmatch(second)) and (wish := _DISCUSS.fullmatch(third))
            and (not wish['step'] or wish['step'] == concern['step'])):
        return earlier + f'{concern["step"]}に必要な{wish["unit"]}について、相談する機会がありますように。'
    if kind == 'photo' and (photo := _SCENERY.fullmatch(third)) and photo['view'] != second:
        # Two views, one taken and one still wished for. Do not supply a
        # shared location or a date for the second photograph.
        selection = earlier.partition('。')[2].replace('その一枚', '写真', 1)
        longing = first.partition('撮りたかった')[0] + '撮りたかった'
        return selection + f'{longing}{second}に続いて、今度は{photo["view"]}を写真に収められますように。'
    if kind == 'shared' and re.fullmatch('一緒に(?:展示|写真|作品)を見に行きたい', third):
        if first == '一緒に撮影に行った' and '二人で' in second:
            purpose = third.removeprefix('一緒に').removesuffix('行きたい')
            return earlier + f'今度は、撮影に出かけたお二人で{purpose}行けますように。'
        return earlier + event.owner + 'と' + third.removesuffix('行きたい') + '行ける日が来ますように。'
    return text


def reading(scene, current, mood, degree, answers, revise=None):
    context = _CONTEXT.get(_single_setting(current), '')
    if not answers:
        return _opening(parse(scene.feeling, scene.subject), context, mood, degree)
    if data := _steps(scene, answers):
        event, *parts = data
        text = _felt(event, context, mood, degree, *parts)
        return _respond(event, *parts, degree, revise(text)) if revise else text
