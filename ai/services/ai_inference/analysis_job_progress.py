"""Bind verified MAP progress to the claiming worker's task, if there is one."""
import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import re


class MapJobClaimChanged(Exception):
    """The claim or the queued input revision no longer matches."""


class MapJobClaimUnavailable(Exception):
    """The storage acknowledgement is missing or cannot be verified."""


_callbacks = ContextVar('analysis_map_job_callbacks', default=None)
_map_append_cache = {}
_MAP_APPEND_CACHE_OWNERS = 2
_MAP_APPEND_CACHE_BYTES = 2 * 1024 * 1024
_MAP_APPEND_CACHE_SECONDS = 1200


@dataclass(eq=False)
class MapHistoryProgress:
    """Accepted parts of one history generation, held until a retry."""

    source: object = field(default=None, repr=False)
    source_identity: tuple[str, str] | None = None
    snapshot_scope: tuple[str, str, str] | None = None
    period_end: str | None = None
    split_required: bool = False
    direct_phases: dict = field(default_factory=dict, repr=False)
    responses: dict = field(default_factory=dict, repr=False)
    restored: set = field(default_factory=set, repr=False)
    leaf_request_ref: str | None = None
    leaf_phases: dict = field(default_factory=dict, repr=False)
    merge_request_ref: str | None = None
    merge_phases: dict = field(default_factory=dict, repr=False)
    append_leaves: tuple = field(default=(), repr=False)

    @property
    def can_resume(self):
        return self.has_split_progress or bool(self.direct_phases)

    @property
    def has_split_progress(self):
        return self.split_required or bool(self.responses or self.leaf_phases or self.merge_phases)

    def clear_leaf(self):
        self.leaf_request_ref = None
        self.leaf_phases.clear()

    def clear_merge(self):
        self.merge_request_ref = None
        self.merge_phases.clear()


@contextmanager
def map_job_progress(progress, check, *, history=None, restore=None, save=None):
    token = _callbacks.set((progress, check, history, restore, save))
    try:
        yield
    finally:
        _callbacks.reset(token)


async def resume_map_history_snapshot(source, snapshot):
    """Reuse the admitted history's original upper bound on a valid retry."""
    callbacks = _callbacks.get()
    if callbacks is None or callbacks[2] is None:
        return snapshot
    history = callbacks[2]
    history.append_leaves = ()
    scope = snapshot['guard'], snapshot['tier'], snapshot['period_start']
    if history.can_resume and history.source is source and history.snapshot_scope == scope:
        # The source snapshot is fresh. Its moving analysis period, unlike the
        # read time used for source validation, forms part of the receipt identity.
        return dict(snapshot, period_end=history.period_end)
    history.responses.clear()
    history.restored.clear()
    history.direct_phases.clear()
    history.clear_leaf()
    history.clear_merge()
    history.split_required = False
    history.snapshot_scope, history.period_end = scope, snapshot['period_end']
    if callbacks[3] is not None:
        from analysis_model_source import analysis_history_resume_binding
        binding = analysis_history_resume_binding(source)
        if binding is not None:
            saved = await callbacks[3](scope, binding)
            if _restore_history(history, source, saved):
                return dict(snapshot, period_end=history.period_end)
    return snapshot


def _restore_history(history, source, saved):
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        AnalysisModelQuotedParentUnitsResponse)

    if not isinstance(saved, dict):
        return False
    end = saved.get('period_end')
    parent = saved.get('parent_ref')
    leaves = saved.get('leaves')
    if (not isinstance(end, str) or not isinstance(parent, str)
            or not re.fullmatch(r'analysis-semantic-request:[0-9a-f]{64}', parent)
            or not isinstance(leaves, dict) or not 1 <= len(leaves) <= 16):
        return False
    try:
        end_date = datetime.fromisoformat(end)
        if not datetime.fromisoformat(history.snapshot_scope[2]) < end_date <= datetime.fromisoformat(history.period_end):
            return False
    except (TypeError, ValueError):
        return False
    for ref, leaf in leaves.items():
        if not re.fullmatch(r'analysis-semantic-stage:[0-9a-f]{64}', ref) or not isinstance(leaf, dict):
            continue
        raw, raw_hash, messages_hash = (leaf.get(key) for key in ('raw', 'raw_sha256', 'messages_sha256'))
        if not all(isinstance(value, str) for value in (raw, raw_hash, messages_hash)):
            continue
        try:
            encoded = raw.encode('utf-8')
        except UnicodeError:
            continue
        if (len(encoded) > 65536 or sha256(encoded).hexdigest() != raw_hash
                or not re.fullmatch(r'[0-9a-f]{64}', messages_hash)):
            continue
        history.responses[ref] = AnalysisModelQuotedParentUnitsResponse(ref, messages_hash, raw_hash, 'stop', raw)
    if not history.responses:
        return False
    history.restored.update(history.responses)
    history.period_end = end
    history.source = source
    history.source_identity = history.snapshot_scope[0], parent
    return True


