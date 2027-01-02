"""Explicit conflicts suppress a comparison. They never supply a new decision."""
import re

from .cores.analysis.semantic_admission import (
    _CHOICE_ACTION, _CHOICE_SELF_ACTOR, _COMPARED_CHOICE_FORMS, _semantic_display_sentences,
)


_ANSWER_PREFACE = re.compile(
    r'^(?:(?:今回|あの時|その時|あのとき|そのとき|当時)(?:は|も)?[、，, ]*)?'
    r'(?:(?:実際に|実際は|本当は|正しくは|訂正(?:します)?)[、，, ]*)?')
_IMPLIED_TARGET = re.compile(r'^(?:[こそ]れ|[こそ]の(?:件|依頼|頼み|仕事|お願い))を[、，, ]*')
_OTHER_PERSON = (r'(?:(?:私|わたし|僕|ぼく|俺)の)?'
                 r'(?:姉|妹|兄|弟|母|父|友人|友達|同僚|先輩|後輩|上司|相手|[一-鿿々ァ-ヺ]{1,12}さん)(?:の方|のほう)?')
_REPLACED_SPEAKER = re.compile(
    rf'^(?:私|わたし|自分|僕|ぼく|俺)(?:では|じゃ)なく(?:て)?[、，, ]*{_OTHER_PERSON}が[、，, ]*')
_OTHER_CHOOSER = re.compile(
    r'のは[、，, ]*(?:(?:私|わたし|自分|僕|ぼく|俺)(?:では|じゃ)(?:ない(?:です)?|ありません(?:でした)?|なかった(?:です)?|'
    r'なく(?:て)?[、，, ]*[^。！？!?「」『』]+)|'
    rf'{_OTHER_PERSON}(?:です|でした|だ|だった)?)')


# Keep the decision and the response separate from generic doubts. The
# writer can be unsure of a reason, or someone else's answer, after
# making a perfectly clear choice. A past hold can also have ended.
_NOW = r'(?:今のところは?|今でも|(?:今|現在)[はも]|現時点で[はも]?)[、，, ]*'
_PENDING_TIME = re.compile(rf'^(?:{_NOW})?[、，, ]*(?:まだ)?')
_REQUEST_TOPIC = re.compile(
    r'(?!(?:今回|当日|当時|先日|本日|昨日|今日|明日|先週|今週|来週|以前|先程|先刻|前回|回答|返答|返事)(?:の件|について))'
    r'([一-鿿々ァ-ヺー]{2,16}(?:の[一-鿿々ァ-ヺー]{1,16})?)(?:の件|について)です。')
_CURRENT_COMPLETION = re.compile(r'^(?:今は|現在は|今では)[、，, ]*(?:もう)?')
_EARLIER = ('あの時', 'その時', 'あのとき', 'そのとき', '当時')
_PENDING_DECISION = re.compile(
    r'(?:引き受けるか(?:断るか|どうか)?|断るか(?:引き受けるか|どうか)?)'
    rf'は?[、，, ]*(?:{_NOW})?(?:まだ)?(?:(?:決めて|決まって)(?:い?ない|い?ません)|(?:迷って|悩んで)(?:い?る|います))')
_RESPONSE = r'(?:返事|返答|回答)'
_PENDING_RESPONSE = re.compile(
    rf'(?:私の|[こそ]の(?:件|依頼|頼み|仕事|お願い)(?:へ)?の)?{_RESPONSE}'
    rf'(?:(?:は|を)?[、，, ]*(?:{_NOW})?(?:まだ)?保留(?:中(?:です|だ)?|です|だ|に?して(?:い?る|います))?|'
    rf'[はをも]?[、，, ]*(?:{_NOW})?(?:まだ)?(?:し|出し|送っ)て(?:い?ない|い?ません)|'
    rf'は[、，, ]*(?:{_NOW})?まだ(?:です|な)?|(?:を?するの)?は[、，, ]*これから(?:です|だ)?)')
