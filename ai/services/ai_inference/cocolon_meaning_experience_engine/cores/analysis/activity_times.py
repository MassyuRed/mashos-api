"""When an activity happened can differ from the time mentioned in its context."""
import re
from collections import defaultdict
from dataclasses import dataclass

from .activity_places import (
    _ACTIVITIES,
    _AFTER,
    _BEFORE,
    _CONSEQUENCE,
    _EXPLANATION,
    _ME,
    _WANT_LINK,
    _WANTED,
    _quoted_explanation,
    _witnessed_place,
    source_entries,
)

_TIME_TOPICS = ('仕事', '趣味', '学習', '健康', '生活', '恋愛', '人間関係', '人生', '価値観')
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


# The first field can name an aim rather than an achieved outcome. Match
# the whole activity too; a wish to read cannot explain doing laundry.
_PURPOSES = (
    (r'(?:忘れないうちに|早めに|静かなうちに|ゆっくり|一人で|集中して|落ち着いて)(?:書き|書き留め|書き残し)たかった',
     ('書いた',)),
    (r'(?:一日|今日|その日|今日のこと|一日の出来事)を振り返りたかった', ('日記を書いた',)),
    (r'(?:明るいうちに|静かなうちに|ゆっくり|一人で|集中して|落ち着いて)読みたかった',
     ('読んだ', '読書をした', '読書した')),
    (r'(?:忘れないうちに|静かなうちに|ゆっくり|一人で|集中して|落ち着いて)(?:復習し|勉強し)たかった',
     ('勉強した', '勉強をした', '復習した', '復習をした')),
    (r'(?:静かなうちに|早めに|ゆっくり|一人で|集中して|落ち着いて)練習したかった',
     ('練習した', '練習をした', '弾いた')),
    (r'(?:静かなうちに|一人で|朝のうちに|人が少ないうちに)集中したかった',
     ('勉強した', '勉強をした', '練習した', '練習をした', '読んだ', '作業した', '作業をした', '書いた')),
    (r'(?:明るいうちに|涼しいうちに|日差しが強くなる前に|暑くなる前に|涼しくなってから|ゆっくり|一人で)(?:歩き|散歩し)たかった',
     ('散歩した', '散歩をした')),
)
_PURPOSES = tuple((re.compile(pattern), verbs) for pattern, verbs in _PURPOSES)


# These are goals, not reports of what the person accomplished. In
# particular, 家族を起こしたくなかった is a negative wish in an otherwise
# completed record. Keep it distinct from 弾きたくなかった and 弾かなかった.
_WALK = ('散歩した', '散歩をした')
_EXERCISE = _WALK + ('筋トレした', '筋トレをした', '運動した', '運動をした', 'ストレッチした', 'ストレッチをした')
_MUSIC = ('弾いた', 'ピアノの練習をした', '練習した', '練習をした')
_AIMS = (
    (r'(?:気分転換を?し|気持ちを切り替え|リフレッシュし|体を動かし|運動不足を解消し)たかった', _EXERCISE),
    (r'(?:夕焼けを見|朝日を浴び|外の空気を吸い|暑さを避け|涼しい時間に歩き)たかった', _WALK),
    (r'(?:会議|打ち合わせ|発表|授業|試験|面接)に備えたかった', ('資料を読んだ', '教科書を読んだ')),
    (r'(?:理解を深め|内容を確認し|要点を押さえ|内容を把握し|予習し)たかった',
     ('資料を読んだ', '本を読んだ', '教科書を読んだ')),
    (r'(?:発表会|演奏会|本番|コンクール|レッスン)に備えたかった', _MUSIC),
    (r'(?:家族|子ども|赤ちゃん|妹|弟|母|父)を起こしたくなかった', _MUSIC),
)
_AIMS = tuple((re.compile(pattern), endings) for pattern, endings in _AIMS)


def _aim(note):
    return next((endings for pattern, endings in _AIMS if pattern.fullmatch(note)), ())


@dataclass(frozen=True)
class _Moment:
    when: str
    plain: str
    polite: str
    note: str
    explained: bool
    purpose: bool = False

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
    wish = _WANTED.fullmatch(body)
    reason = None if wish else (_BEFORE.fullmatch(body) or _AFTER.fullmatch(body)
                                or _EXPLANATION.fullmatch(body) or _CONSEQUENCE.fullmatch(body))
    purpose = False
    if reason:
        note, action = reason['reason'], reason['action']
        purpose = bool(_aim(note))
        # A complete purpose such as 「集中して読みたかった」 can
        # follow the action too. Its verb must still match that action.
        if not _CONTEXT.fullmatch(note) and ('。' in body or not _WISH.fullmatch(note)):
            purpose = True
    elif wish:
        ending = 'たくなかった' if wish['ending'].startswith('くな') else 'たかった'
        note, action = wish['stem'] + ending, wish['action']
        purpose = True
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
                task = hit[1] + plain
                if purpose and not task.endswith(_aim(note)) and not any(
                        p.fullmatch(note) and task.endswith(ends) for p, ends in _PURPOSES):
                    return
                return _Moment(timed['when'], task, hit[1] + polite, note, bool(reason) or purpose, purpose)


