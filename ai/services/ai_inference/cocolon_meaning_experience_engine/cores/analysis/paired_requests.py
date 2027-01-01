"""Keep the answers to distinct requests and their stated reasons together."""
from dataclasses import dataclass, replace
import re

from ...request_reason_revision import read_reason_revision
from .acceptance_reasons import DUTY, PERSONAL_REASON, _EXPERIENCE, is_acceptance_motive
from .deferred_replies import _FINAL
from .ordinary_choice_evidence import (
    _COMPANION, _PLAN_CHANGE, _REPLY_STATE, _REQUEST_TARGET, _SELF, _SELF_REFERENCE, WrittenChoice,
)
from .reply_sequence import passage


REQUESTS_EDGE = '用件ごとの返事'
_NOUN = rf'(?:{_REQUEST_TARGET}|[一-鿿々]{{1,8}}(?:作り|集め|出し|運び|並べ|配り))'
_TASK = rf'{_NOUN}(?:の{_NOUN})?'
_REQUESTER = rf'(?:{_COMPANION}|店長|部長|課長|先生|担当者|顧客|お客さん)'
_REQUEST = r'を(?:頼まれ|依頼され)(?:た|ました)'
_REPLY = r'(?:引き受け(?:た|ました)|断(?:った|りました))'
_ME = rf'(?:(?P<actor>{_SELF_REFERENCE})は、?)?'
_GROUP = re.compile(
    _ME + rf'(?P<who>{_REQUESTER})(?:から|に)(?P<first>{_TASK})(?P<sep>と|、)'
    rf'(?P<second>{_TASK})(?:(?:と|、)(?P<third>{_TASK}))?' + _REQUEST)
_WHY = r'(?:(?P<reason>[^。、]{2,36})(?:ので|から)、?)?'
_BOTH = re.compile(_ME + rf'(?:いったん|一度|最初は)?(?:両方(?:とも)?|二つとも|どちらも)(?:を)?(?P<reply>{_REPLY})')
_ALL_THREE = re.compile(_ME + rf'(?:いったん|一度|最初は)?(?:三つ|3つ|３つ)ともを?(?P<reply>{_REPLY})')
_ANSWER = re.compile(
    r'(?:(?P<when>翌日|次の日|その後|後で|あとで|訂正)(?:に|は)?、?)?'
    # The marker must immediately follow the full noun. Otherwise the
    # けは in 片付けは can be swallowed by the following explanation.
    + _ME + _WHY + rf'(?P<task>{_TASK})(?=だけ|を|は|も)(?P<only>だけ)?(?P<mark>を|は|も)?、?'
    + _WHY.replace('<reason>', '<after>') + rf'(?P<reply>{_REPLY}|辞退し(?:た|ました))')
_SINGLE = re.compile(
    _ME + rf'(?P<who>{_REQUESTER})(?:から|に)(?P<also>も)?(?P<task>{_TASK})' + _REQUEST)
_NAMED_REPLY = re.compile(
    _ME + rf'(?P<who>{_REQUESTER})からの(?P<task>依頼|{_TASK})(?:を|は)、?' + _WHY + rf'(?P<reply>{_REPLY})')
_BARE_REPLY = re.compile(_ME + _WHY + rf'(?P<reply>{_REPLY})')
_REASON = re.compile(
    r'(?:準備|練習|移動|勉強|作業)(?:を?する|に使える)?時間が(?:あった|なかった|取れた|取れなかった)'
    r'|(?:時間|経験|人手|体力)が(?:あった|なかった|足りなかった)'
    r'|(?:時間|体力|予定)に余裕が(?:あった|なかった)|(?:時間|日程|予定|都合)が(?:合った|合わなかった)')


# 「午前だけ引き受けた」 says nothing about a separate request for
# the afternoon. Keep the time with the verb in the citation and the map.
_PERIOD = r'(?:(?:午前中?|午後|夕方|夜)(?:だけ|のみ)|終日|一日中?|丸一日)'
_PERIOD_REPLY = re.compile(
    _ME + _WHY + rf'(?:(?:(?P<task>{_TASK})(?:は|を)、?)?(?P<slot>{_PERIOD})、?(?P<yes>引き受け(?:た|ました))|断(?:った|りました))')
PERIOD_REASON = re.compile(
    r'(?:午前中?|午後|夕方|夜|一日中?|終日)(?:には?|は|からは?|ずっと)?'
    r'(?:先約|別の予定|予定|授業|仕事|会議|打ち合わせ|用事|約束)(?:があった|が入っていた)'
    r'|(?:一日中?|丸一日|終日)(?:予定がなかった|空いていた)')


@dataclass(frozen=True)
class _PeriodReply:
    who: str
    task: str
    event: str
    action: str
    slot: str
    reason: str

    @property
    def plain(self):
        return self.slot + '引き受けた' if self.slot else '断った'

    @property
    def polite(self):
        return self.slot + '引き受けました' if self.slot else '断りました'

    @property
    def period(self):
        if self.slot in ('終日', '一日', '一日中', '丸一日'):
            return '終日'
        return self.slot.replace('のみ', 'だけ').replace('午前中', '午前')


def time_reply(text):
    event, _, action = text.removesuffix('。').partition('。')
    request, reply = _SINGLE.fullmatch(event), _PERIOD_REPLY.fullmatch(action)
    if not request or request['also'] or not reply or len({request['actor'], reply['actor']} - {None}) > 1:
        return
    if re.match('仮定|仮想|架空|訂正|例文|前者|後者|両方|片方|依頼|その|この', request['task']):
        return
    if reply['task'] and reply['task'] != request['task']:
        return
    why = reply['reason'] or ''
    if (why or not reply['slot']) and not PERIOD_REASON.fullmatch(why):
        return
    return _PeriodReply(request['who'], request['task'], event, action, reply['slot'] or '', why)


