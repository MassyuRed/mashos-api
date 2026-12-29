"""A choice to stay away can bring both relief and a sense of loss.

Keep the choice, the reasons given for each feeling, and future wishes
separate. Declining says nothing about who else went or what they thought.
"""
from __future__ import annotations

import json
import re
from typing import NamedTuple

from .spoken_words import _PERSON, _person

_ACTIVITY = (r'食事会|食事|ご飯|ランチ|夕食|飲み会|懇親会|送別会|歓迎会|お茶|集まり|同窓会|旅行|'
             r'練習|練習会|イベント|勉強会|交流会|発表会|演奏会|打ち上げ|映画|ライブ|遊び|キャンプ|試合|会議')
_INVITE = re.compile(
    rf'(?:私(?:は|が)、?)?(?:今(?:回|日)は?、?)?(?:'
    rf'(?:(?P<by>{_PERSON})(?:から)?の)?(?:(?P<occasion>{_ACTIVITY})の)?(?:お)?誘いを断(?:った|りました)|'
    rf'(?P<who>{_PERSON})(?:との(?P<plan>{_ACTIVITY})を|に(?:(?P<topic>{_ACTIVITY})に)?誘われた(?:けど|けれど|が)、?(?:今回は)?)断(?:った|りました)|'
    rf'(?P<other>{_ACTIVITY})を(?P<absent>欠席し|休ん|休み|休むことにし|欠席することにし)(?P<end>た|だ|ました))')
_SPLIT = re.compile(r'(?:けど|けれども?|[。．.]\s*(?:でも|ただ|だけど|けど|けれども?)?)[、，,]?\s*')
_RELIEF = '平穏'
_LOSS = '悲しみ'
_DEGREE = {'weak': '少し', 'medium': '', 'strong': 'とても'}
_TERM = re.compile(r'(?P<degree>少し|ちょっと|すごく|とても)?(?:(?P<calm>ほっと|ホッと|安心)(?:した|しました|してる|している|しています)|'
                   r'(?P<sad>寂し|さみし|さびし|淋し)(?:い|かった|くなった))(?:です)?')
# Only known first-person clauses. "My sister can rest" is not "I can rest".
_WHEN = r'(?:(?:今夜|今日|明日|週末|次|来週|今度|次回|今|今晩)(?:には|は|に)?、?)?'
_COMPANY = rf'(?:(?:{_PERSON}|みんな|仲間|皆)(?:と|に))?'
_CALM_CAUSE = (rf'{_WHEN}(?:(?:家で|自宅で|一人で|ひとりで)?(?:ゆっくり|少し|のんびり)?(?:休める|眠れる|過ごせる)|'
               r'(?:自分|一人|ひとり|家族と過ごす|練習|勉強)の時間が(?:取れる|とれる|できる)|'
               r'(?:明日|試験|仕事|発表|旅行)の準備ができる|(?:早く|早めに)?(?:帰れる|寝られる)|'
               r'(?:ゆっくり)?休めた|早く帰れた|無理(?:をしなくて|せずに)済む|出費を抑えられる|気を遣わずに済む|予定が空いた|疲れていた)')
_SAD_CAUSE = (rf'{_WHEN}(?:久しぶりに)?{_COMPANY}(?:久しぶりに|一緒に|ゆっくり|もっと)?'
              r'(?:会いたかった|会えない|会えなかった|話せない|話せなかった|話したかった|相談したかった|'
              r'過ごしたかった|参加したかった|行きたかった|練習したかった|演奏したかった|遊びたかった|'
              r'食事をしたかった|会えるのを楽しみにしていた|楽しみにしていた|(?:相談|話)したいことがあった)')
_REASON = {_RELIEF: re.compile(_CALM_CAUSE), _LOSS: re.compile(_SAD_CAUSE)}
_NEXT = re.compile(rf'{_WHEN}(?:また|改めて)?(?:こちらから|自分から)?{_COMPANY}(?:一緒に|ゆっくり|改めて|また|別の日に|お昼に)?'
                   rf'(?:(?:次の)?(?:{_ACTIVITY})(?:に|には|を))?(?:電話し|連絡し|誘い|会い|話し|練習し|行き|'
                   r'過ごし|参加し|遊び|ご飯を食べ|休み|出かけ|演奏し|相談し)たい')
_UNKNOWN = re.compile(r'(?:今は|まだ)?(?:よく)?(?:わからない|分からない|わかりません|分かりません|決めていません|決めていない|特にありません)')
_LINKS = {'会えなくて': '会えない', '話せなくて': '話せない', '休めて': '休めた',
          'ゆっくり休めて': 'ゆっくり休めた', '早く帰れて': '早く帰れた'}


