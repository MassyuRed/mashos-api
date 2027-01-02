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


# Preserve a degree attached to the author's own predicate. Never transfer
# it to a different predicate (e.g. 少しだけ歩けて、うれしい).
_AMOUNT = r'(?:ほんの)?(?:少し|ちょっと)(?:だけ)?|とても|とっても|本当に|すごく|かなり'
_EXPLICIT = re.compile(
    r'(?P<scene>[^。！？、]{2,40}(?:て|で|たのが|たことが|たことは|たのは|たから))、?'
    rf'(?P<amount>{_AMOUNT})(?P<feeling>(?:嬉|うれ|悲|寂|さび)し(?:い|かった)|(?:ほっと|安心)した|不安だった)')
_INDIRECT = re.compile(
    r'と言|って言|と聞|って聞|話して|と話|とのこと|による|らしい|でしょう|かも|だろう|ようだ|そうだ|'
    r'っぽい|(?<![てで])みたい|なら|もし|なかった|じゃな|ではな|ない|なくて|でも|ものの|つもり|わけ|'
    r'むしろ|どころか|違う|本当は|より|比べ|思った|思う|たぶん|はず|ふり|気がする|'
    r'お前|君[はが]|彼[はが]|[父母姉妹兄弟娘][はがも]|(?:息子|友人|友達|先生|先輩|同僚|上司|さん|くん|ちゃん|様)[はがも]')
_SHIFTED = re.compile(r'(?:に|へ)(?:と)?(?:変わ|変化|移[りっ]|切り替わ)|に変え|に代わ|消え|なくな|代わりに')


# The writer can state a comparison even if the controls record just one
# emotion. An unequal comparison must never be turned into equality.
_COMPARISON = re.compile(
    r'(?:(?:昨日|さっき|先週|今朝|この前|前)(?:まで)?は?'
    r'(?P<earlier>楽しみ|期待|うれしさ|嬉しさ|不安|心配|緊張)(?:のほう|の方)?が'
    r'(?:勝って(?:い)?た|強かった|大きかった)(?:のに|けど|けれど|が)、?)?'
    r'(?P<now>今(?:日)?は|(?:時間|本番|当日|出発|約束の時間)が近づく(?:ほど|につれて))?、?'
    r'(?:(?P<less>楽しみ|期待|うれしさ|嬉しさ|不安|心配|緊張)よりも?)?'
    r'(?P<more>楽しみ|期待|うれしさ|嬉しさ|不安|心配|緊張)(?:のほう|の方)が'
    r'(?:強い|大きい|勝っている|(?:強く|大きく)なってきた)')
_STRONGER_MOOD = {'楽しみ': '喜び', '期待': '喜び', 'うれしさ': '喜び', '嬉しさ': '喜び',
                  '不安': '不安', '心配': '不安', '緊張': '不安'}


def _relative_feelings(lines, draft, mood):
    comparison = _COMPARISON.fullmatch(lines[0])
    if not comparison or not _WEIGHT.search(draft):
        return None
    other = comparison['less'] or comparison['earlier']
    if (not other or _STRONGER_MOOD[other] == _STRONGER_MOOD[comparison['more']]
            or _STRONGER_MOOD[comparison['more']] != mood
            or not all(word in draft for word in (other, comparison['more']))
            or re.search(r'(?:同じ(?:くらい|ぐらい|程度|強さ)|半々)(?:じゃ|では|でも|と(?:は|も))', draft)):
        return None
    opening = lines[0].replace('勝ってた', '勝っていた') + 'んですね。'
    if len(lines) == 1:
        return opening
    continuing = re.fullmatch(r'((?:会い|話し|行き|参加し|やってみ|続け|伝え)たい)(?:の|気持ち)は変わってい?ないよ?', lines[1])
    if continuing:
        return opening + f'それでも、{continuing[1]}というお気持ちは変わらないんですね。'


