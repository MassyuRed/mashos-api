"""Keep the person's work, the feedback and their own reason for delight distinct."""
from __future__ import annotations

import json
import re
from typing import NamedTuple

from .observation_setting import _single_setting
from .spoken_words import _PERSON, _person, _source

_WORK = (r'発表の資料|発表資料|プレゼン資料|資料|図|イラスト|企画書|提案書|報告書|文章|説明|原稿|スライド|'
         r'プレゼン|発表|研究発表|レポート|作文|論文|作品|ピアノの演奏|演奏|演技|歌声|絵|写真|ポスター|'
         r'デザイン|盛り付け|料理|お弁当|スピーチ|動画|演説|メール|手紙|案内文|ノート|作品の写真')
_REACTION = (r'読みやすい|分かりやすい|わかりやすい|見やすい|聞きやすい|伝わりやすい|きれい|綺麗|'
             r'すてき|素敵|丁寧|印象に残った|よくわかった|よく分かった|心に残った|おいしい|美味しい|'
             r'読みやすかった|わかりやすかった|分かりやすかった|見やすかった|聞きやすかった|よかった|良かった')
_PART = (r'(?:色の組み合わせ|色使い|配色|図の配置|構図|光の入り方|立体感|構成|声の大きさ|話す速さ|'
         r'言葉の選び方|言葉遣い|伝え方|話し方|説明の順番|話す順番|音の強弱|表情|リズム|テンポ|'
         r'矢印の向き|具体例|写真の選び方|例え方|見出し|書き出し|最後の一文|最初の一文|'
         r'線の太さ|盛り付け|味付け|音色|表現|見た目|文字の大きさ|余白|結論|例の出し方|図の使い方)')
_TOPIC = rf'(?:{_WORK}|{_PART})'
_FEEDBACK = rf'{_TOPIC}(?:が|は)(?:{_REACTION})'
_SAID = r'と(?:言われ(?:た|ました)|言ってもら(?:えた|った|えました|いました)|言っていただ(?:いた|きました))'
_RECEIVED = (r'(?:褒め|ほめ)(?:られ(?:た|ました|て)|てもら(?:った|いました|えた|えました|えて)|'
             r'ていただ(?:いた|きました))')
_WHO = rf'(?:(?P<who>{_PERSON}|監督|コーチ|仲間|お客さん|友だち)(?:に|から))?'
_EVENT = re.compile(
    rf'{_WHO}(?:(?P<work>{_WORK})を(?:(?P<by>{_PERSON})に)?{_RECEIVED}|'
    rf'(?P<quote>「)?(?P<words>{_FEEDBACK})(?(quote)」){_SAID})')
_EFFORT = (r'(?:何度も|何回も|何日も|何時間も|何度か|ずっと|一生懸命|繰り返し|何日もかけて)'
           r'(?:書き直した|描き直した|撮り直した|練習した|考えた|推敲した|読み返した|やり直した|'
           r'直した|見直した|作り直した|試作した|弾いた|取り直した|修正した|試した|工夫した)')
_THOUGHT = re.compile(
    rf'(?:(?P<effort>{_EFFORT})(?:から|ので|だけに)[、，,]?)?'
    r'(?P<amount>本当に|とても|すごく|少し|ちょっと)?(?:うれし|嬉し)(?P<tense>い|かった)(?:です)?'
    rf'(?:(?:けど|けれども?|[。．.]\s*でも)[、，,]?一緒に(?P<made>作った|書いた|描いた|仕上げた|考えた)'
    rf'(?P<partner>同僚|後輩|先輩|友達|友人|仲間|人)の名前(?:は|が)出(?:なかった|ませんでした))?')
_UNKNOWN = r'(?P<unclear>(?:特に(?:ない|ありません)|(?:まだ)?(?:よく)?(?:わからない|分からない|わかりません|分かりません))(?:です)?)'
_DETAIL = re.compile(
    rf'(?:(?P<part>{_TOPIC})(?:のところ|の部分)?(?:です|でした)?|(?P<quote>「)?(?P<words>{_FEEDBACK})'
    rf'(?(quote)」)(?:{_SAID}|(?:ところ|こと)(?:です)?)?)|{_UNKNOWN}')
