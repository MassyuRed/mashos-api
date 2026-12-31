"""Read an entire informal diary entry without rewriting or completing it."""
from __future__ import annotations

import re

from cocolon_meaning_experience_engine.piece_interactions import _PEER
from cocolon_meaning_experience_engine.piece_source import build_piece_source_meaning
from cocolon_meaning_experience_engine.piece_v1c import compile_piece_artifact_plan
from piece_v2_contract import PieceContractError
from piece_v2_generation import (
    _DIARY_ACTIVITY_TOPIC,
    _DIARY_APPOINTMENT,
    _DIARY_CHORE,
    _DIARY_DAY_END,
    _DIARY_DAYPART,
    _DIARY_DRINK,
    _DIARY_MEAL,
    _DIARY_MEAL_TIME,
    _DIARY_OWN_STATE,
    _DIARY_SELF,
    _DIARY_SIGN_OFF,
    _DIARY_WEATHER,
    _DIARY_WORK_ITEM,
    _SHORT_FEELING_STEM,
    _SHORT_MEMO_NOMINAL_STATE,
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
    r'やっぱり|ほんまに|そろそろ|早く|早めに|ずっと|めっちゃ|ほんとに?|ちょっと|全然|ゆっくり|'
    r'もうちょい|もう少し|もう一回|もう一度|結局|朝から|つい)[、，,]?){0,3}')
_VOICE = r'(?:よね|よ|ね|な[あぁ]?|かも|かな[あぁ]?|や|だけ)?[ー〜～っ…]{0,3}'
_TASK = r'(?:お?仕事|会議|授業|勉強|練習|家事|片付け|掃除|洗濯|休憩|バイト)'
_FOOD = r'(?:(?:朝|昼|夜)?(?:ご飯|ごはん)|夕飯)'
_MEAL = (
    rf'(?:{_FOOD}|(?:納豆|卵かけ|たまごかけ)(?:ご飯|ごはん)|おにぎり|トースト|パン|'
    r'バナナ|ヨーグルト|うどん|そば|カレー|味噌汁|スープ)')
_PREPARATION = rf'(?:{_FOOD}を?(?:作る|食べる)|お?風呂に?入る|{_TASK}を?する)'
_MANAGED_STEM = r'(?:食べられ|眠れ|起きられ|休め|動け|でき)'
_LOW_ENERGY = (
    rf'(?:{_PREPARATION}(?:元気|気力|時間)が?なくて[、，,]?{_TOPIC}{_PACE}{_MEAL}だけ|'
    rf'{_MEAL}で(?:いっか|いいか|いいや)|{_PREPARATION}の(?:が)?(?:めんどい|めんどくさい|面倒くさい)|'
    rf'{_MANAGED_STEM}た(?:から|ので)(?:よし|良し|よかった))')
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
    rf'(?:{_DIARY_OWN_STATE.pattern}|(?:疲|つか)れた|ねむい|眠すぎる|だるい|怠い|(?:寝|食べ)(?:す|過)ぎた|'
    r'無理|むり|限界|ダメダメ|めんどい|めんどくさい|面倒くさい|達成感|後悔|'
    r'(?:もやもや|モヤモヤ)(?:する|した|してい?る)?|スッキリ|すっきり|風呂上がり|お(?:腹|なか)(?:いっぱい|すいた)|'
    r'頭が重い|やる気(?:が)?(?:出ない|出えへん)|どうでもいい|もういい|いいや|'
    r'(?:何も|なにも|なんも|何にも|なんにも)(?:したくない|しない|できず|できなかった)|'
    r'(?:気(?:[付づ]|が[付つ])いたら、?)?(?:もう)?(?:昼|夕方|夜|朝|こんな時間))')
_STEP = (
    rf'(?:{_TASK}を?して|{_FOOD}を?(?:作って|食べて)|食べて|お?風呂に?入って|帰って|'
    r'寝て|起きて|休んで|片付けて|運動して|散歩して)')
_ACTIVITY = (
    r'(?:(?:(?:先に)?(?:寝|ね)|起き|食べ|やめ|考え)(?:る|た|よ(?:う)?|なきゃ|たくない|たい)|'
    rf'(?:{_TASK}|早起き|昼寝|散歩|運動)(?:する|しよ(?:う)?|しなきゃ|したい|したくない)|'
    r'(?:帰り|戻り|動き|休み|眠り)(?:たい|たくない)|(?:お?風呂に?入|帰|戻)(?:る|ろう|らなきゃ)|'
    r'横になる|休める|休(?:む|もう)|(?:がんば|頑張)(?:る|れる)|(?:一息|ひと息)つける|やめる|考えるのやめよ(?:う)?|'
    r'(?:水|お茶|コーヒー|紅茶)を?飲んでも(?:眠い|ねむい)|'
    r'やることが?(?:いっぱい|多すぎる)|(?:何|なに|どれ)から(?:手をつけよう|やろう|しよう)|(?:何|なに|どれ)を?(?:しよ|やろ)う?|どれにしよう?|'
    r'(?:寝られ|眠れ|起きられ)(?:る|そう)|'
    r'(?:続き|あと|後のこと)は(?:明日|あした|来週)(?:考える|考えよう|の自分に任せる)?|'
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
_ASIDE = re.compile(r'(?:…{0,2}(?:たぶん|多分)|あと(?:少し|ちょっと)だけ|(?:なんで|どうして)(?:だろう?|かな)?|何してたんだろう?)')

# Keep a complete diary together. In 「昨日は断った。今日は引き受けた。
# これでよかったのかな？」 the writer may be reflecting on either choice
# or on both. This is permission to copy the entire field, never to select
# an antecedent, extract one of the alternatives or add a conclusion.
_WHEN = (rf'(?:(?:一昨日|昨日|今日)(?:の{_DIARY_DAYPART})?|昨夜|今朝|今夜|今週|先週|今回|さっき|'
         rf'{_DIARY_DAYPART}(?!食|ご飯|ごはん))')
_LEAD = re.compile(
    rf'(?:{_DIARY_SELF}[はが][、，,]?)?(?:(?P<when>{_WHEN})(?:[はものに]|から)?[、，,]?)?'
    rf'(?:(?:最後は|思い切って|ようやく|少し(?:だけ)?)[、，,]?|{_PACE})')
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
    r'(?:断った|断りました|断れた|断[れら]なかった|引き受けた|引き受けました|引き受けなかった|お断りした|受けた)'
    rf'|(?:{_VENUE}[をはも])?(?:休んだ|休みました|休[めま]なかった|欠席した)'
    rf'|(?:{_VENUE}に[はも]?)?(?:行[っけ]た|行[けか]なかった|出(?:られ)?なかった|出(?:られ)?た)'
    rf'|{_SCHEDULE}(?:変更した|延期した|取り消した|キャンセルした|保留にした)'
    rf'|(?:{_SCHEDULE})?見送った')
_COMMITTED = re.compile(
    r'(?:(?:明日|あした|来週)(?:は|も)?[、，,]?)?'
    rf'(?:{_REQUEST}(?:引き受ける|引き受けない|断る|断らない)|(?:{_VENUE}を)?(?:休む|休まない)|'
    rf'(?:{_VENUE}に)?(?:行く|行かない|出る|出ない)|{_SCHEDULE}(?:見送る|見送らない|'
    r'(?:キャンセル|変更|延期)?(?:する|しない)))ことにした')
_PAIR = re.compile(rf'{_VENUE}も{_VENUE}も(?:休んだ|休まなかった|欠席した)')
_ACTIVITY_NAME = rf'(?:{_TASK}|{_DIARY_ACTIVITY_TOPIC}|宿題|課題|用事|残業|テスト|一日)'
_COMPLETION = re.compile(
    rf'(?:{_ACTIVITY_NAME}[がはも]?)?(?:終わった|終わりました|片[付づ]いた|済んだ|終わり|終了)'
    rf'|(?:{_ACTIVITY_NAME}を)?(?:早めに)?(?:終えた|切り上げた|終わらせた|済ませた|片[付づ]けた)'
    rf'|{_DIARY_CHORE}もした|家事[をはも]?した'
    rf'|(?:{_DIARY_WORK_ITEM}|宿題|課題|レポート|作品|手紙)[をも](?:出した|出せた|提出した|提出できた|送った|送れた)'
    rf'|(?:{_RELATION}|先生)(?:への|に)(?:メール|手紙|返事)を(?:送った|送れた)'
    r'|(?:家に)?帰った|散歩には?行[けっ]た|頑張った|がんばった')
_DOUBT = r'(?:少し|ちょっと)?(?:迷ってい?る|分からない|わからない|自信がない|答えが出ない)'
_RECONSIDER = re.compile(
    r'(?:(?:やっぱり|本当に)[、，,]?)?(?:これ|それ)でも?[、，,]?(?:本当に)?(?:(?:よ|良)かった|[い良]い)'
    r'(?:のかな[ぁあ]?|(?:ん|の)だろうか|んだ|です|のかも(?:しれない)?|'
    r'(?:んだ)?と(?:思う|思った|思います|思いたい|思ってい?る|は思えない)|'
    rf'の?かは?[、，,]?(?:まだ|今も)?{_DOUBT})?' + _VOICE)
_AFTER = re.compile(
    r'これで[、，,]?(?:(?:やっと|ようやく|安心して|ゆっくり|少しは?|ひとまず)[、，,]?){0,2}'
    r'(?:(?:休め|眠れ|寝られ|帰れ|遊べ|落ち着け|一息つけ|ひと息つけ|ゆっくりでき)(?:る|そう|ます)|'
    r'(?:ひと安心|一安心|一段落|ひと段落|自由)(?:だ|です)?|(?:ほっ|ホッ)とした|間に合った)' + _VOICE)
