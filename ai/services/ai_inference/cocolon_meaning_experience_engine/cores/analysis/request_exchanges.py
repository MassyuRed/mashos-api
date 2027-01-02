"""A request in the thought field, its reply in the action field.

Keep the words of the incoming request, the surrounding note and the
recorded response separate. Do not treat the note as a reason or turn
a conditional answer into a general willingness to help.
"""
import re


def _request(text, sender):
    return re.fullmatch(
        rf'(?:(?:朝|夕方|今朝|昨日|今日|夜|昼)、|また)?(?P<who>{sender})'
        r'(?:から、?|に、?|、)(?P<task>[^。！？、]{2,40}?)'
        r'(?:を頼まれた|てほしいと頼まれた|のお願い|の相談|のお誘い|てほしいって|ないかって|'
        r'をお願いできる(?:かしら|か)って|をお願いされた)', text)


# The action itself must report a completed reply. A prospective response,
# an unowned quotation or a third party's speech never suffices.
_ANSWER = re.compile(
    r'(?:せっかく声をかけてもらったけど、)?(?:(?:今日は|今回は|明日は|私が|私は|僕が|僕は|じゃあ|なら)、?){0,2}'
    r'(?P<word>(?:いいよ|いいですよ|やるよ|任せて|わかった)(?:と|って)(?:返事(?:を)?し|返し|答え|送っ)(?:た|て)|'
    r'(?:行け|受けられ|でき|手伝え|引き受けられ)ない(?:と|って)(?:昼休みに|その場で|すぐに)?(?:伝えた|電話した|返した|送った)|'
    r'(?:(?:土日|[月火水木金土日]曜(?:日)?|両日|明日|今日)(?:とも|は)?私が、?とお?返事した)|'
    r'(?:お安い御用ですと)?引き受けた|(?:ごめんなさいと)?お断りした|断った)')
_FOLLOW = re.compile(
    r'、(?:[一二三四五六七八九十0-9]+時(?:半)?に)?(?:迎えに行った|届けた|渡した|手伝った|出かけた|引き受けた)')
_OTHER = re.compile(
    r'第三者|代わり|他の人|ほかの人|別人|なりすまし|練習用|転記|メッセージの例|書き写|'
    r'言われ|返事はまだ|答えていない|かもしれ|わけでは|という話|を聞いた|他人|別件|'
    r'断り直|話していた|だと聞|とのこと|伝聞|取り下げ|うそ|嘘|やっぱり|本当は|冗談|ふり|'
    r'台詞|セリフ|代理|代筆|と聞|日記|頼んだ|返事をもら|返事が来|頼まれていない|やめた|宛')
_SECOND = re.compile(r'頼まれ|相談|お願い|返事|引き受け|断り|断っ|答えた|言った|伝えた|誘い|声をかけ|送った|依頼')


def _addressed(out, note, title, context, sender, task):
    """A repeated addressee can bind a reported answer to its requester."""
    from . import request_passages as p, request_outcomes as o, reply_anchors as r, quoted_request_reply as q

    if (sender + 'に' not in out['text'] or not re.fullmatch(p._SENDER, sender)
            or re.search(r'が|は|も|から|宛|伝言|以外|他人|私|代理|代わ', sender)
            or re.search(r'[はがも、「」『』]|(?:に|へ)(?:も|は)|誰|本人|代理|その人|別人|わたし|[私僕俺]', task)
            or re.search(rf'(?:{r._SPEAKER})(?:に|へ)', task) or q._addressee(task)
            or not re.search(r'時間|間に合|まで|時半|時に|予定|朝|昼|夜|早く|遅く|帰れる', context)):
        return
    # An addressee's return time only establishes circumstances.
    actors = re.sub(re.escape(sender) + r'が帰って(?:い)?る(?=時間|頃)', '', context)
    if (any(pat.search(text) for pat in (p._EXCLUDE, p._BARRIER, p._SCOPE, r._UNCERTAIN,
                                         r._DISAVOWAL, o._REPORT, q._REPORT, _OTHER, _SECOND)
            for text in (context, task))
            or any(pat.search(actors) for pat in (r._PERSON, o._NAMED_ROLE, p._ROLE_AS_ACTOR))
            or re.search(r'「|」|[?？]|(?:した|行った)のは', context)):
        return
    line = out['text'].removesuffix('。')
    response = re.fullmatch(
        r'(?P<word>(?P<lead>私が|僕が|(?:今日|今度|今回|明日)は|[一二三四五六七八九十0-9０-９]+時(?:半)?までなら)'
        r'(?:(?P<subject>[一-龥々ァ-ヶー]{2,8})に)?(?P<verb>行くよ|行けるよ?|行けない|手伝えない|できない|やるよ)'
        rf'と{re.escape(sender)}に(?:電話で|メールで)?(?P<report>返事を?した|伝えた|答えた|断った|伝えて|返事を?して))'
        r'(?P<extra>[。、].+)?', line)
    if not response or response['subject'] and not task.endswith(response['subject']):
        return
    if response['report'] == '断った' and not response['verb'].endswith('ない'):
        return
    extra = response['extra'] or ''
    if extra and response['verb'].endswith('ない'):
        return
    if response['report'].endswith('て') != extra.startswith('、'):
        return
    # If the writer also describes an action, keep both statements in
    # their original order. No new decision or second speaker is allowed.
    if extra and (not re.fullmatch(r'[。、][^。「」!?！？]{1,42}(?:歩いた|一周した|届けた|運んだ|渡した|手伝った)', extra)
                  or re.search(r'が|けど|でも|結局|代わ|取消|止め|だけど|なく|せず|と言|では|だけ|代行|代理|(?<!今日)(?<!今回)は', extra)
                  or any(pat.search(extra) for pat in (_SECOND, _OTHER, p._OTHER_DECISION, p._BARRIER,
                                                       q._REPORT, p._EXCLUDE, r._DISAVOWAL, r._UNCERTAIN,
                                                       r._PERSON, p._ROLE_AS_ACTOR, o._NAMED_ROLE))):
        return
    tag = dict(request=title, note=context.rstrip('。'), roots=(p._root(note), p._root(out)),
               linked=True, split=True, outcome=line, exchange=True, addressed_reply=True)
    return (dict(out, episode=tag, decision_end=response.end('word'), answer_word=response['word']),
            (sender, task, 0), 0, False, None)


