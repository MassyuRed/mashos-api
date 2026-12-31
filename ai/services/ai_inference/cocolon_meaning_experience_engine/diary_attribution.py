"""Review only a newly authored response, before its first durable receipt.

A mood selection describes this entry. It does not bind the mood to every
object, time or speaker in the entry. Keep a supported sentence intact where
possible. Do not recompose a diary from a model quote or an earlier answer.
"""
from __future__ import annotations

import json
import re

from .diary_attention import _bound_source, _narration
from .diary_evidence import _UNSAFE_TEXT
from .diary_follow import _checked
from .diary_listener import named_feeling, past_preference
from .diary_tone import quoted_reaction, read_scene

_STOP = re.compile(r'[。！？!?\n]+')
_WORD = re.compile(r'[一-龥々]{2,}|[ァ-ヶー]{3,}|[一-龥々](?=[をがはにで])')
_TIME = re.compile(r'(?:(?:一昨|昨|今|明|翌|毎)(?:日|朝|夜|晩|年|月)|来週|先週|午前|午後|帰り|夕方|朝|夜|今|後|前|時|人|気)')
_MIND = re.compile(
    r'安堵|安心|晴れ|怖|こわい|気がかり|平穏|穏やか|静かな|落ち着|ほっと|ホッと|心|気持ち|感覚|気分|気に(?:な|か)|'
    r'不安|寂し|悲し|うれし|嬉し|喜び|楽し|わくわく|驚|つら|緊張|戸惑|励み|'
    r'好き|大切|感じ|考え|気づ|振り返|余裕|やりがい|充実|自信|達成感|気がかり|前向き|癒や?し')
_JOIN = re.compile(
    r'ながら|なかで|中で|なか、|傍ら|かたわら|抱え|同時|つなが|繋が|だから|おかげ|ために|'
    r'過ご|ひととき|ひとコマ|ひとこま|時間|日常|のように|分かち合|重な|ほど|受け止め|つつ|'
    r'(?:くて|って|いて|んで|ので|して|けて|めて|えて|べて|しても)、?')
_ANAPHORA = re.compile(r'^(?:それ|これ|その|この|そこ|ここで|あれ|あの|おかげ|だから|やってみ|終わっ|ようやく終|久しぶり|また行)')
_LINK = re.compile(r'ために|ようにと|おかげ|からこそ|つもり|しようと|ので|ながら|うちに|最中|ごほうび|ご褒美|きっかけ|お祝いに|記念に|気分転換に|たくて|祝って|祝う|祝いた|ご褒美に')
_REPORT = re.compile(
    r'(?P<day>今日|昨日|昨夜|今朝|先日|さっき|先週)?、?'
    r'(?P<who>友人|友達|友だち|親友|同僚|上司|先輩|後輩|先生|母|父|姉|妹|弟|兄|娘|息子|夫|妻|'
    r'[一-龥々ぁ-んァ-ヶ]{1,7}(?:さん|くん|ちゃん))'
    r'[がは](?:「(?P<a>[^「」『』。]{1,48})」|『(?P<b>[^「」『』。]{1,48})』)'
    r'(?:と|って)(?:言った|話した|教えてくれた|言っていた|言ってた|話していた|話してた|言われた)')
_SELF = re.compile(r'(?:私|わたし|僕|ぼく|俺|自分)(?:は|の方は|のほうは)、?(.{2,36})')
_REFLECTION = re.compile(
    r'心.{0,6}(?:残|響|留)|振り返|考え|見つめ|見直|気づ|気付|自覚|改めて|あらためて|きっかけ|'
    r'言葉.{0,8}(?:受け止|感じ|思|聞い)|お互い|違い|違うこと|対照|話し合|印象|影響|実感|再認識')
_UNCERTAIN = re.compile(r'かも|かな|だろう|かしら|らし[いく]|としたら|のに|ならば|たら|っぽい|そうだ|られそう|つもり|ような|そう思|気がする|と言|って言|って聞|そう聞|って話|によると')
_REGISTERED = re.compile(r'私|わたし|僕|自分|あの人|彼[女はが]|[父母兄姉弟妹][はが]|(?:さん|くん|先輩|後輩|先生|同僚|友人|友達|上司|相手|家族|両親)[がはも]')
_ATTRIBUTION = re.compile(r'(?:(?:穏やか|静か|温か|あたたか|和やか|心地よ|安ら|豊か|大切|優し|丁寧|特別|素敵).{0,8}(?:時間|空気|関係|ひととき|やり取り|ひと時)|'
                           r'一歩(?:前に|進)|前向き|やり場のない|達成感|充実感|自信につな|心.{0,4}(?:残|響)|印象深)')
