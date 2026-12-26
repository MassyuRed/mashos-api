"""Compare two recorded ways of spending time, getting meals or shopping."""
from dataclasses import dataclass
import re

from .ordinary_choice_evidence import _DAILY_REASON, _SELF, _STOPS, WrittenChoice


ALTERNATIVE_EDGE = '余裕の違いと選んだ行動'
SAME_GROUND_EDGE = '同じ理由で選んだ二つの行動'
SAME_ACTION_EDGE = '同じ行動を選んだ理由の違い'
CAPACITY_EDGE = 'そのときの余裕と行動'
DAILY_EDGES = (ALTERNATIVE_EDGE, SAME_GROUND_EDGE, SAME_ACTION_EDGE, CAPACITY_EDGE)
_CAPACITY = re.compile(
    r'(?P<resource>時間|体力|気力)(?:[にの](?:まだ|もう)?余裕)?が'
    r'(?:(?P<enough>(?:まだ|十分に?)?(?:あった|残っていた))|'
    r'(?:もう|ほとんど|あまり)?(?:なかった|残っていなかった)|足りなかった)')
_GROUND = re.compile(
    r'(?:洗い物|片付け|後片付け|調理の手間|家事の負担|移動の負担)を減らしたかった'
    r'|(?:調理|料理|自炊|準備|買い物|外出)(?:を?する|の)時間が(?:なかった|足りなかった)'
    r'|(?:早く|ゆっくり)休みたかった|(?:気分転換|運動|散歩)を?したかった'
    r'|(?:時間|体力|交通費|運賃)を(?:節約|温存)したかった|疲れていた|雨が降っていた'
    r'|(?:雨|風|雪)が強かった|(?:帰りの)?(?:電車|バス|列車)が遅れていた'
    r'|(?:人混み|混雑|満員電車)を避けたかった|(?:席に)?座りたかった'
    r'|(?:翌朝|翌日の出発|次の日の朝)が早かった|(?:外の空気|新鮮な空気)を吸いたかった'
    r'|(?:今の)?(?:気持ち|考え|出来事)を忘れたくなかった|(?:頭の中|気持ち|考え)を整理したかった')
# The stop and the completed purchase belong to one trip. Match the whole
# sequence so a plan to buy, a correction or a change of actor cannot drop out.
_ON_WAY_HOME = r'(?:帰りに|帰り道に|仕事帰りに|学校帰りに)?'
_STORE_STOP = r'に(?:立ち)?寄って[、，,]? *'
_STORE_VISIT = r'(?:で|' + _STORE_STOP + ')'
_MEAL_PURCHASE = (r'(?:' + _ON_WAY_HOME + r'(?:スーパー|コンビニ)' + _STORE_VISIT
                  + r')?(?:お?弁当|お?惣菜|お?そうざい)を')
_STORE = r'(?:店|近所の店|スーパー|薬局|ドラッグストア|コンビニ)'
_STORE_PURCHASE = _ON_WAY_HOME + _STORE + _STORE_VISIT + r'(?P<item>日用品|洗剤|食料品|食材)を'

