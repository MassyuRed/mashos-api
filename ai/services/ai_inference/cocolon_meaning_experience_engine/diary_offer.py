"""Read the writer's response to one incoming conversational question.

Only the diary supplies words for the response. In particular a reported
offer does not imply assent, a reservation or a completed action.
"""
from __future__ import annotations

import re

from .diary_attention import _bound_source, _narration
from .diary_dialogue import _REPORT, _turns
from .diary_follow import _checked
from .diary_link import _OTHER_VOICE, _REPORTED, _safe
from .diary_moments import _NOT_REAL, _OTHER, _UNCLEAR


# Locate a received utterance, not a question posed by the author. A
# contact described before the quote may supply its direction too.
_INCOMING = re.compile(
    r'^(?:と|って)(?:誘われ|聞かれ|尋ねられ|訊かれ|頼まれ|声をかけられ|言われ|'
    r'[^。！？「」]{1,14}から(?:電話|連絡|メール|メッセージ|お誘い)|'
    r'[^。！？「」]{1,10}(?:さん|くん|ちゃん|先生|先輩|同僚|友達|友人|上司)(?:が|から)?(?:。|$))')
_ARRIVED = re.compile(r'から[^。]{0,10}(?:連絡|電話|メール|メッセージ)が(?:きた|来た|届いた|あった)|(?:が|から)来た。?$')
_PROMPT = re.compile(r'(?:ます|です|でした|ません|ました|でしょう|ましょう)か(?:[。．.\s]|$)|教えて|聞かせて|お聞かせ|答えて|返答して|話してください|くださいませんか')
_TIME = r'(?:今日|明日|今夜|今朝|今度|次回|本日|今週|来週|来月|来年|[月火水木金土日]曜(?:日)?)'
_CUT = re.compile(r'^' + _TIME + r'(?:から|も|は|に)?[、,]?(?:ちょっと|少し)?')
_DECISION = re.compile(r'[よこごそとのぼもろお]う(?:かなあ?|かも|と思う|と思ってる)?$')
_DESIRE = re.compile(r'(?:し|き|い|り|え|け|べ|せ|め|ぎ|ち|び|れ|[読飲休住踏]み)たい(?:なあ?|よ|んだよね)?$')


# Receiving an invitation, answering it and feeling sad are separate
# pieces of evidence. Only the writer can connect them with a reason.
_INVITATION = re.compile(
    r'(?:(?P<who>友人|友達|家族|兄|姉|父|母|同僚|先輩|後輩|先生)(?:から|に))?'
    r'(?P<topic>[一-龥々ァ-ヶー]{1,16})(?:の(?:お)?誘いを受け|に誘われ)(?:た|ました)')
_TIMED_REPLY = re.compile(r'(?:お)?(?P<act>返事|返信)(?:は|を)(?P<when>明日|明後日|今夜|今週末|来週|後日)(?:する|します)')
_DECLINED = re.compile(r'(?:嬉し|うれし)かった(?:けど|けれども?|が)、?(?:お断りし|断っ|断りまし)た')


def invitation_response(current, draft):
    from .diary_alignment import _GUARD
    from .diary_evidence import _UNSAFE_TEXT
    from .spoken_words import _person

    details = current.get('emotion_details') or []
    moods = current.get('emotions') or []
    if len(moods) != 1 or details != [dict(type=moods[0], strength='medium')]:
        return
    memo = current['memo'].strip().removesuffix('。')
    event = (current.get('memo_action') or '').strip().removesuffix('。')
    if not event:
        event, _, memo = memo.partition('。')
    received = _INVITATION.fullmatch(event)
    if not received or _UNSAFE_TEXT.search(event) or _GUARD.search(event):
        return
    topic = received['topic']
    who = _person(received['who']) + 'から' if received['who'] else ''
    if (moods == ['悲しみ'] and _DECLINED.fullmatch(memo)
            and re.search(r'(?:お断りし|断っ)てしま|後悔|(?:お断りし|断っ)た(?:こと)?(?:による|から|ので|ため|せい)', draft)):
        return _checked(f'{who}{topic}に誘われて、うれしかったけれどお断りしたんですね。'
                        '悲しいお気持ちも伝わってきました。', current)
    # No agreement, refusal or deliberation follows from tomorrow's
    # reply alone. Recover the actual date even after a bare fallback.
    reply = _TIMED_REPLY.fullmatch(memo)
    if (moods == ['平穏'] and reply and re.search(
            r'書いてくださったのですね|返事をした|お返事をされた|返信した|引き受けた|'
            r'参加することに|行くことに|断った|考えてから|ゆっくり考え', draft)):
        lead = f'{who}の' if who else ''
        act = 'お返事' if reply['act'] == '返事' else '返信'
        return _checked(f'{lead}{topic}のお誘い、{act}は{reply["when"]}になさるんですね。', current)


