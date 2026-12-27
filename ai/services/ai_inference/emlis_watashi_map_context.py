"""Use a saved map's still-visible choice evidence in a Premium reception."""
from __future__ import annotations

import asyncio
from hashlib import sha256
from uuid import UUID

from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
    _CHOICE_ACTION, _CHOICE_SELF_ACTOR, _choice_condition_key, _matching_original_choice_pairs,
    _original_complete_choice,
    _semantic_display_sentences,
)
from cocolon_meaning_experience_engine.emlis_thread_source import identity
from cocolon_meaning_experience_engine.emlis_answer_update import _FEELING, _NOW, _THEN, _UNKNOWN
from cocolon_meaning_experience_engine.natural_reply_cognition import source_context_allows_finite_hints
from publish_governance import parse_iso_utc
from supabase_client import sb_get

_FIELDS = ('memo', 'memo_action')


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


def _answered_choice(original, answers):
    """A new reason can clarify an already written action, without changing it."""
    if not source_context_allows_finite_hints(*(original.get(field) or '' for field in _FIELDS)):
        return None
    current = _written_choice({'memo': answers[-1]}, 'memo')
    if current is None:
        return None
    target, _, details, _, _ = current
    key = _choice_key(current)
    original_choices = [choice for field in _FIELDS if (choice := _written_choice(original, field)) is not None]
    if any(choice[0] == target and _choice_key(choice) != key for choice in original_choices):
        return None
    for earlier in answers[:-1]:
        if target in earlier:
            earlier_choice = _written_choice({'memo': earlier}, 'memo')
            if earlier_choice is None or _choice_key(earlier_choice) != key:
                return None
    # An explicit, completed choice in the original can gain its reason from
    # the answer. A bare mention of the same object does not bind the two.
    written_fields = [dict(field=field, text=original.get(field) or '') for field in _FIELDS]
    standalone = _semantic_display_sentences({'fields': written_fields}, include_unpunctuated=True)
    actions = {bare[len(target) + 1:] for sentences in standalone.values() for sentence in sentences
               if _CHOICE_SELF_ACTOR.match(sentence)
               and (bare := _CHOICE_SELF_ACTOR.sub('', sentence.rstrip('。．.'), count=1)).startswith(target + 'を')}
    supported = set(details[2])
    completed = {form for _, *forms in _CHOICE_ACTION for form in forms}
    if actions & (completed - supported):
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


async def _visible_records(owner, ids):
    reply = await sb_get('/rest/v1/emotions', params={
        'select': 'id,user_id,created_at,memo,memo_action,is_secret',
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


def _records_guard(records):
    sources = [(rid, row['created_at'], row.get('memo') or '', row.get('memo_action') or '')
               for rid, row in sorted(records.items())]
    return identity('emlis-watashi-map-choices', sources)


def _eligible_report(result, before):
    if (result['subscription_tier'] != 'premium' or result.get('prior_disproven')
            or len(result['items']) != 1):
        return None
    report, = result['items']
    generated = parse_iso_utc(report['generated_at'])
    end = parse_iso_utc(report['period_end'])
    return report if generated is not None and end is not None and end <= generated < before else None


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
        written = _written_choice(row, ref['field_path'])
        if written is None or written[0] != target:
            return None
        _, quote, choice, action, ending = written
        cases.append((rid, None, quote, choice, action, ending))
    if (not _matching_original_choice_pairs(cases, godan=True)
            or not any(_choice_condition_key(case[3][0]) == current_condition and case[4] == current_action
                       for case in cases)):
        return None
    # The pair has already passed the map's original-field comparison and
    # visibility checks. Use both sides, including the occasion on which
    # the writer chose differently. Never infer an opposite condition.
    if len(cases) == 2:
        other = next((case for case in cases if case[4] != current_action), None)
        if other and len(other[3][0]) <= 52 and len(current_choice[0]) <= 52:
            opposite = other[3][0]
            earlier = f'以前、{target}を{other[4]}ときは「{opposite}」と書いていましたね。'
            reason = f'「{current_choice[0]}」'
            if answered:
                return (earlier + f'今のお答えを聞いて、前に{target}を{current_action}ときにも、'
                        f'{reason}ことが選んだ理由だったのを思い出しました。')
            return (earlier + f'今回の{reason}というお話は、前に{target}を{current_action}ときと重なります。')
    if answered:
        return (f'「{current_choice[0]}」と答えてくれて、今回の理由がEmlisにも伝わりました。'
                f'前に{target}を{current_action}ときの記録にも、同じ条件が選ぶ理由として残っていましたね。')
    return (f'今回の「{current_choice[0]}」という理由は、前に{target}を{current_action}ときの記録にもありましたね。'
            '今回も、その条件が選ぶときに大事だったことがEmlisに伝わってきました。')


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
        result, records = await asyncio.gather(
            read_maps(owner, retained=True, retained_latest_only=True, metadata_only=True),
            _visible_records(owner, (*ids, rid)))
        report = _eligible_report(result, before)
        if (report and records and report['id'] == binding['report_id']
                and report['generated_at'] == binding['generated_at']
                and _records_guard(records) == binding['records_guard']):
            return binding
        return None
    current = _answered_choice(original, answers) if answers else None
    answered = current is not None
    if not answered and all(_keeps_original_choice(answer) for answer in answers):
        current = _current_choice(original)
    if current is None:
        return None
    result = await read_maps(owner, retained=True, retained_latest_only=True)
    report = _eligible_report(result, before)
    if report is None:
        return None
    projection = report['content_json']['watashiMap']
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
    if (not records or parse_iso_utc(records[rid]['created_at']) != before
            or any((records[rid].get(field) or '') != (original.get(field) or '') for field in _FIELDS)):
        return None
    generated = parse_iso_utc(report['generated_at'])
    matched = [(witnesses, line) for witnesses in candidates
               if (line := _matching_reception(current, witnesses, records, generated, answered=answered))]
    if len(matched) != 1:
        return None
    witnesses, line = matched[0]
    ids = [record for record, _ in witnesses]
    used_records = {record: records[record] for record in (*ids, rid)}
    return {'text': line, 'binding': {'report_id': report['id'], 'generated_at': report['generated_at'],
        'witness_ids': ids, 'records_guard': _records_guard(used_records)}}
