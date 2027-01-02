"""Read an explicit explanation against its own recorded choice."""
import re
from typing import NamedTuple

from emlis_ai_safety_triage import build_emlis_safety_triage_decision
from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import _CHOICE_ACTION, _choice_particle
from cocolon_meaning_experience_engine.interpretation_update import needs_explanation
from cocolon_meaning_experience_engine.natural_reply_cognition import source_context_allows_finite_hints

# Limit this reading to an explicit reason, not a guess, reported speech,
# advice, a correction to the action itself or another person's intention.
_PURPOSE = re.compile(
    r'[ぁ-んァ-ヺー一-龠々]{1,47}(?<![冷重眠煙])(?<!ありが)(?<!めで)'
    r'(?:たかった|たくなかった|たいと思った|たくないと思った)')
# Checking a roster is not evidence that the job was assigned to the writer.
_STATED_DUTY = {'自分の担当だった', '自分の担当ではなかった'}
_CIRCUMSTANCE = re.compile(
    r'[ぁ-んァ-ヺー一-龠々]{1,40}(?:が壊れた|が壊れていた|が使えなくなった|が手元にあった|が手元になかった'
    r'|が残っていた|があった|がなかった|が空いていた|が空いていなかった|が重なった|が重なっていた'
    r'|が入った|が入っていた|が必要になった|が間に合わなかった)')
_UNCLEAR = re.compile(r'訂正|違[いうっ]|ではなく|じゃなく|本当は|だけど|勘違い|ではなかった|と言|そうです|らしい|かもしれ|と言われ|例えば|もしも|けれど|けど|のでは|んじゃ|から|ので')
_SELF = r'(?:私|わたし|僕|ぼく|自分|俺)'
# Count and workload are stated circumstances, not intentions. Limit
# possessors to the writer and preserve any time qualifier in the quote.
_WORKLOAD = re.compile(
    r'(?P<subject>(?:(?:今日|昨日|その日|当日|その週|今週|先週|今月|先月|今期|今学期|今年|昨年)[のは])?'
    rf'(?:{_SELF}の)?(?:仕事|業務|作業|残業|予定|予約|注文|案件|授業|課題|宿題|シフト|出勤日|休み|打ち合わせ|打合せ|会議)'
    r'(?:量|時間|日数|件数|の量|の数|の時間|の日数|の件数)?)が(?:少なかった|多かった|立て込んでいた)')
_OTHER_PERSON = (
    r'(?:先輩|後輩|同僚|上司|部下|友人|友達|友だち|家族|先生|子供|子ども|息子|娘|夫|妻|'
    r'さん|くん|ちゃん|彼|彼女|母|父|妹|弟|兄|姉)')
_OTHER_ACTOR = re.compile(_OTHER_PERSON + r'(?:は|が|も)')
# A companion in a wish to talk is not a speaker reporting a quotation.
# Require the entire desire, including an explicit person before と.
_TALK_WITH = re.compile(
    r'(?P<person>(?:(?:前|今|次|以前|当時|現在|元)の|新しい)?'
    rf'(?:(?!さん|くん|ちゃん){_OTHER_PERSON}|同級生|担当者|担当の(?:方|人)|前任者|後任者|責任者|(?:編集|部|課|室|所|店|班|会|委員|学|校|社)長|'
    r'[一-龠々ァ-ヺー]{1,12}(?:さん|くん|ちゃん|の人))'
    r'(?:たち|達)?)と(?:二人で|ゆっくり|直接)?話した(?:かった|くなかった)')
_OTHER_TOPIC = re.compile(r'(?<=[一-龠々ァ-ヺー])[はも]|(?<=[ぁ-ん])は')
_WHILE = re.compile(r'(?<=[いきぎしじちにひびみりえけげせぜてでねへべめれ見来])ながら')
_CORRECTED_CAUSE = re.compile(
    r'(?P<rejected>[^。、「」]{1,68})(?:(?:から|わけ)(?:では|じゃ)'
    r'(?:なく(?:て)?[、 ]?|(?:ない(?:です|んです)?|ありません)[。！]\s*)|から(?:です|だ)?。\s*(?:訂正[、。]|いや、|正確には、?)\s*)'
    r'(?P<accepted>[^。、「」]{1,68})')


# When the subject made the object, distinguish the maker from the
# observer. A bare possessive such as 妹の絵 cannot tell us who made it.
_MADE_OBJECT = re.compile(
    rf'(?:{_OTHER_PERSON}|[一-龠々ァ-ヺー]{{1,8}}さん)(?:たち)?が(?:初めて|自分で)?'
    r'(?:出品した|展示した|描いた|書いた|作った|撮った|発表した|仕上げた|作曲した|演奏した)'
    r'(?:作品|絵|絵画|写真|映像|動画|版画|曲|歌|詩|陶器|人形|絵本|彫刻|小説|物語|お話)を'
    r'(?:自分の目で|この目で|直接|間近で)?(?:見|聴き|聞き|読み)(?:に行き)?た(?:かった|くなかった)')


# In 「息子が走るところを撮りたかった」 the subject of 走る
# belongs inside the object of 撮る. Require the embedded action,
# its boundary and the outer wish together. A subject followed by
# just an object and a wish (e.g. 息子が写真を撮りたかった) cannot
# be given to the writer. Do not infer that either action occurred.
_SCENE_WISH = re.compile(
    rf'(?!(?:{_SELF}|誰|本人|他人)(?:たち|達)?が)'
    # Mixed-script subjects (e.g. 飼い犬) still need one explicit が.
    r'(?:友だち|子ども|いとこ|[一-龠々ァ-ヺー]{1,10}(?:[いきしりみて][一-龠々ァ-ヺー]{1,6})?'
    r'(?:さん|くん|ちゃん)?)(?:たち|達)?が'
    r'(?:初めて)?(?:最後まで|ここまで|そこまで)?'
    r'(?:[一-龠々ァ-ヺー]{1,12}を[一-龠々]{1,5}[わかがさたなばまら]れて)?'
    r'(?:[一-龠々ァ-ヺー]{1,12}(?:の[一-龠々ァ-ヺー]{1,8})?[でにを]){0,2}'
    # Bound kana verbs to stems without topic, subject or quotation
    # particles. Do not consume a second person's reported intention.
    r'(?:もらう|[ァ-ヺー]{2,12}する|[一-龠々]{1,8}(?:[いきぎしちびみりけげせべめれ][一-龠々]{1,5})?'
    r'(?:[うくぐすつぬぶむる]|[いきぎじしちびみえけげせぜてでねへべめれ]る|[いきぎしちびみり]こむ|'
    r'を?する|[いしっ]?て(?:い?る|くる|来る)|[いん]でい?る)|'
    r'[あいうえおかきくけこさしすせそたちつてなぬねひふほまみむめやゆよらりるれろわっ]{2,6}[うくぐすつぬぶむる])'
    r'(?:ところ|所|場面|瞬間|様子|姿|の)を'
    r'(?:自分の目で|この目で|直接|自分で|間近で|(?:すぐ)?(?:そば|近く|隣)で|自分の[ァ-ヺー一-龠]{1,10}で|'
    r'[一-龠]{1,5}(?:前|側|席)で|(?P<seat>[一-龠]{1,5}席から))?'
    r'(?:(?:写真|動画|映像|音声|記録)に(?:残し|収め)|撮り|写し|録り|描き|残し|記録し|撮影し|録音し|録画し|'
    r'(?:見|聞き|聴き)(?:に行き)?|見届け|見守り)'
    r'(?:たかった|たくなかった|たいと思った|たくないと思った)')


