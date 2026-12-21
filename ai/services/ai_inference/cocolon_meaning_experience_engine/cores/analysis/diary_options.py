"""Locate a self-contained decision in a full diary, retaining its exact evidence."""
import re

from ...natural_reply_cognition import source_context_allows_finite_hints
from .activity_options import (
    _CONTACT, _ISSUE, _RELATIVE_CONTACT, _RESTATED, _UNSURE, _read, adjacent_option, method_candidate,
    option_candidate, restated_candidate, restated_option, restated_predicate,
)
from .ordinary_choice_evidence import _OTHER_ACTOR, _SELF, _START_OF_SCENE, _STOPS, WrittenChoice


def diary_candidate(text):
    return any(token in text for token in ('ので', 'から', 'たくて')) and (
        method_candidate(text) or any(option_candidate(part) for part in re.split(r'[。！？!?\r\n]', text)))


# A neighbouring sentence can qualify the selected one. Never remove a
# report, attributed account, correction or counterfactual to create a fact.
_QUALIFICATION = re.compile(
    r'聞いた話|話を聞い|(?:から|に)聞い|聞かされた|といって|の体験|の出来事|の行動|のエピソード|'
    r'の記録|伝聞|又聞き|人づて|他人|別人|のこと(?:だ|です)|したのは|たのは私|の言葉|'
    r'小説の|ニュースで見|今のは|実際は|実際には|本当は|事実では|けれど|'
    r'ではな(?:い|かった)|ではありませ|じゃな(?:い|かった)|できなかった|しなかった|しませんでした|予定|[“”]')
_OTHER_TRIP = re.compile(r'帰った|帰りま|帰らな|帰れな|乗らな|乗れな|歩かな|行かな|向かわな')
_OTHER_CONTACT = re.compile(r'電話|連絡|メッセージ|メール|手紙|LINE|送らな|送れな')


def _qualifies(option, other):
    if (not source_context_allows_finite_hints(other) or _QUALIFICATION.search(other)
            or _OTHER_ACTOR.search(_START_OF_SCENE.sub('', other))):
        return True
    if option.title:
        pattern = _OTHER_CONTACT if option.title.endswith('連絡方法') else _OTHER_TRIP
        return bool(pattern.search(other))
    if option.topic == '洗濯物を干した':
        return bool(re.search(r'洗濯|干[しさすせそ]|乾[かきくけこ]|取り込|しまい直', other))
    return '相談' in other if option.scene else option.topic in other


def _surroundings(originals, number, *quotes):
    # The evidence menu omits repeated sentences. A repeated aside must
    # neither veto a unique choice nor hide a correction outside that choice.
    for key, original in originals.items():
        parts = (original,)
        if key == number:
            for quote in quotes:
                parts = [fragment for part in parts for fragment in part.split(quote)]
        for part in parts:
            for sentence in re.split(r'(?<=[。！？!?\r\n])', part):
                if sentence.strip():
                    yield sentence.strip()


_ADJACENT_LINK = re.compile(r'(?:から|ため)(?:だ|です)(?:。|$)|(?:だから|そのため|なので)')


def adjacent_candidate(text):
    return '。' in text and bool(_ADJACENT_LINK.search(text))


def _desire(reason):
    return reason.endswith(('たかった', 'ほしかった', '欲しかった', 'たい', 'ほしい', '欲しい'))


def duplicate_wish_pair(node, unit, field):
    """A separate wish reading can repeat an already recorded choice and its reason."""
    from .semantic_admission import _semantic_qualification_spans

    roots = unit['evidence']
    if (node['perspective'] != 'SELF' or unit['source_mode'] != 'PERSON_WISH' or unit['unknowns']
            or len(roots) != 2 or field['field_path'] != 'memo' or field['source_role'] != 'ORIGINAL_INPUT'
            or not field.get('fragment_is_complete_field', True) or any(r['field'] != field['field'] for r in roots)):
        return False
    # Both identical citations must also occur together in the recorded
    # unit of this very node. No other node or partial quote can supply it.
    if not any(other['source_mode'] == 'RECORDED' and not other['unknowns']
               and any(pair == tuple(roots) for pair in zip(other['evidence'], other['evidence'][1:]))
               for other in node['units']):
        return False
    original = field['text']
    spans = _semantic_qualification_spans(original)
    for first, second in zip(spans, spans[1:]):
        if (len(first) + len(second) > 120 or first + second not in original
                or [s.strip(_STOPS) for s in (first, second)] != [r['quote'].strip(_STOPS) for r in roots]):
            continue
        option = adjacent_option(first + second)
        return bool(option and _desire(option.reason))
    return False