# A single, affirmative action in the writer's answer. Avoid changing
# questions, other speakers, revisions or hypothetical future steps into facts.
_PREFIX = (rf'(?!(?:.*(?:訂正|本当は|やっぱり|じゃなく|ではな|言われ|頼まれ|らしい|そうです|かもしれ|'
           rf'みたい|もし|たら|ならば|仮に|誰か|他人|別の人|さんが|さんは|さんも|けれど|けど|なくて|はず|つもり|ようだ|できな|なかった|ません|と言|と思|しかった|'
           rf'ください|[私僕俺]|自分の|(?:{_PERSON}|他の人|彼女?|相手)(?:が|は|も))))'
           r'[ぁ-んァ-ヶー一-龥々〇0-9０-９]{0,36}')
_VERBS = {
    '変えました': '変えた', '直しました': '直した', '入れました': '入れた', '練習しました': '練習した',
    '探しました': '探した', '聞きました': '聞いた', '撮りました': '撮った', '作りました': '作った',
    '試しました': '試した', '減らしました': '減らした', '増やしました': '増やした',
    '書きました': '書いた', '描きました': '描いた', '工夫しました': '工夫した', '考えました': '考えた',
    '選びました': '選んだ', '比べました': '比べた', '決めました': '決めた', '見せました': '見せた',
    'しました': 'した', 'もらいました': 'もらった', '置きました': '置いた', '読みました': '読んだ',
}
_DONE = '|'.join(sorted(set(_VERBS) | set(_VERBS.values()), key=len, reverse=True))
_METHOD = re.compile(rf'(?P<method>{_PREFIX}(?:{_DONE}))(?:んです|からです)?|{_UNKNOWN}')
_REASON = re.compile(
    rf'(?P<reason>{_EFFORT}|(?:初めて|ようやく|やっと)褒めてもらえた|'
    rf'(?:一番|いちばん|特に)?(?:時間をかけた|こだわった|苦労した)(?:ところ|部分)(?:だった)?|'
    rf'(?:伝えたかったこと|工夫したところ|頑張ったところ)(?:が伝わった|を見てもらえた|に気づいてもらえた))'
    rf'(?:(?:から|ので|ん)(?:です)?|です)?|{_UNKNOWN}')
_AIM = re.compile(rf'(?P<aim>{_PREFIX}(?:たかった|てほしかった|でほしかった))(?:から|ので|ん)?(?:です)?|{_UNKNOWN}')
_NEXT = re.compile(rf'(?P<next>{_PREFIX}(?:したい|みたい|伝えたい|続けたい|たい))(?:です)?|{_UNKNOWN}')
_SHARED = re.compile(
    rf'(?P<shared>(?:(?P<other>同僚|後輩|先輩|友達|友人|仲間)(?:も|が))?(?:二人で|一緒に)'
    rf'(?:作った|仕上げた|書いた|描いた|考えた|準備した))(?:こと|ところ)?(?:です)?|{_UNKNOWN}')
_HELP = re.compile(
    rf'(?P<help>(?:最初の|元の|最初に|一緒に|何度も)?(?:案を出して|図を描いて|資料を集めて|'
    rf'文章を書いて|調べて|相談に乗って|構成を考えて|原稿を直して|手伝って|写真を撮って)くれ)(?:た|ました)|{_UNKNOWN}')


class Reading(NamedTuple):
    event: re.Match
    thought: re.Match

    @property
    def route(self):
        if self.thought['partner']:
            return 'credit'
        if self.event['words']:
            return 'meaning'
        return 'revised' if self.thought['effort'] else 'detail'

    @property
    def who(self):
        name = self.event['who'] or self.event['by']
        return _person(name) if name else ''

    def subject(self, setting=''):
        topic = self.event['work']
        if not topic:
            return f"「{self.event['words']}」"
        if not self.who and topic in ('発表', '説明', '資料', '作品', 'プレゼン', '演奏', '写真'):
            return {'仕事': 'お仕事での', '学習': '勉強の場での', '趣味': '趣味の'}.get(setting, '') + topic
        return topic

    def description(self, setting=''):
        by = self.who + 'に' if self.who else ''
        return by + self.subject(setting) + ('と言ってもらえた' if self.event['words'] else 'を褒めてもらえた')


