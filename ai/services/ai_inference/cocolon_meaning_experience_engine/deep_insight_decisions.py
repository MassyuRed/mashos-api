"""Separate an author's effective decision from earlier notes and other speakers."""
from dataclasses import dataclass, field
import re

from .cores.analysis.deferred_replies import CHECK_BEFORE_REPLY
from .cores.analysis.ordinary_choice_evidence import _INVITED_ACTIVITY, _INVITER, _invitation_forms
from .cores.analysis.paired_requests import (
    _REQUESTER as _NAMED_REQUESTER, _TASK as _NAMED_TASK, multiple_requests, read_request_group,
    read_requesters, request_group,
)
from .cores.analysis.short_answers import explicit_request_reason
from .deep_insight_consultations import _PERSON, _SELF, _TOPIC, _WHY
from .natural_reply_cognition import source_context_allows_finite_hints


_AGAIN = r"(?:もう一度|もう一回|再び|改めて)"
_ASK = re.compile(
    rf"(?:(?:その後|続いて)、?)?(?P<lead>{_AGAIN}、?)?(?P<self>{_SELF})?(?P<person>{_PERSON})に(?P<topic>{_TOPIC})"
    rf"(?:について|の)(?P<again>{_AGAIN})?相談を?した")
_PARTICIPATION = r"(?:参加(?:する|しない)|参加を見送る)(?:と決めた|ことにした)"
_ACTION = rf"(?:{_PARTICIPATION}|{_TOPIC}を(?:選んだ|(?:使う|借りる|選ぶ)と決めた))"
_CHOICE = re.compile(
    rf"(?P<reason>{_WHY})?(?P<self>{_SELF})?(?P<start>最初から|初めから)?(?P<act>{_ACTION}|"
    r"(?:参加(?:する|しない)|参加を見送る)と決めていた)")
_ERROR = re.compile(rf"「(?P<act>{_ACTION})」と書いたのは(?:誤り|間違い)だった")
_LABEL = re.compile(r"([ぁ-んァ-ヶ一-龥々ーA-Za-z]{1,12})[：:]")
_ME = {"私", "わたし", "僕", "ぼく", "俺"}
_DIALOGUE = re.compile(
    rf"(?P<topic>{_TOPIC})の相談で、?「(?P<lines>[^「」]+)」"
    r"(?:と(?:二人が|みんなで)?話した)?(?:。(?P<after>[^。]+))?。?")
_REVOKED = re.compile(r"」と書いたのは(?:誤り|間違い)|と書いたが[、， ]*訂正")


@dataclass(frozen=True)
class Decision:
    quote: str
    act: str
    question: str
    kind: str
    context: tuple[str, ...]
    reason: str

    def sibling_status(self, text):
        """Only the same record's other field can extend this reading."""
        if re.search(r"訂正|撤回|ではなく|取り消|誤り|間違い|未定|決めていない", text):
            return "quote_unbound"
        target = re.escape(self.act)
        if self.kind == "記録の書き間違い":
            target = r"(?:最初から|初めから)?" + re.escape(re.sub(r"^(?:最初から|初めから)", "", self.act))
        for line in text.strip().strip("。").split("。"):
            if re.fullmatch(rf"(?:{_SELF}{_WHY}|{_WHY}{_SELF}){target}", line):
                return "known_reason"
            if re.fullmatch(rf"(?:{_SELF})?{target}(?:のは|理由は)、?[^。]{{2,40}}から(?:だ|です)?", line):
                return "known_reason"
            if re.fullmatch(r"理由は、?[^。]{2,40}から(?:だ|です)?", line):
                # With two decisions an unlabelled reason can belong to either.
                return "quote_unbound"
        return None

    def review(self):
        if self.kind == "話者別の発言":
            fields = {"ほかの話者の発言": list(self.context)}
        elif self.kind == "記録の書き間違い":
            fields = {"相談した記述": list(self.context[:-1]), "誤記として取り消した記述": self.context[-1]}
        else:
            fields = {"判断前の経緯": list(self.context)}
        return {**fields, "本人の判断": self.quote, "判断の理由": [self.reason] if self.reason else []}


# Only a complete request, hold and later reply can supply a shared
# object. Do not infer an answer from a plan or a reply by someone else.
_HELP_ACTIVITY = rf"(?:{_TOPIC}|引っ?越し|荷造り|(?:後)?片付け|買い物|送り迎え|子どもの世話)"
_HOUSE_TASK = r"(?:家事|掃除|片付け|洗濯|料理|食器洗い|夕食作り|食事の準備)"
_REQUESTER = rf"(?:{_PERSON}|店長|部長|課長|(?:家族|同居人|夫|妻)(?=(?:に|から){_HOUSE_TASK}を))"
_REQUEST_TASK = rf"(?:{_TOPIC}|{_HOUSE_TASK}|(?:{_HELP_ACTIVITY}の)?手伝い)"
_REQUEST = re.compile(
    rf"(?:{_SELF})?(?P<who>{_REQUESTER})(?:に|から)(?P<task>{_REQUEST_TASK})を"
    r"(?:頼まれ|依頼され|お願いされ)(?:た|ました)")
# A check or consultation must be linked to the reply by an explicit
# time marker. This says nothing about the advice or the reason.
# Keep who checked the schedule distinct from whose schedule it was.
# The preposition and its object are both part of the cited action.
_CALENDAR_PERSON = rf"(?:{_PERSON}|家族|両親)"
_SCHEDULE = r"(?:(?:翌朝|翌日|次の日|次の朝)の予定|予定表?|日程|勤務表|シフト|手帳|カレンダー)"
_OUTING_DETAILS = r"(?:(?:当日|現地|週末|行き|帰り|帰り道|行き帰り)の)?(?:(?:雨|雪|風)が(?:強くなる|強まる)(?:時間帯?|時刻)|(?:雨|雪)が(?:降る|降り始める|降り出す|やむ)(?:時間帯?|時刻)|天気予報|降水確率|降水量|降雪量|雨の強さ|風の強さ|風速|(?:最高|最低)?気温|天気|コース|歩く距離|歩く時間|登山口までの移動時間)"
_LOGISTICS = r"(?:(?:最終バス|最終電車)(?:の(?:時刻|時間))?|(?:リハーサル|本番)の(?:開始|終了)?(?:時刻|時間)|(?:(?:会場|現地|集合場所|目的地)までの|帰りの|往復の)?(?:移動|所要)時間|帰りの(?:電車|バス|新幹線)の(?:時間|時刻)|会費|上映(?:開始|終了)?(?:時刻|時間)|(?:集合|開始|終了|出発|到着|解散|受付|開場|開演|終演|開館|閉館|最終入館|最終入場)(?:予定)?(?:時間|時刻)|集合場所|会場|場所|(?:必要な)?持ち物|交通費|参加費|課題図書|読む範囲|事前課題|課題の範囲|開催(?:日時|場所|時刻|時間)|(?:始発|終電)(?:の?(?:時刻|時間))?)"
_DOCUMENT_DETAILS = r"(?:(?:提出|入稿)(?:期限|日|の締め?切り)|(?:(?:発表|会議|研修)?資料の|原稿の)?(?:ページ数|枚数|分量|文字数))"
_SHIFT_DETAILS = r"(?:(?:勤務(?:の)?(?:開始|終了)|出勤|退勤|休憩)(?:時間|時刻))"
_WORK_DETAILS = rf"(?:{_DOCUMENT_DETAILS}|{_SHIFT_DETAILS}|担当範囲|担当内容|(?:作業|勤務|準備)(?:にかかる)?時間|仕事内容|作業内容|作業量|締め?切り|締切|期限)"
_PREPARATION = r"(?:予習の(?:範囲|内容|分量)|事前(?:資料|課題)の(?:範囲|分量|内容)|事前に読む資料|事前資料|発表の担当範囲)"
_READING_DETAILS = r"(?:(?:課題図書|指定された本|本)の(?:ページ数|分量|長さ|タイトル|題名|内容)|開催日|開催曜日)"
_ADMISSION = r"(?:チケット(?:代|の(?:値段|料金|価格))|入場料|入館料|観覧料|往復の交通費)"
_DISH_DETAIL = r"(?:量|値段|価格|食材)"
_MENU_DETAILS = rf"(?:(?:お?店の)?(?:メニュー|営業時間|定休日)|料理の{_DISH_DETAIL}(?:と{_DISH_DETAIL})?|ラストオーダーの(?:時間|時刻))"
_CHECK_ITEM = rf"(?:{_MENU_DETAILS}|{_SCHEDULE}|{_LOGISTICS}|{_OUTING_DETAILS}|{_WORK_DETAILS}|{_ADMISSION}|{_PREPARATION}|{_READING_DETAILS})"
_TIME_INQUIRY = (
    rf"(?:(?:{_PERSON}|店長|課長|部長)に)?(?:(?:(?:作業|確認|準備)に)?(?:必要な|かかる)時間を|"
    rf"(?:作業時間|所要時間|勤務時間帯?|{_SHIFT_DETAILS})を|(?:何分|何時間|どのくらい|どれくらい)かかるかを?|"
    r"何時(?:から何時)?まで(?:働く|勤務する|出勤する)?かを?)(?:聞い|尋ね|確かめ|確認し)")
