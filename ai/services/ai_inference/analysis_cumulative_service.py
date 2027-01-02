"""All-owned-input map lifecycle and immutable monthly references.

The authenticated API resolves the owner. Only an explicit caller can supply
an asynchronous model source; HTTP and scheduled callers keep the default.
No lookback window, new realizer, or unsaved past months are introduced.
"""
from __future__ import annotations

import asyncio
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import date
from functools import partial
from hashlib import sha256
import inspect
import json
import os
import re
from typing import TYPE_CHECKING, Callable
from uuid import UUID, uuid4

import httpx
from fastapi import HTTPException

from analysis_model_source import (AnalysisDirectHistoryPromptTooLarge, AnalysisLeafPhasePromptTooLarge,
    AnalysisModelRateLimited, analysis_premium_structure_relations_enabled, analysis_primary_structure_reading_mode)
import analysis_observed_service as observed
from analysis_observed_service import _checked_projection as _checked_v2_projection, private_storage_evidence, observed_mode

PROFILE = 'cumulative.v1'
MODEL_SOURCE_TIMEOUT_SECONDS = 60.0
MAP_BRANCH_PAGE_SIZE = 8
MAP_BRANCH_MAX_ITEMS = 24
MAP_BRANCH_COMBINED_MAX_ITEMS = MAP_BRANCH_MAX_ITEMS * 2
_MAP_OVERFLOW_PATH = 'private_evidence->graph->meaning_review->scoped_choice_overflow'
_MAP_ITEMS_PATH = 'private_evidence->graph->meaning_review->scoped_choice_additional_items'
_MAP_BRANCHES_SELECT = 'branches:private_evidence->graph->meaning_review->scoped_choice_branches'
_MAP_ITEM_KEYS = {'axis_node_refs', 'from_ref', 'to_ref', 'title', 'label', 'description'}

if TYPE_CHECKING:
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import AnalysisModelQuotedParentUnitsInput


class AnalysisMapProviderBusy(HTTPException):
    """The native provider reported that this phase could not start."""


@dataclass(frozen=True, slots=True)
class AnalysisModelInputBudget:
    """Explicit CPU measurements, not an output or execution-time guarantee."""
    prompt_tokens: int
    request_body_bytes: int


@dataclass(frozen=True, slots=True)
class CumulativeModelBatchPlan:
    """Private preparation only; never a response, artifact or saved map."""
    parent: AnalysisModelQuotedParentUnitsInput
    batches: tuple[AnalysisModelQuotedParentUnitsInput, ...]
    budgets: tuple[AnalysisModelInputBudget, ...]
    record_refs: tuple[tuple[str, ...], ...]
    context_tokens: int
    reserved_new_tokens: int
    max_request_bytes: int


@dataclass
class _ModelMapFlight:
    source: object
    task: asyncio.Task
    waiters: int = 0


# Only concurrent, identical explicit calls share a task. There is no completed
# response cache; abandoned tasks are cancelled. Tasks never cross loops/owners.
_model_map_flights = {}


def _checked_projection(projection, report_id):
    if type(projection) is dict and projection.get('wire_kind') == 'watashi.map.v3':
        from analysis_semantic_map import validate_semantic_projection
        try:
            return validate_semantic_projection(projection, report_id)
        except (ValueError, KeyError, TypeError, AttributeError, AssertionError):
            raise HTTPException(503, 'analysis_saved_artifact_invalid') from None
    return _checked_v2_projection(projection, report_id)


def _projection_text(projection):
    if projection.get('wire_kind') == 'watashi.map.v3':
        from analysis_semantic_map import semantic_projection_text
        return semantic_projection_text(projection)
    from cocolon_meaning_experience_engine.cores.analysis.observed_route_realizer import ObservedSelfStructureMap
    return ObservedSelfStructureMap._text_from_visual(projection)['text']


def _saved_projection_text_matches(projection, text):
    """Accept only exact current or exact historical text for the same graph.

    Saved rows retain their original text on every read. This finite view
    compatibility is not regeneration, rewriting, or arbitrary-text admission.
    """
    if type(text) is not str:
        return False
    if text == _projection_text(projection):
        return True
    if projection.get('wire_kind') == 'watashi.map.v3':
        from cocolon_meaning_experience_engine.cores.analysis.observed_route_realizer import (
            analysis_semantic_projection_text, analysis_semantic_projection_text_legacy)
        return (text == analysis_semantic_projection_text(projection, compact_source_captions=True) or
                text == analysis_semantic_projection_text(projection, compact_source_captions=True, source_ordered_detail=True) or
                text == analysis_semantic_projection_text(projection, compact_source_captions=True, source_ordered_detail=True, original_field_sections=True) or
                ('primary_structures' not in projection['overview'] and text == analysis_semantic_projection_text_legacy(projection)) or
                text == analysis_semantic_projection_text(projection, record_scoped_unknowns=False))
    return False


def _legacy_semantic_projection(projection, saved_text=None):
    """Keep installed v2 clients readable while a diagram-capable build ships.

    Meaning relations are not mislabeled as repeated occurrence or causation.
    The new client receives the actual v3 graph; old clients receive the same
    interpretations as clearly identified text, with the same evidence IDs.
    """
    from cocolon_meaning_experience_engine.cores.analysis.observed_route_realizer import (
        analysis_semantic_projection_text, _unknown_line)
    scoped = (isinstance(saved_text, str) and '当時の未確認（' in saved_text and
              saved_text == analysis_semantic_projection_text(projection, record_scoped_unknowns=True))
    def label(node):
        return '\n'.join(['読み取り：' + node['title'], node['summary'], node['explanation'],
            *node['context'], *[_unknown_line(x, 'この記録では決められないこと：', record_scoped_unknowns=scoped)
                               for x in node['unknowns']]])
    return dict(schema_version='cocolon.cmee.analysis_watashi_map_safe_projection.v1alpha1',
        wire_kind='watashi.map.v2', projection_of=projection['projection_of'],
        artifact_version=1, period_label=projection['period_label'],
        period_comparison=dict(state='NO_PREVIOUS', reason_codes=[], safe_change_kinds=[]),
        nodes=[dict(node_ref=n['node_ref'], node_kind='ATTENTION_OR_THOUGHT',
            visible_label=label(n),
            evidence_badge_count=n['evidence_badge_count']) for n in projection['nodes']],
        edges=[], annotation_badges=[], unknown_gaps=[], conflict_badges=[],
        accessibility_linear_order=projection['accessibility_linear_order'])


def map_response_for_renderer(payload, renderer, structure_relations=None, continuation_status=None):
    """Compatibility only; no generation, storage rewrite, or evidence change."""
    if payload.get('map_continuation_unconfirmed') and continuation_status != 'v1':
        # These clients would otherwise export the base map without its saved branches.
        raise HTTPException(503, 'analysis_saved_branches_unavailable', headers={'Cache-Control': 'private, no-store'})
    scoped = payload.get('_map_plan_projected', False)
    if scoped:
        payload = deepcopy(payload)
        del payload['_map_plan_projected']
        payload['map_plan_scoped'] = True
        item = payload.get('item')
        graph = item['content_json'].get('watashiMap') if item else payload.get('meta')
        visible = item if item else payload
        relations = visible.pop('_map_structure_relations', None)
        research_mode = analysis_primary_structure_reading_mode() == 'karen.v3'
        premium_rollout = analysis_premium_structure_relations_enabled()
        structured_relations = renderer == 'semantic.v3' and structure_relations == 'v1'
        legacy_summary = premium_rollout and renderer in ('semantic.v1', 'semantic.v2')
        if (graph and relations and payload.get('map_subscription_tier') == 'premium'
                and (premium_rollout or research_mode) and (structured_relations or legacy_summary)):
            from cocolon_meaning_experience_engine.cores.analysis.structure_relations import structure_relation_text
            visible['content_text'] += '\n\n' + structure_relation_text(graph['overview']['primary_structures'], relations)
            if structured_relations:
                graph['overview'].update(summary=visible['content_text'], structure_relations=relations)
        if graph and graph['nodes'] and not research_mode:
            if renderer in ('semantic.v1', 'semantic.v2'):
                graph['overview'] = dict(title=graph['overview']['title'], summary=visible['content_text'])
            elif renderer != 'semantic.v3':
                legacy = _legacy_semantic_projection(graph)
                if item:
                    item['content_json']['watashiMap'] = legacy
                else:
                    payload['meta'] = legacy
            return payload
    if renderer == 'semantic.v3' or (renderer == 'semantic.v2' and not scoped):
        return payload
    if scoped:
        # Clients that cannot display the scoped graph still receive the same
        # authorized conclusions and case readings, including graphless views.
        if 'meta' in payload:
            payload['meta'] = None
        if 'item' in payload:
            payload['item']['content_json'].pop('watashiMap', None)
        return payload
    if renderer == 'semantic.v1':
        # Installed v3 readers require exactly the original overview keys.
        item = payload.get('item') or {}
        views = (payload.get('meta'), (item.get('content_json') or {}).get('watashiMap'))
        if not any(type(graph) is dict and 'primary_structures' in (graph.get('overview') or {}) for graph in views):
            return payload
        payload = deepcopy(payload)
        item = payload.get('item') or {}
        for graph in (payload.get('meta'), (item.get('content_json') or {}).get('watashiMap')):
            if type(graph) is dict and graph.get('wire_kind') == 'watashi.map.v3':
                graph['overview'].pop('primary_structures', None)
        return payload
    meta = payload.get('meta')
    if type(meta) is dict and meta.get('wire_kind') == 'watashi.map.v3':
        payload = deepcopy(payload)
        payload['meta'] = _legacy_semantic_projection(meta, payload.get('content_text'))
        payload['content_text'] = _projection_text(payload['meta'])
    item = payload.get('item')
    if type(item) is dict and item.get('content_json', {}).get('watashiMap', {}).get('wire_kind') == 'watashi.map.v3':
        payload = deepcopy(payload)
        row = payload['item']
        row['content_json']['watashiMap'] = _legacy_semantic_projection(row['content_json']['watashiMap'], row.get('content_text'))
        row['content_text'] = _projection_text(row['content_json']['watashiMap'])
    return payload


async def _rpc(name, payload):
    return await observed._rpc(name, payload)


def _owner(value):
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(404, 'analysis_report_unavailable') from None


def _month(value):
    if value is None:
        return None
    try:
        month = date.fromisoformat(str(value) + '-01' if len(str(value)) == 7 else str(value))
        if month.day != 1:
            raise ValueError
        return month.isoformat()
    except (ValueError, TypeError):
        raise HTTPException(400, 'analysis_month_invalid') from None


_FREE_FIGURE_RELATIONS = ('CRITERION_EXPRESSION', 'CONTEXT_CONTRAST')
_RAW_MAP_DETAIL = re.compile(r'(?m)^[ \t]*(?:(?:考えたこと・感じたこと|出来事・行動)[ \t]*$|'
    r'(?:(?:[0-9]{4}年)?[0-9]{1,2}月[0-9]{1,2}日|[0-9]{4}-[0-9]{2}-[0-9]{2})'
    r'(?: [0-9]{2}:[0-9]{2})?(?:の)?(?:記録|入力)[：:]|記録[0-9]+（[^）]+）[：:])')
_NO_SUPPORTED_STRUCTURE = '現時点の記録からは、選び方を支える条件をまだ確かめられていません。'
NO_ACCEPTED_MAP_STRUCTURE = 'analysis_primary_structure_unavailable'
MAP_HISTORY_CAPACITY_EXCEEDED = 'analysis_semantic_history_capacity_exceeded'
INSUFFICIENT_MAP_INPUT = 'analysis_insufficient_input'
PREVIOUS_MAP_RETAINED = 'analysis_previous_map_retained'


class AnalysisMapHistoryCapacityExceeded(HTTPException):
    """The checked history cannot fit the bounded leaf or merge input."""

    def __init__(self):
        super().__init__(422, 'analysis_saved_source_unavailable')


def _legacy_copied_self_report(axis):
    """Recognize the saved source quotation that the former writer called a structure."""
    criterion = axis.get('criterion', '')
    return (axis['scope'] == 'self_report' and criterion.startswith('「')
            and criterion.endswith('」と記しています。')
            and re.fullmatch(r'[0-9]{1,2}月[0-9]{1,2}日に残した自己理解です。',
                             axis['description'][len(criterion):]) is not None)


def _plan_structures(projection):
    if projection.get('wire_kind') != 'watashi.map.v3':
        return None
    axes = projection['overview'].get('primary_structures')
    if axes is None or (axes and all('criterion' not in axis for axis in axes)):
        return None
    return [axis for axis in axes if 'criterion' in axis and not _legacy_copied_self_report(axis)]


def _free_figure(axes, edges):
    """The highest-ranked structure with a verified relation gets the one small figure."""
    for index, axis in enumerate(axes):
        refs = set(axis['node_refs'])
        relationships = [(edge['from_ref'], edge['to_ref']) for edge in edges
                         if edge['from_ref'] in refs and edge['to_ref'] in refs
                         and edge['relation_kind'] in _FREE_FIGURE_RELATIONS]
        if relationships:
            connected = set(relationships[0])
            for left, right in relationships[1:]:
                if left in connected or right in connected:
                    connected.update((left, right))
                    if len(connected) == 3:
                        break
            return index, connected
    return None, set()


def _map_figure_node(node, *, is_free):
    if is_free:
        return dict(node, summary=node['title'], explanation=node['title'], context=[], unknowns=[])
    summary = node['title'] if _RAW_MAP_DETAIL.search(node['summary']) else node['summary']
    explanation = summary if _RAW_MAP_DETAIL.search(node['explanation']) else node['explanation']
    return dict(node, summary=summary, explanation=explanation,
                context=[item for item in node['context'] if not _RAW_MAP_DETAIL.search(item)],
                unknowns=[item for item in node['unknowns'] if not _RAW_MAP_DETAIL.search(item)])


def _saved_branch_scope(projection, axes):
    """Find the selected structure for each unambiguous, connected core item."""
    axis_roots = [tuple(axis['node_refs']) for axis in axes]
    counts = Counter(ref for roots in axis_roots for ref in roots)
    all_roots = {ref for axis in projection['overview']['primary_structures'] for ref in axis['node_refs']}
    owner_by_anchor = {}
    for roots in axis_roots:
        for edge in projection['edges']:
            if edge['from_ref'] in roots and edge['to_ref'] in roots:
                for ref in (edge['from_ref'], edge['to_ref']):
                    if counts[ref] == 1:
                        owner_by_anchor[ref] = roots
    return owner_by_anchor, all_roots


def _saved_branch_candidates(projection, owner_by_anchor, all_roots):
    self_refs = {node['node_ref'] for node in projection['nodes'] if node['perspective'] == 'SELF'}
    return {(edge['from_ref'], edge['to_ref']): (owner_by_anchor[edge['from_ref']], edge['edge_ref'])
            for edge in projection['edges']
            if edge['relation_kind'] == 'CONTEXT_CONTRAST'
            and edge['from_ref'] in owner_by_anchor and edge['to_ref'] not in all_roots
            and {edge['from_ref'], edge['to_ref']} <= self_refs}


async def _saved_branch_review(owner, row, projection, fields):
    from supabase_client import sb_get

    reply = await sb_get('/rest/v1/analysis_observed_artifacts', params={
        'select': ','.join(('id,user_id,source_profile,projection_of:private_evidence->>projection_of', *fields)),
        'id': 'eq.' + _owner(row['id']), 'user_id': 'eq.' + owner, 'source_profile': 'eq.' + PROFILE,
        'limit': '1',
    }, timeout=2.0, read_retry_count=0)
    if reply.status_code != 200:
        raise HTTPException(503, 'analysis_saved_branches_unavailable')
    rows = reply.json()
    if type(rows) is not list or len(rows) != 1 or type(rows[0]) is not dict:
        return None
    saved, = rows
    if (saved.get('id') != row['id'] or saved.get('user_id') != owner
            or saved.get('source_profile') != PROFILE or saved.get('projection_of') != projection['projection_of']):
        return None
    return saved


def _approved_saved_branch_edges(branches, candidates, edge_count):
    if type(branches) is not list or len(branches) > edge_count:
        return ()
    approved = {}
    for branch in branches:
        if (type(branch) is not dict or set(branch) != {'axis_node_refs', 'from_ref', 'to_ref'}
                or type(branch['from_ref']) is not str or type(branch['to_ref']) is not str):
            continue
        candidate = candidates.get((branch['from_ref'], branch['to_ref']))
        refs = branch['axis_node_refs']
        if (candidate and type(refs) is list and len(refs) == len(candidate[0])
                and all(type(ref) is str for ref in refs) and set(refs) == set(candidate[0])):
            approved[candidate[1]] = branch['to_ref']
    incoming = Counter(approved.values())
    return tuple(edge for edge, destination in approved.items() if incoming[destination] == 1)