# Keep the object on both sides of a comparison. Ordering groceries is
# not an alternative to buying detergent, even when both mention time.
_ACTIONS = (
    ('過ごし方', '外出', r'(?:(?:(?:近所の)?公園|駅|図書館|スーパー)まで|(?:川沿い|遊歩道|海沿い|公園)を)?', '歩いた', '歩きました'),
    ('過ごし方', '外出', r'(?:(?:公園|図書館|買い物|散歩)に)?', '出かけた', '出かけました'),
    ('過ごし方', '外出', r'(?:近所を|公園を|外を)?', '散歩した', '散歩しました'),
    ('過ごし方', '外出', r'(?:散歩|公園|買い物|図書館)に', '行った', '行きました'),
    ('過ごし方', '休息', r'(?:家|自宅|部屋)で(?:ゆっくり)?', '休んだ', '休みました'),
    ('過ごし方', '休息', r'(?:家|自宅|部屋)で', '横になった', '横になりました'),
    ('食事の用意', '調理', r'(?:(?:家|自宅)で)?(?:朝食|昼食|夕食|晩ご飯|夕飯|晩ごはん|ご飯|ごはん|料理)を(?:自分で)?', '作った', '作りました'),
    ('食事の用意', '調理', r'(?:家で|自宅で)?', '自炊した', '自炊しました'),
    ('食事の用意', '購入', _MEAL_PURCHASE, '買った', '買いました'),
    ('食事の用意', '購入', _MEAL_PURCHASE, '買って帰った', '買って帰りました'),
    ('買い方', '店頭', _STORE_PURCHASE, '買った', '買いました'),
    ('買い方', '店頭', _STORE_PURCHASE, '買って帰った', '買って帰りました'),
    ('買い方', '通販', r'(?:(?:ネット|通販|オンライン)で)(?P<item>日用品|洗剤|食料品|食材)を', '注文した', '注文しました'),
    ('帰り道', '徒歩', r'(?:歩いて|徒歩で)', '帰った', '帰りました'),
    ('帰り道', '自転車', r'自転車で', '帰った', '帰りました'),
    ('帰り道', '移動', r'(?:バス|電車|タクシー|別の路線|別の道)で', '帰った', '帰りました'),
    ('帰り道', '待機', r'(?:駅|バス停|店先)で', '雨宿りした', '雨宿りしました'),
    ('帰り道', '待機', r'(?:駅|バス停)で(?:電車|バス|列車)を', '待った', '待ちました'),
    ('移動手段', '乗車', r'(?:(?:一本|一つ|1本)?(?:早い|遅い))?(?:バス|電車|列車)に', '乗った', '乗りました'),
    ('前夜の過ごし方', '支度', r'(?:夜のうちに|前の晩に)?(?:荷物|持ち物)を', 'まとめた', 'まとめました'),
    ('前夜の過ごし方', '就寝', r'(?:いつもより)?(?:早く|早めに)', '寝た', '寝ました'),
    ('記録の仕方', '記入', r'(?:手帳|日記|ノート|メモ帳)に', '書いた', '書きました'),
)


@dataclass(frozen=True)
class _Entry:
    resource: str
    enough: bool | None
    subject: str
    activity: str
    reason: str
    action: str
    plain: str
    polite: str


def reason_key(ground):
    # Treat degree and case particles as variants of the same resource
    # condition. Keep the exact words for display.
    body = _SELF.sub('', ground, count=1)
    if capacity := _CAPACITY.fullmatch(body):
        return capacity['resource'], bool(capacity['enough'])
    body = re.sub(r'たかった$', 'たい', body)
    return re.sub(r'(気分転換|運動|散歩)をしたい$', r'\1したい', body)


def recorded_action(action):
    body = _SELF.sub('', action, count=1)
    for subject, activity, prefix, plain, polite in _ACTIONS:
        for verb in (plain, polite):
            if body.endswith(verb) and (match := re.fullmatch(prefix, argument := body[:-len(verb)])):
                if item := match.groupdict().get('item'):
                    subject = item + 'の' + subject
                return subject, activity, argument + plain, argument + polite


def _read(text):
    reason = _DAILY_REASON.match(text)
    if not reason:
        return
    ground = _SELF.sub('', reason['ground'], count=1)
    capacity = _CAPACITY.fullmatch(ground)
    if not capacity and not _GROUND.fullmatch(ground):
        return
    action = text[reason.end():].lstrip('、，, ').removesuffix('。')
    if reading := recorded_action(action):
        subject, activity, plain, polite = reading
        return _Entry(capacity['resource'] if capacity else '', bool(capacity['enough']) if capacity else None,
                      subject, activity, ground, action, plain, polite)


def node_guidance(material):
    # A wish can be a reason for a completed action. Require two complete
    # sources and the same action, leaving partial wishes unmodified.
    from .ordinary_choice_evidence import _shared_action_forms
    fields = material.get('fields', ())
    if len(fields) != 2 or len({f['record'] for f in fields}) != 2:
        return ''
    quotes = {(e['field'], e['quote']) for node in material['plan']['nodes']
              for u in node['units'] for e in u['evidence']}
    actions = []
    wish = False
    for field in fields:
        text = field['text']
        if (field['source_role'] != 'ORIGINAL_INPUT' or field['field_path'] != 'memo'
                or not field.get('fragment_is_complete_field', True) or len(text) > 120
                or (field['field'], text) not in quotes or not (reason := _DAILY_REASON.match(text))):
            return ''
        action = text[reason.end():].lstrip('、，, ').removesuffix('。')
        if not (forms := _shared_action_forms(action, reason[0])):
            return ''
        actions.append(forms)
        if (entry := _read(text)) and entry.reason.endswith('たかった'):
            wish = True
    if wish and actions[0] == actions[1]:
        return (' 一文で「〜たかったので、〜した」と理由と実際の行動が書かれている場合、'
                'unit全体のsource_modeはRECORDED、node_kindはCHOICE_OUTPUTです。'
                '希望はその行動の理由です。希望が実現したかどうかは補いません。')
    return ''


