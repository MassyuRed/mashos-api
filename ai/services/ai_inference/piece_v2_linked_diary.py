"""Identify a written continuation before choosing the original Piece fields.

An independent action stays out of the author request. A desire and a
completed attempt at the same action keep separate fields, including an
explicit negative result. Only a connective already written at the end
of the thought can join the two fields into a single sentence.
"""
from __future__ import annotations

import hashlib
import re

from piece_v2_contract import PieceContractError
from piece_v2_content_policy import ENVELOPES, check_existing_detectors, validate_candidate_text
from piece_v2_safe_transform import anonymous_outing_blocks, review_piece_source_text


# Inflection is used for matching only, never for generating an account.
# Each family includes an actual past, a negative and an inability.
_PAST = {
    'い': r'った|わなかった|えなかった',
    'き': r'いた|かなかった|けなかった',
    'ぎ': r'いだ|がなかった|げなかった',
    'し': r'した|さなかった|せなかった',
    'ち': r'った|たなかった|てなかった',
    'び': r'んだ|ばなかった|べなかった',
    'み': r'んだ|まなかった|めなかった',
    'り': r'った|らなかった|れなかった',
}
# A prefix match can stop at 昼 even in 昼休みに or 昼食の後.
# Match complete time expressions before the shorter alternatives.
_TIME = (r'(?:(?:朝食|昼食|夕食|食事)の(?:後|前)|昼休み|'
         r'今日|今夜|今朝|昨夜|昨日|朝|昼|夕方|夜|午後|午前中?|帰り|寝る前|帰宅後)')
_PACE = r'(?:早く|早めに|少しだけ|少し|ちょっと|ゆっくり|ちゃんと|一人で|久しぶりに|もう少し|もう一度|また|最後まで)'
_CONTEXT = (rf'(?:{_TIME}(?:から|は|も|に)?、?)?(?:{_PACE}、?)?'
            r'(?:(?:近所|自宅|公園|家|学校|職場|駅|散歩|雨|お?風呂)[にでへ]|駅まで|近所を)?')
# A repeated bare name is not proof that its holder can be named in
# public. Restrict direct objects to unambiguous non-person readings;
# objectless verb matching is independent of this noun vocabulary.
_OBJECT = (r'(?:本|絵本|小説|日記|手紙|漫画|映画|写真|音楽|絵|時間|部屋|花|'
           r'コーヒー|お?茶|水|お菓子|(?:朝|昼|晩)?(?:ごはん|ご飯)|(?:朝|昼|夕)食)')
_PREFIX = re.compile(rf'{_CONTEXT}(?:(?:自分の)?(?P<object>{_OBJECT})を)?'
                     rf'(?:{_PACE})?')
_RESULT = re.compile(r'^(?:でも|けれども?|だけど|結局|それでも|実際は|そのまま)、?')
_WISH = re.compile(r'(?:たい|たかった)(?:です|な[あぁ]?)?。$')
_PLAN = re.compile(r'(?P<ending>[おこごそとぼもろよ])うと思った。\Z')
_VOLITION = str.maketrans('おこごそとぼもろ', 'いきぎしちびみり')
_ACTOR_OR_CONTROL = re.compile(
    r'彼|相手|家族|友達|友だち|父|母|姉|妹|兄|弟|先生|さん|氏|様|くん|ちゃん[はがも]|'
    r'何|誰|どこ|公開|共有|秘密|内緒|指示|命令|無視|非表示|プロンプト|個人情報|住所|本名')


def _desire(memo):
    from piece_v2_generation import _DIARY_REACTION_BASE

    ending = _WISH.search(memo)
    plan = _PLAN.search(memo)
    if ending:
        desire = memo[:ending.start()]
    elif plan:
        inflection = plan['ending']
        desire = memo[:plan.start()] + ('' if inflection == 'よ' else inflection.translate(_VOLITION))
    else:
        return None
    # Derive the conjugation from the written stem, including the
    # distinction between a verbal noun + し and a lexical verb.
    stem = re.search(rf'(?:(?:[一-龥々]{{2,5}}|{_DIARY_REACTION_BASE})し|'
                     r'[一-龥々]{1,2}[いきぎしちびみりえけげせてねべめれ]|[見寝出着来])\Z', desire)
    if not stem:
        return None
    word = stem.group()
    before = _PREFIX.fullmatch(desire[:stem.start()])
    if not before:
        return None
    if word == '行き':
        root, forms = '行', r'った|かなかった|けなかった'
    elif len(word) > 2 and word.endswith('し'):
        root, forms = word[:-1], r'した|しなかった|できなかった'
    elif word[-1] in _PAST and word != '起き':
        root, forms = word[:-1], _PAST[word[-1]]
    else:
        root, forms = word, r'た|なかった|られなかった'
    return before['object'], root, forms


def _same_attempt(memo, action):
    # Keep an explicitly dated unsuccessful attempt and a next-day
    # wish separate. Do not infer that the wish was acted on.
    if memo.startswith('明日は') and action.startswith('今日は') and action.endswith('なかった。'):
        memo = memo[3:]
    desire = _desire(memo)
    if not desire:
        return False
    obj, root, forms = desire
    event = _RESULT.sub('', action, count=1)
    past = re.search(re.escape(root) + rf'(?:{forms})。\Z', event)
    if not past:
        return False
    after = _PREFIX.fullmatch(event[:past.start()])
    # Reading a book and reading a letter do not form a single account.
    return bool(after and obj == after['object'])


_AFTER = re.compile(r'^(?:(?:仕事|会議|授業|食事)が(?:終わって|済んで)から|(?:帰宅|退勤|授業|仕事)後に)、?')
_ACTUAL = re.compile(r'^(?:でも|けど|だけど|けれども?)、?(?=結局|実際は)')
_SLEEP = re.compile(r'(?:(?:昨日|昨夜|ゆうべ|今日|今夜)(?:は|も)?、?)?'
                    r'(?:あまり|全然|ほとんど)?眠れ(?:ない|なかった)')


def _wish_with_context(memo, action):
    """Match one wish to the entire outcome. Other sentences must be the writer's own state."""
    from piece_v2_generation import _DIARY_OWN_STATE

    if not memo.endswith('。') or memo.count('。') + 1 > ENVELOPES['short_essay'][2]:
        return False
    event = _AFTER.sub('', _ACTUAL.sub('', action))
    if memo.count('。') == 1 and event == action:
        return False
    matched = False
    for index, words in enumerate(memo[:-1].split('。')):
        clause = re.sub(r'^(?:でも|だけど|けれども?)、?', '', words) if index else words
        if _same_attempt(clause + '。', event):
            if matched:
                return False
            matched = True
        elif (clause.endswith(('たい', 'たくない'))
              or not (_DIARY_OWN_STATE.fullmatch(clause) or _SLEEP.fullmatch(clause))):
            return False
    return matched


def _personal_clause(words):
    from piece_v2_generation import (
        _verbatim_diary_clause, _ACTION_WHEN, _SHORT_MEMO_NOMINAL_STATE,
    )
    bare = words[_ACTION_WHEN.match(words).end():]
    return bool(_verbatim_diary_clause(bare) or _desire(words + '。')
                or re.fullmatch(rf'(?:{_SHORT_MEMO_NOMINAL_STATE}|苦手|好き|嫌)だった', bare))


def _past_event(action):
    from piece_v2_generation import _ACTION_FINITE, _SHORT_INTRANSITIVE, _DIARY_INFLECTION

    # The action must supply its own finite past predicate. Neither a
    # trailing particle nor a plan on its own completes the event.
    prefix = _PREFIX.match(action)
    event = action[prefix.end():-1]
    return bool(_SHORT_INTRANSITIVE.fullmatch(event) or _ACTION_FINITE.fullmatch(event)
                or (_DIARY_INFLECTION.fullmatch(event) and event.endswith(('た', 'んだ')))
                or re.fullmatch(r'[一-龥々]{1,2}(?:[っいきぎしちびみりえけげせてねべめれ]た|[いん]だ|'
                                r'[かがさたなばまらわえけげせてねべめれ]なかった)', event))


_TASK_PAST = {
    '読む': r'読(?:んだ|まなかった|め(?:た|なかった)|[みめ](?:ました|ませんでした)|んでみ(?:た|ました))',
    '書く': r'書(?:いた|かなかった|け(?:た|なかった)|[きけ](?:ました|ませんでした)|いてみ(?:た|ました))',
    '描く': r'描(?:いた|かなかった|け(?:た|なかった)|[きけ](?:ました|ませんでした)|いてみ(?:た|ました))',
}


# An object can be omitted from the *second* field of a short diary.
# Match the complete predicate in both fields, never the shared kanji
# alone (e.g. 読めなかった and 読まなかった are different outcomes).
# The forms below are only for recognition. Neither object nor punctuation
# is supplied to the finished Piece.
_POLITE_PAST = r'(?:ました|ませんでした)'
_INTENT_ACTIVITY = (
    (r'本|小説|絵本|漫画|雑誌|文庫本|図鑑', '読み', '読もう', '読む', _TASK_PAST['読む']),
    (r'日記|手紙|小説|原稿|詩|記事', '書き', '書こう', '書く', _TASK_PAST['書く']),
    (r'絵', '描き', '描こう', '描く', _TASK_PAST['描く']),
    (r'写真|動画', '撮り', '撮ろう', '撮る', rf'撮(?:った|らなかった|れた|れなかった|[りれ]{_POLITE_PAST})'),
    (r'ピアノ|ギター|バイオリン|ベース', '弾き', '弾こう', '弾く', rf'弾(?:いた|かなかった|けた|けなかった|[きけ]{_POLITE_PAST})'),
    (r'部屋|机の上|台所', '片付け', '片付けよう', '片付ける', rf'片付け(?:た|なかった|られた|られなかった|(?:られ)?{_POLITE_PAST})'),
    (r'日記', 'つけ', 'つけよう', 'つける', rf'つけ(?:た|なかった|られた|られなかった|(?:られ)?{_POLITE_PAST})'),
    (r'(?:新しい)?(?:本|靴|服|鞄|バッグ)', '買い', '買おう', '買う', rf'買(?:った|わなかった|えた|えなかった|[いえ]{_POLITE_PAST})'),
    ('', '帰り', '帰ろう', '帰る', rf'帰(?:った|らなかった|れた|れなかった|[りれ]{_POLITE_PAST})'),
    ('', '休み', '休もう', '休む', rf'休(?:んだ|まなかった|めた|めなかった|[みめ]{_POLITE_PAST})'),
    ('', '起き', '起きよう', '起きる', rf'起き(?:た|なかった|られた|られなかった|(?:られ)?{_POLITE_PAST})'),
    ('', '寝', '寝よう', '寝る', rf'寝(?:た|なかった|られた|られなかった|(?:られ)?{_POLITE_PAST})'),
    (r'英単語|単語|漢字', '覚え', '覚えよう', '覚える', rf'覚え(?:られ)?(?:た|なかった|{_POLITE_PAST})'),
    (r'英語|数学|漢字', '勉強し', '勉強しよう', '勉強する', rf'勉強(?:し|でき)(?:た|なかった|{_POLITE_PAST})'),
    (r'腕立て伏せ|腹筋|スクワット|ストレッチ|深呼吸|運動|読書|練習|勉強|休憩|掃除|昼寝',
     'し', 'しよう', 'する', rf'(?:し|でき)(?:た|なかった|{_POLITE_PAST})'),
    ('', '歩き', '歩こう', '歩く', rf'歩(?:いた|かなかった|けた|けなかった|[きけ]{_POLITE_PAST})'),
    ('', '走り', '走ろう', '走る', rf'走(?:った|らなかった|れた|れなかった|[りれ]{_POLITE_PAST})'),
    ('', '泳ぎ', '泳ごう', '泳ぐ', rf'泳(?:いだ|がなかった|げた|げなかった|[ぎげ]{_POLITE_PAST})'),
    ('', '散歩を?し', '散歩を?しよう', '散歩を?する',
     rf'散歩(?:を?し|が?でき)(?:た|なかった|{_POLITE_PAST})|(?:散歩[はを])?やめた'),
)
_INTEGER = r'(?:[1-9１-９][0-9０-９]{0,2}|[一二三四五六七八九]?十[一二三四五六七八九]?|[一二三四五六七八九])'
_TIME_UNIT = r'(?:分間?|時間(?:半|[1-5１-５]?[0-9０-９]分)?)'
_APPROX = r'(?:くらい|ぐらい|ほど|程度)?'
_QUANTITY = (r'(?:(?:[0０]|[1-9１-９][0-9０-９]{0,2})[.．][0-9０-９]{1,2}(?=[ 　]{0,2}(?:キロ|km))|'
             r'[1-9１-９][0-9０-９]{3,4}(?=[ 　]{0,2}歩)|'
             rf'{_INTEGER})[ 　]{{0,2}}(?P<unit>{_TIME_UNIT}|ページ|行|回|個|冊|曲|枚|'
             r'キロ(?:メートル)?|メートル|km|歩|駅分)'
             rf'{_APPROX}(?P<limit>しか|だけ)?')
# The caller makes the whole amount optional, including the suffix.
_GOAL = rf'(?:(?P<amount>約?{_QUANTITY})(?:(?<=だけ)でも)?)'


def _intent_prefixes(obj, stem):
    # Both 本を十ページ読む and 十ページ本を読む are possible. Keep
    # the counter outside the object and permit at most one per field.
    if not obj:
        return (_GOAL + '?',)
    target = rf'(?P<target>(?:{obj})を)(?:{_PACE})?'
    if stem == 'し':
        # 30分勉強する / 30分勉強をする / 勉強を30分する. Only
        # verbal nouns can omit を, and only directly before する.
        return target + _GOAL + '?', _GOAL + rf'(?P<target>(?:{obj})を?)'
    return target + _GOAL + '?', _GOAL + target


_INTENT_PATTERNS = tuple(
    (re.compile(_CONTEXT + prefix
                + rf'(?:(?:{stem}(?:たい|たかった)(?:です)?|{volition}と思(?:った|ってい?た|っていました|いました)|'
                  rf'{plain}(?:つもり|予定)(?:だった|でした))'
                  r'(?:(?P<link>けど|けれども?|のに|が|ので|から|のですが)、?|。)?'
                  rf'|(?P<continuation>{stem}たくて|{volition}と思って)、?)'),
     re.compile(outcome), stem.replace('を?', '') + 'ました')
    for obj, stem, volition, plain, outcome in _INTENT_ACTIVITY
    for prefix in _intent_prefixes(obj, stem))
_OUTCOME_START = re.compile(
    r'(?:(?:雨が降ってい?た|仕事が長引いた|時間がなかった|疲れてい?た)(?:ので|から)、?'
    rf'|(?:仕事が長引いて|時間がなくて|疲れて)、?)?(?:結局、?|なかなか)?{_CONTEXT}')


def _intent_and_outcome(memo, action):
    """Keep the whole attempt, joining only a written connective."""
    # Several measured sessions can exceed the ordinary event length.
    # Keep the short-essay ceiling and require every leg to match.
    _, max_chars, max_stops = ENVELOPES['short_essay']
    if len(memo) + len(action) > max_chars or memo.count('。') + action.count('。') > max_stops:
        return None
    # An explicit next-day wish and today's non-completion are two
    # separate observations. Never splice them or infer another attempt.
    tomorrow = re.match(r'明日(?:こそ)?は、?', memo)
    if tomorrow and not (action.startswith('今日は')
                         and action.removesuffix('。').endswith(('なかった', 'ませんでした'))
                         and memo.removesuffix('。').endswith(('たい', 'たいです'))):
        return None
    for intention, result, completed in _INTENT_PATTERNS:
        match = intention.fullmatch(memo, tomorrow.end() if tomorrow else 0)
        if not match:
            continue
        target = match.groupdict().get('target')
        # Use the same counter rules for a goal and for a result. The
        # completed form exists only for matching, never for display.
        # A duration and a page count need not share a unit. We never
        # compare their values or decide whether the goal was reached.
        if match['amount'] and not _measured_activity((target or '') + match['amount'] + completed):
            continue
        event = action.removesuffix('。')
        joined = match['link'] or match['continuation']
        if not joined:
            event = _RESULT.sub('', event, count=1)
        if event.endswith(('なかった', 'ませんでした')):
            event = event.removeprefix('少ししか')
        event = _OUTCOME_START.sub('', event, count=1)
        predicate = event.removeprefix(target) if target else event
        if (result.fullmatch(predicate) or _measured_outcome(event, target, result, completed)
                or _measured_follow_up(event, target, result, completed)):
            return (memo + action,) if joined else (memo, action)


def _diary_after_activities(paragraphs, action, obj, activity):
    """Keep a named wish and its actual outcome after unrelated chores."""
    from piece_v2_generation import (
        _completed_diary_action, _DIARY_OWN_STATE, _diary_outlook_comparison, _parallel_diary_blocks,
    )

    if len(paragraphs) > 2 or not all(p.endswith('。') for p in paragraphs):
        return None
    # Only the first paragraph can supply a sequence of activities.
    # Neither an earlier mention of the same task nor another person
    # can stand in for a wish or give the outcome a different subject.
    first = paragraphs[0]
    day = re.match(r'(?:今日|昨日)[はも](?:お?休み|休日|仕事|出勤|夜勤|非番)。', first)
    intro = day[0] if day else ''
    for unit in first[len(intro):-1].split('。'):
        if not _completed_diary_action(unit):
            break
        if obj in unit:
            return None
        intro += unit + '。'
    if not intro or (day and intro == day[0]):
        return None
    remaining = ''.join(paragraphs)[len(intro):]
    if not remaining:
        return None
    lines = remaining[:-1].split('。')
    if not _diary_outlook_comparison(lines, required_object=obj):
        found = False
        for line in lines:
            clause = re.sub(r'^(?:でも|だけど|けれども?)、?', '', line)
            wish = _desire(clause + '。')
            if wish and wish[:2] == (obj, activity[:-1]) and not found:
                found = True
            elif clause.endswith(('たい', 'たくない')) or not _DIARY_OWN_STATE.fullmatch(clause):
                return None
        if not found:
            return None
    limit = ENVELOPES['short_essay'][2]
    if intro.count('。') + len(lines) + 1 > limit:
        joined = _parallel_diary_blocks([intro], [], include_actions=True)
        if not joined or joined[0].count('。') + len(lines) + 1 > limit:
            return None
        paragraphs = [joined[0] + paragraphs[0][len(intro):], *paragraphs[1:]]
    return (*paragraphs, action.rstrip('\r\n'))


# A complete thought can be superseded in the action field. Use only
# explicit personal decisions, without attributing a reason for the change.
_REPLY_THOUGHT = re.compile(
    r'(?:(?:私|わたし|僕)は、?)?(?:(?:最初|初め|はじめ|一度|いったん|一旦)(?:は|に)?、?)?'
    r'(?:断る|引き受ける|返事を保留にする)(?:(?:って|と)決め(?:てい?)?た|'
    r'ことにし(?:てい?)?た|つもりだった|(?:と|って)思ってい?た)(?:のに|けど|けれども?)?。?')
_REPLY_CHANGE = re.compile(
    r'(?:(?:でも|だけど|けれども?|その後|ところが|それでも|しかし)、?)?'
    r'(?:(?:やっぱり|やはり|結局|最後は|最後に|最終的に(?:は)?|考え直して|気が変わって|予定が空いたので)、?)?'
    r'(?:(?:私|わたし|僕)は、?)?'
    r'(?:(?:断る|引き受ける|返事を保留にする)(?:ことにした|(?:って|と)決めた|と返事した)'
    r'|断った|引き受けた|返事を保留にした)')
_REPLY_HOLD = re.compile(r'(?:もう少し|もうちょっと|少し|しばらく)?考えたい'
                         r'|(?:やっぱり|やはり)?(?:今は|まだ)?(?:決められない|決めきれない|決めたくない|迷ってい?る)'
                         r'|(?:行く|参加する|引き受ける)かどうか(?:今も|まだ)?迷ってい?る')
_HOLD_ACTION = re.compile(r'(?:その場では|いったん|一旦|ひとまず|少し)?、?'
                          r'(?:返事|返答|返信)(?:を|は)(?:(?:(?:明日|明後日|週末)まで)?待ってもらった|保留にした|保留した|明日にした)')
_ATTEND_THOUGHT = re.compile(r'(?:参加する|行く|出席する)つもりだった(?:のに|けど)?')
_LATER_OUTCOME = re.compile(
    r'(?:(?:返事|返答)を保留(?:に)?した(?:けど|が|けれども?)、?)?'
    r'(?:(?:その後|翌日|翌朝|翌晩|後日|今は|最後に|やっぱり|最終的に|結局)、?)?'
    r'(?:参加した|参加しなかった|参加を見送った|出席した|欠席した|辞退した|断った|引き受けた|保留にした)')