_DEGREE = re.compile(r'本当に|本当は|とても|すごく|とっても|かなり|少し|ちょっと|ほんの|深く|心から')


def _anchors(field):
    return {m[0] for m in _WORD.finditer(field) if not _TIME.fullmatch(m[0])}


def _unlinked(event, memo):
    # Absence of a repeated noun alone proves nothing. Require a second,
    # independently specified subject in the author's thought and evidence
    # of an actual proposed mental/temporal link in the model's prose.
    if (_MIND.search(event) or _LINK.search(event + '\n' + memo) or _ANAPHORA.search(memo)
            or len(_STOP.split(event.strip('。\n'))) != 1):
        return set()
    action = _anchors(event)
    thought = _anchors(memo)
    if not action or not thought or any(w in memo for w in action) or any(w in event for w in thought):
        return set()
    return action


def _joins(sentence, anchors):
    if not anchors or not any(w in sentence for w in anchors):
        return False
    return bool(_ATTRIBUTION.search(sentence) or (_MIND.search(sentence) and _JOIN.search(sentence)))


def _acknowledge(line):
    if line.endswith(('でした', 'です', 'ました', 'ます')):
        return line + 'ね。'
    if line.endswith(('好き', '苦手', '嫌い', '心配', '不安', '楽しみ', '平気', '大切', '大事')):
        return line + 'なんですね。'
    if line.endswith(('だった', 'た', 'ない', 'しい', 'たい', 'れる', 'いる', 'なる', '思う', 'する', 'る', 'い')):
        return line + 'んですね。'
    return None


def _following_a_quote(lines, draft):
    # A quote followed by two first-person statements. The writer names
    # both the object of anticipation and the only point of worry.
    quoted, positive, worry = lines
    person = _SELF.fullmatch(positive)
    if (not person or not person[1].endswith(('が楽しみ', 'が楽しみだ', 'が楽しみです'))
            or not re.fullmatch(r'.{2,34}(?:だけ|ことだけ)が(?:心配|不安)(?:だ|です)?', worry)
            or not re.fullmatch(r'[^「『」』]{1,24}[はが][「『][^「『」』]+[」』](?:と|って)(?:言|笑|話).{1,9}', quoted)
            or re.search('言わ|言えな|言ってない|冗談|わけ|なんて|気がする|もしか|と[い言]う', positive + worry)
            or not re.search('同じくらい|同じほど|半々|同じ強さ|前向き|膨ら|少しの不安|やり取りから', draft)):
        return None
    anticipation = person[1].removesuffix('です').removesuffix('だ')
    point = worry.removesuffix('です').removesuffix('だ')
    return f'{anticipation}で、{point}なんですね。'


def _kinship(who):
    return {'妹': '妹さん', '姉': 'お姉さん', '弟': '弟さん', '兄': 'お兄さん',
            '母': 'お母さん', '父': 'お父さん', '娘': '娘さん', '息子': '息子さん'}.get(who, who)


def _voices(lines, draft):
    if len(lines) == 3 and (feelings := _following_a_quote(lines, draft)):
        return feelings
    if len(lines) != 2 or not (report := _REPORT.fullmatch(lines[0])):
        return None
    who = report['who']
    # A second speaker is not evidence of agreement, contrast, a change of
    # mind or a conversation about the writer's own preference.
    word = report['a'] or report['b']
    if re.search('私|僕|俺|あなた|自分|お前', word) or lines[0].endswith('言われた'):
        return None
    subject = _kinship(who)
    if re.fullmatch(r'その(?:一言|言葉)が(?:ずっと|今も|まだ)?心に残って(?:いる|る)', lines[1]):
        if re.search(r'深く|静かに|印象深|ながら|とき、|ふと|時間|場所で', draft):
            return f'{subject}の「{word}」という言葉が' + lines[1].split('が', 1)[1] + 'んですね。'
        return None
    own = _SELF.fullmatch(lines[1])
    visible = _narration(draft)
    if (not own or not visible or _UNCERTAIN.search(own[1]) or _REFLECTION.search(own[1])
            or _REGISTERED.search(own[1]) or not _REFLECTION.search(visible)
            or not re.search(r'好き|嫌い|楽しい|楽しみ|嬉し|うれし|怖い|納得|苦手|落ち着|平気|安心|心配|不安|大切', own[1])):
        return None
    clause = _acknowledge(own[1])
    if clause:
        # Keep the quotation attributed. No invented "after hearing that".
        when = report['day'] + '、' if report['day'] else ''
        if subject == '友人':
            subject = 'ご' + subject
        if own[1].endswith(('が好き', 'が苦手', 'が嫌い')):
            return f'{when}{subject}は「{word}」と話していたんですね。「{lines[1]}」というお気持ちも伝わってきました。'
        return f'{when}{subject}は「{word}」と話していたんですね。ご自身は{clause}'