def _period_comparison(explanations, settings):
    pair = [time_reply(s) for s in explanations]
    if len(pair) != 2 or not all(pair):
        return
    a, b = pair
    if a.who != b.who or a.task != b.task or a.period == b.period:
        return
    # Two environments can be contrasted only if each is unambiguous.
    shared = settings[0] if settings[0] == settings[1] else ''
    distinct = bool(all(settings) and not shared)
    title = (shared + 'で' if shared and shared != '人間関係' else '') + f'{a.who}から{a.task}を頼まれたとき'
    both = bool(a.slot and b.slot)
    edge = '引き受けた時間の違い' if both else '依頼への返事の違い'
    criterion = (f'{a.task}を二度とも引き受けましたが、担当する時間は違いました。' if both
                 else f'{a.task}を引き受けたときと、断ったときがありました。')
    labels, summaries, details, reasons = [], [], [], []
    for setting, row in zip(settings, pair, strict=True):
        lead = setting + 'では' if distinct else ''
        labels.append((lead + '、' if lead else '') + row.task + 'を' + row.plain)
        why = re.sub(r'^(午前中?|午後|夕方|夜)は', r'\1に', row.reason)
        reasons.append(why)
        reason = f'{why}ので、' if why else ''
        if distinct and setting in why:
            # Keep the selected setting separate from a commitment with
            # the same name, e.g. work as the reason and as the setting.
            scene = f'{setting}で{row.task}を頼まれたときは、'
            sentence = scene + reason + row.polite + '。'
            summaries.append(sentence)
            details.append(sentence)
        else:
            summaries.append(lead + reason + row.task + 'を' + row.polite + '。')
            details.append(lead + reason + row.polite + '。')
    if distinct:
        brief = criterion + (''.join(details) if any(reasons) else (
            f'{settings[0]}では{a.slot}、{settings[1]}では{b.slot}でした。'))
    elif both and all(reasons):
        brief = (criterion + f'{reasons[0]}ときは{a.slot}、'
                 f'{reasons[1]}ときは{b.polite}。')
    elif both and not any(reasons):
        brief = criterion + f'一度は{a.slot}、もう一度は{b.slot}です。'
    else:
        brief = criterion + ''.join(details)
    if not any(reasons):
        detail = brief
    elif both and all(reasons) and distinct:
        detail = (criterion + f'{settings[0]}で引き受けたのは{a.slot}です。{reasons[0]}からです。'
                  + '一方、' + details[1])
    elif all(reasons) and not distinct:
        first = a.slot + '引き受け' if a.slot else '断り'
        detail = (f'{reasons[0]}ときは{a.task}を{first}、'
                  f'{reasons[1]}ときは{b.polite}。')
    else:
        detail = criterion + ''.join(details)
    # State what stayed the same across the two choices only when
    # each record explicitly explains the complementary hours. A
    # meeting starting in the morning can continue into the afternoon.
    if {a.period, b.period} == {'午前だけ', '午後だけ'} and all(
            reason.startswith('午後') if row.period == '午前だけ'
            else re.match(r'午前中?(?!中|から)', reason)
            for row, reason in zip(pair, reasons, strict=True)):
        detail += 'どちらのときも、ほかの予定と重ならない時間を選んでいます。'
    if len(title) > 60 or max(map(len, labels)) > 52 or len(brief) > 160:
        return
    return dict(title=title, criterion=criterion, description=brief, detail=detail, labels=labels,
                choice_titles=labels, choice_summaries=summaries, flow_titles=labels, flow_summaries=summaries,
                reading_edge=edge, contexts=[[edge, s] for s in summaries])


def request_group(text):
    if '頼まれ' in text or '依頼され' in text:
        found = _GROUP.fullmatch(text.split('。', 1)[0])
        if found and (found['third'] or found['sep'] == 'と'):
            return found


def request_pair(text):
    event = request_group(text)
    return event if event and not event['third'] else None


@dataclass(frozen=True)
class _Decision:
    task: str
    reason: str
    answer: str
    requester: str = ''

    @property
    def polite(self):
        return '引き受けました' if self.answer == '引き受けた' else '断りました'

    @property
    def summary(self):
        return self.task + 'は' + self.because + self.polite

    @property
    def because(self):
        return self.reason + 'ので' if self.reason else ''


@dataclass(frozen=True)
class _Account:
    who: str
    event: str
    decisions: tuple
    when: str
    prior: str
    action: str
    work: str = ''
    by_task: bool = False

    @property
    def topic(self):
        names = 'と'.join(sorted((d.requester + 'からの' if d.requester else '') + d.task for d in self.decisions))
        return f'{self.work}：{names}' if self.work else names

    @property
    def key(self):
        return self.who, self.work, tuple(sorted((d.requester, d.task, d.answer) for d in self.decisions)), self.when, self.prior

    @property
    def count(self):
        return sum(bool(d.reason) for d in self.decisions)

    @property
    def changed(self):
        return bool(self.when and self.when != '訂正')


def _answer(word):
    return '引き受けた' if word.startswith('引き受け') else '断った'


def read_request_pair(text):
    """Read only a complete firsthand account naming both tasks and each decision."""
    if request_pair(text):
        return read_request_group(text)


def _known_reason(reason):
    return (_FINAL.fullmatch(reason) or _PLAN_CHANGE.fullmatch(reason)
            or _REPLY_STATE.fullmatch(reason) or _REASON.fullmatch(reason)
            or DUTY.fullmatch(reason) or is_acceptance_motive(reason))


def request_reason(reason):
    return _known_reason(reason) or PERSONAL_REASON.fullmatch(reason) or _EXPERIENCE.fullmatch(reason)


def read_request_group(text, *, allow_collective=False):
    """A list of tasks alone is insufficient: check the owner and all replies."""
    rows = text.removesuffix('。').split('。')
    if not 2 <= len(rows) <= 5 or not (event := request_group(rows[0])):
        return
    tasks = tuple(t for t in event.group('first', 'second', 'third') if t)
    collective = _BOTH if len(tasks) == 2 else _ALL_THREE
    if (len(set(tasks)) != len(tasks) or any(
            task in ('両方', '片方', '一方', '前者', '後者', '訂正', '変更', '一件', '二件')
            or re.match(r'^(?:仮定|架空|訂正|以下|例文)', task) for task in tasks)):
        return
    actors = {event['actor']} - {None}
    decisions = {}
    when = prior = ''
    last = None
    for n, row in enumerate(rows[1:], 1):
        if n == 1 and (both := collective.fullmatch(row)):
            if both['actor']:
                actors.add(both['actor'])
            if not actors:
                return
            decisions = {task: _Decision(task, '', _answer(both['reply'])) for task in tasks}
            continue
        if not (item := _ANSWER.fullmatch(row)):
            return
        if item['actor']:
            actors.add(item['actor'])
        name = item['task']
        if (name not in tasks or not actors or not (item['only'] or item['mark'])
                or item['reason'] and item['after']):
            return
        reason = item['reason'] or item['after'] or ''
        if reason and not request_reason(reason):
            return
        if item['reply'].startswith('辞退') and not (
                item['only'] and item['when'] and item['when'] != '訂正'
                and name in decisions and decisions[name].answer == '引き受けた'):
            return
        answer = _answer(item['reply'])
        if item['mark'] == 'も' and (not decisions or item['only'] or item['when']
                                    or not any(d.answer == answer for d in decisions.values())):
            return
        if item['when']:
            # Only a later, named replacement can displace a recorded
            # answer. Do not discard a reason supplied for the first answer.
            if (n != len(rows) - 1 or len(decisions) != len(tasks) or decisions[name].reason
                    or decisions[name].answer == answer):
                return
            when = {'次の日': '翌日', '後で': 'その後', 'あとで': 'その後'}.get(item['when'], item['when'])
            prior = decisions[name].answer
        elif name in decisions or item['only']:
            return
        decisions[name] = _Decision(name, reason, answer)
        last = item
    if len(actors) != 1 or len(decisions) != len(tasks):
        return
    if last is None:
        # The map can compare a joint answer to three separate replies.
        # There is no citation for a task-specific question in that line.
        if allow_collective and len(rows) == 2:
            return _Account(event['who'], rows[0], tuple(decisions.values()), '', '', both['reply'])
        return
    # Keep a revision last even if it addressed the first task mentioned.
    last_decision = decisions.pop(last['task'])
    return _Account(event['who'], rows[0], (*decisions.values(), last_decision), when, prior, last['reply'])