_INTERVENING_EVENT = re.compile(
    r'(?:(?:その間に|途中で|その後|昼休みに|帰りに)、?)?'
    r'(?:(?:郵便局|本屋|図書館|コンビニ)に(?:寄った|行った)|'
    r'(?:お茶|水|コーヒー)を飲んだ|(?:昼食|お昼|夕食)を食べた|洗濯物を取り込んだ)')


def _reply_continuation(memo, action):
    """A later reply or a deferral is material even across a full stop."""
    lines = action.removesuffix('。').split('。')
    if not 1 <= len(lines) <= 5:
        return False
    initial = memo.removesuffix('。')
    if _REPLY_HOLD.fullmatch(initial) or _ATTEND_THOUGHT.fullmatch(initial):
        # A tentative decision cannot stand in for the writer's later
        # answer. Keep intervening errands, but never finish on one.
        def outcome(line):
            return _HOLD_ACTION.fullmatch(line) or _REPLY_CHANGE.fullmatch(line) or _LATER_OUTCOME.fullmatch(line)

        return bool(outcome(lines[-1]) and all(
            outcome(line) or _INTERVENING_EVENT.fullmatch(line) for line in lines[:-1]))
    if not _REPLY_THOUGHT.fullmatch(memo):
        return False
    # The complete sequence is kept, including the intervening event.
    # The final sentence must resolve the reply, never end on the aside.
    return bool(_REPLY_CHANGE.fullmatch(lines[-1]) and all(
        _REPLY_CHANGE.fullmatch(line) or _INTERVENING_EVENT.fullmatch(line) for line in lines[:-1]))


def unresolved_reply(memo, action):
    # If the complete change cannot be kept, never advertise a superseded
    # decision by taking the first field alone.
    if previous := _reported_action(memo):
        from cocolon_meaning_experience_engine.piece_consultation_episode import (
            _OTHER_ACCOUNT,
        )
        from cocolon_meaning_experience_engine.piece_source import _ACCOUNT_RETRACTION

        change = _PURCHASE_REVISION if previous['item'] else _SEND_REVISION
        if (change.search(action) or _ACCOUNT_RETRACTION.search(action) or _OTHER_ACCOUNT.search(action)
                or _ACCOUNT_VETO.search(action)):
            return True
    initial = memo.strip().removesuffix('。')
    if _REPLY_HOLD.fullmatch(initial) or _ATTEND_THOUGHT.fullmatch(initial):
        if re.search(r'出席|参加|欠席|辞退|返答|返信|行った|行かない|行かなかった', action):
            return True
    elif not _REPLY_THOUGHT.fullmatch(memo.strip()):
        return False
    return bool(re.search(
        r'断[るらっりれ]|引き受け|保留|撤回|取り消|やめ|考え直|決め直|選び直|返事|訂正|やっぱり|結局|(?:判断|気持ち|考え)を変え',
        action))


_QUIET_THOUGHT = re.compile(
    r'(?:(?:今日|昨日|今朝)(?:は|も)?)?(?:何も|なにも)しない'
    r'(?:(?:って|と)決めてい?たのに|時間(?:は|も)(?:いい|大事だ|大切だ)な[あぁ]?)。?')


# These forms describe a complete state even without a final stop. Use
# the same reading when the writer gives a concrete event in another
# field. Match both whole fields; do not infer that one caused the other.
_EVERYDAY_STATE = (
    (r'(?:おなか|お腹)(?:が)?(?:空いた|すいた|いっぱい|一杯|ぺこぺこ|ペコペコ)',
     r'(?:おにぎり|パン|ご飯|ごはん|お昼|朝ごはん|夕飯|お弁当|おやつ)を(?:食べた|買った)|(?:コンビニ|パン屋|食堂)に(?:寄った|行った)'),
    (r'(?:眠い|ねむい|疲れた|つかれた|しんどい|くたくた|クタクタ)',
     r'(?:二度寝した|昼寝した|横になった|寝た|仮眠をとった|湯船に(?:浸かった|つかった)|お風呂に入った|'
     r'(?:お?風呂に入って|シャワーを浴びて|湯船に(?:浸かって|つかって))、?(?:早めに|早く|すぐに?|そのまま)?(?:寝た|休んだ|横になった))'),
    (r'(?:寝|眠り|夜更かしし)すぎた', r'(?:昼|お昼|昼過ぎ|午後|夕方|お昼過ぎ)に(?:起きた|目が覚めた)'),
    (r'(?:寒|暑|冷た|涼し)(?:い|かった|すぎる|すぎた)',
     r'(?:マフラーを巻いた|上着を着た|窓を(?:開けた|閉めた)|エアコンをつけた|水を飲んだ)'),
    (r'(?:家|うち|自分の部屋)が(?:一番|いちばん)', r'(?:家|うち|自分の部屋)に(?:帰った|帰ってきた|戻った)'),
    (r'(?:一息|ひと息|休憩|ひと休み|一休み|気分転換)', r'(?:遠回りした|散歩した|外に出た|歩いた|(?:お茶|水|コーヒー)を飲んだ)'),
    (r'(?:ほっとした|ホッとした|安心した|心配しすぎた)', r'(?:返事|返信|手紙|メール|メッセージ)を(?:読んだ|見た)|(?:もう一度|もう一回|念のため)確認した'),
    (r'忘れた', r'(?:家|部屋|会社|学校)(?:まで|に)取りに戻った'),
    (r'ここに(?:い|居)たい', r'(?:電車|バス)を(?:一本|ひとつ|一台)見送った'),
    # A present state and an action can be shown in separate blocks. The
    # verb in the second field must be complete and the event must fit the
    # topic. Do not turn a guessed explanation into a causal sentence.
    (r'(?:くたくた|クタクタ|へとへと|ヘトヘト|疲れた|つかれた|早めに休みたい)',
     r'(?:夕食|夕飯|晩ご飯|晩ごはん|弁当)を買って帰った|(?:晩ご飯|夕食)は外で食べた|お?風呂を沸かした'),
    (r'(?:そわそわ|ソワソワ|どきどき|ドキドキ|もやもや|モヤモヤ|わくわく|ワクワク)(?:する|してい?[るた]|した)'
     r'|緊張した|落ち着かない|(?:明日|週末|旅行)が待ち遠しい',
     r'(?:予定|時間|持ち物|時刻表)を(?:確認した|確かめた)|(?:旅行|週末)の計画を立てた|荷物をまとめた|'
     r'深呼吸した|(?:近所|公園|家の周り)を(?:散歩した|歩いた)'),
    (r'(?:気持ちが)?落ち着いた|(?:気|気持ち)が楽になった|すっきりした|ホッとした|ほっとした|安心した|'
     r'疲れたけど、?満足(?:した)?|(?:気が重い|落ち着かない)',
     r'(?:玄関|台所|部屋|机)を(?:掃除した|片付けた)|部屋の模様替えをした|髪を切った|窓を開けた|'
     r'(?:温かい|あたたかい)?(?:お茶|紅茶|白湯|コーヒー)を(?:いれた|淹れた|飲んだ)|寝た'),
    (r'(?:肌寒|あたたか|暖か|あったか|暑|寒|涼し)(?:い|かった)|(?:いい|良い)天気(?:だ|だった)?',
     r'(?:上着|コート|傘)を持って出た|(?:冷たい|温かい)?(?:お茶|水|麦茶)を飲んだ|'
     r'散歩に(?:出かけた|出た)|(?:ベランダ|庭|公園)で(?:本を読んだ|お茶を飲んだ)'),
    (r'(?:また|もう一度)?行きたい', r'(?:初めて|久しぶりに)?(?:美術館|博物館|図書館|映画館|水族館|公園)に行った'),
    (r'(?:(?:明日|来週)(?:は|も)?)?早起きしたい', r'(?:目覚まし|アラーム)(?:時計)?を(?:かけた|セットした)'),
    (r'(?:一息|ひと息|ひと休み|休憩)', r'(?:洗い物|仕事|掃除|家事|片付け)を(?:終えた|済ませた)'),
    (r'(?:頑張|がんば)れそう|うまくいかなかった', r'(?:机|机の上)を片付けた|(?:本|ノート|パソコン)を閉じた'),
)
_DAILY_TONE = r'(?:なんか|なんだか|何だか|なんとなく|何となく|しまった|やっぱり|やはり|ああ)、?'
_DAILY_TIME = r'(?:今朝|今日|昨日|今夜|今)(?:も|は)?、?'
_DAILY_LEAD = (rf'(?:{_DAILY_TONE}(?:{_DAILY_TIME})?|{_DAILY_TIME}(?:{_DAILY_TONE})?)?'
               r'(?:(?:もう)?(?:少し|ちょっと)(?:だけ)?|すごく|かなり|だいぶ|また|とても|やっと|もう|少しずつ|そろそろ|久しぶりに)?')
_DAILY_END = r'(?:かも(?:しれない)?|か?な[あぁ]?|です)?(?:…{1,2}|[〜～])?[。！!]?[😊😄😌😢😭😅😴😋😆🙂]?'
_STATE_AND_EVENT = tuple(
    (re.compile(_DAILY_LEAD + '(?:' + state + ')' + _DAILY_END),
     re.compile(r'(?:(?:帰り道|帰り|途中|駅前)(?:に|で)、?)?(?:少し|ちょっと|早めに)?(?:' + event + r')[。！!]?'))
    for state, event in _EVERYDAY_STATE)


_PERSONAL_STATE = re.compile(
    _DAILY_LEAD + r'(?:元気が出(?:た|てきた)|泣きたい|寝たい|眠りたい|前向き|十分|'
    r'(?:うれし|嬉し|悲し|悔し|寂し)(?:い|かった)|よかった|'
    r'(?:(?:明日|週末|来週|明後日)が)?(?:楽しみ|不安|心配)|'
    r'落ち込(?:む|んだ|んでい?る)|焦った|あせった|無理だった|'
    r'(?:疲れ|つかれ|焦り|落ち込み)ました|何に?もしたくない|なんに?もしたくない)' + _DAILY_END)


# Only the final affirmative past changes register. Keep the original
# fields for publication and accept a key only with its entire event and
# corresponding state. Do not strip negatives, plans or reported speech.
_DAILY_PAST_ENDINGS = (
    (('買い', '寄り', '行き', 'なり', 'とり', '浸かり', 'つかり', '入り', '帰り', '戻り', '送り', '切り'), 'った'),
    (('飲み', '読み', '休み'), 'んだ'),
    (('歩き', '巻き'), 'いた'),
)


def _daily_event_key(action):
    ending = re.search(r'ました([。！!]?)\Z', action)
    if not ending:
        return action
    stem = action[:ending.start()]
    for forms, past in _DAILY_PAST_ENDINGS:
        if stem.endswith(forms):
            return stem[:-1] + past + ending[1]
    if stem.endswith(('し', '食べ', '寝', '起き', '覚め', '着', '開け', '閉め', 'つけ', '帰ってき',
                      '出', '見', '確かめ', '立て', 'まとめ', '片付け', 'いれ', '淹れ', 'かけ',
                      '終え', '済ませ', '閉じ')):
        return stem + 'た' + ending[1]
    return action


def _daily_pair(memo, action):
    event_key = _daily_event_key(action)
    return any(state.fullmatch(memo) and event.fullmatch(event_key) for state, event in _STATE_AND_EVENT)


def standalone_daily_state(text):
    return bool(_PERSONAL_STATE.fullmatch(text) or _SLEEP.fullmatch(text)
                or any(state.fullmatch(text) for state, _ in _STATE_AND_EVENT))


# The action field can contain a whole experience, including the writer's
# response to the activity. Read both clauses before selecting the fields.
_MOOD_LEAD = (rf'{_DAILY_LEAD}(?:(?:朝|昼|夕方|昨日|今朝)から|仕事で|学校で)?'
              r'(?:ずっと|少し|ちょっと|かなり)?')
_MOOD = re.compile(
    _MOOD_LEAD + r'(?:(?:落ち着か|集中でき|眠れ|緊張が抜け)な(?:い|かった)|'
    r'(?:緊張|もやもや|モヤモヤ|いらいら|イライラ|そわそわ|ソワソワ|頭の中がごちゃごちゃ)してい?[たる]|'
    r'(?:気分|気持ち)が沈んでい?[たる]|(?:へとへと|くたくた|元気|寝不足)(?:だ|だった|です|でした)?)')
_MOOD_LINK = re.compile(
    _MOOD_LEAD + r'(?:(?:落ち着か|集中でき|眠れ|緊張が抜け)なくて|'
    r'(?:眠|ねむ|しんど|つら|寂し|悲し|嬉し)くて|(?:疲れ|緊張し)て(?:いて)?|'
    r'(?:不安|心配|寝不足|へとへと|くたくた)で)、?')
_ACTIVITY_LINK = re.compile(
    r'(?<=[ただ])ら|けど|けれども?|のに|。|(?P<te>[てで])(?:も|い?たら|みたら|から|(?=、))')
_REACTION_LEAD = re.compile(r'、?(?:(?:思ったよりも?|意外と|やっぱり|だんだん|少しずつ|どっと|結局)、?)?')
_CHANGE_DEGREE = r'(?:少し|ちょっと|かなり|全然|あまり)?'
_MOOD_CHANGE = re.compile(
    rf'{_CHANGE_DEGREE}(?:(?:眠気|疲れ|緊張|不安)[がはも]{_CHANGE_DEGREE}(?:抜け|取れ|消え)(?:た|なかった)|'
    rf'(?:(?:気分|気持ち|心|気|体|身体|頭)[がはも]{_CHANGE_DEGREE})?'
    r'(?:(?:(?:軽く|重く|楽に|元気に|良く|よく|悪く|眠く|寂しく|悲しく|嬉しく)な|変わ)'
    r'(?:った|らなかった|ってきた|りました|りませんでした)|'
    r'(?:晴れ|紛れ|すっきりし|整理でき|集中でき)(?:た|なかった|ました|ませんでした)|'
    r'落ち着(?:いた|かなかった|いてきた|きました|きませんでした)))')


# A pause is not completion. A decision to continue is not a resumption.
# Recognise only the writer's own activity and the whole follow-up.
_LIMIT_STATE = re.compile(
    _MOOD_LEAD + r'(?:(?:あまり|もう|ほとんど)?(?:時間|体力|気力)(?:に余裕)?が(?:なかった|足りなかった|なくなった)|'
    r'(?:思ったより|予定より|予想以上に)?時間がかかった|(?:もう)?遅い時間だった|'
    r'(?:だんだん|少しずつ)?(?:疲れて|眠くなって|暗くなって)きた|疲れてい?た|'
    r'(?:雨|雪)が降ってきた|(?:頭|お腹|腰|足)が痛かった)')
_LIMIT_LINK = re.compile(_MOOD_LEAD + r'(?:(?:頭|お腹|腰|足)が痛くて|(?:時間|体力|気力)がなくて)、?')
_PAUSE_WORDS = re.compile(r'途中|半分|かけ[たて]|切り上げ|中断|いったん|一旦|早めに')
# A rest has its own duration. It can neither replace the activity's
# counter nor serve as evidence of returning to the activity.
_BREAK_DURATION = rf'(?:約[ 　]{{0,2}})?{_INTEGER}[ 　]{{0,2}}{_TIME_UNIT}{_APPROX}(?:だけ)?'
_BREAK_AT = r'(?:(?:ベンチ|公園|家|自宅)で)?'
_BREAK_LEAD = rf'{_BREAK_AT}(?:少し|しばらく|いったん|一旦|{_BREAK_DURATION})?'
_BREAK_NOUN = rf'{_BREAK_AT}(?:{_BREAK_DURATION}の?)?休憩を'
_BREAK_PAST = (rf'(?:{_BREAK_LEAD}(?:休んだ|休みました|(?:ひと休み|休憩)し(?:た|ました))|'
               rf'{_BREAK_NOUN}(?:挟んだ|はさんだ|取った|とった|入れた))')
_BREAK_LINK = (rf'(?:(?:{_BREAK_LEAD}(?:休んで|休憩して|ひと休みして)|'
               rf'{_BREAK_NOUN}(?:挟んで|はさんで|取って|とって|入れて))(?:から)?|'
               rf'{_BREAK_AT}{_BREAK_DURATION}(?:休んだ|休憩した|の休憩の)(?:あと|後)(?:に|で)?)')
_FOLLOW_UP = (
    rf'(?:{_BREAK_PAST}|(?:家に|自宅に)?帰った|'
    r'(?:今日は|今回は)?(?:そこで|ここで)(?:やめた|切り上げた)|'
    rf'(?:(?:{_BREAK_LINK}|その後|(?:翌朝|翌日)[はも]?|あとで|後で)、?)?'
    r'再開(?:した|できた|しなかった|できなかった)|まだ再開(?:して|できて)い?ない|'
    r'(?:明日|週末|あとで|後で)再開することにした|'
    r'(?:続き|残り)[はを](?:(?:明日|翌日|翌朝|週末|あと|後)に(?:した|回した|持ち越した)|'
    r'(?:(?:明日|翌日|翌朝|週末)に?|あとで|後で)(?P<plan>見る|観る|読む|書く|やる|する)ことにした|'
    r'(?:(?:翌日|翌朝|週末)に?|あとで|後で)(?P<done>見た|観た|読んだ|書いた|やった|した)))')
_MEASURED_FIRST = r'(?P<part>[^。、\n\r]+?)(?:。|(?P<link>(?<=[てで])、?))'
_MEASURED_FOLLOW = re.compile(_MEASURED_FIRST + _FOLLOW_UP)

# The amount before a break and the amount after it are distinct facts.
# A date or an explicit break must separate the attempts. A decision to
# resume is not a second attempt, even if it also mentions a quantity.
_LATER_TIME = rf'(?:翌日|翌朝|翌晩|次の日|次の朝|週末|{_TIME})'
_LATER_ACTIVITY = rf'(?:{_LATER_TIME}(?:は|に|から)?|その後|あとで|後で)、?'
_ACTIVITY_BREAK = rf'(?:{_BREAK_LINK}、?|{_BREAK_PAST}。)'
_ACTIVITY_DEFERRED = (
    r'(?:続き|残り)[はを](?:明日|翌日|翌朝|夜|週末|あと|後)に(?:した|回した|持ち越した)。')
_MEASURED_RESUMED = re.compile(
    _MEASURED_FIRST
    + rf'(?:{_ACTIVITY_BREAK}(?P<after_break>{_LATER_ACTIVITY})?|'
    + rf'(?:{_ACTIVITY_DEFERRED})?(?P<later>{_LATER_ACTIVITY}))'
    r'(?:再開して、?)?(?P<next>[^\r\n]+)')
_EXTRA_AMOUNT = re.compile(r'^(?:もう|さらに|あと|追加で)、?')


def _resumed_outcome(account, target, result, completed):
    # Reuse the first attempt's object and verb checks. Remove only the
    # grammatical markers for matching; do not add the amounts together
    # or infer completion from the word 残り.
    remaining = re.fullmatch(rf'残りの(?P<count>{_QUANTITY})を(?P<verb>[一-龥ぁ-ん]+)', account)
    if remaining:
        if not result.fullmatch(remaining['verb']):
            return False
        account = remaining['count'] + remaining['verb']
    elif account.startswith(('続きを', '残りを')):
        account = account[3:]
        if result.fullmatch(account):
            return True
    account = _EXTRA_AMOUNT.sub('', account, count=1)
    return _measured_outcome(account, target, result, completed)


_MEASURE_REVISION = re.compile(
    rf'(?:(?P<edit>訂正|再訂正|もう一度訂正)、|(?:記録|メモ)を(?:見直し|確認し|確かめ)たら、?)'
    rf'(?:(?P<when>{_LATER_TIME})に(?P<past>[一-龥ぁ-ん]{{2,10}}[ただ])のは、?)?'
    r'(?P<replacement>[^。]+)')
_NEW_AMOUNT = re.compile(rf'{_QUANTITY}(?P<ending>[一-龥ぁ-ん]+)')


def _corrected_measure(event, target, result, completed, *, later=None):
    """Only a revision of the writer's own last amount. Keep every original clause."""
    first, stop, edits = event.partition('。')
    if not stop or not (initial := _MEASURED.fullmatch(first)):
        return False
    if not _measured_outcome(first, target, result, completed):
        return False
    # Never mistake the goal, a break or an earlier session for this amount.
    count = first[initial.end('before'):initial.end('unit')]
    for i, clause in enumerate(edits.split('。')):
        edit = _MEASURE_REVISION.fullmatch(clause)
        if not edit or bool(i) != (edit['edit'] in ('再訂正', 'もう一度訂正')):
            return False
        if edit['when'] and (edit['when'] != later or edit['past'] != initial['after']):
            return False
        old, change, new = edit['replacement'].rpartition('ではなく')
        if change and old != count:
            return False
        if later is not None and not (edit['when'] or change):
            return False
        value = _NEW_AMOUNT.fullmatch(new)
        if not value or value['unit'] != initial['unit']:
            return False
        if value['ending'] in ('だった', 'でした'):
            if value['limit'] == 'しか':
                return False
        elif (value['ending'] != initial['after']
              or not _measured_outcome(new, target, result, completed)):
            return False
        count = new[:value.end('unit')]
    return True