def _received(event, memo, draft):
    turns = _turns(event, source=True)
    outside = _narration(draft)
    if len(turns) != 1 or not turns[0].question or outside is None or _PROMPT.search(outside):
        return None
    original = turns[0]
    if re.search('自分から|(?:私|わたし|僕|俺)(?:が|から|は)|って言った|と聞いた|誘った|と尋ねた|と頼んだ|という夢', _narration(event) or ''):
        return None
    if not _INCOMING.match(original.after):
        before = re.split('[「『]', event, maxsplit=1)[0]
        if not (re.fullmatch('(?:だって|って)?。?', original.after) and _ARRIVED.search(before)):
            return None
    # Even if it has lost a time adjunct or a request's object, the
    # model's quotation must still be reported, never addressed to us.
    questions = [t for t in _turns(draft, source=False) if t.question]
    if not 1 <= len(questions) <= 2 or not _REPORT.match(questions[0].after):
        return None
    utterance, echo = original.text, questions[0].text
    if echo != utterance and not (
            len(echo) >= 5 and echo == _CUT.sub('', utterance)
            or utterance.endswith('を' + echo) and re.fullmatch('お願いでき(?:る|ますか)|頼め(?:る|ますか)', echo)):
        return None
    if len(questions) == 2:
        # Permit only a writer's own pending check reported as a thought.
        thought = questions[1]
        if not (memo.startswith(thought.text.removesuffix('な') + '、')
                and thought.text.endswith(('か', 'かな'))
                and re.match('(?:と|って)(?:不安|心配|気にな|考え|思)', thought.after)):
            return None
    return utterance


def _awaiting_reply(line, moods):
    # Keep both the prerequisite and the reply in the prospective mood.
    check = re.fullmatch(
        r'(.{3,25}か)、(?:先に|まずは?|一度)?(.{2,16}[てで])から'
        r'((?:返事|返信|回答|連絡|返答)を?しよう|返そう|答えよう)(?:かな)?', line)
    if check and moods == {'不安'} and re.search('測|量|調べ|確かめ|見|確認|聞|計|試|数え|比べ|読', check[2]):
        return f'「{check[1]}」が気がかりなんですね。お返事は、まず{check[2]}からにしたいところですよね。'


def _change(first, last, moods):
    # The expectation is the content of a thought, never an event.
    hoped = re.fullmatch(r'(.{2,24}か)(?:と|って)(わくわく|ワクワク|期待)した', first)
    learned = re.fullmatch(r'((?:翌朝|午後|後で|あとで|夕方|朝|夜|帰宅後|その後|後から|帰り)(?:に)?、)?(.{3,32}?)(?:だ)?と(?:知って|わかって|分かって)(がっかりした|落ち込んだ|悲しかった)', last)
    if hoped and learned and moods == {'喜び', '悲しみ'}:
        return f'「{hoped[1]}」と{hoped[2]}していたんですね。{learned[1] or ""}「{learned[2]}」とわかったときの落差が伝わってきます。'
    regret = re.fullmatch(r'.{2,26}(?:れば|えば|たら)よかった', last)
    doubt = re.fullmatch(r'(.{3,28}た)のに(.{3,28}のかな)', first)
    if doubt and regret and '悲しみ' in moods and moods <= {'悲しみ', '怒り'}:
        return f'「{doubt[1]}」だけに、「{doubt[2]}」と気になるのも無理はないですよね。「{last}」という心残りもあるんですね。'


