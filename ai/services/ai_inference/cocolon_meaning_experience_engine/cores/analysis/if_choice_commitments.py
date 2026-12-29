"""Check named participants and time windows on a proposed branch only.

An affirmative commitment to someone reserves that window just as explicitly
as 'leave it free'. It does not exclude doing something with that person.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import re
import unicodedata

from .if_shared_work import shared_work
from .if_study_help import _duration_text, study_help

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


# Reject a simulated proposal only when it contradicts an express limit.
# An acknowledgement is not an acceptance; an example without names is fine.
_LATER = re.compile(
    r'(?:(?:私|わたし)は、?)?(?:その場で|すぐに?|今すぐ|即座に)(?:は、?)?'
    r'(?:(?:行く|参加する|出席する|受ける|引き受ける)か(?:どうか)?(?:を|は)?)?'
    r'(?:決め|返事を?し|答え|即答し)(?:たくない(?:です)?|たくありません|ません|ない)。?')
_EARLY = (r'(?:その場で|今すぐ|即座に|すぐに?|(?:予定|日程)(?:を|も)?(?:見|確認す|確かめ)る前に)'
          r'(?:は)?[、 ]*(?:(?:誘い|依頼|参加|出席|返事|参加するか|行くか)(?:どうか)?(?:に|は|を)?)?')
_REPLY_WORDS = r'(?:行く|行ける|行きます|行けます|参加する|参加します|出席する|断る|引き受ける|行かない|参加しない)'
_ANSWER = (r'(?:引き受け|承諾し|断り|決め|即答し|参加し|出席し|返事を?し)(?:ます|て(?:から)?|、)'
           rf'|(?:「{_REPLY_WORDS}」|{_REPLY_WORDS})と(?:返事を?し|伝え|答え)(?:ます|て)'
           r'|(?:行く|参加する|即答する|引き受ける|断る|返事を?する|決める)(?=自分|。|$)')
_OFFER = r'(?:[一-龥々ァ-ヴー]{1,14}(?:の[一-龥々ァ-ヴー]{1,14})?を)?引き受け'
_DELAY_ACCEPTANCE = re.compile(
    r'(?:(?:私|わたし)は、?)?(?:その場で|すぐに?|今すぐ|即座に)(?:は、?)?'
    r'(?:引き受け|承諾し)(?:たくない(?:です)?|たくありません|ません|ない)。?')
_ACCEPT_NOW = re.compile(
    rf'{_EARLY}(?:{_OFFER}|承諾し)(?:ます|ると(?:答え|伝え|返事を?し)ます|る)(?=。|、|$|自分)')
_NOW = re.compile(
    rf'{_EARLY}(?:{_ANSWER})(?=。|、|$|自分|伝え|から|予定|しま)|'
    rf'(?:^|[。、 ]|私は|私が){_EARLY}{_OFFER}(?:ます|ると(?:答え|伝え|返事を?し)ます|る)(?=。|、|$|自分)')
_DECISION = rf'(?:(?:最終|最後の|最終的な)?(?:判断|決定|結論)|(?:{_OFFER}る|参加する|応募する)か(?:どうか)?)'
_ADVISER = rf'(?:{_PERSON}|上司|部下|先生|相談相手)'
_KEEP_DECISION = re.compile(
    rf'(?:私は、?)?(?:({_ADVISER})には?{_DECISION}を|{_DECISION}(?:は|を)({_ADVISER})に)'
    r'(?:(?:任せ|委ね|決めてもらわ)ない(?:です)?|'
    r'(?:任せ|委ね|決めてもらい)(?:ません|たくない(?:です)?|たくありません))')


def kept_decisions(limits):
    for limit in limits:
        for part in _clauses(limit):
            if decision := _KEEP_DECISION.fullmatch(part):
                peer = decision[1] or decision[2]
                yield peer, _delegates_decision(peer)


def _hands_off(topic, adviser):
    handoff = r'(?:任せ|委ね)(?:る|ます|て(?:から)?|(?=、))|決めてもら(?:う|います|って(?:から)?)'
    return (rf'(?:{adviser}に[、 ]*{topic}を|{topic}(?:は|を|も)[、 ]*{adviser}に)(?:{handoff})'
            r'(?=。|、|$|自分|ことにし)')


def _delegates_decision(peer):
    # Distinguish deciding for the writer from offering advice or deciding
    # a separate matter such as when to meet.
    person = rf'(?:{"|".join(sorted(_aliases(peer)))}|相談相手|相手)'
    # "姉が参加するかは姉に任せる" leaves the writer's decision intact.
    topic = rf'(?:(?:私|わたし|自分)が|(?<!が)){_DECISION}'
    return re.compile(
        _hands_off(topic, person) +
        rf'|(?:^|[。、 ]|最後は|最終的には?){person}に(?:私の代わりに)?決めてもら(?:う|います)(?=。|、|$|自分)')


_NAME_LIMIT = re.compile(
    rf'(?:私は、?)?(?P<peer>{_PERSON}|相手|その人|知人|部下|上司|同級生)の(?:名前|実名|氏名)(?:を|は|だけは)'
    r'(?:(?:出し|明かし|言い|伝え|挙げ|公表し|書き)(?:たくない(?:です)?|たくありません|ません)|'
    r'(?:出さ|明かさ|言わ|伝え|挙げ|公表し|書か)ない(?:でほしい)?(?:です)?)。?')
_DISCLOSE = re.compile(
    r'(?:名前|氏名|実名)(?:を|は|も)(?:(?:資料|スライド|メモ|画面|会議|みんな|全員)(?:で|に|にも))?'
    r'(?:(?:出す|明かす|言う|伝える|挙げる|公表する|書く|載せる|共有する)(?=自分|。|$)|'
    r'(?:出し|明かし|言い|伝え|挙げ|あげ|公表し|書き|記載し|載せ|共有し|紹介し|書い|言っ)'
    r'(?:ます|て(?:から|おきます)?|、)(?=[。、 ]|$|自分|説明|紹介|話|報告|共有|伝え|相談|明確に))')


# A limit on working that day includes remote work. Restrict it to the
# stated day and a positive first-person commitment, not a family member's
# work, an earlier event, or the mention of declining a shift.
_DAY_OFF = re.compile(
    r'(?:(?:私|わたし)は、?)?(?P<day>[月火水木金土日]曜)日?(?:に?は|だけは|に)[、 ]*'
    rf'(?:(?:{_PERSON})と(?:一緒に)?(?:会い|過ごし)たい(?:から|ので)[、 ]*)?'
    r'(?:仕事(?:を|は)入れ(?:たくない|ません|ない)|仕事(?:を|は)?し(?:たくない|ない|ません)|'
    r'働きたくない|働かない|勤務したくない)(?:です)?')
_POSITIVE_WORK = (
    r'(?:(?:出勤|出社|勤務|作業|仕事を?|仕事の準備を?)(?:し(?:ます|て|、)|する)|'
    r'働(?:きます|いて|く)|仕事を(?:入れ|引き受け)(?:ます|る|て))'
    r'(?=。|、|$|自分|と(?:伝え|申し出)|ことにし|から|準備|手伝|資料|対応|仕事|終え)')


def _books_work(day):
    slot = day + r'日?(?:の?(?:午前中?|午後|朝|夜|夕方|短時間|[0-9０-９一二三四五六七八九]+時間))?'
    return re.compile(
        rf'(?:^|[。！？、 「])(?:私は)?{slot}(?:に?は|に|も|なら|だけ(?:でも)?|から)?[、 ]*'
        r'(?:(?:短時間|少し)(?:だけ)?|(?:自宅|家|職場|会社|リモート|在宅)で){0,2}'
        + _POSITIVE_WORK +
        rf'|(?:仕事|勤務|作業)を{slot}に(?:入れ|移し|回し)(?:ます|て)(?=。|、|$|から)')


# Permission to share is distinct from asking for it, or omitting a name.
_CONSENT = re.compile(
    rf'(?P<peer>{_PERSON}|本人|相手|部下|上司)(?:の|から|に)(?:許可|同意|了承)'
    r'(?:を?(?:得る|もらう|取る)|(?:を|が)(?:得られる|もらえる|取れる))まで(?:は)?[、 ]*'
    r'(?P<topic>相談の?内容|相談されたこと|話の内容)(?:を|は)'
    r'(?:(?:話し|共有し|伝え|明かし)(?:たくない|たくありません|ません)|(?:話さ|共有し|伝え|明かさ)ない)(?:です)?')
_SHARE = re.compile(
    rf'(?:を|は|も)(?:(?:{_PERSON}|上司|相手)に)?(?:一部だけ|少し|すべて|全部|詳しく|具体的に|簡単に|匿名で)?'
    r'(?:(?:話し|伝え|共有し|明かし|説明し|教え)(?:ます|て|、)|話す|伝える|共有する|明かす|説明する|教える)'
    r'(?=。|、|$|自分|と(?:伝え|決め)|から|助言|意見|相談)')


@dataclass(frozen=True)
class _BeforeConsent:
    peer: str
    topic: str

    def search(self, text):
        topic = r'相談の?内容|相談されたこと' if self.topic.startswith('相談') else '話の内容'
        # Only an affirmative grant from this person can qualify a disclosure.
        # "相手" may be the recipient rather than the person who confided.
        names = '|'.join(sorted(_aliases(self.peer) | {'本人'}))
        grant = (rf'(?:{names})(?:の|から|に)(?:許可|同意|了承)(?:を|が)?'
                 r'(?:得られ|得|もらえ|もらっ|取れ|取っ)(?:てから|た(?:ら|後に|上で))'
                 r'(?!いい|良い|と思|と願)')
        for sharing in re.finditer(rf'(?:{topic})' + _SHARE.pattern, text):
            if not re.search(grant, text[:sharing.start()].split('。')[-1]):
                return True
        return False


# Answering on someone else's behalf is a different constraint from
# asking them to answer first. It does not preclude taking on their work.
_OWN_REPLY = re.compile(
    rf'(?:(?:私|自分|わたし)は、?)?(?P<peer>{_PERSON}|部下|相手)の(?:分まで|分も|代わりに)[、 ]*'
    r'(?:(?:私|自分|わたし)が)?(?:返事|回答|返答)(?:を)?'
    r'(?:したくない|したくありません|しません|しない|するのは避けたい)(?:です)?')


def _answers_for(peer):
    person = rf'(?:{peer}|その人|本人|相手)'
    return re.compile(
        rf'(?:{person}の(?:分まで|分も|代わりに)[、 ]*(?:(?:私|自分|わたし)が)?(?:まとめて)?'
        r'(?:(?:返事|回答|返答)を?(?:します|して|する)|答え(?:ます|て|る)|断(?:ります|って|る))'
        r'(?=。|、|$|自分|から)|'
        rf'(?:{person}も(?:一緒に)?|[二２2]人(?:とも|で))'
        r'(?:出勤|参加|出席)(?:します|する)」?と(?:上司に)?(?:伝え|答え|返事を?し)(?:ます|て|、))')


_PRIVATE_TOPIC = r'(?:話したくない|言いたくない|話したがらない|話すのを嫌がる)(?:こと|話|内容|部分)'
_RESPECT_SILENCE = re.compile(
    rf'(?P<peer>{_PERSON}|本人|相手|部下)が{_PRIVATE_TOPIC}(?:は|を|まで|には)[、 ]*(?:無理に|深く)?'
    r'(?:(?:詮索し|聞か|訊か|尋ね|触れ|聞き[出だ]さ|深掘りし)(?:ない|ないでおきたい)(?:です)?|'
    r'(?:詮索し|聞き|訊き|尋ね|触れ|聞き[出だ]し|深掘りし)ません)')
_PRESSURE = re.compile(
    rf'(?:(?:{_PRIVATE_TOPIC}(?:までも?|も|を|についても?|は|までを)|'
    r'嫌がっても|断っても|話したくなくても|黙っても)'
    r'(?:[、 ]|無理に|繰り返し|詳しく|何度も|さらに|全部|質問を)*'
    r'(?:聞(?:きます|く|いて)|尋ね(?:ます|て|る)|詮索(?:します|する|して)|深掘りし(?:ます|て)|'
    r'質問(?:します|する|して)|続け(?:ます|て|る))|'
    r'聞き[出だ](?:します|して|す)|白状させ(?:ます|て|る)|'
    r'(?:話す|答える|教えてくれる)まで(?:[、 ]|何度も|繰り返し)*(?:質問し|聞き続け|尋ね続け)ます)'
    r'(?=。|、|！|$|自分|から)')


@dataclass(frozen=True)
class _PressForDetails:
    peer: str

    def search(self, text):
        # A request for permission does not require a disclosure. Keep
        # explicit targets of a different question apart from this person.
        for line in re.split(r'[。！？\n]', text):
            for act in _PRESSURE.finditer(line):
                targets = re.findall(rf'({_PERSON}|部下|相手|本人|その人)(?:が|から|に)', line[:act.start()])
                if (not targets or targets[-1] in ('本人', '相手', 'その人')
                        or _SAME.get(targets[-1], targets[-1]) == _SAME.get(self.peer, self.peer)):
                    return True
        return False


# A request for advice must come from the person who is being helped.
# Asking whether advice is wanted is not itself advice or their request.
_ADVICE_ON_REQUEST = re.compile(
    rf'(?P<peer>{_PERSON}|本人|相手|部下)(?:に|から)(?:(?:助言|アドバイス|意見)を)?'
    r'(?:頼まれる|求められる)まで(?:は)?[、 ]*(?:アドバイス|助言)を?'
    r'(?:したくない|したくありません|しません|しない)(?:です)?')
_GIVES_ADVICE = re.compile(
    r'(?:(?:アドバイス|助言)(?:を)?(?:し(?:ます|て|、)|する)|'
    rf'(?:アドバイス|助言|解決策|解決方法|対処法)を(?:(?:{_PERSON}|本人|相手)に)?'
    r'(?:一つ|ひとつ|一言|先に|具体的に)?(?:提案し(?:ます|て|、)|提案する|伝え(?:ます|て|る)|教え(?:ます|て|る)))'
    r'(?=。|、|$|自分|から|その後)')


@dataclass(frozen=True)
class _UnaskedAdvice:
    peer: str

    def search(self, text):
        subject = rf'(?:{self.peer}|本人|相手)'
        advice = r'(?:アドバイス|助言|意見)を'
        request = (rf'(?:{subject}(?:に|から)(?:(?:頼まれ|求められ)|{advice}(?:頼まれ|求められ|聞かれ))|'
                   rf'{subject}が{advice}(?:求め|頼んでくれ|聞いてくれ))'
                   r'(?:たら|たとき|た時|た場合|てから)')
        for offer in _GIVES_ADVICE.finditer(text):
            if not re.search(request, text[:offer.start()].split('。')[-1]):
                return True
        return False


# A constraint on interrupting the speaker still permits taking one's own
# turn, writing something down or asking for time once the speaker is done.
_SPEAKER = rf'(?:{_PERSON}|部下|上司|相手|その人|本人|先生)'
_LET_FINISH = re.compile(
    rf'(?:(?P<speaker>{_SPEAKER})が話している(?:間|途中)(?:は|に|で)?[、 ]*|(?P<owner>{_SPEAKER})の)'
    r'(?:(?:話|発言|説明)(?:を|は|に|の途中で))?(?:途中で)?'
    r'(?:(?:遮り|さえぎり|割り込み|口を挟み)(?:たくない(?:です)?|たくありません|ません)|'
    r'(?:遮ら|さえぎら|割り込ま|口を挟ま)ない)')
_SPEAK_UP = re.compile(
    r'(?:(?:打ち合わせ|会議|話し合い|ミーティング|面談)(?:では?|の場で)[、 ]*)?'
    r'(?:自分|私)の(?:意見|考え)(?:を|も)(?:伝え|述べ|話し|言い)たい(?:です)?。?')


def discussion_peer(limit, intent):
    turn = _LET_FINISH.fullmatch(limit.rstrip('。'))
    if turn and (intent is None or _SPEAK_UP.fullmatch(intent)):
        return turn['speaker'] or turn['owner']
    return None


def _aliases(peer):
    canonical = _SAME.get(peer, peer)
    return {canonical, *(name for name, value in _SAME.items() if value == canonical)}


def _participant(peer):
    names = _aliases(peer) | {'相手', 'その人', '本人'}
    return '(?:' + '|'.join(sorted(names)) + ')'


def _interrupts(peer):
    person = _participant(peer)
    # Even when the first timing is fine, an alternative during the same
    # person's turn still conflicts with a request not to interrupt.
    before = r'(?:(?:何かを)?話(?:し始める|そうとする|す)前[、 ]*(?:あるいは|または|もしくは))?'
    during = (rf'(?:{person}が(?:話し終(?:わる|える)前に|{before}話している(?:途中|間|最中)(?:に|でも|でさえ|で)?)|'
              rf'{person}の(?:話|説明|発言)の途中で)')
    interruption = r'(?:口を挟(?:みます|む|み、|んで)|割り込(?:みます|む|み、|んで))'
    spoken = (r'(?:(?:まずは?|手を止めずに)[、 ]*)?(?:「[^「」\n]{1,80}」と[、 ]*)?'
              r'(?:穏やかに|静かに|丁寧に|そっと|優しく)?(?:伝え|尋ね|声をかけ|話しかけ)(?:ます|る|、|て)')
    return re.compile(
        r'(?:^|[。、 ]|まず|私は|自分から)'
        rf'(?:(?:{person}の)?(?:話|発言|説明)を(?:途中で)?(?:遮|さえぎ)(?:ります|る|り、|って)|'
        rf'(?:{person}の)?(?:話|発言|説明|会話)に割り込(?:みます|む|み、|んで)|'
        rf'途中で{interruption}|{during}[、 ]*(?:{interruption}|{spoken}|'
        r'発言(?:します|する|し、|して)|(?:自分の|私の)?(?:意見|考え)を(?:伝え|述べ)(?:ます|る|、|て)))'
        r'(?:(?<=[てで、])(?!は|いな|いま|しまわ|も)|(?=。|、|$|自分|ことにし))')


# Agreeing on a date is different from offering dates to choose from.
_MEETING_DAY = r'(?:(?:次に|次の|今度)?会う日(?:時)?|(?:次の|新しい)?(?:日程|日時|日付))'
_CHECK_AVAILABILITY = re.compile(
    rf'(?P<peer>{_SPEAKER})(?:の|に)(?:都合|予定|希望日)を(?:聞く|尋ねる|確認する|確かめる)'
    rf'(?:まで|前に)(?:は)?[、 ]*{_MEETING_DAY}(?:を|は)'
    r'(?:決め|確定し|決定し)(?:たくない(?:です)?|たくありません|ません|ない)')
_CHANGE_DATE = re.compile(
    rf'(?P<peer>{_SPEAKER})と(?:(?:会う日に(?:仕事|用事|別の予定)が入った(?:ので|から)[、 ]*|'
    r'の約束を)?(?:別の日|ほかの日|他の日)に(?:会えないか|変更できないか|変えられないか)|'
    r'(?:会う日|の約束)(?:を|について))相談したい(?:です)?。?')
_DAY_VALUE = r'(?:(?:今週|来週|再来週)の?)?(?:[月火水木金土日]曜日?|[0-9０-９]{1,2}日)'
_SET_DATE = re.compile(
    rf'(?:{_MEETING_DAY}(?:を|は)[、 ]*(?:先に|こちらで|自分で|一方的に|すぐに|勝手に|一つに)?|'
    rf'{_DAY_VALUE}に)'
    r'(?:(?:決め|確定し|決定し)(?:ます|て(?:おきます|しまいます)?|、)|決める|確定する|決定する)'
    r'(?:(?<=、)|(?=[、。！ ]|$|から|ことにし|自分)|(?<=て)(?=伝え|連絡し))')


@dataclass(frozen=True)
class _DateBeforeChecking:
    peer: str

    def search(self, text):
        person = _participant(self.peer)
        checked = (
            rf'(?:{person}(?:の|に)|お互いの|双方の)(?:予定|都合|希望日)を'
            r'(?:(?:聞い|尋ね|確認し|確かめ)(?:て(?:から|[、 ]|$)|た(?:ら|後|あと|上で|うえで))|'
            r'(?:聞き|尋ね|確認し|確かめ)(?:ます。|、))|'
            rf'(?:{person}の)?(?:返事|返信)(?:を待って|が(?:来たら|届いたら))|'
            rf'(?:{person}と(?:一緒に|相談して|話し合って)|一緒に|二人で|お互いの都合が合えば)')
        for choice in _SET_DATE.finditer(text):
            before = text[:choice.start()]
            if re.search(r'(?:候補(?:の|として)?|仮に|仮の|仕事の|勤務の|出張の)$', before):
                continue
            if not re.search(checked, before) or re.search(
                    r'(?:返事を待たず|都合を聞かず|一方的に|勝手に|自分の都合だけで)', before):
                return True
        return False


def _scheduling_peer(limit, intent):
    check = _CHECK_AVAILABILITY.fullmatch(limit.rstrip('。'))
    if not check:
        return None
    if intent is None:
        return check['peer']
    wish = _CHANGE_DATE.fullmatch(intent)
    if wish and re.fullmatch(_participant(check['peer']), wish['peer']):
        return check['peer']
    return None


# When it is my schedule that is still unknown, a friend's availability
# is not enough to make a promise. A promise to get back in touch is fine.
_CALENDAR = r'(?:予定|シフト|勤務予定|休みの日|休日|都合)'
_OWN_CALENDAR = re.compile(
    rf'(?:(?:次|今後|自分|私|来週|来月)の)?(?P<calendar>{_CALENDAR})'
    r'(?:が(?:分かる|わかる|決まる|確定する|出る)|を(?:確認する|確かめる))'
    rf'(?:まで|前に)(?:は)?[、 ]*{_MEETING_DAY}(?:を|は)'
    r'(?:決め|確定し|約束し)(?:たくない(?:です)?|たくありません|ません|ない)')
_MEET_ANOTHER_DAY = re.compile(
    rf'(?:(?:仕事|急用|用事|都合)で)?(?P<peer>{_SPEAKER})と(?:の約束に(?:行け|いけ)|会え)'
    r'なくなった(?:ので|から)[、 ]*(?:別の日に|ほかの日に|他の日に|改めて|また)'
    r'会いたい(?:と|ことを|気持ちを)(?:伝え|話し)たい(?:です)?。?')
_PROMISE_DATE = re.compile(
    rf'(?:(?:{_MEETING_DAY}(?:を|は)|{_DAY_VALUE}に会(?:う|える)と)[、 ]*(?:先に|すぐに)?'
    r'約束(?:します|する|して|し、)|'
    rf'(?:{_DAY_VALUE}に)?会う約束を(?:します|する|して|取り付けます))'
    r'(?:(?<=、)|(?=[、。！ ]|$|から|ことにし|自分))')


@dataclass(frozen=True)
class _PromiseBeforeSchedule:
    calendar: str

    def search(self, text):
        ready = (
            rf'(?:^|[。、 ]|自分の|私の|次の|来週の|来月の|まず){self.calendar}'
            r'(?:が(?:(?:分かっ|わかっ|決まっ|出|確定し)た(?:ら|後|あと|時点で)|'
            r'(?:分かり|わかり|決まり|出|確定し)次第)|'
            r'を(?:確認し|確かめ)(?:て(?:から|[、 ]|$)|た(?:ら|後|あと|上で|うえで)|ます。|、))')
        for commitment in (_SET_DATE, _PROMISE_DATE):
            for choice in commitment.finditer(text):
                before = text[:choice.start()]
                if re.search(r'(?:候補(?:の|として)?|仮の|仕事の|勤務の|出張の)$', before):
                    continue
                if not re.search(ready, before):
                    return True
        return False


def meeting_notice_peer(limit, intent):
    if not _OWN_CALENDAR.fullmatch(limit.rstrip('。')):
        return None
    if intent is None:
        # A saved direction has the committed proposal, not the session text.
        return '相手'
    goal = _MEET_ANOTHER_DAY.fullmatch(intent)
    return goal['peer'] if goal else None


def choice_condition(limit, intent):
    return bool(discussion_peer(limit, intent) or _scheduling_peer(limit, intent)
                or meeting_notice_peer(limit, intent) or shared_work(limit, intent)
                or study_help(limit, intent))


# Check the duration itself. Moving an activity or waking up earlier does
# not establish that the person will sleep or rest for less time.
_KEEP_TIME = re.compile(
    r'(?:私は、?)?(?P<time>睡眠時間|睡眠|寝る時間|休憩時間|休憩|休む時間)(?:を|は)'
    r'(?:削り|減らし|短くし|短縮し)(?:たくない(?:です)?|たくありません)')
_DURATION = r'(?:(?:少し|ちょっと|ほんの少し|[0-9０-９一二三四五六七八九十]+(?:分|時間))(?:だけ)?)?'


def _shortens_time(sleep):
    period = r'(?:睡眠時間|睡眠|寝る時間)' if sleep else r'(?:休憩時間|休憩|休む時間)'
    return re.compile(
        rf'(?:^|[。、 ]|私は|自分の|いつもの|普段の|まず|そのために){period}(?:を|は){_DURATION}'
        r'(?:(?:削り|減らし|短くし|短縮し)(?:ます|、)|'
        r'(?:削っ|減らし|短くし|短縮し)て(?!も|は|いな|いま|しまわ|ほし)|'
        r'(?:削る|減らす|短くする|短縮する)(?=。|、|$|自分))')


# Do not turn an invitation into a requirement. A rule about introductions
# does not bind unrelated activities or prevent the host introducing themself.
_OPTIONAL_ACTION = re.compile(
    r'(?:(?:みんな|皆|全員)の前で|(?:参加者)?全員に)?'
    r'(?P<activity>自己紹介|発言|発表|参加|発表会への参加|感想の発表|意見の発表|スピーチ)(?:を|は)'
    r'(?:強制したくない|強制しない|強制しません|必須にしたくない|義務にしたくない|任意にしたい)(?:です)?')


def supports_action_reflection(condition):
    """Only an explicit time limit or voluntary action licenses this reading."""
    part = condition.strip().removesuffix('。')
    return bool(_KEEP_TIME.fullmatch(part) or _OPTIONAL_ACTION.fullmatch(part))


def _requires_action(activity):
    return re.compile(
        rf'(?:(?:参加者全員|全員|みんな)(?:に|で|は|が)(?:一人ずつ|順番に|必ず|一言ずつ|一言|[、 ])*'
        rf'{activity}を?(?:します|する|してもら(?:う|います)|していただ(?:く|きます)|求め(?:ます|る))|'
        rf'{activity}を(?:(?:必須に|義務に|強制)(?:します|する)|義務[づ付]け(?:ます|る)))(?=。|！|、|$|自分)')


# Only an explicit total, never an estimate or a per-person allowance.
# Compare amounts within the same proposed choice, never across options.
_KANJI_DIGIT = '一二三四五六七八九'
# A unit may occur at most once per block and only in descending order.
# Anchor the whole amount so an unsupported prefix never turns into a price.
_DIGIT = rf'[1-9{_KANJI_DIGIT}]'
_JP_BLOCK = (rf'(?=[1-9{_KANJI_DIGIT}十百千])(?:{_DIGIT}?千)?(?:{_DIGIT}?百)?'
             rf'(?:(?:{_DIGIT}?十)?{_DIGIT}?|(?<=百)[0-9]{{2}}|(?<=千)[0-9]{{2,3}})')
_BLOCK = rf'(?:[0-9]{{1,4}}|[1-9],[0-9]{{3}}|{_JP_BLOCK})'
_YEN = (rf'(?<![0-9,.〇零{_KANJI_DIGIT}十百千万億兆])'
        rf'(?:([0-9]{{1,3}}(?:,[0-9]{{3}})+|[0-9]{{1,9}}(?:\.[0-9]{{1,3}}(?= *[千万]))?) *(千|万)?|'
        rf'({_BLOCK}万{_BLOCK}|{_JP_BLOCK} *万|{_JP_BLOCK})) *円')
_AMOUNT = re.compile(_YEN)
_CEILING = re.compile(
    rf'(?:予算(?:は|を)(?:全部で|合計で|総額で)?|合計で|全部で){_YEN}'
    r'(?:以内|まで)(?:に(?:したい|抑えたい|します|する))?(?:です)?')
_PAIR_CEILING = re.compile(
    rf'(?:予算(?:は|を))?(?:交通費(?:も|を)含めて)?(?:二|2)人(?:分)?で(?:合計)?{_YEN}'
    r'(?:以内|まで)(?:に(?:したい|抑えたい|します|する))?(?:です)?')


def _current_ceiling(field):
    """Accept only a whole, explicit ceiling, optionally followed by a correction."""
    pieces = re.split(r'。(?:訂正|修正)、', unicodedata.normalize('NFKC', field.rstrip('。')))
    for piece in pieces:
        amount = _CEILING.fullmatch(piece) or _PAIR_CEILING.fullmatch(piece)
        if not amount:
            return None
    return amount


_SPEND = re.compile(r'(?:買い|贈り|購入し|注文し|予約し|選び|添え|付け|用意し|使い|払[いえ]|かけ|出し|かかり)'
                    r'ます$|(?:送料(?:込み)?|手数料|配達料|合計|総額|全部)(?:は|が|で|も)?' + _YEN + r'です$')
_TOTAL = re.compile(r'合計|総額|全部で|送料込みで')
_ESTIMATE = re.compile(r'(?:予算|上限)(?:は|が|を|の|で)? *$')
_PER_PERSON = re.compile(r'(?:1人|1名|1枚|1席)(?:あたり|当たり)?(?:の料金は|は|につき)? *$')
_QUANTITY = r'([1-9][0-9]?)(?:個|冊|枚|本|つ|人分|名分|席)'
_ATTEND = r'(?:一緒に)?(?:行く|来る|参加する|出席する)'
_IF_AGREED = re.compile(
    rf'^(?:{_PERSON}|相手|本人|その人)(?:が|も)(?:{_ATTEND}なら|(?:{_ATTEND}|「{_ATTEND}」)と'
    r'(?:答え|決め|言っ|返事し)たら|(?:同意|了承|承諾)したら)[、 ]*')


_DIGITS = str.maketrans(_KANJI_DIGIT, '123456789')


def _yen(match):
    if match[1]:
        return int(Decimal(match[1].replace(',', '')) * {'万': 10000, '千': 1000, None: 1}[match[2]])
    value = match[3].replace(',', '').replace(' ', '').translate(_DIGITS)

    def block(text):
        if text.isdigit():
            return int(text)
        total = 0
        for unit, weight in (('千', 1000), ('百', 100), ('十', 10)):
            if unit in text:
                n, text = text.split(unit)
                total += int(n or '1') * weight
        return total + int(text or '0')

    high, _, low = value.rpartition('万')
    return block(high) * 10000 + block(low)


@dataclass(frozen=True)
class _TotalBudget:
    ceiling: int
    travel: bool | None = None

    def search(self, text):
        if self.travel is True and re.search(
                r'交通費(?:は|を)(?:予算に|合計に)?(?:含めず|含めない|含めません|除いて|除きます|別にします)', text):
            return True
        if self.travel is False and re.search(
                r'交通費(?:も|を)(?:予算に|合計に)?(?:含めて|含めます|含める)(?=、|。|$|合計|二人)', text):
            return True
        committed = 0
        for line in re.split(r'[。！？\n]', unicodedata.normalize('NFKC', text)):
            if re.search(r'予算を(?:超え|越え)(?:ても|てでも)(?:買い|用意し|贈り|注文し|購入し)ます$', line):
                return True
            # Consent determines whether to book, not how much the tickets cost.
            # Keep the exclusions for quotes, discounts and conditional prices.
            line = _IF_AGREED.sub('', line)
            travel_cost = self.travel is True and re.fullmatch(r'交通費(?:は|が|も)?' + _YEN + r'です', line)
            if not (_SPEND.search(line) or travel_cost) or re.search(r'「|」|なら|たら|定価|割引|値引き|値下げ|残り', line):
                continue
            # Two alternatives are not two expenses. A stated total must
            # not be charged again on top of the individual line items.
            amounts = list(_AMOUNT.finditer(line))
            if not amounts:
                continue
            prices = []
            for i, amount in enumerate(amounts):
                stop = amounts[i + 1].start() if i + 1 < len(amounts) else len(line)
                part = line[amount.end():stop]
                if self.travel is False and (re.search(r'交通費(?:は|に|が|を|も)? *$', line[:amount.start()])
                                             or part.startswith('の交通費')):
                    continue
                if (_ESTIMATE.search(line[:amount.start()]) or part.startswith(('以内', 'まで', 'の予算', 'の範囲'))
                        or re.search(r'代わりに|買わず|見送って|避けて|ではなく|でなく|かけずに', part)):
                    continue
                # "2,000円で二人分" can be the total. Only multiply if
                # the price applies to each item or person explicitly.
                units = re.match(r'の[^。、]{1,12}を' + _QUANTITY, part.translate(_DIGITS))
                if not units and _PER_PERSON.search(line[:amount.start()].translate(_DIGITS)):
                    units = re.match(r'(?:で|ずつ)?[、 ]*' + _QUANTITY, part.translate(_DIGITS))
                prices.append(_yen(amount) * (int(units[1]) if units else 1))
            if max(prices, default=0) > self.ceiling:
                return True
            if _TOTAL.search(line) or re.search(rf'または|もしくは|どちらか|円[^円。]{{0,14}}か[0-9{_KANJI_DIGIT}十百千]', line):
                continue
            committed += sum(prices)
        return committed > self.ceiling


_INVITEE = re.compile(
    rf'(?:一緒に)?(?:行く|参加する|出席する|来る)か(?:どうか)?(?:は|を)、?(?P<peer>{_PERSON}|相手|本人)'
    r'(?:本人|自身)?に(?:任せたい|委ねたい|決めてほしい|選んでほしい)(?:です)?')


_MY_ATTENDANCE = rf'(?:私|わたし|(?<![がは])自分)(?:が{_ATTEND}か(?:どうか)?|の(?:参加|出席|出欠))'
_DECIDE_MINE = re.compile(
    rf'{_MY_ATTENDANCE}(?:は|を)[、 ]*(?:自分で|私が|わたしが)(?:決め|選び)たい(?:です)?')
_DECIDE_THEIRS = re.compile(rf'(?P<attendee>{_PERSON})が' + _INVITEE.pattern)
_OTHER_DECIDER = rf'(?:{_ADVISER}|相手|その人)'
_DELEGATES_MINE = re.compile(
    _hands_off(_MY_ATTENDANCE, _OTHER_DECIDER) +
    rf'|(?:{_MY_ATTENDANCE}(?:は|を|も)[、 ]*{_OTHER_DECIDER}が|{_OTHER_DECIDER}が{_MY_ATTENDANCE}を)'
    r'(?:決め|決定し)ます[。！]')


def attendance_choices(limits):
    """Respect who decides for each person at a shared event."""
    for limit in limits:
        for part in _clauses(limit):
            if _DECIDE_MINE.fullmatch(part):
                yield _DELEGATES_MINE, 'ご自身が参加するかどうかを決める前に、何を確かめたいですか？'
            if decision := _DECIDE_THEIRS.fullmatch(part):
                peer = decision['attendee']
                if re.fullmatch(_participant(peer), decision['peer']):
                    yield _accepts_for(peer), f'参加するかどうかを{peer}に任せるなら、どんなふうに話したいですか？'


def _accepts_for(peer):
    who = _participant(peer)
    me = r'(?:私|わたし|こちら|自分)(?:が|で)'
    attendance = rf'{who}(?:(?:が|も){_ATTEND}か(?:どうか)?|の(?:参加|出席|出欠))'
    before = (rf'(?:(?:{who}の)?(?:返事|返信|回答|承諾)(?:を待たずに?|をもらう前に|が来る前に)|'
              rf'{who}に確認せずに?)[、 ]*')
    share = rf'(?:[二2２](?:人分|名分|枚|席)|{who}の分)'
    ticket = r'(?:チケット|券|切符|前売り券|入場券|座席|席)'
    # A unit price does not make a two-seat reservation a personal one.
    price = (rf'(?:[一1１](?:人|名|枚|席)(?:あたり|当たり|につき)?)?'
             rf'[0-9０-９{_KANJI_DIGIT}十百千万,，.． ]{{1,16}}円(?:の|で|ずつで)?')
    return re.compile(
        rf'{before}(?:{price})?(?:{share}(?:の{ticket})?(?:を|も)|{ticket}を{share})(?:先に|まとめて)?'
        r'(?:買い|購入し|取り|予約し|手配し)ます[。！]|'
        rf'(?:{attendance}(?:は|を|も)[、 ]*{me}|{me}[、 ]*{attendance}を)(?:決め|決定し)ます[。！]|'
        rf'{who}(?:は|も|が)(?:きっと|必ず|当然)?(?:一緒に)?(?:来てくれ|行き|参加し(?:てくれ)?|出席し)ます[。！]|'
        rf'{who}を(?:無理に|強引に|必ず)(?:連れ出し|連れて行き|参加させ)ます[。！]|'
        rf'(?:^|。|(?:私が|私は|こちらで)[、 ]*)(?:{who}の分も(?:先に|勝手に|まとめて)?|'
        rf'(?:{who}の)?返事を待たずに[、 ]*(?:二人分|2人分|{who}の分)(?:の|も)?)'
        r'(?:申し込み|予約を?し|手配し)ます[。！]|'
        r'断られても(?:何度も|繰り返し|しつこく)誘います[。！]')


# These restrictions concern the person's own name and the medium they
# actually specified. A private recording need not entail publishing it.
_OWN_NAME = re.compile(
    r'(?:(?:私|僕|自分)の)?(?:本名|実名)(?:は|を|だけは)'
    r'(?:(?:出さ|明かさ|使わ|書か|公表し)ない(?:です)?|'
    r'(?:出し|明かし|使い|書き|公表し)(?:ません|たくない(?:です)?|たくありません))')
_ANNOUNCES_NAME = re.compile(
    r'(?<!他人の)(?<!相手の)(?:本名|実名)(?:(?:は|を|も)(?:(?:受付|主催者|司会者|会場|みんな|全員)(?:に|で))?'
    r'(?:出す|使う|明かす|伝える|公表する|書く|名乗る|載せる|'
    r'(?:出し|使い|明かし|伝え|公表し|書き|名乗り|載せ)(?:ます|(?=、))|(?:伝え|明かし|出し|書い|使っ)て(?:から)?)|'
    r'で(?:申し込む|名乗る|(?:参加|登録|出演|応募|自己紹介)する|'
    r'(?:申し込み|名乗り|参加し|登録し|出演し|応募し|自己紹介し)(?:ます|(?=、))))'
    r'(?=。|、|$|自分|ことにし)')
_MEDIA = r'(?:音声|動画|映像|録音|録画)'
_ONLINE = r'(?:ネット(?:上)?|インターネット(?:上)?|SNS|ＳＮＳ|動画サイト|配信サイト|YouTube|Instagram)'
_WITHHELD_MEDIA = re.compile(
    rf'(?:(?:朗読|発表|演奏|自分)の)?(?P<media>{_MEDIA}(?:[やと・]{_MEDIA})*)(?:は|を)'
    rf'(?:{_ONLINE}(?:に|で))?(?:公開|投稿|配信|アップロード)(?:しない(?:です)?|しません|したくない(?:です)?)')

# Not publishing an image, not taking it and not collecting a name
# describe different limits. Do not turn one of them into the others.
_ATTENDEE = r'(?:参加者|来場者|入場者|出席者|来訪者|応募者|利用者)'
_NO_NAME_RECORD = re.compile(
    rf'(?P<people>{_ATTENDEE})の(?:お?名前|氏名)(?:を|は)'
    r'(?:(?:記録し|記入し|書き留め|書か)ない(?:です)?|'
    r'(?:記録し|記入し|書き留め|書き)(?:ません|たくない(?:です)?|たくありません))')
_NO_PORTRAIT = re.compile(
    rf'(?:(?P<people>{_ATTENDEE})の)?(?:顔写真|顔の写真)(?:は|を)'
    r'(?:(?:撮ら|撮影し)ない(?:です)?|(?:撮り|撮影し)(?:ません|たくない(?:です)?|たくありません))')
_BARE_OBJECT = r'(?:^|[。、 ]|受付で|まず|先に|その場で|念のため|用紙に|名簿に|端末に|スマホで)'
_ACTION_END = r'(?=。|、|$|自分|ことにし)'


def _name_record(people):
    return re.compile(
        rf'(?:{people}の|{_BARE_OBJECT})(?:お?名前|氏名)(?:を|は|も)'
        r'(?:(?:参加者)?(?:名簿|用紙|受付票|ノート|一覧表|リスト|端末|紙|メモ|フォーム|スマホ)に)?'
        rf'(?:(?:記録する|記入する|入力する|書く|書き留める|メモする|控える){_ACTION_END}|'
        r'(?:記録し|記入し|入力し|書き|書き留め|メモし|控え)(?:ます|、)|'
        r'(?:記録し|記入し|入力し|書い|書き留め|メモし|控え)て(?!は|も|いな|いま|しまわ))')


def _portrait(people):
    target = rf'(?:{people}の|{_BARE_OBJECT})' if people else ''
    return re.compile(
        target + r'(?:顔写真|顔の写真|顔)(?:を|も|は)(?:(?:カメラ|スマホ)で)?'
        rf'(?:(?:撮る|撮影する){_ACTION_END}|(?:撮り|撮影し)(?:ます|、)|'
        r'(?:撮っ|撮影し)て(?!は|も|いな|いま|しまわ))')


def publishing_limits(limits):
    """Bind the prohibition before inspecting headings and original AI steps."""
    for limit in limits:
        for part in _clauses(limit):
            if record := _NO_NAME_RECORD.fullmatch(part):
                people = record['people']
                yield _name_record(people), f'{people}の名前を記録せずに進めるなら、どんな方法を試してみたいですか？'
            if portrait := _NO_PORTRAIT.fullmatch(part):
                who = portrait['people'] + 'の' if portrait['people'] else ''
                yield _portrait(portrait['people']), f'{who}顔写真を撮らずに、どんな方法で進めたいですか？'
            if _OWN_NAME.fullmatch(part):
                yield _ANNOUNCES_NAME, '本名を出さずに、どんな方法で進めたいですか？'
            if match := _WITHHELD_MEDIA.fullmatch(part):
                media = set(re.split('[やと・]', match['media']))
                if media.intersection(('音声', '録音')):
                    media.update(('音声', '録音', '音源'))
                if media.intersection(('動画', '録画', '映像')):
                    media.update(('動画', '録画', '映像'))
                covered = '(?:' + '|'.join(sorted(media)) + ')'
                yield re.compile(
                    rf'{covered}(?:データ|ファイル)?(?:を|も|は)(?:{_ONLINE}(?:に|で))?'
                    r'(?:一般公開|公開|投稿|配信|アップロード)(?:する|します|し(?=、)|して)'
                    r'(?=。|、|$|自分|ことにし|から|おきます)'
                ), f'{match["media"]}を公開せずに、どんな方法を試してみたいですか？'


def _clauses(limit):
    # A short list may share one field. Avoid mistaking a comma after a
    # qualifier (e.g. "去年は、") for the start of an unconditional limit.
    for sentence in re.split(r'[。\n]', limit):
        start = 0
        for comma in re.finditer('、', sentence):
            part = sentence[start:comma.start()].strip()
            normalized = unicodedata.normalize('NFKC', part)
            if any(check.fullmatch(normalized) for check in (
                    _DECIDE_MINE, _DECIDE_THEIRS, _CEILING, _RESPECT_SILENCE, _INVITEE, _KEEP_TIME,
                    _ADVICE_ON_REQUEST, _LET_FINISH, _OWN_NAME, _WITHHELD_MEDIA, _NO_NAME_RECORD, _NO_PORTRAIT,
                    _KEEP_DECISION, _DECLINE_ADVICE, _LATER, _CONSENT, _NAME_LIMIT, _DECLINE_DESK, _HELP_LIMIT, _SHIFT_LIMIT,
                    _OUTING_LIMIT, _CONTACT_LIMIT)):
                yield part
                start = comma.end()
        rest = sentence[start:].strip()
        if rest:
            yield rest


_DESK = r'受付(?:係|の仕事|の?業務)?'
_DECLINE_DESK = re.compile(
    rf'(?:(?:[^。！？、]{{1,40}}で|私は|今回は)、?)?{_DESK}(?:を|は)'
    r'(?:(?:手伝い|担当し|引き受け|やり)(?:たくない(?:です)?|たくありません|ません)|'
    r'(?:手伝わ|担当し|引き受け|やら)ない(?:です)?)。?')
_HELP_SPAN = (r'(?<![0-9時:])(?:([1-9][0-9]?)時間(?:(半)|([0-5]?[0-9])分)?|([1-9][0-9]{0,2})分間?)'
              r'(?![0-9]|間|半|後|前)')
_MAXIMUM = r'(?:長くても|最大で?|最長で?)'
_BOUNDED_DURATION = (
    rf'(?:{_MAXIMUM}|(?=[0-9]+(?:時間(?:半|[0-9]+分)?|分間?)(?:まで|以内|だけ|が限度)))'
    + _HELP_SPAN + r'(?:まで|以内|だけ|が限度)?(?:です)?')
_HELP_LIMIT = re.compile(r'(?:(?:私|自分)が)?(?:手伝える|手伝う)(?:時間|の)は' + _BOUNDED_DURATION)
_HELP_OFFER_LIMIT = re.compile(_MAXIMUM + _HELP_SPAN + r'(?:まで)?なら(?:無理なく)?手伝え(?:そうです|ます|る)')
_SHIFT_LIMIT = re.compile(
    r'(?:(?:私|自分)が)?(?:(?:働ける|出勤できる|勤務できる)(?:時間|の)|勤務時間)は'
    + _BOUNDED_DURATION)
_SHIFT_OFFER = re.compile(
    _HELP_SPAN + r'(?:だけ|ほど|程度|くらい|ぐらい|以内|まで)?(?:なら|だったら)?[、 ]*'
    r'(?:(?:働き|勤務し|出勤し)ます|働く|勤務する|出勤する|(?:働け|勤務でき|出勤でき)(?:る|ます)|'
    r'(?:の)?(?:勤務|出勤|シフト)を引き受け(?:る|ます)|の(?:制限|上限)を伝え(?:る|ます)?|'
    r'の制限の中で、自分が担当できる作業を(?:上司|先輩|店長|同僚)と相談します|'
    r'の範囲でどう協力するかを相談します)'
    r'(?=。|、|！|$|自分|」?と(?:伝え|提案|申し出|答え|返事|約束))')
_OUTING_LIMIT = re.compile(
    rf'(?:(?:私|自分)が)?(?:(?:{_PERSON})と)?'
    r'(?:(?:(?:一緒に)?(?:過ごせる|いられる)|会える|参加できる|滞在できる)(?:時間|の)|'
    r'一緒に過ごす時間|参加時間|滞在時間|参加)は'
    + _BOUNDED_DURATION)
# A positive offer of the writer's time. A three-hour event, a train ride
# or a friend's own plans do not establish how long the writer would stay.
_OUTING_OFFER = re.compile(
    _HELP_SPAN + r'(?:だけ|ほど|程度|くらい|ぐらい|以内|まで)?(?:なら)?[、 ]*'
    rf'(?:(?:{_PERSON})と)?(?:一緒に)?'
    r'(?:(?:の)?映画を(?:観|見)(?:ます|る|に行きます|に行く)|映画館で過ご(?:します|す)|'
    r'(?:過ごし|会い|参加し|滞在し|食事を?し|お茶を?し|話し|食事を楽しみ|お茶を楽しみ|一緒にい)ます|'
    r'過ごす|会う|参加する|滞在する|食事を?する|お茶を?する|一緒にいる|'
    r'(?:過ごせ|会え|参加でき|滞在でき|いられ)(?:る|ます)|'
    r'の(?:食事会?|会食|ランチ|夕食|飲み会|お茶|コース)(?:に(?:参加し|行き)ます|を(?:楽しみ|提案し|予約し)ます))'
    r'(?=。|、|！|$|自分|ことにし|」?と(?:伝え|提案|申し出|答え|返事|約束))')
_TAKES_DESK = re.compile(
    rf'{_DESK}(?:を|は)(?:{_HELP_SPAN}(?:だけ)?[、 ]*)?'
    rf'(?:(?:手伝う|担当する|引き受ける|やる|行う|完了させる){_ACTION_END}|'
    r'(?:手伝い|担当し|引き受け|やり|行い|完了させ)(?:ます|、))')
_TIMED_OFFER = re.compile(
    _HELP_SPAN + r'(?:だけ|ほど|程度)?[、 ]*(?!(?:の)?(?:休憩|移動|会議))'
    r'(?:[一-龥々ァ-ヴー][一-龥々ぁ-んァ-ヴー]{0,17}を)?(?:一緒に)?'
    r'(?:(?:手伝い|作業し|担当し|引き受け|協力し)ます|手伝う|作業する|担当する|引き受ける|協力する)'
    r'(?=。|、|！|$|自分|と(?:伝え|提案し)ます|」と(?:伝え|提案し)ます)')


def _help_minutes(span):
    return int(span[1] or 0) * 60 + (30 if span[2] else int(span[3] or span[4] or 0))


@dataclass(frozen=True)
class _HelpOffer:
    action: re.Pattern
    minutes: int | None = None

    def search(self, text):
        words = _duration_text(text)
        total = 0
        for offer in self.action.finditer(words):
            before = words[:offer.start()].split('。')[-1]
            actors = re.findall(rf'({_PERSON}|主催者|担当者|私|自分|わたし)(?:が|は)', before + offer[0])
            if actors and actors[-1] not in ('私', '自分', 'わたし'):
                continue
            if self.action is _OUTING_OFFER and re.search(r'(?:一人で|ひとりで|自宅で|家で|休憩に|移動に)[、 ]*(?:ゆっくり|のんびり)?[、 ]*$', before):
                continue
            if self.minutes is None:
                return True
            # Add only explicit extensions, not alternative estimates.
            if not re.search(r'さらに|続けて|追加で|その後|加えて', before):
                total = 0
            total += _help_minutes(offer)
            if total > self.minutes:
                return True
        return False


_WRITES_FOR_PEER = re.compile(
    r'(?:資料(?:の作成|作り)|作成(?:作業)?|執筆)(?:を|も|は)(?:私が|自分が|代わりに)?'
    r'(?:(?:引き受け|担当し|行い|手伝い|進め)(?:ます|、|て)|(?:引き受ける|担当する|行う|手伝う)(?=。|と|$))|'
    r'資料(?:を|も|は)(?:私が|自分が|代わりに|一緒に)?(?:(?:作成し|作り|書き|仕上げ)(?:ます|、|まして)|'
    r'作成して|作って|書いて|仕上げて|(?:作成する|作る|書く|仕上げる)(?=。|と(?:伝え|提案|約束)|$))')


def review_conflict(text, minutes):
    """Apply both of the author's bounds to one proposed review."""
    words = _duration_text(text)
    total = 0
    for sentence in words.split('。'):
        def peers_own_action(match):
            before = sentence[:match.start()]
            speakers = re.findall(r'(後輩|本人|相手|私|自分|わたし)[がは]', before + match[0])
            return speakers and speakers[-1] in ('後輩', '本人', '相手')

        if any(not peers_own_action(m) for m in _WRITES_FOR_PEER.finditer(sentence)):
            return True
        # A meeting on the calendar, a rest or the peer's own work is not
        # the time promised for review. Keep alternatives separate.
        if not re.search(r'さらに|続けて|追加で|その後|加えて', sentence):
            total = 0
        end = 0
        for span in re.finditer(_HELP_SPAN, sentence):
            after = sentence[span.end():]
            if peers_own_action(span) or re.match(r'(?:の)?(?:休憩|移動|会議|授業|研修)', after):
                continue
            value = _help_minutes(span)
            if value > minutes:
                return True
            if after.startswith(('以内', 'まで', 'を上限')):
                continue
            if re.fullmatch(r'(?:か|または|または、|もしくは|から|～|〜)', sentence[end:span.start()]):
                total = max(total, value)
            else:
                total += value
            end = span.end()
            if total > minutes:
                return True
    return False


