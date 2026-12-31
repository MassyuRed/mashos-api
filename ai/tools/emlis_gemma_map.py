"""Staging bridge from the pinned CMEE analysis contracts to llama.cpp.

GBNF restricts generation. It cannot express all cross-field requirements.
Always call validate_completion before returning a generation to CMEE,
which still owns admission and source verification. No generated text repair.
"""
from copy import deepcopy
import json

import serve_emlis_natural_reply as native


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def _grammar(schema):
    """Compile the ordered subset used by semantic_output_schema, never client schemas."""
    rules = {}

    def rule(expr):
        return rules.setdefault(expr, 'v' + str(len(rules) + 1))

    def compile_node(spec):
        if 'enum' in spec and spec['enum']:
            return rule(' | '.join(_json(_json(v)) for v in spec['enum']))
        alternatives = spec.get('oneOf') or spec.get('anyOf')
        if alternatives:
            return rule(' | '.join(compile_node(item) for item in alternatives))
        kind = spec.get('type')
        if kind == 'object' and list(spec['properties']) == spec['required']:
            parts = [_json((',' if i else '{') + _json(k) + ':') + ' ' + compile_node(v)
                     for i, (k, v) in enumerate(spec['properties'].items())]
            return rule(' '.join([*parts, '"}"']) if parts else '"{}"')
        if kind == 'array':
            low, high = spec.get('minItems', 0), spec.get('maxItems', 12)
            if not 0 <= low <= high <= 96:
                raise ValueError('analysis_array_bounds')
            if not high:
                return rule('"[]"')
            if 'prefixItems' in spec:
                if low != high or high != len(spec['prefixItems']):
                    raise ValueError('analysis_tuple_bounds')
                group = ' "," '.join(compile_node(item) for item in spec['prefixItems'])
            else:
                item = compile_node(spec['items'])
                group = item
                if high > 1:
                    group += f' ("," {item}){{{max(0, low - 1)},{high - 1}}}'
                if not low:
                    group = f'({group})?'
            return rule('"[" ' + group + ' "]"')
        if kind == 'null':
            return rule('"null"')
        if kind == 'string' and spec.get('minLength', 0) <= 1 and 'pattern' not in spec:
            if spec.get('maxLength') == 0:
                return rule(_json('""'))
            # Native parser enforces length, negative lists and source-dependent endings.
            mark = _json('"')
            return rule(mark + ' char' + ('+' if spec.get('minLength') else '*') + ' ' + mark)
        raise ValueError('unsupported_analysis_schema')

    root = compile_node(schema)
    return '\n'.join(['root ::= ' + root, r'char ::= [^"\\\x00-\x1F] | "\\" ["\\/bfnrt]',
                     *(name + ' ::= ' + expr for expr, name in rules.items())]) + '\n'


def _slots(slots):
    return dict(type='array', prefixItems=slots, minItems=len(slots), maxItems=len(slots))


def _dialogue_slots(nodes, original, by_number, owners, lookup, allowed):
    """Keep short exchanges complete without treating two handles for one span as two facts."""
    if (original.get('primary_structure_reading') != 'karen.v3' or original.get('history_stage')
            or original.get('map_corrections') or original.get('received_answer_plan')
            or not 2 <= len(owners) <= 4 or original.get('emlis_source_materials')):
        return
    fields = {row['field']: row for row in original['fields']}
    slots = []
    multi = False
    for i, (primary, local) in enumerate(owners, 1):
        if primary != local or len(primary) != 1:
            return
        number, = primary
        row = fields[number]
        text = row['text']
        if (row['source_role'] != 'ORIGINAL_INPUT' or row['field_path'] != 'memo'
                or row.get('supplement') or row.get('fragment_scalar_range')
                or not row.get('fragment_is_complete_field', True)
                or not 1 <= len(text) <= 120 or number not in by_number
                or not any(left in text and text.count(left) == text.count(right)
                           for left, right in [('「', '」'), ('『', '』')])):
            return
        sentences, _ = native._semantic_choice_module().choices_for_field(row)
        if not 1 <= len(sentences) <= 3 or ''.join(sentences) != text:
            return
        multi |= len(sentences) > 1
        # The exact ordered sentence cover (or an existing literal joining
        # two adjacent sentences) is required. Never invent a new cue.
        source = by_number[number]
        cues = source['properties']['quote']['enum']
        def evidence(span):
            if span not in allowed[number]:
                return
            valid = [s for s in cues if lookup.get((number, s), s) == span]
            if not valid:
                return
            entry = deepcopy(source)
            entry['properties']['quote']['enum'] = valid
            return entry

        slot = deepcopy(nodes['items'])
        props = slot['properties']
        props['node_id']['enum'] = ['n' + str(i)]
        # Keep one coherent exchange together or split the record into
        # separate units at a real sentence boundary. Never cross records.
        alternatives = []
        for cut in range(len(sentences)):
            groups = [sentences] if cut == 0 else [sentences[:cut], sentences[cut:]]
            units = []
            for group in groups:
                unit = deepcopy(props['units']['items'])
                choices = [evidence(s) for s in group]
                if not all(choices):
                    return
                variants = [_slots(choices)]
                if len(group) == 2 and (whole := evidence(''.join(group))):
                    variants.append(_slots([whole]))
                unit['properties']['evidence'] = dict(oneOf=variants)
                units.append(unit)
            alternatives.append(_slots(units))
        props['units'] = dict(oneOf=alternatives)
        slots.append(slot)
    if multi:
        return slots