def _thought(lines, current):
    if (len(lines) > 2 or _REGISTERED.search(''.join(lines)) or re.search(r'けれどもその|たとえば|例えば|実は違|という話|かどうか|と言わ', ''.join(lines))
            or any(len(x) > 42 or _UNCERTAIN.search(x) for x in lines)):
        return None
    first, last = lines[0], lines[-1]
    if len(lines) == 2 and _MIND.search(first) and _MIND.search(last):
        if re.search(r'(?:昨日|昨夜|先週|前日|さっき|以前|先月|朝は)', first) and re.match(
                r'今朝|今日|今は|今夜|今月|今週|夕方|さっき|その後', last):
            tail = _acknowledge(last)
            if tail and first.endswith(('た', 'い')):
                if last.endswith(('安心した', 'ほっとした', 'ホッとした')) and not re.search('ずに|けど|ものの|本当は|ない|なかった', last):
                    return first + 'んですね。' + last + 'と伺って、Emlisもほっとしました。'
                return first + 'んですね。' + tail
        return None
    if _MIND.search(last) and not re.search(r'^(?:それ|その|そこ|この|あの|あれ|でも|だけど|だから)', last):
        if re.fullmatch(r'.{2,28}が気になる', last):
            return last[:-4] + '気にかかっているんですね。'
        if (len(lines) == 2 and last.endswith(('のがうれしい', 'のが嬉しい', 'ことが嬉しい', 'ことがうれしい'))
                and first.endswith(('出た', '届いた', '決まった', '終わった'))):
            return first + 'んですね。' + last + 'というお気持ちが伝わってきます。'
        if len(lines) == 1:
            return _acknowledge(last)
    if len(lines) == 1 and last.endswith(('決まった', '届いた', '終わった')) and current.get('emotions') == ['平穏']:
        return last + 'んですね。穏やかな気持ちも伝わってきます。'
    return None


def _clean_sentences(draft):
    if ('？' in draft or '?' in draft or '！' in draft or '!' in draft or not draft.endswith('。')
            or any(x in draft for x in '「」『』“”"')):
        return []
    return [s.strip() + '。' for s in draft.split('。') if s.strip()]


def _two_turns(lines, event, draft):
    """Repeating an event venue in a conversation is an additional claim."""
    if (len(lines) != 2 or not re.search('交わ|やり[取と]り|会話|話し合', draft)
            or not re.search('そばで|場所で|場で|ときに|際に|ながら|前で|で交わ', draft)
            or not any(w in draft and w not in ''.join(lines) for w in _anchors(event))
            or re.search('交わ|話|言っ|聞|会話|伝え|答え', event)):
        return None
    heard = re.fullmatch(r'「([^「」]{1,36})」と(兄|姉|父|母|弟|妹|先輩|同僚|友人|友達)が言った', lines[0])
    said = re.fullmatch(r'(?:私|僕|わたし)は「([^「」]{1,36})」と答えた', lines[1])
    if not heard or not said or heard[1] == said[1]:
        return None
    speaker = _kinship(heard[2])
    return f'{speaker}の「{heard[1]}」に、ご自身は「{said[1]}」と答えたんですね。'


_WEIGHT = re.compile(r'同じ(?:くらい|ぐらい|程度|強さ)|等しく|半々|同程度|同じだけ|同じほど|同等|五分五分')
_DOMINANT = re.compile(r'(?:の)?(?:ほう|方)が(?:強|大き|重)|(?:が|のほうが)勝|よりも?強|圧倒的')
_SAID = re.compile(r'[^「『」』]{0,32}[がは]「[^「」]{1,50}」(?:って|と)(?:話|言|教え|伝え|笑).{1,10}')
_CONTRAST = re.compile(
    r'(?:私[がは]|僕[がは]|自分[がは]|わたし[がは])?'
    r'((?:今日|昨日|今朝|今回|一番|特に)?(?:うれし|嬉し|悲し|寂し|悔し|怖)かったのは)、?(.{2,50}こと)(?:だった|です)?')


