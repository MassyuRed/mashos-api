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
# These are dates and settings described by the writer. In particular,
# 「休日」 does not establish that someone was off work on the date of entry.
_DAY = re.compile(r'^(平日|休日|週末|休みの日|仕事のある日|仕事がある日|仕事がない日|'
                  r'出勤する日|出勤日|出社する日|在宅勤務の日|春|夏|秋|冬|'
                  r'晴れた日|晴れの日|曇りの日|雨の日|雨が降った日|雪の日)(?:には|は)、?')
_AT = re.compile(rf'(?P<when>{_TIME})(?:に、?|、)(?P<task>[^。、]{{2,24}})')
_DUTY = (r'(?:予定|用事|授業|仕事|会議|来客|約束|残業|部活)が(?:あった|入っていた)|'
         r'(?:時間|余裕|空き時間)が(?:あった|なかった|できた)|忙しかった')
_CONTEXT = re.compile(
    rf'(?:(?:{_TIME})(?:に|は|には))?(?:{_DUTY}|(?:雨|雪)が降っていた|風が強かった|'
    r'暑かった|寒かった|涼しかった|静かだった|集中(?:できた|できなかった|しやすかった))')
# A calendar setting may include the time of a different obligation.
# Only explicit causal links license reading these as reasons.
_DAY_CONTEXT = re.compile(
    rf'(?:(?:{_TIME})(?:が|も|には|は|に))?(?:静かだった|暑かった|涼しかった|寒かった|'
    r'暗くなっていた|暗くなった|明るかった|忙しかった|雨が降りそうだった|雨が降っていた)')
_OPTIONAL_OBJECT = re.compile(r'(散歩|運動|筋トレ|ストレッチ|洗濯|掃除|買い物|復習|予習)をした')
_WISH = re.compile(
    r'(?:一日|今日|その日|今日のこと|一日の出来事)を振り返りたかった|'
    r'(?:(?:忘れない|明るい|涼しい|静かな)うちに|早めに|ゆっくり|一人で)'
    r'(?:書き|読み|勉強し|練習し|集中し|済ませ|終わらせ|歩き|散歩し|休み)たかった')