def _personal_reason(reason, *, allow_scene=False):
    # 「〜したいと思った」 is itself the reported intention, not a
    # claim that the intended action actually happened.
    check = re.sub(r'た(?:い|くない)と思った$', 'たかった', reason)
    # Here ではなかった negates a specific assignment, not the
    # surrounding explanation. Accept only a complete first-person fact.
    if reason in _STATED_DUTY:
        return source_context_allows_finite_hints(reason)
    purpose = _PURPOSE.fullmatch(reason)
    if allow_scene and purpose and _MADE_OBJECT.fullmatch(reason):
        return (not _REPLY_CONFLICT.search(reason) and not _UNCLEAR.search(reason)
                and source_context_allows_finite_hints(check))
    if allow_scene and purpose and (scene := _SCENE_WISH.fullmatch(reason)):
        # 「客席から」 gives a vantage point, not a second cause.
        scoped = reason.replace(scene['seat'], '', 1) if scene['seat'] else reason
        return (not _UNCLEAR.search(scoped) and not _REPLY_CONFLICT.search(reason)
                and source_context_allows_finite_hints(check))
    conversation = _TALK_WITH.fullmatch(check)
    # In a personal wish even an unfamiliar name or title can introduce
    # another speaker. Do not resolve an ambiguous subject by guessing.
    workload = _WORKLOAD.fullmatch(reason)
    return bool((purpose or _CIRCUMSTANCE.fullmatch(reason) or workload)
                and not _UNCLEAR.search(reason) and not _OTHER_ACTOR.search(reason)
                and (workload or not _OTHER_TOPIC.search(reason))
                # In 見ながら the が is part of a conjunction, not a subject
                # marker. Never remove an actual subject from the quotation.
                and _WHILE.sub('', reason).count('が') <= (0 if purpose else 1)
                and source_context_allows_finite_hints(conversation['person'] if conversation else check))


def _linked_wish(reason):
    # Link 「〜したいから」and「〜したくて」to this past decision only.
    # Keep the negative form intact and require a verbal stem. For
    # example, 冷たくて and 重たくて are not expressions of intent.
    wish = re.fullmatch(r'(.{0,46}[いきぎしじちにひびみりえけげせぜてでねへべめれ見来])た(い|くない|くて|くなくて)', reason)
    if not wish:
        return reason
    return wish[1] + ('たくなかった' if wish[2] in ('くない', 'くなくて') else 'たかった')


_DUTY_ACTIONS = ('引き受けた', '引き受けなかった', '断った', '断らなかった')


def _fits_choice(reason, quote, plain):
    if reason in _STATED_DUTY and ('担当' in quote or plain not in _DUTY_ACTIONS):
        return False
    if quantity := _WORKLOAD.fullmatch(reason):
        subject = re.escape(quantity['subject'].replace('は', 'の')).replace('の', '[はの]')
        if re.search(subject + r'が(?:少なかった|多かった|立て込んでいた)', quote):
            return False
    return _personal_reason(reason, allow_scene=True) and reason not in quote


_CHANGE_OF_SCENE = re.compile(r'のは|^(?:今回は|今は|前回は|次は|今度は|やっぱり|本当は|それで|だから)')


def _single_reason(choice, explanation):
    target, quote, _, plain, polite = choice
    obj = target + _choice_particle(plain)
    action = obj + plain
    completed = rf'{re.escape(obj)}(?:{re.escape(plain)}|{re.escape(polite)})'
    text = explanation.strip().removesuffix('。')
    # An objection can introduce the person's own explanation. Keep it
    # intact in the saved note and still require a complete, named choice.
    lead = re.match(r'([^。！？!?\r\n]{1,48})[。！？!?\r\n]+\s*', text)
    if lead and needs_explanation(lead[1], objection_only=True):
        text = text[lead.end():]
    matched = re.fullmatch(rf'(?:{_SELF}が)?{re.escape(action)}(?:のは|理由は)[、 ]?'
                           r'(?P<reason>.+?)(?:から(?:です|だ|なんです)?|ため(?:です|だ)|(?P<spoken>[んの]です))',
                           text, re.DOTALL)
    if matched:
        reason = matched['reason']
        # Only the explicitly linked reason after a rejection belongs to
        # this decision. Do not silently accept an ambiguous exception,
        # another actor or a contradiction of the original written reason.
        correction = _CORRECTED_CAUSE.fullmatch(reason)
        # 「休みたかったんです」 explains this decision only when it
        # completes an explicit contrast. A wish alone does not say why.
        if matched['spoken'] and (not correction or not _PURPOSE.fullmatch(correction['accepted'])):
            return None
        if correction:
            rejected = re.sub(rf'^{_SELF}[はが]', '', correction['rejected'])
            reason = correction['accepted']
            if ((not _personal_reason(rejected) and rejected not in {'忙しかった', '時間が足りなかった'})
                    or rejected in quote or rejected in reason
                    or _CHANGE_OF_SCENE.search(reason)):
                return None
    elif '。' in text:
        # Two adjacent sentences can be one explanation. Require an
        # explicit causal link and the entire original choice. A bare
        # juxtaposition, a third sentence or an attributed reply is not it.
        matched = re.fullmatch(
            rf'(?:{_SELF}[はが]、?)?(?P<reason>[^。、\r\n]{{1,58}})。[ 　]*(?:\r?\n[ 　]*)?'
            rf'(?:それで|だから)、?[ 　]*(?:{_SELF}[はが]、?)?{completed}', text)
        if not matched:
            # The person may give the decision first, then explicitly
            # name their own reason. The final から is required even
            # when they introduce the second sentence with 理由は.
            matched = re.fullmatch(
                rf'(?:{_SELF}[はが]、?)?{completed}。[ 　]*(?:\r?\n[ 　]*)?'
                rf'(?:(?:その)?理由は、?[ 　]*)?(?:{_SELF}[はが]、?)?(?P<reason>[^。、\r\n]{{1,58}})'
                r'から(?:です|だ|なんです)?', text)
        if not matched:
            return None
        reason = re.sub(r'(?<=かった)です$', '', matched['reason'])
        reason = re.sub(r'と思いました$', 'と思った', reason)
        # Require an independent past statement before the connector.
        # In particular, do not reinterpret an unfinished 〜たくて or
        # silently assign another person's circumstances to the author.
        if (not _personal_reason(reason, allow_scene=True)
                or (reason not in _STATED_DUTY and re.search(r'.は', reason))
                or (_CIRCUMSTANCE.fullmatch(reason) and re.search(_OTHER_PERSON + 'の', reason))):
            return None
    else:
        # A person may start with the reason. Match the *whole* choice in
        # the same polarity and tense, including its object and particle.
        matched = re.fullmatch(
            rf'(?:{_SELF}[はが]、?)?(?P<reason>.+?)(?:(?:ので|から|(?<=た)ため(?=、))|(?<=たくて)|(?<=たくなくて))[、 ]?'
            rf'(?:{_SELF}[はが])?{completed}', text)
        if not matched:
            return None
        reason = matched['reason']
    reason = _linked_wish(re.sub(rf'^{_SELF}[はが]', '', reason))
    if (not _fits_choice(reason, quote, plain)
            or not build_emlis_safety_triage_decision(current_input=explanation).normal_observation_allowed):
        return None
    return action, reason


# A new explanation can revise one choice while leaving another alone.
# Never take the last reason in the paragraph just because it is last.
_ACTIONS = {form: polite for _, yes, polite_yes, no, polite_no in _CHOICE_ACTION
            for form, polite in ((yes, polite_yes), (no, polite_no))}
_PLAIN = {form: plain for plain, polite in _ACTIONS.items() for form in (plain, polite)}
_NAMED_CHOICE = re.compile(rf'を(?:{"|".join(_PLAIN)})(?=のは|理由[はが]|。|$)')
_REVISION = r'(?:訂正(?:します)?[、。]|いや、|正確には、?|やっぱり、?)'
_PREFIX = rf'(?P<revision>{_REVISION})?\s*'
_TARGET = r'(?P<target>[一-龠々ァ-ヺー]{1,24}(?:[いきぎしじちづてびみりれわ][一-龠々ァ-ヺー]{1,16})?)'
_OBJECT = _TARGET + 'を'
_STATEMENT = re.compile(
    rf'{_PREFIX}(?P<sentence>(?:{_SELF}が)?{_OBJECT}'
    rf'(?P<action>{"|".join(_ACTIONS)})(?:のは|理由は)[、 ]?[^。！？!?「」\n]{{1,68}}(?:。|$))')
_REASON_FIRST = re.compile(
    rf'{_PREFIX}(?P<sentence>[^。！？!?「」、\r\n]{{1,58}}(?:ので|から|ため|たくて|たくなくて)[、 ]?'
    rf'(?:{_SELF}[はが])?{_OBJECT}(?P<action>{"|".join(_PLAIN)})(?:。|$))')
