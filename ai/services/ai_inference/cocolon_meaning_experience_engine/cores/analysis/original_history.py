"""Recover a map from current, independently witnessed original choices.

No generated receipt, formerly displayed text or unverified leaf is a source.
An earlier commitment distinction may guide a search for the recorded reply
only on a still-admissible map and the exact same frozen record and roots.
"""
from dataclasses import asdict, replace
import json

from . import semantic_admission as admission
from .intent_compiler import (AnalysisSemanticMapGraph, _witnessed_ordinary_structure_graph,
                              _witnessed_scene_graph)
from .observed_route_realizer import realize_analysis_semantic_map
from .ordinary_structure_evidence import ordinary_structure_candidates
from .semantic_admission import _semantic_map_evidence, semantic_map_canonical, semantic_map_hash
from .structure_continuity import REVIEW_KEY, valid_axis_proof


def retained_reply_pair(parent, saved):
    """Require an append to the exact retained prefix and a single witnessed contrast.

    This only authorizes a *search*. read_original_history re-establishes
    all of the saved evidence IDs, including the specific passages, against
    the current selection before it may return a map.
    """
    if not saved or saved.get('scoped'):
        return False
    proof, old = saved.get('proof'), saved.get('members')
    if (not isinstance(proof, list) or len(proof) != 1 or not valid_axis_proof(proof[0])
            or not isinstance(old, list) or not 2 <= len(old) < parent.source_count):
        return False
    prefix = json.loads(semantic_map_canonical([asdict(m) for m in parent.frozen.members[:len(old)]]))
    if prefix != old:
        return False
    pair = {member['saved_record_ref'] for member in prefix[:2]}
    contrasts = proof[0]['contrasts']
    return (len(pair) == 2 and set(proof[0]['records']) == pair
            and len(contrasts) == 1 and contrasts[0]['different_choices'])


def _independent_proofs(rows, members, proofs, *, expected=2):
    return (bool(rows) and len(rows) == expected and isinstance(proofs, list) and len(proofs) == expected
            and all(i <= len(members) and valid_axis_proof(p) and not p['contrasts']
                    and p['records'] == [members[i - 1]['saved_record_ref']] and len(p['roots']) == 2
                    for (i, *_), p in zip(rows, proofs)))


def retained_reply_history(parent, saved):
    """Revalidate the precise earlier pair and any separately recorded third answer."""
    from .reply_anchors import reasoned_replies, three_replies
    triple = three_replies(parent)
    independent = reasoned_replies(parent)
    if not triple and not independent:
        return retained_reply_pair(parent, saved)
    if not saved or saved.get('scoped'):
        return False
    old, proofs = saved.get('members'), saved.get('proof')
    if (not isinstance(old, list) or not 2 <= len(old) < parent.source_count
            or not isinstance(proofs, list) or not 1 <= len(proofs) <= (3 if independent else 2)
            or not all(valid_axis_proof(p) for p in proofs)):
        return False
    prefix = json.loads(semantic_map_canonical([asdict(m) for m in parent.frozen.members[:len(old)]]))
    if old != prefix:
        return False
    if independent:
        # New decisions need their own model selection. Check the prefix
        # here, then require every old proof to recur in the new reading.
        previous = [row for row in independent if row[0] <= len(old)]
        return _independent_proofs(previous, old, proofs, expected=len(previous))
    first, second, third = (row[0] for row in triple[1])
    if second > len(old):
        return False
    pair = {old[i - 1]['saved_record_ref'] for i in (first, second)}
    comparisons = proofs[0]['contrasts']
    if (len(pair) != 2 or set(proofs[0]['records']) != pair or len(comparisons) != 1
            or not comparisons[0]['different_choices']):
        return False
    if third > len(old):
        return len(proofs) == 1
    # Never drop a saved explanation to make a new selection pass.
    # The exact proof objects must recur in read_original_history.
    return (len(proofs) == 2 and not proofs[1]['contrasts']
            and proofs[1]['records'] == [old[third - 1]['saved_record_ref']]
            and len(proofs[1]['roots']) == 2)


