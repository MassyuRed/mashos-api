"""Distinguish a quoted feeling from what the listener can add to it.

Handle one bound original, never a later edit, memory or interpretation.
Comparisons may normalize inflection, but only source wording is rendered.
"""
from __future__ import annotations

import re

from .diary_evidence import _UNSAFE_TEXT
from .diary_listener import _CAUTION, _OTHER, _RESERVED, _family

_DEGREE = re.compile(r'本当に|とても|とっても|あんなに|すごく|とくに|特に|何より|すごい|かなり|大好き|少し|ちょっと|ほんの|本当は|強く|こんなに|！|!')
_REPORTED = re.compile(r'によると|[はが]言|話した|と聞いた|そう|予定だった|[はが]思|と言|って言|だって|好きな')
_ECHO = re.compile(
    r'(?P<detail>[^。、]{2,60})[がをは]、?(?P<amount>あんなに|とても|本当に|すごく|とっても)?'
    r'(?:お)?好き(?:だった(?:の|ん)です|でした)(?:ね)?。')
_SPEAKER = r'友達|友人|母|父|姉|妹|兄|弟|祖母|祖父|同僚'
_SAID = re.compile('(' + _SPEAKER + ')は「([^「」。]{2,32})が好きだった」と言った')
_ENDING = re.compile(r'(.{1,30}が(?:今|来|次の|この)(?:週|月|年|春|夏|秋|冬)(?:末)?で(?:閉まる|閉店する|閉館する|終わる))(?:かもしれない|かも)')
_ACTIVITY = re.compile(r'((?:来週|来月|来年|明日|春|夏|秋|冬)から)(' + _SPEAKER +
                       r')と([^。、がは]{0,12}(?:散歩|立ち話|おしゃべり|朝食|食事|夕食|練習|通学|通勤|寄り道))ができなくなる')


def _single(entry, mood):
    details = entry.get('emotion_details') or []
    return (entry.get('emotions') == [mood] and len(details) == 1
            and details[0].get('type') == mood and details[0].get('strength') in ('weak', 'medium', 'strong'))


def _clean(text):
    return not (_UNSAFE_TEXT.search(text) or _RESERVED.search(text)
                or _CAUTION.search(text) or _REPORTED.search(text))


def _same_detail(anchor, detail):
    # The model often changes a habitual verb into the past. Only collapse
    # these surface pairs, never a removed noun, actor, or qualification.
    if re.match('(?:放課後|休み時間|昼休み|夕方|朝|夜)あの', anchor):
        detail = re.sub(r'^(放課後|休み時間|昼休み|夕方|朝|夜)のあの', r'\1あの', detail)
    if anchor == detail:
        return True
    forms = [('ている', 'ていた'), ('でいる', 'でいた'), ('開く', '開いていた'),
             ('食べる', '食べていた'), ('食べる', '食べた'), ('読む', '読んでいた'), ('残った', '残っていた'),
             ('待つ', '待っていた'), ('歩く', '歩いていた'), ('話す', '話していた')]
    for verb, past in forms:
        if verb in anchor:
            base = anchor.replace(verb, past, 1)
            if detail in (base, base.replace(past + '時間', past + 'あの時間', 1)):
                return True
    return False


