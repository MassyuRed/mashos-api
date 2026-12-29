"""Anticipation before a first day or a performance.

Keep the concern apart from the hope. A step the person wants to take is
not a report of what they have done, and neither implies a successful outcome.
"""
from __future__ import annotations

import json
import re
from typing import NamedTuple

_WHEN = r'明日|あした|明後日|あさって|今夜|週末|今週末|来週|来月|今度の[月火水木金土日]曜日|来週の[月火水木金土日]曜日'
_EVENT = re.compile(
    rf'(?P<when>{_WHEN})(?P<from>から|に|は)?[、，,]?\s*(?P<first>初めての?)?'
    r'(?P<topic>(?:新しい)?(?:仕事|バイト|アルバイト|一人暮らし|ひとり暮らし|習い事|英会話|授業|生活|部活|研修|レッスン|勉強|実習|学校))'
    r'(?P<start>を始める|を始めます|が始まる|が始まります)?|'
    rf'(?P<date>{_WHEN})(?P<particle>から|に|は)?[、，,]?\s*(?P<first_time>初めての?)?'
    r'(?P<occasion>(?:新しい)?(?:クラス|職場|学校)|(?:発表|演奏|プレゼン|登壇|出勤|出社|面接|試合)(?:を?する|を?します)?|'
    r'(?:発表会|演奏会|ライブ|大会|試合|コンクール)(?:に出る|に出ます)?|初日|本番|入学式|入社式|面接試験)(?P<work>で働く|で働きます)?')
_GRADE = {'weak': '少し', 'medium': '', 'strong': 'とても'}
_LEVEL = r'(?P<degree>少し|ちょっと|すごく|とても)?'
_SPLIT = re.compile(r'(?:(?:だ)?(?:けど|けれども?)|(?:[。．.!！]\s*|\n+)(?:でも|だけど|ただ|けど|けれども?)?)[、，,]?\s*')
_CONCERN = (
    r'(?:(?:新しい)?(?:仕事|授業|練習|勉強|話|みんな)に)?(?:ちゃんと|うまく|上手く)?ついていけるか|'
    r'(?:(?:新しい)?(?:環境|職場|学校|クラス|みんな|生活)に)?(?:ちゃんと|うまく)?(?:なじめる|馴染める|慣れる)か|'
    r'(?:(?:職場の人(?:たち)?|同僚|先輩|みんな|友達|クラスの人|周りの人)と|(?:英語|人前)で)?'
    r'(?:ちゃんと|うまく|上手く)?(?:話せる|やっていける|仲良くなれる|伝えられる)か|'
    r'(?:新しい)?(?:仕事を|名前を|手順を)(?:ちゃんと|早く|全部)?覚えられるか|'
    r'(?:一人で|自分で|最後まで|ちゃんと|うまく|無事に|時間内に)?'
    r'(?:家事ができる|やっていける|発表できる|話せる|演奏できる|歌える|弾ける|走れる|続けられる|'
    r'友達ができる|質問に答えられる|間に合う|起きられる|できる|やりきれる|終えられる|伝わる)か|'
    r'(?:途中で|本番で)?(?:歌詞を忘れ|間違え|失敗し|言葉に詰まら|頭が真っ白になら|迷惑をかけ|遅刻し)ないか')
_CAUSE = r'(?:人前で話す|人前で歌う|発表する|演奏する|一人で暮らす|働く|参加する)のが初めて|初めて|練習が足りない|準備が間に合っていない'
_HOPE = (
    r'(?:(?:新しい|好きな|自分の)?(?:仕事|こと|曲|技術|勉強|英語)を(?:覚える|学べる|学ぶ|始める|試せる|弾ける|する|できる)|'
    r'(?:新しい人|いろんな人|友達|仲間|みんな)に(?:会える|出会える)|(?:友達|仲間)ができる|'
    r'自分のペースで(?:暮らせる|できる|生活できる|過ごせる)|(?:英語で|人前で)?話せるようになる|'
    r'(?:初めて)?(?:自分で)?お金を稼げる|(?:自分の)?(?:研究|考え|提案|作品|成果)を(?:伝えられる|発表できる|見てもらえる|聞いてもらえる)|'
    r'(?:家族|友達|みんな|両親)に(?:歌を|演奏を|作品を)?(?:見て|聞いて|聴いて)もらえる|'
    r'(?:初めて|一人で|みんなと|友達と)?(?:演奏できる|歌える|話せる|働ける|挑戦できる|旅行できる|暮らせる|勉強できる))')