# Treat a completed action and its adjacent causal sentence as a unit.
# This is only segmentation. _single_reason must still verify both sentences
# (including the speaker and tense) and the entire note must be consumed.
_PAIR_BREAK = r'。[ 　]*(?:\r?\n[ 　]*)?'
_PAIR_CHOICE = rf'(?:{_SELF}[はが]、?)?{_OBJECT}(?P<action>{"|".join(_PLAIN)})'
_STANDALONE_CHOICE = re.compile(_PAIR_CHOICE + '。?')
_PAIR_REASON = r'[^。！？!?「」、\r\n]{1,58}'
_CHOICE_PAIR = re.compile(
    rf'{_PREFIX}(?P<sentence>{_PAIR_CHOICE}{_PAIR_BREAK}(?:(?:その)?理由は、?[ 　]*)?'
    rf'(?:{_SELF}[はが]、?)?{_PAIR_REASON}から(?:です|だ|なんです)?(?:。|$))')
_REASON_PAIR = re.compile(
    rf'{_PREFIX}(?P<sentence>(?:{_SELF}[はが]、?)?{_PAIR_REASON}{_PAIR_BREAK}'
    rf'(?:それで|だから)、?[ 　]*{_PAIR_CHOICE}(?:。|$))')
_RETRACTION = re.compile(rf'。\s*{_REVISION}')
_NAMED_REPLACEMENT = re.compile(
    rf'{_REVISION}\s*(?P<sentence>{_TARGET}の(?:方|ほう|理由)は、?'
    rf'(?P<reason>{_PAIR_REASON})から(?:です|だ|なんです)?(?:。|$))')
_CLAIM = r'(?:理由|説明)(?:だけ)?[はをも]?、?'
_MAY_WITHDRAW = re.compile(_CLAIM + r'(?:取り消|取消|撤回|取り下げ)')
_WITHDRAWAL = re.compile(
    rf'{_PREFIX}{_TARGET}(?:の|を(?P<action>{"|".join(_ACTIONS)})){_CLAIM}'
    r'(?:取り消し|取消し|撤回し|取り下げ)(?:ます|た|ました|て(?:ください|ほしい(?:です)?))(?:。|$)')


# Several reasons for one decision are not several decisions. Only a
# pair has a 前者 and 後者. Longer lists need an explicit count and ordinals.
_THREE_INDICES = (r'(?:一つ目|ひとつ目|[1１]つ目|最初の理由)', r'(?:二つ目|ふたつ目|[2２]つ目)', r'(?:三つ目|みっつ目|[3３]つ目)')
_FOUR_INDICES = (*_THREE_INDICES, r'(?:四つ目|よっつ目|[4４]つ目)')
_TWO_INDICES = (rf'(?:{_THREE_INDICES[0]}|前者)', rf'(?:{_THREE_INDICES[1]}|後者|もう一つ|もうひとつ|もう[1１]つ)')
_INDEX = rf'(?:{_TWO_INDICES[0]}|{_TWO_INDICES[1]}|{_THREE_INDICES[2]}|{_FOUR_INDICES[3]})(?:の理由)?'
_TWO = r'(?:二つ|ふたつ|[2２]つ)'
_THREE = r'(?:三つ|みっつ|[3３]つ)'
_FOUR = r'(?:四つ|よっつ|[4４]つ)'
_REASON_COUNT = re.compile(
    rf'(?:{_SELF}が)?{_OBJECT}(?P<action>{"|".join(_ACTIONS)})理由[はが]、?'
    rf'(?P<count>{_TWO}|{_THREE}|{_FOUR})(?:あります|ありました|ある|です|でした)?[。\n]\s*')
_REASON_CLAUSE = rf'(?P<literal>(?P<reason>{_PAIR_REASON})から(?:です|だ|なんです)?(?:。|$))'
_INDEXED = re.compile(rf'(?P<index>{_INDEX})[はが]、?' + _REASON_CLAUSE)
_CITATION = rf'{_PAIR_REASON}。?'
_CITED_REASON = rf'「(?P<old>{_CITATION})」'
_CITED_PART = r'(?:の(?:方|ほう|理由|部分)|という(?:部分|理由|説明))?'
# 「Aだけは違います」 singles out A. 「Aだけではありません」
# says A was not the only reason and must not withdraw it.
_CITED_DENIAL = (r'(?:(?:だけ)?は、?(?:違います|違う|(?:誤り|間違い)(?:です|でした))|'
                 r'(?:では|じゃ)(?:ありません|ない(?:です)?))')
# A denial and the next sentence can be one correction. Require a
# correction marker, an adjacent reason and a unique active quotation.
# Keep the new literal alone so another edit can refer to its own words.
_ADJACENT_REPAIR = rf'{_CITED_DENIAL}。\s*(?:正しくは|正確には|実際は)[、,]?[ 　]*'
_REPAIR_LINK = rf'(?:(?:では|じゃ)なく(?:て)?[、,]?|{_ADJACENT_REPAIR})'
_REPLACE_REASON = re.compile(
    rf'(?:{_REVISION}\s*(?P<index>{_INDEX})は、?|'
    rf'(?:{_REVISION})?\s*{_CITED_REASON}{_CITED_PART}{_REPAIR_LINK})' + _REASON_CLAUSE)
_EDIT_END = r'(?:ます|た|ました|てください)(?:。|$)'
_QUOTED_CHANGE = re.compile(
    rf'(?:{_REVISION})?\s*(?:(?P<index>{_INDEX})|{_CITED_REASON}{_CITED_PART})'
    rf'(?:だけ)?を、?「(?P<literal>{_PAIR_REASON})」'
    r'(?:に|と)(?:訂正し|修正し|変更し)' + _EDIT_END)
# In a correction such as 「…」は誤りで「…」です the second quotation
# replaces only the first. Without a replacement the motive is disputed.
_CITED_DISPUTE = re.compile(
    rf'(?:{_REVISION})?\s*{_CITED_REASON}{_CITED_PART}'
    rf'(?:(?:{_REPAIR_LINK}|(?:だけ)?は(?:誤り|間違い)で[、,]?)'
    rf'「(?P<literal>{_CITATION})」(?:です|でした)?|{_CITED_DENIAL})(?:。|(?<=。」)|$)')
_UNDO_REASON = re.compile(
    rf'(?:(?:今|先ほど|直前|さっき)|(?P<index>{_INDEX}))の(?:(?P<drop>撤回|取り消し|取り下げ)|訂正|修正|変更)'
    r'(?:だけを?|を)(?:取り消し|撤回し)' + _EDIT_END)
_RESTORE_REASON = re.compile(
    rf'(?P<index>{_INDEX})(?:だけ)?を、?(?:(?P<original>元|最初)の(?:理由|内容|説明)|'
    r'(?:一つ前|ひとつ前|直前|[1１]つ前)(?:の(?:理由|内容|説明))?)に戻し' + _EDIT_END)
# Detect an incomplete or ambiguous list too, so that it cannot be
# mistaken for one simple reason.
_REASON_INTRO = re.compile(
    rf'(?:{_SELF}が)?{_OBJECT}(?P<action>{"|".join(_ACTIONS)})(?:理由は|のは)、?')
# 「母のところ」「そのとき」 belong inside the same explanation.
# The next part must independently support this same completed choice.
_CONTINUING = re.compile(
    rf'(?P<reason>{_PAIR_REASON}?)(?:(?:ことと|のと)(?!き|ころ)、?|(?<=[っれい]た)し、?|'
    r'から(?:です|だ|なんです)?。\s*(?:それと|それに|あと|さらに)、)')
_JOINED_HEAD = re.compile(_REASON_INTRO.pattern + _CONTINUING.pattern)
# Route even incomplete edits away from verbatim reuse. Only the fully
# parsed, unambiguous edits below can supply a replacement.
_QUOTED_EDIT = re.compile(
    rf'[」』]{_CITED_PART}(?:だけ)?[をは]?、?\s*'
    r'(?:取り消|取消|撤回|取り下げ|違|誤り|間違い|(?:では|じゃ)(?:なく|ない|ありません)|[「『]|(?:に|と)?(?:訂正|修正|変更))')