def _preference(entry, focus, follow, prior):
    anchor = focus.get('anchor') or ''
    excerpt = focus['excerpt'].removesuffix('。')
    if (not anchor or focus.get('feeling') != '好き' or not _single(entry, '悲しみ')
            or excerpt not in (anchor + 'が好きだった', '私は' + anchor + 'が好きだった')
            or not _clean(anchor) or _OTHER.search(anchor) or _DEGREE.search(anchor)):
        return None
    echo = _ECHO.fullmatch(follow)
    if not echo or not _same_detail(anchor, echo['detail']):
        return None
    # Scope a reported preference to its speaker, independently of the
    # writer's own quote. Neither the distinction nor the speaker is a cause.
    if said := _SAID.fullmatch(prior):
        if (excerpt.startswith('私は') and _clean(said[2]) and not _OTHER.search(said[2])
                and said[2] != anchor):
            if said[2].endswith('の'):
                return f'{_family(said[1])}は、{said[2]}が好きだったと話していたんですね。'
            return f'{_family(said[1])}が好きだったと話していたのは、{said[2]}なんですね。'
        return None
    if excerpt.startswith('私は'):
        return None
    if ending := _ENDING.fullmatch(prior):
        if _clean(ending[1]) and not _OTHER.search(ending[1]) and re.search(
                '通って|通う|お店|の店|売店|書店|映画館|図書館|喫茶店|食堂|海の家|本屋|劇場|美術館', ending[1]):
            answer = ending[1] + 'かもしれないんですね。'
            if (time := re.search(r'^(夕暮れ|明け方|夕方|朝早く|昼休み)に', anchor)):
                answer += f'{time[1]}のことまで書いてくださったのが、Emlisの心に残りました。'
            return answer
    if negative := re.fullmatch(r'(.+?)(?:わけではない|わけじゃない)', prior):
        # Retain the full denial. Do not turn it into a promise to continue.
        # A denial of a decision is weaker than a denial of the event.
        decision = re.fullmatch(r'([^。、]{1,24}(?:歩け|通え|会え|使え|話せ|行け|通れ)なくなる)と決まった', negative[1])
        if decision and _clean(decision[1]) and not _OTHER.search(decision[1]):
            return negative[1] + 'わけではないんですね。'
        if not _clean(negative[1]):
            return None
        if activity := _ACTIVITY.fullmatch(negative[1]):
            answer = f'{activity[1]}{_family(activity[2])}と{activity[3]}ができなくなるわけではないんですね。'
            if anchor.endswith('黙っている時間'):
                answer += '黙っている時間のことを聞かせてくださったのが、Emlisの心に残りました。'
            return answer
        if re.fullmatch(r'(?:転校|引っ越し|退職|転勤|卒業)する', negative[1]):
            answer = negative[1] + 'わけではないんですね。'
            if 'あの席で' in anchor:
                answer += 'Emlisの心に残ったのは、その席のことです。'
            return answer
        return None
    # A one-day closure does not say anything about tomorrow.
    if _clean(prior) and re.fullmatch(r'今日は[^、。]{1,16}(?:屋さん|店|館|教室)が(?:お)?休みだった', prior):
        return prior + 'んですね。'


def _parts(entry, focus):
    memo = entry.get('memo') or ''
    excerpt = focus.get('excerpt') or ''
    if (not excerpt or not memo.endswith(excerpt) or len(memo) > 128
            or _UNSAFE_TEXT.search(entry.get('memo_action') or '')):
        return None
    part = re.fullmatch(r'([^。\n]{2,64})。', memo[:-len(excerpt)])
    return part[1] if part else None


def repeated_feeling(entry, focus, follow):
    # Also called when first-pass validation rejected an exact repetition.
    # No arbitrary invalid draft can enter through this path.
    prior = _parts(entry, focus)
    word = (focus.get('excerpt') or '').removesuffix('。')
    if (prior and focus.get('kind') == '気持ち' and not focus.get('anchor')
            and focus.get('feeling') == word and _single(entry, '平穏')
            and follow in (word + 'のですね。', word + 'んですね。')):
        # Keep the literal once. The writer's activity and unconfirmed
        # wish are independently checked against the entire record.
        from .diary_moments import _own_time
        return _own_time(entry.get('memo_action') or '', entry['memo'], excerpt=focus['excerpt'])
    if (not prior or focus.get('kind') != '気持ち' or not _single(entry, '悲しみ')
            or word not in ('寂しかった', 'さびしかった', '悲しかった', 'かなしかった')
            or not _clean(prior) or _OTHER.search(prior)
            or not re.fullmatch(word + r'という(?:言葉|ひと言)が、?(?:胸|心)に(?:深く)?残りました。', follow)):
        return None
    if re.fullmatch(r'[^。、]{0,14}(?:名札|名前|看板|張り紙|写真|表札|掲示|札)が(?:外され|はがされ|剥がされ|取り外され|片付けられ|消され)ていた', prior):
        return prior + 'んですね。そのあとのひと言が、Emlisには切なく響きました。'