_JOY = re.compile(rf'(?:(?P<hope>{_HOPE})(?:のが|ことが))?{_LEVEL}楽しみ(?:です)?')
_FEAR = re.compile(rf'(?:(?P<focus>{_CONCERN})(?:どうか)?(?:が)?[、，,]?)?{_LEVEL}(?P<word>心配|不安|緊張(?:してる|している|しています)?)(?:です)?')
_WORRY = re.compile(rf'(?:(?P<focus>{_CONCERN})(?:どうか)?(?:が)?(?:不安|心配)?|(?P<cause>{_CAUSE})(?:だ)?(?:から|ので)?)(?:です)?')
_WISH = re.compile(rf'(?:(?P<hope>{_HOPE})(?:こと|の)?|(?P<long>(?:ずっと|前から)やりたかった(?:こと|仕事|習い事|勉強|曲))(?:だ)?(?:から|ので)?)(?:です)?')
_STEP = re.compile(
    r'(?P<want>(?:まずは|最初は|今夜は?|明日は?|当日は?|今日は?|今から|毎日|前日までに)?、?'
    r'(?:もう一度|もう一回|少しずつ|自分から|自分で|先に|声に出して|一度通して|一人で|早めに)?'
    r'(?:(?:笑顔で)?(?:挨拶し|あいさつし|話しかけ|声をかけ)|練習し|準備し|ご飯を作り|'
    r'(?:持ち物|歌詞|道順|流れ|時間|場所|資料|手順)を確認し|質問を書き出し|寝|休み|復習し)たい)(?:です)?|'
    r'(?P<done>(?:昨日|今朝|今日|さっき|もう|先に|一度|一度通して|声に出して|何度か)?'
    r'(?:(?:持ち物|歌詞|道順|流れ|時間|場所|資料|手順)(?:を|は)(?:もう)?確認し|(?:想定される)?質問を書き出し|'
    r'練習し|準備し|復習し|荷造りし|下見し)(?:た|ました))|'
    r'(?P<yet>まだ(?:何も)?準備して(?:いません|いない|ない))')
_UNKNOWN = re.compile(r'(?:今は|まだ)?(?:よく|うまく)?(?:わからない|分からない|わかりません|分かりません|言えません|言えない|決めていない|決めていません|特にありません)')


class Event(NamedTuple):
    when: str
    name: str
    feelings: dict
    focus: str
    hope: str


def parts(memo, action):
    if not action:
        pair = re.split(r'[。．.]\s*|\n+', memo, maxsplit=1)
        if len(pair) == 2 and _EVENT.fullmatch(pair[0]):
            return pair[1], pair[0]
    return memo, action


def parse(memo, action):
    if len(memo) > 160 or len(action) > 90:
        return None
    memo, action = parts(memo, action)
    event = _EVENT.fullmatch(action)
    states = _SPLIT.split(memo)
    if not event or len(states) != 2:
        return None
    if event['work'] and not event['occasion'].endswith('職場'):
        return None
    when = event['when'] or event['date']
    if (event['from'] or event['particle']) == 'から':
        when += 'から'
    first = event['first'] or event['first_time']
    name = event['topic'] or re.sub(r'を?(?:します|する)$|に出(?:る|ます)$', '', event['occasion'])
    if first:
        name = '初めての' + name
    feelings = {}
    for part in states:
        if joy := _JOY.fullmatch(part):
            feelings['喜び'] = joy
        elif fear := _FEAR.fullmatch(part):
            feelings['不安'] = fear
    if len(feelings) == 2:
        return Event(when, name, feelings, feelings['不安']['focus'] or '', feelings['喜び']['hope'] or '')


def _fields(current):
    return parts((current.get('memo') or '').strip().rstrip('。．.！!'), (current.get('memo_action') or '').strip().rstrip('。．.！!'))


