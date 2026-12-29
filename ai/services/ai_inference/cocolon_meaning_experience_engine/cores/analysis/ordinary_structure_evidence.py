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
    if choice.kind in ('consultation_turns', 'repeated_review', 'topic_consultations', 'revised_consultations', 'quoted_speakers', 'repeated_corrections', 'scoped_corrections', 'acceptance_reasons'):
        return ''.join(root['quote'] for root in choice.roots)
    if choice.kind == 'timed_contacts':
        from .timed_contacts import passage
        return passage(choice.roots)
    if choice.kind in ('daily_alternatives', 'daily_context'):
        from .daily_alternatives import passage
        return passage(choice.roots)
    if choice.kind == 'activity_options':
        from .activity_options import passage
        return passage(choice.roots)
    if choice.kind in ('reply_sequence', 'deferred_replies', 'paired_requests'):
        from .reply_sequence import passage
        return passage(choice.roots)
    if choice.kind == 'reply_purpose':
        from .reply_purpose import passage
        return passage(choice.roots)
    if choice.kind == 'forecast':
        ending = '。' if action.endswith('ました') else 'と書いています。'
        return f'{context}ので、{action}{ending}'
    if choice.kind == 'action_reaction':
        # The complete action is already named in this sentence.
        return context if context.endswith(('！', '!')) else context + '。'
    if choice.kind in ('request_context', 'invitation_context') and len(choice.roots) == 1:
        from .ordinary_choice_evidence import _reply_explanation
        memo = choice.roots[0]['quote']
        if _reply_explanation(memo, invitation=choice.kind == 'invitation_context') == (choice.condition, choice.action):
            return memo.rstrip('。．.') + '。'
    if choice.kind in ('recorded_context', 'scene_reason', 'scene_thought', 'request_context', 'invitation_context',
                        'support_context'):
        from .ordinary_choice_evidence import _context_separator, _support_separator
        separator = _support_separator if choice.kind == 'support_context' else _context_separator
        return context + separator(context) + action + '。'
    if choice.paired_topic:
        return context + ('、' if choice.kind in ('availability_reason', 'daily_reasons', 'shared_action') else '。') + action + '。'
    if choice.setting:
        return choice.roots[0]['quote'].rstrip('。．.') + '。'
    if choice.kind == 'wish_action':
        if choice.roots[0]['field'] == choice.roots[1]['field']:
            return context + '。' + action + '。'
        ending = '' if action.endswith(('ました', 'ませんでした')) else 'と書いています'
        return f'「{context}」という記録では、{action}{ending}。'
    if choice.kind in ('role_appraisal', 'role_in_setting'):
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
    if (choice.kind == 'reason' and statement.endswith(('ために', 'できるように', 'ないように'))
            and not re.search(r'は|が|[、，,]', statement)):
        return ('written_purpose', statement)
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


def _selected_feelings(record):
    """Compare complete selections, never an average, a default or the order of selection."""
    from ...source_kernel import CANONICAL_EMOTIONS, CANONICAL_STRENGTHS

    labels = record.get('selected_emotions')
    details = record.get('emotion_details')
    if (not isinstance(labels, list) or not labels or not isinstance(details, list) or len(details) != len(labels)
            or any(label not in CANONICAL_EMOTIONS or label == '自己理解' for label in labels)
            or len(set(labels)) != len(labels)):
        return ()
    selected = {}
    for label, detail in zip(labels, details, strict=True):
        if (not isinstance(detail, dict) or detail.get('type') != label
                or detail.get('strength') not in CANONICAL_STRENGTHS):
            return ()
        selected[label] = detail['strength']
    return tuple((label, selected[label]) for label in CANONICAL_EMOTIONS if label in selected)


def _feeling_phrase(feeling, strength):
    if feeling == '平穏':
        return {'weak': '少しの穏やかさ', 'medium': '穏やかさ', 'strong': '深い穏やかさ'}[strength]
    return {'weak': '少しの', 'medium': '', 'strong': '強い'}[strength] + feeling


def _join_feelings(phrases):
    if len(phrases) == 1:
        return phrases[0]
    return '、'.join(phrases[:-1]) + 'と' + phrases[-1]


def _feeling_contrast(choices, records):
    """The two actions and wishes are already established independently of the selections."""
    from .ordinary_choice_evidence import _WISH_TIME
    from ...source_kernel import CANONICAL_STRENGTHS

    left, right = choices
    (before, first), (after, second) = (records.get(choice.record, (None, ())) for choice in choices)
    if (left.wish_and_performed != right.wish_and_performed or not before or before != after
            or not first or not second or first == second):
        return None
    mixed = len(first) > 1 or len(second) > 1
    # Only a time named in the thought distinguishes the scenes. Dates of
    # database writes cannot establish when the person acted or felt something.
    times = [match['time'] for choice in choices if (match := _WISH_TIME.match(choice.condition))]
    if len(set(times)) != 2:
        return None
    reading = left.wish_and_performed
    a, b = times
    x, y = (_join_feelings([_feeling_phrase(*item) for item in selection]) for selection in (first, second))
    common = f'{reading.wish}という気持ちも、{reading.plain_action}ことも、二つの場面で共通しています。'
    if mixed and dict(first).keys() == dict(second).keys():
        # Compare each feeling only with itself. An unchanged feeling stays
        # part of both scenes, with its own strength visible on the graph.
        stronger, names = {a: [], b: []}, []
        for (name, left_strength), (_, right_strength) in zip(first, second, strict=True):
            noun = _feeling_phrase(name, 'medium')
            names.append(noun)
            if left_strength != right_strength:
                first_stronger = CANONICAL_STRENGTHS.index(left_strength) > CANONICAL_STRENGTHS.index(right_strength)
                stronger[a if first_stronger else b].append(noun)
        contrast = '、'.join(f'{_join_feelings(items)}は{time}の記録で' for time, items in stronger.items() if items)
        difference = f'どちらの記録にも{_join_feelings(names)}があります。{contrast}より強く表れています。'
        label = '感情ごとの強さの違い'
    elif not mixed and first[0][0] == second[0][0]:
        feeling, before_strength = first[0]
        after_strength = second[0][1]
        weaker, stronger = (times if CANONICAL_STRENGTHS.index(before_strength) < CANONICAL_STRENGTHS.index(after_strength)
                            else times[::-1])
        name = _feeling_phrase(feeling, 'medium')
        difference = f'どちらの記録にも{name}があり、{weaker}よりも{stronger}の記録で強く表れています。'
        label = f'{name}の強さの違い'
    else:
        difference = f'{a}の記録には{x}が、{b}の記録には{y}が残っています。'
        label = '同じ希望と行動に伴う感情の違い'
    return common, difference, label, (f'{a}の記録にある{x}', f'{b}の記録にある{y}')


def _appraisal_key(state):
    # Spelling variants of a degree do not by themselves establish a contrast.
    state = re.sub(r'^(?:とっても|すごく|かなり)', 'とても', state)
    state = re.sub(r'^ちょっと', '少し', state)
    return (state.removesuffix('です').replace('でした', 'だった').replace('嬉し', 'うれし')
            .replace('こわ', '怖').replace('辛', 'つら'))


def _action_experience_contrast(topic, choices, records, scenes):
    from .ordinary_choice_evidence import _action_experience, _REACTION_TIME, _WISH_TIME

    states = [_action_experience(c.condition)[1]['state'] for c in choices]
    keys = [_appraisal_key(s).replace('しました', 'した').replace('なりました', 'なった')
            .replace('疲れました', '疲れた').replace('落ち着きました', '落ち着いた') for s in states]
    same_state = keys[0] == keys[1]
    selections = [records[c.record][1] for c in choices]
    if same_state:
        # Equal written reactions can still carry different selected feelings.
        # Compare the records without inferring two occasions or a time order.
        if (choices[0].kind == 'action_reaction' and choices[0].condition == choices[1].condition
                and choices[0].action == choices[1].action and all(selections) and selections[0] != selections[1]):
            labels = [_join_feelings([_feeling_phrase(*item) for item in row]) for row in selections]
            criterion = f'どちらの記録にも「{choices[0].condition}」と書いています。'
            description = criterion + f'その言葉に、一方では{labels[0]}を、もう一方では{labels[1]}を添えています。'
            if len(criterion) > 160 or labels[0] == labels[1]:
                return None
            scenes = [(roots, label, reading) for (roots, _, reading), label in zip(scenes, labels, strict=True)]
            return f'{topic}二つの記録での感情', criterion, description, '同じ言葉に添えた感情の違い', scenes
        times = {match['time'] for c in choices
                 if (match := _WISH_TIME.match(c.condition) or _REACTION_TIME.match(c.condition))}
        if (len(times) != 2 or not all(selections) or selections[0] == selections[1]
                or (choices[0].kind != 'action_reaction' and dict(selections[0]).keys() != dict(selections[1]).keys())):
            return None
    # Keep the time attached to the appraisal. Neither a timestamp nor a
    # temporal phrase in one field can date the other field's action.
    first, second = [c.condition if _WISH_TIME.match(c.condition) or _REACTION_TIME.match(c.condition) else state
                     for c, state in zip(choices, states, strict=True)]
    criterion = f'一方では「{first}」、もう一方では「{second}」と書いています。'
    if all(selections) and selections[0] != selections[1]:
        x, y = (_join_feelings([_feeling_phrase(*item) for item in selection]) for selection in selections)
        comparison = f'「{first}」と書いた記録には{x}が、「{second}」と書いた記録には{y}があります。'
        if len(comparison) <= 160:
            criterion = comparison
        elif same_state:
            return None
    if len(criterion) > 160:
        return None
    description = criterion + f'{topic}ことは、二つの記録に共通しています。'
    scenes = [(c.roots, c.condition, scene[2]) for c, scene in zip(choices, scenes, strict=True)]
    if same_state and dict(selections[0]).keys() != dict(selections[1]).keys():
        return f'{topic}二つの記録での感情', criterion, description, '同じ行動を記した場面での感情の違い', scenes
    if same_state:
        return f'{topic}二つの記録での感情の強さ', criterion, description, '同じ行動を記した場面での感情の強さの違い', scenes
    return f'{topic}二つの記録での感じ方', criterion, description, '同じ行動を記した場面での感じ方の違い', scenes


def _action_appraisal(topic, choices, records, scenes):
    """Keep the evaluation and the act separate even if they name the same activity."""
    from .ordinary_choice_evidence import _ACTION_APPRAISAL, _SELF

    states = [_ACTION_APPRAISAL.fullmatch(_SELF.sub('', c.condition, count=1))['state'] for c in choices]
    normalized = [_appraisal_key(s) for s in states]
    left, right = choices
    title = f'{topic}ことへの気持ちと行動'
    if left.forms != right.forms:
        if normalized[0] != normalized[1]:
            return None
        criterion = f'どちらの記録にも、{topic}のが{normalized[0]}とありますが、実際の行動は異なります。'
        description = criterion + f'一方では「{scenes[0][1]}」、もう一方では「{scenes[1][1]}」と書いています。'
        return title, criterion, description, '同じ気持ちを記した場面での行動の違い', scenes
    performed = _SELF.sub('', left.action, count=1).removesuffix(left.forms[1])
    if left.action.endswith(left.forms[1]):
        performed += left.forms[0]
    selections = [records[c.record][1] for c in choices]
    feelings = [_join_feelings([_feeling_phrase(*item) for item in selection]) for selection in selections if selection]
    if normalized[0] == normalized[1]:
        if (left.condition != right.condition or left.action != right.action or len(feelings) != 2
                or selections[0] == selections[1] or dict(selections[0]).keys() != dict(selections[1]).keys()):
            return None
        title = f'{topic}ことと感情の強さ'
        criterion = f'「{left.condition}」と同じ言葉で書いていても、一方の記録には{feelings[0]}が、もう一方には{feelings[1]}があります。'
        if len(criterion) > 160:
            return None
        label = '同じ言葉で記した場面での感情の強さの違い'
        scenes = [(roots, feeling, reading) for (roots, _, reading), feeling in zip(scenes, feelings, strict=True)]
    else:
        criterion = f'{topic}ことについて、一方では「{states[0]}」、もう一方では「{states[1]}」と書いています。'
        if len(feelings) == 2 and selections[0] != selections[1]:
            comparison = f'{topic}ことについて、「{states[0]}」と書いた記録には{feelings[0]}が、「{states[1]}」と書いた記録には{feelings[1]}があります。'
            if len(comparison) <= 160:
                criterion = comparison
        label = '同じ行動に対する気持ちの違い'
        scenes = [(c.roots, c.condition, scene[2]) for c, scene in zip(choices, scenes, strict=True)]
    description = criterion + f'{performed}ことは、二つの記録に共通しています。'
    return title, criterion, description, label, scenes