_PERSONAL_PLAN = rf"(?:{_CALENDAR_PERSON})との(?:約束|予定)を(?:確認し|思い出し|確かめ|見直し)"
# The whole phrase must describe what the writer checked. In particular, a
# second item after と cannot introduce a new speaker, a reason or a reply.
_ITEM_CHECK = (
    rf"(?:(?:{_CALENDAR_PERSON}(?:に|と|の)|自分の))?"
    rf"{_CHECK_ITEM}(?:[と、]{_CHECK_ITEM}){{0,2}}を(?:確認し|確かめ|見直し|見|調べ)")
_CALENDAR_CHECK = rf"(?:{_ITEM_CHECK}|{_TIME_INQUIRY}|{_PERSONAL_PLAN})"


def _before_reply(check):
    return (
        r"(?:(?:(?:即答は?|(?:すぐに?は?|その場では?)返事を?)せずに?、?)?"
        r"(?:(?:先に|まず)、?)?"
        rf"(?P<check>{check}"
        rf"|(?:{_PERSON}|家族|両親)(?:(?:に|と)相談し|の意見を聞い|と話し合っ|に確認し)|自分で考え|少し考え)"
        r"(?:てから|た(?:(?:あと|後)に?|(?:上|うえ)で))、?)?")


# A room or list of chores is something the writer checked, not the
# reason for their choice. Require the chore named in the original request.
_MEAL_TASK = re.compile(r"(?:料理|夕食作り|食事の準備)")
_MEAL_ITEM = r"(?:冷蔵庫の中身|残っている食材|家にある食材|食べる人数|帰宅時間|食事の時間)"
_MEAL_CHECK = rf"{_MEAL_ITEM}(?:と{_MEAL_ITEM})?を(?:確認し|確かめ|調べ)"
_SHIFT_TASK = re.compile(r"休日の?出勤|休日勤務|臨時出勤")
_DUTY_CHECK = r"(?:自分の)?担当(?:範囲)?を(?:確認し|確かめ|見直し)"
_CHECK_LEAD = re.compile(rf"(?:{_DUTY_CHECK}|{_CALENDAR_CHECK}|{_MEAL_CHECK})(?:てから|た(?:あと|後)に?)、?")
_HOUSE_DETAIL = r"(?:掃除する場所|掃除の範囲|片付ける場所|洗濯物の量|食器の量|作業範囲|分担する作業)"
_HOUSE_TIME = r"(?:必要な時間|所要時間|作業時間|かかる時間)"
_HOUSE_CHECK = rf"(?:{_HOUSE_DETAIL}(?:と{_HOUSE_TIME})?|{_HOUSE_TIME}と{_HOUSE_DETAIL})を(?:確認し|確かめ|調べ)"
_REQUEST_CHECK = _before_reply(rf"(?:{_DUTY_CHECK}|{_CALENDAR_CHECK}|{_HOUSE_CHECK}|{_MEAL_CHECK})")
_ANSWER = _REQUEST_CHECK + r"(?P<reply>断(?:った|りました)|引き受け(?:た|ました))"
_INVITATION_DECISION = re.compile(r"(?:行く|行かない|参加する|参加しない)(?:ことにし|と決め)(?:た|ました)")
# Daylight belongs to the invitation the writer considered. A time
# they checked is neither a deadline nor an explanation for their reply.
_DAYLIGHT = r"(?:(?:当日|現地)の)?(?:日の入り|日没|日の出)(?:の)?(?:時刻|時間)"
_WALK_CHECK = rf"(?:{_DAYLIGHT}(?:と(?:{_OUTING_DETAILS}|{_LOGISTICS}))?|(?:{_OUTING_DETAILS}|{_LOGISTICS})と{_DAYLIGHT})を(?:確認し|調べ|確かめ)"
# Match an explicit list of preparations as a whole. Checking supplies
# is a step before the decision, never its inferred reason.
_STUDY_CHECK = rf"(?:当日の持ち物と{_PREPARATION}|{_PREPARATION}と当日の持ち物)を(?:確認し|調べ|確かめ)"
_INVITATION_CHECK = _before_reply(rf"(?:{_CALENDAR_CHECK}|{_WALK_CHECK}|{_STUDY_CHECK})")
_INVITED = re.compile(
    rf"(?P<first>{_SELF})?(?P<who>{_INVITER})(?:に|から)(?P<task>{_INVITED_ACTIVITY})(?:に|へ)誘われ"
    rf"(?:(?:た|ました)。|て、?|、|た(?:が|けど|けれども?)、)(?P<last>{_SELF})?" + _INVITATION_CHECK +
    r"(?P<reply>(?:(?:その)?お?誘いを)?(?:断った|断りました|お断りした|お断りしました)|"
    r"(?:(?:その)?お?誘いに)?応じ(?:た|ました)|"
    rf"(?:行く|参加する|行かない|参加しない)と(?:返事を?し|返信し|答え|伝え)(?:た|ました)|{_INVITATION_DECISION.pattern})")
# “自分の締め切り” belongs to the writer, not to the document
# someone else asked them to review. Keep the whole request and reply.
_REVIEW_TASK = re.compile(r"(?:(?:研修|会議|発表)?資料|原稿)の(?:確認|チェック)")
_OWN_CHECK = re.compile(rf"(?:自分の(?:締め?切り|提出期限|入稿日)を(?:確認し|確かめ|見直し)|{_DUTY_CHECK})")
_DIRECT_REPLY = re.compile(
    rf"(?P<subject>{_SELF})?(?P<who>{_REQUESTER})(?:に|から)(?P<task>{_REQUEST_TASK})を"
    r"(?:頼まれ|依頼され|お願いされ)(?:て、?|、|た(?:が|けど|けれども?)、)" + _ANSWER)
_ONLY_REPLY = re.compile(rf"(?:{_SELF})?" + _ANSWER)
_REPLY_PREFIX = rf"(?:(?:{_SELF})?(?P<why>{_WHY}))?(?:{_SELF})?"
_PAUSE = r"(?:いったん|一旦|一度)?(?:返事|返答)[をは](?:いったん|一旦|一度)?保留に?し"
_HOLD = re.compile(_REPLY_PREFIX + rf"(?P<act>{_PAUSE}(?:た|ました))")
_NEXT_MORNING = r"(?:翌朝|翌日の朝|次の日の朝)"
_REPLY_TIME = rf"{_NEXT_MORNING}|翌日|次の日|後日|翌週|その日の夜"
_LATER = re.compile(rf"(?P<when>{_REPLY_TIME})(?:には?|は)?、?(?:{CHECK_BEFORE_REPLY})?" + _REPLY_PREFIX +
                    r"(?P<act>断(?:った|りました)|引き受け(?:た|ました))")


