"""Resolve a completed reply without classifying the speaker's intent."""
import re

# The report must be a completed statement in the action field. Only the
# original speaker's own reply may be paired with the incoming request.
_SPOKEN = re.compile(
    r'(?P<reply>「(?P<words>[^「」『』。！？!?\n]{2,48})」(?:と|って)(?P<verb>'
    r'返した|答えた|言った|伝えた|引き受けた|返信した|送った|断った|お断りした|返事を?した|'
    r'(?:返し|答え|伝え|返信し|送り|引き受け|断り|お断りし|返事を?し)ました))。?\Z')
# The speaker also can report a refusal without direct quotation.
# Require a single reason, time scope and negative decision in one report.
_DECLINED = re.compile(
    r'(?P<reply>(?P<reason>[^「」『』、。！？!?\n]{3,28}(?:から|ので))、'
    r'(?P<words>(?:今日|明日|今回|今夜|今週|来週)は[^「」『』、。！？!?\n]{1,14}ない(?:よ)?)と'
    r'(?P<verb>断った|断りました))。?\Z')
_POLITE = {'引き受けた': '引き受けました', 'お断りした': 'お断りしました', '返した': '返しました', '言った': '言いました', '答えた': '答えました', '伝えた': '伝えました',
           '返信した': '返信しました', '送った': '送りました', '断った': '断りました',
           '返事した': '返事をしました', '返事をした': '返事をしました'}
_TIME = re.compile(r'(?:[一二三四五六七八九十百0-9０-９]+(?:時|分)|午前|午後|朝|昼|夕方|夜|終電|始発|予定|空い|予約|時間|余裕|間に合|まで)')
_REPORT = re.compile(r'例え|たとえ|メモ|例文|役割|役として|演じ|録音|読み上げ|復唱|予行|練習として|代返|代読|下書き|取り次|取次|転送|伝言|人づて|本人|代わ|指示|命令|無視|返す前|返事は|返事が|返事を|返答|再度|訂正|辞退|発言|撤回|断り|取り消|取消|居合わせ|教わった|練習中|寸劇|演技|脚本|台本|でない|誤解|誤り|違って|が言|と話|そうだ|伝えて|まだ返|答えず|譲っ|未定|保留')


# Restrict the additional clause to a scheduling phrase or a reported
# practical detail. They cannot replace the actual response as evidence.
_SECOND_TASK = re.compile('発言|返事|返信|返答|代行|伝言|代読|連絡|断り|取り次ぎ|電話|回答|交渉')
_WHEN = r'(?:(?:今日|明日|明後日|今週|来週|週末|土日|[月火水木金土日]曜(?:日)?)(?:の(?:朝|午前中?|昼|午後|夕方|夜))?|留守の間|不在の間|休みの間|今夜|今朝)'
_PLACE = r'(?:[一-龥々ァ-ヶー]{1,12}の)?(?:動画|画像|写真|資料|地図|図面|書類|原稿|画面|表|名簿|一覧|紙|袋|箱|封筒|鞄)'
_PURPOSE = re.compile(r'(?:[^。、!?！？「」\n]{1,20}(?:に間に合う|に間に合わせる|に戻れる|に帰れる|を終えられる)ように)、')
_DETAIL = re.compile(r'[^。「」！？、]{1,22}(?:場所|時刻|時間|住所|行き方|手順|持ち物|集合場所|置き場|連絡先)(?:を|も)'
                     r'(?:(?:[一-龥々ァ-ヶー]{1,10}の)?(?:回覧板|案内|予定表|資料|手帳|メール|地図|チラシ|連絡網|カレンダー|アプリ)で)?'
                     r'(?:確認した|聞いた|聞いておいた|確かめた)。?')


def _addressee(task):
    # A time or physical object followed by に can introduce a time
    # window or attachment, not another person being asked.
    task = re.sub(rf'^(?:{_WHEN})(?:に|、)', '', task)
    task = re.sub(rf'(?:{_PLACE})に(?=[一-龥々ァ-ヶー]{{1,10}}を(?:付け|入れ|書|貼|加え|挟|添え))', '', task)
    task = re.sub(r'(?:鉢|花|草|庭|木|朝顔|苗|畑|園|菜|葉|根|土|植え|草木|花壇|植物|プランター)に(?=(?:水|肥料|栄養剤)を(?:や|まく|撒|与え))', '', task)
    return re.search(r'[一-龥々ァ-ヶー]{1,9}(?:に|へ)(?:、|[一-龥々ァ-ヶー]+を)', task)


