"""Recover the sequence preceding a bare feeling after a rejected echo.

The author must report the conversation AND a subsequent completed action.
A shared noun alone cannot connect them. Keep their order, leaving the
reason for acting and the cause of the feeling to the author.
"""
from __future__ import annotations

import re

from .diary_alignment import _GUARD, _parts
from .diary_attention import _narration
from .diary_dialogue import _BOUNDARY, _OTHER, _RECOUNT, _UNCERTAIN, _turns
from .diary_evidence import _UNSAFE_TEXT

_POSITIVE = re.compile(r'(?:少しだけ|少し|ちょっと|とても|本当に|すごく)?(?:楽し|たのし|嬉し|うれし)(?:い|かった)(?:です)?')
_PERSON = r'(?P<person>あの人|その人|[一-龥々ァ-ヶー]{1,8}(?:さん|先生|先輩|くん|ちゃん)?)'
_DISCUSSION = re.compile(
    r'[一-龥々ァ-ヶー]{2,14}(?:について|のことで)' + _PERSON + r'と(?:話した|話せた|話ができた|会話した)。?')
_EXCHANGE = re.compile(
    r'(?:まさか|やっと|ようやく|初めて)?、?'
    + _PERSON + r'と'
    r'(?:(?:こんな|そんな|あんな)?(?:お?話し?|会話|やりとり)(?:が|を)?(?:できた|できる日が(?:来るとは|来た))|話せた)')
_AFTER = re.compile(
    r'(?P<time>(?:(?:家に|うちに)?(?:帰って|戻って)(?:から)?|帰宅して(?:から)?|そのあと|その後)[、，]?)'
    r'(?P<place>(?:[一-龥々ァ-ヶー](?:(?![はがもをにてで])[一-龥々ァ-ヶーぁ-ん]){0,14}から)?)'
    r'(?P<item>[一-龥々ァ-ヶー]{2,14}?)を?'
    r'(?P<action>出した|取り出した|手に取った|開いた|広げた|読んだ|見た|眺めた|書いた|描いた|作った|使った)')
# Only a bodily sensation may intervene. Never construe it as the
# object of enjoyment, or assert which movement produced it.
_SENSATION = re.compile(r'(?:手|足|指|腕|肩|脚|手首|指先|足先|膝|腰)が(?:少し|ちょっと)?(?:痛い|疲れた|熱い|冷たい|温かい)')


def after_exchange(current, focus, draft):
    """Use only the bound current entry. No words from the draft are kept."""
    excerpt = focus.get('excerpt') or ''
    feeling = excerpt.removesuffix('。')
    if (focus != {'kind': '気持ち', 'excerpt': excerpt, 'feeling': feeling, 'anchor': None}
            or not _POSITIVE.fullmatch(feeling) or set(current['emotions']) != {'喜び'}
            or feeling not in draft.partition('\n\n')[2] or re.search('[？?]', draft)):
        return None
    event, memo = current.get('memo_action') or '', current.get('memo') or ''
    raw = event + '\n' + memo
    if (len(raw) > 1000 or not memo.endswith(excerpt) or memo.count(feeling) != 1
            or _GUARD.search(raw) or _BOUNDARY.search(raw) or _UNCERTAIN.search(raw)
            or _UNSAFE_TEXT.search(memo) or _OTHER.search(memo) or _RECOUNT.search(memo)
            or re.search(r'嫌|怖|つら|病|不安|けど|けれど|のに|なかった|ない|ふざけ|別の話|想像|夢|例えば|もしも|伝聞|人づて|別の日|薬物|銃|刃物|毒|自殺', raw)):
        return None
    lines = _parts('memo', memo)
    if len(lines) not in (2, 3, 4) or lines[-1].text != feeling:
        return None
    preceding = lines[:-2] if _SENSATION.fullmatch(lines[-2].text) else lines[:-1]
    if len(preceding) not in (1, 2):
        return None
    # An explicit conversation can be in the event field alone. Never
    # require the author to repeat it in the feeling field as well.
    exchange = _EXCHANGE.fullmatch(preceding[0].text) if len(preceding) == 2 else _DISCUSSION.fullmatch(event)
    move = _AFTER.fullmatch(preceding[-1].text)
    if not exchange or not move:
        return None

    # Verify the exchange independently. A noun only present in someone
    # else's words (or as part of another compound) cannot bind the action.
    outside = _narration(event)
    if not outside or len(_parts('action', event)) != 1:
        return None
    if not re.search(r'(?<![一-龥々ァ-ヶー])' + re.escape(move['item']) + r'(?![一-龥々ァ-ヶー])', outside):
        return None
    if any(mark in event for mark in '「」『』'):
        if exchange['person'] not in ('あの人', 'その人') and exchange['person'] not in outside:
            return None
        turns = _turns(event, source=True)
        if (len(turns) != 2 or any(t.question for t in turns) or _OTHER.search(re.split('[「『]', event, maxsplit=1)[0])
                or not re.match(r'(?:と|って)(?:伝え|話し|言っ|答え|聞い|尋ね)たら', turns[0].after)
                or not re.fullmatch(r'(?:と|って)(?:笑っ|返し|答え|話し|言っ|教え)(?:てくれ)?た。?', turns[1].after)):
            return None
    elif (_UNSAFE_TEXT.search(event) or _OTHER.search(event) or exchange['person'] + 'と' not in event
          or not re.search(r'(?:話した|話せた|お話しした|話ができた|会話した)。?$', event)):
        return None

    person = exchange['person']
    address = person.endswith(('さん', '先生', '先輩', 'ちゃん', 'くん')) or person in ('あの人', 'その人')
    when = person + 'と話せたあと、' if address else 'お話しできたあと、'
    if not move['time'].startswith('その'):
        when += move['time']
    return ('「' + excerpt + '」\n\n' + when + move['place'] + move['item'] + 'を' + move['action']
            + 'んですね。そんな続きが聞けて、Emlisも笑顔になりました。')
