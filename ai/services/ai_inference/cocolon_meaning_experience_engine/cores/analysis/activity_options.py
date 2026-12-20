"""Compare where the writer did the same task, or whom they consulted on the same issue."""
from dataclasses import dataclass
import re

from .ordinary_choice_evidence import (
    _INVITER, _NAMED_CONTEXT, _NONACTUAL_ACTION, _NONACTUAL_TIME, _OTHER_ACTOR,
    _REASON_FORMS, _SELF, _STOPS, _SUPPORT_CIRCUMSTANCE, _TASK_NOUN, _UNCERTAIN_CONTEXT,
    WrittenChoice, _saved_context_parts, source_context_allows_finite_hints,
)

OPTION_EDGE = '選択が分かれた理由'
_PLACE = (r'(?:(?:近く|駅前|近所|学校|大学|職場|会社|自宅|家)の)?'
          r'(?:図書館|自習室|学習室|研究室|教室|学校|大学|カフェ|喫茶店|公園|家|自宅|実家|'
          r'自室|自分の部屋|部屋|リビング|書斎|職場|会社|オフィス|会議室|コワーキングスペース)')
_ACTIVITY = re.compile(
    rf'(?P<place>{_PLACE})で(?P<task>(?:(?:{_NAMED_CONTEXT}の)?'
    r'(?:勉強|練習|作業|準備|復習|予習|読書|仕事|課題|宿題|学習|運動|筋トレ|調べ物)を?'
    rf'|{_NAMED_CONTEXT}を(?:勉強|練習|復習|予習|整理|確認|作成|読書|学習)?)'
    r'(?P<verb>した|しました|書いた|書きました|読んだ|読みました|進めた|進めました|まとめた|まとめました|仕上げた|仕上げました))')
_PAST = (('した', 'しました'), ('書いた', '書きました'), ('読んだ', '読みました'),
         ('進めた', '進めました'), ('まとめた', 'まとめました'), ('仕上げた', '仕上げました'))
_ISSUE = re.compile(
    rf'(?P<topic>{_NAMED_CONTEXT}|{_TASK_NOUN}|引っ越し|仕事の進め方|働き方|子育て|人間関係)'
    r'(?:のことで|について|で)(?:迷った|悩んだ|困った|迷っていた|悩んでいた|困っていた)。')
_CONSULT = re.compile(rf'(?P<person>{_INVITER}|店長|部長|課長|担任|上司|担当者|専門家)に相談を?し(?:た|ました)')
_ENVIRONMENT = re.compile(
    rf'(?:(?:{_PLACE})(?:では?|だと|は))?'
    # Keep the source of a sound (e.g. 廊下の足音) attached to the
    # observation. A named person here is not a claim about their feelings.
    rf'(?:(?:(?:{_NAMED_CONTEXT}|周り)の)?(?:声|話し声|音|物音|足音|雑音|騒音|人目|視線|人通り)が'
    r'(?:気になった|気にならなかった|気になっていた|大きかった|多かった)|'
    r'(?:静か|にぎやか|賑やか)だった|(?:集中|作業)(?:しやすかった|しにくかった|できなかった|できた)|'
    r'(?:落ち着かなかった|落ち着けなかった|落ち着けた)|'
    r'(?:席|机|電源|資料|本|道具|設備|時間)が(?:空いていた|あった|なかった|必要だった))')
_LINKED = re.compile(r'(?P<reason>[^、，,。！？!?\n]{2,48})(?P<link>ので|から|たくて)[、，, ]*(?P<action>[^。！？!?\n]{2,52})')


@dataclass(frozen=True)
class _Option:
    topic: str
    scene: str
    alternative: str
    reason: str
    link: str
    action: str
    plain: str
    polite: str

    @property
    def ground(self):
        return self.reason + ('たかった' if self.link == 'たくて' else '')

    @property
    def context(self):
        return self.reason + ('たくて' if self.link == 'たくて' else '')


def option_candidate(text):
    return len(text) <= 120 and bool(_ACTIVITY.search(text) or _CONSULT.search(text))