def _bind_complete_sources(nodes, material, *, merge=False):
    # Several printed cues can restore to exactly the same original answer.
    # Only specialize if *every* record has one complete selectable field.
    if 'prefixItems' in nodes:
        return
    original, lookup, allowed = native._semantic_plan_choice_view(material)
    owners = native._semantic_choice_module().record_plan_owners(original, merge_anchors=merge)
    fields = original['fields']
    if not owners or len(owners) != len(fields) or len(owners) != nodes['minItems']:
        return
    options = nodes['items']['properties']['units']['items']['properties']['evidence']['items']['oneOf']
    by_number = {item['properties']['field']['enum'][0]: item for item in options}
    if not merge and (bound := _dialogue_slots(nodes, original, by_number, owners, lookup, allowed)):
        nodes.update(_slots(bound))
        del nodes['items']
        return
    texts = {f['field']: f['text'] for f in fields}
    slots = []
    for i, (primary, local) in enumerate(owners, 1):
        if primary != local or len(primary) != 1:
            return
        number, = primary
        if number not in by_number or allowed[number] != {texts[number]}:
            return
        selected = by_number[number]
        cues = selected['properties']['quote']['enum']
        if any(lookup.get((number, cue), cue) != texts[number] for cue in cues):
            return
        slot = deepcopy(nodes['items'])
        props = slot['properties']
        props['node_id']['enum'] = ['n' + str(i)]
        unit = props['units']['items']
        unit['properties']['evidence'] = _slots([selected])
        props['units'] = _slots([unit])
        slots.append(slot)
    nodes.update(_slots(slots))
    del nodes['items']


def _bind_relations(props, material, *, comparisons=()):
    registry = material['candidate_nodes']
    overview = props['overview']['properties']
    refs = overview['node_refs']
    ids = refs['items']['enum']
    if len(ids) <= refs['maxItems']:
        overview['node_refs'] = _slots([dict(enum=[ref]) for ref in ids])
    if 'title_proposal' in overview:
        # Never present a proposal as validated whole-map text. The existing
        # contract allows this neutral title even if the proposal is unsupported.
        scope = native._semantic_choice_module().WholeMapTitle(material, registry)
        overview['title'] = dict(enum=[scope.neutral])
    edges = props['edges']
    if len(registry) == 1 or edges['maxItems'] == 0:
        props['edges'] = _slots([])
        return
    # Compact MERGE asks about some pairs explicitly. Another cue from the
    # same two single-source units is not a second independent comparison.
    # Keep both positive and negative decisions in the comparison menu.
    single = {f"{node['node_id']}.u{i}" for node in registry
              for i, unit in enumerate(node['units'], 1) if len(unit['evidence']) == 1}
    reserved = {frozenset((row['from_unit'], row['to_unit'])) for row in comparisons
                if row['from_unit'] in single and row['to_unit'] in single}
    endpoints = []
    for node in registry:
        for i, unit in enumerate(node['units'], 1):
            cues = list(dict.fromkeys(cue for root in unit['evidence']
                                      for cue in native._semantic_source_cues(root['quote'])))
            endpoints.append((node['node_id'], f"{node['node_id']}.u{i}", cues))
    # Keep the number of alternatives bounded. Beyond 7 units enumerate
    # only the source node. Native validation still binds both units/cues
    # to their endpoints and rejects mismatches before returning any text.
    if len(endpoints) > 7:
        choices = []
        for ref in ids:
            attrs = edges['items']['properties'].copy()
            attrs['from'] = dict(enum=[ref])
            attrs['to'] = dict(enum=[other for other in ids if other != ref])
            choices.append(dict(edges['items'], properties=attrs))
        edges['items'] = dict(oneOf=choices)
        return
    choices = []
    for left in endpoints:
        for right in endpoints:
            if left[0] == right[0] or frozenset((left[1], right[1])) in reserved:
                continue
            edge = dict(edges['items'])
            attrs = edge['properties'].copy()
            for key, (ref, unit, cues) in (('from', left), ('to', right)):
                attrs[key] = dict(enum=[ref])
                attrs[key + '_unit'] = dict(enum=[unit])
                attrs[key + '_source'] = dict(enum=cues)
            edge['properties'] = attrs
            choices.append(edge)
    if not choices:
        props['edges'] = _slots([])
        return
    edges['items'] = dict(oneOf=choices)
    edges['maxItems'] = min(edges['maxItems'], len(choices))


