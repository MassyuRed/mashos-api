"""Source-bound choices written in ordinary diary language.

The comparison stage can put these passages side by side. A passage alone
does not establish a shared criterion, a general trait or an intended outcome.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import cache
import json
import re

from ...natural_reply_cognition import source_context_allows_finite_hints


@dataclass(frozen=True, slots=True, repr=False)
class WishAndAction:
    wish: str
    performed: bool
    plain_action: str
    polite_action: str


@dataclass(frozen=True, slots=True, repr=False)
class WrittenChoice:
    record: int
    roots: tuple[dict, ...]
    condition: str
    action: str
    forms: tuple[str, ...]
    kind: str
    role_appraisal: tuple[str, str] | None = None
    wish_and_performed: WishAndAction | None = None
    setting: str | None = None
    paired_topic: str | None = None

    @property
    def choice(self):
        if self.kind == 'reason':
            return self.condition, self.action, self.forms, ''
        return None


_STOPS = ' 、，,。．.\t'
_SCENE_PREFIX = r'(?:(?:今日|昨日|その日|今朝|昨夜|夕方)(?:は|[、，,])[ \t]*)?'
_START_OF_SCENE = re.compile(r'^' + _SCENE_PREFIX)
_SELF = re.compile(r'^' + _SCENE_PREFIX + r'(?:私|わたし|僕|ぼく|俺|おれ|自分)(?:は|が)[、，, ]*')
_OTHER_ACTOR = re.compile(
    r'(?:^|[、，,\sではにとも])(?:相手|彼女|彼|家族|子ども|子供|親|父|母|兄|姉|弟|妹|'
    r'友達|友人|同僚|上司|部下|先輩|後輩|先生|店員|担当者|参加者|知人|'
    r'みんな|皆|[^、，,はが]{1,12}(?:さん|さま|ちゃん|君|くん))(?:は|が|も)')
_CORRECTION = re.compile(
    r'(?:実際には|本当は|正しくは|前の記録|先の記録|その話|それは|というのは)'
    r'[^。！？!?\r\n]{0,75}(?:事実では|別の話|誤り|嘘|うそ|間違|訂正|撤回|勘違)'
    r'|(?:訂正します|書き間違え|誤って書|記録を訂正|例として書|架空の(?:話|例)|想像で書)'
    r'|(?:これは|以下は|ここからは)[^。！？!?\r\n]{0,65}(?:仮定|もしもの|聞いた話|実際に起きたことでは)')
_REVIEW_PREFIX = re.compile(r'^(?:実際には|本当は|正しくは)[、，, ]*')
_NONACTUAL_TIME = re.compile(r'^(?:(?:これから|次回は?|次は|今度は?|明後日|明日|来週|来月|いつか)[、，,はに\s]|まだ[、，,\s])')
_NONACTUAL_ACTION = re.compile(
    r'(?:予定(?:だ|です|だった|でした)|つもり|候補として|もし|仮に|見込み|かもしれ|'
    r'よう(?:と|か)|そうにな|ことにし|やりた(?:い|かった)|するはず|未定|未確認)')
_CAUSAL = re.compile(
    r'(?P<reason>ので(?!す|あれ|は|も)|(?<=[たいろるくすん])から(?=[、，,])|(?<=[たるい])ため(?=[、，,]))'
    r'|(?P<purpose>たくて|ために|ように(?=[、，,]))')
_OPEN_REASON = re.compile(r'(?:ので|(?<=[たいろるくすん])から|(?<=[たるい])ため)[、，,]$')
_OPEN_UNPUNCTUATED_REASON = re.compile(r'ので$')
_WRITTEN_PAST_TIME = re.compile(r'(?P<condition>[^、，,。]{1,119}た)(?:とき|時)は[、，,]\s*')
_WRITTEN_RELATIVE_ORDER = re.compile(
    r'(?P<condition>[^、，,。]{1,116}(?:[るうくぐすつぬぶむ]前|[ただ](?:後|あと)))は[、，,]\s*')
_FIELD_END_TIME = re.compile(r'(?P<condition>[^、，,。！？!?\r\n]{1,119}た)(?:とき|時)は[、，,]?')
_FIELD_END_ORDER = re.compile(
    r'(?P<condition>[^、，,。！？!?\r\n]{1,116}(?:[るうくぐすつぬぶむ]前|[ただ](?:後|あと)))は')
_UNCERTAIN_CONTEXT = re.compile(r'多分|たぶん|恐らく|おそらく|ひょっとすると')
_ROLE_READING = (
    r'(?P<interpretation>[^、，,。！？!?\r\n]{2,72}(?:役|係|担当))だと'
    r'(?:思って(?:いた|いました)|考えて(?:いた|いました)|捉え(?:た|ました)|'
    r'受け止め(?:た|ました)|理解し(?:た|ました))[。．.]?')
_WRITTEN_ROLE_APPRAISAL = re.compile(
    r'(?P<scene>[^、，,。！？!?\r\n]{1,36}(?:では|で)[、，,]\s*)?'
    r'(?:私|わたし|僕|ぼく|俺|おれ|自分)(?:は|が)[、，, ]*'
    r'(?P<role>[一-鿿々ぁ-ゖァ-ヺー]{1,24}(?:係|役|担当))を[、，, ]*' + _ROLE_READING)
_ROLE_IN_SETTING = re.compile(
    r'(?P<scene>(?:この)?[一-鿿々ァ-ヺー]{2,20})では[、，, ]*'
    r'(?P<role>[一-鿿々ァ-ヺー]{1,16}(?:係|役|担当))(?:は|を)[、，, ]*' + _ROLE_READING)
_SETTING_DECISION = re.compile(
    r'(?P<setting>[一-鿿々ァ-ヺー]{2,18})では[、，, ]*'
    r'(?P<condition>[一-鿿々ぁ-ゖァ-ヺー]{2,32}た(?:日|とき|時))(?:は|も)[、，, ]*'
    r'(?P<action>.+)')
_NAMED_CONTEXT = r'[一-鿿々ァ-ヺー]{1,14}(?:の[一-鿿々ァ-ヺー]{1,12})?'
_AVAILABILITY_REASON = re.compile(
    rf'(?P<topic>{_NAMED_CONTEXT}(?:に[一-鿿々ァ-ヺー]{{1,12}})?)が'
    r'(?P<state>あった|なかった|ありました|ありませんでした)から')
# Keep the partner in an explicit commitment, e.g. 友達と約束.
_REPLY_REASON = re.compile(
    rf'(?P<topic>{_NAMED_CONTEXT}(?:(?:に|との?)[一-鿿々ァ-ヺー]{{1,12}})?)が'
    r'(?P<state>あった|なかった|ありました|ありませんでした)から')
# The modifier is part of the quoted experience. It never substitutes
# for the independently selected emotion or its saved strength.
_WRITTEN_DEGREE = r'(?:とても|とっても|かなり|すごく|少し|ちょっと)?'
_EVENT_STATE = re.compile(
    rf'(?P<topic>{_NAMED_CONTEXT}の(?:前|後|あと))(?:は|も)[、，, ]*'
    rf'(?P<state>{_WRITTEN_DEGREE}(?:(?:緊張して|落ち着いて|焦って|迷って|戸惑って|ほっとして|安心して|心配して|楽しみにして)'
    r'(?:いた|いました|た)|(?:不安|平気|心配|楽しみ)(?:だった|でした)|(?:怖|嬉し|うれし|楽し|悲し)かった(?:です)?))')
_ACTION_APPRAISAL = re.compile(
    r'(?P<topic>[一-鿿々ぁ-ゖァ-ヺー]{3,42})(?:の|こと)(?:が|は)[、，, ]*'
    rf'(?P<state>{_WRITTEN_DEGREE}(?:(?:不安|平気|心配|楽しみ|苦痛|負担|嫌|面倒)(?:だった|でした)|'
    r'(?:怖|こわ|嬉し|うれし|楽し|悲し|寂し|恥ずかし|悔し|辛|つら|難し|しんど)かった(?:です)?))')
_ACTION_REACTION = re.compile(
    r'(?P<topic>[一-鿿々ぁ-ゖァ-ヺー]{2,42}[てで])[、，, ]*'
    rf'(?P<state>{_WRITTEN_DEGREE}(?:(?:ほっと|安心|緊張|後悔|がっかり)(?:した|しました)|'
    r'(?:寂しく|悲しく|嬉しく|うれしく|つらく|楽しく|不安に|心配に)(?:なった|なりました)|'
    r'(?:怖|こわ|嬉し|うれし|楽し|悲し|寂し|恥ずかし|悔し|辛|つら|しんど)かった(?:です)?|'
    r'(?:不安|心配|平気|嫌|負担|苦痛)(?:だった|でした)|疲れ(?:た|ました)|落ち着(?:いた|きました)))')
_ROLE_ARGUMENT = re.compile(r'([一-鿿々ァ-ヺー]{2,24})[をに]')
_DISCUSSION_SCENE = re.compile(r'話し合い(?=で(?:は)?[、，,]\s*$)')
_REPORTED_ROLE_SCENE = re.compile(r'(?:聞いた|聞かされた|読んだ|伝えられた|話していた)話で(?:は)?[、，,]')
_REASON_FORMS = re.compile(r'(?:たい|たかった)$')
_PURPOSE_RESULT = re.compile(r'(?:(?<=[るうくぐすつぬぶむ])(?:ために|ように)|(?<=ない)ように)$')
_ACTION_BRIDGE = re.compile(r'^(?:そこで|だから|そのため(?:に)?|その理由で)[、，,]\s*')
_OUTCOME_BRIDGE = re.compile(r'^(?:そのあと|その後|それ(?:をした|を終えた)あと)[、，,]\s*')
_TRAILING_REASON = re.compile(r'(.{2,120}?)(?:から|ため)です[。．.]?')
_RETROSPECTIVE = re.compile(r'(?P<action>[^。]{2,120}?(?:した|いた|いだ|った|んだ|た))'
                            r'(?P<link>ら|あと(?:で)?|後(?:で)?)[、，,]?')
_RESULT_END = re.compile(
    r'(?:できた|できました|できなかった|できませんでした|[えけげせぜてでねへべぺめれ]た|[えけげせぜてでねへべぺめれ]ました|'
    r'なった|なりました|なくなった|なくなりました|落ち着いた|落ち着きました|'
    r'安心した|安心しました|良かった|よかった|戻った|戻りました|減った|減りました|増えた|増えました|'
    r'[一-鿿々ぁ-ゖァ-ヺー](?:だった|でした))$')
_UNCONFIRMED_CONDITIONAL = re.compile(r'(?:(?:よ|良)かった(?:です)?|(?:もっと)?いい(?:のに)?|幸いです)')

# Full surfaces keep negative actions negative. This vocabulary covers ordinary
# actions, including compound verbs, and does not assign a motive or a topic.
_PAST_FORMS = (
    ('止めた', '止めました', '止めなかった', '止めませんでした'),
    ('やめた', 'やめました', 'やめなかった', 'やめませんでした'),
    ('空けた', '空けました', '空けなかった', '空けませんでした'),
    ('遅らせた', '遅らせました', '遅らせなかった', '遅らせませんでした'),
    ('減らした', '減らしました', '減らさなかった', '減らしませんでした'),
    ('増やした', '増やしました', '増やさなかった', '増やしませんでした'),
    ('変えた', '変えました', '変えなかった', '変えませんでした'),
    ('替えた', '替えました', '替えなかった', '替えませんでした'),
    ('入れた', '入れました', '入れなかった', '入れませんでした'),
    ('伝えた', '伝えました', '伝えなかった', '伝えませんでした'),
    ('頼んだ', '頼みました', '頼まなかった', '頼みませんでした'),
    ('待った', '待ちました', '待たなかった', '待ちませんでした'),
    ('送った', '送りました', '送らなかった', '送りませんでした'),
    ('話した', '話しました', '話さなかった', '話しませんでした'),
    ('聞いた', '聞きました', '聞かなかった', '聞きませんでした'),
    ('読んだ', '読みました', '読まなかった', '読みませんでした'),
    ('残した', '残しました', '残さなかった', '残しませんでした'),
    ('撮った', '撮りました', '撮らなかった', '撮りませんでした'),
    ('返した', '返しました', '返さなかった', '返しませんでした'),
    ('取った', '取りました', '取らなかった', '取りませんでした'),
    ('閉じた', '閉じました', '閉じなかった', '閉じませんでした'),
    ('開いた', '開きました', '開かなかった', '開きませんでした'),
    ('座った', '座りました', '座らなかった', '座りませんでした'),
    ('帰った', '帰りました', '帰らなかった', '帰りませんでした'),
    ('戻った', '戻りました', '戻らなかった', '戻りませんでした'),
    ('寝た', '寝ました', '寝なかった', '寝ませんでした'),
    ('休んだ', '休みました', '休まなかった', '休みませんでした'),
    ('食べた', '食べました', '食べなかった', '食べませんでした'),
    ('行った', '行きました', '行かなかった', '行きませんでした'),
    ('歩いた', '歩きました', '歩かなかった', '歩きませんでした'),
    ('分けた', '分けました', '分けなかった', '分けませんでした'),
    ('任せた', '任せました', '任せなかった', '任せませんでした'),
    ('外した', '外しました', '外さなかった', '外しませんでした'),
    ('取り下げた', '取り下げました', '取り下げなかった', '取り下げませんでした'),
    ('受け取った', '受け取りました', '受け取らなかった', '受け取りませんでした'),
    ('確かめた', '確かめました', '確かめなかった', '確かめませんでした'),
    ('切り上げた', '切り上げました', '切り上げなかった', '切り上げませんでした'),
    ('答えた', '答えました', '答えなかった', '答えませんでした'),
    ('振り返った', '振り返りました', '振り返らなかった', '振り返りませんでした'),
    ('にした', 'にしました', 'にしなかった', 'にしませんでした'),
)
_SURU_ACTION = re.compile(
    r'(?:電話|連絡|相談|検索|確認|調整|予約|変更|準備|整理|保存|提出|返信|休憩|休止|継続|再開|'
    r'共有|説明|協力|参加|中止|延期|取り消し)(?:を)?'
    r'(?P<form>した|しました|しなかった|しませんでした)$')
_NESTED_SUBJECT = re.compile(
    r'^(?:(?P<noun>[一-鿿々ァ-ヺー]{1,18})(?P<particle>が|は)|[^、，,]{1,24}(?:は|が)[、，,])')
_OBJECT_TOPIC = frozenset(('予定', '作業', '仕事', '日程', '買い物', '会議', '予約', '電話', '連絡', '書類', '依頼', '役割'))
_CONTINUING_PAST = re.compile(r'(?P<base>.+[てで])(?:いた|いました)$')
_WITHOUT_ACTION_PAST = re.compile(r'(?P<base>.+ずに)(?:いた|いました)$')
_PAST_TO_TE = {'った': 'って', 'いた': 'いて', 'いだ': 'いで', 'んだ': 'んで', 'た': 'て'}


def _te_form(past):
    for ending, te in _PAST_TO_TE.items():
        if past.endswith(ending):
            return past.removesuffix(ending) + te
    return past


@cache
def _action_forms():
    from .intent_compiler import _FINITE_PREDICATES, _PAST_DECISION_PREDICATES
    from .semantic_admission import _CHOICE_ACTION

    endings = {}
    for surface, lemma, polarity, modality, scope in (*_FINITE_PREDICATES, *_PAST_DECISION_PREDICATES):
        if (modality, scope) == ('fact', 'past') and not surface.endswith('です'):
            polite = surface.endswith(('ました', 'ませんでした'))
            endings.setdefault(lemma, {})[polarity, polite] = surface
    order = (('positive', False), ('positive', True), ('negative', False), ('negative', True))
    compiled = tuple(tuple(forms[key] for key in order) for forms in endings.values())
    return (*(row[1:] for row in _CHOICE_ACTION), *compiled, *_PAST_FORMS)


def _past_forms(action, condition):
    from .semantic_admission import _read_choice_clauses

    if (_NONACTUAL_TIME.search(action) or _NONACTUAL_ACTION.search(action)
            or not source_context_allows_finite_hints(action)):
        return ()
    subject = _SELF.match(action)
    host = action[subject.end():] if subject else _START_OF_SCENE.sub('', action, count=1)
    if _NONACTUAL_TIME.search(host) or _OTHER_ACTOR.search(host):
        return ()
    if not subject and (candidate := _NESTED_SUBJECT.match(host)):
        if candidate['particle'] != 'は' or candidate['noun'] not in _OBJECT_TOPIC:
            return ()
    if _OTHER_ACTOR.search(condition) and not subject:
        return ()
    if existing := _read_choice_clauses(condition, action, causal=True):
        return existing[2]
    if match := _SURU_ACTION.search(host):
        if match['form'] in ('した', 'しました'):
            return 'した', 'しました'
        return 'しなかった', 'しませんでした'
    # Do not parse an unconsumed subordinate action or quotation as the host.
    if host.count('、') + host.count(',') + host.count('，') > 1:
        return ()
    continuing = _CONTINUING_PAST.fullmatch(host)
    omitted = _WITHOUT_ACTION_PAST.fullmatch(host)
    for positive, polite, negative, negative_polite in _action_forms():
        for forms in ((positive, polite), (negative, negative_polite)):
            if host.endswith(forms) and not (positive == 'にした' and host in forms):
                return forms
        if continuing and continuing['base'].endswith(te := _te_form(positive)):
            return te + 'いた', te + 'いました'
        if omitted:
            stem = negative.removesuffix('なかった')
            if positive.endswith('した') and stem.endswith('し'):
                stem = stem.removesuffix('し') + 'せ'
            if omitted['base'].endswith(without := stem + 'ずに'):
                return without + 'いた', without + 'いました'
    return ()


def _opposite_action(choice):
    action = _SELF.sub('', choice.action, count=1)
    for plain, polite, negative, negative_polite in _action_forms():
        for forms, opposite in (((plain, polite), (negative, negative_polite)),
                                ((negative, negative_polite), (plain, polite))):
            if any(form in choice.forms for form in forms):
                ending = next((form for form in forms if action.endswith(form)), '')
                if ending:
                    return tuple(action.removesuffix(ending) + form for form in opposite)
    return ()


def _source_conflicts(choice, all_sentences, record_choices):
    opposite = _opposite_action(choice)
    # An explicit reversal of the same action stays unresolved when the
    # record does not provide different context for those two statements.
    return any(_SELF.sub('', _REVIEW_PREFIX.sub('', sentence, count=1), count=1).strip(_STOPS) in opposite
               for sentence in all_sentences) or any(
        other.condition == choice.condition and _SELF.sub('', other.action, count=1) in opposite
        for other in record_choices)


def _reason_link(sentence):
    """Return the exact condition and action of one written reason clause."""
    links = list(_CAUSAL.finditer(sentence))
    if len(links) != 1:
        return None
    link, = links
    condition = sentence[:link.start()].strip(_STOPS)
    if link['purpose']:
        marker = link['purpose']
        if marker == 'たくて' or _PURPOSE_RESULT.search(condition + marker):
            condition += marker
        else:
            return None
    action = sentence[link.end():].strip(_STOPS)
    return condition, action


def _reason_choice(record, roots, condition, action):
    if not (2 <= len(condition) <= 120 and 2 <= len(action) <= 120
            and source_context_allows_finite_hints(_REASON_FORMS.sub('', condition))):
        return None
    forms = _past_forms(action, condition)
    if forms:
        return WrittenChoice(record, roots, condition, action, forms, 'reason')
    return None


def _written_time_choice(record, root):
    sentence = root['quote']
    timing = _WRITTEN_PAST_TIME.match(sentence)
    if not timing or not source_context_allows_finite_hints(sentence):
        return None
    condition = timing['condition']
    action = sentence[timing.end():].strip(_STOPS)
    if not (_SELF.match(action) and 2 <= len(action) <= 120) or _NONACTUAL_TIME.search(condition):
        return None
    if forms := _past_forms(action, condition):
        return WrittenChoice(record, (root,), condition, action, forms, 'written_time')
    return None


def _field_time_choice(record, thought, action):
    # The end of the thought is itself a boundary, but only for an
    # explicit open time clause. Never join two complete statements.
    timing = _FIELD_END_TIME.fullmatch(thought['quote'])
    order = timing or _FIELD_END_ORDER.fullmatch(thought['quote'])
    if order:
        return _completed_timed_action(record, (thought, action), order['condition'], action['quote'],
                                       'written_time' if timing else 'written_order')


def _written_order_choice(record, first, following=None):
    source = first['quote']
    order = _WRITTEN_RELATIVE_ORDER.match(source)
    if not order:
        return None
    action = source[order.end():]
    roots = (first,)
    if following is not None:
        if action:
            return None
        action = following['quote']
        roots = (first, following)
    return _completed_timed_action(record, roots, order['condition'], action, 'written_order')


def _completed_timed_action(record, roots, condition, action, kind):
    action = action.strip(_STOPS)
    if (not _SELF.match(action) or not 2 <= len(action) <= 120 or _NONACTUAL_TIME.search(condition)
            or _UNCERTAIN_CONTEXT.search(condition) or _UNCERTAIN_CONTEXT.search(action)
            or not source_context_allows_finite_hints(*(root['quote'] for root in roots))):
        return None
    if forms := _past_forms(action, condition):
        return WrittenChoice(record, roots, condition, action, forms, kind)
    return None


_WISH_TIME = re.compile(r'^(?P<time>今朝|昨夜|昨日|今日|その日|朝|昼|夜|夕方|午前|午後|休日|平日|週末)(?:は|も)[、，, ]*')
_REACTION_TIME = re.compile(r'^(?P<time>今朝|昨夜|昨日|今日|その日|朝|昼|夜|夕方|午前|午後|休日|平日|週末)[、，,] *')


def _wish_with_action(record, thought, action, *, allow_wish_contrast=False):
    """Keep a written wish distinct from whether the person acted on it."""
    from .intent_compiler import _ARGUMENT

    context = thought['quote'].strip(_STOPS)
    stated = action['quote'].strip(_STOPS)
    wish = _SELF.sub('', _WISH_TIME.sub('', context, count=1), count=1)
    actual = _SELF.sub('', stated, count=1)
    argument = _ARGUMENT.match(actual)
    if not argument or not wish.startswith(argument[0]):
        return None
    if argument['case'] != 'を' and not (allow_wish_contrast and argument['case'] == 'に'):
        return None
    # The complete verb after the identical case argument must be attested
    # in the past inventory. A shared noun or a wish alone never supplies it.
    predicate = actual[argument.end():]
    inventory = _action_forms()
    if allow_wish_contrast and (suru := _SURU_ACTION.fullmatch(predicate) or _SURU_ACTION.fullmatch(actual)):
        base = predicate.removesuffix(suru['form'])
        inventory = ((base + 'した', base + 'しました', base + 'しなかった', base + 'しませんでした'),)
    for plain, polite, negative, negative_polite in inventory:
        if predicate not in (plain, polite, negative, negative_polite):
            continue
        stem = argument[0] + polite.removesuffix('ました')
        if len(stem) > 36 or not wish.startswith(stem):
            continue
        suffix = wish[len(stem):]
        if suffix in ('たい', 'たいです', 'たかった', 'たかったです'):
            desire = stem + 'たい'
        elif allow_wish_contrast and suffix in ('たくない', 'たくないです', 'たくなかった',
                                               'たくなかったです', 'たくありません', 'たくありませんでした'):
            desire = stem + 'たくない'
        else:
            continue
        if not _past_forms(stated, ''):
            return None
        performed = predicate in (plain, polite)
        forms = (plain, polite) if performed else (negative, negative_polite)
        reading = WishAndAction(desire, performed, argument[0] + forms[0], argument[0] + forms[1])
        return WrittenChoice(record, (thought, action), context, stated, forms, 'wish_action',
                             wish_and_performed=reading)
    return None


def _same_role_work(interpretation, action_text):
    """An omitted actor needs the same complete argument and predicate, not a shared noun."""
    from .intent_compiler import _FINITE_PREDICATES, _PAST_DECISION_PREDICATES

    argument = _ROLE_ARGUMENT.match(action_text)
    if not argument or not interpretation.startswith(argument[0]):
        return False
    predicate = action_text[argument.end():]
    expected = re.sub(r'(?:役|係|担当)$', '', interpretation[argument.end():])
    if any(lemma == expected and predicate == surface and (mode, scope) == ('fact', 'past')
           for surface, lemma, _, mode, scope in (*_FINITE_PREDICATES, *_PAST_DECISION_PREDICATES)):
        return True
    if compound := _SURU_ACTION.fullmatch(predicate):
        return expected == predicate[:compound.start('form')] + 'する'
    # Only use the ordinary inventory's vowel-stem verbs when its plain
    # and polite forms agree on the complete stem. Keep negation as written.
    if not re.search(r'[えけげせぜてでねへべぺめれ]る$', expected):
        return False
    stem = expected[:-1]
    forms = (stem + 'た', stem + 'ました', stem + 'なかった', stem + 'ませんでした')
    return forms in _PAST_FORMS and predicate in forms


def _setting_decision(record, root):
    """The entire choice, including its circumstances, may be in the thought field."""
    from .intent_compiler import _PAST_ARGUMENT

    sentence = root['quote'].strip(_STOPS)
    match = _SETTING_DECISION.fullmatch(sentence)
    if (not match or not source_context_allows_finite_hints(sentence) or _UNCERTAIN_CONTEXT.search(sentence)
            or _OTHER_ACTOR.search(sentence) or _NONACTUAL_TIME.search(sentence)):
        return None
    setting, condition, action = match.group('setting', 'condition', 'action')
    actual = _SELF.sub('', action, count=1)
    target = _PAST_ARGUMENT.match(actual)
    if not target or target['case'] != 'を' or _NONACTUAL_TIME.search(condition):
        return None
    forms = _past_forms(action, condition)
    if actual[target.end():] in forms and ('引き受けた' in forms or '断った' in forms):
        return WrittenChoice(record, (root,), condition, action, forms, 'setting_decision', setting=setting)
    return None


@cache
def _appraisal_predicates():
    """Index only attested past forms. Do not infer a verb from a shared noun."""
    endings = {'い': 'う', 'き': 'く', 'し': 'す', 'ち': 'つ', 'び': 'ぶ', 'み': 'む', 'り': 'る'}
    by_surface = {}
    for plain, polite, negative, polite_negative in _action_forms():
        stem = polite.removesuffix('ました')
        if negative == stem + 'なかった':
            lemma = stem.removesuffix('し') + 'する' if stem.endswith('し') else stem + 'る'
        elif stem[-1] in endings:
            lemma = stem[:-1] + endings[stem[-1]]
        else:
            continue
        for pair in ((plain, polite), (negative, polite_negative)):
            for surface in pair:
                by_surface[surface] = lemma, pair
    return by_surface


def _appraised_predicate(predicate):
    if compound := _SURU_ACTION.fullmatch(predicate):
        base = predicate[:compound.start('form')]
        pair = ('した', 'しました') if compound['form'] in ('した', 'しました') else ('しなかった', 'しませんでした')
        return base + 'する', tuple(base + form for form in pair)
    return _appraisal_predicates().get(predicate)


# Keep the entire finite clause. In particular, 駅から is a place of
# departure, not a reason; 友達に会いたかったから is a stated wish.
_DAILY_REASON = re.compile(r'(?P<ground>[一-鿿々ぁ-ゖァ-ヺー0-9０-９]{1,44}?(?:かった|った|した|いた|れた|たい|がある|がない))'
                           r'(?:から|ので)')
_DAILY_EDGE = '行動が分かれた理由'
_SHARED_ACTION_EDGE = '同じ選択に至った二つの理由'
_WANT_LINK = re.compile(r'[一-鿿々ぁ-ゖァ-ヺー0-9０-９]{1,44}?たくて')


def _shared_ground(clause):
    if _WANT_LINK.fullmatch(clause):
        return clause[:-3] + 'たかった'
    if match := _DAILY_REASON.fullmatch(clause):
        return match['ground']


def _daily_action(action):
    """Require the full argument and predicate, preserving polarity."""
    from .intent_compiler import _PAST_ARGUMENT

    actual = _SELF.sub('', action, count=1)
    target = _PAST_ARGUMENT.match(actual)
    if not target or target['case'] not in ('を', 'に', 'と') or len(actual) > 40:
        return None
    reading = _appraised_predicate(actual[target.end():])
    if not reading or not _past_forms(action, ''):
        return None
    lemma, forms = reading
    positive = not forms[0].endswith('なかった')
    key = target[0] + lemma
    if target['case'] == 'を' and forms[0] == '断った':
        key, positive = target[0] + '引き受ける', False
    elif target['noun'].endswith('への参加') and target['case'] == 'を' and forms[0] == '見送った':
        key, positive = target['noun'].removesuffix('への参加') + 'に参加する', False
    return key, positive, tuple(target[0] + form for form in forms)


def _shared_action_forms(action, clause):
    """Keep the entire written action, including any modifier, on both sides."""
    if reading := _daily_action(action):
        return reading[2]
    # An object is not required for every verb. Consume the whole predicate
    # instead of accepting a shared ending inside two different actions.
    if len(action) > 40:
        return None
    actual = _SELF.sub('', action, count=1)
    modifier = re.match(r'(?:早く|早めに|ゆっくり|一人で|ひとりで)?', actual)[0]
    if _past_forms(action, '') and (reading := _appraised_predicate(actual[len(modifier):])):
        return tuple(modifier + form for form in reading[1])
    # For a new place or method, require a complete personal reason as
    # well as a full activity match. Never drop the location or object.
    from .daily_alternatives import recorded_action
    if (_saved_context_parts(clause) or
            re.fullmatch(r'(?:電車|バス|列車|地下鉄)が(?:止まっていた|遅れていた)(?:から|ので)', clause)):
        if reading := recorded_action(action):
            return reading[2:]


# When an input has separate thoughts and actions, the two fields can be
# contrasted across days even if the person never said one caused the other.
_CONTEXT_EDGE = '行動と一緒に書いたこと'
_REPEATED_CONTEXT_EDGE = '同じ行動を取った二つの場面'
_COMPETING_EDGE = '二つの事情と選んだ理由'
_REPEATED_REASON_EDGE = '同じ行動を選んだときの事情'
_COMMON_REASON_EDGE = '同じ理由から選んだ二つの行動'
_EVENT_SELECTION_EDGE = '同じ活動についての二つの選択'
_SWAPPED_REASON_EDGE = '同じ二つの事情と選んだ理由の違い'
_SCENE_REASON_EDGE = '場面ごとに選んだ理由'
_SCENE_THOUGHT_EDGE = 'それぞれの場面で考えたことと行動'
_AVAILABLE_TIME = re.compile(
    r'(?:(?:仕事|会社|学校|午前|午後|平日|週末|検査|受診|通院)の)?'
    r'(?:休み|休暇|有給休暇|有休|有給|代休|休日|昼休み|連休|予約|空き|空き時間|時間帯|休憩時間)')
_ACTIVITY_TIMING = re.compile(
    r'(?:(?:朝|夜|毎朝|今朝|昨夜|今日は|昨日は)[、，, ]*)?'
    r'(?:起きる|寝る|帰る|帰宅する|出かける|出掛ける|家を出る|仕事を終える|準備を始める|支度をする|'
    r'出発する|到着する|食べる|片付ける|仕事が終わる|授業が終わる|会議が終わる)のが'
    r'(?:(?:早|遅)くな(?:った|りました)|遅れ(?:た|ました)|早ま(?:った|りました))')
_CONCESSION = re.compile(r'けれども?|けど|(?<=[ただすい])が(?=[、，,])')
_NEXT_THOUGHT = re.compile(r'。 *(?:それでも|だけど|でも|しかし|けれども?|けど)[、，, ]*')
_DIARY_TIME = re.compile(r'^(?:今朝|昨夜|昨日|今日|その日|先週|今週|前回|今回)(?:は|も|[、，,])[、，, ]*')
_PAST_STATE = re.compile(
    r'(?:疲れて|迷って|悩んで|焦って|困って|気になって|落ち着いて|心配して|緊張して|楽しみにして|降って|晴れて|曇って)た$')
_OTHER_CIRCUMSTANCE = re.compile(
    r'(?:(?:(?:体|お腹|頭|腰|足|膝|肩|目|首|喉|背中)の)?(?:調子|具合)|'
    r'家計|お金|[一-鿿々]{1,5}費|残業|帰り|朝|返事|返信|連絡|外せない(?:会議|約束|仕事|先約))')
_TASK_STATE = re.compile(
    r'(?:(?:(?:[一-鿿々ァ-ヺー]{0,9}(?:資料|発表|会議|研修|旅行|試合|仕事|授業|作業|試験|提出|練習))の)?'
    r'(?:準備|支度|用意|準備時間|空き時間|残り時間|持ち時間|体力|余力|'
    r'忘れ物|忘れもの|持ち物|荷物|戸締まり|乗り換え|交通機関|移動時間|見通し|締め切り|締切|期限|返事|返信)|'
    r'(?:明日|翌日|来週|来月|週末|今後|帰り|仕事|学校)の(?:こと|予定|準備|仕事|授業|会議|試験))')
_CONTINUING_STATE = re.compile(
    r'(?:残って|空いて|足りて|余って|整って|詰まって|揃って|迫って|遅れて|続いて|重なって|決まって)た$')
_STATE_CLAUSE = re.compile(
    r'[一-鿿々ぁ-ゖァ-ヺー0-9０-９]{1,42}?(?:(?:かった|たい|がある|がない|しんどい|つらい|眠い)(?:です)?|'
    r'て(?:いた|いました|いる|います)|で(?:いた|いました|いる|います)|が(?:あった|ありました|ありませんでした)|'
    r'だった|でした|気にな(?:った|りました)|にな(?:った|りました)|(?:え|れ|め|べ|け|い)た|(?:焦|迷|困|空)った)')
# Restrict unfamiliar subjects of a predicate to unambiguous circumstances.
# '太郎が疲れていた' cannot stand in for the owner's own state.
_IMPERSONAL = re.compile(
    r'(?:.*(?:の|で|に|と|は|も))?(?:気|気分|時間|余裕|体力|体調|天気|風|雨|雪|日程|予定|先約|用事|都合|'
    r'約束|仕事|会議|授業|気持ち|やる気|元気|勇気|自信|興味|関心|不安|疲れ|熱|体|お腹|頭|腰|足|膝|肩|'
    r'目|首|喉|背中|予算|費用|値段|金額|出費|続き|結末|結果|作品|外せない用事|外せない予定)')
_DIARY_SURU = re.compile(
    r'(?P<activity>(?:[一-鿿々ァ-ヺー]{1,16}(?:の|と|で|に))?(?:散歩|練習|運動|買い物|読書|勉強|出勤|外出|'
    r'通勤|料理|食事|家事|掃除|洗濯|復習|予習|通話|休養|残業|旅行|帰宅|外食|出席|作業|通学|休息))'
    r'(?P<form>した|しました|しなかった|しませんでした)')


# The shared guard rejects と話 as a possible report. Only a complete
# wish to talk *with* a named interlocutor resolves that ambiguity here.
_CONVERSATION_WISH = re.compile(
    r'(?:[一-鿿々ァ-ヺー]{1,12}の)?(?:人|人たち|友達|友人|仲間|家族|子供|子ども|両親|同僚|上司|後輩|先輩|先生|'
    r'メンバー|みんな|皆|相手)と話し(?:たい|たかった)')


def _context_parts(text, *, linked_context=False, related_context=False, situated_context=False, scene_reason=False):
    """Keep concessions in order. Only an explicit final connective names a reason."""
    linked = text.endswith(('ので', 'から'))
    body = text[:-2] if linked else text
    stated_wish = related_context and _WANT_LINK.fullmatch(text) and text[-4] in 'いきぎしじちにひびみりえけげせぜてでねべめれ'
    if stated_wish:
        # Validate the finite desire but preserve the actual connective in
        # the source, diagram and sentence shown to the writer.
        body, linked = text[:-3] + 'たかった', True
    if linked_context and _NEXT_THOUGHT.search(body):
        parts = _NEXT_THOUGHT.split(body)
        if any(_CONCESSION.search(part) for part in parts):
            return None
    else:
        parts = _CONCESSION.split(body)
    if len(parts) > 2:
        return None
    clauses = [part.lstrip('、，, ') for part in parts]
    for index, clause in enumerate(clauses):
        # An unfinished なくて may introduce either a reason or just
        # another circumstance. Validate the state only at the end of the
        # thought, and never upgrade this connective to an explicit cause.
        if situated_context and not linked and index == len(clauses) - 1 and clause.endswith('なくて'):
            if not clause.endswith(('がなくて', 'はなくて', 'が足りなくて', 'が取れなくて')):
                return None
            clause = clause[:-3] + 'なかった'
        if linked_context:
            # Check the complete predicate, but keep the original time and
            # colloquial wording in the evidence and on screen.
            clause = _DIARY_TIME.sub('', clause, count=1)
            clause = _PAST_STATE.sub(lambda m: m[0][:-1] + 'いた', clause)
            if related_context:
                clause = _CONTINUING_STATE.sub(lambda m: m[0][:-1] + 'いた', clause)
        plain = clause.removesuffix('です')
        body = _SELF.sub('', clause, count=1)
        # In 起きるのが遅くなった the subject is a nominalized event.
        # The whole predicate, not the bare particle が, determines this.
        if scene_reason and _ACTIVITY_TIMING.fullmatch(body) and source_context_allows_finite_hints(body):
            continue
        partner_wish = _CONVERSATION_WISH.fullmatch(body.removesuffix('です'))
        check = plain.rsplit('と話', 1)[0] if partner_wish else _REASON_FORMS.sub('', plain)
        if (not (_STATE_CLAUSE.fullmatch(clause) or linked_context and re.fullmatch(r'[一-鿿々ぁ-ゖァ-ヺー]{1,36}できた', body))
                or _OTHER_ACTOR.search(clause)
                or linked_context and re.match(r'[一-鿿々ァ-ヺー]{1,12}も', body)
                or any(not _IMPERSONAL.fullmatch(s) and not (linked_context and _OTHER_CIRCUMSTANCE.fullmatch(s))
                       and not (related_context and _TASK_STATE.fullmatch(s))
                       and not (situated_context and _ACTIVITY_STATE.fullmatch(s))
                       and not (scene_reason and _AVAILABLE_TIME.fullmatch(s))
                       for s in re.split('[はが]', body)[:-1])
                or re.search(r'とか|に聞い|と書い|が話し|が言っ|ようだった|間違|伝聞|と感じていた', body)
                or _past_forms(body, '') and not body.endswith(('ていた', 'でいた', 'ていました', 'でいました'))
                or _UNCERTAIN_CONTEXT.search(clause) or _NONACTUAL_TIME.search(clause)
                or _NONACTUAL_ACTION.search(clause) or re.search(r'と聞い|らしい|とのこと|そう(?:な|だ)|と言|仮定', clause)
                or not source_context_allows_finite_hints(check)):
            return None
    return (clauses[0] if len(parts) == 2 else '', text if stated_wish else clauses[-1], linked)


def _saved_context_parts(text):
    return (_context_parts(text) or _context_parts(text, linked_context=True)
            or _context_parts(text, linked_context=True, related_context=True, situated_context=True, scene_reason=True))


_COMPANION = (r'(?:新人|先輩|後輩|同僚|上司|部下|家族|子ども|子供|友人|友達|仲間|両親|親|父|母|兄|姉|弟|妹|'
              r'みんな|皆|メンバー|チーム)')
_SETTING = (
    rf'(?:(?:一人|ひとり|二人|ふたり|{_COMPANION}と(?:一緒|二人|ふたり))の|'
    rf'{_COMPANION}(?:と(?:一緒に)?|が)(?:いた|いる)|(?:時間|余裕|予定|先約|用事)が(?:ある|ない|あった|なかった))'
    r'(?:とき|時|日)|平日|休日|週末|休みの日|朝|昼|夜|午前(?:中)?|午後|夕方|早朝|昼休み|出勤前|仕事の後|仕事のあと|帰宅後|'
    r'(?:自宅|家|職場|会社|学校|チーム|部活|会議|家庭|実家|外出先|仕事|趣味)で')
_SCENE_REASON = re.compile(
    rf'(?P<setting>{_SETTING})'
    r'は[、，, ]*(?P<reason>[^。！？、，,\n]{2,52})(?P<join>から|ので)')
_SELF_REFERENCE = r'(?:自分|私|わたし|僕|ぼく|俺|おれ)'
_PERSONAL_WEIGHING = re.compile(
    r'(?P<choice>[一-鿿々ぁ-ゖァ-ヺー]{1,32}(?:る|う|く|す|む|つ|ない))'
    r'(?:(?:方|ほう)が(?:いい|良い)|べきだ|ことが大切だ|'
    rf'(?:の|こと)が{_SELF_REFERENCE}の(?:役目|役割|仕事|責任|務め)だ)と(?:思った|考えた|思いました|考えました)')


# A request, the writer's interpretation and the actual reply are three
# different facts. A prediction is allowed only as the writer's thought.
_WITH_WHOM = rf'(?:一人で|ひとりで|{_COMPANION}と(?:一緒に|二人で|ふたりで)?)'
_REQUEST = (rf'(?:(?:{_COMPANION}|店長|部長|先生|顧客|お客さん)(?:に|から)|{_WITH_WHOM})'
            r'(?:頼まれた|誘われた|依頼された|相談された|声をかけられた)')
_DECISION_SETTING = re.compile(
    rf'(?P<setting>{_SETTING}|(?:{_REQUEST}|{_WITH_WHOM}(?:いた|いる|出かけた|行った|働いた|作業した)|'
    r'(?P<state>[一-鿿々ぁ-ゖァ-ヺー]{2,36}た))(?:とき|時|日))は[、，, ]*'
    r'(?P<reason>[^。！？\n]{2,60}?)(?P<join>から|ので|)')
_NAMED_DEFERRAL = re.compile(
    rf'(?P<target>{_NAMED_CONTEXT}|(?:[一-鿿々ァ-ヺー]{{1,12}}の)?(?:片付け|手伝い|見守り|付き添い|引き継ぎ))'
    r'(?:については?|に対する|への|の)(?:返事|回答|返答)を(?:いったん|一旦|一度)?保留(?P<ending>した|しました)')


def _scene_action(action):
    actual = _SELF.sub('', action, count=1)
    if held := _NAMED_DEFERRAL.fullmatch(actual):
        if (_OTHER_ACTOR.search(action) or _NONACTUAL_TIME.search(actual)
                or _NONACTUAL_ACTION.search(actual) or not source_context_allows_finite_hints(action)):
            return None
        # The key is shared only to compare explicitly named tasks. A
        # deferral is neither an acceptance nor a refusal.
        base = actual[:held.start('ending')]
        return held['target'] + 'を引き受ける', None, (base + 'した', base + 'しました')
    return _context_action(action)


def _scene_reason(text, *, deliberation=False):
    """A written setting and a stated reason are different parts of a choice."""
    m = _SCENE_REASON.fullmatch(text)
    if deliberation and not m:
        m = _DECISION_SETTING.fullmatch(text)
        if m and m['state']:
            # A completed, impersonal state can establish a setting, e.g.
            # 時間に余裕があった日. Do not import a second motive or actor.
            state = _saved_context_parts(m['state'])
            if not state or state[0] or state[2]:
                return None
    if not m:
        return None
    # Validate only the actor's thought. Presence is not a statement
    # about how the other person felt, or why the writer acted.
    reason = m['reason']
    parsed = _saved_context_parts(reason + m['join'])
    if ((parsed and not parsed[0] and parsed[2] == bool(m['join']))
            or (deliberation and (_FORECAST.fullmatch(reason) or _CONSIDERED_OPTION.fullmatch(reason)))):
        return m['setting'] + 'は', reason, m['join']
    # A judgment can explain a separate, completed action. Its embedded
    # verb and someone else's presumed reaction cannot establish an event.
    if appraisal := _PERSONAL_WEIGHING.fullmatch(reason):
        # In 自分から動く, から marks the initiator, not a second explanation.
        # Strip only a first-person prefix for validation, retaining its exact wording.
        inner = re.sub(rf'^{_SELF_REFERENCE}(?:から|が|は|で)', '', appraisal['choice'], count=1)
        if (len(inner) < 2 or re.search('は|が|も|らしい|と言|なら|たら', inner) or _NONACTUAL_ACTION.search(inner)
                or _NONACTUAL_TIME.search(inner) or _UNCERTAIN_CONTEXT.search(inner)
                or not source_context_allows_finite_hints(inner)):
            return None
        return m['setting'] + 'は', reason, m['join']
    if re.fullmatch(r'(?:読書|運動|ゲーム|電話|勉強|散歩|買い物|食事|練習|料理)がしたかった', reason):
        return m['setting'] + 'は', reason, m['join']


def _context_separator(thought):
    return '、' if thought.endswith(('ので', 'から', 'たくて', 'なくて')) else '。'


# Compare participation only for a named event. Going to a venue is a
# different fact, and not declining an invitation is not an acceptance.
# Use the same key for comparison only. Both forms on screen retain the
# object, particle and verb the writer actually used.
_NAMED_EVENT = (
    r'(?:[一-鿿々ァ-ヺー]{1,12}の)?[一-鿿々ァ-ヺー]{0,12}'
    r'(?:会議|会合|研究会|読書会|講演会|懇親会|発表会|説明会|演奏会|交流会|食事会|飲み会|'
    r'勉強会|総会|打ち合わせ|打合せ|集まり|練習|稽古|研修|授業|講義|講座|'
    r'ミーティング|イベント|レッスン|セミナー|ワークショップ|部活|試合|式典|清掃)')
_TASK_NOUN = (r'(?:引き?継ぎ|申し送り|受け渡し|受け取り|申し込み|待ち合わせ|手続き|段取り|片付け|'
              r'打ち合わせ|送り迎え|帰り支度|買い出し|持ち帰り|移動|通勤|通学|通院|通所|帰省|受診|送迎)')
_ACTIVITY_STATE = re.compile(
    rf'(?:(?:{_NAMED_EVENT}|{_TASK_NOUN})(?:の(?:準備|支度|用意|段取り|予定|時間|開始時間|終了時間|こと))?|'
    r'(?:薬|お薬|飲み薬|常備薬|食材|水|日用品|材料|燃料|切符|電池|在庫|手持ち|残り|交通費|残金)(?:の(?:残り|在庫))?)')
_ROUTINE_RESULT = re.compile(
    rf'(?P<name>{_TASK_NOUN})(?:を)?(?P<ending>した|しました|しなかった|しませんでした)')
_NAMED_ACTIVITY = rf'(?:{_NAMED_EVENT}|[一-鿿々ァ-ヺー]{{1,12}}教室)'
_ATTENDANCE = re.compile(
    rf'{_NAMED_ACTIVITY}に(?P<verb>参加|出席)し(?P<ending>た|ました|なかった|ませんでした)')
_ACTIVITY_VISIT = re.compile(
    rf'(?P<name>{_NAMED_ACTIVITY})'
    r'(?:(?P<visit>[にへ]行(?:った|きました))|を休(?:んだ|みました)|を欠席(?:した|しました))')
_EVENT_ACTION = re.compile(
    rf'(?P<name>{_NAMED_EVENT})(?P<case>には?|を|は|への参加を)'
    r'(?P<verb>参加|出席|欠席|出|休|見送)(?P<ending>した|しました|しなかった|しませんでした|'
    r'た|ました|なかった|ませんでした|んだ|みました|った|りました)')
_DESTINATION = re.compile(
    rf'(?P<name>{_NAMED_CONTEXT})(?P<case>に|へ|まで)(?:は)?(?P<verb>行|帰)'
    r'(?P<ending>った|きました|かなかった|きませんでした|りました|らなかった|りませんでした)')
_ROUTINE = re.compile(
    rf'(?P<name>(?:{_NAMED_CONTEXT}に)?(?:連絡|電話|相談|報告|返信)|'
    r'(?:散歩|読書|勉強|運動|練習|買い物|料理|掃除|洗濯|外食|テニス|サッカー|ヨガ|筋トレ|ランニング))'
    r'を?(?P<ending>した|しました|しなかった|しませんでした)')


def _parallel_action(action):
    """Only group complete finite forms with exactly the same written target."""
    actual = _SELF.sub('', action, count=1)
    if (_OTHER_ACTOR.search(actual) or _NONACTUAL_ACTION.search(actual) or _NONACTUAL_TIME.search(actual)
            or _UNCERTAIN_CONTEXT.search(actual) or not source_context_allows_finite_hints(action)):
        return None

    def read(match, key, affirmative, negative=(), *, attending=True):
        ending = match['ending']
        if ending not in (*affirmative, *negative):
            return None
        forms = affirmative if ending in affirmative else negative
        base = actual[:match.start('ending')]
        return key, (ending in affirmative) == attending, tuple(base + form for form in forms)

    did, did_not = ('した', 'しました'), ('しなかった', 'しませんでした')
    if event := _EVENT_ACTION.fullmatch(actual):
        key = event['name'] + 'に参加する'
        case, verb = event['case'], event['verb']
        if case in ('に', 'には', 'は') and verb in ('参加', '出席', '出'):
            if verb == '出':
                return read(event, key, ('た', 'ました'), ('なかった', 'ませんでした'))
            return read(event, key, did, did_not)
        if case in ('を', 'は') and verb == '休':
            return read(event, key, ('んだ', 'みました'), attending=False)
        if case in ('を', 'は', 'に', 'には') and verb == '欠席':
            return read(event, key, did, attending=False)
        if case == 'への参加を' and verb == '見送':
            return read(event, key, ('った', 'りました'), attending=False)
    if move := _DESTINATION.fullmatch(actual):
        if move['verb'] == '行':
            return read(move, move['name'] + 'に行く', ('った', 'きました'), ('かなかった', 'きませんでした'))
        return read(move, move['name'] + 'に帰る', ('った', 'りました'), ('らなかった', 'りませんでした'))
    if task := _ROUTINE.fullmatch(actual):
        return read(task, task['name'] + 'する', did, did_not)


_OTHER_DIARY_ACTION = re.compile(
    rf'(?P<target>{_NAMED_CONTEXT}を)(?P<send>出した|出しました|出さなかった|出しませんでした)|'
    rf'(?P<destination>{_NAMED_EVENT}(?:に|へ))(?P<go>行った|行きました|行かなかった|行きませんでした)|'
    r'(?P<rest>休憩|昼寝|仮眠)(?P<did>した|しました|しなかった|しませんでした)')


def _other_diary_action(action):
    actual = _SELF.sub('', action, count=1)
    m = _OTHER_DIARY_ACTION.fullmatch(actual)
    if (not m or _OTHER_ACTOR.search(actual) or _NONACTUAL_ACTION.search(actual) or _NONACTUAL_TIME.search(actual)
            or _UNCERTAIN_CONTEXT.search(actual) or not source_context_allows_finite_hints(action)):
        return None
    # Compare the same written object or destination. Going somewhere
    # cannot attest participation, and 出した cannot attest receipt.
    if m['send']:
        target, lemma = m['target'], '出す'
        forms = ('出した', '出しました') if m['send'] in ('出した', '出しました') else ('出さなかった', '出しませんでした')
    elif m['go']:
        target, lemma = m['destination'], '行く'
        forms = ('行った', '行きました') if m['go'] in ('行った', '行きました') else ('行かなかった', '行きませんでした')
    else:
        target, lemma = m['rest'], 'する'
        forms = ('した', 'しました') if m['did'] in ('した', 'しました') else ('しなかった', 'しませんでした')
    return target + lemma, not forms[0].endswith('なかった'), tuple(target + form for form in forms)


_REPLY_FORM = re.compile(
    r'(?P<task>(?:[一-鿿々ァ-ヺー]{1,12}の)?[一-鿿々ァ-ヺー]{0,10}(?:依頼|当番|係|役目|仕事|作業|担当|役員|出勤|残業)を)'
    r'(?:(?P<short>引受け(?:た|ました))|(?P<polite>お引き受け|お断り)(?:した|しました))')


def _reply_form(action):
    # The same explicit acceptance/refusal in another register. No
    # implication from a non-refusal, a proposed reply, or an invitation.
    actual = _SELF.sub('', action, count=1)
    m = _REPLY_FORM.fullmatch(actual)
    if (not m or _OTHER_ACTOR.search(actual) or _NONACTUAL_ACTION.search(actual)
            or _NONACTUAL_TIME.search(actual) or not source_context_allows_finite_hints(action)):
        return None
    if m['short']:
        forms = '引受けた', '引受けました'
    else:
        forms = m['polite'] + 'した', m['polite'] + 'しました'
    return m['task'] + '引き受ける', m['polite'] != 'お断り', tuple(m['task'] + form for form in forms)


_HELP_REPLY = re.compile(
    rf'(?P<object>(?:(?:{_NAMED_CONTEXT}|引っ越し|片付け|買い出し|引き継ぎ)の)?'
    r'(?:お?手伝い|付き添い|手助け|見守り|送り迎え|留守番|店番|役割|当番|引き継ぎ|買い出し|片付け)を)'
    r'(?P<ending>引き受けた|引き受けました|断った|断りました)')
_CARRY_OBJECT = re.compile(
    rf'(?P<object>{_NAMED_CONTEXT}を)(?P<verb>持って|連れて)(?P<direction>行|い|帰)'
    r'(?P<ending>った|きました|かなかった|きませんでした|りました|らなかった|りませんでした)')
_TRANSIT = re.compile(
    r'(?P<object>(?:[一-鿿々ァ-ヺー]{1,10}の)?(?:バス|電車|地下鉄|新幹線|飛行機|船|タクシー|自転車)に)'
    r'(?P<ending>乗った|乗りました|乗らなかった|乗りませんでした)')


def _complete_object_action(action):
    """Keep both the object and the whole compound verb on each branch."""
    text = _SELF.sub('', action, count=1)
    if (_OTHER_ACTOR.search(text) or _NONACTUAL_ACTION.search(text) or _NONACTUAL_TIME.search(text)
            or _UNCERTAIN_CONTEXT.search(text) or not source_context_allows_finite_hints(text)):
        return None
    if reply := _HELP_REPLY.fullmatch(text):
        yes = reply['ending'].startswith('引き受け')
        endings = ('引き受けた', '引き受けました') if yes else ('断った', '断りました')
        return reply['object'] + '引き受ける', yes, tuple(reply['object'] + e for e in endings)
    if ride := _TRANSIT.fullmatch(text):
        yes = ride['ending'] in ('乗った', '乗りました')
        endings = ('乗った', '乗りました') if yes else ('乗らなかった', '乗りませんでした')
        return ride['object'] + '乗る', yes, tuple(ride['object'] + e for e in endings)
    if moved := _CARRY_OBJECT.fullmatch(text):
        if moved['direction'] == '帰':
            base, did, did_not = '帰る', ('った', 'りました'), ('らなかった', 'りませんでした')
        else:
            base, did, did_not = '行く', ('った', 'きました'), ('かなかった', 'きませんでした')
        if moved['ending'] not in (*did, *did_not):
            return None
        yes = moved['ending'] in did
        forms = tuple(text[:moved.start('ending')] + e for e in (did if yes else did_not))
        return moved['object'] + moved['verb'] + base, yes, forms


def _context_action(action, topic=None, *, linked_context=True, related_context=True, situated_context=True,
                    scene_reason=True):
    original = _written_context_action(action)
    if original and (topic is None or topic == original[0]):
        return original
    parallel = _parallel_action(action)
    if parallel and (topic is None or topic == parallel[0]):
        return parallel
    if linked_context and (other := _other_diary_action(action)) and (topic is None or topic == other[0]):
        return other
    if related_context and (reply := _reply_form(action)) and (topic is None or topic == reply[0]):
        return reply
    if situated_context and (m := _ROUTINE_RESULT.fullmatch(_SELF.sub('', action, count=1))):
        # Preserve the writer's optional particle. Do not treat an intention
        # to go somewhere as evidence that the activity took place.
        title = m['name'] + ('する' if m['name'] in ('移動', '通勤', '通学', '通院', '通所', '帰省', '受診', '送迎') else 'をする')
        if (topic is None or topic == title) and source_context_allows_finite_hints(action):
            positive = m['ending'] in ('した', 'しました')
            endings = ('した', 'しました') if positive else ('しなかった', 'しませんでした')
            return title, positive, tuple(m[0][:m.start('ending')] + e for e in endings)
    if scene_reason and (complete := _complete_object_action(action)) and (topic is None or topic == complete[0]):
        return complete


def _written_context_action(action):
    if found := _daily_action(action):
        return found
    # Some predicates do not require an object (e.g. 帰った / 帰らなかった).
    actual = _SELF.sub('', action, count=1)
    if (not source_context_allows_finite_hints(action) or _NONACTUAL_TIME.search(actual)
            or _OTHER_ACTOR.search(actual) or _NONACTUAL_ACTION.search(actual)):
        return None
    if match := _DIARY_SURU.fullmatch(actual):
        activity, form = match.groups()
        positive = form in ('した', 'しました')
        suffix = ('した', 'しました') if positive else ('しなかった', 'しませんでした')
        return activity + 'する', positive, tuple(activity + f for f in suffix)
    modifier = re.match(r'(?:早く|早めに|ゆっくり|一人で|ひとりで)?', actual)[0]
    if _past_forms(action, '') and (reading := _appraised_predicate(actual[len(modifier):])):
        lemma, forms = reading
        return modifier + lemma, not forms[0].endswith('なかった'), tuple(modifier + f for f in forms)


# A short reply can omit its object only after a single, completed
# request in the same entry. Never borrow a task from the other record.
_REQUEST_EDGE = '頼まれたことと返事'
_REQUEST_TARGET = (rf'(?:[一-鿿々ァ-ヺー]{{1,14}}'
                   rf'|子ども|こども|お迎え|送り迎え|買い物|買い出し|片づけ|片付け|引っ越し|引越し|{_TASK_NOUN}|お?手伝い|見守り|付き添い|後片付け'
                   r'|[一-鿿々]{1,8}(?:卸し|直し|渡し|出し|取り|付け))')
_REQUEST_EVENT = re.compile(
    rf'(?P<event>(?:(?:仕事|職場|会社|学校|家庭|家|私生活|プライベート)では?[、，, ]*)?'
    rf'(?:(?:(?:職場|会社|学校|近所|部活|チーム)の)?(?:{_COMPANION}|店長|部長|課長|先生|顧客|お客さん)(?:から|に))?'
    rf'(?P<target>{_REQUEST_TARGET}(?:の{_REQUEST_TARGET})?)を'
    r'(?:頼まれ|依頼され)(?:た|ました))')
_RESPONSE_FORMS = (
    ('引き受けた', '引き受けました'), ('断った', '断りました'),
    ('お断りした', 'お断りしました'), ('お引き受けした', 'お引き受けしました'),
    ('予定を確認してから返事をしたいと伝えた', '予定を確認してから返事をしたいと伝えました'),
    ('予定を確認したいと伝えた', '予定を確認したいと伝えました'),
)
_HELD_RESPONSE = re.compile(r'(?:返事|回答|返答)を(?:いったん|一旦|一度)?保留(?:した|しました)')


@dataclass(frozen=True, slots=True)
class _RequestReply:
    event: str
    target: str
    thought: str
    link: str
    forms: tuple[str, str]
    modifier: str
    prior: str = ''
    considered: str = ''
    earlier: str = ''
    grounds: tuple[str, ...] = ()
    extended: bool = False


# A book, a route or a task can be the object of a feeling. Do not
# generalize this to arbitrary nouns before が: it could be someone
# else's name and their experience rather than the writer's.
_REQUEST_CIRCUMSTANCE = re.compile(
    r'(?:(?:(?:暗い|狭い|遠い|慣れない|知らない)?(?:道|夜道|道順|場所|会場|道のり)|'
    r'本|読書|音楽|料理|運転|撮影|掃除|旅行|勉強|スポーツ|英語|数字|計算|'
    r'(?:(?:人前|みんなの前|大勢の前|舞台|会議)で)?'
    r'(?:話す|歌う|発表する|説明する|進行する|運転する|教える|演奏する)(?:の|こと))'
    r'が(?:(?:好き|苦手|心配|楽しみ|不安|負担)(?:だった|でした)|(?:怖|こわ|難し|楽し)かった(?:です)?)|'
    r'(?:必要な|自分の|手元に)?(?:機材|道具|材料|設備|資格|資金|経験|車|免許|切符|チケット|資料)'
    r'が(?:あった|なかった|足りなかった|ありました|ありませんでした))')


# A role-based thought is the writer's stated reason for this response.
# It neither establishes a duty nor establishes what the requester expects.
# Keep the full judgment including its evidential ending in both branches.
_RESPONSE_ROLE = r'(?:部下|先輩|後輩|同僚|担当者|責任者|リーダー|上司|新人|親|長男|長女)'
_RESPONSE_DUTY = r'(?:役目|役割|責任|仕事|務め)'
_RESPONSE_ACT = r'(?:応じる|引き受ける|手伝う|協力する|やる|対応する|応える)'
_RESPONSE_THOUGHT = re.compile(
    rf'(?:(?:{_RESPONSE_ROLE}(?:なら|だから|として|なので)(?:自分が)?(?:すぐに?|まず)?'
    rf'(?:{_RESPONSE_ACT}(?:べきだ|ものだ|のが当然だ)|断れない|応えたい)|'
    rf'(?:{_SELF_REFERENCE}が)?{_RESPONSE_ACT}(?:べきだ|(?:こと|の)が{_SELF_REFERENCE}の{_RESPONSE_DUTY}だ)|'
    rf'{_SELF_REFERENCE}の{_RESPONSE_DUTY}だ|'
    rf'(?:{_RESPONSE_ROLE}|先生|店長|課長|部長)の(?:頼み|お願い|依頼)は断れない|'
    rf'(?:今の)?{_SELF_REFERENCE}なら(?:できる|やれる)|(?:いい|良い|よい)経験になる)'
    r'と(?:思った|考えた|感じた)|'
    r'(?:以前|前|ずっと前)から(?:その仕事に)?興味があった|'
    r'自分から(?:一度)?(?:やって|挑戦して|引き受けて)みたかった)')


# 「友人に誘われた」 does not name an activity. Keep the inviter and
# activity in separate slots, and do not borrow either from another entry.
_INVITATION_EDGE = '誘われたときの選択'
_INVITER = (
    r'(?:(?:職場|会社|学校|大学|高校|中学|近所|部活|チーム|昔|地元|学生時代)の)?'
    rf'(?:{_COMPANION}|同級生|友だち|親友|先生|上の子|下の子|夫|妻|パートナー|恋人|いとこ|知人)')
_INVITED_ACTIVITY = (
    r'(?:(?:朝|昼|夜|休日|週末|明日|今度|仕事帰り|仕事の後|会社帰り|近所|日帰り)の)?'
    rf'(?:{_NAMED_EVENT}|{_TASK_NOUN}|夕食|夕飯|食事|朝食|昼食|ご飯|ごはん|晩ご飯|晩ごはん|ランチ|ディナー|'
    r'お茶|カフェ|飲み|お酒|映画|映画館|ライブ|コンサート|観劇|美術館|展覧会|旅行|温泉|ドライブ|'
    r'散歩|散策|登山|山登り|ハイキング|釣り|キャンプ|海|海水浴|プール|公園|買い物|運動|テニス|カラオケ|バーベキュー|'
    r'食事会|歓迎会|送別会|忘年会|新年会|同窓会|誕生日会|花見|お花見|パーティー|結婚式|二次会|遊び)')
_INVITATION_EVENT = re.compile(
    rf'(?:(?P<inviter>{_INVITER})(?P<particle>から|に))?(?P<target>{_INVITED_ACTIVITY})'
    r'(?:(?:に|へ)誘われ(?:た|ました)|(?P<offer>のお?誘いが(?:あった|ありました)))')
_INVITATION_SCHEDULE = re.compile(
    r'(?:(?:翌朝|翌日|次の日|次の朝|翌日の朝|明日|明日の朝|朝)(?:は|が|も)[、，, ]*'
    r'(?:(?:仕事|出勤|始業|出発|授業|集合|起床)が)?(?:早かった|早い|早番だった|仕事だった|出勤だった|'
    r'授業だった|試験だった|出張だった|仕事があった|用事があった|予定があった|休みだった)|'
    r'(?:仕事|予定|用事|先約|日程|約束)が(?:重なった|入った|合った)|'
    r'(?:帰りが遅くなる|遅くなる|終電を逃す)のが(?:不安|心配)だった|'
    r'必要な(?:物|もの|食材|日用品)が(?:あった|足りなかった)|'
    r'(?:久しぶりに|ゆっくり)?会って話したかった)')
# Keep assent, an answer about going, and actually attending distinct.
# Inflect only the final verb of a complete personal statement.
_INVITATION_REPLY = re.compile(
    r'(?:(?:その)?お?誘いを)?(?:断った|断りました|お断りした|お断りしました|見送った|見送りました)|'
    r'(?:(?:その)?お?誘いに)?応じ(?:た|ました)|'
    r'(?:行く|参加する|出席する|行かない|参加しない|欠席する)と'
    r'(?:返事を?し|返信し|答え|伝え)(?:た|ました)|'
    r'(?:一緒に)?(?:行った|行きました|行かなかった|行きませんでした)|参加した|参加しました|'
    r'参加しなかった|参加しませんでした|欠席した|欠席しました|出席した|出席しました')
_INVITATION_ENDINGS = (
    ('断った', '断りました'), ('見送った', '見送りました'), ('行った', '行きました'),
    ('行かなかった', '行きませんでした'), ('しなかった', 'しませんでした'), ('た', 'ました'))


def _invitation_forms(text, target):
    reply = text.removeprefix(target + 'の')
    if reply != text and not reply.startswith(('誘い', 'お誘い')):
        return None
    # Repeating the destination or activity is allowed only for that
    # invitation. 「行くと返事した」 never authorizes 「行った」.
    if not (_INVITATION_REPLY.fullmatch(reply)
            or re.fullmatch(rf'{re.escape(target)}(?:(?:に|へ|を(?:見|観|聞き)に)'
                            r'(?:行った|行きました|行かなかった|行きませんでした)|'
                            r'に(?:参加|出席)(?:した|しました|しなかった|しませんでした)|'
                            r'を欠席(?:した|しました))', text)):
        return None
    for forms in _INVITATION_ENDINGS:
        # Every polite past form also ends in た. Match ました first.
        for ending in reversed(forms):
            if text.endswith(ending):
                return tuple(text[:-len(ending)] + form for form in forms)


def _invitation_choice(forms):
    # A repeated object or politeness alone does not change the decision.
    # Retain reported speech, including its polarity, apart from attendance.
    verb = re.sub(r'^(?:.+の|その)?お?誘い(?:を|に)', '', forms[0])
    verb = re.sub(r'と(?:返事を?し|返信し|伝え)た$', 'と答えた', verb)
    return '断った' if verb == 'お断りした' else verb


def _schedule_basis(reason):
    """Only a stated earlier commitment or an explicitly *next* morning.

    Keep the actual clause for display. A bare appointment, a work shift,
    a different actor or a different day cannot stand in for either one.
    """
    if re.fullmatch(r'(?:先約が(?:あった|入っていた)|'
                    r'(?:先に|すでに|既に|前から|以前から)(?:予定|約束)が(?:入っていた|あった)|'
                    r'(?:予定|約束)が(?:先に|すでに|既に|前から|以前から)入っていた)', reason):
        return '先に入っていた予定'
    if re.fullmatch(r'(?:翌朝|翌日の朝|次の朝|次の日の朝|(?:翌日|次の日)は[、，, ]*朝)'
                    r'(?:が|は)早(?:い|かった)', reason):
        return '翌朝が早いこと'
    return None


def _reply_ground(text):
    if re.fullmatch(r'(?:少し|すでに|もう)?疲れていた', text):
        return text + 'こと'
    return _schedule_basis(text)


def _joint_reply_reasons(text):
    """Keep a preceding wish out of the grounds for the final answer."""
    clauses = _CONCESSION.split(text)
    if len(clauses) > 2:
        return None
    wish = clauses[0] if len(clauses) == 2 else ''
    if len(clauses) == 2 and not re.fullmatch(
            r'(?:本当は|ほんとは)?(?:行き|見|会い|話し|参加し|出席し|手伝い|引き受け)たかった', wish):
        return None
    reason = clauses[-1].lstrip('、，, ') if wish else text
    if parsed := _linked_reply_grounds(reason, changed=False):
        return wish, reason, *parsed


def _reply_contrast(text, *, invitation):
    # A wish, a schedule and a role-based thought can each occur on
    # either side of an explicit contrast. Validate each in full: never
    # discard an unknown subject or an extra claim before the last reason.
    separator = _NEXT_THOUGHT if _NEXT_THOUGHT.search(text) else _CONCESSION
    clauses = [part.lstrip('、，, ') for part in separator.split(text)]
    if len(clauses) != 2 or clauses[0] == clauses[1]:
        return None
    specific = _INVITATION_SCHEDULE if invitation else _RESPONSE_THOUGHT
    for clause in clauses:
        if specific.fullmatch(clause) or _REQUEST_CIRCUMSTANCE.fullmatch(clause) or _schedule_basis(clause):
            continue
        if not clause or _saved_context_parts(clause) != ('', clause, False):
            return None
    return clauses


# A completed first reply is neither a wish nor a reason. Keep a
# subsequent change of plans separate, and only connect it to the last
# reply when the writer supplies the causal link.
_CHANGED_PLANS = re.compile(
    r'(?:いったん|一旦|最初は|初めは|一度)?[、，, ]*'
    r'(?P<reply>断った|断りました|(?:引き受け|誘いに応じ|(?:行く|行かない)と返事を?し|返事を保留し)(?:た|ました))'
    r'(?:(?:けれども?|けど|が)[、，, ]*(?:(?:その後|あとで|後で|そのあと)[、，, ]*)?'
    r'|。(?:その後|あとで|後で|そのあと|でも)[、，, ]*)'
    r'(?P<reason>[^。]+)(?:ので|から)')
_PLAN_CHANGE = re.compile(
    r'(?:予定|時間)が空いた|(?:先約|予定|用事)がなくなった|'
    r'(?:別の予定|急用|用事|仕事|予定)が(?:入った|できた)|予定が変わった')


# Conjunctive inflections are permitted only inside an explicitly linked
# reason. Keep the original span intact for the actual evidence and chart.
_REASON_INFLECTIONS = (
    ('あって', 'あった'), ('なくて', 'なかった'), ('なくなって', 'なくなった'),
    ('入って', '入った'), ('空いて', '空いた'), ('できて', 'できた'),
    ('変わって', '変わった'), ('いて', 'いた'), ('おり', 'いた'),
    ('早くて', '早い'), ('早く', '早い'), ('悪くて', '悪かった'), ('たくて', 'たかった'),
)
_REPLY_DESIRE = re.compile(r'(?:久しぶりに|ゆっくり)?(?:会い|話し|行き|参加し|手伝い)たかった')
_REPLY_STATE = re.compile(r'時間に余裕が(?:あった|なかった)|体調が悪かった|準備が終わっていなかった')
_REPLY_CLAUSE_BREAK = re.compile(
    r'(?<=[たい])し[、，, ]*|(?<=[てりく])[、，, ]+|(?<=て)(?!い|おり|[、，, ])')


def _linked_reply_grounds(reason, *, changed):
    """All predicates must belong to this writer and the same final reply."""
    if changed and _PLAN_CHANGE.fullmatch(reason):
        return (), False
    parts = _REPLY_CLAUSE_BREAK.split(reason)
    if len(parts) < 2:
        return None
    grounds = []
    change = ''
    # Earlier relation receipts admitted exactly two clauses joined by
    # し with a schedule or change of plans. Preserve their narrow scope.
    extended = len(parts) != 2 or not re.search(r'(?<=[たい])し', reason)
    has_schedule = False
    for index, part in enumerate(parts):
        if index:
            part = re.sub(r'^(先約|翌朝|翌日の朝|次の朝|次の日の朝|体調|準備|時間に余裕)も', r'\1が', part)
        if index < len(parts) - 1:
            for ending, past in _REASON_INFLECTIONS:
                if part.endswith(ending):
                    part = part[:-len(ending)] + past
                    break
        if _PLAN_CHANGE.fullmatch(part):
            if change:
                return None
            change = part
            extended |= not changed
            ground = part + 'こと'
        elif _REPLY_DESIRE.fullmatch(part) or _REPLY_STATE.fullmatch(part):
            extended |= not changed or bool(_REPLY_STATE.fullmatch(part))
            ground = part + 'こと'
        else:
            ground = _reply_ground(part)
            has_schedule |= bool(_schedule_basis(part))
        if not ground or ground in grounds:
            return None
        grounds.append(ground)
    if (changed and not change
            or '先に入っていた予定' in grounds and change.endswith(('空いた', 'なくなった'))
            or {'時間に余裕があったこと', '時間に余裕がなかったこと'}.issubset(grounds)):
        return None
    return tuple(grounds), extended or not (changed or has_schedule)


def _request_reply(context, action, *, invitation=False, allow_assent=False):
    request = (_INVITATION_EVENT if invitation else _REQUEST_EVENT).match(context)
    if not request or not source_context_allows_finite_hints(request[0]):
        return None
    target = request['target']
    tail = context[request.end():]
    if tail and not re.match(r'(?:。|(?:とき|時|日)は)', tail):
        return None
    thought = re.sub(r'^(?:。|(?:とき|時|日)は)[、，, ]*', '', tail)
    link = thought[-2:] if thought.endswith(('ので', 'から')) else ''
    prior = considered = earlier = ''
    grounds = ()
    extended = False
    if change := _CHANGED_PLANS.fullmatch(thought):
        earlier = re.sub('ました$', 'た', change['reply'].replace('断りました', '断った'))
        if (invitation and earlier == '引き受けた'
                or not invitation and earlier not in ('断った', '引き受けた', '返事を保留した')):
            return None
        thought = change['reason']
        parsed = _linked_reply_grounds(thought, changed=True)
        if not parsed:
            return None
        grounds, extended = parsed
    elif not invitation and link and (initial := _RECONSIDERED_REPLY.match(thought)):
        considered = initial['option']
        thought = thought[initial.end():]
        if len(thought) <= len(link):
            return None
    if thought and not earlier:
        # A thought alongside the reply is not automatically its motive.
        # A prediction never establishes the other person's response.
        reason = thought.removesuffix(link)
        # A degree of availability modifies the circumstance. Preserve
        # the original phrase, including 少し, in the explanation.
        check = re.sub(r'^(?:少し|ちょっと)(?=(?:時間|余裕)が)', '', thought)
        parts = _saved_context_parts(check)
        if link and not considered and (joint := _joint_reply_reasons(reason)):
            prior, reason, grounds, extended = joint
        elif invitation and link and parts and parts[0] and parts[2] and _CONCESSION.search(reason):
            # The first desire and the expressly stated final reason can
            # point in opposite directions. Keep only the latter causal.
            prior, reason = parts[:2]
        elif link and not considered and (pair := _reply_contrast(reason, invitation=invitation)):
            prior, reason = pair
        elif not ((parts and not parts[0] and parts[2] == bool(link))
                or _REQUEST_CIRCUMSTANCE.fullmatch(reason)
                or link and _schedule_basis(reason)
                or not invitation and link and _RESPONSE_THOUGHT.fullmatch(reason)
                or invitation and _INVITATION_SCHEDULE.fullmatch(reason)
                or _FORECAST.fullmatch(reason)
                or (not considered and _CONSIDERED_OPTION.fullmatch(reason))
                or (considered and _PERSONAL_RESERVATION.fullmatch(reason))):
            return None
        thought = reason
    text = _SELF.sub('', action, count=1)
    # A stated object must be the request's own target. A different
    # person, a second task, an intention or an imagined reply fails here.
    modifier = re.match(r'(?:その場で|すぐに|今回は)?', text)[0]
    text = text[len(modifier):]
    if invitation:
        # 友人に誘いがあった makes the friend the recipient. Only
        # 友人から...の誘いがあった names them as the inviter.
        if request['offer'] and request['particle'] == 'に':
            return None
        forms = _invitation_forms(text, target)
        if not forms and _HELD_RESPONSE.fullmatch(text):
            stem = re.sub(r'し(?:た|ました)$', '', text)
            forms = (stem + 'した', stem + 'しました')
        if forms:
            inviter = request['inviter']
            event = (inviter + 'から' if inviter else '') + target + 'に誘われた'
            return _RequestReply(event, target, thought, link, forms, modifier, prior,
                                 earlier=earlier, grounds=grounds, extended=extended)
        return None
    reply = re.sub(rf'^(?:{re.escape(target)}を|その依頼を|それを)', '', text)
    # 予定を確認したいと伝えた records a completed speech act, not
    # that the writer checked the schedule. Match the whole phrase.
    if reply != text and reply.startswith('予定'):
        return None
    forms = next((f for f in _RESPONSE_FORMS if reply in f), None)
    if not forms and allow_assent and re.fullmatch(r'(?:了承|承諾)し(?:た|ました)', reply):
        forms = (reply[:2] + 'した', reply[:2] + 'しました')
    if not forms:
        held = re.sub(rf'^{re.escape(target)}(?:については?|への|の)', '', text)
        if not _HELD_RESPONSE.fullmatch(held):
            return None
        stem = re.sub(r'し(?:た|ました)$', '', held)
        forms = (stem + 'した', stem + 'しました')
    return _RequestReply(request[0], target, thought, link, forms, modifier, prior,
                         considered=considered, earlier=earlier, grounds=grounds, extended=extended)


# Asking for help and receiving it are different events. Only the
# writer's own completed approach can supply either side of this pair.
_SUPPORT_EDGE = '進め方の違い'
_SUPPORT_ACTION = re.compile(
    rf'(?:(?:(?:{_INVITER}|相手|周り|周囲|担当者|店長|部長|課長)に)?'
    r'(?:相談を?し(?:た|ました)|(?:手伝い|お手伝い|協力|応援)を(?:頼(?:んだ|みました)|お願いし(?:た|ました))|'
    r'(?:助け|助言|協力|意見|アドバイス)を求め(?:た|ました))|'
    r'(?P<solo>一人で|ひとりで|自分で|自分一人で|自分ひとりで)'
    r'(?:(?:作業|準備|仕事|片付け)を)?(?:進め(?:た|ました)|や(?:った|りました)|'
    r'(?:決め|考え|調べ|片付け|終わらせ|対応し|作業し|解決し|準備し)(?:た|ました)))$')
_SUPPORT_SETTING = re.compile(rf'(?P<scene>(?:{_SETTING}|(?:私生活|プライベート|大学|勉強)で)は)[、，, ]*')
_SUPPORT_TASK = re.compile(
    rf'(?:{_ACTIVITY_STATE.pattern}|(?:資料|書類|報告書|企画書)の作成|引っ越しの準備)'
    r'(?:で|について)(?:迷った|困った|悩んだ)。')
_SUPPORT_CIRCUMSTANCE = re.compile(
    r'(?:まだ|少し|もう)?(?:時間|余裕|自信|経験|人手)が(?:あった|なかった|足りなかった)|'
    r'(?:助け|手助け|協力|人手|確認)が必要だった|責任が重かった|'
    r'(?:ミス|間違い|失敗|手戻り|納期|締め?切り?)が(?:不安|心配)だった|'
    r'(?:間違え|失敗し)たくなかった|(?:分からない|わからない)ことがあった|'
    r'(?:一人|ひとり|自分だけ)(?:では|じゃ|だと)(?:無理だ|間に合わない|難しい)'
    r'(?:かもしれない)?と(?:思った|考えた|感じた)|'
    r'(?:一人|ひとり|自分だけ)(?:では|じゃ|だと)間に合いそうになかった|'
    r'あまり(?:時間|余裕|時間に余裕)がなかった|'
    r'(?:時間|余裕|時間に余裕)があまりなかった|時間にあまり余裕がなかった')


def _support_separator(context):
    if _SUPPORT_SETTING.fullmatch(context) or _PURPOSE_RESULT.search(context):
        return '、'
    return _context_separator(context)


@dataclass(frozen=True, slots=True)
class _SupportStep:
    scene: str
    thought: str
    link: str
    forms: tuple[str, str]
    solo: bool
    background: str = ''


def _support_background(text):
    """A separately stated circumstance is not itself the reason for the action."""
    if _SUPPORT_CIRCUMSTANCE.fullmatch(text):
        return True
    parts = _saved_context_parts(text)
    return (parts and not parts[0] and not parts[2] and parts[1] == text
            and text.endswith(('があった', 'がなかった', 'が足りなかった', 'だった', 'たかった')))


def _support_step(context, action):
    text = _SELF.sub('', action, count=1)
    match = _SUPPORT_ACTION.fullmatch(text)
    if not match:
        return None
    for endings in (('頼んだ', '頼みました'), ('やった', 'やりました'), ('た', 'ました')):
        if text.endswith(endings):
            ending = endings[1] if text.endswith(endings[1]) else endings[0]
            forms = tuple(text[:-len(ending)] + e for e in endings)
            break
    else:
        return None
    # A scene is not a reason. Keep the two spans separate even when
    # the wish is the same on both occasions.
    solo = bool(match['solo'])
    if parts := _scene_reason(context, deliberation=True):
        return _SupportStep(*parts, forms, solo)
    task = _SUPPORT_TASK.match(context)
    place = _SUPPORT_SETTING.match(context)
    scene = task[0] if task else place['scene'] if place else ''
    clause = context[(task or place).end():] if scene else context
    if task and not source_context_allows_finite_hints(scene):
        return None
    if not clause:
        return _SupportStep(scene, '', '', forms, solo) if place else None
    background = ''
    if place and '。' in clause:
        # The first sentence retains the setting. Only an explicit final
        # reason/purpose leading to the recorded action can supply the arrow.
        background, _, clause = clause.partition('。')
        if (not _support_background(background) or '。' in clause
                or not (clause.endswith(('ので', 'から', 'たくて')) or _PURPOSE_RESULT.search(clause))):
            return None
    if _PURPOSE_RESULT.search(clause):
        goal = clause[:-3]
        if (not re.fullmatch(r'[一-鿿々ぁ-ゖァ-ヺー0-9０-９]{3,44}', goal)
                or re.search(r'は|が|とのこと|らしい|も(?:いる|する)', goal)
                or _OTHER_ACTOR.search(goal) or _NONACTUAL_ACTION.search(goal)
                or _UNCERTAIN_CONTEXT.search(goal) or not source_context_allows_finite_hints(goal)):
            return None
        return _SupportStep(scene, clause, clause[-3:], forms, solo, background)
    link = clause[-2:] if clause.endswith(('から', 'ので')) else ''
    reason = clause.removesuffix(link)
    if clause.endswith('たくて'):
        link = 'たくて'
    parsed = _saved_context_parts(clause)
    if not (_SUPPORT_CIRCUMSTANCE.fullmatch(reason)
            or parsed and not parsed[0] and parsed[2] == bool(link)):
        return None
    return _SupportStep(scene, reason, link, forms, solo, background)


_REPLY_EXPLANATION = re.compile(
    r'(?P<reply>[^、，,。]{2,48}?)(?:のは|理由は|。)[、，, ]*'
    r'(?P<why>[^。]+)から(?:だ|です)?')


def _reply_explanation(memo, *, invitation):
    """A complete reply followed by an explicit explanation in the same entry."""
    event = (_INVITATION_EVENT if invitation else _REQUEST_EVENT).match(memo)
    if not event or not memo[event.end():].startswith('。'):
        return None
    match = _REPLY_EXPLANATION.fullmatch(memo[event.end() + 1:].rstrip('。．.'))
    if not match:
        return None
    # Keep the original order for both evidence and display. Only the
    # comparison parser receives the same logical pair as AからB.
    context = event[0] + '。' + match['why'] + 'から'
    action = _SELF.sub('', match['reply'], count=1)
    reply = _request_reply(context, action, invitation=invitation)
    if (not reply or reply.prior or reply.earlier or reply.considered
            or not reply.link or not reply.thought):
        return None
    return context, action


def _context_choice(record, roots, thoughts, events, memo_events, *, invitation=False, support=False,
                    request_deliberation=False, reply_chain=False, reply_explanation=False):
    from .semantic_admission import _semantic_qualification_spans

    first, last = roots[0], roots[-1]
    number = first['field']
    memo = first['quote']
    spans = _semantic_qualification_spans(memo)
    if not spans or ''.join(spans) != memo or len(spans) > 3:
        return None
    if invitation and not any((number, quote.strip(_STOPS)) in memo_events for quote in (memo, spans[0])):
        # A wish can describe wanting to see someone, never the invitation itself.
        return None
    if len(roots) == 2:
        context, action = memo.strip(_STOPS), last['quote'].rstrip('。．.')
        if (last['field'], action) not in events:
            return None
        selected = thoughts
    elif reply_explanation and not support and (explained := _reply_explanation(memo, invitation=invitation)):
        # The event and the completed answer both need a recorded owner.
        # A separate wish cannot establish the action that preceded it.
        if ((number, memo.strip(_STOPS)) not in memo_events
                and not all((number, span.strip(_STOPS)) in memo_events for span in spans[:2])):
            return None
        context, action = explained
        selected = thoughts
    else:
        # Either a separately written reply or an explicit causal
        # connective must delimit the final recorded action.
        start = 0 if support else (_INVITATION_EVENT if invitation else _REQUEST_EVENT).match(memo).end()
        # 前から見たかったので contains a temporal から. Only the
        # final connective can introduce one of the invitation replies.
        prefix = r'.+' if invitation or support else r'.+?'
        links = r'(?:ので|から|たくて|ために|ように)' if support else r'(?:ので|から)'
        split = re.fullmatch('(' + prefix + links + r')[、，, ]*([^。]{2,48})', memo[start:].rstrip('。．.'))
        if split:
            context, action = memo[:start] + split[1], split[2]
        elif support and len(spans) == 1 and (place := _SUPPORT_SETTING.match(memo)):
            context, action = place['scene'], memo[place.end():].rstrip('。．.')
        elif len(spans) >= 2:
            context, action = ''.join(spans[:-1]).rstrip('。'), spans[-1].rstrip('。')
        else:
            return None
        selected = memo_events
    # A plan can select the event and the separate recorded answer,
    # omitting only the complete reason between them. The original memo
    # must then parse in full, with no disputed source or missing action.
    recover_reason = False
    # The complete, contiguous original field is the evidence even
    # when the two sentences were selected independently.
    if ((number, memo.strip(_STOPS)) not in selected
            and ((number, spans[-1].strip(_STOPS)) not in selected
                 or not all((number, s.strip(_STOPS)) in thoughts for s in spans[:-1]))):
        # A planner may cite the setting with the action, then cite the
        # desire separately. Only a recorded setting plus the complete
        # remainder of this same field recovers the original pair.
        recover_reason = (reply_chain and not support and len(roots) == len(spans) == 2
                          and (number, spans[0].strip(_STOPS)) in memo_events
                          and spans[-1].endswith(('ので', 'から')))
        if not recover_reason and not (support and len(roots) == 2 and len(spans) == 1
                and (place := _SUPPORT_SETTING.match(context))
                and (number, place['scene']) in memo_events
                and (number, context[place.end():]) in thoughts):
            return None
    if support:
        step = _support_step(context, action)
        if not step or (step.scene.endswith('。') and not any(
                (number, q.strip(_STOPS)) in memo_events for q in (memo, spans[0]))):
            return None
        return WrittenChoice(record, tuple(roots), context, action, step.forms, 'support_context',
                             paired_topic=_SUPPORT_EDGE)
    reply = _request_reply(context, action, invitation=invitation)
    if (not reply or (reply.extended and not reply_chain)
            or recover_reason and not reply.grounds):
        return None
    # Both replies and the change between them must come from a recorded
    # event. A separate wish or a contemplated answer is insufficient.
    if (reply.earlier and (number, memo.strip(_STOPS)) not in memo_events
            and not all((number, q.strip(_STOPS)) in memo_events for q in spans)):
        return None
    if reply.considered and (not request_deliberation or not any(
            (number, q.strip(_STOPS)) in memo_events for q in (memo, spans[0]))):
        return None
    forms = (_invitation_choice(reply.forms),) if invitation else reply.forms
    return WrittenChoice(record, tuple(roots), context, action, forms,
                         'invitation_context' if invitation else 'request_context', paired_topic=reply.target)


def _recorded_context(record, fields, thoughts, events, memo_events, *, linked_context=False, related_context=False,
                      situated_context=False, scene_reason=False, deliberation=False, request_context=False,
                      invitation_context=False, support_context=False, request_deliberation=False, reply_chain=False,
                      reply_explanation=False, reply_purpose=False, reply_difference=False, sequence_only=False, option_only=False):
    """Only complete first-person source fields. No inference from the question or category."""
    if 'memo' not in fields:
        return None
    roots = []
    for path in ('memo', 'memo_action'):
        if path not in fields:
            continue
        field, original = fields[path]
        text = original.strip()
        if (field['source_role'] not in ('ORIGINAL_INPUT', 'USER_DEEP_INSIGHT_ANSWER')
                or not field.get('fragment_is_complete_field', True)
                or field['text'].strip() != text or not 1 <= len(text) <= 120):
            return None
        roots.append(dict(field=field['field'], quote=text))
    if option_only:
        from .activity_options import recorded_option
        return recorded_option(record, roots, thoughts, events, memo_events)
    if sequence_only:
        from .reply_sequence import recorded_sequence
        return recorded_sequence(record, roots, events, memo_events)
    if reply_purpose and _REQUEST_EVENT.match(roots[0]['quote']):
        from .reply_purpose import recorded_purpose
        if choice := recorded_purpose(record, roots, thoughts, events, memo_events, contrast=reply_difference):
            return choice
    if support_context and _SUPPORT_ACTION.search(roots[-1]['quote'].rstrip('。．.')):
        if choice := _context_choice(record, roots, thoughts, events, memo_events, support=True):
            return choice
    if invitation_context and _INVITATION_EVENT.match(roots[0]['quote']):
        if choice := _context_choice(record, roots, thoughts, events, memo_events, invitation=True,
                                    reply_chain=reply_chain, reply_explanation=reply_explanation):
            return choice
    if request_context and _REQUEST_EVENT.match(roots[0]['quote']):
        return _context_choice(record, roots, thoughts, events, memo_events,
                               request_deliberation=request_deliberation, reply_chain=reply_chain,
                               reply_explanation=reply_explanation)
    first, last = roots[0], roots[-1]
    written = first['quote'].rstrip('。．.')
    bridge = _NEXT_THOUGHT.search(written) if linked_context else None
    if bridge:
        # The action itself still needs RECORDED.
        number = first['field']
        first_sentence = written[:bridge.start()]
        second_sentence = written[bridge.start()+1:].lstrip()
        # The planner sometimes selects just the second sentence and the
        # action. Read the omitted concession only from this complete original
        # field, subject to both clause checks below. A dispute anywhere in
        # that field has already removed it from thoughts and memo_events.
        marked = second_sentence.rstrip('、，, ')
        chosen = (number, marked) in (thoughts if len(roots) == 2 else memo_events)
        split = chosen and (number, first_sentence) in thoughts
        if len(roots) == 2:
            context, action = written.rstrip('、，, '), last['quote'].rstrip('。．.')
            if (not chosen and (number, context) not in thoughts or (last['field'], action) not in events
                    or not context.endswith(('ので', 'から')) and written != context):
                return None
        else:
            if not chosen and (number, written) not in events:
                return None
            separated = re.fullmatch(r'(.{2,77}(?:ので|から))[、，, ]*(.{2,48})', written)
            if not separated or separated.end(1) <= bridge.end():
                return None
            context, action = separated.groups()
        if split:
            roots[:1] = [dict(field=number, quote=first_sentence + '。'),
                         dict(field=number, quote=first['quote'][bridge.start()+1:].lstrip())]
    elif len(roots) == 2:
        context, action = written.rstrip('、，, '), last['quote'].rstrip('。．.')
        if ((first['field'], context) not in thoughts or (last['field'], action) not in events
                or not context.endswith(('ので', 'から')) and written != context
                and not (situated_context and context.endswith(('なくて', 'たくて')))):
            return None
    else:
        # Two independent clauses separated by a full stop, or a complete
        # contrasting clause ending in から/ので with an actual past action.
        whole = (first['field'], written) in events
        separate = re.fullmatch(r'([^。]{2,78})。 *([^。]{2,48})', written)
        if separate:
            context, action = separate.groups()
            if context.endswith(('ので', 'から')):
                return None
            if not whole:
                if ((first['field'], context) not in thoughts or (first['field'], action) not in memo_events):
                    return None
                roots = [dict(field=first['field'], quote=written[:separate.end(1)+1]),
                         dict(field=first['field'], quote=first['quote'][separate.start(2):])]
        else:
            linked = re.fullmatch(r'(.{2,76}(?:ので|から))[、，, ]*(.{2,48})', written)
            if situated_context and whole and not linked:
                linked = re.fullmatch(r'(.{2,76}(?:なくて|たくて))[、，,] *(.{2,48})', written)
            if not (whole and linked and (_CONCESSION.search(linked[1]) or _parallel_action(linked[2])
                                          or scene_reason and _scene_reason(linked[1], deliberation=deliberation))):
                return None
            context, action = linked.groups()
    setting = scene_reason and _scene_reason(context, deliberation=deliberation)
    if not setting and not _context_parts(context, linked_context=linked_context, related_context=related_context,
                                           situated_context=situated_context, scene_reason=scene_reason):
        return None
    read = (_scene_action(action) if setting and deliberation else
            _context_action(action, linked_context=linked_context, related_context=related_context,
                            situated_context=situated_context, scene_reason=scene_reason))
    if not read or _NONACTUAL_TIME.match(_SELF.sub('', action)):
        return None
    kind = ('scene_reason' if setting[2] else 'scene_thought') if setting else 'recorded_context'
    return WrittenChoice(record, tuple(roots), context, action, read[2], kind, paired_topic=read[0])


def _daily_choice(record, fields, self_passages, decision_passages, wishes, *, shared=False):
    """A written reason and independently recorded action, in one or two fields."""
    if 'memo' not in fields and not (shared and 'memo_action' in fields):
        return None
    roots = []
    for path in ('memo', 'memo_action'):
        if path not in fields:
            continue
        field, original = fields[path]
        text = original.strip()
        # Answer fields have already been restricted to actual (not
        # hypothetical) questions. Their complete text must stand alone.
        answer = shared and len(fields) == 1 and field['source_role'] == 'USER_DEEP_INSIGHT_ANSWER'
        if ((not answer and field['source_role'] != 'ORIGINAL_INPUT') or field.get('fragment_is_complete_field') is False
                or field['text'].strip() != text or not 1 <= len(text) <= 120):
            return None
        roots.append(dict(field=field['field'], quote=text))
    thought = roots[0]['quote']
    match = _DAILY_REASON.match(thought)
    if shared and not match:
        match = _WANT_LINK.match(thought)
    if not match:
        return None
    reason = _shared_ground(match[0]) if shared else match['ground']
    if (_OTHER_ACTOR.search(reason) or _UNCERTAIN_CONTEXT.search(reason)
            or _NONACTUAL_TIME.search(reason) or _NONACTUAL_ACTION.search(reason)
            or re.search(r'なら|たら|だったら|と聞い|らしい|そうだ|聞いた話|と仮定|きっと|もしかして|ひょっとして', reason)
            or not source_context_allows_finite_hints(_REASON_FORMS.sub('', reason))):
        return None
    rest = thought[match.end():].lstrip('、，, ')
    if len(roots) == 2:
        marker = (roots[0]['field'], match[0])
        if rest or not (marker in self_passages or reason.endswith(('たい', 'たかった')) and marker in wishes):
            return None
        rest = roots[1]['quote']
    marker = (roots[-1]['field'], roots[-1]['quote'].strip(_STOPS))
    # A model may label the entire answer with the wish in its first
    # clause. The rest must still independently state a past action.
    if marker not in decision_passages and not (answer and marker in wishes and reason.endswith(('たい', 'たかった'))):
        return None
    action = rest.rstrip('。．.')
    if shared:
        # Keep both the argument and polarity, even where two predicates
        # would otherwise belong to the same topic.
        if forms := _shared_action_forms(action, match[0]):
            return WrittenChoice(record, tuple(roots), match[0], action, forms, 'shared_action', paired_topic=forms[0])
    elif reading := _daily_action(action):
        key, _, forms = reading
        return WrittenChoice(record, tuple(roots), match[0], action, forms, 'daily_reasons', paired_topic=key)


def _action_experience(text):
    """Keep a time written in the thought distinct from the time of the action."""
    timing = _WISH_TIME.match(text)
    body = _SELF.sub('', text[timing.end():] if timing else text, count=1)
    if timing and (appraisal := _ACTION_APPRAISAL.fullmatch(body)):
        return 'timed_appraisal', appraisal
    if not timing and (time := _REACTION_TIME.match(text)):
        body = _SELF.sub('', text[time.end():], count=1)
    if reaction := _ACTION_REACTION.fullmatch(_reaction_text(body)):
        return 'action_reaction', reaction


def _reaction_text(text):
    # A single final exclamation does not turn a completed reaction into
    # a question. Keep the source and the quoted sentence unchanged.
    return text[:-1] if text.endswith(('！', '!')) else text


_PERSONAL_INTERACTION = re.compile(
    r'(?P<person>友達|友人|親友|家族|父|母|兄|姉|弟|妹|子ども|子供|夫|妻|同僚|上司|先輩|後輩|先生|仲間|相手)'
    r'と(?P<verb>話して|会って|電話して|相談して)')
_INTERACTION_ENDINGS = {'話して': ('話した', '話しました'), '会って': ('会った', '会いました'),
                        '電話して': ('電話した', '電話しました'), '相談して': ('相談した', '相談しました')}


def _interaction_choice(record, thought, text, experience, action=None):
    """Read a whole self action, including clauses without an object like 散歩して."""
    if not experience or experience[0] != 'action_reaction':
        return None
    # The complete thought has already matched a bounded personal reaction.
    topic = experience[1]['topic']
    match = _PERSONAL_INTERACTION.fullmatch(topic)
    if match:
        forms = _INTERACTION_ENDINGS[match['verb']]
        prefix = match['person'] + 'と'
    elif topic.endswith('して') and (
            _SURU_ACTION.fullmatch(topic[:-1] + 'た')
            or re.fullmatch(r'(?:散歩|読書|運動|早起き|昼寝|練習|掃除|料理|勉強|買い物|外出|残業|出勤|通勤|ジョギング|ストレッチ)(?:を)?して', topic)):
        prefix, forms = topic[:-2], ('した', 'しました')
    else:
        # Invert only affirmative, unambiguous predicates. A prefix naming
        # someone else's action, a denial or a future plan must never match.
        matches = {(plain, polite) for plain, polite, *_ in _PAST_FORMS
                   if plain != 'にした' and _te_form(plain) == topic}
        if len(matches) != 1:
            return None
        prefix, forms = '', matches.pop()
    roots, stated = (thought,), topic
    if action is not None:
        stated = action['quote'].strip(_STOPS)
        if _SELF.sub('', stated, count=1) not in (prefix + forms[0], prefix + forms[1]):
            return None
        roots = (thought, action)
    return WrittenChoice(record, roots, text, stated, forms, 'action_reaction', paired_topic=prefix + forms[0])


def _memo_reaction(record, root):
    """A completed reaction can itself contain the act, e.g. 写真を見て嬉しかった."""
    from .intent_compiler import _PAST_ARGUMENT

    text = root['quote'].strip(_STOPS)
    experience = _action_experience(text)
    if interaction := _interaction_choice(record, root, text, experience):
        return interaction
    if (not experience or experience[0] != 'action_reaction' or not source_context_allows_finite_hints(_reaction_text(text))
            or _UNCERTAIN_CONTEXT.search(text) or _OTHER_ACTOR.search(text) or _NONACTUAL_TIME.search(text)):
        return None
    written = experience[1]['topic']
    target = _PAST_ARGUMENT.match(written)
    if not target or target['case'] not in ('を', 'に'):
        return None
    # Invert only an unambiguous affirmative て/で form of the original
    # predicate. Keep the actual fragment as the evidence, never a new field.
    predicate = written[target.end():]
    forms = {(plain, polite) for plain, polite, *_ in _action_forms()
             if plain != 'にした' and _te_form(plain) == predicate}
    if predicate.endswith('して') and _SURU_ACTION.fullmatch(predicate[:-1] + 'た'):
        forms.add((predicate[:-1] + 'た', predicate[:-1] + 'ました'))
    if len(forms) != 1:
        return None
    pair, = forms
    return WrittenChoice(record, (root,), text, written, pair, 'action_reaction',
                         paired_topic=target[0] + pair[0])


def _paired_field_choice(record, thought, action=None, *, allow_action_appraisal=False,
                         allow_action_experience=False, allow_reply_reasons=False):
    """Only paired readings can use an unfinished reason or an independently described state."""
    from .intent_compiler import _PAST_ARGUMENT

    text = thought['quote'].strip(_STOPS)
    pattern = _REPLY_REASON if allow_reply_reasons else _AVAILABILITY_REASON
    if action is None:
        reason = pattern.match(text)
        if not reason:
            return None
        stated, text = text[reason.end():].strip(_STOPS), reason[0]
        roots = (thought,)
    else:
        stated = action['quote'].strip(_STOPS)
        reason = pattern.fullmatch(thought['quote'].strip())
        roots = (thought, action)
    context = reason or _EVENT_STATE.fullmatch(text)
    appraisal = None
    if not context and allow_action_appraisal and action is not None:
        appraisal = context = _ACTION_APPRAISAL.fullmatch(_SELF.sub('', text, count=1))
    experience = None
    if allow_action_experience and action is not None and (experience := _action_experience(text)):
        context = experience[1]
        if interaction := _interaction_choice(record, thought, text, experience, action):
            return interaction
    if (not context or not source_context_allows_finite_hints(_reaction_text(text) if experience else text, stated)
            or any(_UNCERTAIN_CONTEXT.search(part) or _NONACTUAL_TIME.search(part)
                   or _OTHER_ACTOR.search(part) for part in (text, stated))):
        return None
    actual = _SELF.sub('', stated, count=1)
    target = _PAST_ARGUMENT.match(actual)
    if not target or target['case'] not in ('を', 'に'):
        return None
    predicate = actual[target.end():]
    forms = _past_forms(stated, text)
    if not forms or not (predicate in forms or _SURU_ACTION.fullmatch(predicate)):
        return None
    if experience:
        kind, phrase = experience
        reading = _appraised_predicate(predicate)
        if not reading or reading[1][0].endswith('なかった'):
            return None
        # The whole object, case and verb must match the separately attested
        # completed action. A noun or a feeling alone cannot supply an event.
        expected = _te_form(reading[1][0]) if kind == 'action_reaction' else reading[0]
        if target[0] + expected != phrase['topic']:
            return None
        return WrittenChoice(record, roots, text, stated, reading[1], kind,
                             paired_topic=target[0] + reading[1][0])
    if appraisal:
        reading = _appraised_predicate(predicate)
        if not reading or target[0] + reading[0] != appraisal['topic']:
            return None
        return WrittenChoice(record, roots, text, stated, reading[1], 'action_appraisal',
                             paired_topic=appraisal['topic'])
    if reason and (target['case'] != 'を' or not ('引き受けた' in forms or '断った' in forms)):
        return None
    return WrittenChoice(record, roots, text, stated, forms,
                         'availability_reason' if reason else 'event_state', paired_topic=context['topic'])


def _role_appraisal_choice(record, thought, action, *, shared_actor=False, allow_role_in_setting=False):
    appraisal = _WRITTEN_ROLE_APPRAISAL.fullmatch(thought['quote'])
    contextual = appraisal is None and shared_actor and allow_role_in_setting
    if contextual:
        appraisal = _ROLE_IN_SETTING.fullmatch(thought['quote'])
    action_text = action['quote'].strip(_STOPS)
    if not appraisal or not 2 <= len(action_text) <= 120:
        return None
    scene, role, interpretation = appraisal.group('scene', 'role', 'interpretation')
    if contextual:
        # Neither a role name nor a repeated topic identifies the speaker.
        # Both SELF fields must agree on the precise task and the setting
        # remains part of the topic when comparing two separate records.
        if not _same_role_work(interpretation, _SELF.sub('', action_text, count=1)):
            return None
    elif not _SELF.match(action_text) and not (shared_actor and _same_role_work(interpretation, action_text)):
        return None
    # A scene noun can contain the same characters as a reported story.
    # Keep the original quote, while screening qualifications around the noun.
    scene_context = _DISCUSSION_SCENE.sub('会合', scene or '')
    if (_REPORTED_ROLE_SCENE.search(scene_context)
            or not source_context_allows_finite_hints(scene_context, role, interpretation, action_text)
            or any(_UNCERTAIN_CONTEXT.search(text) for text in (scene_context, interpretation, action_text))
            or not set(_ROLE_ARGUMENT.findall(interpretation)).intersection(_ROLE_ARGUMENT.findall(action_text))):
        return None
    if forms := _past_forms(action_text, interpretation):
        if contextual:
            return WrittenChoice(record, (thought, action), thought['quote'], action_text, forms, 'role_in_setting',
                                 (f'{scene}での{role}', interpretation))
        return WrittenChoice(record, (thought, action), thought['quote'], action_text, forms, 'role_appraisal',
                             (role, interpretation))
    return None


def _read_sentence(record, root):
    sentence = root['quote']
    split = _reason_link(sentence)
    if split is not None and (reason := _reason_choice(record, (root,), *split)):
        return reason
    reading = _RETROSPECTIVE.match(sentence)
    if reading is None:
        return None
    action = reading['action']
    outcome = sentence[reading.end():].strip(_STOPS)
    if reading['link'] == 'ら' and (action.endswith('なかった') or _UNCONFIRMED_CONDITIONAL.fullmatch(outcome)):
        return None
    return _observation_choice(record, (root,), action, outcome)


def _observation_choice(record, roots, action, outcome):
    if (not 2 <= len(outcome) <= 120 or not _RESULT_END.search(outcome)
            or _NONACTUAL_TIME.search(outcome) or _NONACTUAL_ACTION.search(outcome) or _OTHER_ACTOR.search(outcome)
            or not source_context_allows_finite_hints(outcome)):
        return None
    if forms := _past_forms(action, outcome):
        return WrittenChoice(record, roots, outcome, action, forms, 'observed_after')
    return None


def _read_adjacent(record, reason, action):
    action_text = action['quote'].strip(_STOPS)
    reason_text = reason['quote'].strip(_STOPS)
    if bridge := _ACTION_BRIDGE.match(action_text):
        return _reason_choice(record, (reason, action), reason_text, action_text[bridge.end():])
    if bridge := _OUTCOME_BRIDGE.match(action_text):
        return _observation_choice(record, (reason, action), reason_text, action_text[bridge.end():])
    if reason['field'] == action['field'] and (trailing := _TRAILING_REASON.fullmatch(action_text)):
        return _reason_choice(record, (reason, action), trailing[1], reason_text)
    return None


_FORECAST = re.compile(
    r'(?:(?:自分|私)が(?:先に)?(?:引き受ける|断る|返事をする|出る)と[、，,]?)?'
    r'(?P<person>後輩|先輩|同僚|部下|相手)が(?:断り|言い|話し|休み|相談し|頼み)(?:づらく|にくく|やすく)なる'
    r'(?:かもしれない|かも)?と(?:思った|考えた)')
_FORECAST_REPLY = re.compile(
    r'(?:(?:[一-鿿々ァ-ヺー]{1,12}の)?(?:仕事|休日出勤|残業|作業|当番|誘い|依頼|手伝い)を'
    r'(?:引き受けた|引き受けました|断った|断りました)|'
    r'(?:返事|回答|返答)を(?:いったん|一旦|一度)?保留(?:した|しました)|'
    r'予定を確認してから返事をしたいと伝え(?:た|ました))')


# A reply considered at the time is itself a thought. It must not replace
# the past action after the connective, even when both refer to the same task.
_CONSIDERED_OPTION = re.compile(
    r'(?:(?:最初は|一度は|はじめは)[、，, ]*)?(?:私(?:は|が))?'
    r'(?P<option>引き受けよう|断ろう|返事を保留しよう|予定を確認しよう|予定を確認したいと(?:言おう|伝えよう))'
    r'かと(?:思った|考えた|思いました|考えました)')
_CONSIDERED_REPLY = re.compile(_CONSIDERED_OPTION.pattern + r'。(?:でも|けれども?|しかし|ただ)[、，, ]*')
_RECONSIDERED_REPLY = re.compile(
    _CONSIDERED_OPTION.pattern + r'(?:。(?:でも|けれども?|しかし|ただ)|けれども?|けど|が)[、，, ]*')
# The writer's stated reservation belongs to the option, not the other
# person's opinion. Keep the subject and reported judgment explicit.
_PERSONAL_RESERVATION = re.compile(
    rf'{_SELF_REFERENCE}が(?:{_COMPANION}|相手|先生|店長|部長|課長)に'
    r'(?:そう|それを)(?:言う|伝える|頼む|お願いする)のは(?:違う|難しい|失礼だ)と'
    r'(?:思った|考えた|感じた|思いました|考えました|感じました)')
_REPLY_BRIDGE = re.compile(r'^(?:だから|そのため|その理由で|そこで)[、，, ]*')


def _forecast_parts(thought):
    initial = _CONSIDERED_REPLY.match(thought)
    reason = thought[initial.end():] if initial else thought
    return initial, _FORECAST.fullmatch(reason)


def _linked_reply(record, fields, self_passages, decision_passages):
    """Keep the two complete sources, including any earlier deliberation.

    A bare sequence of two fields does not establish a reason. Require an
    explicit written link, even when both clauses have the same speaker.
    """
    from .semantic_admission import _semantic_qualification_spans

    if 'memo' not in fields:
        return None
    roots = []
    for path in ('memo', 'memo_action'):
        if path not in fields:
            continue
        field, original = fields[path]
        quote = original.strip()
        if (field['source_role'] != 'ORIGINAL_INPUT' or field.get('fragment_is_complete_field') is False
                or not 1 <= len(quote) <= 240 or quote != field['text'].strip() or '\n' in quote or '\r' in quote):
            return None
        passages = self_passages if path == 'memo' and 'memo_action' in fields else decision_passages
        number = field['field']
        if (number, quote.strip(_STOPS)) not in passages:
            # Two separately cited sentences can witness the same complete
            # field, provided the action itself is a recorded fact.
            spans = _semantic_qualification_spans(quote)
            if (not spans or ''.join(spans) != quote
                    or any((number, s.strip(_STOPS)) not in self_passages for s in spans[:-1])
                    or (number, spans[-1].strip(_STOPS)) not in passages):
                return None
        roots.append(dict(field=number, quote=quote))
    memo = roots[0]['quote']
    if len(roots) == 2:
        thought, action = memo, roots[1]['quote']
    else:
        # A complete memo can contain both the reason and the actual reply.
        initial = _CONSIDERED_REPLY.match(memo)
        forecast = _FORECAST.match(memo, initial.end() if initial else 0)
        if not forecast:
            return None
        end = forecast.end()
        if memo[end:].startswith(('ので', 'から')):
            end += 2
        elif memo[end:].startswith('。'):
            end += 1
        else:
            return None
        thought, action = memo[:end], memo[end:].lstrip('、，, ')
    action = action.strip(_STOPS)
    bridge = _REPLY_BRIDGE.match(action)
    if bridge:
        reason = thought.strip(_STOPS)
        action = action[bridge.end():]
    else:
        clause = thought.rstrip('、，, ')
        if not clause.endswith(('ので', 'から')):
            return None
        reason = clause[:-2]
    initial, forecast = _forecast_parts(reason)
    if not forecast or not (bridge or initial):
        return None
    return _forecast_choice(record, tuple(roots), reason, action, forecast)


def _split_decision(record, thought, action):
    """One complete, connected thought and a separate, independently witnessed act."""
    clause = thought['quote'].rstrip('、，, ')
    stated = action['quote'].strip(_STOPS)
    return _connected_decision(record, (thought, action), clause, stated)


def _forecast_choice(record, roots, reason, stated, expectation):
    if expectation and _FORECAST_REPLY.fullmatch(_SELF.sub('', stated, count=1)):
        # The other person is the subject of a prediction, never the
        # actor of the decision or proof of the predicted outcome.
        forms = next(pair for pair in (('引き受けた', '引き受けました'), ('断った', '断りました'),
                                       ('保留した', '保留しました'), ('伝えた', '伝えました'))
                     if stated.endswith(pair))
        return WrittenChoice(record, roots, reason, stated, forms, 'forecast',
                             paired_topic=expectation['person'])


def _connected_decision(record, roots, clause, stated):
    if clause.endswith(('ので', 'から')):
        reason = clause[:-2]
        return _forecast_choice(record, roots, reason, stated, _FORECAST.fullmatch(reason))
    if clause.endswith('たくて') or _PURPOSE_RESULT.search(clause):
        return _reason_choice(record, roots, clause, stated)


def _written_decision(record, root):
    """One whole recorded clause. A question or an adjacent note cannot complete it."""
    text = root['quote'].strip(_STOPS)
    predicted = _FORECAST.match(text)
    if predicted and text[predicted.end():].startswith(('ので', 'から')):
        end = predicted.end() + 2
    else:
        goal = re.match(r'[^。！？!?、，,「」]{1,60}?(?:ない|できる)ように', text)
        if not goal or text.count('ように') != 1:
            return None
        end = goal.end()
    action = re.sub(r'^[、，,]?\s*', '', text[end:])
    if action:
        return _connected_decision(record, (root,), text[:end], action)


def ordinary_choices(prepared, material, *, allow_unpunctuated_reason=False, allow_written_time=False,
                     allow_written_order=False, allow_role_appraisal=False, allow_field_time=False,
                     self_passages=(), wish_passages=(), allow_wish_contrast=False, allow_role_in_setting=False,
                     decision_passages=(), allow_paired_context=False, allow_action_appraisal=False,
                     allow_action_experience=False, memo_events=(), allow_split_decision=False, allow_written_decision=False,
                     allow_linked_reply=False, allow_answer_reason=False, allow_reply_reasons=False,
                     allow_daily_reasons=False, allow_daily_context=False, allow_shared_action=False, allow_recorded_context=False,
                     allow_linked_context=False, allow_related_context=False, allow_situated_context=False,
                     allow_scene_reason=False, allow_deliberation=False, allow_request_context=False,
                     allow_invitation_context=False, allow_support_context=False, allow_request_deliberation=False,
                     allow_reply_chain=False, allow_reply_explanation=False, allow_reply_purpose=False,
                     allow_reply_difference=False, allow_reply_sequence=False, allow_activity_options=False,
                     allow_diary_options=False, allow_adjacent_reasons=False, allow_restated_reasons=False, allow_named_contacts=False,
                     allow_timed_contacts=False, allow_consultation_turns=False, allow_recurring_consultations=False,
                     allow_repeated_review=False, allow_topic_consultations=False, allow_revised_consultations=False,
                     allow_quoted_speakers=False, allow_repeated_corrections=False,
                     allow_scoped_corrections=False, allow_acceptance_reasons=False, allow_deferred_replies=False,
                     allow_paired_requests=False, diary_origins=None):
    """Read source passages offered to this stage, with exact evidence roots."""
    from .semantic_admission import (
        _semantic_map_evidence, _semantic_qualification_spans, _semantic_v4_view,
    )

    view = _semantic_v4_view(prepared)
    revised_refs = {ref for correction in json.loads(view.map_correction_sources_json or '[]')
                    for ref in correction['cohort_refs']}
    if view.active_source_updates:
        from .intent_compiler import _active_sources

        _, _, updates, _ = _active_sources(view.frozen)
        revised_refs.update(update.record_ref for update in updates)
    revised = {i for i, member in enumerate(view.frozen.members, 1) if member.saved_record_ref in revised_refs}
    originals = {number: text for number, text, *_ in view.fields}
    records = {}
    # Both DeepInsight lanes store the answer as a separate source.
    # Retain the question link but never read it as the writer's account.
    answers = {r['record'] for r in material['records'] if r.get('deep_insight_question')} if allow_written_decision else set()
    if answers:
        from .structure_relations import choice_evidence_fields
        # A past tense inside an explicitly imagined scene is not an event.
        # Only the owner's own complete answer can supply the two clauses.
        answers.intersection_update(f['record'] for f in choice_evidence_fields(material)
                                    if f['source_role'] == 'USER_DEEP_INSIGHT_ANSWER'
                                    and f.get('fragment_is_complete_field', True))
    for field in material['fields']:
        if (field['record'] in revised or (field['record'] not in answers or
                (field['source_role'], field['field_path']) != ('USER_DEEP_INSIGHT_ANSWER', 'memo'))
                and (field['source_role'], field['field_path']) not in
                (('ORIGINAL_INPUT', 'memo'), ('ORIGINAL_INPUT', 'memo_action'))):
            continue
        number = field['field']
        records.setdefault(field['record'], {})[field['field_path']] = field, originals[number]

    choices = []
    for record, fields in records.items():
        if allow_scoped_corrections:
            from .scoped_corrections import scoped_choice
            if scoped := scoped_choice(record, fields, diary_origins or {}):
                choices.append(scoped)
                continue
        if allow_repeated_corrections:
            from .repeated_corrections import corrected_choice
            if corrected := corrected_choice(record, fields, diary_origins or {}):
                choices.append(corrected)
                continue
        if allow_revised_consultations:
            from .revised_consultations import revised_choice
            if revision := revised_choice(record, fields, diary_origins or {}):
                choices.append(revision)
                continue
        if any(_CORRECTION.search(original) for _, original in fields.values()):
            continue
        if allow_paired_requests:
            from .paired_requests import paired_choice
            if paired := paired_choice(record, fields, diary_origins or {}):
                choices.append(paired)
                continue
        if allow_deferred_replies:
            from .deferred_replies import deferred_choice
            if delayed := deferred_choice(record, fields, diary_origins or {}):
                choices.append(delayed)
                continue
        if allow_acceptance_reasons:
            from .acceptance_reasons import accepted_choice
            if accepted := accepted_choice(record, fields, diary_origins or {}):
                choices.append(accepted)
        if allow_quoted_speakers:
            from .quoted_speakers import speaker_choice
            if quoted := speaker_choice(record, fields, diary_origins or {}):
                choices.append(quoted)
                continue
        if (allow_linked_reply and any(_FORECAST.search(original) for _, original in fields.values())
                and (linked := _linked_reply(record, fields, self_passages, decision_passages))):
            choices.append(linked)
            continue
        if allow_daily_reasons:
            from .daily_alternatives import choice as daily_alternative

            if daily := _daily_choice(record, fields, self_passages, decision_passages, wish_passages):
                choices.append(daily)
            if alternative := daily_alternative(record, fields, decision_passages, self_passages):
                if alternative.kind != 'daily_context' or allow_daily_context:
                    choices.append(alternative)
        if allow_shared_action:
            same = _daily_choice(record, fields, self_passages, decision_passages, wish_passages, shared=True)
            if same:
                choices.append(same)
        if allow_diary_options:
            from .diary_options import diary_choices
            choices.extend(diary_choices(record, fields, memo_events, adjacent=allow_adjacent_reasons,
                                          thoughts=wish_passages, restated=allow_restated_reasons,
                                          origins=diary_origins))
        if allow_topic_consultations:
            from .consultation_topics import topic_choice
            if topic := topic_choice(record, fields, diary_origins or {}):
                choices.append(topic)
        if allow_repeated_review:
            from .repeated_review import review_choice
            if review := review_choice(record, fields, diary_origins or {}):
                choices.append(review)
        if allow_consultation_turns:
            from .consultation_turns import consultation_choice
            if turns := consultation_choice(record, fields, diary_origins or {},
                                            recurring=allow_recurring_consultations):
                choices.append(turns)
        if allow_timed_contacts:
            from .timed_contacts import timed_choice
            if timed := timed_choice(record, fields, memo_events, wish_passages, diary_origins or {}):
                choices.append(timed)
        if allow_named_contacts:
            from .diary_options import named_contact_choices
            choices.extend(named_contact_choices(record, fields, memo_events, wish_passages, diary_origins or {}))
        if allow_activity_options:
            option = _recorded_context(record, fields, wish_passages, decision_passages, memo_events, option_only=True)
            if option:
                choices.append(option)
        if allow_reply_sequence:
            sequence = _recorded_context(record, fields, wish_passages, decision_passages, memo_events,
                                         sequence_only=True)
            if sequence:
                choices.append(sequence)
        if allow_recorded_context:
            context = _recorded_context(record, fields, wish_passages, decision_passages, memo_events,
                                        linked_context=allow_linked_context, related_context=allow_related_context,
                                        situated_context=allow_situated_context, scene_reason=allow_scene_reason,
                                        deliberation=allow_deliberation, request_context=allow_request_context,
                                        invitation_context=allow_invitation_context, support_context=allow_support_context,
                                        request_deliberation=allow_request_deliberation,
                                        reply_chain=allow_reply_chain, reply_explanation=allow_reply_explanation,
                                        reply_purpose=allow_reply_purpose, reply_difference=allow_reply_difference)
            if context:
                choices.append(context)
        all_sentences = []
        record_choices = []
        roots_by_path = {}
        for path, (field, original) in fields.items():
            roots_by_path[path] = roots = []
            for sentence in _semantic_qualification_spans(original):
                all_sentences.append(sentence)
                if (len(sentence) <= 240 and sentence in field['text']
                        and original.find(sentence) == original.rfind(sentence)):
                    roots.append(dict(field=field['field'], quote=sentence))
                else:
                    roots.append(None)
            if field['source_role'] == 'USER_DEEP_INSIGHT_ANSWER':
                if (len(roots) == 1 and roots[0] and original.strip() == roots[0]['quote']
                        and (field['field'], original.strip(_STOPS)) in decision_passages):
                    decision = _written_decision(record, roots[0])
                    if decision is None and allow_answer_reason:
                        split = _reason_link(roots[0]['quote'])
                        if split and not (_NONACTUAL_TIME.search(split[0]) or _UNCERTAIN_CONTEXT.search(split[0])):
                            decision = _reason_choice(record, (roots[0],), *split)
                    if decision:
                        record_choices.append(decision)
                continue
            for root in roots:
                if root is None:
                    continue
                choice = _read_sentence(record, root)
                if choice is None and allow_written_time:
                    choice = _written_time_choice(record, root)
                if choice is None and allow_written_order:
                    choice = _written_order_choice(record, root)
                if (choice is None and path == 'memo' and 'memo_action' not in fields
                        and original.strip() == root['quote']
                        and (root['field'], root['quote'].strip(_STOPS)) in decision_passages):
                    choice = _setting_decision(record, root)
                    if choice is None and allow_written_decision:
                        choice = _written_decision(record, root)
                    if choice is None and allow_paired_context:
                        choice = _paired_field_choice(record, root, allow_reply_reasons=allow_reply_reasons)
                if choice is not None:
                    record_choices.append(choice)
            for first, second in zip(roots, roots[1:]):
                if first is None or second is None:
                    continue
                past_first = original.index(first['quote']) + len(first['quote'])
                raw_gap = original[past_first:original.index(second['quote'])]
                if not raw_gap.strip() and (choice := _read_adjacent(record, first, second)):
                    record_choices.append(choice)
        thoughts = roots_by_path.get('memo', ())
        actions = roots_by_path.get('memo_action', ())
        if memo_events and 'memo_action' not in fields and len(thoughts) in (1, 2) and all(thoughts):
            field, original = fields['memo']
            number = field['field']
            full = (number, original.strip(_STOPS))
            # Do not let the sentence splitter omit a repeated, unquoted or
            # oversized passage before treating the memo as a complete account.
            complete = original.strip() == thoughts[0]['quote']
            if len(thoughts) == 1 and complete and full in memo_events:
                if reaction := _memo_reaction(record, thoughts[0]):
                    record_choices.append(reaction)
            if len(thoughts) == 2:
                wish, act = thoughts
                start = original.index(wish['quote']) + len(wish['quote'])
                gap = original[start:original.index(act['quote'])]
                complete = not gap.strip() and original.strip() == wish['quote'] + gap + act['quote']
                separate = ((number, wish['quote'].strip(_STOPS)) in wish_passages
                            and (number, act['quote'].strip(_STOPS)) in memo_events)
                if complete and (full in memo_events or separate):
                    if paired := _wish_with_action(record, wish, act, allow_wish_contrast=allow_wish_contrast):
                        record_choices.append(paired)
        if thoughts and actions and thoughts[-1] is not None and actions[0] is not None:
            thought, action = thoughts[-1], actions[0]
            thought_text, action_text = thought['quote'], action['quote']
            # Connectives must be at the actual field boundary. Readings
            # without one require independent evidence from both fields.
            if (fields['memo'][1].strip().endswith(thought_text)
                    and fields['memo_action'][1].strip().startswith(action_text)):
                ending = _OPEN_REASON.search(thought_text)
                if ending is None and allow_unpunctuated_reason:
                    # The end of this original field delimits an explicit connective.
                    ending = _OPEN_UNPUNCTUATED_REASON.search(thought_text)
                choice = None
                if (allow_split_decision and len(thoughts) == len(actions) == 1
                        and (thought['field'], thought_text.strip(_STOPS)) in self_passages
                        and (action['field'], action_text.strip(_STOPS)) in decision_passages):
                    choice = _split_decision(record, thought, action)
                if choice is None and ending is not None:
                    condition = thought_text[:ending.start()].strip(_STOPS)
                    choice = _reason_choice(record, (thought, action), condition, action_text.strip(_STOPS))
                elif choice is None and fields['memo'][1].strip() == thought_text:
                    choice = _read_adjacent(record, thought, action)
                if choice is None and allow_written_order:
                    choice = _written_order_choice(record, thought, action)
                if choice is None and allow_field_time:
                    choice = _field_time_choice(record, thought, action)
                if choice is None and allow_role_appraisal:
                    # With no repeated pronoun, both complete original fields
                    # must independently survive the SELF and source-mode checks.
                    shared_actor = (len(thoughts) == len(actions) == 1 and
                                    all((root['field'], root['quote'].strip(_STOPS)) in self_passages
                                        for root in (thought, action)))
                    choice = _role_appraisal_choice(record, thought, action, shared_actor=shared_actor,
                                                   allow_role_in_setting=allow_role_in_setting)
                    if choice is None and shared_actor and allow_paired_context:
                        choice = _paired_field_choice(record, thought, action,
                                                      allow_reply_reasons=allow_reply_reasons,
                                                      allow_action_appraisal=allow_action_appraisal,
                                                      allow_action_experience=allow_action_experience)
                if (choice is None and wish_passages and len(thoughts) == len(actions) == 1
                        and all((root['field'], root['quote'].strip(_STOPS)) in wish_passages
                                for root in (thought, action))):
                    choice = _wish_with_action(record, thought, action, allow_wish_contrast=allow_wish_contrast)
                if choice is not None:
                    record_choices.append(choice)
        choices.extend(choice for choice in record_choices if not _source_conflicts(choice, all_sentences, record_choices))

    for choice in choices:
        for root in choice.roots:
            _semantic_map_evidence(view, root)
    return tuple(choices)