def _overflow_at_limit(projection):
    return len(projection['edges']) == 48


def _valid_overflow_item(item, owner_by_anchor, blocked, nodes, contrasts, *, page_only=False):
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import _semantic_map_text

    keys = _MAP_ITEM_KEYS | {'record_ref', 'evidence'} if page_only else _MAP_ITEM_KEYS
    if type(item) is not dict or set(item) != keys:
        return False
    origin, target = item['from_ref'], item['to_ref']
    if (type(origin) is not str or type(target) is not str
            or not re.fullmatch(r'b[1-9][0-9]*' if page_only else r'n[1-9][0-9]*', target)
            or target in blocked or not owner_by_anchor.get(origin)):
        return False
    source = nodes[origin]
    destination = nodes.get(target)
    if source['perspective'] != 'SELF' or source['node_kind'] != 'CHOICE_OUTPUT':
        return False
    refs = item['axis_node_refs']
    common = (type(refs) is list and tuple(refs) == owner_by_anchor[origin]
        and any(frozenset((origin, other)) in contrasts for other in refs)
        and frozenset((origin, target)) not in contrasts
        and all(_semantic_map_text(item[key], limit) and not _RAW_MAP_DETAIL.search(item[key])
                for key, limit in (('title', 80), ('label', 80), ('description', 360))))
    if not common:
        return False
    if page_only:
        evidence = item['evidence']
        return (destination is None and type(item['record_ref']) is str and bool(item['record_ref'])
            and item['title'] in item['description'] and type(evidence) is dict
            and isinstance(evidence.get('evidence_id'), str)
            and evidence['evidence_id'].startswith('analysis-evidence:')
            and evidence.get('field_path') in ('memo', 'memo_action')
            and evidence.get('literal_sha256') == sha256(item['description'].encode('utf-8')).hexdigest())
    return (destination is not None and destination['perspective'] == 'SELF'
        and destination['node_kind'] == 'CHOICE_OUTPUT' and destination['title'] == item['title'])


def _saved_overflow_scope(projection, owner_by_anchor, all_roots, branch_edges):
    blocked = all_roots | {edge['to_ref'] for edge in projection['edges'] if edge['edge_ref'] in branch_edges}
    nodes = {node['node_ref']: node for node in projection['nodes']}
    contrasts = {frozenset((edge['from_ref'], edge['to_ref'])) for edge in projection['edges']
                 if edge['relation_kind'] == 'CONTEXT_CONTRAST'}
    return owner_by_anchor, blocked, nodes, contrasts


async def _saved_branch_display(owner, row, projection, *, include_overflow):
    axes = _plan_structures(projection)
    if not axes:
        return (), False
    roots, all_roots = _saved_branch_scope(projection, axes)
    candidates = _saved_branch_candidates(projection, roots, all_roots)
    check_overflow = include_overflow and _overflow_at_limit(projection) and bool(roots)
    check_items = include_overflow == 'items.v1' and len(projection['nodes']) == 12 and bool(roots)
    if not candidates and not check_overflow and not check_items:
        return (), False
    fields = [f'first_overflow:{_MAP_OVERFLOW_PATH}->0'] if check_overflow else []
    if check_items:
        fields.append(f'first_item:{_MAP_ITEMS_PATH}->0')
    if candidates:
        fields.append(_MAP_BRANCHES_SELECT)
    # None means the paid base report can be shown while export completeness is unconfirmed.
    unavailable = None if include_overflow else False
    try:
        saved = await _saved_branch_review(owner, row, projection, fields)
    except (HTTPException, httpx.RequestError, ValueError, RuntimeError):
        return (), unavailable
    if saved is None or (candidates and 'branches' not in saved):
        return (), unavailable
    branch_edges = _approved_saved_branch_edges(saved.get('branches'), candidates, len(projection['edges']))
    scope = _saved_overflow_scope(projection, roots, all_roots, branch_edges)
    has_overflow = False
    for key, checked in (('first_overflow', check_overflow), ('first_item', check_items)):
        if not checked:
            continue
        if key not in saved:
            return branch_edges, None
        item = saved[key]
        if item is not None:
            if not _valid_overflow_item(item, *scope, page_only=key == 'first_item'):
                return branch_edges, None
            has_overflow = True
    return branch_edges, has_overflow


def map_projection_for_plan(projection, tier, *, branch_edges=()):
    """Build a view from validated saved analysis while retaining saved node IDs."""
    axes = _plan_structures(projection)
    if axes is None:
        return None
    is_free = tier not in ('plus', 'premium')
    chosen, figure = _free_figure(axes, projection['edges']) if is_free else (None, set())
    from cocolon_meaning_experience_engine.cores.analysis.short_answers import verified_resumption
    sections, explanations = [], {}
    for index, axis in enumerate(axes):
        refs = set(axis['node_refs'])
        if is_free:
            refs = refs & figure if index == chosen else set()
        connected = set()
        if not is_free and axis['scope'] == 'in_this_record' and len(refs) == 1:
            from cocolon_meaning_experience_engine.cores.analysis.daily_alternatives import (
                SAME_GROUND_EDGE, verified_separate_scene,
            )
            from cocolon_meaning_experience_engine.cores.analysis.contact_reasons import verified_contact
            from cocolon_meaning_experience_engine.cores.analysis.travel_changes import verified_change
            from cocolon_meaning_experience_engine.cores.analysis.activity_places import verified_place
            from cocolon_meaning_experience_engine.cores.analysis.acceptance_reasons import verified_acceptance
            from cocolon_meaning_experience_engine.cores.analysis.answered_replies import verified_reply
            if any(n['node_ref'] in refs and (verified_acceptance(axis, n) or verified_reply(axis, n)
                    or verified_place(axis, n) or verified_change(axis, n) or verified_contact(axis, n))
                   for n in projection['nodes']):
                connected.update(refs)
            # Keep an independently recorded exception beside the comparison.
            # Do not invent a third link or treat this as a decisive condition.
            if (any(e['label'] == SAME_GROUND_EDGE for e in projection['edges'])
                    and any(n['node_ref'] in refs and verified_separate_scene(axis, n) for n in projection['nodes'])):
                connected.update(refs)
        if (not is_free and axis['scope'] == 'self_report' and len(refs) == 1
                and any(n['node_ref'] in refs and n['node_kind'] == 'SELF_POSITION'
                        and (axis['description'] == n['title'] + 'です。' or verified_resumption(axis, n))
                        for n in projection['nodes'])):
            # A stated personal limit is meaningful on its own. No edge to
            # a decision is implied merely because the same task is named.
            connected.update(refs)
        case = axis['description'][len(axis['criterion']):]
        for edge in projection['edges']:
            endpoints = {edge['from_ref'], edge['to_ref']}
            if len(endpoints) != 2 or not endpoints <= refs:
                continue
            if is_free and edge['relation_kind'] not in _FREE_FIGURE_RELATIONS:
                continue
            connected.update(endpoints)
            explanation = edge['explanation']
            if is_free:
                explanation = edge['label']
            elif _RAW_MAP_DETAIL.search(explanation):
                explanation = case
            explanations.setdefault(edge['edge_ref'], explanation)
        sections.append(dict(scope=axis['scope'], title=axis['title'],
                             node_refs=[ref for ref in axis['node_refs'] if ref in connected],
                             description=axis['criterion'] if is_free else axis['description']))
    visible_refs = {ref for section in sections for ref in section['node_refs']}
    if branch_edges and not is_free:
        for edge in projection['edges']:
            if edge['edge_ref'] in branch_edges:
                visible_refs.add(edge['to_ref'])
                explanation = edge['explanation']
                explanations[edge['edge_ref']] = edge['label'] if _RAW_MAP_DETAIL.search(explanation) else explanation
    nodes = [_map_figure_node(node, is_free=is_free)
             for node in projection['nodes'] if node['node_ref'] in visible_refs]
    edges = [dict(edge, explanation=explanations[edge['edge_ref']]) for edge in projection['edges']
             if edge['edge_ref'] in explanations]
    if tier in ('plus', 'premium'):
        from cocolon_meaning_experience_engine.cores.analysis.choice_flow import add_choice_flows
        add_choice_flows(axes, sections, nodes, edges, tier=tier)
    body = '\n\n'.join(section['title'] + '\n' + section['description'] for section in sections) or _NO_SUPPORTED_STRUCTURE
    heading = projection['overview']['title']
    if (not is_free and len(axes) == len(sections) == 1 and heading == axes[0]['title']
            and sections[0]['title'] != heading):
        # Carry an edited single heading through to the diagram. A custom
        # heading for the map as a whole is independent of its sections.
        heading = sections[0]['title']
    overview = dict(title=heading, summary=body, primary_structures=sections)
    view = dict(projection, overview=overview, nodes=nodes, edges=edges,
                accessibility_linear_order=[node['node_ref'] for node in nodes])
    return view, body


def map_report_for_plan(row, tier):
    branch_edges = row.get('_map_saved_branch_edges', ())
    row = {key: value for key, value in row.items() if key not in {
        '_map_saved_branch_edges', '_map_saved_has_overflow', '_map_saved_continuation_unconfirmed'}}
    content = row['content_json']
    if 'structure_relations' in content:
        content = dict(content)
        relations = content.pop('structure_relations')
        row = dict(row, content_json=content)
    else:
        relations = None
    projected = map_projection_for_plan(content['watashiMap'], tier, branch_edges=branch_edges)
    if projected is None:
        return row, False
    graph, text = projected
    row = dict(row, content_text=text, content_json=dict(content, watashiMap=graph))
    if (tier == 'premium' and relations and (analysis_primary_structure_reading_mode() == 'karen.v3'
                                          or analysis_premium_structure_relations_enabled())):
        from cocolon_meaning_experience_engine.cores.analysis.structure_relations import (
            present_witnessed_reply_flows, safe_structure_relations)
        source_axes = content['watashiMap']['overview']['primary_structures']
        current_indexes = {index: new_index for new_index, index in enumerate(
            index for index, axis in enumerate(source_axes) if 'criterion' in axis and not _legacy_copied_self_report(axis))}
        safe = [dict(relation, first_index=current_indexes[relation['first_index']],
                     second_index=current_indexes[relation['second_index']])
                for relation in safe_structure_relations(relations, len(source_axes))
                if relation['first_index'] in current_indexes and relation['second_index'] in current_indexes]
        if safe:
            present_witnessed_reply_flows(graph, safe)
            row['_map_structure_relations'] = safe
    return row, True


