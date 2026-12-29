"""Plan-specific reading of paired choices from the already admitted map.

Never write a new fact or edge. A temporal sequence, a wish or an unchosen
alternative alone is insufficient to put a reason above an action.
"""
from collections import Counter
import re

from .acceptance_reasons import (
    ACCEPTANCE_EDGE, DECISION_EDGE, REPLY_EDGES, comparison as acceptance_comparison, repeated_reply,
)
from .daily_alternatives import CAPACITY_EDGE, DAILY_EDGES, capacity_comparison, comparison as alternative_comparison
from .paired_requests import REQUESTS_EDGE, comparison as requests_comparison
from .deferred_replies import DEFERRED_EDGE, comparison as deferred_comparison
from .contact_reasons import CONTACT_EDGES, REASON as CONTACT_REASON, saved_comparison as contact_reasons, verified_contact
from .travel_changes import TRAVEL_EDGE, REASON as TRAVEL_REASON, saved_comparison as travel_comparison, verified_change
from .activity_places import PLACE_EDGE, PLACE_EDGES, saved_comparison as place_comparison, verified_place
from .activity_media import MEDIA_EDGES, MEDIA_SERIES_EDGE, saved_comparison as media_comparison, compare_for_reader
from .activity_times import TIME_EDGE, saved_comparison as time_comparison
from .activity_options import OPTION_EDGE, comparison as option_comparison
from .quoted_speakers import SPEAKER_EDGE, comparison as speaker_comparison
from .revised_consultations import REVISION_EDGE, comparison as revision_comparison
from .repeated_corrections import CORRECTION_EDGE, comparison as correction_comparison
from .scoped_corrections import SCOPED_EDGES, comparison as scoped_comparison
from .consultation_topics import TOPIC_EDGE, comparison as topic_comparison
from .repeated_review import REVIEW_EDGES, comparison as review_comparison
from .consultation_turns import CONSULT_EDGE, comparison as consultation_comparison
from .timed_contacts import CONTACT_EDGE, comparison as contact_comparison
from .reply_sequence import SEQUENCE_EDGE, comparison as sequence_comparison
from .reply_purpose import PURPOSE_EDGE, DIFFERENCE_EDGE, comparison as purpose_comparison, difference
from .ordinary_choice_evidence import (
    _CONTEXT_EDGE, _COMPETING_EDGE, _REPEATED_CONTEXT_EDGE, _REPEATED_REASON_EDGE, _context_action, _saved_context_parts,
    _COMMON_REASON_EDGE, _EVENT_SELECTION_EDGE, _SWAPPED_REASON_EDGE, _SCENE_REASON_EDGE, _SCENE_THOUGHT_EDGE, _context_separator, _REQUEST_EDGE,
    _INVITATION_EDGE, _SUPPORT_EDGE, _support_separator,
    _DAILY_EDGE, _DAILY_REASON, _ROLE_IN_SETTING, _WRITTEN_ROLE_APPRAISAL, _REPLY_REASON,
    _daily_action, _past_forms, _shared_action_forms, _shared_ground, _SHARED_ACTION_EDGE,
)


def _recorded_action(node):
    title = node['title']
    return title + ('。' if title.endswith(('ました', 'ませんでした')) else 'と記録しています。')


def _same_decision(axis, edge, pair):
    """Read two explicit grounds for one decision without ranking or generalising them."""
    action = pair[0]['title']
    if (edge['relation_kind'] != 'CONTEXT_CONTRAST' or action != pair[1]['title']
            or not action.endswith(('引き受けた', '引き受けました', '断った', '断りました'))
            or axis['criterion'] != f'二つの場面で、{action}と記録しています。'):
        return None
    reasons, labels = [], []
    for node in pair:
        clause, _, stated = node['explanation'].partition('、')
        if not clause or len(clause) > 48 or stated != _recorded_action(node):
            return None
        if clause.endswith('たくて'):
            label = clause[:-3] + 'たかった'
        elif clause.endswith(('ために', 'ように')):
            label = clause
        elif clause.endswith('ため'):
            label = clause[:-2]
        else:
            return None
        if not label:
            return None
        labels.append(label)
        reasons.append(clause)
    if (labels[0] == labels[1] or any(re.search(r'かもしれ|らしい|と聞いた|と聞きました', s) for s in labels)):
        return None
    decision = action.replace('引き受けました', '引き受けた').replace('断りました', '断った')
    return decision, reasons, labels


