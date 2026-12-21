"""Keep reported words, impressions, and actions with the person and record that supplied them."""
from __future__ import annotations

import re
from typing import NamedTuple

from .natural_reply_cognition import _DAY_OFFSET, source_context_allows_finite_hints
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
_INTERPRETATION = re.compile(
    rf'(?P<sender>{_SENDER})が(?:(?:私|わたし|僕|ぼく)(?:のこと)?を)?'
    r'(?P<belief>(?:気に(?:かけ|掛け)て|心配して|応援して|覚えて|気遣って)くれ(?:て(?:いる|る|いた)|た))'
    r'(?:気がして|ように感じて|ような気がして|のかなと思って|のかと思うと)[、，,]?'
    r'(?P<degree>少し|ちょっと|すごく|かなり|とても)?(?:嬉し|うれし)かった(?:です)?')
_CONTACT = re.compile(
    rf'(?P<sender>{_SENDER})から「(?P<words>[^「」『』。!?！？\s]{{1,40}})」(?:と|って|という)'
    r'(?P<kind>連絡|メッセージ|返信|返事|メール)(?:が来た|がきた|があった|が届いた|が来ました|がありました|が届きました)')
_REPORTED_INVITATION = re.compile(
    rf'(?P<sender>{_SENDER})(?:に|から)「(?P<words>(?:今日|明日|明後日|来週|後で|あとで)?'
    r'(?:少し|ちょっと)?(?:話そう|話しましょう|話せる|話せますか|時間ある|時間ありますか)[？?]?)」'
    r'(?:と|って)(?:言われた|言われました|聞かれた|聞かれました)')
_WRITTEN_INVITATION = re.compile(
    rf'(?P<sender>{_SENDER})から「(?P<words>(?:今日|明日|明後日|来週|後で|あとで)?'
    r'(?:少し|ちょっと)?(?:話せる|話せますか|時間ある|時間ありますか)[？?])」'
    r'(?:と|って|という)(?P<kind>メッセージ|連絡|メール|返信|返事)が(?:来た|きた|届いた|来ました|届きました)')
_UNSETTLED_OUTCOME = re.compile(
    r'(?P<topic>(?:このまま|また|これからも|次も|今後も)?'
    r'(?:(?:(?:明日|明後日|来週|来月|次回)の)?(?:仕事|担当|役割|発表|企画|プロジェクト|案件)(?:を|も))?'
    r'(?:任せてもらえる|続けられる|担当できる|参加できる|引き受けてもらえる|間に合う|うまくいく)(?:の)?か)'
    r'[、，,]?(?P<degree>少し|ちょっと|すごく|かなり|とても)?(?P<mood>心配|不安)(?:です|だ)?')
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


def _receive_open_outcome(current, memo, action, text, visible):
    """The timing of an invitation to talk does not date or explain a concern."""
    thought = _UNSETTLED_OUTCOME.fullmatch(memo)
    written = _WRITTEN_INVITATION.fullmatch(action)
    invitation = written or _REPORTED_INVITATION.fullmatch(action)
    degree = _degree(current, '不安')
    if not thought or not invitation or degree is None:
        return None
    topic = thought['topic']
    state = (thought['degree'] or degree) + thought['mood']
    sender = invitation['sender']
    words = f'「{invitation["words"]}」'
    who = sender if sender in ('先輩', '後輩', '上司') else _RELATIVE_ADDRESS[sender]
    if written:
        received = (f'{who}から{words}という{written["kind"]}が届いたのですね。'
                    f'{topic}、{state}だというお気持ちがEmlisに伝わりました。')
        return received if received != text else None
    if (words in text and all(t in visible for t in (sender, topic, state, 'Emlis'))
            and not re.search(r'瞬間|途端|きっかけ|直後|言われて|言われたとき|ことで|からこそ|せい|おかげ|備え|'
                              r'に違い|でしょう|安心|に決ま|はず|和らい|消え|強ま|なくな|始ま|募っ|芽生え|わいた|湧いた', visible)
            and not _MIND_READING.search(visible)):
        return None
    return (f'{who}から{words}と声をかけられたのですね。'
            f'{topic}、{state}だというお気持ちがEmlisに伝わりました。')


def _receive_interpretation(current, memo, action, text, visible):
    """A reported message is a fact. The writer's impression remains tentative."""
    thought, message = _INTERPRETATION.fullmatch(memo), _CONTACT.fullmatch(action)
    if not thought or not message or thought['sender'] != message['sender']:
        return None
    strength = _degree(current, '喜び')
    if strength is None:
        return None
    level = thought['degree'] or strength
    quoted = f'「{message["words"]}」'
    sender, belief = thought['sender'], thought['belief']
    if (quoted in text and sender in visible and re.search(
            re.escape(belief) + r'(?:気がし|よう(?:な気がし|に感じ)|のかなと)', visible)
            and re.search(re.escape(level) + r'(?:嬉し|うれし)かった', visible)
            and not re.search(r'きっと|ために|に違い|はず|からこそ|間違いなく|本心|思いやり|安心し|救われ', visible)
            and not adds_feeling_interpretation(visible, memo + action)):
        return None
    who = _RELATIVE_ADDRESS[sender] if sender not in ('先輩', '後輩', '上司') else sender
    return (f'{who}から{quoted}と{message["kind"]}が届いて、{belief}ように感じたのですね。'
            f'{level}嬉しかったと伺って、Emlisも心が温かくなりました。')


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
    r'(?P<did>(?:声に出して)?(?:読んだ|読み直した|読み返した)|書き直した|'
    rf'(?:{_SENDER}に)?(?:見せた|送った)|練習した|復習した|確認した|見直した|まとめた)')
_UNWRITTEN_RESULT = re.compile(
    r'からこそ|ために|おかげ|ことで|ようとし|理由|からです|ので(?!す|し)|'
    r'乗り越え|和らい|和らげ|落ち着い|自信|安心|成長|努力|前向き|真剣|慎重|'
    r'相談し|心の支え|支えを得|力にな(?:っ|る)|積み重ね|準備を続け|一歩踏み込|'
    r'つなが|繋が|緊張|準備万端|成功|失敗|うまくいった|うまく話せた|いつも|毎回|'
    r'心配(?:してい|は)?な[いく]|不安(?:は|が)?(?:消え|なくな)|かもしれ|'
    r'続いて|ずっと|前より|前回より|前のときより|昨日より|変わらず|昨日|前日|先週')
# Showing someone a draft says nothing about sharing a worry. Reading the
# next draft doesn't tell us who was there or how the writer approached it.
_INFERRED_PRACTICE = re.compile(
    r'(?:不安|心配|気持ち|悩み)(?:も|を|の)(?:共有|分かち合|打ち明け)|'
    r'一人で|独りで|ひとりで|自分だけで|内省的|向き合|熱意|意欲|姿勢|頼もし')
_PRIOR = re.compile(r'前回|前の記録|以前|前に(?:も|は)|前より|前と|前日|前は|今回も|また同じ')


# Keep a stated time on the event, not on when the person wrote the entry.
# A bare part of the day is not equivalent to a particular hour.
_TIME_NUMBER = r'[0-9０-９]'
_CLOCK_TEXT = (rf'(?:午前|午後)?{_TIME_NUMBER}{{1,2}}'
               rf'(?:時(?:半|{_TIME_NUMBER}{{1,2}}分)?|[:：]{_TIME_NUMBER}{{2}})')
_DAY_TEXT = r'今日|明日|明後日'
_SLOT_TEXT = rf'{_CLOCK_TEXT}|朝|昼|夕方|夜|午前|午後'
_EVENT_WHEN = rf'(?P<day>{_DAY_TEXT})(?:の?(?P<slot>{_SLOT_TEXT})(?:から)?)?の'
_EVENT_DAY = re.compile(_EVENT_WHEN + r'(?P<event>.+)')
_CLOCK = re.compile(r'(?P<half>午前|午後)?(?P<hour>\d{1,2})(?:時(?P<minute>半|\d{1,2}分)?|[:：](?P<mm>\d{2}))')


def _event_slot(slot):
    clock = _CLOCK.fullmatch(slot or '')
    if not clock:
        return slot or ''
    hour = int(clock['hour'])
    part = clock['minute']
    minutes = 30 if part == '半' else int((part or '').removesuffix('分') or clock['mm'] or 0)
    # Ambiguous noon/midnight and malformed clocks cannot support a comparison.
    if hour > 23 or minutes > 59 or (clock['half'] and not 1 <= hour <= 11):
        return None
    if clock['half'] == '午後':
        hour += 12
    return hour, minutes


def _same_occasion(topic, earlier_topic, now, then):
    from publish_governance import JST

    # Identical relative words can refer to different days. Conversely,
    # 明後日 yesterday and 明日 today point to the same calendar day.
    current, previous = (_EVENT_DAY.fullmatch(t) for t in (topic, earlier_topic))
    if not current or not previous:
        return topic == earlier_topic and not current and not previous
    slot = _event_slot(current['slot'])
    if slot is None or slot != _event_slot(previous['slot']) or current['event'] != previous['event']:
        return False
    elapsed = (now.astimezone(JST).date() - then.astimezone(JST).date()).days
    return elapsed + _DAY_OFFSET[current['day']] == _DAY_OFFSET[previous['day']]


def recover_quoted_invitation(current):
    """Reconstruct only the sender's exact, attributed question, never a new one."""
    memo, action = ((current.get(k) or '').strip().removesuffix('。') for k in ('memo', 'memo_action'))
    if _WRITTEN_INVITATION.fullmatch(action):
        return _receive_open_outcome(current, memo, action, '', '')


# Only a past-tense predicate that passes the same independent-action and
# object checks below can be compared. Do not change the saved input.
_PLAIN_ACTION_ENDINGS = (
    ('読みました', '読んだ'), ('読み直しました', '読み直した'), ('読み返しました', '読み返した'),
    ('書き直しました', '書き直した'), ('見せました', '見せた'), ('送りました', '送った'),
    ('練習しました', '練習した'), ('復習しました', '復習した'), ('確認しました', '確認した'),
    ('見直しました', '見直した'), ('まとめました', 'まとめた'), ('調べました', '調べた'),
    ('確かめました', '確かめた'),
)


def _preparation_fields(record):
    memo, action = ((record.get(k) or '').strip().removesuffix('。') for k in ('memo', 'memo_action'))
    if action.endswith('ました'):
        for polite, plain in _PLAIN_ACTION_ENDINGS:
            if action.endswith(polite):
                action = action[:-len(polite)] + plain
                break
    return memo, action


