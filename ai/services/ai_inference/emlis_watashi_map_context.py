"""Use a saved map's still-visible choice evidence in a Premium reception."""
from __future__ import annotations

import asyncio
from hashlib import sha256
import re
from uuid import UUID

from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
    _CHOICE_ACTION, _CHOICE_SELF_ACTOR, _COMPARED_CHOICE_FORMS, _choice_condition_key, _choice_particle,
    _matching_original_choice_pairs,
    _original_complete_choice,
    _semantic_display_sentences,
)
from cocolon_meaning_experience_engine.emlis_thread_source import identity
from cocolon_meaning_experience_engine.emlis_answer_update import _FEELING, _NOW, _THEN, _UNKNOWN, _WITHDRAWAL
from cocolon_meaning_experience_engine.natural_reply_cognition import source_context_allows_finite_hints
from publish_governance import parse_iso_utc
from supabase_client import sb_get

_FIELDS = ('memo', 'memo_action')
_PLACE_GUARD = 'emlis-watashi-map-places-v1'


def _written_choice(record, field_name):
    quote = (record.get(field_name) or '').strip()
    if not quote or len(quote) > 180:
        return None
    field = dict(field=field_name, source_role='ORIGINAL_INPUT', field_path=field_name, text=quote)
    parsed = _original_complete_choice(field, quote, _semantic_display_sentences({'fields': [field]}))
    if parsed is None:
        return None
    target, choice, action, ending = parsed
    return target, quote, choice, action, ending


def _current_choice(original):
    if not source_context_allows_finite_hints(*(original.get(field) or '' for field in _FIELDS)):
        return None
    choices = {_written_choice(original, field) for field in _FIELDS} - {None}
    return next(iter(choices)) if len(choices) == 1 else None


def _choice_key(choice):
    return choice[0], _choice_condition_key(choice[2][0]), choice[3]


def _keeps_original_choice(answer):
    text = answer.strip().rstrip('。．.')
    # A standalone acknowledgement of uncertainty adds no choice evidence.
    if _UNKNOWN.fullmatch(text):
        return True
    time = _THEN.match(text) or _NOW.match(text)
    return (time is not None and '本当は' not in text and '実際は' not in text
            and source_context_allows_finite_hints(text) and _FEELING.fullmatch(text[time.end():]) is not None)


_ANSWER_PREFACE = re.compile(
    r'^(?:(?:今回|あの時|その時|あのとき|そのとき|当時)(?:は|も)?[、，, ]*)?'
    r'(?:(?:実際に|実際は|本当は|正しくは|訂正します)[、，, ]*)?')
_IMPLIED_TARGET = re.compile(r'^(?:[こそ]れ|[こそ]の(?:件|依頼|頼み|仕事|お願い))を[、，, ]*')
_OTHER_CHOOSER = re.compile(
    r'のは[、，, ]*(?:(?:私|わたし|自分|僕|ぼく|俺)(?:では|じゃ)(?:ない(?:です)?|ありません|なかった|'
    r'なく(?:て)?[、，, ]*[^。！？!?「」『』]+)|'
    r'(?:姉|妹|兄|弟|母|父|友人|同僚|先輩|後輩|上司|相手|[一-鿿々ァ-ヺ]{1,12}さん)(?:です|でした|だ|だった)?)')


def _opposite_actions(action):
    return {other for positive, negatives, _ in _COMPARED_CHOICE_FORMS for negative in negatives
            for choice, other in ((positive, negative), (negative, positive)) if choice == action}


def _action_denials(action):
    if not any(action == positive for _, positive, *_ in _CHOICE_ACTION):
        return set()
    stem = action[:-1] + ('で' if action.endswith('だ') else 'て')
    return {stem + ending for ending in ('いない', 'いません', 'ない', 'ません')}


