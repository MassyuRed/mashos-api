"""Connect a person's own reason with one completed outgoing communication."""
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations
import re
from unicodedata import normalize

from .activity_options import _REPLY_WISH
from .activity_places import _AFTER, _BEFORE, _CONSEQUENCE, _EXPLANATION, _ME, source_entries
from .timed_contacts import _contact


METHOD_EDGE = '連絡方法とその理由'
TIME_EDGE = '連絡した時間とその理由'
CONTACT_EDGES = (METHOD_EDGE, TIME_EDGE)
REASON = '連絡した理由'
_TOPIC = (r'(?:(?:待ち合わせ|集合|出発|到着|予約|会議|迎え|打ち合わせ)の?)?'
          r'(?:場所|時刻|時間|日時|日程|予定|会場|住所)')
_WHY = re.compile(
    rf'{_TOPIC}が(?:変わった|変更になった|決まった|近づいていた)'
    r'|(?:急ぎ|急ぎの用件|急ぎの連絡|急用|緊急の用件)だった|急いでいた|時間がなかった'
    r'|(?:もう|すでに)?(?:夜遅かった|遅い時間だった|夜遅い時間だった|夜も遅かった|深夜だった|早朝だった)'
    r'|(?:すぐに?|早く|直接|今すぐ|今日中に)?(?:話し|声を聞き|返事を聞き|確認し|伝え|知らせ|相談し)たかった'
    r'|(?:作業|仕事|睡眠)の邪魔をしたくなかった|起こしたくなかった|手を止めさせたくなかった'
    rf'|(?:{_TOPIC}|用件|変更点|内容|連絡先|地図|写真|資料)を'
    r'(?:(?:文字|文章|記録|文面)で|(?:文字|文章|記録)に|正確に|すぐに?|早く|直接)?'
    r'(?:残し|伝え|送り|確認し|知らせ|聞き|見せ)たかった'
    r'|(?:文字|文章|記録)で残したかった|(?:文字|文章|記録)に残したかった')
# The recipient's situation may be reported, supposed or simply a time
# the writer hoped to accommodate. Keep that distinction in the reason.
_THEIR_DAY = r'仕事|勤務|会議|授業|部活|練習|用事|休憩|昼休み|移動|運転|残業|出張'
_THEIR_STATE = (
    r'(?:もう|まだ|すでに|そろそろ)?(?:寝てい?る|眠ってい?る|起きてい?る|休んでい?る|忙しい|'
    rf'帰宅してい?る|家にいる|帰ってい?る|仕事をしてい?る|(?:{_THEIR_DAY})中(?:だ)?|'
    rf'手が空いてい?る|時間がある|電話に出られる|(?:{_THEIR_DAY})が終わってい?る)')
_RECIPIENT = re.compile(
    rf'(?:が|は)(?:(?:日中|朝から|午前中|午後)?(?:(?:{_THEIR_DAY})中だった|忙しかった)|休んでいた|寝ていた|帰宅した|'
    rf'帰ってきた|手が空いた|(?:{_THEIR_STATE})と(?:思った|考えた))'
    rf'|の(?:(?:{_THEIR_DAY})が(?:始まった|終わった)|'
    r'(?:休憩時間|昼休み|都合|予定|帰宅時間|仕事終わり)に合わせたかった|'
    r'(?:仕事|睡眠|休憩|勉強)の邪魔をしたくなかった)')
# Time belongs to the executed action, never the recipient's schedule.
_CLOCK = re.compile(
    r'(?:(午前|午後)(0?[1-9]|1[0-2])|([01]?[0-9]|2[0-3]))時(?:半|([0-5]?[0-9])分)?')
_AT = re.compile(r'(?P<when>朝|午前中?|昼休み|昼過ぎ|昼|午後|夕方|夜|早朝|今朝|昨夜|今夜|'
                 rf'{_CLOCK.pattern}(?:ごろ|頃)?)(?:に|、)')