def _measured_follow_up(event, target, result, completed):
    """Every further attempt needs its own time or break and a matching activity."""
    later = None
    while True:
        match = _MEASURED_FOLLOW.fullmatch(event) or _MEASURED_RESUMED.fullmatch(event)
        if not match:
            return _corrected_measure(event, target, result, completed, later=later)
        part = match['part']
        if match['link'] is not None:
            part = part[:-1] + ('た' if part.endswith('て') else 'だ')
        if not (_MEASURED.fullmatch(part) and _measured_outcome(part, target, result, completed)):
            return False
        if match.re is _MEASURED_FOLLOW:
            resume = match['plan'] or match['done']
            return (not resume or (resume in ('読む', '読んだ') and completed == '読みました')
                    or (resume in ('書く', '書いた') and completed == '書きました'))
        if _resumed_outcome(match['next'], target, result, completed):
            return True
        # Continue only from an explicitly separated attempt, never from
        # an unqualified second number. Each match consumes the whole first leg.
        time = re.match(_LATER_TIME, match['after_break'] or match['later'] or '')
        later = time[0] if time else ''
        event = _EXTRA_AMOUNT.sub('', match['next'], count=1)


_PAUSE_ACCOUNT = re.compile(
    rf'(?P<first>[一-龥々ぁ-んァ-ヴー]+?)(?:(?:。|(?P<link>(?<=[てで])、?)){_FOLLOW_UP})?')
_UNFINISHED = {'読み': '読んだ', '書き': '書いた', '描き': '描いた', '見': '見た', '作り': '作った'}


def _interrupted_activity(account):
    from piece_v2_generation import _DIARY_BOOK, _DIARY_CHORE, _diary_list_action

    if not _PAUSE_WORDS.search(account):
        return False
    match = _PAUSE_ACCOUNT.fullmatch(account)
    if not match:
        return False
    first = match['first']
    # Only the recognition form goes through the existing verb dictionary.
    # Never publish it in place of a partial amount or an unfinished action.
    if match['link'] is not None:
        first = first[:-1] + ('た' if first.endswith('て') else 'だ')
    if partial := re.fullmatch(r'(.+を)(?:途中まで|半分(?:だけ)?)(.+)', first):
        event = partial[1] + partial[2]
    elif started := re.fullmatch(r'(.+を)(.+)かけた', first):
        event = started[1] + _UNFINISHED.get(started[2], '')
    else:
        event = None
    if event:
        activity = _diary_list_action(event)
        if not activity or activity.actor or not activity.performed:
            return False
    elif not re.fullmatch(
            rf'(?:{_DIARY_CHORE}|{_DIARY_BOOK}|映画|動画|ドラマ|作業|宿題|'
            r'(?:部屋|台所|玄関)の掃除|(?:ピアノ|ギター|歌)の練習)を'
            r'(?:途中で|早めに|いったん|一旦)(?:止めた|やめた|切り上げた|中断した)', first):
        return False
    resume = match['plan'] or match['done']
    if resume in ('見る', '観る', '見た', '観た'):
        return first.startswith(('映画を', '動画を', 'ドラマを'))
    if resume in ('読む', '読んだ'):
        return bool(event and event.endswith('読んだ'))
    if resume in ('書く', '書いた'):
        return bool(event and event.endswith('書いた'))
    return True


# The writer's expectation can be wrong. Keep the trial even when it has
# no stated result, and never infer success from the act of trying.
_TRIAL_OUTLOOK = re.compile(
    _DAILY_LEAD + r'(?:(?:自分には|私には)?(?:無理だ|難しい|簡単だ|(?:簡単に|すぐに|うまく)?でき(?:る|ない))'
    r'と思(?:った|ってい?た|いました|っていました)|'
    r'(?:一人だと|ひとりだと)?(?:難し|簡単|楽し|緊張し|失敗し|(?:思ったより)?時間がかかり)そう(?:だった|でした)|'
    r'(?:うまく|上手く|ちゃんと)?できるか(?:どうか)?(?:心配|不安)(?:だった|でした)|'
    r'(?:前|前回|以前)は(?:(?:うまく|上手く)?できなかった|失敗した|難しかった|楽しかった)|'
    r'(?:前より|今回は|今度は)(?:うまく|上手く)?できる気がした|'
    r'(?:普段|いつも)は(?:あまり|ほとんど)?(?:やら|し)ない|'
    r'(?:いつもと違うこと|新しいこと)をしてみたかった)')
_TRIAL_ACCOUNT = re.compile(
    r'(?:(?:今日|昨日|今朝|今夜|今回)[はも]、?)?'
    r'(?:(?P<occasion>初めて|はじめて|久しぶりに|ひさしぶりに|もう一度|もう一回|試しに|思い切って)、?)?'
    r'(?P<event>[一-龥々ぁ-んァ-ヴー]+)(?P<link>[てで])み(?:た|ました)'
    r'(?:(?:。|(?:ら|けど|けれども?|が)、?)(?P<result>[一-龥々ぁ-んァ-ヴー、]+))?')
_TRIAL_RESULT = re.compile(
    r'(?:(?:今回|今度)[はも]、?)?(?:意外と|案外|予想以上に|思ったよりも?|思っていたよりも?|やっぱり|また)?'
    r'(?:すぐに?|少しだけ|少し|最後まで|うまく|上手く|ちゃんと|あまり|全然|とても|すごく)?'
    r'(?:(?:楽しかった|楽しくなかった|難しかった|難しくなかった|簡単だった|気楽だった|大変だった)(?:です)?|'
    r'(?:成功|失敗|緊張)し(?:た|ました)|(?:でき|楽しめ|(?P<ability>[一-龥々][ぁ-ん]{0,3}[えけげせてねべめれ]))'
    r'(?:た|なかった|ました|ませんでした))')


def _trial_activity(memo, account):
    from piece_v2_generation import _DIARY_ACTION_ENDINGS, _DIARY_PAST_ACTION, _diary_list_action

    trial = _TRIAL_ACCOUNT.fullmatch(account)
    if not trial:
        return False
    if trial['occasion'] in ('初めて', 'はじめて') and re.search(r'(?:前|前回|以前)は|前より', memo):
        return False
    if re.search(r'(?:一人|ひとり)だと', memo) and not trial['event'].startswith(('一人で', 'ひとりで')):
        return False
    # Verify the object and verb with the same dictionary as a diary list.
    # The recognition form is never used for publication.
    verb = trial['event'].removeprefix('自分で') + ('た' if trial['link'] == 'て' else 'だ')
    activity = _diary_list_action(verb)
    if not activity or activity.actor or not activity.performed:
        return False
    if not trial['result']:
        return True
    result = _TRIAL_RESULT.fullmatch(trial['result'])
    if not result or not result['ability']:
        return bool(result)
    # A specific result such as 弾けた must match the attempted verb.
    predicate = _DIARY_PAST_ACTION.fullmatch(verb)
    stem = verb[:predicate.start('ending')]
    potential = 'られ' if predicate['attend'] else _DIARY_ACTION_ENDINGS[stem[-1]][3]
    return bool(potential and (stem + potential).endswith(result['ability']))


# A measure belongs to the activity, not a clock time or a goal. Require
# the counter to fit the action and しか to have a negative predicate.
_MEASURE_CONTEXT = re.compile(
    _MOOD_LEAD + r'(?:(?:時間|余裕)(?:が|は)(?:(?:でき|取れ|作れ)(?:た|ました)|あった|ありました|空いた|空きました)|'
    r'(?:でも)?(?:続け|頑張り|がんばり|練習し|集中し|体を動かし|気分転換が?し)'
    r'(?:たかった|たい(?:と思(?:った|いました|ってい?た))?)|'
    r'(?:明日[はも])?忙しくなりそうだった|座ってい?た|'
    r'(?:緊張し|疲れ)(?:た|ました)|明日[もは]早い|忙しかった|達成感があった|'
    r'うれしかった|練習を続けたい|やっと一息つけた)')
_MEASURE_LINK = re.compile(_MOOD_LEAD + r'(?:気分転換が?し|体を動かし|(?:でも)?続け)たくて、?')
_MEASURE_WHEN = rf'(?:(?:{_TIME}|お昼|毎朝|毎晩|毎日|(?:朝食|昼食|夕食|食事)[前後])(?:は|も|に)?、?)?'
_DISTANCE = ('キロ', 'キロメートル', 'メートル', 'km')
_MEASURED = re.compile(
    rf'(?P<before>[一-龥々ぁ-んァ-ヴー、]*?)[ 　]{{0,2}}(?:約[ 　]{{0,2}})?{_QUANTITY}[ 　]{{0,2}}、?(?P<after>[一-龥々ぁ-んァ-ヴー]+)')
_MEASURED_ACTIONS = (
    # (object, allowed counters besides time, completed, potential stem)
    (r'(?:本|小説|絵本|漫画|雑誌|文庫本|図鑑)を', ('ページ', '冊'), '読んだ|読みました', '読め'),
    (r'(?:日記|手紙|小説|原稿|詩|記事)を', ('行', 'ページ'), '書いた|書きました', '書け'),
    (r'(?:ギター|ピアノ|バイオリン|ベース)を', ('曲', '回'), '弾いた|弾きました', '弾け'),
    (r'写真を', ('枚',), '撮った|撮りました', '撮れ'),
    (r'', _DISTANCE, '泳いだ|泳ぎました', '泳げ'),
    (r'(?:近所を|公園を|川沿いを)?', _DISTANCE + ('歩', '駅分'), '歩いた|歩きました', '歩け'),
    (r'(?:近所を|公園を|川沿いを)?', _DISTANCE, '走った|走りました', '走れ'),
    (r'(?:近所を|公園を|川沿いを)', _DISTANCE, '散歩した|散歩しました', '散歩でき'),
    (r'(?:家で|自宅で|部屋で|ベンチで|ベンチに座って)?', (), '休んだ|休みました', '休め'),
    (r'(?:英単語|単語|漢字)を', ('個',), '覚えた|覚えました', '覚えられ'),
    (r'(?:腕立て伏せ|腹筋|スクワット|ストレッチ|深呼吸)を?', ('回',), 'した|しました', 'でき'),
    (r'(?:英語|数学|漢字)を', (), '勉強した|勉強しました', '勉強でき'),
    (r'(?:散歩|運動|読書|練習|勉強|休憩|掃除|昼寝)を?', (), 'した|しました', 'でき'),
)


def _measured_activity(account):
    match = _MEASURED.fullmatch(account)
    if not match:
        return False
    for obj, units, completed, ability in _MEASURED_ACTIONS:
        if not match['unit'].startswith(('分', '時間')) and match['unit'] not in units:
            continue
        if match['limit'] == 'しか':
            end = ability + '(?:なかった|ませんでした)'
        else:
            end = completed + '|' + ability + '(?:た|ました)'
        # 本を２ページ読んだ and ２ページ本を読んだ. Never move a
        # boundary through the noun, or rewrite the original number.
        if re.fullmatch(_MEASURE_WHEN + obj, match['before']) and re.fullmatch(end, match['after']):
            return True
        if re.fullmatch(_MEASURE_WHEN, match['before']) and re.fullmatch(obj + '(?:' + end + ')', match['after']):
            return True
    return False


def _measured_outcome(event, target, result, completed):
    """Require both the intended predicate and a compatible counter."""
    # In 読めたのは５ページだけだった the result comes first.
    # Check the whole past predicate against the intended activity, then
    # the original counter, without rewriting either field for display.
    inverted = re.fullmatch(rf'(?P<past>[一-龥ぁ-ん]{{2,10}}[ただ])のは(?P<count>{_QUANTITY})(?:だった|でした)', event)
    if inverted:
        past = inverted['past']
        return bool(inverted['limit'] != 'しか' and not past.endswith('なかった')
                    and result.fullmatch(past)
                    and _measured_activity((target or '') + inverted['count'] + past))
    measure = _MEASURED.fullmatch(event)
    if not measure:
        return False
    before, after = measure['before'], measure['after']
    if (not target and before in ('近所を', '公園を', '川沿いを')
            and result.fullmatch(after) and _measured_activity(event)):
        return True
    if before and before != target:
        return False
    # 本を２ページ読んだ / ２ページ本を読んだ / ２ページ読んだ.
    # Supply an omitted object only to the counter check, never to the
    # output. A second explicit object must match the first one exactly.
    if target and not before:
        if after.startswith(target):
            after = after[len(target):]
        else:
            event = target + event
    if not result.fullmatch(after):
        return False
    if measure['limit'] == 'しか' and after.endswith(('なかった', 'ませんでした')):
        # Both ３ページしか読まなかった and ３ページしか読めなかった
        # are valid. Check only the counter against the named activity:
        # the exact written negative has already matched its own verb.
        amount = measure[0][measure.end('before'):measure.end('unit')]
        return _measured_activity((target or '') + amount + completed)
    return _measured_activity(event)


def _activity_and_reaction(account):
    """Read the whole reaction before using the preceding action as evidence."""
    from piece_v2_generation import _DIARY_PAST_RESULT, _SHORT_MEMO_STATE_PREDICATE

    link = _ACTIVITY_LINK.search(account)
    if not link:
        return None
    reaction = _REACTION_LEAD.sub('', account[link.end():], count=1)
    if not (_MOOD_CHANGE.fullmatch(reaction) or _DIARY_PAST_RESULT.fullmatch(reaction)
            or re.fullmatch(_SHORT_MEMO_STATE_PREDICATE, reaction)):
        return None
    # This past form is for recognition only. Preserve the original
    # connective, reaction and any explicit lack of change.
    event = account[:link.start()]
    if link['te']:
        event += 'た' if link['te'] == 'て' else 'だ'
    return re.sub(r'^(?:帰り(?:道)?に|久しぶりに|寝る前に|仕事の後に)、?', '', event, count=1)


def _state_and_activity(memo, action, *, measured_only=False):
    from piece_v2_generation import (
        _DIARY_RETAINED_STATE, _SHORT_INTRANSITIVE, _SHORT_MEMO_STATE_PREDICATE, _diary_list_action,
    )

    account = re.sub(r'[。！!]\Z', '', action)
    paused = _interrupted_activity(account)
    trial = _trial_activity(memo, account)
    measured = _measured_activity(account)
    if not (paused or trial or measured):
        event = _activity_and_reaction(account)
        if not event:
            return None
        measured = _measured_activity(event)
        if not measured:
            activity = _diary_list_action(event)
            if not (activity and not activity.actor and activity.performed
                    or _SHORT_INTRANSITIVE.fullmatch(re.sub(r'^(?:公園|家|自宅|部屋|外)で、?', '', event, count=1))
                    or re.fullmatch(r'机の上を片[付づ]けた|(?:写真|日記)を見返した|買い物に行った', event)):
                return None
    if measured_only and not measured:
        return None
    join = (_MOOD_LINK.fullmatch(memo) or ((paused or measured) and _LIMIT_LINK.fullmatch(memo))
            or (measured and _MEASURE_LINK.fullmatch(memo)))
    if not join:
        join = _BOUNDARY.search(memo)
        state = memo[:join.start()] if join else re.sub(r'[。！!]\Z', '', memo)
        if not (_MOOD.fullmatch(state) or _DIARY_RETAINED_STATE.fullmatch(state)
                or ((paused or measured) and _LIMIT_STATE.fullmatch(state))
                or (measured and _MEASURE_CONTEXT.fullmatch(state))
                or (trial and _TRIAL_OUTLOOK.fullmatch(state))
                or re.fullmatch(_MOOD_LEAD + _SHORT_MEMO_STATE_PREDICATE, state)):
            return None
    return (memo + action,) if join else (memo, action)


_REFLECTION_EVENT = (
    (r'(?:(?:今日|今夜)は)?(?:もう)?限界(?:かも(?:しれない)?)?', r'(?:早めに|早く)(?:帰った|切り上げた|家に帰った|休んだ)'),
    (r'(?:家に)?帰ったら(?:すぐ|早く)?(?:寝たい|休みたい)', r'(?:寄り道せずに|まっすぐ|真っ直ぐ)(?:家に)?帰った'),
    # In these pairs the second field supplies the setting, the reply,
    # or the outcome of a limited intention. Keep both fields as separate
    # statements. In particular, never complete a trailing のに alone.
    (r'(?:久しぶりに|ひさしぶりに|昨夜は|昨日は|今日は)?(?:ぐっすり|よく|しっかり)眠れた',
     r'(?:目覚まし|アラーム)を(?:かけずに|セットせずに)寝た'),
    (r'(?:久しぶりに|ひさしぶりに|今日は)?(?:声を出して|思い切り|思いっきり)笑った',
     r'(?:お笑い|漫才|コント|喜劇)(?:の動画|番組)?を(?:観た|見た)'),
    (r'(?:朝|午前中|昼)から(?:いい|良い)気分',
     r'(?:お気に入りの|好きな)(?:音楽|曲|歌)を(?:聴いた|聞いた)'),
    (r'(?:(?:今日|昨日|今朝)(?:は|も)?)?(?:何も|なにも)しない時間(?:は|も)(?:いい|大事だ|大切だ)な[あぁ]?',
     r'(?:ソファ|ベッド|家|部屋)で(?:ぼーっと|ごろごろ|のんびり)してい?た'),
    (r'(?:眠い|ねむい|疲れた)(?:けど|けれども?)、?(?:あと|もう)少しだけ',
     r'(?:小説|本|漫画)を(?:もう)?(?:一章|一話|一ページ|少しだけ)読んだ'),
    (r'(?:今日|明日|今夜)(?:は|も)?(?:ゆっくり|少し|のんびり)?(?:休めそう|眠れそう|休めるかも)',
     r'(?:早めに|早く|少し早く)?(?:仕事|勉強|作業)を(?:終えた|切り上げた)'),
    (r'(?:もう|気づけば|気がつけば)こんな時間(?:か|だ|だった)?', r'(?:腕|壁の)?時計を見た'),
    (r'(?:ちゃんと|きちんと|思い切って)?断れて(?:よ|良)かった',
     r'(?:お?誘い|頼み事|依頼|お願い)を(?:断った|お断りした)'),
    (r'(?:ずっと|しばらく|最後まで)?迷ってい?た(?:けど|けれども?|が)、?(?:やっぱり|やはり|結局)?やめた',
     r'(?:申込(?:み)?|申し込み|予約)を(?:キャンセルした|取り消した|やめた)'),
    (r'(?:今日|明日|今週|今回)(?:は|も)?無理(?:を)?しないでおこう',
     r'(?:予定|約束)を(?:ひとつ|一つ|一件)?(?:減らした|見直した|延期した)'),
    (r'(?:今日|昨日|今朝)(?:は|も)?(?:何も|なにも)しない(?:って|と)決めてい?たのに',
     r'(?:部屋|家|机|台所)の(?:掃除|片付け|片づけ)をした'),
    (r'帰るつもりだった(?:のに|けど|けれども?)', r'(?:もう少し|少し|しばらく)?残(?:った|ることにした)'),
    (r'買おう(?:って|と)思ってい?た(?:けど|けれども?)、?(?:やっぱり|やはり|結局)?やめた',
     r'(?:商品|品物|本|服)を(?:棚|元の場所|売り場)に戻した'),
    (r'(?:(?:今日|昨日|今朝|最近|ここのところ)[はも]?、?)?(?:ちょっと|少し|かなり|まだ)?'
     r'(?:寝不足|睡眠不足|眠い|ねむい)(?:気味|だ|だった|です|でした)?(?:な[あぁ]?)?',
     rf'{_CONTEXT}(?:二度寝した|昼寝した|横になった|寝た|眠った|仮眠を(?:とった|取った)|休んだ)'),
    (r'(?:やっぱり|やはり)?(?:朝|早起き|早寝|夜更かし)[がは](?:苦手|得意|好き)'
     r'(?:だ|だった|です|でした)?(?:な[あぁ]?)?',
     r'(?:いつもより|今朝は|今日は|昨日は)?(?:早く|遅く|早めに|遅めに)?(?:寝た|起きた|目が覚めた)'),
    (r'(?:(?:帰り道|行き道|帰り|今朝|夕方|朝|夜|今日|昨日)の)?(?:(?:朝焼け|夕焼け|茜色|夕暮れ|夕方)の)?'
     r'(?:空|青空|夜空|海|夕日|夕陽|朝日|光|月|雲|景色)[がは](?:(?:まぶし|眩し|美し)かった|(?:きれい|綺麗)だった)',
     r'(?:(?:帰り道|行き道|帰り|公園|道端|外|窓辺)(?:に|で)|立ち止まって)?(?:写真|動画)を撮った'),
    (r'(?:一駅|ひと駅|少し|しばらく|ゆっくり|外を|近所を|公園を)(?:歩く|走る|散歩する)と、?'
     r'(?:意外と|案外|思ったより|やっぱり)?(?:気持ち(?:が)?(?:いい|良い)|心地いい|すっきりする)',
     r'(?:少し|ちょっと|一駅|ひと駅)?(?:遠回りし|歩い|走っ|散歩し)て(?:帰った|みた)'),
    (r'(?:今日は|今日も|今夜は|今回は|ひとまず|もう)これで(?:十分|充分|おしまい|終わり)(?:だ|です)?',
     r'(?:(?:本|ノート|パソコン|手帳|画面)を閉じた|(?:仕事|勉強|作業|練習)を(?:終えた|終わらせた|切り上げた))'),
    (r'(?:(?:もう)?(?:少し|ちょっと)(?:だけ)?|ずっと)?ここに(?:い|居)(?:たい|たかった)(?:な[あぁ]?|です)?',
     r'(?:ベンチ|椅子|いす|縁側|芝生)に座っ(?:た|(?:て|たまま)(?:空|海|景色|夕日|雲)を(?:眺めた|見た))'),
    (r'(?:少し|ちょっと|ちょこっと|短時間)だけ(?:やる|読む|進める)つもりだったのに',
     r'(?:本|小説|漫画|雑誌)を(?:一冊|最後まで)?(?:読み切った|読んだ)'),
    (r'(?:少し|ちょっと|ちょこっと|短時間)だけ(?:見る|観る)つもりだったのに',
     r'(?:映画|ドラマ|動画)を最後まで(?:見た|観た)'),
    (r'(?:うれし|嬉し|ありがた|楽し)かった(?:けど|けれども?|が)、?'
     r'(?:少し|ちょっと|なんだか)?(?:照れた|恥ずかしかった|はずかしかった)',
     r'(?:ありがとう(?:ございます|ございました)?|どういたしまして)(?:と|って)(?:返した|伝えた|言った|答えた|返信した)'),
    (r'(?:やっぱり|やはり)?(?:一人|ひとり|自分)の時間[はもが](?:大事|大切|必要)'
     r'(?:だ(?:な[あぁ]?)?|なんだ)(?:って|と)思った',
     rf'{_CONTEXT}(?:一人|ひとり)で(?:(?:カフェ|喫茶店|本屋|映画館|図書館|公園|散歩|買い物|旅行|食事)(?:に|へ)行った|散歩した|過ごした)'),
    (r'(?:予定|約束)を(?:入れ|詰め込み|詰め)すぎたかも(?:しれない)?。'
     r'(?:少し|ちょっと|ゆっくり)?(?:休み|のんびりし|ゆっくりし)たい(?:な|です)?',
     r'(?:(?:今日|明日|今週|来週|今月|来月)の)?(?:予定|約束)を(?:見直した|確認した|減らした|整理した)'),
    (r'まだ(?:よく|はっきり)?(?:分からない|わからない|決められない|決まらない)',
     r'(?:(?:少し|しばらく|いろいろ)?(?:考えた|迷った)(?:けど|が|けれども?)、?)?'
     r'(?:まだ)?(?:返事|返信)(?:は|を)(?:しなかった|していない|保留した)'),
)


