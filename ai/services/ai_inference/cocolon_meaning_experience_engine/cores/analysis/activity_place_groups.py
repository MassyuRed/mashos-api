"""Compare up to eight complete accounts on at most four points."""
from itertools import combinations, groupby, permutations

from . import activity_places as places
from .activity_series import (
    _comparable_places, _condition_pair, _condition_readings, _lead, _place_detail, _same_place,
    _setting_summary, compare_places,
)


def _contrast(a, b, left, right):
    if a.place == b.place:
        return _same_place(a, b, left, right)
    if a.reason == b.reason:
        if left == right:
            return (f'{_lead(left)}{a.place}で{a.plain}のも、{b.place}で{b.plain}のも、'
                    f'{a.reason}からです。')
        if left and right:
            return (f'{a.reason}とき、{_lead(left).rstrip("、")}{a.place}で、'
                    f'{_lead(right).rstrip("、")}{b.place}で{b.polite}。')
    if left == right:
        return (f'{_lead(left)}{a.reason}ときは{a.place}で、'
                f'{b.reason}ときは{b.place}で{b.polite}。')
    return _place_detail(a, left) + _place_detail(b, right)


def _groups(scenes, topics):
    # The original four anchors stay in order. Fit every additional
    # account beside a related one without discarding either quotation.
    groups = [[i] for i in range(min(4, len(scenes)))]
    for j in range(4, len(scenes)):
        def priority(i):
            return (scenes[i].place == scenes[j].place, scenes[i].reason == scenes[j].reason,
                    bool(topics[j]) and topics[i] == topics[j])

        i = max((i for i, group in enumerate(groups) if len(group) == 1), key=priority)
        groups[i].append(j)
    return groups


def _shared_place_readings(scenes, topics):
    """Follow each setting first, then explain why one place served two different purposes."""
    rows = list(zip(scenes, topics, strict=True))
    by_topic = {t: [s for s, label in rows if label == t] for t in dict.fromkeys(topics)}
    # A repeated location alone does not establish a choice between places.
    # Keep the complete ordinary reading when more than two paths compete.
    paired = [t for t in by_topic if len(by_topic[t]) == 2 and t in places._TOPICS]
    if len(paired) != 2 or any(len(group) != 1 for t, group in by_topic.items() if t not in paired):
        return {}
    left, right = paired
    common = {s.place for s in by_topic[left]} & {s.place for s in by_topic[right]}
    if any(len({s.place for s in by_topic[t]}) != 2 for t in paired):
        return {}
    remainder = ''.join(_setting_summary(s, t) for s, t in rows if t not in paired)
    # Follow a shared aim across the two settings. Another use of the same
    # place may be explained by quite a different circumstance.
    shared = [(a, b) for a in by_topic[left] for b in by_topic[right]
              if a.wish and a.reason == b.reason and a.place != b.place]
    if len(shared) == 1:
        a, b = shared[0]
        other, = [s for s in by_topic[left] if s != a]
        alternate, = [s for s in by_topic[right] if s != b]
        if other.place == b.place:
            a, b, other, alternate, left, right = b, a, alternate, other, right, left
        plus = (_setting_summary(other, left)
                + f'{a.reason}ときは、{a.place}を選びました。'
                f'{right}で{b.place}を選んだのも、{a.reason}からです。'
                f'{alternate.reason}ときは、{alternate.place}で{alternate.polite}。' + remainder)
        premium = f'{a.reason}ときに{a.plain}場所は、{left}では{a.place}、{right}では{b.place}でした。'
        if alternate.place == a.place:
            premium += f'{right}でも{a.place}を選んだことがありますが、そのときは{alternate.reason}からでした。'
        else:
            premium += f'{right}で{alternate.reason}ときには、{alternate.place}を選びました。'
        premium += f'{left}で{other.place}を選んだのは、{other.reason}からです。' + remainder
        if max(len(plus), len(premium)) <= 360:
            return dict(plus_reading=plus, premium_reading=premium)
    if len(common) != 1:
        return {}
    place, = common
    choices = {t: sorted(by_topic[t], key=lambda s: s.place != place) for t in paired}
    if choices[left][0].reason == choices[right][0].reason:
        return {}
    # Let the person's explicitly different ways of doing the same thing
    # explain the branching. No priority, sequence or success is inferred.
    def together_and_alone(pair):
        return (any(places._TOGETHER.fullmatch(s.reason) for s in pair)
                and any(s.reason.startswith('一人で') for s in pair))

    if together_and_alone(choices[left]):
        left, right = right, left
    a, b = choices[left]
    c, d = choices[right]
    first = (f'{left}で{place}を選んだのは、{a.reason}からです。'
             f'{b.reason}ときには、{b.place}で{b.polite}。')
    second = f'{right}では、{c.reason}ときは{place}を、{d.reason}ときは{d.place}を選びました。'
    plus = first + second + remainder
    premium = (f'{left}でも{right}でも、{place}で{a.polite}。'
               f'{left}でそこを選んだのは、{a.reason}からです。'
               f'{b.reason}ときは、{b.place}を選びました。')
    if together_and_alone((c, d)):
        focus = 'どんなふうに練習したいか' if all(s.reason.endswith('練習したかった') for s in (c, d)) else 'どんなふうに進めたいか'
        premium += (f'{right}では、{focus}によって場所を選び分けていました。'
                    f'{c.reason}ときは{place}で、{d.reason}ときは{d.place}で{d.polite}。')
    else:
        premium += (f'{right}で同じ{place}を選んだのは、{c.reason}からです。'
                    f'{d.reason}ときは、{d.place}で{d.polite}。')
    if max(len(plus), len(premium + remainder)) <= 360:
        return dict(plus_reading=plus, premium_reading=premium + remainder)
    return {}


