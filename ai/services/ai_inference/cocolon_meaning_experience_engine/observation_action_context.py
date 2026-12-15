"""Keep reported words, impressions, and actions with the person and record that supplied them."""
from __future__ import annotations

import re

from .natural_reply_cognition import source_context_allows_finite_hints
from .observation_feeling_time import adds_feeling_interpretation
from .observation_voice import _RELATIVE_ADDRESS, _independent_action, _wrong_degree

_SENDER = '(?:' + '|'.join(_RELATIVE_ADDRESS) + ')'
_IMPRESSION = re.compile(
    rf'(?:(?:私|わたし|僕)(?:には|は)[、，]?)?(?P<sender>{_SENDER})の(?:返事|返信|返答|言い方|言葉)が'
    r'(?P<view>冷たく|素っ気なく|そっけなく|よそよそしく|きつく|優しく|やさしく|温かく|あたたかく)'
    r'感じ(?:られ)?(?:た|ました)')
_REPLY = re.compile(
    rf'(?P<sender>{_SENDER})から「(?P<words>[ぁ-んァ-ヶ一-龥ー]{{1,24}})」と(?:いう)?'
    r'(?P<kind>返事|返信|返答)(?:が来た|がきた|があった|が届いた|が来ました|がありました)')
_MIND_READING = re.compile(
    r'怒っ|機嫌|嫌われ|突き放|距離を|冷たくされ|冷たくあしら|そっけなくされ|'
    r'相手の(?:気持ち|思い)|(?:つもり|意図|本心|真意)|からこそ|からです|せいで|ために|'
    r'忙し|きっと|いつも|わざと|無視|関係性|大切に思|思いやり|かもしれ')
_DEGREE = {'weak': '少し', 'medium': '', 'strong': 'とても'}


def _degree(record, label):
    details = record.get('emotion_details') or []
    if (record.get('emotions') == [label] and len(details) == 1 and isinstance(details[0], dict)
            and details[0].get('type') == label):
        return _DEGREE.get(details[0].get('strength'))


def _receive_impression(current, memo, action, text, visible):
    thought, reply = _IMPRESSION.fullmatch(memo), _REPLY.fullmatch(action)
    if not thought or not reply or thought['sender'] != reply['sender']:
        return None
    view, sender = thought['view'], thought['sender']
    positive = view in ('優しく', 'やさしく', '温かく', 'あたたかく')
    label, mood = ('喜び', '嬉し') if positive else ('悲しみ', '悲し')
    degree = _degree(current, label)
    if degree is None:
        return None
    words = f'「{reply["words"]}」'
    if (words in text and view + '感じ' in visible and sender in visible
            and degree + mood in visible and not _MIND_READING.search(visible)
            and not re.search(r'感じ(?:な|られな)|(?:悲し|嬉し)くな|(?:冷たい|優しい)人', visible)
            and not adds_feeling_interpretation(visible, memo + action)):
        return None
    # The selected feeling belongs to the writer. The quote is evidence of
    # what the other person said, never evidence of that person's intention.
    who = _RELATIVE_ADDRESS[sender] if sender not in ('先輩', '後輩', '上司') else sender
    work = 'お仕事のことで、' if (current.get('category') == ['仕事']
                               and sender in ('先輩', '後輩', '上司', '同僚')) else ''
    opening = f'{work}{who}からの{words}という{reply["kind"]}が、ご自身には{view}感じられたのですね。'
    if positive:
        return opening + f'そのひと言が{degree}嬉しかったと伺って、Emlisも心が温かくなりました。'
    return opening + f'{degree}悲しかったことが、Emlisに伝わってきました。'


_CONCERN = re.compile(
    r'(?:(?:私|わたし|僕|ぼく|自分)は[、，,]?)?'
    r'(?P<topic>[^はもが。！？、，,「」『』\s]{1,48}(?:できる|間に合う|終わる|話せる|られる|しない|わない)か)[、，,]?'
    r'(?P<degree>少し|ちょっと|とても|すごく|かなり)?(?P<feeling>心配|不安)(?:です|だ)?')
_PRACTICED = re.compile(
    r'(?P<object>[^「」『』はがも。！？、，\s]{1,36})を'
    r'(?P<did>(?:声に出して)?(?:読んだ|読み直した)|書き直した|'
    rf'(?:{_SENDER}に)?(?:見せた|送った)|練習した|復習した|確認した|見直した|まとめた)')