# Polite full statements in a separate field carry the same evidence
# as their plain equivalents. Keep the actual words in displayed quotes.
_POLITE_CAPACITY = re.compile(
    r'(?P<resource>時間|体力|気力)(?:[にの](?:まだ|もう)?余裕)?が'
    r'(?:(?P<enough>(?:まだ|十分に?)?(?:ありました|残っていました))|'
    r'(?:もう|ほとんど|あまり)?(?:ありませんでした|残っていませんでした)|足りませんでした)')


def capacity_state(text):
    if len(text) > 120:
        return None
    body = _SELF.sub('', text.removesuffix('。'), count=1)
    return _CAPACITY.fullmatch(body) or _POLITE_CAPACITY.fullmatch(body)


def _context(text):
    # A period separates two independently witnessed fields. Never infer
    # that the condition was the writer's reason for acting.
    thought, _, action = text.partition('。')
    if not (state := capacity_state(thought)):
        return
    action = action.removesuffix('。')
    if reading := recorded_action(action):
        subject, activity, plain, polite = reading
        return _Entry(state['resource'], bool(state['enough']), subject, activity,
                      state[0], action, plain, polite)


def passage(roots):
    if len(roots) == 1:
        return roots[0]['quote']
    if capacity_state(roots[0]['quote']):
        return roots[0]['quote'].removesuffix('。') + '。' + roots[1]['quote']
    return roots[0]['quote'].rstrip('、，, ') + '、' + roots[1]['quote']


def _recorded_purchase(number, text, recorded):
    # A model can cite the visit and purchase separately. Both clauses must
    # have been read as facts in this same action field. The caller will
    # still check the entire action, including its item and final verb.
    visit, _, purchase = text.strip(_STOPS).partition('寄って')
    return bool(purchase and (number, visit + '寄って') in recorded
                and (number, purchase.lstrip('、，, ')) in recorded)


def choice(record, fields, recorded, thoughts=()):
    if 'memo' not in fields:
        return
    split = 'memo_action' in fields and bool(capacity_state(fields['memo'][1]))
    roots = []
    for path in ('memo', 'memo_action'):
        if path not in fields:
            continue
        field, text = fields[path]
        if (field['source_role'] != 'ORIGINAL_INPUT' or field['text'] != text
                or not field.get('fragment_is_complete_field', True) or not 1 <= len(text) <= 120
                or ((field['field'], text.strip(_STOPS)) not in recorded
                    and not (path == 'memo_action' and _recorded_purchase(field['field'], text, recorded))
                    and not (split and path == 'memo' and (field['field'], text.strip(_STOPS)) in thoughts))):
            return
        roots.append(dict(field=field['field'], quote=text))
    read = _context if split else _read
    if entry := read(passage(roots)):
        return WrittenChoice(record, tuple(roots), entry.reason, entry.action, (entry.plain, entry.polite),
                             'daily_context' if split else 'daily_alternatives',
                             paired_topic=entry.resource + 'と' + entry.subject)


def competing_actions(material, *, split=False, mixed=False):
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
        # A mixed comparison needs the counterexamples from both forms,
        # including complete statements which the model did not cite.
        context = 'memo_action' in row and bool(capacity_state(text))
        if not mixed and context != split:
            continue
        if 'memo_action' in row:
            text = passage([dict(quote=text), dict(quote=row['memo_action'])])
        read = _context if context else _read
        if len(text) <= 241 and (entry := read(text)):
            # Preserve the quote but count equivalent descriptions on the same side.
            key = entry.resource + 'と' + entry.subject, entry.enough if entry.resource else entry.reason
            actions.setdefault(key, set()).add(entry.activity)
    return {topic for (topic, _), options in actions.items() if len(options) > 1}


def separate_scene(reason, plain, polite):
    criterion = '別の場面では、' + polite + '。'
    return (plain + '理由', criterion, criterion + 'その理由は、' + reason + 'からです。',
            reason + 'ので、' + plain)


def verified_separate_scene(axis, node):
    if (node['node_kind'] != 'CHOICE_OUTPUT' or node['perspective'] != 'SELF'
            or node['unknowns'] or not node.get('evidence_badge_count')):
        return False
    entry = _read(node['explanation'])
    return bool(entry and separate_scene(entry.reason, entry.plain, entry.polite) ==
                (axis['title'], axis['criterion'], axis['description'], node['title']))


