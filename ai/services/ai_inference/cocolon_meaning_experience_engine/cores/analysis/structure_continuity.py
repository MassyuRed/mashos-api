"""Private evidence used to compare two admitted readings of one map."""

from dataclasses import dataclass, replace
from itertools import combinations
import json


REVIEW_KEY = 'primary_structure_continuity_v1'
POOL_KEY = 'admitted_structure_candidates'
ADDITIONAL_SCOPES_KEY = 'additional_scoped_choice_roots'
SCOPED_CHOICE_BRANCHES_KEY = 'scoped_choice_branches'
SCOPED_CHOICE_OVERFLOW_KEY = 'scoped_choice_overflow'
SCOPED_CHOICE_ITEMS_KEY = 'scoped_choice_additional_items'


def selected_scoped_choice_branches(entries, axes, edges):
    """Keep branches with the same accepted comparison and a saved contrast."""
    axis_refs = {frozenset(axis['node_refs']) for axis in axes}
    core_refs = set().union(*axis_refs)
    contrasts = {(edge['from_ref'], edge['to_ref']) for edge in edges
                 if edge['relation_kind'] == 'CONTEXT_CONTRAST'}
    return [entry for entry in entries
            if frozenset(entry['axis_node_refs']) in axis_refs
            and entry['from_ref'] in entry['axis_node_refs']
            and entry['to_ref'] not in core_refs
            and (entry['from_ref'], entry['to_ref']) in contrasts]


def selected_scoped_choice_overflow(entries, axes, nodes, edges):
    """Keep a proven extra choice attached to its exact surviving comparison."""
    axis_refs = {tuple(axis['node_refs']) for axis in axes}
    core_refs = set().union(*axis_refs)
    completed = {node['node_ref'] for node in nodes
                 if node['perspective'] == 'SELF' and node['node_kind'] == 'CHOICE_OUTPUT'}
    contrasts = {frozenset((edge['from_ref'], edge['to_ref'])) for edge in edges
                 if edge['relation_kind'] == 'CONTEXT_CONTRAST'}
    selected, used = [], set()
    for entry in entries:
        axis, source, target = tuple(entry['axis_node_refs']), entry['from_ref'], entry['to_ref']
        if (axis in axis_refs and source in axis and source in completed and target in completed
                and target not in core_refs and target not in used
                and any(frozenset((source, other)) in contrasts for other in axis)
                and frozenset((source, target)) not in contrasts):
            selected.append(entry)
            used.add(target)
    return selected


def selected_scoped_choice_items(entries, axes, edges):
    """Save page-only witnessed choices with the comparison that survives."""
    axis_refs = {tuple(axis['node_refs']) for axis in axes}
    contrasts = {frozenset((edge['from_ref'], edge['to_ref'])) for edge in edges
                 if edge['relation_kind'] == 'CONTEXT_CONTRAST'}
    selected, records = [], set()
    for entry in entries:
        axis, source, record = tuple(entry['axis_node_refs']), entry['from_ref'], entry['record_ref']
        if (axis in axis_refs and source in axis and record not in records
                and any(frozenset((source, other)) in contrasts for other in axis)):
            selected.append(dict(entry, to_ref=f'b{len(selected) + 1}'))
            records.add(record)
            if len(selected) == 24:
                break
    return selected


@dataclass(frozen=True)
class DisprovenPriorStructures:
    record_refs: tuple[str, ...]


def _disproven_prior(previous, counterevidence):
    supporting = {ref for proof in previous for ref in proof['records']}
    contrary = {ref for records in counterevidence.values() for ref in records}
    return DisprovenPriorStructures(tuple(sorted(supporting | contrary)))


