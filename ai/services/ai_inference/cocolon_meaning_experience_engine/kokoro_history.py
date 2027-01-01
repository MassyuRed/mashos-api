"""Connect admitted prior observations without inventing causes or times."""
from __future__ import annotations

from dataclasses import replace
import json
import re

from publish_governance import JST, parse_iso_utc

from .diary_alignment import _GUARD
from .diary_evidence import _UNSAFE_TEXT
from .declined_invitation import _ACTIVITY
from .emotion_observation import STRENGTH_SCORE
from .natural_reply import NaturalReplyError, SOURCE_CONTEXT_VERSION, validate_reply
from .natural_reply_cognition import _DAY_OFFSET, _NOUN_PHRASE, source_context_allows_finite_hints
from .observation_setting import _single_setting
from .spoken_words import _PERSON, _person


# A complete first-person expression, never a keyword shared by the two
# entries. The date modifies the named subject, not the time of recording.
_CONCERN = re.compile(
    r'(?:(?:私|わたし|僕|ぼく|自分)は[、，,]?)?'
    r'(?P<day>明後日|明日|今日)の'
    rf'(?P<subject>{_NOUN_PHRASE})(?P<question>が|(?:で|に|までに|を)[、，,]?'
    r'(?:ちゃんと|うまく|上手く|きちんと|無事に|一人で|ひとりで)?'
    rf'(?:{_NOUN_PHRASE}を)?'
    rf'(?:話せる|答えられる|伝えられる|(?:{_NOUN_PHRASE})?できる|'
    r'間に合う|終えられる|終わる|行ける|受かる|弾ける|会える|着ける)か(?:どうか)?)'
    r'[、，,]?(?P<degree>少し|ちょっと|とても|かなり|すごく)?(?P<feeling>不安|心配)(?:だ|です)?[。．.]?')


# These are separate completed actions. Neither arrival nor preparation
# states a cause, even if both entries name the same upcoming event.
_ACTION = re.compile(
    rf'{_NOUN_PHRASE}(?:に(?:着いた|到着した|入った|向かった|行った)|'
    r'を(?:仕上げた|読んだ|見直した|確認した|用意した|練習した|準備した|印刷した|まとめた))')
_CAUSE = re.compile(r'(?:ことで|ために|からこそ|につれて|ことでしょう|せいで|おかげで|きっかけ|近づくほど|に伴い|によって|ので、)')


_INVENTED_TIME = re.compile(r'(?:昨日|前日|今日|当日)の?(?:朝|昼|午前|午後|夕方|夜|晩)|昨夜|昨晩|今朝|今夜|今晩')


def _bound_fields(original, view, paths):
    fields = view.get('active_fields') or []
    return (view.get('active_state') == 'RESOLVED'
            and [f.get('field_path') for f in fields] == paths
            and all(f.get('source_role') == 'ORIGINAL_INPUT' and isinstance(f.get('text'), str)
                    and f['text'] == original.get(f['field_path']) for f in fields)
            and not any(view.get(k) for k in ('source_updates', 'annotations', 'conflicts', 'unknowns'))
            and all((view.get('metadata') or {}).get(k) == original.get(k)
                    for k in ('created_at', 'category', 'emotions', 'emotion_details')))


def _read(original, view, selection):
    strength = selection.get('不安')
    action = (original.get('memo_action') or '').strip().removesuffix('。')
    if action and (not _ACTION.fullmatch(action) or _GUARD.search(action) or _UNSAFE_TEXT.search(action)
                   or not source_context_allows_finite_hints(action)):
        return None
    expected = ['memo', 'memo_action'] if action else ['memo']
    if (strength not in STRENGTH_SCORE or len(selection) != 1 or original.get('emotions') != ['不安']
            or original.get('emotion_details') != [{'type': '不安', 'strength': strength}]
            or not _bound_fields(original, view, expected)):
        return None
    memo = (original.get('memo') or '').strip()
    if _GUARD.search(memo) or _UNSAFE_TEXT.search(memo) or not source_context_allows_finite_hints(memo):
        return None
    concern = _CONCERN.fullmatch(memo)
    if concern and concern['degree']:
        stated = 'weak' if concern['degree'] in ('少し', 'ちょっと') else 'strong'
        if stated != strength:
            return None
    return concern


def _arrival(original):
    action = (original.get('memo_action') or '').strip().removesuffix('。')
    return action + 'のですね。' if action else ''


def separate_action(material, candidate):
    """The base must remain sound even when the optional source disappears."""
    if (not (_CAUSE.search(candidate.text) or _INVENTED_TIME.search(candidate.text))
            or not material.writer_material_json
            or material.eius_context_json or material.eius_reread):
        return candidate
    source = json.loads(material.material_json)
    writer = json.loads(material.writer_material_json)
    views = writer.get('records') or []
    current = source['current']
    if (not current.get('memo_action') or writer.get('source_context_version') != SOURCE_CONTEXT_VERSION
            or [v.get('scope') for v in views] != ['CURRENT_INPUT', 'PAST_RECORD']
            or any(source.get(k) for k in ('user_frame_feedback', 'response_purpose', 'current_answers',
                                           'interpretation_corrections'))):
        return candidate
    details = current.get('emotion_details') or []
    if len(details) != 1 or not isinstance(details[0], dict):
        return candidate
    strength = details[0].get('strength')
    now = _read(current, views[0], {'不安': strength})
    if not now:
        return candidate
    if not _CAUSE.search(candidate.text):
        # A recording timestamp never dates the activity itself. Do not
        # lose a time the author actually mentioned in a previous field.
        prior = (source.get('past_user_records') or [])
        if len(prior) != 1 or prior[0].get('answers') or prior[0].get('interpretation_corrections'):
            return candidate
        before = prior[0]['original']
        if any(_INVENTED_TIME.search(item.get(key) or '') for key in ('memo', 'memo_action')
               for item in (before, current)):
            return candidate
    degree = now['degree'] or {'weak': '少し', 'medium': '', 'strong': 'とても'}[strength]
    subject = now['day'] + 'の' + now['subject'] + now['question']
    text = _arrival(current) + f'{subject}、{degree}{now["feeling"]}なのですね。'
    try:
        return validate_reply(replace(candidate, text=text), material, check_initial_availability=True)
    except NaturalReplyError:
        return candidate