def comparison(texts, topics):
    if not 3 <= len(texts) <= 8 or len(topics) != len(texts):
        return
    scenes = [places.read(text) for text in texts]
    if (not _comparable_places(scenes, topics)
            or len({(s.place, places._reason_key(s.reason)) for s in scenes}) != len(scenes)):
        return
    groups = _groups(scenes, topics)
    # A diagram preserves the order within each point, not between its
    # two extra accounts. Use the diagram's own order for both readings.
    reading_order = [*range(len(groups)), *(g[1] for g in groups if len(g) == 2)]
    labels = [f'{s.reason}ので、{places._caption(s, t)}' for s, t in zip(scenes, topics, strict=True)]

    has_condition = not all(s.wish for s in scenes)

    def paragraph(group):
        i = group[0]
        a = scenes[i]
        if has_condition:
            if len(group) == 1:
                return _setting_summary(a, topics[i])
            j = group[1]
            return _condition_pair(a, scenes[j], topics[i], topics[j])
        if len(group) == 1:
            return f'{_lead(topics[i])}{a.reason}ので、{a.place}で{a.polite}。'
        j = group[1]
        return _contrast(a, scenes[j], topics[i], topics[j])

    def paragraphs(order):
        # A category can frame successive events only when every entry
        # in both sentences has that exact, single category.
        parts = []
        previous = None
        for group in order:
            i = group[0]
            topic = topics[i] if all(topics[j] == topics[i] for j in group) else None
            part = paragraph(group)
            if topic and topic == previous and not has_condition:
                if len(group) == 1:
                    part = f'{scenes[i].reason}ときには、{scenes[i].place}を選びました。'
                else:
                    part = part.removeprefix(_lead(topic))
            parts.append(part)
            previous = topic
        return parts

    def reading(order):
        # Only the displayed prose changes. Preserve the original order of
        # evidence, all saved labels and the exact captions on the diagram.
        def setting(group):
            first = topics[group[0]]
            return first if all(topics[i] == first for i in group) else None

        # Open with the contrast between settings, then finish each topic
        # before moving on. The comparison above keeps the endpoints paired.
        priority = list(dict.fromkeys([None, *(topics[i] for i in reading_order)]))
        order = sorted(order, key=lambda g: priority.index(setting(g)))
        parts = []
        previous = None
        for group in order:
            topic = setting(group)
            a = scenes[group[0]]
            lead_in = _lead(topic) if topic != previous else ''
            if not topic or not parts:
                part = paragraph(group)
            elif len(group) == 1:
                if lead_in:
                    part = f'{lead_in}{a.reason}ので、{a.place}を選びました。'
                else:
                    part = f'{a.place}を選んだのは、{a.reason}からです。'
            else:
                b = scenes[group[1]]
                if a.place == b.place:
                    part = f'{lead_in}{a.reason}ときも、{b.reason}ときも、選んだのは{a.place}でした。'
                elif a.reason == b.reason or topic == previous:
                    part = lead_in + paragraph(group).removeprefix(_lead(topic))
                else:
                    part = f'{lead_in}{a.reason}ときは{a.place}を、{b.reason}ときは{b.place}を選びました。'
            parts.append(part)
            previous = topic
        return ''.join(parts)

    def by(attribute, *, for_reading=False):
        pending = reading_order.copy()
        order = []

        def matches(i, j):
            return getattr(scenes[i], attribute) == getattr(scenes[j], attribute)

        while pending:
            i = pending.pop(0)
            other = next((j for j in pending if matches(i, j)), None)
            if other is None:
                # Preserve later recurrences instead of consuming one
                # half of a comparison just because its topic matches.
                other = next((j for j in pending if topics[j] == topics[i]
                              and not any(j != k and matches(j, k) for k in pending)), None)
            if other is not None:
                pending.remove(other)
            order.append([i] if other is None else [i, other])
        return reading(order) if for_reading else paragraphs(order)

    parts = by('place')
    brief = ''.join(parts)
    recurring = next((s for i, s in enumerate(scenes)
                      if any(t.reason == s.reason for t in scenes[i+1:])), None)
    common = next((s for i, s in enumerate(scenes)
                   if any(t.place == s.place for t in scenes[i+1:])), None)
    if recurring:
        # The comparison itself names the shared wish and both settings.
        lead = ''
    elif common:
        lead = f'{common.place}を選んだ理由は、場面によって違っていました。'
    else:
        lead = f'{scenes[0].plain}場所も、そのときの目的も、それぞれ違っていました。'
    detail = lead + ''.join(by('reason'))
    criterion = parts[0]
    if has_condition:
        brief, detail = _condition_readings([scenes[i] for i in reading_order], [topics[i] for i in reading_order])
        criterion = brief.partition('。')[0] + '。'
    titles, saved, summaries, details, contexts = [], [], [], [], []
    for group in groups:
        i = group[0]
        s = scenes[i]
        title = places._caption(s, topics[i])
        if len(group) == 2:
            other = scenes[group[1]]
            title = (f'{s.activity}二つの場面' if s.place == other.place else
                     f'{s.place}と{other.place}で{s.plain}理由')
        titles.append(title)
        saved.append('／'.join(labels[j] for j in group))
        summaries.append(paragraph(group))
        details.append(summaries[-1] if len(group) > 1 else _place_detail(s, topics[i]))
        contexts.append(['選んだ理由', *dict.fromkeys(scenes[j].reason for j in group)])
    if len(set(titles)) < len(groups):
        titles = [f'{t}（{scenes[g[0]].reason}）' if titles.count(t) > 1 else t
                  for g, t in zip(groups, titles, strict=True)]
    captions = [''.join(paragraphs([a, b])) if len(a) + len(b) > 2 else paragraph(a + b)
                for a, b in zip(groups[:-1], groups[1:], strict=True)]
    if (len(set(titles)) != len(groups) or max(map(len, titles + saved)) > 80 or len(criterion) > 160
            or max(len(brief), len(detail)) > 360 or max(map(len, captions)) > 160
            or max(map(len, summaries + details)) > 120):
        return
    display = _shared_place_readings(
        [scenes[i] for i in reading_order], [topics[i] for i in reading_order]) if has_condition else {}
    if display:
        # An aim can be shared within a point or across a link. Name both
        # settings once, then keep any other event with its own reason.
        def shared_aim(indices):
            for j, k in combinations(indices, 2):
                if (scenes[j].wish and scenes[j].reason == scenes[k].reason and topics[j] != topics[k]
                        and topics[j] in places._TOPICS and topics[k] in places._TOPICS):
                    pair = (f'{scenes[j].reason}とき、{topics[j]}では{scenes[j].place}で、'
                            f'{topics[k]}では{scenes[k].place}で{scenes[k].polite}。')
                    return pair + ''.join(paragraph([n]) for n in indices if n not in (j, k))

        # Keep the saved link text intact for source checks.
        reading_captions = captions.copy()
        for i, (first, second) in enumerate(zip(groups[:-1], groups[1:], strict=True)):
            indices = first + second
            if contrast := shared_aim(indices):
                reading_captions[i] = contrast
            elif len(indices) == 3:
                # Finish the thought for a repeated category before
                # describing the other, independently supported event.
                for j in indices:
                    k, m = [v for v in indices if v != j]
                    if topics[k] == topics[m] != topics[j] and topics[k] in places._TOPICS:
                        reading_captions[i] = paragraph([k, m]) + paragraph([j])
                        break
        if max(map(len, reading_captions)) <= 160:
            display['reading_captions'] = reading_captions
        for index, group in enumerate(groups):
            if len(group) != 1:
                contrast = shared_aim(group)
                if contrast and len(contrast) <= 120:
                    summaries[index] = details[index] = contrast
                continue
            j, = group
            scene, topic = scenes[j], topics[j]
            if topic not in places._TOPICS:
                title = f'{scene.activity}理由'
                if title not in titles:
                    titles[index] = title
                details[index] = summaries[index]
                continue
            if scene.wish:
                titles[index] = f'{scene.reason.removesuffix("かった")}くて選んだ{scene.place}'
            details[index] = f'{topic}で{scene.place}を選んだのは、{scene.reason}からです。'
    if not has_condition and len(scenes) >= 7 and all(topics):
        plus = by('place', for_reading=True)
        premium = lead + by('reason', for_reading=True)
        if max(len(plus), len(premium)) <= 360:
            display = dict(plus_reading=plus, premium_reading=premium)
    return dict(**display, title=f'{scenes[0].plain}場所と理由', criterion=criterion, description=brief, detail=detail,
                **(dict(groups=groups) if len(scenes) > 4 else {}), titles=titles, labels=saved, summaries=summaries, details=details,
                contexts=contexts, captions=captions)