def _memo_reaction(current, draft):
    """Read a complete statement before accepting a proposed causal link."""
    memo = (current.get('memo') or '').strip().removesuffix('。')
    event = current.get('memo_action') or ''
    if (not memo or len(memo) > 95 or len(event) > 150 or len(draft) > 210
            or len(current.get('emotions') or []) != 1 or _UNSAFE_TEXT.search(memo + event)
            or _REGISTERED.search(memo.replace('自分で', ''))
            or re.search('と書|って書|との話|と教|予想|想像|だったら|ときは|ことにする|もしも|仮に|って伝|かもしれ|気もする|と言わ', memo)
            or re.search(r'[?？「」『』]|Emlis(?:も|は|には|まで)|私[はも]|わたし[はも]|[父母姉妹兄弟娘][はがも]|(?:相手|友人|友達|先生|先輩|同僚|上司|さん|くん|ちゃん|様)[はがも]', draft)):
        return None
    mood, = current['emotions']
    lines = re.split(r'[。！!]+\s*', memo.rstrip('！!'))
    if not 1 <= len(lines) <= 2:
        return None
    if not _INDIRECT.search(event) and _WEIGHT.search(draft):
        if comparison := _relative_feelings(lines, draft, mood):
            return comparison
    if _INDIRECT.search(memo + ' ' + event):
        return None
    # For an isolated qualifier, keep speaker, tense and the rest of the
    # sentence intact. Do not edit a quote, another person's reaction or a
    # judgement about an object.
    single = re.fullmatch(rf'({_AMOUNT})(、?)(うれしい|嬉しい|寂しい|悲しい|不安)', memo)
    if single and not _MIND.search(event) and not re.search('Emlis|と言|と聞|[父母兄弟姉妹]|彼女|(?:さん|くん|様|友達|同僚|友人)の', draft):
        own = single[3].replace('嬉', 'うれ')
        if {'うれしい':'喜び', '寂しい':'悲しみ', '悲しい':'悲しみ', '不安':'不安'}[own] != mood:
            return None
        target = re.search(rf'({_AMOUNT})、?(?:{own.replace("うれ", "(?:嬉|うれ)")})(?=気持ち|のです|んです|ですね|と感じ)', draft)
        if (target and target[1] != single[1] and len(_DEGREE.findall(draft.replace('ほんの少し','少し'))) == 1
                and not re.search('あと|もう|さらに|より|もっと|だれ|誰|わけ|ではな|じゃな|くない|だろう|もし', draft)):
            return draft[:target.start(1)] + single[1] + draft[target.end(1):]
    if mood == '喜び' and len(lines) == 2:
        # Still feeling X while starting to feel Y is not a transition X -> Y.
        both = re.fullmatch(r'([^、]{0,20}まだ(?:ドキドキして(?:る|いる)|緊張して(?:る|いる)|不安だ|心配だ))'
                            r'(?:けど|けれども?)、?([^、]{0,26}楽しみになってきた)', lines[-1])
        if (both and re.fullmatch(r'[^。！？]{1,26}(?:したい|てみたい|でみたい)', lines[0])
                and _SHIFTED.search(draft) and '楽しみ' in draft and 'まだ' not in draft
                and not re.search(r'変わ|変化|消え|なくな|もし|だったら|かもしれ', memo)):
            ongoing = re.sub('してる$', 'している', both[1])
            return f'{ongoing}けれど、{both[2]}んですね。「{lines[0]}」というお気持ちも伝わってきました。'
        # A scope word belongs to the activity it actually qualifies.
        # Watching or reading to the end does not establish full mastery.
        ability = re.fullmatch(r'(?:自分で|ひとりで|一人で)(聞き取れた|読めた|解けた|弾けた|書けた|訳せた)', lines[0])
        if (ability and re.fullmatch(r'[^、]{0,30}最後まで(?:(?:見|練習し|続け)(?:てい?た|た)|読ん(?:でい?た|だ)|(?:聞|聴)い(?:てい?た|た))', lines[1])
                and '最後まで' + ability[1] in draft and '最後まで' + ability[1] not in event
                and '自分で' not in lines[1] and ability[1] not in lines[1]):
            detail = re.sub('てた$', 'ていた', lines[1])
            exclamation = '！' if memo.startswith(lines[0] + '！') else ''
            return f'{detail}んですね。「{lines[0]}{exclamation}」のひと言に、Emlisまでうれしくなりました。'
    if len(lines) == 2 and not (re.fullmatch(r'(?:先週|昨日|前回|先月)は楽しかった', lines[0])
                                and lines[1].startswith(('今日', '今回', '今朝'))):
        return None
    claim = _EXPLICIT.fullmatch(lines[-1])
    if (not claim or _MIND.search(claim['scene']) or _DEGREE.search(claim['scene'])
            or _LINK.search(memo) or _LINK.search(event) or _MIND.search(event)
            or re.search(r'かもしれ|たら|なんて|それ|そのこと|あれ|これ|自分で|けど|けれど|のに', claim['scene'])):
        return None
    feeling, amount = claim['feeling'], claim['amount']
    root = feeling.replace('嬉', 'うれ')[:2]
    expected = {'うれ': '喜び', '悲し': '悲しみ', '寂し': '悲しみ', 'さび': '悲しみ',
                '安心': '平穏', 'ほっ': '平穏', '不安': '不安'}[root]
    if expected != mood:
        return None
    normalized = draft.replace('嬉', 'うれ')
    # A listener's evaluation of an event or a modifier of a different
    # noun is not the writer's predicate (うれしいことですね, うれしい知らせ).
    forms = {
        'うれ': r'うれし(?:かった|い)', '悲し': r'悲し(?:かった|い)',
        '寂し': r'寂し(?:かった|い)', 'さび': r'さびし(?:かった|い)',
        '安心': r'安心(?:した|できた|できまし|しまし)', 'ほっ': r'ほっと(?:した|できた|できまし|しまし)',
        '不安': r'不安(?:だった|でした|な)',
    }
    reported = re.search(rf'(?P<amount>{_AMOUNT})?{forms[root]}(?=ん|の|です|ですね|気持ち|時間|と|た|[。、])', normalized)
    # A restatement is not required. Intervene only on a changed degree,
    # an invented time or cause, or an explicit reduction to generic calm.
    event_words = _anchors(event) - _anchors(memo)
    attached = any(word in draft and word not in memo for word in event_words) and bool(
        re.search(r'つなが|繋が|ながら|道中|車の中|時間を過ご|してまで|気持ちで|感じながら|あえて|おかげ|穏やか', draft))
    expanded = mood == '喜び' and re.search(r'(?:とても|本当に|すごく)大きな喜び', draft)
    if not (attached or expanded or (reported and reported['amount'] != amount)
            or mood == '平穏' and not reported and re.search('安らぎ|穏やか|心が軽', draft)):
        return None
    if len(lines) == 2:
        if mood != '喜び':
            return None
        return _acknowledge(lines[0]) + f'{lines[1]}と伺って、Emlisもうれしいです。'
    if mood == '喜び' and claim['scene'].endswith(('たのが', 'たことが')):
        scene = re.sub(r'(?:のが|ことが)$', '', claim['scene'])
        return f'{scene}んですね。{amount}{feeling}というお気持ちが伝わってきました。'
    return _acknowledge(lines[-1])


# A forecast is evidence about what might happen. It need not be the
# object of a feeling attributed to a different, completed action.
_WHEN = re.compile(r'明後日|明日|来週|来月|来年|週末|今度|次[のは]|[月火水木金土日]曜|これなら|今夜|今晩')
_FORECAST = re.compile(r'[^。！？!?]{1,53}(?:[ぁ-ん一-龥々]そう|予定)(?:だ|です|かな)?')
_ANTICIPATION = re.compile(r'楽しみ|たのしみ|心待ち|待ち遠し|待ちきれ|期待|[わワ][くク][わワ][くク]')
_TIME_SPENT = re.compile(
    r'(?P<duration>(?:(?:いつも|普段)の)?(?:[一二三四五六七八九十半数0-9０-９]+)?倍(?:くらい|ぐらい)?|'
    r'(?:いつもより|思ったより)?(?:ずっと|かなり|だいぶ|すごく)?|[一二三四五六七八九十半数0-9０-９]+)'
    r'(?P<unit>時間|日間?|ヶ月|か月|分|週間|年|晩|長く)(?P<particle>[はがも]?)かかった'
    r'(?:けれども?|けど|が|ものの)、?')
_OWN_RESULT = re.compile(
    rf'(?P<scene>[^、。!?]{{2,42}}(?:て|で|たのが|たことが))、?(?P<degree>{_AMOUNT}|めちゃくちゃ|めっちゃ|すっごく|ほんとに)?'
    r'(?P<feeling>(?:嬉|うれ)し(?:い|かった)|ほっとした|安心した)(?:なあ?|よ)?')
_FUTURE_ATTRIBUTION = re.compile(
    r'喜び|嬉し|うれし|ほっと|ホッと|安心|平穏|安堵|確信|期待|目標|ことが決ま|ことにな[りっ]|'
    r'(?:でき|[えけせてねべめれ]ら?れ?)(?:る|ます)(?:ようになった|のです|んです|のですね|とのこと|ね[。！]|[。！])')
_EFFORT_CAUSE = re.compile(
    r'(?:その(?:分|ぶん)|かかった(?:分|ぶん|からこそ)|(?:かけた|重ねた|費やした)(?:分|ぶん|からこそ))'
    r'[^。！？]{0,42}(?:達成感|喜び|嬉し|うれし|ほっと|安心)')


def _misread_outlook(draft, when):
    if _ANTICIPATION.search(draft):
        return True
    for line in _STOP.split(draft):
        if when in line:
            future = line.split(when, 1)[1]
            if _FUTURE_ATTRIBUTION.search(future):
                return True
    return False