def _shared_activity(current, point, earlier, draft, strength, *, different):
    """Recover the author's complete activity when the draft only describes it loosely."""
    from .diary_follow import _checked
    from .shared_joy import _ACTIVITY, _ROUTINE, _lead_in, _shared_after_pause

    memo = current['memo']
    lead = _lead_in(memo, point)
    routine = _ROUTINE.match(point)
    if (not lead or not routine or memo.rstrip('。').count('。') != 1
            or re.search(r'[！!？?\r\n]', memo)
            or not re.search('二人で|ふたりで', draft) or not re.search('喜び|嬉し|うれし', draft)
            or re.search('とは限|わけで|ではな|じゃな|[？?]', draft)):
        return None
    activity = re.fullmatch(r'(?:二人|ふたり)で' + _ACTIVITY,
                            point[routine.end():])
    if (not activity or re.search('昨日|今日|今朝|前回|今回|先週|代わり|代理|ふり|夢で|つもり', activity[1])
            or (earlier and not re.fullmatch(r'(?:一人|ひとり)で' + re.escape(activity[1]) + 'ことが', earlier))):
        return None
    if not earlier:
        # With two different activities, require the draft to identify
        # the present one. Never pass its wording about a prior day through.
        joint = r'(?:二人|ふたり)で'
        if (re.search(joint + re.escape(activity[1]), draft)
                or (not different and re.search(joint + re.escape(activity[1].rsplit('を', 1)[-1]), draft))):
            degree = {'weak': '少し', 'medium': '', 'strong': 'とても'}[strength]
            feeling = f'{point}、{degree}うれしかったんですね。'
            return _shared_after_pause(memo, point, degree, feeling, current)
    if different or strength != 'medium':
        return None
    # The writer dated only the hesitation. Do not date the result or
    # infer that the writer actually initiated the exchange.
    scene = lead[0] if lead[1] else '今回は、' + lead[0]
    return _checked(f'{scene}んですね。{point}うれしかったと伺って、Emlisも笑顔になりました。', current)


def shared_joy_comparison(chart, material, candidate):
    """Keep the writer's own moment and Emlis's response together, after the comparison."""
    from .shared_joy import _ROUTINE, _earlier, _lead_in, _point

    if (not material.writer_material_json or material.eius_context_json or material.eius_reread
            or material.account_scope or chart.get('previous_day_id') or not chart.get('source_id')
            or not isinstance(chart.get('same_day'), bool)):
        return None
    source = json.loads(material.material_json)
    writer = json.loads(material.writer_material_json)
    views = writer.get('records') or []
    past = source.get('past_user_records') or []
    current = source['current']
    if (writer.get('source_context_version') != SOURCE_CONTEXT_VERSION or len(past) > 1
            or [v.get('scope') for v in views] != ['CURRENT_INPUT'] + ['PAST_RECORD'] * len(past)
            or any(source.get(k) for k in ('user_frame_feedback', 'response_purpose', 'current_answers',
                                           'interpretation_corrections', 'prior_answers', 'watashi_map_reception'))
            or not source.get('current_input_id') or source['current_input_id'] == chart['source_id']
            or not _bound_fields(current, views[0], ['memo']) or current.get('memo_action')
            or current.get('is_secret') or current.get('emotions') != ['喜び']):
        return None
    before, now = (chart[key].get('喜び') for key in ('previous', 'current'))
    if (before not in STRENGTH_SCORE or now not in STRENGTH_SCORE or before == now
            or chart['previous'] != {'喜び': before} or chart['current'] != {'喜び': now}
            or current.get('emotion_details') != [{'type': '喜び', 'strength': now}]):
        return None
    point = _point(current['memo'])
    if not point or not point.endswith('ことが'):
        return None
    # A graph point alone supplies a selection, never a reason. Only date
    # the earlier appraisal when the writer and chart read the very same row.
    call = material.recipient_display_name_call
    address = call + '、' if call and candidate.text.startswith(call + '、') else ''
    body = candidate.text[len(address):].lstrip()
    earlier = ''
    if past:
        old = past[0].get('original') or {}
        if (past[0].get('input_id') != chart['source_id'] or old.get('is_secret')
                or old.get('emotion_details') != [{'type': '喜び', 'strength': before}]):
            return None
        at, then = (parse_iso_utc(row.get('created_at')) for row in (current, old))
        if (not at or not then or then >= at
                or (at.astimezone(JST).date() - then.astimezone(JST).date()).days != (0 if chart['same_day'] else 1)):
            return None
        earlier = _earlier(material, source, point, past[0], views[1])
        if not earlier:
            # A resolved but unrelated diary still has a chart selection.
            # Use only the strength, and rebuild the rest from today's words.
            if (material.eius_record_ids != (chart['source_id'],)
                    or old.get('emotions') != ['喜び'] or old.get('memo_action')
                    or not _bound_fields(old, views[1], ['memo'])
                    or any(past[0].get(k) for k in ('answers', 'interpretation_corrections', 'user_frame_feedback'))):
                return None
            earlier = ''
        elif not earlier.endswith('ことが'):
            return None
        first = f'以前は、{earlier}うれしかったんですね。' if earlier else None
    elif material.eius_record_ids:
        return None
    else:
        # Keep "today" tied to the writer's words. A chart timestamp is
        # insufficient to date the event or to name yesterday's activity.
        degree = {'weak': '少し', 'medium': '', 'strong': 'とても'}[now]
        first = f'{point}、{degree}うれしかったんですね。'
    if not first or not body.startswith(first) or 'Emlis' not in body:
        if (not material.polite_observation or material.brief_free_turn
                or writer.get('schema_version') != material.meaning_profile):
            return None
        body = _shared_activity(current, point, earlier, body, now, different=bool(past and not earlier))
        if not body:
            return None
    elif earlier:
        body = body[len(first):]
    else:
        lead = _lead_in(current['memo'], point)
        if (lead and lead[1] in ('今日は', '今回は') and _ROUTINE.match(point)
                and not re.search('日|朝|昼|夜|晩|時|先週|今週|前回|今回|翌|後で', point)):
            body = f'{lead[1]}、{point}{degree}うれしかったと伺いました。' + body[len(first):]
    if point.removesuffix('ことが') not in body.partition('Emlis')[0]:
        return None
    when = '同じ日の前の入力では' if chart['same_day'] else '前日は'
    delta = STRENGTH_SCORE[before] - STRENGTH_SCORE[now]
    steps = '一段' if abs(delta) == 1 else '二段'
    direction = '強く' if delta > 0 else '弱く'
    subject = earlier.removesuffix('ことが') + '喜びを、' if earlier else '喜びを'
    opening = f'{when}、{subject}今回より{steps}{direction}記録していましたね。'
    if address:
        opening = address + '\n' + opening
    try:
        return validate_reply(replace(candidate, text=opening + body), material, check_initial_availability=True).text
    except NaturalReplyError:
        return None


