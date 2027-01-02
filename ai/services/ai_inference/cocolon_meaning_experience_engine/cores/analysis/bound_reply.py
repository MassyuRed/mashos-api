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


def _progress(task, reply, action):
    """Keep an explicit partial count in the action, never use it as the offer."""
    offered = re.search(rf'{_NUMBER}(通|部|枚|個|冊|箱|件|袋|本|束|着)(?:だけ)?なら', reply)
    if not offered or not action.startswith('。'):
        return False
    count = _NUMBER + offered[1]
    done = action[1:]
    # A time boundary can refer to another person or a clock. Strip
    # only a complete temporal adjunct for the count check. The original
    # action remains intact in the displayed account and the evidence.
    done = re.sub(r'^(?:(?:子ども|子供|娘|息子|赤ちゃん)が(?:起きる|寝る|帰る)|'
                  r'(?:昼休み|休憩|授業|会議)が(?:始まる|終わる))までに', '', done)
    done = re.sub(r'ところで(?:電話|チャイム|ベル|アラーム)が鳴った$', '', done)
    if re.search('宛名書き|記入', task):
        return bool(re.fullmatch(rf'{count}(?:分)?(?:だけ)?(?:書いた|記入した)', done))
    # A named person next to the diarist is not the subject of the action.
    # A machine stopping is not a retraction of the preceding reply.
    if re.search('封入|封筒|袋詰め|梱包|箱詰め', task):
        return bool(re.fullmatch(
            rf'(?:(?:[^。「」、がはも]{{1,10}}の)?(?:隣|横|そば)で)?{count}(?:分)?(?:だけ)?を?(?:封筒|袋|箱)に入れた', done))
    if re.search('印刷|コピー|複写', task):
        return bool(re.fullmatch(
            rf'(?:(?:印刷機|コピー機|プリンター?)が(?:途中で)?(?:止まって|故障して)、)?{count}'
            r'(?:しか(?:刷れ|印刷でき|コピーでき)なかった|(?:分)?(?:だけ)?(?:刷った|印刷した|コピーした))', done))
    return False