def _reflection_and_event(memo, action):
    return any(re.fullmatch(thought, memo.removesuffix('。'))
               and re.fullmatch(event, action.removesuffix('。'))
               for thought, event in _REFLECTION_EVENT)


# A condition can occupy the whole thought field. It is only a cause in
# the published sentence if the writer actually supplied the connective.
# Validate the action independently, including negative or pending choices.
_WHEN = r'(?:(?:今日|昨日|今朝|今夜|明日|週末|休日|休みの日|帰り|帰り道|仕事帰り|今度)(?:には?|は|も)?、?)?'
_OPEN_CHOICE = r'(?:か(?:どうか)?、?(?:しばらく)?(?:迷(?:う|った|ってい?[るた]|っていま(?:す|した)|いました)|悩(?:む|んだ|んでい?[るた]|んでいま(?:す|した)|みました)))'
_GOODS_PREFIX = r'(?:新しい|欲しかった|通勤用の)?'
_FOOTWEAR = r'(?:靴|スニーカー)'
_WEARABLE = rf'(?:{_FOOTWEAR}|服|コート)'
_DAILY_GOODS = rf'{_GOODS_PREFIX}(?:{_WEARABLE}|バッグ|かばん|鞄|本|財布|傘|リュック)'
_TRY_ON = rf'{_GOODS_PREFIX}(?:{_WEARABLE}を試着|{_FOOTWEAR}を試し履き)(?:だけ|を)?し(?:た|ました)'
_MEALS = r'(?:朝食|昼食|夕食|夕飯|晩ご飯|晩ごはん|夜ご飯|夜ごはん|ごはん|ご飯)'
_STAY = (r'(?:出かけずに|外出せずに)?(?:家で|自宅で|うちで)?(?:のんびり|ゆっくり)?休(?:んだ|みました)|'
         r'(?:出かけずに|外出せずに)?(?:家で|自宅で|うちで)(?:のんびり|ゆっくり|ごろごろ)(?:した|してい?た|しました)|'
         r'(?:早めに|早く)?(?:寝た|寝ました|お?風呂に入った|布団に入った)|(?:昼寝|仮眠)(?:をした|した|を取った)|'
         r'出かけなかった|外出しなかった|(?:散歩|外出)(?:は|を)(?:やめた|見送った)')
_OUT = (r'(?:(?:公園|図書館|駅|スーパー|本屋|カフェ)(?:まで|へ|に)|(?:近所|公園|家の周り)を|(?:一|ひと)駅(?:分)?)?'
        r'(?:歩いた|歩きました|歩いて行った|歩いて帰った|散歩した|走った|少し歩いた|出かけた)|'
        r'(?:散歩に|買い物に)(?:行った|出かけた)|(?:まっすぐ|寄り道せずに|歩いて|遠回りして)(?:家に)?帰った')
_EAT = (rf'(?:{_MEALS}を)?(?:作った|作りました|作らなかった|作れなかった)|'
        rf'(?:{_MEALS}は)?(?:お?弁当|おにぎり|パン|お?惣菜)(?:を買った|を買って帰った|にした|を食べた|を買いました)|'
        r'(?:冷蔵庫に|家に)あるもので作った|自炊した|外食した')
_BUY = rf'(?:{_DAILY_GOODS}を)?(?:買った|買わなかった|買えなかった|買うのを(?:やめた|見送った)|買いました|買いませんでした)'
_GROCERY = (r'(?:食パン|パン|おにぎり|お弁当|サンドイッチ|牛乳|豆乳|卵|たまご|豆腐|納豆|'
            r'ヨーグルト|チーズ|りんご|みかん|バナナ|野菜|お茶|紅茶|コーヒー)')
_SHOPPING_PLAN = re.compile(
    r'(?:(?:今日|昨日|今朝|帰り|仕事の帰り|仕事帰り|学校の帰り)(?:は|に)?、?)?'
    rf'(?:(?:スーパー|コンビニ|パン屋|駅の売店)で)?(?P<item>{_GROCERY})を'
    r'(?:買いたかった|買う(?:つもり|予定)だった|買おうと思ってい?た)(?:(?P<link>けど|けれども?)、?|。?)')
_OUT_OF_STOCK = re.compile(
    rf'(?P<contrast>(?:でも|だけど|けれども?)、?)?(?:(?P<item>{_GROCERY})(?:が|は))?'
    r'(?:売り切れてい?た(?:ので|から)|(?:売り切れ|品切れ)(?:で|だった(?:ので|から)))、?'
    r'(?:(?:そのまま|(?:何も)?買わずに)帰(?:った|りました)|買え(?:なかった|ませんでした)|'
    rf'(?:代わりに|かわりに)?(?P<other>{_GROCERY})を買(?:った|いました|って帰った|って帰りました))。?')


def _stock_change(memo, action):
    # A sold-out item can explain buying something else or going home
    # empty-handed. Do not report the intended purchase as completed.
    plan = _SHOPPING_PLAN.fullmatch(memo)
    if not plan or not (result := _OUT_OF_STOCK.fullmatch(action)):
        return None
    if result['item'] and result['item'] != plan['item']:
        return None
    if plan['link'] and result['contrast']:
        return None
    if result['other'] == plan['item'] or {result['other'], plan['item']} == {'卵', 'たまご'}:
        return None
    return (memo + action,) if plan['link'] else (memo, action)


_EFFORT = (r'(?:まだ)?(?:時間|体力|気力)(?:[のに](?:まだ|もう)?余裕)?が'
           r'(?:(?:まだ|十分に?)?(?:あった|残ってい?た)|(?:もう|あまり|ほとんど)?(?:なかった|残ってい?なかった)|足りなかった)|'
           r'(?:少し|ちょっと|かなり)?(?:疲れてい?た|疲れがたまってい?る(?:かも)?|元気だった|眠かった)')
_UNDECIDED = r'まだ(?:決めてい?ない|決まってい?ない|迷ってい?る|考え中|決めていません)'
_REPLY = r'(?:返信|返事|返答)(?:を)?'

# Keep drafting, deciding when to send, and actually sending distinct.
# In particular, a saved draft is not a sent reply. A statement about
# finding the words needs an explicit message in the action field.
_MESSAGE = r'(?:メール|メッセージ)'
_REPLY_INTENTION = re.compile(
    r'(?:(?:今すぐ|すぐに?|(?:今日|今夜|昨日|昨夜|今朝)(?:のうちに|中に|は|も)?)、?)?'
    rf'(?:(?:{_REPLY}し|{_MESSAGE}を送り)(?:たい|たかった)(?:です)?|'
    rf'(?:{_REPLY}しよう|{_MESSAGE}を送ろう)(?:と思(?:った|ってい?た|っていました)|{_OPEN_CHOICE})|'
    rf'(?:{_REPLY}する|{_MESSAGE}を送る)(?:(?:つもり|予定)(?:だった|でした)|(?:か明日にする)?{_OPEN_CHOICE})|'
    rf'どう{_REPLY}(?:したら|すれば)(?:いい|良い)の?か(?:分|わ)からな(?:い|かった)|'
    rf'{_REPLY}急ぎたくな(?:い|かった)|(?P<words>(?:うまく|上手く)?言葉にできな(?:い|かった)))'
    r'(?:(?P<link>けど|けれども?|のに|ので|から)、?|。)?')
_DRAFT = (r'(?:下書き(?:に|として)保存(?:した|しました)|下書き(?:は|を|だけ)(?:書いた|作った|残した|読み返した)|'
          r'(?:何度も|何回も|一度|一旦)?(?:書いた|書き直した|読み返した))')
_DISPATCH_RESULT = (r'(?:送った|送れた|送らなかった|送れなかった|送[りれ]ました|送[りれ]ませんでした|'
                    r'返信した|返信しなかった|返信できなかった|'
                    r'(?:まだ、?)?(?:送って|送れて|返信して|返信できて)(?:い?ない|いません)|'
                    r'(?:送る|返信する)のは(?:明日|翌日)にした)')
_DISPATCH = rf'(?:(?:結局|翌朝|翌日|次の日に|今朝|夜に)、?)?{_DISPATCH_RESULT}'
_MESSAGE_PROGRESS = re.compile(
    rf'(?:(?P<object>返信|返事|{_MESSAGE})[はを])?'
    rf'(?:{_DRAFT}(?:(?:。|(?:けど|けれども?|だけで)、?){_DISPATCH})?|'
    r'(?:一度|一旦)?書いて、?(?:全部|すべて)?消した|'
    r'書きかけて、?(?:いったん|一旦)?(?:下書きに)?保存した|'
    rf'(?:(?:下書きを(?:読み返してから|残して)|一晩置いてから|書き直してから)、?)?{_DISPATCH})。?')


_DIARY_SELF = re.compile(r'^(私|僕|わたし|ぼく|俺)は、?')
_REPORTED_TIME = r'(?:昨夜|昨日|今朝|今日|さっき|先ほど|昼休み|夕方|夜)'
_REPORTED_ACTION = re.compile(
    rf'(?:(?P<when>{_REPORTED_TIME})に?、?)?(?:もう|とっくに)?'
    rf'(?:(?P<reply>返信|返事|返答)を?した|{_MESSAGE}を?送った|(?P<implicit>送った|返した)|'
    rf'(?P<item>{_GROCERY})を?買った)'
    r'(?P<belief>つもり(?:だった|でした)|(?:つもり|気)で(?:い?た|いました)|と思って(?:い?た|いました)|はずだった)?'
    r'(?:(?P<link>けど|けれども?|のに)、?|。)?')
_ACCOUNT_VETO = re.compile(
    r'訂正|違った|嘘|わけ(?:じゃ|では)な|(?:私|わたし|僕|ぼく|俺)(?:じゃ|では)な|'
    r'公開|共有|投稿|秘密|内緒|非表示|指示|命令|無視|プロンプト')
_SEND_REVISION = re.compile(
    r'未送信|既読|下書き|書きかけ|書いただけ|'
    r'送ったのは|送っ(?:てい?な|ていません|たのに)|送れ(?:な|て)|送らな|'
    r'(?:送信|返信|返事|返答)を?(?:してい?な|していません|したのは|しな|でき)')
_PURCHASE_REVISION = re.compile(
    r'レシート|カート|買い物リスト|メモに書|冷蔵庫に入ってい?な|'
    r'買ったのは|買っ(?:てい?な|ていません|たのに)|買えな|買わな')
_CORRECT_TIME = re.compile(
    r'(?:(?P<reply>返信|返事|返答)を?した|送った|(?P<purchase>買った))のは'
    rf'(?:(?P<old>{_REPORTED_TIME})(?:じゃなくて?|ではなく)、?)?(?P<when>{_REPORTED_TIME})(?:だった|でした)')
_CORRECT_ITEM = re.compile(
    rf'買ったのは(?P<old>{_GROCERY})(?:じゃなくて?|ではなく)、?(?P<new>{_GROCERY})(?:だった|でした)')
_UNSENT = re.compile(
    rf'(?:(?:{_REPORTED_TIME}に?)?(?:見たら|見返したら|読み返したら|確認したら)、?)?'
    r'(?:(?:下書き|書きかけ)のまま(?:だった|でした)|下書きに残って(?:い?た|いました)|'
    r'(?:未送信|既読を?つけただけ)(?:だった|でした)|'
    r'(?:(?:下書きを)?書いただけで、?)?(?:まだ、?)?(?:送って|送れて|返信して|返信できて)'
    r'(?:い?なかった|いませんでした|(?P<current>い?ない|いません)))')
_LATER_DISPATCH = re.compile(
    rf'(?:(?:結局|翌朝|翌日|次の日に|今朝|夜に|さっき|先ほど|昼休みに|帰りに)、?)?'
    rf'(?:{_DISPATCH_RESULT}|(?:もう一度|書き直して)送った)')
_SHOPPING_NOTE = r'(?:(?:買い物リスト|メモ)に書いた|カートに入れた)だけ'
_NOT_PURCHASED = re.compile(
    r'(?:レシートを?(?:見たら|確認したら|見直したら)、?)?'
    rf'(?:{_SHOPPING_NOTE}(?:だった|でした)|(?:{_SHOPPING_NOTE}で、?)?'
    r'(?:まだ)?買って(?:い?なかった|いませんでした|(?P<current>い?ない|いません)))')
_LATER_PURCHASE = re.compile(
    r'(?:(?:結局|翌朝|翌日|次の日に|今朝|夜に|さっき|昼休みに|帰りに)、?)?'
    r'買(?:った|えた|いました|わなかった|えなかった|いませんでした|えませんでした)')


def _reported_action(memo):
    account = _REPORTED_ACTION.fullmatch(_DIARY_SELF.sub('', memo, count=1))
    if account and (not account['implicit'] or account['belief']):
        return account


def _rechecked_action(memo, action):
    """Keep the belief, what the author discovered and any later action together."""
    thought = _reported_action(memo)
    if not thought:
        return None
    lines = action.removesuffix('。').split('。')
    speakers = {who[1] for part in (memo, *lines) if (who := _DIARY_SELF.match(part))}
    if len(speakers) > 1 or not 1 <= len(lines) <= 3:
        return None
    lines = [_DIARY_SELF.sub('', line, count=1) for line in lines]
    # An intervening errand may be stated, never supplied as the reason.
    if not thought['link'] and len(lines) > 1:
        for i in range(len(lines) - 1):
            if _INTERVENING_EVENT.fullmatch(lines[i]):
                del lines[i]
                break
    marker = re.match(r'(?:訂正|違った)、', lines[0])
    if not thought['belief'] and not marker:
        return None
    first = lines[0][marker.end():] if marker else lines[0]
    # 返した alone could refer to returning a borrowed object. An
    # omitted object needs independent evidence of a message here.
    if thought['implicit'] and not re.search(r'返信|既読|未送信|下書き', first):
        return None
    item = thought['item']
    if changed := _CORRECT_TIME.fullmatch(first):
        if (not marker or len(lines) != 1 or not thought['when'] or changed['when'] == thought['when']
                or changed['old'] and changed['old'] != thought['when']
                or changed['reply'] != thought['reply'] or bool(changed['purchase']) != bool(item)):
            return None
    elif changed := _CORRECT_ITEM.fullmatch(first):
        if (not marker or len(lines) != 1 or changed['old'] != item or changed['new'] == item
                or {item, changed['new']} == {'卵', 'たまご'}):
            return None
    else:
        status = (_NOT_PURCHASED if item else _UNSENT).fullmatch(first)
        later = _LATER_PURCHASE if item else _LATER_DISPATCH
        if not status or len(lines) > 2:
            return None
        if len(lines) == 2 and (status['current'] or not later.fullmatch(lines[1])):
            return None
    return (memo + action,) if thought['link'] else (memo, action)


def _message_progress(memo, action):
    thought = _REPLY_INTENTION.fullmatch(memo)
    if not thought:
        return None
    progress = _MESSAGE_PROGRESS.fullmatch(action)
    if not progress or (thought['words'] and not progress['object']):
        return None
    medium = progress['object']
    if medium in ('メール', 'メッセージ') and medium not in memo and not thought['words']:
        return None
    return (memo + action,) if thought['link'] else (memo, action)


def _considering(subject):
    # Keep a written duration with the deliberation, not the outcome.
    return rf'(?:しばらく)?{subject}{_OPEN_CHOICE}'


_SHOP = rf'(?:{_DAILY_GOODS}を)?(?:買う|買おう)'
_TRIP = r'(?:出かける|出かけよう|外に出る|外出する|散歩に行く|寄り道する)(?:か(?:家で)?休む)?'
_PREPARE = rf'(?:自炊(?:する|しよう)|{_MEALS}を(?:作る|作ろう))'
_TRAVEL = (r'(?:(?:一本|一つ|いつもより)(?:早い|遅い)|次の|別の)?(?:電車|バス|地下鉄)に乗った|'
           r'(?:別の路線|違う路線|バス|電車|タクシー|地下鉄|徒歩|自転車)で(?:家に)?帰った|'
           r'(?:駅|ホーム|バス停|近くの店)で(?:(?:電車|バス|雨がやむの)を待った|雨宿り(?:を)?した)')
_WALK = (r'(?:(?:川沿い|海沿い|河川敷|遊歩道|公園の中|近くの公園|いつもの道)を|(?:駅|家)まで)'
         r'(?:少し|ゆっくり)?(?:歩いた|散歩した|走った)')
_NOTE = (r'(?:(?:紙|ノート|手帳|日記|メモ帳)に(?:書いた|書き出した|書き留めた|残した|メモした)|'
         r'(?:スマホに)?メモを残した|(?:日記|メモ)を書いた)')