def bind_distinct_scene_titles(nodes, comparisons):
    """Distinguish repeated captions using the verified difference between two scenes.

    The graph still rejects duplicate nodes. Match both original passages
    to each scene so a label never migrates to another record or partial quote.
    """
    for entry in comparisons:
        scenes = entry['scenes']
        if len(scenes) != 2 or scenes[0][1] == scenes[1][1]:
            continue
        if entry.get('different_strengths'):
            if scenes[0][2] != scenes[1][2]:
                continue
        elif not entry.get('memo_wish_outcomes') and not entry.get('shared_action'):
            continue
        matched = []
        for roots, title, _ in scenes:
            expected = {(r['field'], r['quote']) for r in roots}
            owners = [node for node in nodes if node['perspective'] == 'SELF'
                      and {(r['field'], r['quote']) for unit in node['units'] for r in unit['evidence']} == expected]
            if len(owners) != 1:
                break
            # A copied shared wish is not a statement of what happened. Only
            # replace that exact caption, and only when the same node cites
            # both sentences of the original memo, including the outcome.
            if (entry.get('memo_wish_outcomes')
                    and owners[0]['title'].rstrip('。．.') != roots[0]['quote'].rstrip('。．.')):
                break
            matched.append((owners[0], title, roots))
        if len(matched) == 2 and matched[0][0]['title'] == matched[1][0]['title']:
            for node, title, roots in matched:
                # An empty reading otherwise falls back to the first line
                # (the wish), losing the separately recorded outcome again.
                if entry.get('memo_wish_outcomes') and not node['meaning']:
                    node['meaning'] = '\n'.join(r['quote'] for r in roots)
                node['title'] = title


def _context_key(text):
    """Register, a diary date or a contraction alone is not a new circumstance."""
    from .ordinary_choice_evidence import _DIARY_TIME, _PAST_STATE, _CONTINUING_STATE, _SELF
    key = _SELF.sub('', _DIARY_TIME.sub('', text, count=1), count=1)
    key = _PAST_STATE.sub(lambda m: m[0][:-1] + 'いた', key)
    key = _CONTINUING_STATE.sub(lambda m: m[0][:-1] + 'いた', key)
    key = re.sub(r'なくて$', 'なかった', key)
    key = key.replace('がありませんでした', 'がなかった').replace('がありました', 'があった')
    key = re.sub('(て|で)いました$', r'\1いた', key)
    key = re.sub('(て|で)います$', r'\1いる', key)
    key = re.sub('になりました$', 'になった', key)
    return re.sub('たかった$', 'たい', _appraisal_key(key))


def _related_comparison(actions, conditions, *, activity=None):
    """Reconstruct the exact two branches identically for storage and display."""
    from .ordinary_choice_evidence import (
        _COMMON_REASON_EDGE, _EVENT_SELECTION_EDGE, _ACTIVITY_VISIT, _saved_context_parts, _context_action,
    )
    parts = [_saved_context_parts(t) for t in conditions]
    acts = [_context_action(action) for action in actions]
    if not all(parts) or not all(acts):
        return None
    a, b = parts
    x, y = acts
    same = _context_key(a[1]) == _context_key(b[1])
    if activity:
        events = [_ACTIVITY_VISIT.fullmatch(action) for action in actions]
        if (not all(events) or any(e['name'] != activity for e in events)
                or bool(events[0]['visit']) == bool(events[1]['visit'])):
            return None
        title = activity + 'についての二つの選択'
    elif x[0] == y[0] and x[1] != y[1] and same:
        title = x[0] + 'かどうか'
    else:
        return None
    if same:
        # Distinct earlier considerations and the *same* fully quoted
        # reason. A date, inflection or wish alone cannot supply a fork.
        if not (a[2] and b[2] and a[0] and b[0] and a[1] == b[1] and _context_key(a[0]) != _context_key(b[0])):
            return None
        criterion = f'{x[2][0]}ときも、{y[2][0]}ときも、理由に挙げたのは「{a[1]}」です。'
        description = criterion + f'一方には「{a[0]}」、もう一方には「{b[0]}」という事情がありました。'
        detail = (f'どちらも「{a[1]}」と考えて選んでいます。'
                  f'「{a[0]}」と書いたときは{x[2][1]}。一方、「{b[0]}」と書いたときは{y[2][1]}。')
        edge = _COMMON_REASON_EDGE
    else:
        sentences = [f'{t}、{act[2][1]}。' if p[2] else f'「{action}」と書いた記録には「{t}」とあります。'
                     for action, t, act, p in zip(actions, conditions, acts, parts, strict=True)]
        criterion = sentences[0]
        description = '一方、'.join(sentences)
        detail = description
        if a[2] and b[2]:
            detail = (f'{x[2][0]}理由は「{a[1]}」、{y[2][0]}理由は「{b[1]}」です。'
                      + ''.join(f'{act[2][0]}ときは「{p[0]}」とも書いています。'
                                for act, p in zip(acts, parts, strict=True) if p[0]))
            if (a[0] and b[0] and _context_key(a[0]) == _context_key(b[1])
                    and _context_key(b[0]) == _context_key(a[1])):
                detail = (f'二つの場面には同じ二つの事情があり、選んだ理由が入れ替わっています。'
                          f'{x[2][0]}理由は「{a[1]}」、{y[2][0]}理由は「{b[1]}」です。')
        edge = _EVENT_SELECTION_EDGE
    if len(criterion) > 160 or max(len(detail), len(description)) > 360:
        return None
    return title, criterion, description, edge, detail, '選んだ理由' if a[2] and b[2] else '一緒に書いたこと'


def _scene_reason_comparison(actions, thoughts):
    """Keep each setting, reason and outcome together, even for the same action."""
    from .ordinary_choice_evidence import (
        _ACTIVITY_VISIT, _PERSONAL_WEIGHING, _FORECAST, _scene_action, _scene_reason, _CONSIDERED_OPTION,
    )

    steps = [_scene_reason(t, deliberation=True) for t in thoughts]
    choices = [_scene_action(a) for a in actions]
    if not all(steps) or not all(choices):
        return None
    (first, left, link), (second, right, other_link) = steps
    if bool(link) != bool(other_link):
        return None
    x, y = choices
    labels = [s.removesuffix('では') if s.endswith('では') else s[:-1] for s in (first, second)]
    settings = [re.sub(r'時$', 'とき', label.replace('ひとり', '一人').replace('ふたり', '二人'))
                for label in labels]
    if settings[0] == settings[1]:
        return None
    activity = None
    if x[0] != y[0]:
        # A diary can say "went" and "missed" for the same activity.
        # Never relabel going to an event as participating in it.
        visits = [_ACTIVITY_VISIT.fullmatch(a) for a in actions]
        if (not all(visits) or visits[0]['name'] != visits[1]['name']
                or bool(visits[0]['visit']) == bool(visits[1]['visit'])):
            return None
        activity = visits[0]['name']
    repeated = not activity and x[1] == y[1]
    common = _context_key(left) == _context_key(right)
    options = [_CONSIDERED_OPTION.fullmatch(s) for s in (left, right)]
    same_option = all(options) and options[0]['option'] == options[1]['option']
    if (repeated and (x[2] != y[2] or common or same_option)) or (common and left != right):
        return None
    if repeated:
        title = x[2][0] + '二つの場面'
    elif activity:
        title = activity + 'についての二つの選択'
    elif x[1] is None or y[1] is None:
        title = x[0].removesuffix('を引き受ける') + 'への返事'
    else:
        title = x[0] + 'かどうか'
    if not repeated:
        labels = actions
    forecasts = [_FORECAST.fullmatch(reason) for reason in (left, right)]
    criterion = f'{thoughts[0]}、{x[2][1]}。'
    description = criterion + f'一方、{thoughts[1]}、{y[2][1]}。'
    caption = f'{first}{x[2][1]}。一方、{second}{y[2][1]}。'
    if repeated:
        caption = f'{first}「{left}」、{second}「{right}」と理由を挙げています。'
    if not link:
        # An option was considered. Without an explicit causal link, it
        # is neither the reason for the decision nor the decision itself.
        caption = f'{first}、{x[2][1]}。一方、{second}、{y[2][1]}。'
        criterion = caption
        description = criterion + (f'どちらにも「{left}」と書いています。' if common else
                                   f'そのときのことを、{first}「{left}」、{second}「{right}」と書いています。')
        if same_option:
            detail = f'どちらの場面でも「{options[0]["option"]}か」と考えました。実際に選んだ行動は異なります。' + caption
        elif common:
            detail = f'二つの場面に共通するのは「{left}」ということです。実際の行動は異なります。' + caption
        elif repeated:
            detail = (f'どちらも{x[2][1]}。同じ行動でも、考えていたことには違いがあります。'
                      f'{first}「{left}」、{second}「{right}」と書いています。')
        else:
            detail = f'{first}「{left}」、{second}「{right}」と書いています。' + caption
    elif any(forecasts) and not common:
        # Name the source of the prediction. The text must not turn a
        # consequence the writer imagined into another person's reaction.
        sentences = []
        for (scene, reason, _), act, prediction in zip(steps, choices, forecasts, strict=True):
            if prediction:
                forecast = re.sub(r'と(?:思った|考えた)$', '', reason)
                sentences.append(f'{scene}、{prediction["person"]}への影響に目を向けました。'
                                 f'「{forecast}」と考え、{act[2][1]}。')
            elif re.search('[いきぎしじちにひびみりえけげせぜてでねべめれ]たかった$', reason):
                sentences.append(f'{scene}、{reason[:-4]}たいという思いから、{act[2][1]}。')
            else:
                sentences.append(f'{scene}、「{reason}」という理由で、{act[2][1]}。')
        detail = '一方、'.join(sentences)
    elif repeated:
        detail = f'どちらも{x[2][1]}。その理由は場面によって違います。' + caption
    elif common:
        detail = f'二つの場面で選んだ行動は違いますが、理由はどちらも「{left}」です。' + caption
    elif _PERSONAL_WEIGHING.fullmatch(left) or _PERSONAL_WEIGHING.fullmatch(right):
        detail = (f'{first}、{x[2][0]}理由として「{left}」と書いています。'
                  f'一方、{second}、{y[2][0]}理由に「{right}」を挙げています。')
    else:
        detail = (f'{first}「{left}」と書いています。これが{x[2][0]}理由です。'
                  f'一方、{second}「{right}」という理由で{y[2][1]}。')
    if max(len(criterion), len(caption)) > 160 or max(len(description), len(detail)) > 360:
        return None
    return dict(title=title, criterion=criterion, description=description, labels=labels, detail=detail, caption=caption,
                linked=bool(link))


def _shared_reply_basis(reply):
    """An explicit commitment or aim can apply across otherwise unrelated topics."""
    from .ordinary_choice_evidence import _INVITATION_SCHEDULE, _schedule_basis

    if not reply.link or reply.earlier or reply.considered:
        return None
    reason = reply.thought
    if (reason.endswith('たかった') and len(reason) >= 8
            or _INVITATION_SCHEDULE.fullmatch(reason) or _schedule_basis(reason)
            or re.fullmatch(r'(?:[一-鿿々ァ-ヺー]{1,12}との?)?(?:予定|先約|約束|用事|仕事)'
                            r'が(?:あった|なかった|入っていた|空いていた)', reason)):
        return reason
    return None


def _reply_grounds(reply):
    from .ordinary_choice_evidence import _reply_ground

    if reply.grounds:
        return reply.grounds
    if reply.link and not (reply.earlier or reply.considered) and (ground := _reply_ground(reply.thought)):
        return (ground,)
    return ()


