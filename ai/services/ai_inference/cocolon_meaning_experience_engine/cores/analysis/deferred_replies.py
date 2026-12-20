"""Keep the decision to wait and the answer on the following day separate."""
from dataclasses import dataclass
import re

from .ordinary_choice_evidence import (
    WrittenChoice, _FORECAST, _PLAN_CHANGE, _REPLY_EXPLANATION, _REQUEST_EVENT, _REPLY_STATE, _SELF,
    _request_reply, _schedule_basis,
)
from .reply_sequence import passage


DEFERRED_EDGE = '保留から翌日の返事まで'
_WAIT = re.compile(
    r'(?:(?:家族|夫|妻|友人|同僚|上司|担当者|仲間|両親|親|後輩|先輩)(?:に|と)相談し'
    r'|(?:(?:自分|家族|仕事|子ども|学校|当日|週末)の)?(?:予定|勤務表|日程|シフト|時間割|空き時間|都合|先約|スケジュール)(?:を確認し|を確かめ|を見)'
    r'|(?:少し|一晩|もう少し)?考え|(?:後輩|同僚|相手)にも?考える時間を残し)たかった'
    r'|(?:(?:予定|勤務表|日程)を確認|(?:家族|同僚)に相談)してから決めたかった'
    r'|(?:予定|日程|シフト|勤務時間|都合)が(?:まだ)?(?:分からなかった|わからなかった|決まっていなかった)'
    r'|(?:予定|都合|先約)を(?:まだ)?確認できていなかった')
_FINAL = re.compile(
    r'(?:先約|用事|仕事|別の予定|約束|授業|通院|家族の予定|勤務|予定)(?:があった|がなくなった|と重なった|と重なっていた|が入っていた)'
    r'|(?:自分の|家族の)?(?:予定|用事|約束|先約)と(?:時間が)?重なっていた'
    r'|(?:時間|都合)が(?:取れた|取れなかった|ついた|つかなかった|合った|合わなかった)'
    r'|(?:予定|時間)が(?:空いていた|空かなかった)|(?:予定|先約)がなかった|(?:家族|同僚)に相談できた')
_NEXT = re.compile(r'(?:。|けど、|けれど、|が、)(?:翌日|次の日)(?:には|は|に)?[、 ]*')
_LINK = re.compile(r'(?:(?P<reason>[^。、「」]+)(?:ので|から)|(?P<want>[^。、「」]+)たくて)[、 ]*')


@dataclass(frozen=True)
class _Reply:
    event: str
    task: str
    waiting: str
    reason: str
    action: str
    plain: str
    polite: str

    @property
    def accepted(self):
        return self.plain in ('引き受けた', 'お引き受けした')

    @property
    def title(self):
        return f'返事を保留し、翌日に{self.plain}'

    @property
    def stages(self):
        wait = f'{self.waiting}ので保留' if self.waiting else '返事を保留'
        later = f'{self.reason}ので' if self.reason else ''
        return f'{wait}／翌日、{later}{self.plain}'

    @property
    def summary(self):
        first = f'{self.waiting}ので、返事を保留しました。' if self.waiting else '返事を保留しました。'
        last = f'{self.reason}ので、' if self.reason else ''
        return f'{first}翌日、{last}{self.polite}。'


def _clause(text):
    # The subject in 「私が断ると、後輩が…」 belongs to the
    # prediction itself. Keep it and the qualifier, including the comma.
    if forecast := _FORECAST.match(text):
        rest = text[forecast.end():]
        if rest.startswith(('ので', 'から')):
            return forecast[0], rest[2:].lstrip('、，, ')
    text = _SELF.sub('', text, count=1)
    text = re.sub(r'^(?:いったん|一度|一旦|その日は|その場では)[、 ]*', '', text)
    if after := _REPLY_EXPLANATION.fullmatch(text):
        return after['why'], after['reply']
    link = _LINK.match(text)
    if not link:
        return '', text
    reason = link['reason'] or link['want'] + 'たかった'
    return reason, text[link.end():]


