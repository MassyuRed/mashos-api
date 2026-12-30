"""Two reactions to a single ending. Each answer belongs to just one question."""
from __future__ import annotations

import json
import re

from . import personal_progress, upcoming_event, declined_invitation, asking_for_help, feeling_sequence, purchase_outlook, handover_feelings
from .observation_setting import _single_setting
from .spoken_words import _PERSON, _person, _bound

_EVENT = re.compile(
    rf'(?:(?:(?P<person>{_PERSON})との)?(?P<plan>約束|予定|食事|ランチ|旅行|会食|飲み会|打ち合わせ|面談|会議|発表会|練習|試合)'
    r'が(?P<change>なくな|中止にな|延期にな)(?:った|りました)|'
    r'(?P<end>(?:最後の|今学期の|今年の|今日の)?(?:発表|プレゼン|研究発表|発表会|授業|研修|実習|試験|練習|大会|'
    r'演奏会|公演|展示会|展覧会|イベント|プロジェクト|文化祭|学園祭|合宿|旅行|ライブ|試合|連載))が終わ(?:った|りました))')
_STATE = re.compile(r'(?P<level>少し|ちょっと|とても|すごく)?'
                    r'(?:(?P<calm>ほっと|ホッと|安心)(?:した|しました|している|してる|しています)|'
                    r'(?P<sad>寂し|淋し|さみし|さびし)(?:い|かった))(?:です)?')
_SPLIT = re.compile(r'(?:けど|けれども?|[。．.]\s*(?:でも|けれど|ただ))[、，,]?\s*')
_LEVEL = {'strong': 'とても', 'medium': '', 'weak': '少し'}
# Only inflect one plain clause. Embedded voices, corrections and unsupported
# endings retain the full writer and cannot be the basis for another question.
_UNKNOWN = r'(?P<unknown>(?:まだ)?(?:よく)?(?:わからない|わかりません|分からない|分かりません))(?:です)?'
_PLAIN = (r'(?!(?:.*(?:訂正|やっぱり|じゃなく|ではなく|と言|と聞|だそう|そうです|らしい|かもしれ|だろう|'
          r'ほっと|寂し|さみし|さびし|安心|悲し|不安|うれし|嬉し|けど|けれど|だから|なので|ません|ください|'
          rf'あなた|Emlis|(?:{_PERSON}|彼女?|私|僕|俺|自分)(?:が|は|も)|(?:私|僕|俺|自分)の)))'
          r'[ぁ-んァ-ヶー一-龥々〇0-9０-９]{1,38}')
_REASON = re.compile(
    rf'(?P<reason>休める|疲れていた|終わった|{_PLAIN}(?:たかった|なくなる|なくなった|なくて済む|ずに済む|られる|できる|終わった|'
    r'会えない|会えなくなる|足りた|取れる|休める|間に合った|解放された|やり切れた|頑張った|'
    rf'楽しみにしていた|疲れていた|減る|増える|する|いられる|いない|ある))(?:(?:から|ので)(?:です)?|んです|です)?|{_UNKNOWN}')
_WISH = re.compile(rf'(?P<wish>(?:(?:今度は|今度|来週|明日|次は|いつか|また|今は)、?)?(?:{_PLAIN})たい)(?:です)?|{_UNKNOWN}')
SEQUENCE = (_REASON, _REASON, _WISH)


def _parse(memo, action):
    event = _EVENT.fullmatch(action)
    if not event:
        return None
    states = {}
    for part in _SPLIT.split(memo):
        state = _STATE.fullmatch(part)
        if not state:
            return None
        label = '平穏' if state['calm'] else '悲しみ'
        if label in states:
            return None
        states[label] = state
    if len(states) == 2:
        return event, states


def read(current):
    return (_parallel(current) or personal_progress.read(current) or upcoming_event.read(current) or declined_invitation.read(current) or asking_for_help.read(current)
            or feeling_sequence.read(current) or purchase_outlook.read(current) or handover_feelings.read(current))


def _parallel(current):
    memo = (current.get('memo') or '').strip().rstrip('。．.！!')
    action = (current.get('memo_action') or '').strip().rstrip('。．.')
    parsed = _parse(memo, action)
    if not parsed:
        return None
    event, states = parsed
    details = current.get('emotion_details') or []
    grades = {d.get('type'): d.get('strength') for d in details}
    if (len(details) != 2 or current.get('emotions') != [d.get('type') for d in details]
            or grades.keys() != states.keys()):
        return None
    for label, state in states.items():
        explicit = state['level']
        if grades[label] not in _LEVEL or (explicit and grades[label] != (
                'weak' if explicit in ('少し', 'ちょっと') else 'strong')):
            return None
    return memo, action, event, states, grades