_EMPHATIC_NO_REPLY = re.compile(r'(?:返事|返答)(?:すら|さえ)(?:まだ)?して(?:い?ない|い?ません)')
_NO_ANSWER = re.compile(r'まだ何も答えて(?:い?ない(?:です)?|い?ません)')
_RESPONDED = rf'(?:{_RESPONSE}を?した|答えた)'
_RESPONDER = rf'(?:{_OTHER_PERSON}|別の人|他の人|部長|課長|店長|監督|先生)'
# Emphasizing a different speaker is stronger than simply mentioning
# another person's answer. Never interpret a proxy or a reported question.
_DIFFERENT_RESPONDER = re.compile(
    rf'{_RESPONDED}のは[、，, ]*(?:(?:私|わたし|自分|僕|ぼく|俺)(?:では|じゃ)'
    rf'(?:ない(?:です)?|ありません(?:でした)?|なかった(?:です)?|なく(?:て)?[、，, ]*'
    rf'{_RESPONDER}(?:です|でした|だ|だった)?)|{_RESPONDER}(?:です|でした|だ|だった)?)')
_FUTURE_RESPONSE = re.compile(
    rf'(?:{_RESPONSE}を?する|答える)(?:予定|つもり)(?:です|だ)?')
_HYPOTHETICAL = re.compile(
    r'(?:(?:のは|というのは|と書いたのは)(?:あくまで)?(?:仮の話|もしもの話|例え話|たとえ話|例文)|'
    r'らという(?:仮の)?話)(?:です|だ|でした|だった)?')


def _unconfirmed_reply(text, target, action, *, topic=None):
    text = _PENDING_TIME.sub('', text)
    text = _IMPLIED_TARGET.sub('', _CHOICE_SELF_ACTOR.sub('', text))
    text = re.sub(r'^(?:[こそ]の(?:件|依頼|頼み|仕事|お願い))については[、，, ]*(?:まだ)?', '', text)
    text = re.sub(r'(?:んです|のです|んだ|(?<=ない)です)$', '', text)
    if target:
        for particle in ('を', 'は', 'については', 'への', 'の'):
            if text.startswith(target + particle):
                text = text[len(target + particle):].lstrip('、，, ')
                if particle.endswith('の') and not re.match(_RESPONSE, text):
                    return False
                topic = target
                text = _PENDING_TIME.sub('', _CHOICE_SELF_ACTOR.sub('', text))
                break
    if (_PENDING_DECISION.fullmatch(text) or _PENDING_RESPONSE.fullmatch(text)
            or _EMPHATIC_NO_REPLY.fullmatch(text)):
        # An explicit object overrides a preceding topic heading.
        # A date or an abbreviated heading is not evidence of a different task.
        return (topic is None or topic == target or bool(target and
                (topic.startswith(target + 'の') or target.startswith(topic + 'の'))))
    if replaced := _REPLACED_SPEAKER.match(text):
        return bool(re.fullmatch(_RESPONDED, text[replaced.end():]))

    # A conditional or an example can invalidate that same action only.
    # The opposite decision is neither established nor contradicted.
    possible = re.sub(r'^(?:もし|仮に)[、，, ]*', '', text)
    polite = 'お引き受けした' if action == '引き受けた' else 'お断りした'
    for completed in (action, polite):
        if possible.startswith(completed) and _HYPOTHETICAL.fullmatch(possible[len(completed):]):
            return True
    # Bare plans to do the work say nothing about whether it has already
    # been accepted. Only the reply itself can still be an unsent plan.
    future = '引き受ける' if action == '引き受けた' else '断る'
    message = text.removeprefix('これから')
    if _FUTURE_RESPONSE.fullmatch(message.removeprefix(future + 'と')):
        return True
    for form in (action, future):
        if text.startswith(form + 'と'):
            text = text[len(form) + 1:]
            break
    return bool(_DIFFERENT_RESPONDER.fullmatch(text))


def _opposite_actions(action):
    return {other for positive, negatives, _ in _COMPARED_CHOICE_FORMS for negative in negatives
            for choice, other in ((positive, negative), (negative, positive)) if choice == action}


