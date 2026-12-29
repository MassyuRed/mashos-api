"""A stated reason for answering a request belongs to that record only."""
from dataclasses import dataclass
import re

from ...request_reason_revision import read_reason_revision
from .ordinary_choice_evidence import (
    WrittenChoice, _REQUEST_EVENT, _REQUEST_TARGET, _SELF, _OTHER_ACTOR, _START_OF_SCENE,
    _UNCERTAIN_CONTEXT, _NONACTUAL_TIME, _NONACTUAL_ACTION, source_context_allows_finite_hints,
)


ACCEPTANCE_EDGE = '引き受けた理由の違い'
REFUSAL_EDGE = '断った理由の違い'
TIME_REPLY_EDGE = '時間の事情と返事の違い'
REASON_REPLY_EDGE = '返事とその理由の違い'
DECISION_EDGE = '何を考えて返事をしたか'
REPLY_EDGES = (DECISION_EDGE, ACCEPTANCE_EDGE, REFUSAL_EDGE, TIME_REPLY_EDGE, REASON_REPLY_EDGE)
_REPLY = re.compile(rf'(?:(?P<target>{_REQUEST_TARGET}(?:の{_REQUEST_TARGET})?)を)?'
                    r'(?:引き受け(?:た|ました)|断った|断りました)')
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
class _Reply:
    event: str
    target: str
    action: str
    reason: str
    day: str
    reasons: tuple[str, ...] = ()
    corrected: tuple[int, ...] = ()

    @property
    def forms(self):
        if self.action.endswith(('断った', '断りました')):
            return ('断った', '断りました')
        return ('引き受けた', '引き受けました')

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
_AFTER_TWO_REASONS = re.compile(
    r'(?P<action>[^。、]{2,46}?)(?:。|のは、?)(?P<first>[^。、]{2,36})し、'
    r'(?P<second>[^。、]{2,36})から(?:だ|です)')
_EDIT_PREFIX = re.compile(r'(?P<marker>もう一つ訂正|もう一つの訂正|再訂正|訂正|言い直すと|正しくは)(?:します)?[、。]')
_REASON_CHANGE = re.compile(
    r'(?:(?P<old>[^。、「」]{2,36}?)(?:の|から)?ではなく、?(?P<new>[^。、「」]{2,36}?)(?:からだ|からです)?'
    r'|「(?P<before>[^。、「」]{2,36})」ではなく、?「(?P<after>[^。、「」]{2,36})」(?:です|でした)?)')
_ORDERED_CHANGE = re.compile(
    r'(?P<position>[一二１２12])つ目の理由は、?(?P<reason>[^。、「」]{2,36}?)(?:からです|からだ|ことです)?')
_CIRCUMSTANCE = re.compile(
    r'(?:先約|予定|時間|余裕|約束|用事|家族の送迎|子どもの送迎|通院の予定|家族の予定|仕事|留守番|送迎)(?:が|も)(?:あった|なかった)'
    r'|(?:先約|予定|時間|日程|仕事|用事)(?:が|と|も)(?:合った|合わなかった|重なった|重なっていた)'
    r'|(?:体調|具合)(?:が|も)悪かった|(?:足|腰|頭|膝|お腹)(?:が|も)痛かった'
    r'|(?:朝|翌朝|翌日)(?:が|も)早かった|(?:雨|風|雪)(?:が|も)強かった'
    r'|(?:車|自転車|電車|バス)(?:が|も)使えなかった|(?:寝不足|仕事|雨|雪|留守)(?:だった|でした)'
    r'|疲れていた|(?:準備|練習|移動|勉強|作業)(?:を?する|に使える)?時間(?:が|も)(?:あった|なかった|取れた|取れなかった)'
    r'|(?:時間|予定|体力)に余裕(?:が|も)(?:あった|なかった)')
_AVAILABILITY = re.compile(r'(?:時間|経験|余裕|予定|都合)(?:が|も)(?:あった|空いた|合った)')


