"""Receive a qualified personal wish without turning the consultation into its outcome."""
import re

from .emlis_question import _LIMITED_CONSULTATION_WISH, _OPEN_SELF_UNDERSTANDING
from .emlis_self_understanding import _DISCLAIMED_WISH, _REPORT_OR_UNCERTAINTY


_CLAUSE = r'[^はがも。．.!！?？「」『』、，,\s]{1,48}'
_INSIGHT = re.compile(
    rf'(?P<scene>{_CLAUSE})で[、，,]?\s*(?P<object>{_CLAUSE})を先に選べるなら[、，,]?\s*'
    rf'(?P<wish>自分の{_CLAUSE}たい)と(?:気づ|気付)きました')
_UNWRITTEN_COMPARISON = re.compile(
    r'その気づきから(?:自然に)?生まれた(?:次の)?行動|'
    r'先取りしたいという欲求から|建設的な行動へと変わ|周囲との調和を損なわないという配慮の両方を(?:バランスよく)?持|'
    r'漠然とした気持ちだったのが')
_REASONS_IN_SOURCE = re.compile(r'気づきから|だから|きっかけ|欲求|建設的|調和|配慮|漠然|理由')


def initial_conditional_choice_reception(text, writer):
    """Use only the original fields admitted to this writer, including any past wish."""
    from emlis_ai_grounded_observation_plan import _top_level_text

    if (text.lstrip().startswith(('{', '[')) or not _UNWRITTEN_COMPARISON.search(text)
            or not _UNWRITTEN_COMPARISON.search(_top_level_text(text) or '')):
        return None
    records = writer.get('records') or ()
    if (not records or records[0]['scope'] != 'CURRENT_INPUT' or writer.get('user_frame_feedback')
            or records[0]['metadata'].get('emotions') != ['自己理解']
            or writer.get('response_purpose', {}).get('stage') not in {None, 'PRE_QUESTION'}):
        return None
    originals = []
    for record in records:
        fields = record['active_fields']
        if (record['active_state'] != 'RESOLVED' or any(field['source_role'] != 'ORIGINAL_INPUT'
                or _REASONS_IN_SOURCE.search(field['text']) for field in fields)):
            return None
        originals.append([field['text'].strip() for field in fields])

    if len(originals[0]) != 2:
        return None
    memo, action = originals[0]
    insight = _INSIGHT.match(memo)
    if not insight or _REPORT_OR_UNCERTAINTY.search(insight[0]) or _REPORT_OR_UNCERTAINTY.search(action):
        return None
    following = re.fullmatch(r'(?:[。．.]\s*|[ \t　]*[\r\n]+\s*)(?P<clause>[^。．.!！?？\r\n]+)[。．.]?',
                             memo[insight.end():])
    if not following:
        return None
    action = action.rstrip('。．.')
    consult = _LIMITED_CONSULTATION_WISH.fullmatch(action)
    if not consult or not insight['object'].endswith(consult['topic']):
        return None
    scene, target, wish = insight.group('scene', 'object', 'wish')
    if target not in text or wish not in text:
        return None
    denial = _DISCLAIMED_WISH.fullmatch(following['clause'])
    focus = _OPEN_SELF_UNDERSTANDING.fullmatch(following['clause'])
    if (not denial and not focus) or bool(focus) != (writer.get('response_purpose', {}).get('stage') == 'PRE_QUESTION'):
        return None

    # Use an admitted first-person history clause about the same setting and
    # object only. A prior record's exclusions do not become today's view.
    obj = re.escape(target) + r'を\s*'
    past = re.compile(rf'{re.escape(scene)}で(?:は)?[、，,]?\s*(?:{obj}先に|先に[、，,]?\s*{obj})'
                      r'知り(?:たいと思ってい(?:ました|た)|たかった(?:です)?)[。．.]?')
    has_prior = any(record['scope'] == 'PAST_RECORD' and len(fields) == 1 and past.fullmatch(fields[0])
                    for record, fields in zip(records[1:], originals[1:]))
    start = (f'以前の記録では、{target}を先に知りたいと書いていましたね。今回は、'
             if has_prior else f'{scene}で、')
    received = f'{target}を先に選べるなら、ご自身の{wish.removeprefix("自分の")}と気づいたんですね。'
    when, _, subject = action.replace('，', '、').replace(',', '、').rpartition('、')
    subject = re.sub(r'^自分', 'ご自身', subject.removesuffix('です')).replace('だけは相談', 'だけ相談').replace('だけを相談', 'だけ相談')
    consultation = (f'{when}は、' if when else '') + subject + 'ということも、Emlisに伝わりました。'
    if denial:
        consultation = denial['scope'] + 'たいわけではなく、' + consultation
    return start + received + '\n\n' + consultation