def dated_concern(evidence, chart, material, candidate):
    """Reword only the optional display. Never replace the base or its guards."""
    if (not material.writer_material_json or material.eius_context_json or material.eius_reread
            or chart.get('previous_day_id') or material.eius_record_ids != (chart.get('source_id'),)):
        return evidence
    writer = json.loads(material.writer_material_json)
    source = json.loads(material.material_json)
    views = writer.get('records') or []
    if (writer.get('source_context_version') != SOURCE_CONTEXT_VERSION
            or [v.get('scope') for v in views] != ['CURRENT_INPUT', 'PAST_RECORD']
            or any(source.get(k) for k in ('user_frame_feedback', 'response_purpose', 'current_answers',
                                           'interpretation_corrections'))):
        return evidence
    old = next((row for row in source['past_user_records'] if row['input_id'] == chart['source_id']), None)
    if not old or old.get('answers') or old.get('interpretation_corrections'):
        return evidence
    current, prior = source['current'], old['original']
    now = _read(current, views[0], chart['current'])
    before = _read(prior, views[1], chart['previous'])
    if not now or not before:
        return evidence

    # Do not present two independently named concerns as a progression.
    at, then = (parse_iso_utc(row.get('created_at')) for row in (current, prior))
    if not then or not at or then >= at:
        return None
    elapsed = (at.astimezone(JST).date() - then.astimezone(JST).date()).days
    if (elapsed != (0 if chart['same_day'] else 1)
            or _DAY_OFFSET[before['day']] != elapsed + _DAY_OFFSET[now['day']]
            or not _single_setting(current) or _single_setting(current) != _single_setting(prior)
            or before['subject'] != now['subject']
            or re.sub('[、，,]', '', before['question']) != re.sub('[、，,]', '', now['question'])):
        return None

    subject = now['day'] + 'の' + now['subject']
    topic = subject + ('のことを、' if now['question'] == 'が' else now['question'] + '、')
    when = '同じ日の前の記録' if chart['same_day'] else '前日の記録'
    opening = f'{topic}{when}でも気にかけていらっしゃいましたね。'
    delta = STRENGTH_SCORE[chart['current']['不安']] - STRENGTH_SCORE[chart['previous']['不安']]
    if delta > 0:
        text = opening + ('今回はそのときよりも強い不安が伝わってきます。' if now['feeling'] == '不安'
                          else '今回はそのときよりも、心配なお気持ちが強く伝わってきます。')
    elif delta < 0:
        text = opening + f'そのときほど強くはなくても、今回も{now["feeling"]}なのですね。'
    else:
        degree = now['degree'] or ''
        text = f'{subject}{now["question"]}、{when}と同じように、今回も{degree}{now["feeling"]}なのですね。'
    if action := _arrival(current):
        if delta > 0:
            text = (f'{subject}{now["question"]}、{when}にもあった{now["feeling"]}が、'
                    '今回はいっそう強く伝わってきます。')
        text = action + text
    call = material.recipient_display_name_call
    if call and candidate.text.startswith(call + '、'):
        text = call + '、\n' + text
    try:
        received = validate_reply(replace(candidate, text=text), material, check_initial_availability=True)
    except NaturalReplyError:
        return None
    return dict(evidence, selection_reply=received.text)