def _request(body, model):
    if not isinstance(body, dict) or body.get('model') != model:
        raise ValueError('analysis_model_invalid')
    messages = body.get('messages')
    if (not isinstance(messages, list) or len(messages) != 2 or
            not all(isinstance(m, dict) and m.get('role') == r and isinstance(m.get('content'), str)
                    for m, r in zip(messages, ('system', 'user')))):
        raise ValueError('analysis_messages_invalid')
    material = json.loads(messages[1]['content'])
    if not isinstance(material, dict):
        raise ValueError('analysis_material_invalid')
    if model == native.QWEN_9B_ANALYSIS_ALIAS:
        if material.get('model_schema') != native.IF_CANDIDATE_SCHEMA:
            raise ValueError('analysis_if_invalid')
    elif (model != native.OCCURRENCE_V24_9B_MODEL
          or material.get('model_schema') != native.NODE_LOCAL_V4_SCHEMA
          or material.get('author_profile') != native.OCCURRENCE_V24_PROFILE
          or material.get('author_phase') not in ('PLAN', 'NODES', 'RELATIONS')
          or ('merge_wire_version' in material or 'merge_original_messages_sha256' in material)
          and material.get('merge_wire_version') != native._semantic_merge_wire_module().JUDGMENT_VERSION):
        raise ValueError('unsupported_map_contract')
    return messages, material


def _compact_schema(schema, codec):
    """Project the v10 layout only. All values come from the checked v24 contract."""
    def narrow(series, project):
        if not series.get('maxItems'):
            return _slots([])
        if 'prefixItems' in series:
            return _slots([project(item) for item in series['prefixItems']])
        return dict(series, items=project(series['items']))

    def pair(item, prefix=''):
        if 'oneOf' in item:
            return dict(oneOf=[pair(opt, prefix) for opt in item['oneOf']])
        props = item['properties']
        selectors = [codec.quote_code(q) for q in props[prefix + 'quote']['enum']]
        return _slots([dict(enum=selectors), props[prefix + 'field']])

    def node_plan(item):
        units = item['properties']['units']
        return narrow(units, lambda unit: narrow(unit['properties']['evidence'], pair))

    def node_attrs(item):
        props = item['properties']
        units = []
        for entry in props['units']['properties'].values():
            unit = entry['properties']
            units.append(_slots([unit['source_mode'], _slots(list(unit['fact_parts']['properties'].values())),
                                 narrow(unit['unknowns'], lambda q: pair(q, 'source_'))]))
        return _slots([_slots(units), props['node_kind'], props['perspective'], props['title'], props['meaning']])

    props = schema['properties']
    if codec.phase == 'PLAN':
        fields = dict(h=props['source_choices_sha256'], n=narrow(props['nodes'], node_plan))
    elif codec.phase == 'NODES':
        fields = dict(h=props['plan_sha256'], n=_slots([node_attrs(n) for n in props['nodes']['properties'].values()]))
    else:
        reviews = []
        for ref, original in codec.qualification_items:
            spec = props['qualification_review']['properties'][ref]
            choices = []
            for option in spec.get('oneOf', [spec]):
                attrs = option['properties']
                if 'source_quote' in attrs:
                    codes = [0 if v == original else codec.quote_code(v) for v in attrs['source_quote']['enum']]
                    choices.append(_slots([dict(enum=codes)]))
                else:
                    choices.append(attrs['status'])
            reviews.append(dict(oneOf=choices))
        fields = dict(schema_version=props['schema_version'], nodes_sha256=props['nodes_sha256'],
                      qualification_review=_slots(reviews))
        if codec.comparisons:
            if len(codec.judgments) != len(codec.comparisons):
                raise ValueError('unsupported_comparison_contract')
            fields['comparisons'] = _slots([dict(enum=options) for options in codec.judgments])
        fields.update(edges=props['edges'], overview=props['overview'])
        if 'primary_structures' in props:
            fields['primary_structures'] = props['primary_structures']
    return dict(type='object', properties=fields, required=list(fields), additionalProperties=False)


