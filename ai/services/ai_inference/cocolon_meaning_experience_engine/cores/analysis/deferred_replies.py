"""Keep the decision to wait and the answer on the following day separate."""
from dataclasses import dataclass
import re

from .ordinary_choice_evidence import (
    WrittenChoice, _FORECAST, _PLAN_CHANGE, _REPLY_EXPLANATION, _REQUEST_EVENT, _REPLY_STATE, _SELF, _SELF_REFERENCE,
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
# An action the writer actually took after waiting. A wish to check,
# a forecast or a second speaker cannot occupy this place in the account.
CHECK_BEFORE_REPLY = (
    rf'(?:(?:{_SELF_REFERENCE})[はが]、?)?'
    r'(?P<checked>(?:(?:自分|家族|仕事|子ども|学校|当日|週末)の)?'
    r'(?:予定表?|勤務表|日程|シフト|時間割|空き時間|都合|先約|スケジュール)(?:を確認し|を確かめ|を見)'
    r'|(?:家族|夫|妻|友人|同僚|上司|担当者|仲間|両親|親|後輩|先輩)(?:に|と)相談し)'
    r'(?:てから、?|た(?:あと|後)に?、?|(?:た|ました)。)')
_CHECKED = re.compile(CHECK_BEFORE_REPLY)


@dataclass(frozen=True)
class _Reply:
    event: str
    task: str
    waiting: str
    reason: str
    action: str
    plain: str
    polite: str
    checked: str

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
        step = ''
        if self.checked:
            step = self.checked + ('ました。' if self.reason else 'てから')
        return f'{first}翌日、{step}{last}{self.polite}。'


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
    text = re.sub(rf'^{_SELF_REFERENCE}は、?', '', text, count=1)
    event = _REQUEST_EVENT.match(text)
    if not event or not text[event.end():].startswith('。'):
        return
    parts = _NEXT.split(text[event.end() + 1:].rstrip('。．.'))
    if len(parts) != 2:
        return
    waiting, pause = _clause(parts[0])
    check = _CHECKED.match(parts[1])
    reason, action = _clause(parts[1][check.end():] if check else parts[1])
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
    return _Reply(event[0], event['target'], waiting, reason, action, *reply.forms, check['checked'] if check else '')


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


def _timeline(pair, settings):
    """Compare the steps that actually coincide. A check is never a motive."""
    a, b = pair
    same = a.event == b.event
    named = all(settings) and settings[0] != settings[1]
    shared = settings[0] + 'で' if settings[0] and settings[0] == settings[1] else ''
    heading = re.sub(r'ました$', 'た', a.event) if same else a.task + 'を頼まれた'
    title = shared + heading + 'ときの返事'
    checked = a.checked if a.checked == b.checked else ''
    waited = a.waiting if a.waiting == b.waiting else ''
    criterion = (f'どちらもいったん返事を保留し、翌日に{checked}ました。' if checked
                 else 'どちらもいったん保留し、翌日に返事をしました。')
    brief = criterion
    detail = f'返事をいったん保留したのは、どちらも{waited}からです。' if waited else ''
    labels, stages, summaries, outcomes = [], [], [], []
    for i, (r, context) in enumerate(zip(pair, settings, strict=True)):
        setting = context + 'では' if named else ''
        label = setting + r.title
        step = r.checked + 'てから' if r.checked else ''
        why = f'{r.reason}ので' if r.reason else ''
        # If the checks differed, let the figure show what was checked
        # in each setting. Keep the full reasons in the expanded text.
        stage = setting + (step if step and not checked else why or step or '翌日に') + r.plain
        labels.append(label)
        stages.append(stage if len(stage) <= 52 else label)
        summaries.append(r.summary)
        lead = setting
        if not same:
            lead += ('、' if setting else '') + r.event.replace('ました', 'た') + 'ときは'
        elif not setting:
            lead = 'もう一方では' if i else '一方では'
        if step and not checked:
            brief += f'{lead}、{step}{r.polite}。' + (r.reason + 'からです。' if why else '')
        else:
            brief += f'{lead}、{why}{r.polite}。'
        if checked and a.waiting == b.waiting:
            outcomes.append(lead + (r.polite if i else r.polite.removesuffix('ました')))
        else:
            detail += lead + '、'
            if not waited:
                if r.waiting.endswith('たかった'):
                    detail += r.waiting.removesuffix('たかった') + 'たくて、'
                elif r.waiting:
                    detail += r.waiting + 'ので、'
                detail += '返事をいったん保留しました。'
            if r.checked and r.reason:
                detail += f'翌日、{step}{r.plain}のは、{r.reason}からです。'
            else:
                detail += f'翌日、{step}{why}{r.polite}。'
    if outcomes:
        if named and same and not a.reason and not b.reason:
            brief = criterion + '、'.join(outcomes) + '。'
        if not detail:
            detail = 'どちらもいったん返事を保留しました。'
        detail += f'翌日、{checked}たあと、' + '、'.join(outcomes) + '。'
        if a.reason and b.reason:
            detail += f'{a.plain}のは{a.reason}からで、{b.plain}のは{b.reason}からです。'
        elif a.reason or b.reason:
            r = a if a.reason else b
            detail += f'{r.plain}のは、{r.reason}からです。'
    if max(len(brief), len(detail)) > 360 or len(title) > 52:
        return
    return dict(title=title, criterion=criterion, description=brief, detail=detail, labels=labels,
                choice_titles=stages, choice_summaries=summaries,
                flow_titles=stages, flow_summaries=summaries, contexts=[[DEFERRED_EDGE, s] for s in summaries])


def comparison(explanations, *, categories=None, labels=None, heading=None):
    parsed = [_read(text) for text in explanations]
    if len(parsed) != 2 or not all(parsed):
        return
    return _compare(parsed, categories, labels, heading)


def corrected_waiting(explanations, index, note):
    return corrected_waiting_pair(explanations, {index: note})


def corrected_waiting_pair(explanations, notes):
    """Apply one complete statement per record before comparing shared reasons."""
    from dataclasses import replace
    parsed = [_read(text) for text in explanations]
    if len(parsed) != 2 or not all(parsed) or not notes:
        return
    for index, note in notes.items():
        if index not in (0, 1):
            return
        waiting = _revised_reason(parsed[index], note)
        if waiting is None:
            return
        parsed[index] = replace(parsed[index], waiting=waiting)
    return _compare(parsed, None, None, None)


def _revised_reason(reply, note):
    if not reply.waiting:
        return
    # Bind one complete assertion to both a stage and its literal old
    # reason. Do not infer the stage from an isolated quoted phrase.
    stage = r'(?:私が)?(?:返事|返答)(?:を|は)(?:保留に?した|待ってもらった)'
    old = re.escape(reply.waiting)
    note = note.strip().translate(str.maketrans('『』', '「」'))
    quoted = rf'「{old}」'
    original = rf'(?:{quoted}|{old}から|「{old}から」)'
    if (re.fullmatch(rf'{stage}理由の{quoted}(?:だけ|を)(?:取り消します|撤回します|取り下げます)。?', note)
            or re.fullmatch(rf'{stage}のは、?{original}(?:ではありません|じゃありません|じゃなかったです)。?', note)):
        new = ''
    else:
        edit = (re.fullmatch(rf'{stage}理由を{quoted}から「([^「」]+)」に(?:訂正|修正)します。?', note)
                or re.fullmatch(rf'{stage}のは、?{original}(?:ではなく|じゃなく)(?:て)?、?'
                                r'(?:「([^「」]+)」|([^「」。]+)から)(?:です|でした)。?', note))
        if not edit:
            return
        new = next(group for group in edit.groups() if group).removesuffix('から')
        if not _WAIT.fullmatch(new) or new == reply.waiting:
            return
    return new


def _compare(parsed, categories, labels, heading):
    a, b = parsed
    if a.task != b.task or a.accepted == b.accepted:
        return
    from .paired_requests import _settings
    settings = _settings(categories, labels, heading)
    if (not all(settings) or settings == ['人間関係', '人間関係']
            or any(re.match(r'(?:仕事|職場|会社|学校|家庭|家|私生活|プライベート)で', r.event) for r in parsed)):
        settings = ['', '']
    if a.checked or b.checked or any(settings):
        return _timeline(parsed, settings)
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