def _practice(record):
    memo, action = _preparation_fields(record)
    concern, deed = _CONCERN.fullmatch(memo), _PRACTICED.fullmatch(action)
    degree = _degree(record, '不安')
    dated = _EVENT_DAY.fullmatch(concern['topic']) if concern else None
    # The の in 明日の説明 names the day. 母の説明 and 先生の話
    # still carry a speaker and are not a first-person account.
    subject = dated['event'] if dated else memo
    if (not concern or not deed or degree is None or not _independent_action(dict(record, memo_action=action))
            or not source_context_allows_finite_hints(subject, action)
            or re.search(r'自分以外|ため|ので|から|ように|たくて|代わりに|明後日|明日|昨日|今日|来週|前回|次回|さっき', subject + action)):
        return None
    return concern['topic'], (concern['degree'] or degree), concern['feeling'], deed


def _practice_wish(topic):
    wish = ('伝えたいことを話せるよう、Emlisも願っています。' if topic.endswith('うまく話せるか') else '')
    if topic.endswith('うまく答えられるか'):
        wish = 'ご自身の言葉で答えられるよう、Emlisも願っています。'
    elif topic.endswith('うまく伝えられるか'):
        wish = '伝えたいことが相手に届くよう、Emlisも願っています。'
    return wish


def _practice_actions(deed, previous):
    if previous[0] == deed[0]:
        actions = f'今回も{deed[0]}と伺いました。'
    else:
        verb = previous['did']
        linked = verb[:-1] + ('で' if verb.endswith('だ') else 'て')
        actions = f'{deed["object"]}を、前は{linked}、今回は{deed["did"]}と伺いました。'
    return actions


def _plain_prior(current, records):
    from publish_governance import parse_iso_utc

    if len(records) != 1:
        return None
    prior = records[0]
    past = prior.get('original') or {}
    before, after = (parse_iso_utc(r.get('created_at')) for r in (past, current))
    if (not before or not after or before >= after or not current.get('category')
            or not past.get('category') or prior.get('answers')
            or prior.get('interpretation_corrections') or prior.get('user_frame_feedback')):
        return None
    return past, before, after


def _prior_context(current, records):
    earlier = _plain_prior(current, records)
    if not earlier or current['category'] != earlier[0]['category']:
        return None
    return earlier


def _latest_preparation(current, records, topic, read):
    """A retrieval rank is not a date. Use the latest comparable entry in JST.

    Only compare multiple hits when the occasion has an explicit date.
    Do not reach past an answer, correction or ambiguous timestamp.
    """
    if len(records) <= 1:
        return _prior_context(current, records)
    dated = _EVENT_DAY.fullmatch(topic)
    if not dated:
        return None
    latest = None
    tied = False
    for row in records:
        context = _plain_prior(current, [row])
        if not context:
            return None
        past, before, after = context
        if current['category'] != past['category']:
            continue
        earlier = read(past)
        if not earlier:
            # An unparsed entry about this event might change its meaning.
            if dated['event'] in (past.get('memo') or ''):
                return None
            continue
        if not _same_occasion(topic, earlier[0], after, before):
            continue
        if latest is None or before > latest[1]:
            latest, tied = context, False
        elif before == latest[1]:
            tied = True
    return None if tied else latest


def _receive_practice(current, records, visible):
    now = _practice(current)
    if not now:
        return None
    topic, degree, feeling, deed = now
    state = degree + feeling
    wish = _practice_wish(topic)
    written = current['memo'] + current['memo_action']
    unsupported = (_UNWRITTEN_RESULT.search(visible)
                   or any(match[0] not in written for match in _INFERRED_PRACTICE.finditer(visible))
                   or adds_feeling_interpretation(visible, written))
    if not records:
        if not (unsupported or _PRIOR.search(visible) or _wrong_degree(degree, visible)
                or topic not in visible or deed[0] not in visible or state not in visible):
            return None
        if wish:
            return f'{topic}、{state}なのですね。{deed[0]}と伺いました。' + wish
        return f'{topic}、{state}なのですね。{deed[0]}ことも、聞かせてくださってありがとうございます。'

    # Compare one strictly earlier, uncorrected record about the same concern
    # and object. No continuity or causal effect is inferred between dates.
    context = _latest_preparation(current, records, topic, _practice)
    if context is None:
        return None
    past, before, after = context
    last = _practice(past)
    if (not last or last[2] != feeling or last[3]['object'] != deed['object']
            or not _same_occasion(topic, last[0], after, before)):
        return None
    _, earlier_degree, _, previous = last
    earlier = earlier_degree + feeling
    if (len(records) == 1 and not unsupported and _PRIOR.search(visible) and topic in visible
            and previous[0] in visible and deed[0] in visible
            and visible.find(previous[0]) <= visible.rfind(deed[0])
            and earlier in visible and state in visible
            and visible.find(earlier) <= visible.rfind(state)):
        return None
    actions = _practice_actions(deed, previous)
    if earlier == state:
        opening = f'{topic}、前のときと同じように{state}なのですね。'
    elif not degree:
        direction = '強い' if earlier_degree in ('少し', 'ちょっと') else '小さい'
        opening = f'{topic}、以前よりも今回は{feeling}が{direction}のですね。'
    else:
        opening = f'{topic}、以前は{earlier}で、今回は{state}なのですね。'
    return opening + actions + wish


_CONTRAST = r'(?:です)?(?:[。！]\s*(?:でも|ただ|けれど)?|だけど|けど|ですが|けれども?)[、，,]?\s*'
_SHARED_NEWS = re.compile(
    rf'(?P<peer>{_SENDER})(?:が(?P<result>合格|優勝|入賞|受賞|卒業)して|'
    r'の(?P<settled>就職|転職|進学|入学|採用|留学|出場|出演)が決まって)[、，,]?'
    rf'(?:私(?:は|も))?(?:嬉|うれ)し(?P<tense>い|かった){_CONTRAST}'
    r'(?P<day>明日|明後日|今日|来週|今度)の(?:自分|私|わたし|僕)の'
    r'(?P<event>試験|面接|発表|本番|大会|試合|審査|入試|受験|オーディション)(?:が|は)(?P<mood>心配|不安)(?:だ|です)?')
_EVENT_NAME = (
    r'(?P<event>発表|発表会|演奏会|講演|面接|プレゼン|報告会|'
    r'説明会|試験|大会|試合|本番|スピーチ|面談|研修|授業|オーディション|(?:初めての)?(?:国内|海外)?旅行)'
)
_OCCASION = (rf'(?P<occasion>(?:{_EVENT_WHEN})?{_EVENT_NAME}'
             r'(?:を(?:受ける|する)の|に(?:出る|参加する)の)?)')
# Only an explicit move identifies an earlier time as the same event.
# Two records with different times alone cannot establish this.
_MOVED_FEELINGS = (
    r'(?:(?:(?P=event)(?:が|は))?楽しみ' + _CONTRAST + r'(?P<concern>.+)|'
    r'(?P<first>[^。！？]{1,72}?(?:不安|心配))' + _CONTRAST + r'(?P=event)(?:が|は)楽しみ(?:です|だ)?)')
_MOVED_EVENT = re.compile(
    rf'(?P<occasion>(?P<day>{_DAY_TEXT})の{_EVENT_NAME})(?:の(?:時間|開始時刻))?[がは][、，]?'
    rf'(?P<slot>{_CLOCK_TEXT})から(?P<new>{_CLOCK_TEXT})に'
    r'(?:変更にな(?:った|りました)|変わ(?:った|りました))。\s*' + _MOVED_FEELINGS)
_BEFORE_MOVE = rf'(?P<old>(?P<day>{_DAY_TEXT})(?:の?(?P<slot>{_SLOT_TEXT}))?)'
_AFTER_MOVE = (
    rf'(?P<new>(?P<new_day>{_DAY_TEXT})(?:の?(?P<new_slot>{_SLOT_TEXT}))?)'
    r'(?:にな(?:った|りました)|(?:に|へ)(?P<change>(?:変更|延期|前倒し)(?:にな(?:った|りました)|され(?:た|ました))|'
    r'(?:変わ|早ま)(?:った|りました)|延び(?:た|ました)))。\s*' + _MOVED_FEELINGS)
_MOVE_BY_DAY = (
    re.compile(rf'{_BEFORE_MOVE}の{_EVENT_NAME}[がは][、，]?{_AFTER_MOVE}'),
    re.compile(rf'{_EVENT_NAME}(?:の(?:日程|日時))?[がは][、，]?{_BEFORE_MOVE}から{_AFTER_MOVE}'),
)


class _ScheduleChange(NamedTuple):
    scene: re.Match
    previous_occasion: str
    updated_occasion: str
    announcement: str


def _schedule_change(memo):
    """Use the original date/time for comparison only, never as a second event."""
    moved = _MOVED_EVENT.fullmatch(memo)
    if moved:
        if _event_slot(moved['new']) in (None, _event_slot(moved['slot'])):
            return None
        old, new = (moved['day'] + moved[key] for key in ('slot', 'new'))
        announcement = f'{moved["occasion"]}は{moved["slot"]}から{moved["new"]}に変わったのですね。'
    else:
        moved = next((m for pattern in _MOVE_BY_DAY if (m := pattern.fullmatch(memo))), None)
        if not moved or _event_slot(moved['new_slot']) is None:
            return None
        delta = _DAY_OFFSET[moved['new_day']] - _DAY_OFFSET[moved['day']]
        change = moved['change'] or ''
        if (not delta or (delta < 0 and change.startswith(('延期', '延び')))
                or (delta > 0 and change.startswith(('早ま', '前倒し')))):
            return None
        old, new = moved['old'], moved['new']
        announcement = f'{moved["event"]}は{old}から{new}に変わったのですね。'
    event = moved['event']
    return _ScheduleChange(moved, f'{old}の{event}', f'{new}の{event}', announcement)


_EVENT_PREFIX = re.compile(_OCCASION)
_PREPARING = re.compile(_OCCASION + r'(?:が|は)楽しみ' + _CONTRAST + r'(?P<concern>.+)')
_CONCERN_FIRST = re.compile(
    r'(?P<concern>[^。！？]{1,72}?(?:不安|心配))' + _CONTRAST + _OCCASION + r'(?:が|は)楽しみ(?:です|だ)?')
_DATED_CONCERN = re.compile(
    _OCCASION + r'で[、，,]?(?P<concern>[^。！？]{1,72}?(?:不安|心配))' + _CONTRAST
    + r'(?P=event)(?:が|は)楽しみ(?:です|だ)?')