def _subject(event, setting=''):
    if event['person']:
        return _person(event['person']) + 'との' + event['plan']
    title = event['end'] or event['plan']
    if title in ('発表', 'プレゼン', '研修', 'プロジェクト', '発表会', '打ち合わせ'):
        title = {'仕事': 'お仕事での', '学習': '勉強の場での', '趣味': '趣味の'}.get(setting, '') + title
    return title


def _event(event, setting=''):
    return _subject(event, setting) + 'が' + (event['change'] or '終わ') + 'った'


def experience(memo, action):
    if progress := personal_progress.experience(memo, action):
        return progress
    if future := upcoming_event.experience(memo, action):
        return future
    if absence := declined_invitation.experience(memo, action):
        return absence
    if request := asking_for_help.experience(memo, action):
        return request
    if handover := handover_feelings.experience(memo, action):
        return handover
    if purchase := purchase_outlook.experience(memo, action):
        return purchase
    if sequence := feeling_sequence.experience(memo, action):
        return sequence
    from .emlis_question import OpenExperience
    parsed = _parse(memo, action)
    if not parsed:
        return None
    event, states = parsed
    subject = _event(event)
    ask = ('何にほっとしましたか？' if next(iter(states)) == '平穏' else '何がいちばん寂しかったですか？')
    return OpenExperience(subject[:-1] + 'て、' + ask, subject + 'んですね。', subject, memo,
                          pending=True, reflection='mixed_relief')


def prompt(scene, rows):
    if scene.task_verb == 'progress':
        return personal_progress.prompt(scene, rows)
    if scene.task_verb == 'upcoming':
        return upcoming_event.prompt(scene, rows)
    if scene.task_verb == 'declined_invitation':
        return declined_invitation.prompt(scene, rows)
    if scene.task_verb == 'asking_for_help':
        return asking_for_help.prompt(scene, rows)
    if scene.task_verb == "handover":
        return handover_feelings.prompt(scene, rows)
    if scene.task_verb == "purchase_outlook":
        return purchase_outlook.prompt(scene, rows)
    if scene.task_verb == 'sequence':
        return feeling_sequence.prompt(scene, rows)
    if any(row['unknown'] for row in rows):
        return None
    calm_first = scene.prompt.endswith('ほっとしましたか？')
    if len(rows) == 1:
        return 'pending_wish', ('一方で、何を思うと寂しくなりますか？' if calm_first else 'どんなことにほっとしたのでしょうか？')
    loss = rows[1 if calm_first else 0]['reason']
    if loss.startswith('先生に会えな'):
        ask = '先生に、今伝えたいことはありますか？'
    elif 'みんなに会えな' in loss or 'チームが解散' in loss:
        ask = 'これからも皆さんと一緒にしたいことはありますか？'
    elif ('話したかった' in loss or '過ごしたかった' in loss) and 'との' in scene.subject:
        ask = 'また会うことについて、今はどうしたいと思っていますか？'
    elif '時間' in loss:
        ask = 'その時間の中で、これからも続けたいことはありますか？'
    else:
        ask = '今の気持ちをふまえて、これからどうしたいですか？'
    return 'pending_priority', ask


def _material(source):
    if any(source.get(k) for k in ('interpretation_corrections', 'prior_answers', 'user_frame_feedback')):
        return None
    current = source.get('current') or {}
    reading = _parallel(current)
    if not reading:
        return None
    memo, action, event, states, grades = reading
    answers = source.get('current_answers') or []
    rows = _bound((memo, action, '', '', answers), current) if answers else []
    if rows is None or (len(rows) > 1 and rows[0]['reason'] == rows[1]['reason']):
        return None
    emotions = {'平穏': _LEVEL[grades['平穏']] + ('安心した' if states['平穏']['calm'] == '安心' else 'ほっとした'),
                '悲しみ': _LEVEL[grades['悲しみ']] + ('寂しかった' if 'かった' in states['悲しみ'][0] else '寂しい')}
    return _event(event, _single_setting(current)), list(states), emotions, rows


