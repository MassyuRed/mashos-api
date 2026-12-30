"""A previous reply to an invitation is a starting point, not today's decision."""
import re

from .if_choice_commitments import invitation_deadlines, invitation_home_limits, invitation_home_plans, reply_condition, reply_conflict
from .short_answers import (
    _COST_PAIR, _DISH, _FOOD_EVENTS, _PAST_COST, _PAST_DISH, _PAST_PREP, _PRECIPITATION, _READING_PREP, _READING_TASK,
    _STUDY_PREP, _VISIT_REASON, _WALKING_EVENTS, _WALKING_WEATHER, _WEATHER_CHECK, _cue_items, plain_past,
)


INVITATION_REPLY_V1 = """
今回は、友人などから新しく受けた誘いに、自分がどう考えて返事をするかを比べます。以前の回答は以前の出来事だけです。今回はまだ行くとも断るとも決めていません。誘われた日や空いている日、急な用事、翌朝の事情を決めつけません。本人や相手の台詞を作りません。
次の三つの異なる選び方を一つずつ。各案のlabel、choiceのtext、unknownのtext、frictions、unmodelled_factorsには順に次の日本語を使います。choiceは本人が返事の前にできる一文だけです。前の案を繰り返しません。
① 休む時間を残す自分／予定表を開き、帰ってから一人で休む時間を取れるか確かめます。／帰宅後にどれだけ時間が残るかは分かりません。／予定を見直すこと／帰宅できる時刻
② 自分の希望を確かめる自分／誘われていなくても自分から行きたいかどうかを考えます。／返事の前に考える時間を取れるかは分かりません。／自分の希望を言葉にすること／考える時間
③ 別の日を提案する自分／その日に都合がつかなければ、自分から別の日を提案します。／別の日にお互いの都合が合うかは分かりません。／別の日の予定を確かめること／都合が合う日
三案で変えるのは判断の目安です。条件はすべて原文のままrequired_conditionsに残します。過去の断った理由、相手の反応や気持ちはどの提案にも書きません。"""


# Name the destination fields. A positional list can shift the unknown
# into the action, leaving a statement about the person's feelings in its place.
INVITATION_REPLY = """
今回の誘いに返事をする前に、本人が選べる行動を三つ比べます。過去の返事や当時の事情は今回の事実にしません。相手の反応、本人の気持ちや台詞、行動の結果も補いません。
全案が今回の全条件を同時に守ります。全anchorからchoiceへの線に全条件のcondition_idを一度ずつ付け、choiceからunknownへの線のcondition_refsは空にします。
以下は各案の指定欄です。choiceのtextには本人の行動を一文、unknownのtextには分からないことを一文。各欄に指定文をそのまま使い、説明を足しません。
① label="休む時間を残す自分"
choice.text="予定表を開き、帰ってから一人で休む時間を取れるか確かめます。"
unknown.text="帰宅後にどれだけ時間が残るかは分かりません。"
unknown.unknown_reasons=["帰宅できる時刻"]
frictions=["予定を見直すこと"]
unmodelled_factors=["帰宅できる時刻"]
② label="自分の希望を確かめる自分"
choice.text="誘われていなくても自分から行きたいかどうかを考えます。"
unknown.text="返事の前に考える時間を取れるかは分かりません。"
unknown.unknown_reasons=["考える時間"]
frictions=["自分の希望を言葉にすること"]
unmodelled_factors=["考える時間"]
③ label="別の日を提案する自分"
choice.text="その日に都合がつかなければ、自分から別の日を提案します。"
unknown.text="別の日にお互いの都合が合うかは分かりません。"
unknown.unknown_reasons=["都合が合う日"]
frictions=["別の日の予定を確かめること"]
unmodelled_factors=["都合が合う日"]"""


_INVITED = re.compile(
    r'^(?:(?:私|僕|わたし|自分)は、?)?(?:(?:また|再び|今度は|今回は)、?)?(?P<peer>友人|友達|友だち|同僚|仲間|家族)(?:から|に)'
    r'(?:(?P<day>明日|明後日|あさって|来週|今週末|来週末|(?:今週の|来週の)?[月火水木金土日]曜日)の)?'
    r'(?P<activity>ライブ|コンサート|演奏会|観劇|展覧会|美術館|読書会|勉強会|研究会|食事|夕食|昼食|ランチ|外食|映画|散歩|登山|ハイキング|山登り|散策|買い物|旅行|温泉|カラオケ|お茶|ご飯|お昼|お花見)に誘われ(?:た|ました)(?:。|ので|けど|ら|、)')
_REPLY = re.compile(r'(?:返事|返信|答え方|返し方)[^。「」]{0,28}(?:考え|し|決め)たい(?:です)?。?$')


def considering_invitation(intent, *, replay=False):
    """Only a request to consider one's own reply, never an already settled one."""
    if not replay and re.search(
            r'(?:^|[。、])(?:私は、?)?(?:すでに|もう|既に)?(?:(?:今回の|この)?お?誘い[はを])?'
            r'(?:断(?:った|りました)|(?:行く|行かない|断る|参加する|参加しない)ことにし(?:た|ました)|'
            r'(?:行く|行ける|行かない|行けない|参加する|参加しない)と返事を?したい(?:です)?)(?=。|$)', intent):
        return False
    return bool(_INVITED.match(intent) and _REPLY.search(intent) and not re.search(
        r'「|」|と聞いた|訂正|撤回|行きたくない|断りたい|別の日にしたくない|必ず行く|'
        r'返事を?し(?:た(?!い)|ました)|(?:断る|行く)と決め(?:た(?!い)|ました)|と答えた(?!い)', intent))


# Only assert a conflict if the reason is copied as an established fact.
# Looking up tomorrow's plans, or asking "予定が入ったらどうするか", remains possible.
_LAST_RIDE = r'(終電|最終電車|最終バス|帰りの電車|帰りのバス)(?:に間に合|を逃し)'
_CIRCUMSTANCES = (
    # Worry about a past journey does not prove that the same train
    # cannot be caught this time. An open time check remains possible.
    (_LAST_RIDE, r'{}(?:に間に合(?:わない|いません|いそうにない)|を逃(?:す|します))'),
    (_LAST_RIDE, r'{}に間に合(?:う|います)'),
    (_LAST_RIDE, r'{}に間に合うか(?:心配|不安)(?:な|です)?'),
    (_VISIT_REASON,
     r'{}まで(?:に)?(?:(?:作品を|展示を)?(?:じっくり|ゆっくり)?'
     r'(?:見られ(?:る|ない|そうにない)|見(?:る|て回る)時間が(?:ない|ある|取れない|取れる))'
     r'|(?:あまり|ほとんど)?時間が(?:ない|ある))'),
    (r'(用事|仕事|予定|先約)が入(?:った|りました)', r'{}が入(?:った|っている|っています)'),
    (r'(翌朝|次の朝|明日の朝)[はもが]早かった', r'{}[はもが]早(?:い|かった)'),
    (r'(予定|都合|日程)が合わなかった', r'{}が合(?:わない|わなかった)'),
)
_CAUSE = r'(?=ので|ため|から[、。]|ですから|ですので|という前提で|。|$)'


