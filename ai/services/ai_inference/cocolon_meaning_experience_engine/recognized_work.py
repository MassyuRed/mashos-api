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


# Only the writer can say whether they are satisfied. A compliment
# about the work does not identify the part they want to revisit.
_REVIEW = re.compile(
    rf'(?:(?:自分|私)(?:では|としては|は)[、，,]?)?'
    rf'(?:(?P<part>{_PART})(?:に|には|は))?(?:まだ|いまひとつ|今ひとつ)?'
    r'(?P<judgement>納得|満足)(?:でき(?:ない|ません)|(?:できて|して)(?:い?ない|い?ません))(?:です)?')
_CONTRAST = re.compile(r'(?:けど|けれども?|[。．.]\s*(?:でも|ただ|だけど|けれども?)|\n+でも)[、，,]?\s*')
_AUDIENCE = re.compile(
    r'(?P<aim>(?:読んだ|読む|聞いた|聞く|見た|見る)人に(?:も)?'
    rf'(?:考えて|楽しんで|分かって|わかって|気づいて|感じて|覚えていて)ほしかった)(?:から|ので|ん)?(?:です)?|{_UNKNOWN}')
_FOCUS = re.compile(rf'(?P<part>{_PART})(?:のところ|の部分)?(?:です|でした)?|{_UNKNOWN}')
_ATTRIBUTIVE = re.compile(rf'(?P<effort>{_EFFORT})(?P<event>(?:{_WORK})を(?:(?:{_PERSON})に)?{_RECEIVED})')


class Reading(NamedTuple):
    event: re.Match
    thought: re.Match
    review: re.Match | None = None
    before: str = ''
    review_first: bool = False

    @property
    def effort(self):
        return self.before or self.thought['effort'] or ''

    @property
    def route(self):
        if self.review:
            return 'named_review' if self.review['part'] else 'review'
        if self.event['words'] and self.effort:
            return 'effort_feedback'
        if self.before:
            return 'attributed'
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
    before = ''
    if phrase := _ATTRIBUTIVE.fullmatch(action):
        before, action = phrase['effort'], phrase['event']
    event = _EVENT.fullmatch(action)
    feeling = _THOUGHT.fullmatch(memo)
    review = None
    reverse = False
    if not feeling and event and not before:
        halves = _CONTRAST.split(memo)
        if len(halves) == 2:
            reverse = bool(_REVIEW.fullmatch(halves[0]))
            judgement, joy = halves if reverse else reversed(halves)
            review = _REVIEW.fullmatch(judgement)
            if review:
                feeling = _THOUGHT.fullmatch(joy.removeprefix('褒めてもらえて').removeprefix('褒められて'))
                if feeling and (feeling['partner'] or feeling['effort']):
                    return None
    if not event or not feeling or (event['by'] and event['who']):
        return None
    if feeling['partner'] and (event['words'] or feeling['effort'] or feeling['partner'] in (event['who'], event['by'])):
        return None
    if before and (feeling['effort'] or feeling['partner']):
        return None
    return Reading(event, feeling, review, before, reverse)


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


def _goal_prompt(part):
    if part in ('話す速さ', '話す順番', '説明の順番', '声の大きさ', 'テンポ', '音色', '音の強弱'):
        if part in ('説明の順番', '話す順番'):
            return 'どんな順番で伝えたかったですか？'
        if part == '話す速さ':
            return '話す速さについて、聞く人にどんなふうに届いてほしかったですか？'
        return f'{part}は、どんなふうにしたかったですか？'
    if part in ('最初の一文', '最後の一文', '書き出し', '見出し'):
        return f'{part}を、どんなふうに読んでもらいたかったですか？'
    return f'{part}について、どんなところを大切にしたかったですか？'