@dataclass(frozen=True)
class DelayedReply(Decision):
    task: str
    when: str
    requester: str
    checked: str = ""

    @property
    def time_pattern(self):
        # Keep the exact expression in the citation, but do not ask about
        # the same morning twice merely because another spelling was used.
        return _NEXT_MORNING if re.fullmatch(_NEXT_MORNING, self.when) else self.when

    def matches_later_question(self, question):
        if not self.when:
            return False
        # The old question omitted the requester. Accept its exact wording
        # only after the map has verified the issued source, span and ID.
        verb = "引き受ける" if self.act.startswith("引き受け") else "断る"
        return question == self.question or (
            not self.checked and self.when in ("翌日", "翌朝", "次の日", "後日")
            and question == _later_question(self.task, self.when, verb))

    def review(self):
        request, hold, *answers = self.context
        return {"依頼": request, "保留したとき": hold, "後の返事": "。".join(answers),
                "今回尋ねる場面": self.kind, "本人の判断": self.quote,
                "判断の理由": [self.reason] if self.reason else []}

    def matches(self, quote):
        # A model can quote both consecutive sentences verbatim. The
        # question receipt still points only to the reply in the ledger.
        if self.checked and len(self.context) == 4 and quote == "。".join(self.context[2:]):
            return True
        if not self.quote.endswith(quote):
            return False
        if quote.endswith(self.act):
            return True
        return self.act.endswith(quote) and _HOLD.fullmatch(quote) is not None

    def same_prompt(self, prompt):
        # The home question can name both steps, even though only one
        # is being asked about. Match the requested reply at the end.
        if self.task not in prompt or "頼まれ" not in prompt:
            return False
        if not self.when:
            target = _PAUSE + "た"
        else:
            verb = "断った" if self.act.startswith("断") else "引き受けた"
            step = rf"(?:{re.escape(self.checked)}てから、?)?" if self.checked else ""
            target = rf"(?:{self.time_pattern})に?、?{step}(?:{self.task}を)?{verb}"
        return bool(re.search(target + r"のは(?:なぜ|どうして)ですか[？?]$", prompt))

    def sibling_status(self, text):
        if not source_context_allows_finite_hints(text):
            return "quote_unbound"
        for other in delayed_replies(text):
            if (other.context[0] == self.context[0] and other.kind == self.kind
                    and self.time_pattern == other.time_pattern):
                if other.act != self.act:
                    return "quote_unbound"
                if other.reason:
                    return "known_reason"
        for line in text.strip().strip("。").split("。"):
            if self.when:
                line = re.sub(rf"^{self.time_pattern}(?:には?|は)?、?", "", line)
            target = re.escape(self.act)
            if self.kind == "保留したとき":
                target = _PAUSE + "た"
            elif self.act.startswith("断"):
                target = "断った"
            elif self.act.startswith("引き受け"):
                target = "引き受けた"
            if re.fullmatch(rf"(?:{_SELF})?(?:{self.task}を)?{target}(?:のは|理由は)、?[^。]{{2,40}}から(?:だ|です)?", line):
                return "known_reason"
        return super().sibling_status(text)


def _later_question(task, when, verb):
    mark = "後日" if when == "後日" else f"返事を保留した{when}"
    return f"{mark}、{task}を{verb}決め手になったのは何でしたか？"


def timed_reply(when, reply):
    return when + ("に" if when in ("翌日", "次の日", "翌週", "その日の夜", "翌日の朝", "次の日の朝") else "") + reply


def delayed_replies(text):
    if "保留" not in text or not source_context_allows_finite_hints(text):
        return ()
    # A contrast may connect the two statements in one sentence.
    # Each quoted clause must still be a literal substring of the record.
    lines = tuple(s.strip() for s in re.split(
        rf"。|(?<=た)(?:が|けど|けれども?)、(?={_REPLY_TIME})", text.strip().removesuffix("。")))
    if len(lines) not in (3, 4) or not (request := _REQUEST.fullmatch(lines[0])):
        return ()
    hold, later = _HOLD.fullmatch(lines[1]), _LATER.fullmatch("。".join(lines[2:]))
    if not hold or not later:
        return ()
    task, who, when = request["task"], request["who"], later["when"]
    first = f"{who}から{task}を頼まれたとき、返事を保留したのはなぜですか？"
    reply = "引き受けた" if later["act"].startswith("引き受け") else "断った"
    last = f"{who}から{task}を頼まれて返事を保留したあと、{timed_reply(when, reply)}のはなぜですか？"
    checked = later["checked"] or ""
    if checked:
        last = f"{who}から{task}を頼まれたとき、{timed_reply(when, checked)}てから{reply}のはなぜですか？"
    return (
        DelayedReply(lines[1], hold["act"], first, "保留したとき", lines, hold["why"] or "", task, "", who),
        DelayedReply(lines[-1], later["act"], last, "後の返事", lines, later["why"] or "", task, when, who, checked),
    )


@dataclass(frozen=True)
class TaskReply(Decision):
    """One named task in a list, with its own reply and reason."""
    task: str
    when: str
    other_tasks: tuple[str, ...]
    requester: str = ""
    previous_question: str = ""
    checked: str = ""
    # None means there was no second mention to bind. The empty string
    # means an omitted subject in a reply such as「母の依頼は断った」.
    repeated_author: str | None = field(default=None, kw_only=True)

    shared_request: bool = field(default=False, kw_only=True)

    @property
    def adjacent_reply(self):
        return self.kind in {"依頼への返事", "誘いへの返事"} and len(self.context) == 2

    def review(self):
        if self.kind == "依頼への返事":
            step = {"返事の前にしたこと": self.checked, "今回尋ねる返事": self.act} if self.checked else {}
            return {**step, "依頼": self.context[0], "今回尋ねる作業": f"{self.requester}から頼まれた{self.task}",
                    "本人の判断": self.quote, "判断の理由": []}
        if self.shared_request:
            return {"依頼": self.context[0], "返事": list(self.context[1:]),
                    "今回尋ねる作業": f"{self.requester}から頼まれた{self.task}",
                    "本人の判断": self.quote, "判断の理由": []}
        if self.kind == "依頼者ごとの返事" and len(self.context) == 2:
            return {"一つ目の依頼と返事": self.context[0], "二つ目の依頼と返事": self.context[1],
                    "今回尋ねる作業": f"{self.requester}から頼まれた{self.task}",
                    "本人の判断": self.quote, "判断の理由": []}
        if (self.requester and len(self.context) == 4
                and self.context[1].endswith(("頼まれた", "頼まれました", "依頼された", "依頼されました"))):
            return {"依頼": list(self.context[:2]), "返事": list(self.context[2:]),
                    "今回尋ねる作業": f"{self.requester}から頼まれた{self.task}",
                    "本人の判断": self.quote, "判断の理由": [self.reason] if self.reason else []}
        if self.requester:
            return {"一つ目の依頼と返事": list(self.context[:2]), "二つ目の依頼と返事": list(self.context[2:]),
                    "今回尋ねる作業": f"{self.requester}から頼まれた{self.task}", "本人の判断": self.quote,
                    "判断の理由": [self.reason] if self.reason else []}
        fields = {"依頼": self.context[0]}
        replies = self.context[1:]
        if self.when and len(replies) == len(self.other_tasks) + 2:
            fields["最後の記述"] = replies[-1]
            replies = replies[:-1]
        for label, reply in zip(("一つ目の返事", "二つ目の返事", "三つ目の返事"), replies):
            fields[label] = reply
        return {**fields, "今回尋ねる作業": self.task, "本人の判断": self.quote,
                "判断の理由": [self.reason] if self.reason else []}

    def matches(self, quote):
        if self.kind == "依頼者ごとの返事" and (len(self.context) == 2 or self.repeated_author is not None):
            # Keep the requester in the same sentence as the decision.
            return quote == self.quote
        # A bare verb repeated in both clauses cannot identify just one.
        # Only a whole, explicitly checked lead-in may recover the one
        # directly attached reply. Rebind and review its literal sentence.
        if (self.checked and (self.adjacent_reply or self.kind == "依頼への返事")
                and _CHECK_LEAD.fullmatch(quote)
                and (self.quote.endswith(quote + self.act) or self.quote.endswith(quote + "、" + self.act))):
            return True
        if self.adjacent_reply and quote == "。".join(self.context):
            return True
        return (self.quote.endswith(quote) and quote.endswith(self.act)
                and (len(self.context) == 1 or sum(line.endswith(quote) for line in self.context[1:]) == 1))

    def matches_question(self, prompt):
        # One earlier revision already named the document just once
        # but still asked for the deciding factor. Match the whole prompt.
        if (prompt and self.checked and self.previous_question and self.task.startswith(("会議資料の", "研修資料の"))
                and prompt == self.previous_question.replace(self.checked, display_check(self.task, self.checked), 1)):
            return True
        # The calendar-only form also appeared with the complete reply
        # as its citation. Never match it by the verb alone.
        if (self.checked == "予定を確認した" and (_MEAL_TASK.fullmatch(self.task) or _SHIFT_TASK.fullmatch(self.task))
                and self.quote.endswith("予定を確認してから" + self.act)):
            verb = "断る" if self.act.startswith("断") else "引き受ける"
            if prompt == f"「{self.quote}」と書いていましたが、予定を確認したあと、{verb}決め手になったのは何でしたか？":
                return True
        # Older questions about a changed reply had two variants, with
        # and without the redundant その後に. Keep both exact readings.
        return bool(prompt and (prompt in (self.question, self.previous_question)
                                or (self.when == "その後" and prompt ==
                                    self.previous_question.replace("あと、その後に", "あと、"))))

    def same_prompt(self, prompt):
        if self.matches_question(prompt):
            return True
        verb = "断" if self.act.startswith("断") else "引き受け"
        if self.checked:
            if prompt == f"「{self.quote}」と書いていましたが、そうしたのはなぜですか？":
                return True
            return bool((self.task in prompt or self.checked in prompt)
                        and re.search(rf"{verb}(?:る|った|た)(?:のは、?|とき、?)?(?:なぜ|どうして|決め手|理由)", prompt))
        if self.kind == "依頼への返事":
            return bool(self.task in prompt and verb in prompt and re.search("なぜ|どうして|決め手|理由", prompt))
        if self.requester:
            if self.repeated_author is not None and self.requester + "の" + self.task in prompt and verb in prompt:
                return True
            # Both particles can name the requester ("同僚に頼まれた"
            # and "同僚から頼まれた"). An addressee alone is not enough.
            if self.requester + "から" in prompt:
                return (self.task in prompt or self.requester + "からの依頼" in prompt) and verb in prompt
            return (verb in prompt and self.task in prompt and bool(re.search(
                rf"{re.escape(self.requester)}に(?:{re.escape(self.task)}を)?(?:頼まれ|依頼され)", prompt)))
        return bool(re.search(rf"{re.escape(self.task)}(?:を|は|だけは?)、?{verb}", prompt))

    def sibling_status(self, text):
        if not source_context_allows_finite_hints(text):
            return "quote_unbound"
        if self.kind == "依頼者ごとの返事" and self == unexplained_request("。".join(self.context), text):
            return None
        for clause in text.strip().removesuffix("。").split("。"):
            if self.requester and re.search(r"依頼|頼まれ|お願いされ|断っ|断り|引き受け|理由|から(?:だ|です)?$", clause):
                # A second field naming only the shared task may concern either requester.
                return "quote_unbound"
            if self.task in clause:
                verb = "断った" if self.act.startswith("断") else "引き受けた"
                if re.fullmatch(rf"(?:{_SELF})?{self.task}(?:を|は|だけは?){verb}(?:のは|理由は)、?.+から(?:だ|です)?", clause):
                    return "known_reason"
                return "quote_unbound"
            if re.search(r"理由|から(?:だ|です)?$|断っ|断り|引き受け|やめた|仮の話|なくなった", clause):
                # An explanation naming another task says nothing about this one.
                if not any(re.fullmatch(rf"(?:{_SELF})?{re.escape(task)}(?:を|は)(?:断った|引き受けた)"
                                        r"(?:のは|理由は)、?.+から(?:だ|です)?", clause)
                           for task in self.other_tasks):
                    return "quote_unbound"
        return None