def _future_clause(current, draft):
    """Keep a future modifier on its own action and a wish in the author's voice."""
    event = (current.get('memo_action') or '').strip().removesuffix('。')
    thought = (current.get('memo') or '').strip().removesuffix('。')
    raw = event + '\n' + thought
    if (current.get('emotions') not in (['喜び'], ['平穏']) or len(raw) > 112
            or _UNSAFE_TEXT.search(raw) or _REGISTERED.search(raw) or _MIND.search(raw)
            or _INDIRECT.search(raw) or _ANTICIPATION.search(raw)
            or re.search(r'[「」。！？!?、]|誰か|自分|他人|たら|けど|本当|不明|言われ|頼まれ|[父母娘妻夫兄弟姉妹]', raw)
            or re.search(r'とは限|わけ|ない|ません|不安|心配|Emlisも|けれど|でしょうか|[？?]', draft)):
        return
    # A future verb before the object of a purchase does not date the purchase.
    # Keep the thought open, including the writer's own quantity or criterion.
    prep = re.fullmatch(
        r'(?P<when>明日|明後日|週末|来週|来月|今夜|[月火水木金土日]曜日?)に'
        r'(?P<use>[一-龥々][ぁ-ん]{0,5}[うくぐすつぬぶむる])'
        r'(?P<what>[一-龥々ァ-ヶー]{1,14})を(?P<done>買った|買ってきた|用意した|準備した|注文した)', event)
    if (prep and re.fullmatch(r'[一-龥々ぁ-んァ-ヶー]{0,24}(?:いくつ|どれくらい|何個|何本|何枚)'
                              r'[一-龥々ぁ-ん]{1,12}るかな', thought)
            and prep['when'] + 'に' + prep['what'] + 'を' + prep['done'][:-2] in draft):
        joined = re.sub(r'た$', 'て', event)
        return joined + '、' + thought[:-1] + '、思いを巡らせているんですね。'
    # In an elliptical intention the day is not the object being shortened.
    # Do not guess which exact attribute the writer would like to change.
    if (re.fullmatch(r'[一-龥々ぁ-んァ-ヶー]{0,10}(?:美容室|美容院|理髪店|ヘアサロン)の予約(?:が取れた|を入れた|をした)', event)
            and re.fullmatch(r'(?:明日|明後日|週末|来週|[月火水木金土日]曜日?)は(?:思い切って|少し|もっと|かなり)?短くしよう', thought)
            and re.search(r'短く過ご|(?:予定|時間|日程)を短く', draft)):
        return event[:-1] + 'て、' + thought + 'と思っているんですね。'
    # A completed first and a wish to share it are not an expectation.
    if (current['emotions'] == ['喜び']
            and re.fullmatch(r'初めて[一-龥々ぁ-んァ-ヶー０-９0-9]{1,24}(?:できた|[えけげせてねべめれ]た|完成した)', event)
            and not re.search(r'[はが]|もら|くれ|あげ|された|られた|やめた|忘れた', event)
            and re.fullmatch(r'(?:次の|今度の|来週の|明日の)[一-龥々ァ-ヶー]{1,12}で'
                             r'[一-龥々ァ-ヶー]{1,10}に(?:聴かせ|聞かせ|見せ|伝え)たいな?', thought)
            and re.search(r'楽しみ(?:な気持ち|ですね|にして)|素敵な目標', draft)):
        return event + 'ときのうれしさが伝わってきます。' + thought.removesuffix('な') + 'んですね。'


def _dated_plan(memo, event, last):
    """Locate one self-contained plan in either field, independently of the reaction."""
    notes = [line.strip() for line in _STOP.split(memo) if line.strip()]
    events = [line.strip() for line in _STOP.split(event) if line.strip()]
    if (not notes or len(notes) + len(events) > 4
            or _FORECAST.fullmatch(event.rstrip('。！!'))
            or len(notes) > 1 and _FORECAST.fullmatch(notes[-1])):
        return
    plans = [s for s in notes + events if _WHEN.search(s)]
    if len(plans) != 1:
        return
    plan, = plans
    # Keep the established potential-form and quoted-speaker checks for
    # a trial described as a second sentence of the reflection.
    if len(notes) == 2 and notes[-1] == plan and re.search(r'[てで]み(?:る|よう)$', plan):
        return
    day = re.match(r'(?:次の|今度の)[月火水木金土日]曜', plan) or _WHEN.search(plan)
    raw = memo + '\n' + event
    if (not re.fullmatch(r'(?:今度の|次の)?(?:明日|明後日|来週|来月|来年|週末|今度|今夜|今晩|[月火水木金土日]曜)'
                         r'[^。！？]{1,54}(?:予定|つもり|ことにした|ことになった|[うくぐすつぬぶむる])(?:です|だ)?', plan)
            or _MIND.search(plan) or _INDIRECT.search(raw.replace('つもり', ''))
            or _REGISTERED.search(raw.replace('自分で', '').replace('自分の手で', ''))
            or re.search(r'予定だった|未定|[「」『』?？]|たら|けれど|けど|のに|たいな|だそう|待ちきれ|楽し|心躍|胸が躍|待ち望', raw)
            or re.search(r'母|父|(?:友だち|息子|娘|彼|親友|妻|夫|子ども|子供|ちゃん)[はがも]', raw + last)):
        return
    remaining = [s for s in notes if s != plan]
    if len(remaining) != 1 or not _OWN_RESULT.fullmatch(remaining[0]):
        return
    # Date alone is not a binding. Require a substantive object or the
    # same action as well, and no second speaker or question in the closing.
    body = re.sub(r'(?:予定|つもり|ことにした|ことになった)(?:です|だ)?$', '', plan[day.end():])
    predicate = re.search(r'[一-龥々][ぁ-ん]{0,4}[うくぐすつぬぶむる]$', body)
    if not predicate:
        return
    if predicate[0] not in last:
        destination = re.fullmatch(r'[はに、]?([一-龥々ァ-ヶー]{1,18})(?:まで|に|へ)行く', body)
        if not destination or destination[1] + 'への外出' not in last:
            return
    objects = re.findall(r'[一-龥々]+|[ァ-ヶー]{2,}', body[:predicate.start()])
    if (day[0] not in last or _REGISTERED.search(last)
            or any(t not in last for t in objects)
            or not re.search(r'楽しみ(?:ですね|にされてい|な気持ち|も感じ|にしてい)|待ち遠しいですね', last)
            or re.search(r'ない|なさ|なく|では|じゃ|とは|不安|安心|迷い|けれど|心配|だろう|なら|理由|自信|大切', last)):
        return
    return remaining[0], day[0]



# A physical image in the writer's own anticipation is not evidence of
# pain. A practice described once is not evidence of repeated sessions.
_ANTICIPATION_BODY = re.compile(
    r'(?:(?:二人|ひとり|一人)でこれ(?:だよ|だ|です)。)?'
    r'(?P<date>明日|明後日|来週|来月|週末)(?:、)?'
    r'(?:(?P<scene>(?:みんな|皆|人|大勢|全員)の前(?:に立つ|で(?:話す|発表する|歌う|弾く|演奏する)))'
    r'(?:の|こと)(?:を|、)|の(?P<task>[一-龥々ァ-ヶー]{2,14})(?:のこと)?を)'
    r'、?(?P<thought>考えた|考える|想像した|想像する|思った|思う)だけで、?'
    r'(?P<body>(?:胃|胸|お腹)(?:のあたり)?)が(?P<image>ぎゅ|きゅ|キュ|ギュ)っ(?:と|て)な(?:る|ります)[。.]?')
_PRACTICE_SCENE = re.compile(
    r'(?:[^、。]{1,14}、)?(?:[^、。]{1,14}と)?'
    r'(?P<task>(?:[一-龥々ァ-ヶー]{1,10}の)?(?:発表|演奏|面接|スピーチ|歌|朗読|プレゼン))の練習(?:を?した|を?しました)?。'
    r'(?P<where>最初の(?:一文|一言|一行|一音|一小節)|出だし|途中)で'
    r'(?P<stop>つっかえて|詰まって|つまずいて|噛んで)、?'
    r'(?P<after>その(?:あと|後)(?:全部|すべて|全て|言葉が|頭から)飛んだ|そこから何も出てこなかった)。?')


