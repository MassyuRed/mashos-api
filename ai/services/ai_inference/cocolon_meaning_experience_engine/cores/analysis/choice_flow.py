"""Premium reading of paired choices from the already admitted map.

Never write a new fact or edge. A temporal sequence, a wish or an unchosen
alternative alone is insufficient to put a reason above an action.
"""
from collections import Counter
import re

from .ordinary_choice_evidence import _ROLE_IN_SETTING, _WRITTEN_ROLE_APPRAISAL, _AVAILABILITY_REASON


def _role(node):
    thought, sep, action = node['explanation'].partition('。')
    if not sep or action != node['title'] + '。':
        return None
    match = _ROLE_IN_SETTING.fullmatch(thought) or _WRITTEN_ROLE_APPRAISAL.fullmatch(thought)
    if match:
        return match['role'], match['interpretation'], thought + '。'


def _pair(axis, edge, pair):
    left, right = [node['title'] for node in pair]
    if edge['relation_kind'] == 'SHARED_MEANING':
        goal = re.fullmatch('どちらの場面でも「([^「」\\n]{1,80})」と目的を書いています。', axis['criterion'])
        if (goal and left != right and edge['label'] == '二つの行動に共通して書いた目的'
                and all(n['explanation'] == f"{goal[1]}、{n['title']}と記録しています。" for n in pair)):
            return '行動の目的', [goal[1]] * 2, (
                f'「{left}」と「{right}」。この二つの場面で、取った行動は違っても、'
                f'どちらの行動を選ぶときにも「{goal[1]}」という目的がありました。')
        return None
    if edge['relation_kind'] != 'CONTEXT_CONTRAST':
        return None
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
        match = _AVAILABILITY_REASON.fullmatch(reason)
        if not match or action != node['title'] + '。':
            return None
        reasons.append(match)
    if (reasons[0]['topic'] == reasons[1]['topic'] and left != right
            and ('なかった' in reasons[0][0] or 'ありません' in reasons[0][0]) !=
                ('なかった' in reasons[1][0] or 'ありません' in reasons[1][0])):
        return '選んだ理由', [m[0] for m in reasons], (
            axis['criterion'] + f'「{reasons[0][0]}」と書いたときには「{left}」、'
            f'「{reasons[1][0]}」と書いたときには「{right}」という選択をしています。')


def add_choice_flows(axes, sections, nodes, edges):
    """Only decorate unambiguous pairs on fresh, plan-specific view objects."""
    by_ref = {n['node_ref']: n for n in nodes}
    uses = Counter(ref for axis in axes for ref in axis['node_refs'])
    for axis, section in zip(axes, sections, strict=True):
        refs = section['node_refs']
        if (axis['scope'] != 'across_records' or len(refs) != 2 or refs != axis['node_refs']
                or any(uses[r] != 1 or r not in by_ref for r in refs)):
            continue
        links = [e for e in edges if e['from_ref'] in refs or e['to_ref'] in refs]
        if (len(links) != 1 or {links[0]['from_ref'], links[0]['to_ref']} != set(refs)
                or links[0]['explanation'] != axis['criterion']):
            continue
        pair = [by_ref[r] for r in refs]
        if any(n.get('node_kind') != 'CHOICE_OUTPUT' or n.get('perspective') != 'SELF'
               or n['context'] or n['unknowns'] or not n.get('evidence_badge_count') for n in pair):
            continue
        result = _pair(axis, links[0], pair)
        if result:
            label, meanings, description = result
            if len(description) <= 360 and all(len(t) <= 120 for t in meanings):
                section['description'] = description
                for node, meaning in zip(pair, meanings, strict=True):
                    node['context'] = [label, meaning]
