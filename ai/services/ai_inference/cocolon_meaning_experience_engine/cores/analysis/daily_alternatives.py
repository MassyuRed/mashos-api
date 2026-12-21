"""Compare two recorded ways of spending time, getting meals or shopping."""
from dataclasses import dataclass
import re

from .ordinary_choice_evidence import _DAILY_REASON, _SELF, _STOPS, WrittenChoice


ALTERNATIVE_EDGE = '余裕の違いと選んだ行動'
_CAPACITY = re.compile(
    r'(?P<resource>時間|体力|気力)(?:に余裕)?が'
    r'(?:(?P<enough>あった|残っていた|十分にあった|まだあった)|なかった|残っていなかった|足りなかった)')
# Keep the object on both sides of a comparison. Ordering groceries is
# not an alternative to buying detergent, even when both mention time.
_ACTIONS = (
    ('過ごし方', '外出', r'(?:(?:公園|駅|図書館|スーパー)まで)?', '歩いた', '歩きました'),
    ('過ごし方', '外出', r'(?:(?:公園|図書館|買い物|散歩)に)?', '出かけた', '出かけました'),
    ('過ごし方', '外出', r'(?:近所を|公園を|外を)?', '散歩した', '散歩しました'),
    ('過ごし方', '外出', r'(?:散歩|公園|買い物|図書館)に', '行った', '行きました'),
    ('過ごし方', '休息', r'(?:家|自宅|部屋)で(?:ゆっくり)?', '休んだ', '休みました'),
    ('過ごし方', '休息', r'(?:家|自宅|部屋)で', '横になった', '横になりました'),
    ('食事の用意', '調理', r'(?:朝食|昼食|夕食|晩ご飯|夕飯|晩ごはん|ご飯|ごはん|料理)を(?:自分で)?', '作った', '作りました'),
    ('食事の用意', '調理', r'(?:家で|自宅で)?', '自炊した', '自炊しました'),
    ('食事の用意', '購入', r'(?:(?:スーパー|コンビニ)で)?(?:お?弁当|お?惣菜|お?そうざい)を', '買った', '買いました'),
    ('食事の用意', '購入', r'(?:お?弁当|お?惣菜|お?そうざい)を', '買って帰った', '買って帰りました'),
    ('買い方', '店頭', r'(?:(?:店|近所の店|スーパー|薬局|ドラッグストア)で)(?P<item>日用品|洗剤|食料品|食材)を', '買った', '買いました'),
    ('買い方', '通販', r'(?:(?:ネット|通販|オンライン)で)(?P<item>日用品|洗剤|食料品|食材)を', '注文した', '注文しました'),
)


@dataclass(frozen=True)
class _Entry:
    resource: str
    enough: bool
    subject: str
    activity: str
    reason: str
    action: str
    plain: str
    polite: str


def _read(text):
    reason = _DAILY_REASON.match(text)
    if not reason:
        return
    ground = _SELF.sub('', reason['ground'], count=1)
    if not (capacity := _CAPACITY.fullmatch(ground)):
        return
    action = text[reason.end():].lstrip('、，, ').removesuffix('。')
    body = _SELF.sub('', action, count=1)
    for subject, activity, prefix, plain, polite in _ACTIONS:
        if not body.endswith((plain, polite)):
            continue
        argument = body[:-len(plain if body.endswith(plain) else polite)]
        if match := re.fullmatch(prefix, argument):
            if item := match.groupdict().get('item'):
                subject = item + 'の' + subject
            return _Entry(capacity['resource'], bool(capacity['enough']), subject, activity, ground,
                          action, argument + plain, argument + polite)


def passage(roots):
    if len(roots) == 1:
        return roots[0]['quote']
    return roots[0]['quote'].rstrip('、，, ') + '、' + roots[1]['quote']


def choice(record, fields, recorded):
    if 'memo' not in fields:
        return
    roots = []
    for path in ('memo', 'memo_action'):
        if path not in fields:
            continue
        field, text = fields[path]
        if (field['source_role'] != 'ORIGINAL_INPUT' or field['text'] != text
                or not field.get('fragment_is_complete_field', True) or not 1 <= len(text) <= 120
                or (field['field'], text.strip(_STOPS)) not in recorded):
            return
        roots.append(dict(field=field['field'], quote=text))
    if entry := _read(passage(roots)):
        return WrittenChoice(record, tuple(roots), entry.reason, entry.action, (entry.plain, entry.polite),
                             'daily_alternatives', paired_topic=entry.resource + 'と' + entry.subject)


def competing_actions(material):
    """A third account may show both alternatives under the same condition."""
    fields = {}
    for f in material['fields']:
        if (f['source_role'] == 'ORIGINAL_INPUT' and f['field_path'] in ('memo', 'memo_action')
                and f.get('fragment_is_complete_field', True)):
            fields.setdefault(f['record'], {})[f['field_path']] = f['text']
    actions = {}
    for row in fields.values():
        if 'memo' not in row:
            continue
        text = row['memo']
        if 'memo_action' in row:
            text = text.rstrip('、，, ') + '、' + row['memo_action']
        if len(text) <= 241 and (entry := _read(text)):
            key = entry.resource + 'と' + entry.subject, entry.reason
            actions.setdefault(key, set()).add(entry.activity)
    return {topic for (topic, _), options in actions.items() if len(options) > 1}


def comparison(explanations):
    left, right = map(_read, explanations)
    if (not left or not right or left.resource != right.resource or left.subject != right.subject
            or left.enough == right.enough or left.activity == right.activity):
        return
    pair = left, right
    title = left.resource + 'と' + left.subject
    criterion = f'{left.plain}ときと{right.plain}ときでは、{left.resource}の余裕に違いがありました。'
    summaries = [f'{e.reason}ので、{e.polite}。' for e in pair]
    brief = criterion + '一方では、' + summaries[0] + 'もう一方では、' + summaries[1]
    detail = criterion + ''.join(f'{e.plain}のは、{e.reason}からです。' for e in pair)
    titles = [f'{e.reason}ので、{e.plain}' for e in pair]
    if max(map(len, titles)) > 52 or max(len(detail), len(brief)) > 360:
        return
    return dict(title=title, criterion=criterion, description=brief, detail=detail,
                labels=[e.plain for e in pair], choice_titles=titles, flow_titles=titles,
                choice_summaries=summaries, flow_summaries=summaries,
                contexts=[['選んだ理由', e.reason] for e in pair])
