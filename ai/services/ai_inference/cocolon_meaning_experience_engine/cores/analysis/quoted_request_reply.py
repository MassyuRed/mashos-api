"""Resolve a completed quoted reply without classifying the speaker's intent."""
import re

# The report must be the complete tail of the action field. Only the
# original speaker's own reply may be paired with the incoming request.
_SPOKEN = re.compile(
    r'(?P<reply>「(?P<words>[^「」『』。！？!?\n]{2,48})」(?:と|って)(?P<verb>'
    r'返した|答えた|言った|伝えた|返信した|送った|断った|お断りした|返事を?した|'
    r'(?:返し|答え|伝え|返信し|送り|断り|お断りし|返事を?し)ました))。?\Z')
_POLITE = {'お断りした': 'お断りしました', '返した': '返しました', '言った': '言いました', '答えた': '答えました', '伝えた': '伝えました',
           '返信した': '返信しました', '送った': '送りました', '断った': '断りました',
           '返事した': '返事をしました', '返事をした': '返事をしました'}
_TIME = re.compile(r'(?:[一二三四五六七八九十百0-9０-９]+(?:時|分)|午前|午後|朝|昼|夕方|夜|終電|始発|予定|空い|予約|時間|余裕|間に合|まで)')
_REPORT = re.compile(r'例え|たとえ|メモ|例文|役割|役として|演じ|録音|読み上げ|復唱|予行|練習として|代返|代読|下書き|取り次|取次|転送|伝言|人づて|本人|代わ|指示|命令|無視|返す前|返事は|返事が|返事を|返答|再度|訂正|辞退|発言|撤回|断り|取り消|取消|居合わせ|教わった|練習中|寸劇|演技|脚本|台本|でない|誤解|誤り|違って|が言|と話|そうだ|伝えて|まだ返|答えず|譲っ|未定|保留')