def _emphasis(lines, draft, current):
    """A marked focus or comparison takes precedence over an inferred link.

    A report, even after the writer's own words, is not a trigger unless
    the author presents it as one. Likewise equal UI intensities do not
    constitute an authored comparison of two feelings.
    """
    if len(lines) not in (2, 3):
        return None
    source = ''.join(lines)
    if re.search('実は違|じゃなく|ではなく|のでは|冗談|とはいえ|という話|人づて|はず|でしょうか|なんて', source):
        return None
    if len(lines) == 2 and (focus := _CONTRAST.fullmatch(lines[1])):
        direct = _SAID.fullmatch(lines[0])
        extra = re.search('どちらも|両方|二つとも|どれも|どっちも|もまた|達成感', draft)
        attachment = direct and re.search('とき|時に|聞いて|もらって|くれて|言われ|おかげ|の言葉|きっかけ|ことで|くれたこと', draft)
        if (not (attachment or extra) or _UNCERTAIN.search(focus[2]) or _REGISTERED.search(focus[2].replace('自分で', ''))
                or re.search('と、|両方|二つ|どちらも|どっちも|それぞれ|[「『]|それ|ことだったと', focus[2])
                or re.search('伝え|聞い|言っ|くれた', focus[2])):
            return None
        return f'{focus[1]}、{focus[2]}だったんですね。'
    if set(current.get('emotions', ())) != {'喜び', '不安'} or _WEIGHT.search(source):
        return None
    # Any authored comparison and purpose belong to the same speaker.
    # Keep them, even if the provider only mentions coexistence.
    if (len(lines) == 2 and _DOMINANT.search(lines[0]) and not _DOMINANT.search(draft)
            and len(source) < 82 and not _REGISTERED.search(source) and not re.search('[「『]|なら|らしい|と聞', source)
            and re.search(r'(?:楽しみ|うれしい|嬉しい).{1,30}(?:不安|心配).{0,8}(?:強|大き)かった$', lines[0])
            and re.fullmatch(r'.{2,22}たくて、?[^、]{2,28}た', lines[1])
            and _anchors(current.get('memo_action') or '') & _anchors(lines[1])):
        return lines[0] + 'んですね。' + lines[1] + 'と伺いました。'
    response = _narration(draft)
    if (len(lines) != 3 or _DOMINANT.search(source) or not response
            or not (_WEIGHT.search(response) or re.search(
                r'(?:言葉|一言|話).{0,12}(?:心に|気にか|気になる|きっかけ|重な|共有|響い)', response))):
        return None
    turns = [i for i, s in enumerate(lines) if _SAID.fullmatch(s)]
    if len(turns) != 1 or turns[0] not in (0, 2):
        return None
    own = lines[1:] if turns[0] == 0 else lines[:2]
    # In a complement ending in か, the grammatical subject of できる
    # or 見つかる is not the speaker of the following worry. Do not do this
    # for human actions or speech (e.g. 友達が言う, 妹が心配している).
    subjects = re.sub(r'(?:友だち|友達|友人|仲間|相手)が(?:できる|出来る|見つかる|みつかる)(?:の)?か', ' ', ''.join(own))
    if (re.search('言葉|その話|聞いて|言われ|おかげ|自分も|私も|僕も|[「『]', ''.join(own))
            or _REGISTERED.search(subjects) or any(len(x) > 36 for x in own)):
        return None
    positive = next((x for x in own if re.fullmatch(r'.{2,28}が(?:楽しみ|うれしい|嬉しい)', x)), None)
    worry = next((x for x in own if re.fullmatch(r'.{2,30}(?:不安|心配)(?:もある|もあるんだ|がある|だ)?', x)), None)
    if positive and worry and (tail := _acknowledge(worry.removesuffix('だ'))):
        return positive + ('で、' if positive.endswith('楽しみ') else '一方で、') + tail


def _marked_focus(lines, event, draft):
    """When the writer specifies what mattered, do not extend it to a list."""
    if (len(lines) != 2 or any(len(x) > 52 or _UNCERTAIN.search(x) for x in lines)
            or re.search('と聞|と言|けれど|本当は|だけど|とはいえ|のでは|だそう|なんて|なかった|じゃない|わけ', ''.join(lines))):
        return None
    context, focus = lines
    if (not _unlinked(event, context + focus) or not any(_joins(x, _anchors(event)) for x in _clean_sentences(draft))
            or not re.search(r'(?:時間|ひととき|ながら|日常|大切に過ご|感じながら|抱え)', draft)):
        return None
    if (re.fullmatch(r'(?:あの|その|この).{1,16}が(?:嬉し|うれし|悲し|寂し|悔し)かった', focus)
            and context.endswith(('くれていた', 'くれた', '届いた', '見つかった'))):
        return context + 'んですね。「' + focus + '」というお気持ちが伝わってきます。'
    if (context.endswith(('決まった', '始まった', '終わった')) and not _REGISTERED.search(focus.replace('自分で', ''))
            and re.fullmatch(r'.{1,28}(?:が|は)楽しみだし、.{1,28}(?:が|は)(?:寂しい|さびしい|悲しい|怖い)', focus)):
        return context + 'んですね。「' + focus + '」という両方の気持ちが伝わってきます。'
    return None