def read(current):
    item = parse(*_fields(current))
    if not item:
        return None
    grades = {e.get('type'): e.get('strength') for e in current.get('emotion_details') or ()}
    if (list(grades) != current.get('emotions') or len(current['emotion_details']) != 2
            or set(grades) != set(item.feelings)):
        return None
    for label, grade in grades.items():
        stated = item.feelings[label]['degree']
        if grade not in _GRADE or (stated and grade != ('weak' if stated in ('少し', 'ちょっと') else 'strong')):
            return None
    return item


def _title(item, current=None):
    cats = set((current or {}).get('category') or ()) - {'人間関係'}
    setting = {('仕事',): '仕事で', ('趣味',): '趣味の活動で', ('学習',): '学びの場で'}.get(tuple(cats), '')
    if setting and item.name.endswith(('発表', 'プレゼン', '演奏', '発表会')):
        return item.when + '、' + setting + 'の' + item.name
    if item.name.startswith('初めての'):
        return item.when + '、' + item.name
    return item.when + 'の' + item.name


def _next(item, replies):
    if len(replies) >= 3 or any(r.re is _UNKNOWN or r.re is _STEP for r in replies):
        return None
    if not item.focus and not any(r.re is _WORRY for r in replies):
        return _WORRY
    if not item.hope and not any(r.re is _WISH for r in replies):
        return _WISH
    return _STEP


def _question(item, replies):
    stage = _next(item, replies)
    topic = '' if replies else _title(item) + 'を前に、'
    if stage is _WORRY:
        if item.feelings['不安']['word'].startswith('緊張'):
            return ('' if replies else _title(item) + 'では、') + 'どんな場面を思い浮かべると緊張しますか？'
        return topic + 'どんなことが気がかりですか？'
    if stage is _WISH:
        return ('' if replies else _title(item) + 'で、') + 'どんなことを楽しみにしていますか？'
    if stage is _STEP:
        if (item.name.endswith(('仕事', '職場', 'クラス', 'アルバイト', 'バイト', '学校'))
                and (item.when.endswith('から') or item.name.startswith(('初めての', '新しい')))):
            return '初日にしてみたいことや、もう準備したことはありますか？'
        if item.name.endswith(('ライブ', '発表', '演奏', '本番', '発表会', '演奏会', '試合')):
            return '本番に向けて、もう試したことや、これから試したいことはありますか？'
        return 'すでに始めた準備や、これからやってみたいことはありますか？'


def experience(memo, action):
    from .emlis_question import OpenExperience
    item = parse(memo, action)
    if not item or (item.focus and item.hope):
        return None
    return OpenExperience(_question(item, []), _title(item) + 'を控えているんですね。', action, memo,
                          pending=True, reflection='mixed_relief', task_verb='upcoming')


def rows(scene, answers):
    item = parse(scene.feeling, scene.subject)
    if not item or not 1 <= len(answers) <= 3:
        return None
    replies = []
    for raw in answers:
        stage = _next(item, replies)
        if not stage:
            return None
        phrase = raw.strip().rstrip('。．.！!')
        answer = _UNKNOWN.fullmatch(phrase) or stage.fullmatch(phrase)
        if not answer:
            return None
        replies.append(answer)
    return replies


def prompt(scene, replies):
    item = parse(scene.feeling, scene.subject)
    if item and replies and (question := _question(item, replies)):
        return ('pending_wish' if len(replies) == 1 else 'pending_priority'), question


def _material(source):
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
    history = ''
    prior = source.get('past_user_records') or []
    if prior:
        if len(prior) != 1 or any(prior[0].get(k) for k in ('answers', 'interpretation_corrections', 'user_frame_feedback')):
            return None
        old = prior[0].get('original') or {}
        previous = read(old)
        if (not previous or not current.get('category') or current['category'] != old.get('category')
                or previous.name != item.name or not previous.focus):
            return None
        history = f'以前、{item.name}を前に、{previous.focus}を気にしていましたね。'
    facts = {'focus': item.focus, 'hope': item.hope}
    for r in replies:
        if r.re is _UNKNOWN:
            facts['unknown'] = r[0]
        else:
            facts.update((k, v) for k, v in r.groupdict().items() if v)
    grade = {e['type']: _GRADE[e['strength']] for e in current['emotion_details']}
    return item, _title(item, current), facts, grade, history


