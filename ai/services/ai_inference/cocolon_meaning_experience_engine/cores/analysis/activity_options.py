"""Compare two recorded ways of doing the same thing, each with its own stated reason."""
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
_DRYING_PLACE = r'部屋(?:の中)?|室内|屋内|浴室|風呂場|洗面所|家の中|ベランダ|庭|外|屋外|テラス|バルコニー'
_LAUNDRY = re.compile(
    rf'(?:洗濯物[をは](?P<place>{_DRYING_PLACE})(?:に|で)干し|'
    rf'(?P<front>{_DRYING_PLACE})で洗濯物を干し|(?:洗濯物[をは])?(?P<mode>部屋|室内|外)干しにし)'
    r'(?P<end>た|ました)')
_WEATHER = re.compile(
    r'(?:雨|雪)(?:だった|が降った|が降っていた|が降り始めた)|(?:よく|朝から)?晴れ(?:ていた|た)|'
    r'(?:天気|日当たり|風通し)が(?:良|よ|悪)かった|(?:風|雨|日差し)が強かった|'
    r'(?:花粉|黄砂)が(?:多かった|気になった)|(?:暑|寒)かった')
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
_TRAVEL = re.compile(
    rf'(?P<path>(?:{_NAMED_CONTEXT}から)?{_NAMED_CONTEXT}(?:まで|へ|に))'
    r'(?P<mode>(?:バス|地下鉄|電車|タクシー|自転車|車|新幹線|徒歩)で|歩いて)'
    r'(?P<verb>帰った|帰りました|行った|行きました|向かった|向かいました)')
_TRAVEL_FORMS = (('帰った', '帰りました', '帰り方'), ('行った', '行きました', '行き方'),
                 ('向かった', '向かいました', '向かい方'))
_CONTACT_VERB = (
    r'(?P<verb>電話(?:をかけ|を?し)(?:た|ました)|(?:メッセージ|メール|手紙|LINE)を(?:送った|送りました)|'
    r'(?:メール|LINE)を?し(?:た|ました))')
_CONTACT = re.compile(rf'(?P<person>{_INVITER}|店長|部長|課長|担任|担当者)に' + _CONTACT_VERB)
_RELATIVE_CONTACT = re.compile(r'(?P<person>叔父|伯父|叔母|伯母|祖父|祖母)に' + _CONTACT_VERB)
_REPLY_WISH = re.compile(r'(?:早く|すぐに?|今日中に)?(?:返事|返信|回答)が(?:ほし|欲し)かった')
# With no comma after ので or から, do not take a later 駅から as the causal link.
_DIARY_LINK = re.compile(r'(?P<reason>[^、，,。！？!?\n]{2,48}?)(?P<link>ので|から|たくて)[、，, ]*(?P<action>[^。！？!?\n]{2,52})')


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
    title: str = ''

    @property
    def ground(self):
        return self.reason + ('たかった' if self.link == 'たくて' else '')

    @property
    def context(self):
        return self.reason + ('たくて' if self.link == 'たくて' else '')


def option_candidate(text):
    return len(text) <= 120 and bool(_ACTIVITY.search(text) or _CONSULT.search(text) or _LAUNDRY.search(text))


def method_candidate(text):
    return bool(_TRAVEL.search(text) or _CONTACT.search(text))


def _method_option(reason, link, action, actual, *, relatives=False):
    travel = _TRAVEL.fullmatch(actual)
    if travel:
        path, mode, verb = travel.groups()
        plain, polite, noun = next(forms for forms in _TRAVEL_FORMS if verb in forms[:2])
        route = path.removesuffix('に') + 'へ' if path.endswith('に') else path
        title = route + 'の' + noun
        prefix = path + mode
        key = '徒歩で' if mode == '歩いて' else mode
        return _Option(title, '', key, reason, link, action, prefix + plain, prefix + polite, title)
    contact = _CONTACT.fullmatch(actual)
    if not contact and relatives:
        contact = _RELATIVE_CONTACT.fullmatch(actual)
    if contact:
        title = contact['person'] + 'への連絡方法'
        key = re.split('を|し', contact['verb'])[0]
        if '送' in contact['verb']:
            stem = actual.rsplit('送', 1)[0]
            plain, polite = stem + '送った', stem + '送りました'
        else:
            stem = re.sub('(?:ました|た)$', '', actual)
            plain, polite = stem + 'た', stem + 'ました'
        return _Option(title, '', key, reason, link, action, plain, polite, title)


# Require a causal connector in the original. Mere adjacency gives no
# reason for making a choice. Both sentences are retained on the chart.
_EXPLANATION = re.compile(
    r'(?P<action>[^。！？!?\r\n]{2,52})。[ \t]*(?:(?:なぜなら|なぜかというと|理由は)[、，, ]*)?'
    r'(?P<reason>[^、，,。！？!?\r\n]{2,48})(?:から|ため)(?:だ|です)')
_CONSEQUENCE = re.compile(
    r'(?P<reason>[^、，,。！？!?\r\n]{2,48})。[ \t]*'
    r'(?:だから|そのため|なので)[、，, ]*(?P<action>[^。！？!?\r\n]{2,52})')


_UNSURE = re.compile(r'きっと|もしかして|推測|だろう|気がする|気がした|かもしれ|たしか|確かでは')


def adjacent_option(text):
    issue = _ISSUE.match(text)
    pair = text.removeprefix(issue[0] if issue else '').rstrip('。．.')
    match = _EXPLANATION.fullmatch(pair) or _CONSEQUENCE.fullmatch(pair)
    if not match or _UNSURE.search(match['reason']):
        return None
    # The source keeps its punctuation and register. Only the embedded
    # clause loses its sentence-final です before ので / からです.
    reason = match['reason'].removesuffix('です')
    return _option(issue, reason, 'ので', match['action'], diary=True)