def witnessed_axes(prepared, nodes, bindings, axes, *, additional_scopes=None):
    from .semantic_admission import (
        _choice_comparison_covers, _choice_pairs, _concessive_contrast, _primary_structure_origins,
        _primary_structure_text_key, _semantic_display_sentences, _semantic_map_evidence,
    )

    material = json.loads(prepared.material_json)
    origins = _primary_structure_origins(material, nodes)
    sentences = _semantic_display_sentences(material)
    witnesses, proved_additional_scopes = [], []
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
                if [keys[left], keys[right]] == raw.get('witnessed_same_choice_pair'):
                    comparisons.append(dict(records=sorted((proof[left][0], proof[right][0])),
                        roots=sorted((roots[left], roots[right])), different_choices=False))
                    continue
                selected = origins[keys[left]], origins[keys[right]]
                witnessed = exact_pairs is not None and [keys[left], keys[right]] in exact_pairs
                # The grouped comparison already validated the complete answer
                # and, for MERGE, its matching full leaf evidence.
                pair = next(_choice_pairs(selected, sentences, allow_same_action=True,
                                          allow_completed_answer=witnessed), None)
                if exact_pairs is not None:
                    concession = witnessed and pair is None and _concessive_contrast(*selected, sentences)
                    if pair is None and not concession:
                        continue
                else:
                    if pair is None:
                        continue
                    witnessed = _choice_comparison_covers(raw['case_reading'], *pair,
                        literal_actions=any(origin[2]['field_path'] == 'memo_action' for origin in selected))
                    concession = False
                if witnessed:
                    comparisons.append(dict(records=sorted((proof[left][0], proof[right][0])),
                        roots=sorted((roots[left], roots[right])),
                        different_choices=concession or set(pair[0][2]).isdisjoint(pair[1][2])))
        witness = dict(factor=_primary_structure_text_key(raw['decision_factor']),
            roots=sorted(set(roots)), records=sorted({record for record, _ in proof}),
            contrasts=sorted(comparisons, key=lambda contrast: contrast['roots']))
        group = raw.get('witnessed_original_choice_group')
        if isinstance(group, str) and (key := _primary_structure_text_key(group)):
            witness['choice_group'] = key
        if self_report := raw.get('witnessed_grouped_self_report'):
            witness['self_report_root'] = _semantic_map_evidence(prepared, self_report)[1]['evidence_id']
        if additional_scopes is not None:
            additional_roots = [
                _semantic_map_evidence(prepared, dict(field=origins[key][2]['field'], quote=origins[key][3]))[1]['evidence_id']
                for key in raw.get('additional_scoped_choice_anchors', ())]
            additional_roots.extend(item['evidence']['evidence_id'] for item in raw.get(SCOPED_CHOICE_ITEMS_KEY, ()))
            if additional_roots:
                proved_additional_scopes.append(dict(compared_roots=witness['roots'], additional_roots=additional_roots))
        witnesses.append(witness)
    if additional_scopes is not None:
        additional_scopes.extend(proved_additional_scopes)
    return witnesses or None


