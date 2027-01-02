"""Bind a limited response and a subsequent action to one incoming request.

The reply can specify a quantity or a time. These are bounds on what was
offered. Never infer that the work was completed, even if there is a
separate action afterwards. Keep that action in the original account.
"""
import re


_NUMBER = r'[一二三四五六七八九十百半0-9０-９]{1,5}'
_LIMIT = re.compile(rf'{_NUMBER}(?:分|時|枚|個|日|件|冊|束|箱|本|袋|回|着|つ)|だけ|まで|なら|よければ')
_OFFER = re.compile(
    r'(?P<words>[^。、「」！？!?]{2,32}?(?:よければ|なら|やるよ|できるよ|行けるよ|手伝うよ|付き合うよ|行くよ|やります|手伝えます))'
    r'、?と(?P<to>[^。、「」]{1,12}に)?(?P<verb>返した|返事を?した|答えた|伝えた|返して|返事を?して|答えて|伝えて)')
_QUOTE = re.compile(
    r'(?P<target>[^。、「」]{1,12}に)?「(?P<words>[^「」『』。！？!?]{2,42})」(?:と|って)'
    r'(?P<to>[^。、「」]{1,12}に)?(?:電話で|メールで)?'
    r'(?P<verb>返した|返事を?した|答えた|伝えた|断った|送った|電話した|返信した|言って|伝えて|返して|答えて|返事を?して)')
_NEGATIVE = re.compile(
    r'(?P<words>(?:今日|明日|今夜|その日|今回|今週|今度)は(?:行け|でき|手伝え|引き受けられ|参加でき|間に合わ)ない)'
    r'(?:と|って)(?:メッセージを返した|メールを返した|返信した|連絡した)')
_FOLLOW = re.compile(
    r'[^。！？!?「」『』]{0,42}(?:預かった|受け取った|持っていった|届けた|運んだ|積んだ|積み込んだ|降ろした|運び出した|配った|包んだ|渡した|貼った|'
    r'聞いた|弾いた|読んだ|書いた|洗った|片付けた|掃除した|抜いた|切った|縫い付けた|取り付けた|並べた|終えた|手伝った|出た|戻った|帰宅した|帰った)')
_STOP = re.compile(
    r'私以外|ふり|引用|聞き返|頼ん|代わ|と言|って言|と話|手本|代筆|代行|代理|伝言|例文|誤り|仮に|'
    r'他人|ほかの人|別人|人づて|うそ|冗談|ごっこ|練習用|そう聞|と言われ|と聞い|'
    r'中止|撤回|取り消|訂正|やっぱり|やめ|まだ返|保留|未定|本当は|断り|再度|辞退|取りやめ')


