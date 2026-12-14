"""A private reply to a direct negative self-appraisal, after safety triage.

Read only a local, explicitly authored statement. Never use a model response,
a question, another speaker, or the person's history as supporting evidence.
"""
from __future__ import annotations

import re

from emlis_ai_safety_triage import (
    TRIAGE_SELF_DENIAL_SAFE_STATE_ANSWER,
    EmlisSafetyTriageDecision,
    classify_emlis_safety_triage_text,
)

SCHEMA = 'emlis.self_appraisal.v1'
_SELF = r'(?:自分|私|わたし|僕|ぼく|俺|おれ)(?:自身)?'
_APPRAISAL = re.compile(
    _SELF + r'(?:のこと(?:が|は)|の(?:存在|価値)(?:が|は)|には|は|が|も|って|なんか|なんて)[、，, 　]*'
    r'(?:やっぱり|やはり|どうせ|本当に|つくづく|まったく|全く)?'
    r'(?:(?P<ability>(?:何も|何にも|なにも)?(?:でき|出来)ない(?:人間|人|やつ|奴)?|役に立たない|失敗ばかり)'
    r'|(?P<worth>価値(?:が|は|も)?(?:ない|無い))'
    r'|(?P<feeling>嫌い|きらい|許せない|好きになれない)'
    r'|(?P<label>駄目|だめ|ダメ|最低|中途半端|クズ|悪い(?:人間|人|やつ|奴)))'
    r'(?:(?:なん)?(?:だな|だ|です|だった|でした))?'
    r'(?:(?:と|って)(?:思(?:う|った|います|って(?:いる|います|しまう|しまった|しまいます))|'
    r'感じ(?:る|た|ている|ています)))?')
_BLAME = re.compile(
    _SELF + r'(?:のこと)?を(?P<verb>責め|否定し)(?:ている|てしまう|てしまった|てしまいます|た|ていた|続けている)')
# Limit the event to a short, complete predicate in the same field. Keep its
# own time and polarity. A parallel action is not an explanation for a feeling.
_EVENT = re.compile(
    r'(?:(?:今日|昨日|今朝|今回|さっき)(?:は|の|、)?)?'
    r'[^「」『』。！？、，,はが\s]{1,34}(?:が|を|に|で|まで|も)'
    r'(?:[^「」『』。！？、，,はが\s]{0,18})'
    r'(?:進まなかった|終わらなかった|できなかった|間に合わなかった|言えなかった|'
    r'伝えられなかった|守れなかった|解けなかった|遅れた|間違えた|忘れた|失敗した|ミスをした)')
_UNCERTAIN = re.compile(
    r'[「」『』“”"（）()？?]|もし|例えば|たとえば|冗談|たら|なら|と(?:言|聞|話|思|考)|'
    r'って言|って話|取り消|訂正|本当は|かもしれ|ではな|じゃな|ときの話|のせい|おかげ|ために|'
    r'誰か|あの人|友人|友達|先輩|同僚|家族|先生|彼女?|父|母|姉|兄|妹|弟|息子|娘|さん|くん|ちゃん')
_EMOTIONS = {'悲しみ': '悲しさ', '不安': '不安', '怒り': '怒り'}
_DEGREES = {'weak': '少しの', 'medium': '', 'strong': '強い'}


def _feeling(original):
    labels = original.get('emotions') or []
    details = original.get('emotion_details') or []
    if len(labels) != 1 or len(details) != 1 or labels[0] not in _EMOTIONS:
        return None
    detail = details[0]
    if not isinstance(detail, dict) or detail.get('type') != labels[0] or detail.get('strength') not in _DEGREES:
        return None
    return _DEGREES[detail['strength']] + _EMOTIONS[labels[0]]


