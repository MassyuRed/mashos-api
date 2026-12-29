"""Read an explicit explanation against its own recorded choice."""
import re

from emlis_ai_safety_triage import build_emlis_safety_triage_decision
from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import _CHOICE_ACTION, _choice_particle
from cocolon_meaning_experience_engine.interpretation_update import needs_explanation
from cocolon_meaning_experience_engine.natural_reply_cognition import source_context_allows_finite_hints

# Limit this reading to an explicit reason, not a guess, reported speech,
# advice, a correction to the action itself or another person's intention.
_PURPOSE = re.compile(
    r'[ぁ-んァ-ヺー一-龠々]{1,47}(?<![冷重眠煙])(?<!ありが)(?<!めで)'
    r'(?:たかった|たくなかった|たいと思った|たくないと思った)')
# Checking a roster is not evidence that the job was assigned to the writer.
_STATED_DUTY = {'自分の担当だった', '自分の担当ではなかった'}
_CIRCUMSTANCE = re.compile(
    r'[ぁ-んァ-ヺー一-龠々]{1,40}(?:が壊れた|が壊れていた|が使えなくなった|が手元にあった|が手元になかった'
    r'|が残っていた|があった|がなかった|が空いていた|が空いていなかった|が重なった|が重なっていた'
    r'|が入った|が入っていた|が必要になった|が間に合わなかった)')
_UNCLEAR = re.compile(r'訂正|違[いうっ]|ではなく|じゃなく|本当は|だけど|勘違い|ではなかった|と言|そうです|らしい|かもしれ|と言われ|例えば|もしも|けれど|けど|のでは|んじゃ|から|ので')
_SELF = r'(?:私|わたし|僕|ぼく|自分|俺)'
_OTHER_PERSON = (
    r'(?:先輩|後輩|同僚|上司|部下|友人|友達|友だち|家族|先生|子供|子ども|息子|娘|夫|妻|'
    r'さん|くん|ちゃん|彼|彼女|母|父|妹|弟|兄|姉)')
_OTHER_ACTOR = re.compile(_OTHER_PERSON + r'(?:は|が|も)')
_OTHER_TOPIC = re.compile(r'(?<=[一-龠々ァ-ヺー])[はも]')
_CORRECTED_CAUSE = re.compile(
    r'(?P<rejected>[^。、「」]{1,68})(?:(?:から|わけ)(?:では|じゃ)'
    r'(?:なく(?:て)?[、 ]?|(?:ない(?:です|んです)?|ありません)[。！]\s*)|から(?:です|だ)?。\s*(?:訂正[、。]|いや、|正確には、?)\s*)'
    r'(?P<accepted>[^。、「」]{1,68})')


def _personal_reason(reason):
    # 「〜したいと思った」 is itself the reported intention, not a
    # claim that the intended action actually happened.
    check = re.sub(r'た(?:い|くない)と思った$', 'たかった', reason)
    # Here ではなかった negates a specific assignment, not the
    # surrounding explanation. Accept only a complete first-person fact.
    if reason in _STATED_DUTY:
        return source_context_allows_finite_hints(reason)
    purpose = _PURPOSE.fullmatch(reason)
    # In a personal wish even an unfamiliar name or title can introduce
    # another speaker. Do not resolve an ambiguous subject by guessing.
    return bool((purpose or _CIRCUMSTANCE.fullmatch(reason))
                and not _UNCLEAR.search(reason) and not _OTHER_ACTOR.search(reason)
                and not _OTHER_TOPIC.search(reason)
                and reason.count('が') <= (0 if purpose else 1)
                and source_context_allows_finite_hints(check))


def _linked_wish(reason):
    # Link 「〜したいから」and「〜したくて」to this past decision only.
    # Keep the negative form intact and require a verbal stem. For
    # example, 冷たくて and 重たくて are not expressions of intent.
    wish = re.fullmatch(r'(.{0,46}[いきぎしじちにひびみりえけげせぜてでねへべめれ見来])た(い|くない|くて|くなくて)', reason)
    if not wish:
        return reason
    return wish[1] + ('たくなかった' if wish[2] in ('くない', 'くなくて') else 'たかった')