# A private space is now available. Keep 変えられた as written: the
# author may mean a change made for them or a change they could make.
_ALONE = r'(?:一人|ひとり|1人|１人)'
_PRIVATE_SPACE_CHANGE = re.compile(
    rf'{_TOPIC}(?:{_DIARY_SELF}は[、，,]?)?(?:やっと|ようやく)?'
    rf'(?:(?:個室|{_ALONE}部屋|自分の部屋)に(?:なった|変わった|変えた|変えられた|移った|移れた|移された)|'
    rf'自分の部屋ができた|部屋を{_ALONE}で使えるようになった)')
_PRIVATE_SPACE_RESULT = re.compile(
    rf'これで[、，,]?(?:(?:朝|昼|夜|今夜|今日|明日|週末)(?:は|も)[、，,]?)?'
    rf'(?:(?:ようやく|やっと|ちゃんと|ゆっくり|静かに|少しは?)[、，,]?)?'
    rf'(?:{_ALONE}になれ|{_ALONE}で過ごせ|眠れ|休め|落ち着け|集中でき)(?:る|ます|そう(?:だ|です)?){_VOICE}')
_ENOUGH = re.compile(
    r'(?:(?:今日|今夜|今回)(?:のところ)?は)?(?:これで(?:今日は)?(?:十分|充分|満足|おしまい|終わり|[よ良]し)'
    r'(?:だ(?:と(?:思う|思った|思いたい))?|です)?|'
    r'これで寝よ[うっ]?|この(?:辺|へん)(?:で|(?:にしよ|でやめよ)う?))' + _VOICE)
_LIMIT = re.compile(
    rf'{_PACE}(?:何もできなかった|なにもできなかった|無理|むり|限界|明日も?早い|'
    r'(?:あまり)?眠れなかった|疲れてい?た|寝不足だった|焦ってい?た|(?:本当に)?忙しかった|楽になった|'
    rf'{_DIARY_OWN_STATE.pattern}|{_SHORT_MEMO_SENSATION.pattern})')
_HANDOFF = re.compile(rf'(?:{_DIARY_SIGN_OFF.pattern}|続きは(?:また)?(?:明日|あした|来週)){_VOICE}')
_CHORES = re.compile(rf'{_DIARY_CHORE}を?して[、，,]?{_DIARY_CHORE}を?した')
_EDIT = r'(?:再?訂正|いや|正確には)[、，,]?'
_CORRECTED_TIME = re.compile(
    rf'{_EDIT}(?:(?P<event>[^、，,]{{1,40}})のは|(?P<old>{_WHEN})(?:じゃ|では)なくて?)?'
    rf'(?P<new>{_WHEN})(?:だ|だった|です|でした)?')
_REPEATED_VERB = re.compile(
    r'(?:断った|引き受けた|休んだ|出た|行った|欠席した|見送った|取り消した|変更した|終えた|終わった|送った|提出した)$')
_UNCERTAIN = re.compile(r'(?:やっぱり[、，,]?)?(?:まだ|今も|今は)' + _DOUBT + _VOICE)
_AFTERTHOUGHT = re.compile(
    rf'(?:(?:でも|だけど|けれども?)[、，,]?)?{_TOPIC}{_PACE}{_MANAGED_STEM}て(?:よかった|良かった){_VOICE}')
_BACKGROUND = re.compile(r'(?:けど|けれども?|ので|から)[、，,]?')
_NEXT = re.compile(r'(?:その後|そのあと|後で|あとで|代わりに|帰りに|実は)[、，,]?')
_NO_ALTERNATIVE = re.compile(r'そうするしか(?:なかった|ないと(?:思った|思ってい?た))' + _VOICE)
_BOTH = re.compile(r'(?:両方とも|どちらも|どっちも|二つとも|ふたつとも)[、，,]?')
_RETRACTION = re.compile(rf'{_EDIT}(?:{_WHEN}[はに]?[、，,]?)?(?:まだ)?(?P<revision>.+)')
# Do not infer that a retracted choice happened. Require the very same
# verb, with its original negative or intended reading left in place.
_RETRACTED = {
    past: re.compile(
        rf'(?:{negative}|{past}わけ(?:では|じゃ)ない|'
        rf'(?:{base}つもりだった|{volition}(?:と|って)思った)だけ(?:だ|です)?)')
    for past, base, volition, negative in (
        ('断った', '断る', '断ろう', '断っては?い?ない|断らなかった'),
        ('引き受けた', '引き受ける', '引き受けよう', '引き受けては?い?ない|引き受けなかった'),
        ('休んだ', '休む', '休もう', '休んでは?い?ない|休まなかった'),
        ('行った', '行く', '行こう', '行っては?い?ない|行かなかった'),
        ('出た', '出る', '出よう', '出ては?い?ない|出なかった'),
        ('取り消した', '取り消す', '取り消そう', '取り消しては?い?ない|取り消さなかった'),
    )
}


def _written_actions(event: str) -> int:
    if _CHORES.fullmatch(event) or _PAIR.fullmatch(event):
        return 2
    action = _diary_list_action(event)
    if action:
        return int(not action.actor)
    return int(any(p.fullmatch(event) for p in (_DECISION, _COMMITTED, _COMPLETION)))


# 「自分の担当だったので断った。これでよかったのかな。」 can
# refer to the writer's own decision, even if that choice is surprising.
# A request, a reason, or an intention on its own supplies no decision.
_DUTY_TASK = rf'(?:{_DIARY_WORK_ITEM}の(?:確認|作成|修正)|休日出勤|残業|受付|司会|片付け|手伝い|当番)'
_DUTY_REQUEST = re.compile(
    rf'(?:{_DIARY_SELF}は[、，,]?)?(?:{_RELATION}|店長)(?:に|から)(?P<task>{_DUTY_TASK})を頼まれた')
_DUTY_DECISION = re.compile(
    rf'(?:{_DIARY_SELF}は[、，,]?)?(?:(?P<task>{_DUTY_TASK})は[、，,]?)?'
    rf'(?:(?:(?:{_DIARY_SELF}[のが])?担当(?:だった|ではなかった|じゃなかった)|予定があった)(?:ので|から)|'
    rf'担当を確認してから)[、，,]?(?:今回は[、，,]?)?(?:{_DIARY_SELF}は[、，,]?)?'
    r'(?:引き受けた|引き受けました|断った|断りました|(?:引き受ける|断る)ことにした)')


def _duty_reflection(before: list[str]) -> bool:
    if len(before) not in (1, 2) or not (choice := _DUTY_DECISION.fullmatch(before[-1])):
        return False
    if len(before) == 1:
        return True
    request = _DUTY_REQUEST.fullmatch(before[0])
    return bool(request and (not choice['task'] or request['task'] == choice['task']))


# A request by the writer is distinct from being asked, a reply or a
# completed job. In 「受付は先輩に、片付けは後輩に頼んだ」 each task
# retains its own recipient even though the two share a final verb.
_TO = rf'(?:{_PEER}|家族|新人)'
_ERRAND = (
    rf'(?:{_DUTY_TASK}|{_DIARY_CHORE}|(?:{_DIARY_WORK_ITEM}の)?(?:印刷|確認|作成|修正|提出|準備|配布)|'
    r'予約|連絡|注文|送迎|買い出し|皿洗い|食器洗い|ごみ出し|ゴミ出し|会計|案内)')
_RECIPIENTS = rf'{_TO}(?:と{_TO})?'
_TO_FIRST = re.compile(rf'({_RECIPIENTS})に[はも]?({_ERRAND})(?:だけ)?を?')
_TASK_FIRST = re.compile(rf'({_ERRAND})[をはも]({_RECIPIENTS})に[はも]?')
_ASKED = r'(?:頼んだ|頼みました|お願いした|お願いしました|依頼した|依頼しました)'
_OUTGOING = re.compile(rf'(?:(?:{_DIARY_SELF}は|{_WHEN}[はもに]?)[、，,]?)?(?P<body>.+?){_ASKED}')
_CONSULTED = re.compile(rf'({_RECIPIENTS})に相談(?:した|しました)')
_ASSIGNMENT = re.compile(rf'({_RECIPIENTS})に{_ASKED}のは({_ERRAND})(?:だ|だった|です|でした)?')
_CHANGE_TO = re.compile(
    rf'(?:({_ERRAND})を)?{_ASKED}のは({_TO})(?:だ|だった|です|でした)?')
_CORRECTION = re.compile(_EDIT)
_WITHDRAW = re.compile(
    rf'(?:({_TO})(?:への(?:お願い|依頼)|の分|(?=だけ))|({_ERRAND})(?:の(?:お願い|依頼))?)'
    r'(?:だけ[はを]?|[はを])[、，,]?'
    r'(?:やっぱり|やはり)?(?:取り消した|取り消しました|撤回した|取り下げた|キャンセルした)')
_TAKE_BACK = re.compile(
    rf'(?:やっぱり|やはり)?(?:({_ERRAND})(?:は|だけ|だけは)[、，,]?)?(?:やっぱり|やはり)?'
    r'自分で(?:やる|する)(?:ことにした)?')
_STILL_REQUESTED = re.compile(rf'({_ERRAND})はそのまま(?:にした)?')
_ASK_AGAIN = re.compile(rf'(?:後で|あとで|その後)[、，,]?(?:やっぱり|改めて|もう一度){_ASKED}')