def read(fields):
    from . import request_passages as p, request_outcomes as o, reply_anchors as r
    from . import quoted_request_reply, bound_reply

    if exchange := quoted_request_reply.read(fields) or bound_reply.read(fields):
        return exchange

    by_path = {f['field_path']: f for f in fields}
    if set(by_path) != {'memo', 'memo_action'}:
        return
    note, out = by_path['memo'], by_path['memo_action']
    title, _, context = note['text'].partition('。')
    reply, _, later = out['text'].partition('。')
    if not (4 <= len(context) <= 98 and 4 <= len(title) <= 58 and len(out['text']) <= 115):
        return
    if len(fields) == 2 and (recipient := _request(title.removeprefix('今日も'), p._SENDER)):
        if addressed := _addressed(out, note, title, context, recipient['who'], recipient['task']):
            return addressed
    request = _request(title, p._SENDER)
    if not request:
        return
    # Some replies repeat the object of the request. Only a literal
    # suffix of this same task can precede the response verb.
    start = 0
    repeated = re.fullmatch(r'([一-龥々ァ-ヶーぁ-ん]{2,18})を(?:引き受けた|断った)', reply)
    if repeated:
        if (not request['task'].endswith(repeated[1])
                or re.search(r'が|は|私|母|姉|兄|弟|妹|父|誰|本人|の代わり', repeated[1])):
            return
        start = repeated.end(1) + 1
    answer = _ANSWER.match(reply, start)
    if not answer:
        return
    word = answer['word']
    rest = reply[answer.end():]
    if (word.endswith('て') and not _FOLLOW.fullmatch(rest)) or (not word.endswith('て') and rest):
        return
    # A repeated task establishes the subject of the completed answer.
    # Keep an earlier finish or nobody at home as context only.
    availability = repeated and re.fullmatch(
        r'(?:(?:今日|明日|昨日|その日)は、?)?(?:(?:仕事|授業|会議|用事|部活)が(?:早く|予定より早く)終わった|'
        r'(?:家|自宅|職場|店)に誰もいない)。?', context)
    # A reported exemption after the response is never evidence of
    # the response itself. Keep the original field, including its caveat.
    conditional = re.fullmatch(r'(?:雨|雪|荒天|悪天候)なら(?:やら|行か|来|し)なくていいそうだ。?', later)
    if any(pattern.search(text) for text in (note['text'], reply if conditional else out['text'])
           for pattern in (p._BARRIER, p._SCOPE, r._UNCERTAIN, r._DISAVOWAL, o._REPORT, _OTHER)):
        return
    # A free-form honorific must not swallow the subject or addressee.
    who, task = request['who'], request['task']
    if re.search(r'が|は|も|から|宛|への|に対し|伝言|曰く|いわく', who):
        return
    if p._EXCLUDE.search(note['text']) or re.search(
            r'他人|からの|の発言|の文面|のメール|として|の場合|[「」『』].*(?:発言|文面|返答)', later):
        return
    if (re.search(r'が|は|宛|本人|自身|に代わ|への|に対し|(?:私|僕|わたし)以外|、|[「」『』]', task)
            or re.search(rf'(?:{r._SPEAKER}|誰か|別人|いとこ)(?:に|へ|のため)', task)
            or _SECOND.search(task) or _SECOND.search(context) or _SECOND.search(later)
            or re.search(r'[「」『』]|そうだ|らしい|って聞|[?？]', note['text'] + reply)
            or re.search(r'返し|受けた|と言|って言|代行|変更|保留|頼み|取り止め|見送|やめ|断る|撤回|無理|無関係|あとで断|結局|中止|キャンセル|なかった|返答|承諾|拒否|不参加|別の|伝え|やっぱり|辞退|行けない', later)
            or not availability and not re.search(r'なら|予定|予約|余裕|都合|時間|時半|時に|まで|十分|無理|でき|一人|気が重|気楽|間に合|ついで', context)):
        return
    # The only non-writer subject allowed in the surrounding note
    # is this same sender returning. Never borrow that person's reply.
    nearby = context.replace(who + 'が帰ってから', '') + later
    if r._PERSON.search(nearby) or o._NAMED_ROLE.search(nearby) or p._ROLE_AS_ACTOR.search(nearby):
        return
    if out['text'].count(word) != 1:
        return
    tag = dict(request=title, note=context.rstrip('。'), roots=(p._root(note), p._root(out)),
               linked=True, split=True, outcome=reply, exchange=True)
    # Keep the actual answer as recorded. No yes/no inference is used.
    return (dict(out, episode=tag, decision_end=len(reply), answer_word=word),
            (who, task, 0), 0, False, None)