def _request_comparison(actions, thoughts, *, invitation=False, saved_pair_lead=False, explained=False):
    """Read both requests again before describing or displaying either reply."""
    from .ordinary_choice_evidence import (
        _CONSIDERED_OPTION, _FORECAST, _RESPONSE_THOUGHT, _invitation_choice, _request_reply, _schedule_basis,
    )

    pair = [_request_reply(t, a, invitation=invitation) for t, a in zip(thoughts, actions, strict=True)]
    if not all(pair):
        return None
    x, y = pair
    same_task = x.target == y.target
    same_reason = bool(x.link and y.link and x.thought == y.thought
                       and not (x.prior or y.prior or x.considered or y.considered or x.earlier or y.earlier))
    # Across topics, compare the words of both explicit reasons. An
    # earlier wish or an incidental remark does not supply a reason.
    basis, other = _shared_reply_basis(x), _shared_reply_basis(y)
    common_schedule = None
    common = []

    def reasons(items):
        if len(items) > 2:
            return '、'.join(items[:-1]) + '、そして' + items[-1]
        return 'と、'.join(items)

    extended = x.extended or y.extended
    changed_with_reasons = any(r.earlier and r.grounds for r in pair)
    if x.grounds or y.grounds:
        # Only compare the shared reasons. Never assign one scene's
        # extra circumstance to the other, even for identical replies.
        if x.considered or y.considered or ((x.earlier or y.earlier) and not (changed_with_reasons or extended)):
            return None
        other_grounds = _reply_grounds(y)
        common = [g for g in _reply_grounds(x) if g in other_grounds]
        # For the same invitation or request we can follow each change
        # of reply even when the final reasons have nothing in common.
        if not common and not ((changed_with_reasons or extended) and same_task and x.link and y.link):
            return None
        common_schedule = reasons(common)
    elif basis and other and basis != other:
        schedule = _schedule_basis(basis)
        if schedule and schedule == _schedule_basis(other):
            common_schedule = schedule
    if not same_task and not (common_schedule or basis and basis == other):
        return None
    # Keep the existing cross-task purpose wording stable when reading
    # older maps. Other pairs need each scene, including competing wishes.
    show_both_topics = not same_task and (invitation or x.prior or y.prior or not x.thought.endswith('たかった'))
    events = [re.sub('ました$', 'た', r.event) for r in pair]
    same_event = events[0] == events[1]
    repeated = (_invitation_choice(x.forms) == _invitation_choice(y.forms) if invitation else x.forms == y.forms)
    same_words = _context_key(x.thought) == _context_key(y.thought)
    qualified = common and (x.prior != y.prior or x.modifier != y.modifier or x.earlier != y.earlier)
    if extended and set(x.grounds) == set(y.grounds):
        # Changing punctuation or reordering the same reasons is not a
        # second decision point.
        same_words = True
    if same_event and (not (x.thought or y.thought) or repeated and same_words and not qualified):
        return None
    if invitation:
        title = x.target + 'に誘われたときの選択' if same_task else f'{x.target}の誘いと{y.target}の誘い'
    else:
        title = x.target + 'を頼まれたときの返事' if same_task else '違う依頼に返事をしたときの共通点'
    labels = actions
    if repeated:
        if not same_event:
            labels = events
        elif qualified and same_words:
            # A different wish or timing can be the only distinction
            # between otherwise identical replies. Keep the original span.
            if x.modifier == y.modifier:
                labels = [t.split('。', 1)[-1].removesuffix(r.link) for r, t in zip(pair, thoughts, strict=True)]
        else:
            labels = [r.thought for r in pair]
    if not all(_short_text(t, 52) for t in labels) or labels[0] == labels[1]:
        return None

    # A shared role need not refer to the same individual. Describe the
    # two occasions without assigning a fixed rule to the writer.
    lead = f'どちらも、{events[0]}場面です。' if same_event else ''
    # The opening statement can be read on its own, including from a
    # short edge description. Introduce the other occasion only with it.
    repeated_schedule = repeated and common_schedule
    standalone = (same_event and not saved_pair_lead
                  and (x.considered or y.considered or x.earlier or y.earlier or repeated_schedule))
    if standalone:
        lead = events[0] + 'とき、'
    contrast = '別のときには、' if standalone else '一方、'
    if standalone and repeated_schedule:
        contrast = 'もう一つの記録でも、'
    elif show_both_topics and repeated:
        contrast = ''
    # An identical consideration can explain one reply yet be only
    # background to the other. Require the literal clause in both notes.
    shared = ''
    if same_event and not repeated and x.link and y.link and x.thought != y.thought:
        shared = next((r.prior for r, other in ((x, y), (y, x))
                       if r.prior and r.prior == other.thought), '')

    def topic_lead(event):
        return event + ('とき、' if 'では' in event else 'ときは、')

    def initial_reply(reply):
        return '断りました' if reply == '断った' else reply[:-1] + 'ました'

    summary, details, contexts, choices = [], [], [], []
    for event, r, written in zip(events, pair, thoughts, strict=True):
        first = '' if same_event else event + 'とき、'
        scene = '' if same_event else event[:-1] + 'ました。'
        reason, (plain, polite) = r.thought, r.forms
        # The app draws causal branches only when both nodes carry the
        # same label and a literal part of their own explanation. Keep the
        # complete request in each branch if it distinguishes the two.
        context = ['一緒に書いたこと', written]
        choices.append(first + r.modifier + polite + '。')
        if r.earlier:
            initial = initial_reply(r.earlier)
            pause = '、' if r.grounds else ''
            summary.append(f'{first}最初は{initial}が、{reason}{r.link}{pause}{r.modifier}{polite}。')
            if r.grounds:
                why = reasons(r.grounds)
                details.append(f'{first}いったん{initial}。その後、{r.modifier}{plain}理由は、{why}です。')
            else:
                details.append(f'{first}いったん{initial}。その後、{r.modifier}{plain}のは、{reason}からです。')
            context = ['選んだ理由', reason]
        elif r.considered:
            # A possibility is not a decision. Only the reason after the
            # contrast is causal. Keep the original span in the diagram.
            summary.append(f'{first}「{r.considered}か」と考えましたが、{reason}{r.link}、{r.modifier}{polite}。')
            initial = f'{first}「{r.considered}か」と考えました。'
            if r.modifier == '今回は':
                details.append(f'{initial}今回は{polite}。{reason}からです。')
            else:
                details.append(f'{initial}{r.modifier}{plain}のは、{reason}からです。')
            context = ['選んだ理由', reason]
        elif r.link:
            cause = f'{r.prior}けれど、{reason}' if r.prior else reason
            if show_both_topics:
                pause = '、' if extended or explained else ''
                summary.append(f'{topic_lead(event)}{cause}{r.link}{pause}{r.modifier}{polite}。')
            else:
                summary.append(first + cause + r.link + '、' + r.modifier + polite + '。')
            if r.extended:
                wish = f'{r.prior}けれど、' if r.prior else ''
                if len(r.grounds) == 2:
                    details.append(f'{first}{wish}{r.modifier}{plain}のは、{reason}からです。')
                else:
                    details.append(f'{first}{wish}{r.modifier}{plain}理由は、{reasons(r.grounds)}です。')
            elif r.prior:
                earlier = '' if r.prior == shared else r.prior + 'けれど、'
                details.append(f'{first}{earlier}{r.modifier}{plain}のは、{reason}からです。')
            elif invitation and re.search('(?:会い|行き|見|話し|遊び|休み|楽しみ|帰り|寝|食べ|聞き)たかった$', reason):
                details.append(f'{first}{reason[:-4]}たいという気持ちから、{r.modifier}{polite}。')
            elif _FORECAST.fullmatch(reason):
                expectation = re.sub(r'と(?:思った|考えた)$', '', reason)
                details.append(f'{first}「{expectation}」と考え、{r.modifier}{polite}。')
            else:
                if r.modifier == '今回は':
                    details.append(f'{scene}今回は{polite}。{reason}からです。')
                else:
                    details.append(f'{scene}{r.modifier}{plain}のは、{reason}からです。')
            context = ['選んだ理由', reason if same_event or r.prior else written.removesuffix(r.link)]
        elif reason:
            summary.append(f'{first}{r.modifier}{polite}。「{reason}」とも書いています。')
            option = _CONSIDERED_OPTION.fullmatch(reason)
            considered = (f'「{option["option"]}か」と考えました。' if option else f'「{reason}」と書いています。')
            details.append(first + considered + ('今回は' if r.modifier == '今回は' else '実際には' + r.modifier) + polite + '。')
        else:
            summary.append(choices[-1])
            details.append(choices[-1])
        contexts.append(context)
    criterion = lead + summary[0]
    description = criterion + contrast + summary[1]
    same_reply = x.forms == y.forms and not (x.prior or y.prior or x.modifier or y.modifier)
    flow_titles = actions
    if common:
        # A first reply belongs in the account of the scene, never in
        # the causal arrow pointing to the writer's final choice.
        contexts = [['選んだ理由', r.thought if r.earlier else t.removesuffix(r.link)]
                    for r, t in zip(pair, thoughts, strict=True)]
        detail = f'二つの記録に共通する理由は、{common_schedule}です。'
        all_shared = len(common) == len(x.grounds) == len(y.grounds)
        if same_reply and all_shared and x.earlier and y.earlier:
            first, second = (initial_reply(r.earlier) for r in pair)
            # If both reasons and the outcome match, the final reply
            # alone would make the two branches indistinguishable.
            if x.earlier != y.earlier:
                flow_titles = [f'最初は{r.earlier}が、その後{r.forms[0]}' for r in pair]
            elif not same_event:
                flow_titles = [f'{event}ときは{r.forms[0]}' for event, r in zip(events, pair, strict=True)]
            if same_event:
                detail = f'{events[0]}二つの場面で、どちらも最終的には{x.forms[1]}。'
                if first == second:
                    detail += f'どちらも最初は{first}。'
                else:
                    detail += f'最初の返事は異なり、一方では{first}が、もう一方では{second}。'
            else:
                detail = f'{topic_lead(events[0])}最初に{first}。{topic_lead(events[1])}最初に{second}。'
                detail += f'どちらも最終的には{x.forms[1]}。'
            detail += f'共通する理由は、{common_schedule}です。'
        elif same_reply and all_shared and not (x.earlier or y.earlier):
            occasions = (f'{events[0]}二つの場面で、どちらも' if same_event
                         else f'{events[0]}ときも、{events[1]}ときも、')
            detail += occasions + x.forms[1] + '。'
        else:
            if same_event:
                detail = f'{events[0]}二つの場面に共通する理由は、{common_schedule}です。'
            leads = ('一方では、', 'もう一方では、') if same_event else [topic_lead(event) for event in events]
            for start, r in zip(leads, pair, strict=True):
                extra = [g for g in r.grounds if g not in common]
                wish = f'{r.prior}けれど、' if r.prior else ''
                circumstance = f'{extra[-1]}もあって、' if extra else ''
                if len(extra) > 1:
                    circumstance = reasons(extra[:-1]) + 'に加え、' + circumstance
                first_reply = f'最初は{initial_reply(r.earlier)}が、' if r.earlier else ''
                detail += start + first_reply + wish + circumstance + r.modifier + r.forms[1] + '。'
    elif common_schedule and same_event and same_reply:
        detail = f'{events[0]}ときの二つの記録では、どちらも{common_schedule}を理由に{x.forms[1]}。'
    elif show_both_topics:
        # Preserve the distinguishing event and what the person wanted
        # before the shared condition, on the same branch as the reply.
        contexts = [['選んだ理由', t.removesuffix(r.link)] for r, t in zip(pair, thoughts, strict=True)]
        views = [topic_lead(event) + (f'{r.prior}けれど' if r.prior else '') + r.modifier + r.forms[1] + '。'
                 for event, r in zip(events, pair, strict=True)]
        if common_schedule and invitation and same_reply:
            detail = f'{events[0]}ときも、{events[1]}ときも、{common_schedule}を理由に{x.forms[1]}。'
        elif common_schedule:
            # The two records refer to a similar circumstance, not
            # necessarily the same appointment or the same calendar day.
            detail = f'どちらも、{common_schedule}を理由に挙げています。' + ''.join(views)
        else:
            detail = f'どちらの記録でも「{x.thought}」ことを理由に挙げています。' + ''.join(views)
    elif same_reason:
        subject = '選択' if invitation else '返事'
        detail = lead + '一方、'.join(choices) + f'どちらの{subject}にも「{x.thought}」という理由がありました。'
    else:
        if shared:
            lead = f'{events[0]}ときの記録には、どちらにも「{shared}」とあります。'
        elif repeated_schedule:
            lead = f'{events[0]}ときの二つの記録では、' if same_event else ''
            lead += f'どちらも{common_schedule}を理由に挙げています。'
            contrast = 'もう一つの記録では、' if same_event else ''
        elif repeated and x.link and y.link and _context_key(x.thought) != _context_key(y.thought):
            if standalone:
                lead = f'{events[0]}二つの場面で、どちらも{x.forms[1]}。その理由は場面によって違います。'
            else:
                lead += f'どちらも{x.forms[1]}。その理由は場面によって違います。'
        elif (not repeated and x.link and y.link and same_event and not (x.considered or y.considered)
              and any(re.fullmatch(r'(?:予定が空いていた|(?:先約|予定|用事)がなかった)', r.thought) for r in pair)
              and any(re.fullmatch(r'(?:[一-鿿々ァ-ヺー]{1,12}との?)?(?:予定|先約|約束|用事)'
                                   r'(?:が(?:あった|入っていた)|を(?:守り|優先し|大切にし)たかった)', r.thought) for r in pair)):
            lead = events[0] + ('とき、予定の違いで選択が分かれました。' if invitation else 'とき、予定の違いで返事が分かれました。')
        if contrast == '別のときには、' and y.extended and not (y.prior or y.earlier):
            contrast = '別のときに'
        detail = lead + contrast.join(details)
        # Keep a stated duty or expectation inside the person's own words.
        # A repeated answer can conceal two different decision points.
        if (not invitation and repeated and same_event and x.link and y.link
                and not (x.considered or y.considered or x.prior or y.prior or x.modifier or y.modifier)
                and any(_RESPONSE_THOUGHT.fullmatch(r.thought) for r in pair)):
            detail = (f'{events[0]}二つの場面で、どちらも{x.forms[1]}。'
                      f'同じ返事でも、理由は「{x.thought}」と「{y.thought}」でした。')
    if (explained and x.link and y.link and not common and not common_schedule
            and not any(r.earlier or r.considered or r.prior for r in pair)):
        # Keep each reason beside the occasion where the writer gives
        # it. The reader should not need to align two lists by position.
        if (not invitation and repeated and same_task and not same_event
                and not (x.modifier or y.modifier) and x.forms[0] in ('引き受けた', '断った')
                and x.thought != y.thought and all(x.target + 'を' in e for e in events)):
            short = [e.replace(x.target + 'を', '', 1) for e in events]
            title = f'{x.target}を{x.forms[0]}理由'
            criterion = f'{x.target}を{x.forms[0]}二つの場面で、理由に違いがありました。'
            description = (criterion + f'{short[0]}ときは「{x.thought}」と、'
                           f'{short[1]}ときは「{y.thought}」と書いています。')
            sentences = []
            for event, r in zip(events, pair, strict=True):
                if _RESPONSE_THOUGHT.fullmatch(r.thought) and r.thought.endswith('と思った'):
                    sentences.append(f'{topic_lead(event)}「{r.thought[:-4]}」と考えて{r.forms[1]}。')
                elif r.thought.endswith('たかった'):
                    sentences.append(f'{topic_lead(event)}{r.thought[:-4]}たいという気持ちで{r.forms[1]}。')
                else:
                    sentences.append(f'{event}ときに{r.forms[0]}のは、{r.thought}からです。')
            detail = ''.join(sentences)
        elif same_event and not repeated:
            criterion = f'{events[0]}とき、{x.thought}ので、{x.modifier}{x.forms[1]}。'
            description = criterion + f'別のときは、{y.thought}ので、{y.modifier}{y.forms[1]}。'
            detail = (f'{events[0]}とき、{x.modifier}{x.forms[0]}のは、{x.thought}からです。'
                      f'別のときに{y.modifier}{y.forms[0]}のは、{y.thought}からです。')
    if extended or explained and x.link and y.link:
        # The event belongs in the heading, outside the reason arrow.
        # Keep the literal reason, excluding any earlier wish or answer.
        contexts = [['選んだ理由', r.thought] for r in pair]
        flow_titles = []
        for event, r in zip(events, pair, strict=True):
            heading = '' if same_event else f'{event}ときは'
            if explained and not same_event and not r.earlier and event.endswith(('頼まれた', '依頼された', '誘われた')):
                heading = event[:-1] + 'て'
            if r.earlier:
                heading += f'最初は{r.earlier}が、その後' if same_event else f'、{r.earlier}後で'
            elif same_event and repeated and r.prior:
                heading += f'{r.prior}けれど、'
            flow_titles.append(heading + r.modifier + r.forms[0])
    if len(criterion) > 160 or max(len(description), len(detail)) > 360:
        return None
    return dict(title=title, criterion=criterion, description=description, labels=labels, detail=detail,
                contexts=contexts, flow_titles=flow_titles)