class Occasion(NamedTuple):
    event: str
    order: tuple
    feelings: dict
    reasons: dict


class Answer(NamedTuple):
    reasons: dict
    wish: str = ''
    unknown: bool = False

    def start(self):
        # The revision reader uses the offset of a match in the raw
        # answer. This path accepts whole answers only, never a correction.
        return 0


def _person_in(text):
    return re.sub(rf'({_PERSON})(?=と|に)', lambda m: _person(m[1]), text)


def _occasion(action):
    m = _INVITE.fullmatch(action)
    if not m:
        return ''
    if m['other'] and (m['absent'] + m['end']) not in (
            '欠席した', '欠席しました', '休んだ', '休みました', '休むことにした',
            '休むことにしました', '欠席することにした', '欠席することにしました'):
        return ''
    text = re.sub(r'^私(?:は|が)、?', '', action)
    text = re.sub(r'^(今日|今回)は?、?', r'\1は、', text)
    if m['by'] or m['who']:
        by = m['by'] or m['who']
        text = text.replace(by, _person(by), 1)
    if m['who'] and not m['plan']:
        prefix = text.split(_person(m['who']), 1)[0]
        if not prefix and '今回は' in text:
            prefix = '今回は'
        topic = (m['topic'] or '') + ('の' if m['topic'] else '')
        return prefix + _person(m['who']) + 'からの' + topic + '誘いを断った'
    return (text.replace('断りました', '断った').replace('休みました', '休んだ')
            .replace('しました', 'した'))


def _cause(label, phrase):
    return phrase if _REASON[label].fullmatch(phrase) else ''


def _state(part):
    # Reconstruct only the link that the writer made explicitly.
    m = _TERM.search(part)
    if not m or m.end() != len(part):
        return None
    label = _RELIEF if m['calm'] else _LOSS
    prefix = part[:m.start()].rstrip('、，,')
    reason = ''
    if prefix:
        if prefix in _LINKS:
            reason = _cause(label, _LINKS[prefix])
        else:
            root = re.fullmatch(r'(.+?)(?:ので|から|のが|ことに)', prefix)
            if root:
                reason = _cause(label, root[1])
        if not reason:
            return None
    return label, m, reason


def parse(memo, action):
    event = _occasion(action)
    if not event or len(memo) > 140:
        return None
    parts = _SPLIT.split(memo)
    if len(parts) != 2:
        return None
    feelings, reasons = {}, {}
    for part in parts:
        found = _state(part)
        if not found:
            return None
        label, state, reason = found
        if label in feelings:
            return None
        feelings[label] = state
        if reason:
            reasons[label] = reason
    return Occasion(event, tuple(feelings), feelings, reasons)


def read(current):
    memo = (current.get('memo') or '').strip().rstrip('。．.！!')
    action = (current.get('memo_action') or '').strip().rstrip('。．.')
    scene = parse(memo, action)
    if not scene:
        return None
    grades = {e.get('type'): e.get('strength') for e in current.get('emotion_details') or ()}
    if (list(grades) != current.get('emotions') or len(current['emotion_details']) != 2
            or set(grades) != set(scene.order)):
        return None
    for label, grade in grades.items():
        stated = scene.feelings[label]['degree']
        if grade not in _DEGREE or (stated and grade != ('weak' if stated in ('少し', 'ちょっと') else 'strong')):
            return None
    return scene


def _remaining(item, replies):
    known = dict(item.reasons)
    for answer in replies:
        known.update(answer.reasons)
    return [label for label in item.order if label not in known], known


def _ask(item, label, first):
    if label == _LOSS:
        text = 'どんなことを思うと寂しくなりますか？'
        if item.feelings[label][0].endswith(('かった', 'かったです', 'なった', 'なったです')):
            text = 'どんなところに寂しさを感じましたか？'
    elif item.feelings[_RELIEF]['calm'] == '安心':
        text = 'どんなことに安心しましたか？'
    else:
        text = 'どんなことにほっとしましたか？'
    if not first:
        return text
    return item.event.removeprefix('今回は').lstrip('、') + 'とき、' + text


def experience(memo, action):
    from .emlis_question import OpenExperience
    item = parse(memo, action)
    if not item:
        return None
    missing, _ = _remaining(item, ())
    if not missing:
        return None
    return OpenExperience(_ask(item, missing[0], True), item.event + 'んですね。', action, memo,
                          pending=True, reflection='mixed_relief', task_verb='declined_invitation')