# Only a result that the writer explicitly ties to this action may be
# shown. Wanting a reply never establishes that someone answered.
_RESULT = re.compile(r'(?P<action>[^。、]+?)(?:が|けど|けれども?)、?'
                     r'(?P<result>つながらなかった|繋がらなかった|電話はつながらなかった|'
                     r'(?:返事|返信)(?:は|が)(?:まだ)?(?:来ていない|来なかった))')


@dataclass(frozen=True)
class _Scene:
    person: str
    method: str
    reason: str
    plain: str
    polite: str
    result: str = ''
    when: str = ''

    @property
    def time_prefix(self):
        if self.when in ('今朝', '昨夜', '今夜'):
            return self.when + '、'
        return self.when + 'に' if self.when else ''

    def at_time(self, verb):
        # Prefer 昼に妹へ電話 over 昼に妹に電話. The original quote is
        # retained separately. Only rewrite the recipient's own particle.
        if self.time_prefix.endswith('に'):
            verb = self.person + 'へ' + verb.removeprefix(self.person + 'に')
        return self.time_prefix + verb

    @property
    def label(self):
        return f'{self.reason}ので、{self.at_time(self.plain)}' + (f'が、{self.result}' if self.result else '')

    @property
    def detail(self):
        why = f'{self.at_time(self.plain)}のは、{self.reason}からです。'
        return why + (f'結果については「{self.result}」と書いています。' if self.result else '')


def read(text):
    if not 6 <= len(text) <= 112:
        return
    body, actor = _ME.subn('', text.removesuffix('。'), count=1)
    body = re.sub('[０-９]+', lambda m: normalize('NFKC', m[0]), body)
    # A comma exactly after the time is not a second actor or event.
    if (leading := _AT.match(body)) and leading[0].endswith('、'):
        body = leading['when'] + 'に' + body[leading.end():]
    # The second sentence has to explain the first, or explicitly
    # follow from it. A separate field or a neighbouring event cannot.
    clause = (_EXPLANATION.fullmatch(body) or _CONSEQUENCE.fullmatch(body)
              or _AFTER.fullmatch(body) or _BEFORE.fullmatch(body))
    if not clause:
        return
    action, result = clause['action'], ''
    if match := _RESULT.fullmatch(action):
        action, result = match['action'], match['result']
    if not actor:
        action, actor = _ME.subn('', action, count=1)
    timing = _AT.match(action)
    when = timing['when'] if timing else ''
    if timing:
        action = action[timing.end():]
        if not actor:
            action, actor = _ME.subn('', action, count=1)
    if _ME.match(action):
        return
    contact = _contact('', action.replace('へ', 'に', 1))
    if (not contact or contact.item or contact.when
            or result and (contact.method == '電話') != result.endswith('がらなかった')):
        return
    reason = clause['reason']
    if not (_WHY.fullmatch(reason) or _REPLY_WISH.fullmatch(reason)):
        # A different person's circumstances, or an implicit return to the
        # writer after another subject, cannot authorize a contact claim.
        if not (actor and reason.startswith(contact.person)
                and _RECIPIENT.fullmatch(reason[len(contact.person):])):
            return
    scene = _Scene(contact.person, contact.method, reason, contact.plain, contact.polite, result, when)
    if len(scene.label) <= 80:
        return scene


def _single(scene, *, named=False):
    title = f'{scene.reason}ときの{scene.person}への{scene.method}' if named else f'{scene.plain}理由'
    if scene.when:
        title = f'{scene.at_time(scene.plain)}理由' if named else f'{scene.plain}時間と理由'
    criterion = scene.at_time(scene.polite) + '。'
    description = criterion + f'{scene.reason}からです。'
    if scene.result:
        # The reason explains sending, not why another person did not reply.
        criterion = f'{scene.reason}ので、{scene.at_time(scene.polite)}。'
        description = criterion + f'「{scene.result}」と書いています。'
    return dict(title=title, criterion=criterion, description=description)


def verified_contact(axis, node):
    if (node['node_kind'] != 'CHOICE_OUTPUT' or node['perspective'] != 'SELF' or node['context']
            or node['unknowns'] or not node['evidence_badge_count']):
        return
    scene = read(node['explanation'])
    if (scene and scene.label == node['title']
            and any(all(axis[k] == v for k, v in _single(scene, named=named).items()) for named in (False, True))):
        return scene