def _action_denials(action):
    for base, positive, *_ in _CHOICE_ACTION:
        if action == positive:
            stem = action[:-1] + ('で' if action.endswith('だ') else 'て')
            # The contrastive は in 引き受けてはいない or 断りはしなかった
            # limits the denial to that act. It does not assert an alternative.
            forms = {stem + ending for ending in ('ない', 'なかった', 'ません', 'ませんでした')}
            for ending in ('いない', 'いなかった', 'いません', 'いませんでした'):
                forms.update((stem + ending, stem + 'は' + ending))
            forms.update(base + 'はし' + end for end in ('なかった', 'ませんでした'))
            return forms
    return set()


def _past_forms(action):
    # Keep inflection distinct from a decision contrast. 断らなかった
    # rules out 断った without establishing 引き受けた, or vice versa.
    for _, yes, yes_polite, no, no_polite in _CHOICE_ACTION:
        if action in (yes, yes_polite):
            return (yes, yes_polite), (no, no_polite)
        if action in (no, no_polite):
            return (no, no_polite), (yes, yes_polite)
    return (action,), ()


def choice_conflicts(answer, action, *, target=None):
    """An omitted object can rule out a comparison, never establish one."""
    same, opposite_polarity = _past_forms(action)
    action = same[0]
    contrary = set(opposite_polarity)
    for other in _opposite_actions(action):
        contrary.update(_past_forms(other)[0])
    denials = _action_denials(action)
    sentences = _semantic_display_sentences(
        {'fields': [dict(field='memo', text=answer)]}, include_unpunctuated=True)
    spans = sentences.get('memo', ())
    # Keep only an explicit, adjacent pair from this single field. Neither
    # a quoted sentence nor another field can provide the missing context.
    first, stop, last = answer.strip().partition('。')
    first, last = first + stop, last.strip()
    paired = len(spans) == 2 and first in spans and last in spans
    topic = _REQUEST_TOPIC.fullmatch(first) if paired else None
    for sentence in spans:
        text = _ANSWER_PREFACE.sub('', sentence.strip().rstrip('。．.!！'))
        # The から of これから is temporal, not a reason ending.
        text = re.sub(r'(?:(?<!これ)から|ため)(?:です|でした)$', '', text)
        actor = _CHOICE_SELF_ACTOR.match(text)
        if actor:
            text = text[actor.end():]
        reply = action in ('引き受けた', '断った')
        earlier = sentence.lstrip().startswith(_EARLIER)
        if reply and not earlier:
            # Without an identified request, silence might refer to an
            # Emlis question. Require an isolated first-person correction.
            if (target and actor and _NO_ANSWER.fullmatch(text) and sentence == answer.strip()
                    and not re.search('問い|質問', target)):
                return True
            heading = topic[1] if topic and sentence == last else None
            if _unconfirmed_reply(text, target, action, topic=heading):
                return True
        if target and text.startswith((target + 'を', target + 'は')):
            text = _CHOICE_SELF_ACTOR.sub('', text[len(target) + 1:].lstrip('、，, '))
        else:
            text = _IMPLIED_TARGET.sub('', text)
        text = re.sub(r'(?:んです|のです|んだ)$', '', text)
        # A third person acting too is not a correction. Require an
        # explicit replacement of the writer and the very same predicate.
        replacement = _REPLACED_SPEAKER.match(text)
        if replacement:
            rest = text[replacement.end():]
            if target:
                rest = rest.removeprefix(target + 'を')
            if rest in same:
                return True
        if text.startswith(action) and re.fullmatch(
                r'(?:わけ|の|ん)(?:では|じゃ)(?:ない(?:です)?|ありません(?:でした)?|なかった(?:です)?)',
                text[len(action):]):
            return True
        if text.endswith(('ないです', 'なかったです')):
            text = text[:-2]
        # 'Not yet then' can coexist with an explicit completion now.
        # A denial without that sequence remains a veto.
        if (reply and earlier and paired and sentence == first and text.startswith('まだ')
                and text.endswith(('いませんでした', 'いなかった')) and text[2:] in denials
                and (now := _CURRENT_COMPLETION.match(last))
                and last[now.end():].rstrip('。．.!！') in same):
            continue
        if text in contrary or text.removeprefix('まだ') in denials:
            return True
        if text.startswith(action) and _OTHER_CHOOSER.fullmatch(text[len(action):]):
            return True
    return False