def _covers(original, number, sentence, passages):
    # A shorter citation can also occur inside a different sentence.
    # Check its position in the original before associating it here.
    text = sentence.strip(_STOPS)
    begin = original.index(sentence) + sentence.index(text)
    for n, quote in passages:
        if n != number or text not in quote or original.count(quote) != 1:
            continue
        offset = original.index(quote)
        if offset <= begin and begin + len(text) <= offset + len(quote):
            return True
    return False


def _adjacent_choices(record, originals, number, original, spans, events, thoughts):
    for i, (first, second) in enumerate(zip(spans, spans[1:])):
        # The menu can skip a duplicated or oversized sentence. Never
        # bridge that gap or pair text from separate source fields.
        if not first.endswith('。') or len(first) + len(second) > 120 or not _ADJACENT_LINK.search(second):
            continue
        start = original.index(first)
        stop = original.index(second) + len(second)
        if original[start + len(first):stop - len(second)].strip():
            continue
        if i and '相談' in first + second and _ISSUE.fullmatch(spans[i - 1]) and original[:start].endswith(spans[i - 1]):
            start -= len(spans[i - 1])
        quote = original[start:stop]
        if len(quote) > 120 or original.count(quote) != 1:
            continue
        option = adjacent_option(quote)
        if not option:
            continue
        action, reason = (second, first) if second.startswith(('だから', 'そのため', 'なので')) else (first, second)
        # A desire may explain a decision, but only recorded evidence
        # of the completed act can establish that it actually happened.
        reasons = thoughts if _desire(option.reason) else events
        if not _covers(original, number, action, events) or not _covers(original, number, reason, reasons):
            continue
        if any(_qualifies(option, other) or _ADJACENT_LINK.search(other)
               for other in _surroundings(originals, number, quote)):
            continue
        root = dict(field=number, quote=quote)
        yield WrittenChoice(record, (root,), option.context, option.action, (option.plain, option.polite),
                            'activity_options', paired_topic=option.topic)


_RESTATED_EXCLUSION = re.compile(
    r'取りやめ|中止|キャンセル|(?:し|やっ)て(?:い?な|い?ませ)|しなかっ|やらなかっ|やめ(?:た|ました)|'
    r'例え話|作り話|仮の話|フィクション|創作(?:だ|で)|まちがい|ウソ|誤記|引用|試しに書い|'
    r'事実と(?:は)?(?:違|ちが|異な)|(?:そう|そうしようと)(?:思った|考えた)だけ|のはやめま(?:す|した)|'
    r'本人では|私では|私じゃ|自分じゃ|他の人|別の人|人から聞|(?:[叔伯][父母]|祖父母?|祖母|甥|姪)[はがも]|'
    r'[〈〉《》［］｛｝‘’\[\]{}`]')
_TRIP_CHANGE = re.compile(r'帰っ|帰りま|行っ|行きま|向かっ|向かいま|行けな|向かえな|帰れな|乗っ|乗りま|歩い|歩きま')


def _explicit_repetition(original, action, reason, predicate, origins):
    # Both complete sentences must be independently locatable in the same
    # original, including the recipient, route or subject.
    if (original.count(action) != 1 or original.count(reason) != 1
            or not reason.startswith((action[:-1] + 'のは', action[:-1] + '理由は'))):
        return False
    start, end = original.index(action), original.index(reason)
    confirmed = False
    before = after = whole_reason = False
    for mode, quote in origins:
        if mode is None or original.count(quote) != 1:
            return False
        left = original.index(quote)
        right = left + len(quote)
        if mode == 'RECORDED':
            before |= right == start and quote.endswith('。')
            after |= left == start + len(action) and left < end and '。' in quote
            whole_reason |= left <= end and end + len(reason) <= right
        if left < start + len(action) - 1 and start < right:
            if mode != 'RECORDED':
                return False
            confirmed |= left <= start and start + len(action) - 1 <= right
        if left < end + len(reason.rstrip('。')) and end < right:
            # No partial predicate, plan, guess or competing reading of
            # these words may be replaced by an automatic interpretation.
            if (mode != 'RECORDED' or not (left <= end and right >= end + len(reason.rstrip('。'))
                    or quote.strip(_STOPS) == reason.removesuffix('。').removesuffix(predicate).rstrip(_STOPS))):
                return False
    # If PLAN skipped the act, recover only one complete sentence bounded
    # on both sides by recorded first-person passages. The explanation
    # must itself be quoted in full. A reason alone never establishes an act.
    return confirmed or (before and after and whole_reason)