# Only contrast the grounds for the writer's own explicit decision. Two
# matching calm readings do not tell us whether declining brought relief.
_OFFER = re.compile(
    rf'(?:今日は?|今日も|今回も|今回は)?、?(?P<who>{_PERSON})'
    rf'(?P<voice>が|から|に)(?P<plan>{_ACTIVITY})に(?P<verb>誘ってくれた|誘われた)[。．.]?')
_DECLINE = re.compile(
    rf'(?:私は、?)?(?:(?P<want>(?:一人で|ひとりで|自宅で|家で|ゆっくり)?'
    rf'(?:{_NOUN_PHRASE}に集中し|{_NOUN_PHRASE}を進め|休み|過ごし|眠り|帰り))たくて|'
    rf'(?P<cause>(?:{_NOUN_PHRASE}と(?:重なった|重なっていた)|'
    rf'{_NOUN_PHRASE}が(?:あった|入っていた)|疲れていた))(?:ので|から))'
    r'、?(?:今日の|今回の|その)?お?誘い[はを]断(?:った|りました)[。．.]?')


def _decline(original, view):
    details = original.get('emotion_details') or []
    if (original.get('emotions') != ['平穏'] or len(details) != 1 or not isinstance(details[0], dict)
            or details[0].get('type') != '平穏' or details[0].get('strength') not in STRENGTH_SCORE
            or not _bound_fields(original, view, ['memo', 'memo_action'])):
        return
    memo, event = original['memo'], original['memo_action']
    if (_GUARD.search(memo + event) or _UNSAFE_TEXT.search(memo + event)
            or not source_context_allows_finite_hints(memo, event)
            or not (event.startswith('今日') or '今日の' in memo)):
        return
    offer, reply = _OFFER.fullmatch(event.strip()), _DECLINE.fullmatch(memo.strip())
    if not offer or not reply or (offer['voice'] == 'が') != (offer['verb'] == '誘ってくれた'):
        return
    reason = reply['cause'] or reply['want'] + 'たかった'
    if re.search(r'明日|昨日|今日|今週|先週|来週|明後日|今夜|当時', reason):
        return
    opening = reply['cause'] + 'ので' if reply['cause'] else reply['want'] + 'たくて'
    return offer['who'], offer['plan'], reason, opening


# The writer explicitly identifies the earlier invitation. A common feeling
# or a recurring activity alone cannot establish a shared reason.
_EARLIER_INVITE = re.compile(
    rf'(?:{_PERSON}|[一-龥々ァ-ヶー]{{2,8}}さん)(?:たち|達)?に'
    rf'(?P<plan>{_ACTIVITY}|[一-龥々ァ-ヶー]{{1,8}}[ぁ-ん]{{0,3}})に誘われた[。、]'
    r'(?P<why>(?:[^。、！？\s]{2,18}(?:ので|たから|くて|があって)|'
    r'(?:もう|すっかり)?(?P<sound>[ぁ-んァ-ヶ]{2})(?P=sound)で))、?断(?:った|って帰った)。?')
_REPEAT_INVITE = re.compile(
    r'(?:[^。、「」！？\sはがの]{1,8}(?:帰り|後|前)に?、)?昨日と同じ(?:メンバー|仲間|人たち|相手|人)に(?:また)?'
    r'(?P<plan>[^。、！？\s]{2,12})に誘われた(?:けど|けれど|が|。)、?(?:今日|今回)も断った。?')
_TODAY_WANT = re.compile(
    r'(?:(?:体|身体|体調|気分|気持ち|私|僕)(?:は|も)[^。、！？\s]{2,16}。)?(?P<why>(?:今日|今夜|今回|今晩)は[^。、！？\s]{2,24}たくて)、'
    r'(?P<result>[^。、！？\s]{2,20}[てで])(?P<relief>ほっと|ホッと|安心)した。?')


def _repeated_invitation(current, prior, views):
    for original, view in zip((current, prior), views):
        details = original.get('emotion_details') or []
        if (original.get('emotions') != ['平穏'] or len(details) != 1 or not isinstance(details[0], dict)
                or details[0].get('type') != '平穏' or details[0].get('strength') not in STRENGTH_SCORE
                or not _bound_fields(original, view, ['memo', 'memo_action'])):
            return
    before = _EARLIER_INVITE.fullmatch(prior['memo_action'])
    today = _REPEAT_INVITE.fullmatch(current['memo_action'])
    want = _TODAY_WANT.fullmatch(current['memo'])
    if not before or not today or before['plan'] != today['plan'] or not want:
        return
    event, memo = current['memo_action'], current['memo']
    sources = '。'.join([event, memo, prior['memo_action'], prior['memo']])
    if (_UNSAFE_TEXT.search(sources) or _GUARD.search(sources)
            or not source_context_allows_finite_hints(event, memo, prior['memo_action'])
            or re.search(r'言[っいうわ]|話し|聞い|伝え|やっぱり|違って|本当は|断ってない', sources)
            or re.search(r'昨日|今夜|今日|明日|今週|今度|たくて|のに|けど|は|さん|断', before['why'])
            or re.search(r'が|は|さん|なら|けど|のに', want['why'].split('は', 1)[1] + want['result'])):
        return
    return (f"昨日は{before['why']}、{want['why']}、お誘いを断ったのですね。\n\n"
            f"{want['result']}、{want['relief']}したお気持ちが伝わってきます。")


