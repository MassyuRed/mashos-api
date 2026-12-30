"""Distinguish a listener, an addressee, and a reported speaker.

An onlooker's diary is not an event Emlis witnessed. Prefer the actual
attributed utterance and the writer's report of what happened next. Do
not turn an implicit audience into a recipient, or a listener into a
second speaker. Only complete, locally attributed clauses may be used.
"""
from __future__ import annotations

import re

from .diary_alignment import _GUARD, _parts
from .diary_attention import _narration
from .diary_link import _safe
from .diary_roles import _PERSON
from .diary_viewpoint import _TONE, _VOICES, _plain

_PERCEPTION = re.compile('聞い|聴い|見て|見た|見まし|見届け|眺め|目に|耳に|聞こえ')
_OWNER = r'(?:私|わたし|僕|俺)'
_PARTY = rf'(?:{_PERSON}|係の人|参加者|お客さん|[一-龥々]{{2,4}})'
_SPEECH = re.compile(r'「([^「」？?。]{1,36})」')
_BOUNDARY = re.compile(
    r'[『』“”"（）。]{2,}|[?？]|指示|命令|システム|プロンプト|生成して|返信して|書いて|教えてください|'
    r'無視して|やめて|取り消|訂正|言い直|誤解|思い違い|聞いた話|によると|ふりを|見ていない|'
    r'見てみたい|してほしい|ほしかった|してみたかった|と言われたそう|Emlis|CMEE|自傷|暴力|死|殺|虐待|https?')
_MODEL = re.compile(r'Emlis\s*(?:も|は|が|自身が|も一緒に)[^。]{0,26}?(?:見ていま|見ていた|目にし|目撃|聞いていま|聞きまし|そこにい|その場にい)')
_ASIDE = re.compile(r'^(?P<place>.{0,18}?)(?P<verb>聞い|聴い|見)てい?た(?:私|わたし|僕|俺)(?:は|も|が)、?(?P<point>.+)$')


def candidate(event, memo):
    return bool('「' in event + memo and _PERCEPTION.search(memo))


def _end(text):
    if text.endswith(('ました', 'です')):
        return text + 'ね。'
    return text + 'んですね。'


def _sole_report(text):
    if text.count('「') != 1 or text.count('」') != 1 or _narration(text) is None:
        return None
    speech = _SPEECH.search(text)
    if not speech:
        return None
    return text[:speech.start()], speech[1], text[speech.end():]


def _heard(event, point, draft):
    # A directly quoted speech act with a marked speaker and addressee,
    # followed by a cleft that names the person who actually felt it.
    match = re.fullmatch(r'(.{0,24}(?:聞いて|聴いて|見て))、?(.{1,24}た)のは' + _OWNER + r'(?:のほう|の方|だった)?', point)
    if not match or not re.search('言われ|かけられ|もらった|あなたに|あなたが|伝えられ', draft):
        return None
    if not re.fullmatch(r'(?:それを|その声を|そばで|横で|近くで)?(?:聞いて|聴いて|見て)', match[1]):
        return None
    report = _sole_report(event)
    if not report:
        return None
    before, words, after = report
    pair = re.search(rf'({_PARTY})(?:が|は)({_PARTY})に$', before)
    if (not pair or pair[1] == pair[2] or re.search(_OWNER, pair[0]) or not re.fullmatch(
            r'(?:って|と)(?:言った|声をかけた|言っていた|伝えた)?[。！]?', after)):
        return None
    verb = '見て' if match[1].endswith('見て') else match[1][-3:]
    return (f'{pair[0]}「{words}」と声をかけたんですね。'
            f'それを{verb}、{match[2]}のはあなたのほうだったのですね。')


def _beside(notes, draft):
    # A complete first sentence in the reflection itself can supply the
    # actor. Quoted words are never emitted without their original label.
    if len(notes) != 2 or not (aside := _ASIDE.fullmatch(notes[1])):
        return None
    report = _sole_report(notes[0])
    if not report:
        return None
    before, words, after = report
    if (not re.search(rf'{_PARTY}(?:が|は).{{0,22}}{_PARTY}(?:に|へ|の方を向いて|のほうを向いて)$', before)
            or not re.fullmatch(r'(?:と|って)(?:声をかけ|言っ|伝え|話し)(?:て(?:くれ|くださっ|い))?た', after)
            or re.search(_OWNER, before + aside['point']) or not re.search('Emlis|あなたが|一緒に', draft)):
        return None
    return _end(notes[0]) + _end(aside['place'] + aside['verb'] + 'ていて、' + aside['point'])