def _unnamed_choice_conflicts(answer, action):
    """An omitted object can rule out a comparison, never establish one."""
    opposites = _opposite_actions(action)
    contrary = opposites | _action_denials(action)
    for _, positive, polite, negative, neg_polite in _CHOICE_ACTION:
        if positive in opposites:
            contrary.add(polite)
        if negative in opposites:
            contrary.add(neg_polite)
    sentences = _semantic_display_sentences(
        {'fields': [dict(field='memo', text=answer)]}, include_unpunctuated=True)
    for sentence in sentences.get('memo', ()):
        text = _ANSWER_PREFACE.sub('', sentence.strip().rstrip('。．.!！'))
        text = re.sub(r'(?:から|ため)(?:です|でした)$', '', text)
        text = _IMPLIED_TARGET.sub('', _CHOICE_SELF_ACTOR.sub('', text))
        if text in contrary or (text.startswith(action) and _OTHER_CHOOSER.fullmatch(text[len(action):])):
            return True
    return False


def _answered_choice(original, answers):
    """A new reason can clarify an already written action, without changing it."""
    current = _written_choice({'memo': answers[-1]}, 'memo')
    if current is None:
        return None
    preceding = answers[:-1]
    if len(preceding) == 2:
        # Only an explicit withdrawal of the entire earlier answer can
        # retire it. Neither a new reason nor a generic denial suffices.
        withdrawal = _WITHDRAWAL.fullmatch(preceding[1].strip().rstrip('。．.'))
        if (withdrawal and current[0] not in preceding[0]
                and withdrawal['old'].rstrip('。．.') == preceding[0].strip().rstrip('。．.')):
            preceding = ()
    for earlier in preceding:
        if current[0] in earlier:
            earlier_choice = _written_choice({'memo': earlier}, 'memo')
            if earlier_choice is None or _choice_key(earlier_choice) != _choice_key(current):
                return None
        elif _unnamed_choice_conflicts(earlier, current[3]):
            return None
    return _supported_choice(original, current)


def _supported_choice(original, current):
    """Check both fields before using a decision or its reason in a comparison."""
    if current is None or not source_context_allows_finite_hints(*(original.get(field) or '' for field in _FIELDS)):
        return None
    target, _, details, action, _ = current
    key = _choice_key(current)
    original_choices = [choice for field in _FIELDS if (choice := _written_choice(original, field)) is not None]
    if any(choice[0] == target and _choice_key(choice) != key for choice in original_choices):
        return None
    # An explicit, completed choice in the original can gain its reason from
    # the answer. A bare mention of the same object does not bind the two.
    written_fields = [dict(field=field, text=original.get(field) or '') for field in _FIELDS]
    standalone = _semantic_display_sentences({'fields': written_fields}, include_unpunctuated=True)
    actions = set()
    for field, sentences in standalone.items():
        for sentence in sentences:
            if target not in sentence:
                continue
            # A reasoned decision inside a longer note can contradict the
            # proposed comparison. Only whole fields can supply its reason.
            if sentence != original[field].strip():
                other = _written_choice({field: sentence}, field)
                if other and other[0] == target and _choice_key(other) != key:
                    return None
            actor = _CHOICE_SELF_ACTOR.match(sentence)
            if actor and sentence.startswith(target + 'を', actor.end()):
                actions.add(sentence[actor.end() + len(target) + 1:].rstrip('。．.'))
    supported = set(details[2])
    completed = {form for _, *forms in _CHOICE_ACTION for form in forms}
    if actions & (completed - supported):
        return None
    # A denial of the same act (引き受けていない, 選んでいません) does
    # not establish the opposite choice, but it rules out this comparison.
    if actions & _action_denials(action):
        return None
    if actions & supported or any(_choice_key(choice) == key for choice in original_choices):
        return current
    return None


def _candidate_contrast_pairs(projection, target):
    from analysis_cumulative_service import _plan_structures

    if projection['wire_kind'] != 'watashi.map.v3':
        return ()
    choice_nodes = {node['node_ref'] for node in projection['nodes']
                    if node['perspective'] == 'SELF' and node['node_kind'] == 'CHOICE_OUTPUT'}
    contrasts = {frozenset((edge['from_ref'], edge['to_ref'])) for edge in projection['edges']
                 if edge['relation_kind'] == 'CONTEXT_CONTRAST' and edge['from_ref'] != edge['to_ref']}
    qualifying_axes = []
    for axis in _plan_structures(projection) or ():
        if axis['scope'] != 'across_records' or not axis['title'].startswith(target + 'を'):
            continue
        node_refs = axis['node_refs']
        eligible_nodes = choice_nodes.intersection(node_refs)
        pairs = [tuple(ref for ref in node_refs if ref in edge) for edge in contrasts if edge <= eligible_nodes]
        if pairs:
            qualifying_axes.append(tuple(sorted(pairs)))
    return qualifying_axes[0] if len(qualifying_axes) == 1 else ()