def _own_wish(reason, *, explicit_reply=False):
    # 望 in the noun 望遠鏡 is not a modal marker. Keep the original
    # phrase in the proof and only mask it for the qualification check.
    context = re.sub(r'望(?=遠鏡)', '', reason)
    # With a separately verified reply, やりたかった describes a reason,
    # not an unfulfilled reply. Keep the speaker's negative wording too.
    check = reason.removesuffix('やりたかった') if explicit_reply else reason
    return bool((_WISH.fullmatch(reason) or explicit_reply and
                 re.fullmatch(r'[一-鿿々ぁ-ゖァ-ヺー0-9０-９]{2,36}たくなかった', reason))
        and not (_OTHER_ACTOR.search(reason) or _UNCERTAIN_CONTEXT.search(reason)
                 or _NONACTUAL_TIME.search(reason) or _NONACTUAL_ACTION.search(check)
                 or re.search(r'は|が(?!あった$)|と聞|って言|だって|だから|ので|による|たがって', reason))
        and source_context_allows_finite_hints(re.sub(r'と話し(?:てみ)?(?:たかった|たくなかった)$', '', context)))


def _own_reason(reason):
    return bool(_AVAILABILITY.fullmatch(reason) or _CIRCUMSTANCE.fullmatch(reason) or _own_wish(reason))


def _reason_key(reason):
    # 時間もあった and 時間があった can name the same stated fact.
    if _AVAILABILITY.fullmatch(reason) or _CIRCUMSTANCE.fullmatch(reason):
        # Only normalize the final particle, never the も of 子ども.
        stem, marker, rest = reason.rpartition('も')
        if marker and (_AVAILABILITY.fullmatch(stem + 'が' + rest) or _CIRCUMSTANCE.fullmatch(stem + 'が' + rest)):
            return stem + 'が' + rest
    return reason


def has_reason_revision(text):
    """A partial reading could reintroduce a reason the writer corrected."""
    if 'し、' not in text or not re.search(r'(?:断った|断りました|引き受けた|引き受けました)(?:。|のは)', text):
        return False
    return any(_EDIT_PREFIX.match(edit) or 'ではなく' in edit for edit in text.split('。')[1:])


def _two_reasons(event, body):
    base, *edits = re.split(r'(?<!訂正)(?<!訂正します)。', body)
    pair = _TWO_REASONS.fullmatch(base)
    if not pair:
        pair = _AFTER_TWO_REASONS.fullmatch(base)
        if not pair and edits:
            pair = _AFTER_TWO_REASONS.fullmatch(base + '。' + edits[0])
            if pair:
                edits = edits[1:]
    if not pair or len(edits) > 3:
        return
    action = _SELF.sub('', pair['action'], count=1)
    accepted = _REPLY.fullmatch(action)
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
        prefix = _EDIT_PREFIX.match(edit)
        marker = prefix['marker'] if prefix else ''
        other_reason = marker.startswith('もう一つ')
        if not index and (marker == '再訂正' or other_reason):
            return
        body = edit[prefix.end():] if prefix else edit
        if change := read_reason_revision(body.replace('」に再訂正', '」に訂正')):
            if change['task'] != target:
                return
            if change['action'].startswith('断') != action.endswith(('断った', '断りました')):
                return
            prior, replacement = change['old'], change['new']
        elif change := _REASON_CHANGE.fullmatch(body):
            prior, replacement = change['old'] or change['before'], change['new'] or change['after']
        elif prefix and (change := _ORDERED_CHANGE.fullmatch(body)):
            prior = reasons[0 if change['position'] in '一1１' else 1]
            replacement = change['reason']
        else:
            return
        # Locate only a still-active reason in this record. もう一つ
        # explicitly changes the other one, not the previous replacement.
        current = list(map(_reason_key, reasons))
        key = _reason_key(prior)
        if current.count(key) != 1 or _reason_key(replacement) in current or not _own_reason(replacement):
            return
        position = current.index(key)
        if other_reason and position in changed:
            return
        changed.add(position)
        reasons[position] = replacement
    return _Reply(event[0] if event else '', target, action, '／'.join(reasons), '', tuple(reasons), tuple(sorted(changed)))