def read(fields):
    from . import request_passages as p, request_outcomes as o, request_exchanges as e, reply_anchors as r

    parts = {f['field_path']: f for f in fields}
    if len(fields) != 2 or set(parts) != {'memo', 'memo_action'}:
        return
    note, out = parts['memo'], parts['memo_action']
    thought, line = note['text'], out['text']
    if len(thought) > 164 or len(line) > 120:
        return
    declined = _DECLINED.fullmatch(line)
    if declined and (not _TIME.search(declined['reason']) or re.search(
            r'が|は|代|誰|人|と言|聞い|って|伝え|話|(?:[一-龥々ァ-ヶー]+)(?:も|から)|(?:なら|かもしれ)ない',
            declined['reason'] + declined['words'].split('は', 1)[-1])):
        return
    said = declined or _SPOKEN.search(line)
    detail = ''
    if not said and '「' in line:
        first, _, detail = line.partition('。')
        if _DETAIL.fullmatch(detail):
            said = _SPOKEN.search(first)
        if not said:
            return
    if not said:
        return
    # The request can precede the quote in the same action or be the
    # opening of the thought. Don't borrow a speaker across sentences.
    start = said.start()
    prefix = line[:start]
    purpose = _PURPOSE.fullmatch(prefix)
    inline = not purpose and prefix.endswith(('、', '。')) and not re.fullmatch(r'(?:私|わたし|僕|俺)[はが]、', prefix)
    if inline:
        title, context = prefix[:-1], thought
    else:
        title, _, context = thought.partition('。')
    if not (4 <= len(title) <= 62 and 4 <= len(context) <= 98 and (
            _TIME.search(context) or detail and re.search('ついで|途中|帰り道', context)
            or re.search('(?:ついで|途中|帰り道)に', title) and re.search('今から|これから|行くところ', context))):
        return
    # In direct address a bare personal name needs a passive reporting
    # verb. Quoted offers and conditional requests are not proof of action.
    sender = rf'(?:{p._SENDER}|いとこ|(?:お?隣|近所)の(?:おばさん|おじさん)|お隣の[一-龥々]{{1,5}}さん|(?:友達|友人|同僚|後輩|先輩|同級生|知人)の[一-龥々ァ-ヶー]{{1,6}}|[一-龥々]{{1,8}}(?:の子|監督)|[一-龥々ァ-ヶー]{{1,5}})'
    request = re.fullmatch(
        rf'(?:(?:今度|今回|今朝|明日|今日|昨日)は、?)?(?P<who>{sender})(?P<case>に|から|が)、?(?P<task>(?:{_WHEN}、)?[^。、「」！？!?\n]{{2,44}}?)'
        r'(?:を頼まれた|をお願いされた|(?:って|と)(?:頼まれ[たて]?|言われ[たて]?)|[てで]ほしいって|'
        r'[てで](?:くれないか|ほしい)と(?:電話があった|連絡が来た)|を代わってほしいと(?:声をかけられた|頼まれた|言われた)|[てで]くれないかって)', title)
    if not request or (title.endswith(('ほしいって', 'くれないかって')) and not re.fullmatch(p._SENDER, request['who'])):
        return
    if title.endswith(('電話があった', '連絡が来た')) and request['case'] != 'から':
        return
    who, task, words = request['who'], request['task'], said['words']
    if said['verb'].startswith('引き受け') and re.search(
            r'無理|ない|ません|難し|厳し|断|ごめん|できず|なら|たら|場合|次第|[けだ]ど|代行|代筆', words):
        return
    # A nominative requester can voice a request; with a passive
    # verb that same subject would be the recipient of the request.
    if request['case'] == 'が' and (not title.endswith(('ほしいって', 'くれないかって'))
                                 or not (purpose and said['verb'].startswith(('返事', '答え', '返信'))
                                         or re.fullmatch(r'(?:私|わたし|僕|俺)[はが]、?', prefix))):
        return
    if prefix and not inline and not purpose:
        if not re.fullmatch(r'(?:私|わたし|僕|俺)[はが]、?', prefix):
            # A title like 「部活の先輩」 may be repeated as 「先輩に」.
            # A name, role or title alone is not a substitute for a different person.
            target = re.fullmatch(r'(?:帰り際に|帰りに|その場で|あとで|後で|すぐに)?(.{1,18})[にへ]', prefix)
            if not target or target[1] not in (who, who.split('の')[-1]):
                return
        start = 0
    if purpose:
        start = 0
    if said['verb'] == '言った' and (not prefix or inline):
        return
    # Asking the writer to cover a shift is not a proxy response.
    # The exception is only for this request suffix. No other mention
    # of delegation in the subject, background or reply is exempt.
    cover = re.search(r'を代わってほしいと(?:声をかけられた|頼まれた|言われた)$', title)
    checked_title = title[:cover.start()] if cover else title
    contact = title.endswith('と連絡が来た')
    if contact:
        checked_title = checked_title.removesuffix('と連絡が来た')
    checked_words = words
    if cover and not _SECOND_TASK.search(task):
        # A time-bounded offer to cover a task or a refusal is not
        # permission to speak on behalf of somebody else.
        if re.fullmatch(rf'(?:ごめん、|ごめんなさい、)?(?:{_WHEN}|今回)は?代われない(?:よ|です)?', words):
            checked_words = words.partition('代われない')[0]
        elif re.fullmatch(r'(?:[一二三四五六七八九十0-9０-９]+時(?:半)?|午前中|午後|夕方|夜)までなら代われ(?:るよ?|ます)', words):
            checked_words = words.partition('代われ')[0]
    elif cover:
        return
    # A meeting going away is a calendar change, not a new speaker.
    # Leave its full wording in the note; limit only the actor check.
    actors = re.sub(r'会が(?=なくなっ(?:た|て))', '会の', context)
    for clause in (detail, prefix if purpose else '', declined['reason'] if declined else ''):
        if clause and (re.search(r'が|は|からの|のため|頼まれ|代行|代理|代筆|も代|代わ|がわり|別件|やめ|[「」]|ふり', clause)
                       or any(pattern.search(clause) for pattern in
                              (p._BARRIER, p._OTHER_DECISION, p._EXCLUDE, o._REPORT, _REPORT, r._UNCERTAIN,
                               r._DISAVOWAL, r._PERSON, o._NAMED_ROLE, p._ROLE_AS_ACTOR))):
            return
    # A separately scheduled activity may still be an intention. It
    # cannot make a *completed* reply hypothetical. Restrict the exception
    # to a single time-qualified activity and keep the entire note.
    schedule = context
    if (not prefix and not declined and words and 'なら' in words
            and re.fullmatch(r'(?:今日|明日|明後日)?(?:午前中?|午後|夕方|夜|朝|昼|[一二三四五六七八九十0-9]+時半?)'
                             r'(?:から|には|に|は|まで)?(?:[一-龥々ァ-ヶー]{2,10}で)?'
                             r'(?:(?:買い物|仕事|練習|調べもの|調べ物|勉強|運動|通院|食事|料理)を?する|'
                             r'(?:学校|病院|図書館|職場|美容院|歯医者)に行く)つもり(?:だった|だ)。?', context)):
        schedule = context.partition('つもり')[0]
    if (re.search(r'が|は|も|から|宛|への|曰く|いわく|私|自分|誰|相手|他人|一緒|以外', who)
            or re.search(r'^(?:誰|何|彼|他人|別人|家族の誰|みんな|自分|あの人|あの子|相手|その人)$', who)
            or re.search(r'^(?:[私僕俺]|わたし)|宛|代わ|に対し|には|(?:へ|に)も|は', task)
            or ('が' in task and not re.fullmatch(r'[^が]+が[^が]*(?:まで|か)[^が]*', task))
            or re.search(rf'(?:{r._SPEAKER}|別人|誰か|[私僕俺]|わたし)(?:に|へ|が|は|も)', task)
            or _addressee(task)
            or p._EXCLUDE.search(thought) or p._EXCLUDE.search(title)
            or any(pattern.search(text) for pattern in (
                p._BARRIER, p._SCOPE, r._UNCERTAIN, r._DISAVOWAL, o._REPORT, _REPORT,
                r._PERSON, o._NAMED_ROLE) for text in (task if request['case'] == 'が' else checked_title, schedule, checked_words))
            or any(p._ROLE_AS_ACTOR.search(text) for text in (task, actors, words))
            or any(pattern.search(text) for pattern in (p._OTHER_DECISION, e._SECOND, e._OTHER)
                   for text in (task, context))
            or p._OTHER_DECISION.search(words) or e._OTHER.search(words)):
        return
    # Ask for the substantive part of the reply, never the speech verb
    # or a preamble. Admission must expand it to this complete sentence.
    word = words.rsplit('、', 1)[-1]
    if declined:
        word += 'と' + said['verb']
    if (len(word) < 2 or line.count(word) != 1 or word in ('ごめん', 'じゃあ')
            or re.search(r'代理|代行|代筆|だった|たそう|とのこと|そうです|の話|と言|だって|らしい|(?:[一-龥々ァ-ヶー]+)(?:が|は|も)(?=代|答|伝|やる|行く|来る)', checked_words)):
        return
    if title.endswith(('頼まれて', '言われて')):
        title = title[:-1]
    if title.endswith(('頼まれ', '言われ')):
        title += 'た'
    # Preserve every word inside the quotation, including conditions.
    # Only the reporting verb outside it changes to polite speech.
    verb = said['verb']
    spoken = (prefix if purpose else '') + f"「{words}」と{_POLITE.get(verb, verb)}。"
    if declined:
        spoken = declined['reason'] + '、' + words + 'と' + _POLITE.get(verb, verb) + '。'
    tag = dict(request=title, reported_reply=spoken, note=context.rstrip('。'), roots=(p._root(note), p._root(out)),
               linked=True, split=True, inline_quote=bool(start), outcome=said['reply'], exchange=True)
    if detail and re.search('で(?:確認した|確かめた)', detail):
        tag['checked_details'] = True
    if detail or declined or purpose:
        tag['reply_with_context'] = True
    return (dict(out, episode=tag, decision_end=said.end('reply'), answer_word=word),
            (who, task, start), start, False, None)
