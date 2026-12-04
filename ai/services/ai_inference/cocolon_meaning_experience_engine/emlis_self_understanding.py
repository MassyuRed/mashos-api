"""Person-authored conditional wishes kept together with their exact source clauses."""
from dataclasses import dataclass
import re


_SELF_UNDERSTANDING_CLAUSE = r'[^。．.!！?？、，,\r\n]{2,96}'
_SELF_UNDERSTANDING_WISH_CONDITION = rf'(?P<condition>{_SELF_UNDERSTANDING_CLAUSE})(?P<connector>なら(?:ば)?|たら)[、，]?'
_SELF_UNDERSTANDING_WISH_ACTION = r'(?P<wish>[^。．.!！?？、，,はが\r\n]{1,60}?(?:たい|たくない))'
_SELF_UNDERSTANDING_CONDITIONAL_WISH = re.compile(
    rf'(?:私は[、，])?{_SELF_UNDERSTANDING_WISH_CONDITION}(?:私は[、，]?)?'
    rf'{_SELF_UNDERSTANDING_WISH_ACTION}(?P<ending>と思いました|と思った|です)[。．.]?')
_DISCLAIMED_WISH = re.compile(
    r'(?:私は[、，,]?)?(?P<scope>[^はがも「」『』、，,\s]{1,48}を[^はがもを「」『』、，,\s]{1,20})'
    r'たいわけでは(?:ありません|ない(?:です)?)')
_REPORT_OR_UNCERTAINTY = re.compile(
    r'[「」『』"“”：:？?]|(?:によると|によれば|いわく|曰く|の話|とのこと|と言|って言|と聞|そうです|らしい|かもしれ)')


@dataclass(frozen=True)
class SelfUnderstandingWishAnswer:
    clause: str
    condition: str
    connector: str
    wish: str
    denial: str | None


def self_understanding_wish_answer(text, activity):
    """Bind a present conditional wish to the verb actually asked about."""
    if not activity or _REPORT_OR_UNCERTAINTY.search(text):
        return None
    parts = re.fullmatch(r'(?P<clause>[^。．.!！?？\r\n]+)(?:[。．.]\s*(?P<denial>[^。．.!！?？\r\n]+))?[。．.]?', text.strip())
    if parts is None:
        return None
    clause, denial = parts['clause'], parts['denial']
    written = _SELF_UNDERSTANDING_CONDITIONAL_WISH.fullmatch(clause)
    if (written is None or written['ending'] != 'です'
            or written['wish'] != activity + 'たい'):
        return None
    condition = written['condition']
    # Keep the subject and the scope of the conditional unambiguous. Other
    # people's suggestions and embedded alternatives stay with their speaker.
    subject = re.sub(r'^(?:私|自分|僕|わたし)(?:が|は)', '', condition)
    if (re.search(r'は|も|(?<!時間)(?<!余裕)が|なら|たら|って|たい|という|の意見|の希望', subject)
            or re.fullmatch(r'(?:彼女?|家族|上司|友人|同僚|[父母兄姉妹弟]|.+(?:さん|たち))', subject)):
        return None
    if denial:
        disclaimed = _DISCLAIMED_WISH.fullmatch(denial)
        if disclaimed is None or disclaimed['scope'] == activity:
            return None
    return SelfUnderstandingWishAnswer(clause, condition, written['connector'], written['wish'], denial)