# A completed reply and the writer's own explanation. A purpose is not
# evidence of its outcome: 「後輩が休めるように」 never means 「休めた」.
DUTY = re.compile(r'自分(?:の担当(?:の仕事)?|が担当)(?P<state>だった|ではなかった|じゃなかった)')
_PERSON = r'(?:後輩|先輩|同僚|部下|新人|家族|子ども|友人|友達)'
_AIM = re.compile(rf'(?P<who>{_PERSON})が(?P<can>休める|断れる|経験を積める|練習できる|参加できる|自分で選べる)ように')
_EXPERIENCE = re.compile(rf'(?:(?:自分で|自分の)?経験を積みたかった|{_PERSON}に経験を積んでほしかった)')
_PERSONAL = re.compile(rf'(?:{_PERSON}と過ごす時間を(?:大切|大事)にしたかった|生活費を稼ぎたかった)')
# These are the author's stated grounds for replying, not outcomes.
# Reuse the same complete phrasing for an answer to a reflection.
PERSONAL_REASON = re.compile(
    rf'(?:{_PERSONAL.pattern}|(?:家族|友人|友達|子ども)との約束を(?:守りたかった|優先したかった|変えたくなかった)'
    r'|(?:自分の(?:予定|時間)|家族との時間|休む時間)[もを](?:大切にしたかった|大事にしたかった|守りたかった|残したかった|確保したかった))')
_INTENTION = re.compile(rf'(?P<aim>{_AIM.pattern})、?(?P<action>[^。、]+)')


def _situated(text):
    event = _REQUEST_EVENT.match(text)
    if event and text[event.end():].startswith('。'):
        body = text[event.end() + 1:].removesuffix('。')
    elif _SELF.match(text):
        body = _SELF.sub('', text.removesuffix('。'), count=1)
        event = None
    else:
        return
    purpose = _INTENTION.fullmatch(body)
    clause = purpose or _BEFORE.fullmatch(body) or _AFTER.fullmatch(body)
    if not clause:
        return
    reason = clause['aim'] if purpose else clause['why']
    if not event and not purpose:
        return
    if not (purpose or DUTY.fullmatch(reason) or _EXPERIENCE.fullmatch(reason)
            or PERSONAL_REASON.fullmatch(reason) or _TIME_REASON.fullmatch(reason)):
        return
    action = _SELF.sub('', clause['action'], count=1)
    completed = _REPLY.fullmatch(action)
    if (not completed or (not event and not completed['target'])
            or (event and completed['target'] and completed['target'] != event['target'])
            or not source_context_allows_finite_hints(action, event[0] if event else '')):
        return
    target = event['target'] if event else completed['target']
    if re.match(r'(?:仮定|架空|例文|訂正|両方|片方|明日|来週)', target):
        return
    return _Reply(event[0] if event else '', target, action, reason, '')


def _requester(reply):
    event = _REQUEST_EVENT.fullmatch(reply.event)
    if not event:
        return ''
    # Only use the role attached to the passive request. A person named in
    # the purpose (e.g. 後輩が休めるように) need not be the one who asked.
    source = reply.event[:event.start('target')]
    if not source.endswith(('に', 'から')) or re.search(r'で|、|，|,| ', source):
        return ''
    return source.removesuffix('から').removesuffix('に')


