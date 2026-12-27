"""Compare three or four complete accounts without sampling the history."""
from .activity_media import _TOPICS
from .activity_times import TIME_EDGE, _read, _time_key, _timed_title


def _lead(topic):
    if topic == '学習':
        topic = '勉強'
    return f'{topic}では、' if topic else ''


def _contrast(first, other, left, right):
    # These are alternative settings, not events in a causal sequence.
    lead = _lead(left)
    if left != right:
        return lead + first.summary + _lead(right) + other.summary
    return (f'{lead}{first.note}ときは{first.when}に、'
            f'{other.note}ときは{other.when}に{other.polite}。')


def compare(texts, topics):
    if not 3 <= len(texts) <= 4 or len(topics) != len(texts):
        return
    scenes = [_read(text) for text in texts]
    if (not all(s and s.purpose for s in scenes)
            or len({s.plain for s in scenes}) != 1
            or len({_time_key(s.when) for s in scenes}) != len(scenes)
            or len({s.note for s in scenes}) != len(scenes)):
        return
    size = len(scenes)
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
    if topics[0] == topics[1] and topics[1] != topics[2]:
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
    if (len(title) > 40 or max(map(len, labels)) > 80 or max(map(len, captions)) > 160
            or max(len(brief), len(detail)) > 360 or max(map(len, summaries + details)) > 120):
        return
    return {'title': title, 'criterion': criterion, 'description': brief, 'detail': detail,
            'labels': labels, 'titles': titles, 'summaries': summaries, 'details': details,
            'contexts': [['行動の理由', scene.note] for scene in scenes], 'captions': captions}


def project(axis, section, nodes, links, tier):
    """Rebuild the complete comparison from the originals before any decoration."""
    if (len(links) != len(nodes)-1 or any(node.get('node_kind') != 'CHOICE_OUTPUT'
            or node.get('perspective') != 'SELF' or node['context'] or node['unknowns']
            or node.get('evidence_badge_count') != 1 or node['summary'] != node['title'] for node in nodes)):
        return
    texts = [node['explanation'] for node in nodes]
    topics = []
    for node in nodes:
        scene = _read(node['explanation'])
        if not scene:
            return
        topics.append(next((t for t in _TOPICS
                            if node['title'] == f'{_timed_title(scene, t)}（{scene.note}）'), None))
    series = compare(texts, topics)
    if (not series or series['labels'] != [node['title'] for node in nodes]
            or any(series[key] != axis.get(key) for key in ('title', 'criterion', 'description'))):
        return
    for i, link in enumerate(links):
        if (link['relation_kind'] != 'CONTEXT_CONTRAST' or link['label'] != TIME_EDGE
                or link['from_ref'] != nodes[i]['node_ref'] or link['to_ref'] != nodes[i+1]['node_ref']
                or link['explanation'] != series['captions'][i]):
            return
    if tier == 'premium':
        section['description'] = series['detail']
    for i, node in enumerate(nodes):
        node['title'] = series['titles'][i]
        node['summary'] = series['details' if tier == 'premium' else 'summaries'][i]
        if tier == 'premium':
            node['context'] = series['contexts'][i]


def previous_anchors(axis, proof, current, nodes):
    """Recognize an old two-scene comparison only after proving both fields again."""
    from .activity_times import saved_comparison

    if (axis.get('scope') != 'across_records' or len(proof['records']) != 2
            or len(proof['roots']) <= 2 or len(proof['contrasts']) != 1):
        return proof
    for fresh in current:
        if (proof['factor'] != fresh['factor'] or not set(proof['records']) < set(fresh['records'])
                or proof['contrasts'][0] not in fresh['contrasts']):
            continue
        prior = [n for n in nodes if len(n['record_refs']) == 1 and n['record_refs'][0] in proof['records']]
        if (len(prior) != 2 or sorted(n['record_refs'][0] for n in prior) != proof['records']
                or sorted(r['evidence_id'] for n in prior for r in n['evidence_refs']) != proof['roots']):
            continue
        labels = [n['title'] for n in prior]
        old = saved_comparison([n['explanation'] for n in prior], labels)
        if (old and old['labels'] == labels and all(old[k] == axis.get(k)
                                                    for k in ('title', 'criterion', 'description'))):
            # This temporary comparison key never replaces a stored proof.
            return dict(proof, roots=proof['contrasts'][0]['roots'])
    return proof
