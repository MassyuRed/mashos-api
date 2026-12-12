"""Compare independently written choices without inventing a shared motive."""

import json
import re
from collections import defaultdict
from itertools import combinations


_ACTION_IN_CONTEXT = (
    ('引き受ける範囲', re.compile(r'引き受け|請け負|受け持|担当'),
     re.compile(r'引き受け|断っ|断り|分け|限っ|絞っ|任せ|見送|回し|回す')),
    ('予定の調整', re.compile(r'予定|用事|日程|時間'),
     re.compile(r'取り下げ|取り消|減ら|見送|後回し|延期|切り上げ|やめ|ずら|空け|回し|入れず|増やさず|加えず')),
    ('対応することの切り分け', re.compile(r'作業|依頼|役割|対応|締め切り|締切|期限|担当'),
     re.compile(r'分け|分ける|区別|仕分け|振り分け')),
)
_GENERAL_OUTCOME = re.compile(
    r'(?:(?:少し|だいぶ|ようやく|やっと|気持ちが|気分が|心が))*'
    r'(?:落ち着いた|落ち着きました|ほっとした|安心した|楽になった|楽になりました|そう思った)')


def _short_text(text, size):
    return bool(text) and len(text) <= size and not re.search(r'[\r\n「」『』]', text)


def _action_text(choice):
    from .semantic_admission import _CHOICE_SELF_ACTOR

    return _CHOICE_SELF_ACTOR.sub('', choice.action.rstrip('。'), count=1)


def _reading(choice):
    action = _action_text(choice)
    context = choice.condition.rstrip('。')
    if choice.kind == 'wish_action':
        ending = '' if action.endswith(('ました', 'ませんでした')) else 'と書いています'
        return f'「{context}」という記録では、{action}{ending}。'
    if choice.kind == 'role_appraisal':
        if action.endswith(('ました', 'ませんでした')):
            return f'{context}。{action}。'
        return f'{context}。{action}と記録しています。'
    if choice.kind == 'observed_after':
        return f'{action}あと、{context}と記録しています。'
    if choice.kind in ('written_time', 'written_order'):
        ending = '' if action.endswith(('ました', 'ませんでした')) else 'と記録しています'
        timing = 'とき' if choice.kind == 'written_time' else ''
        return f'{context}{timing}は、{action}{ending}。'
    link = '' if context.endswith(('たくて', 'ために', 'ように')) else 'ため'
    if action.endswith(('ました', 'ませんでした')):
        return f'{context}{link}、{action}。'
    return f'{context}{link}、{action}と記録しています。'


def _topic(choice, fields):
    from .semantic_admission import _named_choice_object

    item = _named_choice_object((choice.condition, choice.action.rstrip('。'), choice.forms, ''))
    topics = [item[0]] if item is not None else []
    if choice.kind == 'observed_after':
        # Add the original containing the sequence, including any antecedent
        # of an omitted subject. The action itself must still adjust the topic.
        context = ''.join(fields[root['field']] for root in choice.roots)
    else:
        context = choice.condition + choice.action
    topics.extend(label for label, noun, action_family in _ACTION_IN_CONTEXT
                  if noun.search(context) and action_family.search(choice.action))
    if (choice.kind == 'observed_after'
            and re.search(r'期限|締め?切り?|予定|次回|次に|明日|後日|来週|(?:確かめ|確認す)る日', context)
            and (re.search(r'(?:範囲|箇所|対象|分)[がはを][^、。]{0,16}絞れた', choice.condition)
                 or re.search(r'だけ(?:を)?(?:書い|記し|決め|選ん|残し)', choice.action))):
        topics.append('次にすることの整理')
    return [topic for topic in topics if _short_text(topic, 24)]


def _common_statement(choice):
    statement = choice.condition.rstrip('。')
    if not _short_text(statement, 42):
        return None
    if choice.kind == 'observed_after' and not _GENERAL_OUTCOME.fullmatch(statement):
        return ('outcome', statement)
    if statement.endswith('たくて'):
        return ('purpose', statement.removesuffix('たくて') + 'たい')
    return None


_CALM_OUTCOME = re.compile(r'落ち着(?:いた(?:まま|$)|きました$|けた$|けました$|いて)')


_TOPIC_READINGS = {
    '引き受ける範囲': '引き受ける範囲について、取った行動を書いた場面が二つあります。',
    '予定の調整': '予定の入れ方を調整した場面が二つあります。',
    '対応することの切り分け': 'どちらの場面でも、対応することを分けた様子が記録されています。',
    '次にすることの整理': 'どちらの場面でも、次にすることの範囲や時期を具体的にしています。',
}