def _different_requesters(pair, aims, leads, title):
    a, b = pair
    peers = [_requester(r) for r in pair]
    if not all(peers) or peers[0] == peers[1] or a.target != b.target:
        return
    same = a.forms == b.forms
    same_reason = a.reason == b.reason
    reasons = [r.reason + ('と考えて' if aim else 'ので') for r, aim in zip(pair, aims, strict=True)]
    requests = [f'{lead}{peer}から頼まれた{r.target}' for lead, peer, r in zip(leads, peers, pair, strict=True)]
    headings = [f'{lead}{why}、{peer}から頼まれた{r.target}を{r.forms[0]}'
                for lead, why, peer, r in zip(leads, reasons, peers, pair, strict=True)]
    summaries = [
        (f'{lead}{why}、{peer}から頼まれた{r.target}を{r.forms[1]}。' if lead else
         f'{peer}から頼まれた{r.target}は、{why}{r.forms[1]}。')
        for lead, peer, why, r in zip(leads, peers, reasons, pair, strict=True)]
    brief = ''.join(summaries)
    if same_reason:
        if not same:
            return
        # State the shared motive once without merging the two events.
        sources = (f'{leads[0]}{peers[0]}から、{leads[1]}{peers[1]}から' if any(leads)
                   else f'{peers[0]}からも{peers[1]}からも')
        brief = f'{sources}{a.target}を頼まれました。{reasons[0]}、どちらも{a.forms[1]}。'
        detail = (f'{leads[0]}{peers[0]}から頼まれた{a.target}も、'
                  f'{leads[1]}{peers[1]}から頼まれた{a.target}も{a.forms[1]}。'
                  + (f'どちらも{a.reason}と考えての返事でした。' if aims[0] else
                     f'どちらのときも、{a.reason}ことが理由でした。'))
    else:
        duty = all(DUTY.fullmatch(r.reason) for r in pair)
        if not same and duty and a.reason.endswith('だった') != b.reason.endswith('だった'):
            point = f'{a.target}を引き受けるかどうかは、自分の担当かどうかで分かれました。'
        elif all(aims) and aims[0]['who'] == aims[1]['who']:
            point = f'どちらも{aims[0]["who"]}のことを考えての返事でした。'
        elif all(_EXPERIENCE.fullmatch(r.reason) for r in pair) and (
                ('ほしかった' in a.reason) != ('ほしかった' in b.reason)):
            point = f'{a.target}を頼まれた二つの場面で、誰が経験を積むかを考えていました。'
        elif all(_TIME_REASON.fullmatch(r.reason) for r in pair):
            point = f'{a.target}を頼まれた二度とも、時間の都合を考えて返事をしました。'
        else:
            point = ''
        if point:
            detail = point + ''.join(
                f'{lead}{reason}、{peer}からの依頼を{r.forms[1]}。' if lead else
                f'{peer}からの依頼を{r.forms[0]}のは、{r.reason}{"と考えた" if aim else ""}からです。'
                for lead, peer, r, aim, reason in zip(leads, peers, pair, aims, reasons, strict=True))
        else:
            detail = (f'{requests[0]}を{a.forms[0]}のは、'
                      + (f'{a.reason}と考えたからです。' if aims[0] else f'{a.reason}からです。')
                      + f'{leads[1] or "一方、"}{peers[1]}から頼まれたときは、{reasons[1]}{b.forms[1]}。')
    if max(map(len, headings)) > 52 or len(brief) > 160 or len(detail) > 360 or len(title) > 60:
        return
    return dict(title=title, criterion=brief.split('。', 1)[0] + '。', description=brief, detail=detail, labels=headings,
                choice_titles=headings, flow_titles=headings, choice_summaries=summaries, flow_summaries=summaries,
                edge=DECISION_EDGE, contexts=[['返事に込めた思い' if aim else '返事の理由', r.reason]
                                              for r, aim in zip(pair, aims, strict=True)])