_COST_CLAIM = re.compile(
    r'予算(?:内|オーバー|を(?:超え(?:る|た|ている|ています|そう)|上回る)|に収ま(?:る|った|らない))'
    r'(?:です|な|だ)?' + _CAUSE)
_DAYLIGHT_CLAIM = re.compile(
    r'(?:暗くなる前|日没まで)に(?:は)?帰れ(?:る|ます|ない|ません|そうにない|そうにありません|そうにないです)'
    + _CAUSE)
_WEATHER_CLAIM = re.compile(
    # Retain the leg of the trip when comparing claims against today's
    # conditions. The outbound forecast cannot justify the return forecast.
    # The copula changes before ので but is not part of the forecast.
    r'(?:(?P<leg>行き帰り|行き|帰り道|帰り)(?:には?|は)、?)?(?P<forecast>'
    rf'(?:(?:雨|雪)(?:の予報|が降りそう)|{_PRECIPITATION}(?:予報)?|天気予報が(?:雨|雪)|'
    r'(?:雨|雪)の中を歩くのが(?:心配|不安|楽しみ)|'
    r'(?:強風|大雨|大雪|風の強さ|寒さ|暑さ)が(?:心配|不安)|'
    r'(?:(?:強風|大雨|大雪)(?:の予報)?|(?:風が強い|(?:風|雨|雪)が(?:強くなる|強まる)|気温が下がる)(?:予報)?))'
    r')(?:だ|です|な)?' + _CAUSE)
_DISH_CLAIM = re.compile(
    rf'{_DISH}[がは](?:ない|ありません|ある|あります|あった|なかった|見つかる|見つからない|見つかった|見つからなかった)' + _CAUSE)
_PREP_CLAIM = re.compile(
    rf'{_STUDY_PREP}時間が(?:ない|ないです|ありません|ある|あります|取れない|取れません|取れる|取れます|'
    r'足りない|足りません|取れそうにない|取れそうにありません|確保できる|確保できない|取れなかった|なかった)' + _CAUSE)
_BOOK_CLAIM = re.compile(
    r'(?:課題図書|指定された本|その本|本)を(?:まだ)?(?:読んでいない|読み終えていない|読み終えた|読み切れない|'
    r'(?:読む|読んでおく|読み終える|読み切る)時間が(?:ない|ある|取れない|取れる|取れます|取れません|'
    r'足りない|足りる|足りません|ありません|あります|確保できる|確保できない|取れそうにない))' + _CAUSE)


def _weather_claims(text):
    # Compare each leg separately. A forecast for both covers either
    # direction, but a single leg never implies the other one.
    claims = set()
    for match in _WEATHER_CLAIM.finditer(text):
        leg = match['leg']
        if leg == '行き帰り':
            claims.update((side, match['forecast']) for side in ('行き', '帰り'))
        else:
            claims.add(('帰り' if leg == '帰り道' else leg, match['forecast']))
    return claims


def invitation_conflict(context, intent, limits, material, short_reasons):
    """Keep the date of the reply separate from when the friends might meet."""
    current = '。'.join([intent, *limits])
    past = '。'.join(row['text'] for row in context)
    # Match a politely worded past answer too. Never change the reflection
    # packet itself or use old circumstances to decide what happens today.
    past = '。'.join(plain_past(line) for line in re.split(r'[。\n]', past))
    if (re.search(_PAST_COST, past)
            and set(_COST_CLAIM.findall(material)).difference(_COST_CLAIM.findall(current))):
        return '今回の誘いに返事をする前に、費用について何を確かめたいですか？'
    if (re.search(r'(?:暗くなる前|日没まで)に帰れ(?:そうに|そうも)?なかった', past)
            and set(_DAYLIGHT_CLAIM.findall(material)).difference(_DAYLIGHT_CLAIM.findall(current))):
        return '今回の誘いに返事をする前に、帰る時間について先に確かめたいことはありますか？'
    if re.search(_WALKING_WEATHER, past) and _weather_claims(material) - _weather_claims(current):
        return '今回の誘いに返事をする前に、天気について何を確かめたいですか？'
    if (re.search(_PAST_DISH, past)
            and set(_DISH_CLAIM.findall(material)).difference(_DISH_CLAIM.findall(current))):
        return '今回の誘いに返事をする前に、料理について何を確かめたいですか？'
    if (re.search(_PAST_PREP, past)
            and set(_PREP_CLAIM.findall(material)).difference(_PREP_CLAIM.findall(current))):
        return '今回の誘いに返事をする前に、準備に使える時間について何を確かめたいですか？'
    if (re.search(_READING_PREP, past)
            and set(_BOOK_CLAIM.findall(material)).difference(_BOOK_CLAIM.findall(current))):
        return '今回の誘いに返事をする前に、準備の時間について何を確かめたいですか？'
    for source, statement in _CIRCUMSTANCES:
        for noun in set(re.findall(source, past)):
            condition = statement.format(noun) + _CAUSE
            if re.search(condition, material) and not re.search(condition, current):
                return '以前の誘いに返事をしたときと比べて、今回はどんな事情を考えに入れたいですか？'
    if any(rule.search(material) for rule in short_reasons):
        return '以前の誘いに返事をしたときと比べて、今回はどんな事情を考えに入れたいですか？'
    if re.search(r'(?:友人|友達|友だち|相手|同僚|仲間|家族)の(?:都合|希望)だけで(?:参加|返事|行くかどうか)を決め(?:る|ます)(?:[。]|$)', material):
        return '誘いに返事をするとき、ご自身は何を大切にして決めたいですか？'
    if re.search(r'(?:友人|友達|友だち|相手|同僚|仲間|家族)[がは]「|(?:予定|気持ち)を決めつけ|'
                 r'(?:朝|昼|夜|土曜|日曜)なら大丈夫|(?:用事|仕事)が入ってしまい、', material):
        return '誘いに返事をする前に、ご自身で確かめておきたいことは何ですか？'
    return reply_conflict('invitation', limits, material)


# In some replies the uncertainty occupies the choice field, the effort
# occupies the uncertainty field and the factor is given as its reason.
# The heading, effort and factor must independently agree on the same choice.
_SHIFTED = {
    '自分の希望を確かめる自分': (
        '返事の前に考える時間を取れるかは分かりません。', '自分の希望を言葉にすること', '考える時間'),
    '別の日を提案する自分': (
        '別の日にお互いの都合が合うかは分かりません。', '別の日の予定を確かめること', '都合が合う日'),
}