def _shared_action(axis, edge, pair):
    if edge['relation_kind'] != 'CONTEXT_CONTRAST' or edge['label'] != _SHARED_ACTION_EDGE:
        return None
    branches = []
    for node in pair:
        clause, _, action = node['explanation'].partition('、')
        stated = action.removesuffix('。')
        forms = _shared_action_forms(stated, clause)
        if (not forms or stated not in forms or _shared_ground(clause) != node['title']
                or axis['title'] != forms[0] + '二つの場面'):
            return None
        # Preserve each surface: the selected IF anchor must still appear
        # in that node's own complete explanation.
        branches.append((clause, stated))
    first, second = [n['title'] for n in pair]
    if first == second:
        return None
    plain, polite = forms
    criterion = axis['criterion']
    if criterion == f'「{plain}」という点は、二つの記録に共通しています。':
        purposes = [bool(re.search(r'[いきぎしじちにひびみりえけげせぜてでねべめれ]たかった$', x))
                    for x in (first, second)]
        if sum(purposes) == 1 and (first, second)[purposes.index(False)].endswith(('ていた', 'でいた')):
            parts = [f'「{label}」という' + ('目的' if purpose else 'そのときの事情')
                     for label, purpose in zip((first, second), purposes, strict=True)]
            description = f'どちらも{polite}。一方では{parts[0]}を、もう一方では{parts[1]}を理由に挙げています。'
        else:
            description = (f'一方では「{first}」、もう一方では「{second}」。'
                           f'理由は違っても、どちらのときも{polite}。')
    elif criterion.startswith(f'「{first}」と書いた記録には') and f'「{second}」と書いた記録には' in criterion:
        description = f'どちらのときも{polite}。{criterion}同じ選択でも、その理由と一緒に記録した気持ちには違いがあります。'
    else:
        return None
    if len(description) <= 360:
        return branches, description


def _decision_comparison(decision, labels):
    # Name the distinction only if both sides of it are actually present.
    # Otherwise keep the person's conditions, without turning them into motives.
    role = re.compile(r'((?:部下|上司|先輩|後輩|同僚|友人|仲間)として)([^、。]{1,30})たかった')
    interest = re.compile(r'([^、。]{1,30})に興味があった')
    for wish, focus in (labels, labels[::-1]):
        if (a := role.fullmatch(wish)) and (b := interest.fullmatch(focus)):
            return (f'{decision}二つの場面では、何に目を向けていたかが違います。'
                    f'一方は{a[1]}{a[2]}たいという思い、もう一方は{b[1]}への興味が、'
                    'それぞれ同じ返事につながりました。')
    return (f'{decision}という返事は同じでも、そこに至るまでに違いがあります。'
            f'一方では「{labels[0]}」、もう一方では「{labels[1]}」という理由で、その返事をしています。')


def _role(node):
    thought, sep, action = node['explanation'].partition('。')
    if not sep or action != _recorded_action(node):
        return None
    match = _ROLE_IN_SETTING.fullmatch(thought) or _WRITTEN_ROLE_APPRAISAL.fullmatch(thought)
    if match:
        return match['role'], match['interpretation'], thought + '。'


def _repeated_context(axis, edge, pair):
    """Show both original action forms, without treating a thought as an explanation."""
    from .ordinary_structure_evidence import _context_key
    if edge['relation_kind'] != 'CONTEXT_CONTRAST' or edge['label'] not in (_REPEATED_CONTEXT_EDGE, _REPEATED_REASON_EDGE):
        return None
    reasons = edge['label'] == _REPEATED_REASON_EDGE
    branches = []
    for node in pair:
        sentence = node['explanation'].removesuffix('。')
        thought, _, stated = sentence.rpartition('、' if reasons or 'なくて、' in sentence else '。')
        parts = _saved_context_parts(thought)
        actual = _context_action(stated)
        if (not parts or parts[2] != reasons or not actual or stated not in actual[2]
                or axis['title'] != actual[2][0] + '二つの場面'):
            return None
        branches.append((thought, stated, parts))
    (first, _, a), (second, _, b) = branches
    if reasons:
        if not a[0] or not b[0] or axis['criterion'] != f'どちらの場面でも{actual[2][1]}。':
            return None
        same = _context_key(a[1]) == _context_key(b[1])
        if [n['title'] for n in pair] != ([a[0], b[0]] if same else [a[1], b[1]]):
            return None
        if same and _context_key(a[0]) == _context_key(b[0]):
            return None
        if same and a[1] == b[1]:
            description = (f'一方には「{a[0]}」、もう一方には「{b[0]}」という違いがあります。'
                           f'それでも、どちらも「{a[1]}」という理由で{actual[2][1]}。')
        else:
            description = (f'{actual[2][0]}ことは同じでも、そこに至るまでに違いがあります。'
                           f'「{a[0]}」と書いた場面では「{a[1]}」、'
                           f'「{b[0]}」と書いた場面では「{b[1]}」と理由を挙げています。')
        if len(description) <= 360:
            return branches, description
        return None
    if a[1] == b[1] or [n['title'] for n in pair] != [first, second]:
        return None
    if a[0] and a[0] == b[0]:
        description = (f'二つの場面には「{a[0]}」という共通点があります。'
                       f'一方では「{a[1]}」、もう一方では「{b[1]}」と書いていて、どちらのときも{actual[2][1]}。')
    else:
        description = (f'「{first}」と書いたときも、「{second}」と書いたときも、{actual[2][1]}。')
    return branches, description


