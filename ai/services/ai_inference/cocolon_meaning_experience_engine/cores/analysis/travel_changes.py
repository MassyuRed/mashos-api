"""Distinguish an intended trip from the actual journey and its stated reason."""
from collections import defaultdict
from dataclasses import dataclass
import re

from .activity_places import _ME, _PLACE_TOPICS, _series_topic, source_entries


TRAVEL_EDGE = '移動手段を変えた理由と実際の移動'
REASON = '移動手段を変えた理由'
_OPEN_PLAN = re.compile(r'(?:予定|つもり)(?:だった|でした)(?:が|けど|けれども?)、?$')
_ACCOUNT = re.compile(
    r'(?P<plan>[^。、]{2,34})(?P<kind>予定|つもり)(?:だった|でした)(?:が|けど|けれども?)、?'
    r'(?P<why>[^。、]{2,32})(?:ので|ため|から)、?(?P<actual>[^。、]{2,36})')
_DESTINATION = (r'(?:家|自宅|実家|駅|駅前|最寄り駅|会社|職場|勤務先|学校|大学|塾|図書館|市役所|病院|'
                r'空港|会場|会議場|劇場|美術館|映画館|体育館|公園|スーパー|店|駅ビル|郵便局|目的地|[一-鿿]{1,6}駅)')
# A bare sequence of kanji before 駅 can be a date, not a station.
_DATE = re.compile(r'(?:一昨日|昨日|今日|明後日|明日|今朝|昨晩|今晩|翌朝|翌日|先週|今週|来週|先月|今月|来月|今度|次回|当日|夕方|今夜|[朝昼夜]駅)')
_MODE = r'(?:自転車|車|自家用車|バイク|バス|路線バス|電車|地下鉄|新幹線|タクシー|徒歩)'
_ROUTE = re.compile(
    rf'(?:(?P<first>{_DESTINATION})(?:に|へ|まで))?'
    rf'(?:(?P<mode>{_MODE})で|(?P<foot>歩いて))?'
    rf'(?:(?P<last>{_DESTINATION})(?:に|へ|まで))?'
    r'(?P<verb>行く|行った|行きました|帰る|帰った|帰りました|歩く|歩いた|歩きました|向かう|向かった|向かいました)')
_GROUND = re.compile(
    r'(?:雨|雪)が(?:降っていた|降り始めた|降り出した|強かった)|(?:風|雨風)が強かった'
    r'|(?:荷物が(?:多かった|重かった)|時間が(?:なかった|足りなかった)|道が(?:混んでいた|凍っていた))'
    r'|(?:足|膝|腰)が痛かった|疲れていた|(?:暑かった|寒かった|暗くなった)'
    r'|(?:タイヤが)?パンクしていた|タイヤがパンクした'
    rf'|(?P<mode>{_MODE})が(?:遅れていた|止まっていた|来なかった|運休していた|混んでいた|故障した|壊れていた|使えなかった)')
_VERBS = (
    ('行く', '行った', '行きました'), ('帰る', '帰った', '帰りました'),
    ('歩く', '歩いた', '歩きました'), ('向かう', '向かった', '向かいました'),
)


def _mode(name):
    return {'路線バス': 'バス', '自家用車': '車'}.get(name, name)


@dataclass(frozen=True)
class _Trip:
    mode: str
    destination: str
    returning: bool
    plain: str
    polite: str


def _trip(text, *, planned):
    match = _ROUTE.fullmatch(text)
    if not match or match['first'] and match['last']:
        return
    destination = match['first'] or match['last'] or ''
    if _DATE.match(destination):
        return
    for future, past, polite in _VERBS:
        if match['verb'] not in ((future,) if planned else (past, polite)):
            continue
        if future == '歩く':
            if match['mode'] or match['foot'] or not destination:
                return
            mode = '徒歩'
        elif not (mode := match['mode'] or ('徒歩' if match['foot'] else '')):
            return
        stem = text[:match.start('verb')]
        return _Trip(_mode(mode), destination, future == '帰る', text if planned else stem + past, stem + polite)


@dataclass(frozen=True)
class _Change:
    intended: _Trip
    kind: str
    reason: str
    actual: _Trip

    @property
    def plan(self):
        return self.intended.plain + self.kind

    @property
    def destination(self):
        return self.actual.destination or self.intended.destination

    @property
    def label(self):
        return f'{self.plan}だったが、{self.reason}ので、{self.actual.plain}'

    @property
    def detail(self):
        return f'{self.plan}でした。{self.actual.plain}のは、{self.reason}からです。'

    @property
    def account(self):
        return f'{self.reason}ので、{self.actual.polite}。'