def _reason_key(reason):
    return reason.replace('欲し', 'ほし').replace('すぐに', 'すぐ').replace('もう夜遅かった', '夜遅かった')


def _clock_minutes(when):
    # Without 午前 / 午後, 8時 and 20時 may be the very same call.
    if clock := _CLOCK.fullmatch(when):
        period, half_day, full_day, minutes = clock.groups()
        hour = int(half_day or full_day)
        if period:
            hours = [hour % 12 + (12 if period == '午後' else 0)]
        elif 1 <= hour <= 12:
            hours = [hour % 12, hour % 12 + 12]
        else:
            hours = [hour]
        minute = 30 if when.endswith('半') else int(minutes or 0)
        return {h * 60 + minute for h in hours}


def _different_periods(first, second):
    # Do not create two occasions from overlapping clock descriptions
    # (e.g. 朝 / 午前中 or 8時 / 午前8時) with the same reason and method.
    if (left := _clock_minutes(first)) and (right := _clock_minutes(second)):
        return left.isdisjoint(right)
    periods = (('朝', '今朝', '早朝', '午前', '午前中'), ('昼', '昼過ぎ', '昼休み'),
               ('夕方',), ('夜', '昨夜', '今夜'))
    # 午後 may include 夕方 or 夜. Only separate it from morning.
    if '午後' in (first, second):
        return first in periods[0] or second in periods[0]
    bins = {i for i, options in enumerate(periods) if first in options or second in options}
    return len(bins) == 2


def _distinct(a, b):
    return (a.method != b.method or _reason_key(a.reason) != _reason_key(b.reason)
            or _different_periods(a.when, b.when))


def comparison(explanations):
    if len(explanations) != 2:
        return
    a, b = map(read, explanations)
    if not a or not b or a.person != b.person or a.result or b.result or not _distinct(a, b):
        return
    same_method = a.method == b.method
    same_reason = _reason_key(a.reason) == _reason_key(b.reason)
    edge = METHOD_EDGE
    title = f'{a.person}への連絡方法と理由'
    if same_method and a.when and b.when:
        # The shared channel cannot stand for the time of both calls.
        edge = TIME_EDGE
        title = f'{a.person}に連絡した時間と理由'
        criterion = f'どちらの場面でも{a.polite}。'
        if same_reason:
            brief = criterion + f'一方は{a.when}、もう一方は{b.when}で、どちらも「{a.reason}」と理由を書いています。'
        else:
            brief = criterion + f'{a.time_prefix}連絡したのは、{a.reason}からです。{b.time_prefix}連絡したのは、{b.reason}からです。'
        detail = (f'{a.plain}のは、一方の記録では{a.when}、もう一方では{b.when}でした。'
                  f'どちらにも理由として「{a.reason}」と書いています。'
                  if a.reason == b.reason else a.detail + b.detail)
    elif a.when or b.when:
        # A missing time in one record is not a difference in timing.
        criterion = (f'どちらの場面でも{a.polite}。' if same_method else
                     f'{a.person}への連絡方法は、二つの場面で異なりました。')
        brief = criterion + f'{a.reason}ので、{a.at_time(a.polite)}。{b.reason}ので、{b.at_time(b.polite)}。'
        detail = a.detail + b.detail
    elif same_method:
        criterion = f'どちらの場面でも{a.polite}。'
        brief = criterion + f'一方では「{a.reason}」、もう一方では「{b.reason}」と理由を書いています。'
        detail = f'{a.reason}ので、{a.polite}。もう一方では、{b.reason}ので、{b.polite}。'
    elif same_reason:
        criterion = f'どちらも「{a.reason}」という理由で{a.person}に連絡しました。'
        brief = criterion + f'一方では{a.polite}。もう一方では{b.polite}。'
        detail = a.detail + b.detail
    else:
        criterion = f'{a.person}への連絡方法は、二つの場面で異なりました。'
        # The recipient may already be named in the reason.
        first = a.polite.removeprefix(a.person + 'に') if a.reason.startswith(a.person) else a.polite
        second = b.polite.removeprefix(b.person + 'に') if b.reason.startswith(b.person) else b.polite
        brief = criterion + f'{a.reason}ので、{first}。もう一方では、{b.reason}ので、{second}。'
        detail = a.detail + b.detail
    if len(brief) <= 160:
        return dict(title=title, edge=edge, criterion=criterion, description=brief, detail=detail,
                    labels=[a.label, b.label], contexts=[[REASON, a.reason], [REASON, b.reason]],
                    flow_summaries=[a.detail, b.detail])


