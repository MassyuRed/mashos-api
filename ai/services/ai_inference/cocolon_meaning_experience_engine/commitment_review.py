"""Tell the decision apart from the way an answer was given.

Only the unanswered part of a completed decision is open.  A new answer
can explain regret, recall the moment, or name a wish for another time.
"""
import re

_EVENT = re.compile(
    r'(?P<who>上司|同僚|先輩|後輩|友人|友達|家族)(?:に|から)'
    r'(?:(?P<task>休日の出勤|休日出勤|出勤|残業|シフトの交代|手伝い|仕事)を)?頼まれ(?:て)?[、,，]?'
    r'(?P<day>週末|休日|土曜日|日曜日|明日|その日)の予定を'
    r'(?P<change>取りやめ|キャンセルし|変更し|延期し)(?:た|ました)')
_INVITE = re.compile(r'(?P<who>友人|友達|同僚|先輩|家族)からの誘いを断(?:った|りました)')
_REGRET = re.compile(
    r'(?P<approved>引き受けたことは(?:よかった|良かった)(?:です)?[。．.])?'
    r'(?P<act>断った|引き受けた|(?:予定|スケジュール)を確認(?:しないで|せずに?)(?:返事|返信)をした)'
    r'(?:こと|の)を(?P<degree>少し|ちょっと|とても)?後悔して(?:いる|います)')
_WHO = {'友人': 'ご友人', '友達': 'お友達', '家族': 'ご家族'}

# Only resolve whole first-person replies. A negated reason, a correction
# or a statement attributed to another person stays with the general reader.
_WHY = re.compile(
    r'(?:(?P<missed>(?:家族|友人|友達|子ども)との約束を守れなかった)|'
    r'(?P<forgot>(?:家族|友人|友達|子ども)との約束を忘れていた)|'
    r'(?P<lost>(?:休む|自分の|一人の|勉強する|家族との)時間が(?:なくなった|取れなくなった))|'
    r'(?P<wanted>(?:本当は)?(?:休み|一緒に行き|行き|参加し|会い)たかった))(?:から|ため)?(?:です)?')
_THEN = re.compile(
    r'(?:そのときは|その時は|返事をしたときは)?[、，,]?(?P<object>(?:週末の)?予定(?:のこと)?)'
    r'(?:(?P<absent>を考えていなかった|を考えていませんでした|が頭になかった|が頭にありませんでした|を忘れていた)|'
    r'(?P<present>を覚えていた|は覚えていました|が頭にあった|が頭にありました))(?:です)?')
_WISH = re.compile(
    r'(?P<wish>(?:(?:家族|友達|友人|子ども)との時間を大切にし|(?:家族|友達|友人|子ども)と(?:一緒に)?過ごし|'
    r'(?:少し|ゆっくり|一人で)?休み|(?:自分の|一人の)時間を取り)たかった)(?:です)?')
_MOMENT = re.compile(
    r'(?P<thought>(?:仕事だから|頼まれたら|上司からの頼みだから)(?:引き受けるものだ|断れない|すぐに返事をしないといけない)|'
    r'早く返事をしないといけない|相手を待たせたくない|手伝いたい)と(?:思った|思いました|思っていた|思っていました)')
_NEXT = re.compile(
    r'(?:次は|今度は)?[、，,]?(?P<next>(?:先に|まず)?(?:予定|スケジュール)を確認し(?:てから(?:返事|返信)をし)?たい|'
    r'(?:一度考えて|予定を見て)から(?:返事|返信)をしたい|また会いたい|一緒に行きたい|断りたい)(?:です)?')
_PRIORITY = re.compile(r'(?P<value>自分の(?:時間|気持ち|予定)|家族との(?:約束|時間)|休む時間|友達との時間)(?:です)?')


def review_experience(memo, action):
    from .emlis_question import OpenExperience

    match = _REGRET.fullmatch(memo)
    if not match:
        return None
    act = match['act']
    kind = {'引き受けた': 'accepted', '断った': 'declined'}.get(act, 'timing')
    if match['approved'] and kind != 'timing':
        return None
    event = (_INVITE if kind == 'declined' else _EVENT).fullmatch(action)
    if not event:
        return None
    who = _WHO.get(event['who'], event['who'])
    if kind == 'declined':
        subject = f'{who}からのお誘い'
        opening = f'{subject}を断った'
        prompt = 'お誘いを断ったことを後悔しているのは、どんな理由からですか？'
    else:
        task = (event['task'] + 'を') if event['task'] else ''
        subject = f'{who}から{task}頼まれ'
        opening = f"{subject}て、{event['day']}の予定を{event['change']}た"
        prompt = (f"返事をしたとき、{event['day']}の予定のことは頭にありましたか？"
                  if kind == 'timing' else '引き受けたことを後悔しているのは、どんな理由からですか？')
    return OpenExperience(prompt, opening + 'んですね。', subject, memo,
                          pending=True, hindsight=True, reflection=kind)