def parse(memo, action):
    if not action:
        joined = re.fullmatch(r'(.+?(?:褒め|ほめ)(?:られ|てもらえ)て)[、，,]?(.*)', memo)
        if not joined:
            return None
        action, memo = joined.groups()
    elif action.endswith('て'):
        return None
    event = _EVENT.fullmatch(action)
    feeling = _THOUGHT.fullmatch(memo)
    if not event or not feeling or (event['by'] and event['who']):
        return None
    if feeling['partner'] and (event['words'] or feeling['effort'] or feeling['partner'] in (event['who'], event['by'])):
        return None
    if event['words'] and feeling['effort']:
        return None
    return Reading(event, feeling)


def read(current):
    fields = _source({'current': current})
    if not fields or fields[2] != '喜び':
        return None
    pair = parse(*fields[:2])
    if not pair:
        return None
    amount = pair.thought['amount']
    if amount and fields[3] != ('少し' if amount in ('少し', 'ちょっと') else 'とても'):
        return None
    return pair


def experience(memo, action):
    from .emlis_question import OpenExperience
    pair = parse(memo, action)
    if not pair:
        return None
    work = pair.subject()
    if pair.route == 'credit':
        question = f"一緒に{pair.thought['made']}{_person(pair.thought['partner'])}の名前が出なかったとき、どんなことを思いましたか？"
    elif pair.route == 'meaning':
        question = f'{work}と言ってもらえて、どんなところが特にうれしかったですか？'
    else:
        question = f'{work}のどんなところを褒めてもらったんですか？'
    return OpenExperience(question, pair.description() + 'んですね。', pair.description(), pair.thought[0], pending=True,
                          reflection='recognized_work')


def matches(scene, answers):
    thought = _THOUGHT.fullmatch(scene.feeling)
    if not thought:
        return None
    if thought['partner']:
        route = 'credit'
    elif '「' in scene.subject:
        route = 'meaning'
    else:
        route = 'revised' if thought['effort'] else 'detail'
    sequence = {'detail': (_DETAIL, _METHOD, _AIM), 'meaning': (_REASON, _METHOD, _AIM),
                'credit': (_SHARED, _HELP, _NEXT), 'revised': (_DETAIL, _AIM, _NEXT)}[route]
    if not 1 <= len(answers) <= 3:
        return None
    rows = [p.fullmatch(a.strip().rstrip('。．.')) for p, a in zip(sequence, answers)]
    if not all(rows) or any(row['unclear'] for row in rows[:-1]):
        return None
    for row in rows:
        if row['unclear']:
            continue
        if row.re is _METHOD and (row['method'] in _DONE.split('|') or len(row['method']) < 4):
            return None
        if row.re in (_AIM, _NEXT) and (len(row[1]) < 5 or row[1].endswith(('痛かった', '冷たかった', '重たかった', '冷たい', '重たい'))):
            return None
    if route == 'credit' and rows[0]['other'] and rows[0]['other'] != thought['partner']:
        return None
    return rows


def prompt(scene, rows):
    if not rows or len(rows) >= 3 or rows[-1]['unclear']:
        return None
    first = rows[0]
    if first.re is _SHARED:
        partner = _person(_THOUGHT.fullmatch(scene.feeling)['partner'])
        if len(rows) == 1:
            return 'pending_wish', f'{partner}は、どんなところを担当してくれたんですか？'
        return 'pending_priority', f'{partner}がしてくれたことについて、今はどうしたいと思っていますか？'
    if len(rows) == 2:
        if rows[1].re is _AIM:
            if '図を褒め' in scene.subject:
                return 'pending_priority', '次に図を描くとしたら、どんなところを工夫したいですか？'
            return 'pending_priority', '次の機会にも続けたいことや、変えてみたいことはありますか？'
        method = _plain(rows[1]['method'])
        if method.endswith('変えた'):
            return 'pending_priority', f'{method}とき、どんなことを大切にしましたか？'
        if '録音' in method or '聞いてもら' in method:
            return 'pending_priority', 'どんなふうに聞こえたらいいと思っていましたか？'
        return 'pending_priority', 'そのとき、どんなことを大切にしたかったですか？'
    if first.re is _REASON:
        if '練習' in first['reason']:
            return 'pending_wish', '練習するとき、どんなところを工夫しましたか？'
        return 'pending_wish', 'どんなところを意識して取り組みましたか？'
    focus = first['part'] or re.split('が|は', first['words'], maxsplit=1)[0]
    if _THOUGHT.fullmatch(scene.feeling)['effort']:
        return 'pending_wish', f'{focus}について、どんなことを大切にしたかったのですか？'
    return 'pending_wish', f'{focus}について、ご自身で工夫したことはありますか？'


