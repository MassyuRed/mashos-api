"""Compare a feeling explicitly attached to a time with the writer's own words."""
from __future__ import annotations

import re

FEELING_STEM = r'(?:嬉し|うれし|楽し|たのし|寂し|さびし|さみし|悲し|かなし|つら|辛|怖|こわ|苦し|恥ずかし)'
DEGREE = r'(?:少し|ちょっと|とても|すごく|かなり)'
_FAMILY = {'うれし': '嬉し', 'たのし': '楽し', 'さびし': '寂し', 'さみし': '寂し',
           'かなし': '悲し', '辛': 'つら', 'こわ': '怖'}
_STATE = re.compile(
    rf'(?P<degree>{DEGREE})?(?P<stem>{FEELING_STEM})'
    r'(?P<ending>い|かった|くない|くなかった|くありません(?:でした)?|そうだった|そうでした|くて(?=[、，])|く(?=[、，]))')
_WHEN = re.compile(
    r'(?P<now>今|いま|現在)(?=は|も|には|にも|でも|[、，])|(?:その|あの)(?:時|とき|頃|ころ)|当時|以前|'
    r'(?:^|[、，。 ])前(?=は|も)|(?:た|だ)(?:時|とき)')
# A topic between the time and predicate may be a trigger ("写真を見ると"),
# never an additional speaker or a separate proposition.
_TRIGGER = r'(?:[^はが。！？、，\s]{1,48}?(?:と|のが|ことが)[、， ]*)?'
_LINK = re.compile(rf'(?:は|も|には|にも|でも)?[、， ]*(?:(?:あなた|ご自身)は[、， ]*)?{_TRIGGER}(?:もう)?')
_END = re.compile(r'(?:のです|んです|です|でした)?(?:ね|よ)?(?:[。！\n]|$)|[、，](?=(?:いま|今|現在|当時)は)')

# Naming two feelings does not rank either one, explain the change, or
# establish that the person has found a new meaning in the earlier event.
_INTERPRETATION = re.compile(
    r'(?:一番|いちばん|最も|何よりも?)(?:に|も)?(?:大切|大事|重要|強く|伝えた)|'
    r'(?:捉え|とらえ|考え|受け止め|受けとめ)(?:直|なお)|意味(?:づけ|付け)|'
    r'(?:見出|見いだ|見つけ出)(?:し|す|せ)|'
    r'(?:気持ち|感情|思い|言葉)の(?:裏|奥)|(?:呼び覚ま|呼び起こ)し|浮き彫り|'
    r'(?:切実な|隠れた|本当の)(?:願い|思い|気持ち)|'
    r'(?:相手(?:の方)?|(?:誘って|呼んで|声をかけて)くれた(?:人|方)|先輩|友達|友人|同僚)[はがも]'
    r'[^。！？\n]{0,40}(?:わざと|きっと|本当は|つもり|意図|と思って|たかった|からこそ|怒って|機嫌が悪)|'
    r'(?:理由|原因)(?:は|が|に)|(?:おかげ|せい|からこそ|だったから|たから)(?:で|こそ|な|だ|、)')


def adds_feeling_interpretation(visible, source):
    return any(hit[0] not in source for hit in _INTERPRETATION.finditer(visible))


def _degree(word):
    if not word:
        return None
    return 'weak' if word in ('少し', 'ちょっと') else 'strong'


def _family(state):
    return _FAMILY.get(state['stem'], state['stem'])


def _negative(state):
    return state['ending'].startswith(('くな', 'くありません'))


def contradicts_feeling(visible, expected, *, now, original=None, require_degree=False):
    """Only compare direct predicates. Leave questions, quotations and other actors alone."""
    source = _STATE.fullmatch(expected)
    if not source:
        return False
    # A simple answer contains no claim that one feeling turned into another.
    if now and original and re.search(
            rf'(?:悲しみ|喜び|{FEELING_STEM}さ)が[、， ]*(?:今は)?(?:{DEGREE})?{FEELING_STEM}さに変わ(?:った|りました)', visible):
        return True
    # An ongoing feeling contradicts a direct denial.
    if now and _negative(source) and re.search(
            rf'(?:今|いま|現在)(?:は|も)[、， ]*{source["stem"]}さが続いてい(?:る|ます)', visible):
        return True
    for found in _STATE.finditer(visible):
        if not _END.match(visible, found.end()):
            continue
        when = next((w for w in _WHEN.finditer(visible, max(0, found.start() - 72), found.start())
                     if _LINK.fullmatch(visible, w.end(), found.start())), None)
        # Both the original reaction and the supplemental answer can be
        # about the same past event. A faithful mention of either is valid.
        if found[0] == original and not (when and when['now']):
            continue
        if when:
            if bool(when['now']) != now:
                continue
        elif original is not None and visible[:found.start()].strip() in ('', 'ご自身は', 'あなたは'):
            if _family(found) != _family(source):
                continue
            if found['ending'] in ('くて', 'く'):
                continue
            if found['ending'].endswith(('かった', 'でした')) == now:
                return True
        else:
            continue
        if (_family(found) != _family(source)
                or _negative(found) != _negative(source)
                or (require_degree and source['degree'] and not found['degree'])
                or (found['degree'] and source['degree'] and _degree(found['degree']) != _degree(source['degree']))):
            return True
    return False