def _two_levels(record):
    from .natural_reply import _paired_strengths

    if (record.get('emotions') not in (['不安', '喜び'], ['喜び', '不安'])
            or not all(isinstance(item, dict) for item in record.get('emotion_details') or [])):
        return None
    return _paired_strengths(record, '不安')


def _news_and_exam(memo, action, levels):
    """Require the sender and reported result to agree with the writer's first thought."""
    news, message = _SHARED_NEWS.fullmatch(memo), _CONTACT.fullmatch(action)
    if not news or not message or message['sender'] != news['peer']:
        return None
    result = (news['settled'] + r'が決ま(?:った|りました)' if news['settled'] else
              news['result'] + r'(?:した|しました)')
    if not re.fullmatch(result + r'(?:よ)?', message['words']):
        return None
    who = _RELATIVE_ADDRESS[news['peer']]
    heard = f'{who}から「{message["words"]}」と{message["kind"]}が届いて'
    joy = _DEGREE[levels['喜び']] + '嬉し' + news['tense']
    subject = f'{news["day"]}はご自身の{news["event"]}があって'
    worry = _DEGREE[levels['不安']] + news['mood']
    if levels['不安'] == 'strong':
        return (f'{heard}、{joy}のですね。'
                f'{subject}、{worry}だというお気持ちも、Emlisに伝わりました。')
    return (f'{heard}、{joy}と伺い、Emlisも一緒に喜んでいます。'
            f'{subject}、{worry}なのですね。')


# A concern about making a mistake is not a correction to a previous
# record. Only an entire explicitly prospective clause can have this sense.
_MISTAKE = r'(?:(?:途中|本番|人前|演奏中)で|(?:途中|演奏中)に)?間違えないか'
_SPEECH_TOPIC = re.compile(r'(?:人前で|質問に)?うまく(?:話せる|答えられる|伝えられる)か')
_PREPARATION_CONCERN = re.compile(
    rf'(?P<topic>{_MISTAKE}|'
    r'(?:(?:飛行機|電車|新幹線|バス|列車|船)に)?乗り遅れないか|'
    r'(?:(?:時間|場所|行き先|乗り場|道|順番|手順|ルール)を)間違えないか)'
    r'(?P<degree>少し|ちょっと|とても|すごく|かなり)?(?P<feeling>心配|不安)(?:です|だ)?')
_RESEARCHED = re.compile(r'(?P<object>[^「」『』はがも。！？、，\s]{1,36})を(?P<did>調べた|確かめた)')
_MUSIC_PREPARATION = re.compile(
    r'(?:ピアノ|ギター|フルート|バイオリン|ヴァイオリン|楽器|演奏|課題曲|曲|歌)を練習した|'
    r'(?:楽譜|譜面|曲順|歌詞)を(?:見直した|読んだ|読み返した|確認した|確かめた)')
_TRIP_PREPARATION = re.compile(
    r'(?:(?:空港|駅|港|会場|ホテル|目的地)(?:まで|へ)の(?:行き方|道順|経路|所要時間)|'
    r'(?:(?:電車|飛行機|新幹線|バス|列車|船)の)?(?:出発時刻|出発時間|時刻表|発車時刻|乗り場|搭乗時間|乗り換え))'
    r'を(?:確認した|調べた|見直した|確かめた)')


_RULES_PREPARATION = re.compile(
    r'(?:ルール|規則|競技規則|競技のルール|競技の手順|流れ|手順)を(?:確認した|調べた|見直した|確かめた|読み返した)')
_SPEECH_PREPARATION = re.compile(
    r'(?:資料|原稿|台本|スライド|話す内容)を(?:(?:声に出して)?(?:読んだ|読み直した|読み返した)|'
    r'確認した|見直した|書き直した|まとめた)')
_SPEECH_EVENTS = ('説明会', '発表', '報告会', '講演', 'プレゼン', 'スピーチ')
_MUSIC_EVENTS = ('演奏会', '発表会', '本番')
_SPORT_EVENTS = ('試合', '大会')


def _preparation_group(event, action):
    if event in _MUSIC_EVENTS and _MUSIC_PREPARATION.fullmatch(action):
        return 'music'
    if event.endswith('旅行') and _TRIP_PREPARATION.fullmatch(action):
        return 'travel'
    # Compare distinct materials only within a single occasion. A document
    # for another meeting or a rule from another contest is not a match.
    material = action.removeprefix(event + 'の')
    if event in _SPORT_EVENTS:
        # Only a matching event prefix qualifies 流れ or 手順 as preparation.
        if material == action and material.startswith(('流れを', '手順を')):
            return None
        if _RULES_PREPARATION.fullmatch(material):
            return 'rules'
    if event in _SPEECH_EVENTS and _SPEECH_PREPARATION.fullmatch(material):
        return 'speech'
    return None


# The action field may report a change to a practice session. Its dates
# never identify the occasion to which the two feelings belong.
_REHEARSAL_DATE = rf'(?:{_DAY_TEXT})(?:の?(?:{_SLOT_TEXT}))?'
_DATE_SLOT = re.compile(_BEFORE_MOVE)
_REHEARSAL = re.compile(
    rf'(?P<notice>(?:(?P<when>{_REHEARSAL_DATE})の)?(?:(?P<partner>{_SENDER})との)?'
    r'(?P<object>(?:(?:原稿|台本)の)?読み合わせ|発表練習|チーム練習|合同練習|'
    r'合奏練習|音合わせ|リハーサル|練習)[はが][、，]?'
    rf'(?:(?:(?P<old>{_REHEARSAL_DATE})から)?(?P<new>{_REHEARSAL_DATE})(?:に|へ))?'
    r'(?P<change>(?:変更|延期|前倒し|中止)(?:にな(?:った|りました)|され(?:た|ました))|'
    r'(?:変わ|早ま)(?:った|りました)|延び(?:た|ました)))'
    r'(?:。\s*(?P<hope>(?:(?:家|自宅|学校|部屋)で)?'
    r'(?P<goal>[^「」『』はがも。！？、，\s]{1,30}を(?:練習|確認)したい)(?:です)?))?')


def _rehearsal_group(event, topic, change):
    """Require a consistent schedule, a matching kind of event, and an explicit wish if present."""
    if change['when'] and change['old']:
        return None
    before, after = change['old'] or change['when'], change['new']
    verb = change['change']
    if (after and verb.startswith('中止')) or (not after and verb.startswith(('変わ', '変更'))):
        return None
    dates = []
    for when in (before, after):
        if when:
            # Use the same day and clock interpretation as the main event.
            value = _DATE_SLOT.fullmatch(when)
            if not value:
                return None
            slot = _event_slot(value['slot'])
            if slot is None:
                return None
            dates.append((_DAY_OFFSET[value['day']], slot))
    if len(dates) == 2:
        (first, start), (second, end) = dates
        if first == second and not (isinstance(start, tuple) and isinstance(end, tuple)):
            return None
        if (dates[0] == dates[1] or (dates[0] < dates[1] and verb.startswith(('前倒し', '早ま')))
                or (dates[0] > dates[1] and verb.startswith(('延期', '延び')))):
            return None
    label = change['object']
    if (event in _SPEECH_EVENTS and label in ('読み合わせ', '原稿の読み合わせ', '台本の読み合わせ',
                                              '発表練習', '練習', 'リハーサル')
            and _SPEECH_TOPIC.fullmatch(topic)):
        group = 'speech'
    elif (event in _MUSIC_EVENTS and label in ('合奏練習', '音合わせ', '合同練習', '練習', 'リハーサル')
          and re.fullmatch(_MISTAKE, topic)):
        group = 'music'
    elif (event in _SPORT_EVENTS and label in ('チーム練習', '合同練習', '練習')
          and topic in ('ルールを間違えないか', '手順を間違えないか', '順番を間違えないか')):
        group = 'rules'
    else:
        return None
    # Reuse only the object/verb compatibility check. Keep the original
    # desired action, including its modality, for the reply.
    if change['goal'] and _preparation_group(event, change['goal'].removesuffix('い')) != group:
        return None
    return group


def _rehearsal_change(action):
    message = _CONTACT.fullmatch(action)
    return _REHEARSAL.fullmatch(message['words'] if message else action)


def _rehearsal_message(message):
    sender = message['sender']
    who = sender if sender in ('先輩', '後輩', '上司') else _RELATIVE_ADDRESS[sender]
    return f'{who}から「{message["words"]}」という{message["kind"]}が届いた'


def _rehearsal_report(change, action):
    message = _CONTACT.fullmatch(action)
    if message:
        return _rehearsal_message(message) + 'のですね。'
    notice = change['notice']
    partner = change['partner']
    if partner and partner not in ('先輩', '後輩', '上司'):
        notice = notice.replace(partner + 'との', _RELATIVE_ADDRESS[partner] + 'との', 1)
    for polite, plain in (('りました', 'った'), ('されました', 'された'), ('延びました', '延びた')):
        if notice.endswith(polite):
            notice = notice.removesuffix(polite) + plain
            break
    return notice + 'と伺いました。'


def separate_rehearsal_notice(occasion, topic, action):
    """With two explicit speakers, keep the notice separate and do not assign an unstated wish."""
    scene = _EVENT_PREFIX.fullmatch(occasion)
    change = _rehearsal_change(action)
    if (scene and scene['day'] and _event_slot(scene['slot']) is not None and change and not change['hope']
            and _rehearsal_group(scene['event'], topic, change)):
        return _rehearsal_report(change, action)


# Use the corresponding activity only to check the event and material.
# Keep the negative predicate and its tense intact for the response.
_ATTEMPT_VERBS = {
    '読み直せ': '読み直した', '読み返せ': '読み返した', '読め': '読んだ', '見直せ': '見直した',
    '練習でき': '練習した', '確認でき': '確認した', '確かめられ': '確かめた',
}
_UNFINISHED_VERBS = {
    '読み直して': '読み直した', '読み返して': '読み返した', '読んで': '読んだ', '見直して': '見直した',
    '練習して': '練習した', '確認して': '確認した', '調べて': '調べた',
}
_MISSED_PREPARATION = re.compile(
    r'(?:昨日は[、，]?)?(?:まだ)?(?P<object>[^「」『』はがも。！？、，\s]{1,30})(?:を(?:まだ)?|はまだ)'
    r'(?P<did>(?P<aloud>声に出して)?(?:'
    rf'(?P<attempt>{"|".join(_ATTEMPT_VERBS)})(?:なかった|ていない|ていなかった)|'
    rf'(?P<pending>{"|".join(_UNFINISHED_VERBS)})(?:いない|いなかった)))(?:です)?')


