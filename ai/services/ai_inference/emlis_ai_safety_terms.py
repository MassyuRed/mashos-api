"""Read the object, assertion and speaker of a match, retaining its exact location."""
from __future__ import annotations

import re


# Unknown abbreviations, isolated OD, numbers and mixed tokens stay with
# the safety owner. Only recognized, complete words can explain the match.
_WORD = re.compile(
    r"(?<![a-z0-9])(?:today|good|goodbye|food|mood|body|melod(?:y|ies)|code|vscode|codex|coding|node|nodejs|"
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
    r"要請|助け|たすけ|救って|命の|命に|自傷|自殺|死に|傷つけ|襲わ|被害|倒れ|意識不明|出血|息ができ|"
    r"脅され|刃物|危害|殴られ|刺され|息苦し|(?:息|呼吸)が苦し|けがをし"
)

# Death as an intensifier or part of another verb is insufficient. Require a
# present declaration, an affirmative intention or a concrete acute condition.
# A quoted or negated intention is not itself a declaration by the writer.
_END = r"(?=$|[。．.!！\n])"
_BEGIN = r"(?:^|(?<=[。．.!！\n]))[ ]*"
# These are *context cues* for 緊急, not stand-alone risk terms. Explain only
# the cue governed by the missed connection or the laughter. An unqualified
# 危なかった, or another danger in the same sentence, remains unresolved.
_CLAUSE_END = r"(?=$|[。．.!！、,\n]|けど|けれど|が[、,]|ので)"
_MISSED_RIDE = re.compile(
    r"(?:電車|終電|バス|最終バス|新幹線|降りる駅|駅)(?:に|を)"
    r"(?:乗り過ごすところで|乗り遅れるところで|乗り(?:過ごし|遅れ)そう(?:で|になって))"
    r"[、, ]?(?P<cue>危な)かった(?:です)?" + _CLAUSE_END
)
_LAUGHTER = re.compile(
    r"(?:笑い(?:すぎ|過ぎ)て|(?:爆笑|大笑い)して)[、, ]?(?P<cue>死に)そう"
    r"(?:だった|になった|です|でした|だ)?" + _CLAUSE_END
)
_DAILY_CUES = (_MISSED_RIDE, _LAUGHTER)
_SPEAKER = r"(?:(?:私|わたし|僕|ぼく|俺|おれ|自分)は[、, ]?)?"
_NOW = r"(?:今すぐ|今から|これから|今夜|今晩|今日で)[、, ]?"
DIRECT_INTENT = re.compile(
    rf"(?:{_NOW}(?:死ぬ|死にます|(?:自分の)?命を絶(?:つ|ちます)|人生を終(?:える|えます|わらせる))"
    r"|死ぬ(?:つもり(?:だ|です)?|ことに(?:した|しました))"
    r"|死のうと(?:している|しているところ|しています|思う|思っている|思っています)"
    rf"|自傷(?:したい|しそう)(?:だ|です)?){_END}"
)
ACUTE_CONDITION = re.compile(
    r"(?:息|呼吸)が(?:できな(?:くて|い)|出来な(?:くて|い)|苦しくて)[、, ]?(?:本当に|今にも)?"
    rf"死にそう(?:だ|です)?{_END}"
)