def _anticipation_scale(memo, event, draft):
    written = _ANTICIPATION_BODY.fullmatch(memo)
    if (not written or written['date'] not in draft or written['body'] not in draft
            or _REGISTERED.search(draft) or re.search(r'言われ|[「」『』]|ではない|わけ|というより|なのに|友達|家族', draft)):
        return
    if re.search(r'痛|苦し|不調|具合|病院|不安じゃ|落ち着い|心配な[いく]|楽しみ|緊張しな|嬉し|喜び', event):
        return
    # Repair only a concrete extra symptom or recurrence, not a competing
    # interpretation of another speaker or an already accurate expression.
    extra = re.search(written['body'] + r'(?:のあたり)?(?:が|に|の)?(?:痛|苦しく|重く)', draft)
    repeated = (re.search(r'練習を(?:積み|何度も)?重ね|何度も練習|練習を繰り返', draft)
                and not re.search(r'何度|回|毎|何日|繰り返|重ね|ずっと|また', event))
    attributed = (re.search(r'練習[^。]{0,32}(?:せいで|からこそ|こともあって|ために)[^。]*(?:落ち着か|不安|心配|緊張)', draft)
                  and _PRACTICE_SCENE.fullmatch(event))
    if not (extra or repeated or attributed):
        return
    task = written['task']
    opening = ''
    if event:
        practice = _PRACTICE_SCENE.fullmatch(event)
        if (not practice or task and task != practice['task']
                or re.search(r'言われ|[はがも]、|[「」]|(?:君|さん|くん|ちゃん|先輩|後輩|先生|友達|友人|彼女|彼|母|父|姉|妹|兄|弟|子)[はがもの]', event)):
            return
        after = practice['after'].replace('飛んだ', '飛んでしまった')
        opening = f'{practice["task"]}の練習では、{practice["where"]}で{practice["stop"]}、{after}んですね。'
    subject = written['date'] + ('の' + task if task else written['scene'] + 'こと')
    sensation = written['body'] + 'が' + written['image'] + 'っとなる'
    if opening:
        return opening + f'{subject}を{written["thought"]}だけで{sensation}ほどの緊張が伝わってきます。'
    return f'{subject}を{written["thought"]}だけで、{sensation}んですね。'


def _slight(current, memo, event, draft):
    # An explicitly small reservation can coexist with a clear wish to
    # have been informed. Keep both without deciding anyone's intent.
    if (current['emotion_details'] != [{'type': '怒り', 'strength': 'weak'}]
            or re.search('ではない|じゃない|友達|[父母兄弟姉妹][はが]|(?:さん|くん|相手|先生)[はが]|言っていた', draft)):
        return
    if _narration(draft) is None or re.search(r'「[^」]*(?:納得|怒|困|腹|悔|不愉快|つら)', draft):
        return
    wish = re.fullmatch(
        r'(?:いや、)?せめて(?P<want>連絡|一言|ひと言|説明)(?:だけ)?(?:は|を)?'
        r'(?:くれよ|ほしかった|欲しかった|してほしかった|して欲しかった)(?:なあ?|よ|です)?。'
        r'(?P<detail>軽くあしらわれた|聞き流された|話を聞いてもらえなかった|自分だけ知らなかった|'
        r'何も言われなかった|直前まで知らなかった)(?:の|こと)が'
        r'(?P<scale>地味に|少し|ちょっと|少しだけ)(?:引っかかる|引っかかっている|引っかかってる|気になる)。?', memo)
    notice = re.fullmatch(
        r'(?P<what>[一-龥々ァ-ヶー]{2,12}(?:の(?:時間|場所|予定|日程|日時|会場))?)が'
        r'(?P<change>変わった|変更になった|早まった|延期になった|中止になった)(?:の|こと)?[、をは]?'
        r'(?P<alone>(?:私|自分|僕|俺)だけ)?(?:聞いてなかった|聞いていなかった|知らなかった|知らされていなかった)。'
        r'(?:[^。]{1,36}って言われた。)?', event)
    if (not wish or not notice or notice['what'].split('の')[0] not in draft
            or not re.search(r'(?:とても|本当に|非常に|すごく|かなり)(?:納得が?いか|困り|腹が立|つら|悔し|不愉快)', draft)
            or re.search(r'本当は|わざと|無視|勘違い|実は|当然|激し|腹が立|怒り|何度も|伝えていた|言い直|でも|けど|思ったら', event)):
        return
    want = wish['want']
    desired = 'ひと言' if want in ('ひと言', '一言') else want
    recipient = '自分にも' if notice['alone'] else ''
    first = f'{notice["what"]}が{notice["change"]}なら、せめて{recipient}{desired}はほしかったですよね。'
    detail = wish['detail']
    if detail in ('軽くあしらわれた', '聞き流された'):
        detail += 'ように感じた'
    degree = '少し' if wish['scale'] == '地味に' else wish['scale']
    return first + f'{detail}ことが、{degree}引っかかっているのですね。'


def _scope_of_reaction(current, draft):
    memo = (current.get('memo') or '').strip()
    event = (current.get('memo_action') or '').strip()
    if (len(memo) > 95 or len(event) > 105 or len(draft) > 210
            or _UNSAFE_TEXT.search(memo + '\n' + event) or re.search(r'[？?]|Emlis|あなた|けれども|と思いますか', draft)):
        return
    if current['emotions'] == ['不安'] and current['emotion_details'][0]['strength'] == 'strong':
        return _anticipation_scale(memo, event, draft)
    if (current['emotions'] == ['平穏'] and not _MIND.search(event + memo)
            and re.search(r'(?:穏やか|平穏|冷静)な(?:判断|選択|決断|行動)', draft)):
        # The mood is about the entry. Only an explicit scheduling conflict
        # can support this reading of why an invitation was declined.
        invitation = re.fullmatch(
            r'(?:今日[もは]?)?(同僚|友人|友達|友だち|先輩|後輩|上司|仲間)(?:が|から)'
            r'([一-龥々ァ-ヶー]{2,10})に(?:誘ってくれた|誘われた|誘ってくれました|誘われました)。?', event)
        decision = re.fullmatch(
            r'(?:今日は、?)?((?:[一-龥々ァ-ヶー]{1,10}の)?(?:予約|予定|先約|約束|仕事|用事|授業|勤務))と'
            r'(?:時間が)?重なった(?:ので|から)、?(?:今日の|今回の)?(?:お?誘い[はを])?(?:断った|断りました|お断りした)。?', memo)
        if (invitation and decision and invitation[1] in draft and decision[1] in draft
                and '断' in draft and not re.search(r'他人|誰か|一人|本当は|でも|だけ|代わり', draft)):
            when = '今日は' if '今日' in memo + event else '今回は'
            person = {'同僚': '同僚の方', '友達': 'お友達', '友だち': 'お友だち'}.get(invitation[1], invitation[1])
            return f'{person}からの{invitation[2]}のお誘いは、{when}{decision[1]}と重なったのでお断りしたんですね。'
    if current['emotions'] == ['怒り']:
        return _slight(current, memo, event, draft)