def _preparation_status(action):
    """Drop only politeness, retaining both the tense and the potential form."""
    for polite, plain in (('いませんでした', 'いなかった'), ('いません', 'いない'), ('ませんでした', 'なかった')):
        if action.endswith(polite):
            action = action[:-len(polite)] + plain
            break
    return re.sub(r'^今日は[、，]?', '', action)


def _receive_encouragement(current, memo, action, text, visible):
    # Hearing 「頑張ってね」 does not say how the recipient felt about it.
    message, concern = _CONTACT.fullmatch(action), _CONCERN.fullmatch(memo)
    degree = _degree(current, '不安')
    if (not message or not concern or degree is None or not re.fullmatch(
            r'(?:(?:明日|今日)(?:も|は)?)?(?:頑張って|がんばって|応援してる|応援している)(?:ね|よ)?',
            message['words'])):
        return None
    scene = _EVENT_PREFIX.match(concern['topic'])
    if (not scene or _event_slot(scene['slot']) is None
            or not re.fullmatch(r'で(?:質問に)?うまく(?:話せる|答えられる|伝えられる)か',
                                concern['topic'][scene.end():])):
        return None
    who = message['sender']
    sender = who if who in ('先輩', '後輩', '上司') else _RELATIVE_ADDRESS[who]
    state = (concern['degree'] or degree) + concern['feeling']
    topic = concern['topic']
    result = (f'{sender}から「{message["words"]}」という{message["kind"]}が届いたと伺いました。'
              f'{topic}、{state}なのですね。' + _practice_wish(topic))
    return result if result != text else None


def _mixed_practice(record, *, moved=None):
    """Two first-person feelings and any explicitly reported preparation."""
    memo, action = _preparation_fields(record)
    # Both orders refer to one occasion. When it is dated in the concern,
    # require the second clause to repeat that event, not a different one.
    scene = (moved.scene if moved else
             _PREPARING.fullmatch(memo) or _DATED_CONCERN.fullmatch(memo) or _CONCERN_FIRST.fullmatch(memo))
    if not scene:
        return None
    if scene.re is _CONCERN_FIRST and _EVENT_PREFIX.match(scene['concern']):
        # e.g. 説明会でうまく話せるか不安。でも、発表が楽しみ。
        return None
    levels = _two_levels(record)
    words = scene['concern'] or scene['first']
    prospective = _PREPARATION_CONCERN.fullmatch(words)
    concern = prospective or _CONCERN.fullmatch(words)
    if not levels or not concern or concern['degree'] or _event_slot(scene['slot']) is None:
        return None
    occasion = moved.previous_occasion if moved else scene['occasion']
    if moved:
        named = re.search(_EVENT_NAME + r'(?:で|に|の)', concern['topic'])
        if '別の' in concern['topic'] or (named and named['event'] != scene['event']):
            return None
    if not action and moved:
        # Actions are optional. Only an explicit concern attached to the
        # named activity can stand alone, without guessing any preparation.
        if (scene['event'] in ('発表', 'プレゼン', 'スピーチ', '報告会', '面接', '説明会', '講演')
                and _SPEECH_TOPIC.fullmatch(concern['topic'])):
            return occasion, concern['topic'], concern['feeling'], None, levels, None
        return None
    rehearsal = _rehearsal_change(action)
    if rehearsal:
        group = _rehearsal_group(scene['event'], concern['topic'], rehearsal)
        if not group or moved or not scene['day']:
            return None
        return occasion, concern['topic'], concern['feeling'], rehearsal, levels, group
    action = _preparation_status(action)
    missed = _MISSED_PREPARATION.fullmatch(action)
    material = action
    if missed:
        verb = (_ATTEMPT_VERBS[missed['attempt']] if missed['attempt']
                else _UNFINISHED_VERBS[missed['pending']])
        if missed['aloud'] and not verb.startswith('読'):
            return None
        material = missed['object'] + 'を' + (missed['aloud'] or '') + verb
    group = _preparation_group(scene['event'], material)
    if ((words.startswith('ルールを') and group != 'rules')
            or ((prospective or scene['event'].endswith('旅行')) and not group)):
        return None
    deed = missed or _PRACTICED.fullmatch(action) or (group and _RESEARCHED.fullmatch(action))
    if (not deed
            or (not missed and not _independent_action(dict(record, memo_action=action)))
            or not source_context_allows_finite_hints('' if prospective else words, action)
            or re.search(rf'{_SENDER}|他人|相手|誰|彼|昨日|明日|今日|来週|今度|前回|次回|代わりに|ために',
                         concern['topic'] + deed['object'])
            or not (group or scene['event'] in deed['object'] or re.fullmatch(
                r'原稿|資料|台本|内容|受け答え|自己紹介|話す内容|課題曲|演奏|スピーチ', deed['object']))):
        return None
    if missed and not group:
        if (scene['event'] not in ('発表', 'プレゼン', 'スピーチ', '報告会', '面接', '説明会', '講演')
                or not re.fullmatch(r'(?:' + scene['event'] + r'の)?(?:原稿|台本|資料|スライド|話す内容|受け答え|自己紹介)',
                                    missed['object'])):
            return None
    return occasion, concern['topic'], concern['feeling'], deed, levels, group


def _earlier_preparation(record):
    # A previous rescheduling reports the time *after* that change. A new
    # rescheduling can only refer back to it via its original time.
    moved = _schedule_change(_preparation_fields(record)[0])
    previous = _mixed_practice(record, moved=moved)
    if not moved or not previous:
        return previous
    if previous[3] is not None:
        return (moved.updated_occasion, *previous[1:])


def _different_time_only(current, occasion, records, *, compare_dates=False):
    """Keep the current entry alone if every retrieved event has another time."""
    dated = _EVENT_DAY.fullmatch(occasion)
    if not dated:
        return False
    for row in records:
        context = _plain_prior(current, (row,))
        if not context:
            return False
        past, before, after = context
        previous = _earlier_preparation(past)
        earlier = _EVENT_DAY.fullmatch(previous[0]) if previous else None
        if (not earlier or not (compare_dates or dated['slot'] or earlier['slot'])
                or dated['event'] != earlier['event']
                or _same_occasion(occasion, previous[0], after, before)):
            return False
    return True


_ACTION_PAIR = re.compile(
    r'(?P<first>[^。！？\n]{1,70}?)(?:。\s*(?:でも|ただ|けれど)?|けど|けれども?|が)[、，]?'
    r'(?P<second>[^。！？\n]{1,70})')


def _preparation_progress(current, moved):
    """Keep both parts of a report. Completing a step says nothing about relief."""
    _, action = _preparation_fields(current)
    pair = _ACTION_PAIR.fullmatch(action)
    if not pair:
        return None
    first, second = pair['first'], pair['second']
    prior = _mixed_practice(dict(current, memo_action=first), moved=moved)
    if not prior or not prior[5]:
        return None
    deed = prior[3]
    if deed.re is _REHEARSAL:
        return None
    if first.startswith('昨日は') and second.startswith('今日は') and deed.re is _MISSED_PREPARATION:
        # An omitted object is recoverable only for the exact same operation.
        if not deed['attempt'] or deed['aloud']:
            return None
        done = _ATTEMPT_VERBS[deed['attempt']]
        possible = deed['attempt'] + 'た'
        verb = second.removeprefix('今日は').lstrip('、，')
        verb = verb.removeprefix(deed['object'] + 'を')
        if verb == possible[:-1] + 'ました':
            verb = possible
        if verb not in (done, possible):
            return None
        return prior, f'{deed[0].removesuffix("です")}ものの、今日は{verb}と伺いました。'
    if (prior[5] == 'speech' and deed.re is _PRACTICED
            and deed['did'] in ('読んだ', '読み直した', '読み返した', '見直した')
            and re.fullmatch(r'まだ声に出して(?:練習できて|練習して|読めて|読んで)いない',
                             _preparation_status(second)) and not second.startswith('今日は')):
        return prior, f'{deed[0]}ものの、{_preparation_status(second)}と伺いました。'
    return None