def rows(scene, answers):
    item = parse(scene.feeling, scene.subject)
    if not item or not 1 <= len(answers) <= 3:
        return None
    result = []
    for raw in answers:
        if result and (result[-1].unknown or result[-1].wish):
            return None
        missing, known = _remaining(item, result)
        phrase = raw.strip().rstrip('。．.！!').removesuffix('です')
        if _UNKNOWN.fullmatch(phrase):
            result.append(Answer({}, unknown=True))
        elif not missing:
            if (not _NEXT.fullmatch(phrase)
                    or re.search(rf'(?:{_PERSON}|みんな|皆|仲間)に(?:一緒に|また)?(?:休み|参加し|行き|過ごし|練習し|出かけ|演奏し|遊び)たい$', phrase)):
                return None
            result.append(Answer({}, wish=phrase))
        else:
            parts = _SPLIT.split(phrase)
            if len(parts) > len(missing):
                return None
            binding = {}
            for i, part in enumerate(parts):
                label = missing[i]
                named = _state(part)
                if named and named[0] == label and named[2]:
                    reason = named[2]
                elif i == 0:
                    reason = _cause(label, re.sub(r'(?:から|ので|ん)?(?:です)?$', '', part))
                else:
                    return None
                if not reason or reason in known.values():
                    return None
                binding[label] = reason
            result.append(Answer(binding))
    return result


def joined_reasons(scene, answers, spans):
    # Retain both first-person reasons in an answer such as
    # 休めるから。でも、友達に会いたかったから寂しいです。
    if not scene or scene.task_verb != 'declined_invitation' or len(answers) != 1:
        return False
    reply = rows(scene, answers)
    if not reply or len(reply[0].reasons) != 2:
        return False
    text = answers[0].strip().rstrip('。．.！!')
    parts = _SPLIT.split(text)
    if len(parts) != 2 or text != parts[0] + '。でも、' + parts[1]:
        return False
    pieces = [s.raw_text for s in spans]
    return pieces in ([parts[0], 'でも', parts[1]], [parts[0], 'でも、' + parts[1]])


def prompt(scene, replies):
    item = parse(scene.feeling, scene.subject)
    if not item or not replies or replies[-1].unknown or replies[-1].wish:
        return None
    missing, reasons = _remaining(item, replies)
    kind = 'pending_wish' if len(replies) == 1 else 'pending_priority'
    if missing:
        return kind, _ask(item, missing[0], False)
    loss = reasons[_LOSS]
    if '練習' in loss:
        question = 'これからの練習について、今はどうしたいですか？'
    elif '相談' in loss or '話したいこと' in loss:
        question = '相談したかったことについて、これからどうしたいですか？' if '相談' in loss else '話したかったことについて、これからどうしたいですか？'
    elif '話' in loss:
        question = '話す機会があるとしたら、どんなときがいいですか？'
    elif '会' in loss:
        question = 'これから、どんなふうに会えたらうれしいですか？'
    else:
        question = '次に機会があったら、どうしたいですか？'
    return kind, question


def _setting(current):
    labels = current.get('category') or ()
    if isinstance(labels, (tuple, list)):
        where = [s for s in labels if s != '人間関係']
        if len(where) == 1 and where[0] in ('仕事', '学習', '趣味'):
            return where[0]
    return ''


def _context(item, setting):
    event = item.event
    if setting == '仕事' and not any(word in event for word in ('同僚', '部長', '上司', '店長')):
        if event.startswith(('お誘い', '誘い')):
            return 'お仕事での' + event
        return 'お仕事での' + event if event.startswith(('会議', '勉強会')) else event
    if setting == '趣味' and event.startswith(('練習', '集まり', 'お誘い', '誘い', 'イベント')):
        return '趣味の' + event
    if setting == '学習' and event.startswith(('練習', '集まり', 'お誘い', '誘い', 'イベント')):
        return '勉強の場での' + event
    return event