def _requests(words: str) -> list[tuple[str, str]]:
    if consultation := _CONSULTED.fullmatch(words):
        return [(person, '相談') for person in consultation[1].split('と')]
    if assignment := _ASSIGNMENT.fullmatch(words):
        return [(person, assignment[2]) for person in assignment[1].split('と')]
    statement = _OUTGOING.fullmatch(words)
    if not statement:
        return []
    pairs = []
    for part in re.split(r'[、，,]', statement['body']):
        if pair := _TO_FIRST.fullmatch(part.strip()):
            people, task = pair.groups()
        elif pair := _TASK_FIRST.fullmatch(part.strip()):
            task, people = pair.groups()
        else:
            return []
        pairs.extend((person, task) for person in people.split('と'))
    return pairs


def _request_reflection(before: list[str], *, both: bool) -> bool:
    """Prove the scope of a correction, never pick a meaning for これ."""
    active = set()
    withdrawn = set()
    for i, words in enumerate(before):
        if kept := _STILL_REQUESTED.fullmatch(words):
            return (not both and i == len(before) - 1 and bool(withdrawn)
                    and sum(task == kept[1] for _, task in active) == 1)
        if pairs := _requests(words):
            for pair in pairs:
                if pair in active:
                    return False
                active.add(pair)
                withdrawn.discard(pair)
            continue
        if _ASK_AGAIN.fullmatch(words) and not active and len(withdrawn) == 1:
            active.add(withdrawn.pop())
            continue
        replacement = person = None
        if correction := _CORRECTION.match(words):
            revised = words[correction.end():]
            if edit := _CHANGE_TO.fullmatch(revised):
                task, replacement = edit.groups()
            else:
                pairs = _requests(revised)
                if len(pairs) != 1:
                    return False
                replacement, task = pairs[0]
        elif cancel := _WITHDRAW.fullmatch(words):
            person, task = cancel.groups()
        elif own := _TAKE_BACK.fullmatch(words):
            task = own[1]
        else:
            return False
        targets = [(p, t) for p, t in active if t != '相談'
                   and (not person or p == person) and (not task or t == task)]
        if len(targets) != 1:
            return False
        target = targets[0]
        active.remove(target)
        if replacement:
            corrected = replacement, target[1]
            if corrected == target or corrected in active or corrected in withdrawn:
                return False
            active.add(corrected)
        else:
            withdrawn.add(target)
    if both:
        return len(active) == 2 and not withdrawn
    return bool(active or withdrawn)


def _local_reflection(clauses: list[str], questions: set[int]) -> bool:
    if (len(clauses) == 2 and not questions and _PRIVATE_SPACE_CHANGE.fullmatch(clauses[0])
            and _PRIVATE_SPACE_RESULT.fullmatch(clauses[1])):
        return True
    # A feeling after a decision does not answer the author's question.
    # Check the decision as before; never turn the closing relief into
    # agreement with it, or use it to license a missing antecedent.
    if len(clauses) >= 3 and (_HANDOFF.fullmatch(clauses[-1]) or (
            _RECONSIDER.fullmatch(clauses[-2]) and
            (_UNCERTAIN.fullmatch(clauses[-1]) or _AFTERTHOUGHT.fullmatch(clauses[-1])))):
        clauses = clauses[:-1]
    # 「休んだ？これでよかった。」 does not assert an action. A question
    # mark on the reflection itself is fine, including before まだ迷ってる.
    if len(clauses) < 2 or (questions and questions != {len(clauses) - 1}):
        return False
    after = clauses[-1]
    both = _BOTH.match(after)
    if both:
        after = after[both.end():]
    if not both and not questions and _STILL_REQUESTED.fullmatch(after):
        return _request_reflection(clauses, both=False)
    enough, outcome = _ENOUGH.fullmatch(after), _AFTER.fullmatch(after)
    reconsidering = _RECONSIDER.fullmatch(after)
    if not (enough or outcome or reconsidering):
        return False
    if not both and reconsidering and _duty_reflection(clauses[:-1]):
        return True
    if reconsidering and _request_reflection(clauses[:-1], both=bool(both)):
        return True
    events = 0
    previous_event = ''
    previous_time = None
    limit = False
    for i, words in enumerate(clauses[:-1]):
        if correction := _CORRECTED_TIME.fullmatch(words):
            # A second correction can repeat the same predicate. Keep
            # every version in order. A bare date needs a local time.
            verb = _REPEATED_VERB.search(previous_event)
            if not verb or (correction['event'] and correction['event'] not in (verb[0], previous_event)):
                return False
            if not (correction['event'] or correction['old'] or previous_time):
                return False
            if correction['old'] and previous_time and correction['old'] != previous_time:
                return False
            previous_time = correction['new']
            continue
        if previous_event and (edit := _RETRACTION.fullmatch(words)):
            verb = _REPEATED_VERB.search(previous_event)
            if not verb or verb[0] not in _RETRACTED:
                return False
            if not (_RETRACTED[verb[0]].fullmatch(edit['revision'])
                    or (verb[0] in ('断った', '引き受けた') and edit['revision'] == '返事をしていない')):
                return False
            previous_event = ''
            continue
        if i and (link := _LINK.match(words)):
            words = words[link.end():]
        if next_step := _NEXT.match(words):
            words = words[next_step.end():]
        lead = _LEAD.match(words)
        event, previous_time = words[lead.end():], lead['when']
        previous_event = ''
        limit = bool(_LIMIT.fullmatch(event))
        if limit:
            continue
        if events and (_UNCERTAIN.fullmatch(words) or _NO_ALTERNATIVE.fullmatch(words)):
            continue
        if _PLAN.fullmatch(event) or _HESITATION.fullmatch(event):
            # An intended action cannot serve as a completed one.
            if events:
                return False
            continue
        # Both sides of a contrast stay on the page. A wish and a
        # decision are distinct even when they use the same verb.
        parts = _BACKGROUND.split(event, maxsplit=1)
        if len(parts) == 2:
            before, rest = parts
            first = _written_actions(before)
            if first or _LIMIT.fullmatch(before) or _HESITATION.fullmatch(before) or _PLAN.fullmatch(before):
                events += first
                lead = _LEAD.match(rest)
                event, previous_time = rest[lead.end():], lead['when']
        count = _written_actions(event)
        if not count:
            return False
        previous_event = event if count == 1 else ''
        events += count
    if both:
        return events == 2
    # A feeling is itself a complete thought. It can precede the writer's
    # doubt, but cannot by itself establish completion of an unnamed task.
    return bool(events or (limit and not outcome))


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


# A diary may present competing wishes or describe how the feeling changed.
# Check both sides as written. A conjunction, a face or a familiar ending
# must never be enough to admit an unknown subject or an unfinished clause.
_MOOD_PREFIX = (
    rf'(?:{_TOPIC}|(?:最初は|最後は|途中から|前半は|後半は|帰り道は|終わってみたら|やってみたら)[、，,]?)'
    rf'(?:(?:正直|本当は|なぜか|少し|すごく|とても|本当に)[、，,]?)?{_PACE}')
_WISH = (
    r'(?:行き|帰り|休み|会い|寝|話し|やり|やってみ|頑張り|がんばり|頑張ってみ|挑戦し|失敗し|笑い|泣き)'
    r'(?:たい|たくない|たかった|たくなかった)')
_ADJECTIVE = rf'(?:{_SHORT_FEELING_STEM}|こわ|怖|つら|辛|しんど|きつ)'
_NOUN = rf'(?:{_SHORT_MEMO_NOMINAL_STATE}|大丈夫|無理|嫌)'
_FEELING = rf'(?:{_ADJECTIVE}い|{_WISH}|{_NOUN}な)'
_FEELING_NOUN = rf'(?:{_FEELING}気持ち|{_ADJECTIVE}さ|{_NOUN}|期待|ワクワク|わくわく)'
_COEXIST = rf'{_MOOD_PREFIX}(?:{_FEELING_NOUN}で?|{_ADJECTIVE}く)も'
_BALANCE = (
    r'(?:[がも](?:半々|半分ずつ(?:ある)?|(?:同時に|両方)?(?:ある|あった))|'
    r'[、，,](?:どちら|どっち|両方)も(?:ある|あった))')
_PAIRED = re.compile(
    rf'{_MOOD_PREFIX}{_FEELING_NOUN}と[、，,]?{_MOOD_PREFIX}{_FEELING_NOUN}{_BALANCE}?|'
    rf'{_MOOD_PREFIX}{_FEELING}ような[、，,]?{_MOOD_PREFIX}{_FEELING}ような(?:[、，,]?複雑な気持ち)?(?:…|\.{{2,3}})?|'
    rf'{_COEXIST}(?:あれば|あり|あるし)?[、，,]?{_COEXIST}(?:ある|あった)|'
    rf'{_FEELING_NOUN}半分[、，,]?{_FEELING_NOUN}半分')
_MOOD = re.compile(
    rf'{_MOOD_PREFIX}(?:{_DIARY_OWN_STATE.pattern}|{_WISH}|{_NOUN}(?:だ|だった|じゃない|じゃなかった)?|'
    rf'{_FEELING_NOUN}(?:(?:が|は|も|でも)(?:ある|あった)|の方が(?:強い|大きい))|'
    rf'{_FEELING}気[もが]する|{_ADJECTIVE}くも(?:ある|あった|ない|なかった)|'
    rf'{_ADJECTIVE}くなった|{_NOUN}になった|(?:緊張|安心|イライラ)は?し(?:た|てい?[たる])|'
    rf'(?:行く|やる|会う)かは?迷う|どうしよう|行ってよかった|落ち着いた|頑張れない|頑張れた|くたくた){_VOICE}')
