"""Read an entire informal diary entry without rewriting or completing it."""
from __future__ import annotations

import re

from cocolon_meaning_experience_engine.piece_source import build_piece_source_meaning
from cocolon_meaning_experience_engine.piece_v1c import compile_piece_artifact_plan
from piece_v2_contract import PieceContractError
from piece_v2_generation import (
    _DIARY_ACTIVITY_TOPIC,
    _DIARY_APPOINTMENT,
    _DIARY_CHORE,
    _DIARY_DAY_END,
    _DIARY_OWN_STATE,
    _DIARY_SELF,
    _DIARY_SIGN_OFF,
    _DIARY_WORK_ITEM,
    _SHORT_MEMO_SENSATION,
    _SHORT_MEMO_THANKS,
    _diary_list_action,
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

# In 「誘いを断った。それでよかったのかな？」 the second sentence
# reflects on the single decision in the first. Never resolve a pointer
# from the action field or supply an object, an actor or a conclusion.
_HESITATION = re.compile(r'(?:(?:あの時|あのとき|最初)は)?(?:ずっと|少し|最後まで|かなり)?(?:迷った|悩んだ)')
_LEAD = re.compile(
    rf'(?:{_DIARY_SELF}[はが][、，,]?)?(?:(?:昨日|今日|今朝|今夜|今週|今回|さっき)[はもの]?[、，,]?)?'
    rf'(?:(?:思い切って|ようやく|少し)[、，,]?|{_PACE})')
_RELATION = r'(?:友人|友達|家族|同僚|上司|先輩|後輩|父|母|祖父|祖母)'
_DECISION = re.compile(
    rf'(?:(?:(?:{_RELATION}(?:から)?の)?(?:お?誘い|頼み(?:事|ごと)?|お願い|依頼|仕事|手伝い|世話)|'
    rf'(?:{_RELATION}に)?頼まれた(?:仕事|手伝い|用事))[をはも])?'
    r'(?:断った|断りました|断れた|引き受けた|引き受けました|引き受けなかった|お断りした|受けた)'
    rf'|(?:{_DIARY_APPOINTMENT}|{_DIARY_ACTIVITY_TOPIC}|学校|部活|バイト)'
    r'(?:を(?:休んだ|休みました|欠席した)|に(?:行った|行かなかった|出なかった|出た))'
    rf'|(?:{_DIARY_ACTIVITY_TOPIC}の)?(?:参加|出席|申し込み|申込み|予約|予定|返事)(?:は|を)'
    r'(?:変更した|延期した|取り消した|キャンセルした|見送った|保留にした)')
_ACTIVITY_NAME = rf'(?:{_TASK}|{_DIARY_ACTIVITY_TOPIC}|宿題|課題|用事|残業|テスト|一日)'
_COMPLETION = re.compile(
    rf'(?:{_ACTIVITY_NAME}[がは]?)?(?:終わった|終わりました|片[付づ]いた|済んだ|終わり|終了)'
    rf'|(?:{_ACTIVITY_NAME}を)?(?:終えた|切り上げた|終わらせた|済ませた|片[付づ]けた)'
    rf'|(?:{_DIARY_WORK_ITEM}|宿題|課題|レポート|作品|手紙)を(?:出した|出せた|提出した|提出できた|送った|送れた)'
    rf'|(?:{_RELATION}|先生)(?:への|に)(?:メール|手紙|返事)を(?:送った|送れた)'
    r'|(?:家に)?帰った|散歩には?行[けっ]た|頑張った|がんばった')
_RECONSIDER = re.compile(
    r'(?:これ|それ)でも?[、，,]?(?:(?:よ|良)かった|[い良]い)'
    r'(?:のかな[ぁあ]?|(?:ん|の)だろうか|んだ|です|のかも(?:しれない)?|と(?:思う|思った|思います|思いたい)|'
    r'のか[、，,]?(?:まだ|今も)?(?:分からない|わからない|迷ってい?る))?' + _VOICE)
_AFTER = re.compile(
    r'これで[、，,]?(?:(?:やっと|ようやく|安心して|ゆっくり|少しは?|ひとまず)[、，,]?){0,2}'
    r'(?:(?:休め|眠れ|寝られ|帰れ|遊べ|落ち着け|一息つけ|ひと息つけ|ゆっくりでき)(?:る|そう|ます)|'
    r'(?:ひと安心|一安心|一段落|ひと段落|自由)(?:だ|です)?|(?:ほっ|ホッ)とした|間に合った)' + _VOICE)
_ENOUGH = re.compile(
    r'(?:(?:今日|今夜|今回)(?:のところ)?は)?(?:これで(?:今日は)?(?:十分|充分|満足|おしまい|終わり|[よ良]し)(?:だ|です)?|'
    r'これで寝よ[うっ]?|この(?:辺|へん)(?:で|(?:にしよ|でやめよ)う?))' + _VOICE)
_LIMIT = re.compile(
    rf'{_PACE}(?:何もできなかった|なにもできなかった|無理|むり|限界|明日も?早い|'
    rf'{_DIARY_OWN_STATE.pattern}|{_SHORT_MEMO_SENSATION.pattern})')
_HANDOFF = re.compile(rf'(?:{_DIARY_SIGN_OFF.pattern}|続きは(?:また)?(?:明日|あした|来週)){_VOICE}')
_CHORES = re.compile(rf'{_DIARY_CHORE}を?して[、，,]?{_DIARY_CHORE}を?した')


def _local_reflection(clauses: list[str]) -> bool:
    if len(clauses) == 3 and _HESITATION.fullmatch(clauses[0]):
        clauses = clauses[1:]
    elif len(clauses) == 3 and _ENOUGH.fullmatch(clauses[1]) and _HANDOFF.fullmatch(clauses[2]):
        clauses = clauses[:2]
    if len(clauses) != 2:
        return False
    before, after = clauses
    enough, outcome = _ENOUGH.fullmatch(after), _AFTER.fullmatch(after)
    if not (enough or outcome or _RECONSIDER.fullmatch(after)):
        return False
    event = before[_LEAD.match(before).end():]
    if _LIMIT.fullmatch(event):
        # A writer can decide to stop because they are tired without
        # having stated which task, if any, was finished.
        return bool(enough or after.startswith('それでも'))
    if _CHORES.fullmatch(event):
        # The result follows the whole series. Never pick which of the
        # two activities the writer is having second thoughts about.
        return bool(outcome or enough)
    action = _diary_list_action(event)
    if action:
        return not action.actor
    return bool(_DECISION.fullmatch(event) or _COMPLETION.fullmatch(event))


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
    reflection = (_local_reflection(clauses)
                  and not re.search(r'[？?]', ''.join(lines).rstrip('。！？!?')))
    if not reflection and not all(
            _read(words, previous=clauses[i - 1] if i else None, last=i == len(clauses) - 1)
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
        return (error.detail == 'expression_meaning_not_admitted'
                or (reflection and error.detail == 'unresolved_reference'))
    return False
