"""A question can disambiguate an answer. Only the owner's words are evidence."""
from collections import Counter, defaultdict
import hashlib
import re

from .acceptance_reasons import DUTY, PERSONAL_REASON
from .deferred_replies import _FINAL, _WAIT
from .if_choice_commitments import _YEN
from .ordinary_choice_evidence import _INVITATION_SCHEDULE, _PLAN_CHANGE, _REPLY_STATE, _SELF_REFERENCE
from .paired_requests import (
    PERIOD_REASON, _PERIOD, _REASON, _REPLY, _SINGLE, _TASK, _known_reason, read_request_group, read_requesters, request_reason,
    time_reply,
)

_PERSONAL_REPLY = re.compile(rf'{_SELF_REFERENCE}は、?(?P<task>{_TASK})(?:を|は)(?P<reply>{_REPLY})')
_UNBOUND_TASK = re.compile(r'(?:仮定|仮想|架空|訂正|例文|前者|後者|両方|片方)')
_BACKGROUND = re.compile(
    r'(?:(?:今日|昨日|その日)は、?)?(?:少し|とても|ちょっと)?'
    r'(?:緊張した|迷った|不安だった|安心した|ほっとした|予定(?:表)?を確認した|日程を確認した)。?')


_AMOUNT = r'(?:[1-9１-９][0-9０-９]?|[一二三四五六七八九]|[二三四五六七八九]?十[一二三四五六七八九]?)'
_DAY_HOURS = re.compile(r'(?:[1-9１-９]|[1１][0-9０-９]|[2２][0-4０-４]|[一二三四五六七八九]|十[一二三四五六七八九]?|二十[一二三四]?)')
_NUMBER_WIDTH = str.maketrans('０１２３４５６７８９', '0123456789')
# Retain the speaker's amount and qualifier verbatim. Neither the question
# nor an unqualified number supplies the currency or an actual purchase.
_YEN_LIMIT = re.compile(rf'(?:{_YEN}|零円)(?:くらい|ぐらい)?(?:まで|以内)?')
_BUDGET_TOPICS = {
    'repair': ('長く使った道具を直すか迷ったとき', '修理代として出せそうな金額の目安'),
    'shopping': ('予定外の買い物を考えたとき', 'もともとの予算に上乗せできそうな金額の目安'),
    'thanks': ('助けてもらった相手にお礼をしたいとき', 'お礼の品に無理なく使えそうな金額の目安'),
    'shared_cost': ('何人かで費用を分けて払うとき', '自分が多めに払う場合に納得できる金額の上限'),
}
_HOUR_12 = r'(?:[1-9]|1[0-2]|[一二三四五六七八九]|十[一二]?)'
_HOUR_24 = r'(?:[01]?[0-9]|2[0-3]|[零一二三四五六七八九]|十[一二三四五六七八九]?|二十[一二三]?)'
_MINUTE = r'(?:[0-5]?[0-9]|[零一二三四五六七八九]|[二三四五]?十[一二三四五六七八九]?)'
_BEDTIME = re.compile(
    rf'(?:(?:{_HOUR_24}|(?:午前|午後|夜の?){_HOUR_12})時(?:半|{_MINUTE}分)?'
    r'|(?:[01]?[0-9]|2[0-3])[:：][0-5][0-9])(?:ごろ|頃|くらい|ぐらい)?(?:まで)?')
_APPROX = r'(?:くらい|ぐらい|ほど|程度)?(?:まで)?'
_RANGE = rf'(?:(?P<low>{_AMOUNT})[〜～~、])?(?P<high>{_AMOUNT})'
_FAVOR_LIMIT = re.compile(
    r'(?:自分の|先に入れた|今ある)?予定を(?:変え|動かさ)ずに済む範囲'
    r'|(?:(?:自分の|先に入れた|今ある)?予定|先約)と重ならない範囲')
_TIME_LIMIT = re.compile(_RANGE + rf'(?:分|(?P<hours>時間)(?:(?P<half>半)|(?P<minutes>{_AMOUNT})分)?)' + _APPROX)
_LONG_MINUTES = re.compile(r'[1-9１-９][0-9０-９]{2}分' + _APPROX)
_RECONTACT_WAIT = re.compile(
    r'(?P<period>(?P<minimum>少なくとも|最低でも|最低)?(?:' + _RANGE +
    r'(?:分|時間|日間?|週間|[かヶカ]月)|一晩|半日)(?:くらい|ぐらい|ほど|程度)?(?P<until>まで)?)'
    r'(?:かな|は?(?:待ちます|待ちたい|待つ|空けます|空けたい|空ける))?')
_FREQUENCY = re.compile(
    rf'(?P<period>月に?|ひと月に|[1１一][かヶカ]月に|週に|{_AMOUNT}週間に)?' + _RANGE + r'(?:回|度)' + _APPROX)
# The exact question supplies the context. Never turn a personal estimate
# into a statement about the time actually spent on a task.
_TIME_TOPICS = {
    'late': ('待ち合わせの時刻を過ぎても相手が来ないとき', '連絡がなければ約束の時刻から待てそうな時間'),
    'listening': ('相手が話を聞いてほしそうなとき', 'その場で無理なく相手の話を聞けそうな時間'),
    'interrupt': ('作業中に急ぎの質問を受けたとき', 'その場で答えるなら取れそうな時間の目安'),
    'invitation': ('友達から食事に誘われたとき', '食事に行くなら、無理なく一緒に過ごせそうな時間'),
    'meal': ('食事の用意に時間をかけられないとき', '食事の支度に使える時間の目安'),
    'commute': ('いつもより早く家を出られたとき', '寄り道に使えそうな時間の目安'),
    'waiting': ('行列に並ぶか迷ったとき', '待てそうな時間の目安'),
    'move': ('体を動かす予定を立てるとき', 'ほかの用事に響かずに一度に体を動かせる時間の目安'),
    'tools': ('仕事や勉強の道具を共有するとき', 'ほかの人が待っているときに一度に使う時間の目安'),
    'quiet_time': ('家で一人で落ち着きたいとき', 'ほかの予定に響かずに確保できそうな時間の目安'),
    'messages': ('くつろいでいるときにメッセージが届いたら', '返信に使えそうな時間の目安'),
    'shift': ('いつもと違う日に出勤を頼まれたとき', '引き受ける場合に無理なく働けそうな時間の目安'),
    'leave_space': ('予定を入れない時間も残したいとき', '一日のうち用事に使いたい時間の目安'),
    'spare_time': ('空き時間に休む時間も残したいとき', '人のために使えそうな時間の目安'),
}
_ERRAND_COUNT = re.compile(rf'(?:{_AMOUNT}|[0０零])(?:件|つ)(?:くらい|ぐらい)?(?:まで|以内)?')
_DOCUMENT = r'(?:(?:発表|研修|会議)?資料|原稿)'
_TASK_LIMIT = re.compile(
    rf'(?:受付|発表|準備|後片付け|資料作り|{_DOCUMENT}の(?:作成|確認|チェック|下書き|校正|誤字の確認)|'
    rf'会場の設営|設営|連絡|案内)(?:だけ|まで)|{_DOCUMENT}(?:の誤字(?:脱字)?)?を(?:確認|チェック|校正)するところまで')
_TIME_BOUND = re.compile(r'^(?:長くても|最大で?|最長で?)')
_CRITERION = re.compile(r'(?:自分の)?(?:時間|予定|体力)に余裕がある(?:かどうか|こと)|'
                        r'(?:予定|都合|日程)が合う(?:かどうか|こと)|(?:自分の)?(?:予定|仕事|体調|空き時間|余裕)')


_REASON_ENDINGS = (
    ('変わりました', '変わった'), ('なくなりました', 'なくなった'), ('できました', 'できた'),
    ('ありませんでした', 'なかった'), ('ありました', 'あった'),
    ('足りませんでした', '足りなかった'), ('取れませんでした', '取れなかった'),
    ('取れました', '取れた'), ('合いませんでした', '合わなかった'), ('合いました', '合った'),
    ('空きました', '空いた'), ('入りました', '入った'),
    ('無かった', 'なかった'), ('なくて', 'なかった'), ('あって', 'あった'),
)


_CORRECTION = re.compile(r'。\s*(?:訂正(?:します)?[、。:：]\s*|(?=「))')
_QUOTED_CHANGE = re.compile(
    r'「([^「」。]{1,48})」(?:では|じゃ)なく(?:て)?、?「([^「」。]{1,48})」(?:です|でした)?。?')
_CONTRAST = re.compile(r'(?:では|じゃ)なく(?:て)?、?')


def _last_answer(text, read, *, revise=None):
    """A correction in one reply supersedes only another answer to the same question."""
    if not isinstance(text, str):
        return
    # Parse every part independently. Never discard an unrecognised subject,
    # a qualification, or a withdrawal by taking the last sentence alone.
    parts = _CORRECTION.split(text)
    if len(parts) == 1:
        # A direct contrast can replace a reason or a preference. Do not
        # guess the scope of nested negations or mixed corrections.
        parts = _CONTRAST.split(text, maxsplit=1)
    result = None
    for part in parts:
        if revise and (change := _QUOTED_CHANGE.fullmatch(part)):
            # A quoted replacement has to name a currently active part of
            # this answer. An earlier revision cannot be silently undone.
            if not result:
                return
            result = revise(result, *change.groups())
        else:
            result = read(part)
        if not result:
            return
    return result


def _reason(text):
    return _last_answer(text, _single_reason)


def _reason_clause(text):
    return re.sub(r'(?:から(?:です|でした|だ)?|ため(?:です|でした)?|ので|こと(?:です|でした)|んです|のです|です)$', '',
                  text.removesuffix('。'))


def _single_reason(text):
    # A bare fact is sufficient only in answer to a verified reason question.
    if len(text) > 48:
        return
    text = _reason_clause(text)
    if _known_reason(text):
        return text
    # Only the wording in the explanation changes. The quote, the saved
    # answer and the owner check always use the complete original wording.
    for ending, plain in _REASON_ENDINGS:
        if text.endswith(ending):
            candidate = text.removesuffix(ending) + plain
            if _known_reason(candidate):
                return candidate


def _answer_reasons(text):
    return _last_answer(text, _joined_reasons, revise=_revise_reason)


def _paired_fact(clause, position):
    if position == 1 and 'が' not in clause:
        clause = clause.replace('も', 'が', 1)
    reason = _single_reason(clause)
    if reason and any(p.fullmatch(reason) for p in (_FINAL, _REASON, _PLAN_CHANGE, _REPLY_STATE)):
        return reason


def _reason_pair(first, second):
    # Both parts must be independent facts. Never resolve conflicting
    # reports of the same circumstance by assuming that one is newer.
    if first and second and first.partition('が')[0] != second.partition('が')[0]:
        return first, second