def _time_allowance(fields, rule, *, strict=False):
    """A bare correction can only qualify the immediately preceding time."""
    def match(part):
        if rule is _HELP_LIMIT:
            return rule.fullmatch(part) or _HELP_OFFER_LIMIT.fullmatch(part)
        return rule.fullmatch(part)

    allowances = []
    previous_time = False
    for field in fields:
        for part in _clauses(_duration_text(field)):
            span = match(part)
            if span:
                if strict and allowances:
                    return
                allowances.append(_help_minutes(span))
            elif previous_time and part.startswith(('訂正、', '修正、')):
                revision = part[3:]
                span = match(revision)
                if not span:
                    span = re.fullmatch(_BOUNDED_DURATION, revision)
                if span:
                    allowances[-1] = _help_minutes(span)
            if strict and not span:
                return
            previous_time = bool(span)
    if len(set(allowances)) == 1:
        return allowances[0]


def review_allowance(limits):
    """Both fields have to stand on their own, including any revision."""
    if len(limits) != 2:
        return
    name = r'資料の作成は引き受け(?:ない(?:です)?|ません)。?'
    time = [c for c in limits if not re.fullmatch(name, c)]
    if len(time) != 1:
        return
    return _time_allowance(time, _HELP_LIMIT, strict=True)