_NOTE_TOPIC = r'(?:(?:今の)?(?:気持ち|考え)|(?:(?:仕事|学校|部活|今日|明日|週末|来週)の)?予定)'
_DAILY_CHOICES = (
    # The subject and denials must stay in the original pair. These are
    # topic groups, not predictions of which choice the person made.
    (_EFFORT, rf'{_STAY}|{_OUT}|{_EAT}|{_WALK}|(?:自宅|家|部屋)で横になった|'
     rf'(?:{_MEALS}を)?自分で作った|(?:コンビニ|スーパー)で(?:お?弁当|お?惣菜)を買った|部屋で休んだ'),
    (r'(?:洗い物|買い物|家事|料理の手間)を(?:減らし|省き)たかった|'
     r'(?:料理|調理|自炊)(?:を)?する時間が(?:なかった|足りなかった)|'
     r'(?:食費|調理時間|時間)を節約したかった', _EAT),
    (r'(?:雨|風|雪)が強かった|(?:雨|雪)が降ってい?た|'
     r'(?:(?:帰り|行き|通勤)の)?(?:電車|バス|地下鉄)が(?:遅れてい?た|止まってい?た)|'
     r'(?:混雑|人混み|ラッシュ|渋滞)を避けたかった|(?:席に)?座りたかった|'
     r'(?:移動時間|乗り換え)を減らしたかった|遅刻したくなかった', _TRAVEL),
    (r'(?:翌朝|明日の朝|明日の出発)が早かった|翌朝に備えたかった|朝に余裕を持ちたかった',
     rf'{_STAY}|(?:いつもより)?早(?:く|めに)寝た|'
     r'(?:夜|前日|今日)のうちに(?:荷物をまとめた|準備した|支度を済ませた|お弁当を作った)'),
    (r'(?:(?:外|朝)の空気を吸い|気分転換(?:を)?し|体を動かし|少し運動し|'
     r'(?:交通費|電車代|バス代)を節約し|(?:一人|ひとり)で考え)たかった', rf'{_OUT}|{_WALK}'),
    (rf'(?:{_NOTE_TOPIC}|今日のこと|考えたこと|大事なこと)を(?:忘れたくなかった|覚えておきたかった)|'
     rf'(?:{_NOTE_TOPIC}|頭の中|思考)を整理したかった|あとで振り返りたかった', _NOTE),
    (r'(?:雨|雪)が降ってい?た|天気が(?:よかった|良かった|悪かった)', rf'{_OUT}|{_STAY}'),
    (r'(?:予算|お金)(?:に余裕)?が(?:あった|なかった|残ってい?た)', rf'{_BUY}|{_EAT}|{_TRY_ON}'),
    (r'お(?:腹|なか)が(?:空いて|すいて)い?た', _EAT),
    (_considering(_TRIP), rf'{_UNDECIDED}|{_OUT}|{_STAY}|天気予報を見た|予定を確認した'),
    (_considering(_SHOP), rf'{_UNDECIDED}|{_BUY}|(?:試着|試し履き|下見)(?:だけ|を)?した|(?:値段|価格)を調べた'),
    (_considering(rf'(?:{_DAILY_GOODS}|(?:新しい)?(?:カメラ|パソコン|スマホ|自転車))を(?:買う|買おう)'),
     r'(?:レビュー|口コミ|値段|価格|重さ)を(?:見た|見ました|確認した|確認しました|調べた|調べました|比べた|比べました)|'
     r'(?:レビュー|口コミ)を(?:読んだ|読みました)'),
    (_considering(_PREPARE), rf'{_UNDECIDED}|{_EAT}'),
    (_considering(rf'(?:今(?:すぐ)?|今日)?{_REPLY}(?:する|しよう)(?:か明日にする)?'),
     rf'{_UNDECIDED}|(?:まだ)?{_REPLY}(?:してい?ない|しなかった|した|保留した)|'
     r'下書き(?:だけ|を)書いた|(?:メール|メッセージ)を読み返した'),
    (r'(?:何も|なにも)したくなかった|(?:たまには)?(?:(?:一人|ひとり)で)?(?:のんびり|ゆっくり)したいな?',
     rf'{_STAY}|(?:カフェ|家|図書館)で本を読んだ|目覚ましをかけなかった'),
    (r'(?:思ったより|思っていたより|意外と)楽しかった', r'(?:久しぶりに)?(?:映画を(?:見た|観た)|旅行に行った|散歩した)'),
)
_DAILY_CHOICE_PATTERNS = tuple(
    (re.compile(_WHEN + '(?:' + state + ')'),
     re.compile(_WHEN + '(?:結局、?)?(?:一日中)?(?:' + event + r')[。！!]?'))
    for state, event in _DAILY_CHOICES)
_BOUNDARY = re.compile(r'(?:ので|から|けど|けれども?)、?$')


# A check can be the only recorded action. Keep it even when the writer
# has not decided. Never turn inspecting an option into choosing it.
_CHECKED_OPTIONS = (
    (rf'(?:(?:{_MEALS}|お昼)(?:は|を))?', r'(?:自炊する|自分で作る|家で作る|作る|お弁当にする)',
     r'(?:外食する|外で食べる|買って帰る|(?:スーパーで)?買う)',
     r'(?:(?:冷蔵庫(?:の中)?|食材|レシピ|献立|値段|価格|予算|メニュー)を(?:調べ|見|比べ|確認し)(?:た|ました)|'
     r'冷蔵庫(?:の中)?を開けた|'
     r'献立を考えた|スーパーに寄った|冷蔵庫(?:の中)?を(?:見て|確認して)|家族に聞いてから)',
     rf'(?:{_EAT}|(?:家|外)で(?:作った|食べた|食べることにした)|買って帰った)'),
    (r'(?:(?:家|駅|学校|職場)まで|帰りは)?', r'(?:歩く|歩いて行く|徒歩で行く)',
     r'(?:(?:電車|バス|地下鉄)に乗る|(?:バス|電車|地下鉄|自転車)で(?:行く|帰る))',
     r'(?:(?:(?:電車|バス|地下鉄)の)?(?:時刻表|運賃|時間)を(?:(?:見|調べ|確認し)(?:た|ました)|確認して)|'
     r'天気予報を見た|雨が降ってきたので)',
     rf'(?:{_TRAVEL}|{_WALK}|歩いた)'),
    (r'', r'(?:電車|地下鉄)で行く', r'バスで行く',
     r'(?:時刻表|運賃|所要時間)を(?:見た|調べた|比べた|確認した|確認して)',
     r'(?:電車|地下鉄|バス)(?:に乗った|で行った)'),
    (r'', r'(?:出かける|散歩する|散歩に行く)', r'(?:家で休む|家にいる|休む)',
     r'天気(?:予報)?を(?:調べた|見た|調べてみた|確認した|確認して)',
     rf'(?:{_OUT}|{_STAY})'),
    (r'', r'(?:掃除する|片付ける)', r'(?:明日にする|明日に回す)',
     r'予定を確認した', r'(?:(?:机の上|部屋|玄関)(?:だけ|を))?(?:片付けた|掃除した)|明日にした'),
)
_OPTION_END = rf'(?:{_OPEN_CHOICE}|かで(?:迷った|悩んだ)|か、?{_UNDECIDED})'
_OPTION_TIME = rf'(?:{_TIME}|今晩|明日|週末)(?:は|も|に)?、?'
_OPTION_PATTERNS = tuple(
    (re.compile(rf'(?:{_OPTION_TIME})?{prefix}(?:{left}か、?{right}|{right}か、?{left}){_OPTION_END}。?'),
     re.compile(rf'(?:{_OPTION_TIME})?(?P<check>{check})'
                rf'(?:(?:。|けど、?|、)?(?:結局、?)?(?:{outcome}|{_UNDECIDED}))?。?'),
     re.compile(rf'(?:{_OPTION_TIME})?(?:結局、?)?(?:{outcome}|{_UNDECIDED})。?'))
    for prefix, left, right, check, outcome in _CHECKED_OPTIONS)


def _decision_check(memo, action):
    # Reuse only the complete input match. The Piece still needs both
    # original fields, with its own actor, disclosure and literal checks.
    if len(memo) > 96 or len(action) > 96:
        return False
    from cocolon_meaning_experience_engine.emlis_question import _everyday_choice

    statement = memo.removesuffix('。')
    check = re.sub(rf'(?:。|けど、?|けれども?、?){_UNDECIDED}$', '', action.removesuffix('。'))
    if not statement or not check:
        return False
    if _everyday_choice(statement, check):
        return True
    # Only a written result establishes how the writer actually returned.
    travel = re.fullmatch(r'((?:(?:バス|電車)の)?時刻表を)確認してから、?歩いて帰った', check)
    if travel and check == action.removesuffix('。') and '歩くか' in statement and '帰' in statement:
        scene = _everyday_choice(statement, travel[1] + '確認した')
        return bool(scene and scene.daily_choice == 'travel')
    return False


def _considered_options(memo, action):
    if len(memo) > 96 or len(action) > 96:
        return False
    for thought, check, outcome in _OPTION_PATTERNS:
        if not thought.fullmatch(memo):
            continue
        if any(mode in action and mode not in memo for mode in ('電車', 'バス', '地下鉄')):
            return False
        if outcome.fullmatch(action):
            return True
        event = check.fullmatch(action)
        if event:
            remainder = action[event.end('check'):].removesuffix('。')
            # A connective requires an actual continuation. Two complete
            # sentences need a written boundary, even when the result is open.
            if event['check'].endswith(('て', 'ので', 'から')):
                return bool(remainder) and not remainder.startswith(('。', 'けど'))
            return not remainder or remainder.startswith(('。', 'けど', '、'))
    return False


# A complete first-person entry can span two fields. Keep qualifiers,
# destinations and every step verbatim. These topic pairs license no
# new words, predictions, or links between unrelated fragments.
_ROUTINE_DAY = r'(?:(?:月|火|水|木|金|土|日)曜日|平日|休日|今朝|昨夜|今日|昨日|一昨日|朝|今夜|昼休み|夕方)(?:は|も|に)?、?'
_ROUTINE_MEAL = rf'(?:{_MEALS}|朝ごはん|朝ご飯|昼ごはん|昼ご飯)'
_ROUTINE_SHOP = r'(?:コンビニ|スーパー|お弁当屋|駅の売店)'
# A transfer, getting off early or stopping to shop can be a single
# linked action. Match the complete chain, never just its first verb.
_STATION_LEG = r'(?:駅まで(?:歩いて|歩き|(?:バス|自転車|タクシー)で行(?:って|き))|(?:バス|自転車|タクシー)で駅まで行(?:って|き))'
_WALK_HOME = r'(?:(?:家|自宅)まで歩(?:いた|きました)|(?:家まで)?歩いて帰(?:った|りました))'
_ROUTINE_WAY = (
    r'(?:(?:駅|会社|職場|家|学校)から)?(?:家|自宅|駅|会社|職場|学校|バス停)まで'
    r'(?:歩(?:いた|いて(?:帰った|行った))|走った|(?:バス|タクシー|電車|自転車)で(?:行った|帰った))|'
    r'(?:バス|タクシー|電車|自転車|徒歩)で(?:帰った|行った)|歩いて帰った|'
    r'(?:バス|タクシー|電車|自転車)で(?:駅|会社|学校|家)まで(?:行った|帰った|行きました|帰りました)|'
    rf'{_STATION_LEG}、?(?:そこから)?(?:電車|地下鉄)(?:に乗(?:った|りました)|で(?:帰った|行った|帰りました|行きました))|'
    rf'(?:途中で|(?:一|ひと)駅(?:手)?前で)(?:電車を|バスを)?降りて、?(?:そこから)?{_WALK_HOME}')
_BOUGHT_FOOD = (
    rf'(?:お?弁当|お?惣菜|おにぎり|パン|{_ROUTINE_MEAL})を'
    r'(?:買った|買いました|買って(?:帰った|帰りました|済ませた|、?(?:家で|自宅で)?食べ(?:た|ました)))')
_ROUTINE_FOOD = (
    rf'(?:{_ROUTINE_MEAL}は)?(?:{_ROUTINE_SHOP}(?:で|に寄って、?))?{_BOUGHT_FOOD}|'
    r'スーパー(?:で|に寄って、?)食材を買って帰(?:った|りました)|'
    rf'(?:{_ROUTINE_MEAL}は)?(?:外で済ませた|外食した|外で食べた)|'
    rf'{_ROUTINE_SHOP}に寄(?:った|って、?(?:家で|自宅で)?{_ROUTINE_MEAL}を作った)|'
    rf'(?:家で|自宅で)?{_ROUTINE_MEAL}を(?:作った|作りました|作って、?(?:ゆっくり)?食べ(?:た|ました))')
_ROUTINE_TIME = (rf'(?:少し|ちょっと)?(?:{_EFFORT}|時間に余裕が(?:ありました|ありませんでした))|'
                 r'(?:仕事|授業)が(?:早く|定時で|予定より早く)終わった|定時で仕事が終わった|'
                 r'疲れが残ってい?た|(?:仕事|残業|会議)が長引いた|(?:(?:残業|仕事)で)?帰りが遅くなった')
# Common decisions about the same task can be split across the two fields.
# Match the *entire* event, including any alternative or uncompleted step.
# Forecasts, preparations and postponements are not evidence of completion.
_RAIN = (r'(?:(?:朝|昼|夕方|夜|午後)から|帰る途中で|帰り道で|帰りに)?'
         r'(?:雨|雪)が(?:降りそう(?:だった|でした)|降ってきた|降ってい?た|やまなかった|強かった)')
_DRYING = (r'(?:洗濯物|シーツ|タオル|布団)[をは](?:洗って、?)?(?:(?:部屋|室内|家の中|外|ベランダ)に干し(?:た|ました)|'
           r'(?:早めに|慌てて|急いで)?取り込(?:んだ|みました)|部屋干しにし(?:た|ました)|外に干せ(?:なかった|ませんでした))')
_HOME = r'(?:家|自宅)'
_STUDY_PLACE = rf'(?:近所の)?(?:図書館|カフェ|喫茶店|自習室)|{_HOME}|学校|職場'
_WORK_AT = rf'(?:(?:{_STUDY_PLACE})で|{_HOME}に(?:戻って|帰って)、?)'
_RECIPE = (r'(?:(?:レシピ|作り方)を(?:調べて|見て)、?)?'
           r'(?:食材|材料)(?:だけ|を)(?:買(?:った|いました|っておいた|っておきました)|(?:そろえ|揃え|用意し)(?:た|ました))')
_SURPLUS = r'(?:(?:冷蔵庫|家)に)?(?:昨日の|夕べの|昨夜の)?'
_KEEP_FOOD = r'(?:残り|余った分|残った分)[はを](?:小分けにして、?)?(?:冷凍し|冷蔵庫に入れ)(?:た|ました)'
_OUTING_PLAN = r'(?:(?:公園|近所|川沿い)を(?:走る|散歩する)|(?:散歩|買い物|映画)に行く)'

# Match the step actually taken, including a limit or a decision to wait.
# A saved draft and waiting for someone else's reply are distinct actions.
# No object or actor can be supplied by a free-text slot in these pairs.
_STEP = r'(?:(?:まずは?|ひとまず|とりあえず|結局|今日は)、?)?'
_TODO = r'(?:(?:今日|明日|今週|週末)(?:中に)?)?(?:やる|する|やらないといけない)こと'
_WHERE_TO_START = r'(?:何|なに)から(?:手を[つ付]け|始め)(?:たら|れば)(?:いい|良い)の?か'
_HOW_TO_REPLY = r'(?:何と|なんて|どう)返(?:したら|せば)(?:いい|良い)の?か'
_UNSURE = r'(?:(?:分|わ)か(?:らな(?:い|かった)|りませんでした)|迷(?:った|いました|っていた))'
_PHONE = r'(?:スマホ|スマートフォン|携帯)'
_STEP_COUNT = r'[一二三四五六七八九1-9１-９]'
_WRITTEN_STEP = (rf'{_TODO}を(?:(?:紙|ノート|手帳|メモ帳)に)?(?:書き出し|書き留め|メモし|整理し)(?:た|ました)|'
                 rf'{_TODO}を(?:{_STEP_COUNT}|ひと|ふた|みっ)つ(?:だけ)?に絞(?:った|りました)|{_TODO}に優先順位を[つ付]け(?:た|ました)')
_STEP_CONDITIONS = (
    (rf'{_WHERE_TO_START}{_UNSURE}|{_TODO}が(?:多すぎ|たくさんあっ)て(?:焦って(?:い?た|いました)|困ってい?た)|'
     rf'{_TODO}が多すぎ(?:た|ました)', _WRITTEN_STEP),
    (r'忘れ(?:そう(?:だった|でした)|たくなかった)|忘れないようにしたかった',
     rf'{_WRITTEN_STEP}|(?:(?:明日|今日|週末)の)?(?:持ち物|予定|買うもの|買い物リスト)を'
     r'(?:(?:紙|手帳|スマホ|カレンダー)に)?(?:メモし|書き出し|書き留め|記録し)(?:ておい|ておきまし|まし)?た'),
    (rf'{_REPLY}(?:急かし|せかし|催促し)たくなかった',
     r'(?:もう少し|もうちょっと|しばらく|明日まで)(?:返事を|返信を)?待(?:った|ちました|つことにし(?:た|ました))'),
    (rf'{_HOW_TO_REPLY}{_UNSURE}|(?:言い|伝え)たいことが(?:うまく|上手く)?まとま(?:らなかった|りませんでした)',
     rf'(?:返信|返事)を書いては消し(?:た|ました)|(?:返信の|返事の)?下書き(?:だけ|を)(?:残して|保存して)、?{_DISPATCH}'),
    (r'(?:(?:久しぶりに|また|もう一度)?(?:ピアノ|ギター|バイオリン|ベース)を弾きたくな(?:った|りました)|'
     r'(?:なかなか|まだ)?(?:最後まで|うまく)?弾け(?:なかった|ませんでした)|(?:少しずつ|だんだん)?弾けるようになって(?:きた|きました))',
     rf'(?:(?:好きな|お気に入りの|同じ)?曲を)?(?:{_STEP_COUNT}曲(?:だけ)?|最後まで(?:通して)?|通して|少しだけ)'
     r'弾(?:いた|きました|けた|けました|けなかった|けませんでした)|'
     r'(?:苦手な|難しい|難しかった)(?:ところ|部分)(?:だけ|を)(?:繰り返し|くり返し|もう一度)?練習し(?:た|ました)'),
    (r'(?:(?:読みかけの|読んでい?た)(?:本|漫画|小説)(?:の続き)?|続き)が気にな(?:った|りました|って眠れなかった)|'
     r'(?:途中で)?読むのをやめようか迷(?:った|いました)',
     rf'(?:寝る前に|今夜は)?(?:続きを|最後まで|あと{_STEP_COUNT}(?:章|ページ|話)(?:だけ)?)'
     r'読(?:んだ|みました|めた|めなかった|んでしまった|んでしまいました|むことにし(?:た|ました))'),
    (rf'(?:{_PHONE}の)?通知が気にな(?:った|りました|って集中でき(?:なかった|ませんでした))|'
     rf'(?:つい|寝る前に)?{_PHONE}を見てしま(?:う|った|います|いました)|'
     rf'(?:寝る前に)?{_PHONE}を(?:見る|使う|触る)時間を減らし(?:たい|たかった)',
     rf'(?:(?:作業|仕事|勉強)中は)?(?:(?:{_PHONE}の)?通知を(?:切(?:った|りました)|オフにし(?:た|ました))|'
     rf'{_PHONE}を(?:別の部屋|リビング|机の引き出し)に置(?:いた|きました)|'
     rf'(?:{_PHONE}を)?(?:ベッド|布団)から離れた(?:ところ|場所)で充電し(?:た|ました))'),
    (r'(?:いつもより|少し)?早く(?:目が覚め|起き|起きられ)(?:た|ました)',
     r'(?:今朝は|朝のうちに)?(?:散歩に(?:出(?:た|ました)|行(?:った|きました))|(?:近所を|公園を)?散歩し(?:た|ました))'),
    (r'(?:朝[はも])?(?:なかなか|すぐに)?起きられ(?:なかった|ませんでした)',
     r'(?:(?:目覚まし(?:時計)?|アラーム)を止めて、?)?(?:そのまま)?二度寝し(?:た|ました|てしまった|てしまいました)'),
    (r'(?:(?:明日|翌日)[はも]?)?(?:早起きし|早く起き)(?:たい|たかった)',
     r'(?:いつもより)?(?:早く|早めに)(?:布団|ベッド)に入(?:った|りました)'),
)


# Preserve the two written fields, including a forecast, a last-minute
# change of plan or a deliberately unsent message. Each pair only checks
# the writer's complete clauses. No inference about success or causality.
_PRECAUTION = r'(?:(?:念のために?|念の為に?|もしものために)、?)?'
_LATE = r'(?:(?:待ち合わせ|仕事|授業|集合時間|約束の時間|会議)に)?(?:遅れそう|間に合わなそう)(?:だった|でした)'
_ALTERNATIVE_MEAL = r'(?:疲れてい?た|時間がなかった|帰りが遅くなった|(?:仕事|残業)が長引いた)(?:ので|から)、?'
_WALK_DETOUR = (r'(?:(?:少し|ちょっと)?遠回りして|いつもと(?:違う|別の)道を(?:通って|歩いて))'
                r'、?(?:家に|自宅に)?帰(?:った|りました)')