def reconstruct(nodes):
    """Reproduce a saved layout from every complete original and checked label."""
    if len(nodes) not in (3, 4):
        return
    anchors, extra = [], []
    for i, node in enumerate(nodes):
        texts = node['explanation'].split('\n')
        labels = node['title'].split('／')
        if (len(texts) not in (1, 2) or node.get('evidence_badge_count') != len(texts)
                or len(texts) != len(labels)):
            return
        for n, (text, label) in enumerate(zip(texts, labels, strict=True)):
            s = places.read(text)
            if not s:
                return
            topic = next((t for t in places._PLACE_TOPICS if label == f'{s.reason}ので、{places._caption(s, t)}'), None)
            (extra if n else anchors).append((i, text, topic))
    if not extra:
        _, texts, topics = zip(*anchors, strict=True)
        result = compare_places(texts, topics)
        if result and result['labels'] == [n['title'] for n in nodes]:
            yield dict(result, groups=[[i] for i in range(len(nodes))]), texts, topics
        return
    if len(nodes) != 4 or len(extra) > 4:
        return
    # At most four additional accounts. Validate the grouping as well as
    # every label, even if two different orders would render the same text.
    for tail in permutations(extra):
        groups, texts, topics = zip(*(anchors + list(tail)), strict=True)
        result = comparison(texts, topics)
        if (result and result['labels'] == [n['title'] for n in nodes]
                and all(groups[j] == i for i, group in enumerate(result['groups']) for j in group)):
            yield result, texts, topics