def _bound_map_history(source, parent):
    callbacks = _callbacks.get()
    if callbacks is None or callbacks[2] is None:
        return None
    history = callbacks[2]
    identity = parent.source_guard, parent.request_ref
    if history.source is not source or history.source_identity != identity:
        history.responses.clear()
        history.restored.clear()
        history.direct_phases.clear()
        history.clear_leaf()
        history.clear_merge()
        history.source, history.source_identity = source, identity
        history.split_required = False
    return history


def map_history_responses(source, parent):
    history = _bound_map_history(source, parent)
    return history.responses if history is not None else None


def _append_snapshot(parent):
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import semantic_map_hash

    snapshot = json.loads(parent.source_snapshot_json)
    as_of = datetime.fromisoformat(snapshot['period_end'])
    day = as_of.astimezone(timezone(timedelta(hours=9))).date()
    scope = day, semantic_map_hash({key: value for key, value in snapshot.items()
        if key not in {'members', 'guard', 'now', 'period_end'}})
    members = {}
    for member in snapshot['members']:
        context = member.get('context')
        # This evaluation timestamp moves when unchanged Emlis context is
        # reread. Its other visibility, source and supplement data must match.
        if isinstance(context, dict):
            member = dict(member, context={key: value for key, value in context.items() if key != 'now'})
        original = member['original']
        # A new response can replace the derived observation in the saved view.
        # An existing question, answer or correction must still match exactly.
        events = tuple((event['kind'], semantic_map_hash(event)) for event in member.get('events', ())
                       if event['kind'] != 'OBSERVATION')
        members[original['id']] = semantic_map_hash(original), semantic_map_hash(member), events
    return scope, as_of, members, parent.source_guard


def _drop_map_append_leaves(owner):
    previous = _map_append_cache.pop(owner, None)
    if previous is not None:
        previous[-1].cancel()


def prior_map_append_leaves(source, parent):
    """Look for same-owner leaves from the last confirmed compatible save."""
    from analysis_model_source import analysis_history_resume_binding
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import AnalysisSemanticMapInput

    if (not _map_append_cache or type(parent) is not AnalysisSemanticMapInput
            or _bound_map_history(source, parent) is None):
        return {}
    owner = parent.frozen.owner_scope
    previous = _map_append_cache.get(owner)
    if previous is None:
        return {}
    if len(parent.source_snapshot_json.encode('utf-8')) > _MAP_APPEND_CACHE_BYTES:
        _drop_map_append_leaves(owner)
        return {}
    binding, (scope, as_of, members, guard), leaves, _ = previous
    current_scope, current_as_of, current_members, current_guard = _append_snapshot(parent)
    if (binding != analysis_history_resume_binding(source) or scope != current_scope
            or tuple(current_members)[:len(members)] != tuple(members)):
        _drop_map_append_leaves(owner)
        return {}
    if as_of >= current_as_of or guard == current_guard:
        return {}
    answered_records = set()
    for record_ref, (original, member, events) in members.items():
        current_original, current_member, current_events = current_members[record_ref]
        if member == current_member:
            continue
        added_kinds = {kind for kind, _ in current_events[len(events):]}
        if (original != current_original or current_events[:len(events)] != events
                or 'ANSWER' not in added_kinds or not added_kinds <= {'QUESTION', 'ANSWER'}):
            _drop_map_append_leaves(owner)
            return {}
        answered_records.add(record_ref)
    if len(current_members) == len(members) and not answered_records:
        return {}
    return {refs: receipt for refs, receipt in leaves.items() if answered_records.isdisjoint(refs)}