@dataclass(frozen=True)
class InvitationReply(TaskReply):
    """A reply to an invitation is neither a task nor proof of attendance."""
    forms: tuple[str, str] = ()

    @property
    def decision_only(self):
        return _INVITATION_DECISION.fullmatch(self.act) is not None

    @property
    def checked_reply(self):
        # In one sentence, the draft can repeat just the check and reply.
        # Keep the exact conjunction, speaker and response from the record.
        if self.checked and (match := _INVITED.fullmatch(self.quote)) and match["check"]:
            return self.quote[match.start("check"):]
        return ""

    def matches_question(self, prompt):
        if self.checked and self.question.endswith("どんな理由で誘いを断りましたか？"):
            old = f"{self.requester}から{self.task}に誘われ、{self.checked}あと、{self.forms[0]}のはなぜですか？"
            if prompt == old:
                return True
        return super().matches_question(prompt)

    def review(self):
        step = {"判断の前にしたこと": self.checked} if self.checked else {}
        return {**step, "誘った人": self.requester, "誘いの内容": self.task,
                "今回尋ねる判断" if self.decision_only else "今回尋ねる返事": self.act,
                "本人の判断": self.quote, "判断の理由": []}

    def same_prompt(self, prompt):
        if self.matches_question(prompt) or prompt == f"「{self.quote}」と書いていましたが、そうしたのはなぜですか？":
            return True
        same_action = "断" in prompt if "断" in self.act else self.forms[0] in prompt or self.act in prompt
        return bool(same_action and (self.task in prompt or self.quote in prompt or self.checked and self.checked in prompt)
                    and re.search("なぜ|どうして|決め手|理由", prompt))

    def sibling_status(self, text):
        if re.search(r"誘い|誘われ|応じ|返事|伝えた|答えた|返信|参加し|行く|行かない", text):
            return "quote_unbound"
        return super().sibling_status(text)


def _invitation_reply(text, parts):
    match = _INVITED.fullmatch(text.removesuffix("。"))
    if not match:
        return ()
    speakers = {actor.rstrip("、")[:-1] for actor in match.group("first", "last") if actor}
    who, task, act = match.group("who", "task", "reply")
    if (match["check"] and re.fullmatch(_WALK_CHECK, match["check"])
            and task not in ("散歩", "散策", "ハイキング", "登山", "山登り")):
        return ()
    if (match["check"] and re.fullmatch(_STUDY_CHECK, match["check"])
            and task not in ("勉強会", "研究会")):
        return ()
    # A final 行くと伝えた has an explicit speaker and a closed reply.
    # Check the rest for quotations, corrections or another speaker.
    context = text[:match.start("reply")] if "と伝え" in act else text
    if len(speakers) > 1 or not source_context_allows_finite_hints(context):
        return ()
    forms = _invitation_forms(act, task)
    if _INVITATION_DECISION.fullmatch(act):
        stem = act.removesuffix("ました") if act.endswith("ました") else act.removesuffix("た")
        forms = stem + "た", stem + "ました"
    if not forms:
        return ()
    checked = match["check"] + "た" if match["check"] else ""
    lead = f"{who}から{task}に誘われ" + (f"、{checked}あと、" if checked else "たとき、")
    question = f"{lead}{forms[0]}のはなぜですか？"
    # Name the decision again when details of the route separate it
    # from the invitation. A weather check is not itself a refusal reason.
    if (task in ("ハイキング", "散策", "山登り", "登山") and forms[0] == "断った"
            and re.search(r"行き|帰り|強くなる|強まる", checked)):
        question = f"{lead}どんな理由で誘いを断りましたか？"
    # Older issued prompts cited the same complete clause. Only a question
    # about the decision, never a question about the check, binds its reason.
    previous = ""
    if len(parts[-1]) >= 6:
        citation = f"「{parts[-1]}」と書いていましたが、"
        if act.endswith(("断った", "断りました")):
            previous = citation + "そのとき、何が決め手になりましたか？"
        elif act.endswith(("ことにした", "ことにしました")):
            previous = citation + "そう決めたのは、どんな理由からですか？"
    return (InvitationReply(parts[-1], act, question, "誘いへの返事", parts, "", task, "", (),
                            who, previous_question=previous, checked=checked, forms=forms),)


# In these accounts the request and its reply share one sentence.
# Task and actor must be explicit in each, not carried over from a
# preceding request. A requester is not necessarily the person replying.
_INLINE_WHO = rf"(?:{_NAMED_REQUESTER}|{_PERSON}|叔父|叔母|伯父|伯母|隣人|[一-龥々]{{1,4}}さん)"
_INLINE_TASK = rf"(?:{_NAMED_TASK}|雪かき|[一-龥々]{{1,8}}までの送迎)"
_INLINE_REQUESTS = tuple(re.compile(
    rf"(?P<before>{_SELF})?(?P<who>{_INLINE_WHO})" + form
    + rf"(?P<after>{_SELF})?(?P<reply>断った|引き受けた)")
    for form in (
        r"(?:に|から)頼まれた(?P<task>[^。、]{1,32})を",
        r"(?:に|から)(?P<task>[^。、]{1,32})を頼まれて、?",
        r"からの(?P<task>[^。、]{1,32})の依頼(?:を|は)",
    ))