def _time_key(when):
    value = when.replace('の', '').replace('あと', '後')
    return {'午前中': '午前', '寝る前': '就寝前'}.get(value, value)


def comparison(explanations, topics=(None, None)):
    if len(explanations) != 2 or len(topics) != 2:
        return
    a, b = pair = tuple(_read(s) for s in explanations)
    if not a or not b or a.plain != b.plain:
        return
    if _time_key(a.when) == _time_key(b.when):
        if not _distinct_settings(pair, topics):
            return
        return _purposes(pair, topics)
    if a.purpose and b.purpose and (
            a.note != b.note or all(topics) and topics[0] != topics[1]):
        written = _purposes(pair, topics)
        if written:
            return written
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


def _named(topic):
    if topic == '学習':
        return '勉強'
    if topic in _TIME_TOPICS and topic not in ('仕事', '趣味'):
        return topic + 'についての記録'
    return topic


def _timed_title(scene, topic):
    if topic and topic not in ('仕事', '趣味', '学習'):
        return f'{scene.action}（{topic}）'
    return f'{topic}では{scene.action}' if topic else scene.action


def _distinct_settings(scenes, topics):
    # A clock alone does not distinguish two copies of an entry. Each
    # repeated time needs different, explicitly chosen settings and aims.
    if not all(t in _TIME_TOPICS for t in topics) or not all(s.purpose for s in scenes):
        return False
    groups = defaultdict(list)
    for i, scene in enumerate(scenes):
        groups[_time_key(scene.when)].append(i)
    return all(len({scenes[i].when for i in g}) == 1
               and len({topics[i] for i in g}) == len({scenes[i].note for i in g}) == len(g)
               for g in groups.values())


def _same_time(scenes, topics):
    first = scenes[0]
    separator = 'で、' if len(scenes) == 2 else '、'
    reasons = separator.join(f'{_named(t)}では{s.note}から'
                             for t, s in zip(topics, scenes, strict=True))
    return f'{first.action}のは、{reasons}です。'


def _by_setting(scenes, topics):
    # In the longer reading, contrast purposes within each setting.
    # No before/after claim: the time on the record is not the event date.
    groups = defaultdict(list)
    for t, s in zip(topics, scenes, strict=True):
        groups[t].append(s)
    parts = []
    for topic, group in groups.items():
        lead = f'{_named(topic)}では、'
        if len(group) == 1:
            parts.append(lead + group[0].summary)
        else:
            wishes = '、'.join(f'{s.note}ときは{s.when}に' for s in group)
            parts.append(f'{lead}{wishes}{group[0].polite}。')
    return ''.join(parts)


def _shared_purpose(scenes, topics):
    """Each purpose must belong to every named setting, once per setting."""
    names = ['勉強' if t == '学習' else t for t in topics]
    choices = '、'.join(f'{t}では{s.when}に' for t, s in zip(names, scenes, strict=True))
    action = choices + scenes[0].polite + '。'
    why = scenes[0].note
    shared = ''.join(t + 'でも' for t in names)
    brief = f'{action}{"どちらも" if len(scenes) == 2 else "いずれも"}、{why}からです。'
    timing = '、'.join(f'{t}では{s.when}' for t, s in zip(names, scenes, strict=True))
    detail = (f'{why}のは、{shared}同じです。'
              f'{scenes[0].plain}のは、{timing}でした。')
    return action, brief, detail