def _task_reply(line, decisions):
    if not (reply := _ANSWER.fullmatch(line)):
        return
    if (reply['when'] or reply['only'] or not reply['mark']
            or reply['reply'].startswith('辞退') or reply['reason'] and reply['after']):
        return
    if reply['mark'] == 'も' and (not decisions or decisions[-1].answer != _answer(reply['reply'])):
        return
    return reply


def _named_requests(rows):
    # Two requests first, then two replies naming a person or a task.
    # Never infer one answer by elimination.
    requests, decisions, actors = {}, [], set()
    for event in rows[:2]:
        item = _SINGLE.fullmatch(event)
        if (not item or item['who'] in requests or item['also']
                or re.match(r'^(?:仮定|架空|訂正|以下|例文|前者|後者|両方|片方|依頼$)', item['task'])):
            return
        requests[item['who']] = item['task']
        if item['actor']:
            actors.add(item['actor'])
    if len(set(requests.values())) != 2:
        return
    by_task = False
    for line in rows[2:]:
        if reply := _NAMED_REPLY.fullmatch(line):
            who = reply['who']
            reason = reply['reason'] or ''
        elif reply := _task_reply(line, decisions):
            by_task = True
            who = next((k for k, v in requests.items() if v == reply['task']), '')
            reason = reply['after'] or reply['reason'] or ''
        else:
            return
        if who not in requests:
            return
        task = requests.pop(who)
        if reply['actor']:
            actors.add(reply['actor'])
        if (len(actors) != 1 or reply['task'] not in ('依頼', task)
                or reason and not request_reason(reason)):
            return
        decisions.append(_Decision(task, reason, _answer(reply['reply']), who))
    return _Account('', rows[0], tuple(decisions), '', '', reply['reply'], by_task=by_task)


def read_requesters(text):
    """Require either immediate replies to one task or explicitly named replies."""
    rows = text.removesuffix('。').split('。')
    if len(rows) != 4:
        return
    if _SINGLE.fullmatch(rows[1]):
        return _named_requests(rows)
    people, tasks, actors, decisions = set(), set(), set(), []
    all_named = True
    for event, answer in zip(rows[::2], rows[1::2]):
        if not (received := _SINGLE.fullmatch(event)) or (not people and received['also']):
            return
        task, who = received['task'], received['who']
        # In 「私は時間があったので引き受けた」 the first は
        # follows the writer, not the task. Prefer that complete reading.
        bare = _BARE_REPLY.fullmatch(answer)
        if bare and (not bare['reason'] or request_reason(bare['reason'])):
            all_named = False
            reply = bare
            reason = reply['reason'] or ''
        elif reply := _task_reply(answer, decisions):
            if task != reply['task']:
                return
            reason = reply['after'] or reply['reason'] or ''
        else:
            return
        if (who in people
                or re.match(r'^(?:仮定|架空|訂正|以下|例文|前者|後者|両方|片方)', task)):
            return
        actors.update(a for a in (received['actor'], reply['actor']) if a)
        people.add(who)
        tasks.add(task)
        if len(actors) != 1 or reason and not request_reason(reason):
            return
        decisions.append(_Decision(task, reason, _answer(reply['reply']), who))
    if len(tasks) == 2:
        # Require both objects in the replies when switching tasks.
        # A shared "also" or two bare verbs cannot identify two objects.
        if received['also'] or not all_named:
            return
        return _Account('', rows[0], tuple(decisions), '', '', reply['reply'], by_task=True)
    decisions = tuple(replace(d, task=d.requester + 'からの依頼', requester='') for d in decisions)
    return _Account('', rows[0], decisions, '', '', reply['reply'], work=task)


def _read(text):
    # Bind the correction only after reading every task and its owner.
    # It changes the reason, not the order or timing of the replies.
    before, _, last = text.removesuffix('。').rpartition('。')
    revision = read_reason_revision(last)
    source = before if revision else text
    account = read_request_group(source, allow_collective=True) or read_requesters(source)
    if not account or not revision:
        return account
    if not revision['task'] or revision['old'] == revision['new'] or not _known_reason(revision['new']):
        return
    for i, decision in enumerate(account.decisions):
        if (decision.task == revision['task'] and decision.answer == _answer(revision['action'])
                and decision.reason == revision['old']):
            corrected = replace(decision, reason=revision['new'])
            return replace(account, decisions=(*account.decisions[:i], corrected, *account.decisions[i + 1:]))


def multiple_requests(text):
    if '頼まれ' in text or '依頼され' in text:
        return request_group(text) or _SINGLE.fullmatch(text.split('。', 1)[0])


def _recorded_quotes(field, quotes):
    recorded = [q for mode, q in quotes if mode == 'RECORDED']
    if len(recorded) == len(quotes):
        return recorded
    # A second unit may repeat the corrected decision as a personal
    # judgment. It can add no evidence: the recorded quotes alone must
    # reproduce this entire original field, including the correction.
    text = field['text']
    if (field['source_role'] != 'ORIGINAL_INPUT' or ''.join(recorded) != text
            or not read_reason_revision(text.removesuffix('。').rpartition('。')[2])):
        return []
    for mode, quote in quotes:
        if mode == 'RECORDED':
            continue
        if (mode != 'PERSON_JUDGMENT' or not quote
                or '。' + quote.rstrip('。') + '。' not in '。' + text.rstrip('。') + '。'):
            return []
    return recorded