_CAUSE_BEFORE_TASK = re.compile(
    rf"(?:た|い|る|だ)(?:ので|から)、?(?:{_SELF})?{_INLINE_WHO}(?:に|から)頼まれた{_INLINE_TASK}を")


def _inline_reply(line, *, fragment=False):
    for pattern in _INLINE_REQUESTS:
        match = pattern.search(line) if fragment else pattern.fullmatch(line)
        if match and match.end() == len(line):
            return match


# In adjacent sentences, the possessive alone does not identify who
# asked for the work. Require the matching request, its writer's own
# response and the same requester and task in both sentences.
# A noun formed from a verb can end in kana (水やり, 皿洗い).
# Only try a broader reading with complete, adjacent request/answer
# pairs. Keep the full object, including its modifier, in both pairs.
_NOUN_ACTION = r"[一-鿿々ァ-ヺー]{1,10}(?:[きぎしちびみりい][一-鿿々]{1,6})?(?:[いきぎしちびみりけせめれ]|[ぁ-ん]{1,2}り)"
_NAMED_ACTION = rf"(?:[一-鿿々ァ-ヺー]{{1,10}}の)?{_NOUN_ACTION}"
_REPEATED_REQUEST = re.compile(
    rf"(?P<before>{_SELF})?(?P<who>{_INLINE_WHO}|甥|姪|従[兄姉弟妹])(?:に|から)(?P<also>も)?"
    rf"(?P<task>{_INLINE_TASK}|(?:引っ?越しの)?荷造り|(?P<named_action>{_NAMED_ACTION}))を(?P<help>手伝ってほしいと)?(?:頼まれた|依頼された)。"
    rf"(?P<author>{_SELF})?(?P=who)(?:(?:の|(?:から|に)頼まれた)(?P=task)|(?P<short>の依頼|の分))"
    r"(?:を|は)(?P<reply>断った|引き受けた)")


# In a second, contrasting sentence the requester may be restated
# after けど. Keep that reply in the sentence naming its requester.
_NAMED_CONTRAST = re.compile(
    rf"(?P<who>{_INLINE_WHO})(?:に|から)も(?P<task>{_INLINE_TASK})を頼まれた(?:けど|が)、?"
    r"(?P=who)の(?:方|分|依頼)は(?P<reply>断った|引き受けた)")