_ORDINAL = rf'(?:{"|".join(_FOUR_INDICES)})(?:の理由)?'
_GROUP_ITEM = rf'(?:{_ORDINAL}|「{_CITATION}」{_CITED_PART})'
_GROUP_DROP = re.compile(
    rf'(?P<positions>{_GROUP_ITEM}(?:[、と]{_GROUP_ITEM}){{1,3}})(?:だけ)?[をは]?、?'
    r'(?:取り消し|取消し|撤回し|取り下げ)(?:ます|た|ました|て(?:ください|ほしい(?:です)?))。?')
_DROP_REASON = re.compile(
    rf'(?:{_REVISION})?\s*(?:(?P<index>{_INDEX})|'
    rf'(?P<both>{_TWO}とも|両方(?:の理由)?|どちらも)|(?P<three>{_THREE}とも)|(?P<four>{_FOUR}とも)|'
    rf'(?P<all>(?:理由[はを])?(?:全部|全て|すべて))|'
    rf'{_CITED_REASON}{_CITED_PART})'
    r'(?:だけ)?[はを]?、?(?:取り消し|取消し|撤回し|取り下げ)'
    r'(?:ます|た|ました|て(?:ください|ほしい(?:です)?))(?:。|$)')
# Each speaker must name their own choice. A trailing correction after
# someone else's sentence cannot reach back across that sentence.
_SPEAKER = rf'(?:{_SELF}|{_OTHER_PERSON}|[一-龠々ァ-ヺー]{{1,8}}さん)が'
_SPEAKER_BOUNDARY = re.compile(rf'(?<=。)\s*(?={_SPEAKER})')
_SPOKEN_CHOICE = re.compile(
    rf'{_SPEAKER}'
    rf'{_OBJECT}(?P<action>{"|".join(_ACTIONS)})(?:のは|理由は)、?'
    rf'(?P<reason>{_PAIR_REASON})から(?:です|だ|なんです)?(?:。|$)')
_NUMBERED = re.compile(
    rf'理由[はが]、?(?:{_TWO}|{_THREE}|{_FOUR})|{_INDEX}(?:[はがを]|だけ|取り消|取消|撤回|取り下げ)')
_NAMED_OTHER = re.compile(
    rf'(?:^|[。\n])\s*(?!{_SELF}が)[一-龠々ぁ-んァ-ヺー]{{1,12}}が'
    rf'{_TARGET}を(?:{"|".join(_ACTIONS)})(?:のは|理由は)')


class _ActiveReason(NamedTuple):
    reason: str
    excerpt: str
    clause: str

    def matches_quote(self, old):
        # A copied reason may include its own causal ending. Match only
        # this revision's clause, not another speaker or a superseded
        # explanation. Keep the shorter excerpt for the next observation.
        return (old == self.reason or
                (old in self.clause and old.startswith(self.reason) and
                 re.fullmatch(r'から(?:です|だ|なんです)?。?', old[len(self.reason):]) is not None))


def _reason_subject(reason):
    # Retain the time and topic. Two opposing amounts for that same
    # subject cannot both explain one choice unless one was retracted.
    if quantity := _WORKLOAD.fullmatch(reason):
        return quantity['subject'].replace('は', 'の')
    return re.sub(r'た(?:かった|くなかった|いと思った|くないと思った)$', '', reason)


def _superseded_assignment(sentence, rest, plain):
    # An assignment already mentioned in the diary cannot be asserted
    # again. The author can still explicitly *replace* that explanation.
    # It is only a reference for the first edit. Restoring it later must
    # pass the usual _fits_choice check in put().
    if plain not in _DUTY_ACTIONS or not (intro := _REASON_INTRO.match(sentence)):
        return None
    clause = re.fullmatch(_REASON_CLAUSE, sentence[intro.end():])
    if not clause or clause['reason'] not in _STATED_DUTY:
        return None
    edit = _REPLACE_REASON.match(rest) or _QUOTED_CHANGE.match(rest) or _CITED_DISPUTE.match(rest)
    item = _ActiveReason(clause['reason'], sentence, sentence)
    if edit and edit['literal'] and edit['old'] and item.matches_quote(edit['old']):
        return item


def _listed_reasons(choice, text):
    """Read the whole list first, then resolve edits against the original positions."""
    target, quote, _, plain, _ = choice
    action = target + _choice_particle(plain) + plain
    joined = _JOINED_HEAD.match(text)
    header = _REASON_COUNT.match(text)
    indices = _TWO_INDICES
    items = {}

    def put(index, reason, literal, clause=None):
        # Keep the person's original words separate from the normalized
        # reading. Never combine contradictory wishes or a nested list.
        if (_CHANGE_OF_SCENE.search(reason) or re.search(r'ことと|のと(?!き|ころ)', reason)
                or not _fits_choice(reason, quote, plain)):
            return False
        items[index] = _ActiveReason(reason, literal, clause or literal)
        stems = {_reason_subject(item.reason) for item in items.values()}
        return len(stems) == len(items)

    if joined:
        # The causal ending belongs to both clauses. Only use the literal
        # reason itself if one is later removed, never add a new ending.
        if (joined['target'], joined['action']) != (target, plain):
            return None
        rest = text[joined.start('reason'):]
        while part := _CONTINUING.match(rest):
            if len(items) >= 3 or not put(len(items), part['reason'], part['reason'], part[0]):
                return None
            rest = rest[part.end():].lstrip()
        end = re.match(_REASON_CLAUSE, rest)
        if not end or not put(len(items), end['reason'], end['reason'], end[0]):
            return None
        indices = {2: _TWO_INDICES, 3: _THREE_INDICES, 4: _FOUR_INDICES}[len(items)]
        rest = rest[end.end():].lstrip()
    elif header:
        if (header['target'], header['action']) != (target, plain):
            return None
        if re.fullmatch(_THREE, header['count']):
            indices = _THREE_INDICES
        elif re.fullmatch(_FOUR, header['count']):
            indices = _FOUR_INDICES
        rest = text[header.end():]
    else:
        # 「…からです。もう一つは…」 supplies the first reason itself.
        first = _decision(text)
        if (not first or first['revision'] or (first['target'], _PLAIN[first['action']]) != (target, plain)
                or not first['sentence'].endswith('。')):
            return None
        resolved = _single_reason(choice, first['sentence'])
        rest = text[first.end():].lstrip()
        if resolved and resolved[1] in first['sentence']:
            items[0] = _ActiveReason(resolved[1], first['sentence'], first['sentence'])
        elif not resolved and (old := _superseded_assignment(first['sentence'], rest, plain)):
            items[0] = old
        else:
            return None
        if re.match(rf'(?:{_REVISION})?\s*「', rest) and _QUOTED_EDIT.search(rest):
            indices = indices[:1]
    for expected in indices[len(items):]:
        item = _INDEXED.match(rest)
        if not item or not re.fullmatch(expected + r'(?:の理由)?', item['index']):
            return None
        reason = re.sub(rf'^{_SELF}[はが]', '', item['reason'])
        if not put(len(items), reason, item['literal']):
            return None
        rest = rest[item.end():].lstrip()
    if not rest:
        return (action, tuple(item.reason for item in items.values())), text

    def position(ordinal, old):
        if old:
            matched = [i for i, item in items.items() if item.matches_quote(old)]
            return matched[0] if len(matched) == 1 else None
        return next((i for i, label in enumerate(indices)
                     if re.fullmatch(label + r'(?:の理由)?', ordinal)), None)

    # Keep each ordinal's own literal history within this note. "One step
    # back" is not necessarily the initial wording. No earlier record or
    # other speaker may supply a missing reason.
    history = {i: [] for i in items}
    last = None
    while rest:
        # Resolve all references against the same active reasons before
        # removing any. After a deletion only exact quotes are unambiguous
        # in a group, since the surviving reasons may have been renumbered.
        if group := _GROUP_DROP.fullmatch(rest):
            positions = set()
            for reference in re.findall(_GROUP_ITEM, group['positions']):
                cited = re.match(_CITED_REASON, reference)
                if not cited and len(items) != len(indices):
                    return None
                index = position(reference, cited and cited['old'])
                if index not in items or index in positions:
                    return None
                positions.add(index)
            if len(positions) == len(items):
                return None, group[0]
            for index in positions:
                del items[index]
            break
        drop = _DROP_REASON.match(rest)
        undo = _UNDO_REASON.match(rest)
        restore = _RESTORE_REASON.match(rest)
        change = _QUOTED_CHANGE.match(rest)
        # Try a complete replacement before processing its first
        # sentence as a withdrawal of an otherwise valid reason.
        replacement = _REPLACE_REASON.match(rest)
        dispute = None if replacement else _CITED_DISPUTE.match(rest)
        edit = drop or undo or restore or change or replacement or dispute
        if not edit:
            return None
        rest = rest[edit.end():].lstrip()
        if drop and (drop['all'] or drop['both'] or drop['three'] or drop['four']):
            if rest or any(drop[key] and len(items) != n for n, key in enumerate(('both', 'three', 'four'), 2)):
                return None
            return None, drop[0]
        if dispute:
            index = position(None, dispute['old'])
            if dispute['literal']:
                change = dispute
            else:
                drop = dispute
        elif undo and not undo['index']:
            index = last
        else:
            index = position(edit['index'], edit.groupdict().get('old'))
        if undo or restore:
            if not history.get(index):
                return None
            if undo:
                if bool(undo['drop']) != (index not in items):
                    return None
                # "二つ目の訂正" may count corrections, not reasons.
                # With several possible edits require an explicit 理由.
                if undo['index'] and not undo['index'].endswith('理由'):
                    removed = len(history) - len(items)
                    candidates = removed if undo['drop'] else sum(map(len, history.values())) - removed
                    if candidates > 1:
                        return None
            if restore and restore['original']:
                previous = history[index][0]
                history[index].clear()
            else:
                previous = history[index].pop()
            if not put(index, *previous):
                return None
            last = None
            continue
        if index not in items:
            return None
        last = index
        history[index].append(items[index])
        if drop:
            del items[index]
            if not items:
                return None if rest else (None, drop[0])
        else:
            reason = re.sub(r'から(?:です|だ|なんです)?。?$', '', change['literal']) if change else edit['reason']
            if not put(index, re.sub(rf'^{_SELF}[はが]', '', reason), edit['literal']):
                return None
    reasons, excerpts, _ = zip(*(items[i] for i in sorted(items)))
    # Each line is a literal excerpt. Keep one record/revision guard
    # for the whole explanation, including non-adjacent surviving clauses.
    return (action, reasons[0] if len(reasons) == 1 else reasons), '\n'.join(excerpts)


