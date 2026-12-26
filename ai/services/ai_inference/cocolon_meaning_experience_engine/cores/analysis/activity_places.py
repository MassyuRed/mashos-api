"""Compare places for one activity, keeping settings distinct from stated reasons."""
from collections import defaultdict
from dataclasses import dataclass
import re


PLACE_EDGE = '同じ行動をした場所と理由'
SETTING_EDGE = '同じ行動をした場所とそのときの状況'
PLACE_EDGES = (PLACE_EDGE, SETTING_EDGE)
_PLACE = (
    r'(?:家|自宅|部屋|自分の部屋|リビング|居間|台所|書斎|庭|中庭|屋上|ベランダ|テラス|'
    r'公園|広場|河原|校庭|体育館|教室|音楽室|練習室|自習室|図書館|図書室|閲覧室|'
    r'喫茶店|カフェ|食堂|学食|休憩室|会議室|職場|会社|学校|駅|スタジオ|ホール|'
    r'外|屋外|室内|屋内|店内|近所の公園|近所のカフェ|近所の図書館)'
    r'(?:の(?:ベンチ|テラス|中庭|窓際|空き教室|図書室|音楽室|練習室|閲覧室|自習室|休憩室|食堂))?')
_SETTING = re.compile(
    rf'{_PLACE}(?:が|は)(?:混んでいた|混雑していた|満席だった|空いていた|空いていなかった|'
    r'寒かった|暑かった|涼しかった|暖かかった|静かだった|騒がしかった|うるさかった|落ち着かなかった|閉まっていた)'
    rf'|{_PLACE}では?(?:集中できなかった|落ち着けなかった|音を出せなかった|練習できなかった|席が空いていなかった)'
    r'|(?:雨|風|雪)が強かった|(?:雨|雪)が降っていた|天気が(?:よかった|良かった|悪かった)')
_TOGETHER = re.compile(
    r'(?:同僚|上司|先輩|後輩|先生|友達|友人|家族)と(?:相談し|話し合い|確認し)ながら'
    r'(?:進め|書き|作業し|勉強し|練習し)たかった')
_REASON = re.compile(
    _SETTING.pattern + '|' + _TOGETHER.pattern +
    r'|(?:(?:静かな|涼しい|暖かい|落ち着ける|人の少ない)(?:場所|ところ)で|一人で|ゆっくり|外で)'
    r'(?:本を読み|読み|食べ|集中し|勉強し|練習し|作業し|仕事をし|休み|過ごし)たかった'
    r'|(?:周り|家族|近所)に迷惑をかけたくなかった|(?:人混み|混雑|暑さ|寒さ)を避けたかった')
# Match the activity and its object as a unit. Two different things a
# person read are not evidence of choosing different places for one task.
_ACTIVITIES = (
    (r'(?:本|小説|新聞|雑誌|漫画|資料|教科書)を', '読んだ', '読みました'),
    (r'(?:お?弁当|朝食|昼食|夕食|お昼|ご飯|おにぎり|サンドイッチ)を', '食べた', '食べました'),
    (r'(?:ピアノ|ギター|バイオリン|ヴァイオリン)を', '弾いた', '弾きました'),
    (r'(?:英語|数学|資格試験|試験)の勉強を|(?:英語|数学|国語)を勉強|(?:勉強|作業|練習|自習)|(?:勉強|作業|練習|仕事|宿題|読書|ピアノの練習)を', 'した', 'しました'),
    (r'(?:日記|レポート|手紙|原稿)を', '書いた', '書きました'),
    (r'', '休んだ', '休みました'),
)
_AT = re.compile(rf'(?P<place>{_PLACE})で(?P<activity>[^。、]{{2,24}})')
_ME = re.compile(r'^(?:私|わたし|僕|ぼく|俺|おれ|自分)(?:は|が)[、 ]?')
_BEFORE = re.compile(r'(?P<reason>[^。、]{2,42})(?:ので|ため|から)、?(?P<action>[^。]+)')
_AFTER = re.compile(r'(?P<action>[^。、]{2,42})(?:のは|理由は)、?(?P<reason>[^。、]{2,42})から(?:だ|です)')


@dataclass(frozen=True)
class _Scene:
    place: str
    reason: str
    plain: str
    polite: str
    explained: bool = True

    @property
    def activity(self):
        return self.place + 'で' + self.plain

    @property
    def label(self):
        return f'{self.reason}ので、{self.activity}' if self.explained else self.activity

    @property
    def detail(self):
        if not self.explained:
            return f'{self.activity}記録には「{self.reason}」とあります。'
        return f'{self.activity}のは、{self.reason}からです。'


def read(text):
    if not 6 <= len(text) <= 100:
        return
    body, actor = _ME.subn('', text.removesuffix('。'), count=1)
    clause = _AFTER.fullmatch(body) or _BEFORE.fullmatch(body)
    if not clause or not _REASON.fullmatch(clause['reason']):
        return
    action = clause['action']
    if not actor:
        action = _ME.sub('', action, count=1)
    return _activity(action, clause['reason'])