def _material(source):
    if any(source.get(k) for k in ('interpretation_corrections', 'prior_answers', 'user_frame_feedback', 'watashi_map_reception')):
        return None
    current = source.get('current') or {}
    item = read(current)
    if not item:
        return None
    from .spoken_words import _bound
    memo = current['memo'].strip().rstrip('。．.！!')
    action = current['memo_action'].strip().rstrip('。．.')
    answers = source.get('current_answers') or []
    replies = _bound((memo, action, '', '', answers), current) if answers else []
    if replies is None:
        return None
    word = {}
    for e in current['emotion_details']:
        label = e['type']
        m = item.feelings[label]
        if m['calm']:
            stem = '安心' if m['calm'] == '安心' else 'ほっと'
            term = stem + ('している' if 'して' in m[0] else 'した')
        else:
            term = '寂し' + ('かった' if 'かった' in m[0] else 'くなった' if 'くなった' in m[0] else 'い')
        word[label] = _DEGREE[e['strength']] + term
    prior = source.get('past_user_records') or []
    history = ''
    setting = _setting(current)
    if prior:
        if len(prior) != 1 or any(prior[0].get(k) for k in ('answers', 'interpretation_corrections', 'user_frame_feedback')):
            return None
        old = prior[0].get('original') or {}
        if setting and setting == _setting(old) and not item.event.startswith(('今回', '今日')):
            previous = read(old)
            if not previous or previous.event != item.event:
                return None
            if (previous.reasons.get(_RELIEF, '').endswith(('る', 'む'))
                    and not previous.reasons[_RELIEF].startswith(('今', '明日', '来週', '次', '週末')) and not previous.reasons.get(_LOSS)):
                history = f"以前も{item.event}とき、{previous.reasons[_RELIEF]}ことにほっとしていましたね。"
            elif not previous.reasons:
                history = f'前に{item.event}ときも、寂しさとほっとする気持ちの両方がありましたね。'
    return item, _context(item, setting), replies, word, history


def messages(source):
    data = _material(source)
    if not data:
        return None
    item, event, replies, word, history = data
    _, reasons = _remaining(item, replies)
    facts = {'今回の選択': event, '本人の気持ち': [word[k] for k in item.order]}
    for label, reason in reasons.items():
        facts[word[label] + '理由'] = reason
    if replies and replies[-1].wish:
        facts['今後の希望'] = replies[-1].wish
    if history:
        facts['以前の記録'] = history
    if replies and replies[-1].unknown:
        facts['本人の最後の返答'] = source['current_answers'][-1]['text']
    system = ('日記を書いた方に向けて、聞き手のEmlisとして敬語で返事だけを書きます。'
              '本人が選んだ行動を一度だけ具体的に入れ、二つの気持ちを強さや時点も含めて一つの話として返してください。'
              '断ったのは本人です。「断られた」と敬語にしません。「休める」は「休めた」と区別します。'
              '推測、挨拶、評価、教訓、質問や「受け止めます」「大切にします」といった決まり文句は省きます。')
    if replies:
        system += ('説明された理由を、それぞれの気持ちに結び付けてください。'
                   '分からないときは理由を補いません。今後の希望を本人が書いた場合だけ、その願いに言葉を添えてください。')
    else:
        system += '今回のことだけを短く一文か二文で。'
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': json.dumps(facts, ensure_ascii=False)}]


def _hope(wish, draft):
    wish = _person_in(wish)
    for ending, possible in (('会いたい', '会える'), ('誘いたい', '誘える'),
                             ('遊びたい', '遊べる'), ('過ごしたい', '過ごせる'),
                             ('演奏したい', '演奏できる'), ('食べたい', '食べられる'),
                             ('連絡したい', '連絡できる'), ('電話したい', '電話できる'), ('話したい', '話せる'),
                             ('参加したい', '参加できる'), ('行きたい', '行ける'),
                             ('練習したい', '練習できる'), ('休みたい', '休める'),
                             ('出かけたい', '出かけられる'), ('相談したい', '相談できる')):
        if wish.endswith(ending):
            aim = wish[:-len(ending)] + possible
            for line in (draft or '').split('。'):
                if re.fullmatch(re.escape(aim) + r'(?:といいですね|といいなと思います|ように願っています)', line.strip()):
                    return line.strip() + '。'
            return aim + 'といいですね。'
    return wish + 'と思っているんですね。'


def _reason(reason, label):
    if not reason:
        return ''
    reason = _person_in(reason)
    if label == _LOSS:
        return reason + ('だけに、' if reason.endswith(('たかった', 'ていた', 'があった')) else 'のが')
    if reason.endswith(('る', 'む')):
        return reason + 'ことに'
    return reason + ('ことに' if reason.endswith(('休めた', '帰れた')) else 'ので、')