def _authored_statement(material):
    # A later answer/correction is not part of the original emotional selection.
    # Never revive a superseded assessment or attribute a frame to this entry.
    if any(f['status'] == 'REVISED' and f['input_id'] == material['current_input_id']
           for f in material.get('user_frame_feedback', ())):
        return None, None
    current = material['current']
    fields = [current.get(name) or '' for name in ('memo', 'memo_action')]
    answers = [item['text'] for item in material.get('current_answers', ())]
    corrections = [item['user_explanation'] for item in material.get('interpretation_corrections', ())]
    sources = fields + answers + corrections
    marked = [i for i, text in enumerate(sources) if classify_emlis_safety_triage_text(text).safe_state_answer_allowed]
    if len(marked) != 1:
        return None, None
    index = marked[0]
    if answers or corrections:
        return (sources[-1], None) if index == len(sources) - 1 else (None, None)
    if re.search(r'訂正|取り消|そう(?:は)?思(?:わな|っていな)|という意味ではな|って言われた|の発言|の言葉',
                 fields[1 - index]):
        return None, None
    return fields[index], _feeling(current)


def receive_self_appraisal(material: dict, safety: EmlisSafetyTriageDecision) -> str | None:
    """Return no text when source, ownership, or permitted response kind is ambiguous."""
    if (safety.safety_triage_kind != TRIAGE_SELF_DENIAL_SAFE_STATE_ANSWER
            or not safety.safe_state_answer_allowed or not safety.must_not_accept_identity_claim_as_fact
            or not safety.public_emlis_observation_allowed or safety.normal_observation_allowed
            or safety.requires_separate_safety_surface or safety.requires_block):
        return None
    statement, feeling = _authored_statement(material)
    if not statement:
        return None
    parts = re.split(r'[。．.!！\n]+', statement.strip().rstrip('。．.!！'))
    if not 1 <= len(parts) <= 2:
        return None
    event = parts[0].strip() if len(parts) == 2 else ''
    if event and (_UNCERTAIN.search(event) or not _EVENT.fullmatch(event)):
        return None
    assessment = parts[-1].strip()
    match = _APPRAISAL.fullmatch(assessment)
    blame = _BLAME.fullmatch(assessment)
    if not match and not blame:
        return None
    # Leave risk and any conflicting source to the existing unavailable path.
    if match and match['ability'] in ('できない', '出来ない'):
        return None

    # 「私は嫌い」 or 「私はいらない」 may concern a separate object.
    if match and match['feeling'] and not re.match(
            r'(?:自分(?:自身)?(?:が|のこと)|(?:私|わたし|僕|ぼく|俺|おれ)自身)', assessment):
        return None

    past = re.search(r'(?:だった|でした|思った|感じた|しまった|ていた|責めた|否定した)$', assessment)
    if blame:
        action = '責める' if blame['verb'] == '責め' else '否定する'
    if event:
        opening = f'{event}んですね。'
    elif blame:
        if '続けている' in assessment:
            opening = f'ご自身を{action}気持ちが続いているんですね。'
        elif past:
            opening = f'ご自身を{action}気持ちがあったんですね。'
        else:
            opening = f'ご自身を{action}気持ちがあるんですね。'
    elif match['feeling']:
        action = '許せない' if match['feeling'] == '許せない' else '好きになれない'
        opening = f'ご自身を{action}気持ちが' + ('あったんですね。' if past else 'あるんですね。')
    else:
        opening = ('ご自身に厳しい言葉を向けたんですね。' if past else 'ご自身に厳しい言葉を向けているんですね。')

    if feeling:
        opening += f'{feeling}も伝わってきました。'
    if blame:
        if event:
            return opening + f'Emlisは、その出来事を振り返ることと、ご自身を{action}ことは別だと思います。'
        return opening + 'Emlisは、その気持ちとあなた自身の価値を分けて受け止めています。'
    if match['ability']:
        if event:
            return opening + 'Emlisは、今回のことだけであなたの力が決まるとは思いません。'
        return opening + 'Emlisは、そう感じたことと、実際に何ができるかは分けて考えたいです。'
    if match['worth']:
        basis = 'その出来事' if event else 'ご自身への厳しい言葉'
        return opening + f'Emlisは、{basis}だけであなたの価値が決まるとは思いません。'
    basis = 'その出来事' if event else 'その気持ち' if match['feeling'] else 'その言葉'
    return opening + f'Emlisは、{basis}だけであなたがどんな人かを決めたくありません。'