def _joined_reasons(text):
    if reason := _single_reason(text):
        return (reason,)
    pair = re.fullmatch(r'([^。、，,]{1,42}た)し[、，,]?([^。、，,]{1,42})(?:から|ので|ため)(?:です|だ)?。?', text)
    if pair:
        return _reason_pair(_paired_fact(pair[1], 0), _paired_fact(pair[2], 1))


def explicit_request_reason(text):
    """A sibling field needs an explicit causal ending, unlike a direct answer."""
    fact = re.fullmatch(r'([^。]{2,86})(?:から(?:だ|です|でした)?|ため(?:です|でした)?)', text)
    # Use the same two-fact check as a saved answer. Never take only the
    # last clause or turn a correction into a new reason for a different reply.
    return bool(fact and (request_reason(fact[1]) or _joined_reasons(text)))


def _revise_reason(reasons, old, new):
    if len(reasons) == 1 and old == reasons[0] and new != old and _single_reason(new) == new:
        return (new,)
    if len(reasons) != 2:
        return
    targets = [i for i, reason in enumerate(reasons) if _paired_fact(old, i) == reason]
    if len(targets) != 1:
        return
    i, = targets
    replacement = _paired_fact(new, i)
    if not replacement or replacement in reasons:
        return
    revised = list(reasons)
    revised[i] = replacement
    return _reason_pair(*revised)


_HOLD = '返事を保留した'
# A concern about a particular closing time can explain the past reply.
# The same full expression is also used to guard a future invitation.
_VISIT_REASON = (
    r'(閉館)まで(?:に)?(?:(?:作品を|展示を)?(?:じっくり|ゆっくり)?'
    r'(?:見られ(?:なかった|そうになかった)|見(?:る|て回る)時間が(?:なかった|取れなかった))'
    r'|(?:あまり|ほとんど)?時間がなかった)')
# 散歩 already has saved route wording and must retain that reading.
_WALKING_EVENTS = r'(?:ハイキング|登山|山登り|散策)'
_PRECIPITATION = r'(?:雨|雪)が(?:降る|降り始める|降り出す)'
_WALKING_WEATHER = (
    r'(?:行き|帰り|帰り道|行き帰り)に(?:雨|雪|風)が(?:強くなる|強まる)予報だった|'
    rf'(?:行き|帰り|帰り道|行き帰り)に{_PRECIPITATION}予報だった|'
    r'(?:(?:雨|雪)の予報だった|天気予報が(?:雨|雪)だった|(?:雨|雪)が降りそうだった)'
    r'|(?:雨|雪)の中を歩くのが(?:心配|不安|楽しみ)だった'
    r'|(?:(?:強風|大雨|大雪)の|風が強い|風が強くなる|雨が強くなる|(?:雨|雪)が降る|気温が下がる)予報だった'
    r'|(?:強風|大雨|大雪|風の強さ|寒さ|暑さ)が(?:心配|不安)だった')
_FOOD_EVENTS = r'(?:食事|夕食|昼食|ランチ|外食|ご飯|お昼)'
_DISH = r'(?:食べられる|食べたい)(?:料理|もの|物|メニュー)'
_PAST_DISH = rf'(?:メニューに(?:は)?)?{_DISH}が(?:なかった|あった|見つからなかった|見つかった)'
_FOOD_CHECK = re.compile(
    r'(?:料理の)?(?:量|値段|価格|辛さ|味付け|大きさ|ボリューム|食材|材料|調理方法|調理法)'
    r'|(?:使われている|使っている)(?:食材|材料)|何が入っているか|どのくらい辛いか')
_SHARE_CHECK = re.compile(
    r'(?:(?:お互い|それぞれ|二人|相手)の(?:予定|都合|希望|体調|得意なこと|自由な時間|負担)|'
    r'負担の偏り|公平さ|得意なこと|(?:一人に|どちらかに)?負担が偏らないこと|無理なく続けられること)')
_DEADLINE_CHANGE = re.compile(
    r'(?:(?:提出期限|締め?切り|締切|期限|納期)が(?:早まった|延びた|変わった|前倒しになった)'
    r'|(?:急ぎの|新しい)(?:仕事|依頼|作業)が入った|(?:作業量|所要時間|優先度)が変わった)(?:とき|場合|ら)')
_DEADLINE_CHECK = re.compile(
    r'(?:提出期限|締め?切り|締切|期限|納期)(?:の近さ|までの(?:時間|日数))?'
    r'|(?:作業(?:にかかる時間|量)|所要時間|必要な時間|重要度|緊急度|優先度|ほかの人への影響|他の人への影響)')
_FAVOR_CHECK = re.compile(
    r'締め?切り|期限|期日|作業内容|所要時間|必要な時間|作業にかかる時間|待ち合わせの時間|'
    r'いつまでに必要か|いつまでに終えればいいか|何時までに必要か|どれくらい時間がかかるか|'
    r'どんな手伝いが必要か|急ぎかどうか')
_TOOLS_CHECK = re.compile(
    r'(?:(?:お互い|それぞれ|相手|自分)の)?(?:予定|都合|作業時間|所要時間|使用時間|期限|締め?切り|'
    r'締め?切りの近さ|作業の緊急度|緊急度|作業にかかる時間|待ち時間|公平さ)')
_CHORE_CHECK = re.compile(
    r'(?:緊急度|優先度|締め?切り|期限|所要時間|かかる時間|家族の予定|自分の体調|自分の予定|'
    r'時間のかかるもの|期限が近いもの|今日中に済ませる必要があるもの)')
_EXPECTATION_CHECK = re.compile(
    r'(?:(?:自分の)?(?:体調|気持ち|予定|負担)|(?:相手|周囲|周り|自分|家族)への影響|'
    r'(?:自分が|自分で)?納得できるか(?:どうか)?|(?:あとで|後で)?後悔しないか(?:どうか)?|無理なく続けられるか(?:どうか)?)')
_LEARNING_CHECK = re.compile(
    r'(?:仕事|趣味|日常生活|普段の生活|学校|今の仕事|職場)(?:で使えるか|で役立つか|に生かせるか|に活かせるか)(?:どうか)?')
_BOOK_CHECK = re.compile(
    r'(?:本の)?(?:表紙|裏表紙|帯|目次|あらすじ|まえがき|前書き|あとがき|後書き|書き出し|冒頭|'
    r'最初の(?:ページ|数ページ|一文|一章|章)|はじめに|開いたページ|序章|著者紹介|ページ数|文字の大きさ)')
_STUDY_PREP = r'(?:予習の|予習(?:を)?する|事前資料を(?:読む|読んでおく)|事前課題を(?:する|終える))'
_PAST_PREP = (rf'{_STUDY_PREP}時間が(?:なかった|取れなかった|足りなかった|あった|取れた'
              r'|取れそうになかった|取れなさそうだった|足りそうになかった|取れそうだった)')
_READING_TASK = r'(?:課題図書|指定された本|その本|本)を(?:読む|読んでおく|読み終える|読み切る)'
_READING_PREP = (
    rf'{_READING_TASK}時間が(?:なかった|取れなかった|足りなかった|取れた|あった)'
    r'|(?:課題図書|指定された本|その本|本)を(?:まだ)?(?:読み終えていなかった|読み切れなかった)')
_EVENT_PRICE = r'(?:チケット代|入場料|入館料|観覧料|参加費|会費|食事代)'
_TRAVEL_COST = r'(?:往復の)?交通費'
_COST_PAIR = rf'(?:{_EVENT_PRICE}と{_TRAVEL_COST}|{_TRAVEL_COST}と{_EVENT_PRICE})'
_PAST_COST = (
    rf'(?:{_COST_PAIR}(?:を(?:合わせる|足す|合計する)と、?|の合計が)|(?:{_EVENT_PRICE}|{_TRAVEL_COST})が)?'
    r'(?:予算(?:内|オーバー)だった|予算を(?:超えていた|超えた|超えそうだった)|予算に収まった)')
_INVITATION_REASON = re.compile(
    rf'{_PAST_COST}'
    r'|(?:帰りの(?:電車|バス)|終電|最終(?:電車|バス))に間に合(?:った|わなかった|いそうになかった|わないと思った|わなさそうだった|うか(?:不安|心配)だった)'
    r'|(?:最終(?:電車|バス)|終電)を逃しそうだった'
    r'|上映時間が長かった'
    rf'|{_VISIT_REASON}'
    r'|(?:久しぶりに|ゆっくり)?(?:会い|話し|顔を合わせ|一緒に過ごし)たかった')


def _invitation_reason(text):
    return _INVITATION_SCHEDULE.fullmatch(text) or _INVITATION_REASON.fullmatch(text)


_COOKING_REASON = re.compile(
    r'(?:(?:家にある|残っている|手元の|冷蔵庫の)(?:食材|材料)(?:だけ)?で|買い物に行かずに)'
    r'(?:作れそうだった|作れそうになかった|作れると思った|用意できそうだった)'
    r'|(?:食材|材料)が(?:足りなかった|そろっていた|揃っていた|残っていた)'
    r'|(?:家族|子ども)と一緒に食べたかった|(?:夕食|食事)の時間に(?:間に合いそうだった|間に合いそうになかった)')
_EXERCISE_PRIORITY = re.compile(
    r'(?:(?:その日の|自分の)?(?:体調|疲れ具合|予定|生活リズム)|睡眠時間|天気|気温|暑さ|寒さ|明るさ|日没の時刻'
    r'|(?:仕事|家事|食事|家族|ほかの用事|前後)の(?:予定|時間)|(?:続けやすさ|動きやすさ|混み具合)'
    r'|(?:無理なく続けられる|時間に余裕がある|ほかの予定に響かない|明るいうちに帰れる)か(?:どうか)?)')
_DAYLIGHT_REASON = re.compile(
    r'(?:暗くなる前|日没まで|日の入りまで|明るいうち)に(?:帰れ|戻れ|歩き終われ)(?:そうだった|そうになかった)')
_MEAL_PRIORITY = re.compile(
    r'(?:調理時間|調理にかかる時間|栄養(?:の)?バランス|栄養|家族の好み|家族の希望|食べたいもの|'
    r'(?:家にある|残っている|手元の|冷蔵庫の)?食材|洗い物の少なさ|片付けのしやすさ|作りやすさ|費用|食費)')
_MEAL_CUE = re.compile(
    r'(?:食材の)?(?:消費期限|賞味期限|残りの量|残りの数|量|種類|鮮度|傷み具合|残り具合|下ごしらえの有無)')
_CHORE_REASON = re.compile(
    r'(?:(?:自分の)?(?:仕事|用事|課題)が(?:終わっていなかった|残っていた|終わっていた)|'
    r'(?:先に済ませたい|別の)用事があった)')
_REVIEW_DEADLINE = re.compile(
    rf'自分の(?:(?:{_DOCUMENT}|仕事|作業|課題)の)?(?:締め?切り|提出期限|入稿日)が(?:近かった|迫っていた|延びた)'
    r'|(?:提出期限|締め?切り|期限|入稿日)まで(?:に)?(?:時間(?:の|に))?余裕が(?:あった|なかった)'
    r'|(?:提出期限|締め?切り|期限|入稿日)までに(?:確認|チェック)(?:できそうだった|できそうになかった)'
    r'|自分の(?:仕事|作業|課題)が(?:早く終わった|終わっていた|終わっていなかった)')
