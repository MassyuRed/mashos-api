"""Private inference server for a pinned local Qwen3.5 checkpoint.

The default remains the bounded personal connection probe.  The explicit
--analysis-service mode serves the ordinary Analysis route until stopped,
with its own output/context/time budgets. No training, downloads, provider
fallback, or automatic request retry occur in either mode.
"""
from __future__ import annotations

import argparse
from concurrent.futures import Future
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from functools import lru_cache, partial
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
import json
import logging
import os
from pathlib import Path
import re
import signal
import threading
import time
import uuid

MODEL = "Qwen/Qwen3.5-4B"
REVISION = "851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a"
QWEN_9B_MODEL = "Qwen/Qwen3.5-9B"
QWEN_9B_REVISION = "c202236235762e1c871ad0ccb60c8ee5ba337b9a"
QWEN_9B_ANALYSIS_ALIAS = "cocolon-qwen3.5-9b-analysis"
QWEN_9B_NATURAL_ALIAS = "cocolon-qwen3.5-9b-natural"
FIT38_WEIGHTS = "ad8b89e8974df9bfe7e804b8f67bbaac59e6cbb37042c3254fb58ffb64230d0a"
FIT38_CONFIG = "ef4b1aef621fb4e234ce6a05601efb62a987c3cf5d40f3995ca1b72200bab145"
PINS = {"transformers": "5.19.0", "peft": "0.21.2", "accelerate": "1.15.0", "safetensors": "0.8.0"}
SEMANTIC_FORMAT_SOURCE = '817f944fcc8851917c40300a47f62d1defc3ffc3'
PIECE_CANDIDATE_FORMAT = 'piece.field_slots.v1'
EVENT_PLAN_SCHEMA = 'cocolon.analysis.semantic_map.event_plan.model.v1'
EVENT_PLAN_V2_SCHEMA = 'cocolon.analysis.semantic_map.event_plan.model.v2'
EVENT_PLAN_V2_MODEL = 'cocolon-qwen3.5-4b-analysis-event-plan-v2'
EVENT_PLAN_V2_BASE_MODEL = 'cocolon-qwen3.5-4b-analysis-event-plan-v2-base-851bf6e'
NODE_LOCAL_V3_SCHEMA = 'cocolon.analysis.semantic_map.node_local.model.v3'
NODE_LOCAL_V4_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4'
NODE_LOCAL_V4_BOUND_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-bound-roots'
NODE_LOCAL_V4_BOUND_PROFILE = 'semantic_map.node_local.v4.bound_roots.v1'
OCCURRENCE_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v1'
OCCURRENCE_PROFILE = 'semantic_map.node_local.v4.occurrence.v1'
OCCURRENCE_V2_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v2'
OCCURRENCE_V2_PROFILE = 'semantic_map.node_local.v4.occurrence.v2'
OCCURRENCE_V3_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v3'
OCCURRENCE_V4_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v4'
OCCURRENCE_V5_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v5'
OCCURRENCE_V6_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v6'
OCCURRENCE_V7_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v7'
OCCURRENCE_V8_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v8'
OCCURRENCE_V9_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v9'
OCCURRENCE_V10_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v10'
OCCURRENCE_V11_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v11'
OCCURRENCE_V12_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v12'
OCCURRENCE_V13_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v13'
OCCURRENCE_V14_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v14'
OCCURRENCE_V15_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v15'
OCCURRENCE_V16_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v16'
OCCURRENCE_V17_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v17'
OCCURRENCE_V18_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v18'
OCCURRENCE_V19_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v19'
OCCURRENCE_V20_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v20'
OCCURRENCE_V21_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v21'
OCCURRENCE_V22_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v22'
OCCURRENCE_V23_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v23'
OCCURRENCE_V24_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-occurrence-v24'
OCCURRENCE_V24_9B_MODEL = 'cocolon-qwen3.5-9b-analysis-node-local-v4-occurrence-v24'
OCCURRENCE_V3_PROFILE = 'semantic_map.node_local.v4.occurrence.v3'
OCCURRENCE_V4_PROFILE = 'semantic_map.node_local.v4.occurrence.v4'
OCCURRENCE_V5_PROFILE = 'semantic_map.node_local.v4.occurrence.v5'
OCCURRENCE_V6_PROFILE = 'semantic_map.node_local.v4.occurrence.v6'
OCCURRENCE_V7_PROFILE = 'semantic_map.node_local.v4.occurrence.v7'
OCCURRENCE_V8_PROFILE = 'semantic_map.node_local.v4.occurrence.v8'
OCCURRENCE_V9_PROFILE = 'semantic_map.node_local.v4.occurrence.v9'
OCCURRENCE_V10_PROFILE = 'semantic_map.node_local.v4.occurrence.v10'
OCCURRENCE_V11_PROFILE = 'semantic_map.node_local.v4.occurrence.v11'
OCCURRENCE_V12_PROFILE = 'semantic_map.node_local.v4.occurrence.v12'
OCCURRENCE_V13_PROFILE = 'semantic_map.node_local.v4.occurrence.v13'
OCCURRENCE_V14_PROFILE = 'semantic_map.node_local.v4.occurrence.v14'
OCCURRENCE_V15_PROFILE = 'semantic_map.node_local.v4.occurrence.v15'
OCCURRENCE_V16_PROFILE = 'semantic_map.node_local.v4.occurrence.v16'
OCCURRENCE_V17_PROFILE = 'semantic_map.node_local.v4.occurrence.v17'
OCCURRENCE_V18_PROFILE = 'semantic_map.node_local.v4.occurrence.v18'
OCCURRENCE_V19_PROFILE = 'semantic_map.node_local.v4.occurrence.v19'
OCCURRENCE_V20_PROFILE = 'semantic_map.node_local.v4.occurrence.v20'
OCCURRENCE_V21_PROFILE = 'semantic_map.node_local.v4.occurrence.v21'
OCCURRENCE_V22_PROFILE = 'semantic_map.node_local.v4.occurrence.v22'
OCCURRENCE_V23_PROFILE = 'semantic_map.node_local.v4.occurrence.v23'
OCCURRENCE_V24_PROFILE = 'semantic_map.node_local.v4.occurrence.v24'
FACT_PROSE_PROFILES = frozenset({OCCURRENCE_V16_PROFILE, OCCURRENCE_V17_PROFILE, OCCURRENCE_V18_PROFILE, OCCURRENCE_V19_PROFILE, OCCURRENCE_V20_PROFILE, OCCURRENCE_V21_PROFILE, OCCURRENCE_V22_PROFILE, OCCURRENCE_V23_PROFILE, OCCURRENCE_V24_PROFILE})
VISIBLE_SOURCE_PROFILES = frozenset({OCCURRENCE_V14_PROFILE, OCCURRENCE_V15_PROFILE, OCCURRENCE_V16_PROFILE, OCCURRENCE_V17_PROFILE, OCCURRENCE_V18_PROFILE, OCCURRENCE_V19_PROFILE, OCCURRENCE_V20_PROFILE, OCCURRENCE_V21_PROFILE, OCCURRENCE_V22_PROFILE, OCCURRENCE_V23_PROFILE, OCCURRENCE_V24_PROFILE})
CONTENT_PLAN_PROFILES = frozenset({OCCURRENCE_V13_PROFILE, *VISIBLE_SOURCE_PROFILES})
FACT_REFERENCE_PROFILES = frozenset({OCCURRENCE_V12_PROFILE, *CONTENT_PLAN_PROFILES})
SOURCE_CUED_PROFILES = frozenset({OCCURRENCE_V9_PROFILE, OCCURRENCE_V10_PROFILE, OCCURRENCE_V11_PROFILE, *FACT_REFERENCE_PROFILES})
OCCURRENCE_PROFILES = frozenset({OCCURRENCE_PROFILE, OCCURRENCE_V2_PROFILE, OCCURRENCE_V3_PROFILE, OCCURRENCE_V4_PROFILE, OCCURRENCE_V5_PROFILE, OCCURRENCE_V6_PROFILE, OCCURRENCE_V7_PROFILE, OCCURRENCE_V8_PROFILE, *SOURCE_CUED_PROFILES})
NODE_LOCAL_V4_BOUND_V2_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v4-bound-roots-v2'
NODE_LOCAL_V4_BOUND_V2_PROFILE = 'semantic_map.node_local.v4.bound_roots.v2'
NODE_LOCAL_V4_SCHEMA = 'cocolon.analysis.semantic_map.node_local.model.v4'
NODE_LOCAL_V4_PHASES = ('PLAN', 'NODES', 'RELATIONS')
NODE_LOCAL_V3_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v3'
NODE_LOCAL_V3_BASE_MODEL = 'cocolon-qwen3.5-4b-analysis-node-local-v3-base-851bf6e'

IF_CANDIDATE_SCHEMA = 'cocolon.analysis.if-candidates.model.v1'
PIECE_ADAPTER_NAME = 'piece'
EVENT_PLAN_ADAPTER_NAME = 'event_plan'


class SourcePrivateConstraintLog(logging.Filter):
    """Upstream error paths must never print decoded prompts or prefixes."""
    def filter(self, record):
        if 'lmformatenforcer' in Path(record.pathname).parts:
            record.msg = 'analysis_generation_constraint_internal_error'
            record.args = ()
            record.exc_info = record.exc_text = record.stack_info = None
        return True


def generation_stage(stage):
    print('analysis_generation_stage=' + stage + ' monotonic=' + str(round(time.monotonic(), 3)), flush=True)


def generation_failure(exc):
    """Locate a serving failure without logging source, prefixes or messages."""
    generation_stage('failed_' + type(exc).__name__)
    trace = exc.__traceback__
    while trace is not None:
        generation_stage('failure_location_' + trace.tb_frame.f_code.co_name + '_' + str(trace.tb_lineno))
        trace = trace.tb_next


# Match the fixed, ordered v4 NODES envelope, including JSON whitespace.
_OCCURRENCE_NODES_OPEN = re.compile(
    r'\s*\{\s*"schema_version"\s*:\s*"[^"]+"\s*,\s*"plan_sha256"\s*:\s*"[0-9a-f]{64}"\s*,\s*"nodes"\s*:\s*\{')
_OCCURRENCE_NODE_OPEN = re.compile(r'\s*(?:,\s*)?"(n[1-9][0-9]*)"\s*:\s*\{')
_OCCURRENCE_NODE_KEYS = tuple(re.compile(r'\s*' + ('' if name=='units' else r',\s*') +
    '"' + name + r'"\s*:\s*') for name in ('units','node_kind','perspective','title','meaning'))
_OCCURRENCE_ESCAPE = re.compile(r'\\(?:u[0-9A-Fa-f]{4}|["\\/bfnrt])')


def _semantic_source_cues(quote):
    # Keep a verbatim, bounded beginning or ending next to the prose it grounds.
    # The complete selected quote remains in the input and in the saved PLAN.
    return tuple(dict.fromkeys((quote[:16], quote[-16:])))


def _semantic_fact_part_key(evidence, index):
    # Put a short piece of this source immediately before its authored value.
    # Prefer a span that distinguishes siblings with the same opening words.
    quote = evidence[index]['quote']
    others = [root['quote'] for i, root in enumerate(evidence) if i != index]
    width = min(8, len(quote))
    cue = quote[:width]
    for start in range(len(quote) - width + 1):
        span = quote[start:start + width]
        if all(span not in other for other in others):
            cue = span
            break
    return f'e{index + 1}/{cue}'


def _occurrence_visible_signature(units, title, meaning, fact_sources=None):
    # Use the compiler's projection order. Comparison alone ignores trailing
    # horizontal padding and repeated terminal Japanese full stops. Every
    # original string remains untouched, including quotations and questions.
    def comparison(text):
        return '\n'.join(re.sub(r'。(?:[ \t\u3000]*。)+$', '。', line.rstrip(' \t\u3000')) for line in text.split('\n'))
    title, meaning = comparison(title), comparison(meaning)
    facts = []
    for i in range(1, len(units)+1):
        unit = units['u' + str(i)]
        if 'fact_parts' in unit:
            parts = unit['fact_parts']
            fact = ''.join((fact_sources or {}).get((unit.get('evidence_ref'), key, parts[key]), str(parts[key]))
                           for key in sorted(parts))
        else:
            fact = unit['fact']
        facts.append(comparison(fact))
    repeated = meaning in facts or meaning in ('\n'.join(facts), ''.join(facts))
    parts = facts + ([meaning] if meaning and not repeated else [])
    body = '\n'.join(dict.fromkeys(line for part in parts for line in part.split('\n')))
    return title, meaning or facts[0], body


def _occurrence_duplicate_prefix(wire, fact_sources=None, *, dated_records=None, authored_roots=None):
    """Reject repeated public nodes and readings of nested MERGE evidence."""
    opener = _OCCURRENCE_NODES_OPEN.match(wire)
    if opener is None:
        return False
    position = opener.end()
    decoder = json.JSONDecoder()
    seen_visible = {}
    seen_authored = {}

    def repeated(values, visible, node_id, record):
        # Missing record ownership never licenses a second copy. Distinct
        # records may share prose only when the compiler distinguishes them.
        previous = seen_visible.get(visible)
        if previous and (record is None or record in previous or None in previous):
            return True
        if authored_roots and values[4]:
            # API admission rejects the same authored title and reading when one
            # node only adds citations. The visible signature can differ because
            # it also includes facts written for those added citations.
            roots = authored_roots[node_id]
            return any(roots <= other or other <= roots
                       for other in seen_authored.get(tuple(values[1:]), ()))
        return False

    dated_records = dated_records or {}
    while node := _OCCURRENCE_NODE_OPEN.match(wire,position):
        position = node.end()
        node_id = node.group(1)
        record = dated_records.get(node_id)
        values = []
        for key in _OCCURRENCE_NODE_KEYS:
            prop = key.match(wire,position)
            if prop is None:
                return False
            position = prop.end()
            try:
                value, position = decoder.raw_decode(wire,position)
            except json.JSONDecodeError:
                # LMFE gives an unfinished meaning at its 240-character limit
                # only a closing quote. Prevent that dead end one token earlier.
                if len(values)==4 and seen_visible and wire[position:position+1]=='"':
                    encoded = wire[position+1:]
                    if len(encoded)>=240 and len(_OCCURRENCE_ESCAPE.sub('x',encoded))>=240:
                        try:
                            value = json.loads(wire[position:]+'"')
                        except json.JSONDecodeError:
                            return False
                        visible = _occurrence_visible_signature(values[0], values[3], value, fact_sources)
                        return repeated([*values, value], visible, node_id, record)
                return False
            values.append(value)
        visible = _occurrence_visible_signature(values[0], values[3], values[4], fact_sources)
        if repeated(values, visible, node_id, record):
            return True
        seen_visible.setdefault(visible, set()).add(record)
        if authored_roots and values[4]:
            seen_authored.setdefault(tuple(values[1:]), []).append(authored_roots[node_id])
        while position<len(wire) and wire[position] in ' \r\t\n':
            position += 1
        if wire[position:position+1]!='}':
            return False
        position += 1
    return False


def _semantic_wire_fact_sources(messages, *, logical_messages=None):
    messages = logical_messages if logical_messages is not None else _semantic_constraint_messages(messages)
    material = json.loads(messages[1]['content'])
    if material.get('author_profile') not in FACT_REFERENCE_PROFILES:
        return None
    schema = semantic_output_schema(messages)['properties']['nodes']['properties']
    sources = {}
    for node in material['plan']['nodes']:
        nid = node['node_id']
        for i, unit in enumerate(node['units'], 1):
            uid = f'u{i}'
            parts = schema[nid]['properties']['units']['properties'][uid]['properties']['fact_parts']['properties']
            for j, root in enumerate(unit['evidence']):
                key = _semantic_fact_part_key(unit['evidence'], j)
                if parts[key].get('type') == 'integer' and 'enum' in parts[key]:
                    sources[(f'{nid}.{uid}', key, parts[key]['enum'][0])] = root['quote']
                for ref, sentence in parts[key].get('x-fact-sentences', {}).items():
                    sources[(f'{nid}.{uid}', key, ref)] = sentence
    return sources


def _semantic_wire_authored_roots(logical_messages):
    """Read exact PLAN roots from the verified v24 MERGE projection."""
    plan = json.loads(logical_messages[1]['content'])['plan']
    return {
        node['node_id']: frozenset((root['field'], root['quote'])
                                  for unit in node['units'] for root in unit['evidence'])
        for node in plan['nodes']
    }


def _semantic_wire_dated_records(material):
    if material.get('author_profile') != OCCURRENCE_V24_PROFILE or 'history_stage' in material:
        return None
    nodes = material['plan']['nodes']
    dates = _semantic_choice_module().repeated_record_node_dates(material, nodes, include_corrections=True)
    action_fields = {scope['action_field'] for scope in material.get('received_answer_thoughts', ())}
    fields = {field['field']: field for field in material['fields']}
    dated_records = {}
    for index in dates:
        node = nodes[index]
        roots = [root for unit in node['units'] for root in unit['evidence']]
        if len(roots) != 1:
            continue
        source = fields[roots[0]['field']]
        if source['field'] in action_fields or source['source_role'] == 'USER_INTERPRETATION_CORRECTION':
            dated_records[node['node_id']] = source['record']
    return dated_records


def _occurrence_greedy_node_filter(tokenizer, prompt_tokens, fact_sources=None, visible_filter=None,
                                   compact_prefix=None, *, dated_records=None, authored_roots=None):
    """Filter actual greedy choices after the pinned LMFE prefix mask."""
    duplicate = (partial(_occurrence_duplicate_prefix, dated_records=dated_records, authored_roots=authored_roots)
                 if dated_records or authored_roots else _occurrence_duplicate_prefix)

    def choose(input_ids, scores):
        if len(scores)!=1 or len(input_ids)!=1:
            raise ValueError('occurrence_single_greedy_sequence_required')
        accepted = input_ids[0][prompt_tokens:].tolist()
        while True:
            if visible_filter is not None:
                scores = visible_filter(input_ids, scores)
            picked = int(scores[0].argmax().item())
            if float(scores[0,picked])==float('-inf'):
                raise ValueError('occurrence_no_distinct_node_continuation')
            if compact_prefix is None:
                wire = tokenizer.decode([*accepted,picked],skip_special_tokens=False,
                    clean_up_tokenization_spaces=False)
            else:
                enforcer = compact_prefix.token_enforcer
                state = enforcer.prefix_states[tuple(accepted)]
                parser = state.parser
                if parser.can_end():
                    return scores
                for char in _semantic_token_suffix(enforcer, state, picked):
                    if char not in parser.get_allowed_characters():
                        break
                    parser = parser.add_character(char)
                else:
                    if not duplicate(parser.projected_prefix(), fact_sources):
                        return scores
                scores[0,picked] = float('-inf')
                continue
            if not duplicate(wire, fact_sources):
                return scores
            scores[0,picked] = float('-inf')
    return choose


def _semantic_prefix_input(sent, prompt_tokens):
    # A fresh pinned enforcer treats its first input as the parser root. For a
    # single greedy MERGE the prompt is fixed, so every branch is identified by
    # its full generated token history, including the initial empty history.
    return sent[prompt_tokens:] if prompt_tokens else sent


def _semantic_token_suffix(enforcer, state, token):
    if token in enforcer.tokenizer_tree.new_word_tokens:
        return enforcer.tokenizer_tree.tokens_to_strs[token]
    prior = state.current_word_tokens
    return enforcer.decoder(prior + [token])[len(enforcer.decoder(prior)):]


def _occurrence_greedy_relation_filter(prefix, *, prompt_tokens=0):
    """Validate a greedy token against the exact title rule before it is emitted."""
    enforcer = prefix.token_enforcer
    enforcer.root_parser.context.guard_endpoint_label_tokens = True
    def choose(input_ids, scores):
        if len(scores) != 1 or len(input_ids) != 1:
            raise ValueError('occurrence_single_greedy_sequence_required')
        history = _semantic_prefix_input(input_ids[0], prompt_tokens)
        state = enforcer.prefix_states[tuple(history.tolist())]
        stack = getattr(state.parser, 'object_stack', ())
        if not stack or not getattr(stack[-1], 'guarded_shortcut', False):
            return scores
        while True:
            token = int(scores[0].argmax().item())
            if float(scores[0,token]) == float('-inf'):
                raise ValueError('occurrence_no_distinct_edge_label_continuation')
            # Decode the same incremental spelling as the pinned token enforcer,
            # including multi-character tokens and context-dependent token joins.
            suffix = _semantic_token_suffix(enforcer, state, token)
            parser = state.parser
            for char in suffix:
                if char not in parser.get_allowed_characters():
                    break
                parser = parser.add_character(char)
            else:
                return scores
            scores[0,token] = float('-inf')
    return choose


class _SemanticTokenContinuationUnavailable(ValueError):
    pass


class _RejectedOptionalMergeEdge(ValueError):
    def __init__(self, tokens):
        super().__init__('semantic_optional_merge_edge_rejected')
        self.tokens = tokens


def _close_optional_edges_before_rejected_edge(prefix):
    """Keep the physical wire through the last complete optional edge."""
    decoder = json.JSONDecoder()

    def content_start(position):
        while position < len(prefix) and prefix[position] in ' \t\n\r':
            position += 1
        return position

    position = content_start(0)
    if prefix[position:position + 1] != '{':
        return None
    try:
        while True:
            key, position = decoder.raw_decode(prefix, content_start(position + 1))
            position = content_start(position)
            if prefix[position:position + 1] != ':':
                return None
            position = content_start(position + 1)
            if key == 'edges':
                break
            _, position = decoder.raw_decode(prefix, position)
            position = content_start(position)
            if prefix[position:position + 1] != ',':
                return None
    except ValueError:
        return None
    if prefix[position:position + 1] != '[':
        return None
    while True:
        boundary = position
        position = content_start(position + 1)
        if prefix[position:position + 1] != '{':
            return None
        try:
            _, position = decoder.raw_decode(prefix, position)
        except ValueError:
            return prefix[:boundary] + (']' if prefix[boundary] == ',' else '[]')
        position = content_start(position)
        if prefix[position:position + 1] != ',':
            return None


def semantic_free_text_tokens(prefix, batch, sent, blocked, invalid_json_tokens=frozenset()):
    """Exclude raw-control/blank loops only from generated prose, not quotes."""
    allowed = prefix(batch, sent)
    # Source quote candidates contain no raw controls. JSON layout can be
    # compact. Empty decoder entries otherwise enter LMFE's root trie and are
    # allowed at every state without advancing the parser.
    state = prefix.token_enforcer.prefix_states[tuple(sent.tolist())].parser
    key = state.shortcut_key()
    excluded = invalid_json_tokens
    if isinstance(key, tuple) and key[0] == 'json_freetext':
        excluded = invalid_json_tokens | blocked
    allowed = [token for token in allowed if token not in excluded]
    if not allowed:
        raise _SemanticTokenContinuationUnavailable('semantic_free_text_tokens_unavailable')
    return allowed


def _if_output_schema(material):
    """Constrain only the versioned IF protocol; the IF owner admits meaning."""
    if (set(material) != {'model_schema', 'base_map_kind', 'branch_point_ref', 'anchors',
            'fields', 'requested_candidate_count', 'constraints_confirmed'}
            or material['model_schema'] != IF_CANDIDATE_SCHEMA
            or material['base_map_kind'] != 'DERIVED_AI_MAP_ANCHOR'
            or type(material['branch_point_ref']) is not str or not material['branch_point_ref']
            or type(material['requested_candidate_count']) is not int
            or not 1 <= material['requested_candidate_count'] <= 3
            or type(material['constraints_confirmed']) is not bool
            or type(material['anchors']) is not list or not material['anchors']
            or type(material['fields']) is not list or not material['fields']):
        raise ValueError('if_material_invalid')
    anchors = []
    for anchor in material['anchors']:
        if (type(anchor) is not dict or set(anchor) != {'node_ref', 'visible_label'}
                or any(type(anchor[k]) is not str or not anchor[k] for k in anchor)):
            raise ValueError('if_material_invalid')
        anchors.append(anchor['node_ref'])
    if len(set(anchors)) != len(anchors):
        raise ValueError('if_material_invalid')
    fields = []
    for index, field in enumerate(material['fields'], 1):
        if (type(field) is not dict or set(field) != {'field', 'source_role', 'purpose', 'text'}
                or type(field['field']) is not int or field['field'] != index
                or field['source_role'] != 'SIMULATION_SESSION_MATERIAL'
                or field['purpose'] not in {'BRANCH_INTENT', 'CONSTRAINT', 'PERSON_ALTERNATIVE'}
                or (field['purpose'] == 'BRANCH_INTENT') != (index == 1)
                or type(field['text']) is not str or not field['text'].strip()):
            raise ValueError('if_material_invalid')
        fields.append(index)

    def text(maximum=1000):
        return dict(type='string', minLength=1, maxLength=maximum)

    def obj(properties):
        return dict(type='object', properties=properties, required=list(properties), additionalProperties=False)

    def array(items, minimum=0, maximum=None):
        result = dict(type='array', items=items, minItems=minimum)
        if maximum is not None:
            result['maxItems'] = maximum
        return result

    refs = array(dict(type='integer', enum=fields), maximum=len(fields))
    def quoted(value):
        return dict(type='string', enum=[value])

    def node_variant(origin, body, anchor, sources, reasons):
        return obj(dict(node_id=text(100), step_kind=text(100),
            origin=dict(type='string', enum=[origin]), text=body,
            anchor_ref=anchor, source_refs=sources, unknown_reasons=reasons))

    empty = array(dict(type='integer', enum=fields), maximum=0)
    variants = [node_variant('OBSERVED_ANCHOR', quoted(anchor['visible_label']),
        dict(type='string', enum=[anchor['node_ref']]), empty, array(text(200)))
        for anchor in material['anchors']]
    alternatives = [field for field in material['fields'] if field['purpose'] == 'PERSON_ALTERNATIVE']
    if (len(alternatives) != material['requested_candidate_count']
            or len({field['text'] for field in alternatives}) != material['requested_candidate_count']):
        alternatives = []
    choice_fields = alternatives or [field for field in material['fields']
        if field['purpose'] == 'PERSON_ALTERNATIVE']
    variants += [node_variant('USER_CHOICE', quoted(field['text']), dict(type='null'),
        array(dict(type='integer', enum=[field['field']]), 1, 1), array(text(200)))
        for field in choice_fields]
    if not alternatives:
        variants.append(node_variant('SIMULATED_EXTENSION', text(), dict(type='null'), refs, array(text(200), maximum=0)))
    variants.append(node_variant('UNKNOWN', text(), dict(type='null'), empty, array(text(200), 1)))
    node = dict(oneOf=variants)
    edge = obj({'edge_id': text(100), 'from': text(100), 'to': text(100),
        'condition_refs': array(text(100), maximum=12)})
    condition = obj(dict(condition_id=text(100), text=text(), source_refs=refs))
    label = dict(type='string', enum=[field['text'] for field in alternatives]) if alternatives else text()
    scenario = obj(dict(scenario_id=text(100), label=label, nodes=array(node, 1, 24),
        edges=array(edge, 1, 48), required_conditions=array(condition, maximum=12),
        frictions=array(text(), maximum=12), unmodelled_factors=array(text(), 1, 12)))
    # Keep authored conditions visible in every candidate. Additional uncertain
    # requirements remain model-authored UNKNOWN/frictions/factors, never a
    # silently omitted or reworded person constraint.
    constraints = [field for field in material['fields'] if field['purpose'] == 'CONSTRAINT']
    def object_tuple(items):
        return dict(type='array', prefixItems=items, items=False,
            minItems=len(items), maxItems=len(items))
    constraint_ids = [f'constraint_{i}' for i in range(1, len(constraints) + 1)]
    if constraints:
        scenario['properties']['required_conditions'] = object_tuple([
            obj(dict(condition_id=quoted(condition_id), text=quoted(field['text']),
                source_refs=array(dict(type='integer', enum=[field['field']]), 1, 1)))
            for condition_id, field in zip(constraint_ids, constraints)])

    def fixed_node(node_id, kind, origin, body, anchor, sources, reasons):
        value = node_variant(origin, body, anchor, sources, reasons)
        value['properties'].update(node_id=quoted(node_id), step_kind=quoted(kind))
        return value

    anchor_nodes = [fixed_node('anchor_' + str(i), 'BASE_MAP_ANCHOR',
        'OBSERVED_ANCHOR', quoted(anchor['visible_label']), quoted(anchor['node_ref']),
        empty, array(text(200), maximum=0))
        for i, anchor in enumerate(material['anchors'], 1)]
    edge_condition_refs = (array(dict(type='string', enum=constraint_ids), maximum=len(constraint_ids))
                           if constraint_ids else array(text(100), maximum=12))

    def fixed_edge(edge_id, start, end):
        return obj({'edge_id': quoted(edge_id), 'from': quoted(start), 'to': quoted(end),
            'condition_refs': edge_condition_refs})

    edges = [fixed_edge('anchor_' + str(i) + '_to_choice', 'anchor_' + str(i), 'choice')
        for i in range(1, len(anchor_nodes) + 1)]
    edges.append(fixed_edge('choice_to_unknown', 'choice', 'unknown'))
    unknown = fixed_node('unknown', 'UNKNOWN_AFTERMATH', 'UNKNOWN', text(),
        dict(type='null'), empty, array(text(200), 1))
    if alternatives:
        # Complete person-authored options retain their exact source slots.
        scenarios = []
        for field in alternatives:
            choice = fixed_node('choice', 'POSSIBLE_CHOICE', 'USER_CHOICE',
                quoted(field['text']), dict(type='null'),
                array(dict(type='integer', enum=[field['field']]), 1, 1), array(text(200), maximum=0))
            properties = dict(scenario['properties'], label=quoted(field['text']),
                nodes=object_tuple(anchor_nodes + [choice, unknown]), edges=object_tuple(edges))
            scenarios.append(obj(properties))
        scenario = dict(oneOf=scenarios)
    else:
        # Standard RN supplies an intent, not a completed list of choices.
        # Proposal content remains generated. Intent is not a person option. A partial option can still
        # be quoted as USER_CHOICE; constraints cannot become that choice.
        choices = [fixed_node('choice', 'POSSIBLE_CHOICE', 'USER_CHOICE',
            quoted(field['text']), dict(type='null'),
            array(dict(type='integer', enum=[field['field']]), 1, 1), array(text(200), maximum=0))
            for field in choice_fields]
        choices.append(fixed_node('choice', 'POSSIBLE_CHOICE', 'SIMULATED_EXTENSION',
            text(), dict(type='null'), refs, array(text(200), maximum=0)))
        scenario['properties'].update(nodes=object_tuple(anchor_nodes + [dict(oneOf=choices), unknown]),
            edges=object_tuple(edges))
    clarification = obj(dict(reason_code=dict(type='string', enum=[
        'BRANCH_INTENT_UNCLEAR', 'CONSTRAINT_UNCLEAR', 'ALTERNATIVES_UNCLEAR']), prompt=text(300)))
    return obj(dict(schema_version=dict(type='string', enum=[IF_CANDIDATE_SCHEMA]),
        scenarios=array(scenario, maximum=material['requested_candidate_count']),
        clarification=dict(anyOf=[dict(type='null'), clarification])))


def _semantic_sentence_quotes(original, *, qualification_tails=False):
    """Additional unique sentences; never rewrite or replace the full source.

    Keep paired Japanese quotations intact. Ambiguous quotation boundaries or
    JSON enum escape characters yield no new sentence spanning that boundary.
    ASCII periods are deliberately not sentence boundaries (URLs/decimals).
    """
    pairs = {'「': '」', '『': '』'}
    if qualification_tails:
        pairs.update({'“': '”', '‘': '’', '"': '"', "'": "'", '`': '`', '（': '）', '(': ')',
            '【': '】', '〈': '〉', '《': '》', '[': ']', '{': '}'})
    escaped = False
    stack, candidates = [], []
    starts = [] if qualification_tails else [0]
    terminal = '。！？!?'
    for index, char in enumerate(original):
        if qualification_tails and stack and stack[-1] in ('"', "'", '`'):
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == stack[-1]:
                stack.pop()
            continue
        if stack and char == stack[-1]:
            stack.pop()
        elif char in pairs:
            stack.append(pairs[char])
        elif char in pairs.values():
            return []
        elif qualification_tails and not stack and char in '、，':
            starts.append(index + 1)
        elif not stack and (char in terminal or char in '\r\n'):
            if char in terminal and index + 1 < len(original) and original[index + 1] in terminal:
                continue
            candidates.extend(original[start:index + 1].strip() for start in starts
                if not qualification_tails or index + 1 - start <= 240)
            starts = [] if qualification_tails else [index + 1]
    if stack:
        return []
    candidates.extend(original[start:].strip() for start in starts
        if not qualification_tails or len(original) - start <= 240)
    if qualification_tails:
        # Keep the completing predicate, with exactly one location in the
        # original field. The stage later checks containment in its chosen root.
        return [span for span in candidates if 0 < len(span) <= 240
            and original.find(span) == original.rfind(span)
            and not re.search(r'["\\\x00-\x1f]', span)]
    return [span for span in candidates if span and len(span) <= 4000
        and original.count(span) == 1 and not re.search(r'["\\\x00-\x1f]', span)]