def _separate(current, draft):
    event = (current.get('memo_action') or '').strip()
    memo = (current.get('memo') or '').strip()
    if not memo or re.search(r'[<>\x00-\x09]|命令|返してください|と言え|忘れて|無視して', memo + event) or len(event) > 160 or len(memo) > 140:
        return None
    raw = event + '\n' + memo
    if _narration(memo) is None or _narration(event) is None:
        return None
    if _UNSAFE_TEXT.search(re.sub('[「」『』]', ' ', raw)) or re.search(r'もしも|仮に|と言われ|と聞いた話|から聞いた|によると', raw):
        return None
    lines = [s.strip() for s in _STOP.split(memo) if s.strip()]
    if not lines or len(lines) > 3:
        return None
    if response := named_feeling(memo, event, current.get('emotions') or [], draft):
        return response
    if emphasis := _emphasis(lines, draft, current):
        return emphasis
    if re.search('[「」『』]', raw):
        return _voices(lines, draft) or _two_turns(lines, event, draft)
    # Preserve a completed negative observation. A past failed attempt
    # does not imply the same feeling now or a long-standing difficulty.
    if (len(lines) == 1 and current.get('emotions') == ['悲しみ']
            and re.fullmatch(r'[^、。]{1,26}(?:しても|ても|でも)、?気持ち[はが]晴れなかった', lines[0])
            and not _REGISTERED.search(memo) and not _UNCERTAIN.search(memo)
            and not re.search('らしい|もしか|もしも|という|なら|からと|と聞|による|[?？]', memo)
            and re.search('気持ち[はが]晴れない(?:ん|の)です', draft)):
        return lines[0] + 'んですね。'
    # A later report of relief is not a present-tense assessment.
    if (len(lines) == 2 and current.get('emotions') == ['平穏']
            and re.match('昨日|昨夜|先日|先週|前日', lines[0])
            and lines[0].endswith(('不安だった', '心配だった'))
            and re.match('今朝|今日|翌朝|その後', lines[1])
            and lines[1].endswith(('安心した', 'ほっとした', 'ホッとした'))
            and not _DEGREE.search(memo) and not _LINK.search(event)
            and re.search(r'今は|今も|今の(?:あなた|平穏|安心)|(?:人間関係|生活|仕事|健康)における不安|(?:本当に|すごく|とても)(?:安心|ほっと|ホッと)', draft)
            and (retold := _thought(lines, current))):
        return retold
    if focus := _marked_focus(lines, event, draft):
        return focus
    # The author names their own reason for an action. Keep the exact
    # intensity attached to that purpose, not to a different reaction.
    if (len(lines) == 2 and len(memo) <= 88 and current.get('emotions') == ['怒り']
            and lines[0].endswith(('腹が立った', '腹がたった', 'イライラした'))
            and not _DEGREE.search(lines[0]) and not _REGISTERED.search(memo)
            and re.search('とても腹|すごく腹|やり場のない|本当に腹|とてもイライラ', draft)
            and re.fullmatch(r'[^、]{2,24}たくて、[^、]{2,28}た', lines[1])
            and _anchors(lines[1]) & _anchors(event)
            and not _UNCERTAIN.search(memo)):
        return lines[0] + 'んですね。' + lines[1] + 'と伺いました。'
    if (len(lines) == 2 and not _UNCERTAIN.search(lines[1])
            and lines[1].endswith(('てほしかった', 'て欲しかった', 'でほしかった', 'で欲しかった'))
            and re.search(r'私の|自分の|私が|自分が', lines[0]) and lines[0].endswith(('れた', 'なかった'))
            and not re.search(r'わけ|気がする|聞いた|言われ|って|そうだ|くれた', memo)
            and (re.search('悔し|腹立たし|もどかし|つらい|悲し|切な|苦し|さびし|寂し', draft)
                 and not re.search('悔し|腹立たし|もどかし|つらい|悲し|切な|苦し|さびし|寂し', memo))
            and current.get('emotions') == ['怒り']
            and not _MIND.search(event) and not re.search(r'怒|腹立|腹が立|むかつ|ムカ|いらいら|イライラ', raw)):
        return '「' + lines[1] + '」という願いが伝わってきます。'
    if 'Emlis' in draft and re.search(r'Emlis(?:として)?(?:も|は|が)(?:少し|とても)?(?:嬉し|うれし|ほっと|安心|楽し|心に)', draft):
        return None
    parts = _clean_sentences(draft)
    if not parts:
        return None
    anchors = _unlinked(event, memo)
    if (len(lines) == 2 and any(_joins(s, anchors) for s in parts)
            and (reading := _thought(lines, current))):
        return reading
    if (len(lines) == 2 and not _REGISTERED.search(memo)
            and any(_joins(s, anchors) for s in parts)
            and lines[0].endswith(('がした', 'が聞こえた', 'が見えた', 'が届いた'))
            and lines[1].endswith(('にいた', 'に座っていた', 'を眺めていた', 'を見ていた', 'を聞いていた'))
            and not _UNCERTAIN.search(lines[1]) and not _MIND.search(memo)
            and not re.search(r'ときは|だけど|だったら|もし|夢|と言|って言|と聞い', memo)
            and len(memo) < 80):
        return lines[0] + 'んですね。' + lines[1] + '様子が目に浮かびます。'
    # Never keep the first sentence merely because it mentions a feeling.
    # Preserve an exact, polite reading, otherwise rebuild from the author.
    if (len(parts) == 2 and len(lines) == 1 and _ATTRIBUTION.search(parts[-1])
            and not _ATTRIBUTION.search(raw) and 'Emlis' not in parts[-1]
            and not _MIND.search(event) and not _LINK.search(event) and _MIND.search(memo)
            and not _REGISTERED.search(memo) and not _UNCERTAIN.search(memo)):
        if parts[0] in (lines[0] + 'のですね。', lines[0] + 'んですね。'):
            return parts[0]
        return _thought(lines, current)
    if any(_joins(s, anchors) for s in parts) or (
            any(any(w in s for w in anchors) for s in parts)
            and re.search(r'そんな日常|そんな時間|そうした時間|そのひととき', draft)):
        rebuilt = _thought(lines, current) if len(lines) == 1 else None
        if rebuilt:
            return rebuilt
    # A selected mood licenses its presence, but not a made-up degree.
    if (len(lines) == 1 and not _DEGREE.search(raw) and not _REGISTERED.search(memo)
            and not _UNCERTAIN.search(memo) and len(parts) == 1
            and current.get('emotion_details') == [dict(type='不安', strength='medium')]
            and re.search(r'(?:ほんの)?(?:少し|ちょっと|とても|すごく)不安', draft)
            and re.fullmatch(r'(?:まだ|どうも|なかなか)?(?:見慣れ|慣れ|実感がわか|しっくりこ|落ち着か)ない', memo.strip('。'))):
        return lines[0] + 'んですね。不安な気持ちも伝わってきます。'
    if (len(lines) == 1 and not _REGISTERED.search(memo) and _MIND.search(memo)
            and not _UNCERTAIN.search(memo) and _ATTRIBUTION.search(draft)
            and not _ATTRIBUTION.search(raw) and not _LINK.search(raw) and 'Emlis' not in draft):
        return _acknowledge(lines[0])
    return None