# Keep the setting of each contact separate from the person's reason.
# In particular, the category alone cannot supply the recipient, say
# what the exchange was about, or establish how the other person felt.
_SETTINGS = {
    '仕事': '仕事', '学習': '学習', '趣味': '趣味', '生活': '日常生活',
    '学校': '学校', '家庭': '家庭', '家族': '家族', '人間関係': '人間関係',
}


def _topic(material, record):
    rows = [r.get('selected_categories') for r in material.get('records', ()) if r['record'] == record]
    if len(rows) == 1 and isinstance(rows[0], list) and len(rows[0]) == 1 and isinstance(rows[0][0], str):
        return _SETTINGS.get(rows[0][0])


def _why(scene):
    """Keep an action, wish or supposition distinct from its result."""
    reason = scene.reason
    if reason.endswith('たかった'):
        return reason.removesuffix('たかった') + 'たくて'
    if reason.endswith('と思った'):
        return reason.removesuffix('と思った') + 'と思って'
    return reason + 'ので'


def _contextual(base, scenes, topics):
    a, b = scenes
    if a.when or b.when or not all(topics):
        return base
    shared = topics[0] == topics[1]
    same_method = a.method == b.method
    same_reason = _reason_key(a.reason) == _reason_key(b.reason)
    captions, labels, sentences, accounts = [], [], [], []
    for item, topic in zip(scenes, topics, strict=True):
        caption = f'{topic}のことで{item.plain}'
        captions.append(caption)
        labels.append(f'{caption}のは、{item.reason}から')
        # Omit a repeated recipient but preserve と思った as the writer's own view.
        lead = '' if shared else f'{topic}では、'
        verb = item.polite.removeprefix(item.person + 'に') if item.reason.startswith(item.person) else item.polite
        sentences.append(f'{lead}{_why(item)}、{verb}。')
        why = '相手' + item.reason[len(item.person):] if item.reason.startswith(item.person) else item.reason
        accounts.append(f'{caption}のは、{why}からです。')
    title = (topics[0] + 'で' if shared else '') + a.person + 'に連絡した二つの場面'
    if same_method:
        title = (topics[0] + 'のことで' if shared else '') + a.plain + '理由'
    # The first sentence is the criterion in the stored structure.
    criterion = sentences[0]
    second = ('' if shared else f'{topics[1]}では、') + f'{b.reason}ので、' + (
        b.polite.removeprefix(b.person + 'に') if b.reason.startswith(b.person) else b.polite) + '。'
    brief = criterion + second
    if same_reason:
        detail = f'{a.reason}ので、{a.person}に連絡しました。' + ''.join(
            (f'{topic}では' if not shared else '') + item.polite.removeprefix(item.person + 'に') + '。'
            for topic, item in zip(topics, scenes, strict=True))
    elif same_method:
        detail = accounts[0] + (f'{topics[1]}では、' if not shared else '別のときは、') + (
            f'{b.reason}ので、同じように{a.method}で連絡しました。')
    else:
        detail = accounts[0] + sentences[1]
    if max(map(len, labels)) > 80 or max(map(len, accounts)) > 120 or len(brief) > 160 or len(detail) > 360:
        return base
    if len(set(captions)) != 2:
        captions = labels
    return dict(base, title=title, criterion=criterion, description=brief, detail=detail, labels=labels,
                choice_titles=captions, flow_titles=captions, choice_summaries=sentences, flow_summaries=accounts)


