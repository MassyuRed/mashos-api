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
    for sentence in sentences.get('memo', ()):
        text = _ANSWER_PREFACE.sub('', sentence.strip().rstrip('。．.!！'))
        text = re.sub(r'(?:から|ため)(?:です|でした)$', '', text)
        text = _CHOICE_SELF_ACTOR.sub('', text)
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
        if text in contrary or text.removeprefix('まだ') in denials:
            return True
        if text.startswith(action) and _OTHER_CHOOSER.fullmatch(text[len(action):]):
            return True
    return False
