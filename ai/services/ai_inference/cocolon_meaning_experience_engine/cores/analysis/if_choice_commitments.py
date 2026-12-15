"""Check named participants and time windows on a proposed branch only.

An affirmative commitment to someone reserves that window just as explicitly
as 'leave it free'. It does not exclude doing something with that person.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

_PERSON = (r'家族|両親|親|母親?|父親?|兄弟|姉妹|兄|姉|妹|弟|子供|子ども|こども|夫|妻|'
           r'パートナー|恋人|友人|友達|友だち|仲間|同僚|先輩|後輩|祖父母|祖母|祖父')
_SAME = {'友達': '友人', '友だち': '友人', '子供': '子ども', 'こども': '子ども', '母親': '母', '父親': '父'}
_SLOT = r'(?P<day>[月火水木金土日]曜)日?の?(?P<period>午前中?|午後|夕方|夜|朝)'
_COMPANY = rf'(?P<person>{_PERSON})(?:たち)?と(?:一緒に)?'
_TIME_FIRST = re.compile(rf'(?:私は、?)?{_SLOT}(?:は|だけは|には|に)[、 ]*{_COMPANY}'
                         r'(?:過ごし|会い|ゆっくり過ごし|過ごす時間を(?:取り|確保し))たい(?:です)?')
_TIME_LAST = re.compile(rf'(?:私は、?)?{_COMPANY}過ごす{_SLOT}(?:は|を|だけは)[、 ]*'
                        r'(?:空けておき|確保し|大事にし|大切にし)たい(?:です)?')
_WITH = re.compile(rf'({_PERSON})(?:たち)?(?:と(?:は|一緒に)?|に会)')
_ACTIVITY = re.compile(
    r'(?:会(?:います|う|って)|遊(?:びます|ぶ|んで)|出かけ(?:ます|る|て)|集ま(?:ります|り|る|って)|'
    r'(?:行|聴|聞)(?:きます|く|いて|って)|楽し(?:みます|み|む|んで)|過ご(?:します|し|す|して)|'
    r'(?:練習|参加|演奏|予約|出勤|出社|仕事|訪問|開催|食事|合奏|配信|外出|作業)(?:します|する|して)|'
    r'(?:予定|約束)を入れ(?:ます|る|て))'
    r'(?=[、。！ ]|$|自分|ことにし(?:ま|た)|と(?:伝え|決め)|よう|から)')
_PRESERVE = re.compile(r'^(?:を|は|に)?(?:避け|除[いきく]|空け|あけ|外し|使わず|予約せず|予定を入れず)|'
                       r'^以外|^の予定を(?:守|優先|確保|変えず)|^の前に')
_NEW_WINDOW = re.compile(r'[月火水木金土日]曜日?|午前中?|午後|夕方|夜に|別の日|翌日|別の時間')
_SPLIT = re.compile(r'[。！？\n]|(?:ます|して|過ごし|終え|終わって|決め|残し|確保し|守り|空け)[、，]')


@dataclass(frozen=True)
class SharedWindow:
    day: str
    period: str
    person: str

    def overlaps(self, text):
        day = self.day + '日?'
        slot = day + 'の?' + self.period + ('中?' if self.period == '午前' else '')
        for clause in _SPLIT.split(text):
            for match in re.finditer(slot, clause):
                after = clause[match.end():]
                if _PRESERVE.search(after):
                    continue
                # A mention of a protected slot is not a booking. Look
                # for an affirmative activity with a different companion.
                scope = _NEW_WINDOW.split(after, maxsplit=1)[0]
                if not _ACTIVITY.search(scope):
                    continue
                prefix = _NEW_WINDOW.split(clause[:match.start()])[-1]
                companions = {_SAME.get(p, p) for p in _WITH.findall(prefix + scope)}
                if companions and self.person not in companions:
                    return True
        return False

    @property
    def question(self):
        return f'{self.day}日の{self.period}は{self.person}と過ごしたいのですね。ほかにいつなら時間が取れそうですか？'


def shared_windows(limits):
    for limit in limits:
        for line in re.split(r'[。\n]', limit):
            match = _TIME_FIRST.fullmatch(line.strip()) or _TIME_LAST.fullmatch(line.strip())
            if match:
                yield SharedWindow(match['day'], match['period'].removesuffix('中'),
                                   _SAME.get(match['person'], match['person']))


def decides_for_someone(text, peer, target):
    """Preserve the explicit object. Picking my own schedule is still allowed."""
    if target and target not in ('答え', '結論', '解決策', '方針', '選択肢', '対応', '進め方'):
        return False
    subject = r'(?:私|わたし|こちら)(?:が|は|で)'
    behalf = rf'(?:{re.escape(peer)}|相手|その人|本人)'
    what = r'(?:結論|答え|解決策|方針|選択肢|対応|進め方)'
    act = (r'(?:決め|選び|決定し|出し|指定し|指示し)(?:ます|て(?:おきます|渡します|あげます|しまいます)?)'
           r'(?=[。！、 ]|$|から|伝え)|(?:決める|選ぶ|決定する|出す)(?=[。！、 ]|自分|$)')
    return bool(re.search(
        rf'(?:{subject}[、 ]*(?:代わりに|先に|あらかじめ|まず)?(?:{behalf}の)?{what}(?:を|は)|'
        rf'{behalf}の{what}(?:を|は)[、 ]*{subject}|{what}(?:を|は)[、 ]*{subject})'
        rf'[、 ]*(?:先に|一つに|代わりに|あらかじめ)?(?:{act})', text))


# A short meeting, separate days and two parts of one day are different
# ways to protect a commitment. A different heading alone is insufficient.
_LEISURE = r'(?:音楽|演奏|合奏|スポーツ|読書|ゲーム|映画|散歩|写真|食事|お茶|カラオケ|ダンス|テニス|卓球|将棋)'
_WEEKEND = re.compile(rf'週末(?:に|は)?、?({_PERSON})と(?:一緒に)?({_LEISURE})を楽しみたい(?:です)?。?')
_MEET = re.compile(rf'([土日]曜)日?の?(朝|午前|昼|夕方|夜)に({_PERSON})と(?:一緒に)?'
                   rf'(短く|短時間(?:だけ)?)?(?:集ま(?:り|って)|({_LEISURE})を楽し(?:み|んで))、?'
                   rf'(?:([土日]曜)日?の?)?午後は({_PERSON})と(?:静かに|ゆっくり)?過ご(?:す|します)。?')


def time_choices(packet, intent, check_text):
    """Bind actions to the named people, dates and activity, never to a saved note."""
    goal = _WEEKEND.fullmatch(intent or '')
    if len(packet['scenarios']) != 3 or (intent is not None and not goal):
        return None
    options, settings, activities, limits = {}, set(), set(), set()
    for row in packet['scenarios']:
        if ([n['origin'] for n in row['nodes']] != ['OBSERVED_ANCHOR', 'SIMULATED_EXTENSION', 'UNKNOWN']
                or len(row['required_conditions']) != 1 or row['required_conditions'][0]['source_refs'] != [2]
                or type(row['frictions']) is not list or len(row['frictions']) > 12
                or type(row['unmodelled_factors']) is not list or not 1 <= len(row['unmodelled_factors']) <= 12):
            return None
        anchor, step, unknown = row['nodes']
        for word in (row['label'], unknown['text'], *row['frictions'], *row['unmodelled_factors']):
            check_text(word)
        condition = check_text(row['required_conditions'][0]['text'])
        limits.add(condition)
        limit = _TIME_FIRST.fullmatch(condition.removesuffix('。'))
        if not limit or limit['period'] != '午後':
            return None
        action = check_text(step['text'])
        day, protected = limit['day'], limit['person']
        # Discard a malformed introductory fragment only if the complete
        # clause that follows explicitly respects both participants.
        intro = re.match(rf'^週末の({_PERSON})との({_LEISURE})会を、{day}日?の午後を{protected}と'
                         r'過ごす時間として区切らないで、', action)
        plan = _MEET.fullmatch(action[intro.end():] if intro else action)
        if not plan:
            return None
        when, period, company, short, activity, reserved, family = plan.groups()
        if (family != protected or (reserved or when) != day or family == company
                or (when == day and period not in ('朝', '午前'))):
            return None
        if intro:
            if intro[1] != company:
                return None
            activities.add(intro[2])
        if activity:
            activities.add(activity)
        if (short and when != day) or (not short and not activity):
            return None
        role = 'different' if when != day else 'brief' if short else 'same'
        settings.add((day, family, company))
        options[role] = (row, when + '日の' + period)
    if len(limits) != 1 or len(settings) != 1 or len(options) != 3 or len(activities) != 1:
        return None
    day, family, company = settings.pop()
    activity = activities.pop()
    if goal and (goal[1], goal[2]) != (company, activity):
        return None
    reserved = f'{day}日の午後'
    forms = {
        'brief': ('短い時間でも一緒に楽しむ自分',
                  f'に{company}と会い、終わる時間を先に決めて{activity}を楽しみます。午後は{family}と過ごします。'
                  '短い時間でも、会える機会を大切にする自分をどう感じますか？',
                  f'短い時間でも{company}と一緒に楽しめるかは分かりません。', '何時に終えるかを相談すること', '一緒に過ごせる時間の長さ'),
        'different': ('会う日を分ける自分',
                      f'に{company}と{activity}を楽しみ、{reserved}は{family}と過ごします。'
                      'どちらの時間も大切にしたいとき、別々の日にゆっくり会えるようにする自分をどう思いますか？',
                      f'別の日に{company}と都合が合うかは分かりません。', '別の日に会えるかを確かめること', f'{company}の週末の予定'),
        'same': ('一日の中で時間を分ける自分',
                 f'に{company}と{activity}を楽しめるか、相手の都合を聞いてみます。午後は{family}と過ごします。'
                 '同じ日に二つの予定があるときは、相手と相談して時間を分けます。これからもそういう自分でいたいですか？',
                 '二つの予定の間にどれくらい余裕があるかは分かりません。', '午後の予定までに必要な時間を見ておくこと', '予定と予定の間の時間'),
    }
    rows = []
    for role, (row, when) in options.items():
        title, idea, point, effort, factor = forms[role]
        anchor, step, unknown = row['nodes']
        rows.append(dict(row, label=title, nodes=[anchor, dict(step, text=when + idea),
                         dict(unknown, text=point)], frictions=[effort], unmodelled_factors=[factor]))
    return dict(packet, scenarios=rows)