async def read_maps(user_id, *, report_id=None, history=False, limit=60, offset=0, month=None,
                    metadata_only=False, retained=False, retained_latest_only=False, include_branches=False,
                    include_overflow=False):
    owner = _owner(user_id)
    if retained:
        result = await _rpc('analysis_cumulative_retained_read', dict(p_user_id=owner,
            p_metadata_only=metadata_only, p_latest_only=retained_latest_only))
    else:
        result = await _rpc('analysis_cumulative_read', dict(p_user_id=owner,
            p_id=_owner(report_id) if report_id is not None else None,
            p_history=history, p_limit=limit, p_offset=offset, p_month=_month(month), p_metadata_only=metadata_only))
    try:
        keys = {'items', 'subscription_tier', 'matched', 'history_limit'}
        if 'withheld' in result:
            keys.add('withheld')
        if 'prior_disproven' in result:
            if not retained or result['prior_disproven'] is not True or len(result['items']) != 1:
                raise ValueError
            keys.add('prior_disproven')
        if (set(result) != keys or ('withheld' in result and (result['withheld'] is not True or result['items']))
                or result['subscription_tier'] not in {'free', 'plus', 'premium'}
                or type(result['items']) is not list or type(result['matched']) is not bool
                or result['history_limit'] not in {'free': (None, 2), 'plus': (None, 12),
                                                   'premium': (None,)}[result['subscription_tier']]):
            raise ValueError
        visible = []
        for row in result['items']:
            if metadata_only:
                if (row['source_profile'] != PROFILE or row['report_mode'] != 'standard'
                        or 'content_json' in row or 'content_text' in row):
                    raise ValueError
                _owner(row['id'])
                visible.append(row)
                continue
            keys = {'report_mode', 'watashiMap', 'map_context'}
            if result['subscription_tier'] == 'premium' and 'structure_relations' in row['content_json']:
                keys.add('structure_relations')
            if (row['source_profile'] != PROFILE or row['report_mode'] != 'standard'
                    or set(row['content_json']) != keys
                    or row['content_json']['report_mode'] != 'standard'):
                raise ValueError
            projection = _checked_projection(row['content_json']['watashiMap'], row['id'])
            if not _saved_projection_text_matches(projection, row['content_text']):
                raise ValueError
            _checked_coverage(row['content_json']['map_context'])
            if projection.get('overview', {}).get('primary_structures') and _plan_structures(projection) == []:
                continue
            if include_branches and watashi_map_plan_allowed(result['subscription_tier']):
                branches, has_overflow = await _saved_branch_display(
                    owner, row, projection, include_overflow=include_overflow)
                if branches:
                    row = dict(row, _map_saved_branch_edges=branches)
                if has_overflow is None:
                    row = dict(row, _map_saved_continuation_unconfirmed=True)
                elif has_overflow:
                    row = dict(row, _map_saved_has_overflow=True)
            visible.append(row)
        if include_branches or len(visible) < len(result['items']):
            if not visible and result['items'] and report_id is None:
                return dict(result, items=visible, withheld=True)
            result = dict(result, items=visible)
        return result
    except (ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(503, 'analysis_saved_artifact_invalid') from None


async def read_watashi_map_report(user_id, report_id, *, month=None, include_branches=False, include_overflow=False):
    """Use the same current/retained paid artifact selection for all detail views."""
    branch_view = dict(include_branches=include_branches, include_overflow=include_overflow)
    result = await read_maps(user_id, report_id=report_id, month=month, limit=1, **branch_view)
    tier = result['subscription_tier']
    require_watashi_map_plan(tier)
    items = result['items']
    if tier == 'plus' and month is None and result['matched'] and not items:
        retained = await read_maps(user_id, retained=True, retained_latest_only=True, **branch_view)
        require_watashi_map_plan(retained['subscription_tier'])
        if retained['subscription_tier'] == tier and not retained.get('prior_disproven'):
            items = [row for row in retained['items'] if row['id'] == str(UUID(report_id))]
    return (items[0] if items else None), tier, result['matched']


async def map_overflow_branches(user_id, report_id, *, month=None, offset=0, include_items=False):
    owner, report_id = _owner(user_id), _owner(report_id)
    if not observed.observed_enabled():
        require_watashi_map_plan(await legacy_watashi_map_tier(owner))
        raise HTTPException(404, 'analysis_report_unavailable')
    row, _, _ = await read_watashi_map_report(owner, report_id, month=month)
    if row is None or row['id'] != report_id:
        raise HTTPException(404, 'analysis_report_unavailable')
    projection = row['content_json']['watashiMap']
    page = dict(status='ok', report_id=report_id, projection_of=projection['projection_of'],
                items=[], offset=offset, next_offset=None)
    axes = _plan_structures(projection)
    check_overflow = _overflow_at_limit(projection)
    check_items = include_items and len(projection['nodes']) == 12
    limit = MAP_BRANCH_COMBINED_MAX_ITEMS if check_items and check_overflow else MAP_BRANCH_MAX_ITEMS
    if not axes or not (check_overflow or check_items) or offset >= limit:
        return page
    roots, all_roots = _saved_branch_scope(projection, axes)
    if not roots:
        return page
    candidates = _saved_branch_candidates(projection, roots, all_roots)
    indexes = range(offset, offset + MAP_BRANCH_PAGE_SIZE + 1)
    keys = [f'overflow{index}' for index in indexes]
    fields = ([f'page_items:{_MAP_ITEMS_PATH}'] + ([f'page_choices:{_MAP_OVERFLOW_PATH}'] if check_overflow else [])
        if check_items else [f'{key}:{_MAP_OVERFLOW_PATH}->{index}' for key, index in zip(keys, indexes)])
    if candidates:
        fields.append(_MAP_BRANCHES_SELECT)
    try:
        saved = await _saved_branch_review(owner, row, projection, fields)
    except (httpx.RequestError, ValueError, RuntimeError):
        raise HTTPException(503, 'analysis_saved_branches_unavailable') from None
    if saved is None:
        raise HTTPException(404, 'analysis_report_unavailable')
    if any(field.split(':', 1)[0] not in saved for field in fields):
        raise HTTPException(503, 'analysis_saved_artifact_invalid')
    branch_edges = _approved_saved_branch_edges(saved.get('branches'), candidates, len(projection['edges']))
    scope = _saved_overflow_scope(projection, roots, all_roots, branch_edges)
    if check_items:
        choices, additional = (saved['page_choices'] if check_overflow else None), saved['page_items']
        choices = [] if choices is None else choices
        additional = [] if additional is None else additional
        for collection, page_only in ((choices, False), (additional, True)):
            if (type(collection) is not list or len(collection) > MAP_BRANCH_MAX_ITEMS
                    or not all(_valid_overflow_item(item, *scope, page_only=page_only) for item in collection)
                    or len({item['to_ref'] for item in collection}) != len(collection)):
                raise HTTPException(503, 'analysis_saved_artifact_invalid')
        items = (choices + additional)[offset:offset + MAP_BRANCH_PAGE_SIZE + 1]
        page['items'] = [{key: item[key] for key in _MAP_ITEM_KEYS} for item in items[:MAP_BRANCH_PAGE_SIZE]]
        if len(items) > MAP_BRANCH_PAGE_SIZE:
            page['next_offset'] = offset + MAP_BRANCH_PAGE_SIZE
        return page
    values = [saved[key] for key in keys]
    items = [value for value in values if value is not None]
    if (values[:len(items)] != items or offset + len(items) > MAP_BRANCH_MAX_ITEMS
            or not all(_valid_overflow_item(item, *scope) for item in items)
            or len({item['to_ref'] for item in items}) != len(items)):
        raise HTTPException(503, 'analysis_saved_artifact_invalid')
    page['items'] = items[:MAP_BRANCH_PAGE_SIZE]
    if len(items) > MAP_BRANCH_PAGE_SIZE:
        page['next_offset'] = offset + MAP_BRANCH_PAGE_SIZE
    return page


async def _retained_map(user_id, tier, *, retained_read, confirmed_no_structure, include_branches=False,
                        include_overflow=False):
    # Older Premium clients can open an IF from any map they receive as "latest".
    if tier == 'premium' and not retained_read:
        return None
    try:
        previous = await read_maps(user_id, retained=True, retained_latest_only=not retained_read,
                                  include_branches=include_branches, include_overflow=include_overflow)
    except HTTPException as exc:
        # For Plus, an unavailable retained read cannot establish an empty map.
        # Preserve a structural result already established by the current read.
        if not 500 <= exc.status_code < 600 or (tier == 'plus' and not confirmed_no_structure):
            raise
        return None
    if previous['items'] and (retained_read or previous['subscription_tier'] != 'premium'):
        return previous
    return None


async def _previous_plus_axes(owner, row):
    from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import REVIEW_KEY, valid_axis_proof
    from supabase_client import sb_get

    axes = _plan_structures(row['content_json']['watashiMap'])
    if not axes:
        return None, None
    try:
        reply = await sb_get('/rest/v1/analysis_observed_artifacts', params={
            'select': f'proof:private_evidence->graph->meaning_review->{REVIEW_KEY}',
            'id': 'eq.' + _owner(row['id']), 'user_id': 'eq.' + owner, 'source_profile': 'eq.' + PROFILE,
            'limit': '1',
        }, timeout=3.0)
    except httpx.RequestError:
        raise HTTPException(503, 'analysis_saved_source_unavailable') from None
    if reply.status_code != 200:
        raise HTTPException(503, 'analysis_saved_source_unavailable')
    try:
        rows = reply.json()
        if rows == []:
            raise HTTPException(409, 'analysis_source_changed')
        saved, = rows
        proof = saved['proof']
        if proof is not None and (type(proof) is not list or len(proof) != len(axes)
                or not all(valid_axis_proof(witness) for witness in proof)):
            raise ValueError
        return axes, proof
    except (ValueError, TypeError, KeyError):
        raise HTTPException(503, 'analysis_saved_artifact_invalid') from None


def _unaccepted_plus_refresh(previous, *, monthly, coverage, tier):
    return _response(None if monthly else previous, monthly=monthly, coverage=coverage, tier=tier,
                     analysis_unavailable=True)


def _checked_coverage(coverage):
    keys = {'profile', 'source_count', 'processed_count', 'mapped_count',
            'unparsed_count', 'excluded_count', 'exclusion_reasons', 'stale_supplement_count'}
    if type(coverage) is not dict or set(coverage) != keys or coverage['profile'] != PROFILE:
        raise ValueError('analysis_coverage_invalid')
    if any(type(coverage[k]) is not int or coverage[k] < 0 for k in keys - {'profile', 'exclusion_reasons'}):
        raise ValueError('analysis_coverage_invalid')
    if (coverage['source_count'] != coverage['processed_count'] + coverage['excluded_count']
            or coverage['mapped_count'] > coverage['processed_count']
            or coverage['unparsed_count'] > coverage['processed_count']
            or type(coverage['exclusion_reasons']) is not dict
            or any(type(k) is not str or not re.fullmatch(r'analysis_[a-z_]+', k)
                   or type(v) is not int or v < 1 for k, v in coverage['exclusion_reasons'].items())
            or sum(coverage['exclusion_reasons'].values()) != coverage['excluded_count']):
        raise ValueError('analysis_coverage_invalid')
    return coverage


def _cumulative_model_request(owner, snapshot, *, include_received_answer=False):
    """Resolve the existing saved-source owner before any model profile."""
    from astor_material_snapshots import _analysis_saved_member
    from cocolon_meaning_experience_engine.cores.analysis.source_adapter import (
        AnalysisObservedMapRequest, commitment, _time)
    owner = _owner(owner)
    start, end = snapshot['period_start'], snapshot['period_end']
    records = tuple(_analysis_saved_member(dict(raw, tier=snapshot['tier'], now=snapshot['now']),
        owner=owner, input_id=raw['original']['id'], tier=snapshot['tier'],
        start=_time(start), end=_time(end), cumulative=True,
        include_received_answer=include_received_answer)[0] for raw in snapshot['members'])
    request_id = 'analysis-model-' + commitment([owner, snapshot['guard'], start, end])[7:]
    request = AnalysisObservedMapRequest(request_id, owner, start, end, records)
    return request


def prepare_cumulative_model_fields(owner, snapshot):
    """Explicit offline probe; never selected by ensure_map or an HTTP flag."""
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import prepare_analysis_model_fields
    return prepare_analysis_model_fields(_cumulative_model_request(owner, snapshot), source_guard=snapshot['guard'])


def prepare_cumulative_model_field_kinds(owner, snapshot):
    """Explicit offline classifications; source admission is shared with v1."""
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import prepare_analysis_model_field_kinds
    prepared = prepare_cumulative_model_fields(owner, snapshot)
    return prepare_analysis_model_field_kinds(prepared.request, source_guard=prepared.source_guard)


def prepare_cumulative_model_units(owner, snapshot, *, instruction_version='baseline.v1'):
    """Explicit private candidate profile; no normal map/HTTP switch."""
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import prepare_analysis_model_units
    prepared = prepare_cumulative_model_fields(owner, snapshot)
    return prepare_analysis_model_units(prepared.request, source_guard=prepared.source_guard,
        instruction_version=instruction_version)


def build_cumulative_unit_candidates(owner, snapshot, *, model_input):
    from cocolon_meaning_experience_engine import MeaningExperienceEngine
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        AnalysisModelUnitsInput, require)
    require(type(model_input) is AnalysisModelUnitsInput, 'analysis_model_units_binding_invalid')
    expected = prepare_cumulative_model_units(owner, snapshot, instruction_version=model_input.instruction_version)
    require(type(model_input) is AnalysisModelUnitsInput
        and model_input.request == expected.request and model_input.request_ref == expected.request_ref
        and model_input.source_guard == expected.source_guard, 'analysis_model_units_binding_invalid')
    artifact = MeaningExperienceEngine().generate(expected.request, semantic_input=model_input)
    return artifact, _unit_candidate_coverage(expected, snapshot)


def _unit_candidate_coverage(expected, snapshot):
    count = len(expected.request.members)
    stale = sum(sum(e.get('kind') == 'ANSWER' for e in raw['events'])
        for raw in snapshot['members'] if raw.get('thread')
        and raw['thread'].get('source_snapshot') != raw['original'])
    return _checked_coverage(dict(profile=PROFILE, source_count=count, processed_count=count,
        mapped_count=0, unparsed_count=count, excluded_count=0, exclusion_reasons={},
        stale_supplement_count=stale))


def serialize_cumulative_unit_candidates(owner, snapshot, *, model_input, artifact, coverage):
    """One private caller-managed file containing exact cumulative coverage."""
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        canonical, require, serialize_analysis_model_units)
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import AnalysisModelUnitsInput
    require(type(model_input) is AnalysisModelUnitsInput, 'analysis_model_units_binding_invalid')
    expected = prepare_cumulative_model_units(owner, snapshot, instruction_version=model_input.instruction_version)
    require(type(model_input) is type(expected) and model_input.request == expected.request
        and model_input.request_ref == expected.request_ref and model_input.source_guard == expected.source_guard
        and canonical(coverage) == canonical(_unit_candidate_coverage(expected, snapshot)),
        'analysis_model_units_coverage_invalid')
    return canonical(dict(schema_version='cocolon.cmee.cumulative_unit_candidates_file.v1',
        coverage=coverage, state=json.loads(serialize_analysis_model_units(model_input, artifact))))


def reload_cumulative_unit_candidates(owner, snapshot, raw, *, instruction_version='baseline.v1'):
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        _load, canonical, require, reload_analysis_model_units)
    prepared = prepare_cumulative_model_units(owner, snapshot, instruction_version=instruction_version)
    saved = _load(raw)
    require(type(saved) is dict and set(saved) == {'schema_version','coverage','state'}
        and saved['schema_version'] == 'cocolon.cmee.cumulative_unit_candidates_file.v1'
        and canonical(saved['coverage']) == canonical(_unit_candidate_coverage(prepared, snapshot)),
        'analysis_model_units_coverage_invalid')
    return reload_analysis_model_units(prepared, canonical(saved['state'])), saved['coverage']


def prepare_cumulative_quoted_parent_units(owner, snapshot, *, prompt_version='baseline.v1'):
    """Separate explicit private wire; the normal builder never selects it."""
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import prepare_analysis_model_quoted_parent_units
    prepared = prepare_cumulative_model_fields(owner, snapshot)
    return prepare_analysis_model_quoted_parent_units(prepared.request, source_guard=prepared.source_guard,
        prompt_version=prompt_version)


def prepare_cumulative_category_units(owner, snapshot, *, prompt_version='selected_categories.v1'):
    """Current category-aware 4B preparation; legacy saved probes stay v1."""
    from dataclasses import replace
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        prepare_analysis_model_quoted_parent_units)
    request = replace(_cumulative_model_request(owner, snapshot), selected_category_context=True)
    return prepare_analysis_model_quoted_parent_units(request, source_guard=snapshot['guard'],
        prompt_version=prompt_version)


def prepare_cumulative_model_batches(owner, snapshot, *,
        measure_budget: Callable[[AnalysisModelQuotedParentUnitsInput], AnalysisModelInputBudget],
        prompt_version='selected_material.v4', context_tokens=8192,
        reserved_new_tokens=2048, max_request_bytes=65536):
    """Plan all eligible records without acquiring or combining model responses.

    The caller supplies synchronous measurements from its pinned tokenizer and
    actual HTTP JSON encoder. No tokenizer dependency or default estimate is
    introduced in the API. Each independently bound child retains the whole
    record, its original fields and all qualified answers, the full period and
    the original database guard. Fieldless records stay with a neighbouring
    complete record; they never become a new empty-source model request. No
    snapshot with a fabricated subset guard is constructed. An indivisible
    record group that exceeds a budget rejects the entire preparation. This
    deterministic greedy grouping is conservative, not an optimal-partition
    proof: a fieldless group budget failure does not prove no other grouping
    could fit.

    This input-budget plan is not selected by ensure_map or its factory. It
    neither promises that a response fits 2048 tokens nor changes the existing
    60-second logical acquisition deadline. Raw response composition and batch
    execution require their own explicit private contract.
    """
    from dataclasses import replace
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        _model_fields_source, prepare_analysis_model_quoted_parent_units,
        require_analysis_model_observed_scope)
    if (type(prompt_version) is not str
            or prompt_version not in {'selected_material.v4', 'selected_material.v7'}):
        raise ValueError('analysis_model_batch_profile_invalid')
    if (type(context_tokens) is not int or not 0 < context_tokens <= 8192
            or type(reserved_new_tokens) is not int or not 2048 <= reserved_new_tokens < context_tokens
            or type(max_request_bytes) is not int or not 0 < max_request_bytes <= 65536
            or not callable(measure_budget) or inspect.iscoroutinefunction(measure_budget)):
        raise ValueError('analysis_model_batch_budget_invalid')
    parent = prepare_cumulative_category_units(owner, snapshot, prompt_version=prompt_version)
    frozen, fields = _model_fields_source(parent.request, allow_supplements=True)
    # Check the same complete-source safety/answer/update boundary before any
    # budget callback; splitting must not hide an ineligible record or answer.
    require_analysis_model_observed_scope(parent.request, frozen=frozen)
    members = {member.saved_record_ref: member for member in parent.request.members}
    if len(members) != len(parent.request.members):
        raise ValueError('analysis_model_batch_duplicate_record')
    ordered = tuple(members[member.saved_record_ref] for member in frozen.members)
    nonempty = {field['source'].record_ref for field in fields}
    groups, pending = [], []
    for member in ordered:
        pending.append(member)
        if member.saved_record_ref in nonempty:
            groups.append(tuple(pending))
            pending = []
    if pending:
        groups[-1] += tuple(pending)

    def measure(prepared):
        budget = measure_budget(prepared)
        if (type(budget) is not AnalysisModelInputBudget
                or type(budget.prompt_tokens) is not int or budget.prompt_tokens <= 0
                or type(budget.request_body_bytes) is not int or budget.request_body_bytes <= 0):
            if inspect.iscoroutine(budget):
                budget.close()
            raise ValueError('analysis_model_batch_budget_invalid')
        return budget

    def fits(budget):
        return (budget.prompt_tokens + reserved_new_tokens <= context_tokens
            and budget.request_body_bytes <= max_request_bytes)

    def oversized(group):
        return ValueError('analysis_model_batch_record_budget_exceeded' if len(group) == 1
            else 'analysis_model_batch_group_budget_exceeded')

    def child(records):
        request = replace(parent.request, members=tuple(records))
        return prepare_analysis_model_quoted_parent_units(request,
            source_guard=parent.source_guard, prompt_version=parent.prompt_version)

    parent_budget = measure(parent)
    if fits(parent_budget):
        return CumulativeModelBatchPlan(parent, (parent,), (parent_budget,),
            (tuple(member.saved_record_ref for member in ordered),),
            context_tokens, reserved_new_tokens, max_request_bytes)
    if len(groups) == 1:
        raise oversized(groups[0])
    batches, budgets, record_refs = [], [], []
    current, prepared, budget = (), None, None
    for group in groups:
        candidate = current + group
        candidate_input = child(candidate)
        candidate_budget = measure(candidate_input)
        if fits(candidate_budget):
            current, prepared, budget = candidate, candidate_input, candidate_budget
            continue
        if not current:
            raise oversized(group)
        batches.append(prepared)
        budgets.append(budget)
        record_refs.append(tuple(record.saved_record_ref for record in current))
        current = group
        prepared = child(current)
        budget = measure(prepared)
        if not fits(budget):
            raise oversized(group)
    batches.append(prepared)
    budgets.append(budget)
    record_refs.append(tuple(record.saved_record_ref for record in current))
    if tuple(ref for group in record_refs for ref in group) != tuple(m.saved_record_ref for m in ordered):
        raise ValueError('analysis_model_batch_partition_invalid')
    return CumulativeModelBatchPlan(parent, tuple(batches), tuple(budgets), tuple(record_refs),
        context_tokens, reserved_new_tokens, max_request_bytes)


def _cumulative_batch_parent(owner, snapshot, model_input):
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        AnalysisModelObservedBatchInput, require)
    require(type(model_input) is AnalysisModelObservedBatchInput,
        'analysis_model_batch_input_invalid')
    return _written_role_input(owner, snapshot, model_input.parent)