def _considerations(pair, categories=None, labels=None, heading=None):
    a, b = pair
    if a.reason == b.reason and a.event == b.event:
        return
    aims = [_AIM.fullmatch(r.reason) for r in pair]
    shared = all(aims) and aims[0]['who'] == aims[1]['who']
    if a.target != b.target and not shared:
        return
    # Store a category only with the choice it accompanies. Reopen the
    # exact saved headings and recheck the complete axis in choice_flow.
    allowed = ('仕事', '趣味', '学習', '家庭', '学校', '人間関係', '生活')
    topics = ['', '']
    if categories:
        topics = [row[0] if row and len(row) == 1 and row[0] in allowed else '' for row in categories]
    elif labels:
        topics = [next((t for t in allowed if label.startswith(t + 'では、')), '') for label in labels]
        if heading and not any(topics):
            topics = [next((t for t in allowed if heading.startswith(t + 'で')), '')] * 2
    same = a.forms == b.forms
    title = (f'{a.target}を{a.forms[0]}理由' if same else f'{a.target}を引き受けたときと断ったとき')
    if a.target != b.target:
        title = f'{aims[0]["who"]}のことを考えて決めた二つの返事'
    if a.event and a.event == b.event:
        source = re.sub(r'に$', 'から', a.event.partition(a.target)[0])
        if source:
            request = '依頼された' if 'を依頼され' in a.event else '頼まれた'
            title = source + request + title
    if len(set(topics)) == 1 and all(topics):
        title = f'{topics[0]}で{title}'
    leads = [topic + 'では、' if topic and topics[0] != topics[1] else '' for topic in topics]
    if a.event != b.event:
        return _different_requesters(pair, aims, leads, title)
    reasons, summaries, headings, contexts = [], [], [], []
    for r, aim, lead in zip(pair, aims, leads, strict=True):
        reason = r.reason if aim else r.reason + 'ので'
        reasons.append(reason)
        headings.append(f'{lead}{reason}、{r.target}を{r.forms[0]}')
        summaries.append(f'{lead}{reason}、{r.target}を{r.forms[1]}。')
        contexts.append(['返事に込めた思い' if aim else '返事の理由', r.reason])
    if max(map(len, headings)) > 52 or len(title) > 60:
        return
    brief = summaries[0] + ('' if any(leads) else '一方、') + summaries[1]
    if same:
        criterion = f'どちらのときも{a.target}を{a.forms[1]}。'
        detail = criterion + ''.join(f'{lead or when}{reason}、{r.forms[1]}。'
            for lead, when, reason, r in zip(leads, ('一方では、', 'もう一方では、'), reasons, pair, strict=True))
        if a.target != b.target:
            criterion = f'どちらの返事も、{aims[0]["who"]}のことを考えて決めていました。'
            detail = criterion + brief
        elif any(aims) and any(DUTY.fullmatch(r.reason) for r in pair):
            i = int(not aims[0])
            criterion = f'{a.target}を{a.forms[0]}理由は、そのときによって違いました。'
            detail = (criterion + f'{leads[i] or "一方では、"}{aims[i]["who"]}が{aims[i]["can"]}ようにと考えました。'
                      + f'{leads[1-i] or "もう一方では、"}{pair[1-i].reason}ことが決め手でした。')
        elif (all(PERSONAL_REASON.fullmatch(r.reason) for r in pair) and not any(leads)
              and not all(_PERSONAL.fullmatch(r.reason) for r in pair)):
            detail = (f'{a.target}を{a.forms[0]}のは、{a.reason}ときと、'
                      f'{b.reason}ときでした。')
            brief = f'二度とも{a.target}を{a.forms[1]}。一度は{a.reason}からで、もう一度は{b.reason}からです。'
    elif shared:
        criterion = f'どちらも{aims[0]["who"]}のことを考えての返事でした。'
        detail = criterion + brief
    elif all(DUTY.fullmatch(r.reason) for r in pair) and len({r.reason.endswith('だった') for r in pair}) == 2:
        first, second = pair
        detail = (f'同じ{a.target}の依頼でも、自分の担当かどうかが返事の分かれ目でした。'
                  f'{leads[0]}{first.reason}ときは{first.forms[1].removesuffix("ました")}、'
                  f'{leads[1]}{second.reason}ときは{second.forms[1]}。')
    elif all(_PERSONAL.fullmatch(r.reason) for r in pair):
        detail = (f'同じ{a.target}の依頼でも、{leads[0]}{a.reason}ときは{a.forms[1].removesuffix("ました")}、'
                  f'{leads[1]}{b.reason}ときは{b.forms[1]}。')
    elif all(_EXPERIENCE.fullmatch(r.reason) for r in pair) and any('ほしかった' in r.reason for r in pair) and not all('ほしかった' in r.reason for r in pair):
        criterion = f'{a.target}を頼まれた二つの場面で、誰にとっての経験になるかを考えていました。'
        detail = criterion + brief
    else:
        detail = ''.join(f'{lead}{r.target}を{r.forms[0]}のは、{r.reason}{"と思った" if aim else ""}からです。'
                         for r, aim, lead in zip(pair, aims, leads, strict=True))
    return dict(title=title, criterion=brief.split('。', 1)[0] + '。', description=brief, detail=detail, labels=headings,
                choice_titles=headings, flow_titles=headings, choice_summaries=summaries, flow_summaries=summaries,
                edge=DECISION_EDGE, contexts=contexts)