def _purposes(pair, topics):
    # Treat a single category as context, never as the cause of the choice.
    a, b = pair
    if a.plain.endswith(('を勉強した', 'の勉強をした')) and topics == ('学習', '学習'):
        topics = (None, None)
    specific = any(_aim(scene.note) for scene in pair)
    titles, summaries, details, labels, cues = [], [], [], [], []
    for scene, topic in zip(pair, topics, strict=True):
        title = _timed_title(scene, topic)
        if a.when == b.when:
            topic = _named(topic)
        elif specific and topic == '学習':
            topic = '勉強'
        lead = f'{topic}では、' if topic else ''
        titles.append(title)
        summaries.append(lead + scene.summary)
        if a.when == b.when:
            details.append(f'{topic}で{scene.detail}' if topic in ('仕事', '趣味', '勉強') else lead + scene.summary)
        elif specific and topic:
            details.append(f'{lead}{scene.when}に{scene.polite}。{scene.note}からです。')
        elif topic and scene.plain.endswith('を読んだ'):
            obj = scene.plain.removesuffix('を読んだ')
            details.append(f'{topic}で{obj}を読むのに{scene.when}を選んだのは、{scene.note}からです。')
        elif topic:
            details.append(f'{topic}で{scene.detail}')
        else:
            details.append(scene.detail)
        labels.append(f'{title}（{scene.note}）')
        if specific and topic:
            cues.append(f'{topic}では{scene.note}ので{scene.when}に')
        else:
            context = f'{topic}で' if topic else ''
            cues.append(f'{context}{scene.note}ときは{scene.when}に')
    criterion = summaries[0] if topics[0] else details[0]
    brief = criterion + (details[1] if topics[1] else summaries[1])
    if a.when == b.when:
        criterion = details[0]
        brief = criterion + f'{_named(topics[1])}でも{b.when}に{b.polite}。{b.note}からです。'
        detail = _same_time(pair, topics)
    elif a.note == b.note:
        criterion, brief, detail = _shared_purpose(pair, topics)
    elif topics[0] and topics[0] == topics[1]:
        detail = (f'{topics[0]}で{a.note}ときは{a.when}に、'
                  f'{b.note}ときは{b.when}に{b.polite}。')
    elif specific and all(topics):
        left = '勉強' if topics[0] == '学習' else topics[0]
        detail = f'{left}で{a.detail}' + summaries[1]
    else:
        detail = '、'.join(cues) + b.polite + '。'
    title = f'{a.plain}時間と理由'
    if (len(title) > 40 or max(map(len, labels)) > 80 or len(brief) > 160
            or len(detail) > 360 or max(map(len, summaries + details)) > 120):
        return
    return dict(title=title, criterion=criterion, description=brief, detail=detail, edge=TIME_EDGE,
                labels=labels, choice_titles=titles, choice_summaries=summaries,
                flow_titles=titles, flow_summaries=details,
                contexts=[['行動の理由', s.note] for s in pair])


def saved_comparison(explanations, labels):
    pair = comparison(explanations)
    if len(explanations) != 2 or len(labels) != 2 or (pair and pair['labels'] == labels):
        return pair
    # The caller verifies all saved labels, summaries, links and the axis.
    topics = []
    for explanation, label in zip(explanations, labels, strict=True):
        scene = _read(explanation)
        if not scene or not scene.purpose:
            return pair
        topics.append(next((t for t in _TIME_TOPICS if label == f'{_timed_title(scene, t)}（{scene.note}）'), None))
    return comparison(explanations, topics)


def _pairs(material):
    from .activity_media import _one_topic
    by_task = defaultdict(list)
    for record, items, text, activity in source_entries(material, _read, open_plan=_WANT_LINK, separate=_read):
        by_task[activity.plain].append(((record, items, text), _time_key(activity.when)))
    for group in by_task.values():
        # Never select two convenient occurrences out of a longer sequence.
        if 2 <= len(group) <= 4:
            from .activity_series import compare
            entries, times = zip(*group, strict=True)
            # Broader category names contextualize an otherwise identical
            # time only. Keep the existing labels for distinct times.
            repeated = len(set(times)) < len(entries)
            topics = tuple(_one_topic(material, e[0], allowed=_TIME_TOPICS) if repeated
                           else _one_topic(material, e[0]) for e in entries)
            reader = comparison if len(entries) == 2 else compare
            if reading := reader([e[2] for e in entries], topics):
                yield entries, reading


def has_pair(material):
    return any(_pairs(material))


def structures(material, origins, occupied, *, nodes=()):
    from .semantic_admission import _primary_structure_text_key
    for entries, pair in _pairs(material):
        if not all(record not in occupied and (
                   _witnessed_place(items, origins, nodes) or _quoted_explanation(items, origins))
                   for record, items, _ in entries):
            continue
        visible = {key: pair[key] for key in ('title', 'criterion', 'description')}
        scenes = [([dict(field=f['field'], quote=f['text']) for f in items], label, text)
                  for (_, items, text), label in zip(entries, pair['labels'], strict=True)]
        yield dict(visible=dict(visible, scope='across_records', node_refs=[]), scenes=scenes,
                   connection=('CONTEXT_CONTRAST', TIME_EDGE), comparison=True, paired_summary=True,
                   activity_times=True, time_captions=pair.get('captions'), factor=_primary_structure_text_key(pair['title']))