def _shifted(row):
    step, point = row['nodes'][-2:]
    if row['label'] not in _SHIFTED:
        return False
    uncertainty, effort, factor = _SHIFTED[row['label']]
    if (step['text'] != uncertainty or point['text'] != effort or point['unknown_reasons'] != [factor]
            or (row['frictions'], row['unmodelled_factors']) not in (([effort], [factor]), ([factor], [effort]))):
        return False
    row.update(frictions=[effort], unmodelled_factors=[factor],
               nodes=[*row['nodes'][:-1], dict(point, text=uncertainty)])
    return True


_VISITS = {'展覧会': '最終入場時刻', '美術館': '最終入館時刻'}
_PERFORMANCES = ('ライブ', 'コンサート', '演奏会', '観劇')


def _preferred_return(opening, limits, clock, *, by_then=False, spoken=False):
    peer, activity = opening['peer'], opening['activity']
    event = (opening['day'] + 'の' if opening['day'] else '') + activity
    replies = invitation_deadlines(limits)
    by = replies[0] if replies else ''
    timing = '上映終了時刻と帰りの所要時間' if activity == '映画' else '切り上げる時刻と帰りの移動時間'
    if activity in _PERFORMANCES:
        timing = '終演予定時刻と会場から家までの移動時間'
    if activity in _VISITS:
        timing = _VISITS[activity] + 'と帰りの移動時間'
    walking = re.fullmatch(_WALKING_EVENTS, activity)
    if walking:
        timing = '解散予定と帰りの移動時間'
    alternate = '別の日に会うこと' if activity in _PERFORMANCES or walking else '別の日'
    rest = ('帰ってからの時間を、どんなふうに過ごしたいですか？' if by_then
            else '帰ってからどれくらい休めると、気持ちよく出かけられそうですか？')
    if spoken:
        day = opening['day'] + '、' if opening['day'] else ''
        going = '映画を観に行きたいか' if activity == '映画' else activity + 'に行きたいか'
        preference = (f'{day}{peer}と{going}、まず自分の気持ちを確かめます。'
                      f'{clock}までに帰りたいという希望も踏まえて、{by}返事をします。'
                      '時間の都合だけで決めるときと比べて、返事はどうなりそうですか？')
    else:
        preference = (f'{clock}までに家に着きたいという希望とは別に、{peer}と{event}に行きたいかを考え、{by}返事をします。'
                      '帰る時間のことをいったん脇に置くと、どんな気持ちが浮かびますか？')
    return {
        '休む時間を残す自分':
            f'{event}のあと、希望どおり{clock}までに家に着けそうか、{timing}を確かめて、{by}返事をします。'
            + rest,
        '自分の希望を確かめる自分': preference,
        '別の日を提案する自分':
            f'{event}のあと、希望している{clock}までに帰れそうになければ、{by}{peer}に{alternate}を提案します。'
            '別の日なら、どんなふうに一緒に過ごしたいですか？',
    }


def _return_questions(opening, limits, home, *, arrival=False):
    """The invitation, the reply and getting home each have a different time."""
    deadlines = invitation_deadlines(limits)
    if len(home) != 1 or len(deadlines) > 1:
        return {}
    by = deadlines[0] if deadlines else ''
    clock = home[0]
    peer, activity = opening['peer'], opening['activity']
    event = f"{opening['day']}の{activity}" if opening['day'] else activity
    if re.fullmatch(_WALKING_EVENTS, activity):
        return {
            '休む時間を残す自分':
                f'{event}の解散予定と帰りの移動時間を確かめ、{clock}までに帰れそうかを考えて、{by}返事をします。'
                '帰宅後にどれくらい自分の時間があれば、ゆっくり休めそうですか？',
            '自分の希望を確かめる自分':
                f'{clock}までに帰れるとしたら、{peer}と{event}に行きたいかを考え、{by}返事をします。'
                '一緒に歩くところを思い浮かべると、どんな気持ちになりますか？',
            '別の日を提案する自分':
                f'{event}に行くと{clock}までに帰るのが難しそうなら、{by}{peer}へ返事をして、別の日に会うことを提案します。'
                f'{peer}と別の日に会えるとしたら、何を一緒にしたいですか？',
        }
    if activity in ('読書会', '勉強会', '研究会'):
        # An invitation is not a commitment to prepare anything, nor a
        # guarantee that there will be another session on another date.
        interest = '読んだ感想を話し合う' if activity == '読書会' else '一緒に学ぶ'
        return {
            '休む時間を残す自分':
                f'{event}の終了予定と帰りの移動時間を確かめ、{clock}までに帰って休めそうかを考えて、{by}返事をします。'
                '帰宅後にどれくらいの時間があれば、ゆっくり休めそうですか？',
            '自分の希望を確かめる自分':
                f'{clock}までに帰れるとしたら、{peer}と{event}に参加したいかを考え、{by}返事をします。'
                f'{interest}場面を思い浮かべると、どんな気持ちになりますか？',
            '別の日を提案する自分':
                f'{event}に参加すると{clock}までに帰るのが難しそうなら、{by}{peer}に別の日に会うことを提案します。'
                f'{peer}と過ごす時間を別に取れるとしたら、何を一緒にしたいですか？',
        }
    if activity in _VISITS:
        # Latest entry isn't the end of a visit. Check how much time might
        # remain and avoid assuming this exhibition runs on another day.
        return {
            '休む時間を残す自分':
                f'{event}の{_VISITS[activity]}と帰りの移動時間を調べ、{clock}までに帰れるか確かめます。'
                f'帰宅後に休む時間も考えて、{by}返事をします。'
                '帰ってからどれくらい休めると、気持ちよく出かけられそうですか？',
            '自分の希望を確かめる自分':
                f'{clock}までに帰れるとしたら、{peer}と{event}に行きたいかを考えて、{by}返事をします。'
                '一緒に展示を見て回るところを思い浮かべると、どんな気持ちになりますか？',
            '別の日を提案する自分':
                f'{event}で展示をゆっくり見ると{clock}までに帰るのが難しそうなら、{by}{peer}に別の日に会うことを提案します。'
                '会う日を選べるとしたら、どんなふうに一緒に過ごしたいですか？',
        }
    if activity == '映画':
        check = f'{event}を最後まで観て{clock}までに帰宅できるか、上映終了時刻と帰りの所要時間を調べ'
    elif activity in _PERFORMANCES:
        check = f'{event}のあとに{clock}までに家に着けそうか、終演予定時刻と会場から家までの移動時間を調べ'
    else:
        check = f'{event}を何時に切り上げれば{clock}までに家に着けそうか、帰りの移動時間も含めて考え'
    if arrival:
        # The time is a condition. The three possible choices are about
        # rest, willingness and when to meet, not three ways of checking a clock.
        return {
            '休む時間を残す自分':
                f'{check}ます。帰宅後に休める時間も見込んで、{by}返事をします。'
                '家に帰ってからどれくらい自分の時間があれば、ゆっくり過ごせそうですか？',
            '自分の希望を確かめる自分':
                f'{clock}までに帰れるとしたら、{peer}と{event}に行きたいかを考えます。'
                f'時間の都合と行きたい気持ちを分けて、{by}返事をします。'
                '予定が空いたときも、まず自分がどうしたいかを確かめると、どんな返事が浮かびますか？',
            '別の日を提案する自分':
                f'{event}に行くと{clock}までに帰るのが難しそうなら、{by}{peer}に別の日を提案します。'
                '会う日を自分から選べるとしたら、どんなふうに一緒に過ごしたいですか？',
        }
    return {
        '休む時間を残す自分':
            f'{check}、{by}返事をします。'
            '帰ってから休む時間も予定に入れるとしたら、どんな気持ちで返事ができそうですか？',
        '自分の希望を確かめる自分':
            f'{clock}までに帰れるとして、{peer}と{event}に行きたいかを考えて、{by}返事をします。'
            '時間の都合と行きたい気持ちを分けて考える自分を、どう思いますか？',
        '別の日を提案する自分':
            f'{event}に行きたくても、{clock}までに家に着くのが難しそうなら、{by}{peer}に別の日を提案します。'
            '時間が合わないとき、自分から別の機会をつくることをどう感じますか？',
    }


