"""Render a person's additional motive on the current map only.

Neither the observation nor the interpretation update becomes a new map
example. No update text goes into the persisted projection or model prompt.
"""
import asyncio
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import logging
import os
import re
from uuid import UUID

from emlis_choice_reason import (_PURPOSE, _reason, opens_reply_edit, quoted_reply_revision,
                                 other_person_wish, read_choice_reason, reported_reply_owner, reported_wish_speaker)
from emlis_watashi_map_context import _PICKUP, _current_choice, _visible_records, _written_choice
from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import _choice_particle


def _wish(reason):
    wish = re.sub(r'たかった$', 'たい', reason)
    return re.sub(r'たくなかった$', 'たくない', wish).removesuffix('と思った')


# Two things someone wanted to record can share one verb. Keep other
# predicates separate: combining two comparisons, for example, could
# imply that the person wanted to compare the two objects to each other.
_CAPTURE_WISH = re.compile(r'([一-龠々ァ-ヺー]+)を((?:撮り|写し|録り|描き|撮影し|録音し|録画し)たかった)')


def _shared_wish(reasons):
    if len(reasons) == 2:
        first, second = map(_CAPTURE_WISH.fullmatch, reasons)
        if first and second and first[2] == second[2]:
            return f'{first[1]}と{second[1]}を{first[2]}'
    return None


def _linked_reasons(reasons):
    if shared := _shared_wish(reasons):
        return shared + 'から'
    if len(reasons) >= 4:
        return 'こと、'.join(reasons[:-1]) + 'ことに加えて、' + reasons[-1] + 'から'
    return 'のと、'.join(reasons) + 'から'


_ACHIEVEMENT = re.compile(
    r'(?:撮れ|写せ|見られ|聞け|残せ|記録でき|叶っ|実現でき|果たせ)(?:て|た|ました)')


_RELATIVE = {'母': 'お母さん', '父': 'お父さん', '娘': '娘さん', '息子': '息子さん',
             '兄': 'お兄さん', '姉': 'お姉さん', '弟': '弟さん', '妹': '妹さん'}


def receive_choice_purpose(material, explanation, candidate):
    """Keep the person's purpose distinct from an outcome after the choice.

    Reuse the same action/subject check as the current map. The first
    sentence may already express the whole clarification, while a later
    clause speculates that the person has achieved what they wanted.
    """
    if (material.get('current_answers') or material.get('user_frame_feedback')
            or len(material.get('interpretation_corrections', [])) != 1):
        return candidate
    if statement := reported_wish_speaker(material['current'], explanation):
        actor, words = statement
        return f'「{words}」と話していたのは、{_RELATIVE[actor]}だったんですね。'
    if others := other_person_wish(material['current'], explanation):
        actor, wish = others
        return f'{_RELATIVE[actor]}は、{wish}んですね。'
    if owner := reported_reply_owner(material['current'], explanation):
        reply, actor = owner
        return f'{reply}のは、{_RELATIVE[actor]}だったんですね。'
    if revision := quoted_reply_revision(material['current'], explanation):
        action, reason, _ = revision
        # The reason belongs to the answer, not the incoming request.
        # Name that answer first so the wish cannot modify both verbs.
        if 'と言われて' in action or '頼まれて' in action or '、' in reason:
            return f'{action}のは、{reason}からだったんですね。'
        return _receive_one_reason(action, reason, candidate)
    choice = _current_choice(material['current'])
    if not choice or not (reading := read_choice_reason(choice, explanation)):
        # A model can report success even when the correction only
        # mentions a wish, possibly someone else's. The saved correction
        # remains available if the proposed reread cannot be supported.
        if (opens_reply_edit(material['current'], explanation)
                and re.search(r'た(?:かった|くなかった)', explanation)
                and any(m[0] not in explanation for m in _ACHIEVEMENT.finditer(candidate))):
            raise ValueError('eius_unverified_outcome')
        return candidate
    purpose, _ = reading
    if purpose is None:
        action = choice[0] + _choice_particle(choice[3]) + choice[3]
        return f'{action}理由については、先ほどの受け取り方をいったん取り下げますね。'
    action, reason = purpose
    if isinstance(reason, tuple):
        if all(_PURPOSE.fullmatch(r) for r in reason):
            wishes = [_wish(r) for r in reason]
            if len(wishes) >= 3:
                joined = '、'.join(wishes[:-1]) + '、それに' + wishes[-1]
                return f'{joined}。そんな思いがあって、{action}んですね。'
            if shared := _shared_wish(reason):
                wish = _wish(shared)
                forms = [action]
                if choice[3] == '買った':
                    forms.append(choice[0] + 'を買われた')
                if re.fullmatch(rf'{re.escape(wish)}という(?:気持ち|思い)(?:から|で)、?'
                                rf'(?:{"|".join(map(re.escape, forms))})(?:ん|の)ですね。', candidate):
                    return candidate
                return f'{wish}と思って、{action}んですね。'
            # Preserve the model's wording only if the two intentions, the
            # action and the subject survive intact, without a promised result.
            if re.fullmatch(rf'{re.escape(action)}理由は、?{re.escape(wishes[0])}という思いと、?'
                            rf'{re.escape(wishes[1])}という思いの両方だった(?:ん|の)ですね。', candidate):
                return candidate
            return f'{wishes[0]}という思いも、{wishes[1]}という思いもあって、{action}んですね。'
        return f'{action}のは、{_linked_reasons(reason)}なんですね。'
    return _receive_one_reason(action, reason, candidate, target=choice[0])