def experience(memo, action):
    from .emlis_question import OpenExperience
    pair = parse(memo, action)
    if not pair:
        return None
    work = pair.subject()
    if pair.review:
        focus = pair.review['part']
        topic = pair.event['work'] or re.split('が|は', pair.event['words'], maxsplit=1)[0]
        question = (_goal_prompt(focus) if focus else
                    f"{topic}のどんなところが、ご自身ではまだしっくりきていませんか？")
    elif pair.route == 'effort_feedback':
        topic = re.split('が|は', pair.event['words'], maxsplit=1)[0]
        question = f'{topic}で、ご自身が大切にしたかったことは何ですか？'
    elif pair.route == 'credit':
        question = f"一緒に{pair.thought['made']}{_person(pair.thought['partner'])}の名前が出なかったとき、どんなことを思いましたか？"
    elif pair.route == 'meaning':
        question = f'{work}と言ってもらえて、どんなところが特にうれしかったですか？'
    else:
        question = f'{work}のどんなところを褒めてもらったんですか？'
    variant = pair.route if pair.review or pair.route in ('effort_feedback', 'attributed') else ''
    return OpenExperience(question, pair.description() + 'んですね。', pair.description(),
                          memo if pair.review else pair.thought[0], pending=True,
                          reflection='recognized_work', task_verb=variant)


def matches(scene, answers):
    thought = _THOUGHT.fullmatch(scene.feeling)
    if scene.task_verb in ('review', 'named_review', 'effort_feedback', 'attributed'):
        route = scene.task_verb
    elif not thought:
        return None
    elif thought['partner']:
        route = 'credit'
    elif '「' in scene.subject:
        route = 'meaning'
    else:
        route = 'revised' if thought['effort'] else 'detail'
    sequence = {'review': (_FOCUS, _AIM, _NEXT), 'named_review': (_AIM, _NEXT),
                'effort_feedback': (_AIM, _METHOD, _NEXT), 'attributed': (_DETAIL, _AIM, _NEXT),
                'detail': (_DETAIL, _METHOD, _AIM), 'meaning': (_REASON, _METHOD, _AIM),
                'credit': (_SHARED, _HELP, _NEXT), 'revised': (_DETAIL, _AIM, _NEXT)}[route]
    if not 1 <= len(answers) <= len(sequence):
        return None
    rows = [p.fullmatch(a.strip().rstrip('。．.')) for p, a in zip(sequence, answers)]
    if route in ('review', 'named_review', 'effort_feedback', 'attributed'):
        for i, pattern in enumerate(sequence[:len(rows)]):
            if pattern is _AIM and rows[i] is None:
                rows[i] = _AUDIENCE.fullmatch(answers[i].strip().rstrip('。．.'))
    if not all(rows) or any(row['unclear'] for row in rows[:-1]):
        return None
    for row in rows:
        if row['unclear']:
            continue
        if row.re is _METHOD and (row['method'] in _DONE.split('|') or len(row['method']) < 4):
            return None
        if (route in ('review', 'named_review', 'effort_feedback', 'attributed')
                and row.re in (_AIM, _METHOD, _NEXT)
                and re.search(r'訂正|取り消|やめた|しない|(?:ちゃん|くん|部長|コーチ|監督|仲間|妹|弟|相手|子供|子ども)[はがも]|ないです', row[0])):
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
    if scene.task_verb in ('review', 'named_review', 'effort_feedback'):
        if scene.task_verb == 'named_review' and len(rows) == 2:
            return None
        if first.re is _FOCUS and len(rows) == 1:
            return 'pending_wish', _goal_prompt(first['part'])
        if scene.task_verb == 'effort_feedback' and len(rows) == 1:
            return 'pending_wish', 'そのために、実際に工夫したことはありますか？'
        # Ask for a possible next step, not an assumption that the writer
        # intends to change their work or agrees with the compliment.
        ask = ('次の機会にも続けたいことや、試したいことはありますか？'
               if scene.task_verb == 'effort_feedback' else '今、もう一度試せるなら、どんなふうにしてみたいですか？')
        return ('pending_wish' if len(rows) == 1 else 'pending_priority'), ask
    if first.re is _SHARED:
        partner = _person(_THOUGHT.fullmatch(scene.feeling)['partner'])
        if len(rows) == 1:
            return 'pending_wish', f'{partner}は、どんなところを担当してくれたんですか？'
        return 'pending_priority', f'{partner}がしてくれたことについて、今はどうしたいと思っていますか？'
    if len(rows) == 2:
        if rows[1].re in (_AIM, _AUDIENCE):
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
    if scene.task_verb == 'attributed' or _THOUGHT.fullmatch(scene.feeling)['effort']:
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
    return pair, _setting(current), feeling, rows


def _setting(current):
    labels = current.get('category') or ()
    if isinstance(labels, (tuple, list)) and len(labels) == 2 and '人間関係' in labels:
        # A social category can accompany a concrete setting. Leave two
        # competing settings open instead of picking the first one.
        other = next((x for x in labels if x in ('仕事', '学習', '趣味')), '')
        return other
    return _single_setting(current)


