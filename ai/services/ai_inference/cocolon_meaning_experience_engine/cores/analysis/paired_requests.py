"""Keep the answers to distinct requests and their stated reasons together."""
from dataclasses import dataclass, replace
import re

from ...request_reason_revision import read_reason_revision
from .acceptance_reasons import DUTY, is_acceptance_motive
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
    + _WHY.replace('<reason>', '<after>') + rf'(?P<reply>{_REPLY})')
_SINGLE = re.compile(
    _ME + rf'(?P<who>{_REQUESTER})(?:から|に)(?P<also>も)?(?P<task>{_TASK})' + _REQUEST)
_SINGLE_REPLY = re.compile(
    _ME + _WHY + rf'(?:(?P<task>{_TASK})(?:を|は)、?)?(?P<reply>{_REPLY})')
_REASON = re.compile(
    r'(?:準備|練習|移動|勉強|作業)(?:を?する|に使える)?時間が(?:あった|なかった|取れた|取れなかった)'
    r'|(?:時間|経験|人手|体力)が(?:あった|なかった|足りなかった)'
    r'|(?:時間|体力|予定)に余裕が(?:あった|なかった)|(?:時間|日程|予定|都合)が(?:合った|合わなかった)')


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

    @property
    def topic(self):
        names = 'と'.join(sorted(d.task for d in self.decisions))
        return f'{self.work}：{names}' if self.work else names

    @property
    def key(self):
        return self.who, self.work, tuple(sorted((d.task, d.answer) for d in self.decisions)), self.when, self.prior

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
        if reason and not _known_reason(reason):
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


def read_requesters(text):
    """Each reply must immediately follow its own fully named request."""
    rows = text.removesuffix('。').split('。')
    if len(rows) != 4:
        return
    people, tasks, actors, decisions = set(), set(), set(), []
    for event, answer in zip(rows[::2], rows[1::2]):
        received, reply = _SINGLE.fullmatch(event), _SINGLE_REPLY.fullmatch(answer)
        if not received or not reply or (not people and received['also']):
            return
        task, who = received['task'], received['who']
        if (who in people or reply['task'] and task != reply['task']
                or re.match(r'^(?:仮定|架空|訂正|以下|例文|前者|後者|両方|片方)', task)):
            return
        actors.update(a for a in (received['actor'], reply['actor']) if a)
        people.add(who)
        tasks.add(task)
        reason = reply['reason'] or ''
        if len(actors) != 1 or len(tasks) != 1 or reason and not _known_reason(reason):
            return
        decisions.append(_Decision(who + 'からの依頼', reason, _answer(reply['reply'])))
    return _Account('', rows[0], tuple(decisions), '', '', reply['reply'], work=task)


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


def comparison(explanations):
    pair = [_read(s) for s in explanations]
    if len(pair) != 2 or not all(pair):
        return
    a, b = pair
    if a.topic != b.topic or a.who != b.who:
        return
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
    import json
    from analysis_plan_source_choices import prepare
    from .semantic_admission import _semantic_qualification_spans

    if len(material['records']) != 2:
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
        if not 2 <= len(parts) <= 5 or not (account := _read(''.join(span for _, span in parts))):
            return ''
        accounts.append(account)
        passages.append(parts)
    opening = ' 二つの用件を同時に頼まれています。依頼と、それぞれの用件への本人の返事を末尾まで残します。'
    if any(account.work or len(account.decisions) == 3 for account in accounts):
        if accounts[0].topic != accounts[1].topic or accounts[0].who != accounts[1].who:
            return ''
        opening = (' 同じ作業を別々の人から頼まれています。頼んだ人と、その直後の本人の返事を照合します。'
                   if accounts[0].work else ' 三つの用件を頼まれています。用件ごとに本人の返事を末尾まで残します。')
    _, choices, _ = prepare(material)
    cues = {}
    for (field, cue), sentence in choices.items():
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