def _semantic_event_plan_schema(pairs, *, leaf=False):
    """One authored fact, reference selections for every display surface."""
    def text(n):
        return dict(type='string', minLength=1, maxLength=n)
    def obj(props):
        return dict(type='object', properties=props, required=list(props), additionalProperties=False)
    def refs(prefix, minimum, maximum):
        return dict(type='array', items=dict(type='string', enum=[prefix + str(i) for i in range(1,25)]),
            minItems=minimum, maxItems=maximum)
    event = obj(dict(evidence=dict(type='array', items=dict(oneOf=pairs), minItems=1, maxItems=4),
        event_id=dict(type='string', enum=['e'+str(i) for i in range(1,25)]),
        fact=text(160), unknowns=dict(type='array', items=text(240), maxItems=4)))
    reading = obj(dict(reading_id=dict(type='string', enum=['r'+str(i) for i in range(1,25)]),
        event_refs=refs('e',1,4), meaning=text(240)))
    node = obj(dict(node_id=dict(type='string', enum=['n'+str(i) for i in range(1,25)]),
        node_kind=dict(type='string', enum=['SELF_POSITION','TARGET_MEANING','CHOICE_OUTPUT','STATE_CONTEXT']),
        perspective=dict(type='string', enum=['SELF','OBSERVED_INTERACTION']), title=text(80),
        event_refs=refs('e',1,4), reading_refs=refs('r',0,4)))
    edge = obj({'from':dict(type='string',enum=['n'+str(i) for i in range(1,25)]),
        'to':dict(type='string',enum=['n'+str(i) for i in range(1,25)]),
        'relation_kind':dict(type='string',enum=['SELF_OUTSIDE_GAP','CRITERION_EXPRESSION','CONTEXT_CONTRAST','SHARED_MEANING']),
        'label':text(80), 'event_refs':refs('e',1,6), 'reading_refs':refs('r',0,4)})
    return obj(dict(schema_version=dict(type='string',enum=[EVENT_PLAN_SCHEMA]),
        events=dict(type='array',items=event,minItems=1,maxItems=24),
        readings=dict(type='array',items=reading,maxItems=24),
        nodes=dict(type='array',items=node,minItems=1,maxItems=24),
        edges=dict(type='array',items=edge,maxItems=0 if leaf else 48),
        overview=obj(dict(title=text(80),event_refs=refs('e',1,24),reading_refs=refs('r',0,8)))))


def _semantic_event_plan_v2_schema(pairs, unknown_pairs, *, leaf=False):
    """Select source-qualified authored units without redeclaring their roots."""
    def text(n):
        return dict(type='string', minLength=1, maxLength=n)
    def obj(props):
        return dict(type='object', properties=props, required=list(props), additionalProperties=False)
    def refs(prefixes, minimum, maximum):
        return dict(type='array', items=dict(type='string',
            enum=[prefix + str(i) for prefix in prefixes for i in range(1,25)]),
            minItems=minimum, maxItems=maximum)
    unknowns = (dict(type='array', items=dict(oneOf=unknown_pairs), maxItems=4)
        if unknown_pairs else dict(type='array', items=dict(type='object'), maxItems=0))
    event = obj(dict(evidence=dict(type='array', items=dict(oneOf=pairs), minItems=1, maxItems=4),
        event_id=dict(type='string', enum=['e'+str(i) for i in range(1,25)]),
        source_mode=dict(type='string', enum=['RECORDED','PERSON_JUDGMENT','PERSON_WISH','DECIDED_PLAN']),
        fact=text(160), unknowns=unknowns))
    reading = obj(dict(reading_id=dict(type='string', enum=['r'+str(i) for i in range(1,25)]),
        event_refs=refs('e',1,4), meaning=text(240)))
    node = obj(dict(node_id=dict(type='string', enum=['n'+str(i) for i in range(1,25)]),
        node_kind=dict(type='string', enum=['SELF_POSITION','TARGET_MEANING','CHOICE_OUTPUT','STATE_CONTEXT']),
        perspective=dict(type='string', enum=['SELF','OBSERVED_INTERACTION']), title=text(80),
        unit_refs=refs('er',1,4)))
    edge = obj({'from':dict(type='string', enum=['n'+str(i) for i in range(1,25)]),
        'to':dict(type='string', enum=['n'+str(i) for i in range(1,25)]),
        'relation_kind':dict(type='string', enum=['SELF_OUTSIDE_GAP','CRITERION_EXPRESSION','CONTEXT_CONTRAST','SHARED_MEANING']),
        'label':text(80), 'unit_refs':refs('er',1,6)})
    return obj(dict(schema_version=dict(type='string',enum=[EVENT_PLAN_V2_SCHEMA]),
        events=dict(type='array',items=event,minItems=1,maxItems=24),
        readings=dict(type='array',items=reading,maxItems=24),
        nodes=dict(type='array',items=node,minItems=1,maxItems=24),
        edges=dict(type='array',items=edge,maxItems=0 if leaf else 48),
        overview=obj(dict(title=text(80),unit_refs=refs('er',1,32)))))


def _semantic_node_local_v3_schema(pairs, unknown_pairs, *, leaf=False):
    """Author facts inside their node; only node positions cross-reference."""
    def text(maximum, minimum=1):
        return dict(type='string', minLength=minimum, maxLength=maximum)
    def obj(props):
        return dict(type='object', properties=props, required=list(props), additionalProperties=False)
    node_ref = dict(type='string', enum=['n' + str(i) for i in range(1, 13)])
    unknowns = (dict(type='array', items=dict(oneOf=unknown_pairs), maxItems=2)
        if unknown_pairs else dict(type='array', items=dict(type='object'), maxItems=0))
    unit = obj(dict(evidence=dict(type='array', items=dict(oneOf=pairs), minItems=1, maxItems=4),
        source_mode=dict(type='string', enum=['RECORDED', 'PERSON_JUDGMENT', 'PERSON_WISH', 'DECIDED_PLAN']),
        fact=text(160), unknowns=unknowns))
    node = obj(dict(units=dict(type='array', items=unit, minItems=1, maxItems=2),
        node_kind=dict(type='string', enum=['SELF_POSITION', 'TARGET_MEANING', 'CHOICE_OUTPUT', 'STATE_CONTEXT']),
        perspective=dict(type='string', enum=['SELF', 'OBSERVED_INTERACTION']),
        title=text(80), meaning=text(240, 0)))
    edge = obj({'from': node_ref, 'to': node_ref,
        'relation_kind': dict(type='string', enum=['SELF_OUTSIDE_GAP', 'CRITERION_EXPRESSION', 'CONTEXT_CONTRAST', 'SHARED_MEANING']),
        'label': text(80)})
    return obj(dict(schema_version=dict(type='string', enum=[NODE_LOCAL_V3_SCHEMA]),
        nodes=dict(type='array', items=node, minItems=1, maxItems=12),
        edges=dict(type='array', items=edge, maxItems=0 if leaf else 48),
        overview=obj(dict(title=text(80), node_refs=dict(type='array', items=node_ref, minItems=1, maxItems=8)))))


def _semantic_recorded_actions(material):
    """Index complete positive, past SELF facts that the existing source reader proved."""
    fields = {field['field']: field for field in material['fields']}
    actions = set()
    for claim in material.get('source_duties', {}).get('claims', ()):
        reading = claim['reading']
        field = fields.get(claim['field'])
        if (field is None or reading.get('actor') != 'SELF' or reading.get('modality') != 'fact'
                or reading.get('polarity') != 'positive' or reading.get('time') != 'past'
                or any(reading.get(key) for key in ('possible_content', 'dependent', 'sequence'))):
            continue
        offset = field.get('fragment_scalar_range', [0])[0]
        start, end = (position - offset for position in claim['span'])
        if 0 <= start < end <= len(field['text']):
            actions.add((field['field'], field['text'][start:end]))
    return actions


def _semantic_literal_handles(quote):
    # A whole numeric handle is valid prose if this root contains it. Do
    # not license a different numeric handle from a substring of an email.
    return set(re.findall(r'(?<![A-Za-z0-9_.%+@-])@[1-9][0-9]*(?![A-Za-z0-9_@-])', quote))


def _semantic_display_sentences(material):
    """Only standalone, unique, complete sentences are eligible for literal display."""
    choices = {}
    for field in material['fields']:
        if field.get('fragment_is_complete_field') is False:
            continue
        source = field['text']
        # The shared sentence reader handles Japanese quotation brackets. For
        # other enclosures keep authored prose: an apparent stop may be nested.
        if any(char in source for char in '（）()［］[]【】〈〉《》｛｝{}“”‘’"\'`'):
            continue
        choices[field['field']] = {value for value in _semantic_sentence_quotes(source)
            if value.endswith(('。', '！', '？', '!', '?')) and '\n' not in value and '\r' not in value}
    return choices


def _semantic_relation_fact_parts(material):
    """Recover exactly the per-root fact text retained by the preceding NODES receipt."""
    error = 'semantic_relation_fact_parts_unbound'
    if ('evidence_parts_by_unit' in material or type(material.get('fact_part_overrides')) is not dict
            or material.get('author_profile') not in FACT_REFERENCE_PROFILES or material.get('author_phase') != 'RELATIONS'):
        raise ValueError(error)
    overrides = dict(material['fact_part_overrides'])
    parts = {}
    for node in material['candidate_nodes']:
        for i, unit in enumerate(node['units'], 1):
            ref = f"{node['node_id']}.u{i}"
            entries = {}
            for j, root in enumerate(unit['evidence'], 1):
                key = f'e{j}'
                path = ref + '.' + key
                part = root['quote']
                if path in overrides:
                    part = overrides.pop(path)
                    if type(part) is not str or not part.strip() or part == root['quote']:
                        raise ValueError(error)
                entries[key] = dict(field=root['field'], quote=root['quote'], fact_part=part)
            if ''.join(e['fact_part'] for e in entries.values()) != unit['fact']:
                raise ValueError(error)
            parts[ref] = entries
    digest = hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()
    if overrides or material.get('evidence_parts_sha256') != digest:
        raise ValueError(error)
    return parts


def _received_answer_plan_slots(material, pairs, obj):
    """Bind qualified whole-map slots to offered source choices, without parsing instructions."""
    guide = material['received_answer_plan']
    scopes = material.get('received_answer_thoughts')
    if (material.get('author_profile') != OCCURRENCE_V24_PROFILE
            or 'history_stage' in material or type(scopes) is not list or len(scopes) < 2
            or type(guide) is not list or not 1 <= len(guide) <= 12):
        raise ValueError('semantic_received_answer_plan_invalid')
    offered = {pair['properties']['field']['enum'][0]: pair['properties']['quote']['enum'] for pair in pairs}
    fixed = {scope[key] for scope in scopes for key in ('thought_field', 'answer_field', 'action_field')}
    fixed.update(field['field'] for field in material['fields']
                 if field['source_role'] == 'USER_INTERPRETATION_CORRECTION')
    seen, nodes = set(), []

    def slots(items):
        return dict(type='array', items=items, additionalItems=False,
                    minItems=len(items), maxItems=len(items))

    for i, node in enumerate(guide, 1):
        if (type(node) is not dict or set(node) != {'node_id', 'units'} or node['node_id'] != f'n{i}'
                or type(node['units']) is not list or not 1 <= len(node['units']) <= 2):
            raise ValueError('semantic_received_answer_plan_invalid')
        units = []
        for unit in node['units']:
            if (type(unit) is not dict or set(unit) != {'evidence'}
                    or type(unit['evidence']) is not list or len(unit['evidence']) != 1):
                raise ValueError('semantic_received_answer_plan_invalid')
            root, = unit['evidence']
            if (type(root) is not dict or set(root) != {'field', 'quote'} or type(root['field']) is not int
                    or root['field'] in seen or root['quote'] not in offered.get(root['field'], ())):
                raise ValueError('semantic_received_answer_plan_invalid')
            field, quote = root['field'], root['quote']
            seen.add(field)
            units.append(obj(dict(evidence=slots([obj(dict(
                quote=dict(type='string', enum=[quote] if field in fixed else offered[field]),
                field=dict(type='integer', enum=[field])))]))))
        nodes.append(obj(dict(node_id=dict(type='string', enum=[node['node_id']]), units=slots(units))))
    if seen != set(offered):
        raise ValueError('semantic_received_answer_plan_invalid')
    return slots(nodes)


def _bind_received_answer_node_prose(material, plan, node_properties, display_sentences):
    """Use the same source as admission for each answered thought and separate action."""
    fields = {field['field']: field for field in material['fields']}
    roots = {node['node_id']: [root for unit in node['units'] for root in unit['evidence']]
             for node in plan['nodes']}
    protected = {}
    for scope in material['received_answer_thoughts']:
        answer = scope['answer_field']
        paired = [node for node, evidence in roots.items() if any(root['field'] == answer for root in evidence)]
        if len(paired) != 1:
            raise ValueError('semantic_received_answer_node_scope_invalid')
        protected[paired[0]] = scope['thought_field']
        action = scope['action_field']
        for node, evidence in roots.items():
            if any(root['field'] == action for root in evidence):
                protected.setdefault(node, action)
    for node, field in protected.items():
        root = next((root for root in roots[node] if root['field'] == field), None)
        if root is None:
            raise ValueError('semantic_received_answer_node_scope_invalid')
        quote = root['quote']
        titles = [quote] if len(quote) <= 80 and quote in display_sentences.get(field, ()) else (
            _semantic_choice_module().source_node_titles({'fields': [fields[field]]}, [{'evidence': [root]}], ())[:1])
        properties = node_properties[node]['properties']
        properties['title'] = dict(type='string', enum=titles)
        properties['meaning'] = dict(type='string', enum=[''])


def _semantic_node_local_v4_schema(material, pairs, unknown_pairs, *, leaf=False, record_owners=(), bound_titles=False, ordered_titles=False):
    """Three private author shapes; no text repair or semantic certification."""
    from copy import deepcopy
    def obj(props):
        return dict(type='object', properties=props, required=list(props), additionalProperties=False)
    def text(maximum, minimum=1):
        return dict(type='string', minLength=minimum, maxLength=maximum)
    def signature(value):
        return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
            separators=(',', ':'), allow_nan=False).encode()).hexdigest()
    def root(phase, props):
        return obj(dict(schema_version=dict(type='string',
            enum=[NODE_LOCAL_V4_SCHEMA + '.' + phase.lower()]), **props))
    phase = material.get('author_phase')
    author_profile = material.get('author_profile')
    if author_profile not in (None, NODE_LOCAL_V4_BOUND_PROFILE, NODE_LOCAL_V4_BOUND_V2_PROFILE, *OCCURRENCE_PROFILES):
        raise ValueError('semantic_v4_profile_invalid')
    bound = author_profile in {NODE_LOCAL_V4_BOUND_PROFILE, NODE_LOCAL_V4_BOUND_V2_PROFILE, *OCCURRENCE_PROFILES}
    if phase == 'PLAN':
        unit = obj(dict(evidence=dict(type='array', items=dict(oneOf=pairs), minItems=1, maxItems=4)))
        node = obj(dict(node_id=dict(type='string', enum=['n' + str(i) for i in range(1, 13)]),
            units=dict(type='array', items=unit, minItems=1, maxItems=2)))
        props = {}
        if author_profile in {OCCURRENCE_V11_PROFILE, *FACT_REFERENCE_PROFILES}:
            scope = material.get('source_choices_sha256')
            if type(scope) is not str or not re.fullmatch(r'[0-9a-f]{64}', scope):
                raise ValueError('semantic_plan_choice_scope_invalid')
            props['source_choices_sha256'] = dict(type='string', enum=[scope])
        props['nodes'] = (_received_answer_plan_slots(material, pairs, obj)
            if 'received_answer_plan' in material else
            dict(type='array', items=node, minItems=max(1, len(record_owners)), maxItems=12))
        return root(phase, props)
    if phase == 'RELATIONS' and author_profile in {OCCURRENCE_V8_PROFILE, *SOURCE_CUED_PROFILES}:
        # The model sees one ordered copy of the evidence. Reconstruct the
        # PLAN used by the schema without re-expanding the tokenizer input.
        registry = material.get('candidate_nodes')
        if ('plan' in material or 'relation_units' in material or type(registry) is not list
                or not 1 <= len(registry) <= 12):
            raise ValueError('semantic_v8_compact_registry_invalid')
        try:
            planned_nodes = [
                dict(node_id=node['node_id'], units=[dict(evidence=unit['evidence']) for unit in node['units']])
                for node in registry]
        except (TypeError, KeyError) as exc:
            raise ValueError('semantic_v8_compact_registry_invalid') from exc
        plan = dict(schema_version=NODE_LOCAL_V4_SCHEMA + '.plan', nodes=planned_nodes)
        if signature(plan) != material.get('plan_sha256'):
            raise ValueError('semantic_v8_compact_plan_unbound')
    else:
        plan = material.get('plan')
    if (phase not in {'NODES', 'RELATIONS'} or type(plan) is not dict
            or plan.get('schema_version') != NODE_LOCAL_V4_SCHEMA + '.plan'
            or type(plan.get('nodes')) is not list or not 1 <= len(plan['nodes']) <= 12):
        raise ValueError('semantic_v4_plan_invalid')
    ids, node_properties = [], {}
    source_runs = (_semantic_choice_module().source_closer_runs
        if author_profile in VISIBLE_SOURCE_PROFILES and phase == 'NODES' else None)
    options = {(p['properties']['field']['enum'][0], quote)
        for p in pairs for quote in p['properties']['quote']['enum']}
    display_sentences = _semantic_display_sentences(material) if author_profile in {OCCURRENCE_V11_PROFILE, *FACT_REFERENCE_PROFILES} else {}
    fact_ordinal = 0
    for i, node in enumerate(plan['nodes'], 1):
        if (type(node) is not dict or set(node) != {'node_id', 'units'}
                or node['node_id'] != 'n' + str(i) or type(node['units']) is not list
                or not 1 <= len(node['units']) <= 2):
            raise ValueError('semantic_v4_node_invalid')
        ids.append(node['node_id'])
        units = {}
        titles = []
        for j, unit in enumerate(node['units'], 1):
            if (type(unit) is not dict or set(unit) != {'evidence'}
                    or type(unit['evidence']) is not list or not 1 <= len(unit['evidence']) <= 4):
                raise ValueError('semantic_v4_unit_invalid')
            roots = []
            for pair in unit['evidence']:
                if (type(pair) is not dict or set(pair) != {'field', 'quote'}
                        or type(pair['field']) is not int or type(pair['quote']) is not str
                        or (pair['field'], pair['quote']) not in options
                        or pair in roots):
                    raise ValueError('semantic_v4_root_invalid')
                roots.append(pair)
                quote = pair['quote']
                if len(quote) <= 80 and quote in display_sentences.get(pair['field'], ()):
                    titles.append(quote)
            qualifications = []
            for part in unknown_pairs:
                number = part['properties']['source_field']['enum'][0]
                quotes = [q for q in part['properties']['source_quote']['enum']
                    if any(p['field'] == number and p['quote'].count(q) == 1 for p in roots)]
                if quotes:
                    part = deepcopy(part)
                    part['properties']['source_quote']['enum'] = quotes
                    qualifications.append(part)
            unknowns = (dict(type='array', items=dict(oneOf=qualifications), maxItems=2)
                if qualifications else dict(type='array', items=dict(type='object'), maxItems=0))
            properties = dict(source_mode=dict(type='string', enum=[
                'RECORDED', 'PERSON_JUDGMENT', 'PERSON_WISH', 'DECIDED_PLAN']),
                fact=text(160), unknowns=unknowns)
            if author_profile in {OCCURRENCE_V6_PROFILE, OCCURRENCE_V7_PROFILE, OCCURRENCE_V8_PROFILE, *SOURCE_CUED_PROFILES}:
                lengths = [len(root['quote']) for root in roots]
                count = len(lengths)
                total = sum(lengths)
                if total <= 160:
                    extra, remainder = divmod(160 - total, count)
                    limits = [length + extra + (i < remainder) for i, length in enumerate(lengths)]
                else:
                    # Reserve a character per root, then apportion the rest
                    # by largest remainder. The PLAN order breaks exact ties.
                    shares = [divmod((160 - count) * (length - 1), total - count) for length in lengths]
                    limits = [1 + whole for whole, _ in shares]
                    order = sorted(range(count), key=lambda i: -shares[i][1])
                    for i in order[:160-sum(limits)]:
                        limits[i] += 1
                parts = {'e' + str(index): text(limit) for index, limit in enumerate(limits, 1)}
                if author_profile in SOURCE_CUED_PROFILES:
                    parts = {_semantic_fact_part_key(roots, index): text(limit)
                             for index, limit in enumerate(limits)}
                if display_sentences or author_profile in FACT_PROSE_PROFILES:
                    for (key, part), source in zip(parts.items(), roots, strict=True):
                        fact_ordinal += 1
                        quote = source['quote']
                        if author_profile in {OCCURRENCE_V20_PROFILE, OCCURRENCE_V21_PROFILE, OCCURRENCE_V22_PROFILE, OCCURRENCE_V23_PROFILE, OCCURRENCE_V24_PROFILE}:
                            choices = _semantic_choice_module().source_fact_ranges(quote)
                            parts[key] = (dict(type='string', enum=list(choices), **{'x-fact-sentences': choices})
                                          if choices else dict(type='integer', enum=[fact_ordinal]))
                            continue
                        if len(quote) <= part['maxLength'] and quote in display_sentences.get(source['field'], ()):
                            parts[key] = (dict(type='integer', enum=[fact_ordinal])
                                if author_profile in FACT_REFERENCE_PROFILES else dict(type='string', enum=[quote]))
                        elif author_profile in FACT_REFERENCE_PROFILES:
                            handles = _semantic_literal_handles(quote)
                            if author_profile in FACT_PROSE_PROFILES:
                                handles = _semantic_choice_module().literal_fact_handles(quote)
                                choices = _semantic_choice_module().fact_sentence_choices(
                                    quote, display_sentences.get(source['field'], ()), part['maxLength'])
                                if author_profile in {OCCURRENCE_V19_PROFILE, OCCURRENCE_V20_PROFILE, OCCURRENCE_V21_PROFILE, OCCURRENCE_V22_PROFILE, OCCURRENCE_V23_PROFILE, OCCURRENCE_V24_PROFILE} and '@0' in choices:
                                    parts[key] = dict(type='string', enum=list(choices), **{'x-fact-sentences': choices})
                                    continue
                                if author_profile in {OCCURRENCE_V19_PROFILE, OCCURRENCE_V20_PROFILE, OCCURRENCE_V21_PROFILE, OCCURRENCE_V22_PROFILE, OCCURRENCE_V23_PROFILE, OCCURRENCE_V24_PROFILE}:
                                    part['x-source-bound-members'] = True
                                if choices:
                                    part['x-fact-sentences'] = choices
                                part['x-fact-source'] = quote
                                if author_profile in {OCCURRENCE_V18_PROFILE, OCCURRENCE_V19_PROFILE, OCCURRENCE_V20_PROFILE, OCCURRENCE_V21_PROFILE, OCCURRENCE_V22_PROFILE, OCCURRENCE_V23_PROFILE, OCCURRENCE_V24_PROFILE}:
                                    part['x-source-bound-keys'] = True
                                handles.update(choices)
                            part['description'] = 'source-at-ids:' + ','.join(sorted(handles))
                properties = dict(source_mode=properties['source_mode'], fact_parts=obj(parts), unknowns=unknowns)
            if author_profile in {OCCURRENCE_V5_PROFILE, OCCURRENCE_V6_PROFILE, OCCURRENCE_V7_PROFILE, OCCURRENCE_V8_PROFILE, *SOURCE_CUED_PROFILES}:
                # The plan digest identifies the roots of this unit. Each
                # reference binds its complete list, including order and field.
                binding = dict(type='string', enum=[f"{node['node_id']}.u{j}"])
                properties = dict(evidence_ref=binding, **properties)
            elif bound:
                assigned = {'e' + str(k): obj(dict(
                    source_quote=dict(type='string', enum=[p['quote']]),
                    source_field=dict(type='integer', enum=[p['field']])))
                    for k, p in enumerate(roots, 1)}
                properties = dict(assigned_evidence=obj(assigned), **properties)
            units['u' + str(j)] = obj(properties)
        title = dict(type='string', enum=list(dict.fromkeys(titles))) if titles else text(80)
        if author_profile in CONTENT_PLAN_PROFILES and phase == 'NODES':
            forbidden = _semantic_choice_module().one_sided_source_titles(material, node['units'],
                compare_end_marks=author_profile in FACT_PROSE_PROFILES)
            if forbidden is not None:
                title = text(80)
                if forbidden:
                    title['not'] = dict(enum=forbidden)
        fresh_leaf = (author_profile == OCCURRENCE_V24_PROFILE and phase == 'NODES'
                      and _semantic_choice_module().single_original_leaf(material))
        opening = (_semantic_choice_module().record_opening_choices(material['fields'], node['units'])
                   if ordered_titles and phase == 'NODES' else None)
        if (bound_titles or fresh_leaf) and phase == 'NODES':
            title_choices = _semantic_choice_module().source_node_titles(material, node['units'], title.get('enum', ()))
            title = dict(type='string', enum=opening or title_choices)
        meaning = text(240, 0)
        if author_profile in {OCCURRENCE_V20_PROFILE, OCCURRENCE_V21_PROFILE, OCCURRENCE_V22_PROFILE, OCCURRENCE_V23_PROFILE, OCCURRENCE_V24_PROFILE} and phase == 'NODES':
            choices = _semantic_choice_module().paired_node_meanings(
                material['fields'], node['units'], display_sentences)
            if fresh_leaf and not choices:
                choices = _semantic_choice_module().leaf_meanings(material['fields'], node['units'], display_sentences)
            if choices:
                meaning = dict(type='string', enum=choices)
        node_properties[node['node_id']] = obj(dict(units=obj(units),
            node_kind=dict(type='string', enum=['SELF_POSITION', 'TARGET_MEANING', 'CHOICE_OUTPUT', 'STATE_CONTEXT']),
            perspective=dict(type='string', enum=['SELF', 'OBSERVED_INTERACTION']),
            title=title, meaning=meaning))
        if source_runs is not None:
            properties = node_properties[node['node_id']]['properties']
            runs = source_runs(root['quote'] for unit in node['units'] for root in unit['evidence'])
            for name in ('title', 'meaning'):
                if 'enum' not in properties[name]:
                    properties[name]['x-source-closers'] = runs
            for index, unit in enumerate(node['units'], 1):
                props = units[f'u{index}']['properties']['fact_parts']['properties']
                for prop, evidence in zip(props.values(), unit['evidence'], strict=True):
                    if 'enum' not in prop:
                        prop['x-source-closers'] = source_runs([evidence['quote']])
    if phase == 'NODES':
        if (author_profile == OCCURRENCE_V24_PROFILE and 'history_stage' not in material
                and len(material.get('received_answer_thoughts', ())) > 1):
            _bind_received_answer_node_prose(material, plan, node_properties, display_sentences)
        digest = signature(plan)
        if author_profile in FACT_REFERENCE_PROFILES:
            request = material.get('fact_source_request_ref')
            if type(request) is not str or not request:
                raise ValueError('semantic_node_fact_scope_unbound')
            digest = signature(['analysis.node-facts.v1', 'NODES', request, plan])
        return root(phase, dict(plan_sha256=dict(type='string', enum=[digest]),
            nodes=obj(node_properties)))
    registry = material.get('candidate_nodes')
    if (type(registry) is not list or len(registry) != len(ids)
            or any(type(n) is not dict for n in registry)
            or [n.get('node_id') for n in registry] != ids):
        raise ValueError('semantic_v4_registry_invalid')
    for planned, candidate in zip(plan['nodes'], registry, strict=True):
        if (set(candidate) != {'node_id', 'units', 'node_kind', 'perspective', 'title', 'meaning'}
                or type(candidate['units']) is not list
                or len(candidate['units']) != len(planned['units'])
                or candidate['node_kind'] not in ['SELF_POSITION', 'TARGET_MEANING', 'CHOICE_OUTPUT', 'STATE_CONTEXT']
                or candidate['perspective'] not in ['SELF', 'OBSERVED_INTERACTION']
                or type(candidate['title']) is not str or not 1 <= len(candidate['title']) <= 80
                or type(candidate['meaning']) is not str or len(candidate['meaning']) > 240):
            raise ValueError('semantic_v4_registry_invalid')
        for roots, unit in zip(planned['units'], candidate['units'], strict=True):
            if (type(unit) is not dict or set(unit) != {'evidence', 'source_mode', 'fact', 'unknowns'}
                    or unit['evidence'] != roots['evidence']
                    or unit['source_mode'] not in ['RECORDED', 'PERSON_JUDGMENT', 'PERSON_WISH', 'DECIDED_PLAN']
                    or type(unit['fact']) is not str or not 1 <= len(unit['fact']) <= (
                        160 * len(roots['evidence']) if author_profile in {OCCURRENCE_V20_PROFILE, OCCURRENCE_V21_PROFILE, OCCURRENCE_V22_PROFILE, OCCURRENCE_V23_PROFILE, OCCURRENCE_V24_PROFILE} else 160)
                    or type(unit['unknowns']) is not list or len(unit['unknowns']) > 2):
                raise ValueError('semantic_v4_registry_invalid')
            seen = set()
            for unknown in unit['unknowns']:
                if (type(unknown) is not dict or set(unknown) != {'source_quote', 'source_field'}
                        or type(unknown['source_field']) is not int
                        or type(unknown['source_quote']) is not str
                        or not 1 <= len(unknown['source_quote']) <= 240):
                    raise ValueError('semantic_v4_registry_invalid')
                pair = unknown['source_field'], unknown['source_quote']
                if (pair in seen or not any(r['field'] == pair[0]
                        and r['quote'].count(pair[1]) == 1 for r in roots['evidence'])):
                    raise ValueError('semantic_v4_registry_invalid')
                seen.add(pair)
    if 'fact_part_overrides' in material or 'evidence_parts_sha256' in material:
        _semantic_relation_fact_parts(material)
    elif author_profile in FACT_REFERENCE_PROFILES and 'evidence_parts_by_unit' not in material:
        raise ValueError('semantic_relation_fact_parts_unbound')
    ref = dict(type='string', enum=ids)
    endpoints = {'from': ref, 'to': ref}
    if author_profile in {OCCURRENCE_V6_PROFILE, OCCURRENCE_V7_PROFILE, OCCURRENCE_V8_PROFILE, *SOURCE_CUED_PROFILES}:
        unit_ref = dict(type='string', enum=[f"{n['node_id']}.u{i}"
            for n in registry for i in range(1, len(n['units']) + 1)])
        endpoints.update(from_unit=unit_ref, to_unit=unit_ref)
    if author_profile in SOURCE_CUED_PROFILES:
        cues = list(dict.fromkeys(cue for node in registry for unit in node['units']
                    for root_evidence in unit['evidence'] for cue in _semantic_source_cues(root_evidence['quote'])))
        source = dict(type='string', enum=cues)
        endpoints.update(from_source=source, to_source=source)
    edge = obj(dict(**endpoints, label=text(80), relation_kind=dict(type='string', enum=[
        'SELF_OUTSIDE_GAP', 'CRITERION_EXPRESSION', 'CONTEXT_CONTRAST', 'SHARED_MEANING'])))
    whole = (_semantic_choice_module().WholeMapTitle(material, registry)
             if author_profile in {OCCURRENCE_V20_PROFILE, OCCURRENCE_V21_PROFILE, OCCURRENCE_V22_PROFILE, OCCURRENCE_V23_PROFILE, OCCURRENCE_V24_PROFILE} else None)
    full_scope = whole is not None and whole.count >= 2
    overview = dict(title=text(80), node_refs=dict(type='array', items=ref,
        minItems=len(ids) if full_scope else 1, maxItems=len(ids) if full_scope else min(8, len(ids))))
    if author_profile in {NODE_LOCAL_V4_BOUND_V2_PROFILE, *OCCURRENCE_PROFILES}:
        overview = dict(node_refs=overview['node_refs'], title=overview['title'])
    if full_scope and author_profile in {OCCURRENCE_V21_PROFILE, OCCURRENCE_V22_PROFILE, OCCURRENCE_V23_PROFILE, OCCURRENCE_V24_PROFILE}:
        overview = dict(node_refs=overview['node_refs'], title_proposal=text(80, 0), title=text(80))
    properties = dict(nodes_sha256=dict(type='string', enum=[signature(registry)]))
    if author_profile in {OCCURRENCE_V7_PROFILE, OCCURRENCE_V8_PROFILE, *SOURCE_CUED_PROFILES}:
        # Keep the same order as the original NODES receipt, even when the
        # request serializer sorts dictionary keys (n10 precedes n2 there).
        candidates = {f"{n['node_id']}.u{i}.q{j}": candidate
            for n in registry for i, unit in enumerate(n['units'], 1)
            for j, candidate in enumerate(unit['unknowns'], 1)}
        if author_profile in {OCCURRENCE_V11_PROFILE, *FACT_REFERENCE_PROFILES}:
            candidates = {f"q{i}/{candidate['source_quote'][-8:]}": candidate
                          for i, candidate in enumerate(candidates.values(), 1)}
        if material.get('qualification_candidates') != candidates:
            raise ValueError('semantic_v7_qualification_registry_unbound')
        originals = {f['field']: f['text'] for f in material['fields']}
        review = {}
        closed = obj(dict(status=dict(type='string', enum=['STATED', 'EARLIER', 'DUPLICATE'])))
        stated = _semantic_recorded_actions(material) if author_profile in {OCCURRENCE_V11_PROFILE, *FACT_REFERENCE_PROFILES} else set()
        if author_profile in {OCCURRENCE_V17_PROFILE, OCCURRENCE_V18_PROFILE, OCCURRENCE_V19_PROFILE, OCCURRENCE_V20_PROFILE, OCCURRENCE_V21_PROFILE, OCCURRENCE_V22_PROFILE, OCCURRENCE_V23_PROFILE, OCCURRENCE_V24_PROFILE}:
            stated.update(_semantic_choice_module().recorded_non_actions(material))
        for ref, candidate in candidates.items():
            source = originals[candidate['source_field']]
            quote = candidate['source_quote']
            options = list(dict.fromkeys(q for q in [quote, *_semantic_sentence_quotes(quote),
                *_semantic_sentence_quotes(quote, qualification_tails=True)]
                if 0 <= quote.find(q) == quote.rfind(q) and 0 <= source.find(q) == source.rfind(q)))
            if quote not in options:
                raise ValueError('semantic_v7_qualification_quote_unbound')
            options = [q for q in options if (candidate['source_field'], q.rstrip('。．.')) not in stated]
            if not options:
                review[ref] = closed
                continue
            opened = obj(dict(status=dict(type='string', enum=['OPEN']),
                source_quote=dict(type='string', enum=options)))
            review[ref] = dict(oneOf=[closed, opened])
        properties['qualification_review'] = obj(review)
    properties.update(edges=dict(type='array', items=edge, maxItems=0 if leaf else 48), overview=obj(overview))
    reading = material.get('primary_structure_reading')
    if reading in ('karen.v1', 'karen.v2', 'karen.v3') and author_profile == OCCURRENCE_V24_PROFILE and not leaf:
        anchors = [f"{node['node_id']}.u{i}.e{j}" for node in registry
                   for i, unit in enumerate(node['units'], 1) for j in range(1, len(unit['evidence']) + 1)]
        fields = dict(anchors=dict(type='array', minItems=1, maxItems=min(4, len(anchors)),
                                   items=dict(type='string', enum=anchors)),
                      scope=dict(type='string', enum=['in_this_record', 'self_report', 'across_records']))
        if reading == 'karen.v3':
            fields['decision_factor'] = text(32)
        if reading in ('karen.v2', 'karen.v3'):
            fields.update(criterion=text(160), case_reading=text(200), heading=text(60))
        else:
            fields.update(heading=text(60), reading=text(360))
        properties['primary_structures'] = dict(type='array', items=obj(fields), maxItems=3)
    return root(phase, properties)


