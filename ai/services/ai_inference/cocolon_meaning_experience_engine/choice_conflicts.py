"""Explicit conflicts suppress a comparison. They never supply a new decision."""
import re

from .cores.analysis.semantic_admission import (
    _CHOICE_ACTION, _CHOICE_SELF_ACTOR, _COMPARED_CHOICE_FORMS, _semantic_display_sentences,
)


_ANSWER_PREFACE = re.compile(
    r'^(?:(?:今回|あの時|その時|あのとき|そのとき|当時)(?:は|も)?[、，, ]*)?'
    r'(?:(?:実際に|実際は|本当は|正しくは|訂正します)[、，, ]*)?')
_IMPLIED_TARGET = re.compile(r'^(?:[こそ]れ|[こそ]の(?:件|依頼|頼み|仕事|お願い))を[、，, ]*')
_OTHER_CHOOSER = re.compile(
    r'のは[、，, ]*(?:(?:私|わたし|自分|僕|ぼく|俺)(?:では|じゃ)(?:ない(?:です)?|ありません(?:でした)?|なかった(?:です)?|'
    r'なく(?:て)?[、，, ]*[^。！？!?「」『』]+)|'
    r'(?:姉|妹|兄|弟|母|父|友人|同僚|先輩|後輩|上司|相手|[一-鿿々ァ-ヺ]{1,12}さん)(?:です|でした|だ|だった)?)')


def _opposite_actions(action):
    return {other for positive, negatives, _ in _COMPARED_CHOICE_FORMS for negative in negatives
            for choice, other in ((positive, negative), (negative, positive)) if choice == action}


def _action_denials(action):
    if not any(action == positive for _, positive, *_ in _CHOICE_ACTION):
        return set()
    stem = action[:-1] + ('で' if action.endswith('だ') else 'て')
    return {stem + ending for ending in ('いない', 'いなかった', 'いません', 'いませんでした',
                                           'ない', 'なかった', 'ません', 'ませんでした')}


def choice_conflicts(answer, action, *, target=None):
    """An omitted object can rule out a comparison, never establish one."""
    opposites = _opposite_actions(action)
    contrary = opposites | _action_denials(action)
    for _, positive, polite, negative, neg_polite in _CHOICE_ACTION:
        if positive in opposites:
            contrary.add(polite)
        if negative in opposites:
            contrary.add(neg_polite)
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
        if text.startswith(action) and re.fullmatch(
                r'わけ(?:では|じゃ)(?:ない(?:です)?|ありません(?:でした)?|なかった(?:です)?)',
                text[len(action):]):
            return True
        if text.endswith(('ないです', 'なかったです')):
            text = text[:-2]
        if text in contrary or (text.startswith(action) and _OTHER_CHOOSER.fullmatch(text[len(action):])):
            return True
    return False
