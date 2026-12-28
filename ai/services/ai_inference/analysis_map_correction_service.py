"""Owner-bound saved-map corrections and the existing background refresh.

The atomic SQL owner binds a displayed artifact and its current source cohort.
Reads never generate or enqueue work. A confirmed save schedules the existing
map queue; a lost write ACK is resolved once by key, without repeating a write.
"""
from __future__ import annotations

import re
from uuid import UUID

from fastapi import HTTPException

import analysis_observed_service as observed
from user_text import has_user_text
from cocolon_meaning_experience_engine.cores.analysis.map_interpretation_correction import (
    checked_map_correction, checked_target_selector, map_correction_target_field,
)

RESPONSE_SCHEMA = 'cocolon.analysis.map_correction.response.v1'


def _owner(value):
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(404, 'analysis_report_unavailable') from None


def _key(value):
    if type(value) is not str or not value.strip() or len(value) > 128:
        raise HTTPException(422, 'analysis_map_correction_key_invalid')
    return value


def _command(value):
    if type(value) is not dict or set(value) != {'artifact_ref', 'kind', 'ref', 'field',
            'target_text', 'explanation', 'idempotency_key'}:
        raise HTTPException(422, 'analysis_map_correction_invalid')
    try:
        if (type(value['artifact_ref']) is not str or not re.fullmatch(
                r'artifact:[0-9a-f]{32}@[1-9][0-9]*', value['artifact_ref'])
                or any(type(value[key]) is not str or not has_user_text(value[key])
                    or len(value[key]) > 2000 for key in ('target_text', 'explanation'))):
            raise ValueError
        checked_target_selector(value['kind'], value['ref'], value['field'])
        _key(value['idempotency_key'])
    except ValueError:
        raise HTTPException(422, 'analysis_map_correction_invalid') from None
    # A disagreement is valid in its own right. Never require a replacement
    # explanation or infer a positive fact from the rejection.
    return value