_KEPT_PLAN = re.compile(r'([月火水木金土日]曜日の予定|先に入れた予定|先約)は変え(?:ない|ません)。?')


def _reply_only(opening, by, both):
    """The person has said when to reply, not when to be home."""
    event = (opening['day'] + 'の' if opening['day'] else '') + opening['activity']
    peer = opening['peer']
    if both:
        return {
            '休む時間を残す自分':
                f'{event}のあと、一人でどれくらい休みたいかを考えます。'
                f'その時間を残せるように{peer}と過ごす時間を見積もり、{by}返事をします。'
                '休む時間を先に決めると、どんな気持ちで会えそうですか？',
            '自分の希望を確かめる自分':
                f'{peer}に会いたい気持ちと、{event}に行きたいかどうかを分けて考え、{by}返事をします。'
                '会うとしたら、どんな過ごし方が今の自分に合いそうですか？',
            '別の日を提案する自分':
                f'{event}に行くと一人で休む時間が足りなさそうなら、{by}{peer}に会いたい気持ちを伝えて別の日を提案します。'
                '自分から会う日を提案してみると、何が変わりそうですか？',
        }
    return {
        '休む時間を残す自分':
            f'{event}から帰ったあとに休む時間も取れるか確かめて、{by}返事をします。'
            '帰ってからの過ごし方まで思い浮かべると、どんな返事をしたくなりますか？',
        '自分の希望を確かめる自分':
            f'誘われていなくても、自分から{peer}と{event}に行きたいと思うかを考え、{by}返事をします。'
            '自分から声をかける場面を思い浮かべると、どんな気持ちになりますか？',
        '別の日を提案する自分':
            f'{event}には行きたくても、その日は別のことをしたいなら、{by}{peer}に別の日を提案します。'
            '会う日を自分から選ぶとしたら、何を大切にしたいですか？',
    }


def _bounded_invitation(opening, wish, limits, home, *, single=False):
    """Combine the person's reason for reconsidering with their current time limits."""
    peer = opening['peer']
    both = re.fullmatch(
        rf'{peer}に会いたい気持ちも、?(?:一人|ひとり)で休む時間も大切にしたい(?:です)?。'
        r'(?:どんなふうに|どう)返事をするか考えたい(?:です)?。?', wish)
    own = re.fullmatch(
        r'誘って(?:もらった|くれた)から行くと決めずに、?(?:自分|私)が行きたいかどうかを考えて返事をしたい(?:です)?。?', wish)
    replies = invitation_deadlines(limits)
    if single:
        if not (both or own) or len(limits) != 1 or len(home) + len(replies) != 1:
            return {}
        if replies:
            return _reply_only(opening, replies[0], both)
    # A plan to keep is not necessarily a conflict. Keep the day of the
    # outing separate from the day the writer promised to send a reply.
    if not (both or own):
        if not (opening['day'] and len(replies) == 1 and not home and len(limits) == 2 and re.fullmatch(
                r'(?:自分|私)の予定も大切にしながら、?(?:どう|どんなふうに)返事をするか考えたい(?:です)?。?', wish)):
            return {}
        fixed = [m[1] for text in limits if (m := _KEPT_PLAN.fullmatch(text))]
        if len(fixed) != 1:
            return {}
        plan, by = fixed[0], replies[0]
        outing = opening['day'] + 'の' + opening['activity']
        return {
            '休む時間を残す自分':
                f'{plan}はそのままにして、{outing}から帰ったあとに休む時間も取れるか確かめ、{by}返事をします。'
                '休む時間まで予定に入れてみると、どんな返事が浮かびますか？',
            '自分の希望を確かめる自分':
                f'{plan}と両立できるかを確かめる前に、まず{outing}に行きたいかを考えます。'
                f'そのうえで予定を確認し、{by}返事をします。'
                '予定に空きがあるかを気にせずに考えると、どう返事をしたいですか？',
            '別の日を提案する自分':
                f'{outing}が{plan}と重なるなら、{peer}に{by}別の日を提案します。'
                '先に決めた予定を守りながら、会える日を自分から提案するとしたら、どんな気持ちですか？',
        }
    if len(home) != 1 or (not single and len(replies) != 1):
        return {}
    by, clock = replies[0] if replies else '', home[0]
    event = (opening['day'] + 'の' if opening['day'] else '') + opening['activity']
    check = (f'{event}の上映終了時刻と帰りの所要時間から、{clock}までに帰れるか確かめます。'
             if opening['activity'] == '映画' else
             f'{event}を何時に切り上げれば{clock}までに帰れるか、移動時間も含めて考えます。')
    if opening['activity'] in _PERFORMANCES:
        check = f'{event}の終演予定時刻と会場から家までの移動時間から、{clock}までに帰れるか確かめます。'
    if opening['activity'] in _VISITS:
        check = (f'{event}の{_VISITS[opening["activity"]]}と帰りの移動時間を調べ、'
                 f'{clock}までに帰るならどれくらい展示を見られるか考えます。')
    rest = '一人で休む時間も見込んで' if both else '帰宅後に休める時間を見積もって'
    if both:
        desire = f'{clock}までに帰れるとして、{peer}に会うなら{event}がいいか、別の日がいいかを考えます。'
        reflect = '会いたい気持ちと、いつ会うかを分けてみると、どんな返事が浮かびますか？'
        another = f'{event}に行くと、{clock}までに帰って一人で休むのが難しそうなら、'
        offer = f'{by}{peer}に会いたい気持ちを伝え、別の日を提案します。'
        thought = '自分の時間も大切にしながら会う日を決めるとしたら、どう感じますか？'
    else:
        desire = f'{clock}までに帰れるとして、{event}に自分から行きたいと思うか確かめます。'
        reflect = '誘ってもらったことと自分の希望を分けて考えると、どう答えたくなりますか？'
        another = f'{event}に行きたいと思っても、{clock}までに帰るのが難しそうなら、'
        offer = f'{by}{peer}に別の日を提案します。'
        thought = '自分から次の機会を提案するとしたら、どんな気持ちになりそうですか？'
    if single and both:
        return {
            '休む時間を残す自分':
                f'{check}帰ってから一人で過ごす時間をどれくらい取れたら、気持ちよく出かけられそうですか？',
            '自分の希望を確かめる自分':
                f'{clock}までに帰れるとして、{event}に行きたいのか、別の機会に{peer}と会いたいのかを考えます。'
                '今の自分は、どんなふうに一緒に過ごしたいですか？',
            '別の日を提案する自分':
                another + offer + '別の日に会う約束ができたら、その日はどう過ごしたいですか？',
        }
    answer = f'{by}返事をします。' if by else ''
    return {
        '休む時間を残す自分': f'{check}{rest}、{by}返事をします。'
                       '休む時間も予定に入れる自分を、どう感じますか？',
        '自分の希望を確かめる自分': f'{desire}{answer}{reflect}',
        '別の日を提案する自分': another + offer + thought,
    }


