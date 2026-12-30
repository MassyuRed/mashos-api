"""Distinguish an intended trip from the actual journey and its stated reason."""
from collections import defaultdict
from dataclasses import dataclass
import re

from .activity_places import _ME, _PLACE_TOPICS, _series_topic, source_entries


TRAVEL_EDGE = '移動手段を変えた理由と実際の移動'
REASON = '移動手段を変えた理由'
_OPEN_PLAN = re.compile(r'(?:予定|つもり)(?:だった|でした)(?:が|けど|けれども?)、?$')
_PLAN = r'(?P<plan>[^。、]{2,34})(?P<kind>予定|つもり)(?:だった|でした)(?:が|けど|けれども?)、?'
_DESTINATION = (r'(?:家|自宅|実家|駅|駅前|最寄り駅|会社|職場|勤務先|学校|大学|塾|図書館|市役所|病院|'
                r'空港|会場|会議場|劇場|美術館|映画館|体育館|公園|スーパー|店|駅ビル|郵便局|目的地|[一-鿿]{1,6}駅)')
# Only a stated revision can reconcile two different starting points.
# Keep the changed departure separate from the reason for using a vehicle.
_PLAN += (rf'(?:(?:出発地|出発場所)を(?:(?P<old>{_DESTINATION})から)?'
          rf'(?P<new>{_DESTINATION})(?:に|へ)(?:変え|変更し)(?:て?、?|(?:た|ました)。))?')
# A change and a stated reason can share a sentence or occupy two
# complete sentences. A following circumstance alone is not a reason.
_AFTER = re.compile(
    _PLAN + r'(?P<actual>[^。、]{2,36})(?:。(?:理由は、?)?|(?:のは|理由は)、?)'
    r'(?P<why>[^。、]{2,32})から(?:だ|です)?')
_ACCOUNT = re.compile(
    _PLAN + r'(?P<why>[^。、]{2,32}?)(?:ので|ため|から)、?(?P<actual>[^。、]{2,36})')
