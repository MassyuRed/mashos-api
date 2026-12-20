"""Keep the order, scope and source of repeated corrections to one decision."""
from dataclasses import dataclass
import re

from .consultation_turns import _SELF
from .ordinary_choice_evidence import _NAMED_CONTEXT, WrittenChoice, source_context_allows_finite_hints
from .revised_consultations import _ACTIVITY, _FIRST, _same_consultation, _sentences


CORRECTION_EDGE = '同じ判断についての記録'
_MARK = re.compile(r'(?P<mark>再々訂正|再訂正|もう一度訂正|さらに訂正|訂正)(?:します)?[。、：:]')
_MISTAKE = re.compile(r'(?P<scope>どちらも|両方とも|いずれも|すべて|全部)書き間違いだった。')
_SUBJECT = re.compile(rf'{_SELF}(?P<subject>(?:{_NAMED_CONTEXT}の)?'
                      r'(?:会場|集合場所|開催場所|展示場所|行き先|昼食|日程|開催日|集合時刻))を')
_EVENT = re.compile(rf'{_SELF}(?P<event>{_NAMED_CONTEXT}(?:祭り)?)(?P<link>に|への|を)')
_REASON = (r'(?P<reason>(?:日程|予定|時間)が重なった|(?:準備|練習)の時間が足りなかった'
           r'|(?:席|椅子|座席|時間|予算)が足りなかった|(?:声|音)が(?:届きにくかった|響いた)'
           r'|(?:車椅子で|歩いて)?(?:入りやすい|移動しやすい|行きやすい|集まりやすい)'
           r'|(?:駅|自宅|家)から近かった|雨が降った'
           r'|(?:仲間|友人|家族|みんな)と(?:歌い|出演し|出品し|参加し|発表し|行き)たかった'
           r'|(?:時間|余裕)が(?:あった|なかった)|経験を積みたかった)')
_START = rf'(?:(?P<self>{_SELF}))?(?:{_REASON}(?:ので|から)、)?(?(self)|(?:{_SELF})?)(?P<initial>最初から|初めから)?'
_PLACE = re.compile(_START + rf'(?P<item>{_NAMED_CONTEXT}|[一二三四五六七八九十0-9０-９]{{1,3}}時半?)に'
                    r'(?P<form>決めた|決め直した|決めていた|した|していた)。')
_JOIN = re.compile(_START + rf'(?P<item>(?P<activity>{_ACTIVITY})(?:する|しない|を見送る)'
                   r'|(?P<trip>行く|行かない)|(?P<request>引き受ける|引き受けない|断る))'
                   r'(?P<form>と決めた|と決め直した|と決めていた|ことにした|ことにしていた|ことに決め直した)。')


def repeated_reference(proposals, origins):
    # A single selected passage may contain two decisions. It is not two
    # independent anchors. Allow no unknown reference or repeated anchor
    # that does not itself contain multiple revisions.
    if type(proposals) is not list or not 1 <= len(proposals) <= 3:
        return False
    repeated = False
    for proposal in proposals:
        refs = proposal.get('anchors') if type(proposal) is dict else None
        if (type(refs) is not list or not 1 <= len(refs) <= 4
                or any(type(ref) is not str or ref not in origins for ref in refs)):
            return False
        for ref in set(refs):
            if refs.count(ref) > 1:
                quote = origins[ref][3]
                if refs.count(ref) > quote.count('決め直した') + quote.count('訂正'):
                    return False
                repeated = True
    return repeated


def candidate(text):
    return text.count('訂正') + text.count('決め直した') >= 2


@dataclass(frozen=True)
class _Step:
    item: str
    reason: str
    mode: str