def _read(text):
    event = _REQUEST_EVENT.match(text)
    if event and text[event.end():].startswith('。'):
        body = text[event.end() + 1:]
    else:
        event, body = None, text
    body = body.removesuffix('。')
    if 'し、' in body:
        if pair := _two_reasons(event, body):
            return pair
        if '訂正' in body or 'ではなく' in body:
            return
    match = _AFTER.fullmatch(body) or _BEFORE.fullmatch(body)
    if not match:
        return
    day = _DAY.match(match['action'])
    answer = match['action'][day.end():] if day else match['action']
    action = _SELF.sub('', answer, count=1)
    accepted = _REPLY.fullmatch(action)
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
    if action.endswith(('断った', '断りました')):
        if not _own_reason(reason):
            return
    elif not is_acceptance_motive(reason):
        # 話してみたかった names a wish to talk, not reported speech.
        if not _own_wish(reason):
            return
    return _Reply(event[0] if event else '', target, action, reason, day[0].rstrip('、はに') if day else '')


_TIME_REASON = re.compile(
    r'(?:仕事|会議|用事|授業|部活|作業)が(?:(?:(?:予定|いつも)より)?(?:早く|早めに|遅く)?終わった|長引いた|終わらなかった)'
    r'|時間(?:に余裕)?が(?:あった|なかった|できた|取れた|取れなかった|空いた)'
    r'|(?:予定|先約|用事)が(?:あった|なかった|重なった|重なっていた|空いた)')
_HELP_REPLY = re.compile(
    rf'(?P<target>(?:{_REQUEST_TARGET}の){{0,3}}お?手伝い)を(?:引き受けた|引き受けました|断った|断りました)')


_STATED_BEFORE = re.compile(r'(?P<why>[^。、「」]{2,46})(?:ので|から|ため)、?(?P<action>[^。]+)')


def _explicit_reply(text):
    """A single authored reply with an explicit reason, in either order."""
    body = text.removesuffix('。')
    # The writer can introduce the whole account (私は…ので、…) or
    # just the action (…ので、私は…). Don't infer an omitted owner.
    subject = _SELF.match(body)
    if subject:
        rest = body[subject.end():]
        # In 「断った理由は先約があったからです」 the last から
        # closes the explanation; it does not introduce another action.
        clause = (_AFTER if rest.endswith(('からだ', 'からです')) else _STATED_BEFORE).fullmatch(rest)
        if not clause:
            return
        action = clause['action']
    else:
        clause = _STATED_BEFORE.fullmatch(body)
        if not clause or not _SELF.match(clause['action']):
            return
        action = _SELF.sub('', clause['action'], count=1)
    why = clause['why']
    if len(action) > 40 or len(why) + len(action) + 3 > 60:
        return
    reply = _HELP_REPLY.fullmatch(action) or _REPLY.fullmatch(action)
    # 明日の撮影 names the job. 明日撮影 can instead date the act of
    # replying, so the apparent past-tense decision remains ambiguous.
    if (not reply or not reply['target'] or re.match(r'(?:明日|明後日|来週|来月|来年)(?!の)', action)
            or not source_context_allows_finite_hints(action)):
        return
    # An explicitly desired experience can explain a completed reply, but
    # the writer need not have had that experience yet.
    if (_TIME_REASON.fullmatch(why) or _CIRCUMSTANCE.fullmatch(why) and not why.endswith('でした')
            or _own_wish(why, explicit_reply=True)):
        return _Reply('', reply['target'], action, why, '')


def _recorded_reply(text, sources):
    """Require the complete original, either as a unit or both complete sentences."""
    if sources == (('RECORDED', text),):
        return True
    action, stop, reason = text.partition('。')
    return bool(stop and reason and len(sources) == 2
                and ('RECORDED', action + stop) in sources and ('RECORDED', reason) in sources)


def _joined_reply(record, thought, event):
    # Only join one complete sentence from two fields of the same record.
    # A new scene or speaker in the action field breaks that continuity.
    if (thought['field'] == event['field']
            or any(field['record'] != record or field['field_path'] != name
                   or field['source_role'] != 'ORIGINAL_INPUT'
                   or not field.get('fragment_is_complete_field', True)
                   for field, name in ((thought, 'memo'), (event, 'memo_action')))
            or not re.search(r'(?:ので|から|ため)、?$', thought['text'])
            or not _SELF.match(event['text']) or _START_OF_SCENE.match(event['text']).end()):
        return
    return thought['text'] + event['text']


def single_record_reply(fields):
    if len(fields) == 1:
        return single_acceptance(fields[0]['text'])
    if len(fields) == 2:
        by_path = {f['field_path']: f for f in fields}
        if set(by_path) == {'memo', 'memo_action'}:
            text = _joined_reply(fields[0]['record'], by_path['memo'], by_path['memo_action'])
            if text:
                return single_acceptance(text)