def _reply_anchor(parent, material, saved, members):
    """Rebind the one previously verified SELF/RECORDED decision, never other fields."""
    groups = saved.get('scoped')
    if not groups or len(groups) != 2 or len(groups[1]) != 1:
        return
    old = {entry['saved_record_ref']: entry for entry in saved['members']}
    proofs = saved['proof']
    candidates = admission._v3_commitment_distinction_candidates(parent, material)
    matches = []
    for number, (context, replies) in candidates.items():
        for sentence, _, _ in replies:
            action = dict(field=number, quote=sentence)
            record, evidence = _semantic_map_evidence(parent, action)
            if (members.get(record) != old.get(record) or record not in old
                    or [evidence['evidence_id']] != groups[1]):
                continue
            roots = [_semantic_map_evidence(parent, item) for item in context]
            if (not all(ref == record for ref, _ in roots)
                    or [root['evidence_id'] for _, root in roots] != groups[0]):
                continue
            if any(proof['records'] == [record] and not proof['contrasts']
                   and proof['roots'] == sorted(groups[0] + groups[1]) for proof in proofs):
                matches.append(action)
    if len(matches) == 1:
        return matches[0]


def _read_choices(parent, material, saved, graph, review, members, selection):
    axes, occupied = [], set()
    joined = dict(nodes=[])
    if saved and (action := _reply_anchor(parent, material, saved, members)):
        # The previous scoped proof is issued only for a selected, completed
        # personal reply. Recheck it against both complete fields today.
        anchor = dict(node_id='n1', perspective='SELF',
                      units=[dict(evidence=[action], source_mode='RECORDED', unknowns=[])])
        bindings = []
        visible, _ = admission._v3_read_witnessed_commitment_distinction(parent, material, [anchor], bindings)
        if visible:
            scenes = bindings[0][1]['witnessed_commitment_distinction']
            graph = _witnessed_scene_graph(graph, parent, joined, scenes, source_roots=True,
                scene_connection=('先に伝えた範囲と、分けて返事をした内容', visible['criterion']))
            axes.append(dict(visible, node_refs=['n1', 'n2']))
            review['original_scoped_commitment_roots'] = [
                [_semantic_map_evidence(parent, item)[1]['evidence_id'] for item in roots]
                for roots, _, _ in scenes]
            occupied = {field['record'] for field in material['fields'] if field['field'] == action['field']}

    # No node perspectives are inferred here. Choices that require a model
    # witness stay ineligible. Evaluate all records, including the new ones.
    entries = ordinary_structure_candidates(parent, material, [], consumed=occupied,
        **admission._ordinary_reading_options('activity_media'))
    # A standalone sequence ("saw X and then Y") is not evidence of
    # a choice across two records. Do not pad the map with such scenes.
    entries = [entry for entry in entries if entry['connection']
               and entry['visible']['scope'] == 'across_records']
    from .recorded_reply_sequence import reply_comparisons
    if review['original_history']['provider_phase'] == 'DIRECT_SINGLE_REPLY':
        entries = []
    entries.extend(reply_comparisons(material, occupied))
    additional = None
    if selection is not None:
        from .reply_anchors import reasoned_replies, verified
        phase = review['original_history']['provider_phase']
        if ((phase == 'DIRECT_REPLY_PLAN' and saved is None)
                or (phase == 'DIRECT_REPLY_UPDATE' and retained_reply_history(parent, saved))):
            additional = []
        entry = verified(parent, selection, review, additional=additional)
        if not entry:
            return graph, []
        if additional is not None and reasoned_replies(parent):
            entries = []
        entries.insert(0, entry)
        if additional:
            entries[1:1] = additional
    if saved:
        rank = {proof['factor']: i for i, proof in enumerate(saved['proof'])}
        entries.sort(key=lambda entry: rank.get(entry['factor'], len(rank)))
    graph, axes = _witnessed_ordinary_structure_graph(graph, parent, joined, axes, entries, review)
    if additional and not all(
            any(axis['description'] == item['visible']['description'] for axis in axes) for item in additional):
        return graph, []
    return graph, axes