def read(fields):
    from . import request_passages as p, request_outcomes as o, request_exchanges as e, reply_anchors as r

    parts = {f['field_path']: f for f in fields}
    if len(fields) != 2 or set(parts) != {'memo', 'memo_action'}:
        return
    note, out = parts['memo'], parts['memo_action']
    thought, line = note['text'], out['text']
    if len(thought) > 164 or len(line) > 120:
        return
    said = _SPOKEN.search(line)
    if not said:
        return
    # The request can precede the quote in the same action or be the
    # opening of the thought. Don't borrow a speaker across sentences.
    start = said.start()
    prefix = line[:start]
    inline = prefix.endswith(('、', '。')) and not re.fullmatch(r'(?:私|わたし|僕|俺)[はが]、', prefix)
    if inline:
        title, context = prefix[:-1], thought
    else:
        title, _, context = thought.partition('。')
    if not (4 <= len(title) <= 62 and 4 <= len(context) <= 98 and _TIME.search(context)):
        return
    # In direct address a bare personal name needs a passive reporting
    # verb. Quoted offers and conditional requests are not proof of action.
    sender = rf'(?:{p._SENDER}|[一-龥々]{{1,8}}(?:の子|監督)|[一-龥々ァ-ヶー]{{1,5}})'
    request = re.fullmatch(
        rf'(?:(?:今度|今回|今朝|明日|今日|昨日)は、?)?(?P<who>{sender})(?P<case>に|から|が)、?(?P<task>[^。、「」！？!?\n]{{2,44}}?)'
        r'(?:を頼まれた|をお願いされた|(?:って|と)(?:頼まれ[たて]?|言われ[たて]?)|[てで]ほしいって|'
        r'を代わってほしいと声をかけられた|[てで]くれないかって)', title)
    if not request or (title.endswith(('ほしいって', 'くれないかって')) and not re.fullmatch(p._SENDER, request['who'])):
        return
    who, task, words = request['who'], request['task'], said['words']
    # A nominative requester can voice a request; with a passive
    # verb that same subject would be the recipient of the request.
    if request['case'] == 'が' and (not title.endswith(('ほしいって', 'くれないかって'))
                                 or not re.fullmatch(r'(?:私|わたし|僕|俺)[はが]、?', prefix)):
        return
    if prefix and not inline:
        if not re.fullmatch(r'(?:私|わたし|僕|俺)[はが]、?', prefix):
            # A title like 「部活の先輩」 may be repeated as 「先輩に」.
            # A name, role or title alone is not a substitute for a different person.
            target = re.fullmatch(r'(?:帰り際に|帰りに|その場で|あとで|後で|すぐに)?(.{1,18})[にへ]', prefix)
            if not target or target[1] not in (who, who.split('の')[-1]):
                return
        start = 0
    if said['verb'] == '言った' and (not prefix or inline):
        return
    # Asking the writer to cover a shift is not a proxy response.
    # The exception is only for this request suffix. No other mention
    # of delegation in the subject, background or reply is exempt.
    checked_title = title.removesuffix('を代わってほしいと声をかけられた')
    # A meeting going away is a calendar change, not a new speaker.
    # Leave its full wording in the note; limit only the actor check.
    actors = re.sub(r'会が(?=なくなっ(?:た|て))', '会の', context)
    if (re.search(r'が|は|も|から|宛|への|曰く|いわく|私|自分|誰|相手|他人|一緒|以外', who)
            or re.search(r'^(?:誰|何|彼|他人|別人|家族の誰|みんな|自分|あの人|あの子|相手|その人)$', who)
            or re.search(r'^(?:[私僕俺]|わたし)|宛|代わ|に対し|には|(?:へ|に)も|は', task)
            or ('が' in task and not re.fullmatch(r'[^が]+が[^が]*(?:まで|か)[^が]*', task))
            or re.search(rf'(?:{r._SPEAKER}|別人|誰か|[私僕俺]|わたし)(?:に|へ|が|は|も)', task)
            or re.search(r'[一-龥々ァ-ヶー]{1,9}(?:に|へ)(?:、|[一-龥々ァ-ヶー]+を)', task)
            or p._EXCLUDE.search(thought) or p._EXCLUDE.search(title)
            or any(pattern.search(text) for pattern in (
                p._BARRIER, p._SCOPE, r._UNCERTAIN, r._DISAVOWAL, o._REPORT, _REPORT,
                r._PERSON, o._NAMED_ROLE) for text in (task if request['case'] == 'が' else checked_title, context, words))
            or any(p._ROLE_AS_ACTOR.search(text) for text in (task, actors, words))
            or any(pattern.search(text) for pattern in (p._OTHER_DECISION, e._SECOND, e._OTHER)
                   for text in (task, context))
            or p._OTHER_DECISION.search(words) or e._OTHER.search(words)):
        return
    # Ask for the substantive part of the reply, never the speech verb
    # or a preamble. Admission must expand it to this complete sentence.
    word = words.rsplit('、', 1)[-1]
    if (len(word) < 2 or line.count(word) != 1 or word in ('ごめん', 'じゃあ')
            or re.search(r'だった|たそう|とのこと|そうです|の話|と言|だって|らしい|(?:[一-龥々ァ-ヶー]+)(?:が|は|も)(?=代|答|伝|やる|行く|来る)', words)):
        return
    if title.endswith(('頼まれて', '言われて')):
        title = title[:-1]
    if title.endswith(('頼まれ', '言われ')):
        title += 'た'
    # Preserve every word inside the quotation, including conditions.
    # Only the reporting verb outside it changes to polite speech.
    verb = said['verb']
    spoken = f"「{words}」と{_POLITE.get(verb, verb)}。"
    tag = dict(request=title, reported_reply=spoken, note=context.rstrip('。'), roots=(p._root(note), p._root(out)),
               linked=True, split=True, inline_quote=bool(start), outcome=said['reply'], exchange=True)
    return (dict(out, episode=tag, decision_end=said.end('reply'), answer_word=word),
            (who, task, start), start, False, None)