def _different_speakers(choice, text):
    personal = None
    for block in _SPEAKER_BOUNDARY.split(text):
        if re.match(rf'{_SELF}が', block):
            if personal is not None:
                return None
            personal = block
        else:
            other = _SPOKEN_CHOICE.fullmatch(block)
            if not other or other['target'] != choice[0] or not _personal_reason(other['reason']):
                return None
    if personal is None:
        return None
    if _NUMBERED.search(personal) or _JOINED_HEAD.match(personal) or _QUOTED_EDIT.search(personal):
        return _listed_reasons(choice, personal)
    if not _SPOKEN_CHOICE.fullmatch(personal):
        return None
    value = _single_reason(choice, personal)
    return (value, personal) if value else None


# A withdrawal can refer to the preceding explanation without naming
# the decision again. Route uncertain forms away from verbatim reuse.
_BARE_START = r'(?:[。！？!?]|\n)\s*(?:(?:これ|それ|今の説明|この理由|今の理由|以上)[をは]?)?[、 ]?'
_BARE_EDIT = re.compile(_BARE_START + r'(?:取り消|取消|撤回|取り下げ)')
_BARE_WITHDRAWAL = re.compile(
    _BARE_START + r'(?:取り消し|取消し|撤回し|取り下げ)(?:ます|た|ました|てください)。?$')


# A person can reject a quoted explanation without first writing it
# themselves. Bind this shorter form only to an unqualified reply. It
# cannot establish a new condition for a comparison on the map.
_REPLY_VERB = r'引き受けた|引き受けました|断った|断りました'
_OPEN_REPLY_EDIT = re.compile(
    rf'^(?:(?:さっき|先ほど|前)の|(?:{_REPLY_VERB})理由は、?)?「[^」]{{1,120}}」'
    r'[^。！？]{0,20}(?:違|訂正|誤り|間違|ではな|じゃな|ではあり|撤回|取り消)')
_ONE_REPLY = re.compile(
    rf'(?:{_SELF}[はが]、?)?(?P<task>[一-龠々ァ-ヺーぁ-ん]{{1,32}})を(?P<verb>{_REPLY_VERB})。?')
_REVISION_REPLY = re.compile(
    rf'(?:(?:さっき|先ほど|前)の|(?P<head>{_REPLY_VERB})理由は、?)?{_CITED_REASON}'
    rf'(?:(?:では|じゃ)なく(?:て)?、?|'
    rf'(?:(?P<contrast>というの|ん)?(?:{_CITED_DENIAL}|は訂正します)よ?|と書いたけど、あれは違う)。\s*)'
    rf'(?:正しくは|正確には|実際は)?、?(?P<literal>(?:{_SELF}が(?P<decision>{_REPLY_VERB})のは、?)?'
    rf'(?P<writer>{_SELF}は、?)?(?P<cause>[一-龠々ァ-ヺーぁ-ん]{{2,48}}?)'
    rf'(?:から(?:(?P<verb>{_REPLY_VERB})|です|だ|なんです)?|(?P<spoken>んです|んだ))。?)')
_REJECTED = re.compile(rf'(?P<form>[一-龠々ァ-ヺーぁ-ん]{{2,50}}?)(?:から(?P<verb>{_REPLY_VERB})?)?')


# A denied explanation may be a previously assumed lack of time, a
# dislike, etc. Recognizing it never licenses it as a positive reason.
_OLD_REASON = re.compile(
    r'時間が余っていた|忙しかった|暇だった|時間が足りなかった|断りづらかった|'
    r'[一-龠々ァ-ヺー]{1,10}[がにを][一-龠々ぁ-ん]{1,8}のが(?:嫌|苦手)だった|'
    r'(?:[一-龠々ァ-ヺー]{1,10}[にをと])?[一-龠々]{1,8}(?:[うくぐすつぬぶむる]|[きけえめ]る|する)'
    r'のが(?:嫌|苦手|好き)(?:だ(?:った)?)?|'
    r'[一-龠々ァ-ヺー]{1,12}に(?:詳しい|慣れている)|(?:仕事|趣味|本業)で[一-龠々]{1,8}[いしっ]?てい?る')
_DENIED_ASSESSMENT = re.compile(
    r'[一-龠々ァ-ヺー]{1,12}[いきしりみ]?が(?:得意|不得意|苦手|嫌|好き|嫌い)だ(?:った)?')
# Read cost, difficulty or availability only as a rejected premise
# ending in から. It must never become evidence of the user's situation.
_DENIED_CONDITION = re.compile(
    r'[一-龠々ァ-ヺー]{1,12}が(?:(?:無料|有料|必要|不要|大変|簡単|困難)だ(?:った)?|'
    r'(?:安|高|少な|多|難し|忙し|足りな|な)(?:い|かった)|ある)')
_OLD_PREFERENCE = re.compile(r'[一-龠々ァ-ヺーぁ-ん]{1,12}が(?:好き|苦手|嫌い)だ')
_NEARBY = re.compile(rf'{_OTHER_PERSON}の(?:そば|隣|近く)にい(?:たかった|たくなかった)')
_REPLY_CONFLICT = re.compile(
    r'依頼|引き受け|断っ|断りま|誰か|代わり|と聞|取り消|撤回|のは|の理由|そう伝え|そのこと|そのため|'
    r'もし|仮に|別の件|代理|という|って(?:言|話|伝|聞)|頼まれ|とのこと|うそ|冗談|他人|代返')


# The ordinary context selector can otherwise reuse a whole objection,
# including the rejected premise, or a wish attributed to another speaker.
_REPORTED_WISH = re.compile(
    r'[「『][^！？\n]{1,120}た(?:かった|くなかった)[^」』]{0,12}[」』](?:って|と)(?:言|話|聞|伝|書)')