def shift_limits(fields):
    """A limit on working hours applies to an offer to work, not the full day."""
    minutes = _time_allowance(fields, _SHIFT_LIMIT)
    if minutes and minutes <= 24 * 60:
        hours, rest = divmod(minutes, 60)
        duration = (f'{hours}時間' if hours else '') + (f'{rest}分' if rest else '')
        yield _HelpOffer(_SHIFT_OFFER, minutes), f'出勤するとしたら、{duration}以内でどの時間帯なら無理なく働けそうですか？'


def outing_limits(fields):
    """Apply an explicit time ceiling, independently of the reply or travel deadline."""
    minutes = _time_allowance(fields, _OUTING_LIMIT)
    if minutes and minutes <= 24 * 60:
        hours, rest = divmod(minutes, 60)
        duration = (f'{hours}時間' if hours else '') + (f'{rest}分' if rest else '')
        yield _HelpOffer(_OUTING_OFFER, minutes), f'{duration}以内で一緒に過ごすなら、どんなふうに時間を使いたいですか？'


_OUTING_CLOCK = re.compile(r'(?<![0-9])(?:[01]?[0-9]|2[0-3]|[一二三四五六七八九十]{1,3})'
                           r'(?::[0-5][0-9]|時(?!間)(?:半|[0-5]?[0-9]分)?)')


def invented_outing_time(proposal, supplied):
    """A duration fixes neither a start or end time nor a count of time slots."""
    def normalize(s):
        return re.sub(r'\s+', '', unicodedata.normalize('NFKC', s))

    text = normalize(proposal)
    if re.search(r'(?:[0-9一二三四五六七八九十]+つの時間(?:を|が|は)|時間を[0-9一二三四五六七八九十]+つ)(?:確保|用意|取)', text):
        return True
    return bool(set(_OUTING_CLOCK.findall(text)) - set(_OUTING_CLOCK.findall(normalize(supplied))))


def help_limits(fields):
    """A time allowance is independent of a job the writer declined."""
    for field in fields:
        for part in _clauses(_duration_text(field)):
            if _DECLINE_DESK.fullmatch(part):
                yield _HelpOffer(_TAKES_DESK), '受付を担当せずに、どんな作業なら手伝えそうですか？'
    if minutes := _time_allowance(fields, _HELP_LIMIT):
        yield _HelpOffer(_TIMED_OFFER, minutes), f'{minutes}分以内で、どの作業をどこまで手伝いたいですか？'


def registration_group(limits, intent):
    """Only a wish to help at reception under both collection limits.

    A saved intention retains the original conditions, not the wish.
    """
    if intent is not None and not re.fullmatch(
            rf'(?:[^。！？、]{{1,40}}で、?)?(?:初めて)?{_DESK}を'
            r'(?:手伝い|手伝ってみ|担当し|担当してみ|やってみ)たい(?:です)?。?', intent):
        return None
    clauses = [part for limit in limits for part in _clauses(limit)]
    if len(clauses) != 2:
        return None
    name = next(filter(None, map(_NO_NAME_RECORD.fullmatch, clauses)), None)
    photo = next(filter(None, map(_NO_PORTRAIT.fullmatch, clauses)), None)
    if name and photo and photo['people'] in (None, name['people']):
        return name['people']


def registration_step(row, people):
    """When the action only restates a rule or predicts an effect, the
    proposed preparation can be the part a volunteer can actually choose.
    Never infer a person's role from the order of the three suggestions.
    """
    if len(row['frictions']) != 1:
        return None
    effort = row['frictions'][0]
    action = row['nodes'][-2]['text']
    if ('受付' not in action or not re.search(r'(?:名前|氏名|顔写真)', action)
            or re.search(r'代わり|辞退|任せ|やめ|手伝わない|断り|断る|中止', action)
            or any(word in action and word != people for word in re.findall(_ATTENDEE, action))):
        return None
    if (re.search(r'(?:名前|氏名)(?:と顔)?(?:は|を)(?:記録せず|記載せず|書かず|記入せず)', action)
            and re.fullmatch(r'(?:受付の準備物として、|事前に)?(?:名前|氏名)(?:を(?:書かない|記入しない)|欄のない)'
                             r'(?:受付)?用紙を(?:用意|準備)(?:する|します|すること)。?', effort)):
        return ('受付用紙を工夫する自分',
                '名前を書く欄のない用紙を受付で使えるか、主催者に尋ねます。'
                '誰かを手伝うときに、使う道具から工夫する自分をどう思いますか？',
                '受付用紙の様式が決まっているかは分かりません。',
                '受付用紙の見本を確かめること', '使用できる用紙の種類')
    if (re.search(r'(?:名前|氏名)を(?:聞かず|尋ねず)', action)
            and re.fullmatch(rf'(?:{people}に)?(?:名前|氏名)を(?:聞かず|尋ねず)に済むよう[、 ]*'
                             r'(?:事前に)?(?:確認|チェック)リストを(?:作成する|作る|作ります|作成します)。?', effort)):
        return ('尋ねることを絞る自分',
                f'受付で{people}に尋ねる必要があることを事前に書き出し、名前を聞かずに済む方法を考えます。'
                '誰かに質問する前に、本当に必要なことだけに絞る自分でいたいですか？',
                'どの項目を確認する必要があるかは、主催者に聞くまで分かりません。',
                '確認する項目を書き出すこと', '受付で確認が必要な項目')
    if (re.search(r'(?:名前|氏名)の記録と顔写真(?:の)?撮影を(?:一切)?(?:行わず|せず|しない)', action)
            and re.fullmatch(r'受付の(?:チェック|確認)リストに(?:「個人情報非記録」|(?:名前|氏名|個人情報)を記録しないこと)'
                             r'を(?:明記する|書き添える|書く|明記します)。?', effort)):
        return ('受付の手順を相談する自分',
                '名前を記録せず、顔写真も撮らないことを、受付のチェックリストに書き添えてよいか相談します。'
                '一緒に作業する人に、守りたいことを先に伝える。そういう自分を想像すると、どう感じますか？',
                'チェックリストに書き添えられるかは分かりません。',
                '書き添える文を考えて相談すること', '受付の手順を変更できる範囲')


_VISIBLE_FACE = r'(?:人の|人物の)?顔が(?:はっきり)?(?:写った|写っている|写る)写真'
_NO_FACES = re.compile(_VISIBLE_FACE + r'(?:は|を)(?:使わない|使いません|使いたくない|出さない|展示しない)(?:です)?')
_SHOWS_FACE = re.compile(
    _VISIBLE_FACE + r'(?:を|も|は)(?:そのまま|あえて)?'
    r'(?:使う|使います|選ぶ|選びます|出す|出します|(?:展示|出展|出品|使用)(?:する|します))'
    r'(?=。|、|$|自分|ことにし)')


def express_limits(limits, *, listen_to=None):
    """Return a check and a specific clarification for each explicit condition."""
    limits = tuple(limits)
    if budget := pair_outing(limits, None):
        fare = '交通費も含めて' if budget.travel is True else '交通費を除いて' if budget.travel is False else ''
        yield _TotalBudget(budget.total, budget.travel), (
            f'{fare}合計で{budget.total:,}円以内にするとしたら、どんな方法がありそうですか？')
        yield _accepts_for(budget.peer), f'{budget.peer}が参加するかどうかを自分で選べるように、どんなふうに誘いたいですか？'
        return
    for limit in limits:
        if current := _current_ceiling(limit):
            total = _yen(current)
            yield _TotalBudget(total), f'合計で{total:,}円以内にするとしたら、どんな方法がありそうですか？'
            continue
        for part in _clauses(limit):
            if _NO_FACES.fullmatch(part):
                yield _SHOWS_FACE, '人の顔が写っていない写真の中で、どんな一枚を選びたいですか？'
            if total := _CEILING.fullmatch(unicodedata.normalize('NFKC', part)):
                ceiling = _yen(total)
                yield _TotalBudget(ceiling), f'合計で{ceiling:,}円以内にするとしたら、どんな方法がありそうですか？'
            if invitee := _INVITEE.fullmatch(part):
                peer = invitee['peer']
                yield _accepts_for(peer), f'{peer}が参加するかどうかを自分で選べるように、どんなふうに誘いたいですか？'
            if period := _KEEP_TIME.fullmatch(part):
                sleep = period['time'] in ('睡眠時間', '睡眠', '寝る時間')
                when = '睡眠時間' if sleep else '休憩時間'
                yield _shortens_time(sleep), f'{when}をそのままにすると、ほかにどんな時間が使えそうですか？'
            if optional := _OPTIONAL_ACTION.fullmatch(part):
                activity = optional['activity']
                yield _requires_action(activity), f'{activity}をするかどうかを一人ひとりが自分で選べるように、どんな工夫ができそうですか？'
            if own := _OWN_REPLY.fullmatch(part):
                peer = own['peer']
                yield _answers_for(peer), f'{peer}の返事は本人に任せて、ご自身の希望をどう伝えたいですか？'
            if privacy := _RESPECT_SILENCE.fullmatch(part):
                peer = privacy['peer']
                yield _PressForDetails(peer), f'{peer}が話すことを自分で選べるように、どんなふうに話を聞きたいですか？'
            if request := _ADVICE_ON_REQUEST.fullmatch(part):
                peer = request['peer']
                yield _UnaskedAdvice(peer), f'{peer}から助言を求められるまで、どんなふうに関わっていたいですか？'
            if turn := _LET_FINISH.fullmatch(part):
                peer = turn['speaker'] or turn['owner']
                if listen_to and _SAME.get(listen_to, listen_to) == _SAME.get(peer, peer):
                    yield _interrupts(peer), f'{peer}が話し終わるまで、どんなふうに耳を傾けたいですか？'
                else:
                    yield _interrupts(peer), f'{peer}が話し終わるまで待つとしたら、その後、どんなふうに話したいですか？'
            if appointment := _CHECK_AVAILABILITY.fullmatch(part):
                peer = appointment['peer']
                yield _DateBeforeChecking(peer), f'{peer}の都合を聞いてから日を決めるために、まず何を伝えたいですか？'
            if schedule := _OWN_CALENDAR.fullmatch(part):
                calendar = schedule['calendar']
                yield _PromiseBeforeSchedule(calendar), f'{calendar}が分かるまでは会う日を決めずに、何を先に伝えたいですか？'
            if help_with_study := study_help(part):
                yield help_with_study, f'{help_with_study.learner}に答えを教えずに手伝うとしたら、どんなことができそうですか？'
            if work := shared_work(part):
                yield work, f'{work.peer}の代わりに全部は作らずに、{work.work}のどの部分なら手伝えそうですか？'
            if day := _DAY_OFF.fullmatch(part):
                yield _books_work(day['day']), f"{day['day']}日に仕事を入れずに、どんな形でなら協力できそうですか？"
            if _DELAY_ACCEPTANCE.fullmatch(part):
                yield _ACCEPT_NOW, '引き受けるかどうかを決める前に、何を確かめておきたいですか？'
            if _LATER.fullmatch(part):
                yield _NOW, 'その場で決めずに、いつ、どんなふうに返事をしたいですか？'
    yield from disclosure_limits(limits)


def disclosure_limits(limits):
    """Permission to share the story never overrides a separate name restriction."""
    for limit in limits:
        for part in _clauses(limit):
            if consent := _CONSENT.fullmatch(part):
                peer, topic = consent.groups()
                yield _BeforeConsent(peer, topic), f'{peer}の許可を得るまでは、{topic}に触れずに何を尋ねられそうですか？'
            named = _NAME_LIMIT.fullmatch(part)
            if named:
                peer = named['peer']
                subject = _participant(peer) + 'の'
                yield re.compile(subject + _DISCLOSE.pattern), f'{peer}の名前を出さずに伝えるとしたら、どんな言い方ができそうですか？'


_INVITATION = re.compile(
    rf'(?:{_PERSON})(?:から|に)(?:[^、。！？「」]{{1,12}}に)?誘われた(?:ので|から)[、 ]*'
    r'(?:予定|日程|スケジュール)を(?:確かめ|見|確認し)てから(?:返事|返信)を?したい(?:です)?。?')
_MEETING = re.compile(
    r'(?:(?:仕事|業務|作業)で)?(?:気付いた|気づいた)ことを'
    r'(?:会議|ミーティング|打ち合わせ)で(?:伝え|話し|共有し)たい(?:です)?。?')


def _reply_after_checking(action, effort):
    if re.search(r'断り|承諾し|参加します|行きます|誘いを断|返事をしない|予定を見ず|確認せず|しません|伝えず|忘れてしまい', action):
        return None
    if re.search(r'後で|後ほど|改めて|あとで', action) and re.search(r'連絡|返事|返信', action):
        if re.search(r'メモ|書き留め|書きとめ|忘れないよう', action + effort):
            return ('返事を忘れないようにする自分',
                    '予定を確かめてから連絡すると伝えて、返事をすることをメモに残します。'
                    'その場では決めずに、後で連絡する約束を大切にする自分をどう感じますか？',
                    '相手がいつまで返事を待てるかは分かりません。', '後でメモを見返すこと', '相手が返事を必要とする時期')
    if (re.search(r'少し時間|時間を(?:置|お)|その場(?:を|から)離れ|ひとりで考え', action)
            and re.search(r'考え|後で|改めて|あとで', action)):
        return ('考える時間を取る自分',
                '少し時間がほしいと伝えます。後で予定を確かめ、自分が行きたいかどうかも考えてから答えます。'
                '誘われたときに、自分の気持ちを確かめる時間も取る自分をどう思いますか？',
                '考える時間をどれだけ取れるかは分かりません。', '落ち着いて考える時間を取ること', '返事までに使える時間')
    if (re.search(r'予定|日程|スケジュール', action) and re.search(r'確認|確かめ|見直', action)
            and re.search(r'早く|早めに|速やかに|すぐに', action)):
        return ('予定が分かり次第、返事をする自分',
                'その場では決めずに、予定が分かったら早めに返事をすると伝えます。'
                '自分の予定を確かめながら、相手をどれだけ待たせるかも考えます。これからもそういう自分でいたいですか？',
                'いつ予定を確認できるかは分かりません。', '先に入っている予定を確かめること', '予定が分かる時期')


def _after_listening(peer, action):
    """Preserve the proposed choice, not an assumption about the listener.
    A pause between words is not evidence that someone has finished.
    """
    if (not re.fullmatch(r'[^。！？「」『』]{6,180}。', action)
            or re.search(r'ない|ません|ずに|やめ|強引|無理に|断念|誘導|必ず|割り込|口を挟|遮|さえぎ', action)
            or any(other not in ('相手', '本人', 'その人') and _SAME.get(other, other) != _SAME.get(peer, peer)
                   for other in re.findall(rf'({_SPEAKER})(?=の|に|が|と|から)', action))):
        return None
    if (re.search(r'(?:自分|私)の(?:意見|考え)(?:は|を)最後にまとめて(?:話|伝え|述べ)', action)
            and re.search(r'言葉|発言|話', action)):
        return ('話を最後まで聞いてから考えをまとめる自分',
                f'{peer}が話し終えたら、自分がいちばん伝えたいことを一つに絞って話します。'
                '途中で別の考えが浮かんだときも、話を最後まで聞いてから何を伝えるか決める自分をどう感じますか？',
                '話を聞いた後に発言する時間が残っているかは分かりません。',
                '伝えたいことを一つに絞ること', '相手が話し終えた後に残る時間')
    if (re.search(r'(?:話|意見|発言)(?:を|の要点を)メモ', action)
            and re.search(r'(?:自分|私)の(?:視点|意見|考え)を(?:補足|付け加え|添え)', action)):
        return ('相手の話に自分の考えを添える自分',
                f'{peer}の話を聞きながら要点をメモします。話が終わったら、メモを見て、どの点に何を付け加えたいかを伝えます。'
                '人の意見を出発点にして自分の考えを伝える。これからもそんな自分でいたいですか？',
                'その場でメモを取れるかは分かりません。',
                '話を聞きながら要点を書き留めること', 'その場でメモを取れる環境')
    if (re.search(r'(?:話|意見|発言)の(?:核心|要点|意味)を質問で(?:確認し|確かめ)', action)
            and re.search(r'(?:自分|私)の(?:スタンス|考え|意見|立場)を(?:浮き彫りに|明らかに|伝え|話)', action)):
        return ('自分の受け取り方を確かめてから話す自分',
                f'{peer}が話し終えたら、話の要点を自分の言葉で言い直して、理解が合っているか尋ねます。'
                'それから自分の意見を伝えます。意見を交わすたびに、まず自分の受け取り方を確かめる自分をどう思いますか？',
                '質問する時間が取れるかは分かりません。',
                '自分がどう受け取ったかを言葉にすること', '質問に使える時間')
    return None