_AVAILABLE_TIME = re.compile(
    rf'(?:{_AMOUNT}分|{_DAY_HOURS.pattern}時間(?:半|{_MINUTE}分)?)(?:くらい|ぐらい|ほど)?'
    r'(?:(?:なら|は)(?:時間が|時間を)?(?:取れた|確保できた)|で(?:終わりそうだった|済みそうだった|終わると思った))'
    r'|(?:午前中|午後|夕方|その日)(?:には?|は)時間が(?:空いていた|取れた|取れなかった)')

_SHIFT_REASON = re.compile(
    r'(?:(?:部下|後輩|先輩)として)?(?:上司|店長|同僚|先輩|後輩)の力になりたかった'
    r'|(?:その)?仕事(?:そのもの|の内容)?に興味があった'
    rf'|{PERSONAL_REASON.pattern}')
_SHIFT_PRIORITY = re.compile(
    r'(?:(?:家族|子ども|友人|友達)との約束を守れる|(?:自分の時間|家族との時間|休む時間)を(?:取れる|確保できる)'
    r'|(?:家族|友人|友達|子ども)と過ごす時間を(?:確保できる|取れる|大切にできる|大事にできる)'
    r'|(?:自分の)?予定に無理がない|(?:自分の)?予定を(?:大事|大切)にできる'
    r'|(?:その)?仕事(?:そのもの|の内容)?に興味がある|(?:上司|店長|同僚|先輩|後輩)の力になれる'
    r'|自分の担当(?:の仕事)?(?:である)?|自分が担当(?:する仕事)?|自分が引き受けたい(?:と思える)?|先約がある)か(?:どうか)?'
    r'|(?:家族|子ども|友達|友人)との約束を守ること'
    r'|(?:自分の(?:予定|時間)|(?:家族|友人|友達|子ども)との(?:約束|時間)|休む時間|先約|仕事内容|勤務時間)')
_SHIFT_VALUE = '出勤を頼まれたとき、大切にしたいのは'
_MORNING_CHECK = re.compile(
    r'(?:(?:翌朝の)?(?:出発|集合|開始|始業|出勤|登校|起床|待ち合わせ|家を出る|起きる|(?:電車|バス)の)(?:時間|時刻)'
    r'|(?:家を出る|起きる|集合する)のが何時か|何時に(?:家を出る|起きる|集合する)か'
    r'|(?:(?:駅|職場|学校|会場|目的地|集合場所)までの)?(?:移動時間|所要時間))')
_MORNING_CHANGE = re.compile(
    r'(?:(?:雨|雪)が(?:降ってきた|降り始めた|やんだ)|(?:晴れてきた|天気が(?:変わった|良くなった|悪くなった))'
    r'|(?:お腹|おなか)が(?:空いた|すいた)|(?:眠く|出かけたく)なった|疲れを感じた'
    r'|(?:家族|友人|友達|友だち)に誘われた|(?:家族|友人|友達|友だち)から(?:連絡|誘い)が(?:来た|あった))'
    r'(?:とき|時)')
_MORNING_CHANGE_VALUE = '予定のない休日の朝、過ごし方を変えたくなるのは'
_GAP_CHECK = re.compile(
    r'(?:(?:次の(?:用事|予定|約束)の)?(?:開始|集合|待ち合わせ)(?:時間|時刻)'
    r'|次の(?:予定|用事)が始まる(?:時刻|時間)'
    r'|(?:次の(?:場所|目的地|会場)|目的地|集合場所|駅)まで(?:の(?:移動時間|所要時間)|何分かかるか|どれくらいかかるか)'
    r'|(?:移動と準備|準備と移動)に(?:必要な|かかる)時間'
    r'|(?:(?:次の用事の)?準備|移動)(?:に(?:必要な|かかる))?時間'
    r'|(?:電車|バス)の(?:出発)?(?:時間|時刻)|(?:何時に出れば間に合うか|次の用事が何時に始まるか))')
_WEATHER_CHECK = re.compile(
    r'(?:(?:当日|現地|帰り|帰り道|行き|行き帰り|夕方|午前中|午後|外出先)の)?'
    r'(?:(?:雨|雪)が(?:降る|降り始める|降り出す|やむ)(?:時間帯?|時刻|かどうか)|(?:いつ|何時に)(?:雨|雪)が(?:降る|降り始める|降り出す|やむ)か'
    r'|(?:雨|雪|風)が(?:強くなる|強まる)(?:時間帯?|時刻|かどうか)'
    r'|降水確率|降水量|降雪量|雨量|雨の強さ|(?:最高|最低)?気温|風速|風の強さ|天気予報)')
_REVIEW_CHECK = re.compile(
    r'(?:(?:前回|前に|以前)(?:覚えた|間違えた|学んだ))?'
    r'(?:公式|要点|手順|(?:問題|例題|練習問題)の解き方|(?:英単語|単語|用語|言葉)の意味|'
    r'漢字の(?:読み方|書き方)|(?:英単語|単語)の(?:つづり|綴り|発音)|(?:授業|講義)の要点)')
_PAYMENT_CHECK = re.compile(
    r'(?:(?:今月|来月|次回|毎月)の)?(?:家賃|光熱費|水道光熱費|水道代|電気代|ガス代|定期代|通信費|携帯代|'
    r'生活費|交通費|食費|授業料|学費|会費|参加費|保険料|固定費|カードの(?:支払い|引き落とし))'
    r'(?:の(?:支払日|引き落とし日|金額|支払額|合計額))?')
_TRIP_CHECK = re.compile(
    r'(?:現地の)?(?:気候|天気|気温|交通手段|移動手段|交通費|宿泊費|物価|混雑する時期|観光名所|名物料理|見どころ|行き方)'
    r'|(?:現地|目的地|そこ)までの(?:行き方|所要時間|交通費|移動時間)')
_COMMUNITY_DETAIL = re.compile(
    r'(?:集まる|開催される|活動の|開催の|集まりの)?頻度|(?:開催|活動)(?:頻度|日|場所|時間|日時|曜日)'
    r'|(?:一回|1回|１回)(?:の|あたりの)(?:時間|所要時間|長さ)|(?:参加|活動)費|会費|人数|参加人数|集まりの雰囲気'
    r'|どんな人が(?:いる|来る|参加する)か|初めてでも参加できるか|途中(?:参加|退出)ができるか'
    r'|(?:事前の)?準備が必要か|(?:参加者|メンバー)の(?:年齢層|人数)|活動内容|どのくらいの頻度で集まるか')
_MORNING_VALUE = '翌朝の支度に使える時間を見積もる手がかり'


def plain_past(clause):
    """Retain polarity and aspect when reading a complete polite past reply."""
    for ending, plain in _REASON_ENDINGS:
        if ending.endswith('した') and clause.endswith(ending):
            return clause.removesuffix(ending) + plain
    if clause.endswith('ていませんでした'):
        return clause.removesuffix('ていませんでした') + 'ていなかった'
    if clause.endswith('ていました'):
        return clause.removesuffix('ていました') + 'ていた'
    if clause.endswith('でした') and not clause.endswith('ませんでした'):
        return clause.removesuffix('でした') + 'だった'
    return clause


def _record_reasons(question, text):
    # The question identifies which step is meant. _decision checks its
    # complete wording, source, and exact span again before making a link.
    if isinstance(question, str) and question.endswith('、返事を保留したのはなぜですか？'):
        def waiting(part):
            clause = _reason_clause(part)
            if _WAIT.fullmatch(clause):
                return (clause,)

        return _last_answer(text, waiting)
    extra = None
    if isinstance(question, str) and 'に誘われ' in question and question.endswith((
            'のはなぜですか？', 'どんな理由で誘いを断りましたか？')):
        extra = _invitation_reason
        if re.search(r'(?:散歩|散策|ハイキング|登山|山登り)に誘われ', question):
            walking = re.search(_WALKING_EVENTS + 'に誘われ', question)
            def extra(clause):
                return (_invitation_reason(clause) or _DAYLIGHT_REASON.fullmatch(clause)
                        or (walking and re.fullmatch(_WALKING_WEATHER, clause)))
        elif re.search(_FOOD_EVENTS + 'に誘われ', question):
            def extra(clause):
                return _invitation_reason(clause) or re.fullmatch(_PAST_DISH, clause)
        elif re.search(r'(?:勉強会|研究会)に誘われ', question):
            def extra(clause):
                return _invitation_reason(clause) or re.fullmatch(_PAST_PREP, clause)
        elif '読書会に誘われ' in question:
            def extra(clause):
                return _invitation_reason(clause) or re.fullmatch(_READING_PREP, clause)
    elif isinstance(question, str) and re.fullmatch(
            rf'「{_PERIOD}引き受け(?:た|ました)」と書いていましたが、そのとき、何が決め手になりましたか？', question):
        extra = PERIOD_REASON.fullmatch
    elif isinstance(question, str) and ('を頼まれ' in question or 'から頼まれた' in question) and re.search(
            r'(?:引き受けた|断った|辞退した)のはなぜですか？$|(?:引き受ける|断る)決め手になったのは何でしたか？$', question):
        # An estimate can explain a completed reply. It does not establish
        # how long the work actually took, or the author's future limit.
        def extra(clause):
            return (_AVAILABLE_TIME.fullmatch(clause) or request_reason(clause) or
                    (re.search(rf'、{_PERIOD}引き受けたのはなぜですか？$', question) and PERIOD_REASON.fullmatch(clause)) or
                    (re.search(rf'{_DOCUMENT}の(?:確認|チェック)を頼まれ', question)
                     and (_REVIEW_DEADLINE.fullmatch(clause)
                          or DUTY.fullmatch(clause))) or
                    (re.search(r'から(?:料理|夕食作り|食事の準備)を頼まれ', question)
                     and _COOKING_REASON.fullmatch(clause)) or
                    (re.search(r'(?:家事|掃除|片付け|洗濯|料理|食器洗い|夕食作り|食事の準備)を頼まれ', question)
                     and _CHORE_REASON.fullmatch(clause)) or
                    (re.search(r'(?:休日の?出勤|休日勤務|臨時出勤)を頼まれ', question)
                     and _SHIFT_REASON.fullmatch(clause)))
    if extra:
        def checked_reason(clause):
            if extra(clause):
                return clause
            # Inflect only a complete answer licensed by this question.
            # The saved answer and the span used as proof remain verbatim.
            candidate = plain_past(clause)
            if candidate != clause and extra(candidate):
                return candidate

        def why(part):
            if clause := checked_reason(_reason_clause(part)):
                return (clause,)
            return _joined_reasons(part)

        def revise(reasons, old, new):
            if len(reasons) == 1 and (old == reasons[0] or checked_reason(old) == reasons[0]):
                replacement = checked_reason(new)
                if replacement and replacement != reasons[0]:
                    return (replacement,)
            return _revise_reason(reasons, old, new)

        return _last_answer(text, why, revise=revise)
    return _answer_reasons(text)