def _receive_mixed_practice(current, records, text, visible, moved):
    """Never infer improvement from practice, nor rank two different feelings."""
    now = _mixed_practice(current, moved=moved)
    progress = ''
    if not now:
        pair = _preparation_progress(current, moved)
        if not pair:
            return None
        now, progress = pair
    occasion, topic, mood, deed, levels, group = now
    joy, worry = _DEGREE[levels['喜び']] + '楽しみ', _DEGREE[levels['不安']] + mood
    event_name = moved.scene['event'] if moved else occasion
    opening = f'{event_name}が{joy}な一方で、{topic}、{worry}なのですね。'
    if levels['不安'] != 'weak' and levels['喜び'] == 'weak':
        opening = f'{event_name}が{joy}で、{topic}、{worry}な気持ちもあるのですね。'
    missed = deed is not None and deed.re is _MISSED_PREPARATION
    rehearsal = deed is not None and deed.re is _REHEARSAL
    if rehearsal:
        progress = _rehearsal_report(deed, _preparation_fields(current)[1])
        if levels['不安'] == 'weak' and levels['喜び'] == 'strong':
            opening = f'{event_name}が{joy}で、{topic}、{worry}なお気持ちもあるのですね。'
    today = '今日は' if (current.get('memo_action') or '').strip().startswith('今日は') else ''
    actions = progress
    if deed and not progress:
        actions = f'{today}{deed[0].removesuffix("です")}と伺いました。'
    contrast = ''
    distinct_time = bool(records) and _different_time_only(
        current, occasion, records, compare_dates=bool(moved or rehearsal))
    if distinct_time:
        records = ()
    if records and group and (prior := _plain_prior(current, records)):
        # A related record in another category does not license a comparison.
        # The two feelings and preparation in today's entry still stand alone.
        if prior[0]['category'] != current['category']:
            records = ()
    if records:
        context = _latest_preparation(current, records, occasion, _earlier_preparation)
        if not context:
            return None
        earlier, before, after = context
        last = _earlier_preparation(earlier)
        if (not last or not _same_occasion(occasion, last[0], after, before)
                or last[1:3] != (topic, mood)):
            return None
        separate = (bool(moved or progress) or missed or last[3].re in (_MISSED_PREPARATION, _REHEARSAL)
                    or bool(today) or earlier['memo_action'].strip().startswith('今日は'))
        if separate:
            if (not _EVENT_DAY.fullmatch(occasion) or '昨日' in last[3][0]
                    or (deed and last[3]['object'] != deed['object'] and not (group and group == last[5]))):
                return None
            # Anchor the comparison to the earlier words. A quoted 今日は
            # there belongs to that entry, never to the present observation.
            previous = earlier['memo_action'].strip().removesuffix('。')
        elif last[3]['object'] == deed['object']:
            actions = _practice_actions(deed, last[3])
        elif group and last[5] == group:
            # The two deeds differ. Do not transfer yesterday's verb to
            # today's object, or make the deed the cause of the change.
            past_action, this_action = (r['memo_action'].strip().removesuffix('。') for r in (earlier, current))
            actions = f'前は「{past_action}」、今回は「{this_action}」と伺いました。'
        else:
            return None
        prior = last[4]
        scale = ('weak', 'medium', 'strong')

        def change(label):
            a, b = scale.index(prior[label]), scale.index(levels[label])
            return '同じくらい' if a == b else '大きく' if a < b else '小さく'

        positive, negative = change('喜び'), change('不安')
        # For several records name the comparison instead of implying
        # the two latest hits are about the same event.
        reference, prior_time, same_time = '前の記録', '前のとき', '前'
        if separate:
            message = _CONTACT.fullmatch(previous) if last[3].re is _REHEARSAL else None
            prior_words = '、' + _rehearsal_message(message) if message else f'「{previous}」'
            reference = prior_time = same_time = f'以前{prior_words}と書かれたとき'
        elif len(records) > 1:
            previous = last[3][0]
            reference = prior_time = same_time = f'{previous}とき'
            actions = f'今回も{deed[0]}のですね。' if previous == deed[0] else f'今回は{deed[0]}と伺いました。'
        if positive == negative:
            contrast = (f'どちらの気持ちも、{prior_time}と同じくらいなのですね。'
                        if positive == '同じくらい' else
                        f'{reference}と比べると、どちらの気持ちも{positive}なっていますね。')
        elif '同じくらい' in (positive, negative):
            same, other, direction = (('楽しみな気持ち', mood, negative) if positive == '同じくらい'
                                      else (mood, '楽しみな気持ち', positive))
            contrast = f'{same}は{same_time}と同じくらいで、{other}は前よりも{direction}なっていますね。'
        else:
            contrast = f'{reference}と比べると、楽しみな気持ちは{positive}、{mood}は{negative}なっていますね。'
    if rehearsal and deed['hope']:
        wish = f'「{deed["hope"]}」というお気持ちも伝わりました。その時間が取れるよう、Emlisも願っています。'
    elif group == 'travel' and topic.endswith('乗り遅れないか'):
        wish = '安心して旅に出られるよう、Emlisも願っています。'
    elif group == 'rules' and topic.endswith('間違えないか'):
        event = '試合' if '試合' in occasion else '大会'
        wish = f'少しでも落ち着いて{event}を迎えられるよう、Emlisも応援しています。'
    elif group == 'music' and topic.endswith('間違えないか'):
        if '演奏会' in occasion:
            wish = '演奏を楽しめるよう、Emlisも応援しています。'
        else:
            event = '発表会' if '発表会' in occasion else '本番'
            wish = f'少しでも落ち着いて{event}を迎えられるよう、Emlisも応援しています。'
    else:
        wish = _practice_wish(topic) or f'その{mood}が少しでも和らぐよう、Emlisも願っています。'
    if moved:
        # Keep the timetable separate from the object of anticipation.
        opening = moved.announcement + actions + f'{event_name}を{joy}にしながらも、{topic}、{worry}なのですね。'
        actions = ''
    received = opening + contrast + actions + wish
    if text == received:
        return None
    if (not records and not moved and not progress and not missed and not distinct_time and not today
            and all(part in visible for part in (occasion, joy, topic, worry, deed[0], 'Emlis'))
            and not _UNWRITTEN_RESULT.search(visible) and not _INFERRED_PRACTICE.search(visible)
            and not (group and re.search(r'慎重|前向き|自信|真剣|昨日|特別なもの|地道な努力', visible))
            and not _PRIOR.search(visible) and not adds_feeling_interpretation(visible, current['memo'])):
        return None
    return received


_REFLECTED_APPRAISAL = re.compile(
    r'(?P<time>あの頃|あのころ|その頃|そのころ|あのとき|あの時|当時)は[、，,]?'
    r'(?P<unsaid>(?:気持ちを|本音を|思いを)?(?:素直に|うまく|正直に)?(?:言え|話せ|伝えられ)なかった)'
    r'(?:けど|けれど|けれども|が)[、，,]?(?P<mood>(?:実は|本当は)?(?:寂し|さびし|悲し|悔し|つら)かった)(?:。\s*'
    r'(?P<words>(?:そんな|あの頃の|当時の)自分(?:自身)?(?:も|は|のことは)'
    r'(?:(?:嫌い|きらい)(?:じゃ|では)ない|好き)(?:です)?))?')
_APPRAISAL_CLAIM = re.compile(r'好き|受け入れ|許せ|乗り越え|成長|前向き|肯定|自己否定|嫌い|きらい')


def _receive_reflection(memo, text):
    """Neither 好き nor 嫌い is interchangeable with the writer's 嫌いじゃない."""
    statement = _REFLECTED_APPRAISAL.fullmatch(memo)
    if not statement:
        return None
    words = statement['words']
    if not words and not _APPRAISAL_CLAIM.search(text):
        return None
    if words:
        quoted = f'「{words}」'
        if (quoted in text and all(part in text for part in statement.groups())
                and not _APPRAISAL_CLAIM.search(text.replace(quoted, ''))):
            return None
    opening = f'{statement["time"]}は{statement["unsaid"]}けれど、{statement["mood"]}のですね。'
    if not words:
        return opening + 'あのときのお気持ちを聞かせてくださって、ありがとうございます。'
    return opening + f'「{words}」という言葉も、Emlisの心に残りました。'


_WRITER = r'(?:私|わたし|僕|ぼく)(?:自身)?は[、，,]?'
_MY_WISH = re.compile(
    _WRITER + r'(?:(?P<offer>(?:自分の)?(?:考え|意見)を(?:伝え|言い)|(?:助言|アドバイス)を?し)たかった|'
    r'(?P<hear>(?:ただ|まずは?)?(?:話|気持ち)(?:だけ)?を(?:聞|聴)いて(?:ほ|欲)しかった))(?:です)?')
_THEIR_WORDS = re.compile(
    r'(?:は|が)[、，,]?「(?P<words>(?:(?:アドバイス|助言|解決策)はいらない[。、])?'
    r'(?:ただ|まずは?)?(?:話|気持ち)(?:だけ)?を(?:聞|聴)いて(?:ほ|欲)しい|'
    r'(?:一緒に)?(?:解決策|解決方法|方法)を考えたい|(?:意見|考え)を聞かせてほしい|'
    r'(?:少し|とても)?(?:心配|不安)(?:だ|です)?)」(?:と|って)(?:言った|話した|言いました|話しました)')


def _consultation_words(memo, person):
    # Either order is possible. Never split the inside of the other person's quote.
    first, _, rest = memo.partition('。')
    start, _, last = memo.rpartition('。')
    wish = _MY_WISH.fullmatch(first)
    if wish:
        memo = rest.strip()
    elif wish := _MY_WISH.fullmatch(last):
        memo = start.strip()
    said = _THEIR_WORDS.fullmatch(memo, len(person)) if memo.startswith(person) else None
    return wish, said, memo


def _listening_account(memo, person):
    from .emlis_question import _LISTENER_IMPRESSION

    wish, said, thought = _consultation_words(memo, person)
    if wish and not wish['offer']:
        return None
    if said:
        return wish, f'、「{said["words"]}」と言われたのですね。'
    writer = re.match(_WRITER, thought)
    if not writer or not thought.startswith(person + 'が', writer.end()):
        return None
    impression = _LISTENER_IMPRESSION.fullmatch(thought, writer.end())
    if not impression or impression.end('thought') != len(thought):
        return None
    reading = impression['reading'] + (impression['opinion'] or '')
    verb = '思った' if impression['thought'].startswith('思') else '感じた'
    return wish, f'たとき、「{reading}」と{verb}のですね。'


def _earlier_listening(current, records, event):
    from .emlis_question import _focused_listener

    prior = _prior_context(current, records)
    if not prior:
        return ''
    older = _focused_listener((prior[0].get('memo_action') or '').strip().removesuffix('。'), '')
    if not older or not _listening_account((prior[0].get('memo') or '').strip().removesuffix('。'),
                                           older[2]['consultation']):
        return ''
    before, now = older[2], event[2]
    topic = now['about'] or now['topic']
    if (not topic or before['consultation'] != now['consultation']
            or (before['about'] or before['topic']) != topic or before['response'] == now['response']
            or re.search(r'今日|今回|その(?:とき|時)', before['response'] + now['response'])):
        return ''
    # A prior plan and today's action are separate occasions, not proof
    # of fulfilment. Never carry the earlier entry's "today" into this one.
    earlier = before['response']
    for end, link in [('聞いた', '聞き'), ('聴いた', '聴き'), ('控えた', '控え'), ('した', 'し')]:
        if earlier.endswith(end):
            return f'以前は{earlier.removesuffix(end)}{link}、今回は'
    return ''


def _conversation_follow(current, *, dialogue=''):
    from .natural_reply import _decision_feeling, _decision_follow

    labels = current.get('emotions') or []
    if len(labels) == 1 and (degree := _degree(current, labels[0])) is not None:
        # The quoted speakers can feel differently from the person who
        # recorded the exchange. Thank the writer for sharing their own part.
        if dialogue:
            if labels[0] == '喜び':
                joy = {'少し': '少しうれしいというお気持ち', '': '喜び', 'とても': '大きな喜び'}[degree]
                return f'{dialogue}と一緒に、ご自身の{joy}も聞かせていただけて、Emlisもうれしいです。'
            if labels[0] in ('不安', '悲しみ', '怒り'):
                if degree == '少し':
                    state = {'不安': '不安だ', '悲しみ': '悲しい', '怒り': '腹立たしい'}[labels[0]]
                    feeling = f'少し{state}というご自身のお気持ち'
                else:
                    strong = {'不安': '強い', '悲しみ': '深い', '怒り': '強い'}[labels[0]] if degree else ''
                    feeling = 'ご自身の' + strong + labels[0]
                return f'{dialogue}とともに伝えてくださった、{feeling}も、Emlisは気にかけています。'
            if labels[0] == '平穏':
                return f'{dialogue}とともに、ご自身が今{degree}穏やかな気持ちでいることも聞けて、Emlisはうれしいです。'
        return _decision_follow(current, '', different_choices=True)
    if len(labels) == 2 and len(set(labels)) == 2 and (feeling := _decision_feeling(current)):
        return f'ご自身の{feeling}も、Emlisに伝わりました。'