def _additional(source, current, draft):
    """After an answer or EIUS, never replace the speaker's explanation.

    Only remove a separate new assertion when all of the user's additional
    words are still in the preceding sentence. AI questions and rejected
    interpretations never count as evidence.
    """
    added = [a.get('text') for a in source.get('current_answers') or ()]
    added += [c.get('user_explanation') for c in source.get('interpretation_corrections') or ()]
    parts = _clean_sentences(draft)
    if (not added or len(parts) < 2 or len(parts) > 4
            or any(not x or not isinstance(x, str) for x in added)):
        return None
    kept, end = ''.join(parts[:-1]), parts[-1]
    if ('Emlis' in end or not _ATTRIBUTION.search(end)
            or re.search('ない|なく|なかった|とは|では|ずに|もし|疑問|違', end)
            or _REGISTERED.search(kept) or _UNCERTAIN.search(kept)
            or re.search('違|じゃ|ない|なく|なかった|ません|ずに|否定|ものの|けれど|というより|でも', kept)):
        return None
    for answer in added:
        statement = answer.strip(' 。')
        if (len(statement) < 5 or kept.count(statement) != 1
                or not re.search(re.escape(statement) + r'(?:(?:の|ん|な(?:の|ん))?です(?:ね)?|ましたね)?。', kept)):
            return None
    memo = current.get('memo') or ''
    action = current.get('memo_action') or ''
    actual = '\n'.join([memo, action, *added])
    if (len(actual) > 800 or _UNSAFE_TEXT.search(actual) or _ATTRIBUTION.search(actual)
            or _LINK.search(actual) or _UNCERTAIN.search(actual) or _MIND.search(action)
            or not (_anchors(memo) & _anchors(kept))):
        return None
    anchors = _unlinked(action, '\n'.join([memo, *added]))
    if (anchors and _joins(end, anchors) and not _joins(kept, anchors)
            and not (_anchors(end) & _anchors(added[-1]))):
        return kept