def _witnesses(saved, node_refs):
    if not saved or not isinstance(saved.get('nodes'), list):
        return None
    by_node = {node['node_ref']: node for node in saved['nodes'] if node['node_ref'] in node_refs}
    if set(by_node) != set(node_refs):
        return None
    witnesses = []
    for node_ref in node_refs:
        node = by_node[node_ref]
        if len(node['record_refs']) != 1 or len(node['evidence_refs']) != 1:
            return None
        record, = node['record_refs']
        evidence, = node['evidence_refs']
        if str(UUID(record)) != record or evidence['field_path'] not in _FIELDS:
            return None
        witnesses.append((record, evidence))
    return witnesses if witnesses[0][0] != witnesses[1][0] else None


async def _visible_records(owner, ids, *, places=False):
    reply = await sb_get('/rest/v1/emotions', params={
        'select': 'id,user_id,created_at,memo,memo_action,is_secret' + (',category' if places else ''),
        'id': f'in.({",".join(ids)})', 'user_id': 'eq.' + owner,
        'is_secret': 'eq.false', 'limit': str(len(ids)),
    }, read_retry_count=0, timeout=0.9)
    if reply.status_code != 200:
        return {}
    rows = reply.json()
    if not isinstance(rows, list) or len(rows) != len(ids):
        return {}
    records = {row['id']: row for row in rows if row['user_id'] == owner and row['is_secret'] is False}
    return records if records.keys() == set(ids) else {}


def _records_guard(records, *, places=False):
    sources = [(rid, row['created_at'], row.get('memo') or '', row.get('memo_action') or '')
               for rid, row in sorted(records.items())]
    if places:
        return identity(_PLACE_GUARD, sources, [records[rid]['category'] for rid in sorted(records)])
    return identity('emlis-watashi-map-choices', sources)


def _matches_current(row, original, before, *, places=False):
    """The thread snapshot and the visible record must describe the same input."""
    if parse_iso_utc(row['created_at']) != before:
        return False
    if places:
        return all(row.get(k) == original.get(k) for k in (*_FIELDS, 'category'))
    return all((row.get(k) or '') == (original.get(k) or '') for k in _FIELDS)


def _eligible_report(result, before, *, saved=False):
    if ((not saved and result['subscription_tier'] != 'premium') or result.get('prior_disproven')
            or len(result['items']) != 1):
        return None
    report, = result['items']
    generated = parse_iso_utc(report['generated_at'])
    end = parse_iso_utc(report['period_end'])
    return report if generated is not None and end is not None and end <= generated < before else None


_PICKUP = re.compile(r'(?P<part>[^がはも、。「」]{1,30})が店頭受け?取(?:り)?の対象(?P<ending>だった|ではなかった)')


def _choice_closing(condition, action, *, answered):
    pickup = _PICKUP.fullmatch(condition)
    if pickup:
        # Eligibility is a reason for the decision, not proof of collection.
        reason = '店頭で受け取れる' if pickup['ending'] == 'だった' else '店頭で受け取れない'
    else:
        reason = condition
    if answered:
        return (f'今のお答えから、前に{action}ときと同じように、'
                f'今回も{reason}ことが決め手だったと分かりました。')
    return f'前に{action}ときも今回も、{reason}ことが決め手になったんですね。'