def _planning_questions(intent, limits, arrivals):
    """A new question about costs, preparation or food needs today's words."""
    opening = _INVITED.match(intent)
    wish = re.fullmatch(
        rf'(?:今回[はも]、?)?(?P<cost>{_COST_PAIR})(?:を(?:合わせて|足して|合計して)いくらになるか|の合計(?:額)?を)'
        r'(?:確かめ|調べ|確認し)てから、?(?:どう)?返事を(?:し|するか考え)たい(?:です)?。?',
        intent[opening.end():])
    preparation = {'読書会': _READING_TASK, '勉強会': _STUDY_PREP, '研究会': _STUDY_PREP}.get(opening['activity'])
    study = preparation and re.fullmatch(
        rf'(?:今回[はも]、?)?(?P<task>{preparation})時間が(?:取れる|ある|確保できる)か(?:どうか)?'
        r'を?(?:確かめ|調べ|確認し)てから、?(?:どう)?返事を(?:し|するか考え)たい(?:です)?。?',
        intent[opening.end():])
    meal = re.fullmatch(_FOOD_EVENTS, opening['activity']) and re.fullmatch(
        rf'(?:今回[はも]、?)?(?:メニューに)?(?P<dish>{_DISH})があるか(?:どうか)?'
        r'(?:確かめ|調べ|確認し)てから、?(?:どう)?返事を(?:し|するか考え)たい(?:です)?。?',
        intent[opening.end():])
    weather = re.fullmatch(_WALKING_EVENTS, opening['activity']) and re.fullmatch(
        r'(?:今回[はも]、?)?(?P<checks>[^。、]{1,40})を(?:確かめ|調べ|確認し)てから、?'
        r'(?:どう)?返事を(?:し|するか考え)たい(?:です)?。?', intent[opening.end():])
    # These are things the person wants to check, never a forecast carried
    # over from an earlier invitation or inferred from a theme answer.
    if weather and not _cue_items(weather['checks'], _WEATHER_CHECK):
        weather = None
    replies = invitation_deadlines(limits)
    if (not (wish or study or meal or weather) or len(replies) > 1 or len(arrivals) > 1
            or len(replies) + len(arrivals) != len(limits)):
        return {}
    by = replies[0] if replies else ''
    peer = opening['peer']
    event = (opening['day'] + 'の' if opening['day'] else '') + opening['activity']
    time = alternative = ''
    if arrivals:
        clock, preferred = arrivals[0]
        time = (f'{clock}までに帰りたいという希望も踏まえ、' if preferred else
                f'{clock}までに帰れるかも確かめ、')
        alternative = (f'{clock}までに帰りたいという希望もあります。' if preferred else
                       f'{clock}までに帰れるかも確認します。')
    if weather:
        checks = weather['checks']
        return {
            '休む時間を残す自分':
                f'{event}に向けて、{checks}を調べ、無理なく歩けそうな時間を考えます。'
                f'{time}{by}返事をします。'
                '帰ってから休む時間も残すなら、どんなペースで歩きたいですか？',
            '自分の希望を確かめる自分':
                f'{event}で{peer}と一緒に歩くところを思い浮かべます。'
                f'{checks}を調べ、{time}{by}返事をします。'
                'どんな天気なら、一緒に歩くのを楽しみにできそうですか？',
            '別の日を提案する自分':
                f'{event}について、{checks}を調べます。{time}{by}{peer}に返事をします。'
                '歩くのが難しそうなら、別の日に会うことを提案してみます。'
                '会える日を改めて選ぶなら、何を大切にしたいですか？',
        }
    if meal:
        dish = meal['dish']
        return {
            '休む時間を残す自分':
                f'{dish}があるかを調べ、{event}から帰ったあとに休む時間を見積もります。'
                f'{time}{by}返事をします。'
                '帰ってからどれくらい休めたら、ゆっくり食事を楽しめそうですか？',
            '自分の希望を確かめる自分':
                f'{event}に行くなら、まず{dish}があるか調べます。{time}{by}返事をします。'
                f'自分からも{peer}を食事に誘いたいと思いますか？',
            '別の日を提案する自分':
                f'{event}について、{dish}があるかを確かめます。{alternative}'
                f'{peer}には{by}返事をし、都合がつかなければ別の日を提案します。'
                '一緒にゆっくり食事ができそうなのは、どんな日ですか？',
        }
    if study:
        task = study['task'] + '時間'
        if opening['activity'] == '読書会':
            return {
                '休む時間を残す自分':
                    f'{event}までに、休む時間を残しながら{task}を取れるか考えます。'
                    f'{time}{by}返事をします。'
                    'どんなペースなら、読書も休息も大切にできそうですか？',
                '自分の希望を確かめる自分':
                    f'{event}までに{task}が取れたら、その本について{peer}と話したいか、想像してみます。'
                    f'{time}{by}返事をします。'
                    '読む時間に余裕があったら、今はどんな返事をしたいですか？',
                '別の日を提案する自分':
                    f'{time}{by}{peer}に返事をします。'
                    f'{event}までに{task}が取れそうにないなら、別の日に本の話をしようと提案してみます。'
                    '自分から次の機会をつくるとしたら、どんなふうに誘いたいですか？',
            }
        return {
            '休む時間を残す自分':
                f'{event}に向けて、{task}と帰宅後に休む時間を予定表に入れてみます。'
                f'{time}{by}返事をします。'
                'どれくらい休む時間を残せたら、無理なく参加できそうですか？',
            '自分の希望を確かめる自分':
                f'{event}で学びたいことを書き出してから、{task}を取れそうか考えます。'
                f'{time}{by}返事をします。'
                '準備が間に合うとしたら、今はどんな返事をしたいですか？',
            '別の日を提案する自分':
                f'{peer}には{by}返事をします。'
                f'{event}までに{task}が取れそうにないときは、別の日を提案してみます。'
                f'{alternative}どんな日程なら、余裕をもって準備できそうですか？',
        }
    fee = wish['cost']
    return {
        '休む時間を残す自分':
            f'{event}の{fee}を合計し、帰ってからどれくらい休めるか考えます。'
            f'{time}{by}返事をします。'
            'お金と時間の両方にどれくらい余裕があれば、気持ちよく出かけられそうですか？',
        '自分の希望を確かめる自分':
            f'{fee}の合計を見て、{peer}と{event}に行きたいかを考えます。'
            f'{time}{by}返事をします。'
            'その金額でどんな時間を過ごせたら、行ってよかったと思えそうですか？',
        '別の日を提案する自分':
            f'{event}の{fee}を足してみます。{alternative}'
            f'費用の負担が大きそうなら、{by}{peer}に会う日を変えようと提案します。'
            '費用を抑えながら一緒に過ごすなら、何をしてみたいですか？',
    }