@dataclass(frozen=True)
class _Record:
    subject: str
    activity: str
    person: str
    steps: tuple[_Step, ...]

    @property
    def connect(self):
        return 'と' if self.activity else 'に'

    @property
    def key(self):
        return self.subject, self.person, self.activity, tuple((s.item, s.mode) for s in self.steps)

    def decision(self, step):
        end = '決め直した' if step.mode == 'changed' else '決めた'
        if step.mode == 'written':
            return f'最初から{step.item}{self.connect}決めていた'
        return step.item + self.connect + end

    @property
    def label(self):
        last = self.steps[-1]
        if last.mode == 'corrected':
            return f'訂正後は{last.item}と記した' if self.activity else f'訂正後の記載は{last.item}'
        return self.decision(last)

    @property
    def effective(self):
        # Superseded reasons remain in the original evidence, never
        # presented as grounds for a later choice.
        last = max((i for i, s in enumerate(self.steps) if s.mode in ('corrected', 'written')), default=0)
        return self.steps[last:]

    @property
    def reasons(self):
        return [f'{self.decision(s)}のは、{s.reason}から' for s in self.effective if s.reason]

    @property
    def context(self):
        if self.reasons:
            return ['記録にある理由', '。'.join(self.reasons)]
        return ['訂正後の記載' if self.steps[-1].mode == 'corrected' else '判断', self.label]

    def describe(self, detail):
        def sentence(step):
            if detail and step.reason:
                return f'{self.decision(step)}のは、{step.reason}からです。'
            reason = step.reason + 'ので、' if step.reason else ''
            return reason + self.decision(step).removesuffix('た') + 'ました。'

        first, *later = self.effective
        prior = [f'「{s.item}」' for s in self.steps[:len(self.steps) - len(self.effective)]]
        if not prior:
            body = '最初に' + sentence(first)
        elif first.mode == 'written':
            body = 'と'.join(prior) + 'はいずれも書き間違いでした。' + sentence(first)
        else:
            if len(prior) > 1:
                body = prior[0] + 'を' + '、'.join(prior[1:]) + 'に訂正しました。'
                body += f'さらに「{first.item}」と書き直しました。'
                if first.reason:
                    body += '最後の記載によると、' + sentence(first)
            elif first.reason:
                body = prior[0] + 'という記載を訂正しています。訂正後の記録によると、' + sentence(first)
            else:
                body = f'{prior[0]}を「{first.item}」に訂正しました。'
        return body + ''.join(sentence(s) for s in later)


def _form(match):
    return match['form'].removeprefix('と').removeprefix('ことに')


def _activity(match):
    groups = match.groupdict()
    if groups.get('trip'):
        return '行く'
    if groups.get('request'):
        return '引き受ける'
    return groups.get('activity', '')


def _read(text):
    if not candidate(text):
        return
    sentences = _sentences(text)
    if not 3 <= len(sentences) <= 12:
        return
    opening, *rest = sentences
    person = link = ''
    if first := _FIRST.fullmatch(opening):
        if not _same_consultation(first, rest[1]):
            return
        person, subject = first['person'], first['topic']
        opening, rest = rest[0], rest[2:]
        pattern = _JOIN
    elif first := _SUBJECT.match(opening):
        subject = first['subject']
        opening, pattern = opening[first.end():], _PLACE
    elif first := _EVENT.match(opening):
        subject, link = first['event'], first['link']
        opening, pattern = opening[first.end():], _JOIN
    else:
        return
    first_step = pattern.fullmatch(opening)
    if (not first_step or _form(first_step) not in ('決めた', 'した')
            or first_step['initial'] or first_step['reason']):
        return
    activity = _activity(first_step)
    if activity == '行く':
        if link and link != 'に':
            return
        subject += 'に行くかどうか'
    elif activity == '引き受ける':
        if link and link != 'を':
            return
        subject += 'を引き受けるかどうか'
    elif activity:
        if link == 'を':
            return
        subject += 'への' + activity
    steps = [_Step(first_step['item'], '', 'first')]
    while rest:
        sentence = rest.pop(0)
        marker = _MARK.match(sentence)
        if marker:
            # Never accept an orphaned second or third correction.
            if (steps[-1].mode in ('changed', 'written') or (marker['mark'] != '訂正' and len(steps) < 2)
                    or marker['mark'] == '再々訂正' and len(steps) != 3):
                return
            sentence = sentence[marker.end():] or (rest.pop(0) if rest else '')
        mistake = _MISTAKE.fullmatch(sentence)
        if mistake:
            if (not marker or len(rest) != 1 or len(steps) < 2
                    or mistake['scope'] in ('どちらも', '両方とも') and len(steps) != 2):
                return
            sentence = rest.pop()
        step = pattern.fullmatch(sentence)
        if (not step or step['item'] == steps[-1].item
                or _activity(step) != activity):
            return
        if mistake:
            if not step['initial'] or _form(step) not in ('決めていた', 'していた') or any(
                    s.item == step['item'] for s in steps):
                return
            mode = 'written'
        elif step['initial']:
            return
        elif marker and _form(step) in ('決めた', 'した'):
            mode = 'corrected'
        elif not marker and _form(step) == '決め直した':
            mode = 'changed'
        else:
            return
        steps.append(_Step(step['item'], step['reason'] or '', mode))
    if not 3 <= len(steps) <= 5:
        return
    if not source_context_allows_finite_hints(subject, *(s.item for s in steps), *(s.reason for s in steps)):
        return
    return _Record(subject, activity, person, tuple(steps))