def choice_reception_covers(choice, map_reception):
    """Drop a standalone recap only when this entire choice is still visible."""
    target, _, details, completed, _ = choice
    condition = _choice_condition_key(details[0])
    closing = _choice_closing(condition, completed, answered=False)
    if not map_reception.endswith(closing):
        return False
    opening = map_reception.removesuffix(closing)
    pickup = _PICKUP.fullmatch(condition)
    for other in _opposite_actions(completed):
        prior = f'以前、{target}{_choice_particle(other)}{other}'
        if pickup:
            status = '対象外' if pickup['ending'] == 'だった' else '対象'
            if opening == f"{prior}ときは、{pickup['part']}が店頭受け取りの{status}でしたね。":
                return True
        elif opening.startswith(prior + 'のは、') and opening.endswith('からでしたね。'):
            return True
    return False


def _matching_reception(current, witnesses, records, generated, *, answered=False):
    target, _, current_choice, current_action, _ = current
    current_condition = _choice_condition_key(current_choice[0])
    cases = []
    for rid, ref in witnesses:
        row = records[rid]
        recorded = parse_iso_utc(row['created_at'])
        field = row.get(ref['field_path']) or ''
        # Require the exact original field the map used for this choice.
        if (recorded is None or recorded >= generated
                or (ref['scalar_start'], ref['scalar_end']) != (0, len(field))
                or ref['literal_sha256'] != sha256(field.encode('utf-8')).hexdigest()):
            return None
        written = _supported_choice(row, _written_choice(row, ref['field_path']))
        if written is None or written[0] != target:
            return None
        _, quote, choice, action, ending = written
        cases.append((rid, None, quote, choice, action, ending))
    pairs = _matching_original_choice_pairs(cases, godan=True)
    if len(cases) != 2 or len(pairs) != 1:
        return None
    first, second = pairs[0][:2]
    # Bind the reason and the action together. The current choice can be on
    # either side; the opposite reason always comes from the other witness.
    matching, other = (first, second) if first[4] == current_action else (second, first)
    if matching[4] != current_action or _choice_condition_key(matching[3][0]) != current_condition:
        return None
    opposite = _choice_condition_key(other[3][0])
    if max(len(opposite), len(current_condition)) > 52:
        return None
    previous = f'以前、{target}{_choice_particle(other[4])}{other[4]}'
    pickup = _PICKUP.fullmatch(current_condition)
    if pickup:
        past = _PICKUP.fullmatch(opposite)
        if not past or past['part'] != pickup['part'] or past['ending'] == pickup['ending']:
            return None
        status = '対象外' if past['ending'] == 'ではなかった' else '対象'
        opening = f"{previous}ときは、{past['part']}が店頭受け取りの{status}でしたね。"
    else:
        opening = f'{previous}のは、{opposite}からでしたね。'
    return opening + _choice_closing(current_condition, current_action, answered=answered)


def _place_account(row):
    """The entire written reason and action must still explain each other."""
    from cocolon_meaning_experience_engine.cores.analysis.activity_places import _WANT_LINK, place_topic, read

    topic = place_topic(row.get('category'))
    memo, action = (row.get(k) or '' for k in _FIELDS)
    # In a fully parsed reason + completed action, したい qualifies
    # the purpose only. All qualifiers on the action still apply.
    context = re.sub(r'したい(?:ので|から)、?$', '', memo)
    if (not topic or not source_context_allows_finite_hints(context, action)
            or memo and action and not (_WANT_LINK.search(memo) or re.search(r'(?:ので|から|ため)、?$', memo))):
        return None
    scene = read(memo + action)
    if scene:
        return scene, topic


