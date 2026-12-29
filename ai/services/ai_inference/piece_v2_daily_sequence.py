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
    _DIARY_DAYPART,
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
_CLAUSE = re.compile(r'([^。！？!?]+)([。！？!?]+)')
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
_LINK = re.compile(r'(?:でも|だけど|けど|いや|ううん|それでも|やっぱり|というか|だから|とはいえ)[、，,]?')
_CONCESSION = re.compile(r'(?:けど|けれども?|のに)[、，,]?')
_ASIDE = re.compile(r'(?:…{0,2}(?:たぶん|多分)|あと(?:少し|ちょっと)だけ|なんで(?:だろう?)?|何してたんだろう?)')

# In 「誘いを断った。それでよかったのかな？」 the second sentence
# reflects on the single decision in the first. Never resolve a pointer
# from the action field or supply an object, an actor or a conclusion.
_WHEN = (rf'(?:(?:一昨日|昨日|今日)(?:の{_DIARY_DAYPART})?|昨夜|今朝|今夜|今週|先週|今回|さっき|'
         rf'{_DIARY_DAYPART}(?!食|ご飯|ごはん))')
_LEAD = re.compile(
    rf'(?:{_DIARY_SELF}[はが][、，,]?)?(?:{_WHEN}(?:[はものに]|から)?[、，,]?)?'
    rf'(?:(?:最後は|思い切って|ようやく|少し)[、，,]?|{_PACE})')
_HESITATION = re.compile(
    r'(?:(?:あの時|あのとき|最初)は)?(?:ずっと|少し|最後まで|かなり)?'
    r'(?:迷った|悩んだ|迷ってい?た|悩んでい?た)')
_RELATION = r'(?:友人|友達|家族|同僚|上司|先輩|後輩|父|母|祖父|祖母)'
_REQUEST = (
    rf'(?:(?:(?:{_RELATION}(?:から)?の)?(?:お?誘い|頼み(?:事|ごと)?|お願い|依頼|仕事|残業|手伝い|世話)|'
    rf'(?:{_RELATION}に)?頼まれた(?:仕事|手伝い|用事))[をはも])?')
_VENUE = rf'(?:{_DIARY_APPOINTMENT}|{_DIARY_ACTIVITY_TOPIC}|学校|部活|バイト|会社)'
_SCHEDULE = rf'(?:{_DIARY_ACTIVITY_TOPIC}の)?(?:参加|出席|申し込み|申込み|予約|予定|返事)[はをも]'
_PLAN = re.compile(
    rf'(?:(?:{_REQUEST}(?:断る|引き受ける)|(?:{_VENUE}に)?(?:行く|出る)|(?:{_VENUE}を)?休む|'
    rf'(?:予約を)?(?:キャンセル|変更|延期|参加)する|{_DAILY_VERB})(?:つもり|予定)だった|'
    rf'(?:{_REQUEST}(?:断ろう|引き受けよう)|(?:{_VENUE}に)?(?:行こう|出よう)|(?:{_VENUE}を)?休もう)'
    r'(?:と|って)思(?:った|ってい?た))')
_DECISION = re.compile(
    rf'{_REQUEST}'
    r'(?:断った|断りました|断れた|引き受けた|引き受けました|引き受けなかった|お断りした|受けた)'
    rf'|(?:{_VENUE}[をはも])?(?:休んだ|休みました|欠席した)'
    rf'|(?:{_VENUE}に[はも]?)?(?:行った|行かなかった|出なかった|出た)'
    rf'|{_SCHEDULE}(?:変更した|延期した|取り消した|キャンセルした|保留にした)'
    rf'|(?:{_SCHEDULE})?見送った')
_ACTIVITY_NAME = rf'(?:{_TASK}|{_DIARY_ACTIVITY_TOPIC}|宿題|課題|用事|残業|テスト|一日)'
_COMPLETION = re.compile(
    rf'(?:{_ACTIVITY_NAME}[がはも]?)?(?:終わった|終わりました|片[付づ]いた|済んだ|終わり|終了)'
    rf'|(?:{_ACTIVITY_NAME}を)?(?:終えた|(?:早めに)?切り上げた|終わらせた|済ませた|片[付づ]けた)'
    rf'|{_DIARY_CHORE}もした|家事[をはも]?した'
    rf'|(?:{_DIARY_WORK_ITEM}|宿題|課題|レポート|作品|手紙)を(?:出した|出せた|提出した|提出できた|送った|送れた)'
    rf'|(?:{_RELATION}|先生)(?:への|に)(?:メール|手紙|返事)を(?:送った|送れた)'
    r'|(?:家に)?帰った|散歩には?行[けっ]た|頑張った|がんばった')
_DOUBT = r'(?:少し|ちょっと)?(?:迷ってい?る|分からない|わからない)'
_RECONSIDER = re.compile(
    r'(?:(?:やっぱり|本当に)[、，,]?)?(?:これ|それ)でも?[、，,]?(?:本当に)?(?:(?:よ|良)かった|[い良]い)'
    r'(?:のかな[ぁあ]?|(?:ん|の)だろうか|んだ|です|のかも(?:しれない)?|(?:んだ)?と(?:思う|思った|思います|思いたい)|'
    rf'のか[、，,]?(?:まだ|今も)?{_DOUBT})?' + _VOICE)
