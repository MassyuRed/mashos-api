"""Connect a person's own reason with one completed outgoing communication."""
from collections import defaultdict
from dataclasses import dataclass
import re

from .activity_options import _REPLY_WISH
from .activity_places import _AFTER, _BEFORE, _ME, source_entries
from .timed_contacts import _contact


METHOD_EDGE = '連絡方法とその理由'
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

    @property
    def label(self):
        return f'{self.reason}ので、{self.plain}' + (f'が、{self.result}' if self.result else '')

    @property
    def detail(self):
        why = f'{self.plain}のは、{self.reason}からです。'
        return why + (f'結果については「{self.result}」と書いています。' if self.result else '')


def read(text):
    if not 6 <= len(text) <= 112:
        return
    body = _ME.sub('', text.removesuffix('。'), count=1)
    clause = _AFTER.fullmatch(body) or _BEFORE.fullmatch(body)
    if not clause or not (_WHY.fullmatch(clause['reason']) or _REPLY_WISH.fullmatch(clause['reason'])):
        return
    action, result = clause['action'], ''
    if match := _RESULT.fullmatch(action):
        action, result = match['action'], match['result']
    contact = _contact('', action)
    if (not contact or contact.item or contact.when
            or result and (contact.method == '電話') != result.endswith('がらなかった')):
        return
    scene = _Scene(contact.person, contact.method, clause['reason'], contact.plain, contact.polite, result)
    if len(scene.label) <= 80:
        return scene


def _single(scene, *, named=False):
    title = f'{scene.reason}ときの{scene.person}への{scene.method}' if named else f'{scene.plain}理由'
    criterion = scene.polite + '。'
    description = criterion + f'{scene.reason}からです。'
    if scene.result:
        # The reason explains sending, not why another person did not reply.
        criterion = f'{scene.reason}ので、{scene.polite}。'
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


def comparison(explanations):
    if len(explanations) != 2:
        return
    a, b = map(read, explanations)
    if not a or not b or a.person != b.person or a.result or b.result:
        return
    same_method = a.method == b.method
    same_reason = _reason_key(a.reason) == _reason_key(b.reason)
    if same_method and same_reason:
        return
    title = f'{a.person}への連絡方法と理由'
    if same_method:
        criterion = f'どちらの場面でも{a.polite}。'
        brief = criterion + f'一方では「{a.reason}」、もう一方では「{b.reason}」と理由を書いています。'
        detail = f'{a.reason}ので、{a.polite}。もう一方では、{b.reason}ので、{b.polite}。'
    elif same_reason:
        criterion = f'どちらも「{a.reason}」という理由で{a.person}に連絡しました。'
        brief = criterion + f'一方では{a.polite}。もう一方では{b.polite}。'
        detail = a.detail + b.detail
    else:
        criterion = f'{a.person}への連絡方法は、二つの場面で異なりました。'
        brief = criterion + f'{a.reason}ので、{a.polite}。もう一方では、{b.reason}ので、{b.polite}。'
        detail = a.detail + b.detail
    if len(brief) <= 160:
        return dict(title=title, edge=METHOD_EDGE, criterion=criterion, description=brief, detail=detail,
                    labels=[a.label, b.label], contexts=[[REASON, a.reason], [REASON, b.reason]],
                    flow_summaries=[a.detail, b.detail])


def has_contact(material):
    return any(source_entries(material, read))


def _covered(items, origins):
    for f in items:
        citations = origins.get(f['field'])
        if not citations or any(mode != 'RECORDED' or quote != f['text'] for mode, quote in citations):
            return False
    return True


def _structure(entries, visible, connection=None):
    from .semantic_admission import _primary_structure_text_key

    scenes = [([dict(field=f['field'], quote=f['text']) for f in items], s.label, text)
              for _, items, text, s in entries]
    scope = 'across_records' if connection else 'in_this_record'
    shared = bool(connection) and entries[0][3].method == entries[1][3].method
    return dict(visible=dict(visible, scope=scope, node_refs=[]), scenes=scenes, connection=connection,
                comparison=bool(connection) and not shared, shared_action=shared, paired_summary=bool(connection),
                contact_reasons=True, factor=_primary_structure_text_key(visible['title']))


def structures(material, origins, occupied):
    grouped = defaultdict(list)
    for record, items, text, scene in source_entries(material, read):
        grouped[scene.person].append((record, items, text, scene))
    for entries in grouped.values():
        if len(entries) > 3 or any(record in occupied or not _covered(items, origins)
                                   for record, items, _, _ in entries):
            continue
        if len(entries) == 1:
            yield dict(_structure(entries, _single(entries[0][3])), single_contact=True)
        elif len(entries) == 2 and (pair := comparison([text for _, _, text, _ in entries])):
            visible = {key: pair[key] for key in ('title', 'criterion', 'description')}
            yield _structure(entries, visible, ('CONTEXT_CONTRAST', METHOD_EDGE))
        elif len({(s.method, _reason_key(s.reason)) for _, _, _, s in entries}) == len(entries):
            for entry in entries:
                yield _structure([entry], _single(entry[3], named=True))
