"""A stated reason for accepting a task belongs to that record only."""
from dataclasses import dataclass
import re

from .ordinary_choice_evidence import (
    WrittenChoice, _REQUEST_EVENT, _REQUEST_TARGET, _SELF, _OTHER_ACTOR,
    _UNCERTAIN_CONTEXT, _NONACTUAL_TIME, _NONACTUAL_ACTION, source_context_allows_finite_hints,
)


ACCEPTANCE_EDGE = '引き受けた理由の違い'
_ACCEPTED = re.compile(rf'(?:(?P<target>{_REQUEST_TARGET}(?:の{_REQUEST_TARGET})?)を)?引き受け(?:た|ました)')
# In this closed construction なら is part of the writer's account of
# their expectations. It is not a condition on the recorded acceptance.
_ROLE = re.compile(
    r'(?P<role>部下|上司|先輩|後輩|同僚|親|兄|姉|班長|係長|代表|リーダー|担当者)(?:なら|としては?)'
    r'(?:すぐに?|自分から|率先して|まず)?(?:応じる|引き受ける|手伝う|動く|協力する|助ける)'
    r'(?:ものだ|べきだ|のが当然だ|のが普通だ)と(?:思った|考えた)')
_INTEREST = re.compile(
    r'(?:以前から|前から|ずっと)?(?:一度|一度は)?(?:やって|経験して|挑戦して|試して|担当して)みたかった'
    r'(?:(?:仕事|役目|役割|活動|作業|係)だった)?')
_WISH = re.compile(r'[一-鿿々ぁ-ゖァ-ヺー0-9０-９]{2,36}(?:たかった|に興味があった)')
_DAY = re.compile(r"[月火水木金土日]曜(?:日)?(?:は|に)、?")
_BEFORE = re.compile(r'(?P<why>[^。、「」]{2,46})(?:ので|から)、?(?P<action>[^。]+)')
_AFTER = re.compile(r'(?P<action>[^。]+?)(?:のは、?|理由は、?|。)(?P<why>[^。、「」]{2,46})から(?:だ|です)?')


@dataclass(frozen=True)
class _Acceptance:
    event: str
    target: str
    action: str
    reason: str
    day: str
    reasons: tuple[str, ...] = ()
    corrected: tuple[int, ...] = ()

    @property
    def focus(self):
        if match := _ROLE.fullmatch(self.reason):
            return f'{match["role"]}としてどう応じるか'
        if _INTEREST.fullmatch(self.reason):
            return '自分がやってみたかったこと'
        return ''


def is_acceptance_motive(text):
    """Match only an explicit personal role expectation or interest in the work."""
    return bool(_ROLE.fullmatch(text) or _INTEREST.fullmatch(text))


_TWO_REASONS = re.compile(
    r'(?P<first>[^。、]{2,36})し、(?P<second>[^。、]{2,36})(?:ので|から)、(?P<action>[^。、]{2,46})')
_REASON_CHANGE = re.compile(
    r'(?P<marker>再?訂正)(?:します)?[、。](?:(?P<old>[^。、「」]{2,36})のではなく、(?P<new>[^。、「」]{2,36})'
    r'|「(?P<before>[^。、「」]{2,36})」ではなく、?「(?P<after>[^。、「」]{2,36})」(?:です|でした)?)')
_TARGETED_REASON_CHANGE = re.compile(
    r'(?P<target>[^。、「」]{1,36})を引き受けた理由(?:だけ)?を「(?P<old>[^。、「」]{2,36})」から'
    r'「(?P<new>[^。、「」]{2,36})」に(?:再)?訂正(?:した|しました)')
_AVAILABILITY = re.compile(r'(?:時間|経験|余裕|予定|都合)(?:が|も)(?:あった|空いた|合った)')


def _own_wish(reason):
    # 望 in the noun 望遠鏡 is not a modal marker. Keep the original
    # phrase in the proof and only mask it for the qualification check.
    context = re.sub(r'望(?=遠鏡)', '', reason)
    return bool(_WISH.fullmatch(reason)
        and not (_OTHER_ACTOR.search(reason) or _UNCERTAIN_CONTEXT.search(reason)
                 or _NONACTUAL_TIME.search(reason) or _NONACTUAL_ACTION.search(reason)
                 or re.search(r'は|が(?!あった$)|と聞|って言|だって|だから|ので|による|たがって', reason))
        and source_context_allows_finite_hints(re.sub(r'と話し(?:てみ)?たかった$', '', context)))


def _own_reason(reason):
    return bool(_AVAILABILITY.fullmatch(reason) or _own_wish(reason))