def paired_choice(record, fields, origins):
    if 'memo' not in fields:
        return
    roots = []
    for path in ('memo', 'memo_action'):
        if path not in fields:
            continue
        field, text = fields[path]
        if (field['source_role'] not in ('ORIGINAL_INPUT', 'USER_DEEP_INSIGHT_ANSWER')
                or field['text'] != text or not field.get('fragment_is_complete_field', True)
                or not 1 <= len(text) <= 120):
            return
        number = field['field']
        quotes = _recorded_quotes(field, origins.get(number, ()))
        if not quotes:
            return
        for clause in text.rstrip('。．.').split('。'):
            if not clause or not any(clause in q for q in quotes):
                return
        roots.append(dict(field=number, quote=text))
    if timed := time_reply(passage(roots)):
        return WrittenChoice(record, tuple(roots), timed.event, timed.action, (timed.plain,), 'paired_requests',
                             paired_topic=timed.who + 'からの' + timed.task + 'の担当時間')
    if account := _read(passage(roots)):
        answers = tuple(d.task + 'を' + d.answer for d in sorted(account.decisions, key=lambda d: d.task))
        return WrittenChoice(record, tuple(roots), account.event, account.action,
                             answers, 'paired_requests', paired_topic=account.topic)


def prefer_stated_reasons(cases):
    # An answer may give the missing reason. Choose the complete account
    # as a whole, without inventing a connection to another day's diary.
    pairs = [(case, _read(passage(case.roots))) for case in cases]
    explained = {a.key for _, a in pairs if a and a.count}
    incomplete = {case.record for case, account in pairs
                  if account and not account.count and account.key in explained}
    # A short reply may precede another record that says why the same
    # person accepted this particular shift. Prefer that complete record,
    # keeping its own citations, never transferring a reason across days.
    periods = [(case, row) for case in cases if (row := time_reply(passage(case.roots)))]
    explained_slots = {(row.who, row.task, row.period) for _, row in periods if row.reason}
    incomplete.update(case.record for case, row in periods
                      if not row.reason and (row.who, row.task, row.period) in explained_slots)
    return sorted(cases, key=lambda case: case.record in incomplete)


def _branch_title(account, different):
    # Titles are drawn on a narrow node. Name the decisions that actually
    # differ; the other answers stay in the summary and the original text.
    choices = [d for d in account.decisions if d.task in different]
    if len(choices) == 1:
        return choices[0].task + 'を' + choices[0].answer
    phrases = []
    for answer, verb in (('引き受けた', '引き受け'), ('断った', '断り')):
        items = [d.task.replace('からの依頼', 'の依頼') for d in choices if d.answer == answer]
        if items:
            phrases.append('と'.join(items) + 'を' + (verb if len(items) < len(choices) and not phrases else answer))
    return '、'.join(phrases)


def _group_comparison(pair, fixed):
    """Name the shared decisions once and explain the point of divergence."""
    a, b = pair
    title = f'{a.work}を頼まれたときの返事' if a.work else f'{a.who}からの三つの依頼'
    shared = {d.task for d in fixed}
    different = [d.task for d in a.decisions if d.task not in shared]
    # A change in order is not a change of mind. Align on the named task
    # or requester, regardless of which answer the writer mentioned first.
    common = []
    for answer in ('引き受けた', '断った'):
        matches = [d for d in fixed if d.answer == answer]
        if matches:
            common.append('と'.join(d.task for d in matches) + 'はどちらのときも' + matches[0].polite + '。')
    if a.work and not shared:
        people = [task.removesuffix('からの依頼') for task in different]
        criterion = f'{people[0]}からの依頼も{people[1]}からの依頼も、引き受けたときと断ったときがありました。'
    else:
        criterion = ''.join(common) + 'と'.join(different) + 'については返事が分かれました。'
    brief = detail = criterion
    labels, titles, summaries = [], [], []
    for i, account in enumerate(pair):
        summary, changes = [], []
        for d in account.decisions:
            last = d is account.decisions[-1] and account.when
            if last and account.changed:
                first = '引き受けました' if account.prior == '引き受けた' else '断りました'
                sentence = f'{d.task}はいったん{first}。{account.when}、{d.because}{d.polite}。'
            else:
                sentence = ('訂正後の記録では、' if last else '') + d.summary + '。'
            summary.append(sentence)
            if d.task not in shared or d.reason or last:
                changes.append(sentence)
        labels.append('／'.join(d.task + 'は' + d.answer for d in account.decisions))
        titles.append(_branch_title(account, different))
        summaries.append(''.join(summary))
        brief += ('一方の記録では、' if not i else 'もう一方では、') + ''.join(changes)
    # Compare one decision at a time. Reasons for a shared reply can
    # differ too, and must not be assigned to the varying reply.
    contexts = [[REQUESTS_EDGE, s] for s in summaries]
    if (a.when or b.when or not (a.count or b.count)
            or any(d.reason for r in pair for d in r.decisions if d.task in shared)):
        detail = brief
    else:
        other = {d.task: d for d in b.decisions}
        for left in a.decisions:
            if left.task in shared:
                continue
            right = other[left.task]
            if left.reason and right.reason and len(different) == 1:
                contexts = [['選んだ理由', d.reason] for d in (left, right)]
            if left.reason and right.reason and len(different) > 1:
                detail += (f'{left.task}は、{left.because}{left.answer}ときと、'
                           f'{right.because}{right.answer}ときがありました。')
            else:
                for d in (left, right):
                    if d.reason:
                        detail += f'{d.task}を{d.answer}のは、{d.reason}からです。'
                    else:
                        detail += f'{d.task}を{d.answer}理由は、この記録には書かれていません。'
    if (len(title) > 60 or max(map(len, labels + titles)) > 52 or max(map(len, summaries)) > 160
            or max(len(brief), len(detail)) > 360):
        return
    return dict(title=title, criterion=criterion, description=brief, detail=detail, labels=labels,
                choice_titles=titles, choice_summaries=summaries, flow_titles=titles, flow_summaries=summaries,
                contexts=contexts)


_SETTINGS = ('仕事', '趣味', '学習', '学校', '家庭', '人間関係', '生活')