def messages(source):
    data = _material(source)
    if not data:
        return None
    item, title, facts, grade, history = data
    body = history + _observation(item, title, facts, grade) + _follow(facts)
    system = ('日記の書き手にEmlisから返す短いお返事です。話し言葉の敬語を保ち、'
              '読点や文末を整えてください。自然なところはそのまま残します。気持ちの強さと対象、'
              'これからの希望と済ませた準備を変えず、説明、挨拶、評価、質問を加えず本文だけを返します。')
    return [{'role': 'system', 'content': system},
            {'role': 'user', 'content': json.dumps({'下書き': body}, ensure_ascii=False)}]


def _follow(facts):
    if done := facts.get('done'):
        action = done.removesuffix('ました').removesuffix('た')
        if '質問に答え' in facts['focus'] and action.endswith('質問を書き出し'):
            return f'{action}て、受け答えの準備をしたんですね。'
        if action.endswith('練習し') and '最後まで' in facts['focus'] and '通して' in action:
            return '本番を前に、' + action + 'てみたんですね。'
        return action + 'たんですね。'
    if yet := facts.get('yet'):
        return '準備はまだ' + ('何も' if '何も' in yet else '') + 'していないんですね。'
    if wish := facts.get('want'):
        if wish.endswith(('挨拶したい', 'あいさつしたい')) and facts['focus'].endswith('話せるか'):
            intro = wish.removesuffix('挨拶したい').removesuffix('あいさつしたい').removesuffix('自分から')
            return intro + ('ご自身からの' if '自分から' in wish else '') + '挨拶が、話すきっかけになるといいですね。'
        if wish.endswith('練習したい') and '声に出して' in wish and facts.get('cause') == '人前で話すのが初めて':
            return wish.removesuffix('練習したい') + '練習しながら、話しやすい言葉が見つかるといいですね。'
        if wish.endswith('ご飯を作りたい') and '家事' in facts['focus']:
            return '家事の中でも、' + wish.removesuffix('たい') + 'たいんですね。'
        if wish.endswith('歌詞を確認したい') and '歌詞' in facts['focus']:
            return wish.removesuffix('したい') + 'する時間が取れるといいですね。'
        for ending, aim in (('挨拶したい', '挨拶できる'), ('話しかけたい', '話しかけられる'), ('作りたい', '作れる'),
                            ('確認したい', '確認できる'), ('練習したい', '練習できる'), ('声をかけたい', '声をかけられる')):
            if wish.endswith(ending):
                return wish[:-len(ending)] + aim + 'といいですね。'
        return wish + 'と思っているんですね。'
    return ''