def remember_map_append_leaves(source, parent, leaves):
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import AnalysisSemanticMapInput

    history = _bound_map_history(source, parent)
    if history is not None and type(parent) is AnalysisSemanticMapInput:
        history.append_leaves = parent, leaves


def confirm_map_append_leaves(source, owner, guard, tier):
    """Keep only bounded raw receipts read back through the normal save guard."""
    from analysis_model_source import analysis_history_resume_binding
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import AnalysisSemanticHistoryPriorLeaf

    callbacks = _callbacks.get()
    history = callbacks[2] if callbacks is not None else None
    if history is None or not history.append_leaves:
        return
    parent, receipts = history.append_leaves
    history.append_leaves = ()
    binding = analysis_history_resume_binding(source)
    if binding is None or history.source is not source or parent.frozen.owner_scope != owner or parent.source_guard != guard:
        return
    if tier != json.loads(parent.source_snapshot_json)['tier']:
        _drop_map_append_leaves(owner)
        return
    leaves = {stage.record_refs: receipt if type(receipt) is AnalysisSemanticHistoryPriorLeaf
              else AnalysisSemanticHistoryPriorLeaf(stage, receipt) for stage, receipt in receipts}
    parents = {id(leaf.stage.parent): leaf.stage.parent for leaf in leaves.values()}
    parents[id(parent)] = parent
    byte_count = sum(sum(len(value.encode('utf-8')) for value in
        (item.source_snapshot_json, item.material_json, item.source_duties_json,
         item.map_correction_sources_json)) for item in parents.values())
    byte_count += sum(len(leaf.response.raw.encode('utf-8')) + len(leaf.stage.material_json.encode('utf-8'))
                      for leaf in leaves.values())
    previous = _map_append_cache.get(owner)
    loop = asyncio.get_running_loop()
    expires = loop.time() + _MAP_APPEND_CACHE_SECONDS
    carried = [(stage, receipt) for stage, receipt in receipts if type(receipt) is AnalysisSemanticHistoryPriorLeaf]
    if carried:
        if previous is None or any(previous[2].get(stage.record_refs) is not receipt for stage, receipt in carried):
            return
        expires = previous[-1].when()
    _drop_map_append_leaves(owner)
    if expires <= loop.time() or byte_count > _MAP_APPEND_CACHE_BYTES:
        return
    if len(_map_append_cache) >= _MAP_APPEND_CACHE_OWNERS:
        _drop_map_append_leaves(next(iter(_map_append_cache)))
    expiry = loop.call_at(expires, _drop_map_append_leaves, owner)
    _map_append_cache[owner] = binding, _append_snapshot(parent), leaves, expiry


def map_history_can_resume(source, parent):
    history = _bound_map_history(source, parent)
    return history is not None and history.can_resume


def map_history_has_split_progress(source, parent):
    history = _bound_map_history(source, parent)
    return history is not None and history.has_split_progress


def remember_map_history_split(source, parent):
    """Do not run the same overflowing direct prompt before a failed leaf retry."""
    history = _bound_map_history(source, parent)
    if history is not None:
        history.direct_phases.clear()
        history.split_required = True


def map_direct_phase_responses(source, prepared):
    """Keep admitted whole-history phases for a retry of the same worker request."""
    history = _bound_map_history(source, prepared)
    return history.direct_phases if history is not None else None


def map_leaf_phase_responses(source, prepared):
    """Hold only the unfinished leaf's phase receipts in the worker retry state."""
    history = _bound_map_history(source, prepared.parent)
    if history is None:
        return None
    if history.leaf_request_ref != prepared.request_ref:
        history.clear_leaf()
        history.leaf_request_ref = prepared.request_ref
    return history.leaf_phases