def _detail(row):
    return f"「{row['words']}」" if row['words'] else row['part']


def messages(source):
    material = _material(source)
    if not material:
        return None
    pair, setting, feeling, rows = material
    if pair.review or pair.route in ('effort_feedback', 'attributed'):
        return _personal_messages(source, pair, setting, feeling, rows)
    if source.get('past_user_records'):
        return None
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
    if not setting or setting != _setting(prior):
        return ''
    old = read(prior)
    if (not old or old.who != pair.who or old.subject(setting) != pair.subject(setting)
            or old.thought['partner'] or pair.thought['partner']):
        return None
    if old.review:
        if not pair.review:
            return None
        aspect = old.review['part']
        if aspect and aspect != pair.review['part']:
            return f"以前の{old.subject()}では、{aspect}にまだ{old.review['judgement']}できないと話していましたね。"
        return ''
    if old.effort and not pair.effort:
        return f"以前は、{old.effort}{old.subject(setting)}を褒めてもらえたと話していましたね。"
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
    if pair.review or pair.route in ('effort_feedback', 'attributed'):
        if source.get('watashi_map_reception'):
            return None
        return _personal_reply(pair, setting, feeling, rows, draft, past)
    return past + ('今回は、' if past else '') + _reply(pair, setting, feeling, rows, draft)


def _personal_messages(source, pair, setting, feeling, rows):
    if (source.get('watashi_map_reception') or _previous(source, pair, setting) is None):
        return None
    detail = {'出来事': pair.description(), '本人の気持ち': feeling}
    if setting:
        detail['場面'] = setting
    if pair.review:
        detail['本人の見方'] = pair.review[0]
        guidance = ('褒められた喜びと本人がまだ納得していないところを一緒に受け取ります。'
                    '気になる点は本人の言葉です。相手の指摘や、特に褒められた点にはしません。')
    else:
        detail['本人がしてきたこと'] = pair.effort
        guidance = '取り組んできたことのどこに褒め言葉が返ってきたかを一緒に喜びます。'
    answers = source.get('current_answers') or ()
    if answers:
        detail['本人の説明'] = [[a['ai_question_context'], a['text']] for a in answers]
    system = ('あなたは聞き手のEmlisです。日記を書いた方に、話を聞いたあなたから、親しみのある敬語で語りかけてください。'
              '褒められたのは日記を書いた方です。あなたはその場にいません。相手の話を聞いて「〜だったんですね」と返す立場です。'
              + guidance + '喜びの大きさと時点を変えず、できたことと望んだことを区別します。評価、助言、性格の推測、質問や挨拶は加えません。'
              + ('本人の答えをつないで、何を大事にしているのか、その思いに言葉を添えてください。'
                 if rows else '一、二文で短く受け止めてください。'))
    return [{'role': 'system', 'content': system},
            {'role': 'user', 'content': json.dumps(detail, ensure_ascii=False)}]


def _next_wish(wish, draft):
    # Preserve who wants to do what. Do not turn a wish into advice.
    if not wish:
        return ''
    if line := _verified_wish(draft, wish):
        return line
    for end, possible in (('練習したい', '練習できる'), ('工夫したい', '工夫できる'), ('試したい', '試せる'), ('取りたい', '取れる'), ('撮りたい', '撮れる'),
                          ('置きたい', '置ける'), ('書きたい', '書ける'), ('弾きたい', '弾ける'),
                          ('伝えたい', '伝えられる'), ('話したい', '話せる'), ('終わりたい', '終われる'),
                          ('くしたい', 'くできる'), ('にしたい', 'にできる')):
        if wish.endswith(end):
            stem = wish[:-len(end)]
            return stem + possible + 'といいですね。'
    return f'「{wish}」というお気持ちも、Emlisに届きました。'


def _verified_wish(draft, wish):
    for line in _lines(draft):
        if re.fullmatch(r'(?:今は、?)?' + re.escape(wish)
                        + r'(?:と思っているんですね|と思っていらっしゃるんですね|のですね|んですね)', line):
            return line + '。'
    return ''