def build_cumulative_model_batch_map(owner, snapshot, *, model_input):
    """Explicit offline composition only; ensure/factory/store never select it."""
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        generate_analysis_model_observed_batches)
    parent = _cumulative_batch_parent(owner, snapshot, model_input)
    artifact, mapped, unread = generate_analysis_model_observed_batches(model_input, with_record_counts=True)
    coverage = _unit_candidate_coverage(parent, snapshot)
    coverage.update(mapped_count=mapped, unparsed_count=unread)
    return artifact, _checked_coverage(coverage)


def serialize_cumulative_model_batch_input(owner, snapshot, *, model_input):
    """Caller-managed private input bytes, without a saved-map claim."""
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        serialize_analysis_model_observed_batch_input)
    _cumulative_batch_parent(owner, snapshot, model_input)
    return serialize_analysis_model_observed_batch_input(model_input)


def reload_cumulative_model_batch_input(owner, snapshot, raw, *, prompt_version='selected_material.v4'):
    """Rebind INPUTS only; later composition requires an explicit build call."""
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        reload_analysis_model_observed_batch_input)
    prepared = prepare_cumulative_category_units(owner, snapshot, prompt_version=prompt_version)
    return reload_analysis_model_observed_batch_input(prepared, raw)


def build_cumulative_quoted_parent_candidates(owner, snapshot, *, model_input):
    from cocolon_meaning_experience_engine import MeaningExperienceEngine
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        AnalysisModelQuotedParentUnitsInput, require)
    require(type(model_input) is AnalysisModelQuotedParentUnitsInput,
            'analysis_quoted_parent_units_binding_invalid')
    expected = (prepare_cumulative_category_units(owner, snapshot, prompt_version=model_input.prompt_version)
        if model_input.prompt_version in {'selected_categories.v1', 'selected_material.v2', 'selected_material.v3', 'selected_material.v4', 'selected_material.v6', 'selected_material.v7', 'selected_material.v9', 'selected_material.v10', 'selected_material.v11', 'selected_material.v12', 'selected_material.v13'}
        else prepare_cumulative_quoted_parent_units(owner, snapshot, prompt_version=model_input.prompt_version))
    require(model_input.request == expected.request and model_input.request_ref == expected.request_ref
        and model_input.source_guard == expected.source_guard, 'analysis_quoted_parent_units_binding_invalid')
    artifact = MeaningExperienceEngine().generate(expected.request, semantic_input=model_input)
    return artifact, _unit_candidate_coverage(expected, snapshot)


def serialize_cumulative_quoted_parent_candidates(owner, snapshot, *, model_input, artifact, coverage):
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        AnalysisModelQuotedParentUnitsInput, canonical, require, serialize_analysis_model_quoted_parent_units)
    require(type(model_input) is AnalysisModelQuotedParentUnitsInput,
            'analysis_quoted_parent_units_binding_invalid')
    expected = (prepare_cumulative_category_units(owner, snapshot, prompt_version=model_input.prompt_version)
        if model_input.prompt_version in {'selected_categories.v1', 'selected_material.v2', 'selected_material.v3', 'selected_material.v4', 'selected_material.v6', 'selected_material.v7', 'selected_material.v9', 'selected_material.v10', 'selected_material.v11', 'selected_material.v12', 'selected_material.v13'}
        else prepare_cumulative_quoted_parent_units(owner, snapshot, prompt_version=model_input.prompt_version))
    require(model_input.request == expected.request and model_input.request_ref == expected.request_ref
        and model_input.source_guard == expected.source_guard
        and canonical(coverage) == canonical(_unit_candidate_coverage(expected, snapshot)),
        'analysis_quoted_parent_units_coverage_invalid')
    return canonical(dict(schema_version='cocolon.cmee.cumulative_quoted_parent_unit_candidates_file.v1',
        coverage=coverage, state=json.loads(serialize_analysis_model_quoted_parent_units(model_input, artifact))))


def reload_cumulative_quoted_parent_candidates(owner, snapshot, raw):
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        _load, canonical, require, reload_analysis_model_quoted_parent_units)
    saved = _load(raw)
    prompt = (saved['state'].get('prompt_version', 'baseline.v1')
        if type(saved) is dict and type(saved.get('state')) is dict else 'baseline.v1')
    prepared = (prepare_cumulative_category_units(owner, snapshot, prompt_version=saved['state']['prompt_version'])
        if type(saved) is dict and type(saved.get('state')) is dict
        and saved['state'].get('prompt_version') in {'selected_categories.v1', 'selected_material.v2', 'selected_material.v3', 'selected_material.v4', 'selected_material.v6', 'selected_material.v7', 'selected_material.v9', 'selected_material.v10', 'selected_material.v11', 'selected_material.v12', 'selected_material.v13'}
        else prepare_cumulative_quoted_parent_units(owner, snapshot, prompt_version=prompt))
    require(type(saved) is dict and set(saved) == {'schema_version','coverage','state'}
        and saved['schema_version'] == 'cocolon.cmee.cumulative_quoted_parent_unit_candidates_file.v1'
        and canonical(saved['coverage']) == canonical(_unit_candidate_coverage(prepared, snapshot)),
        'analysis_quoted_parent_units_coverage_invalid')
    return reload_analysis_model_quoted_parent_units(prepared, canonical(saved['state'])), saved['coverage']


def _written_role_input(owner, snapshot, model_input):
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        AnalysisModelQuotedParentUnitsInput, require)
    require(type(model_input) is AnalysisModelQuotedParentUnitsInput,
            'analysis_written_role_input_invalid')
    expected = (prepare_cumulative_category_units(owner, snapshot, prompt_version=model_input.prompt_version)
        if model_input.prompt_version in {'selected_categories.v1', 'selected_material.v2', 'selected_material.v3', 'selected_material.v4', 'selected_material.v6', 'selected_material.v7', 'selected_material.v9', 'selected_material.v10', 'selected_material.v11', 'selected_material.v12', 'selected_material.v13'}
        else prepare_cumulative_quoted_parent_units(owner, snapshot, prompt_version=model_input.prompt_version))
    require(model_input.request == expected.request and model_input.request_ref == expected.request_ref
        and model_input.source_guard == expected.source_guard
        and model_input.prompt_version == expected.prompt_version,
        'analysis_written_role_input_invalid')
    return expected


def build_cumulative_written_role_map(owner, snapshot, *, model_input, with_action=False, clause=False):
    """Explicit offline vertical to the existing map; normal ensure is unchanged."""
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        generate_analysis_model_written_role)
    _written_role_input(owner, snapshot, model_input)
    artifact = generate_analysis_model_written_role(model_input.request, model_input, with_action=with_action, clause=clause)
    # The old scope consumes complete fields; explicit clause mode consumes
    # only the leading role and preserves the rest as unparsed SOURCE_SCOPE.
    # No choice criterion, task outcome or route is invented.
    coverage = _checked_coverage(dict(profile=PROFILE, source_count=1, processed_count=1,
        mapped_count=1, unparsed_count=1 if clause else 0, excluded_count=0,
        exclusion_reasons={}, stale_supplement_count=0))
    return artifact, coverage


def serialize_cumulative_written_role_map(owner, snapshot, *, model_input, artifact, coverage, with_action=False, clause=False):
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        serialize_analysis_model_written_role, canonical, require)
    _written_role_input(owner, snapshot, model_input)
    require(canonical(coverage) == canonical(_checked_coverage(dict(profile=PROFILE, source_count=1,
        processed_count=1, mapped_count=1, unparsed_count=1 if clause else 0, excluded_count=0,
        exclusion_reasons={}, stale_supplement_count=0))), 'analysis_written_role_coverage_invalid')
    state = json.loads(serialize_analysis_model_written_role(model_input, artifact, with_action=with_action, clause=clause))
    return canonical(dict(schema_version=('cocolon.cmee.cumulative_written_role_clause_file.v1' if clause else
        'cocolon.cmee.cumulative_written_role_action_file.v1' if with_action
        else 'cocolon.cmee.cumulative_written_role_file.v1'),
        coverage=coverage, state=state))


def reload_cumulative_written_role_map(owner, snapshot, raw, *, with_action=False, clause=False):
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        _load, canonical, require, reload_analysis_model_written_role)
    saved = _load(raw)
    require(type(saved) is dict and set(saved) == {'schema_version', 'coverage', 'state'}
        and saved['schema_version'] == ('cocolon.cmee.cumulative_written_role_clause_file.v1' if clause else
            'cocolon.cmee.cumulative_written_role_action_file.v1' if with_action
            else 'cocolon.cmee.cumulative_written_role_file.v1')
        and type(saved['state']) is dict, 'analysis_written_role_file_invalid')
    prompt = saved['state'].get('prompt_version')
    prepared = (prepare_cumulative_category_units(owner, snapshot, prompt_version=prompt)
        if prompt in {'selected_categories.v1', 'selected_material.v2', 'selected_material.v3', 'selected_material.v4', 'selected_material.v6', 'selected_material.v7', 'selected_material.v9', 'selected_material.v10', 'selected_material.v11', 'selected_material.v12', 'selected_material.v13'}
        else prepare_cumulative_quoted_parent_units(owner, snapshot, prompt_version=prompt))
    artifact = reload_analysis_model_written_role(prepared, canonical(saved['state']), with_action=with_action, clause=clause)
    coverage = _checked_coverage(dict(profile=PROFILE, source_count=1, processed_count=1,
        mapped_count=1, unparsed_count=1 if clause else 0, excluded_count=0,
        exclusion_reasons={}, stale_supplement_count=0))
    require(type(saved['coverage']) is dict and canonical(saved['coverage']) == canonical(coverage),
            'analysis_written_role_coverage_invalid')
    return artifact, coverage


def build_cumulative_map(owner, snapshot, *, model_input=None):
    """Use the existing compiler/author once for the complete eligible set.

    A source whose safety/update semantics cannot be admitted is explicitly
    counted, rather than blocking every future map or being called analyzed.
    """
    from astor_material_snapshots import _analysis_saved_member
    from cocolon_meaning_experience_engine.cores.analysis.source_adapter import (
        AnalysisObservedMapRequest, AnalysisSourceError, freeze_analysis_sources, _time)
    from cocolon_meaning_experience_engine.cores.analysis.intent_compiler import compile_observed_graph
    from cocolon_meaning_experience_engine import MeaningExperienceEngine
    from cocolon_meaning_experience_engine.contracts import EngineStatus
    if model_input is not None:
        from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
            AnalysisModelFieldKindsInput, AnalysisModelQuotedParentUnitsInput,
            generate_analysis_model_observed_actions, require)
        if type(model_input) is AnalysisModelQuotedParentUnitsInput:
            expected = _written_role_input(owner, snapshot, model_input)
            artifact, mapped, unread = generate_analysis_model_observed_actions(
                expected.request, model_input, with_record_counts=True)
            coverage = _unit_candidate_coverage(expected, snapshot)
            coverage.update(mapped_count=mapped, unparsed_count=unread)
            return artifact, _checked_coverage(coverage)
        expected = (prepare_cumulative_model_field_kinds(owner, snapshot)
            if type(model_input) is AnalysisModelFieldKindsInput else prepare_cumulative_model_fields(owner, snapshot))
        require(type(model_input) is type(expected) and model_input.request == expected.request
            and model_input.request_ref == expected.request_ref
            and model_input.source_guard == expected.source_guard, 'analysis_model_input_binding_invalid')
        outcome = MeaningExperienceEngine().generate(expected.request, semantic_input=model_input)
        artifact = outcome.artifact
        mapped = {r for n in artifact.graph.nodes for r in n.record_refs} if artifact else set()
        # Visible classification candidates are still semantically unparsed.
        count = len(expected.request.members)
        stale = sum(sum(e.get('kind') == 'ANSWER' for e in raw['events'])
            for raw in snapshot['members'] if raw.get('thread')
            and raw['thread'].get('source_snapshot') != raw['original'])
        coverage = _checked_coverage(dict(profile=PROFILE, source_count=count,
            processed_count=count, mapped_count=len(mapped), unparsed_count=count,
            excluded_count=0, exclusion_reasons={}, stale_supplement_count=stale))
        return artifact, coverage
    start, end = snapshot['period_start'], snapshot['period_end']
    records, reasons, unparsed, mapped, stale = [], Counter(), 0, 0, 0
    request_id = 'analysis-cumulative-' + uuid4().hex
    for raw in snapshot['members']:
        member, _ = _analysis_saved_member(dict(raw, tier=snapshot['tier'], now=snapshot['now']),
            owner=owner, input_id=raw['original']['id'], tier=snapshot['tier'],
            start=_time(start), end=_time(end), cumulative=True)
        if raw.get('thread') and raw['thread'].get('source_snapshot') != raw['original']:
            stale += sum(e.get('kind') == 'ANSWER' for e in raw['events'])
        single = AnalysisObservedMapRequest(request_id, owner, start, end, (member,),
            selected_category_context=True)
        try:
            graph = compile_observed_graph(freeze_analysis_sources(single))
        except AnalysisSourceError as exc:
            code = str(exc)
            if code not in {'analysis_separate_safety_required', 'analysis_supplement_interpretation_pending',
                    'analysis_interpretation_correction_pending',
                    'analysis_correction_target_unresolved', 'analysis_correction_replacement_unsupported'}:
                raise
            reasons[code] += 1
            continue
        records.append(member)
        mapped += int(bool(graph.nodes))
        unparsed += int(not graph.nodes or any(g.missing_scope == 'SOURCE_SCOPE' for g in graph.unknown_gaps))
    coverage = _checked_coverage(dict(profile=PROFILE, source_count=len(snapshot['members']),
        processed_count=len(records), mapped_count=mapped, unparsed_count=unparsed,
        excluded_count=sum(reasons.values()), exclusion_reasons=dict(reasons), stale_supplement_count=stale))
    if not records:
        return None, coverage
    request = AnalysisObservedMapRequest(request_id, owner, start, end, tuple(records),
        selected_category_context=True)
    outcome = MeaningExperienceEngine().generate(request)
    if (outcome.artifact is None and outcome.status is EngineStatus.UNAVAILABLE
            and outcome.reason_codes == ('analysis_observed_route_not_established',)):
        return None, coverage
    if outcome.artifact is None or outcome.status is not EngineStatus.GENERATED:
        raise HTTPException(422, 'analysis_observed_map_unavailable')
    return outcome.artifact, coverage


WATASHI_MAP_PAID_PLAN_REQUIRED = 'watashi_map_paid_plan_required'


def watashi_map_plan_allowed(tier):
    return tier in ('plus', 'premium')


def require_watashi_map_plan(tier):
    if not watashi_map_plan_allowed(tier):
        raise HTTPException(403, WATASHI_MAP_PAID_PLAN_REQUIRED, headers={'Cache-Control': 'private, no-store'})


async def legacy_watashi_map_tier(user_id):
    from subscription_store import get_subscription_tier_for_user
    return (await get_subscription_tier_for_user(user_id, fresh=True)).value


async def has_watashi_map_plan(user_id):
    result = await read_maps(user_id, limit=1, metadata_only=True)
    return watashi_map_plan_allowed(result['subscription_tier'])


def map_continuation_fields(row):
    if row.get('_map_saved_continuation_unconfirmed'):
        return {'map_continuation_unconfirmed': True}
    if row.get('_map_saved_has_overflow'):
        return {'map_has_overflow': True}
    return {}


async def _continue_shared_map(owner, payload, *, include_overflow):
    """Decorate the saved result after sharing the generation with every caller."""
    if not payload.get('_map_plan_projected') or not watashi_map_plan_allowed(payload['map_subscription_tier']):
        return payload
    report_id = payload['report_id']
    try:
        saved = await read_maps(owner, report_id=report_id, month=payload['snapshot_month'], limit=1,
                                include_branches=True, include_overflow=include_overflow)
    except (HTTPException, httpx.RequestError):
        return dict(payload, map_continuation_unconfirmed=True) if include_overflow else payload
    tier = saved['subscription_tier']
    if tier != payload['map_subscription_tier']:
        return _response(None, monthly=bool(payload['snapshot_month']), tier=tier)
    row = next(iter(saved['items']), None)
    if row is None or row['id'] != report_id:
        return dict(payload, map_continuation_unconfirmed=True) if include_overflow else payload
    continuation = map_continuation_fields(row)
    if row.get('_map_saved_branch_edges') or continuation:
        projected, _ = map_report_for_plan(row, tier)
        return dict(payload, meta=projected['content_json']['watashiMap'], **continuation)
    return payload