def _support_background_sentence(text):
    # Restricted to the complete state predicates admitted by _support_background.
    for suffix, ending in (('と思った', 'と思いました'), ('と考えた', 'と考えました'), ('と感じた', 'と感じました')):
        if text.endswith(suffix):
            return f'「{text.removesuffix(suffix)}」{ending}。'
    for suffix, ending in (('そうになかった', 'そうにありませんでした'),
                           ('があまりなかった', 'があまりありませんでした'), ('があった', 'がありました'),
                           ('がなかった', 'がありませんでした'), ('だった', 'でした')):
        if text.endswith(suffix):
            return text.removesuffix(suffix) + ending + '。'
    return text + 'です。'


def _support_comparison(actions, thoughts):
    """Compare approaches without inferring that asking changed the outcome."""
    from .ordinary_choice_evidence import _support_step

    steps = [_support_step(t, a) for t, a in zip(thoughts, actions, strict=True)]
    if not all(steps):
        return None
    x, y = steps
    if x.solo == y.solo:
        return None
    # Two named settings, the same named difficulty or an identical
    # written aim can anchor this comparison. A category alone cannot.
    task = x.scene.endswith('。') and x.scene == y.scene
    settings = x.scene.endswith('は') and y.scene.endswith('は')
    shared = x.link and y.link and x.thought == y.thought
    purpose = all(r.link in ('ために', 'ように', 'たくて') for r in steps)
    if not (task or settings or shared and len(x.thought) >= 8 and (purpose or x.thought.endswith('たかった'))):
        return None
    if x.scene != y.scene and (x.scene.endswith('。') or y.scene.endswith('。')):
        return None
    if x.scene == y.scene and not (x.thought or y.thought):
        return None
    title = f'{x.forms[0]}ときと{y.forms[0]}とき'
    if not _short_text(title, 60):
        return None
    lead = f'どちらも、{x.scene[:-1]}ときのことです。' if task else ''
    with_background = any(r.background for r in steps)
    summaries, details, choices, contexts = [], [], [], []
    for step, written in zip(steps, thoughts, strict=True):
        scene = '' if task else step.scene
        first = scene + '、' if scene else ''
        reason, (plain, polite) = step.thought, step.forms
        if step.background:
            first += _support_background_sentence(step.background)
        choices.append((first if step.background else scene) + polite + '。')
        if step.link:
            cause = written.removeprefix(step.scene).lstrip('、，, ').removeprefix(step.background + '。')
            summaries.append(first + cause + '、' + polite + '。')
            if step.link == 'たくて':
                details.append(f'{first}{reason[:-3]}たいという思いから、{polite}。')
            elif step.link in ('ために', 'ように'):
                details.append(f'{first}{plain}のは、{reason.removesuffix("に")}です。' if step.link == 'ために'
                               else f'{first}「{reason}」と考え、{polite}。')
            else:
                details.append(f'{first if step.background else scene}{polite}。{reason}からです。')
            # Retain the setting when it distinguishes two otherwise
            # identical reasons in the app's two branches.
            branch = written[:-2] if step.link in ('から', 'ので') else written
            # A circumstance in a separate sentence is not a causal link.
            contexts.append(['行動の目的' if purpose else '選んだ理由', branch if scene and not with_background else reason])
        elif reason:
            summaries.append(f'{first}{polite}。「{reason}」とも書いています。')
            details.append(f'{first}「{reason}」と書いています。そのときの行動は「{plain}」です。')
            contexts.append(['一緒に書いたこと', written])
        else:
            summaries.append(first + polite + '。')
            details.append(choices[-1])
            contexts.append(['場面', written[:-1]])
    criterion = lead + summaries[0]
    description = criterion + '一方、' + summaries[1]
    detail = lead + '一方、'.join(details)
    if shared:
        if x.link == 'たくて':
            common = f'どちらも、{x.thought[:-3]}たいという思いから選んだ行動です。'
        elif x.link == 'ために':
            common = f'どちらも、{x.thought[:-1]}です。'
        elif purpose:
            common = f'どちらの場面でも「{x.thought}」と考えて行動しました。'
        else:
            common = f'どちらも「{x.thought}」と同じ理由を挙げています。'
        if with_background and all(r.background for r in steps):
            # Put the shared reason next to both actions. The earlier context
            # is reported independently, never joined with ので or から.
            actions_line = f'{x.scene}{x.forms[1][:-3]}、{y.scene}{y.forms[1]}。'
            if x.thought.endswith('たかった'):
                common = f'進め方は違っても、どちらにも「{x.thought}」という思いがありました。'
            notes = [r.scene + _support_background_sentence(r.background) for r in steps]
            detail = actions_line + common + '一方、'.join(notes)
        else:
            detail = lead + '一方、'.join(choices) + common
    if len(criterion) > 160 or max(len(description), len(detail)) > 360:
        return None
    return dict(title=title, criterion=criterion, description=description, labels=actions, detail=detail, contexts=contexts)