def _reflection_on_answer(pair, feature, event, feeling, judgement, draft):
    # A single answer names a reservation, not what the other person
    # noticed. Let that distinction change the follow-up itself.
    if not pair.event['work']:
        return ''
    acknowledgement = f'{event}のは、{feeling}んですね。'
    for line in _lines(draft):
        if re.fullmatch(re.escape(event) + r'(?:こと|の)(?:は|が)、?' + re.escape(feeling)
                        + r'(?:んですね|のですね|ですね)', line):
            acknowledgement = line + '。'
            break
    if pair.review_first:
        return (f'まだ{judgement}できないのは、{feature}だったんですね。'
                f'それでも{event}のは{feeling}というお話に、Emlisもうれしくなりました。')
    if feeling.startswith('少し'):
        return (f'{feature}にはまだ{judgement}できなくても、{event}のは{feeling}んですね。'
                'そのうれしさも大切にしたいです。')
    if feature in ('最初の一文', '書き出し', '最後の一文', '結論', '見出し'):
        return (acknowledgement + f'そのうれしさと一緒に、{feature}はまだ{judgement}できていないことも伝わってきました。')
    if feature in ('声の大きさ', 'リズム', 'テンポ', '音色', '音の強弱', '話す速さ'):
        return (acknowledgement + f'「{feature}」と聞いて、どこにまだ{judgement}できていないのか、'
                'Emlisにも伝わってきました。')
    if judgement == '納得':
        return (acknowledgement + f'そのうれしさと、{feature}にはまだ納得できないという気持ちを、'
                'どちらも大切にしたいです。')
    return acknowledgement + f'それでも{feature}にはまだ満足していないこと、Emlisにも伝わりました。'