def _prospect(first, last, moods, utterance, *, difficulty=False):
    if _DESIRE.search(last):
        if moods == {'喜び'} and _DESIRE.search(first):
            return f'「{first}」というお気持ちから、「{last}」と、もう具体的なイメージが広がっているんですね。'
        limit = re.fullmatch(r'(.{3,26}つもり(?:は|も)ない)(?:んだ(?:よな|よね|な)?)?', first)
        if limit and moods == {'平穏'} and re.search('毎|いつも', limit[1]):
            return f'「{limit[1]}」んですね。お誘いとは別に、「{last}」というご自身の希望も大事ですよね。'
        if '喜び' in moods and moods <= {'喜び', '不安'} and re.fullmatch(
                r'.{2,24}(?:のは|のが)(?:少し|ちょっと|とても|すごく)?(?:うれし|嬉し|ありがた)(?:い|かった)', first):
            if difficulty:
                return f'「{first}」けれど、「{last}」んですね。お返事の言葉を選ぶのも難しいですよね。'
            return f'「{first}」と感じても、「{last}」というのも自然なことですよね。'

    if difficulty or not _DECISION.search(last):
        return None
    # Only a word the writer has actually singled out can be reflected.
    word = re.fullmatch('(?:もう|早くも)「([^「」]{1,10}も)」(?:なんだな|なんだ|かあ|なんだね)', first)
    if (word and moods == {'喜び'} and utterance.startswith(word[1])
            and re.search('(?:自分|私|わたし|僕|俺|こっち)から', last)):
        return f'もう「{word[1]}」なんですね。「{last}」と、次の楽しみが広がっていくのを感じました。'
    burden = re.fullmatch(r'(.{3,28})(?:と|って)(?:思うと|考えると)(しんどい|つらい|辛い|気が重い|不安だ)', first)
    if burden and moods <= {'不安', '悲しみ'}:
        feeling = '不安な' if burden[2] == '不安だ' else burden[2]
        return f'「{burden[1]}」と考えるだけで{feeling}んですね。「{last}」というお気持ちもよくわかります。'
    preparation = re.fullmatch(r'(.{3,28}(?:した|買った|そろえた|揃えた|調べた|作った|集めた|見つけた))から、(.{3,30})', last)
    if (preparation and moods == {'平穏'} and not re.search('私|自分|僕|俺|わたし|あなた|あたし', preparation[1])
            and re.fullmatch('(?:.{1,18}くれて)?(?:助かった|ほっとした|安心した)', first)):
        return f'「{first}」というお気持ちが伝わってきました。{preparation[1][:-1]}て、次は「{preparation[2]}」と考えていらっしゃるんですね。'


def receive(request, draft):
    if not isinstance(draft, str) or not 1 <= len(draft) <= 700 or not re.search('[？?]', draft):
        return None
    bound = _bound_source(request)
    if not bound:
        return None
    current = bound[1]
    event = current.get('memo_action') or ''
    memo = (current.get('memo') or '').strip()
    moods = set(current.get('emotions') or ())
    if (not 1 <= len(moods) <= 2 or not 8 <= len(memo) <= 110 or len(event) > 440
            or re.search('と(?:言った|思っていたのは)|(?:姪|甥|いとこ|従兄|従姉|叔父|叔母|伯父|伯母|部員|主将|仲間)[はがも]|'
                         'もし|仮に|と言う|そうな|だったら|しないで|真似|らしい|人から聞いた|って聞|あなた|お前', memo)
            or _OTHER.search(memo) or _OTHER_VOICE.search(memo) or _REPORTED.search(memo)
            or _UNCLEAR.search(memo) or _NOT_REAL.search(memo)):
        return None
    utterance = _received(event, memo, draft)
    if not utterance:
        return None
    # Allow a single quoted word shared with the received question.
    plain = re.sub(r'^((?:もう|早くも))「([^「」]{1,10}も)」(?=なんだ|かあ)', r'\1\2', memo)
    if not _safe(event, plain) or (plain != memo and not re.match('(?:もう|早くも)「[^「」]{1,10}も」(?:なんだな?|かあ|なんだね)[。！!]', memo)):
        return None
    parts = [s.strip() for s in re.split(r'[。！!\n]+|(?:けど|けれども?)、', memo) if s.strip()]
    if len(parts) == 1:
        return _checked(_awaiting_reply(parts[0], moods), current)
    if len(parts) not in {2, 3} or not all(3 <= len(s) <= 45 for s in parts):
        return None
    first, last = parts[:2]
    if len(parts) == 3:
        if '不安' not in moods or not re.fullmatch(
                r'(?:断る|断りを入れる|返事する|返信する)の(?:が|は)?(?:へた|下手|苦手)(?:なんだよね|なんだ|だな)?', parts[2]):
            return None
        return _checked(_prospect(first, last, moods, utterance, difficulty=True), current)
    return _checked(_change(first, last, moods) or _prospect(first, last, moods, utterance), current)