def _row(owner, value):
    try:
        return checked_map_correction(owner, value)
    except (ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(503, 'analysis_map_correction_saved_source_invalid') from None


def _matches(row, command):
    target = row['target_context']
    return (all(target[key] == command[key] for key in (
        'artifact_ref', 'kind', 'ref', 'field', 'target_text'))
        and row['explanation']['text'] == command['explanation'])


def _response(row, refresh_status=None):
    target = row['target_context']
    return dict(schema_version=RESPONSE_SCHEMA, correction_id=row['correction_id'],
        **{key: target[key] for key in ('artifact_ref', 'kind', 'ref', 'field', 'target_text')},
        explanation=row['explanation']['text'], recorded_at=row['recorded_at'],
        source_state=row['source_state'], refresh_status=refresh_status)


async def read_map_correction(user_id, *, idempotency_key):
    owner, key = _owner(user_id), _key(idempotency_key)
    row = _row(owner, await observed._rpc('analysis_map_correction_read',
        dict(p_user_id=owner, p_key=key)))
    from analysis_cumulative_service import map_refresh_status
    try:
        status = await map_refresh_status(owner)
    except Exception:
        status = 'failed'
    return _response(row, status)


async def _saved_submission(owner, command):
    """A saved retry is safe even after its target leaves the visible scope."""
    return _row(owner, await observed._rpc('analysis_map_correction_read', dict(
        p_user_id=owner, p_key=command['idempotency_key'])))


async def _submit_visible_target(owner, command):
    from analysis_cumulative_service import _plan_structures, map_report_for_plan, read_maps, require_watashi_map_plan
    from health_consent_guard import ConsentRequired, ConsentUnavailable, require_bound_consent

    # Looking up a report by ID can return a monthly snapshot. Only the
    # current, non-retained map is a valid new target. SQL repeats this check
    # under the owner lock, including a same-source forced rebuild.
    saved = await read_maps(owner, limit=1, include_branches=True, include_overflow='items.v1')
    tier = saved['subscription_tier']
    require_watashi_map_plan(tier)
    # Old graphs without a plan-specific projection are still personal data.
    # Pin the same grant and tier for every write, including receipt recovery.
    try:
        receipt = await require_bound_consent(owner)
    except ConsentRequired:
        raise HTTPException(403, 'health_consent_required') from None
    except ConsentUnavailable:
        raise HTTPException(503, 'analysis_consent_unavailable') from None
    if not saved['items'] or saved['items'][0].get('_map_saved_continuation_unconfirmed'):
        return await _saved_submission(owner, command)
    # Match the current semantic.v3 read, including approved saved branches
    # and Premium labels derived from the report's witnessed relations.
    report = saved['items'][0]
    graph = report['content_json']['watashiMap']
    displayed, scoped = map_report_for_plan(report, tier)
    view = displayed['content_json']['watashiMap']
    if scoped and command['kind'] == 'structure' and report.get('id') and not report.get('snapshot_month'):
        from emlis_current_map_explanations import current_choice_view
        view = await current_choice_view(owner, report['id'], view, tier)
    try:
        if (command['kind'] == 'overview' and command['field'] != 'title' and scoped
                or command['kind'] == 'structure' and not scoped):
            raise ValueError
        selector = dict(artifact_ref=command['artifact_ref'], kind=command['kind'],
                        reference=command['ref'], field=command['field'])
        shown = map_correction_target_field(view, **selector, target_text=command['target_text'])
        # Plus and Premium may render a different explanation or shorter
        # figure label. Recompute that exact display server-side, then bind
        # both the displayed wording and its saved parent to the same slot.
        saved_text = None
        kind, key, ref = command['kind'], command['field'], command['ref']
        if scoped and shown == command['target_text']:
            if kind == 'structure':
                index = int(ref[1:]) - 1
                axis = graph['overview']['primary_structures'][index]
                # Legacy quotations can be filtered out on display. The RPC
                # uses the saved index, so equal titles cannot prove identity.
                if axis is not _plan_structures(graph)[index]:
                    raise ValueError
                saved_text = axis[key]
            elif (kind, key) in {('node', 'title'), ('edge', 'label')}:
                saved_text, = (item[key] for item in graph[kind + 's'] if item[kind + '_ref'] == ref)
        map_correction_target_field(graph, **selector, target_text=saved_text or command['target_text'])
    except ValueError:
        return await _saved_submission(owner, command)
    payload = dict(p_user_id=owner, p_visible_tier=tier, p_consent_version=receipt['version'],
                   p_consent_revision=receipt['revision'], **{'p_' + key: value for key, value in command.items()})
    if saved_text and saved_text != shown:
        payload['p_saved_field'] = saved_text
    try:
        return _row(owner, await observed._rpc('analysis_map_correction_submit', payload))
    except HTTPException as failure:
        if failure.status_code != 503:
            raise
        # Do not resend an uncertain command. A matching saved row confirms
        # admission; a missing/unreadable row leaves the original result unknown.
        try:
            return await _saved_submission(owner, command)
        except HTTPException:
            raise failure


async def submit_map_correction(user_id, command):
    if observed.observed_mode() != 'development':
        raise HTTPException(503, 'analysis_map_correction_read_only')
    owner, command = _owner(user_id), _command(command)
    row = await _submit_visible_target(owner, command)
    if not _matches(row, command):
        raise HTTPException(409, 'analysis_map_correction_idempotency_conflict')
    status = None
    if row['source_state'] == 'ACTIVE':
        from analysis_cumulative_service import read_maps, map_refresh_status, request_map_refresh
        try:
            if (await read_maps(owner, limit=1, metadata_only=True))['items']:
                status = await map_refresh_status(owner)
            else:
                status = await request_map_refresh(owner, force=True, trigger='manual',
                    requested_at=row['recorded_at'], debounce_seconds=0)
        except Exception:
            # Source save is confirmed independently of queue availability.
            # A later normal background ensure may resume the same source.
            status = 'failed'
    return _response(row, status)