def _imminent_feeling(current, draft):
    """An imminent date says nothing about readiness, or which feeling is strongest."""
    # Match only an expression of timing, never a stated hope or reaction.
    timing = re.fullmatch(r'(いよいよ|ついに|とうとう)(?:だなあ?|だね?|ですね?)?[。！!]*',
                          (current.get('memo') or '').strip())
    if not timing:
        return
    details = current.get('emotion_details') or ()
    if len(details) != 1 or current.get('emotions') != [details[0].get('type')]:
        return
    mood = details[0]['type']
    feeling = {'不安': '不安な', '喜び': 'うれしい', '悲しみ': '悲しい',
               '怒り': '腹立たしい', '平穏': '穏やかな'}.get(mood)
    if not feeling or details[0].get('strength') not in ('weak', 'medium', 'strong'):
        return
    event = (current.get('memo_action') or '').strip().removesuffix('。')
    if not re.fullmatch(
            r'(?:今日|今夜|今晩|明日|明後日|週末|来週|来月|[月火水木金土日]曜日?)(?:の(?:朝|夜|午前|午後))?[はに]?、?'
            r'(?:(?:試験|面接|選考|審査|抽選|検査|入試|大会|コンクール|仕事|採用試験|資格試験)の)?'
            r'(?:結果|合否|通知|連絡|面接|本番|試験|発表|発表会|大会|試合|説明会)'
            r'が(?:出る|届く|来る|ある|始まる|分かる|発表される)', event):
        return
    if (len(draft) > 150 or len(_clean_sentences(draft)) not in (1, 2)
            or event.replace('、', '') not in draft.replace('、', '')
            or _REGISTERED.search(draft) or _UNSAFE_TEXT.search(draft)
            or _INDIRECT.search(draft.replace('落ち着かない', ''))
            or re.search('ません|なさそう|でしょうか|かどうか|とは限|けれど|一方', draft)):
        return
    # Preserve the writer's prose unless it invents preparedness, turns
    # a selection into mere magnitude, or adds unreported restlessness.
    readiness = re.search(r'(?:準備|覚悟|心構え)が(?:でき|出来|整)', draft)
    vague = (re.search(r'強い(?:お?気持ち|思い)|(?:気持ち|思い|感情)[^。]{0,10}(?:大きなもの|大きい|強い)', draft)
             and not re.search(r'不安|心配|嬉し|うれし|喜び|悲し|怒り|腹立|平穏|穏やか', draft))
    if not (readiness or vague or mood == '不安' and '落ち着かない気持ち' in draft):
        return
    from .natural_reply import _selected_emotion_degree

    degree = _selected_emotion_degree(current, mood)
    lead = timing[1] + event
    opening = lead + ('のですね。' if draft.startswith(lead + 'のですね。') else 'んですね。')
    return opening + f'今、{degree}{feeling}気持ちでいるのが伝わってきます。'


def _targeted_plan_closing(current, reaction, plan, event, opening, last):
    """A recipient or destination marked by に is not a speaker or a reason for joy."""
    dated = re.fullmatch(
        r'(?P<day>明日|明後日|来週|来月|週末|今夜|今晩|[月火水木金土日]曜日?)[はに]?、?'
        r'(?P<target>[おご]?[一-龥々ァ-ヶー]{1,14}(?:さん|ちゃん|くん|たち|だち)?に)'
        r'(?P<act>[一-龥々]{1,5}[ぁ-ん]{0,6}[うくぐすつぬぶむる])(?:予定|つもり)?', plan)
    if not dated or _MIND.search(plan) or _INDIRECT.search(plan.removesuffix('つもり')):
        return
    # Compare the complete planned action. A shared date and recipient
    # cannot ground a different verb, even when both actions are plausible.
    act = dated['act']
    activities = {act}
    if re.search('[えけげせぜてでねべめれ]ていこう$', act):
        activities.update((act[:-4] + 'る', act[:-2] + 'く'))
    if not any(re.fullmatch(
            dated['day'] + r'(?:は|に|のために)?、?' + dated['target'] + verb +
            r'(?:の|こと)(?:が|も)、?(?:今から)?(?:とても|すごく)?楽しみ'
            r'(?:ですね|な気持ちが伝わってきます|にされているんですね)。', last) for verb in activities):
        return
    # Do not use a plan as evidence about another person's earlier action.
    earlier = reaction + '\n' + event + '\n' + opening
    # In 模様が, 様 is part of a noun, not a speaker's honorific.
    narration = earlier.replace('模様', 'もよう')
    if (_WHEN.search(earlier) or _ANTICIPATION.search(earlier) or _REGISTERED.search(earlier.replace('自分で', ''))
            or _INDIRECT.search(narration) or _UNCERTAIN.search(reaction + '\n' + event)
            or re.search('喜べず|できず|成功せず|たくはな|たくな[いか]', earlier)
            or re.search(r'たい|なけれ|ません|けど|けれど|のに|言われ|頼まれ|他人|なりそう|と語|と聞|と教え|'
                         r'(?:息子|娘|親友|彼|妻|夫|子供|子ども|友だち|誰か|仲間|相手)[はがも]', earlier)
            or not re.search('うれし|嬉し|喜び', opening)):
        return
    # A repeat is a separate achievement. Bind both the retry and its
    # success before accepting a paraphrase; keep the author's counter.
    # Time and manner alone do not identify what succeeded.
    objects = _anchors(re.sub(r'初めて|一人で|自分で|今日|今朝|ようやく|やっと', ' ', event))
    shared = bool(objects) and all(word in opening for word in objects)
    repeat = re.fullmatch(
        r'(?P<done>(?P<count>もう一[回度])(?:やっ|試し|挑戦し)ても(?:また)?できた)'
        r'(?:ことが|のが|ので)、?(?:うれしい|嬉しい)', reaction)
    if repeat:
        again = re.search(r'(もう一[回度])(?:(?:やっ|試し|挑戦し)ても?、?(?:また|再び|成功)?|も)できた', opening)
        if not again or not shared:
            return
        if again[0] == again[1] + 'もできた':
            return opening[:again.start()] + repeat['done'] + opening[again.end():]
        return opening[:again.start(1)] + repeat['count'] + opening[again.end(1):]
    if result := _OWN_RESULT.fullmatch(reaction):
        stem = re.sub(r'(?:のが|ことが|ので)$', '', result['scene'])
        if len(stem) < 3 or stem not in opening:
            return
        if stem == 'できた' and not result['degree'] and shared:
            return opening
        return _supported_reaction(current, reaction, opening)
    # A completed action following うれしくて belongs to the first
    # episode. Retain its object and predicate as well as the appraisal.
    joined = re.fullmatch(r'([^、。]{2,40}(?:のが|ことが|ので))、?(?:うれし|嬉し)くて、?([^、。]{2,32}た)', reaction)
    if joined:
        evidence = re.search(r'([一-龥々ァ-ヶー]{2,12})を?([一-龥々][ぁ-ん]{1,5})た$', joined[2])
        if not evidence or not re.search(evidence[1] + 'を?' + evidence[2][:2], opening):
            return
        subject = re.sub(r'(?:ことが|のが|ので)$', '', joined[1]).removesuffix('な').replace('っこまで', 'まで')
        if len(subject) >= 3 and subject in opening.replace('っこまで', 'まで'):
            return opening