def _restated_choices(record, originals, number, original, spans, events, thoughts, origins):
    if any(_RESTATED_EXCLUSION.search(text) for text in originals.values()):
        return
    explanations = [s for s in spans if restated_predicate(s)]
    if len(explanations) != 1:
        return
    reason, = explanations
    predicate = restated_predicate(reason)
    prior = spans[:spans.index(reason)]
    for first in prior:
        if not first.endswith('。') or len(first) + len(reason) > 120:
            continue
        option = restated_option(first, reason)
        # A complete action can occur again as the opening clause of its
        # own explanation. Its original full stop separates the two roots.
        if not option:
            continue
        recorded = (number, first.strip(_STOPS)) in events or _covers(original, number, first, events)
        reasons = thoughts if _desire(option.reason) else events
        # PLAN may cite the complete causal predicate after the comma.
        # Its target still has to match in the same original sentence.
        explained = _covers(original, number, reason, reasons) or (
            original.count(predicate) == 1 and _covers(original, number, predicate, reasons))
        if not (recorded and explained) and not _explicit_repetition(original, first, reason, predicate, origins):
            continue
        # Inspect everything outside the two exact citations, including
        # repeated sentences omitted from the model's menu and the action field.
        if any(_qualifies(option, sentence) or option.reason + 'のは' in sentence or _ADJACENT_LINK.search(sentence)
               or (option.title and not option.title.endswith('連絡方法') and _TRIP_CHANGE.search(sentence))
               or (not option.title and (option_candidate(sentence) or option.alternative + 'で' in sentence))
               for sentence in _surroundings(originals, number, first, reason)):
            continue
        roots = (dict(field=number, quote=first), dict(field=number, quote=reason))
        yield WrittenChoice(record, roots, option.context, option.action, (option.plain, option.polite),
                            'activity_options', paired_topic=option.topic)


def diary_choices(record, fields, memo_events, *, adjacent=False, thoughts=(), restated=False, origins=None):
    from .semantic_admission import _semantic_qualification_spans

    if any(not field.get('fragment_is_complete_field', True) or field['text'].strip() != original.strip()
           for field, original in fields.values()):
        return
    originals = {field['field']: original for field, original in fields.values()}
    for number, original in originals.items():
        spans = _semantic_qualification_spans(original)
        if restated and restated_candidate(original):
            yield from _restated_choices(record, originals, number, original, spans, memo_events, thoughts,
                                         (origins or {}).get(number, ()))
        if adjacent and adjacent_candidate(original):
            yield from _adjacent_choices(record, originals, number, original, spans, memo_events, thoughts)
        for i, sentence in enumerate(spans):
            if len(sentence) > 120 or not diary_candidate(sentence):
                continue
            # An issue introduced in the immediately preceding sentence
            # qualifies this consultation only within the same original field.
            quote = sentence
            if i and _ISSUE.fullmatch(spans[i - 1]) and '相談' in sentence:
                quote = spans[i - 1] + sentence
            if (len(quote) > 120 or original.count(quote) != 1
                    or not any(n == number and sentence.strip(_STOPS) in q and q in original for n, q in memo_events)):
                continue
            option = _read(quote, diary=True)
            if not option:
                continue
            if not option.title and len(originals) == 1 and original.strip() == quote:
                continue  # Already handled by recorded_option.
            if any(_qualifies(option, other) for other in _surroundings(originals, number, quote)):
                continue
            root = dict(field=number, quote=quote)
            yield WrittenChoice(record, (root,), option.context, option.action, (option.plain, option.polite),
                                'activity_options', paired_topic=option.topic)


# Only roles identifying distinct relatives can separate two calls.
# For instance, 友人 and 同僚 might refer to the same person.
_DISTINCT_RELATIVES = frozenset(('父', '母', '兄', '姉', '弟', '妹', '祖父', '祖母', '叔父', '叔母', '伯父', '伯母', '夫', '妻'))