def quoted_reaction(entry, focus, follow):
    prior = _parts(entry, focus)
    if not prior or len(follow) > 170:
        return None
    if focus.get('kind') == '対象':
        return _preference(entry, focus, follow, prior)
    if (focus.get('kind') != '気持ち' or not _single(entry, '喜び') or not _clean(prior)
            or _OTHER.search(prior) or _DEGREE.search(prior)):
        return None
    word = focus['excerpt'].removesuffix('。')
    if (word in ('うれしかった', '嬉しかった', 'うれしい', '嬉しい')
            and re.fullmatch(r'そのように感じていただけて、Emlisも(?:とても)?(?:嬉|うれ)しいです。', follow)
            and re.fullmatch(r'(?:完成した|待っていた|作った|注文した|仕上がった|新しい)[^。、]{1,16}が届いた', prior)):
        return prior + 'んですね。' + ('Emlisも、うれしいです。' if entry['emotion_details'][0]['strength'] == 'strong' else '')
    if (word in ('少しだけうれしい', '少しだけ嬉しい', 'ちょっとうれしい', 'ちょっと嬉しい')
            and re.fullmatch(r'その(?:少しだけ|ちょっと)の(?:嬉|うれ)しさが、?(?:大切に)?伝わってきます。', follow)
            and re.fullmatch(r'最後まで[^、。]{1,22}(?:弾けた|歌えた|読めた|描けた|書けた|泳げた|走れた)', prior)):
        return prior + 'んですね。'


def read_scene(entry, draft):
    """Do not use an unrelated action or the price of a treat as a scale."""
    memo = (entry.get('memo') or '').removesuffix('。')
    event = entry.get('memo_action') or ''
    if (not memo or len(memo) > 120 or not _clean(event)
            or re.search(r'[?？]', draft) or not draft.endswith('。')):
        return None
    # 否定されたのが強さだけなら、気持ちそのものを否定しない。
    limit = re.fullmatch(r'((?:とても|すごく|そんなに)(?:嬉しい|うれしい|悲しい|寂しい))わけ(?:じゃ|では)ない。'
                         r'(?:でも、?)?([^。、]{2,24}(?:て|で)(?:安心|ほっと)した)', memo)
    if (limit and _single(entry, '平穏') and _clean(limit[2]) and not _OTHER.search(limit[2])
            and not re.search('わけじゃない|わけではない', draft)):
        return f'{limit[1]}わけではないけれど、{limit[2]}んですね。'
    if not _clean(memo):
        return None
    if _single(entry, '平穏') and re.fullmatch(
            r'(?:[^、。]{0,10}の)?(?:打ち合わせ|会議|面談|発表|授業|仕事|試合|練習|検査)が終わって(?:、)?(?:ほっと|安心)した', memo):
        if ('穏やかな' in draft or '安らぎ' in draft) and not _OTHER.search(memo):
            return memo + 'んですね。'
    if _single(entry, '悲しみ') and (pair := re.fullmatch(
            '(' + _SPEAKER + r')は([^、。]{2,24})が好きだった。私は([^、。]{2,24})が好きだった', memo)):
        if (_OTHER.search(pair[2] + pair[3]) or not re.search('悲し|抜け|とき|時[、に]', draft)):
            return None
        return f'{_family(pair[1])}は{pair[2]}、ご自身は{pair[3]}が好きだったんですね。'
    if not _single(entry, '喜び'):
        return None
    gift = re.fullmatch(r'([^。、]{3,38}た)。(?:うれしくて|嬉しくて)、?自分への(お祝い|ご褒美|ごほうび)に([^。、]{1,16})を(買った|選んだ|頼んだ)', memo)
    if (gift and re.search('使ってもらえた$|書き上げた$|完成した$|仕上げた$|作品が(?:初めて)?売れた$', gift[1])
            and not _DEGREE.search(memo) and not _OTHER.search(gift[3])
            and not _OTHER.search(gift[1].replace('私が', ''))
            and not re.search('誰か|さん|[父母兄弟姉妹]|友人|同僚|あの人|騙|盗|勝手|無断|晒|壊|傷|攻撃', gift[1])
            and re.search(r'買うほど|選ぶほど|頼むほど|というエピソード|(?:とても|すごく|大変)幸せな', draft)):
        scene = gift[1].replace('私が', 'ご自身が')
        if '私' not in scene:
            if '使ってもらえた' in scene or '初めて' in scene:
                return f'{scene}んですね。ご自身への{gift[2]}に{gift[3]}を{gift[4]}と伺って、Emlisもうれしくなりました。'
            return f'{scene}んですね。ご自身への{gift[2]}に、{gift[3]}を{gift[4]}んですね。'