def _rebind_entries(parent, saved, rows, *, expected=2):
    """Rebind saved requests and answers to today's unedited originals.

    The earlier model selection can witness an unchanged reply only via
    its two precise evidence IDs. Never reuse the prior display text.
    """
    from .reply_anchors import independent_entry

    if not saved or saved.get('scoped'):
        return
    old, proofs = saved.get('members'), saved.get('proof')
    if (not isinstance(old, list) or not 2 <= len(old) < parent.source_count
            or old != json.loads(semantic_map_canonical([asdict(m) for m in parent.frozen.members[:len(old)]]))
            or not _independent_proofs(rows, old, proofs, expected=expected)):
        return
    entries = []
    for row, proof in zip(rows, proofs):
        _, field, _, start, *_ = row
        original = field['text'][start:]
        for quote in dict.fromkeys((original, original.removesuffix('。'))):
            candidate = independent_entry(row, dict(field=field['field'], quote=quote))
            roots = {_semantic_map_evidence(parent, point)[1]['evidence_id']
                     for points, _, _ in candidate['scenes'] for point in points}
            if candidate['factor'] == proof['factor'] and roots == set(proof['roots']):
                entries.append(candidate)
                break
        else:
            return
    return entries


def surviving_entry(parent, saved, correction):
    rows, withdrawn, changed_at = correction
    old = (saved or {}).get('members')
    if not isinstance(old, list) or len(old) >= changed_at:
        return
    if len(rows) not in (2, 3) or withdrawn not in range(len(rows)):
        return
    if entries := _rebind_entries(parent, saved, rows, expected=len(rows)):
        kept = tuple(i for i in range(len(entries)) if i != withdrawn)
        return [entries[i] for i in kept], kept


def only_reply_withdrawn(parent, saved, correction):
    rows, withdrawn, changed_at = correction
    old = (saved or {}).get('members')
    return (withdrawn == 0 and isinstance(old, list) and len(old) < changed_at
            and bool(_rebind_entries(parent, saved, rows, expected=1)))


def both_replies_withdrawn(parent, saved, changes):
    """A prior read can precede both corrections or fall between them."""
    rows, first, (earlier, later) = changes
    members = (saved or {}).get('members')
    if not isinstance(members, list) or len(members) >= later:
        return False
    if len(members) < earlier:
        return bool(_rebind_entries(parent, saved, rows))
    # Only the reply left by the first correction may still be on the
    # latest map. Its original request and reply must match exactly.
    return bool(_rebind_entries(parent, saved, [rows[1 - first]], expected=1))