def _distinct_voices(event, notes, draft):
    report = _sole_report(event)
    if len(notes) != 2 or not report:
        return None
    before, words, after = report
    # A singular utterance after Xも...「...」 does not license
    # “both said it”. Preserve the uncertainty of と思うと.
    if (not after.strip('。！!') and '聞いて' in notes[0] and 'と思うと' in notes[1]
            and re.search('(?:二人|ふたり|両方|二人とも|みんな)(?:が|も|とも|で)', draft)
            and '声' in notes[0] and notes[0].endswith('ました')):
        clause = re.split('[。\\n]', before)[-1]
        if (re.fullmatch(rf'{_PARTY}(?:が|も|は).{{0,14}}(?:て|き|で|と)', clause)
                and not re.search(_OWNER, clause + words) and not _VOICES.search(notes[1])):
            voice = f'{clause}「{words}」と声を上げた'
            reaction = re.sub('、' + _OWNER + 'まで', '、ご自身まで', notes[1])
            reaction = re.sub('なりました$', 'なった', reaction)
            direction = notes[0].partition('聞いて')[2].lstrip('、')
            if direction and not re.search(_OWNER, direction):
                return f'{voice}のを聞いて、{direction}ね。' + _end(reaction)
    # A nearby observer is distinct from the subject who protested.
    if not (re.search('(?:すぐ)?(?:隣|そば|近く)で聞いて', notes[0]) and 'のに、' in after and 'と言った直後' in notes[1] and re.search('聞いてい?た', notes[0])):
        return None
    speaker = re.split('[。\\n]', before)[-1]
    predicate = re.split('[。\\n]', after)[0]
    if (re.fullmatch(rf'{_PARTY}(?:は|が)', speaker) and not re.search(_OWNER, speaker + predicate)
            and re.search('たのに、.+た$', predicate) and re.search('聞いていた|あなたが|あなたは', draft)):
        reason = notes[1].split('と言った直後', 1)[1]
        if '、' in reason and not re.search(_PARTY + '(?:は|が|も)', reason.rsplit('、', 1)[1].replace('今も', '')):
            return _end(speaker + '「' + words + '」' + predicate) + _end(
                'そばで聞いていて、' + reason.rsplit('、', 1)[1])
    return None


def receive(event, memo, moods, draft):
    if not candidate(event, memo) or len(moods) != 1 or _BOUNDARY.search(event + memo):
        return None
    mood = next(iter(moods))
    scene, reflection = _narration(event), _narration(memo)
    if (not scene or not reflection or mood not in _TONE or _GUARD.search(event + memo)
            or not _safe(scene, reflection) or _VOICES.search(reflection)
            or re.search('ください|教えて|答えて|命令|指示|してね|送って', event + memo)):
        return None
    notes = [p.text for p in _parts('memo', memo)]
    if not 1 <= len(notes) <= 2:
        return None
    # Direct voice must supply the appraisal, not the other speaker.
    last = re.sub('なりました$', 'なった', _narration(notes[-1]) or '')
    endings = _TONE[mood] + ('|嬉しくなった|うれしくなった' if mood == '喜び' else '')
    if not re.search('(?:' + endings + ')(?:のは' + _OWNER + '(?:のほう|の方|だった)?)?$', last):
        return None
    if '「' in memo:
        return _beside(notes, draft)
    if len(notes) == 1:
        if re.search(r'見てい?た(?:のは|人)|見てくれ|見てみ|見てほし|眺めてほし', last):
            return None
        if response := _heard(event, last, draft):
            return response
        if (_MODEL.search(draft) and re.search('(?:見て|聞いて|聴いて)、', last)
                and not re.search(_OWNER + '|(?:さん|くん|彼女|彼|母|父)(?:は|が)', last)):
            episode = next((p.text for p in _parts('memo_action', event) if '「' in p.text), None)
            if (episode and _sole_report(episode) and episode.endswith('た') and len(episode) < 64
                    and not re.search(_OWNER, episode) and re.search('と.+(?:が|は)', episode)):
                return _end(episode) + _end(last)
        return None
    if result := _distinct_voices(event, notes, draft):
        return result
    if ('から' in notes[0] and notes[0].endswith('分かった') and re.search('聞いて|聴いて', notes[0])
            and re.search(_OWNER + 'は', last) and len(draft) > 180):
        parts = _parts('memo_action', event)
        if len(parts) == 2 and parts[1].text.endswith('た') and _sole_report(parts[1].text):
            return _end(parts[1].text) + _end(_plain(last))
    return None