_TASKS = _ACTIVITIES + (
    (r'(?:夕食|晩ご飯|夕飯|朝食|お弁当)を', '作った', '作りました'),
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
_WASH = ('洗濯した', '洗濯をした')
_CLEAN = ('掃除した', '掃除をした')
_SHOP = ('買い物をした', '買い物した')
_COOK = ('夕食を作った', '晩ご飯を作った', '夕飯を作った', '朝食を作った', 'お弁当を作った')
_AIMS = (
    (r'(?:日差しを浴び|雨が降る前に歩き)たかった', _WALK),
    (r'(?:(?:帰宅後|夜|朝)の家事を減らし|早めに済ませ|家族が帰る前に終わらせ)たかった', _WASH + _CLEAN + _SHOP + _COOK),
    (r'(?:(?:日が出ている|晴れている|明るい)うちに|夕方までに|外で)(?:洗濯物を)?乾かしたかった', _WASH),
    (r'(?:混雑を避け|人混みを避け|空いているうちに済ませ|夕食の準備に間に合わせ|新鮮な食材を買い)たかった', _SHOP),
    (r'(?:(?:家族|子ども)と一緒に|(?:帰って|帰宅して)すぐに?|温かいうちに)食べたかった', _COOK),
    (r'(?:気分転換を?し|気持ちを切り替え|リフレッシュし|体を動かし|運動不足を解消し)たかった', _EXERCISE),
    (r'(?:夕焼けを見|朝日を浴び|外の空気を吸い|暑さを避け|涼しい時間に歩き)たかった', _WALK),
    (r'(?:会議|打ち合わせ|発表|授業|試験|面接)に備えたかった', ('資料を読んだ', '教科書を読んだ')),
    (r'(?:理解を深め|内容を確認し|要点を押さえ|内容を把握し|予習し)たかった',
     ('資料を読んだ', '本を読んだ', '教科書を読んだ')),
    (r'(?:発表会|演奏会|本番|コンクール|レッスン)に備えたかった', _MUSIC),
    (r'(?:家族|子ども|赤ちゃん|妹|弟|母|父)を起こしたくなかった', _MUSIC + _WASH + _CLEAN),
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
    day: str = ''

    @property
    def activity_key(self):
        # Compare 洗濯した to 洗濯をした, but preserve the original register
        # and object in each explanation. Do not fold unrelated tasks.
        return _OPTIONAL_OBJECT.sub(r'\1した', self.plain) if self.day else self.plain

    @property
    def situation(self):
        return self.explained and bool(_CONTEXT.fullmatch(self.note)
                                       or self.day and _DAY_CONTEXT.fullmatch(self.note))

    @property
    def household(self):
        return self.plain.endswith(_COOK + _CLEAN + _WASH + _SHOP)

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
    day = _DAY.match(body)
    if day:
        body = body[day.end():]
    wish = _WANTED.fullmatch(body)
    reason = None if wish else (_BEFORE.fullmatch(body) or _AFTER.fullmatch(body)
                                or _EXPLANATION.fullmatch(body) or _CONSEQUENCE.fullmatch(body))
    purpose = False
    if reason:
        note, action = reason['reason'], reason['action']
        purpose = bool(day or _aim(note))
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
                if (purpose and not (day and reason and (_CONTEXT.fullmatch(note) or _DAY_CONTEXT.fullmatch(note)))
                        and not task.endswith(_aim(note)) and not any(
                        p.fullmatch(note) and task.endswith(ends) for p, ends in _PURPOSES)):
                    return
                if day and not purpose:
                    return
                return _Moment(timed['when'], task, hit[1] + polite, note, bool(reason) or purpose, purpose,
                               day[1] if day else '')


def _time_key(when):
    value = when.replace('の', '').replace('あと', '後')
    return {'午前中': '午前', '寝る前': '就寝前'}.get(value, value)


def comparison(explanations, topics=(None, None)):
    if len(explanations) != 2 or len(topics) != 2:
        return
    a, b = pair = tuple(_read(s) for s in explanations)
    if not a or not b or a.activity_key != b.activity_key:
        return
    if a.day or b.day or (a.household and a.purpose and b.purpose):
        return _daily_comparison(pair, topics)
    if (_different_contexts(pair, topics) and a.note != b.note
            and (_time_key(a.when) != _time_key(b.when) or a.when == b.when)):
        return _daily_comparison(pair, topics)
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
    if scene.day or (scene.household and scene.purpose):
        lead = scene.day + 'の' if scene.day else ''
        return lead + scene.action + (f'（{topic}）' if topic else '')
    if topic and topic not in ('仕事', '趣味', '学習'):
        return f'{scene.action}（{topic}）'
    return f'{topic}では{scene.action}' if topic else scene.action


def _different_contexts(scenes, topics):
    # Two independent fields without a causal link must keep their
    # neutral reading, even if the categories differ.
    return (all(t in _TIME_TOPICS for t in topics) and len(set(topics)) == len(topics)
            and all(s.situation for s in scenes))


def _circumstance(scene):
    # Spare time and a scheduled activity may share a clock. In that
    # case we can say "余裕のあった昼休みに", without repeating 昼休み.
    return re.fullmatch(rf'{scene.when}(?:に|は|には)(時間|余裕|空き時間)があった', scene.note)


def _schedule_lines(scene, head, time):
    reason = re.sub(rf'^({_TIME})は(?={_DUTY}$)', r'\1に', scene.note)
    day = scene.day + 'は' if scene.day else ''
    if re.fullmatch(rf'{scene.when}(?:が|は)静かだった', scene.note):
        brief = f'{head}{day}静かな{scene.when}を選んで{scene.polite}。'
        detail = f'{head}{time}に{scene.plain}のは、静かだったからです。'
    elif spare := _circumstance(scene):
        lead = head + (scene.day + 'は、' if scene.day else '')
        brief = f'{lead}{spare[1]}のあった{scene.when}に{scene.polite}。'
        detail = f'{head}{time}に{scene.plain}のは、{spare[1]}があったからです。'
    else:
        brief = f'{head}{day}{reason}ので、{scene.when}に{scene.polite}。'
        detail = f'{head}{time}に{scene.plain}のは、{reason}からです。'
    if head:
        detail = f'{head}{time}に{scene.polite}。{reason}からです。'
    return brief, detail


def _calendar_detail(scenes, topics, captions, summaries, details):
    # State the comparison itself before its individual grounds. A
    # shared clock says nothing about whether the same goal was achieved.
    action = scenes[0].plain
    if len({s.when for s in scenes}) == 1:
        when = scenes[0].when
        same = 'どちらも' if len(scenes) == 2 else 'いずれも'
        first = f'{action}のは{same}{when}でした。'
        clauses = []
        for s, t in zip(scenes, topics, strict=True):
            subject = s.day or _named(t)
            if s.day and len(set(topics)) > 1 and t:
                subject += f'（{t}）'
            reason = _circumstance(s)
            why = f'{reason[1]}があった' if reason else s.note
            clauses.append(f'{subject}は{why}から')
        return first + 'で、'.join(clauses) + 'です。'
    scheduled = [s for s in scenes if re.fullmatch(
        rf'(?:{_TIME})(?:に|は|には)(?:予定|用事|授業|仕事|会議|来客|約束|残業|部活)が(?:あった|入っていた)', s.note)]
    if len(scheduled) == len(scenes):
        if len(scenes) == 2 and (not any(s.day for s in scenes) or len(set(topics)) == 1):
            a, b = scenes
            left, right = [s.day + 'は' if s.day else _named(t) + 'では'
                           for s, t in zip(scenes, topics, strict=True)]
            first, last = (re.sub(rf'^({_TIME})は', r'\1に', s.note) for s in scenes)
            first = re.sub(r'あった$', 'あり', first)
            first = re.sub(r'入っていた$', '入っており', first)
            last = re.sub(r'あった$', 'ありました', last)
            last = re.sub(r'入っていた$', '入っていました', last)
            return (f'{left}{first}、{right}{last}。'
                    f'その予定に合わせて、{left}{a.when}に、{right}{b.when}に{b.polite}。')
        return f'{action}時間は、その日の予定によって変わっていました。' + summaries[0] + details[1] + ''.join(summaries[2:])
    if len(scenes) == 2:
        return details[0] + summaries[1]
    if len(scenes) == 3 and all(s.day for s in scenes) and len(set(topics)) == 1:
        a, b, _ = scenes
        if (spare := _circumstance(b)) and re.fullmatch(rf'(?:{_TIME})(?:に|は|には)時間がなかった', a.note):
            reason = re.sub(r'は時間がなかった$', 'に時間がなかった', a.note)
            return (f'{a.day}は{reason}ので{a.when}に、'
                    f'{b.day}は{spare[1]}のあった{b.when}に{b.polite}。' + summaries[2])
    return details[0] + (summaries[1] if len(scenes) == 3 else captions[1]) + details[-1]


def _daily_comparison(scenes, topics):
    # Keep the full group. Missing days, repeated circumstances and
    # partial accounts cannot establish a change from one day to another.
    days = [s.day for s in scenes]
    aliases = {'出社する日': '出勤日', '出勤する日': '出勤日', '晴れた日': '晴れの日',
               '仕事がある日': '仕事のある日', '雨が降った日': '雨の日', '休みの日': '休日'}
    if (not all(s.purpose or s.situation for s in scenes) or len({s.note for s in scenes}) != len(scenes)
            or (any(days) and (not all(days) or len({aliases.get(d, d) for d in days}) != len(days)))):
        return
    if not any(days) and not _different_contexts(scenes, topics) and len({_time_key(s.when) for s in scenes}) != len(scenes):
        if len(scenes) != 2 or not _distinct_settings(scenes, topics):
            return
        return _purposes(scenes, topics)
    times = [(s.day + 'の' if s.day else '') + s.when for s in scenes]
    titles = [_timed_title(s, t) for s, t in zip(scenes, topics, strict=True)]
    labels = [f'{title}（{s.note}）' for title, s in zip(titles, scenes, strict=True)]
    explicit_topics = len(set(topics)) > 1
    headings = [f'{_named(t)}では、' if explicit_topics and t else '' for t in topics]
    summaries = [f'{head}{s.note}ので、{time}に{s.polite}。'
                 for head, time, s in zip(headings, times, scenes, strict=True)]
    details = [f'{head}{time}に{s.polite}。{s.note}からです。' if head else
               f'{time}に{s.plain}のは、{s.note}からです。'
               for head, time, s in zip(headings, times, scenes, strict=True)]

    calendar = any(s.situation for s in scenes)
    if calendar:
        for i, s in enumerate(scenes):
            summaries[i], details[i] = _schedule_lines(s, headings[i], times[i])

    def contrast(i, j):
        a, b = scenes[i], scenes[j]
        if calendar or headings[i] != headings[j]:
            return details[i] + summaries[j]
        if a.when == b.when:
            return (f'{headings[i]}{a.day}も{b.day}も、{a.plain}のは{a.when}でした。'
                    f'{a.day}は{a.note}からで、{b.day}は{b.note}からです。')
        if a.day:
            return (f'{headings[i]}{a.day}は{a.note}ので{a.when}に、'
                    f'{b.day}は{b.note}ので{b.when}に{a.polite}。')
        return (f'{a.note}ときは{times[i]}に、'
                f'{b.note}ときは{times[j]}に{a.polite}。')

    captions = [contrast(i, i + 1) for i in range(len(scenes) - 1)]
    criterion = summaries[0]
    parts = [criterion]
    for i in range(1, len(scenes)):
        line = (summaries if i % 2 == 0 else details)[i]
        if headings[i] and topics[i - 1] == topics[i]:
            line = line.removeprefix(headings[i])
        parts.append(line)
    brief = ''.join(parts)
    detail = captions[0]
    if len(scenes) == 3:
        detail = details[0] + captions[1]
    elif len(scenes) == 4:
        detail += captions[2]
    if calendar:
        detail = _calendar_detail(scenes, topics, captions, summaries, details)
    title = scenes[0].plain + '時間と理由'
    if (len(title) > 40 or max(map(len, labels)) > 80 or max(map(len, captions)) > 160
            or max(map(len, details + summaries)) > 120 or max(len(brief), len(detail)) > 360):
        return
    result = {'title': title, 'criterion': criterion, 'description': brief, 'detail': detail,
              'labels': labels, 'contexts': [['行動の理由', s.note] for s in scenes]}
    if len(scenes) == 2:
        if len(brief) > 160:
            return
        result.update(edge=TIME_EDGE, choice_titles=titles, choice_summaries=summaries,
                      flow_titles=titles, flow_summaries=details)
    else:
        result.update(titles=titles, summaries=summaries, details=details, captions=captions)
    return result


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
        if not scene or not (scene.purpose or scene.situation):
            return pair
        topics.append(next((t for t in _TIME_TOPICS if label == f'{_timed_title(scene, t)}（{scene.note}）'), None))
    return comparison(explanations, topics)


def _pairs(material):
    from .activity_media import _one_topic
    by_task = defaultdict(list)
    for record, items, text, activity in source_entries(material, _read, open_plan=_WANT_LINK, separate=_read):
        by_task[activity.activity_key].append(((record, items, text), activity))
    for group in by_task.values():
        # Never select two convenient occurrences out of a longer sequence.
        if 2 <= len(group) <= 4:
            from .activity_series import compare
            entries, scenes = zip(*group, strict=True)
            scoped = (any(s.day or s.household for s in scenes)
                      or len({_time_key(s.when) for s in scenes}) < len(entries))
            topics = tuple(_one_topic(material, e[0], allowed=_TIME_TOPICS) if scoped
                           else _one_topic(material, e[0]) for e in entries)
            reader = comparison if len(entries) == 2 else compare
            if reading := reader([e[2] for e in entries], topics):
                yield entries, reading


def has_pair(material):
    return any(_pairs(material))


def _witnessed_schedule(items, origins, nodes, text):
    # A model can cite a day's circumstances both with the completed
    # action and separately as a personal assessment. Require both entire
    # fields in one recorded unit; the assessment alone is not evidence.
    if len(items) != 2 or not ((scene := _read(text)) and scene.day and scene.situation):
        return False
    thought, act = items
    refs = origins.get(thought['field'], ())
    if (len(refs) != 2 or ('RECORDED', thought['text']) not in refs
            or ('PERSON_JUDGMENT', thought['text']) not in refs
            or origins.get(act['field']) != [('RECORDED', act['text'])]):
        return False
    roots = [{'field': f['field'], 'quote': f['text']} for f in items]
    return any(n['perspective'] == 'SELF' and n['node_kind'] == 'CHOICE_OUTPUT'
               and any(u['source_mode'] == 'RECORDED' and not u['unknowns'] and u['evidence'] in (roots, roots[::-1])
                       for u in n['units'])
               and any(u['source_mode'] == 'PERSON_JUDGMENT' and not u['unknowns'] and u['evidence'] == roots[:1]
                       for u in n['units'])
               for n in nodes)


def structures(material, origins, occupied, *, nodes=()):
    from .semantic_admission import _primary_structure_text_key
    for entries, pair in _pairs(material):
        if not all(record not in occupied and (
                   _witnessed_place(items, origins, nodes) or _quoted_explanation(items, origins)
                   or _witnessed_schedule(items, origins, nodes, text))
                   for record, items, text in entries):
            continue
        visible = {key: pair[key] for key in ('title', 'criterion', 'description')}
        scenes = [([dict(field=f['field'], quote=f['text']) for f in items], label, text)
                  for (_, items, text), label in zip(entries, pair['labels'], strict=True)]
        yield dict(visible=dict(visible, scope='across_records', node_refs=[]), scenes=scenes,
                   connection=('CONTEXT_CONTRAST', TIME_EDGE), comparison=True, paired_summary=True,
                   activity_times=True, time_captions=pair.get('captions'), factor=_primary_structure_text_key(pair['title']))