def _plan_closing(current, draft):
    """Remove only a separate attribution of excitement about a stated plan."""
    memo = (current.get('memo') or '').strip()
    event = (current.get('memo_action') or '').strip()
    raw = memo + '\n' + event
    if (len(raw) > 190 or len(draft) > 265 or current.get('emotions') not in (['喜び'], ['平穏'])
            or _UNSAFE_TEXT.search(raw) or _ANTICIPATION.search(raw) or _MIND.search(event)
            or re.search(r'Emlis|かもしれ|と言え|とは限|わけでは|もしも|という意味では|なさそう|でしょうか', draft)
            or re.search(r'心配|不安|憂鬱|気が重|ないわけ|こわい|怖|気が進ま|苦手|嫌|残念|実は|本当は|ふり|なんて', raw)):
        return None
    lines = [x.strip() for x in _STOP.split(memo) if x.strip()]
    parts = _clean_sentences(draft)
    if len(parts) not in (2, 3):
        return None
    last = parts[-1]
    if len(lines) == 2 and current['emotions'] == ['喜び'] and _ANTICIPATION.search(last):
        opening = draft.removesuffix(last).rstrip()
        if kept := _targeted_plan_closing(current, *lines, event, opening, last):
            return kept
    if _ANTICIPATION.search(last) and (located := _dated_plan(memo, event, last)):
        reaction, when = located
        opening = draft.removesuffix(last).rstrip()
        # A shared subject does not establish the action. Cover kana-only
        # predicates too. A qualification in the opening must not be lost.
        scene = _OWN_RESULT.fullmatch(reaction)['scene']
        stem = re.sub(r'(?:のが|ことが|[てで])$', '', scene)
        stem = re.sub(r'^(?:ようやく|やっと|ついに)', '', stem)
        lead = re.sub(r'ようやく|やっと|ついに|、', '', opening)
        # The object of an explicitly completed action can be the subject
        # of its result. Require the full action and the unchanged result
        # next to each other if the draft omits the repeated subject.
        matched = stem in lead
        if not matched and (solo := re.fullmatch(r'([^、。]{1,19}を)一人で([^、。]{2,18})', stem)):
            matched = '一人で' + solo[1] + solo[2] in lead
        if not matched and (pair := re.fullmatch(r'([一-龥々ァ-ヶー]{1,12})が([ぁ-ん一-龥]{3,20})', stem)):
            matched = any(
                re.fullmatch(re.escape(pair[1]) + r'を[一-龥ぁ-んァ-ヶー]{1,18}た', action)
                and action[:-1] + 'て' + pair[2] in lead
                for action in _STOP.split(event))
        if (when in opening or _ANTICIPATION.search(opening)
                or len(stem) < 3 or not matched
                or re.search(r'なかった|くない|ません|ではな|じゃな|わけ|けれど|ものの|不安|心配', opening)):
            return None
        if supported := _supported_reaction(current, reaction, opening):
            return supported
        # The opening may only acknowledge the event. Retain the author's
        # own emphasis and joy when their completed clause is unambiguous.
        if (current['emotions'] == ['喜び'] and lead in (stem + 'のですね。', stem + 'んですね。')
                and re.fullmatch(r'(?:ようやく|やっと|ついに)?[一-龥々ァ-ヶー]{1,12}が[一-龥ぁ-ん]{2,15}た', scene[:-2])
                and scene.endswith('たのが') and not re.search(r'ない|なかった|では|やめ|なくて', scene)
                and reaction.endswith(('うれしい', '嬉しい'))):
            degree = _OWN_RESULT.fullmatch(reaction)['degree'] or ''
            return scene[:-2] + 'ときの、' + degree + 'うれしい気持ちが伝わってきます。'
        return None
    if len(lines) != 2:
        return None
    reaction, plan = lines
    if (not re.fullmatch(r'[^。、]{3,48}[てで]み(?:る|よう)(?:(?:と|って)言っていた|って言ってた)?', plan)
            or _MIND.search(plan) or _LINK.search(raw) or _INDIRECT.search(reaction + event)
            or _REGISTERED.search((reaction + event).replace('自分で', '').replace('自分の手で', ''))
            or re.search('じゃな|ではな|かどうか|ためら|たぶん|かも|なんとか|らしい|けど|けれど|のに', plan)
            or not (day := _WHEN.search(plan))):
        return None
    opening = draft.removesuffix(last).rstrip()
    if (_ANTICIPATION.search(opening) or day[0] in opening
            or not re.search(r'楽しみ(?:です(?:ね)?。|にされている|(?:も|が)(?:感じられ|決ま|持て))', last)
            or re.search(r'不安|安心|心配|でも|けれど|ものの|だろう|なければ|とは|では|じゃ|というより|なら|なさ|くない', last)):
        return None
    # The last sentence must be about this very plan. A shared day or
    # person alone cannot tell us which action the writer intended.
    cue = r'(?:今度|次は)' if day[0] in ('今度', '次は') else re.escape(day[0])
    shared = _anchors(plan) - {day[0], '自分', '友達', '先生', '後輩', '先輩', '同僚', '家族', '試し'}
    if not re.search(cue, last) or not (plan in last or any(w in last for w in shared)):
        return None
    if '言って' in plan:
        speaker = re.match(r'(先生|友達|同僚|先輩|後輩)[がは]', plan)
        if (not speaker or speaker[1] not in last or not re.search(r'という話も、?(?:とても)?楽しみですね。$', last)):
            return None
    elif not _WHEN.match(plan) or _REGISTERED.search(plan.replace('自分で', '')):
        return None
    return _supported_reaction(current, reaction, opening)


def _supported_reaction(current, reaction, opening):
    """Retain a concrete, independently supported reaction in the opening."""
    joy = current['emotions'] == ['喜び']
    expressed = r'嬉し|うれし' if joy else r'安心|ほっと|落ち着'
    echoed = expressed + (r'|喜び|おめでとうございます' if joy else r'|安堵|穏やか')
    if (not re.search(expressed, reaction) or not re.search(echoed, opening)
            or re.search(r'(?:(?:嬉|うれ)し|落ち着)(?:くな|かな)|ほっとしな|安心しな', reaction)):
        return None
    # A single shared object ("thread") does not establish that the
    # action agrees ("stretch" vs "cut"). Require the content stems.
    literal = re.split(expressed, reaction, maxsplit=1)[0]
    tokens = set(re.findall(r'[一-龥々]|[ァ-ヶー]{2,}', literal)) - set('自分初今日本当一人少')
    completed = re.sub(r'(?:ことが|のが|、)$', '', literal).removeprefix('ようやく')
    if (not tokens or (len(tokens) == 1 and literal.rstrip('、') not in opening
                       and not (len(completed) >= 4 and completed in opening))
            or any(w not in opening for w in tokens)):
        return None
    if re.search('ちょっと|少し', reaction) and not re.search('ちょっと|少し|ささやか', opening):
        return None
    if re.search('すっごく|すごく|ものすごく|とっても|めっちゃ', reaction) and not re.search(
            'すっごく|すごく|ものすごく|とっても|めっちゃ|とても大きな', opening):
        return None
    return opening


