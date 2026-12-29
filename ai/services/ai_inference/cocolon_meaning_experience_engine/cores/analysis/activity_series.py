"""Compare complete accounts on three or four points without sampling the history."""
from . import activity_places as places
from .activity_media import _TOPICS, MEDIA_SERIES_EDGE, saved_series
from .activity_times import (
    _TIME_TOPICS,
    TIME_EDGE,
    _by_setting,
    _daily_comparison,
    _distinct_settings,
    _named,
    _read,
    _same_time,
    _shared_purpose,
    _time_key,
    _timed_title,
)


def _lead(topic):
    topic = _named(topic)
    return f'{topic}では、' if topic else ''


def _contrast(first, other, left, right):
    # These are alternative settings, not events in a causal sequence.
    lead = _lead(left)
    if first.when == other.when:
        return _same_time((first, other), (left, right))
    if first.note == other.note:
        return _shared_purpose([first, other], [left, right])[1]
    if left != right:
        return lead + first.summary + _lead(right) + other.summary
    return (f'{lead}{first.note}ときは{first.when}に、'
            f'{other.note}ときは{other.when}に{other.polite}。')


def compare(texts, topics):
    if not 3 <= len(texts) <= 4 or len(topics) != len(texts):
        return
    scenes = [_read(text) for text in texts]
    if (not all(s and s.purpose for s in scenes)
            or len({s.activity_key for s in scenes}) != 1):
        return
    if any(s.day or s.household for s in scenes):
        return _daily_comparison(scenes, topics)
    repeated = len({_time_key(s.when) for s in scenes}) != len(scenes)
    if repeated and not _distinct_settings(scenes, topics):
        return
    size = len(scenes)
    # Repetition alone does not establish a pattern. Compare a purpose
    # across distinct named settings, keeping other purposes in the same
    # history and each edge limited to its two endpoints.
    groups = {}
    for i, scene in enumerate(scenes):
        groups.setdefault(scene.note, []).append(i)
    shared = [indices for indices in groups.values() if len(indices) > 1]
    if shared and (not all(t in _TOPICS for t in topics)
                   or any(len({topics[i] for i in g}) != len(g) for g in shared)):
        return
    captions = [_contrast(scenes[i], scenes[i+1], topics[i], topics[i+1]) for i in range(size-1)]
    titles, labels, summaries, details = [], [], [], []
    for scene, topic in zip(scenes, topics, strict=True):
        title = _timed_title(scene, topic)
        titles.append(title)
        labels.append(f'{title}（{scene.note}）')
        summaries.append(_lead(topic) + scene.summary)
        details.append(f'{_lead(topic)}{scene.when}に{scene.polite}。{scene.note}からです。'
                       if topic else scene.detail)

    title = f'{scenes[0].plain}時間と理由'
    # Keep adjacent records from the same setting together. A new
    # setting gets its own sentence rather than another nested topic.
    if repeated and not shared:
        times = {}
        for i, scene in enumerate(scenes):
            times.setdefault(scene.when, []).append(i)
        parts = [_same_time([scenes[i] for i in g], [topics[i] for i in g])
                 if len(g) > 1 else summaries[g[0]] for g in times.values()]
        if len(parts) == 1:
            criterion = summaries[0]
            brief = criterion + _same_time(scenes[1:], topics[1:])
            detail = parts[0]
        else:
            criterion = parts[0]
            brief = criterion + ''.join(parts[1:])
            detail = _by_setting(scenes, topics)
    elif shared:
        comparisons = [_shared_purpose([scenes[i] for i in g], [topics[i] for i in g])
                       for g in shared]
        criterion = comparisons[0][0]
        brief = comparisons[0][1]
        detail = comparisons[0][2]
        if len(comparisons) == 2:
            other = scenes[shared[1][0]].note
            also = f'一方、{other}ときは、' + comparisons[1][0]
            brief += also
            detail += also
        for g in groups.values():
            if len(g) == 1:
                brief += summaries[g[0]]
                topic = '勉強' if topics[g[0]] == '学習' else topics[g[0]]
                detail += f'{topic}で{scenes[g[0]].detail}'
    elif topics[0] == topics[1] and topics[1] != topics[2]:
        criterion = captions[0]
        brief = criterion + (summaries[2] if size == 3 else captions[2])
        detail = criterion + ''.join(details[2:])
    else:
        criterion = details[0]
        brief = criterion + captions[1]
        detail = captions[0]
        if size == 4:
            brief += summaries[-1]
            detail += captions[-1]
        else:
            detail += details[-1]
    if (len(title) > 40 or len(criterion) > 160 or max(map(len, labels)) > 80 or max(map(len, captions)) > 160
            or max(len(brief), len(detail)) > 360 or max(map(len, summaries + details)) > 120):
        return
    return {'title': title, 'criterion': criterion, 'description': brief, 'detail': detail,
            'labels': labels, 'titles': titles, 'summaries': summaries, 'details': details,
            'contexts': [['行動の理由', scene.note] for scene in scenes], 'captions': captions}


