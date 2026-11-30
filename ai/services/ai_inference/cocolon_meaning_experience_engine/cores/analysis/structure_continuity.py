"""Private evidence used to compare two admitted readings of one map."""

from dataclasses import replace
from itertools import combinations
import json


REVIEW_KEY = 'primary_structure_continuity_v1'
POOL_KEY = 'admitted_structure_candidates'


def witnessed_axes(prepared, nodes, bindings, axes):
    from .semantic_admission import (
        _choice_comparison_covers, _choice_pairs, _primary_structure_origins,
        _primary_structure_text_key, _semantic_display_sentences, _semantic_map_evidence,
    )

    material = json.loads(prepared.material_json)
    origins = _primary_structure_origins(material, nodes)
    sentences = _semantic_display_sentences(material)
    witnesses = []
    for axis in axes:
        sources = [raw for visible, raw in bindings if visible == axis]
        if len(sources) != 1 or not sources[0].get('decision_factor'):
            return None
        raw, = sources
        keys = raw['anchors']
        proof = [_semantic_map_evidence(prepared, dict(field=origins[key][2]['field'], quote=origins[key][3]))
                 for key in keys]
        if not proof or any(type(record) is not str for record, _ in proof):
            return None
        roots = [root['evidence_id'] for _, root in proof]
        comparisons = []
        if axis['scope'] == 'across_records':
            exact_pairs = raw.get('witnessed_original_choice_pairs')
            for left, right in combinations(range(len(keys)), 2):
                pair = next(_choice_pairs((origins[keys[left]], origins[keys[right]]), sentences,
                    allow_same_action=True), None)
                if not pair:
                    continue
                witnessed = [keys[left], keys[right]] in exact_pairs if exact_pairs is not None else (
                    _choice_comparison_covers(raw['case_reading'], *pair))
                if witnessed:
                    comparisons.append(dict(records=sorted((proof[left][0], proof[right][0])),
                        roots=sorted((roots[left], roots[right])), different_choices=set(pair[0][2]).isdisjoint(pair[1][2])))
        witness = dict(factor=_primary_structure_text_key(raw['decision_factor']),
            roots=sorted(set(roots)), records=sorted({record for record, _ in proof}),
            contrasts=sorted(comparisons, key=lambda contrast: contrast['roots']))
        group = raw.get('witnessed_original_choice_group')
        if isinstance(group, str) and (key := _primary_structure_text_key(group)):
            witness['choice_group'] = key
        witnesses.append(witness)
    return witnesses or None


def valid_axis_proof(proof):
    def valid_ids(values, maximum):
        return (type(values) is list and 0 < len(values) <= maximum
                and all(type(value) is str and value for value in values)
                and len(set(values)) == len(values))

    required = {'factor', 'roots', 'records', 'contrasts'}
    if (type(proof) is not dict or set(proof) not in (required, required | {'choice_group'})
            or not isinstance(proof['factor'], str) or not proof['factor']
            or ('choice_group' in proof and (not isinstance(proof['choice_group'], str) or not proof['choice_group']))
            or not valid_ids(proof['roots'], 4) or not valid_ids(proof['records'], 4)
            or type(proof['contrasts']) is not list or len(proof['contrasts']) > 6):
        return False
    return all(type(pair) is dict and set(pair) == {'records', 'roots', 'different_choices'}
               and type(pair['different_choices']) is bool
               and all(valid_ids(pair[key], 2) and len(pair[key]) == 2
                       and set(pair[key]) <= set(proof[key]) for key in ('records', 'roots'))
               for pair in proof['contrasts'])


def _disjoint_count(contrasts):
    """Independent comparisons cannot reuse the same underlying record."""
    pairs = [set(p['records']) for p in contrasts]
    for count in range(len(pairs), 0, -1):
        if any(len(set.union(*group)) == 2 * count for group in combinations(pairs, count)):
            return count
    return 0


def _strength(proof):
    contrasts = proof['contrasts']
    return (_disjoint_count([pair for pair in contrasts if pair['different_choices']]),
            _disjoint_count(contrasts))


def _independent(candidate, others):
    return all(candidate['factor'] != other['factor']
        and (not candidate.get('choice_group') or candidate['choice_group'] != other.get('choice_group'))
        and set(candidate['roots']).isdisjoint(other['roots']) for other in others)