def _structure(comparison, choices):
    from .semantic_admission import _primary_structure_text_key

    scenes = []
    for choice in choices:
        action = _action_text(choice)
        context = choice.condition.rstrip('。')
        if not _short_text(action, 52) or not _short_text(context, 78):
            return None
        scenes.append((choice.roots, action, _reading(choice)))
    if comparison:
        mode, topic = comparison
        actions = [scene[1] for scene in scenes]
        if mode == 'outcome':
            title = f'{topic}と書いた二つの場面'
            criterion = f'どちらの場面でも、行動したあとに、{topic}と記録しています。'
            connection = ('SHARED_MEANING', '行動のあとに共通して記録したこと')
        elif mode == 'purpose':
            title = f'{topic}と思った二つの場面'
            criterion = f'どちらの場面でも、{topic}という目的をもって行動しています。'
            connection = ('SHARED_MEANING', '二つの行動に共通して書いた目的')
        elif mode == 'wish_action':
            title = f'{topic}と思った二つの場面'
            criterion = f'{topic}という気持ちは共通していますが、実際の行動は異なりました。'
            connection = ('CONTEXT_CONTRAST', '同じ希望に対する行動の違い')
        elif mode == 'role_appraisal':
            title = f'{topic}の捉え方と行動'
            criterion = f'{topic}をどう捉えたかと、その場で取った行動が二つの記録にあります。'
            connection = ('CONTEXT_CONTRAST', f'{topic}の捉え方の違い')
        else:
            title = f'{topic}をめぐる二つの場面'
            criterion = _TOPIC_READINGS.get(topic, f'{topic}についての選択が、二つの場面に記録されています。')
            connection = ('CONTEXT_CONTRAST', f'{topic}をめぐる選び方')
        if mode == 'topic' and actions[0] == actions[1]:
            criterion = f'二つの場面で、{actions[0]}と記録しています。'
            cases = []
            for choice in choices:
                context = choice.condition.rstrip('。')
                if choice.kind == 'observed_after':
                    cases.append(f'その後、{context}と記録した場面があります。')
                elif choice.kind in ('written_time', 'written_order'):
                    timing = 'とき' if choice.kind == 'written_time' else ''
                    cases.append(f'{context}{timing}にも、そうしたと書いています。')
                else:
                    link = '' if context.endswith(('たくて', 'ために', 'ように')) else 'ため'
                    cases.append(f'{context}{link}、そうしたと書いた場面があります。')
            description = criterion + ''.join(cases)
        elif mode in ('topic', 'role_appraisal', 'wish_action'):
            if all(choice.kind == 'observed_after' and _CALM_OUTCOME.search(choice.condition) for choice in choices):
                criterion += 'どちらの記録にも、その後の落ち着きが書かれています。'
            description = criterion + ''.join(scene[2] for scene in scenes)
        else:
            description = criterion + f'一方では{actions[0]}と、もう一方では{actions[1]}と書いています。'
        scope = 'across_records'
    else:
        topic = None
        title = scenes[0][1] + '場面'
        criterion = f'この場面では、{scenes[0][1]}と記録しています。'
        scope = 'in_this_record'
        connection = None
        context = choices[0].condition.rstrip('。')
        lead = 'その後、' if choices[0].kind == 'observed_after' else 'そのとき、'
        description = criterion + f'{lead}{context}と記録しています。'
        if choices[0].kind == 'written_order':
            description = scenes[0][2]
    if len(title) > 60 or len(description) > 360:
        return None
    visible = dict(title=title, criterion=criterion, description=description, scope=scope, node_refs=[])
    return dict(visible=visible, scenes=scenes, connection=connection,
                factor=_primary_structure_text_key(topic or title),
                comparison=len({_action_text(choice) for choice in choices}) == 2)