async def map_merge_phase_responses(source, prepared):
    """Recover admitted MERGE phases for this exact request and history window."""
    callbacks = _callbacks.get()
    history = callbacks[2] if callbacks is not None else None
    if (history is None or history.source is not source
            or history.source_identity != (prepared.source_guard, prepared.parent.request_ref)):
        return None
    if not history.responses:
        from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import AnalysisSemanticHistoryPriorLeaf

        # A new record with no admissible text can leave every LEAF unchanged.
        # Its already qualified carried leaves allow an in-process MERGE retry.
        # The existing SQL checkpoint still requires a leaf from this request.
        if not prepared.leaves or not all(type(receipt) is AnalysisSemanticHistoryPriorLeaf
                                          for _, receipt in prepared.leaves):
            return None
    if history.merge_request_ref != prepared.request_ref:
        history.clear_merge()
        history.merge_request_ref = prepared.request_ref
        if callbacks[3] is not None and history.restored:
            from analysis_model_source import analysis_history_resume_binding

            binding = analysis_history_resume_binding(source)
            if binding is not None:
                saved = await callbacks[3](history.snapshot_scope, binding,
                    p_period_end=history.period_end, p_parent_ref=prepared.parent.request_ref,
                    p_merge_ref=prepared.request_ref)
                _restore_merge_phases(history, saved)
    return history.merge_phases


def _restore_merge_phases(history, saved):
    if not isinstance(saved, dict):
        return
    for phase in ('PLAN', 'NODES', 'RELATIONS'):
        entry = saved.get(phase)
        if not isinstance(entry, dict):
            continue
        tokens, receipt = entry.get('tokens'), entry.get('receipt')
        if type(tokens) is not int or not isinstance(receipt, dict):
            continue
        completion = receipt.get('completion_tokens')
        raw = receipt.get('raw')
        if (type(completion) is not int or not 1 <= completion <= tokens
                or receipt.get('phase') != phase or receipt.get('finish_reason') != 'stop'
                or not isinstance(raw, str)):
            continue
        try:
            encoded = raw.encode('utf-8')
        except UnicodeError:
            continue
        if len(encoded) <= 65536 and sha256(encoded).hexdigest() == receipt.get('raw_sha256'):
            history.merge_phases[phase] = (tokens, receipt)


def map_history_response_restored(ref):
    callbacks = _callbacks.get()
    return callbacks is not None and callbacks[2] is not None and ref in callbacks[2].restored


def reject_map_history_window(snapshot):
    history = _callbacks.get()[2]
    history.period_end = snapshot['period_end']
    return snapshot


async def remember_map_history_response(source, parent, stage, response):
    callbacks = _callbacks.get()
    history = callbacks[2]
    if stage.request_ref in history.restored and history.responses.get(stage.request_ref) is response:
        return
    history.responses[stage.request_ref] = response
    history.restored.discard(stage.request_ref)
    if history.leaf_request_ref == stage.request_ref:
        history.clear_leaf()
    if callbacks[4] is None or history.snapshot_scope is None:
        return
    from analysis_model_source import analysis_history_resume_binding
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        AnalysisModelQuotedParentUnitsResponse)

    binding = analysis_history_resume_binding(source)
    if binding is not None and type(response) is AnalysisModelQuotedParentUnitsResponse:
        if len(response.raw.encode('utf-8')) <= 65536:
            await callbacks[4](history.snapshot_scope, binding,
                p_period_end=history.period_end, p_parent_ref=parent.request_ref, p_leaf_ref=stage.request_ref,
                p_receipt=dict(raw=response.raw, raw_sha256=response.raw_sha256,
                    messages_sha256=response.messages_sha256))


async def checkpoint_v24_phase(*, merge_phase=None):
    callbacks = _callbacks.get()
    if callbacks is not None:
        await callbacks[0]()
        history, save = callbacks[2], callbacks[4]
        # This callback follows actual model admission. Restoring a leaf and
        # checking its claim never reaches it.
        if (save is not None and history is not None and history.responses
                and history.snapshot_scope is not None):
            from analysis_model_source import analysis_history_resume_binding
            binding = analysis_history_resume_binding(history.source)
            if binding is not None:
                if merge_phase is not None:
                    tokens, receipt = merge_phase
                    saved = await save(history.snapshot_scope, binding,
                        p_period_end=history.period_end, p_parent_ref=history.source_identity[1],
                        p_merge_ref=history.merge_request_ref, p_phase=receipt['phase'],
                        p_receipt=dict(tokens=tokens, receipt=receipt))
                    if saved == {}:
                        return
                await save(history.snapshot_scope, binding, p_parent_ref=history.source_identity[1], p_refresh=True)


async def check_map_job_owner():
    callbacks = _callbacks.get()
    if callbacks is not None:
        await callbacks[1]()