_UNRESOLVED_REPLY_WISH = re.compile(
    r'[^「」。！？]{1,54}(?:(?:から|わけ|ん)(?:では|じゃ)(?:なく|ない|ありません)|'
    r'から(?:という|っていう)のは(?:少し|ちょっと)?違|(?:という|っていう)より)[^！？]{1,96}た(?:かった|くなかった)')
_REASSIGNED_WISH = re.compile(
    rf'た(?:かった|くなかった)(?:の[はが](?:祖母|祖父|{_OTHER_PERSON})|ってこと(?:じゃ|では)|というのは違)')
_REPORTED_REPLY = re.compile(
    rf'(?:{_REPLY_VERB})のは{_OTHER_PERSON}(?:のほう|の方)?(?:です|だ)。')
# A short objection can be spoken without quoting Emlis. Require
# both the explicit contrast and a complete first-person explanation.
_DIRECT_WISH = re.compile(
    r'(?P<denied>[一-龠々ァ-ヺーぁ-ん]{2,42}?)(?:から|わけ)(?:では|じゃ)'
    r'(?:(?P<joined>なく(?:て)?、?)|(?:ない(?:です|んです)?|ありません)。\s*)'
    r'(?P<literal>(?P<reason>(?:(?P<actor>[一-龠々ァ-ヺー]{1,8})の[一-龠々ァ-ヺー]{1,8}(?:式|会|祭|大会)で、)?'
    r'(?P<purpose>[一-龠々ァ-ヺーぁ-ん]{3,48}た(?:かった|くなかった)))'
    r'(?P<ending>んです|んだ|から(?:です|だ)?)?。?)')
# A venue and the task together identify the choice. Do not compare
# just the last noun or remove the venue to get a later match.
_EVENT_NOUN = r'[一-龠々ァ-ヺー]{1,14}(?:[いきしりみ][一-龠々ァ-ヺー]{1,6})?[かけえせいり]{0,2}'
_EVENT_TASK = rf'{_EVENT_NOUN}(?:の{_EVENT_NOUN}){{0,3}}'
_EVENT_REPLY = re.compile(
    rf'(?P<task>(?:{_EVENT_TASK}で{_EVENT_TASK}を(?:手伝ってほしいと言われて、?)?|'
    rf'(?:{_OTHER_PERSON}(?:に|から)|{_EVENT_TASK}で)?{_EVENT_TASK}(?:の引っ越し)?を'
    rf'(?:(?:手伝って|預かって|見て|持ってきて)ほしいと)?頼まれて、?(?:今回は)?))(?P<verb>{_REPLY_VERB})。?')


def opens_reply_edit(record, text):
    """Route even an unresolved objection away from literal reuse."""
    note = text.strip()
    return bool((_OPEN_REPLY_EDIT.match(note) or _REPORTED_WISH.search(note)
                 or _UNRESOLVED_REPLY_WISH.match(note) or _REPORTED_REPLY.match(note)
                 or _REASSIGNED_WISH.search(note))
                and any(re.search(rf'{_REPLY_VERB}|依頼を受け(?:た|ました)', record.get(key) or '')
                        for key in ('memo', 'memo_action')))


def _sole_reply(record):
    fields = [str(record.get(k) or '').strip() for k in ('memo', 'memo_action')]
    present = [f for f in fields if f]
    if len(present) != 1 or not source_context_allows_finite_hints(*present):
        return None
    match = _ONE_REPLY.fullmatch(present[0])
    if not match:
        return None
    task = match['task']
    if (re.search(r'代理|代わり|本人|以外|代行|代返|別人|二人|委任|代筆|代読|別件', task)
            or not re.fullmatch(r'[一-龠々ァ-ヺー]+(?:[のいりしけみかせえつづてびわ]{1,4}[一-龠々ァ-ヺー]+)*[いえけしりせ]?(?:に行くの)?', task)):
        return None
    return task, _PLAIN[match['verb']]


def reported_wish_speaker(record, text):
    # Do not project someone else's quote into a later observation.
    # A direct attribution is enough to acknowledge who said it now,
    # without inferring that this was the writer's intention.
    fields = [(record.get(k) or '').strip() for k in ('memo', 'memo_action')]
    # Only identify the speaker, so we don't need to interpret the
    # task name. Still require a single recorded answer.
    if sum(bool(f) for f in fields) != 1 or not _ONE_REPLY.fullmatch(''.join(fields)):
        return None
    speaker = r'(?P<speaker>母|父|息子|娘|姉|妹|兄|弟)'
    quote = r'「(?P<words>(?P<wish>[^。！？「」『』]{3,48}た(?:かった|くなかった))(?:から|んです)?)」'
    said = r'(?:って|と)(?:言って|話して)(?:い?た|いました)'
    note = text.strip()
    match = (re.fullmatch(quote + said + r'のは' + speaker + r'です。?', note)
             or re.fullmatch(speaker + r'[はが]' + quote + said + r'。?(?:私の理由とは違います。?)?', note))
    if not match or not (_SCENE_WISH.fullmatch(match['wish']) or _MADE_OBJECT.fullmatch(match['wish'])):
        return None
    if (not _personal_reason(match['wish'], allow_scene=True)
            or not build_emlis_safety_triage_decision(current_input=note).normal_observation_allowed):
        return None
    return match['speaker'], match['words']


def other_person_wish(record, text):
    # An explicit third-person contrast is not quoted speech. It
    # needs the same subject in the entry and in the correction.
    note = text.strip()
    match = re.fullmatch(
        r'(?P<actor>母|父|息子|娘|姉|妹|兄|弟)は(?P<denied>[ぁ-んァ-ヺー一-龠々]{2,40}た(?:かった|くなかった))'
        r'ん(?:じゃ|では)なく(?:て)?、(?P<wish>[ぁ-んァ-ヺー一-龠々]{3,48}た(?:かった|くなかった))んです。?', note)
    if not match or not _SCENE_WISH.fullmatch(match['wish']):
        return None
    fields = [(record.get(k) or '').strip() for k in ('memo', 'memo_action')]
    if sum(bool(f) for f in fields) != 1:
        return None
    actor = match['actor']
    body = ''.join(fields)
    if (not re.fullmatch(rf'{actor}が{_EVENT_TASK}を(?:{_REPLY_VERB})。?', body)
            or not source_context_allows_finite_hints(body) or re.search('代わり|代理|代行|代筆|撤回', body)
            or not _personal_reason(match['denied']) or not _personal_reason(match['wish'], allow_scene=True)
            or match['denied'] in match['wish'] or _REPLY_CONFLICT.search(note)
            or not build_emlis_safety_triage_decision(current_input=note).normal_observation_allowed):
        return None
    return actor, match['wish']


def reported_reply_owner(record, text):
    # A new subject may be the only part of a reported explanation
    # the writer explicitly confirms. Keep the hearsay out of the reply.
    match = re.fullmatch(
        rf'(?P<verb>{_REPLY_VERB})のは(?P<actor>姉|妹|兄|弟)(?:のほう|の方)?です。'
        r'(?P=actor)は[^。「」！？]{2,56}たかったそうです。', text.strip())
    if not match or re.search('取り消|訂正|違い|ではなく|代わり|代理|撤回', text):
        return None
    if not any(re.search(re.escape(match['actor']) + r'も頼まれた', record.get(k) or '')
               for k in ('memo', 'memo_action')):
        return None
    return _PLAIN[match['verb']], match['actor']


def _revision_reply(record):
    if reply := _sole_reply(record):
        return reply[0] + 'を', reply[1]
    fields = [(record.get(k) or '').strip() for k in ('memo', 'memo_action')]
    if sum(bool(f) for f in fields) != 1 or not (event := _EVENT_REPLY.fullmatch(''.join(fields))):
        return None
    # A passive request belongs to the original task, not to the reply
    # or its new reason. No other speech marker can be omitted.
    task = event['task']
    content = task.replace('手伝ってほしいと言われて', '')
    if (not source_context_allows_finite_hints(content)
            or re.search(r'代理|代わり|本人|以外|代行|代返|別人|二人|委任|代筆|代読|別件|伝言|返信|返事|撤回', task)):
        return None
    return task, _PLAIN[event['verb']]