def messages(source):
    if progress := personal_progress.messages(source):
        return progress
    if future := upcoming_event.messages(source):
        return future
    if absence := declined_invitation.messages(source):
        return absence
    if request := asking_for_help.messages(source):
        return request
    if handover := handover_feelings.messages(source):
        return handover
    if purchase := purchase_outlook.messages(source):
        return purchase
    if sequence := feeling_sequence.messages(source):
        return sequence
    material = _material(source)
    if not material or source.get('past_user_records'):
        return None
    event, order, emotions, rows = material
    facts = {'出来事': event, '本人の気持ち': [emotions[name] for name in order]}
    for label, row in zip(order, rows):
        if row['reason']:
            facts[emotions[label] + '理由'] = row['reason']
    instruction = ('あなたは聞き手のEmlisです。今、目の前の人が体験を話してくれました。その人に直接、自然な敬語で返してください。'
                   '出来事から始めて、二つの気持ちを、強さを変えずに本人の言葉でつなぎます。'
                   '本人の一人称で書いた日記にせず、相手に「〜んですね」と話しかける口調です。'
                   '質問、助言、評価、挨拶、自己紹介、独自の解釈は不要です。')
    if not rows:
        instruction += '理由を推測せず、一、二文だけで受け止めてください。'
    else:
        instruction += ('答えてくれた理由を、対応する気持ちのすぐ前に置きます。ほっとした理由は寂しさの理由とは別です。'
                        '本人の話にあることだけを書き、同じことを二度伝えません。')
    if len(rows) == 3:
        facts['これからどうしたいか'] = rows[2][0]
        instruction += '最後の一文でこれからの望みに触れます。実際にそうしたとは限りません。'
    return [{'role': 'system', 'content': instruction}, {'role': 'user', 'content': json.dumps(facts, ensure_ascii=False)}]


def _opening(draft, event, order, feelings, reasons):
    # Accept a whole written sentence, not merely the presence of keywords.
    # Each reason must be adjacent to the feeling whose question it answered.
    first, second = order
    parts = {}
    for label in order:
        reason = reasons.get(label)
        if label == '悲しみ' and reason and reason.endswith('たかった'):
            # Wanting to talk is not the loss. Do not let 「のが」 attach
            # the sadness to that wish instead of the changed arrangement.
            before = re.escape(reason) + r'(?:だけに|分|ぶん)、?'
        else:
            before = (re.escape(reason) + r'(?:から|ので|ことで|ことに|のが|と思うと)、?') if reason else ''
        stem = re.escape(feelings[label])
        parts[label] = before + stem
    ends = r'(?:んですね|のですね|と感じたんですね|という思いもあるんですね|気持ちもあるんですね)。'
    middle = r'(?:けれども?|けど|一方で|反面|ものの|気持ちと|気持ちもあって)、?(?:一方で、?|同時に、?)?'
    intro = re.escape(event[:-1]) + r'(?:て|たことで|たんですね。|たとき|たことに)、?'
    match = re.match(intro + parts[first] + middle + parts[second] + ends, (draft or '').replace('\n', ''))
    if match:
        return match[0]
    # The author may say only 発表 when the category distinguishes work
    # from study. Restore the verified setting, not a guessed location.
    bare = re.sub(r'^(?:お仕事での|勉強の場での|趣味の)', '', event)
    line = (draft or '').replace('\n', '')
    if bare != event and line.startswith(bare[:-1]):
        line = event[:-1] + line[len(bare)-1:]
    line = line.replace(event + 'と聞きました。', event + 'んですね。', 1)
    if not reasons:
        together = (r'気持ち(?:を抱えていらっしゃるのですね|が混ざっているんですね|もあるんですね)。')
        split = r'んですね。(?:でも|一方で)、?'
        for link, finish in ((r'気持ちと、?', together), (split, ends), (middle, ends)):
            if written := re.match(intro + parts[first] + link + parts[second] + finish, line):
                return written[0]
    if reasons.get(first) and not reasons.get(second):
        # Do not keep a claim about the cause of the second feeling.
        if written := re.match(intro + parts[first] + r'んですね。(?:一方で、|でも、)' + parts[second] + ends, line):
            return written[0]


def _future(row, draft, loss):
    if row['unknown']:
        return 'この先どうしたいかは、まだはっきりしないんですね。'
    wish = row['wish']
    for sentence in re.findall(r'(?:^|(?<=。))([^。]+。)', (draft or '').replace('\n', '')):
        if re.fullmatch(r'(?:今は、?|これからは、?)?' + re.escape(wish)
                        + r'(?:んですね|のですね|と思っているんですね|というお気持ちなんですね)。', sentence):
            return sentence
    if loss == 'チームが解散する' and wish.startswith('また一緒に'):
        return f'それでも、{wish}と思っているんですね。'
    if '時間' in loss and wish.startswith('また'):
        return f'その時間を振り返って、今は{wish}と思っているんですね。'
    return f'{wish}と思っているんですね。'