# An account may still change the subject of an apparently explicit
# reason (「返事がほしかったのは姉だ」) or attribute the whole diary to someone else.
_CONTACT_REATTRIBUTION = re.compile(r'のは|理由は|の日記|の手記|の作文|書き写|なりきって|転載|代筆')


def named_contact_candidate(text):
    return bool(_RELATIVE_CONTACT.search(text) or ('のは' in text or '理由は' in text) and _CONTACT.search(text))


def _relative(text):
    action = _SELF.sub('', text.removesuffix('。'), count=1)
    match = _CONTACT.fullmatch(action) or _RELATIVE_CONTACT.fullmatch(action)
    if match and match['person'] in _DISTINCT_RELATIVES:
        return match['person']


def named_contact_choices(record, fields, events, thoughts, origins):
    """Match each complete contact to its named explanation, even across the two input fields."""
    from .semantic_admission import _semantic_qualification_spans

    if not any(named_contact_candidate(text) for _, text in fields.values()):
        return
    # A single, directly linked sentence can also be a person's answer
    # to either DeepInsight question. Never use the question as evidence.
    if set(fields) == {'memo'}:
        field, text = fields['memo']
        if (field['source_role'] in ('ORIGINAL_INPUT', 'USER_DEEP_INSIGHT_ANSWER')
                and field.get('fragment_is_complete_field', True) and field['text'] == text
                and len(text) <= 120 and _RELATIVE_CONTACT.search(text) and not _UNSURE.search(text)
                and not _CONTACT_REATTRIBUTION.search(text)
                and (field['field'], text.strip(_STOPS)) in events and not _RESTATED_EXCLUSION.search(text)):
            option = _read(text, diary=True, relatives=True)
            if option and _RELATIVE_CONTACT.fullmatch(option.plain):
                root = dict(field=field['field'], quote=text)
                yield WrittenChoice(record, (root,), option.context, option.action, (option.plain, option.polite),
                                    'activity_options', paired_topic=option.topic)
                return
    actions, explanations = {}, {}
    for name, (field, text) in fields.items():
        if (field['source_role'] != 'ORIGINAL_INPUT' or not field.get('fragment_is_complete_field', True)
                or field['text'] != text or _RESTATED_EXCLUSION.search(text)):
            return
        number = field['field']
        spans = set(_semantic_qualification_spans(text))
        for sentence in (s.strip() for s in re.split(r'(?<=[。！？!?\r\n])', text)):
            if not sentence:
                continue
            target = _RESTATED.fullmatch(sentence)
            relative = _relative(target['target'] if target else sentence)
            if not relative:
                # Also inspect duplicates and text omitted from the evidence menu.
                if (not source_context_allows_finite_hints(sentence) or _QUALIFICATION.search(sentence)
                        or _OTHER_ACTOR.search(_START_OF_SCENE.sub('', sentence))
                        or _OTHER_CONTACT.search(sentence) or _ADJACENT_LINK.search(sentence)
                        or _CONTACT_REATTRIBUTION.search(sentence)):
                    return
                continue
            group = explanations if target else actions
            if relative in group or sentence not in spans:
                return
            group[relative] = (name, number, sentence)
    if not explanations or not explanations.keys() <= actions.keys():
        return
    matches = []
    for person, (name, number, action) in actions.items():
        original = fields[name][1]
        # Keep the punctuation here. A bare verb may occur both in the
        # explanation and in the independent sentence proving it happened.
        citations = ((number, quote) for mode, quote in origins.get(number, ())
                     if mode == 'RECORDED' and (number, quote.strip(_STOPS)) in events)
        if not _covers(original, number, action, citations):
            return
        if person not in explanations:
            continue
        source, other, reason = explanations[person]
        if name == source:
            if original.index(action) >= original.index(reason) or len(actions) == 1:
                return  # Single-contact diaries use the original restated reading.
        elif (name, source) != ('memo_action', 'memo'):
            return
        option = restated_option(action, reason)
        if not option or len(action) + len(reason) > 120:
            return
        passages = thoughts if _desire(option.reason) else events
        if not _covers(fields[source][1], other, reason, passages):
            return
        roots = (dict(field=number, quote=action), dict(field=other, quote=reason))
        matches.append(WrittenChoice(record, roots, option.context, option.action, (option.plain, option.polite),
                                     'activity_options', paired_topic=option.topic))
    yield from matches