def _invitation_wording(reply):
    lead = f'{reply.checked}あと、' if reply.checked else ''
    subject = f'{reply.task}の誘いを' if reply.forms[0] == '断った' else ''
    return lead + subject + reply.forms[0], f'{lead}{subject}{reply.forms[1]}。'


def matches_reply_reason(decision, reason, label):
    """Recheck the same decision and single reason before following a map link."""
    from ...deep_insight_decisions import InvitationReply, display_check, task_replies

    replies = task_replies(decision['explanation'])
    if len(replies) != 1:
        return False
    reply, = replies
    if isinstance(reply, InvitationReply):
        if reply.decision_only != (label == '判断の決め手'):
            return False
        title, _ = _invitation_wording(reply)
    elif (label == '返事の決め手' and (timed := time_reply(decision['explanation'])) and timed.slot):
        title = timed.task + 'を' + timed.plain
    elif (reply.kind == '依頼への返事' and label == '返事の決め手'
          and (_SHIFT_REASON.fullmatch(reason['title']) or reply.checked and any(
              p.fullmatch(reason['title']) for p in (_CHORE_REASON, _REVIEW_DEADLINE, _COOKING_REASON, DUTY)))):
        action = '断った' if reply.act.startswith('断') else '引き受けた'
        lead = f'{display_check(reply.task, reply.checked)}あと、' if reply.checked else ''
        title = f'{lead}{reply.task}を{action}'
    else:
        return False
    return (title == decision['title']
            and _record_reasons(reply.question, reason['explanation']) == (reason['title'],))



def reason_question_ids(owner, snapshot):
    # Theme answers are self-reports and do not reference another record.
    return [row['original']['id'] for row in snapshot['members']
            if (q := row.get('deep_insight')) and q.get('user_id') == owner
            and q.get('lane') == 'records' and _record_reasons(q.get('question_text'), row['original']['memo'])]


def verified_targets(owner, snapshot, material):
    """Join the two existing owner-scoped RPCs, rejecting stale IDs, versions and spans."""
    from ...deep_insight_decisions import separate_replies, unexplained_request
    from ...deep_insight_question import (
        _bind_anchor, _effective_decision, _normal, _record_target_scope, _source, _text_key,
    )
    from ...emlis_thread_source import identity
    from .source_adapter import _time

    originals = {r['original']['id']: r['original'] for r in snapshot['members']
                 if 'deep_insight' not in r}
    answers = {r['original']['id']: r for r in snapshot['members'] if 'deep_insight' in r}
    current = {r['id']: r for r in material.get('records', ())}
    targets = {}
    for q in material.get('prior', ()):
        receipt = q.get('grounding_receipt')
        answer = answers.get(q.get('id'))
        if (not answer or not isinstance(receipt, dict)
                or not _record_reasons(q.get('question_text'), answer['original']['memo'])):
            continue
        issued = answer['deep_insight']
        if (issued.get('user_id') != owner or issued.get('lane') != 'records'
                or q.get('lane') != 'records' or q.get('theme') is not None
                or q.get('answer_text') != answer['original']['memo']
                or q.get('answered_at') != answer['original']['created_at']
                or q.get('question_text') != issued.get('question_text')
                or q.get('text_key') != _text_key(_normal(q['question_text']))
                or receipt.get('policy_version') != 'deep-insight.v2' or receipt.get('lane') != 'records'
                or receipt.get('focus') != 'REASON' or receipt.get('condition_key') is not None
                or q.get('question_key') != 'deep-insight-target-' + str(receipt.get('target_key'))):
            continue
        target = receipt.get('source_id')
        field = receipt.get('field')
        source, original = current.get(target), originals.get(target)
        if (not source or not original or field not in ('thought', 'action')
                or source.get('source_version') != receipt.get('source_version')
                or _time(source['created_at'], saved_utc=True) != _time(original['created_at'], saved_utc=True)
                or source.get('emlis_corrections') or source.get('emlis_answered_questions')):
            continue
        name, sibling = ('memo', 'memo_action') if field == 'thought' else ('memo_action', 'memo')
        text = original[name]
        start, end = receipt.get('start'), receipt.get('end')
        other = original.get(sibling)
        other_key = 'action' if field == 'thought' else 'thought'
        if (not text or source.get(field) != text or source.get(other_key) != other
                or type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text)
                or receipt.get('literal_sha256') != hashlib.sha256(text[start:end].encode()).hexdigest()):
            continue
        # Rebuild the same target as the question writer from the live row.
        reference = _source(source, field=field, text=text, recorded_at=source['created_at'])
        reply = next((item for item in separate_replies(text) if item.quote == text[start:end]), None)
        anchor = reference and _bind_anchor(reference, text[start:end], choice=reply)
        if not anchor or anchor.start != start or anchor.end != end:
            continue
        scope = _record_target_scope(anchor, _effective_decision(anchor))
        if q['question_key'] != identity('deep-insight-target', 'records', scope, 'REASON', None):
            continue
        if other:
            # The other field must not supply a motive for this reply. If
            # it names a different request, recheck the same pair used at issue.
            distinct = (reply and reply.kind == '依頼者ごとの返事'
                        and reply == unexplained_request(text, other))
            if not distinct and not _BACKGROUND.fullmatch(other):
                event = _SINGLE.fullmatch(other.removesuffix('。')) if other_key == 'thought' else None
                decision = _PERSONAL_REPLY.fullmatch(text.removesuffix('。'))
                if not event or event['also'] or not decision or event['task'] != decision['task']:
                    continue
        targets[q['id']] = dict(source=target, path=name, start=start, end=end)
    return targets


def personal_reply_question(quote):
    # The shorter wording is unambiguous only for a single first-person reply.
    reply = _PERSONAL_REPLY.fullmatch(quote)
    if reply and not _UNBOUND_TASK.match(reply['task']):
        return 'そのとき、何が決め手になりましたか？'


def _decision(text, question, start, end):
    from ...deep_insight_decisions import InvitationReply, delayed_replies, task_replies

    # Reuse the same speaker, timing, negation, correction and motive checks
    # as the question writer, and check the complete displayed wording.
    if len(text) > 240 or not 0 <= start < end <= len(text):
        return
    if (reply := _PERSONAL_REPLY.fullmatch(text.removesuffix('。'))) and reply[0] == text[start:end]:
        if _UNBOUND_TASK.match(reply['task']):
            return
        declined = reply['reply'].startswith('断')
        verb = '断る' if declined else '引き受ける'
        lead = f'「{reply[0]}」と書いていましたが、'
        current = personal_reply_question(reply[0])
        if question == lead + f'{verb}決め手になったのは何でしたか？' or (current and question == lead + current):
            return '', reply['task'], '断った' if declined else '引き受けた'
        return
    if delayed := delayed_replies(text):
        hold, last = delayed
        if _UNBOUND_TASK.match(hold.task):
            return
        if question == hold.question:
            if not hold.reason and hold.quote == text[start:end] and text.count(hold.quote) == 1:
                return hold.requester, hold.task, _HOLD
            return
        if (last.reason or last.quote != text[start:end] or text.count(last.quote) != 1
                or not last.matches_later_question(question)):
            return
        action = '断った' if last.act.startswith('断') else '引き受けた'
        return last.requester, last.task, last.when + action
    matches = [r for r in task_replies(text) if not r.reason and r.matches_question(question)
               and r.quote == text[start:end] and text.count(r.quote) == 1]
    if len(matches) != 1:
        return
    item, = matches
    if isinstance(item, InvitationReply):
        return item.requester, item.task, item.forms[0]
    if (timed := time_reply(text)) and timed.slot:
        return timed.who, timed.task, timed.plain
    who = item.requester or read_request_group(text).who
    action = '辞退した' if item.act.startswith('辞退') else '断った' if item.act.startswith('断') else '引き受けた'
    time = {'翌日': '翌日に', 'その後': 'その後'}.get(item.when, '')
    return who, item.task, time + action


def _same_limit_kind(old, new):
    # The issued question still has to accept each complete value. Never
    # switch between a task and a duration, or infer a unit from a revision.
    if _BEDTIME.fullmatch(old.translate(_NUMBER_WIDTH)) and _BEDTIME.fullmatch(new.translate(_NUMBER_WIDTH)):
        return True
    if all(_LONG_MINUTES.fullmatch(t) or _TIME_LIMIT.fullmatch(t)
           for t in (_TIME_BOUND.sub('', old), _TIME_BOUND.sub('', new))):
        return True
    return any(pattern.fullmatch(old) and pattern.fullmatch(new)
               for pattern in (_TASK_LIMIT, _YEN_LIMIT, _FREQUENCY, _ERRAND_COUNT, _SHIFT_PRIORITY, _MORNING_CHECK,
                               _GAP_CHECK, _MORNING_CHANGE, _COMMUNITY_DETAIL, _WEATHER_CHECK, _REVIEW_CHECK,
                               _PAYMENT_CHECK, _TRIP_CHECK, _FOOD_CHECK, _BOOK_CHECK, _EXPECTATION_CHECK, _LEARNING_CHECK,
                               _SHARE_CHECK, _CHORE_CHECK, _TOOLS_CHECK, _DEADLINE_CHECK, _DEADLINE_CHANGE,
                               _MEAL_CUE, _MEAL_PRIORITY, _EXERCISE_PRIORITY, _FAVOR_CRITERION))


_FAVOR_CRITERION = re.compile(
    r'(?:(?:自分の)?担当(?:の範囲)?(?:に入るか|か)|(?:準備|作業|練習)(?:する|に使える)時間が(?:ある|取れる)か|'
    r'(?:先約|予定|家族との約束)と重ならないか|(?:自分(?:が|も))?(?:経験を積める|やってみたい|無理なく引き受けられる)か)'
    r'(?:どうか)?')


def _cue_items(value, checks):
    # 「あとがき」 contains と inside the noun. A conjunction is a
    # boundary only when it separates two independently valid items.
    if checks.fullmatch(value):
        return [value]
    for split in re.finditer('と', value):
        left, right = value[:split.start()], value[split.end():]
        if left != right and checks.fullmatch(left) and checks.fullmatch(right):
            return [left, right]
    return []