def _past(source, event, feelings):
    records = source.get('past_user_records') or []
    if not records:
        return ''
    if len(records) != 1 or any(records[0].get(k) for k in (
            'answers', 'interpretation_corrections', 'user_frame_feedback')):
        return None
    prior = records[0].get('original') or {}
    setting = _single_setting(source['current'])
    if not setting or _single_setting(prior) != setting:
        return ''
    previous = _material({'current': prior})
    if not previous or previous[0] != event:
        return None
    if previous[2] == feelings:
        return f'前に{event}ときも、ほっとしながら寂しさを感じていましたね。'
    return None


# A negative quoted verdict from the draft is not evidence. If a speaker
# reports two distinct outcomes, bind each feeling to its own complete
# clause. Do not guess what a listener understood or which feeling "won".
_NEW_VERDICT = re.compile(r'[「『“](?:失敗|挫折|敗北|ミス|しくじり)[」』”]')
_WITHOUT_NOTES = re.compile(
    r'(?P<occasion>注文|発表|説明|スピーチ|自己紹介|プレゼン|面接|会話|発表会|演奏)(?:のとき|の時|では)、?'
    r'(?P<notes>メモ|原稿|台本|資料|楽譜|カンペ)を(?P<once>一度も|一回も)?見なかった[！!。]\s*'
    r'(?:(?P<listener>相手|先生|店員さん|先輩|友達|同僚)に聞き返され(?:も)?しなかったし、?)?'
    r'(?:もう)?(?:すごく|めちゃくちゃ|とても|本当に)(?:うれしい|嬉しい)(?:です)?[！!。]\s*'
    r'(?P<other>数字|金額|発音|語順|最後の部分|最後の一音|最後の一問|日付|名前|敬語|自己紹介|単位|時間配分)は'
    r'(?:(?P<day>昨日|きのう|今朝|さっき)(?P<prep>おさらい|練習|確認|復習)した(?:ばっかり|ばかり)だったから)?'
    r'(?:少し|ちょっと)(?P<loss>悔しい|くやしい|残念)(?:けど|ですけど|だけど|でした)?[。！!]?')


def _separate_outcomes(source, draft):
    if not draft or not _NEW_VERDICT.search(draft):
        return None
    if any(source.get(k) for k in ('current_answers', 'past_user_records', 'interpretation_corrections',
                                   'prior_answers', 'user_frame_feedback', 'watashi_map_reception')):
        return None
    current = source.get('current') or {}
    memo = (current.get('memo') or '').strip()
    action = current.get('memo_action') or ''
    if len(memo) > 150 or re.search(r'失敗|挫折|敗北|ミス|しくじ|[「『“]', action):
        return None
    m = _WITHOUT_NOTES.fullmatch(memo)
    if not m or m['occasion'] == m['other']:
        return None
    details = current.get('emotion_details') or []
    if (len(details) != 2 or [d.get('type') for d in details] != current.get('emotions')
            or {d['type']: d.get('strength') for d in details} != {'喜び': 'strong', '悲しみ': 'weak'}):
        return None
    lead = f"{m['occasion']}のときは{m['notes']}を{m['once'] or ''}見ず"
    if m['listener']:
        if m['occasion'] in ('演奏', '発表会'):
            return None
        lead += f"、{m['listener']}に聞き返されることもなかった"
    else:
        lead += 'に済んだ'
    detail = f"{m['day']}{m['prep']}したばかりの" if m['day'] else ''
    loss = '残念でも' if m['loss'] == '残念' else '悔しくても'
    return (f"{detail}{m['other']}のことは少し{loss}、{lead}んですね。"
            "そのときの大きな喜びを、Emlisも一緒に味わいたいです。")