def _personal_reply(pair, setting, feeling, rows, draft, past):
    undecided = bool(rows and rows[-1]['unclear'] and not rows[-1]['unclear'].startswith('特に'))
    rows = [row for row in rows if not row['unclear']]
    facts = {k: v for row in rows for k, v in row.groupdict().items() if v}
    aim = facts.get('aim', '')
    wish = _next_wish(facts.get('next'), draft)
    who = pair.who + 'に' if pair.who else ''
    work = pair.event['work']
    topic = work or re.split('が|は', pair.event['words'], maxsplit=1)[0]
    subject = _subject_in_context(topic, setting)
    context = past + ('今回は、' if past else '')
    if pair.review:
        feature = pair.review['part'] or facts.get('part')
        judgement = pair.review['judgement']
        event = subject + 'を' + who + '褒めてもらえた' if work else pair.description()
        if len(rows) == 1 and rows[0].re is _FOCUS and not undecided:
            if answer := _reflection_on_answer(pair, feature, event, feeling, judgement, draft):
                return context + answer
        received = event[:-1] + 'て、' + feeling
        if pair.review_first:
            aspect = f'{feature}には' if feature else 'ご自身では'
            body = f'{aspect}まだ{judgement}できないけれど、{event}のは{feeling}んですね。'
        elif not feature:
            if judgement == '満足':
                body = f'{event}のは{feeling}けれど、ご自身ではまだ満足していないんですね。'
            elif feeling.startswith('少し'):
                body = f'ご自身ではまだ納得しきれなくても、{event}のは{feeling}んですね。'
            elif feeling.endswith('かった'):
                body = f'{event}のは{feeling}けれど、ご自身ではまだ納得しきれないんですね。'
            else:
                body = f'{received}一方で、ご自身ではまだ納得できていないんですね。'
            if undecided:
                body += 'どこが気になるのかは、まだ言葉になっていなくても大丈夫です。'
            return context + body
        elif judgement == '満足':
            body = f'{received}けれど、{feature}にはまだ満足していないのですね。'
        elif feeling.startswith('少し'):
            body = f'{feature}にはまだ納得できていなくても、{event}のは{feeling}んですね。'
        elif feature in ('図の配置', '構成', '配色', '構図', '文字の大きさ', '色使い', '説明の順番', '話す順番'):
            body = f'{event}のは{feeling}けれど、{feature}にはまだ納得できていないんですね。'
        else:
            body = f'ご自身では{feature}にまだ納得できていないけれど、{event}のは{feeling}んですね。'
        if aim:
            if aim.endswith('ようにしたかった'):
                goal = aim.removesuffix('したかった')
                if facts.get('next') and not facts['next'].startswith(('次', '今', 'また')):
                    return context + body + goal + '、' + wish
                if facts.get('next') and facts['next'].startswith('次は') and wish.startswith('次は'):
                    return context + body + '次は、' + goal + '、' + wish[2:]
                body += f'{goal}と考えていたのですね。'
            elif aim.endswith(('てほしかった', 'でほしかった')):
                body += f'そこには、「{aim}」という願いがあったのですね。'
            elif wish and feature in ('書き出し', '説明の順番', '話す順番', '最初の一文'):
                body = (f'{event}のは{feeling}けれど、{feature}にはまだ{judgement}できていないんですね。'
                        f'ご自身としては、{aim}のですね。')
            elif topic == '写真' and aim.endswith('を残したかった'):
                body += f'写真に残したかったのは、{aim.removesuffix("を残したかった")}だったんですね。'
            else:
                body += f'「{aim}」という思いも、Emlisに伝わりました。'
        return context + body + wish

    # Put the setting before the effort. A label alone never tells us
    # how the piece of work was used or whether the goal was achieved.
    situation = {'仕事': 'お仕事で、', '学習': '勉強で、', '趣味': '趣味で、'}.get(setting, '')
    intro = context or situation
    if pair.route == 'effort_feedback':
        method = _plain(facts['method']) if facts.get('method') else ''
        feedback = f'{pair.subject()}と{who}言ってもらえた'
        spoken = ''
        by = re.escape(pair.who) + '(?:から|に)' if who else ''
        words = re.escape(pair.subject()) + 'と'
        for line in _lines(draft):
            if re.fullmatch(rf'(?:{by}{words}|{words}{by})言ってもらえた(?:なんて|のは|ことが)、?'
                            + re.escape(feeling) + r'(?:んですね|のですね|ですね)', line):
                spoken = line + '。'
                break
        if method and aim:
            body = _intention(aim, method, draft)
            if '何度も' in method and '何度も' in pair.effort:
                if method.endswith(('撮った', '撮り直した')) and pair.effort.endswith('撮り直した'):
                    body = _intention(aim, method.removesuffix('撮った') + '撮り直した' if method.endswith('撮った') else method, draft)
                    body += spoken or f'そうして{feedback}のは、{feeling}ですね。'
                else:
                    body += ((f'{pair.effort}んですね。' + spoken)
                             if spoken and '何度も' not in body else f'{pair.effort}あとに{feedback}のは、{feeling}ですね。')
            else:
                body += f'{pair.effort}{topic}について、{feedback}のは{feeling}んですね。'
        elif aim:
            body = f'{pair.effort}のは、{aim}からなんですね。' + (spoken or f'{feedback}のは{feeling}ですね。')
        else:
            body = f'{pair.effort}あとに、{feedback[:-1]}て、{feeling}んですね。'
            if not feeling.startswith('少し'):
                body += 'その言葉が返ってきたこと、Emlisもうれしいです。'
        return intro + body + wish

    subject = pair.effort + work
    if not rows:
        body = subject + 'を' + who + '褒めてもらえて、' + feeling + 'んですね。'
        if not feeling.startswith('少し'):
            if work in ('図', '写真', 'スライド', '作品', '絵', '資料', 'ポスター'):
                body += f'そこまで手をかけた{work}を見てもらえたこと、Emlisもうれしいです。'
            else:
                body += '取り組んできたことに、そんな言葉が返ってきてうれしいです。'
        return intro + body
    detail = _detail(rows[0])
    if rows[0]['words']:
        body = f'{subject}について、{who}{detail}と言ってもらえて、{feeling}んですね。'
    else:
        body = f'{subject}の{detail}を{who}褒めてもらえて、{feeling}んですね。'
    if aim:
        if aim.endswith('ようにしたかった') and not rows[0]['words']:
            goal = aim.removesuffix('したかった')
            body = (f'{goal}と、{work}を{pair.effort}んですね。'
                    f'その{detail}を{who}褒めてもらえて、{feeling}ことが伝わってきます。')
        else:
            body += f'「{aim}」という思いで取り組んだところに、目を留めてもらえたのですね。'
    elif not feeling.startswith('少し'):
        body += 'そこに目を留めてもらえたことが、Emlisもうれしいです。'
    return intro + body + wish


def _subject_in_context(work, setting):
    if setting == '仕事':
        return 'お仕事の' + work
    if setting == '学習':
        if work in ('発表', 'プレゼン', 'スピーチ', '演奏'):
            return '勉強の場での' + work
    if setting == '趣味':
        return '趣味の' + work
    return work