def _theme(theme, question, text):
    def read(part):
        return _single_theme(theme, question, part)

    def revise(previous, old, new):
        # Revalidate both the named criterion and the complete new answer
        # against the same issued priority question.
        # A day trip and an overnight stay are two answers to the same
        # duration question. Require explicit units on both sides of a
        # quoted correction and revalidate the complete original wording.
        if (previous[2] == old and old != new and read(old) == previous
                and (_same_limit_kind(old, new)
                     or (theme == 'これからのこと' and _trip_length(old) == old and _trip_length(new) == new))):
            revised = read(new)
            if revised == (*previous[:2], new):
                return revised
            return
        terms = (_cue_items(previous[2], _BOOK_CHECK) or _cue_items(previous[2], _SHARE_CHECK)
                 or _cue_items(previous[2].replace('と、', 'と'), _FAVOR_CRITERION)
                 or _cue_items(previous[2].replace('と、', 'と'), _FAVOR_CHECK)
                 or previous[2].split('と'))
        if len(terms) != 2 or terms.count(old) != 1 or new in terms:
            return
        if read(old) != (*previous[:2], old) or read(new) != (*previous[:2], new):
            return
        terms[terms.index(old)] = new
        return read(('と、' if 'と、' in previous[2] else 'と').join(terms))

    return _last_answer(text, read, revise=revise)


def _priority_criteria(value, options):
    terms = value.split('と')
    return len(terms) <= 2 and len(set(terms)) == len(terms) and all(term in options for term in terms)


def _count(part):
    digits = part.translate(str.maketrans('一二三四五六七八九', '123456789'))
    tens, marker, ones = digits.partition('十')
    return int(tens or 1) * 10 + int(ones or 0) if marker else int(digits)


def _ordered(match):
    return not match['low'] or _count(match['low']) <= _count(match['high'])


def _trip_length(value):
    # An overnight stay needs its day count too. Do not turn a number
    # of nights, a departure date, or a completed trip into available days.
    if re.fullmatch(_AMOUNT, value):
        return value + '日'

    stay = re.fullmatch(rf'(?:日帰り|(?:({_AMOUNT})泊)?({_AMOUNT})日間?)(?:くらい|ぐらい)?(?:まで)?', value)
    # Travel days can include overnight transit, e.g. 二泊四日.
    if stay and (not stay[1] or _count(stay[1]) < _count(stay[2])):
        return value


_INTERRUPTION_LEAD = '急ぎの質問に答えるために作業を中断するなら、'
_RESUME_NOTES = re.compile(
    r'(?:(?:作業を)?どこまで(?:進めた|やった|終えた)か|次に(?:やる|する)こと|(?:作業の)?続き)'
    r'を?(?:メモ(?:しておく|しておきます|する|します)|書き留め(?:る|ます)|書いて(?:おく|おきます))')
_DESK_LEAD = '集中が途切れやすい日、勉強や作業で机に向かってまずするのは、'
_FOCUS_LEAD = '集中が途切れやすい日、勉強や作業の前にまずするのは、'
_PREPARATIONS = (
    (r'(?:(?:スマホ|スマートフォン|携帯|パソコン|メール|LINE)の)?(?:通知|電源)を', '切る', '切ります'),
    (r'(?:(?:スマホ|スマートフォン|携帯|パソコン|メール|LINE)の)?通知を(?:オフ|OFF)に', 'する', 'します'),
    (r'(?:スマホ|スマートフォン|携帯)を(?:別の部屋|かばんの中|机の引き出し)に', '置く', '置きます'),
    (r'(?:机|デスク)(?:の上)?を', '片付ける', '片付けます'),
    (r'(?:机|デスク)(?:の上)?を整理', 'する', 'します'),
    (r'(?:必要な)?(?:道具|資料|教材|文房具|教科書|ノート)を', 'そろえる', 'そろえます'),
    (r'(?:今日の)?(?:やること|課題|作業の順番)を', '書き出す', '書き出します'),
)


def _polite_note(note):
    if note.endswith('する'):
        return note[:-2] + 'します'
    if note.endswith('く'):
        return note[:-1] + 'きます'
    return note[:-1] + 'ます'


def verified_resumption(axis, node):
    # Only the reported preparation belongs to the single-node figure,
    # never an inference that the task was later resumed successfully.
    prefix = _INTERRUPTION_LEAD + 'まず'
    note = node['title'].removeprefix(prefix)
    return (axis['criterion'] == _INTERRUPTION_LEAD and node['title'].startswith(prefix)
            and note.endswith(('する', 'おく', '留める')) and _RESUME_NOTES.fullmatch(note)
            and axis['description'] == prefix + _polite_note(note) + '。')


def _first_preparation(text):
    # Require an answer in habitual form, not a wish or a past result.
    body = re.sub(r'^(?:まず|最初に)、?', '', text.removesuffix('。'))
    for item, plain, polite in _PREPARATIONS:
        if match := re.fullmatch(rf'({item})(?:{plain}|{polite})', body):
            return match[1] + plain