def _place_detail(scene, topic):
    if not topic:
        return scene.detail
    if topic in ('仕事', '趣味') and scene.plain.startswith(('レポートを', '原稿を', '資料を')):
        return f'{places._caption(scene, topic)}のは、{scene.reason}からです。'
    return f'{_lead(topic)}{scene.place}で{scene.polite}。{scene.reason}からです。'


def _same_place(a, b, left, right):
    if left == right:
        return (f'{_lead(left)}{a.reason}ときも、{b.reason}ときも、'
                f'{a.place}で{a.polite}。')
    if left and right:
        return (f'{a.activity}のは、{_lead(left).rstrip("、")}{a.reason}からで、'
                f'{_lead(right).rstrip("、")}{b.reason}からです。')
    # A missing category is not evidence of a second setting.
    return _lead(left) + a.detail + _lead(right) + b.detail


def _comparable_places(scenes, topics):
    # A complete causal account can explain a choice through circumstances
    # as well as a wish. Never group unrelated facts solely by activity.
    return (all(scenes) and (all(s.wish for s in scenes) or all(t in places._PLACE_TOPICS for t in topics))
            and len({s.plain for s in scenes}) == 1
            and len({places._place_key(s.place) for s in scenes}) == len({s.place for s in scenes}))


def _setting_summary(scene, topic):
    if topic in places._PLACE_TOPICS and topic not in _TOPICS:
        return f'{topic}に関わる場面では、{scene.reason}ので、{scene.place}で{scene.polite}。'
    # Keep the category attached to the activity, especially when the
    # first clause already names a different location.
    if scene.plain.startswith(('資料を', '原稿を', 'レポートを')):
        obj, _, verb = scene.polite.partition('を')
        what = f'学習用の{obj}' if topic == '学習' and obj == '資料' else f'{topic}の{obj}'
        return f'{what}は、{scene.reason}ので、{scene.place}で{verb}。'
    return f'{topic}のときは、{scene.reason}ので、{scene.place}で{scene.polite}。'


def _condition_pair(a, b, left, right):
    """Caption the two endpoints only, even when the body groups them differently."""
    if left not in _TOPICS or right not in _TOPICS:
        return _setting_summary(a, left) + _setting_summary(b, right)
    if left == right:
        if a.place == b.place:
            return _same_place(a, b, left, right)
        if a.reason == b.reason:
            return f'{_lead(left)}{a.place}と{b.place}のどちらで{a.plain}のも、{a.reason}からです。'
        return _setting_summary(a, left) + f'{b.reason}ときは、{b.place}を選びました。'
    if a.place == b.place:
        return _setting_summary(a, left) + f'{right}でも同じ{b.place}を選んだのは、{b.reason}からです。'
    if a.wish and b.wish:
        # Both are aims, not results. This also handles たくなかった.
        return (f'{_lead(left).rstrip("、")}{a.reason.removesuffix("かった")}くて{a.place}を、'
                f'{_lead(right).rstrip("、")}{b.reason.removesuffix("かった")}くて{b.place}を選びました。')
    return _setting_summary(a, left) + f'{right}で{b.place}を選んだのは、{b.reason}からです。'


def _condition_readings(scenes, topics):
    """Plus follows each setting. Premium compares circumstances and aims."""
    entries = list(zip(scenes, topics, strict=True))

    def describe(rows, *, focus=False):
        parts = []
        for topic in dict.fromkeys(t for _, t in rows):
            first, *rest = [s for s, t in rows if t == topic]
            if focus and not parts:
                parts.append(_place_detail(first, topic))
            else:
                parts.append(_setting_summary(first, topic))
            while rest:
                a = rest.pop(0)
                if rest:
                    b = rest.pop(0)
                    if a.place == b.place:
                        parts.append(_same_place(a, b, None, None))
                    elif a.reason == b.reason:
                        parts.append(f'{a.reason}ときには、{a.place}と{b.place}の両方で{a.polite}。')
                    else:
                        parts.append(f'{a.reason}ときは{a.place}を、{b.reason}ときは{b.place}を選びました。')
                elif first.place == a.place:
                    parts.append(f'{a.reason}ときにも、同じ{a.place}を選びました。')
                else:
                    parts.append(f'{a.reason}ときに選んだのは、{a.place}でした。')
        return ''.join(parts)

    brief = describe(entries)
    conditions = [(s, t) for s, t in entries if not s.wish]
    wishes = [(s, t) for s, t in entries if s.wish]
    detail = describe(conditions, focus=True)
    while len(wishes) > 1:
        (a, left), (b, right), *wishes = wishes
        detail += _condition_pair(a, b, left, right)
    if wishes:
        (s, topic), = wishes
        lead = '' if all(t == topic for t in topics) else _lead(topic)
        detail += f'{lead}{s.reason}ときには、{s.place}を選びました。'
    return brief, detail