def continues(axis, old, nodes):
    """The four anchor roots may tie even when further accounts are new."""
    def matches(candidate, saved):
        return candidate and all(candidate[k] == saved.get(k) for k in ('title', 'criterion', 'description'))

    points = {n['node_ref']: n for n in nodes}
    for result, texts, topics in reconstruct([points[r] for r in axis['node_refs']]):
        if matches(result, axis) and any(matches(compare_places(texts[:i], topics[:i]), old)
                                        for i in range(4, len(texts))):
            return True
    return False


def account_roots(node):
    """One untouched sentence or the two complete fields of the same record."""
    groups = [list(group) for _, group in groupby(node['evidence_refs'], key=lambda r: r['source_envelope_id'])]
    texts = node['explanation'].split('\n')
    if (len(groups) not in (1, 2) or len(groups) != len(texts) or len(groups) != len(node['record_refs'])
            or len(groups) != node['evidence_badge_count']):
        return
    for roots, text in zip(groups, texts, strict=True):
        if (tuple(r['field_path'] for r in roots) not in (('memo',), ('memo_action',), ('memo', 'memo_action'))
                or any(r['scalar_start'] != 0 or r['literal_sha256'] != r['field_sha256'] for r in roots)
                or sum(r['scalar_end'] for r in roots) != len(text)):
            return
    return groups


