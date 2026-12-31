"""Respond to the part the writer actually singled out.

Called after binding one original entry. A rejection rules out one object,
it does not supply a different one. A listener can share an explicitly
named joy without claiming the writer's reason for a second event.
"""
from __future__ import annotations

import re

from .diary_evidence import _UNSAFE_TEXT

# Only complete independent clauses. In particular, never truncate at a
# question, a correction, a speaker change or a trailing qualification.
_CAUTION = re.compile(
    r'たぶん|多分|おそらく|恐らく|うわさ|噂|ひょっと|もしか|もし|たら|なら|かも|だろう|みたい|らしい|かな[。、]|そうだ|ようだ|わけ|[？?!！]|'
    r'と言|と聞|って言|って聞|による|ために|おかげ|けど|だけど|ものの|しかたなく|'
    r'なかった|ない|なくて|違う|ではなく|じゃなく|冗談|本当は|実は|皮肉|ふりを|はず|つもり')
_OBJECT = re.compile(
    r'(?:(?:私|わたし|僕|ぼく|俺)が)?(?P<when>今日|今朝|昨日|今回)?'
    r'(?P<feeling>うれし|嬉し|悲し|寂し|悔し|怖)かったのは、?'
    r'(?P<what>[^、。「」『』]{3,45}た)こと(?P<ending>ではない|じゃない|ではなかった|じゃなかった|ではありません|だった|です)?')
_SPEECH = re.compile(
    r'(?P<when>(?:朝|昼休み|夕方|帰り|夜|今日|昨日|今朝)(?:に|、)?)?(?P<who>'
    r'(?:同僚|先輩|後輩|上司|友人|友達|先生|母|父|姉|妹|弟|兄|祖母|祖父|[一-龥々ぁ-んァ-ヶ]{1,7}さん))が'
    r'「(?P<words>[^「」『』。]{1,32})」(?:と|って)言ってくれた')
_REPORT = re.compile(r'[^「」『』。]{1,20}[がは]「[^「」『』。]{1,32}」(?:と|って)(?:話した|言った|言ってくれた|言っていた)')
_OTHER = re.compile(r'私|ぼく|わたし|俺|僕|他人|家族|彼女|彼[がは]|[父母姉兄妹弟]|(?:さん|くん|友人|友達|同僚|先輩|後輩|上司|先生|相手)[がはのもに]')
_JOY = re.compile('うれし|嬉し|喜び')
# Sharing a feeling must not become endorsement of an unknown action
# or of arbitrary reported speech. Admit only a clear compliment or
# thanks, and separately recognise a concrete creative accomplishment.
_COMPLIMENT = re.compile(
    r'(?:いい|良い|素敵な|きれいな|綺麗な)(?:色|写真|絵|音|声|構図|作品|曲|歌|字|文章|デザイン|演奏)(?:だね|だよ|ですね)?'
    r'|(?:ありがとう|助かった|おいしかった|美味しかった|すてきだった|素敵だった)(?:ね|よ|な|です)?')
_CREATION = re.compile(
    r'(?:鳥|花|空|景色|夕日|朝日|星|山|写真)を(?:ようやく|やっと|初めて|自分で|一人で|ひとりで){0,3}撮れた$'
    r'|(?:色|音|声)を出せた$|(?:作品|曲|歌|絵|詩|作文|文章)を(?:書けた|描けた|作れた|完成できた)$'
    r'|(?:野菜|トマト|果物|お米|いちご|苺)を収穫できた$')
_RESERVED = re.compile(r'もやっと|盗|勝手に|無断|嫌|迷惑|無視|馬鹿|怒|わざと|困ら|だま|騙|泣|奪|怖|つら|苦し|悪|隠|負け|倒れ|いじめ|追い出|嫌がらせ|仕返し|相手|他人|あの子|あの人|他の人')
_ECHO = re.compile(r'(?:うれし|嬉し)(?:い|かった)(?:ものだった|こと)?(?:の|ん)?です(?:ね)?。$')