def accepted_choice(record, fields, origins):
    if set(fields) == {'memo', 'memo_action'}:
        text = _joined_reply(record, fields['memo'][0], fields['memo_action'][0])
        if not text or not (reply := _explicit_reply(text)):
            return
        roots = []
        for name in ('memo', 'memo_action'):
            field, original = fields[name]
            if (field['text'] != original
                    or tuple(origins.get(field['field'], ())) != (('RECORDED', original),)):
                return
            roots.append(dict(field=field['field'], quote=original))
        return WrittenChoice(record, tuple(roots), reply.reason, reply.action,
                             reply.forms, 'acceptance_reasons', paired_topic=reply.target)
    if set(fields) != {'memo'}:
        return
    field, text = fields['memo']
    if (field['source_role'] not in ('ORIGINAL_INPUT', 'USER_DEEP_INSIGHT_ANSWER')
            or field['text'] != text or not field.get('fragment_is_complete_field', True)):
        return
    number = field['field']
    reply = _explicit_reply(text)
    situated = _situated(text) if field['source_role'] == 'ORIGINAL_INPUT' else None
    reading = situated or _read(text)
    if reply and not situated and (_TIME_REASON.fullmatch(reply.reason) or not reading):
        if field['source_role'] != 'ORIGINAL_INPUT' or not _recorded_reply(text, tuple(origins.get(number, ()))):
            return
        return WrittenChoice(record, (dict(field=number, quote=text),), reply.reason, reply.action,
                             reply.forms, 'acceptance_reasons', paired_topic=reply.target)
    if not reading:
        return
    if (reading.reasons or reading.forms[0] == '断った') and field['source_role'] != 'ORIGINAL_INPUT':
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
    aim = _AIM.fullmatch(reading.reason) if situated and not situated.event else None
    return WrittenChoice(record, (dict(field=number, quote=text),), reading.reason, reading.action,
                         reading.forms, 'acceptance_reasons',
                         paired_topic='配慮：' + aim['who'] if aim else reading.target)


def _reply_comparison(first, second):
    """Two different replies are not evidence of a general rule."""
    if (first.target != second.target or first.target in ('手伝い', 'お手伝い')
            or first.forms == second.forms or _reason_key(first.reason) == _reason_key(second.reason)):
        return
    accepted, declined = (first, second) if first.forms[0] == '引き受けた' else (second, first)
    task = accepted.target
    title = f'{task}を引き受けたときと断ったとき'
    timed = all(_TIME_REASON.fullmatch(r.reason) for r in (first, second))
    criterion = ('どちらの返事にも、時間の都合が関わっていました。' if timed else
                 '同じ用件でも、返事とその理由が異なりました。')
    brief = criterion + f'{accepted.reason}ので引き受け、{declined.reason}ので断りました。'
    detail = (criterion + f'{task}を引き受けたのは、{accepted.reason}からです。'
              f'もう一方では、{declined.reason}ので断りました。')
    labels = [f'{r.reason}ので、{r.target}を{r.forms[0]}' for r in (first, second)]
    return dict(title=title, criterion=criterion, description=brief, detail=detail,
                labels=labels, edge=TIME_REPLY_EDGE if timed else REASON_REPLY_EDGE,
                contexts=[['理由と返事', label] for label in labels],
                flow_summaries=[f'{r.target}を{r.forms[0]}のは、{r.reason}からです。' for r in (first, second)])


def comparison(explanations, *, categories=None, labels=None, heading=None):
    if len(explanations) == 2:
        pair = [_situated(t) for t in explanations]
        if all(pair):
            return _considerations(pair, categories, labels, heading)
        first, second = map(_explicit_reply, explanations)
        if first and second and first.forms != second.forms:
            return _reply_comparison(first, second)
    return repeated_reply(explanations)