def _recorded_context_pair(axis, edge, pair):
    """Keep one branch per entry. A nearby thought is not necessarily a reason."""
    if edge['relation_kind'] == 'CONTEXT_CONTRAST' and edge['label'] in (_COMMON_REASON_EDGE, _EVENT_SELECTION_EDGE):
        from .ordinary_structure_evidence import _related_comparison
        thoughts = []
        for node in pair:
            suffix = node['title'] + '。'
            if not node['explanation'].endswith(suffix):
                return None
            lead = node['explanation'][:-len(suffix)]
            parts = _saved_context_parts(lead[:-1])
            if not parts or lead[-1] != _context_separator(lead[:-1]):
                return None
            thoughts.append(lead[:-1])
        activity = axis['title'].removesuffix('についての二つの選択') if axis['title'].endswith('についての二つの選択') else None
        result = _related_comparison([n['title'] for n in pair], thoughts, activity=activity)
        if result and result[:4] == (axis['title'], axis['criterion'], axis['description'], edge['label']):
            caption = (f'「{pair[0]["title"]}」と「{pair[1]["title"]}」という二つの選択がありました。'
                       if edge['label'] == _EVENT_SELECTION_EDGE else result[1])
            return result[5], thoughts, result[4], caption
        return None
    if edge['relation_kind'] != 'CONTEXT_CONTRAST' or edge['label'] not in (_CONTEXT_EDGE, _COMPETING_EDGE, _SWAPPED_REASON_EDGE):
        return None
    pairs = []
    for node in pair:
        actual = _context_action(node['title'], axis['title'].removesuffix('かどうか'))
        suffix = node['title'] + '。'
        if (not actual or axis['title'] != actual[0] + 'かどうか'
                or not node['explanation'].endswith(suffix)):
            return None
        lead = node['explanation'][:-len(suffix)]
        text = lead[:-1]
        parts = _saved_context_parts(text)
        if not parts or lead[-1] != _context_separator(lead[:-1]):
            return None
        pairs.append((actual, text, parts))
    (x, first, a), (y, second, b) = pairs
    if x[1] == y[1] or a[1] == b[1]:
        return None
    if edge['label'] == _SWAPPED_REASON_EDGE and (a[0], a[1]) != (b[1], b[0]):
        return None
    if (edge['label'] in (_COMPETING_EDGE, _SWAPPED_REASON_EDGE)) != bool(a[0] and b[0] and a[2] and b[2]):
        return None
    if a[2] and b[2]:
        caption = f'{x[2][0]}理由は「{a[1]}」、{y[2][0]}理由は「{b[1]}」です。'
        if edge['label'] == _SWAPPED_REASON_EDGE:
            detail = (f'どちらの記録にも「{a[0]}」と「{a[1]}」の両方があります。'
                      f'{x[2][0]}理由は「{a[1]}」、{y[2][0]}理由は「{b[1]}」です。'
                      '二つの場面で、理由として挙げたことが入れ替わっています。')
        elif a[0] and (a[0], a[1]) == (b[1], b[0]):
            detail = (f'「{a[0]}」と「{a[1]}」は、二つの場面に共通しています。'
                      f'そのうち、{x[2][0]}理由として挙げたのは「{a[1]}」、'
                      f'{y[2][0]}理由として挙げたのは「{b[1]}」です。')
        elif a[0] and a[0] == b[0]:
            detail = (f'どちらの場面にも「{a[0]}」と書いています。'
                      f'そのうえで、{x[2][0]}ときに挙げた理由は「{a[1]}」、'
                      f'{y[2][0]}ときに挙げた理由は「{b[1]}」です。')
        elif a[0] or b[0]:
            detail = f'{first}、{x[2][1]}。一方、{second}、{y[2][1]}。'
        else:
            detail = caption
        label = '選んだ理由'
    else:
        pieces = [f'{thought}、{act[2][1]}。' if parts[2] else
                  f'{act[2][0]}ときの記録には「{thought}」とあります。'
                  for act, thought, parts in pairs]
        detail = pieces[0] + '一方、' + pieces[1]
        label = '一緒に書いたこと'
        if a[0] and a[0] == b[0] and not a[2] and not b[2]:
            detail = (f'「{a[0]}」という点は二つの場面に共通しています。'
                      f'そのほかに、{x[2][0]}ときは「{a[1]}」、{y[2][0]}ときは「{b[1]}」と書いています。')
        caption = (f'「{first}」の記録では「{pair[0]["title"]}」、'
                   f'「{second}」の記録では「{pair[1]["title"]}」です。') if not a[2] and not b[2] else detail
    if axis['criterion'].startswith('「') and 'という記録には' in axis['criterion']:
        detail += axis['criterion']
        caption = axis['criterion']
    return label, (first, second), detail, caption



