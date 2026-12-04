"""Receive the conditional wish and separate disclaimer established by the answer."""
import re

from emlis_ai_grounded_observation_plan import _top_level_text
from .emlis_self_understanding import _SELF_UNDERSTANDING_CONDITIONAL_WISH, _DISCLAIMED_WISH


def bound_wish_and_denial_reception(prepared, text):
    if prepared.checkpoint.assessment_status != 'RESOLVED' or len(prepared.accepted_nuclei) != 2:
        return None
    wish, disclaimer = prepared.accepted_nuclei
    if ('thread_subject:conditional_wish' not in wish.semantic_frame.attribute_codes
            or 'thread_subject:disclaimed_wish' not in disclaimer.semantic_frame.attribute_codes
            or prepared.thread.answers[-1].source.answer_text_private.strip() != text):
        return None
    resolver = prepared.thread.resolver()
    conditional = _SELF_UNDERSTANDING_CONDITIONAL_WISH.fullmatch(resolver.resolve(wish.source_span_ids[0]).raw_text)
    denied = _DISCLAIMED_WISH.fullmatch(resolver.resolve(disclaimer.source_span_ids[0]).raw_text)
    if conditional is None or denied is None:
        return None
    return (f'{conditional["condition"]}{conditional["connector"]}、{conditional["wish"]}んですね。'
            f'{denied["scope"]}たいわけではないことも、伝わりました。')


# Acknowledging an answer does not require a judgement about the person's
# character, reasons or progress. Use predicates and not the topic they describe.
_INFERRED_READING = re.compile(
    r'受動的|能動的|主体的|積極的|消極的|リーダーシップ|主導権|コントロール|支配欲|承認欲求'
    r'|(?:考え|理解|気づき|興味)(?:が|も)(?:深ま|育っ)|(?:バランス感覚|責任感|自信)(?:が|を)'
    r'|(?:という|ための)目的|(?:本当の|本当は[^。！？\r\n]{0,16}という)理由|根底には')
_STILL_ASKING = re.compile(
    r'(?:もし|まだ)[^。！？\r\n]{0,35}(?:具体的な)?(?:場面|イメージ|状況)[^。！？\r\n]{0,18}(?:あれば|浮かば|湧いていな)'
    r'|思い当たる[^。！？\r\n]{0,18}(?:場面|状況)[^。！？\r\n]{0,10}あれば'
    r'|(?:場面|状況|条件)[^。！？\r\n]{0,20}(?:教えて|聞かせて)(?:ほしい|ください|もらえ)')


_DATED_WISH = re.compile(
    r'(?P<day>昨日|一昨日|今日|前日|先週|先月)(?:の記録で|は|に)[、，]?[ \t]*'
    r'「(?P<wish>[^「」『』。\r\n]{2,90}たい)」(?:という(?:願望|希望|気持ち|思い)を|と)'
    r'(?:伝え|書|記録し|話し)')


def _misdated_wish(text, visible, source):
    from publish_governance import JST, parse_iso_utc
    from .natural_reply import _history_relative_day_matches

    current = source['current']
    current_at = parse_iso_utc(current.get('created_at'))
    if not current_at:
        return False
    # Compare a date only when the writer attributes a direct quote to a
    # record and the complete quote can be located in the person's writing.
    for match in _DATED_WISH.finditer(text):
        if visible[match.start('day'):match.end('day')] != match['day']:
            continue
        records = [(current, source['current_answers'])]
        records.extend((row['original'], row['answers']) for row in source['past_user_records'])
        dates = []
        for original, answers in records:
            fields = [original.get(key) or '' for key in ('memo', 'memo_action')]
            if any(match['wish'] in (_top_level_text(field) or '') for field in fields):
                at = parse_iso_utc(original.get('created_at'))
                if not at:
                    break
                dates.append(at.astimezone(JST).date())
            if any(match['wish'] in a['text'] for a in answers):
                break  # An answer can be written on a different day than its record.
        else:
            if dates and not any(_history_relative_day_matches(match['day'], current_at.astimezone(JST).date(), day)
                                 for day in dates):
                return True
    return False


_PAST_ATTRIBUTION = re.compile(r'以前|前(?:回|の記録)|過去の記録|昨日|一昨日|そのころ|当時')
_DENIES_READING = re.compile(r'わけでは(?:ない|なかった|ありません)|たくな(?:い|かった)|つもりは(?:ない|ありません)')


def _interpretations(sentence):
    for match in _INFERRED_READING.finditer(sentence):
        after = sentence[match.end():].split('、')[0]
        action = re.match(r'を[一-鿿]+', after)
        wording = match[0] + (action[0] if action else '')
        yield wording, bool(_DENIES_READING.search(after))


def overinterprets_bound_wish(text, source):
    visible = _top_level_text(text)
    if not visible:
        return False
    if _STILL_ASKING.search(visible) or _misdated_wish(text, visible, source):
        return True
    current = [source['current'].get(k) or '' for k in ('memo', 'memo_action')]
    current.extend(answer['text'] for answer in source['current_answers'])
    past = [record['original'].get(k) or '' for record in source['past_user_records'] for k in ('memo', 'memo_action')]
    past.extend(answer['text'] for record in source['past_user_records'] for answer in record['answers'])
    def readings(fields):
        return {claim for field in fields for sentence in re.split(r'[。！？\r\n]', _top_level_text(field) or '')
                for claim in _interpretations(sentence)}
    current_claims, past_claims = readings(current), readings(past)
    for sentence in re.split(r'[。！？\r\n]', visible):
        supported = past_claims if _PAST_ATTRIBUTION.search(sentence) else current_claims
        if any(claim not in supported for claim in _interpretations(sentence)):
            return True
    return False