def _semantic_choice_module():
    # The private inference server is also used as a standalone script. Only
    # this profile needs its matching source contract from the same release.
    from importlib.util import module_from_spec, spec_from_file_location
    path = Path(__file__).resolve().parents[1] / 'services/ai_inference/analysis_plan_source_choices.py'
    spec = spec_from_file_location('cocolon_plan_source_choices', path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _semantic_plan_choice_view(material):
    return _semantic_choice_module().restore_view(material)


@lru_cache(maxsize=1)
def _semantic_merge_wire_module():
    from importlib.util import module_from_spec, spec_from_file_location
    path = Path(__file__).resolve().parents[1] / 'services/ai_inference/analysis_merge_wire.py'
    spec = spec_from_file_location('cocolon_analysis_merge_wire', path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _semantic_merge_prefix_offset(profile, material, messages, prompt_tokens):
    if (profile == 'event_plan' and isinstance(material, dict)
            and 'merge_wire_version' in material
            and _semantic_merge_wire_module().is_compact(messages)):
        return prompt_tokens
    return 0


def _semantic_merge_tuple_output(messages):
    material = json.loads(messages[1]['content'])
    return (isinstance(material, dict) and 'merge_wire_version' in material
            and material['merge_wire_version'] in _semantic_merge_wire_module().OUTPUT_VERSIONS)


def _merge_record_anchors(messages):
    material = json.loads(messages[1]['content'])
    if not isinstance(material, dict) or 'merge_wire_version' not in material:
        return False
    wire = _semantic_merge_wire_module()
    return material['merge_wire_version'] in (wire.RECORD_VERSION, *wire.OUTPUT_VERSIONS)


def _semantic_constraint_messages(messages):
    """Check the original source bindings while the model reads the compact request."""
    material = json.loads(messages[1]['content'])
    if isinstance(material, dict) and (
            'merge_wire_version' in material or 'merge_original_messages_sha256' in material):
        return _semantic_merge_wire_module().legacy_messages(messages, choice_module=_semantic_choice_module())
    return messages


def _compact_merge_model_messages(messages, material):
    """Keep leaf integrity receipts on the validated wire, outside the model context."""
    receipts = material.get('leaf_receipts')
    if type(receipts) is not list or not receipts:
        return messages
    keys = {'leaf_request_ref', 'messages_sha256', 'response_sha256'}
    for receipt in receipts:
        if (type(receipt) is not dict or set(receipt) != keys
                or any(type(receipt[key]) is not str for key in keys)
                or re.fullmatch(r'analysis-semantic-stage:[a-f0-9]{64}', receipt['leaf_request_ref']) is None
                or any(re.fullmatch(r'[a-f0-9]{64}', receipt[key]) is None
                       for key in ('messages_sha256', 'response_sha256'))):
            return messages
    visible = {key: value for key, value in material.items() if key != 'leaf_receipts'}
    return [messages[0], dict(messages[1], content=_semantic_merge_wire_module().compact_json(visible))]


def semantic_output_schema(messages):
    """Constrain protocol and source quotes; meanings remain model-generated."""
    if (type(messages) is not list or len(messages) != 2
            or messages[1].get('role') != 'user'):
        raise ValueError('semantic_material_invalid')
    wire_version = json.loads(messages[1]['content']).get('merge_wire_version')
    bound_titles = wire_version is not None and wire_version in _semantic_merge_wire_module().TITLE_VERSIONS
    merge_anchors = _merge_record_anchors(messages)
    messages = _semantic_constraint_messages(messages)
    material = json.loads(messages[1]['content'])
    if type(material) is dict and material.get('model_schema') == IF_CANDIDATE_SCHEMA:
        return _if_output_schema(material)
    if material.get('author_profile') in {OCCURRENCE_V11_PROFILE, *FACT_REFERENCE_PROFILES} and material.get('author_phase') == 'PLAN':
        original, choices, allowed = _semantic_plan_choice_view(material)
        inverse = {}
        for (field, key), quote in choices.items():
            inverse.setdefault((field, quote), []).append(key)
        pairs = []
        for f in original['fields']:
            number = f['field']
            quotes = [key for q in sorted(allowed[number]) for key in inverse.get((number, q), [q])]
            if quotes:
                pairs.append(dict(type='object', properties=dict(quote=dict(type='string', enum=quotes),
                    field=dict(type='integer', enum=[number])), required=['quote', 'field'], additionalProperties=False))
        if not pairs:
            raise ValueError('semantic_quotes_unavailable')
        owners = _semantic_choice_module().record_plan_owners(original,
            {field for field, options in allowed.items() if options}, merge_anchors=merge_anchors)
        return _semantic_node_local_v4_schema(material, pairs, [], record_owners=owners)
    fields = material.get('fields')
    if type(fields) is not list or not fields:
        raise ValueError('semantic_fields_invalid')
    stage = material.get('history_stage', {}).get('kind')
    history, leaf = stage in {'LEAF', 'MERGE'}, stage == 'LEAF'
    pairs, seen, unknown_pairs = [], set(), []
    event_v2 = material.get('model_schema') == EVENT_PLAN_V2_SCHEMA
    node_local = material.get('model_schema') in {NODE_LOCAL_V3_SCHEMA, NODE_LOCAL_V4_SCHEMA}
    source_qualified = event_v2 or node_local
    quoted_records, correction_fields = set(), 0
    full_actions = ({field: text for field, text, _ in _semantic_choice_module().compact_action_pairs(material).values()}
                    if material.get('author_profile') in {OCCURRENCE_V18_PROFILE, OCCURRENCE_V19_PROFILE, OCCURRENCE_V20_PROFILE, OCCURRENCE_V21_PROFILE, OCCURRENCE_V22_PROFILE, OCCURRENCE_V23_PROFILE, OCCURRENCE_V24_PROFILE} else {})
    for field in fields:
        number, original = field.get('field'), field.get('text')
        if type(number) is not int or number < 1 or number in seen or type(original) is not str:
            raise ValueError('semantic_field_invalid')
        seen.add(number)
        # Long fields stay complete in messages. Offer real, unique spans
        # within the existing quote budget rather than changing any source.
        # Upstream enum parsing does not round-trip every JSON escape. Select
        # literal spans between those characters, without altering material.
        fragments = re.findall(r'[^"\\\x00-\x1f]+', original)
        spans = [fragment[start:start + 4000].strip() for fragment in fragments
            for start in range(0, len(fragment), 2000)]
        # A map correction requires its complete explanation at admission.
        # Other fields can quote a unique sentence inside a long paragraph.
        if field.get('source_role') != 'USER_ANALYSIS_MAP_CORRECTION':
            sentences = _semantic_sentence_quotes(original)
            short = [span for span in sentences if len(span) <= 160] if leaf else []
            # Only the private leaf reading is compact. Its complete input is
            # unchanged, and fields without a short sentence keep old options.
            spans = short if short else spans + sentences
            if source_qualified:
                # Reuse sentence boundaries rather than asking for whole
                # paragraphs repeatedly. Full source remains in messages.
                compact = [span for span in sentences if len(span) <= 240]
                spans = compact if compact else spans
        if source_qualified:
            sentences = _semantic_sentence_quotes(original)
            qualifications = list(sentences)
            for left, right in zip(sentences, sentences[1:]):
                start = original.index(left)
                end = original.index(right) + len(right)
                qualifications.append(original[start:end])
            qualifications = list(dict.fromkeys(span for span in qualifications
                if 0 < len(span) <= 240 and original.count(span) == 1
                and not re.search(r'["\\\x00-\x1f]', span)))
            if field.get('source_role') != 'USER_ANALYSIS_MAP_CORRECTION':
                # A qualification that retains its antecedent must also be
                # selectable as one enclosing event root, not two fragments.
                spans = list(dict.fromkeys(spans + qualifications))
            if (material.get('author_profile') in {OCCURRENCE_V4_PROFILE, OCCURRENCE_V5_PROFILE, OCCURRENCE_V6_PROFILE, OCCURRENCE_V7_PROFILE, OCCURRENCE_V8_PROFILE, *SOURCE_CUED_PROFILES}
                    and material.get('author_phase') == 'NODES'):
                # Add only possible unknowns. PLAN/assigned_evidence keeps the
                # full root containing the known context and its qualification.
                qualifications = list(dict.fromkeys(qualifications
                    + _semantic_sentence_quotes(original, qualification_tails=True)))
            if qualifications:
                unknown_pairs.append(dict(type='object', properties=dict(
                    source_quote=dict(type='string',enum=qualifications),
                    source_field=dict(type='integer',enum=[number])),
                    required=['source_quote','source_field'],additionalProperties=False))
        if number in full_actions:
            spans.append(full_actions[number])
        spans = list(dict.fromkeys(span for span in spans if span and original.count(span) == 1
            and not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', span)))
        if spans:
            pairs.append(dict(type='object', properties=dict(quote=dict(type='string', enum=spans),
                field=dict(type='integer', enum=[number])), required=['quote', 'field'], additionalProperties=False))
            if type(field.get('record')) is int and field['record'] > 0:
                quoted_records.add(field['record'])
            if field.get('source_role') == 'USER_ANALYSIS_MAP_CORRECTION':
                correction_fields += 1
    if not pairs:
        raise ValueError('semantic_quotes_unavailable')
    if material.get('model_schema') == EVENT_PLAN_SCHEMA:
        return _semantic_event_plan_schema(pairs, leaf=leaf)
    if event_v2:
        return _semantic_event_plan_v2_schema(pairs, unknown_pairs, leaf=leaf)
    if material.get('model_schema') == NODE_LOCAL_V4_SCHEMA:
        return _semantic_node_local_v4_schema(material, pairs, unknown_pairs, leaf=leaf, bound_titles=bound_titles,
            ordered_titles=_semantic_choice_module().source_ordered_merge(wire_version))
    if node_local:
        return _semantic_node_local_v3_schema(pairs, unknown_pairs, leaf=leaf)
    def text(maximum):
        return dict(type='string', minLength=1, maxLength=maximum)
    def obj(properties):
        return dict(type='object', properties=properties, required=list(properties), additionalProperties=False)
    # Keep enough slots for every original-record anchor and every mandatory
    # whole correction, with two roots per leaf node. This is not final layout.
    node_limit = (min(24, max(2, len(quoted_records),
        (len(quoted_records) + correction_fields + 1) // 2)) if leaf else 24)
    title_limit = 36 if leaf else 60 if history else 80
    node_ids = ['n' + str(i) for i in range(1, 25)]
    node = obj(dict(node_id=dict(type='string', enum=node_ids),
        node_kind=dict(type='string', enum=['SELF_POSITION', 'TARGET_MEANING', 'CHOICE_OUTPUT', 'STATE_CONTEXT']),
        title=text(title_limit), summary=text(100 if leaf else 160 if history else 400),
        explanation=text(240 if leaf else 420 if history else 3000),
        perspective=dict(type='string', enum=['SELF', 'OBSERVED_INTERACTION']),
        unknowns=dict(type='array', items=text(160 if leaf else 240 if history else 500), maxItems=4),
        evidence=dict(type='array', items=dict(oneOf=pairs), minItems=1, maxItems=2 if leaf else 4)))
    # Select a real source before interpreting it. Receiver keys and the
    # full source text stay unchanged; this is private decoding order.
    properties = node['properties']
    node = obj(dict(evidence=properties['evidence'], **{
        key: value for key, value in properties.items() if key != 'evidence'}))
    edge = obj({'from': dict(type='string', enum=node_ids), 'to': dict(type='string', enum=node_ids),
        'relation_kind': dict(type='string', enum=['SELF_OUTSIDE_GAP', 'CRITERION_EXPRESSION', 'CONTEXT_CONTRAST', 'SHARED_MEANING']),
        'label': text(60 if history else 80), 'explanation': text(360 if history else 1800)})
    properties = dict(schema_version=dict(type='string', enum=['cocolon.analysis.semantic_map.model.v2']),
        overview=obj(dict(title=text(title_limit), summary=text(160 if leaf else 480 if history else 2000))),
        nodes=dict(type='array', items=node, minItems=1, maxItems=node_limit),
        edges=dict(type='array', items=edge, maxItems=0 if leaf else 48))
    # A summary can condition on the completed meanings and relations.
    # All receiver keys, source options and profile capacities stay unchanged.
    properties = {key: properties[key] for key in ('schema_version', 'nodes', 'edges', 'overview')}
    return obj(properties)


def _ordered_source_json_schema_parser(schema, config):
    """Preserve exact JSON-escaped source quotes and ordered object tuples.

    The pinned upstream parser compares decoded enum strings to raw JSON
    characters. Isolate its namespace so this correction cannot change the
    ordinary Analysis or Piece parsers. No generated text is rewritten.
    """
    import importlib.util
    from lmformatenforcer import jsonschemaparser as upstream
    from lmformatenforcer.characterlevelparser import StringParser, UnionParser

    spec = importlib.util.spec_from_file_location('lmformatenforcer._cocolon_if_jsonschema', upstream.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    alphabet = frozenset(config.alphabet)

    def enum_literal(value):
        raw = json.dumps(value, ensure_ascii=False)
        return ''.join(char if char != '\ufffd' and (ord(char) < 128 or char in alphabet)
            else json.dumps(char, ensure_ascii=True)[1:-1] for char in raw)

    class ExactJsonEnum(module.StringParsingState):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.exact = (UnionParser([StringParser(enum_literal(value))
                for value in self.allowed_strings]) if self.allowed_strings
                and self.require_opening_quote and self.require_closing_quote else None)
            self.raw_prefix = ''

        def _clone(self):
            result = type(self)(self.root, self.allowed_strings, self.require_opening_quote,
                self.require_closing_quote, self.min_length, self.max_length, self.pattern, self.regex_parser)
            for key in ('parsed_string', 'seen_opening_quote', 'seen_closing_quote', 'exact', 'raw_prefix'):
                setattr(result, key, getattr(self, key))
            return result

        def add_character(self, char):
            if self.exact is None:
                return super().add_character(char)
            if (not self.seen_opening_quote or self.seen_closing_quote) and char in module.WHITESPACE_CHARACTERS:
                return self
            result = self._clone()
            result.exact = self.exact.add_character(char)
            result.raw_prefix += char
            result.seen_opening_quote = True
            result.seen_closing_quote = result.exact.can_end()
            result.parsed_string = json.loads(result.raw_prefix) if result.seen_closing_quote else result.raw_prefix[1:]
            return result

        def get_allowed_characters(self):
            if self.exact is None:
                return super().get_allowed_characters()
            if self.seen_closing_quote:
                return module.WHITESPACE_CHARACTERS
            return self.exact.get_allowed_characters() + (module.WHITESPACE_CHARACTERS if not self.seen_opening_quote else '')

    def is_object_slot(item):
        return item.type == 'object' or bool(item.oneOf) and all(
            part.type == 'object' for part in item.oneOf)

    class EmptyAwareList(module.ListParsingState):
        def add_character(self, char):
            if isinstance(self.list_member_type, list):
                # Only explicitly fixed object tuples use this path.
                if not self.list_member_type or any(not is_object_slot(item) for item in self.list_member_type):
                    raise ValueError('source_object_tuple_invalid')
                result = module.PrimitiveParsingState.add_character(self, char)
                if char == '[':
                    result.seen_list_opener = True
                    result.root.context.active_parser.object_stack.append(
                        module.get_parser(result.root, result.list_member_type[0]))
                elif char == ',' and not result.seen_list_closer:
                    result.num_items_seen += 1
                    result.root.context.active_parser.object_stack.append(
                        module.get_parser(result.root, result.list_member_type[result.num_items_seen]))
                elif char == ']':
                    result.seen_list_closer = True
                return result
            if char == '[' and self.max_items == 0 and not self.seen_list_opener:
                # Upstream otherwise pushes an item parser even for maxItems=0.
                result = self._clone()
                result.parsed_string += char
                result.seen_list_opener = True
                return result
            return super().add_character(char)

    module.StringParsingState = ExactJsonEnum
    module.ListParsingState = EmptyAwareList
    generic_get_parser = module.get_parser
    def ordered_get_parser(root, value):
        prefix = value.extras.get('prefixItems') if value.type == 'array' else None
        if prefix is not None:
            if (type(prefix) is not list or not prefix
                    or value.minItems != len(prefix) or value.maxItems != len(prefix)):
                raise ValueError('source_object_tuple_invalid')
            members = [module.JsonSchemaObject(**item) for item in prefix]
            if any(not is_object_slot(item) for item in members):
                raise ValueError('source_object_tuple_invalid')
            return EmptyAwareList(root, members, len(members), len(members))
        return generic_get_parser(root, value)
    module.get_parser = ordered_get_parser
    return module.JsonSchemaParser(schema, config=config)


def _if_json_schema_parser(schema, config):
    return _ordered_source_json_schema_parser(schema, config)


def _lmfe_object_tuples(schema):
    # The native LMFE schema model reads prefixItems from extras but cannot
    # validate draft-07 list-valued items. The transport grammar stays draft-07.
    translated = dict(schema)
    if 'properties' in schema:
        translated['properties'] = {name: _lmfe_object_tuples(spec)
                                    for name, spec in schema['properties'].items()}
    if type(schema.get('items')) is list:
        translated['prefixItems'] = [_lmfe_object_tuples(item) for item in schema['items']]
        translated['items'] = False
        del translated['additionalItems']
    return translated


@lru_cache(maxsize=512)
def _fact_escape_examples(start, end, *, numeric=False):
    """ASCII controls syntax. Other scalars affect a fact as a word, space, or symbol."""
    ascii_values = list(range(start, min(end, 127) + 1))
    examples = {}
    for code in range(max(start, 128), end + 1):
        char = chr(code)
        kind = ((char.isalpha(), char.isdigit(), char.isalnum(), char.isspace()) if numeric
                else (char.isalnum(), char.isspace()))
        examples.setdefault(kind, code)
        if len(examples) == (5 if numeric else 3):
            break
    return tuple(ascii_values + list(examples.values()))


def _semantic_unique_json_schema_parser(schema, config, *, record_fields=None, bound_node_ids=(),
                                        unique_qualifications=False, endpoint_nodes=(), unique_allocations=False,
                                        plan_source_texts=None, plan_choice_quotes=None, overview_sources=None, protect_visible=False,
                                        compare_title_end_marks=False, record_owners=(), compact_pairs=(), reading_regions=(), required_sources=None, merge_anchors=False, action_sources=(),
                                        reserved_free_source_pairs=()):
    """Bind graph references and unique source/quote pairs while decoding.

    The pinned parser does not enforce JSON Schema uniqueItems. Use an isolated
    namespace, as for IF, so evidence selection stays immutable across decoder
    branches and cannot change ordinary Piece/IF or the installed library.
    """
    import importlib.util
    from copy import deepcopy
    from lmformatenforcer import jsonschemaparser as upstream
    spec = importlib.util.spec_from_file_location(
        'lmformatenforcer._cocolon_semantic_unique_jsonschema', upstream.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    from copy import copy
    from lmformatenforcer.characterlevelparser import StringParser, UnionParser
    alphabet = frozenset(config.alphabet)
    record_fields = dict(record_fields or {})
    required_records = frozenset(record_fields.values())
    paired_check = _semantic_choice_module().paired_original_root if compact_pairs else None
    marker = schema.get('properties', {}).get('schema_version', {}).get('enum')
    plan_only = marker == [NODE_LOCAL_V4_SCHEMA + '.plan']
    relations_only = marker == [NODE_LOCAL_V4_SCHEMA + '.relations']
    node_local = marker == [NODE_LOCAL_V3_SCHEMA] or plan_only or relations_only
    plan_choice_quotes = plan_choice_quotes or {}
    def evidence_pair_key(field, quote):
        return field, plan_choice_quotes.get((field, quote), quote)

    if unique_allocations:
        units_schema = schema['properties']['nodes']['items']['properties']['units']
        roots_schema = units_schema['items']['properties']['evidence']
        plan_roots = tuple(dict.fromkeys(evidence_pair_key(part['properties']['field']['enum'][0], quote)
            for part in roots_schema['items']['oneOf'] for quote in part['properties']['quote']['enum']))
        if plan_source_texts is not None:
            # A short quote and an extended quote from the same start identify the same lead.
            lead_positions = {(field, quote): (field, plan_source_texts[field].index(quote))
                              for field, quote in plan_roots}

    missing_sources_in = _semantic_choice_module().missing_plan_sources if required_sources else None

    def uncovered_sources(graph):
        return missing_sources_in(required_sources, (*graph.previous_allocations, graph.plan_allocation))

    def can_add_root(allocation, previous):
        # Search only while a prefix could finish as an already completed node.
        # One distinct complete allocation is enough, even if every root is shared.
        roots = allocation[-1]
        return len(roots) < roots_schema['maxItems'] and any(
            can_finish(allocation[:-1] + (roots + (pair,),), previous)
            for pair in plan_roots if pair not in roots)

    def can_close_unit(allocation, previous):
        return (allocation not in previous or len(allocation) < units_schema['maxItems']
            and can_add_root(allocation + ((),), previous))

    def can_finish(allocation, previous):
        if plan_source_texts is not None and len(allocation) == 1 and len(allocation[0]) == 1:
            lead = lead_positions[allocation[0][0]]
            return all(lead != lead_positions[node[0][0]] for node in previous)
        return can_close_unit(allocation, previous) or can_add_root(allocation, previous)

    endpoint_titles = {node['node_id']: node['title'] for node in endpoint_nodes}
    cue_edges = relations_only and 'from_source' in schema['properties']['edges']['items']['properties']
    unit_cues = {f"{node['node_id']}.u{i}": list(dict.fromkeys(cue for root in unit['evidence']
                 for cue in _semantic_source_cues(root['quote'])))
                 for node in endpoint_nodes for i, unit in enumerate(node['units'], 1)} if cue_edges else {}
    reserved_pairs = frozenset(reserved_free_source_pairs)
    endpoint_sources = {node: tuple((node, ref, cue) for ref, cues in unit_cues.items()
        if ref.partition('.')[0] == node for cue in cues) for node in endpoint_titles} if reserved_pairs else {}

    def restrict_free_edge_sources(parser):
        return reserved_pairs and not getattr(parser.root.context, 'reading_explicit_comparison', False)

    def free_source_pairs(left, right, edge=None):
        def choices(node, unit, cue):
            return (source for source in endpoint_sources[node]
                    if (unit is None or source[1] == unit) and (cue is None or source[2] == cue))
        start = choices(left, edge.selected_from_unit if edge else None, edge.selected_from_source if edge else None)
        end = tuple(choices(right, edge.selected_to_unit if edge else None, edge.selected_to_source if edge else None))
        return ((a, b) for a in start for b in end if (a, b) not in reserved_pairs)
    closer_rules = _semantic_choice_module() if protect_visible else None
    label_alphabet = ''.join(c for c in config.alphabet if ord(c) >= 32 and c not in '"\\')

    def enum_literal(value):
        raw = json.dumps(value, ensure_ascii=False)
        return ''.join(char if char != '\ufffd' and (ord(char) < 128 or char in alphabet)
            else json.dumps(char, ensure_ascii=True)[1:-1] for char in raw)

    class ExactJsonEnum(module.StringParsingState):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.exact = (UnionParser([StringParser(enum_literal(value))
                for value in self.allowed_strings]) if self.allowed_strings
                and self.require_opening_quote and self.require_closing_quote else None)
            self.raw_prefix = ''

        def _clone(self):
            # Enum branches and string states are immutable across transitions.
            return copy(self)

        def add_character(self, char):
            if self.exact is None:
                return super().add_character(char)
            if (not self.seen_opening_quote or self.seen_closing_quote) and char in module.WHITESPACE_CHARACTERS:
                return self
            result = self._clone()
            result.exact = self.exact.add_character(char)
            result.raw_prefix += char
            result.seen_opening_quote = True
            result.seen_closing_quote = result.exact.can_end()
            result.parsed_string = json.loads(result.raw_prefix) if result.seen_closing_quote else result.raw_prefix[1:]
            return result

        def get_allowed_characters(self):
            if self.exact is None:
                return super().get_allowed_characters()
            if self.seen_closing_quote:
                return module.WHITESPACE_CHARACTERS
            return self.exact.get_allowed_characters() + (module.WHITESPACE_CHARACTERS if not self.seen_opening_quote else '')

    module.StringParsingState = ExactJsonEnum

    class EndpointLabel(module.PrimitiveParsingState):
        """Keep both endpoint titles out of this label, including JSON escape spellings."""
        def __init__(self, root, titles, maximum):
            super().__init__(root)
            self.titles = titles
            self.maximum = maximum
            self.minimum = 1
            self.source_runs = None
            self.opened = self.closed = False
            self.raw = self.text = self.escape = ''

        def can_end(self):
            return self.closed

        def bound(self, text):
            return self.source_runs is None or closer_rules.visible_closers_bound(text, self.source_runs)

        def forbidden(self, text):
            return text in self.titles

        def still_guarded(self, text):
            return any(title.startswith(text) for title in self.titles)

        def final_content(self, text, alphabet):
            for title in self.titles:
                if len(title) == self.maximum and title[:-1] == text:
                    alphabet = alphabet.replace(title[-1], '')
            return alphabet

        @property
        def guarded_shortcut(self):
            return (self.opened and not self.closed and not self.escape
                    and len(self.text) < self.maximum and not (self.text and '\ud800' <= self.text[-1] <= '\udbff')
                    and getattr(self.root.context, 'guard_endpoint_label_tokens', False))

        def get_allowed_characters(self):
            if self.closed:
                return ''
            if not self.opened:
                return '"' + module.WHITESPACE_CHARACTERS
            if self.escape:
                if self.escape == '\\':
                    choices = '"\\/bfnrtu'
                else:
                    choices = '0123456789abcdefABCDEF'
                # A high surrogate at the length limit only has room for its
                # low surrogate. Prefixes of that second escape stay viable.
                if self.text and '\ud800' <= self.text[-1] <= '\udbff' and len(self.text) == self.maximum:
                    if self.escape == '\\':
                        return 'u'
                    if self.escape == '\\u':
                        return 'dD'
                    if len(self.escape) == 3:
                        return 'cCdDeEfF'
                if self.escape == '\\' or len(self.escape) == 5:
                    for char in choices:
                        if self.escape == '\\' and char == 'u':
                            continue
                        decoded = json.loads('"' + self.raw + char + '"')
                        if (len(decoded) > self.maximum or len(decoded) == self.maximum and self.forbidden(decoded)
                                or decoded[-1:] in ('}', ']') and not self.bound(decoded)):
                            choices = choices.replace(char, '')
                return choices
            chars = '"' if len(self.text) >= self.minimum and not self.forbidden(self.text) else ''
            if len(self.text) < self.maximum:
                content = label_alphabet
                if self.source_runs is not None:
                    for closer in '}]':
                        if not self.bound(self.text + closer):
                            content = content.replace(closer, '')
                if len(self.text) + 1 == self.maximum:
                    content = self.final_content(self.text, content)
                chars += content + '\\'
            elif self.text and '\ud800' <= self.text[-1] <= '\udbff':
                chars += '\\'
            return chars

        def add_character(self, char):
            result = copy(self)
            if not result.opened:
                result.opened = char == '"'
                return result
            if not result.escape and char == '"':
                result.closed = True
                return result
            result.raw += char
            if result.escape:
                result.escape += char
                if result.escape.startswith('\\u') and len(result.escape) < 6:
                    return result
                result.escape = ''
            elif char == '\\':
                result.escape = char
                return result
            result.text = json.loads('"' + result.raw + '"')
            if result.source_runs is not None or result.still_guarded(result.text):
                return result
            if result.text and '\ud800' <= result.text[-1] <= '\udbff':
                return result
            # Further characters cannot turn a different prefix into a title.
            # Only here may the ordinary LMFE free-text shortcut resume.
            ordinary = module.StringParsingState(result.root, [], True, True, 1, result.maximum)
            ordinary.seen_opening_quote = True
            ordinary.parsed_string = result.text
            return ordinary

    class SourceTitle(EndpointLabel):
        """Compare a multi-record title to one-record evidence through its ending."""
        def forbidden(self, text):
            return closer_rules.source_title_key(text) in self.titles

        def still_guarded(self, text):
            return self.forbidden(text) or super().still_guarded(text)

        def final_content(self, text, alphabet):
            if self.forbidden(text):
                alphabet = alphabet.translate(dict.fromkeys(map(ord, closer_rules.TITLE_END_MARKS)))
            # A nonseparator can match a normalized title only as its final character.
            for title in self.titles:
                if title[:-1] == text:
                    alphabet = alphabet.replace(title[-1], '')
            return alphabet

    class OverviewTitle(SourceTitle):
        def __init__(self, root, titles, maximum, phrases):
            super().__init__(root, titles, maximum)
            self.phrases = phrases

        def forbidden(self, text):
            return super().forbidden(text) or self.phrases.omits_record(text)

        def final_content(self, text, alphabet):
            alphabet = super().final_content(text, alphabet)
            for char in self.phrases.end_chars:
                if char in alphabet and self.phrases.omits_record(text + char):
                    alphabet = alphabet.replace(char, '')
            return alphabet

    class GroundedOverview(OverviewTitle):
        def __init__(self, root, titles, maximum, phrases, scope):
            super().__init__(root, titles, maximum, phrases)
            self.scope = scope
            self.required_tail = None

        def forbidden(self, text):
            return (text != self.scope.neutral
                    and (not self.scope.accepts(text) or super().forbidden(text)))

        def get_allowed_characters(self):
            if self.required_tail is not None:
                return self.required_tail.get_allowed_characters()
            return super().get_allowed_characters()

        def add_character(self, char):
            if self.required_tail is not None:
                result = copy(self)
                result.required_tail = self.required_tail.add_character(char)
                result.closed = result.required_tail.can_end()
                return result
            result = super().add_character(char)
            if not result.opened or result.closed or result.escape:
                return result
            tail = result.scope.completion(result.text)
            reserve = 1 if result.text or not tail else 2
            if tail is not None and len(result.text) + len(tail) + reserve <= result.maximum:
                return result
            # Reserve a complete source-supported path before the 80-character
            # title fills up. A neutral heading remains available even when two
            # originals have no independently identifiable words.
            choices = []
            if tail is not None and len(result.text) + len(tail) <= result.maximum:
                choices.append(tail)
            if result.scope.neutral.startswith(result.text):
                choices.append(result.scope.neutral[len(result.text):])
            if not choices:
                raise ValueError('semantic_overview_title_continuation_unavailable')
            result.required_tail = UnionParser([StringParser(enum_literal(value)[1:]) for value in choices])
            return result

    class OverviewProposal(EndpointLabel):
        """Retain the decoded private proposal for the following final title choice."""
        def still_guarded(self, text):
            return True

        def add_character(self, char):
            result = super().add_character(char)
            if result.closed:
                stack = result.root.context.active_parser.object_stack
                overview = stack[-2].clone()
                overview.title_proposal = result.text
                stack[-2] = overview
            return result

    class FactProse(EndpointLabel):
        """Only intercept a whole unmatched numeric handle. Ordinary prose stays free."""
        assigned_source = None
        source_bound_keys = False
        source_bound_members = False

        def forbidden(self, text):
            value = text.strip()
            if self.assigned_source is not None:
                if re.fullmatch(r'@[0-9]+', value):
                    if value in closer_rules.literal_fact_handles(self.assigned_source):
                        return False
                    return text != value or value not in self.titles
                return (not closer_rules.source_fact_text(text, self.assigned_source)
                        or self.source_bound_keys and not closer_rules.source_fact_keys_bound(text, self.assigned_source)
                        or self.source_bound_members and not (closer_rules.source_fact_members_bound(text, self.assigned_source)
                            and closer_rules.source_fact_numeric_bound(text, self.assigned_source)))
            return re.fullmatch(r'@[1-9][0-9]*', value) is not None and value not in self.titles

        def bound(self, text):
            if self.source_bound_members and closer_rules.fact_starts_with_member(text):
                return any(not self.forbidden(text + tail[:i])
                           for tail in closer_rules.fact_member_suffixes(text, self.assigned_source, self.maximum)
                           for i in range(len(tail) + 1))
            return (super().bound(text) and (self.assigned_source is None or not text.endswith('>')
                    or closer_rules.source_markup_bound(text, self.assigned_source))
                    and (not self.source_bound_keys or not text.endswith('/')
                         or closer_rules.source_fact_keys_bound(text, self.assigned_source))
                    and (not self.source_bound_members or closer_rules.source_fact_members_bound(text, self.assigned_source)))

        def get_allowed_characters(self):
            if self.assigned_source is None or not self.opened or self.closed:
                return super().get_allowed_characters()
            high = bool(self.text and 0xd800 <= ord(self.text[-1]) <= 0xdbff)
            if high and not self.escape:
                return '\\'
            if high and self.escape == '\\':
                return 'u'
            quoted_member = self.source_bound_members and closer_rules.fact_starts_with_member(self.text)
            if self.escape.startswith('\\u') and (quoted_member or high or self.escape[2:3].lower() == 'd'
                                                       or len(self.text) + 1 == self.maximum):
                # Keep an escape prefix only if a completed scalar can still end
                # the field at its limit. A surrogate pair consumes one scalar.
                digits = self.escape[2:]
                return ''.join(c for c in '0123456789abcdefABCDEF'
                               if self.escape_can_finish(digits + c, high))
            allowed = super().get_allowed_characters()
            if self.escape and len(self.escape) == 5:
                return ''.join(c for c in allowed if self.bound(json.loads('"' + self.raw + c + '"')))
            if self.source_bound_keys and self.escape in ('', '\\') and '/' in allowed and not self.bound(self.text + '/'):
                allowed = allowed.replace('/', '')
            if not self.escape and '>' in allowed and not self.bound(self.text + '>'):
                allowed = allowed.replace('>', '')
            if self.source_bound_members:
                if not self.escape:
                    if quoted_member:
                        # The prefix is now a source quotation. Keep only actual next
                        # characters; closing the JSON string is handled by forbidden().
                        subsequent = {tail[0] for tail in closer_rules.fact_member_suffixes(
                            self.text, self.assigned_source, self.maximum) if tail}
                        viable = {c for c in subsequent if self.bound(self.text + c)}
                        if viable:
                            viable.add('\\')
                        viable.add('"')  # The closing delimiter was checked by forbidden().
                        allowed = ''.join(c for c in allowed if c in viable)
                    else:
                        for c in "':{[}]":
                            if c in allowed and not self.bound(self.text + c):
                                allowed = allowed.replace(c, '')
                elif self.escape == '\\':
                    escaped = {'"': '"', '/': '/', '\\': '\\', 'b': '\b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t'}
                    allowed = ''.join(c for c in allowed if c == 'u' or self.bound(self.text + escaped[c]))
            return allowed

        def escape_can_finish(self, digits, high):
            lo = int(digits.ljust(4, '0'), 16)
            hi = int(digits.ljust(4, 'f'), 16)
            base = self.text[:-1] if high else self.text
            if high:
                offset = 0x10000 + (ord(self.text[-1]) - 0xd800) * 1024 - 0xdc00
                intervals = [(max(lo, 0xdc00) + offset, min(hi, 0xdfff) + offset)]
            else:
                # Test directly encoded scalars before supplementary planes.
                first, last = max(lo, 0xd800), min(hi, 0xdbff)
                intervals = [(lo, min(hi, 0xd7ff)), (max(lo, 0xe000), hi),
                             (0x10000 + (first-0xd800)*1024, 0x10000 + (last-0xd800+1)*1024-1)]
            for start, end in intervals:
                if end < start:
                    continue
                # Literal source characters can also complete a source-supported
                # tag or symbol. Other non-ASCII characters of one class are
                # equivalent for this upper-bound check.
                samples = _fact_escape_examples(start, end, numeric=self.source_bound_members)
                source = (ord(c) for c in self.assigned_source if start <= ord(c) <= end)
                for code in (*samples, *source):
                    value = base + chr(code)
                    if self.bound(value) and (len(value) < self.maximum or not self.forbidden(value)):
                        return True
            return False

        def still_guarded(self, text):
            value = text.strip()
            return not value or value == '@' or re.fullmatch(r'@[1-9][0-9]*', value) is not None

        def final_content(self, text, alphabet):
            return ''.join(c for c in alphabet if not self.forbidden(text + c))

    if endpoint_titles or protect_visible:
        ordinary_shortcut = module.JsonSchemaParser.shortcut_key
        def shortcut(parser):
            current = parser.object_stack[-1] if parser.object_stack else None
            if isinstance(current, EndpointLabel) and current.guarded_shortcut:
                return ('json_freetext', len(current.text), current.minimum, current.maximum)
            return ordinary_shortcut(parser)
        module.JsonSchemaParser.shortcut_key = shortcut

    def evidence_pair(value):
        props = value.properties or {}
        return (value.type == 'object' and set(props) == {'field', 'quote'}
            and props['field'].type == 'integer' and len(props['field'].enum or []) == 1
            and props['quote'].type == 'string' and bool(props['quote'].enum))

    def qualification_pair(value):
        props = value.properties or {}
        return (unique_qualifications and value.type == 'object'
            and set(props) == {'source_field', 'source_quote'}
            and props['source_field'].type == 'integer' and len(props['source_field'].enum or []) == 1
            and props['source_quote'].type == 'string' and bool(props['source_quote'].enum))

    def node_type(value):
        props = value.properties or {}
        return value.type == 'object' and (('node_id' in props and (
            'evidence' in props or 'event_refs' in props or 'unit_refs' in props))
            or node_local and set(props) == {'units', 'node_kind', 'perspective', 'title', 'meaning'}
            or plan_only and set(props) == {'node_id', 'units'})

    def local_unit_type(value):
        return node_local and value.type == 'object' and (
            set(value.properties or {}) == {'evidence', 'source_mode', 'fact', 'unknowns'}
            or plan_only and set(value.properties or {}) == {'evidence'})

    def event_type(value):
        return value.type == 'object' and 'event_id' in (value.properties or {})

    def reading_type(value):
        return value.type == 'object' and 'reading_id' in (value.properties or {})

    def graph_type(value):
        props = value.properties or {}
        return value.type == 'object' and (
            'nodes' in props and 'edges' in props or plan_only and 'nodes' in props
            or relations_only and {'edges', 'overview'} <= set(props))

    def edge_type(value):
        props = value.properties or {}
        return value.type == 'object' and (set(props) in ({
            'from', 'to', 'relation_kind', 'label', 'explanation'},
            {'from','to','relation_kind','label','event_refs','reading_refs'},
            {'from','to','relation_kind','label','unit_refs'})
            or node_local and set(props) in ({'from', 'to', 'relation_kind', 'label'},
                {'from', 'to', 'from_unit', 'to_unit', 'relation_kind', 'label'},
                {'from', 'to', 'from_unit', 'to_unit', 'from_source', 'to_source', 'relation_kind', 'label'}))

    def graph_state(active):
        for index, value in enumerate(active.object_stack):
            if isinstance(value, EvidenceObject) and graph_type(value.schema_object):
                return index, value
        raise ValueError('semantic_graph_unbound')

    def edge_key(start, end, kind):
        return min(start, end), max(start, end), kind

    def remaining_edges(graph, *, start=None, end=None):
        kinds = schema['properties']['edges']['items']['properties']['relation_kind']['enum']
        for left in graph.generated_node_ids:
            if start is not None and left != start:
                continue
            for right in graph.generated_node_ids:
                if left == right or end is not None and right != end:
                    continue
                if restrict_free_edge_sources(graph) and not any(free_source_pairs(left, right)):
                    continue
                for kind in kinds:
                    if edge_key(left, right, kind) not in graph.generated_edge_keys:
                        yield left, right, kind

    class UniqueEvidenceList(module.ListParsingState):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            parts = self.list_member_type.oneOf
            self.is_evidence = bool(parts) and all(evidence_pair(p) for p in parts)
            self.is_qualification = bool(parts) and all(qualification_pair(p) for p in parts)
            self.field_key, self.quote_key = ('source_field', 'source_quote') if self.is_qualification else ('field', 'quote')
            self.is_units = local_unit_type(self.list_member_type)
            self.is_nodes = node_type(self.list_member_type)
            self.is_events = event_type(self.list_member_type)
            self.is_readings = reading_type(self.list_member_type)
            self.is_edges = edge_type(self.list_member_type)
            self.is_node_refs = (node_local and self.list_member_type.type == 'string'
                and bool(self.list_member_type.enum) and all(re.fullmatch(r'n[1-9][0-9]*', value)
                    for value in self.list_member_type.enum))
            self.used_pairs = frozenset()
            self.used_node_refs = frozenset()

        def _clone(self):
            result = super()._clone()
            result.used_pairs = self.used_pairs
            result.used_node_refs = self.used_node_refs
            return result

        def future_root_capacity(self, *, after_item=False):
            # Count only still-selectable evidence roots in this branch. Closing
            # a list may discard slots, so reserve coverage before that choice,
            # while source selection can still choose a missing record.
            active = self.root.context.active_parser
            _, graph = graph_state(active)
            node = schema['properties']['nodes']
            units = node['items']['properties']['units']
            evidence = units['items']['properties']['evidence']
            future_nodes = node['maxItems'] - len(graph.generated_node_ids) - 1
            capacity = future_nodes * units['maxItems'] * evidence['maxItems']
            if self.is_evidence:
                parent = next(value for value in reversed(active.object_stack)
                    if isinstance(value, UniqueEvidenceList) and value.is_units)
                capacity += (units['maxItems'] - parent.num_items_seen - 1) * evidence['maxItems']
                if after_item:
                    capacity += self.max_items - self.num_items_seen - 1
            return capacity

        def owner_fields(self, graph):
            index = len(graph.generated_node_ids)
            if not self.is_evidence:
                return None
            if index < len(record_owners):
                original, local = record_owners[index]
                return original if graph.plan_allocation == ((),) else local
            if merge_anchors and record_owners and graph.plan_allocation and graph.plan_allocation[-1]:
                first_field = graph.plan_allocation[-1][0][0]
                origin = record_fields.get(first_field, -first_field)
                return {field for field in plan_source_texts if record_fields.get(field, -field) == origin}
            return None

        def remaining_type(self):
            remaining = []
            owner_fields = pair = region = None
            action = None
            preceding = ()
            missing_sources = {}
            missing = frozenset()
            previous = frozenset()
            if unique_allocations:
                _, graph = graph_state(self.root.context.active_parser)
                allocation, previous = graph.plan_allocation, graph.previous_allocations
                owner_fields = self.owner_fields(graph)
                index = len(graph.generated_node_ids)
                if self.is_evidence and index < len(action_sources):
                    action = action_sources[index]
                    if action:
                        missing_action = action.missing(root for unit in allocation for root in unit)
                        future_units = units_schema['maxItems'] - len(allocation)
                        action_slots = (future_units + 1) * roots_schema['maxItems'] - len(allocation[-1]) - 1
                if required_sources and self.is_evidence and index >= len(record_owners):
                    outstanding = uncovered_sources(graph)
                    if len(outstanding) > self.future_root_capacity(after_item=True):
                        missing_sources = outstanding
                if self.is_evidence and index < len(compact_pairs):
                    pair = compact_pairs[index]
                    preceding = tuple(root for unit in allocation for root in unit)
                if self.is_evidence and index < len(reading_regions):
                    region = reading_regions[index]
                    if region:
                        missing_regions = region.missing(allocation)
                        # The second and last unit cannot rely on another unit to finish its record.
                        remaining_slots = self.max_items - len(allocation[-1]) - 1 if len(allocation) == 2 else 4
            if node_local and required_records and owner_fields is None:
                _, graph = graph_state(self.root.context.active_parser)
                uncovered = required_records - graph.covered_records
                if len(uncovered) > self.future_root_capacity(after_item=True):
                    missing = uncovered
            for part in self.list_member_type.oneOf:
                field = part.properties[self.field_key].enum[0]
                if owner_fields is not None and field not in owner_fields:
                    continue
                if missing and record_fields.get(field) not in missing:
                    continue
                quotes = [q for q in part.properties[self.quote_key].enum if evidence_pair_key(field, q) not in self.used_pairs]
                if missing_sources:
                    quotes = [q for q in quotes if field in missing_sources
                              and missing_sources[field] in evidence_pair_key(field, q)[1]]
                if pair:
                    quotes = [q for q in quotes if paired_check(pair, preceding, *evidence_pair_key(field, q))]
                if action and missing_action:
                    quotes = [q for q in quotes if action.minimum_roots[
                        missing_action & ~action.coverage(*evidence_pair_key(field, q))] <= action_slots]
                if region:
                    def fits(q):
                        f, quote = evidence_pair_key(field, q)
                        added = region.coverage.get(quote, 0) if f == region.field else 0
                        return (region.can_reuse(allocation[:-1], allocation[-1], f, quote)
                                and region.adds_text(allocation[-1], f, quote)
                                and region.minimum_roots[missing_regions & ~added] <= remaining_slots)
                    quotes = [q for q in quotes if fits(q)]
                if previous:
                    quotes = [q for q in quotes if can_finish(
                        allocation[:-1] + (allocation[-1] + (evidence_pair_key(field, q),),), previous)]
                if quotes:
                    part = deepcopy(part)
                    part.properties[self.quote_key].enum = quotes
                    remaining.append(part)
            result = deepcopy(self.list_member_type)
            result.oneOf = remaining
            return result if remaining else None

        def get_allowed_control_characters(self):
            chars = super().get_allowed_control_characters()
            if unique_allocations and self.seen_list_opener and not self.seen_list_closer and (',' in chars or ']' in chars):
                _, graph = graph_state(self.root.context.active_parser)
                allocation, previous = graph.plan_allocation, graph.previous_allocations
                if previous:
                    if self.is_nodes and ',' in chars and not can_add_root(((),), previous):
                        chars = chars.replace(',', '')
                    if self.is_units and allocation:
                        if allocation in previous:
                            chars = chars.replace(']', '')
                        if ',' in chars and not can_add_root(allocation + ((),), previous):
                            chars = chars.replace(',', '')
                    if self.is_evidence and allocation:
                        if not can_close_unit(allocation, previous):
                            chars = chars.replace(']', '')
                        if ',' in chars and not can_add_root(allocation, previous):
                            chars = chars.replace(',', '')
            if required_sources and ']' in chars and (self.is_nodes or self.is_units or self.is_evidence):
                _, graph = graph_state(self.root.context.active_parser)
                if self.is_nodes:
                    if uncovered_sources(graph):
                        chars = chars.replace(']', '')
                elif (len(graph.generated_node_ids) >= len(record_owners)
                        and len(uncovered_sources(graph)) > self.future_root_capacity()):
                    chars = chars.replace(']', '')
            if reading_regions and (self.is_units or self.is_evidence) and (']' in chars or ',' in chars):
                _, graph = graph_state(self.root.context.active_parser)
                index = len(graph.generated_node_ids)
                region = reading_regions[index] if index < len(reading_regions) else None
                if region:
                    allocation = graph.plan_allocation
                    if (self.is_units or len(allocation) == 2) and region.missing(allocation):
                        chars = chars.replace(']', '')
                    if self.is_evidence and ',' in chars and self.remaining_type() is None:
                        chars = chars.replace(',', '')
            if compact_pairs and self.is_units and ']' in chars:
                _, graph = graph_state(self.root.context.active_parser)
                index = len(graph.generated_node_ids)
                pair = compact_pairs[index] if index < len(compact_pairs) else None
                roots = tuple(root for unit in graph.plan_allocation for root in unit)
                if pair and len(roots) == 1 and roots[0][0] == pair[0]:
                    chars = chars.replace(']', '')
            if action_sources and ']' in chars and (self.is_evidence or self.is_units):
                _, graph = graph_state(self.root.context.active_parser)
                index = len(graph.generated_node_ids)
                action = action_sources[index] if index < len(action_sources) else None
                allocation = graph.plan_allocation
                if action:
                    missing = action.missing(root for unit in allocation for root in unit)
                    future_units = 0 if self.is_units else units_schema['maxItems'] - len(allocation)
                    if action.minimum_roots[missing] > future_units * roots_schema['maxItems']:
                        chars = chars.replace(']', '')
            if record_owners and self.is_evidence and ',' in chars:
                _, graph = graph_state(self.root.context.active_parser)
                owned = self.owner_fields(graph)
                if owned is not None and not any(pair[0] in owned and pair not in self.used_pairs for pair in plan_roots):
                    chars = chars.replace(',', '')
            if (self.is_evidence or self.is_qualification) and not any(
                    evidence_pair_key(part.properties[self.field_key].enum[0], q) not in self.used_pairs
                    for part in self.list_member_type.oneOf for q in part.properties[self.quote_key].enum):
                chars = chars.replace(',', '')
            if node_local and required_records and (self.is_evidence or self.is_units):
                _, graph = graph_state(self.root.context.active_parser)
                if (len(graph.generated_node_ids) >= len(record_owners)
                        and len(required_records - graph.covered_records) > self.future_root_capacity()):
                    chars = chars.replace(']', '')
            if self.is_nodes or self.is_events:
                _, graph = graph_state(self.root.context.active_parser)
                if (self.is_events or 'events' not in schema['properties']) and required_records - graph.covered_records:
                    chars = chars.replace(']', '')
                if not node_local:
                    generated = graph.generated_event_ids if self.is_events else graph.generated_node_ids
                    key = 'event_id' if self.is_events else 'node_id'
                    if not any(value not in generated
                            for value in self.list_member_type.properties[key].enum):
                        chars = chars.replace(',', '')
            if self.is_edges:
                _, graph = graph_state(self.root.context.active_parser)
                if not any(remaining_edges(graph)):
                    chars = chars.replace(',', '')
            return chars

        def add_character(self, char):
            if char == '[' and self.max_items == 0 and not self.seen_list_opener:
                # Upstream otherwise pushes an item parser for an empty array.
                result = self._clone()
                result.parsed_string += char
                result.seen_list_opener = True
                return result
            result = super().add_character(char)
            if unique_allocations and self.is_evidence and char == '[' and not self.seen_list_opener:
                active = result.root.context.active_parser
                index, graph = graph_state(active)
                graph = graph.clone()
                graph.plan_allocation += ((),)
                active.object_stack[index] = graph
            if (self.is_evidence and node_local and (required_records or unique_allocations)
                    and char == '[' and not self.seen_list_opener):
                remaining = result.remaining_type()
                if remaining is None:
                    raise ValueError('semantic_evidence_options_exhausted')
                result.root.context.active_parser.object_stack[-1] = module.get_parser(result.root, remaining)
            if (self.is_evidence and not node_local and required_records
                    and char == '[' and not self.seen_list_opener):
                active = result.root.context.active_parser
                _, graph = graph_state(active)
                remaining_records = required_records - graph.covered_records
                if remaining_records:
                    value = deepcopy(self.list_member_type)
                    value.oneOf = [part for part in value.oneOf
                        if record_fields.get(part.properties['field'].enum[0]) in remaining_records]
                    active.object_stack[-1] = module.get_parser(result.root, value)
            if (self.is_evidence or self.is_qualification) and char == ',' and not result.seen_list_closer:
                remaining = result.remaining_type()
                if remaining is None:
                    raise ValueError('semantic_evidence_options_exhausted')
                result.root.context.active_parser.object_stack[-1] = module.get_parser(result.root, remaining)
            if self.is_node_refs and char in ',]' and not self.seen_list_closer:
                active = result.root.context.active_parser
                selected = active.last_parsed_string
                if selected not in self.list_member_type.enum or selected in self.used_node_refs:
                    raise ValueError('semantic_node_reference_unbound')
                result.used_node_refs = self.used_node_refs | {selected}
                if overview_sources and char == ']':
                    index, graph = graph_state(active)
                    graph = graph.clone()
                    graph.selected_overview_refs = result.used_node_refs
                    active.object_stack[index] = graph
                if char == ',':
                    remaining = deepcopy(self.list_member_type)
                    remaining.enum = [value for value in remaining.enum if value not in result.used_node_refs]
                    if not remaining.enum:
                        raise ValueError('semantic_node_reference_options_exhausted')
                    active.object_stack[-1] = module.get_parser(result.root, remaining)
            return result

    class EvidenceObject(module.ObjectParsingState):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.generated_node_ids = tuple(bound_node_ids) if graph_type(self.schema_object) else ()
            self.generated_event_ids = ()
            self.generated_reading_ids = ()
            self.selected_plan_id = None
            self.generated_edge_keys = frozenset()
            self.covered_records = frozenset()
            self.selected_overview_refs = frozenset()
            self.title_proposal = None
            self.previous_allocations = frozenset()
            self.plan_allocation = ()
            self.selected_node_id = self.selected_from = None
            self.selected_to = self.selected_relation_kind = None
            self.selected_from_unit = self.selected_to_unit = None
            self.selected_from_source = self.selected_to_source = None
            self.selected_quote = None
            self.selected_event_roots = ()

        def clone(self):
            result = super().clone()
            result.generated_node_ids = self.generated_node_ids
            result.generated_event_ids = self.generated_event_ids
            result.generated_reading_ids = self.generated_reading_ids
            result.selected_plan_id = self.selected_plan_id
            result.generated_edge_keys = self.generated_edge_keys
            result.covered_records = self.covered_records
            result.selected_overview_refs = self.selected_overview_refs
            result.title_proposal = self.title_proposal
            result.previous_allocations = self.previous_allocations
            result.plan_allocation = self.plan_allocation
            result.selected_node_id = self.selected_node_id
            result.selected_from = self.selected_from
            result.selected_to = self.selected_to
            result.selected_from_unit = self.selected_from_unit
            result.selected_to_unit = self.selected_to_unit
            result.selected_from_source = self.selected_from_source
            result.selected_to_source = self.selected_to_source
            result.selected_relation_kind = self.selected_relation_kind
            result.selected_quote = self.selected_quote
            result.selected_event_roots = self.selected_event_roots
            return result

        def get_allowed_characters(self):
            chars = super().get_allowed_characters()
            if '{' in chars and restrict_free_edge_sources(self) and edge_type(self.schema_object):
                _, graph = graph_state(self.root.context.active_parser)
                if not any(remaining_edges(graph)):
                    return chars.replace('{', '')
            return chars

        def add_character(self, char):
            prior_key = self.current_key
            result = super().add_character(char)
            active = result.root.context.active_parser
            if char in ',}' and self.current_stage in (
                    module.ObjectParsingStage.PARSING_VALUE,
                    module.ObjectParsingStage.PARSING_SEPARATOR_OR_END):
                if (event_type(result.schema_object) and prior_key == 'event_id'
                        or reading_type(result.schema_object) and prior_key == 'reading_id'):
                    result.selected_plan_id = active.last_parsed_string
                if node_type(result.schema_object) and prior_key == 'node_id':
                    result.selected_node_id = active.last_parsed_string
                if edge_type(result.schema_object) and prior_key == 'from':
                    result.selected_from = active.last_parsed_string
                if edge_type(result.schema_object) and prior_key == 'to':
                    result.selected_to = active.last_parsed_string
                if unit_cues and edge_type(result.schema_object) and prior_key in {'from_unit', 'to_unit', 'from_source', 'to_source'}:
                    setattr(result, 'selected_' + prior_key, active.last_parsed_string)
                if edge_type(result.schema_object) and prior_key == 'relation_kind':
                    result.selected_relation_kind = active.last_parsed_string
                if (evidence_pair(result.schema_object) and prior_key == 'quote'
                        or qualification_pair(result.schema_object) and prior_key == 'source_quote'):
                    result.selected_quote = active.last_parsed_string
            if char == ':' and result.current_stage == module.ObjectParsingStage.PARSING_VALUE:
                key = result.current_key
                value = None
                if ((event_type(result.schema_object) and key == 'event_id')
                        or (reading_type(result.schema_object) and key == 'reading_id')):
                    _, graph = graph_state(active)
                    generated = graph.generated_event_ids if key == 'event_id' else graph.generated_reading_ids
                    value = deepcopy(result.schema_object.properties[key])
                    value.enum = [('e' if key == 'event_id' else 'r') + str(len(generated)+1)]
                elif key in {'event_refs', 'reading_refs', 'unit_refs'} and 'events' in schema['properties']:
                    _, graph = graph_state(active)
                    value = deepcopy(result.schema_object.properties[key])
                    available = (graph.generated_event_ids if key == 'event_refs' else
                        graph.generated_reading_ids if key == 'reading_refs' else
                        graph.generated_event_ids + graph.generated_reading_ids)
                    if not available:
                        value.minItems = value.maxItems = 0
                    else:
                        value.items.enum = list(available)
                elif node_local and key == 'node_refs':
                    _, graph = graph_state(active)
                    value = deepcopy(result.schema_object.properties[key])
                    value.items.enum = list(graph.generated_node_ids)
                    value.maxItems = min(value.maxItems, len(graph.generated_node_ids))
                elif ((event_type(result.schema_object) or local_unit_type(result.schema_object))
                        and key == 'unknowns' and (node_local
                            or schema['properties']['schema_version'].get('enum') == [EVENT_PLAN_V2_SCHEMA])):
                    value = deepcopy(result.schema_object.properties[key])
                    options = []
                    for part in value.items.oneOf or []:
                        number = part.properties['source_field'].enum[0]
                        quotes = [quote for quote in part.properties['source_quote'].enum
                            if any(field == number and original.count(quote) == 1
                                for field, original in result.selected_event_roots)]
                        if quotes:
                            part = deepcopy(part)
                            part.properties['source_quote'].enum = quotes
                            options.append(part)
                    if options:
                        value.items.oneOf = options
                    else:
                        value.minItems = value.maxItems = 0
                elif node_type(result.schema_object) and key == 'node_id':
                    _, graph = graph_state(active)
                    value = deepcopy(result.schema_object.properties[key])
                    next_id = 'n' + str(len(graph.generated_node_ids) + 1)
                    value.enum = [next_id] if next_id in value.enum else []
                    if not value.enum:
                        raise ValueError('semantic_node_ids_exhausted')
                elif graph_type(result.schema_object) and key == 'edges':
                    value = deepcopy(result.schema_object.properties[key])
                    ids = list(result.generated_node_ids)
                    if len(ids) < 2:
                        value.minItems = value.maxItems = 0
                    else:
                        value.items.properties['from'].enum = ids
                        value.items.properties['to'].enum = ids
                elif edge_type(result.schema_object) and key in {'from', 'to', 'relation_kind'}:
                    _, graph = graph_state(active)
                    value = deepcopy(result.schema_object.properties[key])
                    options = tuple(remaining_edges(graph,
                        start=result.selected_from if key != 'from' else None,
                        end=result.selected_to if key == 'relation_kind' else None))
                    position = {'from': 0, 'to': 1, 'relation_kind': 2}[key]
                    available = {option[position] for option in options}
                    value.enum = [item for item in value.enum if item in available]
                    if not value.enum:
                        raise ValueError('semantic_edge_options_exhausted')
                elif (restrict_free_edge_sources(result) and edge_type(result.schema_object)
                        and key in {'from_unit', 'to_unit', 'from_source', 'to_source'}):
                    side = 0 if key.startswith('from_') else 1
                    position = 1 if key.endswith('_unit') else 2
                    value = deepcopy(result.schema_object.properties[key])
                    value.enum = list(dict.fromkeys(sources[side][position] for sources in
                        free_source_pairs(result.selected_from, result.selected_to, result)))
                    if not value.enum:
                        raise ValueError('semantic_free_edge_sources_exhausted')
                elif endpoint_titles and edge_type(result.schema_object) and key in {'from_unit','to_unit'}:
                    endpoint = result.selected_from if key == 'from_unit' else result.selected_to
                    value = deepcopy(result.schema_object.properties[key])
                    value.enum = [ref for ref in value.enum if ref.partition('.')[0] == endpoint]
                    if not value.enum:
                        raise ValueError('semantic_edge_unit_unbound')
                elif unit_cues and edge_type(result.schema_object) and key in {'from_source', 'to_source'}:
                    unit_ref = result.selected_from_unit if key == 'from_source' else result.selected_to_unit
                    value = deepcopy(result.schema_object.properties[key])
                    value.enum = unit_cues[unit_ref]
                elif (key in result.schema_object.properties and
                        (result.schema_object.properties[key].description or '').startswith('source-at-ids:')):
                    part = result.schema_object.properties[key]
                    handles = part.description.removeprefix('source-at-ids:').split(',')
                    fact = FactProse(result.root, handles, part.maxLength)
                    fact.assigned_source = part.extras.get('x-fact-source')
                    fact.source_bound_keys = bool(part.extras.get('x-source-bound-keys'))
                    fact.source_bound_members = bool(part.extras.get('x-source-bound-members'))
                    active.object_stack[-1] = fact
                elif key == 'title_proposal':
                    proposal = OverviewProposal(result.root, (), result.schema_object.properties[key].maxLength)
                    proposal.minimum = 0
                    active.object_stack[-1] = proposal
                elif key == 'title' and 'title_proposal' in result.schema_object.properties:
                    scope = closer_rules.WholeMapTitle(overview_sources, endpoint_nodes)
                    value = deepcopy(result.schema_object.properties[key])
                    value.enum = scope.authored_choices(result.title_proposal, overview_sources, endpoint_nodes)
                elif key == 'title':
                    forbidden = result.schema_object.properties[key].extras.get('not', {}).get('enum', ())
                    phrases = None
                    if overview_sources and set(result.schema_object.properties) == {'node_refs', 'title'}:
                        _, graph = graph_state(active)
                        units = [unit for node in endpoint_nodes if node['node_id'] in graph.selected_overview_refs
                                 for unit in node['units']]
                        forbidden = _semantic_choice_module().one_sided_source_titles(overview_sources, units,
                            compare_end_marks=compare_title_end_marks)
                        if (overview_sources.get('author_profile') in {OCCURRENCE_V18_PROFILE, OCCURRENCE_V19_PROFILE, OCCURRENCE_V20_PROFILE, OCCURRENCE_V21_PROFILE, OCCURRENCE_V22_PROFILE, OCCURRENCE_V23_PROFILE, OCCURRENCE_V24_PROFILE}
                                and len(graph.selected_overview_refs) > 1):
                            phrases = closer_rules.OverviewSourcePhrases(overview_sources, units, restricted_titles=forbidden,
                                include_original_fields=overview_sources.get('author_profile') in {OCCURRENCE_V19_PROFILE, OCCURRENCE_V20_PROFILE, OCCURRENCE_V21_PROFILE, OCCURRENCE_V22_PROFILE, OCCURRENCE_V23_PROFILE, OCCURRENCE_V24_PROFILE})
                            forbidden = phrases.restricted_titles
                    if phrases is not None and phrases.required:
                        if overview_sources.get('author_profile') in {OCCURRENCE_V20_PROFILE, OCCURRENCE_V21_PROFILE, OCCURRENCE_V22_PROFILE, OCCURRENCE_V23_PROFILE, OCCURRENCE_V24_PROFILE}:
                            scope = closer_rules.WholeMapTitle(overview_sources, endpoint_nodes)
                            active.object_stack[-1] = GroundedOverview(result.root, forbidden or (),
                                result.schema_object.properties[key].maxLength, phrases, scope)
                        else:
                            active.object_stack[-1] = OverviewTitle(result.root, forbidden or (),
                                result.schema_object.properties[key].maxLength, phrases)
                    elif forbidden:
                        label_type = SourceTitle if compare_title_end_marks else EndpointLabel
                        active.object_stack[-1] = label_type(result.root, forbidden,
                            result.schema_object.properties[key].maxLength)
                elif endpoint_titles and edge_type(result.schema_object) and key == 'label':
                    titles = (endpoint_titles[result.selected_from], endpoint_titles[result.selected_to])
                    active.object_stack[-1] = EndpointLabel(result.root, titles,
                        result.schema_object.properties[key].maxLength)
                if value is not None:
                    active.object_stack[-1] = module.get_parser(result.root, value)
                if protect_visible and key in result.schema_object.properties:
                    prop = result.schema_object.properties[key]
                    runs = prop.extras.get('x-source-closers')
                    if key == 'title' and set(result.schema_object.properties) == {'node_refs', 'title'}:
                        _, graph = graph_state(active)
                        runs = closer_rules.source_closer_runs(root['quote'] for node in endpoint_nodes
                            if node['node_id'] in graph.selected_overview_refs for unit in node['units'] for root in unit['evidence'])
                    elif key == 'label' and edge_type(result.schema_object):
                        refs = (result.selected_from_unit, result.selected_to_unit)
                        runs = closer_rules.source_closer_runs(root['quote'] for node in endpoint_nodes
                            for i, unit in enumerate(node['units'], 1) if f"{node['node_id']}.u{i}" in refs for root in unit['evidence'])
                    if runs is not None:
                        inner = active.object_stack[-1]
                        if not isinstance(inner, EndpointLabel):
                            inner = EndpointLabel(result.root, (), prop.maxLength)
                            active.object_stack[-1] = inner
                        inner.source_runs = runs
                        inner.minimum = prop.minLength or 0
            if char == '}' and result.can_end() and (event_type(result.schema_object) or reading_type(result.schema_object)):
                index, graph = graph_state(active)
                graph = graph.clone()
                attr = 'generated_event_ids' if event_type(result.schema_object) else 'generated_reading_ids'
                generated = getattr(graph, attr)
                if result.selected_plan_id is None or result.selected_plan_id in generated:
                    raise ValueError('semantic_plan_id_unbound')
                setattr(graph, attr, generated + (result.selected_plan_id,))
                active.object_stack[index] = graph
            if char == '}' and result.can_end() and node_type(result.schema_object):
                index, graph = graph_state(active)
                graph = graph.clone()
                if node_local and not plan_only:
                    result.selected_node_id = 'n' + str(len(graph.generated_node_ids) + 1)
                if result.selected_node_id is None or result.selected_node_id in graph.generated_node_ids:
                    raise ValueError('semantic_node_id_unbound')
                graph.generated_node_ids += (result.selected_node_id,)
                if unique_allocations:
                    graph.previous_allocations = graph.previous_allocations | {graph.plan_allocation}
                    graph.plan_allocation = ()
                active.object_stack[index] = graph
            if char == '}' and result.can_end() and edge_type(result.schema_object):
                index, graph = graph_state(active)
                if any(value is None for value in (result.selected_from,
                        result.selected_to, result.selected_relation_kind)):
                    raise ValueError('semantic_edge_unbound')
                key = edge_key(result.selected_from, result.selected_to, result.selected_relation_kind)
                if key in graph.generated_edge_keys:
                    raise ValueError('semantic_edge_duplicate')
                graph = graph.clone()
                graph.generated_edge_keys = graph.generated_edge_keys | {key}
                active.object_stack[index] = graph
            if char == '}' and result.can_end() and qualification_pair(result.schema_object):
                # Assigned evidence has the same object shape, but only a
                # qualification array consumes this choice. Scoping the set to
                # its array preserves identical quotations in other units.
                for index in range(len(active.object_stack) - 1, -1, -1):
                    parent = active.object_stack[index]
                    if isinstance(parent, UniqueEvidenceList) and parent.is_qualification:
                        pair = (result.schema_object.properties['source_field'].enum[0], result.selected_quote)
                        if result.selected_quote is None or pair in parent.used_pairs:
                            raise ValueError('semantic_qualification_unbound')
                        parent = parent._clone()
                        parent.used_pairs = parent.used_pairs | {pair}
                        active.object_stack[index] = parent
                        break
            if char == '}' and result.can_end() and evidence_pair(result.schema_object):
                if result.selected_quote is None:
                    raise ValueError('semantic_evidence_quote_unbound')
                pair = evidence_pair_key(result.schema_object.properties['field'].enum[0], result.selected_quote)
                if unique_allocations:
                    index, graph = graph_state(active)
                    graph = graph.clone()
                    units = graph.plan_allocation
                    graph.plan_allocation = units[:-1] + (units[-1] + (pair,),)
                    active.object_stack[index] = graph
                if node_local or schema.get('properties', {}).get('schema_version', {}).get('enum') == [EVENT_PLAN_V2_SCHEMA]:
                    for index in range(len(active.object_stack) - 1, -1, -1):
                        parent = active.object_stack[index]
                        if isinstance(parent, EvidenceObject) and (
                                event_type(parent.schema_object) or local_unit_type(parent.schema_object)):
                            parent = parent.clone()
                            parent.selected_event_roots += (pair,)
                            active.object_stack[index] = parent
                            break
                record = record_fields.get(pair[0])
                if record is not None:
                    index, graph = graph_state(active)
                    graph = graph.clone()
                    graph.covered_records = graph.covered_records | {record}
                    active.object_stack[index] = graph
                for index in range(len(active.object_stack) - 1, -1, -1):
                    parent = active.object_stack[index]
                    if isinstance(parent, UniqueEvidenceList) and parent.is_evidence:
                        parent = parent._clone()
                        parent.used_pairs = parent.used_pairs | {pair}
                        active.object_stack[index] = parent
                        break
                else:
                    raise ValueError('semantic_evidence_array_unbound')
            return result

    module.ListParsingState = UniqueEvidenceList
    module.ObjectParsingState = EvidenceObject
    return module.JsonSchemaParser(schema, config=config)


def semantic_json_parser(messages, alphabet):
    codec = (_semantic_merge_wire_module().response_codec(messages,
        choice_module=_semantic_choice_module(), fact_key=_semantic_fact_part_key)
        if _semantic_merge_tuple_output(messages) else None)
    reserved = codec.reserved_free_source_pairs if codec is not None and codec.judgments else ()
    logical = _semantic_logical_json_parser(messages, alphabet, reserved_free_source_pairs=reserved)
    if codec is None:
        return logical
    from importlib.util import module_from_spec, spec_from_file_location
    path = Path(__file__).resolve().parents[1] / 'services/ai_inference/analysis_merge_response_parser.py'
    spec = spec_from_file_location('cocolon_merge_response_parser', path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.response_parser(logical, codec)


def _semantic_logical_json_parser(messages, alphabet, *, reserved_free_source_pairs=()):
    merge_action_sources_enabled = _semantic_merge_tuple_output(messages)
    wire_version = json.loads(messages[1]['content'])['merge_wire_version'] if merge_action_sources_enabled else None
    context_sources = wire_version in _semantic_merge_wire_module().COMPARISON_VERSIONS if wire_version else False
    distinct_context_sources = wire_version in _semantic_merge_wire_module().PAIRED_VERSIONS if wire_version else False
    from lmformatenforcer import CharacterLevelParserConfig, JsonSchemaParser
    # LMFE snapshots alphabet_without_quotes while constructing its context.
    # Updating parser.config later leaves that initial snapshot unchanged.
    merge_anchors = _merge_record_anchors(messages)
    schema = semantic_output_schema(messages)
    messages = _semantic_constraint_messages(messages)
    config = CharacterLevelParserConfig(alphabet=alphabet)
    if schema['properties']['schema_version'].get('enum') == [IF_CANDIDATE_SCHEMA]:
        config.force_json_field_order = True
        return _if_json_schema_parser(schema, config)
    # Every map selects a real source before its meaning. Record IDs bind
    # coverage only; they never substitute for evidence field IDs.
    config.force_json_field_order = True
    material = json.loads(messages[1]['content'])
    if (material.get('author_phase') == 'PLAN' and 'received_answer_plan' in material):
        return _ordered_source_json_schema_parser(_lmfe_object_tuples(schema), config)
    if material.get('model_schema') == NODE_LOCAL_V4_SCHEMA and material.get('author_phase') != 'PLAN':
        ids = tuple(n['node_id'] for n in material.get('candidate_nodes', ()))
        return _semantic_unique_json_schema_parser(schema, config, bound_node_ids=ids,
            protect_visible=material.get('author_profile') in VISIBLE_SOURCE_PROFILES,
            compare_title_end_marks=material.get('author_profile') in FACT_PROSE_PROFILES,
            overview_sources=material if material.get('author_phase') == 'RELATIONS'
                and material.get('author_profile') in CONTENT_PLAN_PROFILES else None,
            endpoint_nodes=material['candidate_nodes'] if material.get('author_phase') == 'RELATIONS'
                and material.get('author_profile') in {OCCURRENCE_V6_PROFILE, OCCURRENCE_V7_PROFILE, OCCURRENCE_V8_PROFILE, *SOURCE_CUED_PROFILES} else (),
            reserved_free_source_pairs=reserved_free_source_pairs,
            unique_qualifications=material.get('author_phase') == 'NODES'
                and material.get('author_profile') in OCCURRENCE_PROFILES)
    anchor_key = 'events' if 'events' in schema['properties'] else 'nodes'
    node_local = schema['properties']['schema_version'].get('enum') in (
        [NODE_LOCAL_V3_SCHEMA], [NODE_LOCAL_V4_SCHEMA + '.plan'])
    item = schema['properties'][anchor_key]['items']['properties']
    evidence = item['units']['items']['properties']['evidence'] if node_local else item['evidence']
    quoted_fields = {part['properties']['field']['enum'][0] for part in evidence['items']['oneOf']}
    records = {field['field']: field['record'] for field in material['fields']
        if field['field'] in quoted_fields and type(field.get('record')) is int and field['record'] > 0}
    # Native output has at most 24 meaning nodes. Larger source sets retain the
    # existing explicitly partial coverage rather than becoming a new refusal.
    if len(set(records.values())) > 24:
        records = {}
    distinct_leads = material.get('author_profile') in {OCCURRENCE_V10_PROFILE, OCCURRENCE_V11_PROFILE, *FACT_REFERENCE_PROFILES} and material.get('author_phase') == 'PLAN'
    choices = None
    owners = pairs = regions = actions = ()
    required_sources = None
    if distinct_leads and material.get('author_profile') in {OCCURRENCE_V11_PROFILE, *FACT_REFERENCE_PROFILES}:
        material, choices, _ = _semantic_plan_choice_view(material)
        owners = _semantic_choice_module().record_plan_owners(material, quoted_fields, merge_anchors=merge_anchors)
        if owners:
            required_sources = _semantic_choice_module().whole_plan_sources(material, owners)
            by_record = _semantic_choice_module().compact_action_pairs(material)
            if by_record:
                pairs = tuple(by_record.get(r['record']) for r in material['records'])
            choice_rules = _semantic_choice_module()
            if merge_action_sources_enabled:
                by_record_action = choice_rules.merge_action_sources(material, owners, context_sources=context_sources,
                    distinct_context_sources=distinct_context_sources, speaker_context_sources=choice_rules.uses_speaker_context(wire_version),
                    attributed_context_sources=choice_rules.uses_attributed_context(wire_version))
                if by_record_action:
                    actions = tuple(by_record_action.get(row['record']) for row in material['records'])
            by_region = choice_rules.owner_source_regions(material, owners, choice_rules.plan_reading_regions(material, by_record), required_sources)
            if by_region:
                regions = tuple(by_region.get(row['record']) for row in material['records'])
            # Map corrections have no original record, even for a one-record
            # dependency cohort. Reserve free evidence slots for their own text.
            records.update({f['field']: -f['field'] for f in material['fields']
                if f['source_role'] == 'USER_ANALYSIS_MAP_CORRECTION' and f['field'] in quoted_fields})
    return _semantic_unique_json_schema_parser(schema, config, record_fields=records, record_owners=owners, merge_anchors=merge_anchors, compact_pairs=pairs, reading_regions=regions, required_sources=required_sources, plan_choice_quotes=choices, action_sources=actions,
        plan_source_texts={f['field']: f['text'] for f in material['fields']} if distinct_leads else None,
        unique_allocations=material.get('author_profile') in SOURCE_CUED_PROFILES
            and material.get('author_phase') == 'PLAN')


def piece_output_schema(messages):
    """Constrain named transport slots, without constraining their meaning."""
    if (type(messages) is not list or len(messages) != 2
            or any(type(message) is not dict for message in messages)
            or [message.get('role') for message in messages] != ['system', 'user']
            or type(messages[1].get('content')) is not str):
        raise ValueError('piece_material_invalid')
    material = json.loads(messages[1]['content'])
    if (type(material) is not dict or material.get('core') != 'piece'
            or material.get('task') != 'PIECE_MODEL_BODY'
            or type(material.get('control')) is not dict):
        raise ValueError('piece_material_invalid')
    slots = material['control'].get('field_slots')
    if (type(slots) is not dict or not 1 <= len(slots) <= 3
            or any(not re.fullmatch(r'(?:memo|memo_action|answer_text_private)_[0-2]', key)
                   or type(value) is not dict for key, value in slots.items())
            or {int(key.rsplit('_', 1)[1]) for key in slots} != set(range(len(slots)))):
        raise ValueError('piece_slots_invalid')
    # This is private decoding order only. The receiver still projects back to
    # the frozen partition order. Decode the separate answer before originals;
    # this does not certify source separation inside either generated value.
    ordered_keys = sorted(slots, key=lambda key: (
        not key.startswith('answer_text_private_'), int(key.rsplit('_', 1)[1])))
    properties = {key: dict(type='string', minLength=1) for key in ordered_keys}
    fields = dict(type='object', properties=properties, required=list(properties), additionalProperties=False)
    return dict(type='object', properties=dict(field_blocks=fields), required=['field_blocks'],
                additionalProperties=False)


def _piece_pair_prefix(prefixes, width, eos, invalid_tokens, *, make_indices=None, token_lists=False):
    # The pinned Transformers prefix processor indexes a scores row with
    # this return value. Reuse large index tensors only within one row of
    # this forward, and only for an identical list of parser choices.
    last_large = [None] * len(prefixes)
    previous = [None] * len(prefixes)
    finished = [False] * len(prefixes)

    def allowed(row, sent):
        if finished[row]:
            return list(eos)
        # The pinned LMFE wrapper materializes exactly this list for
        # get_allowed_tokens. Validate the last token from the same copy.
        history = sent.tolist() if token_lists and not isinstance(sent, list) else sent
        if len(history) > width:
            token = int(history[-1])
            if token not in previous[row] or token in invalid_tokens:
                raise _PairDoesNotFit(started=True)
            if token in eos:
                finished[row] = True
                return list(eos)
        # Each parser sees one independent sequence, including its original
        # padded prompt. A finished peer can only contribute padding.
        if make_indices is None:
            try:
                choices = semantic_free_text_tokens(prefixes[row], 0, sent, set(), invalid_tokens)
            except _SemanticTokenContinuationUnavailable:
                raise _PairDoesNotFit(started=True) from None
            previous[row] = choices
            return choices
        # Piece has no extra blocked prose tokens. Its parser still runs
        # on every step. Never key by a free-text shortcut or a list id:
        # a changed schema state can change the legal continuations.
        raw = (prefixes[row].token_enforcer.get_allowed_tokens(history).allowed_tokens
               if token_lists else prefixes[row](0, sent))
        if len(raw) >= 4096:
            cached = last_large[row]
            if cached is not None and cached[0] == raw:
                previous[row] = cached[1]
                return cached[2]
            snapshot = raw.copy() if type(raw) is list else tuple(raw)
            valid = [token for token in snapshot if token not in invalid_tokens]
            if not valid:
                raise _PairDoesNotFit(started=True)
            indices = make_indices(valid)
            last_large[row] = (snapshot, valid, indices)
            previous[row] = valid
            return indices
        choices = [token for token in raw if token not in invalid_tokens]
        if not choices:
            raise _PairDoesNotFit(started=True)
        previous[row] = choices
        return choices
    return allowed


def piece_json_parser(messages, alphabet):
    from lmformatenforcer import CharacterLevelParserConfig, JsonSchemaParser
    return JsonSchemaParser(piece_output_schema(messages),
        config=CharacterLevelParserConfig(alphabet=alphabet, force_json_field_order=True))


def _correction_target_context_messages_valid(messages):
    """Admit only a complete, locator-bound AI target context, never arbitrary history."""
    try:
        if (type(messages) is not list or len(messages) != 3
                or any(type(row) is not dict or set(row) != {'role', 'content'} for row in messages)
                or [row['role'] for row in messages] != ['system', 'assistant', 'user']
                or any(type(row['content']) is not str or not row['content'] for row in messages)):
            return False
        context = json.loads(messages[1]['content'])
        material = json.loads(messages[2]['content'])
        if (type(context) is not dict or set(context) != {'ai_interpretation_targets'}
                or type(context['ai_interpretation_targets']) is not list
                or not context['ai_interpretation_targets'] or type(material) is not dict):
            return False
        targets = context['ai_interpretation_targets']
        histories = material.get('past_user_records', [])
        if type(histories) is not list or any(type(row) is not dict for row in histories):
            return False
        records = [('', material.get('current_input_id'), material)]
        records.extend((f'past_user_records[{index}].', row.get('input_id'), row)
                       for index, row in enumerate(histories))
        target_fields = {'source_role', 'context_ref', 'parent_input_id', 'correction_source_path',
                         'correction_id', 'target_event_id', 'target_ai_interpretation'}
        count = 0
        for prefix, parent_id, record in records:
            corrections = record.get('interpretation_corrections', [])
            if type(corrections) is not list:
                return False
            for index, correction in enumerate(corrections):
                if (type(correction) is not dict or count >= len(targets)
                        or correction.get('source_role') != 'USER_INTERPRETATION_CORRECTION'
                        or 'target_ai_interpretation' in correction
                        or type(parent_id) is not str or not parent_id.strip()):
                    return False
                target = targets[count]
                reference = f'ai_interpretation_targets[{count}]'
                if (type(target) is not dict or set(target) != target_fields
                        or any(type(value) is not str or not value.strip() for value in target.values())
                        or target['source_role'] != 'AI_INTERPRETATION_TARGET'
                        or target['context_ref'] != reference
                        or correction.get('target_ai_context_ref') != reference
                        or target['parent_input_id'] != parent_id
                        or target['correction_source_path'] != prefix + f'interpretation_corrections[{index}]'
                        or any(target[key] != correction.get(key) for key in ('correction_id', 'target_event_id'))):
                    return False
                count += 1
        return count == len(targets)
    except (ValueError, TypeError, KeyError):
        return False


class _PairDoesNotFit(Exception):
    """The independent, unchanged single-request path can serve these inputs."""

    def __init__(self, *, started=False, fallback_rows=None):
        self.started = started
        self.fallback_rows = fallback_rows
        super().__init__()


class _GenerationBusy(Exception):
    pass


# A queued ordinary reply starts passing new short requests after 20 seconds.
# A Map phase gets a turn under continuous foreground traffic at a boundary
# between forwards. The interval restarts on completion of each Map phase.
_FOREGROUND_PRIORITY_SECONDS = 20
_MAP_PHASE_PRIORITY_AGE_SECONDS = 40


class _GenerationTicket:
    def __init__(self, *, short, map_phase, lane=None, cohort=None):
        self.arrived = time.monotonic()
        self.short = short
        self.lane = lane
        self.cohort = cohort
        self.map_phase = map_phase


def _compact_service_seconds(row):
    """Reserve enough time for the active short writer's padded batch."""
    size = len(row.cohort) if row.cohort is not None else 1
    if size > 16:
        return 7.0
    return 6.0 if size > 12 else 5.0


def _mixed_ordinary_prefixes(cohort):
    # Two public templates may need separate cold prefills. Never read
    # the user message when estimating service time.
    return len({item[0][0]['content'] for item in cohort if item and item[0]}) > 1


def _mixed_deadline_turn(foreground, now, consecutive_plus, last_compact, last_piece, last_ordinary,
                         *, prefer_ready_piece_four=False, completed_quartet=float('-inf'), bound_piece_wait=False,
                         last_quartet_seconds=float('inf'), ordinary_system_cache=False):
    """Choose a legal cohort at a forward boundary using the observed 9B service times."""
    plus = [row for row in foreground if row.lane == 'plus']
    waiting = [row for row in foreground if row.lane != 'plus']
    if not waiting:
        return plus[0]
    oldest = min(waiting, key=lambda row: row.arrived)
    # Regular Free and other unclassified foreground work still make progress
    # as new cohorts arrive. Preserve FIFO among already aged work.
    pick = min(waiting, key=_GenerationQueue._foreground_rank)
    followup_quartet = None
    if now - oldest.arrived >= 40:
        pick = oldest
    else:
        cohorts = {}
        for row in waiting:
            if row.lane in ('compact', 'ordinary_free', 'piece') and row.cohort is not None:
                if len(row.cohort) >= (2 if row.lane == 'piece' else 4):
                    cohorts.setdefault(row.lane, row)
        compact = cohorts.get('compact')
        ordinary = cohorts.get('ordinary_free')
        piece = cohorts.get('piece')
        if now - oldest.arrived < 20 and (compact or piece or ordinary):
            # A burst earns one timely turn for each ready foreground product.
            # The first compact and Piece precede ordinary's longer prefill.
            if compact and last_compact < oldest.arrived:
                pick = compact
            elif piece and last_piece < oldest.arrived:
                pick = piece
                if prefer_ready_piece_four:
                    first_piece = next(row for row in waiting if row.lane == 'piece')
                    if now - first_piece.arrived >= 8:
                        pick = first_piece
                    else:
                        # At the first Piece turn, use an already complete
                        # quartet. Never wait for pending owners to join.
                        pick = next((row for row in waiting if row.lane == 'piece' and
                                     row.cohort is not None and len(row.cohort) >= 4), piece)
            elif (ordinary and len(ordinary.cohort) > 4 and last_ordinary < ordinary.arrived
                  and last_compact >= oldest.arrived and completed_quartet >= oldest.arrived):
                # The first two short turns can finish in either order.
                # Take one more full short group only when it can still meet
                # its deadline and more than one large group is waiting.
                large = [row for row in waiting if row.lane == 'compact'
                         and row.cohort is not None and len(row.cohort) >= 12]
                pick = (large[0] if len(large) >= 2 and
                        now + _compact_service_seconds(large[0]) <= large[0].arrived + 20
                        else ordinary)
            elif ordinary and last_ordinary < oldest.arrived and now + 8.5 <= ordinary.arrived + 20:
                pick = ordinary
                if completed_quartet > last_compact >= oldest.arrived:
                    # Native compact12 spans were under 5s and an ordinary4
                    # with a warm public prefix took 5.1–5.6s. When both
                    # cannot finish by 20s, protect the larger waiting group.
                    full = [row for row in waiting if row.lane == 'compact'
                            and row.cohort is not None and 12 <= len(row.cohort) <= 20]
                    cost = _compact_service_seconds(full[0]) if full else 5.0
                    if (len(full) >= 2 and now + cost <= full[0].arrived + 20
                            and now + cost + 5.5 > min(ordinary.arrived, full[0].arrived) + 20):
                        pick = full[0]
            elif (ordinary and last_ordinary < ordinary.arrived and compact
                  and last_compact >= completed_quartet >= oldest.arrived
                  and now + _compact_service_seconds(compact) > compact.arrived + 20):
                # The quick turns have run and another short group cannot
                # meet its deadline. Give the still-unserved ordinary group
                # this slot before the Plus reserve and aged queue take over.
                pick = ordinary
            elif compact:
                pick = compact
            else:
                pick = piece or ordinary
        elif ordinary and last_ordinary < ordinary.arrived:
            pick = ordinary
        elif piece and now - piece.arrived >= 20 and now - last_piece >= 8:
            pick = piece
        # A wide Free group with different public templates may need
        # two cold prefills. Its longer pass can push the second Piece
        # quartet behind the Plus reserve. Use the gap after the second
        # compact turn, only when neither wide Free turn can finish in
        # the first 20s. The usual Plus and map bounds still apply.
        if (bound_piece_wait and piece and len(piece.cohort) == 4
                and ordinary and pick is ordinary and len(ordinary.cohort) > 4
                and last_ordinary < ordinary.arrived and last_quartet_seconds < float('inf')
                and piece.arrived <= completed_quartet <= last_piece < last_compact
                and now < piece.arrived + 20 and now + 8.5 > ordinary.arrived + 20
                and (not compact or now + _compact_service_seconds(compact) > compact.arrived + 20)
                and _mixed_ordinary_prefixes(ordinary.cohort)):
            pick = piece
            followup_quartet = piece
        # During a burst the second quartet can be just under 20s old
        # when ordinary Free finishes. Do not spend that gap on a third
        # compact pass that cannot make its own deadline. Require a
        # successful Piece turn and intervening Free work in this wave.
        if (bound_piece_wait and piece and len(piece.cohort) == 4 and last_quartet_seconds < float('inf')
                and piece.arrived <= completed_quartet <= last_piece < last_ordinary
                and now - last_piece >= 8 and 18 <= now - piece.arrived < 28
                and (pick is piece or (pick.lane == 'compact'
                                       and now + _compact_service_seconds(pick) > pick.arrived + 20))):
            pick = piece
            followup_quartet = piece
    past_due = None
    if bound_piece_wait:
        past_due = next((row for row in waiting if row.lane == 'piece' and row.cohort is not None
                         and len(row.cohort) >= 2 and now - row.arrived >= 28), None)
        if past_due is not None:
            non_piece = [row for row in waiting if row.lane != 'piece']
            # After an overdue Piece, the oldest waiting regular work gets a
            # turn before another such promotion. Keep the Plus reserve below.
            regular_waiting = any(row.lane in ('compact', 'ordinary_free') for row in non_piece)
            if now - last_piece >= 8 and (last_compact > last_piece
                    or last_piece < oldest.arrived or not regular_waiting):
                pick = past_due
            elif non_piece and last_compact <= last_piece and non_piece[0].arrived <= last_piece:
                pick = non_piece[0]
    if not plus or consecutive_plus >= 2:
        return pick
    # The longest measured Plus pair took 7.01 s, native ordinary4 8.42 s
    # and compact12 4.72 s. Include one forced non-Plus turn per two Plus.
    # Handle each arrival's own deadline, including later overlapping waves.
    service = _compact_service_seconds(pick) if pick.lane == 'compact' else (
        6.5 if pick.lane == 'piece' else 8.5)
    if pick.lane == 'ordinary_free' and pick.cohort is not None and len(pick.cohort) > 4:
        service = 10.5
        # The two original Free writers can now reuse separate prefills
        # in one pass. Keep the full split reserve for each Plus cohort.
        if (ordinary_system_cache and _mixed_ordinary_prefixes(pick.cohort)
                and all(item and item[0] and _free_writer_group(item[0][0]['content'])
                        == _ORDINARY_FREE_WRITER_SHA256 for item in pick.cohort)):
            service = 8.0
    if pick is followup_quartet:
        # Recent matching quartets took about 4–5s. Keep a margin over
        # the preceding turn, and the full split reserve for every Plus.
        service = min(service, max(5.5, last_quartet_seconds + 1.0))
    if pick is past_due:
        service = 7.5  # measured overdue pair 6.96s, full quartet 7.46s
    if pick.lane == 'piece' and pick.cohort is not None and len(pick.cohort) > 4:
        service = 15.0  # preserve Plus time even if the wider pass has to split
    plus_seconds = 0.0
    for count, row in enumerate(plus, 1):
        # Keep each pair's reserve if the cohort needs to split. In
        # particular, eight Plus requests retain their 30-second reserve.
        size = len(row.cohort) if row.cohort else 1
        plus_seconds += 7.5 * ((size + 1) // 2)
        interleaves = (count - 1 + consecutive_plus) // 2
        if now + service + plus_seconds + 8.5 * interleaves + 1.5 >= row.arrived + 60:
            return plus[0]
    return pick


class _GenerationQueue:
    """Serialize GPU forwards with bounded foreground and background priority."""

    def __init__(self, *, foreground_deadlines=False, mixed_service_deadlines=False, prefer_ready_piece_four=False,
                 ordinary_system_cache=False):
        self.ordinary_system_cache = ordinary_system_cache
        self.foreground_deadlines = foreground_deadlines
        self.mixed_service_deadlines = mixed_service_deadlines
        self.prefer_ready_piece_four = prefer_ready_piece_four
        self.serving_lane = None
        self.consecutive_plus = 0
        self.completed_piece_quartet = float('-inf')
        self.last_quartet_seconds = float('inf')
        self.last_ordinary_finished = float('-inf')
        self.last_piece_finished = float('-inf')
        self.last_compact_finished = float('-inf')
        self.condition = threading.Condition()
        self.waiting = []
        self.collecting_plus = 0
        self.reserved = None
        self.held = False
        self.serving_map = False
        self.last_map_finished = float('-inf')

    def _next(self):
        oldest_map = next((row for row in self.waiting if row.map_phase), None)
        foreground = [row for row in self.waiting if not row.map_phase]
        if oldest_map is not None:
            map_age = time.monotonic() - max(oldest_map.arrived, self.last_map_finished)
            if map_age >= _MAP_PHASE_PRIORITY_AGE_SECONDS:
                return oldest_map
            if not foreground:
                return None if self.collecting_plus else oldest_map
        if self.foreground_deadlines:
            now = time.monotonic()
            if self.mixed_service_deadlines:
                return _mixed_deadline_turn(foreground, now, self.consecutive_plus, self.last_compact_finished,
                                            self.last_piece_finished, self.last_ordinary_finished,
                                            prefer_ready_piece_four=self.prefer_ready_piece_four,
                                            completed_quartet=self.completed_piece_quartet
                                            if self.prefer_ready_piece_four else float('-inf'),
                                            bound_piece_wait=self.prefer_ready_piece_four,
                                            ordinary_system_cache=self.ordinary_system_cache,
                                            last_quartet_seconds=self.last_quartet_seconds)
            plus = [row for row in foreground if row.lane == 'plus']
            if plus:
                # Estimate a paired Plus forward at nine seconds. Allow one
                # short turn after every two Plus forwards and a boundary margin.
                reserve = 9 * len(plus) + 6 * ((len(plus) - 1) // 2) + 6
                other = [row for row in foreground if row.lane != 'plus']
                if self.consecutive_plus >= 2 and other:
                    # The interleaved turn goes to the oldest waiting work,
                    # including an ordinary Free pair delayed by the initial wave.
                    return min(other, key=self._foreground_rank)
                short_still_fits = any(row.short and now + 3 <= row.arrived + 20 for row in other)
                if (now >= plus[0].arrived + 60 - reserve
                        and (now >= plus[0].arrived + 20 or not short_still_fits)):
                    return plus[0]
            oldest_arrival = min(row.arrived for row in foreground)
            if len(foreground) >= 8 and now - oldest_arrival < 20:
                compact = next((row for row in foreground if row.lane in ('compact', 'ordinary_free')
                                and row.cohort is not None and len(row.cohort) >= 4), None)
                ready_piece = next((row for row in foreground if row.lane == 'piece'
                                    and row.cohort is not None and len(row.cohort) >= 2), None)
                if compact and ready_piece:
                    if self.last_compact_finished < oldest_arrival or now - self.last_piece_finished < 3:
                        return compact
                    return ready_piece
            # After the initial twenty-second window, an overdue Piece gets
            # a turn, with room between forwards for waiting Free observations.
            piece = next((row for row in foreground if row.lane == 'piece'), None)
            if piece and now - piece.arrived >= 20 and now - self.last_piece_finished >= 8:
                return piece
        return min(foreground, key=self._foreground_rank)

    def keep_piece_quartets(self):
        # A single wide Piece forward can consume the second short Free
        # turn. Leave a scheduling boundary between quartets in a burst.
        with self.condition:
            return self.mixed_service_deadlines and (
                self.serving_lane == 'compact' or any(row.lane == 'compact' for row in self.waiting))

    def note_completed_piece_quartet(self):
        # Caller owns the GPU lease and all four independent rows reached EOS.
        self.completed_piece_quartet = time.monotonic()

    @staticmethod
    def _foreground_rank(row):
        return row.arrived + (0 if row.short else _FOREGROUND_PRIORITY_SECONDS)

    def acquire(self, blocking=True, timeout=None, *, map_phase=False, short=False, lane=None, cohort=None):
        with self.condition:
            if not blocking:
                if self.held or self.waiting or (map_phase and self.collecting_plus):
                    return False
                self.held = True
                self.serving_map = map_phase
                self.serving_lane = lane
                return True
            ticket = _GenerationTicket(short=short, map_phase=map_phase, lane=lane, cohort=cohort)
            self.waiting.append(ticket)

            def ready():
                # Cohort sizes and ages can change between wakeups. Pick once
                # per free slot so contenders cannot each defer to the other.
                if self.held:
                    return False
                if self.reserved is None:
                    self.reserved = self._next()
                return self.reserved is ticket

            try:
                if not self.condition.wait_for(ready, timeout):
                    return False
                self.held = True
                self.serving_map = map_phase
                self.serving_lane = lane
                return True
            finally:
                if self.reserved is ticket:
                    self.reserved = None
                self.waiting.remove(ticket)
                if not self.held:
                    self.condition.notify_all()

    def acquire_after_collection(self, collect, admit_by, **hints):
        # A short foreground turn may start while Plus is assembling.
        # A new map phase may not jump ahead of that pending foreground
        # work. Register the actual ticket under the same condition.
        with self.condition:
            self.collecting_plus += 1
        try:
            collect()
        except BaseException:
            with self.condition:
                self.collecting_plus -= 1
                self.condition.notify_all()
            raise
        with self.condition:
            self.collecting_plus -= 1
            self.condition.notify_all()
            return self.acquire(timeout=max(0, admit_by - time.monotonic()),
                                short=False, lane='plus', **hints)

    def release(self):
        with self.condition:
            if self.foreground_deadlines:
                if self.serving_lane == 'ordinary_free':
                    self.last_ordinary_finished = time.monotonic()
                self.consecutive_plus = self.consecutive_plus + 1 if self.serving_lane == 'plus' else 0
                if self.serving_lane == 'piece':
                    finished = time.monotonic()
                    # The span from the last Free release also counts
                    # intervening work, so it cannot understate Piece time.
                    self.last_quartet_seconds = (finished - self.last_compact_finished
                        if self.completed_piece_quartet > self.last_piece_finished else float('inf'))
                    self.last_piece_finished = finished
                elif self.serving_lane in ('compact', 'ordinary_free'):
                    self.last_compact_finished = time.monotonic()
                self.serving_lane = None
            if self.serving_map:
                self.last_map_finished = time.monotonic()
                self.serving_map = False
            self.held = False
            self.condition.notify_all()


def _initial_observation_pair_input(messages):
    """Recognize the current-only Emlis writer contract, shared credentials notwithstanding."""
    try:
        material = json.loads(messages[1]['content'])
    except (ValueError, RecursionError):
        return False
    if (type(material) is not dict or set(material) != {'schema_version', 'records', 'user_frame_feedback'}
            or material['schema_version'] != 'source_grounded_active_meaning.v1'
            or material['user_frame_feedback'] != [] or type(material['records']) is not list
            or len(material['records']) != 1):
        return False
    return _original_observation_record(material['records'][0], 'CURRENT_INPUT')


def _original_observation_record(record, scope):
    if (type(record) is not dict or set(record) != {'scope', 'metadata', 'meaning_state', 'active_state',
            'active_fields', 'source_duties', 'unknowns', 'conflicts', 'annotations', 'source_updates'}
            or record['scope'] != scope or record['active_state'] != 'RESOLVED'
            or record['source_updates'] != [] or type(record['metadata']) is not dict):
        return False
    emotions = record['metadata'].get('emotions')
    if type(emotions) is not list or not emotions or '自己理解' in emotions:
        return False
    fields = record['active_fields']
    return (type(fields) is list and bool(fields) and all(type(field) is dict
        and field.get('source_role') == 'ORIGINAL_INPUT' and field.get('field_path') in ('memo', 'memo_action')
        for field in fields))


# Bound to ordinary Plus initial final/pre-question writers and one scoped history.
# A changed writer uses the same normal single path until its paired output is checked.
_PLUS_ONE_PAST_WRITER = '5147157f31798aafb215ed80b3e4013698d115c5289a05799383f4ad3be9e69b'
_PLUS_ONE_PAST_ADDRESSED_WRITER = '44afc3aab9697e2948a9612a98d2e58b7b700e41e0e2c4792d814450d2733f48'
_PLUS_INITIAL_WRITERS = {
    'd78be62d5af84c6afde1df64671d63df568db6a01c8400c2cda6a6727dba382a': ('bound_field_and_answer_context.v1', 'PRE_QUESTION'),
    _PLUS_ONE_PAST_WRITER: ('bound_field_and_answer_context.v1', None),
    # The alternate public instructions use a placeholder for the addressee.
    _PLUS_ONE_PAST_ADDRESSED_WRITER: ('bound_field_and_answer_context.v1', None),
    '951b8bcd91c49102dcd91abe1f39c38baed92769f3fb77d591421ee0081fa4c5': ('bound_field_and_answer_context.v1', None),
    'dc5865edd6bf119efdc06405b1c1cf4df5eedef6c190acaf06f5fcb5e2fbbc90': ('bound_field_and_answer_context.v1', 'PRE_QUESTION'),
    '45c879e2f661a4e26dcd0b9dddc96e331f65d0567fb2f89616678b39ed9e937c': ('scoped_initial_history.v4', None),
    '9cd553312d343042237acbfc4bad85face2ee3edffc22f1eccc8833514a5aa00': ('bound_field_and_answer_context.v1', None),
    'bbe467606db38b17f42dbe70ae84ab23936d06fdf1704ca74a5a25e911f09985': ('bound_field_and_answer_context.v1', 'PRE_QUESTION'),
    '4677b0cf524070012ea7d57932ced0ca943861d892f7cae67158e44acb5eedf4': ('scoped_initial_history.v4', None),
}


def _plus_initial_pair_input(messages):
    signature = hashlib.sha256(messages[0]['content'].encode()).hexdigest()
    if signature not in _PLUS_INITIAL_WRITERS:
        return False
    version, stage = _PLUS_INITIAL_WRITERS[signature]
    try:
        material = json.loads(messages[1]['content'])
    except (ValueError, RecursionError):
        return False
    keys = {'schema_version', 'records', 'user_frame_feedback', 'source_context_version'}
    scopes = ['CURRENT_INPUT']
    if stage:
        keys.add('response_purpose')
    if version == 'scoped_initial_history.v4':
        keys.add('history_followup')
        scopes.append('PAST_RECORD')
    elif signature in (_PLUS_ONE_PAST_WRITER, _PLUS_ONE_PAST_ADDRESSED_WRITER):
        # This writer carries exactly one original record in addition to
        # the current one, without the scoped follow-up envelope.
        scopes.append('PAST_RECORD')
    return (type(material) is dict and set(material) == keys
        and material['schema_version'] == 'source_grounded_active_meaning.v1'
        and material['source_context_version'] == version and material['user_frame_feedback'] == []
        and (not stage or material['response_purpose'] == {'stage': stage})
        and type(material['records']) is list and len(material['records']) == len(scopes)
        and all(_original_observation_record(record, scope) for record, scope in zip(material['records'], scopes)))


# Only the previously measured short Free writer is eligible for a wider forward.
_COMPACT_FREE_WRITER_SHA256 = 'ad9db8e0aadd5ead69b399fd8ed3fde8035aa68b39993775f64aa414cc969b7b'
_ORDINARY_FREE_WRITER_SHA256 = '3c540056a3c78a27d9212bba0b67950cafe0e9a3a8f49552767647133aae1a32'
_PIECE_WIDE_WRITER_SHA256 = 'cc896e3e38f9bd241243beeaa5df15c32ac9648c14f84f385be5a2fe1bfe85f0'


_COMPACT_ADDRESSED_SHA256 = '1b0e24f38c00f3e5fa550d5dbb4ca7de83e1b24817f4880b5cd84244105e1c64'
_ORDINARY_ADDRESSED_SHA256 = '812d6bc7db379c0ed3b4acf7ef83abc696229cb4724f307010963131d352c521'
_PIECE_MEMO_ONLY_SHA256 = 'f0ef164d12eccd1d90d8a475932d3ad92aee245788c3e6febdb5d58f8a553e7a'


def _free_writer_group(system):
    digest = hashlib.sha256(system.encode()).hexdigest()
    if digest == _COMPACT_ADDRESSED_SHA256:
        return _COMPACT_FREE_WRITER_SHA256
    if digest == _ORDINARY_ADDRESSED_SHA256:
        return _ORDINARY_FREE_WRITER_SHA256
    return digest


def _piece_exact_memo_partition(control, source):
    """Only batch unplanned rows when every slot resolves to the saved memo.

    The source planner can omit content_selection. This check admits a tensor
    shape only. It supplies no plan and does not authorize the resulting body.
    """
    original, fields = source.get('original'), source.get('text_fields')
    partition, slots = control.get('block_partition'), control['field_slots']
    if (control.get('model_body_only') is not True
            or control.get('source_selections_are_not_written_propositions') is not True
            or control.get('authorship') != 'USER_OWNED_COCOLON_SHAPED'
            or control.get('language') != 'ja' or 'active_source_update' in control
            or type(partition) is not list or len(partition) != len(slots)
            or type(original) is not dict or original.get('id') != source['source_id']
            or type(fields) is not dict or type(fields.get('memo')) is not str
            or fields['memo'] != original.get('memo')):
        return False
    memo = fields['memo']
    cursor = 0
    for index, span in enumerate(partition):
        if type(span) is not dict:
            return False
        start, end = span.get('scalar_start'), span.get('scalar_end')
        slot = slots[f'memo_{index}']
        if (type(start) is not int or type(end) is not int
                or not cursor <= start < end <= len(memo) or memo[cursor:start].strip()
                or not memo[start:end].strip()
                or span != dict(source_id=source['source_id'], field_path='memo',
                                scalar_start=start, scalar_end=end)
                or type(slot.get('scalar_start')) is not int or type(slot.get('scalar_end')) is not int
                or slot != dict(span, source_role='ORIGINAL_INPUT', literal=memo[start:end])):
            return False
        cursor = end
    return not memo[cursor:].strip()


def _wide_piece_source_id(messages, material):
    """Keep the wide lane on the frozen original-memo writer and source stage."""
    signature = hashlib.sha256(messages[0]['content'].encode()).hexdigest()
    control, sources = material['control'], material.get('sources')
    if signature == _PIECE_MEMO_ONLY_SHA256:
        if control.get('original_memo_only') is not True:
            return None
    elif signature != _PIECE_WIDE_WRITER_SHA256 or 'original_memo_only' in control:
        return None
    if (control.get('realization_profile') != 'piece.cmee_realization.v3'
            or control.get('source_stage') != 'normal_observation'
            or control.get('format_type') != 'short_essay'
            or 'requested_format' not in control or control['requested_format'] is not None
            or ('content_selection' in control and not isinstance(control['content_selection'], dict))
            or any(key in control for key in (
                'layout_fit_max_characters', 'long_memo_selection',
                'interpretation_correction', 'effective_round_sources', 'authoring_constraints'))
            or type(sources) is not list or len(sources) != 1 or type(sources[0]) is not dict):
        return None
    source = sources[0]
    source_id = source.get('source_id')
    slots = control['field_slots']
    if (type(source_id) is not str or not source_id or source.get('role') != 'ORIGINAL_INPUT'
            or source.get('parent_record_id') is not None
            or not 1 <= len(slots) <= (2 if signature == _PIECE_MEMO_ONLY_SHA256 else 3)
            or any(key != f'memo_{index}' or slot.get('field_path') != 'memo'
                   or slot.get('source_id') != source_id or slot.get('source_role') != 'ORIGINAL_INPUT'
                   or type(slot.get('literal')) is not str or not 1 <= len(slot['literal']) <= 128
                   for index, (key, slot) in enumerate(sorted(slots.items())))):
        return None
    if 'content_selection' not in control and not _piece_exact_memo_partition(control, source):
        return None
    return source_id


_PIECE_JSON_OPENING = '{"field_blocks":{"memo_0":"'


def _piece_opening_tokens(messages, tokenizer, width, budget, eos, invalid_tokens):
    """Only the fixed JSON syntax before the first character of a saved memo."""
    sources = set()
    three_slots = False
    for conversation in messages:
        material = json.loads(conversation[1]['content'])
        source_id = _wide_piece_source_id(conversation, material)
        if source_id is None or source_id in sources:
            return ()
        sources.add(source_id)
        control, source = material['control'], material['sources'][0]
        if not _piece_exact_memo_partition(control, source):
            return ()
        three_slots |= len(control['field_slots']) == 3
    ids = tokenizer.encode(_PIECE_JSON_OPENING, add_special_tokens=False)
    if (not ids or any(token in eos or token in invalid_tokens for token in ids)
            or tokenizer.decode(ids, skip_special_tokens=True,
                                clean_up_tokenization_spaces=False) != _PIECE_JSON_OPENING):
        return ()
    # Include the opening in both the original decode budget and the new
    # prefill width. Do not change the admission, chunk or split decision.
    count = len(messages)
    limit = 2560 if count <= 2 else 2432 if three_slots else 2304
    chunk = 64 * (4096 // (64 * count))
    if (width + len(ids) > limit or budget - len(ids) < 128
            or (count > 2 and width <= chunk < width + len(ids))):
        return ()
    return ids


def _prefill_piece_opening(encoding, opening, budget, prefix, make_prefix, torch):
    """Advance each private parser exactly as for separately decoded tokens."""
    if not opening:
        return encoding, budget, prefix
    ids, mask = encoding['input_ids'], encoding['attention_mask']
    try:
        for row, history in enumerate(ids.tolist()):
            for token in opening:
                if token not in prefix(row, history):
                    raise _PairDoesNotFit()
                history = history + [token]
    except _PairDoesNotFit:
        # A different valid spelling may be required by a row's token
        # enforcer. Restart all parsers before ordinary decode.
        return encoding, budget, make_prefix()
    shape = (ids.shape[0], len(opening))
    return {'input_ids': torch.cat((ids, ids.new_tensor([opening]).expand(*shape)), dim=1),
            'attention_mask': torch.cat((mask, mask.new_ones(shape)), dim=1)}, budget - len(opening), prefix


_wide_reclaim_used = ContextVar('emlis_wide_reclaim_used', default=False)


def _wide_batch_options(cuda, device, check, *, rows, reclaim):
    free, _ = cuda.mem_get_info(device)
    try:
        return check(free)
    except _PairDoesNotFit:
        if not reclaim or _wide_reclaim_used.get():
            raise
        # Reserved memory can contain split blocks that CUDA cannot release.
        # Use its upper bound only to avoid a futile empty_cache. Admission
        # still uses a new physical reading and the unchanged token limits.
        idle = max(0, cuda.memory_reserved(device) - cuda.memory_allocated(device))
        try:
            check(free + idle)
        except _PairDoesNotFit:
            possible = False
        else:
            possible = True
        if not possible:
            print(json.dumps(dict(event='emlis_wide_memory_fallback', rows=rows,
                                  free_mib=free >> 20, idle_mib=idle >> 20)), flush=True)
            raise
    _wide_reclaim_used.set(True)
    cuda.empty_cache()
    measured, _ = cuda.mem_get_info(device)
    print(json.dumps(dict(event='emlis_wide_memory_remeasured', rows=rows,
                          before_mib=free >> 20, after_mib=measured >> 20)), flush=True)
    return check(measured)


def _wide_piece_check(messages, width, context_tokens):
    sources = set()
    three_slots = False
    for conversation in messages:
        material = json.loads(conversation[1]['content'])
        source_id = _wide_piece_source_id(conversation, material)
        if source_id is None or source_id in sources:
            raise _PairDoesNotFit(fallback_rows=2)
        sources.add(source_id)
        three_slots |= len(material['control']['field_slots']) == 3
    if len(messages) > 4:
        return partial(_large_piece_options, len(messages), width, context_tokens=context_tokens,
                       three_slots=three_slots)
    return partial(_wide_piece_options, len(messages), width, context_tokens=context_tokens,
                   three_slots=three_slots)


def _large_piece_options(count, width, free_bytes, context_tokens, *, three_slots):
    # At most two quartets of KV state, but only one 4096-token prefill
    # block at a time. Preserve the original per-row input and output bounds.
    if (not 5 <= count <= 8 or not 0 < width <= (2432 if three_slots else 2304)
            or free_bytes < 11 * (1 << 29)):
        raise _PairDoesNotFit(fallback_rows=4)
    budget = min(2048, 20480 // count - width, context_tokens - width)
    if budget < 128:
        raise _PairDoesNotFit(fallback_rows=4)
    chunk = 64 * (4096 // (64 * count))
    return budget, {'prefill_chunk_size': chunk} if width > chunk else {}


def _wide_piece_options(count, width, free_bytes, context_tokens, *, three_slots=False):
    # Bound per-row full context and the aggregate cache, independently of the
    # largest new activation block admitted by native chunked prefill.
    gib = 1024 ** 3
    width_limit = 2432 if three_slots else 2304
    if not 3 <= count <= 4 or not 0 < width <= width_limit or free_bytes < 7 * gib // 2:
        raise _PairDoesNotFit(fallback_rows=2)
    budget = min(2048, 10240 // count - width, context_tokens - width)
    if budget < 128:
        raise _PairDoesNotFit(fallback_rows=2)
    chunk = 64 * (4096 // (64 * count))
    return budget, {'prefill_chunk_size': chunk} if width > chunk else {}


def _wide_plus_options(count, width, free_bytes, context_tokens):
    if 5 <= count <= 8:
        # The 8-row writer retains at least 256 generated tokens at its
        # maximum width. Apply the full context and prefill limits per run.
        if not 0 < width <= 2048 or free_bytes < 5 * (1 << 30):
            raise _PairDoesNotFit(fallback_rows=4)
        budget = min(2048, 18432 // count - width, context_tokens - width)
        if budget < 256:
            raise _PairDoesNotFit(fallback_rows=4)
        chunk = 64 * (4096 // (64 * count))
        return budget, {'prefill_chunk_size': chunk} if width > chunk else {}
    # Use the same aggregate cache and activation limits as a Piece quartet.
    if width > 2048:
        raise _PairDoesNotFit(fallback_rows=2)
    return _wide_piece_options(count, width, free_bytes, context_tokens)


def _compact_free_decode_budget(count, width, free_bytes):
    # Four rows use the released natural prefill limit. Extra rows keep
    # below the Piece pair's 2 x 2560 input ceiling, with extra headroom
    # for per-row linear-attention state. Total cached tokens stay <= 8192.
    gib = 1024 ** 3
    if not 3 <= count <= 8 or not 0 < width <= 1024 or free_bytes < 2 * gib:
        raise _PairDoesNotFit(fallback_rows=2)
    prefill_tokens = 4800 if free_bytes >= 7 * gib // 2 else 4096
    max_rows = min(8, prefill_tokens // width)
    if free_bytes < 3 * gib:
        max_rows = min(4, max_rows)
    if count > max_rows:
        raise _PairDoesNotFit(fallback_rows=max_rows)
    return min(2048, 8192 // count - width)


def _wide_free_options(count, width, writer, free_bytes):
    # The released eight-row path and narrower compact groups are unchanged.
    # Native chunked prefill keeps each new activation block within 4096
    # padded tokens. Each owner's full prompt and greedy decode stay intact.
    if writer == _COMPACT_FREE_WRITER_SHA256 and 3 <= count <= 8:
        return _compact_free_decode_budget(count, width, free_bytes), {}
    gib = 1024 ** 3
    total_tokens = 8192
    if writer == _ORDINARY_FREE_WRITER_SHA256:
        minimum = 7 * gib // 2
        if count > 4:
            minimum, total_tokens = 9 * gib // 2, 14080
        if not 3 <= count <= 8 or not 0 < width <= 1536 or free_bytes < minimum:
            raise _PairDoesNotFit(fallback_rows=4 if count > 4 else 2)
    elif writer == _COMPACT_FREE_WRITER_SHA256:
        # Each tier is limited to the recognized short writer. Retain
        # at least 64 output tokens for the largest supported batch.
        minimum = 15 * gib // 4
        if count > 16:
            minimum, total_tokens = 9 * gib // 2, 14080
        elif count > 12:
            minimum, total_tokens = 17 * gib // 4, 11264
        if not 9 <= count <= 20 or not 0 < width <= 640 or free_bytes < minimum:
            # 17–20 rows fit two existing groups of 12 and 5–8 when
            # sufficient headroom remains. Each subgroup is checked again.
            raise _PairDoesNotFit(fallback_rows=12 if 17 <= count <= 20 and width <= 640 else 8)
    else:
        raise _PairDoesNotFit(fallback_rows=2)
    budget = min(2048, total_tokens // count - width)
    if budget < 64:
        raise _PairDoesNotFit(fallback_rows=8 if count > 8 else 2)
    chunk = 64 * (4096 // (64 * count))
    return budget, {'prefill_chunk_size': chunk} if width > chunk else {}


def _natural_pair_results(token_rows, eos, expired, tokenizer, *, expected_count=2):
    if len(token_rows) != expected_count:
        raise ValueError('natural_pair_rows_invalid')
    results = []
    for tokens in token_rows:
        stop_at = next((i for i, token in enumerate(tokens) if token in eos), None)
        # Once a row finishes, generate pads the remaining steps while its
        # peer continues. A timeout on that peer must not undo the first EOS.
        stopped = stop_at is not None and (not expired or stop_at < len(tokens) - 1)
        visible_tokens = tokens if stop_at is None else tokens[:stop_at]
        text = tokenizer.decode(visible_tokens, skip_special_tokens=True, clean_up_tokenization_spaces=False)
        results.append((text, 'stop' if stopped else 'length'))
    return results


class _NaturalPairGate:
    """Rendezvous for independent requests using the same generation profile."""

    def __init__(self, generate, gpu_lock, window, queue_seconds, deadline, *, profile='natural', max_rows=2, short=True, lane=None):
        self.generate = generate
        self.profile = profile
        self.max_rows = max_rows
        self.collect_before_lock = (lane == 'plus' and isinstance(gpu_lock, _GenerationQueue)
                                    and gpu_lock.mixed_service_deadlines)
        self.generate_pair = generate.piece_pair if profile == 'piece' else generate.natural_pair
        self.gpu_lock = gpu_lock
        self.acquire = (partial(gpu_lock.acquire, short=short, lane=lane) if isinstance(gpu_lock, _GenerationQueue)
                        else gpu_lock.acquire)
        self.window = window
        self.queue_seconds = queue_seconds
        self.deadline = deadline
        self.condition = threading.Condition()
        self.open_group = None

    def _collect(self, group, until):
        # Called under the gate condition. A quiet lane should not spend the
        # entire burst window waiting for work. Each arrival can keep it open
        # for another 80 ms, never beyond the original absolute deadline.
        if not (isinstance(self.gpu_lock, _GenerationQueue) and self.gpu_lock.mixed_service_deadlines):
            self.condition.wait_for(lambda: len(group) == self.max_rows, max(0, until - time.monotonic()))
            return
        while len(group) < self.max_rows and (self.open_group is None or self.open_group is group):
            if (len(group) == 4 and self.profile == 'piece' and self.max_rows > 4
                    and self.open_group is None):
                break
            size = len(group)
            remaining = until - time.monotonic()
            # Close an idle, solitary request sooner. Do not split a Plus
            # cohort being collected while another foreground pass runs.
            quiet = .025 if size == 1 and not (self.collect_before_lock and self.gpu_lock.held) else .080
            # An isolated addressed history request previously bypassed
            # collection. Keep the full overlap window when the GPU is busy.
            if (self.collect_before_lock and size == 1 and not self.gpu_lock.held
                    and group[0][0] and hashlib.sha256(group[0][0][0]['content'].encode()).hexdigest()
                    == _PLUS_ONE_PAST_ADDRESSED_WRITER):
                quiet = .010
            if remaining <= 0 or not self.condition.wait_for(lambda: len(group) > size, min(quiet, remaining)):
                break

    def submit(self, messages, seconds):
        ticket = Future()
        arrived = time.monotonic()
        admit_by = min(self.deadline, arrived + self.queue_seconds)
        with self.condition:
            group = self.open_group
            leader = group is None
            if leader:
                group = []
                self.open_group = group
            group.append((messages, ticket, admit_by))
            if (len(group) == self.max_rows
                    or (self.profile == 'piece' and self.max_rows > 4 and len(group) == 4
                        and isinstance(self.gpu_lock, _GenerationQueue) and self.gpu_lock.keep_piece_quartets())):
                self.open_group = None
            if not leader:
                self.condition.notify_all()
        if leader:
            acquired = False
            try:
                # While the leader waits, other requests may complete this
                # group. Scheduling reads only its current size.
                hints = {'cohort': group} if isinstance(self.gpu_lock, _GenerationQueue) else {}
                if self.collect_before_lock:
                    # The Plus rendezvous must not hold an idle GPU while
                    # short foreground work is already able to start.
                    def collect():
                        with self.condition:
                            self._collect(group, min(arrived + self.window, admit_by))
                    acquired = self.gpu_lock.acquire_after_collection(collect, admit_by, **hints)
                else:
                    acquired = self.acquire(timeout=max(0, admit_by - time.monotonic()), **hints)
                with self.condition:
                    if acquired and not self.collect_before_lock:
                        self._collect(group, min(arrived + self.window, admit_by))
                    if self.open_group is group:
                        self.open_group = None
                if acquired:
                    marker = _wide_reclaim_used.set(False)
                    try:
                        self._run(group, seconds)
                    finally:
                        _wide_reclaim_used.reset(marker)
                else:
                    # A later arrival may still have its own time left.
                    for _, pending, _ in group:
                        pending.set_result((None, self.deadline))
            except Exception as exc:
                with self.condition:
                    if self.open_group is group:
                        self.open_group = None
                    for _, pending, _ in group:
                        if not pending.done():
                            pending.set_exception(exc)
            finally:
                if acquired:
                    self.gpu_lock.release()
        result, info = ticket.result()
        if result is not None:
            return result, info
        # Fallbacks reenter the original GPU lock independently. An early
        # reply can return while a peer waits, and an expired peer cannot run.
        remaining = min(admit_by, info) - time.monotonic()
        if remaining <= 0 or not self.acquire(timeout=remaining):
            if info < admit_by:
                raise ValueError('context_or_deadline_exceeded')
            raise _GenerationBusy()
        try:
            return self._single(messages, seconds, admit_by, info)
        finally:
            self.gpu_lock.release()

    def _single(self, messages, seconds, admit_by, limit):
        now = time.monotonic()
        if now >= admit_by:
            raise _GenerationBusy()
        if now >= limit:
            raise ValueError('context_or_deadline_exceeded')
        return self.generate(messages, min(limit, now + seconds), profile=self.profile), {}

    def _run(self, group, seconds, limit=None):
        if limit is None:
            limit = self.deadline
        if len(group) == 1:
            messages, ticket, admit_by = group[0]
            ticket.set_result(self._single(messages, seconds, admit_by, limit))
            return
        if time.monotonic() < min(limit, *(admit_by for _, _, admit_by in group)):
            end = min(limit, time.monotonic() + seconds)
            try:
                results = self.generate_pair([messages for messages, _, _ in group], end)
            except _PairDoesNotFit as exc:
                if exc.started:
                    # A started forward consumes the original decode budget.
                    limit = end
                if len(group) > 2:
                    size = exc.fallback_rows or (8 if len(group) > 8 else 4 if len(group) > 4 else 2)
                    if size > 3 and len(group) % size == 1:
                        # Keep both portions batched (e.g. 6+2 instead of 7+1).
                        size -= 1
                    for start in range(0, len(group), size):
                        subset = group[start:start + size]
                        try:
                            self._run(subset, seconds, limit)
                        except Exception as error:
                            for _, ticket, _ in subset:
                                if not ticket.done():
                                    ticket.set_exception(error)
                    return
            else:
                valid = ('stop', 'length', 'batch_output_limit') if len(group) > 2 else ('stop', 'length')
                if len(results) != len(group) or any(type(text) is not str or finish not in valid
                                                     for text, finish in results):
                    raise ValueError('natural_pair_result_invalid')
                if (self.profile == 'piece' and len(results) >= 4 and isinstance(self.gpu_lock, _GenerationQueue)
                        and all(finish == 'stop' for _, finish in results)):
                    self.gpu_lock.note_completed_piece_quartet()
                batch_id = uuid.uuid4().hex
                print(json.dumps(dict(event='emlis_' + self.profile + '_pair_completed', batch_id=batch_id,
                    size=len(group), rows=list(range(len(group))), finish_reasons=[finish for _, finish in results])), flush=True)
                for index, ((_, ticket, _), result) in enumerate(zip(group, results)):
                    if result[1] == 'batch_output_limit':
                        if time.monotonic() < end:
                            # Only this row exhausted the smaller multi-row token
                            # budget. Reenter at its original single decode limit.
                            ticket.set_result((None, end))
                            continue
                        result = result[0], 'length'
                    ticket.set_result((result, {'X-Emlis-Batch-Size': str(len(group)),
                        'X-Emlis-Batch-Id': batch_id, 'X-Emlis-Batch-Row': str(index)}))
                return
        for _, pending, _ in group:
            pending.set_result((None, limit))


class _ServingHTTPServer(ThreadingHTTPServer):
    # Accept a burst of connections independently of GPU forward admission.
    request_queue_size = 128


def make_handler(generate, *, api_key, model_name, deadline, max_requests,
                 max_new_tokens=2048, request_seconds=23, max_request_bytes=65536,
                 natural_reply=None, natural_queue_seconds=210, piece_revision=None,
                 correction_target_context=False, event_plan_model=None, natural_pair_window_ms=0,
                 map_phase_wait_seconds=0, piece_pair_window_ms=0, compact_free_four=False, compact_free_max_rows=0,
                 plus_initial_pair=False, plus_initial_four=False, foreground_deadlines=False, ordinary_free_four=False,
                 piece_four=False, mixed_service_deadlines=False, prefer_ready_piece_four=False,
                 ordinary_free_eight=False, plus_initial_eight=False, piece_eight=False,
                 ordinary_free_system_cache=False):
    if (type(correction_target_context) is not bool
            or correction_target_context and not natural_reply):
        raise ValueError('correction_target_context_configuration_invalid')
    if piece_revision is not None and (type(piece_revision) is not str
            or not re.fullmatch(r'piece-lora:[0-9a-f]{64}', piece_revision)):
        raise ValueError('piece_adapter_revision_invalid')
    if event_plan_model is not None and (type(event_plan_model) is not str
            or not event_plan_model.strip() or event_plan_model == model_name
            or natural_reply and event_plan_model == natural_reply['model_name']):
        raise ValueError('event_plan_model_configuration_invalid')
    # The wire alias records the checkpoint, while the schema and phase
    # contract for v24 are shared across checkpoints.
    event_plan_contract = (OCCURRENCE_V24_MODEL if event_plan_model == OCCURRENCE_V24_9B_MODEL
                           else event_plan_model)
    if foreground_deadlines and not (map_phase_wait_seconds and plus_initial_pair):
        raise ValueError('foreground_deadlines_require_plus_pair_queue')
    if mixed_service_deadlines and not foreground_deadlines:
        raise ValueError('mixed_service_deadlines_require_foreground_deadlines')
    if prefer_ready_piece_four and not (piece_four and mixed_service_deadlines):
        raise ValueError('prefer_ready_piece_four_requires_piece_four_and_mixed_service_deadlines')
    lock = (_GenerationQueue(foreground_deadlines=foreground_deadlines, mixed_service_deadlines=mixed_service_deadlines,
                             prefer_ready_piece_four=prefer_ready_piece_four,
                             ordinary_system_cache=ordinary_free_system_cache)
            if map_phase_wait_seconds else threading.Lock())
    if (type(natural_pair_window_ms) is not int or not 0 <= natural_pair_window_ms <= 1000
            or natural_pair_window_ms and (max_requests or not natural_reply
                                           or natural_reply['model_name'] != QWEN_9B_NATURAL_ALIAS
                                           or not callable(getattr(generate, 'natural_pair', None)))):
        raise ValueError('natural_pair_configuration_invalid')
    pair_gate = (_NaturalPairGate(generate, lock, natural_pair_window_ms / 1000, natural_queue_seconds, deadline)
                 if natural_pair_window_ms else None)
    if type(plus_initial_pair) is not bool or (plus_initial_pair and not pair_gate):
        raise ValueError('plus_initial_pair_requires_natural_pairing')
    if type(plus_initial_four) is not bool or (plus_initial_four and not plus_initial_pair):
        raise ValueError('plus_initial_four_requires_plus_pair')
    if type(plus_initial_eight) is not bool or (plus_initial_eight and not plus_initial_four):
        raise ValueError('plus_initial_eight_requires_four')
    plus_rows = 8 if plus_initial_eight else 4 if plus_initial_four else 2
    plus_gate = (_NaturalPairGate(generate, lock, natural_pair_window_ms / 1000, natural_queue_seconds,
                                  deadline, max_rows=plus_rows, short=False, lane='plus') if plus_initial_pair else None)
    if type(ordinary_free_four) is not bool or (ordinary_free_four and not pair_gate):
        raise ValueError('ordinary_free_four_requires_natural_pairing')
    if type(ordinary_free_eight) is not bool or (ordinary_free_eight and not ordinary_free_four):
        raise ValueError('ordinary_free_eight_requires_four')
    ordinary_gate = (_NaturalPairGate(generate, lock, natural_pair_window_ms / 1000, natural_queue_seconds,
                                      deadline, max_rows=8 if ordinary_free_eight else 4,
                                      lane='ordinary_free') if ordinary_free_four else None)
    if type(compact_free_max_rows) is not int or compact_free_max_rows not in (0, *range(4, 21)):
        raise ValueError('compact_free_max_rows_invalid')
    compact_rows = compact_free_max_rows or (4 if compact_free_four else 0)
    if compact_rows and pair_gate is None:
        raise ValueError('compact_free_four_requires_natural_pairing')
    compact_gate = (_NaturalPairGate(generate, lock, natural_pair_window_ms / 1000, natural_queue_seconds,
                                     deadline, max_rows=compact_rows, lane='compact') if compact_rows else None)
    if (type(piece_pair_window_ms) is not int or not 0 <= piece_pair_window_ms <= 1000
            or piece_pair_window_ms and (max_requests or not natural_reply
                or natural_reply['model_name'] != QWEN_9B_NATURAL_ALIAS
                or not callable(getattr(generate, 'piece_pair', None)))):
        raise ValueError('piece_pair_configuration_invalid')
    piece_gate = (_NaturalPairGate(generate, lock, piece_pair_window_ms / 1000, natural_queue_seconds, deadline,
                                  profile='piece', lane='piece') if piece_pair_window_ms else None)
    if type(piece_four) is not bool or (piece_four and not piece_gate):
        raise ValueError('piece_four_requires_piece_pairing')
    if type(piece_eight) is not bool or (piece_eight and not piece_four):
        raise ValueError('piece_eight_requires_four')
    wide_piece_gate = (_NaturalPairGate(generate, lock, piece_pair_window_ms / 1000, natural_queue_seconds,
        deadline, profile='piece', lane='piece', max_rows=8 if piece_eight else 4) if piece_four else None)
    served = 0

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Never log request headers, source, or generated text.

        def reply(self, status, body, headers=None):
            encoded = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(encoded)))
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            try:
                self.wfile.write(encoded)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            if self.path != "/healthz":
                return self.reply(404, {"error": "not_found"})
            return self.reply(200 if time.monotonic() < deadline else 503,
                              {"status": "ok" if time.monotonic() < deadline else "stopping"})

        def do_POST(self):
            nonlocal served
            authorization = self.headers.get("Authorization", "")
            natural = bool(natural_reply and hmac.compare_digest(authorization, "Bearer " + natural_reply["api_key"]))
            if not natural and not hmac.compare_digest(authorization, "Bearer " + api_key):
                return self.reply(401, {"error": "unauthorized"})
            selected_model = natural_reply["model_name"] if natural else model_name
            selected_tokens = 2048 if natural else max_new_tokens
            selected_seconds = 23 if natural else request_seconds
            selected_bytes = 65536 if natural else max_request_bytes
            if self.path != "/v1/chat/completions":
                return self.reply(404, {"error": "not_found"})
            request_started = time.monotonic()
            request_deadline = deadline
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= selected_bytes or self.headers.get("Transfer-Encoding"):
                    raise ValueError
                self.connection.settimeout(5)
                request = json.loads(self.rfile.read(length))
                messages = request["messages"]
                piece = 'candidate_format' in request
                if natural and 'deadline_seconds' in request:
                    duration = request['deadline_seconds']
                    if type(duration) not in (int, float) or not 0 < duration <= 240:
                        raise ValueError
                    request_deadline = min(deadline, request_started + duration)
                event_plan = bool(not natural and event_plan_model is not None
                    and request.get('model') == event_plan_model)
                event_plan_base = event_plan and event_plan_model in {
                    EVENT_PLAN_V2_BASE_MODEL, NODE_LOCAL_V3_BASE_MODEL}
                if event_plan:
                    selected_model = event_plan_model
                staged = event_plan and event_plan_contract in {NODE_LOCAL_V4_MODEL, NODE_LOCAL_V4_BOUND_MODEL, NODE_LOCAL_V4_BOUND_V2_MODEL, OCCURRENCE_MODEL, OCCURRENCE_V2_MODEL, OCCURRENCE_V3_MODEL, OCCURRENCE_V4_MODEL, OCCURRENCE_V5_MODEL, OCCURRENCE_V6_MODEL, OCCURRENCE_V7_MODEL, OCCURRENCE_V8_MODEL, OCCURRENCE_V9_MODEL, OCCURRENCE_V10_MODEL, OCCURRENCE_V11_MODEL, OCCURRENCE_V12_MODEL, OCCURRENCE_V13_MODEL, OCCURRENCE_V14_MODEL, OCCURRENCE_V15_MODEL, OCCURRENCE_V16_MODEL, OCCURRENCE_V17_MODEL, OCCURRENCE_V18_MODEL, OCCURRENCE_V19_MODEL, OCCURRENCE_V20_MODEL, OCCURRENCE_V21_MODEL, OCCURRENCE_V22_MODEL, OCCURRENCE_V23_MODEL, OCCURRENCE_V24_MODEL}
                if staged:
                    material = json.loads(messages[1]['content'])
                    reading = material.get('primary_structure_reading')
                    if reading is not None and (event_plan_model != OCCURRENCE_V24_9B_MODEL or reading != 'karen.v3'):
                        raise ValueError
                    if material.get('author_phase') not in NODE_LOCAL_V4_PHASES:
                        raise ValueError
                    selected_tokens = request.get('max_tokens')
                    if type(selected_tokens) is not int or not 1 <= selected_tokens <= min(4096, max_new_tokens):
                        raise ValueError
                    seconds = request.get('generation_seconds')
                    if type(seconds) not in (int, float) or not 0 < seconds <= 210:
                        raise ValueError
                    selected_seconds = min(selected_seconds, seconds)
                ordinary_messages = (isinstance(messages, list) and len(messages) == 2
                    and [m["role"] for m in messages] == ["system", "user"]
                    and all(isinstance(m["content"], str) and m["content"] for m in messages))
                correction_messages = (correction_target_context and natural and not piece
                    and _correction_target_context_messages_valid(messages))
                if (request.get("model") != selected_model or request.get("stream") is not False
                        or type(request.get("max_tokens")) is not int
                        or request["max_tokens"] != selected_tokens or request.get("temperature") != 0
                        or request.get("chat_template_kwargs") != {"enable_thinking": False}
                        or not (ordinary_messages or correction_messages)):
                    raise ValueError
                if not natural:
                    try:
                        material = json.loads(messages[1]['content'])
                    except (ValueError, TypeError):
                        material = None
                    marker = material.get('model_schema') if type(material) is dict else None
                    expected_marker = (NODE_LOCAL_V4_SCHEMA if staged
                        else NODE_LOCAL_V3_SCHEMA if event_plan_model in {
                            NODE_LOCAL_V3_MODEL, NODE_LOCAL_V3_BASE_MODEL}
                        else EVENT_PLAN_V2_SCHEMA if event_plan_model in {
                            EVENT_PLAN_V2_MODEL, EVENT_PLAN_V2_BASE_MODEL} else EVENT_PLAN_SCHEMA)
                    if (event_plan and marker != expected_marker
                            or not event_plan and marker in {EVENT_PLAN_SCHEMA, EVENT_PLAN_V2_SCHEMA,
                                NODE_LOCAL_V3_SCHEMA, NODE_LOCAL_V4_SCHEMA}):
                        raise ValueError
                    if staged:
                        expected_profile = (OCCURRENCE_V24_PROFILE if event_plan_contract == OCCURRENCE_V24_MODEL
                            else OCCURRENCE_V23_PROFILE if event_plan_model == OCCURRENCE_V23_MODEL
                            else OCCURRENCE_V22_PROFILE if event_plan_model == OCCURRENCE_V22_MODEL
                            else OCCURRENCE_V21_PROFILE if event_plan_model == OCCURRENCE_V21_MODEL
                            else OCCURRENCE_V20_PROFILE if event_plan_model == OCCURRENCE_V20_MODEL
                            else OCCURRENCE_V19_PROFILE if event_plan_model == OCCURRENCE_V19_MODEL
                            else OCCURRENCE_V18_PROFILE if event_plan_model == OCCURRENCE_V18_MODEL
                            else OCCURRENCE_V17_PROFILE if event_plan_model == OCCURRENCE_V17_MODEL
                            else OCCURRENCE_V16_PROFILE if event_plan_model == OCCURRENCE_V16_MODEL
                            else OCCURRENCE_V15_PROFILE if event_plan_model == OCCURRENCE_V15_MODEL
                            else OCCURRENCE_V14_PROFILE if event_plan_model == OCCURRENCE_V14_MODEL
                            else OCCURRENCE_V13_PROFILE if event_plan_model == OCCURRENCE_V13_MODEL
                            else OCCURRENCE_V12_PROFILE if event_plan_model == OCCURRENCE_V12_MODEL
                            else OCCURRENCE_V11_PROFILE if event_plan_model == OCCURRENCE_V11_MODEL
                            else OCCURRENCE_V10_PROFILE if event_plan_model == OCCURRENCE_V10_MODEL
                            else OCCURRENCE_V9_PROFILE if event_plan_model == OCCURRENCE_V9_MODEL
                            else OCCURRENCE_V8_PROFILE if event_plan_model == OCCURRENCE_V8_MODEL
                            else OCCURRENCE_V7_PROFILE if event_plan_model == OCCURRENCE_V7_MODEL
                            else OCCURRENCE_V6_PROFILE if event_plan_model == OCCURRENCE_V6_MODEL
                            else OCCURRENCE_V5_PROFILE if event_plan_model == OCCURRENCE_V5_MODEL
                            else OCCURRENCE_V4_PROFILE if event_plan_model == OCCURRENCE_V4_MODEL
                            else OCCURRENCE_V3_PROFILE if event_plan_model == OCCURRENCE_V3_MODEL
                            else OCCURRENCE_V2_PROFILE if event_plan_model == OCCURRENCE_V2_MODEL
                            else OCCURRENCE_PROFILE if event_plan_model == OCCURRENCE_MODEL
                            else NODE_LOCAL_V4_BOUND_V2_PROFILE
                            if event_plan_model == NODE_LOCAL_V4_BOUND_V2_MODEL else NODE_LOCAL_V4_BOUND_PROFILE
                            if event_plan_model == NODE_LOCAL_V4_BOUND_MODEL else None)
                        if material.get('author_profile') != expected_profile:
                            raise ValueError
                        semantic_output_schema(messages)
                if piece:
                    if not natural or request['candidate_format'] != PIECE_CANDIDATE_FORMAT:
                        raise ValueError
                    piece_output_schema(messages)
            except Exception:
                return self.reply(400, {"error": "request_invalid"})
            gate = None
            if natural and 'deadline_seconds' not in request:
                if piece and piece_gate is not None:
                    material = json.loads(messages[1]['content'])
                    control = material['control']
                    if (control.get('realization_profile') == 'piece.cmee_realization.v3'
                            and control.get('source_stage') == 'normal_observation'
                            and control.get('format_type') == 'short_essay'
                            and len(messages[1]['content']) <= 7500):
                        gate = (wide_piece_gate if wide_piece_gate is not None
                                and _wide_piece_source_id(messages, material) is not None else piece_gate)
                elif (not piece and plus_gate is not None and ordinary_messages
                        and request.get('emlis_plus_initial_pair') is True and _plus_initial_pair_input(messages)):
                    gate = plus_gate
                elif (not piece and request.get('emlis_batch_eligible') is True and ordinary_messages
                        and _initial_observation_pair_input(messages)):
                    gate = pair_gate
                    signature = _free_writer_group(messages[0]['content'])
                    if compact_gate is not None and signature == _COMPACT_FREE_WRITER_SHA256:
                        gate = compact_gate
                    elif ordinary_gate is not None and signature == _ORDINARY_FREE_WRITER_SHA256:
                        gate = ordinary_gate
            if gate is not None:
                try:
                    (text, finish), headers = gate.submit(messages, selected_seconds)
                    if not isinstance(text, str) or finish not in {'stop', 'length'}:
                        raise ValueError('natural_result_invalid')
                    body = {"model": selected_model, "choices": [{
                        "index": 0, "finish_reason": finish, "message": {"role": "assistant", "content": text}}]}
                    if piece:
                        body['candidate_format'] = PIECE_CANDIDATE_FORMAT
                        if piece_revision is not None:
                            body['revision'] = piece_revision
                    return self.reply(200, body, headers)
                except _GenerationBusy:
                    return self.reply(429, {"error": "busy"})
                except Exception as exc:
                    generation_failure(exc)
                    return self.reply(503, {"error": "generation_unavailable"})
            map_phase = map_phase_wait_seconds and staged and event_plan_model == OCCURRENCE_V24_9B_MODEL
            if map_phase:
                # The shared phase budget includes queue time. Leave useful
                # time for generation and let a timed-out worker retry later.
                request_deadline = min(deadline, request_started + selected_seconds)
                wait = min(map_phase_wait_seconds, request_deadline - time.monotonic() - 8)
                admitted = lock.acquire(timeout=wait, map_phase=True) if wait > 0 else lock.acquire(blocking=False, map_phase=True)
            elif natural:
                wait = min(natural_queue_seconds, request_deadline - time.monotonic())
                priority = {}
                if map_phase_wait_seconds:
                    priority['short'] = piece or (ordinary_messages and _initial_observation_pair_input(messages))
                admitted = wait > 0 and lock.acquire(timeout=wait, **priority)
            else:
                admitted = lock.acquire(blocking=False)
            if not admitted:
                return self.reply(429, {"error": "busy"})
            try:
                if (max_requests and served >= max_requests) or time.monotonic() >= deadline:
                    return self.reply(429, {"error": "probe_limit"})
                started = time.monotonic()
                if started >= request_deadline:
                    return self.reply(429, {"error": "busy"})
                served += 1
                if not max_requests:
                    generation_stage('admitted')
                end = min(request_deadline, started + selected_seconds)
                generated = (generate(messages, end, profile='event_plan', output_tokens=selected_tokens)
                                if staged else generate(messages, end, profile="piece" if piece else "natural")
                                if natural else generate(messages, end,
                                    profile='event_plan_base' if event_plan_base else 'event_plan')
                                if event_plan else generate(messages, end))
                if staged:
                    text, finish, usage = generated
                    if (type(usage) is not dict or type(usage.get('completion_tokens')) is not int
                            or not 1 <= usage['completion_tokens'] <= selected_tokens):
                        raise ValueError('semantic_phase_usage_invalid')
                else:
                    text, finish = generated
                if finish not in {"stop", "length"} or not isinstance(text, str):
                    raise ValueError
                status, body = 200, {"model": selected_model, "choices": [{
                    "index": 0, "finish_reason": finish,
                    "message": {"role": "assistant", "content": text}}]}
                if piece:
                    body['candidate_format'] = PIECE_CANDIDATE_FORMAT
                    if piece_revision is not None:
                        body['revision'] = piece_revision
                if staged:
                    body['usage'] = usage
            except Exception as exc:
                if staged or not max_requests:
                    generation_failure(exc)
                status, body = 503, {"error": "generation_unavailable"}
            finally:
                lock.release()
            return self.reply(status, body)
    return Handler


def adapter_identity(adapter, weights_sha256=None, config_sha256=None):
    """Verify an explicitly selected saved candidate; never select a new one."""
    if weights_sha256 is None and config_sha256 is None:
        weights_sha256, config_sha256 = FIT38_WEIGHTS, FIT38_CONFIG
    elif (not adapter or not isinstance(weights_sha256, str) or not isinstance(config_sha256, str)
          or not re.fullmatch(r'[0-9a-f]{64}', weights_sha256)
          or not re.fullmatch(r'[0-9a-f]{64}', config_sha256)):
        raise ValueError('adapter_identity_configuration_invalid')
    if not adapter:
        return None
    path = Path(adapter)
    for name, digest in (("adapter_model.safetensors", weights_sha256), ("adapter_config.json", config_sha256)):
        if hashlib.sha256((path / name).read_bytes()).hexdigest() != digest:
            raise ValueError('saved_adapter_identity_changed')
    return weights_sha256, config_sha256


@contextmanager
def base_inference_context(model):
    try:
        with model.disable_adapter():
            yield
    finally:
        # PEFT re-enabling its adapter can also re-enable LoRA gradients.
        # Restore the serving invariant on both successful and failed forwards.
        model.eval()
        model.requires_grad_(False)


@contextmanager
def piece_inference_context(model, process_stop, *, adapter_name=PIECE_ADAPTER_NAME):
    """Use only the separately loaded Piece adapter, then restore Analysis."""
    previous = model.active_adapter
    if previous != 'default':
        raise ValueError('piece_adapter_state_invalid')
    try:
        model.set_adapter(adapter_name, inference_mode=True)
        model.eval()
        model.requires_grad_(False)
        yield
    finally:
        try:
            model.set_adapter(previous, inference_mode=True)
            model.eval()
            model.requires_grad_(False)
        except BaseException:
            # A failed restoration must not serve Analysis with Piece weights.
            process_stop.set()
            raise


def load_piece_adapter(model, path, *, weights_sha256, config_sha256,
                       analysis_config, analysis_weights, adapter_name=PIECE_ADAPTER_NAME):
    """Load an opt-in independent LoRA; never replace or combine adapters."""
    from peft import PeftConfig, get_peft_model_state_dict
    from safetensors.torch import load_file
    import torch
    identity = adapter_identity(path, weights_sha256, config_sha256)
    config = PeftConfig.from_pretrained(path, local_files_only=True)
    expected_config, selected_config = analysis_config.to_dict(), config.to_dict()
    # The fresh Piece training uses the current adapter's structural config,
    # not its learned tensors. Only train/inference mode may differ on disk.
    for value in (expected_config, selected_config):
        value.pop('inference_mode', None)
    if selected_config != expected_config:
        raise ValueError('piece_adapter_scope_changed')
    expected = load_file(Path(path) / 'adapter_model.safetensors')
    if (set(expected) != set(analysis_weights) or len(expected) != 112
            or sum(t.numel() for t in expected.values()) != 3833856
            or any(expected[key].shape != analysis_weights[key].shape for key in expected)):
        raise ValueError('piece_adapter_saved_weights_scope_changed')
    model.load_adapter(path, adapter_name=adapter_name,
                       is_trainable=False, local_files_only=True)
    actual = get_peft_model_state_dict(model, adapter_name=adapter_name)
    original = get_peft_model_state_dict(model)
    if (set(actual) != set(expected) or len(actual) != 112
            or sum(t.numel() for t in actual.values()) != 3833856
            or any(not torch.equal(actual[k].detach().cpu(), expected[k]) for k in expected)
            or set(original) != set(analysis_weights)
            or any(not torch.equal(original[k].detach().cpu(), analysis_weights[k])
                   for k in analysis_weights)):
        raise ValueError('piece_adapter_loaded_weights_changed')
    model.set_adapter('default', inference_mode=True)
    adapter_identity(path, *identity)


# Only measured public writers are eligible. A short pre-question can
# accompany long rows, but is too small to offset a standalone cache copy.
_PLUS_PUBLIC_LONG = (
    _PLUS_ONE_PAST_WRITER, _PLUS_ONE_PAST_ADDRESSED_WRITER,
    '9cd553312d343042237acbfc4bad85face2ee3edffc22f1eccc8833514a5aa00',
    '4677b0cf524070012ea7d57932ced0ca943861d892f7cae67158e44acb5eedf4',
)
_PLUS_PUBLIC_SHORT = 'd78be62d5af84c6afde1df64671d63df568db6a01c8400c2cda6a6727dba382a'


def _plus_prefill_worthwhile(messages, rows, width):
    """Avoid serial suffix work for a heterogeneous group of long prompts."""
    if width < 1200 or not 3 <= len(messages) <= 8:
        return False
    signatures = [hashlib.sha256(m[0]['content'].encode()).hexdigest() for m in messages]
    if any(key not in (*_PLUS_PUBLIC_LONG, _PLUS_PUBLIC_SHORT) for key in signatures):
        return False
    if len(set(signatures)) == 1:
        return signatures[0] in _PLUS_PUBLIC_LONG
    # Mixed public templates need enough equal-width pairs to amortize
    # copying their states. Never compare or retain private token contents.
    groups = {}
    for key, row in zip(signatures, rows, strict=True):
        shape = (key, row['input_ids'].shape[1])
        groups[shape] = groups.get(shape, 0) + 1
    return all(count % 2 == 0 for count in groups.values())


class _OrdinaryFreeSystemCache:
    """Reuse one known public instruction, never a user's prompt or generation."""

    def __init__(self, model, torch, encode):
        from transformers.cache_utils import DynamicCache
        self.model = model
        self.torch = torch
        self.encode = encode
        self.cache_type = DynamicCache
        self.config = model.config.get_text_config(decoder=True)
        self.public_ids = None
        self.frozen = None
        self.enabled = set(self.config.layer_types) == {'linear_attention', 'full_attention'}

    def _states(self, cache):
        for kind, layer in zip(self.config.layer_types, cache.layers, strict=True):
            if kind == 'full_attention':
                yield layer.keys, layer.values
            else:
                yield layer.conv_states[0], layer.recurrent_states[0]

    def _init_layer(self, cache, index, first, second):
        if self.config.layer_types[index] == 'full_attention':
            cache.update(first, second, index)
        else:
            cache.update_conv_state(first, index, conv_kernel_size=first.shape[-1])
            cache.update_recurrent_state(second, index)

    def _freeze(self, system):
        # The only source of persistent tokens is this pair of synthetic
        # conversations. A changed chat template or BPE boundary fails closed.
        tokens = []
        for sentinel in ('A', '竹'):
            row = self.encode([{'role': 'system', 'content': system}, {'role': 'user', 'content': sentinel}])
            tokens.append(row['input_ids'][0].tolist())
        size = next((i for i, (a, b) in enumerate(zip(*tokens)) if a != b), min(map(len, tokens)))
        if size < 64:
            self.enabled = False
            return
        public = tokens[0][:size]
        ids = self.torch.tensor([public], device=self.model.device)
        positions = self.torch.arange(size, device=ids.device)[None, :]
        prefill = self.model(input_ids=ids, attention_mask=self.torch.ones_like(ids), position_ids=positions,
                             use_cache=True, logits_to_keep=1, return_dict=True)
        states = list(self._states(prefill.past_key_values))
        if sum(t.numel() * t.element_size() for pair in states for t in pair) > 96 * 1024 ** 2:
            self.enabled = False
            return
        self.frozen = tuple(tuple(t.to('cpu', copy=True) for t in pair) for pair in states)
        self.public_ids = public

    def prepare(self, messages, rows, mask, end, *, public_caches=None):
        if not self.enabled:
            return None
        systems = [conversation[0]['content'] for conversation in messages]
        ordinary = all(_free_writer_group(s) == _ORDINARY_FREE_WRITER_SHA256 for s in systems)
        if not ordinary and not all(_plus_initial_pair_input(m) for m in messages):
            return None
        if public_caches is None:
            public_caches = {hashlib.sha256(systems[0].encode()).hexdigest(): self}
        owners = [public_caches.get(hashlib.sha256(system.encode()).hexdigest()) for system in systems]
        for cache, system, row in zip(owners, systems, rows, strict=True):
            if cache is None or not cache.enabled:
                return None
            if time.monotonic() >= end:
                raise ValueError('context_or_deadline_exceeded')
            if cache.frozen is None:
                cache._freeze(system)
                if cache.frozen is None:
                    return None
            size = len(cache.public_ids)
            if row['input_ids'].shape[1] <= size + 1 or row['input_ids'][0, :size].tolist() != cache.public_ids:
                return None
        # Equal-length private suffixes can prefill together without any
        # padding through the recurrent layers. Keep the original row order
        # at decode. Limit scratch memory to two rows per forward.
        groups = {}
        for index, (cache, row) in enumerate(zip(owners, rows, strict=True)):
            # The existing Free prefill uses one forward per owner. Keep
            # that numerical path even if two conversations have equal width.
            group_key = index if ordinary else row['input_ids'].shape[1]
            groups.setdefault((cache, group_key), []).append(index)
        pairs = [(cache, indexes[i:i + 2]) for (cache, _), indexes in groups.items()
                 for i in range(0, len(indexes), 2)]
        templates = {cache: tuple((a.to(self.model.device), b.to(self.model.device))
                                   for a, b in cache.frozen) for cache in set(owners)}
        width = mask.shape[1] - 1
        combined = self.cache_type(config=self.config)
        for group, (cache, indexes) in enumerate(pairs):
            if time.monotonic() >= end:
                raise ValueError('context_or_deadline_exceeded')
            source = self.cache_type(config=self.config)
            size = len(cache.public_ids)
            n = len(indexes)
            for layer, (first, second) in enumerate(templates[cache]):
                # Conv states mutate in place, so no shared views.
                self._init_layer(source, layer, first.expand(n, *first.shape[1:]).clone(),
                                 second.expand(n, *second.shape[1:]).clone())
            ids = self.torch.cat([rows[i]['input_ids'] for i in indexes]).to(self.model.device)
            length = ids.shape[1] - 1
            positions = self.torch.arange(size, length, device=ids.device)[None, :].expand(n, -1)
            local = self.model(input_ids=ids[:, size:-1], attention_mask=self.torch.ones_like(ids[:, :-1]),
                               position_ids=positions, past_key_values=source,
                               use_cache=True, logits_to_keep=1, return_dict=True)
            for layer, (first, second) in enumerate(self._states(local.past_key_values)):
                attention = self.config.layer_types[layer] == 'full_attention'
                if group == 0:
                    buffers = []
                    for part in (first, second):
                        shape = list(part.shape)
                        shape[0] = len(rows)
                        if attention:
                            shape[-2] = width
                        buffers.append(part.new_zeros(shape))
                    self._init_layer(combined, layer, *buffers)
                target = combined.layers[layer]
                for slot, index in enumerate(indexes):
                    if attention:
                        target.keys[index, :, -length:, :].copy_(first[slot])
                        target.values[index, :, -length:, :].copy_(second[slot])
                    else:
                        target.conv_states[0][index].copy_(first[slot])
                        target.recurrent_states[0][index].copy_(second[slot])
            del local, source
        positions = (mask.long().cumsum(-1) - 1).masked_fill(mask == 0, 0)
        return dict(past_key_values=combined, position_ids=positions[None, ...].expand(4, -1, -1))


def load_generator(adapter, process_stop, *, weights_sha256=None, config_sha256=None,
                   max_new_tokens=2048, context_tokens=8192, semantic_json=False,
                   piece_adapter=None, piece_weights_sha256=None, piece_config_sha256=None,
                   event_plan_adapter=None, event_plan_weights_sha256=None, event_plan_config_sha256=None,
                   qwen_9b=False, ordinary_free_system_cache=False, reclaim_wide_headroom=False):
    if (type(max_new_tokens) is not int or type(context_tokens) is not int
            or not 1 <= max_new_tokens < context_tokens <= 32768):
        raise ValueError("model_token_budget_invalid")
    if os.environ.get("HF_HUB_OFFLINE") != "1" or os.environ.get("TRANSFORMERS_OFFLINE") != "1":
        raise ValueError("offline_cache_required")
    if {name: version(name) for name in PINS} != PINS:
        raise ValueError("model_dependency_changed")
    if qwen_9b and any(value is not None for value in (adapter, weights_sha256, config_sha256,
            piece_adapter, piece_weights_sha256, piece_config_sha256, event_plan_adapter,
            event_plan_weights_sha256, event_plan_config_sha256)):
        raise ValueError("qwen_9b_adapter_unavailable")
    selected_identity = adapter_identity(adapter, weights_sha256, config_sha256)
    if (piece_adapter is not None or piece_weights_sha256 is not None
            or piece_config_sha256 is not None):
        if (not adapter or not piece_adapter or not semantic_json
                or piece_weights_sha256 is None or piece_config_sha256 is None):
            raise ValueError('piece_adapter_configuration_invalid')
        if (Path(piece_adapter).resolve() == Path(adapter).resolve()
                or piece_weights_sha256 == selected_identity[0]):
            raise ValueError('piece_adapter_must_be_separate')
        adapter_identity(piece_adapter, piece_weights_sha256, piece_config_sha256)
    if any(value is not None for value in (event_plan_adapter, event_plan_weights_sha256, event_plan_config_sha256)):
        if (not adapter or not event_plan_adapter or not semantic_json
                or event_plan_weights_sha256 is None or event_plan_config_sha256 is None):
            raise ValueError('event_plan_adapter_configuration_invalid')
        if (Path(event_plan_adapter).resolve() == Path(adapter).resolve()
                or event_plan_weights_sha256 == selected_identity[0]):
            raise ValueError('event_plan_adapter_must_be_separate')
        adapter_identity(event_plan_adapter, event_plan_weights_sha256, event_plan_config_sha256)
    import torch
    from transformers import AutoTokenizer, Qwen3_5ForConditionalGeneration, StoppingCriteria, StoppingCriteriaList
    if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
        raise ValueError("single_cuda_device_required")
    model_repo, model_revision = (QWEN_9B_MODEL, QWEN_9B_REVISION) if qwen_9b else (MODEL, REVISION)
    tokenizer = AutoTokenizer.from_pretrained(model_repo, revision=model_revision,
        local_files_only=True, trust_remote_code=False)
    model = Qwen3_5ForConditionalGeneration.from_pretrained(model_repo, revision=model_revision,
        dtype=torch.bfloat16, device_map={"": 0}, attn_implementation="sdpa",
        local_files_only=True, trust_remote_code=False)
    if adapter:
        path = Path(adapter)
        from peft import PeftConfig, PeftModel, get_peft_model_state_dict
        from peft.tuners.tuners_utils import check_target_module_exists
        from safetensors.torch import load_file
        config = PeftConfig.from_pretrained(path, local_files_only=True)
        if sum(bool(check_target_module_exists(config, name)) for name, _ in model.named_modules()) != 56:
            raise ValueError("fit38_target_scope_changed")
        expected = load_file(path / "adapter_model.safetensors")
        model = PeftModel.from_pretrained(model, path, is_trainable=False, local_files_only=True)
        actual = get_peft_model_state_dict(model)
        if (set(actual) != set(expected) or len(actual) != 112
                or sum(t.numel() for t in actual.values()) != 3833856
                or any(not torch.equal(actual[k].detach().cpu(), expected[k]) for k in expected)):
            raise ValueError("fit38_loaded_weights_changed")
        if piece_adapter is not None:
            load_piece_adapter(model, piece_adapter,
                weights_sha256=piece_weights_sha256, config_sha256=piece_config_sha256,
                analysis_config=config, analysis_weights=expected)
        if event_plan_adapter is not None:
            load_piece_adapter(model, event_plan_adapter,
                weights_sha256=event_plan_weights_sha256, config_sha256=event_plan_config_sha256,
                analysis_config=config, analysis_weights=expected, adapter_name=EVENT_PLAN_ADAPTER_NAME)
    model.eval()
    model.requires_grad_(False)
    if model.training or any(p.requires_grad for p in model.parameters()):
        raise ValueError("nontraining_model_required")
    if selected_identity:
        adapter_identity(adapter, *selected_identity)
    tokenizer_data = None
    blocked_free_text = set()
    invalid_json_tokens = set()
    unsupported_unicode_tokens = set()
    if semantic_json:
        private_log_filter = SourcePrivateConstraintLog()
        logging.getLogger().addFilter(private_log_filter)
        for handler in logging.getLogger().handlers:
            handler.addFilter(private_log_filter)
        from lmformatenforcer.integrations.transformers import build_token_enforcer_tokenizer_data
        distribution = __import__('importlib.metadata', fromlist=['distribution']).distribution('lm-format-enforcer')
        origin = json.loads(distribution.read_text('direct_url.json') or '{}')
        if origin.get('vcs_info', {}).get('commit_id') != SEMANTIC_FORMAT_SOURCE:
            raise ValueError('semantic_format_source_changed')
        tokenizer_data = build_token_enforcer_tokenizer_data(tokenizer,
            vocab_size=min(len(tokenizer), model.get_output_embeddings().weight.shape[0]))
        blocked_free_text = {token for token, decoded, _ in tokenizer_data.regular_tokens
            if not decoded.strip() or any(ord(char) < 32 for char in decoded)}
        invalid_json_tokens = {token for token, decoded, _ in tokenizer_data.regular_tokens
            if not decoded or any(ord(char) < 32 for char in decoded)}
        # LMFE's prose shortcut can admit partial UTF-8 or interior characters
        # outside its parser alphabet. Its incremental decoder cannot roll back
        # a replacement character when later bytes complete it. Keep these
        # token spellings out of Analysis/IF; JSON Unicode escapes retain the
        # same decoded text, including exact source quotes.
        tokenizer_alphabet = frozenset(tokenizer_data.tokenizer_alphabet)
        unsupported_unicode_tokens = {token for token, decoded, _ in tokenizer_data.regular_tokens
            if '\ufffd' in decoded or any(char not in tokenizer_alphabet for char in decoded)}

    class Deadline(StoppingCriteria):
        def __init__(self, end):
            self.end, self.expired = end, False

        def __call__(self, input_ids, scores, **kwargs):
            self.expired = process_stop.is_set() or time.monotonic() >= self.end
            return self.expired

    def encode(selected):
        return tokenizer.apply_chat_template(selected, enable_thinking=False,
            add_generation_prompt=True, tokenize=True, return_dict=True,
            return_tensors="pt", truncation=False)

    # At most seven CPU snapshots, one per exact public template.
    public_caches = {key: _OrdinaryFreeSystemCache(model, torch, encode)
                     for key in (_ORDINARY_FREE_WRITER_SHA256, _ORDINARY_ADDRESSED_SHA256,
                                 *_PLUS_PUBLIC_LONG, _PLUS_PUBLIC_SHORT)
                     if ordinary_free_system_cache and qwen_9b}

    def prepare_piece(messages, encoding, width, budget, end, *, initial=None):
        from lmformatenforcer.integrations.transformers import build_transformers_prefix_allowed_tokens_fn
        stop_ids = tokenizer_data.eos_token_id
        eos = set(stop_ids if isinstance(stop_ids, list) else [stop_ids])

        def make_prefix(prefixes=None):
            if prefixes is None:
                prefixes = [build_transformers_prefix_allowed_tokens_fn(tokenizer_data,
                    piece_json_parser(row, tokenizer_data.tokenizer_alphabet)) for row in messages]
            return _piece_pair_prefix(prefixes, width, eos, invalid_json_tokens,
                make_indices=partial(torch.tensor, dtype=torch.long, device=model.device), token_lists=True)

        prefix = make_prefix(initial)
        opening = (_piece_opening_tokens(messages, tokenizer, width, budget, eos, invalid_json_tokens)
                   if set(encoding) == {'input_ids', 'attention_mask'} else ())
        prepared = _prefill_piece_opening(encoding, opening, budget, prefix, make_prefix, torch)
        if process_stop.is_set() or time.monotonic() >= end:
            raise ValueError('context_or_deadline_exceeded')
        if prepared[1] < budget:
            print(json.dumps(dict(event='piece_json_opening_prefill', rows=len(messages),
                                  tokens=budget - prepared[1])), flush=True)
        return prepared

    def generate_pair(messages, end, *, piece=False):
        # This path is installed only on the pinned, adapter-free 9B model.
        # Encode each conversation separately before adding left padding.
        rows = [encode(conversation) for conversation in messages]
        if len(rows) not in (range(2, 9) if piece else range(2, 21)) or any(
                set(row) != {'input_ids', 'attention_mask'} for row in rows):
            raise _PairDoesNotFit()
        width = max(row['input_ids'].shape[1] for row in rows)
        max_width = 2560 if piece else 2048
        if width > max_width or tokenizer.pad_token_id is None:
            # Longer legal prompts retain the complete ordinary context.
            raise _PairDoesNotFit()
        if process_stop.is_set() or time.monotonic() >= end:
            raise ValueError('context_or_deadline_exceeded')
        output_tokens = 2048
        options = {}
        if len(rows) > 2:
            if piece:
                check = _wide_piece_check(messages, width, context_tokens)
            elif all(_plus_initial_pair_input(conversation) for conversation in messages):
                check = partial(_wide_plus_options, len(rows), width, context_tokens=context_tokens)
            else:
                writers = {_free_writer_group(conversation[0]['content']) for conversation in messages}
                if len(writers) != 1:
                    raise _PairDoesNotFit(fallback_rows=2)
                check = partial(_wide_free_options, len(rows), width, writers.pop())
            output_tokens, options = _wide_batch_options(torch.cuda, model.device, check, rows=len(rows),
                                                        reclaim=reclaim_wide_headroom)
            if time.monotonic() >= end:
                raise ValueError('context_or_deadline_exceeded')
        stopping = Deadline(end)
        eos_ids = tokenizer_data.eos_token_id if piece else model.generation_config.eos_token_id
        eos = set(eos_ids if isinstance(eos_ids, list) else [eos_ids])
        remaining = output_tokens
        try:
            with torch.inference_mode():
                batch = {}
                for name, pad in (('input_ids', tokenizer.pad_token_id), ('attention_mask', 0)):
                    batch[name] = torch.cat([torch.nn.functional.pad(
                        row[name], (width - row[name].shape[1], 0), value=pad) for row in rows]).to(model.device)
                if piece:
                    batch, remaining, prefix = prepare_piece(messages, batch, width, output_tokens, end)
                    options.update(prefix_allowed_tokens_fn=prefix, eos_token_id=eos_ids)
                public_cache = public_caches.get(hashlib.sha256(messages[0][0]['content'].encode()).hexdigest())
                ordinary = _free_writer_group(messages[0][0]['content']) == _ORDINARY_FREE_WRITER_SHA256
                if (not piece and public_cache is not None and 3 <= len(rows) <= 8
                        and (ordinary or _plus_prefill_worthwhile(messages, rows, width))):
                    cached = public_cache.prepare(messages, rows, batch['attention_mask'], end,
                                                  public_caches=public_caches)
                    if cached is not None:
                        # Only the final real token is pending. The native
                        # full-input prefill chunker is for an empty cache.
                        options = cached
                        print(json.dumps(dict(event=('ordinary_free_public_system_prefill' if ordinary
                                                      else 'plus_public_system_prefill'),
                                              rows=len(rows), templates=len({m[0]['content'] for m in messages}),
                                              public_tokens=len(public_cache.public_ids))), flush=True)
                result = model.generate(**batch, do_sample=False, num_beams=1, use_cache=True,
                    max_new_tokens=remaining, stopping_criteria=StoppingCriteriaList([stopping]), **options)
                tokens = result[:, width:].tolist()
        except torch.cuda.OutOfMemoryError:
            # Exit the exception before clearing cached allocations, so the
            # generate traceback cannot hold its intermediate tensors alive.
            pass
        else:
            results = _natural_pair_results(tokens, eos, stopping.expired, tokenizer, expected_count=len(rows))
            if output_tokens < 2048 and not stopping.expired:
                return [(text, 'batch_output_limit' if finish == 'length' else finish)
                        for text, finish in results]
            return results
        batch.clear()
        options.clear()
        cached = result = prefix = None
        torch.cuda.empty_cache()
        raise _PairDoesNotFit(started=True)

    def generate(messages, end, *, profile=None, output_tokens=None):
        if (piece_adapter is not None or event_plan_adapter is not None) and process_stop.is_set():
            raise ValueError('generation_stopping')
        if profile not in (None, "natural", "piece", "event_plan", "event_plan_base"):
            raise ValueError("generation_profile_invalid")
        if profile == "piece" and (not semantic_json or tokenizer_data is None):
            raise ValueError("piece_constraint_unavailable")
        if profile in ('event_plan', 'event_plan_base') and (not semantic_json or tokenizer_data is None
                or not (qwen_9b or event_plan_adapter is not None)):
            raise ValueError('event_plan_adapter_unavailable')
        use_semantic_json = semantic_json and profile != "natural"
        base_profile = profile in ("natural", "piece")
        output_budget = 2048 if base_profile else max_new_tokens
        if output_tokens is not None:
            material = json.loads(messages[1]['content'])
            if (profile != 'event_plan' or material.get('model_schema') != NODE_LOCAL_V4_SCHEMA
                    or type(output_tokens) is not int
                    or material.get('author_phase') not in NODE_LOCAL_V4_PHASES
                    or not 1 <= output_tokens <= min(4096, max_new_tokens)):
                raise ValueError('semantic_phase_budget_invalid')
            output_budget = output_tokens
        context_budget = 8192 if base_profile else context_tokens
        # Preserve the base identity previously connected for natural replies.
        # The analysis adapter stays loaded; its state is restored on context exit.
        adapter_context = (piece_inference_context(model, process_stop, adapter_name=EVENT_PLAN_ADAPTER_NAME)
            if profile == 'event_plan' and event_plan_adapter is not None else piece_inference_context(model, process_stop)
            if profile == 'piece' and piece_adapter is not None else
            base_inference_context(model) if (base_profile or profile == 'event_plan_base') and adapter else nullcontext())
        if use_semantic_json:
            generation_stage('tokenize')
        encoded = encode(messages)
        count = encoded["input_ids"].shape[-1]
        if (count + output_budget > context_budget and qwen_9b and output_tokens is not None
                and material.get('author_profile') == OCCURRENCE_V24_PROFILE
                and material.get('history_stage', {}).get('kind') == 'MERGE'
                and _semantic_merge_tuple_output(messages)):
            current_wire = material['merge_wire_version'] == _semantic_merge_wire_module().JUDGMENT_VERSION
            if current_wire:
                model_messages = _compact_merge_model_messages(messages, material)
                if model_messages is not messages:
                    encoded = encode(model_messages)
                    count = encoded["input_ids"].shape[-1]
            if current_wire or material['author_phase'] == 'PLAN':
                # The wire and parser still bind the complete history. Each
                # stage may reserve only what remains after the intact sources.
                output_budget = min(output_budget, context_budget - count)
        if output_budget <= 0 or count + output_budget > context_budget or time.monotonic() >= end:
            raise ValueError("context_or_deadline_exceeded")
        encoded = {k: v.to(model.device) for k, v in encoded.items()}
        stopping = Deadline(end)
        format_options = {}
        if use_semantic_json:
            generation_stage('constraint')
            from lmformatenforcer.integrations.transformers import build_transformers_prefix_allowed_tokens_fn
            allowed_prefix = build_transformers_prefix_allowed_tokens_fn(
                tokenizer_data, (piece_json_parser if profile == "piece" else semantic_json_parser)(
                    messages, tokenizer_data.tokenizer_alphabet))
            if profile != 'piece':
                # The pinned integration replaces parser.config. Restore the
                # Analysis/IF order before the first token is explored.
                allowed_prefix.token_enforcer.root_parser.config.force_json_field_order = True
            profile_invalid_json_tokens = (invalid_json_tokens if profile == 'piece' else
                invalid_json_tokens | unsupported_unicode_tokens)
            material = json.loads(messages[1]['content']) if profile == 'event_plan' else None
            prefix_offset = _semantic_merge_prefix_offset(profile, material, messages, count)
            recover_optional_edge = (prefix_offset
                and material.get('author_phase') == 'RELATIONS'
                and material.get('merge_wire_version') == _semantic_merge_wire_module().JUDGMENT_VERSION)
            if recover_optional_edge:
                eos_ids = tokenizer_data.eos_token_id
                closure_only = blocked_free_text | (set(eos_ids) if isinstance(eos_ids, list) else {eos_ids})
            previous_allowed = None
            def private_prefix(batch, sent):
                nonlocal previous_allowed
                if prefix_offset and batch != 0:
                    raise ValueError('semantic_merge_single_greedy_sequence_required')
                progress = len(sent) - count
                measured = progress % 128 == 0
                if measured:
                    generation_stage('prefix_enter_' + str(progress))
                if progress and int(sent[-1]) in profile_invalid_json_tokens:
                    raise ValueError('semantic_nontext_token_generated')
                if progress and previous_allowed is not None and int(sent[-1]) not in previous_allowed:
                    generation_stage('prefix_constraint_violation')
                    raise ValueError('semantic_prefix_constraint_violation')
                history = _semantic_prefix_input(sent, prefix_offset)
                try:
                    allowed = semantic_free_text_tokens(allowed_prefix, batch, history,
                        set() if profile == "piece" else blocked_free_text, profile_invalid_json_tokens)
                except _SemanticTokenContinuationUnavailable:
                    if not recover_optional_edge:
                        raise
                    allowed = []
                if recover_optional_edge and all(token in closure_only for token in allowed):
                    # LMFE can return only whitespace or its emergency EOS
                    # after the terminal source check rejects a draft edge.
                    state = allowed_prefix.token_enforcer.prefix_states[tuple(history.tolist())]
                    rejected = getattr(state.parser, 'rejected_optional_edge', None)
                    if rejected is not None and rejected():
                        raise _RejectedOptionalMergeEdge(history.tolist())
                if not allowed:
                    raise _SemanticTokenContinuationUnavailable('semantic_free_text_tokens_unavailable')
                previous_allowed = allowed
                if measured:
                    parser = allowed_prefix.token_enforcer.prefix_states[tuple(history.tolist())].parser
                    key = parser.shortcut_key()
                    mode = 'free' if isinstance(key, tuple) and key[0] == 'json_freetext' else 'other'
                    generation_stage('prefix_exit_' + str(progress) + '_' + type(parser).__name__
                        + '_' + mode + '_allowed_' + str(len(allowed)))
                return allowed
            if profile == 'event_plan':
                if material.get('author_profile') in {OCCURRENCE_V2_PROFILE, OCCURRENCE_V3_PROFILE, OCCURRENCE_V4_PROFILE, OCCURRENCE_V5_PROFILE, OCCURRENCE_V6_PROFILE, OCCURRENCE_V7_PROFILE, OCCURRENCE_V8_PROFILE, *SOURCE_CUED_PROFILES} and material.get('author_phase')=='NODES':
                    visible_filter = (_occurrence_greedy_relation_filter(allowed_prefix, prompt_tokens=prefix_offset)
                        if material.get('author_profile') in VISIBLE_SOURCE_PROFILES else None)
                    compact_prefix = allowed_prefix if _semantic_merge_tuple_output(messages) else None
                    # Compact MERGE validation only restores v24 requests and
                    # verifies their original logical message digest.
                    logical = _semantic_constraint_messages(messages)
                    format_options['logits_processor']=[_occurrence_greedy_node_filter(tokenizer,count,
                        _semantic_wire_fact_sources(messages, logical_messages=logical), visible_filter, compact_prefix,
                        dated_records=_semantic_wire_dated_records(material),
                        authored_roots=_semantic_wire_authored_roots(logical) if compact_prefix else None)]
                elif material.get('author_profile') in {OCCURRENCE_V6_PROFILE, OCCURRENCE_V7_PROFILE, OCCURRENCE_V8_PROFILE, *SOURCE_CUED_PROFILES} and material.get('author_phase') == 'RELATIONS':
                    format_options['logits_processor']=[_occurrence_greedy_relation_filter(allowed_prefix, prompt_tokens=prefix_offset)]
            if profile == 'piece' and qwen_9b:
                # The lone Piece has the same source-bound token contract
                # as one row of a batch. Keep its index cache local too.
                encoded, output_budget, piece_prefix = prepare_piece(
                    [messages], encoded, count, output_budget, end, initial=[allowed_prefix])

                def single_piece_prefix(batch, sent):
                    try:
                        return piece_prefix(batch, sent)
                    except _PairDoesNotFit:
                        raise ValueError('semantic_prefix_constraint_violation') from None
                format_options['prefix_allowed_tokens_fn'] = single_piece_prefix
            else:
                format_options['prefix_allowed_tokens_fn'] = private_prefix
            format_options['eos_token_id'] = tokenizer_data.eos_token_id
            generation_stage('decode')
        def decode_to(encoding, remaining):
            return model.generate(**encoding, max_new_tokens=remaining, do_sample=False,
                num_beams=1, use_cache=True, stopping_criteria=StoppingCriteriaList([stopping]), **format_options)

        with adapter_context, torch.inference_mode():
            kept = None
            try:
                result = decode_to(encoded, output_budget)
            except _RejectedOptionalMergeEdge as rejected:
                if time.monotonic() >= end or process_stop.is_set() or set(encoded) != {'input_ids', 'attention_mask'}:
                    raise
                options = dict(skip_special_tokens=True, clean_up_tokenization_spaces=False)
                prefix = _close_optional_edges_before_rejected_edge(tokenizer.decode(rejected.tokens, **options))
                if prefix is None:
                    raise
                kept = tokenizer.encode(prefix, add_special_tokens=False)
                remaining = output_budget - len(rejected.tokens)
                if (not kept or remaining <= 0 or len(kept) + remaining > output_budget
                        or tokenizer.decode(kept, **options) != prefix):
                    raise
            if kept is not None:
                # Do not retain the first attempt's traceback and model cache
                # while starting the continuation on the same GPU.
                seeded = encoded['input_ids'].new_tensor(kept).unsqueeze(0)
                previous_allowed = None
                recalled = torch.cat((encoded['input_ids'][0], seeded[0]))
                for position in range(count, len(recalled)):
                    if int(recalled[position]) not in private_prefix(0, recalled[:position]):
                        raise ValueError('semantic_optional_merge_prefix_invalid')
                generation_stage('resuming_optional_edge_closed')
                result = decode_to(dict(input_ids=recalled.unsqueeze(0),
                    attention_mask=torch.cat((encoded['attention_mask'], torch.ones_like(seeded)), dim=-1)), remaining)
        tokens = result[0, count:].tolist()
        eos = tokenizer_data.eos_token_id if use_semantic_json else model.generation_config.eos_token_id
        eos = eos if isinstance(eos, list) else [eos]
        finish = "stop" if len(tokens) and int(tokens[-1]) in eos and not stopping.expired else "length"
        if use_semantic_json:
            generation_stage('complete_' + finish)
            special = set(tokenizer.all_special_ids) | {token for token, value in tokenizer.added_tokens_decoder.items() if value.special}
            generation_stage('special_count_' + str(sum(int(token) in special for token in tokens)))
        text = tokenizer.decode(tokens, skip_special_tokens=True, clean_up_tokenization_spaces=False)
        if output_tokens is not None:
            return text, finish, dict(prompt_tokens=count, completion_tokens=len(tokens), total_tokens=count + len(tokens))
        return text, finish
    if qwen_9b:
        generate.natural_pair = generate_pair
        if semantic_json:
            generate.piece_pair = lambda messages, end: generate_pair(messages, end, piece=True)
    return generate


def _on_generation_thread(generator, pool):
    """After admission reuse one CUDA host thread, without sharing request state.

    The caller still holds the normal generation lock until the call returns.
    Carry the reclaim marker back even on a split or failure. Never reuse an
    earlier caller's context or add another batching window.
    """
    from contextvars import copy_context

    def invoke(fn, *args, **kwargs):
        context = copy_context()
        try:
            return pool.submit(context.run, fn, *args, **kwargs).result()
        finally:
            if context.get(_wide_reclaim_used, False):
                _wide_reclaim_used.set(True)

    wrapped = partial(invoke, generator)
    for name in ('natural_pair', 'piece_pair'):
        if hasattr(generator, name):
            setattr(wrapped, name, partial(invoke, getattr(generator, name)))
    return wrapped


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qwen-9b', action='store_true',
                        help='Use the pinned Qwen3.5-9B base for every profile on this process.')
    parser.add_argument('--natural-pair-window-ms', type=int, default=0,
                        help='Wait up to this many milliseconds for a second ordinary natural request (0 disables).')
    parser.add_argument('--foreground-deadlines', action='store_true',
                        help='Reserve turns for queued Plus initial observations and overdue Pieces.')
    parser.add_argument('--plus-initial-pair', action='store_true',
                        help='Pair two independently admitted ordinary Plus initial observations.')
    parser.add_argument('--plus-initial-four', action='store_true',
                        help='Allow up to four separately validated Plus initial requests per forward.')
    parser.add_argument('--plus-initial-eight', action='store_true',
                        help='Allow up to eight eligible Plus initial requests with quartet fallback.')
    parser.add_argument('--ordinary-free-system-cache', action='store_true',
                        help='Reuse only the fixed public ordinary Free instruction during batched prefill.')
    parser.add_argument('--reclaim-wide-headroom', action='store_true',
                        help='Remeasure CUDA headroom after releasing idle allocator blocks for a legal wide group.')
    parser.add_argument('--prefer-ready-piece-four', action='store_true',
                        help='Prefer a ready Piece quartet at the first Piece turn of a short burst.')
    parser.add_argument('--mixed-service-deadlines', action='store_true',
                        help='Allocate queued Free, Piece, and Plus using measured service budgets.')
    parser.add_argument('--ordinary-free-four', action='store_true',
                        help='Group up to four eligible ordinary Free observations with bounded prefill blocks.')
    parser.add_argument('--ordinary-free-eight', action='store_true',
                        help='Extend ordinary Free to eight rows when the full batch fits.')
    parser.add_argument('--compact-free-max-rows', type=int, choices=range(4, 21), default=0,
                        help='Maximum fixed batch size for the verified short Free writer.')
    parser.add_argument('--compact-free-four', action='store_true',
                        help='Allow up to four short Free writers in one bounded fixed batch.')
    parser.add_argument("--piece-pair-window-ms", type=int, default=0)
    parser.add_argument('--piece-four', action='store_true',
                        help='Group up to four compatible original-memo Pieces with bounded prefill.')
    parser.add_argument('--piece-eight', action='store_true',
                        help='Allow up to eight original-memo Pieces with quartet fallback.')
    parser.add_argument("--adapter")
    parser.add_argument("--adapter-weights-sha256")
    parser.add_argument("--adapter-config-sha256")
    parser.add_argument('--event-plan-model')
    parser.add_argument('--event-plan-adapter')
    parser.add_argument('--event-plan-adapter-weights-sha256')
    parser.add_argument('--event-plan-adapter-config-sha256')
    parser.add_argument('--piece-adapter')
    parser.add_argument('--piece-adapter-weights-sha256')
    parser.add_argument('--piece-adapter-config-sha256')
    parser.add_argument("--model-name", required=True)
    parser.add_argument('--bind', default='0.0.0.0')
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--max-requests", type=int)
    parser.add_argument("--seconds", type=int)
    parser.add_argument("--analysis-service", action="store_true",
                        help="Serve ordinary Analysis until SIGTERM/SIGINT; no probe-count expiry.")
    parser.add_argument('--natural-reply-model', help='Also serve the existing base natural-reply profile with its separate API key.')
    parser.add_argument('--natural-reply-correction-target-context', action='store_true',
                        help='Admit locator-bound AI correction context for the shared natural profile only.')
    parser.add_argument('--semantic-json', action='store_true', help='Constrain Analysis JSON/source-quote pairs and explicit Piece field slots during generation.')
    parser.add_argument("--max-new-tokens", type=int)
    parser.add_argument("--context-tokens", type=int)
    parser.add_argument("--request-seconds", type=int)
    args = parser.parse_args()
    if not 0 <= args.natural_pair_window_ms <= 1000 or args.natural_pair_window_ms and not args.qwen_9b:
        parser.error('natural pairing requires the pinned 9B service and a window of 0 to 1000 ms')
    if args.ordinary_free_system_cache and not args.ordinary_free_four:
        parser.error('ordinary Free system cache requires the four-row mode')
    if args.ordinary_free_eight and not args.ordinary_free_four:
        parser.error('ordinary Free eight requires the four-row fallback')
    if args.prefer_ready_piece_four and not (args.piece_four and args.mixed_service_deadlines):
        parser.error('ready Piece quartets require Piece4 and mixed service deadlines')
    if args.mixed_service_deadlines and not args.foreground_deadlines:
        parser.error('mixed service deadlines require foreground deadlines')
    if args.foreground_deadlines and not args.plus_initial_pair:
        parser.error('foreground deadlines require Plus initial pairing')
    if args.plus_initial_four and not args.plus_initial_pair:
        parser.error('Plus quartets require Plus initial pairing')
    if args.plus_initial_eight and not args.plus_initial_four:
        parser.error('Plus eight requires the four-row fallback')
    if args.plus_initial_pair and not args.natural_pair_window_ms:
        parser.error('Plus initial batching requires natural pairing')
    if args.piece_eight and not args.piece_four:
        parser.error('Piece eight requires the four-row fallback')
    if args.piece_four and not (args.qwen_9b and args.piece_pair_window_ms):
        parser.error('four-row Piece requires the pinned 9B service and Piece pairing')
    if (args.compact_free_four or args.compact_free_max_rows or args.ordinary_free_four) and not args.natural_pair_window_ms:
        parser.error('compact Free batching requires natural pairing')
    if args.qwen_9b:
        if (not args.analysis_service or not args.semantic_json
                or (args.model_name, args.natural_reply_model, args.event_plan_model)
                != (QWEN_9B_ANALYSIS_ALIAS, QWEN_9B_NATURAL_ALIAS, OCCURRENCE_V24_9B_MODEL)):
            parser.error('Qwen3.5-9B requires the shared constrained service and its pinned model aliases')
        if any(value is not None for value in (args.adapter, args.adapter_weights_sha256,
                args.adapter_config_sha256, args.piece_adapter, args.piece_adapter_weights_sha256,
                args.piece_adapter_config_sha256, args.event_plan_adapter,
                args.event_plan_adapter_weights_sha256, args.event_plan_adapter_config_sha256)):
            parser.error('Qwen3.5-9B base service cannot load the existing adapters')
    elif (args.model_name == QWEN_9B_ANALYSIS_ALIAS or args.natural_reply_model == QWEN_9B_NATURAL_ALIAS
            or args.event_plan_model == OCCURRENCE_V24_9B_MODEL):
        parser.error('Qwen3.5-9B model aliases require the pinned Qwen3.5-9B base')
    if args.natural_reply_model and not args.analysis_service:
        parser.error('shared natural reply requires explicit analysis service mode')
    if args.natural_reply_correction_target_context and not args.natural_reply_model:
        parser.error('AI correction context requires the shared natural reply profile')
    natural_reply = None
    if args.natural_reply_model:
        natural_key = os.environ.get("EMLIS_NATURAL_REPLY_API_KEY", "")
        if len(natural_key) < 24 or natural_key == os.environ.get("COCOLON_ANALYSIS_MODEL_API_KEY", ""):
            parser.error('shared natural reply requires its separate existing private key')
        natural_reply = {"api_key": natural_key, "model_name": args.natural_reply_model}
    if args.semantic_json and not args.analysis_service:
        parser.error('semantic JSON generation requires explicit analysis service mode')
    if args.analysis_service:
        if args.max_requests is not None or args.seconds is not None:
            parser.error("analysis service and bounded probe lifetime are separate modes")
        max_new_tokens = 4096 if args.max_new_tokens is None else args.max_new_tokens
        context_tokens = 16384 if args.context_tokens is None else args.context_tokens
        request_seconds = 210 if args.request_seconds is None else args.request_seconds
        if (not 1 <= max_new_tokens <= 8192 or not max_new_tokens < context_tokens <= 32768
                or not 1 <= request_seconds <= 210):
            parser.error("analysis service limits invalid")
        if args.adapter and (args.adapter_weights_sha256 is None or args.adapter_config_sha256 is None):
            parser.error("analysis service requires explicit identity for any selected adapter")
    else:
        if (args.max_requests is None or args.seconds is None
                or not 1 <= args.max_requests <= 18 or not 1 <= args.seconds <= 1800):
            parser.error("bounded probe limits required")
        if any(value is not None for value in (args.max_new_tokens, args.context_tokens, args.request_seconds)):
            parser.error("custom inference budgets require explicit analysis service mode")
        max_new_tokens, context_tokens, request_seconds = 2048, 8192, 23
    if args.adapter_weights_sha256 is not None or args.adapter_config_sha256 is not None:
        if (not args.adapter or not re.fullmatch(r'[0-9a-f]{64}', args.adapter_weights_sha256 or '')
                or not re.fullmatch(r'[0-9a-f]{64}', args.adapter_config_sha256 or '')):
            parser.error('an adapter and both SHA256 values are required together')
    piece_options = {}
    if any(value is not None for value in (args.piece_adapter,
            args.piece_adapter_weights_sha256, args.piece_adapter_config_sha256)):
        if (not args.analysis_service or not args.natural_reply_model or not args.semantic_json
                or not args.adapter or not args.piece_adapter
                or not re.fullmatch(r'[0-9a-f]{64}', args.piece_adapter_weights_sha256 or '')
                or not re.fullmatch(r'[0-9a-f]{64}', args.piece_adapter_config_sha256 or '')):
            parser.error('Piece adapter requires the shared constrained service and both SHA256 values')
        piece_options = dict(piece_adapter=args.piece_adapter,
            piece_weights_sha256=args.piece_adapter_weights_sha256,
            piece_config_sha256=args.piece_adapter_config_sha256)
    event_plan_options = {}
    if not args.qwen_9b and any(value is not None for value in (args.event_plan_model, args.event_plan_adapter,
            args.event_plan_adapter_weights_sha256, args.event_plan_adapter_config_sha256)):
        if (not args.analysis_service or not args.semantic_json or not args.adapter
                or not args.event_plan_model or args.event_plan_model == args.model_name
                or args.event_plan_model == args.natural_reply_model or not args.event_plan_adapter
                or not re.fullmatch(r'[0-9a-f]{64}', args.event_plan_adapter_weights_sha256 or '')
                or not re.fullmatch(r'[0-9a-f]{64}', args.event_plan_adapter_config_sha256 or '')):
            parser.error('Event plan requires its separate model alias, constrained adapter and both SHA256 values')
        event_plan_options = dict(event_plan_adapter=args.event_plan_adapter,
            event_plan_weights_sha256=args.event_plan_adapter_weights_sha256,
            event_plan_config_sha256=args.event_plan_adapter_config_sha256)
    key = (os.environ.get("COCOLON_ANALYSIS_MODEL_API_KEY", "") if args.analysis_service
           else os.environ.get("EMLIS_NATURAL_REPLY_API_KEY", ""))
    if len(key) < 24:
        parser.error("a private API key of at least 24 characters is required")
    stop = threading.Event()
    deadline = float("inf") if args.analysis_service else time.monotonic() + args.seconds
    # Hard process bound also covers model loading and a blocked GPU forward.
    # No model or adapter is ever being written when this process terminates.
    if not args.analysis_service:
        signal.signal(signal.SIGALRM, signal.SIG_DFL)
        signal.setitimer(signal.ITIMER_REAL, args.seconds)
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    identity_options = (dict(weights_sha256=args.adapter_weights_sha256,
                             config_sha256=args.adapter_config_sha256)
                        if args.adapter_weights_sha256 is not None else {})
    runtime_options = (dict(max_new_tokens=max_new_tokens, context_tokens=context_tokens)
                       if args.analysis_service else {})
    if args.semantic_json:
        runtime_options['semantic_json'] = True
    if args.qwen_9b:
        # Native map profiles load these matching wire modules from this release.
        # Check the provider layout before starting a process that serves maps.
        analysis_support = Path(__file__).resolve().parents[1] / 'services/ai_inference'
        for filename in ('analysis_plan_source_choices.py', 'analysis_merge_wire.py',
                         'analysis_merge_response_parser.py'):
            if not (analysis_support / filename).is_file():
                parser.error(f'missing map provider dependency: {filename}')
        runtime_options['qwen_9b'] = True
        if args.reclaim_wide_headroom:
            runtime_options['reclaim_wide_headroom'] = True
        if args.ordinary_free_system_cache:
            runtime_options['ordinary_free_system_cache'] = True
    generator = load_generator(args.adapter, stop, **identity_options, **runtime_options, **piece_options, **event_plan_options)
    generation_pool = None
    if args.qwen_9b and args.analysis_service and args.mixed_service_deadlines:
        from concurrent.futures import ThreadPoolExecutor
        generation_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='emlis-inference')
        generator = _on_generation_thread(generator, generation_pool)
    server_class = _ServingHTTPServer if args.analysis_service else ThreadingHTTPServer
    server = server_class((args.bind, args.port), make_handler(generator,
        api_key=key, model_name=args.model_name, deadline=deadline,
        max_requests=0 if args.analysis_service else args.max_requests,
        max_new_tokens=max_new_tokens, request_seconds=request_seconds,
        max_request_bytes=262144 if args.analysis_service else 65536,
        natural_reply=natural_reply, event_plan_model=args.event_plan_model,
        correction_target_context=args.natural_reply_correction_target_context,
        natural_pair_window_ms=args.natural_pair_window_ms, piece_pair_window_ms=args.piece_pair_window_ms,
        map_phase_wait_seconds=65 if args.qwen_9b else 0, compact_free_four=args.compact_free_four,
        compact_free_max_rows=args.compact_free_max_rows, plus_initial_pair=args.plus_initial_pair,
        plus_initial_four=args.plus_initial_four, plus_initial_eight=args.plus_initial_eight,
        foreground_deadlines=args.foreground_deadlines, ordinary_free_four=args.ordinary_free_four,
        ordinary_free_eight=args.ordinary_free_eight,
        ordinary_free_system_cache=args.ordinary_free_system_cache,
        piece_four=args.piece_four, piece_eight=args.piece_eight, mixed_service_deadlines=args.mixed_service_deadlines,
        prefer_ready_piece_four=args.prefer_ready_piece_four,
        piece_revision='piece-lora:' + args.piece_adapter_weights_sha256 if piece_options else None))
    server.timeout = 1
    try:
        while not stop.is_set() and time.monotonic() < deadline:
            server.handle_request()
    finally:
        stop.set()
        server.server_close()
        if generation_pool is not None:
            generation_pool.shutdown(wait=True)


if __name__ == "__main__":
    main()
