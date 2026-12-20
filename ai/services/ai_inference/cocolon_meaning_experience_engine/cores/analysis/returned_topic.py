"""Resolve a named return to an earlier action inside a complete self-report."""
import re

from .activity_options import _CONTACT, _RELATIVE_CONTACT
from .diary_options import _covers
from .ordinary_choice_evidence import _NAMED_CONTEXT, source_context_allows_finite_hints


_RETURN = re.compile(
    r'(?:(?:さっき|先ほど|先程)の)?(?P<topic>[^、。]{1,28}?)'
    r'(?:の(?:話|件)に戻ると|に話を戻すと|の話に戻(?:って|り))、?(?P<clause>[^。]{2,90}。)')
_ASIDE = re.compile(r'(?:(?:その後|別の用件で|別件で|途中で|その間に|合間に)、?)?'
                    r'(?:(?:私|僕|わたし|ぼく|自分)は、?)?(?P<act>[^、。]{2,42})。')
_DOCUMENT = re.compile(rf'(?P<item>{_NAMED_CONTEXT})を(?:印刷した|整理した|確認した|書いた|読んだ|見直した|読み返した)')


def returned_clause(aside, ending, topics):
    """Both the return and the intervening topic must be identifiable.

    「電話の話に戻ると」 can select a phone call across an email, but not
    across a second phone call. A named recipient can distinguish the latter.
    """
    link = _RETURN.fullmatch(ending)
    middle = _ASIDE.fullmatch(aside)
    if not link or not middle or link['topic'] not in topics:
        return
    act = middle['act']
    if not source_context_allows_finite_hints(act):
        return
    if call := _CONTACT.fullmatch(act) or _RELATIVE_CONTACT.fullmatch(act):
        method = re.split('を|し', call['verb'])[0]
        names = {method, call['person'] + 'への' + method}
    elif paper := _DOCUMENT.fullmatch(act):
        names = {paper['item'], paper['item'].split('の')[-1]}
        if names & topics:
            return
    else:
        return
    if link['topic'] not in names:
        return link['clause']


def covers_return(text, number, sentences, origins):
    # PLAN may cite the causal clause without the introductory phrase.
    # Recover only the literal, uniquely located clause in the same memo.
    if len(sentences) != 3 or ''.join(sentences) != text or not (link := _RETURN.fullmatch(sentences[-1])):
        return False
    quotes = origins.get(number, ())
    if not quotes or any(mode != 'RECORDED' for mode, _ in quotes):
        return False
    citations = [(number, q) for _, q in quotes]
    return all(_covers(text, number, s, citations) for s in (sentences[0], link['clause']))