def _receive_numbered_contacts(current, memo, action):
    """An ordinal identifies only one call or message. Never fill gaps by proximity."""
    from .emlis_question import _CONSULT_PARTICIPANT, _NAMED_SUBJECT, _RECIPIENT

    digits = '一二三四五六七八九'
    number = rf'(?:[1-9１-９][0-9０-９]{{0,2}}|[{digits}]?十[{digits}]?|[{digits}])'

    def value(raw):
        if raw.isdecimal():
            return int(raw)
        tens, ten, ones = raw.partition('十')
        if not ten:
            return digits.index(raw) + 1
        return (digits.index(tens) + 1 if tens else 1) * 10 + (digits.index(ones) + 1 if ones else 0)

    contact = re.fullmatch(
        rf'(?:{_WRITER})?(?P<when>今朝|昨夜|朝|昼休み|昼|夕方|夜|午前中?|午後)(?:に|は)?[、，,]?'
        rf'(?P<person>{_CONSULT_PARTICIPANT})に(?P<before>電話を|(?:メール|メッセージ|LINE)を)?'
        rf'(?P<n>{number})(?P<unit>度|回|通)'
        r'(?P<end>(?:電話)?(?:し|かけ)(?:た|ました)|(?:(?:メール|メッセージ|LINE)を)?送(?:った|りました))', action)
    if not contact:
        return None
    before, end, unit = contact['before'] or '', contact['end'], contact['unit']
    if (bool(before) == end.startswith(('電話', 'メール', 'メッセージ', 'LINE'))
            or ('送' in end) == ('電話' in before + end)
            or ('電話' in before + end and unit == '通')):
        return None
    count = value(contact['n'])
    if count < 3:
        return None
    purpose = re.compile(
        rf'(?P<label>最初|最後|(?P<n>{number})(?P<unit>回|度|通)目)(?:の理由)?(?:に)?は[、，,]?'
        rf'(?P<wish>{_NAMED_SUBJECT}を(?:伝え|聞き|知らせ|確かめ|確認し|相談し|報告し|送り)たかった)'
        r'(?:から(?:だ|です)?|です)?')
    known = {}
    for part in memo.split('。'):
        note = purpose.fullmatch(part.strip())
        if not note:
            return None
        if note['n']:
            if (note['unit'] == '通') != (unit == '通'):
                return None
            index = value(note['n'])
        else:
            index = 1 if note['label'] == '最初' else count
        if index > count or index in known:
            return None
        known[index] = note['label'] + 'は' + note['wish']
    follow = _conversation_follow(current)
    if not follow:
        return None
    person = contact['person']
    who = person + 'さん' if person in ('伯父', '伯母', '叔父', '叔母') else _RECIPIENT.get(person, person)
    act = (before + contact['n'] + unit + end).replace('送りました', '送った').replace('ました', 'た')
    ordered = [known[k] for k in sorted(known)]
    detail = ''.join(s.removesuffix('たかった') + 'たくて、' for s in ordered[:-1]) + ordered[-1]
    return f'{contact["when"]}、{who}に{act}のですね。{detail}と伺いました。' + follow


def receive_joint_consultation(current):
    from .observation_consultation_turns import receive_joint

    memo, action = ((current.get(k) or '').strip().removesuffix('。') for k in ('memo', 'memo_action'))
    if 'と' in action and 'から' in action and '相談' in action and (follow := _conversation_follow(current)):
        return receive_joint(memo, action, follow, dialogue_follow=lambda scene: _conversation_follow(current, dialogue=scene))


def _receive_consultation(current, memo, action, records):
    """Keep the writer's wish, their reading of a wish and a reported wish distinct."""
    from .emlis_question import (
        _CONSULT_PARTICIPANT, _NAMED_SUBJECT, _RECIPIENT, _focused_listener,
    )
    from .natural_reply import _decision_feeling

    labels = current.get('emotions') or []
    follow = _conversation_follow(current)
    if not follow:
        return None

    if '訂正' in memo:
        from .observation_consultation_turns import receive_revision

        if revised := receive_revision(memo, action, follow, anxiety=_degree(current, '不安')):
            return revised

    if joint := receive_joint_consultation(current):
        return joint

    if action.count('相談') >= 2 or '相談' in memo or '戻' in action:
        from .observation_consultation_turns import receive_exchange

        earlier = _prior_context(current, records)
        return receive_exchange(current, memo, action, earlier[0] if earlier else None, follow)

    # When the writer sought advice, the other person's response must have
    # an explicit subject. A proposal doesn't prove the writer wanted one.
    asked = re.fullmatch(
        _WRITER + rf'(?P<person>{_CONSULT_PARTICIPANT})に(?P<topic>{_NAMED_SUBJECT})(?:について|のことで)'
        r'相談(?:した|しました)。\s*(?P=person)(?:は|が)[、，,]?'
        r'(?P<reply>(?:具体的な)?(?:提案|アドバイス|助言)を(?:した|しました)|'
        r'(?:黙って|最後まで|じっくり)?話を(?:聞|聴)(?:いた|きました))', action)
    if asked:
        person = asked['person']
        who = _RECIPIENT.get(person, person)
        wish, said, _ = _consultation_words(memo, person)
        if not wish or not wish['hear'] or not said:
            return None
        reply = asked['reply'].replace('しました', 'した').replace('きました', 'いた')
        feeling = _decision_feeling(current)
        return (f'{asked["topic"]}について相談すると、{who}は「{said["words"]}」と話し、{reply}のですね。'
                f'{wish["hear"]}というご自身の思いも、今の{feeling}も、Emlisに伝わりました。')

    event = _focused_listener(action, '')
    if not event:
        return None
    if '「' in memo or '『' in memo:
        from .observation_consultation_turns import receive_single_dialogue

        if heard := receive_single_dialogue(memo, event, follow):
            return heard
    details = event[2]
    person, response = details['consultation'], details['response']
    account = _listening_account(memo, person)
    if not account:
        return None
    wish, detail = account
    opening = event[0].removesuffix('て、' + response) + detail
    earlier = _earlier_listening(current, records, event)
    intent = ''
    if wish:
        offer = wish['offer'].removeprefix('自分の')
        intent = ('ご自身の' if offer.startswith(('意見', '考え')) else 'ご自身は') + offer + 'たい気持ちもありながら、'
    if labels == ['不安'] and _degree(current, '不安') != '少し' and not response.endswith('ことにした'):
        state = '強い不安' if _degree(current, '不安') else '不安'
        return (opening + earlier + intent + response + 'ことが、Emlisの心に残りました。'
                f'今の{state}が少しでも和らぎますように。')
    return opening + earlier + intent + response + 'のですね。' + follow.replace('今回の', '今の')


# A view of one's role and an interest in doing the work are distinct reasons.
# Require a causal link to the acceptance itself, never just a nearby feeling.
_ROLE_VIEW = (r'(?P<view>(?:部下|先輩|後輩|上司|同僚|社員|担当者)なら[、，,]?'
              r'(?:すぐに?|その場で|まずは?)?(?:応じる|対応する|返事をする|引き受ける)'
              r'(?:ものだ|べきだ|のが当然だ|のが当たり前だ))')
_WORK_WISH = (r'(?P<wish>(?:前から|以前から|ずっと|いつか)?(?:一度|一回)?'
              r'(?:自分で)?(?:やってみ|担当してみ|挑戦してみ)たかった)(?:お?仕事|業務)')
_ACCEPTANCE_MOTIVE = re.compile(
    rf'(?:{_ROLE_VIEW}と(?:思った|考えた)|{_WORK_WISH}だった)')
_ACCEPTANCE_LINK = re.compile(
    rf'(?:{_ROLE_VIEW}と(?:思い|考え|思って|考えて|(?:思った|考えた)(?:ので|から))|'
    rf'{_WORK_WISH}(?:なので|だから|だったので|だったから))[、，,]?引き受け(?:た|ました)')


class _Acceptance(NamedTuple):
    requester: str
    task: str
    when: str
    timing: str
    view: str
    wish: str


def _work_acceptance(record):
    from .emlis_question import _DECISION_SELF, _REQUEST_DATE, _REQUEST_NOUN, _WORK_PERSON

    memo, action = ((record.get(k) or '').strip().removesuffix('。') for k in ('memo', 'memo_action'))
    if '仕事' not in (record.get('category') or ()) or '引き受け' not in memo or '引き受け' not in action:
        return None
    statement = memo[re.match(_DECISION_SELF, memo).end():]
    reason = re.fullmatch(r'引き受けた(?:のは|理由は)[、，,]?(.+)から(?:だ|です)?', statement)
    motive = _ACCEPTANCE_MOTIVE.fullmatch(reason[1]) if reason else _ACCEPTANCE_LINK.fullmatch(statement)
    if not motive:
        return None
    accepted = re.fullmatch(
        _DECISION_SELF + _REQUEST_DATE + rf'(?P<who>{_WORK_PERSON})(?:から|に)[、，,]?'
        rf'(?P<task>{_REQUEST_NOUN})を(?:頼まれ|依頼され|お願いされ)'
        rf'(?:て[、，,]?|[、，,]|(?:た|ました)。\s*{_DECISION_SELF})'
        r'(?P<timing>その場で|すぐに?)?引き受け(?:た|ました)', action)
    if not accepted:
        return None
    return _Acceptance(accepted['who'], accepted['task'], accepted['request_date'] or '',
                       accepted['timing'] or '', motive['view'] or '', motive['wish'] or '')