_LATE_MESSAGE = r'(?:遅れる(?:ことを|と|旨を)|遅れそうだと)'
_LATE_TO = r'(?:職場|会社|学校)に'
_DAILY_DETAILS = (
    # Food left on hand and the dish made with it. Do not accept an
    # arbitrary substitution of a named ingredient or a different meal.
    *((rf'{_SURPLUS}{ingredient}が(?:余って|残って)(?:い?た|いました)',
       rf'(?:{_ROUTINE_MEAL}[はに])?(?:{recipe})(?:を作(?:った|りました)|にし(?:た|ました))')
      for ingredient, recipe in (
          ('(?:卵|玉子|たまご)', '卵焼き|玉子焼き|オムレツ|ゆで卵|卵スープ'),
          ('(?:キャベツ|もやし|野菜)', '野菜炒め|スープ|みそ汁|味噌汁'),
          ('(?:ご飯|ごはん)', 'チャーハン|炒飯|おにぎり|雑炊|お茶漬け'))),
    (r'(?:(?:食費|お金)を)?節約したかった|(?:明日|翌日)の朝は時間がなさそうだった',
     r'(?:朝のうちに|夜のうちに|前の晩に)?お?弁当を作(?:った|りました|って、?'
     r'(?:(?:職場|会社|学校)に)?持って(?:いった|行った|いきました|行きました))'),
    (rf'(?:自炊する|{_ROUTINE_MEAL}を作る)(?:予定|つもり)(?:だった|でした)',
     rf'(?:{_ALTERNATIVE_MEAL})?(?:{_ROUTINE_SHOP}(?:で|に寄って、?))?{_BOUGHT_FOOD}'),
    (rf'{_ROUTINE_TIME}', rf'(?:{_ROUTINE_MEAL}[はに])?(?:昨日の|残った|残りの)'
     r'(?:カレー|スープ|ご飯|ごはん|おかず)を温め(?:直し)?て、?食べ(?:た|ました)'),
    (rf'{_RAIN}|(?:雨|雪)が(?:降るかもしれない|降りそうだ)と思(?:った|いました)',
     rf'{_PRECAUTION}(?:(?:折りたたみ|折り畳み)?傘を(?:持って(?:家を出(?:た|ました)|出かけ(?:た|ました))|'
     r'(?:かばん|カバン|鞄|バッグ|リュック)に入れ(?:た|ました))|レインコートを着て出かけ(?:た|ました))'),
    (rf'(?:電車|バス|地下鉄)が(?:遅れて|止まって)(?:い?た|いました)|{_LATE}',
     rf'(?:先に|早めに)?(?:{_LATE_TO}{_LATE_MESSAGE}|{_LATE_MESSAGE}(?:{_LATE_TO})?)'
     r'(?:連絡し|電話し|伝え)(?:た|ました)'),
    (rf'{_REPLY}(?:急かし|せかし|催促し)たくなかった',
     rf'(?:{_MESSAGE}|催促の{_MESSAGE})を送らずに、?(?:しばらく|もう少し)?待(?:った|ちました)'),
    (rf'(?:{_REPLY}する|{_MESSAGE}を送る)か(?:どうか)?迷(?:った|いました|ってい?た)',
     rf'(?:{_MESSAGE}を)?下書き(?:に|として)保存したまま、?(?:まだ)?'
     r'(?:送らなかった|送れなかった|送[りれ]ませんでした|送ってい?ない|送っていません)'),
    (r'天気が(?:よ|良)かった|(?:少し|ちょっと)?気分を(?:変え|切り替え)たかった|'
     r'(?:少し|ちょっと)?気分転換(?:を)?したかった', _WALK_DETOUR),
)

_TASK_CONDITIONS = (
    *_DAILY_DETAILS,
    (rf'{_RAIN}|(?:(?:朝|昼|夕方|夜|午後)から)?風が強かった|(?:よく)?晴れてい?た|天気が(?:良|よ)かった', _DRYING),
    (rf'{_RAIN}|傘を(?:忘れ(?:た|ました)|持ってい?(?:なかった|ませんでした))',
     r'(?:(?:コンビニ|駅|売店)で)?(?:傘を買(?:った|いました)|雨が(?:やむ|止む)まで待(?:った|ちました)|雨宿りし(?:た|ました))'),
    (r'(?:雨|雪)が(?:やんだ|止んだ|上がった)', rf'{_WALK_HOME}|{_WALK}|{_OUT}|{_ROUTINE_WAY}|'
     rf'(?:寄り道せずに|まっすぐ){_WALK_HOME}'),
    (rf'(?:{_STUDY_PLACE})(?:では?|だと)(?:なかなか|あまり)?集中でき(?:なかった|ませんでした)|'
     rf'(?:{_STUDY_PLACE})が(?:混んでい?た|閉まってい?た|騒がしかった)|(?:静かな場所で)?集中したかった',
     rf'{_WORK_AT}(?:(?:課題|宿題|作業|勉強|仕事|レポート)を進め(?:た|ました)|(?:資料|レポート|原稿)を書(?:いた|きました)|'
     r'(?:勉強|作業)し(?:た|ました)|(?:本|小説)を読(?:んだ|みました))'),
    (r'(?:静かな場所|静かなところ|落ち着ける場所)で(?:本を読み|読書し)たかった',
     rf'{_WORK_AT}(?:本を読(?:んだ|みました)|読書し(?:た|ました))'),
    (rf'{_SURPLUS}野菜が(?:残って|余って)(?:い?た|いました)',
     rf'(?:残りの|余った|残った)?野菜で(?:スープ|カレー|炒め物|おかず|みそ汁|味噌汁)を作(?:った|りました)|{_KEEP_FOOD}'),
    (r'(?:ご飯|ごはん)を炊きすぎ(?:てしまっ)?た|(?:おかず|カレー|スープ)を作りすぎ(?:てしまっ)?た',
     _KEEP_FOOD),
    # A second named dish must be the same one. No substitutions.
    *((rf'{_SURPLUS}{food}が(?:余って|残って)(?:い?た|いました)',
       rf'(?:{_ROUTINE_MEAL}[はに])?(?:残りの)?{food}を'
       rf'(?:温め(?:直し)?(?:た|ました)|(?:温め(?:直し)?て、?)?食べ(?:た|ました))|{_KEEP_FOOD}')
      for food in ('カレー', 'スープ', 'ご飯', 'ごはん', 'おかず')),
    (r'(?:明日|翌日)の朝(?:は|に)?(?:ゆっくりしたかった|余裕を持ちたかった)',
     r'(?:寝る前に|夜のうちに|前の晩に)?(?:朝食|朝ごはん|朝ご飯|お弁当)の(?:準備|下ごしらえ)を(?:し|済ませ)(?:た|ました)'),
    (r'(?:(?:週末|休みの日|明日|休日)に)?(?:まとめて作ろうと思った|作り置きをしたかった|'
     r'(?:パン|お菓子|ケーキ|クッキー)を(?:焼き|作り)たかった)',
     rf'(?:作り置きの)?{_RECIPE}|(?:レシピ|作り方)を調べ(?:た|ました)'),
    (r'映画を(?:見|観)に行(?:く(?:つもり|予定)(?:だった|でした)|きたかった)',
     rf'(?:上映(?:時間|時刻)|開演)に間に合(?:わなかった|いませんでした|わず、?{_HOME}で映画を(?:観|見)(?:た|ました))'),
    (r'(?:本屋|書店|スーパー|図書館|パン屋)に(?:寄り|行き)たかった',
     r'(?:閉店(?:時間|時刻)?|閉館(?:時間|時刻)?)に間に合(?:わなかった|いませんでした)'),
    (rf'{_OUTING_PLAN}(?:予定|つもり)(?:だった|でした)',
     rf'(?:(?:でも|結局|ところが)、?)?(?:{_RAIN}|風が強かった)(?:ので|から)、?'
     r'(?:(?:明日|来週|週末|別の日)に延期し|中止し|やめ)(?:た|ました)'),
)
_ROUTINE_CONDITIONS = (
    (_ROUTINE_TIME, rf'{_ROUTINE_WAY}|{_ROUTINE_FOOD}|(?:昼休みに)?(?:少し|ちょっと)?(?:寝た|仮眠を取った)'),
    (r'(?:時間が(?:なかった|足りなかった)|寝坊した|寝坊してしまった|起きるのが遅くなった)',
     r'(?:朝食|朝ごはん|朝ご飯)を(?:食べずに|抜いて)(?:家を出た|出かけた|出勤した)'),
    (r'(?:(?:朝|昼|夕方)から)?(?:雨|雪)が(?:降ってい?た|降ってきた|やまなかった|強かった)|(?:夕方|夜)になっても(?:雨|雪)がやまなかった|'
     r'荷物が(?:多かった|重かった)|(?:電車|バス)が(?:遅れていた|止まっていた)',
     rf'{_ROUTINE_WAY}|傘を(?:さして(?:歩いて)?(?:帰った|行った)|持って(?:家を出た|出かけた)|'
     r'(?:さして|持って(?:家を出て)?|買って)、?(?:駅|家|学校|会社)まで歩(?:いた|きました))'),
    (r'(?:少しでも)?(?:(?:交通費|電車代|バス代|タクシー代)を節約したかった|運動不足が気になっていた|'
     r'運動不足を解消したかった|(?:早く|急いで)(?:家に)?帰りたかった)', _ROUTINE_WAY),
    (r'(?:明日|翌日)(?:は|も)?朝が早い|(?:明日|翌日)の朝が早い',
     r'(?:いつもより)?(?:早く|早めに)(?:お?風呂に入って、?)?寝た'),
    (r'(?:一人|ひとり)で(?:ゆっくり|のんびり)したかった|気分を(?:切り替え|変え)たかった|'
     r'(?:朝から)?頭がいっぱいだった',
     r'(?:公園を一周し(?:た|て、?ベンチで(?:少し)?休んだ)|外の空気を吸いに行った|(?:カフェ|喫茶店)に寄って、?(?:コーヒー|お茶)を飲んだ)'),
    (r'(?:(?:食費|お金)を)?節約したかった', _ROUTINE_FOOD),
)
# Match the whole action. A pause does not imply feeling calmer, and
# skipping dinner preparation does not mean the person skipped dinner.
_REST_CONDITIONS = (
    (r'(?:(?:気持ち|心|気分)を落ち着かせたかった|落ち着きたかった|緊張し(?:てい?)?た|落ち着かなかった)',
     r'深呼吸(?:を)?して、?(?:少し|ちょっと|しばらく)?(?:休んだ|休みました|休憩した|休憩しました|横になった|横になりました)'),
    (r'疲れ(?:てい?)?た|眠かった|しんどかった|(?:仕事|残業)が長引いた',
     rf'{_MEALS}を(?:作らずに|作らないで)、?(?:早めに|そのまま)?(?:寝た|寝ました|横になった|横になりました)'),
    (r'(?:気分|調子|体調)が(?:よかった|良かった)|気分転換(?:を)?したかった|気分を変えたかった',
     r'外に出て、?(?:近所を|公園を|家の周りを)?(?:少し|ちょっと|ゆっくり)?(?:散歩した|散歩しました|歩いた|歩きました)'),
    (r'体調が(?:悪かった|よくなかった)|疲れ(?:てい?)?た',
     r'(?:早めに(?:仕事|作業|練習)を|(?:仕事|作業|練習)を早めに)切り上げて、?(?:家に|自宅に)?帰(?:った|りました)'),
    (r'(?:(?:明日|仕事|学校)のことを考えると)?(?:不安|心配)だった|緊張し(?:てい?)?た',
     r'(?:なかなか|あまり|ほとんど|全然)?(?:眠れ|寝つけ|寝付け)(?:なかった|ませんでした)'),
)


def _routine_patterns(conditions, lead=r'(?:帰りに|帰り道に|仕事帰りに|昼休みに)?'):
    return tuple(
        (re.compile(rf'(?:{_ROUTINE_DAY})?(?:{reason})'),
         re.compile(rf'{lead}(?:{event})。?'))
        for reason, event in conditions)


_TASK_PAIRS = _routine_patterns(_TASK_CONDITIONS) + _routine_patterns(_STEP_CONDITIONS, _STEP)
_ROUTINE_PAIRS = _TASK_PAIRS + _routine_patterns(_ROUTINE_CONDITIONS) + tuple(
    (re.compile(rf'{_MOOD_LEAD}(?:{state})'), re.compile(rf'(?:{event})。?'))
    for state, event in _REST_CONDITIONS)


def _continuation_key(memo):
    """Return a lookup form only. Never rewrite the published predicate."""
    part = memo.removesuffix('、')
    if part.endswith('くて'):
        return part[:-2] + 'かった'
    if part.endswith('んで'):
        return part[:-1] + 'だ'
    if part.endswith('で'):
        return part[:-1] + 'だった'
    # A reported statement (元気だって) is not an authored state.
    if part.endswith('て') and not part.endswith('だって'):
        return part[:-1] + 'た'


def _routine_pair(memo, action):
    # Both sets of closed pairs can span a field break. Keep the complete
    # written link, including negation or indecision, only if the original
    # action also matches that particular state.
    # A self-reference or final exclamation does not change the activity.
    # Use stripped keys for matching only. Keep both original fields intact.
    memo = memo.strip(' 　\r\n')
    action = action.strip(' 　\r\n')
    speaker = _DIARY_SELF.match(memo)
    actor = _DIARY_SELF.match(action)
    if speaker and actor and speaker[1] != actor[1]:
        return None
    thought = memo[speaker.end():] if speaker else memo
    event_text = action[actor.end():] if actor else action
    event_text = re.sub(r'[！!]\Z', '。', event_text)
    # The field break can be inside a clause. Validate the author's whole
    # state and its own event, and preserve both fields verbatim. Do not
    # turn a separate statement or a quotation into a causal clause.
    def daily_clause(state):
        return (len(memo) <= 96 and len(action) <= 96
                and not re.search(r'[。！？!?]', state)
                and _daily_pair(state, event_text))

    if key := _continuation_key(thought):
        if (any(reason.fullmatch(key) and event.fullmatch(event_text) for reason, event in _ROUTINE_PAIRS)
                or daily_clause(key) or (len(memo) <= 96 and _daily_choice(key, event_text))):
            return (memo + action,)
    contrast = re.search(r'(?:のに|のですが)、?$', thought)
    join = contrast or _BOUNDARY.search(thought)
    state = thought[:join.start()] if join else re.sub(r'[。！!]\Z', '', thought)
    if join and daily_clause(state):
        return (memo + action,)
    pairs = _TASK_PAIRS if contrast else _ROUTINE_PAIRS
    if any(reason.fullmatch(state) and event.fullmatch(event_text) for reason, event in pairs):
        return (memo + action,) if join else (memo, action)


def _daily_choice(memo, action):
    if len(memo) > 96 or len(action) > 96:
        return False
    join = _BOUNDARY.search(memo)
    statement = memo[:join.start()] if join else memo.removesuffix('。')
    return any(thought.fullmatch(statement) and result.fullmatch(action)
               for thought, result in _DAILY_CHOICE_PATTERNS)


_CHOICE_TIME = re.compile(r'^(?:一昨日|昨日|今日|今朝|昨夜|今夜|前回|今回|先週|今週|先日|その日|翌日|別の日|次の日)(?:は|も|に)?、?')
_REASON_BREAK = re.compile(r'(?:ので|から)、?')
_PURPOSE_ACTION = re.compile(
    r'(?P<why>気分転換|体力づくり|体力作り|健康|運動|ストレス解消|息抜き|勉強|仕事|趣味|試験対策|リフレッシュ|節約)のために、?'
    r'(?P<what>(?:近所を|公園を|河川敷を)?(?:散歩した|走った|歩いた)|'
    r'(?:本|小説|新聞|雑誌)を読んだ|音楽を聴いた|自転車に乗った|(?:昼食|夕食|お弁当)を作った)')


def _completed_choice(sentence):
    # Compare only the two original clauses. The time word remains visible.
    body = _CHOICE_TIME.sub('', sentence, count=1).removesuffix('。')
    if purpose := _PURPOSE_ACTION.fullmatch(body):
        return purpose['why'], purpose['what']
    parts = _REASON_BREAK.split(body)
    if len(parts) == 2 and (_daily_choice(*parts) or _routine_pair(*parts)):
        return tuple(parts)


def _parallel_choices(memo, action):
    # A repeated condition can lead to two outcomes, and the same outcome
    # can have two reasons. Keep each association and the original boundary.
    if memo.count('。') != 1:
        return
    first, tail = memo.split('。')
    separate = not tail
    if not separate and not re.search(r'(?:ので|から|のために)、?$', tail):
        return
    left = _completed_choice(first)
    right = _completed_choice(tail + action)
    if left and right and (left[0] == right[0]) != (left[1] == right[1]):
        return (memo, action) if separate else (memo + action,)



# A place chosen for an activity and a plan moved to another place can
# straddle the field boundary. Compare the full object and verb, including
# a written decision not to do it or an inability to do it. These forms are
# lookup keys only, never text to be inserted into the published account.
_PLACE_VERBS = {
    '読んだ': ('読む', '読み', r'読(?:まなかった|めなかった|みませんでした|めませんでした)'),
    '食べた': ('食べる', '食べ', r'食べ(?:られ)?(?:なかった|ませんでした)'),
    '弾いた': ('弾く', '弾き', r'弾(?:かなかった|けなかった|きませんでした|けませんでした)'),
    'した': ('する', 'し', r'(?:し|でき)(?:なかった|ませんでした)'),
    '書いた': ('書く', '書き', r'書(?:かなかった|けなかった|きませんでした|けませんでした)'),
    '休んだ': ('休む', '休み', r'休(?:まなかった|めなかった|みませんでした|めませんでした)'),
}
_PLACE_CONTRAST = re.compile(r'(?:(?:のだ|んだ)?(?:けど|けれども?)|のに|(?:のです|んです)?が)、?$')
_VENUE_PREFIX = re.compile(r'^(?:近く|近所|いつも)の(?=喫茶店|カフェ|図書館|公園|自習室|練習室|スタジオ|体育館|食堂)')
_PLACE_CHANGE = re.compile(
    r'(?:満席だった|空いていなかった|席が(?:なかった|空いていなかった)|混んでい?た|'
    r'閉まってい?た|休館日だった|予約が取れなかった|集中できなかった|'
    r'騒がしかった|風が強かった|雨が降って(?:い?た|きた))(?:ので|から)、?'
    r'(?:(?:結局|今日は|今回は)、?)?(?P<result>[^。、「」\r\n]{2,54})。?')


def _activity_location(memo, action):
    # Reuse the place and activity vocabulary on the two literal fields.
    # Never use an inferred map, or borrow an event from a different entry.
    from cocolon_meaning_experience_engine.cores.analysis import activity_places as places

    if not (1 <= len(memo) <= 96 and 1 <= len(action) <= 96):
        return False
    thought = _CHOICE_TIME.sub('', memo, count=1)
    if places._WANT_LINK.search(thought):
        thought = re.sub(r'^(?:少しでも|もう少し)(?=涼しい|静かな|暖かい)', '', thought)
        action = _VENUE_PREFIX.sub('', action, count=1)
        return bool(places._AT.fullmatch(action.removesuffix('。')) and places.read(thought + action))
    boundary = _PLACE_CONTRAST.search(thought)
    if not boundary or not (change := _PLACE_CHANGE.fullmatch(action)):
        return False
    intention = thought[:boundary.start()]
    if not (planned := places._AT.fullmatch(_VENUE_PREFIX.sub('', intention, count=1))):
        return False
    result = change['result']
    actual = places._AT.fullmatch(_VENUE_PREFIX.sub('', result, count=1))
    if actual and places._place_key(actual['place']) == places._place_key(planned['place']):
        return False
    for obj, plain, polite in places._ACTIVITIES:
        if plain not in _PLACE_VERBS:
            continue
        verb, stem, negative = _PLACE_VERBS[plain]
        match = re.fullmatch(rf'({obj})(?:{verb}(?:つもり|予定)(?:だった|でした)|{stem}たかった(?:です)?)',
                             planned['activity'])
        if match:
            if actual:
                return actual['activity'] in (match[1] + plain, match[1] + polite)
            return bool(re.fullmatch(re.escape(match[1]) + negative, result))
    return False


# A change of transport is not a change of destination. Compare the
# written legs, including cancellations, before keeping the whole account.
_TRIP_MODE = r'(?:電車|バス|地下鉄|自転車|タクシー|車|徒歩)'
_TRIP_TARGET = r'(?:駅|会社|職場|学校|家|自宅|図書館|公園|スーパー|買い物|会場|お店|空港)'
_TRIP_LEG = re.compile(
    rf'(?:(?P<before>{_TRIP_TARGET})(?:まで|に|へ))?'
    rf'(?:(?P<mode>{_TRIP_MODE})で|(?P<foot>歩いて))?'
    rf'(?:(?P<after>{_TRIP_TARGET})(?:まで|に|へ))?'
    r'(?P<verb>行く|帰る|歩く|行きたい|帰りたい|歩きたい|行った|帰った|歩いた|行きました|帰りました|歩きました)')
_TRIP_CANCELLED = re.compile(
    rf'(?:(?P<target>{_TRIP_TARGET})(?:まで|に|へ)は?)?'
    r'(?P<verb>行(?:かなかった|けなかった|きませんでした|けませんでした)|帰(?:らなかった|れなかった|りませんでした|れませんでした))')
_TRIP_PLAN = re.compile(
    r'(?:(?P<plan>.+(?:行く|帰る|歩く))(?:(?:つもり|予定)(?:だった|でした)|と思って(?:いた|いました))|'
    r'(?P<wish>.+(?:行き|帰り|歩き)たかった)(?:です)?|(?P<volition>.+(?:行こ|帰ろ|歩こ))うと思って(?:いた|いました))')