def _pair(axis, edge, pair):
    left, right = [node['title'] for node in pair]
    if edge['relation_kind'] == 'SHARED_MEANING':
        goal = re.fullmatch('どちらの場面でも「([^「」\\n]{1,80})」と目的を書いています。', axis['criterion'])
        wish = re.fullmatch(r'どちらの場面でも、([^「」\n]{1,78}たい)という目的をもって行動しています。', axis['criterion'])
        clause = goal[1] if goal else wish[1][:-2] + 'たくて' if wish else None
        if (clause and left != right and edge['label'] == '二つの行動に共通して書いた目的'
                and all(n['explanation'] == f"{clause}、{_recorded_action(n)}" for n in pair)):
            purpose = goal[1] if goal else wish[1]
            return '行動の目的', [clause] * 2, (
                f'「{left}」と「{right}」。この二つの場面で、取った行動は違っても、'
                f'どちらの行動を選ぶときにも「{purpose}」という目的がありました。')
        return None
    if edge['relation_kind'] != 'CONTEXT_CONTRAST':
        return None
    if edge['label'] == _DAILY_EDGE:
        reasons, actions, grounds = [], [], []
        for node in pair:
            reason, _, stated = node['explanation'].partition('、')
            match = _DAILY_REASON.fullmatch(reason)
            action = _daily_action(node['title'])
            if not match or not action or stated != node['title'] + '。' or axis['title'] != action[0] + 'かどうか':
                return None
            reasons.append(reason)
            actions.append(action)
            grounds.append(match['ground'])
        if actions[0][1] == actions[1][1] or grounds[0] == grounds[1]:
            return None
        description = (f'{actions[0][2][0]}のは、{grounds[0]}からです。'
                       f'一方、{actions[1][2][0]}のは、{grounds[1]}からです。')
        if axis['criterion'].startswith('「'):
            description += axis['criterion']
        return '選んだ理由', reasons, description
    if axis['title'].endswith('のことを考えて決めた返事') and edge['label'] == '相手について考えたことと返事の違い':
        from .ordinary_choice_evidence import _forecast_parts
        topic = axis['title'].removesuffix('のことを考えて決めた返事')
        reasons, branches = [], []
        for node in pair:
            thought, _, action = node['explanation'].rpartition('ので、')
            initial, match = _forecast_parts(thought)
            if not match or match['person'] != topic or action not in (node['title'] + '。', node['title'] + 'と書いています。'):
                return None
            reasons.append(thought)
            branches.append((initial, match, node['title']))
        if reasons[0] != reasons[1] and left != right:
            if any(initial for initial, _, _ in branches):
                description = f'{topic}への影響を考えた二つの場面で、実際の返事が分かれています。'
                for lead, (initial, thought, reply) in zip(('一方では', 'もう一方では'), branches, strict=True):
                    description += lead + '、'
                    if initial:
                        description += f'いったん「{initial["option"]}か」と考えました。'
                    description += f'{thought[0]}ので、実際には「{reply}」と書いています。'
                return '選んだ理由', reasons, description
            return '選んだ理由', reasons, (
                f'二つの返事の分かれ目は、{topic}にどんな影響がありそうだと考えたかでした。'
                f'「{reasons[0]}」ときには「{left}」、「{reasons[1]}」ときには「{right}」。'
                f'返事は違っても、どちらのときも{topic}の立場に目を向けています。')
    if axis['title'].endswith('の捉え方と行動'):
        a, b = map(_role, pair)
        if (a and b and a[0] == b[0] and a[1] != b[1] and axis['title'].endswith(a[0] + 'の捉え方と行動')):
            topic = axis['title'].removesuffix('の捉え方と行動')
            return '役割の捉え方', [a[2], b[2]], (
                f'同じ{topic}でも、「{a[1]}」と捉えたときには「{left}」、'
                f'「{b[1]}」と捉えたときには「{right}」と書いています。'
                '二つの記録を並べると、自分の役目をどう考えたかと、その場で取った行動のつながりが見えてきます。')
    reasons = []
    for node in pair:
        reason, _, action = node['explanation'].partition('、')
        match = _REPLY_REASON.fullmatch(reason)
        if not match or action != node['title'] + '。':
            return None
        reasons.append(match)
    if edge['label'] == '引き受けた理由と断った理由' and reasons[0]['topic'] != reasons[1]['topic']:
        subject = axis['title'].removesuffix('への返事が分かれた理由')
        plain = [a.replace('引き受けました', '引き受けた').replace('断りました', '断った') for a in (left, right)]
        if set(plain) == {subject + 'を引き受けた', subject + 'を断った'}:
            return '選んだ理由', [m[0] for m in reasons], (
                f'{subject}への返事を決めるとき、目を向けたことが違います。'
                f'一方では「{reasons[0][0]}」という理由で「{left}」、'
                f'もう一方では「{reasons[1][0]}」という理由で「{right}」と書いています。')
    if (reasons[0]['topic'] == reasons[1]['topic'] and left != right
            and ('なかった' in reasons[0][0] or 'ありません' in reasons[0][0]) !=
                ('なかった' in reasons[1][0] or 'ありません' in reasons[1][0])):
        return '選んだ理由', [m[0] for m in reasons], (
            axis['criterion'] + f'「{reasons[0][0]}」と書いたときには「{left}」、'
            f'「{reasons[1][0]}」と書いたときには「{right}」という選択をしています。')