def _activity(action, condition, *, explained=True):
    at = _AT.fullmatch(action)
    if not at:
        return
    for obj, plain, polite in _ACTIVITIES:
        if match := re.fullmatch(rf'({obj})(?:{plain}|{polite})', at['activity']):
            return _Scene(at['place'], condition, match[1] + plain, match[1] + polite, explained)


def _setting(text):
    # Only called for separate, complete fields or to verify a saved pair.
    condition, _, action = text.partition('。')
    if not action or len(text) > 100:
        return
    plain = re.sub(r'いました$', 'いた', re.sub(r'かったです$', 'かった', condition))
    if _SETTING.fullmatch(plain):
        return _activity(_ME.sub('', action.removesuffix('。'), count=1), condition, explained=False)


def _single(scene, *, name_place=False):
    criterion = f'{scene.place}で{scene.polite}。'
    title = f'{scene.activity}理由' if name_place else f'{scene.plain}場所と理由'
    return dict(title=title, criterion=criterion,
                description=criterion + f'{scene.reason}からです。')


def verified_place(axis, node):
    if (node['node_kind'] != 'CHOICE_OUTPUT' or node['perspective'] != 'SELF' or node['context']
            or node['unknowns'] or not node['evidence_badge_count']):
        return
    scene = read(node['explanation'])
    if (scene and scene.label == node['title']
            and any(all(axis[key] == value for key, value in _single(scene, name_place=named).items())
                    for named in (False, True))):
        return scene


def _place_key(place):
    name, separator, part = place.partition('の')
    return {'家': '自宅', '外': '屋外', '室内': '屋内'}.get(name, name) + separator + part


def _reason_key(reason):
    # Compare only the place and its predicate. Leave the author's words
    # untouched in the explanation, including the contrastive は.
    if match := re.fullmatch(rf'({_PLACE})(が|は|では?)(.+)', reason):
        place, particle, predicate = match.groups()
        return (_place_key(place), particle.startswith('で'), predicate)
    return reason


def comparison(explanations):
    if len(explanations) != 2:
        return
    a, b = (read(text) or _setting(text) for text in explanations)
    if not a or not b or a.plain != b.plain:
        return
    if a.place != b.place and _place_key(a.place) == _place_key(b.place):
        return
    if not (a.explained and b.explained):
        return _settings_comparison(a, b)
    shared_reason = _reason_key(a.reason) == _reason_key(b.reason)
    if a.place == b.place:
        if shared_reason:
            return
        criterion = f'どちらの場面でも{a.place}で{a.polite}。'
        brief = criterion + f'一方では「{a.reason}」、もう一方では「{b.reason}」と理由を書いています。'
    else:
        criterion = f'一方では{a.place}で、もう一方では{b.place}で{a.polite}。'
        brief = criterion + (f'どちらも、{a.reason}からです。' if shared_reason else a.detail + b.detail)
    detail = f'{a.reason}ので、{a.place}で{a.polite}。もう一方では、{b.reason}ので、{b.place}で{b.polite}。'
    if shared_reason:
        detail = f'{a.place}で{a.plain}ときも、{b.place}で{b.plain}ときも、{a.reason}ことが理由でした。'
    pair = a, b
    if (a.place != b.place and not shared_reason and a.plain.endswith(('書いた', '勉強した', '作業した', '練習した'))
            and all(s.reason.endswith(('集中したかった', '進めたかった', '書きたかった',
                                       '作業したかった', '勉強したかった', '練習したかった')) for s in pair)
            and any(_TOGETHER.fullmatch(s.reason) for s in pair)):
        # The desired way of working explains the choice, not the eventual result.
        criterion = f'{a.plain}場所は、{a.place}と{b.place}でした。'
        brief = f'{a.place}を選んだのは{a.reason}からで、{b.place}を選んだのは{b.reason}からです。'
        detail = 'この二つの場面では、どう作業を進めたいかによって場所を選んでいました。' + a.detail + b.detail
        summaries = [f'{s.reason}ので、{s.place}で{s.polite}。' for s in pair]
        titles = [s.activity for s in pair]
        return dict(title=f'{a.plain}場所と理由', criterion=criterion, description=criterion + brief,
                    detail=detail, edge=PLACE_EDGE, labels=[s.label for s in pair],
                    choice_titles=titles, choice_summaries=summaries, flow_titles=titles,
                    contexts=[['選んだ理由', s.reason] for s in pair], flow_summaries=[s.detail for s in pair])
    return dict(title=f'{a.plain}場所と理由', criterion=criterion, description=brief, detail=detail,
                edge=PLACE_EDGE, labels=[s.label for s in pair], contexts=[['選んだ理由', s.reason] for s in pair],
                flow_summaries=[s.detail for s in pair])