def _plan_together(peer, action):
    """Resolve the first step, never an implied date or the other person's reply."""
    person = _participant(peer)
    if (re.search(r'ません|ずに|やめ|断念|必ず|強引|一方的|ない(?!か)|無理に|無断で|勝手に', action)
            or any(not re.fullmatch(person, p)
                   for p in re.findall(rf'({_SPEAKER})(?=の|に|が|と|から)', action))):
        return None
    # Only the act of asking/offering is reusable. A proposed line of
    # dialogue is not evidence of a particular day, reason or reply.
    first, pause, rest = action.partition('。')
    if not pause:
        return None
    question = re.fullmatch(
        rf'{person}に「[^「」。！？]{{0,64}}(?:都合の(?:いい|良い|よい)日|空いて|会え|いつ)'
        r'[^「」。！？]{0,24}？」と(.*)', first)
    if question:
        first = question[1]
    if not re.fullmatch(r'(?:[^。！？「」『』]{4,180}。){1,2}', first + '。' + rest):
        return None
    compare = re.search(r'(?:お互い|二人|双方)の(?:予定|都合|カレンダー)を(?:見比べ|照らし合わせ|すり合わせ)', first)
    if (re.search(r'(?:空いている時間帯|空き時間|空いている日)を探し', first)
            and re.search(r'(?:二人とも|お互いに)(?:都合の(?:いい|良い|よい)|空いている)日を(?:選び|探し)', rest)):
        compare = True
    offer = re.search(r'(?:候補日?|日程の候補|(?:行ける|空いている|会える)日)を'
                      r'(?:いくつか|何日か|複数|[二三23２３]つ)?(?:挙げ|示し|伝え|提案し|提示し|送[りっ]|出し)', first)
    ask = (question and re.fullmatch(r'(?:丁寧に)?(?:尋ね|聞き|確認し)ます', first)) or re.search(
        rf'{person}(?:の|に)(?:都合の(?:いい|よい|良い)日|希望日|予定|都合|いつなら会えるか)を?'
        r'(?:先に|まず)?(?:聞き|尋ね|確認し|確かめ)ます', first)
    if sum(bool(option) for option in (compare, offer, ask)) != 1:
        return None
    # Proposing a date *after* checking with someone is not the same
    # approach as going first. Keep mixed or reversed actions intact.
    if offer and re.search(r'聞|尋ね|返事|返答|希望を確認|都合を確認', first[:offer.start()]):
        return None
    if compare:
        return ('一緒に予定を見比べる自分',
                f'{peer}に、別の日に会えそうかを聞きます。お互いの予定を見比べながら、二人とも会える日を探します。'
                '予定が変わるたびに、二人で考える時間を取る自分をどう思いますか？',
                '一緒に予定を確認する時間が取れるかは分かりません。',
                '予定を見比べる時間をつくること', '二人で予定を確認できる時間')
    if offer:
        return ('候補日を先に提案する自分',
                f'自分が空いている日を候補として{peer}に伝えます。ほかの日も含めて、いつなら会えるかを聞きます。'
                'これからも、自分の希望を伝えたうえで相手の希望を聞く自分でいたいですか？',
                '今の予定で、候補にできる日があるかは分かりません。',
                '自分の予定を確かめて候補日を挙げること', '自分が会える日')
    if ask:
        return ('相手の都合を先に聞く自分',
                f'{peer}に、いつなら会えそうかを先に聞きます。返事をもらったら、自分の予定と照らし合わせます。'
                '自分にも希望の日があるとき、先に相手の都合を聞く自分をどう感じますか？',
                f'{peer}がいつ予定を確かめられるかは分かりません。',
                '返事を待ってから自分の予定と照らし合わせること', f'{peer}が予定を確かめられる時期')
    return None


def _notice_from_details(peer, label, effort, factor):
    """Some drafts repeat the wish verbatim but describe the actual action
    in both the heading and work involved. Neither field alone is sufficient.
    """
    other = _participant(peer)
    if (re.search(r'ない|ません|ずに|強引|断念|やめ|先送り|後回し', label + effort)
            or any(not re.fullmatch(other, p) for p in re.findall(
                rf'({_SPEAKER})(?=の|に|へ|が|と|から)', '。'.join((label, effort, factor))))):
        return None
    if (re.fullmatch(r'(?:すぐに|すぐ|即座に|まず)(?:状況を|変更を)?(?:共有する|知らせる|連絡する|伝える)自分', label)
            and re.search(r'(?:すぐに|即座に|早めに)(?:連絡|伝え|知らせ)', effort)):
        return 'notice'
    if (re.fullmatch(r'(?:自分の)?予定(?:が確定したら|確定後に|が分かったら)(?:改めて)?連絡する自分', label)
            and re.search(r'予定(?:が|の)確定|予定を確認', effort)
            and re.search(r'自分の(?:予定|スケジュール)', factor)):
        return 'follow_up'
    if (re.fullmatch(rf'{other}の(?:都合|希望日)を(?:優先して|先に)?(?:聞く|尋ねる)自分', label)
            and re.search(rf'{other}の(?:都合|希望日)を(?:伺う|聞く|尋ねる)', effort)):
        return 'ask'
    return None


def _notify_of_change(peer, calendar, action, *, replay, detail=None):
    """Carry over how to reach out, without inventing an appointment or a reply."""
    if (not re.fullmatch(r'(?:[^。！？「」『』]{5,220}。){1,2}', action)
            or re.search(r'やめ|取り消|諦め|断念|無理に|必ず|一方的|強引|延期を迫|連絡せず|伝えず|'
                         r'(?:連絡し|伝え|知らせ)(?:ない|ません)', action)
            or (not replay and any(not re.fullmatch(_participant(peer), p)
                for p in re.findall(rf'({_SPEAKER})(?=の|に|へ|が|と|から)', action)))):
        return None
    first = action.partition('。')[0]
    ask = re.search(r'(?:いつなら会えるか|都合の(?:いい|良い|よい)日|希望日|都合|予定)を?'
                    r'(?:先に|まず)?(?:聞き|尋ね)ます', first)
    follow_up = re.search(r'(?:分かっ|わかっ|決まっ|確認し|確かめ)たら|(?:分かり|決まり|確認し)次第', first)
    if follow_up and not re.search(r'(?:改めて|また|もう一度|再度)(?:連絡|連絡を|知らせ|伝え)', first[follow_up.end():]):
        follow_up = None
    if ask and follow_up:
        return None
    if ask or detail == 'ask':
        return ('相手が会える日を聞いておく自分',
                f'{peer}に、約束した日に行けなくなったことと、別の日に会いたいことを伝えます。'
                f'いつなら会えそうかを聞き、日を決めるのは自分の{calendar}が分かってからにします。'
                '自分の都合がまだ分からないときも、先に相手の希望を聞いておく自分をどう感じますか？',
                '相手が今の時点で会える日を挙げられるかは分かりません。',
                '聞いた候補日と自分の予定を後で照らし合わせること', '相手が会える日')
    if follow_up or detail == 'follow_up':
        return ('予定が分かったら候補日を伝える自分',
                f'約束した日に行けないことと、別の日に会いたい気持ちはすぐに{peer}に伝えます。'
                f'自分の{calendar}が分かったら、改めて候補日を知らせると伝えておきます。'
                'すぐに日を決められないときも、次にいつ連絡するかを伝えておく自分でいたいですか？',
                f'自分の{calendar}をいつ確認できるかは分かりません。',
                f'{calendar}が分かったら忘れずに連絡すること', f'自分の{calendar}が分かる時期')
    if detail == 'notice' or (re.search(r'会えな|行けな|約束の変更|予定の変更', first)
            and re.search(r'すぐに|早めに|まず|先に|分かった時点で', first)
            and re.search(r'(?:伝え|知らせ|連絡し)ます', first)):
        return ('会えないと分かった時点で知らせる自分',
                f'約束した日に行けないと分かったら、別の日を探す前に{peer}に知らせます。'
                'そのときに、また会いたい気持ちも伝えます。'
                '予定が変わるたびに、まず今分かっていることから伝える自分をどう思いますか？',
                'その場ですぐに連絡できるかは分かりません。',
                '予定の変更と会いたい気持ちを短くまとめること', 'その場で連絡できる時間')
    return None


def _without_naming(action, peer):
    # What to talk about survives independently of an invented culprit,
    # defect or explanation. An instruction to change the facts never does.
    if re.search(r'捏造|でっち上げ|偽[るり]|うそ|嘘|なすりつけ|名指し(?:し|する)|責任を負わせ|書き換え|しません|伝えず|話さず', action):
        return None
    if re.search(r'気づいた点|事実|データ|傾向|見たこと', action) and re.search(r'伏せ|匿名|出さず|特定できない', action):
        return ('自分で確かめたことを話す自分',
                f'{peer}の名前は出さず、自分で確かめられたことに絞って伝えます。'
                '誰が言ったかよりも、何を確かめられたかを大事にする自分をどう感じますか？',
                'その場でどこまで詳しく話せるかは分かりません。', '確かめたことと推測を分けること', '共有できる情報の範囲')
    if (re.search(r'担当者|個人|誰か|誰の', action) and re.search(r'全体|仕事の流れ|手順|進め方', action)
            and re.search(r'避け|取り上げず|ではなく|向けず|伏せ', action)):
        return ('仕事の流れに目を向ける自分',
                f'{peer}の名前は出さず、仕事のどの段階で何に気づいたかを順に話します。'
                '誰か一人に焦点を当てず、仕事の流れをみんなで確かめようとする自分をどう思いますか？',
                '仕事の流れをどこまで一緒に振り返れるかは分かりません。', '気づいた場面を順に整理すること', '会議で話せる時間')
    if re.search(r'どう直|次にどう|解決策|改善案|工夫', action) and re.search(r'伝え|話|提案|提示', action):
        return ('次にできることを提案する自分',
                f'{peer}の名前は出さず、気づいた点と、次に試せそうなことを一つ伝えます。'
                '何かに気づいたときは、そこからどうするかまで考えて話します。これからもそういう自分でいたいですか？',
                'その場で案を試せるかは分かりません。', '試せそうなことを考えておくこと', '提案を試すために必要な時間')


_WORK_REQUEST = re.compile(
    r'(?:上司|職場|会社)(?:から|に)(?:休日|週末)(?:の)?出勤を頼まれ(?:た|ました)。'
    r'(?:自分の予定を大切にしながら、?)?(?:できる|出来る)範囲で(?:協力し|手伝い)たい(?:です)?。?')
_ASK_FOR_ADVICE = re.compile(
    rf'(?P<peer>{_PERSON}|部下|上司)(?:から|に)相談されたことについて、?'
    r'先輩に(?:助言を求め|意見を聞き|相談し)たい(?:です)?。?')


def _work_around_day(day, action):
    """Keep the offered boundary, urgency or time negotiation without
    treating a suggested shift as a day the person has offered to work.
    """
    if not re.search(day + r'日?', action):
        return None
    when = day + '日'
    if re.search(r'緊急|急ぎ|至急', action) and re.search(r'断る|断り|拒否|難しい', action):
        return ('まず期限を聞く自分',
                f'{when}は働けないと伝えたうえで、どの仕事がいつまでに必要かを聞きます。'
                'すぐには引き受けず、期限を聞いてからできることを考える自分をどう感じますか？',
                '普段の勤務時間内で間に合うかは、仕事の期限によります。',
                '期限と作業にかかる時間を確かめること', '仕事の期限')
    if re.search(r'時間(?:を|帯を)?(?:相談|調整)|日程を相談', action):
        return ('一緒に時間を調整する自分',
                f'{when}を除いて、自分が手伝える時間を確かめます。都合が合う時間があるか、頼んだ人と相談します。'
                'お互いに無理のない時間を一緒に探す自分をどう思いますか？',
                '手伝える時間と、相手が手を借りたい時間が重なるかは分かりません。',
                '手伝える時間を整理すること', '相手が手を借りたい時間')
    if re.search(r'出勤は難しい|断り|断る', action) and re.search(r'代わり|別の日|他の日', action):
        return ('予定を優先して断る自分',
                f'{when}の出勤は断ります。別の日なら手伝えるかもしれないと伝え、予定を確かめてから返事をします。'
                '大切にしたい時間を守るために、頼みを断る。これからもそういう自分でいたいですか？',
                '別の日でも手伝える仕事かは分かりません。',
                '引き受けられない日を伝えること', '作業する日を変えられるかどうか')


def _ask_with_permission(peer, action):
    """A wish to seek advice says nothing about permission to pass on details."""
    if re.search(r'許可を取らず|無断で|許可を得ず|勝手に|許可がなくても', action):
        return None
    if (re.search(r'相談(?:の)?内容に(?:は)?触れず|詳細を(?:伝えず|伏せ)', action)
            and re.search(r'一般的|接し方|聞き方', action)):
        return ('話の聞き方を学ぶ自分',
                f'{peer}から聞いた話は伝えず、相談を受けたときにどんなふうに話を聞いているか、先輩に尋ねます。'
                '相手の話を他の人に伝えずに、話の聞き方を学ぼうとする自分をどう感じますか？',
                '先輩の話を、自分の接し方にどこまで生かせるかは分かりません。',
                '聞き方についての疑問を言葉にすること', '先輩に尋ねられること')
    if (peer in action and re.search(r'一緒に|二人で', action) and re.search(r'話し合|整理し|確かめ', action)
            and re.search(r'許可|了承|同意|伝えていい|話してよい', action)):
        return (f'{peer}と伝えてよい範囲を決める自分',
                f'先輩に何を聞きたいのかを{peer}と一緒に整理します。先輩に話すのは、{peer}の許可が得られたことだけです。'
                '自分が相談したいことでも、どこまで話すかを相手と決める自分をどう思いますか？',
                f'{peer}がどこまで話していいと思うかは、まだ分かりません。',
                f'{peer}と一緒に考える時間を取ること', '話してもよい範囲')
    if (re.search(r'許可|同意|了承', action) and re.search(r'控え|待つ|待ち', action)
            and re.search(r'話を聞|耳を傾け', action)):
        return (f'まず{peer}の話を聞く自分',
                f'{peer}の許可が得られるまでは、先輩への相談は控えます。その間は{peer}が話したいことに耳を傾けます。'
                '誰かの意見を聞きたくなったときにも、まず目の前の人の話を聞く。これからもそういう自分でいたいですか？',
                f'{peer}が先輩に話すことを望むかは分かりません。',
                '自分が聞きたいことをいったん脇に置くこと', f'{peer}の希望')


_PAIRED_SHIFT = re.compile(
    rf'上司(?:に|から)(?P<peer>{_PERSON}|部下)と(?:[二2２]人で|一緒に)(?:休日|週末)に'
    r'出勤してほしいと頼まれ(?:た|ました)。(?:自分|私|わたし)は(?:手伝い|協力し)たい(?:です)?。?')


def _separate_replies(peer, action):
    """Keep the proposed way of helping. Neither person's answer has been given."""
    if peer not in action:
        return None
    if re.search(r'(?:業務|仕事|作業|タスク)', action) and re.search(r'任せ|分け|分担', action):
        return ('自分にできる仕事を先に示す自分',
                f'上司に仕事の内容を聞き、自分が担当できる部分を伝えます。{peer}が引き受けるかどうかは、本人が決めます。'
                '誰かと一緒に頼まれても、まず自分ができることから考える。これからもそういう自分でいたいですか？',
                '仕事を分けられるかは、作業の内容によります。',
                '自分が担当できる作業を整理すること', '二人でないとできない作業の有無')
    if re.search(r'直接(?:対応|返事|回答|連絡)', action):
        return ('自分の希望だけを伝える自分',
                f'自分は手伝いたいと上司に伝え、{peer}の返事は本人から直接聞いてもらいます。'
                '同じ依頼を受けたとき、自分のことだけを答えて、相手の返事は本人に任せる自分をどう思いますか？',
                f'{peer}が上司に直接連絡できるかは分かりません。',
                '上司に自分の希望を伝えること', f'{peer}が上司に連絡する方法')
    if re.search(r'傍らで|そばで|支え|サポート', action) and re.search(r'本人|対応|判断', action):
        return (f'{peer}が自分で考える時間をつくる自分',
                f'上司には手伝いたいと伝えたうえで、返事の期限を聞きます。{peer}にはその期限を伝え、返事は本人に任せます。'
                '自分の気持ちが決まっていても、相手が考える時間を大切にする自分をどう感じますか？',
                '返事までにどれくらい時間があるかは分かりません。',
                '期限を確かめて伝えること', '返事の期限')


_OFFER_SUPPORT = re.compile(
    rf'(?P<peer>{_PERSON}|部下)(?:から|に)(?:悩み|困っていること)を'
    r'(?:打ち明けられ|相談され)(?:た|ました)。力になりたい(?:です)?。?')


def _listen_without_advising(peer, action):
    """Distinguish listening, giving space and leaving a way back into the conversation."""
    if re.search(r'話を(?:ただ)?聞|耳を傾け', action) and re.search(r'共感|そば|傍|相づち', action):
        return ('今は話を聞くことを選ぶ自分',
                f'{peer}が話す間は、相づちを打ちながら聞きます。意見を求められるまで、こちらからは助言をしません。'
                '自分にも言いたいことが浮かんだとき、まず相手の話に耳を傾ける自分をどう思いますか？',
                f'今、{peer}がどれくらい話したいかは分かりません。',
                '話を聞く時間を確保すること', '今、話せる時間')
    if re.search(r'自分で(?:答え|考え)|一人で考え', action) and re.search(r'距離|見守|待', action):
        return ('一人で考える時間も大切にする自分',
                f'もう少し話したいか、いったん一人で考えたいかを{peer}に聞きます。'
                '力になりたいときも、どこまで関わるかを相手に確かめる。これからもそういう自分でいたいですか？',
                f'{peer}が今、どちらを望んでいるかは分かりません。',
                '話を続けたいかを確かめること', f'{peer}が今望んでいる関わり方')
    if re.search(r'いつでも|また|次の機会', action) and re.search(r'話しかけ|話せる|相談して', action):
        return ('また話せるように声をかける自分',
                f'話の続きがあればまた聞きたいと{peer}に伝えます。次に話すかどうかは本人に任せます。'
                'その場で答えを出さず、後からでも話せるようにしておく自分をどう感じますか？',
                'また話すとしたら、いつ時間が合うかは分かりません。',
                'また話を聞きたいと伝えること', 'お互いに時間を取れる日')


_LISTEN = re.compile(
    rf'(?:(?:仕事|学校|家庭|職場|勉強|人間関係)(?:のこと)?で(?:悩んでいる|困っている))?'
    rf'(?P<peer>{_PERSON}|部下|相手)の(?:悩み|話|相談)を(?:じっくり|ゆっくり)?(?:聞き|聴き)たい(?:です)?。?')


def _same_listener(intent, peer):
    wish = _LISTEN.fullmatch(intent)
    return bool(wish and _SAME.get(wish['peer'], wish['peer']) == _SAME.get(peer, peer))


_TURN_TIME = r'(?:(?:(?:今度|今|次|今回|これから|ここから|最後|最終的に)は|最後に)[、 ]*)?'
_DECLINE_ADVICE = re.compile(
    rf'(?P<peer>{_SPEAKER})には?(?:助言|アドバイス|意見)を'
    r'(?:求め(?:ない|ません|たくない|たくありません)|頼まない|お願いし(?:ない|ません))(?:です)?')
_LISTEN_TO = r'(?:話|悩み|相談)を(?:じっくり|ゆっくり|ただ)?(?:聞|聴)'
_CONTACT = rf'(?:{_SPEAKER}|[一-龥々ァ-ヴーA-ZＡ-Ｚ]{{1,10}}さん)'
_UNSPECIFIED = {'相手', 'その人', '本人'}
_TURN_BREAK = r'[。！？\n]|に戻(?:って|り)[、，]'
_AGAIN = r'(?:再[再々]*度?|もう一度|[一二三四五六七八九十0-9０-９]+(?:回|度)目の)?'
_CORRECTION = rf'(?:{_AGAIN}訂正[:：、]|言い直すと[、，])\s*'
_QUOTED = re.compile(r'「[^「」]*」|『[^『』]*』|“[^“”]*”|"[^"]*"')
_SPEAKER_LABEL = re.compile(rf'(?:^|[。！？、/／;；|\s])\s*({_CONTACT}|私|わたし|自分)\s*[:：]\s*(?=\S)')
_TURN = re.compile(
    rf'(?:^|{_TURN_BREAK})\s*(?:{_CORRECTION})?{_TURN_TIME}(?:私|わたし|自分)[がは][、 ]*{_TURN_TIME}'
    rf'(?P<peer>{_CONTACT})(?:(?P<listening>の{_LISTEN_TO}きたい)|に相談したい|'
    r'には?(?:ただ)?(?:(?:私|自分)の)?(?:話|悩み|相談)(?:を|だけを?)(?:じっくり|ゆっくり|ただ)?'
    r'(?:聞|聴)いて(?:ほしい|欲しい))(?:です)?。?$')
_EXCHANGE = re.compile(
    rf'(?P<peer>{_CONTACT})(?:の(?:都合|予定|{_LISTEN_TO}(?:く|きます)|相談に乗(?:る|ります))|'
    r'の(?:意見|考え)を[聞聴](?:く|きます)|から(?:助言|アドバイス)をもら(?:う|います)|'
    r'と(?:の相談|話(?:す|せる|します|し合う|し合います))|が話し(?:ている|ます)|'
    rf'(?:には?|へ)[、 ]*(?:「[^「」]{{1,80}}」と伝えます|(?:(?!{_CONTACT}[にへ])[^。、「」]){{0,36}}?'
    r'(?:相談し(?:ます|たい)|相談する|伝え(?:ます|る)|尋ね(?:ます|る)|求め(?:ます|る)|頼(?:みます|む)|'
    r'話し(?:ます|たい)|話す|(?:聞|聴)いてもら(?:う|います)|(?:聞|聴)いてほしい)))'
    r'(?!のでは|ことは(?:ない|ありません)|つもりは(?:ない|ありません))')


# Keep a pair of recipient and channel. A refusal to call one person
# does not rule out calling someone else or messaging the same person.
_CONTACT_PAIR = (rf'(?:(?:私|わたし|自分)(?:は|からは?)、?)?(?P<peer>{_CONTACT})(?:に|へ)は?、?'
                 r'[ \t]*(?P<channel>(?P<phone>電話)|メール|メッセージ|LINE)[ \t]*')
_CONTACT_DECLINED = r'(?:ない(?:です)?|たくない(?:です)?|たくありません|ません)'
_CONTACT_LIMIT = re.compile(
    _CONTACT_PAIR + r'(?:(?:を|は)?使(?:わない(?:です)?|いたくない(?:です)?|いたくありません|いません)|'
    rf'(?:で連絡)?(?:は|を)?し{_CONTACT_DECLINED}|'
    rf'(?:を|は)?(?(phone)かけ{_CONTACT_DECLINED}|送(?:らない(?:です)?|りたくない(?:です)?|りたくありません|りません)))')
_CONTACT_REVISED = re.compile(
    _CORRECTION + _CONTACT_PAIR + r'(?:(?:を|は)?使って|(?:で連絡)?(?:は|を)?して|(?:を|は)?(?(phone)かけて|送って))'
    r'も(?:いい|よい|大丈夫)(?:です)?')
_CONTACT_ACTION = (
    r'(?:[一-龥々ぁ-んァ-ヴー]{1,16}を)?'
    r'(?:連絡を取(?:る|ります|って)|伝える|知らせる|話す|連絡する|確認する|相談する|尋ねる|聞く|送る|'
    r'(?:伝え|知らせ|話し|連絡し|確認し|相談し|尋ね|聞き|送り)(?:ます|(?=、)))')
_CONTACT_SENDER = re.compile(rf'({_CONTACT}|私|わたし|自分)(?:が|は)')


@dataclass(frozen=True)
class _ContactProposal:
    action: re.Pattern

    def search(self, text):
        # A quote is a boundary, not whitespace between a person and a method.
        words = _QUOTED.sub('「」', unicodedata.normalize('NFKC', text))
        for proposal in self.action.finditer(words):
            before = words[:proposal.start()].split('。')[-1]
            senders = _CONTACT_SENDER.findall(before)
            if not senders or senders[-1] in ('私', 'わたし', '自分'):
                return True
        return False