def ordinary_structure_candidates(prepared, material, nodes, *, consumed=(), allow_unpunctuated_reason=False,
                                  allow_written_time=False, allow_written_order=False, allow_role_appraisal=False,
                                  allow_field_time=False, allow_shared_actor=False, allow_wish_action=False):
    from .ordinary_choice_evidence import _STOPS, ordinary_choices
    from .semantic_admission import (_bound_choice, _primary_structure_origins, _primary_structure_text_key,
        _semantic_display_sentences, _semantic_v14_visible_text, _semantic_v4_view)

    source = _semantic_v4_view(prepared)
    if source.active_source_updates or source.map_correction_sources_json:
        return []
    source_material = json.loads(source.complete_choice_source_json) if source.complete_choice_source_json else material
    field_text = {number: text for number, text, *_ in source.fields}
    source_fields = {field['field']: field for field in source_material['fields']}
    original_sentences = _semantic_display_sentences(source_material)
    blocked = defaultdict(list)
    self_passages = set()
    wish_passages, disputed = set(), set()
    for node, unit, field, quote in _primary_structure_origins(material, nodes).values():
        if (node['perspective'] != 'SELF' or unit['source_mode'] in ('PERSON_WISH', 'DECIDED_PLAN')
                or unit['unknowns']):
            blocked[field['field']].append(quote)
        elif allow_shared_actor and (unit['source_mode'] == 'RECORDED'
                or field['field_path'] == 'memo' and unit['source_mode'] == 'PERSON_JUDGMENT'):
            self_passages.add((field['field'], quote.strip(_STOPS)))
        if allow_wish_action:
            # A wish is evidence of desire in the thought field only. The
            # separate action must itself have been read as a recorded fact.
            if (node['perspective'] == 'SELF' and not unit['unknowns']
                    and (unit['source_mode'] == 'RECORDED' or (field['field_path'] == 'memo'
                         and unit['source_mode'] in ('PERSON_WISH', 'PERSON_JUDGMENT')))):
                wish_passages.add((field['field'], quote.strip(_STOPS)))
            else:
                disputed.add(field['field'])
    if disputed:
        wish_passages = {passage for passage in wish_passages if passage[0] not in disputed}
    if allow_shared_actor and blocked:
        self_passages = {passage for passage in self_passages if passage[0] not in blocked}

    choices, novel_paths = [], set()
    for choice in ordinary_choices(source, source_material, allow_unpunctuated_reason=allow_unpunctuated_reason,
                                   allow_written_time=allow_written_time, allow_written_order=allow_written_order,
                                   allow_role_appraisal=allow_role_appraisal, allow_field_time=allow_field_time,
                                   self_passages=self_passages, wish_passages=wish_passages):
        # A directly qualified source may be independently readable even if
        # no earlier AI phase selected it. An explicit competing reading of
        # the performed action keeps the automatic comparison out.
        action = choice.action.rstrip('。')
        if not action or not any(action in root['quote'] for root in choice.roots):
            continue
        if any(action in quote for root in choice.roots for quote in blocked[root['field']]):
            continue
        choices.append(choice)
        home = source_fields[choice.roots[0]['field']]
        if not (choice.kind == 'reason' and all(root['field'] == home['field'] for root in choice.roots)
                and (_bound_choice(home, home['text'], original_sentences, allow_written_negative=True)
                     or any(_bound_choice(home, root['quote'], original_sentences, allow_written_negative=True)
                            for root in choice.roots))):
            novel_paths.add((choice.record, choice.action, choice.condition))

    candidates, used = [], set()
    occupied = set(consumed)
    topics, common = defaultdict(list), defaultdict(list)
    for choice in choices:
        if choice.wish_and_performed is not None:
            topics['wish_action', choice.wish_and_performed[0]].append(choice)
            continue
        if choice.role_appraisal is not None:
            topics['role_appraisal', choice.role_appraisal[0]].append(choice)
            continue
        if shared := _common_statement(choice):
            common[shared].append(choice)
        for topic in _topic(choice, field_text):
            topics['topic', topic].append(choice)
    for comparison, cases in (*topics.items(), *common.items()):
        mode, _ = comparison
        for left, right in combinations(cases, 2):
            compared = {left.record, right.record}
            same_action = _primary_structure_text_key(_action_text(left)) == _primary_structure_text_key(_action_text(right))
            same_context = _primary_structure_text_key(left.condition) == _primary_structure_text_key(right.condition)
            if (left.record == right.record or compared <= occupied or compared.intersection(used)
                    or not ({(left.record, left.action, left.condition), (right.record, right.action, right.condition)}
                            & novel_paths)
                    or (mode == 'topic' and same_context) or (mode in ('outcome', 'purpose') and same_action)
                    or (mode == 'wish_action' and left.wish_and_performed[1] == right.wish_and_performed[1])
                    or (mode == 'role_appraisal' and _primary_structure_text_key(left.role_appraisal[1])
                        == _primary_structure_text_key(right.role_appraisal[1]))):
                continue
            if (entry := _structure(comparison, (left, right))) is None:
                continue
            candidates.append(entry)
            used.update((left.record, right.record))
            break
    for choice in choices:
        if (choice.kind in ('role_appraisal', 'wish_action') or choice.record in used or choice.record in occupied
                or (choice.record, choice.action, choice.condition) not in novel_paths):
            continue
        if (entry := _structure(None, (choice,))) is None:
            continue
        candidates.append(entry)
        used.add(choice.record)
    for entry in candidates:
        visible = entry['visible']
        _semantic_v14_visible_text(prepared, (visible['title'], visible['description']),
                                   (root['quote'] for roots, *_ in entry['scenes'] for root in roots))
    return candidates