def _plain(method):
    for polite, plain in _VERBS.items():
        if method.endswith(polite):
            return method[:-len(polite)] + plain
    return method


def _material(source):
    fields = _source(source)
    current = source.get('current') or {}
    pair = read(current) if fields else None
    if not pair:
        return None
    from .spoken_words import _bound
    rows = _bound(fields, current) if fields[-1] else []
    if rows is None:
        return None
    feeling = fields[3] + ('うれしかった' if pair.thought['tense'] == 'かった' else 'うれしい')
    return pair, _single_setting(current), feeling, rows


def _detail(row):
    return f"「{row['words']}」" if row['words'] else row['part']


def messages(source):
    material = _material(source)
    if not material or source.get('past_user_records'):
        return None
    pair, setting, feeling, rows = material
    data = {'出来事': pair.description(setting), '本人の気持ち': feeling}
    if pair.thought['effort']:
        data['うれしさの背景'] = pair.thought['effort']
    guidance = ('あなたはEmlis。いま話してくれた本人への返事だけを、親しみのある「です・ます」調の日本語で書きます。'
                '本人の気持ちはそのままに、何を誰に褒めてもらえたのかに触れてください。'
                '本人が書いていない出来事、気持ちや結果を加えません。挨拶、質問や助言は不要です。')
    if pair.route == 'credit':
        data['もう一つの事実'] = f"一緒に{pair.thought['made']}{_person(pair.thought['partner'])}の名前は出なかった"
        guidance += '喜びのほかに、共に作った人の名前が出なかったことを取り上げます。寂しさや人柄には触れず、共同でどんなことをしたかをEmlis自身が受け取ったと伝えてください。'
        labels = ('何を思ったか', 'その人がしたこと', '本人がこれから伝えたいこと')
    else:
        labels = ('うれしかった理由' if pair.route == 'meaning' else 'どこを褒めてもらえたか',
                  '大事にしたかったこと' if pair.route == 'revised' else '実際にしたこと',
                  '次の希望' if pair.route == 'revised' else 'そのときの願い')
    if pair.route == 'credit':
        guidance += ('一緒に作った人の名前が出なかったことにも触れます。'
                     'その人がしたこともEmlisには伝わったと、短く添えてください。')
    elif len(rows) >= 2 and not rows[-1]['unclear']:
        guidance += ('本人の工夫や願いを言葉にしてから、褒められた部分に触れてください。'
                     '望みが叶ったかどうかは分かりません。二、三文で、具体的な話を一緒に喜んでください。')
    elif pair.thought['effort'] or pair.event['words'] or (rows and not rows[0]['unclear']):
        guidance += '本人の話の中で、どの部分に褒め言葉が返ってきたのかに触れ、一、二文で一緒に喜んでください。'
    else:
        guidance += '一文で短く、いまの気持ちと過去の気持ちを区別してください。'
    for label, answer in zip(labels, source.get('current_answers') or ()):
        data[label] = answer['text']
    return [{'role': 'system', 'content': guidance}, {'role': 'user', 'content': json.dumps(data, ensure_ascii=False)}]


def _previous(source, pair, setting):
    records = source.get('past_user_records') or []
    if not records:
        return ''
    if len(records) != 1 or any(records[0].get(k) for k in ('answers', 'interpretation_corrections', 'user_frame_feedback')):
        return None
    prior = records[0].get('original') or {}
    if not setting or setting != _single_setting(prior):
        return ''
    old = read(prior)
    if (not old or old.who != pair.who or old.subject(setting) != pair.subject(setting)
            or old.thought['partner'] or pair.thought['partner']):
        return None
    if old.thought['effort'] and not pair.thought['effort']:
        return f"以前は、{old.thought['effort']}{old.subject(setting)}を褒めてもらえたと話していましたね。"
    return f'前にも{old.description(setting)}ことを喜んでいましたね。'


def _lines(draft):
    for raw in (draft or '').split('。'):
        line = raw.strip().replace('嬉し', 'うれし').replace('褒めていただけ', '褒めてもらえ')
        if line and len(line) <= 100:
            yield line