def _paired_context(mode, topic, choices, records, scenes):
    """Contrast only the distinction actually expressed in the two original pairs."""
    from .ordinary_choice_evidence import _REPLY_REASON, _EVENT_STATE, _forecast_parts
    from .semantic_admission import _named_choice_object

    left, right = choices
    if mode in ('activity_options', 'reply_sequence', 'timed_contacts', 'consultation_turns', 'repeated_review', 'topic_consultations', 'revised_consultations', 'quoted_speakers', 'repeated_corrections', 'scoped_corrections', 'acceptance_reasons', 'deferred_replies', 'paired_requests'):
        if mode == 'paired_requests':
            from .paired_requests import REQUESTS_EDGE as edge, comparison
        elif mode == 'deferred_replies':
            from .deferred_replies import DEFERRED_EDGE as edge, comparison
        elif mode == 'acceptance_reasons':
            from .acceptance_reasons import ACCEPTANCE_EDGE as edge, comparison
        elif mode == 'scoped_corrections':
            from .scoped_corrections import SCOPED_EDGE as edge, comparison
        elif mode == 'repeated_corrections':
            from .repeated_corrections import CORRECTION_EDGE as edge, comparison
        elif mode == 'quoted_speakers':
            from .quoted_speakers import SPEAKER_EDGE as edge, comparison
        elif mode == 'revised_consultations':
            from .revised_consultations import REVISION_EDGE as edge, comparison
        elif mode == 'topic_consultations':
            from .consultation_topics import TOPIC_EDGE as edge, comparison
        elif mode == 'repeated_review':
            from .repeated_review import REVIEW_EDGE as edge, comparison
        elif mode == 'consultation_turns':
            from .consultation_turns import CONSULT_EDGE as edge, comparison
        elif mode == 'timed_contacts':
            from .timed_contacts import CONTACT_EDGE as edge, comparison
        elif mode == 'activity_options':
            from .activity_options import OPTION_EDGE as edge, comparison
        else:
            from .reply_sequence import SEQUENCE_EDGE as edge, comparison
        originals = [s[2] for s in scenes]
        if mode in ('acceptance_reasons', 'paired_requests', 'deferred_replies'):
            branches = comparison(originals, categories=[records.get(c.record, (None, ()))[0] for c in choices])
        else:
            branches = comparison(originals)
        if not branches:
            return None
        scenes = [(s[0], label, s[2]) for s, label in zip(scenes, branches['labels'], strict=True)]
        return branches['title'], branches['criterion'], branches['description'], branches.get('edge', edge), scenes
    if mode in ('reply_purpose', 'reply_difference'):
        from .reply_purpose import PURPOSE_EDGE, DIFFERENCE_EDGE, comparison, difference
        compare, label = (comparison, PURPOSE_EDGE) if mode == 'reply_purpose' else (difference, DIFFERENCE_EDGE)
        branches = compare([s[2] for s in scenes])
        if not branches or branches['labels'] != [s[1] for s in scenes]:
            return None
        return branches['title'], branches['criterion'], branches['description'], label, scenes
    if mode == 'support_context':
        from .ordinary_choice_evidence import _SUPPORT_EDGE
        branches = _support_comparison([s[1] for s in scenes], [c.condition for c in choices])
        if not branches:
            return None
        return branches['title'], branches['criterion'], branches['description'], _SUPPORT_EDGE, scenes
    if mode in ('request_context', 'request_aim', 'invitation_context'):
        from .ordinary_choice_evidence import _REQUEST_EDGE, _INVITATION_EDGE, _reply_explanation
        # A category cannot establish a setting or veto an explicitly
        # shared task or purpose in the two complete original passages.
        invitation = mode == 'invitation_context'
        explained = any(_reply_explanation(s[2], invitation=invitation) for s in scenes)
        branches = _request_comparison([s[1] for s in scenes], [c.condition for c in choices],
                                       invitation=invitation, explained=explained)
        if not branches:
            return None
        scenes = [(s[0], label, s[2]) for s, label in zip(scenes, branches['labels'], strict=True)]
        edge = _INVITATION_EDGE if invitation else _REQUEST_EDGE
        return branches['title'], branches['criterion'], branches['description'], edge, scenes
    categories = [records.get(c.record, (None, ()))[0] for c in choices]
    # The predicted effect and both replies stand on their own. An
    # unwritten category cannot supply a setting, but it need not erase
    # either explicit reason. Keep different stated settings separate.
    if all(categories) and set(categories[0]) != set(categories[1]):
        return None
    if mode in ('scene_reason', 'scene_thought'):
        from .ordinary_choice_evidence import _SCENE_REASON_EDGE, _SCENE_THOUGHT_EDGE
        branches = _scene_reason_comparison([s[1] for s in scenes], [c.condition for c in choices])
        if not branches:
            return None
        scenes = [(s[0], label, s[2]) for s, label in zip(scenes, branches['labels'], strict=True)]
        edge = _SCENE_REASON_EDGE if branches['linked'] else _SCENE_THOUGHT_EDGE
        return branches['title'], branches['criterion'], branches['description'], edge, scenes
    if mode == 'shared_action':
        from .daily_alternatives import reason_key
        from .ordinary_choice_evidence import _SHARED_ACTION_EDGE, _shared_ground

        grounds = [_shared_ground(c.condition) for c in choices]
        # A change in the connective, first-person pronoun or tense alone
        # must not become a difference in the reason for the decision.
        if len({reason_key(g) for g in grounds}) != 2:
            return None
        title = f'{topic}二つの場面'
        criterion = f'「{topic}」という点は、二つの記録に共通しています。'
        detail = f'一方では「{grounds[0]}」、もう一方では「{grounds[1]}」と理由を書いています。'
        selections = [records.get(c.record, (None, ()))[1] for c in choices]
        if all(selections) and selections[0] != selections[1]:
            x, y = (_join_feelings([_feeling_phrase(*item) for item in selected]) for selected in selections)
            comparison = f'「{grounds[0]}」と書いた記録には{x}が、「{grounds[1]}」と書いた記録には{y}があります。'
            if len(comparison) <= 160:
                criterion, detail = comparison, f'二つの記録には、それぞれ{topic}理由が書かれています。'
        description = criterion + detail
        scenes = [(c.roots, ground, scene[2]) for c, ground, scene in zip(choices, grounds, scenes, strict=True)]
        return title, criterion, description, _SHARED_ACTION_EDGE, scenes
    if mode in ('common_reason', 'event_selection'):
        result = _related_comparison([s[1] for s in scenes], [c.condition for c in choices],
                                     activity=topic if mode == 'event_selection' else None)
        if result:
            return *result[:4], scenes
        return None
    if mode in ('recorded_context', 'repeated_context', 'repeated_reason'):
        from .ordinary_choice_evidence import (
            _CONTEXT_EDGE, _COMPETING_EDGE, _REPEATED_CONTEXT_EDGE, _REPEATED_REASON_EDGE, _saved_context_parts, _context_action,
            _SWAPPED_REASON_EDGE, _context_parts,
        )

        parts = [_saved_context_parts(c.condition) for c in choices]
        if not all(parts):
            return None
        a, b = parts
        same_reason = _context_key(a[1]) == _context_key(b[1])
        if mode == 'repeated_reason':
            if (not (a[0] and b[0] and a[2] and b[2]) or left.forms != right.forms
                    or same_reason and _context_key(a[0]) == _context_key(b[0])):
                return None
            # The captions distinguish the two branches. Preserve both full
            # thoughts in the explanations, including what was weighed against each reason.
            captions = (a[0], b[0]) if same_reason else (a[1], b[1])
            criterion = f'どちらの場面でも{left.forms[1]}。'
            if same_reason and a[1] == b[1]:
                description = criterion + f'「{a[0]}」と書いたときも「{b[0]}」と書いたときも、理由に挙げたのは「{a[1]}」です。'
            else:
                description = criterion + f'一方では「{a[1]}」、もう一方では「{b[1]}」と理由を書いています。'
            scenes = [(c.roots, caption, scene[2]) for c, caption, scene in zip(choices, captions, scenes, strict=True)]
            return topic + '二つの場面', criterion, description, _REPEATED_REASON_EDGE, scenes
        if same_reason:
            return None
        if mode == 'repeated_context':
            if a[2] or b[2] or left.forms != right.forms:
                return None
            # Same action, different accompanying notes. These are two
            # observations, not two causes or a decision between actions.
            criterion = f'二つの場面で共通するのは、{topic}ことです。'
            description = criterion + f'一方では「{left.condition}」、もう一方では「{right.condition}」と書いています。'
            scenes = [(c.roots, c.condition, scene[2]) for c, scene in zip(choices, scenes, strict=True)]
            return topic + '二つの場面', criterion, description, _REPEATED_CONTEXT_EDGE, scenes
        actions = [_context_action(c.action, topic) for c in choices]
        if not all(actions) or actions[0][1] == actions[1][1]:
            return None
        if a[2] and b[2] and not (a[0] or b[0]) and not any(c.condition.endswith('たくて') for c in choices):
            # Keep the existing, more specific reason comparison.
            from .ordinary_choice_evidence import _daily_action
            if all((daily := _daily_action(c.action)) and daily[0] == topic
                   and daily[1] == action[1] for c, action in zip(choices, actions, strict=True)):
                return None
        competing = bool(a[0] and b[0] and a[2] and b[2])
        title = f'{topic}かどうか'
        # Preserve the original register, including polite negatives, inside quotes.
        descriptions = []
        for c, (earlier, reason, linked), scene in zip(choices, (a, b), scenes, strict=True):
            if not linked:
                descriptions.append(f'「{scene[1]}」と書いた記録には「{c.condition}」とあります。')
            elif '。' in c.condition:
                descriptions.append(f'「{earlier}」と書いた場面では、{c.forms[0]}理由に「{reason}」を挙げています。')
            else:
                descriptions.append(f'{c.condition}、{c.forms[1]}。')
        criterion = descriptions[0]
        description = criterion + '一方、' + descriptions[1]
        edge = _COMPETING_EDGE if competing else _CONTEXT_EDGE
        if (competing and (a[0], a[1]) == (b[1], b[0])
                and any(not _context_parts(c.condition, linked_context=True, related_context=True) for c in choices)):
            # Both accounts explicitly name both considerations. Neither
            # can be treated as missing from the other situation.
            edge = _SWAPPED_REASON_EDGE
            criterion = f'{left.forms[0]}理由に「{a[1]}」を挙げています。'
            description = criterion + f'一方、{right.forms[0]}理由に挙げたのは「{b[1]}」です。'
        selections = [records.get(c.record, (None, ()))[1] for c in choices]
        if all(selections) and selections[0] != selections[1]:
            x, y = (_join_feelings([_feeling_phrase(*item) for item in selected]) for selected in selections)
            feelings = f'「{scenes[0][1]}」という記録には{x}が、「{scenes[1][1]}」という記録には{y}があります。'
            if len(feelings) <= 160 and len(feelings) + len(description) <= 360:
                criterion, description = feelings, feelings + description
        return title, criterion, description, edge, scenes
    if mode in ('daily_alternatives', 'daily_context', 'daily_condition', 'daily_action'):
        from .daily_alternatives import (ALTERNATIVE_EDGE, CAPACITY_EDGE, SAME_ACTION_EDGE,
                                         SAME_GROUND_EDGE, capacity_comparison, comparison)
        compare = capacity_comparison if mode == 'daily_context' else comparison
        branches = compare([s[2] for s in scenes])
        edge = {'daily_alternatives': ALTERNATIVE_EDGE, 'daily_context': CAPACITY_EDGE, 'daily_condition': SAME_GROUND_EDGE,
                'daily_action': SAME_ACTION_EDGE}[mode]
        if not branches or branches['edge'] != edge:
            return None
        scenes = [(s[0], label, s[2]) for s, label in zip(scenes, branches['labels'], strict=True)]
        return branches['title'], branches['criterion'], branches['description'], edge, scenes
    if mode == 'daily_reasons':
        from .ordinary_choice_evidence import _DAILY_EDGE, _daily_action
        acts = [_daily_action(c.action) for c in choices]
        if (not all(acts) or acts[0][1] == acts[1][1] or left.condition[:-2] == right.condition[:-2]
                or all(_REPLY_REASON.fullmatch(c.condition) for c in choices) and topic.endswith('を引き受ける')):
            return None
        title = f'{topic}かどうか'
        criterion = f'{left.forms[0]}ときと{right.forms[0]}ときでは、理由が違います。'
        selections = [records.get(c.record, (None, ()))[1] for c in choices]
        if all(selections) and selections[0] != selections[1]:
            x, y = (_join_feelings([_feeling_phrase(*item) for item in selected]) for selected in selections)
            comparison = f'「{left.forms[0]}」という記録には{x}が、「{right.forms[0]}」という記録には{y}があります。'
            if len(comparison) <= 160:
                criterion = comparison
        description = (criterion + f'{left.condition}、{left.forms[1]}。'
                       f'一方、{right.condition}、{right.forms[1]}。')
        return title, criterion, description, _DAILY_EDGE, scenes
    if mode == 'reply_reasons':
        # Each reason is witnessed independently. Never infer a reversal
        # of one condition from the presence of the other on another day.
        if left.forms == right.forms or left.paired_topic == right.paired_topic:
            return None
        title = f'{topic}への返事が分かれた理由'
        yes, no = choices if '引き受けた' in left.forms else choices[::-1]
        criterion = f'{topic}を引き受けたときと断ったときでは、理由が異なります。'
        description = criterion + f'引き受けたのは「{yes.condition}」、断ったのは「{no.condition}」です。'
        return title, criterion, description, '引き受けた理由と断った理由', scenes
    if mode == 'forecast':
        actions = [_action_text(c).replace('引き受けました', '引き受けた').replace('断りました', '断った')
                   .replace('保留しました', '保留した').replace('伝えました', '伝えた') for c in choices]
        # Two different initial options alone do not prove that the
        # anticipated effect itself changed.
        thoughts = [_forecast_parts(c.condition) for c in choices]
        if (actions[0] == actions[1] or not all(m for _, m in thoughts)
                or thoughts[0][1][0] == thoughts[1][1][0]):
            return None
        title = f'{topic}のことを考えて決めた返事'
        criterion = f'どちらの返事にも、{topic}の立場で考えたことが関わっています。'
        polite = [a.removesuffix(c.forms[0]) + c.forms[1] for a, c in zip(actions, choices)]
        description = criterion
        for lead, (_, prediction), reply in zip(('一方では', 'もう一方では'), thoughts, polite, strict=True):
            description += f'{lead}、{prediction[0]}ので、{reply}。'
        return title, criterion, description, '相手について考えたことと返事の違い', scenes
    if not all(categories):
        return None
    if mode == 'action_appraisal':
        return _action_appraisal(topic, choices, records, scenes)
    if mode in ('timed_appraisal', 'action_reaction'):
        return _action_experience_contrast(topic, choices, records, scenes)
    if mode == 'availability_reason':
        targets = [_named_choice_object((c.condition, c.action, c.forms, '')) for c in choices]
        if (not all(targets) or targets[0][0] != targets[1][0] or not _short_text(targets[0][0], 24)
                or left.forms == right.forms):
            return None
        present = [_REPLY_REASON.fullmatch(c.condition)['state'] in ('あった', 'ありました') for c in choices]
        if present[0] == present[1]:
            return None
        target = targets[0][0]
        accepted = present[0] == ('引き受けた' in left.forms)
        yes, no = ('引き受け', '断りました') if accepted else ('断り', '引き受けました')
        title = f'{target}を引き受けるかどうか'
        criterion = f'{target}を引き受けた理由にも、断った理由にも、{topic}があるかどうかが関わっています。'
        description = criterion + f'{topic}があったときは{yes}、なかったときは{no}。'
        return title, criterion, description, f'{topic}があったときとなかったとき', scenes
    # The independent action need not have happened at the time named in
    # the thought. Make no temporal or causal link between the two fields.
    actions = []
    for choice in choices:
        action = _action_text(choice)
        # しました also ends in した. Match the complete polite ending first.
        ending = max((form for form in choice.forms if action.endswith(form)), key=len, default=None)
        if not ending:
            return None
        actions.append(action.removesuffix(ending) + choice.forms[0])
    states = [_EVENT_STATE.fullmatch(c.condition)['state'] for c in choices]
    normalized = [re.sub(r'て(?:いました|た)$', 'ていた', _appraisal_key(state))
                  for state in states]
    if actions[0] != actions[1] or normalized[0] == normalized[1]:
        return None
    title = f'{topic}の様子と共通する行動'
    criterion = f'{topic}の様子を、一方では「{states[0]}」、もう一方では「{states[1]}」と書いています。'
    selections = [records[c.record][1] for c in choices]
    if all(selections) and selections[0] != selections[1]:
        x, y = (_join_feelings([_feeling_phrase(*item) for item in selection]) for selection in selections)
        comparison = f'{topic}の様子を「{states[0]}」と書いた記録には{x}が、「{states[1]}」と書いた記録には{y}があります。'
        if len(comparison) <= 160:
            criterion = comparison
    description = criterion + f'{actions[0]}ことは、二つの場面で共通しています。'
    scenes = [(c.roots, c.condition, scene[2]) for c, scene in zip(choices, scenes, strict=True)]
    return title, criterion, description, f'{topic}の様子の違い', scenes