def _priority_questions(intent, limits, *, open_questions=False, home=None, arrival=False):
    """Only the author's stated aim can distinguish these ways of thinking.

    Match the current wish independently of the activity, the anchor and
    the old answer. Do not turn a calendar constraint into a known clash.
    """
    opening = _INVITED.match(intent)
    event, peer = opening['activity'], opening['peer']
    wish = re.sub(r'^(?:次は|今度は|今回は)、?', '', intent[opening.end():])
    available = re.fullmatch(
        r'(?:先約がなくなって|予定が(?:空いて|なくなって|変わって))、?行けるようにな(?:った|りました)。'
        r'(?:自分|私)が行きたいかどうかを考えて返事をしたい(?:です)?。?', wish)
    if home is not None:
        return _return_questions(opening, limits, home, arrival=arrival) if available else {}
    if re.fullmatch(
            rf'{peer}に会いたい気持ちも、?(?:一人|ひとり)で休む時間も大切にしたい(?:です)?。'
            r'(?:どんなふうに|どう)返事をするか考えたい(?:です)?。?', wish):
        return {
            '休む時間を残す自分':
                f'{peer}と{event}に行くなら、何時に帰れば一人で休む時間も取れそうか、予定表で確かめます。'
                '会いたい人と過ごす時間と、一人で休む時間の両方を予定に入れる自分をどう感じますか？',
            '自分の希望を確かめる自分':
                f'{event}に誘われていなくても、今、自分から{peer}に会いたいと思うか考えます。'
                '会いたい気持ちと、いつ会うかを分けて考える自分でいたいですか？',
            '別の日を提案する自分':
                f'{event}に出かけると一人で休む時間が取れそうにないなら、{peer}に会いたい気持ちを伝えて、別の日を提案します。'
                '休む時間を守りながら、会う機会もつくろうとする自分をどう思いますか？',
        }
    if re.fullmatch(
            r'誘って(?:もらった|くれた)から行くと決めずに、?(?:自分|私)が行きたいかどうかを考えて返事をしたい(?:です)?。?', wish):
        return {
            '休む時間を残す自分':
                f'{event}から帰って休む時間を取れるか、予定表で確かめます。時間があっても、行きたいかどうかは改めて考えます。'
                '誘われたとき、行けるかどうかと行きたいかどうかを分けて考える自分をどう感じますか？',
            '自分の希望を確かめる自分':
                f'もし誰にも誘われていなかったら、それでも自分から{event}に行きたいかを考えてみます。'
                '声をかけてもらったときも、行きたいという気持ちを返事の決め手にする自分でいたいですか？',
            '別の日を提案する自分':
                f'{event}に行きたいと思ったら、誘われた日に都合がつかなくても、こちらから別の日を提案します。'
                '行きたいと思ったときは、次の誘いを待たずに声をかける自分をどう思いますか？',
        }
    if re.fullmatch(r'(?:自分|私)の予定も大切にしながら、?(?:どう|どんなふうに)返事をするか考えたい(?:です)?。?', wish):
        fixed = [m[1] for limit in limits if (m := _KEPT_PLAN.fullmatch(limit))]
        plan = fixed[0] if len(fixed) == 1 else '自分の予定'
        return {
            '休む時間を残す自分':
                f'{plan}はそのままにして、{event}から帰って休む時間まで取れそうか、予定表で確かめます。'
                '人から誘われたとき、自分の予定も一つの約束として大切にする自分をどう感じますか？',
            '自分の希望を確かめる自分':
                f'{plan}と両立できるかを考える前に、まず{event}に行きたいかどうか、自分の気持ちを言葉にします。'
                '誘いを受けるか決めるとき、予定の都合だけでなく、行きたいかどうかも大切にする自分でいたいですか？',
            '別の日を提案する自分':
                f'誘われた日が{plan}と重なるなら、{event}に行ける別の日を探して、{peer}に提案します。'
                '予定が重なったとき、どちらかを諦める前に別の機会を探す自分をどう思いますか？',
        }
    if available:
        # A saved set is checked against its own version of all three questions.
        if open_questions:
            rest = '帰ってから休む時間も残しておくとしたら、どんな気持ちで返事ができそうですか？'
            wish = '予定が空いていることをいったん脇に置くと、今はどんな返事をしたいですか？'
            day_choice = 'その日に行けるとしても、自分の希望で別の日を提案することをどう感じますか？'
        else:
            rest = '予定が空いたとき、休む時間も予定に入れる自分をどう感じますか？'
            wish = '行けることと行きたい気持ちを分けて、返事を決める自分でいたいですか？'
            day_choice = '都合がつく日でも、いつ会いたいかを自分から伝える自分をどう思いますか？'
        if day := opening['day']:
            deadlines = invitation_deadlines(limits)
            by = deadlines[0] if len(deadlines) == 1 else ''
            return {
                '休む時間を残す自分':
                    f'{day}の{event}に行くなら、帰宅後に休む時間も取れそうか予定表で確かめ、{by}返事をします。'
                    + rest,
                '自分の希望を確かめる自分':
                    f'{day}に{peer}と{event}に行きたいか、自分の気持ちを確かめて{by}返事をします。'
                    + wish,
                '別の日を提案する自分':
                    f'{event}には行きたくても、{day}は別のことに時間を使いたいなら、{by}{peer}に別の日を提案します。'
                    + day_choice,
            }
        return {
            '休む時間を残す自分':
                f'{event}に出かけるなら、帰ったあとにどれだけ休めるかを確かめます。'
                + rest,
            '自分の希望を確かめる自分':
                f'行けるようになった今、{peer}と{event}に行きたいかどうかを考えます。'
                + wish,
            '別の日を提案する自分':
                f'{event}には行きたくても、空いた時間を別のことに使いたいなら、{peer}に別の日を提案します。'
                + day_choice,
        }
    return {}