def _initial_pair(material):
    """The two admitted sources of an uncorrected first observation."""
    if not material.writer_material_json or material.eius_context_json or material.eius_reread:
        return
    source = json.loads(material.material_json)
    writer = json.loads(material.writer_material_json)
    views = writer.get('records') or []
    records = source.get('past_user_records') or []
    if (writer.get('source_context_version') != SOURCE_CONTEXT_VERSION
            or [v.get('scope') for v in views] != ['CURRENT_INPUT', 'PAST_RECORD']
            or len(records) != 1 or material.eius_record_ids != (records[0]['input_id'],)
            or records[0].get('answers') or records[0].get('interpretation_corrections')
            or any(source.get(k) for k in ('user_frame_feedback', 'response_purpose', 'current_answers',
                                           'interpretation_corrections'))):
        return
    current, prior = source['current'], records[0]['original']
    now, then = (parse_iso_utc(row.get('created_at')) for row in (current, prior))
    if not now or not then or (now.astimezone(JST).date() - then.astimezone(JST).date()).days != 1:
        return
    return current, prior, views


def declined_pair(material, candidate):
    """A comparison supported by both writer records, independent of the optional chart."""
    pair = _initial_pair(material)
    if not pair:
        return
    current, prior, views = pair
    if not _single_setting(current) or _single_setting(current) != _single_setting(prior):
        return
    today, before = _decline(current, views[0]), _decline(prior, views[1])
    if not today or not before:
        text = _repeated_invitation(current, prior, views)
        if not text:
            return
    elif today[:2] != before[:2] or today[2] == before[2]:
        return
    else:
        person, activity, reason, _ = today
        text = (f'昨日は{before[3]}、{_person(person)}からの{activity}のお誘いを断っていましたね。'
                f'今日も断ったのは、{reason}からなのですね。')
    call = material.recipient_display_name_call
    if call and candidate.text.startswith(call + '、'):
        text = call + '、\n' + text
    try:
        return validate_reply(replace(candidate, text=text), material, check_initial_availability=True)
    except NaturalReplyError:
        return


# Keep this narrowly inside the first observation, where both a complete
# event and the writer's own response are available for each day.
def _events(material):
    pair = _initial_pair(material)
    if not pair:
        return
    current, prior, views = pair
    for original, view in zip((current, prior), views):
        if (not _bound_fields(original, view, ['memo', 'memo_action'])
                or not _single_setting(original) or len(original.get('emotions') or []) != 1
                or not original['memo'].strip() or not original['memo_action'].strip()):
            return
    return current, prior


_PAST = re.compile(r'昨日|前日|前回|前の記録|先日の記録')
_PRESENT = re.compile(r'今日|今回|今朝|今夜|今度|実際に')
_REPORTED = re.compile(r'[」』].{0,15}(?:が|は|から).{0,10}(?:言っ|話し|こぼし|伝え|聞い|教え|相談し)')
_MEASURE = re.compile(r'([一二三四五六七八九十百数0-9０-９]+(?:時間|日|本|分|秒|週間|年|か月|ヶ月|回|日間)(?:ほど)?[早遅])い')


def _distinct_scenes(current, prior):
    """Different named participants without a shared subject or reference."""
    first, second = current['memo_action'], prior['memo_action']
    if re.search(r'同じ|前回|昨日|前日|先日|また|引き続き|続き|あの件|その件', first + current['memo']):
        return False
    people = r'([一-龥々ァ-ヶー]{2,10})さん(?=[がにはをと、]|から)'
    now, then = re.findall(people, first), re.findall(people, second)
    if (len(now) != 1 or len(then) != 1 or now[0] in second + prior['memo']
            or then[0] in first + current['memo']):
        return False
    # Treat even a short shared noun or name as a possible link. We
    # withhold only the generic comparison, never the original observation.
    def pairs(row):
        return {word[i:i+2] for key in ('memo', 'memo_action')
                for word in re.findall(r'[一-龥々ァ-ヶー]{2,}', row[key]) for i in range(len(word) - 1)}
    left, right = pairs(current), pairs(prior)
    return len(left) >= 3 and len(right) >= 3 and left.isdisjoint(right)


def _reported_inference(text, current, prior):
    """Hearing another person speak does not resolve our earlier uncertainty."""
    event = current['memo_action']
    if (not _REPORTED.search(event) or not re.search(r'分から|わから|不明', prior['memo'])
            or not re.match(r'(?:私|僕|わたし)は', current['memo'])):
        return
    # Only the other person's words may contain the uncertainty. Retain
    # a reaction the writer reported in either of their own fields.
    own = current['memo'] + '。' + re.sub(r'「[^「」]*」|『[^『』]*』', '', event)
    if re.search(r'分か|わか|気づ|理解|聞|知っ|かもしれ|納得|思|心配|気に|気がかり|気掛|不安|引っかか', own):
        return
    # Remove an unsupported conjecture as one sentence, including advice
    # predicated on it. A separate closing or an observation is not advice.
    tail = re.search(r'(?<=。)([一-龥々ァ-ヶー]{1,8})(?:さん)?の(?:言葉|話|一言)を聞いて、'
                     r'[^。！？「」『』\n]{3,52}かもしれません(?:ね|が、[^。！？「」『』\n]{4,62}くださいね?)。$', text)
    if not tail or not re.search(r'[」』](?:って|と)' + re.escape(tail[1]) + r'が(?:言っ|話し)[^。]{0,8}。?$',
                                 current['memo_action']):
        return
    base = text[:tail.start()]
    if (_PAST.search(base) and _PRESENT.search(base)
            and re.search(r'対照的|とは違|とは異な', base) and not re.search(r'[「」『』]', base)):
        return base