_ATTEND = re.compile(
    rf'{_EVENT_TASK}を(?:一斉に|一緒に)?[一-龠々]{{1,8}}[うくぐすつぬぶむる]'
    r'(?:瞬間|場面)に立ち会いたかった')


def _direct_wish(key, text):
    wish = _DIRECT_WISH.fullmatch(text)
    # 暇だからではなく、…したかった ties the wish to the
    # objection even without んです. A separate plain sentence does not.
    if not wish or (not wish['ending'] and not wish['joined']):
        return None
    task, verb = key
    rejected, reason, purpose = wish['denied'], wish['reason'], wish['purpose']
    # A named occasion must have the same subject as the action
    # witnessed. Do not silently drop it from the accepted quotation.
    scene = _SCENE_WISH.fullmatch(purpose) or _MADE_OBJECT.fullmatch(purpose)
    if wish['actor'] and (not scene or not purpose.startswith(wish['actor'] + 'が')
                          or not source_context_allows_finite_hints(reason)):
        return None
    if not (scene or _ATTEND.fullmatch(purpose)):
        return None
    # Bare claims of skill, availability or having been asked can
    # plausibly describe another task. Only bind these to an acceptance.
    # A refusal must explicitly reject a competing personal intention.
    if verb == '断った':
        if not (_PURPOSE.fullmatch(rejected) and _personal_reason(rejected)):
            return None
    elif not (rejected == '頼まれた' or _OLD_REASON.fullmatch(rejected)
              or _DENIED_ASSESSMENT.fullmatch(rejected) or _DENIED_CONDITION.fullmatch(rejected)):
        return None
    if (_OTHER_ACTOR.search(rejected) or re.search(_OTHER_PERSON + 'の', rejected)
            or (rejected != '頼まれた' and _REPLY_CONFLICT.search(rejected))
            or rejected in reason or purpose in rejected or not _fits_choice(purpose, task + verb, verb)
            or not build_emlis_safety_triage_decision(current_input=text).normal_observation_allowed):
        return None
    return task + verb, reason, wish['literal']


# In a two-sentence entry, a request and the reply must name the
# same task. Include the requester and qualifiers when matching a later
# entry, even though only the short answer belongs in the response.
_REQUEST_REPLY = re.compile(
    rf'(?:{_OTHER_PERSON}|[一-龠々ァ-ヺー]{{1,8}}さん)(?:から|に)'
    rf'(?:{_EVENT_TASK}の)?(?P<task>{_EVENT_TASK}し?)を頼まれた。'
    rf'(?P<answer>(?P=task)を(?:{_REPLY_VERB}))。?')
_CORRECTED_GOAL = re.compile(
    r'(?P<old>[ぁ-んァ-ヺー一-龠々]{1,30}た(?:かった|くなかった))から(?:じゃ|では)'
    r'(?:ない(?:です|んです)?。\s*|なく(?:て)?、?)'
    r'(?P<literal>(?P<why>[ぁ-んァ-ヺー一-龠々]{2,42}た(?:かった|くなかった))から(?:です|だ)?。?)')
_CARE_WISH = re.compile(
    r'(?:怖かった|心配だった|不安だった|気が進まなかった|忙しかった)からというのは(?:少し|ちょっと)?違います。'
    r'(?P<literal>(?P<why>(?:(?:飼っている|迎えたばかりの|うちの)?(?:犬|猫|子犬|子猫)|娘|息子|子ども)が'
    r'(?:(?:新しい)?(?:家|環境|学校|幼稚園|保育園)に慣れる|眠る|寝る|落ち着く|元気になる)まで、?'
    r'(?:(?:朝|夜|今夜|今日|夕方)は)?(?:そば|近く|隣)にいて(?:あげ|やり)?たかった)(?:んです|からです)。?)')


# A mixed account can end in a separate first-person clarification.
# Never pass the introductory attribution or rejected claim downstream.
_SEPARATED_WISH = re.compile(
    r'(?:(?P<refused>[一-龠々ァ-ヺー]{1,12}が(?:苦手|嫌い)なわけ(?:じゃ|では)ないです)'
    r'|(?P<accepted>[一-龠々ァ-ヺー]{1,12}を(?:褒め|ほめ|認め)られたから(?:という|っていう)のは違いますね?)'
    rf'|(?P<other>[ぁ-んァ-ヺー一-龠々]{{2,32}}た(?:かった|くなかった))のは(?:祖母|祖父|{_OTHER_PERSON})です)。'
    r'(?P<literal>(?P<self>私は)?(?P<when>(?:その日|当日)は?、?)?'
    r'(?P<goal>[ぁ-んァ-ヺー一-龠々]{2,44}た(?:かった|くなかった))んです。?)')
_COMPANION = re.compile(
    rf'{_OTHER_PERSON}と(?:二人で|一緒に)?[一-龠々ァ-ヺー]{{1,12}}を(?:歩き|散歩し|見|回り)たかった')
_WATCH_EVENT = re.compile(
    rf'{_OTHER_PERSON}の[一-龠々ァ-ヺー]{{1,12}}を(?:最後まで|最初から)?(?:見|聞き|聴き|見届け)たかった')


def _separated_goal(key, note):
    match = _SEPARATED_WISH.fullmatch(note)
    if not match:
        return None
    task, verb = key
    goal = match['goal']
    if match['other']:
        if (not match['self'] or not _personal_reason(match['other'])
                or not _WATCH_EVENT.fullmatch(goal) or match['other'] in goal):
            return None
    elif match['refused']:
        if verb != '断った' or not _COMPANION.fullmatch(goal):
            return None
    elif verb != '引き受けた' or not _SCENE_WISH.fullmatch(goal):
        return None
    if (not source_context_allows_finite_hints(goal) or _REPLY_CONFLICT.search(goal)
            or _UNCLEAR.search(goal) or not build_emlis_safety_triage_decision(current_input=note).normal_observation_allowed):
        return None
    return task + verb, (match['when'] or '') + goal, match['literal']


def _named_goal(record, text, current):
    def source(r):
        return tuple((r.get(k) or '').strip() for k in ('memo', 'memo_action'))
    entries = source(record)
    if current is not None and entries != source(current):
        return None
    if not (pair := _REQUEST_REPLY.fullmatch(''.join(entries))):
        return None
    if all(entries) and entries[1].removesuffix('。') != pair['answer']:
        return None
    prefix = pair['answer'] + 'のは'
    if not text.startswith(prefix) or re.search(r'代理|代わり|代行|代返|代筆|代読|別件|本人|撤回|伝言|冗談', pair[0]):
        return None
    goal = _CORRECTED_GOAL.fullmatch(text[len(prefix):].removeprefix('、'))
    if not goal or not source_context_allows_finite_hints(pair[0]):
        return None
    old, why = goal['old'], goal['why']
    if (old in why or why in old or not _personal_reason(old)
            or not _personal_reason(why, allow_scene=True)
            or any(_REPLY_CONFLICT.search(part) for part in (old, why))
            or not build_emlis_safety_triage_decision(current_input=text).normal_observation_allowed):
        return None
    return pair['answer'], why, goal['literal']