_MOOD_MARK = r'[\U0001F600-\U0001F64F🥲🥹💦]'
_MOOD_END = re.compile(rf'{_MOOD_MARK}{{1,3}}$')
_MOOD_LINK = re.compile(rf'{_CONCESSION.pattern}|(?:(?:はず)?なのに|反面|(?<={_MOOD_MARK})でも)[、，,]?')


_REFLECTIVE_ASIDE = re.compile(
    rf'{_TOPIC}{_PACE}(?:(?:よく|よーく)?(?:やった|頑張った|がんばった)(?:ね|よ|な[あぁ]?)?[、，,]?(?:自分|私|わたし)|'
    rf'(?:好きな|楽しい)ことをしてい?ると[、，,]?時間[がは]あっという間(?:に(?:過ぎる|過ぎた))?{_VOICE})')


# Company and solitude can both be wanted, in either order. Admit only
# complete, independently recognised thoughts. A name or a pronoun cannot
# borrow a missing subject from the action field or the other clause.
_ALONE = r'(?:一人|ひとり)'
_COMPANY = rf'(?:誰か|だれか|人|{_RELATION}|友だち)'
_CONTACT = rf'{_COMPANY}と(?:一緒に)?(?:い|過ごし|話し|笑い|食事し|出かけ|関わり)'
_WANTED = (
    rf'(?:(?:{_ALONE}で(?:い|過ごし|ゆっくりし)|{_ALONE}になり|{_CONTACT}|'
    rf'{_COMPANY}に会い|{_COMPANY}の声が聞き|無理し|断り|嫌われ|頼り)(?:たい|たくない|たかった|たくなかった)|'
    rf'(?:{_ALONE}の時間[がもは]|(?:{_COMPANY}に)?(?:そばにいて|話を聞いて|手伝って|褒めて|聞いて|'
    rf'{_ALONE}にして))(?:ほし|欲し)(?:い|かった|くない|くなかった))')
_PREFERENCE = (
    rf'(?:{_ALONE}(?:の時間|でいるの|で過ごすの)?|{_COMPANY}と(?:関わる|話す|過ごす|いる)の)'
    r'[がはも](?:楽しい|好き|苦手|嫌|大事|大切|必要|楽)(?:だ|です|だった|でした)?')
_INTEREST = (
    r'(?:(?:やり|話し|言い|伝え|試し|やってみ)たいこと[がはも](?:いっぱい|たくさん)?ある|'
    r'興味[はもが]ある|(?:失敗する|人に会う)のが(?:こわい|怖い)|(?:うまく|上手く|素直に)(?:言えない|喜べない))')
_DESIRE = re.compile(
    rf'{_MOOD_PREFIX}(?:{_WANTED}(?:気持ち[がもは]あ(?:る|った))?|{_PREFERENCE}|{_INTEREST}){_VOICE}')
_BOTH_FEELINGS = re.compile(
    rf'(?:(?:どちらも|どっちも|両方も?)(?:ある|あった|本当|本心|本音|感じる|あっていい|大切にしたい)|'
    rf'(?:どちら|どっち)かに決めなくて(?:も)?いい(?:と思(?:った|いました))?){_VOICE}')
_BRIEF_WISH = re.compile(r'(?:少し|ちょっと)だけでいい(?:から)?')


def _mixed_feelings(clauses: list[str]) -> bool:
    count = 0
    for i, words in enumerate(clauses):
        if count and (link := _LINK.match(words)):
            words = words[link.end():]
        # A trailing face is ignored for recognition only. The full field
        # still goes through the privacy and exact-text checks.
        words = _MOOD_END.sub('', words)
        if i == len(clauses) - 1:
            if count == 2 and _BOTH_FEELINGS.fullmatch(words):
                return True
            if count == 1 and clauses[0].endswith('たい') and _BRIEF_WISH.fullmatch(words):
                return True
        if _PAIRED.fullmatch(words):
            count += 2
            continue
        parts = _MOOD_LINK.split(words)
        for part in parts:
            phrase = _MOOD_END.sub('', part.strip())
            if not (_MOOD.fullmatch(phrase) or _DESIRE.fullmatch(phrase)):
                return False
        count += len(parts)
    return count >= 2 or (count == 1 and bool(_DESIRE.fullmatch(clauses[0])))


# A worry is a complete thought, regardless of whether the writer also
# expresses relief or anticipation. Keep 「無理をさせてないか心配」
# as a worry, never a statement about what somebody else experienced.
_RELIEF = re.compile(
    rf'{_MOOD_PREFIX}(?:楽しみ(?:だ|です)?|たのしみ|'
    r'(?:せっかく)?(?:頼めた|お願いできた|相談できた)|'
    r'(?:頼んで|お願いして|相談して)(?:よかった|良かった)(?:のかな[あぁ]?|のだろうか)|'
    r'(?:(?:頼めて|お願いできて|相談できて|(?:助け|手伝っ)てもら(?:えて|って))[、，,]?(?:少し|ちょっと)?)?'
    r'(?:(?:ほっ|ホッ)とした|安心した|よかった|良かった|助かった|ありがたかった))' + _VOICE)
_OTHER_COST = (
    rf'(?:(?:相手|{_RELATION})に)?(?:(?:負担|迷惑)(?:だった|(?:では|じゃ)なかった|にな(?:ってい?ない|らなかった))|'
    r'(?:(?:負担|迷惑)を?かけ|無理を?させ)(?:た|なかった|てい?ない|てしまった|ちゃった))')
_PERFORMANCE = (
    r'(?:(?:きれいに|綺麗に|うまく|上手に|上手く|最後まで|無事に|ちゃんと|自分の言葉で)[、，,]?){0,2}'
    r'(?:(?:録音|録画|撮影|演奏|発表|説明|準備)?できる|(?:写真が)?撮れる|(?:音が)?録れる|'
    r'話せる|歌える|弾ける|間に合う|行ける|頑張れる|がんばれる|(?:うまく|上手く|無事に)(?:いく|行く)|'
    r'(?:録音に|発表で|演奏で)?失敗しない)')
_WORRY = re.compile(
    rf'{_MOOD_PREFIX}(?:{_OTHER_COST}|{_PERFORMANCE})か(?:な[あぁ]?|もしれない|'
    r'(?:どうか)?[、，,]?(?:少し|ちょっと|すごく|とても)?'
    r'(?:(?:心配|不安)(?:だ|です|だった|でした)?|気にな(?:る|った|ってい?る)))' + _VOICE)


# A message may already have been sent while its arrival or a mistake
# is still hypothetical. Keep the conditional intact and require the
# following reaction, if any, to be independently complete.
_MESSAGE_WORRY = re.compile(
    r'(?:(?:もう|すぐ|さっき)?(?:(?:メール|資料|書類)を)?(?:転送|連絡|送信|提出)した(?:けど|のに)[、，,]?)?'
    r'(?:もし|先に|もう|すでに)?(?:(?:向こうの|先方の)?(?:上司|先輩|同僚|相手|担当者)(?:に|から))?'
    r'(?:(?:話|連絡|メール|返事|返信)が)?(?:伝わっ|届い|いっ|行っ|間違っ|遅れ|抜け)'
    r'(?:てい?|てい?なかっ)?たらどうしよう')
_CHECKING_MESSAGE = re.compile(
    r'(?:返信|返事|メール|通知)が(?:来る|届く)たびに[、，,]?(?:つい|何度も)?'
    r'(?:件名|スマホ|受信箱|画面)を(?:見|確認し)(?:てしまう|ちゃう|てしまった)')


def _written_worry(clauses: list[str]) -> bool:
    if 1 <= len(clauses) <= 2 and _MESSAGE_WORRY.fullmatch(clauses[0]):
        return len(clauses) == 1 or bool(
            _CHECKING_MESSAGE.fullmatch(clauses[1]) or _WAIT_REACTION.fullmatch(clauses[1]))
    # The concern can come before, between or after the other reactions.
    # Read conjunctions and written stops alike without editing either.
    found = False
    for i, words in enumerate(clauses):
        if i:
            words = re.sub(r'^(?:でも|だけど|けれども?|ただ)[、，,]?', '', words)
        for part in re.split(r'(?:だ?けど|だ?けれども?|な反面|のに)[、，,]?', words):
            if _WORRY.fullmatch(part):
                found = True
            elif not any(form.fullmatch(part) for form in (_RELIEF, _MOOD, _LOOK_AHEAD, _ANTICIPATION)):
                return False
    return found


# 「その分」 has a local referent only when a single, explicit change of
# plan and the use of the freed time are both present. Do not supply the
# change from the action field or promote a question to an event.
_CHANGE = re.compile(
    rf'{_TOPIC}(?:楽しみにしてい?た)?(?:{_TASK}|予定|約束)が'
    rf'(?:変わっ|なくなっ|(?:中止|休み|延期)になっ|早(?:く|めに)終わっ)([たて])[、，,]?(.*)')
_TIME_USED = re.compile(
    rf'(?:(?:でも|だけど)[、，,]?)?その分[、，,]?(?:家で)?(?:少し)?{_PACE}'
    rf'(?:(?:ゆっくり|のんびり)(?:できた|過ごせた)|休めた|寝られた|帰れた|本が読めた|'
    rf'準備ができた|{_TASK}が進んだ){_VOICE}')