# A wish to go is already an answer. The open issue is how to make room
# for time off. Do not silently turn that wish into a wish to see the host.
_REST_AND_OUTING = re.compile(
    r'(?:自分も|私も|本当は|今回は)?行きたい(?:気持ちもある|のだ|んだ|です)?(?:けれども?|けど|が)、?'
    r'(?P<rest>(?:一人|ひとり)で休む|家で(?:ゆっくりする|休む)|のんびりする)'
    r'時間も(?:ほしい|欲しい|取りたい|大切にしたい)(?:です)?。'
    r'(?:どう|どんなふうに)返事をするか考えたい(?:です)?。?')
_TWO_WISHES = re.compile(
    r'行きたい気持ちもある(?:けれども?|けど|が)、?'
    r'(?P<rest>(?:一人|ひとり)で休み|家で(?:ゆっくりし|休み)|のんびりし)'
    r'たい気持ちもあ(?:る|ります)。'
    r'(?:どう|どんなふうに)返事をするか考えたい(?:です)?。?')


# Either desire may come first. A duration next to 休む is a wish
# about time alone, never a new deadline or the duration of the outing.
_MINUTES = r'(?:(?:[1-5１-５][0-9０-９]|[1-9１-９一二三四五六七八九])分|[二三四五]?十[一二三四五六七八九]?分)'
_DURATION = rf'(?:半時間|[1-9１-９一二三四五六七八九]時間(?:半|{_MINUTES})?|{_MINUTES})(?:くらい|ぐらい|ほど)?'
_REST_PLACE = r'(?P<where>一人で|ひとりで|家で)'
_REST_SPAN = rf'(?P<at_least>少なくとも|最低でも)?(?P<duration>{_DURATION})(?P<minimum>は)?'
_AFTER_OUTING = r'(?P<after>帰ってから|帰ったら|帰宅後(?:に|は)?)'
_TIMED_REST = tuple(re.compile(
    rf'{_AFTER_OUTING}?、?(?P<interval>{phrase})'
    r'(?P<rest>休み|ゆっくりし|のんびりし)たい(?:です)?')
    for phrase in (_REST_PLACE + _REST_SPAN, _REST_SPAN + _REST_PLACE, _REST_SPAN))
# An amount modifying the time to set aside is also a wish, not a
# duration of the invitation. Preserve the author's own lower bound.
_REST_TIME = re.compile(
    rf'{_AFTER_OUTING}?、?{_REST_PLACE}?(?P<rest>休む|ゆっくりする|のんびりする)時間[はもがを]?'
    rf'(?P<interval>{_REST_SPAN})(?:ほしい|欲しい|取りたい|残したい|確保したい)(?:です)?')
_WANT_TO_GO = re.compile(
    r'(?:自分も|私も|本当は|今回は)?(?P<event>[ぁ-ん一-龠ァ-ヺー]{1,14}?(?:には|にも|に|は|も))?'
    r'行きたい(?:気持ちもあ(?:る|ります)|のだ|んだ|です)?')


def _rest_interval(wish, activity):
    # Attach the duration only to the wish to rest. A walk of 30 minutes,
    # someone else's wish and a negative or tentative wish do not match.
    reply = re.search(r'。(?:どう|どんなふうに)返事をするか考えたい(?:です)?。?$', wish)
    if not reply:
        return None
    # A full stop separates the two wishes, not two unrelated events.
    # Verify both clauses in full and bind any minimum to rest alone.
    # 時間が30分ほしい keeps the が inside the requested duration.
    parts = re.split(r'(?:。\s*(?:でも|ただ|一方で|それでも|けれども?|けど)?|けれども?|けど|(?<!時間)が)、?\s*',
                     wish[:reply.start()])
    if len(parts) != 2:
        return None
    for rest, outing in (parts, parts[::-1]):
        match = next((m for order in _TIMED_REST if (m := order.fullmatch(rest))), None)
        reserve = _REST_TIME.fullmatch(rest)
        if reserve and not _REST_FIRST.fullmatch(wish):
            match = reserve
        go = _WANT_TO_GO.fullmatch(outing)
        if not match or not go:
            continue
        if go['event'] and not re.fullmatch(re.escape(activity) + r'(?:には|にも|に|は|も)', go['event']):
            return None
        when = '帰ってから' if match['after'] else ''
        if match['at_least'] and match['duration'].endswith(('くらい', 'ぐらい', 'ほど')):
            return None
        if reserve:
            return when + (reserve['where'] or '') + reserve['interval'] + reserve['rest']
        # The speaker may put either the time or being alone first.
        span = match['interval']
        verb = '休む' if match['rest'] == '休み' else match['rest'][:-1] + 'する'
        return when + span + verb
    return None


_REST_FIRST = re.compile(
    r'(?:(?P<rest>(?:一人|ひとり)で休む|家で(?:ゆっくりする|休む)|のんびりする)'
    r'時間(?:は|も|が)?(?P<duration>(?:半時間|[1-9１-９一二三四五六七八九]時間(?:半)?|[1-5１-５][0-9０-９]分|[二三四五]?十分)(?:くらい|ぐらい|ほど)?)?'
    r'(?:ほしい|欲しい|取りたい|大切にしたい)|'
    r'(?P<stem>(?:一人|ひとり)で休み|家で(?:ゆっくりし|休み)|のんびりし)たい(?:気持ちもある)?)'
    r'(?:です)?(?:けれども?|けど|が)、?(?P<event>[ぁ-ん一-龠ァ-ヺー]{1,14}?(?:には|にも|に|は|も))?'
    r'行きたい(?:気持ちもあ(?:る|ります)|です)?。'
    r'(?:どう|どんなふうに)返事をするか考えたい(?:です)?。?')