def _single_reason(choice, explanation):
    target, quote, _, plain, polite = choice
    obj = target + _choice_particle(plain)
    action = obj + plain
    completed = rf'{re.escape(obj)}(?:{re.escape(plain)}|{re.escape(polite)})'
    text = explanation.strip().removesuffix('。')
    # An objection can introduce the person's own explanation. Keep it
    # intact in the saved note and still require a complete, named choice.
    lead = re.match(r'([^。！？!?\r\n]{1,48})[。！？!?\r\n]+\s*', text)
    if lead and needs_explanation(lead[1]) and not re.search('わから|分から|わかり|分かり', lead[1]):
        text = text[lead.end():]
    matched = re.fullmatch(rf'(?:{_SELF}が)?{re.escape(action)}(?:のは|理由は)[、 ]?'
                           r'(?P<reason>.+?)(?:から(?:です|だ|なんです)?|ため(?:です|だ)|(?P<spoken>[んの]です))',
                           text, re.DOTALL)
    if matched:
        reason = matched['reason']
        # Only the explicitly linked reason after a rejection belongs to
        # this decision. Do not silently accept an ambiguous exception,
        # another actor or a contradiction of the original written reason.
        correction = _CORRECTED_CAUSE.fullmatch(reason)
        # 「休みたかったんです」 explains this decision only when it
        # completes an explicit contrast. A wish alone does not say why.
        if matched['spoken'] and (not correction or not _PURPOSE.fullmatch(correction['accepted'])):
            return None
        if correction:
            rejected = re.sub(rf'^{_SELF}[はが]', '', correction['rejected'])
            reason = correction['accepted']
            if ((not _personal_reason(rejected) and rejected not in {'忙しかった', '時間が足りなかった'})
                    or rejected in quote or rejected in reason
                    or re.search(r'のは|^(?:今回は|今は|前回は|次は|今度は|やっぱり|本当は|それで|だから)', reason)):
                return None
    elif '。' in text:
        # Two adjacent sentences can be one explanation. Require an
        # explicit causal link and the entire original choice. A bare
        # juxtaposition, a third sentence or an attributed reply is not it.
        matched = re.fullmatch(
            rf'(?:{_SELF}[はが]、?)?(?P<reason>[^。、\r\n]{{1,58}})。[ 　]*(?:\r?\n[ 　]*)?'
            rf'(?:それで|だから)、?[ 　]*(?:{_SELF}[はが]、?)?{completed}', text)
        if not matched:
            # The person may give the decision first, then explicitly
            # name their own reason. The final から is required even
            # when they introduce the second sentence with 理由は.
            matched = re.fullmatch(
                rf'(?:{_SELF}[はが]、?)?{completed}。[ 　]*(?:\r?\n[ 　]*)?'
                rf'(?:(?:その)?理由は、?[ 　]*)?(?:{_SELF}[はが]、?)?(?P<reason>[^。、\r\n]{{1,58}})'
                r'から(?:です|だ|なんです)?', text)
        if not matched:
            return None
        reason = re.sub(r'(?<=かった)です$', '', matched['reason'])
        reason = re.sub(r'と思いました$', 'と思った', reason)
        # Require an independent past statement before the connector.
        # In particular, do not reinterpret an unfinished 〜たくて or
        # silently assign another person's circumstances to the author.
        if (not _personal_reason(reason) or (reason not in _STATED_DUTY and re.search(r'.は', reason))
                or (_CIRCUMSTANCE.fullmatch(reason) and re.search(_OTHER_PERSON + 'の', reason))):
            return None
    else:
        # A person may start with the reason. Match the *whole* choice in
        # the same polarity and tense, including its object and particle.
        matched = re.fullmatch(
            rf'(?:{_SELF}[はが]、?)?(?P<reason>.+?)(?:(?:ので|から|(?<=た)ため(?=、))|(?<=たくて)|(?<=たくなくて))[、 ]?'
            rf'(?:{_SELF}[はが])?{completed}', text)
        if not matched:
            return None
        reason = matched['reason']
    reason = _linked_wish(re.sub(rf'^{_SELF}[はが]', '', reason))
    if reason in _STATED_DUTY and ('担当' in quote or plain not in (
            '引き受けた', '引き受けなかった', '断った', '断らなかった')):
        return None
    if (not _personal_reason(reason) or reason in quote
            or not build_emlis_safety_triage_decision(current_input=explanation).normal_observation_allowed):
        return None
    return action, reason


# A new explanation can revise one choice while leaving another alone.
# Never take the last reason in the paragraph just because it is last.
_ACTIONS = {form: polite for _, yes, polite_yes, no, polite_no in _CHOICE_ACTION
            for form, polite in ((yes, polite_yes), (no, polite_no))}