def _recovered_time(clauses: list[str]) -> bool:
    parts = [part for words in clauses for part in _CONCESSION.split(words)]
    if len(parts) not in (2, 3) or not _TIME_USED.fullmatch(parts[-1]):
        return False
    change = _CHANGE.fullmatch(parts[0])
    if not change:
        return False
    if change[1] == 'て':
        return len(parts) == 2 and bool(_MOOD.fullmatch(change[2]))
    return not change[2] and (len(parts) == 2 or bool(_MOOD.fullmatch(parts[1])))


# Keep the date, the plan and the reaction together. A plan can be a
# noun phrase (明日は面接。), and an author's hesitation or change of
# mind is part of the work. None of these imply that an outing happened.
_DATE = r'(?:今日|明日|あした|明後日|あさって|週末|来週|来月|今度)'
_FUTURE = re.compile(
    rf'(?:(?:あー|いよいよ)[、，,]?)?(?:もうすぐ|{_DATE}(?:の{_DIARY_DAYPART})?'
    r'(?:から|こそ|は|も|に|[ぐく]らいは?|だけは)?)[、，,]?')
_OCCASION = rf'(?:{_VENUE}|{_TASK}|練習試合|演奏会|発表会|本番|(?:家族)?旅行|お?休み|休日|週末|早起き|テスト|約束)'
_OUTING = rf'(?:{_FOOD}|食事|ランチ|映画|買い物|旅行|お出かけ|散歩)'
_MEET = rf'(?:(?:{_RELATION}|友だち|兄|弟|姉|妹)(?:[とで](?:{_OUTING}(?:に行く)?|遊ぶ|出かける|会う|会える)|に会(?:う|える)))'
_UPCOMING = re.compile(
    r'(?:(?:また|久しぶりに|久々に|朝から|やっと|いよいよ)[、，,]?){0,2}'
    rf'(?:(?:初めての|久しぶりの|久々の)?{_OCCASION}(?:がある|があります)?|{_MEET}|'
    rf'(?:{_VENUE}に)?(?:行く|行かない|行こう)|(?:{_VENUE}を)?(?:休む|休まない|休もう))'
    rf'(?:予定|つもり|ことにした)?(?:だ|です|だった|か[あぁ]?)?{_VOICE}')
_LOOK_AHEAD = re.compile(
    r'(?:(?:また|きっと)?(?:(?:いい|良い)(?:一日|日)に(?:なる(?:といい)?|なりますように)|大丈夫|'
    r'(?:うまく|上手く)いく|(?:無理しないで|無理せずに?|落ち着いて)?(?:頑張|がんば)(?:ろう|るぞ?|りたい|らなきゃ))|'
    r'なんとかなる|(?:まだまだ)?やれる|やればできる|(?:また)?やろう|ぼちぼちいこう|'
    r'(?:早く)?寝よっと|何もしないで寝よう?|(?:たまには)?(?:のんびり|ゆっくり)しよう?)' + _VOICE)
_ANTICIPATION = re.compile(
    r'(?:今から|もう|まだ)?(?:少し|ちょっと|すごく)?(?:'
    r'(?:ドキドキ|どきどき|ワクワク|わくわく|緊張)(?:する|してい?る|してきた)?|気が重い|落ち着かない|'
    rf'(?:やっと)?(?:ゆっくり|のんびり)できる|{_NOUN}(?:だ|です)?)' + _VOICE)
_OCCASION_MOOD = re.compile(rf'{_OCCASION}[がはも]?[、，,]?{_ANTICIPATION.pattern}')
_REST_EARLY = re.compile(rf'{_TOPIC}{_PACE}(?:寝る|休む|寝よう|休もう)')
_EMPHASIS = re.compile(
    r'(?:早く|もう|また|やっと|あー[、，,]?){0,2}'
    r'(?:(?:帰り|休み|会い|寝|行き|眠)た[ー〜～]い|キツい|休みだ|疲れた|疲れすぎた)' + _VOICE)
_DECORATION = re.compile(r'(?:😮\u200d💨|[\U0001F600-\U0001F64F🥲🥹🥳🥰☺🎉💦]\ufe0f?){1,3}$')


# A wish describes neither an accomplished task nor an appointment.
# Match the writer's complete predicate, including its tense, before
# retaining the field. Do not infer a person from an unfamiliar noun.
_HOPE_TIME = (
    r'(?:(?:次|今度|明日|あした|今夜|今日|来週)(?:こそ|は|も)?|(?:また)?いつか|'
    r'(?:寝て|朝)起きたら)[、，,]?')
_HOPE_VERB = (
    rf'(?:(?:(?:{_RELATION}|友だち)に)?会え|'
    r'帰れ|休め|起きられ|寝られ|眠れ|でき|行け|話せ|笑え|頑張れ|がんばれ|過ごせ|'
    r'晴れ|自分を好きになれ)')
_HOPE = re.compile(
    rf'(?:{_HOPE_TIME})?{_PACE}(?:もっと|笑って|最後まで|無事に|ぐっすり|穏やかに|うまく|上手く)?'
    rf'(?:{_HOPE_VERB}(?:ると(?:いい|良い)|たらいい|ますように)|'
    r'(?:うまく|上手く)い(?:くといい|きますように)|終わりますように|'
    r'(?:いい|良い)ことが?あるといい|(?:忘れ|元気になっ)てい?るといい|'
    r'(?:ありがとう(?:って|と))?(?:言い|伝え)たい|(?:話し|会い)たい)' + _VOICE)
_EARLIER = re.compile(
    rf'{_TOPIC}{_PACE}(?:休めなかった|眠れなかった|うまくいかなかった|失敗した|'
    rf'言えなかった|伝えられなかった|話せなかった){_VOICE}')


def _plan_comment(words: str) -> bool:
    from piece_v2_submitted_note import _written_reactions

    # A plan, a worry and a resolve can all be in the same field. Check
    # every clause, including the part after だけど, without selecting
    # just the last thought or asserting that the worry came true.
    if _written_worry([words]):
        return True
    return all(part and (any(form.fullmatch(part) for form in (
        _ANTICIPATION, _LOOK_AHEAD, _MOOD, _PAIRED, _ENTRY, _WORRY, _REST_RESPONSE, _HOPE, _EARLIER,
    )) or _written_reactions((part,))) for part in _CONCESSION.split(words))


def _plans_and_reactions(clauses: list[str]) -> bool:
    if not any(_FUTURE.search(c) or _OCCASION_MOOD.fullmatch(c) or _HOPE.fullmatch(c) or _LOOK_AHEAD.fullmatch(c)
               or _DECORATION.search(c) or _EMPHASIS.fullmatch(c) for c in clauses):
        return False
    dated = expressive = False
    for i, phrase in enumerate(clauses):
        # Only disregard a final pictograph in recognition. The submitted
        # field, including all marks, must pass the normal detectors intact.
        words = _DECORATION.sub('', phrase)
        expressive |= words != phrase
        if i and (link := _LINK.match(words)):
            words = words[link.end():].removeprefix('やっぱり').lstrip('、，,')
        if not words:
            return False
        if len(clauses) > 1 and re.fullmatch(rf'いよいよ[、，,]?{_DATE}', words):
            dated = True
            continue
        if not i and len(clauses) == 2 and words in ('今度こそ', '次こそ') and _HOPE.fullmatch(clauses[1]):
            dated = True
            continue
        if _HOPE.fullmatch(words) or _LOOK_AHEAD.fullmatch(words):
            expressive = True
            continue
        if when := _FUTURE.match(words):
            words = words[when.end():]
            dated = True
            if (i == 1 and len(clauses) == 2 and _REST_EARLY.fullmatch(clauses[0])
                    and words.endswith('だし') and _UPCOMING.fullmatch(words[:-2])):
                continue
            if words.startswith('の') and (topic := re.fullmatch(rf'の{_OCCASION}が(.+)', words)):
                words = topic[1]
            if not words:
                return False
        if _OCCASION_MOOD.fullmatch(words):
            expressive = True
            continue
        if dated and (_UPCOMING.fullmatch(words) or _UNCERTAIN.fullmatch(words)):
            continue
        if _EMPHASIS.fullmatch(words):
            expressive = True
            continue
        if i == 0 and words == '休みが終わる':
            continue
        if i and i == len(clauses) - 1 and (
                (dated and (words in ('あと少し', 'あとちょっと') or _ASIDE.fullmatch(words)))
                or (_LOOK_AHEAD.fullmatch(clauses[i - 1]) and words in ('たぶん', '多分'))):
            continue
        if not _plan_comment(words):
            return False
    return dated or expressive


# The writer can explain an intention before or after stating it. Require
# a complete reason and a separate, complete response in the thought itself.
# Do not turn an intention into an action, or infer causality across a stop.
_REST_CONTEXT = rf'(?:{_DIARY_SELF}[はも][、，,]?)?{_TOPIC}(?:少し|あまり|あんまり|なかなか)?{_PACE}'
_REST_NOUN = rf'(?:寝不足|{_TASK}|学校|試験|面接|休み|休日)'
_REST_FACT = (
    r'(?:(?:(?:朝|明日|あした)が?)?早い|(?:寝|眠)れなかった|寝られなかった|夜(?:更|ふ)かしした|'
    rf'(?:疲|つか)れた|(?:疲れ|頑張り|がんばり|働き|動き)すぎた|眠い|ねむい|しんどい|(?:{_TASK}が)?忙しかった|'
    rf'(?:{_TASK}が?)?(?:終わった|済んだ))')
_REST_REASON = re.compile(
    rf'{_REST_CONTEXT}(?:{_REST_NOUN}(?:だから|だし|なので|で)|{_REST_FACT}(?:から|ので|し|けど|のに)|'
    rf'(?:{_TASK}が)?忙しくて|眠くて|疲れて|疲れすぎて)')