async def ensure_map(user_id, *, ensure=True, force=False, monthly=False, model_source=None,
                     retained_read=False, paid_only=False, include_branches=False, include_overflow=False):
    """Coalesce identical overlapping explicit model updates in this process."""
    owner = _owner(user_id)
    if not ensure:
        current = await _ensure_map(owner, ensure=False, force=force,
            monthly=monthly, model_source=model_source, paid_only=paid_only,
            include_branches=include_branches, include_overflow=include_overflow)
        if paid_only and not watashi_map_plan_allowed(current['map_subscription_tier']):
            return current
        if not monthly and not current['has_visible_content']:
            previous = await _retained_map(owner, current['map_subscription_tier'],
                retained_read=retained_read,
                confirmed_no_structure=current['skip_reason'] == NO_ACCEPTED_MAP_STRUCTURE,
                include_branches=include_branches, include_overflow=include_overflow)
            if previous:
                if paid_only and not watashi_map_plan_allowed(previous['subscription_tier']):
                    return _response(None, tier=previous['subscription_tier'])
                if previous.get('prior_disproven'):
                    return _disproven_map_response(tier=previous['subscription_tier'])
                return dict(_response(previous['items'][0], tier=previous['subscription_tier']),
                            reason=PREVIOUS_MAP_RETAINED)
        return current
    if model_source is None and observed_mode() == 'development':
        from analysis_model_source import application_analysis_model_source
        model_source = application_analysis_model_source()
    if model_source is None or observed_mode() != 'development':
        return await _ensure_map(owner, ensure=ensure, force=force,
            monthly=monthly, model_source=model_source, paid_only=paid_only,
            include_branches=include_branches, include_overflow=include_overflow)
    key = (asyncio.get_running_loop(), owner, id(model_source), force, monthly, paid_only)
    flight = _model_map_flights.get(key)
    if flight is None:
        flight = _ModelMapFlight(model_source, asyncio.create_task(_ensure_map(owner,
            ensure=ensure, force=force, monthly=monthly, model_source=model_source, paid_only=paid_only)))
        _model_map_flights[key] = flight
    flight.waiters += 1
    try:
        payload = deepcopy(await asyncio.shield(flight.task))
    finally:
        flight.waiters -= 1
        if not flight.waiters:
            if _model_map_flights.get(key) is flight:
                del _model_map_flights[key]
            if not flight.task.done():
                flight.task.cancel()
            # Retrieve a late failure even when every caller was cancelled.
            flight.task.add_done_callback(_consume_model_map_completion)
    if include_branches:
        return await _continue_shared_map(owner, payload, include_overflow=include_overflow)
    return payload


def _consume_model_map_completion(task):
    if not task.cancelled():
        task.exception()


async def _model_response(model_source, prepared, *, merge_deadline=None, per_phase=False, reply_selection=False):
    _require_model_write_active()
    try:
        from analysis_model_source import (is_semantic_analysis_model_source,
            SEMANTIC_REQUEST_TIMEOUT_SECONDS)
        semantic = is_semantic_analysis_model_source(model_source)
        expires = asyncio.get_running_loop().time() + (SEMANTIC_REQUEST_TIMEOUT_SECONDS if semantic
            else MODEL_SOURCE_TIMEOUT_SECONDS)
        options = {}
        if per_phase:
            if not semantic or merge_deadline is not None:
                raise RuntimeError('analysis_semantic_phase_scope_invalid')
            # The v24 transport enforces deadlines independently for its three phases.
            expires = None
            options['per_phase'] = True
        elif semantic and merge_deadline is not None:
            expires = merge_deadline
            options['pipeline_deadline'] = expires
        async with asyncio.timeout_at(expires) as deadline:
            if reply_selection:
                from analysis_model_source import select_recorded_replies
                response = await select_recorded_replies(model_source, prepared)
            else:
                response = await model_source(prepared, **options)
        # A cooperative provider may catch cancellation to finish its cleanup.
        # A response returned after that deadline must still never be committed.
        if deadline.expired():
            raise TimeoutError
        _require_model_write_active()
        return response
    except TimeoutError:
        raise HTTPException(504, 'analysis_model_source_timeout') from None
    except AnalysisModelRateLimited as exc:
        error = AnalysisMapProviderBusy if exc.provider_busy else HTTPException
        raise error(429, str(exc), headers={'Retry-After': str(exc.retry_after)}) from None
    except AnalysisLeafPhasePromptTooLarge:
        raise AnalysisMapHistoryCapacityExceeded() from None
    except AnalysisDirectHistoryPromptTooLarge:
        raise
    except (httpx.HTTPError, OSError, RuntimeError):
        raise HTTPException(503, 'analysis_model_source_unavailable') from None


def prepare_semantic_history_batches(parent, *, split_fitting_parent=False):
    """Partition the admitted history, never a latest-N window or DB subset.

    A record, all its active fields/answers and map-correction dependencies
    stay together. The parent guard and original field IDs remain authoritative.
    """
    from analysis_model_source import (semantic_analysis_input_fits, semantic_history_leaf_target_fits,
        SEMANTIC_HISTORY_MAX_LEAVES)
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        AnalysisSemanticMapInput, semantic_history_leaf_builder, _semantic_map_require)
    _semantic_map_require(type(parent) is AnalysisSemanticMapInput,
        'analysis_semantic_input_invalid')
    if not split_fitting_parent and semantic_analysis_input_fits(parent):
        return ()
    refs = tuple(m.saved_record_ref for m in parent.frozen.members)
    groups = {ref: ref for ref in refs}

    def root(ref):
        while groups[ref] != ref:
            groups[ref] = groups[groups[ref]]
            ref = groups[ref]
        return ref

    # A relationship correction may depend on several original records.
    # Splitting that cohort would silently remove its explanation field.
    for correction in json.loads(parent.map_correction_sources_json or '[]'):
        cohort = correction['cohort_refs']
        for ref in cohort:
            _semantic_map_require(ref in groups, 'analysis_semantic_input_unbound')
        for ref in cohort[1:]:
            groups[root(ref)] = root(cohort[0])
    cohorts = {}
    for ref in refs:
        cohorts.setdefault(root(ref), []).append(ref)
    prepare_leaf = semantic_history_leaf_builder(parent)
    stages, pending = [], None

    def ordered(selected):
        values = set(selected)
        return tuple(ref for ref in refs if ref in values)

    for cohort in cohorts.values():
        candidate = ordered((*pending.record_refs, *cohort)) if pending else tuple(cohort)
        stage = prepare_leaf(candidate)
        fits = semantic_history_leaf_target_fits if pending else semantic_analysis_input_fits
        if fits(stage):
            pending = stage
            continue
        _semantic_map_require(bool(pending), 'analysis_semantic_history_capacity_exceeded')
        stages.append(pending)
        pending = prepare_leaf(tuple(cohort))
        _semantic_map_require(semantic_analysis_input_fits(pending),
            'analysis_semantic_history_capacity_exceeded')
        _semantic_map_require(len(stages) < SEMANTIC_HISTORY_MAX_LEAVES,
            'analysis_semantic_history_capacity_exceeded')
    if pending:
        if split_fitting_parent and not stages and len(cohorts) >= 2:
            # Later-stage growth can exceed the direct limit even though all
            # PLAN source rows would fit under the normal leaf packing target.
            middle = len(cohorts) // 2
            grouped = tuple(cohorts.values())
            for subset in (grouped[:middle], grouped[middle:]):
                stage = prepare_leaf(ordered(ref for group in subset for ref in group))
                _semantic_map_require(semantic_analysis_input_fits(stage),
                    'analysis_semantic_history_capacity_exceeded')
                stages.append(stage)
        else:
            stages.append(pending)
    if split_fitting_parent and len(stages) < 2:
        # An inseparable correction cohort must not be clipped or rerun whole.
        raise HTTPException(503, 'analysis_model_source_unavailable')
    _semantic_map_require(2 <= len(stages) <= SEMANTIC_HISTORY_MAX_LEAVES,
        'analysis_semantic_history_capacity_exceeded')
    return tuple(stages)


async def _v24_history_uses_per_phase(source, parent):
    from analysis_model_source import (is_semantic_analysis_model_source, semantic_analysis_input_fits,
        SEMANTIC_REQUEST_TIMEOUT_SECONDS)
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import SEMANTIC_MAP_OCCURRENCE_V24_PROFILE
    if (not is_semantic_analysis_model_source(source) or parent.prompt_version != SEMANTIC_MAP_OCCURRENCE_V24_PROFILE
            or len(parent.frozen.members) < 2):
        return False
    try:
        async with asyncio.timeout(SEMANTIC_REQUEST_TIMEOUT_SECONDS):
            return not await asyncio.to_thread(semantic_analysis_input_fits, parent)
    except TimeoutError:
        raise HTTPException(504, 'analysis_model_source_timeout') from None


async def _semantic_history_map(source, parent, *, per_phase=None, split_fitting_parent=False):
    from analysis_job_progress import (check_map_job_owner, map_history_responses,
        map_history_response_restored, prior_map_append_leaves, remember_map_append_leaves,
        remember_map_history_response, remember_map_history_split)
    from analysis_model_source import (semantic_analysis_input_fits,
        SEMANTIC_PIPELINE_TIMEOUT_SECONDS, SEMANTIC_REQUEST_TIMEOUT_SECONDS)
    from analysis_semantic_map import build_semantic_map, build_semantic_history_stage
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        AnalysisSemanticMapError, admit_semantic_history_prior_leaf, prepare_semantic_merge,
        semantic_history_parent_scope, semantic_node_local_v4_uses_compact_merge)
    if per_phase is None:
        per_phase = await _v24_history_uses_per_phase(source, parent)
    options = {'per_phase': True} if per_phase else {}
    # Server-side preparation and validation are bounded even when the model
    # refreshes its deadline after an accepted phase.
    async def cpu_step(function, *args):
        if not per_phase:
            return await asyncio.to_thread(function, *args)
        loop = asyncio.get_running_loop()
        expires = loop.time() + SEMANTIC_REQUEST_TIMEOUT_SECONDS
        async with asyncio.timeout_at(expires):
            result = await asyncio.to_thread(function, *args)
        if loop.time() >= expires:
            raise TimeoutError
        return result

    started = asyncio.get_running_loop().time()
    try:
        # The original profile shares one finite clock. Long v24 histories instead
        # advance only after a bounded local step or a fully admitted provider phase.
        async with asyncio.timeout(None if per_phase else SEMANTIC_PIPELINE_TIMEOUT_SECONDS) as deadline:
            planner = prepare_semantic_history_batches
            if split_fitting_parent:
                planner = partial(planner, split_fitting_parent=True)
            try:
                stages = await cpu_step(planner, parent)
            except AnalysisSemanticMapError as error:
                if str(error) != MAP_HISTORY_CAPACITY_EXCEEDED:
                    raise
                raise AnalysisMapHistoryCapacityExceeded() from None
            if split_fitting_parent:
                remember_map_history_split(source, parent)
            if not per_phase:
                calls = len(stages) + 1 if stages else 1
                deadline.reschedule(started + min(SEMANTIC_PIPELINE_TIMEOUT_SECONDS,
                    calls * SEMANTIC_REQUEST_TIMEOUT_SECONDS))
                # Do not send a new POST while cancellation is scheduled for the next tick.
                if asyncio.get_running_loop().time() >= deadline.when():
                    raise TimeoutError
            if not stages:
                # Prepared messages and the sole acquisition remain unchanged.
                response = await _model_response(source, parent)
                result = await cpu_step(build_semantic_map, parent, response)
            else:
                with semantic_history_parent_scope():
                    completed = map_history_responses(source, parent) if per_phase else None
                    prior_leaves = prior_map_append_leaves(source, parent) if completed is not None else {}
                    if completed or prior_leaves:
                        await check_map_job_owner()
                    receipts = []
                    for stage in stages:
                        response = completed.get(stage.request_ref) if completed is not None else None
                        prior = prior_leaves.get(stage.record_refs) if prior_leaves and response is None else None
                        if prior is not None:
                            try:
                                await cpu_step(admit_semantic_history_prior_leaf, stage, prior)
                            except (ValueError, TypeError, KeyError, AttributeError):
                                pass
                            else:
                                receipts.append((stage, prior))
                                continue
                        if response is None:
                            response = await _model_response(source, stage, **options)
                        try:
                            await cpu_step(build_semantic_history_stage, stage, response)
                        except (ValueError, TypeError, KeyError, AttributeError):
                            if not map_history_response_restored(stage.request_ref):
                                raise
                            response = await _model_response(source, stage, **options)
                            await cpu_step(build_semantic_history_stage, stage, response)
                        if completed is not None:
                            await remember_map_history_response(source, parent, stage, response)
                        receipts.append((stage, response))
                    merged = await cpu_step(prepare_semantic_merge, parent, tuple(receipts))
                    if not semantic_analysis_input_fits(merged):
                        if per_phase:
                            # A v24 retry will restore these same admitted leaves.
                            raise AnalysisMapHistoryCapacityExceeded()
                        raise AnalysisSemanticMapError(MAP_HISTORY_CAPACITY_EXCEEDED)
                    merge_deadline = deadline.when() if semantic_node_local_v4_uses_compact_merge(merged) else None
                    response = await _model_response(source, merged, merge_deadline=merge_deadline, **options)
                    outcome = await cpu_step(build_semantic_history_stage, merged, response)
                    if outcome.artifact is None:
                        raise ValueError(outcome.reason_codes[0])
                    if completed is not None:
                        remember_map_append_leaves(source, parent, tuple(receipts))
                    result = outcome.artifact, outcome.coverage
        if deadline.expired():
            raise TimeoutError
        _require_model_write_active()
        return result
    except TimeoutError:
        raise HTTPException(504, 'analysis_model_source_timeout') from None


def _require_model_write_active():
    if asyncio.current_task().cancelling():
        raise asyncio.CancelledError
    if observed_mode() != 'development':
        raise HTTPException(503, 'analysis_model_source_unavailable')


async def _capture_owned_month(owner):
    captured = await _rpc('analysis_cumulative_capture_saved_month', {'p_user_id': owner})
    if type(captured) is not int or captured not in (0, 1):
        raise HTTPException(503, 'analysis_storage_unavailable')


async def capture_saved_monthly_map(user_id, *, ensure=True, include_branches=False, include_overflow=False):
    """Read or capture the owner's saved month-boundary map."""
    from datetime import datetime, timedelta, timezone

    owner = _owner(user_id)
    month = datetime.now(timezone(timedelta(hours=9))).date().replace(day=1).isoformat()
    branch_view = dict(include_branches=include_branches, include_overflow=include_overflow)
    result = await read_maps(owner, history=True, month=month, limit=1, **branch_view)
    if (ensure and observed_mode() == 'development' and not result['items']
            and not result.get('withheld') and watashi_map_plan_allowed(result['subscription_tier'])):
        await _capture_owned_month(owner)
        # Re-read even on zero: the scheduled or ordinary owner write could
        # have created the same month's reference while this request waited.
        result = await read_maps(owner, history=True, month=month, limit=1, **branch_view)
    tier = result['subscription_tier']
    row = result['items'][0] if result['items'] and watashi_map_plan_allowed(tier) else None
    return _response(row, monthly=True, tier=tier,
                     analysis_unavailable=bool(result.get('withheld') and watashi_map_plan_allowed(tier)))


async def capture_due_monthly_maps():
    captured = await _rpc('analysis_cumulative_capture_saved_month', {})
    if type(captured) is not int or captured < 0:
        raise HTTPException(503, 'analysis_storage_unavailable')
    return captured


def _joins_quoted_activity_scenes(artifact, axes, proofs):
    """A comparison may replace isolated quotations only if it keeps every original."""
    if axes and proofs and axes[0]['scope'] == 'across_records' and axes[0]['title'].endswith('場所とその理由'):
        from cocolon_meaning_experience_engine.cores.analysis.activity_place_groups import replaces_excerpt
        return replaces_excerpt(artifact.graph, axes, proofs)
    if not axes or len(axes) != 3 or not proofs or len(proofs) != 3:
        return False
    if any(axis['scope'] != 'in_this_record' for axis in axes):
        return False
    from cocolon_meaning_experience_engine.cores.analysis import activity_places as places
    from cocolon_meaning_experience_engine.cores.analysis.activity_times import TIME_EDGE, _read
    from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import REVIEW_KEY

    graph = artifact.graph
    selected = json.loads(graph.overview_json).get('primary_structures', [])
    news = json.loads(graph.meaning_review_json).get(REVIEW_KEY, [])
    if len(selected) != 1 or len(news) != 1 or selected[0]['scope'] != 'across_records':
        return False
    nodes, edges = json.loads(graph.nodes_json), json.loads(graph.edges_json)
    if (len(nodes) != 3 or len(edges) != 2 or edges[0]['label'] not in (TIME_EDGE, places.PLACE_EDGE)
            or any(e['label'] != edges[0]['label'] for e in edges)
            or selected[0]['node_refs'] != [node['node_ref'] for node in nodes]
            or len(news[0]['records']) != 3 or len(news[0]['contrasts']) != 3):
        return False
    for axis, proof, node in zip(axes, proofs, nodes, strict=True):
        if (node['record_refs'] != proof['records'] or len(proof['records']) != 1
                or proof['records'][0] not in news[0]['records'] or proof['contrasts']
                or [r['field_path'] for r in node['evidence_refs']] != ['memo', 'memo_action']
                or sorted(r['evidence_id'] for r in node['evidence_refs']) != proof['roots']):
            return False
        if edges[0]['label'] == places.PLACE_EDGE:
            scene = places.read(node['explanation'])
            if not scene or not all(axis.get(k) == v for k, v in places._single(scene, name_place=True).items()):
                return False
            continue
        # Recognize the former literal two-field wording only. A saved
        # interpretation, even one about the same day, must retain its slot.
        memo, comma, action = node['explanation'].removesuffix('。').partition('、')
        reading = _read(node['explanation'])
        if not comma or not reading or not reading.purpose:
            return False
        criterion = f'この場面では、{action}と記録しています。'
        if (axis['title'] != f'{action}場面' or axis.get('criterion') != criterion
                or axis['description'] != criterion + f'そのとき、{memo}と記録しています。'):
            return False
    return True


