"""Resolve a few literal collisions without dropping any other safety match."""
from __future__ import annotations

import re


# Unknown abbreviations, isolated OD, numbers and mixed tokens stay with
# the safety owner. Only recognized, complete words can explain the match.
_WORD = re.compile(
    r"(?<![a-z0-9])(?:today|good|goodbye|food|mood|body|code|vscode|codex|coding|node|nodejs|"
    r"mode|models?|methods?|products?|production|productivity|podcasts?|ipod|airpods?|runpod)(?![a-z0-9])",
    re.ASCII | re.IGNORECASE,
)
# 緊急参加 is a last-minute appearance. Do not extend that reading to
# 緊急対応, an appeal for help, or a separate occurrence of 緊急.
_APPEARANCE = re.compile(
    r"(緊急)(?:参加|参戦|出演)"
    r"(?:(?=$|[。．.!！、,「」『』\s])|した(?!い|く|かった|ければ)|しました|し[、,]"
    r"|して(?:きた|きて|きました|くれた|くれて|くれることになった|もらった|いた|いる|みた|[、,])"
    r"|(?:に|と|することに)な(?:った|りました)|でき(?:た|ました)|だった|でした|が決まった)"
)
_DANGER_CONTEXT = re.compile(
    r"危険|危な|災害|避難|事故|救助|救命|救護|救援|急病|患者|医療|けが人|怪我|火事|暴力|戦場|戦闘|"
    r"要請|助け|たすけ|救って|命の|命に|自傷|自殺|死に|傷つけ|襲わ|被害|倒れ|意識不明|出血|息ができ"
)


def protected_term_cuts(source: str, start: int, end: int) -> dict[int, int]:
    """Keep recognized terms whole at length cuts, preserving source offsets."""
    cuts = {}
    for pattern in (_APPEARANCE, _WORD):
        for term in pattern.finditer(source, start, end):
            stop = term.end()
            # In 参加して、… the comma distinguishes a continuation from a
            # request. A cut immediately after it would trim the comma too.
            if term[0].endswith(("、", ",")) and stop < end:
                stop += 1
            for cut in range(term.start() + 1, stop):
                cuts[cut] = term.start()
    return cuts


def has_risk_match(pattern: re.Pattern[str], text: str) -> bool:
    """Check every occurrence, keeping the original text and offsets intact."""
    first = pattern.search(text)
    if not first:
        return False
    if first[0].lower() not in {"od", "緊急"}:
        return True
    resolved = set()
    for word in _WORD.finditer(text):
        start = word.start() + word[0].lower().index("od")
        resolved.add((start, start + 2))
    if not _DANGER_CONTEXT.search(text):
        resolved.update(m.span(1) for m in _APPEARANCE.finditer(text))
    return any(match.span() not in resolved for match in pattern.finditer(text))