def first_accounts(nodes, proof):
    """Recover an earlier pair even when one point now holds two complete entries."""
    points = [n for n in nodes if n['record_refs'] and n['record_refs'][0] in proof['records']]
    if (len(points) != 4 or sorted(n['record_refs'][0] for n in points) != proof['records']
            or not all(account_roots(n) for n in points)
            or sorted(n['evidence_refs'][0]['evidence_id'] for n in points) != proof['roots']
            or not next(reconstruct(points), None)):
        return []
    return [dict(record_refs=n['record_refs'][:1], evidence_refs=account_roots(n)[0],
                 title=n['title'].split('／')[0], explanation=n['explanation'].split('\n')[0]) for n in points]


def _same_sentence_sources(nodes, old, proof):
    """Re-prove an older reading of separate sentences against whole fields."""
    from .ordinary_choice_evidence import _read_adjacent
    from .ordinary_structure_evidence import _structure, _topic
    from .semantic_admission import semantic_map_hash

    choices, ids, anchors, records = [], [], [], []
    for node in nodes:
        record = node['record_refs'][0]
        if record not in proof['records']:
            continue
        roots = account_roots(node)[0]
        text = node['explanation'].split('\n')[0]
        first, stop, second = text.partition('。')
        if len(roots) != 1 or not second or second != second.strip():
            return False
        root, = roots
        choice = _read_adjacent(record, dict(field=1, quote=first + stop), dict(field=1, quote=second))
        if not choice or choice.kind != 'reason':
            return False
        choices.append(choice)
        records.append(record)
        boundary = len(first + stop)
        pair = ['analysis-evidence:' + semantic_map_hash([root['source_envelope_id'], root['field_path'], i, j])
                for i, j in ((0, boundary), (boundary, len(text)))]
        ids.extend(pair)
        anchors.append(pair[0])
    if (not 1 <= len(choices) <= 2 or len(old['node_refs']) != len(choices)
            or sorted(records) != proof['records'] or sorted(ids) != proof['roots']):
        return False
    comparison, contrasts = None, []
    if len(choices) == 2:
        left, right = choices
        common = set(_topic(left, {})) & set(_topic(right, {}))
        if left.action != right.action or len(common) != 1:
            return False
        comparison = ('topic', common.pop())
        contrasts = [dict(records=sorted(records), roots=sorted(anchors), different_choices=False)]
    expected = _structure(comparison, choices)
    return (expected and proof['factor'] == expected['factor'] and proof['contrasts'] == contrasts
            and all(old.get(key) == value for key, value in expected['visible'].items() if key != 'node_refs'))


def includes_earlier_places(axis, fresh, nodes, links, previous, proofs):
    """Verify an older unlabelled pair or isolated places against the complete new map."""
    from .semantic_admission import _primary_structure_text_key
    from .structure_continuity import valid_axis_proof

    if (len(previous) != len(proofs) or not 1 <= len(previous) <= 3
            or len(nodes) not in (3, 4) or len(links) != len(nodes) - 1
            or axis['scope'] != 'across_records' or axis['node_refs'] != [n['node_ref'] for n in nodes]
            or not valid_axis_proof(fresh) or fresh['factor'] != _primary_structure_text_key(axis['title'])
            or len(fresh['contrasts']) != (3 if len(nodes) == 3 else 6)
            or any(e['label'] != places.PLACE_EDGE or e['relation_kind'] != 'CONTEXT_CONTRAST'
                   or [e['from_ref'], e['to_ref']] != axis['node_refs'][i:i+2] for i, e in enumerate(links))
            or any(n['perspective'] != 'SELF' or n['node_kind'] != 'CHOICE_OUTPUT' or n['unknowns']
                   or not account_roots(n)
                   for n in nodes)
            or sorted(n['record_refs'][0] for n in nodes) != fresh['records']
            or sorted(n['evidence_refs'][0]['evidence_id'] for n in nodes) != fresh['roots']):
        return False

    def matches(old, expected):
        return expected and all(old.get(k) == expected[k] for k in ('title', 'criterion', 'description'))

    verified = next((texts for result, texts, _ in reconstruct(nodes)
                     if matches(axis, result) and result['captions'] == [e['explanation'] for e in links]), None)
    if not verified:
        return False
    sentences = any('。' in text.removesuffix('。') for text in verified)
    if not sentences and (len(previous) == 2 or all(places.read(text).wish for text in verified)):
        return False
    used = set()
    for old, proof in zip(previous, proofs, strict=True):
        if (not valid_axis_proof(proof) or set(proof) != {'factor', 'records', 'roots', 'contrasts'}
                or used.intersection(proof['records'])):
            return False
        used.update(proof['records'])
        if sentences:
            if not _same_sentence_sources(nodes, old, proof):
                return False
            continue
        points = [n for n in nodes if n['record_refs'][0] in proof['records']]
        if (proof['factor'] != _primary_structure_text_key(old['title']) or len(old['node_refs']) != len(points)
                or sorted(n['record_refs'][0] for n in points) != proof['records']
                or sorted(r['evidence_id'] for n in points for r in account_roots(n)[0]) != proof['roots']):
            return False
        texts = [n['explanation'].split('\n')[0] for n in points]
        if len(previous) == 1 and old['scope'] == 'across_records':
            # Former comparisons did not encode a category for factual reasons.
            if (len(texts) != 2 or all(places.read(text).wish for text in texts)
                    or len(proof['contrasts']) != 1 or proof['contrasts'][0] not in fresh['contrasts']
                    or not matches(old, places.comparison(texts))):
                return False
        elif (old['scope'] != 'in_this_record' or proof['contrasts'] or len(texts) != 1
              or not matches(old, places._single(places.read(texts[0]), name_place=len(previous) == 3))):
            return False
    return True


