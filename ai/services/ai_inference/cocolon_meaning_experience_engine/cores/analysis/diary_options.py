"""Locate a self-contained decision in a full diary, retaining its exact evidence."""
import re

from ...natural_reply_cognition import source_context_allows_finite_hints
from .activity_options import _ISSUE, _read, method_candidate, option_candidate
from .ordinary_choice_evidence import _OTHER_ACTOR, _START_OF_SCENE, _STOPS, WrittenChoice


def diary_candidate(text):
    return any(token in text for token in ('ので', 'から', 'たくて')) and (
        method_candidate(text) or any(option_candidate(part) for part in re.split(r'[。！？!?\r\n]', text)))


# A neighbouring sentence can qualify the selected one. Never remove a
# report, attributed account, correction or counterfactual to create a fact.
_QUALIFICATION = re.compile(
    r'聞いた話|話を聞い|(?:から|に)聞い|聞かされた|といって|の体験|の出来事|の行動|のエピソード|'
    r'の記録|伝聞|又聞き|人づて|他人|別人|のこと(?:だ|です)|したのは|たのは私|の言葉|'
    r'小説の|ニュースで見|今のは|実際は|実際には|本当は|事実では|けれど|'
    r'ではな(?:い|かった)|ではありませ|じゃな(?:い|かった)|できなかった|しなかった|しませんでした|予定|[“”]')
_OTHER_TRIP = re.compile(r'帰った|帰りま|帰らな|帰れな|乗らな|乗れな|歩かな|行かな|向かわな')
_OTHER_CONTACT = re.compile(r'電話|連絡|メッセージ|メール|手紙|LINE|送らな|送れな')


def _qualifies(option, other):
    if (not source_context_allows_finite_hints(other) or _QUALIFICATION.search(other)
            or _OTHER_ACTOR.search(_START_OF_SCENE.sub('', other))):
        return True
    if option.title:
        pattern = _OTHER_CONTACT if option.title.endswith('連絡方法') else _OTHER_TRIP
        return bool(pattern.search(other))
    return '相談' in other if option.scene else option.topic in other


def _surroundings(originals, number, quote):
    # The evidence menu omits repeated sentences. A repeated aside must
    # neither veto a unique choice nor hide a correction outside that choice.
    for key, original in originals.items():
        parts = original.split(quote) if key == number else (original,)
        for part in parts:
            for sentence in re.split(r'(?<=[。！？!?\r\n])', part):
                if sentence.strip():
                    yield sentence.strip()


def diary_choices(record, fields, memo_events):
    from .semantic_admission import _semantic_qualification_spans

    if any(not field.get('fragment_is_complete_field', True) or field['text'].strip() != original.strip()
           for field, original in fields.values()):
        return
    originals = {field['field']: original for field, original in fields.values()}
    for number, original in originals.items():
        spans = _semantic_qualification_spans(original)
        for i, sentence in enumerate(spans):
            if len(sentence) > 120 or not diary_candidate(sentence):
                continue
            # An issue introduced in the immediately preceding sentence
            # qualifies this consultation only within the same original field.
            quote = sentence
            if i and _ISSUE.fullmatch(spans[i - 1]) and '相談' in sentence:
                quote = spans[i - 1] + sentence
            if (len(quote) > 120 or original.count(quote) != 1
                    or not any(n == number and sentence.strip(_STOPS) in q and q in original for n, q in memo_events)):
                continue
            option = _read(quote, diary=True)
            if not option:
                continue
            if not option.title and len(originals) == 1 and original.strip() == quote:
                continue  # Already handled by recorded_option.
            if any(_qualifies(option, other) for other in _surroundings(originals, number, quote)):
                continue
            root = dict(field=number, quote=quote)
            yield WrittenChoice(record, (root,), option.context, option.action, (option.plain, option.polite),
                                'activity_options', paired_topic=option.topic)