def saved_comparison(explanations, labels):
    # Projection still checks all captions, details and the axis text.
    # Old saved maps have no category in the title and keep their wording.
    pair = comparison(explanations)
    if not pair or pair['labels'] == labels:
        return pair
    scenes = [read(text) for text in explanations]
    topics = [next((name for name in _SETTINGS.values() if label.startswith(name + 'のことで')), None)
              for label in labels]
    return _contextual(pair, scenes, topics)


def has_contact(material):
    return any(source_entries(material, read))


def _covered(items, origins):
    if len(items) == 1:
        field, = items
        first, stop, last = field['text'].partition('。')
        if stop and last:
            # Both exact sentences from the same original can be separate
            # citations. Never substitute the other person's reply.
            citations = origins.get(field['field'], ())
            expected = {first, last.strip().removesuffix('。')}
            cited = {q.removesuffix('。') for _, q in citations}
            # A model can cite both sentences once as a unit and again
            # separately. Each original still accounts for one contact.
            if (citations and all(mode == 'RECORDED' for mode, _ in citations)
                    and expected <= cited <= expected | {field['text'].removesuffix('。')}):
                return True
    for f in items:
        citations = origins.get(f['field'])
        if not citations or any(mode != 'RECORDED' or quote != f['text'] for mode, quote in citations):
            return False
    return True


def _structure(entries, visible, connection=None, *, labels=None):
    from .semantic_admission import _primary_structure_text_key

    labels = labels or [s.label for _, _, _, s in entries]
    scenes = [([dict(field=f['field'], quote=f['text']) for f in items], label, text)
              for (_, items, text, _), label in zip(entries, labels, strict=True)]
    scope = 'across_records' if connection else 'in_this_record'
    shared = bool(connection) and entries[0][3].method == entries[1][3].method
    return dict(visible=dict(visible, scope=scope, node_refs=[]), scenes=scenes, connection=connection,
                comparison=bool(connection) and not shared, shared_action=shared, paired_summary=bool(connection),
                contact_reasons=True, factor=_primary_structure_text_key(visible['title']))


def _pair_structure(material, entries, *, require_setting=False):
    pair = comparison([row[2] for row in entries])
    if not pair:
        return
    topics = [_topic(material, row[0]) for row in entries]
    if require_setting or any('。' in row[2].removesuffix('。') for row in entries) or topics[0] != topics[1]:
        pair = _contextual(pair, [row[3] for row in entries], topics)
    if require_setting and 'choice_titles' not in pair:
        return
    visible = {key: pair[key] for key in ('title', 'criterion', 'description')}
    return _structure(entries, visible, ('CONTEXT_CONTRAST', pair['edge']), labels=pair['labels'])


def structures(material, origins, occupied):
    grouped = defaultdict(list)
    for record, items, text, scene in source_entries(material, read):
        grouped[scene.person].append((record, items, text, scene))
    for entries in grouped.values():
        if len(entries) > 4 or any(record in occupied or not _covered(items, origins)
                                   for record, items, _, _ in entries):
            continue
        if len(entries) == 4:
            # The same word (e.g. 友達) does not identify an individual across
            # records. Partition only by explicit, complete categories. Do
            # not pick two convenient records or drop an unmatched account.
            settings = defaultdict(list)
            for entry in entries:
                settings[_topic(material, entry[0])].append(entry)
            if None not in settings and len(settings) == 2 and all(len(group) == 2 for group in settings.values()):
                pairs = [_pair_structure(material, group, require_setting=True) for group in settings.values()]
                if all(pairs):
                    yield from pairs
        elif len(entries) == 1:
            yield dict(_structure(entries, _single(entries[0][3])), single_contact=True)
        elif len(entries) == 2 and (pair := _pair_structure(material, entries)):
            yield pair
        elif all(_distinct(a, b) for a, b in combinations((s for _, _, _, s in entries), 2)):
            for entry in entries:
                yield _structure([entry], _single(entry[3], named=True))