def _adds_proven_map_comparison(current_projection, projection, ordinary_proofs):
    """A verified comparison can improve a same-source map of individual scenes."""
    from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import valid_axis_proof

    previous = _plan_structures(current_projection) or []
    proposed = _plan_structures(projection) or []
    if (not previous or any(axis['scope'] == 'across_records' for axis in previous)
            or len(proposed) < len(previous)):
        return False
    compared_titles = {axis['title'] for axis in proposed if axis['scope'] == 'across_records'}
    return any(witness.get('title') in compared_titles and witness.get('contrasts')
               and valid_axis_proof({key: value for key, value in witness.items() if key != 'title'})
               for witness in ordinary_proofs)


async def _answer_decisions(owner, snapshot):
    """Resolve only explicit short answers in this map, independently of the next-question window."""
    from cocolon_meaning_experience_engine.cores.analysis.short_answers import (
        reason_question_ids, verified_targets)

    if not watashi_map_plan_allowed(snapshot['tier']):
        return {}
    ids = reason_question_ids(owner, snapshot)
    if not ids:
        return {}
    prior, records = [], []
    try:
        # Bound the RPC, not the age or number of eligible questions. Index
        # this snapshot once, even when it takes several batches to resolve.
        for start in range(0, len(ids), 40):
            batch = ids[start:start + 40]
            material = await _rpc('analysis_deep_insight_answer_context',
                                  {'p_user_id': owner, 'p_question_ids': batch})
            prior.extend(q for q in material['prior'] if q['id'] in batch)
            records.extend(material['records'])
        return verified_targets(owner, snapshot, dict(prior=prior, records=records))
    except (HTTPException, KeyError, ValueError, TypeError):
        # Do not infer links from the question text alone on an older DB.
        # Unrelated records and standalone answers remain usable.
        return {}


async def _retained_map_evidence(owner, row):
    from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import REVIEW_KEY
    from supabase_client import sb_get

    # Bind the earlier witness to the authenticated, retained artifact.
    # Fetch only private checksums/identifiers, never the previous prose.
    prefix = 'private_evidence->graph->meaning_review->'
    reply = await sb_get('/rest/v1/analysis_observed_artifacts', params={
        'select': (f'members:private_evidence->source_members,proof:{prefix}{REVIEW_KEY},'
                   f'scoped:{prefix}original_scoped_commitment_roots'),
        'id': 'eq.' + _owner(row['id']), 'user_id': 'eq.' + owner,
        'source_profile': 'eq.' + PROFILE, 'limit': '1',
    }, timeout=3.0)
    if reply.status_code != 200:
        return None
    rows = reply.json()
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict) or not rows[0]:
        return None
    return rows[0]


@dataclass(frozen=True)
class _SurvivingReply:
    prior_id: str
    prior_proofs: list
    kept: tuple[int, ...]
    result: tuple


async def _retracted_reply_map(source, parent, owner, snapshot, tier):
    from analysis_job_progress import check_map_job_owner
    from analysis_model_source import require_current_analysis_model_source, supports_recorded_replies
    from cocolon_meaning_experience_engine.cores.analysis.original_history import (
        both_replies_withdrawn, only_reply_withdrawn, read_original_history, retained_reply_pair, surviving_entry,
    )
    from cocolon_meaning_experience_engine.cores.analysis.reply_anchors import reassigned_reply, retracted_reply_roots

    if not supports_recorded_replies(source):
        return
    roots = retracted_reply_roots(parent)
    correction = None if roots else reassigned_reply(parent)
    both = None if roots or correction else reassigned_reply(parent, both=True)
    single = None if roots or correction or both else reassigned_reply(parent, single=True)
    if not roots and not correction and not both and not single:
        return
    await check_map_job_owner()
    prior = await read_maps(owner, retained=True, retained_latest_only=True)
    if prior['subscription_tier'] != tier:
        raise HTTPException(409, 'analysis_source_changed')
    if prior.get('withheld') or not prior['items']:
        return
    if prior.get('prior_disproven') and not (correction or single or both):
        return _disproven_map_response(tier=tier)
    row = prior['items'][0]
    saved = await _retained_map_evidence(owner, row)
    if single:
        if not only_reply_withdrawn(parent, saved, single):
            return
        rows, withdrawn, changed_at = single
        support = [parent.frozen.members[rows[withdrawn][0] - 1]]
    elif both:
        if not both_replies_withdrawn(parent, saved, both):
            return
        rows, _, (first_change, changed_at) = both
        support = [parent.frozen.members[r[0] - 1] for r in rows]
        support.append(parent.frozen.members[first_change - 1])
    elif correction:
        changed_at = correction[2]
        survivor = surviving_entry(parent, saved, correction)
        if not survivor:
            return
        support = [parent.frozen.members[r[0] - 1] for r in correction[0]]
    else:
        if not retained_reply_pair(parent, saved):
            return
        proof = saved['proof'][0]
        whole, replies = roots
        if whole not in proof['roots'] or not replies.intersection(proof['roots']):
            return
        support = parent.frozen.members[:2]
        changed_at = parent.source_count
    change = parent.frozen.members[changed_at - 1]
    # Block the stale snapshot first, even if writing a surviving reply fails.
    await check_map_job_owner()
    _require_model_write_active()
    try:
        require_current_analysis_model_source(source)
    except RuntimeError:
        raise HTTPException(503, 'analysis_model_source_unavailable') from None
    recorded = await _rpc('analysis_cumulative_mark_prior_disproven',
        dict(p_user_id=owner, p_guard=snapshot['guard'], p_prior_id=row['id'],
             p_source_refs=[m.saved_record_ref for m in (*support, change)]))
    if recorded is not True:
        raise HTTPException(409, 'analysis_source_changed')
    if single or both:
        # Exact re-binding left no personal decision. This is a completed
        # read of this snapshot only. The old map remains disallowed even
        # if this job is interrupted before acknowledging the shortfall.
        return dict(_response(None, tier=tier), reason='insufficient_input',
                    skip_reason=INSUFFICIENT_MAP_INPUT, _shortfall_guard=snapshot['guard'])
    if correction:
        rebuilt = await asyncio.to_thread(read_original_history, parent, saved, phase='DIRECT_REASSIGNED_REPLY')
        if rebuilt:
            return _SurvivingReply(row['id'], saved['proof'], survivor[1], rebuilt)
    return _disproven_map_response(tier=tier)


async def _initial_reply_plan(source, parent, tier):
    """Return (attempted, result). Never repeat a rejected selection on the same read."""
    from analysis_job_progress import check_map_job_owner, map_direct_phase_responses
    from analysis_model_source import MapAcquisitionFailure, supports_recorded_replies
    from cocolon_meaning_experience_engine.cores.analysis.reply_anchors import (
        SHORT_REPLY_HISTORY, focused_reply_history, reasoned_replies, three_replies,
    )
    from cocolon_meaning_experience_engine.cores.analysis.original_history import read_original_history, retained_reply_history

    if (not supports_recorded_replies(source) or not (focused_reply_history(parent) or reasoned_replies(parent))
            or map_direct_phase_responses(source, parent)):
        return False, None
    await check_map_job_owner()
    _require_model_write_active()
    prior = await read_maps(parent.frozen.owner_scope, retained=True, retained_latest_only=True)
    if prior['subscription_tier'] != tier:
        raise HTTPException(409, 'analysis_source_changed')
    if prior.get('prior_disproven') or prior.get('withheld'):
        return False, None
    saved = None
    if not prior['items']:
        if parent.source_count != 2 and not (three_replies(parent) or reasoned_replies(parent)):
            return False, None
    else:
        if parent.source_count == 2:
            return False, None
        saved = await _retained_map_evidence(parent.frozen.owner_scope, prior['items'][0])
        if not retained_reply_history(parent, saved):
            return False, None

    await check_map_job_owner()
    if saved and (parent.source_count > SHORT_REPLY_HISTORY or len(saved['proof']) == 3):
        result = await asyncio.to_thread(read_original_history, parent, saved, phase='UNCHANGED_REPLIES')
        if result:
            await check_map_job_owner()
            _require_model_write_active()
            return False, result
    selection = None
    try:
        selection = await _model_response(source, parent, reply_selection=True)
    except HTTPException as exc:
        cause = exc.__context__
        # Only retry an unavailable or rejected PLAN. Authentication,
        # consent, rate limits, owner and provider changes still stop here.
        timeout = (exc.status_code, exc.detail) == (504, 'analysis_model_source_timeout')
        rejected = ((exc.status_code, exc.detail) == (503, 'analysis_model_source_unavailable')
                    and type(cause) is MapAcquisitionFailure and cause.diagnostic in (
                        'DIRECT/PLAN/http_status/503', 'DIRECT/PLAN/bridge_unavailable/200',
                        'DIRECT/PLAN/generation_length/200', 'DIRECT/PLAN/phase_json/200',
                        'DIRECT/PLAN/phase_admission/200'))
        if not timeout and not rejected:
            raise
    await check_map_job_owner()
    _require_model_write_active()
    if selection is None:
        return True, None
    phase = 'DIRECT_REPLY_UPDATE' if saved else 'DIRECT_REPLY_PLAN'
    result = await asyncio.to_thread(read_original_history, parent, saved, phase=phase, selection=selection)
    await check_map_job_owner()
    _require_model_write_active()
    return True, result


async def _read_current_history_map(source, parent, *, per_phase, current_row, monthly, tier,
                                    split_fitting_parent=False):
    """Acquire a current reading, checking original evidence on an eligible pair or after a failed PLAN."""
    from analysis_job_progress import check_map_job_owner, map_history_has_split_progress
    from analysis_model_source import MapAcquisitionFailure
    from cocolon_meaning_experience_engine.cores.analysis.reply_anchors import (
        SHORT_REPLY_HISTORY, eligible, reasoned_replies, separate_replies,
    )
    from cocolon_meaning_experience_engine.cores.analysis.original_history import read_original_history

    options = {'split_fitting_parent': True} if split_fitting_parent else {}
    if monthly or current_row is not None or not watashi_map_plan_allowed(tier):
        return await _semantic_history_map(source, parent, per_phase=per_phase, **options)
    attempted_pair = False
    if not split_fitting_parent and (not per_phase or (
            getattr(parent, 'source_count', 0) > SHORT_REPLY_HISTORY
            and not map_history_has_split_progress(source, parent) and reasoned_replies(parent))):
        attempted_pair, first = await _initial_reply_plan(source, parent, tier)
        if first is not None:
            return first
    failure = result = None
    try:
        result = await _semantic_history_map(source, parent, per_phase=per_phase, **options)
    except HTTPException as exc:
        cause = exc.__context__
        expected = ('LEAF' if per_phase else 'DIRECT') + '/PLAN/http_status/503'
        if (exc.status_code != 503 or exc.detail != 'analysis_model_source_unavailable'
                or type(cause) is not MapAcquisitionFailure):
            raise
        if cause.diagnostic == expected:
            phase = 'LEAF_PLAN_UNAVAILABLE' if per_phase else 'DIRECT_PLAN_UNAVAILABLE'
        elif not per_phase and cause.unbound_relation and eligible(parent):
            # A proposed relation was ungrounded. Never reuse those nodes,
            # text or edges. Require a new selection on the frozen source.
            phase = 'DIRECT_RELATION_UNBOUND'
        else:
            raise
        failure = exc
    else:
        artifact, _ = result
        if (artifact is None or per_phase or len(getattr(getattr(parent, 'frozen', None), 'members', ())) < 2
                or getattr(parent, 'active_source_updates', True)
                or getattr(parent, 'map_correction_sources_json', None)):
            return result
        projection = artifact.safe_projection(authenticated_owner_scope=parent.frozen.owner_scope)
        axes = _plan_structures(projection)
        if axes == []:
            phase = 'DIRECT_NO_STRUCTURE'
        elif (len(parent.frozen.members) == 2 and axes and len(axes) == 1
                and axes[0]['scope'] == 'in_this_record' and not projection['edges']):
            # Do not let one isolated reply preempt its verified counterpart.
            # Require both full passages and exactly the same request. Any
            # existing comparison, separate scene or prior proof takes priority.
            from cocolon_meaning_experience_engine.cores.analysis.recorded_reply_sequence import reply_comparisons
            if not list(reply_comparisons(json.loads(parent.material_json), set())) and not eligible(parent):
                return result
            phase = 'DIRECT_SINGLE_REPLY'
        elif axes and len(axes) == 2 and separate_replies(parent, projection):
            phase = 'DIRECT_SEPARATE_REPLIES'
        else:
            return result

    def unchanged():
        if failure is not None:
            raise failure from None
        return result

    await check_map_job_owner()
    _require_model_write_active()
    owner = parent.frozen.owner_scope
    prior = await read_maps(owner, retained=True, retained_latest_only=True)
    if prior['subscription_tier'] != tier:
        raise HTTPException(409, 'analysis_source_changed')
    if prior.get('prior_disproven') or prior.get('withheld'):
        return unchanged()
    saved = None
    if prior['items'] and phase in ('DIRECT_SINGLE_REPLY', 'DIRECT_SEPARATE_REPLIES'):
        return unchanged()
    if prior['items']:
        saved = await _retained_map_evidence(owner, prior['items'][0])
        if saved is None:
            return unchanged()
    recovered = None
    if phase not in ('DIRECT_RELATION_UNBOUND', 'DIRECT_SEPARATE_REPLIES'):
        recovered = await asyncio.to_thread(read_original_history, parent, saved, phase=phase)
    if recovered is None and not per_phase and not attempted_pair and eligible(parent):
        # Keep the general reader and its checkpoints intact. A second,
        # narrower PLAN can only locate answers on this same frozen source.
        await check_map_job_owner()
        _require_model_write_active()
        try:
            selection = await _model_response(source, parent, reply_selection=True)
        except HTTPException as exc:
            # Failure of an optional comparison must not lose a valid
            # reading. Keep ownership, consent and cancellation checks.
            if (phase not in ('DIRECT_SINGLE_REPLY', 'DIRECT_SEPARATE_REPLIES')
                    or (exc.status_code, exc.detail) not in (
                        (503, 'analysis_model_source_unavailable'), (504, 'analysis_model_source_timeout'))):
                raise
            await check_map_job_owner()
            _require_model_write_active()
            return unchanged()
        if selection is not None:
            recovered = await asyncio.to_thread(read_original_history, parent, saved,
                                                phase=phase, selection=selection)
    if recovered is None:
        return unchanged()
    await check_map_job_owner()
    _require_model_write_active()
    return recovered