_UNWRITTEN_RESULT = re.compile(
    r'からこそ|ために|おかげ|ことで|ようとし|理由|からです|ので(?!す|し)|'
    r'乗り越え|和らい|和らげ|落ち着い|自信|安心|成長|努力|前向き|真剣|慎重|'
    r'相談し|心の支え|支えを得|力にな(?:っ|る)|積み重ね|準備を続け|一歩踏み込|'
    r'つなが|繋が|緊張|準備万端|成功|失敗|うまくいった|うまく話せた|いつも|毎回|'
    r'心配(?:してい|は)?な[いく]|不安(?:は|が)?(?:消え|なくな)|かもしれ|'
    r'続いて|ずっと|前より|前回より|前のときより|昨日より|変わらず|昨日|前日|先週')
_PRIOR = re.compile(r'前回|前の記録|以前|前に(?:も|は)|前より|前と|前日|前は|今回も|また同じ')


def _practice(record):
    memo, action = ((record.get(k) or '').strip().removesuffix('。') for k in ('memo', 'memo_action'))
    concern, deed = _CONCERN.fullmatch(memo), _PRACTICED.fullmatch(action)
    degree = _degree(record, '不安')
    if (not concern or not deed or degree is None or not _independent_action(record)
            or not source_context_allows_finite_hints(memo, action)
            or re.search(r'自分以外|ため|ので|から|ように|たくて|代わりに|明日|昨日|今日|来週|前回|次回|さっき', memo + action)):
        return None
    return concern['topic'], (concern['degree'] or degree), concern['feeling'], deed


def _receive_practice(current, records, visible):
    from publish_governance import parse_iso_utc

    now = _practice(current)
    if not now or len(records) > 1:
        return None
    topic, degree, feeling, deed = now
    state = degree + feeling
    wish = ('伝えたいことを話せるよう、Emlisも願っています。' if topic.endswith('うまく話せるか') else '')
    unsupported = (_UNWRITTEN_RESULT.search(visible)
                   or adds_feeling_interpretation(visible, current['memo'] + current['memo_action']))
    if not records:
        if not (unsupported or _PRIOR.search(visible) or _wrong_degree(degree, visible)
                or topic not in visible or deed[0] not in visible or state not in visible):
            return None
        if wish:
            return f'{topic}、{state}なのですね。{deed[0]}と伺いました。' + wish
        return f'{topic}、{state}なのですね。{deed[0]}ことも、聞かせてくださってありがとうございます。'

    # Compare one strictly earlier, uncorrected record about the same concern
    # and object. No continuity or causal effect is inferred between dates.
    prior = records[0]
    past = prior.get('original') or {}
    before, after = (parse_iso_utc(r.get('created_at')) for r in (past, current))
    if (not before or not after or before >= after or not current.get('category')
            or current['category'] != past.get('category') or prior.get('answers')
            or prior.get('interpretation_corrections') or prior.get('user_frame_feedback')):
        return None
    last = _practice(past)
    if not last or last[0] != topic or last[2] != feeling or last[3]['object'] != deed['object']:
        return None
    _, earlier_degree, _, previous = last
    earlier = earlier_degree + feeling
    if (not unsupported and _PRIOR.search(visible) and topic in visible
            and previous[0] in visible and deed[0] in visible
            and visible.find(previous[0]) <= visible.rfind(deed[0])
            and earlier in visible and state in visible
            and visible.find(earlier) <= visible.rfind(state)):
        return None
    if previous[0] == deed[0]:
        actions = f'今回も{deed[0]}と伺いました。'
    else:
        verb = previous['did']
        linked = verb[:-1] + ('で' if verb.endswith('だ') else 'て')
        actions = f'{deed["object"]}を、前は{linked}、今回は{deed["did"]}と伺いました。'
    if earlier == state:
        opening = f'{topic}、前のときと同じように{state}なのですね。'
    elif not degree:
        direction = '強い' if earlier_degree in ('少し', 'ちょっと') else '小さい'
        opening = f'{topic}、以前よりも今回は{feeling}が{direction}のですね。'
    else:
        opening = f'{topic}、以前は{earlier}で、今回は{state}なのですね。'
    return opening + actions + wish


def receive_action_context(current, text, records):
    from emlis_ai_grounded_observation_plan import _top_level_text

    memo, action = ((current.get(k) or '').strip().removesuffix('。') for k in ('memo', 'memo_action'))
    if not memo or not action:
        return None
    visible = _top_level_text(text)
    if not visible or not visible.strip():
        return None
    if not records and (impression := _receive_impression(current, memo, action, text, visible)):
        return impression
    return _receive_practice(current, records, visible)
