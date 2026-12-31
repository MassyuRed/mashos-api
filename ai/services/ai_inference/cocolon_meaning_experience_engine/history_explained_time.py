"""Keep the time a person wanted on a previous occasion separate from today's action."""
from datetime import datetime
import json
import re

from .diary_alignment import _GUARD, _SPEECH
from .diary_attention import _source_fields
from .diary_evidence import _UNSAFE_TEXT
from .observation_setting import _single_setting


_CHECK = re.compile(
    r'(?P<subject>(?:(?:帰り|行き|朝|昼|夜|午後|夕方|次|当日)の)?(?P<topic>[一-龥々ァ-ヶー]{2,12}))'
    r'の(?:時間|時刻|開始時刻|出発時刻|集合時間)を(?:確認した|調べた|確かめた|見直した)。?'
)
# Only a complete final wish after an explicitly additive contrast. No
# partial quotes inside a conditional, a reported wish or a later retraction.
_CONTRAST = re.compile(
    r'(?:(?P<condition>[一-龥々ぁ-んァ-ヶー]{1,18}(?:ても|でも))、)?'
    r'(?P<topic>[一-龥々ぁ-んァ-ヶー]{2,18})に'
    r'(?:間に合えば(?:いい|良い)わけ(?:では|じゃ)|間に合うだけ(?:では?|じゃ))なくて?、'
    r'(?P<wish>[一-龥々ぁ-んァ-ヶー]{2,26}時間も(?:ほしい|欲しい))(?:んです|のです|です)?。?'
)
_AMBIGUOUS = re.compile(r'による|れば|の話|なら|たら|と言|と思|場合|例えば|たとえば|'
                        r'もしか|もしも|だけど|ふり|じゃな|ではな|が|は|という|だそう|とのこと')


def _bound_pair(source, request):
    rows = source.get('past_user_records') or []
    if (not source.get('current_input_id') or len(rows) != 1 or not rows[0].get('input_id')
            or rows[0]['input_id'] == source.get('current_input_id')
            or tuple(getattr(request, 'eius_record_ids', ()) or ()) != (rows[0]['input_id'],)
            or any(source.get(k) for k in ('current_answers', 'prior_answers', 'interpretation_corrections',
                                           'user_frame_feedback', 'watashi_map_reception', 'kokoro_comparison',
                                           'response_purpose'))
            or rows[0].get('interpretation_corrections') or rows[0].get('user_frame_feedback')):
        return
    writer = json.loads(request.writer_material_json)
    records = writer.get('records') or []
    if (writer.get('source_context_version') != 'bound_field_and_answer_context.v1'
            or writer.get('schema_version') != getattr(request, 'meaning_profile', None)
            or [r.get('scope') for r in records] != ['CURRENT_INPUT', 'PAST_RECORD']):
        return
    active = _source_fields(dict(writer, records=records[:1]))
    current = source.get('current') or {}
    earlier = rows[0].get('original') or {}
    past = records[1]
    answers = rows[0].get('answers') or []
    if (not active or not _single_setting(current) or current.get('category') != earlier.get('category')
            or any(current.get(k) != active[0].get(k) for k in ('memo', 'memo_action'))
            or not current.get('memo_action') or current['memo_action'] != earlier.get('memo_action')
            or current.get('emotions') != ['平穏']
            or current.get('emotion_details') != [dict(type='平穏', strength='medium')]
            or past.get('active_state') != 'PENDING' or past.get('meaning_state') != 'NOT_GENERATED'
            or any(past.get(k) for k in ('active_fields', 'source_duties', 'source_updates', 'annotations', 'unknowns', 'conflicts'))
            or not 1 <= len(answers) <= 3):
        return
    for record, row in zip(records, (current, earlier)):
        if any(record.get('metadata', {}).get(k) != row.get(k)
               for k in ('created_at', 'category', 'emotions', 'emotion_details')):
            return
    # The earlier turn has answers. Never treat a question, suggestion,
    # superseded record or unrelated explanation as the person's own words.
    unresolved = past.get('unresolved_sources') or []
    if (len(unresolved) != len(answers) + 1 or unresolved[0].get('source_role') != 'ORIGINAL_INPUT'
            or unresolved[0].get('fields') != {k: earlier.get(k) for k in ('memo', 'memo_action')}
            or unresolved[0].get('recorded_at') != earlier.get('created_at')):
        return
    for item, answer in zip(unresolved[1:], answers):
        if (not answer.get('text') or item.get('source_role') != 'SUPPLEMENTAL_ANSWER'
                or item['source_role'] != answer.get('source_role')
                or item.get('fields') != {'memo': answer.get('text')}
                or item.get('recorded_at') != answer.get('recorded_at')
                or item.get('authored_at') != answer.get('authored_at')
                or item.get('ai_question_context') != answer.get('ai_question_context')):
            return
    return current, earlier, answers


def receive(text, source, request):
    if (not text or not getattr(request, 'eius_context_json', None) or getattr(request, 'eius_reread', False)
            or not getattr(request, 'writer_material_json', None) or getattr(request, 'recipient_display_name_call', '')):
        return
    try:
        notes = json.loads(request.eius_context_json)
    except (TypeError, ValueError):
        return
    if (not isinstance(notes, list) or len(notes) != 1 or not isinstance(notes[0], dict)
            or set(notes[0]) != {'record', 'at', 'person_explanation'} or notes[0]['record'] != 2
            or not isinstance(notes[0]['person_explanation'], str)):
        return
    note = notes[0]
    match = _CONTRAST.fullmatch(note['person_explanation'])
    if not match:
        return
    bound = _bound_pair(source, request)
    if not bound:
        return
    current, earlier, answers = bound
    try:
        start, at, end = (datetime.fromisoformat(t) for t in (earlier['created_at'], note['at'], current['created_at']))
        if (not start.tzinfo or not start <= at <= end or start >= end
                or any(not start <= datetime.fromisoformat(a['recorded_at']) <= at for a in answers)):
            return
    except (KeyError, TypeError, ValueError):
        return
    check = _CHECK.fullmatch(current['memo'])
    if (not check or not earlier.get('memo') or match['topic'] not in (check['topic'], check['subject'])
            or not re.search(r'(?:^|、)' + re.escape(check['subject']) + r'が(?:心配|気がかり)(?:です)?。?$',
                             earlier['memo'])):
        return
    sources = [current['memo'], current['memo_action'], earlier['memo'],
               *[a['text'] for a in answers], match['wish'], match['topic'], match['condition'] or '']
    if (any(not isinstance(s, str) or _GUARD.search(s) or _SPEECH.search(s) or _UNSAFE_TEXT.search(s) for s in sources)
            or _AMBIGUOUS.search(match['wish']) or re.search(r'誰|相手|他人|家族|[はが]言', match['condition'] or '')):
        return
    return (f'今回は、{check[0].removesuffix("。")}んですね。'
            f'前に「{match["wish"]}」と教えてくださったことを、Emlisは思い出しました。')
