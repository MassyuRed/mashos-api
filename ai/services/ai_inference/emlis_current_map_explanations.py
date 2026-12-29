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

from emlis_ai_safety_triage import build_emlis_safety_triage_decision
from emlis_watashi_map_context import _PICKUP, _current_choice, _visible_records, _written_choice
from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import _choice_particle
from cocolon_meaning_experience_engine.interpretation_update import needs_explanation
from cocolon_meaning_experience_engine.natural_reply_cognition import source_context_allows_finite_hints

# Limit this reading to an explicit reason, not a guess, reported speech,
# advice, a correction to the action itself or another person's intention.
_PURPOSE = re.compile(
    r'[ぁ-んァ-ヺー一-龠々]{1,47}(?<![冷重眠煙])(?<!ありが)(?<!めで)'
    r'(?:たかった|たくなかった|たいと思った|たくないと思った)')
_CIRCUMSTANCE = re.compile(
    r'[ぁ-んァ-ヺー一-龠々]{1,40}(?:が壊れた|が壊れていた|が使えなくなった|が手元にあった|が手元になかった'
    r'|が残っていた|があった|がなかった|が空いていた|が空いていなかった|が重なった|が重なっていた'
    r'|が入った|が入っていた|が必要になった|が間に合わなかった)')
_UNCLEAR = re.compile(r'訂正|違[いうっ]|ではなく|じゃなく|本当は|だけど|勘違い|ではなかった|と言|そうです|らしい|かもしれ|と言われ|例えば|もしも|けれど|けど|のでは|んじゃ|から|ので')
_SELF = r'(?:私|わたし|僕|ぼく|自分|俺)'
_OTHER_PERSON = (
    r'(?:先輩|後輩|同僚|上司|部下|友人|友達|友だち|家族|先生|子供|子ども|息子|娘|夫|妻|'
    r'さん|くん|ちゃん|彼|彼女|母|父|妹|弟|兄|姉)')
_OTHER_ACTOR = re.compile(_OTHER_PERSON + r'(?:は|が|も)')
_OTHER_TOPIC = re.compile(r'(?<=[一-龠々ァ-ヺー])[はも]')
_CORRECTED_CAUSE = re.compile(
    r'(?P<rejected>[^。、「」]{1,68})(?:(?:から|わけ)(?:では|じゃ)'
    r'(?:なく(?:て)?[、 ]?|(?:ない(?:です|んです)?|ありません)[。！]\s*)|から(?:です|だ)?。\s*(?:訂正[、。]|いや、|正確には、?)\s*)'
    r'(?P<accepted>[^。、「」]{1,68})')


def _personal_reason(reason):
    # 「〜したいと思った」 is itself the reported intention, not a
    # claim that the intended action actually happened.
    check = re.sub(r'た(?:い|くない)と思った$', 'たかった', reason)
    purpose = _PURPOSE.fullmatch(reason)
    # In a personal wish even an unfamiliar name or title can introduce
    # another speaker. Do not resolve an ambiguous subject by guessing.
    return bool((purpose or _CIRCUMSTANCE.fullmatch(reason))
                and not _UNCLEAR.search(reason) and not _OTHER_ACTOR.search(reason)
                and not _OTHER_TOPIC.search(reason)
                and reason.count('が') <= (0 if purpose else 1)
                and source_context_allows_finite_hints(check))


def _linked_wish(reason):
    # Link 「〜したいから」and「〜したくて」to this past decision only.
    # Keep the negative form intact and require a verbal stem. For
    # example, 冷たくて and 重たくて are not expressions of intent.
    wish = re.fullmatch(r'(.{0,46}[いきぎしじちにひびみりえけげせぜてでねへべめれ見来])た(い|くない|くて|くなくて)', reason)
    if not wish:
        return reason
    return wish[1] + ('たくなかった' if wish[2] in ('くない', 'くなくて') else 'たかった')