def compare_places(texts, topics):
    """No place is inferred from a category or from a neighbouring entry."""
    if 5 <= len(texts) <= 8:
        from .activity_place_groups import comparison
        return comparison(texts, topics)
    scenes = [places.read(text) for text in texts]
    count = len(scenes)
    if (not 3 <= count <= 4 or count != len(topics)
            or not _comparable_places(scenes, topics)):
        return
    reasons = [places._reason_key(s.reason) for s in scenes]
    if len(set(reasons)) != count:
        # The same wish can explain two places across distinct, explicit settings.
        # Do not use a missing setting or a repeat in one setting as a contrast.
        for reason in set(reasons):
            labels = [t for r, t in zip(reasons, topics, strict=True) if r == reason]
            if len(labels) > 1 and (not all(labels) or len(set(labels)) != len(labels)):
                return
    if len(set(reasons)) != count or not all(s.wish for s in scenes):
        from .activity_place_groups import comparison
        return comparison(texts, topics)
    titles = [places._caption(s, t) for s, t in zip(scenes, topics, strict=True)]
    labels = [f'{s.reason}ので、{title}' for s, title in zip(scenes, titles, strict=True)]
    summaries = [f'{_lead(t)}{s.reason}ので、{s.place}で{s.polite}。'
                 for s, t in zip(scenes, topics, strict=True)]
    details = [_place_detail(s, t) for s, t in zip(scenes, topics, strict=True)]

    def contrast(i, j):
        a, b = scenes[i], scenes[j]
        if a.place == b.place:
            return _same_place(a, b, topics[i], topics[j])
        if topics[i] != topics[j]:
            return summaries[i] + summaries[j]
        return (f'{_lead(topics[i])}{a.reason}ときは{a.place}で、'
                f'{b.reason}ときは{b.place}で{b.polite}。')

    captions = [contrast(i, i+1) for i in range(count-1)]
    locations = [s.place for s in scenes]
    repeated = list(dict.fromkeys(p for p in locations if locations.count(p) > 1))

    def paragraphs(indices):
        # Text may group non-adjacent accounts. Graph edges always explain
        # exactly their original two endpoints, in the recorded order.
        parts = []
        while indices:
            i = indices.pop(0)
            if indices and (locations[i] == locations[indices[0]] or topics[i] == topics[indices[0]]):
                parts.append(contrast(i, indices.pop(0)))
            else:
                parts.append(summaries[i])
        return parts

    order = list(range(count))
    if repeated:
        order = [i for place in repeated for i in order if locations[i] == place] + [
            i for i in order if locations[i] not in repeated]
        # Disambiguate the displayed points without altering the saved
        # captions used to re-establish continuity with older comparisons.
        titles = [f'{t}（{s.reason}）' if titles.count(t) > 1 else t
                  for s, t in zip(scenes, titles, strict=True)]
    parts = paragraphs(order)
    title = f'{scenes[0].plain}場所と理由'
    brief = ''.join(parts)
    criterion = parts[0]
    if repeated:
        # Show the reason for returning to the same place alongside the
        # other choices within each topic. No inference of habit or success.
        by_topic = [i for t in dict.fromkeys(topics) for i in range(count) if topics[i] == t]
        focus = f'{repeated[0]}を選んだ理由は、場面によって違っていました。'
        if len(repeated) == 2:
            focus = f'{repeated[0]}を選んだときも、{repeated[1]}を選んだときも、理由は一つではありませんでした。'
        detail = focus + ''.join(paragraphs(by_topic))
    else:
        detail = f'{scenes[0].plain}場所は、そのとき何をしたいかによって違っていました。' + brief
    if (len(title) > 40 or max(map(len, labels + titles)) > 80 or max(map(len, captions)) > 160
            or len(criterion) > 160 or max(len(brief), len(detail)) > 360 or max(map(len, summaries + details)) > 120):
        return
    return dict(title=title, criterion=criterion, description=brief, detail=detail,
                titles=titles, labels=labels, summaries=summaries, details=details,
                contexts=[['選んだ理由', s.reason] for s in scenes], captions=captions)