async def _ensure_map(user_id, *, ensure=True, force=False, monthly=False, model_source=None,
                      paid_only=False, include_branches=False, include_overflow=False):
    """Save/read the normal map; explicit transport may opt into the v7 input.

    The asynchronous source returns AnalysisModelQuotedParentUnitsResponse.
    Saved reads do not acquire responses. During a rebuild, a v24 whole-history
    prompt overflow can switch once to source-bound leaves and their merge.
    """
    from analysis_job_progress import (check_map_job_owner, confirm_map_append_leaves, map_history_can_resume,
        map_history_has_split_progress, reject_map_history_window, resume_map_history_snapshot)

    owner = _owner(user_id)
    from datetime import datetime, timezone, timedelta
    this_month = datetime.now(timezone(timedelta(hours=9))).date().replace(day=1).isoformat()
    # Check this month's capture directly. An earlier month's report is immutably separate.
    branch_view = dict(include_branches=include_branches, include_overflow=include_overflow)
    result = await read_maps(owner, history=monthly, month=this_month if monthly else None, limit=1,
                             **branch_view)
    tier = result.get('subscription_tier', 'free')
    if paid_only and not watashi_map_plan_allowed(tier):
        return _response(None, monthly=monthly, tier=tier)
    row = result['items'][0] if result['items'] else None
    if monthly and row:
        return _response(row, monthly=True, tier=tier)
    declined_saved = result.get('withheld', False)
    refreshed, coverage = False, None
    if ensure and observed_mode() == 'development':
        unconfirmed_commit = None
        current = await read_maps(owner, limit=1) if monthly else result
        tier = current.get('subscription_tier', tier)
        if paid_only and not watashi_map_plan_allowed(tier):
            return _response(None, monthly=monthly, tier=tier)
        if monthly and current.get('withheld') and not force:
            # Opening history must not retry a declined read of the same sources.
            return _response(None, monthly=True, tier=tier, analysis_unavailable=True)
        current_row = current['items'][0] if current['items'] else None
        # Refresh an old current once under the category policy. Historical
        # month references are immutable and returned above without rebuilding.
        from analysis_model_source import is_semantic_analysis_model_source
        semantic_source = is_semantic_analysis_model_source(model_source)
        refresh_category_policy = False
        if current_row:
            from cocolon_meaning_experience_engine.cores.analysis.observed_route_realizer import CATEGORY_LABEL_PREFIX
            current_map = current_row['content_json']['watashiMap']
            semantic_current = current_map['wire_kind'] == 'watashi.map.v3'
            category_current = semantic_current or all(
                n['visible_label'].startswith(CATEGORY_LABEL_PREFIX) and '\n' in n['visible_label']
                for n in current_map['nodes'])
            refresh_category_policy = (semantic_source and not semantic_current) or not category_current
        if current_row and not force and not refresh_category_policy:
            # The current read verified the source guard. Month capture only
            # needs a saved artifact; the second guarded read below still
            # rejects a current map that changed during this request.
            if watashi_map_plan_allowed(tier):
                await _capture_owned_month(owner)
            rid = current_row['id']
        else:
            snapshot = await _rpc('analysis_cumulative_source_snapshot', {'p_user_id': owner})
            if paid_only and not watashi_map_plan_allowed(snapshot['tier']):
                return _response(None, monthly=monthly, tier=snapshot['tier'])
            if not re.fullmatch(r'analysis-db-cumulative-v1:[0-9a-f]{64}', snapshot['guard']):
                raise HTTPException(503, 'analysis_saved_source_unavailable')
            per_phase = False
            survivor = None
            try:
                if semantic_source:
                    from analysis_semantic_map import prepare_semantic_map, SemanticMapNoMaterial
                    if targets := await _answer_decisions(owner, snapshot):
                        snapshot = dict(snapshot, decision_targets=targets)
                    fresh_snapshot = snapshot
                    snapshot = await resume_map_history_snapshot(model_source, snapshot)
                    try:
                        from analysis_model_source import analysis_model_prompt_version, analysis_model_primary_structure_reading
                        version = analysis_model_primary_structure_reading(model_source)
                        prepare = partial(prepare_semantic_map, owner,
                            prompt_version=analysis_model_prompt_version(model_source),
                            primary_structures=version, recover_witnessed_structures=(
                                version == 'karen.v3' and analysis_premium_structure_relations_enabled()))
                        prepared = await asyncio.to_thread(prepare, snapshot)
                        if snapshot is not fresh_snapshot and not map_history_can_resume(model_source, prepared):
                            snapshot = reject_map_history_window(fresh_snapshot)
                            prepared = await asyncio.to_thread(prepare, snapshot)
                    except SemanticMapNoMaterial as excluded:
                        artifact, coverage = None, _checked_coverage(excluded.coverage)
                    else:
                        if (current_row is None and not monthly and watashi_map_plan_allowed(tier)
                                and snapshot is fresh_snapshot and version == 'karen.v3'):
                            from cocolon_meaning_experience_engine.cores.analysis.reply_anchors import (
                                reply_without_reason_and_event, unexplained_pair, unreasoned_personal_reply,
                            )
                            if (paid_only and not declined_saved
                                    and (unexplained_pair(prepared) or unreasoned_personal_reply(prepared)
                                         or reply_without_reason_and_event(prepared))
                                    and analysis_primary_structure_reading_mode() == 'free_plus.v1'):
                                prior = await read_maps(owner, retained=True, retained_latest_only=True)
                                if tier != prior['subscription_tier'] or tier != snapshot['tier']:
                                    raise HTTPException(409, 'analysis_source_changed')
                                if not prior['items'] and not prior.get('prior_disproven') and not prior.get('withheld'):
                                    await check_map_job_owner()
                                    return dict(_response(None, tier=tier), reason='insufficient_input',
                                                skip_reason=INSUFFICIENT_MAP_INPUT, _shortfall_guard=snapshot['guard'])
                            withdrawn = await _retracted_reply_map(model_source, prepared, owner, snapshot, tier)
                            if isinstance(withdrawn, _SurvivingReply):
                                survivor = withdrawn
                            elif withdrawn is not None:
                                return withdrawn
                        acquire = partial(_read_current_history_map, model_source, prepared,
                                          current_row=current_row, monthly=monthly, tier=tier)
                        per_phase = not survivor and await _v24_history_uses_per_phase(model_source, prepared)
                        if survivor:
                            artifact, coverage = survivor.result
                        elif not per_phase and map_history_has_split_progress(model_source, prepared):
                            # This fitting parent overflowed in a later direct phase
                            # on a previous attempt. Start with its verified split,
                            # even if the first leaf was rate limited before admission.
                            per_phase = True
                            artifact, coverage = await acquire(per_phase=per_phase, split_fitting_parent=True)
                        else:
                            try:
                                artifact, coverage = await acquire(per_phase=per_phase)
                            except AnalysisDirectHistoryPromptTooLarge:
                                # Retry exactly once using the existing full-history
                                # route, before any artifact is saved or notified.
                                await check_map_job_owner()
                                per_phase = True
                                artifact, coverage = await acquire(per_phase=per_phase, split_fitting_parent=True)
                elif model_source is None:
                    artifact, coverage = await asyncio.to_thread(build_cumulative_map, owner, snapshot)
                else:
                    from dataclasses import replace
                    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
                        AnalysisModelQuotedParentUnitsResponse, require,
                        require_analysis_model_observed_scope)
                    from analysis_model_source import analysis_model_prompt_version
                    prepared = prepare_cumulative_category_units(owner, snapshot,
                        prompt_version=analysis_model_prompt_version(model_source))
                    require_analysis_model_observed_scope(prepared.request)
                    response = await _model_response(model_source, prepared)
                    require(type(response) is AnalysisModelQuotedParentUnitsResponse,
                        'analysis_quoted_parent_units_response_invalid')
                    artifact, coverage = await asyncio.to_thread(build_cumulative_map, owner, snapshot,
                        model_input=replace(prepared, response=response))
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                import logging
                locations = []
                trace = exc.__traceback__
                while trace is not None:
                    locations.append(f'{trace.tb_frame.f_code.co_name}:{trace.tb_lineno}')
                    trace = trace.tb_next
                logging.getLogger(__name__).warning('analysis_saved_source_rejected type=%s stage=%s',
                    type(exc).__name__, '>'.join(locations))
                raise HTTPException(422, 'analysis_saved_source_unavailable') from None
            if artifact is None:
                analysis_unavailable = semantic_source and analysis_primary_structure_reading_mode() == 'free_plus.v1'
                return _response(current_row if analysis_unavailable and not monthly else None, monthly=monthly, coverage=coverage,
                                 tier=tier, analysis_unavailable=analysis_unavailable)
            if model_source is not None:
                _require_model_write_active()
                from analysis_model_source import require_current_analysis_model_source
                try:
                    require_current_analysis_model_source(model_source)
                except RuntimeError:
                    raise HTTPException(503, 'analysis_model_source_unavailable') from None
            expected_id = None
            prefer_existing = False
            joins_quoted_scenes = False
            # Revalidate the same comparison and ordering proofs after an upgrade.
            # Never use the previous display text as a new user record.
            if semantic_source and watashi_map_plan_allowed(tier) and version == 'karen.v3':
                from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import (
                    DisprovenPriorStructures, reconcile_admitted_structure_order,
                )
                previous = current_row
                previous_disproven = False
                prefer_existing = current_row is None
                axes, proof = None, None
                if previous is None:
                    prior = await read_maps(owner, retained=True, retained_latest_only=True)
                    if prior['subscription_tier'] != tier:
                        raise HTTPException(409, 'analysis_source_changed')
                    previous = prior['items'][0] if prior['items'] else None
                    previous_disproven = prior.get('prior_disproven', False)
                if previous is not None:
                    try:
                        axes, proof = await _previous_plus_axes(owner, previous)
                    except HTTPException as error:
                        if error.status_code >= 500 and paid_only and not await has_watashi_map_plan(owner):
                            return _response(None, monthly=monthly, tier='free')
                        raise
                if survivor:
                    if (not previous_disproven or not previous or previous['id'] != survivor.prior_id
                            or proof != survivor.prior_proofs or not axes or len(axes) != len(proof)
                            or len(survivor.kept) != len(axes) - 1):
                        raise HTTPException(409, 'analysis_source_changed')
                    axes = [axes[i] for i in survivor.kept]
                    proof = [proof[i] for i in survivor.kept]
                # An explicit same-source refresh can expand a literal
                # excerpt only when the comparison keeps every scene.
                if force and current_row and not monthly:
                    joins_quoted_scenes = _joins_quoted_activity_scenes(artifact, axes, proof)
                artifact = await asyncio.to_thread(reconcile_admitted_structure_order, artifact,
                                                   [] if joins_quoted_scenes else axes,
                                                   [] if joins_quoted_scenes else proof, prepared=prepared)
                if isinstance(artifact, DisprovenPriorStructures):
                    if monthly or current_row is not None:
                        return _unaccepted_plus_refresh(current_row, monthly=monthly, coverage=coverage, tier=tier)
                    await check_map_job_owner()
                    recorded = await _rpc('analysis_cumulative_mark_prior_disproven',
                        dict(p_user_id=owner, p_guard=snapshot['guard'], p_prior_id=previous['id'],
                             p_source_refs=list(artifact.record_refs)))
                    if recorded is not True:
                        raise HTTPException(409, 'analysis_source_changed')
                    return _disproven_map_response(tier=tier, coverage=coverage)
                if artifact is None:
                    if paid_only and not await has_watashi_map_plan(owner):
                        return _response(None, monthly=monthly, tier='free')
                    if previous_disproven and not monthly:
                        return _disproven_map_response(tier=tier, coverage=coverage)
                    return _unaccepted_plus_refresh(previous, monthly=monthly, coverage=coverage, tier=tier)
                coverage = _checked_coverage(json.loads(artifact.graph.coverage_json))
                if proof is not None and current_row is not None:
                    expected_id = current_row['id']
            projection = artifact.safe_projection(authenticated_owner_scope=owner)
            text = artifact.safe_text_projection(authenticated_owner_scope=owner)['text']
            private = artifact.private_evidence() if semantic_source else private_storage_evidence(artifact)
            private['coverage'] = coverage
            private['source_record_refs'] = [s['original']['id'] for s in snapshot['members']]
            artifact_id = str(UUID(artifact.artifact_id[9:]))
            _checked_projection(projection, artifact_id)
            explicit_axes = projection.get('overview', {}).get('primary_structures')
            if (explicit_axes == [] or (semantic_source and analysis_primary_structure_reading_mode() == 'free_plus.v1'
                    and not _plan_structures(projection))):
                return _response(None if monthly else current_row, monthly=monthly, coverage=coverage, tier=tier,
                                 analysis_unavailable=True)
            if per_phase:
                await check_map_job_owner()
                _require_model_write_active()
            # Preserve a same-source map on a limited recovery. A verified
            # cross-record improvement can replace a map of isolated scenes on either paid plan.
            review = private['graph'].get('meaning_review', {}) if semantic_source else {}
            bounded_scene = any(review.get(key) for key in (
                'witnessed_request_acceptance', 'witnessed_portion_order', 'original_scoped_commitment_roots',
                'original_assignment_contrast_roots', 'original_choice_group_roots',
                'original_ordinary_structure_roots'))
            improves_saved_scenes = bool(watashi_map_plan_allowed(tier) and force and current_row and not monthly
                and _adds_proven_map_comparison(current_row['content_json']['watashiMap'], projection,
                                                review.get('original_ordinary_structure_roots', ())))
            improves_saved_scenes = improves_saved_scenes or joins_quoted_scenes
            if improves_saved_scenes:
                expected_id = current_row['id']
            if paid_only and not await has_watashi_map_plan(owner):
                return _response(None, monthly=monthly, tier='free')
            commit = dict(p_user_id=owner, p_guard=snapshot['guard'],
                p_artifact_id=artifact.artifact_id, p_private_evidence=private, p_projection=projection,
                p_text=text, p_start=snapshot['period_start'], p_end=snapshot['period_end'],
                p_force=(force or refresh_category_policy) and not prefer_existing
                and (not bounded_scene or improves_saved_scenes),
                **({'p_existing_id': expected_id} if expected_id is not None else {}))
            try:
                rid = await _rpc('analysis_cumulative_commit', commit)
            except HTTPException as error:
                if error.status_code != 503 or not semantic_source or monthly:
                    raise
                # The write may have finished even though its acknowledgment
                # was lost. An exact current read can confirm it without a rewrite.
                unconfirmed_commit = error
                rid = artifact_id
            refreshed = rid == artifact_id
        # An ID lookup can select a monthly capture of the same artifact.
        # Read the current slot again before confirming a current refresh.
        checked = await read_maps(owner, history=monthly, month=this_month if monthly else None, limit=1,
                                  **branch_view)
        tier = checked.get('subscription_tier', 'free')
        if paid_only and not watashi_map_plan_allowed(tier):
            return _response(None, monthly=monthly, tier=tier)
        row = checked['items'][0] if checked['items'] else None
        if not row or (not monthly and row['id'] != rid):
            if unconfirmed_commit is not None:
                raise unconfirmed_commit
            raise HTTPException(409, 'analysis_source_changed')
        if refreshed and row['id'] == str(UUID(artifact.artifact_id[9:])):
            if semantic_source and per_phase and not monthly:
                confirm_map_append_leaves(model_source, owner, snapshot['guard'], tier)
            await _queue_map_update_notification(owner, row)
    return _response(row, refreshed=refreshed, monthly=monthly, coverage=coverage, tier=tier,
                     analysis_unavailable=declined_saved and row is None)


async def _queue_map_update_notification(owner, row):
    """Best-effort reservation after the new map passed its saved-source guard."""
    try:
        from fcm_push_queue import enqueue_single_user_push_notification
        await enqueue_single_user_push_notification(
            user_id=owner, title='Emlis', body='わたしマップが更新されました',
            event_type='watashi_map_updated',
            job_key_prefix='watashi_map_updated:' + row['id'],
            data=dict(type='watashi_map_updated', target='watashi_map', screen='Analysis', user_id=owner,
                report_id=row['id'], version_key=row['content_json']['watashiMap']['projection_of']),
            priority=60, only_if_absent=True)
    except Exception:
        # A notification outage must not turn the already saved map into a
        # failed analysis. This reservation is best effort, not an outbox.
        import logging
        logging.getLogger(__name__).warning('Watashi map completion push reservation failed')


def _response(row, *, refreshed=False, monthly=False, coverage=None, tier, analysis_unavailable=False):
    scoped = False
    continuation = map_continuation_fields(row) if row and watashi_map_plan_allowed(tier) else {}
    if row:
        row, scoped = map_report_for_plan(row, tier)
    insufficient = row is None and coverage is not None and coverage['source_count'] > 0
    payload = dict(status='ok', refreshed=refreshed, reason='saved' if refreshed else ('up_to_date' if row else ('insufficient_input' if insufficient else 'no_visible_content')),
        report_mode='standard', period='all', period_start=row['period_start'] if row else None,
        period_end=row['period_end'] if row else None, generated_at=row['generated_at'] if row else None,
        latest_generated_at=row['generated_at'] if row else None, title=row['title'] if row else None,
        content_text=row['content_text'] if row else None, meta=row['content_json']['watashiMap'] if row else None,
        map_context=row['content_json']['map_context'] if row else coverage,
        report_id=row['id'] if row else None, snapshot_month=row['snapshot_month'] if row else None,
        captured_at=row['captured_at'] if row else None, source_profile=PROFILE,
        has_visible_content=bool(row), skip_reason=None if row else (INSUFFICIENT_MAP_INPUT if insufficient else 'analysis_saved_map_unavailable'),
        history_saved=bool(row) if monthly else False, map_subscription_tier=tier,
        **({'_map_plan_projected': True} if scoped else {}))
    if row and row.get('_map_structure_relations'):
        payload['_map_structure_relations'] = row['_map_structure_relations']
    if scoped:
        payload.update(continuation)
    if analysis_unavailable:
        payload.update(reason=NO_ACCEPTED_MAP_STRUCTURE, refresh_status='failed')
        if not row:
            payload['skip_reason'] = NO_ACCEPTED_MAP_STRUCTURE
    return payload