def omit_graph_coda(chart, material, candidate):
    """Do not tack a selection list onto an already grounded comparison.

    Keep chart-only responses, specialised readings, unrelated chart
    sources, mixed selections and question follow-ups independent.
    """
    if chart.get('same_day') or chart.get('previous_day_id') or material.eius_record_ids != (chart.get('source_id'),):
        return False
    pair = _events(material)
    if not pair:
        return False
    current, prior = pair
    for row, selection in ((current, chart['current']), (prior, chart['previous'])):
        if (len(selection) != 1 or row['emotions'] != list(selection)
                or row.get('emotion_details') != [dict(type=k, strength=v) for k, v in selection.items()]):
            return False

    # A change of setting or another speaker's reported experience
    # does not give us a reason to connect two matching graph points.
    if current['emotions'] == prior['emotions'] and (
            _single_setting(current) != _single_setting(prior)
            or _distinct_scenes(current, prior)
            or _REPORTED.search(prior['memo_action']) or _REPORTED.search(current['memo_action'])):
        return True
    text = candidate.text
    past = _PAST.search(text)
    if (past and _PRESENT.search(text, 0, past.start())
            and re.search(r'対照的|とは違って|とは異なり', text[past.end():])):
        return True
    # A change in the two verified selections may already be stated
    # without a second date. Keep hypothetical, quoted and reversed changes.
    old, new = prior['emotions'][0], current['emotions'][0]
    if past and old != new:
        sentence = re.split(r'[。！？\n]', text.rstrip('。'))[-1]
        if ((sentence.startswith(old) or _PAST.match(sentence))
                and not re.search(r'「|」|『|』|さん|かもしれ|もし|なら|ではなく|むしろ|変わら|他の人', sentence)
                and not re.search(rf'(?:{_PERSON}|弟|妹|彼女|彼|相手)(?:は|の|が|も)', sentence.split(old)[0])
                and re.search(re.escape(old) + r'(?:だった|に感じていた|な|の)?気持ちが、?'
                              r'[^。、]{0,16}' + re.escape(new)
                              + r'(?:な|の)?気持ち(?:へと|に)変わった(?:のですね|ことが伝わってきます)$', sentence)):
            return True
    present = _PRESENT.search(text, past.end()) if past else None
    return bool(present and 6 <= present.start() - past.end() <= 160)


_LINK = re.compile(r'つなが|繋が|結び[付つ]|積み重|きっかけ|おかげ|生かせ|活かせ|糧にな')
_SOLO = re.compile(r'一人|ひとり|独力|単独|自力|自分だけ|手を借りず')


def _separate_wishes(text, current, prior):
    """Retain the writer's two distinct aims instead of a guessed causal chain."""
    opening, _, tail = text.partition('\n\n')
    if (current['emotions'] != ['喜び'] or prior['emotions'] != ['喜び']
            or not re.fullmatch(r'[^。！？\n「」]{5,85}ですね。', opening)
            or not re.fullmatch(r'(?:昨日|前日|前回)[^。！？\n「」]{8,120}。', tail)
            or not _LINK.search(tail) or _PAST.search(opening)):
        return
    now, before = current['memo'], prior['memo']
    combined = now + '。' + before
    events = current['memo_action'] + '。' + prior['memo_action']
    if (not source_context_allows_finite_hints(now, before)
            or _GUARD.search(combined + events) or _LINK.search(combined + events)
            or re.search(r'言[っいうわ]|話し|聞い|伝え|教え|こぼし|頼ま|打ち明け', combined)
            or _SOLO.search(combined + events)
            or not any(w in prior['memo_action'] and w in tail for w in
                       re.findall(r'[一-龥々ァ-ヶー]{2,10}を', current['memo_action']))):
        return
    goal = re.fullmatch(r'(今回は(?:自分|私|わたし)(?:でも|で|も|が)?(?:一度)?、?(?P<topic>[^。]{3,28})たかった)。'
                        r'(?P<outcome>[^。、「」]{2,18}[てで])(?P<joy>うれしい|嬉しい)。?', now)
    past = re.fullmatch(r'([^。]{4,32}たかった)。[^。]{1,32}。?', before)
    if not goal or not past or goal[1][3:] == past[1]:
        return
    # A shared modifier after the object (such as 最初から) does not
    # establish that the provider is describing the same activity.
    subject = goal['topic'].partition('を')[0]
    if (not any(w in opening for w in re.findall(r'[一-龥々ァ-ヶー]{2,10}', subject))
            or not any(w in tail for w in re.findall(r'[一-龥々ァ-ヶー]{1,10}', past[1]))):
        return
    warmth = re.search(r'、((?:本当に|とても)?(?:うれしい|嬉しい)ですね。)$', opening)
    if _LINK.search(opening):
        return
    # The writer's stated feeling is sufficient when the candidate
    # substitutes a different description of what the success meant.
    response = warmth[1] if warmth else goal['joy'] + 'ですね。'
    return f"前の記録には「{past[1]}」とありましたね。{goal[1]}のですね。\n\n{goal['outcome']}、{response}"