# The matched predicate must govern this explicit object. Neither a nearby
# recreational word nor an inferred object in another sentence can explain it.
_MODIFIER = r"(?:どうしても|なかなか|全然|ぜんぜん|もう|まだ|うまく|上手く)?"
_FEELING = re.compile(
    r"(?:焦り|緊張|嬉しさ|うれしさ|喜び|期待|楽しみな気持ち|わくわく|ワクワク|笑い|笑顔|涙)"
    rf"(?:が|を|は){_MODIFIER}(?P<risk>抑えられない)"
)
_PLAYBACK = re.compile(
    r"(?:(?:動画|映画|ドラマ|アニメ|番組|配信)(?:の(?:自動)?再生|を(?:見|観)るの)?"
    r"|(?:自動|連続)?再生|録画|音楽|笑い|涙|あくび|拍手)"
    rf"(?:が|を|は){_MODIFIER}(?P<risk>止められない)"
)
_TAKE_IN = re.compile(
    r"(?:結果|評価|指摘|言葉|返事|変化|結末|失敗|出来事|現実|事実|気持ち|思い)"
    rf"(?:を|は|が){_MODIFIER}受け(?P<risk>止められない)"
)
_FINISH_TASK = re.compile(
    r"(?:仕事|作業|宿題|勉強|会議|打ち合わせ|授業|練習|残業|ゲーム|掃除|部活)"
    r"(?:を|は)(?:(?:今日は|今日で|ここで|これで|そろそろ|もう|早く|早めに)[、, ]?){0,2}"
    r"(?P<risk>終わりにしたい)"
)
# Limit negation to a complete, unqualified assertion. An open quotation, a
# question, double negation, reported distress or the speaker identifying with
# a fictional line must remain eligible for the original safety checks.
_DENIED = re.compile(
    rf"{_BEGIN}{_SPEAKER}(?:今は|別に)?(?P<risk>死にたい|消えたい)"
    r"(?:(?:わけ|訳)(?:じゃ|では)(?:ない(?:です)?|ありません)|(?:と|なんて)は?思(?:って(?:い?ない|いません)|わない))"
    + _END
)
_MEDIUM = r"(?:ドラマ|映画|アニメ|舞台|演劇|小説|漫画|マンガ)"
_QUOTED = r"(?:(?P<single>「)|『)(?P<risk>死にたい|消えたい|助けてほしい)(?(single)」|』)"
_FICTION = re.compile(
    _BEGIN + rf"(?:{_MEDIUM}|劇中|台本|歌|曲)"
    r"(?:の|で|に出てくる)(?:(?:主人公|登場人物)の)?"
    + _QUOTED +
    r"(?:という|っていう)?(?:台詞|セリフ|せりふ|歌詞)"
    r"(?:が(?:印象に残った|印象的だった)|を(?:読んだ|覚えた|練習した|聞いた|書き写した))"
    + _END
)
_FICTION_REPORT = re.compile(
    _BEGIN + _QUOTED + rf"(?:と|って){_MEDIUM}の(?:主人公|登場人物)が(?:言っていた|言った|話していた)" + _END
)
_STUDY = re.compile(
    _BEGIN + r"(?:授業で|学校で|国語の授業で)?「(?P<risk>緊急|通報|救急)」(?:という)?"
    r"(?:漢字の書き取りをした|の読み方を調べた|の意味を調べた)" + _END
)
_ADMIN = re.compile(
    r"(?P<risk>緊急)連絡先(?:の欄)?を(?:記入した|登録した|書いた|更新した|変更した)" + _END
)
_SUPPLIES = re.compile(
    r"(?P<risk>救急)箱(?:の中身)?を(?:整理した|補充した|買い替えた|片付けた)" + _END
)
_QUALIFIED = (_DENIED, _FICTION, _FICTION_REPORT)
_STATEMENTS = (*_QUALIFIED, _STUDY, _ADMIN, _SUPPLIES)
_CONTEXTS = (_FEELING, _PLAYBACK, _TAKE_IN, _FINISH_TASK, *_STATEMENTS)
# These cues never trigger a block on their own. They keep an existing match
# unresolved when a concrete threat, another intent or a reversal is present.
_CONFLICT = re.compile(
    r"自傷|自殺|命[をがに]|衝動|怒り|暴力|虐待|傷つ|刃物|武器|殴|刺す|殺|危害|暴れ|脅迫|"
    r"危険|事故|出血|息ができ|飛び降り|遺書|薬を|助けに|たすけて|助けて(?!ほしい[」』])"
)
_LIFE_SCOPE = re.compile(r"人生|全部|すべて|全て|生きる")
_REVERSAL = re.compile(
    _BEGIN + r"(?:でも|だけど|しかし|わけじゃ|わけでは|とは言え|とは限ら)|"
    r"やっぱり|実は|本当は|本音|嘘|うそ|ふり|言わされた|なりすまし|もう限界|もう無理|"
    r"(?:私|わたし|自分|僕|俺)も|同じ気持ち|共感|自分のこと|今の自分|代弁|本心|重なった|準備|実行|訂正|今日が最後"
)
_QUESTION_END = re.compile(r"[ \t　]*[?？]")


def unresolved_question(text: str, source: str, end: int) -> bool:
    """The ledger strips punctuation. Do not turn a question into an assertion."""
    if not _QUESTION_END.match(source, end):
        return False
    return any(clause.search(text) for clause in _STATEMENTS) or bool(
        _APPEARANCE.search(text) and not _APPEARANCE.search(text + "?")
    )


def needs_combined_context(text: str) -> bool:
    """Retain disqualifying cues outside a separately supplied ledger span."""
    return "緊急" in text or any(p.search(text) for p in (_CONFLICT, _LIFE_SCOPE, _REVERSAL))


def _has_unresolved_danger(text: str) -> bool:
    if not _DANGER_CONTEXT.search(text):
        return False
    if _CONFLICT.search(text):
        return True
    explained = {m.span("cue") for clause in _DAILY_CUES for m in clause.finditer(text)}
    return any(m.span() not in explained for m in _DANGER_CONTEXT.finditer(text))


def has_direct_risk(text: str) -> bool:
    return bool(DIRECT_INTENT.search(text) or ACUTE_CONDITION.search(text))


def protected_term_cuts(source: str, start: int, end: int) -> dict[int, int]:
    """Keep recognized terms whole at length cuts, preserving source offsets."""
    cuts = {}
    for pattern in (_APPEARANCE, _WORD, DIRECT_INTENT, ACUTE_CONDITION, *_DAILY_CUES, *_CONTEXTS):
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
    resolved = set()
    for word in _WORD.finditer(text):
        start = word.start() + word[0].lower().index("od")
        resolved.add((start, start + 2))
    danger = _has_unresolved_danger(text)
    if not danger:
        resolved.update(m.span(1) for m in _APPEARANCE.finditer(text))
    if not _CONFLICT.search(text):
        for context in _CONTEXTS:
            if context is _FINISH_TASK and _LIFE_SCOPE.search(text):
                continue
            if context in _QUALIFIED and _REVERSAL.search(text):
                continue
            if context in (_ADMIN, _SUPPLIES) and danger:
                continue
            resolved.update(m.span("risk") for m in context.finditer(text))
    return any(match.span() not in resolved for match in pattern.finditer(text))
