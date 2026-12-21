"""Read one explicit change to a reason, leaving ownership to the caller."""
import re

_REPLY = r'(?:(?P<task>[^。、！？「」\s]{1,40})を)?(?P<action>断った|引き受けた|断りました|引き受けました)理由'
_QUOTED = re.compile(
    _REPLY + r'(?:だけ)?を「(?P<old>[^「」。]+)」から「(?P<new>[^「」。]+)」[にへ]訂正(?:した|しました)?。?')
_CONTRAST = re.compile(
    _REPLY + r'は、?(?P<old>[^「」。]+?)からではなく、?(?P<new>[^「」。]+?)から(?:だ|です)。?')


def read_reason_revision(sentence):
    return _QUOTED.fullmatch(sentence) or _CONTRAST.fullmatch(sentence)