def _past_sound(text, before, sources):
    """Undo a duplicated final kana only on the writer's own recorded word."""
    if re.search(r'[「」『』]', text + before):
        return
    matches = list(re.finditer(r'(ざわざわ|そわそわ|どきどき|もやもや|わくわく|いらいら|はらはら)([ぁ-ん])(?=が|を|に|は)', text))
    if len(matches) != 1:
        return
    found, = matches
    if (found[1][-1] == found[2] and found[0] not in sources
            and re.search(re.escape(found[1]) + r'(?:する|して|した|しな|が|を|。)', before)
            and _PAST.search(text[:found.start()])):
        return text[:found.start()] + found[1] + text[found.end():]


def _current_appraisal(material, text):
    """A previous feeling, a planned visit and an incidental action are not today's reasons."""
    from .diary_follow import _checked, _RESERVED

    pair = _initial_pair(material)
    if not pair or material.account_scope or material.recipient_display_name_call:
        return
    current, prior, views = pair
    if (not _single_setting(current) or _single_setting(current) != _single_setting(prior)
            or not all(_bound_fields(row, view, ['memo', 'memo_action']) and not row.get('is_secret')
                       for row, view in zip((current, prior), views))
            or prior.get('emotions') != ['喜び'] or not current.get('memo') or not current.get('memo_action')):
        return
    memo, event = current['memo'], current['memo_action']
    words = memo + '。' + event
    if (_RESERVED.search(words) or _UNSAFE_TEXT.search(words)
            or re.search(r'[「」『』？?]|というより|ではな|じゃな|わけで|かもしれ|言った|話した|聞いた|気がする', words + text)
            or any(attr in words for attr in ('さきほど', '先ほど', '心が弾', '想像して'))):
        return
    levels = {item['type']: item['strength'] for item in current.get('emotion_details') or []}
    if set(levels) != set(current.get('emotions') or []):
        return
    first, _, tail = text.partition('。')
    if levels == {'喜び': 'weak'} and re.search('さきほど|先ほど', tail):
        # Preserve the verified action in the draft and the first-person
        # feeling intact. Do not turn an unfinished task into a metaphor.
        direct = re.fullmatch(r'([^。！？\n]{3,42}(?:あって|できて|持てて|取れて|とれて)、?(?:ちょっと|少し)(?:うれし|嬉し)かった)。'
                              r'(?:まだ[^。！？\n]{1,14}だけ。?)?', memo)
        activity = re.search(r'([一-龥々ァ-ヶー]{1,12}を[一-龥ぁ-ん]{1,10}始めた)。?$', event)
        if (direct and activity and activity[1] in first and first.endswith(('のですね', 'んですね'))
                and '時間' in direct[1] and '時間' not in first.replace('趣味の時間', '')
                and 'ちょっと' not in tail and '少し' not in tail
                and not re.search('うれし|嬉し|喜び|以前|前回|さきほど|先ほど', first)):
            scene = first.removeprefix('趣味の時間として、')
            return _checked(f'{scene}。「{direct[1]}」と伺って、Emlisもうれしくなりました。', current)
    if levels == {'喜び': 'strong'} and re.search('想像して|心が弾', tail):
        # A previous question about someone else's reaction is still open.
        if (re.search('喜ぶかな|気に入るかな|喜んでくれるかな', prior['memo'])
                and re.search('明日|あした|来週', tail) and re.search('明日|あした|来週', event)
                and re.search('嬉し|うれし', first) and re.search('うれし|嬉し', memo)
                and re.search('喜んで|気に入', tail)
                and any(t in first for t in re.findall(r'[一-龥々ァ-ヶー]{2,}', event))
                and not re.search('喜んで|気に入|心待ち|楽しみ|わくわく|ワクワク', words)):
            return _checked(first + '。', current)
    if levels == {'喜び': 'medium', '悲しみ': 'weak'}:
        # A purchase in the action field cannot replace either object of
        # feeling the author explicitly named in the other field.
        both = re.fullmatch(r'([^。！？\n]{1,30}がまだ(?:あって|残っていて|開いていて))(?:うれし|嬉し)かった(?:なあ?)?。'
                            r'([^。！？\n]{2,35}のは)(ちょっと|少し)(寂しい|さびしい|悲しい)。?', memo)
        other = re.search(r'([一-龥々ァ-ヶー]{1,10})を(?:[一二三四五六七八九十]+[本個冊枚点])?買った。?$', event)
        if (both and other and other[1] not in memo and other[1] in text
                and re.search('買え?たことに(?:喜び|嬉しさ|うれしさ)', text)):
            return _checked(f'{both[1]}、うれしかったんですね。'
                            f'「{both[2]}{both[3]}{both[4]}」というお気持ちも伝わってきました。', current)