def _observation(item, title, facts, grade):
    joy = grade['喜び'] + '楽しみ'
    tension = item.feelings['不安']['word'].startswith('緊張')
    fear = grade['不安'] + ('緊張' if tension else item.feelings['不安']['word'])
    focus, hope = facts['focus'], facts['hope']
    cause, long = facts.get('cause'), facts.get('long')
    first = next(iter(item.feelings))
    opening = title + '、'
    if 'での初めての' in title:
        event = title.replace('での初めての', 'で初めての')
        opening = event + 'ですね。'
    elif title == item.when + '、' + item.name:
        opening = title + 'ですね。'
    if not (hope or focus or cause or long):
        if '言え' in facts.get('unknown', '') and not tension:
            return (opening + f'{joy}だけれど、{fear}でもあるんですね。'
                    '何が気がかりなのか、今はまだ言葉にしにくいんですね。')
        if tension and first == '不安':
            return opening + f'{fear}しながらも、{grade["喜び"]}楽しみにしているんですね。'
        if tension:
            return opening + f'{grade["喜び"]}楽しみにしながらも、{fear}しているんですね。'
        if first == '不安':
            return f'{title}、{fear}だけれど、{joy}でもあるんですね。'
        if item.name == '新しい職場' and item.when.endswith('から'):
            return f'{item.when}新しい職場ですね。{grade["喜び"]}楽しみにしながらも、{fear}を感じているんですね。'
        if item.name.endswith(('習い事', '部活', 'レッスン')) and grade['不安'] == '少し':
            return f'{title}を{grade["喜び"]}楽しみにしつつ、{fear}も感じているんですね。'
        if grade['不安'] == '少し':
            return opening + f'{joy}だけど、{fear}でもあるんですね。'
        return opening + f'{grade["喜び"]}楽しみにしつつ、{fear}なこともあるんですね。'
    if hope:
        joy = hope + 'のが' + joy
    if long:
        joy = long + 'だけに、' + joy
    if cause:
        concern = cause + ('なので、' if cause.endswith('初めて') else 'ので、') + fear
    elif focus:
        concern = focus + ('と思うと、' if tension else 'が') + fear
    else:
        concern = fear
    if cause and '初めて' in item.name and cause.endswith('のが初めて'):
        # Mention the first occasion once, not as two independent firsts.
        opening = title.replace('初めての', '') + 'ですね。'
        if tension and hope:
            return opening + f'{cause}で{fear}する中でも、{joy}なんですね。'
    if long and long.endswith('仕事') and item.name.endswith('仕事') and focus and not tension and item.when.endswith('から'):
        return (f'{item.when}、{long}が始まるんですね。{grade["喜び"]}楽しみだけれど、'
                f'{focus}は{fear}でもあるんですね。')
    if hope and hope.startswith(item.name + 'を') and item.when.endswith('から'):
        opening = item.when + '、'
    if first == '不安' or cause:
        if tension and focus and facts.get('done', '').endswith(('練習した', '練習しました')) and '通して' in facts['done'] and '最後まで' in focus:
            return opening + f'{focus}と思うと{fear}しますが、{joy}でもあるんですね。'
        bridge = 'している' if tension else 'な'
        if not hope and not long:
            return opening + f'{concern}{"しています" if tension else "です"}が、{joy}な気持ちもあるんですね。'
        return opening + f'{concern}{bridge}一方で、{joy}なんですね。'
    if tension:
        return opening + f'{joy}だけれど、{concern}するんですね。'
    if hope and focus and item.name.endswith(('ライブ', '演奏', '発表会')):
        return opening + f'{joy}だけれど、{focus}は{fear}でもあるんですね。'
    if focus and not hope and not long:
        if focus.startswith('仕事に') and title.endswith('仕事'):
            focus = focus.removeprefix('仕事に')
        if '分か' in facts.get('unknown', '') or 'わか' in facts.get('unknown', ''):
            return opening + f'何が楽しみかはまだはっきりしなくても、{joy}な気持ちがあるんですね。{focus}は{fear}でもあるんですね。'
        if item.name == '新しい職場' and item.when.endswith('から'):
            return f'{item.when}新しい職場ですね。{joy}だけれど、{focus}と思うと{fear}なんですね。'
        if grade['喜び'] == 'とても':
            return opening + f'{joy}なんですね。{focus}は、{fear}でもあるんですね。'
        return opening + f'{joy}だけれど、{focus}は{fear}なんですね。'
    if focus and item.name.endswith('職場') and hope.startswith('新しい人に'):
        return f'{title}で{joy}なんですね。{focus}は{fear}でもあるんですね。'
    return opening + f'{joy}な一方で、{concern}なんですね。'


def receive(source, draft):
    data = _material(source)
    if not data:
        return None
    item, title, facts, grade, history = data
    body = _observation(item, title, facts, grade)
    follow = _follow(facts)
    expected = history + body + follow
    # Allow punctuation and spoken honorific endings, not an invented
    # achievement, a missing qualification or a new emotional cause.
    def reading(text):
        return re.sub(r'[、\s]', '', text).replace('のですね。', 'んですね。').replace(
            'といいなと思います。', 'といいですね。').replace('けれど', 'けど')

    if (draft and reading(draft) == reading(expected) and not re.search(r'(?:^|[。、])、|、。|[\r\n\t ]', draft.strip())):
        return draft.strip()
    return expected


def chart(current, reply, comparison, score):
    item = read(current)
    if not item or comparison.get('previous_day_id'):
        return None
    grades = {e['type']: e['strength'] for e in current['emotion_details']}
    if grades != comparison['current'] or not comparison['previous'].keys() <= grades.keys():
        return None
    changes = []
    for label in item.feelings:
        old = comparison['previous'].get(label)
        if old in score and old != grades[label]:
            changes.append(label + ('は大きく' if score[grades[label]] > score[old] else 'は小さく'))
    if changes:
        when = 'この日、先に書いたとき' if comparison['same_day'] else '前日'
        return reply + '\n\n' + when + 'と比べて、今回は' + '、'.join(changes) + 'なっています。'