def _explicit_replies(lines):
    authors = set()
    replies = []
    for offset in (0, len(lines) // 2):
        writer = None
        if len(lines) == 2:
            line = lines[offset]
            if offset and (m := _NAMED_CONTRAST.fullmatch(line)):
                writer = ""
            else:
                m = _inline_reply(line)
                if not m or (m["before"] and m["after"]) or not re.fullmatch(_INLINE_TASK, m["task"]):
                    return ()
        else:
            line = lines[offset + 1]
            m = _REPEATED_REQUEST.fullmatch(lines[offset] + "。" + line)
            if not m or (offset == 0 and m["also"]) or not (m["author"] or m["short"]):
                return ()
            if m["named_action"]:
                # Require literal support for every occurrence of a
                # previously unseen task. Do not expand の分 or の依頼.
                if (m["short"] or m["help"]
                        or re.search(r"断り|取り消し|引き受け|言い直し|振り|ふり|撤回|中止|伝言|延期|保留", m["task"])):
                    return ()
            writer = (m["author"] or "").rstrip("はが、")
            authors.update(x.rstrip("はが、") for x in (m["before"], m["author"]) if x)
            if len(authors) > 1:
                return ()
        who, task, act = m.group("who", "task", "reply")
        if len(lines) == 4 and m["help"]:
            task += "の手伝い"
        if re.search("仮|訂正|他人|別人|代わり|本人|前者|後者|代行|代理|誰か|未定|両方|不明|指示|伝聞|依頼", who + task):
            return ()
        if replies and (task != replies[0].task or act == replies[0].act
                        or who.removesuffix("さん") == replies[0].requester.removesuffix("さん")):
            return ()
        question = f"{who}から{task}を頼まれたとき、{act}のはなぜですか？"
        verb = "断る" if act.startswith("断") else "引き受ける"
        previous = f"「{line}」と書いていましたが、{verb}決め手になったのは何でしたか？"
        replies.append(TaskReply(line, act, question, "依頼者ごとの返事", lines, "", task, "", (), who,
                                 previous, repeated_author=writer))
    return tuple(replies)


# A single sentence can establish two distinct requests. Require an
# explicit distribution and a matching name on each of the two replies.
# Neither the stated order nor a shared noun is enough to bind a motive.
_TWO_PARTIES = re.compile(
    rf"(?P<first>{_INLINE_WHO})と(?P<second>{_INLINE_WHO})から(?:別々に|それぞれ)"
    rf"(?P<work>{_INLINE_TASK}|[一-龥々ァ-ヶー]{{1,10}}の[一-龥々]{{1,6}}[みりい][一-龥々]{{1,6}}[てけ])を(?:頼まれた|依頼された)")
_PERSONAL_PART = re.compile(
    rf"(?P<who>{_INLINE_WHO})の(?P<object>[^。、]{{1,32}})[はを](?P<verb>断った|断って|引き受けた|引き受けて)")


def _distributed_replies(lines):
    if len(lines) not in (2, 3) or not (head := _TWO_PARTIES.fullmatch(lines[0])):
        return ()
    parties = {head['first'], head['second']}
    task = head['work']
    if (len({who.removesuffix('さん') for who in parties}) != 2
            or re.search('仮|訂正|他人|別人|代行|代理|未定|不明|指示|伝聞|依頼|取消|取り消|撤回|中止|保留|返答|伝言', lines[0])
            or parties.intersection(('皆', 'みんな', '家族', '親', '両親', 'チーム', 'メンバー'))):
        return ()
    parts = lines[1].split('、') if len(lines) == 2 else lines[1:]
    if len(parts) != 2:
        return ()
    replies = []
    for i, line in enumerate(parts):
        part = _PERSONAL_PART.fullmatch(line)
        if (not part or part['who'] not in parties
                or part['object'] not in ('分', '頼み', '依頼', task)
                or part['verb'].endswith('て') != (i == 0 and len(lines) == 2)):
            return ()
        who = part['who']
        parties.remove(who)
        act = '断った' if part['verb'].startswith('断') else '引き受けた'
        if replies and replies[0].act == act:
            return ()
        question = f"{who}から{task}を頼まれたとき、{act}のはなぜですか？"
        replies.append(TaskReply(line, act, question, "依頼者ごとの返事", lines, "", task, "", (), who,
                                 repeated_author="", shared_request=True))
    return tuple(replies)


# Close only the matched request. These clauses tell us why the writer
# made a choice, not whether a stop or the requested work took place.
_RESOURCE = r"(?:必要な|予備の)?(?:部品|材料|用具|道具|工具|機材|資材|用品|食材|備品|ミシン|自転車|車)が"
_LOCATION = r"(?:家|自宅|手元|職場|会社|店|倉庫|学校|工房|実家)に"
_PRACTICAL_REASON = re.compile(
    rf"(?:{_RESOURCE}{_LOCATION}|{_LOCATION}{_RESOURCE})(?:ある|あった|ない|なかった)"
    r"|(?:行き|帰り|帰り道|通り道|仕事帰り|学校帰り|出勤前|退勤後)に(?:立ち)?寄れ(?:る|ない)"
    r"(?:店|場所|ところ|所|駅|お店|スーパー|郵便局|図書館|薬局|施設)(?:だ|だった)"
    r"|[一-龥々ァ-ヶー]{1,12}を(?:先に|事前に|前もって)(?:見せて|送って|貸して|渡して)もらえた"
    r"|(?:自転車の|車の)?(?:かご|カゴ|荷台|トランク|箱|袋)に入りきらな(?:い|かった)")


def _request_reason_given(clause):
    return explicit_request_reason(clause + "から") or bool(_PRACTICAL_REASON.fullmatch(clause))


def _distributed_reason(reply, other):
    # Used only to close this question. The explanation is not transferred
    # to the other request, even if the two share the same task.
    who = re.escape(reply.requester)
    item = rf"{who}(?:の(?:頼み|分|依頼)|からの依頼)"
    reason = (re.fullmatch(rf"{item}を{reply.act}(?:のは|理由は)、?([^。、]{{2,36}})から(?:だ|です)?。?", other)
              or re.fullmatch(rf"{item}は、?([^。、]{{2,36}})(?:ので|から)、?{reply.act}。?", other))
    if not reason or re.search(rf"{_INLINE_WHO}|訂正|引き受け|断っ|取り消|伝聞|別件|ではなく|頼まれ|[「」]", reason[1]):
        return False
    return bool(_request_reason_given(reason[1]) or re.fullmatch(
        r"(?:ちょうど)?[一-龥々ァ-ヶー]{1,12}(?:の予約があった|に間に合わなくなる|と重なった|を(?:読んで|見て|やって)みたかった)", reason[1]))


def _same_work_replies(text):
    if not source_context_allows_finite_hints(text):
        return ()
    lines = tuple(text.removesuffix("。").split("。"))
    if distributed := _distributed_replies(lines):
        return distributed
    if len(lines) == 2:
        return _explicit_replies(lines)
    if not (account := read_requesters(text)):
        return _explicit_replies(lines) if len(lines) == 4 else ()
    replies = []
    named = account.decisions[0].requester
    grouped = lines[1].endswith(("頼まれた", "頼まれました", "依頼された", "依頼されました"))
    for line, decision in zip(lines[2:] if grouped else lines[1::2], account.decisions, strict=True):
        act = re.search(r"引き受け(?:た|ました)$|断(?:った|りました)$", line)
        if not act:
            return ()
        who = decision.requester or decision.task.removesuffix("からの依頼")
        task = decision.task if named else account.work
        verb = "断る" if decision.answer == "断った" else "引き受ける"
        context = f"{who}から{task}を頼まれたとき、"
        previous = f"{context}{verb}決め手になったのは何でしたか？"
        question = f"{context}{decision.answer}のはなぜですか？"
        replies.append(TaskReply(line, act.group(), question, "依頼者ごとの返事", lines, decision.reason,
                                 task, "", (), who, previous_question=previous))
    return tuple(replies)


def _explicitly_explained(reply, other):
    # The reason is used solely to avoid a duplicate question. Never
    # attach it to the other reply or infer it from a nearby topic.
    who, task = re.escape(reply.requester), re.escape(reply.task)
    author = _SELF
    if reply.shared_request and _distributed_reason(reply, other):
        return True
    possessive = ""
    if reply.repeated_author is not None:
        if reply.repeated_author:
            author = re.escape(reply.repeated_author) + "[はが]、?"
        possessive = rf"|{who}の{task}を"
    statement = rf"(?:{who}(?:から|に)頼まれた{task}を|{who}からの{task}の依頼を{possessive}){reply.act}"
    subject = rf"(?:{author})?"
    fact = r"([^。、]{2,36})"
    if reply.repeated_author is not None:
        # A task before は can precede its explanation and the reply.
        # Only suppress a question. Do not infer an unstated motive.
        topic_task = task.removesuffix("の手伝い") if "手伝ってほしいと" in reply.context[0] else task
        named = rf"(?:{who}(?:から|に)頼まれた{topic_task}|{who}の{topic_task})"
        topic = re.fullmatch(rf"{subject}{named}は、?{fact}(ので|から|くて)、?{reply.act}。?", other)
        if topic and not re.search(rf"(?:{_INLINE_WHO})(?:は|が)|訂正|断っ|引き受け|取り消|ではなく", topic[1]):
            if topic[2] == "くて":
                return bool(re.fullmatch(r"[^、。「」]{0,24}(?:お礼|恩返し|お返し|お祝い|手伝い)をした", topic[1]))
            return bool(_request_reason_given(topic[1]) or
                        re.fullmatch(r"[一-龥々ァ-ヶー]{1,10}と重なった", topic[1]))
    cause = (re.fullmatch(rf"{subject}{statement}(?:のは、?|理由は、?|。){fact}から(?:だ|です)?。?", other)
             or re.fullmatch(rf"{subject}{fact}(?:ので|から)、?{statement}。?", other)
             or re.fullmatch(rf"{fact}(?:ので|から)、?{author}{statement}。?", other))
    if not cause or re.match(_INLINE_WHO, cause[1]):
        return False
    return bool(_request_reason_given(cause[1]) or re.fullmatch(
        r"[一-龥々ァ-ヶー]{1,10}(?:を忘れた|が足りな(?:い|かった)|が(?:短|長)かった|と重なった)"
        r"|(?:行き|帰り|帰り道|通り道)に寄れ(?:る|た)|(?:雨|雪)が(?:降ってきた|降り始めた|やんだ)", cause[1]))


def unexplained_request(text, other):
    """A complete reason in the other field can close just one of two requests."""
    if not source_context_allows_finite_hints(other):
        return None
    replies = _same_work_replies(text)
    if len(replies) != 2 or any(item.reason for item in replies):
        return None
    shared = replies[0].task == replies[1].task
    for explained, remaining in (replies, replies[::-1]):
        if ((len(explained.context) == 2 or explained.repeated_author is not None)
                and _explicitly_explained(explained, other.strip())):
            return remaining
        person = re.escape(explained.requester) + r"(?:から|に)"
        task = re.escape(explained.task)
        passive = r"(?:頼まれた|依頼された)"
        # A task name can stand alone only when it selects a unique request.
        who = rf"(?:{person}{passive})"
        subject = who if shared else who + "?"
        # A time clause must name both the requester and the task. Only
        # the writer can be the explicit subject of the following reply.
        when = rf"{person}{task}を{passive}(?:とき|時)に?、?(?:{_SELF})?"
        act = "断った" if explained.act.startswith("断") else "引き受けた"
        cause = re.fullmatch(
            rf"(?:{subject}{task}を|{when}){act}(?:のは|理由は)、?"
            r"([^。]+)。?", other.strip())
        if cause and explicit_request_reason(cause[1]):
            return remaining
    return None


def display_check(task, checked):
    """Keep the complete quote for attribution. Name the document only once in the sentence."""
    if task == "掃除":
        return checked.removeprefix("掃除する").removeprefix("掃除の")
    if doc := re.fullmatch(r"((?:研修|会議|発表)?資料|原稿)の(?:確認|チェック)", task):
        # 「資料」is not the same object as「会議資料」. Keep modifiers
        # such as 自分の, and shorten only an exact copy of the request.
        detail, count = re.subn(rf"(^|[と、]){doc[1]}の", r"\1", checked)
        if count:
            return detail.replace("を確認した", "を確かめた")
    return checked


def task_replies(text):
    # The immediate answer can form a separate sentence. Only a single
    # request and a reply with no other object or speaker can share a task.
    line = text.removesuffix("。")
    parts = tuple(line.split("。"))
    if "誘われ" in line and len(parts) <= 2:
        # A line break can separate the invitation and the reply. Only use
        # the normalized boundary to parse the pair. The cited reply must
        # still be the exact, complete second line of the original field.
        if "\n" in line:
            parts = tuple(re.split(r"。?\r?\n[ 　]*", line))
            if len(parts) != 2 or any(not part or "。" in part for part in parts):
                return ()
            return _invitation_reply("。".join(parts), parts)
        return _invitation_reply(text, parts)
    if "\n" in line:
        # Keep the actual quote untouched. A newline may only separate the
        # complete passive request from that person's complete reply.
        pair = re.split(r"。?\r?\n[ 　]*", line)
        if len(pair) == 2 and _REQUEST.fullmatch(pair[0]) and _ONLY_REPLY.fullmatch(pair[1]):
            return task_replies("。".join(pair))
    if len(parts) == 2 and "引き受け" in parts[-1]:
        from .cores.analysis.paired_requests import time_reply
        if (timed := time_reply(text)) and timed.slot and not timed.reason and source_context_allows_finite_hints(text):
            question = f"{timed.who}から{timed.task}を頼まれたとき、{timed.plain}のはなぜですか？"
            previous = f"「{parts[1]}」と書いていましたが、そのとき、何が決め手になりましたか？"
            return (TaskReply(parts[1], parts[1], question, "依頼への返事", parts, "", timed.task, "", (),
                              timed.who, previous_question=previous),)
    request = reply = _DIRECT_REPLY.fullmatch(line)
    # An omitted subject can still connect a passive request, an explicit
    # check and a completed reply within one uninterrupted sentence.
    if (request and not request["subject"]
            and not (_REVIEW_TASK.fullmatch(request["task"]) and _OWN_CHECK.fullmatch(request["check"] or ""))
            and not re.fullmatch(
            rf"(?:{_TIME_INQUIRY}|{_PERSONAL_PLAN}|{_MEAL_CHECK})", request["check"] or "")):
        request = reply = None
    if len(parts) == 2 and (request := _REQUEST.fullmatch(parts[0])):
        reply = _ONLY_REPLY.fullmatch(parts[1])
        speakers = {actor[0].rstrip("、")[:-1] for part in parts if (actor := re.match(_SELF, part))}
        if len(speakers) > 1:
            return ()
    # 「兄と話し合って」 is a discussion, not reported speech. Only
    # exclude the verb in the matched check, and screen both sides.
    context = (text.rsplit("と話し合っ", 1)
               if request and reply and (reply["check"] or "").endswith("と話し合っ") else (text,))
    # In the fully matched passive form お願いされた the character 願
    # belongs to the request, not a wish. Check everything else verbatim,
    # including the task itself. Never change the original citation.
    if request and reply and text.startswith("をお願いされ", request.end("task")):
        context = (context[0].replace("をお願いされ", "を頼まれ", 1), *context[1:])
    if request and reply and source_context_allows_finite_hints(*context):
        who, task, act = request["who"], request["task"], reply["reply"]
        if re.match(r"仮定|仮想|架空|訂正|例文|前者|後者|両方|片方", task):
            return ()
        answer = "断った" if act.startswith("断") else "引き受けた"
        question = f"{who}から{task}を頼まれたとき、{answer}のはなぜですか？"
        # The earlier writer cited the whole one-sentence account, or
        # only the second sentence if it met the original length check.
        quote = parts[-1]
        body = "そうしたのはなぜですか？"
        if len(parts) == 2 and quote.endswith("は" + act):
            verb = "断る" if act.startswith("断") else "引き受ける"
            body = f"{verb}決め手になったのは何でしたか？"
        previous = f"「{quote}」と書いていましたが、{body}" if len(quote) >= 6 else ""
        checked = ""
        if reply["check"]:
            cooking = _MEAL_TASK.fullmatch(task)
            meal = re.fullmatch(_MEAL_CHECK, reply["check"])
            if meal:
                items = meal[0].split("を", 1)[0].split("と")
                if not cooking or len(set(items)) != len(items):
                    return ()
            household = re.fullmatch(_HOUSE_CHECK, reply["check"])
            if household and (not re.fullmatch(_HOUSE_TASK, task) or any(
                    word in reply["check"] and task not in (chore, "家事")
                    for word, chore in (("掃除", "掃除"), ("片付け", "片付け"), ("洗濯", "洗濯"), ("食器", "食器洗い")))):
                return ()
            checked = reply["check"] + "た"
            verb = "断る" if act.startswith("断") else "引き受ける"
            detail = display_check(task, checked)
            body = f"{detail}あと、{verb}決め手になったのは何でしたか？"
            if household or (re.fullmatch(rf"(?:{_TIME_INQUIRY}|{_PERSONAL_PLAN})", reply["check"])
                    and not re.fullmatch(_ITEM_CHECK, reply["check"])):
                body = f"{detail}あと、{answer}のはなぜですか？"
            question = f"{who}から{task}を頼まれ、{body}"
            # A generic earlier prompt could refer to checking or to
            # replying. Only the old explicit decision question is usable.
            previous = (f"「{quote}」と書いていましたが、{body}"
                        if quote.endswith("予定を確認してから" + act) else "")
            if ((_REVIEW_TASK.fullmatch(task) and _OWN_CHECK.fullmatch(reply["check"]))
                    or (_SHIFT_TASK.fullmatch(task) and re.fullmatch(
                        rf"(?:{_DUTY_CHECK}|(?:自分の)?{_SCHEDULE}を(?:確認し|確かめ|見直し|見))", reply["check"]))):
                previous = question
                question = f"{who}から{task}を頼まれ、{detail}あと、{answer}のはなぜですか？"
            if cooking:
                previous = "" if meal else question
                question = f"{who}から{task}を頼まれ、{detail}あと、{answer}のはなぜですか？"
            if task.startswith(("資料の", "発表資料の", "会議資料の", "研修資料の", "原稿の")) and detail != checked:
                previous = f"{who}から{task}を頼まれ、{checked}あと、{verb}決め手になったのは何でしたか？"
                question = f"{who}から{task}を頼まれ、{detail}あと、{answer}のはなぜですか？"
        return (TaskReply(quote, act, question, "依頼への返事", parts, "", task, "", (), who, previous, checked),)
    if not (request := request_group(text)):
        if (text.count("頼まれ") + text.count("依頼され") >= 2 or "の依頼" in text
                or _TWO_PARTIES.fullmatch(parts[0])):
            return _same_work_replies(text)
        return ()
    # Share the actor, task, timing and reason checks used by the map.
    # Only use a correction the parser can bind to a named task. A correction
    # is not evidence that the writer changed their mind at a later date.
    account = read_request_group(text)
    if not account or not source_context_allows_finite_hints(text.replace("。訂正、", "。", 1)):
        return ()
    lines = tuple(text.removesuffix("。").split("。"))
    tasks = tuple(item for item in request.group("first", "second", "third") if item)
    listed = ("と" if len(tasks) == 2 else "、").join(tasks)
    replies = []
    # A joint answer followed by one reversal has one eligible last clause.
    choices = account.decisions[-1:] if account.when else account.decisions
    for line, decision in zip(lines[-len(choices):], choices):
        task = decision.task
        act = re.search(r"引き受け(?:た|ました)$|断(?:った|りました)$", line)
        if decision.answer == "断った" and account.changed and line.endswith(("辞退した", "辞退しました")):
            act = re.search(r"辞退し(?:た|ました)$", line)
        if not act or task not in line:
            return ()
        verb = "断る" if decision.answer == "断った" else "引き受ける"
        previous = ""
        if account.changed:
            if act.group().startswith("辞退"):
                timing = "翌日に" if account.when == "翌日" else ""
                joint = all(d.answer == "引き受けた" for d in account.decisions[:-1])
                target = listed if joint else task
                only = f"{task}だけ" if joint else ""
                question = (f"{account.who}から頼まれた{target}をいったん引き受けたあと、"
                            f"{timing}{only}辞退したのはなぜですか？")
            elif len(lines) == 3 and "だけ" in line:
                question = (f"{listed}をいったん{account.prior}あと、"
                            f"{account.when}に{task}だけ{decision.answer}のはなぜですか？")
                if account.when == "その後":
                    previous = question
                    question = question.replace("あと、その後に", "あと、")
            else:
                first = f"{task}をいったん{account.prior}あと、"
                previous = f"{first}{account.when}に{verb}決め手になったのは何でしたか？"
                time = "翌日に" if account.when == "翌日" else ""
                question = f"{account.who}から頼まれた{first}{time}{decision.answer}のはなぜですか？"
        else:
            question = f"{account.who}から{listed}を頼まれたとき、{task}を{verb}決め手になったのは何でしたか？"
        if (len(tasks) == 2 and len(lines) == 3 and not account.when
                and len({choice.answer for choice in choices}) == 2
                and all(row.startswith(choice.task + "は") for row, choice in zip(lines[1:], choices))):
            previous = question
            question = f"{account.who}から{listed}を頼まれたとき、{task}を{decision.answer}のはなぜですか？"
        replies.append(TaskReply(line, act.group(), question, "作業ごとの返事", lines, decision.reason,
                                 task, account.when, tuple(t for t in tasks if t != task), previous_question=previous))
    return tuple(replies)


def separate_replies(text):
    return delayed_replies(text) or task_replies(text)


def _repeated(rows):
    if len(rows) not in (4, 5) or not (first := _ASK.fullmatch(rows[0])):
        return None
    if not first["self"] or first["again"] or first["lead"] or not (last := _CHOICE.fullmatch(rows[-1])):
        return None
    mistake = _ERROR.fullmatch(rows[-2])
    if mistake:
        if len(rows) != 4 or not last["start"] or not last["act"].endswith("と決めていた"):
            return None
        repeat, kind = rows[1], "記録の書き間違い"
        earlier = mistake["act"]
    else:
        if (not (old := _CHOICE.fullmatch(rows[1])) or old["start"] or last["start"]
                or old["act"].endswith("決めていた") or last["act"].endswith("決めていた")):
            return None
        if len(rows) == 5 and rows[3] not in {"訂正", "訂正します"}:
            return None
        repeat, kind = rows[2], "訂正後の判断" if len(rows) == 5 else "再相談後の判断"
        earlier = old["act"]
    again = _ASK.fullmatch(repeat)
    if not again or bool(again["lead"]) == bool(again["again"]):
        return None
    person, topic = first["person"], first["topic"]
    if (person, topic) != (again["person"], again["topic"]):
        return None
    act = last["act"]
    if act.startswith("参加") or earlier.startswith("参加"):
        if not (act.startswith("参加") and earlier.startswith("参加")):
            return None
        if act.startswith("参加する") == earlier.startswith("参加する"):
            return None
    elif act == earlier or act.partition("を")[2] != earlier.partition("を")[2]:
        return None
    if mistake:
        lead = f"{person}に相談した{topic}" + ("に" if act.startswith("参加す") else "について")
        question = f"{lead}、{last['start']}{act}のはなぜですか？"
    else:
        link = "への" if act.startswith("参加を") else ("に" if act.startswith("参加") else "について、")
        question = f"{person}にもう一度相談したあと、{topic}{link}{act}のはなぜですか？"
    return Decision(rows[-1], (last["start"] or "") + act, question, kind, tuple(rows[:-1]), last["reason"] or "")


def _dialogue(match):
    lines = tuple(s.strip() for s in re.split(r"[。\n／/]", match["lines"]) if s.strip())
    own = []
    if len(lines) < 2:
        return None
    others = []
    for line in lines:
        label = _LABEL.match(line)
        if not label or _LABEL.search(line, label.end()) or not line[label.end():].strip():
            return None
        if label[1] in {"誰か", "誰", "不明"}:
            return None
        if label[1] in _ME:
            own.append(line[label.end():].strip())
        else:
            others.append(line)
    if match["after"]:
        own.append(match["after"])
    if len(own) != 1 or not others or not (last := _CHOICE.fullmatch(own[0])):
        return None
    if match["after"] and not last["self"]:
        return None
    if last["start"] or last["act"].startswith("参加"):
        return None
    act = last["act"]
    question = f'{match["topic"]}の相談で、あなたが{act}のはなぜですか？'
    return Decision(own[0], act, question, "話者別の発言", tuple(others), last["reason"] or "")


def decision(text):
    if "相談" not in text:
        return None
    if quoted := _DIALOGUE.fullmatch(text):
        return _dialogue(quoted)
    if text.count("相談") >= 2:
        return _repeated([s.strip() for s in text.split("。") if s.strip()])
    return None


def protected(text, quote):
    """Reject ambiguous, superseded or unattributed fragments before writing."""
    # An incomplete or third-party account must not leak a standalone
    # question about one of the same replies through a shorter quote.
    head, _, rest = text.partition('。')
    if (re.search('(?:頼まれ|依頼され)', head) and re.search('と.{1,12}(?:から|に(?:別々に|それぞれ))', head)
            and len(re.findall('の[^。、]{1,32}?[はを](?:断っ|引き受け)', rest)) >= 2):
        return True
    # Two requests followed by a joint, unresolved comparison must
    # not be split into isolated replies or causal lead-ins.
    if (head.endswith("を頼まれた") and rest.partition("。")[0].endswith("を頼まれた")
            and len(re.findall(r"の(?:方|分|依頼)[はを](?:断っ|引き受け)", rest)) >= 2):
        return True
    if re.fullmatch(rf"[^。、]{{2,36}}(?:ので|から)、(?:{_SELF})?{_INLINE_WHO}の(?:分|頼み|依頼)"
                    r"[はを](?:断った|引き受けた)。?", text):
        return True
    # Incomplete inline pairs can contain demonstratives such as そっち.
    # A detached reply (or request leading into it) cannot select a speaker.
    second = rest.partition("。")[0]
    if ("を頼まれて" in head and "を頼まれ" in second and (quote in head or quote in second)
            and (first := _inline_reply(head, fragment=True))
            and re.search(rf"(?:に|から)も{re.escape(first['task'])}を頼まれ", second)
            and re.search(r"断った|引き受けた", second)):
        return True
    if re.fullmatch(rf"{_INLINE_WHO}(?:の(?:頼み|分|依頼)|からの依頼)を(?:断った|引き受けた)"
                    r"(?:のは|理由は)、?[^。、]{2,36}から(?:だ|です)?。?", text):
        return True
    # A lead-in ending in てから is not a decision. If no complete
    # reply recovered it, never ask "そうした理由" about that fragment.
    if _CHECK_LEAD.fullmatch(quote):
        return True
    # A topic fragment (「祖母の花の水やりは」) can hide the explanation
    # in the rest of the same sentence. Check the entire source field.
    if re.fullmatch(
            rf"(?:{_SELF})?{_INLINE_WHO}(?:の|(?:から|に)頼まれた)[^。、]{{1,32}}は、?"
            r"[^。、]{2,36}(?:ので|から|くて)、?(?:断った|引き受けた)。?", text):
        return True
    if "「" in text or "『" in text:
        dialogue = bool(_LABEL.search(text)) or text.count("「") + text.count("『") > 1
        if dialogue and (any(quote in group[1] for group in re.finditer(r"[「『]([^「」『』]*)[」』]", text))
                         or ("相談" in text and re.search(r"決め|選んだ", quote))):
            return True
    # A reason on a line of its own still belongs to the preceding
    # reply. A planner may attempt to quote the reason as a new decision.
    if "。" in text:
        head, *rest = text.removesuffix("。").split("。")
        if (len(rest) == 1 and _inline_reply(head) and quote in rest[0]
                and re.search(r"から(?:だ|です|でした)?$", rest[0])):
            return True
        # If neither requester could be bound, do not fall back to
        # detached fragments of an alternating request/reply sequence.
        if (len(rest) >= 3 and any(quote in part for part in (head, *rest[:3]))
                and all(re.search(r"頼まれた|依頼された", part) for part in (head, rest[1]))
                and all(part.endswith(("断った", "引き受けた")) for part in (rest[0], rest[2]))):
            return True
    if re.search(r"断った|引き受けた", quote) and ("頼まれ" in text or "の依頼" in text):
        # A planner must not recover an isolated personal reply from
        # competing speakers, repeated requests or a later correction.
        # The bound two-reply case is handled before this fallback.
        clauses = text.removesuffix("。").split("。")
        # The planner can instead cite the reason field itself. A
        # causal lead-in still applies when the citation omits it.
        if any(quote in line and _CAUSE_BEFORE_TASK.search(line) for line in clauses):
            return True
        # Even if the noun was not understood, do not ask about an
        # isolated verb in a pair whose speakers could not be bound.
        if len(clauses) >= 2:
            first, second = (_inline_reply(line, fragment=True) for line in clauses[:2])
            if first and second and first["task"] == second["task"]:
                return True
    if re.search(r"断っ|断り|引き受け", quote) and (request := multiple_requests(text)):
        # With repeated requests for the same work a bare reply cannot
        # establish which request it answers, especially after a correction.
        if task := request.groupdict().get("task"):
            if len(re.findall(re.escape(task) + r"を(?:頼まれ|依頼され|お願いされ)", text)) > 1:
                return True
        elif (request["third"] or not source_context_allows_finite_hints(text)
              or re.search(r"仮の話|やめた|なくなった|本当は|実際は|訂正|だけ断", text)):
            return True
    if _REVOKED.search(text):
        return True
    if text.count("相談") >= 2 and re.search(r"決め|ことにした|選んだ", text):
        return bool(re.search(rf"{_AGAIN}|訂正|取り消|間違い", text))
    return False