def _result_before_outlook(current, draft=None):
    # With no draft, recompose only from a complete result and a separate
    # explicit outlook. Rejected wording must never supply evidence.
    rebuilding = draft is None
    draft = draft or ''
    memo = (current.get('memo') or '').strip()
    event = (current.get('memo_action') or '').strip()
    raw = memo + '\n' + event
    if (len(raw) > 190 or len(draft) > 265 or current.get('emotions') not in (['喜び'], ['平穏'])
            or _UNSAFE_TEXT.search(raw) or _ANTICIPATION.search(raw)
            or re.search(r'[?？「」『』]|Emlis|かもしれません|とは限|わけでは|もしも|という意味では', draft)
            or re.search(r'かもしれ|ならいい|みたい|によると|そうだって|って聞|と言|って言|らしい|だろう|'
                         r'かどうか|未定|つもり|のに|だけど違|本当は|わけ|ふり|なんて|なんか違|と思|ではな|じゃな|'
                         r'怖|不安|気が重|残念|さびし|寂し|心配|嫌|苦手|悲し|悔し|困っ|怒っ', raw)
            or _REGISTERED.search(raw.replace('自分で', ''))
            or re.search(r'母|父|(?:息子|娘|彼|親友|後輩|妻|夫|上司|子ども|子供|さん|くん|ちゃん)[がはも]|自分では', raw)):
        return None
    # When the writer gives a cause explicitly, retain the supported
    # observation. Only remove a separate, ungrounded forecast of joy.
    closing = _clean_sentences(draft)
    if (len(closing) == 2 and 'からこそ' in memo and re.search('からこそ|実を結び', closing[0])
            and _FORECAST.fullmatch(event.strip('。！!')) and (day := _WHEN.search(event))
            and day[0] not in closing[0] and not _ANTICIPATION.search(closing[0])
            and re.search('喜び|嬉し|うれし', closing[0]) and re.search('嬉し|うれし', memo)
            and re.fullmatch((r'(?:今度|次は)' if day[0] in ('今度', '次は') else re.escape(day[0]))
                             + r'[^。、]{1,42}(?:のも|のが|は)楽しみですね。', closing[1])
            and any(word in closing[0] for word in _anchors(memo.split('からこそ')[0]))
            and any(word in closing[0] for word in re.findall('[一-龥々]+[ぁ-ん]*た', memo.split('からこそ')[-1]))):
        return closing[0]
    lines = [x.strip() for x in _STOP.split(memo) if x.strip()]
    if not 1 <= len(lines) <= 3:
        return None
    # Only use whole clauses, never a guess embedded in somebody's account.
    outlook = None
    if len(lines) > 1 and _FORECAST.fullmatch(lines[-1]):
        outlook = lines.pop()
    elif _FORECAST.fullmatch(event.rstrip('。！!')):
        outlook = event.rstrip('。！!')
    when = _WHEN.search(outlook) if outlook else None
    if outlook and (not when or _MIND.search(outlook) or re.search(r'なさそう|なそう|そうにない|そうもない', outlook)):
        return None
    if _MIND.search(event) or _LINK.search(event) or re.search('に違い|だそう|から聞|と聞|って話|そうなだけ|ないと|無理|そうにない', event):
        return None
    # A brief physical aside cannot establish how hard someone worked.
    if len(lines) == 2 and re.fullmatch(r'(?:腕|足|手|肩|腰|体)[はが](?:ちょっと|少し)?(?:だるい|疲れた|重い)(?:笑|w)?', lines[-1]):
        lines.pop()
    if len(lines) != 1:
        return None
    line = lines[0]
    spent = _TIME_SPENT.match(line)
    outcome = line[spent.end():] if spent else line
    result = _OWN_RESULT.fullmatch(outcome)
    if (not result or _MIND.search(result['scene']) or _LINK.search(outcome)
            or _INDIRECT.search(outcome.replace('自分で', '')) or re.search('けど|けれど|だったら|気が|できそう', outcome)):
        return None
    peaceful = result['feeling'].endswith('した')
    if current['emotions'] != (['平穏'] if peaceful else ['喜び']):
        return None
    wrong_reason = spent and _EFFORT_CAUSE.search(draft)
    if not (wrong_reason or (when and (rebuilding or _misread_outlook(draft, when[0])))):
        return None
    # A supported observation can stand on its own when only its closing
    # sentence presupposed excitement about a future event.
    first, separator, tail = draft.partition('。')
    degree = result['degree'] or ''
    if (separator and not wrong_reason and tail and when and when[0] in tail
            and when[0] not in first and not _ANTICIPATION.search(first)
            and result['scene'] in first and degree + result['feeling'] in first):
        return first + '。'
    outcome = outcome.removesuffix('よ').removesuffix('なあ').removesuffix('な')
    if not spent:
        return _acknowledge(outcome)
    before = spent['duration'] + spent['unit']
    particle = spent['particle'] or ('が' if spent['unit'] == '時間' and not re.search('[一二三四五六七八九十半数0-9０-９]$', spent['duration']) else '')
    lead = before + particle + 'かかったけれど、'
    scene = result['scene']
    if (not peaceful and degree in ('めちゃくちゃ', 'めっちゃ', 'すっごく', 'とっても')
            and scene.endswith('て') and re.search(r'(?:でき|[えけげせてねべめれ]|られ)て$', scene)):
        done = scene[:-1] + 'た'
        done = re.sub(r'([ァ-ヶー]{2,})(?=[替変]えられた$)', r'\1を', done)
        return lead + done + 'んですね。「' + degree + result['feeling'] + '」が、まっすぐ伝わってきました。'
    return _acknowledge(lead + outcome)


def _separate_anticipation(current, draft):
    """An explicitly named speaker's anticipation does not belong to the writer."""
    if current.get('emotions') != ['不安'] or len(draft) > 250:
        return None
    memo = current['memo'].strip().removesuffix('。')
    action = current.get('memo_action') or ''
    if (len(memo) > 130 or len(action) > 150 or _ANTICIPATION.search(action)
            or _UNSAFE_TEXT.search(memo.replace('「', '').replace('」', '') + action)
            or re.search('言い直|わけ|うそ|嘘|かも|たぶん|らしい|気がする|じゃない|冗談|ではな|自分も', memo)):
        return None
    people = r'友達|友人|同僚|先輩|姉|妹|兄|弟|母|父'
    quoted = re.fullmatch(
        rf'「([^「」]{{1,45}}楽しみ(?:だ|です)?)」(?:と|って)(?:言ってい?た|話してい?た)のは({people})。'
        r'(?:私|わたし|僕)は([^。]{2,44})(?:不安|心配)(?:なほうが大きい|の方が強い|のほうが強い|だ|です)?', memo)
    parts = _clean_sentences(draft)
    if quoted and len(parts) == 2 and not _MIND.search(quoted[3]) and '不安' in memo:
        first, last = parts
        if (quoted[2] in first and '楽しみ' in first and quoted[3] in first
                and '不安' in first and not re.search('Emlis|どちらも|ふたり|二人とも', draft)
                and re.search(r'心待ちにしながら|楽しみにし(?:つつ|ながら)|期待しながら', last)
                and not re.search(rf'({people})|彼|相手|ではな|わけ|(?<!か)もし|誰', last)):
            return first
    separate = re.fullmatch(
        rf'({people})は((?:すごく|とても|本当に)?)楽しみにして(?:い)?る。'
        r'(?:私|わたし|僕)は([^、。]{2,38}(?:なくて|なくって|て|で))(心配|不安)(?:だ|です)?', memo)
    if (separate and len(parts) in (1, 2) and separate[1] in draft and '楽しみ' in draft
            and separate[4] in draft and not _MIND.search(separate[3])
            and re.search(r'(?:思う|想う|大切にしている|気にかけている)からこそ', draft)
            and not re.search('からこそ|思う|想う|大切に|気にかけ|から心配', action + separate[3])):
        who = _kinship(separate[1])
        return f'{who}は{separate[2]}楽しみにしているんですね。一方で、{separate[3]}{separate[4]}なのですね。'


def _action_gaps_only(entry):
    ids = {f['field_path']: f.get('field') for f in entry['active_fields']}
    return (set(ids) == {'memo_action', 'memo'} and all(type(i) is int for i in ids.values())
            and ids['memo_action'] != ids['memo'] and bool(entry.get('unknowns'))
            and all(g.get('reason') in ('NOT_ESTABLISHED_FROM_SOURCE', 'UNSUPPORTED_OR_UNCERTAIN_SOURCE_SCOPE')
                    and g.get('parts') and all(part.get('field') == ids['memo_action'] for part in g['parts'])
                    for g in entry['unknowns']))