def _place_points(projection, scene):
    from analysis_cumulative_service import _plan_structures
    from cocolon_meaning_experience_engine.cores.analysis.activity_place_groups import reconstruct
    from cocolon_meaning_experience_engine.cores.analysis.activity_places import PLACE_EDGE

    axes = [axis for axis in _plan_structures(projection) or () if axis['scope'] == 'across_records'
            and axis['title'] == scene.plain + '場所と理由']
    if len(axes) != 1:
        return None
    axis, = axes
    refs = axis['node_refs']
    nodes = {n['node_ref']: n for n in projection['nodes']}
    links = [e for e in projection['edges'] if e['from_ref'] in refs or e['to_ref'] in refs]
    if (len(refs) not in (3, 4) or len(set(refs)) != len(refs)
            or len(links) != len(refs) - 1 or not set(refs) <= nodes.keys()
            or any(e['label'] != PLACE_EDGE or e['relation_kind'] != 'CONTEXT_CONTRAST'
                   or [e['from_ref'], e['to_ref']] != refs[i:i+2] for i, e in enumerate(links))):
        return None
    points = [nodes[r] for r in refs]
    if any(n['perspective'] != 'SELF' or n['node_kind'] != 'CHOICE_OUTPUT' or n['unknowns']
           or n['context'] or n['title'] != n['summary'] for n in points):
        return None
    for result, texts, topics in reconstruct(points):
        if (all(axis.get(k) == result[k] for k in ('title', 'criterion', 'description'))
                and result['captions'] == [e['explanation'] for e in links]):
            return [(point, [(texts[j], topics[j]) for j in group])
                    for point, group in zip(points, result['groups'], strict=True)]


def _place_witnesses(saved, points, rid):
    """Keep each thought and action attached to the same original record."""
    from cocolon_meaning_experience_engine.cores.analysis.activity_place_groups import account_roots

    if not saved or not saved.get('nodes') or not saved.get('members'):
        return None
    nodes = {n['node_ref']: n for n in saved['nodes']}
    witnesses = {}
    for point, entries in points:
        node = nodes.get(point['node_ref'])
        if (not node or any(node.get(key) != value for key, value in point.items())
                or len(node['record_refs']) != len(entries) or not (groups := account_roots(node))):
            return None
        for record, entry, roots in zip(node['record_refs'], entries, groups, strict=True):
            members = [m for m in saved['members'] if m['saved_record_ref'] == record
                       and m['inclusion_status'] == 'INCLUDED' and m['member_role'] == 'PERIOD_RECORD_IDENTITY']
            if (record == rid or record in witnesses or str(UUID(record)) != record or len(members) != 1
                    or roots[0]['source_envelope_id'] not in members[0]['child_source_envelope_refs']):
                return None
            witnesses[record] = (*entry, roots)
    return witnesses


async def _place_reception(owner, original, rid, report, projection, current):
    from analysis_cumulative_service import _saved_branch_review
    from cocolon_meaning_experience_engine.cores.analysis.activity_places import read

    scene, topic = current
    points = _place_points(projection, scene)
    if not points or not any(t == topic and read(text) == scene for _, group in points for text, t in group):
        return None
    saved = await _saved_branch_review(owner, report, projection, (
        'nodes:private_evidence->graph->nodes', 'members:private_evidence->source_members'))
    witnesses = _place_witnesses(saved, points, rid)
    if not witnesses:
        return None
    records = await _visible_records(owner, (*witnesses, rid), places=True)
    if not records or not _matches_current(records[rid], original, parse_iso_utc(original['created_at']), places=True):
        return None
    generated = parse_iso_utc(report['generated_at'])
    matches, contrasts = [], []
    for record, (text, setting, roots) in witnesses.items():
        row = records[record]
        recorded = parse_iso_utc(row['created_at'])
        account = _place_account(row)
        if (not recorded or recorded >= generated or not account or account[1] != setting
                or [r['field_path'] for r in roots] != [k for k in _FIELDS if row.get(k)]
                or ''.join(row.get(k) or '' for k in _FIELDS) != text):
            return None
        for ref in roots:
            field = row[ref['field_path']]
            if ((ref['scalar_start'], ref['scalar_end']) != (0, len(field))
                    or ref['literal_sha256'] != sha256(field.encode('utf-8')).hexdigest()):
                return None
        if account == current:
            matches.append(record)
        elif setting == topic and account[0].reason != scene.reason:
            contrasts.append((record, account[0]))
    same_place = [pair for pair in contrasts if pair[1].place == scene.place]
    alternatives = same_place or contrasts
    if len(matches) != 1 or len(alternatives) != 1:
        return None
    other_id, other = alternatives[0]
    setting = '勉強' if topic == '学習' else topic
    if scene.wish:
        wish = scene.reason.removesuffix('かった') + 'い'
        text = f'{setting}では以前も、{wish}ときに{scene.place}を選んでいましたね。'
    else:
        text = f'以前も{setting}のときに、{scene.reason}ので{scene.place}で{scene.polite}ね。'
    if same_place:
        text += f'{other.reason}ときも、同じ{scene.place}でした。'
    else:
        text += f'{other.reason}ときは、{other.place}でした。'
    ids = [matches[0], other_id]
    used = {key: records[key] for key in (*ids, rid)}
    return dict(text=text, binding=dict(report_id=report['id'], generated_at=report['generated_at'],
                witness_ids=ids, records_guard=_records_guard(used, places=True)))