def contact_limits(fields):
    """Read direct, present limits only. Never inherit a previous recipient."""
    blocked = {}
    for field in fields:
        for part in _clauses(unicodedata.normalize('NFKC', field)):
            match = _CONTACT_LIMIT.fullmatch(part) or _CONTACT_REVISED.fullmatch(part)
            if not match or match['peer'] in _UNSPECIFIED:
                continue
            peer = match['peer']
            key = (_SAME.get(peer, peer), match['channel'])
            if match.re is _CONTACT_REVISED:
                blocked.pop(key, None)
            else:
                blocked[key] = peer

    for (_, channel), peer in blocked.items():
        names = '|'.join(sorted(_aliases(peer)))
        recipient = (rf'(?:{_CONTACT}と)?(?:{names})(?:と{_CONTACT})?(?:の(?:二人|2人))?'
                     rf'(?:に|へ)[はも]?、?[ \t]*(?:まず|直接|それぞれ)?')
        deliver = r'かけ(?:る|ます|て|(?=、))' if channel == '電話' else r'送(?:る|ります|って|り(?=、))'
        method = r'LINE(?:[ \t]*の[ \t]*(?:テキスト)?メッセージ)?' if channel == 'LINE' else channel
        direct = rf'{method}[ \t]*(?:を|は)?(?:{deliver}|します|する|して|し(?=、)|使(?:う|います|って{_CONTACT_ACTION}))'
        # An elliptical first assignment needs the following recipient,
        # method and affirmative verb, e.g. 父には電話で、兄には手紙で伝えます。
        paired = (rf'{method}[ \t]*で?、{_CONTACT}(?:に|へ)は?、?[ \t]*'
                  rf'(?:電話|手紙|メール|LINE|メッセージ|口頭|対面|メモ)[ \t]*で(?:直接)?{_CONTACT_ACTION}')
        # Match an actual proposal, not a phone number, an incoming call,
        # or an action inside a refusal such as 「電話するのはやめます」.
        proposal = re.compile(
            r'(?:^|[。、\n]|(?:私|わたし|自分)(?:が|は|から))(?:まず|次に|その後|後で|すぐに?)?'
            rf'(?:{recipient}[ \t]*(?:{direct}|{paired}|{method}[ \t]*で(?:直接)?{_CONTACT_ACTION})|'
            rf'{method}[ \t]*で{recipient}{_CONTACT_ACTION}){_ACTION_END}')
        yield _ContactProposal(proposal), f'{peer}には、{channel}以外のどんな方法で連絡したいですか？'


def _earlier_contacts(history):
    # Only the speaker counts, not a name inside someone else's words.
    contacts = {author for _, author in _attributed_quotes(history)
                if author and not re.fullmatch(_WRITER, author)}
    outside = _QUOTED.sub('', history)
    for exchange in (outside, *(_QUOTED.sub('', q[0][1:-1]) for q in _QUOTED.finditer(history))):
        labels = _SPEAKER_LABEL.findall(exchange)
        if len(labels) >= 2:
            contacts.update(name for name in labels if name not in ('私', 'わたし', '自分'))
    for line in re.split(r'[。！？\n]', outside):
        if re.search(r'相談|話(?:を|だけを?)[聞聴]', line):
            contacts.update(re.findall(rf'({_CONTACT})(?=が|は|も|に|と|から|の(?:相談|話))', line))
    return frozenset(_SAME.get(name, name) for name in contacts if name not in _UNSPECIFIED)


_REPLY = re.compile(
    rf'(?P<label>{_CORRECTION})?(?P<writer>(?:私|わたし|自分)[はが][、 ]*)?'
    rf'(?P<change>(?:(?:前|最初|先ほど|さっき)の)?(?:返事|判断|答え|決定)を{_AGAIN}(?:訂正|変更)し(?:て)?[、 ]*)?'
    rf'{_TURN_TIME}(?P<topic>[一-龥々ァ-ヴーぁ-ん]{{1,32}})'
    r'(?P<answer>[をは](?:引き受ける|引き受けない|断る|辞退する)|に(?:参加|出席|応募)(?:する|しない))'
    r'(?P<settled>ことにし(?:た|ました)|と決め(?:た|ました)|と答え直し(?:た|ました))?')


def _dialogue_lines(text):
    """A blank speaker in a transcript is distinct from narration outside it."""
    lines = [s.strip() for s in re.split(r'[。！？／/；;\n]', text)]
    labels = {i: m for i, s in enumerate(lines) if (m := _SPEAKER_LABEL.match(s))}
    first, last = min(labels, default=-1), max(labels, default=-1)
    for index, line in enumerate(lines):
        if label := labels.get(index):
            yield label[1], line[label.end():]
        elif first < index < last or line.startswith(('：', ':')):
            yield '', line.lstrip('：:')
        else:
            yield None, line


# Holding a reply, making a decision, and carrying it out are distinct.
# Limit this reading to one request, an explicit current aim, and the
# writer's own decision about that request.
_NAMED_WORK_REQUEST = re.compile(
    r'^(?:私[はが]、?)?(?:上司|同僚|先輩|後輩|部長|店長|担当者|取引先|職場)(?:から|に)、?'
    r'(?P<task>[一-龥々ァ-ヴー]{1,20}(?:の[一-龥々ァ-ヴー]{1,20}){0,2})を'
    r'(?:頼まれ|依頼され)(?:た|ました)[。\n]')
_WAITING = re.compile(
    r'(?:^|[、。\n])(?:私は、?)?(?:その場では?)?(?:いったん|一度)?(?:返事|回答|返答)を'
    r'(?:保留し(?:た|ました)|待ってもら(?:った|いました))(?=[。\n])')


# Track the requester with the job. The same role may have two different
# answers, and replacing the role reopens only the affected decision.
_REQUESTER = r'上司|同僚|先輩|後輩|部長|店長|担当者|取引先|職場|[一-龥々]{1,5}さん'
_WRITER = r'(?:私|わたし|僕|ぼく|自分)'
_JOB_NAME = r'(?:[一-龥々ァ-ヴー]{1,20}|資料作り|片付け|会場の片付け|会場の準備)'
_JOB_GROUP = re.compile(
    rf'(?:私は、?)?(?P<person>{_REQUESTER})(?:から|に)も?、?'
    rf'(?:[一-龥々ァ-ヴー]{{1,20}}の)?(?P<roles>{_JOB_NAME}(?:(?:、|と){_JOB_NAME})*)'
    r'を(?:頼まれ|依頼され)(?:た|ました)')
_JOB_PARTY = rf'(?:(?P<person>{_REQUESTER})(?:からの|から頼まれた|の))?'
_JOINT_ACCEPTANCE = re.compile(
    rf'(?P<self>{_WRITER}は、?)?(?:最初は|いったん|一度)?(?:両方(?:とも)?|どちらも|二つとも)を?引き受け(?:た|ました)')
_PARTIAL_WITHDRAWAL = re.compile(
    rf'(?:翌日|その後|後日|次の日)、?(?P<self>{_WRITER}は、?)?(?P<role>{_JOB_NAME})だけを?(?:辞退し(?:た|ました)|断った|断りました)')
_JOB_CHANGE = re.compile(
    rf'(?:(?:翌日|後日|次の日)、?)?{_JOB_PARTY}(?P<old>{_JOB_NAME})(?:の依頼|の担当)?[がは]'
    rf'(?P<new>{_JOB_NAME})に(?:変わ(?:った|りました)|変更にな(?:った|りました))')
_JOB_INTERLUDE = re.compile(
    r'(?:(?:その後|途中で|いったん)、?)?(?:私は、?)?(?:'
    r'(?:会議|打ち合わせ|休憩)が終わ(?:った|りました)|休憩に入(?:った|りました)|'
    r'(?:(?:昼休み|帰り|帰り道)に、?)?(?:郵便局|本屋|書店|薬局|図書館|駅|銀行|コンビニ|スーパー)に寄(?:った|りました)|'
    r'(?:手帳|予定表)を開(?:いた|きました)|(?:予定表を確認|資料を印刷|休憩)し(?:た|ました))')
_JOB_RETHINK = r'(?:もう一度|改めて)?考え直して、?'
_JOB_ANSWER = re.compile(
    rf'(?:(?P<edit>{_CORRECTION})|(?P<later>翌日|後日|次の日|その後|最後に|最終的に)、?)?'
    rf'(?P<before>{_JOB_RETHINK})?(?P<self>{_WRITER}は、?)?(?P<after>{_JOB_RETHINK})?'
    rf'{_JOB_PARTY}(?P<role>{_JOB_NAME})'
    r'(?:[をは](?:(?P<prepare>引き受け(?:た|ました))|(?P<decline>(?:断る|辞退する)(?:と決め|ことにし)(?:た|ました))'
    r'|(?P<closed>断った|断りました|辞退した|辞退しました))'
    r'|(?P<decide>(?:の(?:返事|回答|返答))?[をは]、?(?:いったん|一度)?保留し(?:た|ました)))')
_JOB_GOALS = {
    'prepare': re.compile(r'(?:(?:の準備)?[をは]どう(?:進める|準備する)か|の準備を何から始めるか|'
                          r'の準備の進め方を)考えたい(?:です)?'),
    'decide': re.compile(r'(?:を引き受けるか(?:どうか)?決める前|の返事をする前|に返事をする前)に、?'
                         r'何を(?:確かめる|確認する|確かめたい|確認したい|確かめておく)か考えたい(?:です)?'),
    'decline': re.compile(r'(?:をどう(?:やって)?断るか|の断り方を)考えたい(?:です)?'),
}


@dataclass(frozen=True)
class JobFocus:
    stage: str
    role: str
    others: tuple[str, ...]
    person: str
    shared_role: bool
    uncredited_speech: bool

    def question(self):
        if self.shared_role and self.stage == 'prepare':
            return f'{self.person}から頼まれた{self.role}は、何から準備したいですか？'
        if self.stage == 'prepare':
            return f'引き受けた{self.role}について、まずどんな準備をしたいですか？'
        if self.stage == 'decline':
            return f'{self.role}を断るとき、{self.person}にどんなことを伝えたいですか？'
        target = f'{self.person}から頼まれた{self.role}' if self.shared_role else self.role
        return f'{target}を引き受けるかどうか決める前に、何を確かめたいですか？'

    def matches(self, action, material):
        if self.role not in action or any(other in material for other in self.others):
            return False
        if self.shared_role and not re.search(re.escape(self.person) + r'(?:に|へ|から|の)', action):
            return False
        if re.search(r'両方|両業務|どちらも|二つとも|三つとも|全部の依頼|すべての依頼', material):
            return False
        # A requester in the other decision does not become the addressee.
        if any(peer != self.person for peer in re.findall(rf'({_REQUESTER})(?=[にへ]|から|の依頼)', material)):
            return False
        return not (self.stage == 'prepare' and _ACCEPTING.search(action))


def _which_job(jobs, person, role):
    # The requester can replace the name only when they made just one request.
    matches = [job for job in jobs if (not person or person == job[0])
               and (role == job[1] or (person and role == '依頼'))]
    return matches[0] if len(matches) == 1 else None


def _job_goal(text):
    for stage, suffix in _JOB_GOALS.items():
        if ending := suffix.search(text):
            target = re.fullmatch(rf'{_JOB_PARTY}(?P<role>{_JOB_NAME})', text[:ending.start()])
            if target and ending.end() == len(text):
                return stage, target['person'], target['role']
    return None


def _job_dialogue(lines):
    """Apply a correction of a speaker to its quote, not to an adjacent answer."""
    turns = []
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        # A transcript label applies to this reply only.
        if (label := _SPEAKER_LABEL.match(line)) and _JOB_ANSWER.fullmatch(line[label.end():]):
            line = f'{label[1]}「{line[label.end():]}」'
        quote = _QUOTED.search(line)
        if not quote:
            turns.append((line, None))
            continue
        # Only a direct, complete reply is eligible. A possibility or a
        # description of somebody else's answer remains outside this reading.
        before, after = line[:quote.start()], line[quote.end():]
        if not _JOB_ANSWER.fullmatch(quote[0][1:-1]):
            return None
        if not before and re.fullmatch(r'(?:(?:という|との)声が(?:あった|した|ありました|しました)|と聞こえ(?:た|ました))?', after):
            # An isolated quotation is not the writer's answer, even when
            # the quotation itself begins with "I". A later first-person
            # decision must settle the same request independently.
            if i < len(lines) and _REASSIGNED.fullmatch('。' + lines[i]):
                return []
            turns.append((quote[0][1:-1], ''))
            continue
        described = _DESCRIBED_SPEAKER.fullmatch(after)
        correction = described and re.fullmatch(_CORRECTION, before)
        named_after = not before and (described or re.fullmatch(
            rf'と[、 ]*(?:{_CONTACT}|{_WRITER})[がはも](?:言った|言いました|答えた|答えました|話した|話しました)', after))
        named_before = _ATTRIBUTION.fullmatch(before) and after in (
            '', 'と言った', 'と答えた', 'と話した', 'と言いました', 'と答えました', 'と話しました')
        if not (correction or named_before or named_after):
            return None
        while i < len(lines) and _REASSIGNED.fullmatch('。' + lines[i]):
            line += '。' + lines[i]
            i += 1
        (speech, speaker), = _attributed_quotes(line)
        if not speaker:
            return []
        if correction:
            old = _speaker_key(described['old'])
            if not old and (speech, '') in turns:
                return []
            targets = [n for n, (words, who) in enumerate(turns)
                       if who and words == speech and (not old or old == who)]
            if len(targets) != 1:
                return []
            turns[targets[0]] = (speech, _speaker_key(speaker))
        else:
            turns.append((speech, _speaker_key(speaker)))
    resolved = []
    needs_speaker = False
    for line, speaker in turns:
        if speaker == '':
            resolved.append((line, None))
            needs_speaker = True
            continue
        if speaker not in (None, '私'):
            needs_speaker = True
            continue
        if _JOB_INTERLUDE.fullmatch(line):
            resolved.append((line, False))
            continue
        if needs_speaker and not speaker and (answer := _JOB_ANSWER.fullmatch(line)) and not answer['self']:
            return []
        needs_speaker = False
        resolved.append((line, speaker == '私'))
    return resolved


def _job_focus_or_question(intent):
    parts = [s.strip() for s in re.split(r'[。\n]', intent) if s.strip()]
    if len(parts) < 3 or not (goal := _job_goal(parts[-1])):
        return None
    stage, person, role = goal
    # A joint agreement followed by one explicit withdrawal still leaves
    # the other commitment intact. Only the retained role can be prepared.
    if (len(parts) == 4 and (group := _JOB_GROUP.fullmatch(parts[0]))
            and (agreed := _JOINT_ACCEPTANCE.fullmatch(parts[1]))
            and (withdrawn := _PARTIAL_WITHDRAWAL.fullmatch(parts[2]))):
        roles = re.split(r'[、と]', group['roles'])
        writers = {v.rstrip('、') for v in ('私は' if parts[0].startswith('私は') else '',
                                              agreed['self'], withdrawn['self']) if v}
        other = withdrawn['role']
        if (len(writers) != 1 or not (agreed['self'] or parts[0].startswith('私は'))
                or len(roles) != 2 or set(roles) != {other, role} or role in other or other in role
                or stage != 'prepare' or person and person != group['person']):
            return None
        return JobFocus(stage, role, (other,), group['person'], False, False)
    dialogue = _QUOTED.search(intent) or _SPEAKER_LABEL.search(intent)
    if dialogue:
        lines = _job_dialogue(parts[:-1])
        if lines is None:
            return None
        if not lines:
            return f'{role}について、ご自身はどう返事をしましたか？'
    else:
        lines = [(line, False) for line in parts[:-1]]
    jobs, retired = {}, set()
    uncredited = set()
    outstanding = None
    interrupted = False
    immediate = None
    for line, writer in lines:
        previous, immediate = immediate, None
        if writer is None:
            reply = _JOB_ANSWER.fullmatch(line)
            key = _which_job(jobs, reply['person'], reply['role'])
            if not key:
                return f'{role}について、ご自身はどう返事をしましたか？'
            uncredited.add(key)
            continue
        if jobs and _JOB_INTERLUDE.fullmatch(line):
            # The event remains in the original record, but is neither
            # a decision nor an explanation of the next answer.
            interrupted = True
            continue
        if interrupted and _REASSIGNED.fullmatch('。' + line):
            return f'{role}について、ご自身はどう返事をしましたか？'
        if group := _JOB_GROUP.fullmatch(line):
            for name in re.split(r'[、と]', group['roles']):
                key = group['person'], name
                if key in jobs or name in retired:
                    return None
                jobs[key] = None
            # A bare verb may refer only to the single request immediately
            # before it, in a first-person account outside dialogue.
            if not dialogue and re.fullmatch(_JOB_NAME, group['roles']) and list(jobs.values()).count(None) == 1:
                immediate = (group['person'], group['roles'], line.startswith('私は'))
            continue
        if previous and (short := re.fullmatch(
                r'(私は、?)?(引き受けた|引き受けました|断った|断りました|保留した|保留しました|断ると決めた)', line)):
            who, name, own = previous
            if not (own or short[1]):
                return f'{who}から頼まれた{name}について、ご自身はどう返事をしましたか？'
            # Use the same decision, correction and goal checks as a named
            # reply, keeping the original session evidence untouched.
            line = f'私は{who}からの{name}を{short[2]}'
        if change := _JOB_CHANGE.fullmatch(line):
            old = _which_job(jobs, change['person'], change['old'])
            if not old or change['new'] in retired or (old[0], change['new']) in jobs:
                return None
            # An answer about the previous task never decides the replacement.
            retired.add(old[1])
            del jobs[old]
            jobs[old[0], change['new']] = None
            continue
        if pending := re.fullmatch(rf'まだ({_JOB_NAME})の返事はしてい(?:ない|ません)', line):
            if line != lines[-1][0] or outstanding:
                return None
            outstanding = pending[1]
            continue
        # Only split a continuing first-person answer at its predicate.
        clauses = re.sub(r'(引き受け|保留し)、', r'\1た。', line).replace('断り、', '断った。')
        for clause in clauses.split('。'):
            reply = _JOB_ANSWER.fullmatch(clause)
            if not reply:
                return None
            if interrupted and not (writer or reply['self']):
                return f'{role}について、ご自身はどう返事をしましたか？'
            interrupted = False
            key = _which_job(jobs, reply['person'], reply['role'])
            if key is None:
                if sum(name == reply['role'] for _, name in jobs) > 1:
                    return f'{reply["role"]}を頼んだのは誰で、その人にはどう返事をしましたか？'
                return None
            if writer or reply['self']:
                uncredited.discard(key)
            reconsidered = reply['before'] or reply['after'] or reply['later'] in ('最後に', '最終的に')
            following = (reply['later'] and jobs[key] == 'decide') or (
                reconsidered and (writer or reply['self']) and jobs[key] in ('prepare', 'decide', 'decline'))
            if bool(reply['edit'] or following) != bool(jobs[key]):
                if dialogue and key[1] == role:
                    return f'{role}について、ご自身の今の考えを教えてもらえますか？'
                return None
            jobs[key] = reply.lastgroup
    selected = _which_job(jobs, person, role)
    if selected in uncredited:
        return f'{role}について、ご自身の今の考えを教えてもらえますか？'
    if len(jobs) < 2 and not retired:
        return None
    names = {name for _, name in jobs} | retired
    if not selected:
        if sum(name == role for _, name in jobs) > 1:
            return f'今回は、誰から頼まれた{role}について考えたいですか？'
        if role in retired:
            return '依頼の内容が変わったあと、どの仕事について考えたいですか？'
        return None
    person, role = selected
    if jobs[selected] != stage:
        if dialogue or retired or sum(name == role for _, name in jobs) > 1:
            return f'{person}から頼まれた{role}は、引き受けるかどうか、もう決めましたか？'
        return None
    if not all(jobs.values()) or outstanding not in (None, role) or (stage == 'prepare' and outstanding):
        return None
    others = tuple(sorted(names - {role}))
    if any(role in other or other in role for other in others):
        return None
    return JobFocus(stage, role, others, person, sum(name == role for _, name in jobs) > 1,
                    any(writer is None for _, writer in lines))


def paired_job(intent):
    focus = _job_focus_or_question(intent)
    return focus if isinstance(focus, JobFocus) else None


def unclear_job(intent):
    focus = _job_focus_or_question(intent)
    return focus if isinstance(focus, str) else None


def work_reply_stage(intent):
    if focus := paired_job(intent):
        return focus.stage
    match = _NAMED_WORK_REQUEST.match(intent)
    if not match:
        return None
    rest = intent[match.end():].strip()
    if re.search(r'訂正|取り消|撤回|やめ[たま]|頼まれ|依頼され|[「」『』]|発言者|の話です', rest):
        return None
    # A comma after another person's name does not return the turn to the writer.
    if re.search(r'(?:上司|同僚|先輩|後輩|部長|店長|担当者|[^。 、]{1,8}さん)[がは]、', rest):
        return None
    task = match['task']
    obj = rf"(?:{re.escape(task)}|{re.escape(task.split('の')[-1])}|その依頼|依頼|この仕事)"
    own = rf'(?:^|[、。\n])(?:私は、?)?(?:{obj}[をは])?'
    accepted = re.search(own + r'引き受け(?:た|ました|ることにし(?:た|ました))(?=[。\n])', rest)
    decline = re.search(own + r'(?:断る|辞退する)(?:と決め|ことにし)(?:た|ました)(?=[。\n])', rest)
    held = _WAITING.search(rest)
    goal = re.split(r'[。\n]', rest.rstrip('。'))[-1]
    # A completed reply may follow a check without a comma (確認してから
    # 引き受けた). Bind the entire sequence to the same named request.
    if not accepted and not decline and re.fullmatch(
            rf'(?:引き受けた)?{re.escape(task)}(?:の準備の仕方を|(?:の準備)?(?:をどう進めるかを?|の進め方を))'
            r'考えたい(?:です)?', goal):
        from .deferred_replies import _read
        from .paired_requests import time_reply
        account = intent.rstrip('。').removesuffix(goal)
        timed = time_reply(account)
        if timed and timed.slot and timed.task == task:
            return 'prepare'
        reply = _read(account) if '保留' in rest else None
        if reply and reply.checked and reply.accepted and reply.task == task:
            return 'prepare'
    if accepted and not decline and (not held or held.start() < accepted.start()):
        if re.search(r'どう(?:進め|準備|取り組)|進め方|準備の仕方|どんな準備|どうやって準備', goal):
            return 'prepare'
    elif decline and not accepted and (not held or held.start() < decline.start()):
        if (re.search(r'どう(?:断|辞退|伝え)|断り方|どんな(?:ふうに|言葉で)断', goal)
                and not re.search(r'(?:もう|すでに)(?:返事|連絡)|断った|断りました', rest)):
            return 'decline'
    elif held and not accepted and not decline:
        pending = rest[held.end():]
        if (re.search(r'まだ(?:引き受けるか(?:どうか)?は?|返事[をは]|答え[をは])?決めてい(?:ない|ません)', pending)
                and re.search(r'確かめ|確認|決め手|判断|選ぶ|基準', goal)):
            return 'decide'
    return None


_REPLY_BY = re.compile(
    r'(今日|明日|翌日)(中に|までに)(?:自分|私|こちら)から(?:返事|回答|返信|連絡)を?(?:する|します|したい(?:です)?)。?')
_ACCEPTING = re.compile(
    r'(?:引き受け(?:る|ます)|承諾(?:する|します)|担当(?:する|します))'
    r'(?=[。、」]|$|自分|ことにし|と(?:決め|返事|伝え|答え))')
_REFUSING = re.compile(
    r'(?:断る|断ります|辞退します|辞退する|引き受けない|引き受けません|引き受けられない|引き受けられません)'
    r'(?=[。、」]|$|自分|ことにし|と(?:決め|返事|伝え|答え))')
_REOPEN = re.compile(
    r'(?:引き受ける|断る)か(?:どうか)?を?(?:考え|検討|決め|判断|迷)|'
    r'(?:返事|回答|判断)を(?:いったん|もう一度|再び)?保留(?:する|します)')


def reply_deadline(limits):
    for field in limits:
        for part in _clauses(field):
            if by := _REPLY_BY.fullmatch(part):
                return by[1] + by[2]
    return None


_INVITATION_BY = re.compile(
    rf'(?P<edit>{_CORRECTION})?(?:(?:私|わたし|自分)は、?)?'
    r'(?P<by>(?:今日|明日|翌日)(?:中に|までに))(?:(?:自分|私|こちら)から)?'
    r'(?:返事|回答|返信|連絡)を?(?:する|します|したい(?:です)?)')


def _invitation_limits(limits, pattern, *, read=lambda match: match['by']):
    """Only a direct revision replaces the preceding deadline. Keep the source text for display."""
    deadlines = []
    previous = None
    for field in limits:
        for clause in _clauses(_QUOTED.sub('…', field)):
            if previous and _UNDO_CORRECTION.fullmatch(clause):
                deadlines[-1] = previous
                previous = None
                continue
            previous = None
            if by := pattern.fullmatch(clause):
                if by['edit'] and len(deadlines) == 1:
                    previous, deadlines[-1] = deadlines[-1], read(by)
                else:
                    deadlines.append(read(by))
    return deadlines