def review_rows(scene, answers):
    if not 1 <= len(answers) <= 3:
        return None
    first = _THEN if scene.reflection == 'timing' else _WHY
    row = first.fullmatch(answers[0].strip().rstrip('。．.'))
    if not row:
        return None
    if first == _THEN:
        second = _MOMENT
    elif row['forgot'] or row['wanted']:
        second = _NEXT
    else:
        second = _WISH
    patterns = (first, second, _PRIORITY if second == _NEXT else _NEXT)
    rows = [p.fullmatch(a.strip().rstrip('。．.')) for p, a in zip(patterns, answers)]
    return rows if all(rows) else None


def review_prompt(scene, rows):
    if not rows:
        return None
    if len(rows) == 1:
        if scene.reflection == 'timing':
            if rows[0]['present']:
                return 'pending_wish', '予定のことが頭にある中で、どんな思いで返事をしましたか？'
            return 'pending_wish', '頼まれたとき、そのお願いをどう受け止めましたか？'
        if rows[0]['forgot'] or rows[0]['wanted']:
            situation = 'また誘われたら' if scene.reflection == 'declined' else 'また同じように頼まれたら'
            return 'pending_wish', situation + '、今度はどうしたいですか？'
        return 'pending_wish', 'その日は、本当はどんなふうに過ごしたかったですか？'
    if len(rows) == 2:
        if rows[1].re == _NEXT:
            return 'pending_priority', 'そのとき、いちばん大切にしたいのは何ですか？'
        if scene.reflection == 'declined':
            return 'pending_priority', 'また誘われたら、今度はどうしたいですか？'
        return 'pending_priority', 'また同じように頼まれたら、返事をする前にどうしたいですか？'


def _evidence(source):
    if any(source.get(k) for k in ('prior_answers', 'past_user_records', 'interpretation_corrections',
                                   'user_frame_feedback')):
        return None
    current = source.get('current') or {}
    memo = (current.get('memo') or '').strip().rstrip('。．.！!')
    action = (current.get('memo_action') or '').strip().rstrip('。．.')
    scene = review_experience(memo, action)
    if not scene or current.get('emotions') != ['悲しみ']:
        return None
    details = current.get('emotion_details') or []
    if len(details) != 1 or details[0].get('type') != '悲しみ':
        return None
    strength = details[0].get('strength')
    if strength not in ('weak', 'medium', 'strong'):
        return None
    answers = source.get('current_answers') or []
    rows = []
    if answers:
        rows = review_rows(scene, [a['text'] for a in answers])
        if not rows or answers[0]['ai_question_context'] != scene.prompt:
            return None
        for n in range(1, len(rows)):
            if answers[n]['ai_question_context'] != review_prompt(scene, rows[:n])[1]:
                return None
    return scene, rows, {'weak': '少し', 'medium': '', 'strong': 'とても'}[strength]


def guidance(source):
    evidence = _evidence(source)
    if not evidence:
        return ''
    scene, rows, _ = evidence
    focus = ('返事の前に確認しなかったことへの後悔です。引き受けたこと自体とは分けます。'
             if scene.reflection == 'timing' else '何を引き受けたか、何を断ったかを区別し、その決断への後悔を受け止めます。')
    if not rows:
        return focus + '理由は分かりません。書かれた行動と悲しさだけに一、二文で応じ、助言や励ましを付け足しません。'
    point = {1: '回答から初めて分かった事情', 2: '当時の思いや希望', 3: '今度はどうしたいか、大切にしたいこと'}[len(rows)]
    return focus + point + 'に焦点を移します。答えを順に並べず、出来事と悲しさに結びつけ、本人が話した範囲で言葉を添えます。'


def _address(words):
    return (words.replace('自分の', 'ご自身の').replace('家族', 'ご家族')
            .replace('友人', 'ご友人').replace('友達', 'お友達').replace('子ども', 'お子さん'))