def _written(draft, pair, setting, feeling):
    # A model can put the speaker before or after the object. Retain only
    # clauses with the same participants, praise, tense and degree.
    who = re.escape(pair.who) + r'(?:に|から)、?' if pair.who else ''
    topic = re.escape(pair.subject(setting))
    if pair.event['words']:
        action = who + topic + r'と言ってもらえ'
    else:
        if pair.thought['effort']:
            topic = re.escape(pair.thought['effort']) + r'(?:その)?' + topic
        action = rf'(?:{who}{topic}を|{topic}を{who})(?:褒めてもらえ|褒められ)'
    for line in _lines(draft):
        match = re.match(action + r'(?:て、?|たことが、?|たこと、|たのが、?)' + re.escape(feeling), line)
        if not match:
            continue
        tail = line[match.end():]
        if re.fullmatch(r'(?:んですね|のですね|お気持ちなんですね|ですね)', tail):
            return line + '。'
        if tail.startswith('とのこと、'):
            return match[0] + 'んですね。'


def _closing(draft, wish):
    for line in _lines(draft):
        if re.fullmatch(r'(?:今は、?)?' + re.escape(wish) + r'(?:んですね|のですね|と思っているんですね|というお気持ちなのですね)', line):
            return line + '。'
    lead = '' if wish.startswith(('次', '今', 'これから', 'また')) else '今は、'
    return f'{lead}{wish}んですね。'


def _shared(pair, event, feeling, rows, draft):
    partner = _person(pair.thought['partner'])
    made = pair.thought['made']
    shared = rows[0]['shared'] if rows else ''
    if shared and rows[0]['other']:
        shared = shared[len(rows[0]['other']) + 1:]
    help_given = (rows[1]['help'] + 'た') if len(rows) >= 2 else ''
    if not shared:
        return (f'{event[:-1]}て、{feeling}一方で、{partner}の名前は出なかったんですね。'
                f'その方と一緒に{made}{pair.subject()}だったこと、Emlisにも伝わりました。')
    credit = partner + ('と' if shared.startswith('一緒に') else 'と、')
    text = (f'{event[:-1]}て、{feeling}一方で、{partner}の名前は出なかったんですね。'
            f'{help_given}{credit}{shared}{pair.subject()}だったこと、Emlisにも伝わりました。')
    if len(rows) == 3:
        text += _closing(draft, rows[2]['next'])
    return text


def _quoted_feedback(row):
    if row['quote']:
        return _detail(row)
    return row['words']


def _part(detail):
    return detail['part'] or re.split('が|は', detail['words'], maxsplit=1)[0]


def _specific(pair, setting, detail, feeling):
    work = pair.subject(setting)
    who = pair.who + 'に' if pair.who else ''
    effort = pair.thought['effort']
    if detail['words']:
        words = _quoted_feedback(detail)
        if detail['quote'] or _part(detail) == pair.event['work']:
            start = f'{effort or ""}{work}について、{who}{words}と言ってもらえて、'
        else:
            start = f'{who}{effort or ""}{work}の{words}と言ってもらえて、'
    else:
        part = detail['part']
        if part == pair.event['work']:
            return f'{effort or ""}{work}を{who}褒めてもらえて、{feeling}んですね。'
        if effort:
            start = f'{effort}{work}の中でも、{who}{part}を褒めてもらえて、'
        elif work.endswith(('発表', '演奏', 'プレゼン', 'スピーチ')):
            if 'での' in work:
                start = f'{work.replace("での", "で")}したときに、{who}{part}を褒めてもらえて、'
            else:
                start = f'{work}で、{who}{part}を褒めてもらえて、'
        else:
            start = f'{work}の{part}を{who}褒めてもらえて、'
    return start + feeling + 'んですね。'


def _why(reason):
    if reason.endswith(('ところ', '部分')):
        return reason + 'だった'
    return reason