_REPLY_TIME = r'(?:今日|明日|翌日)(?:中に|までに)'
_REPLY_ACTION = r'(?:する|します|したい(?:です)?)'
# The whole field must concern the writer's reply. An outing date, the
# other person's deadline and a quoted correction are not interchangeable.
_REVISED_DAY = r'(?:(?:今日|明日|翌日)(?:中に|までに)?(?:じゃ|では)なく(?:て)?、?\s*)'
_FRONTED_REPLY = re.compile(
    rf'(?P<who>(?:(?:私は|自分は|わたしは)、?)?)(?P<topic>返事|返信|回答|連絡)は、?'
    rf'(?P<revised>{_REVISED_DAY})?(?P<by>{_REPLY_TIME})(?P<verb>{_REPLY_ACTION})'
    rf'(?:。\s*(?:訂正、|やっぱり、?)\s*(?P<new>{_REPLY_TIME})(?P<again>{_REPLY_ACTION}))?。?')
_REVISED_REPLY = re.compile(
    rf'(?P<who>(?:(?:私は|自分は|わたしは)、?)?){_REVISED_DAY}(?P<by>{_REPLY_TIME})'
    rf'(?P<topic>返事|返信|回答|連絡)を?(?P<verb>{_REPLY_ACTION})。?')


def reply_condition(field, actions=None):
    """Read the last explicit reply date while keeping the saved words intact."""
    front = _FRONTED_REPLY.fullmatch(field.strip())
    match = front or _REVISED_REPLY.fullmatch(field.strip())
    if not match or (front and front['revised'] and front['new']):
        return field
    by = (front and front['new']) or match['by']
    verb = (front and front['again']) or match['verb']
    if actions is not None:
        if (front and not (front['new'] or front['revised'])) or not actions or not all(
                by in action for action in actions):
            return field
        topic = match['topic']
        return (match['who'] + (f'{topic}は{by}' if front else f'{by}{topic}を')
                + verb + ('。' if field.rstrip().endswith('。') else ''))
    return match['who'] + by + match['topic'] + 'を' + verb + '。'


def invitation_deadlines(limits):
    return _invitation_limits(limits, _INVITATION_BY)


# Keep "leave by" separate from "be home by". Never infer travel time.
_CLOCK = r'(?:(?:午後|夜)(?:0?[1-9]|1[01])|1[3-9]|2[0-3])時(?:半|[0-5]?[0-9]分)?'
_HOME_PREFIX = rf'(?P<edit>{_CORRECTION})?(?:(?:私|わたし|自分)は、?)?(?:必ず|遅くとも、?|遅くても、?)?(?P<by>{_CLOCK})までには?'
_HOME_BY = re.compile(_HOME_PREFIX +
    r'(?:帰宅(?:する|します|したい(?:です)?)|家に(?:帰る|帰ります|帰りたい(?:です)?|着く|着きます))')
# A correction can change the time, the speaker's commitment, or both.
_WANT_HOME = r'(?P<wish>(?:帰宅し|(?:家|自宅)に(?:帰り|着き|着いてい|戻り))たい(?:です)?)'
_HOME_PLAN = re.compile(_HOME_PREFIX + rf'(?:{_WANT_HOME}|帰宅(?:する|します)|家に(?:帰る|帰ります|着く|着きます))')
_HOME_ARRIVAL = r'(?:帰宅(?:する|します)|(?:家|自宅)に(?:帰る|帰ります|着く|着きます|戻る|戻ります))'
_RETURN_PLAN = re.compile(_HOME_PREFIX + rf'(?:{_WANT_HOME}|{_HOME_ARRIVAL})')
# A desired state by a time is a wish, not a report of arriving.
_BY_THEN = re.compile(_HOME_PREFIX +
    r'(?:(?P<wish>(?:帰宅し(?:てい|ておき)?|(?:家|自宅)に(?:帰り|着き|戻り|(?:帰っ|着い|戻っ)て(?:い|おき)))'
    rf'たい(?:です)?)|{_HOME_ARRIVAL})')
# A comma after a subject (友人は、) must not turn their plan into my own.
_HOME_AT = re.compile(
    rf'(?:^|。|(?<![はがも])、)(?:(?:私|わたし|自分)[はがも]、?)?(?P<at>{_CLOCK})(?:に|ごろに?|頃に?)'
    rf'{_HOME_ARRIVAL}(?=。|、|$|ことにし)')


_EVENING_CLOCK = re.compile(r'(?<![0-9])(?<![0-9]:)(1[3-9]|2[0-3]):([0-5][0-9])(?=まで|に|ごろ|頃)')


def _home_text(text, *, digital=True):
    """Read evening HH:MM in the same clauses as 時, preserving the original evidence."""
    text = unicodedata.normalize('NFKC', text)
    if not digital:
        return text
    return _EVENING_CLOCK.sub(lambda m: m[1] + '時' + (m[2] + '分' if m[2] != '00' else ''), text)


def invitation_home_limits(limits, *, digital=True):
    return _invitation_limits([_home_text(field, digital=digital) for field in limits], _HOME_BY)


_EVENING_HOURS = {word: str(hour) for hour, word in enumerate(
    ('一', '二', '三', '四', '五', '六', '七', '八', '九', '十', '十一'), 1)}


def _spoken_clock(text, *, kanji=True):
    if kanji:
        text = re.sub(r'夕方の?([四五六456])(?=時)', lambda m: '午後' + m[1], text)
        text = re.sub(r'(午後|夜)の?(十一|十|[一二三四五六七八九])(?=時)',
                      lambda m: m[1] + _EVENING_HOURS[m[2]], text)
    # Normalize a single linking particle only inside an evening time.
    # The graph keeps the original requirement verbatim.
    return re.sub(r'(午後|夜)の(?=(?:0?[1-9]|1[01])時)', r'\1', text)


def invitation_home_plans(limits, *, earlier=False, by_then=True, spoken=True, kanji=True):
    """Keep the degree of commitment with the time, including after an undo."""
    pattern = _HOME_PLAN if earlier else (_BY_THEN if by_then else _RETURN_PLAN)
    normalized = [_home_text(field) for field in limits]
    if spoken and by_then and not earlier:
        normalized = [_spoken_clock(field, kanji=kanji) for field in normalized]
    return _invitation_limits(normalized, pattern,
                              read=lambda match: (match['by'], bool(match['wish'])))


def current_home_condition(field, actions):
    """Display only a complete correction that every choice already uses."""
    parts = list(_clauses(field))
    if len(parts) < 2:
        return field
    revisions = [_BY_THEN.fullmatch(_spoken_clock(_home_text(part))) for part in parts]
    if any(not match or bool(match['edit']) != (i > 0) for i, match in enumerate(revisions)):
        return field
    final = revisions[-1]
    if not all(final['by'] + 'までに' in text for text in actions):
        return field
    # Reuse the last clause, including its original wish or commitment.
    # The graph and the evidence keep every version, in source order.
    return parts[-1][final.end('edit'):] + ('。' if field.endswith('。') else '')


def _minutes(clock):
    hour, minute = clock.split('時')
    hour = int(hour.removeprefix('午後').removeprefix('夜'))
    if hour < 12:
        hour += 12
    return hour * 60 + (30 if minute == '半' else int(minute.rstrip('分') or '0'))


def _late_invitation_reply(late, text):
    # Bind the day to the reply, in either order. "明日の朝のお花見" names
    # the outing, while "明日の朝に返信" schedules the reply itself.
    time = rf'{late}(?:の?(?:午前中?|午後|朝|昼|夕方|夜))?'
    when = rf'{time}(?:まで(?:に)?|中に|になってから|になったら|に(?:でも)?|以降に?)?、?'
    parties = r'(?:(?:自分|私|こちら)から)?(?:(?:相手|友人|友達|友だち|同僚|仲間|家族)に)?'
    reply = r'(?:返事|回答|返信|連絡)'
    return re.search(
        rf'{when}{parties}(?:{reply}|断り|伝え|答え)(?![をは]?(?:延ばしません|延ばさず|しません|せず))|'
        rf'{reply}[はを]、?{when}{parties}(?:する|します|しよう|待ってもら|延ばし|延ばす|延期し|回し|回す)'
        r'(?!ません|ない|ず)', text)


def _different_work_period(intent, text):
    # The limit concerns the task itself. An afternoon rehearsal need not
    # mean taking responsibility for the afternoon session.
    from .paired_requests import time_reply

    account = intent.rstrip('。').rpartition('。')[0]
    reply = time_reply(account)
    if not reply or not reply.slot or reply.period == '終日':
        return
    role = re.escape(reply.task)
    for slot in ('午前', '午後', '夕方', '夜', '終日', '一日'):
        if reply.period.startswith(slot):
            continue
        span = slot + (r'中?' if slot in ('午前', '一日') else '')
        # Planning with the colleague on the other shift is different
        # from taking that shift. Keep explicit negative statements too.
        stated = rf'(?:{span}(?:の|からも?|も|は|に)?(?:私が|自分が)?{role}[をも]|{role}を{span}(?:からも?|も|まで)?)'
        commitment = (r'(?:(?:引き受け|務め)(?:る|ます|て|、)|担当(?:する|し(?:ます|て|、)))'
                      r'(?!(?:同僚|先輩|後輩|人|方|担当者|スタッフ|メンバー|予定はな|必要はな|つもりはな|必要はありま|つもりはありま))')
        if re.search(rf'(?:{stated}|{span}も){commitment}|{stated}します(?=[。！、]|$)', text):
            return f'{reply.slot}引き受けた{reply.task}について、何から準備したいですか？'


def reply_conflict(stage, limits, text, *, intent=''):
    """Check a proposal, not the person's account of why they previously waited."""
    if stage == 'prepare' and intent and (issue := _different_work_period(intent, text)):
        return issue
    if stage == 'prepare' and (_REFUSING.search(text) or _REOPEN.search(text) or re.search(
            r'引き受け(?:る|ます)と(?:返事|答え|伝え)', text)):
        return 'すでに引き受けた仕事を進めるうえで、まず何を確かめたいですか？'
    if stage == 'decline' and (_ACCEPTING.search(text) or _REOPEN.search(text) or re.search(
            r'(?:同僚|相手|上司|先輩|後輩)(?:が(?:納得|受け入れ|喜ぶ)|から感謝の言葉|の(?:直感的な)?反応)|'
            r'次の協力を約束|会話の終焉', text)):
        return '今回の依頼を断るとき、相手にどんなことを伝えておきたいですか？'
    if stage == 'decide' and (_ACCEPTING.search(text) or _REFUSING.search(text)):
        return '引き受けるかどうかを決める前に、何を確かめたいですか？'
    late = r'(?:後日|明後日|あさって|翌々日|来週|数日後|週明け)'
    if stage == 'invitation':
        arrivals = invitation_home_plans(limits)
        home = [clock for clock, _ in arrivals]
        if len({_minutes(value) for value in home}) > 1:
            return '今回のお出かけでは、何時までに家に着きたいですか？'
        if home and any(_minutes(m['at']) > _minutes(home[0])
                        for m in _HOME_AT.finditer(_spoken_clock(_home_text(text)))):
            if all(wish for _, wish in arrivals):
                return f'{home[0]}までに家に着きたいという希望を、今回の予定にどう取り入れたいですか？'
            return f'{home[0]}までに家に着くには、何時にその場を出られるとよさそうですか？'
        for deadline in invitation_deadlines([reply_condition(field) for field in limits]):
            days = rf'(?:{late}|明日|翌日)' if deadline.startswith('今日') else late
            if _late_invitation_reply(days, text):
                return f'{deadline}自分から返事をするために、何を確かめておきたいですか？'
    for field in limits:
        for limit in _clauses(field):
            if (peer := re.fullmatch(r'(?:準備[をは](後輩|同僚)に|(後輩|同僚)に準備[をは])任せ(?:ない|ません)', limit)):
                who = peer[1] or peer[2]
                if re.search(
                        rf'{who}に(?:準備を|作業を)?(?:任せ|頼み|依頼し|手伝ってもらい)ます|'
                        rf'{who}と(?:一緒に)?(?:準備|作業|役割|仕事)を分担(?:し|する)', text):
                    return f'{who}に準備を任せずに進めるなら、何から始めたいですか？'
            if re.fullmatch(r'(先約|予定)の(?:内容|詳細|中身)[はを]?(?:伝えない|話さない|伝えません|話しません)', limit):
                if re.search(r'(先約|予定)の(?:内容|詳細|中身)を(?:詳しく)?(?:伝え|話し|説明し)ます', text):
                    return '予定の中身には触れず、どこまで相手に伝えたいですか？'
            if stage != 'invitation' and (by := _REPLY_BY.fullmatch(limit)):
                days = rf'(?:{late}|明日|翌日)' if by[1] == '今日' else late
                if re.search(days + r'[^。！？]{0,20}(?:返事|回答|連絡|返信|断り|伝え|答え)', text):
                    return f'{by[1]}{by[2]}自分から返事をするために、何を確かめておきたいですか？'


_UNDO_CORRECTION = re.compile(
    r'(?:(?:私|わたし)は、?)?(?:(?:今|直前|さっき|先ほど)の|この|その)?(?:再)?訂正[をは]'
    r'(?:取(?:り)?消(?:す|し(?:た|ます|ました)?)|撤回(?:する|した|します|しました)?)')


def _reply_decisions(text, *, constraint=False):
    """Only a correction by the writer can replace an answer on the same topic."""
    decisions = {}
    active = set()
    undo = None
    corrected = False
    for speaker, sentence in _dialogue_lines(_QUOTED.sub('…', text)):
        if not sentence and speaker is None:
            continue
        if speaker is None and undo and _UNDO_CORRECTION.fullmatch(sentence):
            # Undo precisely the preceding revision, not the whole history
            # or another role that happened to be changed in this session.
            key, previous = undo
            if previous is None:
                decisions.pop(key, None)
            else:
                decisions[key] = previous
            undo = None
            continue
        undo = None
        reply = _REPLY.fullmatch(sentence) if speaker is None else None
        # A dropped subject is local to an uninterrupted series of decisions
        # by the writer. A quoted intervening turn must remain a boundary.
        bare = constraint and reply and not re.search(r'[がはもを]', reply['topic'])
        if not reply or not (reply['writer'] or reply['label'] or bare):
            active.clear()
            continue
        answer = reply['answer']
        if answer.startswith('は'):
            answer = 'を' + answer[1:]
        # Accepting and declining a role are alternatives. Applying and
        # attending are independent decisions even at the same event.
        subject = answer.removesuffix('しない').removesuffix('する') if answer.startswith('に') else '役割'
        key = (reply['topic'], subject)
        if not reply['writer'] and key not in active and (not bare or reply['label']):
            active.clear()
            continue
        active.add(key)
        changed = bool(reply['label'] or reply['change'])
        corrected |= changed
        if changed:
            undo = key, decisions.get(key)
        if changed or bare or reply['settled'] or key in decisions:
            decisions[key] = answer
    return decisions if corrected else {}


def revised_decisions(intent, limits):
    decisions = _reply_decisions(intent)
    for limit in limits:
        if '訂正' in limit:
            decisions.update(_reply_decisions(limit, constraint=True))
    return decisions


def corrected_replies(intent, limits=()):
    for (topic, _), answer in revised_decisions(intent, limits).items():
        if answer.startswith('に'):
            opposite = (answer.removesuffix('する') + r'(?:しない|しません)' if answer.endswith('する')
                        else answer.removesuffix('しない') + r'(?:する|します)')
        else:
            opposite = (r'[をは](?:断る|断ります|辞退する|辞退します|引き受けない|引き受けません)'
                        if answer == 'を引き受ける' else r'[をは](?:引き受ける|引き受けます|承諾する|承諾します)')
        rule = re.compile(rf'(?:^|[。、 ]|私[がは]|今回は){re.escape(topic)}{opposite}'
                          r'(?=。|、|$|自分|ことにします|と(?:伝え|答え|返事を?し)ます)')
        question = f'{topic}{answer}と決めたうえで、どんな関わり方を試してみたいですか？'
        yield rule, question
        # A declined task cannot be restored by describing participation
        # instead of acceptance. Keep preparatory work and other tasks separate.
        if answer in ('を断る', 'を辞退する', 'を引き受けない'):
            yield re.compile(
                rf'(?:^|[。、 ]|私[がは]|今回は){re.escape(topic)}(?:に参加|を担当)'
                r'(?:する|します|して|しつつ|しながら)(?=。|、|$|自分|ことにします|と伝えます)'), question


_MISSING_SPEAKER = re.compile(
    r'(?:[三四五六七八九十3-9３-９]|複数)(?:人|名)(?:で|の)|誰の声|誰が言ったか|話者不明|'
    r'(?:^|[「『。／/\n])\s*[:：]|[」』]\s*[「『]')
_ATTRIBUTION = re.compile(rf'({_CONTACT}|{_WRITER})(?:[はがも]|[:：])?{_AGAIN}[、 ]*$')
_AFTER_SPEECH = re.compile(rf'と[、 ]*({_CONTACT}|{_WRITER})[がはも](?:言|伝え|答え|話し|繰り返し)')
_WHO = (rf'(?:(?P<old>{_CONTACT}|{_WRITER})(?:では|じゃ)なく(?:て)?[、 ]*)?'
        rf'(?P<author>{_CONTACT}|{_WRITER})(?:だった|でした|です|だ)?(?=[。、！？\n]|$)')
_DESCRIBED_SPEAKER = re.compile(
    rf'(?:と|って|[。、]\s*そう)(?:言った|答えた|伝えた|話した|書いた|言い換えた|繰り返した|元の(?:言い方|表現)に戻った)の[はもが][、 ]*{_WHO}')
_REASSIGNED = re.compile(
    rf'[。！？\n]\s*{_CORRECTION}(?:今の|直前の|先ほどの|さっきの)?(?:発言者|話者|発言をしたの)[はが][、 ]*{_WHO}')


def _speaker_key(name):
    return '私' if re.fullmatch(_WRITER, name or '') else _SAME.get(name, name)


def _attributed_quotes(text):
    """Resolve a speaker correction by occurrence, without changing the transcript."""
    turns = []
    for quote in _QUOTED.finditer(text):
        speech = quote[0][1:-1]
        prefix, suffix = text[:quote.start()], text[quote.end():]
        described = _DESCRIBED_SPEAKER.match(suffix)
        named = _AFTER_SPEECH.match(suffix) or _ATTRIBUTION.search(prefix)
        author = described['author'] if described else named[1] if named else None
        # A following "直前の発言者は…" can refer to a correction itself.
        # Resolve that chain against the newly named person, then update
        # only the original turn. An inconsistent speaker stays unknown.
        if author:
            end = described.end() if described else re.match(r'[^。！？\n「『]*', suffix).end()
            while correction := _REASSIGNED.match(suffix, end):
                if correction['old'] and _speaker_key(correction['old']) != _speaker_key(author):
                    author = ''
                    break
                author = correction['author']
                end = correction.end()
        # A correction that repeats the words is not another offer. If two
        # people said the same thing, require a unique original speaker.
        if described and re.search(rf'(?:^|[。！？\n])\s*{_CORRECTION}$', prefix):
            old = _speaker_key(described['old'])
            targets = [i for i, (line, person) in enumerate(turns)
                       if line == speech and (not old or _speaker_key(person) == old)]
            if len(targets) == 1:
                turns[targets[0]] = (speech, author)
            elif len(targets) > 1:
                # A correction with no unique target cannot confirm a task
                # for the writer, even if one of the original speakers was "私".
                for index in targets:
                    turns[index] = (speech, '')
            elif not any(line == speech for line, _ in turns):
                turns.append((speech, author))
            continue
        turns.append((speech, author))
    return turns


_TASK_FORMS = {form: pair for pair in (
    ('作る', '作ります'), ('運ぶ', '運びます'), ('書く', '書きます'), ('送る', '送ります'),
    ('描く', '描きます'),
    ('撮る', '撮ります'), ('選ぶ', '選びます'), ('買う', '買います'), ('貼る', '貼ります'),
    ('持つ', '持ちます'), ('渡す', '渡します'), ('届ける', '届けます'), ('引き受ける', '引き受けます'),
) for form in pair}
_TASK_OBJECT = r'[一-龥々ァ-ヴー]+(?:[のへにで][一-龥々ァ-ヴー]+)*'
_TASK = re.compile(
    rf'(?:{_WRITER}[はがもで][、 ]*)?({_TASK_OBJECT}[をにへ])'
    rf'({"|".join(_TASK_FORMS)}|[一-龥々ァ-ヴー]{{1,12}}(?:する|します))(?:ことにした|と決めた)?')


def quoted_tasks(intent):
    """Check an affirmative assignment, not a report, a refusal or a different object."""
    if not (_QUOTED.search(intent) or _SPEAKER_LABEL.search(intent)):
        return
    outside = _QUOTED.sub('', intent)
    shared = _MISSING_SPEAKER.search(intent) or len(_earlier_contacts(intent)) > 1
    offered, owned = set(), set()

    def remember(line, owner):
        line = re.sub(rf'^({_TASK_OBJECT})[はを]{_WRITER}が', r'\1を', line.strip())
        if task := _TASK.fullmatch(line):
            item, verb = task.groups()
            stem = verb.removesuffix('する').removesuffix('します')
            forms = _TASK_FORMS.get(verb, (stem + 'する', stem + 'します'))
            (owned if owner else offered).add((item, forms))

    for speech, author in _attributed_quotes(intent):
        labelled = _SPEAKER_LABEL.search(speech)
        if author is None and not (shared or labelled):
            continue
        for speaker, line in _dialogue_lines(speech):
            if author and not labelled and speaker is None:
                speaker = author
            remember(line, re.fullmatch(_WRITER, speaker or ''))
    for speaker, line in _dialogue_lines(outside):
        if speaker is not None:
            remember(line, re.fullmatch(_WRITER, speaker))
        elif (reply := _REPLY.fullmatch(line)) and reply['writer']:
            remember(reply['topic'] + reply['answer'], True)
        elif re.match(rf'{_WRITER}[がはも]', line):
            remember(line, True)
    # Repetition is not corroboration that the writer took over a task.
    for item, forms in sorted(offered - owned):
        rule = re.compile(rf'(?:^|[。、 ]|{_WRITER}[はがもで]){re.escape(item)}(?:{"|".join(forms)})'
                          rf'(?:{_ACTION_END}|(?=」と(?:伝え|答え|約束し)ます))')
        yield rule, f'「{item}{forms[0]}」ことを、ご自身の選択肢にも入れたいですか？'


def unclear_conversation(intent):
    # A limit on one person (e.g. no advice) does not establish who should speak next.
    missing = _MISSING_SPEAKER.search(intent)
    if intent.rstrip('。').endswith(('」', '』', '”', '"')) and re.search(r'相談|話(?:を|だけを?)[聞聴]', intent):
        if missing or _QUOTED.fullmatch(intent.rstrip('。')):
            return bool(missing or len(_earlier_contacts(intent)) > 1)
    if not re.search(rf'(?:相談したい|{_LISTEN_TO}きたい|[聞聴]いて(?:ほしい|欲しい))(?:です)?。?$', intent):
        return False
    *history, last = re.split(_TURN_BREAK, intent.rstrip('。'))
    past = '。'.join(history)
    if not missing and len(_earlier_contacts(past)) < 2 and not any(who == '' for _, who in _attributed_quotes(past)):
        return False
    direct = re.search(rf'(?:私|わたし|自分)[がは][、 ]*{_TURN_TIME}({_CONTACT})(?:に|の|へ)', last)
    return not direct or direct[1] in _UNSPECIFIED