def map_grammar(body):
    messages, material = _request(body, native.OCCURRENCE_V24_9B_MODEL)
    schema = native.semantic_output_schema(messages)
    props = schema['properties']
    codec = None
    if 'merge_wire_version' in material:
        codec = native._semantic_merge_wire_module().response_codec(
            messages, choice_module=native._semantic_choice_module(), fact_key=native._semantic_fact_part_key)
        if codec is None:
            raise ValueError('analysis_merge_unbound')
        material = json.loads(native._semantic_constraint_messages(messages)[1]['content'])
    if material['author_phase'] == 'PLAN':
        _bind_complete_sources(props['nodes'], material, merge=codec is not None)
    elif material['author_phase'] == 'RELATIONS':
        _bind_relations(props, material, comparisons=codec.comparison_endpoints if codec else ())
    return _grammar(_compact_schema(schema, codec) if codec else schema)


def if_grammar(body):
    messages, _ = _request(body, native.QWEN_9B_ANALYSIS_ALIAS)
    return _grammar(native.semantic_output_schema(messages))


def validate_completion(body, raw_text):
    """Enforce the same character-by-character constraints as the legacy GPU server."""
    if not isinstance(body, dict) or not isinstance(raw_text, str) or not raw_text:
        raise ValueError('analysis_response_invalid')
    messages, material = _request(body, body.get('model'))
    reserved = ()
    explicit_start = explicit_end = 0
    if 'merge_wire_version' in material:
        codec = native._semantic_merge_wire_module().response_codec(
            messages, choice_module=native._semantic_choice_module(), fact_key=native._semantic_fact_part_key)
        physical = json.loads(raw_text)
        unpacked = codec.decode(physical)
        encoded = codec.encode(unpacked, comparison_decisions=physical.get('comparisons'))
        if _json(encoded) != raw_text:
            raise ValueError('analysis_compact_not_canonical')
        raw_text = _json(unpacked)
        reserved = codec.reserved_free_source_pairs if codec.judgments else ()
        if reserved:
            # The verified codec prepends the edges from explicit menu choices
            # to the model's free edges. Match response_parser's context for
            # exactly that prefix. A declined pair never becomes an edge.
            count = len(unpacked['edges']) - len(physical['edges'])
            if count:
                prefix = dict(schema_version=unpacked['schema_version'], nodes_sha256=codec.binding,
                              qualification_review=unpacked['qualification_review'], edges=[])
                explicit_start = len(_json(prefix)) - 2
                prefix['edges'] = unpacked['edges'][:count]
                spelled = _json(prefix)[:-2]
                if not raw_text.startswith(spelled):
                    raise ValueError('analysis_compact_order_invalid')
                explicit_end = len(spelled)
    alphabet = ''.join(dict.fromkeys(raw_text + _json(messages) + ' '))
    parser = native._semantic_logical_json_parser(messages, alphabet, reserved_free_source_pairs=reserved)
    context = parser.context
    for index, char in enumerate(raw_text):
        if explicit_end and index in (explicit_start, explicit_end):
            context.reading_explicit_comparison = index == explicit_start
        if char not in parser.get_allowed_characters():
            raise ValueError('analysis_response_invalid')
        parser = parser.add_character(char)
    if not parser.can_end():
        raise ValueError('analysis_response_incomplete')