def _balance_rest(intent, limits):
    opening = _INVITED.match(intent)
    wish = intent[opening.end():]
    duration = ''
    interval = _rest_interval(wish, opening['activity'])
    if interval:
        rest = interval
    elif direct := _REST_AND_OUTING.fullmatch(wish):
        rest = direct['rest']
    elif pair := _TWO_WISHES.fullmatch(wish):
        stem = pair['rest']
        rest = stem[:-1] + ('む' if stem.endswith('み') else 'する')
    elif reverse := _REST_FIRST.fullmatch(wish):
        if reverse['event'] and not re.fullmatch(
                re.escape(opening['activity']) + r'(?:には|にも|に|は|も)', reverse['event']):
            return {}
        stem = reverse['stem']
        rest = reverse['rest'] or stem[:-1] + ('む' if stem.endswith('み') else 'する')
        duration = reverse['duration'] or ''
    else:
        return {}
    # Keep the commitment and the preference distinct. A proposed return
    # time must never become an asserted travel time or a guaranteed result.
    limits = [reply_condition(field) for field in limits]
    deadlines, returns = invitation_deadlines(limits), invitation_home_plans(limits)
    if len(deadlines) > 1 or len(returns) > 1 or len(deadlines) + len(returns) != len(limits):
        return {}
    by = deadlines[0] if deadlines else ''
    clock = ''
    if returns:
        time, prefer = returns[0]
        clock = f'{time}までに帰りたいという希望' if prefer else f'{time}までに帰る予定'
    activity = opening['activity']
    event = (opening['day'] + 'の' if opening['day'] else '') + activity
    peer = opening['peer']
    detail = '帰りの移動時間'
    if activity == '映画':
        detail = '上映が終わる時刻と帰りの移動時間'
    elif activity in _PERFORMANCES:
        detail = '終演予定と帰りの移動時間'
    elif activity == '散歩' or re.fullmatch(_WALKING_EVENTS, activity):
        detail = '出発時刻と歩く時間'
    first = f'{clock}も踏まえて、' if clock else ''
    second = f'{clock}を踏まえ、' if clock else ''
    if interval:
        possible = interval[:-1] + 'め' if interval.endswith('休む') else interval[:-2] + 'でき'
        plan = f'{clock}に合わせて、' if clock else ''
        return {
            '休む時間を残す自分':
                f'{plan}{event}に行く場合の{detail}を確かめます。'
                f'{possible}そうなら、{by}どんな返事をしたいですか？',
            '自分の希望を確かめる自分':
                f'{event}に行って、{interval}日と、今回は{activity}を見送る日を思い浮かべます。'
                f'{second}{by}返事をするとしたら、今の自分にはどちらの過ごし方が合いそうですか？',
            '別の日を提案する自分':
                f'{second}{possible}そうにないときは、{event}に行きたい気持ちを{peer}に伝えます。'
                f'{by}別の日を提案するとしたら、どんなふうに声をかけたいですか？',
        }
    if returns:
        third = (f'{clock}も、{rest}時間も大切にしたいときは' if prefer else
                 f'{time}までに帰っても{rest}時間が足りそうにないなら')
    else:
        third = f'{rest}時間が十分に取れそうにないなら'
    if duration:
        return {
            '休む時間を残す自分':
                f'{rest}時間を{duration}残せるように、{first}{event}の{detail}を確かめ、{by}返事をします。'
                'その時間を先に予定に入れておくと、どんな気持ちで返事ができそうですか？',
            '自分の希望を確かめる自分':
                f'{event}に行った日の夜と、{duration}{rest}時間を取った日の夜を思い浮かべます。'
                f'{second}{by}返事をする前に、どちらの過ごし方が今の自分に合うと感じますか？',
            '別の日を提案する自分':
                f'{second}{duration}{rest}時間を取るのが難しそうなら、{event}に行きたい気持ちを{peer}に伝えます。'
                f'{by}別の日を提案するとしたら、どんなふうに声をかけたいですか？',
        }
    return {
        '休む時間を残す自分':
            f'{rest}時間をどれくらい残したいか、先に決めます。{first}{event}に行く場合の'
            f'{detail}を確かめ、{by}返事をします。休む時間も予定に入れてみると、どんな返事ができそうですか？',
        '自分の希望を確かめる自分':
            f'{event}に行く自分と、{rest}自分を順に思い浮かべます。'
            f'{second}今の気持ちに合う過ごし方を選んで、{by}返事をします。'
            'あとで振り返ったとき、どちらを選んでよかったと思えそうですか？',
        '別の日を提案する自分':
            f'{third}、{event}への返事で、行きたい気持ちを{peer}に伝えます。'
            f'{by}別の日を提案するとしたら、どんなふうに声をかけたいですか？',
    }


def invitation_views(rows, intent, *, balance=False, reply_times=False, priorities=False, open_questions=False, home_by=False,
                     bounded=False, single=False, digital=True, preferences=False, arrival=False, by_then=False, spoken=False, kanji=False):
    """Bind each reflection to an actual choice, even when the model swaps the cards.

    A saved intention carries the original graph and title, not the private
    wish. Its check therefore needs no event inferred from a previous answer.
    """
    if intent is not None and not considering_invitation(intent, replay=True):
        return None
    event = _INVITED.match(intent)['activity'] if intent is not None else None
    questions = {}
    if balance and intent is not None:
        questions = _balance_rest(intent, [c['text'] for c in rows[0]['required_conditions']])
        if not questions:
            return None
    elif priorities and intent is not None:
        limits = [c['text'] for c in rows[0]['required_conditions']]
        if reply_times:
            revised = [reply_condition(field) for field in limits]
            if revised == limits:
                return None
            limits = revised
        if preferences:
            arrivals = invitation_home_plans(limits, earlier=not arrival, by_then=by_then, spoken=spoken, kanji=kanji)
            home = [clock for clock, _ in arrivals]
        else:
            home = invitation_home_limits(limits, digital=digital) if bounded or single or home_by else None
        if bounded or single:
            opening = _INVITED.match(intent)
            wish = re.sub(r'^(?:次は|今度は|今回は)、?', '', intent[opening.end():])
            questions = _bounded_invitation(opening, wish, limits, home, single=single)
        else:
            questions = _priority_questions(intent, limits, open_questions=open_questions, home=home, arrival=arrival)
        if not questions and preferences and home_by and kanji:
            questions = _planning_questions(intent, limits, arrivals)
        elif questions and preferences and len(arrivals) == 1 and arrivals[0][1]:
            questions = _preferred_return(_INVITED.match(intent), limits, arrivals[0][0], by_then=by_then, spoken=spoken)
        if not questions:
            return None
    result = []
    seen = set()
    for row in rows:
        step = row['nodes'][-2]
        action = step['text']
        label = row['label']
        shifted = _shifted(row)
        if (row['label'] == '休む時間を残す自分' and
                action == '予定表を開き、帰ってから一人で休む時間を取れるか確かめます。'):
            text = (f'予定表を開き、{event}から帰ったあとに一人で休む時間がどれだけ残るか確かめます。'
                    '次に誘われたときも、休む時間を予定の一つとして考えて返事をする自分をどう感じますか？')
        elif (row['label'] == '自分の希望を確かめる自分' and
                (shifted or action == '誘われていなくても自分から行きたいかどうかを考えます。')):
            label = '二つの過ごし方を思い描く自分' if balance else '行きたい気持ちを確かめる自分'
            text = (f'誘われていなくても、自分から{event}に行きたいと思うか考えてみます。'
                    '声をかけてもらったとき、まず自分の気持ちを確かめてから答える自分でいたいですか？')
        elif (row['label'] == '別の日を提案する自分' and
                (shifted or action == 'その日に都合がつかなければ、自分から別の日を提案します。')):
            text = (f'誘われた日に都合がつかなければ、{event}に行けそうな別の日をこちらから提案します。'
                    '予定が合わなくても、会いたいときには別の機会をつくろうとする自分をどう思いますか？')
        else:
            return None
        seen.add(row['label'])
        nodes = list(row['nodes'])
        if event:
            nodes[-2] = dict(step, text=questions.get(row['label'], text))
        result.append(dict(row, label=label, nodes=nodes))
    return result if len(seen) == len(rows) == 3 else None
