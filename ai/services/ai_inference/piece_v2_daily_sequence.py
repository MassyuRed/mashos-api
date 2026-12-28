"""Read an entire informal diary entry without rewriting or completing it."""
from __future__ import annotations

import re

from cocolon_meaning_experience_engine.piece_source import build_piece_source_meaning
from cocolon_meaning_experience_engine.piece_v1c import compile_piece_artifact_plan
from piece_v2_contract import PieceContractError
from piece_v2_generation import (
    _DIARY_DAY_END,
    _DIARY_OWN_STATE,
    _DIARY_SIGN_OFF,
    _SHORT_MEMO_THANKS,
    saved_original_literal_piece,
    saved_original_short_memo_piece,
)

# Use a closed vocabulary for both the subject and the predicate. An unknown
# noun preceding a familiar ending might be a person, shop or organization.
_CLAUSE = re.compile(r'([^。！？!?]+)[。！？!?]+')
_TOPIC = (
    r'(?:(?:今|いま|今日|昨日|今朝|今夜|今週|明日|あした|来週|次|朝|昼|午後|夜)'
    r'(?:は|も|こそ|から|まで)?[、，,]?)?')
_PACE = (
    r'(?:(?:もう|まだ|また|ちゃんと|やっと|ひとまず|とりあえず|なんとか|なんか|なんだか|'
    r'やっぱり|そろそろ|早く|早めに|ずっと|めっちゃ|ほんとに?|ちょっと|全然|ゆっくり|'
    r'もうちょい|もう少し|もう一回|もう一度|結局|朝から|つい)[、，,]?){0,3}')
_VOICE = r'(?:よね|よ|ね|な[あぁ]?|かも|かな[あぁ]?|や|だけ)?[ー〜～っ…]{0,3}'
_TASK = r'(?:お?仕事|会議|授業|勉強|練習|家事|片付け|掃除|洗濯|休憩|バイト)'
_FOOD = r'(?:(?:朝|昼|夜)?(?:ご飯|ごはん)|夕飯)'
_MEAL = (
    rf'(?:{_FOOD}|(?:納豆|卵かけ|たまごかけ)(?:ご飯|ごはん)|おにぎり|トースト|パン|'
    r'バナナ|ヨーグルト|うどん|そば|カレー|味噌汁|スープ)')
_PREPARATION = rf'(?:{_FOOD}を?(?:作る|食べる)|お?風呂に?入る|{_TASK}を?する)'
_LOW_ENERGY = (
    rf'(?:{_PREPARATION}(?:元気|気力|時間)が?なくて[、，,]?{_TOPIC}{_PACE}{_MEAL}だけ|'
    rf'{_MEAL}で(?:いっか|いいか|いいや)|{_PREPARATION}の(?:が)?(?:めんどい|めんどくさい|面倒くさい)|'
    r'(?:食べられ|眠れ|起きられ|休め|動け|でき)た(?:から|ので)(?:よし|良し|よかった))')
_DAY = (
    r'(?:(?:何も|なにも|なんも|何にも|なんにも)(?:したくない|してい?ない|できなかった)日|'
    r'(?:いい|良い|悪い)天気(?:だ)?|晴れ|雨|雪)')
_DAY_FOLLOWUP = re.compile(
    rf'(?:こんな|こういう)日(?:も(?:ある|いい|悪くない)|に限って[、，,]?{_TASK}){_VOICE}')
_DAILY_VERB = rf'(?:寝る|起きる|休む|食べる|出かける|無理しない|{_TASK}を?する)'
_INTENTION = (
    rf'(?:{_DAILY_VERB}つもりだった|(?:寝よう|起きよう|休もう|食べよう|出かけよう|'
    rf'{_TASK}を?しよう)(?:と|って)思った)')
_REFLECTION = (
    rf'(?:(?:今日|明日|今週|来週|私|自分)の目標は[、，,]?{_PACE}{_DAILY_VERB}こと|'
    rf'(?:明日|朝|月曜(?:日)?)が来るのが{_PACE}(?:怖い|こわい|不安)|'
    rf'{_DAILY_VERB}のを(?:先延ばし|後回し)(?:に)?してい?る|'
    rf'(?:やら|寝|起き|{_TASK}し)なきゃ(?:って|と)思うほど[、，,]?(?:手が止まる|動けない|眠れない)|'
    r'(?:やれば|やってみれば|私にも)できる(?:じゃん|んだ)(?:、?(?:私|自分))?|'
    r'(?:あんなに|散々|あれだけ)(?:悩んだ|迷った|緊張してた)|'
    r'(?:言って|話して|やって)みたら(?:意外と)?(?:あっさり|大丈夫だった|簡単だった))')
_END = (
    rf'(?:{_TASK}(?:[はがも]|[、，,])?)?(?:終了|お?しまい|終わり|おわり|終わった|おわった|'
    r'店じまい|ここまで(?:にしよ[うっ]?)?|やりきった|やり切った|進まない|進まん)')
_STATE = (
    rf'(?:{_DIARY_OWN_STATE.pattern}|(?:疲|つか)れた|ねむい|眠すぎる|(?:寝|食べ)(?:す|過)ぎた|'
    r'無理|むり|限界|ダメダメ|めんどい|めんどくさい|面倒くさい|達成感|後悔|'
    r'スッキリ|すっきり|風呂上がり|お(?:腹|なか)(?:いっぱい|すいた)|'
    r'頭が重い|やる気(?:が)?(?:出ない|出えへん)|どうでもいい|もういい|いいや|'
    r'(?:何も|なにも|なんも|何にも|なんにも)(?:したくない|しない|できず|できなかった)|'
    r'(?:気(?:[付づ]|が[付つ])いたら、?)?(?:もう)?(?:昼|夕方|夜|朝|こんな時間))')