def _single_theme(theme, question, text):
    from ...deep_insight_theme import (
        DESK_PREPARATION, FOOD_FEATURE_CUE, THEME_DISPLAY_WORDING_CORRECTIONS, THEME_EDITING_FORMS, THEME_SCENES,
        THEME_SCENE_WORDING, THEME_TARGET_FORMS, WEATHER_ROUTE_CUE, PREVIOUS_WEATHER_ROUTE_CUE,
    )

    issued = question
    question = THEME_DISPLAY_WORDING_CORRECTIONS.get((theme, question), question)

    def matches(scene, angle='boundary'):
        key = theme, scene, angle
        if key not in THEME_EDITING_FORMS or not isinstance(question, str):
            return False
        # Keep the full scene and every word in the question. A generated
        # body can omit an editorial comma, but cannot add a qualifier.
        lead = THEME_SCENE_WORDING.get(key, THEME_SCENES[theme][scene]) + '、'
        body = THEME_EDITING_FORMS[key]
        if not question.startswith(lead):
            return False
        issued_body = question[len(lead):]
        if key == ('仕事・学び', 'routine', 'first_action') and issued_body == '勉強や作業を始める前にまずどんな準備をしますか？':
            return True
        if key == ('日々の過ごし方', 'food', 'cue') and issued_body == FOOD_FEATURE_CUE:
            return True
        if key == ('日々の過ごし方', 'weather', 'cue') and issued_body in (WEATHER_ROUTE_CUE, PREVIOUS_WEATHER_ROUTE_CUE):
            return True
        return issued_body in (body, body.replace('、', ''))

    value = text.removesuffix('。').removesuffix('です')
    if isinstance(issued, str) and 'いくら' in issued and _YEN_LIMIT.fullmatch(value.translate(_NUMBER_WIDTH).replace('，', ',')):
        for scene, (title, criterion) in _BUDGET_TOPICS.items():
            if matches(scene):
                return title, criterion, value
        # Both reviewed gift questions can be issued without a display edit.
        if theme == '自分の価値観':
            lead = THEME_SCENES[theme]['useful_gift'] + '、'
            if issued in (lead + THEME_TARGET_FORMS[theme, 'useful_gift', 'boundary'],
                          lead + '無理なく贈り物に使える金額の上限はいくらですか？'):
                return '贈り物を選ぶとき', '贈り物に無理なく使えそうな金額の目安', value
    if theme == 'これからのこと':
        if matches('long_trip') and '何日' in issued and (length := _trip_length(value)):
            return 'いつか行ってみたい場所への旅行', '旅行に使えそうな日数の目安', length
        if matches('break') and '一週間' in issued and '何日' in issued:
            days = re.fullmatch(r'([0-7０-７零一二三四五六七])(?:日(?:間|分)?)?((?:くらい|ぐらい)?(?:まで)?)', value)
            if days:
                return '一週間休めるとしたら', '予定を入れたい日数の目安', days[1] + '日' + days[2]
        if 'いくつ' in issued and re.fullmatch(rf'(?:{_AMOUNT}|[0０零])(?:つ|個)?(?:くらい|ぐらい)?(?:まで)?', value):
            if matches('several_goals'):
                return '始めたいことがいくつかあるとき', '同じ時期に無理なく始められそうなことの数', value
            if matches('learning_goal'):
                return '次に学ぶことを選ぶとき', '一度に無理なく学び始められそうなことの数', value
            if matches('change_habits'):
                return '暮らしが変わるとき', '新しい暮らしでも無理なく続けられそうな習慣の数', value
    # Preserve an estimate (including zero) only if the issued question
    # actually asked for a count and its full scene and target still match.
    if theme == '日々の過ごし方' and isinstance(issued, str) and ('何件' in issued or 'いくつ' in issued):
        for scene, title, criterion in (
            ('rest_day', '休みの日の予定を立てるとき', '休む時間を残すために入れたい用事の数'),
            ('short_day', '自由な時間が少ない日', '一日に入れる予定の目安'),
            ('week', '一週間の予定を立てるとき', '一日に無理なくこなせそうな用事の目安'),
        ):
            if matches(scene):
                if re.fullmatch(rf'(?:{_AMOUNT}|[0０零])', value):
                    value += '件'
                if _ERRAND_COUNT.fullmatch(value):
                    return title, criterion, value
                return
    if re.fullmatch(_AMOUNT, value):
        # A number by itself only takes a unit explicitly requested by
        # the original question. A display edit cannot supply that unit.
        if '何分' in issued:
            value += '分'
        elif '何時間' in issued and _DAY_HOURS.fullmatch(value):
            value += '時間'
        elif '月に何回' in issued and matches('community'):
            value += '回'
        else:
            return
    if matches('free_morning', 'change') and _MORNING_CHANGE.fullmatch(value):
        return '予定のない休日の朝', _MORNING_CHANGE_VALUE, value
    short_day = matches('short_day', 'cue') and '次の予定まで' in issued
    if matches('between_tasks', 'cue') or matches('sleep', 'cue') or short_day:
        # A cue for estimating time is neither a stated departure time nor
        # evidence that this person actually woke up or travelled then.
        cue = re.sub(r'を(?:確かめ|確認し|調べ)ます$', '', value)
        # In 移動と準備にかかる時間 the final noun belongs to the whole phrase.
        parts = [cue] if _GAP_CHECK.fullmatch(cue) else cue.split('と')
        if not 1 <= len(parts) <= 2 or len(parts) != len(set(parts)):
            return
        if short_day:
            if all(_GAP_CHECK.fullmatch(s) for s in parts):
                return '自由な時間が少ない日', '次の予定までにどれくらい余裕があるか確かめる手がかり', cue
            return
        if matches('between_tasks', 'cue'):
            if all(_GAP_CHECK.fullmatch(s) for s in parts):
                return '用事の合間の過ごし方', '次の用事に間に合うように、先に確かめたいこと', cue
            return
        if all(_MORNING_CHECK.fullmatch(s) for s in parts):
            return '前の晩に考える翌朝の支度', _MORNING_VALUE, cue
        return
    if matches('sleep') and '寝たい' in issued:
        # This is a wish, not an observed bedtime. Keep the writer's own
        # clock and qualifiers. A past event or a duration is not a goal.
        bedtime = re.sub(r'(?:には?|は)?寝たい$', '', value)
        if _BEDTIME.fullmatch(bedtime.translate(_NUMBER_WIDTH)):
            return '翌朝に予定があるとき', '寝たい時刻の目安', bedtime
        return
    if matches('reconnect'):
        wait = _RECONTACT_WAIT.fullmatch(value)
        if wait and _ordered(wait) and not (wait['minimum'] and wait['until']):
            return ('しばらく会っていない人に連絡して返事がないとき',
                    'もう一度連絡するなら、最初の連絡から待つ期間の目安', wait['period'])
    estimate = value.removesuffix('なら大丈夫')
    if matches('invitation'):
        # The time is conditional. A wish to go, somebody else's limit or
        # a past outing cannot stand in for this personal estimate.
        estimate = re.sub(r'(?:なら|だったら)[、 ]?(?:大丈夫|平気|(?:無理なく)?'
                          r'(?:(?:一緒に)?(?:過ごせ|いられ)|参加でき)(?:ます|そう|る))$', '', value)
    if matches('late') or matches('waiting'):
        estimate = re.sub(r'(?:なら|だったら)[、 ]?(?:無理なく)?待て(?:そう|る|ます)$', '', estimate)
    if matches('listening'):
        estimate = re.sub(r'(?:なら|だったら)[、 ]?(?:無理なく)?(?:(?:時間を)?取れ|(?:話を)?[聞聴]け)'
                          r'(?:そう|る|ます)$', '', estimate)
    if matches('shift'):
        # Keep the duration and its qualifiers. A worked shift, refusal or
        # another person's schedule cannot answer this hypothetical question.
        estimate = re.sub(r'(?:なら|だったら)[、 ]?(?:大丈夫|(?:無理なく)?(?:働け|出勤でき|勤務でき)(?:ます|そう|る))$', '', value)
    if matches('quiet_time'):
        estimate = re.sub(r'なら(?:取れます|取れそう|確保できます|確保できそう)$', '', estimate)
    if matches('move'):
        estimate = re.sub(r'^(?:一回|１回|1回)(?:あたり|につき|に)?[、 ]?', '', estimate)
        estimate = re.sub(r'なら(?:取れます|無理なくできます|できそう|取れそう)$', '', estimate)
    helping = any(matches(scene) for scene in ('mentor', 'handover', 'collaboration', 'favors'))
    if helping:
        estimate = re.sub(r'(?:なら|だったら|は)[、 ]?(?:無理なく)?'
                          r'(?:大丈夫|(?:引き受けられ|対応でき|手伝え|でき)(?:ます|そう|る))$', '', value)
        if estimate == value:
            estimate = re.sub(r'(?:なら|だったら)[、 ]?(?:無理なく)?時間[がを](?:取れ|確保でき)(?:ます|そう|る)$', '', value)
            if estimate != value and not _TIME_LIMIT.fullmatch(_TIME_BOUND.sub('', estimate)):
                return
    # Keep the bound in the displayed answer, even when the numeric
    # part alone is used for checking units, order, and valid minutes.
    duration_text = estimate
    if helping or matches('shift'):
        duration_text = _TIME_BOUND.sub('', estimate)
    if any(matches(key) for key in ('invitation', 'late', 'waiting', 'listening')):
        duration_text = estimate.removeprefix('長くても')
        if matches('invitation') and _LONG_MINUTES.fullmatch(duration_text):
            return *_TIME_TOPICS['invitation'], estimate
    if duration := _TIME_LIMIT.fullmatch(duration_text):
        minutes = _count(duration['minutes']) if duration['minutes'] else 30 if duration['half'] else 0
        if not _ordered(duration) or minutes >= 60 or (
                helping and duration['hours'] and 60 * _count(duration['high']) + minutes > 24 * 60):
            return
        for scene, (title, criterion) in _TIME_TOPICS.items():
            if matches(scene):
                if (scene in ('quiet_time', 'move', 'shift', 'leave_space', 'invitation', 'interrupt', 'late', 'listening') and duration['hours']
                        and 60 * _count(duration['high']) + minutes > 24 * 60):
                    return
                return title, criterion, estimate
    if matches('favors') and _FAVOR_LIMIT.fullmatch(estimate):
        return '人からの頼み事', '頼み事を引き受けられそうな範囲', estimate
    if duration or _TASK_LIMIT.fullmatch(estimate):
        if matches('mentor'):
            return '後輩から手伝いを頼まれたとき', ('自分で手伝えそうな時間の目安' if duration else '自分で引き受けるとしたら、その範囲'), estimate
        if matches('handover'):
            return '仕事を引き継いだあと', '引き継いだ相手を無理なく手伝えそうな範囲', estimate
        if matches('collaboration'):
            return '共同作業の分担', '無理なく引き受けられそうな範囲', estimate
        if matches('favors'):
            return '人からの頼み事', '自分で無理なくできそうな範囲', estimate
    if matches('shift', 'priority'):
        priority = re.sub(r'を(?:いちばん|一番)?(?:(?:大切|大事)にし|優先し)たい$', '', value)
        priority = re.sub(r'との約束を守りたい$', 'との約束を守ること', priority)
        if _SHIFT_PRIORITY.fullmatch(priority):
            return _TIME_TOPICS['shift'][0], _SHIFT_VALUE, priority
    if matches('together', 'priority'):
        cue = re.sub(r'(?:を大切にしたい|を大切にします|を重視します|が大切)$', '', value)
        if _cue_items(cue, _SHARE_CHECK):
            return '誰かと一緒に暮らすとしたら', '家事を分担するときに気を配りたいの', cue
    if matches('move', 'priority'):
        cue = re.sub(r'(?:を(?:基準にし|目安にし|重視し|優先し)(?:ます|たい)|が決め手)$', '', value)
        if _cue_items(cue, _EXERCISE_PRIORITY):
            return '運動できる時間帯がいくつかあるとき', '運動する時間帯を選ぶときの決め手', cue
    if matches('meal', 'priority'):
        cue = re.sub(r'を(?:基準にし|大切にし|重視し|優先し)(?:ます|たい)$', '', value)
        if _cue_items(cue, _MEAL_PRIORITY):
            return '食事の支度に時間をかけられないとき', '献立を決めるときに大切にしているの', cue
    if matches('meal', 'cue'):
        cue = re.sub(r'を(?:確認し|確かめ|見)(?:ます|たい)$', '', value)
        if _cue_items(cue, _MEAL_CUE):
            return '食事の支度に時間をかけられないとき', '献立を決める前に食材について確かめるの', cue
    if matches('deadlines', 'change') and _DEADLINE_CHANGE.fullmatch(value):
        return '締め切りの近い作業が重なったとき', '作業の順番を変えるの', value
    if matches('deadlines', 'priority'):
        cue = re.sub(r'(?:を(?:基準にし|目安にし|重視し|優先し)(?:ます|たい)|が決め手)$', '', value)
        if _cue_items(cue, _DEADLINE_CHECK):
            return '締め切りの近い作業が重なったとき', 'どの作業から始めるかを決める目安', cue
    if matches('tools', 'priority'):
        cue = re.sub(r'(?:を(?:大切にし|重視し|優先し)(?:ます|たい)|が大切)$', '', value)
        if _cue_items(cue, _TOOLS_CHECK):
            return '仕事や勉強の道具を共有するとき', '誰が先に使うかを決めるときに大切にしたいの', cue
    if theme == '日々の過ごし方':
        # Older questions concerned the length of a task. A newer one
        # asks when it is due. Their scene and angle alone are identical.
        lead = THEME_SCENES[theme]['housework'] + '、'
        duration = THEME_TARGET_FORMS[theme, 'housework', 'cue']
        cue = re.sub(r'を(?:確認し|確かめ|調べ)(?:たい|ます)$', '', value)
        if issued in (lead + duration, lead + duration.replace('、', '')) and re.fullmatch(
                r'(?:所要時間|(?:準備|片付け|作業|移動|それぞれの用事)にかかる時間|何分かかるか|何時間かかるか)', cue):
            return '家の用事を始める前に', '作業時間を見積もるときに確かめたいの', cue
        if matches('housework', 'cue') and re.fullmatch(
                r'(?:締め?切り|期限|期日|提出期限|いつまでに済ませる必要があるか|今日中に済ませる必要があるか)', cue):
            return '家の用事を始める前に', '順番を決める前に確かめたいの', cue
    if matches('housework', 'priority') and _cue_items(value, _CHORE_CHECK):
        return '家の用事がいくつかたまったとき', 'どれから始めるかを決める手がかり', value
    if matches('outside_expectations', 'priority'):
        cue = re.sub(r'(?:が決め手|を基準にします|を大切にします)$', '', value)
        if _cue_items(cue, _EXPECTATION_CHECK):
            return '周囲の期待と自分の希望が食い違ったとき', 'どちらを優先するかを決める手がかり', cue
    if matches('changed_plans', 'priority'):
        if re.fullmatch(r'(?:(?:締め切り|締切|期限)が近い|動かせない|変更できない)(?:もの|用事|予定)', value):
            return 'その日の予定が急に変わったとき', '優先したい用事', value
        if _priority_criteria(value, {'緊急度', '重要度', '締め切り', '締切', '期限', '相手の都合'}):
            return 'その日の予定が急に変わったとき', '優先する用事を選ぶ基準', value
    if matches('competing_commitments', 'priority'):
        if re.fullmatch(r'(?:(?:先|最初)に(?:約束した|決めた|入れた)|日程を変えにくい|変更できない)(?:予定|方|ほう)', value):
            return '大切な予定が重なったとき', '優先したい予定', value
        if _priority_criteria(value, {'約束した順番', '先約', '緊急度', '重要度', '相手の都合', '日程を変更できるかどうか'}):
            return '大切な予定が重なったとき', '優先する予定を選ぶ決め手', value
    if matches('collaboration', 'priority') and re.fullmatch(
            r'(?:(?:それぞれ|一人ひとり|本人|各自|みんな)の)?(?:希望|得意なこと|得意分野|経験|負担の偏り|都合|空き時間)|公平さ', value):
        return '共同作業で担当を決めるとき', '大切にしたいこと', value
    if matches('favors', 'cue'):
        topic = re.sub(r'を?(?:確認し|確かめ|聞き|確認しておき|確かめておき|聞いておき)たい$',
                       '', value.removeprefix('相手に'))
        if _cue_items(topic.replace('と、', 'と'), _FAVOR_CHECK):
            return '人から頼み事を受けたとき', '返事の前に相手に確認したいこと', topic
    if matches('favors', 'priority') and (
            _CRITERION.fullmatch(value) or _SHIFT_PRIORITY.fullmatch(value)
            or _cue_items(value.replace('と、', 'と'), _FAVOR_CRITERION)):
        return '頼み事への返事', '引き受けるかどうかの決め手', value
    # Keep a question about the weather separate from an actual forecast,
    # and a planned trip separate from an invitation already answered.
    for scene, checks, heading, criterion in (
            ('learning_goal', _LEARNING_CHECK, '次に何を学ぶか考えるとき', '学ぶ前に確かめたいの'),
            ('library', _BOOK_CHECK, '図書館で気になる本を見つけたとき', '読むかどうかを決める前に見るの'),
            ('food', _FOOD_CHECK, '初めての料理を選ぶとき', '注文する前に知っておきたいの'),
            ('money', _PAYMENT_CHECK, '限られた予算の使い道', '使い道を決める前に確かめたい支払い'),
            ('weather', _WEATHER_CHECK, '天気によって外出の予定が変わりそうなとき', '出かけるかどうかを決める前に確かめたいの'),
            ('long_trip', _TRIP_CHECK, '行ってみたい場所への旅', '旅の計画を立てる前に知っておきたいの')):
        if matches(scene, 'cue'):
            cue = re.sub(r'を?(?:(?:確認し|確かめ|調べ)(?:ておき)?(?:たい|ます)|知りたい|知っておきたい)$', '', value)
            if scene == 'library':
                cue = re.sub(r'を(?:見ます|見る|読みます|読む|読んでみます|確認します|確かめます)$', '', value)
            if _cue_items(cue, checks):
                return heading, criterion, cue
    if theme == '仕事・学び' and matches('interrupt', 'first_action'):
        note = re.sub(r'^(?:まず|最初に)、?', '', text.removesuffix('。'))
        if _RESUME_NOTES.fullmatch(note):
            for polite, plain in (('します', 'する'), ('おきます', 'おく'), ('留めます', '留める')):
                if note.endswith(polite):
                    note = note.removesuffix(polite) + plain
                    break
            return 'あとで作業を再開するための準備', _INTERRUPTION_LEAD, note
    if theme == '仕事・学び' and (matches('routine', 'first_action') or question == DESK_PREPARATION):
        if action := _first_preparation(text):
            lead = _DESK_LEAD if question == DESK_PREPARATION else _FOCUS_LEAD
            return '集中が途切れやすい日の準備', lead, action
    if matches('review', 'cue'):
        recall = re.sub(r'を?(?:自力で)?思い出し(?:てみ)?(?:たい|ます)$', '', value)
        recall = re.sub(r'を?(?:自力で)?思い出せるか(?:確かめ|確認し)(?:たい|ます)$', '', recall)
        recall = recall.removeprefix('自力で')
        items = recall.split('と')
        if 1 <= len(items) <= 2 and len(set(items)) == len(items) and all(_REVIEW_CHECK.fullmatch(s) for s in items):
            return '復習を始める前に', '自力で思い出してみたいの', recall
    if matches('community', 'cue'):
        # These are questions the writer wants to ask, not a report of
        # attending an event or a commitment to take part that frequently.
        cue = re.sub(r'を?(?:確認し|確かめ|知り|聞き|確認しておき|確かめておき|知っておき|聞いておき)たい$', '', value)
        parts = cue.split('と')
        if 1 <= len(parts) <= 2 and len(set(parts)) == len(parts) and all(_COMMUNITY_DETAIL.fullmatch(s) for s in parts):
            return '新しい集まりへの参加を考えるとき', '参加を決める前に確かめたいこと', cue
        return
    if matches('community') and '月に何回' in issued:
        # An explicit interval belongs to the writer. Do not turn every
        # other week into a fixed number of visits per calendar month.
        estimate = re.sub(r'なら(?:無理なく)?参加でき(?:そう|ます)$', '', estimate)
        frequency = _FREQUENCY.fullmatch(estimate)
        if frequency and _ordered(frequency):
            label = estimate if frequency['period'] else '月に' + estimate
            return '新しい集まりへの参加', '無理なく参加できそうな頻度', label