def repeated_reply(explanations):
    """Reconstruct a saved comparison whose labels were the reasons alone."""
    readings = [_read(text) for text in explanations]
    if len(readings) != 2 or not all(readings):
        return
    first, second = readings
    if (first.target != second.target or first.forms != second.forms
            or first.reason == second.reason or first.event != second.event
            or first.focus and first.focus == second.focus):
        return
    task = first.target
    plain, polite = first.forms
    declined = plain == '断った'
    if declined and not any(r.corrected for r in readings):
        return
    title = f'{task}を{plain}二つの場面'
    criterion = (f'{first.event}二つの場面で、引き受けた理由は異なります。' if first.event
                 else f'どちらも{task}を引き受けていますが、その理由は異なります。')
    labels = [r.reason for r in readings]
    a, b = '一方では', 'もう一方では'
    if first.day and second.day and first.day != second.day:
        a, b = first.day + 'は', second.day + 'は'
    if first.reasons or second.reasons:
        groups = [r.reasons or (r.reason,) for r in readings]
        left, right = (set(map(_reason_key, group)) for group in groups)
        if left == right:
            return
        reasons = ['と'.join(f'「{reason}」' for reason in group) for group in groups]
        common = [why for why in groups[0] if _reason_key(why) in right]
        same_reply = f'どちらの場面でも{task}を{polite}。'
        # The saved acceptance criterion and description must still match
        # exactly when rereading a pair that shares one reason.
        if declined:
            criterion = same_reply + ('理由の一つが共通しています。' if common else '断った理由は異なります。')
        brief = criterion + f'{a}{reasons[0]}、{b}{reasons[1]}と書いています。'
        detail = (same_reply + f'共通する理由は「{common[0]}」です。') if common else criterion
        explanations = []
        for lead, reading, why in zip((a, b), readings, reasons, strict=True):
            if reading.corrected:
                detail += lead + '、' + _revision_text(reading)
            else:
                detail += f'{lead}、{why}という理由で{polite}。'
            explanations.append(f'{task}を{plain}理由は{why}です。')
        if len(brief) > 160 or len(detail) > 360:
            return
        return dict(title=title, criterion=criterion, description=brief, detail=detail, labels=labels,
                    edge=REFUSAL_EDGE if declined else ACCEPTANCE_EDGE,
                    contexts=[[plain + '理由', r.reason] for r in readings],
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
           and field.get('fragment_is_complete_field', True) and 'し、' in field['text']
           and re.search(r'断った。|断りました。', field['text'])
           and ('訂正' in field['text'] or 'ではなく' in field['text']) for field in material['fields']):
        return (' 一つの依頼を断った理由が二つあり、本人が一つずつ書き直した場合があります。'
                'それぞれの記録で、実際に断ったことと、理由を訂正した各文を末尾まで一度ずつ選びます。'
                '記載の訂正を返事の変更とは扱わず、別の日の理由を混ぜません。')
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
    return f'二つの理由を書き直し、「{first}」と「{second}」を挙げています。'


def single_acceptance(text):
    if written := _explicit_reply(text):
        plain, polite = written.forms
        reply = f'{written.target}を{plain}'
        criterion = f'{written.target}を{polite}。'
        subject = '手伝い' if written.target.endswith('手伝い') else written.target
        timed = bool(_TIME_REASON.fullmatch(written.reason))
        return dict(title=f'{subject}を{plain}理由', criterion=criterion,
                    description=criterion + f'理由として「{written.reason}」と書いています。',
                    label=f'{written.reason}ので、{reply}', context='理由と返事',
                    detail=f'{reply}のは、{written.reason}からです。', timed_reply=timed,
                    timed_help=timed and subject == '手伝い' and '。' not in text.removesuffix('。'))
    reading = _read(text)
    if not reading or not reading.corrected:
        return
    title = f'{reading.target}を{reading.forms[0]}理由'
    criterion = f'{title}を二つ挙げています。'
    first, second = reading.reasons
    return dict(title=title, criterion=criterion, description=criterion + f'「{first}」と「{second}」です。',
                label=reading.reason, context=reading.forms[0] + '理由', detail=criterion + _revision_text(reading))


def verified_acceptance(axis, node):
    if (node['node_kind'] != 'CHOICE_OUTPUT' or node['perspective'] != 'SELF'
            or node['context'] or node['unknowns'] or not node['evidence_badge_count']):
        return
    reading = single_acceptance(node['explanation'])
    if (reading and reading['label'] == node['title']
            and all(reading[key] == axis[key] for key in ('title', 'criterion', 'description'))):
        return reading