def receive_review(source, text):
    """Retain a faithful draft. Recover only from the fully bound dialogue."""
    evidence = _evidence(source)
    if not evidence:
        return None
    scene, rows, degree = evidence
    match = _REGRET.fullmatch(scene.feeling)
    decision = match['act']
    regret = (match['degree'] or '') + '後悔'
    lead = scene.observation.removesuffix('んですね。')
    parts = [lead, regret, degree + '悲し']
    if scene.reflection == 'timing':
        decision = re.sub('せずに?|しないで', 'せずに', decision)
        if match['approved']:
            parts.append('引き受けてよかった')
    if text and all(p in text for p in parts + [decision] + [_address(row[0].removesuffix('です')) for row in rows]) and (
            text.count('。') <= 2 + len(rows)
            and not re.search(r'記録|強度|選択|自己犠牲|べき|責め|当然|証拠|きっと|いつも|後悔していない|[？?]', text)):
        return None
    sadness = degree + '悲しい'
    if scene.reflection == 'declined':
        first = f'{lead}ことを{regret}していて、今は{sadness}んですね。'
    elif match['approved']:
        first = (f'{lead}今、{sadness}んですね。引き受けてよかったと思う一方で、'
                 f'{decision}ことには{regret}が残っているのですね。')
    else:
        first = f'{lead}んですね。{decision}ことを{regret}していて、今は{sadness}んですね。'
    if not rows:
        return first

    detail = rows[0]
    if detail.re == _THEN:
        at_reply = detail['object']
        if detail['absent']:
            absence = ('を忘れていた' if '忘れ' in detail['absent'] else
                       'を考えていなかった' if '考え' in detail['absent'] else 'が頭になかった')
        else:
            absence = 'は覚えていた' if '覚え' in detail['present'] else 'が頭にあった'
        if len(rows) > 1:
            thought = rows[1]['thought']
            changed = lead.removeprefix(scene.subject + 'て、')
            first = f'{scene.subject}たときは、{thought}と思っていて、返事をしたときには{at_reply}{absence}んですね。'
            if match['approved']:
                first += (f'{changed}今の{degree}悲しい気持ちと、引き受けてよかったという思いの両方が伝わってきます。'
                          f'{regret}が残っているのは、{decision}ことなんですね。')
            else:
                first += f'{changed}今、{decision}ことへの{regret}と、{sadness}気持ちが伝わってきます。'
        else:
            first = (f'{scene.subject}て返事をしたとき、{at_reply}{absence}んですね。'
                     + first.removeprefix(scene.subject + 'て、'))
    else:
        reason = _address(re.sub(r'(?:から|ため)?(?:です)?$', '', detail[0]))
        if scene.reflection == 'declined' and detail['wanted']:
            first = f'{reason}のに、{lead}ことを{regret}していて、今は{sadness}んですね。'
        elif scene.reflection == 'accepted':
            first = f'{lead}んですね。'
            if len(rows) > 1 and rows[1].re == _WISH:
                wish = _address(rows[1]['wish'])
                first += f'本当は{wish}のに、{reason}ことが、引き受けたことへの{regret}につながったんですね。'
                first += f'{sadness}お気持ちが伝わってきます。'
            else:
                first += f'{reason}から引き受けたことを{regret}していて、今は{sadness}んですね。'
        else:
            first += f'{reason}ことが、心に残っているのですね。'
    if rows[-1].re == _NEXT:
        wish = rows[-1]['next']
        if wish.endswith('返事をしたい') and scene.reflection == 'timing':
            first += '次に頼まれたときは、' + wish.removesuffix('をしたい') + 'ができるといいですね。'
        elif (detail.re == _WHY and detail['missed'] and '予定を確認' in wish):
            promise = _address(detail['missed'].removesuffix('を守れなかった'))
            if wish in ('先に予定を確認したい', 'まず予定を確認したい'):
                first += f'次は先に予定を確かめて、{promise}も大事にできるといいですね。'
            else:
                first += f'次は{wish}んですね。そのときは、{promise}も大事にできるといいですね。'
        elif (detail.re == _WHY and detail['lost'] and rows[1].re == _WISH and
              '休' in rows[1]['wish'] and wish == '一度考えてから返事をしたい'):
            first += '次は一度考えてから返事をすることで、休む時間も取れるといいですね。'
        else:
            first += '今度は' + wish + 'という思いも、伝わってきました。'
    if rows[-1].re == _PRIORITY:
        first += '今度は、' + _address(rows[-1]['value']) + 'を大切にしながら、' + rows[1]['next'] + 'と思っているのですね。'
    return first