def _structure(comparison, choices, records=None):
    from .semantic_admission import _primary_structure_text_key

    scenes = []
    different_actions = False
    for choice in choices:
        action = _action_text(choice)
        context = choice.condition.rstrip('。')
        if not _short_text(action, 52) or not _short_text(context, 78):
            return None
        scenes.append((choice.roots, action, _reading(choice)))
    if comparison and choices[0].paired_topic:
        mode, topic = comparison
        paired = _paired_context(mode, topic, choices, records, scenes)
        if not paired:
            return None
        title, criterion, description, label, scenes = paired
        connection = ('CONTEXT_CONTRAST', label)
        different_actions = (mode in ('availability_reason', 'forecast', 'reply_reasons', 'daily_reasons', 'daily_alternatives', 'daily_context', 'daily_condition', 'recorded_context',
                                      'common_reason', 'event_selection')
                             or mode in ('action_appraisal', 'scene_reason', 'scene_thought', 'request_context', 'request_aim',
                                         'invitation_context', 'support_context', 'reply_purpose', 'reply_difference',
                                         'reply_sequence', 'activity_options', 'timed_contacts', 'consultation_turns', 'repeated_review', 'topic_consultations', 'revised_consultations', 'quoted_speakers', 'repeated_corrections', 'scoped_corrections', 'acceptance_reasons', 'deferred_replies', 'paired_requests') and choices[0].forms != choices[1].forms)
        scope = 'across_records'
    elif comparison:
        mode, topic = comparison
        actions = [scene[1] for scene in scenes]
        different_actions = mode not in ('wish_contrast', 'feeling_contrast') and len(set(actions)) == 2
        if mode == 'outcome':
            title = f'{topic}と書いた二つの場面'
            criterion = f'どちらの場面でも、行動したあとに、{topic}と記録しています。'
            connection = ('SHARED_MEANING', '行動のあとに共通して記録したこと')
        elif mode == 'written_purpose':
            normalized = []
            for choice, action in zip(choices, actions, strict=True):
                ending = max((form for form in choice.forms if action.endswith(form)), key=len, default=None)
                if not ending:
                    return None
                normalized.append(action.removesuffix(ending) + choice.forms[0])
            if normalized[0] == normalized[1]:
                return None
            title = f'{topic}取った二つの行動'
            criterion = f'どちらの場面でも「{topic}」と目的を書いています。'
            connection = ('SHARED_MEANING', '二つの行動に共通して書いた目的')
        elif mode == 'purpose':
            title = f'{topic}と思った二つの場面'
            criterion = f'どちらの場面でも、{topic}という目的をもって行動しています。'
            connection = ('SHARED_MEANING', '二つの行動に共通して書いた目的')
        elif mode == 'wish_action':
            title = f'{topic}と思った二つの場面'
            criterion = f'{topic}という気持ちは共通していますが、実際の行動は異なりました。'
            connection = ('CONTEXT_CONTRAST', '同じ希望に対する行動の違い')
        elif mode == 'wish_contrast':
            title = f'{topic}ときの気持ちの違い'
            reported = choices[0].wish_and_performed.polite_action
            criterion = f'どちらの場面でも{reported}が、その行動に対する気持ちは異なります。'
            connection = ('CONTEXT_CONTRAST', '同じ行動に対する気持ちの違い')
        elif mode == 'feeling_contrast':
            if not (contrast := _feeling_contrast(choices, records)):
                return None
            common, criterion, label, titles = contrast
            title = f'{topic}二つの場面での感情の違い'
            connection = ('CONTEXT_CONTRAST', label)
        elif mode == 'setting_decision':
            left, right = choices
            if (left.condition != right.condition or left.setting == right.setting
                    or left.forms == right.forms):
                return None
            accepted, declined = choices if '引き受けた' in left.forms else choices[::-1]
            title = f'{accepted.setting}と{declined.setting}での{topic}への対応'
            criterion = f'どちらも{left.condition}でしたが、{topic}への対応は異なりました。'
            connection = ('CONTEXT_CONTRAST', f'{topic}を引き受けた場面と断った場面')
        elif mode == 'role_in_setting':
            title = f'{topic}の捉え方と行動'
            connection = ('CONTEXT_CONTRAST', f'{topic}の捉え方の違い')
            first, second = (choice.role_appraisal[1] for choice in choices)
            if re.sub(r'(役|係|担当)$', '', first) == re.sub(r'(役|係|担当)$', '', second):
                return None
            criterion = f'{topic}を、一方では「{first}」、もう一方では「{second}」と捉えていました。'
            if len(criterion) > 160:
                return None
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
        elif mode == 'setting_decision':
            description = criterion + f'{accepted.setting}では引き受け、{declined.setting}では断りました。'
            selections = [records.get(choice.record, (None, ()))[1] for choice in (accepted, declined)]
            if all(selections) and selections[0] != selections[1]:
                x, y = (_join_feelings([_feeling_phrase(*item) for item in selection]) for selection in selections)
                description += f'{accepted.setting}の記録には{x}が、{declined.setting}の記録には{y}が残っています。'
            scenes = [(roots, f'{choice.setting}では{action}', reading)
                      for choice, (roots, action, reading) in zip(choices, scenes, strict=True)]
        elif mode == 'role_in_setting':
            if any(action.endswith(('なかった', 'ませんでした')) for action in actions):
                description = criterion + f'実際の行動については、それぞれ「{actions[0]}」「{actions[1]}」と書いています。'
            else:
                description = criterion + 'どちらの場面でも、役割の捉え方と実際の行動が重なっています。'
        elif mode == 'feeling_contrast':
            description = criterion + common
            scenes = [(roots, name, reading) for (roots, _, reading), name in zip(scenes, titles, strict=True)]
        elif mode == 'wish_contrast':
            # The action is common, so distinguish the two graph nodes by
            # the writer's stated wishes, keeping both source fields in each.
            left, right = (choice.condition for choice in choices)
            description = criterion + f'一方では「{left}」、もう一方では「{right}」と書いています。'
            scenes = [(choice.roots, choice.condition, scene[2]) for choice, scene in zip(choices, scenes)]
        elif mode == 'wish_action' and any(c.roots[0]['field'] == c.roots[1]['field'] for c in choices):
            # The common wish is already stated in the criterion. Contrast
            # only the two outcomes and each record's own complete selection.
            selections = [records.get(c.record, (None, ()))[1] for c in choices]
            if all(selections) and selections[0] != selections[1]:
                x, y = (_join_feelings([_feeling_phrase(*item) for item in selection]) for selection in selections)
                description = criterion + f'「{actions[0]}」という記録には{x}が、「{actions[1]}」という記録には{y}があります。'
            else:
                description = criterion + f'一方では「{actions[0]}」、もう一方では「{actions[1]}」と書いています。'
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
        if choices[0].kind == 'acceptance_reasons':
            from .acceptance_reasons import single_acceptance
            reading = single_acceptance(scenes[0][2])
            if not reading:
                return None
            title, criterion, description = (reading[k] for k in ('title', 'criterion', 'description'))
            scenes[0] = scenes[0][0], reading['label'], scenes[0][2]
        elif choices[0].kind == 'daily_alternatives':
            from .daily_alternatives import separate_scene
            title, criterion, description, caption = separate_scene(context, *choices[0].forms)
            scenes[0] = scenes[0][0], caption, scenes[0][2]
        elif choices[0].kind in ('written_order', 'written_time'):
            timing = 'とき' if choices[0].kind == 'written_time' else ''
            title = f'{context}{timing}の選択'
            criterion = f'{context}{timing}のことです。'
            description = criterion + f'「{scenes[0][1]}」と記録しています。'
        elif choices[0].kind == 'reason' and context.endswith(('ために', 'できるように', 'ないように')):
            title = f'{context}取った行動'
            criterion = f'「{context}」と目的を書いています。'
            description = criterion + f'そのために「{scenes[0][1]}」と記録しています。'
    if len(title) > 60 or len(description) > 360:
        return None
    visible = dict(title=title, criterion=criterion, description=description, scope=scope, node_refs=[])
    result = dict(visible=visible, scenes=scenes, connection=connection,
                  factor=_primary_structure_text_key(topic or title),
                  comparison=different_actions)
    if (comparison and mode in ('action_appraisal', 'action_reaction') and choices[0].condition == choices[1].condition
            and choices[0].action == choices[1].action):
        result['different_strengths'] = True
    if comparison and (mode in ('shared_action', 'daily_action', 'repeated_context', 'repeated_reason')
                       or mode in ('scene_reason', 'scene_thought', 'request_context', 'request_aim',
                                   'invitation_context', 'reply_sequence', 'timed_contacts', 'consultation_turns', 'repeated_review', 'topic_consultations', 'revised_consultations', 'quoted_speakers', 'repeated_corrections', 'scoped_corrections', 'acceptance_reasons', 'deferred_replies', 'paired_requests') and not different_actions):
        result['shared_action'] = True
    if comparison and mode == 'wish_action' and all(c.roots[0]['field'] == c.roots[1]['field'] for c in choices):
        result['memo_wish_outcomes'] = True
    return result


def _repeated_wish_pair(node, unit, fields):
    # Some writers cite both complete fields twice in the same node, once
    # for the event and once for the wish. A wish-only unit never supplies
    # evidence of action; require the independent, identical recorded pair.
    roots = unit['evidence']
    if (node['perspective'] != 'SELF' or unit['unknowns']
            or unit['source_mode'] != 'PERSON_WISH' or len(roots) != 2
            or any(root['field'] not in fields for root in roots)):
        return False
    pair = [fields[root['field']] for root in roots]
    return (pair[0]['record'] == pair[1]['record']
            and {field['field_path'] for field in pair} == {'memo', 'memo_action'}
            and all(field['source_role'] == 'ORIGINAL_INPUT' and field['text'] == root['quote']
                    for field, root in zip(pair, roots))
            and any(other['source_mode'] == 'RECORDED' and not other['unknowns']
                    and other['evidence'] == roots for other in node['units']))


def _recorded_alongside_wish(node, unit, field, fields):
    """One recorded action may also be quoted with a separate wish.

    Only ignore the duplicate in the wish unit. The first sentence and
    *the entire same action* still need their own recorded unit.
    """
    from .ordinary_choice_evidence import _NEXT_THOUGHT, _context_parts
    if (field['field_path'] != 'memo_action' or node['perspective'] != 'SELF'
            or unit['unknowns'] or unit['source_mode'] != 'PERSON_WISH' or len(unit['evidence']) != 2):
        return False
    action = dict(field=field['field'], quote=field['text'])
    rest = [root for root in unit['evidence'] if root != action]
    if len(rest) != 1 or not (memo := fields.get(rest[0]['field'])):
        return False
    if (memo['record'] != field['record'] or memo['field_path'] != 'memo'
            or any(f['source_role'] != 'ORIGINAL_INPUT' or not f.get('fragment_is_complete_field', True)
                   for f in (memo, field))):
        return False
    text = memo['text']
    split = _NEXT_THOUGHT.search(text)
    parts = _context_parts(text.rstrip('、，, '), linked_context=True)
    if (not split or not parts or not parts[2] or not parts[1].endswith(('たい', 'たかった'))
            or rest[0]['quote'] != text[split.start()+1:].lstrip()):
        return False
    first = dict(field=memo['field'], quote=text[:split.start()+1])
    return any(other['source_mode'] == 'RECORDED' and not other['unknowns']
               and len(other['evidence']) == 2 and first in other['evidence'] and action in other['evidence']
               for other in node['units'])


def _answered_reason_passages(material, nodes):
    """Recover a complete reported choice even when PLAN split the two clauses.

    Only exact in-order coverage of one answer qualifies. A model wish label
    cannot erase an explicit first-person past action, but a fragment, a plan,
    a hypothetical question or a disputed reading can never supply one.
    """
    from .ordinary_choice_evidence import (_SELF, _STOPS, _CORRECTION, _NONACTUAL_TIME,
                                           _UNCERTAIN_CONTEXT, _reason_choice, _reason_link)
    from .structure_relations import choice_evidence_fields
    answered = {r['record'] for r in material['records'] if r.get('deep_insight_question')}
    fields = {f['field']: f for f in choice_evidence_fields(material)
              if f['record'] in answered and f['source_role'] == 'USER_DEEP_INSIGHT_ANSWER' and f['field_path'] == 'memo'
              and f.get('fragment_is_complete_field', True)}
    owners = defaultdict(set)
    for index, node in enumerate(nodes):
        for unit in node['units']:
            for root in unit['evidence']:
                owners[root['field']].add(index)
    found = {}
    for number, field in fields.items():
        text = field['text']
        if (len(owners[number]) != 1 or not 2 <= len(text) <= 240
                or _CORRECTION.search(text) or _NONACTUAL_TIME.search(text)
                or _UNCERTAIN_CONTEXT.search(text) or re.search(r'[。！？!?「」『』\r\n]', text.rstrip('。'))):
            continue
        node = nodes[next(iter(owners[number]))]
        units = node['units']
        if node['perspective'] != 'SELF' or len(units) not in (1, 2) or any(
                u['source_mode'] not in ('RECORDED', 'PERSON_WISH', 'PERSON_JUDGMENT') or u['unknowns']
                or len(u['evidence']) != 1 or u['evidence'][0]['field'] != number for u in units):
            continue
        parts = [u['evidence'][0]['quote'] for u in units]
        if not (parts == [text] * len(parts) or (len(parts) == 2 and text.rstrip('。') == '、'.join(parts))):
            continue
        split = _reason_link(text)
        if (not split or len(parts) == 2 and parts[1] not in (text, split[1])
                or not _reason_choice(field['record'], (), *split)):
            continue
        if not _SELF.match(split[1]):
            # Japanese often leaves 私は out of an answer. Only a bare
            # object + completed reply may carry over the SELF reading.
            # Require a personal reason with no other subject or reported
            # speech. The question itself never supplies the missing act.
            reason, act = split
            if not re.fullmatch(r'[一-鿿々ァ-ヺー]{2,18}(?:の[一-鿿々ァ-ヺー]{1,12})?を'
                                r'(?:引き受けた|引き受けました|断った|断りました)', act):
                continue
            if not re.fullmatch(r'(?:[一-鿿々ァ-ヺーの]{1,24}(?:そのもの)?に(?:興味|関心)があった|'
                                r'[一-鿿々ァ-ヺーの]{1,24}の(?:力|役)になりた(?:かった|くて)|'
                                r'(?:時間|予定|日程)に余裕が(?:あった|なかった))', reason):
                continue
        found[number] = (text.strip(_STOPS), set(parts))
    return found