def _saved_series(axis, nodes, edge):
    if any(node.get('evidence_badge_count') != 1 for node in nodes):
        if edge == places.PLACE_EDGE:
            from .activity_place_groups import reconstruct
            return next((series for series, _, _ in reconstruct(nodes)
                         if all(series[k] == axis.get(k) for k in ('title', 'criterion', 'description'))), None)
        return
    texts = [node['explanation'] for node in nodes]
    if edge == MEDIA_SERIES_EDGE:
        return saved_series(texts, [node['title'] for node in nodes])
    by_place = edge == places.PLACE_EDGE
    topics = []
    for node in nodes:
        scene = (places.read if by_place else _read)(node['explanation'])
        if not scene:
            return
        title, reason = (places._caption, scene.reason) if by_place else (_timed_title, scene.note)
        labels = {f'{reason}ので、{title(scene, t)}' if by_place else f'{title(scene, t)}（{reason}）': t
                  for t in (places._PLACE_TOPICS if by_place else _TIME_TOPICS)}
        topics.append(labels.get(node['title']))
    if not by_place:
        return compare(texts, topics)
    series = compare_places(texts, topics)
    if series and (view := places.focused_places([places.read(t) for t in texts], topics)):
        series.update(view)
    return series


def project(axis, section, nodes, links, tier):
    """Rebuild the complete comparison from the originals before any decoration."""
    if (len(links) != len(nodes)-1 or any(node.get('node_kind') != 'CHOICE_OUTPUT'
            or node.get('perspective') != 'SELF' or node['context'] or node['unknowns']
            or node['summary'] != node['title'] for node in nodes)):
        return
    if not links or links[0]['label'] not in (TIME_EDGE, places.PLACE_EDGE, MEDIA_SERIES_EDGE):
        return
    edge = links[0]['label']
    series = _saved_series(axis, nodes, edge)
    if (not series or series['labels'] != [node['title'] for node in nodes]
            or any(series[key] != axis.get(key) for key in ('title', 'criterion', 'description'))):
        return
    for i, link in enumerate(links):
        if (link['relation_kind'] != 'CONTEXT_CONTRAST' or link['label'] != edge
                or link['from_ref'] != nodes[i]['node_ref'] or link['to_ref'] != nodes[i+1]['node_ref']
                or link['explanation'] != series['captions'][i]):
            return
    if tier == 'premium':
        section['description'] = series.get('premium_reading', series['detail'])
    elif tier == 'plus' and 'plus_reading' in series:
        section['description'] = series['plus_reading']
    if 'reading_captions' in series:
        for link, caption in zip(links, series['reading_captions'], strict=True):
            link['explanation'] = caption
    for i, node in enumerate(nodes):
        node['title'] = series['titles'][i]
        node['summary'] = series['details' if tier == 'premium' else 'summaries'][i]
        if tier == 'premium':
            node['context'] = series['contexts'][i]


def previous_anchors(axis, proof, current, nodes):
    """Recognize an old two-scene comparison only after proving both fields again."""
    from . import activity_media as media
    from .activity_times import saved_comparison

    if (axis.get('scope') != 'across_records' or len(proof['records']) != 2
            or len(proof['contrasts']) != 1):
        return proof
    for fresh in current:
        if (not set(proof['records']) < set(fresh['records'])
                or proof['contrasts'][0] not in fresh['contrasts']):
            continue
        prior = [n for n in nodes if len(n['record_refs']) == 1 and n['record_refs'][0] in proof['records']]
        if len(prior) < 2 and len(fresh['records']) == 4 and any(len(n['record_refs']) == 2 for n in nodes):
            from .activity_place_groups import first_accounts
            prior = [n for n in first_accounts(nodes, fresh) if n['record_refs'][0] in proof['records']]
        if (len(prior) != 2 or sorted(n['record_refs'][0] for n in prior) != proof['records']
                or sorted(r['evidence_id'] for n in prior for r in n['evidence_refs']) != proof['roots']):
            continue
        labels = [n['title'] for n in prior]
        texts = [n['explanation'] for n in prior]
        old = (saved_comparison(texts, labels) or places.saved_comparison(texts, labels)
               or media.saved_comparison(texts, labels))
        if (old and old['labels'] == labels and all(old[k] == axis.get(k)
                                                    for k in ('title', 'criterion', 'description'))):
            if proof['factor'] != fresh['factor']:
                # A two-record heading can name the shared place or tool.
                # Reconstruct that pair before widening its heading.
                from .semantic_admission import _primary_structure_text_key
                if old['edge'] == places.PLACE_EDGE and (scene := places.read(texts[0])):
                    heading = f'{scene.plain}場所と理由'
                elif old['edge'] in media.MEDIA_EDGES and (use := media._read(texts[0])):
                    heading = media.series_title(use)
                else:
                    continue
                if (proof['factor'] != _primary_structure_text_key(old['title'])
                        or fresh['factor'] != _primary_structure_text_key(heading)):
                    continue
            # This temporary comparison key never replaces a stored proof.
            return dict(proof, factor=fresh['factor'], roots=proof['contrasts'][0]['roots'])
    return proof