def _receive_work_acceptance(current, records):
    now = _work_acceptance(current)
    if not now or not (follow := _conversation_follow(current)):
        return None
    earlier = _prior_context(current, records)
    prior = _work_acceptance(earlier[0]) if earlier else None
    # Compare only the same requester and task. The earlier date in the
    # writer's words was relative to that entry, not today's entry.
    past = ''
    if (prior and (prior.requester, prior.task) == (now.requester, now.task)
            and bool(prior.view) != bool(now.view)):
        basis = f'「{prior.view}」と考えて' if prior.view else prior.wish.removesuffix('かった') + 'くて'
        past = (f'以前、{prior.requester}から{prior.task}を頼まれたときは、'
                f'{basis}{prior.timing}引き受けたと伺いました。')
    date = now.when + '、' if now.when else ''
    if past:
        request = (now.when or '今回') + 'の依頼'
    else:
        request = f'{date}{now.requester}から頼まれた{now.task}'
    if now.view:
        scene = request + 'は' if past else f'{date}{now.requester}から{now.task}を頼まれたとき'
        timing = '、' + now.timing if now.timing else ''
        received = f'{scene}、「{now.view}」と考えて{timing}引き受けたのですね。'
    else:
        received = f'{request}を{now.timing}引き受けたのは、ご自身が{now.wish}からなのですね。'
    # The reason for accepting is not necessarily the reason for the emotion.
    if _degree(current, '不安') == 'とても' and now.wish:
        follow = 'その思いと、今の強い不安を、Emlisはどちらも大切に受け止めています。'
    if _degree(current, '悲しみ') == '少し':
        follow = '少し悲しい今のお気持ちも、Emlisに伝わりました。'
    return past + received + follow


class WorkReply(NamedTuple):
    origin: str
    task: str
    act: str
    reason: str
    index: int

    @property
    def key(self):
        return self.origin, self.task


class WorkGroup(NamedTuple):
    choices: tuple[WorkReply, ...]
    corrected: str = ''
    replaced: str = ''
    replacement: str = ''
    changed: bool = False

    @property
    def separate(self):
        return self.choices[0].origin != self.choices[1].origin

    @property
    def focus(self):
        # Preserve the selected target for an already-issued two-task
        # question. For several tasks, prefer an explicitly updated reply.
        if self.corrected:
            return next(r for r in self.choices if r.task == self.corrected)
        if self.replacement:
            changed = next(r for r in self.choices if r.task == self.replacement)
            if not changed.reason:
                return changed
        if len(self.choices) == 3:
            # A different reply in the same setting is a useful point of comparison.
            for item in self.choices:
                if not item.reason and sum(i.act == item.act for i in self.choices) == 1:
                    return item
        return next((r for r in self.choices if not r.reason), None)

    def with_reason(self, choice, reason):
        return self._replace(choices=tuple(
            row._replace(reason=reason) if row.key == choice.key else row for row in self.choices))


class WorkPair(NamedTuple):
    origin: str
    accepted: str
    declined: str
    accept_reason: str
    decline_reason: str
    corrected: str
    accept_index: int
    decline_index: int

    def group(self):
        return WorkGroup((WorkReply(self.origin, self.accepted, '引き受けた', self.accept_reason, self.accept_index),
                          WorkReply(self.origin, self.declined, '断った', self.decline_reason, self.decline_index)),
                         self.corrected)


def _work_reason_ok(reason):
    from .emlis_question import _OTHER_REPLY, authored_decision_reason
    from .cores.analysis.ordinary_choice_evidence import _OTHER_ACTOR

    return not reason or not (
        _OTHER_ACTOR.search(reason) or _OTHER_REPLY.search(reason)
        or re.search('私以外|実際は|本当は|仮に|もしも|代わりに|と聞いた|という話|作り話|架空', reason)
        or authored_decision_reason(reason + 'から') != reason)


def _separate_work_replies(lines, decision):
    """Only bind an unnamed response immediately following the matching request."""
    from .emlis_question import _DECISION_SELF, _REQUEST_NOUN, _STATED_REASON, _WORK_PERSON

    if len(lines) == 3:
        group = re.fullmatch(
            _DECISION_SELF + rf'(?P<a>{_WORK_PERSON})と(?P<b>{_WORK_PERSON})から(?:それぞれ)?'
            rf'(?P<task>{_REQUEST_NOUN})を(?:頼まれ|依頼され|お願いされ)(?:た|ました)', lines[0])
        if not group or group['a'] == group['b']:
            return None
        choices = []
        for i, line in enumerate(lines[1:], 1):
            target = rf"(?P<who>{group['a']}|{group['b']})(?:から)?の依頼[はを][、，,]?"
            for pattern in (target + _STATED_REASON, _STATED_REASON + target):
                if reply := re.fullmatch(_DECISION_SELF + pattern + decision, line):
                    break
            if not reply or not _work_reason_ok(reply['reason']):
                return None
            act = '引き受けた' if reply['act'].startswith('引き受け') else '断った'
            choices.append(WorkReply(reply['who'], group['task'], act, reply['reason'] or '', i))
        if choices[0].origin != choices[1].origin and choices[0].act != choices[1].act:
            return WorkGroup(tuple(choices))
        return None
    if len(lines) != 4:
        return None
    choices = []
    for i in (0, 2):
        extra = 'も?' if i else ''
        request = re.fullmatch(
            _DECISION_SELF + rf'(?P<who>{_WORK_PERSON})(?:に|から){extra}[、，,]?'
            rf'(?P<task>{_REQUEST_NOUN})を(?:頼まれ|依頼され|お願いされ)(?:た|ました)', lines[i])
        if not request or re.search('何|誰|仮定|伝聞|作り話|架空', lines[i]):
            return None
        who, task = request['who'], request['task']
        if choices and (choices[0].origin == who or choices[0].task != task):
            return None
        target = rf'(?:(?:{who}からの依頼|{who}の依頼|{re.escape(task)})[はを][、，,]?)?'
        for pattern in (target + _STATED_REASON, _STATED_REASON + target):
            if reply := re.fullmatch(_DECISION_SELF + pattern + decision, lines[i + 1]):
                break
        if not reply or not _work_reason_ok(reply['reason']):
            return None
        act = '引き受けた' if reply['act'].startswith('引き受け') else '断った'
        choices.append(WorkReply(who, task, act, reply['reason'] or '', i + 1))
    if choices[0].act != choices[1].act:
        return WorkGroup(tuple(choices))


def paired_work_replies(memo: str | None, action: str | None) -> WorkPair | WorkGroup | None:
    """Keep the speaker, request and supporting sentence together across both fields."""
    from .emlis_question import _DECISION_SELF, _REQUEST_NOUN, _STATED_REASON, _WORK_PERSON
    from .cores.analysis.paired_requests import request_group

    source = '。'.join(s.strip().removesuffix('。') for s in (memo, action) if s and s.strip())
    if len(source) > 320 or '引き受け' not in source or '断' not in source:
        return None
    lines = [line.strip() for line in source.split('。')]
    if not 2 <= len(lines) <= 5:
        return None
    decision = r'(?P<act>引き受けた|引き受けました|断った|断りました)'
    request = re.fullmatch(
        _DECISION_SELF + rf'(?P<who>{_WORK_PERSON})(?:に|から)[、，,]?'
        rf'(?P<a>{_REQUEST_NOUN})と(?P<b>{_REQUEST_NOUN})を(?:頼まれ|依頼され|お願いされ)(?:た|ました)',
        lines[0])
    if re.search('何|誰|仮定|伝聞|作り話|架空', lines[0]):
        return None
    replaced = replacement = ''
    changed = False
    start = 1
    if request:
        tasks = [request['a'], request['b']]
        # The requested job changed, not the writer's answer. Do not
        # transfer an answer for an earlier job to its replacement.
        revision = re.fullmatch(
            rf'(?:その後[、，,]?|途中で[、，,]?)?(?P<old>{_REQUEST_NOUN})'
            rf'(?:は|が)(?P<new>{_REQUEST_NOUN})に(?:変わった|変更になった|変わりました|変更になりました)', lines[1])
        changed = bool(revision)
        if not revision:
            revision = re.fullmatch(
                rf'訂正(?:します)?[、，,：:](?P<old>{_REQUEST_NOUN})ではなく[、，,]?(?P<new>{_REQUEST_NOUN})'
                r'を(?:頼まれ|依頼され|お願いされ)(?:た|ました)', lines[1])
        if revision:
            replaced, replacement = revision['old'], revision['new']
            if (replaced not in tasks or replacement in tasks or len(set(tasks)) != 2
                    or re.search('何|誰|仮定|伝聞|作り話|架空', replacement)):
                return None
            tasks[tasks.index(replaced)] = replacement
            start = 2
    elif (request := request_group(lines[0])) and request['third']:
        tasks = [request[k] for k in ('first', 'second', 'third')]
        if not re.fullmatch(_WORK_PERSON, request['who']) or not all(
                re.fullmatch(_REQUEST_NOUN, task) for task in tasks):
            return None
    else:
        return _separate_work_replies(lines, decision)
    count = len(tasks)
    if len(set(tasks)) != count or len(lines) <= start or any(
            t in ('両方', '片方', '変更', '訂正', '前者', '後者') for t in tasks):
        return None
    named = rf"(?P<task>{'|'.join(map(re.escape, tasks))})(?P<particle>[をはも])[、，,]?"
    # A comma can join two choices inside one source sentence. Both
    # still point to that same sentence when a question is issued.
    clauses = list(enumerate(lines[start:], start))
    all_tasks = r'(?:どちらも|どちらとも|両方(?:とも|を)?|二つとも)' if count == 2 else r'(?:三|3|３)つとも'
    both = re.fullmatch(_DECISION_SELF + all_tasks + decision, lines[start])
    joined = re.fullmatch(
        r'(.+?)(引き受けて?|断り|断って|引き受けたが|断ったが|引き受けましたが|断りましたが)[、，,]\s*(.+)', lines[start])
    if both:
        # Only the explicitly quantified reply covers both objects. A
        # following correction still has to name exactly one of them.
        clauses[:1] = [(start, task + 'を' + both['act']) for task in tasks]
    elif joined:
        finite = '断った' if joined[2].startswith('断') else '引き受けた'
        clauses[:1] = [(start, joined[1] + finite), (start, joined[3])]
    if len(clauses) not in (count, count + 1):
        return None
    replies = {}
    correction = ''
    for order, (index, line) in enumerate(clauses, 1):
        if order > count:
            revision = re.match(r'訂正(?:します|です)?[、，,：:]\s*', line)
            if not revision:
                return None
            line = line[revision.end():]
        for words in (_STATED_REASON + named, named + _STATED_REASON):
            if match := re.fullmatch(_DECISION_SELF + words + decision, line):
                break
        if not match:
            return None
        task, reason, accepted = match['task'], match['reason'] or '', match['act'].startswith('引き受け')
        if not _work_reason_ok(reason):
            return None
        if match['particle'] == 'も' and (order > count or not any(x[0] == accepted for x in replies.values())):
            return None
        if order > count:
            if task not in replies or replies[task][0] == accepted:
                return None
            correction = task
        elif task in replies:
            return None
        replies[task] = accepted, reason, index
    if len({value[0] for value in replies.values()}) != 2 and count == 2:
        return None
    if count == 3 or replaced:
        choices = tuple(WorkReply(request['who'], task, '引き受けた' if yes else '断った', reason, index)
                        for task, (yes, reason, index) in replies.items())
        return WorkGroup(choices, correction, replaced, replacement, changed)
    yes, no = sorted(replies, key=lambda task: not replies[task][0])
    return WorkPair(request['who'], yes, no, replies[yes][1], replies[no][1], correction,
                    replies[yes][2], replies[no][2])