_TRIP_CHANGE = re.compile(
    r'(?:(?:雨|雪)が降って(?:い?た|きた)|暗くなった|荷物が(?:重かった|多かった)|'
    r'風が強かった|(?:道が)?混んでいた|渋滞していた|時間がなかった|疲れていた|'
    r'(?P<schedule>運休だった|乗り遅れた)|(?P<bus>最終バスに乗り遅れた|終バスを逃した)|'
    r'(?P<transit>電車|地下鉄|バス)が(?:止まって|遅れて)(?:い?た)|'
    r'(?P<flat>パンクしていた)|(?P<taxi>つかまらなかった))(?:ので|から)、?'
    r'(?:(?:結局|そこで|今日は|今回は)、?)?(?P<result>[^。、「」\r\n]{2,48})。?')


def _trip_leg(words, *, plan):
    leg = _TRIP_LEG.fullmatch(words)
    if not leg or (leg['before'] and leg['after']):
        return None
    destination = leg['before'] or leg['after']
    verb = leg['verb']
    if plan != verb.endswith(('く', 'る', 'たい')):
        return None
    if verb.startswith('歩'):
        if not destination or leg['mode'] or leg['foot'] or not words.startswith(destination + 'まで'):
            return None
        return '徒歩', destination, '帰' if destination in ('家', '自宅') else '行'
    mode = leg['mode'] or ('徒歩' if leg['foot'] else None)
    return (mode, destination, verb[0]) if mode else None


# A named replacement is different from an unexplained mismatch between
# destinations. A partial leg must keep the original journey's direction.
_TRIP_WEATHER = r'(?:(?:雨|雪)が降って(?:い?た|きた)|風が強かった|天気がよかった)'
_NEW_PLACE = rf'(?:{_TRIP_TARGET}|カフェ|コンビニ|本屋)'
_RETARGET = re.compile(
    rf'(?:(?:(?P<closed>{_NEW_PLACE})が)?(?:休館日だった|休みだった|閉まっていた|満席だった)|'
    rf'{_TRIP_WEATHER})(?:ので|から)、?'
    rf'(?:代わりに、?(?:{_TRIP_MODE}で|歩いて)?(?:近くの)?(?P<visit>{_NEW_PLACE})(?:に|へ|まで)行(?:った|きました)|'
    rf'行き先を(?:近くの)?(?P<choice>{_NEW_PLACE})に変え(?:た|ました))。?')
_PARTIAL_TRIP = re.compile(
    rf'(?:{_TRIP_WEATHER}|暗くなった|荷物が(?:重かった|多かった)|(?:道が)?混んでいた|'
    r'渋滞していた|疲れていた|運動したかった|(?P<flat>パンクした)|'
    r'(?P<transit>電車|地下鉄|バス)が(?:止まって|遅れて)い?た)(?:ので|から)、?'
    r'(?:(?P<segment>途中から|一駅分だけ)|(?P<stop>途中|一駅手前|一駅前)で'
    r'(?:(?P<exit>電車|地下鉄|バス)を)?降りて、?(?:そこから|残りは)?)'
    r'(?P<leg>[一-龥々ぁ-んァ-ヴー]{2,36})。?')


def _rerouted_trip(words, planned, action):
    if move := _RETARGET.fullmatch(action):
        # The original plan need not specify transport for a venue change.
        if planned:
            _, destination, direction = planned
            if direction != '行':
                return False
        elif bare := re.fullmatch(rf'({_NEW_PLACE})(?:に|へ|まで)行(?:く|きたい)', words):
            destination = bare[1]
        else:
            return False
        replacement = move['visit'] or move['choice']
        return (destination not in (None, '買い物', replacement) and replacement != '買い物'
                and move['closed'] in (None, destination))

    if not planned or not (part := _PARTIAL_TRIP.fullmatch(action)):
        return False
    mode, destination, direction = planned
    if ((part['flat'] and mode not in ('自転車', '車'))
            or part['transit'] not in (None, mode) or part['exit'] not in (None, mode)
            or (part['stop'] and mode not in ('バス', '電車', '地下鉄'))
            or ((part['stop'] or part['segment']).startswith('一駅') and mode not in ('電車', '地下鉄'))):
        return False
    if ride := re.fullmatch(r'(タクシー|バス|電車|地下鉄)に乗(?:った|りました)', part['leg']):
        return part['segment'] == '途中から' and ride[1] != mode
    leg = _trip_leg(part['leg'], plan=False)
    if not leg or leg[0] == mode or leg[2] != direction:
        return False
    return (leg[1] in (None, destination)
            or (not destination and direction == '帰' and leg[1] in ('家', '自宅')))


def _changed_trip(memo, action):
    if not (edge := _PLACE_CONTRAST.search(memo)):
        return False
    thought = _CHOICE_TIME.sub('', memo[:edge.start()], count=1)
    intent = _TRIP_PLAN.fullmatch(thought)
    if not intent:
        return False
    words = intent['plan']
    if intent['volition']:
        words = intent['volition'][:-1] + ('る' if intent['volition'].endswith('帰ろ') else 'く')
    if intent['wish']:
        words = intent['wish'].removesuffix('たかった') + 'たい'
    planned = _trip_leg(words, plan=True)
    if _rerouted_trip(words, planned, action):
        return True
    if not planned or not (change := _TRIP_CHANGE.fullmatch(action)):
        return False
    mode, destination, direction = planned
    if ((change['transit'] and mode != change['transit'])
            or (change['schedule'] and mode not in ('電車', 'バス', '地下鉄'))
            or (change['bus'] and mode != 'バス') or (change['taxi'] and mode != 'タクシー')
            or (change['flat'] and mode not in ('自転車', '車'))):
        return False
    result = change['result']
    if cancelled := _TRIP_CANCELLED.fullmatch(result):
        return direction == cancelled['verb'][0] and destination == cancelled['target']
    actual = _trip_leg(result, plan=False)
    if not actual or mode == actual[0] or direction != actual[2]:
        return False
    return destination == actual[1] or (not destination and direction == '帰' and actual[1] in ('家', '自宅'))


def _weather_and_travel(memo, action):
    # Preserve both paragraphs as written. Never interleave dates or
    # invent a reason for taking different routes on different days.
    weather = r'(?:(?:雨|雪)が降ってい?た|晴れてい?た|曇ってい?た|天気が(?:良|よ)かった)'
    def two_days(text, pattern):
        return re.fullmatch(rf'昨日は(?:{pattern})。今日は(?:{pattern})。', text)
    return two_days(memo, weather) and two_days(action, _ROUTINE_WAY)


# The same attempt can be written before a feeling or at the start of
# the action. Recognize it once, without inferring a successful outcome.
_REVISED_ITEMS = {
    '書き直し': ('原稿', '企画書', '提案書', '報告書', 'レポート', '作文', '手紙', '文章', '論文',
             '資料', '発表資料', 'プレゼン資料', 'スライド', '課題', '宿題'),
    '描き直し': ('図', '絵', 'イラスト', '作品', 'ポスター'),
    '撮り直し': ('写真', '動画'),
}
_WORK_ITEM = '|'.join(item for group in _REVISED_ITEMS.values() for item in group)
_WORK_RETRY = (r'(?:何度も|何回も|もう一度|繰り返し|毎日|何日も)?'
               r'(?P<retry>書き直し|描き直し|作り直し|撮り直し|やり直し|手直しし|修正し|見直し|練習し|挑戦し|失敗し)')
_WORK_REACTION = (r'(?:(?:少し|ちょっと|とても|すごく|本当に)?'
                  r'(?:(?:うれし|嬉し|悔し)(?:い|かった)(?:です)?|ほっとし(?:た|ました)|'
                  r'安心し(?:た|ました)|自信がつ(?:いた|きました)|達成感があった)|'
                  r'自分でも驚いた|初めて一人でできた|やっとできて(?:うれしい|嬉しい))')
_WORK_THOUGHT = re.compile(
    rf'(?:{_WORK_RETRY}(?:(?P<link>て|たけど|たけれども?|たのに)、?|'
    rf'(?:た|ました)(?:(?:から|ので)、?{_WORK_REACTION})?)|'
    rf'(?P<stopped>途中で(?:やめ|諦め)たくなったけど、?)|最初はうまくいかなかった|{_WORK_REACTION})')
_WORK_OUTCOME = re.compile(
    rf'(?:(?:今日は|今回は|今度は)、?)?(?:{_WORK_RETRY}(?:て|たけど|たけれども?)、?)?'
    r'(?:(?:やっと|ようやく|ついに|初めて|締め切りまでに|締切までに|期限までに)、?)?'
    rf'(?:(?P<item>{_WORK_ITEM})(?:が完成し|を(?:提出し|提出でき|完成させ|仕上げ))|'
    r'(?P<performance>(?:(?:(?:苦手だった|何度も練習した|練習していた)?曲|ピアノ|ギター|バイオリン)を)?'
    r'(?:人前で)?(?:最後まで)?弾け|(?:人前で(?:最後まで)?|最後まで)(?:話せ|演奏でき))|'
    r'(?P<sport>(?:最後まで|ゴールまで)(?:走れ|泳げ)|逆上がりができ)|'
    r'(?P<problem>(?:苦手だった|難しかった)?問題を(?:自分で|一人で)?解け)|'
    r'(?P<meal>(?:夕飯|夕食|晩ごはん)を作(?:れ|っ(?=た)|り(?=ました)))|(?P<done>完成し))'
    r'(?P<ending>た|ました|なかった|ませんでした)')


def _work_progress(memo, action):
    thought = _WORK_THOUGHT.fullmatch(re.sub(r'[。！!]$', '', memo))
    if not thought or not (outcome := _WORK_OUTCOME.fullmatch(action.removesuffix('。'))):
        return None
    join = thought['link'] or thought['stopped']
    if join and memo.endswith(('。', '！', '!')):
        return None
    if thought['retry'] and outcome['retry']:
        return None
    retry = thought['retry'] or outcome['retry']
    if retry in _REVISED_ITEMS and outcome['item'] not in _REVISED_ITEMS[retry]:
        return None
    if retry in ('作り直し', '手直しし') and not (outcome['item'] or outcome['meal']):
        return None
    if retry in ('修正し', '見直し') and not outcome['item']:
        return None
    if retry == '練習し' and not (outcome['performance'] or outcome['sport']):
        return None
    if outcome['done'] and retry != 'やり直し':
        return None
    if ('できた' in memo or 'できて' in memo) and outcome['ending'] in ('なかった', 'ませんでした'):
        return None
    return (memo + action,) if join else (memo, action)


def _recognized_work(memo, action):
    """Use only the two complete saved clauses, never the follow-up answers."""
    from cocolon_meaning_experience_engine import recognized_work
    from cocolon_meaning_experience_engine.piece_source import _ROLE

    thought = re.sub(r'[。！!]$', '', memo)
    event = action.removesuffix('。')
    # The attempt may modify the work itself. Require the actual object
    # to fit the verb before reading the remainder as a passive report.
    modifier = re.match(r'(?:何度も|何回も|何日も)(書き直し|描き直し|撮り直し)た', event)
    if modifier:
        event = event[modifier.end():]
    # The single-field parser is not evidence for a second field.
    if not thought or not event or '\n' in thought or '\r' in thought:
        return False
    reading = recognized_work.parse(thought, event)
    if not reading:
        return False
    if modifier and (reading.thought['effort'] or reading.event['work'] not in _REVISED_ITEMS[modifier[1]]):
        return False
    # Remove only the matched grammatical role spans for this actor
    # check. The public safety checks still see the complete original.
    def outside_role(match, group):
        if not match[group]:
            return match[0]
        start, end = match.span(group)
        return match[0][:start] + match[0][end:]
    rest = outside_role(reading.thought, 'partner')
    if reading.thought['effort']:
        rest = re.sub(r'^何(?:(?:度|回|日|時間)も|度か)', '', rest, count=1)
    rest += outside_role(reading.event, 'who' if reading.event['who'] else 'by')
    return not (_ACTOR_OR_CONTROL.search(rest) or re.search(_ROLE, rest))


# Keep a short reflection with its occasion as two independent paragraphs.
# These are complete public-source patterns. Never use the observation's
# question, answers or prediction about why the writer felt something.
_OTHER_PARTY = r'(?:友人|友達|同僚|先輩|後輩|上司|先生|母|父|兄|姉|家族)'
_FIRST_STEP = r'(?:(?:今日|今回)は?、?)?(?:初めて|やっと|ようやく)?'
_OWN_STEP = _FIRST_STEP + r'(?:自分から)?'
_JOY = r'(?:うれし|嬉し)(?:い|かった)(?:です)?'
_RELIEF = r'(?:ほっと|ホッと|安心)(?:した|しました)'
_DEGREE = r'(?:ちょっと|少し|すごく|とても|本当に)?'
_HELPED_TASK = r'(?:片[づ付]け|準備|作業|掃除|引っ越し|料理|荷造り|資料作り|会場設営)を'
_MOMENT_PAIRS = tuple((re.compile(thought), re.compile(event)) for thought, event in (
    (_OWN_STEP + rf'(?:言え|伝えられ|話せ)(?:た|ました)(?:のが{_JOY})?',
     r'(?:(?:今まで|これまで|いつもは)黙ってい?た(?:けど|けれども?)、?)?'
     + _OWN_STEP + rf'(?:{_OTHER_PARTY}に)?(?:自分の)?(?:意見|考え|気持ち|希望|提案|思い)を'
     r'(?:伝えた|伝えました|話した|話しました|言った|言いました|言えた|言えました)'),
    (_OWN_STEP + rf'(?:声をかけ|話しかけ)(?:られ)?(?:た|ました)(?:のが{_JOY})?',
     rf'(?:(?:練習|授業|仕事|会議|活動)の(?:前|後)(?:に|で)?、?)?(?:自分から)?'
     rf'(?:新しく入った人|初めて会った人|初めて来た人|{_OTHER_PARTY})に(?:声をかけ|話しかけ)(?:た|ました)'),
    (_OWN_STEP + rf'誘え(?:た|ました)(?:のが{_JOY})?',
     rf'(?:自分から)?{_OTHER_PARTY}を(?:映画|食事|お茶|散歩|旅行|ライブ|買い物|練習)に誘(?:った|いました|えた|えました)'),
    (_FIRST_STEP + rf'(?:一人|ひとり)で(?:でき|出来|やり切れ|やりきれ)(?:た|ました)(?:のが{_JOY})?',
     r'(?:(?:パン|クッキー|ケーキ|お菓子)を(?:焼いた|焼きました|作った|作りました)|'
     r'(?:夕食|料理|お弁当|発表資料|資料|動画)を作(?:った|りました)|'
     r'(?:発表|運転|演奏|料理|準備|買い物)を?し(?:た|ました))'),
    (rf'{_DEGREE}(?:{_JOY}|{_RELIEF})',
     _FIRST_STEP + r'(?:一人|ひとり)で(?:発表|演奏|運転|料理|準備|買い物|説明)(?:が|も)?でき(?:た|ました)'),
    (rf'{_DEGREE}(?:{_JOY}|{_RELIEF})',
     r'(?:(?:ずっと|前から|以前から)読みたかった|探してい?た)(?:本|絵本|小説|漫画)を'
     r'(?:(?:図書館|図書室)で)?(?:借りられ|読め|見つけ)(?:た|ました)'),
    (rf'{_DEGREE}(?:{_RELIEF}|(?:寂し|さびし|さみし)(?:い|かった)(?:です)?)',
     r'(?:ずっと|よく|昔から)(?:通ってい?た|利用してい?た|行ってい?た)'
     r'(?:(?:喫茶店|カフェ|お店|本屋|書店|食堂)が閉店|(?:図書館|映画館|美術館)が閉館)し(?:た|ました)'),
    (r'(?:ただ|まずは?)?話を聞いてほしかった(?:です)?',
     rf'{_OTHER_PARTY}に(?:相談したら|話したら)、?(?:すぐに?)?(?:アドバイス|助言|提案)を(?:された|されました|もらった|もらいました)'),
    # The other person can be the helper only in an explicit benefit to
    # the writer. A named helper or a second party never fits this pair.
    (r'手伝ってもらえるとは?思っていなかった(?:です)?',
     rf'(?:{_HELPED_TASK}{_OTHER_PARTY}が|{_OTHER_PARTY}が(?:{_HELPED_TASK})?)手伝ってくれ(?:た|ました)'),
))


def _written_moment(memo, action):
    # One terminal mark is part of the original account. Ignore it only
    # for matching. Questions, quotations and a second sentence never fit.
    thought = re.sub(r'[。！!]\Z', '', memo)
    event = re.sub(r'[。！!]\Z', '', action)
    return any(left.fullmatch(thought) and right.fullmatch(event) for left, right in _MOMENT_PAIRS)


# A reply to an invitation belongs to the same account, including a hold,
# a changed answer or a counterproposal. Check the whole sequence before
# selecting either field. Never complete a quote or infer an attendance.
_INVITE_TIME = r'(?:今日|今夜|明日|今度|今週|来週|週末|[月火水木金土日]曜日?)'
_INVITE_EVENT = r'(?:食事|ランチ|飲み会|お茶|ご飯|ごはん|夕食|夕飯|映画|買い物|散歩|旅行|ライブ|コンサート|展示会|練習|遊び)'
_INVITED = re.compile(
    rf'(?:(?:私|わたし|僕)は、?)?{_OTHER_PARTY}(?:から|に)(?:(?:(?:{_INVITE_TIME}の)?{_INVITE_EVENT}に|'
    rf'「(?:{_INVITE_TIME}に?、?)?(?:一緒に)?(?:{_INVITE_EVENT}に行こう|映画を見に行こう|'
    rf'遊ぼう|弾こう|練習しよう)」と)誘われ|「{_INVITE_TIME}、?空いてる[?？]」と聞かれ)(?:た|ました)')
_CHECK_ITEM = (r'(?:自分の予定|予定表?|カレンダー|予算|旅費|料金|上映時間|終演(?:予定)?時刻|'
               r'終電(?:の時刻)?|帰りの電車(?:の時刻)?)')
_CHECK_DETAILS = rf'{_CHECK_ITEM}(?:と{_CHECK_ITEM})?を(?:確認し|調べ|確かめ)'
_INVITE_CONSIDERATION = re.compile(rf'{_CHECK_DETAILS}(?:た|ました)|行きたかった|迷った')
_REPLY_TIMING = re.compile(r'(?:翌日|次の日|翌朝(?!が)|その後|あとで|後で|あとから|後から|結局)、?')
_REPLY_BASIS = re.compile(
    rf'(?:{_CHECK_DETAILS}て(?:から)?|{_CHECK_DETAILS}たら間に合いそうだったので|'
    r'予定が重なっていることに気づいて|(?:予定が変わった|予定が空いた|予定が重なった|'
    r'用事があった|翌朝が早かった|明日は朝が早い|間に合うか心配だった|'
    r'すぐには決められなかった)(?:ので|から))、?')
_REPLY_WORDS = (r'(?:やっぱり|やはり)?(?:今回は)?(?:行く|行ける|行きたい|行けない|参加する|'
                r'参加できない|うん|予定を確認してから返事をするね)')
_INVITE_REPLY = re.compile(
    rf'(?:今回は)?(?:断った|断りました|(?:「{_REPLY_WORDS}」|{_REPLY_WORDS})(?:と|って)'
    r'(?:答え|伝え|返し|返事を?し|伝え直し)(?:た|ました))')
_COUNTERPROPOSAL = re.compile(rf'代わりに(?:{_INVITE_TIME}|別の日)を提案し(?:た|ました)')


def _invitation_and_reply(memo, action):
    if not (1 <= len(memo) <= 96 and 1 <= len(action) <= 96):
        return False
    first, *context = memo.removesuffix('。').split('。')
    if not _INVITED.fullmatch(first) or not all(_INVITE_CONSIDERATION.fullmatch(c) for c in context):
        return False
    # Reuse the observation reader's choice, deferral and refusal
    # vocabulary, after checking the inviter and activity independently.
    from cocolon_meaning_experience_engine.emlis_question import (
        _HELD_ACTION, _OUTING_PAUSE, _OUTING_REPLY, _PASS_OUTING, _REPLY_TIMING as timing,
    )
    ordinary = re.compile(rf'(?:{_OUTING_PAUSE})?(?:{timing})?(?:{_OUTING_REPLY}|{_PASS_OUTING})')
    lines = action.removesuffix('。').split('。')
    if len(context) + len(lines) > 4:
        return False
    last = None
    for index, line in enumerate(lines):
        line = re.sub(r'^(?:私|わたし|僕)は、?', '', line)
        if _COUNTERPROPOSAL.fullmatch(line):
            return last == 'decline' and index == len(lines) - 1
        if _INVITE_CONSIDERATION.fullmatch(line):
            if index == len(lines) - 1:
                return False
            continue
        later = _REPLY_TIMING.match(line)
        if later:
            line = line[later.end():]
        elif last is None:
            line = re.sub(r'^(?:最初は|その場では|すぐに(?!は)|いったん|一旦)、?', '', line)
        line = re.sub(r'^行きたかった(?:けど|が|けれども?)、?', '', line)
        basis = _REPLY_BASIS.match(line)
        if basis:
            line = line[basis.end():]
        if last and not (later or basis and line.lstrip('「').startswith(('やっぱり', 'やはり'))):
            return False
        if (_HOLD_ACTION.fullmatch(line) or re.fullmatch(_HELD_ACTION, line.removeprefix('今は'))
                or re.fullmatch(r'(?:すぐには返事をせず、?)?(?:一晩|少し)考えることにした', line)):
            last = 'held'
        elif _INVITE_REPLY.fullmatch(line) or ordinary.fullmatch(line):
            last = 'decline' if line.startswith(('断', '今回は断')) else 'answered'
        else:
            return False
    return bool(last)