def _said(speech):
    family = {'父': 'お父さん', '母': 'お母さん', '姉': 'お姉さん', '妹': '妹さん',
              '弟': '弟さん', '兄': 'お兄さん', '祖母': 'おばあさま', '祖父': 'おじいさま',
              '同僚': '同僚の方', '友人': 'ご友人', '友達': 'お友達'}
    who = family.get(speech['who'], speech['who'])
    return (speech['when'] or '') + who + 'が「' + speech['words'] + '」と言ってくれた'


def named_feeling(memo, event, moods, draft):
    if (len(moods) != 1 or '？' in draft or '?' in draft
            or re.search('[？?!！]', memo) or _UNSAFE_TEXT.search(event)):
        return None
    lines = memo.removesuffix('。').split('。')
    if len(lines) not in (1, 2):
        return None
    last = lines[-1]
    if match := _OBJECT.fullmatch(last):
        what, feeling = match['what'], match['feeling']
        if _CAUTION.search(what) or _OTHER.search(what) or _UNSAFE_TEXT.search(what):
            return None
        if match['ending'] in ('じゃない', 'ではない', 'じゃなかった', 'ではなかった', 'ではありません'):
            # Never reverse the denial or complete the thought with a guess.
            if len(lines) == 2 and not _REPORT.fullmatch(lines[0]):
                return None
            tense = 'ではなかった' if match['ending'].endswith('かった') else 'ではない'
            return f"{match['when'] or ''}{feeling}かったのは、{what}こと{tense}んですね。"
        if ('Emlis' in draft or moods != ['喜び'] or not _JOY.fullmatch(feeling) or match['when']
                or len(lines) != 2 or not _REPORT.fullmatch(lines[0])
                or not re.search('自分で|一人で|ひとりで|初めて|ようやく|やっと', what)
                or not _CREATION.search(what) or _RESERVED.search(memo + event)
                or re.search('くれた|なれたふり|すぎた|言われた|よかった|と思|のに|られた|された', what)
                or not _JOY.search(draft) or _JOY.search(lines[0])):
            return None
        detail = what.replace('自分で', 'ご自身で')
        # Keep the user's explicit milestone, without adding effort or praise.
        marker = re.search('ようやく|やっと|初めて', what)
        if marker:
            return f'{what}んですね。その「{marker[0]}」が、Emlisもうれしいです。'
        return f'{detail}こと、Emlisもうれしいです。'
    if len(lines) != 2 or 'Emlis' in draft:
        return None
    if (moods == ['喜び'] and _ECHO.search(draft) and not _JOY.search(lines[0]) and not _CAUTION.search(lines[0])
            and not _OTHER.search(lines[0]) and not _UNSAFE_TEXT.search(lines[0])
            and (end := re.fullmatch(r'(.+?)(?:の|こと)が(?:うれし|嬉し)かった', last))
            and (speech := _SPEECH.fullmatch(end[1])) and speech['words'] in draft
            and _COMPLIMENT.fullmatch(speech['words']) and not _RESERVED.search(memo + event)):
        return _said(speech) + 'んですね。そのひと言、Emlisもうれしいです。'
    # A stated wish and a reaction can coexist. The unrelated action is
    # not necessarily when or why either occurred.
    wish = re.fullmatch(r'(?:私|僕|わたし)は([^「」『』、]{2,24}たい)', lines[0])
    reaction = re.fullmatch(r'(.+?)(?:の|こと)は、?((?:まだ)?(?:素直に)?喜べない)', last)
    if (wish and reaction and (heard := _SPEECH.fullmatch(reaction[1]))
            and not _CAUTION.search(wish[1]) and not _OTHER.search(wish[1])
            and re.search('抱えながら|思いながら|気持ちの中で|気持ちを抱え', draft)
            and not re.search('ながら|最中|とき|間に|ために|たくて|うちに|ので|から|言っ|聞い', event)):
        return f'{_said(heard)}ことは、{reaction[2]}んですね。「{wish[1]}」という言葉も、Emlisの心に残りました。'