def _intensity(current, draft):
    # A slider is not a verbatim account of how much one detail mattered.
    # Match only a complete feeling word outside quoted dialogue. Never
    # generalize across people, negation, questions or two competing moods.
    memo, action = [current.get(k) or '' for k in ('memo', 'memo_action')]
    raw = memo + '\n' + action
    if (not current.get('emotion_details') or len(current['emotion_details']) != 1
            or current['emotion_details'][0].get('strength') not in ('weak', 'medium', 'strong')
            or _DEGREE.search(raw) or re.search(r'すごい|すっご|嬉しすぎ|嬉し過ぎ|めちゃ|かなり|めっちゃ|すぎる|大好き|ものすご|すごく|こんなに|非常に|！|!', raw)
            or len(raw) > 180 or len(draft) > 220 or _UNSAFE_TEXT.search(re.sub('[「」『』]', ' ', raw))
            or _narration(memo) is None or _narration(action) is None
            or re.search(r'言葉では|に違い|と言え|本当は|というより|かもしれ|じゃな|ではな|嬉しくな|うれしくなかった|よくない|もしも', raw)):
        return None
    match = re.search(r'(?<!もう)(?<!ほんの)(?:とても|とっても|本当に|すごく|かなり|少し|ちょっと)'
                      r'(?P<feeling>嬉し|うれし|好き|悲し|かなし|不安|安心|心配|悔し|ほっと|寂し|さびし)', draft)
    if not match or len(_DEGREE.findall(draft)) != 1:
        return None
    before = draft[:match.start()].rsplit('。', 1)[-1]
    predicate = draft[match.start('feeling'):].split('。', 1)[0]
    # A modifier of a different noun (e.g. 嬉しい知らせ), question,
    # comparison, denial or reported speech cannot be removed in isolation.
    simple = re.fullmatch(
        r'(?:(?:嬉|うれ|悲|かな|寂|さび|悔)し(?:い|かった)|'
        r'(?:好き|心配|不安|安心)(?:だった|な)?|(?:ほっと|安心)した)'
        r'(?:の|ん)?です(?:ね|よね)?', predicate)
    nominal = re.fullmatch(
        r'(?:嬉|うれ|悲|かな|寂|さび|悔)しい(?:こと|もの|出来事)'
        r'(?:(?:だった)?(?:の|ん)?です(?:ね|よね)?|だと思います|だったことが伝わってきます)', predicate)
    if not (simple or nominal):
        return None
    if (re.search(r'私[はがも]|わたし[はがも]|(?:母|父|姉|兄|妹|弟|祖母|祖父|先輩|後輩|上司|相手|友人|友達|同僚|彼女|彼|先生|さん|くん|様)[はがも]、?$', before)
            or re.search('もう|あと|もっと|より|だけ|ほんの|一層|ずつ|少しでも|かえって', before)
            or any(x in before for x in ('Emlis', '私も', '私には', '先生が', 'さんは', 'さんが', '様が', '様は'))
            or _narration(draft[:match.start()]) is None or _narration(draft) is None):
        return None
    feeling = match['feeling'].replace('嬉し', 'うれし')
    selected = current['emotion_details'][0].get('type')
    expected = {'うれし': '喜び', '悲し': '悲しみ', 'かなし': '悲しみ', '寂し': '悲しみ', 'さびし': '悲しみ', '心配': '不安',
                '不安': '不安', '安心': '平穏', 'ほっと': '平穏'}
    outside = _narration(memo).replace('嬉し', 'うれし')
    if (expected.get(feeling, selected) != selected or feeling not in outside
            or re.search(r'誰か|[誰彼相手友人母父弟妹姉兄様]は|友人が|他の人が|と言われ|だろう|ようだ|かも|らしい|かな|じゃない|ではない|わけ|なかった|なくて|くない|[？?]', outside)
            or re.search(r'[？?]', draft)):
        return None
    return draft[:match.start()] + draft[match.start('feeling'):]