_REST_BACKGROUND = re.compile(rf'{_REST_CONTEXT}(?:{_REST_NOUN}(?:だ|だった)?|{_REST_FACT}){_VOICE}')
_REST_RESPONSE = re.compile(
    rf'{_REST_CONTEXT}(?:眠い|ねむい|しんどい|つらい|へとへと|くたくた|疲れた|'
    r'(?:寝|ね)(?:る|よう?|たい|なきゃ|ないと)|帰(?:る|ろう|りたい)|休(?:む|もう|みたい)|'
    r'(?:休め|寝られ|帰れ|眠れ)(?:る|そう|ない|なかった|なくて[、，,]?(?:つらい|辛い|しんどい))|'
    r'ここまで(?:にしよう?)?|(?:何も|なにも)(?:したくない|できなかった)|やる気が出ない|'
    r'(?:ゆっくり|のんびり)(?:しよう?|したい|過ごしたい|できる|できそう|できなかった)|夜(?:更|ふ)かし(?:する|しよう?))' + _VOICE)


def _rest_and_reason(clauses: list[str]) -> bool:
    if len(clauses) > 1 and _DIARY_SIGN_OFF.fullmatch(clauses[-1]):
        clauses = clauses[:-1]
    if len(clauses) == 1:
        reason = _REST_REASON.match(clauses[0])
        return bool(reason and _REST_RESPONSE.fullmatch(re.sub(r'^[、，,]? *', '', clauses[0][reason.end():])))
    if len(clauses) != 2:
        return False
    first, second = clauses
    if _REST_REASON.fullmatch(second):
        return second.endswith(('から', 'ので')) and bool(_REST_RESPONSE.fullmatch(first))
    return bool(_REST_BACKGROUND.fullmatch(first)
                and _REST_RESPONSE.fullmatch(re.sub(r'^だから[、，,]?', '', second)))


# A sensory observation and a reaction can each end with a stop. Do not
# require the writer to make a causal claim ("雨だから落ち着く") or to
# turn a caption into a sentence. Each subject must be recognizable.
_SENSE = r'(?:気持ちいい|心地[よい]い|好き|静か|きれい|綺麗|美しい|青い|明るい|暗い|まぶしい|眩しい)'
_TEMPERATURE = r'(?:暑|あつ|寒|さむ|涼し|暖か|温か|あたたか|あったか|冷た|熱)(?:い|かった)'
_VIEW = r'(?:外|風|空|月|星|虹|夕焼け|朝焼け|景色|空気|雨音|雨の音)'
_PARTICLE = r'(?:[がはも]|って)?[、，,]?'
_RAIN = (
    rf'(?:雨|雪){_PARTICLE}(?:もう|まだ)?(?:'
    r'(?:降|積も)(?:る|った|ってい?る|ってきた|りそう|らない|ってほしい)|'
    r'(?:や|止)(?:む|んだ|まない|みそう))(?:といい)?')
_BLOOM = rf'(?:桜|花){_PARTICLE}(?:もう|まだ)?(?:満開|咲(?:いた|いてい?る|き始めた)|散(?:った|り始めた))'
_SCENE = re.compile(
    rf'{_MOOD_PREFIX}(?:(?:(?:外|風|空気)[はがも]?)?(?:{_TEMPERATURE}|ぽかぽか)|'
    rf'(?:雨上がりの|朝の|夜の|今日の|きれいな|綺麗な|静かな){_VIEW}|'
    rf'(?:(?:朝|夜|今日)の)?{_VIEW}(?:[がはも]?{_SENSE}|を(?:(?:聞|聴)い|見)(?:た|てい?る))|'
    rf'(?:月|星|虹|夕焼け|朝焼け){_PARTICLE}見(?:え|られ)(?:る|た|なかった)|'
    rf'{_RAIN}|{_BLOOM}|晴れ(?:た|る(?:といい)?|てい?る|そう|てほしい)|'
    r'(?:もうすぐ)?(?:春|夏|秋|冬|梅雨明け|梅雨)(?:なの)?|(?:今日の|明日の)?天気は?どう|'
    r'(?:いい|良い)天気|天気が?いい|すごい雨|晴れ|雨|雪|曇り|快晴|虹|(?:洗濯|散歩|お出かけ)日和)'
    r'(?:だ|です|だった|か[あぁ]?)?' + _VOICE)
_TASTE = r'(?:おいしい|美味しい|おいしかった|美味しかった)'
_SNACK = rf'(?:{_DIARY_DRINK}|{_DIARY_MEAL}|水|牛乳|飲み物|アイス)'
_ROUTINE = r'(?:朝|夜|お?風呂上がり|仕事終わり|寝る前|一人|ひとり|自分)の'
_BREAK = re.compile(
    rf'{_MOOD_PREFIX}(?:{_ROUTINE})?(?:(?:{_TEMPERATURE}|{_TASTE})?{_SNACK}(?:と{_SNACK})?|{_TEMPERATURE}もの)'
    rf'(?:[がはも]?{_TASTE}|[がを]?(?:飲み|食べ)たい|{_PARTICLE}(?:好き|最高)(?:だ)?)?{_VOICE}')
# A meal question is itself a complete thought. Require a named meal for
# 「どうしよう」 and keep the question just as written, without answering it.
_MEAL_TOPIC = rf'(?:(?:今日|明日|今夜)の)?(?:{_DIARY_MEAL_TIME}|夜ごはん|夜ご飯|お昼|お?弁当|おやつ){_PARTICLE}'
_MENU = re.compile(
    rf'{_MOOD_PREFIX}(?:今晩[はも]?)?(?:'
    rf'{_MEAL_TOPIC}(?:どう|何に)しよ[うっ]?|'
    rf'(?:{_MEAL_TOPIC})?(?:何を?(?:食べよ|作ろ|飲も)[うっ]?|何が?食べたい|'
    rf'(?:(?:{_TEMPERATURE})?{_SNACK}|何か(?:甘いもの)?)(?:(?:を|でも)?(?:食べよ[うっ]?|飲も[うっ]?|食べたい)|にしよ[うっ]?)))'
    rf'{_VOICE}')
_HUNGER = r'お(?:腹|なか)が?(?:すいた|空いた|へった|減った)'
_UMBRELLA = r'傘[がを]?(?:いらない|いる|持っていこう)'
_AWARENESS = re.compile(
    rf'{_MOOD_PREFIX}(?:(?:雨(?:上がり|の後)?の匂い|雨の音|{_DIARY_DRINK}の香り)'
    rf'(?:{_PARTICLE}(?:好き|落ち着く)(?:だ)?)?|'
    rf'{_UMBRELLA}|{_HUNGER}|'
    r'もう(?:お昼|夜)|(?:一日|時間が経つの)(?:が|って)?早(?:い|すぎる))' + _VOICE)
# Only a modifier in this same thought can identify 「この時間」.
_MY_TIME = re.compile(
    rf'{_MOOD_PREFIX}(?:{_ROUTINE}(?:(?:この|静かな|ひとり)?時間|読書){_PARTICLE}'
    rf'(?:やっぱり)?(?:好き|大事|落ち着く)(?:だ)?|もうこんな時間(?:か[あぁ]?)?){_VOICE}')
_RESPONSE = re.compile(
    rf'{_MOOD_PREFIX}(?:{_SENSE}|{_TASTE}|(?:きれい|綺麗|好き)だ|静かでいい|(?:気持ちが)?落ち着く|ほっとする|幸せ|最高|いい気分|気分[がは]いい|'
    r'(?:散歩に行|歩)(?:こう|きたい|きたかった)|外に出(?:たい|たくない|よう)|写真を?撮(?:りたい|ろう)|'
    r'(?:散歩|洗濯)(?:しよう|したい|したかった)|大丈夫|かわいい|早い|'
    r'(?:家で)?(?:のんびり|ゆっくり)(?:しよう|したい))' + _VOICE)
# Ignore these only for clause recognition. The saved blocks still contain
# the original emoji, variation selectors, question marks and pauses.
_SCENE_MARKS = re.compile(r'(?:[☀☔🌈❄🌸🍙⛄✨🌙☕🍵🥵🥶]\ufe0f?){1,3}$')
_EXCLAMATION = r'(?:わ[あぁー]{1,5}|うわ[あぁー]{0,5})'
_IMPRESSION = rf'(?:きれい|綺麗|素敵|かわいい|可愛い|すごい)(?:だ)?{_VOICE}'
_STAY = re.compile(rf'{_MOOD_PREFIX}(?:しばらく|もう少し)?ここにいたい{_VOICE}')
_CONTENT = re.compile(rf'これだけで(?:幸せ|満足|十分|嬉しい|うれしい){_VOICE}')


# Only recognize a reason the writer supplied. A separate question, a
# missing consequence or an unrecognized subject cannot supply a premise.
_REASON = re.compile(
    rf'{_MOOD_PREFIX}(?:{_RAIN}|{_TEMPERATURE}|{_HUNGER}|晴れ(?:た|そう|てい?る)|'
    r'(?:雨|雪|お昼|夜|晴れ)(?:だ)?)')


def _because(clauses: list[str], questions: set[int]) -> bool:
    if len(clauses) == 1:
        reason, _, reaction = clauses[0].rpartition('から')
    elif len(clauses) == 2 and 0 not in questions and clauses[1].startswith('だから'):
        reason, reaction = clauses[0], clauses[1][3:]
    else:
        return False
    if reason.endswith('そうだ'):
        reason = reason[:-1]
    if not reaction or not _REASON.fullmatch(reason):
        return False
    words = re.sub(r'^[、，,]? *', '', reaction)
    return bool(_MENU.fullmatch(words) or _RESPONSE.fullmatch(words) or re.fullmatch(_UMBRELLA + _VOICE, words))