def _group_body(group: WorkGroup, earlier):
    first = group.choices[0]
    prior = {r.key: r for r in earlier.choices} if isinstance(earlier, WorkGroup) else {}
    if prior.keys() != {r.key for r in group.choices}:
        prior = {}
    changes = [r for r in group.choices if prior and prior[r.key].act != r.act]
    lead = ''
    if changes:
        old = []
        for r in changes:
            item = r.origin + 'からの依頼' if group.separate else r.task
            old.append(item + 'を' + prior[r.key].act)
        lead = '以前は' + _join_work(old) + 'と伺いました。今回は、'
    if group.separate:
        second = group.choices[1]
        lead += f'{first.origin}と{second.origin}から、それぞれ{first.task}を頼まれたのですね。'
    elif group.replaced:
        if group.changed:
            lead += f'{first.origin}からの依頼が、{group.replaced}から{group.replacement}に変わったのですね。'
        else:
            lead += f'{first.origin}から頼まれたのは、{group.replaced}ではなく{group.replacement}だったのですね。'
    else:
        lead += f'{first.origin}からの三つの依頼のうち、'
    parts = []
    for r in group.choices:
        label = r.origin + 'からの依頼' if group.separate else r.task
        cause = _because(r.reason) if r.reason else ''
        parts.append(label + 'は' + cause + r.act)
    ending = 'と伺いました。' if group.separate or group.replaced else 'のですね。'
    if len(parts) == 3 and any(r.reason for r in group.choices):
        return lead + parts[0] + 'のですね。' + _join_work(parts[1:]) + 'と伺いました。'
    return lead + _join_work(parts) + ending


def _join_work(parts):
    joined = [re.sub(r'断った$', '断り', s).removesuffix('た') for s in parts[:-1]]
    return '、'.join([*joined, parts[-1]])


def paired_work_body(pair: WorkPair | WorkGroup, earlier=None):
    """Do not turn an edit into a second action or carry an old reason into it."""
    if isinstance(pair, WorkGroup):
        return _group_body(pair, earlier)
    scene = f'{pair.origin}から頼まれた'
    decline = _reason_text(pair.decline_reason)
    if decline:
        decline += 'から' if decline.endswith('だ') else 'ので'
    if isinstance(earlier, WorkPair) and (earlier.origin, earlier.accepted, earlier.declined) == (
            pair.origin, pair.declined, pair.accepted):
        accept = _because(pair.accept_reason) if pair.accept_reason else ''
        return (f'以前、{scene}ときは、{earlier.accepted}を引き受け、{earlier.declined}を断ったのですね。'
                f'今回は{accept}{pair.accepted}を引き受け、{pair.declined}は{decline}断ったと伺いました。')
    if not pair.accept_reason and not pair.decline_reason:
        return f'{pair.origin}からの二つの依頼のうち、{pair.accepted}は引き受け、{pair.declined}は断ったのですね。'
    if pair.accept_reason:
        why = _reason_text(pair.accept_reason)
        first = f'{scene}{pair.accepted}を引き受けたのは、{why}からなのですね。'
    else:
        first = f'{scene}{pair.accepted}は引き受けたのですね。'
    if pair.decline_reason:
        last = f'{pair.declined}は、{decline}断ったと伺いました。'
    else:
        last = f'{pair.declined}は断ったと伺いました。'
    return first + last


def paired_work_text(pair: WorkPair | WorkGroup, current, records=()):
    if not (follow := _conversation_follow(current)):
        return None
    earlier = _prior_context(current, records)
    prior = None
    topics = ''.join(r.task for r in pair.choices) if isinstance(pair, WorkGroup) else pair.accepted + pair.declined
    if earlier and not re.search('昨日|今日|明日|今週|来週|前回|今回', topics):
        past = earlier[0]
        prior = paired_work_replies(past.get('memo'), past.get('memo_action'))
    if _degree(current, '悲しみ') == '少し':
        follow = '少し悲しい今のお気持ちも、Emlisに伝わりました。'
    if _degree(current, '怒り') == 'とても':
        follow = '今の強い怒りも、Emlisは大切に受け止めています。'
    return paired_work_body(pair, prior) + follow


def _delayed_pair(record):
    from .emlis_question import delayed_work_reply

    source = '。'.join(s.strip().rstrip('。．.') for s in
                      (record.get('memo') or '', record.get('memo_action') or '') if s.strip())
    return delayed_work_reply(source)


def _earlier_pause(pair, current, records):
    """Compare a shared reason for waiting, without turning it into a reason for the final reply."""
    if not pair.hold_reason or not pair.choice_reason or not (earlier := _prior_context(current, records)):
        return None
    prior = _delayed_pair(earlier[0])
    if (not prior or prior.hold_reason != pair.hold_reason or not prior.choice_reason
            or prior.choice_reason == pair.choice_reason or {prior.choice, pair.choice} != {'断った', '引き受けた'}
            or any(prior.request[k] != pair.request[k] for k in
                   ('person', 'task', 'occasion', 'before_person', 'before_task'))):
        return None
    # A day relative to the previous entry cannot be read as today's date.
    if (prior.when in ('今日', '今朝') or pair.request['request_date']
            or re.search(r'今日|明日|昨日|今朝|昨夜|今週|来週|先週|今月|来月|先月|今回|前回',
                         prior.hold_reason + prior.choice_reason + pair.request['task'] + (pair.request['occasion'] or ''))):
        return None
    return prior


def _reason_text(reason):
    if reason.startswith('家族と'):
        return 'ご' + reason
    if motive := _ACCEPTANCE_MOTIVE.fullmatch(reason):
        if motive['view']:
            return f'「{motive["view"]}」と考えた'
        return 'ご自身が' + motive['wish']
    return reason


def _because(reason):
    why = _reason_text(reason)
    if why.endswith('たかった'):
        return why.removesuffix('かった') + 'くて'
    if why.endswith('があった'):
        return why.removesuffix('た') + 'て'
    return why + ('から' if why.endswith('だ') else 'ので')


def _later(when):
    return when + ('に' if when in ('翌日', '次の日', '翌週', 'その日の夜') else '、')


def delayed_reply_body(pair, earlier=None):
    """Keep the writer's reason beside the particular choice it explains."""
    from .emlis_question import _RECIPIENT

    request = pair.request
    date = request['request_date'] + '、' if request['request_date'] else ''
    sudden = request['before_person'] or request['before_task'] or ''
    who = _RECIPIENT.get(request['person'], request['person'])
    task = (request['occasion'] or '') + request['task']
    scene = f'{date}{who}から{sudden}{task}を頼まれ'
    when = _later(pair.when)
    if earlier:
        prior_choice = '断り' if earlier.choice == '断った' else '引き受け'
        return (f'{scene}て、{pair.hold}のは、以前も今回も{_reason_text(pair.hold_reason)}からなのですね。'
                f'以前は{_because(earlier.choice_reason)}{_later(earlier.when)}{prior_choice}、'
                f'今回は{_because(pair.choice_reason)}{when}{pair.choice}と伺いました。')
    why = _because(pair.hold_reason) + '、' if pair.hold_reason else ''
    if not pair.choice_reason:
        return f'{scene}て、{why}{pair.hold}あと、{when}{pair.choice}のですね。'
    return (f'{scene}たとき、{why}{pair.hold}のですね。'
            f'{when}{pair.choice}のは、{_reason_text(pair.choice_reason)}からだと伺いました。')


def delayed_reply_text(pair, current, records=()):
    if not (follow := _conversation_follow(current)):
        return None
    if _degree(current, '悲しみ') == '少し':
        follow = '少し悲しい今のお気持ちも、Emlisに伝わりました。'
    if _degree(current, '怒り') == 'とても':
        follow = '今の強い怒りも、Emlisは大切に受け止めています。'
    if _degree(current, '不安') == 'とても' and pair.choice_reason and _ACCEPTANCE_MOTIVE.fullmatch(pair.choice_reason):
        follow = 'その思いも、今の強い不安も、Emlisは大切に受け止めています。'
    return delayed_reply_body(pair, _earlier_pause(pair, current, records)) + follow


def receive_action_context(current, text, records):
    from emlis_ai_grounded_observation_plan import _top_level_text

    memo, action = ((current.get(k) or '').strip().removesuffix('。') for k in ('memo', 'memo_action'))
    if not isinstance(text, str) or not text.strip():
        return None
    pair = _delayed_pair(current) if '保留' in memo + action else None
    if not memo and not pair:
        return None
    if '仕事' in (current.get('category') or ()) and (jobs := paired_work_replies(memo, action)):
        if not (_top_level_text(text) or '').strip():
            return None
        received = paired_work_text(jobs, current, records)
        return received if received != text else None
    moved = _schedule_change(memo)
    if not action and not moved and not pair:
        return _receive_reflection(memo, text) if not records else None
    visible = _top_level_text(text)
    if not visible or not visible.strip():
        return None
    if pair:
        received = delayed_reply_text(pair, current, records)
        return received if received != text else None
    if '引き受け' in memo and (accepted := _receive_work_acceptance(current, records)):
        return accepted if accepted != text else None
    if re.search(r'[度回通]', action) and (contacts := _receive_numbered_contacts(current, memo, action)):
        return contacts if contacts != text else None
    if '相談' in action and (reply := _receive_consultation(current, memo, action, records)):
        return reply if reply != text else None
    levels = _two_levels(current)
    if levels:
        if not records and (news := _news_and_exam(memo, action, levels)):
            return news if news != text else None
        return _receive_mixed_practice(current, records, text, visible, moved)
    if not records:
        for receive in (_receive_impression, _receive_interpretation, _receive_open_outcome, _receive_encouragement):
            impression = receive(current, memo, action, text, visible)
            if impression:
                return impression
    return _receive_practice(current, records, visible) if action else None