_PLAIN = {form: plain for plain, polite in _ACTIONS.items() for form in (plain, polite)}
_NAMED_CHOICE = re.compile(rf'を(?:{"|".join(_PLAIN)})(?=のは|理由は|。|$)')
_REVISION = r'(?:訂正(?:します)?[、。]|いや、|正確には、?|やっぱり、?)'
_PREFIX = rf'(?P<revision>{_REVISION})?\s*'
_OBJECT = r'(?P<target>[一-龠々ァ-ヺー]{1,24}(?:[いきぎしじちづてびみりれわ][一-龠々ァ-ヺー]{1,16})?)を'
_STATEMENT = re.compile(
    rf'{_PREFIX}(?P<sentence>(?:{_SELF}が)?{_OBJECT}'
    rf'(?P<action>{"|".join(_ACTIONS)})(?:のは|理由は)[、 ]?[^。！？!?「」\n]{{1,68}}(?:。|$))')
_REASON_FIRST = re.compile(
    rf'{_PREFIX}(?P<sentence>[^。！？!?「」、\r\n]{{1,58}}(?:ので|から|ため|たくて|たくなくて)[、 ]?'
    rf'(?:{_SELF}[はが])?{_OBJECT}(?P<action>{"|".join(_PLAIN)})(?:。|$))')
# Treat a completed action and its adjacent causal sentence as a unit.
# This is only segmentation. _single_reason must still verify both sentences
# (including the speaker and tense) and the entire note must be consumed.
_PAIR_BREAK = r'。[ 　]*(?:\r?\n[ 　]*)?'
_PAIR_CHOICE = rf'(?:{_SELF}[はが]、?)?{_OBJECT}(?P<action>{"|".join(_PLAIN)})'
_PAIR_REASON = r'[^。！？!?「」、\r\n]{1,58}'
_CHOICE_PAIR = re.compile(
    rf'{_PREFIX}(?P<sentence>{_PAIR_CHOICE}{_PAIR_BREAK}(?:(?:その)?理由は、?[ 　]*)?'
    rf'(?:{_SELF}[はが]、?)?{_PAIR_REASON}から(?:です|だ|なんです)?(?:。|$))')
_REASON_PAIR = re.compile(
    rf'{_PREFIX}(?P<sentence>(?:{_SELF}[はが]、?)?{_PAIR_REASON}{_PAIR_BREAK}'
    rf'(?:それで|だから)、?[ 　]*{_PAIR_CHOICE}(?:。|$))')
_RETRACTION = re.compile(rf'。\s*{_REVISION}')


def needs_choice_scope(text):
    named = _NAMED_CHOICE.findall(text)
    return bool(named and (len(named) > 1 or text.count('のは') >= 2 or _RETRACTION.search(text)))


def scoped_reason(choice, explanation):
    """Return the matching reason and its intact sentence, or no inference."""
    if not build_emlis_safety_triage_decision(current_input=explanation).normal_observation_allowed:
        return None
    text = explanation.strip()
    # After a single named choice the correction may omit the action.
    # Pass on the author's exact replacement clause only if the full note
    # links it to that choice. Never stitch together a new quotation.
    if len(_NAMED_CHOICE.findall(text)) == 1 and (revision := _RETRACTION.search(text)):
        value = _single_reason(choice, text)
        if not value or not _NAMED_CHOICE.search(text[:revision.start()]):
            return None
        return value, text[revision.end():].strip()
    seen = {}
    while text:
        match = (_STATEMENT.match(text) or _REASON_FIRST.match(text)
                 or _CHOICE_PAIR.match(text) or _REASON_PAIR.match(text))
        if not match:
            return None
        target, action, sentence = match['target'], _PLAIN[match['action']], match['sentence']
        if target in seen:
            if not match['revision'] or seen[target][0] != action:
                return None
        elif match['revision'] or any(target in obj or obj in target for obj in seen):
            return None
        if target == choice[0] and action != choice[3]:
            return None
        source = choice if target == choice[0] else (target, '', None, action, _ACTIONS[action])
        value = _single_reason(source, sentence)
        if not value or 'のは' in value[1] or 'いや、' in value[1]:
            return None
        seen[target] = action, value, sentence
        text = text[match.end():].lstrip()
    if choice[0] in seen:
        return seen[choice[0]][1:]
    return None


def _reason(choice, explanation):
    if not needs_choice_scope(explanation):
        return _single_reason(choice, explanation)
    reading = scoped_reason(choice, explanation)
    return reading[0] if reading else None