def _read(text):
    event = _REQUEST_EVENT.match(text)
    if not event or not text[event.end():].startswith('。'):
        return
    parts = _NEXT.split(text[event.end() + 1:].rstrip('。．.'))
    if len(parts) != 2:
        return
    waiting, pause = _clause(parts[0])
    reason, action = _clause(parts[1])
    if (waiting and not (_WAIT.fullmatch(waiting) or _FORECAST.fullmatch(waiting))
            or reason and not (_FINAL.fullmatch(reason) or _PLAN_CHANGE.fullmatch(reason)
                               or _REPLY_STATE.fullmatch(reason) or _schedule_basis(reason))):
        return
    pause = re.sub(r'^(?:いったん|一度|一旦)[、 ]*', '', _SELF.sub('', pause, count=1))
    held = _request_reply(event[0], pause)
    reply = _request_reply(event[0], action)
    if (not held or not held.forms[0].endswith('保留した') or not reply
            or reply.forms[0] not in ('引き受けた', '断った', 'お断りした', 'お引き受けした')):
        return
    return _Reply(event[0], event['target'], waiting, reason, action, *reply.forms)


def deferred_choice(record, fields, origins):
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
        # The original must account for both decisions. A model selecting
        # the same sentence twice does not cover a missing answer.
        for clause in text.rstrip('。．.').split('。'):
            if not clause or not any(clause in q for _, q in quotes):
                return
        roots.append(dict(field=number, quote=text))
    if reply := _read(passage(roots)):
        return WrittenChoice(record, tuple(roots), reply.event, reply.action, (reply.plain,),
                             'deferred_replies', paired_topic=reply.task)


def prefer_stated_reasons(cases):
    # Prefer a complete account of the same decisions. Never graft a
    # reason from a later answer onto an earlier diary's evidence.
    pairs = [(case, _read(passage(case.roots))) for case in cases]
    explained = {(r.event, r.waiting, r.plain) for _, r in pairs if r.reason}
    incomplete = {case.record for case, r in pairs
                  if not r.reason and (r.event, r.waiting, r.plain) in explained}
    return sorted(cases, key=lambda case: case.record in incomplete)


def comparison(explanations):
    parsed = [_read(text) for text in explanations]
    if len(parsed) != 2 or not all(parsed):
        return
    a, b = parsed
    if a.task != b.task or a.accepted == b.accepted:
        return
    title = f'{a.task}を頼まれたときの返事'
    criterion = 'どちらもいったん返事を保留しましたが、翌日の返事は異なりました。'
    brief, detail = criterion, criterion
    common = bool(a.event == b.event and a.waiting and a.waiting == b.waiting)
    if common:
        detail += f'返事を保留したのは、どちらも{a.waiting}からです。'
    for index, r in enumerate(parsed):
        lead = '別のとき' if index and a.event == b.event else r.event.replace('ました', 'た') + 'とき'
        brief += f'{lead}は、{r.summary}'
        if common:
            side = 'もう一方では' if index else '一方では'
            basis = f'{r.reason}ので' if r.reason else ''
            detail += f'{side}、{basis}翌日に{r.polite}。'
            continue
        if r.waiting:
            detail += f'{lead}、返事を保留したのは、{r.waiting}からです。'
        if r.reason:
            detail += f'翌日に{r.plain}のは、{r.reason}からです。'
        else:
            detail += f'翌日、{r.polite}。'
    if max(len(brief), len(detail)) > 360:
        return
    labels = [r.title for r in parsed]
    # Keep the qualification intact. Long predictions fit in the expanded
    # item but clipping one in the diagram could change its meaning.
    stages = [r.stages if len(r.stages) <= 52 else r.title for r in parsed]
    return dict(title=title, criterion=criterion, description=brief, detail=detail, labels=labels,
                choice_titles=stages, flow_titles=stages, flow_summaries=[r.summary for r in parsed],
                contexts=[[DEFERRED_EDGE, r.summary] for r in parsed])