# A reflection on the present moment can stand on its own. This path
# only preserves the single saved thought verbatim. It cannot select a
# sentence from a longer passage, or resolve the reference from an action.
_PRESENT = re.compile(
    r'(?:(?:今の|いまの|この)(?:時間|ひととき|瞬間)(?:が|も|って|、)?(?:好き|大好き|幸せ|落ち着く)(?:だ|です)?'
    r'|(?:こんな|こういう)(?:日|時間|とき)も(?:あって(?:も)?)?(?:いい|良い)(?:です)?)' + _VOICE)


def _surroundings(clauses: list[str], questions: set[int]) -> bool:
    if len(clauses) == 1 and _PRESENT.fullmatch(clauses[0]):
        return True
    if _because(clauses, questions):
        return True
    if len(clauses) == 1 and re.fullmatch(rf'{_EXCLAMATION}[、，,]{_IMPRESSION}', clauses[0]):
        return True
    if (len(clauses) == 2 and re.fullmatch(_EXCLAMATION, clauses[0])
            and re.fullmatch(_IMPRESSION, clauses[1])):
        return True
    scene = snack = seen = False
    for i, phrase in enumerate(clauses):
        words = _SCENE_MARKS.sub('', _DECORATION.sub('', phrase))
        if i:
            words = re.sub(r'^(?:でも|だけど|けれども?)[、，,]?', '', words)
        if i == len(clauses) - 1 and i and i - 1 not in questions:
            if (scene and _STAY.fullmatch(words)) or (snack and _CONTENT.fullmatch(words)):
                return True
        scene = bool(_DIARY_WEATHER.fullmatch(words) or _SCENE.fullmatch(words))
        snack = bool(_BREAK.fullmatch(words))
        if scene or snack or _MENU.fullmatch(words) or _AWARENESS.fullmatch(words) or _MY_TIME.fullmatch(words):
            seen = True
        elif not (_RESPONSE.fullmatch(words) or _plan_comment(words)):
            return False
    return seen


_SHORT_THOUGHT = re.compile(
    rf'{_TOPIC}{_PACE}(?:(?:ひと|一)休みしよう?|(?:もう少し|ちょっと)だけ休もう?|'
    r'(?:話せ|会え|言え|聞け|眠れ|休め)て(?:よかった|良かった)|'
    r'やることが?多い|いつもありがとう(?:ございます)?)' + _VOICE)


# These questions are already a whole thought. A stop or question mark
# changes the writer's tone, not whether there is a decision to make.
_LEISURE = r'(?:(?:今日|明日|あした|週末|今度|休日|お?休みの日|久しぶり)(?:は|も|に|の(?=服|靴))?[、，,]?|' + _TOPIC + r')'
_EVERYDAY_CHOICE = re.compile(
    rf'{_LEISURE}{_PACE}(?:何を?(?:着よう|履こう|(?:着|履い)て(?:行|い)こう)|'
    r'(?:どの|どんな)(?:服|靴)にしよう|(?:服|靴)[、，,]?どうしよう|'
    r'どこ(?:へ|に)?(?:行|い)こう|何を?しよう|(?:散歩|買い物)(?:しよう|に(?:行|い)こう))' + _VOICE)
_LATER = re.compile(r'(?:明日のことは明日|あしたのことはあした)考えよう' + _VOICE)


# When only a final mark distinguishes two saved notes, use the same
# closed predicate recognizers for both. Keep the mark on the source
# throughout the safety checks, evidence binding and rendering.
_SPOKEN_END = re.compile(rf'(?<=[おこごそとのぼもろよ])っ?(?={_VOICE}\Z)')


def _standalone_choice(words: str) -> bool:
    # Spoken volition can omit う or replace it with a pause. Apply
    # spelling equivalences only to the matching view. A bare suffix
    # never licenses a novel speaker, subject or arbitrary object.
    forms = (_EVERYDAY_CHOICE, _MENU)
    reading = words.replace('なに', '何')
    return any(rule.fullmatch(view) for view in (reading, _SPOKEN_END.sub('う', reading, count=1))
               for rule in forms)


_MESSAGE = r'(?:返事|返信|連絡|メール|メッセージ)'
_WAIT_SPAN = r'(?:(?:[0-9０-９]{1,3}|[一二三四五六七八九十]{1,3})(?:分|時間|日)(?:半|くらい|も)?|一日中)'
_EXCHANGE = re.compile(
    rf'{_TOPIC}(?:{_WAIT_SPAN}|さっき|いつ)?[、，,]?{_PACE}'
    rf'(?:(?:{_RELATION}|友だち)から)?{_MESSAGE}(?:'
    r'[がはも]?(?:(?:まだ)?(?:来ない|来なかった|ない|なかった|遅い|来た|来る|届いた|届かない)|まだ)'
    r'(?:のかな|かな|といい|まで落ち着かない)?|'
    r'が来(?:なくて|て)[、，,]?(?:不安|心配|嬉しい|うれしかった|ほっとした)|'
    r'(?:を?待(?:ち|ってい?[るた])|を?送った|した))' + _VOICE)
_WAIT_REACTION = re.compile(
    rf'{_TOPIC}{_PACE}(?:{_WAIT_SPAN}待った|(?:明日まで)?待(?:つ|とう|ってみ(?:る|よう))|'
    r'(?:ソワソワ|そわそわ)(?:する|した|してい?[るた])?|心配にな(?:る|った)|気になる|何かあったのかな|'
    r'(?:何度も|何回も|つい)?スマホを?見(?:てしまう|ちゃう|てしまった)|'
    r'(?:ちゃんと)?届いたかな|後悔してい?る|既読になった|前よりは?落ち着いて待てた|'
    r'まだ読んでないだけかも|落ち着かない|よかった|心配だ)' + _VOICE)
_REPHRASED_FEELING = re.compile(r'(?:いや|ううん|というか|むしろ)[、，,]?(?P<feeling>.+?)だけ(?:かも(?:しれない)?|だったかも)')


def _paired_daily_words(clauses):
    # Keep every clause, including both halves of a self-correction.
    # No free text around the turn or the exchange can inherit admission.
    if not 2 <= len(clauses) <= 3:
        return False
    if len(clauses) == 2:
        a, b = clauses
        if a == 'どうしよう' and re.fullmatch(r'(?:まだ)?迷(?:う|ってい?る)' + _VOICE, b):
            return True
        if re.fullmatch(_HUNGER + _VOICE, a) and _MENU.fullmatch(b):
            return True
        if _EVERYDAY_CHOICE.fullmatch(a) and re.fullmatch(r'やっぱり[、，,]?やめ(?:た|よう)' + _VOICE, b):
            return True
        correction = re.match(r'(?:というより|いや|ううん|というか)[、，,]?', b)
        if correction and _MOOD.fullmatch(a) and _MOOD.fullmatch(b[correction.end():]):
            return True
        if change := _REPHRASED_FEELING.fullmatch(b):
            feeling = change['feeling']
            if _plan_comment(a) and (_MOOD.fullmatch(feeling) or re.fullmatch(
                    _MOOD_PREFIX + r'(?:(?:疲|つか)れ(?:た|てい?る)|だるい|眠い|ねむい)', feeling)):
                return True
        if link := _LINK.match(b):
            b = b[link.end():]
        if ((_SHORT_THOUGHT.fullmatch(a) and _plan_comment(b))
                or (_plan_comment(a) and _SHORT_THOUGHT.fullmatch(b))):
            return True
    message = False
    for i, words in enumerate(clauses):
        if i and (link := _LINK.match(words)):
            words = words[link.end():]
        if _EXCHANGE.fullmatch(words):
            message = True
        elif not (_WAIT_REACTION.fullmatch(words) or _plan_comment(words)):
            return False
    return message


def paired_daily_lines(lines: tuple[str, ...]) -> bool:
    # Read separators without modifying the original text or its layout.
    # Only whole, independently recognized clauses can share this path.
    parts = [part.strip() for line in lines
             for part in re.split(r'[。！？!?　]+', line) if part.strip()]
    return _paired_daily_words(parts)


# A reservation about reaching out and a finished household task both
# carry their own context. Keep the entire thought, including hesitations,
# intensifiers and durations. Never fill the subject from the event field.
_PAUSE = r'[、，,]?'
_REACH_OUT = (
    r'(?:(?:個人的に|直接|こちらから|こっちから|自分から|わざわざ|私から|今さら|今更|勝手に){0,2}'
    r'(?:連絡を?(?:取る|とる|する|入れる)|電話を?(?:する|かける)|メッセージを?送る|声を?かける))')
_CONTACT_RESERVATION = re.compile(
    rf'(?:少し|少しだけ|ちょっと|ちょっぴり|すごく|とても|かなり)?(?:心配|不安|気になる)'
    rf'(?:な?ん)?(?:だ|や)?(?:けど|けれども?|のに){_PAUSE}'
    rf'(?:{_REACH_OUT}(?:程|ほど|まで){_PAUSE})?'
    rf'(?:踏み込ま|立ち入ら|深入りし|干渉し|連絡し|口を出さ|関わら)(?:ない|ん)'
    rf'(?:方|ほう)が(?:良い|いい|ええ)(?:の)?(?:かも|かな|かなあ|かも知れない|かもしれない)?'
    rf'(?:(?:って|と)?思(?:う|っている|ってる))?(?:から|ので|し){_PAUSE}'
    rf'(?:何も|なにも|何にも)?(?:出来|でき|言え|動け)(?:なくて|ずに?|ないのが){_PAUSE}'
    rf'(?:もどかしい|歯がゆい|歯痒い|つらい|辛い|悔しい|くやしい){_VOICE}')