def _opposed_daily_choices(material, sentences):
    """A broader reading must not revive a contrast the full record refutes."""
    from .semantic_admission import (
        _COMPARED_CHOICE_FORMS, _choice_condition_key, _original_choice_condition, _original_complete_choice,
    )
    from .structure_relations import choice_evidence_fields

    outcomes = defaultdict(lambda: defaultdict(set))
    for field in choice_evidence_fields(material):
        if field.get('fragment_is_complete_field') is False:
            continue
        text = field['text']
        case = _original_complete_choice(field, text, sentences, allow_completed_answer=True)
        if case:
            target, _, action, _ = case
            condition = _choice_condition_key(_original_choice_condition(text))
            outcomes[target, condition][action].add(field['field'])
    opposed = set()
    for actions in outcomes.values():
        for yes, alternatives, _ in _COMPARED_CHOICE_FORMS:
            if yes not in actions:
                continue
            for no in alternatives:
                if no in actions:
                    opposed.update(actions[yes], actions[no])
    return opposed


def ordinary_structure_candidates(prepared, material, nodes, *, consumed=(), allow_unpunctuated_reason=False,
                                  allow_written_time=False, allow_written_order=False, allow_role_appraisal=False,
                                  allow_field_time=False, allow_shared_actor=False, allow_wish_action=False,
                                  allow_wish_contrast=False, allow_feeling_contrast=False, allow_mixed_feelings=False,
                                  allow_role_in_setting=False, allow_setting_decision=False, allow_paired_context=False,
                                  allow_action_appraisal=False, allow_action_experience=False,
                                  allow_memo_experience=False, allow_split_decision=False, allow_written_decision=False,
                                  allow_linked_reply=False, allow_answer_reason=False, allow_reply_reasons=False,
                                  allow_daily_reasons=False, allow_daily_context=False, allow_shared_action=False, allow_recorded_context=False,
                                  allow_linked_context=False, allow_related_context=False, allow_situated_context=False,
                                  allow_scene_reason=False, allow_deliberation=False, allow_request_context=False,
                                  allow_invitation_context=False, allow_support_context=False, allow_request_deliberation=False,
                                  allow_reply_chain=False, allow_reply_explanation=False, allow_reply_purpose=False,
                                  allow_reply_difference=False, allow_reply_sequence=False, allow_activity_options=False,
                                  allow_diary_options=False, allow_adjacent_reasons=False, allow_restated_reasons=False,
                                  allow_named_contacts=False, allow_timed_contacts=False, allow_consultation_turns=False,
                                  allow_recurring_consultations=False, allow_repeated_review=False,
                                  allow_topic_consultations=False, allow_revised_consultations=False,
                                  allow_quoted_speakers=False, allow_repeated_corrections=False,
                                  allow_scoped_corrections=False, allow_acceptance_reasons=False, allow_deferred_replies=False,
                                  allow_paired_requests=False, allow_short_answers=False, allow_activity_places=False,
                                  allow_travel_changes=False, allow_contact_reasons=False, allow_activity_times=False, allow_activity_media=False,
                                  preview_answers=False, pending_appraisals=()):
    from .acceptance_reasons import has_reason_revision
    from .ordinary_choice_evidence import _STOPS, ordinary_choices
    from .semantic_admission import (_bound_choice, _named_choice_object, _primary_structure_origins,
        _primary_structure_text_key, _semantic_display_sentences, _semantic_v14_visible_text, _semantic_v4_view)

    source = _semantic_v4_view(prepared)
    if source.active_source_updates or source.map_correction_sources_json:
        return []
    source_material = json.loads(source.complete_choice_source_json) if source.complete_choice_source_json else material
    records = {}
    if allow_feeling_contrast:
        for row in source_material.get('records', ()):
            selection = _selected_feelings(row)
            # A missing strength cannot supply a feeling comparison. The
            # original statements and category can still support a pair.
            if allow_paired_context or (selection and (allow_mixed_feelings or len(selection) == 1)):
                records[row['record']] = row.get('selected_categories'), selection
    field_text = {number: text for number, text, *_ in source.fields}
    source_fields = {field['field']: field for field in source_material['fields']}
    original_sentences = _semantic_display_sentences(source_material)
    recovered = _answered_reason_passages(source_material, nodes) if allow_answer_reason else {}
    blocked = defaultdict(list)
    self_passages, decision_passages = set(), set()
    wish_passages, disputed = set(), set()
    whole_answer_wishes, whole_memo_wishes, non_recorded = set(), set(), set()
    diary_origins = defaultdict(list)
    for node, unit, field, quote in _primary_structure_origins(material, nodes).values():
        if allow_quoted_speakers and unit['source_mode'] == 'PERSON_WISH':
            from .quoted_speakers import repeated_choice_wish
            if repeated_choice_wish(node, unit, field):
                continue
        if (allow_restated_reasons and (field['source_role'] == 'ORIGINAL_INPUT'
                or allow_timed_contacts and field['source_role'] == 'USER_DEEP_INSIGHT_ANSWER')
                and (field['field_path'] == 'memo' or allow_named_contacts and field['field_path'] == 'memo_action')
                and field.get('fragment_is_complete_field', True) and field['text'] == field_text.get(field['field'])):
            mode = unit['source_mode'] if node['perspective'] == 'SELF' and not unit['unknowns'] else None
            diary_origins[field['field']].append((mode, quote))
        if allow_reply_sequence and unit['source_mode'] != 'RECORDED':
            non_recorded.add(field['field'])
        if (allow_topic_consultations and field['source_role'] == 'ORIGINAL_INPUT' and field['field_path'] == 'memo'
                and quote == field['text'] and node['perspective'] == 'SELF' and not unit['unknowns']
                and unit['source_mode'] == 'PERSON_WISH' and len(node['units']) == len(unit['evidence']) == 1):
            whole_memo_wishes.add((field['field'], quote))
        if (allow_shared_action and field['source_role'] == 'USER_DEEP_INSIGHT_ANSWER'
                and quote == field['text'] and node['perspective'] == 'SELF' and not unit['unknowns']
                and unit['source_mode'] == 'PERSON_WISH' and len(node['units']) == len(unit['evidence']) == 1):
            whole_answer_wishes.add((field['field'], quote))
        # Only when choosing the RELATIONS question, account for a possible
        # STATED resolution of a complete appraisal. The final comparison
        # always uses the reviewed units and rejects any remaining unknown.
        if (pending_appraisals and (len(unit['unknowns']) == 1
                or allow_invitation_context and len(unit['unknowns']) == 2
                and unit['unknowns'][0]['source_field'] == unit['unknowns'][1]['source_field'])
                and all((item['source_field'], item['source_quote']) in pending_appraisals for item in unit['unknowns'])):
            unit = dict(unit, unknowns=[])
        if field['field'] in recovered and quote in recovered[field['field']][1]:
            whole = (field['field'], recovered[field['field']][0])
            self_passages.add(whole)
            decision_passages.add(whole)
            continue
        if allow_adjacent_reasons and unit['source_mode'] == 'PERSON_WISH':
            from .diary_options import duplicate_wish_pair
            if duplicate_wish_pair(node, unit, field):
                continue
        if allow_linked_context and _recorded_alongside_wish(node, unit, field, source_fields):
            continue
        if (node['perspective'] != 'SELF' or unit['source_mode'] in ('PERSON_WISH', 'DECIDED_PLAN')
                or unit['unknowns']):
            blocked[field['field']].append(quote)
        elif allow_shared_actor and (unit['source_mode'] == 'RECORDED'
                or field['field_path'] == 'memo' and unit['source_mode'] == 'PERSON_JUDGMENT'):
            self_passages.add((field['field'], quote.strip(_STOPS)))
            if allow_setting_decision and unit['source_mode'] == 'RECORDED':
                decision_passages.add((field['field'], quote.strip(_STOPS)))
        if allow_wish_action or allow_wish_contrast:
            # A wish is evidence of desire in the thought field only. The
            # separate action must itself have been read as a recorded fact.
            if (node['perspective'] == 'SELF' and not unit['unknowns']
                    and (unit['source_mode'] == 'RECORDED' or (field['field_path'] == 'memo'
                         and unit['source_mode'] in ('PERSON_WISH', 'PERSON_JUDGMENT')))):
                wish_passages.add((field['field'], quote.strip(_STOPS)))
            elif allow_wish_contrast and _repeated_wish_pair(node, unit, source_fields):
                continue
            else:
                disputed.add(field['field'])
    if disputed:
        wish_passages = {passage for passage in wish_passages if passage[0] not in disputed}
    if allow_shared_actor and blocked:
        self_passages = {passage for passage in self_passages if passage[0] not in blocked}

    # A first sentence marked PERSON_WISH must not disqualify a separate
    # recorded fact in that memo, or stand in for the fact itself.
    memo_events = set()
    if allow_memo_experience:
        for number, quote in decision_passages & wish_passages:
            # A completed action can be a prefix of a different standalone
            # wish (参加した / 参加したかった). A disputed action or a
            # disputed complete field must still block the event.
            sentences = original_sentences.get(number, ())
            if not any(other.strip(_STOPS) in quote or (quote in other and other not in sentences)
                       for other in blocked[number]):
                memo_events.add((number, quote))
    choices, novel_paths = [], set()
    for choice in ordinary_choices(source, source_material, allow_unpunctuated_reason=allow_unpunctuated_reason,
                                   allow_written_time=allow_written_time, allow_written_order=allow_written_order,
                                   allow_role_appraisal=allow_role_appraisal, allow_field_time=allow_field_time,
                                   self_passages=self_passages, wish_passages=wish_passages,
                                   allow_wish_contrast=allow_wish_contrast, allow_role_in_setting=allow_role_in_setting,
                                   decision_passages=decision_passages & self_passages,
                                   allow_paired_context=allow_paired_context, allow_action_appraisal=allow_action_appraisal,
                                   allow_action_experience=allow_action_experience, memo_events=memo_events,
                                   allow_split_decision=allow_split_decision, allow_written_decision=allow_written_decision,
                                   allow_linked_reply=allow_linked_reply, allow_answer_reason=allow_answer_reason,
                                   allow_reply_reasons=allow_reply_reasons, allow_daily_reasons=allow_daily_reasons,
                                   allow_daily_context=allow_daily_context,
                                   allow_shared_action=allow_shared_action, allow_recorded_context=allow_recorded_context,
                                   allow_linked_context=allow_linked_context, allow_related_context=allow_related_context,
                                   allow_situated_context=allow_situated_context, allow_scene_reason=allow_scene_reason,
                                   allow_deliberation=allow_deliberation, allow_request_context=allow_request_context,
                                   allow_invitation_context=allow_invitation_context, allow_support_context=allow_support_context,
                                   allow_request_deliberation=allow_request_deliberation, allow_reply_chain=allow_reply_chain,
                                   allow_reply_explanation=allow_reply_explanation, allow_reply_purpose=allow_reply_purpose,
                                   allow_reply_difference=allow_reply_difference,
                                   allow_reply_sequence=allow_reply_sequence, allow_activity_options=allow_activity_options,
                                   allow_diary_options=allow_diary_options, allow_adjacent_reasons=allow_adjacent_reasons,
                                   allow_restated_reasons=allow_restated_reasons, allow_named_contacts=allow_named_contacts,
                                   allow_timed_contacts=allow_timed_contacts, allow_consultation_turns=allow_consultation_turns,
                                   allow_recurring_consultations=allow_recurring_consultations,
                                   allow_repeated_review=allow_repeated_review, allow_topic_consultations=allow_topic_consultations,
                                   allow_revised_consultations=allow_revised_consultations,
                                   allow_quoted_speakers=allow_quoted_speakers,
                                   allow_repeated_corrections=allow_repeated_corrections,
                                   allow_scoped_corrections=allow_scoped_corrections,
                                   allow_acceptance_reasons=allow_acceptance_reasons,
                                   allow_deferred_replies=allow_deferred_replies,
                                   allow_paired_requests=allow_paired_requests, diary_origins=diary_origins):
        # A directly qualified source may be independently readable even if
        # no earlier AI phase selected it. An explicit competing reading of
        # the performed action keeps the automatic comparison out.
        action = choice.action.rstrip('。')
        if not action or not any(action in root['quote'] for root in choice.roots):
            continue
        # Do not reintroduce a superseded reason by selecting a shorter
        # statement from the same field. Require a complete account that
        # matched the correction to the original decision and reason.
        if any((re.search(r'(?:断った|引き受けた|断りました|引き受けました)理由(?:だけ)?(?:を「[^。]+」から「[^。]+」[にへ](?:訂正|変え)|は[^。]*ではなく)',
                          source_fields[root['field']]['text'])
                or has_reason_revision(source_fields[root['field']]['text']))
               and (choice.kind not in ('reply_sequence', 'paired_requests', 'acceptance_reasons')
                    or root['quote'] != source_fields[root['field']]['text'])
               for root in choice.roots):
            continue
        # Exact, separately confirmed action fields have already passed the
        # dispute check. A past form such as 提出した also occurs inside the
        # thought 提出したくない and is not the event in that field.
        resolved = False
        if choice.kind == 'reply_sequence' and any(
                root['field'] in non_recorded or blocked[root['field']] for root in choice.roots):
            continue
        if choice.kind == 'topic_consultations':
            # Resolve only the sole, complete memo whose separate completed
            # actions and reasons were checked by topic_choice.
            root, = choice.roots
            number, quote = root['field'], root['quote']
            if blocked[number]:
                if (number, quote) not in whole_memo_wishes or blocked[number] != [quote]:
                    continue
                resolved = True
        if choice.kind == 'shared_action' and len(choice.roots) == 1:
            root, = choice.roots
            number, quote = root['field'], root['quote']
            if (number, quote.strip(_STOPS)) not in decision_passages:
                # A complete answer can resolve its own wish label only.
                # No other reading or fragment may be in dispute.
                if (number, quote) not in whole_answer_wishes or blocked[number] != [quote]:
                    continue
                resolved = True
        if (not resolved and not (allow_wish_contrast and choice.kind == 'wish_action')
                and any(action in quote for root in choice.roots for quote in blocked[root['field']])):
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
    if allow_answer_reason and any(f['source_role'] == 'SUPPLEMENTAL_ANSWER' for f in source_material['fields']):
        from .answered_replies import answered_structures
        candidates.extend(answered_structures(source, material, nodes, occupied, preview=preview_answers))
    if allow_short_answers:
        from .short_answers import structures
        candidates.extend(structures(source_material, diary_origins, occupied))
    if allow_activity_places:
        from .activity_places import structures
        for entry in structures(source_material, diary_origins, occupied, nodes=nodes):
            candidates.append(entry)
            used.update(source_fields[root['field']]['record'] for roots, _, _ in entry['scenes'] for root in roots)
    if allow_travel_changes:
        from .travel_changes import structures
        for entry in structures(source_material, diary_origins, occupied):
            candidates.append(entry)
            used.update(source_fields[roots[0]['field']]['record'] for roots, _, _ in entry['scenes'])
    if allow_activity_times:
        from .activity_times import structures
        for entry in structures(source_material, diary_origins, occupied, nodes=nodes):
            candidates.append(entry)
            used.update(source_fields[roots[0]['field']]['record'] for roots, _, _ in entry['scenes'])
    if allow_activity_media:
        from .activity_media import structures
        for entry in structures(source_material, diary_origins, occupied, nodes=nodes):
            candidates.append(entry)
            used.update(source_fields[roots[0]['field']]['record'] for roots, _, _ in entry['scenes'])
    single_contacts = []
    if allow_contact_reasons:
        from .contact_reasons import structures
        for entry in structures(source_material, diary_origins, occupied):
            refs = {source_fields[roots[0]['field']]['record'] for roots, _, _ in entry['scenes']}
            if entry.get('single_contact'):
                single_contacts.append((refs, entry))
            else:
                candidates.append(entry)
                used.update(refs)
    topics, common, feelings = defaultdict(list), defaultdict(list), defaultdict(list)
    replies = defaultdict(list)
    parallel, repeated, related = defaultdict(list), defaultdict(list), defaultdict(list)
    schedules, joint, multiple = defaultdict(list), defaultdict(list), set()
    requests = defaultdict(list)
    for choice in choices:
        if choice.paired_topic:
            if choice.kind == 'daily_alternatives':
                topics['daily_condition', choice.paired_topic + choice.condition].append(choice)
                topics['daily_action', choice.forms[0]].append(choice)
            topics[choice.kind, choice.paired_topic].append(choice)
            if allow_reply_difference and choice.kind in ('request_context', 'reply_purpose'):
                # A task can match even when just one person-facing aim was
                # recorded. Prefer existing, fully shared comparisons below.
                from .ordinary_choice_evidence import _REQUEST_EVENT
                first = choice.roots[0]
                event = _REQUEST_EVENT.match(first['quote'])
                if (event and (choice.kind == 'reply_purpose' or choice.condition == event[0])
                        and any(f == first['field'] and event[0] in q for f, q in memo_events)):
                    requests['reply_difference', event['target']].append(choice)
            if choice.kind in ('request_context', 'invitation_context'):
                from .ordinary_choice_evidence import _request_reply, _schedule_basis
                invitation = choice.kind == 'invitation_context'
                reply = _request_reply(choice.condition, choice.action, invitation=invitation)
                mode = 'invitation_context' if invitation else 'request_aim'
                for ground in _reply_grounds(reply):
                    joint[mode, ground].append(choice)
                    if reply.grounds:
                        multiple.add((mode, ground))
                if basis := _shared_reply_basis(reply):
                    related[mode, basis].append(choice)
                    # Try literal matches before a pair of paraphrases.
                    if schedule := _schedule_basis(basis):
                        schedules[mode, schedule].append(choice)
            if allow_deliberation and choice.kind in ('scene_reason', 'scene_thought'):
                from .ordinary_choice_evidence import _ACTIVITY_VISIT
                if event := _ACTIVITY_VISIT.fullmatch(_action_text(choice)):
                    related[choice.kind, event['name']].append(choice)
            if choice.kind == 'recorded_context':
                from .ordinary_choice_evidence import _parallel_action, _ACTIVITY_VISIT
                # Keep comparisons of opposing choices ahead of repetition
                # when a third entry offers both ways of reading the pair.
                if not choice.condition.endswith(('ので', 'から', 'たくて')):
                    repeated['repeated_context', choice.forms[0]].append(choice)
                elif allow_linked_context:
                    repeated['repeated_reason', choice.forms[0]].append(choice)
                if alias := _parallel_action(choice.action):
                    parallel[choice.kind, alias[0]].append(choice)
                if allow_related_context:
                    if event := _ACTIVITY_VISIT.fullmatch(_action_text(choice)):
                        related['event_selection', event['name']].append(choice)
                    if choice.condition.endswith(('ので', 'から')):
                        related['common_reason', choice.paired_topic].append(choice)
            if allow_reply_reasons and choice.kind == 'availability_reason':
                target = _named_choice_object((choice.condition, choice.action, choice.forms, ''))
                if target and _short_text(target[0], 24):
                    replies['reply_reasons', target[0]].append(choice)
            continue
        if choice.setting:
            item = _named_choice_object((choice.condition, choice.action, choice.forms, ''))
            if item and _short_text(item[0], 24):
                topics['setting_decision', item[0]].append(choice)
            continue
        if (reading := choice.wish_and_performed) is not None:
            topics['wish_action', reading.wish].append(choice)
            if allow_wish_contrast:
                topics['wish_contrast', reading.plain_action].append(choice)
            if choice.record in records:
                feelings['feeling_contrast', reading.plain_action].append(choice)
            continue
        if choice.role_appraisal is not None:
            topics[choice.kind, choice.role_appraisal[0]].append(choice)
            continue
        if shared := _common_statement(choice):
            common[shared].append(choice)
        for topic in _topic(choice, field_text):
            topics['topic', topic].append(choice)
    contexts = {key: topics.pop(key) for key in tuple(topics) if key[0] == 'recorded_context'}
    # Keep every already-supported comparison first. Only then try
    # equivalent verbs/particles, without displacing an existing pair.
    for key in tuple(parallel):
        if parallel[key] == contexts.get(key):
            del parallel[key]
    # A stated role can already support a more specific reading of
    # the decision. Preserve it before trying the common action alone.
    role_pairs = {key: cases for key, cases in topics.items()
                  if key[0] == 'shared_action' and any('として' in c.condition for c in cases)}
    for key in role_pairs:
        del topics[key]
    # Prefer the original single-reason readings, then compare a
    # matching part of a multiple-reason record without splitting a node.
    joint = {key: cases for key, cases in joint.items() if key in multiple}
    # A generic action comparison can lose earlier decisions or the
    # explicit place/recipient distinguishing two otherwise similar actions.
    specific = {key: topics.pop(key) for key in tuple(topics) if key[0] in ('daily_condition', 'reply_sequence', 'activity_options', 'timed_contacts', 'consultation_turns', 'repeated_review', 'topic_consultations', 'revised_consultations', 'quoted_speakers', 'repeated_corrections', 'scoped_corrections', 'acceptance_reasons', 'deferred_replies', 'paired_requests')}
    # If only one of the two records states a reason, keep the other
    # record as context. Never use a partial pair to mask a third account.
    mixed_pairs = {}
    if allow_daily_context:
        from .daily_alternatives import competing_actions
        conflicts = None
        for (kind, topic), cases in topics.items():
            if kind != 'daily_context' or not (reasons := topics.get(('daily_alternatives', topic))):
                continue
            if conflicts is None:
                conflicts = competing_actions(source_material, mixed=True)
            if topic not in conflicts:
                mixed_pairs[kind, topic] = sorted(cases + reasons, key=lambda c: c.record)
    opposed_daily = None
    mixed_daily = mixed_context = None
    for comparison, cases in (*specific.items(), *topics.items(), *common.items(), *feelings.items(), *replies.items(), *role_pairs.items(),
                              *contexts.items(), *parallel.items(), *repeated.items(), *related.items(), *schedules.items(),
                              *joint.items(), *requests.items(), *mixed_pairs.items()):
        mode, _ = comparison
        if mode == 'daily_context' and len(cases) >= 2:
            if mixed_context is None:
                from .daily_alternatives import competing_actions
                mixed_context = competing_actions(source_material, split=True)
            if comparison[1] in mixed_context:
                continue
        if mode == 'daily_alternatives' and len(cases) >= 2:
            if mixed_daily is None:
                from .daily_alternatives import competing_actions
                mixed_daily = competing_actions(source_material)
            if comparison[1] in mixed_daily:
                continue
        if mode == 'daily_reasons' and len(cases) >= 2:
            # Include completed choices from the full history even when the
            # model left one out of the pair or the action was written first.
            if opposed_daily is None:
                opposed_daily = _opposed_daily_choices(source_material, original_sentences)
            cases = [c for c in cases if not any(r['field'] in opposed_daily for r in c.roots)]
        if mode == 'paired_requests' and len(cases) > 2:
            from .paired_requests import prefer_stated_reasons
            cases = prefer_stated_reasons(cases)
        if mode == 'deferred_replies' and len(cases) > 2:
            from .deferred_replies import prefer_stated_reasons
            cases = prefer_stated_reasons(cases)
        if mode == 'scoped_corrections' and len(cases) > 2:
            from .scoped_corrections import prefer_stated_reasons
            cases = prefer_stated_reasons(cases)
        if mode == 'repeated_corrections' and len(cases) > 2:
            from .repeated_corrections import prefer_stated_reasons
            cases = prefer_stated_reasons(cases)
        if mode == 'revised_consultations' and len(cases) > 2:
            from .revised_consultations import prefer_stated_reasons
            cases = prefer_stated_reasons(cases)
        if mode == 'quoted_speakers' and len(cases) > 2:
            from .quoted_speakers import prefer_explained_choice
            cases = prefer_explained_choice(cases)
        for left, right in combinations(cases, 2):
            compared = {left.record, right.record}
            same_action = _primary_structure_text_key(_action_text(left)) == _primary_structure_text_key(_action_text(right))
            same_context = _primary_structure_text_key(left.condition) == _primary_structure_text_key(right.condition)
            if (left.record == right.record or compared <= occupied or compared.intersection(used)
                    or not ({(left.record, left.action, left.condition), (right.record, right.action, right.condition)}
                            & novel_paths)
                    or (mode == 'topic' and same_context) or (mode in ('outcome', 'purpose') and same_action)
                    or (mode == 'wish_action' and left.wish_and_performed.performed == right.wish_and_performed.performed)
                    or (mode == 'wish_contrast' and left.wish_and_performed.wish == right.wish_and_performed.wish)
                    or (mode == 'role_appraisal' and _primary_structure_text_key(left.role_appraisal[1])
                        == _primary_structure_text_key(right.role_appraisal[1]))):
                continue
            if (entry := _structure(comparison, (left, right), records)) is None:
                continue
            if allow_reply_explanation and mode in ('request_context', 'request_aim', 'invitation_context', 'reply_purpose', 'reply_difference', 'reply_sequence', 'activity_options', 'timed_contacts', 'consultation_turns', 'repeated_review', 'topic_consultations', 'revised_consultations', 'quoted_speakers', 'repeated_corrections', 'scoped_corrections', 'acceptance_reasons', 'deferred_replies', 'paired_requests'):
                entry['paired_summary'] = True
            candidates.append(entry)
            used.update((left.record, right.record))
            break
    # A single recognized reason must not displace an established pair
    # whose second contact was expressed in a different construction.
    for refs, entry in single_contacts:
        if not refs.intersection(used):
            candidates.append(entry)
            used.update(refs)
    for choice in choices:
        # An exception to a simple contrast is still a recorded choice.
        # Keep the other occasion independently, without a causal edge.
        standalone = (choice.kind == 'daily_alternatives' and mixed_daily
                      and choice.paired_topic in mixed_daily)
        if choice.kind == 'acceptance_reasons' and len(source_material['records']) == 1:
            standalone = True
        if (choice.role_appraisal is not None or choice.setting or (choice.paired_topic and not standalone) or choice.kind == 'wish_action'
                or choice.record in used or choice.record in occupied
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