def receive(source, draft):
    if separate := _separate_outcomes(source, draft):
        return separate
    if progress := personal_progress.receive(source, draft):
        return progress
    if future := upcoming_event.receive(source, draft):
        return future
    if absence := declined_invitation.receive(source, draft):
        return absence
    if request := asking_for_help.receive(source, draft):
        return request
    if handover := handover_feelings.receive(source, draft):
        return handover
    if purchase := purchase_outlook.receive(source, draft):
        return purchase
    if sequence := feeling_sequence.receive(source, draft):
        return sequence
    material = _material(source)
    if not material:
        return None
    event, order, feelings, rows = material
    past = _past(source, event, feelings)
    if past is None:
        return None
    reasons = {name: row['reason'] for name, row in zip(order, rows) if row['reason']}
    calm, sad = feelings['平穏'], feelings['悲しみ']
    rest, loss = reasons.get('平穏'), reasons.get('悲しみ')
    opening = _opening(draft, event, order, feelings, reasons)
    if not opening:
        if rest and loss:
            if loss.endswith('たかった'):
                # What the writer had hoped for is not what happened.
                opening = f'{event[:-1]}て、{rest}ことに{calm}んですね。'
                if len(rows) == 3 and rows[2]['wish'] and '話したかった' in loss and '誘い' in rows[2]['wish']:
                    return past + opening + f"{loss}だけに、{sad}気持ちもあって、{rows[2]['wish']}と思っているんですね。"
                opening += f'それでも、{loss}だけに{sad}んですね。'
            elif order[0] == '悲しみ':
                opening = f'{event[:-1]}て、{loss}のが{sad}んですね。'
                if loss.startswith('先生に会えな') and len(rows) == 3 and (rows[2]['wish'] or '').startswith('先生に'):
                    return past + opening + f"{rest}ことに{calm}んですね。今は、{rows[2]['wish']}と思っているんですね。"
                opening += f'一方で、{rest}ことには{calm}んですね。'
            else:
                opening = f'{event[:-1]}て、{rest}ことには{calm}一方で、{loss}のが{sad}んですね。'
        elif rest:
            if rest.endswith(('られる', '休める', '取れる', 'できる')):
                opening = f'{event[:-1]}て、{rest}と思うと、{calm}んですね。{sad}気持ちもあるんですね。'
            else:
                opening = f'{event[:-1]}て、{rest}ことに{calm}一方で、{sad}気持ちもあるんですね。'
        elif loss:
            if loss.endswith('たかった'):
                opening = f'{loss}だけに、{event[:-1]}て{sad}んですね。{calm}気持ちもあるんですね。'
            else:
                opening = f'{event[:-1]}て、{loss}のが{sad}一方で、{calm}んですね。'
        elif order[0] == '悲しみ':
            opening = f'{event[:-1]}て、{sad}けれど、{calm}ところもあるんですね。'
        else:
            opening = f'{event[:-1]}て、{calm}けれど、{sad}気持ちもあるんですね。'
    if rows and rows[-1]['unknown'] and len(rows) < 3:
        feeling = 'ほっとした' if order[len(rows)-1] == '平穏' else '寂しく感じた'
        opening += f'{feeling}理由は、まだはっきりしないんですね。'
    if len(rows) == 3:
        opening += _future(rows[2], draft, loss)
    return past + ('今回は、' if past else '') + opening


def chart(current, reply, comparison, score):
    """The service stores this separately and withdraws it with the chart evidence."""
    if progress := personal_progress.chart(current, reply, comparison, score):
        return progress
    if future := upcoming_event.chart(current, reply, comparison, score):
        return future
    if absence := declined_invitation.chart(current, reply, comparison, score):
        return absence
    if request := asking_for_help.chart(current, reply, comparison, score):
        return request
    if handover := handover_feelings.chart(current, reply, comparison, score):
        return handover
    if purchase := purchase_outlook.chart(current, reply, comparison, score):
        return purchase
    if timed := feeling_sequence.chart(current, reply, comparison, score):
        return timed
    reading = _parallel(current)
    if (not reading or comparison.get('previous_day_id') or comparison['current'] != reading[-1]
            or not comparison['previous'].keys() <= reading[-1].keys() or '前に' in reply):
        return None
    before = comparison['previous']
    changes = []
    for label, name in (('悲しみ', '悲しみ'), ('平穏', '穏やかな気持ち')):
        if label not in before or before[label] == reading[-1][label]:
            continue
        if before[label] not in score:
            return None
        stronger = score[reading[-1][label]] > score[before[label]]
        changes.append(name + ('は強く' if stronger else 'は弱く'))
    if not changes:
        return None
    when = 'この日、先に書いたとき' if comparison['same_day'] else '前日'
    return reply + '\n\n' + when + 'に比べて、今は' + '、'.join(changes) + '感じているんですね。'