def read(text):
    if len(text) > 116:
        return
    body = _ME.sub('', text.removesuffix('。'), count=1)
    source = _ACCOUNT.fullmatch(body)
    if not source or not (ground := _GROUND.fullmatch(source['why'])):
        return
    intended = _trip(source['plan'], planned=True)
    actual = _trip(_ME.sub('', source['actual'], count=1), planned=False)
    if (not intended or not actual or intended.mode == actual.mode or intended.returning != actual.returning
            or intended.destination and actual.destination and intended.destination != actual.destination
            or ground['mode'] and _mode(ground['mode']) != intended.mode):
        return
    change = _Change(intended, source['kind'], source['why'], actual)
    if len(change.label) <= 80:
        return change


def _heading(scene):
    if scene.actual.returning:
        return (scene.destination + 'への' if scene.destination else '') + '帰りの移動手段'
    return (scene.destination + 'までの' if scene.destination else '') + '移動手段とその理由'


def _single(scene, *, name_action=False):
    criterion = f'{scene.plan}でしたが、{scene.actual.polite}。'
    title = scene.actual.plain + '理由' if name_action else _heading(scene)
    return dict(title=title, criterion=criterion, description=criterion + f'{scene.reason}からです。')


def verified_change(axis, node):
    if (node['node_kind'] != 'CHOICE_OUTPUT' or node['perspective'] != 'SELF' or node['context']
            or node['unknowns'] or not node['evidence_badge_count']):
        return
    scene = read(node['explanation'])
    if (scene and scene.label == node['title']
            and any(all(axis[key] == value for key, value in _single(scene, name_action=named).items())
                    for named in (False, True))):
        return scene


def comparison(explanations):
    if len(explanations) != 2:
        return
    a, b = map(read, explanations)
    if (not a or not b or a.plan != b.plan or a.destination != b.destination
            or not a.destination and not a.actual.returning or a.actual.mode == b.actual.mode
            or a.reason == b.reason):
        return
    criterion = f'どちらも{a.plan}でした。'
    brief = criterion + a.account + 'もう一方では、' + b.account
    detail = criterion + f'{a.actual.plain}のは、{a.reason}からです。{b.actual.plain}のは、{b.reason}からです。'
    if len(brief) <= 160:
        return dict(title=_heading(a), edge=TRAVEL_EDGE, criterion=criterion, description=brief, detail=detail,
                    labels=[a.label, b.label], contexts=[[REASON, a.reason], [REASON, b.reason]],
                    flow_summaries=[a.detail, b.detail])


def _actual(scene):
    mode = scene.actual.mode
    if mode == '徒歩':
        return '歩いた', '歩きました'
    if mode in ('自転車', 'バイク', '車'):
        return f'{mode}で移動した', f'{mode}で移動しました'
    return f'{mode}に乗った', f'{mode}に乗りました'


def _with_settings(pair, scenes, topics):
    # Don't turn a category into a destination or a reason. Both trips
    # must already have a complete plan, a reason and a completed action.
    a, b = scenes
    if (not all(topics) or not a or not b or not a.destination
            or a.destination != b.destination or a.plan != b.plan or a.reason == b.reason):
        return pair
    shared = topics[0] == topics[1]
    action = '帰り方' if a.actual.returning else '行き方'
    title = (topics[0] + 'の外出で、' if shared else '') + f'{a.destination}までの{action}を変えた理由'
    labels, captions, summaries, details = [], [], [], []
    for scene, topic in zip(scenes, topics, strict=True):
        plain, polite = _actual(scene)
        timing = 'の帰りに' if scene.actual.returning else 'で出かけたとき、'
        caption = f'{topic}{timing}{scene.destination}まで{plain}'
        captions.append(caption)
        labels.append(f'{caption}のは、{scene.reason}から')
        summaries.append(f'{scene.reason}ので、{polite}。')
        details.append(f'{scene.plan}でした。{plain}のは、{scene.reason}からです。')
    first, second = ('', '別のときは、') if shared else tuple(t + 'のときは、' for t in topics)
    criterion = f'どちらも{a.plan}でした。'
    brief = criterion + first + summaries[0] + second + summaries[1]
    if a.actual.mode == b.actual.mode:
        # The same choice for distinct reasons needs two distinct captions.
        if shared:
            captions = labels
        detail = (f'{a.plan}を変えて{_actual(a)[0]}理由は、そのときによって違いました。'
                  f'{first or "一度は、"}{a.reason}からです。{second}{b.reason}からです。')
    elif shared and all(_actual(item)[0].endswith('に乗った') for item in scenes):
        # Both actions can share a verb, but their respective reasons cannot.
        detail = (f'{a.reason}ときは{a.actual.mode}に、{b.reason}ときは{b.actual.mode}に乗りました。'
                  f'もともとは、どちらも{a.plan}でした。')
    else:
        detail = criterion + first + _actual(a)[0] + f'のは、{a.reason}からです。' + second + summaries[1]
    if max(map(len, labels)) > 80 or max(map(len, details)) > 120 or len(brief) > 160:
        return pair
    return dict(title=title, edge=TRAVEL_EDGE, criterion=criterion, description=brief, detail=detail,
                labels=labels, contexts=[[REASON, a.reason], [REASON, b.reason]],
                choice_titles=captions, choice_summaries=summaries, flow_titles=captions, flow_summaries=details)