def replaces_excerpt(graph, axes, proofs):
    """Recognize only an exact old two-place quotation and its literal side scenes."""
    import json
    from .activity_options import comparison as option_pair
    from .semantic_admission import _primary_structure_text_key
    from .structure_continuity import REVIEW_KEY, valid_axis_proof

    selected = json.loads(graph.overview_json).get('primary_structures', [])
    new = json.loads(graph.meaning_review_json).get(REVIEW_KEY, [])
    if (len(selected) != 1 or len(new) != 1 or selected[0]['scope'] != 'across_records'
            or not valid_axis_proof(new[0]) or len(new[0]['contrasts']) != 6
            or len(axes) != len(proofs) or len(axes) > 3 or proofs[0]['contrasts'] == []):
        return False
    axis, fresh = selected[0], new[0]
    nodes, edges = json.loads(graph.nodes_json), json.loads(graph.edges_json)
    if (axis['node_refs'] != [n['node_ref'] for n in nodes] or len(edges) != 3
            or any(e['label'] != places.PLACE_EDGE or e['relation_kind'] != 'CONTEXT_CONTRAST'
                   or [e['from_ref'], e['to_ref']] != axis['node_refs'][i:i+2] for i, e in enumerate(edges))
            or not any(all(r[k] == axis[k] for k in ('title', 'criterion', 'description'))
                       and r['captions'] == [e['explanation'] for e in edges] for r, _, _ in reconstruct(nodes))):
        return False
    points = first_accounts(nodes, fresh)
    used = set()
    for i, (old, proof) in enumerate(zip(axes, proofs, strict=True)):
        records = proof['records']
        matching = [n for n in points if n['record_refs'][0] in records]
        if (set(proof) != {'factor', 'contrasts', 'roots', 'records'} or used.intersection(records)
                or sorted(n['record_refs'][0] for n in matching) != records
                or sorted(r['evidence_id'] for n in matching for r in n['evidence_refs']) != proof['roots']
                or any([r['field_path'] for r in n['evidence_refs']] != ['memo', 'memo_action'] for n in matching)):
            return False
        used.update(records)
        if not i:
            if (len(records) != 2 or len(proof['contrasts']) != 1 or proof['contrasts'][0] not in fresh['contrasts']
                    or proof['contrasts'][0]['records'] != records or not proof['contrasts'][0]['different_choices']):
                return False
            texts = [n['explanation'] for n in matching]
            expected = option_pair(texts)
            if (not expected or expected['description'] != ''.join(texts)
                    or proof['factor'] != _primary_structure_text_key(places.read(texts[0]).plain)):
                return False
        else:
            if len(records) != 1 or old['scope'] != 'in_this_record' or proof['contrasts']:
                return False
            memo, comma, action = matching[0]['explanation'].removesuffix('。').partition('、')
            criterion = f'この場面では、{action}と記録しています。'
            expected = dict(title=action + '場面', criterion=criterion,
                            description=criterion + f'そのとき、{memo}と記録しています。')
            if not comma or proof['factor'] != _primary_structure_text_key(expected['title']):
                return False
        if len(old['node_refs']) != len(records) or any(old.get(k) != expected[k] for k in ('title', 'criterion', 'description')):
            return False
    return True