def _receive_one_reason(action, reason, candidate, *, target=None):
    if not _PURPOSE.fullmatch(reason):
        # Do not turn a stated circumstance into a wish or an outcome.
        # Once the object is named, 前のもの can refer back to that object.
        previous = f'前の{target}が'
        alternatives = [reason]
        if target and reason.startswith(previous):
            alternatives.append('前のものが' + reason[len(previous):])
        if re.fullmatch(re.escape(action) + 'のは、?(?:' + '|'.join(map(re.escape, alternatives)) + ')'
                        + r'から(?:だったん|なん|なの|だったの)?ですね。', candidate.strip()):
            return candidate
        return f'{reason}ので、{action}んですね。'
    for opening in (f'{action}のは、{reason}からですね。', f'{action}のは、{reason}からなんですね。',
                    f'{action}のは、{reason}からだったんですね。'):
        if candidate.startswith(opening):
            return opening
    # A specific wish is not evidence that it was fulfilled. Preserve an
    # accurate paraphrase, but never turn this wish into a finished event.
    # A shared stem also occurs in the opposite wish ("したかった" /
    # "したくなかった") or a sentence attributing it to somebody else.
    wish = _wish(reason)
    if re.fullmatch(rf'(?:{re.escape(reason)}|{re.escape(wish)}と思っていた)(?:ん|の)ですね。', candidate):
        return candidate
    if reason.endswith('たかった'):
        return f'{reason[:-4]}たくて、{action}んですね。'
    if reason.endswith('たくなかった'):
        return f'{reason[:-6]}たくなくて、{action}んですね。'
    return f'{action}のは、{reason}からだったんですね。'


def _witnesses(graph, private_nodes, tier, corrected=()):
    public = {n['node_ref']: n for n in graph['nodes']}
    private = {n['node_ref']: n for n in private_nodes}
    if len(private) != len(private_nodes) or len(public) != len(graph['nodes']):
        return {}
    sections = graph['overview']['primary_structures']
    uses = Counter(ref for section in sections for ref in section['node_refs'])
    candidates = {}
    for section in sections:
        if section['scope'] != 'across_records' or len(section['node_refs']) != 2:
            continue
        for ref in section['node_refs']:
            node = private.get(ref)
            # A point may also occur in a larger section. Do not guess
            # which paragraph to change, or lose unrelated explanations.
            if (uses[ref] != 1 or not node or ref not in public
                    or node['perspective'] != 'SELF' or node['node_kind'] != 'CHOICE_OUTPUT'
                    or len(node['record_refs']) != 1 or len(node['evidence_refs']) != 1
                    or public[ref]['title'] != node['title'] or public[ref]['explanation'] != node['title']):
                continue
            rid, = node['record_refs']
            evidence, = node['evidence_refs']
            if (str(UUID(rid)) != rid or evidence['field_path'] not in {'memo', 'memo_action'}
                    or evidence['scalar_start'] != 0 or evidence['scalar_end'] != len(node['title'])):
                continue
            if rid in candidates:
                candidates[rid] = None
            else:
                candidates[rid] = (ref, evidence, node['title'])
    # A record already addressed by a direct correction must not consume
    # a place meant for a different, still eligible event.
    eligible = [(rid, value) for rid, value in candidates.items() if value and rid not in corrected]
    return dict(eligible[:3 if tier == 'plus' else 6])