def _time_contrast(pair):
    # Match a change in availability for the same task, never two
    # unrelated mentions of time elsewhere in the records.
    if any(row.when or row.work or len(row.decisions) != 2 for row in pair):
        return
    other = {d.task: d for d in pair[1].decisions}
    for x in pair[0].decisions:
        y = other.get(x.task)
        if y and x.answer != y.answer and '時間' in x.reason and _REASON.fullmatch(x.reason):
            for yes, no in (('あった', 'なかった'), ('取れた', '取れなかった')):
                if x.reason.endswith((yes, no)) and y.reason.endswith((yes, no)):
                    stem = x.reason.removesuffix(yes).removesuffix(no)
                    if {x.reason, y.reason} == {stem + yes, stem + no}:
                        return stem + ('ある' if yes == 'あった' else '取れる') + 'かどうか'


def _settings(categories, labels, heading):
    # A single category can name the setting. Never use it to select a
    # reason, an addressee or a decision. Re-read only the saved labels.
    contexts = ['', '']
    if categories:
        for i, labels_for_entry in enumerate(categories):
            if not labels_for_entry:
                continue
            candidates = set(labels_for_entry)
            if len(candidates) == 2:
                candidates.discard('人間関係')
            if len(candidates) == 1 and candidates.issubset(_SETTINGS):
                contexts[i] = next(iter(candidates))
    elif labels:
        contexts = [next((c for c in _SETTINGS if label.startswith(c + 'で')), '') for label in labels]
        if heading and not any(contexts):
            contexts = [next((c for c in _SETTINGS if heading.startswith(c + 'で')), '')] * 2
    return contexts


def _same_answers(pair, contexts, other):
    """Show a different reason for a particular reply only when both were stated."""
    a, b = pair
    if (a.when or b.when or not all(contexts) or contexts[0] == contexts[1]
            or not a.decisions[0].requester):
        return
    differences = [d for d in a.decisions if d.reason and other[d.task].reason
                   and d.reason != other[d.task].reason]
    if len(differences) != 1:
        return
    target, = differences
    stable = next(d for d in a.decisions if d != target)
    if stable.reason or other[stable.task].reason:
        return
    label = f'{target.requester}から頼まれた{target.task}'
    also = f'{stable.requester}から頼まれた{stable.task}'
    criterion = f'{label}は二度とも{target.polite}。'
    titles, summaries, reasons = [], [], []
    clauses = []
    for decision, setting in zip((target, other[target.task]), contexts, strict=True):
        titles.append(f'{setting}で{label}を{target.answer}')
        summaries.append(f'{setting}では、{decision.reason}ので{label}を{target.polite}。{also}は{stable.polite}。')
        reasons.append([target.task + 'を' + target.answer + '理由', decision.reason])
        clauses.append(f'{setting}では{decision.reason}から')
    brief = criterion + '、'.join(clauses) + f'です。{also}は、二度とも{stable.polite}。'
    detail = (f'{also}は二度とも{stable.polite}。{label}を二度とも{target.answer}理由は、'
              f'場面によって違いました。{clauses[0]}で、{clauses[1]}です。')
    if max(map(len, titles)) > 52 or max(map(len, summaries)) > 160 or len(brief) > 160:
        return
    return dict(title=f'{label}を{target.answer}理由', criterion=criterion, description=brief,
                detail=detail, labels=titles, choice_titles=titles, choice_summaries=summaries,
                flow_titles=titles, flow_summaries=summaries, contexts=reasons)