def _undertaking(note, out, title, context, line):
    """Accepting a task is an action. It doesn't imply a message was sent."""
    from . import request_passages as p, request_exchanges as e, reply_anchors as r

    # Require a complete written limit AND a concrete action. Never
    # replace the limit with the amount observed, or infer a requester
    # from the subject of a short heading such as a relative's move.
    activity = re.fullmatch(
        rf'(?P<part>[一-龥々ぁ-んァ-ヶー0-9０-９]{{2,24}}(?:だけ|まで|を{_NUMBER}(?:つ|箱|件|個|枚|袋)))'
        r'引き受け(?P<ending>た。|て、)(?P<action>[^。「」！!？?]{2,58}(?:詰めた|包んだ|数えた|届けた|運んだ|配った|並べた|片付けた))', line)
    if not activity or not context.endswith('。'):
        return
    event = re.fullmatch(
        rf'(?P<who>{p._PERSON})(?:の(?P<event>引っ越し|引越し|転居|展示会|発表会|演奏会|結婚式|出店)|'
        r'(?:に|から)(?P<work>[^。、]{2,24})(?:を頼まれた|を手伝ってほしいと言われた)|'
        r'が(?P<help>[^。、]{2,24})に人手がほしいって)', title)
    if not event:
        return
    task = event['event'] or event['work'] or event['help']
    part, action = activity['part'], activity['action']
    # The actor may be given without a subject particle (e.g. 妹一人で).
    # Do not assign that person's words or work to the diary owner. Check
    # both the part accepted and the following action, even across a comma.
    participant = (rf'(?:{r._SPEAKER}|{p._SENDER}|彼ら|あの子|誰か|他人|別人|上の子|下の子|子ども|子供|'
                   r'従妹|従姉|従弟|従兄|いとこ|夫婦|両親|部員|同級生|みんな|全員|業者|スタッフ|'
                   r'(?:一人|ひとり|独り|単独)で|だけで|だけの力で|だけが|[ァ-ヶー]{2,12}だけ$)')
    if (any(re.search(participant, value) for value in (part, action))
            or re.search('が|は|も|に|って|彼|相手|代わ|自分|私|本人|ほかの人', part)
            or re.search('が|は|も|って|伝言|ので|と言|と思|別の|第三者|断っ|頼まれ|代理|代わり|彼|相手|私|自分|他人', task)
            or re.search(rf'(?:{r._SPEAKER}|別の人|誰か|弟|妹)(?:に|へ)', task)
            or re.search('本人以外|実は|後から|後で|取り下げ|白紙|冗談|想像|もしも|人づて|なりすまし|代筆|代役|練習用|彼の話|らしい|から聞|と聞|だったそう|という話|のつもり', context + line)
            or re.search('が|は|けど|と言|代わ|断っ|頼|らしい|つもり|練習|せず|しか|引き受|ふり|一方|あとで|撤回|なのに|できず|せなかった|やめ', action.replace('私が', ''))
            or re.search('引き受|承諾|返事|と聞|代わ|断っ|頼まれ|返答|友人の話|他人|伝聞', context)
            or any(rx.search(value) for value in (context, task, part, action)
                   for rx in (p._SCOPE, p._EXCLUDE, e._OTHER, r._PERSON, r._DISAVOWAL,
                              r._UNCERTAIN, p._ROLE_AS_ACTOR))):
        return
    span = line[:activity.end('ending') - 1]
    tag = dict(request=title, note=context[:-1], roots=(p._root(note), p._root(out)),
               linked=True, split=True, outcome=line, exchange=True, action_only=True, undertaking=True)
    return (dict(out, episode=tag, decision_end=len(span), answer_word=span),
            (event['who'], task, 0), 0, False, None)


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
    if '引き受け' in line and '「' not in line:
        if accepted := _undertaking(note, out, title, context, line):
            return accepted
    incoming = re.fullmatch(
        rf'(?:(?:昼休み|帰り道|夕方|今日|朝|昼|夜)(?:に|、))?(?P<who>{p._SENDER}|従妹|従姉|従弟|従兄|いとこ)(?P<case>に|から|が)、?'
        r'(?P<task>[^。、「」！？!?]{2,46}?)(?P<end>を頼まれた|をお願いされた|(?:と|って)(?:言われた|頼まれた)|'
        r'(?:て|で)ほしいって|(?:て|で)くれないかと聞かれた)', title)
    if not incoming or not (q._TIME.search(context) or re.search(r'終わる頃|終わって|都合|空け|(?:休憩|授業|会議|昼休み)が(?:始まる|終わる)', context)):
        return
    who, task = incoming['who'], incoming['task']
    # A time of day and a label to be affixed are neither an
    # addressee nor an instruction to forward the reply.
    subject = re.sub(r'^(?:早朝|朝|昼|午前中?|午後|夕方|今夜|夜)に', '', task)
    subject = re.sub(r'宛名(?=(?:シール|ラベル)?を(?:貼|書)|書き$)', '名札', subject)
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
    progress = quoted and not refusal and said['verb'].endswith('た') and _progress(task, words, extra)
    if message:
        if not incoming['end'].endswith('と聞かれた'):
            return
    elif extra:
        if not refusal and (not _LIMIT.search(words)
                            or re.search('無理|できず|ない|ません|難し|お断り|厳し', words)):
            return
        sep = '、' if said['verb'].endswith('て') else '。'
        if not extra.startswith(sep) or not (progress or _FOLLOW.fullmatch(extra[1:])):
            return
        if not progress and re.search(r'が|は|けど|けれど|と思|から聞|に聞|ずに|なく|代役|頼まれ|と言|本当|結局|ただし|らしい|中断|見送り|後から断|わけ|つもり|できず|振り|しか', extra):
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