# A bare sequence of kanji before 駅 can be a date, not a station.
_DATE = re.compile(r'(?:一昨日|昨日|今日|明後日|明日|今朝|昨晩|今晩|翌朝|翌日|先週|今週|来週|先月|今月|来月|今度|次回|当日|夕方|今夜|[朝昼夜]駅)')
_MODE = r'(?:自転車|車|自家用車|バイク|バス|路線バス|電車|地下鉄|新幹線|タクシー|徒歩)'
_ROUTE = re.compile(
    rf'(?:(?P<origin>{_DESTINATION})から)?'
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
    origin: str


def _trip(text, *, planned):
    if not planned:
        # This is a reading of the completed journey only. Keep the
        # original text for citations and retain every other qualifier.
        text = re.sub(r'(路線バス|バス|電車|地下鉄|新幹線|タクシー)に乗って', r'\1で', text, count=1)
    match = _ROUTE.fullmatch(text)
    if not match or match['first'] and match['last']:
        return
    destination = match['first'] or match['last'] or ''
    origin = match['origin'] or ''
    if _DATE.match(destination) or _DATE.match(origin) or origin and (not destination or origin == destination):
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
        return _Trip(_mode(mode), destination, future == '帰る', text if planned else stem + past, stem + polite, origin)


@dataclass(frozen=True)
class _Change:
    intended: _Trip
    kind: str
    reason: str
    actual: _Trip
    reason_follows: bool
    revised_origin: str = ''

    @property
    def revised_plan(self):
        if self.revised_origin:
            return f'{self.plan}でしたが、出発地を{self.revised_origin}に変更しました。'
        return self.plan + 'でした。'

    @property
    def plan(self):
        return self.intended.plain + self.kind

    @property
    def destination(self):
        return self.actual.destination or self.intended.destination

    @property
    def route(self):
        origin = self.revised_origin or self.intended.origin
        return (origin + 'から' if origin else '') + self.destination

    @property
    def label(self):
        revision = f'出発地を{self.revised_origin}に変更し、' if self.revised_origin else ''
        return f'{self.plan}だったが、{revision}{self.reason}ので、{self.actual.plain}'

    @property
    def detail(self):
        return self.revised_plan + f'{self.actual.plain}のは、{self.reason}からです。'

    @property
    def account(self):
        return f'{self.reason}ので、{self.actual.polite}。'


def read(text):
    if len(text) > 116:
        return
    body = _ME.sub('', text.removesuffix('。'), count=1)
    source = _ACCOUNT.fullmatch(body) or _AFTER.fullmatch(body)
    if not source or not (ground := _GROUND.fullmatch(source['why'])):
        return
    intended = _trip(source['plan'], planned=True)
    actual = _trip(_ME.sub('', source['actual'], count=1), planned=False)
    revised = source['new'] or ''
    if (not intended or not actual or intended.mode == actual.mode or intended.returning != actual.returning
            or revised and (not intended.origin or _DATE.match(revised)
                            or revised in (intended.origin, intended.destination)
                            or source['old'] and source['old'] != intended.origin)
            or actual.origin and actual.origin != (revised or intended.origin)
            or intended.destination and actual.destination and intended.destination != actual.destination
            or ground['mode'] and _mode(ground['mode']) != intended.mode):
        return
    change = _Change(intended, source['kind'], source['why'], actual, source.re is _AFTER, revised)
    if len(change.label) <= 80:
        return change


def _heading(scene):
    if scene.revised_origin:
        direction = '帰り方' if scene.actual.returning else '行き方'
        return f'出発地を{scene.revised_origin}に変えたときの{scene.destination}への{direction}'
    if scene.actual.returning:
        return (scene.route + 'への' if scene.destination else '') + '帰りの移動手段'
    return (scene.route + 'までの' if scene.destination else '') + '移動手段とその理由'


def _single(scene, *, name_action=False, topic=None):
    if scene.revised_origin:
        return {'title': _heading(scene), 'criterion': scene.revised_plan, 'description': scene.revised_plan + scene.account}
    criterion = f'{scene.plan}でしたが、{scene.actual.polite}。'
    title = scene.actual.plain + '理由' if name_action else _heading(scene)
    if topic:
        title = topic + 'の外出で、' + title
    return dict(title=title, criterion=criterion, description=criterion + f'{scene.reason}からです。')


def verified_change(axis, node):
    if (node['node_kind'] != 'CHOICE_OUTPUT' or node['perspective'] != 'SELF' or node['context']
            or node['unknowns'] or not node['evidence_badge_count']):
        return
    scene = read(node['explanation'])
    if not scene:
        return
    topic = next((t for t in _PLACE_TOPICS if node['title'] == t + 'で出かけたとき、' + scene.label), None)
    if (not topic or scene.revised_origin) and scene.label != node['title']:
        return
    if any(all(axis[key] == value for key, value in _single(scene, name_action=named, topic=topic).items())
           for named in (False, True)):
        return scene


def _same_plan(a, b):
    if a.revised_origin or b.revised_origin:
        return False
    if a.plan == b.plan:
        return True
    # Word order and まで/へ/に do not change an explicit destination.
    # Never fill a missing destination from the other diary entry.
    x, y = a.intended, b.intended
    return bool(x.destination and x.destination == y.destination and x.origin == y.origin and x.mode == y.mode
                and x.returning == y.returning and a.kind == b.kind
                and x.plain.endswith('向かう') == y.plain.endswith('向かう'))


def comparison(explanations):
    if len(explanations) != 2:
        return
    a, b = map(read, explanations)
    if (not a or not b or not _same_plan(a, b) or a.destination != b.destination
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
            or a.destination != b.destination or not _same_plan(a, b) or a.reason == b.reason):
        return pair
    shared = topics[0] == topics[1]
    action = '帰り方' if a.actual.returning else '行き方'
    title = (topics[0] + 'の外出で、' if shared else '') + f'{a.route}までの{action}を変えた理由'
    labels, captions, summaries, details = [], [], [], []
    for scene, topic in zip(scenes, topics, strict=True):
        plain, polite = _actual(scene)
        timing = 'の帰りに' if scene.actual.returning else 'で出かけたとき、'
        caption = f'{topic}{timing}{scene.route}まで{plain}'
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
        timing = 'の帰りに' if a.actual.returning else 'で出かけた日に'
        where = '' if shared else topics[0] + timing
        detail = criterion + where + _actual(a)[0] + f'のは、{a.reason}からです。' + second + summaries[1]
    if shared and any(item.reason_follows for item in scenes):
        # These explanations were written after the action. Contrast the
        # two conditions without suggesting that the person always reacts
        # this way, or that their category itself caused the switch.
        brief = (criterion + f'{a.reason}ときは{_actual(a)[1]}。'
                 f'{b.reason}ときは、' + ('同じように' if a.actual.mode == b.actual.mode else '') + _actual(b)[1] + '。')
        if a.actual.mode == b.actual.mode:
            detail = (f'{a.plan}でしたが、二度とも{_actual(a)[1]}。'
                      f'一度は{a.reason}から、もう一度は{b.reason}からです。')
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
        if not sources or any(mode not in allowed for mode, _ in sources):
            return False
        if all(quote == field['text'] for _, quote in sources):
            continue
        if '。' not in field['text'].removesuffix('。'):
            return False
        # Both the change and its explanation must be covered in this
        # original field. Never borrow a second sentence from another day.
        parts = set(field['text'].removesuffix('。').split('。'))
        cited = {quote.removesuffix('。') for _, quote in sources}
        if not parts <= cited <= parts | {field['text'].removesuffix('。')}:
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
    pair = _with_settings(pair, [e[3] for e in entries], topics)
    if pair and (not grouped or 'choice_titles' in pair):
        visible = {key: pair[key] for key in ('title', 'criterion', 'description')}
        return _structure(entries, visible, ('CONTEXT_CONTRAST', TRAVEL_EDGE), labels=pair['labels'])


def _by_setting(material, entries):
    # Only compare the two journeys in one setting. An unpaired setting
    # remains a single account. It cannot establish another pattern.
    settings = defaultdict(list)
    for entry in entries:
        settings[_series_topic(material, entry[0])].append(entry)
    if None in settings or not 2 <= len(settings) <= 3 or any(len(group) > 2 for group in settings.values()):
        return
    singles = len(settings) * 2 - len(entries)
    if singles and (singles != 1 or len(material.get('records', ())) != len(entries)):
        return
    results = []
    for topic, group in settings.items():
        if len(group) == 2:
            if not (pair := _pair(material, group, grouped=True)):
                return
            results.append(pair)
        else:
            scene = group[0][3]
            label = topic + 'で出かけたとき、' + scene.label
            if len(label) > 80:
                return
            results.append(_structure(group, _single(scene, topic=topic), labels=[label]))
    # Duplicate sections would be silently dropped by the three-axis view.
    if len({result['visible']['description'] for result in results}) == len(results):
        return results


def structures(material, origins, occupied):
    grouped = defaultdict(list)
    for record, items, text, scene in source_entries(material, read, open_plan=_OPEN_PLAN):
        # A changed starting point is not another journey along the planned
        # route. Retain it independently, without borrowing either endpoint.
        if scene.revised_origin:
            if record not in occupied and _covered(items, origins):
                yield _structure([(record, items, text, scene)], _single(scene))
            continue
        grouped[scene.intended.origin, scene.destination, scene.actual.returning].append((record, items, text, scene))
    for entries in grouped.values():
        if len(entries) > 6 or any(record in occupied or not _covered(items, origins)
                                   for record, items, _, _ in entries):
            continue
        if len(entries) >= 3 and (compared := _by_setting(material, entries)):
            yield from compared
        elif len(entries) == 1:
            yield _structure(entries, _single(entries[0][3]))
        elif len(entries) == 2 and (pair := _pair(material, entries)):
            yield pair
        elif len(entries) == 3 and len({entry[3].actual.mode for entry in entries}) == 3:
            # Preserve independently verified changes without manufacturing
            # a common plan or selecting just two of three outcomes.
            for entry in entries:
                yield _structure([entry], _single(entry[3], name_action=True))