def _reason_key(reason):
    # 時間もあった and 時間があった can name the same stated fact.
    return reason.replace('も', 'が') if _AVAILABILITY.fullmatch(reason) else reason


def _two_reasons(event, body):
    base, *edits = re.split(r'(?<!訂正)(?<!訂正します)。', body)
    pair = _TWO_REASONS.fullmatch(base)
    if not pair or len(edits) > 3:
        return
    action = _SELF.sub('', pair['action'], count=1)
    accepted = _ACCEPTED.fullmatch(action)
    if (not accepted or not (event or _SELF.match(pair['action']) or _SELF.match(pair['first']))
            or not source_context_allows_finite_hints(action, event[0] if event else '')):
        return
    target = accepted['target'] or (event['target'] if event else '')
    if not target or event and event['target'] != target:
        return
    reasons = [_SELF.sub('', pair['first'], count=1), pair['second']]
    if len(set(map(_reason_key, reasons))) != 2 or not all(map(_own_reason, reasons)):
        return
    changed = set()
    for index, edit in enumerate(edits):
        if change := _REASON_CHANGE.fullmatch(edit):
            if not index and change['marker'] == '再訂正':
                return
            prior, replacement = change['old'] or change['before'], change['new'] or change['after']
        elif change := _TARGETED_REASON_CHANGE.fullmatch(edit):
            if change['target'] != target:
                return
            prior, replacement = change['old'], change['new']
        else:
            return
        # Locate the explicitly withdrawn reason among the still-active two,
        # not among all words that occurred in the source history.
        current = list(map(_reason_key, reasons))
        key = _reason_key(prior)
        if current.count(key) != 1 or _reason_key(replacement) in current or not _own_reason(replacement):
            return
        position = current.index(key)
        changed.add(position)
        reasons[position] = replacement
    return _Acceptance(event[0] if event else '', target, action, '／'.join(reasons), '', tuple(reasons), tuple(sorted(changed)))


def _read(text):
    event = _REQUEST_EVENT.match(text)
    if event and text[event.end():].startswith('。'):
        body = text[event.end() + 1:]
    else:
        event, body = None, text
    body = body.removesuffix('。')
    if 'し、' in body and (_TWO_REASONS.fullmatch(body.partition('。')[0]) or '訂正' in body):
        return _two_reasons(event, body)
    match = _AFTER.fullmatch(body) or _BEFORE.fullmatch(body)
    if not match:
        return
    day = _DAY.match(match['action'])
    answer = match['action'][day.end():] if day else match['action']
    action = _SELF.sub('', answer, count=1)
    accepted = _ACCEPTED.fullmatch(action)
    if not accepted or not source_context_allows_finite_hints(action, event[0] if event else ''):
        return
    target = accepted['target']
    if event:
        if target and target != event['target']:
            return
        target = event['target']
    if not target or not (event or day or _SELF.match(answer) or _SELF.match(match['why'])):
        return
    reason = _SELF.sub('', match['why'], count=1)
    if not is_acceptance_motive(reason):
        # 話してみたかった names a wish to talk, not reported speech.
        if not _own_wish(reason):
            return
    return _Acceptance(event[0] if event else '', target, action, reason, day[0].rstrip('、はに') if day else '')


def accepted_choice(record, fields, origins):
    if set(fields) != {'memo'}:
        return
    field, text = fields['memo']
    if (field['source_role'] not in ('ORIGINAL_INPUT', 'USER_DEEP_INSIGHT_ANSWER')
            or field['text'] != text or not field.get('fragment_is_complete_field', True)
            or not (reading := _read(text))):
        return
    number = field['field']
    if reading.reasons and field['source_role'] != 'ORIGINAL_INPUT':
        return
    sources = origins.get(number, ())
    # A wish stated afterwards can explain the reply, never supply it.
    if not sources or any(mode not in ('RECORDED', 'PERSON_WISH', 'PERSON_JUDGMENT') for mode, _ in sources):
        return
    if reading.corrected and any(mode != 'RECORDED' and reading.action in quote for mode, quote in sources):
        return
    for clause in text.removesuffix('。').split('。'):
        if not any(clause in q and (mode == 'RECORDED' or reading.action not in clause and clause != reading.event)
                   for mode, q in sources):
            return
    return WrittenChoice(record, (dict(field=number, quote=text),), reading.reason, reading.action,
                         ('引き受けた', '引き受けました'), 'acceptance_reasons', paired_topic=reading.target)