_AFTER = re.compile(
    r'これで[、，,]?(?:(?:やっと|ようやく|安心して|ゆっくり|少しは?|ひとまず)[、，,]?){0,2}'
    r'(?:(?:休め|眠れ|寝られ|帰れ|遊べ|落ち着け|一息つけ|ひと息つけ|ゆっくりでき)(?:る|そう|ます)|'
    r'(?:ひと安心|一安心|一段落|ひと段落|自由)(?:だ|です)?|(?:ほっ|ホッ)とした|間に合った)' + _VOICE)
_ENOUGH = re.compile(
    r'(?:(?:今日|今夜|今回)(?:のところ)?は)?(?:これで(?:今日は)?(?:十分|充分|満足|おしまい|終わり|[よ良]し)(?:だ|です)?|'
    r'これで寝よ[うっ]?|この(?:辺|へん)(?:で|(?:にしよ|でやめよ)う?))' + _VOICE)
_LIMIT = re.compile(
    rf'{_PACE}(?:何もできなかった|なにもできなかった|無理|むり|限界|明日も?早い|'
    r'(?:あまり)?眠れなかった|疲れてい?た|寝不足だった|'
    rf'{_DIARY_OWN_STATE.pattern}|{_SHORT_MEMO_SENSATION.pattern})')
_HANDOFF = re.compile(rf'(?:{_DIARY_SIGN_OFF.pattern}|続きは(?:また)?(?:明日|あした|来週)){_VOICE}')
_CHORES = re.compile(rf'{_DIARY_CHORE}を?して[、，,]?{_DIARY_CHORE}を?した')
_CORRECTED_TIME = re.compile(
    rf'(?:訂正|いや|正確には)[、，,]?(?P<event>[^、，,]{{1,40}})のは{_WHEN}(?:だ|だった|です|でした)')
_REPEATED_VERB = re.compile(
    r'(?:断った|引き受けた|休んだ|出た|行った|欠席した|見送った|取り消した|変更した|終えた|終わった|送った|提出した)$')
_UNCERTAIN = re.compile(r'(?:まだ|今も)' + _DOUBT + _VOICE)
_BACKGROUND = re.compile(r'(?:けど|けれども?|ので|から)[、，,]?')


def _local_reflection(clauses: list[str], questions: set[int]) -> bool:
    # Only a closing or continued uncertainty may follow the reflection.
    if len(clauses) >= 3 and (_HANDOFF.fullmatch(clauses[-1]) or (
            _UNCERTAIN.fullmatch(clauses[-1]) and _RECONSIDER.fullmatch(clauses[-2]))):
        clauses = clauses[:-1]
    # 「休んだ？これでよかった。」 does not assert an action. A question
    # mark on the reflection itself is fine, including before まだ迷ってる.
    if len(clauses) < 2 or (questions and questions != {len(clauses) - 1}):
        return False
    after = clauses[-1]
    enough, outcome = _ENOUGH.fullmatch(after), _AFTER.fullmatch(after)
    if not (enough or outcome or _RECONSIDER.fullmatch(after)):
        return False
    events = 0
    previous_event = ''
    limit = False
    for i, words in enumerate(clauses[:-1]):
        if correction := _CORRECTED_TIME.fullmatch(words):
            # A time correction must repeat the immediately preceding
            # predicate. Keep both times, never choose or rewrite either.
            verb = _REPEATED_VERB.search(previous_event)
            if not verb or correction['event'] not in (verb[0], previous_event):
                return False
            previous_event = ''
            continue
        if i and (link := _LINK.match(words)):
            words = words[link.end():]
        event = words[_LEAD.match(words).end():]
        previous_event = ''
        limit = bool(_LIMIT.fullmatch(event))
        if limit:
            continue
        if _PLAN.fullmatch(event) or _HESITATION.fullmatch(event):
            # An intended action cannot serve as a completed one.
            if events:
                return False
            continue
        # 「迷ったけど、断った」 and 「迷った。断った」 share a
        # single decision. A second decision cannot be a background state.
        parts = _BACKGROUND.split(event, maxsplit=1)
        if len(parts) == 2 and (_LIMIT.fullmatch(parts[0]) or _HESITATION.fullmatch(parts[0])
                                or _PLAN.fullmatch(parts[0])):
            event = parts[1][_LEAD.match(parts[1]).end():]
        if _CHORES.fullmatch(event):
            events += 2
            continue
        action = _diary_list_action(event)
        if action:
            if action.actor:
                return False
        elif not (_DECISION.fullmatch(event) or _COMPLETION.fullmatch(event)):
            return False
        previous_event = event
        events += 1
    if not events:
        return bool(limit and (enough or after.startswith('それでも')))
    # A result or a stopping point can follow a whole series of activities.
    # A judgment needs a unique event, even when several times were explicit.
    return bool(outcome or enough or (events == 1 and not limit))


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
    questions = set()
    for line in lines:
        at = 0
        while at < len(line):
            match = _CLAUSE.match(line, at)
            if not match:
                return False
            if '?' in match[2] or '？' in match[2]:
                questions.add(len(clauses))
            clauses.append(match[1].strip())
            at = match.end()
    if not clauses or (len(clauses) == 1 and not (
            re.search(r'[、，,]', clauses[0]) or re.search(_STEP, clauses[0]) or _CONCESSION.search(clauses[0]))):
        return False
    reflection = _local_reflection(clauses, questions)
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