@dataclass(frozen=True)
class ConversationTurn:
    peer: str
    listening: bool
    no_advice: bool = False
    other_contacts: frozenset[str] = frozenset()

    def reversed_by(self, text):
        if self.other_contacts and any(_SAME.get(m['peer'], m['peer']) in self.other_contacts
                                       for m in _EXCHANGE.finditer(text)):
            return True
        person = _participant(self.peer)
        end = r'(?=。|、|$|自分)'
        if self.listening:
            return re.search(
                rf'(?:(?:私|自分)の話を(?:聞|聴)いてもら(?:う|います)|'
                rf'{person}に(?:話を(?:聞|聴)いてもら(?:う|います)|相談(?:する|します)|'
                rf'(?:助言|アドバイス|意見)を(?:求める|求めます|お願いする|お願いします))|'
                rf'{person}[がは](?:(?:私|自分)の話を(?:聞|聴)きます|(?:意見|助言|アドバイス)を求めています)){end}', text)
        if self.no_advice and re.search(
                rf'{person}(?:に(?:助言|アドバイス|意見)を(?:求めます|求める|お願いします|お願いする)|'
                rf'の意見を(?:聞く|聞きます)|から(?:助言|アドバイス)をもら(?:う|います)|'
                rf'[がは](?:(?:私|自分)の)?意見を(?:聞きたい|知りたい)と(?:言った|話した)(?:時|とき)|'
                rf'に(?:解決策を教えてもら(?:う|います)|どうしたらいいかを?(?:尋ねます|尋ねる|聞きます|聞く))){end}', text):
            return True
        return re.search(rf'{person}の(?:(?:話|悩み|相談)を(?:遮らずに?|じっくり|ゆっくり|ただ|最後まで|静かに)*'
                         rf'(?:聞|聴)(?:く|きます)|相談に乗(?:る|ります)){end}', text)

    @property
    def question(self):
        if self.listening:
            return f'{self.peer}の話を聞くとき、どんなことを大切にしたいですか？'
        return f'{self.peer}に話を聞いてほしいとき、どう伝えたいですか？'


def conversation_turn(intent, limits=()):
    # Only the writer's own present wish, never a quote or an earlier turn.
    # A description of the speaker's difficulty can precede a whole
    # listening wish. Do not scan past quotes, subject changes or advice.
    if not _LISTEN.fullmatch(intent) and (topic := re.fullmatch(
            r'(?:料理|家事|仕事|勉強|育児|介護|学校|職場)(?:の(?:手順|進め方|こと|分担|準備))?'
            r'[にで](?:困っている|悩んでいる)([^。、！？「」]{1,48}。?)', intent)):
        if wish := _LISTEN.fullmatch(topic[1]):
            return ConversationTurn(wish['peer'], True)
    if turn := _TURN.search(intent):
        peer = turn['peer']
        declined = not turn['listening'] and any(
            (match := _DECLINE_ADVICE.fullmatch(part))
            and _SAME.get(peer, peer) == _SAME.get(match['peer'], match['peer'])
            for limit in limits for part in _clauses(limit))
        others = _earlier_contacts(intent[:turn.start()]) - {_SAME.get(peer, peer)}
        return ConversationTurn(peer, bool(turn['listening']), declined, others)


def speaking_step(limits, row):
    # A saved direction has no branch text. Use the explicit condition and
    # the proposed action together, never the card number or an earlier answer.
    peers = {match['peer'] for limit in limits for part in _clauses(limit)
             if (match := _DECLINE_ADVICE.fullmatch(part))}
    if len(peers) != 1:
        return None
    peer, = peers
    text = row['nodes'][-2]['text']
    quoted = re.match(rf'{peer}に「([^。「」！？]{{5,80}})。?」と伝えます。', text)
    just_listen = r'(?:私|自分)の話だけを?[聞聴]いてほしい'
    asked_first = re.match(rf'{peer}に「(?:落ち着いて)?話せる時間があるか」と(?:尋ね|聞き)、?(?:その後)?'
                           rf'「{just_listen}」と伝えます。', text)
    if not (quoted or asked_first):
        return None
    action = quoted[1] if quoted else ''
    request_only = re.fullmatch(just_listen, action)
    # An assertion about resisting influence does not negate the request.
    # Do not carry that assertion into the person's imagined experience.
    check = text.replace('意見に左右されないまま', '') if request_only else text
    if re.search(r'断|ません|先延ばし|ない|頼む|代わりに', check):
        return None
    if request_only:
        return ('希望を先に伝える自分',
                f'{peer}に、今は助言よりも自分の話を聞いてほしいと伝えます。'
                '人に相談するとき、どんなふうに聞いてほしいかを先に伝える自分をどう感じますか？',
                f'{peer}が今、話を聞く時間を取れるかは分かりません。',
                '聞いてほしいことを言葉にすること', '二人が話せる時間')
    if re.fullmatch(r'(?:自分|私)の話(?:を|だけを?)最後まで(?:聞|聴)いてほしい', action):
        return ('希望を先に伝える自分',
                f'{peer}に、今は自分の話を最後まで聞いてほしいと伝えます。'
                '次に誰かに相談するときも、どんなふうに聞いてほしいかを先に伝えたいですか？',
                '最後まで話すのにどれくらい時間がかかるかは分かりません。',
                '聞いてほしいことを言葉にすること', '話し終えるまでに必要な時間')
    # Preparation may be stated separately from the line addressed to the
    # listener. Require both, not just a heading or the order of the cards.
    writing = (re.search(r'(?:私|自分)の気持ちを整理して話したい$', action) and '話せる時間' not in action
               and any(re.match(r'自分の気持ちを(?:短く)?書き出す', part) for part in row['frictions']))
    written_plan = (re.fullmatch(r'(?:私|自分)の気持ちを(?:短く)?書き出して、?何から話(?:す|したい)か(?:を)?考えます', action)
                    and any(re.search(r'(?:紙|ペン|ノート|メモ)を用意', part) for part in row['frictions']))
    written_request = re.fullmatch(r'(?:自分|私)の気持ちを(?:短く)?書き出して、?それを[聞聴]いてほしい', action)
    if writing or written_plan or written_request or ('何から話' in action and (
            (re.search(r'気持ちを(?:短く)?書き出', action) and re.search(r'書き出し|箇条書き', text[quoted.end():]))
            or (re.search(r'理由を(?:短く)?書き出', action)
                and any(re.search(r'自分の気持ちを(?:整理して)?書き出', part) for part in row['frictions'])))):
        return ('気持ちを書き出す自分',
                f'自分の気持ちを短く書き出し、{peer}に何から話すかを考えます。'
                '人に相談する前に、まず書きながら気持ちを整理する自分をどう感じますか？',
                '落ち着いて書く時間が取れるかは分かりません。',
                '話したいことを書き出すこと', '書くために使える時間')
    checking = (re.search(r'話せる時間があるか、?(?:確認し|確かめ)てから(?:私|自分)の話を', action)
                and re.search(r'自分の話を(?:進め|し)', text[quoted.end():])
                and any(re.match(rf'{peer}の都合を(?:確認|確かめ)', part) for part in row['frictions']))
    if asked_first or checking or (re.search(r'話せる時間', action) and re.search(r'都合を(?:先に)?(?:尋ね|確かめ|確認し)', action)):
        return ('都合を確かめる自分',
                f'今、落ち着いて話を聞いてもらえる時間があるか、{peer}に尋ねます。'
                '自分のことを話したいときも、まず相手の都合を確かめる自分でいたいですか？',
                '二人の都合が合う時間はまだ分かりません。',
                '話せる時間を相談すること', '二人の予定が空いている時間')


def listening_peer(limits, intent):
    """Only combine independent boundaries for the very same speaker.

    A saved intention has the original conditions but no free-text wish.
    The speaker must therefore be identifiable from the conditions alone.
    """
    kinds, peers = set(), []
    for limit in limits:
        for part in _clauses(limit):
            match = (_RESPECT_SILENCE.fullmatch(part) or _ADVICE_ON_REQUEST.fullmatch(part)
                     or _LET_FINISH.fullmatch(part))
            if not match:
                return None
            kinds.add(match.re)
            peers.append(next(p for p in match.groups() if p))
    if len(kinds) < 2 or len({_SAME.get(p, p) for p in peers}) != 1:
        return None
    if intent is None or _same_listener(intent, peers[0]):
        return peers[0]
    turn = conversation_turn(intent)
    if turn and turn.listening and _SAME.get(turn.peer, turn.peer) == _SAME.get(peers[0], peers[0]):
        return peers[0]


def listening_step(peer, text, *, conversation=False, opening=False, pause=False, continuation=False):
    """Identify a proposed first step, independent of card number or title."""
    # A full stop inside a proposed invitation is not the end of the
    # action. Distinguish leaving, staying and making room to talk.
    step = re.sub(r'「[^「」]*」', lambda m: m[0].replace('。', ''), text).partition('。')[0]
    if (any(_SAME.get(p, p) != _SAME.get(peer, peer)
            for p in re.findall(rf'({_PERSON}|部下)(?=の|に|と|が|から)', step))
            or re.search(r'必ず|強制|無理やり|話しません|聞きません|断ります|やめます|尋ねません', step)):
        return None
    if conversation:
        if continuation and re.search(
                r'今[、 ]*(?:少し)?(?:お?話し?できる|話せる)[？?]」と(?:尋ね|聞き)[、 ]*(?:その後)?'
                r'「(?:後|あと)でも話せる」と伝え(?:る|ます)$', step):
            return ('今でも後でも聞けると伝える自分',
                    f'{peer}に今、話せるかを尋ね、後でも話を聞けると伝えます。'
                    'すぐに話を聞きたいときも、いつ話すかを相手に選んでもらう自分をどう思いますか？',
                    '後で二人の都合が合うかは分かりません。',
                    '後でも話せるように時間を空けておくこと', '二人が次に話せる時間')
        if continuation and re.search(
                r'(?:話|言葉)が途切れた(?:ときは|ら)[、 ]*(?:相手が)?(?:話したいこと|続き)を'
                r'促すように聞(?:き|く|きます)(?:、助言はし(?:ない|ません))?$', step):
            return ('話が途切れたら続きを聞いてもいいか尋ねる自分',
                    f'{peer}の話が途切れたら、まだ話したいことがあるかを尋ねます。'
                    '話の続きを急かさず、相手が話し続けたいかを言葉で確かめる自分でいたいですか？',
                    f'{peer}がそのとき、話を続けたいかどうかは分かりません。',
                    '声をかけるタイミングを考えること', '相手が話したいことがまだあるかどうか')
        # A quiet place, a pause in speech and putting a device away are
        # different choices. None establishes how the speaker will respond.
        invitation = opening and re.search(r'話しましょう|話しませんか|話してみませんか', step)
        if (phone := re.search(r'(スマホ|スマートフォン|携帯電話)を(?:置き|置いて|しまい|しまって)', step)) and (
                invitation or re.search(r'耳を傾け|話を(?:聞|聴)', step)):
            return (f'{phone[1]}を置いて話を聞く自分',
                    f'{peer}が話している間、{phone[1]}を置いて耳を傾けます。'
                    'ほかに気になることがあっても、目の前の人の話に集中する自分をどう思いますか？',
                    f'{phone[1]}を見ずに過ごせる時間がどれくらいあるかは分かりません。',
                    f'{phone[1]}からいったん手を離すこと', '話に集中できる時間')
        if opening and re.search(r'(?:話しかけられる|声をかけられる|話し始める)まで(?:静かに|黙って)?待(?:つ|ちます)$', step):
            return ('相手が話し始めるのを待つ自分',
                    f'{peer}が話し始めるまで、こちらから質問をせずに待ちます。'
                    '早く話を聞きたいときも、話し始めるタイミングを相手に任せる自分でいたいですか？',
                    '次の予定までにどれくらい時間があるかは分かりません。',
                    '急かさずに待てる時間を取ること', '次の予定が始まる時刻')
        if (re.search(r'(?:言葉|話)が途切れ|沈黙', step) and re.search(r'少し待|間を(?:置|お)|沈黙を保', step)
                and re.search(r'続き.{0,12}(?:尋ね|聞き|確かめ)ます$', step)):
            return ('少し待ってから続きを尋ねる自分',
                    f'{peer}の言葉が途切れたら、少し待ってから、まだ話したいことがあるかを尋ねます。'
                    '沈黙をすぐに埋めず、相手が話を続けたいか確かめる自分をどう感じますか？',
                    '話の続きをゆっくり聞く時間があるかは分かりません。',
                    '声をかけるタイミングを考えること', '次の予定までの時間')
        if re.search(r'(?:場|部屋|周り|周囲)を静かに(?:保ち|し)ます$', step):
            return ('静かに話せる場を整える自分',
                    f'{peer}が話したいときに、周りの音を抑えて、落ち着いて話せるようにします。'
                    '人の話を聞くとき、話しやすい環境にも気を配る自分でいたいですか？',
                    'その場所で周りの音を抑えられるかは分かりません。',
                    '話す場所を整えること', '周りの音の大きさ')
    if (re.search(r'今[^。]{0,12}(?:話せ|時間|都合)', step)
            and re.search(r'声をかけ|聞き|尋ね|確認し|確かめ', step)
            and re.search(r'(?:座る|話せる|話す)?(?:席|場所|スペース)を(?:確保|用意|探|空け)', step)):
        return ('今話せるか聞いてから場所を用意する自分',
                f'{peer}に、今、少し時間があるか尋ねます。話したいことがあれば、二人で話せる場所を探します。'
                '話を聞きたいとき、まず相手の都合を確かめてから準備する自分をどう思いますか？',
                '今、落ち着いて話せる場所が空いているかは分かりません。',
                '二人で話せる場所を探すこと', 'その場で使える場所')
    invitation = re.search(r'話したい|話したくな|いつでも|話せる|話していい|相談したくな', step)
    if invitation and re.search(r'伝え|声をかけ|知らせ|言い', step):
        if re.search(r'(?:その場|席|そば)を(?:いったん|一度)?離れ|一人で過ごせるように', step):
            return ('いつでも聞くと伝えていったん離れる自分',
                    f'{peer}に、話したくなったら声をかけてほしいと伝え、その場を離れます。'
                    'すぐに話を聞きたいときも、いつ話すかを相手に任せる自分でいたいですか？',
                    '後で二人の都合が合うかは分かりません。',
                    '後でも話を聞けると伝えること', 'この後、二人とも手が空く時間')
        if re.search(r'(?:静かに|黙って|そばで|隣で|その場で)(?:待つ|待ち|見守)', step):
            return ('声をかけた後もそばで待つ自分',
                    f'{peer}に、話したいことがあれば聞くと伝え、そばで静かに待ちます。'
                    '話し始めたら、途中で口を挟まずに聞きます。'
                    '返事を急かさず、一緒に過ごす時間を大切にする自分をどう感じますか？',
                    '今、そばで待つ時間を取れるかは分かりません。',
                    '次の予定までの時間を確かめること', '一緒にいられる時間')
    if re.search(r'話(?:せる|したい|し始める|を始める)(?:時間|頃合い|機会|タイミング|時)[をがに]?[、 ]*'
                 r'(?:探し|待ち|見計らい|見つけ|選び|うかがい|伺い)', step):
        return ('二人で話せる時間を先に探す自分',
                f'{peer}とゆっくり話せる時間を探します。実際に話すかどうかは本人に任せます。'
                '気になることがあるとき、まず相手のために時間を空けておく自分をどう思いますか？',
                '今、二人で落ち着いて話せる時間があるかは分かりません。',
                'お互いの予定に余裕があるときを探すこと', '二人とも手が空く時間帯')
    # An invitation to talk later and leaving a pause during the conversation
    # can both begin with "いつでも聞きます". Use the action after the invitation.
    if continuation:
        # The model sometimes proposes a colloquial question inside the
        # choice. Keep the action, without reproducing a made-up dialogue.
        step = re.sub(r'時間ある(?=[？?]」と(?:尋ね|聞き|確認し))', '時間がある', step)
        if re.search(r'(?:後日|別の日)[、 ]*(?:ゆっくり)?話を[聞聴](?:かせて(?:ください|ほしい)|け(?:る|ます))」と(?:伝え|話し)', step):
            return ('別の日にも話を聞けると伝える自分',
                    f'{peer}に、別の日にも話を聞けると伝えます。'
                    'その日に話し切らなくても、また話せる機会を残しておく自分でいたいですか？',
                    '次に二人の都合が合うのがいつかは分かりません。',
                    '後日、話を聞ける時間を考えておくこと', '二人の予定が合う日')
        step = re.sub(r'(?:話|言葉)(?:を途切れさせ|が(?:途中で)?途切れ)た(?=瞬間|とき|時|ら)', '話が途切れた', step)
    staying_quiet = pause and re.search(
        r'(?:話題?|言葉)が途切れたら[、 ]*(?:その)?(?:空気|沈黙|間)を(?:そのまま)?保(?:ち続ける|つ|ちます)$', step)
    if staying_quiet or (re.search(r'沈黙|話が途切れ|言葉に詰ま|言葉が出|間が空', step) and re.search(
            r'待ち|待つ|見守|急かさず|せかさず|黙って|うなず|頷|受け入れ|急がず|間を取|静かに', step)):
        return ('話が途切れても続きを待つ自分',
                f'{peer}の話が途中で途切れたら、こちらから質問を重ねずに待ちます。'
                '自分の考えを伝えたくなったときも、まず相手の言葉に耳を傾ける自分をどう感じますか？',
                '途中で切り上げずに話を聞けるかは分かりません。',
                '話を聞く時間を空けておくこと', '次の予定までの時間')
    if pause:
        step = re.sub(r'お?話し?できますか(?=[？?]」と(?:尋ね|聞き|確認し))', '話せるか', step)
    return _listen_at_their_pace(peer, step)


def _listen_at_their_pace(peer, action):
    """Use only a suggested way of listening, without inferring a disclosure."""
    if (any(_SAME.get(p, p) != _SAME.get(peer, peer)
            for p in re.findall(rf'({_PERSON}|部下)(?=の|に|と|が|から)', action))
            or re.search(r'強引に|無理やり|必ず|強制|聞きません|聞かずに|話しません|断り|やめます', action)):
        return None
    if (re.search(r'話(?:せる|してもいい|したい)|都合|時間がある|声をかけ', action)
            and re.search(r'(?:どうか|いいか|今|都合)[^。]{0,15}(?:尋ね|聞き|確かめ|確認し)', action)):
        return ('今話せるかを先に確かめる自分',
                f'{peer}に今、話を聞いてもいいかを尋ねます。話すかどうかも、どこまで話すかも、本人に任せます。'
                '気になることがあるとき、相手の都合を先に確かめる自分をどう思いますか？',
                f'{peer}が今、話す時間を取れるかは分かりません。',
                '声をかけるタイミングを考えること', '今、二人で話せる時間')
    if (re.search(r'もう一度|あとで|後で|後日|いつでも|また|メッセージ|連絡', action)
            and re.search(r'(?:話|聞|聴|相談)[^。]{0,22}(?:伝え|伝わ|書き|送り|声をかけ)', action)):
        return ('後からでも話せるようにしておく自分',
                f'{peer}に、話したくなったら聞かせてほしいと伝えます。詳しい事情はこちらから尋ねません。'
                'すぐに話せないときも、また話せる機会を残しておく自分でいたいですか？',
                '次に二人の都合が合うのがいつかは分かりません。',
                '話を聞きたい気持ちを言葉にすること', '次に話す時間を取れる日')
    if (re.search(r'話|言葉|耳を傾け', action)
            and re.search(r'相づち|相槌|うなず|頷|耳を傾け|遮らず|最後まで|黙って|静かに', action)):
        return ('相手が話してくれることに耳を傾ける自分',
                f'{peer}が話し始めたら、途中で口を挟まずに聞きます。話が途切れても、続きを無理に尋ねません。'
                'もっと知りたいことがあっても、相手の言葉を待つ自分をどう感じますか？',
                '途中で中断せずに話を聞く時間が取れるかは分かりません。',
                '話し終わるまで聞けるように時間を取ること', 'ほかの予定までの時間')
    return None


_GIVE = re.compile(
    rf'(?P<peer>{_PERSON})(?:の(?:誕生日|記念日|卒業|就職|結婚|引っ越し))?に[、 ]*'
    r'(?:(?:お祝い|感謝|お礼)(?:の気持ち)?を(?:伝え|し)|(?:プレゼント|贈り物)を贈り)たい(?:です)?。?')


def _thanks(action, budget):
    """Keep a complete, concrete step (including its price) before asking
    about the choice. A ceiling is not a reason to buy something.
    """
    if (not re.fullmatch(r'[^。！？]{1,80}ます。', action)
            or not re.search(rf'(?:{_PERSON})(?:に|と|へ)', action)
            or not re.search(r'感謝|お礼|ありがとう', action)
            or re.search(r'必ず|絶対|確実|無理に|驚かせ|喜んでくれ|喜ばれ|断られても|嫌がっても', action)):
        return None
    if re.search(r'(?:手紙|便り)(?:に|を)[^。]{0,18}(?:書き|書い|つづり|綴り|記し)', action):
        return ('手紙に感謝の気持ちをつづる自分',
                action + '何に感謝しているかを振り返り、言葉を選んで手紙にする自分をどう思いますか？',
                '落ち着いて手紙を書く時間を取れるかは分かりません。',
                'お礼の言葉を考えて手紙を書くこと', '手紙を書くために使える時間')
    if (re.search(r'(?:言葉|メッセージ|ひと言|一言|カード)を(?:書き)?添え', action)
            and re.search(r'(?:贈り|送り|渡し|届け)ます。$', action)):
        return ('贈り物にお礼の言葉を添える自分',
                action + f'ほかにかかる費用も含めて、合計で{budget}にします。'
                '贈り物を渡すときに、ありがとうの気持ちを言葉でも伝える自分をどう感じますか？',
                '贈り物の代金のほかに費用がかかるかは分かりません。',
                '贈り物に添える言葉を考えること', '贈り物を渡すまでにかかる合計金額')
    if (re.search(r'会(?:った|える|って|う)|顔を合わせ', action)
            and re.search(r'(?:直接|自分の言葉で|口頭で)[^。]{0,18}(?:言い|伝え|話し)ます。$', action)):
        return ('顔を合わせてお礼を言う自分',
                action + '感謝の気持ちを、これからも相手の顔を見て伝える自分でいたいですか？',
                '次に会うとき、二人で話す時間が取れるかは分かりません。',
                '会ったときに自分から話を切り出すこと', '二人で話せる時間')
    return None


def _giving(peer, action, ceiling, *, gratitude=False):
    """Keep the proposed way of giving, with one ceiling on the entire idea.
    The recipient's preferences and eventual response are not observations.
    """
    if (re.search(r'やめ|せず|断念|しません|選びません|書きません|作りません|諦め|「|」', action)
            or peer and any(_SAME.get(p, p) != _SAME.get(peer, peer)
                            for p in re.findall(rf'({_PERSON})(?=の|に|へ|と)', action))):
        return None
    budget = f'{ceiling:,}円以内'
    if (re.search(r'(?:手作り|手書き)の?カード', action)
            and re.search(r'(?:言葉|文章|メッセージ)を(?:記し|書き|書い|添え)', action)
            and re.search(r'(?:贈り物|プレゼント)を(?:選び|買い|用意し)ます', action)):
        return ('手書きの言葉を添える自分',
                f'手作りのカードに、{peer}に伝えたいことを短く書きます。'
                f'カードの材料と小さな贈り物を合わせて{budget}に収めます。'
                '贈り物にいつも自分の言葉を書き添えるとしたら、そんな自分をどう思いますか？',
                'カードの材料をそろえたあと、贈り物にいくら使えるかは分かりません。',
                '伝えたいことを短い言葉にすること', 'カードの材料と贈り物の合計金額')
    if (re.search(r'(?:趣味|好み|好きなもの)に合', action)
            and re.search(r'(?:調べ|探し|選び|見比べ)', action)):
        return ('相手の好みを手がかりにする自分',
                f'{peer}が好きだと話していたことがあれば、それを手がかりに贈り物を探します。'
                f'費用が合計で{budget}に収まるものから選びます。'
                '贈る相手の好きなものを思い浮かべて選ぶ自分を、どう感じますか？',
                '相手の好みに合いそうなものが予算内で見つかるかは分かりません。',
                '相手の好きなものを思い浮かべて候補を探すこと', '候補ごとの合計金額')
    keepsake = re.search(r'(?:手作りの)?(小物|アルバム|写真立て|しおり|カード)を(?:作り|作っ|作る)', action)
    if keepsake and re.search(r'(?:二人|一緒)に?で?[^。]{0,16}思い出', action):
        return ('一緒に過ごした時間を形にする自分',
                f'{peer}と過ごした中で心に残っている場面を一つ選び、それをもとに{keepsake[1]}を作ります。'
                f'材料などにかける費用は合計で{budget}にします。'
                'これからも、二人の思い出を形にして贈る自分でいたいですか？',
                f'予算内で{keepsake[1]}の材料をそろえられるかは分かりません。',
                f'思い出をどんな{keepsake[1]}にするか考えること', '必要な材料の種類と値段')
    return _thanks(action, budget) if gratitude else None