def _settings_comparison(a, b):
    if a.place == b.place:
        return
    pair = a, b
    actions = [s.activity for s in pair]
    criterion = f'{a.plain}場所は、{a.place}と{b.place}でした。'
    summaries = [f'{s.reason}ので、{s.place}で{s.polite}。' if s.explained else
                 f'「{s.reason}」と書いたときは、{s.place}で{s.polite}。' for s in pair]
    contexts = [['選んだ理由' if s.explained else '一緒に書いたこと', s.reason] for s in pair]
    brief = ''.join(summaries)
    if not a.explained and not b.explained:
        if a.reason == b.reason:
            brief = f'どちらの記録にも「{a.reason}」とあります。'
        else:
            brief = (f'{a.place}で{a.plain}ときには「{a.reason}」、'
                     f'{b.place}で{b.plain}ときには「{b.reason}」と書いています。')
    detail = a.detail + b.detail
    if all(not s.explained and s.reason.startswith((other.place + 'が', other.place + 'は'))
           for s, other in ((a, b), (b, a))):
        detail = (f'{a.place}と{b.place}のどちらで{a.plain}ときも、'
                  'もう一方の場所の様子にも触れています。' + detail)
    return dict(title=f'{a.plain}場所とそのときの状況', criterion=criterion,
                description=criterion + brief, detail=detail,
                edge=SETTING_EDGE, labels=[s.label for s in pair], contexts=contexts,
                choice_titles=actions, choice_summaries=summaries, flow_titles=actions,
                flow_summaries=[s.detail for s in pair])


def source_entries(material, reader, *, open_plan=None, separate=None):
    """Read a whole original sentence, including a confirmed field break."""
    fields = defaultdict(dict)
    for field in material['fields']:
        row = fields[field['record']]
        path = field['field_path']
        if (path in row or field['source_role'] != 'ORIGINAL_INPUT'
                or not field.get('fragment_is_complete_field', True)):
            row['incomplete'] = True
        row[path] = field
    for record, row in fields.items():
        parse, separator = reader, ''
        if set(row) == {'memo', 'memo_action'}:
            thought = row['memo']['text']
            if row['memo']['field'] == row['memo_action']['field']:
                continue
            # An independent situation must never be read as an explicit reason.
            if not (re.search(r'(?:ので|から|ため)、?$', thought) or open_plan and open_plan.search(thought)):
                if not separate or '。' in thought.removesuffix('。'):
                    continue
                parse = separate
                separator = '' if thought.endswith('。') else '。'
            items = [row['memo'], row['memo_action']]
        elif set(row) in ({'memo'}, {'memo_action'}):
            items = list(row.values())
        else:
            continue
        text = separator.join(f['text'] for f in items)
        if scene := parse(text):
            yield record, items, text, scene


def has_activity(material):
    return any(source_entries(material, read, separate=_setting))


def _witnessed(items, origins, *, paired):
    for field in items:
        citations = origins.get(field['field'])
        if citations == [('RECORDED', field['text'])]:
            continue
        # In a paired reading the same complete fact can be cited twice,
        # once alongside a condition and once on its own, without punctuation.
        body = field['text'].removesuffix('。').removesuffix('、')
        if (not paired or not citations or len(items) != 2 or
                any(mode != 'RECORDED' or quote not in (body, field['text']) for mode, quote in citations)):
            return False
    return True


def structures(material, origins, occupied):
    grouped = defaultdict(list)
    for record, items, text, scene in source_entries(material, read, separate=_setting):
        grouped[scene.plain].append((record, items, text, scene))
    for entries in grouped.values():
        # Count even unselected accounts before forming a pair. The
        # model omitting a third occurrence must not change the contrast.
        pair = comparison([item[2] for item in entries]) if len(entries) == 2 else None
        if pair and all(record not in occupied and _witnessed(items, origins, paired=True)
                        for record, items, _, _ in entries):
            visible = {key: pair[key] for key in ('title', 'criterion', 'description')}
            yield _structure(entries, visible, connection=('CONTEXT_CONTRAST', pair['edge']))
            continue
        # A separate situation that cannot be paired is not a reason.
        # Keep independently supported explanations already available.
        entries = [item for item in entries if item[3].explained]
        if len(entries) not in (1, 3) or any(record in occupied or not _witnessed(items, origins, paired=False)
                for record, items, _, _ in entries):
            continue
        if len(entries) == 3:
            # Each fully supported place can stand on its own. Never turn a
            # subset into a contrast, or split aliases like 家 and 自宅.
            if len({_place_key(item[3].place) for item in entries}) == 3:
                for entry in entries:
                    yield _structure([entry], _single(entry[3], name_place=True))
        else:
            yield _structure(entries, _single(entries[0][3]))


def _structure(entries, visible, connection=None):
    from .semantic_admission import _primary_structure_text_key

    scope = 'across_records' if connection else 'in_this_record'
    same_action = bool(connection) and entries[0][3].place == entries[1][3].place
    scenes = [([dict(field=f['field'], quote=f['text']) for f in items], s.label, text)
              for _, items, text, s in entries]
    return dict(visible=dict(visible, scope=scope, node_refs=[]), scenes=scenes, connection=connection,
                comparison=bool(connection) and not same_action, shared_action=same_action,
                paired_summary=bool(connection), activity_places=True,
                factor=_primary_structure_text_key(visible['title']))