def add_answer_context(records, ordinals, questions, targets, fields):
    """The model may see only the matching field number and scope, never private IDs."""
    by_record = {f['record']: f for f in fields if f['source_role'] == 'USER_DEEP_INSIGHT_ANSWER'}
    for ref, question in questions.items():
        ordinal = ordinals.get(ref)
        answer = by_record.get(ordinal)
        if not answer or not answer.get('fragment_is_complete_field', True):
            continue
        row = records[ordinal - 1]
        if question.lane == 'theme' and _theme(question.theme, question.question_text, answer['text']):
            row['answer_theme'] = question.theme
        elif (question.lane == 'records' and (link := targets.get(ref))
              and _record_reasons(question.question_text, answer['text'])):
            source = ordinals.get(link['source'])
            found = [f for f in fields if f['record'] == source and f['source_role'] == 'ORIGINAL_INPUT'
                     and f['field_path'] == link['path'] and f.get('fragment_is_complete_field', True)]
            if len(found) == 1 and _decision(found[0]['text'], question.question_text, link['start'], link['end']):
                row['decision_source'] = dict(field=found[0]['field'], start=link['start'], end=link['end'])


def _reply_evidence(text, question, link, proof):
    from ...deep_insight_decisions import delayed_replies

    if not proof or any(mode != 'RECORDED' or not quote or quote not in text for mode, quote in proof):
        return
    selected = _decision(text, question, link['start'], link['end'])
    if not selected:
        return
    clauses = re.split(r'。?\r?\n[ 　]*|。', text.rstrip('。'))
    when = ''
    if delayed := delayed_replies(text):
        last = delayed[-1]
        if selected[2] != _HOLD:
            when = last.when
        # A reason for waiting needs both the request and the hold. The
        # later reply is not part of that claim. When it is the target,
        # its exact span is also bound by the verified issuing receipt.
        if selected[2] == _HOLD and len(clauses) == 4:
            clauses = clauses[:2]
        elif len(clauses) in (3, 4) and clauses[-1] == last.quote:
            clauses = clauses[:-1]
    if all(any(clause in quote for _, quote in proof) for clause in clauses):
        return (*selected, when)


def _same_wording(material):
    """Two dated originals can have identical wording but different verified reasons."""
    from .source_adapter import _time

    fields = {f['field']: f for f in material['fields'] if f.get('fragment_is_complete_field', True)}
    answers = {f['record']: f for f in fields.values() if f['source_role'] == 'USER_DEEP_INSIGHT_ANSWER'}
    dates = {row['record']: row.get('recorded_at') for row in material['records']}
    groups = defaultdict(list)
    for row in material['records']:
        link = row.get('decision_source')
        answer = answers.get(row['record'])
        if not link or not answer or not (reason := _record_reasons(row['deep_insight_question'], answer['text'])):
            continue
        source = fields.get(link['field'])
        if not source or source['source_role'] != 'ORIGINAL_INPUT' or not dates.get(source['record']):
            continue
        text = source['text']
        if _decision(text, row['deep_insight_question'], link['start'], link['end']):
            groups[text, link['start'], link['end']].append((source, answer, reason))
    for rows in groups.values():
        if len(rows) != 2 or rows[0][2] == rows[1][2] or len({f['record'] for pair in rows for f in pair[:2]}) != 4:
            continue
        timed = [(_time(dates[source['record']], saved_utc=True), source, answer) for source, answer, _ in rows]
        if timed[0][0] != timed[1][0]:
            yield sorted(timed, key=lambda row: row[0])


def distinguish_answered_records(material, nodes):
    """Qualify only literal, complete records. Generic duplicate prose still fails admission."""
    witnessed = {}
    for node in nodes:
        parts = node['evidence']
        if parts and len({p['field'] for p in parts}) == 1:
            if parts[0]['field'] in witnessed:
                return
            witnessed[parts[0]['field']] = (''.join(p['quote'] for p in parts), node)
    for pair in _same_wording(material):
        if any(f['field'] not in witnessed or witnessed[f['field']][0] != f['text']
               for _, source, answer in pair for f in (source, answer)):
            continue
        original = pair[0][1]['text']
        both = [witnessed[source['field']][1] for _, source, _ in pair]
        if (both[0]['title'] == both[1]['title'] and both[0]['title'] in original
                and all(node['summary'] == node['explanation'] == original for node in both)):
            for node, marker in zip(both, ('（先の記録）', '（後の記録）')):
                if len(node['title']) + len(marker) <= 80:
                    node['title'] += marker


def _restated_change(text, quote, question=None):
    # A single correction can repeat the complete original answer. Bind
    # both sides to the saved field even when the model selected only that
    # sentence. Never infer a missing clause, chain or unquoted revision.
    first, _, last = text.partition('。')
    if (not first or not last.startswith(('訂正、', '訂正します、'))
            or quote not in (last, last.removesuffix('。'))):
        return False
    change = _QUOTED_CHANGE.fullmatch(last.split('、', 1)[1])
    if not change or change[1] == change[2]:
        return False
    old, new = change.groups()
    if first.removesuffix('です') == old and _same_limit_kind(old, new):
        return True
    if _REVIEW_DEADLINE.fullmatch(old) and _REVIEW_DEADLINE.fullmatch(new):
        # The correction quotes the complete former reason. Both readings
        # still have to be answers to this exact review question.
        return (_reason_clause(first) == old and _record_reasons(question, first) == (old,)
                and _record_reasons(question, text) == (new,))
    return _single_reason(first) == old and _answer_reasons(text) == (new,)


def _covered_answer(text, quotes, allowed, question=None):
    if not quotes or any(mode not in allowed or not quote for mode, quote in quotes):
        return False
    # A PLAN can split explicit corrections into separate sentences. Keep
    # the entire trail in order, including the correction markers.
    complete = (text, text.removesuffix('。'))
    if all(quote in complete for _, quote in quotes):
        return True
    if len(quotes) == 1 and _restated_change(text, quotes[0][1], question):
        return True
    # A selected sentence and a larger selection starting at that same
    # sentence can overlap. Accept only ordered complete sentences, including
    # every correction marker. Each replacement is still validated downstream.
    sentences = re.findall(r'[^。]+。?', text)
    if (len(sentences) >= 2 and ''.join(sentences) == text
            and all(s.startswith('訂正、') and _QUOTED_CHANGE.fullmatch(s[3:]) for s in sentences[1:])):
        excerpts = [q for _, q in quotes]
        if excerpts == [*sentences, text]:
            return True
        if (excerpts[:-1] == sentences[:-1] and text.endswith(excerpts[-1])
                and excerpts[-1].startswith(('訂正、', sentences[0])) and excerpts[-1] != sentences[-1]
                and (excerpts[-1] == text or text[:-len(excerpts[-1])].endswith('。'))):
            return True
    # For a jointly given reason, neither half can stand for the answer.
    if _CORRECTION.search(text) or len(_joined_reasons(text) or ()) == 2:
        return ''.join(q for _, q in quotes) in complete
    return False