def read_original_history(parent, saved=None, *, phase='LEAF_PLAN_UNAVAILABLE', selection=None):
    """Return None if the original-only evidence cannot support a current reading."""
    if (type(parent) is not admission.AnalysisSemanticMapInput
            or parent.prompt_version != admission.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE
            or parent.active_source_updates or parent.map_correction_sources_json
            or parent.history_merge_stage is not None or parent.complete_choice_source_json
            or parent.response is not None or len(parent.frozen.members) < 2
            or parent.source_count != len(parent.frozen.members)
            or any(s.envelope.source_role != 'ORIGINAL_INPUT' for s in parent.frozen.sources)):
        return
    material = json.loads(parent.material_json)
    if (material.get('primary_structure_reading') != 'karen.v3'
            or any(field['source_role'] != 'ORIGINAL_INPUT' for field in material['fields'])):
        return
    admission._semantic_history_parent(parent)
    current = json.loads(semantic_map_canonical([asdict(m) for m in parent.frozen.members]))
    members = {entry['saved_record_ref']: entry for entry in current}
    count = len(members)
    if count != len(current) or len(material['records']) != count:
        return
    if saved is not None and (not saved.get('proof') or not all(valid_axis_proof(p) for p in saved['proof'])
                  or not saved.get('members')
                  or not all(members.get(m['saved_record_ref']) == m for m in saved['members'])):
        return

    reasons = json.loads(parent.exclusion_reasons_json)
    coverage = dict(profile='cumulative.v1', source_count=parent.source_count, processed_count=count,
        mapped_count=0, unparsed_count=count, excluded_count=sum(reasons.values()),
        exclusion_reasons=reasons, stale_supplement_count=parent.stale_supplement_count)
    review = dict(schema_version='analysis.original-choice-review.v1',
                  interpretation_status='UNASSESSED', unknowns_status='UNASSESSED',
                  original_history=dict(method='CMEE_ORIGINAL_CHOICES', provider_phase=phase,
                                        reviewed_count=count, material_sha256=semantic_map_hash(material)))
    graph = AnalysisSemanticMapGraph(parent.frozen.owner_scope, parent.frozen.source_set_ref,
        parent.source_guard, parent.request_ref, None, None, '{}', '[]', '[]',
        semantic_map_canonical(current), semantic_map_canonical(coverage))
    if phase == 'UNCHANGED_REPLIES':
        from .reply_anchors import reasoned_replies, reply_view
        rows = reasoned_replies(parent)
        if not rows or not saved or selection is not None:
            return
        entries = _rebind_entries(parent, saved, rows, expected=len(rows))
        if not entries:
            return
        # The second request may have no reason (and hence no proof).
        # Require that it too predates the append. Every new record must
        # be an unrelated event, checked against both complete requests.
        view = reply_view(parent, retained=True)
        if view is parent or not set(view.record_refs) <= {m['saved_record_ref'] for m in saved['members']}:
            return
        graph, axes = _witnessed_ordinary_structure_graph(graph, parent, dict(nodes=[]), [], entries, review)
        if review.get(REVIEW_KEY) != saved['proof']:
            return
    elif phase == 'DIRECT_REASSIGNED_REPLY':
        from .reply_anchors import reassigned_reply
        correction = reassigned_reply(parent)
        survivor = correction and surviving_entry(parent, saved, correction)
        if not survivor or selection is not None:
            return
        entries, kept = survivor
        graph, axes = _witnessed_ordinary_structure_graph(graph, parent, dict(nodes=[]), [], entries, review)
        if review.get(REVIEW_KEY) != [saved['proof'][i] for i in kept]:
            return
    else:
        graph, axes = _read_choices(parent, material, saved, graph, review, members, selection)
    proofs = review.get(REVIEW_KEY)
    if (not axes or not proofs or len(proofs) != len(axes)
            or not all(valid_axis_proof(p) for p in proofs)):
        return
    if phase != 'DIRECT_REASSIGNED_REPLY' and not any(p['contrasts'] for p in proofs):
        from .reply_anchors import reasoned_replies
        rows = reasoned_replies(parent)
        if (not rows or (phase != 'UNCHANGED_REPLIES' and (not selection or not review.get('reply_selection')))
                or not all(axis['scope'] == 'in_this_record' for axis in axes)
                or not _independent_proofs(rows, current, proofs, expected=len(rows))):
            return
    if saved and phase != 'DIRECT_REASSIGNED_REPLY' and not all(prior in proofs for prior in saved['proof']):
        return
    overview = dict(title=axes[0]['title'] if len(axes) == 1 else '記録に表れた選び方',
                    summary=''.join(axis['criterion'] for axis in axes), primary_structures=axes)
    graph = replace(graph, overview_json=semantic_map_canonical(overview),
                    meaning_review_json=semantic_map_canonical(review))
    outcome = realize_analysis_semantic_map(graph)
    return outcome.artifact, outcome.coverage
