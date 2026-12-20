"""Compare both answers to the same two requests without sharing their reasons."""
from dataclasses import dataclass
import re

from .acceptance_reasons import is_acceptance_motive
from .deferred_replies import _FINAL
from .ordinary_choice_evidence import (
    _COMPANION, _PLAN_CHANGE, _REPLY_STATE, _REQUEST_TARGET, _SELF, _SELF_REFERENCE, WrittenChoice,
)
from .reply_sequence import passage


REQUESTS_EDGE = '用件ごとの返事'
_NOUN = rf'(?:{_REQUEST_TARGET}|[一-鿿々]{{1,8}}(?:作り|集め|出し|運び|並べ|配り))'
_TASK = rf'{_NOUN}(?:の{_NOUN})?'
_PAIR = re.compile(
    rf'(?:(?P<actor>{_SELF_REFERENCE})は、?)?'
    rf'(?P<who>(?:{_COMPANION}|店長|部長|課長|先生|担当者|顧客|お客さん))(?:から|に)'
    rf'(?P<first>{_TASK})と(?P<second>{_TASK})を(?:頼まれ|依頼され)(?:た|ました)')
_REPLY = r'(?:引き受け(?:た|ました)|断(?:った|りました))'
_ME = rf'(?:(?P<actor>{_SELF_REFERENCE})は、?)?'
_WHY = r'(?:(?P<reason>[^。、]{2,36})(?:ので|から)、?)?'
_BOTH = re.compile(_ME + rf'(?:いったん|一度|最初は)?(?:両方(?:とも)?|二つとも|どちらも)(?:を)?(?P<reply>{_REPLY})')
_ANSWER = re.compile(
    r'(?:(?P<when>翌日|次の日|その後|後で|あとで|訂正)(?:に|は)?、?)?'
    + _ME + _WHY + rf'(?P<task>{_TASK})(?P<only>だけ)?(?P<mark>を|は|も)?、?'
    + _WHY.replace('<reason>', '<after>') + rf'(?P<reply>{_REPLY})')
_REASON = re.compile(
    r'(?:準備|練習|移動|勉強|作業)(?:を?する|に使える)?時間が(?:あった|なかった|取れた|取れなかった)'
    r'|(?:時間|経験|人手|体力)が(?:あった|なかった|足りなかった)'
    r'|(?:時間|体力|予定)に余裕が(?:あった|なかった)|(?:時間|日程|予定|都合)が(?:合った|合わなかった)')


def request_pair(text):
    return _PAIR.fullmatch(text.split('。', 1)[0]) if 'と' in text else None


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

    @property
    def topic(self):
        return 'と'.join(sorted(d.task for d in self.decisions))

    @property
    def key(self):
        return self.who, tuple(sorted((d.task, d.answer) for d in self.decisions)), self.when, self.prior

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
    rows = text.removesuffix('。').split('。')
    if not 3 <= len(rows) <= 4 or not (event := _PAIR.fullmatch(rows[0])):
        return
    tasks = event['first'], event['second']
    if (tasks[0] == tasks[1] or any(
            task in ('両方', '片方', '一方', '前者', '後者', '訂正', '変更', '一件', '二件')
            or re.match(r'^(?:仮定|架空|訂正|以下|例文)', task) for task in tasks)):
        return
    actors = {event['actor']} - {None}
    decisions = {}
    when = prior = ''
    last = None
    for n, row in enumerate(rows[1:], 1):
        if n == 1 and (both := _BOTH.fullmatch(row)):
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
        if reason and not (_FINAL.fullmatch(reason) or _PLAN_CHANGE.fullmatch(reason)
                           or _REPLY_STATE.fullmatch(reason) or _REASON.fullmatch(reason)
                           or is_acceptance_motive(reason)):
            return
        answer = _answer(item['reply'])
        if item['mark'] == 'も' and (len(decisions) != 1 or item['only']
                                    or next(iter(decisions.values())).answer != answer):
            return
        if item['when']:
            # Only a later, named replacement can displace a recorded
            # answer. Do not discard a reason supplied for the first answer.
            if (n != len(rows) - 1 or len(decisions) != 2 or decisions[name].reason
                    or decisions[name].answer == answer):
                return
            when = {'次の日': '翌日', '後で': 'その後', 'あとで': 'その後'}.get(item['when'], item['when'])
            prior = decisions[name].answer
        elif name in decisions or item['only']:
            return
        decisions[name] = _Decision(name, reason, answer)
        last = item
    if len(actors) != 1 or len(decisions) != 2 or last is None:
        return
    # Keep a revision last even if it addressed the first task mentioned.
    last_decision = decisions.pop(last['task'])
    return _Account(event['who'], rows[0], (*decisions.values(), last_decision), when, prior, last['reply'])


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
        quotes = origins.get(number, ())
        if not quotes or any(mode != 'RECORDED' for mode, _ in quotes):
            return
        for clause in text.rstrip('。．.').split('。'):
            if not clause or not any(clause in q for _, q in quotes):
                return
        roots.append(dict(field=number, quote=text))
    if account := read_request_pair(passage(roots)):
        answers = tuple(d.task + 'を' + d.answer for d in sorted(account.decisions, key=lambda d: d.task))
        return WrittenChoice(record, tuple(roots), account.event, account.action,
                             answers, 'paired_requests', paired_topic=account.topic)


def prefer_stated_reasons(cases):
    # An answer may give the missing reason. Choose the complete account
    # as a whole, without inventing a connection to another day's diary.
    pairs = [(case, read_request_pair(passage(case.roots))) for case in cases]
    explained = {a.key for _, a in pairs if a and a.count}
    incomplete = {case.record for case, account in pairs
                  if account and not account.count and account.key in explained}
    return sorted(cases, key=lambda case: case.record in incomplete)


def comparison(explanations):
    pair = [read_request_pair(s) for s in explanations]
    if len(pair) != 2 or not all(pair):
        return
    a, b = pair
    if a.topic != b.topic or a.who != b.who:
        return
    second = {d.task: d.answer for d in b.decisions}
    fixed = [d for d in a.decisions if second[d.task] == d.answer]
    if len(fixed) == 2:
        return
    title = re.sub(r'ました$', 'た', _SELF.sub('', a.event, count=1)) + 'ときの返事'
    both_changed = (a.changed and b.changed and a.when == b.when and a.prior == b.prior
                    and all(r.decisions[0].answer == r.prior and not r.decisions[0].reason for r in pair))
    simple = bool(fixed) and not (a.when or b.when) and all(
        not d.reason for r in pair for d in r.decisions if d.task == fixed[0].task)
    if fixed:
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
    passages = []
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
        if not 3 <= len(parts) <= 4 or not read_request_pair(''.join(span for _, span in parts)):
            return ''
        passages.append(parts)
    _, choices, _ = prepare(material)
    cues = {}
    for (field, cue), sentence in choices.items():
        cues.setdefault((field, sentence), cue)
    nodes = []
    for index, parts in enumerate(passages, 1):
        if any(key not in cues for key in parts):
            return ''
        evidence = [dict(quote=cues[key], field=key[0]) for key in parts]
        nodes.append(dict(node_id=f'n{index}', units=[dict(evidence=evidence)]))
    return (' 二つの用件を同時に頼まれています。依頼と、それぞれの用件への本人の返事を末尾まで残します。'
            '先の返事だけを繰り返さず、各文を一度ずつ順に選ぶと、nodesは次の通りです。'
            + json.dumps(nodes, ensure_ascii=False, separators=(',', ':')))