_STEP = (
    rf'(?:{_TASK}を?して|{_FOOD}を?(?:作って|食べて)|食べて|お?風呂に?入って|帰って|'
    r'寝て|起きて|休んで|片付けて|運動して|散歩して)')
_ACTIVITY = (
    r'(?:(?:寝|ね|起き|食べ|やめ|考え)(?:る|た|よ(?:う)?|なきゃ|たくない|たい)|'
    rf'(?:{_TASK}|早起き|昼寝|散歩|運動)(?:する|しよ(?:う)?|しなきゃ|したい|したくない)|'
    r'(?:帰り|戻り|動き|休み|眠り)(?:たい|たくない)|(?:お?風呂に?入|帰|戻)(?:る|ろう|らなきゃ)|'
    r'横になる|休める|休(?:む|もう)|頑張る|がんばる|やめる|考えるのやめよ(?:う)?|'
    r'(?:水|お茶|コーヒー|紅茶)を?飲んでも(?:眠い|ねむい)|'
    r'やること(?:が)?いっぱい|どれから手をつけよう|(?:何|なに)しよう|'
    r'(?:続き|あと|後のこと)は(?:明日|あした|来週)(?:考える|の自分に任せる)?|'
    r'(?:明日|あした)は(?:明日|あした))')
_CLOSE = (
    rf'(?:{_DIARY_DAY_END.pattern}|{_DIARY_SIGN_OFF.pattern}|{_SHORT_MEMO_THANKS.pattern}|'
    r'また明日|まあ(?:いいか|いっか)|(?:自分、?)?お(?:疲れ|つかれ)(?:様|さま)?(?:、?自分)?)')
_ENTRY = re.compile(
    rf'(?:あかん、|あー、)?{_TOPIC}{_PACE}(?:{_STEP}[、，,]?{_PACE}){{0,3}}'
    rf'(?:{_END}|{_STATE}|{_ACTIVITY}|{_CLOSE}|{_TASK}|{_LOW_ENERGY}|{_DAY}|{_REFLECTION}|休み){_VOICE}')
_WRITTEN_INTENTION = re.compile(rf'{_TOPIC}{_PACE}{_INTENTION}')
_DAY_CONTEXT = re.compile(rf'{_TOPIC}{_PACE}{_DAY}{_VOICE}')
_LINK = re.compile(r'(?:でも|だけど|けど|いや|ううん|それでも|やっぱり|というか|だから)[、，,]?')
_CONCESSION = re.compile(r'(?:けど|けれども?|のに)[、，,]?')
_ASIDE = re.compile(r'(?:…{0,2}(?:たぶん|多分)|あと(?:少し|ちょっと)だけ|なんで(?:だろう?)?|何してたんだろう?)')


def _read(words: str, *, previous: str | None, last: bool) -> bool:
    if previous is not None:
        if link := _LINK.match(words):
            words = words[link.end():]
        if last and _ASIDE.fullmatch(words):
            return not previous.rstrip('、，,').endswith(('のに', 'けど', 'けれど', 'けれども'))
        if _DAY_FOLLOWUP.fullmatch(words):
            return bool(_DAY_CONTEXT.fullmatch(previous))
    if _ENTRY.fullmatch(words):
        return True
    # Both sides of the contrast belong to this same written thought.
    parts = _CONCESSION.split(words, maxsplit=1)
    if len(parts) != 2:
        return False
    before, after = parts
    if _WRITTEN_INTENTION.fullmatch(before):
        # The next complete unit may supply the contrast after a written
        # stop. Leave both punctuation and paragraph boundaries untouched.
        return bool(_ENTRY.fullmatch(after) or (not after and not last))
    return bool(_ENTRY.fullmatch(before) and _ENTRY.fullmatch(after))


def retain_daily_sequence(source, lines: tuple[str, ...]) -> bool:
    """Keep pauses, negation and uncertainty in place. Never admit a fragment."""
    clauses = []
    for line in lines:
        at = 0
        while at < len(line):
            match = _CLAUSE.match(line, at)
            if not match:
                return False
            clauses.append(match[1].strip())
            at = match.end()
    if not clauses or (len(clauses) == 1 and not (
            re.search(r'[、，,]', clauses[0]) or re.search(_STEP, clauses[0]) or _CONCESSION.search(clauses[0]))):
        return False
    if not all(_read(words, previous=clauses[i - 1] if i else None, last=i == len(clauses) - 1)
               for i, words in enumerate(clauses)):
        return False
    # A familiar ending must not replace an existing expression plan, open
    # an unresolved reference or give a model candidate a second attempt.
    if (saved_original_literal_piece(source) is not None
            or saved_original_short_memo_piece(source, verbatim_blocks=lines) is not None):
        return False
    try:
        meaning = build_piece_source_meaning(source, expected_owner_id=source.owner_id,
            expected_saved_input_id=source.saved_input_id, expected_source_version=source.source_version)
        compile_piece_artifact_plan(meaning)
    except PieceContractError as error:
        return error.detail == 'expression_meaning_not_admitted'
    return False