def _contextual_pair(pair, contexts):
    """Compare two replies on each occasion without swapping the people or roles."""
    a, b = pair
    if (any(len(row.decisions) != 2 or row.work or row.when == '訂正' for row in pair)
            or {x.task for x in a.decisions} != {x.task for x in b.decisions}):
        return
    other = {d.task: d for d in b.decisions}
    changed = [d for d in a.decisions if d.answer != other[d.task].answer]
    if not changed:
        return _same_answers(pair, contexts, other)
    same = contexts[0] == contexts[1]
    setting = contexts[0] + 'で' if same and contexts[0] else ''
    leads = [c + 'では、' if c and not same else '' for c in contexts]
    named = bool(a.decisions[0].requester)
    # Maps already saved with person-only replies must reproduce the
    # exact heading, labels and description used at admission.
    by_task = a.by_task or b.by_task
    subjects = 'と'.join(d.task for d in a.decisions)
    title = setting + (a.who + 'から' if a.who and a.who == b.who else '') + subjects + 'を頼まれたときの返事'
    initial = any(row.when for row in pair)
    if initial:
        if not all(row.changed and row.prior == '引き受けた' and row.decisions[0].answer == row.prior
                   and not row.decisions[0].reason and row.decisions[1].answer != row.prior for row in pair):
            return
        criterion = f'どちらのときも、最初は{subjects}を引き受けました。'
    elif len(changed) == 1:
        kept = next(d for d in a.decisions if d not in changed)
        actor = f'{kept.requester}から頼まれた' if by_task else ''
        place = setting + 'は、' if by_task and setting else ''
        criterion = f'{place}{actor}{kept.task}は二度とも{kept.polite}。'
    elif all(len({d.answer for d in row.decisions}) == 1 for row in pair):
        criterion = f'{subjects}を両方とも引き受けたときと、両方とも断ったときがありました。'
    else:
        criterion = f'{subjects}のどちらを引き受けたかは、場面によって違いました。'
    summaries, titles, details, choices, reasons = [], [], [], [], []
    for i, (lead, row) in enumerate(zip(leads, pair, strict=True)):
        left, right = row.decisions
        reference = lead.replace('では、', 'で') + row.who
        if initial:
            verb = '辞退した' if row.action.startswith('辞退') else '断った'
            polite = '辞退しました' if verb == '辞退した' else '断りました'
            # Retain both decisions even when a reason was given only for the change.
            when = '翌日に' if row.when == '翌日' else 'その後'
            intro = f'{reference}から頼まれたときは、' if a.who != b.who or lead else ('一度は' if not i else 'もう一度は')
            cue = f'{row.when}、{right.because}' if right.reason else when
            brief = f'{intro}{cue}{right.task}だけ{polite}。'
            node = f'{reference}から頼まれた{left.task}は引き受けたまま、{when}{right.task}だけ{verb}'
            summary = (f'{reference}から頼まれた{left.task}と{right.task}を引き受けました。'
                       f'{row.when}、{right.because}{right.task}だけ{polite}。')
            if right.reason:
                later = '翌日に' if row.when == '翌日' else 'あとから'
                details.append(f'{reference}から頼まれた{right.task}だけを{later}{verb}のは、{right.reason}からです。'
                               f'{left.task}はそのまま引き受けました。')
                reasons.append(['返事を変えた理由', right.reason])
            else:
                details.append(f'{intro}{when}{right.task}だけ{polite}。')
                reasons.append(['引き受けたままの役目', left.task])
        else:
            # Mention the accepted task first, independent of input order.
            first, last = sorted(row.decisions, key=lambda d: d.answer != '引き受けた')
            one = f'{first.requester or row.who}から頼まれた{first.task}'
            two = f'{last.requester}から頼まれた{last.task}' if named else last.task
            summary = f'{lead}{one}は{first.because}{first.polite}。{two}は{last.because}{last.polite}。'
            if not first.reason and not last.reason and first.answer != last.answer:
                summary = f'{lead}{one}を引き受け、{two}を断りました。'
            node = f'{lead}{one}を{first.answer}／{two}を{last.answer}'
            if by_task and setting:
                summary = f'{setting}は、' + summary
                node = f'{setting}は、' + node
            if len(changed) == 1 and not kept.reason and not other[kept.task].reason and (not named or by_task):
                decision = next(d for d in row.decisions if d.task == changed[0].task)
                if by_task:
                    brief = f'{lead}{decision.requester}から頼まれた{decision.task}は、{decision.because}{decision.polite}。'
                else:
                    brief = f'{lead}{decision.because}{row.who}から頼まれた{decision.task}を{decision.polite}。'
                reasons.append([f'{decision.task}を{decision.answer}理由', decision.reason]
                               if decision.reason else [REQUESTS_EDGE, summary])
            else:
                brief = summary
                # Put the reason beside its own task; never label the
                # entire summary as a single reason for both replies.
                notes = [f'{d.task}を{d.answer}のは、{d.reason}からです' for d in (first, last) if d.reason]
                if notes:
                    reasons.append(['返事の理由', '。'.join(notes) + '。'])
                elif named:
                    reasons.append(['頼まれた役目', f'{first.requester}からは{first.task}、{last.requester}からは{last.task}'])
                else:
                    reasons.append([REQUESTS_EDGE, summary])
            details.append(brief)
        summaries.append(summary)
        titles.append(node)
        choices.append(brief)
    brief = criterion + ''.join(choices)
    detail = criterion + ''.join(details)
    if initial:
        if not (a.count or b.count) and a.who == b.who and not any(leads) and a.when == b.when:
            first, last = a.decisions[-1].task, b.decisions[-1].task
            event = '翌日に' if a.when == '翌日' else 'その後に'
            brief = criterion + f'一度は{event}{first}だけを、もう一度は{event}{last}だけを辞退しました。'
            detail = (criterion + f'{event}{first}を辞退したときは{last}を、'
                      f'{last}を辞退したときは{first}を引き受けたままでした。')
        elif not (a.count or b.count):
            detail += 'どちらのときも、もう一つの役目は引き受けたままでした。'
    elif len(changed) == 1:
        left = changed[0]
        right = other[left.task]
        if time := _time_contrast(pair):
            contrast = f'{left.task}の返事を分けたのは、{time}でした。'
            if ((not named or by_task) and same and a.who == b.who and kept.answer == '引き受けた'
                    and not kept.reason and not other[kept.task].reason):
                yes, no = sorted((left, right), key=lambda d: d.answer == '断った')
                actor = f'{left.requester}から頼まれた' if named else ''
                brief = (criterion + f'{actor}{left.task}は、{no.reason}ときは断り、'
                         f'{yes.reason}ときは引き受けました。')
                if by_task:
                    contrast = f'{left.requester}から{left.task}を頼まれたときは、{time}で返事が変わりました。'
                detail = (criterion + contrast + f'{no.reason}ときは{kept.task}だけを引き受け、'
                          f'{yes.reason}ときは{left.task}も引き受けました。')
            else:
                detail = criterion + contrast + ''.join(details)
        elif by_task and not same and all(contexts) and not kept.reason and not other[kept.task].reason:
            yes, no = sorted(range(2), key=lambda i: (left, right)[i].answer == '断った')
            accepted, declined = (left, right)[yes], (left, right)[no]
            topic = f'{left.requester}から頼まれた{left.task}'
            brief = (criterion + f'{topic}は、{contexts[no]}では{declined.because}断り、'
                     f'{contexts[yes]}では{accepted.because}引き受けました。')
            detail = criterion + f'一方、{topic}への返事は場面によって違いました。'
            for i, d in enumerate((left, right)):
                detail += f'{contexts[i]}で{d.answer}のは、{d.reason}からです。' if d.reason else f'{leads[i]}{d.polite}。'
        elif (not named and left.reason and right.reason and not kept.reason and not other[kept.task].reason
              and (a.who != b.who or not same)):
            detail = criterion
            for lead, row, d in zip(leads, pair, (left, right), strict=True):
                setting = lead.replace('では、', 'で')
                detail += f'{setting}{row.who}から頼まれた{d.task}を{d.answer}のは、{d.reason}からです。'
        else:
            detail = criterion + f'{left.task}は、引き受けたときと断ったときがありました。' + ''.join(details)
    elif all(sum(d.answer == '引き受けた' for d in row.decisions) == 1 for row in pair):
        yes = [d for row in pair for d in row.decisions if d.answer == '引き受けた']
        no = [d for row in pair for d in row.decisions if d.answer == '断った']
        if not named and yes[0].reason and yes[0].reason == yes[1].reason and no[0].reason == no[1].reason:
            settings = [lead.removesuffix('、') + row.who + 'から頼まれた' + y.task for lead, row, y in zip(leads, pair, yes, strict=True)]
            detail = (f'{settings[0]}を、{settings[1]}を引き受けました。'
                      f'役目は違っても、どちらも{yes[0].reason}ことが決め手でした。')
            if no[0].reason:
                detail += f'もう一つの役目を断ったのは、二度とも{no[0].reason}からです。'
        elif named and not (a.count or b.count):
            first, last = a.decisions
            detail = (f'二度とも{first.requester}からは{first.task}を、{last.requester}からは{last.task}を頼まれました。'
                      f'{leads[0] or "一度は"}{yes[0].task}を引き受けて{no[0].task}を断り、'
                      f'{leads[1] or "もう一度は"}{yes[1].task}を引き受けて{no[1].task}を断りました。')
        else:
            detail = ''.join(details) + f'{subjects}で、引き受けた役目が入れ替わっていました。'
    else:
        accepted, declined = sorted(range(2), key=lambda i: pair[i].decisions[0].answer == '断った')
        detail = summaries[accepted] + summaries[declined] + f'{subjects}については、そのつど二つとも同じ返事をしていました。'
    if max(map(len, titles)) > 52 or len(title) > 60 or len(brief) > 160 or len(detail) > 360:
        return
    return dict(title=title, criterion=criterion, description=brief, detail=detail, labels=titles,
                choice_titles=titles, choice_summaries=summaries, flow_titles=titles, flow_summaries=summaries,
                contexts=reasons)