def _intention(aim, method, draft):
    # Preserve a formulation that connects intention to action. The
    # listener's experience and the outcome were never observations.
    purpose = aim.removesuffix('かった') + 'い'
    if purpose.endswith('ようにしたい'):
        purpose = purpose.removesuffix('したい')
    for line in _lines(draft):
        if method.endswith('た') and re.fullmatch(
                re.escape(method[:-1] + 'て') + r'、?' + re.escape(purpose) + r'工夫(?:した|された)(?:んですね|のですね)', line):
            return line + '。'
        if re.fullmatch(re.escape(purpose) + r'(?:と|と思って|という思いで)、?' + re.escape(method)
                        + r'(?:んですね|のですね)', line):
            return line + '。'
    if purpose.endswith('ように'):
        return f'{purpose}と、{method}んですね。'
    return f'{method}のは、{aim}からなんですね。'


def _reply(pair, setting, feeling, rows, draft):
    if rows and rows[-1]['unclear']:
        rows = rows[:-1]
    event = pair.description(setting)
    if pair.route == 'credit':
        return _shared(pair, event, feeling, rows, draft)
    opening = _written(draft, pair, setting, feeling)
    if not rows:
        effort = pair.thought['effort']
        if effort:
            who = pair.who + 'に' if pair.who else ''
            work = pair.subject(setting)
            return opening or f'{effort}{work}を{who}褒めてもらえて、{feeling}んですね。'
        if opening:
            return opening
        if pair.event['words']:
            return f'{event}ことが、{feeling}んですね。'
        if pair.thought['amount'] in ('少し', 'ちょっと'):
            return f'{event}のが、{feeling}んですね。'
        return f'{event[:-1]}て、{feeling}んですね。'
    if pair.route == 'meaning':
        reason = _why(rows[0]['reason'])
        text = f'{reason}だけに、{event[:-1]}て、{feeling}んですね。'
        if len(rows) == 1 and '練習' in reason and not feeling.startswith('少し'):
            text = (f'{event}のが、{feeling}んですね。'
                    f'{reason}あとにそんな言葉を聞けたこと、Emlisもうれしいです。')
        if (len(rows) == 3 and '順番' in rows[1]['method'] and '先に' in rows[2]['aim']
                and '説明' in pair.subject() and not feeling.startswith('少し')):
            text += '何を先に話すかまで考えた説明に、そんな言葉が返ってきたことがEmlisもうれしいです。'
    else:
        text = _specific(pair, setting, rows[0], feeling)
    if len(rows) == 1:
        return text
    if pair.route == 'revised':
        focus = _part(rows[0])
        aim = rows[1]['aim']
        if aim.endswith('ようにしたかった'):
            purpose = aim.removesuffix('したかった')
            text += f'{purpose}という思いが、その{focus}にも込められていたんですね。'
        else:
            text += f'{focus}には、{aim}という思いがあったんですね。'
        if len(rows) == 3:
            text += _closing(draft, rows[2]['next'])
        return text
    method = _plain(rows[1]['method'])
    if len(rows) == 2:
        return f'{method}んですね。' + text
    aim = rows[2]['aim']
    purpose = _intention(aim, method, draft)
    if pair.route == 'meaning':
        return purpose + text
    focus = _part(rows[0])
    # A wish to reach an audience is not evidence that the audience
    # actually understood. Respond to the choice and the feedback instead.
    if '読む人' in aim and rows[0]['words'] and focus in ('図', '文章', '具体例', '見出し', '資料', 'レポート') and not feeling.startswith('少し'):
        return (purpose + text + f'読む人のことを考えた{focus}に、そんな言葉が返ってきたことがEmlisもうれしいです。')
    if '伝えたかった' in aim and '例' in method and '例' in focus and not feeling.startswith('少し'):
        return text + f'{aim}からこそ、{method}んですね。' + 'その例を取り上げてもらえたことが、Emlisもうれしいです。'
    if '聞く人' in aim and '録音' in method:
        return (purpose + text + 'ご自身の話し方を、聞く人の立場で確かめていたことがEmlisにも伝わりました。')
    if '席まで' in aim and '聞いてもらった' in method:
        return (text + f'{aim}から、{method}んですね。'
                'どこに座って聞くかまで考えていたことが、Emlisにも伝わりました。')
    if rows[0]['words'] or feeling.startswith('少し'):
        return purpose + text
    return text + purpose


def receive(source, draft):
    material = _material(source)
    if not material:
        return None
    pair, setting, feeling, rows = material
    past = _previous(source, pair, setting)
    if past is None:
        return None
    return past + ('今回は、' if past else '') + _reply(pair, setting, feeling, rows, draft)