_OUTING = r'(?:(?:休日|週末|土曜日|日曜日)の)?(?:散歩|散策|食事|映画|お茶|買い物|ハイキング|読書会|美術館|展覧会|演奏会)'
_ASK_ALONG = re.compile(rf'(?:({_OUTING})に({_PERSON})を|({_PERSON})を({_OUTING})に)誘いたい(?:です)?。?')


def outing_invitee(limits, intent):
    """Stay within the named invitation, with a ceiling on the whole outing."""
    if len(limits) != 2:
        return None
    invite = next((m for s in limits if (m := _INVITEE.fullmatch(s.rstrip('。')))), None)
    if not invite or not any(_current_ceiling(s) for s in limits):
        return None
    peer = invite['peer']
    if intent is not None:
        wish = _ASK_ALONG.fullmatch(intent)
        if not wish or not re.fullmatch(_participant(peer), wish[2] or wish[3]):
            return None
    return peer


_REVISED_AMOUNT = re.compile(_YEN + r'(?:以内|まで)(?:に(?:したい|抑えたい|します|する))?(?:です)?')
_TRAVEL_TERM = re.compile(r'交通費(?:は|も|を)(?:予算に|合計に)?(含める|含めます|含めたい|含めない|含めません)(?:です)?')


@dataclass(frozen=True)
class _PairBudget:
    peer: str
    total: int
    travel: bool | None


def pair_outing(limits, intent, *, legacy=False):
    """Change only the named part of a two-person budget. The input order
    matters when the person put a correction in another field. Ambiguous
    totals or unrecognised conditions do not authorise a combined view.
    """
    if legacy:
        peer = outing_invitee(limits, intent)
        amount = next((m for m in map(_current_ceiling, limits) if m and m.re is _PAIR_CEILING), None)
        return _PairBudget(peer, _yen(amount), True if '交通費' in amount[0] else None) if peer and amount else None
    peer = total = travel = None
    pair = False
    for field in limits:
        for part in re.split(r'[。\n]', unicodedata.normalize('NFKC', field)):
            part = part.strip()
            if not part:
                continue
            if invited := _INVITEE.fullmatch(part):
                if peer is not None:
                    return None
                peer = invited['peer']
                continue
            # NFKC folds a full-width colon. Only a leading marker can
            # revise a term, and the entire remaining clause must match.
            marker = re.match(r'(?:訂正|修正)[、:]\s*', part)
            correction = marker is not None
            if marker:
                part = part[marker.end():]
            if fare := _TRAVEL_TERM.fullmatch(part):
                include = fare[1] not in ('含めない', '含めません')
                if travel is not None and include != travel and not correction:
                    return None
                travel = include
                continue
            amount = _PAIR_CEILING.fullmatch(part) or _CEILING.fullmatch(part)
            if correction and total is not None:
                amount = amount or _REVISED_AMOUNT.fullmatch(part)
            if not amount or correction != (total is not None):
                return None
            pair |= amount.re is _PAIR_CEILING
            total = _yen(amount)
            if '交通費' in part:
                if travel is False and not correction:
                    return None
                travel = True
    if not pair or not peer:
        return None
    if intent is not None:
        wish = _ASK_ALONG.fullmatch(intent)
        if not wish or not re.fullmatch(_participant(peer), wish[2] or wish[3]):
            return None
    return _PairBudget(peer, total, travel)


def compact_pair_views(rows, peer, intent, budget, *, revised=False):
    """The proposal can put the same outing in all three choice fields.
    Read the action only when the exact topic, heading and separate unknown
    agree. Never reinterpret a different action or the person's own choice.
    """
    if len(rows) != 3 or not peer:
        return None
    subjects = {row['nodes'][-2]['text'] for row in rows}
    if len(subjects) != 1:
        return None
    subject, = subjects
    match = re.fullmatch(rf'(?:{re.escape(peer)}を)?({_OUTING})(?:に誘う)?', subject)
    wish = _ASK_ALONG.fullmatch(intent or '')
    if not match or (intent is not None and (not wish or match[1] != (wish[1] or wish[4]))):
        return None
    outing = match[1]
    event = re.escape(outing.split('の')[-1])
    named_event = rf'(?:{re.escape(outing)}|{event})'
    prompts = {
        '先に費用を調べる自分': r'[^。！？円]{1,60}予算(?:の範囲)?内か',
        '一緒に行きたい気持ちを伝える自分': (
            rf'{re.escape(peer)}が(?:一緒に)?(?:{named_event}(?:へ|に|への))?'
            r'(?:参加を快諾する|行く|参加する)か(?:どうか)?'),
        '日程の候補を出して相談する自分': (
            rf'{re.escape(peer)}(?:がどの日程(?:に都合がつく|で{named_event}に行くことができる)か|'
            r'の(?:土曜日の|日曜日の)?空き時間)'),
    }
    if {row['label'] for row in rows} != prompts.keys():
        return None
    views = []
    for row in rows:
        detail = row['nodes'][-1]['text']
        if not re.fullmatch(prompts[row['label']], detail):
            if not revised or not _pair_detail(row, peer, named_event, detail, budget):
                return None
        if any(m[0] not in outing for m in re.finditer(_OUTING, detail)):
            return None
        views.append(_pair_view(peer, outing, row['label'], budget))
    return views if all(views) else None


def _pair_detail(row, peer, event, detail, budget):
    # An unanswered question about the other person identifies what is
    # still open. It supplies neither their answer nor a stated preference.
    who = re.escape(peer)
    if row['label'] == '先に費用を調べる自分':
        # This is a question about the revised ceiling, never a ticket
        # price. Require both the exact total and the same transport scope.
        amount = rf'(?:{budget.total:,}|{budget.total})'
        return (budget.travel is True and re.fullmatch(
            rf'二人分の{event}(?:代|の料金)と交通費が合計で{amount}円以内か',
            unicodedata.normalize('NFKC', detail)))
    if row['label'] == '一緒に行きたい気持ちを伝える自分':
        if re.fullmatch(rf'{who}が(?:一緒に)?{event}を(?:見|観)たいかどうか', detail):
            return True
        return re.fullmatch(rf'{who}が(?:一緒に)?(?:{event}に)?(?:来たい|行きたい|参加したい)かどうか', detail)
    if row['label'] == '日程の候補を出して相談する自分':
        if re.fullmatch(rf'{who}がどの日程(?:に合う|で{event}を(?:見|観)られる)か', detail):
            return True
        # Availability alone need not mean choosing from several dates.
        return (re.fullmatch(rf'{who}(?:の都合が合うか(?:どうか)?|がどの日時に都合がつくか)', detail)
                and any(re.search(r'(?:複数の)?日程(?:の?候補)?を(?:提示|調整|整理)', effort)
                        for effort in row['frictions']))
    return False


def _inviting_with_budget(peer, outing, text, budget):
    if re.search(r'円|予約|買い|購入|申込|申し込|断念|取り消', text):
        return None
    if re.search(r'誘う前に、?(?:二人分の|2人分の)?(?:費用|料金)を(?:調べ|確認し|確かめ)ます。$', text):
        return _pair_view(peer, outing, '先に費用を調べる自分', budget)
    if (re.search(r'都合が合えば|空いていれば|よかったら|もしよければ', text)
            and re.search(r'一緒に[^。]{0,20}たい[^。]{0,12}(?:伝え|話し)', text)):
        return _pair_view(peer, outing, '一緒に行きたい気持ちを伝える自分', budget)
    if re.search(r'日程の候補を(?:挙げ|出し|示し|伝え)', text) and re.search(r'都合を(?:聞き|尋ね|確かめ)', text):
        return _pair_view(peer, outing, '日程の候補を出して相談する自分', budget)


def _pair_view(peer, outing, method, budget):
    # Retain the amounts in the conditions. Only the current total belongs
    # in a new action. Never turn an estimate into a quote or a booking.
    costs = ('交通費も含めた二人分の費用' if budget.travel is True else
             '交通費を除いた二人分の費用' if budget.travel is False else '二人分の費用')
    bound = f'{costs}が{budget.total:,}円以内に収まるか'
    if method == '先に費用を調べる自分':
        return ('費用を確かめてから誘う自分',
                f'{peer}を{outing}に誘う前に、{bound}を調べます。'
                '誰かを誘うとき、まず無理のない金額かを確かめる自分をどう思いますか？',
                '出かける前に費用をすべて確かめられるかは分かりません。',
                '必要な費用を一つずつ調べること', '前もって分かる費用の範囲')
    if method == '一緒に行きたい気持ちを伝える自分':
        return ('一緒に行きたい気持ちを伝える自分',
                f'{peer}に、都合が合えば{outing}に一緒に行きたいと伝えます。'
                f'予定を決める前に、{bound}を確かめます。'
                '行くかどうかは相手に任せながら、一緒に行きたい気持ちを伝える自分をどう思いますか？',
                '自分が行ける日に、予算に合う候補があるかは分かりません。',
                '自分の希望を言葉にすること', '行ける日とその日にかかる費用')
    if method == '日程の候補を出して相談する自分':
        return ('日程の候補を出して相談する自分',
                f'{outing}に行ける日時を調べ、{bound}を確かめます。'
                f'予算に合う候補を挙げて、{peer}に都合を聞きます。'
                '予定を決めるとき、相手が選べるように候補を用意する自分でいたいですか？',
                '二人の都合が合う日時があるかは分かりません。',
                '候補ごとに料金を調べること', 'お互いの都合が合う日時')


def invitation_step(peer, text, intent, *, budget=None):
    """A time to suggest, a reply to wait for and a wish to express differ.
    Keep the person's proposed activity and any quoted cost in the action.
    """
    if (not re.fullmatch(r'[^。！？「」]{4,120}ます。', text)
            or not re.search(_participant(peer), text)
            or re.search(r'必ず|断られても|無理に|強引|行きません|決めつけ|誘いません|誘わず|誘わない', text)):
        return None
    # The activity is the person's wish. The model can suggest how to make
    # the invitation, but cannot assign it to the invitee. A saved direction
    # only needs the title and factors, which do not depend on the wish.
    wish = _ASK_ALONG.fullmatch(intent or '')
    outing = (wish[1] or wish[4]) if wish else ''
    if budget and (view := _inviting_with_budget(peer, outing, text, budget)):
        return view
    if not re.search(r'円|買い|購入|予約|申込|申し込|断念|取り消', text):
        leaflet = re.search(r'(チラシ|パンフレット|案内状|案内の紙)', text)
        if leaflet and re.search(r'置きます|手渡します|見せます|渡します', text):
            return ('費用を確かめてから誘う自分',
                    f'{peer}を{outing}に誘う前に、{leaflet[1]}で料金を確かめます。'
                    f'予算に収まるなら、{leaflet[1]}を渡して一緒に行きたいと伝えます。'
                    '相手が行くかどうかを考えられるように、先に費用を調べておく自分をどう感じますか？',
                    f'料金が載った{leaflet[1]}が手に入るかは分かりません。',
                    f'{leaflet[1]}を探して料金を確かめること', '出かけるのにかかる費用')
        if re.search(r'会ったとき|会って|顔を合わせ|直接|と話す機会|対面', text) and re.search(
                r'話題|話に触れ|話をし|話し|話す|伝え|誘い', text):
            return ('顔を合わせて誘う自分',
                    f'{peer}と会って話せるとき、{outing}に一緒に行きたいと伝えます。'
                    'その場で返事をしなくてもいいと添えます。'
                    '自分の希望は直接伝えながら、相手に考える時間を残す自分でいたいですか？',
                    '出かける日までに、二人で話す時間が取れるかは分かりません。',
                    '会ったときに話を切り出すこと', '二人で話せる時間')
        if re.search(r'メッセージ|メール|LINE|チャット|文面', text) and re.search(
                r'送る|送り|伝え|誘い|誘う', text):
            return ('文章で誘って返事を待つ自分',
                    f'{peer}に、{outing}に一緒に行きたいとメッセージを送ります。'
                    'いつ返事をするかは相手に任せます。'
                    '言葉を選んで気持ちを伝えたあと、返事を急かさずに待つ自分をどう思いますか？',
                    '予定を決めるまでにどれだけ返事を待てるかは分かりません。',
                    '誘う言葉を考えて文章にすること', '予定を決めるまでの日数')
    if re.search(r'声をかけ|誘い|誘っ', text) and re.search(r'(?:返事|返信|答え)を待', text):
        return ('誘った後は返事を待つ自分',
                text + '早く予定を決めたいときも、相手に考える時間を残す自分をどう感じますか？',
                '予定を決めるまでにどれだけ時間を取れるかは分かりません。',
                '返事を待てる期間を確かめること', '予定を決めるまでの日数')
    if (when := re.search(r'(上映時間|開演時間|時間帯|日程|日時)の候補を(?:挙げ|出し|示し|伝え)', text)):
        return (f'{when[1]}の候補を出して相談する自分',
                text + '自分の予定だけで決めず、お互いの都合を確かめながら誘う自分でいたいですか？',
                '予算の範囲で選べる時間がいくつあるかは分かりません。',
                '候補ごとに料金を調べること', f'{when[1]}ごとの料金')
    if (re.search(r'都合が合えば|空いていれば|よかったら|もしよければ', text)
            and re.search(r'一緒に[^。]{0,20}たい[^。]{0,12}(?:伝え|話し)', text)):
        return ('一緒に行きたい気持ちを伝える自分',
                text + '行くかどうかは相手に任せながら、一緒に行きたい気持ちを伝える自分をどう思いますか？',
                '自分が行ける日に、予算に合う候補があるかは分かりません。',
                '自分の希望を言葉にすること', '行ける日とその日にかかる費用')


def _offer_an_outing(intent, peer, action):
    """Invitation, agreement and choosing details are separate decisions.
    The activity stays the person's. Do not rehearse the invitee's reply.
    """
    wish = _ASK_ALONG.fullmatch(intent or '')
    if intent is not None and (not wish or _SAME.get(wish[2] or wish[3], wish[2] or wish[3]) != _SAME.get(peer, peer)):
        return None
    if (any(_SAME.get(p, p) != _SAME.get(peer, peer)
            for p in re.findall(rf'({_PERSON})(?=の|に|と|が)', action))
            or re.search(r'断らせない|無理やり|強制|必ず|断られても|待ちません|誘いません|取り消し', action)):
        return None
    outing = (wish[1] or wish[4]) if wish else ''
    if (re.search(r'声をかけ|誘い|誘っ', action)
            and re.search(r'(?:返事|反応|答え|返信)を待(?:ち|つ|っ)', action)):
        return ('返事の時期を相手に任せる自分',
                f'{peer}を{outing}に誘い、今すぐ返事をしなくてもいいと伝えます。'
                '一緒に行きたいときも、相手が考える時間を残して待つ自分をどう感じますか？',
                'いつ返事をもらえるかは分かりません。', '予定を決める前に返事を待つこと', '出かけるまでに待てる時間')
    if (re.search(r'どちら|いくつか|複数', action)
            and re.search(r'選択肢を(?:提示|提案)|候補を(?:出|挙げ|示)|選んだ方', action)):
        return ('一緒に行きたいかを先に確かめる自分',
                f'{outing}に誘うとき、まず{peer}に一緒に行きたいかを聞きます。'
                '行きたいという返事があったら、いくつかの行き先を挙げて相談します。'
                '詳しい予定を決める前に、まず相手の希望を確かめる自分でいたいですか？',
                '二人が使える時間の中で、どこまで行けるかは分かりません。', 'いくつかの行き先を考えておくこと', '行き先ごとの所要時間')
    if re.search(r'(?:空いていれば|都合が合えば|よかったら|もしよければ)', action) and re.search(
            r'(?:たいな|たいです|出かけたい|行きたい|歩きたい|見たい|食べたい|希望)[^。]{0,20}(?:伝え|話し)', action):
        return ('一緒に行きたい気持ちを伝える自分',
                f'{peer}に、{outing}に行きたいことを話し、都合が合えば一緒にどうかと誘います。'
                '相手の返事を決めつけずに、一緒に行きたい気持ちを伝える自分をどう思いますか？',
                'その日に相手の予定が空いているかは分かりません。',
                '自分がどう過ごしたいかを言葉にすること', '相手のその日の予定')
    return None


def changes_someones_choice(intent, limits, text):
    """Check the final wording only. A hypothesis is not the other person's
    answer. A private source is not an invitation to a different person.
    """
    return any(_changes_choice(intent, clause, text) for limit in limits for clause in _clauses(limit))


def _changes_choice(intent, condition, text):
    if work := shared_work(condition, intent):
        return work.drops_goal(text)
    if peer := _scheduling_peer(condition, intent) or meeting_notice_peer(condition, intent):
        person = _participant(peer)
        if re.search(rf'{person}(?:が|は)[^。]{{0,16}}(?:承諾し|納得し|同意し|喜び|安心し|合わせてくれ)ます[。！]', text):
            return True
        roles = r'の(?:予定|都合|希望日|返事|返答)|に(?:予定|都合|いつ|希望日|連絡し|伝え|知らせ)|と(?:会う日|相談し|予定を)'
        return any(not re.fullmatch(person, other) for other in re.findall(rf'({_SPEAKER})(?={roles})', text))
    elif _CEILING.fullmatch(unicodedata.normalize('NFKC', condition)) and (gift := _GIVE.fullmatch(intent)):
        peer = gift['peer']
        if re.search(r'(?:確実に|必ず|絶対に)(?:相手が|本人が)?(?:喜ばれる|喜んでくれる|気に入る|喜ぶ)', text):
            return True
        roles = (r'の(?:趣味|好み|誕生日)|(?:に|へ)[、 ]*(?:贈り|プレゼントを渡し|渡し|手紙|お礼|感謝|会っ|直接|'
                 r'(?:手書きの|手作りの)?カード)|'
                 r'と[、 ]*(?:会っ|顔を合わせ)')
    elif (privacy := _RESPECT_SILENCE.fullmatch(condition)) and _LISTEN.fullmatch(intent):
        peer = privacy['peer']
        if not _same_listener(intent, peer):
            return True
        if re.search(rf'(?:{peer}|本人|相手)(?:は|が)[^。]{{0,20}}'
                     r'(?:話してくれ|打ち明け|安心し|心を開き|喜び)ます[。！]', text):
            return True
        roles = r'の(?:話|悩み|相談)|に(?:何を|どこまで|今)?(?:話せるかを?|話してもいいかを?)?(?:尋ね|声をかけ|聞き|話を聞き|確認し)'
    elif (choice := _INVITEE.fullmatch(condition)) and (wish := _ASK_ALONG.fullmatch(intent)):
        peer = choice['peer']
        if _SAME.get(wish[2] or wish[3], wish[2] or wish[3]) != _SAME.get(peer, peer):
            return True
        if re.search(rf'(?:{peer}|相手|本人)(?:が|は)「[^」]+」と(?:返|答|言)|'
                     rf'(?:自分|私|こちら)から(?:は)?誘(?:わず|いません|わない)|'
                     rf'(?:{peer}|相手|本人)(?:が|は)[^。]{{0,24}}誘ってくれるのを待(?:ちます|つ)|'
                     rf'(?:{peer}|相手|本人)(?:が|は)(?:きっと|必ず)?(?:喜び|喜んでくれ|承諾し|同意し|安心し)ます[。！]|'
                     rf'(?:{peer}|相手|本人)(?:が|は)[^。]{{1,32}}(?:性格|性質)', text):
            return True
        roles = r'の(?:返事|希望|答え)|を(?:誘い|誘う|誘っ)|に声をかけ'
    else:
        return False
    return any(_SAME.get(other, other) != _SAME.get(peer, peer) for other in re.findall(
        rf'({_PERSON})(?={roles})', text))


def proposal_in_context(limit, intent, action, effort, *, label='', factor=''):
    """Only used for the three matched AI extensions, never for authored choices."""
    if any(pattern.search(action) for pattern, _ in express_limits([limit])):
        return None
    condition = limit.rstrip('。')
    if study := study_help(condition, intent):
        return study.view(action)
    if work := shared_work(condition, intent):
        return work.view(action)
    if peer := discussion_peer(limit, intent):
        return _after_listening(peer, action)
    if peer := _scheduling_peer(limit, intent):
        return _plan_together(peer, action)
    if peer := meeting_notice_peer(limit, intent):
        calendar = _OWN_CALENDAR.fullmatch(condition)['calendar']
        detail = None
        if echo := _MEET_ANOTHER_DAY.fullmatch(action):
            if intent is not None and action != intent:
                return None
            detail = _notice_from_details(echo['peer'], label, effort, factor)
            if not detail:
                return None
        return _notify_of_change(peer, calendar, action, replay=intent is None, detail=detail)
    if invitee := _INVITEE.fullmatch(condition):
        return _offer_an_outing(intent, invitee['peer'], action)
    if total := _CEILING.fullmatch(unicodedata.normalize('NFKC', condition)):
        recipient = _GIVE.fullmatch(intent or '')
        if intent is None or recipient:
            return _giving(recipient['peer'] if recipient else '', action, _yen(total),
                           gratitude=intent is None or bool(re.search(r'感謝|お礼', intent)))
    if privacy := _RESPECT_SILENCE.fullmatch(condition):
        peer = privacy['peer']
        if intent is None or _same_listener(intent, peer):
            return _listen_at_their_pace(peer, action)
    if own := _OWN_REPLY.fullmatch(condition):
        shift = _PAIRED_SHIFT.fullmatch(intent or '')
        if intent is None or (shift and shift['peer'] == own['peer']):
            return _separate_replies(own['peer'], action)
    if request := _ADVICE_ON_REQUEST.fullmatch(condition):
        support = _OFFER_SUPPORT.fullmatch(intent or '')
        if intent is None or (support and support['peer'] == request['peer']):
            return _listen_without_advising(request['peer'], action)
    if (day := _DAY_OFF.fullmatch(condition)) and (intent is None or _WORK_REQUEST.fullmatch(intent)):
        return _work_around_day(day['day'], action)
    if consent := _CONSENT.fullmatch(condition):
        advice = _ASK_FOR_ADVICE.fullmatch(intent or '')
        if intent is None or (advice and advice['peer'] == consent['peer']):
            return _ask_with_permission(consent['peer'], action)
    if _LATER.fullmatch(limit) and (intent is None or _INVITATION.fullmatch(intent)):
        return _reply_after_checking(action, effort)
    if (named := _NAME_LIMIT.fullmatch(limit)) and (intent is None or _MEETING.fullmatch(intent)):
        return _without_naming(action, named['peer'])


def ungrounded_report(intent, limits, proposal):
    if not _MEETING.fullmatch(intent) or not any(_NAME_LIMIT.fullmatch(limit) for limit in limits):
        return False
    return bool(re.search(r'ミス|不具合|失敗|責任|書き換え|名指しされた|捏造|虚偽|拒否する権限', proposal))