def _directly_corrected(owner, saved):
    # The saved graph already reflects the person's comments on this
    # map. A previous observation must not re-add an interpretation they
    # rejected there. Use only the referenced records, never the AI text.
    corrected = set()
    for item in saved.get('map_corrections') or ():
        source = item['source']
        refs = {row['record_ref'] for row in source['target_context']['cohort']}
        if (source['owner_scope'] != owner or source['source_state'] != 'ACTIVE'
                or not refs or refs != set(item['cohort_refs'])):
            raise ValueError('unverified_map_correction')
        corrected.update(refs)
    return corrected


def _purchase_reading(section, pair, reasons):
    """Fold the two literal cases into one contrast, keeping each reason local.

    Only replace the exact generated two-case comparison. A third condition,
    an edited text or a different meaning of "not bought" must survive.
    """
    if len(pair) != 2 or not reasons:
        return None
    parsed = [_written_choice({'memo': node['title']}, 'memo') for node in pair]
    if not all(parsed):
        return None
    target = parsed[0][0]
    if parsed[1][0] != target or {choice[3] for choice in parsed} != {'買った', '買わなかった'}:
        return None
    matches = [_PICKUP.fullmatch(choice[2][0]) for choice in parsed]
    if not all(matches) or matches[0]['part'] != matches[1]['part']:
        return None
    if {match['ending'] for match in matches} != {'だった', 'ではなかった'}:
        return None
    eligible = next(c[2][0] for c, m in zip(parsed, matches) if m['ending'] == 'だった')
    heading = f'この二つの場面では、{eligible}かどうかによって、{target}を買うかが分かれました。'
    comparison = ''.join(f'{c[2][0]}ので、{target}を{c[4]}。' for c in parsed)
    if section['description'] != heading + comparison:
        return None
    lines = []
    for node, choice, pickup in zip(pair, parsed, matches):
        status = '対象' if pickup['ending'] == 'だった' else '対象外'
        line = f"{target}を{choice[3]}ときは、{pickup['part']}が店頭受け取りの{status}でした。"
        reason = reasons.get(node['node_ref'])
        if reason:
            if isinstance(reason, tuple):
                decision = '買う' if choice[3] == '買った' else '買わない'
                line += f'{decision}と決めたのは、{_linked_reasons(reason)}です。'
            elif _PURPOSE.fullmatch(reason):
                decision = '買う' if choice[3] == '買った' else '買わない'
                line += f'{reason}のも、{decision}と決めた理由の一つです。'
            else:
                line += f'{reason}ことも、そのときの理由の一つでした。'
        lines.append(line)
    return comparison, lines


