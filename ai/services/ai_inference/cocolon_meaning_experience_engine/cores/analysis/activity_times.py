"""When an activity happened can differ from the time mentioned in its context."""
from collections import defaultdict
from dataclasses import dataclass
import re

from .activity_places import _ACTIVITIES, _AFTER, _BEFORE, _ME, _witnessed, source_entries

TIME_EDGE = '同じ活動をした時間とそのときの状況'
_TIME = (r'朝|早朝|午前中?|昼|昼休み|午後|夕方|夜|寝る前|就寝前|起床後|'
         r'(?:朝食|昼食|夕食|出勤|出社|帰宅|仕事|授業|部活)(?:の)?(?:前|後|あと)')
_AT = re.compile(rf'(?P<when>{_TIME})(?:に、?|、)(?P<task>[^。、]{{2,24}})')
_DUTY = (r'(?:予定|用事|授業|仕事|会議|来客|約束|残業|部活)が(?:あった|入っていた)|'
         r'(?:時間|余裕|空き時間)が(?:あった|なかった|できた)|忙しかった')
_CONTEXT = re.compile(
    rf'(?:(?:{_TIME})(?:に|は|には))?(?:{_DUTY}|(?:雨|雪)が降っていた|風が強かった|'
    r'暑かった|寒かった|涼しかった|静かだった|集中(?:できた|できなかった|しやすかった))')
_WISH = re.compile(
    r'(?:一日|今日|その日|今日のこと|一日の出来事)を振り返りたかった|'
    r'(?:(?:忘れない|明るい|涼しい|静かな)うちに|早めに|ゆっくり|一人で)'
    r'(?:書き|読み|勉強し|練習し|集中し|済ませ|終わらせ|歩き|散歩し|休み)たかった')
_TASKS = _ACTIVITIES + (
    (r'(?:散歩|運動|筋トレ|ストレッチ|洗濯|掃除|買い物|復習|予習)を?', 'した', 'しました'),
    (r'(?:英語|数学|国語|試験|資格試験)の勉強を', 'した', 'しました'),
)


@dataclass(frozen=True)
class _Moment:
    when: str
    plain: str
    polite: str
    note: str
    explained: bool

    @property
    def action(self):
        return self.when + 'に' + self.plain

    @property
    def summary(self):
        if self.explained:
            return f'{self.note}ので、{self.when}に{self.polite}。'
        return f'{self.when}に{self.plain}記録には「{self.note}」とあります。'

    @property
    def detail(self):
        if self.explained:
            reason = re.sub(rf'^({_TIME})は(?=(?:予定|用事|授業|仕事|会議|来客|約束|残業|部活|時間)が)', r'\1に', self.note)
            return f'{self.action}のは、{reason}からです。'
        return f'「{self.note}」とある記録では、{self.when}に{self.polite}。'


def _read(text):
    if not 6 <= len(text) <= 100:
        return
    body, actor = _ME.subn('', text.removesuffix('。'), count=1)
    reason = _BEFORE.fullmatch(body) or _AFTER.fullmatch(body)
    if reason:
        note, action = reason['reason'], reason['action']
        if not (_CONTEXT.fullmatch(note) or _WISH.fullmatch(note)):
            return
    else:
        note, _, action = body.partition('。')
        plain = re.sub(r'ありました$', 'あった', re.sub(r'いました$', 'いた', note))
        plain = re.sub(r'かったです$', 'かった', plain)
        if not _CONTEXT.fullmatch(plain):
            return
    timed = _AT.fullmatch(action if actor else _ME.sub('', action, count=1))
    if timed:
        for task, plain, polite in _TASKS:
            if hit := re.fullmatch(rf'({task})(?:{plain}|{polite})', timed['task']):
                return _Moment(timed['when'], hit[1] + plain, hit[1] + polite, note, bool(reason))


def _time_key(when):
    value = when.replace('の', '').replace('あと', '後')
    return {'午前中': '午前', '寝る前': '就寝前'}.get(value, value)


def comparison(explanations):
    if len(explanations) != 2:
        return
    a, b = pair = tuple(_read(s) for s in explanations)
    if not a or not b or a.plain != b.plain or _time_key(a.when) == _time_key(b.when):
        return
    criterion = a.summary
    why = a.explained and b.explained
    title = a.plain + ('時間と理由' if why else '時間とそのときの状況')
    brief = criterion + b.summary
    detail = ''.join(s.detail for s in pair)
    if why and {s.note.endswith('振り返りたかった') for s in pair} == {True, False} and any(
            s.note.startswith('忘れないうちに') for s in pair):
        detail = f'二つの記録では、{a.plain}時間も、その理由も異なります。' + detail
    elif not a.explained and not b.explained:
        criterion = f'{a.plain}のは、{a.when}と{b.when}でした。'
        brief = criterion + (f'{a.action}ときには「{a.note}」、'
                             f'{b.action}ときには「{b.note}」と書いています。')
        # The writer may enter a record much later than the activity.
        # Keep the note attached to its record, not its submission time.
        if a.note == b.note:
            detail = f'どちらにも「{a.note}」とあります。{a.plain}のは、一方では{a.when}、もう一方では{b.when}でした。'
        else:
            detail = a.detail + f'もう一方には「{b.note}」とあり、{b.plain}のは{b.when}でした。'
    actions = [s.action for s in pair]
    return dict(title=title, criterion=criterion, description=brief, detail=detail, edge=TIME_EDGE,
                labels=[f'{s.note}ので、{s.action}' if s.explained else s.action for s in pair],
                choice_titles=actions, choice_summaries=[s.summary for s in pair],
                flow_titles=actions, flow_summaries=[s.detail for s in pair],
                contexts=[['行動の理由' if s.explained else '一緒に書いたこと', s.note] for s in pair])


def _pairs(material):
    by_task = defaultdict(list)
    for record, items, text, activity in source_entries(material, _read, separate=_read):
        by_task[activity.plain].append((record, items, text))
    for entries in by_task.values():
        # Never select two convenient occurrences out of a longer sequence.
        if len(entries) == 2 and (pair := comparison([s[2] for s in entries])):
            yield entries, pair


def has_pair(material):
    return any(_pairs(material))


def structures(material, origins, occupied):
    from .semantic_admission import _primary_structure_text_key
    for entries, pair in _pairs(material):
        if not all(record not in occupied and _witnessed(items, origins, paired=True)
                   for record, items, _ in entries):
            continue
        visible = {key: pair[key] for key in ('title', 'criterion', 'description')}
        scenes = [([dict(field=f['field'], quote=f['text']) for f in items], label, text)
                  for (_, items, text), label in zip(entries, pair['labels'], strict=True)]
        yield dict(visible=dict(visible, scope='across_records', node_refs=[]), scenes=scenes,
                   connection=('CONTEXT_CONTRAST', TIME_EDGE), comparison=True, paired_summary=True,
                   activity_times=True, factor=_primary_structure_text_key(pair['title']))