def _single_reason(axis, section):
    # Older saved maps can still contain 「〜ました場面」「〜たくてと記録」.
    # Only rephrase the exact single-scene template, never a free-form reading.
    action = axis['title'].removesuffix('場面')
    criterion = f'この場面では、{action}と記録しています。'
    prefix, ending = criterion + 'そのとき、', 'と記録しています。'
    description = axis['description']
    if (axis['title'] != action + '場面' or axis['criterion'] != criterion
            or not description.startswith(prefix) or not description.endswith(ending)):
        return
    reason = description[len(prefix):-len(ending)]
    forms = _past_forms(action, reason)
    if not forms or not reason or re.search(r'[。！？「」\n]', reason):
        return
    ending = max((form for form in forms if action.endswith(form)), key=len, default=None)
    if not ending:
        return
    stem = action.removesuffix(ending)
    link = '' if reason.endswith(('たくて', 'ために', 'ように')) else 'ため'
    # Finite predicate dictionaries need not list the plain form first.
    if len(forms) == 2 and forms[0].endswith(('ました', 'ませんでした')):
        forms = forms[::-1]
    section['title'] = stem + forms[0] + '理由'
    section['description'] = f'{reason}{link}、{stem}{forms[1]}。'


def add_choice_flows(axes, sections, nodes, edges, *, tier):
    """Only decorate unambiguous choices on fresh, plan-specific view objects."""
    by_ref = {n['node_ref']: n for n in nodes}
    uses = Counter(ref for axis in axes for ref in axis['node_refs'])
    for axis, section in zip(axes, sections, strict=True):
        refs = section['node_refs']
        if axis['scope'] == 'in_this_record' and len(axis['node_refs']) == 1:
            from .acceptance_reasons import verified_acceptance
            node = by_ref.get(refs[0]) if refs else None
            if node and (contact := verified_contact(axis, node)):
                if tier == 'premium':
                    node['context'] = [CONTACT_REASON, contact.reason]
                    section['description'] = node['summary'] = contact.detail
                continue
            if node and (change := verified_change(axis, node)):
                if tier == 'premium':
                    node['context'] = [TRAVEL_REASON, change.reason]
                    section['description'] = node['summary'] = change.detail
                continue
            if node and (scene := verified_place(axis, node)):
                if tier == 'premium':
                    node['context'] = ['選んだ理由', scene.reason]
                    section['description'] = node['summary'] = scene.detail
                continue
            if node and (reading := verified_acceptance(axis, node)):
                node['explanation'] = reading['description']
                if tier == 'premium':
                    node['context'] = [reading['context'], reading['label']]
                    section['description'] = reading['detail']
                continue
            from .answered_replies import verified_reply
            if node and (reading := verified_reply(axis, node)):
                node['explanation'] = reading['description']
                if tier == 'premium':
                    node['context'] = reading['context']
                    section['description'] = node['explanation'] = reading['detail']
                continue
            _single_reason(axis, section)
            continue
        if (axis['scope'] != 'across_records' or not 2 <= len(refs) <= 4 or refs != axis['node_refs']
                or any(uses[r] != 1 or r not in by_ref for r in refs)):
            continue
        links = [e for e in edges if e['from_ref'] in refs or e['to_ref'] in refs]
        if len(refs) > 2:
            if tier in ('plus', 'premium') and links and links[0]['label'] in (TIME_EDGE, PLACE_EDGE, MEDIA_SERIES_EDGE):
                from .activity_series import project
                project(axis, section, [by_ref[r] for r in refs], links, tier)
            continue
        if (len(links) != 1 or {links[0]['from_ref'], links[0]['to_ref']} != set(refs)
                or (links[0]['explanation'] != axis['criterion']
                    and not (links[0]['relation_kind'] == 'CONTEXT_CONTRAST'
                             and links[0]['label'] in (_REQUEST_EDGE, _INVITATION_EDGE, PURPOSE_EDGE, DIFFERENCE_EDGE, SEQUENCE_EDGE, OPTION_EDGE, CONTACT_EDGE, CONSULT_EDGE, *REVIEW_EDGES, TOPIC_EDGE, REVISION_EDGE, SPEAKER_EDGE, CORRECTION_EDGE, *SCOPED_EDGES, *REPLY_EDGES, DEFERRED_EDGE, REQUESTS_EDGE, *PLACE_EDGES, TIME_EDGE, *MEDIA_EDGES, TRAVEL_EDGE, *CONTACT_EDGES, *DAILY_EDGES)
                             and links[0]['explanation'] == axis['description'] and len(axis['description']) <= 160))):
            continue
        pair = [by_ref[r] for r in refs]
        if any(n.get('node_kind') != 'CHOICE_OUTPUT' or n.get('perspective') != 'SELF'
               or n['context'] or n['unknowns'] or not n.get('evidence_badge_count') for n in pair):
            continue
        if (links[0]['relation_kind'] == 'CONTEXT_CONTRAST'
                and links[0]['label'] in (_REQUEST_EDGE, _INVITATION_EDGE, _SUPPORT_EDGE, PURPOSE_EDGE, DIFFERENCE_EDGE, SEQUENCE_EDGE, OPTION_EDGE, CONTACT_EDGE, CONSULT_EDGE, *REVIEW_EDGES, TOPIC_EDGE, REVISION_EDGE, SPEAKER_EDGE, CORRECTION_EDGE, *SCOPED_EDGES, *REPLY_EDGES, DEFERRED_EDGE, REQUESTS_EDGE, *PLACE_EDGES, TIME_EDGE, *MEDIA_EDGES, TRAVEL_EDGE, *CONTACT_EDGES, *DAILY_EDGES)):
            if links[0]['label'] in (PURPOSE_EDGE, DIFFERENCE_EDGE, SEQUENCE_EDGE, OPTION_EDGE, CONTACT_EDGE, CONSULT_EDGE, *REVIEW_EDGES, TOPIC_EDGE, REVISION_EDGE, SPEAKER_EDGE, CORRECTION_EDGE, *SCOPED_EDGES, *REPLY_EDGES, DEFERRED_EDGE, REQUESTS_EDGE, *PLACE_EDGES, TIME_EDGE, *MEDIA_EDGES, TRAVEL_EDGE, *CONTACT_EDGES, *DAILY_EDGES):
                compare = {PURPOSE_EDGE: purpose_comparison, DIFFERENCE_EDGE: difference,
                           SEQUENCE_EDGE: sequence_comparison, OPTION_EDGE: option_comparison,
                           CONTACT_EDGE: contact_comparison, CONSULT_EDGE: consultation_comparison,
                           **dict.fromkeys(REVIEW_EDGES, review_comparison), TOPIC_EDGE: topic_comparison,
                           REVISION_EDGE: revision_comparison, SPEAKER_EDGE: speaker_comparison,
                           CORRECTION_EDGE: correction_comparison, **dict.fromkeys(SCOPED_EDGES, scoped_comparison),
                           **dict.fromkeys(REPLY_EDGES, acceptance_comparison), ACCEPTANCE_EDGE: repeated_reply,
                           DEFERRED_EDGE: deferred_comparison,
                           REQUESTS_EDGE: requests_comparison, **dict.fromkeys(PLACE_EDGES, place_comparison),
                           TIME_EDGE: time_comparison, **dict.fromkeys(MEDIA_EDGES, media_comparison),
                           TRAVEL_EDGE: travel_comparison, **dict.fromkeys(CONTACT_EDGES, contact_reasons), **dict.fromkeys(DAILY_EDGES, alternative_comparison),
                           CAPACITY_EDGE: capacity_comparison}[links[0]['label']]
                originals = [node['explanation'] for node in pair]
                if links[0]['label'] in (*MEDIA_EDGES, *PLACE_EDGES, *CONTACT_EDGES, TIME_EDGE, TRAVEL_EDGE):
                    branches = compare(originals, [node['title'] for node in pair])
                elif links[0]['label'] in (DECISION_EDGE, REQUESTS_EDGE, DEFERRED_EDGE):
                    branches = compare(originals, labels=[node['title'] for node in pair], heading=axis['title'])
                else:
                    branches = compare(originals)
            else:
                from .ordinary_structure_evidence import _request_comparison, _support_comparison
                from .ordinary_choice_evidence import _reply_explanation
                support = links[0]['label'] == _SUPPORT_EDGE
                invitation = links[0]['label'] == _INVITATION_EDGE
                separator = _support_separator if support else _context_separator
                thoughts, actions = [], []
                explained = False
                for node in pair:
                    text = node['explanation']
                    if not support and text.endswith('。') and (reading := _reply_explanation(text, invitation=invitation)):
                        thought, action = reading
                        explained = True
                    elif (row := re.fullmatch(r'(.+)([、。])([^、。]+)。', text)) and row[2] == separator(row[1]):
                        thought, action = row[1], row[3]
                    else:
                        break
                    thoughts.append(thought)
                    actions.append(action)
                if len(actions) != 2:
                    continue
                if links[0]['label'] == _SUPPORT_EDGE:
                    branches = _support_comparison(actions, thoughts)
                else:
                    # Preserve the exact wording check for older saved pairs.
                    branches = _request_comparison(actions, thoughts, invitation=invitation, explained=explained,
                                                   saved_pair_lead=axis['criterion'].startswith('どちらも、'))
            if (links[0]['label'] == SPEAKER_EDGE and branches and branches['description'] != axis['description']):
                # Earlier maps listed repeated lines separately, then marked
                # each repeat. Rebuild both from the original quotes only.
                quotes = [n['explanation'] for n in pair]
                branches = speaker_comparison(quotes, previous=True)
                if branches and branches['description'] != axis['description']:
                    branches = speaker_comparison(quotes, original_wording=True)
            if (not branches or ('edge' in branches and branches['edge'] != links[0]['label'])
                    or branches['labels'] != [n['title'] for n in pair]
                    or any(branches[k] != axis[k] for k in ('title', 'criterion', 'description'))):
                continue
            # Only after validating the full original wording above.
            # Reading an older saved map does not rewrite its evidence.
            if links[0]['label'] in MEDIA_EDGES and not branches.get('contextual'):
                reading = compare_for_reader([n['explanation'] for n in pair])
                if reading:
                    section['title'], section['description'], detail = reading
                    branches = dict(branches, description=section['description'], detail=detail)
            # A limited commitment compares the same task on two occasions.
            # Keep the stored evidence label and clarify the displayed link.
            if links[0]['label'] == REQUESTS_EDGE and branches.get('reading_edge'):
                links[0]['label'] = branches['reading_edge']
            if len(branches['description']) <= 160:
                links[0]['explanation'] = branches['description']
            if tier in ('plus', 'premium') and links[0]['label'] == PLACE_EDGE and 'plus_reading' in branches:
                section['title'] = branches.get('reading_title', section['title'])
                section['description'] = links[0]['explanation'] = branches['plus_reading']
            if 'current_explanations' in branches:
                # Preserve revision history in the saved evidence only.
                for node, current in zip(pair, branches['current_explanations'], strict=True):
                    node['explanation'] = current
            if tier == 'plus' and 'choice_titles' in branches:
                # Only the paid projection gets these headings. The saved
                # titles, original evidence and the Free figure stay intact.
                titles = branches['choice_titles']
                summaries = branches.get('choice_summaries', titles)
                for node, title, summary in zip(pair, titles, summaries, strict=True):
                    if node['summary'] == node['title']:
                        node['summary'] = summary
                    node['title'] = title
            if tier == 'premium':
                section['description'] = branches['detail']
                titles = branches.get('flow_titles', branches['labels'])
                for index, (node, action, context) in enumerate(zip(pair, titles, branches['contexts'], strict=True)):
                    simple = node['summary'] == action or ('choice_titles' in branches and node['summary'] == node['title'])
                    node['title'] = action
                    node['context'] = context
                    # The item detail and its accessibility label read the
                    # summary, not the structured context displayed elsewhere.
                    if 'flow_summaries' in branches and simple:
                        node['summary'] = branches['flow_summaries'][index]
                    elif branches.get('summarize_reasons') and simple:
                        node['summary'] = context[1] + '。'
            continue
        if (links[0]['relation_kind'] == 'CONTEXT_CONTRAST'
                and links[0]['label'] in (_SCENE_REASON_EDGE, _SCENE_THOUGHT_EDGE)):
            from .ordinary_structure_evidence import _scene_reason_comparison
            # Recheck the two full explanations against the saved axis
            # before decorating either branch of this plan's projection.
            linked = links[0]['label'] == _SCENE_REASON_EDGE
            separator = '、' if linked else '。'
            rows = [n['explanation'].removesuffix('。').rpartition(separator) for n in pair]
            actions = [r[2] for r in rows]
            thoughts = [r[0] for r in rows]
            branches = _scene_reason_comparison(actions, thoughts)
            if (not branches or branches['linked'] != linked or branches['labels'] != [n['title'] for n in pair]
                    or any(branches[k] != axis[k] for k in ('title', 'criterion', 'description'))):
                continue
            links[0]['explanation'] = branches['caption']
            if tier == 'premium':
                section['description'] = branches['detail']
                for node, thought, action in zip(pair, thoughts, actions, strict=True):
                    node['title'] = action
                    node['context'] = ['選んだ理由' if linked else '一緒に書いたこと', thought]
            continue
        if recorded := _recorded_context_pair(axis, links[0], pair):
            label, thoughts, detail, caption = recorded
            if len(caption) <= 160:
                links[0]['explanation'] = caption
            if tier == 'premium' and len(detail) <= 360 and all(len(t) <= 120 for t in thoughts):
                section['description'] = detail
                for node, thought in zip(pair, thoughts, strict=True):
                    node['context'] = [label, thought]
            continue
        same = _same_decision(axis, links[0], pair)
        if same:
            decision, reasons, labels = same
            links[0]['label'] = '同じ返事に至った二つの理由'
            links[0]['explanation'] = f'{decision}ことは同じでも、書かれた理由が違います。'
            if tier == 'plus':
                section['description'] = (f'{decision}二つの場面があります。'
                                          f'一方では「{labels[0]}」、もう一方では「{labels[1]}」と理由を書いています。')
                for node, label in zip(pair, labels, strict=True):
                    node['title'] = label
            else:
                section['description'] = _decision_comparison(decision, labels)
                for node, reason in zip(pair, reasons, strict=True):
                    node['context'] = ['選んだ理由', reason]
            continue
        if repeated := _shared_action(axis, links[0], pair):
            branches, description = repeated
            for node, (reason, action) in zip(pair, branches, strict=True):
                if node['summary'] == node['title']:
                    node['summary'] = node['explanation']
                if tier == 'premium':
                    node['title'] = action
                    node['context'] = ['選んだ理由', reason]
            if tier == 'premium':
                section['description'] = description
            continue
        if tier != 'premium':
            continue
        if repeated := _repeated_context(axis, links[0], pair):
            branches, section['description'] = repeated
            for node, (thought, action, _) in zip(pair, branches, strict=True):
                node['title'] = action
                node['context'] = ['選んだ理由' if links[0]['label'] == _REPEATED_REASON_EDGE else '一緒に書いたこと', thought]
            continue
        result = _pair(axis, links[0], pair)
        if result:
            label, meanings, description = result
            if len(description) <= 360 and all(len(t) <= 120 for t in meanings):
                section['description'] = description
                for node, meaning in zip(pair, meanings, strict=True):
                    node['context'] = [label, meaning]
