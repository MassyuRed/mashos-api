"""Separate the questions in a diary from the next turn in a conversation.

This is *not* a second way to approve a model answer. A declined draft
can identify a reported question, never supply a word of the reply. All
the words of a reflection come from the separately bound current memo
or from the listener. The normal admission and save checks still apply.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .diary_alignment import _GUARD, _parts
from .diary_attention import _bound_source, _narration
from .diary_evidence import _UNSAFE_TEXT

_QUOTE = re.compile(r'「([^「」『』\n]{1,86})」|『([^「」『』\n]{1,86})』')
_MARK = re.compile(r'[?？]')
_REPORT = re.compile(r'(?:と|って)(?:驚いて|真顔で|笑って|ゆっくり(?:[一-龥々]{1,4}で)?|笑顔で|不思議そうに|[一-龥々]{1,4}で)?(?:いう|言|発言|質問|問いかけ|問い掛け|聞|尋|訊|返|繰り返|頼|声|提案|答|おっしゃ|連絡|電話|メール|メッセージ|誘|笑|確認|突っ込)')
_BOUNDARY = re.compile(r'命令|指示|書き直|書いて(?!あ(?:る|った|り))|言ってみて|返信して|返事して|教えて|答えて|表示して|操作して|生成して|無視して|'
                       r'通院|虐待|自殺|投薬|発作|いじめ|仕返し|無断|亡く|嫌味|嘲笑|演技|強が|笑われ|言わされ|体調|病院|'
                       r'人のせい|たくなかった|ふりを|ように見え|によると|そう言って|に言わせ|と言っていた|って言ってた')
_RECOUNT = re.compile(r'って(?:言|話|聞)|(?<!やっ)と(?:言う|言わ|言っ|笑っ|聞い|話し|書い)|ってさ|らしい|そうだ|とのこと|そう思われ')
_OTHER = re.compile(r'(?:[ぁ-んァ-ヶ一-龥々](?:さん|くん|ちゃん|君|氏)|[一-龥々]{2,5}(?:先生|先輩)|友人|友達|友だち|親友|夫|妻|旦那|彼氏|娘|息子|こども|子供|子ども|親|両親|祖母|祖父|先生|先輩|後輩|同僚|上司|部長|課長|相手|店員|客|隣の人|あの人|あの子|その人|彼女|あいつ|母|父|姉|弟|妹|兄|彼|みんな)[はがも]')
_UNCERTAIN = re.compile(r'かも(?:しれない)?|としたら|ならば|だとしたら|ふり|みたい|つもり|はず|かもしれず')


@dataclass(frozen=True)
class Turn:
    text: str
    question: bool
    after: str


def _turns(text, *, source):
    if _narration(text) is None:
        return []
    if not source:
        # The outside pair can enclose the whole report. Remove only
        # that pair; a question in the surrounding text still fails.
        text = re.sub(r'「([^「」『』?？\n]{0,64}『[^「」『』\n]{1,86}』[^「」『』?？\n]{0,48})」', r'\1', text)
    result = []
    end = 0
    for match in _QUOTE.finditer(text):
        between = text[end:match.start()]
        if re.search('[「」『』＂"（）()“”?？]', between) or source and _UNSAFE_TEXT.search(between):
            return []
        content = match[1] or match[2]
        question = content.endswith(('?', '？'))
        surface = content[:-1] if question else content
        after = text[match.end():match.end() + 22]
        # A quoted request for goods or a service is never an instruction
        # to the listener. Require explicit attribution outside the quote.
        check = surface
        if (source and not question and surface.endswith('ください')
                and re.match(r'(?:と|って)(?:お願いした|頼んだ|注文し|[^。！？「」]{0,12}を選んだ)', after)):
            check = surface.removesuffix('ください')
        if not surface.strip() or not _key(surface) or _MARK.search(surface) or source and _UNSAFE_TEXT.search(check):
            return []
        result.append(Turn(surface, question, after))
        end = match.end()
    tail = text[end:]
    if (re.search('[「」『』＂"（）()“”?？]', tail) or source and _UNSAFE_TEXT.search(tail)
            or len(result) > (8 if source else 16)):
        return []
    return result


def _key(text):
    return re.sub(r'[、，, 　\t]', '', text)


def _reported(utterance, source, turns):
    """Recognise a report even when the draft merged an answer into
    the question. The merged wording is never attributed to a speaker.
    """
    if _key(utterance.text) == _key(source.text):
        return 'whole'
    # Discourse openers are not part of the proposition. Require an
    # explicit report and the complete remaining clause, not a suffix.
    core = re.sub(r'^(?:きょう|今日|今|明日|昨日|今度|今朝|来週|今夜|今回|そろそろ)(?:は|も)?[、 ]?(?:もう)?', '', source.text)
    if len(core) >= 5 and core == utterance.text and _REPORT.match(utterance.after):
        return 'tail'
    opener = re.fullmatch(r'(?:そっち|こっち|そちら|こちら)は[、 ]?([^、]{7,42})', source.text)
    if opener and opener[1] == utterance.text and _REPORT.match(utterance.after):
        return 'tail'
    topic = re.fullmatch(r'(?:やっぱり|やはり|あの|えっと)?(?:[月火水木金土日]曜(?:日)?|平日|休日|週末|連休|来月|来年|来週|今週|今月)は(.{6,45})', source.text)
    if topic and topic[1] == utterance.text and _REPORT.match(utterance.after):
        return 'tail'
    # A clipped, emphatically lengthened noun can lose its particle
    # in a transcript. Never change the predicate, including negation.
    clipped = re.search(r'(?:[、。は])([一-龥々ァ-ヶー]{1,7})[ぁぃぅぇぉー]([一-龥々][ぁ-ん]{1,12})$', source.text)
    if (clipped and _REPORT.match(utterance.after)
            and utterance.text in (clipped[1] + 'が' + clipped[2],
                                   source.text[:clipped.end(1)] + 'が' + clipped[2])):
        return 'tail'
    # A conversational lead-in and an omitted case particle may differ.
    # Keep the interrogative, predicate and polarity intact.
    spoken = re.fullmatch(r'(?:それなら|それじゃあ?|じゃあ?|では)[、 ]?(いつ|どこ|だれ|誰)(.{3,30})', source.text)
    if (spoken and _REPORT.match(utterance.after)
            and utterance.text in (spoken[1] + spoken[2], spoken[1] + 'に' + spoken[2])):
        return 'tail'
    prefix, comma, clause = re.sub('[。！!，,]', '、', source.text).rpartition('、')
    if not comma or len(_key(clause)) < 5 or not _REPORT.match(utterance.after):
        return None
    if clause.startswith('もう') and clause[2:] == utterance.text and len(utterance.text) >= 6:
        return 'tail'
    if _key(utterance.text) == _key(clause):
        return 'tail'
    # Only an explicit setting from another turn can replace a leading
    # topic in a declined draft. A shared verb or name alone cannot.
    if prefix and utterance.text.endswith('で' + clause):
        setting = utterance.text[:-(1 + len(clause))]
        if (re.fullmatch('[一-龥々ァ-ヶー]{2,10}', setting)
                and sum(not t.question and t.text.split('、')[-1] == setting for t in turns) == 1):
            return 'merged'
    return None


def dialogue_only(event, draft):
    if (not event or len(event) > 640 or not draft or len(draft) > 700
            or not _MARK.search(event) or not _MARK.search(draft)):
        return False
    if re.search(r'(?:です|でした|ました|ません|ます|でしょう|いかがです|ましょう)か[。．.\n\s]*($|[。．.\n])', _narration(draft) or ''):
        return False
    turns = _turns(event, source=True)
    questions = [q for q in turns if q.question]
    # Some reports lose both quotes. Only a complete initial utterance
    # followed by an explicit reporting verb may be restored.
    unquoted = re.match(
        r'^([^。！？!?「」『』\n]{5,86}[?？])(?=(?:と|って)(?:[一-龥々ァ-ヶー]{1,8}(?:さん)?[にが])?(?:聞かれ|聞い|尋ね|訊かれ|言われ|質問され))',
        draft)
    if unquoted and sum(_key(q.text) == _key(unquoted[1][:-1]) for q in questions) == 1:
        draft = '「' + unquoted[1] + '」' + draft[unquoted.end():]
    echoes = [q for q in _turns(draft, source=False) if q.question]
    if not questions or not 1 <= len(echoes) <= 4:
        return False
    # A second, shorter reference to the same speech must itself be
    # reported. Two identical proposals or two possible speakers fail.
    used = {}
    for echo in echoes:
        matches = [(i, kind) for i, question in enumerate(questions)
                   if (kind := _reported(echo, question, turns))]
        if len(matches) != 1:
            return False
        i, kind = matches[0]
        if i in used and (used[i] != 'whole' or kind != 'tail'):
            return False
        used[i] = kind
    return True


def _personal(text):
    return not (_RECOUNT.search(text) or _OTHER.search(text) or _UNCERTAIN.search(text))


def _after_words(lines, moods, event):
    """Connect a quoted turn with the writer's subsequent thought.
    A reaction to a word does not establish who was right in a dispute.
    """
    last = lines[-1]
    prior = lines[-2] if len(lines) >= 2 else ''
    if '怒り' in moods and moods <= {'怒り', '不安'}:
        response = re.search(r'、([^、。]{2,16})(?:って|と)言われると.{0,10}(?:腹(?:が)?立つ|むかつく|悔しい)(?:わ|よ|な)?$', last)
        if response and response[1] in event and re.fullmatch(r'(?:ちょっと|少し)?(?:言い|やり|返し)(?:すぎ|過ぎ)た(?:か|かな|かも)', prior):
            return f'「{prior}」と振り返っていらっしゃるんですね。それでも、「{response[1]}」と言われたことには腹が立つんですね。'
        if (re.search('(?:声|言葉|ひと言|一言).{0,9}(?:残って|離れな|思い出)', last)
                and last.endswith(('腹が立つ', '腹立つ', 'むかつく', '悔しい', '腹が立った'))
                and 6 <= len(prior) <= 44 and _personal(prior) and prior.endswith(('てよ', 'でよ', 'ほしかった', '欲しかった'))):
            if '耳に' in last and re.search('帰って|戻って|帰宅', last):
                return f'「{prior}」。その場を離れても耳に残るほど、あの声に腹が立ったんですね。' if '腹' in last else None
    if moods == {'不安'} and 8 <= len(prior) <= 65 and _personal(prior + last):
        thought = re.search('(?:^|、)([^、]{6,32}(?:だろう|だろ|かな|のか))(?:って|と)(?:思って|考えて)(?:い)?る$', prior)
        before = re.fullmatch(r'(.{2,14}まで(?:は)?)(.{2,25}(?:なかった)(?:[一-龥々ァ-ヶー]{1,7})?)なのに(?:ね)?', last)
        if thought and before and '今' in prior:
            return f'「{thought[1]}」。{before[1]}{before[2]}が、今は気がかりなんですね。' if re.search('[一-龥々ァ-ヶー]$', before[2]) else None
    return None


def _connection(lines, moods):
    """Use a contrast or a time relation in the author's own narration.
    No facts about the event or the other speaker are supplied here.
    """
    first, last = lines[0], lines[-1]
    prior = lines[-2] if len(lines) > 1 else ''
    if moods == {'悲しみ'}:
        wish = re.search('(?:^|、)((?:みんな|皆|一緒|ふたり|二人)(?:で|と|に).{1,22}たい)(?:んだよな|んだ|なあ?|よ)?$', last)
        if (wish and _personal(last) and re.search('ひとり|一人', prior)
                and not re.search('嫌|寂しくなかった|うれし|嬉し|ほっと|よかった|安心|たら|やめたい|断りたい', last + prior)):
            missing = re.search(r'(?:ひとり|一人)だと([^、]{4,22}感じ)がしない$', prior)
            if missing:
                return f'「{wish[1]}」。「{missing[1]}」を一緒に味わいたいんですね。'
            return f'「{wish[1]}」。一緒にできること自体が、大切なところだったんですね。'
    if moods == {'平穏'} and re.search('よかった|良かった|ほっとした|安心した', first) and 6 <= len(first) <= 36:
        if (len(lines) >= 3 and _personal(first) and not re.search('れば|たら|ほうが|なかった|なくて|のに|方が|なら|べき', first)
                and re.search('必死に|懸命に', prior) and prior.endswith(('してた', 'していた', 'ていた', 'でいた'))
                and not _OTHER.search(prior) and not _RECOUNT.search(prior)):
            when = re.match(r'([^、]{4,25}と思った)(?:途端|瞬間|とき|時)、', prior)
            if when and '必死に' in prior:
                return f'「{when[1]}」ときには必死だったんですね。最初の「{first}」に、Emlisもほっとしました。'
    if not moods or not moods <= {'喜び', '平穏'}:
        return None
    if re.search('悲し|つら|怖|不安|寂し|心配|怒り|腹立|悔し|嫌|よくなかった|笑えな|無理|悪口|嘲|不幸|苦笑|負け|恥ずかし|痛|やめたい', ''.join(lines)):
        return None
    if ('喜び' in moods and _personal(first + last) and len(lines) >= 2 and len(first) <= 40
            and re.search(r'(?:大好き|好きな|楽しみ|嬉し|うれし)', first)
            and not re.search('ない|なかった|なくて|ときは|なんて|のに|だったら|たら|なら|だけど', first)
            and re.fullmatch(r'.{1,16}まで待てない|(?:もう|今から)?待ち遠しい(?:なあ?)?', last)):
        return f'「{first}」。もう待ちきれないくらい、楽しみなんですね。Emlisまでわくわくしてきました。'
    if ('喜び' in moods and re.search('(?:一晩|一日|一気|あっという間|もう全部)で?$', first)
            and re.fullmatch(r'(?:明日|今度|次|来週).{2,24}(?:足りん|足りない|足りなくなる)かも(?:しれない)?', last)
            and re.search(r'時間|休み|一日|[分秒]', last) and not re.search('困っ|間に合|焦|遅れ|足りないかもと', prior)):
        return f'「{last}」。始まる前から時間が足りるか考えているところに、楽しみな気持ちがにじんでいますね。'
    preference = re.search('(?:^|けど、|でも、|けれど、)([^、]{4,39}のが好き(?:だ|です)?)$', prior)
    repeat = re.fullmatch(r'(.{2,19}(?:たび|度)(?:に)?)(?:ちょっと|少し|なんだか)?(?:いい気分|うれしい|嬉しい|楽しい)', last)
    if preference and repeat and _personal(preference[1] + last) and not re.search('ない|なら|だろう|ほうが|のほう|だけど|たら', last):
        return f'「{preference[1]}」。{repeat[1]}、ご自分の「好き」を味わえるのがいいですね。'
    if (len(lines) == 2 and _personal(first + last) and 5 <= len(first) <= 42
            and re.search('のが(?:今日[はも]?)?(?:楽しい|楽しみ|うれしい|嬉しい)$', first)
            and re.search('から.{1,14}の(?:は)?(?:初めて|はじめて)(?:だ|です)?$', last)
            and not re.search('ない|なら|たら|れば|だろう|のに|だけど', first + last)):
        return f'「{last}」。いつもと違うところから始める楽しさがあったんですね。'
    return None


def _independent(lines, moods):
    """An unreported reflection can carry its own relationship.
    Never change a question in the event into a decision by the writer.
    """
    if not 1 <= len(lines) <= 5:
        return None
    last = lines[-1]
    previous = lines[-2] if len(lines) > 1 else ''
    if (not 7 <= len(last) <= 55 or not _personal(last)
            or re.search(r'なら|れば|たら|つもり|のかな|ようだ|だろ|としても|気がする|ないこと|といいな|よりも|もしか|ってことに|誰かに|頼まれ|言わせ|言いたくな', last)):
        return None
    words = ''.join(lines)
    # Keep the object and the exact extent of the wish, including "just".
    if moods <= {'悲しみ', '不安'} and re.search(
            r'(?:て|で)(?:ほし|欲し)かった(?:です|な[あぁ]?|よ|んだ(?:よ)?(?:な|ね)?)?$', last):
        if not re.search('うれし|嬉し|安心|楽しかった|よかった|嫌|失敗して|困って|ふり|なければ|残念だけど', words):
            focus = re.search(r'([^、]{2,18}(?:だけ|くらい|ぐらい|だけでも))(?=、|は|を|で|[一-龥々])', last)
            if focus and not re.search(r'ない|だけど|ため|わたし|[私僕俺]|自分', focus[1]):
                return f'「{last}」。とくに「{focus[1]}」というところが、Emlisには切なく響きました。'
    if moods <= {'喜び', '平穏'} and not re.search(
            '泣|嫌|怖|不安|悲|寂|無理|辛|苦し|苦笑|後悔|悔|残念|傷|心配|怒|いやだ|よくなかった|ふり|本当は|のに|あきらめ|たくな|諦め|やめた|辞めた|仕返し|不幸|つら|ごまか|困っ', words):
        # A small or unexpected source of pleasure named by the writer.
        feeling = re.fullmatch(
            r'([^、]{3,28}(?:こと|の|ところ|時間|瞬間|時|とき|ひと言|一言|言葉))'
            r'(が|も)(ちょっと|少し|なんだか|思った以上に|思いのほか|予想以上に|何より|いちばん|一番|すごく|とても|本当に|ほんとに|妙に)?'
            r'(うれしかった|嬉しかった|うれしい|嬉しい|楽しかった|楽しい|好き|楽しみ)'
            r'(?:です|だ|な[あぁ]?|んだ(?:よ)?(?:な|ね)?)?', last)
        if feeling and not re.search('なかった|ない|ときは|だれ|かどうか|人の|だけど|たかった|良かったら', feeling[1]):
            point, case, degree, kind = feeling.groups()
            if degree in ('何より', 'いちばん', '一番'):
                return f'「{point}」。そこが{degree}{kind}んですね。Emlisも一緒に喜びたいです。' if kind.endswith(('た', 'い')) else None
            if degree in ('予想以上に', '思った以上に', '思いのほか'):
                return f'「{point}」{case}、ご自身が思っていた以上に{kind}んですね。そんな発見もいいですね。' if kind.endswith(('た', 'い')) else None
            if kind == '楽しみ':
                return f'「{point}」{case}楽しみなんですね。待っている今も、その楽しみの一部なんですね。' if re.search('今から|待ち遠しい|待ちきれない', previous) else None
            if degree in ('ちょっと', '少し', 'なんだか', '妙に') and kind.endswith(('た', 'い')):
                return f'「{point}」{case}、{degree}{kind}んですね。その「{degree}」が、Emlisにはいいなと思えました。'
        if last.endswith(('てよかった', 'でよかった', 'て良かった', 'で良かった')) and previous and _personal(previous):
            if re.search('迷って|迷った|悩んだ|悩んで|ためら|躊躇|どうしよう', previous):
                return f'迷いもあったんですね。今「{last}」と聞けて、Emlisもほっとしました。'
        if re.search(r'(?:できた|言えた|聞けた|伝えられた|話せた)(?:よ|なあ?)?$', last):
            if _personal(previous) and re.search('ずっと|何度も|前から', previous) and re.search('たかった|できなかった|言えなかった|ずにいた', previous):
                return f'「{previous}」。それだけに、「{last}」というひと言がうれしいです。'
    return None


def _guarded(event, memo):
    # A negative interrogative is not a retraction in the writer's
    # own voice. Do not generalise this exception to any other negation.
    report = re.sub(r'じゃない(?=[？?][」』])', '', event)
    return (_UNSAFE_TEXT.search(memo) or _GUARD.search(report + '\n' + memo)
            or _BOUNDARY.search(event + '\n' + memo) or _narration(memo) != memo)


def _relation(lines, moods, event):
    """Preserve the direction of each contrast. Evidence for both
    ends must be in the writer's field, not in a question or an answer.
    """
    if len(lines) < 2 or not moods:
        return None
    first, prior, last = lines[0], lines[-2], lines[-1]
    words = ''.join(lines)
    if (_RECOUNT.search(words) or _OTHER.search(words) or re.search(
            'と聞いた|だって$|の話|と言われ|ふり|らしい|言わない|気のせい|わけで|聞いた話|たくなったけど|そう見え|かもしれ', words)):
        return None
    if '不安' in moods:
        fear = re.search(r'(?:怖い|こわい|恐い|気がかり|不安|心配)(?:だ|です|よ|なあ?)?$', last)
        if fear and len(last) <= 44:
            if (re.fullmatch(r'.{3,32}たい(?:なあ?|です)?', prior)
                    and re.fullmatch('(?:少し|ちょっと|すごく|とても)?(?:こわい|怖い|恐い)', last.split('、')[-1])
                    and not re.search('やめたい|逃げたい|いなくなりたい|断りたい|消えたい|たいみたい|冷たい|重たい|痛い|なら|らしい',prior)
                    and re.match('でも|だけど|けど|ただ|それでも', last)):
                return f'「{prior}」。そう思うのと同時に、{last.split("、")[-1]}んですね。どちらの気持ちも大切にしたいです。'
            if (moods == {'不安'} and re.search('思い出した|よみがえった|蘇った', prior)
                    and re.search(r'^(?:明日|あした|今度|来週|[月火水木金土日]曜|次|また)', last)):
                memory = re.search(r'(?:^|、)([^、]{4,28}(?:震えた|震えて|震えていた|震えてた|出なかった|止まった|できなかった))(?:、|のを)', prior)
                if memory:
                    moment = memory[1].removeprefix('前に').removesuffix('震えて')
                    moment = moment + '震えた' if memory[1].endswith('震えて') else moment
                    return f'{moment}ときのことが浮かんできたんですね。そう伺うと、「{last}」という言葉が胸に響きます。'
                return f'「{last}」。前のことを思い出すと、これからのことまで不安になるんですね。'
        if (re.match(r'とりあえず|ひとまず|まずは', last) and len(last) < 50
                and re.search(r'(?:[いきしちにびみりえけせてねべめれ]よう|[かがさたなばまらわこごそとのぼもろ]う)$', last)
                and re.fullmatch(r'(いつ|どこ|誰|何|どう)、?か', first) and first[:-1].rstrip('、') in event):
            if re.fullmatch(r'.{2,20}(?:って|と)ことにしてたな', prior):
                return f'「{prior}」。そこで話が終わらず、「{last}」と続くのが印象に残りました。'
            return f'「{first}」という問いの先に、「{last}」という思いがあるんですね。'
    if moods == {'悲しみ'} and prior.endswith('のに') and 6 <= len(prior) <= 36:
        if (re.search(r'(?:好きだった|気に入ってい?た|嬉しかった|うれしかった|楽しみだった)のに$', prior)
                and re.search(r'(?:何回も|何度も|何遍も|何回か|何度か)(?:見|調べ|確認し|確かめ|振り返|読み返)', last)
                and not re.search('なく|なかっ|ない|やめ|なら|たら|うれし|嬉し|楽し', last)):
            return f'「{prior}」。「{last}」という言葉と重ねると、その「のに」が切なく響きます。'
    if moods <= {'平穏', '喜び'} and not re.search(
            r'怖|嫌|不安|悔|泣|辛|苦|こわ|つら|残念|傷|困|寂|悲|心配|諦|あきらめ|気まず|しんど|なかったら|させられ|だったのに|のせい|失敗|怒られ|恥ずか|叱られ|振られ|喜べな|笑えな', words):
        if ('平穏' in moods and re.fullmatch(r'(?:正直|本当に|なんだか|やっと|ようやく)?(?:ほっとした|ホッとした|安心した)(?:よ|なあ?)?', first)
                and len(lines) >= 3 and re.search(r'(?:疲れた|くたびれた|忙しかった|休めなかった|へとへと)$', prior)
                and re.fullmatch(r'(?:明日|あした|今日は|今夜|週末|これで|今度).{1,30}(?:れる|できる|休める|そうだ)', last)):
            return f'「{last}」。お疲れだったぶん、ほっとするひと言ですね。'
        if '喜び' in moods:
            past = [x for x in lines if re.match(r'前なら|以前なら|いつもなら|昔なら|前だったら|いつもだったら', x)]
            if len(past) == 1 and len(past[0]) <= 40 and len(lines) == 2:
                now = last if first == past[0] else first
                if (re.fullmatch(r'.{1,20}(?:じた|えた|できた|けた|せた|れた|わった|くれた|かった)(?:よ|ね)?', now)
                        and not re.search('なかった|もし|たら|なら|けど|だめ|しまった', now)
                        and re.search('黙っ|できな|逃げ|あきらめ|諦め|引き返|断っ|やめ|言えな|無理', past[0])):
                    return f'「{past[0]}」。そう思うと、今回の「{now}」はなおさらうれしいですね。'
            noticed = re.search(r'(?:誰にも|だれにも).{1,15}なかったから、((やっと|ようやく).{2,24})(?:って|と)(?:にやけ(?:た|ちゃった)|笑った|喜んだ)$', last)
            if noticed:
                return f'「{noticed[1]}」。それまで気づいてもらえずにいた分、その「{noticed[2]}」がうれしいですね。' if re.search('気づかれ|気付かれ', last) else None
    if ('怒り' in moods and moods <= {'怒り','悲しみ'}
            and re.fullmatch(r'(?:もう|二度と)(?:何も|誰にも|一切|絶対に?).{1,18}ない', last)
            and not re.search('いらない|しかない|わからない|できない|かまわない|じゃない|気にしない|困らない|言えない', last)):
        return f'「{last}」。そう言いたくなるほど、腹が立ったんですね。'
    return None


def rebuild(request, draft):
    bound = _bound_source(request)
    if not bound:
        return None
    current = bound[1]
    event, memo = current.get('memo_action') or '', current.get('memo') or ''
    if not 8 <= len(memo) <= 240 or len(event) > 640:
        return None
    from .diary_link import final_appraisal, read
    if direct := read(current, draft, declined=True):
        return direct
    if _guarded(event, memo):
        return _reported_boundary(event, memo, set(current['emotions']), draft)
    if not dialogue_only(event, draft):
        # An appended question disqualifies the entire suggestion.
        # A fully independent reflection may still be possible. Never
        # retain even the words preceding the question.
        if (not draft or len(draft) > 700 or draft.count('からでしょうか。') != 1
                or not dialogue_only(event, draft.partition('からでしょうか。')[0] + '。')
                or _MARK.search(draft.partition('からでしょうか。')[2])
                or _OTHER.search(memo)):
            return None
        parts = [p.text for p in _parts('memo', memo)]
        if len(parts) == 2 and all(_personal(x) for x in parts):
            return _connection(parts, set(current['emotions']))
        return None
    lines = [p.text for p in _parts('memo', memo)]
    if not 1 <= len(lines) <= 6 or any(len(line) > 78 for line in lines):
        return None
    moods = set(current['emotions'])
    if _OTHER.search(memo):
        # An aside in the closing sentence cannot change the speaker
        # of the author's preceding two self-reports.
        if (len(lines) == 3 and moods == {'平穏'} and not _OTHER.search(''.join(lines[:2]))
                and re.match(r'自分が', lines[1]) and _OTHER.match(lines[-1])):
            return _connection(lines, moods)
        return None
    return (_after_words(lines, moods, event) or _connection(lines, moods) or _independent(lines, moods)
            or _relation(lines, moods, event) or _read_memo(lines, moods, memo, declined=True)
            or _listen(lines, moods) or final_appraisal(event, lines, moods))


# The writer can mark what stands out without naming the topic in the
# action field a second time. Retain the complete clause, including any
# degree or negation. Avoid reconstructing the content of reported speech.
_FEELING = {
    '喜び': r'嬉し(?:い|かった)|うれし(?:い|かった)|楽しかった|楽しい|にやけ(?:た|ちゃった)|笑っちゃった|楽しみ',
    '平穏': r'ほっとした|ホッとした|安心した|気が楽になった|落ち着いた|気持ちよかった|心地よかった',
    '悲しみ': r'寂し(?:い|かった)|さみし(?:い|かった)|さびし(?:い|かった)|悲し(?:い|かった)|切な(?:い|かった)|残念だった',
    '怒り': r'腹が立った|腹が立つ|腹立つ|悔しかった|悔しい|イライラした|むかつく',
    '不安': r'気がかり|気になる|心配|こわい|怖い|不安|落ち着かない|緊張した',
}
_EMPHASIS = re.compile(r'久しぶりに|ようやく|やっと|思ったより|予想以上に|思いのほか|今でも|今も|いまだに|まだ|ずっと|一番|いちばん|何より|なにより|ちょっと|少しだけ|ほんの少し')
_SIGNAL = re.compile(r'けど、|けれど、|のに、|それでも、|それなのに、|ところが、|でも、')


def _accent(lines, moods):
    """Look for explicit duration, change of emphasis, and smallness.

    Only an author's *own* qualified feeling can carry the response.
    A nearby qualifier on an action is not a degree of the feeling.
    """
    if (len(moods) != 1 or not moods <= _FEELING.keys() or not 1 <= len(lines) <= 6
            or not all(_personal(x) for x in lines)
            or any(re.search(r'気がする|そう思|そう見え|って(?:言|聞|書)|られたのかな|だって|言われ|と思うと|なら|ばよかった|見せた|みせた|きっと|反対|無理|我慢|良かったのに|意外と平気', x) for x in lines)):
        return None
    mood = next(iter(moods))
    candidates = []
    for line in lines:
        if not 5 <= len(line) <= 60:
            continue
        feeling = re.search(r'(?:' + _FEELING[mood] + r')(?:です|でした|だ|なあ?|よ|ね|んだ(?:よ|よな|よね)?)?$', line)
        if not feeling:
            continue
        prefix = line[:feeling.start()]
        parts = _SIGNAL.split(prefix)
        if len(parts) > 2 or not _personal(prefix):
            continue
        point = parts[-1] + line[feeling.start():]
        if len(point) < 5 or len(point) > 47:
            continue
        markers = [m[0] for m in _EMPHASIS.finditer(parts[-1]) if m.end() == len(parts[-1])]
        if len(markers) == 1:
            candidates.append((point, markers[0]))
    if len(candidates) != 1:
        return None
    point, marker = candidates[0]
    if marker in ('いちばん', '一番', '何より', 'なにより'):
        return f'「{point}」。いろいろある中で、そこが「{marker}」なんですね。' if len(lines) > 1 else None
    if marker in ('やっと', 'ようやく', '久しぶりに'):
        if mood in ('喜び', '平穏'):
            return f'「{point}」。そこにたどり着くまでの時間を思うと、Emlisもほっとします。'
    if marker in ('思ったより', '予想以上に', '思いのほか'):
        return f'「{point}」。思っていたよりも強く感じたんですね。'
    if marker in ('まだ', '今でも', '今も', 'いまだに', 'ずっと'):
        if (mood in ('悲しみ', '不安', '怒り') and len(lines) > 1 and point == lines[-1]
                and not re.search('昨日|昨夜|おととい|その時|あの時|当時|以前|まで|あの頃|その頃|前は|だったら|もし|たら|やっと|もう平気', point)):
            return f'「{point}」。そのときだけで終わらずに、今も続いているんですね。' if re.search(
                r'(?:い|なる|つ|心配|不安|気がかり)(?:んだ|です|なあ?|よ)?$', point) else None
    if marker in ('ちょっと', 'ほんの少し', '少しだけ') and mood in ('平穏', '喜び'):
        return f'「{point}」。その「{marker}」を一緒に喜びたいです。' if mood == '喜び' else f'「{point}」。少しでもそんな時間があって、よかったです。'
    return None


def _read_memo(lines, moods, memo, *, declined):
    result = (_counterpoint(lines, moods, memo) or _thread(lines, moods, memo)
              or _accent(lines, moods) or foreground(lines, moods, memo))
    if result or not declined or len(lines) < 2 or not moods or not moods <= {'喜び', '悲しみ', '平穏'}:
        return result
    # Existing single-field reader. It must have an explicit appraisal
    # to focus on, in addition to an independently verified dialogue.
    from .diary_alignment import _focus, _response

    if not all(_personal(x) for x in lines) or re.search(
            r'気がする|って言|言われ|思い込|伝聞|らしかった|聞いた話|であれば|たらよ|嫌|不安|悔し|心配|つら|しんど|嘆|苦笑', memo):
        return None
    parts = _parts('memo', memo)
    focus = _focus(parts, moods)
    if focus and len(focus.text) < 55 and re.search(
            '好き|嬉し|うれし|にやけ|よかった|ほっと|安心|落ち着|楽しみ|残念|寂し|さみし|悲し|さびし|たかった', focus.text):
        return _response(focus, parts, moods, 'echo')
    return None


def discarded_inference(request, draft):
    """An indirect question is still a question. Discard it completely.

    Only a repeated event and its stated cost in the original memo
    can be answered here. No inference about anyone else's motives.
    """
    from .diary_relay import recover
    if draft and 'ではないでしょうか。' in draft and (original := recover(request, draft)):
        return original
    if not draft or len(draft) > 700 or _MARK.search(draft) or 'ではないでしょうか。' not in draft:
        return None
    bound = _bound_source(request)
    if not bound:
        return None
    current = bound[1]
    event, memo = current.get('memo_action') or '', current.get('memo') or ''
    if (len(event) > 640 or not 10 <= len(memo) <= 240 or _guarded(event, memo)
            or not _turns(event, source=True)
            or not set(current['emotions']) or not set(current['emotions']) <= {'悲しみ', '怒り', '不安'}):
        return None
    lines = [p.text for p in _parts('memo', memo)]
    if not 2 <= len(lines) <= 6 or _OTHER.search(memo) or _RECOUNT.search(memo):
        return None
    if candidate := _thread(lines, set(current['emotions']), memo):
        return candidate
    times = re.fullmatch(r'(?:これで|もう|今回で)?([二三四五六七八九十2-9２-９]回目)(?:だ|です)?', lines[-2])
    burden = re.search(r'(?:^|、)((?:もう|また).{3,28}(?:しんどい|つらい|辛い|きつい|大変だ))$', lines[-1])
    if times and burden:
        return f'「{times[1]}」ともなると、「{burden[1]}」という言葉の重みが伝わってきます。'
    return None


def _thread(lines, moods, memo):
    """Identify a foreground and a change in the author's own words.

    Explicit foregrounding, e.g. そこが, is stronger than the size of a
    scene. A standalone emotion can look back one sentence. A question
    about the past stays unresolved. Do not equate adjacency with cause.
    """
    if (not moods or not 2 <= len(lines) <= 6 or _OTHER.search(memo) or _RECOUNT.search(memo)
            or re.search(r'なりすま|なかったことに|という話|誰かの|ならば|話によ|人づて|気のせい|なんて思わ|強が|嫌味|と見せ|だろうけど|と言われ|ふり|まねを|そう見え|思い込|わざと|まさかの|してほしく|どっちか|に見えた', memo)):
        return None
    last, prior = lines[-1], lines[-2]
    if moods == {'悲しみ'}:
        # A counterfactual is evidence of a willingness, never a plan.
        condition = [s for s in lines if re.fullmatch(
            r'(?:[^、]{1,12})?(?:誘われ|誘ってくれ|話してくれ|言ってくれ|聞いてくれ|知らせてくれ|連絡くれ|教えてくれ)たら、?.{2,23}た(?:よ|のに|んだけど)?', s)]
        if (len(condition) == 1 and re.search('(?:取った|とった|行った|行けた|会えた|できた|間に合った|行ってた|よかった|休んだ)', condition[0])
                and not re.search('ない|なかっ|辞め|嫌|迷惑|断っ|無理|困っ|嬉し|うれし|喜ん|楽しかった|ほっと', memo)):
            return f'「{condition[0]}」。もし声がかかっていたら、というところに、Emlisも胸がきゅっとしました。'
        weight = re.fullmatch(r'(.{4,43}(?:こと|の))が(妙に|思ったより|思いのほか|一番|いちばん|ずいぶん|なぜか)?(?:こたえた|堪えた|つらかった|悲しかった|寂しかった)', last)
        if weight and 'はず' in weight[1]:
            if weight[2] and re.search('消えて|なくなって', weight[1]):
                return f'「{last}」。そこにあるはずだったもののことを思うと、Emlisも切なくなります。'
    if moods == {'怒り'}:
        once = re.fullmatch(r'(.{1,12}しか)(.{2,18}ない)(?:んだけど|のに|んだよ|のにな)?', prior)
        if once and len(last) <= 12 and re.search(r'[一二三四五六七八九十0-9０-９]+(?:度|回|つ|分|個|枚|言)', once[1]):
            return f'「{once[1]}{once[2]}」。その「しか」に、納得のいかない気持ちが表れていますね。'
    if moods == {'不安'} and len(last) <= 51 and _personal(prior + last):
        if (re.search('(?:だろう|んだろ|だったのかな|だろうな)$', last) and re.search(
                r'どうやって|どうして|どうな|大丈夫|何を|誰が|なんで|どこで|どんな', last)
                and re.search('過ぎ|昨日|この前|先週|さっき|あのとき|あの時|先日|その間|先月', last)):
            return f'「{last}」。今になって、そのときのことが気にかかるんですね。'
    if moods <= {'喜び', '平穏', '不安', '怒り'} and '喜び' in moods:
        if re.search('嫌|後悔|悔しい|傷|気まず|痛|悲し|不幸|ひど|残念|つら|苦笑|なかったら|ばよかった|たらよかった|ない方が|失敗|無理|悪口|不満|あきらめ|嘲|言い訳', memo):
            return None
        turning = [s for s in lines if re.fullmatch(r'.{1,23}(?:て|で)(?:良かった|よかった)(?:なあ?|よ)?', s)]
        if (len(turning) == 1 and '不安' in moods and lines.index(turning[0]) > 0 and
                re.search('さっきまで|それまで|不安|気になっ|心配|緊張|どきどき|ドキドキ', lines[lines.index(turning[0])-1])):
            previous = lines[lines.index(turning[0])-1]
            if len(previous) <= 35 and _personal(previous):
                return f'「{previous}」。そこから「{turning[0]}」と聞けて、Emlisもほっとしました。'
        focus = next((x for x in lines if re.search('(?:^|、)(?:そこ|ここ|それ|この部分)(?:が|だけが|こそ)', x)), None)
        if focus and len(focus) < 55 and re.search(r'(?:うまかった|よかった|好き|面白かった|おもしろかった|おいしかった|可愛かった|嬉しかった|うれしかった)$', focus):
            if 'うまかった' in focus and not re.search('食べ|飲|味|ごはん|ひと口|一口|一本|一個|一つ|具材|おいし|美味し', focus):
                return None
            return f'「{focus}」。どこがおいしかったのかまで伺えて、Emlisも笑顔になりました。' if re.search(
                r'おいしかった|うまかった|美味しかった', focus) else f'「{focus}」。そこに目を留めたんですね。Emlisも笑顔になりました。'
        if moods != {'喜び'}:
            return None
        if re.fullmatch(r'(.{2,8})\1{1,3}', prior) and last.endswith(('したい', 'したいな', 'たいなあ')):
            if re.match('やった|うれし|嬉し|よかった|すごい|楽しい', prior):
                return f'「{last}」。そうしたくなるほどの喜びが、何度も重なる「{prior}」から伝わってきます。'
        # Read a reaction through what the writer did, not as a guess
        # about anyone else's thoughts.
        spill = re.fullmatch(r'(?:嬉しくて|うれしくて)、?(.{4,36}まで)(?:しゃべっ|喋っ|話し|語っ|書い|伝え)(?:た|てきた|ちゃった|てしまった)', last)
        if spill and len(prior) <= 21 and prior.endswith(('んだ', 'んだな', 'のか', 'だった', 'だったんだ')):
            return f'「{prior}」。そのときのうれしさが、「{spill[1]}」というところにあふれていますね。'
    if '平穏' in moods and moods <= {'平穏', '喜び'}:
        if (re.fullmatch(r'(?:今日は|今夜は|これで|今晩は).{0,15}(?:眠れそう|寝られそう|休めそう|落ち着けそう)(?:だ|です)?', last)
                and len(prior) <= 32 and not re.search('疲|つら|嫌|薬|飲|熱|痛|無理|眠れない|寂|泣|心配|後悔|悲|苦|気になる|怖|たら|なら|れば', memo)):
            return f'「{prior}」。そんなふうに振り返ったあとの「{last}」に、Emlisもほっとします。'
        if (re.fullmatch('それで(?:充分|十分)(?:な気がする|だと思う|だ|です)?', last) and
                prior.endswith(('楽しみ', '楽しみだ', '楽しみです')) and len(prior) <= 43 and _personal(prior)):
            return f'「{prior}」。楽しみにしていることが一つあって、それで十分かもしれませんね。Emlisも、そういう楽しみ方はいいなと思います。'
    return None


def shared_intent(current, excerpt):
    """A question and its answer may explain an isolated final feeling.
    Require a distinctive phrase shared by an answer and the writer's
    explicit intent. A label, name or isolated verb is not enough.
    """
    event, memo = current.get('memo_action') or '', current.get('memo') or ''
    if (set(current['emotions']) != {'喜び'} or not memo.endswith(excerpt)
            or excerpt.rstrip('。') not in ('うれしい', '嬉しい') or len(event) > 440 or len(memo) > 240
            or _guarded(event, memo) or not _personal(memo)
            or re.search('嫌|怖|残念|不安|悔し|なかった|ないの|笑われ|心配|そうじゃ|悲し|怒|無理|反対|否定|からか|まぐれ', memo + event)):
        return None
    turns = _turns(event, source=True)
    if len(turns) != 2 or not turns[0].question or turns[1].question:
        return None
    previous = _parts('memo', memo[:-len(excerpt)])
    if not previous:
        return None
    intent = re.search(r'(?:^|、)(?:私|わたし|僕|自分)が(描き|伝え|表し|見せ|書き|撮り|表現し)たかったのは'
                       r'(?:まさに|まさしく|ちょうど)?(?:あの|その|この)?([^、。]{4,26})(?:だ|だった|です)$', previous[-1].text)
    if not intent:
        return None
    point = intent[2]
    common = point.removesuffix('さ')
    # A nominalised quality (音の柔らかさ) can be predicated of
    # the very same object (音が柔らかい). Keep both sides local.
    heard = turns[1].text
    quality = re.fullmatch(r'([一-龥々ァ-ヶー]{1,8})の([一-龥々][ぁ-ん]{0,6})さ', point)
    match = common in heard
    if quality:
        predicate = quality[1] + 'が' + quality[2]
        match = match or bool(re.search(re.escape(predicate) + '(?:そう|い|かった|くて)', heard))
    if (len(common) < 4 or not re.fullmatch('[一-龥々ァ-ヶーぁ-ん]{4,20}', common)
            or not match or common in turns[0].text or common in _narration(event)
            or re.search('ない|ません|違|どっち|なかった|今度|でしたら|なら|せいで|ひどい|わから|なく|ぬ$|いまいち|けど|むしろ|微妙|つもり|たら|かも|なさそう|できず', turns[1].text)):
        return None
    return f'「{excerpt}」\n\n{intent[1]}たかった{point}が、お返事の中にも出てきたんですね。Emlisも思わず笑顔になりました。'


def _emphasis(line, mood):
    if mood not in _FEELING:
        return False
    return bool(re.search(r'(?:' + _FEELING[mood] + r')(?:です|でした|だ|なあ?|よ|ね|んだ(?:よ|よな|よね)?)?$', line))


def foreground(lines, moods, memo):
    """Choose one self-contained clause. A change in time or point of
    view may matter more than the longest statement in a diary. This is
    a last reading for a declined report or a verbatim acknowledgement.
    """
    if (len(lines) < 2 or not moods or not moods <= _FEELING.keys()
            or _OTHER.search(memo) or _RECOUNT.search(memo) or re.search(
                r'言われ|聞いた話|そう見え|らしかった|ようだった|ふり|演技|うわさ|噂|たらよかった|ればよかった|気のせい|からか|病院|体調|無理|嫌味|の話|人づて|なりすま', memo)):
        return None
    scored = []
    for i, line in enumerate(lines):
        if not 7 <= len(line) <= 52 or re.search(r'(?:から|ので|でも|って|ところで|たり|とか|だけど|けど|なら|そうで|のに|ても|たら|ずに|、)$', line):
            continue
        feeling = [m for m in moods if _emphasis(line, m)]
        shift = re.match(r'(?:それでも|だけど|けれど|でも|それなのに|ところが|なのに|ただ|一方で)、', line)
        time = re.search(r'今は|今も|今でも|今になって|今じゃ|今日は|今日も|今度は|初めて|以前は|前なら|いつもなら|帰り道|帰ってから|帰っても|そのあと|あれから|それから|あのとき|さっきまで|翌日|あの日', line)
        level = _EMPHASIS.search(line)
        notice = re.search(r'(?:と思った|と思ってた|と気づいた|って思った|って思ったよ|に気がついた|がわかった|んだなあ?|だったなあ?|だったんだ|だったんだな|てよかった|でよかった|てほしかった|たかった|かもしれない|してみたい)$', line)
        score = bool(feeling) * 5 + bool(shift) * 3 + bool(notice) * 2 + bool(time) + bool(level)
        if score:
            scored.append((score, i, line, feeling, shift, time, notice))
    if not scored:
        return None
    score, i, line, feeling, shift, time, notice = max(scored, key=lambda row: row[:2])
    if score < 2 or i < len(lines) - 1 and any(re.search(
            r'でも|だけど|ところが|けど|なくな|今は|さっきは|やっぱ|嘘|だったら|一方|ではなく|とはいえ|それなのに', x) for x in lines[i+1:]):
        return None
    if shift and i > 0 and len(lines[i-1]) <= 30 and len(lines[i-1]) + len(line) < len(memo) * 0.74:
        return f'「{lines[i-1]}」。そこから「{line}」と続くところに、Emlisは心をひかれました。' if moods == {'喜び'} else None
    if not feeling and not notice:
        return None
    if len(feeling) != 1 and len(moods) != 1:
        return None
    mood = feeling[0] if feeling else next(iter(moods))
    if not _personal(line) or re.search('なら|かもしれ|なければ|なかったら|たら|ような|だったら|聞いた|と思われ', line):
        return None
    if mood == '喜び' and not re.search('つら|不安|悔し|嫌|怖|悲し|怒|苦笑|痛|心配|泣|残念|寂し|諦め|がっかり', memo):
        if _emphasis(line, mood) and '楽しみ' in line:
            return f'「{line}」。それを思い浮かべている今も、楽しみの一部ですね。'
        if _emphasis(line, mood) or re.search(r'[てで]よかった$', line):
            return f'「{line}」。そこを一緒に喜べることが、Emlisもうれしいです。'
    if mood == '悲しみ':
        if re.search('ほっと|嬉し|うれし|よかった|安心|楽しかった|よくなった', memo):
            return None
        if re.search(r'(?:てほしかった|て欲しかった|たかった)$', line):
            if i and len(lines[i-1]) <= 33 and _personal(lines[i-1]) and '実物' in line:
                return f'「{lines[i-1]}」。そこから「{line}」と伺うと、Emlisも切なくなりました。'
            return f'「{line}」。叶ってほしかったことが、そこにあったんですね。'
        if time and notice and time[0] in ('帰り道', '帰ってから', '帰っても', 'そのあと', 'あれから', 'それから', '翌日'):
            return f'「{line}」。その場を離れてからのひと言が、Emlisには切なく響きました。' if time[0].startswith('帰') else None
    if mood == '平穏' and _emphasis(line, mood):
        return f'「{line}」。そう伺って、Emlisもほっとしました。'
    return None


def _listen(lines, moods):
    """Last resort only after discarding a uniquely aligned report.
    Use a whole, personally owned thought. No word of the draft,
    attributed quote, or interpretation of a third party is required.
    """
    if (not moods or not moods <= _FEELING.keys() or len(lines) < 2
            or not all(_personal(x) for x in lines)
            or re.search('と言われ|から聞|言ってた|誰かの|うわさ|話によ|わざと|強が|仕方なく|嫌味|ふり|うそ|なりすま|らしかった|そう見え|知らないけど|だったら|気のせい|なんて思わ', ''.join(lines))):
        return None
    # Prefer
    # a clause the writer explicitly set apart over a plain outcome.
    moments = []
    for idx, line in enumerate(lines):
        if (not 5 <= len(line) <= 50 or line.endswith(('、', 'って', 'から', 'たり', 'とか', 'ので', 'けれど', 'けど', 'なら', 'のに', 'だけど', 'が', 'ても'))
                or re.search(r'命令|言い訳|そうに見|人の話|聞いた話|べき|はず|だそう|第三者|苦笑|悪口|一人称|思い込|に見え|ないとは|かどうか|ってさ|なんて言|という話', line)):
            continue
        emphasis = re.search('せっかく|わざわざ|やっと|ようやく|初めて|はじめて|いつもなら|こんなに|何度も|何回も|あんなに|ほんの|たった|ばっかり|ばかり|まさか|めずらし|珍し|一番|いちばん|やっぱり|どうしても|本当に', line)
        change = re.search('(?:^|、)(?:今は|今日は|今じゃ|今でも|今回は|あれから|今になって|そのあと|帰ってから|帰り道|今ごろ|後から|あとから|明日は|それでも|なのに|だけど|でも|ただ|さっきまで)', line)
        contrast = re.search('のに、|けど、|けれど、|が、|なのに|一方で|と思ったら|てたのに|だったのに|まで.{1,8}た$', line)
        ending = re.search('だよなあ?|なあ|んだな|たんだ|なんだ|だな|ちゃった|しまった|だった|たかった|と思った|気づいた|気付いた|かもしれない|かなあ?|だろう|なんて|みたい|てみたい|たいな|ほしい|よかった|良かった$', line)
        score = 4 * bool(emphasis) + 3 * bool(change) + 2 * bool(contrast) + bool(ending)
        moments.append((score, idx, line, emphasis, change, contrast))
    if not moments:
        return None
    _, idx, focus, emphasis, change, contrast = max(moments, key=lambda x:x[:2])
    # No changing an uncertain outcome into an event, and no competing
    # time frame or denied emotion in a later sentence.
    if any(re.search('今は|今では|だけど|でも|けど|それなのに|ところが|とはいえ|反対|もう平気|安心した|落ち着いた|解決した', x) for x in lines[idx+1:]):
        return None
    if moods <= {'喜び', '平穏'} and not re.search(
            '危な|嫌|苦|痛|悔し|心配|つら|怖|泣|寂|残念|悲|つまら|あきらめ|焦|我慢|失敗|なかったら|たらよかった|ばよかった|気まず|やめた|断っ|怒|引っかか|もやもや|モヤモヤ', ''.join(lines)):
        if '喜び' in moods:
            if (emphasis and emphasis[0] in ('初めて', 'はじめて', 'やっと', 'ようやく')
                    and re.search('た(?:よ|なあ?|んだ)?$', focus) and not re.search('なかっ|しまっ|ない|できず|られた', focus)):
                if any('のに、' in line and re.search('前は|以前|昔|去年|当時|頃|春|夏|秋|冬|先月|先週', line)
                       for line in lines[idx+1:]):
                    return f'「{focus}」。以前のことを思い返すと、そのひと言がいっそううれしく響きますね。'
                return f'「{focus}」。その「{emphasis[0]}」を、Emlisも一緒に喜びたいです。'
            if change and change[0].lstrip('、') in ('今日は', '今回は', '今は') and any(
                    re.search('いつも|普段|ふだん|前は|以前|前なら|これまで', x) for x in lines[:idx]):
                earlier = next(x for x in lines[:idx] if re.search('いつも|普段|ふだん|前は|以前|前なら|これまで', x))
                if 'まで' in focus and focus.endswith(('聞けた', '話せた', 'しゃべれた', '話ができた')) and re.search(
                        'すぐ|もう|あっという間|時間がない|足りな|話し始め|話し出し', earlier):
                    return f'「{focus}」。いつもよりゆっくりお話しできたことが、その「まで」に表れていますね。'
                return f'「{focus}」。いつもと違う今日のこと、Emlisも一緒に喜びたいです。'
            if re.search('たい(?:なあ?|です)?$|楽しみ(?:だ|です)?$|待ち遠しい$', focus) and not re.search('たかった|ない|困|たら|なら|みたい|冷たい|眠たい|めでたい|痛い|ありがたい|重たい', focus):
                return f'「{focus}」。これからの楽しみまで伝わってきて、Emlisも笑顔になりました。'
            if re.search('のかな|気がする|かも', focus):
                return None
            if contrast or change or emphasis:
                return f'「{focus}」。その一場面が浮かんで、Emlisも笑顔になりました。'
        if moods == {'平穏'} and (contrast or change or emphasis):
            return f'「{focus}」。Emlisには、そこにほっとするような余韻がありました。'
    if moods == {'怒り'} and (contrast or emphasis or change):
        if emphasis and emphasis[0] in ('せっかく', 'わざわざ'):
            return f'「{focus}」。とくに「{emphasis[0]}」のところに、やりきれなさがにじんでいますね。'
        if 'けど、' in focus or 'のに、' in focus:
            return f'「{focus}」。その両方を伺うと、すんなりとは納得できないですね。'
    if moods == {'不安'} and (contrast or change or emphasis or idx == len(lines)-1):
        if focus.endswith(('だろう', 'かな', 'かなあ', 'かもしれない', 'かも', 'のかな', 'どうしよう')):
            return f'「{focus}」。まだわからないままなのが、気がかりですね。'
    if moods == {'悲しみ'} and (contrast or change or emphasis):
        if not re.search('笑|楽し|うれし|嬉し|よかった|幸せ|ほっと|助か|安心', focus):
            return f'「{focus}」。そのひと言が、Emlisには切なく響きました。'
    return None


def _counterpoint(lines, moods, memo):
    """Keep uncertainty and contrast. A shared feeling may belong to
    someone else. Prefer the writer's action when this is ambiguous.
    """
    if (not moods or not 2 <= len(lines) <= 6 or _OTHER.search(memo) or _RECOUNT.search(memo)
            or re.search('人の話|嫌味|誰かが|聞いた話|言わされ|という話|伝聞|話によ|見せかけ|仕方なく|ばよかった|たらよかった|失敗|迷惑|しかない|思い込|ふりを', memo)):
        return None
    first, prior, last = lines[0], lines[-2], lines[-1]
    if moods <= {'喜び', '平穏'} and not re.search(
            r'負け|失敗|悔し|嫌|心配|つら|むなしい|悲し|怖|怒|つまら|寂|残念|悪口|苦笑|仕返し|病院|自慢|嘲|冷やか|無理', memo):
        if (len(first) <= 42 and len(last) <= 39 and re.search('のに、|だったけど、', first)
                and re.search('うれしかったんだ|嬉しかったんだ|楽しかったんだ|よかったんだ', first)
                and re.match('今日[はも]|今回[はも]|今度[はも]', last) and re.search(
                    r'(?:けど|のに|でも)、?(ちょっと|少しだけ|少し|わざわざ|あえて|また).{1,12}た$', last) and _personal(last)):
            pivot = re.search('けど|のに|でも', last)[0]
            return f'「{last}」。その「{pivot}」のあとに続くところに、Emlisは思わず笑顔になりました。'
        # Do not turn "I wonder" into knowledge of someone else's mind.
        if (len(lines) == 2 and len(first) <= 38 and len(last) <= 37
                and first.endswith(('かな', 'かなあ', '気がする', 'かもしれない'))
                and re.search('やっと|ようやく|初めて|はじめて|久しぶり', first)):
            if re.search('からも|に戻っても|あとも', last) and re.search('口元|にやけ|笑顔|笑って|頬が', last):
                return f'「{first}」。そう思ったあとの「{last}」に、Emlisまで笑顔になりました。'
            if re.match('今夜|今日|明日|今度|これから', last) and re.fullmatch(r'.{3,32}(?:多め|にしよう|にした|にする|を作ろう|楽しみだ)', last):
                return f'「{first}」。そのあとにふっと「{last}」と続くのが、Emlisは好きです。'
    if moods == {'怒り'} and len(lines) >= 3 and len(last) <= 39 and _personal(last):
        repeated = re.match(r'(前回|先月|昨日|先週|去年|一昨日|前の日|この前|前)も', prior)
        if (first.startswith(('また', '今回も')) and repeated and re.search(
                'さすがに|とうとう|ついに|今度こそ|今回こそ', last) and last.endswith('た')):
            return f'{repeated[1]}に続いて今回もなんですね。「{last}」と伺うと、そこに至るまでの腹立たしさが伝わってきます。'
    if moods == {'悲しみ'} and len(last) <= 35 and len(prior) <= 38:
        emphasis = re.search(r'(?:だけ|ばかり)(?:を)?(?:考え|思[っい]|楽しみにし|待[っち])', prior)
        if (emphasis and prior.endswith(('から', 'のに', 'けど', 'んだ', 'た')) and _personal(prior + last)
                and re.search('今週|今日|ずっと|この間|毎日|一週間|一日中', prior)
                and re.search('期限|有効|までだった|予約|取っておいた|買っておいた', last)):
            return f'「{prior}」。その思いを伺ってから読むと、「{last}」がいっそう切なく響きます。'
    return None


def _reported_boundary(event, memo, moods, draft):
    """Recognise a past reply in the event, not a request to Emlis.

    Keep these two discourse roles out of ordinary admission. Require
    both a bounded, attributed dialogue and independent personal words.
    Corrections and instructions elsewhere still rule out a response.
    """
    if (not draft or len(draft) > 700 or _OTHER.search(memo) or _RECOUNT.search(memo)
            or _narration(memo) != memo or not 10 <= len(memo) <= 210):
        return None
    turns = _turns(event, source=True)
    parts = [p.text for p in _parts('memo', memo)]
    if not 2 <= len(parts) <= 5 or not turns:
        return None
    last = parts[-1]
    if (moods <= {'悲しみ', '怒り'} and moods and len(turns) == 2
            and all(t.question for t in turns) and turns[0].text.endswith('やめてくれる')
            and re.match(r'(?:って|と)(?:言ったら|頼んだら|伝えたら|お願いしたら)', turns[0].after)
            and re.search(r'友達|友人|同級生|同僚|先輩|後輩|クラス|仲間', event)
            and event.count('やめて') == 1 and dialogue_only(event, draft)):
        # The last kana of もう and first of それ are not the noun うそ.
        report = re.sub(r'([「『]もう)(?=それ|その|そう)', r'\1、', event)
        if _guarded(report.replace('やめてくれる', ''), memo):
            return None
        if (re.fullmatch(r'(?:ほか|他|周り|まわり)(?:の(?:子|人|友だち|友達|みんな)(?:たち)?)?(?:まで|も).{2,26}(?:の|こと)が'
                         r'(?:地味に|けっこう|いちばん|一番|思ったより)?(?:こたえた|堪えた|悲しかった|つらかった|辛かった)', last)
                and _personal(last)):
            return f'「{last}」。やめてほしいと伝えたときに、周りの反応もこたえたんですね。'
        return None
    # "Laughed off as a joke" describes the earlier reception of
    # a topic. It does not retract the writer's own closing wish.
    if (moods <= {'喜び', '不安'} and '喜び' in moods and len(turns) == 1 and turns[0].question
            and re.match(r'(?:って|と)(?:言っ|聞い|尋ね|話し)', turns[0].after)
            and re.search(r'(?:たびに|いつも)冗談で流されてい?た', parts[-2])
            and re.fullmatch(r'(?:今すぐ|すぐに|また)?もう(?:一回|一度)(?:その|あの)?話(?:を)?したい(?:なあ?)?', last)):
        past = re.sub(r'(?<=って)(?:普通に|すぐに|その場で)?答えて(?=、)', '', event)
        if (_guarded(past, memo.replace('冗談で流されて', '', 1)) or not _personal(last)
                or re.search('断っ|頼まれ|話したく|言いたく|嫌|強制|無理', memo)):
            return None
        # A shortened hypothetical has lost its condition. It is
        # never evidence of an agreement, decision or shared intent.
        conditional = re.fullmatch(r'(.{3,25}(?:たら|だら|なら))([^、。]{5,28})', turns[0].text)
        if (conditional and len(_MARK.findall(draft)) == 1
                and re.search('「' + re.escape(conditional[2]) + r'[？?]」(?:と|って)', draft)
                and _narration(draft) is not None
                and not re.search(r'(?:です|ました|ます|ません|でしょう)か。', _narration(draft))):
            # A change in who raised the subject requires both speakers
            # to be identifiable, and the topic itself to match.
            topic = re.match(r'(.{2,16}?)話[、を](?:こっち|こちら|自分|私)から(?:振る|する|出す)たびに', parts[-2])
            actor = re.search(r'(?:^|[、。])(?:彼|彼女|夫|妻|兄|姉|弟|妹|友達|友人)が[^がは「」]{0,14}$', event.split('「')[0])
            if (topic and actor and '「' in event and conditional[1].startswith(topic[1][:-1])
                    and topic[1].endswith(("む","る","く","す")) and len(topic[1]) >= 4 and not re.search('もし|例えば|夢|たぶん|かも|らしい|と聞いた', event)):
                return (f'こちらから話すたびに冗談で流されていたことが、今回は相手のほうから話に出たんですね。'
                        f'「{last}」。そのひと言の弾みが、Emlisにも伝わってきます。')
            return f'これまでは冗談で流されていたんですね。「{last}」というひと言から、今その話を続けたいお気持ちが伝わります。'
    return None