def capacity_comparison(explanations):
    """Only for an edge supported by at least one separate capacity field."""
    reasons = [_read(text) for text in explanations]
    if all(reasons):
        return
    left, right = (reason or _context(text) for reason, text in zip(reasons, explanations, strict=True))
    if (not left or not right or left.subject != right.subject or left.resource != right.resource
            or left.enough == right.enough or left.activity == right.activity):
        return
    pair = (left, right)
    criterion = f'{left.plain}ときと{right.plain}ときでは、{left.resource}の余裕に違いがありました。'
    summaries = [f'「{e.reason}」と書いたときは、{e.polite}。' for e in pair]
    details = [f'{e.plain}記録には「{e.reason}」とあります。' for e in pair]
    if any('寄って' in e.plain for e in pair):
        criterion = f'二つの場面で、{left.subject}と{left.resource}の余裕に違いがありました。'
    contexts = [['一緒に書いたこと', e.reason] for e in pair]
    for i, reason in enumerate(reasons):
        if reason:
            summaries[i] = f'{reason.reason}ので、{reason.polite}。'
            details[i] = f'{reason.plain}のは、{reason.reason}からです。'
            contexts[i] = ['選んだ理由', reason.reason]
    labels = [e.plain for e in pair]
    return dict(title=left.resource + 'と' + left.subject, criterion=criterion,
                description=criterion + ''.join(summaries), detail=''.join(details),
                edge=CAPACITY_EDGE, labels=labels, choice_titles=labels,
                choice_summaries=summaries, flow_summaries=details,
                contexts=contexts)


def comparison(explanations):
    left, right = map(_read, explanations)
    if not left and not right:
        return capacity_comparison(explanations)
    if not left or not right or left.subject != right.subject:
        return
    pair = left, right
    summaries = [f'{e.reason}ので、{e.polite}。' for e in pair]
    titles = [f'{e.reason}ので、{e.plain}' for e in pair]
    labels = [e.plain for e in pair]
    if left.reason == right.reason and left.activity != right.activity:
        edge = SAME_GROUND_EDGE
        title = f'{left.reason}ときの{left.subject}'
        criterion = f'どちらの場面でも、{left.reason}ことが理由でした。'
        brief = criterion + f'一方では{left.polite}。もう一方では{right.polite}。'
        detail = f'{left.plain}ときも、{right.plain}ときも、{left.reason}ことを理由に挙げています。'
    elif left.plain == right.plain and left.reason != right.reason:
        if reason_key(left.reason) == reason_key(right.reason):
            return
        edge = SAME_ACTION_EDGE
        title = f'{left.plain}二つの場面'
        criterion = f'どちらも{left.polite}が、理由は異なりました。'
        brief = criterion + f'一方では「{left.reason}」、もう一方では「{right.reason}」と書いています。'
        detail = f'{left.plain}のは、一方では{left.reason}からで、もう一方では{right.reason}からです。'
        labels = [f'一方の記録では{left.plain}', f'もう一方の記録では{right.plain}']
    elif (left.resource and left.resource == right.resource and left.enough != right.enough
          and left.activity != right.activity):
        edge = ALTERNATIVE_EDGE
        title = left.resource + 'と' + left.subject
        criterion = f'{left.plain}ときと{right.plain}ときでは、{left.resource}の余裕に違いがありました。'
        if any('寄って' in e.plain for e in pair):
            decision = '食事をどう用意するか' if left.subject == '食事の用意' else left.subject
            criterion = f'この二つの場面では、{left.resource}の余裕が{decision}に関わっていました。'
            brief = criterion + summaries[0] + '一方、' + summaries[1]
        else:
            brief = criterion + '一方では、' + summaries[0] + 'もう一方では、' + summaries[1]
        detail = criterion + ''.join(f'{e.plain}のは、{e.reason}からです。' for e in pair)
    else:
        return
    if max(map(len, titles)) > 52 or max(len(detail), len(brief)) > 360:
        return
    return dict(title=title, criterion=criterion, description=brief, detail=detail,
                edge=edge, labels=labels, choice_titles=titles, flow_titles=titles,
                choice_summaries=summaries, flow_summaries=summaries,
                contexts=[['選んだ理由', e.reason] for e in pair])