def _covered(text, record, readings, original):
    if not readings or any(mode != 'RECORDED' for mode, _ in readings):
        return False
    passages = [(text.index(q), text.index(q) + len(q)) for _, q in readings if text.count(q) == 1]
    sentences = _sentences(text)
    missing, start = [], 0
    for index, sentence in enumerate(sentences):
        stop = start + len(sentence)
        if not any(a <= start and stop - 1 <= b for a, b in passages):
            missing.append(index)
        start = stop
    if not missing:
        return True
    # The decoder's sentence menu hides non-unique text. 訂正。 can
    # occur inside 再訂正。 and an earlier decision inside the final
    # sentence. Allow only that exact omission when the uniquely
    # identified final decision and every other sentence were cited.
    if (record.steps[-1].mode == 'corrected' and len(sentences) - 1 not in missing
            and all(text.count(sentences[i]) > 1 and
                    (sentences[i] == '訂正。' and '再訂正。' in sentences
                     or i == 1 and record.person and sentences[i] in sentences[-1]
                     and record.steps[0].item == record.steps[-1].item)
                    for i in missing)):
        return True
    if not original:
        return False
    # Only an entirely parsed, unambiguous self report can complete a
    # source selection. Never recover an intervening correction.
    if missing == [0] and all(s.mode == 'changed' for s in record.steps[1:]):
        return bool(_SUBJECT.match(sentences[0]))
    if missing == [len(sentences) - 1] and record.steps[-1].mode == 'written':
        last = record.steps[-1]
        return bool(last.reason and any(q in (last.reason + 'ので', last.reason + 'から')
                                       and text.count(q) == 1 and sentences[-1].startswith(q) for _, q in readings))
    return False


def corrected_choice(record, fields, origins):
    if set(fields) != {'memo'}:
        return
    field, text = fields['memo']
    number = field['field']
    if (field['text'] != text or not field.get('fragment_is_complete_field', True)
            or not (decision := _read(text))
            or not _covered(text, decision, origins.get(number, ()), field['source_role'] == 'ORIGINAL_INPUT')):
        return
    return WrittenChoice(record, (dict(field=number, quote=text),), decision.subject, _sentences(text)[0][:-1],
                         (decision.label,), 'repeated_corrections', paired_topic=decision.person + '・' + decision.subject)


def prefer_stated_reasons(cases):
    records = [_read(case.roots[0]['quote']) for case in cases]
    explained = {r.key for r in records if r.reasons}
    deferred = {c.record for c, r in zip(cases, records, strict=True) if r.key in explained and not r.reasons}
    return sorted(cases, key=lambda choice: choice.record in deferred)


def comparison(explanations):
    records = [_read(text) for text in explanations]
    if len(records) != 2 or not all(records):
        return
    a, b = records
    if (a.subject, a.person, a.activity) != (b.subject, b.person, b.activity) or a.label == b.label:
        return
    title = a.subject if a.subject.endswith('かどうか') else f'{a.subject}についての判断'
    if a.person:
        title = f'{a.subject}を{a.person}に相談したときの判断'
    kinds = {s.mode for r in records for s in r.steps}
    if 'changed' not in kinds:
        after = f'{a.person}に再び相談した後、' if a.person else ''
        criterion = f'どちらの記録でも、{after}同じ判断について書いた内容を繰り返し訂正しています。'
    elif kinds == {'first', 'changed'}:
        criterion = 'どちらの記録でも、一度決めたことを何度か考え直しています。'
    else:
        criterion = '記載を訂正したときと、実際に決め直したときがあります。'
    labels, contexts = [a.label, b.label], [a.context, b.context]
    brief = criterion + a.describe(False) + '別の記録では、' + b.describe(False)
    detail = criterion + a.describe(True) + '別の記録では、' + b.describe(True)
    if max(len(brief), len(detail)) > 360 or max(len(c[1]) for c in contexts) > 160:
        return
    return dict(title=title, criterion=criterion, description=brief, detail=detail,
                labels=labels, contexts=contexts, summarize_reasons=True)