def _echo_stem(phrase):
    # Compare only. Never display an inferred conjugation. For instance,
    # 書く時間 / 書いていた時間 and 座っている間 / 座っていた間.
    phrase = re.sub(r'(?<=[てで]い)た(?:あの)?(?=時間|間|日々|頃|ころ|場所|朝|夜)', 'る', phrase)
    return re.sub(r'(?:いている|く)(?=時間|間|日々|頃|ころ|場所|朝|夜)', 'く', phrase)


def past_preference_echo(focus, reply):
    anchor = focus.get('anchor') or ''
    if (not anchor or focus.get('kind') != '対象' or focus.get('feeling') != '好き'
            or focus['excerpt'].rstrip('。') != anchor + 'が好きだった'):
        return None
    echo = re.fullmatch(r'(.+?)[がをは]、?(?P<added>あんなに|とても|本当に|すごく)?(?:お)?好きだった(?:の|ん)です(?:ね)?。', reply)
    if echo and _echo_stem(echo[1]) in (_echo_stem(anchor), re.sub('([べえけせめれ])る', r'\1た', anchor, count=1)):
        return echo


def past_preference(current, focus, reply):
    """The binding supplies a literal excerpt. Use the *other* sentence
    only when the follow-up is just an inflected echo of that excerpt."""
    memo = current['memo']
    if (current.get('emotion_details') != [dict(type='悲しみ', strength='medium')]
            or focus.get('kind') != '対象' or focus.get('feeling') != '好き'
            or len(memo) > 104 or _UNSAFE_TEXT.search(memo)
            or _UNSAFE_TEXT.search(current.get('memo_action') or '')):
        return None
    anchor = focus.get('anchor') or ''
    if not (echo := past_preference_echo(focus, reply)):
        return None
    prior = memo[:-len(focus['excerpt'])]
    if not re.fullmatch(r'[^。\n]{4,50}。', prior):
        return None
    # Keep both the past preference and its speaker intact. Do not turn
    # a recollection into an experience Emlis claims to share.
    if _OTHER.search(anchor) or _RESERVED.search(memo) or re.search('によると|[はが]言|話した|と聞いた|そう|予定だった|好きな|[はが]思', prior):
        return None
    if _CAUTION.search(memo):
        # An uncertain closure doesn't make the preference uncertain.
        # Remove only unwritten intensification in a literal echo. Never
        # resolve the closure, an apparent denial, or a speaker's intent.
        if (echo['added'] and not re.search('すごく|とても|本当|あんなに|こんなに|大好き|少し|ちょっと|強く|！|!', memo)
                and not _CAUTION.search(anchor) and prior.endswith(('かもしれない。', 'かも。'))):
            return reply[:echo.start('added')] + reply[echo.end('added'):]
        return None
    line = prior[:-1]
    # Only address a companion directly following the time expression.
    kin = {'祖母': 'おばあさま', '祖父': 'おじいさま', '父': 'お父さん', '母': 'お母さん'}
    line = re.sub(r'^(来週|来月|来年|明日|春|夏|秋|冬)から(祖母|祖父|父|母)と',
                  lambda m: m[1] + 'から' + kin[m[2]] + 'と', line)
    if re.fullmatch(r'.+が(?:今|来|次の|この)(?:週|月|年|春|夏|秋|冬)(?:末)?で(?:閉まる|閉店する|閉館する|終わる)(?:と知った)?', line):
        return line + 'んですね。最後のひと言が、Emlisには切なく響きました。'
    if (re.fullmatch(r'(?:来週|来月|来年|明日|春|夏|秋|冬)から[^。、がは]{1,24}(?:散歩|立ち話|おしゃべり|朝食|食事|夕食|練習|通学|通勤|寄り道)ができなくなる', line)
            and 'と' in line and re.search('時間|ひととき|道|一緒|二人|ふたり|朝|夕方|夜', anchor)):
        return line + 'んですね。そのひとときのお話を、Emlisも少し切ない思いで読みました。'