def _intensity(current, draft):
    # A slider is not a verbatim account of how much one detail mattered.
    # Match only a complete feeling word outside quoted dialogue. Never
    # generalize across people, negation, questions or two competing moods.
    memo, action = [current.get(k) or '' for k in ('memo', 'memo_action')]
    raw = memo + '\n' + action
    if (not current.get('emotion_details') or len(current['emotion_details']) != 1
            or current['emotion_details'][0].get('strength') not in ('weak', 'medium', 'strong')
            or re.search(r'すごい|すっご|嬉しすぎ|嬉し過ぎ|めちゃ|かなり|めっちゃ|すぎる|大好き|ものすご|すごく|こんなに|非常に|！|!', raw)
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
    if selected == '喜び' and feeling == 'うれし' and predicate in ('うれしいですね', '嬉しいですね'):
        # A detail named verbatim and an explicit first-person reaction
        # refer to one and the same discovery. Respect the selected degree
        # only in that clause, never by a loose match on a topic word.
        from .joy_context import _FOUND_DETAIL, _DISPUTED
        level = current['emotion_details'][0].get('strength')
        if (_FOUND_DETAIL.fullmatch(memo) and not _DISPUTED.search(raw)
                and {'weak': '少し', 'strong': 'とても'}.get(level) == match[0][:match.start('feeling') - match.start()]):
            detail, finding = memo.split('。', 1)
            subject, discovery = detail.split('、')
            reaction = 'ことに' + finding.split('て', 1)[0] + 'て'
            if before.rstrip('、') in {subject + join + discovery + reaction for join in ('が', 'が、', '、')}:
                return None
    if (selected == '喜び' and current['emotion_details'][0]['strength'] == 'strong'
            and match[0].startswith('とても') and not _DEGREE.search(raw)):
        # A verified time contrast binds the selected degree to the
        # current reaction alone. Other comparisons retain normal checks.
        from .initial_observation_scope import _matches_current_joy
        if _matches_current_joy(current, draft):
            return None
        # A sole completed event explicitly named as the source of joy can
        # carry its selected strength. Do not strip it from the grounded
        # reading, or generalize it to a different part of a longer record.
        from .observation_voice import _joy_event
        event = _joy_event(current)
        if event and predicate.replace('嬉し', 'うれし') == 'うれし' + event['tense'] + 'のですね':
            if before.removesuffix('、') in (event['event'] + 'ことが', event['event'] + 'のが'):
                return None
            # receive_joy keeps an activity ending in ができた in its
            # conjunctive form. Match the full event, including its date.
            if event['stem'].endswith('ができ') and before == event['event'][:-1] + 'て、':
                return None
    degree = ''
    if _DEGREE.search(raw):
        # If the writer already supplied a small degree and selected weak,
        # carry that exact modifier onto the same single predicate. Never
        # infer which feeling a modifier of the event or another person rates.
        if (current['emotion_details'][0]['strength'] != 'weak'
                or len(_DEGREE.findall(raw)) != 1 or match[0].startswith(('少し', 'ちょっと'))
                or outside.count(feeling) != 1 or _UNSAFE_TEXT.search(raw + draft)
                or _REGISTERED.search(raw + draft) or re.search(r'より|ほど|もう|また|本当|って|だけ|と聞|と言|そう|みたい|もっと', outside)):
            return None
        stated = re.search(r'(?:^|[、。はがてで])(?P<degree>少し|ちょっと)' + re.escape(feeling)
                           + r'(?:い|かった|だった|です|だ|した|している|してる)?。?$', outside)
        if not stated:
            return None
        degree = stated['degree']
    return draft[:match.start()] + degree + draft[match.start('feeling'):]


def _focused(request, current, draft):
    # Verify both fields and their provenance before considering the two
    # narrower paths: action-only uncertainty and a required literal prefix.
    from .natural_reply import INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION
    if not request.writer_material_json or request.eius_reread:
        return None
    writer = json.loads(request.writer_material_json)
    version = writer.get('source_context_version')
    if (version not in (None, 'bound_field_and_answer_context.v1', INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION)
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
    if version != INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION:
        duties = entry.get('source_duties') or {}
        action_id = next((f.get('field') for f in entry['active_fields'] if f['field_path'] == 'memo_action'), None)
        # Do not use the action to write a reply when only its meaning
        # remains unresolved. A literal, complete memo can stand alone.
        if (writer.get('schema_version') == 'source_grounded_active_meaning.v1'
                and entry.get('meaning_state') == 'GENERATED' and _action_gaps_only(entry)
                and duties.get('schema_version') == 'analysis.semantic-source-duties.v1'
                and duties.get('interpretation_status') == 'UNASSESSED' and duties.get('written_relations') == []
                and duties.get('claims') and all(c.get('field') == action_id for c in duties['claims'])
                and not writer.get('initial_observation_follow')
                and len(current.get('emotion_details') or []) == 1
                and current['emotion_details'][0].get('strength') in ('weak', 'medium', 'strong')
                and current.get('emotions') == [current['emotion_details'][0].get('type')]):
            changed = _memo_reaction(current, draft) if _EXPLICIT.fullmatch(fields['memo'].removesuffix('。')) else None
            if changed and changed != draft:
                return _checked(changed, current)
        return None
    memo = fields['memo']
    focus = writer.get('initial_observation_follow') or {}
    excerpt = focus.get('excerpt') or ''
    if not excerpt or not draft.startswith('「' + excerpt + '」\n\n') or not memo.endswith(excerpt):
        return None
    if entry.get('unknowns'):
        # Unknown actor/scene information in a separate action cannot
        # support a claim. Permit ONLY a literal memo-based follow-up when
        # every unknown span belongs exclusively to the other input field.
        if focus.get('kind') != '対象' or not _action_gaps_only(entry):
            return None
        prefix = '「' + excerpt + '」\n\n'
        heard = quoted_reaction(current, focus, draft[len(prefix):])
        return _checked(prefix + heard, current) if heard else None
    if (focus.get('kind') == '気持ち' and current.get('emotions') == ['平穏']
            and not focus.get('anchor') and not re.search('やっと|ようやく|ついに', memo + fields.get('memo_action', ''))):
        from .diary_moments import own_activity

        prefix = '「' + excerpt + '」\n\n'
        if re.fullmatch(r'(?:やっと|ようやく|ついに)?、?(?:ほっと|ホッと|安心)(?:でき|され|し)ましたね。', draft[len(prefix):]):
            if heard := own_activity(fields.get('memo_action', ''), memo, excerpt=excerpt):
                return _checked(prefix + heard, current)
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
    changed = (_scope_of_reaction(current, draft) or _imminent_feeling(current, draft)
               or _future_clause(current, draft) or _plan_closing(current, draft)
               or _result_before_outlook(current, draft) or _separate_anticipation(current, draft)
               or _memo_reaction(current, draft) or read_scene(current, draft))
    if not changed and all(d.get('strength') == 'medium' for d in current['emotion_details']):
        changed = _separate(current, draft)
    changed = changed or _intensity(current, draft)
    if changed and changed != draft:
        return _checked(changed, current)