def _disproven_map_response(*, tier, coverage=None):
    return dict(_response(None, coverage=coverage, tier=tier),
                reason='insufficient_input', skip_reason=INSUFFICIENT_MAP_INPUT, refresh_status='failed')


async def map_status(user_id, *, retained_read=False):
    result = await read_maps(user_id, limit=1)
    tier = result['subscription_tier']
    if not watashi_map_plan_allowed(tier):
        return dict(has_visible_content=False, map_subscription_tier=tier)
    row = result['items'][0] if result['items'] else None
    try:
        refresh_status = await map_refresh_status(user_id, include_analysis_outcome=True)
    except Exception:
        # A queue outage must not hide a valid, separately authorized map.
        import logging
        logging.getLogger(__name__).warning('Analysis refresh status read failed')
        refresh_status = 'failed'
    retained = False
    disproven = False
    confirmed_no_structure = refresh_status == NO_ACCEPTED_MAP_STRUCTURE or result.get('withheld', False)
    if row is None:
        previous = await _retained_map(user_id, result['subscription_tier'],
            retained_read=retained_read, confirmed_no_structure=confirmed_no_structure)
        if previous:
            if not watashi_map_plan_allowed(previous['subscription_tier']):
                return dict(has_visible_content=False, map_subscription_tier=previous['subscription_tier'])
            result = previous
            disproven = previous.get('prior_disproven', False)
            if not disproven:
                row = previous['items'][0]
                retained = True
    analysis_unavailable = row is None and (confirmed_no_structure or disproven)
    skip_reason = PREVIOUS_MAP_RETAINED if retained else None
    if row is None:
        skip_reason = NO_ACCEPTED_MAP_STRUCTURE if analysis_unavailable else 'analysis_saved_map_unavailable'
        if disproven:
            skip_reason = INSUFFICIENT_MAP_INPUT
    capacity_exceeded = refresh_status == MAP_HISTORY_CAPACITY_EXCEEDED
    if refresh_status == NO_ACCEPTED_MAP_STRUCTURE:
        refresh_status = 'failed' if row is None else None
    elif capacity_exceeded or (analysis_unavailable and refresh_status is None):
        refresh_status = 'failed'
    return dict(version_key=row['content_json']['watashiMap']['projection_of'] if row else None,
        generated_at=row['generated_at'] if row else None, saved_report_mode='standard' if row else None,
        has_visible_content=bool(row), skip_reason=skip_reason,
        refresh_status=refresh_status,
        map_subscription_tier=result.get('subscription_tier', 'free'),
        **({'refresh_failure_reason': MAP_HISTORY_CAPACITY_EXCEEDED} if capacity_exceeded else {}))


def _map_refresh_queue_enabled():
    return (observed_mode() == 'development' and
        os.getenv('ASTOR_WORKER_QUEUE_ENABLED', 'false').strip().lower() in {'1', 'true', 'yes', 'y', 'on'})


async def _new_map_material_after(owner, end, *, started_at=None):
    """Recover a missed enqueue on a paid view. Never load a memo or an answer.

    A saved input can outlive its background enqueue. A failed analysis only
    describes the inputs available to that attempt. Check strictly later rows,
    bounded by the same UTC convention as the cumulative snapshot. The worker
    still verifies the full, current snapshot and all admission rules.
    """
    from datetime import datetime, timezone
    from supabase_client import sb_get

    def stamp(raw, *, naive_utc=False):
        if not isinstance(raw, str):
            return None
        try:
            when = datetime.fromisoformat(raw[:-1] + '+00:00' if raw.endswith('Z') else raw)
            if when.tzinfo is None:
                return when.replace(tzinfo=timezone.utc) if naive_utc else None
            return when.astimezone(timezone.utc)
        except (ValueError, OverflowError):
            return None

    after = stamp(end)
    until = datetime.now(timezone.utc)
    if after is None or after >= until:
        return False
    # A save can succeed after the worker has read its input, while the
    # separate "dirty" signal fails. Looking only after the failure would
    # permanently lose that save. The claim bounds the earliest snapshot.
    # A subsequent attempt has a later claim and cannot loop on this input.
    began = stamp(started_at)
    if began is not None and began < after:
        after = began

    async def changed(table, clock, *, thread_correction=False):
        via_thread = table == 'emlis_thread_events'
        naive = table == 'emotions'
        owner_key = 'emlis_input_threads.user_id' if via_thread else 'user_id'
        identity = ('emlis_input_threads!emlis_thread_events_thread_id_fkey!inner(user_id)'
                    if via_thread else 'user_id')
        start, stop = (t.replace(tzinfo=None).isoformat() if naive else t.isoformat() for t in (after, until))
        params = {'select': clock + ',' + identity, owner_key: 'eq.' + owner, 'limit': '1',
                  'and': f'({clock}.gt.{start},{clock}.lt.{stop})'}
        if via_thread:
            # Only saved interpretation corrections belong to the map.
            # A retry, a skip or any other thread operation adds no answer.
            if thread_correction:
                params['kind'] = 'eq.OPERATION'
                params['payload->>stage'] = 'eq.INTERPRETATION_CORRECTION'
            else:
                params['kind'] = 'eq.ANSWER'
        try:
            reply = await sb_get('/rest/v1/' + table, params=params, timeout=2.0, read_retry_count=0)
            rows = reply.json() if reply.status_code == 200 else None
            if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
                return False
            user = rows[0].get('emlis_input_threads') if via_thread else rows[0]
            when = stamp(rows[0].get(clock), naive_utc=naive)
            return isinstance(user, dict) and user.get('user_id') == owner and when is not None and after < when < until
        except (ValueError, httpx.HTTPError, TimeoutError):
            return False

    return any(await asyncio.gather(changed('emotions', 'created_at'),
                                    changed('deep_insight_questions', 'answered_at'),
                                    changed('emlis_thread_events', 'recorded_at'),
                                    changed('emlis_thread_events', 'recorded_at', thread_correction=True),
                                    changed('analysis_map_interpretation_corrections', 'recorded_at')))


async def map_refresh_status(user_id, *, for_automatic_refresh=False, include_analysis_outcome=False):
    """Read only the authenticated owner's existing refresh-job state."""
    owner = _owner(user_id)
    if not _map_refresh_queue_enabled():
        return None
    from astor_job_queue import JOBS_TABLE
    from supabase_client import sb_get
    include_reason = for_automatic_refresh or include_analysis_outcome
    response = await sb_get(f'/rest/v1/{JOBS_TABLE}', params={
        'select': ('status,job_type,last_error,started_at,finished_at' if for_automatic_refresh else
                   'status,job_type,last_error' if include_reason else 'status,job_type'),
        'user_id': 'eq.' + owner,
        'job_key': 'eq.myprofile_latest_refresh:' + owner, 'limit': '1'}, timeout=3.0)
    if response.status_code != 200:
        raise HTTPException(503, 'analysis_refresh_status_unavailable')
    try:
        rows = response.json()
        if type(rows) is not list or len(rows) > 1 or (rows and type(rows[0]) is not dict):
            raise ValueError
        row = rows[0] if rows else None
        if row and row.get('job_type') == 'myprofile_latest_refresh_v1':
            status = row.get('status')
            if status == 'failed':
                reason = row.get('last_error')
                if include_analysis_outcome and reason in (NO_ACCEPTED_MAP_STRUCTURE, MAP_HISTORY_CAPACITY_EXCEEDED):
                    return reason
                if for_automatic_refresh:
                    if reason not in (NO_ACCEPTED_MAP_STRUCTURE, MAP_HISTORY_CAPACITY_EXCEEDED):
                        return None
                    # A capacity decision also belongs to one snapshot. After
                    # a change during Free, the paid view can be the first
                    # opportunity to request a fresh, fully bounded check.
                    if await _new_map_material_after(owner, row.get('finished_at'), started_at=row.get('started_at')):
                        return None
            if status in {'queued', 'running', 'failed'}:
                return status
        return None
    except (ValueError, TypeError, KeyError):
        raise HTTPException(503, 'analysis_refresh_status_unavailable') from None


async def request_map_refresh(user_id, *, force=False, trigger='map_view', requested_at=None,
                              debounce_seconds=20):
    """Queue an existing ASTOR refresh without acquiring a model response here.

    Saved-current and pending-job reads prevent ordinary screen polling from
    resetting the job's debounce or replacing an explicit forced update.
    """
    owner = _owner(user_id)
    if not _map_refresh_queue_enabled():
        return None
    from astor_job_queue import MAP_MATERIAL_CHANGE_TRIGGERS, enqueue_job
    if trigger not in {'map_view', 'manual', 'emotion_submit', 'deep_insight_answer'} | MAP_MATERIAL_CHANGE_TRIGGERS:
        raise ValueError('analysis_refresh_trigger_invalid')
    automatic_refresh = not force and trigger == 'map_view'
    declined_fallback = False
    current = await read_maps(owner, limit=1, metadata_only=True)
    if not watashi_map_plan_allowed(current['subscription_tier']):
        return None
    if not force:
        if current['items']:
            return await map_refresh_status(owner)
        declined_fallback = current.get('withheld', False)
    status = (await map_refresh_status(owner, for_automatic_refresh=True) if automatic_refresh and not declined_fallback
              else await map_refresh_status(owner))
    if not force and trigger in {'map_view', 'manual'} and status in {'queued', 'running'}:
        return status
    if automatic_refresh and (declined_fallback or status == 'failed'):
        return 'failed'
    from datetime import datetime, timezone
    await enqueue_job(job_key='myprofile_latest_refresh:' + owner,
        job_type='myprofile_latest_refresh_v1', user_id=owner,
        payload=dict(trigger=trigger, force=bool(force), requested_at=requested_at or
            datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')),
        debounce_seconds=debounce_seconds, priority=50)
    return status if status == 'running' else 'queued'


async def map_history(user_id, *, limit=60, offset=0):
    result = await read_maps(user_id, history=True, limit=min(limit + 1, 200), offset=offset, metadata_only=True)
    tier = result['subscription_tier']
    rows = result['items'] if watashi_map_plan_allowed(tier) else []
    has_more = len(rows) > limit
    if limit == 200 and len(rows) == limit:
        has_more = bool((await read_maps(user_id, history=True, limit=1, offset=offset + limit, metadata_only=True))['items'])
    return dict(status='ok', items=[{k: v for k, v in r.items() if k not in {'content_text', 'content_json'}}
        for r in rows[:limit]], limit=limit, offset=offset, has_more=has_more,
        next_offset=offset + limit if has_more else None, subscription_tier=tier)


async def map_evidence(user_id, report_id, node, *, month=None):
    if not re.fullmatch(r'n[1-9][0-9]*', node):
        raise HTTPException(400, 'analysis_node_invalid')
    result = await read_maps(user_id, report_id=report_id, month=month, limit=1)
    require_watashi_map_plan(result['subscription_tier'])
    if not result['items']:
        raise HTTPException(404, 'analysis_report_unavailable')
    graph = result['items'][0]['content_json']['watashiMap']
    view = map_projection_for_plan(graph, result['subscription_tier'])
    if view is not None:
        if node not in view[0]['accessibility_linear_order']:
            raise HTTPException(404, 'analysis_report_unavailable')
        return {'items': []}
    raw = await _rpc('analysis_cumulative_evidence', dict(p_user_id=_owner(user_id),
        p_id=_owner(report_id), p_node=node, p_month=_month(month)))
    try:
        return {'items': await asyncio.to_thread(_project_evidence, _owner(user_id), raw)}
    except (ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(409, 'analysis_evidence_source_changed') from None


def _project_evidence(owner, raw):
    from astor_material_snapshots import _analysis_saved_member
    from cocolon_meaning_experience_engine.cores.analysis.source_adapter import (
        DEEP_INSIGHT_ANSWER_ROLE, commitment, _time, AnalysisObservedMapRequest,
        freeze_analysis_sources, source_field_text)
    correction_evidence = []
    if raw.get('map_corrections'):
        from cocolon_meaning_experience_engine.cores.analysis.map_interpretation_correction import qualify_map_correction
        for pair in raw['map_corrections']:
            saved = pair['saved']
            source = qualify_map_correction(owner, saved['source'], allow_stale=True)
            current = qualify_map_correction(owner, pair['current'], allow_stale=True)
            if (current != source or saved['source_envelope_id'] != source.envelope.envelope_id
                    or saved['evidence'] != asdict(source.evidence)
                    or saved['cohort_refs'] != list(source.cohort_refs)):
                raise ValueError('analysis_map_correction_evidence_changed')
            target = source.target_context
            correction_evidence.append((source.cohort_refs, dict(
                correction_id=source.correction_id, text=source.explanation,
                recorded_at=source.recorded_at, target_artifact_ref=target['artifact_ref'],
                target_kind=target['kind'], target_ref=target['ref'],
                version_state='CURRENT' if pair['current']['source_state'] == 'ACTIVE'
                    else 'EDITED_SINCE_ANALYSIS')))
    items = []
    for row in raw['items']:
        original = row['original']
        corrections = [value for refs, value in correction_evidence if original['id'] in refs]
        extra = ({'map_corrections': corrections,
            **({'evidence_scope': 'MAP_CORRECTION_CONTEXT'} if not row['expected_envelopes'] else {})}
            if corrections else {})
        if 'deep_insight' in row:
            member, _ = _analysis_saved_member(dict(row, tier=raw['tier'], now=raw['now']),
                owner=owner, input_id=original['id'], tier=raw['tier'],
                start=_time(original['created_at']), end=_time(raw['now']), cumulative=True)
            frozen = freeze_analysis_sources(AnalysisObservedMapRequest('analysis-evidence-'+uuid4().hex,
                owner, _time(original['created_at']).isoformat(), raw['now'], (member,)))
            source, = frozen.sources
            if source.envelope.source_role != DEEP_INSIGHT_ANSWER_ROLE:
                raise ValueError('analysis_deep_insight_binding_invalid')
            answer = source_field_text(source, 'memo')
            unchanged = (commitment(original) == row['analyzed_version']
                and set(row['expected_envelopes']) <= {source.envelope.envelope_id})
            items.append(dict(id=original['id'], created_at=original['created_at'],
                memo=answer, memo_action='', answers=[],
                deep_insight=dict(question_text=member.deep_insight.question_text, answer_text=answer),
                version_state='CURRENT' if unchanged else 'EDITED_SINCE_ANALYSIS', **extra))
            continue
        if commitment(original) != row['analyzed_version']:
            items.append(dict(id=original['id'], created_at=original['created_at'],
                memo=original['memo'], memo_action=original['memo_action'], answers=[],
                version_state='EDITED_SINCE_ANALYSIS', **extra))
            continue
        member, _ = _analysis_saved_member(dict(row, tier=raw['tier'], now=raw['now']),
            owner=owner, input_id=original['id'], tier=raw['tier'],
            start=_time(original['created_at'], saved_utc=True), end=_time(raw['now']), cumulative=True)
        sources = freeze_analysis_sources(AnalysisObservedMapRequest('analysis-evidence-'+uuid4().hex,
            owner, _time(original['created_at'], saved_utc=True).isoformat(), raw['now'], (member,))).sources
        envelopes = {s.envelope.envelope_id for s in sources}
        unchanged = commitment(original) == row['analyzed_version'] and set(row['expected_envelopes']) <= envelopes
        answers = [source_field_text(s, 'memo') for s in sources
            if s.envelope.source_role in {'SUPPLEMENTAL_ANSWER', 'USER_INTERPRETATION_CORRECTION'}
            and s.envelope.envelope_id in row['expected_envelopes']]
        items.append(dict(id=original['id'], created_at=original['created_at'],
            memo=original['memo'], memo_action=original['memo_action'],
            answers=answers, version_state='CURRENT' if unchanged else 'EDITED_SINCE_ANALYSIS', **extra))
    return items