def _read(text, *, diary=False, relatives=False):
    issue = _ISSUE.match(text)
    scene = issue[0] if issue else ''
    pattern = _DIARY_LINK if diary else _LINKED
    clause = pattern.fullmatch(text.removeprefix(scene).rstrip('。．.'))
    if not clause:
        return None
    return _option(issue, *clause.groups(), diary=diary, relatives=relatives)


def _option(issue, reason, link, action, *, diary, relatives=False):
    scene = issue[0] if issue else ''
    if diary:
        reason = _SELF.sub('', reason, count=1)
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
    elif not (environment or _WEATHER.fullmatch(reason) or _SUPPORT_CIRCUMSTANCE.fullmatch(reason)
              or diary and _REPLY_WISH.fullmatch(reason)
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
    if diary and (method := _method_option(reason, link, action, actual, relatives=relatives)):
        return method
    if laundry := _LAUNDRY.fullmatch(actual):
        place = laundry['place'] or laundry['front'] or laundry['mode']
        if place in ('部屋', '部屋の中', '室内', '屋内', '家の中'):
            place = '室内'
        elif place in ('外', '屋外'):
            place = '屋外'
        elif place == '風呂場':
            place = '浴室'
        stem = actual.removesuffix(laundry['end']).replace('洗濯物は', '洗濯物を')
        return _Option('洗濯物を干した', '', place, reason, link, action, stem + 'た', stem + 'ました')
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


_RESTATED = re.compile(
    r'(?P<target>[^、，,。！？!?\r\n]{2,52})(?:のは|理由は)[、，, ]*'
    r'(?P<reason>[^、，,。！？!?\r\n]{2,48})(?P<end>(?:から|ため)(?:だ|です))。?')


def restated_candidate(text):
    return ('のは' in text or '理由は' in text) and '。' in text and ('から' in text or 'ため' in text)


def restated_predicate(explanation):
    match = _RESTATED.fullmatch(explanation)
    return match['reason'] + match['end'] if match else None


def restated_option(action, explanation):
    """The explanation itself must name the earlier action, never just its position."""
    stated = _RESTATED.fullmatch(explanation)
    if not stated or _UNSURE.search(stated['reason']) or re.search(r'たぶん|多分|おそらく', stated['reason']):
        return None
    option = _option(None, stated['reason'], 'ので', action.rstrip('。'), diary=True, relatives=True)
    if not option:
        return None
    target = _SELF.sub('', stated['target'], count=1)
    if target == option.plain:
        return option
    # Omission may remove the recipient, route or subject of study only.
    # Keep the distinguishing method or place, including its verb.
    if travel := _TRAVEL.fullmatch(option.plain):
        short = travel['mode'] + travel['verb']
    elif contact := _CONTACT.fullmatch(option.plain) or _RELATIVE_CONTACT.fullmatch(option.plain):
        short = contact['verb']
    elif _ACTIVITY.fullmatch(option.plain):
        short = re.sub(rf'で{_NAMED_CONTEXT}を(?=(?:勉強|復習|予習|練習|学習)した$)',
                       'で', option.plain, count=1)
    else:
        return None
    return option if target == short else None


def _restated_display(text):
    match = _RESTATED.fullmatch(text)
    return restated_option(match['target'], text) if match else None


def passage(roots):
    if len(roots) == 1:
        return roots[0]['quote'].rstrip('。．.') + '。'
    if ((roots[0]['quote'].endswith('。') or roots[0]['field'] != roots[1]['field'])
            and (option := restated_option(roots[0]['quote'], roots[1]['quote']))):
        # Store both exact citations privately. Expand the abbreviated
        # subject once in the figure, leaving the unrelated event out.
        return option.plain + 'のは、' + option.reason + _RESTATED.fullmatch(roots[1]['quote'])['end'] + '。'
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
    first, second = (_read(text) or _read(text, diary=True, relatives=True)
                     or adjacent_option(text) or _restated_display(text) for text in explanations)
    if (not first or not second or first.topic != second.topic or bool(first.scene) != bool(second.scene)
            or first.ground == second.ground or _alternative_key(first.alternative) == _alternative_key(second.alternative)):
        return None
    if first.topic == '洗濯物を干した':
        # 「外」 could refer to the balcony, just as 「室内」 could mean the bathroom.
        # A more precise description alone is not a change of place.
        locations = {first.alternative, second.alternative}
        if (('屋外' in locations and locations.intersection(('ベランダ', '庭', 'テラス', 'バルコニー')))
                or ('室内' in locations and locations.intersection(('浴室', '洗面所')))
                or locations == {'ベランダ', 'バルコニー'}):
            return None
    title = first.title or first.topic + ('について相談した相手' if first.scene else '場所とその理由')
    pair = (first, second)
    summaries, details = [], []
    for i, option in enumerate(pair):
        lead = ''
        if option.scene and (not i or option.scene != first.scene):
            lead = option.scene.removesuffix('。') + 'とき、'
        summaries.append(f'{lead}{option.reason}{option.link}、{option.polite}。')
        details.append(f'{lead}{option.plain}のは、{option.ground}からです。')
    labels = [r.plain for r in pair]
    result = dict(title=title, criterion=summaries[0], description=''.join(summaries), detail=''.join(details),
                  labels=labels, contexts=[['選んだ理由', r.context] for r in pair])
    if first.topic == '洗濯物を干した':
        result.update(choice_titles=labels, choice_summaries=summaries, flow_summaries=details)
    return result