async def read_emlis_watashi_map_context(owner, original, *, binding=None, answers=()):
    """Compose a reception or revalidate only its saved map and visible witnesses."""
    from analysis_cumulative_service import _saved_branch_review, read_maps

    before = parse_iso_utc(original['created_at'])
    if before is None:
        return None
    rid = str(UUID(original['id']))
    # Submitting an original changes the live cumulative guard. The retained
    # read checks the earlier saved map against its exact remaining cohort.
    if binding is not None:
        ids = tuple(str(UUID(value)) for value in binding['witness_ids'])
        if len(set(ids)) != 2 or rid in ids:
            return None
        places = binding['records_guard'].startswith(_PLACE_GUARD + '-')
        result, records = await asyncio.gather(
            read_maps(owner, retained=True, retained_latest_only=True, metadata_only=True),
            _visible_records(owner, (*ids, rid), places=places))
        report = _eligible_report(result, before, saved=True)
        if (report and records and report['id'] == binding['report_id']
                and report['generated_at'] == binding['generated_at']
                and _matches_current(records[rid], original, before, places=places)
                and _records_guard(records, places=places) == binding['records_guard']):
            return binding
        return None
    current = _answered_choice(original, answers) if answers else None
    answered = current is not None
    from cocolon_meaning_experience_engine.purchase_outlook import keeps_choice
    pending_use = not answered and keeps_choice(original, answers)
    if not answered and (pending_use or all(_keeps_original_choice(answer) for answer in answers)):
        current = _supported_choice(original, _current_choice(original))
    place = _place_account(original) if current is None and not answers else None
    if current is None and place is None:
        return None
    result = await read_maps(owner, retained=True, retained_latest_only=True)
    report = _eligible_report(result, before)
    if report is None:
        return None
    projection = report['content_json']['watashiMap']
    if place:
        return await _place_reception(owner, original, rid, report, projection, place)
    pairs = _candidate_contrast_pairs(projection, current[0])
    if not pairs:
        return None
    saved = await _saved_branch_review(owner, report, projection, ('nodes:private_evidence->graph->nodes',))
    candidates = [witnesses for pair in pairs if (witnesses := _witnesses(saved, pair))
                  and all(record != rid for record, _ in witnesses)]
    if not candidates:
        return None
    record_ids = sorted({record for witnesses in candidates for record, _ in witnesses})
    records = await _visible_records(owner, (*record_ids, rid))
    if not records or not _matches_current(records[rid], original, before):
        return None
    generated = parse_iso_utc(report['generated_at'])
    matched = [(witnesses, line) for witnesses in candidates
               if (line := _matching_reception(current, witnesses, records, generated, answered=answered))]
    if len(matched) != 1:
        return None
    witnesses, line = matched[0]
    if pending_use and current[3]=='買った' and (pickup := _PICKUP.fullmatch(_choice_condition_key(current[2][0]))):
        # The two checked witnesses already establish a contrast. Express
        # it once, without repeating the current purchase or its feelings.
        if pickup['ending']=='だった':
            part = pickup['part']
            line = (f"以前、{current[0]}を買わなかったときは、{part}が店頭受け取りの対象外でした。"
                    "前に買ったときも今回も、店頭で受け取れることが決め手の一つだったんですね。")
    ids = [record for record, _ in witnesses]
    used_records = {record: records[record] for record in (*ids, rid)}
    return {'text': line, 'binding': {'report_id': report['id'], 'generated_at': report['generated_at'],
        'witness_ids': ids, 'records_guard': _records_guard(used_records)}}