def _focused(request, current, draft):
    # The quoted-feeling writer has a different contract. Only an explicitly
    # written purpose may supply the object, keeping the literal prefix.
    from .natural_reply import INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION
    if not request.writer_material_json or request.eius_reread:
        return None
    writer = json.loads(request.writer_material_json)
    if (writer.get('source_context_version') != INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION
            or len(writer.get('records') or ()) != 1 or writer.get('user_frame_feedback')):
        return None
    entry = writer['records'][0]
    if (entry.get('scope') != 'CURRENT_INPUT' or entry.get('active_state') != 'RESOLVED'
            or any(entry.get(k) for k in ('annotations', 'source_updates', 'conflicts'))
            or any(entry['metadata'].get(k) != current.get(k) for k in ('emotions','emotion_details','category'))):
        return None
    fields = {f['field_path']: f['text'] for f in entry['active_fields'] if f['source_role'] == 'ORIGINAL_INPUT'}
    if len(fields) != len(entry['active_fields']) or not fields.get('memo') or any((current.get(k) or '') != fields.get(k, '') for k in ('memo', 'memo_action')):
        return None
    memo = fields['memo']
    focus = writer.get('initial_observation_follow') or {}
    excerpt = focus.get('excerpt') or ''
    if not excerpt or not draft.startswith('「' + excerpt + '」\n\n') or not memo.endswith(excerpt):
        return None
    if gaps := entry.get('unknowns'):
        # Unknown actor/scene information in a separate action cannot
        # support a claim. Permit ONLY a literal memo-based follow-up when
        # every unknown span belongs exclusively to the other input field.
        ids = {f['field_path']: f.get('field') for f in entry['active_fields']}
        if (set(ids) != {'memo_action', 'memo'} or len(set(ids.values())) != 2
                or not all(type(i) is int for i in ids.values()) or focus.get('kind') != '対象'
                or not all(g.get('reason') in ('NOT_ESTABLISHED_FROM_SOURCE', 'UNSUPPORTED_OR_UNCERTAIN_SOURCE_SCOPE')
                           and g.get('parts') and all(span.get('field') == ids['memo_action'] for span in g['parts'])
                           for g in gaps)):
            return None
        prefix = '「' + excerpt + '」\n\n'
        heard = quoted_reaction(current, focus, draft[len(prefix):])
        return _checked(prefix + heard, current) if heard else None
    if (focus.get('kind') == '気持ち' and current.get('emotions') == ['喜び']
            and len(memo) < 100 and not _UNSAFE_TEXT.search(memo) and not _UNCERTAIN.search(memo)
            and not re.search(r'実は|ない|なかっ|けど|ものの|のに|でも|ようと|しかたなく|言われ|ふり', memo)):
        choice = re.fullmatch(r'([^、。]{2,26}た)自分への(ごほうび|ご褒美|お祝い)に([^、。]{1,14})を(買った|選んだ|頼んだ)。', memo[:-len(excerpt)])
        if (choice and choice[3] in fields.get('memo_action','') and choice[3] not in draft
                and not _REGISTERED.search(choice[1]) and not _MIND.search(choice[1])):
            return f'「{excerpt}」\n\n{choice[1]}ご自身への{choice[2]}に、{choice[3]}を{choice[4]}んですね。'
    trimmed = _intensity(current, draft)
    prefix = '「' + excerpt + '」\n\n'
    follow = (trimmed or draft)[len(prefix):]
    if heard := quoted_reaction(current, focus, follow) or past_preference(current, focus, follow):
        return _checked(prefix + heard, current) or trimmed
    return trimmed


def review(request, draft):
    if (not request.polite_observation or request.recipient_display_name_call
            or not draft or len(draft) > 500 or request.eius_context_json or request.eius_record_ids):
        return None
    source = json.loads(request.material_json)
    if any(source.get(k) for k in ('past_user_records', 'prior_answers', 'user_frame_feedback',
                                   'watashi_map_reception', 'kokoro_comparison')):
        return None
    if source.get('current_answers') or source.get('interpretation_corrections'):
        return _additional(source, source.get('current') or {}, draft)
    bound = _bound_source(request)
    if not bound:
        return _focused(request, source.get('current') or {}, draft)
    current = bound[1]
    # An invitation or assignment with a matched pair of feelings has
    # already been read together with its topic and per-feeling intensity.
    # The absence of a repeated event noun does not make it a second scene.
    from .receiving_news import read as received_event
    if received_event(current):
        return None
    changed = read_scene(current, draft)
    if not changed and all(d.get('strength') == 'medium' for d in current['emotion_details']):
        changed = _separate(current, draft)
    changed = changed or _intensity(current, draft)
    if changed and changed != draft:
        return _checked(changed, current)