def structures(material, origins, occupied):
    from ...deep_insight_decisions import InvitationReply, delayed_replies, display_check, task_replies, timed_reply
    from .semantic_admission import _primary_structure_text_key

    fields = {f['field']: f for f in material['fields'] if f.get('fragment_is_complete_field', True)}
    answers = {f['record']: f for f in fields.values() if f['source_role'] == 'USER_DEEP_INSIGHT_ANSWER'}

    # The same person can ask for the same role on different occasions.
    # A common heading would cause a later, independently witnessed reason
    # to be discarded as a duplicate. Keep the first heading stable so an
    # existing saved section can still be matched to the same evidence.
    decisions = {}
    for row in material['records']:
        link = row.get('decision_source')
        if not link or row['record'] in occupied:
            continue
        source = fields.get(link['field'])
        if not source or source['record'] in occupied or source['source_role'] != 'ORIGINAL_INPUT':
            continue
        selected = _reply_evidence(source['text'], row['deep_insight_question'], link, origins.get(source['field']))
        if selected:
            decisions[row['record']] = selected
    repeated = Counter((who, task) for who, task, _, when in decisions.values() if who and not when)
    markers = {source['field']: marker for pair in _same_wording(material)
               if all(answer['record'] in decisions for _, _, answer in pair)
               for (_, source, _), marker in zip(pair, ('（先の記録）', '（後の記録）'))}
    seen = set()

    def scene(field, label):
        return ([dict(field=field['field'], quote=field['text'])], label, field['text'])

    for row in material['records']:
        if 'decision_source' not in row and 'answer_theme' not in row:
            continue
        answer = answers.get(row['record'])
        if not answer or row['record'] in occupied:
            continue
        quotes = origins.get(answer['field'])
        # A PLAN may omit only the sentence-ending punctuation. Keep the
        # full saved original in the evidence, including its final stop.
        link = row.get('decision_source')
        reasons = _record_reasons(row['deep_insight_question'], answer['text']) if link else None
        allowed = ('RECORDED', 'PERSON_JUDGMENT')
        if 'answer_theme' in row:
            # A desired limit can clarify a preference, never a past action.
            allowed += ('PERSON_WISH',)
        elif (reasons and len(reasons) == 1 and 'に誘われ' in row['deep_insight_question']
              and _invitation_reason(reasons[0])):
            # A wish to meet explains the reply only when the question and
            # its cited, recorded decision are already bound to one invitation.
            allowed += ('PERSON_WISH',)
        elif reasons and len(reasons) == 1 and _WAIT.fullmatch(reasons[0]) and reasons[0].endswith('たかった'):
            allowed += ('PERSON_WISH',)
        elif reasons and len(reasons) == 1 and quotes and len(quotes) == 1 and any(
                pattern.fullmatch(reasons[0]) for pattern in (_FINAL, _PLAN_CHANGE, _REASON, _AVAILABLE_TIME, _SHIFT_REASON)):
            # The model can label even a complete past scheduling fact as
            # a wish. Only the separately witnessed reply supplies the action.
            allowed += ('PERSON_WISH',)
        question = row['deep_insight_question']
        if not _covered_answer(answer['text'], quotes, allowed, question):
            continue
        if link:
            if not reasons or row['record'] not in decisions:
                continue
            reason = reasons[0]
            source = fields[link['field']]
            who, task, action, when = decisions[row['record']]
            decision = f'{task}を{action}'
            title = f'{who}から頼まれた{task}' if who else f'{task}についての返事'
            verb = action.removesuffix('断った') + '断りました' if action.endswith('断った') else action[:-1] + 'ました'
            criterion, detail = f'{task}を{verb}。', f'決め手になったのは、{reason}ことです。'
            group = read_request_group(source['text'])
            reply = next((r for r in task_replies(source['text']) if r.matches_question(question)), None)
            if isinstance(reply, InvitationReply):
                title = f'{who}から{task}に誘われたときの' + ('判断' if reply.decision_only else '返事')
                decision, criterion = _invitation_wording(reply)
                detail = f'{reason}からです。'
            elif reply and time_reply(source['text']):
                detail = f'{reason}からです。'
            elif reply and reply.checked:
                checked = display_check(task, reply.checked)
                decision = f'{checked}あと、{decision}'
                criterion = f'{checked}あと、{criterion}'
                if (_AVAILABLE_TIME.fullmatch(reason) or _SHIFT_REASON.fullmatch(reason)
                        or _CHORE_REASON.fullmatch(reason) or _REVIEW_DEADLINE.fullmatch(reason) or DUTY.fullmatch(reason)
                        or _COOKING_REASON.fullmatch(reason)):
                    detail = f'{reason}からです。'
            elif reply and not reply.other_tasks and reply.kind == '依頼への返事' and _SHIFT_REASON.fullmatch(reason):
                detail = f'{reason}からです。'
            elif action == _HOLD:
                decision = f'{task}について返事を保留した'
                criterion = f'{who}から{task}を頼まれ、いったん返事を保留しました。'
                detail = f'{reason}からです。'
            elif when:
                later = timed_reply(when, action.removeprefix(when))
                title = f'{who}から頼まれた{task}を{later}とき'
                decision = f'{task}について返事を保留し、{later}'
                criterion = f'いったん返事を保留し、{when}、{task}を{verb.removeprefix(when)}。'
                if checked := delayed_replies(source['text'])[-1].checked:
                    step = timed_reply(when, checked) + 'てから'
                    decision = f'{step}{task}を{action.removeprefix(when)}'
                    criterion = f'{who}から{task}を頼まれ、いったん返事を保留しました。{step}{verb.removeprefix(when)}。'
                    detail = f'{reason}からです。'
            elif group and group.changed:
                # The question targets only the revised reply. Keep both
                # decisions visible and attach the answer to the change.
                last = group.decisions[-1]
                prior = '断りました' if group.prior == '断った' else '引き受けました'
                decision = f'{task}をいったん{group.prior}が、{action}'
                latest = '辞退しました' if group.action.startswith('辞退') else last.polite
                criterion = f'{task}はいったん{prior}が、{group.when}{latest}。'
                if group.action.startswith('辞退') and len(group.decisions) == 2:
                    kept = group.decisions[0]
                    if kept.answer == '引き受けた':
                        criterion = f'{kept.task}と{task}をいったん引き受けましたが、{group.when}、{task}だけ辞退しました。'
                detail = f'返事を変えたのは、{reason}からです。'
            elif reply and reply.kind == '依頼者ごとの返事' and (reply.repeated_author is not None or len(reply.context) == 2):
                # The graph and route can show the decision without its heading.
                # Carry the requester from this exact question into that label.
                decision = f'{title}を{action}'
            elif who and (requesters := read_requesters(source['text'])):
                # The action by itself names neither of the two requesters.
                decision = f'{title}を{action}'
                criterion = f'{title}を{verb}。'
                if any(d.requester for d in requesters.decisions):
                    detail = f'{reason}からです。'
            elif repeated[who, task] > 1:
                if group and not group.when:
                    rest = [item for item in group.decisions if item.task != task]
                    other = 'と'.join(item.task for item in rest)
                    decision = f'{other}と一緒に頼まれた{task}を{action}'
                    criterion = decision.removesuffix(action) + verb + '。'
                    if len(rest) == 1 and rest[0].answer != action:
                        criterion = f'{other}は{rest[0].polite}が、{task}は{verb}。'
                        detail = f'{task}を{action}のは、{reason}からです。'
                    if (who, task) in seen:
                        title = f'{who}から{other}と{task}を頼まれたとき'
                seen.add((who, task))
            if marker := markers.get(source['field']):
                title += marker
                decision += marker
            if len(reasons) == 2:
                reason = f'{reasons[0]}ことと、{reasons[1]}こと'
                detail = ('返事を変えた理由は、' if group and group.changed else '理由は、') + reason + 'です。'
            scenes = [scene(answer, reason), scene(source, decision)]
            connection = ('CRITERION_EXPRESSION', '返事を保留した理由' if action == _HOLD else '返事の決め手')
            if isinstance(reply, InvitationReply) and reply.decision_only:
                connection = ('CRITERION_EXPRESSION', '判断の決め手')
            scope = 'in_this_record'
        else:
            report = _theme(row['answer_theme'], question, answer['text'])
            if not report:
                continue
            title, criterion, value = report
            if criterion == _INTERRUPTION_LEAD:
                # Keep the answer conditional. Add a missing particle in
                # prose only; the evidence retains the exact reply.
                note = re.sub(r'(?<=[かとき])(?=メモ|書き|書い)', 'を', value)
                label, detail = criterion + 'まず' + note, 'まず' + _polite_note(note) + '。'
            elif criterion in (_FOCUS_LEAD, _DESK_LEAD):
                label, detail = criterion + value + 'こと', value + 'ことです。'
            elif criterion == '休む時間を残すために入れたい用事の数':
                criterion = '休む時間も取れるように、用事を入れるなら'
                label, detail = f'{criterion}「{value}」', f'「{value}」です。'
            elif title == '後輩から手伝いを頼まれたとき':
                criterion = '無理なく手伝えそうなのは'
                label, detail = f'{criterion}「{value}」', f'「{value}」です。'
            elif criterion in (_SHIFT_VALUE, _MORNING_CHANGE_VALUE):
                label, detail = f'{criterion}「{value}」', f'「{value}」です。'
            elif criterion == _TIME_TOPICS['shift'][1]:
                criterion = 'いつもと違う日に出勤するなら、無理なく働けそうなのは'
                label, detail = f'{criterion}「{value}」', f'「{value}」です。'
            elif criterion == _TIME_TOPICS['invitation'][1]:
                criterion = '友達と食事に行くなら、無理なく一緒に過ごせそうなのは'
                label, detail = f'{criterion}「{value}」', f'「{value}」です。'
            elif criterion == _TIME_TOPICS['quiet_time'][1]:
                criterion = 'ほかの予定もある日に、家で一人で過ごせそうな時間は'
                label, detail = f'{criterion}「{value}」', f'「{value}」です。'
            elif criterion == _TIME_TOPICS['move'][1]:
                criterion = 'ほかの用事もある日に運動するなら、一回に取れそうな時間は'
                label, detail = f'{criterion}「{value}」', f'「{value}」です。'
            elif criterion in (_TIME_TOPICS['late'][1], _TIME_TOPICS['listening'][1]):
                # Keep the limit hypothetical. No claim about what happened or
                # about the other person's reasons for not showing up.
                if criterion == _TIME_TOPICS['late'][1]:
                    start = '約束の時刻から' if '約束の時刻から' in question else ''
                    criterion = f'相手から連絡がなければ、{start}待てそうなのは'
                else:
                    criterion = 'その場で無理なく相手の話を聞けそうなのは'
                label, detail = f'{criterion}「{value}」', f'「{value}」です。'
            elif criterion == '頼み事を引き受けられそうな範囲' and _FAVOR_LIMIT.fullmatch(value):
                criterion = f'{value}なら、頼み事を引き受けられそう'
                label, detail = criterion, 'です。'
            elif criterion.endswith('な範囲') and _TIME_LIMIT.fullmatch(value):
                criterion = criterion.removesuffix('な範囲') + f'なのは、{value}'
                label, detail = criterion, 'です。'
            else:
                label, detail = f'{criterion}は「{value}」', f'は「{value}」です。'
            scenes = [scene(answer, label)]
            connection, scope = None, 'self_report'
        if len(title) > 60 or any(len(label) > 80 for _, label, _ in scenes):
            continue
        yield dict(visible=dict(title=title, criterion=criterion, description=criterion + detail,
                               scope=scope, node_refs=[]), factor=_primary_structure_text_key(title),
                   scenes=scenes, connection=connection, comparison=False, paired_summary=True,
                   answer_context=True)