async def _waiting_update(owner, graph, tier, saved):
    from cocolon_meaning_experience_engine.cores.analysis import deferred_replies as dr
    from emlis_interpretation_updates import read_context

    # This specific two-event comparison has a derived title. Only reuse
    # the complete supporting memo, never a clipped or combined passage.
    sections = graph['overview']['primary_structures']
    if (len(graph.get('edges', ())) != 1 or graph['edges'][0]['label'] != dr.DEFERRED_EDGE
            or len(sections) != 1 or len(graph['nodes']) != 2 or len(saved['nodes']) != 2
            or saved.get('map_corrections')):
        return graph
    section, = sections
    edge, = graph['edges']
    refs = [edge['from_ref'], edge['to_ref']]
    if (refs[0] == refs[1] or section['scope'] != 'across_records' or section['node_refs'] != refs
            or [n['node_ref'] for n in graph['nodes']] != refs):
        return graph
    private = {n['node_ref']: n for n in saved['nodes']}
    ids, texts = [], []
    for node in graph['nodes']:
        original = private.get(node['node_ref'])
        text = node['explanation']
        if (not original or original['explanation'] != text or original['perspective'] != 'SELF'
                or original['node_kind'] != 'CHOICE_OUTPUT' or len(original['record_refs']) != 1
                or len(original['evidence_refs']) != 1):
            return graph
        evidence, = original['evidence_refs']
        rid, = original['record_refs']
        if (str(UUID(rid)) != rid or rid in ids or evidence['field_path'] != 'memo'
                or evidence['scalar_start'] != 0 or evidence['scalar_end'] != len(text)
                or evidence['literal_sha256'] != sha256(text.encode()).hexdigest()):
            return graph
        ids.append(rid)
        texts.append(text)
    old = dr.comparison(texts)
    key = 'detail' if tier == 'premium' else 'description'
    if (not old or section['description'] != old[key] or section['title'] != old['title']
            or graph['overview']['summary'] != section['title'] + '\n' + section['description']
            or [n['title'] for n in graph['nodes']] != old['flow_titles']
            or [n['summary'] for n in graph['nodes']] != old['flow_summaries' if tier == 'premium' else 'flow_titles']
            or [n['context'] for n in graph['nodes']] != (old['contexts'] if tier == 'premium' else [[], []])
            or edge['explanation'] != old['description']):
        return graph
    rows = await read_context(owner, ids)
    if not rows or len(rows) > len(ids):
        return graph
    # Each active explanation must identify a different original entry.
    # Never let arrival order arbitrate competing edits to the same day.
    notes = {}
    for row in rows:
        if row['disputed'] or row['input_id'] not in ids:
            return graph
        index = ids.index(row['input_id'])
        if index in notes:
            return graph
        notes[index] = row['explanation']
    new = dr.corrected_waiting_pair(texts, notes)
    if not new or len(new['description']) > 160:
        return graph
    sources = await _visible_records(owner, ids)
    if (any(sources.get(rid, {}).get('memo') != text or sources[rid].get('memo_action')
            for rid, text in zip(ids, texts))
            or rows != await read_context(owner, ids)):
        return graph
    result = deepcopy(graph)
    result['overview']['primary_structures'][0]['description'] = new[key]
    result['overview']['summary'] = section['title'] + '\n' + new[key]
    result['edges'][0]['explanation'] = new['description']
    for index in notes:
        title, summary = new['flow_titles'][index], new['flow_summaries'][index]
        description = texts[index].partition('。')[0] + '。' + summary
        result['nodes'][index].update(title=title, explanation=description,
                                      summary=summary if tier == 'premium' else title,
                                      context=new['contexts'][index] if tier == 'premium' else [])
    return result