def _both(event, order, word, draft):
    first, second = order
    a, b = word[first], word[second]
    # Accept the model's own wording only with this event and both degrees.
    for line in (draft or '').split('。'):
        if re.fullmatch(re.escape(event) + r'とき、?' + re.escape(a)
                        + r'(?:けれど|一方で)、?' + re.escape(b) + r'(?:のですね|んですね)', line.strip()):
            return line.strip() + '。'
    if event.endswith(('休むことにした', '欠席することにした')) and (a, b) == ('ほっとした', '寂しい'):
        return f'{_connect(event)}、ほっとする気持ちと寂しさが重なったんですね。'
    if first == _RELIEF and a == '安心した' and b == '寂しい':
        return f'{event}とき、安心した気持ちの中に寂しさもあったんですね。'
    if first == _LOSS and a.endswith('かった'):
        return f'{_connect(event)}、{a}けれど、{b}んですね。'
    if first == _LOSS and a == '寂しい' and b == '少し安心した':
        return f'{_connect(event)}、寂しさを感じながらも、少し安心したんですね。'
    if first == _LOSS:
        return f'{event}ときは、{a}けれど、{b}気持ちもあったんですね。'
    if b.endswith('しい'):
        return f'{_connect(event)}、{a}けれど、{b[:-1]}くもあるんですね。'
    return f'{event}とき、{a}一方で、{b}んですね。'


def _connect(event):
    return event[:-1] + ('で' if event.endswith('だ') else 'て')


def receive(source, draft):
    data = _material(source)
    if not data:
        return None
    item, event, replies, word, history = data
    missing, reasons = _remaining(item, replies)
    first, second = item.order
    lead = history + ('今回は、' if history else '')
    if not reasons:
        body = _both(event, item.order, word, draft)
    else:
        a, b = [_reason(reasons.get(k), k) + word[k] for k in item.order]
        if first == _LOSS and reasons.get(first, '').endswith(('たかった', 'ていた', 'があった')):
            opening = _reason(reasons[first], first) + event + 'のは' + word[first]
            if reasons.get(second):
                if word[first].endswith('かった'):
                    body = f'{opening}んですね。{b}というお気持ちも伝わってきます。'
                else:
                    body = f'{opening}ですよね。それでも、{b}んですね。'
            else:
                body = f'{opening}けれど、{b}気持ちもあったんですね。'
        elif first == _RELIEF and not missing:
            if b.endswith('かった'):
                body = f'{_connect(event)}、{a}けれど、{b}んですね。'
            elif '練習' in event and '練習' in reasons[second]:
                body = f'{_connect(event)}、{a}んですね。それでも、{b}ですよね。'
            else:
                body = f'{_connect(event)}、{a}んですね。{b}ですよね。'
        elif (first == _RELIEF and reasons.get(first, '').endswith(('休める', '眠れる', '過ごせる', '取れる'))
              and b.endswith('しい') and replies and not replies[-1].unknown):
            # A reason for relief doesn't explain the sadness or the refusal.
            # Keep the new detail in the foreground without deciding for them.
            body = (f"{_connect(event)}、{reasons[first]}と思うと、{word[first]}んですね。"
                    f"それでも、{b}という気持ちも伝わってきます。")
        elif first == _RELIEF and reasons.get(first) and b.endswith('しい'):
            body = f'{_connect(event)}、{a}けれど、{b[:-1]}くもあるんですね。'
        else:
            body = f'{event}とき、{a}けれど、{b}んですね。'
    if replies and replies[-1].wish:
        wish = replies[-1].wish
        if '相談したいこと' in reasons.get(_LOSS, '') and re.fullmatch(_WHEN + '電話したい', wish):
            body += _person_in(wish[:-len('したい')]) + 'で、そのお話ができるといいですね。'
        else:
            body += _hope(wish, draft)
    elif replies and replies[-1].unknown:
        answer = source['current_answers'][-1]['text']
        if '決めて' in answer and not missing:
            body += 'これからどうするかは、まだ決めていないんですね。'
        elif '特に' not in answer and '決めて' not in answer:
            if missing:
                what = '寂しさの理由' if missing[0] == _LOSS else '何にほっとしたか'
            else:
                what = 'この先どうしたいか'
            body += what + 'は、まだはっきりしないのですね。'
    return lead + body


def chart(current, reply, comparison, score):
    item = read(current)
    if not item or comparison.get('previous_day_id'):
        return None
    grades = {e['type']: e['strength'] for e in current['emotion_details']}
    if grades != comparison['current'] or not comparison['previous'].keys() <= grades.keys():
        return None
    changes = []
    for label in item.order:
        old = comparison['previous'].get(label)
        if old not in score or old == grades[label]:
            continue
        term = '悲しみ' if label == _LOSS else '穏やかな気持ち'
        changes.append(term + ('は強く' if score[grades[label]] > score[old] else 'は弱く'))
    if changes:
        when = 'この日、先に書いたとき' if comparison['same_day'] else '前日'
        return reply + '\n\n' + when + 'に比べると、今回は' + '、'.join(changes) + 'なっています。'