def _read(text):
    issue = _ISSUE.match(text)
    scene = issue[0] if issue else ''
    clause = _LINKED.fullmatch(text.removeprefix(scene).rstrip('。．.'))
    if not clause:
        return None
    reason, link, action = clause.groups()
    # In a complete sensory observation, の話し声 is a sound, not
    # reported speech (の話). Retain the source wording for both views.
    environment = _ENVIRONMENT.fullmatch(reason)
    check = reason.replace('の話し声が', 'の声が') if environment else _REASON_FORMS.sub('', reason)
    if (_NONACTUAL_ACTION.search(reason) or _NONACTUAL_TIME.match(reason) or _UNCERTAIN_CONTEXT.search(reason)
            or _OTHER_ACTOR.search(reason) or re.search(r'なら|たら|らしい|と聞い|と言|とのこと|そうだ|という話|仮定', reason)
            or not source_context_allows_finite_hints(check)):
        return None
    # Do not convert an accompanying thought, a concession or a report
    # of somebody else's intention into the reason for this choice.
    if link == 'たくて':
        if _saved_context_parts(reason + link) != ('', reason + link, True):
            return None
    elif not (environment or _SUPPORT_CIRCUMSTANCE.fullmatch(reason)
              or _saved_context_parts(reason + link) == ('', reason, True)):
        return None
    actual = _SELF.sub('', action, count=1)
    if not source_context_allows_finite_hints(actual):
        return None
    if issue:
        recipient = _CONSULT.fullmatch(actual)
        if not recipient or not source_context_allows_finite_hints(scene):
            return None
        stem = re.sub('(?:ました|た)$', '', actual)
        return _Option(issue['topic'], scene, recipient['person'], reason, link, action, stem + 'た', stem + 'ました')
    task = _ACTIVITY.fullmatch(actual)
    if not task:
        return None
    verb = task['verb']
    plain, polite = next(forms for forms in _PAST if verb in forms)
    prefix = actual.removesuffix(verb)
    # 勉強した and 勉強をした can denote the same activity. Keep
    # both original wordings on the chart, including any object.
    noun = task['task'].removesuffix(verb)
    if plain == 'した' and 'を' not in noun:
        noun += 'を'
    topic = noun + plain
    return _Option(topic, '', task['place'], reason, link, action, prefix + plain, prefix + polite)


def passage(roots):
    if len(roots) == 1:
        return roots[0]['quote'].rstrip('。．.') + '。'
    return roots[0]['quote'].rstrip(_STOPS) + '、' + roots[-1]['quote'].rstrip('。．.') + '。'


def recorded_option(record, roots, thoughts, events, memo_events):
    if len(roots) == 2 and not roots[0]['quote'].rstrip('、，, ').endswith(('ので', 'から', 'たくて')):
        return None
    option = _read(passage(roots))
    if not option:
        return None
    first, last = roots[0], roots[-1]
    # The opening sentence can be absent from a selected quote only
    # when it names this exact issue in the same complete original.
    memo = first['quote'].strip(_STOPS)
    texts = (memo, memo.removeprefix(option.scene))
    if len(roots) == 2:
        if ((last['field'], last['quote'].strip(_STOPS)) not in events
                or not any((first['field'], text) in thoughts for text in texts)):
            return None
    elif not any((first['field'], text) in memo_events for text in texts):
        return None
    return WrittenChoice(record, tuple(roots), option.context, option.action, (option.plain, option.polite),
                         'activity_options', paired_topic=option.topic)


def _alternative_key(name):
    # A register change alone cannot show that the writer changed venue
    # or sought out a different person.
    aliases = {'友達': '友人', '友だち': '友人', '自宅': '家', '自分の部屋': '自室'}
    return aliases.get(name, name)


def comparison(explanations):
    """Reconstruct both plans from the two saved passages, not the model's interpretation."""
    first, second = map(_read, explanations)
    if (not first or not second or first.topic != second.topic or bool(first.scene) != bool(second.scene)
            or first.ground == second.ground or _alternative_key(first.alternative) == _alternative_key(second.alternative)):
        return None
    title = first.topic + ('について相談した相手' if first.scene else '場所とその理由')
    pair = (first, second)
    summaries, details = [], []
    for i, option in enumerate(pair):
        lead = ''
        if option.scene and (not i or option.scene != first.scene):
            lead = option.scene.removesuffix('。') + 'とき、'
        summaries.append(f'{lead}{option.reason}{option.link}、{option.polite}。')
        details.append(f'{lead}{option.plain}のは、{option.ground}からです。')
    return dict(title=title, criterion=summaries[0], description=''.join(summaries), detail=''.join(details),
                labels=[r.plain for r in pair], contexts=[['選んだ理由', r.context] for r in pair])