def _reason(choice, explanation):
    target, quote, _, plain, polite = choice
    obj = target + _choice_particle(plain)
    action = obj + plain
    completed = rf'{re.escape(obj)}(?:{re.escape(plain)}|{re.escape(polite)})'
    text = explanation.strip().removesuffix('。')
    # An objection can introduce the person's own explanation. Keep it
    # intact in the saved note and still require a complete, named choice.
    lead = re.match(r'([^。！？!?\r\n]{1,48})[。！？!?\r\n]+\s*', text)
    if lead and needs_explanation(lead[1]) and not re.search('わから|分から|わかり|分かり', lead[1]):
        text = text[lead.end():]
    matched = re.fullmatch(rf'(?:{_SELF}が)?{re.escape(action)}のは[、 ]?'
                           r'(?P<reason>.+?)(?:から(?:です|だ|なんです)?|ため(?:です|だ)|(?P<spoken>[んの]です))',
                           text, re.DOTALL)
    if matched:
        reason = matched['reason']
        # Only the explicitly linked reason after a rejection belongs to
        # this decision. Do not silently accept an ambiguous exception,
        # another actor or a contradiction of the original written reason.
        correction = _CORRECTED_CAUSE.fullmatch(reason)
        # 「休みたかったんです」 explains this decision only when it
        # completes an explicit contrast. A wish alone does not say why.
        if matched['spoken'] and (not correction or not _PURPOSE.fullmatch(correction['accepted'])):
            return None
        if correction:
            rejected = re.sub(rf'^{_SELF}[はが]', '', correction['rejected'])
            reason = correction['accepted']
            if ((not _personal_reason(rejected) and rejected not in {'忙しかった', '時間が足りなかった'})
                    or rejected in quote or rejected in reason
                    or re.search(r'のは|^(?:今回は|今は|前回は|次は|今度は|やっぱり|本当は|それで|だから)', reason)):
                return None
    elif '。' in text:
        # Two adjacent sentences can be one explanation. Require an
        # explicit causal link and the entire original choice. A bare
        # juxtaposition, a third sentence or an attributed reply is not it.
        matched = re.fullmatch(
            rf'(?:{_SELF}[はが]、?)?(?P<reason>[^。、\r\n]{{1,58}})。[ 　]*(?:\r?\n[ 　]*)?'
            rf'(?:それで|だから)、?[ 　]*(?:{_SELF}[はが]、?)?{completed}', text)
        if not matched:
            # The person may give the decision first, then explicitly
            # name their own reason. The final から is required even
            # when they introduce the second sentence with 理由は.
            matched = re.fullmatch(
                rf'(?:{_SELF}[はが]、?)?{completed}。[ 　]*(?:\r?\n[ 　]*)?'
                rf'(?:(?:その)?理由は、?[ 　]*)?(?:{_SELF}[はが]、?)?(?P<reason>[^。、\r\n]{{1,58}})'
                r'から(?:です|だ|なんです)?', text)
        if not matched:
            return None
        reason = re.sub(r'(?<=かった)です$', '', matched['reason'])
        reason = re.sub(r'と思いました$', 'と思った', reason)
        # Require an independent past statement before the connector.
        # In particular, do not reinterpret an unfinished 〜たくて or
        # silently assign another person's circumstances to the author.
        if (not _personal_reason(reason) or re.search(r'.は', reason)
                or (_CIRCUMSTANCE.fullmatch(reason) and re.search(_OTHER_PERSON + 'の', reason))):
            return None
    else:
        # A person may start with the reason. Match the *whole* choice in
        # the same polarity and tense, including its object and particle.
        matched = re.fullmatch(
            rf'(?:{_SELF}[はが]、?)?(?P<reason>.+?)(?:(?:ので|から|(?<=た)ため(?=、))|(?<=たくて)|(?<=たくなくて))[、 ]?'
            rf'(?:{_SELF}[はが])?{completed}', text)
        if not matched:
            return None
        reason = matched['reason']
    reason = _linked_wish(re.sub(rf'^{_SELF}[はが]', '', reason))
    if (not _personal_reason(reason) or reason in quote
            or not build_emlis_safety_triage_decision(current_input=explanation).normal_observation_allowed):
        return None
    return action, reason


def receive_choice_purpose(material, explanation, candidate):
    """Keep the person's purpose distinct from an outcome after the choice.

    Reuse the same action/subject check as the current map. The first
    sentence may already express the whole clarification, while a later
    clause speculates that the person has achieved what they wanted.
    """
    if (material.get('current_answers') or material.get('user_frame_feedback')
            or len(material.get('interpretation_corrections', [])) != 1):
        return candidate
    choice = _current_choice(material['current'])
    if not choice or not (purpose := _reason(choice, explanation)):
        return candidate
    action, reason = purpose
    if not _PURPOSE.fullmatch(reason):
        # Do not turn a stated circumstance into a wish or an outcome.
        # Once the object is named, 前のもの can refer back to that object.
        previous = f'前の{choice[0]}が'
        alternatives = [reason]
        if reason.startswith(previous):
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
    wish = re.sub(r'たかった$', 'たい', reason)
    wish = re.sub(r'たくなかった$', 'たくない', wish).removesuffix('と思った')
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
            if _PURPOSE.fullmatch(reason):
                line += f'そのときは「{reason}」という思いもありました。'
            else:
                line += f'{reason}ことも、そのときの理由の一つでした。'
        lines.append(line)
    return comparison, lines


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
        return graph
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
        if reason in section['description'] or choice[0] not in section['description']:
            continue
        pair = [nodes[k] for k in section['node_refs']]
        # No attaching a purpose to a second occurrence of the same action.
        polite_action = choice[0] + _choice_particle(choice[3]) + choice[4]
        if any(action in n['title'] or polite_action in n['title'] for n in pair if n['node_ref'] != ref):
            continue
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