# Only objects with a household reading. A broad <noun> + も pattern
# would also admit people's names and unrelated third-party accounts.
_FIXTURE = (r'(?:エプロン|ドア|扉|とびら|窓|網戸|あみど|窓ガラス|カバー|カーテン|シーツ|'
            r'換気扇|フィルター|棚|ふた|蓋|排水口|浴槽|バスタブ|浴室|風呂場|お風呂|風呂|'
            r'キッチン|台所|フライパン|鍋|食器|椅子|床|壁|タイル|洗面台|玄関|ベランダ|マット)')
_CLEANED = re.compile(
    rf'(?:今日(?:は|も)?|朝から|やっと|ようやく)?(?:{_FIXTURE}(?:も|と|、)){{0,4}}{_FIXTURE}(?:も|を|まで)?'
    rf'(?:(?:取り)?(?:外して|はずして|出して|どけて){_PAUSE})?(?:全部|すべて|まとめて|一気に|きれいに|綺麗に)?'
    rf'(?:丸洗い|水洗い|掃除|大掃除|洗濯|片[付づ]け)(?:が?(?:でき|出来)|し|し終え|を終え)て{_PAUSE}'
    rf'(?:すごく|とても|めっちゃ)?(?:スッキリ|すっきり|さっぱり|サッパリ)(?:した|しました)?{_VOICE}')
_SATISFACTION = re.compile(
    rf'(?:達成感|充実感)(?:が|は)?(?:すごい|凄い|えぐい|半端ない|ある|あった|でいっぱい){_VOICE}')
_ELAPSED = re.compile(
    rf'(?:意外と|意外に|思ったより(?:も)?|結局|全部で|たった)?{_PAUSE}'
    rf'(?:[0-9０-９一二三四五六七八九十]{{1,2}}時間(?:半|[0-9０-９]{{1,2}}分)?|'
    rf'[0-9０-９一二三四五六七八九十]{{1,3}}分|半日)(?:弱|強)?(?:くらい|ぐらい|ほど)?で'
    rf'(?:終わった|終わりました|片付いた|済んだ|できた|出来た){_VOICE}')


_FAMILIAR_ROLE = re.compile(r'やっぱ(?:り)?[、,]?(?:友達|友人|友だち|親友|家族|仲間|兄弟|姉妹|いとこ|知人|ある人)')
_SHARED_TIME = re.compile(
    rf'(?:時間を?忘れて{_PAUSE})?(?:ずっと|いつまでも)?(?:一緒|いっしょ)に(?:いられる|おれる|いれる)'
    rf'(?:し|から){_PAUSE}(?:ずっと|いつまでも|何時間でも)?(?:喋れる|しゃべれる|話せる){_VOICE}')
_DELIGHT = re.compile(r'(?:楽し|嬉し|うれし)すぎ(?:る|た)?' + _VOICE)


def _personal_report(clauses):
    if len(clauses) == 1:
        return bool(_CONTACT_RESERVATION.fullmatch(clauses[0]) or _CLEANED.fullmatch(clauses[0]))
    # An explicit relationship can stand alone between two reactions.
    # Do not use the activity to guess a name or replace one with a role.
    if (len(clauses) in (3, 4) and _DELIGHT.fullmatch(clauses[0])
            and _FAMILIAR_ROLE.fullmatch(clauses[1]) and _SHARED_TIME.fullmatch(clauses[2])):
        return len(clauses) == 3 or bool(_DELIGHT.fullmatch(clauses[3]))
    if len(clauses) not in (2, 3) or not _CLEANED.fullmatch(clauses[0]):
        return False
    if len(clauses) == 2:
        return bool(_SATISFACTION.fullmatch(clauses[1]) or _ELAPSED.fullmatch(clauses[1]))
    return bool(_SATISFACTION.fullmatch(clauses[1]) and _ELAPSED.fullmatch(clauses[2]))


def retain_daily_sequence(source, lines: tuple[str, ...]) -> bool:
    """Keep pauses, negation and uncertainty in place. Never admit a fragment."""
    clauses = []
    questions = set()
    repeated_stop = False
    for line in lines:
        at = 0
        while at < len(line):
            match = _CLAUSE.match(line, at)
            if not match:
                return False
            repeated_stop |= len(match[2]) > 1
            if '?' in match[2] or '？' in match[2]:
                questions.add(len(clauses))
            clauses.append(match[1].strip())
            at = match.end()
    if not questions and _personal_report(clauses):
        return True
    if len(clauses) == 1 and (_EVERYDAY_CHOICE.fullmatch(clauses[0]) or _LATER.fullmatch(clauses[0])):
        return True
    if (len(clauses) == 1 and not repeated_stop and source.original_text == lines[0]
            and lines[0][:-1] == clauses[0] and _standalone_choice(clauses[0])):
        from piece_v2_submitted_note import _clear
        return _clear(clauses[0])
    if _paired_daily_words(clauses):
        return True
    mixed = _mixed_feelings(clauses)
    plans = not mixed and _plans_and_reactions(clauses)
    # Repeated stops in a saved thought are the author's emphasis. Read
    # every clause independently, without deleting any punctuation or
    # changing the sentence limit. This never applies to model output.
    surroundings = _surroundings(clauses, questions)
    # A single thought can stand on its own with any final punctuation.
    # For multiple clauses, keep the existing checks on their relationship.
    brief = len(clauses) == 1 and bool(_SHORT_THOUGHT.fullmatch(clauses[0]))
    standalone = brief or (len(clauses) == 1 and _plan_comment(clauses[0]))
    whole = mixed or plans or surroundings or standalone or (repeated_stop and all(map(_plan_comment, clauses)))
    worry = _written_worry(clauses)
    own = len(clauses) == 1 and _TAKE_BACK.fullmatch(clauses[0])
    aside = False
    if len(clauses) == 1 and not questions:
        from piece_v2_submitted_note import _SAYING
        aside = _REFLECTIVE_ASIDE.fullmatch(clauses[0]) or _SAYING.fullmatch(clauses[0])
    complete = whole or worry or (not questions and (aside or bool(own and own[1]) or _rest_and_reason(clauses)))
    if not clauses or (not complete and len(clauses) == 1 and not (
            re.search(r'[、，,]', clauses[0]) or re.search(_STEP, clauses[0]) or _CONCESSION.search(clauses[0]))):
        return False
    reflection = _local_reflection(clauses, questions) or (not questions and _recovered_time(clauses))
    if not reflection and not complete and not all(
            _read(words, previous=clauses[i - 1] if i else None, last=i == len(clauses) - 1)
            for i, words in enumerate(clauses)):
        return False
    # A familiar ending must not replace an existing expression plan, open
    # an unresolved reference or give a model candidate a second attempt.
    if saved_original_literal_piece(source) is not None:
        return False
    # A final exclamation can make the verbatim short-memo check accept
    # a wish, worry or impression without an expression plan. Keep only
    # the identical layout and defer to any plan that compiles below.
    short = saved_original_short_memo_piece(source, verbatim_blocks=lines)
    if short is not None:
        same_worry = worry and len(lines) == 2
        same_hope = plans and len(clauses) > 1 and lines[-1].endswith(('！', '!')) and _HOPE.fullmatch(clauses[-1])
        same_impression = (len(clauses) == 2 and lines[-1].endswith(('！', '!'))
                           and _SCENE.fullmatch(clauses[0]) and re.fullmatch(_SENSE + _VOICE, clauses[1]))
        # Defer a conditional wish or prayer to its existing short plan.
        # Do not treat a direct desire such as 会いたい as conditional.
        wish = standalone and _HOPE.fullmatch(clauses[0]) and re.search(
            r'と(?:いい|良い)|たらいい|ますように', clauses[0])
        same_thought = brief or (standalone and not wish and lines[-1].endswith(('！', '!')))
        if short.body_blocks != lines or not (same_thought or same_worry or same_hope or same_impression):
            return False
    try:
        meaning = build_piece_source_meaning(source, expected_owner_id=source.owner_id,
            expected_saved_input_id=source.saved_input_id, expected_source_version=source.source_version)
        compile_piece_artifact_plan(meaning)
    except PieceContractError as error:
        # In 「悲しい。それでも頑張りたい。」 the preceding feeling
        # anchors それでも. The first clause cannot borrow that context.
        contrast = mixed and any(words.startswith('それでも') for words in clauses[1:])
        local = surroundings and (_STAY.fullmatch(clauses[-1]) or _CONTENT.fullmatch(clauses[-1])
                                  or (len(clauses) == 1 and _PRESENT.fullmatch(clauses[0]))
                                  or (len(clauses) == 1 and 'この時間' in clauses[0] and _MY_TIME.fullmatch(clauses[0])))
        return (error.detail == 'expression_meaning_not_admitted'
                or (repeated_stop and (whole or reflection) and error.detail == 'complete_sentence_required')
                or ((reflection or contrast or local) and error.detail == 'unresolved_reference'))
    # A complete one-line reaction can also have an editorial plan.
    # Keep the entire saved question or exclamation verbatim even when
    # the configured model would otherwise be called to rewrite it.
    return brief and lines[-1].endswith(('？', '?', '！', '!'))