def comparison(explanations):
    readings = [_read(text) for text in explanations]
    if len(readings) != 2 or not all(readings):
        return
    first, second = readings
    if (first.target != second.target or first.reason == second.reason or first.event != second.event
            or first.focus and first.focus == second.focus):
        return
    task = first.target
    title = f'{task}を引き受けた二つの場面'
    criterion = (f'{first.event}二つの場面で、引き受けた理由は異なります。' if first.event
                 else f'どちらも{task}を引き受けていますが、その理由は異なります。')
    labels = [r.reason for r in readings]
    a, b = '一方では', 'もう一方では'
    if first.day and second.day and first.day != second.day:
        a, b = first.day + 'は', second.day + 'は'
    if first.reasons or second.reasons:
        groups = [r.reasons or (r.reason,) for r in readings]
        if set(map(_reason_key, groups[0])) == set(map(_reason_key, groups[1])):
            return
        reasons = ['と'.join(f'「{reason}」' for reason in group) for group in groups]
        brief = criterion + f'{a}{reasons[0]}、{b}{reasons[1]}と書いています。'
        detail = criterion
        explanations = []
        for lead, reading, why in zip((a, b), readings, reasons, strict=True):
            if reading.corrected:
                detail += lead + '、' + _revision_text(reading)
            else:
                detail += f'{lead}、{why}という理由で引き受けました。'
            explanations.append(f'{task}を引き受けた理由は{why}です。')
        if len(brief) > 160 or len(detail) > 360:
            return
        return dict(title=title, criterion=criterion, description=brief, detail=detail, labels=labels,
                    contexts=[['引き受けた理由', r.reason] for r in readings],
                    current_explanations=explanations, flow_summaries=explanations)
    brief = criterion + f'{a}「{first.reason}」、{b}「{second.reason}」と書いています。'
    if first.focus and second.focus:
        detail = criterion
        for start, r in zip((a, b), readings, strict=True):
            if _ROLE.fullmatch(r.reason):
                detail += f'{start}「{r.reason}」と、{r.focus}を考えていました。'
            else:
                focus = '仕事そのもの' if '仕事' in r.reason else task
                detail += f'{start}、{focus}への関心が理由です。「{r.reason}」と書いています。'
    else:
        detail = criterion + f'{a}「{first.reason}」という思いから引き受けました。{b}「{second.reason}」と理由を説明しています。'
    return dict(title=title, criterion=criterion, description=brief, detail=detail, labels=labels,
                contexts=[['引き受けた理由', r.reason] for r in readings],
                # The diagram draws only the title. Keep the distinct reasons
                # there and put the shared reply in the accessible detail.
                flow_summaries=[(r.day + 'は' if r.day else '') + task + 'を引き受けました。' for r in readings])


def plan_guidance(material):
    """Keep the recorded choice and every revision together in the author's selection."""
    if any(field['source_role'] == 'ORIGINAL_INPUT' and field['field_path'] == 'memo'
           and field.get('fragment_is_complete_field', True) and '引き受け' in field['text']
           and 'し、' in field['text'] and '訂正' in field['text'] for field in material['fields']):
        return (' 同じ依頼を引き受けた理由が二つあるとき、片方だけを訂正していることがあります。'
                '記録ごとに、引き受けたこと、理由、訂正の各文を一文ずつすべて選びます。'
                '本人が後から書き直した理由と、変更しなかった理由を分けて確認します。')
    return ''


def _revision_text(reading):
    if len(reading.corrected) == 1:
        changed, = reading.corrected
        return (f'「{reading.reasons[1 - changed]}」という理由はそのままに、'
                f'もう一つの理由を「{reading.reasons[changed]}」と書き直しています。')
    first, second = reading.reasons
    return f'訂正後の理由は「{first}」と「{second}」です。'


def single_acceptance(text):
    reading = _read(text)
    if not reading or not reading.corrected:
        return
    title = f'{reading.target}を引き受けた理由'
    criterion = f'{reading.target}を引き受けた理由を二つ挙げています。'
    first, second = reading.reasons
    return dict(title=title, criterion=criterion, description=criterion + f'「{first}」と「{second}」です。',
                label=reading.reason, detail=criterion + _revision_text(reading))


def verified_acceptance(axis, node):
    if (node['node_kind'] != 'CHOICE_OUTPUT' or node['perspective'] != 'SELF'
            or node['context'] or node['unknowns'] or not node['evidence_badge_count']):
        return
    reading = single_acceptance(node['explanation'])
    if (reading and reading['label'] == node['title']
            and all(reading[key] == axis[key] for key in ('title', 'criterion', 'description'))):
        return reading