def _reproves(new, old):
    if not set(old['roots']) <= set(new['roots']):
        return False
    if not all(pair in new['contrasts'] for pair in old['contrasts']):
        return False
    new_group, old_group = new.get('choice_group'), old.get('choice_group')
    if new_group and old_group:
        if new_group != old_group:
            return False
    elif new['factor'] != old['factor'] and not (new_group and old['contrasts']):
        # A legacy pair with the same exact evidence and contrast is a
        # witness for the newly typed choice even if its heading changed.
        return False
    if new['roots'] == old['roots']:
        return True
    accounted = {root for pair in new['contrasts'] for root in pair['roots']}
    return set(new['roots']) <= accounted


def _selection(current, previous):
    """Prior slots are retained on ties. A slot requires fresh proof to write."""
    slots, used = {}, set()
    for index, old in enumerate(previous):
        matches = sorted((i for i, new in enumerate(current) if _reproves(new, old)),
                         key=lambda i: _strength(current[i]), reverse=True)
        if (matches and matches[0] not in used
                and (len(matches) == 1 or _strength(current[matches[0]]) > _strength(current[matches[1]]))):
            found = matches[0]
            slots[index] = (found, _strength(current[found]) == _strength(old)
                            and current[found]['roots'] == old['roots']
                            and current[found]['contrasts'] == old['contrasts'])
            used.add(found)

    remaining = sorted((i for i, candidate in enumerate(current)
                        if i not in used and _independent(candidate, previous)),
                       key=lambda i: _strength(current[i]), reverse=True)
    for index, old in sorted(enumerate(previous), key=lambda item: _strength(item[1])):
        if index in slots:
            continue
        existing = [current[fresh] for fresh, _ in slots.values()]
        replacement = next((i for i in remaining if _independent(current[i], existing)), None)
        if replacement is None or _strength(current[replacement]) <= _strength(old):
            return None
        slots[index] = (replacement, False)
        remaining.remove(replacement)

    selected = [slots[index] for index in range(len(previous))]
    for index in remaining:
        candidate = current[index]
        if not _independent(candidate, [current[other] for other, _ in selected]):
            continue
        if len(selected) < 3:
            selected.append((index, False))
        else:
            weakest = min(range(3), key=lambda slot: (_strength(current[selected[slot][0]]), -slot))
            if _strength(candidate) > _strength(current[selected[weakest][0]]):
                selected[weakest] = (index, False)
    return selected


def reconcile_admitted_structure_order(artifact, previous_axes, previous_proof):
    """Return an admitted new artifact, or keep the still-valid predecessor."""
    from .semantic_admission import _check_public_primary_structures, semantic_map_canonical

    graph = artifact.graph
    overview = json.loads(graph.overview_json)
    review = json.loads(graph.meaning_review_json)
    axes = overview.get('primary_structures', [])
    current_proof = review.get(REVIEW_KEY)
    pool = review.pop(POOL_KEY, [])
    if not previous_proof and not pool:
        return artifact
    if not current_proof or len(current_proof) != len(axes):
        return None
    axes = axes + [candidate['axis'] for candidate in pool]
    current_proof = current_proof + [candidate['proof'] for candidate in pool]
    selected = _selection(current_proof, previous_proof or [])
    if selected is None:
        return None
    shown = []
    for index, (fresh, tied) in enumerate(selected):
        axis = axes[fresh]
        if tied and axis['scope'] == previous_axes[index]['scope']:
            axis = dict(previous_axes[index], node_refs=axis['node_refs'])
        shown.append(axis)
    try:
        _check_public_primary_structures(shown, {node['node_ref'] for node in json.loads(graph.nodes_json)})
    except ValueError:
        return None
    overview['primary_structures'] = shown
    review[REVIEW_KEY] = [current_proof[fresh] for fresh, _ in selected]
    if relations := review.get('structure_relations'):
        order = {fresh: new for new, (fresh, _) in enumerate(selected)}
        views, witnesses = [], []
        for view, witness in zip(relations['views'], relations['witnesses'], strict=True):
            first, second = view['first_index'], view['second_index']
            if first in order and second in order:
                views.append(dict(view, first_index=order[first], second_index=order[second]))
                witnesses.append(witness)
        if views:
            review['structure_relations'] = dict(views=views, witnesses=witnesses)
        else:
            review.pop('structure_relations')
    return replace(artifact, graph=replace(graph, overview_json=semantic_map_canonical(overview),
        meaning_review_json=semantic_map_canonical(review)))