def keep_past_qualifiers(material, candidate):
    """A modifier belongs to the action it originally described."""
    text = candidate.text
    if re.search('さきほど|先ほど|想像して|心が弾|買え?たことに', text):
        if grounded := _current_appraisal(material, text):
            try:
                return validate_reply(replace(candidate, text=grounded), material, check_initial_availability=True)
            except NaturalReplyError:
                return candidate
    if not _PAST.search(text) and not re.search('さきほど|先ほど|思い描いていた|期待通り', text):
        return candidate
    pair = _events(material)
    if not pair:
        return candidate
    current, prior = pair
    if _single_setting(current) != _single_setting(prior):
        return candidate
    before = prior['memo']
    now = current['memo'] + '。' + current['memo_action']
    # Match a detail unique to the earlier source, followed by a
    # distinct detail from the present one. A timestamp never proves
    # recency or that an outcome was expected.
    if (prior['emotions'] == current['emotions'] == ['喜び']
            and not re.search(r'[「」『』？?]', text)
            and not re.search('ではな|じゃな|わけで', text.partition('。')[0])
            and not re.search('さきほど|先ほど|思い描|期待|理想|予想', before + prior['memo_action'] + now)):
        first, stop, tail = text.partition('。')

        def details(passage):
            # Japanese words with mixed scripts and kana nouns can occur
            # immediately after a verb without an intervening space.
            words = re.findall(r'[一-龥々ァ-ヶー]{2,}|[一-龥][ぁ-ん]{2,5}[一-龥]', passage)
            words += re.findall(r'(?=([一-龥][ぁ-ん]{2,5}|[ぁ-ん]{4,7})(?:の|が|を|は))', passage)
            return set(words)
        old = before + '。' + prior['memo_action']
        if (stop and any(w in first and w not in now for w in details(old))
                and any(w in tail and w not in old for w in details(now))):
            updated = None
            if re.search('(?:さきほど|先ほど)は', first) and not re.search('さきほど|先ほど', tail):
                updated = re.sub('(?:さきほど|先ほど)は', '以前は', text, count=1)
            elif (re.search('思い描いていた(?:とおり|通り)|期待通り', first)
                  and not re.search('ではな|じゃな|わけで', tail)
                  and re.search('うれし|嬉し|喜び|幸せ', tail) and not re.match(r'\s*(?:だから|そのため|それで)', tail)):
                updated = tail.strip()
                item = re.match(r'そのお気に入りの([一-龥々ァ-ヶー]{1,12})で', updated)
                if item and '自分で作った' + item[1] + 'で' in current['memo']:
                    updated = 'ご自身で作った' + updated[len('そのお気に入りの'):]
            if updated:
                try:
                    return validate_reply(replace(candidate, text=updated), material, check_initial_availability=True)
                except NaturalReplyError:
                    return candidate
    if not _PAST.search(text):
        return candidate
    if grounded := _reported_inference(text, current, prior):
        try:
            return validate_reply(replace(candidate, text=grounded), material, check_initial_availability=True)
        except NaturalReplyError:
            return candidate
    sources = before + '。' + now + '。' + prior['memo_action']
    # A quote in today's action never supplies the word used for yesterday.
    distinct = None if _UNSAFE_TEXT.search(before) else _past_sound(text, before, sources)
    if not distinct:
        if _UNSAFE_TEXT.search(sources):
            return candidate
        distinct = _separate_wishes(text, current, prior)
    if distinct:
        try:
            return validate_reply(replace(candidate, text=distinct), material, check_initial_availability=True)
        except NaturalReplyError:
            return candidate
    # Replace a single past clause with a short, verifiable recollection
    # from the preceding entry. Never assign its qualifier to a new action.
    past = re.search(r'(?:^|(?<=[。！\n]))(?:昨日|前日)(?:まで)?は、?[^。！？\n]{6,80}が、', text)
    if not past:
        return candidate
    rest = text[past.end():]
    if not _PRESENT.match(rest):
        return candidate
    recollection = None
    measure = _MEASURE.search(rest)
    if measure and re.match(r'(?:今日|今回|今朝|今夜)は、?$', rest[:measure.start()]):
        stem = measure[1]
        noun = re.match(r'[一-龥々ァ-ヶー]{2,12}', rest[measure.end():])
        if (not source_context_allows_finite_hints(prior['memo_action'], current['memo'], current['memo_action'])
                or not noun or noun[0] not in current['memo_action'] or stem in now
                or before.count(stem + 'く') != 1 or stem in prior['memo_action']):
            return candidate
        recollection = next((s for s in before.split('。') if stem + 'く' in s), None)
        rest = rest[:measure.start()] + rest[measure.end():]
    elif ('不安' in past[0] and '不安' not in prior['emotions'] and '不安' not in before + prior['memo_action']
            and prior['emotions'] == current['emotions'] == ['喜び']):
        # An open question about the event is not, by itself, anxiety.
        question = re.match(r'([^！？。\n]{2,26}(?:かな|だろうか))[？。]', before)
        if (question and not re.search(r'不安|心配|怖|緊張|こわ|ドキドキ', before + prior['memo_action'])
                and any(word in past[0] for word in re.findall(r'[一-龥々ァ-ヶー]{2,}', question[1]))):
            recollection = question[1]
    if recollection:
        if (not source_context_allows_finite_hints(before) or len(recollection) > 32 or recollection in text
                or re.search(r'[？！\n]', recollection) or re.search(r'[「」『』]', text)):
            return candidate
        updated = text[:past.start()] + f'前の記録には「{recollection}」とありましたね。' + rest
    elif (not measure and current['emotions'] == prior['emotions'] == ['不安']
            and past[0].startswith(('昨日までは', '前日までは'))
            and not re.search('まで|ずっと|続い|毎日|長い間', sources)
            and not re.search(r'[「」『』]', past[0])
            and any(word in past[0] for word in re.findall(r'[一-龥々ァ-ヶー]{1,8}(?:が|を|で|に|は)', before))):
        # The previous record shows a point in time, not a duration.
        updated = text[:past.start()] + '前の記録では' + text[past.start() + len('昨日までは'):]
    else:
        return candidate
    try:
        return validate_reply(replace(candidate, text=updated), material, check_initial_availability=True)
    except NaturalReplyError:
        return candidate