def saved_comparison(explanations, labels):
    pair = comparison(explanations)
    if (pair and pair['labels'] == labels) or len(explanations) != 2:
        return pair
    topics = [next((t for t in _PLACE_TOPICS if label.startswith((t + 'で出かけたとき、', t + 'の帰りに'))), None) for label in labels]
    return _with_settings(pair, [read(text) for text in explanations], topics)


def has_change(material):
    return any(source_entries(material, read, open_plan=_OPEN_PLAN))


def _covered(items, origins):
    # Two PLAN units can expand to the same full original. The second
    # citation is not a second trip. An independently annotated plan can
    # cover only the initial intention, never the completed action.
    for field in items:
        allowed = {'RECORDED'}
        if field['field_path'] == 'memo' and len(items) == 2 and _OPEN_PLAN.search(field['text']):
            allowed.add('DECIDED_PLAN')
        sources = origins.get(field['field'])
        if not sources or any(mode not in allowed or quote != field['text'] for mode, quote in sources):
            return False
    return True


def _structure(entries, visible, connection=None, *, labels=None):
    from .semantic_admission import _primary_structure_text_key

    labels = labels or [s.label for _, _, _, s in entries]
    scenes = [([dict(field=f['field'], quote=f['text']) for f in items], label, text)
              for (_, items, text, _), label in zip(entries, labels, strict=True)]
    scope = 'across_records' if connection else 'in_this_record'
    same_mode = bool(connection) and entries[0][3].actual.mode == entries[1][3].actual.mode
    return dict(visible=dict(visible, scope=scope, node_refs=[]), scenes=scenes, connection=connection,
                comparison=bool(connection) and not same_mode, shared_action=same_mode,
                paired_summary=bool(connection), travel_changes=True,
                factor=_primary_structure_text_key(visible['title']))


def _pair(material, entries, *, grouped=False):
    pair = comparison([e[2] for e in entries])
    topics = [_series_topic(material, e[0]) for e in entries]
    if grouped or topics[0] != topics[1] or not pair:
        pair = _with_settings(pair, [e[3] for e in entries], topics)
    if pair and (not grouped or 'choice_titles' in pair):
        visible = {key: pair[key] for key in ('title', 'criterion', 'description')}
        return _structure(entries, visible, ('CONTEXT_CONTRAST', TRAVEL_EDGE), labels=pair['labels'])


def structures(material, origins, occupied):
    grouped = defaultdict(list)
    for record, items, text, scene in source_entries(material, read, open_plan=_OPEN_PLAN):
        grouped[scene.destination, scene.actual.returning].append((record, items, text, scene))
    for entries in grouped.values():
        if len(entries) > 4 or any(record in occupied or not _covered(items, origins)
                                   for record, items, _, _ in entries):
            continue
        if len(entries) == 4:
            # All four records must be assigned by the selected context.
            # Never pair the first two or infer a setting for a remaining trip.
            settings = defaultdict(list)
            for entry in entries:
                settings[_series_topic(material, entry[0])].append(entry)
            if None not in settings and len(settings) == 2 and all(len(group) == 2 for group in settings.values()):
                pairs = [_pair(material, group, grouped=True) for group in settings.values()]
                if all(pairs):
                    yield from pairs
        elif len(entries) == 1:
            yield _structure(entries, _single(entries[0][3]))
        elif len(entries) == 2 and (pair := _pair(material, entries)):
            yield pair
        elif len({entry[3].actual.mode for entry in entries}) == len(entries):
            # Preserve independently verified changes without manufacturing
            # a common plan or selecting just two of three outcomes.
            for entry in entries:
                yield _structure([entry], _single(entry[3], name_action=True))