def read(fields):
    from . import request_passages as p, request_outcomes as o, request_exchanges as e
    from . import quoted_request_reply as q, reply_anchors as r

    parts = {f['field_path']: f for f in fields}
    if len(fields) != 2 or set(parts) != {'memo', 'memo_action'}:
        return
    note, out = parts['memo'], parts['memo_action']
    title, _, context = note['text'].partition('。')
    line = out['text'].removesuffix('。')
    if not (4 <= len(title) <= 62 and 4 <= len(context) <= 98 and len(line) <= 110):
        return
    incoming = re.fullmatch(
        rf'(?:(?:昼休み|帰り道|夕方|今日|朝|昼|夜)(?:に|、))?(?P<who>{p._SENDER}|従妹|従姉|従弟|従兄|いとこ)(?P<case>に|から|が)、?'
        r'(?P<task>[^。、「」！？!?]{2,46}?)(?P<end>を頼まれた|をお願いされた|(?:と|って)(?:言われた|頼まれた)|'
        r'(?:て|で)ほしいって|(?:て|で)くれないかと聞かれた)', title)
    if not incoming or not (q._TIME.search(context) or re.search(r'終わる頃|終わって|都合|空け', context)):
        return
    who, task = incoming['who'], incoming['task']
    # A time of day and a label to be affixed are neither an
    # addressee nor an instruction to forward the reply.
    subject = re.sub(r'^(?:早朝|朝|昼|午前中?|午後|夕方|今夜|夜)に', '', task)
    subject = re.sub(r'宛名(?=(?:シール|ラベル)?を(?:貼|書))', '名札', subject)
    if (re.search(r'が|は|も|から|誰|他人|別人|代わ|相手|私|本人|自分|曰く|宛|[にへ](?!い)', who)
            or incoming['case'] == 'が' and not incoming['end'].endswith('ほしいって')
            or re.search(r'宛て|に対し|もらった|は|誰|本人|私|自分|他人|代理|代わ|[僕俺]|受けた', task)
            or re.search(rf'(?:{r._SPEAKER}|誰か|別人|[僕俺]|親戚|従妹|従弟|いとこ)(?:に|へ|が|も|は)', task)
            or q._addressee(subject)
            or ('が' in task and not re.fullmatch(r'[^が]+(?:人数|人手|時間)が足りないから[^が]+', task))):
        return
    quoted = _QUOTE.match(line)
    message = _NEGATIVE.fullmatch(line)
    said = quoted or message or _OFFER.match(line)
    if not said:
        return
    prefix = said.groupdict().get('target')
    to = said.groupdict().get('to')
    if (prefix and to) or ((prefix or to) and (prefix or to) != who + 'に'):
        return
    words = said['words']
    extra = line[said.end():]
    refusal = quoted and quoted['verb'] == '断った'
    if refusal and not (re.search(r'(?:行け|でき|手伝え|参加でき)(?:ない|ません)(?:よ)?$', words)
                        and re.fullmatch(r'。[^。「」]{1,28}(?:帰った|帰宅した|戻った)', extra)):
        return
    if message:
        if not incoming['end'].endswith('と聞かれた'):
            return
    elif extra:
        if not refusal and (not _LIMIT.search(words)
                            or re.search('無理|できず|ない|ません|難し|お断り|厳し', words)):
            return
        sep = '、' if said['verb'].endswith('て') else '。'
        if not extra.startswith(sep) or not _FOLLOW.fullmatch(extra[1:]):
            return
        if re.search(r'が|は|けど|けれど|と思|から聞|に聞|ずに|なく|代役|頼まれ|と言|本当|結局|ただし|らしい|中断|見送り|後から断|わけ|つもり|できず|振り|しか', extra):
            return
    elif not quoted or not to or not said['verb'].endswith('た') or incoming['case'] == 'が':
        return
    checked = extra
    if ('聞い' in task and re.fullmatch(r'[。、](?:最初|冒頭|出だし|前半|後半|最後)(?:の部分|のところ)?を聞いた', extra)):
        # Listening to the specified portion is the requested activity,
        # whereas hearing about someone else's response is a report.
        checked = extra.removesuffix('を聞いた')
    # A forecast about hours left at work is not a quoted reply.
    circumstance = re.sub(r'(?<=が)長引きそうだ(?=し|から|。)', '長引く', context)
    if (p._EXCLUDE.search(note['text'])
            or any(pattern.search(t) for pattern in (p._SCOPE, p._BARRIER, p._OTHER_DECISION, e._OTHER, e._SECOND,
                                                      r._PERSON, r._DISAVOWAL, r._UNCERTAIN, o._REPORT, o._NAMED_ROLE,
                                                      p._ROLE_AS_ACTOR, _STOP)
                   for t in (circumstance, subject, words, checked))
            or re.search('代読|代返|下書き|取り次|練習として|返答の例|取り消|考え直|誤解|辞退|了承|の返事|からの伝言', line)
            or re.search('が|他の|本人|彼女|彼は|と答|だって|そうです|だそう|みたい|らしい|と言|話では', words)):
        return
    word = words.rsplit('、', 1)[-1] if quoted else said[0].split('、', 1)[0]
    if len(word) < 2 or line.count(word) != 1:
        return
    tag = dict(request=title, note=context.rstrip('。'), roots=(p._root(note), p._root(out)),
               linked=True, split=True, outcome=line, exchange=True, bounded_reply=True)
    return (dict(out, episode=tag, decision_end=said.end(), answer_word=word),
            (who, task, 0), 0, False, None)