def valid_axis_proof(proof):
    def valid_ids(values, maximum):
        return (type(values) is list and 0 < len(values) <= maximum
                and all(type(value) is str and value for value in values)
                and len(set(values)) == len(values))

    required = {'factor', 'roots', 'records', 'contrasts'}
    if (type(proof) is not dict or not required <= proof.keys() <= required | {'choice_group', 'self_report_root'}
            or not isinstance(proof['factor'], str) or not proof['factor']
            or ('choice_group' in proof and (not isinstance(proof['choice_group'], str) or not proof['choice_group']))
            or not valid_ids(proof['roots'], 4) or not valid_ids(proof['records'], 4)
            or ('self_report_root' in proof and (not isinstance(proof['self_report_root'], str)
                or not proof['self_report_root'] or proof['self_report_root'] in proof['roots']))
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


def _reproves(new, old, *, require_compared_expansion=True):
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
    if not require_compared_expansion or new['roots'] == old['roots']:
        return True
    accounted = {root for pair in new['contrasts'] for root in pair['roots']}
    return set(new['roots']) <= accounted


def _choice_counterevidence(prepared, previous, omitted_fields, additional_scope_roots):
    """Find old exact-choice comparisons undermined by an explicit new outcome."""
    from .semantic_admission import (
        _COMPARED_CHOICE_FORMS, _bound_role_choice, _choice_condition_key, _original_choice_condition, _choice_particle,
        _original_complete_choice,
        _primary_structure_text_key, _scoped_choice_outcome_key, _scoped_concession_to_choice,
        _semantic_display_sentences, _semantic_map_evidence,
    )

    from .structure_relations import choice_evidence_fields

    if prepared.active_source_updates or prepared.map_correction_sources_json:
        return {}, {}
    candidates = [(index, proof) for index, proof in enumerate(previous) if proof.get('choice_group')]
    if not candidates:
        return {}, {}
    material = json.loads(prepared.material_json)
    sentences = _semantic_display_sentences(material)
    choices_by_root, scopes_by_root, records_by_outcome = {}, {}, {}
    for field in choice_evidence_fields(material):
        quote = field['text']
        source = field['source_role'], field['field_path']
        is_answer = source == ('USER_DEEP_INSIGHT_ANSWER', 'memo')
        role_scope = (_bound_role_choice(field, quote, allow_reported_concession=True)
                      if source == ('ORIGINAL_INPUT', 'memo') else None)
        case = (_original_complete_choice(field, quote, sentences, allow_completed_answer=is_answer)
                if role_scope is None else None)
        concession = _scoped_concession_to_choice(field) if case is None and role_scope is None else None
        if case is None and concession is None and role_scope is None:
            continue
        record, root = _semantic_map_evidence(prepared, dict(field=field['field'], quote=quote))
        corroboration = None
        if concession is not None:
            target, condition, outcome = concession
            scoped_key = target, condition, _scoped_choice_outcome_key(outcome)
            if field['field'] in omitted_fields:
                corroboration = scoped_key
            else:
                scope_root = root['evidence_id']
                scopes_by_root[scope_root] = scoped_key
                if scope_root in additional_scope_roots:
                    corroboration = scope_root
        else:
            if role_scope is not None:
                choice, reason, target = role_scope
                qualifier = reason['qualifier'] or ''
                condition = f'{qualifier}{reason["activity"]}する範囲を自分で{reason["ability"]}'
                outcome = choice[2][0]
            else:
                target, _, outcome, _ = case
                condition = _choice_condition_key(_original_choice_condition(quote))
            choices_by_root[root['evidence_id']] = target, condition, outcome
        records_by_outcome.setdefault((target, condition, outcome), set()).add((record, corroboration))

    contradicted = {}
    for index, old in candidates:
        for contrast in old['contrasts']:
            if not contrast['different_choices'] or not all(root in choices_by_root for root in contrast['roots']):
                continue
            left, right = (choices_by_root[root] for root in contrast['roots'])
            target = left[0]
            if target != right[0]:
                continue
            for positive, negatives, verb in _COMPARED_CHOICE_FORMS:
                if _primary_structure_text_key(f'{target}{_choice_particle(verb)}{verb}') != old['choice_group']:
                    continue
                accepted, refused = (left, right) if left[2] == positive else (right, left)
                if accepted[2] != positive or refused[2] not in negatives:
                    continue
                opposites = ((target, accepted[1], negative) for negative in negatives)
                reversed_records = records_by_outcome.get((target, refused[1], positive), set()).union(
                    *(records_by_outcome.get(outcome, set()) for outcome in opposites))
                for record, corroboration in reversed_records:
                    if record not in old['records']:
                        contradicted.setdefault(index, {}).setdefault(record, set()).add(corroboration)
    return contradicted, scopes_by_root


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


def project_grouped_choice_graph(graph, axes, nodes, edges):
    """Keep only the selected comparisons and renumber their shared graph."""
    from .semantic_admission import semantic_map_canonical

    active = {ref for axis in axes for ref in axis['node_refs']}
    selected_nodes = [node for node in nodes if node['node_ref'] in active]
    refs = {node['node_ref']: f'n{index}' for index, node in enumerate(selected_nodes, 1)}
    shown_nodes = [dict(node, node_ref=refs[node['node_ref']]) for node in selected_nodes]
    selected_edges = [edge for edge in edges if {edge['from_ref'], edge['to_ref']} <= active]
    shown_edges = [dict(edge, edge_ref=f'e{index}', from_ref=refs[edge['from_ref']], to_ref=refs[edge['to_ref']])
                   for index, edge in enumerate(selected_edges, 1)]
    shown_axes = [dict(axis, node_refs=[refs[ref] for ref in axis['node_refs']]) for axis in axes]
    coverage = json.loads(graph.coverage_json)
    mapped = len({ref for node in selected_nodes for ref in node['record_refs']})
    coverage.update(mapped_count=mapped, unparsed_count=coverage['processed_count'] - mapped)
    return replace(graph, nodes_json=semantic_map_canonical(shown_nodes),
                   edges_json=semantic_map_canonical(shown_edges),
                   coverage_json=semantic_map_canonical(coverage)), shown_axes


def grouped_choice_root_paths(graph, axes):
    choice_refs = {node['node_ref'] for node in json.loads(graph.nodes_json)
                   if node['node_kind'] == 'CHOICE_OUTPUT'}
    return [[f'{ref}.u1.e1' for ref in axis['node_refs'] if ref in choice_refs] for axis in axes]


def reconcile_admitted_structure_order(artifact, previous_axes, previous_proof, *, prepared=None):
    """Return an admitted new artifact, or keep the still-valid predecessor."""
    from .semantic_admission import _check_public_primary_structures, semantic_map_canonical

    graph = artifact.graph
    overview = json.loads(graph.overview_json)
    review = json.loads(graph.meaning_review_json)
    axes = overview.get('primary_structures', [])
    current_proof = review.get(REVIEW_KEY)
    grouped = json.loads(graph.grouped_choice_candidates_json)
    pool = review.pop(POOL_KEY, []) + grouped
    if not previous_proof and not pool:
        return artifact
    history = review.get('history_synthesis', {})
    omitted_fields = {entry['field'] for entry in history.get('omitted_ranges', ())} if history.get('kind') == 'MERGE' else set()
    additional_scopes = {tuple(entry['compared_roots']): set(entry['additional_roots'])
                         for entry in review.get(ADDITIONAL_SCOPES_KEY, ())}
    additional_scope_roots = {root for roots in additional_scopes.values() for root in roots}
    counterevidence, scopes_by_root = (_choice_counterevidence(prepared, previous_proof, omitted_fields, additional_scope_roots)
                                      if prepared is not None and previous_proof else ({}, {}))
    if not current_proof or len(current_proof) != len(axes):
        if counterevidence and len(counterevidence) == len(previous_proof):
            return _disproven_prior(previous_proof, counterevidence)
        return None
    axes = axes + [candidate['axis'] for candidate in pool]
    current_proof = current_proof + [candidate['proof'] for candidate in pool]
    eligible, retired = set(range(len(current_proof))), set()
    for index, contrary_records in counterevidence.items():
        old = previous_proof[index]
        continued = False
        for fresh_index, fresh in enumerate(current_proof):
            if not _reproves(fresh, old, require_compared_expansion=False):
                continue
            compared_records = {record for contrast in fresh['contrasts'] for record in contrast['records']}
            corroborated = {scopes_by_root[root] for contrast in fresh['contrasts'] if contrast['different_choices']
                            for root in contrast['roots'] if root in scopes_by_root}
            # A compared refusal can already show the limit of the original
            # criterion. A corroborating scope may be outside the prompt or
            # verified with this comparison but beyond the four-point figure.
            corroborated.update(additional_scopes.get(tuple(fresh['roots']), ()))
            if any(record not in compared_records and not scopes <= corroborated
                   for record, scopes in contrary_records.items()):
                eligible.discard(fresh_index)
            elif _reproves(fresh, old):
                continued = True
        if not continued:
            retired.add(index)
    if retired:
        if len(retired) == len(previous_proof) and not eligible:
            return _disproven_prior(previous_proof, counterevidence)
        # The saved month keeps its axes. Current continuity discards only
        # comparisons that omit the contrary records from the actual reading.
        previous_axes = [axis for index, axis in enumerate(previous_axes) if index not in retired]
        previous_proof = [proof for index, proof in enumerate(previous_proof) if index not in retired]
    indices = sorted(eligible)
    prior_keys = previous_proof or []
    place_points = set()
    if prior_keys and any(len(axis['node_refs']) > 2 for axis in axes):
        from .activity_series import MEDIA_SERIES_EDGE, TIME_EDGE, previous_anchors

        from .activity_places import PLACE_EDGE
        links = json.loads(graph.edges_json)
        if any(edge['label'] in (TIME_EDGE, PLACE_EDGE, MEDIA_SERIES_EDGE) for edge in links):
            nodes = json.loads(graph.nodes_json)
            place_points = {e['from_ref'] for e in links if e['label'] == PLACE_EDGE}
            if place_points and not pool and len(axes) == 1 and not counterevidence:
                from .activity_place_groups import includes_earlier_places
                if includes_earlier_places(axes[0], current_proof[0], nodes, links, previous_axes, prior_keys):
                    # All earlier scenes survive in the one newly proven comparison.
                    prior_keys = []
            if prior_keys:
                prior_keys = [previous_anchors(axis, proof, current_proof, nodes)
                              for axis, proof in zip(previous_axes, prior_keys, strict=True)]
    selected = _selection([current_proof[i] for i in indices], prior_keys)
    if selected is None:
        return None
    selected = [(indices[fresh], tied) for fresh, tied in selected]
    shown = []
    for index, (fresh, tied) in enumerate(selected):
        axis = axes[fresh]
        if (tied and axis['scope'] == previous_axes[index]['scope']
                and current_proof[fresh].get('self_report_root') == previous_proof[index].get('self_report_root')):
            old = previous_axes[index]
            if (len(axis['node_refs']) == 4 and axis['node_refs'][0] in place_points
                    and any(axis[k] != old.get(k) for k in ('title', 'criterion', 'description'))):
                from .activity_place_groups import continues
                if not continues(axis, old, nodes):
                    return None
            else:
                axis = dict(old, node_refs=axis['node_refs'])
        shown.append(axis)
    if grouped:
        nodes, edges = json.loads(graph.nodes_json), json.loads(graph.edges_json)
        for candidate in grouped:
            nodes.extend(candidate['nodes'])
            edges.extend(candidate['edges'])
        graph, shown = project_grouped_choice_graph(graph, shown, nodes, edges)
        graph = replace(graph, grouped_choice_candidates_json='[]')
        overview['summary'] = ''.join(axis['criterion'] for axis in shown)
        review['original_choice_group_roots'] = grouped_choice_root_paths(graph, shown)
    try:
        _check_public_primary_structures(shown, {node['node_ref'] for node in json.loads(graph.nodes_json)})
    except ValueError:
        return None
    overview['primary_structures'] = shown
    review[REVIEW_KEY] = [current_proof[fresh] for fresh, _ in selected]
    if branches := review.pop(SCOPED_CHOICE_BRANCHES_KEY, None):
        selected_branches = selected_scoped_choice_branches(branches, shown, json.loads(graph.edges_json))
        if selected_branches:
            review[SCOPED_CHOICE_BRANCHES_KEY] = selected_branches
    if (overflow := review.pop(SCOPED_CHOICE_OVERFLOW_KEY, None)) and not grouped:
        selected_overflow = selected_scoped_choice_overflow(
            overflow, shown, json.loads(graph.nodes_json), json.loads(graph.edges_json))
        if selected_overflow:
            review[SCOPED_CHOICE_OVERFLOW_KEY] = selected_overflow
    if (items := review.pop(SCOPED_CHOICE_ITEMS_KEY, None)) and not grouped:
        selected_items = selected_scoped_choice_items(items, shown, json.loads(graph.edges_json))
        if selected_items:
            review[SCOPED_CHOICE_ITEMS_KEY] = selected_items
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