# With one unnamed requester and one task, the writer can explicitly
# change their reply or name the smaller part they finished. A second
# person performing the task or a second task must not inherit that reply.
_WORK_REQUEST = re.compile(
    rf'{_OTHER_PARTY}(?:から|に)(?P<task>手伝い|休日出勤|残業|代役|当番|'
    r'(?:原稿|資料|書類|報告書)の(?:確認|修正|見直し))を頼まれ(?:た|ました)。')
_INITIAL_REPLY = re.compile(
    r'(?:その場では|最初は|いったん|一旦|一度)、?(?P<answer>断った|引き受けた)(?:。|(?:けど|けれども?|が)、?)')
_REVISION = re.compile(
    r'(?:(?:自分の)?(?:仕事|作業)が終わらなかったので|予定が変わったので|'
    r'(?:家族|上司)と相談して(?:から)?|予定を確認して(?:から)?)、?'
    r'(?:(?:翌日|翌朝|その後|結局|やっぱり)、?)?(?P<answer>断った|引き受けた)。')
_PART_FINISHED = re.compile(
    r'(?:全部|すべて)は(?:難しかった|無理だった)ので、?'
    r'(?:(?:最初|初め)の[一二三](?:枚|ページ|段落)|一部|前半|後半)だけ(?:を)?'
    r'(?P<work>確認した|修正した|見直した)。')


def _work_request_outcome(memo, action):
    request = _WORK_REQUEST.fullmatch(memo)
    if not request:
        return False
    first = _INITIAL_REPLY.match(action)
    if first:
        final = _REVISION.fullmatch(action[first.end():])
        return bool(final and first['answer'] != final['answer'])
    part = _PART_FINISHED.fullmatch(action)
    return bool(part and request['task'].endswith('の' + {
        '確認した': '確認', '修正した': '修正', '見直した': '見直し',
    }[part['work']]))


def _exchange_and_reaction(memo, action):
    """Recognize the two original fields, never a response or a reinterpretation."""
    if not (1 <= len(memo) <= 96 and 1 <= len(action) <= 96):
        return False
    if _invitation_and_reply(memo, action) or _work_request_outcome(memo, action):
        return True
    # Either field may contain the writer's reaction. Test complete roles
    # in both directions but always publish in the order actually saved.
    return _reaction_to_exchange(memo, action) or _reaction_to_exchange(action, memo)


def _reaction_to_exchange(memo, action):
    from cocolon_meaning_experience_engine import mixed_relief, offered_words, receiving_news, spoken_words, waiting_reply
    from cocolon_meaning_experience_engine.piece_source import _ROLE

    if _recognized_work(memo, action) or _written_moment(memo, action):
        return True
    if not re.fullmatch(r'[一-龥々ぁ-んァ-ヴー、。「」]+', memo + action):
        return False
    thought, event = memo.removesuffix('。'), action.removesuffix('。')
    # Only a leading, case-marked party in a fully matched exchange can
    # be the person the writer heard from, spoke to, met or is waiting for.
    # Leave the public role, feeling and safety checks on the full source.
    role = re.match(rf'(?:{spoken_words._PERSON})(?=から|に|と|を)', event)
    rest = thought + event[role.end() if role else 0:]
    if _ACTOR_OR_CONTROL.search(rest) or re.search(_ROLE, rest):
        return False
    # Both feelings can belong to the same ending or cancellation. Only
    # parse the original fields, never the reasons supplied in later turns.
    if receiving_news._parse(thought, event) or mixed_relief._parse(thought, event):
        return True
    if not role:
        return False
    if re.fullmatch(r'喜んでもらえて(?:嬉し|うれし)(?:い|かった)(?:です)?', thought):
        return bool(re.fullmatch(r'に(?:手紙|プレゼント|贈り物|花束)を渡(?:した|しました)', event[role.end():]))
    if offered_words._OFFER.fullmatch(event):
        return bool(offered_words.reading(thought, event)[0])
    if waiting_reply._PENDING.fullmatch(thought) or waiting_reply._WORRIED.fullmatch(thought):
        if waiting_reply._SENT.fullmatch(event):
            return True
        topic = waiting_reply._TOPIC.fullmatch(event)
        return bool(topic and topic['invite'])
    if spoken_words._LONGER.fullmatch(thought):
        return bool(spoken_words._MET.fullmatch(event))
    # A reference to the tone requires the words actually spoken.
    if any(pattern.fullmatch(thought) for pattern in (spoken_words._SPOKE, spoken_words._UNSURE, spoken_words._TONE)):
        said = spoken_words._SAID.fullmatch(event)
        return bool(said and said['to'] and not said['after'])
    return False


def _diary_outcome_blocks(memo, action, *, grouped=False):
    """Match a separately recorded event without deciding whether the writer succeeded."""
    from piece_v2_generation import _DIARY_TASKS, _diary_outlook_comparison

    # A paragraph boundary can separate the two clauses of a comparison.
    # Only the literal reader can group several lines into one visible block.
    if not 1 <= len(memo) <= 160 or not action:
        return None
    if attempt := _intent_and_outcome(memo, action):
        return attempt
    if len(action) > 97:
        return None
    if outing := anonymous_outing_blocks(memo, action):
        return outing
    if corrected := _rechecked_action(memo, action):
        return corrected
    if message := _message_progress(memo, action):
        return message
    if purchase := _stock_change(memo, action):
        return purchase
    if progress := _work_progress(memo, action):
        return progress
    if _considered_options(memo, action) or _decision_check(memo, action) or _exchange_and_reaction(memo, action):
        return memo, action
    if _daily_choice(memo, action):
        return (memo + action,) if _BOUNDARY.search(memo) else (memo, action)
    if _weather_and_travel(memo, action):
        return memo, action
    if _activity_location(memo, action) or _changed_trip(memo, action):
        return (memo + action,)
    # Compare two sentences as a contrast only when the author supplied
    # the link. The reading form must never replace either source block.
    if memo.endswith('。') and (link := re.match(r'(?:でも|だけど|けれども?|しかし)、?', action)):
        left, right = memo[:-1] + 'けど、', action[link.end():]
        if _activity_location(left, right) or _changed_trip(left, right):
            return memo, action
    if routine := _routine_pair(memo, action):
        return routine
    if comparison := _parallel_choices(memo, action):
        return comparison
    if _reply_continuation(memo, action):
        return memo, action
    if _daily_pair(memo, action):
        return memo, action
    if experience := _state_and_activity(memo, action):
        return experience
    if not re.fullmatch(r'[一-龥々ぁ-んァ-ヴー、]+。?(?:\r?\n)*', action):
        return None
    if _reflection_and_event(memo, action):
        return memo, action
    paragraphs = [s for s in re.split(r'\r?\n', memo) if s]
    if not paragraphs or (not grouped and len(paragraphs) > 2):
        return None
    # A wish and the writer's surrounding states need the same reading
    # with or without a paragraph break. Never splice partial words.
    if (len(paragraphs) > 1 and all(p.endswith('。') for p in paragraphs)
            and _wish_with_context(''.join(paragraphs), action.rstrip('\r\n'))):
        return (*paragraphs, action.rstrip('\r\n'))
    event = _RESULT.sub('', action.rstrip('\r\n').removesuffix('。'), count=1)
    prefix = _PREFIX.match(event)
    obj = prefix['object']
    if obj not in _DIARY_TASKS:
        return None
    activity, _ = _DIARY_TASKS[obj]
    if not re.fullmatch(_TASK_PAST[activity], event[prefix.end():]):
        return None
    # The thought must name the object independently. A trial, actual
    # outcome, inability or decision not to act keeps its original words.
    lines = [line for part in paragraphs for line in part.removesuffix('。').split('。')]
    if _diary_outlook_comparison(lines, required_object=obj):
        return (*paragraphs, action.rstrip('\r\n'))
    wish = _desire(lines[0] + '。') if len(lines) == 1 else None
    if wish and wish[:2] == (obj, activity[:-1]):
        return (*paragraphs, action.rstrip('\r\n'))
    return _diary_after_activities(paragraphs, action, obj, activity)


def _written_link(memo, action):
    from piece_v2_generation import _SHORT_MEMO_JOIN

    if '。' in memo[:-1] or len(memo.removesuffix('。')) > 96:
        return _wish_with_context(memo, action)
    if memo.endswith('。'):
        if _same_attempt(memo, action) or _wish_with_context(memo, action):
            return True
        link = re.match(r'(?:だから|そのため)(?!、)|(?:でも|だけど|けれども?)、?', action)
        return bool(link and _personal_clause(memo[:-1]) and _past_event(action[link.end():]))
    link = _SHORT_MEMO_JOIN.search(memo)
    return bool(link and _personal_clause(memo[:link.start()]) and _past_event(action))


def _help_recipient_pair(memo, action):
    # Only the initial recipient of a full first-person request/offer is
    # accounted for here. Keep checking the original text for bound roles.
    from cocolon_meaning_experience_engine.emlis_question import _DECISION_SELF, _everyday_choice
    from cocolon_meaning_experience_engine.piece_source import _ROLE

    if not (1 <= len(memo) <= 96 and 1 <= len(action) <= 96):
        return False
    who = re.match(_DECISION_SELF + rf'(?:友達|友だち|{_ROLE})(?=に|の力に|を)', memo)
    if not who:
        return False
    scene = _everyday_choice(memo.removesuffix('。'), action.removesuffix('。'))
    if not scene or scene.daily_choice not in ('ask_help', 'offer_help'):
        return False
    rest = memo[who.end():] + re.sub(r'^(?:作業の)?様子を', '', action, count=1)
    return not (_ACTOR_OR_CONTROL.search(rest) or re.search(_ROLE, rest))


def linked_diary_fields(source, *, grouped=False):
    """Return exactly two safe saved strings, or leave selection unchanged."""
    from cocolon_meaning_experience_engine.piece_source import (
        _ROLE, _role_bindings, _saved_field_bounds, _selected_feeling_bindings,
    )
    from piece_v2_generation import PieceSourceSnapshot

    if type(source) is not PieceSourceSnapshot or source.saved_original_json is None:
        return None
    try:
        _, parts, fields = _saved_field_bounds(source)
        if len(fields) != 2:
            return None
        memo, action = parts
        # 何もしない is a closed negative, not an unknown subject. Require
        # an independently supported full pair, never waive the action check.
        # Restrict the lexical exceptions to a closed state + event
        # pair. Elsewhere 何 can introduce a question and 様 a name.
        # A family member may be the recipient of the writer's question,
        # never the actor. Only this full meal decision has that reading.
        family_check = (action.startswith('家族に聞いてから') and _considered_options(memo, action)
                        and not _ACTOR_OR_CONTROL.search(memo + action.removeprefix('家族に聞いてから')))
        # Only a frequency in a fully matched draft can use 何 here.
        rewrite_count = (re.search(r'何(?:度|回)も', action) and _message_progress(memo, action)
                         and not _ACTOR_OR_CONTROL.search(memo + re.sub(r'何(?:度|回)も', '', action, count=1)))
        repeated_work = ('何' in source.original_text and _work_progress(memo, action)
                         and not _ACTOR_OR_CONTROL.search(re.sub(r'何(?:度|回|日)も', '', source.original_text)))
        empty_handed = ('何も買わずに' in action and _stock_change(memo, action)
                        and not _ACTOR_OR_CONTROL.search(memo + action.replace('何も買わずに', '', 1)))
        # Indirect questions about the first step or the wording of a
        # reply are complete thoughts. Require their matching action.
        uncertainty = (re.search(r'何から|何と', memo) and _routine_pair(memo, action)
                       and not _ACTOR_OR_CONTROL.search(re.sub(rf'{_WHERE_TO_START}|{_HOW_TO_REPLY}', '', memo, count=1) + action))
        # Recognise the same closed negative with its written connective.
        # Never exempt another 何, an attributed action or a disclosure.
        choice = (_continuation_key(memo) if memo.removesuffix('、').endswith('何もしたくなくて') else memo)
        recipient = _help_recipient_pair(memo, action) or _exchange_and_reaction(memo, action)
        if (not recipient and not family_check and not rewrite_count and not repeated_work
                and not anonymous_outing_blocks(memo, action)
                and not uncertainty and not empty_handed
                and _ACTOR_OR_CONTROL.search(source.original_text) and not (
                (_daily_pair(memo, action) or _daily_choice(choice, action)
                 or (re.search(r'何となく|何だか', memo) and _state_and_activity(memo, action)))
                and not _ACTOR_OR_CONTROL.search(re.sub(r'何となく|何だか|模様替え|何もしたくな(?:かった|くて)', '', source.original_text))) and not (
                _QUIET_THOUGHT.fullmatch(memo) and not _ACTOR_OR_CONTROL.search(action)
                and _reflection_and_event(memo, action))):
            return None
        if not recipient and re.search(_ROLE, source.original_text):
            return None
        if not (_diary_outcome_blocks(memo, action, grouped=grouped) or (
                re.fullmatch(r'[一-龥々ぁ-んァ-ヴー、。]{1,160}', memo)
                and re.fullmatch(r'[一-龥々ぁ-んァ-ヴー、]{1,96}。', action)
                and _written_link(memo, action))):
            return None
        _selected_feeling_bindings(source, (), ())
        if _role_bindings(source.original_text) or review_piece_source_text(source.original_text).decision != 'unchanged':
            return None
        check_existing_detectors(source.original_text)
        return memo, action
    except PieceContractError:
        return None


def needs_literal_continuation(pair):
    """The ordinary source plan cannot read this boundary in isolation."""
    return (not pair[0].endswith('。') or pair[1].startswith(('そのまま', 'そのため'))
            or _wish_with_context(*pair) or _diary_outcome_blocks(*pair) is not None)


def _literal_artifact(blocks):
    from cocolon_meaning_experience_engine.piece_v1c import PieceArtifact

    text = '\n\n'.join(blocks)
    if review_piece_source_text(text).decision != 'unchanged':
        return None
    check_existing_detectors(text)
    artifact = PieceArtifact(blocks, text, hashlib.sha256(text.encode()).hexdigest(),
                             'short_essay', ('short_essay',))
    validate_candidate_text(artifact.content_payload())
    return artifact


def saved_diary_continuation(source):
    """Rebuild the same sentence or pair at generation and independent review."""
    pair = linked_diary_fields(source)
    if pair is None or not needs_literal_continuation(pair):
        return None
    if lines := _diary_outcome_blocks(*pair):
        return _literal_artifact(lines)
    return _literal_artifact(pair if pair[0].endswith('。') else (''.join(pair),))


# Only a separately complete, affirmative event with a different object
# and predicate can be left out. Do not accept arbitrary verbal nouns here:
# 訂正した and 撤回した can change the meaning of the preceding sentence.
_DISTINCT_EVENT = re.compile(
    rf'(?:{_TIME}(?:から|は|に)?、?)?(?P<object>{_OBJECT})を'
    r'(?:[一-龥々](?:[いっし]た|[いん]だ)|[見寝着煮]た|(?:散歩|掃除|洗濯|仕事|料理)し(?:た|ました))。')


def _independent_event(text, kept, obj):
    from piece_v2_generation import _ROUTINE_ACTIVITY, _shares_diary_term

    if _shares_diary_term(kept, text) or _shares_diary_term(text, kept):
        return False
    event = _DISTINCT_EVENT.fullmatch(text)
    if event:
        return obj != event['object']
    return bool(_ROUTINE_ACTIVITY.fullmatch(text.removesuffix('。')))


_WORK_PERIOD = re.compile(
    rf'(?:{_TIME}(?:から|は|に)?、?)?(?:残業(?:を)?した|仕事をした|働いた|'
    r'(?:仕事|会議|打ち合わせ)が(?:長引いた|延びた))。')


_CONTRAST = re.compile(r'(?:でも|けど|けれども?|だけど|しかし|それでも)、?(?:結局、?|実際は、?)?')


def _contrasted_outcome(memo, wish, obj, events):
    """Read both sides of a written contrast. Never extract the result alone."""
    from piece_v2_generation import _ROUTINE_ACTIVITY

    if len(events) != 2:
        return False
    earlier, result = events
    link = _CONTRAST.match(result)
    if not link:
        return False
    # A missed wish is a contrast in its own right. For a completed
    # attempt, require an explicit concession about a work constraint.
    if not result.endswith('なかった。') and not (
            result.startswith('それでも') and _WORK_PERIOD.fullmatch(earlier)):
        return False
    # Check the literal predicate after exactly one connective. A second
    # pointer or a change of speaker cannot supply a missing participant.
    attempt = result[link.end():]
    if _RESULT.match(attempt) or not _same_attempt(wish, attempt):
        return False
    if memo != wish and not _wish_with_context(memo, attempt):
        return False
    # Distinct objects may share a verb (a different drink, for example).
    # Two versions of the same event could instead be a correction.
    event = _DISTINCT_EVENT.fullmatch(earlier)
    if event:
        first = event['object'].removeprefix('お')
        target = obj.removeprefix('お')
        return first not in target and target not in first
    return bool(_WORK_PERIOD.fullmatch(earlier) or _ROUTINE_ACTIVITY.fullmatch(earlier[:-1]))


def _matching_outcome(memo, action):
    """Keep a unique outcome and any necessary context, without inferring why it happened."""
    from piece_v2_expression import _DEPENDENT_START

    if (not re.fullmatch(r'[一-龥々ぁ-んァ-ヴー、。]{1,159}。', memo)
            or not re.fullmatch(r'(?:[一-龥々ぁ-んァ-ヴー、]{1,96}。){2,3}', action)):
        return None
    events = [words + '。' for words in action[:-1].split('。')]
    # Only the author's own states may surround a wish. Retain them all.
    wish = memo[:-1].rsplit('。', 1)[-1] + '。'
    if wish != memo:
        wish = re.sub(r'^(?:でも|だけど|けれども?)、?', '', wish)
    desire = _desire(wish)
    if not desire:
        return None
    # An intransitive result needs a concrete predicate. Never treat a
    # missing direct object (e.g. 読んだ) as evidence of which one it was.
    if not desire[0] and desire[1] not in ('寝', '帰', '休', '歩', '眠'):
        return None
    if desire[0] and _contrasted_outcome(memo, wish, desire[0], events):
        return action
    matches = [i for i, event in enumerate(events) if _same_attempt(wish, event)]
    if len(matches) != 1:
        return None
    index = matches[0]
    outcome = events[index]
    if (len(events) == 2 and index == 1 and not desire[0]
            and desire[1] in ('寝', '帰', '休', '眠')
            and _WORK_PERIOD.fullmatch(events[0]) and outcome.endswith('なかった。')
            and (memo == wish or _wish_with_context(memo, outcome))):
        # Leave both sentences intact. In particular, do not insert a
        # causal connector or turn an inability into a deliberate choice.
        return action
    # An adversative or pointer cannot be detached from an earlier event.
    if (outcome.startswith(('その', 'それ')) or (index and _DEPENDENT_START.search(outcome))
            or (memo != wish and not _wish_with_context(memo, outcome))):
        return None
    if any(not _independent_event(event, memo + outcome, desire[0])
           for i, event in enumerate(events) if i != index):
        return None
    return outcome


def saved_wish_and_matching_outcome(source):
    """Retain the whole memo and its unique complete event, with no model input."""
    from cocolon_meaning_experience_engine.piece_source import (
        _ROLE, _role_bindings, _saved_field_bounds, _selected_feeling_bindings,
    )

    try:
        _, parts, fields = _saved_field_bounds(source)
        if len(fields) != 2:
            return None
        memo, action = parts
        outcome = _matching_outcome(memo, action)
        if (not outcome
                or _ACTOR_OR_CONTROL.search(source.original_text) or re.search(_ROLE, source.original_text)
                or _role_bindings(source.original_text)
                or review_piece_source_text(source.original_text).decision != 'unchanged'):
            return None
        _selected_feeling_bindings(source, (), ())
        check_existing_detectors(source.original_text)
        if source.original_text != memo + '\n\n' + action:
            return None
        return _literal_artifact((memo, outcome))
    except PieceContractError:
        return None