def comparison(explanations, *, categories=None, labels=None, heading=None):
    pair = [_read(s) for s in explanations]
    if len(pair) != 2 or (categories and len(categories) != 2) or (labels and len(labels) != 2):
        return
    if not all(pair):
        return _period_comparison(explanations, _settings(categories, labels, heading))
    a, b = pair
    if a.topic != b.topic:
        return
    contexts = _settings(categories, labels, heading)
    if (a.who != b.who or a.decisions[0].requester or any(row.action.startswith('辞退') for row in pair)
            or all(contexts) and contexts[0] != contexts[1] or any(contexts) and _time_contrast(pair)):
        fresh = _contextual_pair(pair, contexts)
        if fresh or a.who != b.who or a.decisions[0].requester:
            return fresh
    second = {d.task: d for d in b.decisions}
    fixed = [d for d in a.decisions if second[d.task].answer == d.answer]
    if len(a.decisions) == 3 or a.work:
        if len(fixed) != len(a.decisions):
            return _group_comparison(pair, fixed)
        return
    title = re.sub(r'ました$', 'た', _SELF.sub('', a.event, count=1)) + 'ときの返事'
    both_changed = (a.changed and b.changed and a.when == b.when and a.prior == b.prior
                    and all(r.decisions[0].answer == r.prior and not r.decisions[0].reason for r in pair))
    simple = len(fixed) == 1 and not (a.when or b.when) and all(
        not d.reason for r in pair for d in r.decisions if d.task == fixed[0].task)
    if len(fixed) == 2:
        # Compare reasons only when both were written about the very same
        # decision. An omitted reason or a change in order proves nothing.
        if a.when or b.when or not any(d.reason and second[d.task].reason
                                      and d.reason != second[d.task].reason for d in fixed):
            return
        first, last = fixed
        if first.answer == last.answer:
            criterion = f'どちらの記録でも、{first.task}と{last.task}を{first.polite}。'
        else:
            verb = '引き受け' if first.answer == '引き受けた' else '断り'
            criterion = f'どちらの記録でも、{first.task}は{verb}、{last.task}は{last.polite}。'
    elif fixed:
        other = next(d.task for d in a.decisions if d != fixed[0])
        criterion = f'{fixed[0].task}はどちらのときも{fixed[0].polite}。{other}については返事が分かれました。'
    elif both_changed:
        criterion = (f'二つの記録に共通するのは、最初は両方とも{a.prior}ことです。'
                     + (f'{a.when}に返事を変えた用件は異なりました。'
                        if a.when == '翌日' else 'その後に返事を変えたのは、それぞれ別の用件でした。'))
    else:
        criterion = 'どちらの用件も、二つの記録で返事が異なりました。'
    detail = brief = criterion
    labels, titles, summaries, contexts = [], [], [], []
    for i, account in enumerate(pair):
        left, right = account.decisions
        label = f'{left.task}は{left.answer}／{right.task}は{right.answer}'
        if len(fixed) == 2:
            # Free shows only the replies. Distinguish the two records
            # without putting the detailed reasons into that figure.
            label = ('一方の記録では、' if not i else 'もう一方の記録では、') + label
        sentence = f'{left.summary}。{right.summary}。'
        note = '訂正後の記録では、' if account.when == '訂正' else ''
        if account.changed:
            answer = '引き受けました' if account.prior == '引き受けた' else '断りました'
            start = f'いったん両方とも{answer}' if left.answer == account.prior and not left.reason else (
                f'{left.summary}。{right.task}はいったん{answer}')
            sentence = f'{start}。{account.when}、{right.because}{right.task}を{right.polite}。'
        summary = note + sentence
        lead = '一方では、' if not i else 'もう一方では、'
        if both_changed:
            # Keep the cause with the task whose answer changed, never
            # with the original agreement or the task still accepted.
            brief += f'{lead}{right.because}{right.task}を{right.polite}。'
            if right.reason:
                detail += f'{right.task}を{right.answer}のは、{right.reason}からです。'
            else:
                detail += f'{lead}{right.task}を{right.polite}。'
        elif simple:
            difference = next(d for d in account.decisions if d.task == other)
            brief += f'{lead}{difference.because}{difference.polite}。'
            if difference.reason:
                detail += f'{other}を{difference.answer}のは、{difference.reason}からです。'
            else:
                detail += f'{lead}{other}を{difference.polite}。'
        else:
            brief += lead + summary
            detail += lead + summary
        labels.append(label)
        timing = f'{account.when}、' if account.changed else ('訂正後、' if account.when else '')
        titles.append(f'{left.task}は{left.because}{left.answer}／{timing}{right.task}は{right.because}{right.answer}')
        summaries.append(summary)
        contexts.append([REQUESTS_EDGE, summary])
    if not fixed and not (a.when or b.when):
        accepted = [d for r in pair for d in r.decisions if d.answer == '引き受けた']
        declined = [d for r in pair for d in r.decisions if d.answer == '断った']
        if (len(accepted) == len(declined) == 2 and accepted[0].task != accepted[1].task
                and DUTY.fullmatch(accepted[0].reason) and accepted[0].reason == accepted[1].reason
                and declined[0].reason and declined[0].reason == declined[1].reason
                and accepted[0].reason != declined[0].reason):
            yes, no = accepted[0].reason, declined[0].reason
            criterion = f'{accepted[0].task}を引き受けたときも、{accepted[1].task}を引き受けたときも、理由は{yes}ことです。'
            brief = criterion + f'もう一つの用件は、{no}ので断りました。'
            detail = (f'一方では{accepted[0].task}を、もう一方では{accepted[1].task}を引き受けました。'
                      f'引き受けた用件は入れ替わっても、{yes}ことが共通しています。'
                      f'{declined[0].task}を断ったのも、{declined[1].task}を断ったのも、{no}からです。')
    if (len(title) > 60 or any(len(label) > 52 for label in labels)
            or max(len(brief), len(detail)) > 360 or max(map(len, summaries)) > 160):
        return
    titles = [title if len(title) <= 52 else label for title, label in zip(titles, labels)]
    return dict(title=title, criterion=criterion, description=brief, detail=detail, labels=labels,
                choice_titles=titles, flow_titles=titles, flow_summaries=summaries, contexts=contexts)