def quoted_reply_revision(record, text, *, current=None):
    """Return (reply, personal reason, exact replacement) for one event."""
    if named := _named_goal(record, text.strip(), current):
        return named
    key = _revision_reply(record)
    if not key or (current is not None and _revision_reply(current) != key):
        return None
    if separate := _separated_goal(key, text.strip()):
        return separate
    if key[1] == '断った' and (care := _CARE_WISH.fullmatch(text.strip())):
        if (source_context_allows_finite_hints(care['why'])
                and build_emlis_safety_triage_decision(current_input=text).normal_observation_allowed):
            return ''.join(key), care['why'], care['literal']
        return None
    claim = _REVISION_REPLY.fullmatch(text.strip())
    if not claim:
        return _direct_wish(key, text.strip())
    task, verb = key
    old = _REJECTED.fullmatch(claim['old'].removesuffix('。'))
    if not old or any(v and _PLAIN[v] != verb for v in
                      (old['verb'], claim['head'], claim['decision'], claim['verb'])):
        return None
    rejected, reason = old['form'], claim['cause']
    # Keep first-person wording in the user's evidence, not in the
    # voice of Emlis. The inner subject must still be present in both.
    scene = _SCENE_WISH.fullmatch(reason) or _MADE_OBJECT.fullmatch(reason)
    if claim['writer'] and (claim['decision'] or not scene):
        return None
    # 「〜だったんじゃない。〜したかったんです」 pairs an
    # explicit rejection with an explanatory wish. An unmarked second
    # sentence or an assessment about another person is insufficient.
    personal_scene = scene and not _OTHER_ACTOR.search(rejected)
    explicit_cause = claim['old'].rstrip('。').endswith('から')
    assessment = personal_scene and _DENIED_ASSESSMENT.fullmatch(rejected)
    condition = personal_scene and explicit_cause and _DENIED_CONDITION.fullmatch(rejected)
    if ((claim['spoken'] and not old['verb'] and not explicit_cause
         and not (assessment and claim['contrast'] == 'ん'))
            or reason in rejected or rejected in reason
            or any(_REPLY_CONFLICT.search(part) for part in (rejected, reason))
            or re.search(_OTHER_PERSON + 'の', rejected)
            or (re.search(_OTHER_PERSON + 'の', reason) and not _NEARBY.fullmatch(reason))
            or not (assessment or condition or _personal_reason(rejected) or _OLD_REASON.fullmatch(rejected)
                    or (claim['decision'] and _OLD_PREFERENCE.fullmatch(rejected)))
            or not _fits_choice(reason, task + verb, verb)
            or not build_emlis_safety_triage_decision(current_input=text).normal_observation_allowed):
        return None
    return task + verb, reason, claim['literal']


def needs_choice_scope(text):
    named = _NAMED_CHOICE.findall(text)
    return bool(_MAY_WITHDRAW.search(text) or _BARE_EDIT.search(text) or named and (
        len(named) > 1 or text.count('のは') >= 2 or _RETRACTION.search(text)
        or _NUMBERED.search(text) or _QUOTED_EDIT.search(text) or _NAMED_OTHER.search(text)
        or _JOINED_HEAD.match(text.strip())))


def _decision(text):
    return (_STATEMENT.match(text) or _REASON_FIRST.match(text)
            or _CHOICE_PAIR.match(text) or _REASON_PAIR.match(text))


def different_named_choice(original, explanation):
    """Do not transfer an explicit reason for a different object or opposite action."""
    from emlis_watashi_map_context import _current_choice

    named = _decision(explanation.strip())
    # A later edit may itself name a different reply. Compare the whole
    # task (e.g. 公園の清掃), even when it has no map comparison.
    # A matching task alone is never evidence for a reason.
    if not named:
        head = re.split('のは|理由は', explanation.strip(), maxsplit=1)
        if len(head) != 2 or not (reply := _sole_reply({'memo': head[0]})):
            return False
        key = reply
    else:
        key = named['target'], _PLAIN[named['action']]
    if choice := _current_choice(original):
        return key != (choice[0], choice[3])
    # A bare action does not establish a map comparison, but it can still
    # rule out a different decision. Use it only as negative evidence.
    if reply := _sole_reply(original):
        return key != reply
    # A venue or a longer request may precede the answer. If the note
    # names a task, require the whole object and the same answer in the
    # record. An omitted object or the tail of 給水所の当番 cannot verify
    # a reason newly attached to 当番.
    if key[1] in ('断った', '引き受けた'):
        fields = [(original.get(k) or '').strip() for k in ('memo', 'memo_action')]
        # A writer's topic (「受付は私が断った」) may precede a
        # relative's separate experience. Do not reuse the new subject.
        topics = [(m['task'], _PLAIN[m['verb']]) for field in fields for m in re.finditer(
            rf'(?:^|。)(?P<task>{_EVENT_TASK})は{_SELF}が(?P<verb>{_REPLY_VERB})(?=。|$)', field)]
        if topics:
            return topics != [key]
        if any(re.search(rf'(?:{_REPLY_VERB})。?$', field) for field in fields):
            target, answer = key
            same = re.compile(rf'(?:^|[。で、]|{_SELF}[はが]){re.escape(target)}を'
                              rf'(?:{answer}|{_ACTIONS[answer]})。?$')
            return not any(same.search(field) for field in fields)
    return any(key != (action['target'], _PLAIN[action['action']])
               for field in ('memo', 'memo_action')
               if (action := _STANDALONE_CHOICE.fullmatch((original.get(field) or '').strip())))


def read_choice_reason(choice, explanation):
    """Return (reason, literal words), (None, explicit withdrawal), or no reading."""
    if not needs_choice_scope(explanation):
        value = _single_reason(choice, explanation)
        return (value, explanation) if value else None
    if not build_emlis_safety_triage_decision(current_input=explanation).normal_observation_allowed:
        return None
    text = explanation.strip()
    if _BARE_EDIT.search(text):
        edit = _BARE_WITHDRAWAL.search(text)
        if not edit or _NAMED_OTHER.search(text) or _NUMBERED.search(text):
            return None
        claim = text[:edit.start()].strip()
        if _JOINED_HEAD.match(claim) or _RETRACTION.search(claim) or not _single_reason(choice, claim):
            return None
        return None, edit[0].lstrip('。！？!?').strip()
    if _NAMED_OTHER.search(text):
        return _different_speakers(choice, text)
    if _NUMBERED.search(text) or _JOINED_HEAD.match(text) or _QUOTED_EDIT.search(text):
        return _listed_reasons(choice, text)
    # After a single named choice the correction may omit the action.
    # Pass on the author's exact replacement clause only if the full note
    # links it to that choice. Never stitch together a new quotation.
    if (not _MAY_WITHDRAW.search(text) and len(_NAMED_CHOICE.findall(text)) == 1
            and (revision := _RETRACTION.search(text))
            and not _NAMED_REPLACEMENT.match(text[revision.start() + 1:].lstrip())):
        value = _single_reason(choice, text)
        if not value or not _NAMED_CHOICE.search(text[:revision.start()]):
            return None
        return value, text[revision.end():].strip()
    seen = {}
    while text:
        # Withdrawing the explanation does not undo the choice. Keep the
        # original verb as a constraint, never the superseded motive. A
        # subsequent correction must restate both object and action.
        withdrawn = _WITHDRAWAL.match(text)
        if withdrawn:
            target = withdrawn['target']
            if target in seen:
                action, value, _ = seen[target]
                if not value:
                    return None
            elif not seen and target == choice[0] and withdrawn.end() == len(text):
                action = choice[3]
            else:
                return None
            if withdrawn['action'] and withdrawn['action'] != action:
                return None
            seen[target] = action, None, withdrawn[0]
            text = text[withdrawn.end():].lstrip()
            continue
        # A short correction may name the object without repeating the
        # verb. Only a prior, validated statement can supply that verb.
        # Keep the exact correction in the next observation, never the
        # superseded sentence or a reconstructed quotation.
        short = _NAMED_REPLACEMENT.match(text)
        if short:
            target, reason = short['target'], short['reason']
            if target not in seen or not seen[target][1] or _CHANGE_OF_SCENE.search(reason):
                return None
            action, (decision, _), _ = seen[target]
            quote = choice[1] if target == choice[0] else ''
            if not _fits_choice(reason, quote, action):
                return None
            seen[target] = action, (decision, reason), short['sentence']
            text = text[short.end():].lstrip()
            continue
        match = _decision(text)
        if not match:
            return None
        target, action, sentence = match['target'], _PLAIN[match['action']], match['sentence']
        if target in seen:
            if not match['revision'] or seen[target][0] != action:
                return None
        elif match['revision'] or any(target in obj or obj in target for obj in seen):
            return None
        if target == choice[0] and action != choice[3]:
            return None
        source = choice if target == choice[0] else (target, '', None, action, _ACTIONS[action])
        value = _single_reason(source, sentence)
        if not value or 'のは' in value[1] or 'いや、' in value[1]:
            return None
        seen[target] = action, value, sentence
        text = text[match.end():].lstrip()
    if choice[0] in seen:
        return seen[choice[0]][1:]
    return None


def _reason(choice, explanation):
    reading = read_choice_reason(choice, explanation)
    return reading[0] if reading else None