async def _with_reasons(owner, report_id, graph, tier):
    from analysis_cumulative_service import _saved_branch_review
    from emlis_interpretation_updates import read_context

    saved = await _saved_branch_review(owner, {'id': report_id}, graph,
                                       ('nodes:private_evidence->graph->nodes',
                                        'map_corrections:private_evidence->graph->map_correction_sources'))
    if not saved:
        return graph
    witnesses = _witnesses(graph, saved['nodes'], tier, _directly_corrected(owner, saved))
    if not witnesses:
        return await _waiting_update(owner, graph, tier, saved)
    rows = await read_context(owner, list(witnesses))
    # An unresolved objection or conflicting explanations may not restore
    # an older interpretation. The RPC already checks visibility and reuse.
    chosen = {}
    for row in rows:
        rid = row['input_id']
        if rid in witnesses:
            chosen[rid] = None if rid in chosen or row['disputed'] else row['explanation']
    ids = [rid for rid, text in chosen.items() if text]
    if not ids:
        return graph
    sources = await _visible_records(owner, ids)
    result = deepcopy(graph)
    nodes = {node['node_ref']: node for node in result['nodes']}
    sections = result['overview']['primary_structures']
    included = {}
    for rid in ids:
        if len(included) == 3:
            break
        ref, evidence, title = witnesses[rid]
        source = sources.get(rid)
        if (not source or source[evidence['field_path']] != title
                or evidence['literal_sha256'] != sha256(title.encode('utf-8')).hexdigest()
                or not (choice := _current_choice(source)) or choice[1] != title):
            continue
        motivation = _reason(choice, chosen[rid])
        if not motivation:
            continue
        action, reason = motivation
        section, = [s for s in sections if ref in s['node_refs']]
        reasons = reason if isinstance(reason, tuple) else (reason,)
        if any(r in section['description'] for r in reasons) or choice[0] not in section['description']:
            continue
        pair = [nodes[k] for k in section['node_refs']]
        # No attaching a purpose to a second occurrence of the same action.
        polite_action = choice[0] + _choice_particle(choice[3]) + choice[4]
        if any(action in n['title'] or polite_action in n['title'] for n in pair if n['node_ref'] != ref):
            continue
        if len(reasons) > 1:
            sentence = addition = f'{action}のは、{_linked_reasons(reasons)}です。'
        else:
            sentence = f'{action}のは、{reason}からです。'
            addition = (f'{action}ときには、「{reason}」という思いもありました。'
                        if _PURPOSE.fullmatch(reason) else f'{action}理由の一つは、{reason}ことでした。')
        links = [edge for edge in result['edges'] if edge['relation_kind'] == 'CONTEXT_CONTRAST'
                 and {edge['from_ref'], edge['to_ref']} == set(section['node_refs'])]
        if len(links) != 1 or len(links[0]['explanation'] + sentence) > 160:
            continue
        if len(section['description'] + addition) > 360 or len(title + sentence) > 160:
            continue
        included[ref] = reason
        section['description'] += addition
        links[0]['explanation'] += sentence
        nodes[ref]['explanation'] = title + sentence
    if result == graph:
        return graph
    for original, section in zip(graph['overview']['primary_structures'], sections):
        if section['description'] != original['description']:
            pair = [nodes[k] for k in section['node_refs']]
            reading = _purchase_reading(original, pair, included)
            if not reading:
                continue
            comparison, lines = reading
            description = '一方、'.join(lines)
            if len(description) > 360:
                continue
            section['description'] = description
            # The point describes just its own decision. On the line, keep
            # the added reason beside that decision, not after the opposite
            # choice. Preserve any separately written explanation.
            for node, line in zip(pair, lines):
                if node['node_ref'] in included and len(line) <= 160:
                    node['explanation'] = line
            for old, edge in zip(graph['edges'], result['edges']):
                if (edge['relation_kind'] == 'CONTEXT_CONTRAST'
                        and {edge['from_ref'], edge['to_ref']} == set(section['node_refs'])
                        and old['explanation'] == comparison and len(description) <= 160):
                    edge['explanation'] = description
    result['overview']['summary'] = '\n\n'.join(s['title'] + '\n' + s['description'] for s in sections)
    # A pause, edit or deletion while sources were loading invalidates
    # this reading. Do not retain the supplemental text beyond this request.
    if rows != await read_context(owner, list(witnesses)):
        return graph
    return result


async def current_choice_view(owner, report_id, graph, tier):
    if (tier not in ('plus', 'premium') or os.getenv('EMLIS_INTERPRETATION_UPDATES', 'true') != 'true'
            or not graph or not graph.get('nodes') or not graph['overview'].get('primary_structures')
            or not any(n.get('node_kind') == 'CHOICE_OUTPUT' for n in graph['nodes'])):
        return graph
    from health_consent_guard import require_bound_consent, ConsentRequired, ConsentUnavailable
    try:
        async with asyncio.timeout(2.5):
            await require_bound_consent(owner)
            return await _with_reasons(owner, report_id, graph, tier)
    except (ConsentRequired, ConsentUnavailable):
        return graph
    except Exception:
        # Only the additional reading degrades. Never log responses or IDs.
        logging.getLogger(__name__).warning('Optional current map explanations unavailable')
        return graph


async def explain_current_map(owner, payload):
    if (not payload.get('_map_plan_projected') or payload.get('snapshot_month')
            or payload.get('reason') not in ('up_to_date', 'saved') or payload.get('history_saved')
            or payload.get('map_continuation_unconfirmed') or payload.get('refresh_status') == 'failed'):
        return payload
    graph = await current_choice_view(owner, payload['report_id'], payload['meta'], payload['map_subscription_tier'])
    if graph is payload['meta']:
        return payload
    return dict(payload, meta=graph, content_text=graph['overview']['summary'])