def plan_guidance(material):
    """Keep each task and its final answer in the same recorded observation."""
    from .semantic_admission import _semantic_qualification_spans

    if len(material['records']) not in (2, 3):
        return ''
    passages, accounts = [], []
    for row in material['records']:
        parts = []
        for field in material['fields']:
            if field['record'] != row['record']:
                continue
            if (field['source_role'] != 'ORIGINAL_INPUT' or field['field_path'] not in ('memo', 'memo_action')
                    or not field.get('fragment_is_complete_field', True)):
                return ''
            text = field['text']
            spans = _semantic_qualification_spans(text)
            if ''.join(spans) != text:
                return ''
            parts.extend((field['field'], span) for span in spans)
        if not 2 <= len(parts) <= 5:
            return ''
        passages.append(parts)
    if len(passages) == 3:
        # Three responses to one request can include an exception to
        # the pattern in the first two. Preserve all reasons separately.
        if (len(material['fields']) != 3 or material.get('emlis_source_materials')
                or material.get('received_answer_plan') or material.get('map_corrections')):
            return ''
        from .reply_anchors import _opening, _UNCERTAIN, _PERSON
        texts = [''.join(span for _, span in parts) for parts in passages]
        opened = [_opening(line) for line in texts]
        if (not all(opened) or len({op[:2] for op in opened}) != 1
                or not all(len(row) == 2 for row in passages)):
            return ''
        for request, reply in passages:
            if (not request[1].endswith(('頼まれた。', '依頼された。'))
                    or _UNCERTAIN.search(reply[1]) or _PERSON.search(reply[1])
                    or not re.fullmatch(r'(?:今回は)?(?:私は)?[一-龥々ァ-ヶーぁ-ん]{2,36}ので(?:私は)?(?:引き受けた|断った)。?', reply[1])
                    or reply[1].count('私は') != 1):
                return ''
        return _plan_nodes(material, passages,
                           ' 三つの記録をそれぞれ独立に読みます。n1はrecord 1、n2はrecord 2、n3はrecord 3の'
                           '依頼と本人の返事・理由だけを各1 unitで選びます。同じ依頼でも理由を他の日に移さないでください。',
                           prefer_request=True)
    # Similar vocabulary can lead the planner to put both records in
    # n1, then quote the two tasks again in n2. Bind each request to its
    # own response. This guides source selection only, not the comparison.
    if (len(material['fields']) == 2 and not material.get('emlis_source_materials')
            and not material.get('received_answer_plan') and not material.get('map_corrections')):
        from .reply_anchors import _opening
        texts = [''.join(span for _, span in parts) for parts in passages]
        opened = [_opening(text) for text in texts]
        if (all(opened) and opened[0][0] == opened[1][0] and opened[0][1] != opened[1][1]
                and all(re.fullmatch(r'[^。「」『』！？\n]{3,64}(?:頼まれた|依頼された)。'
                                     r'(?:私|僕|わたし)(?:は|が)(?:引き受けた|断った)。?', line)
                        for line in texts)):
            return _plan_nodes(material, passages,
                               ' 記録ごとに依頼の文言が異なります。各依頼とその直後の返事を同じノードに残し、'
                               '別の記録の返事を混ぜず、二つの用件が同じだと決めないでください。'
                               'n1はrecord 1だけ、n2はrecord 2だけで各1 unitです。', prefer_request=True)
    accounts = [_read(''.join(span for _, span in parts)) for parts in passages]
    if not any(accounts) and any(len({field for field, _ in parts}) > 1 for parts in passages):
        # A reply in the action field can be detached from the original
        # request in the memo, especially when the two memos are identical.
        accounts = [''.join(span for _, span in parts) for parts in passages]
        if _period_comparison(accounts, ['', '']):
            return _plan_nodes(material, passages,
                               ' 各記録の依頼、引き受けた時間帯や断ったこととその理由を、記録ごとに同じノードに残します。'
                               '同じ文でも記録番号が違えば別の依頼です。')
        from .deferred_replies import _read as read_deferred
        a, b = map(read_deferred, accounts)
        if not a or not b or not (a.checked or b.checked) or a.task != b.task or a.accepted == b.accepted:
            return ''
        return _plan_nodes(material, passages,
                           ' 各記録の依頼、保留、翌日の確認や相談と返事を、記録ごとに同じノードに残します。'
                           '同じ文でも記録番号が違えば別の依頼です。')
    if not all(accounts):
        return ''
    opening = ' 二つの用件を同時に頼まれています。依頼と、それぞれの用件への本人の返事を末尾まで残します。'
    if all(account.decisions[0].requester for account in accounts):
        opening = ' 二人から別々の用件を頼まれています。誰から何を頼まれたかと、その人への本人の返事を最後まで残します。'
    elif any(account.work or len(account.decisions) == 3 for account in accounts):
        if accounts[0].topic != accounts[1].topic or accounts[0].who != accounts[1].who:
            return ''
        opening = (' 同じ作業を別々の人から頼まれています。頼んだ人と、その直後の本人の返事を照合します。'
                   if accounts[0].work else ' 三つの用件を頼まれています。用件ごとに本人の返事を末尾まで残します。')
    return _plan_nodes(material, passages, opening)


def _plan_nodes(material, passages, opening, *, prefer_request=False):
    import json
    from analysis_plan_source_choices import prepare

    _, choices, _ = prepare(material)
    cues = {}
    for (field, cue), sentence in choices.items():
        # A time marker can be a valid alias for the whole sentence,
        # but the actual task is a better cue when both days start alike.
        if prefer_request and ('頼まれ' in cue or '依頼され' in cue):
            cues[(field, sentence)] = cue
        else:
            cues.setdefault((field, sentence), cue)
    nodes = []
    for index, parts in enumerate(passages, 1):
        if any(key not in cues for key in parts):
            return ''
        evidence = [dict(quote=cues[key], field=key[0]) for key in parts]
        units = [dict(evidence=evidence[i:i+4]) for i in range(0, len(evidence), 4)]
        nodes.append(dict(node_id=f'n{index}', units=units))
    return (opening + '先の返事だけを繰り返さず、各文を一度ずつ順に選ぶと、nodesは次の通りです。'
            + json.dumps(nodes, ensure_ascii=False, separators=(',', ':')))
