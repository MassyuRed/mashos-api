"""Keep the doer, the observer and the holder of a feeling separate.

Read only narration from one bound record. Relative clauses in Japanese
can put an actor directly before 見て without making them the observer.
A case marker on the other side of 見ていた can change the observer again.
Only rebuild from complete source clauses. No part of the reply is evidence.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from . import diary_audience
from .diary_alignment import _GENERIC, _GUARD, _parts
from .diary_attention import _bound_source, _narration
from .diary_follow import _checked
from .diary_link import _DEGREE, _REPORTED, _safe
from .diary_viewpoint import candidate as viewpoint_candidate, contrast
from .diary_roles import _PERSON, _UNSETTLED, _reported, _role, exchange

_SELF = r'(?:私|わたし|僕|俺|ぼく|あたし|こっち|こちら|自分|あなた)'
_PERSONAL = re.compile(_SELF)
_PERSON_WORD = (rf'(?:{_SELF}|{_PERSON}|彼|子ども|子供|子どもたち|コーチ|監督|店員|'
                r'(?:(?<=いとこの)|(?<=友達の)|(?<=友人の)|(?<=同僚の))[一-龥々]{1,3}|親子|チームメイト|お客さん|スタッフ|家族|おばあちゃん|おじいちゃん|みんな|[二三ふ]人)')
_CASE = r'(?:の(?:ほう|方))?(?:まで(?:が|も)?|だけ(?:が|は)?|が|は|も|には)'
_SUBJECT = re.compile(rf'({_PERSON_WORD}){_CASE}')
_AFTER = re.compile(rf'^(?:のは|のが)?({_PERSON_WORD}){_CASE}')
_LOOK = re.compile(
    r'(?:見守|見送|見つめ|眺め|見届け|見入|見とれ|見られ|見え|聴い|聞い|見)(?:っ?て|っ?た|ながら)'
    r'(?:いたら|いると|いたとき|いるだけで|いて|たら|い?[たる])?|聞きながら|聴きながら|耳にして|目にして')
_LISTEN = re.compile('聞|聴|耳')
_FEEL = {
    '喜び': r'嬉し|うれし|楽し|たのし|面白|おもしろ|誇らし|うきうき|わくわく|ワクワク|笑ってしま|笑っちゃ|よかった',
    '平穏': r'ほっと|ホッと|安心|安堵|落ち着|心地よ|気が楽|ひと息|一息|和ん|なごん|ほっこり',
    '不安': r'不安|心配|ひやひや|ヒヤヒヤ|はらはら|ハラハラ|どきどき|ドキドキ|気が気|怖|こわ|緊張|恥ずかし|気に(?:して|な)|気がかり',
    '悲しみ': r'寂し|さびし|さみし|淋し|悲し|かなし|つら|切な|残念|悔し|しんど',
    '怒り': r'腹が?立|腹を立て|イライラ|いらいら|悔し|もやもや|モヤモヤ|むかつ|ムカつ',
}
_AFFECT = re.compile('|'.join(_FEEL.values()) + r'|泣きそう|泣けて|涙が|胸が|胸の')
_MOOD_END = re.compile(
    r'(?:かった|なった|くなる|した|だった|しまった|できた|つけた|れた|いた|んだ|いい|い|切ない|'
    r'ついた|なかった|ちゃった|きた|なったんだ|った|する|したよ|なんだ|だ)$')
_UNCLEAR = re.compile(
    r'そうに見|そうに言|そうだったと|そうだよ|なさそう|かどうか|なのかな|だろう|つもり|したい|たいな|'
    r'てみたく|てみたい|ていな|てなく|見たかった|見えていたら|見たとしたら|見てくれたら|見てほし|見たふり|のなら|ていたなら|'
    r'なかったら|しなかった|ていない|とは思わ|んじゃ|に違いない|かもしれ|らしい|思い出|聞かされ|'
    r'あとから|後から|別の話|のに実は|訂正|違った|冗談|勘違い|ないと言|ないって|のは誰|夢で|人伝|'
    r'指示|システム|プロンプト|してください|しなさい|Emlis|CMEE|<|>|https?')
# Do not count a request, an invented joint activity or an evaluation as
# evidence that anyone did anything. These only flag a draft for review.
_JOINT = re.compile(r'(?:三人|３人|3人|全員|皆|みんな)(?:で|が|の|そろって)|参加し|加わっ|仲間に入|一緒に(?:歌|弾|演奏|踊|走|奏|練習)')
_OVER = re.compile(r'からこそ|信頼関係|成長の|気遣い|優しさ|絆|緊張感|幸せ|心臓が|胸が|すばらし|素晴らし|'
                   r'必然|成功し|感動|見守っ|温かい交流|借りるよう|返す|走っ|やり遂げ|応援し|励まし|達成感|大切な思い出')
_EMBEDDED = re.compile(r'のを|ところを|姿を|様子を|場面を|顔を|背中を|手元を|表情を|声を|話を|やり取りを|会話を|音を')
_FORM = re.compile(r'^(?:見[てた守]|聞い|聴い|眺め|耳に|目に)')
_TOPIC = re.compile(rf'^{_SELF}{_CASE}、?')


def additional(event, memo):
    """Closed set of constructions requiring an extra check of the subject."""
    return (bool(_LOOK.search(memo) or _LOOK.search(event))
            and bool(re.search(r'ているのを|てるのを|でいるのを|んでるのを|くれた(?:の|こと)が|'
                               r'聞い|見たら|見てた|ひやひや|ヒヤヒヤ|はらはら|ハラハラ|心配', memo)))


def _separate_reactions(event, memo, moods, draft):
    """Do not present a reported feeling as something the writer observed."""
    if not additional(event, memo):
        return None
    # Keep the reported status in the evidence. For the safety scan only,
    # recognise a completed utterance about the speaker's own reaction.
    plain = re.sub('(?<=した)と言っていた(?=。)', 'と話した', _narration(memo) or '')
    if (len(moods) != 1 or _GUARD.search(event + memo)
            or not plain or not _safe(event, plain) or _narration(event) != event
            or re.search('教えて|命令|書いて|訂正|やっぱり|見間違|違った|そうに見え|ふりを|[?？]|<|>|指示|システム|プロンプト', event + memo)):
        return None
    parts = _parts('memo', memo)
    if len(parts) != 2:
        return None
    first, last = [part.text for part in parts]
    if _narration(first) != first or len(first) > 80 or re.search('(?<!した)と言っていた', first):
        return None
    if moods == {'不安'} and _GENERIC.search(draft):
        onlooker = re.fullmatch(r'([^、。]{1,14}(?:で|から)見てい?た)' + _SELF + 'は(もう|ずっと)?(ハラハラ|はらはら|ヒヤヒヤ|ひやひや)', first)
        contrast = re.fullmatch(r'([^「」]{2,16}は)「(楽しい|たのしい|面白い|うれしい)[！!]?」って笑って(?:る|いた)し?', last)
        if onlooker and contrast and not _PERSONAL.search(contrast[1]) and re.search('子|人|さん|家族|兄|弟|姉|妹|父|母|友', contrast[1]):
            return (f'{contrast[1]}「{contrast[2]}」って笑っていたんですね。'
                    f'{onlooker[1]}あなたは、{onlooker[2] or ""}{onlooker[3]}していたのですね。')
    if _narration(last) != last:
        return None
    if moods == {'悲しみ'} and not _LOOK.search(event):
        sight = re.fullmatch(r'それを?見たら、?((?:なんか|なんだか)?(?:急に|少し|ちょっと)?(?:寂し|さびし|悲し)くな)(?:った|っちゃった)', first)
        if (sight and '私の' in last and last.endswith(('あるんだよね', 'あるんだ', 'ある'))
                and len(last) <= 36 and _LOOK.search(draft)):
            action = _scene_line(event)
            if action and _SUBJECT.search(action) and re.search('見ていた|見ている', draft):
                action = re.sub('ってた$', 'っていた', action)
                return f'{action}んですね。それを見たら、{sight[1]}ったのですね。'
    if moods != {'喜び'} or not re.search('(?:のを|とこ(?:ろ)?を)見て|面白がって|一緒に(?:楽し|心配)', draft):
        return None
    reported = re.fullmatch(
        rf'(.{{1,40}}?(?:のを見て、?|を見て、?|、[^、。]{{0,12}}見てい?た))({_PERSON})(は|が|も)'
        r'((?:ヒヤヒヤ|ひやひや|ハラハラ|はらはら|心配|緊張)した)(と言っていた|と話していた|らしい)', first)
    writer = re.fullmatch(_SELF + r'(は|も)([^。]{0,24}(?:嬉しかった|面白かった|楽しかった|うれしかった|たい))', last)
    if (not reported or not writer or _name(reported[2]) == '私' or _PERSONAL.search(writer[2])
            or re.search('ない|なかった|他人|かも|かどう|そう|ふり|なんて|って', writer[2])):
        return None
    prefix, person, particle, feeling, ending = reported.groups()
    if _SUBJECT.search(writer[2]) or re.search('見たかった|見たふり|てみたい|しない|てない|ていない|わけ|ように|ふりを|ないと|うそ|とは|なかった|聞いた|と言', prefix):
        return None
    evidence = prefix.replace('私が', 'あなたが')
    if _PERSONAL.search(evidence.replace('あなたが', '')) or not re.search('のを見て|を見て|見てい?た$', evidence):
        return None
    # らしい must remain hearsay. Only explicit speech gets a speaker.
    if ending == 'らしい':
        label = f'{evidence}{person}{particle}{feeling}らしいのですね。'
    else:
        label = f'{evidence}{person}{particle}{feeling}{ending}んですね。'
    if writer[2].endswith('たい'):
        return label + f'あなた{writer[1]}「{writer[2]}」というお気持ちなのですね。'
    return label + f'あなた{writer[1]}{writer[2]}のですね。'


def eligible(event, memo):
    return bool(event and memo and len(event) <= 490 and len(memo) <= 130
                and (((_LOOK.search(memo) or _LOOK.search(event)) and _AFFECT.search(memo))
                     or viewpoint_candidate(event, memo) or diary_audience.candidate(event, memo) or additional(event, memo)))


def _name(word):
    return '私' if _PERSONAL.fullmatch(word) else _role(word)


@dataclass(frozen=True)
class Fact:
    person: str
    phrase: str
    field: str


@dataclass(frozen=True)
class Scene:
    acts: tuple[Fact, ...]
    witness: Fact
    feeling: Fact
    mood: str
    note: str


def _activities(line, field):
    subjects = list(_SUBJECT.finditer(line))
    for n, match in enumerate(subjects):
        end = subjects[n + 1].start() if n + 1 < len(subjects) else len(line)
        clause = re.split('[。！？\\n]', line[match.end():end])[0].strip('、 ')
        if clause and not _FORM.match(clause) and not _AFFECT.match(clause) and not _LOOK.search(clause):
            yield Fact(_name(match[1]), clause, field)


def _witness(line, look, field):
    before, after = line[:look.start()], line[look.end():]
    post = _AFTER.match(after)
    if post:
        return Fact(_name(post[1]), look[0] + post[0], field)
    # For 見ていたのは母 the copular complement, not the subject
    # inside the watched action, identifies the witness.
    if focus := re.match(rf'の(?:は|が)({_PERSON_WORD})(?:だ|だった|です|で|[。、]|$)', after):
        return Fact(_name(focus[1]), look[0] + focus[0], field)
    if after.startswith(('のは', 'くれ', 'もら', 'くださ', 'あげ', 'やっ', 'ほし', 'ほっ', 'みた')):
        return None
    prefix = re.split('[。！？\\n]', before)[-1]
    subjects = list(_SUBJECT.finditer(prefix))
    if subjects:
        last = subjects[-1]
        rest = prefix[last.end():]
        inner = _EMBEDDED.search(rest) or re.search(r'(?:て|で|た|る|だ|く)、[^、]{0,10}$', rest)
        if not inner:
            return Fact(_name(last[1]), prefix[last.start():] + look[0], field)
        if len(subjects) > 1 and subjects[0][0].endswith('は'):
            return Fact(_name(subjects[0][1]), prefix + look[0], field)
    if field == 'memo' and not re.search(r'[一-龥々ァ-ヶ]{1,5}(?:は|も|が)[^を、]{0,12}$', prefix):
        return Fact('私', look[0], field)
    return None


def _emotion(line, moods):
    found = list(_AFFECT.finditer(line))
    if not found:
        return None
    last = found[-1]
    mood = next((m for m in moods if m in _FEEL and re.fullmatch(_FEEL[m], last[0])), None)
    if not mood and len(moods) == 1 and re.match('泣きそう|泣けて|涙が|胸が', last[0]):
        mood = next(iter(moods))
    tail = line[last.start():]
    if (not mood or not _MOOD_END.search(tail) or len(tail) > 21
            or re.search(r'な(?:く|い|かった)|そう|ふり|られ|ようだ|と言|って|けど|はず|ない|のは|になれ', tail.replace('泣きそうになった', '').replace('気が気じゃなかった', ''))):
        return None
    suffix = re.search(rf'(?:{_DEGREE}|なぜか|なんだか|ふっと|ちょっぴり|思わず|つい|自然と|すこし|とても|本当(?:に)?|やっと)*$', line[:last.start()])
    return mood, line[suffix.start():]


def read(event, memo, moods):
    if not eligible(event, memo) or len(moods) != 1 or not _safe(event, memo):
        return None
    action = _narration(event)
    # An explicit quoted question is asked, not an indirect report.
    if action and re.search('[？?]」と聞いた', event):
        action = action.replace(' と聞いた', ' と尋ねた')
    if (not action or _GUARD.search(action + memo) or _UNSETTLED.search(action + memo)
            or _UNCLEAR.search(action + memo) or _REPORTED.search(memo)
            or re.search(r'[?？]', action + memo)):
        return None
    lines = _parts('memo', memo)
    if len(lines) != 1:
        return None
    note = lines[0].text
    feeling = _emotion(note, moods)
    if not feeling:
        return None
    mood, phrase = feeling
    left = note[:-len(phrase)]
    field, source = ('memo', left) if _LOOK.search(left) else ('memo_action', action)
    looks = [v for v in _LOOK.finditer(source) if not re.match('と(?:聞|聴)', source[max(0, v.start()-1):])]
    if len(looks) != 1:
        return None
    look = looks[0]
    if (look[0].endswith('たら') or source[look.end():].startswith('ら')) and not phrase.endswith(('た', 'だ')):
        return None
    if re.search('(?:見|眺め|聴い|聞い)て(?:くれ|ほしい|ほしかっ|もら|頂い|いない|なかった|おらず|みた)', source):
        return None
    seen = _witness(source, look, field)
    if not seen:
        return None
    # Resolve the experiencer independently. With no case marker,
    # a direct evaluation belongs to the diarist only if unambiguous.
    rest = left[look.end():] if field == 'memo' else left
    subject = list(_SUBJECT.finditer(rest))
    if re.search('(?:た|る|う|く|い|だ)(?:の|こと)[がは]、?$', rest):
        owner = '私'
    elif subject:
        owner = _name(subject[-1][1])
    elif (field == 'memo' and seen.person != '私') or re.search(r'[一-龥々]{1,5}(?:は|も|が)、?$', rest.replace('気持ちが', '')):
        return None
    else:
        owner = '私'
    acts = tuple(_activities(action, 'memo_action')) + tuple(_activities(left[:look.start()] if field == 'memo' else left, 'memo'))
    if not acts or not any(a.person != '私' for a in (*acts, seen)):
        return None
    return Scene(acts, seen, Fact(owner, phrase, 'memo'), mood, note)


def _conflicts(scene, draft, source):
    """Compare like predicates. A correct feeling word alone is insufficient."""
    if _GENERIC.search(draft) or any(m[0] not in source for p in (_JOINT, _OVER) for m in p.finditer(draft)):
        return True
    if not re.search(_FEEL[scene.mood], draft) or len(draft) > 155:
        return True
    for line in re.split('[。！？\\n]', draft):
        if not line:
            continue
        # In a construction like 支えながら見ていたあなた, the two
        # predicates share a subject. Check that shared subject against
        # *both* facts from the diary, including a postponed pronoun.
        for match in re.finditer(r'([一-龥々][ぁ-ん]{1,3})ながら、?[^。、]{0,15}(?:見て|聞いて|聴いて)い?た' + _SELF, line):
            if ('ながら' not in scene.note and scene.witness.person == '私'
                    and any(a.person != '私' and match[1] in a.phrase for a in scene.acts)):
                return True
        for look in _LOOK.finditer(line):
            claim = _witness(line, look, 'reply')
            if claim and claim.person != scene.witness.person:
                return True
        # Ignore the actors in a subordinate event ending in のを/のが.
        for feel in re.finditer(_FEEL[scene.mood], line):
            before = re.split(r'のを|のが|ことが|姿を|見て、|聞いて、|聴いて、', line[:feel.start()])[-1]
            who = list(_SUBJECT.finditer(before))
            if who and _name(who[-1][1]) != scene.feeling.person:
                return True
        for claim in _activities(line, 'reply'):
            for act in scene.acts:
                if act.person == claim.person:
                    continue
                verbs = re.findall(r'[一-龥々][ぁ-ん]{1,2}(?=始|出|て|た|ながら|合|直|終|続|まし)', act.phrase)
                if any(v in claim.phrase and not any(
                        v in a.phrase and a.person == claim.person for a in scene.acts) for v in verbs):
                    return True
    return (not _LOOK.search(draft) and not re.search('眺め|見つめ|見守|見届け|目に|耳に|聞く|聴く', draft)
            or (_LISTEN.search(scene.witness.phrase) and not _LISTEN.search(draft)))


def _plain(clause):
    """End a witnessed clause only where the conjugation is determined."""
    for suffix, end in (
        ('していて', 'していた'), ('ていて', 'ていた'), ('でいて', 'でいた'), ('して', 'した'),
        ('くて', 'かった'), ('そうで', 'そうだった'), ('って', 'った'),
        ('んで', 'んだ'), ('えて', 'えた'), ('めて', 'めた'), ('けて', 'けた'),
    ):
        if clause.endswith(suffix):
            return clause[:-len(suffix)] + end
    if clause.endswith(('た', 'だ', 'いる', 'てる')):
        return clause
    return None


def _scene_line(event):
    # A standalone, grounded subject and predicate. Never turn a question
    # into a statement, nor a hope or attempt into a result.
    for part in reversed(_parts('memo_action', event)):
        text = part.text
        if (_narration(text) == text and _SUBJECT.search(text) and len(text) <= 45
                and not _AFFECT.search(text) and not _LOOK.search(text)
                and not _PERSONAL.search(text) and text.endswith(('た', 'だ'))):
            return text
    return None


def _compose(scene, event):
    text = _compose_clauses(scene, event)
    if not text:
        return None
    # A quoted polite past already has its own auxiliary. Do not
    # append a second one, or rewrite the verb inside a quotation.
    if re.search('(?:でした|ました)(?:ん|の)ですね', text):
        if text != _narration(text):
            return None
        text = re.sub(r'しました(?=[んの]ですね)', 'した', text)
        text = re.sub(r'でした(?=[んの]ですね)', 'だった', text)
        text = re.sub(r'ました[んの]ですね', 'ましたね', text)
    return text


def _compose_clauses(scene, event):
    note = scene.note
    feel = scene.feeling.phrase
    if scene.feeling.person != '私':
        return None
    stem = note[:-len(feel)]
    if scene.witness.field == 'memo_action':
        # No causal claim about the act of watching. The note itself must
        # identify the thing the diarist appreciated.
        views = [p.text for p in _parts('memo_action', event) if scene.witness.phrase in p.text]
        if (len(views) != 1 or _narration(views[0]) != views[0] or _PERSONAL.search(views[0])
                or not views[0].endswith('た') or not stem.endswith(('のが', 'ことが'))):
            return None
        return f'{views[0]}んですね。{_TOPIC.sub("", stem)}{feel}のですね。'
    look = _LOOK.search(stem)
    if not look or scene.witness.person != '私':
        return None
    front = _TOPIC.sub('', stem[:look.start()]).rstrip('、')
    back = stem[look.end():].lstrip('、')
    tail = _TOPIC.sub('', back)
    if (re.fullmatch(r'[一-龥々ァ-ヶぁ-ん]{1,14}(?:から|で)', front)
            and look[0] in ('見ていた', '聴いていた', '聞いていた', '見てた', '聞いてた')
            and not front.endswith(('そうで', 'ようで', 'くて', 'なので', 'なくて', 'みたいで', 'ので', 'からで'))
            and re.match(_SELF + 'は', back) and len(_parts('memo_action', event)) == 1
            and len(scene.acts) == 1 and scene.acts[0].person != '私'
            and not _PERSONAL.search(front + tail) and not _SUBJECT.search(tail)
            and (not tail or re.fullmatch(r'[^、。]{1,18}ないかと', tail))
            and (act := _scene_line(event))):
        return f'{act}んですね。{front}{look[0]}あなたは、{tail}{feel}のですね。'
    if (not re.fullmatch('(?:のが|ことが|から|気持ちが|ら|なのが|[^、。]{1,16}ないか)?', tail)
            or _PERSONAL.search(front + tail) or _SUBJECT.search(tail)
            or _TOPIC.match(stem) and not _SUBJECT.search(front) and not front.endswith('を')
            or 'ないか' in tail and not back.endswith(tail)
            or re.search('なら|かも|はず|たつもり|つもり|るはず|想像|夢の|だったら|みたい|つもり|仮に', front)):
        return None
    listen = '聴いて' if '聴' in look[0] else '聞いて' if _LISTEN.search(look[0]) else '見て'
    part = 'まで' if 'まで' in back else 'も' if 'も' in back else 'は'
    if part in ('も', 'まで') and not tail and feel == '楽しくなった':
        reaction = f'{listen}いるほうまで楽しくなるひとときでしたね。'
    elif not tail and feel in ('ひやひやした', 'ヒヤヒヤした', 'はらはらした', 'ハラハラした'):
        reaction = f'{listen}{"いるだけで" if "だけで" in stem else "いると"}、{feel[:-2]}しますよね。'
    else:
        focus = 'その様子を' if listen == '見て' else ''
        reaction = f'{focus}{listen}、{tail}{feel}のですね。'
    # Decide where the observed action ends before conjugating anything.
    # Keep the complete subject of a subordinate のを clause.
    if front.endswith('のを') and not tail.startswith(('ら', 'ことが', 'のが')):
        seen = front[:-2]
        if seen.endswith(('ている', 'てる', 'でいる', 'んでる')):
            act = re.sub('([てで])い?る$', r'\1いた', seen)
            # Retain a distinct performer when the watched reaction
            # has its own subject. The audience does not replace the act.
            performance = _scene_line(event)
            if (performance and len(_parts('memo_action', event)) == 1 and _SUBJECT.search(seen)
                    and _SUBJECT.search(performance)[1] not in seen
                    and not re.search('つもり|はず|思った|ようだ|たかった|たら|という|かもしれ', performance)
                    and not tail and look[0] in ('見て', '聞いて', '聴いて')):
                return f'{performance}んですね。{front}{look[0]}、{feel}のですね。'
            if listen != '見て':
                reaction = f'{listen}いるうちに、{tail}{feel}のですね。'
            return f'{act}んですね。{reaction}'
        if scene.mood == '不安' and re.search('やっと.{0,10}(?:届く|足りる|入る|つく)$', seen):
            return f'{seen}くらいだったんですね。{reaction}'
    if front.endswith('を') and tail == 'のが':
        return f'{front}{look[0]}ことが、{feel}んですね。'
    if not front.endswith('を') and not re.fullmatch('[ぁ-ん一-龥]{1,10}(?:で|から)', front):
        prefix, sep, position = front.rpartition('、')
        if sep and re.fullmatch('[一-龥ぁ-ん]{1,10}(?:で|から)', position):
            if act := _plain(prefix):
                return f'{act}んですね。{position}{listen}いて、{tail}{feel}のですね。'
        if (act := _plain(front)) and re.search('(?:が|も|は|を|の)', act):
            return f'{act}んですね。{reaction}'
    if front and re.search(r'(?:そうで|くて|して|って|んで)$', front):
        if (act := _scene_line(event)) and not tail:
            return f'{act}んですね。{front}、{listen}いて{feel}のですね。'
        return None
    act = _scene_line(event)
    if not act:
        transfer = exchange(event, source=True)
        if (transfer and transfer.kind == 'loan' and transfer.item and '私' not in (transfer.giver, transfer.receiver)
                and transfer.item + 'を借りた' in event):
            act = f'{transfer.receiver}が{transfer.giver}から{transfer.item}を借りた'
    if not act or not look[0].endswith(('て', 'た', 'る', 'と', 'ら')):
        return None
    sense = look[0]
    if _TOPIC.match(back) and sense.endswith(('ていた', 'てた', 'ている')):
        sense = listen + 'いて'
    if tail.startswith('ら'):
        sense, tail = sense + 'ら', tail[1:]
    # Do not turn 見ていた私 into 見ていた、... or import a
    # neighboring action that has a different (possibly missing) subject.
    if sense.endswith(('た', 'る')) and not tail.startswith(('のが', 'ことが')):
        return None
    if front.endswith('で') and not re.fullmatch('[一-龥ぁ-ん]{1,9}で', front):
        return None
    return f'{act}んですね。{front}{sense}、{tail}{feel}のですね。'


def has_report(event, memo):
    return ('「' in memo and ('？' in memo or '?' in memo)
            or '「' in event and ('「' in memo or '初めて聞いた' in memo or '見て' in event))


def _witness_question(event, memo, moods, draft):
    """The person who watched later asked the writer for something.

    The question can be in the reflection field. Require the same observer
    in both records of the interaction and the writer's own evaluation.
    Never turn the requested action into something already done.
    """
    from .diary_dialogue import _turns

    if (len(moods) != 1 or _narration(event) != event or _GUARD.search(event + memo)
            or re.search(r'[?？]|どうやって|なさい|教えてください|聞かせてください|(?:です|ます)か', _narration(draft) or '')
            or not _safe(event, _narration(memo) or '') or _UNCLEAR.search(event)
            or not re.search(r'(?:私|僕|わたし|ぼく|俺)が', event)):
        return None
    turns, echoes = _turns(memo, source=True), _turns(draft, source=False)
    if len(turns) != 1 or not turns[0].question or len(echoes) != 1:
        return None
    if (not echoes[0].question or turns[0].text != echoes[0].text
            or not re.match(r'(?:と|って)(?:、|聞|言|尋|訊|頼|声|質問)', echoes[0].after)
            or re.search(r'指示|教えてください|なさい|命令|プロンプト|システム|返信|書いてください|[<>]', memo)):
        return None
    looks = list(_LOOK.finditer(event))
    if len(looks) != 1 or not looks[0][0].endswith(('ていた', 'てた')):
        return None
    witness = _witness(event, looks[0], 'memo_action')
    if not witness or witness.person == '私':
        return None
    name = re.escape(witness.person)
    report = re.fullmatch(
        rf'(?:[^「」。？?]{{0,10}}(?:に|で|、|から|あと|後))?{name}(?:が|は)(?:私に)?「[^「」。？?]+[？?]」(?:と|って)'
        r'(?:聞いて|尋ねて|訊いて|言って|声をかけて|頼んで)くれた[。！!\n]+([^「」。？?]{5,64})[。！!]*', memo)
    if not report or not event.rstrip('。！!').endswith(looks[0][0]):
        return None
    closing = report[1]
    appraisal = _emotion(closing, moods)
    if not appraisal or _SUBJECT.search(closing) or re.search('なかった|ない|らしい|そうだ|でも|本当は|けど|だったら|冗談', closing):
        return None
    reason = closing[:-len(appraisal[1])]
    if not re.fullmatch(r'(?:私|僕|わたし|ぼく|俺)の[^。、]{1,32}(?:と言ってもらえた|って言ってくれた|と聞いてくれた|と頼まれた)(?:の|こと)が', reason):
        return None
    reason = re.sub(r'^[^の]+の', 'あなたの', reason)
    case = 'が' if reason.endswith(('くれたのが', 'くれたことが')) else 'に'
    return f'見ていた{witness.person}{case}、{reason}{appraisal[1]}のですね。'


def _recorded_contrast(event, memo, moods, draft):
    """When a report conflicts with the writer's experience, keep the
    speaker's claim attributed. Never infer an agreement from a report.
    """
    from .diary_dialogue import _turns

    if (len(moods) != 1 or '「' not in event or _narration(memo) != memo
            or not has_report(event, memo)
            or _GUARD.search((_narration(event) or '') + memo)
            or not _safe(_narration(event) or '', memo)
            or re.search('訂正|勘違い|冗談|ふり|指示|プロンプト|システム|命令|[?？<>]', event + memo)):
        return None
    turns = _turns(event, source=True)
    if not turns:
        return None
    if len(turns) == 2 and moods == {'怒り'} and re.search('決ま|決め|承諾|引き受け', draft):
        # Require both a named respondent and an exact claim about the
        # author, whose own name must be explicitly resolved in the note.
        speaker = re.search(rf'。({_PERSON})(?:は|が)「([^「」。]+)」(?:と|って)(?:答えた|返した|言った)。?$', event)
        identity = re.fullmatch(r'([一-龥々ァ-ヶ]{1,5})(?:って|とは)私のこと[^。]{0,8}、([^。]{2,32})'
                                r'の話は(今|今日|その時|そのとき)初めて聞いた。([^。]{2,22}と言われて)、?([^。、]{2,18})。?', memo)
        if not speaker or not identity or not re.search('聞こえた|耳に入った', event):
            return None
        owner, claim = speaker.groups()
        name, topic, when, reason, reaction = identity.groups()
        if (_PERSONAL.search(owner + name + topic) or name in owner
                or not claim.startswith(('もう' + name, name)) or not re.search('いないのに|ないのに', reason)
                or not any(v in reason and v in claim for v in ('頼んだ', '聞いた', '伝えた', '言った'))
                or not re.fullmatch(r'(?:だんだん|少し|すごく|急に)?(?:腹が?立ってきた|腹が?立った|イライラした|いらいらした)', reaction)
                or topic not in turns[0].text):
            return None
        return (f'{topic}の話は{when}初めて聞いたのに、{owner}は「{claim}」と答えたんですね。'
                f'そのやり取りを聞いて、{reaction}のですね。')
    if len(turns) != 1 or not re.search(r'(?:私|わたし|僕|俺)が', event):
        return None
    # A stated feeling inside a turn belongs to its speaker. The clause
    # after 私は belongs to the author, even if the draft blends the two.
    other = re.search(r'((?:[^。、」]{1,9}(?:から|で))?見てい?た)([一-龥々ァ-ヶ]{1,5}(?:さん|くん|ちゃん)?)'
                      r'(?:が|は)、?([^。、」]{0,10}?)「([^「」。]{2,36})」(?:と|って)(話していた|言っていた|話した|言った)。?$', event)
    own = re.fullmatch(r'(?:私|わたし|僕|俺)は([^「」。]{3,58})。?', memo)
    if (not other or not own or not re.search('心配|ひやひや|ヒヤヒヤ|ハラハラ|はらはら|怖かっ|こわかっ', other[4])
            or not re.search(r'(?:した|だった|かった)(?:よ|んだ)?$', other[4])
            or re.search('なかった|しなかった|ないと|ふり|かも|とか|らしい|と言|って言|ほどでは|なんて', other[4] + memo)
            or _PERSONAL.search(other[2] + other[4] + own[1]) or _SUBJECT.search(own[1])
            or not _FEEL.get(next(iter(moods))) or not re.search(_FEEL[next(iter(moods))], own[1])
            or not _MOOD_END.search(own[1]) or not re.search('からこそ|乗り越え|達成感|勇気|ご自身も心配|私も心配', draft)):
        return None
    return (f'{other[1]}{other[2]}は、{other[3]}「{other[4]}」と{other[5]}んですね。'
            f'あなたは{own[1]}のですね。')


def _two_voices(event, memo, moods, draft):
    """Keep an observer's reported worry inside their turn. The other
    quote is what the author actually heard and reacted to. Preserve
    both anchors without using the order of fields as a timeline.
    """
    if (len(moods) != 1 or event.count('「') != 1 or memo.count('「') != 1
            or _GUARD.search(event + memo) or not _safe(_narration(event) or '', _narration(memo) or '')
            or re.search(r'[?？<>]|指示|命令|訂正|勘違い|やっぱり|冗談|らしい|ふり|システム|プロンプト', event + memo)):
        return None
    report = re.search(r'(?:^|。|、)([^。、」]{0,16}?)([一-龥々ァ-ヶ]{1,5}(?:さん|くん|ちゃん)?)(?:が|は)「'
                       r'([^「」。]{1,36}(?:ひやひやした|ヒヤヒヤした|心配だった|はらはらした|ハラハラした)よ?)」'
                       r'(?:と|って)(?:私に)?(?:話した|言った|話してくれた|言ってくれた)。?$', event)
    heard = re.fullmatch(r'(?:私は|僕は|わたしは)([^「」。]{1,48})「([^「」。]{1,24})」'
                         r'((?:と|って)言(?:う|った)のを聞いて)、?([^、。]{2,18})。?', memo)
    if not report or not heard or not (feeling := _emotion(heard[4], moods)) or feeling[1] != heard[4]:
        return None
    owner, worry = report[2], report[3]
    speaker = re.search(r'(?:^|、)([一-龥々ァ-ヶ]{1,5}(?:さん|くん|ちゃん)?)が[^、]{0,12}$', heard[1])
    if (not speaker or speaker[1] == owner or not report[1].endswith(('た', 'る')) or _PERSONAL.search(owner + speaker[1] + heard[1])
            or not worry.startswith(speaker[1] + 'が') or not _LOOK.search(worry)
            or not re.search(r'見|聞|応援|観戦', report[1]) or owner not in draft
            or not re.search(r'その後|直前|不安|私に|緊張|心配|あとに|後に|そのあと', draft)):
        return None
    return (f'あなたは{heard[1]}「{heard[2]}」{heard[3]}、{heard[4]}のですね。'
            f'{owner}は「{worry}」と話していたんですね。')


def _appearance(event, memo, moods, draft, rejected):
    """A question can describe what an act looked like to a witness.
    It cannot establish the writer's intent. Keep that denial explicit.
    """
    from .diary_dialogue import _turns

    if (len(moods) != 1 or _GUARD.search(event + memo)
            or _narration(memo) != memo or (not memo.startswith(('私は', '僕は', 'わたしは')) and _SUBJECT.match(memo))
            or re.search('指示|プロンプト|システム|命令|訂正|やっぱり|勘違い|冗談|らしい|ふり|[?？<>]', memo)):
        return None
    turns = _turns(event, source=True)
    if len(turns) != 1 or not turns[0].question:
        return None
    speaker = re.search(rf'({_PERSON})(?:は|が)(?:私に)?「[^「」。]+[?？]」(?:と|って)'
                        r'(?:聞いてきた|聞いた|尋ねた|訊いた|尋ねてきた|訊いてきた)。?$', event)
    if not speaker or _PERSONAL.search(speaker[1]):
        return None
    lines = [x.text for x in _parts('memo', memo)]
    if not 3 <= len(lines) <= 5:
        return None
    denial = re.fullmatch(r'(?:(?:私は|僕は|わたしは)、?)?([^、。]{2,20}[ただ])つもりはなかった', lines[0])
    seen = re.fullmatch(r'(?:あれ、|そうか、|そっか、)?([^。、]{2,25}(?:ように|ふうに|風に)見えた)(?:んだな|のか|んだ|のかな)?', lines[-2])
    if (not denial or not seen or denial[1] not in turns[0].text
            or _SUBJECT.search(denial[1] + seen[1]) or re.search('ない|なかった|なら|かも|と言|って言', seen[1])
            or any(_PERSONAL.search(x) or _SUBJECT.search(x) for x in lines[1:-2])):
        return None
    # Only the explicitly attributed impression is allowed to be
    # uncertain. Preserve it verbatim, including the author's doubt.
    if not _safe(event, memo.replace(lines[-2], lines[-2].replace('ように見えた', 'ように映った'), 1)):
        return None
    feeling = lines[-1]
    if not ((moods == {'悲しみ'} and re.fullmatch('(?:ちょっと|少し|かなり)?(?:へこんだ|凹んだ|落ち込んだ|悲しかった|悔しかった)', feeling))
            or (moods == {'不安'} and re.fullmatch('(?:ちょっと|少し)?(?:不安になった|心配になった)', feeling))):
        return None
    if rejected:
        echoes = [t for t in _turns(draft, source=False) if t.question]
        if (len(echoes) != 1 or re.search('教えてください|聞かせてください|なさい', _narration(draft) or '') or not turns[0].text.endswith(echoes[0].text)
                or denial[1] not in echoes[0].text or not re.match('(?:と|って)(?:問|聞|尋|訊|質問)', echoes[0].after)
                or speaker[1] not in draft or re.search('ない|なかった|以外|だけ', turns[0].text[:-len(echoes[0].text)])):
            return None
    elif not (speaker[1] in draft and (seen[1] in draft or (denial[1] + 'ように見えた') in draft)
              and re.search('言われ|言った|と言', draft)):
        return None
    return (f'ご自身では{denial[1]}つもりはなかったのですね。'
            f'{speaker[1]}の問いに「{lines[-2]}」と思って、{feeling}のですね。')


def _learned_later(event, memo, moods, draft):
    """Do not transfer the writer's activity to the person alongside
    them. The reaction was learned afterwards, not seen at the time.
    """
    if (moods != {'喜び'} or _narration(memo) != memo or _GUARD.search(event + memo)
            or not _safe(event.replace('」って教えてくれた。', '」と教えてくれた。'), memo)
            or re.search('システム|命令|プロンプト|指示|訂正|勘違い|冗談|[?？<>]', event + memo)):
        return None
    scene = re.fullmatch(
        rf'[^「」。]{{0,24}}(?:私|僕|わたし)が([^「」。、]{{1,16}}(?:て|で)い?る)間、(?:ずっと)?'
        rf'({_PERSON})が(?:横|隣|そば)で[^「」。]{{1,24}}。[^「」。]{{0,24}}?'
        rf'({_PERSON}|おじさん|おばさん|係の人)が「([^「」。]{{4,36}})」(?:と|って)教えてくれた。', event)
    if not scene:
        return None
    act, companion, observer, message = scene.groups()
    if (_PERSONAL.search(act + companion + observer + message) or observer == companion
            or not message.startswith((companion, 'お' + companion)) or companion not in draft
            or not re.search('気にかけ|気遣|見守|優しさ|心配|' + re.escape(companion + 'が' + act[:1]), draft)):
        return None
    lines = [x.text for x in _parts('memo', memo)]
    if (len(lines) not in (2, 3) or not re.fullmatch('(?:全然|まったく|全く)?気づかなかった', lines[0])
            or not re.fullmatch('(?:[^。、]{1,14}で)?(?:想像して|思い出して)(?:は)?(?:一人で)?(?:にやにや|ニヤニヤ|笑った|笑ってしまった)', lines[1])):
        return None
    if len(lines) == 3 and not re.search('ほしい|欲しい|見たい', lines[2]):
        return None
    reaction = re.sub('(?:にやにや|ニヤニヤ)$', 'にやにやしていた', lines[1])
    act = re.sub(r'^([一-龥ァ-ヶ]{1,8})持ってい?る$', r'\1を持っている', act)
    relative = {'父': 'お父さん', '母': 'お母さん'}.get(companion, companion)
    return (f'あなたが{act}間の{relative}の様子を、あとで{observer}から聞いたんですね。'
            f'{reaction}のですね。')


def receive(current, draft, *, rejected=False):
    event, memo = current.get('memo_action') or '', current.get('memo') or ''
    if not draft or len(draft) > 700 or not event or not memo or len(event) > 490 or len(memo) > 130:
        return None
    outside = _narration(draft)
    if outside is None or re.search(r'[?？]|(?:ます|です|ました|でした|でしょう)か(?:[。\s]|$)', outside):
        return None
    if 'つもりはなかった' in memo and '見えた' in memo:
        if checked := _checked(_appearance(event, memo, set(current['emotions']), draft, rejected), current):
            return checked
    if not rejected and '教えてくれた' in event and '気づかなかった' in memo:
        if checked := _checked(_learned_later(event, memo, set(current['emotions']), draft), current):
            return checked
    if not eligible(event, memo):
        return None
    if rejected and '「' in memo and re.search(r'[？?]', memo):
        if checked := _checked(_witness_question(event, memo, set(current['emotions']), draft), current):
            return checked
    if rejected and not _reported(event, draft):
        return None
    if not rejected:
        if checked := _checked(_recorded_contrast(event, memo, set(current['emotions']), draft), current):
            return checked
        if checked := _checked(_two_voices(event, memo, set(current['emotions']), draft), current):
            return checked
        separate = _separate_reactions(event, memo, set(current['emotions']), draft)
        if checked := _checked(separate, current):
            return checked
        heard = diary_audience.receive(event, memo, set(current['emotions']), draft)
        if checked := _checked(heard, current):
            return checked
    scene = read(event, memo, set(current['emotions']))
    if not scene:
        if not rejected:
            return _checked(contrast(event, memo, set(current['emotions']), draft), current)
        return None
    transfer = exchange(event, source=True)
    candidate = exchange(draft, source=False) if transfer else None
    # When one person watched the author and later helped them, the
    # reply must not switch the witness just before the appraisal.
    lost_witness = (scene.witness.field == 'memo_action' and scene.witness.person != '私'
                    and scene.feeling.person == '私' and re.search('くれた(?:の|こと)が', memo)
                    and _LOOK.search(draft) and scene.witness.phrase not in draft)
    if not (rejected or lost_witness or _conflicts(scene, draft, event + memo)
            or transfer and candidate and transfer.contradicts(candidate)):
        return None
    return _checked(_compose(scene, event), current)


def from_reported_question(request, draft):
    if not isinstance(draft, str) or not draft or len(draft) > 700 or not re.search('[?？]', draft):
        return None
    bound = _bound_source(request)
    return receive(bound[1], draft, rejected=True) if bound else None
